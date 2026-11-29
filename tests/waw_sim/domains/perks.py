"""Builtin doubles for perks contracts."""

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


class PerksFakeEntity(FakeEntity):
    """Extended FakeEntity with WaW 1.7 weapon, ammo, perk, ADS, and HUD methods."""

    def __init__(self, name: str = "player_0", ent_num: int = 0, is_player: bool = True) -> None:
        super().__init__(name=name, ent_num=ent_num, is_player=is_player)
        self.primary_weapons: list[str] = []
        self.weapon_stock: dict[str, int] = {}
        self.weapon_clip: dict[str, int] = {}
        self.ads_frac: float = 0.0
        self.taken_weapons: list[str] = []
        self.switched_weapons: list[str] = []
        self.set_field("origin", GscArray([0, 0, 0]))

    def give_weapon(self, weapon: str, make_current: bool = False, stock: int = 120) -> None:
        norm = weapon.lower()
        super().give_weapon(norm, make_current=make_current)
        if norm not in self.primary_weapons:
            self.primary_weapons.append(norm)
        self.weapon_stock[norm] = stock
        if make_current or self.current_weapon == "colt":
            if make_current:
                self.current_weapon = norm

    def take_weapon(self, weapon: str) -> None:
        norm = weapon.lower()
        self.taken_weapons.append(norm)
        self.weapons.discard(norm)
        if norm in self.primary_weapons:
            self.primary_weapons.remove(norm)
        self.weapon_stock.pop(norm, None)
        if self.current_weapon == norm:
            self.current_weapon = self.primary_weapons[0] if self.primary_weapons else "none"

    def unset_perk(self, perk: str) -> None:
        self._perks.discard(perk.lower())


def _functions(runtime, name_lower: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if name_lower == "weaponmaxammo":
        w = _waw_to_str(args[0]).lower() if args else ""
        return True, runtime.weapon_max_ammo.get(w, 120)
    if name_lower == "getaispeciesarray":
        return True, GscArray(list(runtime.zombies))
    return False, UNDEFINED


def _methods(runtime, receiver: Any, method: str, args: list[Any], line: int) -> tuple[bool, Any]:

    if method == "setperk":
        if isinstance(receiver, FakeEntity):
            receiver.give_perk(_waw_to_str(args[0]) if args else "")
        return True, UNDEFINED
    if method == "unsetperk":
        if isinstance(receiver, PerksFakeEntity):
            receiver.unset_perk(_waw_to_str(args[0]) if args else "")
        elif isinstance(receiver, FakeEntity):
            receiver._perks.discard((_waw_to_str(args[0]) if args else "").lower())
        return True, UNDEFINED
    if method == "getweaponslistprimaries":
        if isinstance(receiver, PerksFakeEntity):
            return True, GscArray(list(receiver.primary_weapons))
        if isinstance(receiver, FakeEntity):
            return True, GscArray(sorted(receiver.weapons))
        return True, GscArray([])
    if method == "takeweapon":
        if isinstance(receiver, PerksFakeEntity):
            receiver.take_weapon(_waw_to_str(args[0]) if args else "")
        return True, UNDEFINED
    if method == "switchtoweapon":
        if isinstance(receiver, PerksFakeEntity):
            w = _waw_to_str(args[0]).lower() if args else ""
            receiver.current_weapon = w
            receiver.switched_weapons.append(w)
        return True, UNDEFINED
    if method == "getweaponammostock":
        if isinstance(receiver, PerksFakeEntity):
            w = _waw_to_str(args[0]).lower() if args else ""
            return True, receiver.weapon_stock.get(w, 0)
        return True, 0
    if method == "setweaponammostock":
        if isinstance(receiver, PerksFakeEntity):
            w = _waw_to_str(args[0]).lower() if len(args) > 0 else ""
            amt = int(args[1]) if len(args) > 1 else 0
            receiver.weapon_stock[w] = amt
        return True, UNDEFINED
    if method == "playerads":
        if isinstance(receiver, PerksFakeEntity):
            return True, receiver.ads_frac
        return True, 0.0
    if method in ("setorigin", "forceteleport"):
        if isinstance(receiver, FakeEntity) and args:
            if method == "setorigin" and not getattr(receiver, "is_player", False):
                raise RuntimeError(f"WaW 1.7 forbids SetOrigin() on AI actor {receiver}; use ForceTeleport()")
            receiver.set_field("origin", args[0])
            if method == "forceteleport" and len(args) > 1:
                receiver.set_field("angles", args[1])
        return True, UNDEFINED
    return False, UNDEFINED


def _initialize(runtime) -> None:
    runtime.zombies: list[PerksFakeEntity] = []
    runtime.weapon_max_ammo: dict[str, int] = {
        "colt": 80,
        "thompson": 200,
        "thompson_upgraded": 300,
        "mp40": 192,
        "stg44": 180,
        "zombie_mg42": 500,
        "zombie_mg42_upgraded": 625,
        "zombie_30cal": 450,
        "zombie_bar": 140,
        "panzerschrek": 20,
        "ray_gun": 160,
        "m2_flamethrower": 100,
        "tesla_gun": 15,
        "ptrs41": 60,
    }


PERKS_BUILTINS = BuiltinRegistry(functions=_functions, methods=_methods, initialize=_initialize)


class BzPerksRuntime(BzGscRuntime):
    """Extended BzGscRuntime adding WaW 1.7 weapon/ammo/AI/HUD builtins for _bz_perks.gsc."""

    def __init__(
        self,
        mod_root: Path,
        dvars: FakeDvarStore | None = None,
        *,
        registries: tuple[BuiltinRegistry, ...] = (),
    ) -> None:
        super().__init__(mod_root, dvars, registries=(*registries, PERKS_BUILTINS))
