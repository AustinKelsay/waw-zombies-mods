"""Enhanced Squad Station sells Companions only: no weapon rows, and a real Companion hire.

Arrange: invulnerable host, AI pinned, 20000 points. Act: real F at the Squad Station (the old Arsenal
kiosk), photograph the open menu, click Hire. Assert: the built menu has Companion and gated Requisition buttons
and Close (no melee, special-primary, PaP or Portal Grenade rows), the menu opens as
``bz_station_arsenal`` from a real Use, and the hire debits 5000 with ``source=ui``.
"""

import time

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="squad_station_menu",
    title="Squad Station: Companion-only menu by real F, no weapon rows, real Companion hire",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=180.0,
)

MENU = "bz_station_arsenal"
SQUAD_BUTTONS = {"btn_companion_hire", "btn_companion_upgrade_1", "btn_companion_upgrade_2",
                 "btn_companion_upgrade_3", "btn_arsenal_close",
                 "btn_req_supply_drop", "btn_req_adrenaline", "btn_req_apex_insurance"}
HIRE_COST = 5000


def run(ctx) -> None:
    with ctx.step("built_menu_has_no_weapon_rows"):
        items = set(ctx.menu_rects["menus"][MENU]["items"])
        buttons = {name for name in items if name.startswith("btn_")}
        common.record(ctx, "squad_buttons", sorted(buttons))
        ctx.require("expected_squad_buttons", buttons == SQUAD_BUTTONS, str(sorted(buttons)))
        retired = [name for name in items if name.startswith(("btn_gear_", "btn_elem_", "btn_pap_"))]
        ctx.require("no_weapon_rows", not retired, str(retired))

    with ctx.step("open_by_real_use"):
        common.arrange_solo(ctx, points=20000)
        common.open_station(ctx, "arsenal")
        time.sleep(0.6)
        ctx.capture("squad_station_open")

    with ctx.step("hire_by_real_click"):
        event = common.click_item(ctx, "arsenal", "btn_companion_hire", "hire")
        common.close_station(ctx)
        ctx.require("hire_category", event.fields.get("category") == "companion", event.raw)
        common.expect_purchase(ctx, event, status="ok", cost=HIRE_COST, score_before=20000)
        companions = ctx.probe("companions")
        common.record(ctx, "companions", companions)
