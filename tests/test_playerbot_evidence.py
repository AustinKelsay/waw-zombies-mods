"""Offline contract tests for the Player Bot evidence interchange (#220)."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness import capture
from waw_harness.evidence import EvidenceBundle
from waw_harness.playerbot_evidence import replay_clip


class TestPlayerBotEvidence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def attempt(self, **kwargs):
        bundle = EvidenceBundle("enhanced_nacht", self.root, started_mono=100.0)
        writer = bundle.start_playerbot_attempt(
            build_id="test-build", build_digest="sha256:example",
            settings={"input": {"sensitivity": 2}, "render": {"width": 800}},
            route_version="route-1", controller_version="controller-2",
            calibration_id="calibration-3", **kwargs,
        )
        return bundle, writer

    def manifest(self, bundle, ended_mono=100.0):
        report = json.loads(bundle.finalize(playerbot_ended_mono=ended_mono).read_text())
        return report, json.loads((bundle.dir / report["playerbot"]["manifest"]).read_text())

    def events(self, bundle, manifest):
        return [json.loads(line) for line in
                (bundle.dir / "playerbot" / manifest["events"]).read_text().splitlines()]

    def test_attempt_manifest_preserves_metadata_and_raw_ordered_evidence(self):
        bundle, writer = self.attempt()
        writer.record_event(100.0, "start", {"frontend": "Solo"}, "log:1")
        writer.record_event(100.5, "input", {"key": "w", "edge": "up"}, "input:2")
        writer.record_event(100.25, "input", {"key": "w", "edge": "down"}, "input:1")
        writer.record_event(100.5, "input", {"button": 1, "edge": "up"}, "input:3")
        writer.record_event(100.75, "audit", {"eligible": None, "raw": ["unknown"]}, None)
        writer.record_event(101.0, "objective", {"name": "Find Station"}, "decision:1")
        writer.record_event(101.5, "script_error", {"raw": "script runtime error"}, "log:20")
        writer.record_event(101.5, "score", {"balance": 500}, "log:21")
        bundle.errors.append("RuntimeError: details")
        report, manifest = self.manifest(bundle)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["errors"], ["RuntimeError: details"])
        self.assertEqual(report["playerbot"]["manifest"], "playerbot/attempt.json")
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["attempt_id"], bundle.run_id)
        self.assertEqual(manifest["build_id"], "test-build")
        self.assertEqual(manifest["build_digest"], "sha256:example")
        self.assertEqual(manifest["settings"], {"input": {"sensitivity": 2}, "render": {"width": 800}})
        self.assertEqual([manifest[key] for key in ("route_version", "controller_version", "calibration_id")],
                         ["route-1", "controller-2", "calibration-3"])
        events = self.events(bundle, manifest)
        self.assertEqual(events[1:4], [
            {"t_ms": 250, "kind": "input", "fields": {"key": "w", "edge": "down"}, "source": "input:1"},
            {"t_ms": 500, "kind": "input", "fields": {"key": "w", "edge": "up"}, "source": "input:2"},
            {"t_ms": 500, "kind": "input", "fields": {"button": 1, "edge": "up"}, "source": "input:3"},
        ])
        self.assertEqual(events[4]["fields"], {"eligible": None, "raw": ["unknown"]})
        self.assertIsNone(events[4]["source"])
        self.assertEqual(events[-2]["fields"], {"raw": "script runtime error"})
        self.assertEqual(manifest["failure"]["errors"], ["RuntimeError: details"])
        self.assertIsNone(manifest["clip"])
        self.assertEqual(manifest["clip_missing_reason"], "no_frames_captured")


    def frame(self, label, seconds, rgb):
        png = capture.encode_png(capture.solid(4, 4, rgb))
        t = 100.0 + seconds
        frame = capture.Frame(label, self.root / "capture.png", hashlib.sha256(png).hexdigest(),
                              t - 0.01, t + 0.01, "2026-12-06T00:00:00Z", "synthetic")
        return frame, png

    def test_relocated_bundle_plays_last_six_seconds_at_real_intervals(self):
        bundle, writer = self.attempt()
        writer.record_frame(*self.frame("spawn", 0.25, (255, 0, 0)), proof=True)
        writer.record_frame(*self.frame("old", 1.0, (255, 255, 0)))
        writer.record_frame(*self.frame("approach", 4.0, (0, 255, 0)))
        writer.record_event(104.2, "input", {"button": 1, "edge": "down"}, "input:1")
        writer.record_frame(*self.frame("station", 4.7, (0, 0, 255)))
        writer.record_event(105.0, "input", {"button": 1, "edge": "up"}, "input:2")
        writer.record_frame(*self.frame("failure", 9.1, (255, 0, 255)))
        writer.record_event(109.5, "rig", {"raw": "capture stopped"}, "rig:1")
        report, manifest = self.manifest(bundle)
        self.assertEqual(report["playerbot"]["clip"], "playerbot/clip.html")
        self.assertEqual(manifest["clip"], "clip.html")

        relocated = self.root / "relocated"
        shutil.move(bundle.dir, relocated)
        report = json.loads((relocated / "report.json").read_text())
        manifest_path = relocated / report["playerbot"]["manifest"]
        manifest = json.loads(manifest_path.read_text())
        clip_path = manifest_path.parent / manifest["clip"]
        clip = clip_path.read_text()
        timeline = json.loads(re.search(r'<script id="timeline" type="application/json">(.*?)</script>',
                                         clip, re.S).group(1))
        self.assertEqual([f["t_ms"] for f in timeline["frames"]], [4000, 4700, 9100])
        self.assertEqual(timeline["end_ms"], 9500)
        self.assertIn("requestAnimationFrame", clip)
        self.assertIn('id="play"', clip)
        self.assertEqual(timeline, json.loads((clip_path.parent / manifest["clip_timeline"]).read_text()))
        now = 0.0

        def sleep(seconds):
            nonlocal now
            now += seconds

        replay = []
        for t_ms, png in replay_clip(manifest_path, clock=lambda: now, sleep=sleep):
            replay.append((round(now, 3), t_ms, capture.decode_png(png).pixel(0, 0)))
        self.assertEqual(replay, [
            (0.0, 4000, (0, 255, 0)), (0.7, 4700, (0, 0, 255)), (5.1, 9100, (255, 0, 255)),
        ])
        self.assertAlmostEqual(now, 5.5)
        events = [json.loads(line) for line in
                  (manifest_path.parent / manifest["events"]).read_text().splitlines()]
        frames = [event for event in events if event["kind"] == "frame"]
        self.assertEqual([f["t_ms"] for f in frames], [250, 1000, 4000, 4700, 9100])
        self.assertEqual(capture.read_png(manifest_path.parent / frames[0]["source"]).pixel(0, 0), (255, 0, 0))
        self.assertIsNone(frames[1]["source"])
        self.assertEqual(frames[1]["fields"]["capture"]["image_missing_reason"], "outside_lead_in")
        self.assertEqual(frames[-1]["fields"]["capture"]["t_mono_start"], 109.09)
        self.assertEqual([e["t_ms"] for e in events if e["kind"] == "input"], [4200, 5000])

    def test_clip_byte_and_frame_budgets_keep_proof_and_every_event(self):
        sample_frame, sample_png = self.frame("sample", 0.1, (20, 40, 60))
        bundle, writer = self.attempt(clip_max_bytes=2 * len(sample_png), clip_max_frames=3)
        writer.record_frame(sample_frame, sample_png, proof=True)
        for n in range(1, 100):
            writer.record_frame(*self.frame(f"frame-{n}", n * 0.05 + 0.1, (20, 40, 60)))
            self.assertLessEqual(writer.rolling_usage["bytes"], 2 * len(sample_png))
            self.assertLessEqual(writer.rolling_usage["frames"], 2)
        # No rolling image has hit disk on the capture or input path.
        self.assertFalse((bundle.dir / "playerbot" / "clip_frames").exists())
        report, manifest = self.manifest(bundle)
        budget = manifest["clip_budget"]
        self.assertEqual(budget["retained_frames"], 2)
        paths = list((bundle.dir / "playerbot" / "clip_frames").glob("*.png"))
        self.assertEqual(len(paths), 2)
        self.assertEqual(sum(p.stat().st_size for p in paths), 2 * len(sample_png))
        self.assertEqual(writer.rolling_usage, {"bytes": 0, "frames": 0})
        events = self.events(bundle, manifest)
        self.assertEqual(len(events), 100)
        self.assertTrue((bundle.dir / "playerbot" / events[0]["source"]).is_file())
        self.assertEqual(events[0]["fields"]["capture"]["clip_missing_reason"], "clip_budget")
        self.assertEqual(events[1]["fields"]["capture"]["image_missing_reason"], "clip_budget")

    def test_frame_count_limit_bounds_tiny_frames_and_missing_large_frame(self):
        bundle, writer = self.attempt(clip_max_frames=2)
        for n in range(6):
            writer.record_frame(*self.frame(str(n), n * 0.1, (0, n, 0)))
        self.assertEqual(writer.rolling_usage["frames"], 2)
        _, manifest = self.manifest(bundle)
        self.assertEqual(manifest["clip_budget"]["retained_frames"], 2)
        other, small = self.attempt(clip_max_bytes=1)
        small.record_frame(*self.frame("too big", 1, (1, 2, 3)))
        _, missing = self.manifest(other)
        self.assertIsNone(missing["clip"])
        self.assertEqual(self.events(other, missing)[0]["fields"]["capture"]["clip_missing_reason"], "clip_budget")

    def test_separate_attempts_and_legacy_report(self):
        first, _ = self.attempt()
        second, _ = self.attempt()
        self.assertNotEqual(first.run_id, second.run_id)
        self.assertNotEqual(first.dir, second.dir)
        _, first_manifest = self.manifest(first)
        _, second_manifest = self.manifest(second)
        self.assertNotEqual(first_manifest["attempt_id"], second_manifest["attempt_id"])
        legacy = EvidenceBundle("legacy", self.root)
        report = json.loads(legacy.finalize().read_text())
        self.assertEqual(report["schema_version"], 1)
        self.assertNotIn("playerbot", report)
        self.assertFalse((legacy.dir / "playerbot").exists())

    def test_truncated_capture_is_visible_and_does_not_discard_prior_frame(self):
        bundle, writer = self.attempt()
        writer.record_frame(*self.frame("valid", 1.0, (255, 0, 0)), fields={"observation": {"visible": True}})
        frame, png = self.frame("truncated", 1.75, (0, 255, 0))
        writer.record_frame(frame, png[:-12], proof=True)
        frame, _ = self.frame("missing", 2.0, (0, 0, 255))
        writer.record_frame(frame, None)
        writer.record_event(102.5, "rig", {"reason": "grab failed", "raw": "timeout"}, "rig:2")
        bundle.errors.append("capture aborted")
        report, manifest = self.manifest(bundle)
        self.assertEqual(report["errors"], ["capture aborted"])
        self.assertEqual(manifest["clip_budget"]["retained_frames"], 1)
        events = self.events(bundle, manifest)
        self.assertEqual(events[0]["fields"]["observation"], {"visible": True})
        self.assertEqual(events[1]["fields"]["capture"]["image_missing_reason"], "capture_truncated_or_invalid")
        self.assertEqual(events[2]["fields"]["capture"]["image_missing_reason"], "capture_missing")
        self.assertIsNone(events[1]["source"])
        self.assertIsNone(events[2]["source"])
        self.assertEqual(events[-1]["fields"]["raw"], "timeout")

    def test_failure_after_capture_stall_does_not_claim_stale_clip(self):
        bundle, writer = self.attempt()
        writer.record_frame(*self.frame("first", 0.5, (100, 100, 100)), proof=True)
        report = json.loads(bundle.finalize(playerbot_ended_mono=110.0).read_text())
        manifest = json.loads((bundle.dir / report["playerbot"]["manifest"]).read_text())
        self.assertIsNone(manifest["clip"])
        self.assertEqual(manifest["clip_missing_reason"], "no_frames_in_lead_in_or_budget")
        self.assertEqual(manifest["end_ms"], 10000)
        self.assertTrue((bundle.dir / "playerbot" / self.events(bundle, manifest)[0]["source"]).is_file())


    def test_oversized_capture_does_not_evict_a_playable_recent_frame(self):
        frame, png = self.frame("small", 0.5, (1, 2, 3))
        bundle, writer = self.attempt(clip_max_bytes=len(png))
        writer.record_frame(frame, png)
        # Different pixel patterns produce a larger encoded PNG.
        large = capture.encode_png(capture.Image(16, 16, 3, [
            bytes((i * j) % 256 for i in range(48)) for j in range(16)
        ]))
        self.assertGreater(len(large), len(png))
        oversized = capture.Frame("large", self.root / "large.png", hashlib.sha256(large).hexdigest(),
                                  101.0, 101.0, frame.wall_time, "synthetic")
        writer.record_frame(oversized, large)
        _, manifest = self.manifest(bundle)
        self.assertEqual(manifest["clip_budget"]["retained_frames"], 1)
        events = self.events(bundle, manifest)
        self.assertTrue((bundle.dir / "playerbot" / events[0]["source"]).is_file())
        self.assertEqual(events[1]["fields"]["capture"]["clip_missing_reason"], "clip_budget")

    def test_input_event_does_not_wait_for_proof_disk_write(self):
        bundle, writer = self.attempt()
        frame, png = self.frame("proof", 0.5, (1, 2, 3))
        writing = threading.Event()
        release = threading.Event()
        recorded = threading.Event()
        real_write = Path.write_bytes

        def stalled_write(path, data):
            writing.set()
            if not release.wait(5):
                raise TimeoutError("test did not release proof writer")
            return real_write(path, data)

        def record_input():
            writer.record_event(100.6, "input", {"button": 1, "edge": "up"}, "input:release")
            recorded.set()

        capture_thread = threading.Thread(target=writer.record_frame, args=(frame, png), kwargs={"proof": True})
        input_thread = threading.Thread(target=record_input)
        with patch.object(Path, "write_bytes", stalled_write):
            capture_thread.start()
            try:
                self.assertTrue(writing.wait(2))
                input_thread.start()
                self.assertTrue(recorded.wait(2), "input was blocked on proof disk I/O")
            finally:
                release.set()
                capture_thread.join(5)
                if input_thread.ident is not None:
                    input_thread.join(5)
        _, manifest = self.manifest(bundle)
        self.assertEqual(self.events(bundle, manifest)[-1]["fields"], {"button": 1, "edge": "up"})

    def test_corrupt_png_with_matching_digest_is_not_playable(self):
        bundle, writer = self.attempt()
        data = capture.PNG_SIGNATURE + b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
        frame = capture.Frame("corrupt", self.root / "bad.png", hashlib.sha256(data).hexdigest(),
                              100.5, 100.5, "2026-12-06T00:00:00Z", "synthetic")
        writer.record_frame(frame, data, proof=True)
        _, manifest = self.manifest(bundle)
        self.assertIsNone(manifest["clip"])
        self.assertEqual(manifest["clip_missing_reason"], "no_usable_frames")
        self.assertEqual(self.events(bundle, manifest)[0]["fields"]["capture"]["image_missing_reason"],
                         "capture_truncated_or_invalid")

    def test_clip_local_write_error_preserves_manifest_and_proof(self):
        bundle, writer = self.attempt()
        writer.record_frame(*self.frame("proof", 0.5, (255, 0, 0)), proof=True)
        writer.record_frame(*self.frame("recent", 1.0, (0, 0, 255)))
        # A clip-only path failure must not erase earlier failure evidence.
        (bundle.dir / "playerbot" / "clip_frames").write_text("not a directory")
        bundle.errors.append("scenario failed")
        report, manifest = self.manifest(bundle)
        self.assertEqual(report["errors"], ["scenario failed"])
        self.assertIsNone(manifest["clip"])
        self.assertEqual(manifest["clip_missing_reason"], "clip_write_failed")
        self.assertIn("FileExistsError", manifest["clip_error"])
        events = self.events(bundle, manifest)
        self.assertTrue((bundle.dir / "playerbot" / events[0]["source"]).is_file())
        self.assertIsNone(events[1]["source"])
        self.assertEqual(events[1]["fields"]["capture"]["image_missing_reason"], "clip_write_failed")

    def test_distinct_submillisecond_events_are_not_treated_as_ties(self):
        bundle, writer = self.attempt()
        writer.record_event(100.5000004, "input", {"edge": "up"}, "later")
        writer.record_event(100.5, "input", {"edge": "down"}, "earlier")
        _, manifest = self.manifest(bundle)
        events = self.events(bundle, manifest)
        self.assertEqual([event["source"] for event in events], ["earlier", "later"])
        self.assertLess(events[0]["t_ms"], events[1]["t_ms"])
