"""Builtin doubles for special weapons contracts."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
import math

from .. import (
    BuiltinRegistry,
    BzGscRuntime,
    FakeDvarStore,
    FakeEntity,
    GscArray,
    UNDEFINED,
    _waw_to_str,
)


class SpecialFakeEntity(FakeEntity):
    """Extends FakeEntity with aim, movement, linkage, transport, and command logs."""

    def __init__(self, name: str = "player_0", ent_num: int = 0, is_player: bool = True) -> None:
        super().__init__(name=name, ent_num=ent_num, is_player=is_player)
        self.set_field("origin", GscArray([0.0, 0.0, 0.0]))
        self.set_field("angles", GscArray([0.0, 0.0, 0.0]))
        self.eye_offset_z: float = 60.0
        self.damage_events: list[dict[str, Any]] = []
        self.origin_history: list[tuple[float, float, float]] = []
        self.notify_commands: list[tuple[str, str]] = []
        self.transported_calls: list[float] = []
        self.not_solid: bool = False
        self.linked_to: Any = None
        self.move_calls: list[tuple[tuple[float, float, float], float]] = []
        self.rotate_yaw_calls: list[tuple[float, float]] = []
        self.rotate_roll_calls: list[tuple[float, float]] = []
        self.delete_count: int = 0
        self.ads_pressed: bool = False

    def set_pos(self, x: float, y: float, z: float) -> None:
        self.set_field("origin", GscArray([float(x), float(y), float(z)]))

    def get_pos(self) -> tuple[float, float, float]:
        org = self.get_field("origin")
        return (float(org[0]), float(org[1]), float(org[2]))

    def set_angles(self, pitch: float, yaw: float, roll: float = 0.0) -> None:
        self.set_field("angles", GscArray([float(pitch), float(yaw), float(roll)]))


def _functions(runtime, name_lower: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if name_lower == "loadfx":
        fx_path = _waw_to_str(args[0]) if args else ""
        runtime.load_fx_calls.append(fx_path)
        return True, f"fx:{fx_path}"
    if name_lower == "playfx":
        fx_id = args[0] if len(args) > 0 else UNDEFINED
        pos = args[1] if len(args) > 1 else GscArray([0, 0, 0])
        runtime.played_fx.append({"fx": fx_id, "pos": (float(pos[0]), float(pos[1]), float(pos[2]))})
        return True, UNDEFINED
    if name_lower == "playsoundatposition":
        alias = _waw_to_str(args[0]) if len(args) > 0 else ""
        pos = args[1] if len(args) > 1 else GscArray([0, 0, 0])
        runtime.played_sounds_at_pos.append(
            {"alias": alias, "pos": (float(pos[0]), float(pos[1]), float(pos[2]))}
        )
        return True, UNDEFINED
    if name_lower == "spawnfx":
        fx_id = args[0] if len(args) > 0 else UNDEFINED
        pos = args[1] if len(args) > 1 else GscArray([0, 0, 0])
        ent = SpecialFakeEntity(
            name="script_fx",
            ent_num=600 + len(runtime.spawned_fx_entities),
            is_player=False,
        )
        ent.classname = "script_fx"
        ent.set_field("classname", "script_fx")
        ent.set_field("fx_handle", fx_id)
        ent.set_field("origin", pos)
        runtime.spawned_fx_entities.append(ent)
        runtime.spawned_entities.append(ent)
        runtime.spawned_special_ents.append(ent)
        return True, ent
    if name_lower == "triggerfx":
        ent = args[0] if args else UNDEFINED
        if isinstance(ent, SpecialFakeEntity):
            ent.set_field("triggered", True)
            runtime.triggered_fx_entities.append(ent)
        return True, UNDEFINED
    if name_lower == "earthquake":
        scale = float(args[0]) if len(args) > 0 else 0.0
        duration = float(args[1]) if len(args) > 1 else 0.0
        source = args[2] if len(args) > 2 else GscArray([0, 0, 0])
        radius = float(args[3]) if len(args) > 3 else 0.0
        runtime.earthquakes.append(
            {
                "scale": scale,
                "duration": duration,
                "source": (float(source[0]), float(source[1]), float(source[2])),
                "radius": radius,
            }
        )
        return True, UNDEFINED
    if name_lower == "anglestoforward":
        ang = args[0] if args else GscArray([0.0, 0.0, 0.0])
        pitch = math.radians(float(ang[0]))
        yaw = math.radians(float(ang[1]))
        fx = math.cos(pitch) * math.cos(yaw)
        fy = math.cos(pitch) * math.sin(yaw)
        fz = -math.sin(pitch)
        return True, GscArray([fx, fy, fz])
    if name_lower == "anglestoright":
        ang = args[0] if args else GscArray([0.0, 0.0, 0.0])
        yaw = math.radians(float(ang[1]))
        return True, GscArray([math.sin(yaw), -math.cos(yaw), 0.0])
    if name_lower == "getaispeciesarray":
        return True, GscArray([z for z in runtime.ai_enemies if not z.deleted])
    if name_lower == "spawn":
        classname = _waw_to_str(args[0]) if args else "script_origin"
        ent = SpecialFakeEntity(
            name=classname,
            ent_num=200 + len(runtime.spawned_entities),
            is_player=False,
        )
        ent.classname = classname
        ent.set_field("classname", classname)
        if len(args) > 1:
            ent.set_field("origin", args[1])
        runtime.spawned_entities.append(ent)
        runtime.spawned_special_ents.append(ent)
        return True, ent
    if name_lower == "bullettrace":
        start = args[0] if len(args) > 0 else GscArray([0.0, 0.0, 0.0])
        end = args[1] if len(args) > 1 else GscArray([0.0, 0.0, 0.0])
        hit_chars = bool(args[2]) if len(args) > 2 else False
        ignore_ent = args[3] if len(args) > 3 else UNDEFINED
        trace = GscArray()
        if runtime.trace_handler is not None:
            res = runtime.trace_handler(start, end, hit_chars, ignore_ent)
            for k, v in res.items():
                trace.set_item(k, v)
            return True, trace
        if runtime.bullet_trace_fn is not None:
            res = runtime.bullet_trace_fn(start, end)
            for k, v in res.items():
                trace.set_item(k, v)
            return True, trace
        # Default: unobstructed horizontal traces (fraction=1.0), downward floor traces hit z=0
        if float(end[2]) < float(start[2]) - 50.0 and abs(float(end[0]) - float(start[0])) < 1.0 and abs(float(end[1]) - float(start[1])) < 1.0:
            trace.set_item("fraction", 0.25)
            trace.set_item("position", GscArray([float(start[0]), float(start[1]), 0.0]))
        elif getattr(runtime, "trace_passed_fn", None) is not None and not runtime.trace_passed_fn(start, end):
            # What fails BulletTracePassed() is a wall to this trace too, unless a test says otherwise.
            trace.set_item("fraction", 0.5)
            trace.set_item("position", GscArray([(float(start[k]) + float(end[k])) / 2 for k in range(3)]))
        else:
            trace.set_item("fraction", 1.0)
            trace.set_item("position", GscArray([float(end[0]), float(end[1]), float(end[2])]))
        return True, trace
    return False, UNDEFINED


def _methods(runtime, receiver: Any, method: str, args: list[Any], line: int) -> tuple[bool, Any]:

    if isinstance(receiver, SpecialFakeEntity):
        if method == "geteye":
            x, y, z = receiver.get_pos()
            return True, GscArray([x, y, z + receiver.eye_offset_z])
        if method == "adsbuttonpressed":
            return True, bool(receiver.ads_pressed)
        if method == "getplayerangles":
            ang = receiver.get_field("angles")
            if ang is UNDEFINED:
                return True, GscArray([0.0, 0.0, 0.0])
            return True, ang
        if method == "setplayerangles":
            if args:
                receiver.set_field("angles", args[0])
            return True, UNDEFINED
        if method in ("setorigin", "forceteleport"):
            if args:
                if method == "setorigin" and not receiver.is_player:
                    raise RuntimeError(f"WaW 1.7 forbids SetOrigin() on AI actor {receiver}; use ForceTeleport()")
                pos = args[0]
                receiver.set_field("origin", GscArray([float(pos[0]), float(pos[1]), float(pos[2])]))
                receiver.origin_history.append((float(pos[0]), float(pos[1]), float(pos[2])))
                if method == "forceteleport" and len(args) > 1:
                    receiver.set_field("angles", args[1])
            return True, UNDEFINED
        if method == "notsolid":
            receiver.not_solid = True
            return True, UNDEFINED
        if method == "linkto":
            receiver.linked_to = args[0] if args else None
            return True, UNDEFINED
        if method == "unlink":
            receiver.linked_to = None
            return True, UNDEFINED
        if method == "moveto":
            pos = args[0] if len(args) > 0 else GscArray([0.0, 0.0, 0.0])
            dur = float(args[1]) if len(args) > 1 else 0.05
            receiver.set_field("origin", GscArray([float(pos[0]), float(pos[1]), float(pos[2])]))
            receiver.move_calls.append(((float(pos[0]), float(pos[1]), float(pos[2])), dur))
            return True, UNDEFINED
        if method == "rotateyaw":
            deg = float(args[0]) if len(args) > 0 else 0.0
            dur = float(args[1]) if len(args) > 1 else 0.05
            receiver.rotate_yaw_calls.append((deg, dur))
            return True, UNDEFINED
        if method == "rotateroll":
            deg = float(args[0]) if len(args) > 0 else 0.0
            dur = float(args[1]) if len(args) > 1 else 0.05
            receiver.rotate_roll_calls.append((deg, dur))
            return True, UNDEFINED
        if method == "notifyoncommand":
            ev = _waw_to_str(args[0]) if len(args) > 0 else ""
            cmd = _waw_to_str(args[1]) if len(args) > 1 else ""
            receiver.notify_commands.append((ev, cmd))
            return True, UNDEFINED
        if method == "settransported":
            dur = float(args[0]) if len(args) > 0 else 1.5
            receiver.transported_calls.append(dur)
            return True, UNDEFINED
        if method == "playsound":
            return True, UNDEFINED
        if method == "delete":
            receiver.deleted = True
            receiver.delete_count += 1
            return True, UNDEFINED
        if method == "dodamage":
            dmg = int(args[0]) if len(args) > 0 else 0
            pos = args[1] if len(args) > 1 else UNDEFINED
            attacker = args[2] if len(args) > 2 else UNDEFINED
            receiver.damage_events.append({"damage": dmg, "pos": pos, "attacker": attacker})
            cur_hp = int(receiver.get_field("health"))
            receiver.set_field("health", max(0, cur_hp - dmg))
            return True, UNDEFINED

    return False, UNDEFINED


def _initialize(runtime) -> None:
    runtime.ai_enemies: list[SpecialFakeEntity] = []
    runtime.earthquakes: list[dict[str, Any]] = []
    runtime.played_fx: list[dict[str, Any]] = []
    runtime.played_sounds_at_pos: list[dict[str, Any]] = []
    runtime.spawned_fx_entities: list[SpecialFakeEntity] = []
    runtime.triggered_fx_entities: list[SpecialFakeEntity] = []
    runtime.load_fx_calls: list[str] = []
    runtime.trace_handler: Callable[[GscArray, GscArray, bool, Any], dict[str, Any]] | None = None
    runtime.spawned_special_ents: list[SpecialFakeEntity] = []


SPECIAL_WEAPONS_BUILTINS = BuiltinRegistry(functions=_functions, methods=_methods, initialize=_initialize)


class SpecialWeaponsGscRuntime(BzGscRuntime):
    """Extends BzGscRuntime with WaW 1.7 FX, Earthquake, vector, trace, and entity builtins."""

    def __init__(self, mod_root: Path, dvars: FakeDvarStore | None = None) -> None:
        super().__init__(mod_root, dvars, registries=(SPECIAL_WEAPONS_BUILTINS,))
