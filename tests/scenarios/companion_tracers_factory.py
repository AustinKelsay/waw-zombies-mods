"""Side-on captures of the MG42 Companion firing in the Der Riese courtyard."""

import math
import time

import _common as common
import _companion_tiers as tiers
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="companion_tracers_factory",
    title="Companion tracer origin on Der Riese",
    map_name="nazi_zombie_factory",
    dvars=common.ENHANCED_DVARS + (("bz_test_companion_fire_log", "1"),),
    fresh_boot=True,
    timeout_s=120.0,
)


def run(ctx) -> None:
    with ctx.step("hire_and_upgrade"):
        common.arrange_solo(ctx, points=tiers.FUNDS)
        for item, price in (("hire", 5000), ("upgrade_1", 3000), ("upgrade_1", 5000)):
            tiers._buy(ctx, item, price, common.FACTORY_STATIONS)

    with ctx.step("capture_barrel"):
        x, y, z = common.FACTORY_OPEN_FLOOR
        camera = x + 100, y - 12, z
        yaw = round(math.degrees(math.atan2(48, -100)))
        ctx.send("show_tracers")
        ctx.send(f"teleport {' '.join(map(str, camera))} {yaw} 6")
        time.sleep(0.5)
        ctx.send(f"stage_companion 0 {x} {y} {z} fire")
        ctx.capture("factory_barrel_control")
        cursor = ctx.tail.cursor()
        tiers._place(ctx, (x, y + 200, z))
        fire = ctx.wait_event("BZ_EVENT", "COMPANION_FIRE", since=cursor, timeout_s=10.0,
                              held="zombie_mg42", muzzle="tag_flash")
        common.record(ctx, "muzzle", fire.fields)
        ctx.capture_burst("factory_barrel", 32, 0.08)
