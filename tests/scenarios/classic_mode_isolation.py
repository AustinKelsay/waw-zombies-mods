"""Classic Mode control (bz_enabled 0): zero Stations, zero custom HUD, zero side effects.

Same Der Riese ``+map`` spawn and the same real held F at the Perk Station spot as
``perk_station_first_buy``, but with Base Zombies off. Nothing may open, no ``BZ_EVENT``
may ever be emitted, the score stays at the stock 500, and no custom HUD element exists.
The test-only agent starts from the bootstrap seam here (it never runs in release).
"""

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="classic_mode_isolation",
    title="Classic Mode control: zero Stations, custom HUD, or BZ side effects on a real held F",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.CLASSIC_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
)

STOCK_START_POINTS = "500"


def run(ctx) -> None:
    with ctx.step("arrange"):
        ctx.send("ping")
        ctx.send("invuln 1")
        ctx.send("freeze_ai 1")
        hud = ctx.probe("hud")
        ctx.require("stock_start_points", hud.get("score") == STOCK_START_POINTS, hud.get("score", ""))
        for key, want in (("prompt", "none"), ("prompt_hud", "0"), ("station_open", "0"), ("icons", "0")):
            ctx.require(f"classic_{key}", hud.get(key) == want, f"{key}={hud.get(key)}")
        perks = ctx.probe("perks")
        ctx.require("classic_no_class", perks.get("class") == "none", perks.get("class", ""))
        world = ctx.probe("world")
        common.record(ctx, "world", world)
        common.stand_at(ctx, common.FACTORY_STATIONS["perks"])
        common.settle(ctx)
        ctx.capture("perk_station_spot_classic")

    with ctx.step("act_hold_use_at_station_spot"):
        cursor = ctx.tail.cursor()
        ctx.refocus()
        opened = ctx.input.hold_until(
            "f", lambda: (ctx.tail.poll(), ctx.tail.first_since(cursor, "BZ_EVENT", "STATION_OPEN"))[1], max_s=2.5
        )
        ctx.require("no_station_open", opened is None, opened.raw if opened else "")
        ctx.capture("after_hold_use_classic")

    with ctx.step("assert_zero_side_effects"):
        ctx.tail.poll()
        bz_events = ctx.tail.events_since(0, "BZ_EVENT")
        ctx.require("zero_bz_events", not bz_events, "; ".join(e.raw for e in bz_events[:5]))
        hud = ctx.probe("hud")
        ctx.require("score_untouched", hud.get("score") == STOCK_START_POINTS, hud.get("score", ""))
        ctx.require("still_no_station_hud", hud.get("prompt_hud") == "0" and hud.get("icons") == "0", str(hud))
        dvars = ctx.tail.dvar_snapshot()
        leaked = sorted(k for k in dvars if k.lower().startswith(("ui_bz_", "bz_station")))
        ctx.require("no_station_ui_dvars", not leaked, ", ".join(leaked))
        loaded = ctx.tail.events_since(0, "GAUNTLET_EVENT", "MOD_LOADED")
        ctx.require("mod_loaded_classic", bool(loaded) and loaded[-1].fields.get("gauntlet_enabled") == "0",
                    loaded[-1].raw if loaded else "no MOD_LOADED")
