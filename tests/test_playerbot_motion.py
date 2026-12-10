"""Watchability measured at the actual dispatch boundary (#252)."""

import math
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness.input import XInput
from waw_harness.playerbot_motion import MotionEnvelope, measure_motion


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class MotionTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.envelope = MotionEnvelope((-0.11, 0.11), clock=self.clock)
        self.commands = []
        self.patch = patch("waw_harness.input.subprocess.run", side_effect=self.run_command)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.owner = XInput(":fake", backend="xdotool")
        self.owner.motion = self.envelope
        self.addCleanup(self.owner.close)

    def run_command(self, args, **kwargs):
        self.commands.append(args[1:])
        return subprocess.CompletedProcess(args, 0, "", "")

    def test_combined_look_and_stale_ticks_do_not_burst(self):
        with patch("waw_harness.input.time.monotonic", self.clock):
            for i in range(10):
                self.clock.now = i / 10
                self.owner.move_relative(512, 512)
                self.owner.move_relative(-512, -512)
            self.clock.now = 2
            self.owner.move_relative(512, 512)
            report = measure_motion(self.owner.log, (-0.11, 0.11), start=0, end=2.1)
        self.assertLessEqual(report["peak_turn_deg_s"], 100)
        self.assertLessEqual(report["p95_velocity_change_deg_s"], 30)
        self.assertEqual(report["look_samples"], 11)
        self.assertFalse(report["passed"])  # dropped active interval is not green
        self.assertLessEqual(math.hypot(*map(int, self.commands[-1][-2:])) * .11, 3)

    def test_paced_look_dispatches_next_slot_without_a_two_tick_gap(self):
        from waw_harness.playerbot_motion import paced_look

        def sleep(seconds):
            self.clock.now += seconds

        with patch("waw_harness.input.time.monotonic", self.clock):
            self.assertTrue(any(paced_look(self.owner, (10, 0), allowed=lambda: True, sleep=sleep)))
            self.clock.now = .08
            self.assertTrue(any(paced_look(self.owner, (10, 0), allowed=lambda: True, sleep=sleep)))
            self.clock.now += .08
            self.assertTrue(any(paced_look(self.owner, (10, 0), allowed=lambda: True, sleep=sleep)))
            times = [edge[0] for edge in self.owner.log]
            self.assertEqual(len(times), 3)
            self.assertTrue(all(.1 <= b-a <= .15 for a,b in zip(times, times[1:])))
            # If frame authority expires while waiting, no look is dispatched.
            self.clock.now += .01
            deadline = self.clock.now + .01
            self.assertEqual(paced_look(self.owner, (10, 0),
                                        allowed=lambda: self.clock.now < deadline, sleep=sleep), (0, 0))
            self.assertEqual(len(self.owner.log), 3)

    def test_reversal_dwell_does_not_delay_safety_release(self):
        with patch("waw_harness.input.time.monotonic", self.clock):
            self.owner.key_down("a")
            self.clock.now = .1
            self.owner.release_all()
            self.owner.key_down("d")
            self.assertEqual(self.owner.held, [])
            self.clock.now = .41
            self.owner.key_down("d")
            self.assertEqual(self.owner.held, ["d"])
        self.assertEqual(self.commands, [["keydown", "a"], ["keyup", "a"], ["keydown", "d"]])

class TopLookSpeedTest(unittest.TestCase):
    """#289 take 6: the look turn cap rises to 60 deg/s, ramped inside the contract's change limit.

    Seams: MotionEnvelope.look (what the camera receives) and measure_motion (the contract). The slew
    is closed-loop like the combat controller: each 100 ms slot requests the angle still to cover.
    """
    SCALE = .11

    def run_slew(self, envelope, clock, start, degrees):
        """Return (dispatch rows, time of the last packet, angle left) for one slew from ``start``."""
        dispatch, remaining, at, last = [], degrees, start, start
        for slot in range(200):
            if abs(remaining) <= 1.5:
                break
            clock.now = start + slot * .1
            delivered = envelope.look(round(remaining / self.SCALE), 0)
            if any(delivered):
                dispatch.append((clock.now, "move_relative", f"{delivered[0]},{delivered[1]}"))
                remaining -= delivered[0] * self.SCALE
                last = clock.now
        return dispatch, last, remaining

    def envelope(self):
        clock = Clock()
        return MotionEnvelope((self.SCALE, self.SCALE), clock=clock), clock

    def test_top_look_speed_is_one_tunable_and_packets_never_exceed_it(self):
        from waw_harness import playerbot_motion as motion

        self.assertEqual(motion.MAX_TURN_DEG_PER_S, 60.0)
        self.assertEqual(motion.PACKET_DEGREES, 6.0)  # 60 deg/s over one 100 ms packet
        envelope, clock = self.envelope()
        dispatch, _, _ = self.run_slew(envelope, clock, 0.0, 180)
        packets = [abs(int(counts.split(",")[0])) * self.SCALE for _, _, counts in dispatch]
        self.assertLessEqual(max(packets), 6.0 + 1e-9)
        self.assertGreater(max(packets), 5.5)

    def test_slews_reach_the_top_speed_faster_and_stay_inside_the_contract(self):
        # Budgets are literal: at 6 deg/packet plus a 3 deg/packet ramp, 45/90/180 deg finish in ~0.8/1.5/3.0 s.
        for degrees, budget_s in ((45, 1.0), (90, 1.8), (180, 3.6)):
            with self.subTest(degrees=degrees):
                envelope, clock = self.envelope()
                dispatch, last, remaining = self.run_slew(envelope, clock, 0.0, degrees)
                self.assertLessEqual(last, budget_s)
                self.assertLessEqual(abs(remaining), 1.5)
                report = measure_motion(dispatch, (self.SCALE, self.SCALE), start=0.0, end=last + .1)
                self.assertTrue(report["passed"], report)
                self.assertLessEqual(report["peak_turn_deg_s"], 100)
                self.assertLessEqual(report["p95_velocity_change_deg_s"], 30)
                self.assertGreaterEqual(report["peak_turn_deg_s"], 55)

    def test_a_caller_that_settles_leaves_the_camera_inside_the_change_limit(self):
        # The combat gate stops asking inside 1.5 deg. Whatever speed the last packet left must already be
        # within the change limit, or the stop itself is a bin change above 30 deg/s. Sweep many distances.
        for degrees in range(5, 140, 3):
            envelope, clock = self.envelope()
            dispatch, last, remaining = self.run_slew(envelope, clock, 0.0, degrees)
            self.assertLessEqual(abs(remaining), 1.5, degrees)
            # Coming to rest is a bin change from the final speed to zero. measure_motion closes a segment at its
            # last bin, so the stop is checked here directly, not left to the segment window.
            final_deg = abs(int(dispatch[-1][2].split(",")[0])) * self.SCALE
            self.assertLessEqual(final_deg, 3.0 + 1e-9, degrees)
            report = measure_motion(dispatch, (self.SCALE, self.SCALE), start=0.0, end=last + .1)
            self.assertLessEqual(report["p95_velocity_change_deg_s"], 30, degrees)
            self.assertTrue(report["passed"], (degrees, report))

    def test_a_look_reversal_passes_through_rest_inside_the_change_limit(self):
        envelope, clock = self.envelope()
        first, last, _ = self.run_slew(envelope, clock, 0.0, 45)
        second, last_back, remaining = self.run_slew(envelope, clock, last + .1, -45)
        self.assertLessEqual(abs(remaining), 1.5)
        report = measure_motion(first + second, (self.SCALE, self.SCALE), start=0.0, end=last_back + .1)
        self.assertTrue(report["passed"], report)
        self.assertLessEqual(report["p95_velocity_change_deg_s"], 30)

    def test_named_scene_search_turns_are_delivered_unchanged(self):
        # The authored maneuver profiles (<= 1.2 deg per packet) stay below the ramp: the new envelope passes them as before.
        from waw_harness.playerbot_motion import MANEUVERS, maneuver_plan
        for name, (_, turn, _) in MANEUVERS.items():
            if not turn:
                continue
            envelope, clock = self.envelope()
            for offset, op, counts in maneuver_plan(name):
                if op != "move_relative":
                    continue
                clock.now = offset / 1000
                self.assertEqual(envelope.look(*counts), tuple(counts), name)

    def test_certification_flags_a_turn_above_the_cap_or_a_change_above_the_limit(self):
        scales = (self.SCALE, self.SCALE)
        # 91 counts = 10 deg in one packet: 100 deg/s over the rolling bin, one tick past the cap.
        self.assertFalse(measure_motion([(0.0, "move_relative", "91,0")], scales, start=0, end=.2)["passed"])
        # 55 counts = 6.05 deg per packet, starting after one silent bin: that first bin change is 60.5 deg/s,
        # far above the 30 deg/s limit. (Steady motion alone has no change, so it is legal at any speed under the cap.)
        jump = [((i + 1) * .1, "move_relative", "55,0") for i in range(9)]
        self.assertFalse(measure_motion(jump, scales, start=0, end=1.0)["passed"])
        # Control: 27 counts = 2.97 deg per packet is inside every limit, so the check is not vacuous.
        steady = [(i * .1, "move_relative", "27,0") for i in range(10)]
        self.assertTrue(measure_motion(steady, scales, start=0, end=1.0)["passed"])


class ManeuverTest(unittest.TestCase):
    def test_named_maneuvers_are_shared_and_bounded(self):
        from waw_harness.playerbot_motion import maneuver_plan
        from waw_harness.playerbot_pilot import action_plan

        for name in ("strafe_left", "strafe_right", "retreat", "reposition", "reacquire", "reload_walk"):
            plan = maneuver_plan(name)
            self.assertEqual(plan, action_plan({"kind": "maneuver", "name": name}))
            self.assertLessEqual(plan[-1][0], 1500)
            held = set()
            for _, operation, value in plan:
                if operation == "key_down":
                    self.assertNotIn(value, held)
                    held.add(value)
                elif operation == "key_up":
                    held.remove(value)
                else:
                    self.assertEqual(operation, "move_relative")
            self.assertFalse(held)

    def test_navigation_uses_only_accepted_cue_and_leaves_window(self):
        from waw_harness.playerbot_motion import NavigationCue, NavigationPolicy
        policy = NavigationPolicy()
        self.assertEqual(policy.choose(NavigationCue("window", 0)), "wait")
        self.assertEqual(policy.choose(NavigationCue("window", 3)), "strafe_left")
        self.assertEqual(policy.choose(NavigationCue("room", 4)), "retreat")
        self.assertEqual(policy.choose(NavigationCue(None, 5)), "reacquire")
        self.assertEqual(policy.choose(NavigationCue(None, 6)), "wait")
        self.assertEqual(policy.choose(NavigationCue("recovery", 7)), "reposition")
        self.assertEqual(policy.choose(NavigationCue("wall", 8, prompt=True)), "wait")

    def test_delayed_maneuver_tick_never_catches_up_and_pause_is_neutral(self):
        from waw_harness.playerbot_motion import ManeuverCursor
        clock = Clock()
        walk = ManeuverCursor("strafe_left", started=clock())
        first = walk.tick(clock())
        self.assertEqual(first.controls, ("a",))
        self.assertEqual(first.look, (-4, 0))
        clock.now = .55
        delayed = walk.tick(clock())
        self.assertEqual(delayed.controls, ("a",))
        self.assertEqual(delayed.look, (-8, 0))
        self.assertEqual(walk.missed_look_slots, [100, 200, 300, 400])
        self.assertEqual(walk.tick(clock()).look, (0, 0))
        self.assertEqual(walk.tick(clock(), safe=False).controls, ())
        clock.now = .65
        self.assertEqual(walk.tick(clock()).controls, ())

    def test_cursor_exposes_next_deadline_without_replaying_past_slots(self):
        from waw_harness.playerbot_motion import ManeuverCursor

        cursor = ManeuverCursor("reacquire", started=10)
        self.assertEqual(cursor.tick(10).look, (-4, 0))
        self.assertAlmostEqual(cursor.next_look_delay(10.045), .055)
        self.assertEqual(cursor.next_look_delay(10.2), 0)
        cursor.tick(10.201)
        self.assertEqual(cursor.missed_look_slots, [100])

    def test_recovery_requires_a_new_visible_frame_after_invalidation(self):
        from waw_harness.playerbot_motion import NavigationCue, NavigationPolicy
        policy = NavigationPolicy()
        policy.invalidate(3)
        self.assertEqual(policy.choose(NavigationCue("recovery", 3), now=3.1), "wait")
        self.assertEqual(policy.choose(NavigationCue("recovery", 3.2), now=3.21), "reposition")
        policy.invalidate(4)
        self.assertEqual(policy.choose(NavigationCue("recovery", 3.9), now=4.01), "wait")

    def test_accepted_static_cues_ignore_incidental_actor_and_private_geometry(self):
        from waw_harness.playerbot_motion import NavigationCue, NavigationPolicy

        samples = [
            {"landmark": "window", "captured_at": 0},
            {"landmark": "window", "captured_at": 3},
            {"landmark": "room", "captured_at": 4, "low_ammo": True},
            {"landmark": "recovery", "captured_at": 5},
            {"landmark": "wall", "captured_at": 6, "prompt": True},
        ]
        first, second = NavigationPolicy(), NavigationPolicy()
        for index, accepted in enumerate(samples):
            # The observation adapter has accepted only scenery/HUD cues.
            # Incidental pixels or private geometry remain outside that port.
            mixed_a = {**accepted, "actor_pixels": b"a", "engine_origin": (0, index, 0)}
            mixed_b = {**accepted, "actor_pixels": b"b", "engine_origin": (99, 99, 99)}
            allowed = ("landmark", "captured_at", "prompt", "low_ammo")
            cue_a = NavigationCue(**{k: mixed_a[k] for k in allowed if k in mixed_a})
            cue_b = NavigationCue(**{k: mixed_b[k] for k in allowed if k in mixed_b})
            self.assertEqual(first.choose(cue_a), second.choose(cue_b))

    def test_intentional_stillness_is_not_a_dropped_look_sample(self):
        report = measure_motion([(0, "key_down", "s"), (.4, "key_up", "s")],
                                (-.11, .11), start=0, end=.5,
                                expect_look=False, expected_look_samples=0)
        self.assertTrue(report["passed"])
        self.assertEqual(report["moving_fraction"], .8)
        report = measure_motion([(0, "move_relative", "4,0")], (-.11, .11),
                                start=0, end=.2, expected_look_samples=2)
        self.assertFalse(report["passed"])
        self.assertEqual(report["missing_look_samples"], 1)

    def test_filtered_input_journal_matches_effective_dispatch_not_request(self):
        from waw_harness.playerbot_recorder import RecordingError, verify_dispatch
        requested = [
            {"seq": 0, "operation": "move_relative", "control": [64, 0],
             "effective_control": [13, 0], "source": "agent_reference",
             "t_ms": 0, "dispatch_ms": 2, "mode": "relative"},
            {"seq": 1, "operation": "move_relative", "control": [64, 0],
             "effective_control": None, "source": "agent_reference",
             "t_ms": 40, "dispatch_ms": 41, "mode": "relative"},
        ]
        actual = [{"operation": "move_relative", "control": "13,0", "t_ms": 1}]
        self.assertEqual(verify_dispatch(requested, actual), {0: 1})
        with self.assertRaises(RecordingError):
            verify_dispatch(requested, [{**actual[0], "control": "64,0"}])
        guided = [{**event, "source": "engine_guided"} for event in requested]
        self.assertEqual(verify_dispatch(guided, actual), {0: 1})
        with self.assertRaises(RecordingError):
            verify_dispatch(guided, [{**actual[0], "control": "64,0"}])

class VisibleNavigationTest(unittest.TestCase):
    def frame(self, at, *, facade=False, prompt="none"):
        from waw_harness.playerbot import VisibleFrame
        w, h = 128, 72
        pixels = bytes(channel for y in range(h) for x in range(w)
                       for channel in ((70, 150, 90) if facade and 30 <= y <= 41
                                       and 25 <= x <= 30 and (y == 30 or x in (25, 27, 30))
                                       else (50, 50, 50)))
        return VisibleFrame(at, w, h, pixels, 3, (("shop_prompt", prompt),))

    def test_partial_facade_prompts_bounded_displacement_reversal_not_false_recovery(self):
        from waw_harness.playerbot_navigation import recovery_reposition

        # Archived failure at 46s: two visible bars, one occluded by view
        # angle after a left strafe. A turn cannot restore the missing bar.
        partial = {"recognized": False, "vertical_bars": 2, "relative_height": .1583,
                   "aspect": .2807, "fill": .1864, "lit_pixels": 680}
        self.assertEqual(recovery_reposition(partial, "strafe_left"), "strafe_right")
        self.assertIsNone(recovery_reposition({**partial, "vertical_bars": 1}, "strafe_left"))
        self.assertEqual(recovery_reposition({**partial, "recognized": True}, "strafe_left"), "strafe_right")
        self.assertIsNone(recovery_reposition(partial, None))

    def test_close_facade_cue_does_not_certify_recovery(self):
        from waw_harness.playerbot_navigation import station_approach_cue, recovery_reposition

        close = {"recognized": False, "vertical_bars": 3, "relative_height": .55,
                 "aspect": .4, "fill": .2}
        self.assertTrue(station_approach_cue(close))
        self.assertIsNone(recovery_reposition(close, "strafe_left"))
        self.assertFalse(station_approach_cue({**close, "vertical_bars": 1}))

    def test_fixed_landmark_observation_stops_reacquisition(self):
        from waw_harness.playerbot_navigation import VisibleNavigation
        navigator = VisibleNavigation()
        lost = navigator.step(self.frame(1), now=1)
        self.assertEqual(lost.landmark, None)
        self.assertEqual(lost.maneuver, "reacquire")
        self.assertNotEqual(lost.chord.look, (0, 0))
        recovered = navigator.step(self.frame(1.2, facade=True), now=1.2)
        self.assertEqual(recovered.landmark, "recovery")
        self.assertEqual(recovered.maneuver, "wait")
        self.assertEqual(recovered.chord.look, (0, 0))
        self.assertEqual(recovered.chord.controls, ())

    def test_interaction_and_stale_frames_cancel_active_maneuver(self):
        from waw_harness.playerbot_navigation import VisibleNavigation
        navigator = VisibleNavigation()
        first = navigator.step(self.frame(1, facade=True), now=1)
        self.assertEqual(first.chord.controls, ("w",))
        stopped = navigator.step(self.frame(1.1, facade=True, prompt="kar98k:gun"), now=1.1)
        self.assertEqual(stopped.chord.controls, ())
        for phase in ("price", "crossing", "station", "menu", "paused"):
            stopped = navigator.step(self.frame(1.2, facade=True), now=1.2, phase=phase)
            self.assertEqual(stopped.chord.controls, ())
            self.assertEqual(stopped.chord.look, (0, 0))
        stale = navigator.step(self.frame(1.2, facade=True), now=1.3)
        self.assertEqual(stale.chord.controls, ())
        self.assertEqual(navigator.step(self.frame(1.4, facade=True), now=1.4).chord.controls, ("w",))

    def test_unknown_scene_arrests_active_walk_before_search(self):
        from waw_harness.playerbot_navigation import VisibleNavigation
        navigator = VisibleNavigation()
        self.assertEqual(navigator.step(self.frame(1, facade=True), now=1).chord.controls, ("w",))
        self.assertEqual(navigator.step(self.frame(1.1), now=1.1).chord.controls, ())
        search = navigator.step(self.frame(1.2), now=1.2)
        self.assertEqual(search.maneuver, "reacquire")
        self.assertEqual(search.chord.controls, ())

    def test_search_is_bounded_even_without_reacquisition(self):
        from waw_harness.playerbot_navigation import VisibleNavigation
        navigator = VisibleNavigation()
        for at in (1, 1.85, 2.7):
            tick = navigator.step(self.frame(at), now=at)
            self.assertEqual(tick.maneuver, "reacquire")
            self.assertEqual(tick.chord.controls, ())
        self.assertEqual(navigator.step(self.frame(3.55), now=3.55).maneuver, "wait")
        self.assertEqual(navigator.step(self.frame(4.4), now=4.4).maneuver, "wait")

    def test_incidental_pixels_outside_the_static_scene_are_irrelevant(self):
        from dataclasses import replace
        from waw_harness.playerbot_navigation import VisibleNavigation
        original = self.frame(1, facade=True)
        altered = bytearray(original.pixels)
        # A moving actor or a gun animation outside the fixed scenery reader's
        # region must not change the accepted static landmark or route chord.
        for y in range(original.height):
            for x in range(original.width // 2, original.width):
                at = (y * original.width + x) * original.channels
                altered[at:at+3] = bytes((0, 200, 0))
        self.assertEqual(VisibleNavigation().step(original, now=1),
                         VisibleNavigation().step(replace(original, pixels=bytes(altered)), now=1))

    def test_malformed_frame_is_neutral_not_a_search_cue(self):
        from dataclasses import replace
        from waw_harness.playerbot_navigation import VisibleNavigation
        navigator = VisibleNavigation()
        result = navigator.step(replace(self.frame(1.2), pixels=b""), now=1.2)
        self.assertEqual(result.maneuver, "wait")
        self.assertEqual(result.chord.controls, ())
        self.assertEqual(result.chord.look, (0, 0))


class ActiveLookCertificationTests(unittest.TestCase):
    def test_rate_limited_request_is_not_a_missing_slot_but_actual_gap_is(self):
        from waw_harness.playerbot_motion import certify_active_look

        def entry(at, actual):
            return {"decision_at": at, "decision": {"action": "look", "look": (10, 0)},
                    "input": [(at, "move_relative", "10,0")] if actual else [],
                    "motion_events": [] if actual else [(at, "look_suppressed", "shared camera tick")]}
        track = [entry(0, True), entry(.05, False), entry(.10, True)]
        result = certify_active_look(track, [])
        self.assertTrue(result["passed"])
        self.assertEqual(result["combat_suppressed_requests"], 1)
        self.assertEqual(result["missing_active_look_packets"], 0)
        track.append(entry(.30, True))
        self.assertFalse(certify_active_look(track, [])["passed"])
        route = [{"kind": "maneuver_look", "effective": [0, 0]}]
        self.assertFalse(certify_active_look(track[:-1], route)["passed"])
        uninterrupted = [{"kind": "maneuver_look", "episode": 1, "packet_at": at,
                          "effective": [4, 0]} for at in (0, .1, .2)]
        self.assertTrue(certify_active_look(track[:-1], uninterrupted)["passed"])
        uninterrupted[-1]["packet_at"] = .26
        uninterrupted[-1]["episode"] = 2  # automatic cursor restart is not deliberate idle
        self.assertFalse(certify_active_look(track[:-1], uninterrupted)["passed"])


if __name__ == "__main__":
    unittest.main()

class LookClockPaceTests(unittest.TestCase):
    def test_a_due_slot_within_a_bin_is_waited_for_before_the_frame(self):
        from waw_harness.playerbot_motion import ManeuverCursor, look_clock_pace
        cursor = ManeuverCursor("reacquire", started=10.0)
        self.assertEqual(look_clock_pace(cursor, 10.0), 0.0)  # slot 0 is due now
        cursor.tick(10.0)
        self.assertAlmostEqual(look_clock_pace(cursor, 10.03), 0.07, places=6)

    def test_after_the_last_slot_the_arc_is_held_until_its_end(self):
        from waw_harness.playerbot_motion import ManeuverCursor, look_clock_pace
        cursor = ManeuverCursor("reacquire", started=10.0)
        for offset in range(0, 800, 50):
            cursor.tick(10.0 + offset / 1000)
        self.assertAlmostEqual(look_clock_pace(cursor, 10.71), 0.09, places=6)
        self.assertEqual(look_clock_pace(cursor, 10.8), 0.0)

    def test_a_cancelled_or_missing_arc_paces_nothing(self):
        from waw_harness.playerbot_motion import ManeuverCursor, look_clock_pace
        self.assertEqual(look_clock_pace(None, 1.0), 0.0)
        cursor = ManeuverCursor("reacquire", started=10.0)
        cursor.tick(10.0, safe=False)
        self.assertEqual(look_clock_pace(cursor, 10.01), 0.0)


def simulate_route_looks(*, periods=12, frame_period=.05, arcs=6):
    """Packet times of consecutive reacquire arcs when the loop waits per the look clock."""
    from waw_harness.playerbot_motion import ManeuverCursor, look_clock_pace
    now, cursor, packets = 0.0, ManeuverCursor("reacquire", started=0.0), []
    for _ in range(periods * arcs * 20):
        now += look_clock_pace(cursor, now)   # the loop holds for the look clock first
        if cursor.cancelled or cursor.next_look_delay(now) is None and now >= cursor.started + cursor.duration:
            cursor = ManeuverCursor("reacquire", started=now)  # the next arc starts on its own
        chord = cursor.tick(now)
        if chord.look != (0, 0):
            packets.append(now)
        now += frame_period  # the camera then delivers a frame
        if len(packets) >= periods * arcs:
            break
    return packets


class RouteLookGapTests(unittest.TestCase):
    def test_consecutive_arcs_keep_every_route_look_inside_the_gap_limit(self):
        packets = simulate_route_looks(arcs=6)
        gaps = [b - a for a, b in zip(packets, packets[1:])]
        self.assertGreater(len(packets), 40)
        self.assertLessEqual(max(gaps), .15 + 1e-9)


if __name__ == '__main__':
    unittest.main()


class TestIntentionalIdleIsABoundary(unittest.TestCase):
    """#319 take 1: the Station approach's settle holds were recorded as active-look gaps.

    A held reading sends no look and is a deliberate no-look action, so the route records a
    ``route_idle`` boundary. The 150 ms gap rule itself is unchanged.
    """

    def route_looks(self, *times_and_idle):
        audit = []
        for item in times_and_idle:
            if item == "idle":
                audit.append({"kind": "route_idle", "owner": "navigation"})
            else:
                audit.append({"kind": "maneuver_look", "owner": "navigation", "maneuver": "reacquire",
                              "episode": 0., "effective": [4, 0], "packet_at": item})
        return audit

    def test_a_settle_hold_recorded_as_idle_is_not_an_active_look_gap(self):
        from waw_harness.playerbot_motion import certify_active_look
        audit = self.route_looks(10.0, "idle", 10.7)
        self.assertEqual(certify_active_look([], audit)["route_active_look_gaps"], [])

    def test_the_same_hold_without_the_boundary_is_still_a_gap(self):
        from waw_harness.playerbot_motion import certify_active_look
        audit = self.route_looks(10.0, 10.7)
        self.assertEqual(certify_active_look([], audit)["route_active_look_gaps"], [(10.0, 10.7)])

    def test_a_genuine_gap_inside_an_active_turn_burst_still_fails_motion(self):
        # A turn burst is active look, not an intentional hold: a 0.3 s packet gap inside it is a real gap.
        from waw_harness.playerbot_motion import certify_active_look
        audit = self.route_looks(10.0, 10.3)
        self.assertEqual(certify_active_look([], audit)["route_active_look_gaps"], [(10.0, 10.3)])
        self.assertFalse(certify_active_look([], audit)["passed"])
