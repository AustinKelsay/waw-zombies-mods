"""Shared check for the default player FOV (#150): what the engine last applied to ``cg_fov``.

The console prints every client dvar the engine applies (``dvar set cg_fov <n>``). Stock resets
it to 65 around spawn, so the check waits past the mod's ~2 s re-apply window and reads the
final value. Maps here have no local ``waw_solo_fov()`` patch (Der Riese and Shi No Numa do).
"""

from __future__ import annotations

import _common as common

STOCK_FOV_TRIPLET = ("cg_thirdperson", "cg_fov", "cg_thirdpersonangle")
STOCK_FOV = "65"
DEFAULT_FOV = "90"
SETTLE_MS = 4000


def stock_script_fov_writes(dvars) -> list[str]:
    """``cg_fov`` values from stock's own SetClientDvars triplet, ignoring engine bulk dvar dumps."""
    names = [d.name.lower() for d in dvars]
    return [
        dvars[i].value
        for i in range(1, len(dvars) - 1)
        if tuple(names[i - 1 : i + 2]) == STOCK_FOV_TRIPLET
    ]


def run_check(ctx, expected: str) -> None:
    with ctx.step("arrange"):
        if expected == DEFAULT_FOV:
            ctx.wait_build_parity(timeout_s=45.0)
        ctx.send("ping")
        ctx.send("invuln 1")
        frozen_at = int(ctx.send("freeze_ai 1").ack.fields["t"])
        settled = ctx.tail.wait_until(
            lambda _: int(ctx.probe("world")["t"]) >= frozen_at + SETTLE_MS,
            timeout_s=25.0, poll_s=0.5, alive=ctx.session.alive,
        )
        ctx.require("fov_settled_after_spawn", settled, "Waited for four seconds on the server clock")

    with ctx.step("assert_fov_after_spawn"):
        history = ctx.tail.dvar_history("cg_fov")
        common.record(ctx, "cg_fov_history", history)
        stock_writes = stock_script_fov_writes(ctx.tail.dvars)
        common.record(ctx, "stock_script_fov_writes", stock_writes)
        # One at connect and one at spawn.
        ctx.require("stock_spawn_wrote_fov", stock_writes.count(STOCK_FOV) >= 2, str(stock_writes))
        ctx.require("fov_after_spawn", history[-1:] == [expected], f"expected {expected}; history={history}")
        ctx.capture("fov_after_spawn")
        if expected == STOCK_FOV:
            ctx.require("fov_never_changed", set(history) == {STOCK_FOV}, str(history))
