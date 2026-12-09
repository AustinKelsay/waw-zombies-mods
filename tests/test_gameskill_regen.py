"""Health regen must refill the composed max health (Titan 200, Juggernog 160/220) on every map.

Found on the Plutonium two-player rig (2026-12-08): on Nacht a Titan that took one claw regenerated to
100 and stayed at health=100;maxhealth=200, so two claws downed it, with or without a revive first.
Nacht (common.ff), Verruckt and Shi No Numa regenerate with ``self setnormalhealth( newHealth )``, which
WaW scales by 100. Der Riese's patch writes ``self.health = int( newHealth * self.maxHealth )``. The
build ships Der Riese's _gameskill.gsc on every map and refuses one without that fill.
"""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT))

import build_mod  # noqa: E402

SETNORMALHEALTH_REGEN = """playerHealthRegen()
{
	for( ;; )
	{
		wait( 0.05 );
		if( self.health / self.maxHealth >= oldratio )
		{
			 if ( !maps\\_collectibles::has_collectible( "collectible_vampire" ) )
				self setnormalhealth( newHealth );
			oldRatio = self.health / self.maxHealth;
			continue;
		}
	}
}
"""

DER_RIESE_REGEN = """playerHealthRegen()
{
	for( ;; )
	{
		wait( 0.05 );
		if( self.health / self.maxHealth >= oldratio )
		{
			 if ( GetDvar( "zombiemode" ) == "1" )
			 {
				 sav = self.maxHealth;
				 self.health = int( newHealth * self.maxHealth );
				 self.maxHealth = sav;
			 }
			 else if ( !maps\\_collectibles::has_collectible( "collectible_vampire" ) )
				self setnormalhealth( newHealth );
			oldRatio = self.health / self.maxHealth;
			continue;
		}
	}
}
"""


class TestGameskillRegenCheck(unittest.TestCase):
    def test_der_riese_fill_passes_unchanged(self) -> None:
        data = DER_RIESE_REGEN.replace("\n", "\r\n").encode("latin1")
        self.assertEqual(build_mod.check_gameskill_regen_fills_max_health(data), data)

    def test_setnormalhealth_only_regen_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            build_mod.check_gameskill_regen_fills_max_health(SETNORMALHEALTH_REGEN.encode("latin1"))

    def test_direct_mod_reference_is_refused(self) -> None:
        bad = DER_RIESE_REGEN + "\nfoo()\n{\n\tmaps\\_bz_hooks::bz_enabled();\n}\n"
        with self.assertRaises(ValueError):
            build_mod.check_gameskill_regen_fills_max_health(bad.encode("latin1"))

    def test_shipped_maps_differ_only_where_expected(self) -> None:
        """On the rig: Der Riese fills against maxhealth; Verruckt and Shi No Numa do not."""
        try:
            factory = build_mod.extract_stock_script(
                "nazi_zombie_factory", "maps/_gameskill.gsc", build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT
            )
        except (FileNotFoundError, ValueError, OSError):
            self.skipTest("stock fastfiles not available")
        build_mod.check_gameskill_regen_fills_max_health(factory)
        for map_name in ("nazi_zombie_asylum", "nazi_zombie_sumpf"):
            stock = build_mod.try_extract_stock_script(
                map_name, "maps/_gameskill.gsc", build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT
            )
            if stock is None:
                continue
            with self.assertRaises(ValueError, msg=map_name):
                build_mod.check_gameskill_regen_fills_max_health(stock)


if __name__ == "__main__":
    unittest.main()
