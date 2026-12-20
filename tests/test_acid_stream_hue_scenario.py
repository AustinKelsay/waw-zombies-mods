"""Offline contracts for the #288 live scenario's pixel helpers (``tests/scenarios/_acid_stream_hue.py``)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for path in (REPO_ROOT / "scripts", REPO_ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import _acid_stream_hue as hue  # noqa: E402
from waw_harness.capture import Image  # noqa: E402

WHOLE = (0.0, 0.0, 1.0, 1.0)


def _image(width: int, height: int, paint, channels: int = 3) -> Image:
    rows = [bytes(c for x in range(width) for c in paint(x, y)) for y in range(height)]
    return Image(width=width, height=height, channels=channels, rows=rows)


class TestStockFireOrange(unittest.TestCase):
    def test_stock_flamethrower_fire_tones_read_orange(self) -> None:
        # Sampled from the #287 glow frames: deep orange billow, yellow-orange flare, amber edge.
        for pixel in ((236, 128, 52), (250, 205, 96), (190, 110, 40)):
            self.assertTrue(hue.is_stock_fire_orange(pixel), pixel)

    def test_acid_green_white_hot_and_grey_walls_do_not(self) -> None:
        for pixel in ((60, 220, 90), (250, 255, 240), (255, 250, 235), (96, 98, 100), (40, 44, 52), (150, 140, 130)):
            self.assertFalse(hue.is_stock_fire_orange(pixel), pixel)

    def test_a_grey_one_channel_frame_never_reads_orange(self) -> None:
        self.assertFalse(hue.is_stock_fire_orange((0,)))


class TestNewOrangeFraction(unittest.TestCase):
    def test_counts_only_pixels_that_turn_orange_after_the_baseline(self) -> None:
        # 40x40. The baseline already has a 10x10 warm lamp (stays orange, never counts);
        # the frame adds a 20x10 flare (200 of 1600 pixels = 1/8).
        lamp = lambda x, y: x >= 30 and y >= 30  # noqa: E731
        base = _image(40, 40, lambda x, y: (230, 140, 60) if lamp(x, y) else (90, 92, 95))
        frame = _image(40, 40, lambda x, y: (230, 140, 60) if lamp(x, y) or (x < 20 and y < 10) else (90, 92, 95))
        self.assertAlmostEqual(hue.new_orange_fraction(base, frame, WHOLE, step=1), 0.125)
        self.assertEqual(hue.new_orange_fraction(base, base, WHOLE, step=1), 0.0)

    def test_a_green_acid_stream_is_not_new_orange(self) -> None:
        base = _image(20, 20, lambda x, y: (90, 92, 95))
        stream = _image(20, 20, lambda x, y: (60, 220, 90) if 5 <= x < 15 else (90, 92, 95))
        self.assertEqual(hue.new_orange_fraction(base, stream, WHOLE, step=1), 0.0)
        self.assertEqual(hue.new_colour_fraction(base, stream, hue.is_acid_green, WHOLE, 1), 0.5)
        self.assertEqual(hue.new_colour_fraction(stream, stream, hue.is_acid_green, WHOLE, 1), 0.0)
        self.assertFalse(hue.is_acid_green((0,)))

    def test_a_black_baseline_from_the_intro_fade_still_counts_the_flare(self) -> None:
        black = _image(10, 10, lambda x, y: (0,), channels=1)
        flare = _image(10, 10, lambda x, y: (240, 150, 60) if x < 5 else (20, 20, 20))
        self.assertAlmostEqual(hue.new_orange_fraction(black, flare, WHOLE, step=1), 0.5)

    def test_the_limit_sits_between_a_clean_spray_and_the_stock_flare(self) -> None:
        # Live on main (2026-12-08): clean sprays read 0.00-0.01 of the region, the flare 0.03-0.22.
        self.assertGreater(hue.NEW_ORANGE_MAX, 0.011)
        self.assertLess(hue.NEW_ORANGE_MAX, 0.03)


if __name__ == "__main__":
    unittest.main()
