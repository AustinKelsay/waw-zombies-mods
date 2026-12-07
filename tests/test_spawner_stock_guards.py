"""Playtest 3 host log: two stock _zombiemode_spawner.gsc lines raised 156 script runtime errors."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_mod  # noqa: E402

SAMPLE = (
    "zombie_follow_enemy()\r\n{\r\n"
    "\t\t\tif( isDefined(self.favoriteenemy.on_zipline) &&  self.favoriteenemy.on_zipline == true )\r\n"
    "}\r\n"
    "zombie_death_event( zombie )\r\n{\r\n"
    "\tzombie waittill( \"death\" );\r\n"
    "\tplaysoundatposition (\"death_vocals\", zombie.origin);\r\n"
    "}\r\n"
)


class TestSpawnerStockGuards(unittest.TestCase):
    def test_guards_zipline_enemy_and_deleted_zombie(self) -> None:
        out = build_mod.guard_spawner_stock_bugs(SAMPLE)
        self.assertIn("isDefined(self.favoriteenemy) && isDefined(self.favoriteenemy.on_zipline)", out)
        self.assertIn('if ( IsDefined( zombie ) && IsDefined( zombie.origin ) ) playsoundatposition ("death_vocals"', out)

    def test_maps_without_the_lines_pass_through(self) -> None:
        self.assertEqual(build_mod.guard_spawner_stock_bugs("main()\r\n{\r\n}\r\n"), "main()\r\n{\r\n}\r\n")


if __name__ == "__main__":
    unittest.main()
