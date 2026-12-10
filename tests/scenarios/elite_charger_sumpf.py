"""#362: the Charger, live on Shi No Numa in Enhanced Mode (Base Zombies ADR-0015, #106).

Arrange: invulnerable host in the starting hut's hound lane (``_pack_leader.SHI_NO_NUMA``), AI pinned,
``set_round 11`` in round 1 and ``pin_elite charger`` (a scheduled Elite, once #361 opens Shi No Numa, is a Charger
too). Round 1's own zombies are knifed until round 12 starts. The tracer's director stays on Der Riese, so
``force_elite charger`` promotes one of round 12's own fresh zombies through the production promote path.
Act and assert:
  - it is promoted with the solo round-12 health 2,526 (2x stock 1,263), keeping the stock "zombie" animname, on
    the stock sprint cycle, with ``rate=1.25`` in its promote event, its blood-mist pulse loaded at J_Head every
    1.0 s and a CHARGER HUD line at lane y 132;
  - free, it moves at moveplaybackrate 1.25 (its bz_base_moveplaybackrate) and stays on a sprint;
  - one real Cryo Cannon shot slows it to half its base, about 0.625, without freezing it; once the Cryo state
    ends it is back at 1.25, not stock 1.0;
  - a real knife kill pays the 200 bounty and drops one Power-up inside the stock cap.
"""

from __future__ import annotations

import time

import _common as common
import _pack_leader as pl
from waw_harness import oracles

LAYOUT = pl.SHI_NO_NUMA
CHARGER = "elite_charger"
CRYO = "bz_cryo_cannon"
PISTOL = "zombie_colt"
FUNDS = 20000
ROUND_ONE_TIMEOUT_S = 240.0
SOLO_ROUND_12_HEALTH = "2526"
RATE = 1.25
CRYO_RATE = RATE * 0.5

SCENARIO = pl.scenario(
    "elite_charger_sumpf",
    "Charger Elite on Shi No Numa: promoted at round 12 with 2,526 health, sprinting at playback rate 1.25 with "
    "its blood-mist pulse and CHARGER line; Cryo slows it to 0.625; a knife kill pays 200 and an in-cap drop (#362)",
    timeout_s=2400.0,
    map_name=LAYOUT.map_name,
)


def knife_one(ctx) -> None:
    ctx.send("zombie_health 1")
    ctx.send("spawn_zombie_at {} {} {} firing_target".format(*LAYOUT.knife_target))
    ctx.send("freeze_ai 1")
    pl.stand(ctx, LAYOUT.floor, LAYOUT.yaw)
    ctx.refocus()
    ctx.input.press("v", 0.15)


def clear_round_one(ctx, since: int) -> None:
    """Knife round 1's own zombies until round 12 starts."""
    started = None
    deadline = time.monotonic() + ROUND_ONE_TIMEOUT_S
    while started is None and time.monotonic() < deadline:
        if oracles.parse_ai(ctx.probe("ai")):
            knife_one(ctx)
        time.sleep(0.8)
        ctx.tail.poll()
        started = ctx.tail.first_since(since, "BZ_EVENT", "ROUND_START", round="12")
    ctx.require("round_12_started", started is not None, "round 1 did not end in time")


def charger_events(ctx, since: int, event: str) -> list:
    return [e for e in pl.variant_events(ctx, since, event) if e.fields.get("id") == CHARGER]


def charger_state(ctx) -> dict[str, str]:
    """The probe's detail fields describe the first live variant: the Charger is the only one here."""
    state = pl.variant(ctx)
    ctx.require("charger_alive", CHARGER in state.get("variants", ""), str(state))
    return state


def rate_of(state: dict[str, str]) -> float:
    try:
        return float(state.get("rate", "nan"))
    except ValueError:
        return float("nan")


def hold_weapon(ctx, weapon: str) -> None:
    ctx.send(f"give_weapon {weapon}")
    deadline = time.monotonic() + 20.0
    while ctx.probe("weapons").get("current") != weapon and time.monotonic() < deadline:
        time.sleep(0.5)
    ctx.require(f"holding_{weapon}", ctx.probe("weapons").get("current") == weapon, str(ctx.probe("weapons")))
    pl.wait_game_ms(ctx, 1200)  # raise time


def fire_until(ctx, event: str, cursor: int, face: str, tries: int = 3):
    """A real held trigger until the weapon's own BZ_EVENT shows (a short tap can be lost on the slow clock)."""
    for _ in range(tries):
        ctx.send(face)
        ctx.refocus()
        with ctx.input.hold_button(1):
            time.sleep(0.3)
        found = ctx.tail.wait_until(lambda t: t.first_since(cursor, "BZ_EVENT", event), 6.0, alive=ctx.session.alive)
        if found:
            return found
    return ctx.wait_event("BZ_EVENT", event, since=cursor, timeout_s=3.0)


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        since = ctx.tail.map_cursor()
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=since, timeout_s=60.0)
        ctx.send("set_round 11")
        ctx.send("pin_elite charger")
        pl.stand(ctx, LAYOUT.floor, LAYOUT.yaw)
        since = ctx.tail.cursor()

    with ctx.step("act_clear_round_one"):
        clear_round_one(ctx, since)

    with ctx.step("act_force_charger"):
        cursor = ctx.tail.cursor()
        forced = None
        deadline = time.monotonic() + 240
        while forced is None and time.monotonic() < deadline:
            # ok=0 (no_fresh_zombie) until a fresh round-12 zombie has finished stock zombie_spawn_init().
            reply = ctx.bridge.send("force_elite charger")
            if reply.ok:
                forced = reply.ack.raw
            else:
                time.sleep(2.0)
        common.record(ctx, "force_elite", str(forced))
        ctx.require("force_elite_promoted", forced is not None, str(pl.variant(ctx)))

    with ctx.step("assert_promoted"):
        promote = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="promote", id=CHARGER)
        common.record(ctx, "promote", promote.raw)
        ctx.require("promote_round_12", promote.fields.get("round") == "12", promote.raw)
        ctx.require("promote_health", promote.fields.get("health") == SOLO_ROUND_12_HEALTH, promote.raw)
        ctx.require("promote_sprints", promote.fields.get("move") == "sprint", promote.raw)
        ctx.require("promote_rate", abs(float(promote.fields.get("rate", "0")) - RATE) < 0.001, promote.raw)
        ctx.require("promote_kind", promote.fields.get("kind") == "charger", promote.raw)
        ctx.require("no_spawn", pl.variant_events(ctx, since, "spawn") == [], "")
        state = charger_state(ctx)
        common.record(ctx, "promoted_state", state)
        ctx.require("stock_animname", state.get("animname") == "zombie", str(state))
        ctx.require("full_health", state.get("health") == SOLO_ROUND_12_HEALTH, str(state))
        ctx.require("base_rate", abs(float(state.get("base_rate", "0")) - RATE) < 0.001, str(state))
        ctx.require("on_a_sprint", state.get("move") == "sprint" and state.get("sprint_anim") == "1", str(state))
        ctx.require("charger_hud_line", "CHARGER" in state.get("elite_hud", ""), str(state))
        fx = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="fx", id=CHARGER)
        common.record(ctx, "fx", fx.raw)
        ctx.require("blood_mist_loaded", fx.fields.get("loaded") == "1" and fx.fields.get("tag") == "J_Head" and
                    fx.fields.get("fx") == "misc/fx_zombie_bloodsplat" and fx.fields.get("period_ms") == "1000", fx.raw)
        hud = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="hud", state="show", id=CHARGER)
        ctx.require("hud_lane_y_132", hud.fields.get("y") == "132" and hud.fields.get("text") == "CHARGER", hud.raw)

    with ctx.step("act_free_rate"):
        # Free, it comes through its window and hunts the (invulnerable) host at its own 1.25.
        ctx.send("freeze_ai 0")
        start = pl.vec(charger_state(ctx)["origin"])
        moved, samples, rates, state = 0.0, 0, [], {}
        try:
            deadline = time.monotonic() + 150
            while time.monotonic() < deadline:
                time.sleep(1.0)
                state = charger_state(ctx)
                rates.append(state.get("rate"))
                moved = max(moved, sum((a - b) ** 2 for a, b in zip(pl.vec(state["origin"]), start)) ** 0.5)
                ctx.require("keeps_its_sprint", state.get("move") == "sprint" and state.get("sprint_anim") == "1", str(state))
                samples += 1
                if moved >= 100 and state.get("hunting") == "1" and samples >= 5:
                    break
            ctx.capture("charger_running")
        finally:
            ctx.send("freeze_ai 1")
        common.record(ctx, "free_rates", rates)
        common.record(ctx, "run_units", round(moved))
        ctx.require("moves", moved >= 100, f"moved {moved:.0f}u: {state}")
        ctx.require("past_the_window", state.get("hunting") == "1", str(state))
        off = [r for r in rates if abs(float(r) - RATE) > 0.001]
        ctx.require("free_rate_1_25", rates and not off, f"rates {rates}")

    with ctx.step("capture_readable"):
        ctx.send("move_variant {} {} {} {} 0 {} hold".format(CHARGER, *LAYOUT.shot_target, (LAYOUT.shot_yaw + 180) % 360))
        pl.stand(ctx, LAYOUT.shot_stand, LAYOUT.shot_yaw)
        ctx.send(f"face {LAYOUT.shot_yaw} 5")
        time.sleep(1.0)
        ctx.capture_burst("charger_blood_mist", 10, 0.15)

    with ctx.step("act_cryo_slows_to_0_625"):
        hold_weapon(ctx, CRYO)
        face = f"face {LAYOUT.shot_yaw} 9"
        ctx.send("move_variant {} {} {} {} 0 {}".format(CHARGER, *LAYOUT.shot_target, (LAYOUT.shot_yaw + 180) % 360))
        pl.stand(ctx, LAYOUT.shot_stand, LAYOUT.shot_yaw)
        ctx.send(face)
        before = charger_state(ctx)
        cursor = ctx.tail.cursor()
        ctx.send("freeze_ai 0")  # the agent's pin sets moveplaybackrate itself: let the Cryo state alone set it
        try:
            free = charger_state(ctx)
            shot = fire_until(ctx, "ELEM_CRYO_FREEZE", cursor, face)
            slowed = charger_state(ctx)
            ctx.capture("charger_cryo_slowed")
            later = pl.wait_game_ms(ctx, 1500)
        finally:
            ctx.send("freeze_ai 1")
        common.record(ctx, "cryo", {"shot": shot.raw, "free": free, "slowed": slowed, "later": later})
        ctx.require("free_at_1_25", abs(rate_of(free) - RATE) < 0.001, str(free))
        ctx.require("cryo_hit_it", int(slowed.get("health", "0")) < int(before["health"]), f"{before} -> {slowed}")
        ctx.require("cryo_state_on", slowed.get("cryo") == "1" and later.get("cryo") == "1", f"{slowed} / {later}")
        ctx.require("cryo_rate_0_625", abs(rate_of(slowed) - CRYO_RATE) < 0.01 and abs(rate_of(later) - CRYO_RATE) < 0.01,
                    f"{slowed} / {later}")
        ctx.require("base_kept", abs(float(slowed.get("base_rate", "0")) - RATE) < 0.001, str(slowed))

    with ctx.step("assert_thaws_back_to_1_25"):
        ctx.send("freeze_ai 0")
        try:
            thawed = ctx.tail.wait_until(lambda t: pl.variant(ctx).get("cryo") == "0", 90, alive=ctx.session.alive)
            pl.wait_game_ms(ctx, 600)  # the composer's next pass after the Cryo state ends
            after = charger_state(ctx)
        finally:
            ctx.send("freeze_ai 1")
        common.record(ctx, "thawed", after)
        ctx.require("thaws", bool(thawed), str(after))
        ctx.require("back_to_1_25", abs(rate_of(after) - RATE) < 0.001, str(after))

    with ctx.step("act_knife_kill"):
        ctx.send("fill_powerup_cap 0")  # inside the stock cap, whatever the round dropped so far
        cursor = ctx.tail.cursor()
        score_before = int(ctx.probe("hud")["score"])
        hold_weapon(ctx, PISTOL)  # a plain knife (V) with the starting pistol up
        death = None
        for attempt in range(6):
            ctx.send("move_variant {} {} {} {} 1 {} hold".format(CHARGER, *LAYOUT.knife_target, (LAYOUT.yaw + 180) % 360))
            ctx.send("freeze_ai 1")
            pl.stand(ctx, LAYOUT.floor, LAYOUT.yaw)
            ctx.refocus()
            ctx.input.press("v", 0.15)
            found = ctx.tail.wait_until(lambda t: charger_events(ctx, cursor, "death"), 8.0, alive=ctx.session.alive)
            if found:
                death = charger_events(ctx, cursor, "death")[0]
                break
        ctx.require("charger_died", death is not None, str(pl.variant(ctx)))
        common.record(ctx, "death", death.raw)
        ctx.require("player_kill", death.fields.get("killer_kind") == "player", death.raw)
        ctx.require("kill_paid_200", death.fields.get("points") == "200", death.raw)
        score_after = int(ctx.probe("hud")["score"])
        ctx.require("score_rose_by_at_least_200", score_after - score_before >= 200, f"{score_before} -> {score_after}")
        reward = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="reward", id=CHARGER)
        common.record(ctx, "reward", reward.raw)
        ctx.require("one_powerup_dropped", reward.fields.get("drop", "") not in ("", "none", "capped"), reward.raw)
        ctx.require("inside_the_cap", int(reward.fields["drops"]) < int(reward.fields["cap"]), reward.raw)
        hud_clear = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="hud", state="clear",
                                   id=CHARGER)
        ctx.require("hud_line_cleared", hud_clear.fields.get("reason") == "death", hud_clear.raw)
        ctx.capture("charger_reward")
        ctx.send("pin_elite any")
        pl.no_missing_assets(ctx)
