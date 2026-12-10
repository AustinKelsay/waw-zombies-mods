"""#363: how the Power-ups, the Wunderwaffe and the mod's own kit treat an Elite (the Volatile), live in round 12 on
Der Riese, Enhanced Mode (Base Zombies ADR-0015, #106, operator decision 3 of 2026-12-10).

Arrange as ``elite_volatile_factory`` (see ``_elite``): invulnerable host, AI pinned, round 12 after round 1 with the
round schedule's Elite pinned to the Volatile, and the Assassin Class bought at the Class Altar with a real click.
Once the Volatile is promoted and has come into play, and the rest of round 12 is knifed:
  - War Club: a real swing (V) damages it and knocks back only the regular zombie beside it
    (``SPECIAL_WAR_CLUB_SMASH;knockbacks=1``);
  - Assassin: a real run (W) slips through a pinned regular zombie (``ghost=1``) but never starts a slip-through on
    the Elite (``ghost=0`` throughout, the host reaching its body);
  - Wunderwaffe: a real shot kills it at full health, a player kill (200 bounty);
  - Insta-Kill: in round 13, a second Volatile (``force_elite volatile``) dies to one real pistol body shot at full health while
    Insta-Kill is on, a player kill (200 bounty);
  - Nuke: a third Volatile dies to a grabbed Nuke with no attacker: no bounty, no drop, and no burst
    (``event=burst;state=defused;reason=no_attacker``).
"""

from __future__ import annotations

import time

import _common as common
import _elite as el
import _pack_leader as pl
import pack_leader_kit_factory as kit

SCENARIO = el.scenario(
    "elite_kit_factory",
    "Elite (Volatile) vs the kit in round 12 on Der Riese: the War Club does not knock it back, Ghost Slip-Through "
    "stops at it, the Wunderwaffe and Insta-Kill kill it for the bounty, a Nuke kill pays nothing and never bursts (#363)",
    timeout_s=2400.0,
)

FUNDS = 40000
FLOOR = el.FLOOR
VOLATILE = el.VOLATILE
SOLO_ROUND_12_HEALTH = 3789
PISTOL = "zombie_colt"
TESLA = "tesla_gun"
CLUB_REACH = kit.CLUB_REACH
LANE = kit.LANE
SLIP_AHEAD = kit.SLIP_AHEAD


def volatile_alive(state) -> bool:
    return VOLATILE in state.get("variants", "")


def wait_death(ctx, cursor: int, timeout_s: float = 20.0):
    return ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=timeout_s, event="death", id=VOLATILE)


def force_volatile(ctx) -> None:
    forced = None
    deadline = time.monotonic() + 240
    while forced is None and time.monotonic() < deadline:
        reply = ctx.bridge.send("force_elite volatile")
        if reply.ok:
            forced = reply.ack.raw
        else:
            time.sleep(2.0)
    common.record(ctx, "force_elite", str(forced))
    ctx.require("force_elite_promoted", forced is not None, str(pl.variant(ctx)))


def next_round(ctx, round_num: int) -> None:
    """The round's last zombies knifed (the Elite already dead) until round_num starts, bringing fresh zombies."""
    cursor = ctx.tail.cursor()
    deadline = time.monotonic() + 180
    started = None
    while started is None and time.monotonic() < deadline:
        if pl.variant(ctx).get("zombies", "0") != "0":
            el.knife_one(ctx, mode="")
        time.sleep(1.0)
        ctx.tail.poll()
        started = ctx.tail.first_since(cursor, "BZ_EVENT", "ROUND_START", round=str(round_num))
    ctx.require(f"round_{round_num}_started", started is not None, str(pl.variant(ctx)))
    pl.stand(ctx, FLOOR, el.SHOT_YAW)


def run(ctx) -> None:
    with ctx.step("arrange"):
        since = el.arrange_round_12(ctx, "volatile")
        ctx.send(f"points {FUNDS}")
        common.open_station(ctx, "class")
        event = common.click_item(ctx, "class", "btn_class_assassin", "assassin")
        common.close_station(ctx)
        common.expect_purchase(ctx, event, status="ok", cost=common.CLASS_COST, score_before=FUNDS)
        ctx.require("class_assassin", ctx.probe("perks").get("class") == "assassin", str(ctx.probe("perks")))
        pl.stand(ctx, FLOOR, el.KNIFE_YAW)

    with ctx.step("act_clear_round_one"):
        el.clear_round_one(ctx, since)

    with ctx.step("assert_volatile"):
        promote = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=600.0, event="promote")
        common.record(ctx, "promote", promote.raw)
        ctx.require("volatile_promoted", promote.fields.get("id") == VOLATILE, promote.raw)
        # Hold stock drops off while the round runs: a stock Nuke grabbed here would end the test early (#360).
        ctx.send("fill_powerup_cap")

    with ctx.step("arrange_kit"):
        for item in ("war_club",):
            event = common.buy_from_wall(ctx, item)
            common.record(ctx, f"bought_{item}", event.raw)
        ctx.send(f"give_weapon {TESLA}")
        pl.stand(ctx, FLOOR, 0)
        ctx.send("freeze_ai 0")
        try:
            hunting = ctx.tail.wait_until(lambda t: pl.variant(ctx).get("hunting") == "1", 180, alive=ctx.session.alive)
        finally:
            ctx.send("freeze_ai 1")
        ctx.require("volatile_hunting", bool(hunting), str(pl.variant(ctx)))
        kit.hold_weapon(ctx, PISTOL)

    with ctx.step("act_knife_the_rest"):
        # Every other zombie of round 12 knifed: the horde otherwise fills the AI cap and the arranged zombies
        # below cannot spawn.
        parker = el.Parker(ctx, vid=VOLATILE)
        parker.tick(force=True)
        el.knife_the_rest(ctx, parker)

    with ctx.step("act_war_club_no_knockback"):
        ctx.send("spawn_zombie_at {} {} {} target0 5000".format(*kit.at(FLOOR, 44, 28)))
        ctx.send("move_variant {} {} {} {} 0 180 hold".format(VOLATILE, *kit.at(FLOOR, CLUB_REACH, -12)))
        ctx.send("freeze_ai 1")
        pl.stand(ctx, FLOOR, 0)
        hp = el.brute_health(ctx, VOLATILE)
        cursor = ctx.tail.cursor()
        ctx.refocus()
        ctx.input.press("v", 0.1)
        smash = ctx.wait_event("BZ_EVENT", "SPECIAL_WAR_CLUB_SMASH", since=cursor, timeout_s=10.0)
        after = el.brute_health(ctx, VOLATILE)
        common.record(ctx, "war_club", {"smash": smash.raw, "before": hp, "after": after})
        ctx.require("club_damaged_it", after is not None and after < hp, f"{hp} -> {after}")
        ctx.require("both_in_the_smash", int(smash.fields.get("cleave_hits", "0")) + 1 >= 2, smash.raw)
        ctx.require("only_the_regular_zombie_knocked_back", smash.fields.get("knockbacks") == "1", smash.raw)

    with ctx.step("act_assassin_cannot_slip_through"):
        ctx.send("spawn_zombie_at {} {} {} target1 5000".format(*kit.at(LANE, SLIP_AHEAD)))
        lane = kit.at(LANE, 0, -240)
        ctx.send("move_variant {} {} {} {} 0 180 hold".format(VOLATILE, *kit.at(lane, SLIP_AHEAD)))
        # The slip-through shows in the probe for only a sample or two before the host stops (the passing
        # pack_leader_kit_factory run caught 2): up to three runs at it.
        control = []
        for attempt in range(3):
            run = kit.run_into(ctx, LANE)
            control.extend(run)
            if any(g for _, _, g in run):
                break
        common.record(ctx, "slip_control", control)
        ctx.require("slips_through_a_regular_zombie", any(g for _, _, g in control), str(control))
        elite = pl.vec(pl.variant(ctx)["origin"])
        ctx.require("elite_pinned", abs(elite[0] - (lane[0] + SLIP_AHEAD)) <= 8, str(elite))
        blocked = kit.run_into(ctx, lane)
        closest = min(((x - elite[0]) ** 2 + (y - elite[1]) ** 2) ** 0.5 for x, y, _ in blocked)
        common.record(ctx, "slip_elite", {"samples": blocked, "elite": elite, "closest": round(closest)})
        ctx.capture("assassin_stopped_at_elite")
        ctx.require("reached_the_elite", closest <= 48, f"closest {closest:.0f}u: {blocked}")
        ctx.require("never_slips_through_the_elite", not any(g for _, _, g in blocked), str(blocked))

    with ctx.step("act_wunderwaffe_kills_it"):
        # Full health again, out in the open 160 units ahead; the regular targets out of the arc's reach.
        ctx.send("zombie_health 1")
        ctx.send("move_variant {} {} {} {} {} 180 hold".format(VOLATILE, *el.SHOT_TARGET, SOLO_ROUND_12_HEALTH))
        kit.hold_weapon(ctx, TESLA)
        pl.stand(ctx, FLOOR, el.SHOT_YAW)
        cursor = ctx.tail.cursor()
        death = None
        for pitch in (7, 4, 11):
            ctx.send(f"face {el.SHOT_YAW} {pitch}")
            ctx.refocus()
            with ctx.input.hold_button(1):
                time.sleep(0.3)
            death = ctx.tail.wait_until(lambda t: t.first_since(cursor, "BZ_EVENT", "VARIANT", event="death", id=VOLATILE),
                                        10.0, alive=ctx.session.alive)
            if death:
                break
        ctx.require("wunderwaffe_kill", bool(death), str(pl.variant(ctx)))
        reward = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="reward")
        common.record(ctx, "wunderwaffe", {"death": death.raw, "reward": reward.raw})
        ctx.require("wunderwaffe_player_kill_paid_200", death.fields.get("killer_kind") == "player" and
                    death.fields.get("points") == "200", death.raw)
        kit.hold_weapon(ctx, PISTOL)

    with ctx.step("act_next_round"):
        next_round(ctx, 13)

    with ctx.step("act_insta_kill_kills_it"):
        force_volatile(ctx)
        ctx.send("fill_powerup_cap 0")
        pl.grab_powerup(ctx, "insta_kill")
        ctx.send("fill_powerup_cap")
        ctx.send("move_variant {} {} {} {} {} 180 hold".format(VOLATILE, *el.SHOT_TARGET, SOLO_ROUND_12_HEALTH))
        ctx.require("full_health_before_the_shot", el.brute_health(ctx, VOLATILE) == SOLO_ROUND_12_HEALTH, str(pl.variant(ctx)))
        cursor = ctx.tail.cursor()
        el.shoot_brute(ctx, (7, 4, 11, 9, 2, 13), vid=VOLATILE, stop=lambda s: not volatile_alive(s))
        death = wait_death(ctx, cursor)
        common.record(ctx, "insta_kill", death.raw)
        ctx.require("insta_kill_player_kill_paid_200", death.fields.get("killer_kind") == "player" and
                    death.fields.get("points") == "200", death.raw)
        # Insta-Kill lasts 30 game seconds: let it run out before the Nuke.
        pl.wait_game_ms(ctx, 31000)

    with ctx.step("act_nuke_kill_pays_nothing_and_never_bursts"):
        force_volatile(ctx)
        ctx.send("move_variant {} {} {} {} 0 180 hold".format(VOLATILE, *el.SHOT_TARGET))
        score_before = int(ctx.probe("hud")["score"])
        cursor = ctx.tail.cursor()
        ctx.send("fill_powerup_cap 0")
        pl.grab_powerup(ctx, "nuke")
        death = wait_death(ctx, cursor, timeout_s=30.0)
        reward = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="reward")
        burst = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="burst")
        pl.wait_game_ms(ctx, 2000)
        bursts = [e.raw for e in pl.variant_events(ctx, cursor, "burst")]
        common.record(ctx, "nuke", {"death": death.raw, "reward": reward.raw, "bursts": bursts,
                                    "score": [score_before, int(ctx.probe("hud")["score"])]})
        ctx.require("nuke_kill_no_attacker", death.fields.get("killer_kind") == "none" and death.fields.get("points") == "0", death.raw)
        ctx.require("nuke_kill_no_drop", reward.fields.get("drop") == "none" and reward.fields.get("points") == "0", reward.raw)
        ctx.require("nuke_defuses", burst.fields.get("state") == "defused" and burst.fields.get("reason") == "no_attacker", burst.raw)
        # Round 13's own scheduled Volatile may be up too: the Nuke kills every one, and none bursts.
        ctx.require("no_burst", bursts and all("state=defused" in b and "reason=no_attacker" in b for b in bursts), str(bursts))
        pl.no_missing_assets(ctx)
