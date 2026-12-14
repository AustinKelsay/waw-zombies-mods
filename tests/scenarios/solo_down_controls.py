"""Solo down controls on Der Riese, driven by real zombie claws (MOD_MELEE).

(b) Quick Revive bought by real F + click grants one Solo charge. A lethal claw from a natural
    zombie is cancelled: no ``PLAYER_DOWNED``, no ``END_GAME``, the player stays up, and the
    charge drops to 0 without changing or duplicating HUD icons (#129).
(a) With the charge spent (Quick Revive still owned, nothing left to save the player) the next
    lethal claw counts a stock down (``player0downs`` = 1) and ends the game. ``PLAYER_DOWNED``
    and ``PERK_DOWN_RESET`` do NOT fire here, unlike #141's text: stock ``player_damage_override``
    sets ``self.intermission`` for the last standing player before ``PlayerLastStand``, whose
    ``player_laststand()`` then parks on ``level waittill("forever")`` (``_zombiemode.gsc``)
    ahead of ``notify("player_downed")``. The chain needs a second standing player.

Points (#385): Enhanced Mode zeroes the stock down penalty, so neither the save nor the final down
changes the score. Stock ``player_laststand()`` takes 5% (rounded up to 10) before it parks, so on
stock rules the game-over score would be lower. The agent's command loop ends with the game; its
``BZT|END_SCORE`` line reports the score at ``end_game``.

The agent's ``damage_from_zombie`` is deliberately not used: ``DoDamage`` is not a claw, so its
means of death is not ``MOD_MELEE``. Health 1 is arranged; the hit itself is the engine's.
The game ends, so this scenario always gets its own boot (``fresh_boot``).
"""

import time

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="solo_down_controls",
    title="Solo controls (real claws): Quick Revive save, then an unprotected lethal claw ends the game",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=360.0,
)

FUNDS = 20000
CLAW_GAME_MS = 120_000  # natural round 1 zombies must reach the courtyard
CLAW_WALL_S = 300.0  # hard limit even if the game clock stops
APPROACH_EVERY_S = 6.0


def claw_until(ctx, predicate, label: str):
    """Expose the player at 1 health to natural zombies until ``predicate()`` is truthy."""
    ctx.send("health 1")
    start_ms = int(ctx.send("invuln 0").ack.fields["t"])
    start = time.monotonic()
    next_approach = 0.0
    elapsed_ms = 0
    while time.monotonic() - start < CLAW_WALL_S:
        value = predicate()
        if value:
            return value
        if time.monotonic() >= next_approach:
            next_approach = time.monotonic() + APPROACH_EVERY_S
            # A software client can advance less than half a second per real
            # second. Sample the game clock only at the slow approach cadence.
            elapsed_ms = int(ctx.send("ping").ack.fields["t"]) - start_ms
            if elapsed_ms >= CLAW_GAME_MS:
                break
            # Step into reach of a zombie already on the courtyard floor; the claw stays its own.
            inside = [z for z in common.oracles.parse_ai(ctx.probe("ai")) if abs(z.z) <= 8 and abs(z.x) < 300 and abs(z.y) < 320]
            if inside:
                z = inside[0]
                dx = 40 if z.x < 0 else -40
                ctx.send(f"teleport {z.x + dx} {z.y} 1 {180 if dx > 0 else 0} 0")
        time.sleep(0.1)
    ctx.fail(f"{label}: no lethal claw after {elapsed_ms} game ms, {time.monotonic() - start:.1f}s wall time; "
             f"ai={ctx.probe('ai')} players={ctx.probe('players')}")


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS, freeze=False)

    with ctx.step("act_buy_quick_revive"):
        common.buy_from_station(ctx, "perks", "btn_perk_quick_revive", "quick_revive",
                                cost=common.QUICK_REVIVE_COST, score_before=FUNDS)
        perks = ctx.probe("perks")
        ctx.require("qr_owned", "quick_revive" in perks.get("t1", "").split(","), perks.get("t1", ""))
        ctx.require("qr_hasperk", "specialty_quickrevive" in perks.get("stock", "").split(","), perks.get("stock", ""))
        ctx.require("qr_one_solo_charge", perks.get("solo_charges") == "1", perks.get("solo_charges", ""))
        icons = common.icons(ctx)
        ctx.require("qr_t1_icon_present", any(i.key == "specialty_quickrevive" for i in icons),
                    f"icon_list={[(i.key, i.shader, i.x, i.y) for i in icons]}")
        icons_before = [(i.key, i.shader, i.x, i.y) for i in icons]
        score_before_save = int(ctx.probe("hud")["score"])
        ctx.require("qr_debited", score_before_save == FUNDS - common.QUICK_REVIVE_COST, str(score_before_save))
        common.stand_at(ctx, common.FACTORY_OPEN_FLOOR, 90)

    with ctx.step("b_qr_saves_lethal_claw"):
        cursor = ctx.tail.cursor()
        saved = claw_until(ctx, lambda: (lambda p: p if p.get("solo_charges") == "0" else None)(ctx.probe("perks")), "qr save")
        ctx.send("invuln 1")
        common.record(ctx, "perks_at_save", saved)
        time.sleep(1.5)
        ctx.tail.poll()
        bad = [e.raw for e in ctx.tail.events_since(cursor, "BZ_EVENT")
               if e.event_type in ("PLAYER_DOWNED", "PERK_DOWN_RESET", "END_GAME")]
        ctx.require("qr_save_no_down_or_end", not bad, "; ".join(bad))
        ctx.require("qr_save_no_stock_down_counted", not ctx.tail.dvar_history("player0downs", cursor), "player0downs changed")
        players = ctx.probe("players")
        ctx.require("qr_save_alive_not_downed", players.get("alive") == "1" and players.get("downed") == "0", str(players))
        ctx.require("qr_save_refilled_health", int(saved["health"]) > 1, f"health at save={saved['health']}")
        icons = common.icons(ctx)
        problems = common.oracles.icon_layout_problems(icons)
        ctx.require("qr_save_no_duplicate_icons", not problems, "; ".join(problems))
        ctx.require("qr_save_icons_unchanged", [(i.key, i.shader, i.x, i.y) for i in icons] == icons_before, str(icons_before))
        score_after_save = int(ctx.probe("hud")["score"])
        common.record(ctx, "score_through_save", {"before": score_before_save, "after": score_after_save})
        ctx.require("qr_save_keeps_points", score_after_save == score_before_save,
                    f"before={score_before_save} after={score_after_save}")
        ctx.capture("after_qr_save")
        time.sleep(2.0)  # let the post-revive invulnerability window lapse

    with ctx.step("a_unprotected_claw_downs_and_ends_game"):
        perks = ctx.probe("perks")
        ctx.require("unprotected", perks.get("solo_charges") == "0" and perks.get("apex") == "-", str(perks))
        score_before_down = int(ctx.probe("hud")["score"])
        cursor = ctx.tail.cursor()
        ended = claw_until(
            ctx, lambda: (ctx.tail.poll(), ctx.tail.first_since(cursor, "BZ_EVENT", "END_GAME"))[1], "unprotected down")
        time.sleep(1.0)
        ctx.tail.poll()
        ctx.capture("game_over")
        seen = [e for e in ctx.tail.events_since(cursor, "BZ_EVENT")
                if e.event_type in ("PLAYER_DOWNED", "PERK_DOWN_RESET", "END_GAME")]
        common.record(ctx, "down_chain", {"events": [e.raw for e in seen],
                                          "player0downs": ctx.tail.dvar_history("player0downs", cursor)})
        ctx.require("stock_down_counted", ctx.tail.dvar_history("player0downs", cursor)[-1:] == ["1"], "player0downs")
        ctx.require("last_player_death_goes_straight_to_end_game", [e.event_type for e in seen] == ["END_GAME"],
                    str([e.raw for e in seen]))
        ctx.require("end_game_map", ended.fields.get("map") == "nazi_zombie_factory", ended.raw)
        end_scores = [e for e in ctx.tail.events_since(cursor, "BZT") if e.event_type == "END_SCORE"]
        common.record(ctx, "score_through_down", {"before": score_before_down, "end": [e.raw for e in end_scores]})
        ctx.require("down_keeps_points",
                    [e.fields.get("score") for e in end_scores] == [str(score_before_down)],
                    f"before={score_before_down} end={[e.raw for e in end_scores]}")
