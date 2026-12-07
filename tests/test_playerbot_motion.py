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
