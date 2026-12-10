"""Regression on the labelled Station landmark set (#289 blocker 2).

The fixture is 300 frames sampled from four survival takes. Each frame has a visual label
(V visible, N not visible, U unsure and not scored) and the recorded narrow and wide readings.
The tests reproduce each recorded reading from its own metrics, pin the precision and recall
before and after the wide-cue change, and check the change on synthetic facades through the
real navigation entry point. No game, capture or pixel data from the takes is needed.
"""

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_calibration as calibration  # noqa: E402
from waw_harness.playerbot import VisibleFrame  # noqa: E402
from waw_harness import playerbot_navigation as navigation  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_landmark" / "eval289.json"


def predicate(reading, tolerance):
    """The shape predicate on a recorded reading; no lit pixels means no facade."""
    if not reading.get("lit_pixels") or reading.get("relative_height") is None:
        return False
    return calibration.station_shape_recognized(
        {"vertical_bars": reading["vertical_bars"], "aspect": reading["aspect"],
         "relative_height": reading["relative_height"], "fill": reading["fill"]}, tolerance)


def confusion(frames, decide):
    tp = fp = fn = tn = 0
    for frame in frames:
        if frame["label"] == "U":
            continue
        positive, visible = decide(frame), frame["label"] == "V"
        if positive and visible:
            tp += 1
        elif positive:
            fp += 1
        elif visible:
            fn += 1
        else:
            tn += 1
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn}


class LabelledSetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(FIXTURE.read_text())
        cls.frames = cls.data["frames"]

    def test_fixture_is_the_labelled_set(self):
        self.assertEqual(len(self.frames), 300)
        labels = [frame["label"] for frame in self.frames]
        self.assertEqual({label: labels.count(label) for label in "VNU"}, {"V": 157, "N": 132, "U": 11})
        keys = [(frame["take"], frame["frame"]) for frame in self.frames]
        self.assertEqual(len(set(keys)), len(keys))
        for frame in self.frames:
            self.assertEqual(len(frame["sha256"]), 64)

    def test_recorded_narrow_flags_reproduce_the_calibrated_predicate(self):
        for frame in self.frames:
            expected = predicate(frame["narrow"], calibration.STATION_TOLERANCE)
            self.assertEqual(frame["narrow"]["recognized"], expected, frame["sha256"][:12])

    def test_recorded_wide_flags_reproduce_the_pre_change_predicate(self):
        for frame in self.frames:
            expected = predicate(frame["wide"], calibration.STATION_TOLERANCE)
            self.assertEqual(frame["wide"]["recognized"], expected, frame["sha256"][:12])

    def test_before_the_change_precision_is_perfect_and_recall_is_low(self):
        narrow = confusion(self.frames, lambda f: f["narrow"]["recognized"])
        union = confusion(self.frames, lambda f: f["narrow"]["recognized"] or f["wide"]["recognized"])
        self.assertEqual(narrow, {"tp": 6, "fp": 0, "fn": 151, "tn": 132})
        self.assertEqual(union, {"tp": 30, "fp": 0, "fn": 127, "tn": 132})

    def test_wide_cue_change_keeps_precision_and_raises_recall(self):
        union = confusion(self.frames, lambda f: f["narrow"]["recognized"]
                          or predicate(f["wide"], calibration.WIDE_TOLERANCE))
        self.assertEqual(union, {"tp": 58, "fp": 0, "fn": 99, "tn": 132})
        self.assertGreaterEqual(union["tp"] / (union["tp"] + union["fn"]), 0.36)
        self.assertEqual(union["fp"], 0)

    def test_narrow_predicate_is_unchanged_by_the_wide_tolerance(self):
        self.assertEqual(calibration.STATION_TOLERANCE["height_fraction"], [.08, .32])
        self.assertEqual(calibration.STATION_TOLERANCE["fill"], [.12, .55])
        self.assertEqual(calibration.WIDE_TOLERANCE["height_fraction"], [.05, .50])
        self.assertEqual(calibration.WIDE_TOLERANCE["fill"], [.10, .55])
        for key in ("aspect", "vertical_bars", "green_min", "green_minus_red", "green_minus_blue"):
            self.assertEqual(calibration.WIDE_TOLERANCE[key], calibration.STATION_TOLERANCE[key])


class SyntheticFacadeTests(unittest.TestCase):
    """A three-bar green facade with the real aspect and fill proportions, at a chosen height."""

    W, H = 1280, 720
    DARK, GREEN = bytes((30, 30, 30)), bytes((40, 200, 80))

    @classmethod
    def frame(cls, rel_height, centre_x=.25, centre_y=.6):
        height = round(rel_height * cls.H)
        width = round(.45 * height)
        bar = max(2, round(height / 14))
        gap = (width - 3 * bar) / 2
        left = round(centre_x * cls.W - width / 2)
        top = round(centre_y * cls.H - height / 2)
        rows = [bytearray(cls.DARK * cls.W) for _ in range(cls.H)]
        for i in range(3):
            x0 = round(left + i * (bar + gap))
            for y in range(top, top + height):
                rows[y][x0 * 3:(x0 + bar) * 3] = cls.GREEN * bar
        return VisibleFrame(0.0, cls.W, cls.H, b"".join(bytes(row) for row in rows), 3)

    def test_a_far_facade_below_the_calibrated_floor_is_found_by_the_wide_cue_only(self):
        frame = self.frame(.06)
        self.assertFalse(navigation.station_scene(frame)["recognized"])
        self.assertTrue(navigation.station_scene(frame, wide=True)["recognized"])

    def test_a_close_facade_above_the_calibrated_ceiling_is_found_by_the_wide_cue_only(self):
        frame = self.frame(.45)
        self.assertFalse(navigation.station_scene(frame)["recognized"])
        self.assertTrue(navigation.station_scene(frame, wide=True)["recognized"])

    def test_a_speck_below_the_wide_floor_is_still_not_a_facade(self):
        self.assertFalse(navigation.station_scene(self.frame(.03), wide=True)["recognized"])

    def test_the_calibrated_narrow_facade_is_still_recognized(self):
        frame = self.frame(.20, centre_x=.25, centre_y=.6)
        self.assertTrue(navigation.station_scene(frame)["recognized"])
        self.assertTrue(navigation.station_scene(frame, wide=True)["recognized"])


if __name__ == "__main__":
    unittest.main()
