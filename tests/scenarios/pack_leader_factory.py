"""#267: one Pack Leader in a forced round-10 Hellhound Round on Der Riese (Enhanced Mode, ADR-0013).

Arrange: invulnerable host, AI pinned, Hellhound Round 10 arranged after round 1 (see ``_pack_leader``).
Act and assert, in one round:
  - exactly one Pack Leader spawns with the solo round-10 health (8 x 1,045 = 8,360) as "boss_zombie";
  - it runs (never sprints) to a window and in;
  - with every hound knifed the round stays open while it lives;
  - its melee deals regular zombie damage (no multiplier), with the reach under the dog-round ai_meleeRange 100;
  - pinned in place, it is moved back into play (event=unstuck) within 25 s;
  - a Nuke grabbed mid-round leaves it alive and untouched;
  - with Insta-Kill active it survives a real body shot;
  - its real knife death pays 500 and ends the round with the stock Max Ammo at its death spot, beside
    its guaranteed Bonus Points (#269).
"""

import time

import _common as common
import _pack_leader as pl

SCENARIO = pl.scenario(
    "pack_leader_factory",
    "Pack Leader in a forced round-10 Hellhound Round on Der Riese: health, run, regular-damage hits, anti-stall, "
    "Nuke and Insta-Kill immunity, round hold, 500 points and the stock Max Ammo (#267)",
    timeout_s=1500.0,
)

SOLO_ROUND_10_HEALTH = "8360"  # 8 x stock round-10 zombie health 1,045


def run(ctx) -> None:
    with ctx.step("arrange"):
        since = pl.arrange_hellhound_round(ctx, 10)

    with ctx.step("act_clear_round_one"):
        pl.clear_round_one(ctx, 10, since)

    with ctx.step("assert_one_pack_leader"):
        spawn = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=45.0, event="spawn")
        ctx.require("spawn_round", spawn.fields.get("round") == "10", spawn.raw)
        ctx.require("spawn_health", spawn.fields.get("health") == SOLO_ROUND_10_HEALTH, spawn.raw)
        ctx.require("spawn_runs", spawn.fields.get("move") == "run", spawn.raw)
        state = pl.variant(ctx)
        ctx.require("exactly_one", state.get("count") == "1", str(state))
        ctx.require("boss_animname", state.get("animname") == "boss_zombie", str(state))
        ctx.require("full_health", state.get("health") == SOLO_ROUND_10_HEALTH, str(state))
        ctx.require("dog_round_open", state.get("dog_round") == "1" and state.get("round") == "10", str(state))
        common.record(ctx, "spawn", spawn.raw)
        spawn_origin = state["origin"]

    with ctx.step("act_run"):
        # Free, it runs to a window, tears in and starts hunting the (invulnerable) host.
        ctx.send("freeze_ai 0")
        start = pl.vec(pl.variant(ctx)["origin"])
        moved, state = 0.0, {}
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            time.sleep(1.0)
            state = pl.variant(ctx)
            ctx.require("alive", state.get("count") == "1", str(state))
            moved = max(moved, sum((a - b) ** 2 for a, b in zip(pl.vec(state["origin"]), start)) ** 0.5)
            ctx.require("never_sprints", state.get("move") == "run" and state.get("run", "").startswith("run"), str(state))
            if moved >= 100 and state.get("hunting") == "1":
                break
        common.record(ctx, "run_units", round(moved))
        ctx.require("runs_in", moved >= 100, f"moved {moved:.0f}u: {state}")
        ctx.require("past_the_window", state.get("hunting") == "1", str(state))
        ctx.capture("pack_leader_running")

    with ctx.step("assert_round_held"):
        pl.knife_dogs_until_only_the_pack_leader(ctx)
        cursor = ctx.tail.cursor()
        # Stock ends a Hellhound Round 8 s after its last hound; the Pack Leader keeps it open.
        state = pl.wait_game_ms(ctx, 15000)
        ctx.require("round_still_open", state.get("round") == "10" and state.get("dog_round") == "1", str(state))
        ctx.require("no_early_round_end", ctx.tail.first_since(cursor, "BZ_EVENT", "ROUND_START") is None, "")
        ctx.require("no_max_ammo_yet", "full_ammo" not in state.get("drops", ""), str(state))

    with ctx.step("act_melee_reach"):
        # invuln 2: the hits reach the damage hooks (the Pack Leader's logs each one), then the mod's own
        # post-revive shield cancels them. No hounds are left to interfere.
        cursor = ctx.tail.cursor()
        pl.stand(ctx, pl.FLOOR, 90)
        ctx.send("invuln 2")
        ctx.send("freeze_ai 0")
        try:
            hit = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=150.0, event="hit")
            ctx.capture("pack_leader_melee")
        finally:
            ctx.send("freeze_ai 1")
            ctx.send("invuln 1")
        base, dealt, dist = (int(hit.fields[k]) for k in ("base", "damage", "dist"))
        common.record(ctx, "melee_hit", {"base": base, "damage": dealt, "reach_units": dist})
        ctx.require("hits_like_a_regular_zombie", dealt == base and base > 0, hit.raw)
        ctx.require("reach_within_dog_round_melee_range", 0 <= dist <= 110, hit.raw)

    with ctx.step("act_anti_stall"):
        cursor = ctx.tail.cursor()
        pl.stand(ctx, pl.FLOOR, 90)
        x, y, z = pl.vec(spawn_origin)
        ctx.send(f"move_variant {int(x)} {int(y)} {int(z)}")  # pinned by freeze_ai: no progress
        # The rig's game clock can run well behind the wall clock: wait in wall time, judge in game time.
        deadline = time.monotonic() + 120
        unstuck = None
        while unstuck is None and time.monotonic() < deadline:
            time.sleep(2.0)
            pl.variant(ctx)  # stall_ms / tick_ms in the evidence
            found = pl.variant_events(ctx, cursor, "unstuck")
            unstuck = found[0] if found else None
        ctx.require("unstuck", unstuck is not None, str(pl.variant(ctx)))
        ctx.require("unstuck_within_25_game_seconds", int(unstuck.fields["stall_ms"]) <= 25000, unstuck.raw)
        common.record(ctx, "unstuck", unstuck.raw)

    with ctx.step("act_nuke"):
        hp = int(pl.variant(ctx)["health"])
        pl.grab_powerup(ctx, "nuke")
        after = pl.wait_game_ms(ctx, 4000)
        ctx.require("survives_nuke", after.get("count") == "1", str(after))
        ctx.require("nuke_did_no_damage", int(after["health"]) == hp, f"{hp} -> {after.get('health')}")

    with ctx.step("act_insta_kill_body_shot"):
        pl.grab_powerup(ctx, "insta_kill")
        hp = int(pl.variant(ctx)["health"])
        after = pl.shoot_pack_leader(ctx, hp)
        common.record(ctx, "insta_kill_shot", {"before": hp, "after": after.get("health")})
        ctx.require("survives_insta_kill_shot", after.get("count") == "1", str(after))
        ctx.require("shot_landed", int(after.get("health", hp)) < hp, f"{hp} -> {after.get('health')}")

    with ctx.step("act_kill_pack_leader"):
        cursor = ctx.tail.cursor()
        score_before = int(ctx.probe("hud")["score"])
        # A real shot from 160u, so the stock Max Ammo lands out of grab range and can be seen first.
        pl.shoot_pack_leader(ctx, 1, health=1)
        death = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="death")
        ctx.require("kill_paid_500", death.fields.get("points") == "500", death.raw)
        ctx.require("last_enemy_of_the_round", death.fields.get("last") == "1", death.raw)
        score_after = int(ctx.probe("hud")["score"])
        ctx.require("score_rose_by_at_least_500", score_after - score_before >= 500, f"{score_before} -> {score_after}")
        ctx.require("stock_max_ammo_dropped", pl.wait_drops(ctx, "full_ammo", True), str(pl.variant(ctx)))
        # #269: its guaranteed Bonus Points lands on the same spot.
        reward = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="reward")
        ctx.require("bonus_points_dropped", reward.fields.get("dropped") == "1", reward.raw)
        ctx.require("bonus_points_on_the_ground", pl.wait_drops(ctx, "bonus_points", True), str(pl.variant(ctx)))
        ctx.capture("pack_leader_max_ammo")
        x, y, z = pl.vec(death.fields["origin"])
        pl.stand(ctx, (x, y, z), 0)
        ctx.require("max_ammo_grabbed", pl.wait_drops(ctx, "full_ammo", False), str(pl.variant(ctx)))
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=cursor, timeout_s=180.0, round="11")
        ctx.require("one_pack_leader_only", len(pl.variant_events(ctx, since, "spawn")) == 1, "")
        pl.no_missing_assets(ctx)
