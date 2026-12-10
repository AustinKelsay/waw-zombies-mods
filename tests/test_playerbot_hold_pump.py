"""Frame delivery and scene readings keep flowing through a held piece and an OCR certificate (#289 take 14).

Take 14 measured 15 frame gaps of 0.55 to 0.6 s, and every one overlapped a 0.5 s walk piece (or a 0.4 s strafe)
whose key hold slept on the control thread. The OCR worker ran through the same window, but it never blocked
the capture. These tests pin the fix: a pumped hold and a pumped certificate keep consuming fresh frames, and a
blocking hold still reproduces the gap as the control experiment.
"""
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness.input import XInput  # noqa: E402
from waw_harness.playerbot import FRESH_FRAME_S  # noqa: E402
from waw_harness.playerbot_capture import FrameMailbox  # noqa: E402
from waw_harness.playerbot_ocr_worker import OcrWorker  # noqa: E402


def frame(t):
    return SimpleNamespace(t_mono=t, width=1280, height=720, channels=3, pixels=b"")


def _completed(args):
    import subprocess
    return subprocess.CompletedProcess(args, 0, "", "")


class PressPumpTests(unittest.TestCase):
    def test_press_pumps_only_while_the_key_is_down_and_releases_after(self):
        events = []

        def run(args, **kwargs):
            events.append(args[1])
            return _completed(args)

        with patch("waw_harness.input.subprocess.run", side_effect=run):
            with XInput(":fake", backend="xdotool") as display:
                display.press("w", 0.2, pump=lambda: events.append("pump"))
        self.assertEqual(events[0], "keydown")
        self.assertEqual(events[-1], "keyup")
        pumps = events.count("pump")
        self.assertGreaterEqual(pumps, 8)  # 0.2 s in slices of at most 10 ms, with a margin for scheduling
        self.assertNotIn("pump", events[events.index("keyup"):])

    def test_press_without_pump_still_holds_for_its_duration(self):
        commands = []

        def run(args, **kwargs):
            commands.append(args[1])
            return _completed(args)

        started = time.monotonic()
        with patch("waw_harness.input.subprocess.run", side_effect=run):
            with XInput(":fake", backend="xdotool") as display:
                display.press("w", 0.15)
        self.assertGreaterEqual(time.monotonic() - started, 0.15)
        self.assertEqual(commands, ["keydown", "keyup"])


class MailboxPollTests(unittest.TestCase):
    def test_poll_delivers_each_fresh_frame_once_and_never_waits(self):
        now = [100.0]
        mailbox = FrameMailbox(clock=lambda: now[0])
        self.assertIsNone(mailbox.poll())  # nothing published: returns at once
        mailbox.publish(frame(99.9))
        delivered = mailbox.poll()
        self.assertEqual(delivered.t_mono, 99.9)
        self.assertIsNone(mailbox.poll())  # the same frame is never delivered twice
        now[0] = 101.0  # the next frame is captured at 100.2: 0.8 s old, older than FRESH_FRAME_S
        mailbox.publish(frame(100.2))
        self.assertIsNone(mailbox.poll())


class CertificatePumpTests(unittest.TestCase):
    def test_wait_for_keeps_pumping_while_its_certificate_is_read(self):
        ocr = OcrWorker({"prompt": lambda f: (time.sleep(0.3), "kar98k:gun")[1]})
        pumps = []
        value = ocr.wait_for("prompt", frame(time.monotonic()), timeout=1.0,
                             pump=lambda: pumps.append(time.monotonic()))
        self.assertEqual(value, "kar98k:gun")
        self.assertGreaterEqual(len(pumps), 5)  # the control thread was never parked for the whole read
        ocr.close()


class CaptureCadenceWithOcrTests(unittest.TestCase):
    """A 20 Hz producer, a tesseract-like OCR reader busy for 0.27 s per read, one held 1.0 s piece."""

    def _held_piece(self, *, pumped):
        mailbox = FrameMailbox()
        stop = threading.Event()

        def produce():
            while not stop.is_set():
                mailbox.publish(frame(time.monotonic()))
                time.sleep(0.05)

        ocr = OcrWorker({"prompt": lambda f: (time.sleep(0.27), "none")[1]})
        latest = {"frame": None}

        def feed():  # the scene side requests a prompt read on every fresh frame, as in the take
            while not stop.is_set():
                if latest["frame"] is not None:
                    ocr.request(latest["frame"], keys=("prompt",))
                time.sleep(0.02)

        delivered = []

        def pump():
            fresh = mailbox.poll()
            if fresh is not None:
                latest["frame"] = fresh
                delivered.append(time.monotonic())

        threads = [threading.Thread(target=produce, daemon=True), threading.Thread(target=feed, daemon=True)]
        for thread in threads:
            thread.start()
        time.sleep(0.2)
        commands = []

        def run(args, **kwargs):
            commands.append(args[1])
            return _completed(args)

        try:
            with patch("waw_harness.input.subprocess.run", side_effect=run):
                with XInput(":fake", backend="xdotool") as display:
                    display.press("w", 1.0, pump=pump if pumped else None)
        finally:
            stop.set()
            ocr.close()
        gaps = [b - a for a, b in zip(delivered, delivered[1:])]
        return max(gaps) if gaps else float("inf")

    def test_pumped_hold_keeps_frame_gaps_under_the_freshness_bound_with_ocr_running(self):
        self.assertLess(self._held_piece(pumped=True), FRESH_FRAME_S)

    def test_blocking_hold_reproduces_the_take_gap(self):
        # Control experiment: the take's 0.5 s walk piece parked the consumer for about that long.
        self.assertGreater(self._held_piece(pumped=False), 0.9)


if __name__ == "__main__":
    unittest.main()
