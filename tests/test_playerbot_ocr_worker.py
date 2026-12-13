"""Off-path OCR worker: the look tick never waits, and stale readings never certify (#289, 2026-12-10).

Fake OCR readers stand in for tesseract, so the tests are fast and offline. The slow reader sleeps 0.9 s,
the cost of a whole frame, to prove the control tick is unaffected.
"""
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_hud  # noqa: E402
from waw_harness import playerbot_ocr_worker as worker_mod  # noqa: E402
from waw_harness.playerbot_ocr_worker import OcrWorker  # noqa: E402
from waw_harness.playerbot_wallbuy import debit_confirmed  # noqa: E402


def frame(t):
    return SimpleNamespace(t_mono=t, width=1280, height=720, channels=3, pixels=b"")


def constant_readers(**values):
    return {key: (lambda f, v=value: v) for key, value in values.items()}


def slow(seconds, value):
    def read(_frame):
        time.sleep(seconds)
        return value
    return read


class FakeClock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class LookTickTests(unittest.TestCase):
    def test_a_900_ms_ocr_never_delays_the_10_hz_look_tick(self):
        readers = {"prompt": slow(.9, "kar98k:gun"), "panel": slow(.9, False), "score": slow(.9, 500),
                   "name": slow(.9, "Colt M1911"), "clip": slow(.9, 2), "reserve": slow(.9, 32)}
        ocr = OcrWorker(readers)
        ocr.set_phase("shop")
        try:
            durations = []
            ticks = 0
            end = time.monotonic() + 2.0
            while time.monotonic() < end:
                start = time.monotonic()
                f = frame(start)
                ocr.request(f)              # the scene reader's per-frame call
                ocr.snapshot_labels()        # the control tick's read of the latest result
                durations.append(time.monotonic() - start)
                ticks += 1
                time.sleep(max(0.0, .1 - (time.monotonic() - start)))
            self.assertGreaterEqual(ticks, 15)
            self.assertLess(max(durations), .05, f"a tick waited for OCR: {max(durations):.3f}s")
        finally:
            ocr.close(timeout=5)

    def test_a_request_returns_at_once_even_while_a_read_is_in_progress(self):
        gate = threading.Event()
        ocr = OcrWorker({"prompt": lambda f: (gate.wait(5), "none")[1]})
        ocr.set_phase("shop")
        try:
            start = time.monotonic()
            ocr.request(frame(1.0))
            ocr.request(frame(1.1))  # a newer frame while the first is still being read
            self.assertLess(time.monotonic() - start, .05)
        finally:
            gate.set()
            ocr.close(timeout=5)

    def test_the_newest_frame_wins_and_bands_merge_while_a_read_is_pending(self):
        seen = []
        ocr = OcrWorker({"prompt": lambda f: seen.append(("prompt", f.t_mono)) or "none",
                         "score": lambda f: seen.append(("score", f.t_mono)) or 500}, cadence={"score": 0.0})
        ocr.set_phase("shop")
        try:
            ocr.request(frame(1.0), keys=("prompt",))
            ocr.request(frame(2.0), keys=("score",))
            deadline = time.monotonic() + 2
            while ocr.completed < 2 and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertIn(("score", 2.0), seen)
            self.assertNotIn(("prompt", 1.0), seen[1:], "a merged key must read the newest frame")
        finally:
            ocr.close()


class CertificationTests(unittest.TestCase):
    def test_a_press_is_certified_only_by_a_reading_on_that_exact_frame(self):
        ocr = OcrWorker(constant_readers(prompt="kar98k:gun"))
        ocr.set_phase("wall_buy")
        try:
            certified = frame(5.0)
            self.assertEqual(ocr.wait_for("prompt", certified, timeout=2), "kar98k:gun")
        finally:
            ocr.close()

    def test_a_fresh_reading_from_another_frame_never_certifies_a_press(self):
        gate = threading.Event()

        def prompt_reader(f):
            if f.t_mono == 2.0:
                gate.wait(5)  # the certified frame's read is still in progress
            return "kar98k:gun" if f.t_mono == 1.0 else "none"

        ocr = OcrWorker({"prompt": prompt_reader})
        ocr.set_phase("wall_buy")
        try:
            self.assertEqual(ocr.wait_for("prompt", frame(1.0), timeout=2), "kar98k:gun")
            # A fresh kar98k reading exists, but it is frame 1.0's, not the certified frame's 2.0.
            self.assertIsNone(ocr.wait_for("prompt", frame(2.0), timeout=.2))
        finally:
            gate.set()
            ocr.close()

    def test_a_reading_older_than_its_freshness_bound_is_unknown_to_every_caller(self):
        clock = FakeClock(100.0)
        ocr = OcrWorker(constant_readers(prompt="kar98k:gun"), clock=clock)
        ocr.set_phase("shop")
        try:
            ocr.request(frame(100.0))
            deadline = time.monotonic() + 2
            while ocr.completed < 1 and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual(ocr.value("prompt"), "kar98k:gun")
            clock.t += worker_mod.MAX_AGE_S["prompt"] + .01
            self.assertIsNone(ocr.value("prompt"))
            self.assertNotIn("shop_prompt", ocr.snapshot_labels())
        finally:
            ocr.close()

    def test_an_unknown_wait_is_none_not_a_guess(self):
        ocr = OcrWorker(constant_readers(prompt=None))
        ocr.set_phase("wall_buy")
        try:
            self.assertIsNone(ocr.wait_for("prompt", frame(3.0), timeout=2))
        finally:
            ocr.close()


class DebitFreshnessTests(unittest.TestCase):
    def test_a_score_read_from_before_the_press_never_confirms_a_debit(self):
        clock = FakeClock(10.0)
        ocr = OcrWorker(constant_readers(score=300, prompt="none"), clock=clock)
        ocr.set_phase("wall_buy")
        try:
            ocr.request(frame(10.0))
            deadline = time.monotonic() + 2
            while ocr.completed < 2 and time.monotonic() < deadline:
                time.sleep(.01)
            labels = ocr.snapshot_labels()
            self.assertEqual(labels["score_t"], 10.0)
            # The press began at 10.5: a score captured at 10.0 cannot show that debit.
            self.assertFalse(debit_confirmed(labels, before=500, price=200, frame_t=labels["score_t"], since=10.5))
        finally:
            ocr.close()


class CadenceTests(unittest.TestCase):
    def test_score_is_read_at_1_hz_and_at_the_fast_rate_during_a_wall_buy(self):
        clock = FakeClock(0.0)
        ocr = OcrWorker(constant_readers(score=500), clock=clock)
        ocr.set_phase("shop")
        try:
            self.assertIn("score", ocr.request(frame(0.0), now=0.0))
            self.assertNotIn("score", ocr.request(frame(0.5), now=0.5))
            self.assertIn("score", ocr.request(frame(1.0), now=1.0))
            ocr.set_phase("wall_buy")
            ocr.set_fast_score(True)
            self.assertIn("score", ocr.request(frame(1.25), now=1.25))
        finally:
            ocr.close()

    def test_an_idle_worker_requests_nothing(self):
        ocr = OcrWorker(constant_readers(prompt="none"))
        try:
            self.assertEqual(ocr.request(frame(1.0), now=1.0), ())
        finally:
            ocr.close()

    def test_a_reader_failure_reads_unknown_and_the_worker_keeps_running(self):
        def broken(_frame):
            raise RuntimeError("tesseract glitch")
        ocr = OcrWorker({"prompt": broken, "score": constant_readers(score=500)["score"]})
        ocr.set_phase("shop")
        try:
            ocr.request(frame(1.0), keys=("prompt", "score"))
            deadline = time.monotonic() + 2
            while ocr.completed < 2 and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertIsNone(ocr.value("prompt"))
            self.assertEqual(ocr.value("score"), 500)
            self.assertTrue(any("tesseract glitch" in e for e in ocr.errors))
        finally:
            ocr.close()

    def test_close_stops_the_worker_thread(self):
        ocr = OcrWorker(constant_readers(prompt="none"))
        ocr.close(timeout=2)
        self.assertFalse(ocr.thread.is_alive())


class DecisionPathTests(unittest.TestCase):
    """Clip and reserve are informational evidence only (#289 2026-12-10): no decision path consumes them."""

    def test_decision_labels_never_carry_clip_or_reserve(self):
        ocr = OcrWorker(constant_readers(prompt="kar98k:gun", score=500, name="Colt M1911", clip=2, reserve=32))
        ocr.set_phase("shop")
        try:
            ocr.request(frame(1.0))
            deadline = time.monotonic() + 2
            while ocr.completed < 5 and time.monotonic() < deadline:
                time.sleep(.01)
            labels = ocr.snapshot_labels()
            self.assertNotIn("clip", labels)
            self.assertNotIn("reserve", labels)
            self.assertEqual(labels["equipped"], "colt")
            self.assertEqual(ocr.informational()["clip"]["value"], 2)  # recorded for evidence
        finally:
            ocr.close()

    def test_the_hud_decision_labels_exclude_ammo(self):
        self.assertFalse(hasattr(playerbot_hud, "read_clip"))
        self.assertFalse(hasattr(playerbot_hud, "read_reserve"))

    def test_only_the_ocr_modules_call_the_ammo_readers(self):
        allowed = {"playerbot_ocr.py", "playerbot_ocr_worker.py"}
        callers = set()
        for path in (ROOT / "scripts" / "waw_harness").glob("*.py"):
            text = path.read_text()
            if "read_clip(" in text or "read_reserve(" in text or "read_clip_band(" in text:
                callers.add(path.name)
        self.assertLessEqual(callers, allowed, f"an ammo reader is consumed outside OCR: {callers - allowed}")

    def test_the_scene_reader_takes_text_from_the_worker_without_synchronous_ocr(self):
        from waw_harness import playerbot_scene
        blank = SimpleNamespace(t_mono=2.0, width=1280, height=720, channels=3, pixels=bytes(1280 * 720 * 3))
        ocr = OcrWorker(constant_readers(prompt="none", score=500))
        ocr.set_phase("shop")
        try:
            original = playerbot_hud.shop_labels
            playerbot_hud.shop_labels = lambda *a, **k: (_ for _ in ()).throw(AssertionError("sync OCR on scene path"))
            try:
                reading = playerbot_scene.analyze_frame(blank, ocr=ocr)
            finally:
                playerbot_hud.shop_labels = original
            self.assertIsNotNone(reading)
        finally:
            ocr.close()


class CertifiedReadUnderSceneLoadTests(unittest.TestCase):
    """Real threads. A certificate is never overwritten by background scene requests (#289 take 15).

    The scene reader offers its newest frame every 0.1 s, and every offer used to replace the one pending frame. Take 15
    certified 0 of 60 prompt frames after the purchase that way and ended ``no_post_stop_frame``.
    """

    def scene_stream(self, ocr, stop):
        def run():
            while not stop.is_set():
                ocr.request(frame(time.monotonic()))  # what analyze_frame does for every scene reading
                time.sleep(.1)
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread

    def test_certified_prompts_are_read_while_the_scene_stream_offers_frames(self):
        readers = {"prompt": slow(.27, "kar98k:gun"), "panel": slow(.1, False), "score": slow(.1, 300),
                   "name": slow(.1, "Kar98k"), "clip": slow(.1, 5), "reserve": slow(.1, 20)}
        ocr = OcrWorker(readers)
        ocr.set_phase("wall_buy")
        stop = threading.Event()
        self.scene_stream(ocr, stop)
        try:
            time.sleep(.3)
            values = [ocr.wait_for("prompt", frame(time.monotonic()), timeout=.6) for _ in range(5)]
        finally:
            stop.set()
            ocr.close()
        self.assertEqual(values, ["kar98k:gun"] * 5)

    def test_a_certified_score_is_read_while_the_scene_stream_offers_frames(self):
        readers = {"prompt": slow(.27, "kar98k:gun"), "panel": slow(.1, False), "score": slow(.2, 300),
                   "name": slow(.1, "Kar98k"), "clip": slow(.1, 5), "reserve": slow(.1, 20)}
        ocr = OcrWorker(readers)
        ocr.set_phase("wall_buy")
        stop = threading.Event()
        self.scene_stream(ocr, stop)
        try:
            time.sleep(.3)
            value = ocr.wait_for("score", frame(time.monotonic()), timeout=.6)
        finally:
            stop.set()
            ocr.close()
        self.assertEqual(value, 300)

    def test_a_certificate_returns_the_reading_of_its_own_frame_only(self):
        ocr = OcrWorker({"prompt": lambda f: f"prompt@{f.t_mono:.1f}"})
        try:
            a, b = frame(10.0), frame(20.0)
            self.assertEqual(ocr.wait_for("prompt", a, timeout=1.0), "prompt@10.0")
            self.assertEqual(ocr.wait_for("prompt", b, timeout=1.0), "prompt@20.0")
            self.assertEqual(ocr.wait_for("prompt", a, timeout=1.0), "prompt@10.0")  # its own frame, kept
        finally:
            ocr.close()

    def test_a_certificate_waits_at_most_one_band_behind_a_background_batch(self):
        # A six-band batch of 0.2 s bands was in flight. The certificate goes after the band in progress, not after the batch.
        readers = {key: slow(.2, key) for key in ("clip", "name", "panel", "prompt", "reserve", "score")}
        ocr = OcrWorker(readers)
        ocr.set_phase("shop")
        try:
            ocr.request(frame(time.monotonic()))
            time.sleep(.05)
            start = time.monotonic()
            value = ocr.wait_for("prompt", frame(start), timeout=.6)
            elapsed = time.monotonic() - start
        finally:
            ocr.close()
        self.assertEqual(value, "prompt")
        self.assertLess(elapsed, .5)


class CertificateLatencyTests(unittest.TestCase):
    """A certificate waits for its own read, never for a backlog (#289 take 17: certified 8 to 16 s after a stop).

    Tesseract takes about 150 ms a band and a prompt certificate reads three bands (the panel title, the close text
    and the prompt), so it costs about 0.45 s on an idle worker. A timed-out wait used to leave its job queued, so every
    later certificate queued behind stale frames until the queue was full and new ones were dropped.
    """

    BAND_S = .15

    def banded_ocr(self):
        """The real OCR reader functions with every tesseract band faked at BAND_S: the prompt reads kar98k:gun."""
        from unittest import mock
        from waw_harness import playerbot_ocr as ocr_mod

        def band(value):
            def read(*args):
                time.sleep(self.BAND_S)
                return value
            return read

        # A title and a Close each stack two strips into one OCR request. Stub the
        # actual stacked calls so this measures three 150 ms reads even without Tesseract.
        return mock.patch.multiple(ocr_mod, _panel_words=band([]),
                                   read_prompt_band=band("kar98k:gun"), read_score_band=band(300),
                                   read_name_band=band("Kar98k"), read_clip_band=band(5), read_reserve_band=band(20))

    def test_a_certificate_is_read_within_one_second_of_a_stop_under_scene_load(self):
        from waw_harness.playerbot_wallbuy import certify_post_stop_frame
        blank = bytes(1280 * 720 * 3)

        def picture(t):
            return SimpleNamespace(t_mono=t, width=1280, height=720, channels=3, pixels=blank)

        with self.banded_ocr():
            ocr = OcrWorker()
            ocr.set_phase("wall_buy")
            ocr.set_fast_score(True)
            stop = threading.Event()

            def scene_stream():
                while not stop.is_set():  # the scene reader offers its newest frame every 0.1 s
                    ocr.request(picture(time.monotonic()))
                    time.sleep(.1)
            threading.Thread(target=scene_stream, daemon=True).start()
            latencies = []
            try:
                time.sleep(.3)
                for _ in range(4):
                    stopped_at = time.monotonic()

                    def next_frame():
                        time.sleep(.05)  # 20 fps
                        return picture(time.monotonic())
                    frame_, label = certify_post_stop_frame(
                        next_frame, [(stopped_at, "key_up", "s")],
                        lambda f: ocr.wait_for("prompt", f, timeout=1.0))
                    latencies.append((label, time.monotonic() - stopped_at))
                    time.sleep(.3)
            finally:
                stop.set()
                ocr.close()
        for label, seconds in latencies:
            self.assertEqual(label, "kar98k:gun")
            self.assertLess(seconds, 1.0)

    def test_a_timed_out_certificate_never_delays_the_next_one(self):
        def slow_prompt(f):
            time.sleep(.4)
            return f"prompt@{f.t_mono:.2f}"

        ocr = OcrWorker({"prompt": slow_prompt})
        try:
            for i in range(5):  # five waits that give up before their 0.4 s read finishes
                self.assertIsNone(ocr.wait_for("prompt", frame(10.0 + i), timeout=.1))
            start = time.monotonic()
            value = ocr.wait_for("prompt", frame(20.0), timeout=1.0)
            elapsed = time.monotonic() - start
        finally:
            ocr.close()
        self.assertEqual(value, "prompt@20.00")
        self.assertLess(elapsed, .9)  # at most the read in progress, then its own read: never the five stale frames


if __name__ == "__main__":
    unittest.main()
