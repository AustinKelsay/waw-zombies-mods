"""Forced partyless co-op must advance in place even with the lobby override.

With systemlink=onlinegame=0 there is no native party to return to: exitLevel
would rotate/restart the current map. Verify real next-map loading, Stage/Run
continuity and exact points. This is not a real two-client acceptance test.
"""

import _world_state as ws
from waw_harness.scenarios import Scenario

PREP_S = 10
ORDER = ("prototype", "asylum", "sumpf", "factory")

SCENARIO = Scenario(
    id="gauntlet_coop_stage_in_place",
    title="Partyless co-op advances in place even with lobby requested (#130)",
    map_name="nazi_zombie_prototype",
    tiers=("pr", "nightly"),
    dvars=ws.run_dvars(
        1, 1, ORDER,
        ("gauntlet_test_force_coop", "1"),
        ("gauntlet_coop_transition", "lobby"),
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_test_autoclear", "1"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=600.0,
    render_timeout_s=0.0,
)


def run(ctx) -> None:
    with ctx.step("nacht_coop_stage"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, map=SCENARIO.map_name)
        session = ctx.wait_event("GAUNTLET_EVENT", "SESSION_MODE", since=0, timeout_s=15.0, map=SCENARIO.map_name)
        ctx.require("stage_latched_coop", session.fields.get("coop") == "1", session.raw)
        ws.ready(ctx)
        ctx.send(f"points {ws.FUNDS}")

    with ctx.step("stage_clear_changes_map_in_place"):
        path = ctx.wait_event("GAUNTLET_EVENT", "TRANSITION_PATH", since=stage.offset, timeout_s=PREP_S + 240.0)
        saved = ctx.tail.events_since(stage.offset, "GAUNTLET_EVENT", "POINTS_SAVED")
        ctx.require("points_saved", bool(saved), path.raw)
        ctx.require("coop_changelevel_branch", path.fields.get("branch") == "coop_changelevel", path.raw)
        ctx.require("next_map_asylum", path.fields.get("next_map") == "nazi_zombie_asylum", path.raw)
        ctx.require("partyless_flags", path.fields.get("systemlink") == "0" and path.fields.get("onlinegame") == "0", path.raw)
        ctx.wait_event("GAUNTLET_EVENT", "TRANSITION_POLICY", since=path.offset, timeout_s=15,
                       requested="lobby", chosen="map", reason="partyless")

    with ctx.step("verruckt_stage_starts"):
        nxt = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=path.offset, timeout_s=120.0, map="nazi_zombie_asylum")
        ctx.require("cycle_1_stage_2", nxt.fields.get("cycle") == "1" and nxt.fields.get("stage") == "2", nxt.raw)
        ctx.require("same_run", nxt.fields.get("run_id") == stage.fields.get("run_id"), nxt.raw)
        ctx.require("no_lobby_exit", not ctx.tail.events_since(path.offset, "GAUNTLET_EVENT", "LOBBY_HANDOFF"),
                    "partyless path must not call exitLevel")
        ctx.require("arrival_marker_cleared", ctx.tail.dvar_snapshot().get("gauntlet_lobby_arrival", "idle") == "idle",
                    str(ctx.tail.dvar_snapshot().get("gauntlet_lobby_arrival")))
        applied = ctx.wait_event("GAUNTLET_EVENT", "POINTS_APPLIED", since=path.offset, timeout_s=60.0,
                                 player=saved[-1].fields.get("player"))
        ctx.require("points_carried", applied.fields.get("points") == saved[-1].fields.get("points"),
                    f"saved={saved[-1].raw} applied={applied.raw}")
        ctx.require("points_above_seed", int(applied.fields.get("points", "0")) >= ws.FUNDS, applied.raw)
        ws.ready(ctx)
        errors = ctx.tail.fatal_errors(stage.offset)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
        ctx.capture("verruckt_arrival")
