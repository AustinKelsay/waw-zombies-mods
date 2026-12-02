"""Builtin doubles for classes contracts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import (
    BuiltinRegistry,
    BzGscRuntime,
    FakeDvarStore,
    FakeEntity,
    GscArray,
    UNDEFINED,
    _waw_to_str,
)


class ClassFakeEntity(FakeEntity):
    """Extended FakeEntity supporting velocity, ammo, grenades, contents, and damage."""

    def __init__(
        self,
        name: str = "player_0",
        ent_num: int = 0,
        is_player: bool = True,
        origin: tuple[float, float, float] = (0.0, 0.0, 64.0),
    ) -> None:
        super().__init__(name=name, ent_num=ent_num, is_player=is_player)
        self.set_field("origin", GscArray([origin[0], origin[1], origin[2]]))
        self.velocity: list[float] = [0.0, 0.0, 0.0]
        self.velocity_calls: list[tuple[float, float, float]] = []
        self.on_ground: bool = True
        self.stance: str = "stand"
        self.melee_pressed: bool = False
        self.ammo_stock: dict[str, int] = {}
        self.ammo_clip: dict[str, int] = {}
        self.contents: int = 16777216  # Realistic non-zero WaW actor contents bitmask
        self.contents_history: list[int] = []
        self.damage_taken: list[tuple[int, Any, Any]] = []
        self.notifies: list[str] = []

    def set_origin(self, x: float, y: float, z: float) -> None:
        self.set_field("origin", GscArray([x, y, z]))

    def set_velocity(self, vx: float, vy: float, vz: float) -> None:
        self.velocity = [float(vx), float(vy), float(vz)]


def _functions(runtime, name_lower: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if name_lower == "loadfx":
        path = _waw_to_str(args[0]) if args else ""
        runtime.load_fx_calls.append(path)
        return True, f"fx:{path}"
    if name_lower == "playfx":
        pos = args[1]
        runtime.played_fx.append((args[0], (float(pos[0]), float(pos[1]), float(pos[2]))))
        return True, UNDEFINED
    if name_lower == "playsoundatposition":
        runtime.played_sounds_at_pos.append(_waw_to_str(args[0]))
        return True, UNDEFINED
    if name_lower == "earthquake":
        runtime.earthquakes.append(tuple(args))
        return True, UNDEFINED
    if name_lower == "getaispeciesarray":
        return True, GscArray(list(runtime.zombies))
    if name_lower == "weaponclipsize":
        weap = _waw_to_str(args[0]).lower() if args else ""
        return True, runtime.weapon_clip_sizes.get(weap, 30)
    if name_lower == "weaponmaxammo":
        weap = _waw_to_str(args[0]).lower() if args else ""
        return True, runtime.weapon_max_ammo.get(weap, 240)
    return False, UNDEFINED


def _methods(runtime, receiver: Any, method: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if method == "notsolid" and getattr(receiver, "classname", "") != "script_model":
        raise AssertionError("Forbidden NotSolid() call! Must use SetContents(0)/restore instead.")
    if isinstance(receiver, ClassFakeEntity):
        if method == "getvelocity":
            return True, GscArray(list(receiver.velocity))
        if method == "setvelocity":
            vec = args[0]
            v = (float(vec[0]), float(vec[1]), float(vec[2]))
            receiver.velocity = [v[0], v[1], v[2]]
            receiver.velocity_calls.append(v)
            return True, UNDEFINED
        if method == "isonground":
            return True, receiver.on_ground
        if method == "getstance":
            return True, receiver.stance
        if method == "meleebuttonpressed":
            return True, receiver.melee_pressed
        if method == "ismeleeing":
            meleeing = getattr(receiver, "meleeing", None)
            return True, receiver.melee_pressed if meleeing is None else meleeing
        if method == "getweaponammostock":
            w = _waw_to_str(args[0]).lower() if args else ""
            return True, receiver.ammo_stock.get(w, 0)
        if method == "setweaponammostock":
            w = _waw_to_str(args[0]).lower()
            amt = int(args[1])
            receiver.ammo_stock[w] = amt
            return True, UNDEFINED
        if method == "getweaponammoclip":
            w = _waw_to_str(args[0]).lower() if args else ""
            return True, receiver.ammo_clip.get(w, 0)
        if method == "setweaponammoclip":
            w = _waw_to_str(args[0]).lower()
            amt = int(args[1])
            receiver.ammo_clip[w] = amt
            return True, UNDEFINED
        if method == "giveweapon":
            w = _waw_to_str(args[0]).lower()
            receiver.give_weapon(w)
            return True, UNDEFINED
        if method == "setcontents":
            prev = receiver.contents
            new_val = int(args[0])
            receiver.contents = new_val
            receiver.contents_history.append(new_val)
            return True, prev
        if method == "dodamage":
            dmg = int(args[0])
            origin = args[1] if len(args) > 1 else UNDEFINED
            attacker = args[2] if len(args) > 2 else UNDEFINED
            receiver.damage_taken.append((dmg, origin, attacker))
            cur_hp = int(receiver.get_field("health"))
            receiver.set_field("health", cur_hp - dmg)
            return True, UNDEFINED
        if method == "notify":
            evt = _waw_to_str(args[0]) if args else ""
            receiver.notifies.append(evt)
            return True, UNDEFINED
    return False, UNDEFINED


def _initialize(runtime) -> None:
    runtime.zombies: list[ClassFakeEntity] = []
    runtime.load_fx_calls: list[str] = []
    runtime.played_fx: list[tuple[Any, tuple[float, float, float]]] = []
    runtime.played_sounds_at_pos: list[str] = []
    runtime.earthquakes: list[tuple[Any, ...]] = []
    runtime.weapon_clip_sizes: dict[str, int] = {
        "thompson": 20,
        "colt": 8,
        "browning": 100,
        "stg44": 30,
    }
    runtime.weapon_max_ammo: dict[str, int] = {
        "thompson": 200,
        "colt": 80,
        "browning": 500,
        "stg44": 180,
    }


CLASSES_BUILTINS = BuiltinRegistry(functions=_functions, methods=_methods, initialize=_initialize)


class BzClassesRuntime(BzGscRuntime):
    """Extended BzGscRuntime adding WaW 1.7 class-related engine builtins & methods."""

    def __init__(self, mod_root: Path, dvars: FakeDvarStore | None = None) -> None:
        super().__init__(mod_root, dvars, registries=(CLASSES_BUILTINS,))
