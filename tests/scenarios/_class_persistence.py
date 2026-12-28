"""Class abilities survive death-like events (ADR-0010). RUN ON THE RIG.

Two scenario families, one per Class each:

- ``class_persistence_solo_<class>`` (Enhanced, Der Riese): the Solo death-like event. Quick Revive's
  Solo charge cancels a real lethal zombie claw (WaW 1.7 Solo has no Last Stand: an unprotected down
  ends the game, see ``solo_down_controls``).
- ``class_persistence_gauntlet_<class>`` (Zombie Gauntlet, Der Riese -> Der Riese): one Stage
  Transition. Cycle 1 Stage 4 on Der Riese hands over to Cycle 2 Stage 5 on Der Riese again
  (``_world_state.revisit_dvars``), so every measurement uses the same known floor.

Each Class is measured before and after the event, on top of the ``probe class`` state:

- a no-Class control first: one real knife swing at a 10,000-health target 48u ahead (damage and the
  damage points it pays);
- Titan: 2x max health, threat bias 500, then crouching lights 2x damage and the same
  knife swing deals twice the control;
- Assassin: a target 48u behind takes the Backstab, the same damage as the forward hit;
- Field Medic: revive time is half of stock (Quick Revive owned: instant), and the ammo regen fires;
- Broker: the knife swing pays 1.5x the control's damage points.

Co-op only events (teammate revive, bleed-out and respawn, rejoin) need a LAN peer; they are covered
offline by ``tests/test_bz_class_persistence.py``.
"""

from __future__ import annotations

import time

import _common as common
import _world_state as ws
from waw_harness import oracles
from waw_harness.scenarios import Scenario, ScenarioFailure

CLASSES = ("medic", "titan", "assassin", "broker")
FACTORY = "nazi_zombie_factory"
FUNDS = 40000
STAND = (-40, -200, 1)  # Der Riese courtyard, clear for 64u in front and behind (assassin_backstab)
FACE_YAW = 90
REACH = 48
TARGET_HP = 10000
KNIFE = 150  # worked example: the stock knife hit (assassin_backstab expected_direct)
HIT_SPREAD = 15
BEAT_FRESH_MS = 1000  # every Class loop beats at least every 0.5 s
LOOPS = {
    "medic": ("medic_regen", "medic_revive"),
    "titan": ("titan_stance", "titan_aggro"),
    "assassin": ("assassin_ghost", "assassin_backstab"),
    "broker": (),
}
CLAW_TIMEOUT_S = 150.0
APPROACH_EVERY_S = 6.0
REGEN_WAIT_S = 50.0  # one Field Medic regen tick every 23 s; the first may land before the reload
ATTACK_KEY = "j"  # the rig profile binds it to +attack (_equipment.ATTACK_KEY)
# The test acts inside each Prep Phase; the round (and autoclear, which kills every zombie,
# targets included) only starts after it.
GAUNTLET_PREP_S = 200


def solo_scenario(cls: str) -> Scenario:
    return Scenario(
        id=f"class_persistence_solo_{cls}",
        title=f"{cls}: every Class ability survives a Solo Quick Revive save from a real lethal claw",
        map_name=FACTORY,
        tiers=("pr", "nightly") if cls == "titan" else ("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        render_timeout_s=0.0,
        timeout_s=600.0,
    )


def gauntlet_dvars(prep_s: int = GAUNTLET_PREP_S) -> tuple[tuple[str, str], ...]:
    """``_world_state.revisit_dvars("factory")`` with a Prep Phase long enough for every measurement."""
    rest = ws.other_maps("factory")
    return ws.run_dvars(
        1, 4, [*rest, "factory"],
        ("gauntlet_test_next_cycle_order", ws.names(["factory", *rest])),
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_test_prep_duration", str(prep_s)),
        ("gauntlet_test_autoclear", "1"),
    )


def gauntlet_scenario(cls: str) -> Scenario:
    return Scenario(
        id=f"class_persistence_gauntlet_{cls}",
        title=f"{cls}: the Class and every ability come through a Stage Transition",
        map_name=FACTORY,
        tiers=("nightly",),
        # Titan measures health and one hit. Only longer checks like Medic
        # need the full wait for timed abilities before the map reload.
        dvars=gauntlet_dvars(60 if cls == "titan" else GAUNTLET_PREP_S),
        launch_cmd="+map",
        fresh_boot=True,
        render_timeout_s=0.0,
        timeout_s=1100.0,
    )


# --------------------------------------------------------------------------------------
# Measurements
# --------------------------------------------------------------------------------------


def class_state(ctx, cls: str, label: str, *, qr: bool = False) -> dict[str, str]:
    """``probe class``: the Class is owned and applied, nothing is flagged downed, every loop beats."""
    state = ctx.probe("class")
    common.record(ctx, f"class_{label}", state)
    ctx.require(f"{label}_class_owned", state.get("class") == cls, str(state))
    ctx.require(f"{label}_class_applied", state.get("applied") == cls, str(state))
    ctx.require(f"{label}_not_flagged_downed", state.get("downed_flag") == "0", str(state))
    beats = dict(item.split(":") for item in state.get("beats", "-").split(",") if ":" in item)
    for loop in LOOPS[cls]:
        ctx.require(f"{label}_{loop}_loop_alive", loop in beats and int(beats[loop]) < BEAT_FRESH_MS, str(beats))
    if cls == "titan":
        ctx.require(f"{label}_titan_2x_multiplier", state.get("titan_mult_pct") == "200", str(state))
        # Stock _gameskill rewrites threat bias every 5 s; the watchdog pins it back within 0.5 s.
        bias = [state.get("threatbias")]
        for _ in range(3):
            if bias[-1] == "500":
                break
            time.sleep(0.4)
            bias.append(ctx.probe("class").get("threatbias"))
        ctx.require(f"{label}_titan_threat_bias", bias[-1] == "500", str(bias))
        ctx.require(f"{label}_titan_aggro_weight", state.get("aggro_pct") == "200", str(state))
        ctx.require(f"{label}_titan_max_health", state.get("maxhealth") == "200", str(state))
    if cls == "medic":
        want = "50" if qr else "1500"  # Quick Revive + Field Medic: instant (the 0.05 s floor)
        ctx.require(f"{label}_medic_revive_time", state.get("revive_time_ms") == want, str(state))
    return state


def place_targets(ctx, behind: bool) -> None:
    x, y, z = STAND
    spots = [(x, y + REACH, z)]
    if behind:
        spots.append((x, y - REACH, z))
    common.stand_at(ctx, STAND, FACE_YAW)
    for slot, (tx, ty, tz) in enumerate(spots):
        for attempt in range(4):
            try:
                ctx.send(f"spawn_zombie_at {tx} {ty} {tz} target{slot} {TARGET_HP}")
                break
            except ScenarioFailure as exc:
                if attempt == 3 or "err=no_zombie" not in str(exc):
                    raise


def target_health(ctx, slot: int) -> int:
    raw = ctx.probe("ai").get(f"target{slot}", "-")
    return 0 if raw == "-" else int(raw.split("/")[1])


def knife(ctx, label: str, *, behind: bool = False, crouch: bool = False) -> dict[str, int]:
    """One real knife swing (V) at fresh full-health targets; damage per target and points paid."""
    place_targets(ctx, behind)
    ctx.send("freeze_ai 1")
    common.settle(ctx)
    time.sleep(1.5)  # beyond every melee cooldown
    if crouch:
        ctx.refocus()
        ctx.input.press("c", 0.15)
        time.sleep(0.5)
        state = ctx.probe("class")
        common.record(ctx, f"{label}_before_swing", state)
        ctx.require(f"{label}_stance_lit", state.get("titan_dmg_pct") == "200" and state.get("titan_hud") == "1", str(state))
    slots = (0, 1) if behind else (0,)
    before = {slot: target_health(ctx, slot) for slot in slots}
    for slot in slots:
        ctx.require(f"{label}_target{slot}_full", before[slot] == TARGET_HP, str(before))
    score = int(ctx.probe("hud")["score"])
    ctx.refocus()
    ctx.input.press("v", 0.1)
    time.sleep(1.2)
    if crouch:
        ctx.input.press("space", 0.1)
        time.sleep(0.6)
    result = {f"damage{slot}": before[slot] - target_health(ctx, slot) for slot in slots}
    result["points"] = int(ctx.probe("hud")["score"]) - score
    common.record(ctx, f"knife_{label}", result)
    return result


def control(ctx) -> dict[str, int]:
    swing = knife(ctx, "control")
    ctx.require("control_knife_damage", abs(swing["damage0"] - KNIFE) <= HIT_SPREAD, str(swing))
    ctx.require("control_pays_points", swing["points"] > 0, str(swing))
    return swing


def held_clip(ctx) -> tuple[str, int]:
    weapons = ctx.probe("weapons")
    clips = dict(item.rsplit(":", 1) for item in weapons.get("clips", "-").split(",") if ":" in item)
    current = weapons.get("current", "")
    return current, int(clips.get(current, "0"))


def medic_regen_fires(ctx, label: str) -> None:
    """Fire four rounds of the held gun (attack key) and reload, so the reserve has room; the next
    regen tick refills it."""
    common.stand_at(ctx, STAND, 270)  # face away from the targets
    weapon, before = held_clip(ctx)
    cursor = ctx.tail.cursor()
    ctx.refocus()
    for _ in range(4):
        ctx.input.press(ATTACK_KEY, 0.1)
        time.sleep(0.4)
    _, after = held_clip(ctx)
    common.record(ctx, f"{label}_medic_spent", {"weapon": weapon, "clip_before": before, "clip_after": after})
    ctx.require(f"{label}_medic_rounds_spent", after < before, f"{weapon}: {before} -> {after}")
    for _ in range(3):
        ctx.input.press("r", 0.1)
        time.sleep(2.5)
        _, reloaded = held_clip(ctx)
        if reloaded > after:
            break
    common.record(ctx, f"{label}_medic_reloaded", {"clip": reloaded})
    ctx.require(f"{label}_medic_reloaded_from_reserve", reloaded > after, f"{weapon}: {after} -> {reloaded}")
    regen = ctx.wait_event("BZ_EVENT", "MEDIC_AMMO_REGEN", since=cursor, timeout_s=REGEN_WAIT_S)
    common.record(ctx, f"{label}_medic_regen", regen.fields)
    ctx.require(f"{label}_medic_regen_added", int(regen.fields.get("added", "0")) > 0, regen.raw)


def abilities(ctx, cls: str, label: str, base: dict[str, int], *, qr: bool = False) -> None:
    """Every ability of ``cls``, measured against the no-Class control ``base``."""
    class_state(ctx, cls, label, qr=qr)
    if cls == "titan":
        swing = knife(ctx, f"{label}_titan", crouch=True)
        ctx.require(f"{label}_titan_2x_damage", abs(swing["damage0"] - 2 * base["damage0"]) <= 2 * HIT_SPREAD,
                    f"control {base} titan {swing}")
        # A real zombie hit lands on the 2x pool: the max stays 200 after it.
        ctx.send("invuln 0")
        try:
            before = ctx.probe("players")
            hit = ctx.send("damage_from_zombie 60")
            after = ctx.probe("players")
        finally:
            ctx.send("invuln 1")
        common.record(ctx, f"{label}_titan_hit", {"before": before, "after": after, "reply": hit.ack.fields})
        # The engine scales AI damage to players by difficulty (60 lands as 19 on the rig).
        ctx.require(f"{label}_titan_hit_lands", 0 < int(after["health"]) < int(before["health"]),
                    f"{before['health']} -> {after['health']}")
        ctx.require(f"{label}_titan_max_kept_after_hit", after["maxhealth"] == "200", str(after))
    elif cls == "assassin":
        cursor = ctx.tail.cursor()
        swing = knife(ctx, f"{label}_assassin", behind=True)
        ctx.require(f"{label}_assassin_forward_hit", abs(swing["damage0"] - base["damage0"]) <= HIT_SPREAD, str(swing))
        ctx.require(f"{label}_assassin_backstab", abs(swing["damage1"] - swing["damage0"]) <= HIT_SPREAD,
                    f"rear target took {swing['damage1']}, forward {swing['damage0']}")
        ctx.tail.poll()
        stabs = ctx.tail.events_since(cursor, "BZ_EVENT", "ASSASSIN_BACKSTAB")
        ctx.require(f"{label}_assassin_backstab_event", len(stabs) == 1 and stabs[0].fields.get("hits") == "1",
                    str([e.raw for e in stabs]))
    elif cls == "broker":
        swing = knife(ctx, f"{label}_broker")
        ctx.require(f"{label}_broker_1_5x_points", swing["points"] == base["points"] * 3 // 2, f"control {base} broker {swing}")
        ctx.require(f"{label}_broker_damage_unchanged", abs(swing["damage0"] - base["damage0"]) <= HIT_SPREAD, str(swing))
    elif cls == "medic":
        medic_regen_fires(ctx, label)


def buy_class(ctx, cls: str, spots=None) -> None:
    score = int(ctx.probe("hud")["score"])
    common.open_station(ctx, "class", spots=spots)
    common.settle(ctx)
    time.sleep(0.5)
    event = common.click_item(ctx, "class", f"btn_class_{cls}", cls, timeout_s=8.0, spots=spots)
    common.close_station(ctx)
    common.expect_purchase(ctx, event, status="ok", cost=common.CLASS_COST, score_before=score)


# --------------------------------------------------------------------------------------
# Solo: Quick Revive save from a real lethal claw
# --------------------------------------------------------------------------------------


def claw_until_saved(ctx) -> dict[str, str]:
    """Expose the player to natural zombies until the Solo charge is spent (a lethal claw was cancelled)."""
    ctx.send("freeze_ai 0")
    ctx.send("invuln 0")
    ctx.send("health 1")
    deadline = time.monotonic() + CLAW_TIMEOUT_S
    next_approach = 0.0
    while time.monotonic() < deadline:
        perks = ctx.probe("perks")
        if perks.get("solo_charges") == "0":
            ctx.send("invuln 1")
            return perks
        if time.monotonic() >= next_approach:
            next_approach = time.monotonic() + APPROACH_EVERY_S
            ctx.send("health 1")
            natural = [z for z in oracles.parse_ai(ctx.probe("ai"))
                       if abs(z.z) <= 8 and abs(z.x) < 300 and abs(z.y) < 320 and z.health < 1000]  # not the arranged targets
            if natural:
                z = natural[0]
                dx = 40 if z.x < 0 else -40
                ctx.send(f"teleport {z.x + dx} {z.y} 1 {180 if dx > 0 else 0} 0")
        time.sleep(0.1)
    ctx.send("invuln 1")
    ctx.fail(f"no lethal claw within {CLAW_TIMEOUT_S}s; ai={ctx.probe('ai')} players={ctx.probe('players')}")
    raise AssertionError("unreachable")


def run_solo(ctx, cls: str) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)

    with ctx.step("control_without_class"):
        base = control(ctx)
        state = ctx.probe("class")
        ctx.require("no_class_yet", state.get("class") == "none" and state.get("beats") == "-", str(state))

    with ctx.step("buy_class_and_quick_revive"):
        buy_class(ctx, cls)
        common.buy_from_station(ctx, "perks", "btn_perk_quick_revive", "quick_revive", cost=common.QUICK_REVIVE_COST)
        perks = ctx.probe("perks")
        ctx.require("one_solo_charge", perks.get("solo_charges") == "1", str(perks))

    with ctx.step("abilities_before"):
        abilities(ctx, cls, "before", base, qr=True)

    with ctx.step("quick_revive_save"):
        cursor = ctx.tail.cursor()
        saved = claw_until_saved(ctx)
        common.record(ctx, "perks_at_save", saved)
        time.sleep(1.5)
        ctx.tail.poll()
        bad = [e.raw for e in ctx.tail.events_since(cursor, "BZ_EVENT")
               if e.event_type in ("PLAYER_DOWNED", "END_GAME", "CLASS_EQUIPPED")]
        ctx.require("save_no_down_end_or_rebuy", not bad, "; ".join(bad))
        players = ctx.probe("players")
        ctx.require("save_alive_not_downed", players.get("alive") == "1" and players.get("downed") == "0", str(players))
        ctx.send("freeze_ai 1")
        time.sleep(2.0)  # the post-save invulnerability window lapses

    with ctx.step("abilities_after"):
        abilities(ctx, cls, "after", base, qr=True)
        reasserts = ctx.tail.events_since(0, "BZ_EVENT", "CLASS_REASSERTED")
        common.record(ctx, "reasserts", [e.raw for e in reasserts])
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
        ctx.capture("after_save")


# --------------------------------------------------------------------------------------
# Zombie Gauntlet: one Stage Transition
# --------------------------------------------------------------------------------------


def run_gauntlet(ctx, cls: str) -> None:
    with ctx.step("stage_1_arrange"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, map=FACTORY)
        ws.ready(ctx)
        ctx.send(f"points {FUNDS}")
        ctx.send("freeze_ai 1")

    with ctx.step("stage_1_control_and_buy"):
        base = control(ctx)
        buy_class(ctx, cls)

    with ctx.step("stage_1_abilities"):
        abilities(ctx, cls, "stage_1", base)

    with ctx.step("stage_transition"):
        ctx.wait_event("GAUNTLET_EVENT", "STAGE_CLEAR", since=stage.offset, timeout_s=GAUNTLET_PREP_S + 300.0)
        saved = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_SAVED", since=stage.offset, timeout_s=30.0)
        ctx.require("class_saved", saved.fields.get("perm", "").split("|")[0] == cls, saved.raw)
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=saved.offset, timeout_s=180.0, cycle="2", map=FACTORY)
        restored = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset, timeout_s=60.0, map=FACTORY)
        ctx.require("class_restored", restored.fields.get("class") == cls, restored.raw)

    with ctx.step("stage_2_abilities"):
        ws.ready(ctx)
        ctx.send("freeze_ai 1")
        time.sleep(2.0)
        abilities(ctx, cls, "stage_2", base)
        rebuys = ctx.tail.events_since(stage.offset, "BZ_EVENT", "CLASS_EQUIPPED")
        ctx.require("no_rebuy_needed", not rebuys, str([e.raw for e in rebuys]))
        errors = ctx.tail.fatal_errors(stage.offset)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
        ctx.capture("stage_2")
