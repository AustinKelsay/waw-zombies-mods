"""A long Use must open one Station panel, even after the 450 ms trigger cooldown."""

import time

import _common as common
from waw_harness.scenarios import Scenario


SCENARIO = Scenario(
    id="station_hold_factory",
    title="Hold Use through two cooldowns, dismiss, and reopen each Der Riese Station",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=240.0,
)


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=10000)

    for sid, spot in common.FACTORY_STATIONS.items():
        with ctx.step(sid):
            common.stand_at(ctx, spot)
            common.settle(ctx)
            ctx.refocus()
            for visit in ("first", "again"):
                key = f"{sid}_{visit}"
                start = ctx.tail.cursor()
                with ctx.input.hold("f"):
                    opened = ctx.wait_event("BZ_EVENT", "STATION_OPEN", since=start, timeout_s=4.0, station=sid)
                    ctx.require(key + "_ui", opened.fields.get("source") == "ui"
                                and opened.fields.get("menu") == spot.menu, opened.raw)
                    # Start the clock at the actual open, excluding the wait for a prompt.
                    time.sleep(1.25)
                    ctx.capture(key + "_held")
                    if visit == "first":
                        # Even after Escape, the spent press must not reopen the panel.
                        common.close_station(ctx)
                        time.sleep(0.65)
                if visit == "again":
                    common.close_station(ctx)
                time.sleep(0.15)  # allow the input loop to see the key-up
                hud = ctx.probe("hud")
                ctx.require(key + "_closed", hud.get("station_open") == "0", str(hud))
                ctx.tail.poll()
                events = [e.event_type for e in ctx.tail.events_since(start, "BZ_EVENT")
                          if e.event_type in ("STATION_OPEN", "STATION_CLOSE", "STATION_PURCHASE")]
                common.record(ctx, key + "_events", events)
                ctx.check(key + "_single_open", events == ["STATION_OPEN", "STATION_CLOSE"], str(events))
                ctx.check(key + "_no_debit", hud.get("score") == "10000", str(hud))
    ctx.require("no_script_errors", not ctx.tail.fatal_errors(0))
