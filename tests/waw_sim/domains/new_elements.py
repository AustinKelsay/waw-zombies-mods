"""Builtin doubles for new elements contracts."""

from __future__ import annotations

from pathlib import Path
from typing import Any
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


class ElemNewFakeEntity(FakeEntity):
    """Extends FakeEntity with eye/angles, zombie movement rate, and damage logs."""

    def __init__(
        self,
        name: str = "player_0",
        ent_num: int = 0,
        is_player: bool = True,
        origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
        angles: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ) -> None:
        super().__init__(name=name, ent_num=ent_num, is_player=is_player)
        self.set_field("origin", GscArray([origin[0], origin[1], origin[2]]))
        self.angles: tuple[float, float, float] = angles
        self.eye_offset_z: float = 60.0 if is_player else 48.0
        self.damage_events: list[dict[str, Any]] = []
        if not is_player:
            self.set_field("moveplaybackrate", 1.0)


def _functions(runtime, name_lower: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if name_lower == "getaispeciesarray":
        return True, GscArray([z for z in runtime.ai_enemies if not z.deleted])
    if name_lower == "loadfx":
        path = _waw_to_str(args[0]) if args else ""
        runtime.loaded_fx.append(path)
        return True, f"fx_handle:{path}"
    if name_lower == "playfx":
        fx_handle = args[0] if len(args) > 0 else UNDEFINED
        origin = args[1] if len(args) > 1 else UNDEFINED
        runtime.played_fx.append((fx_handle, origin))
        return True, UNDEFINED
    if name_lower == "playfxontag":
        fx_handle = args[0] if len(args) > 0 else UNDEFINED
        ent = args[1] if len(args) > 1 else UNDEFINED
        tag = _waw_to_str(args[2]) if len(args) > 2 else ""
        runtime.played_fx_on_tag.append((fx_handle, ent, tag))
        return True, UNDEFINED
    if name_lower == "playsoundatposition":
        alias = _waw_to_str(args[0]) if len(args) > 0 else ""
        origin = args[1] if len(args) > 1 else UNDEFINED
        runtime.played_sounds_at_pos.append((alias, origin))
        return True, UNDEFINED
    if name_lower == "spawnfx":
        fx_handle = args[0] if len(args) > 0 else UNDEFINED
        origin = args[1] if len(args) > 1 else GscArray([0, 0, 0])
        ent = FakeEntity(
            name="fx_entity",
            ent_num=500 + len(runtime.spawned_fx_entities),
            is_player=False,
        )
        ent.classname = "script_fx"
        ent.set_field("classname", "script_fx")
        ent.set_field("fx_handle", fx_handle)
        ent.set_field("origin", origin)
        runtime.spawned_fx_entities.append(ent)
        runtime.spawned_entities.append(ent)
        return True, ent
    if name_lower == "triggerfx":
        ent = args[0] if args else UNDEFINED
        if isinstance(ent, FakeEntity):
            ent.set_field("triggered", True)
            runtime.triggered_fx_entities.append(ent)
        return True, UNDEFINED
    if name_lower == "anglestoforward":
        ang = args[0] if args else GscArray([0.0, 0.0, 0.0])
        pitch = math.radians(float(ang[0]))
        yaw = math.radians(float(ang[1]))
        cp = math.cos(pitch)
        sp = math.sin(pitch)
        cy = math.cos(yaw)
        sy = math.sin(yaw)
        return True, GscArray([cp * cy, cp * sy, -sp])
    if name_lower == "bullettrace":
        start = args[0] if len(args) > 0 else GscArray([0, 0, 0])
        end = args[1] if len(args) > 1 else GscArray([0, 0, 0])
        hit_chars = args[2] if len(args) > 2 else False
        ignore = args[3] if len(args) > 3 else UNDEFINED
        runtime.bullet_trace_calls.append((start, end, hit_chars, ignore))
        return False, UNDEFINED
    return False, UNDEFINED


def _methods(runtime, receiver: Any, method: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if isinstance(receiver, ElemNewFakeEntity):
        if method == "geteye":
            org = receiver.get_field("origin")
            return True, GscArray(
                [float(org[0]), float(org[1]), float(org[2]) + receiver.eye_offset_z]
            )
        if method == "getplayerangles":
            return True, GscArray(list(receiver.angles))
        if method == "dodamage":
            dmg = int(args[0]) if len(args) > 0 else 0
            pos = args[1] if len(args) > 1 else UNDEFINED
            attacker = args[2] if len(args) > 2 else UNDEFINED
            receiver.damage_events.append(
                {"damage": dmg, "pos": pos, "attacker": attacker}
            )
            cur_hp = int(receiver.get_field("health"))
            receiver.set_field("health", max(0, cur_hp - dmg))
            return True, UNDEFINED
    return False, UNDEFINED


def _initialize(runtime) -> None:
    runtime.ai_enemies: list[ElemNewFakeEntity] = []
    runtime.loaded_fx: list[str] = []
    runtime.played_fx: list[tuple[Any, Any]] = []
    runtime.played_fx_on_tag: list[tuple[Any, Any, str]] = []
    runtime.played_sounds_at_pos: list[tuple[str, Any]] = []
    runtime.spawned_fx_entities: list[FakeEntity] = []
    runtime.triggered_fx_entities: list[FakeEntity] = []
    runtime.bullet_trace_calls: list[tuple[Any, Any, Any, Any]] = []


NEW_ELEMENTS_BUILTINS = BuiltinRegistry(functions=_functions, methods=_methods, initialize=_initialize)


class ElemNewGscRuntime(BzGscRuntime):
    """Extends BzGscRuntime with WaW 1.7 FX, AI, and eye/angle trace builtins."""

    def __init__(self, mod_root: Path, dvars: FakeDvarStore | None = None) -> None:
        super().__init__(mod_root, dvars, registries=(NEW_ELEMENTS_BUILTINS,))
