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

    def save_success(self, name, *, settings=None):
        directory = self.root / name
        directory.mkdir()
        (directory / "diagnostic.txt").write_text("Game client was visible")
        return save_record(directory, settings=settings or self.settings,
                           evidence=["diagnostic.txt"])

    def test_failed_record_remains_readable_but_cannot_be_selected(self):
        path = save_record(self.root / "failed", settings=self.settings,
                           diagnostic="No valid client frames", evidence=[])
        record = json.loads(path.read_text())
        self.assertEqual(record["schema_version"], 1)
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
