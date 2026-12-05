"""Tesla self-shock at low health on Der Riese must not call the campaign cover warning.

The real co-op session hit the stock _gameskill -> _load non-boolean lookup most
often immediately after a Wunderwaffe self-shock. Equip a vulnerable host with
an upgraded stock Wunderwaffe, then fire real projectiles at the floor until
self-shock brings health below the cover-warning threshold.
"""

import time

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="tesla_cover_warning",
    title="Wunderwaffe self-shock at low health has no campaign cover-warning error",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS + (("g_gameskill", "1"),),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=120.0,
)


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=0, invuln=False)
        ctx.send("give_weapon tesla_gun_upgraded")
        common.stand_at(ctx, common.FACTORY_OPEN_FLOOR, 90)
        common.settle(ctx)
        ctx.require("tesla_held", ctx.probe("weapons").get("current") == "tesla_gun_upgraded")
        ctx.send("face 90 80")

    with ctx.step("act_self_shock"):
        # Do not use the agent's health setter: in WaW it also changes maxhealth.
        # Real self-shocks take a quarter of max health; the upgraded clip holds
        # enough shots to reach the low-health overlay without a reload.
        health = 100
        for _ in range(5):
            ctx.send("face 90 80")
            cursor = ctx.tail.cursor()
            ctx.refocus()
            with ctx.input.hold_button(1):
                time.sleep(0.2)
            shock = ctx.wait_event("BZ_EVENT", "ELEM_TESLA_SELF_GUARD", since=cursor,
                                   timeout_s=8.0, blocked="0", source="pvp_thread")
            health = int(shock.fields["health"])
            if 0 < health <= 20:
                break
            ctx.wait_trace(ctx.start_trace("origin", 24))  # past the 1s fire cooldown
        ctx.require("low_health_after_shock", 0 < health <= 20, shock.raw)
        ctx.wait_trace(ctx.start_trace("origin", 40))
        ctx.capture("after_self_shock")

    with ctx.step("assert_no_script_errors"):
        ctx.tail.poll()
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_runtime_errors", not errors, "; ".join(errors[:3]))
