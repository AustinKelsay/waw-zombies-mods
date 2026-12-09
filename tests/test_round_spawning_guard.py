"""round_spawning() waits out an empty level.enemy_spawns instead of crashing (Shi No Numa).

Shi No Numa's zone manager keeps only the spawners of zones a player stands in. Measured live
(2026-12-08): a player in the attic or downstairs before those doors are bought drops
level.enemy_spawns from 4 to 0, and the stock pick ``RandomInt( level.enemy_spawns.size )`` is then a
script runtime error that kills the round's spawn thread. The build adds a wait before the pick.
"""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_mod  # noqa: E402

ROUND_SPAWNING = """round_spawning()
{
	count = 0;
	while( count < max )
	{
		spawn_point = level.enemy_spawns[RandomInt( level.enemy_spawns.size )]; 
		ai = spawn_zombie( spawn_point );
	}
}

round_spawning_test()
{
	spawn_point = level.enemy_spawns[RandomInt( level.enemy_spawns.size )];
}
"""


class TestRoundSpawningGuard(unittest.TestCase):
    def test_guard_lands_before_the_round_pick_only(self) -> None:
        text = ROUND_SPAWNING.replace("\n", "\r\n")
        out = build_mod._guard_round_spawning_empty_spawns(text, "nazi_zombie_sumpf")
        self.assertIn(
            "\t\twhile( level.enemy_spawns.size < 1 )\r\n\t\t{\r\n\t\t\twait( 0.5 );\r\n\t\t}\r\n"
            "\t\tspawn_point = level.enemy_spawns[RandomInt",
            out,
        )
        self.assertEqual(out.count("while( level.enemy_spawns.size < 1 )"), 1)
        build_mod.require_round_spawning_guard(out.encode("latin1"), "nazi_zombie_sumpf")

    def test_fragment_without_round_spawning_is_untouched(self) -> None:
        self.assertEqual(build_mod._guard_round_spawning_empty_spawns("main()\n{\n}\n", "m"), "main()\n{\n}\n")

    def test_round_spawning_without_the_pick_is_refused(self) -> None:
        text = "round_spawning()\n{\n\twait 1;\n}\n\nround_spawning_test()\n{\n\tspawn_point = level.enemy_spawns[RandomInt( level.enemy_spawns.size )];\n}\n"
        with self.assertRaises(ValueError):
            build_mod._guard_round_spawning_empty_spawns(text, "m")

    def test_unguarded_script_fails_the_staging_check(self) -> None:
        with self.assertRaises(ValueError):
            build_mod.require_round_spawning_guard(ROUND_SPAWNING.encode("latin1"), "m")

    def test_every_stock_map_gets_the_guard(self) -> None:
        for map_name in ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory"):
            try:
                stock = build_mod.extract_stock_zombiemode(map_name, build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT)
            except (FileNotFoundError, ValueError, OSError):
                self.skipTest("stock fastfiles not available")
            patched = build_mod.inject_zombiemode_hooks(stock, map_name)
            build_mod.require_round_spawning_guard(patched, map_name)


if __name__ == "__main__":
    unittest.main()
