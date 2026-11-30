"""Nightly: Daredevil flat jump and ground pound on Nacht, which has no betty_explode (#120, #121).

The Class kiosk stands under a roof, so this records the apex but never judges it; the height
check lives in ``daredevil_jump_slam`` (Der Riese courtyard, open sky). Read the ``pound_*``
frames: the fallback burst must be visible and must not fill the screen.
"""

import _common as common
import _daredevil as daredevil
import _matrix as matrix
from waw_harness.scenarios import Scenario

PLAN = matrix.NACHT
SPOTS = PLAN.wings["spawn"]
FUNDS = 20000

SCENARIO = Scenario(
    id="daredevil_pound_prototype",
    title="Daredevil on Nacht: flat jump stays quiet, each ground pound input slams",
    map_name=PLAN.map_name,
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=300.0,
)


def run(ctx) -> None:
    spot = SPOTS["class"]
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
    with ctx.step("act_select_daredevil"):
        common.buy_from_station(ctx, "class", "btn_class_daredevil", "daredevil", cost=common.CLASS_COST,
                                score_before=FUNDS, spots=SPOTS)
        ctx.require("class_daredevil", ctx.probe("perks").get("class") == "daredevil")
    with ctx.step("act_flat_jump"):
        common.stand_at(ctx, spot)
        common.settle(ctx)
        jump = daredevil.flat_jump(ctx, "flat_jump")
    with ctx.step("assert_flat_jump"):
        daredevil.check_flat_jump(ctx, jump)
    daredevil.pound_each_input(ctx, spot.stand, spot.yaw, None)
