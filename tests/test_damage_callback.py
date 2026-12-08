"""The mod's damage cancels hold on every map, and the Shi No Numa pendulum uses the live override.

Nacht (common.ff), Verruckt and Shi No Numa's Callback_PlayerDamage called level.overridePlayerDamage,
ignored it, and applied the full hit, so Second Chance, the invulnerability windows, Blast Shield and
Lightweight blocked nothing there. The build ships Der Riese's callback (returns after the override)
and makes the older overrides apply their own damage, as Der Riese's does.
"""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_mod  # noqa: E402

FINISH = build_mod.FINISH_PLAYER_DAMAGE_CALL
MAPS = ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory")

OLD_OVERRIDE = """player_damage_override( eInflictor, eAttacker, iDamage, iDFlags, sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, modelIndex, psOffsetTime )
{
	if( iDamage < self.health )
	{
		return;
	}
	players = get_players();
	if( count < players.size )
	{
		return;
	}
	self thread maps\\_laststand::PlayerLastStand( eInflictor, eAttacker, iDamage, sMeansOfDeath, sWeapon, vDir, sHitLoc, psOffsetTime );
	if( count == players.size )
	{
		end_game();
	}
}

end_game()
{
	return;
}
"""

OLD_CALLBACK = """Callback_PlayerDamage( eInflictor, eAttacker, iDamage, iDFlags, sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, modelIndex, psOffsetTime )
{
	if( IsDefined( level.overridePlayerDamage ) )
	{
		self [[level.overridePlayerDamage]]( eInflictor, eAttacker, iDamage, iDFlags, sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, modelIndex, psOffsetTime );
	}
	self finishPlayerDamageWrapper( eInflictor, eAttacker, iDamage, iDFlags, sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, modelIndex, psOffsetTime );
}
"""

DER_RIESE_CALLBACK = """Callback_PlayerDamage( eInflictor, eAttacker, iDamage, iDFlags, sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, modelIndex, psOffsetTime )
{
	// Override MUST call finishPlayerDamage if the damage is to be applied
	if( IsDefined( level.overridePlayerDamage ) )
	{
		self [[level.overridePlayerDamage]]( eInflictor, eAttacker, iDamage, iDFlags, sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, modelIndex, psOffsetTime );
		return;
	}
	self finishPlayerDamageWrapper( eInflictor, eAttacker, iDamage, iDFlags, sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, modelIndex, psOffsetTime );
}
"""


def stock(map_name: str, rel: str) -> bytes:
    try:
        return build_mod.extract_stock_script(map_name, rel, build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT)
    except (FileNotFoundError, ValueError, OSError):
        raise unittest.SkipTest("stock fastfiles not available")


class TestOverrideAppliesDamage(unittest.TestCase):
    def test_both_bare_returns_apply_the_hit_first(self) -> None:
        out = build_mod.patch_player_damage_override_applies_damage(OLD_OVERRIDE.replace("\n", "\r\n"), "m")
        self.assertEqual(out.count(f"\t\t{FINISH}\r\n\t\treturn;"), 2)
        self.assertIn("end_game()\r\n{\r\n\treturn;\r\n}", out)  # other functions are untouched
        build_mod.require_override_applies_damage(out.encode("latin1"), "m")

    def test_der_riese_style_override_is_untouched(self) -> None:
        text = OLD_OVERRIDE.replace("\t\treturn;\n\t}\n\tplayers", f"\t\t{FINISH}\n\t\treturn;\n\t}}\n\tplayers", 1)
        self.assertEqual(build_mod.patch_player_damage_override_applies_damage(text, "m"), text)

    def test_unexpected_return_count_is_refused(self) -> None:
        text = OLD_OVERRIDE.replace("\tself thread maps", "\treturn;\n\tself thread maps", 1)
        with self.assertRaises(ValueError):
            build_mod.patch_player_damage_override_applies_damage(text, "m")

    def test_unpatched_old_override_fails_the_staging_check(self) -> None:
        with self.assertRaises(ValueError):
            build_mod.require_override_applies_damage(OLD_OVERRIDE.encode("latin1"), "m")

    def test_every_stock_map_override_applies_damage(self) -> None:
        for map_name in MAPS:
            zm = build_mod.inject_zombiemode_hooks(stock(map_name, "maps/_zombiemode.gsc"), map_name)
            build_mod.require_override_applies_damage(zm, map_name)


class TestCallbackGlobal(unittest.TestCase):
    def test_der_riese_callback_passes(self) -> None:
        data = DER_RIESE_CALLBACK.encode("latin1")
        self.assertEqual(build_mod.check_callbackglobal_override_applies_damage(data), data)

    def test_old_callback_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            build_mod.check_callbackglobal_override_applies_damage(OLD_CALLBACK.encode("latin1"))

    def test_shipped_stock_callbacks(self) -> None:
        build_mod.check_callbackglobal_override_applies_damage(stock("nazi_zombie_factory", "maps/_callbackglobal.gsc"))
        for map_name in ("nazi_zombie_asylum", "nazi_zombie_sumpf"):
            with self.assertRaises(ValueError, msg=map_name):
                build_mod.check_callbackglobal_override_applies_damage(stock(map_name, "maps/_callbackglobal.gsc"))


class TestSumpfPendulum(unittest.TestCase):
    def test_stock_pendulum_routes_through_the_live_override(self) -> None:
        rel = "maps/nazi_zombie_sumpf_trap_pendulum.gsc"
        out = build_mod.patch_sumpf_solo_hit(stock("nazi_zombie_sumpf", rel), rel).decode("latin1")
        self.assertIn(build_mod.SUMPF_SOLO_HIT, out)
        self.assertNotIn("maps\\_zombiemode::", out)

    def test_missing_call_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            build_mod.patch_sumpf_solo_hit(b"playerPenDamage()\n{\n}\n", "x")


if __name__ == "__main__":
    unittest.main()
