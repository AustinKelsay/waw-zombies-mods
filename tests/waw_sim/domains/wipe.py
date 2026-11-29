"""Builtin doubles and stock entry points for offline team-wipe contracts."""

from __future__ import annotations

from pathlib import Path

from typing import Any

from .. import BuiltinRegistry, FakeDvarStore, GscRuntime, UNDEFINED, _waw_to_str


def _functions(runtime, name, args, line):
    if name == "setuinextlevel":
        runtime.next_level_calls.append(_waw_to_str(args[0]))
    elif name == "getdvarfloat":
        try:
            return True, float(runtime.dvars.get(_waw_to_str(args[0])))
        except ValueError:
            return True, 0.0
    elif name == "wait":
        runtime.waits.append(float(args[0]))
        runtime.dvar_snapshots_at_wait.append(runtime.dvars.snapshot())
    elif name == "exitlevel":
        runtime.exit_level_calls.append(bool(args[0]) if args else False)
    else:
        return False, UNDEFINED
    return True, UNDEFINED


def _methods(runtime, receiver, name, args, line):
    if receiver is runtime.level and name == "endon":
        runtime.endons.append(_waw_to_str(args[0]))
    return False, UNDEFINED


WIPE_BUILTINS = BuiltinRegistry(functions=_functions, methods=_methods)


class WipeGscRuntime(GscRuntime):
    def __init__(
        self, mod_root: Path, dvars: FakeDvarStore | None = None, coop_game: bool = False,
    ) -> None:
        super().__init__(mod_root, dvars, registries=(WIPE_BUILTINS,), legacy_noop_async=True)
        self.level.set_field("script", UNDEFINED)
        self.coop_game = coop_game
        self.endons: list[str] = []
        self.waits: list[float] = []
        self.dvar_snapshots_at_wait: list[dict[str, str]] = []
        self.exit_level_calls: list[bool] = []
        self.next_level_calls: list[str] = []
        self.created_huds = self.hud_elems

    @property
    def notifications(self) -> list[str]:
        return [event for receiver, event in self.notifies if receiver is self.level]

    def call(self, module_path: str, func_name: str, *args: Any) -> Any:
        module = self.normalize_module_key(module_path)
        fn = func_name.lower()

        if module == "maps/_utility" and fn == "coopgame":
            return self.coop_game
        if module == "maps/_gauntlet_mode":
            if fn == "is_gauntlet_enabled":
                if self.dvars.get("gauntlet_enabled") == "":
                    self.dvars.set("gauntlet_enabled", "0")
                return self.dvars.get_int("gauntlet_enabled") == 1
            if fn == "get_current_map_name":
                script = self.level.get_field("script")
                if script is not UNDEFINED and _waw_to_str(script) != "":
                    return _waw_to_str(script).lower()
                return self.dvars.get("mapname").lower()
            if fn == "on_end_game":
                if self.dvars.get_int("gauntlet_enabled") != 1:
                    return False
                return self.call("maps/_gauntlet_wipe", "handle_team_wipe")

        return super().call(module_path, func_name, *args)
