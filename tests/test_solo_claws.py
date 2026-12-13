"""The slow 720p runner simulated 55 seconds of a Round 1 approach in two minutes."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "scripts", ROOT / "tests" / "scenarios"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import solo_down_controls as solo  # noqa: E402


class TestClawWait(unittest.TestCase):
    def setUp(self):
        self.wall = 0.0
        self.commands = []
        self.ctx = SimpleNamespace(send=self.send, probe=lambda kind: {}, fail=self.fail)
        self.clock = SimpleNamespace(monotonic=lambda: self.wall, sleep=self.sleep)

    def send(self, command):
        self.commands.append(command)
        fields = {"t": str(44050 + int(self.wall * self.rate * 1000))}
        return SimpleNamespace(ack=SimpleNamespace(fields=fields))

    def sleep(self, seconds):
        self.wall += seconds

    def wait(self, rate, claw_at):
        self.rate = rate
        with mock.patch.object(solo, "time", self.clock):
            return solo.claw_until(self.ctx, lambda: "saved" if self.wall >= claw_at else None, "trial")

    def test_slow_renderer_does_not_spend_the_approach_budget_early(self):
        self.assertEqual(self.wait(0.46, 156), "saved")
        self.assertEqual(self.commands[:2], ["health 1", "invuln 0"])
        self.assertTrue(all(cmd == "ping" for cmd in self.commands[2:]))

    def test_missing_claw_fails_after_two_game_minutes(self):
        with self.assertRaisesRegex(AssertionError, "trial: no lethal claw"):
            self.wait(1, 160)
        self.assertTrue(120 <= self.wall <= 127)

    def test_paused_world_still_times_out(self):
        with self.assertRaisesRegex(AssertionError, "trial: no lethal claw"):
            self.wait(0, 330)
        self.assertTrue(299 <= self.wall <= 301)

    def test_first_hit_wins_without_an_extra_command(self):
        self.assertEqual(self.wait(1, 0), "saved")
        self.assertEqual(self.commands, ["health 1", "invuln 0"])
