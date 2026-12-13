"""Collect Bonus Points inside an open Perk Station. Buy without reopening."""

import _common as common
import _matrix
from waw_harness import capture, menu_rects
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="station_balance_prototype",
    title="A team payout makes the open Lightweight offer affordable",
    map_name="nazi_zombie_prototype",
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    tiers=("nightly",),
    timeout_s=180.0,
)
READY = {"ui_bz_score": "POINTS: 2999", "ui_bz_perk_lightweight": "BUY 2500",
         "ui_bz_perk_lightweight_state": "1"}


def price_region(ctx):
    # Just the action text on the right of the first Lightweight row.
    size = ctx.window.client_size
    left, top = menu_rects.virtual_to_screen(157, 316, client_size=size)
    right, bottom = menu_rects.virtual_to_screen(247, 331, client_size=size)
    return round(left), round(top), round(right) - round(left), round(bottom) - round(top)


def run(ctx):
    spots = _matrix.NACHT.stations
    with ctx.step("one_point_short"):
        common.arrange_solo(ctx, points=2499)
        ctx.send("drop_bonus_points 0 on_open")
        opened = common.open_station(ctx, "perks", spots=spots)
        ctx.require("started_short", opened.fields.get("score") == "2499", opened.raw)
        opened_frame = ctx.capture("opened")
        region = price_region(ctx)
        before = capture.crop(capture.read_png(opened_frame.path), region)

    with ctx.step("collect_with_menu_open"):
        paid = ctx.wait_event("BZ_EVENT", "POWERUP", since=opened.offset, id="bonus_points", amount="500")
        common.record(ctx, "payout", paid.raw)

        def refreshed(tail):
            return all(tail.dvar_history(k, opened.offset)[-1:] == [v] for k, v in READY.items())

        ready = ctx.tail.wait_until(refreshed, 5.0, alive=ctx.session.alive)
        observed = {k: ctx.tail.dvar_history(k, opened.offset) for k in READY}
        common.record(ctx, "labels", observed)
        ctx.require("header_price_and_focus_updated", bool(ready), str(observed))
        x, y, w, h = region
        x0, y0 = ctx.window.client_origin
        ctx.wait_region_change((x0 + x, y0 + y, w, h), before, min_changed=.12, timeout_s=5)
        after = capture.crop(capture.read_png(ctx.capture("after_payout").path), region)
        changed = capture.region_diff(before, after, threshold=40).changed_fraction
        common.record(ctx, "price_change", changed)
        ctx.require("new_price_rendered", changed >= .12, str(changed))
        ctx.tail.poll()
        ctx.require("still_open", not ctx.tail.first_since(opened.offset, "BZ_EVENT", "STATION_CLOSE"))

    with ctx.step("pay_once"):
        event = common.click_item(ctx, "perks", "btn_perk_lightweight", "lightweight", spots=spots)
        ctx.capture("purchased")
        common.close_station(ctx)
        common.expect_purchase(ctx, event, status="ok", cost=2500, score_before=2999)
        ctx.tail.poll()
        events = [e.event_type for e in ctx.tail.events_since(opened.offset, "BZ_EVENT")
                  if e.event_type in ("STATION_OPEN", "STATION_PURCHASE", "STATION_CLOSE")]
        ctx.require("single_visit", events == ["STATION_OPEN", "STATION_PURCHASE", "STATION_CLOSE"], str(events))
        ctx.require("no_script_errors", not ctx.tail.fatal_errors(0))
