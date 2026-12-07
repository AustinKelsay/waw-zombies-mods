"""#267: one Pack Leader in a forced round-10 Hellhound Round on Der Riese (Enhanced Mode, ADR-0013).

Arrange: invulnerable host, AI pinned, Hellhound Round 10 arranged after round 1 (see ``_pack_leader``).
Act and assert, in one round:
  - exactly one Pack Leader spawns with the solo round-10 health (8 x 1,045 = 8,360) as "boss_zombie";
  - it runs (never sprints) and its melee lands at 2x, with the reach under the dog-round ai_meleeRange 100;
  - pinned in place, it is moved back into play (event=unstuck) within 25 s;
  - a Nuke grabbed mid-round leaves it alive and untouched;
  - with Insta-Kill active it survives a real body shot;
  - with every hound dead the round stays open while it lives;
  - its real knife death pays 500 and ends the round with the stock Max Ammo at its death spot.
"""

import time

import _common as common
import _pack_leader as pl

SCENARIO = pl.scenario(
    "pack_leader_factory",
    "Pack Leader in a forced round-10 Hellhound Round on Der Riese: health, run, 2x hits, anti-stall, "
    "Nuke and Insta-Kill immunity, round hold, 500 points and the stock Max Ammo (#267)",
    timeout_s=720.0,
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
        ctx.send("freeze_ai 0")
        start = pl.vec(pl.variant(ctx)["origin"])
        moved = 0.0
        deadline = time.monotonic() + 15
        while moved < 100 and time.monotonic() < deadline:
            time.sleep(1.0)
            state = pl.variant(ctx)
            moved = max(moved, sum((a - b) ** 2 for a, b in zip(pl.vec(state["origin"]), start)) ** 0.5)
            ctx.require("never_sprints", state.get("move") == "run" and state.get("run", "").startswith("run"), str(state))
        common.record(ctx, "run_units", round(moved))
        ctx.require("runs_toward_the_host", moved >= 100, f"moved {moved:.0f}u: {state}")
        ctx.capture("pack_leader_running")

    with ctx.step("act_melee_reach"):
        # Take real hits: a high health pool, no invulnerability, the Pack Leader 60u away and free.
        cursor = ctx.tail.cursor()
        ctx.send("health 100000")
        ctx.send("invuln 0")
        ctx.send("move_variant {} {} {}".format(pl.FLOOR[0] + 60, pl.FLOOR[1], pl.FLOOR[2]))
        try:
            hit = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="hit")
            ctx.capture("pack_leader_melee")
        finally:
            # Stock zombie_damage_failsafe() kills a player a zombie touches for 5 s.
            ctx.send("invuln 1")
            ctx.send("freeze_ai 1")
            ctx.send("health 100")
        base, dealt, dist = (int(hit.fields[k]) for k in ("base", "damage", "dist"))
        common.record(ctx, "melee_hit", {"base": base, "damage": dealt, "reach_units": dist})
        ctx.require("hits_twice_as_hard", dealt == 2 * base and base > 0, hit.raw)
        ctx.require("reach_within_dog_round_melee_range", 0 <= dist <= 110, hit.raw)

    with ctx.step("act_anti_stall"):
        cursor = ctx.tail.cursor()
        common.stand_at(ctx, pl.FLOOR, 90)
        x, y, z = pl.vec(spawn_origin)
        ctx.send(f"move_variant {int(x)} {int(y)} {int(z)}")  # pinned by freeze_ai: no progress
        unstuck = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=25.0, event="unstuck")
        common.record(ctx, "unstuck", unstuck.raw)

    with ctx.step("act_nuke"):
        hp = int(pl.variant(ctx)["health"])
        pl.grab_powerup(ctx, "nuke")
        time.sleep(4.0)
        after = pl.variant(ctx)
        ctx.require("survives_nuke", after.get("count") == "1", str(after))
        ctx.require("nuke_did_no_damage", int(after["health"]) == hp, f"{hp} -> {after.get('health')}")

    with ctx.step("act_insta_kill_body_shot"):
        pl.grab_powerup(ctx, "insta_kill")
        hp = int(pl.variant(ctx)["health"])
        after = pl.shoot_pack_leader(ctx, hp)
        common.record(ctx, "insta_kill_shot", {"before": hp, "after": after.get("health")})
        ctx.require("survives_insta_kill_shot", after.get("count") == "1", str(after))
        ctx.require("shot_landed", int(after.get("health", hp)) < hp, f"{hp} -> {after.get('health')}")

    with ctx.step("assert_round_held"):
        pl.knife_dogs_until_only_the_pack_leader(ctx)
        cursor = ctx.tail.cursor()
        # Stock ends a Hellhound Round 8 s after its last hound; the Pack Leader keeps it open.
        time.sleep(15.0)
        state = pl.variant(ctx)
        ctx.require("round_still_open", state.get("round") == "10" and state.get("dog_round") == "1", str(state))
        ctx.require("no_early_round_end", ctx.tail.first_since(cursor, "BZ_EVENT", "ROUND_START") is None, "")
        ctx.require("no_max_ammo_yet", "full_ammo" not in state.get("drops", ""), str(state))

    with ctx.step("act_kill_pack_leader"):
        cursor = ctx.tail.cursor()
        score_before = int(ctx.probe("hud")["score"])
        # A real shot from 160u, so the stock Max Ammo lands out of grab range and can be seen first.
        pl.shoot_pack_leader(ctx, 1, health=1)
        death = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=5.0, event="death")
        ctx.require("kill_paid_500", death.fields.get("points") == "500", death.raw)
        ctx.require("last_enemy_of_the_round", death.fields.get("last") == "1", death.raw)
        score_after = int(ctx.probe("hud")["score"])
        ctx.require("score_rose_by_at_least_500", score_after - score_before >= 500, f"{score_before} -> {score_after}")
        ctx.require("stock_max_ammo_dropped", pl.wait_drops(ctx, "full_ammo", True), str(pl.variant(ctx)))
        ctx.capture("pack_leader_max_ammo")
        x, y, z = pl.vec(death.fields["origin"])
        common.stand_at(ctx, (int(x), int(y), int(z)), 0)
        ctx.require("max_ammo_grabbed", pl.wait_drops(ctx, "full_ammo", False), str(pl.variant(ctx)))
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=cursor, timeout_s=40.0, round="11")
        ctx.require("one_pack_leader_only", len(pl.variant_events(ctx, since, "spawn")) == 1, "")
        pl.no_missing_assets(ctx)
