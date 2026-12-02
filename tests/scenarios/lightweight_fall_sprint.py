"""Lightweight Tier I: no fall damage from a real drop, and a longer held sprint (ADR-0009).

Arrange: vulnerable host (invulnerability off), AI pinned, 20000 points, on the open courtyard floor.
Control (no perk): a real fall from 220u over the floor costs health, and a held sprint (real Shift + W)
lasts the stock 4 s.
Act: buy Lightweight (Tier I only) at the Perk Station with a real click.
Assert: the same fall costs no health, and the same held sprint runs longer (more fast ticks).
Sprint is counted from the agent's origin trace ``speed_prof`` (0.5 s slices at sprint speed).
"""

import _common as common
import _lightweight as lightweight
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="lightweight_fall_sprint",
    title="Lightweight Tier I: a real drop costs no health and a held sprint lasts longer",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=240.0,
)

FUNDS = 20000
SPOT = common.FACTORY_OPEN_FLOOR
FACE_YAW = 90


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS, invuln=False)

    with ctx.step("control_fall_and_sprint"):
        control_fall = lightweight.drop_damage(ctx, SPOT, FACE_YAW, "control_fall")
        ctx.require("control_survived", control_fall["alive"] == "1", str(control_fall))
        ctx.require("control_fall_costs_health", control_fall["after"] < control_fall["before"], str(control_fall))
        control_sprint = lightweight.held_sprint_fast_ticks(ctx, SPOT, FACE_YAW, label="control_sprint")
        ctx.require("control_sprint_is_stock_length",
                    control_sprint["sprint_slices"] <= lightweight.SPRINT_SLICES_CONTROL_MAX, str(control_sprint))

    with ctx.step("act_buy_lightweight_t1"):
        common.buy_from_station(ctx, "perks", "btn_perk_lightweight", "lightweight",
                                cost=common.LIGHTWEIGHT_COST, score_before=FUNDS)
        perks = ctx.probe("perks")
        ctx.require("tier_one_only", "lightweight" in perks.get("t1", "").split(",")
                    and "lightweight" not in perks.get("t2", "").split(","), str(perks))

    with ctx.step("assert_no_fall_damage"):
        fall = lightweight.drop_damage(ctx, SPOT, FACE_YAW, "lightweight_fall")
        ctx.require("lightweight_fall_costs_nothing", fall["after"] == fall["before"] and fall["alive"] == "1", str(fall))

    with ctx.step("assert_longer_sprint"):
        sprint = lightweight.held_sprint_fast_ticks(ctx, SPOT, FACE_YAW, label="lightweight_sprint")
        ctx.require("lightweight_sprint_is_longer", sprint["sprint_slices"] >= lightweight.SPRINT_SLICES_MIN
                    and sprint["sprint_slices"] >= control_sprint["sprint_slices"] + lightweight.SPRINT_SLICES_GAIN,
                    f"control {control_sprint['sprint_slices']} vs {sprint['sprint_slices']} slices")
