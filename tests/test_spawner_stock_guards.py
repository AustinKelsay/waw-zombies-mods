"""Regression cases for stock spawner runtime errors observed in live playtests."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_mod  # noqa: E402
from tests.waw_sim import FakeEntity, GscArray, GscRuntime, UNDEFINED  # noqa: E402

SAMPLE = (
    "zombie_follow_enemy()\r\n{\r\n"
    "\t\t\tif( isDefined(self.favoriteenemy.on_zipline) &&  self.favoriteenemy.on_zipline == true )\r\n"
    "}\r\n"
    "zombie_death_event( zombie )\r\n{\r\n"
    "\tzombie waittill( \"death\" );\r\n"
    "\tplaysoundatposition (\"death_vocals\", zombie.origin);\r\n"
    "}\r\n"
)

# Resume immediately after the bad_path wait. Shi No Numa reads the crumbs right
# away. Der Riese also needs the guard before it logs the player's position.
BREADCRUMB = """resume_path()
{
    debug_print( "Zombie couldn't path to player at origin: " + self.favoriteenemy.origin + " Falling back to breadcrumb system" );
    crumb_list = self.favoriteenemy.zombie_breadcrumbs;
    return crumb_list;
}
debug_print( message ) { level.diagnostic = message; }
"""

# Nacht and Verrückt use a different loop. A Titan can leave aggro range
# during the first wait or while the zombie is following a breadcrumb.
EARLY_MAP = """resume_path()
{
    enemy_is_not_valid = false;
    for( i = 0; i < self.favoriteenemy.zombie_breadcrumbs.size; i++ )
    {
        self.favoriteenemy = undefined;
        self jitter_enemies_bad_breadcrumbs( i );
    }
    if( enemy_is_not_valid )
    {
        self.zombie_path_timer = 0;
        return;
    }
}
jitter_enemies_bad_breadcrumbs( i ) { self.adjusted = true; }
"""


class TestSpawnerStockGuards(unittest.TestCase):
    def test_guards_zipline_enemy_and_deleted_zombie(self) -> None:
        out = build_mod.guard_spawner_stock_bugs(SAMPLE)
        self.assertIn("isDefined(self.favoriteenemy) && isDefined(self.favoriteenemy.on_zipline)", out)
        self.assertIn('if ( IsDefined( zombie ) && IsDefined( zombie.origin ) ) playsoundatposition ("death_vocals"', out)

    def test_maps_without_the_lines_pass_through(self) -> None:
        self.assertEqual(build_mod.guard_spawner_stock_bugs("main()\r\n{\r\n}\r\n"), "main()\r\n{\r\n}\r\n")

    def test_lost_target_restarts_path_timer_before_accessing_player(self) -> None:
        runtime = GscRuntime(REPO_ROOT / "mod")
        runtime.load_source_module("spawner", build_mod.guard_spawner_stock_bugs(BREADCRUMB))
        zombie = FakeEntity()
        zombie.set_field("zombie_path_timer", 2800)
        self.assertIs(runtime.call_on(zombie, "spawner", "resume_path"), UNDEFINED)
        self.assertEqual(zombie.get_field("zombie_path_timer"), 0)
        self.assertIs(runtime.level.get_field("diagnostic"), UNDEFINED)

    def test_valid_target_keeps_diagnostic_breadcrumbs_and_timer(self) -> None:
        runtime = GscRuntime(REPO_ROOT / "mod")
        runtime.load_source_module("spawner", build_mod.guard_spawner_stock_bugs(BREADCRUMB))
        zombie, player = FakeEntity(), FakeEntity()
        player.set_field("origin", (12, 18, 4))
        player.set_field("zombie_breadcrumbs", "trail")
        zombie.set_field("favoriteenemy", player)
        zombie.set_field("zombie_path_timer", 2800)
        self.assertEqual(runtime.call_on(zombie, "spawner", "resume_path"), "trail")
        self.assertEqual(zombie.get_field("zombie_path_timer"), 2800)
        self.assertIn("Falling back", runtime.level.get_field("diagnostic"))

    def test_early_maps_drop_missing_enemy_before_first_or_next_crumb(self) -> None:
        runtime = GscRuntime(REPO_ROOT / "mod")
        runtime.load_source_module("spawner", build_mod.guard_spawner_stock_bugs(EARLY_MAP))
        player = FakeEntity()
        crumbs = GscArray()
        crumbs.set_item(0, (1, 2, 3))
        player.set_field("zombie_breadcrumbs", crumbs)
        for target in (UNDEFINED, player):
            with self.subTest(target=target):
                zombie = FakeEntity()
                zombie.set_field("favoriteenemy", target)
                zombie.set_field("zombie_path_timer", 2800)
                runtime.call_on(zombie, "spawner", "resume_path")
                self.assertEqual(zombie.get_field("zombie_path_timer"), 0)
                self.assertIs(zombie.get_field("adjusted"), UNDEFINED)


if __name__ == "__main__":
    unittest.main()
