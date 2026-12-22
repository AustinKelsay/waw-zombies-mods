"""Map World State carryover live checks (#128, Gauntlet ADR-0002). RUN ON THE RIG.

Not run offline: these need the engine on plebdev-ultra (``scripts/run_scenarios.py --scenario <id>``).
Only the Der Riese door, debris and power stands, and the first door stand of the other maps, were
checked live before (``world_state_door_power``, ``_matrix.py``). ``open_blocker`` / ``flip_power``
therefore try several spots around each trigger and report which one worked.

Deterministic Cycle 1 -> Cycle 2 revisit with two loads of one map (no five-map Cycle, see #147):
  - boot map M as Cycle 1 Stage 4 of a Run in progress (Run dvars, as ``_matrix.gauntlet_dvars``);
  - ``gauntlet_test_next_cycle_order`` starts Stage 5 on M again (the explicit test override skips the
    normal no-back-to-back rule);
  - ``gauntlet_test_target_round`` ends the Stage on its first round, ``gauntlet_test_autoclear``
    clears it, and a long ``gauntlet_test_prep_duration`` holds zombies while the test acts.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

import _common as common
from _matrix import CYCLE_ORDER
from waw_harness import oracles
from waw_harness.scenarios import Scenario, ScenarioFailure

FUNDS = 60000  # far above the Round 17 Points Floor, so carried points are exact
START_ROUND = 16
PREP_S = 100
Key = tuple[str, int, int]  # (door | elec | debris | ddoor, trigger x, trigger y)


@dataclass(frozen=True)
class Target:
    kind: str  # door | debris | ddoor
    trigger: tuple[int, int, int]
    cost: int
    stands: tuple[tuple[int, int, int, int], ...] = ()  # x y z yaw, tried first


@dataclass(frozen=True)
class Plan:
    short: str
    open: tuple[Target, ...]  # opened on the first visit, in this order
    control: Key  # left closed on both visits
    power_switch: tuple[int, int, int] | None = None
    power_stands: tuple[tuple[int, int, int, int], ...] = ()
    power_probe: str = "power"  # probe world field that reads 0 -> 1

    @property
    def map_name(self) -> str:
        return f"nazi_zombie_{self.short}"


PLANS = {
    "prototype": Plan(
        "prototype",
        open=(
            Target("door", (178, 574, 51), 1000, ((178, 540, 1, 90),)),
            Target("debris", (5, 1060, 132), 1000),
        ),
        control=("debris", 167, 42),
    ),
    "asylum": Plan(
        "asylum",
        open=(
            Target("door", (1009, 492, 104), 750, ((1009, 445, 65, 90),)),
            Target("debris", (8, 636, 167), 1000),
        ),
        control=("door", 1257, 349),
        power_switch=(-302, -225, 275),
        power_probe="switch_used",
    ),
    "sumpf": Plan(
        "sumpf",
        open=(
            Target("door", (10448, 838, -448), 1000, ((10448, 795, -527, 90),)),
            Target("ddoor", (9533, 260, -606), 1000),  # outer door first, then its hut
            Target("ddoor", (7968, -1043, -619), 750),
        ),
        control=("ddoor", 10732, 272),
    ),
    "factory": Plan(
        "factory",
        open=(
            Target("door", (359, 304, 94), 750, ((300, 304, 1, 0),)),
            Target("debris", (-422, -1043, 241), 1000, ((-470, -1043, 200, 0),)),
        ),
        control=("door", 756, 348),
        power_switch=(532, -1764, 104),
        power_stands=((580, -1764, 60, 180),),
    ),
}


def other_maps(short: str) -> list[str]:
    return [m for m in CYCLE_ORDER if m != short]


def names(shorts) -> str:
    return ",".join(f"nazi_zombie_{m}" for m in shorts)


def run_dvars(cycle: int, stage: int, order, *extra: tuple[str, str]) -> tuple[tuple[str, str], ...]:
    """Boot as an existing Stage to exercise a deterministic test route and round."""
    return (
        ("gauntlet_enabled", "1"), ("gauntlet_active", "1"), ("gauntlet_run_id", "world_state"),
        ("gauntlet_cycle", str(cycle)), ("gauntlet_stage", str(stage)), ("gauntlet_cycle_order", names(order)),
        ("gauntlet_start_round", str(START_ROUND)), ("gauntlet_target_round", str(START_ROUND)),
        ("gauntlet_total_rounds", str(START_ROUND - 1)), ("gauntlet_pending_transition", "1"),
        ("gauntlet_player_perks", ""), *extra,
    )


def revisit_dvars(short: str) -> tuple[tuple[str, str], ...]:
    rest = other_maps(short)
    return run_dvars(
        1, 4, [*rest, short],
        ("gauntlet_test_next_cycle_order", names([short, *rest])),
        ("gauntlet_test_target_round", str(START_ROUND)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_test_autoclear", "1"),
    )


def scenario(short: str) -> Scenario:
    plan = PLANS[short]
    return Scenario(
        id=f"world_state_revisit_{short}",
        title=f"Cycle 2 revisit of {plan.map_name} restores what Cycle 1 opened (#128)",
        map_name=plan.map_name,
        tiers=("nightly",),
        dvars=revisit_dvars(short),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=900.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


# --------------------------------------------------------------------------------------
# World reads
# --------------------------------------------------------------------------------------


def closed_keys(world: dict[str, str]) -> set[Key]:
    """Blockers still closed. Der Riese switches a bought trigger off; the older maps delete it."""
    doors = oracles.parse_door_list(world.get("door_list", "-"))
    debris = oracles.parse_debris_list(world.get("debris_list", "-"))
    double = oracles.parse_debris_list(world.get("ddoor_list", "-"))
    return (
        {(d.kind, d.x, d.y) for d in doors if not d.open}
        | {("debris", d.x, d.y) for d in debris}
        | {("ddoor", d.x, d.y) for d in double}
    )


def is_closed(keys: set[Key], key: Key) -> bool:
    return any(k[0] == key[0] and abs(k[1] - key[1]) <= 4 and abs(k[2] - key[2]) <= 4 for k in keys)


def target_key(target: Target) -> Key:
    return (target.kind, target.trigger[0], target.trigger[1])


def read_world(ctx, label: str) -> tuple[dict[str, str], set[Key]]:
    world = ctx.probe("world")
    keys = closed_keys(world)
    common.record(ctx, label, {"world": world, "closed": sorted(keys)})
    return world, keys


def score(ctx) -> int:
    return int(ctx.probe("hud")["score"])


# --------------------------------------------------------------------------------------
# Real input
# --------------------------------------------------------------------------------------


def stands_around(trigger: tuple[int, int, int], known=()) -> list[tuple[int, int, int, int]]:
    """Known stands, then spots on both axes around the trigger, facing it, dropped in from above."""
    x, y, z = trigger
    spots = list(known)
    for dist in (44, 64):
        for yaw in (0, 90, 180, 270):
            dx, dy = round(math.cos(math.radians(yaw))), round(math.sin(math.radians(yaw)))
            for drop in (-40, 8):
                spots.append((x - dx * dist, y - dy * dist, z + drop, yaw))
    return spots


def hold_use(ctx, stand, label: str, done) -> bool:
    x, y, z, yaw = stand
    ctx.send(f"teleport {x} {y} {z} {yaw} 5")
    time.sleep(0.7)  # land
    ctx.refocus()
    ctx.input.press("f", 1.3)
    time.sleep(0.4)
    if not done():
        return False
    common.record(ctx, f"{label}_stand", {"stand": list(stand)})
    time.sleep(1.5)  # door movers / debris removal
    ctx.capture(f"{label}_after")
    return True


def open_blocker(ctx, target: Target, label: str) -> None:
    before = score(ctx)
    for stand in stands_around(target.trigger, target.stands):
        if hold_use(ctx, stand, label, lambda: score(ctx) != before):
            break
    else:
        raise ScenarioFailure(f"{label}: no stand around {target.trigger} bought {target.kind}")
    after = score(ctx)
    ctx.require(f"{label}_exact_debit", after == before - target.cost, f"{before} -> {after}")
    _, keys = read_world(ctx, f"{label}_world")
    ctx.require(f"{label}_opened", not is_closed(keys, target_key(target)), str(sorted(keys)))


def flip_power(ctx, plan: Plan, *, trace: tuple[str, int] | None = None):
    before = score(ctx)
    powered = lambda: ctx.probe("world").get(plan.power_probe) == "1"  # noqa: E731
    for stand in stands_around(plan.power_switch, plan.power_stands):
        # A map may need a second stand. Keep the recording of the press that worked.
        reply = ctx.start_trace(*trace) if trace else None
        if hold_use(ctx, stand, "power", powered):
            break
    else:
        raise ScenarioFailure(f"no stand around {plan.power_switch} flipped the power switch")
    time.sleep(2.5)  # electric doors
    ctx.require("power_zero_debit", score(ctx) == before, f"{before} -> {score(ctx)}")
    return reply


def require_power(ctx, plan: Plan, world: dict[str, str], want: str) -> None:
    if plan.power_switch is not None:
        ctx.require(f"power_{want}", world.get(plan.power_probe) == want, f"{plan.power_probe}={world.get(plan.power_probe)}")


def ready(ctx) -> None:
    """Enhanced Mode parity menu out of the way, agent answering, host invulnerable."""
    ctx.wait_build_parity(45.0)
    ctx.send("ping")
    ctx.send("invuln 1")


def defer_revisit_boon(ctx, prep_offset: int) -> None:
    """Cycle 1 earned a pick. Its menu intercepts F11 until the player chooses or defers."""
    offer = ctx.wait_event("GAUNTLET_EVENT", "BOON", since=prep_offset, timeout_s=45.0, event="offer")
    ctx.require("cycle_1_credit", (offer.fields.get("pending"), offer.fields.get("owned")) == ("1", "0"), offer.raw)
    time.sleep(1.5)  # The host announces the offer before the client opens the menu.
    ctx.capture("visit_2_boon")
    ctx.refocus()
    ctx.input.press("Escape")  # Choose next Prep, preserving the player's stats and points.
    time.sleep(0.4)
    ctx.tail.poll()
    picked = ctx.tail.first_since(prep_offset, "GAUNTLET_EVENT", "BOON", event="picked")
    ctx.require("boon_unspent", picked is None, picked.raw if picked else "")
    ended = ctx.tail.first_since(prep_offset, "GAUNTLET_EVENT", "PREP_PHASE_END")
    ctx.require("deferred_during_prep", ended is None, ended.raw if ended else "")


# --------------------------------------------------------------------------------------
# Scenario
# --------------------------------------------------------------------------------------


def run_revisit(ctx, plan: Plan) -> None:
    with ctx.step("visit_1_stock_sandbox"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, map=plan.map_name)
        ctx.require("cycle_1_stage_4", (stage.fields.get("cycle"), stage.fields.get("stage")) == ("1", "4"), stage.raw)
        ready(ctx)
        ctx.send(f"points {FUNDS}")
        world, stock = read_world(ctx, "stock")
        for target in plan.open:
            ctx.require(f"stock_closed_{target_key(target)}", is_closed(stock, target_key(target)), str(sorted(stock)))
        ctx.require("stock_control_closed", is_closed(stock, plan.control), str(sorted(stock)))
        require_power(ctx, plan, world, "0")
        replays = ctx.tail.events_since(0, "GAUNTLET_EVENT", "WORLD_STATE_REPLAY")
        ctx.require("no_replay_on_first_visit", not replays, replays[0].raw if replays else "")

    with ctx.step("visit_1_open_by_held_use"):
        for i, target in enumerate(plan.open):
            open_blocker(ctx, target, f"{target.kind}_{i}")
        if plan.power_switch is not None:
            flip_power(ctx, plan)
        world, opened = read_world(ctx, "visit_1")
        require_power(ctx, plan, world, "1")
        ctx.require("control_closed_visit_1", is_closed(opened, plan.control), str(sorted(opened)))
        ctx.tail.poll()
        captures = ctx.tail.events_since(0, "GAUNTLET_EVENT", "WORLD_STATE_CAPTURE")
        want = len(plan.open) + (1 if plan.power_switch is not None else 0)
        ctx.require("captures", len(captures) == want, "; ".join(e.raw for e in captures))

    with ctx.step("stage_clear_to_cycle_2"):
        ctx.wait_event("GAUNTLET_EVENT", "STAGE_CLEAR", since=0, timeout_s=PREP_S * 4 + 240.0)
        saved = ctx.wait_event("GAUNTLET_EVENT", "POINTS_SAVED", since=0, timeout_s=30.0)
        cursor = ctx.tail.cursor()
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=saved.offset, timeout_s=120.0, cycle="2", map=plan.map_name)
        ctx.require("cycle_2_stage_5", stage.fields.get("stage") == "5", stage.raw)

    with ctx.step("visit_2_replayed_before_zombies"):
        replay = ctx.wait_event("GAUNTLET_EVENT", "WORLD_STATE_REPLAY", since=stage.offset, timeout_s=30.0, map=plan.map_name)
        common.record(ctx, "replay", replay.fields)
        ctx.require("replay_opened_all", replay.fields.get("opened") == str(len(plan.open)), replay.raw)
        ctx.require("replay_missing_none", replay.fields.get("missing") == "0", replay.raw)
        ctx.require("replay_power", replay.fields.get("power") == ("1" if plan.power_switch else "0"), replay.raw)
        prep = ctx.wait_event("GAUNTLET_EVENT", "PREP_PHASE_START", since=stage.offset, timeout_s=15.0)
        ctx.require("replay_before_prep", replay.offset < prep.offset, f"{replay.offset} vs {prep.offset}")
        ctx.require("survival_no_boons", not ctx.tail.events_since(stage.offset, "GAUNTLET_EVENT", "BOON"), "")
        ready(ctx)
        time.sleep(4.0)  # movers, electric doors
        world, restored = read_world(ctx, "visit_2")
        ctx.require("no_zombies_yet", world.get("ai") == "0", world.get("ai", ""))
        ctx.require("restored_exactly", restored == opened,
                    f"closed only now: {sorted(restored - opened)}; closed only before: {sorted(opened - restored)}")
        ctx.require("control_closed_visit_2", is_closed(restored, plan.control), str(sorted(restored)))
        require_power(ctx, plan, world, "1")
        ctx.require("no_charge_no_award", score(ctx) == int(saved.fields["points"]), f"{saved.raw} vs {score(ctx)}")
        skipped = ctx.tail.events_since(cursor, "GAUNTLET_EVENT", "WORLD_STATE_SKIPPED")
        ctx.require("nothing_skipped", not skipped, skipped[0].raw if skipped else "")
        errors = ctx.tail.fatal_errors(stage.offset)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
        for i, target in enumerate(plan.open):
            for x, y, z, yaw in target.stands[:1]:
                ctx.send(f"teleport {x} {y} {z} {yaw} 5")
                time.sleep(0.7)
                ctx.capture(f"visit_2_{target.kind}_{i}")


def runner(short: str):
    def run(ctx) -> None:
        run_revisit(ctx, PLANS[short])

    return run
