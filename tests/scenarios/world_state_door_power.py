"""Der Riese door, debris, and power through real held F, with a closed control route (#128 foundation).

Arrange: invulnerable host, AI pinned, 20000 points; ``probe world`` must report the stock
closed sandbox (no door bought, both debris piles, power off).
Act (real held F on the stock triggers):
  1. Courtyard door (359,304): exact 750 debit, both of its triggers report open, and a real
     W walk passes through the doorway.
  2. Control door (756,348) in the next room is left closed: a real W walk into it is blocked.
  3. Both debris piles: exact 1000 debit each.
  4. Power switch: zero debit, ``electricity_on`` set, both electric doors open.

Map World State carry-over (#128, Gauntlet ADR-0002) is not on ``main`` yet: this scenario
records the stable per-map keys (rounded trigger origins) a revisit must restore, so the
revisit assertions can be added as soon as #128 lands (Cycle revisit via test-only
overrides, then: opened routes traversable, control route closed, zero points debited).
"""

import time

import _common as common
from waw_harness import oracles
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="world_state_door_power",
    title="Der Riese door + debris + power by real held F; control door stays closed; probe world",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=150.0,
)

FUNDS = 20000
DOOR = (359, 304)
DOOR_STAND = (300, 304, 1, 0)
DOOR_COST = 750
CONTROL_DOOR = (756, 348)  # next room east; doorway crosses +y
CONTROL_STAND = (756, 290, 60, 90)
DEBRIS = (
    ((-422, -1043), (-470, -1043, 200, 0)),
    ((1050, -1007), (1098, -1007, 150, 180)),
)
DEBRIS_COST = 1000
POWER_STAND = (580, -1764, 60, 180)
WALK_S = 1.6


def world(ctx):
    w = ctx.probe("world")
    return w, oracles.parse_door_list(w.get("door_list", "-")), oracles.parse_debris_list(w.get("debris_list", "-"))


def door_state(doors, xy):
    return [d for d in doors if abs(d.x - xy[0]) <= 4 and abs(d.y - xy[1]) <= 4]


def score(ctx) -> int:
    return int(ctx.probe("hud")["score"])


def hold_use_at(ctx, stand, label: str) -> None:
    x, y, z, yaw = stand
    ctx.send(f"teleport {x} {y} {z} {yaw} 10")
    time.sleep(0.6)  # land on the floor
    common.settle(ctx)
    ctx.capture(f"{label}_before")
    ctx.refocus()
    ctx.input.press("f", 1.3)
    time.sleep(1.5)  # door movers / debris removal
    ctx.capture(f"{label}_after")


def walk_forward(ctx, stand) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Drop in from 48u up (never embedded in a ramp), land, then hold real W; returns (start, end)."""
    x, y, z, yaw = stand
    ctx.send(f"teleport {x} {y} {z + 48} {yaw} 0")
    time.sleep(0.9)
    start = oracles.parse_vec(ctx.probe("players")["origin"])
    ctx.refocus()
    ctx.input.press("w", WALK_S)
    time.sleep(0.3)
    return start, oracles.parse_vec(ctx.probe("players")["origin"])


def run(ctx) -> None:
    with ctx.step("arrange_stock_sandbox"):
        common.arrange_solo(ctx, points=FUNDS)
        w, doors, debris = world(ctx)
        common.record(ctx, "stock_world", w)
        ctx.require("stock_no_door_open", w.get("doors_open") == "0", w.get("door_list", ""))
        ctx.require("stock_two_debris", len(debris) == 2, w.get("debris_list", ""))
        ctx.require("stock_power_off", w.get("power") == "0", w.get("power", ""))
        ctx.require("door_and_control_known", door_state(doors, DOOR) and door_state(doors, CONTROL_DOOR), w.get("door_list", ""))
        ctx.require("door_cost_750", all(d.cost == DOOR_COST for d in door_state(doors, DOOR)), str(door_state(doors, DOOR)))

    with ctx.step("act_open_door"):
        before = score(ctx)
        hold_use_at(ctx, DOOR_STAND, "door")
        w, doors, _ = world(ctx)
        ctx.require("door_open", door_state(doors, DOOR) and all(d.open for d in door_state(doors, DOOR)), w.get("door_list", ""))
        ctx.require("door_exact_debit", score(ctx) == before - DOOR_COST, f"{before} -> {score(ctx)}")
        ctx.require("control_door_still_closed", not any(d.open for d in door_state(doors, CONTROL_DOOR)), w.get("door_list", ""))

    with ctx.step("act_traverse_open_and_blocked_routes"):
        start, through = walk_forward(ctx, DOOR_STAND)
        common.record(ctx, "walk_through_door", {"from": start, "to": through})
        ctx.capture("walked_through_door")
        ctx.require("walked_through_opened_door", through[0] > DOOR[0] + 24, f"{start} -> {through}; door x={DOOR[0]}")
        start, blocked = walk_forward(ctx, CONTROL_STAND)
        common.record(ctx, "walk_into_control_door", {"from": start, "to": blocked})
        ctx.require("control_walk_moved", blocked[1] > start[1], f"{start} -> {blocked} (W never moved the player)")
        ctx.require("control_door_blocks", blocked[1] < CONTROL_DOOR[1], f"{start} -> {blocked}; control door y={CONTROL_DOOR[1]}")
        ctx.capture("control_door_blocked")

    with ctx.step("act_clear_debris"):
        for i, (pile, stand) in enumerate(DEBRIS):
            before = score(ctx)
            _, _, debris_before = world(ctx)
            hold_use_at(ctx, stand, f"debris_{i}")
            w, _, debris_after = world(ctx)
            gone = not any(abs(d.x - pile[0]) <= 4 and abs(d.y - pile[1]) <= 4 for d in debris_after)
            ctx.require(f"debris_{i}_cleared", gone and len(debris_after) == len(debris_before) - 1, w.get("debris_list", ""))
            ctx.require(f"debris_{i}_exact_debit", score(ctx) == before - DEBRIS_COST, f"{before} -> {score(ctx)}")

    with ctx.step("act_power_on"):
        before = score(ctx)
        hold_use_at(ctx, POWER_STAND, "power")
        w, doors, _ = world(ctx)
        ctx.require("power_on", w.get("power") == "1", w.get("power", ""))
        ctx.require("power_zero_debit", score(ctx) == before, f"{before} -> {score(ctx)}")
        elec = [d for d in doors if d.kind == "elec"]
        ctx.require("electric_doors_open", elec and all(d.open for d in elec), w.get("door_list", ""))

    with ctx.step("record_world_state_keys"):
        w, doors, debris = world(ctx)
        ctx.require("control_door_closed_at_end", not any(d.open for d in door_state(doors, CONTROL_DOOR)), w.get("door_list", ""))
        # Stable keys a #128 revisit must restore (rounded trigger origins, never entity numbers).
        keys = {
            "doors_open": sorted(f"{d.x}/{d.y}" for d in doors if d.open and d.kind == "door"),
            "elec_open": sorted(f"{d.x}/{d.y}" for d in doors if d.open and d.kind == "elec"),
            "doors_closed": sorted(f"{d.x}/{d.y}" for d in doors if not d.open),
            "debris_left": sorted(f"{d.x}/{d.y}" for d in debris),
            "power": w.get("power"),
        }
        common.record(ctx, "map_world_state_keys", keys)
        ctx.evidence.meta["map_world_state_keys"] = keys
