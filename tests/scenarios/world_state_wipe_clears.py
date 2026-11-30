"""Seeded Der Riese Map World State replays, then a Team Wipe clears it (#128). RUN ON THE RIG."""

import _common as common
import _world_state as ws
from waw_harness.scenarios import Scenario

LEDGER = "factory:1:359/304,-422/-1043"

SCENARIO = Scenario(
    id="world_state_wipe_clears",
    title="Seeded Cycle 2 Der Riese replays doors, debris and power; Team Wipe empties the ledger",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=ws.run_dvars(
        2, 1, ["factory", *ws.other_maps("factory")],
        ("gauntlet_world_state", LEDGER),
        ("gauntlet_test_prep_duration", "25"),
        ("gauntlet_test_force_wipe", "1"),
        ("gauntlet_test_summary_delay", "10"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=240.0,
)


def run(ctx) -> None:
    with ctx.step("seeded_revisit_replays"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, cycle="2")
        replay = ctx.wait_event("GAUNTLET_EVENT", "WORLD_STATE_REPLAY", since=stage.offset, timeout_s=30.0)
        ctx.require("replayed", (replay.fields.get("opened"), replay.fields.get("missing"), replay.fields.get("power")) == ("2", "0", "1"), replay.raw)
        ctx.wait_build_parity(45.0)
        world, keys = ws.read_world(ctx, "replayed_world")
        ctx.require("door_open", not ws.is_closed(keys, ("door", 359, 304)), str(sorted(keys)))
        ctx.require("debris_gone", not ws.is_closed(keys, ("debris", -422, -1043)), str(sorted(keys)))
        ctx.require("control_closed", ws.is_closed(keys, ("door", 756, 348)), str(sorted(keys)))
        ctx.require("power_on", world.get("power") == "1", world.get("power", ""))
        ctx.capture("seeded_replay")

    with ctx.step("team_wipe_clears_ledger"):
        reset = ctx.wait_event("GAUNTLET_EVENT", "RUN_RESET", since=stage.offset, timeout_s=120.0)
        common.record(ctx, "run_reset", reset.fields)
        ctx.tail.poll()
        value = ctx.tail.dvar_snapshot().get("gauntlet_world_state")
        ctx.require("ledger_empty", (value or "").strip('" ') == "" and value is not None, repr(value))
