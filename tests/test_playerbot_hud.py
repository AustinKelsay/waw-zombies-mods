"""Rendered HUD and prompt readings on real frames, through the OCR readers (#289 2026-12-10).

Full 1280x720 frames from the recorded takes: take 13's bright wall (#289 take 13, the Kar98k
prompt that the old pixel guess vetoed) and take 10's open Specialty Perk Station panel. The
expected values are the labels read by eye from those frames.
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_hud as hud  # noqa: E402
from waw_harness import playerbot_ocr as ocr  # noqa: E402
from waw_harness.capture import read_png  # noqa: E402

PANEL = ROOT / "tests" / "fixtures" / "playerbot_panel"


def full_frame(name):
    image = read_png(PANEL / name)
    return SimpleNamespace(t_mono=1.0, width=image.width, height=image.height, channels=image.channels,
                           pixels=b"".join(image.rows))


@unittest.skipUnless(ocr.tesseract_binary(), "tesseract is not installed")
class RenderedHudTests(unittest.TestCase):
    def setUp(self):
        ocr._cache.clear()

    def test_take13_bright_wall_reads_the_kar98k_prompt_and_no_panel(self):
        frame = full_frame("take13_wall_prompt_bright_scene.png")
        self.assertEqual(hud.read_prompt(frame), "kar98k:gun")
        self.assertIs(ocr.station_panel_open(frame), False)

    def test_take13_bright_wall_reads_the_hud_points_and_weapon(self):
        frame = full_frame("take13_wall_prompt_bright_scene.png")
        labels = hud.shop_labels(frame)
        self.assertEqual(labels.get("visible_score"), 500)
        self.assertEqual(labels.get("equipped"), "colt")
        self.assertEqual(labels.get("shop_prompt"), "kar98k:gun")
        self.assertNotIn("station_prompt", labels)

    def test_take10_open_station_panel_reads_panel_and_hides_the_hud(self):
        frame = full_frame("take10_station_panel_open.png")
        self.assertIs(ocr.station_panel_open(frame), True)
        labels = hud.shop_labels(frame)
        self.assertNotIn("visible_score", labels)
        self.assertNotIn("equipped", labels)
        self.assertNotIn("shop_prompt", labels)  # the panel covers the prompt band: unknown, never "none"

    def test_an_unreadable_frame_gives_no_labels_rather_than_none(self):
        self.assertEqual(hud.shop_labels(SimpleNamespace(t_mono=0.0, width=800, height=600, channels=3,
                                                         pixels=bytes(800 * 600 * 3))), {})

    def test_exemplar_arguments_are_accepted_and_ignored(self):
        frame = full_frame("take13_wall_prompt_bright_scene.png")
        self.assertEqual(hud.read_prompt(frame, ("anything",)), "kar98k:gun")

    def test_a_station_prompt_is_reported_as_a_station_prompt_for_the_veto(self):
        with mock.patch.object(hud.playerbot_ocr, "read_prompt", return_value="station:perk"):
            labels = hud.shop_labels(full_frame("take13_wall_prompt_bright_scene.png"))
        self.assertEqual(labels.get("station_prompt"), "station:perk")


if __name__ == "__main__":
    unittest.main()
