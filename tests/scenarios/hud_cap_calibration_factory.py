"""#384: calibrate the HUD census against the engine's real per-client cap, on screen.

Enhanced Mode on Der Riese, nothing bought. ``hud_fill 30`` adds 30 all-client number elements in a grid;
WaW sends a client at most 31 elements, so the cells drawn are the free slots: 31 minus every element the
client is already sent, counted or not. The census count before the fill is compared with that, so the
uncounted remainder (elements made by stock scripts the build does not stage) is measured, not guessed.
"""

import time

import _common as common
import _perk_row as pr
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="hud_cap_calibration_factory",
    title="Der Riese, nothing bought: a 30-cell fill shows how many of the 31 HUD slots are free",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=240.0,
)

INTRO_TEXT_S = 15.0  # the location title's elements are gone by then


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=500)
        time.sleep(INTRO_TEXT_S)

    with ctx.step("fill"):
        result = pr.measure_free_slots(ctx, "calibration")
        ctx.require("some_cells_drawn", result["cells_drawn"] > 0, str(result))
        ctx.require("cap_limits_the_fill", result["cells_drawn"] < pr.FILL, str(result))
        ctx.require("census_counts_every_sent_element", result["uncounted"] == 0, str(result))
