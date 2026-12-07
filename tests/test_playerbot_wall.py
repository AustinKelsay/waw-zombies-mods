"""Wall-buy chalk outline recognition on synthetic rendered frames (#253).

No committed wall-outline crop exists yet, so these tests paint the rule itself:
a thin near-white stroke inside the scenery region is an outline, while a large
bright area, a saturated colour or a stroke outside the region is not.
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness import playerbot_wall as wall  # noqa: E402

W, H = 1280, 720


def canvas(fill=(40, 42, 48)):
    return bytearray(bytes(fill) * (W * H))


def paint(px, x0, y0, x1, y1, colour=(235, 235, 232)):
    for y in range(y0, y1):
        for x in range(x0, x1):
            d = (y * W + x) * 3
            px[d:d + 3] = bytes(colour)


def paint_outline(px, x0, y0, x1, y1, colour=(235, 235, 232)):
    """A sparse chalk stroke: every other column, so fill is about one half."""
    for x in range(x0, x1, 2):
        paint(px, x, y0, x + 1, y1, colour)


def frame(px):
    return SimpleNamespace(width=W, height=H, channels=3, pixels=bytes(px))


class WallOutlineTests(unittest.TestCase):
    def test_a_thin_sparse_stroke_in_the_scenery_region_is_recognized(self):
        px = canvas()
        # 48 x 6 px at the screen centre: aspect about 8, height 0.8 % of the frame.
        paint_outline(px, 600, 380, 648, 386)
        scene = wall.wall_scene(frame(px))
        self.assertTrue(scene.recognized)
        self.assertAlmostEqual(scene.center, 624 / W, delta=0.01)
        self.assertEqual(scene.bounds, (600, 380, 646, 385))

    def test_a_solid_bar_is_not_an_outline(self):
        px = canvas()
        # The same bounding box, fully filled: fill 1.0 is above the drawing band.
        paint(px, 600, 380, 648, 386)
        self.assertFalse(wall.wall_scene(frame(px)).recognized)

    def test_a_large_bright_area_is_not_an_outline(self):
        px = canvas()
        paint(px, 300, 200, 900, 500)
        self.assertFalse(wall.wall_scene(frame(px)).recognized)

    def test_a_saturated_stroke_is_not_an_outline(self):
        px = canvas()
        paint(px, 600, 380, 648, 386, colour=(230, 60, 40))
        self.assertFalse(wall.wall_scene(frame(px)).recognized)

    def test_strokes_outside_the_region_are_ignored(self):
        px = canvas()
        paint(px, 600, 20, 648, 26)  # above the HUD-free scenery band
        paint(px, 600, 700, 648, 706)  # below it
        self.assertEqual(wall.wall_scene(frame(px)).lit_pixels, 0)

    def test_too_few_pixels_is_unknown(self):
        px = canvas()
        paint(px, 600, 380, 610, 383)  # 30 px would qualify; 12 do not
        scene = wall.wall_scene(frame(px))
        self.assertFalse(scene.recognized)
        self.assertFalse(wall.wall_approach_cue(scene))

    def test_bad_frames_are_unknown_not_empty(self):
        self.assertFalse(wall.wall_scene(None).recognized)
        self.assertFalse(wall.wall_scene(SimpleNamespace(width=W, height=H, channels=2, pixels=b"")).recognized)
        self.assertFalse(wall.wall_scene(SimpleNamespace(width=W, height=H, channels=3, pixels=b"\0" * 9)).recognized)

    def test_a_partly_cropped_close_outline_permits_only_an_approach_cue(self):
        close = wall.WallScene(False, lit_pixels=120, aspect=9.0, fill=0.2, relative_height=0.02)
        self.assertTrue(wall.wall_approach_cue(close))
        far_wide = wall.WallScene(False, lit_pixels=120, aspect=30.0, fill=0.2, relative_height=0.02)
        self.assertFalse(wall.wall_approach_cue(far_wide))


if __name__ == "__main__":
    unittest.main()
