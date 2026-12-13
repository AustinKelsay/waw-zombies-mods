"""Clock and delivery contracts for the one-source diagnostic clip."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


class ClipFrameTests(unittest.TestCase):
    def test_diagnostic_keeps_the_client_rectangle_and_sub_frame_clock(self):
        from waw_harness.playerbot_capture import diagnostic_clip_command

        command = diagnostic_clip_command(":42", (17, 59, 1280, 720), Path("trial 1.mp4"))
        self.assertEqual(command.count("-i"), 1)
        self.assertEqual(command[-1], "trial 1.mp4")
        for flag, expected in [("-i", ":42+17,59"), ("-video_size", "1280x720"), ("-draw_mouse", "0"),
                               ("-framerate", "20"), ("-fps_mode", "passthrough"),
                               ("-enc_time_base:v", "1:1000000")]:
            self.assertEqual(command[command.index(flag) + 1], expected)
        self.assertNotIn("-r", command)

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
