"""Offline contracts for the #286 live scenario's pure helpers (``tests/scenarios/_tesla_counter.py``)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for path in (REPO_ROOT / "scripts", REPO_ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import _tesla_counter as counter  # noqa: E402
from waw_harness.capture import Image  # noqa: E402


def _image(paint) -> Image:
    width, height = counter.CLIENT_SIZE
    rows = [bytes(c for x in range(width) for c in paint(x, y)) for y in range(height)]
    return Image(width=width, height=height, channels=3, rows=rows)


class TestMaterialErrors(unittest.TestCase):
    def test_only_shipped_union_materials_count(self) -> None:
        # The stock Nacht console prints this group at map start (11-29 Classic log, before the union).
        log = (
            'Error: Could not load material "nightvision_overlay_goggles".\n'
            'Error: Could not load material "ammo_counter_tesla".\n'
            'Error: Could not load material "decode_characters".\r\n'
            'Error: Could not load material "killicondied".\n'
        )
        self.assertEqual(counter.material_errors(log), ['Error: Could not load material "ammo_counter_tesla".'])
        self.assertEqual(counter.material_errors('Error: Could not load material "HUD_ICON_PPSH".'),
                         ['Error: Could not load material "HUD_ICON_PPSH".'])
        self.assertEqual(counter.material_errors("dvar set bz_event BZ_EVENT|BOX_UNION_REGISTER\n"), [])


class TestPipBand(unittest.TestCase):
    def test_band_sits_on_the_client(self) -> None:
        width, height = counter.CLIENT_SIZE
        x, y, w, h = counter.PIP_BAND
        self.assertTrue(0 <= x and x + w <= width and 0 <= y and y + h <= height)

    def test_counts_near_white_pips_not_the_viewmodel_or_scene(self) -> None:
        def pip(x: int, y: int) -> bool:
            # three 14x5 pips, as the rig draws a full clip (x 1106-1160, y 711-715)
            return 711 <= y <= 715 and any(1106 + 20 * i <= x < 1120 + 20 * i for i in range(3))

        def scene(x: int, y: int) -> tuple[int, int, int]:
            return (200, 140, 60) if x % 3 else (35, 30, 25)  # a lit brown viewmodel: bright but saturated

        full = _image(lambda x, y: (235, 235, 225) if pip(x, y) else scene(x, y))
        empty = _image(scene)
        self.assertEqual(counter.pip_pixels(full), 3 * 14 * 5)
        self.assertGreaterEqual(counter.pip_pixels(full), counter.FULL_MIN_PIXELS)
        self.assertEqual(counter.pip_pixels(empty), 0)
        self.assertLessEqual(counter.pip_pixels(empty), counter.EMPTY_MAX_PIXELS)
        # A white digit above the band (the grenade count, y 695-701) is not counted.
        self.assertEqual(counter.pip_pixels(_image(lambda x, y: (240, 240, 240) if 695 <= y <= 701 else scene(x, y))), 0)


if __name__ == "__main__":
    unittest.main()
