"""#360: the Elites tracer. One Brute in round 12 on Der Riese, Enhanced Mode (Base Zombies ADR-0015, #106).

Arrange: invulnerable host, AI pinned, round 12 arranged after round 1 (see ``_elite``).
Act and assert:
  - round 12 plans one Elite at the stock solo total (36), mid-round (18 spawned): the round total is readable
    in the round_start hook (level.zombie_total plus the zombie already up);
  - exactly one Brute is promoted from the round's own zombies (no extra AI) with the solo health 5,052,
    keeping the stock "zombie" animname, with its spark pulse and its BRUTE HUD line;
  - it runs and never sprints, also as the round's last zombie, when stock forces a sprint every 0.5 s;
  - its melee deals 1.5x a regular zombie's;
  - with every other zombie knifed the round stays open while it lives;
  - real body shots log event=armour at 50%; a real headshot deals full damage;
  - pinned in place, it is moved back into play (event=unstuck) within 25 game seconds;
  - its real shot kill pays 200 and drops one Power-up, and the round ends;
  - in round 13, force_elite promotes a Brute; with the round's drops at the stock cap its kill pays 200
    and drops nothing (event=reward;drop=capped).
"""

import time

import _common as common
import _elite as el
import _pack_leader as pl

SCENARIO = el.scenario(
    "elite_brute_factory",
    "Elites tracer on Der Riese: one Brute promoted mid-round 12 with 5,052 health, run cycle, 1.5x hits, body-shot "
    "armour, round hold, anti-stall, 200-point bounty and an in-cap Power-up (#360)",
    timeout_s=3000.0,
)

SOLO_ROUND_12_TOTAL = "36"  # stock round_spawning(): 24 + int( 0.5 x 6 x 2.4 x 1.8 )
SOLO_ROUND_12_HEALTH = "5052"  # 4 x stock round-12 zombie health 1,263
BODY_PITCHES = (7, 4, 11, 9, 2, 13)  # eye 60 above the floor, torso about 40 up at 160 units: atan( 20 / 160 )
HEAD_PITCHES = (0, -1, 1, -2, 2, -3, -1)  # seven aims: the Colt holds 8, and each attempt reloads first
HEAD_LOCS = {"head", "helmet", "neck"}


def armour_events(ctx, since: int) -> list:
    return [e for e in pl.variant_events(ctx, since, "armour") if e.fields.get("id") == el.BRUTE]


def run(ctx) -> None:
    with ctx.step("arrange"):
        since = el.arrange_round_12(ctx)
        # #362: the round's kind is drawn from every shipped Elite; this check needs the Brute.
        ctx.send("pin_elite brute")

    with ctx.step("act_clear_round_one"):
        el.clear_round_one(ctx, since)

    with ctx.step("assert_plan"):
        plan = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=30.0, event="plan")
        common.record(ctx, "plan", plan.raw)
        ctx.require("plan_round_12", plan.fields.get("round") == "12", plan.raw)
        ctx.require("one_elite", plan.fields.get("count") == "1" and plan.fields.get("kinds") == el.BRUTE, plan.raw)
        ctx.require("round_total_readable_at_round_start", plan.fields.get("total") == SOLO_ROUND_12_TOTAL, plan.raw)
        ctx.require("mid_round_threshold", plan.fields.get("thresholds") == "18", plan.raw)

    with ctx.step("assert_one_brute_promoted"):
        promote = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=600.0, event="promote")
        common.record(ctx, "promote", promote.raw)
        ctx.require("promote_round", promote.fields.get("round") == "12", promote.raw)
        ctx.require("promote_health", promote.fields.get("health") == SOLO_ROUND_12_HEALTH, promote.raw)
        ctx.require("promote_runs", promote.fields.get("move") == "run", promote.raw)
        ctx.require("promoted_mid_round", int(promote.fields.get("spawned", "-1")) >= 18, promote.raw)
        ctx.require("not_forced", promote.fields.get("forced") == "0", promote.raw)
        ctx.require("no_spawn", pl.variant_events(ctx, since, "spawn") == [], "")
        state = pl.variant(ctx)
        ctx.require("exactly_one", state.get("count") == "1" and state.get("id") == el.BRUTE, str(state))
        ctx.require("stock_animname", state.get("animname") == "zombie", str(state))
        ctx.require("full_health", state.get("health") == SOLO_ROUND_12_HEALTH, str(state))
        ctx.require("brute_hud_line", state.get("elite_hud") == "0:BRUTE", str(state))
        fx = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=10.0, event="fx")
        ctx.require("spark_pulse_loaded", fx.fields.get("loaded") == "1" and fx.fields.get("tag") == "J_SpineUpper", fx.raw)
        hud = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=10.0, event="hud", state="show")
        ctx.require("hud_lane_y_132", hud.fields.get("y") == "132" and hud.fields.get("text") == "BRUTE", hud.raw)
        spawn_origin = state["origin"]

    with ctx.step("act_run"):
        # Free from where it was promoted (outside a window), it runs to the window, tears in and hunts the
        # (invulnerable) host, on its run cycle among a sprinting round-12 horde.
        ctx.send("freeze_ai 0")
        start = pl.vec(pl.variant(ctx)["origin"])
        moved, state, samples = 0.0, {}, 0
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            time.sleep(1.0)
            state = pl.variant(ctx)
            ctx.require("alive", el.BRUTE in state.get("variants", ""), str(state))
            moved = max(moved, sum((a - b) ** 2 for a, b in zip(pl.vec(state["origin"]), start)) ** 0.5)
            ctx.require("never_sprints", state.get("move") == "run" and state.get("sprint_anim") == "0", str(state))
            samples += 1
            if moved >= 100 and state.get("hunting") == "1" and samples >= 8:
                break
        ctx.send("freeze_ai 1")
        common.record(ctx, "run_units", round(moved))
        ctx.require("runs", moved >= 100, f"moved {moved:.0f}u: {state}")
        ctx.require("past_the_window", state.get("hunting") == "1", str(state))
        ctx.capture("brute_running")

    with ctx.step("capture_readable"):
        # Pinned 160 units ahead, turned to face the host, for the spark pulse and the HUD line.
        ctx.send("move_variant {} {} {} {} 0 180 hold".format(el.BRUTE, *el.SHOT_TARGET))
        pl.stand(ctx, el.FLOOR, el.SHOT_YAW)
        ctx.send(f"face {el.SHOT_YAW} 5")
        time.sleep(1.0)
        ctx.capture_burst("brute_sparks", 12, 0.15)

    with ctx.step("act_melee_hit"):
        # invuln 2: the hits reach the damage hooks (the Brute's logs each one), then the mod's own post-revive
        # shield cancels them.
        cursor = ctx.tail.cursor()
        pl.stand(ctx, el.FLOOR, el.KNIFE_YAW)
        ctx.send("move_variant {} {} {} {}".format(el.BRUTE, *el.ahead(el.FLOOR, el.KNIFE_YAW, 56)))
        ctx.send("invuln 2")
        ctx.send("freeze_ai 0")
        hit = None
        try:
            deadline = time.monotonic() + 150
            while hit is None and time.monotonic() < deadline:
                time.sleep(1.0)
                found = [e for e in pl.variant_events(ctx, cursor, "hit") if e.fields.get("id") == el.BRUTE]
                hit = found[0] if found else None
            ctx.capture("brute_melee")
        finally:
            ctx.send("freeze_ai 1")
            ctx.send("invuln 1")
        ctx.require("brute_hit", hit is not None, str(pl.variant(ctx)))
        base, dealt = int(hit.fields["base"]), int(hit.fields["damage"])
        common.record(ctx, "melee_hit", {"base": base, "damage": dealt, "reach_units": int(hit.fields["dist"])})
        ctx.require("hits_one_and_a_half_times", base > 0 and dealt == int(base * 1.5), hit.raw)
        ctx.require("never_one_hit_downs", dealt < 100, hit.raw)

    parker = el.Parker(ctx)
    with ctx.step("act_knife_the_rest"):
        # A knifed zombie's stock drop lands 48 units from the host, inside grab range: a Nuke grabbed there
        # kills the Brute with no attacker (no bounty, no drop, as designed). Hold stock drops off meanwhile.
        drops = pl.variant(ctx).get("round_drops", "0")
        common.record(ctx, "round_drops_before_knifing", drops)
        ctx.send("fill_powerup_cap")
        parker.tick(force=True)
        el.knife_the_rest(ctx, parker)

    with ctx.step("assert_round_held"):
        cursor = ctx.tail.cursor()
        # Stock ends an ordinary round once no enemy is left; the Brute is one, and the round's last zombie.
        start_t = int(pl.variant(ctx)["t"])
        sprint_seen = 0
        state = pl.variant(ctx)
        deadline = time.monotonic() + 120
        while int(state["t"]) - start_t < 15000 and time.monotonic() < deadline:
            parker.tick()
            time.sleep(1.0)
            state = pl.variant(ctx)
            sprint_seen += int(state.get("sprint_anim") == "1")
        ctx.require("game_time_15s_passed", int(state["t"]) - start_t >= 15000, str(state))
        ctx.require("round_still_open", state.get("round") == "12" and el.BRUTE in state.get("variants", ""), str(state))
        ctx.require("no_early_round_end", ctx.tail.first_since(cursor, "BZ_EVENT", "ROUND_START") is None, "")
        common.record(ctx, "last_zombie_sprint_samples", sprint_seen)
        ctx.require("last_zombie_never_sprints", sprint_seen == 0, f"{sprint_seen} samples on a sprint anim")

    with ctx.step("act_body_shot_armour"):
        cursor = ctx.tail.cursor()
        hp = el.brute_health(ctx)
        el.shoot_brute(ctx, BODY_PITCHES, stop=lambda s: bool(armour_events(ctx, cursor)))
        body = [e for e in armour_events(ctx, cursor) if e.fields.get("loc") not in HEAD_LOCS]
        common.record(ctx, "body_armour", [e.raw for e in body])
        ctx.require("body_shot_armoured", bool(body), str(pl.variant(ctx)))
        first = body[0].fields
        ctx.require("half_damage", first.get("pct") == "50" and int(first["taken"]) == int(first["dealt"]) // 2, body[0].raw)
        ctx.require("health_fell_by_the_armoured_share", el.brute_health(ctx) <= hp - int(first["taken"]), f"{hp} -> {pl.variant(ctx)}")

    with ctx.step("act_headshot_full_damage"):
        cursor = ctx.tail.cursor()
        head = []

        def landed(_state) -> bool:
            head[:] = [e for e in armour_events(ctx, cursor) if e.fields.get("loc") in HEAD_LOCS]
            return bool(head)

        for attempt in range(4):
            el.shoot_brute(ctx, HEAD_PITCHES, ads=True, stop=landed)
            if landed(None):
                break
        common.record(ctx, "head_armour", [e.raw for e in head])
        common.record(ctx, "all_armour_hits", [e.raw for e in armour_events(ctx, cursor)])
        ctx.require("headshot_landed", bool(head), str(pl.variant(ctx)))
        f = head[0].fields
        ctx.require("headshot_full_damage", f.get("pct") == "100" and f.get("taken") == f.get("dealt") and f.get("refund") == "0", head[0].raw)

    with ctx.step("act_anti_stall"):
        cursor = ctx.tail.cursor()
        pl.stand(ctx, el.FLOOR, el.KNIFE_YAW)
        x, y, z = pl.vec(spawn_origin)
        ctx.send(f"move_variant {el.BRUTE} {int(x)} {int(y)} {int(z)}")  # pinned by freeze_ai: no progress
        deadline = time.monotonic() + 150
        unstuck = None
        while unstuck is None and time.monotonic() < deadline:
            time.sleep(2.0)
            pl.variant(ctx)
            found = [e for e in pl.variant_events(ctx, cursor, "unstuck") if e.fields.get("id") == el.BRUTE]
            unstuck = found[0] if found else None
        parker.tick(force=True)
        ctx.require("unstuck", unstuck is not None, str(pl.variant(ctx)))
        ctx.require("unstuck_within_25_game_seconds", int(unstuck.fields["stall_ms"]) <= 25000, unstuck.raw)
        common.record(ctx, "unstuck", unstuck.raw)

    with ctx.step("act_kill_brute"):
        ctx.send(f"fill_powerup_cap {drops}")  # the round's own drops back, under the cap
        cursor = ctx.tail.cursor()
        score_before = int(ctx.probe("hud")["score"])
        el.shoot_brute(ctx, BODY_PITCHES, health=1, stop=lambda s: el.BRUTE not in s.get("variants", ""))
        death = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="death")
        common.record(ctx, "death", death.raw)
        ctx.require("player_kill", death.fields.get("killer_kind") == "player", death.raw)
        ctx.require("kill_paid_200", death.fields.get("points") == "200", death.raw)
        score_after = int(ctx.probe("hud")["score"])
        ctx.require("score_rose_by_at_least_200", score_after - score_before >= 200, f"{score_before} -> {score_after}")
        reward = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="reward")
        common.record(ctx, "reward", reward.raw)
        name = reward.fields.get("drop", "")
        ctx.require("one_powerup_dropped", name not in ("", "none", "capped"), reward.raw)
        ctx.require("inside_the_cap", int(reward.fields["drops"]) < int(reward.fields["cap"]), reward.raw)
        ctx.require("powerup_on_the_ground", pl.wait_drops(ctx, name, True), str(pl.variant(ctx)))
        hud_clear = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="hud", state="clear")
        ctx.require("hud_line_cleared", hud_clear.fields.get("reason") == "death", hud_clear.raw)
        ctx.capture("brute_reward")
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=cursor, timeout_s=240.0, round="13")
        promotes_12 = [e for e in pl.variant_events(ctx, since, "promote") if e.fields.get("round") == "12"]
        ctx.require("one_brute_in_round_12", len(promotes_12) == 1, str([e.raw for e in promotes_12]))

    with ctx.step("act_capped_kill"):
        cursor = ctx.tail.cursor()
        forced = None
        deadline = time.monotonic() + 240
        while forced is None and time.monotonic() < deadline:
            # force_elite answers ok=0 (no_fresh_zombie) until a fresh round-13 zombie is up.
            reply = ctx.bridge.send("force_elite brute")
            if reply.ok:
                forced = reply.ack.raw
            else:
                time.sleep(2.0)
        common.record(ctx, "force_elite", str(forced))
        ctx.require("force_elite_promoted", forced is not None, str(pl.variant(ctx)))
        promote = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="promote", forced="1")
        ctx.require("forced_round_13_brute", promote.fields.get("round") == "13", promote.raw)
        cap = ctx.send("fill_powerup_cap")
        common.record(ctx, "fill_powerup_cap", cap.ack.raw)
        state = pl.variant(ctx)
        common.record(ctx, "round_drops", state.get("round_drops"))
        el.shoot_brute(ctx, BODY_PITCHES, health=1, stop=lambda s: el.BRUTE not in s.get("variants", ""))
        reward = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="reward")
        common.record(ctx, "capped_reward", reward.raw)
        ctx.require("capped_kill_still_pays_200", reward.fields.get("points") == "200", reward.raw)
        ctx.require("drop_capped", reward.fields.get("drop") == "capped", reward.raw)
        ctx.require("cap_is_the_rounds_drops", reward.fields.get("drops") == reward.fields.get("cap"), reward.raw)
        pl.no_missing_assets(ctx)

