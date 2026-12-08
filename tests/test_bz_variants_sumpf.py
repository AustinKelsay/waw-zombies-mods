"""Shi No Numa's build-time backports of Der Riese's "boss_zombie" rules (Base Zombies ADR-0013, #268).

Shi No Numa's 2008 scripts have no "boss_zombie" branch. scripts/build_mod.py gives its staged powerups and
dogs scripts Der Riese's: the Nuke and the Insta-Kill skip a boss, the Hellhound Round's enemy count leaves
it out, and the Hellhound Round schedule lives in level.next_dog_round, where Zombie Gauntlet's
compute_next_dog_round writes it. The synthetic sources below copy the retail Shi No Numa shapes; the
install checks run the real retail scripts when the game is on this machine.
"""

from __future__ import annotations

import inspect
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_mod  # noqa: E402

from tests.waw_sim import BuiltinRegistry, FakeEntity, GscArray, GscRuntime, UNDEFINED  # noqa: E402

DOGS = "maps\\_zombiemode_dogs_bz_sumpf"
POWERUPS = "maps\\_zombiemode_powerups_bz_sumpf"

# Retail Shi No Numa shapes (nazi_zombie_sumpf.ff _zombiemode_powerups.gsc), trimmed.
STOCK_POWERUPS = """#include maps\\_utility;
#include common_scripts\\utility;
#include maps\\_zombiemode_utility;

nuke_powerup( drop_item )
{
	zombies = getaispeciesarray("axis");
	zombies = get_array_of_closest( drop_item.origin, zombies );

	for (i = 0; i < zombies.size; i++)
	{
		wait (randomfloatrange(0.1, 0.7));
		if( !IsDefined( zombies[i] ) )
		{
			continue;
		}

		if( is_magic_bullet_shield_enabled( zombies[i] ) )
		{
			continue;
		}

		zombies[i] dodamage( zombies[i].health + 666, zombies[i].origin );
	}
}

check_for_instakill( player )
{
	if( IsDefined( player ) && IsAlive( player ) && level.zombie_vars["zombie_insta_kill"])
	{
		if( is_magic_bullet_shield_enabled( self ) )
		{
			return;
		}

		self DoDamage( self.health + 666, self.origin, player );
		player notify("zombie_killed");
	}
}
"""

# Retail Shi No Numa shapes (nazi_zombie_sumpf_patch.ff _zombiemode_dogs.gsc), trimmed.
STOCK_DOGS = """#include maps\\_utility;
#include common_scripts\\utility;
#include maps\\_zombiemode_utility;

dog_round_spawning()
{
	count = 0;
	while( count < max )
	{
		num_player_valid = get_number_of_valid_players();
		while( get_enemy_count() >= num_player_valid * 2 )
		{
			wait( 2 );
		}
		count++;
	}
}

dog_round_tracker()
{
	level.dog_round_count = 1;

	// PI_CHANGE_BEGIN - JMA - making dog rounds random between round 5 thru 7
	next_dog_round = randomintrange( 5, 8 );\t
	// PI_CHANGE_END

	sav_func = level.round_spawn_func;

	while ( 1 )
	{
		level waittill ( "between_round_over" );

		/#
			if( GetDVarInt( "force_dogs" ) > 0 )
			{
				next_dog_round = level.round_number;
			}
		#/

		if ( level.round_number == next_dog_round )
		{
			dog_round_start();
			next_dog_round = level.round_number + randomintrange( 4, 6 );
		}
	}
}

dog_death()
{
	self waittill( "death" );

	if( get_enemy_count() == 0 && level.zombie_total == 0 )
	{
		level.last_dog_origin = self.origin;
		level notify( "last_dog_down" );
	}
}
"""


def patched_powerups(newline: str = "\n") -> str:
    src = STOCK_POWERUPS.replace("\n", newline).encode("latin1")
    return build_mod.inject_boss_powerup_exemptions(src, "nazi_zombie_sumpf").decode("latin1")


def patched_dogs(newline: str = "\n") -> str:
    src = STOCK_DOGS.replace("\n", newline).encode("latin1")
    return build_mod.inject_hound_round_boss_parity(src, "nazi_zombie_sumpf").decode("latin1")


def runnable(text: str) -> str:
    """The offline simulator has no #include or /# #/ developer blocks."""
    text = re.sub(r"(?m)^#include[^\n]*\n", "", text)
    return re.sub(r"/#.*?#/", "", text, flags=re.DOTALL)


def function_body(text: str, name: str) -> str:
    span = build_mod._function_span(text, re.compile(rf"^{name}\s*\([^)]*\)\s*\{{", re.MULTILINE))
    assert span is not None, name
    return text[span[0] : span[1]]


def axis(animname, health: int = 100) -> FakeEntity:
    ent = FakeEntity(f"axis_{animname}")
    ent.set_field("health", health)
    ent.set_field("origin", GscArray([0, 0, 0]))
    if animname is not None:
        ent.set_field("animname", animname)
    return ent


class SumpfStockSim(unittest.TestCase):
    def setUp(self) -> None:
        self.ai: list[FakeEntity] = []
        self.damage: list[tuple[str, int]] = []

        def functions(rt, name, args, line):
            if name == "getaispeciesarray":
                return True, GscArray(list(self.ai))
            if name == "is_magic_bullet_shield_enabled":
                return True, False
            return False, UNDEFINED

        def methods(rt, receiver, method, args, line):
            if method == "dodamage":
                self.damage.append((receiver.name, args[0]))
                return True, UNDEFINED
            return False, UNDEFINED

        self.rt = GscRuntime(MOD_ROOT, registries=(BuiltinRegistry(functions=functions, methods=methods),))
        zv = GscArray()
        zv.set_item("zombie_insta_kill", 1)
        self.rt.level.set_field("zombie_vars", zv)


class TestHoundRoundEnemyCount(SumpfStockSim):
    def test_leaves_the_pack_leader_out_like_der_riese(self) -> None:
        self.rt.load_source_module(DOGS, runnable(patched_dogs()))
        self.ai = [axis("zombie_dog"), axis("zombie_dog"), axis("boss_zombie")]
        self.assertEqual(self.rt.call(DOGS, "bz_hound_round_enemy_count"), 2)
        # Anything without an animname still counts, as stock's plain array size would.
        self.ai.append(axis(None))
        self.assertEqual(self.rt.call(DOGS, "bz_hound_round_enemy_count"), 3)
        self.ai = [axis("boss_zombie")]
        self.assertEqual(self.rt.call(DOGS, "bz_hound_round_enemy_count"), 0)

    def test_both_stock_calls_use_it(self) -> None:
        text = patched_dogs()
        self.assertNotIn("get_enemy_count()", text)
        self.assertIn("while( bz_hound_round_enemy_count() >= num_player_valid * 2 )", function_body(text, "dog_round_spawning"))
        self.assertIn("if( bz_hound_round_enemy_count() == 0 && level.zombie_total == 0 )", function_body(text, "dog_death"))
        self.assertEqual(text.count("\nbz_hound_round_enemy_count()\n{"), 1)


class TestHoundRoundSchedule(unittest.TestCase):
    def test_schedule_moves_to_level_next_dog_round(self) -> None:
        body = function_body(patched_dogs(), "dog_round_tracker")
        self.assertIsNone(re.search(r"(?<![\w.])next_dog_round\b", body))
        self.assertEqual(body.count("level.next_dog_round"), 5)
        self.assertIn("if ( level.round_number == level.next_dog_round )", body)
        self.assertIn("level.next_dog_round = level.round_number + randomintrange( 4, 6 );", body)

    def test_first_roll_keeps_a_schedule_zombie_gauntlet_already_set(self) -> None:
        body = function_body(patched_dogs(), "dog_round_tracker")
        self.assertIn("if ( !IsDefined( level.next_dog_round ) ) { level.next_dog_round = randomintrange( 5, 8 ); }", body)

    def test_gauntlet_writes_the_same_level_field(self) -> None:
        mode = (MOD_ROOT / "maps" / "_gauntlet_mode.gsc").read_text(encoding="latin1")
        self.assertIn("level.next_dog_round = next_dog;", mode)


class TestBossPowerupExemptions(SumpfStockSim):
    def setUp(self) -> None:
        super().setUp()
        self.rt.load_source_module(POWERUPS, runnable(patched_powerups()))

    def test_insta_kill_skips_a_boss(self) -> None:
        player = FakeEntity("p1", is_player=True)
        player.set_field("health", 100)
        boss = axis("boss_zombie", 8360)
        self.rt.call_on(boss, POWERUPS, "check_for_instakill", player)
        self.assertEqual(self.damage, [])
        zombie = axis("zombie", 950)
        self.rt.call_on(zombie, POWERUPS, "check_for_instakill", player)
        self.assertEqual(self.damage, [("axis_zombie", 950 + 666)])

    def test_nuke_skips_a_boss(self) -> None:
        body = function_body(patched_powerups(), "nuke_powerup")
        skip = body.index('if( IsDefined( zombies[i].animname ) && zombies[i].animname == "boss_zombie" )')
        self.assertLess(skip, body.index("is_magic_bullet_shield_enabled( zombies[i] )"))
        self.assertLess(skip, body.index("dodamage"))
        self.assertIn("continue;", body[skip : body.index("is_magic_bullet_shield_enabled( zombies[i] )")])


class TestBackportBuild(unittest.TestCase):
    def test_keeps_line_endings(self) -> None:
        for newline in ("\n", "\r\n"):
            for out in (patched_dogs(newline), patched_powerups(newline)):
                with self.subTest(newline=repr(newline)):
                    self.assertEqual(out.count("\r\n"), out.count("\n") if newline == "\r\n" else 0)

    def test_fails_on_unknown_stock_text(self) -> None:
        for needle in ("is_magic_bullet_shield_enabled( self )", "nuke_powerup( drop_item )", "check_for_instakill( player )"):
            with self.subTest(needle=needle), self.assertRaises(ValueError):
                build_mod.inject_boss_powerup_exemptions(STOCK_POWERUPS.replace(needle, "x", 1).encode("latin1"), "t")
        for needle in ("dog_round_tracker()", "next_dog_round = randomintrange( 5, 8 );", "get_enemy_count() == 0"):
            with self.subTest(needle=needle), self.assertRaises(ValueError):
                build_mod.inject_hound_round_boss_parity(STOCK_DOGS.replace(needle, "x", 1).encode("latin1"), "t")

    def test_refuses_a_script_that_already_has_der_riese_rules(self) -> None:
        with self.assertRaises(ValueError):
            build_mod.inject_boss_powerup_exemptions(patched_powerups().encode("latin1"), "t")
        with self.assertRaises(ValueError):
            build_mod.inject_hound_round_boss_parity(patched_dogs().encode("latin1"), "t")

    def test_only_shi_no_numa_gets_them_after_its_other_hooks(self) -> None:
        self.assertEqual(build_mod.PACK_LEADER_BACKPORT_MAPS, ("nazi_zombie_sumpf",))
        source = inspect.getsource(build_mod.stage_mod_files)
        extra = "            powerups_patched = inject_extra_powerup_hooks(powerups_patched, map_name)\n"
        boss = (
            "            if map_name in PACK_LEADER_BACKPORT_MAPS:\n"
            "                powerups_patched = inject_boss_powerup_exemptions(powerups_patched, map_name)\n"
        )
        self.assertEqual(source.count(extra + boss), 1)
        dogs = (
            "            if map_name in PACK_LEADER_BACKPORT_MAPS:\n"
            "                dogs_patched = inject_hound_round_boss_parity(dogs_patched, map_name)\n"
        )
        self.assertEqual(source.count(dogs), 1)
        self.assertLess(source.index("dogs_patched = inject_zombiemode_dogs_hooks("), source.index(dogs))

    def test_adds_no_cross_file_reference(self) -> None:
        for text in (patched_dogs(), patched_powerups()):
            added = set(re.findall(r"maps\\\w+::\w+", text)) - set(re.findall(r"maps\\\w+::\w+", STOCK_DOGS + STOCK_POWERUPS))
            self.assertEqual(added, set())


def _install_script(map_name: str, rel: str) -> bytes | None:
    try:
        return build_mod.try_extract_stock_script(map_name, rel, build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT)
    except FileNotFoundError:
        return None


class TestRetailScripts(unittest.TestCase):
    """The real retail scripts, when the game is installed on this machine."""

    def scripts(self, map_name: str) -> tuple[bytes, bytes]:
        dogs = _install_script(map_name, "maps/_zombiemode_dogs.gsc")
        powerups = _install_script(map_name, "maps/_zombiemode_powerups.gsc")
        if dogs is None or powerups is None:
            self.skipTest(f"{map_name} not installed")
        return dogs, powerups

    def test_der_riese_already_has_the_rules_shi_no_numa_gets(self) -> None:
        dogs, powerups = self.scripts("nazi_zombie_factory")
        self.assertIn(b"level.next_dog_round = randomintrange( 5, 8 );", dogs)
        self.assertEqual(powerups.count(b'animname == "boss_zombie"'), 2)
        utility = _install_script("nazi_zombie_factory", "maps/_zombiemode_utility.gsc")
        self.assertIn(b'enemies[i].animname != "boss_zombie"', utility)

    def test_shi_no_numa_retail_scripts_take_the_backport(self) -> None:
        dogs, powerups = self.scripts("nazi_zombie_sumpf")
        self.assertNotIn(b"boss_zombie", dogs + powerups)
        dogs_out = build_mod.inject_hound_round_boss_parity(build_mod.inject_zombiemode_dogs_hooks(dogs), "nazi_zombie_sumpf")
        text = dogs_out.decode("latin1")
        # Retail has five uses of the local (two in developer blocks), plus the IsDefined guard.
        self.assertEqual(function_body(text, "dog_round_tracker").count("level.next_dog_round"), 6)
        self.assertEqual(text.count("bz_hound_round_enemy_count()"), 3)
        self.assertIn(".bz_spawning_dog = true;", text)
        powerups_out = build_mod.inject_boss_powerup_exemptions(powerups, "nazi_zombie_sumpf").decode("latin1")
        self.assertEqual(powerups_out.count('animname == "boss_zombie"'), 2)


if __name__ == "__main__":
    unittest.main()
