"""Builtin doubles for gauntlet contracts."""

from __future__ import annotations

from pathlib import Path

from .. import BuiltinRegistry, FakeDvarStore, UNDEFINED, _waw_to_str
from .perks import BzPerksRuntime


def _methods(runtime, receiver, method: str, args, line: int):
    if method == "closemenu":
        receiver.closed_menus = getattr(receiver, "closed_menus", 0) + 1
        return True, UNDEFINED
    if method == "getguid":
        return True, receiver.get_field("guid") or ""
    if method == "enableinvulnerability":
        return True, UNDEFINED
    if method == "setclientdvar":
        if len(args) >= 2:
            if not hasattr(receiver, "client_dvars"):
                receiver.client_dvars = {}
            receiver.client_dvars[_waw_to_str(args[0])] = _waw_to_str(args[1])
        return True, UNDEFINED
    if method == "getweaponammoclip":
        w = _waw_to_str(args[0]).lower() if args else ""
        return True, getattr(receiver, "weapon_clip", {}).get(w, 0)
    if method == "setweaponammoclip":
        if len(args) >= 2 and hasattr(receiver, "weapon_clip"):
            receiver.weapon_clip[_waw_to_str(args[0]).lower()] = int(args[1])
        return True, UNDEFINED
    return False, UNDEFINED


GAUNTLET_BUILTINS = BuiltinRegistry(methods=_methods)


class GauntletBzRuntime(BzPerksRuntime):
    """Compatibility preset for the Base Zombies and Gauntlet bridge tests."""

    def __init__(self, mod_root: Path, dvars: FakeDvarStore | None = None) -> None:
        super().__init__(mod_root, dvars, registries=(GAUNTLET_BUILTINS,))
