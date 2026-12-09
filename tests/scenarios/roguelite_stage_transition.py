"""Gauntlet Roguelite across a Stage Transition, Nacht -> Verruckt (Gauntlet ADR-0004). RUN ON THE RIG.

Nacht: buy a Standard Perk's Tier 1 and Tier 2 at its Perk Machine with real Use. The Stage clears
on its first round (test knobs) and the Run moves on to Verruckt.

Assert: the perk and its Tier 2 arrive on Verruckt (ADR-0004 carryover), the mode is still
Roguelite there (no Perk Station, a fresh roll), and the new roll avoids Nacht's 3 perks and says
so in ``previous=``.
"""

import _common as common
from _next_map import require_hud_announcement
import _roguelite as rl
import _world_state as ws
from waw_harness.scenarios import Scenario

PREP_S = 75
ORDER = ("prototype", "asylum", "sumpf", "factory")

SCENARIO = Scenario(
    id="roguelite_stage_transition",
    title="Gauntlet Roguelite: a Perk Machine perk carries Nacht -> Verruckt, and Verruckt rolls 3 new machines",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=ws.run_dvars(
        1, 1, ORDER,
        ("gauntlet_roguelite", "1"),
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_test_autoclear", "1"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=900.0,
    render_timeout_s=0.0,
)


def run(ctx) -> None:
    with ctx.step("nacht_buy_at_a_machine"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, map=SCENARIO.map_name)
        require_hud_announcement(ctx, stage, label="ROGUELITE", expected="nazi_zombie_asylum")
        roll, spawned = rl.machines(ctx, SCENARIO.map_name)
        nacht_perks = rl.require_roll(ctx, "prototype", roll, spawned)
        ws.ready(ctx)
        ctx.send(f"points {ws.FUNDS}")
        standard = [m for m in spawned if m["perk"] in rl.STANDARD_PRICE]
        ctx.require("a_standard_perk_machine", bool(standard), str(spawned))
        bought = standard[0]["perk"]
        rl.buy_tiers(ctx, standard[0])
        common.record(ctx, "bought", bought)

    with ctx.step("verruckt_keeps_the_perk_and_rolls_anew"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=stage.offset + 1, timeout_s=PREP_S + 240.0,
                               map="nazi_zombie_asylum")
        require_hud_announcement(ctx, stage, label="ROGUELITE", expected="nazi_zombie_sumpf")
        restored = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset, timeout_s=60.0,
                                  map="nazi_zombie_asylum")
        common.record(ctx, "restored", dict(restored.fields))
        roll, spawned = rl.machines(ctx, "nazi_zombie_asylum", cursor=ctx.tail.map_cursor())
        new_perks = rl.require_roll(ctx, "asylum", roll, spawned)
        ctx.require("previous_is_nacht_roll", sorted(roll.get("previous", "").split(",")) == sorted(nacht_perks), roll.get("previous", ""))
        ctx.require("no_repeat_from_nacht", not set(new_perks) & set(nacht_perks), f"{new_perks} vs {nacht_perks}")
        ws.ready(ctx)
        perks = ctx.probe("perks")
        common.record(ctx, "asylum_perks", perks)
        ctx.require("tier1_carried", bought in perks.get("t1", "").split(","), str(perks))
        ctx.require("tier2_carried", bought in perks.get("t2", "").split(","), str(perks))
        spawns = sorted(e.fields.get("station") for e in ctx.tail.events_since(ctx.tail.map_cursor(), "BZ_EVENT", "STATION_SPAWN"))
        ctx.require("still_no_perk_station", "perks" not in spawns and bool(spawns), str(spawns))
        ctx.capture("asylum_arrival_hud")
        errors = ctx.tail.fatal_errors(stage.offset)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
