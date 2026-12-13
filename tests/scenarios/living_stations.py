"""Measure and film purchase strokes on Nacht's installed Stations."""

import _common as common
import _elite_captures as views
import _matrix
from art_capture import game_ms, motion, wait_until_ms
from waw_harness.scenarios import Scenario


SCENARIO = Scenario(
    id="living_stations",
    title="Station gauges, slides and vise respond to paid menu clicks and return home",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=300.0,
)


def _sample(ctx, sid, home):
    fields = ctx.probe("station_motion")
    roll = float(fields[sid + "_roll"])
    # The engine can wrap the crank's negative resting angle around 360.
    swing = abs((roll - home + 180) % 360 - 180)
    travel = float(fields.get(sid + "_travel", 0))
    return int(fields["time"]), swing, travel, (int(fields[sid + "_lamp"]) + 180) % 360 - 180


def check_station_audio(ctx):
    """The engine can reject a WAV after the script has successfully played its alias."""
    ctx.tail.poll()
    failures = [line for line in ctx.tail.text.splitlines()
                if "bz_station" in line.lower() and "error:" in line.lower()]
    ctx.check("station_audio_loaded", not failures, " | ".join(failures[:3]))


def film_idle(ctx, spots):
    with ctx.step("idle_pilots"):
        common.stand_at(ctx, spots["perks"], pitch=26)
        angles = {sid: [] for sid in spots}
        motes = []
        with motion(ctx, "pilot_lamps", 60, stop_on_exit=True):
            start = game_ms(ctx)
            for offset in range(0, 8500, 500):
                wait_until_ms(ctx, start + offset)
                fields = ctx.probe("station_motion")
                motes.append((float(fields["dust"]), float(fields["far_dust"])))
                for sid, samples in angles.items():
                    # Unwrap the -22 to 90 degree arc across the engine's zero.
                    samples.append((int(fields[sid + "_lamp"]) + 180) % 360 - 180)
                    ctx.require(sid + "_resting", float(fields.get(sid + "_travel", 0)) < 0.1, str(fields))
        common.record(ctx, "dust_displacement", motes)
        for index, samples in enumerate(zip(*motes)):
            ctx.check(f"drift_{index}", max(samples) - min(samples) > 2.0, str(motes))
        common.record(ctx, "pilot_angles", angles)
        for sid, samples in angles.items():
            ctx.check(sid + "_light", max(samples) - min(samples) > 75, str(samples))


def run(ctx):
    spots = _matrix.NACHT.stations
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=50000, freeze=False)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=0, timeout_s=120)
        ctx.send("freeze_ai 1")

    film_idle(ctx, spots)
    with ctx.step("refused"):
        ctx.send("points 500")
        common.open_station(ctx, "perks", spots=spots, pitch=26)
        with motion(ctx, "refused", 30, stop_on_exit=True):
            event = common.click_item(ctx, "perks", "btn_perk_juggernog", "juggernog", spots=spots)
            common.close_station(ctx)
            common.expect_purchase(ctx, event, status="insufficient_points", cost=common.JUGGERNOG_COST, score_before=500)
            start, _, travel, lamp = _sample(ctx, "perks", 48)
            ctx.check("shutter_closed", lamp < -22 and travel < 0.1, f"{lamp=} {travel=}")
            wait_until_ms(ctx, start + 2800)
            ctx.check("shutter_reopens", _sample(ctx, "perks", 48)[3] > 30)
        ctx.send("points 50000")

    for sid, button, item, pitch, home, distance in (
        ("perks", "btn_perk_juggernog", "juggernog", 8, 48, 20.8),
        ("class", "btn_class_assassin", "assassin", 26, 62, 17.2),
        ("arsenal", "btn_companion_hire", "hire", 27, -16, 0),
    ):
        with ctx.step(sid):
            common.stand_at(ctx, spots[sid], pitch=pitch)
            wait_until_ms(ctx, game_ms(ctx) + 750)
            ctx.capture(sid + "_idle")
            common.open_station(ctx, sid, spots=spots, pitch=pitch)
            with motion(ctx, sid, 45, stop_on_exit=True):
                # Nacht applies perks directly, so the buyer dismisses all three menus.
                event = common.click_item(ctx, sid, button, item, spots=spots)
                common.close_station(ctx)
                ctx.require(sid + "_paid", event.fields.get("status") == "ok" and int(event.fields["cost"]) > 0,
                            event.raw)
                samples = [_sample(ctx, sid, home)]
                start = samples[0][0]
                ctx.capture(sid + "_stroke")
                for ms in (250, 550, 850, 1400, 2550):
                    wait_until_ms(ctx, start + ms)
                    samples.append(_sample(ctx, sid, home))
                common.record(ctx, sid + "_motion", samples)
                ctx.capture(sid + "_rest")
            ctx.check(sid + "_turns", max(angle for _, angle, _, _ in samples) > 50, str(samples))
            if distance:
                peak = max(travel for _, _, travel, _ in samples)
                ctx.check(sid + "_travels", distance * 0.65 < peak <= distance + 0.1, str(samples))
            # A small idle tick is allowed on the gauges, never on the crank.
            ctx.check(sid + "_lit", any(lamp >= 85 for _, _, _, lamp in samples[1:-1]), str(samples))
            _, angle, travel, _ = samples[-1]
            ctx.check(sid + "_home", angle <= (13.1 if distance else 0.1) and travel < 0.1, str(samples))

    with ctx.step("station_audio"):
        check_station_audio(ctx)


def room_scenario(short):
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"room_tone_{short}",
        title=f"Ambient machinery and dust on {plan.map_name}",
        map_name=plan.map_name,
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        # Loading art can pass the normal render probe before the intro goes black.
        render_timeout_s=0.0,
        timeout_s=540.0,
    )


def room_runner(short):
    def run_room(ctx):
        spots = _matrix.PLANS[short].stations
        with ctx.step("arrange"):
            common.arrange_solo(ctx, points=500, freeze=False)
            ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=120.0)
            # Freezing AI during the stock intro can stall the fade on Shi No Numa.
            lit = views.wait_lit(ctx, views.DARK_INTRO_LIT_TIMEOUT_S)
            ctx.require("visible_playfield", lit >= views.MIN_LUMA, str(lit))
            ctx.send("freeze_ai 1")
            common.stand_at(ctx, spots["perks"], pitch=26)
            # Aim for the next 17.5-second accent even when a long intro skips one.
            target = 24300
            now = game_ms(ctx)
            while target < now:
                target += 17500
            wait_until_ms(ctx, target)
            lit = views.view_luma(ctx)
            ctx.require("visible_cabinet", lit >= views.MIN_LUMA, str(lit))
        film_idle(ctx, spots)
        with ctx.step("station_audio"):
            check_station_audio(ctx)
    return run_room
