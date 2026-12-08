"""Offline contracts for the #282 live scenario's pure helpers (``tests/scenarios/_acid_puddle_fx.py``)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for path in (REPO_ROOT / "scripts", REPO_ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import _acid_puddle_fx as acid  # noqa: E402
from waw_harness.capture import Image  # noqa: E402


def _image(width: int, height: int, paint) -> Image:
    rows = [bytes(c for x in range(width) for c in paint(x, y)) for y in range(height)]
    return Image(width=width, height=height, channels=3, rows=rows)


class TestFxLimitLines(unittest.TestCase):
    def test_counts_every_engine_fx_limit_line_and_nothing_else(self) -> None:
        log = (
            "      dvar set bz_event BZ_EVENT|ELEM_ACID_PUDDLE|player=Host;active=8\r\n"
            "FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem\r\n"
            "      dvar set cl_network_warning 0\n"
            "FX_SPOT_LIGHT_LIMIT(1) exceeded - not spawning spot light effect\n"
            "FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem\n"
        )
        self.assertEqual(acid.fx_limit_lines(log), [
            "FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem",
            "FX_SPOT_LIGHT_LIMIT(1) exceeded - not spawning spot light effect",
            "FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem",
        ])
        self.assertEqual(acid.fx_limit_lines("BZ_EVENT|ROUND_START|round=13\n"), [])


class TestGreenFraction(unittest.TestCase):
    def test_bare_grey_floor_reads_zero(self) -> None:
        self.assertEqual(acid.green_fraction(_image(40, 40, lambda x, y: (90, 95, 92))), 0.0)

    def test_a_green_glow_patch_reads_its_share_of_the_region(self) -> None:
        # Region (0,0)-(1,1); a 20x10 patch of glow green in a 40x40 frame is 200/1600 = 1/8 of it.
        glow = _image(40, 40, lambda x, y: (60, 220, 90) if x < 20 and y < 10 else (90, 95, 92))
        self.assertAlmostEqual(acid.green_fraction(glow, (0.0, 0.0, 1.0, 1.0), step=1), 0.125)

    def test_white_hot_and_yellow_light_is_not_acid_green(self) -> None:
        hot = _image(10, 10, lambda x, y: (250, 255, 240) if x % 2 else (230, 240, 60))
        self.assertEqual(acid.green_fraction(hot, (0.0, 0.0, 1.0, 1.0), step=1), 0.0)


if __name__ == "__main__":
    unittest.main()
