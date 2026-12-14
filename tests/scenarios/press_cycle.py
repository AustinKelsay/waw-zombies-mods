"""Film the moving bands on Nacht's actual Pack-a-Punch Station after a real menu purchase."""

import time

import _common as common
import _matrix
from art_capture import equip, game_ms, motion, wait_until_ms
from living_stations import check_station_audio, sample_cycle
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


def roller_checks(turns):
    """Ignore whole revolutions. A slow still can skip more than half a turn."""
    def wrap(angle):
        return (angle + 180) % 360 - 180

    upper = [wrap(a) for a, _ in turns]
    return {
        "rollers_sweep": any(30 < a < 150 for a in upper) and any(-150 < a < -30 for a in upper),
        "rollers_opposed": all(abs(wrap(a + b)) <= 2 for a, b in turns),
        "rollers_brake": all(abs(wrap(a)) <= 1 for a in turns[-1]),
    }


def drive_checks(turns, wheel):
    """The wheel turns three times for two upper roller turns, in reverse."""
    def wrap(angle):
        return (angle + 180) % 360 - 180

    return {
        "flywheel_spins": any(abs(wrap(w)) > 80 for w in wheel),
        # The probe truncates both angles to whole degrees.
        "flywheel_gearing": all(abs(wrap(2 * w + 3 * a)) <= 5 for (a, _), w in zip(turns, wheel, strict=True)),
        "flywheel_brakes": abs(wrap(wheel[-1])) <= 1,
    }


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
            rows = sample_cycle(ctx, "press", 3250)
            travel = [float(row["pap_travel"]) for row in rows]
            jaw_gap = [int(row["jaw_gap"]) / 10.0 for row in rows]
            turns = [(int(row["upper"]), int(row["lower"])) for row in rows]
            wheel = [int(row["wheel"]) for row in rows]
            opacity = [int(row["hint_alpha"]) for row in rows]
            ctx.capture("press_rest")
            common.record(ctx, "sample_ms", [int(row["time"]) for row in rows])
            common.record(ctx, "sight_band", travel)
            common.record(ctx, "guard_gap", jaw_gap)
            common.record(ctx, "roller_degrees", turns)
            common.record(ctx, "wheel_degrees", wheel)
            common.record(ctx, "hint_opacity", opacity)
            for label, ok in roller_checks(turns).items():
                ctx.check(label, ok, str(turns))
            for label, ok in drive_checks(turns, wheel).items():
                ctx.check(label, ok, str(list(zip(turns, wheel))))
            ctx.check("press_hint", any(34 <= a <= 36 for a in opacity) and opacity[-1] == 100, str(opacity))
            ctx.check("guards_close", 6.6 <= min(jaw_gap) <= 8.0, str(jaw_gap))
            ctx.check("guards_retract", abs(jaw_gap[-1] - 28.4) <= 0.2, str(jaw_gap))
            ctx.check("sight_band_rises", 7.5 < max(travel) <= 10.1, str(travel))
            ctx.check("sight_band_returns", travel[-1] < 0.1, str(travel))
        check_station_audio(ctx)
