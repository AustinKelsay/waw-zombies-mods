"""Shared check for the default player FOV (#150): what the engine last applied to ``cg_fov``.

The console prints every client dvar the engine applies (``dvar set cg_fov <n>``). Stock resets
it to 65 around spawn, so the check waits past the mod's ~2 s re-apply window and reads the
final value. Maps here have no local ``waw_solo_fov()`` patch (Der Riese and Shi No Numa do).
"""

from __future__ import annotations

import time

import _common as common

STOCK_FOV = "65"
DEFAULT_FOV = "90"
SETTLE_S = 4.0


def run_check(ctx, expected: str) -> None:
    with ctx.step("arrange"):
        ctx.send("ping")
        ctx.send("invuln 1")
        ctx.send("freeze_ai 1")
        time.sleep(SETTLE_S)
        ctx.tail.poll()

    with ctx.step("assert_fov_after_spawn"):
        history = ctx.tail.dvar_history("cg_fov")
        common.record(ctx, "cg_fov_history", history)
        ctx.require("stock_spawn_wrote_fov", STOCK_FOV in history, str(history))
        ctx.require("fov_after_spawn", history[-1:] == [expected], f"expected {expected}; history={history}")
        ctx.capture("fov_after_spawn")
        if expected == STOCK_FOV:
            ctx.require("fov_never_changed", set(history) == {STOCK_FOV}, str(history))
