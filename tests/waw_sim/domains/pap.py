"""Builtin doubles for pap contracts."""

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


class PapFakeEntity(FakeEntity):
    """Extends FakeEntity with weapon inventory, ammo stocks, and damage logs."""

    def __init__(self, name: str = "player_0", ent_num: int = 0, is_player: bool = True) -> None:
        super().__init__(name=name, ent_num=ent_num, is_player=is_player)
        self.set_field("origin", GscArray([0, 0, 0]))
        self.weapon_stock: dict[str, int] = {}
        self.max_ammo_calls: list[str] = []
        self.switch_calls: list[str] = []
        self.taken_weapons: list[str] = []
        self.given_weapons: list[str] = []
        self.damage_events: list[dict[str, Any]] = []

    def give_weapon(self, weapon: str, make_current: bool = False, stock: int | None = None) -> None:
        super().give_weapon(weapon, make_current=make_current)
        norm = weapon.lower()
        self.given_weapons.append(norm)
        if stock is not None:
            self.weapon_stock[norm] = stock
        elif norm not in self.weapon_stock:
            self.weapon_stock[norm] = 100


def _functions(runtime, name_lower: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if name_lower == "weaponmaxammo":
        weap = _waw_to_str(args[0]).lower() if args else ""
        return True, runtime.weapon_max_ammo.get(weap, 120)
    if name_lower == "getaispeciesarray":
        return True, GscArray([z for z in runtime.ai_enemies if not z.deleted])
    if name_lower == "playsoundatposition":
        snd = _waw_to_str(args[0]) if len(args) > 0 else ""
        pos = args[1] if len(args) > 1 else UNDEFINED
        runtime.sound_positions.append((snd, pos))
        return True, UNDEFINED
    if name_lower == "playfx":
        fx = args[0] if len(args) > 0 else UNDEFINED
        pos = args[1] if len(args) > 1 else UNDEFINED
        runtime.played_fx.append((fx, pos))
        return True, UNDEFINED
    if name_lower == "getent":
        val = _waw_to_str(args[0]).lower() if len(args) > 0 else ""
        key = _waw_to_str(args[1]).lower() if len(args) > 1 else ""
        matches = runtime.world_entities.get((key, val), [])
        return True, (matches[0] if matches else UNDEFINED)
    return False, UNDEFINED


def _methods(runtime, receiver: Any, method: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if method == "playsound":
        snd = _waw_to_str(args[0]) if args else ""
        runtime.played_sounds.append((receiver, snd))
        return True, UNDEFINED

    if isinstance(receiver, PapFakeEntity):
        if method == "takeweapon":
            w = _waw_to_str(args[0]).lower() if args else ""
            receiver.weapons.discard(w)
            receiver.taken_weapons.append(w)
            if receiver.current_weapon == w:
                receiver.current_weapon = next(iter(receiver.weapons), "none")
            return True, UNDEFINED
        if method == "giveweapon":
            w = _waw_to_str(args[0]).lower() if args else ""
            receiver.weapons.add(w)
            receiver.given_weapons.append(w)
            if w not in receiver.weapon_stock:
                receiver.weapon_stock[w] = runtime.weapon_max_ammo.get(w, 120)
            return True, UNDEFINED
        if method == "givemaxammo":
            w = _waw_to_str(args[0]).lower() if args else ""
            receiver.max_ammo_calls.append(w)
            receiver.weapon_stock[w] = runtime.weapon_max_ammo.get(w, 120)
            return True, UNDEFINED
        if method == "switchtoweapon":
            w = _waw_to_str(args[0]).lower() if args else ""
            receiver.current_weapon = w
            receiver.switch_calls.append(w)
            return True, UNDEFINED
        if method == "getweaponammostock":
            w = _waw_to_str(args[0]).lower() if args else ""
            return True, receiver.weapon_stock.get(w, 0)
        if method == "setweaponammostock":
            w = _waw_to_str(args[0]).lower() if len(args) > 0 else ""
            amt = int(args[1]) if len(args) > 1 else 0
            receiver.weapon_stock[w] = amt
            return True, UNDEFINED
        if method == "getweaponslistprimaries":
            return True, GscArray(sorted(receiver.weapons))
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
    runtime.weapon_max_ammo: dict[str, int] = {
        "colt": 80,
        "thompson": 200,
        "thompson_upgraded": 220,
        "stg44": 180,
        "stg44_upgraded": 240,
        "zombie_ppsh": 355,
        "zombie_ppsh_upgraded": 700,
        "ray_gun": 160,
        "ray_gun_upgraded": 200,
        "kar98k": 60,
        "bz_acid_sprayer": 120,
        "bz_cryo_cannon": 96,
        "bz_multi_crossbow": 36,
        "bz_blade_boomerang": 20,
    }
    runtime.ai_enemies: list[PapFakeEntity] = []
    runtime.played_sounds: list[tuple[Any, str]] = []
    runtime.sound_positions: list[tuple[str, Any]] = []
    runtime.played_fx: list[tuple[Any, Any]] = []


PAP_BUILTINS = BuiltinRegistry(functions=_functions, methods=_methods, initialize=_initialize)


class PapGscRuntime(BzGscRuntime):
    """Extends BzGscRuntime with WaW 1.7 weapon/ammo, AI, damage, and client HUD builtins."""

    def __init__(self, mod_root: Path, dvars: FakeDvarStore | None = None) -> None:
        super().__init__(mod_root, dvars, registries=(PAP_BUILTINS,))
