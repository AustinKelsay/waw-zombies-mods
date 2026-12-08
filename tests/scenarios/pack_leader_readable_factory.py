"""#269: the Pack Leader reads and pays, in a forced round-10 Hellhound Round on Der Riese (ADR-0013).

Arrange: as ``pack_leader_factory`` (invulnerable host, AI pinned, Hellhound Round 10 after round 1).
Act and assert, in one round:
  - it arrives with the stock Hellhound spawn lightning, the stock eye glow and fire trail on its tags
    (``event=fx;eye=1;trail=1;lightning=1``), and the ``PACK LEADER`` callout with a full health bar
    (``event=hud;state=show``; probe ``hud=1;bar_w=120``). Frames: the spawn spot, then it face-on with
    the HUD top right;
  - set to just over half health, the bar shows 60 of 120 (frame); a real body shot then shrinks it;
  - with the round's Power-up drop count at the stock cap and hounds still to come, a real shot kill
    clears the HUD (``event=hud;state=clear;reason=death``) and drops Bonus Points at its death spot
    (``event=reward;dropped=1;moved=0``, ``POWERUP_DROP;forced=1`` at the cap). Frame: the drop;
  - stepping into it pays the round-10 500 (``BZ_EVENT|POWERUP|id=bonus_points;amount=500``).
"""

import math
import time

import _common as common
import _pack_leader as pl

SCENARIO = pl.scenario(
    "pack_leader_readable_factory",
    "Pack Leader on Der Riese: stock hound eye glow, fire trail and spawn lightning, PACK LEADER callout "
    "and health bar that drops and clears, guaranteed Bonus Points past the Power-up cap (#269)",
    timeout_s=1200.0,
)

BAR_W = 120
ROUND_10_BONUS = 500  # 50 x 10, the 500 floor
TARGET = (pl.FLOOR[0] + pl.SHOT_RANGE, pl.FLOOR[1], pl.FLOOR[2])


def wait_probe(ctx, check, timeout_s: float = 30.0) -> dict[str, str]:
    state = pl.variant(ctx)
    deadline = time.monotonic() + timeout_s
    while not check(state) and time.monotonic() < deadline:
        time.sleep(0.5)
        state = pl.variant(ctx)
    return state


def face_spot(ctx, spot) -> None:
    """Turn the host on the open floor toward a world spot."""
    dx, dy, dz = spot[0] - pl.FLOOR[0], spot[1] - pl.FLOOR[1], spot[2] - (pl.FLOOR[2] + 60)
    yaw = round(math.degrees(math.atan2(dy, dx)))
    pitch = round(-math.degrees(math.atan2(dz, math.hypot(dx, dy))))
    ctx.send(f"face {yaw} {max(-30, min(30, pitch))}")


def run(ctx) -> None:
    with ctx.step("arrange"):
        since = pl.arrange_hellhound_round(ctx, 10)

    with ctx.step("act_clear_round_one"):
        pl.clear_round_one(ctx, 10, since)

    with ctx.step("assert_arrival"):
        spawn = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=45.0, event="spawn")
        full = int(spawn.fields["health"])
        spawn_origin = pl.vec(spawn.fields["origin"])
        # The lightning builds for 1.5 game seconds where it spawned: look there at once.
        face_spot(ctx, spawn_origin)
        ctx.refocus()
        ctx.capture("pack_leader_spawn_lightning")
        fx = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=15.0, event="fx")
        ctx.require("eye_glow", fx.fields.get("eye") == "1", fx.raw)
        ctx.require("fire_trail", fx.fields.get("trail") == "1", fx.raw)
        ctx.require("spawn_lightning", fx.fields.get("lightning") == "1", fx.raw)
        hud = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=15.0, event="hud")
        ctx.require("hud_shown", hud.fields.get("state") == "show" and hud.fields.get("y") == "132", hud.raw)
        state = pl.variant(ctx)
        ctx.require("probe_hud_full", state.get("hud") == "1" and state.get("bar_w") == str(BAR_W), str(state))
        common.record(ctx, "arrival", {"spawn": spawn.raw, "fx": fx.raw, "hud": hud.raw})

    with ctx.step("capture_fx_and_hud"):
        # Pinned face-on in front of the host (yaw 180 faces west, back at the host).
        ctx.send("freeze_ai 1")
        ctx.send("move_variant {} {} {} 0 180".format(*TARGET))
        pl.stand(ctx, pl.FLOOR, 0)
        ctx.send("face 0 4")
        pl.wait_game_ms(ctx, 1500)
        ctx.refocus()
        ctx.capture("pack_leader_fx_hud")
        ctx.capture_burst("pack_leader_fx_hud_burst", 3, 0.3)

    with ctx.step("act_damage_drops_the_bar"):
        # Just over half: 60 of 120, and any real hit of 2 or more takes it to 59.
        half = full // 2 + 1
        cursor = ctx.tail.cursor()
        ctx.send("move_variant {} {} {} {} 180".format(*TARGET, half))
        state = wait_probe(ctx, lambda s: s.get("bar_w") == "60")
        ctx.require("bar_at_half", state.get("bar_w") == "60", str(state))
        bars = [e for e in pl.variant_events(ctx, cursor, "bar")]
        ctx.require("bar_quarter_logged", any(e.fields.get("width") == "60" for e in bars), str([e.raw for e in bars]))
        ctx.refocus()
        ctx.capture("pack_leader_hud_half")
        after = pl.shoot_pack_leader(ctx, half)
        ctx.require("shot_landed", int(after.get("health", half)) < half, str(after))
        state = wait_probe(ctx, lambda s: s.get("bar_w", "60") not in ("60", "-1"))
        common.record(ctx, "bar", {"before_health": half, "after_health": after.get("health"), "bar_w": state.get("bar_w")})
        ctx.require("bar_drops_with_damage", 0 < int(state.get("bar_w", "-1")) < 60, str(state))
        ctx.capture("pack_leader_hud_damaged")

    with ctx.step("act_kill_past_the_cap"):
        state = pl.variant(ctx)
        ctx.require("hounds_still_to_come", int(state.get("zombie_total", "0")) > 1 or int(state.get("dogs", "0")) > 0, str(state))
        reply = ctx.send("fill_powerup_cap")
        common.record(ctx, "cap", reply.ack.fields)
        cursor = ctx.tail.cursor()
        score_before = int(ctx.probe("hud")["score"])
        pl.shoot_pack_leader(ctx, 1, health=1)
        death = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="death")
        ctx.require("not_the_last_enemy", death.fields.get("last") == "0", death.raw)
        reward = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="reward")
        ctx.require("bonus_points_dropped", reward.fields.get("dropped") == "1" and reward.fields.get("powerup") == "bonus_points", reward.raw)
        ctx.require("at_the_death_spot", reward.fields.get("moved") == "0" and reward.fields.get("origin") == death.fields.get("origin"), reward.raw)
        forced = ctx.wait_event("BZ_EVENT", "POWERUP_DROP", since=cursor, timeout_s=10.0, id="bonus_points")
        ctx.require("outside_the_cap", forced.fields.get("forced") == "1" and forced.fields.get("round_drops") == forced.fields.get("cap"), forced.raw)
        cleared = [e for e in pl.variant_events(ctx, cursor, "hud") if e.fields.get("state") == "clear"]
        ctx.require("hud_cleared_on_death", [e.fields.get("reason") for e in cleared] == ["death"], str([e.raw for e in cleared]))
        state = wait_probe(ctx, lambda s: "bonus_points" in s.get("drops", "").split(","))
        ctx.require("probe_hud_gone", state.get("hud") == "0" and state.get("bar_w") == "-1", str(state))
        ctx.require("drop_on_the_ground", "bonus_points" in state.get("drops", "").split(","), str(state))
        common.record(ctx, "kill", {"death": death.raw, "reward": reward.raw, "drop": forced.raw})
        # Let the corpse fall clear of the drop, then look down at it.
        pl.wait_game_ms(ctx, 3000)
        ctx.send("face 0 14")
        ctx.refocus()
        ctx.capture("pack_leader_bonus_points")

    with ctx.step("act_grab"):
        cursor = ctx.tail.cursor()
        pl.stand(ctx, pl.vec(death.fields["origin"]), 0)
        grab = ctx.wait_event("BZ_EVENT", "POWERUP", since=cursor, timeout_s=20.0, id="bonus_points")
        ctx.require("pays_round_10_amount", grab.fields.get("amount") == str(ROUND_10_BONUS), grab.raw)
        score_after = int(ctx.probe("hud")["score"])
        # 500 kill points (any multiplier) plus the flat 500.
        ctx.require("score_rose_by_kill_and_bonus", score_after - score_before >= 500 + ROUND_10_BONUS, f"{score_before} -> {score_after}")
        pl.no_missing_assets(ctx)
