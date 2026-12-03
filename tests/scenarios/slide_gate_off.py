"""Sprint-to-crouch Slide Feature Gate (#169): Enhanced Mode with ``bz_slide_enabled 0`` is stock.

Same real Shift + W + C as ``slide_sprint_crouch``, with the slide gate off: no slide event, and
nothing after the crouch runs faster than a stock crouch walk.
"""

import _common as common
import _slide as slide
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="slide_gate_off",
    title="Sprint-to-crouch Slide gate off: a real Shift + W + C is a stock crouch in Enhanced Mode",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS + (("bz_slide_enabled", "0"),),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=180.0,
)


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=500)

    with ctx.step("act_sprint_crouch"):
        result = slide.run_and_crouch(ctx, "sprint_crouch_gate_off")
        slide.check_no_slide(ctx, "gate_off", result)
