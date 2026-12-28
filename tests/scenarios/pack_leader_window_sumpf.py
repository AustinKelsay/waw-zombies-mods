"""Kill the last Pack Leader outside Shi No Numa's playable area and collect both rewards."""

from dataclasses import replace

import _common as common
import _pack_leader as pl
from pack_leader_readable_sumpf import wait_for_hut
from pap_perks_gauntlet_carryover import reserves

# The far end of the starting hut's eastward firing lane is outside
# playable_area. Stock would remove Max Ammo dropped at the death spot.
HUT = pl.SHI_NO_NUMA
WINDOW = replace(HUT, shot_stand=(10599, 650, -527), shot_yaw=0, shot_range=115)
SCENARIO = replace(
    pl.scenario("pack_leader_window_sumpf", "Recover both rewards from a last-enemy Pack Leader outside the hut",
                timeout_s=650.0, map_name=HUT.map_name),
    tiers=(), explicit_only=True, render_timeout_s=0.0,
)


def run(ctx) -> None:
    wait_for_hut(ctx)
    with ctx.step("arrange"):
        since = pl.arrange_hellhound_round(ctx, 10, layout=HUT)
        pl.clear_round_one(ctx, 10, since, layout=HUT)
        ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=45.0, event="spawn")
        state = pl.knife_dogs_until_only_the_pack_leader(ctx, layout=HUT)
        ctx.require("no_prior_max_ammo", "full_ammo" not in state.get("drops", ""), str(state))

    with ctx.step("shoot_beyond_window"):
        before = reserves(ctx.probe("weapons"))["zombie_colt"][0]
        ctx.require("colt_needs_ammo", before < 80, str(before))
        cursor = ctx.tail.cursor()
        pl.shoot_pack_leader(ctx, 1, health=1, layout=WINDOW)
        death = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="death")
        ctx.require("last_enemy", death.fields.get("last") == "1", death.raw)
        reward = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="reward")
        ctx.require("bonus_points_dropped", reward.fields.get("dropped") == "1", reward.raw)
        ctx.require("moved_inside", reward.fields.get("moved") == "1"
                    and reward.fields["origin"] != death.fields["origin"], reward.raw)

    with ctx.step("collect_both"):
        # The shooter is usually the nearest playable point. Both drops
        # can be collected before the first probe sees anything on the floor.
        pl.stand(ctx, pl.vec(reward.fields["origin"]), 0)
        bonus = ctx.wait_event("BZ_EVENT", "POWERUP", since=cursor, timeout_s=10.0, id="bonus_points")
        ctx.require("bonus_collected", bonus.fields.get("amount") == "500", bonus.raw)

        def full_reserve(_):
            stock = reserves(ctx.probe("weapons"))["zombie_colt"][0]
            return stock if stock == 80 else None

        after = ctx.tail.wait_until(full_reserve, 10.0, alive=ctx.session.alive)
        ctx.require("stock_max_ammo_refilled_colt", after == 80, str(after))
        common.record(ctx, "pickups", dict(death=death.raw, reward=reward.raw, bonus=bonus.raw,
                                          reserve_before=before, reserve_after=after))
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=cursor, timeout_s=90.0, round="11")
        pl.no_missing_assets(ctx)
