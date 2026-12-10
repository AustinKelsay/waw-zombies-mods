"""Rounds 11, 12 and 18 of the Elite director on one map (#361; see ``_elite_director``).

Round 11 has no Elite. Round 12 plans one at mid-round and promotes it from the round's own zombies, with the
solo round-12 health, its spark pulse loaded on this map and its HUD line, never sprinting, on a run cycle the
map defines; its real knife kill pays the 200-point bounty (stock drops are held at the cap meanwhile, so its
drop logs ``drop=capped``). ``set_round 17`` then makes the next round 18, which
plans two, spread through the round, each with a line of its own.
"""

from __future__ import annotations

import _common as common
import _elite_director as ed
import _pack_leader as pl

SOLO_HEALTH = {12: 5052, 18: 8932}  # 4 x stock round health 1,263 / 2,233 (#106's table)


def run(ctx, floor: ed.Floor, *, gauntlet: bool) -> None:
    mode = "gauntlet" if gauntlet else "enhanced"
    boot = ctx.tail.map_cursor()
    with ctx.step("arrange"):
        if gauntlet:
            setup = ctx.wait_event("GAUNTLET_EVENT", "HIGH_ROUND_APPLIED", since=0, timeout_s=60)
            ctx.require("stage_starts_at_round_11", setup.fields.get("start_round") == "11", setup.raw)
            common.record(ctx, "high_round", setup.raw)
            since = ed.arrange(ctx, floor)
        else:
            # The round after round 1 is round 11.
            since = ed.arrange(ctx, floor, set_round=10)
            ed.clear_until(ctx, floor, since, 11)

    with ctx.step("round_11_has_no_elite"):
        ed.clear_until(ctx, floor, since, 12)
        ed.check_no_elite_round(ctx, boot, 11)
        r12 = ctx.tail.first_since(since, "BZ_EVENT", "ROUND_START", round="12")

    with ctx.step("round_12_one_elite"):
        # Stock drops held at the cap while the round is knifed: a Nuke grabbed beside the host would kill the
        # Elite with no attacker (#360). The Elite's own drop then logs drop=capped.
        ctx.send("fill_powerup_cap")
        plan = ed.wait_plan(ctx, r12.offset, 12)
        ed.check_plan(ctx, plan, count=1, mode=mode)
        promotes = ed.wait_promotions(ctx, floor, r12.offset, 12, 1)
        ed.check_promotions(ctx, promotes, health=SOLO_HEALTH[12], plan=plan)
        ed.check_readable(ctx, r12.offset, floor, 1, gauntlet=gauntlet)
        ed.let_in(ctx)
        ed.capture_elite(ctx, floor, "round_12_brute")

    with ctx.step("round_12_knife_kill_pays"):
        cursor = ctx.tail.cursor()
        ctx.send("set_round 17")
        rewards = ed.kill_elites(ctx, floor, cursor)
        ctx.require("one_reward", len(rewards) == 1, str([e.raw for e in rewards]))
        f = rewards[0].fields
        ctx.require("player_kill_pays_200", f.get("points") == "200" and f.get("killer_kind") == "player", rewards[0].raw)
        ctx.require("drop_planned", f.get("drop") not in ("", "none"), rewards[0].raw)
        clear = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="hud", state="clear")
        ctx.require("hud_line_cleared", clear.fields.get("reason") == "death", clear.raw)
        ed.clear_until(ctx, floor, cursor, 18)
        promotes_12 = ed.elite_events(ctx, since, "promote", 12)
        ctx.require("one_elite_in_round_12", len(promotes_12) == 1, str([e.raw for e in promotes_12]))
        r18 = ctx.tail.first_since(cursor, "BZ_EVENT", "ROUND_START", round="18")

    with ctx.step("round_18_two_elites"):
        ctx.send("fill_powerup_cap")
        plan = ed.wait_plan(ctx, r18.offset, 18)
        ed.check_plan(ctx, plan, count=2, mode=mode)
        promotes = ed.wait_promotions(ctx, floor, r18.offset, 18, 2)
        ed.check_promotions(ctx, promotes, health=SOLO_HEALTH[18], plan=plan)
        ed.check_readable(ctx, r18.offset, floor, 2, gauntlet=gauntlet)
        ctx.capture("round_18_two_lines")  # the two HUD lines (the Elites stay where they were promoted)
        pl.no_missing_assets(ctx)
        errors = ctx.tail.fatal_errors(since)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
