"""Rendered HUD readers replayed on committed 1280x720 band crops (#253 shopping).

The fixture crops are the exact HUD bands from recorded #252 takes. They are
placed at their band origins on a blank client canvas, so the production
readers run unchanged. Expected values are the labels recorded in the fixture
manifest, which were checked against the rendered frames by eye.
"""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_hud as hud  # noqa: E402
from waw_harness.capture import read_png  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "playerbot_hud"
BANDS = {"score": hud.SCORE_BAND, "name": hud.NAME_BAND,
         "pips": hud.PIP_BAND, "reserve": hud.RESERVE_BAND}


def blank_frame(width=hud.CLIENT_WIDTH, height=hud.CLIENT_HEIGHT, channels=3):
    return SimpleNamespace(width=width, height=height, channels=channels,
                           pixels=bytes(width * height * channels))


def compose(crops):
    """Place band crops at their HUD origins on a blank exact client frame."""
    frame = blank_frame()
    px = bytearray(frame.pixels)
    width, channels = frame.width, frame.channels
    for band, image in crops.items():
        x0, y0, x1, y1 = BANDS[band]
        assert (image.width, image.height) == (x1 - x0, y1 - y0), band
        for y in range(y1 - y0):
            src = image.rows[y]
            for x in range(x1 - x0):
                s = x * image.channels
                d = ((y0 + y) * width + (x0 + x)) * channels
                px[d:d + 3] = src[s:s + 3]
    frame.pixels = bytes(px)
    return frame


def manifest():
    return json.loads((FIXTURES / "manifest.json").read_text())


class FixtureReadTests(unittest.TestCase):
    def test_committed_bands_read_the_labelled_score_clip_and_reserve(self):
        for entry in manifest()["frames"]:
            with self.subTest(frame=entry["tag"]):
                crops = {name: read_png(FIXTURES / path) for name, path in entry["crops"].items()}
                frame = compose(crops)
                self.assertEqual(hud.read_score(frame), entry["expect"]["score"])
                self.assertEqual(hud.read_clip(frame), entry["expect"]["clip"])
                self.assertEqual(hud.read_reserve(frame), entry["expect"]["reserve"])

    def test_manifest_bands_match_the_reader_constants(self):
        data = manifest()
        for name, (x0, y0, x1, y1) in data["bands"].items():
            self.assertEqual((x0, y0, x1, y1), BANDS.get(name, hud.PROMPT_BAND), name)
        self.assertEqual(data["client"], [hud.CLIENT_WIDTH, hud.CLIENT_HEIGHT])


class UnknownIsNotZeroTests(unittest.TestCase):
    def test_other_client_sizes_are_unknown(self):
        for size in ((1279, 720), (1280, 719), (1920, 1080)):
            frame = blank_frame(*size)
            self.assertIsNone(hud.read_score(frame), size)
            self.assertIsNone(hud.read_clip(frame), size)
            self.assertIsNone(hud.read_reserve(frame), size)

    def test_malformed_pixel_buffers_are_unknown(self):
        frame = compose({"score": read_png(FIXTURES / manifest()["frames"][0]["crops"]["score"])})
        frame.pixels = frame.pixels[:-1]
        self.assertIsNone(hud.read_score(frame))
        self.assertIsNone(hud.read_score(None))

    def test_blank_bands_have_no_readable_value(self):
        frame = blank_frame()
        self.assertIsNone(hud.read_score(frame))
        self.assertIsNone(hud.read_clip(frame))
        self.assertIsNone(hud.read_reserve(frame))

    def test_an_ink_blob_is_not_a_digit(self):
        solid = ("#" * 11,) * 14
        self.assertIsNone(hud.match_digit(solid, hud.SCORE_TEMPLATES))


class ShopLabelTests(unittest.TestCase):
    def test_fixture_frame_yields_only_the_rendered_numbers(self):
        entry = manifest()["frames"][0]
        frame = compose({name: read_png(FIXTURES / path) for name, path in entry["crops"].items()})
        labels = hud.shop_labels(frame)
        self.assertEqual(labels["visible_score"], 500)
        self.assertEqual(labels["clip"], 8)
        self.assertEqual(labels["reserve"], 32)
        # No committed prompt or weapon-name exemplar exists, so neither can be known.
        self.assertNotIn("shop_prompt", labels)
        self.assertNotIn("equipped", labels)

    def test_unknown_values_are_omitted_not_defaulted(self):
        labels = hud.shop_labels(blank_frame())
        self.assertEqual(labels, {})

    def test_prompt_and_weapon_need_exemplars_and_default_to_unknown(self):
        entry = manifest()["frames"][0]
        frame = compose({name: read_png(FIXTURES / path) for name, path in entry["crops"].items()})
        self.assertIsNone(hud.read_prompt(frame, ()))
        self.assertIsNone(hud.read_weapon(frame, ()))


if __name__ == "__main__":
    unittest.main()
