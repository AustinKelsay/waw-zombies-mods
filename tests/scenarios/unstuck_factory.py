"""Use the real recovery gesture on Der Riese. Check cancellation and destination."""
import time

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="unstuck_factory", title="Look up and hold Use to retrace to clear floor",
    map_name="nazi_zombie_factory", tiers=("nightly",), fresh_boot=True,
    dvars=common.ENHANCED_DVARS, launch_cmd="+map", timeout_s=180,
)


def run(ctx):
    with ctx.step("record floor and interrupt a short hold"):
        common.arrange_solo(ctx, points=500)
        x, y, z = common.FACTORY_OPEN_FLOOR
        common.stand_at(ctx, (x, y, z), 90)
        time.sleep(1)
        common.stand_at(ctx, (x, y + 96, z), 90, pitch=-80)
        cursor = ctx.tail.cursor()
        ctx.refocus()
        ctx.input.press("f", 0.7)
        time.sleep(0.6)
        ctx.tail.poll()
        ctx.require("short_hold_cancels", not ctx.tail.events_since(cursor, "BZ_EVENT", "UNSTUCK"), "")
    with ctx.step("hold until recovery"):
        ctx.input.hold_until("f", lambda: (ctx.tail.poll(), ctx.tail.first_since(
            cursor, "BZ_EVENT", "UNSTUCK"))[1], max_s=7)
        ctx.wait_event("BZ_EVENT", "UNSTUCK", since=cursor, timeout_s=2)
        pos = ctx.probe("players")["origin"].split(",")
        ctx.require("previous_floor", abs(float(pos[0])-x) < 4 and abs(float(pos[1])-y) < 4, str(pos))
        ctx.require("balance", ctx.probe("hud")["score"] == "500", "")
        ctx.capture("recovered")
        time.sleep(0.6)
        common.stand_at(ctx, (x, y + 96, z), 90, pitch=-80)
        ctx.refocus()
        ctx.input.press("f", 3.6)
        ctx.tail.poll()
        ctx.require("cooldown", len(ctx.tail.events_since(cursor, "BZ_EVENT", "UNSTUCK")) == 1, "")
