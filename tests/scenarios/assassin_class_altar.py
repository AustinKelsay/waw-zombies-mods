"""Assassin at the Class Altar: the renamed Class by real click, with no high jump (ADR-0009).

Arrange: invulnerable host, AI pinned, 20000 points.
Act: real F at the Class Altar, frame of the open menu, real click on the Assassin button.
Assert: the purchase is ``item=assassin`` with the 7000 debit, ``probe perks`` says ``class=assassin``,
and a real Space jump stays at stock height
with no ``LIGHTWEIGHT_JUMP`` event (the jump now belongs to Lightweight II).
"""

import _common as common
import _lightweight as lightweight
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="assassin_class_altar",
    title="Class Altar sells Assassin (no Daredevil), and the Assassin has no high jump",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=180.0,
)

FUNDS = 20000
STAND = (-40, -260, 1)
FACE_YAW = 90


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)

    with ctx.step("control_stock_jump"):
        common.stand_at(ctx, STAND, FACE_YAW)
        common.settle(ctx)
        stock_height = lightweight.stock_jump(ctx, "stock_jump")

    with ctx.step("act_open_class_altar"):
        common.open_station(ctx, "class")
        ctx.capture("class_altar_menu")
        event = common.click_item(ctx, "class", "btn_class_assassin", "assassin")
        common.close_station(ctx)
        common.expect_purchase(ctx, event, status="ok", cost=common.CLASS_COST, score_before=FUNDS)

    with ctx.step("assert_assassin"):
        ctx.require("class_assassin", ctx.probe("perks").get("class") == "assassin", ctx.probe("perks").get("class", ""))

    with ctx.step("assert_no_high_jump"):
        common.stand_at(ctx, STAND, FACE_YAW)
        common.settle(ctx)
        jump = lightweight.flat_jump(ctx, "assassin_jump")
        ctx.require("assassin_jump_left_ground", int(jump["trace"]["air_ticks"]) > 0, str(jump["trace"]))
        ctx.require("assassin_jump_is_stock", jump["apex"] <= stock_height + 8,
                    f"assassin {jump['apex']}u vs stock {stock_height}u")
        ctx.require("assassin_no_jump_event", jump["events"] == 0, str(jump["jump"]))
