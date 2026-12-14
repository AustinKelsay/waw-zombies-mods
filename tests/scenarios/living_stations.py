"""Measure and film purchase strokes on Nacht's installed Stations."""

import math
import time

import _common as common
import _elite_captures as views
import _matrix
import _room_motion
from art_capture import game_ms, motion, wait_until_ms
from waw_harness import oracles
from waw_harness.client_log import fx_limit_lines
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


def sample_cycle(ctx, label, duration_ms):
    """Use the time on each probe, including when saving the still takes over a second."""
    deadline = time.monotonic() + 60
    rows = [ctx.probe("station_motion")]
    start = int(rows[0]["time"])
    captured = False
    while time.monotonic() < deadline:
        fields = ctx.probe("station_motion")
        rows.append(fields)
        elapsed = int(fields["time"]) - start
        if elapsed >= duration_ms:
            return rows
        # The video covers the opening stroke. Avoid a blocking PNG grab
        # until we have sampled the shortest slide and the press jaws.
        if not captured and elapsed >= 800:
            ctx.capture(label + "_open")
            captured = True
    ctx.fail(f"{label} did not reach {duration_ms} ms of movement")


def _sample(fields, sid, home):
    roll = float(fields[sid + "_roll"])
    # The engine can wrap the crank's negative resting angle around 360.
    swing = abs((roll - home + 180) % 360 - 180)
    travel = float(fields.get(sid + "_travel", 0))
    lamp = (int(fields[sid + "_lamp"]) + 180) % 360 - 180
    if sid == "class":
        cover = abs((int(fields["seal"]) + 180) % 360 - 180)
    else:
        cover = int(fields["sleeves" if sid == "perks" else "screen"]) / 10.0
    return int(fields["time"]), swing, travel, lamp, cover, int(fields["hint_alpha"])


def fitting_checks(sid, rows):
    """Check phase against a second part in the same server snapshot."""
    if sid == "perks":
        tap = [(int(r["tap"]) + 180) % 360 - 180 for r in rows]
        flow = [r["flow"] == "1" for r in rows]
        pour = [int(r["pour"]) for r in rows]
        return {
            "valve_opens": any(a >= 21 and on and 33 <= d <= 35 for a, on, d in zip(tap, flow, pour)),
            "valve_gates_stream": all((on and a > 0) or (not on and d == 0)
                                      for a, on, d in zip(tap, flow, pour)),
            "valve_closes": abs(tap[-1]) <= 1 and not flow[-1] and pour[-1] == 0,
        }
    if sid == "class":
        ruler = [float(r["class_travel"]) for r in rows]
        reader = [int(r["reader"]) / 10 for r in rows]
        diagonal = math.hypot(17.2, 7.142, 2.60)
        return {
            "reader_sweeps": 0.85 * diagonal < max(reader) <= diagonal + 0.1,
            "reader_on_ruler": all(abs(x - y * diagonal / 17.2) <= 0.11 for x, y in zip(reader, ruler)),
            "reader_returns": reader[-1] == 0,
        }
    till = [int(r["till"]) / 10 for r in rows]
    return {
        "drawer_opens": 3.6 <= max(till) <= 3.9,
        "drawer_with_shutter": any(x >= 3.6 and int(r["screen"]) >= 220 for x, r in zip(till, rows)),
        "drawer_closes": till[-1] == 0,
    }


def check_station_audio(ctx):
    """The engine can reject a WAV after the script has successfully played its alias."""
    ctx.tail.poll()
    failures = [line for line in ctx.tail.text.splitlines()
                if "bz_station" in line.lower() and "error:" in line.lower()]
    ctx.check("station_audio_loaded", not failures, " | ".join(failures[:3]))


def dust_roll_errors(fields):
    """On Nacht each idle roll follows the same easing as its crosswind."""
    errors = {}
    for key, rise, start, sweep in (("dust", 3.5, 0, 46), ("far_dust", 2.45, 147, -64)):
        progress = float(fields[key]) / math.hypot(3.8, rise)
        expected = start + sweep * progress
        actual = int(fields[key + "_roll"])
        errors[key] = abs((actual - expected + 180) % 360 - 180)
    return errors


def check_approach(ctx, sid, spot):
    """Turn away long enough to re-arm the shared lamp, then face the cabinet."""
    common.stand_at(ctx, spot.stand, yaw=(spot.yaw + 180) % 360)
    wait_until_ms(ctx, game_ms(ctx) + 2700)
    start = game_ms(ctx)
    common.stand_at(ctx, spot, pitch=26)
    rows = []
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        fields = ctx.probe("station_motion")
        elapsed = int(fields["time"]) - start
        lamp = (int(fields[sid + "_lamp"]) + 180) % 360 - 180
        rows.append((elapsed, lamp, int(fields["hint_alpha"]), float(fields.get(sid + "_travel", 0))))
        if elapsed >= 2350:
            break
    common.record(ctx, sid + "_approach", rows)
    ctx.check(sid + "_welcomes", any(350 <= t <= 1500 and a >= 89 and h == 100 for t, a, h, _ in rows), str(rows))
    ctx.check(sid + "_settles", any(t >= 1550 and a <= -13 for t, a, _, _ in rows), str(rows))
    ctx.check(sid + "_parked", all(d < 0.1 for _, _, _, d in rows), str(rows))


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

    with ctx.step("approach"):
        for sid, spot in spots.items():
            check_approach(ctx, sid, spot)
    film_idle(ctx, spots)
    with ctx.step("refused"):
        ctx.send("points 500")
        common.open_station(ctx, "perks", spots=spots, pitch=26)
        with motion(ctx, "refused", 30, stop_on_exit=True):
            event = common.click_item(ctx, "perks", "btn_perk_juggernog", "juggernog", spots=spots)
            common.close_station(ctx)
            common.expect_purchase(ctx, event, status="insufficient_points", cost=common.JUGGERNOG_COST, score_before=500)
            start, _, travel, lamp, sleeves, _ = _sample(ctx.probe("station_motion"), "perks", 48)
            ctx.check("shutter_closed", lamp < -22 and travel < 0.1 and sleeves < 0.1, f"{lamp=} {travel=}")
            wait_until_ms(ctx, start + 2800)
            reopened = _sample(ctx.probe("station_motion"), "perks", 48)
            ctx.check("shutter_reopens", reopened[3] > 30)
            ctx.check("declined_hint", reopened[5] == 100, str(reopened))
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
                rows = sample_cycle(ctx, sid, 2800)
                samples = [_sample(fields, sid, home) for fields in rows]
                common.record(ctx, sid + "_motion", samples)
                keys = {"perks": ("tap", "flow", "pour"), "class": ("reader",), "arsenal": ("till",)}[sid]
                fittings = [[int(r[key]) for key in ("time", *keys)] for r in rows]
                common.record(ctx, sid + "_fittings", fittings)
                for label, ok in fitting_checks(sid, rows).items():
                    ctx.check(label, ok, str(fittings))
                if sid == "perks":
                    # The two-second vent has ended. Both clouds should
                    # have resumed their original arc, even mid-drift.
                    errors = dust_roll_errors(rows[-1])
                    common.record(ctx, "dust_roll_error_degrees", errors)
                    ctx.check("dust_recovered", max(errors.values()) < 2, str(errors))
                ctx.capture(sid + "_rest")
            ctx.check(sid + "_turns", max(row[1] for row in samples) > 50, str(samples))
            if distance:
                peak = max(row[2] for row in samples)
                ctx.check(sid + "_travels", distance * 0.65 < peak <= distance + 0.1, str(samples))
            # A small idle tick is allowed on the gauges, never on the crank.
            ctx.check(sid + "_lit", any(row[3] >= 85 for row in samples[1:-1]), str(samples))
            excursion = {"perks": 12, "class": 180, "arsenal": 22.5}[sid]
            ctx.check(sid + "_opened", max(row[4] for row in samples) >= excursion * 0.90, str(samples))
            _, angle, travel, _, cover, opacity = samples[-1]
            ctx.check(sid + "_hint", any(34 <= row[5] <= 36 for row in samples) and opacity == 100, str(samples))
            ctx.check(sid + "_closed", cover < 0.1, str(samples))
            ctx.check(sid + "_home", angle <= (13.1 if distance else 0.1) and travel < 0.1, str(samples))

    with ctx.step("station_audio"):
        check_station_audio(ctx)


# The position for each view is on the playable floor. Aim from the
# measured eye point so the parapet and the sloped roof stay in frame.
ROOM_VIEWS = {
    "prototype": ("bz_room_fan", (-108, 286, 1), 157, 110),
    "asylum": ("bz_room_tube", (1144, 386, 65), 113, 95),
    "sumpf": ("bz_room_drops", (9968, 674, -527), 113, 0),
    "factory": ("bz_room_wheel", (-213, -96, 1), 203, 100),
}

# Positions of the installed backplates on the four stock maps, measured
# independently of the model pivot. A good animation on the wrong wall
# must not pass. Allow for the integer probe and the wall trace.
ROOM_BRACKETS = {
    "prototype": (-207, 297, 79),
    "asylum": (1131, 479, 148),
    "sumpf": (9957, 765, -471),
    "factory": (-306, -103, 30),
}


VENDING_BRACKETS = {
    "prototype": (-207, 283, 79),
    "asylum": (1145, 479, 148),
    "sumpf": ROOM_BRACKETS["sumpf"],
    "factory": (-306, -89, 30),
}


INDICATORS = {"prototype": "vane", "asylum": "contact", "sumpf": "crown", "factory": "band"}


def require_room_supply(ctx, short, powered):
    """Allow an in-flight room accent to finish before measuring the parked indicator."""
    deadline = time.monotonic() + 30
    expected = {"asylum": 21.8, "factory": 11.5}[short] if powered else 0
    while True:
        state = ctx.probe("station_motion")
        elapsed = int(state["time"]) - int(state["beat"])
        settled = not int(state["beat"]) or elapsed >= 3500
        matches = (state["mains"] == str(int(powered)) and abs(int(state["lift"]) - expected) <= 1)
        if (settled and matches) or time.monotonic() >= deadline:
            break
    key = "mains_on" if powered else "mains_off"
    common.record(ctx, key, {k: state[k] for k in ("time", "beat", "mains", "indicator", "lift")})
    ctx.require(key, settled and matches and state["indicator"] == "bz_room_" + INDICATORS[short], str(state))


def indicator_checks(short, values, powered):
    """The wall fitting must complete its own stroke and return to the correct power state."""
    final = values[-1][1]
    if short == "prototype":
        return {
            "damper_opens": any(500 <= t <= 1750 and x <= -55 for t, x in values),
            "damper_closes": abs(final) <= 1,
        }
    if short == "asylum":
        return {
            "contact_lifts": any(x >= 2 for _, x in values),
            "contact_falls": any(1150 <= t <= 2100 and x < 0.1 for t, x in values),
            "contact_seats": abs(final - (2.18 if powered else 0)) < 0.12,
        }
    if short == "factory":
        return {
            "band_rises": any(t <= 1300 and x >= 2.7 for t, x in values),
            "band_vents": any(1450 <= t <= 2000 and x <= 0.3 for t, x in values),
            "band_seats": abs(final - (1.15 if powered else 0)) < 0.12,
        }
    # The scripted falls and mover completions are on a 50 ms game clock.
    return {
        "splashes_at_impacts": all(any(lo <= t <= hi and x > 0.5 for t, x in values)
                                   for lo, hi in ((400, 850), (1250, 1750), (2250, 2850))),
        "funnel_clears": final == 0,
    }


def room_stand(short: str, roguelite: bool) -> tuple[int, int, int]:
    """Track the shifted bracket except at Verrückt, where Quick Revive blocks the lens."""
    stand = ROOM_VIEWS[short][1]
    if not roguelite or short == "asylum":
        return stand
    return tuple(a + b - c for a, b, c in zip(stand, VENDING_BRACKETS[short], ROOM_BRACKETS[short]))


def film_room(ctx, short, *, roguelite=False):
    model, _, yaw, peak = ROOM_VIEWS[short]
    bracket = VENDING_BRACKETS[short] if roguelite else ROOM_BRACKETS[short]
    stand = room_stand(short, roguelite)
    common.stand_at(ctx, stand, yaw=yaw, pitch=4, tolerance=4)
    wait_until_ms(ctx, game_ms(ctx) + 1000)
    ctx.capture("room_wide")
    fields = ctx.probe("station_motion")
    ctx.require("installed", fields.get("fixture") == model, str(fields))
    ctx.require("indicator_installed", fields.get("indicator") == "bz_room_" + INDICATORS[short], str(fields))
    if short == "factory":
        ctx.require("relief_probe", "cap" in fields and "relief_roll" in fields,
                    "Missing cap or gauge telemetry. Check the deployed test build. " + str(fields))
    wall = oracles.parse_vec(fields["bracket"])
    ctx.check("wall_position", math.dist(wall, bracket) <= 2.0, str(wall))
    eye = oracles.parse_vec(ctx.probe("players")["eye"])
    dx, dy, dz = (b - a for a, b in zip(eye, wall))
    yaw = round(math.degrees(math.atan2(dy, dx)))
    pitch = round(math.degrees(math.atan2(-dz, math.hypot(dx, dy))))
    ctx.send(f"face {yaw} {pitch}")
    wait_until_ms(ctx, game_ms(ctx) + 800)
    ctx.capture("fixture_rest")
    lit = views.view_luma(ctx)
    ctx.require("visible_fixture", lit >= views.MIN_LUMA, str(lit))
    common.record(ctx, "fixture", {"model": model, "wall": wall, "eye": eye, "angles": (yaw, pitch)})

    # The first accent follows init by 9 s. A slow intro can pass one or
    # more cycles, so follow the actual start time reported by the mover.
    start = int(fields["beat"])
    target = start + 15000 if start else 23800
    now = game_ms(ctx)
    while target < now:
        target += 17500
    wait_until_ms(ctx, target)
    samples = []
    pressure = []
    cap_lift = []
    indicators = []
    with motion(ctx, "fixture", 90, stop_on_exit=True):
        initial = ctx.probe("station_motion")
        beat = int(initial["beat"])
        while True:
            state = ctx.probe("station_motion")
            elapsed = int(state["time"]) - int(state["beat"])
            if int(state["beat"]) != beat:
                roll = (int(state["fixture_roll"]) + 180) % 360 - 180
                samples.append((elapsed, roll, int(state["fall"]) / 10.0))
                value = (int(state["vane"]) + 180) % 360 - 180 if short == "prototype" else int(state["lift"]) / 10
                indicators.append((elapsed, value))
                if short == "factory":
                    pressure.append((elapsed, (int(state["relief_roll"]) + 180) % 360 - 180))
                    cap_lift.append((elapsed, int(state["cap"]) / 10.0))
                if elapsed >= 3400:
                    break
            if int(state["time"]) - int(initial["time"]) >= 23000:
                ctx.fail(f"No complete room accent within 23 game seconds: {state}")
    common.record(ctx, "room_motion", samples)
    common.record(ctx, "indicator_motion", indicators)
    for name, passed in indicator_checks(short, indicators, state["mains"] == "1").items():
        ctx.check(name, passed, str(indicators))
    frames = _room_motion.read_clip(ctx.evidence.frames_dir / "fixture.mp4")
    changes = _room_motion.measure(short, frames)
    common.record(ctx, "fixture_pixels", changes)
    for name, passed in _room_motion.visible(short, changes).items():
        ctx.check(name, passed, str(changes))
    if short == "sumpf":
        # Three distinct falls with a reset inside the outlet between them.
        drops = []
        falling = False
        for _, _, distance in samples:
            if distance > 0:
                if not falling:
                    drops.append(0)
                drops[-1] = max(drops[-1], distance)
            falling = distance > 0
        ctx.check("three_drops", len(drops) == 3 and min(drops) >= 4.0, str(drops))
        ctx.check("drop_returns", samples[-1][2] == 0, str(samples))
    else:
        ctx.check("turn", max(abs(row[1]) for row in samples) > peak, str(samples))
        if short == "prototype":
            # Unwrap the angles. A rocking blade can hit the same peak
            # as a running fan without actually completing a revolution.
            travel = sum((b[1] - a[1] + 180) % 360 - 180 for a, b in zip(samples, samples[1:]))
            ctx.check("fan_two_turns", 675 <= travel < 810, str(travel))
        else:
            ctx.check("return_home", abs(samples[-1][1]) <= 1, str(samples))
        if short == "factory":
            ctx.check("wheel_overshoot", min(row[1] for row in samples) <= -4, str(samples))
            common.record(ctx, "relief_degrees", pressure)
            ctx.check("pressure_peaks", any(roll <= -96 and ms <= 1250 for ms, roll in pressure), str(pressure))
            ctx.check("pressure_drops", any(roll >= 35 and 1350 <= ms <= 2050 for ms, roll in pressure), str(pressure))
            ctx.check("pressure_resets", abs(pressure[-1][1] + 44) <= 1, str(pressure))
            common.record(ctx, "relief_lift", cap_lift)
            ctx.check("cap_opens", any(lift >= 4.0 and 1300 <= ms <= 1800 for ms, lift in cap_lift), str(cap_lift))
            ctx.check("cap_closes", cap_lift[-1][1] == 0, str(cap_lift))
        elif short == "asylum":
            dim = [roll for ms, roll, _ in samples if 1200 <= ms <= 2050]
            ctx.check("lamp_stays_dim", len(dim) >= 2 and min(dim) > 110, str(dim))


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


def require_lit_room(ctx):
    # Freezing AI during the stock intro can stall the fade on Shi No Numa.
    ctx.refocus()
    start = game_ms(ctx)
    lit = views.wait_lit(ctx, views.DARK_INTRO_LIT_TIMEOUT_S)
    intro = {"start_ms": start, "end_ms": game_ms(ctx), "luma": round(lit, 2)}
    common.record(ctx, "intro", intro)
    ctx.require("visible_playfield", lit >= views.MIN_LUMA, str(intro))


def room_runner(short):
    def run_room(ctx):
        spots = _matrix.PLANS[short].stations
        with ctx.step("arrange"):
            common.arrange_solo(ctx, points=500, freeze=False)
            ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=120.0)
            require_lit_room(ctx)
            ctx.send("freeze_ai 1")
        with ctx.step("room_view"):
            film_room(ctx, short)
        film_idle(ctx, spots)
        with ctx.step("station_audio"):
            check_station_audio(ctx)
            ctx.check("fx_headroom", not fx_limit_lines(ctx.tail.slice(ctx.tail.map_cursor())))
    return run_room
