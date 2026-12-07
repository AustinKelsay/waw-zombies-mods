"""Held Use for a wall purchase is bounded, confirmed and always released (#253).

The stock prompt says "Press & hold F". The visual route holds Use until the
rendered debit is seen, never longer than the port's bound, and releases the key
on every exit. These tests drive the real XInput owner with its subprocess mocked.
"""
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness import playerbot  # noqa: E402
from waw_harness.input import XInput  # noqa: E402
from waw_harness.playerbot_motion import MotionEnvelope  # noqa: E402


def owner_port(phase="navigation"):
    """A real XInput owner (subprocess mocked) behind the player port."""
    patcher = patch("waw_harness.input.subprocess.run",
                    return_value=subprocess.CompletedProcess([], 0, "", ""))
    patcher.start()
    owner = XInput(":fake", backend="xdotool")
    owner.motion = MotionEnvelope((-.1, .1), clock=time.monotonic)
    owner.is_focused = lambda _: True
    owner.focus = lambda _window: None
    ctx = SimpleNamespace(input=owner, window=object(), session=SimpleNamespace(owns_prefix=True))
    audit = playerbot.AttemptAudit()
    port, _, revoke = playerbot.ports(ctx, audit, frame_source=lambda: playerbot.VisibleFrame(
        time.monotonic(), 1, 1, b"\0\0\0", 3))
    port.set_phase(phase)
    return owner, port, lambda: (revoke(), owner.close(), patcher.stop())


class HeldUseTests(unittest.TestCase):
    def test_the_hold_ends_on_the_confirmation_and_releases_the_key(self):
        owner, port, close = owner_port()
        try:
            started = time.monotonic()
            held = port.hold_use(2.0, lambda: time.monotonic() - started > .2)
            self.assertIsNotNone(held)
            self.assertGreaterEqual(held, .2)
            self.assertLess(held, 1.0)
            edges = [(edge[1], edge[2]) for edge in owner.log]
            self.assertIn(("key_down", "f"), edges)
            self.assertEqual(edges[-1], ("key_up", "f"))
        finally:
            close()

    def test_an_unconfirmed_hold_is_bounded_and_released(self):
        owner, port, close = owner_port()
        try:
            started = time.monotonic()
            self.assertIsNone(port.hold_use(.3, lambda: False))
            self.assertLess(time.monotonic() - started, 1.0)
            self.assertEqual(owner.log[-1][1:], ("key_up", "f"))
        finally:
            close()

    def test_a_hold_longer_than_the_port_bound_is_refused_before_any_input(self):
        owner, port, close = owner_port()
        try:
            with self.assertRaises(Exception):
                port.hold_use(playerbot.HOLD_USE_MAX_S + 1, lambda: True)
            self.assertFalse(any(edge[1] == "key_down" for edge in owner.log))
        finally:
            close()

    def test_a_hold_outside_the_navigation_phase_is_refused(self):
        owner, port, close = owner_port(phase="menu")
        try:
            with self.assertRaises(Exception):
                port.hold_use(.3, lambda: True)
            self.assertFalse(any(edge[1] == "key_down" for edge in owner.log))
        finally:
            close()


if __name__ == "__main__":
    unittest.main()
