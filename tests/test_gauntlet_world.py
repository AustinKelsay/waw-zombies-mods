"""Offline contracts for Map World State carryover (#128, Gauntlet ADR-0002).

Runs the real ``mod/maps/_gauntlet_world.gsc`` (ledger encode / decode / clear, capture, replay)
in the WaW simulator. Replay is driven through stock-shaped blocker scripts patched by the real
``build_mod`` injector, so the checks cover the same branch the live build takes.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch as mock_patch

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_mod  # noqa: E402

from tests.waw_sim import (  # noqa: E402
    UNDEFINED,
    BuiltinRegistry,
    FakeDvarStore,
    FakeEntity,
    FakePlayer,
    GscArray,
    GscRuntime,
    parse_source,
)

WORLD = "maps\\_gauntlet_world"
STATE = "maps\\_gauntlet_state"
WIPE = "maps\\_gauntlet_wipe"
DVAR = "gauntlet_world_state"
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "stock_map_entities.json"
BLOCKER_NAMES = ("zombie_door", "zombie_debris", "zombie_double_door")
STOCK_MAPS = ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory")

# Stock-shaped, test-owned blockers: the purchase gate of every era plus one opening side effect
# of each kind (path, spawner, flag, trigger). Not a copy of a stock script.
OLD_BLOCKERS = r"""

init()
{
	init_blockers();
}

init_blockers()
{
}

door_think()
{
	while( 1 )
	{
		self waittill( "trigger", who );

		if(isDefined(self.script_noteworthy) && self.script_noteworthy == "electric_door")
		{
			return;
		}

		if( !who UseButtonPressed() )
		{
			continue;
		}

		if( who in_revive_trigger() )
		{
			continue;
		}

		if( is_player_valid( who ) )
		{
			if( who.score >= self.zombie_cost )
			{
				// set the score
				who maps\_zombiemode_score::minus_to_player_score( self.zombie_cost );

				self.door connectpaths();
				play_sound_at_pos( "purchase", self.door.origin );
				play_sound_at_pos( "door_slide_open", self.door.origin );
				self.door add_new_zombie_spawners();
				if( IsDefined( self.script_flag ) )
				{
					flag_set( self.script_flag );
				}
				all_trigs = getentarray( self.target, "target" );
				for( i = 0; i < all_trigs.size; i++ )
				{
					all_trigs[i] delete();
				}
				break;
			}
			else // Not enough money
			{
				play_sound_at_pos( "no_purchase", self.door.origin );
				break;
			}
		}
		break;
	}
}

debris_think()
{
	while( 1 )
	{
		self waittill( "trigger", who );
		if( !who UseButtonPressed() )
		{
			continue;
		}
		if( who in_revive_trigger() )
		{
			continue;
		}
		if( is_player_valid( who ) )
		{
			if( who.score >= self.zombie_cost )
			{
				who maps\_zombiemode_score::minus_to_player_score( self.zombie_cost );
				if( IsDefined( self.script_flag ) )
				{
					flag_set( self.script_flag );
				}
				play_sound_at_pos( "purchase", self.origin );
				level notify ("junk purchased");
				all_trigs = getentarray( self.target, "target" );
				for( i = 0; i < all_trigs.size; i++ )
				{
					all_trigs[i] delete();
				}
				break;
			}
			else
			{
				play_sound_at_pos( "no_purchase", self.origin );
				break;
			}
		}
		break;
	}
}

add_new_zombie_spawners()
{
	level.enemy_spawns = level.enemy_spawns + 1;
}
"""

NEW_BLOCKERS = r"""
init()
{
	init_blockers();
}

door_think()
{
	while( 1 )
	{
		if(isDefined(self.script_noteworthy) && self.script_noteworthy == "electric_door")
		{
			flag_wait( "electricity_on" );
		}
		else
		{
			self waittill( "trigger", who );
			if( !who UseButtonPressed() )
			{
				continue;
			}
			if( who in_revive_trigger() )
			{
				continue;
			}
			if( is_player_valid( who ) )
			{
				if( who.score >= self.zombie_cost )
				{
					// set the score
					who maps\_zombiemode_score::minus_to_player_score( self.zombie_cost );
					if( isDefined( level.achievement_notify_func ) )
					{
						level [[ level.achievement_notify_func ]]( "DLC3_ZOMBIE_ALL_DOORS" );
					}
					bbPrint( "zombie_uses: playername %s cost %d type door", who.playername, self.zombie_cost );
				}
				else // Not enough money
				{
					play_sound_at_pos( "no_purchase", self.origin );
					continue;
				}
			}
		}
		play_sound_at_pos( "door_slide_open", self.origin );
		play_sound_at_pos( "purchase", self.origin );
		if( IsDefined( self.script_flag ) )
		{
			flag_set( self.script_flag );
		}
		all_trigs = getentarray( self.target, "target" );
		for( i = 0; i < all_trigs.size; i++ )
		{
			all_trigs[i] trigger_off();
		}
		break;
	}
}

debris_think()
{
	while( 1 )
	{
		self waittill( "trigger", who );
		if( !who UseButtonPressed() )
		{
			continue;
		}
		if( who in_revive_trigger() )
		{
			continue;
		}
		if( is_player_valid( who ) )
		{
			if( who.score >= self.zombie_cost )
			{
				who maps\_zombiemode_score::minus_to_player_score( self.zombie_cost );
				if( isDefined( level.achievement_notify_func ) )
				{
					level [[ level.achievement_notify_func ]]( "DLC3_ZOMBIE_ALL_DOORS" );
				}
				bbPrint( "zombie_uses: playername %s cost %d type debris", who.playername, self.zombie_cost );
				play_sound_at_pos( "purchase", self.origin );
				break;
			}
			else
			{
				play_sound_at_pos( "no_purchase", self.origin );
			}
		}
	}
}
"""

DOUBLE_DOOR_BLOCKERS = r"""
init()
{
}

double_door_think()
{
    while(1)
    {
        self waittill( "trigger", who );

        if( !who UseButtonPressed() )
		{
			continue;
		}

		if( who in_revive_trigger() )
		{
			continue;
		}

		if( is_player_valid( who ) )
		{
			if( who.score >= self.zombie_cost )
			{
				// set the score
				who maps\_zombiemode_score::minus_to_player_score( self.zombie_cost );
                play_sound_at_pos( "purchase", self.origin );
                if( IsDefined( self.script_flag ) )
				{
					flag_set( self.script_flag );
				}
				all_trigs = getentarray( self.target, "target" );
				for( i = 0; i < all_trigs.size; i++ )
				{
					all_trigs[i] delete();
				}
				break;
		    }
		    else // Not enough money
			{
				playsoundatposition( "no_purchase_door", self.origin );
			}
		}
    }
}
"""


def patch(source: str) -> str:
    return build_mod.inject_world_state_hooks(source.encode("latin1")).decode("latin1")


class WorldSim:
    """The real world module plus stock-shaped blockers that answer ``trig notify( "trigger" )``."""

    THINK = {"zombie_door": "door_think", "zombie_debris": "debris_think", "zombie_double_door": "double_door_think"}

    def __init__(self, map_name: str, dvars: FakeDvarStore | None = None) -> None:
        self.dvars = dvars if dvars is not None else FakeDvarStore()
        self.sounds: list[str] = []
        self.flags: list[str] = []
        self.spawner_adds = 0
        self.opened: list[FakeEntity] = []
        self.waits: list[float] = []
        self.actions: list[tuple[str, object]] = []
        self.charges: list[int] = []
        self.ent_by_name: dict[str, FakeEntity] = {}
        self.rt = GscRuntime(
            MOD_ROOT, self.dvars, legacy_noop_async=True,
            registries=(BuiltinRegistry(functions=self._functions, methods=self._methods),),
        )
        self.rt.level.set_field("script", map_name)
        self.rt.level.set_field("enemy_spawns", 0)
        self.rt.level.set_field("flag", GscArray())
        self.rt.level.set_field("open_chest_location", GscArray())
        self.rt.level.set_field("zones", GscArray())
        self.flag_array = self.rt.level.get_field("flag")
        for name in ("electricity_on", "electric_switch_used"):
            self.flag_array.set_item(name, False)
        self.rt.load_source_module("maps/test_old", patch(OLD_BLOCKERS))
        self.rt.load_source_module("maps/test_new", patch(NEW_BLOCKERS))
        self.rt.load_source_module("maps/test_double", patch(DOUBLE_DOOR_BLOCKERS))
        self.map_name = map_name
        self.player = FakePlayer("Wave")
        self.player.set_field("score", 4321)
        self.rt.players.append(self.player)
        self.dvars.set("gauntlet_active", "1")

    def _functions(self, rt, name, args, line):
        if name == "wait":
            self.waits.append(float(args[0]))
            self.actions.append(("wait", float(args[0])))
        elif name == "play_sound_at_pos":
            self.sounds.append(str(args[0]))
        elif name == "flag_set":
            self.flags.append(str(args[0]))
            self.flag_array.set_item(str(args[0]), True)
        elif name == "flag_wait":
            return True, UNDEFINED
        elif name == "is_player_valid":
            return True, isinstance(args[0], FakePlayer)
        elif name == "bbprint":
            self.sounds.append("bbprint")
        elif name == "getent":
            return True, self.ent_by_name.get(str(args[0]), UNDEFINED)
        else:
            return False, None
        return True, UNDEFINED

    def _methods(self, rt, receiver, method, args, line):
        if method == "waittill" and len(args) == 2:
            return True, UNDEFINED
        if method in ("connectpaths", "trigger_off"):
            if method == "trigger_off":
                receiver.set_field("trigger_off", True)
            return True, UNDEFINED
        if method == "in_revive_trigger":
            return True, False
        if method == "add_new_zombie_spawners":
            return False, None
        if method.endswith("minus_to_player_score"):
            receiver.set_field("score", receiver.get_field("score") - args[0])
            self.charges.append(args[0])
            return True, UNDEFINED
        if method == "delete":
            receiver.deleted = True
            for ents in rt.world_entities.values():
                if receiver in ents:
                    ents.remove(receiver)
            return True, UNDEFINED
        if method == "notify" and str(args[0]) == "trigger" and isinstance(receiver, FakeEntity):
            self.actions.append(("trigger", receiver))
            self.trigger(receiver)
            return True, UNDEFINED
        return False, None

    def trigger(self, ent: FakeEntity) -> None:
        kind = ent.get_field("targetname")
        self.opened.append(ent)
        if kind == "power":
            self.flag_array.set_item(ent.get_field("flag_name"), True)
            return
        if kind == "zombie_double_door":
            module = "maps/test_double"
        else:
            module = "maps/test_new" if self.map_name == "nazi_zombie_factory" else "maps/test_old"
        self.rt.call_on(ent, module, self.THINK[kind])

    def blocker(self, kind: str, x: float, y: float, target: str, *, flag: str | None = None, cost: int = 750,
                noteworthy: str | None = None) -> FakeEntity:
        ent = FakeEntity(kind, ent_num=300 + len(self.opened), is_player=False)
        ent.set_field("targetname", kind)
        ent.set_field("target", target)
        ent.set_field("origin", GscArray([x, y, 100]))
        ent.set_field("zombie_cost", cost)
        ent.set_field("gauntlet_world_hooked", True)  # set by the hooked stock think thread at map init
        door = FakeEntity("door", ent_num=900, is_player=False)
        door.set_field("origin", GscArray([x, y, 100]))
        ent.set_field("door", door)
        if flag:
            ent.set_field("script_flag", flag)
        if noteworthy:
            ent.set_field("script_noteworthy", noteworthy)
        self.rt.world_entities.setdefault(("targetname", kind), []).append(ent)
        self.rt.world_entities.setdefault(("target", target), []).append(ent)
        return ent

    def power_switch(self, name: str, flag_name: str) -> FakeEntity:
        sw = FakeEntity(name, ent_num=990, is_player=False)
        sw.set_field("targetname", "power")
        sw.set_field("flag_name", flag_name)
        self.ent_by_name[name] = sw
        return sw

    def call(self, fn: str, *args):
        return self.rt.call(WORLD, fn, *args)

    def keys(self, map_name: str) -> list[str]:
        return self.call("world_load", map_name).keys.to_list()

    def power(self, map_name: str) -> bool:
        return bool(self.call("world_load", map_name).power)

    def events(self, name: str) -> list[str]:
        return [e for e in self.rt.emitted_events if e.startswith(f"GAUNTLET_EVENT|{name}|")]

    def threads(self) -> list[str]:
        return [name for _, name, _ in self.rt.thread_intents]


class TestLedger(unittest.TestCase):
    def setUp(self) -> None:
        self.sim = WorldSim("nazi_zombie_factory")

    def test_unset_ledger_is_the_stock_sandbox_on_every_map(self) -> None:
        for m in STOCK_MAPS:
            self.assertEqual((self.sim.keys(m), self.sim.power(m)), ([], False))

    def test_encode_is_per_map_and_keeps_opening_order(self) -> None:
        self.assertTrue(self.sim.call("world_add_key", "nazi_zombie_factory", "359/304"))
        self.assertTrue(self.sim.call("world_add_key", "nazi_zombie_factory", "-443/-98"))
        self.assertTrue(self.sim.call("world_add_key", "nazi_zombie_prototype", "5/1060"))
        self.assertEqual(self.sim.dvars.get(DVAR), "prototype:0:5/1060;factory:0:359/304,-443/-98")
        self.assertEqual(self.sim.keys("nazi_zombie_factory"), ["359/304", "-443/-98"])
        self.assertEqual(self.sim.keys("nazi_zombie_asylum"), [])

    def test_power_flag_is_per_map_and_survives_later_doors(self) -> None:
        self.assertTrue(self.sim.call("world_set_power", "nazi_zombie_asylum"))
        self.assertEqual(self.sim.dvars.get(DVAR), "asylum:1:")
        self.assertTrue(self.sim.call("world_add_key", "nazi_zombie_asylum", "1009/492"))
        self.assertEqual(self.sim.dvars.get(DVAR), "asylum:1:1009/492")
        self.assertTrue(self.sim.power("nazi_zombie_asylum"))
        self.assertFalse(self.sim.power("nazi_zombie_factory"))

    def test_duplicate_key_and_power_are_not_stored_twice(self) -> None:
        self.assertTrue(self.sim.call("world_add_key", "nazi_zombie_sumpf", "9533/260"))
        self.assertFalse(self.sim.call("world_add_key", "nazi_zombie_sumpf", "9533/260"))
        self.assertTrue(self.sim.call("world_set_power", "nazi_zombie_sumpf"))
        self.assertFalse(self.sim.call("world_set_power", "nazi_zombie_sumpf"))
        self.assertEqual(self.sim.dvars.get(DVAR), "sumpf:1:9533/260")

    def test_unknown_map_is_never_written(self) -> None:
        self.assertFalse(self.sim.call("world_add_key", "nazi_zombie_custom", "1/2"))
        self.assertFalse(self.sim.call("world_set_power", "nazi_zombie_custom"))
        self.assertEqual(self.sim.dvars.get(DVAR), "")

    def test_malformed_ledger_entries_are_dropped(self) -> None:
        self.sim.dvars.set(DVAR, "factory:1:359/304,junk,12,7/8/9,4x/5,359/304;bogus:1:1/2;asylum;factory2")
        self.assertEqual(self.sim.keys("nazi_zombie_factory"), ["359/304"])
        self.assertTrue(self.sim.power("nazi_zombie_factory"))
        self.assertEqual(self.sim.keys("nazi_zombie_asylum"), [])
        self.sim.call("world_add_key", "nazi_zombie_prototype", "178/574")
        self.assertEqual(self.sim.dvars.get(DVAR), "prototype:0:178/574;factory:1:359/304")

    def test_keys_round_the_trigger_origin_symmetrically(self) -> None:
        for origin, key in (((359.0, 304.0, 94.0), "359/304"), ((-443.4, -98.6, 1), "-443/-99"),
                            ((0.5, -0.5, 1), "1/-1"), ((0.2, -0.2, 1), "0/0")):
            ent = FakeEntity("t", ent_num=7, is_player=False)
            ent.set_field("origin", GscArray(list(origin)))
            self.assertEqual(self.sim.call("world_key", ent), key)

    def test_key_ignores_height_so_a_switched_off_trigger_keeps_its_key(self) -> None:
        ent = FakeEntity("t", ent_num=7, is_player=False)
        ent.set_field("origin", GscArray([359, 304, -9906]))  # stock trigger_off() lowers z by 10000
        self.assertEqual(self.sim.call("world_key", ent), "359/304")

    def test_every_fixture_blocker_has_a_unique_key_and_all_of_them_fit_the_dvar(self) -> None:
        fixture = json.loads(FIXTURE.read_text())
        counts = {}
        for m in STOCK_MAPS:
            keys = [f"{round(e['origin'][0])}/{round(e['origin'][1])}" for e in fixture[m] if e["targetname"] in BLOCKER_NAMES]
            self.assertEqual(len(keys), len(set(keys)), m)
            counts[m] = len(keys)
            for key in keys:
                self.assertTrue(self.sim.call("world_add_key", m, key), (m, key))
            self.sim.call("world_set_power", m)
            self.assertEqual(self.sim.keys(m), keys)
        self.assertEqual(counts, {"nazi_zombie_prototype": 6, "nazi_zombie_asylum": 19, "nazi_zombie_sumpf": 12, "nazi_zombie_factory": 12})
        # Every trigger of every map recorded (both sides of each door) is the worst case.
        self.assertLess(len(self.sim.dvars.get(DVAR)), 512)

    def test_a_ledger_that_would_overflow_the_dvar_keeps_its_old_value(self) -> None:
        for i in range(90):
            self.sim.call("world_add_key", "nazi_zombie_factory", f"{10000 + i}/-{10000 + i}")
        value = self.sim.dvars.get(DVAR)
        self.assertLessEqual(len(value), 1000)
        self.assertTrue(value.startswith("factory:0:10000/-10000,10001/-10001"))
        self.assertTrue(re.fullmatch(r"factory:0:(-?\d+/-?\d+,)*-?\d+/-?\d+", value))


class TestClear(unittest.TestCase):
    def setUp(self) -> None:
        self.sim = WorldSim("nazi_zombie_factory")
        self.sim.dvars.set(DVAR, "prototype:0:5/1060;factory:1:359/304")

    def test_run_reset_and_fresh_run_clear_every_map(self) -> None:
        self.sim.rt.call(STATE, "clear_run_state")
        self.assertEqual(self.sim.dvars.get(DVAR), "")
        self.sim.dvars.set(DVAR, "asylum:1:")
        self.sim.rt.call(STATE, "init_fresh_run", "run_2", "", 4)
        self.assertEqual(self.sim.dvars.get(DVAR), "")

    def test_team_wipe_clears_every_map(self) -> None:
        self.sim.rt.call(WIPE, "clear_all_run_dvars")
        self.assertEqual(self.sim.dvars.get(DVAR), "")

    def test_stage_transition_and_lobby_handoff_keep_the_ledger(self) -> None:
        before = self.sim.dvars.get(DVAR)
        state = self.sim.rt.call(STATE, "init_fresh_run", "run_3", "", 4)
        self.sim.dvars.set(DVAR, before)
        state = self.sim.rt.call(STATE, "advance_run_state", state, 4, 4)
        info = self.sim.rt.call("maps\\_gauntlet_rules", "get_stage_info", 1, 2)
        self.sim.rt.call(STATE, "set_lobby_handoff_dvars", info)
        # The next Stage boots in a new script VM: pending cleared, lobby dvars cleared.
        state = self.sim.rt.call(STATE, "load_run_state")
        state.set_field("pending_transition", False)
        self.sim.rt.call(STATE, "save_run_state", state)
        self.sim.rt.call(STATE, "clear_lobby_handoff_dvars")
        self.assertEqual(self.sim.dvars.get(DVAR), before)


class TestStockInjection(unittest.TestCase):
    def test_all_three_eras_patch_and_parse(self) -> None:
        for source in (OLD_BLOCKERS, NEW_BLOCKERS, DOUBLE_DOOR_BLOCKERS):
            parse_source(patch(source))
    
    def test_injection_adds_no_cross_file_reference(self) -> None:
        ref = re.compile(r"maps\\[A-Za-z0-9_]+::[A-Za-z0-9_]+")
        for source in (OLD_BLOCKERS, NEW_BLOCKERS, DOUBLE_DOOR_BLOCKERS):
            self.assertEqual(ref.findall(patch(source)), ref.findall(source))

    def test_crlf_is_kept(self) -> None:
        out = build_mod.inject_world_state_hooks(OLD_BLOCKERS.replace("\n", "\r\n").encode("latin1"))
        self.assertEqual(out.count(b"\n"), out.count(b"\r\n"))

    def test_drifted_stock_script_fails_the_build(self) -> None:
        for broken in (OLD_BLOCKERS.replace("UseButtonPressed", "AttackButtonPressed"),
                       OLD_BLOCKERS.replace('"purchase"', '"buy"'),
                       "init()\n{\n}\n"):
            with self.assertRaises(ValueError):
                build_mod.inject_world_state_hooks(broken.encode("latin1"))

    def test_rewire_points_every_caller_at_the_hooked_blockers(self) -> None:
        text = "a() { maps\\_zombiemode_blockers::init(); maps\\_zombiemode_blockers_new::remove_chunk(); maps\\nazi_zombie_sumpf_blockers::init(); }"
        out = build_mod.rewire_blockers_refs(text, "_zombiemode_blockers_gauntlet_sumpf")
        self.assertEqual(out.count("maps\\_zombiemode_blockers_gauntlet_sumpf::"), 2)
        self.assertIn("maps\\nazi_zombie_sumpf_blockers::init();", out)

    def test_staging_hooks_each_map_and_leaves_no_caller_on_the_stock_module(self) -> None:
        caller = "a()\n{\n\tmaps\\_zombiemode_blockers::init();\n\tmaps\\_zombiemode_blockers_new::init();\n}\n"
        for m in STOCK_MAPS:
            slug = m.removeprefix("nazi_zombie_")
            module = f"_zombiemode_blockers_gauntlet_{slug}"
            stock = {
                "maps/_zombiemode_blockers.gsc": OLD_BLOCKERS,
                "maps/_zombiemode_blockers_new.gsc": NEW_BLOCKERS,
                "maps/nazi_zombie_sumpf_blockers.gsc": DOUBLE_DOOR_BLOCKERS,
            }
            asked: list[str] = []

            def extract(map_name, rel, steam, tools):
                asked.append(rel)
                return stock[rel].encode("latin1")

            with self.subTest(map=m), TemporaryDirectory() as tmp, mock_patch.object(build_mod, "extract_stock_script", extract):
                maps_dir = Path(tmp) / "maps"
                maps_dir.mkdir()
                own = [f"_zombiemode_gauntlet_{slug}", f"_zombiemode_spawner_bz_{slug}", f"_zombiemode_powerups_bz_{slug}", m]
                for stem in own + ["_zombiemode_gauntlet_other"]:
                    (maps_dir / f"{stem}.gsc").write_text(caller)
                build_mod.stage_world_state_scripts(m, Path(tmp), Path("steam"), Path("tools"))
                for stem in own:
                    self.assertEqual((maps_dir / f"{stem}.gsc").read_text().count(f"maps\\{module}::"), 2, stem)
                self.assertEqual((maps_dir / "_zombiemode_gauntlet_other.gsc").read_text(), caller)
                self.assertIn("gauntlet_world_replay", (maps_dir / f"{module}.gsc").read_text())
                self.assertEqual((maps_dir / "nazi_zombie_sumpf_blockers.gsc").exists(), slug == "sumpf")
                first = "maps/_zombiemode_blockers_new.gsc" if slug == "factory" else "maps/_zombiemode_blockers.gsc"
                self.assertEqual(asked[0], first)

    def test_hooked_blockers_are_listed_in_the_staged_manifest(self) -> None:
        csv = build_mod.generate_staged_mod_csv(
            "rawfile,maps/_gauntlet_log.gsc\n",
            ["maps/_zombiemode_blockers_gauntlet_sumpf.gsc", "maps/nazi_zombie_sumpf_blockers.gsc"],
        )
        self.assertIn("rawfile,maps/_zombiemode_blockers_gauntlet_sumpf.gsc", csv)
        self.assertIn("rawfile,maps/nazi_zombie_sumpf_blockers.gsc", csv)

    def test_module_is_in_mod_csv(self) -> None:
        self.assertIn("rawfile,maps/_gauntlet_world.gsc", (MOD_ROOT / "mod.csv").read_text())


class TestCapture(unittest.TestCase):
    def setUp(self) -> None:
        self.sim = WorldSim("nazi_zombie_asylum")
        self.door = self.sim.blocker("zombie_door", 1009, 492, "auto50", flag="north_door1")
        self.twin = self.sim.blocker("zombie_door", 1012, 484, "auto50", flag="north_door1")

    def buy(self, ent: FakeEntity) -> None:
        """A real purchase. The simulator's waittill is a no-op, so bind ``who`` as the engine would."""
        kind = ent.get_field("targetname")
        source = DOUBLE_DOOR_BLOCKERS if kind == "zombie_double_door" else OLD_BLOCKERS
        bought = patch(source).replace('self waittill( "trigger", who );', "who = level.test_who;")
        self.sim.player.use_pressed = True
        self.sim.rt.level.set_field("test_who", self.sim.player)
        self.sim.rt.load_source_module("maps/test_buy", bought)
        self.sim.rt.call_on(ent, "maps/test_buy", WorldSim.THINK[kind])

    def test_a_purchase_charges_and_records_the_bought_trigger(self) -> None:
        self.sim.call("world_stage_init", "nazi_zombie_asylum")
        self.buy(self.door)
        self.assertEqual(self.sim.charges, [750])
        self.assertEqual(self.sim.player.get_field("score"), 4321 - 750)
        self.assertIn("purchase", self.sim.sounds)
        self.assertEqual(self.sim.dvars.get(DVAR), "asylum:0:1009/492")
        self.assertEqual(self.sim.events("WORLD_STATE_CAPTURE"),
                         ["GAUNTLET_EVENT|WORLD_STATE_CAPTURE|map=nazi_zombie_asylum;kind=zombie_door;key=1009/492"])

    def test_shi_no_numa_double_doors_are_recorded(self) -> None:
        sim = self.sim = WorldSim("nazi_zombie_sumpf")
        door = sim.blocker("zombie_double_door", 9533, 260, "sw_blocker", flag="sw_magic_box", cost=1000)
        sim.call("world_stage_init", "nazi_zombie_sumpf")
        self.buy(door)
        self.assertEqual(sim.dvars.get(DVAR), "sumpf:0:9533/260")
        self.assertEqual(sim.charges, [1000])

    def test_classic_and_single_map_enhanced_record_nothing(self) -> None:
        # No world_stage_init: the hooked stock script sees no level function pointer.
        self.sim.dvars.set("gauntlet_active", "0")
        self.buy(self.door)
        self.assertEqual(self.sim.charges, [750])
        self.assertIn("purchase", self.sim.sounds)
        self.assertEqual(self.sim.dvars.get(DVAR), "")
        self.assertEqual(self.sim.rt.emitted_events, [])

    def test_nothing_is_recorded_once_the_run_is_over(self) -> None:
        self.sim.call("world_stage_init", "nazi_zombie_asylum")
        self.sim.rt.call(WIPE, "clear_all_run_dvars")
        self.buy(self.door)
        self.sim.call("world_record_power", "nazi_zombie_asylum")
        self.assertEqual(self.sim.dvars.get(DVAR), "")

    def test_power_capture_waits_for_the_map_flag(self) -> None:
        for m, flag in (("nazi_zombie_asylum", "electric_switch_used"), ("nazi_zombie_factory", "electricity_on")):
            self.assertEqual(self.sim.call("world_power_flag", m), flag)
        for m in ("nazi_zombie_prototype", "nazi_zombie_sumpf"):
            self.assertEqual(self.sim.call("world_power_flag", m), "")
        self.sim.call("world_stage_init", "nazi_zombie_asylum")
        self.assertIn("world_watch_power", self.sim.threads())

    def test_power_record(self) -> None:
        self.sim.call("world_record_power", "nazi_zombie_asylum")
        self.assertEqual(self.sim.dvars.get(DVAR), "asylum:1:")
        self.assertEqual(self.sim.events("WORLD_STATE_CAPTURE"),
                         ["GAUNTLET_EVENT|WORLD_STATE_CAPTURE|map=nazi_zombie_asylum;kind=power;key=power"])


class TestReplay(unittest.TestCase):
    def replay(self, sim: WorldSim) -> None:
        sim.call("world_run_replay", sim.map_name)

    def test_first_visit_starts_no_replay(self) -> None:
        sim = WorldSim("nazi_zombie_factory")
        sim.dvars.set(DVAR, "asylum:1:1009/492")
        sim.call("world_stage_init", "nazi_zombie_factory")
        self.assertFalse(sim.rt.level.get_field("gauntlet_world_replaying"))
        self.assertFalse(any("world_run_replay" in t for t in sim.threads()))

    def test_revisit_threads_the_replay_and_holds_the_stage(self) -> None:
        sim = WorldSim("nazi_zombie_factory")
        sim.dvars.set(DVAR, "factory:0:359/304")
        sim.call("world_stage_init", "nazi_zombie_factory")
        self.assertTrue(sim.rt.level.get_field("gauntlet_world_replaying"))
        self.assertTrue(any("world_run_replay" in t for t in sim.threads()))
        sim.blocker("zombie_door", 359, 304, "outside_east_door")
        self.replay(sim)
        self.assertFalse(sim.rt.level.get_field("gauntlet_world_replaying"))

    def test_replay_opens_saved_blockers_free_and_silent_through_the_stock_routine(self) -> None:
        sim = WorldSim("nazi_zombie_asylum")
        door = sim.blocker("zombie_door", 1009, 492, "auto50", flag="north_door1")
        twin = sim.blocker("zombie_door", 1012, 484, "auto50", flag="north_door1")
        closed = sim.blocker("zombie_door", 1257, 349, "auto91")
        debris = sim.blocker("zombie_debris", 8, 636, "north_upstairs_blocker", flag="north_upstairs_blocker", cost=1000)
        sim.dvars.set(DVAR, "asylum:0:1009/492,8/636")
        sim.call("world_stage_init", "nazi_zombie_asylum")
        self.replay(sim)
        self.assertEqual(sim.opened, [door, debris])
        self.assertTrue(door.deleted and twin.deleted and debris.deleted)
        self.assertFalse(closed.deleted)
        self.assertEqual(sim.flags, ["north_door1", "north_upstairs_blocker"])
        self.assertEqual(sim.rt.level.get_field("enemy_spawns"), 1)  # the door's spawners, once
        self.assertEqual(sim.charges, [])
        self.assertEqual(sim.player.get_field("score"), 4321)
        self.assertEqual(sim.sounds, ["door_slide_open"])  # movement audio only: no purchase / no_purchase
        self.assertIn((sim.rt.level, "junk purchased"), sim.rt.notifies)
        self.assertEqual(sim.dvars.get(DVAR), "asylum:0:1009/492,8/636")  # replay re-records nothing
        self.assertEqual(sim.events("WORLD_STATE_REPLAY"),
                         ["GAUNTLET_EVENT|WORLD_STATE_REPLAY|map=nazi_zombie_asylum;saved=2;opened=2;missing=0;power=0"])

    def test_both_sides_of_one_door_replay_once(self) -> None:
        sim = WorldSim("nazi_zombie_asylum")
        sim.blocker("zombie_door", 1009, 492, "auto50", flag="north_door1")
        sim.blocker("zombie_door", 1012, 484, "auto50", flag="north_door1")
        sim.dvars.set(DVAR, "asylum:0:1009/492,1012/484")
        self.replay(sim)
        self.assertEqual(sim.flags, ["north_door1"])
        self.assertEqual(sim.rt.level.get_field("enemy_spawns"), 1)

    def test_factory_triggers_that_stay_after_opening_replay_once(self) -> None:
        sim = WorldSim("nazi_zombie_factory")
        a = sim.blocker("zombie_door", 359, 304, "outside_east_door", flag="enter_outside_east")
        b = sim.blocker("zombie_door", 356, 304, "outside_east_door", flag="enter_outside_east")
        sim.dvars.set(DVAR, "factory:0:359/304,356/304")
        self.replay(sim)
        self.assertEqual(sim.flags, ["enter_outside_east"])
        self.assertTrue(a.get_field("trigger_off") and b.get_field("trigger_off"))
        self.assertEqual(sim.sounds, ["door_slide_open"])  # no purchase, achievement, or bbprint

    def test_second_replay_in_one_stage_opens_nothing_again(self) -> None:
        sim = WorldSim("nazi_zombie_factory")
        sim.blocker("zombie_door", 359, 304, "outside_east_door", flag="enter_outside_east")
        sim.dvars.set(DVAR, "factory:0:359/304")
        self.replay(sim)
        self.replay(sim)
        self.assertEqual(sim.flags, ["enter_outside_east"])

    def test_nacht_debris_and_door_replay_without_power(self) -> None:
        sim = WorldSim("nazi_zombie_prototype")
        door = sim.blocker("zombie_door", 178, 574, "auto34", cost=1000)
        stairs = sim.blocker("zombie_debris", 167, 42, "upstairs_blocker", flag="balcony_blocker", cost=1000)
        other = sim.blocker("zombie_debris", 5, 1060, "upstairs_blocker2", flag="balcony_blocker", cost=1000)
        sim.dvars.set(DVAR, "prototype:1:167/42,178/574")  # a power flag on Nacht is ignored
        self.replay(sim)
        self.assertEqual(sim.opened, [stairs, door])
        self.assertFalse(other.deleted)
        self.assertEqual(sim.charges, [])

    def test_power_turns_on_through_the_stock_switch_after_the_doors(self) -> None:
        for m, switch, flag in (("nazi_zombie_asylum", "use_master_switch", "electric_switch_used"),
                                ("nazi_zombie_factory", "use_power_switch", "electricity_on")):
            with self.subTest(map=m):
                sim = WorldSim(m)
                door = sim.blocker("zombie_door", 10, 20, "some_door")
                elec = sim.blocker("zombie_door", 1010, 78, "elec", noteworthy="electric_door")
                sw = sim.power_switch(switch, flag)
                sim.dvars.set(DVAR, f"{m.removeprefix('nazi_zombie_')}:1:10/20")
                self.replay(sim)
                self.assertEqual(sim.opened, [door, sw])
                self.assertTrue(sim.flag_array.get_item(flag))
                # Electric doors open from the power flag; mark them so Der Riese stays silent.
                self.assertTrue(elec.get_field("gauntlet_world_replay"))
                self.assertEqual(sim.charges, [])
                self.assertIn(";opened=1;missing=0;power=1", sim.events("WORLD_STATE_REPLAY")[0])

    def test_power_already_on_is_not_triggered_again(self) -> None:
        sim = WorldSim("nazi_zombie_factory")
        sw = sim.power_switch("use_power_switch", "electricity_on")
        sim.flag_array.set_item("electricity_on", True)
        sim.dvars.set(DVAR, "factory:1:")
        self.replay(sim)
        self.assertNotIn(sw, sim.opened)

    def test_saved_electric_door_key_is_never_fired(self) -> None:
        sim = WorldSim("nazi_zombie_factory")
        elec = sim.blocker("zombie_door", 315, -234, "outside_south_east_door", noteworthy="electric_door")
        sim.dvars.set(DVAR, "factory:0:315/-234")
        self.replay(sim)
        self.assertNotIn(elec, sim.opened)

    def test_shi_no_numa_outer_doors_replay_before_huts_with_a_pause_between(self) -> None:
        sim = WorldSim("nazi_zombie_sumpf")
        outer = sim.blocker("zombie_double_door", 9533, 260, "sw_blocker", flag="sw_magic_box", cost=1000)
        hut = sim.blocker("zombie_double_door", 7968, -1043, "sw_hut_blocker", flag="southwest_building_unlocked")
        sim.dvars.set(DVAR, "sumpf:0:9533/260,7968/-1043")
        self.replay(sim)
        self.assertEqual(sim.opened, [outer, hut])
        self.assertEqual(sim.flags, ["sw_magic_box", "southwest_building_unlocked"])
        # The stock area threads arm 3 s after map init; the hut flag must land after they wait on it.
        triggers = [i for i, (kind, _) in enumerate(sim.actions) if kind == "trigger"]
        self.assertGreaterEqual(sum(w for k, w in sim.actions[: triggers[0]] if k == "wait"), 3.0)
        self.assertGreater(sum(w for k, w in sim.actions[triggers[0]: triggers[1]] if k == "wait"), 0.0)

    def test_missing_trigger_is_reported_and_skipped(self) -> None:
        sim = WorldSim("nazi_zombie_factory")
        sim.dvars.set(DVAR, "factory:0:1/2")
        self.replay(sim)
        self.assertEqual(sim.opened, [])
        self.assertIn(";saved=1;opened=0;missing=1;power=0", sim.events("WORLD_STATE_REPLAY")[0])

    def test_unhooked_blockers_never_receive_a_playerless_trigger(self) -> None:
        sim = WorldSim("nazi_zombie_factory")
        sim.blocker("zombie_door", 359, 304, "outside_east_door").set_field("gauntlet_world_hooked", UNDEFINED)
        sim.dvars.set(DVAR, "factory:0:359/304")
        self.replay(sim)
        self.assertEqual(sim.opened, [])
        self.assertEqual(sim.events("WORLD_STATE_SKIPPED"),
                         ["GAUNTLET_EVENT|WORLD_STATE_SKIPPED|map=nazi_zombie_factory;reason=blockers_unhooked"])
        self.assertFalse(sim.rt.level.get_field("gauntlet_world_replaying"))

    def test_map_that_never_gets_ready_skips_and_keeps_the_ledger(self) -> None:
        sim = WorldSim("nazi_zombie_factory")
        sim.rt.level.set_field("zones", UNDEFINED)
        sim.blocker("zombie_door", 359, 304, "outside_east_door")
        sim.dvars.set(DVAR, "factory:0:359/304")
        self.replay(sim)
        self.assertEqual(sim.opened, [])
        self.assertTrue(sim.events("WORLD_STATE_SKIPPED")[0].endswith("reason=map_not_ready"))
        self.assertEqual(sim.dvars.get(DVAR), "factory:0:359/304")

    def test_capture_then_replay_round_trip_across_a_revisit(self) -> None:
        dvars = FakeDvarStore()
        first = WorldSim("nazi_zombie_prototype", dvars)
        first.call("world_stage_init", "nazi_zombie_prototype")
        first.call("world_record_open", first.blocker("zombie_debris", 5, 1060, "upstairs_blocker2"))
        second = WorldSim("nazi_zombie_prototype", dvars)
        debris = second.blocker("zombie_debris", 5, 1060, "upstairs_blocker2", cost=1000)
        second.call("world_stage_init", "nazi_zombie_prototype")
        self.replay(second)
        self.assertTrue(debris.deleted)
        self.assertEqual(second.player.get_field("score"), 4321)


class TestModeWiring(unittest.TestCase):
    def setUp(self) -> None:
        self.mode = (MOD_ROOT / "maps" / "_gauntlet_mode.gsc").read_text(encoding="utf-8")

    def test_stage_init_starts_world_state_before_points_and_stage_ready_waits_for_it(self) -> None:
        init = self.mode[self.mode.index("on_stage_init()\n{"):self.mode.index("// Stock-accurate high-round init")]
        call = init.index("maps\\_gauntlet_world::world_stage_init( current_map );")
        self.assertLess(init.index("redirect_fresh_run_to_nacht"), call)
        self.assertLess(call, init.index("apply_connected_players_starting_points"))
        ready = self.mode[self.mode.index("on_stage_ready( state, stage_info )\n{"):self.mode.index("init_high_round_chalk_hud( start_round )\n{")]
        self.assertLess(ready.index("level.gauntlet_world_replaying"), ready.index("run_prep_phase"))

    def test_cross_file_reference_cost_is_two(self) -> None:
        ref = re.compile(r"maps\\[A-Za-z0-9_]+::[A-Za-z0-9_]+")
        world = (MOD_ROOT / "maps" / "_gauntlet_world.gsc").read_text(encoding="ascii")
        code = "\n".join(line.split("//", 1)[0] for line in world.splitlines())
        self.assertEqual(ref.findall(code), ["maps\\_gauntlet_log::emit"])
        self.assertEqual(self.mode.count("maps\\_gauntlet_world::"), 1)

    def test_module_is_plain_waw_gsc(self) -> None:
        source = (MOD_ROOT / "maps" / "_gauntlet_world.gsc").read_text(encoding="ascii")
        parse_source(source)
        self.assertNotIn("foreach", "\n".join(line.split("//", 1)[0] for line in source.splitlines()))


class TestLiveScenarioPlans(unittest.TestCase):
    """The rig scenarios may only name triggers that exist, and must stay off the pr tier until run live."""

    @classmethod
    def setUpClass(cls) -> None:
        from waw_harness import scenarios

        cls.registry = scenarios.discover()
        cls.ws = sys.modules["_world_state"]
        cls.fixture = json.loads(FIXTURE.read_text())

    def test_plans_name_real_triggers_and_leave_a_control_closed(self) -> None:
        kinds = {"door": "zombie_door", "debris": "zombie_debris", "ddoor": "zombie_double_door"}
        for short, plan in self.ws.PLANS.items():
            rows = [(e["targetname"], *e["origin"]) for e in self.fixture[plan.map_name]]
            with self.subTest(short):
                for target in plan.open:
                    self.assertIn((kinds[target.kind], *map(float, target.trigger)), rows)
                kind, x, y = plan.control
                self.assertIn((kinds[kind], float(x), float(y)), [r[:3] for r in rows])
                self.assertNotIn(plan.control, [self.ws.target_key(t) for t in plan.open])
                if plan.power_switch:
                    self.assertTrue(any(r[1:] == tuple(map(float, plan.power_switch)) for r in rows))
        self.assertEqual({s for s, p in self.ws.PLANS.items() if p.power_switch}, {"asylum", "factory"})

    def test_revisit_override_puts_cycle_2_stage_1_on_the_same_map(self) -> None:
        for short in self.ws.PLANS:
            spec = self.registry[f"world_state_revisit_{short}"].spec
            self.assertEqual(spec.tiers, ("nightly",))
            self.assertEqual(spec.launch_cmd, "+map")
            dvars = FakeDvarStore()
            for key, value in spec.dvars:
                dvars.set(key, value)
            rt = GscRuntime(MOD_ROOT, dvars)
            state = rt.call(STATE, "load_run_state")
            self.assertEqual((state.cycle, state.stage), (1, 4))
            self.assertTrue(state.active)
            self.assertEqual(rt.call(STATE, "get_stale_run_reset_reason", state, spec.map_name, False), "")
            nxt = rt.call(STATE, "advance_run_state", state, 1, 16)
            self.assertEqual((nxt.cycle, nxt.stage), (2, 1))
            self.assertEqual(nxt.cycle_order.split(",")[0], spec.map_name)

    def test_seeded_wipe_ledger_is_valid_for_der_riese(self) -> None:
        dvars = dict(self.registry["world_state_wipe_clears"].spec.dvars)
        sim = WorldSim("nazi_zombie_factory")
        sim.dvars.set(DVAR, dvars[DVAR])
        self.assertEqual(sim.keys("nazi_zombie_factory"), ["359/304", "-422/-1043"])
        self.assertTrue(sim.power("nazi_zombie_factory"))


if __name__ == "__main__":
    unittest.main()
