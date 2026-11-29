"""Builtin doubles for station contracts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import BuiltinRegistry, BzGscRuntime, FakeDvarStore, GscStruct, UNDEFINED


def _methods(runtime, receiver: Any, method: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if method == "destroy" and receiver in runtime.hud_elems:
        runtime.destroyed_huds.append(receiver)
    if method == "waittill":
        runtime.waits.append((receiver, args[0]))
    return False, UNDEFINED


def _initialize(runtime) -> None:
    runtime.destroyed_huds: list[GscStruct] = []
    runtime.waits: list[tuple[Any, str]] = []


STATIONS_BUILTINS = BuiltinRegistry(methods=_methods, initialize=_initialize)


class StationHudRuntime(BzGscRuntime):
    """Record client HUD allocation and destruction while executing the station GSC."""

    def __init__(self, mod_root: Path, dvars: FakeDvarStore) -> None:
        super().__init__(mod_root, dvars, registries=(STATIONS_BUILTINS,))
