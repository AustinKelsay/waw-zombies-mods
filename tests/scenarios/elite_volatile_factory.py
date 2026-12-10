"""#363: the Volatile Elite in round 12 on Der Riese, Enhanced Mode (Base Zombies ADR-0015, #106).

Arrange: invulnerable host, AI pinned, round 12 arranged after round 1 with the round schedule's Elite pinned to the
Volatile (``force_elite volatile plan``; see ``_elite``).
Act and assert:
  - round 12 plans one Volatile mid-round; it is promoted from the round's own zombies with the solo health 3,789,
    keeping the stock "zombie" animname and the movement stock rolled (a round-12 sprint), with its green pulse
    (``misc/fx_exp_raygun_impact``) and its VOLATILE HUD line;
  - fire: a real Flamethrower burst at it logs ``event=resist`` at 25% for the stream's hits, and its burn ticks
    deal 25% of the round-12 tick (close 353 -> 88);
  - with the rest of the round knifed, burst: its real shot kill pays 200, and 0.75 s later it bursts: a regular zombie 70 units away (1,000 health)
    dies to 1x round health (1,263) credited to the host, a 5,000-health one 110 units away loses 1,263, and the
    host 100 units away (``invuln 0`` for this step) loses a flat 40;
  - Cryo: a second Volatile (``force_elite volatile``), frozen by a real Cryo Cannon shot and then killed by a
    second, shattering shot, dies without bursting (``event=burst;state=defused;reason=cryo``, and no burst).
"""

import time

import _common as common
import _elite as el
import _pack_leader as pl
import pack_leader_kit_factory as kit

SCENARIO = el.scenario(
    "elite_volatile_factory",
    "Volatile Elite on Der Riese: promoted mid-round 12 with 3,789 health and stock movement, fire at 25%, a death "
    "burst 0.75 s later (zombies 1x round health for the killer, players a flat 40), defused by a Cryo-chilled kill (#363)",
    timeout_s=2400.0,
)

VOLATILE = el.VOLATILE
SOLO_ROUND_12_HEALTH = "3789"  # 3 x stock round-12 zombie health 1,263
ROUND_12_HEALTH = 1263
FLAME = "m2_flamethrower_zombie"
CRYO = "bz_cryo_cannon"
PISTOL = "zombie_colt"
FLAME_RANGE = 120  # close: within the Flamethrower's 192u close range
CLOSE_TICK, FAR_TICK = 353, 194  # bz_calc_flame_dot_damage at round 12 (zhp 1,263), not upgraded
BURST_RANGE = 100  # the host's distance from the Volatile it kills: inside the 160u burst
BURST_YAW = 90  # a second lane, clear of the fire the Flamethrower leaves along yaw 0
BURST_PITCHES = (11, 8, 14, 5, 17, 2)  # eye 60 above the floor, torso about 40 up at 100 units: atan( 20 / 100 )
KILLED_HP, HURT_HP = 1000, 5000
FLOOR = el.FLOOR


def volatile_health(ctx) -> int | None:
    return el.brute_health(ctx, VOLATILE)


def wait_hold(ctx, game_ms: int) -> None:
    pl.wait_game_ms(ctx, game_ms)


def shoot_until_dead(ctx, spot, yaw: int) -> dict[str, str]:
    """Real pistol shots from FLOOR at the pinned 1-health Volatile at spot, until it is gone."""
    pl.reload(ctx)
    state = pl.variant(ctx)
    for pitch in BURST_PITCHES:
        pl.stand(ctx, FLOOR, yaw)
        ctx.send(f"face {yaw} {pitch}")
        for pull in range(2):
            if el.fire(ctx, False):
                break
            common.record(ctx, f"shot_not_fired_pitch_{pitch}_{pull}", "")
        state = pl.variant(ctx)
        if VOLATILE not in state.get("variants", ""):
            return state
    return state


def force_volatile(ctx, timeout_s: float = 240.0) -> str:
    forced = None
    deadline = time.monotonic() + timeout_s
    while forced is None and time.monotonic() < deadline:
        # force_elite answers ok=0 (no_fresh_zombie) until a fresh zombie is up.
        reply = ctx.bridge.send("force_elite volatile")
        if reply.ok:
            forced = reply.ack.raw
        else:
            time.sleep(2.0)
    ctx.require("force_elite_promoted", forced is not None, str(pl.variant(ctx)))
    return forced


def target_health(ctx, name: str) -> int | None:
    raw = ctx.probe("ai").get(name, "-")
    return None if raw == "-" else int(raw.split("/")[1])


def run(ctx) -> None:
    with ctx.step("arrange"):
        since = el.arrange_round_12(ctx, "volatile")

    with ctx.step("act_clear_round_one"):
        el.clear_round_one(ctx, since)

    with ctx.step("assert_one_volatile_promoted"):
        plan = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=30.0, event="plan")
        common.record(ctx, "plan", plan.raw)
        ctx.require("plan_one_volatile", plan.fields.get("round") == "12" and plan.fields.get("kinds") == VOLATILE, plan.raw)
        promote = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=600.0, event="promote")
        common.record(ctx, "promote", promote.raw)
        ctx.require("promote_volatile", promote.fields.get("id") == VOLATILE and promote.fields.get("kind") == "volatile", promote.raw)
        ctx.require("promote_health", promote.fields.get("health") == SOLO_ROUND_12_HEALTH, promote.raw)
        # Stock movement: a round-12 stock zombie sprints, and the Volatile keeps it (the Brute is forced to run).
        ctx.require("keeps_stock_sprint", promote.fields.get("move") == "sprint", promote.raw)
        ctx.require("promoted_mid_round", int(promote.fields.get("spawned", "-1")) >= 18, promote.raw)
        state = pl.variant(ctx)
        ctx.require("exactly_one", state.get("count") == "1" and state.get("id") == VOLATILE, str(state))
        ctx.require("stock_animname", state.get("animname") == "zombie", str(state))
        ctx.require("volatile_hud_line", state.get("elite_hud") == "0:VOLATILE", str(state))
        fx = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=10.0, event="fx", id=VOLATILE)
        ctx.require("green_pulse_loaded", fx.fields.get("loaded") == "1" and fx.fields.get("fx") == "misc/fx_exp_raygun_impact" and
                    fx.fields.get("tag") == "J_SpineUpper" and fx.fields.get("period_ms") == "2500", fx.raw)
        hud = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=10.0, event="hud", state="show")
        ctx.require("hud_lane_y_132", hud.fields.get("y") == "132" and hud.fields.get("text") == "VOLATILE", hud.raw)

    with ctx.step("act_free_into_play"):
        # Free from where it was promoted (outside a window) until it has torn in and hunts the (invulnerable) host:
        # a pinned Elite teleported inside before it came through its window stands still (#360).
        ctx.send("freeze_ai 0")
        try:
            hunting = ctx.tail.wait_until(lambda t: pl.variant(ctx).get("hunting") == "1", 180, alive=ctx.session.alive)
        finally:
            ctx.send("freeze_ai 1")
        ctx.require("volatile_hunting", bool(hunting), str(pl.variant(ctx)))
        common.record(ctx, "move_when_hunting", pl.variant(ctx).get("move"))

    with ctx.step("capture_readable"):
        ctx.send("move_variant {} {} {} {} 0 180 hold".format(VOLATILE, *el.SHOT_TARGET))
        pl.stand(ctx, FLOOR, el.SHOT_YAW)
        ctx.send(f"face {el.SHOT_YAW} 5")
        time.sleep(1.0)
        ctx.capture_burst("volatile_pulse", 16, 0.2)

    with ctx.step("act_fire_at_25_percent"):
        # set_round skips stock's per-round health steps, so level.zombie_health (which the burn formula reads) is
        # still 165 here; give it stock round 12's 1,263 so the tick is the round-12 one.
        ctx.send(f"round_health {ROUND_12_HEALTH}")
        ctx.send(f"give_weapon {FLAME}")
        kit.hold_weapon(ctx, FLAME)
        spot = el.ahead(FLOOR, el.SHOT_YAW, FLAME_RANGE)
        ctx.send("move_variant {} {} {} {} 0 180 hold".format(VOLATILE, *spot))
        pl.stand(ctx, FLOOR, el.SHOT_YAW)
        ctx.send(f"face {el.SHOT_YAW} 10")
        hp = volatile_health(ctx)
        cursor = ctx.tail.cursor()
        ctx.refocus()
        with ctx.input.hold_button(1):
            time.sleep(0.2)
        ticks = ctx.tail.wait_until(lambda t: len(t.events_since(cursor, "BZ_EVENT", "ELEM_FLAME_DOT")) >= 4, 60.0,
                                    alive=ctx.session.alive)
        wait_hold(ctx, 1500)
        resist = [e for e in pl.variant_events(ctx, cursor, "resist") if e.fields.get("id") == VOLATILE]
        dots = [e.raw for e in ctx.tail.events_since(cursor, "BZ_EVENT", "ELEM_FLAME_DOT")]
        after = volatile_health(ctx)
        common.record(ctx, "fire", {"resist": [e.raw for e in resist], "dots": dots, "health": [hp, after]})
        ctx.require("stream_resisted", bool(resist), str(dots))
        for e in resist:
            f = e.fields
            ctx.require("resist_25", f.get("pct") == "25" and int(f["taken"]) == int(f["dealt"]) * 25 // 100 and
                        f.get("weapon", "").startswith("m2_flamethrower"), e.raw)
        ctx.require("burn_ticks", bool(ticks), str(dots))
        quarter = {str(CLOSE_TICK * 25 // 100), str(FAR_TICK * 25 // 100)}
        tick_dmg = [e.fields.get("damage") for e in ctx.tail.events_since(cursor, "BZ_EVENT", "ELEM_FLAME_DOT")]
        ctx.require("burn_ticks_at_25_percent", tick_dmg and all(d in quarter for d in tick_dmg), str(tick_dmg))
        ctx.require("still_alive_after_the_fire", after is not None and after < hp, f"{hp} -> {after}")
        ctx.send(f"give_weapon {PISTOL}")
        kit.hold_weapon(ctx, PISTOL)

    with ctx.step("act_knife_the_rest"):
        # Every other zombie of the round knifed and none left to come: the round's horde otherwise fills the AI cap
        # and the burst's two arranged zombies cannot spawn. Stock drops held off meanwhile (an auto-grabbed Nuke
        # would kill the Volatile, #360).
        ctx.send("fill_powerup_cap")
        parker = el.Parker(ctx, vid=VOLATILE)
        parker.tick(force=True)
        el.knife_the_rest(ctx, parker)

    with ctx.step("act_burst"):
        spot = el.ahead(FLOOR, BURST_YAW, BURST_RANGE)
        ctx.send("move_variant {} {} {} {} 1 270 hold".format(VOLATILE, *spot))
        # Two regular zombies beside it, out of the line of fire: one dies to 1x round health, one is hurt.
        ctx.send("spawn_zombie_at {} {} {} target0 {}".format(spot[0] + 70, spot[1], spot[2], KILLED_HP))
        ctx.send("spawn_zombie_at {} {} {} target1 {}".format(spot[0] - 110, spot[1], spot[2], HURT_HP))
        ctx.send("freeze_ai 1")
        common.settle(ctx)
        before = {"target0": target_health(ctx, "target0"), "target1": target_health(ctx, "target1")}
        ctx.require("victims_up", before == {"target0": KILLED_HP, "target1": HURT_HP}, str(before))
        score_before = int(ctx.probe("hud")["score"])
        host_before = int(ctx.probe("players")["health"])
        cursor = ctx.tail.cursor()
        ctx.send("invuln 0")
        try:
            shoot_until_dead(ctx, spot, BURST_YAW)
            burst = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=20.0, event="burst")
            host_after = int(ctx.probe("players")["health"])
        finally:
            ctx.send("invuln 1")
        ctx.capture("volatile_burst_after")
        death = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="death")
        reward = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="reward")
        after = {"target0": target_health(ctx, "target0"), "target1": target_health(ctx, "target1")}
        score_after = int(ctx.probe("hud")["score"])
        common.record(ctx, "burst", {"death": death.raw, "reward": reward.raw, "burst": burst.raw, "victims": [before, after],
                                     "host_health": [host_before, host_after], "score": [score_before, score_after]})
        ctx.require("player_kill_paid_200", death.fields.get("killer_kind") == "player" and death.fields.get("points") == "200", death.raw)
        ctx.require("burst_not_defused", burst.fields.get("state") == "burst", burst.raw)
        ctx.require("burst_after_0_75_s", 750 <= int(burst.fields.get("after_ms", "-1")) <= 850, burst.raw)
        ctx.require("burst_numbers", burst.fields.get("radius") == "160" and burst.fields.get("player_dmg") == "40" and
                    burst.fields.get("zombie_dmg") == str(ROUND_12_HEALTH) and burst.fields.get("killer_kind") == "player", burst.raw)
        ctx.require("burst_hit_both_zombies", int(burst.fields.get("zombies", "0")) >= 2 and int(burst.fields.get("killed", "0")) >= 1, burst.raw)
        ctx.require("killed_one", after["target0"] is None, str(after))
        ctx.require("hurt_one_by_1x_round_health", after["target1"] == HURT_HP - ROUND_12_HEALTH, str(after))
        ctx.require("host_in_the_burst", burst.fields.get("players") == "1", burst.raw)
        ctx.require("host_took_a_flat_40", host_before - host_after == 40, f"{host_before} -> {host_after}")
        # 200 bounty + the stock kill points for the Volatile and for the zombie the burst killed (credited to the host).
        ctx.require("burst_kill_credited", score_after - score_before >= 200 + 2 * 50, f"{score_before} -> {score_after}")

    with ctx.step("act_next_round"):
        # The hurt zombie (target1) is round 12's last enemy: knifed, round 13 brings fresh zombies to promote.
        cursor = ctx.tail.cursor()
        deadline = time.monotonic() + 120
        started = None
        while started is None and time.monotonic() < deadline:
            if pl.variant(ctx).get("zombies", "0") != "0":
                el.knife_one(ctx, mode="")
            time.sleep(1.0)
            ctx.tail.poll()
            started = ctx.tail.first_since(cursor, "BZ_EVENT", "ROUND_START", round="13")
        ctx.require("round_13_started", started is not None, str(pl.variant(ctx)))
        pl.stand(ctx, FLOOR, el.SHOT_YAW)

    with ctx.step("act_cryo_defuses"):
        force_volatile(ctx)
        spot = el.ahead(FLOOR, el.SHOT_YAW, el.SHOT_RANGE)
        ctx.send("move_variant {} {} {} {} 0 180 hold".format(VOLATILE, *spot))
        ctx.send("freeze_ai 1")
        ctx.send(f"give_weapon {CRYO}")
        kit.hold_weapon(ctx, CRYO)
        pl.stand(ctx, FLOOR, el.SHOT_YAW)
        cursor = ctx.tail.cursor()
        frozen = kit.fire_until(ctx, "ELEM_CRYO_FREEZE", cursor, f"face {el.SHOT_YAW} 7")
        state = pl.variant(ctx)
        ctx.require("volatile_chilled", state.get("cryo") == "1", str(state))
        ctx.capture("volatile_chilled")
        # One health left: the next Cryo shot shatters it (the Shatter thaws it in the frame of the killing blow).
        ctx.send("move_variant {} {} {} {} 1 180 hold".format(VOLATILE, *spot))
        kill_cursor = ctx.tail.cursor()
        dead = None
        for _ in range(3):
            ctx.send(f"face {el.SHOT_YAW} 7")
            ctx.refocus()
            with ctx.input.hold_button(1):
                time.sleep(0.3)
            dead = ctx.tail.wait_until(lambda t: t.first_since(kill_cursor, "BZ_EVENT", "VARIANT", event="death"), 8.0,
                                       alive=ctx.session.alive)
            if dead:
                break
        ctx.require("cryo_kill", bool(dead), str(pl.variant(ctx)))
        defused = ctx.wait_event("BZ_EVENT", "VARIANT", since=kill_cursor, timeout_s=10.0, event="burst")
        wait_hold(ctx, 2000)
        bursts = [e.raw for e in pl.variant_events(ctx, kill_cursor, "burst")]
        common.record(ctx, "cryo", {"freeze": frozen.raw, "death": dead.raw, "bursts": bursts})
        ctx.require("cryo_kill_by_the_host", dead.fields.get("killer_kind") == "player", dead.raw)
        ctx.require("defused_by_cryo", defused.fields.get("state") == "defused" and defused.fields.get("reason") == "cryo", defused.raw)
        ctx.require("no_burst", len(bursts) == 1, str(bursts))
        pl.no_missing_assets(ctx)
