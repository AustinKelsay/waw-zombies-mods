"""Offline contract for versioned game-rig calibration metadata."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "scenarios"))

import playerbot_look_calibration as look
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
        # A compact synthetic complete measurement bundle, not a live claim.
        def trial(counts, index):
            return {"counts": counts, "label": str(index), "at_rest": True, "settled": True,
                    "before": {"seq": index}, "samples": [{"seq": index + i} for i in (1, 2, 3)],
                    "delta": [-counts[0] * .11, counts[1] * .11],
                    "capture_to_dispatch_ms": 1, "transition_ms": [0, 200] if any(counts) else None}
        counts = [(0, 0)] * 4 + [(sign * n, 0) if axis == 0 else (0, sign * n)
                                for _ in range(2) for axis in range(2)
                                for n in (16, 64, 256, 512) for sign in (1, -1)]
        return {
            "axes": {"yaw": {"min_deg_per_count": -0.12, "max_deg_per_count": -0.10,
                             "small_step_median": -0.11, "max_count_supported": 512},
                     "pitch": {"min_deg_per_count": 0.10, "max_deg_per_count": 0.12,
                               "small_step_median": 0.11, "max_count_supported": 512}},
            "pitch_clamp": [{"direction": 1, "clamped": True, "limit_deg": 85},
                            {"direction": -1, "clamped": True, "limit_deg": -85}],
            "pose_trials": [trial(c, i) for i, c in enumerate(counts)],
            "latency": {"count": 32, "misses": 0, "missed_supported_trials": [],
                        "supported_trials": 32, "missed_trials": [],
                        "capture_to_dispatch_ms": {"count": 32, "median": 1, "p95": 2},
                        "lower_ms": {"count": 32, "median": 0, "p95": 10},
                        "upper_ms": {"count": 32, "median": 200, "p95": 250}},
            "release": {"budget_ms": 100, "worst_ms": 12, "full_magazine": True,
                        "trials": [{"kind": key, "balanced": True, "neutral": True,
                                    "late_rejected": True, "lateness_ms": 12, "overlap": True,
                                    "motion_u": 2, "delta": [-1, 0]}
                                   for key in ("strafe_turn", "move_reload", "stop", "stale",
                                               "focus_loss", "delayed_probe", "delayed_planner")]},
            "landmarks": {"standing": 5, "moving": 5, "reference": {"recognized": True},
                          "trials": [{"label": f"landmark_{'moving' if moving else 'standing'}_{i}",
                                      "moving": moving, "passed": True}
                                     for moving in (False, True) for i in range(5)]},
            "settings_after": self.settings,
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

    def test_incomplete_measurements_do_not_certify(self):
        path = self.save_success("partial")
        record = json.loads(path.read_text())
        record["measurements"]["pose_trials"] = record["measurements"]["pose_trials"][:1]
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(CalibrationError, "pose trial"):
            load_latest(self.root, self.settings)

    def test_supported_range_does_not_hide_stress_misses(self):
        from waw_harness.playerbot_calibration import summarize_pose_trials

        trials = self.measurements["pose_trials"]
        for trial in trials:
            if trial["counts"][1] == 512:
                trial["delta"][1] = 0
                trial["transition_ms"] = None
        axes, latency, axis_ok, latency_ok = summarize_pose_trials(trials)
        self.assertTrue(axis_ok)
        self.assertTrue(latency_ok)
        self.assertEqual(axes["yaw"]["max_count_supported"], 512)
        self.assertEqual(axes["pitch"]["max_count_supported"], 256)
        self.assertEqual(latency["misses"], 2)
        self.assertEqual(latency["supported_trials"], 28)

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
        settings = settings or self.settings
        measurements = self.measurements
        measurements["settings_after"] = settings
        artifacts = {"measurements.json": measurements, "input_log.json": [[1, "move_relative", "16,0"]],
                     "effective_settings.json": settings}
        for name, payload in artifacts.items():
            (directory / name).write_text(json.dumps(payload))
        frames = ["frames/landmark_reference.png"]
        for trial in measurements["landmarks"]["trials"]:
            frames.extend(f"frames/{trial['label']}_{view}.png" for view in ("initial", "lost", "return"))
        (directory / "frames").mkdir()
        for name in frames:
            (directory / name).write_bytes(b"fixture")
        return save_record(directory, settings=settings,
                           evidence=list(artifacts) + frames, measurements=measurements)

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
        (path.parent / "measurements.json").unlink()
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
    def test_braking_uses_game_time_independent_of_the_host_release_deadline(self):
        ctx = mock.Mock()
        poses = [look.Pose(i, t, 0, 0, (i, 0, 0), 1 + i, 1.05 + i)
                 for i, t in enumerate((100, 300, 500, 550))]
        with mock.patch.object(look, "snapshot", side_effect=poses[1:]), mock.patch.object(look.time, "sleep"):
            self.assertIs(look.snapshot_after(ctx, poses[0], 450), poses[-1])
        self.assertEqual(look.RELEASE_BUDGET_MS, 100)

    def test_repeated_or_reset_game_time_cannot_certify_a_stationary_player(self):
        for t in (800, 950):
            with self.subTest(engine_ms=t):
                ctx = mock.Mock()
                ctx.fail.side_effect = AssertionError("clock")
                with mock.patch.object(look, "snapshot", return_value=mock.Mock(engine_ms=t)), \
                        mock.patch.object(look.time, "sleep"), \
                        mock.patch.object(look.time, "monotonic", side_effect=(1, 1.05, 5.1)):
                    with self.assertRaisesRegex(AssertionError, "clock"):
                        look.snapshot_after(ctx, mock.Mock(engine_ms=950), 450)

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
        def scene(mode, specks=()):
            rows = []
            for y in range(h):
                row = bytearray()
                for x in range(w):
                    inside = 25 <= x <= 30 and 30 <= y <= 41
                    lit = inside and (mode == "patch" or (x in (25, 30) if mode == "two" else y == 30 or x in (25, 27, 30)))
                    lit = lit or (x, y) in specks
                    row.extend((70, 150, 90) if lit and mode != "blank" else (50, 50, 50))
                rows.append(bytes(row))
            return Image(w, h, 3, rows)

        self.assertTrue(recognize_station_landmark(scene("facade"))["recognized"])
        self.assertFalse(recognize_station_landmark(scene("patch"))["recognized"])
        self.assertFalse(recognize_station_landmark(scene("blank"))["recognized"])
        self.assertFalse(recognize_station_landmark(scene("two"))["recognized"])
        self.assertEqual(recognize_station_landmark(scene("facade", {(18, 32), (29, 54)})),
                         recognize_station_landmark(scene("facade")))
        self.assertFalse(recognize_station_landmark(scene("two", {(27, 32), (27, 35), (27, 38)}))["recognized"])
        # A real stroke at the side still widens the box. This is not a
        # search for any three columns inside a larger green shape.
        self.assertFalse(recognize_station_landmark(scene("facade", {(18, 32), (19, 33)}))["recognized"])

    def test_duplicate_release_edge_cannot_confirm_neutral(self):
        from waw_harness.playerbot_calibration import edge_verdict

        edges = [{"edge": "down", "key": "w", "start_s": 1.0, "confirmed_s": 1.01},
                 {"edge": "up", "key": "w", "start_s": 1.5, "confirmed_s": 1.51},
                 {"edge": "up", "key": "w", "start_s": 1.6, "confirmed_s": 1.61}]
        result = edge_verdict(edges, ("w",), (0, 0), 1.5, 1.1, 1.2)
        self.assertFalse(result["balanced"])
        self.assertIsNone(result["lateness_ms"])

    def test_motion_sample_must_be_bracketed_inside_key_overlap(self):
        from waw_harness.playerbot_calibration import edge_verdict

        edges = [{"edge": "down", "key": key, "start_s": start, "confirmed_s": start + .01}
                 for key, start in (("w", 1.0), ("r", 1.02))]
        edges += [{"edge": "up", "key": key, "start_s": 1.5, "confirmed_s": 1.51}
                  for key in ("r", "w")]
        good = edge_verdict(edges, ("w", "r"), (0, 0), 1.5, 1.1, 1.2)
        self.assertTrue(good["overlap"])
        self.assertAlmostEqual(good["lateness_ms"], 10)
        self.assertFalse(edge_verdict(edges, ("w", "r"), (0, 0), 1.5, 1.4, 1.6)["overlap"])

    def test_sample_requested_before_dispatch_is_unresolved(self):
        from waw_harness.playerbot_calibration import Pose, transition_bounds

        before = Pose(1, 1000, 0, 0, (0, 0, 0), 10.0, 10.1)
        early = Pose(2, 1100, 0, 1, (0, 0, 0), 10.1, 10.4)
        self.assertIsNone(transition_bounds(before, [early], 10.2))


class GamePoseProbeTests(unittest.TestCase):
    def test_real_test_profile_probe_retains_legacy_fields_and_signed_centidegrees(self):
        from tests.waw_sim import BuiltinRegistry, FakePlayer, GscArray, GscRuntime

        player = FakePlayer("WaveTest")
        player.set_field("origin", GscArray([20.5, -9.5, 1]))
        player.set_field("angles", GscArray([0, 90, 0]))

        def methods(rt, receiver, method, args, line):
            if method == "getplayerangles":
                return True, GscArray([-17.125, 173.625, 0])
            if method == "geteye":
                return True, GscArray([20.5, -9.5, 61])
            return False, None

        runtime = GscRuntime(Path(__file__).resolve().parents[1] / "mod",
                             registries=(BuiltinRegistry(methods=methods),))
        runtime.sim_time_ms = 4123
        raw = runtime.call("maps/_bzt_agent", "bzt_agent_probe_player", player)
        fields = dict(pair.split("=", 1) for pair in raw.split(";"))
        self.assertEqual(fields["origin"], "20,-9,1")
        self.assertEqual(fields["yaw"], "90")
        self.assertEqual(fields["pitch"], "-17")
        self.assertEqual(fields["pose_t_ms"], "4123")
        self.assertEqual(fields["view_pitch_cdeg"], "-1712")
        self.assertEqual(fields["view_yaw_cdeg"], "17362")
