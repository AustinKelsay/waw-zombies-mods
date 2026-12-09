"""Titan 2x and Juggernog II survive the Stage Transition into Verruckt (playtest bug). RUN ON THE RIG.

Nacht -> Verruckt, one round per Stage. A Titan with Juggernog I + II (2 x 220 = 440) crosses the
Transition. Stock Verruckt runs ``check_for_jugg_perk()``, which heals every Juggernog owner and hard
clamped them to 160; the clamp's health write also dropped ``maxhealth`` to the written value, so a
Titan came off the Transition at 160 half a second after arriving. Under Base Zombies the build now
skips that stock heal (Juggernog owners use the same regen as every map), so nothing writes 160.

Assert (hard): Titan + Jugg II is 440 before the Transition, 440 right after the Base Zombies restore
and still 440 well after the stock loop has run many times; Class and Juggernog are still owned.
"""

import time

import _common as common
import _matrix
import _world_state as ws
from waw_harness.scenarios import Scenario

PREP_S = 75
ORDER = ("prototype", "asylum", "sumpf", "factory")
TITAN_JUGG_II = 440  # Titan 2x of Juggernog II's 220
SETTLE_S = 3.0  # the stock loop ticks every 0.5 s; the clamp wrote 160 at the first tick

SCENARIO = Scenario(
    id="titan_health_gauntlet_carryover",
    title="Titan with Juggernog II keeps 440 max health across the Stage Transition into Verruckt",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=ws.run_dvars(
        1, 1, ORDER,
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_test_autoclear", "1"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=900.0,
    render_timeout_s=0.0,
)


def health(ctx, label: str) -> dict[str, str]:
    player = ctx.probe("players")
    perks = ctx.probe("perks")
    common.record(ctx, label, {"players": player, "perks": perks})
    return {**player, "class": perks.get("class", ""), "t1": perks.get("t1", ""), "t2": perks.get("t2", "")}


def run(ctx) -> None:
    with ctx.step("nacht_gear_up"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, map=SCENARIO.map_name)
        ws.ready(ctx)
        ctx.send(f"points {ws.FUNDS}")
        plan = _matrix.NACHT.stations
        score = ws.FUNDS
        score = common.buy_from_station(ctx, "class", "btn_class_titan", "titan", cost=common.CLASS_COST,
                                        score_before=score, spots=plan)
        score = common.buy_from_station(ctx, "perks", "btn_perk_juggernog", "juggernog", cost=common.JUGGERNOG_COST,
                                        score_before=score, spots=plan)
        common.buy_from_station(ctx, "perks", "btn_t2_juggernog", "juggernog", cost=common.JUGGERNOG_T2_COST,
                                score_before=score, spots=plan)
        before = health(ctx, "nacht")
        ctx.require("nacht_titan_jugg_ii_max_health", before["maxhealth"] == str(TITAN_JUGG_II), str(before))

    with ctx.step("carried_to_verruckt"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=stage.offset + 1, timeout_s=PREP_S + 240.0,
                               map="nazi_zombie_asylum")
        restored = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset, timeout_s=60.0,
                                  map="nazi_zombie_asylum")
        ctx.require("class_restored", restored.fields.get("class") == "titan", restored.raw)
        ws.ready(ctx)
        arrived = health(ctx, "asylum_arrival")
        ctx.require("class_kept", arrived["class"] == "titan", str(arrived))
        ctx.require("juggernog_kept", arrived["t1"] == "juggernog" and arrived["t2"] == "juggernog", str(arrived))

    with ctx.step("stock_jugg_loop_does_not_wipe_it"):
        time.sleep(SETTLE_S)
        settled = health(ctx, "asylum_settled")
        ctx.require("max_health_survives_stock_jugg_loop", settled["maxhealth"] == str(TITAN_JUGG_II), str(settled))
        ctx.require("health_full", settled["health"] == str(TITAN_JUGG_II), str(settled))
        errors = ctx.tail.fatal_errors(stage.offset)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
        ctx.capture("asylum_settled")
