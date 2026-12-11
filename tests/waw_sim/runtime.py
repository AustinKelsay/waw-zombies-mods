"""Synchronous execution of the shared WaW test AST."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import random
import re
from typing import Any, Callable

from .parser import (
    ArrayLiteral, AssignExpr, BinaryExpr, BlockStmt, BreakStmt, CallExpr, ContinueStmt,
    ExprStmt, FieldAccess, ForStmt, FuncPtrExpr, FunctionDef, IfStmt, IndexAccess,
    IndirectCallExpr, Literal, MethodCallExpr, PostfixUpdateExpr, ReturnStmt,
    ThreadCallExpr, UnaryExpr, VarRef, VectorExpr, WhileStmt, parse_source,
)
from .values import FakeEntity, FakeHudElem, GscArray, GscFuncPtr, GscRuntimeError, GscStruct, UNDEFINED


class AsyncNotSimulated(GscRuntimeError):
    """An offline contract hit an engine suspension or thread-lifetime primitive."""


@dataclass(frozen=True)
class BuiltinRegistry:
    """Optional engine doubles with ordered fallback for domain-specific fixtures."""

    functions: Callable[[GscRuntime, str, list[Any], int], tuple[bool, Any]] | None = None
    methods: Callable[[GscRuntime, Any, str, list[Any], int], tuple[bool, Any]] | None = None
    initialize: Callable[[GscRuntime], None] | None = None


def is_async_primitive(name: str) -> bool:
    return name in {"wait", "waitframe", "endon"} or name.startswith("waittill")


# Stock weapons whose weapon file is projectile-class: the engine's MagicBullet() refuses them.
_PROJECTILE_WEAPON_RE = re.compile(r"^(?:ray_gun|tesla_gun|panzerschrek|bazooka|m7_launcher|mosin_launcher|m2_flamethrower)")


def is_projectile_weapon(weapon: str) -> bool:
    return _PROJECTILE_WEAPON_RE.match(weapon.lower()) is not None


class _ReturnSignal(Exception):
    def __init__(self, value: Any) -> None:
        self.value = value


class _BreakSignal(Exception):
    pass


class _ContinueSignal(Exception):
    pass


_ATOI_RE = re.compile(r"^\s*([+-]?\d+)")


def _waw_int(value: Any) -> int:
    if value is UNDEFINED or value is None:
        return 0
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)  # C-style truncation toward zero
    if isinstance(value, str):
        m = _ATOI_RE.match(value)
        return int(m.group(1)) if m else 0
    raise GscRuntimeError(f"Cannot convert {value!r} to int")


def _waw_to_str(value: Any) -> str:
    if value is UNDEFINED:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    return str(value)


def _waw_truthy(value: Any) -> bool:
    if value is UNDEFINED or value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return len(value) > 0
    return True


class FakeDvarStore:
    """In-memory WaW server dvar store with case-insensitive keys and string values."""

    def __init__(self) -> None:
        self._dvars: dict[str, str] = {}

    def get(self, name: str) -> str:
        return self._dvars.get(name.lower(), "")

    def get_int(self, name: str) -> int:
        return _waw_int(self.get(name))

    def set(self, name: str, value: Any) -> None:
        self._dvars[name.lower()] = _waw_to_str(value)

    def snapshot(self) -> dict[str, str]:
        return dict(self._dvars)

    def clear(self) -> None:
        self._dvars.clear()


class GscRuntime:
    """Loads and executes WaW 1.7 `.gsc` modules rooted under `mod_root`."""

    def __init__(
        self,
        mod_root: Path,
        dvars: FakeDvarStore | None = None,
        rng_seed: int | None = 1337,
        *,
        legacy_noop_async: bool = False,
        registries: tuple[BuiltinRegistry, ...] = (),
    ) -> None:
        self.mod_root = Path(mod_root)
        self.dvars = dvars if dvars is not None else FakeDvarStore()
        self._modules: dict[str, dict[str, FunctionDef]] = {}
        self._rng = random.Random(rng_seed)
        self.legacy_noop_async = legacy_noop_async
        # Scripted stand-in for wait/endon/waittill so a contract can step a real watcher loop. It
        # gets (receiver, name, args); for waittill it returns the values for the out parameters.
        # Raise from it to end the loop.
        self.async_driver: Callable[[Any, str, list[Any]], Any] | None = None
        self.registries = registries
        self.level = GscStruct()
        self.game = GscArray()
        self.level.set_field("script", "nazi_zombie_factory")
        self.players: list[FakeEntity] = []
        self.emitted_events: list[str] = []
        self.player_prints: list[tuple[FakeEntity, str]] = []
        self.player_bold_prints: list[tuple[FakeEntity, str]] = []
        self.played_local_sounds: list[tuple[FakeEntity, str]] = []
        self._py_callbacks: dict[str, Callable[..., Any]] = {}
        self._current_self: Any = self.level
        self._threads: list[tuple[Any, str, list[Any]]] = []
        self.precached_menus: list[str] = []
        self.precached_items: list[str] = []
        self.spawned_entities: list[FakeEntity] = []
        self.world_entities: dict[tuple[str, str], list[FakeEntity]] = {}
        self.world_structs: dict[tuple[str, str], list[Any]] = {}
        self.model_parts: dict[str, tuple[str, ...]] = {}
        self.bullet_trace_fn: Callable[[GscArray, GscArray], dict[str, Any]] | None = None
        self.sim_time_ms: int = 1000
        self.notifies: list[tuple[Any, str]] = []
        self.notify_intents: list[tuple[Any, tuple[Any, ...]]] = []
        self.hud_elems: list[FakeHudElem] = []
        self.precached_shaders: list[str] = []
        for registry in self.registries:
            if registry.initialize is not None:
                registry.initialize(self)

    @property
    def thread_intents(self) -> list[tuple[Any, str, list[Any]]]:
        return self._threads

    @property
    def live_hud_elems(self) -> list[FakeHudElem]:
        return [hud for hud in self.hud_elems if not hud.destroyed]

    def load_source_module(self, module_path: str, source: str) -> None:
        self._modules[self.normalize_module_key(module_path)] = parse_source(source, module_path)

    def normalize_module_key(self, module_path: str) -> str:
        key = module_path.replace("\\", "/").lower()
        if key.endswith(".gsc"):
            key = key[:-4]
        return key

    def load_module(self, module_path: str) -> dict[str, FunctionDef]:
        key = self.normalize_module_key(module_path)
        if key not in self._modules:
            gsc_file = self.mod_root / f"{key}.gsc"
            if key == "common_scripts/utility" and not gsc_file.is_file():
                source = "getstructarray( val, key ) { return GetStructArray( val, key ); }"
            else:
                source = gsc_file.read_text(encoding="latin1")
            self._modules[key] = parse_source(source, str(gsc_file))
        return self._modules[key]

    def call(self, module_path: str, func_name: str, *args: Any) -> Any:
        mod_key = self.normalize_module_key(module_path)
        module = self.load_module(mod_key)
        fn = module.get(func_name.lower())
        if fn is None:
            raise GscRuntimeError(f"Function {func_name!r} not found in module {mod_key!r}")
        env: dict[str, Any] = {}
        for idx, param in enumerate(fn.params):
            env[param.lower()] = args[idx] if idx < len(args) else UNDEFINED
        try:
            self._exec_block(fn.body, mod_key, env)
        except _ReturnSignal as sig:
            return sig.value
        return UNDEFINED

    def register_py_callback(self, name: str, fn: Callable[..., Any]) -> GscFuncPtr:
        key = name.lower()
        self._py_callbacks[key] = fn
        return GscFuncPtr(module_key="__py__", func_name=key)

    def call_on(self, receiver: Any, module_path: str, func_name: str, *args: Any) -> Any:
        prev_self = self._current_self
        self._current_self = receiver
        try:
            return self.call(module_path, func_name, *args)
        finally:
            self._current_self = prev_self

    def _invoke_ptr(self, receiver: Any, ptr: Any, args: list[Any], line: int) -> Any:
        if not isinstance(ptr, GscFuncPtr):
            raise GscRuntimeError(f"line {line}: cannot call non-function pointer {ptr!r}")
        if ptr.module_key == "__py__":
            cb = self._py_callbacks[ptr.func_name]
            return cb(receiver, *args)
        return self.call_on(receiver, ptr.module_key, ptr.func_name, *args)

    def _call_builtin(self, name_lower: str, args: list[Any], line: int) -> tuple[bool, Any]:
        if is_async_primitive(name_lower):
            if self.async_driver is not None:
                self.async_driver(self._current_self, name_lower, args)
                return True, UNDEFINED
            self._require_legacy_async(name_lower, line)
        for registry in self.registries:
            if registry.functions is not None:
                handled, result = registry.functions(self, name_lower, args, line)
                if handled:
                    return True, result
        if is_async_primitive(name_lower):
            return True, UNDEFINED
        if name_lower in ("newhudelem", "newclienthudelem"):
            owner = args[0] if name_lower == "newclienthudelem" and args else UNDEFINED
            elem = FakeHudElem(owner, elem_id=len(self.hud_elems) + 1)
            self.hud_elems.append(elem)
            return True, elem
        if name_lower == "clientsysregister":
            return True, _waw_to_str(args[0])
        if name_lower == "notify":
            return True, self._record_notify(self._current_self, args)
        if name_lower == "println":
            if args:
                self.emitted_events.append(_waw_to_str(args[0]))
            return True, UNDEFINED
        if name_lower == "getplayers":
            return True, GscArray(list(self.players))
        if name_lower == "isalive":
            ent = args[0] if args else UNDEFINED
            if isinstance(ent, FakeEntity):
                return True, int(ent.get_field("health")) > 0
            return True, False
        if name_lower == "isplayer":
            ent = args[0] if args else UNDEFINED
            return True, isinstance(ent, FakeEntity) and ent.is_player
        if name_lower == "gettime":
            return True, self.sim_time_ms
        if name_lower == "anglestoright":
            ang = args[0] if args else GscArray([0.0, 0.0, 0.0])
            yaw = math.radians(float(ang[1]))
            return True, GscArray([math.sin(yaw), -math.cos(yaw), 0.0])
        if name_lower == "vectornormalize":
            vec = [float(args[0][i]) for i in range(3)]
            length = math.hypot(*vec) or 1.0
            return True, GscArray([c / length for c in vec])
        if name_lower == "vectordot":
            return True, sum(float(args[0][i]) * float(args[1][i]) for i in range(3))
        if name_lower == "vectortoangles":
            vec = args[0] if args else GscArray([1.0, 0.0, 0.0])
            vx, vy, vz = float(vec[0]), float(vec[1]), float(vec[2])
            yaw = math.degrees(math.atan2(vy, vx)) % 360.0
            pitch = (-math.degrees(math.atan2(vz, math.hypot(vx, vy)))) % 360.0
            return True, GscArray([pitch, yaw, 0.0])
        if name_lower == "bullettracepassed":
            start = args[0] if len(args) > 0 else GscArray([0.0, 0.0, 0.0])
            end = args[1] if len(args) > 1 else GscArray([0.0, 0.0, 0.0])
            fn = getattr(self, "trace_passed_fn", None)
            return True, bool(fn(start, end)) if fn is not None else True
        if name_lower == "sighttracepassed":
            fn = getattr(self, "sight_passed_fn", None)
            return True, bool(fn(args[0], args[1])) if fn is not None else True
        if name_lower == "getweaponmodel":
            return True, "weapon_" + (_waw_to_str(args[0]) if args else "")
        if name_lower == "getnumparts":
            return True, len(self.model_parts.get(_waw_to_str(args[0]), ()))
        if name_lower == "getpartname":
            return True, self.model_parts[_waw_to_str(args[0])][int(args[1])]
        if name_lower == "bullettracer":
            self.__dict__.setdefault("bullet_tracers", []).append(tuple(args))
            return True, UNDEFINED
        if name_lower == "magicbullet":
            weapon = _waw_to_str(args[0]) if len(args) > 0 else ""
            if is_projectile_weapon(weapon):
                # Live on every Stock Map (p3 rig run, build 764c0ce): nothing is launched.
                raise GscRuntimeError(f"line {line}: MagicBullet(): Unhandled projectile weapClass. ({weapon})")
            shot = {
                "weapon": weapon,
                "start": args[1] if len(args) > 1 else UNDEFINED,
                "end": args[2] if len(args) > 2 else UNDEFINED,
                "owner": args[3] if len(args) > 3 else UNDEFINED,
            }
            self.__dict__.setdefault("magic_bullets", []).append(shot)
            # A bullet hits at once: tests may set magic_bullet_fn( shot ) to apply its damage.
            hit_fn = getattr(self, "magic_bullet_fn", None)
            if hit_fn is not None:
                hit_fn(shot)
            return True, UNDEFINED
        if name_lower == "issubstr":
            haystack = _waw_to_str(args[0]) if len(args) > 0 else ""
            needle = _waw_to_str(args[1]) if len(args) > 1 else ""
            return True, needle in haystack
        if name_lower == "precachemenu":
            menu = _waw_to_str(args[0]) if args else ""
            self.precached_menus.append(menu)
            return True, UNDEFINED
        if name_lower == "precacheitem":
            item = _waw_to_str(args[0]) if args else ""
            self.precached_items.append(item)
            return True, UNDEFINED
        if name_lower == "precachemodel":
            model = _waw_to_str(args[0]) if args else ""
            self.__dict__.setdefault("precached_models", []).append(model)
            return True, UNDEFINED
        if name_lower == "spawn":
            classname = _waw_to_str(args[0]) if args else "script_origin"
            ent = FakeEntity(name=classname, ent_num=100 + len(self.spawned_entities), is_player=False)
            ent.classname = classname
            ent.set_field("classname", classname)
            if len(args) > 1:
                ent.set_field("origin", args[1])
            if len(args) > 3:
                ent.set_field("radius", args[3])
            if len(args) > 4:
                ent.set_field("height", args[4])
            self.spawned_entities.append(ent)
            return True, ent
        if name_lower == "getentarray":
            val = _waw_to_str(args[0]).lower() if len(args) > 0 else ""
            key = _waw_to_str(args[1]).lower() if len(args) > 1 else ""
            matches = self.world_entities.get((key, val), [])
            return True, GscArray(list(matches))
        if name_lower == "getstructarray":
            val = _waw_to_str(args[0]).lower() if len(args) > 0 else ""
            key = _waw_to_str(args[1]).lower() if len(args) > 1 else ""
            matches = self.world_structs.get((key, val), [])
            return True, GscArray(list(matches))
        if name_lower == "bullettrace":
            start = args[0] if len(args) > 0 else GscArray([0, 0, 0])
            end = args[1] if len(args) > 1 else GscArray([0, 0, 0])
            trace = GscArray()
            if self.bullet_trace_fn is not None:
                res = self.bullet_trace_fn(start, end)
                for k, v in res.items():
                    trace.set_item(k, v)
            else:
                is_downward = (
                    float(end[2]) < float(start[2]) - 50.0
                    and abs(float(end[0]) - float(start[0])) < 1.0
                    and abs(float(end[1]) - float(start[1])) < 1.0
                )
                if is_downward:
                    # Default ground plane sits at start_z - 64 (matching original origin.z)
                    hit_pos = GscArray([start[0], start[1], start[2] - 64])
                    trace.set_item("fraction", 0.25)
                    trace.set_item("position", hit_pos)
                else:
                    trace.set_item("fraction", 1.0)
                    trace.set_item("position", end)
            return True, trace
        if name_lower in ("playsoundatposition", "earthquake", "playfx"):
            return True, UNDEFINED
        if name_lower == "spawnfx":
            ent = FakeEntity(name="script_fx", ent_num=600 + len(self.spawned_entities), is_player=False)
            ent.classname = "script_fx"
            ent.set_field("classname", "script_fx")
            if len(args) > 1:
                ent.set_field("origin", args[1])
            self.spawned_entities.append(ent)
            return True, ent
        if name_lower == "triggerfx":
            if args and isinstance(args[0], FakeEntity):
                args[0].set_field("triggered", True)
            return True, UNDEFINED
        if name_lower == "distancesquared":
            a, b = args[0], args[1]
            return True, sum((float(a[i]) - float(b[i])) ** 2 for i in range(3))
        if name_lower in ("cos", "sin"):
            fn = math.cos if name_lower == "cos" else math.sin
            return True, fn(math.radians(float(args[0])))  # WaW takes degrees
        if name_lower == "abs":
            return True, abs(args[0])
        if name_lower == "distance":
            a = args[0]
            b = args[1]
            dx = float(a[0]) - float(b[0])
            dy = float(a[1]) - float(b[1])
            dz = float(a[2]) - float(b[2])
            return True, (dx * dx + dy * dy + dz * dz) ** 0.5
        if name_lower == "getaispeciesarray":
            return True, GscArray([])
        if name_lower == "precacheshader":
            shader = _waw_to_str(args[0]) if args else ""
            self.precached_shaders.append(shader)
            return True, UNDEFINED
        if name_lower == "weaponmaxammo":
            return True, 160
        if name_lower == "weaponclipsize":
            return True, 30
        if name_lower == "loadfx":
            fx_path = _waw_to_str(args[0]) if args else ""
            return True, f"fx:{fx_path}"
        if name_lower == "isdefined":
            val = args[0] if args else UNDEFINED
            return True, (val is not UNDEFINED)
        if name_lower == "int":
            val = args[0] if args else UNDEFINED
            return True, _waw_int(val)
        if name_lower == "tolower":
            val = args[0] if args else ""
            if val is UNDEFINED:
                return True, ""
            return True, _waw_to_str(val).lower()
        if name_lower == "getsubstr":
            text = _waw_to_str(args[0]) if len(args) > 0 and args[0] is not UNDEFINED else ""
            start = _waw_int(args[1]) if len(args) > 1 else 0
            end = _waw_int(args[2]) if len(args) > 2 else len(text)
            return True, text[start:end]
        if name_lower == "strtok":
            if len(args) < 2 or args[0] is UNDEFINED or args[1] is UNDEFINED:
                return True, GscArray([])
            text = _waw_to_str(args[0])
            delim_set = set(_waw_to_str(args[1]))
            parts: list[str] = []
            buf: list[str] = []
            for ch in text:
                if ch in delim_set:
                    if buf:
                        parts.append("".join(buf))
                        buf.clear()
                else:
                    buf.append(ch)
            if buf:
                parts.append("".join(buf))
            return True, GscArray(parts)
        if name_lower == "spawnstruct":
            return True, GscStruct()
        if name_lower == "getarraykeys":
            arr = args[0] if args else UNDEFINED
            if isinstance(arr, GscArray):
                return True, GscArray(list(arr._data.keys()))
            return True, GscArray([])
        if name_lower == "getdvar":
            key = _waw_to_str(args[0]) if args else ""
            return True, self.dvars.get(key)
        if name_lower == "getdvarint":
            key = _waw_to_str(args[0]) if args else ""
            return True, self.dvars.get_int(key)
        if name_lower == "getdvarfloat":
            key = _waw_to_str(args[0]) if args else ""
            try:
                return True, float(self.dvars.get(key).strip() or 0)
            except ValueError:
                return True, 0.0
        if name_lower == "setdvar":
            if len(args) < 2:
                raise GscRuntimeError(f"line {line}: SetDvar requires 2 arguments")
            self.dvars.set(_waw_to_str(args[0]), args[1])
            return True, UNDEFINED
        if name_lower == "randomint":
            upper = _waw_int(args[0]) if args else 0
            if upper <= 0:
                raise GscRuntimeError(f"line {line}: RandomInt( {upper} ) needs a positive range")
            return True, self._rng.randrange(0, upper)
        if name_lower == "randomintrange":
            lo = _waw_int(args[0]) if len(args) >= 1 else 0
            hi = _waw_int(args[1]) if len(args) >= 2 else lo + 1
            if hi <= lo:
                return True, lo
            return True, self._rng.randrange(lo, hi)
        if name_lower == "anglestoforward":
            ang = args[0] if args else UNDEFINED
            pitch = math.radians(float(ang[0])) if isinstance(ang, GscArray) else 0.0
            yaw = math.radians(float(ang[1])) if isinstance(ang, GscArray) else 0.0
            cp = math.cos(pitch)
            return True, GscArray([cp * math.cos(yaw), cp * math.sin(yaw), -math.sin(pitch)])
        return False, UNDEFINED

    def _require_legacy_async(self, method: str, line: int) -> None:
        if not self.legacy_noop_async:
            raise AsyncNotSimulated(f"line {line}: {method} is not simulated offline")

    def _record_notify(self, receiver: Any, args: list[Any]) -> Any:
        event = _waw_to_str(args[0]) if args else ""
        self.notifies.append((receiver, event))
        self.notify_intents.append((receiver, tuple(args)))
        return UNDEFINED

    def _exec_block(self, block: BlockStmt, mod_key: str, env: dict[str, Any]) -> None:
        for stmt in block.statements:
            self._exec_stmt(stmt, mod_key, env)

    def _exec_stmt(self, stmt: Any, mod_key: str, env: dict[str, Any]) -> None:
        if isinstance(stmt, BlockStmt):
            self._exec_block(stmt, mod_key, env)
        elif isinstance(stmt, IfStmt):
            if _waw_truthy(self._eval_expr(stmt.cond, mod_key, env)):
                self._exec_stmt(stmt.then_branch, mod_key, env)
            elif stmt.else_branch is not None:
                self._exec_stmt(stmt.else_branch, mod_key, env)
        elif isinstance(stmt, ForStmt):
            if stmt.init is not None:
                self._eval_expr(stmt.init, mod_key, env)
            while True:
                if stmt.cond is not None and not _waw_truthy(self._eval_expr(stmt.cond, mod_key, env)):
                    break
                try:
                    self._exec_stmt(stmt.body, mod_key, env)
                except _BreakSignal:
                    break
                except _ContinueSignal:
                    pass
                if stmt.step is not None:
                    self._eval_expr(stmt.step, mod_key, env)
        elif isinstance(stmt, WhileStmt):
            while _waw_truthy(self._eval_expr(stmt.cond, mod_key, env)):
                try:
                    self._exec_stmt(stmt.body, mod_key, env)
                except _BreakSignal:
                    break
                except _ContinueSignal:
                    continue
        elif isinstance(stmt, ReturnStmt):
            val = self._eval_expr(stmt.value, mod_key, env) if stmt.value is not None else UNDEFINED
            raise _ReturnSignal(val)
        elif isinstance(stmt, BreakStmt):
            raise _BreakSignal()
        elif isinstance(stmt, ContinueStmt):
            raise _ContinueSignal()
        elif isinstance(stmt, ExprStmt):
            self._eval_expr(stmt.expr, mod_key, env)
        else:
            raise GscRuntimeError(f"Unsupported statement node: {stmt!r}")

    def _read_target(self, target: Any, mod_key: str, env: dict[str, Any]) -> Any:
        if isinstance(target, VarRef):
            name = target.name.lower()
            if name == "level":
                return self.level
            if name == "game":
                return self.game
            if name == "self":
                return self._current_self
            return env.get(name, UNDEFINED)
        if isinstance(target, FieldAccess):
            obj = self._eval_expr(target.obj, mod_key, env)
            if isinstance(obj, GscStruct):
                return obj.get_field(target.field)
            if isinstance(obj, GscArray) and target.field.lower() == "size":
                return obj.size
            if isinstance(obj, str) and target.field.lower() == "size":
                return len(obj)
            raise GscRuntimeError(f"Cannot read field {target.field!r} on {obj!r}")
        if isinstance(target, IndexAccess):
            obj = self._eval_expr(target.obj, mod_key, env)
            idx = self._eval_expr(target.index, mod_key, env)
            if isinstance(obj, GscArray):
                return obj.get_item(idx)
            if isinstance(obj, str):
                return obj[int(idx)]
            raise GscRuntimeError(f"Cannot index into {obj!r}")
        raise GscRuntimeError(f"Invalid read target: {target!r}")

    def _write_target(self, target: Any, value: Any, mod_key: str, env: dict[str, Any]) -> None:
        if isinstance(target, VarRef):
            env[target.name.lower()] = value
            return
        if isinstance(target, FieldAccess):
            obj = self._eval_expr(target.obj, mod_key, env)
            if not isinstance(obj, GscStruct):
                raise GscRuntimeError(f"Cannot set field {target.field!r} on {obj!r}")
            obj.set_field(target.field, value)
            return
        if isinstance(target, IndexAccess):
            obj = self._eval_expr(target.obj, mod_key, env)
            idx = self._eval_expr(target.index, mod_key, env)
            if not isinstance(obj, GscArray):
                raise GscRuntimeError(f"Cannot assign index on {obj!r}")
            if value is UNDEFINED:
                obj._data.pop(idx, None)
            else:
                obj.set_item(idx, value)
            return
        raise GscRuntimeError(f"Invalid assignment target: {target!r}")

    def _eval_expr(self, expr: Any, mod_key: str, env: dict[str, Any]) -> Any:
        if isinstance(expr, VectorExpr):
            return GscArray(
                [
                    self._eval_expr(expr.x, mod_key, env),
                    self._eval_expr(expr.y, mod_key, env),
                    self._eval_expr(expr.z, mod_key, env),
                ]
            )
        if isinstance(expr, FuncPtrExpr):
            target_mod = self.normalize_module_key(expr.module_path) if expr.module_path else mod_key
            return GscFuncPtr(module_key=target_mod, func_name=expr.func_name.lower())
        if isinstance(expr, IndirectCallExpr):
            receiver = (
                self._eval_expr(expr.receiver, mod_key, env)
                if expr.receiver is not None
                else self._current_self
            )
            fn_val = self._eval_expr(expr.fn_expr, mod_key, env)
            eval_args = [self._eval_expr(a, mod_key, env) for a in expr.args]
            if expr.threaded:
                self._threads.append((receiver, repr(fn_val), eval_args))
                return UNDEFINED
            return self._invoke_ptr(receiver, fn_val, eval_args, expr.line)
        if isinstance(expr, ThreadCallExpr):
            eval_args = [self._eval_expr(a, mod_key, env) for a in expr.args]
            target_mod = expr.module_path if expr.module_path else mod_key
            self._threads.append((self._current_self, f"{target_mod}::{expr.func_name}", eval_args))
            return UNDEFINED
        if isinstance(expr, MethodCallExpr):
            receiver = self._eval_expr(expr.receiver, mod_key, env)
            eval_args = [self._eval_expr(a, mod_key, env) for a in expr.args]
            if expr.threaded:
                self._threads.append((receiver, expr.method_name, eval_args))
                return UNDEFINED
            m_lower = expr.method_name.lower()
            if self.async_driver is not None and is_async_primitive(m_lower):
                values = self.async_driver(receiver, m_lower, eval_args) or ()
                for target, value in zip(expr.args[1:], values):
                    self._write_target(target, value, mod_key, env)
                return UNDEFINED
            if "::" not in m_lower and m_lower in self.load_module(mod_key):
                return self.call_on(receiver, mod_key, m_lower, *eval_args)
            return self._exec_method(receiver, m_lower, eval_args, expr.line)
        if isinstance(expr, Literal):
            return expr.value
        if isinstance(expr, ArrayLiteral):
            return GscArray()
        if isinstance(expr, VarRef):
            return self._read_target(expr, mod_key, env)
        if isinstance(expr, FieldAccess):
            return self._read_target(expr, mod_key, env)
        if isinstance(expr, IndexAccess):
            return self._read_target(expr, mod_key, env)
        if isinstance(expr, AssignExpr):
            rhs = self._eval_expr(expr.value, mod_key, env)
            if expr.op == "=":
                self._write_target(expr.target, rhs, mod_key, env)
                return rhs
            cur = self._read_target(expr.target, mod_key, env)
            base_op = expr.op[0]
            new_val = self._eval_binary_op(base_op, cur, rhs)
            self._write_target(expr.target, new_val, mod_key, env)
            return new_val
        if isinstance(expr, PostfixUpdateExpr):
            cur = self._read_target(expr.target, mod_key, env)
            delta = 1 if expr.op == "++" else -1
            self._write_target(expr.target, cur + delta, mod_key, env)
            return cur
        if isinstance(expr, UnaryExpr):
            val = self._eval_expr(expr.operand, mod_key, env)
            if expr.op == "!":
                return not _waw_truthy(val)
            if expr.op == "-":
                return -val
            if expr.op == "+":
                return +val
            raise GscRuntimeError(f"Unsupported unary operator: {expr.op}")
        if isinstance(expr, BinaryExpr):
            if expr.op == "&&":
                if not _waw_truthy(self._eval_expr(expr.left, mod_key, env)):
                    return False
                return _waw_truthy(self._eval_expr(expr.right, mod_key, env))
            if expr.op == "||":
                if _waw_truthy(self._eval_expr(expr.left, mod_key, env)):
                    return True
                return _waw_truthy(self._eval_expr(expr.right, mod_key, env))
            left = self._eval_expr(expr.left, mod_key, env)
            right = self._eval_expr(expr.right, mod_key, env)
            return self._eval_binary_op(expr.op, left, right)
        if isinstance(expr, CallExpr):
            eval_args = [self._eval_expr(a, mod_key, env) for a in expr.args]
            if expr.module_path is not None:
                return self.call(expr.module_path, expr.func_name, *eval_args)
            handled, res = self._call_builtin(expr.func_name.lower(), eval_args, expr.line)
            if handled:
                return res
            return self.call(mod_key, expr.func_name, *eval_args)
        raise GscRuntimeError(f"Unsupported expression node: {expr!r}")

    def _eval_binary_op(self, op: str, left: Any, right: Any) -> Any:
        # WaW 1.7 GSC supports native 3-component vector arithmetic.
        l_vec = isinstance(left, GscArray) and left.size == 3
        r_vec = isinstance(right, GscArray) and right.size == 3
        if l_vec and r_vec and op in ("+", "-"):
            sign = 1.0 if op == "+" else -1.0
            return GscArray([float(left[i]) + sign * float(right[i]) for i in range(3)])
        if op == "*" and l_vec and isinstance(right, (int, float)) and not isinstance(right, bool):
            return GscArray([float(left[i]) * right for i in range(3)])
        if op == "*" and r_vec and isinstance(left, (int, float)) and not isinstance(left, bool):
            return GscArray([left * float(right[i]) for i in range(3)])
        if op == "/" and l_vec and isinstance(right, (int, float)) and not isinstance(right, bool):
            return GscArray([float(left[i]) / right for i in range(3)])
        if op == "+":
            if isinstance(left, str) or isinstance(right, str):
                return _waw_to_str(left) + _waw_to_str(right)
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            return left / right
        if op == "%":
            return left % right
        if op == "==":
            if left is UNDEFINED or right is UNDEFINED:
                return left is right
            return left == right
        if op == "!=":
            if left is UNDEFINED or right is UNDEFINED:
                return left is not right
            return left != right
        if op == "<":
            return left < right
        if op == "<=":
            return left <= right
        if op == ">":
            return left > right
        if op == ">=":
            return left >= right
        raise GscRuntimeError(f"Unsupported binary operator: {op}")

    def _exec_method(self, receiver: Any, method: str, args: list[Any], line: int) -> Any:
        if is_async_primitive(method):
            self._require_legacy_async(method, line)
        if method == "notify":
            self._record_notify(receiver, args)
        for registry in self.registries:
            if registry.methods is not None:
                handled, result = registry.methods(self, receiver, method, args, line)
                if handled:
                    return result
        if is_async_primitive(method) or method == "notify":
            return UNDEFINED
        if isinstance(receiver, FakeHudElem):
            if receiver.destroyed and method in ("settext", "setshader", "fadeovertime", "destroy"):
                raise GscRuntimeError(f"line {line}: {method} on destroyed HUD element")
            if method == "settext":
                receiver.set_text(_waw_to_str(args[0]))
                return UNDEFINED
            if method == "setshader":
                shader = _waw_to_str(args[0])
                width = int(args[1]) if len(args) > 1 else 0
                height = int(args[2]) if len(args) > 2 else 0
                receiver.set_shader(shader, width, height)
                return UNDEFINED
            if method == "setvalue":
                receiver.set_field("value", args[0])
                return UNDEFINED
            if method in ("scaleovertime", "moveovertime"):
                return UNDEFINED
            if method == "fadeovertime":
                receiver.fades.append(float(args[0]))
                return UNDEFINED
            if method == "destroy":
                receiver.destroy()
                return UNDEFINED
        if "::" in method:
            mod_path, fn_name = method.split("::", 1)
            return self.call_on(receiver, mod_path, fn_name, *args)
        if isinstance(receiver, FakeEntity):
            receiver.__dict__.setdefault("method_log", []).append(method)
        if method == "gettagorigin":
            return vars(receiver).get("tag_origins", {}).get(_waw_to_str(args[0]), UNDEFINED)
        if method == "attach":
            if isinstance(receiver, FakeEntity):
                receiver.__dict__.setdefault("attachments", []).append(
                    (_waw_to_str(args[0]) if args else "", _waw_to_str(args[1]) if len(args) > 1 else "")
                )
            return UNDEFINED
        if method == "detach":
            if isinstance(receiver, FakeEntity):
                part = (_waw_to_str(args[0]) if args else "", _waw_to_str(args[1]) if len(args) > 1 else "")
                attached = receiver.__dict__.setdefault("attachments", [])
                if part not in attached:
                    raise GscRuntimeError(f"line {line}: Detach of model {part} that is not attached")
                attached.remove(part)
            return UNDEFINED
        if method in ("hide", "show"):
            if isinstance(receiver, FakeEntity):
                receiver.hidden = method == "hide"
            return UNDEFINED
        if method == "setgoalpos":
            if isinstance(receiver, FakeEntity):
                receiver.__dict__.setdefault("goal_positions", []).append(tuple(float(args[0][i]) for i in range(3)))
            return UNDEFINED
        if method == "animscripted":
            if len(args) < 4 or args[3] is UNDEFINED:
                raise GscRuntimeError(f"line {line}: AnimScripted with an undefined anim")
            return UNDEFINED
        if method == "stopanimscripted":
            return UNDEFINED
        if method in ("enableinvulnerability", "disableinvulnerability", "useanimtree", "clearanim"):
            return UNDEFINED
        if method in ("setanim", "setanimknob", "setanimknobrestart"):
            if isinstance(receiver, FakeEntity):
                receiver.__dict__.setdefault("anim_calls", []).append(tuple(args))
                receiver.__dict__.setdefault("anim_log", []).append(_waw_to_str(args[0]) if args else "")
            return UNDEFINED
        if method == "setmodel":
            if isinstance(receiver, FakeEntity):
                receiver.set_field("model", _waw_to_str(args[0]) if args else "")
            return UNDEFINED
        if method == "allowmelee":
            if isinstance(receiver, FakeEntity):
                receiver.set_field("allow_melee", bool(args[0]) if args else True)
            return UNDEFINED
        if method in ("allowlean", "allowads", "allowsprint", "allowprone"):
            # Recorded as allow_lean / allow_ads / allow_sprint / allow_prone (the stock perk-bottle lock).
            if isinstance(receiver, FakeEntity):
                receiver.set_field("allow_" + method[len("allow"):], bool(args[0]) if args else True)
            return UNDEFINED
        if method in ("disableoffhandweapons", "enableoffhandweapons", "disableweaponcycling", "enableweaponcycling"):
            if isinstance(receiver, FakeEntity):
                field = "offhand_enabled" if "offhand" in method else "weapon_cycling_enabled"
                receiver.set_field(field, method.startswith("enable"))
            return UNDEFINED
        if method == "getstance":
            if isinstance(receiver, FakeEntity):
                return receiver.__dict__.get("stance", "stand")
            return "stand"
        if method == "setstance":
            if isinstance(receiver, FakeEntity) and args:
                receiver.stance = _waw_to_str(args[0])
            return UNDEFINED
        if method in ("hideviewmodel", "showviewmodel"):
            if isinstance(receiver, FakeEntity):
                receiver.set_field("viewmodel_hidden", method == "hideviewmodel")
            return UNDEFINED
        if method == "getplayerangles":
            if isinstance(receiver, FakeEntity):
                return receiver.get_field("angles")
            return UNDEFINED
        if method == "setshader":
            if isinstance(receiver, GscStruct):
                shader = _waw_to_str(args[0]) if len(args) > 0 else ""
                w = int(args[1]) if len(args) > 1 else 0
                h = int(args[2]) if len(args) > 2 else 0
                receiver.set_field("shader", shader)
                receiver.set_field("shader_w", w)
                receiver.set_field("shader_h", h)
            return UNDEFINED
        if method == "rotateroll":
            receiver.__dict__.setdefault("rotate_roll_calls", []).append(tuple(args))
            return UNDEFINED
        if method == "moveto":
            if isinstance(receiver, FakeEntity) and args:
                receiver.set_field("origin", args[0])
            return UNDEFINED
        if method == "dodamage":
            if isinstance(receiver, FakeEntity) and args:
                dmg = int(args[0])
                cur_hp = int(receiver.get_field("health")) if receiver.get_field("health") is not UNDEFINED else 100
                receiver.set_field("health", cur_hp - dmg)
                if "damage_events" not in receiver.__dict__:
                    receiver.damage_events = []
                receiver.damage_events.append((dmg, args[1] if len(args) > 1 else UNDEFINED, args[2] if len(args) > 2 else UNDEFINED))
            return UNDEFINED
        if method == "setmovespeedscale":
            if not isinstance(receiver, FakeEntity):
                raise GscRuntimeError(f"line {line}: SetMoveSpeedScale on non-entity {receiver!r}")
            scale = float(args[0]) if args else 1.0
            receiver.speed_scale_calls.append(scale)
            return UNDEFINED
        if method == "hasperk":
            if not isinstance(receiver, FakeEntity):
                return False
            perk = _waw_to_str(args[0]) if args else ""
            return receiver.has_perk(perk)
        if method == "getguid":
            return receiver.get_field("guid")
        if method == "getentitynumber":
            if isinstance(receiver, FakeEntity):
                return receiver._ent_num
            return 0
        if method == "iprintln":
            if not isinstance(receiver, FakeEntity) or not receiver.is_player:
                raise GscRuntimeError(f"line {line}: IPrintLn on non-player {receiver!r}")
            self.player_prints.append((receiver, _waw_to_str(args[0])))
            return UNDEFINED
        if method == "iprintlnbold":
            if not isinstance(receiver, FakeEntity) or not receiver.is_player:
                raise GscRuntimeError(f"line {line}: IPrintLnBold on non-player {receiver!r}")
            self.player_bold_prints.append((receiver, _waw_to_str(args[0])))
            return UNDEFINED
        if method == "playlocalsound":
            if not isinstance(receiver, FakeEntity) or not receiver.is_player:
                raise GscRuntimeError(f"line {line}: PlayLocalSound on non-player {receiver!r}")
            self.played_local_sounds.append((receiver, _waw_to_str(args[0])))
            return UNDEFINED
        if method == "clientsyssetstate":
            if not isinstance(receiver, FakeEntity):
                raise GscRuntimeError(f"line {line}: ClientSysSetState on non-entity {receiver!r}")
            receiver.set_field("client_system_" + _waw_to_str(args[0]), _waw_to_str(args[1]))
            return UNDEFINED
        if method == "setclientdvar":
            if not isinstance(receiver, FakeEntity):
                raise GscRuntimeError(f"line {line}: SetClientDvar on non-entity {receiver!r}")
            key = _waw_to_str(args[0]).lower() if len(args) > 0 else ""
            val = _waw_to_str(args[1]) if len(args) > 1 else ""
            receiver.client_dvars[key] = val
            return UNDEFINED
        if method == "openmenu":
            if not isinstance(receiver, FakeEntity):
                raise GscRuntimeError(f"line {line}: openMenu on non-entity {receiver!r}")
            menu = _waw_to_str(args[0]) if args else ""
            receiver.opened_menus.append(menu)
            return UNDEFINED
        if method == "closemenu":
            if not isinstance(receiver, FakeEntity):
                raise GscRuntimeError(f"line {line}: closeMenu on non-entity {receiver!r}")
            receiver.closed_menus += 1
            return UNDEFINED
        if method == "setcursorhint":
            if isinstance(receiver, FakeEntity):
                receiver.cursor_hint = _waw_to_str(args[0]) if args else ""
            return UNDEFINED
        if method == "sethintstring":
            if isinstance(receiver, FakeEntity):
                receiver.hint_string = _waw_to_str(args[0]) if args else ""
            return UNDEFINED
        if method == "delete":
            if isinstance(receiver, FakeEntity):
                receiver.deleted = True
            return UNDEFINED
        if method == "getcurrentweapon":
            if isinstance(receiver, FakeEntity):
                return receiver.current_weapon
            return "none"
        if method == "hasweapon":
            if isinstance(receiver, FakeEntity):
                w = _waw_to_str(args[0]).lower() if args else ""
                return w in receiver.weapons
            return False
        if method == "getweaponslistprimaries":
            if isinstance(receiver, FakeEntity):
                item_only = {"bz_portal_grenade", "bz_blade_boomerang", "bz_war_club", "bz_war_club_pap", "mine_bouncing_betty", "zombie_bowie_flourish"}

                def is_item(w: Any) -> bool:
                    # Stock perk bottles are inventoryType item: never a primary.
                    return str(w).lower() in item_only or str(w).lower().startswith("zombie_perk_bottle_")

                primaries = receiver.__dict__.get("primary_weapons")
                if isinstance(primaries, (list, tuple, set)):
                    return GscArray([w for w in primaries if not is_item(w)])
                if receiver.weapons:
                    return GscArray(sorted(w for w in receiver.weapons if not is_item(w)))
                if receiver.current_weapon and receiver.current_weapon != "none" and receiver.current_weapon.lower() not in item_only:
                    return GscArray([receiver.current_weapon])
            return GscArray([])
        if method == "setactionslot":
            if isinstance(receiver, FakeEntity) and len(args) >= 3:
                slots = receiver.__dict__.setdefault("action_slots", {})
                slots[int(args[0])] = (_waw_to_str(args[1]), _waw_to_str(args[2]))
            return UNDEFINED
        if method == "getweaponslist":
            if isinstance(receiver, FakeEntity):
                if receiver.weapons:
                    return GscArray(sorted(receiver.weapons))
                if receiver.current_weapon and receiver.current_weapon != "none":
                    return GscArray([receiver.current_weapon])
            return GscArray([])
        if method in ("setperk", "unsetperk"):
            if isinstance(receiver, FakeEntity) and args:
                perk = _waw_to_str(args[0]).lower()
                if method == "setperk":
                    receiver.give_perk(perk)
                else:
                    receiver._perks.discard(perk)
            return UNDEFINED
        if method == "giveweapon":
            if isinstance(receiver, FakeEntity) and args:
                receiver.give_weapon(_waw_to_str(args[0]))
            return UNDEFINED
        if method == "takeallweapons":
            if isinstance(receiver, FakeEntity):
                receiver.weapons.clear()
                receiver.current_weapon = "none"
            return UNDEFINED
        if method == "takeweapon":
            if isinstance(receiver, FakeEntity) and args:
                w = _waw_to_str(args[0]).lower()
                receiver.weapons.discard(w)
                if w.startswith("zombie_perk_bottle_") and receiver.current_weapon == w:
                    # Taking the held bottle leaves empty hands (the engine raises nothing by itself).
                    receiver.current_weapon = "none"
            return UNDEFINED
        if method == "switchtoweapon":
            if isinstance(receiver, FakeEntity) and args:
                receiver.current_weapon = _waw_to_str(args[0]).lower()
            return UNDEFINED
        if method in ("givemaxammo", "setweaponammoclip", "setweaponammostock"):
            if isinstance(receiver, FakeEntity) and args:
                w = _waw_to_str(args[0]).lower()
                if method == "setweaponammoclip" and len(args) > 1:
                    if "weapon_clips" not in receiver.__dict__:
                        receiver.weapon_clips = {}
                    receiver.weapon_clips[w] = int(args[1])
                elif method == "setweaponammostock" and len(args) > 1:
                    if "weapon_stocks" not in receiver.__dict__:
                        receiver.weapon_stocks = {}
                    receiver.weapon_stocks[w] = int(args[1])
            return UNDEFINED
        if method == "getweaponammoclip":
            if isinstance(receiver, FakeEntity) and args:
                w = _waw_to_str(args[0]).lower()
                return receiver.__dict__.get("weapon_clips", {}).get(w, 0)
            return 0
        if method == "getweaponammostock":
            if isinstance(receiver, FakeEntity) and args:
                w = _waw_to_str(args[0]).lower()
                return receiver.__dict__.get("weapon_stocks", {}).get(w, 0)
            return 0
        if method == "settext":
            if isinstance(receiver, GscStruct):
                receiver.set_field("text", _waw_to_str(args[0]) if args else "")
            return UNDEFINED
        if method == "destroy":
            if isinstance(receiver, GscStruct):
                receiver.set_field("destroyed", True)
            return UNDEFINED
        if method == "getcurrentoffhand":
            if isinstance(receiver, FakeEntity):
                return receiver.__dict__.get("current_offhand", "stielhandgranate")
            return "stielhandgranate"
        if method == "isonground":
            if isinstance(receiver, FakeEntity):
                return bool(receiver.__dict__.get("on_ground", True))
            return True
        if method == "getvelocity":
            if isinstance(receiver, FakeEntity):
                vel = receiver.__dict__.get("velocity", (0.0, 0.0, 0.0))
                return GscArray(list(vel))
            return GscArray([0.0, 0.0, 0.0])
        if method == "setvelocity":
            if isinstance(receiver, FakeEntity) and args:
                receiver.velocity = args[0]
            return UNDEFINED
        if method == "setcontents":
            if isinstance(receiver, FakeEntity) and args:
                old = receiver.__dict__.get("contents", 1)
                receiver.contents = int(args[0])
                return old
            return 1
        if method == "notsolid":
            if isinstance(receiver, FakeEntity):
                receiver.not_solid = True
            return UNDEFINED
        if method == "playerads":
            if isinstance(receiver, FakeEntity):
                return float(receiver.__dict__.get("ads_fraction", 0.0))
            return 0.0
        if method == "notifyoncommand":
            if isinstance(receiver, FakeEntity) and len(args) >= 2:
                if "notify_commands" not in receiver.__dict__:
                    receiver.notify_commands = []
                receiver.notify_commands.append((_waw_to_str(args[0]), _waw_to_str(args[1])))
            return UNDEFINED
        if method == "usebuttonpressed":
            if isinstance(receiver, FakeEntity):
                return receiver.use_pressed
            return False
        if method == "istouching":
            # Tests list what a player stands in: player.__dict__["touching"] = [entity, ...].
            if isinstance(receiver, FakeEntity) and args:
                return any(t is args[0] for t in receiver.__dict__.get("touching", []))
            return False
        if method == "setblur":
            if isinstance(receiver, FakeEntity):
                receiver.__dict__.setdefault("blur_calls", []).append(tuple(float(a) for a in args))
            return UNDEFINED
        if method == "setorigin":
            if isinstance(receiver, FakeEntity) and args:
                receiver.set_field("origin", args[0])
            return UNDEFINED
        raise GscRuntimeError(f"line {line}: unsupported method {method!r} on {receiver!r}")


class BzGscRuntime(GscRuntime):
    """Compatibility preset for existing synchronous Base Zombies tests."""

    def __init__(self, mod_root: Path, dvars: FakeDvarStore | None = None, **options: Any) -> None:
        options.setdefault("legacy_noop_async", True)
        super().__init__(mod_root, dvars, **options)
