"""#384: the host's per-client HUD element peak, measured with the heaviest HUD the mod draws.

Gauntlet Roguelite on Der Riese, Cycle 1 Stage 4, start round 16, the Stage held open on a far target
round. The seeded ledger gives every Standard Perk at Tier 1 and Tier 2 and all six Apex Perks (a full
15-icon row) and a squad of three Companions. On top of the Gauntlet badge and the Roguelite machine
list, the host gets a live Elite (its HUD line) and an active Insta-Kill (the stock Power-up icon).

The test build counts every live HUD element each client is sent (``probe hud_census``): WaW sends at
most 31 and silently drops the rest. Assert: the full row is in the fixed order with no overlaps, in the
probe and in the frame, and the peak from map load to the end is at most 29 (two spare). The per-site mix
at the peak is recorded for the HUD budget in NORTHSTAR_EXPANSION_SPEC.md and Base Zombies ADR-0009.
"""

import time

import _common as common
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
# The 29-element budget waits on the operator's choice of which HUD lines to merge (#407).
HUD_CAP_ISSUE = "#407"

SCENARIO = Scenario(
    id="hud_census_peak_roguelite_factory",
    title="Gauntlet Roguelite on Der Riese: full perk row, squad, Elite and Power-up stay under the 31-element HUD cap",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=ws.run_dvars(
        1, 4, ORDER,
        ("gauntlet_roguelite", "1"),
        ("gauntlet_test_target_round", str(ws.START_ROUND + 10)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_bz_perks", f"{OWNER}={PERKS_SEED}"),
        ("gauntlet_bz_companions", f"{OWNER}={SQUAD_SEED}"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=900.0,
    known_issues=(HUD_CAP_ISSUE,),
)


def run(ctx) -> None:
    with ctx.step("arrive"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=60.0, map=SCENARIO.map_name)
        restored = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset, timeout_s=60.0,
                                  map=SCENARIO.map_name)
        common.record(ctx, "restored", restored.fields)
        ctx.require("full_kit_restored", (restored.fields.get("t1"), restored.fields.get("t2"),
                                          restored.fields.get("apex")) == ("9", "9", "6"), restored.raw)
        squad = ctx.wait_event("BZ_EVENT", "COMPANION_CARRYOVER", since=stage.offset, timeout_s=60.0)
        common.record(ctx, "squad", squad.fields)
        ws.ready(ctx)
        ctx.send(f"points {ws.FUNDS}")
        pr.require_row(ctx, "arrival", pr.ORDER)

    with ctx.step("elite_and_power_up"):
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=stage.offset, timeout_s=PREP_S + 120.0)
        cursor = ctx.tail.cursor()
        forced = None
        deadline = time.monotonic() + FORCE_TIMEOUT_S
        while forced is None and time.monotonic() < deadline:
            # ok=0 (no_fresh_zombie) until a fresh zombie of the round is up.
            reply = ctx.bridge.send("force_elite brute")
            if reply.ok:
                forced = reply.ack.raw
            else:
                time.sleep(2.0)
        common.record(ctx, "force_elite", str(forced))
        ctx.require("elite_promoted", forced is not None, str(pl.variant(ctx)))
        ctx.send("freeze_ai 1")
        ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="hud", state="show")
        pl.grab_powerup(ctx, "insta_kill")
        state = pl.variant(ctx)
        common.record(ctx, "variant", state)
        ctx.require("elite_hud_line_up", state.get("elite_hud", "-") != "-", str(state))

    with ctx.step("assert_row_and_peak"):
        probe = pr.require_row(ctx, "loaded", pr.ORDER)
        ctx.require("fifteen_icons", probe.get("icons") == str(pr.FULL_ROW), str(probe))
        now = ctx.probe("hud_now")
        common.record(ctx, "hud_now", now)
        ctx.capture("loaded_hud")
        errors = ctx.tail.fatal_errors(stage.offset)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))

    with ctx.step("record_peak"):
        # Read before the fill below, which adds 30 elements of its own.
        census = pr.census(ctx, "loaded")
        peak = int(census.get("peak", "-1"))
        common.record(ctx, "hud_peak", {key: census.get(key) for key in ("elems", "peak", "peak_ms", "peak_mix")})

    with ctx.step("census_matches_the_engine"):
        # The fill's drawn cells are the free slots, so the census must equal 31 minus them.
        result = pr.measure_free_slots(ctx, "loaded")
        # With no free slot the fill only shows the client is at or over the cap; the census must agree.
        full = result["cells_drawn"] == 0 and result["census_elems"] >= pr.HUD_CAP
        ctx.require("census_counts_every_sent_element", result["uncounted"] == 0 or full, str(result))

    with ctx.step("assert_peak"):
        ctx.require("hud_peak_measured", peak > 0, str(census))
        ctx.known_issue(f"hud_peak_at_most_{pr.HUD_BUDGET}", peak <= pr.HUD_BUDGET, HUD_CAP_ISSUE, str(census))
