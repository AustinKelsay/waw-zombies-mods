"""Builtin doubles for stock elements contracts."""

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


class ElemStockFakeEntity(FakeEntity):
    """Fake WaW 1.7 entity with optional C++ player.health -> maxhealth=100 clobber simulation."""

    def __init__(
        self,
        name: str = "player_0",
        ent_num: int = 0,
        is_player: bool = True,
        *,
        simulate_waw_health_clobber: bool = False,
    ) -> None:
        self._simulate_clobber = False
        super().__init__(name=name, ent_num=ent_num, is_player=is_player)
        self.set_field("origin", GscArray([0, 0, 0]))
        self.set_field("moveplaybackrate", 1.0)
        self.damage_events: list[dict[str, Any]] = []
        self.electrified_calls: list[float] = []
        self.shellshock_calls: list[tuple[str, float]] = []
        self.sounds_played: list[str] = []
        self._simulate_clobber = simulate_waw_health_clobber

    def set_field(self, name: str, value: Any) -> None:
        super().set_field(name, value)
        # Replicate WaW 1.7 C++ engine quirk: writing player.health resets player.maxhealth to 100!
        if self._simulate_clobber and self.is_player and name.lower() == "health":
            super().set_field("maxhealth", 100)


def _functions(runtime, name_lower: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if name_lower == "getaispeciesarray":
        return True, GscArray([z for z in runtime.ai_enemies if not z.deleted])
    if name_lower == "loadfx":
        runtime.fx_loads.append(_waw_to_str(args[0]) if args else "")
        return True, 1
    if name_lower == "playfx":
        runtime.fx_plays.append(args)
        return True, UNDEFINED
    return False, UNDEFINED


def _methods(runtime, receiver: Any, method: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if isinstance(receiver, ElemStockFakeEntity):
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
        if method == "setelectrified":
            receiver.electrified_calls.append(float(args[0]) if args else 0.0)
            return True, UNDEFINED
        if method == "shellshock":
            receiver.shellshock_calls.append(
                (_waw_to_str(args[0]) if args else "", float(args[1]) if len(args) > 1 else 0.0)
            )
            return True, UNDEFINED
        if method == "playsound":
            receiver.sounds_played.append(_waw_to_str(args[0]) if args else "")
            return True, UNDEFINED
    return False, UNDEFINED


def _initialize(runtime) -> None:
    runtime.ai_enemies: list[ElemStockFakeEntity] = []
    runtime.fx_loads: list[str] = []
    runtime.fx_plays: list[Any] = []


STOCK_ELEMENTS_BUILTINS = BuiltinRegistry(functions=_functions, methods=_methods, initialize=_initialize)


class ElemStockGscRuntime(BzGscRuntime):
    """Extends BzGscRuntime with AI list, DoDamage, FX call tracking, and inline module loading."""

    def __init__(self, mod_root: Path, dvars: FakeDvarStore | None = None) -> None:
        super().__init__(mod_root, dvars, registries=(STOCK_ELEMENTS_BUILTINS,))
