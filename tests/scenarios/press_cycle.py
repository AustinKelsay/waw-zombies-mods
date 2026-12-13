"""Film the moving bands on Nacht's actual Pack-a-Punch Station after a real menu purchase."""

import time

import _common as common
import _matrix
from art_capture import equip, game_ms, motion, wait_until_ms
from living_stations import check_station_audio
from waw_harness.scenarios import Scenario


SCENARIO = Scenario(
    id="press_cycle",
    title="Pack-a-Punch press turns after a paid upgrade on Nacht",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=240.0,
)


def run(ctx):
    spots = _matrix.PLANS["prototype"].stations
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=50000, freeze=False)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=0, timeout_s=120)
        ctx.send("freeze_ai 1")
        equip(ctx, "bz_acid_sprayer")
        common.stand_at(ctx, spots["pap"], pitch=35)
        wait_until_ms(ctx, game_ms(ctx) + 900)
        ctx.capture("idle")
    with ctx.step("press_cycle"):
        common.open_station(ctx, "pap", spots=spots, pitch=35)
        with motion(ctx, "press_cycle", 45, stop_on_exit=True):
            event = common.click_item(ctx, "pap", "btn_pap_single", "single_pap", spots=spots)
            ctx.require("press_paid", event.fields.get("status") == "ok", event.raw)
            # Stay on the menu long enough to expose a cycle hidden behind it.
            # The input bridge cannot answer clock queries while the menu owns focus.
            time.sleep(3.5)
            common.close_station(ctx)
            start = game_ms(ctx)
            travel = []
            for ms in (250, 650, 1050, 1450, 1950, 2350, 3250):
                # A slow capture can outlast the next target. Label the actual sample time.
                wait_until_ms(ctx, start + ms)
                elapsed = game_ms(ctx) - start
                travel.append(float(ctx.probe("station_motion")["pap_travel"]))
                ctx.capture(f"press_{elapsed}")
            ctx.check("sight_band_rises", 7.5 < max(travel) <= 10.1, str(travel))
            ctx.check("sight_band_returns", travel[-1] < 0.1, str(travel))
        check_station_audio(ctx)
