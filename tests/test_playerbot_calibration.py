"""Offline contract for versioned game-rig calibration metadata."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness.playerbot_calibration import CalibrationError, load_latest, save_record


class CalibrationRecordTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = {
            "build_id": "test-build",
            "capture_backend": "import",
            "input_backend": "xlib",
            "client_size": [1280, 720],
            "dvars": {"cg_fov": "90", "sensitivity": "2", "m_yaw": "0.022",
                      "m_pitch": "0.022", "m_filter": "0", "m_invert": "0"},
        }

    @property
    def measurements(self):
        return {
            "axes": {"yaw": {"min_deg_per_count": -0.12, "max_deg_per_count": -0.10},
                     "pitch": {"min_deg_per_count": 0.10, "max_deg_per_count": 0.12}},
            "pitch_clamp": [-85, 85],
            "pose_trials": [{"counts": [16, 0], "delta": [-1.76, 0]}],
            "latency": {"count": 1, "misses": 0},
            "release": {"budget_ms": 100, "worst_ms": 12},
            "landmarks": {"standing": 5, "moving": 4},
            "checks": {key: True for key in (
                "axis_response", "pitch_clamp", "latency", "overlap",
                "release", "landmarks")},
        }

    def test_metadata_only_v1_pass_requires_recalibration(self):
        path = self.save_success("legacy")
        record = json.loads(path.read_text())
        record["schema_version"] = 1
        record.pop("measurements")
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(CalibrationError, "Unsupported record schema"):
            load_latest(self.root, self.settings)

    def test_metadata_only_v2_pass_requires_recalibration(self):
        path = self.save_success("metadata")
        record = json.loads(path.read_text())
        record.pop("measurements")
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(CalibrationError, "measured"):
            load_latest(self.root, self.settings)

    def test_failed_required_check_cannot_certify(self):
        path = self.save_success("failed-check")
        record = json.loads(path.read_text())
        record["measurements"]["checks"]["release"] = False
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(CalibrationError, "release"):
            load_latest(self.root, self.settings)

    def save_success(self, name, *, settings=None):
        directory = self.root / name
        directory.mkdir()
        (directory / "diagnostic.txt").write_text("Game client was visible")
        return save_record(directory, settings=settings or self.settings,
                           evidence=["diagnostic.txt"], measurements=self.measurements)

    def test_failed_record_remains_readable_but_cannot_be_selected(self):
        path = save_record(self.root / "failed", settings=self.settings,
                           diagnostic="No valid client frames", evidence=[])
        record = json.loads(path.read_text())
        self.assertEqual(record["schema_version"], 2)
        self.assertEqual(record["settings"], self.settings)
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["diagnostic"], "No valid client frames")
        with self.assertRaisesRegex(CalibrationError, "No valid client frames"):
            load_latest(self.root, self.settings)

    def test_newest_matching_record_ignores_other_build(self):
        self.save_success("old")
        expected = self.save_success("new")
        self.save_success("other", settings={**self.settings, "build_id": "different"})
        path, record = load_latest(self.root, self.settings)
        self.assertEqual(path, expected)
        self.assertEqual(record["settings"], self.settings)

    def test_newer_failed_diagnostic_invalidates_old_success(self):
        self.save_success("old")
        save_record(self.root / "failed", settings=self.settings,
                    diagnostic="No client", evidence=[])
        with self.assertRaisesRegex(CalibrationError, "No client"):
            load_latest(self.root, self.settings)

    def test_changed_setup_requires_new_diagnostic(self):
        self.save_success("old")
        for changed in (
            {"build_id": "other"},
            {"client_size": [800, 600]},
            {"capture_backend": "ffmpeg"},
            {"input_backend": "xdotool"},
            {"dvars": {**self.settings["dvars"], "cg_fov": "65"}},
        ):
            with self.subTest(changed=changed):
                with self.assertRaisesRegex(CalibrationError, "Recalibration required"):
                    load_latest(self.root, {**self.settings, **changed})

    def test_blank_and_missing_evidence_never_pass(self):
        with self.assertRaisesRegex(CalibrationError, "Blank"):
            save_record(self.root / "blank", settings=self.settings, evidence=[])
        path = self.save_success("lost")
        (path.parent / "diagnostic.txt").unlink()
        with self.assertRaisesRegex(CalibrationError, "Missing or invalid evidence"):
            load_latest(self.root, self.settings)

    def test_invalid_record_and_outside_evidence_are_rejected(self):
        directory = self.root / "invalid"
        directory.mkdir()
        (self.root / "outside.txt").write_text("Not part of the bundle")
        with self.assertRaisesRegex(CalibrationError, "invalid evidence"):
            save_record(directory, settings=self.settings, evidence=["../outside.txt"])
        (directory / "calibration.json").write_text("{}")
        with self.assertRaisesRegex(CalibrationError, "Unsupported record schema"):
            load_latest(self.root, self.settings)

class PoseMeasurementTests(unittest.TestCase):
    def test_yaw_delta_wraps_both_directions(self):
        from waw_harness.playerbot_calibration import Pose, pose_delta

        before = Pose(1, 1000, 10.0, 179.5, (1, 2, 3), 10.0, 10.1)
        after = Pose(2, 1100, 8.5, -179.5, (1, 2, 3), 10.1, 10.2)
        self.assertEqual(pose_delta(before, after), (1.0, -1.5))
        self.assertEqual(pose_delta(after, before), (-1.0, 1.5))

    def test_transition_interval_is_bounded_by_pose_not_ack(self):
        from waw_harness.playerbot_calibration import Pose, transition_bounds

        before = Pose(1, 1000, 10.0, 15.0, (1, 2, 3), 9.9, 10.0)
        unchanged = Pose(2, 1100, 10.0, 15.0, (1, 2, 3), 10.1, 10.2)
        changed = Pose(3, 1200, 10.0, 16.0, (1, 2, 3), 10.2, 10.3)
        self.assertEqual(transition_bounds(before, [unchanged, changed], 10.0), (100.0, 300.0))
        self.assertIsNone(transition_bounds(before, [unchanged], 10.0))

    def test_unresolved_when_clock_bracket_is_too_wide(self):
        from waw_harness.playerbot_calibration import Pose, transition_bounds

        before = Pose(1, 1000, 0, 0, (0, 0, 0), 10.0, 10.1)
        delayed = Pose(2, 1200, 0, 1, (0, 0, 0), 10.2, 11.1)
        self.assertIsNone(transition_bounds(before, [delayed], 10.1))

    def test_translation_is_not_a_camera_response(self):
        from waw_harness.playerbot_calibration import Pose, transition_bounds

        before = Pose(1, 1000, 0, 0, (0, 0, 0), 10.0, 10.1)
        shifted = Pose(2, 1100, 0, 0, (1, 1, 0), 10.2, 10.3)
        self.assertIsNone(transition_bounds(before, [shifted], 10.1))

    def test_static_station_recognition_rejects_plain_green_patch(self):
        from waw_harness.capture import Image
        from waw_harness.playerbot_calibration import recognize_station_landmark

        # A sparse narrow illuminated facade with a cap and vertical strips.
        w, h = 128, 72
        def scene(mode):
            rows = []
            for y in range(h):
                row = bytearray()
                for x in range(w):
                    inside = 25 <= x <= 30 and 30 <= y <= 41
                    lit = inside and (mode == "patch" or y == 30 or x in (25, 30))
                    row.extend((70, 150, 90) if lit and mode != "blank" else (50, 50, 50))
                rows.append(bytes(row))
            return Image(w, h, 3, rows)

        self.assertTrue(recognize_station_landmark(scene("facade"))["recognized"])
        self.assertFalse(recognize_station_landmark(scene("patch"))["recognized"])
        self.assertFalse(recognize_station_landmark(scene("blank"))["recognized"])
