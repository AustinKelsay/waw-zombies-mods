"""Lightweight II: the 3x jump by a real Space press, and none with Tier I alone (ADR-0009, #121, #387).

Arrange: invulnerable host, AI pinned, 20000 points, a frozen zombie 64u ahead on the open courtyard floor.
Control: the stock jump with no perk.
Act: buy Lightweight (Tier I) and jump: still the stock height. Buy Lightweight II and jump: the apex
must reach the 3x target (117u), clear the zombie's head, and leave ``oracles.diagnose_jump`` nothing to
report for the ``LIGHTWEIGHT_JUMP`` telemetry.
"""

import _common as common
import _lightweight as lightweight
from waw_harness import oracles
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="lightweight_jump_height",
    title="Lightweight II: 3x jump by real Space press clears a zombie's head; Tier I alone does not",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=300.0,
    render_timeout_s=0.0,  # the jump and clearance checks use server traces and telemetry
)

FUNDS = 20000
STAND = (-40, -260, 1)
FACE_YAW = 90
ZOMBIE_AT = (-40, -196, 1)  # 64u ahead


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        ctx.send("spawn_zombie_at {} {} {}".format(*ZOMBIE_AT))
        common.stand_at(ctx, STAND, FACE_YAW)
        zombies = oracles.parse_ai(ctx.probe("ai"))
        target = min(zombies, key=lambda z: abs(z.x - ZOMBIE_AT[0]) + abs(z.y - ZOMBIE_AT[1]), default=None)
        ctx.require("zombie_calibrated", target is not None and abs(target.y - ZOMBIE_AT[1]) <= 8, str(zombies))
        common.settle(ctx)

    with ctx.step("control_stock_jump"):
        stock_height = lightweight.stock_jump(ctx, "stock_jump")

    with ctx.step("act_buy_lightweight_t1"):
        common.buy_from_station(ctx, "perks", "btn_perk_lightweight", "lightweight",
                                cost=common.LIGHTWEIGHT_COST, score_before=FUNDS)
        common.stand_at(ctx, STAND, FACE_YAW)
        common.settle(ctx)
        tier_one = lightweight.flat_jump(ctx, "tier_one_jump")
        ctx.require("tier_one_has_no_boost", not tier_one["jump"] and tier_one["apex"] <= stock_height + 8,
                    f"apex {tier_one['apex']}u stock {stock_height}u jump {tier_one['jump']}")

    with ctx.step("act_buy_lightweight_t2"):
        common.open_station(ctx, "perks")
        event = common.click_item(ctx, "perks", "btn_t2_lightweight", "lightweight")
        common.close_station(ctx)
        common.expect_purchase(ctx, event, status="ok", cost=common.LIGHTWEIGHT_T2_COST,
                               score_before=FUNDS - common.LIGHTWEIGHT_COST)
        common.stand_at(ctx, STAND, FACE_YAW)
        common.settle(ctx)
        ctx.capture("before_t2_jump")

    with ctx.step("act_tier_two_jump"):
        jump = lightweight.flat_jump(ctx, "tier_two_jump")

    with ctx.step("assert_tier_two_jump"):
        ctx.require("jump_left_ground", int(jump["trace"]["air_ticks"]) > 0, str(jump["trace"]))
        ctx.require("jump_trace_complete", jump["complete"], str(jump["trace"]))
        ctx.require("jump_boosted", bool(jump["jump"]), "no LIGHTWEIGHT_JUMP event")
        clearance = oracles.jump_clearance(jump["trace"], target.z)
        common.record(ctx, "clearance", clearance)
        common.record(ctx, "jump_ratio", {"stock": stock_height, "lightweight_ii": jump["apex"],
                                          "ratio": round(jump["apex"] / max(1, stock_height), 2),
                                          "target": lightweight.TARGET_RISE})
        ctx.require("jump_above_stock", jump["apex"] >= stock_height + 16, f"{jump['apex']}u vs stock {stock_height}u")
        lightweight.check_jump_height(ctx, jump, clearance["clears_head"], stock_height)
