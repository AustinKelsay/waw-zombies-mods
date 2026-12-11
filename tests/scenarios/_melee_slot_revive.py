"""#386: the Melee Slot weapon survives the Solo self-revive (Quick Revive's Solo save). RUN ON THE RIG.

``melee_slot_solo_save_<item>`` (Enhanced, Der Riese), one per Melee Slot weapon: the War Club and the
Blade Boomerang from their wall buys, the Bowie from Der Riese's stock wall. Quick Revive is bought at
the Perk Station; a real lethal claw from a natural zombie is then cancelled by its Solo charge (WaW 1.7
Solo has no Last Stand: ``solo_down_controls``). For the Boomerang the player keeps throwing it during
the claw window, so the save usually lands with the blade out; whether it did is recorded as evidence.

After the save the slot must hold the weapon, ``probe melee_slot`` must show the HUD lane text and the
melee-input lock (the Bowie: ``specialty_altmelee``), and the real melee key must swing it
(``SPECIAL_WAR_CLUB_SMASH``), throw it (``SPECIAL_BOOMERANG_THROW`` and a catch) or, for the Bowie,
hit a 10,000-health target for the Bowie's damage, not the knife's.

The teammate revive and the bleed-out and round-end respawn need a second player: ``coop_melee_slot_revive``
(BLOCKED without a LAN peer), and offline ``tests/test_bz_melee_slot_lifecycle.py``.
"""

from __future__ import annotations

import time

import _common as common
from _assassin_melee import buy_stock_bowie
from waw_harness.scenarios import Scenario, ScenarioFailure

FACTORY = "nazi_zombie_factory"
FUNDS = 30000
CLAW_TIMEOUT_S = 150.0
APPROACH_EVERY_S = 6.0
STAND = (-40, -200, 1)  # Der Riese courtyard, clear 64u ahead (class_persistence, assassin_backstab)
FACE_YAW = 90
REACH = 48
TARGET_HP = 10000
BOWIE_MIN_HIT = 900  # the Bowie hits for 1,000; the knife it replaces for 150 (ADR-0011 balance table)
# item -> (probe slot, HUD lane text as probed, melee locked)
ITEMS = {
    "war_club": ("war_club", "MELEE:_WAR_CLUB", "1"),
    "blade_boomerang": ("boomerang", "MELEE:_BOOMERANG", "1"),
    "bowie": ("bowie", "-", "0"),
}


def scenario(item: str) -> Scenario:
    return Scenario(
        id=f"melee_slot_solo_save_{item}",
        title=f"#386: the {item} stays in the Melee Slot through a Solo Quick Revive save from a real claw",
        map_name=FACTORY,
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        render_timeout_s=0.0,
        timeout_s=600.0,
    )


def melee_state(ctx, item: str, label: str) -> dict[str, str]:
    """``probe melee_slot`` shows the weapon, its HUD text and its melee lock, the player up."""
    slot, hud, locked = ITEMS[item]
    state = ctx.probe("melee_slot")
    # The flight (or the 2.5 s failsafe) hands a Boomerang back; the stock Bowie's flourish ends and the
    # next Station UI sync records the Bowie in the slot.
    deadline = time.monotonic() + 8.0
    while (state.get("out") == "1" or state.get("slot") != slot) and time.monotonic() < deadline:
        time.sleep(0.25)
        state = ctx.probe("melee_slot")
    common.record(ctx, f"melee_{label}", state)
    ctx.require(f"{label}_slot", state.get("slot") == slot, str(state))
    ctx.require(f"{label}_hud", state.get("hud") == hud, str(state))
    ctx.require(f"{label}_melee_lock", state.get("locked") == locked, str(state))
    ctx.require(f"{label}_up", state.get("alive") == "1" and state.get("downed") == "0", str(state))
    if item == "bowie":
        ctx.require(f"{label}_bowie_alt_melee", state.get("altmelee") == "1", str(state))
    else:
        ctx.require(f"{label}_no_alt_melee", state.get("altmelee") == "0", str(state))
    return state


def buy_item(ctx, item: str) -> None:
    if item == "bowie":
        buy_stock_bowie(ctx)
    else:
        common.buy_from_wall(ctx, item)


def claw_save(ctx, item: str) -> dict[str, str]:
    """Expose the player at 1 health to natural zombies until Quick Revive's Solo charge is spent."""
    throwing = item == "blade_boomerang"
    ctx.send("freeze_ai 0")
    ctx.send("health 1")
    ctx.send("invuln 0")
    deadline = time.monotonic() + CLAW_TIMEOUT_S
    next_approach = 0.0
    while time.monotonic() < deadline:
        perks = ctx.probe("perks")
        if perks.get("solo_charges") == "0":
            ctx.send("invuln 1")
            ctx.send("freeze_ai 1")
            return perks
        if time.monotonic() >= next_approach:
            next_approach = time.monotonic() + APPROACH_EVERY_S
            # Step into reach of a zombie already on the courtyard floor; the claw stays its own. Face
            # away from it, so a Boomerang throw never kills the zombie that has to claw.
            inside = [z for z in common.oracles.parse_ai(ctx.probe("ai"))
                      if abs(z.z) <= 8 and abs(z.x) < 300 and abs(z.y) < 320]
            if inside:
                z = inside[0]
                dx = 40 if z.x < 0 else -40
                ctx.send(f"teleport {z.x + dx} {z.y} 1 {0 if dx > 0 else 180} 0")
        if throwing and ctx.probe("melee_slot").get("out") == "0":
            ctx.refocus()
            ctx.input.press("v", 0.1)
        time.sleep(0.1)
    ctx.send("invuln 1")
    ctx.fail(f"no lethal claw within {CLAW_TIMEOUT_S}s; ai={ctx.probe('ai')} players={ctx.probe('players')}")


def place_target(ctx) -> None:
    x, y, z = STAND
    # A courtyard zombie can push the player 1-3u before the probe (v0.13.1 gate, War Club case).
    common.stand_at(ctx, STAND, FACE_YAW, tolerance=8)
    for attempt in range(4):
        try:
            ctx.send(f"spawn_zombie_at {x} {y + REACH} {z} target0 {TARGET_HP}")
            return
        except ScenarioFailure as exc:
            if attempt == 3 or "err=no_zombie" not in str(exc):
                raise


def target_health(ctx) -> int:
    raw = ctx.probe("ai").get("target0", "-")
    return 0 if raw == "-" else int(raw.split("/")[1])


def melee_works(ctx, item: str, label: str) -> None:
    """The real melee key swings the War Club, throws the Boomerang, or lands the Bowie's hit."""
    place_target(ctx)
    ctx.send("freeze_ai 1")
    common.settle(ctx)
    time.sleep(1.5)  # beyond every melee cooldown
    before = target_health(ctx)
    ctx.require(f"{label}_target_full", before == TARGET_HP, str(before))
    cursor = ctx.tail.cursor()
    ctx.refocus()
    ctx.input.press("v", 0.1)
    if item == "war_club":
        smash = ctx.wait_event("BZ_EVENT", "SPECIAL_WAR_CLUB_SMASH", since=cursor, timeout_s=4.0)
        common.record(ctx, f"{label}_smash", smash.fields)
    elif item == "blade_boomerang":
        thrown = ctx.wait_event("BZ_EVENT", "SPECIAL_BOOMERANG_THROW", since=cursor, timeout_s=4.0)
        back = ctx.wait_event("BZ_EVENT", "SPECIAL_BOOMERANG_RETURN", since=cursor, timeout_s=6.0)
        common.record(ctx, f"{label}_throw", {"throw": thrown.fields, "return": back.fields})
        ctx.require(f"{label}_boomerang_caught", back.fields.get("caught") == "1", back.raw)
    time.sleep(1.2)
    damage = before - target_health(ctx)
    common.record(ctx, f"{label}_target_damage", damage)
    if item == "bowie":
        ctx.require(f"{label}_bowie_hit", damage >= BOWIE_MIN_HIT, f"damage={damage}")
    else:
        ctx.require(f"{label}_hit_lands", damage > 0, f"damage={damage}")
    ctx.capture(f"{label}_after_melee")


def run_case(ctx, item: str) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        common.buy_from_station(ctx, "perks", "btn_perk_quick_revive", "quick_revive",
                                cost=common.QUICK_REVIVE_COST, score_before=FUNDS)
        ctx.require("qr_one_solo_charge", ctx.probe("perks").get("solo_charges") == "1")
        buy_item(ctx, item)
        time.sleep(0.5)
        melee_state(ctx, item, "bought")
        ctx.capture("bought")

    with ctx.step("qr_saves_a_real_claw"):
        common.stand_at(ctx, common.FACTORY_OPEN_FLOOR, 90)
        cursor = ctx.tail.cursor()
        claw_save(ctx, item)
        time.sleep(1.5)
        ctx.tail.poll()
        events = [e for e in ctx.tail.events_since(cursor, "BZ_EVENT")
                  if e.event_type in ("PLAYER_DOWNED", "END_GAME", "SPECIAL_BOOMERANG_THROW",
                                      "SPECIAL_BOOMERANG_RETURN", "SPECIAL_BORROWED_HANDOFF")]
        common.record(ctx, "save_events", [e.raw for e in events])
        ctx.require("saved_not_ended", not [e for e in events if e.event_type in ("PLAYER_DOWNED", "END_GAME")],
                    str([e.raw for e in events]))
        if item == "blade_boomerang":
            throws = [e for e in events if e.event_type == "SPECIAL_BOOMERANG_THROW"]
            ctx.require("thrown_during_claw_window", bool(throws), str([e.raw for e in events]))

    with ctx.step("after_save"):
        melee_state(ctx, item, "saved")
        ctx.capture("after_save")

    with ctx.step("melee_input_after_save"):
        melee_works(ctx, item, "saved")
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
