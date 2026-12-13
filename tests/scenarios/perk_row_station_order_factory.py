"""#384: all 15 perks bought back to front at the Der Riese Perk Station, by real clicks.

Every buy is checked in the probe's icon list: the whole row is re-packed into the fixed order (stock 4,
then Standard Perks in catalog order, then Apex Perks), 30u apart from x = 0, with no two icons on one
slot. A running count would put each new icon at the end of the row. The full 15-icon row is then
checked in the frame, slot by slot against an empty-row control. The test build's HUD census records
the host's live HUD elements and its peak through the buys (WaW sends a client at most 31).
"""

import time

import _common as common
import _perk_row as pr
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="perk_row_station_order_factory",
    title="Perk Station on Der Riese: 15 perks bought back to front re-pack into the fixed 15-slot row",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=600.0,
)

FUNDS = 200000
# Back to front: Apex Perks last-first, then Standard Perks, then the stock four.
BUY_ORDER = (
    *(("btn_apex_" + a, a) for a in reversed(pr.APEX)),
    *(("btn_perk_" + p, p) for p in reversed(pr.STANDARD)),
    *(("btn_perk_" + p, p) for p, _ in reversed(pr.STOCK)),
)
# Keep the pulsing light above the courtyard outside the row at both 4:3 and 16:9.
LOOK_UP = (*common.FACTORY_OPEN_FLOOR, 225, -75)
INTRO_TEXT_S = 12.0  # the location title overlaps the first slots after spawn


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        pr.require_row(ctx, "fresh_spawn", ())
        time.sleep(INTRO_TEXT_S)
        empty = pr.row_image(ctx, "empty", LOOK_UP)
        control = pr.row_image(ctx, "empty_again", LOOK_UP)
        pr.require_slots_stable(ctx, empty, control)

    owned: list[str] = []
    with ctx.step("buy_back_to_front"):
        # The agent cannot answer while a menu is open, so each buy closes the Station before the probe.
        for button, item in BUY_ORDER:
            common.open_station(ctx, "perks")
            event = common.click_item(ctx, "perks", button, item)
            ctx.require(f"bought_{item}", event.fields.get("status") == "ok", event.raw)
            common.close_station(ctx)
            owned.append(pr.key_for(item))
            pr.require_row(ctx, f"after_{item}", owned)

    with ctx.step("assert_full_row"):
        probe = pr.require_row(ctx, "full", owned)
        ctx.require("fifteen_icons", probe.get("icons") == str(pr.FULL_ROW), str(probe))
        full = pr.row_image(ctx, "full", LOOK_UP)
        pr.require_slots_drawn(ctx, "full", empty, full)
        pr.require_slots_drawn(ctx, "full_vs_control", control, full)
        ctx.capture("full_row_frame")
        census = pr.census(ctx, "full_row")
        peak = int(census.get("peak", "-1"))
        ctx.require("hud_census_live", int(census.get("elems", "0")) >= pr.FULL_ROW, str(census))
        ctx.require(f"hud_peak_at_most_{pr.HUD_BUDGET}", 0 < peak <= pr.HUD_BUDGET, str(census))
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
