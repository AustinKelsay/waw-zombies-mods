"""Sprint-to-crouch Slide Classic Mode regression (#169): ``bz_enabled 0`` keeps stock sprint and crouch.

Same real Shift + W + C as ``slide_sprint_crouch`` in Classic Mode: no slide event, and nothing
after the crouch runs faster than a stock crouch walk.
"""

import time

import _common as common
import _slide as slide
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="slide_classic_stock",
    title="Sprint-to-crouch Slide Classic Mode: a real Shift + W + C is a stock crouch",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.CLASSIC_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=180.0,
)


def run(ctx) -> None:
    with ctx.step("arrange"):
        ctx.send("ping")
        ctx.send("invuln 1")
        ctx.send("freeze_ai 1")
        time.sleep(0.5)

    with ctx.step("act_sprint_crouch"):
        result = slide.run_and_crouch(ctx, "sprint_crouch_classic")
        slide.check_no_slide(ctx, "classic", result)
