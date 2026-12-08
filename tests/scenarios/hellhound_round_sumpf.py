"""#123, #268: a forced round-10 Hellhound Round on Shi No Numa (Enhanced Mode) brings one Pack Leader.

Was #123's natural Gauntlet dog round on Shi No Numa. Since #268 Shi No Numa honours Zombie Gauntlet's
Hellhound Round schedule (``pack_leader_roguelite_sumpf`` checks it); this one forces Hellhound Round 10 in
Enhanced Mode through the same ``level.next_dog_round`` (see ``_pack_leader``) and keeps every kill real.

Arrange: invulnerable host in the starting hut, AI pinned, Hellhound Round 10 after round 1.
Act and assert, in one round:
  - live stock Hellhounds with the packaged assets (no missing Hellhound xanims, #123);
  - exactly one Pack Leader with the solo round-10 health (8 x 1,045 = 8,360) as "boss_zombie", spawned
    from an open zone's spawner: freed, it runs into the hut past a window to the host;
  - pinned, it is moved back into play (event=unstuck) within 25 game seconds, to a spot it can run from;
  - with every hound shot, the round stays open while it lives (Shi No Numa's own dog_death());
  - a grabbed Nuke leaves it untouched and it survives a real body shot under Insta-Kill (the build-time
    Shi No Numa backports of Der Riese's "boss_zombie" branches);
  - its real shot death pays 500 and ends the round: the stock Max Ammo and its Bonus Points (#269) at its
    death spot, then round 11.
"""

import math
import time

import _common as common
import _pack_leader as pl

LAYOUT = pl.SHI_NO_NUMA

SCENARIO = pl.scenario(
    "hellhound_round_sumpf",
    "A forced round-10 Hellhound Round on Shi No Numa: live hounds, one Pack Leader from an open zone, "
    "anti-stall, round hold, Nuke and Insta-Kill immunity, and a normal round end at its death (#123, #268)",
    timeout_s=1800.0,
    map_name=LAYOUT.map_name,
)

SOLO_ROUND_10_HEALTH = "8360"  # 8 x stock round-10 zombie health 1,045


def dist(a, b) -> float:
    return math.dist(a[:2], b[:2])


def run(ctx) -> None:
    with ctx.step("arrange"):
        since = pl.arrange_hellhound_round(ctx, 10, LAYOUT)

    with ctx.step("act_clear_round_one"):
        pl.clear_round_one(ctx, 10, since, LAYOUT)

    with ctx.step("assert_one_pack_leader_and_live_hounds"):
        spawn = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=60.0, event="spawn")
        ctx.require("spawn_round", spawn.fields.get("round") == "10", spawn.raw)
        ctx.require("spawn_health", spawn.fields.get("health") == SOLO_ROUND_10_HEALTH, spawn.raw)
        ctx.require("spawn_runs", spawn.fields.get("move") == "run", spawn.raw)
        state = pl.variant(ctx)
        ctx.require("exactly_one", state.get("count") == "1", str(state))
        ctx.require("boss_animname", state.get("animname") == "boss_zombie", str(state))
        ctx.require("dog_round_open", state.get("dog_round") == "1" and state.get("round") == "10", str(state))
        common.record(ctx, "spawn", spawn.raw)
        spawn_origin = pl.vec(state["origin"])
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and int(state.get("dogs", "0")) == 0:
            time.sleep(0.5)
            state = pl.variant(ctx)
        ctx.require("live_stock_hounds", int(state.get("dogs", "0")) > 0, str(state))
        ctx.capture("pack_leader_spawned")

    with ctx.step("act_runs_in_from_an_open_zone"):
        # Freed, it tears through a window of the hut it spawned outside and hunts the host.
        ctx.send("freeze_ai 0")
        moved, state = 0.0, {}
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            time.sleep(1.0)
            state = pl.variant(ctx)
            ctx.require("alive", state.get("count") == "1", str(state))
            moved = max(moved, dist(pl.vec(state["origin"]), spawn_origin))
            ctx.require("never_sprints", state.get("move") == "run", str(state))
            if moved >= 100 and state.get("hunting") == "1":
                break
        ctx.send("freeze_ai 1")
        common.record(ctx, "run_units", round(moved))
        ctx.require("runs_in", moved >= 100, f"moved {moved:.0f}u: {state}")
        ctx.require("past_the_window", state.get("hunting") == "1", str(state))
        ctx.capture("pack_leader_running")

    with ctx.step("act_anti_stall"):
        cursor = ctx.tail.cursor()
        pl.stand(ctx, LAYOUT.floor, LAYOUT.yaw)
        x, y, z = spawn_origin
        ctx.send(f"move_variant {int(x)} {int(y)} {int(z)}")  # outside, hunting, pinned: no progress
        deadline = time.monotonic() + 150
        unstuck = None
        while unstuck is None and time.monotonic() < deadline:
            time.sleep(2.0)
            pl.variant(ctx)
            found = pl.variant_events(ctx, cursor, "unstuck")
            unstuck = found[0] if found else None
        ctx.require("unstuck", unstuck is not None, str(pl.variant(ctx)))
        ctx.require("unstuck_within_25_game_seconds", int(unstuck.fields["stall_ms"]) <= 25000, unstuck.raw)
        common.record(ctx, "unstuck", unstuck.raw)
        # Shi No Numa has no Der Riese hound locations: it lands on an open area's hound spawner or rise
        # spot, and must be able to run on from there.
        to = pl.vec(unstuck.fields["to"])
        ctx.send("freeze_ai 0")
        try:
            state = pl.wait_game_ms(ctx, 8000)
        finally:
            ctx.send("freeze_ai 1")
        here = pl.vec(state["origin"])
        common.record(ctx, "after_unstuck", {"to": unstuck.fields["to"], "now": state["origin"]})
        ctx.require("runs_on_from_the_spot", dist(here, to) >= 64 or dist(here, LAYOUT.floor) <= 128, str(state))

    with ctx.step("assert_round_held"):
        pl.knife_dogs_until_only_the_pack_leader(ctx, timeout_s=300.0, layout=LAYOUT)
        cursor = ctx.tail.cursor()
        # Stock ends a Hellhound Round 8 s after its last hound; the Pack Leader keeps it open.
        state = pl.wait_game_ms(ctx, 15000)
        ctx.require("round_still_open", state.get("round") == "10" and state.get("dog_round") == "1", str(state))
        ctx.require("no_early_round_end", ctx.tail.first_since(cursor, "BZ_EVENT", "ROUND_START") is None, "")
        ctx.require("no_max_ammo_yet", "full_ammo" not in state.get("drops", ""), str(state))

    with ctx.step("act_nuke"):
        hp = int(pl.variant(ctx)["health"])
        pl.grab_powerup(ctx, "nuke", LAYOUT)
        after = pl.wait_game_ms(ctx, 4000)
        ctx.require("survives_nuke", after.get("count") == "1", str(after))
        ctx.require("nuke_did_no_damage", int(after["health"]) == hp, f"{hp} -> {after.get('health')}")

    with ctx.step("act_insta_kill_body_shot"):
        pl.grab_powerup(ctx, "insta_kill", LAYOUT)
        hp = int(pl.variant(ctx)["health"])
        after = pl.shoot_pack_leader(ctx, hp, layout=LAYOUT)
        common.record(ctx, "insta_kill_shot", {"before": hp, "after": after.get("health")})
        ctx.require("survives_insta_kill_shot", after.get("count") == "1", str(after))
        ctx.require("shot_landed", int(after.get("health", hp)) < hp, f"{hp} -> {after.get('health')}")

    with ctx.step("act_kill_pack_leader"):
        cursor = ctx.tail.cursor()
        score_before = int(ctx.probe("hud")["score"])
        pl.shoot_pack_leader(ctx, 1, health=1, layout=LAYOUT)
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
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=cursor, timeout_s=240.0, round="11")
        ctx.require("one_pack_leader_only", len(pl.variant_events(ctx, since, "spawn")) == 1, "")
        pl.no_missing_assets(ctx)
