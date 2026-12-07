"""Brawler II and the Melee Slot Blade Boomerang cross a Stage Transition; the wall buys rebuild (ADR-0011).

Nacht -> Verruckt, one round per Stage. On Nacht: Brawler and Brawler II by real click at the Perk
Station, the Blade Boomerang from its Nacht wall buy with real F. Across the Transition the Base Zombies
bridge must restore the Melee Slot weapon and the perk (``GAUNTLET_BZ_RESTORED melee_slot=boomerang
brawler=2``). On Verruckt the four Verruckt wall buys must spawn fresh on the new map, the Boomerang must
still throw with the real melee key and come back, and a War Club bought with real F from a rebuilt wall
must replace it.
"""

import _common as common
import _matrix
import _world_state as ws
from waw_harness.scenarios import Scenario

PREP_S = 75
ORDER = ("prototype", "asylum", "sumpf", "factory")
VERRUCKT_WALLBUYS = ["blade_boomerang", "equip_bowie", "portal_grenade", "war_club"]

SCENARIO = Scenario(
    id="melee_gauntlet_carryover",
    title="Brawler II and the Melee Slot Boomerang cross the Stage Transition; wall buys rebuild on Verruckt",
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


def run(ctx) -> None:
    with ctx.step("nacht_gear_up"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, map=SCENARIO.map_name)
        ws.ready(ctx)
        ctx.send(f"points {ws.FUNDS}")
        plan = _matrix.NACHT.stations
        common.buy_from_station(ctx, "perks", "btn_perk_brawler", "brawler", cost=common.BRAWLER_COST, spots=plan)
        common.buy_from_station(ctx, "perks", "btn_t2_brawler", "brawler", cost=common.BRAWLER_T2_COST, spots=plan)
        common.buy_from_wall(ctx, "blade_boomerang")
        weapons = ctx.probe("weapons")
        perks = ctx.probe("perks")
        common.record(ctx, "nacht", {"weapons": weapons, "perks": perks})
        primaries = weapons.get("primaries", "")
        ctx.require("nacht_boomerang_in_melee_slot", weapons.get("melee") == "boomerang", str(weapons))
        ctx.require("nacht_brawler_ii", "brawler" in perks.get("t2", "").split(","), str(perks))

    with ctx.step("carried_to_verruckt"):
        nacht_stage = stage
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=stage.offset + 1, timeout_s=PREP_S + 240.0,
                               map="nazi_zombie_asylum")
        restored = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset, timeout_s=60.0,
                                  map="nazi_zombie_asylum")
        ctx.require("melee_slot_restored", restored.fields.get("melee_slot") == "boomerang", restored.raw)
        ctx.require("brawler_ii_restored", restored.fields.get("brawler") == "2", restored.raw)
        ws.ready(ctx)
        weapons = ctx.probe("weapons")
        perks = ctx.probe("perks")
        common.record(ctx, "asylum_arrival", {"weapons": weapons, "perks": perks})
        ctx.require("boomerang_kept", weapons.get("melee") == "boomerang", str(weapons))
        ctx.require("brawler_kept", "brawler" in perks.get("t1", "").split(",")
                    and "brawler" in perks.get("t2", "").split(","), str(perks))
        ctx.check("no_primary_slot_used", weapons.get("primaries") == primaries, str(weapons))

    with ctx.step("wall_buys_rebuilt"):
        # The wall buys spawn in bz_init, before Verruckt logs its STAGE_INIT.
        spawns = [e for e in ctx.tail.events_since(nacht_stage.offset, "BZ_EVENT", "WALLBUY_SPAWN")
                  if e.fields.get("map") == "nazi_zombie_asylum"]
        ctx.require("verruckt_wall_buys_spawned", sorted(e.fields.get("item") for e in spawns) == VERRUCKT_WALLBUYS,
                    str([e.raw for e in spawns]))
        ctx.require("live_wall_buys", sorted(common.wallbuys(ctx)) == VERRUCKT_WALLBUYS)

    with ctx.step("boomerang_still_throws"):
        spot = common.stand_at_wall(ctx, "blade_boomerang")
        ctx.check("carried_boomerang_reads_owned", "owned" in ctx.probe("wallbuys").get("prompt_text", ""))
        (sx, sy, sz), yaw = spot["stand"], (spot["yaw"] + 180) % 360
        ctx.send(f"teleport {sx} {sy} {sz} {yaw} 0")
        common.settle(ctx)
        cursor = ctx.tail.cursor()
        ctx.refocus()
        ctx.input.press("v", 0.1)
        thrown = ctx.wait_event("BZ_EVENT", "SPECIAL_BOOMERANG_THROW", since=cursor, timeout_s=4.0)
        back = ctx.wait_event("BZ_EVENT", "SPECIAL_BOOMERANG_RETURN", since=cursor, timeout_s=6.0)
        ctx.require("thrown_with_brawler_ii", thrown.fields.get("brawler") == "2", thrown.raw)
        ctx.require("caught_after_transition", back.fields.get("caught") == "1", back.raw)

    with ctx.step("rebuilt_wall_sells"):
        ctx.send(f"points {ws.FUNDS}")
        common.buy_from_wall(ctx, "war_club")
        weapons = ctx.probe("weapons")
        ctx.require("war_club_replaces_boomerang", weapons.get("melee") == "war_club", str(weapons))
        errors = ctx.tail.fatal_errors(stage.offset)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
        ctx.capture("verruckt_after_war_club")
