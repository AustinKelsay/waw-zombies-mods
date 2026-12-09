"""Offline contract for the Station approach controller (#252 take 4 stall).

Guidance comes only from the rendered static facade (bounds and relative height) and the bot's
own last-seen side. No station coordinates and no pixel aiming. The take 4 fixture is the
rendered reading timeline and the bot's own inputs from the 99 s station window.
"""

import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_station as station

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_station" / "take4_station_window.json"
WIDTH = 1280


def take4():
    data = json.loads(FIXTURE.read_text())
    return data


def reading_of(entry):
    """A rendered reading as the scenario hands it to the controller: None unless the cue passes."""
    bounds = entry.get("bounds")
    if not bounds:
        return None
    center = (bounds[0] + bounds[2]) / 2 / WIDTH
    return {"center": center, "relative_height": entry["relative_height"]}


def legacy_decision(reading):
    """The take 4 rule, verbatim in effect: a lost cue always turns right, centring is a band check."""
    if reading is None:
        return ("turn", "reacquire_right")
    center, height = reading["center"], reading["relative_height"]
    if not .43 <= center <= .57:
        return ("turn", "reacquire" if center < .43 else "reacquire_right")
    if height < .42:
        return ("forward", .18)
    return ("use", None)


class LegacyReproductionTests(unittest.TestCase):
    def test_take4_readings_reproduce_the_right_turn_on_every_dropout(self):
        entries = take4()["readings"]
        decisions = [legacy_decision(reading_of(e)) for e in entries]
        dropouts = [e for e in entries if reading_of(e) is None]
        # Take 4 had 514 no-facade readings and dispatched 576 right-turn packets during them; the rule turns on each dropout.
        self.assertEqual(len(dropouts), 514)
        self.assertEqual(sum(1 for e, d in zip(entries, decisions) if reading_of(e) is None and d == ("turn", "reacquire_right")), 514)

    def test_the_legacy_rule_never_reaches_the_use_gate_on_take4(self):
        entries = take4()["readings"]
        decisions = [legacy_decision(reading_of(e)) for e in entries]
        self.assertFalse(any(d[0] == "use" for d in decisions))
        self.assertLess(max(reading_of(e)["relative_height"] for e in entries if reading_of(e)), .42)


class CoastingTests(unittest.TestCase):
    def test_a_single_dropout_holds_position_instead_of_turning(self):
        entries = take4()["readings"]
        controller = station.StationApproach()
        last_seen = None
        short_dropouts, new_bursts = [], 0
        for entry in entries:
            reading = reading_of(entry)
            before = controller.busy_until
            decision = controller.step(entry["at"], reading)
            started_turn = controller.busy_until != before and decision[0] == "turn"
            if reading is not None:
                last_seen = entry["at"]
                continue
            # Inside the coast window a dropout must hold the view: no new turn may start on it.
            if last_seen is not None and entry["at"] - last_seen <= station.COAST_S:
                short_dropouts.append(decision)
                new_bursts += int(started_turn)
        self.assertTrue(short_dropouts, "take 4 has short dropouts to coast through")
        self.assertEqual(new_bursts, 0, "a dropout started a turn")
        self.assertTrue(all(d[0] in ("hold", "turn") for d in short_dropouts), short_dropouts[:5])

    def test_a_lost_facade_turns_back_toward_the_side_it_was_last_seen(self):
        left = station.StationApproach()
        left.step(0.0, {"center": .40, "relative_height": .2})
        self.assertEqual(left.step(1.0, None), ("turn", "reacquire"))  # facade slid off the left edge: turn left
        right = station.StationApproach()
        right.step(0.0, {"center": .62, "relative_height": .2})
        self.assertEqual(right.step(1.0, None), ("turn", "reacquire_right"))

    def test_a_dropout_inside_the_coast_window_is_only_a_hold(self):
        controller = station.StationApproach()
        controller.step(0.0, {"center": .50, "relative_height": .2})
        self.assertEqual(controller.step(station.COAST_S / 2, None), ("hold", None))


class SettleTests(unittest.TestCase):
    """Frames lag the bot's own input by about 0.4 s (#252, _common.py:113). Take 5 turned on every
    reading and oscillated (centre 0.60 -> 0.12 -> 0.70 -> 0.07 in 40 s), so no command is repeated
    until a reading captured after its effect has arrived."""

    def test_a_command_is_not_repeated_until_a_reading_shows_its_effect(self):
        controller = station.StationApproach()
        self.assertEqual(controller.step(0.0, {"center": .30, "relative_height": .2, "captured": -.1}),
                         ("turn", "reacquire"))
        # The burst keeps turning for its duration (0.8 s), whatever the readings say.
        self.assertEqual(controller.step(.2, {"center": .30, "relative_height": .2, "captured": .05}),
                         ("turn", "reacquire"))
        # After the burst, readings captured before its effect has shown are stale: no new command.
        self.assertEqual(controller.step(.9, {"center": .30, "relative_height": .2, "captured": .2}),
                         ("hold", None))
        self.assertEqual(controller.step(1.1, {"center": .30, "relative_height": .2, "captured": .7}),
                         ("hold", None))
        self.assertEqual(controller.step(1.5, {"center": .30, "relative_height": .2, "captured": 1.4}),
                         ("turn", "reacquire"))

    def test_the_settle_window_is_at_least_the_documented_frame_lag(self):
        self.assertGreaterEqual(station.LAG_S, .4)


class DecisionTests(unittest.TestCase):
    def test_off_band_turns_toward_the_facade(self):
        controller = station.StationApproach()
        self.assertEqual(controller.step(0.0, {"center": .30, "relative_height": .2}), ("turn", "reacquire"))
        # After the committed burst ends (0.8 s), an off-band reading on the other side turns the other way.
        self.assertEqual(controller.step(0.9, {"center": .70, "relative_height": .2}), ("turn", "reacquire_right"))

    def test_centred_and_short_of_the_gate_keeps_walking_forward(self):
        controller = station.StationApproach()
        for i in range(10):
            self.assertEqual(controller.step(i * .2, {"center": .50, "relative_height": .25}),
                             ("forward", station.PIECE_S))

    def test_the_gate_dispatches_use_only_when_centred_and_close(self):
        controller = station.StationApproach()
        self.assertEqual(controller.step(0.0, {"center": .50, "relative_height": .42}), ("use", None))
        self.assertEqual(controller.step(0.1, {"center": .50, "relative_height": .41}), ("forward", station.PIECE_S))

    def test_the_gate_and_band_constants_are_unchanged(self):
        self.assertEqual((station.CENTER_LOW, station.CENTER_HIGH, station.HEIGHT_GATE), (.43, .57, .42))


class ClosedLoopTests(unittest.TestCase):
    """Kinematic facade model calibrated to take 4: centre 0.33 and height 0.14 at the start,
    with the observed alternating detection dropouts. Two rules are run through the same model."""

    TURN_DEG = .9        # one centring turn per 100 ms reading (take 4 ramp, 8-10 counts at 0.11 deg)
    SPEED = 190.0        # g_speed from the take dvars, units/s for a forward hold
    K = 144.0            # relative height * distance: 0.144 at 1000 units
    HALF_FOV = 32.5      # half of the 65 degree horizontal field of view

    LAG = .4             # frames show the state this long after it was commanded (#252 frame lag)

    def simulate(self, decide, *, budget_s=22.0):
        x, y = -1000.0, 0.0
        yaw = math.degrees(math.atan2(0.0, 1.0)) + 12.2
        t, tick = 0.0, 0
        last = None
        history = []  # (time, x, y, yaw) of the true pose, read back through the frame lag
        while t < budget_s:
            history.append((t, x, y, yaw))
            seen = [h for h in history if h[0] <= t - self.LAG]
            if not seen:
                seen_pose = (t, x, y, yaw)
            else:
                seen_pose = seen[-1]
            _, sx, sy, syaw = seen_pose
            theta = math.degrees(math.atan2(-sy, -sx)) - syaw
            theta = (theta + 180) % 360 - 180
            dist = math.hypot(sx, sy)
            visible = abs(theta) < self.HALF_FOV and tick % 2 == 0  # take 4: every other reading dropped out
            tick += 1
            reading = None
            if visible:
                center = 0.5 + math.tan(math.radians(theta)) / (2 * math.tan(math.radians(self.HALF_FOV)))
                reading = {"center": center, "relative_height": self.K / dist, "captured": t - self.LAG}
            decision = decide(t, reading)
            last = decision
            if decision[0] == "use":
                return {"outcome": "use", "t": t, "distance": dist}
            if decision[0] == "turn":
                yaw += self.TURN_DEG if decision[1] == "reacquire_right" else -self.TURN_DEG
                t += .1
            elif decision[0] == "forward":
                rad = math.radians(yaw)
                x += self.SPEED * decision[1] * math.cos(rad)
                y += self.SPEED * decision[1] * math.sin(rad)
                t += decision[1]
            else:
                t += .1
        return {"outcome": "timeout", "t": t, "distance": math.hypot(x, y), "last": last}

    def test_the_legacy_rule_stalls_in_the_take4_model(self):
        result = self.simulate(lambda t, reading: legacy_decision(reading))
        self.assertEqual(result["outcome"], "timeout")

    def test_the_new_controller_reaches_the_gate_and_dispatches_use_within_the_budget(self):
        controller = station.StationApproach()
        result = self.simulate(lambda t, reading: controller.step(t, reading))
        self.assertEqual(result["outcome"], "use", result)
        self.assertLessEqual(result["t"], 22.0)
        self.assertLessEqual(result["distance"], 1000 * .144 / .42 + 1)

    def test_take5_per_reading_turns_stall_under_the_frame_lag(self):
        # The take 5 controller: a centring turn on every reading, no burst and no settle window.
        def take5(t, reading):
            if reading is None:
                return ("turn", "reacquire_right")
            if reading["center"] < .43:
                return ("turn", "reacquire")
            if reading["center"] > .57:
                return ("turn", "reacquire_right")
            if reading["relative_height"] >= .42:
                return ("use", None)
            return ("forward", .18)
        result = self.simulate(take5)
        self.assertEqual(result["outcome"], "timeout", result)
        self.assertGreater(result["distance"], 900, "the take 5 rule never walked toward the facade")


class TurnFramePolicy(unittest.TestCase):
    """#319 take 2: every centring turn paid two frame waits (one discarded), so the first look packet of each
    turn burst came 150-180 ms after the one before it. Only a phase change may cost a frame."""

    def test_an_unchanged_recovery_phase_keeps_the_readings_own_frame(self):
        self.assertFalse(station.turn_needs_frame("recovery"))

    def test_leaving_another_phase_for_the_turn_takes_a_new_frame(self):
        self.assertTrue(station.turn_needs_frame("station"))
        self.assertTrue(station.turn_needs_frame("navigation"))


if __name__ == "__main__":
    unittest.main()
