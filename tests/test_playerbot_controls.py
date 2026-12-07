"""Offline Player Bot controls: fake display, monotonic clock, visible observations."""

from __future__ import annotations

import sys
import subprocess
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness.capture import Frame
from waw_harness.input import GameWindow, XInput, InputError
from waw_harness.playerbot_controls import Chord, Observation, PlayerController


class TestXInput(unittest.TestCase):
    def test_relative_look_and_button_edges_preserve_absolute_menu_motion(self):
        commands = []

        def run(args, **kwargs):
            self.assertEqual(kwargs["env"]["DISPLAY"], ":fake")
            commands.append(args[1:])
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("waw_harness.input.subprocess.run", side_effect=run):
            with XInput(":fake", backend="xdotool") as display:
                display.key_down("a")
                display.move_relative(-17, 8)
                display.button_down(1)
                display.key_up("a")
                display.button_up(1)
                display.click(180, 240, settle_s=0)
        self.assertEqual(commands, [
            ["keydown", "a"], ["mousemove_relative", "--", "-17", "8"],
            ["mousedown", "1"], ["keyup", "a"], ["mouseup", "1"],
            ["mousemove", "184", "244"], ["mousemove", "180", "240"], ["click", "1"],
        ])


    def test_walk_reload_chord_overlaps_and_releases_on_denied_second_edge(self):
        commands = []
        def run(args, **kwargs):
            commands.append(args[1:])
            return subprocess.CompletedProcess(args, 0, "", "")
        with patch("waw_harness.input.subprocess.run", side_effect=run):
            with XInput(":fake", backend="xdotool") as display:
                display.press_chord(("w", "r"), 0)
                gate = iter([True, False])
                display.press_chord(("w", "r"), 0, allowed=lambda: next(gate))
                self.assertFalse(display.held)
        self.assertEqual(commands, [["keydown", "w"], ["keydown", "r"],
                                    ["keyup", "r"], ["keyup", "w"], ["keydown", "w"], ["keyup", "w"]])

    def test_menu_guard_cancels_button_after_pointer_positioning(self):
        commands = []

        def run(args, **kwargs):
            commands.append(args[1:])
            return subprocess.CompletedProcess(args, 0, "", "")

        def invalidated():
            raise InputError("menu observation expired during positioning")

        with patch("waw_harness.input.subprocess.run", side_effect=run):
            with XInput(":fake", backend="xdotool") as display:
                with self.assertRaisesRegex(InputError, "menu observation expired"):
                    display.click(180, 240, settle_s=0, before_press=invalidated)
        self.assertEqual(commands, [["mousemove", "184", "244"], ["mousemove", "180", "240"]])

    def test_focus_probe_reads_expected_window_without_changing_focus(self):
        window = GameWindow(42, "CoDWaW", (0, 0), (800, 600))
        results = iter(("42\n", "43\n"))

        def run(args, **kwargs):
            self.assertEqual(args, ["xdotool", "getwindowfocus"])
            return subprocess.CompletedProcess(args, 0, next(results), "")

        with patch("waw_harness.input.subprocess.run", side_effect=run):
            with XInput(":fake", backend="xdotool") as display:
                self.assertTrue(display.is_focused(window))
                self.assertFalse(display.is_focused(window))

    def test_xlib_relative_motion_and_protocol_errors_without_a_display(self):
        events = []
        connection = SimpleNamespace(
            has_extension=lambda name: name == "XTEST",
            set_error_handler=lambda fn: setattr(connection, "on_error", fn),
            sync=lambda: None,
            close=lambda: None,
        )
        xtest = SimpleNamespace(fake_input=lambda conn, event, **kwargs: events.append((event, kwargs)))
        xlib = SimpleNamespace(
            X=SimpleNamespace(MotionNotify=6),
            display=SimpleNamespace(Display=lambda name: connection),
        )
        with patch.dict(sys.modules, {"Xlib": xlib, "Xlib.ext": SimpleNamespace(xtest=xtest)}):
            with XInput(":fake", backend="xlib") as display:
                display.move(120, 180)
                display.move_relative(-7, 13)
                connection.sync = lambda: connection.on_error(OSError("X server error"), None)
                with self.assertRaisesRegex(InputError, "XTest request failed"):
                    display.move_relative(3, -4)
        self.assertEqual(events, [
            (6, {"x": 120, "y": 180}),
            (6, {"detail": 1, "x": -7, "y": 13}),
            (6, {"detail": 1, "x": 3, "y": -4}),
        ])

    def test_failed_relative_dispatch_is_retained_as_attempt_not_confirmed_motion(self):
        def run(args, **kwargs):
            return subprocess.CompletedProcess(args, 1, "", "test backend failure")
        with patch("waw_harness.input.subprocess.run", side_effect=run):
            with XInput(":fake", backend="xdotool") as display:
                with self.assertRaises(InputError):
                    display.move_relative(5, -2)
                self.assertEqual(display.log, [])
                self.assertEqual([r[1:] for r in display.attempt_log], [("move_relative", "5,-2")])

    def test_backend_release_failure_does_not_forget_uncertain_button_or_skip_key(self):
        commands = []

        def run(args, **kwargs):
            commands.append(args[1:])
            if args[1:] == ["mouseup", "1"] and commands.count(["mouseup", "1"]) == 1:
                return subprocess.CompletedProcess(args, 1, "", "no acknowledgement")
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("waw_harness.input.subprocess.run", side_effect=run):
            display = XInput(":fake", backend="xdotool")
            display.key_down("w")
            display.button_down(1)
            with self.assertRaisesRegex(InputError, "Cannot confirm input release"):
                display.release_all()
            display.close()
        self.assertEqual(commands, [
            ["keydown", "w"], ["mousedown", "1"], ["mouseup", "1"], ["keyup", "w"], ["mouseup", "1"],
        ])


class FakeClock:
    def __init__(self):
        self.now = 10.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeDisplay:
    def __init__(self, clock):
        self.clock = clock
        self.log = []
        self.held = set()
        self.released = threading.Event()

    def _edge(self, action, control):
        self.log.append((self.clock(), action, control))
        if action.endswith("down"):
            self.held.add(control)
        else:
            self.held.discard(control)
            if not self.held:
                self.released.set()

    def key_down(self, key):
        self._edge("key_down", key)

    def key_up(self, key):
        self._edge("key_up", key)

    def button_down(self, button):
        self._edge("button_down", button)

    def button_up(self, button):
        self._edge("button_up", button)

    def move_relative(self, dx, dy):
        self.log.append((self.clock(), "look", (dx, dy)))


class TestPlayerController(unittest.TestCase):
    def cleanup_failed_controller(self, controller):
        try:
            controller.close()
        except InputError:
            pass  # The test asserts the specific rig error at the public seam.

    def test_visible_frames_drive_overlapping_chords_and_timed_relative_look(self):
        clock = FakeClock()
        display = FakeDisplay(clock)
        def observation(start, end, pixels, landmark=None):
            # Simulated capture, using the same capture midpoint contract as the rig.
            frame = Frame("visible", Path("fake.png"), "synthetic", start, end, "", "fake")
            return Observation.from_frame(frame, pixels, landmark)

        with PlayerController(display, objectives=("reach HELP",), clock=clock) as controller:
            req = controller.observe(observation(9.99, 10.01, b"spawn", "spawn"))
            self.assertTrue(controller.reply(req.token, "reach HELP"))
            clock.advance(0.1)
            before_turn = observation(10.07, 10.09, b"HELP left")
            controller.observe(before_turn, Chord(("a",), look=(-18, 3)))
            self.assertEqual(display.held, {"a"})
            clock.advance(0.1)
            visible_motion = observation(10.16, 10.18, b"HELP centered; zombie")
            controller.observe(visible_motion, Chord(("s", 1)))
            self.assertEqual(display.held, {"s", 1})
            clock.advance(0.1)
            controller.observe(observation(10.27, 10.29, b"low ammo"), Chord(("s", "r")))
            self.assertEqual(display.held, {"s", "r"})
        self.assertEqual([(action, detail) for _, action, detail in display.log], [
            ("key_down", "a"), ("look", (-18, 3)), ("key_up", "a"),
            ("key_down", "s"), ("button_down", 1), ("button_up", 1),
            ("key_down", "r"), ("key_up", "r"), ("key_up", "s"),
        ])
        self.assertFalse(display.held)
        look_dispatch = display.log[1][0]
        self.assertNotEqual(before_turn.pixels, visible_motion.pixels)
        self.assertAlmostEqual(look_dispatch - before_turn.captured_at, 0.02)
        self.assertAlmostEqual(visible_motion.captured_at - look_dispatch, 0.07)

    def start(self, **kwargs):
        clock = FakeClock()
        display = FakeDisplay(clock)
        controller = PlayerController(display, objectives=("reach HELP", "retreat"), clock=clock, **kwargs)
        self.addCleanup(controller.close)
        request = controller.observe(Observation(clock(), b"spawn", "spawn"))
        self.assertTrue(controller.reply(request.token, "reach HELP"))
        clock.advance(0.05)
        controller.observe(Observation(clock(), b"advance"), Chord(("w", 1), hold_s=0.1))
        return clock, display, controller

    def test_hard_deadlines_do_not_depend_on_a_new_frame_or_callback(self):
        clock, display, controller = self.start()
        clock.advance(0.05)
        controller.observe(Observation(clock(), b"same action"), Chord(("w", 1), hold_s=1.0))
        clock.advance(0.06)
        self.assertTrue(display.released.wait(1), "watchdog must release without another observation")
        self.assertFalse(display.held)
        self.assertEqual([(action, detail) for _, action, detail in display.log], [
            ("key_down", "w"), ("button_down", 1), ("button_up", 1), ("key_up", "w"),
        ])
        self.assertLessEqual(display.log[-1][0] - display.log[0][0], 0.12)

    def test_goal_expiry_neutralizes_even_with_a_long_chord(self):
        clock, display, controller = self.start(goal_timeout_s=0.08)
        clock.advance(0.04)
        self.assertTrue(display.released.wait(1))
        self.assertIsNone(controller.goal)
        self.assertFalse(display.held)

    def test_stale_frame_neutralizes_and_requires_new_goal(self):
        clock, display, controller = self.start(frame_timeout_s=0.08)
        clock.advance(0.09)
        self.assertTrue(display.released.wait(1))
        controller.observe(Observation(clock() - 0.09, b"delayed"), Chord(("w",)))
        self.assertFalse(display.held)
        self.assertIsNone(controller.goal)
        request = controller.observe(Observation(clock(), b"HELP", "HELP"))
        self.assertIsNotNone(request)
        self.assertTrue(controller.reply(request.token, "retreat"))
        self.assertFalse(display.held)
        clock.advance(0.02)
        controller.observe(Observation(clock(), b"HELP", "HELP"), Chord(("s",)))
        self.assertEqual(display.held, {"s"})

    def test_focus_loss_and_cancellation_release_and_reject_late_actions(self):
        clock, display, controller = self.start()
        controller.focus_lost()
        self.assertFalse(display.held)
        clock.advance(0.01)
        self.assertIsNone(controller.observe(Observation(clock(), b"HELP", "HELP"), Chord(("w",))))
        controller.focus_restored()
        clock.advance(0.01)
        request = controller.observe(Observation(clock(), b"HELP", "HELP"))
        self.assertTrue(controller.reply(request.token, "retreat"))
        clock.advance(0.01)
        controller.observe(Observation(clock(), b"HELP", "HELP"), Chord(("s", 1)))
        controller.cancel()
        self.assertFalse(display.held)
        self.assertFalse(controller.reply(request.token, "reach HELP"))
        self.assertIsNone(controller.observe(Observation(clock(), b"HELP", "HELP"), Chord(("w",))))

    def test_planner_only_at_landmark_or_bounded_stall_and_fresh_after_reply(self):
        clock = FakeClock()
        display = FakeDisplay(clock)
        with PlayerController(display, objectives=("reach HELP",), clock=clock,
                              stall_s=0.3, reply_timeout_s=0.2) as controller:
            req = controller.observe(Observation(clock(), b"spawn", "spawn"))
            clock.advance(0.1)
            self.assertIsNone(controller.observe(Observation(clock(), b"spawn", "spawn"), Chord(("w",))))
            self.assertFalse(display.held)
            self.assertFalse(controller.reply(req.token, "undeclared goal"))
            clock.advance(0.11)
            self.assertFalse(controller.reply(req.token, "reach HELP"))
            self.assertIsNone(controller.observe(Observation(clock(), b"spawn", "spawn")))
            clock.advance(0.1)
            retry = controller.observe(Observation(clock(), b"spawn", "spawn"))
            self.assertIsNotNone(retry)
            self.assertFalse(controller.reply(req.token, "reach HELP"))
            clock.advance(0.05)
            old_frame = Observation(clock(), b"spawn", "spawn")
            clock.advance(0.01)
            self.assertTrue(controller.reply(retry.token, "reach HELP"))
            controller.observe(old_frame, Chord(("w",)))
            self.assertFalse(display.held)
            clock.advance(0.01)
            controller.observe(Observation(clock(), b"spawn", "spawn"), Chord(("w",)))
            self.assertEqual(display.held, {"w"})
            clock.advance(0.01)
            next_goal = controller.observe(Observation(clock(), b"HELP", "HELP"))
            self.assertIsNotNone(next_goal)
            self.assertFalse(display.held)

    def test_interrupted_chord_acquisition_releases_all_even_ambiguous_down(self):
        for exc in (KeyboardInterrupt("interrupt"), OSError("backend disconnected")):
            with self.subTest(exc=exc):
                clock = FakeClock()
                display = FakeDisplay(clock)
                controller = PlayerController(display, objectives=("reach HELP",), clock=clock)
                self.addCleanup(self.cleanup_failed_controller, controller)
                req = controller.observe(Observation(clock(), b"spawn", "spawn"))
                controller.reply(req.token, "reach HELP")
                original = display.button_down

                def interrupted(button):
                    original(button)
                    raise exc

                display.button_down = interrupted
                clock.advance(0.01)
                with self.assertRaises(type(exc)):
                    controller.observe(Observation(clock(), b"zombie"), Chord(("w", 1)))
                self.assertFalse(display.held)
                self.assertIn("Input dispatch failed", controller.rig_error)
                with self.assertRaises(InputError):
                    controller.close()

    def test_unconfirmed_release_is_terminal_and_other_controls_are_released(self):
        clock = FakeClock()
        display = FakeDisplay(clock)
        controller = PlayerController(display, objectives=("reach HELP",), clock=clock)
        self.addCleanup(self.cleanup_failed_controller, controller)
        req = controller.observe(Observation(clock(), b"spawn", "spawn"))
        controller.reply(req.token, "reach HELP")
        clock.advance(0.01)
        controller.observe(Observation(clock(), b"zombie"), Chord(("w", 1)))

        def failed_release(button):
            raise OSError("no acknowledgement")

        display.button_up = failed_release
        controller.focus_lost()
        self.assertEqual(display.held, {1})
        self.assertIn("Cannot confirm release", controller.rig_error)
        controller.focus_restored()
        clock.advance(0.01)
        self.assertIsNone(controller.observe(Observation(clock(), b"HELP", "HELP"), Chord(("w",))))
        with self.assertRaises(InputError):
            controller.close()

    def test_slow_relative_motion_does_not_block_release_deadline(self):
        clock, display, controller = self.start()
        entered = threading.Event()
        finish = threading.Event()
        original = display.move_relative

        def slow_motion(dx, dy):
            entered.set()
            finish.wait(2)
            original(dx, dy)

        display.move_relative = slow_motion
        clock.advance(0.02)
        producer = threading.Thread(target=lambda: controller.observe(
            Observation(clock(), b"turn"), Chord(("w", 1), look=(5, 0))))
        producer.start()
        try:
            self.assertTrue(entered.wait(1))
            clock.advance(0.1)
            self.assertTrue(display.released.wait(0.5), "release must not wait on relative motion")
            self.assertFalse(display.held)
        finally:
            finish.set()
            producer.join(2)

    def test_focus_monitor_releases_even_if_frames_keep_arriving(self):
        focused = threading.Event()
        focused.set()
        clock = FakeClock()
        display = FakeDisplay(clock)
        with PlayerController(display, objectives=("reach HELP",), clock=clock,
                              focus_probe=focused.is_set) as controller:
            deadline = time.monotonic() + 1
            while not controller.focused and time.monotonic() < deadline:
                time.sleep(0.001)
            req = controller.observe(Observation(clock(), b"spawn", "spawn"))
            self.assertIsNotNone(req)
            controller.reply(req.token, "reach HELP")
            clock.advance(0.01)
            controller.observe(Observation(clock(), b"move"), Chord(("w", 1)))
            self.assertEqual(display.held, {"w", 1})
            focused.clear()
            self.assertTrue(display.released.wait(1))
            clock.advance(0.01)
            self.assertIsNone(controller.observe(Observation(clock(), b"still capturing", "HELP"),
                                                 Chord(("w",))))
            self.assertFalse(display.held)

    def test_deadline_during_unconfirmed_down_stops_play_and_retries_release(self):
        clock = FakeClock()
        display = FakeDisplay(clock)
        controller = PlayerController(display, objectives=("reach HELP",), clock=clock)
        self.addCleanup(self.cleanup_failed_controller, controller)
        request = controller.observe(Observation(clock(), b"spawn", "spawn"))
        controller.reply(request.token, "reach HELP")
        entered = threading.Event()
        finish = threading.Event()
        original = display.button_down

        def slow_down(button):
            entered.set()
            finish.wait(2)
            original(button)

        display.button_down = slow_down
        clock.advance(0.01)
        producer = threading.Thread(target=lambda: controller.observe(
            Observation(clock(), b"move"), Chord(("w", 1), hold_s=0.1)))
        producer.start()
        try:
            self.assertTrue(entered.wait(1))
            clock.advance(0.11)
            self.assertTrue(display.released.wait(1))
            self.assertIn("in-flight acquisition", controller.rig_error)
            self.assertFalse(display.held)
        finally:
            finish.set()
            producer.join(2)
            with self.assertRaises(InputError):
                controller.close()
        self.assertFalse(display.held)
        self.assertEqual(display.log[-1][1:], ("button_up", 1))
