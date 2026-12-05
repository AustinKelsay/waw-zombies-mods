"""Regression for the old in-place co-op path (#130; id kept for existing commands).

Forced co-op on a partyless host must ignore the legacy map override, prepare
players, queue the next map and exit without trying to load its fastfile.
Not a real-party lobby/arrival test: that requires coop_gauntlet_transitions.
"""

import re

import _world_state as ws
from waw_harness.scenarios import Scenario

PREP_S = 10
ORDER = ("prototype", "asylum", "sumpf", "factory")
ASYLUM = "nazi_zombie_asylum"

SCENARIO = Scenario(
    id="gauntlet_coop_stage_in_place",
    title="Legacy in-place co-op override uses safe lobby hand-back (#130)",
    map_name="nazi_zombie_prototype",
    tiers=("pr", "nightly"),
    dvars=ws.run_dvars(
        1, 1, ORDER,
        ("gauntlet_test_force_coop", "1"),
        ("gauntlet_coop_transition", "map"),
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

    with ctx.step("legacy_map_override_ignored"):
        path = ctx.wait_event("GAUNTLET_EVENT", "TRANSITION_PATH", since=stage.offset, timeout_s=PREP_S + 240.0)
        saved = ctx.tail.events_since(stage.offset, "GAUNTLET_EVENT", "POINTS_SAVED")
        ctx.require("points_saved", bool(saved) and int(saved[-1].fields["points"]) >= ws.FUNDS, str(saved))
        ctx.require("coop_lobby_branch", path.fields.get("branch") == "coop_lobby", path.raw)
        ctx.require("next_map_asylum", path.fields.get("next_map") == ASYLUM, path.raw)
        ctx.wait_event("GAUNTLET_EVENT", "TRANSITION_POLICY", since=path.offset, timeout_s=15,
                       requested="map", chosen="lobby", reason="coop_session")

    with ctx.step("stock_ordered_lobby_handoff"):
        queued = ctx.wait_event("GAUNTLET_EVENT", "LOBBY_HANDOFF", since=path.offset, timeout_s=45,
                                path="stage_clear", step="next_level_queued", next_map=ASYLUM)
        steps = ctx.tail.events_since(path.offset, "GAUNTLET_EVENT", "LOBBY_HANDOFF")
        expected = ["closing_menus", "players_frozen", "settled", "exit_level", "exit_returned", "next_level_queued"]
        ctx.require("handoff_steps_in_order", [e.fields.get("step") for e in steps] == expected,
                    "; ".join(e.raw for e in steps))
        exited = ctx.tail.wait_until(
            lambda t: bool(re.search(r"-+ Server Shutdown -+|dvar set cl_ingame 0", t.slice(path.offset))),
            30, alive=ctx.session.alive,
        )
        ctx.require("map_teardown", bool(exited), queued.raw)
        log = ctx.tail.slice(path.offset)
        ctx.require("no_asylum_fastfile_load", not re.search(r"Loading fastfile\s+'?nazi_zombie_asylum", log), log[-1000:])
        dvars = ctx.tail.dvar_snapshot()
        ctx.require("handoff_dvars_preserved",
                    dvars.get("gauntlet_pending_transition") == "1" and dvars.get("gauntlet_next_map") == ASYLUM
                    and dvars.get("gauntlet_run_id") == stage.fields["run_id"], str(dvars.get("gauntlet_lobby_status")))
        ctx.require("no_script_errors", not ctx.tail.fatal_errors(stage.offset), str(ctx.tail.fatal_errors(stage.offset)))
