"""The additive Companion layer uses rotations only and must always return to neutral."""

import math
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_audit
import companion_motion as motion


class FieldGestures(unittest.TestCase):
    def test_named_clips_are_declared_and_masked_above_the_legs(self):
        tree = (ROOT / "mod/animtrees/bz_companion.atr").read_text()
        branches, leaves = build_audit.parse_atr(tree)
        self.assertTrue({"bz_companion_watch", "bz_companion_react"} <= branches)
        self.assertEqual(tree.count(": additive"), 2)
        manifest = (ROOT / "mod/mod.csv").read_text()
        script = (ROOT / "mod/maps/_bz_companion_anims.gsc").read_text()
        self.assertEqual(len(motion.CLIPS), 10)
        for name in motion.CLIPS:
            self.assertIn(name, leaves)
            self.assertEqual(manifest.splitlines().count("xanim," + name), 1)
            self.assertIn("%" + name, script)
        self.assertEqual(motion.BONES, ("J_SpineUpper", "J_Spine4", "J_Neck", "J_Head"))

    def test_three_distinct_scans_and_a_nod(self):
        def yaw(name, frame):
            return motion.sample(motion.CLIPS["bz_watch_" + name + "_left"], frame)[0]

        # The radio wearer listens, the battery carrier checks twice, the cable carrier
        # delays the turn to look down first. These are deliberately different silhouettes.
        self.assertLess(yaw("radio", 13), 10)
        self.assertGreater(yaw("radio", 40), 17)
        self.assertGreater(yaw("cells", 13), 14)
        self.assertLess(yaw("cells", 25), 9)
        self.assertGreater(yaw("cells", 40), 21)
        self.assertLess(abs(yaw("reel", 13)), 3)
        self.assertGreater(motion.sample(motion.CLIPS["bz_watch_reel_left"], 18)[1], 7)
        self.assertGreater(motion.sample(motion.CLIPS["bz_watch_nod"], 17)[1], 9)
        self.assertGreater(motion.sample(motion.CLIPS["bz_watch_fall"], 20)[1], 16)

    def test_mirror_turns_keep_their_pitch(self):
        for cue in ("radio", "cells", "reel", "turn"):
            left = motion.CLIPS[f"bz_watch_{cue}_left"]
            right = motion.CLIPS[f"bz_watch_{cue}_right"]
            for frame in range(left.frames + 1):
                yaw, pitch, cant = motion.sample(left, frame)
                self.assertEqual(motion.sample(right, frame), (-yaw, pitch, -cant))

    def test_endpoints_fixed_spans_and_rigid_bone_frames(self):
        for name, clip in motion.CLIPS.items():
            with self.subTest(name=name):
                rest = motion.pose(clip, 0)
                self.assertEqual(rest, motion.pose(clip, clip.frames))
                self.assertEqual(rest[0], ((0, 0, 0), ((1, 0, 0), (0, 1, 0), (0, 0, 1))))
                last = rest
                for frame in range(1, clip.frames + 1):
                    pose = motion.pose(clip, frame)
                    self.assertEqual(pose[0], rest[0])
                    for i, (pos, axes) in enumerate(pose[1:], 1):
                        self.assertAlmostEqual(math.dist(pos, pose[i - 1][0]), 1.0)
                        for axis, other, prev in zip(axes, axes[1:] + axes[:1], last[i][1]):
                            self.assertAlmostEqual(math.hypot(*axis), 1.0)
                            self.assertAlmostEqual(sum(a * b for a, b in zip(axis, other)), 0.0)
                            self.assertLess(math.dist(axis, prev), 0.11, (name, frame))
                    last = pose

    def test_export_and_cache_repair_without_touching_an_unrelated_clip(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            raw = root / "raw/xanim"
            raw.mkdir(parents=True)
            foreign = raw / "bz_watch_custom"
            foreign.write_bytes(b"other project")
            calls = []

            def convert(name):
                calls.append(name)
                export = (root / "xanim_export" / (name + ".XANIM_EXPORT")).read_text()
                self.assertIn('PART 3 "J_Head"', export)
                self.assertIn("FRAMERATE 30", export)
                frames = export.count("\nFRAME ") - 1
                self.assertIn(frames, (96, 54, 42))
                header = struct.pack("<HHHBBH", 17, frames, 3, 0, 6, 30)
                (raw / name).write_bytes(header + b"\0\0j_spine4\0j_neck\0j_head\0data")

            motion.compile_clips(root, convert)
            self.assertEqual(len(calls), 10)
            calls.clear()
            motion.compile_clips(root, convert)
            self.assertEqual(calls, [])
            # Even a damaged payload with an intact header must be reconverted.
            broken = raw / "bz_watch_nod"
            broken.write_bytes(broken.read_bytes()[:-1] + b"!")
            motion.compile_clips(root, convert)
            self.assertEqual(calls, ["bz_watch_nod"])
            broken.unlink()
            with self.assertRaisesRegex(RuntimeError, "bz_watch_nod"):
                motion.compile_clips(root, lambda _: None)
            self.assertEqual(foreign.read_bytes(), b"other project")


if __name__ == "__main__":
    unittest.main()
