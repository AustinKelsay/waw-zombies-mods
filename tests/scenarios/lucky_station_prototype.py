"""Apex Lucky at the Perk Station on nazi_zombie_prototype (#306)."""

import _common as common
import _lucky
import _matrix
from waw_harness.scenarios import Scenario

PLAN = _matrix.PLANS["prototype"]
SCENARIO = Scenario(
    id="lucky_station_prototype",
    title=f"Perk Station on {PLAN.map_name}: Apex Lucky 10,000 by real click",
    map_name=PLAN.map_name,
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=180.0,
    render_timeout_s=None,
)


def run(ctx) -> None:
    _lucky.station_run(ctx, PLAN)
