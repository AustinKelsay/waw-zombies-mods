"""Offline preboot provenance and leased test-game profile restoration."""
from contextlib import contextmanager
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_playerbot_guided as runner
from waw_harness.playerbot_calibration import CalibrationError
from waw_harness.playerbot_recorder import digest


class GuidedRunnerTests(unittest.TestCase):
    def test_failed_run_keeps_launch_guidance_and_restores_before_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dist = root / "dist"
            (dist / "test").mkdir(parents=True)
            (dist / "test/manifest.json").write_text('{"profile":"test","build_id":"fake"}')
            profiles = root / "appdata/players/profiles"
            (profiles / "WaveTest").mkdir(parents=True)
            active, config = profiles / "active.txt", profiles / "WaveTest/config.cfg"
            active.write_bytes(b"WaveTest")
            config.write_bytes(b"before")
            calibration = root / "calibration.json"
            calibration.write_bytes(b"synthetic passing calibration")
            log_root = root / "artifacts"

            @contextmanager
            def lease(*_):
                yield
                self.assertEqual(active.read_bytes(), b"WaveTest")
                self.assertEqual(config.read_bytes(), b"before")

            def fail(_):
                launch, = log_root.glob("guided-launch-*.json")
                document = json.loads(launch.read_text())
                self.assertEqual(document["aim_source"], "engine_guided")
                self.assertEqual(document["calibration_digest"], digest(calibration))
                config.write_bytes(b"changed")
                active.write_bytes(b"changed")
                return 1

            with (patch.object(runner, "ARTIFACT_ROOT", root),
                  patch.object(runner.build_mod, "DIST_DIR", dist / "waw_gauntlet"),
                  patch.object(runner, "matching_calibration", return_value=calibration),
                  patch.object(runner.session, "appdata_for", return_value=root / "appdata"),
                  patch.object(runner.session, "playtest_lease", side_effect=lease),
                  patch.object(runner.run_scenarios, "main", side_effect=fail),
                  patch.dict("os.environ", {}, clear=False)):
                self.assertEqual(runner.run(log_root, root), 1)
            verification, = log_root.glob("profile-restore-*.json")
            self.assertTrue(all(value["equal"] for value in json.loads(verification.read_text()).values()))

    def test_release_and_missing_exact_calibration_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(CalibrationError, "test build"):
                runner.matching_calibration(root, {"profile": "release", "build_id": "other"})
            with self.assertRaisesRegex(CalibrationError, "exact test artifact"):
                runner.matching_calibration(root, {"profile": "test", "build_id": "other"})


if __name__ == "__main__":
    unittest.main()
