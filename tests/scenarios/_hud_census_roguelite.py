"""#384 / #407 shared steps: the host's per-client HUD census with the heaviest HUD the mod draws.

Gauntlet Roguelite on Der Riese, Cycle 1 Stage 4 (the Cycle's last Stage), start round 16, the Stage held open
on a far target round. The seeded ledger gives every Standard Perk at Tier 1 and Tier 2 and all six Apex Perks
(a full 15-icon row) and a squad of three Companions. On top of the Gauntlet badge, the host gets live Elites
(``force_elite``, one HUD line for all of them, #407) and an active Insta-Kill (the stock Power-up icon).

The test build counts every live HUD element each client is sent (``probe hud_census``): WaW sends at most 31
and silently drops the rest. Two windows are measured:

- **Stage start** (map load to the end of the Prep Phase): the Stage banner, machine list and score popup
  must fit inside the 31 slots, even with every perk equipped.
- **Steady** (``hud_peak_reset`` once the Prep Phase is over, then the Elites and the Power-up): asserted at
  most 29 (two spare). #407 merged the Companion SQUAD and order lines, shows the machine list only during the
  Prep Phase, and puts every live Elite on one line.

The full row stays in the fixed order with no overlaps, in the probe and in the frame, and the census matches
the engine on screen (``hud_fill``).
"""

from __future__ import annotations

import time

import _common as common
import _elite_director as ed
import _pack_leader as pl
import _perk_row as pr
import _world_state as ws
from waw_harness.scenarios import Scenario

OWNER = "n_wavetest"  # the rig profile's player key
PERKS_SEED = "jg,sc,dt,qr,su,mk,ap,lw,br|jg,sc,dt,qr,su,mk,ap,lw,br|da,lh,sc,bs,gr,lk"
SQUAD_SEED = "3:1,0:2,1:3"  # <tier>:<hire id>, as companion_gauntlet_carryover saves it
PREP_S = 20
ORDER = ("prototype", "asylum", "sumpf", "factory")
FORCE_TIMEOUT_S = 180.0
MAP_NAME = "nazi_zombie_factory"


def scenario(scenario_id: str, title: str) -> Scenario:
    # Replace the saved target in place to stay within WaW's startup command limit.
    dvars = dict(ws.run_dvars(1, 4, ORDER))
    dvars.update(gauntlet_target_round=str(ws.START_ROUND + 10), gauntlet_roguelite="1",
                 gauntlet_test_directive="marked", gauntlet_test_prep_duration=str(PREP_S),
                 gauntlet_bz_perks=f"{OWNER}={PERKS_SEED}", gauntlet_bz_companions=f"{OWNER}={SQUAD_SEED}")
    return Scenario(
        id=scenario_id,
        title=title,
        map_name=MAP_NAME,
        tiers=("nightly",),
        dvars=tuple(dvars.items()),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=900.0,
    )


def force(ctx, kind: str) -> str:
    """Promotes a fresh zombie of the round into elite_<kind>; ok=0 (no_fresh_zombie) until one is up."""
    deadline = time.monotonic() + FORCE_TIMEOUT_S
    while time.monotonic() < deadline:
        reply = ctx.bridge.send(f"force_elite {kind}")
        if reply.ok:
            return reply.ack.raw
        time.sleep(2.0)
    ctx.require(f"{kind}_promoted", False, str(pl.variant(ctx)))
    return ""


def run(ctx, kinds: tuple[str, ...]) -> None:
    with ctx.step("arrive"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=60.0, map=MAP_NAME)
        ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE", since=stage.offset, timeout_s=15.0, ids="marked")
        bounty = ctx.wait_event("GAUNTLET_EVENT", "BOUNTY", since=stage.offset, timeout_s=60.0)
        common.record(ctx, "active_bounty", bounty.raw)
        restored = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset, timeout_s=60.0, map=MAP_NAME)
        common.record(ctx, "restored", restored.fields)
        ctx.require("full_kit_restored", (restored.fields.get("t1"), restored.fields.get("t2"),
                                          restored.fields.get("apex")) == ("9", "9", "6"), restored.raw)
        squad = ctx.wait_event("BZ_EVENT", "COMPANION_CARRYOVER", since=stage.offset, timeout_s=60.0)
        common.record(ctx, "squad", squad.fields)
        ws.ready(ctx)
        ctx.send(f"points {ws.FUNDS}")
        pr.require_row(ctx, "arrival", pr.ORDER)
        ctx.capture("prep_hud")

    with ctx.step("stage_start_peak"):
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=stage.offset, timeout_s=PREP_S + 120.0)
        # #407: the machine list comes down as the Prep Phase ends.
        hidden = ctx.wait_event("GAUNTLET_EVENT", "ROGUELITE_LIST", since=stage.offset, timeout_s=15.0,
                                event="list_hidden")
        ctx.require("machine_list_hidden_after_prep", hidden.fields.get("reason") == "prep_done", hidden.raw)
        start = pr.census(ctx, "stage_start")
        common.record(ctx, "hud_peak_stage_start",
                      {key: start.get(key) for key in ("elems", "peak", "peak_ms", "peak_mix")})
        ctx.require("prep_within_hud_cap", 0 < int(start["peak"]) <= pr.HUD_CAP, str(start))
        # The steady window starts here: the round's own HUD only.
        ctx.send("hud_peak_reset")

    with ctx.step("elites_and_power_up"):
        cursor = ctx.tail.cursor()
        forced = [force(ctx, kind) for kind in kinds]
        common.record(ctx, "force_elite", forced)
        ctx.send("freeze_ai 1")
        for _ in kinds:
            ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="hud", state="show")
        pl.grab_powerup(ctx, "insta_kill")
        state = pl.variant(ctx)
        common.record(ctx, "variant", state)
        listed = [e for e in state.get("elite_hud", "-").split("|") if e != "-"]
        ctx.require("every_elite_listed", len(listed) >= len(kinds), str(state))
        line = state.get("elite_line", "-")
        ctx.require("one_elite_line", all(kind.upper() in line for kind in kinds), str(state))
        shows = [e for e in pl.variant_events(ctx, cursor, "hud") if e.fields.get("state") == "show"]
        ys = {e.fields.get("y") for e in shows}
        ctx.require("elite_line_lane_y", ys == {str(ed.hud_y(True))}, str([e.raw for e in shows]))

    with ctx.step("assert_row"):
        probe = pr.require_row(ctx, "loaded", pr.ORDER)
        ctx.require("fifteen_icons", probe.get("icons") == str(pr.FULL_ROW), str(probe))
        now = ctx.probe("hud_now")
        common.record(ctx, "hud_now", now)
        ctx.capture("loaded_hud")
        errors = ctx.tail.fatal_errors(stage.offset)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))

    with ctx.step("record_steady_peak"):
        # Read before the fill below, which adds 30 elements of its own.
        census = pr.census(ctx, "steady")
        peak = int(census.get("peak", "-1"))
        common.record(ctx, "hud_peak_steady", {key: census.get(key) for key in ("elems", "peak", "peak_ms", "peak_mix")})

    with ctx.step("census_matches_the_engine"):
        # The fill's drawn cells are the free slots, so the census must equal 31 minus them.
        result = pr.measure_free_slots(ctx, "loaded")
        # With no free slot the fill only shows the client is at or over the cap; the census must agree.
        full = result["cells_drawn"] == 0 and result["census_elems"] >= pr.HUD_CAP
        ctx.require("census_counts_every_sent_element", result["uncounted"] == 0 or full, str(result))

    with ctx.step("assert_peak"):
        ctx.require("hud_peak_measured", peak > 0, str(census))
        ctx.require(f"hud_peak_at_most_{pr.HUD_BUDGET}", peak <= pr.HUD_BUDGET, str(census))
