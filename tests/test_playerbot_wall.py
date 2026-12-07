"""Wall-buy chalk outline recognition on synthetic rendered frames (#253).

The committed real-frame evidence is the labelled validation record in
tests/fixtures/playerbot_wall/labels.json (the source frames live in the rig's
artifact store). These tests paint the rule itself: one long, thin, sparse
near-white outline across the scenery region is an outline; a filled bright
area, a saturated stroke, a small mark or a stroke outside the region is not.
"""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness import playerbot_wall as wall  # noqa: E402

W, H = 1280, 720
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "playerbot_wall"


def canvas(fill=(40, 42, 48)):
    return bytearray(bytes(fill) * (W * H))


def paint(px, x0, y0, x1, y1, colour=(235, 235, 232)):
    for y in range(y0, y1):
        for x in range(x0, x1):
            d = (y * W + x) * 3
            px[d:d + 3] = bytes(colour)


def paint_outline(px, x0, y0, x1, y1, thickness=6, colour=(235, 235, 232)):
    """A hollow chalk outline: a border of the given thickness around a box."""
    paint(px, x0, y0, x1, y0 + thickness, colour)
    paint(px, x0, y1 - thickness, x1, y1, colour)
    paint(px, x0, y0, x0 + thickness, y1, colour)
    paint(px, x1 - thickness, y0, x1, y1, colour)


def frame(px):
    return SimpleNamespace(width=W, height=H, channels=3, pixels=bytes(px))


class WallOutlineTests(unittest.TestCase):
    def test_a_long_thin_outline_across_the_scenery_is_recognized(self):
        px = canvas()
        # 400 x 200 px box, 6 px stroke: fill about 0.12, thinness about 12.
        paint_outline(px, 500, 200, 900, 400)
        scene = wall.wall_scene(frame(px))
        self.assertTrue(scene.recognized)
        self.assertTrue(all(abs(a - b) <= wall.STEP for a, b in zip(scene.bounds, (500, 200, 899, 399))))
        self.assertAlmostEqual(scene.center, 700 / W, delta=0.01)

    def test_a_solid_bright_block_is_not_an_outline(self):
        px = canvas()
        paint(px, 500, 200, 900, 400)
        self.assertFalse(wall.wall_scene(frame(px)).recognized)

    def test_a_large_bright_area_with_a_thin_bar_is_not_an_outline(self):
        px = canvas()
        paint(px, 300, 200, 900, 500)
        paint(px, 600, 260, 606, 480, colour=(20, 20, 20))
        self.assertFalse(wall.wall_scene(frame(px)).recognized)

    def test_a_saturated_outline_is_not_an_outline(self):
        px = canvas()
        paint_outline(px, 500, 200, 900, 400, colour=(230, 60, 40))
        self.assertFalse(wall.wall_scene(frame(px)).recognized)

    def test_a_small_outline_is_below_the_outline_size(self):
        px = canvas()
        # The small Perk-Station mark is about 50 px across: too small to be a wall buy.
        paint_outline(px, 600, 380, 650, 410, thickness=3)
        self.assertFalse(wall.wall_scene(frame(px)).recognized)

    def test_outlines_outside_the_region_are_ignored(self):
        px = canvas()
        paint_outline(px, 500, 10, 900, 60)  # above the HUD-free scenery band
        paint_outline(px, 500, 660, 900, 710)  # below it
        self.assertFalse(wall.wall_scene(frame(px)).recognized)

    def test_bad_frames_are_unknown_not_empty(self):
        self.assertFalse(wall.wall_scene(None).recognized)
        self.assertFalse(wall.wall_scene(SimpleNamespace(width=W, height=H, channels=2, pixels=b"")).recognized)
        self.assertFalse(wall.wall_scene(SimpleNamespace(width=W, height=H, channels=3, pixels=b"\0" * 9)).recognized)


class ApproachCueTests(unittest.TestCase):
    def test_an_unrecognized_stroke_is_not_a_cue_for_a_purchase(self):
        px = canvas()
        paint_outline(px, 500, 200, 900, 400)
        scene = wall.wall_scene(frame(px))
        self.assertTrue(wall.wall_approach_cue(scene))
        self.assertFalse(wall.wall_approach_cue(wall.WallScene(False)))


class LabelledValidationTests(unittest.TestCase):
    def test_the_recorded_validation_matches_the_fitted_rule(self):
        record = json.loads((FIXTURES / "labels.json").read_text(encoding="utf-8"))
        # The outline thresholds were chosen after looking at all three positive
        # frames, so the held-out evidence is the negatives, not the positives.
        self.assertEqual(record["outline"]["fitted_on"], ["W3-069", "vid3:0157", "vid3:0158"])
        self.assertEqual(record["outline"]["negative_frames_checked"], 1151)
        self.assertEqual(record["outline"]["false_positives"], 0)
        self.assertEqual(record["outline"]["recognized_positive_frames"], ["W3-069", "vid3:0157", "vid3:0158"])
        self.assertEqual(record["outline"]["frames_scanned"], 1154)
        self.assertEqual(wall.OUTLINE["min_pixels"], record["outline"]["thresholds"]["min_pixels"])


if __name__ == "__main__":
    unittest.main()
