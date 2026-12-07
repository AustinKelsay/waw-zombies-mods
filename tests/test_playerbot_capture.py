"""Clock and delivery contracts for the one-source diagnostic clip."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


class ClipFrameTests(unittest.TestCase):
    def test_timestamp_is_capture_pts_not_pipe_arrival_and_sequence_is_strict(self):
        from waw_harness.playerbot_capture import CaptureClock

        clock = CaptureClock(wall_to_mono=-1000)
        self.assertIsNone(clock.parse("ffmpeg status"))
        self.assertEqual(clock.parse("[Parsed_showinfo_2 @ x] n: 0 pts:1000500000 pts_time:1000.5"), (0, .5))
        self.assertEqual(clock.parse("[Parsed_showinfo_2 @ x] n: 1 pts:1000550000 pts_time:1000.55")[0], 1)
        with self.assertRaises(ValueError):
            clock.parse("[Parsed_showinfo_2 @ x] n: 3 pts:1000600000 pts_time:1000.6")

    def test_latest_delivery_never_repeats_a_consumed_or_stale_frame(self):
        from waw_harness.playerbot import VisibleFrame
        from waw_harness.playerbot_capture import FrameMailbox

        now = [10.]
        box = FrameMailbox(clock=lambda: now[0])
        old = VisibleFrame(9.4, 1, 1, b"rgb", 3)
        fresh = VisibleFrame(9.9, 1, 1, b"rgb", 3)
        next_frame = VisibleFrame(9.95, 1, 1, b"xyz", 3)
        box.publish(old)
        with self.assertRaises(TimeoutError):
            box.take(timeout=0)
        box.publish(fresh)
        box.publish(next_frame)
        self.assertEqual(box.take(timeout=0), next_frame)
        with self.assertRaises(TimeoutError):
            box.take(timeout=0)
