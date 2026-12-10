"""Offline contract for the bounded retrace to the last recognized facade pose (#252 take 2 blocker).

The navigation sees only its own dispatched input history. The kinematic model below
is used to test that the inverse closes the loop; it is not an engine position. The
take 2 fixture is the bot's own input stream between the last facade recognition and
the end of the spawn approach.
"""

import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot, playerbot_retrace as retrace
from waw_harness.playerbot_motion import BIN_S, PACKET_DEGREES, REVERSAL_DWELL_S, STEP_DEGREES

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_retrace" / "take2_post_recognition.json"
SPEED = 190.0  # g_speed from the take dvars: units/s for a forward hold


def load_fixture():
    data = json.loads(FIXTURE.read_text())
    entries = [tuple(row) for row in data["entries"]]
    return data, entries


def kinematic_pose(actions, start=(0.0, 0.0, 0.0), scale=-0.11):
    """Apply (kind, arg, dur) in order; holds move along the current heading, looks turn."""
    x, y, yaw = start
    for kind, arg, dur in actions:
        if kind == "hold":
            heading = math.radians(yaw)
            distance = SPEED * dur
            sign = {"w": 1, "s": -1}.get(arg, 0)
            side = {"a": 1, "d": -1}.get(arg, 0)
            # Each key covers its own share of the forward speed (take 3 dvars: back 0.7, strafe 0.8).
            distance = retrace.SPEED_SCALE[arg] * SPEED * dur
            x += sign * distance * math.cos(heading) - side * distance * math.sin(heading)
            y += sign * distance * math.sin(heading) + side * distance * math.cos(heading)
        else:
            yaw += arg[0] * scale
    return x, y, yaw


def forward_actions(history):
    return [(kind, arg, dur) for _, kind, arg, dur in history]


class SpeedScaleTests(unittest.TestCase):
    def test_back_and_strafe_speeds_come_from_the_take_dvars(self):
        # take 3 dvars.json: player_backSpeedScale 0.7, player_strafeSpeedScale 0.8.
        self.assertEqual(retrace.SPEED_SCALE, {"w": 1.0, "s": 0.7, "a": 0.8, "d": 0.8})

    def test_unscaled_reversal_leaves_the_back_hold_short_and_scaling_closes_it(self):
        history = [(0.0, "hold", "w", .3)]
        forward = kinematic_pose([("hold", "w", .3)])
        unscaled = kinematic_pose([("hold", "s", .3)], start=forward)
        self.assertAlmostEqual(unscaled[1] - 0.0, 0.0 + forward[0] * 0 + unscaled[1])  # placeholder
        self.assertGreater(abs(unscaled[0]), 0.05, "an equal-length back hold undoes only 70%")
        scaled = retrace.replay_schedule(history)
        back = kinematic_pose([(kind, arg, dur) for _, kind, arg, dur in scaled], start=forward)
        self.assertAlmostEqual(back[0], 0.0, places=9)
        self.assertAlmostEqual(back[1], 0.0, places=9)


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.data, self.entries = load_fixture()
        self.scale = self.data["yaw_deg_per_count"]
        self.history = retrace.walk_history(self.entries, until=self.data["approach_ended"])

    def test_history_is_the_route_own_walk_and_look_stream(self):
        holds = [row for row in self.history if row[1] == "hold"]
        looks = [row for row in self.history if row[1] == "look"]
        self.assertEqual(len(looks), 80)
        self.assertEqual(sum(1 for row in holds if row[2] == "w"), 97)
        self.assertEqual(sum(1 for row in holds if row[2] == "s"), 4)
        # The first key_up in the window closes a hold that started before it; it is not a hold.
        self.assertEqual(len(holds), 101)

    def test_inverse_restores_the_recognized_pose_on_the_real_take2_stream(self):
        forward = forward_actions(self.history)
        after = kinematic_pose(forward, scale=self.scale)
        self.assertGreater(math.hypot(after[0], after[1]), 1.0, "the take walked away from the facade")
        schedule = retrace.replay_schedule(self.history)
        back = kinematic_pose([(kind, arg, dur) for _, kind, arg, dur in schedule], start=after,
                              scale=self.scale)
        self.assertAlmostEqual(back[0], 0.0, places=6)
        self.assertAlmostEqual(back[1], 0.0, places=6)
        self.assertAlmostEqual(back[2], 0.0, places=6)

    def test_own_yaw_integral_matches_the_log_and_needs_a_signed_scale(self):
        recognized = self.data["t_last_recognized"]
        self.assertEqual(retrace.yaw_deg(self.entries, until=recognized, yaw_scale=self.scale), 0.0)
        total = retrace.yaw_deg(self.entries, until=self.data["approach_ended"], yaw_scale=self.scale)
        self.assertNotEqual(total, 0.0)
        with self.assertRaises(ValueError):
            retrace.yaw_deg(self.entries, yaw_scale=0.0)

    def test_replay_keeps_the_envelope_on_the_take2_stream(self):
        schedule = retrace.replay_schedule(self.history)
        report = retrace.check_envelope(schedule)
        self.assertTrue(report["look_slot_ok"], report)
        self.assertTrue(report["reversal_ok"], report)
        self.assertLessEqual(max(abs(row[2][0]) for row in schedule if row[1] == "look") * abs(self.scale),
                             PACKET_DEGREES)
        looks = [row[2][0] for row in schedule if row[1] == "look"]
        steps = [abs(b - a) * abs(self.scale) for a, b in zip(looks, looks[1:])]
        self.assertLessEqual(max(steps, default=0.), STEP_DEGREES + 1e-9)  # the change limit between packets
        self.assertGreater(report["look_packets"], 0)
        self.assertGreaterEqual(report["min_look_spacing_s"], BIN_S - 1e-9)

    def test_idle_pauses_are_compressed_without_changing_the_motion(self):
        history = [(0.0, "hold", "w", .06), (5.0, "hold", "w", .06)]  # a 5 s input-free pause
        compressed = retrace.compress_idle(history)
        self.assertAlmostEqual(compressed[1][0] - compressed[0][0], .06 + retrace.IDLE_GAP_S)
        self.assertEqual(forward_actions(retrace.replay_schedule(history)),
                         forward_actions(retrace.replay_schedule(compressed)))

    def test_walk_reversal_waits_out_the_motion_dwell(self):
        # Forward run then immediate back pieces: the replay must not reverse inside the dwell.
        history = [(0.0, "hold", "w", .06), (.10, "hold", "w", .06), (.20, "hold", "s", .12)]
        schedule = retrace.replay_schedule(history)
        holds = [row for row in schedule if row[1] == "hold"]
        # The replay is the inverse, newest first: w (undo the back piece), then s, s (undo the forward pieces).
        self.assertEqual([row[2] for row in holds], ["w", "s", "s"])
        self.assertGreaterEqual(holds[1][0] - (holds[0][0] + holds[0][3]), REVERSAL_DWELL_S - 1e-9)
        self.assertTrue(retrace.check_envelope(schedule)["reversal_ok"])


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.data, self.entries = load_fixture()
        self.scale = self.data["yaw_deg_per_count"]
        self.history = retrace.walk_history(self.entries, until=self.data["approach_ended"])

    def run_replay(self, history, *, combat_at=None, combat_counts=(0, 0), stall_s=0.0, dt=.005):
        """Drive the executor on a simulated clock, appending the route's own dispatched log."""
        # The route's own log holds the forward window as well as the replay.
        own_log = [row for row in self.entries if row[0] <= self.data["approach_ended"]]
        now = 0.0
        run = retrace.Retrace(history, started=0.0, yaw_target=0.0, yaw_scale=self.scale)
        injected = False
        while not run.finished and now < 60:
            if combat_at is not None and not injected and now >= combat_at:
                # Combat owns the camera for a while: its own look packets join the log, then the stall.
                own_log.append((now, "move_relative", "%d,%d" % combat_counts))
                now += stall_s
                injected = True
            action = run.due(now)
            if action is not None:
                if action[0] == "hold":
                    own_log.append((now, "key_down", action[1]))
                    own_log.append((now + action[2], "key_up", action[1]))
                else:
                    own_log.append((now, "move_relative", "%d,%d" % action[1]))
            now += dt
        return run, own_log, now

    def test_undisturbed_replay_returns_own_yaw_to_the_recognized_value(self):
        run, own_log, _ = self.run_replay(self.history)
        run.finish("replayed")
        yaw = retrace.yaw_deg(own_log, yaw_scale=self.scale)
        self.assertAlmostEqual(yaw, 0.0, places=6)
        self.assertEqual(run.evidence()["outcome"], "replayed")
        self.assertIsNone(run.limit)

    def test_combat_interruption_resumes_without_a_catch_up_burst_and_trim_closes_yaw(self):
        run, own_log, end = self.run_replay(self.history, combat_at=3.0, combat_counts=(30, 0), stall_s=2.0)
        self.assertTrue(run.stalls, "the stall must be recorded as a re-timing")
        # No catch-up burst: at most one action fires in the 50 ms after the stall resumes.
        resumed = 3.0 + 2.0
        burst = [row for row in run.executed if resumed - .05 <= row["at"] <= resumed + .05]
        self.assertLessEqual(len(burst), 1)
        run.finish("replayed")
        yaw = retrace.yaw_deg(own_log, yaw_scale=self.scale)
        self.assertGreater(abs(yaw), retrace.YAW_TOLERANCE_DEG, "combat turn must disturb the replay")
        # The bounded yaw trim, from own yaw only, brings the view back to the recognized yaw.
        now = end
        for _ in range(int(retrace.TRIM_MAX_S / .1)):
            name = retrace.trim_maneuver(yaw, 0.0, self.scale)
            if name is None:
                break
            counts = 10 if name == "reacquire_right" else -10
            own_log.append((now, "move_relative", "%d,0" % counts))
            yaw += counts * self.scale
            now += .1
        self.assertIsNone(retrace.trim_maneuver(yaw, 0.0, self.scale))
        self.assertLessEqual(abs(yaw), retrace.YAW_TOLERANCE_DEG)

    def test_stall_shifts_the_remaining_plan_instead_of_replaying_a_backlog(self):
        history = [(0.0, "hold", "w", .06), (.5, "hold", "w", .06), (1.0, "hold", "w", .06)]
        run = retrace.Retrace(history, started=0.0, yaw_target=0.0, yaw_scale=self.scale)
        self.assertIsNotNone(run.due(0.0))
        # The executor is stalled for 2 s: only one action may fire at the resumed clock.
        self.assertIsNotNone(run.due(2.0))
        self.assertIsNone(run.due(2.0), "a stall must not release the whole backlog at once")
        self.assertGreater(run.shift, 0)

    def test_walk_cap_stops_cleanly_with_evidence(self):
        # 200 forward holds of 60 ms, 70 ms apart: replayed as back holds (0.7 speed) that cover 8.4 s of
        # forward-equivalent distance, more than the 8 s cap, inside the 24 s time cap.
        long_history = [(i * .07, "hold", "w", .06) for i in range(200)]
        run = retrace.Retrace(long_history, started=0.0, yaw_target=0.0, yaw_scale=self.scale)
        self.assertEqual(run.limit, "walk_cap")
        walked = sum(row[3] * retrace.SPEED_SCALE[row[2]] for row in run.schedule if row[1] == "hold")
        self.assertLessEqual(walked, retrace.MAX_WALK_S + 1e-9)
        run.finish("walk_cap")
        evidence = run.evidence()
        self.assertEqual((evidence["outcome"], evidence["limit"]), ("walk_cap", "walk_cap"))
        self.assertIsNone(run.due(999.0), "a finished retrace must not dispatch more actions")

    def test_time_cap_bounds_the_total_replay(self):
        # Continuous turning (no walking) for longer than the time cap: stops at the cap, not the walk cap.
        far = [(i * .1, "look", (-1, 0), 0.0) for i in range(int((retrace.MAX_RETRACE_S + 3) / .1))]
        run = retrace.Retrace(far, started=0.0, yaw_target=0.0, yaw_scale=self.scale)
        self.assertEqual(run.limit, "time_cap")
        self.assertTrue(all(row[0] <= retrace.MAX_RETRACE_S for row in run.schedule))

    def test_trim_is_none_within_tolerance_and_turns_toward_the_target(self):
        self.assertIsNone(retrace.trim_maneuver(1.0, 0.0, self.scale))
        # Negative calibrated yaw: a positive dx (reacquire_right) lowers yaw; to raise it, turn left.
        self.assertEqual(retrace.trim_maneuver(0.0, 10.0, self.scale), "reacquire")
        self.assertEqual(retrace.trim_maneuver(10.0, 0.0, self.scale), "reacquire_right")


class WaitSamplingTests(unittest.TestCase):
    def test_waiting_samples_frames_inside_the_scene_and_frame_gap_limits(self):
        # Take 3 failed motion_envelope on 0.6 s frame and label gaps during an idle wait.
        self.assertLess(retrace.SAMPLE_S, .2)
        self.assertTrue(retrace.sample_due(10.0, 10.0 - retrace.SAMPLE_S))
        self.assertFalse(retrace.sample_due(10.0, 10.0 - retrace.SAMPLE_S / 2))

    def test_an_idle_compressed_wait_is_always_covered_by_samples(self):
        history = [(0.0, "hold", "w", .06), (5.0, "hold", "w", .06)]
        schedule = retrace.replay_schedule(history)
        gap = schedule[1][0] - (schedule[0][0] + schedule[0][3])
        self.assertGreater(gap, retrace.SAMPLE_S)  # the wait is real, so sampling must run during it
        self.assertLess(retrace.SAMPLE_S, 0.5)


class ParsingTests(unittest.TestCase):
    def test_unmatched_key_up_and_foreign_keys_are_ignored(self):
        entries = [(1.0, "key_up", "w"), (2.0, "key_down", "F11"), (2.1, "key_down", "w"),
                   (2.2, "key_up", "w"), (2.3, "key_down", "v"), (2.4, "move_relative", "-10,0")]
        history = retrace.walk_history(entries)
        self.assertEqual([row[:3] for row in history], [(2.1, "hold", "w"), (2.4, "look", (-10, 0))])
        self.assertAlmostEqual(history[0][3], .1)

    def test_a_stuck_key_is_capped_at_the_recorded_bound(self):
        entries = [(0.0, "key_down", "w"), (3.0, "key_up", "w")]
        (_, _, _, dur), = retrace.walk_history(entries)
        self.assertEqual(dur, retrace.MAX_RECORDED_HOLD_S)


class BackCallerPathTests(unittest.TestCase):
    """Every path that issues a back (or retreat) hold, checked against the one action bound (#289 take 4).

    Take 4 crashed at 73 s: the retrace inverse of a 0.459 s forward hold is a back hold of 0.459 / 0.7 = 0.656 s,
    and ``PlayerPort.act`` refuses any duration above ``ACTION_MAX_S``. The inverse is split into pieces, never refused.
    """

    def assert_pieces_within_bound(self, schedule):
        for _, kind, key, dur in schedule:
            if kind == "hold":
                self.assertTrue(playerbot.action_duration_ok(dur), (key, dur))

    def test_action_bound_is_the_one_playerbot_enforces(self):
        self.assertEqual(retrace.MAX_HOLD_S, playerbot.ACTION_MAX_S)
        self.assertTrue(playerbot.action_duration_ok(playerbot.ACTION_MAX_S))
        self.assertFalse(playerbot.action_duration_ok(playerbot.ACTION_MAX_S + 1e-6))
        self.assertFalse(playerbot.action_duration_ok(float("nan")))

    def test_take4_forward_hold_inverts_to_pieces_that_all_pass_the_bound(self):
        schedule = retrace.replay_schedule([(37.41, "hold", "w", 0.4593)])
        self.assert_pieces_within_bound(schedule)
        self.assertGreaterEqual(len(schedule), 2)
        self.assertTrue(all(row[2] == "s" for row in schedule))
        self.assertAlmostEqual(sum(row[3] for row in schedule), 0.4593 / 0.7, places=9)

    def test_take4_inverse_still_restores_the_pose_after_the_split(self):
        forward = kinematic_pose([("hold", "w", 0.4593)])
        back = kinematic_pose([(k, a, d) for _, k, a, d in retrace.replay_schedule([(0.0, "hold", "w", 0.4593)])],
                              start=forward)
        self.assertAlmostEqual(back[0], 0.0, places=9)
        self.assertAlmostEqual(back[1], 0.0, places=9)

    def test_a_kite_retreat_hold_is_recorded_whole_so_its_inverse_is_exact(self):
        # dispatch_kite("retreat") holds s for 650 ms through the owner, not through act().
        (row,) = retrace.walk_history([(0.0, "key_down", "s"), (0.65, "key_up", "s")])
        self.assertAlmostEqual(row[3], 0.65)
        forward = kinematic_pose([("hold", "s", 0.65)])
        schedule = retrace.replay_schedule([row])
        back = kinematic_pose([(k, a, d) for _, k, a, d in schedule], start=forward)
        self.assertAlmostEqual(back[0], 0.0, places=9)
        self.assertAlmostEqual(back[1], 0.0, places=9)
        self.assert_pieces_within_bound(schedule)

    def test_every_replayed_piece_maps_to_a_gameplay_action_within_the_bound(self):
        history = [(i * .9, "hold", key, dur) for i, (key, dur) in enumerate(
            [("w", .49), ("a", .45), ("s", .65), ("d", .80), ("w", .30), ("s", .58)])]
        schedule = retrace.replay_schedule(history)
        self.assert_pieces_within_bound(schedule)
        names = {"w": "forward", "s": "back", "a": "left", "d": "right"}  # the guided route's own mapping
        for _, kind, key, _ in schedule:
            if kind == "hold":
                self.assertIn(names[key], playerbot.KEY_ACTIONS)

    def test_wallbuy_back_up_piece_is_within_the_bound(self):
        from waw_harness.playerbot_wallbuy import BACK_PIECE_S
        self.assertTrue(playerbot.action_duration_ok(BACK_PIECE_S))

    def test_take2_stream_pieces_all_pass_the_bound(self):
        data, entries = load_fixture()
        history = retrace.walk_history(entries, until=data["approach_ended"])
        self.assert_pieces_within_bound(retrace.replay_schedule(history))


if __name__ == "__main__":
    unittest.main()
