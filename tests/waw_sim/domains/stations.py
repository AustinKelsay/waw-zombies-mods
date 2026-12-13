"""Builtin doubles for station contracts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import BuiltinRegistry, BzGscRuntime, FakeDvarStore, GscStruct, UNDEFINED


def _functions(runtime, name, args, line):
    if name == "playsoundatposition":
        runtime.station_sounds.append(tuple(args))
        return True, UNDEFINED
    return False, UNDEFINED


def _methods(runtime, receiver: Any, method: str, args: list[Any], line: int) -> tuple[bool, Any]:
    if method == "rotateto":
        runtime.shutter_angles.append(args[0][2])
        return True, UNDEFINED
    if method == "destroy" and receiver in runtime.hud_elems:
        runtime.destroyed_huds.append(receiver)
    if method == "waittill":
        runtime.waits.append((receiver, args[0]))
    return False, UNDEFINED


def _initialize(runtime) -> None:
    runtime.shutter_angles: list[float] = []
    runtime.station_sounds: list[tuple[str, tuple]] = []
    runtime.destroyed_huds: list[GscStruct] = []
    runtime.waits: list[tuple[Any, str]] = []


STATIONS_BUILTINS = BuiltinRegistry(functions=_functions, methods=_methods, initialize=_initialize)


class StationHudRuntime(BzGscRuntime):
    """Record client HUD allocation and destruction while executing the station GSC."""

    def __init__(self, mod_root: Path, dvars: FakeDvarStore) -> None:
        super().__init__(mod_root, dvars, registries=(STATIONS_BUILTINS,))
