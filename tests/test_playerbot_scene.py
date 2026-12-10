"""Scene readings never run on the control loop (#252 active-look gap fix).

The #252 gap certificate fails any active-look packet interval over 150 ms.
These tests reproduce that stall with a deliberately heavy reader, then prove
the off-loop reader keeps every packet interval under the limit.
"""
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness import playerbot_scene as scene  # noqa: E402

GAP_LIMIT_S = .15
LOOK_PERIOD_S = .033


def busy(seconds):
    """Pure-Python work: it holds the interpreter like the real pixel readers do."""
    end = time.monotonic() + seconds
    total = 0
    while time.monotonic() < end:
        total += 1
    return total


def frame_at(t):
    return SimpleNamespace(t_mono=t)


def heavy_reading(frame):
    busy(.15)
    return scene.SceneReading(frame.t_mono, {}, {}, None, {})


def drive(duration_s, read):
    """A look loop that sends one packet per period and reads frames as it goes."""
    packets = []
    end = time.monotonic() + duration_s
    while time.monotonic() < end:
        now = time.monotonic()
        packets.append(now)
        read(now)
        time.sleep(max(0.0, LOOK_PERIOD_S - (time.monotonic() - now)))
    return packets


def largest_gap(packets):
    return max((b - a for a, b in zip(packets, packets[1:])), default=0.0)


class ControlLoopStallTests(unittest.TestCase):
    def test_inline_reading_on_the_look_loop_creates_a_gap_over_the_limit(self):
        # This is the pre-fix shape: the control thread reads every frame itself.
        def inline(now):
            heavy_reading(frame_at(now))

        packets = drive(1.0, inline)
        self.assertGreater(largest_gap(packets), GAP_LIMIT_S)

    def test_off_loop_reading_keeps_every_look_packet_under_the_gap_limit(self):
        reader = scene.SceneReader(heavy_reading)
        try:
            def offer_and_read(now):
                reader.offer(frame_at(now))
                reader.latest(now)

            packets = drive(2.0, offer_and_read)
            self.assertLess(largest_gap(packets), GAP_LIMIT_S)
            self.assertGreater(reader.completed, 0)
        finally:
            reader.close()

    def test_offer_and_latest_return_at_once_while_a_reading_is_running(self):
        reader = scene.SceneReader(lambda frame: (busy(.5), scene.SceneReading(frame.t_mono, {}, {}, None, {}))[1])
        try:
            reader.offer(frame_at(time.monotonic()))
            started = time.monotonic()
            reader.offer(frame_at(time.monotonic()))
            reader.latest()
            self.assertLess(time.monotonic() - started, .05)
        finally:
            reader.close(timeout=3)


class ReadThroughTests(unittest.TestCase):
    def test_the_first_frame_is_read_before_the_loop_starts(self):
        # The initial landmark check runs once before any look packet, so it may wait.
        reader = scene.SceneReader(lambda frame: scene.SceneReading(frame.t_mono, {"recognized": True}, {}, None, {}))
        try:
            frame = frame_at(time.monotonic())
            reading = reader.read_through(frame, timeout=2)
            self.assertIsNotNone(reading)
            self.assertTrue(reading.station["recognized"])
            self.assertEqual(reading.t_mono, frame.t_mono)
        finally:
            reader.close()

    def test_a_read_through_that_times_out_is_unknown(self):
        reader = scene.SceneReader(lambda frame: (busy(1.0), scene.SceneReading(frame.t_mono, {}, {}, None, {}))[1])
        try:
            self.assertIsNone(reader.read_through(frame_at(time.monotonic()), timeout=.05))
        finally:
            reader.close(timeout=3)


class DutyCycleTests(unittest.TestCase):
    def test_the_reader_analyses_at_most_ten_frames_a_second_however_fast_it_is_offered(self):
        # Offered at 50 Hz, the worker must leave most of the interpreter to the capture
        # and control threads (a 40 ms reading on every 20 fps frame starves them).
        reader = scene.SceneReader(lambda frame: scene.SceneReading(frame.t_mono, {}, {}, None, {}))
        try:
            started = time.monotonic()
            while time.monotonic() - started < 1.0:
                reader.offer(frame_at(time.monotonic()))
                time.sleep(.02)
            self.assertLessEqual(reader.completed, 11)
            self.assertGreaterEqual(reader.completed, 8)
        finally:
            reader.close()


class FreshnessTests(unittest.TestCase):
    def test_a_reading_older_than_the_age_limit_is_unknown_not_reused(self):
        reader = scene.SceneReader(lambda frame: scene.SceneReading(frame.t_mono, {}, {}, None, {}))
        try:
            reader.offer(frame_at(10.0))
            deadline = time.monotonic() + 2
            while reader.latest(now=10.0) is None and time.monotonic() < deadline:
                time.sleep(.005)
            self.assertIsNotNone(reader.latest(now=10.1))
            self.assertIsNone(reader.latest(now=10.0 + scene.SCENE_MAX_AGE_S + .01))
        finally:
            reader.close()

    def test_age_reports_the_newest_reading_even_when_it_is_too_old_to_use(self):
        # Staleness is measured, not hidden: the survival evidence counts stale frames separately from none.
        reader = scene.SceneReader(lambda frame: scene.SceneReading(frame.t_mono, {}, {}, None, {}))
        try:
            self.assertIsNone(reader.age(now=10.0))
            reader.offer(frame_at(10.0))
            deadline = time.monotonic() + 2
            while reader.age(now=10.0) is None and time.monotonic() < deadline:
                time.sleep(.005)
            self.assertAlmostEqual(reader.age(now=10.2), .2, places=6)
            self.assertIsNone(reader.latest(now=10.0 + scene.SCENE_MAX_AGE_S + .01))
            self.assertGreater(reader.age(now=10.0 + scene.SCENE_MAX_AGE_S + .01), scene.SCENE_MAX_AGE_S)
        finally:
            reader.close()

    def test_a_failing_analysis_is_recorded_and_never_becomes_a_reading(self):
        def bad(frame):
            raise ValueError("unreadable frame")

        reader = scene.SceneReader(bad)
        try:
            reader.offer(frame_at(5.0))
            deadline = time.monotonic() + 2
            while not reader.errors and time.monotonic() < deadline:
                time.sleep(.005)
            self.assertEqual(reader.errors, ["unreadable frame"])
            self.assertIsNone(reader.latest(now=5.0))
        finally:
            reader.close()


if __name__ == "__main__":
    unittest.main()
