"""Co-op Stage Clear changes the map in place (#130). RUN ON THE RIG.

A friend who joins with ``/connect <host>:28960`` over the internet is not a real member of the host's
System Link party, so the stock co-op hand-back to the lobby (``exitLevel``) dropped the party to the
main menu. The host now changes the map in place, so every connected player follows the server.

This rig has one licensed copy, so co-op is forced on a single host (``gauntlet_test_force_coop``).
It proves the host side: the co-op branch picks the in-place map change, the next Stage loads and
starts, and the host's points come with it. Whether a remote client follows needs a second player.

Assert (hard): ``TRANSITION_PATH`` logs ``branch=coop_changelevel``; Verruckt's ``STAGE_INIT`` is Cycle 1
Stage 2; the host's ``POINTS_APPLIED`` on Verruckt equals its ``POINTS_SAVED`` at the Stage Clear (kills
during autoclear add points, so the seeded amount is not exact); no script errors.
"""

import _world_state as ws
from waw_harness.scenarios import Scenario

PREP_S = 10
ORDER = ("prototype", "asylum", "sumpf", "factory")

SCENARIO = Scenario(
    id="gauntlet_coop_stage_in_place",
    title="Co-op Stage Clear changes the map in place and the next Stage starts (#130)",
    map_name="nazi_zombie_prototype",
    tiers=("pr", "nightly"),
    dvars=ws.run_dvars(
        1, 1, ORDER,
        ("gauntlet_test_force_coop", "1"),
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

    with ctx.step("verruckt_stage_starts"):
        nxt = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=path.offset, timeout_s=120.0, map="nazi_zombie_asylum")
        ctx.require("cycle_1_stage_2", nxt.fields.get("cycle") == "1" and nxt.fields.get("stage") == "2", nxt.raw)
        applied = ctx.wait_event("GAUNTLET_EVENT", "POINTS_APPLIED", since=path.offset, timeout_s=60.0,
                                 player=saved[-1].fields.get("player"))
        ctx.require("points_carried", applied.fields.get("points") == saved[-1].fields.get("points"),
                    f"saved={saved[-1].raw} applied={applied.raw}")
        ctx.require("points_above_seed", int(applied.fields.get("points", "0")) >= ws.FUNDS, applied.raw)
        ws.ready(ctx)
        errors = ctx.tail.fatal_errors(stage.offset)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
        ctx.capture("verruckt_arrival")
