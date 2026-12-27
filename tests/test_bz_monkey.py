"""#398: Monkey Bombs on every Stock Map. Offline contracts for the port (maps\\_bz_monkey), its equipment
registration in maps\\_bz_box, the spawner lure hooks build_mod patches into Nacht, Verruckt and Shi No Numa,
and the assets box_weapons ships for it."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.gsc_runtime import GscArray, UNDEFINED
from tests.test_bz_box import (
    BOX_MOD, BZ_HOOKS_MOD, DER_RIESE, MAPS, MOD_ROOT, NACHT, SHI_NO, VERRUCKT, add_player, classic_dvars,
    enhanced_dvars, make_map,
)
from tests.test_bz_pap import PapFakeEntity, PapGscRuntime

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import box_weapons  # noqa: E402
import build_audit  # noqa: E402
import build_mod  # noqa: E402

MONKEY_MOD = "maps\\_bz_monkey"
MONKEY_PATH = MOD_ROOT / "maps" / "_bz_monkey.gsc"
MONKEY = "zombie_cymbal_monkey"
PORT_MAPS = (NACHT, VERRUCKT, SHI_NO)


def entity(name: str, origin, ent_num: int = 50) -> PapFakeEntity:
    ent = PapFakeEntity(name, ent_num=ent_num, is_player=False)
    ent.set_field("origin", GscArray(list(origin)))
    return ent


class TestMonkeyTables(unittest.TestCase):
    def test_the_three_maps_without_monkeys_import_them_and_der_riese_does_not(self) -> None:
        self.assertEqual(box_weapons.MONKEY_PORT_MAPS, PORT_MAPS)
        runtime = PapGscRuntime(MOD_ROOT, enhanced_dvars())
        for map_name in MAPS:
            with self.subTest(map_name):
                expected = [MONKEY] if map_name in PORT_MAPS else []
                self.assertEqual(box_weapons.equipment_imports(map_name), expected)
                self.assertEqual(runtime.call(BOX_MOD, "bz_box_equipment_rows", map_name).to_list(), expected)

    def test_the_monkey_is_equipment_and_never_a_box_import(self) -> None:
        self.assertNotIn(MONKEY, box_weapons.all_import_weapons())
        self.assertIn(MONKEY, box_weapons.linked_weapons())

    def test_the_song_is_the_only_loaded_sound_and_no_wma_variant_streams(self) -> None:
        # Worked example from the stock alias files: the song's three wavs are WMA, so it stays loaded
        # (3 'loaded_sound' slots on every map); the WMA variants of the groans and raise vox are dropped.
        self.assertEqual(box_weapons.MONKEY_LOADED_SOUND_ALIASES, ("monkey_song",))
        header = "name,file,type,loadspec,secondaryaliasname\n"
        rows = "".join(f"{a},SFX\\{a}.wav,,,\n" for a in box_weapons.MONKEY_SOUND_ALIASES if a != "zombie_groan_monkey")
        rows += "zombie_groan_monkey,voiceovers\\zombie\\monkey\\groan\\groan_01.wav,,,\n"
        rows += "zombie_groan_monkey,voiceovers\\zombie\\monkey\\groan\\groan_02.wav,,,\n"
        rows = rows.replace("monkey_throw,SFX\\monkey_throw.wav,,,", "monkey_throw,SFX\\monkey_throw.wav,,,monkey_throw_vox")
        rows = rows.replace("monkey_throw_vox,SFX\\monkey_throw_vox.wav,,,", "monkey_throw_vox,SFX\\monkey_throw_vox.wav,,,gear_player")
        out = box_weapons.build_monkey_sound_alias_csv({"dlc_share.csv": header + rows})
        self.assertIn("monkey_song,SFX\\monkey_song.wav,,all_sp,", out)
        self.assertIn("monk_cymb_1,SFX\\monk_cymb_1.wav,streamed,all_sp,", out)
        self.assertIn("groan_01.wav", out)
        self.assertNotIn("groan_02.wav", out)  # WMA: dropped, the alias keeps its other variants
        self.assertIn(",gear_player", out)  # every map's own zones carry the character foley
        self.assertEqual(box_weapons.sound_alias_files(out, streamed=False), ["SFX/monkey_song.wav"])
        self.assertEqual(
            len(box_weapons.sound_alias_files(out)), len(box_weapons.MONKEY_SOUND_ALIASES) - 1
        )

    def test_the_bounce_sound_resolves_to_its_surface_variants(self) -> None:
        text = "WEAPONFILE\\bounceSound\\monkey_land\\fireSound\\monkey_throw"
        self.assertEqual(box_weapons.weapon_runtime_sounds(text), {"monkey_land_default", "monkey_throw"})
        self.assertIn("monkey_land_default", box_weapons.MONKEY_SOUND_ALIASES)

    def test_the_monkey_animtree_is_der_rieses(self) -> None:
        self.assertEqual(box_weapons.MONKEY_ANIMTREE_TEXT, "o_monkey_bomb")
        self.assertIn('#using_animtree( "zombie_cymbal_monkey" );', MONKEY_PATH.read_text(encoding="latin1"))
        self.assertIn("%o_monkey_bomb", MONKEY_PATH.read_text(encoding="latin1"))


class TestMonkeyClosureAudit(unittest.TestCase):
    def test_every_port_map_resolves_the_monkey_and_an_unstaged_alias_fails_there_only(self) -> None:
        inventory = build_audit.load_stock_inventory()
        refs = inventory["box_weapon_refs"]
        self.assertIn(MONKEY, refs)
        mod_assets = build_audit.mod_csv_assets(build_audit.parse_mod_csv("\n".join(box_weapons.mod_csv_lines())))
        staged = {*box_weapons.BOX_SOUND_ALIASES, *box_weapons.MONKEY_SOUND_ALIASES}
        passed = build_audit.audit_box_weapon_closure(refs, mod_assets, inventory, mod_sound_aliases=staged)
        self.assertEqual(passed["status"], "pass", passed["missing"][:5])
        failed = build_audit.audit_box_weapon_closure(
            refs, mod_assets, inventory, mod_sound_aliases=staged - {"monk_cymb_1"}
        )
        self.assertEqual({(m["map"], m["weapon"], m["name"]) for m in failed["missing"]},
                         {(m, MONKEY, "monk_cymb_1") for m in PORT_MAPS})
        # The detonator sounds the throw never plays are not required.
        self.assertFalse(set(box_weapons.MONKEY_UNPLAYED_SOUNDS) & set(refs[MONKEY]["sound"]))


class TestMonkeyRegistration(unittest.TestCase):
    def test_enhanced_precaches_and_registers_the_monkey_out_of_the_box(self) -> None:
        for map_name in MAPS:
            with self.subTest(map_name):
                runtime = make_map(map_name, enhanced_dvars(), init=False)
                runtime.call(BZ_HOOKS_MOD, "bz_pre_init")
                self.assertEqual(MONKEY in runtime.precached_items, map_name in PORT_MAPS)
                runtime.call(BZ_HOOKS_MOD, "bz_init")
                entry = runtime.level.get_field("zombie_weapons").get_item(MONKEY)
                if map_name not in PORT_MAPS:
                    continue  # Der Riese's own include_weapon() registers its monkey
                self.assertIsNot(entry, UNDEFINED)
                self.assertFalse(entry.get_field("is_in_box"))
                self.assertIs(runtime.level.get_field("zombie_include_weapons").get_item(MONKEY), UNDEFINED)
                self.assertFalse(runtime.call(BOX_MOD, "bz_box_is_candidate", MONKEY))

    def test_classic_never_precaches_or_registers_it(self) -> None:
        runtime = make_map(NACHT, classic_dvars(), init=False)
        runtime.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.assertNotIn(MONKEY, runtime.precached_items)
        self.assertFalse(runtime.call(BOX_MOD, "bz_box_register_imports"))
        self.assertIs(runtime.level.get_field("zombie_weapons").get_item(MONKEY), UNDEFINED)


class TestMonkeyModule(unittest.TestCase):
    def runtime(self, map_name: str = NACHT) -> PapGscRuntime:
        runtime = make_map(map_name, enhanced_dvars())
        runtime.legacy_noop_async = True
        return runtime

    def test_the_module_has_no_cross_file_references_or_includes(self) -> None:
        code = "\n".join(line.split("//", 1)[0] for line in MONKEY_PATH.read_text(encoding="latin1").splitlines())
        self.assertEqual(re.findall(r"maps\\[A-Za-z0-9_]+::", code), [])
        self.assertNotIn("#include", code)

    def test_init_sets_the_pointers_once_and_loads_no_fx(self) -> None:
        runtime = self.runtime()
        effects = runtime.level.get_field("_effect")
        runtime.call(MONKEY_MOD, "bz_monkey_init")
        self.assertIn("weapon_zombie_monkey_bomb", runtime.precached_models)
        # The glow is Der Riese-only: mod.ff has no FX slot for it (Der Riese overflowed live).
        self.assertIs(runtime.level.get_field("_effect"), effects)
        self.assertNotIn("LoadFX", MONKEY_PATH.read_text(encoding="latin1"))
        self.assertEqual(box_weapons.MONKEY_FX, ())
        for field in ("gauntlet_give_monkeys_fn", "bz_monkey_poi_fn", "bz_monkey_invalidate_fn"):
            self.assertIsNot(runtime.level.get_field(field), UNDEFINED, field)
        runtime.call(MONKEY_MOD, "bz_monkey_init")
        self.assertEqual(runtime.precached_models.count("weapon_zombie_monkey_bomb"), 1)

    def test_give_hands_out_the_weapon_and_starts_the_throw_watcher(self) -> None:
        runtime = self.runtime()
        player = add_player(runtime)
        runtime.call_on(player, MONKEY_MOD, "bz_monkey_give")
        self.assertIn(MONKEY, player.weapons)
        self.assertTrue([1 for who, name, _a in runtime.thread_intents if who is player and "bz_monkey_watch" in name])

    def poi(self, runtime, origin=(0, 0, 0)):
        grenade = entity("grenade", origin, ent_num=70)
        runtime.call_on(grenade, MONKEY_MOD, "bz_monkey_create_poi", 1536, 96, 10000)
        runtime.world_entities[("script_noteworthy", "zombie_poi")] = [grenade]
        return grenade

    def test_a_monkey_in_the_air_draws_zombies_under_it(self) -> None:
        runtime = self.runtime()
        grenade = self.poi(runtime, (100, 0, 50))
        zombie = entity("zombie", (600, 0, 0))
        goal = runtime.call_on(zombie, MONKEY_MOD, "bz_monkey_get_poi", zombie.get_field("origin"))
        # Stock groundpos( origin + (0,0,100) ): the simulator's ground is 64 below the trace start.
        self.assertEqual([float(c) for c in goal.get_item(0).to_list()], [100.0, 0.0, 86.0])
        self.assertIs(goal.get_item(1), zombie)

    def test_out_of_range_or_inactive_monkeys_draw_nothing(self) -> None:
        runtime = self.runtime()
        grenade = self.poi(runtime)
        far = entity("zombie", (1600, 0, 0))
        self.assertIs(runtime.call_on(far, MONKEY_MOD, "bz_monkey_get_poi", far.get_field("origin")), UNDEFINED)
        near = entity("zombie", (400, 0, 0), ent_num=51)
        grenade.set_field("poi_active", False)
        self.assertIs(runtime.call_on(near, MONKEY_MOD, "bz_monkey_get_poi", near.get_field("origin")), UNDEFINED)

    def test_a_landed_monkey_hands_each_zombie_its_own_spot_in_the_rings(self) -> None:
        runtime = self.runtime()
        grenade = self.poi(runtime)
        runtime.call_on(grenade, MONKEY_MOD, "bz_monkey_create_attractor_positions", 4, 45)
        self.assertIs(grenade.get_field("attract_to_origin"), False)
        positions = grenade.get_field("attractor_positions").to_list()
        # Four rings, 45 u apart; the closest holds int( 2 * 3.14 * 45 / 45 ) = 6 spots, 45 u out.
        self.assertEqual(len(positions), 96)
        self.assertEqual(grenade.get_field("last_index").to_list()[-1], 95)
        self.assertTrue(all(p.get_item(1) is grenade for p in positions))
        first_ring = positions[:6]
        for p in first_ring:
            x, y, _z = (float(c) for c in p.get_item(0).to_list())
            self.assertAlmostEqual((x * x + y * y) ** 0.5, 45.0, places=3)
        first = entity("zombie", (300, 0, 0), ent_num=51)
        second = entity("zombie", (-300, 0, 0), ent_num=52)
        a = runtime.call_on(first, MONKEY_MOD, "bz_monkey_get_poi", first.get_field("origin"))
        b = runtime.call_on(second, MONKEY_MOD, "bz_monkey_get_poi", second.get_field("origin"))
        self.assertIs(a.get_item(1), grenade)
        self.assertIsNot(a, b)
        # The closest ring first, the spot nearest each zombie.
        self.assertGreater(float(a.get_item(0).get_item(0)), 0)
        self.assertLess(float(b.get_item(0).get_item(0)), 0)
        self.assertIs(runtime.call_on(first, MONKEY_MOD, "bz_monkey_get_poi", first.get_field("origin")), a)
        self.assertEqual(grenade.get_field("attractor_array").to_list(), [first, second])
        # A spot the zombie cannot reach is dropped and it gets the next one.
        c = runtime.call_on(grenade, MONKEY_MOD, "bz_monkey_invalidate_attractor_pos", a, first)
        self.assertIsNot(c, a)
        self.assertIs(c.get_item(1), grenade)
        self.assertNotIn(a, grenade.get_field("attractor_positions").to_list())

    def test_a_single_reachable_spot_can_be_claimed(self) -> None:
        runtime = self.runtime()
        grenade = self.poi(runtime)
        grenade.set_field("attract_to_origin", False)
        spot = GscArray([GscArray([0, 45, 0]), grenade])
        grenade.set_field("attractor_positions", GscArray([spot]))
        grenade.set_field("last_index", GscArray([-1, 0, 0, 0]))
        zombie = entity("zombie", (120, 0, 0))
        self.assertIs(runtime.call_on(zombie, MONKEY_MOD, "bz_monkey_get_poi", zombie.get_field("origin")), spot)

    def test_death_releases_both_monkeys_and_a_new_zombie_fills_the_inner_gap(self) -> None:
        runtime = self.runtime()
        bombs = [self.poi(runtime), self.poi(runtime, (100, 0, 0))]
        zombies = [entity("zombie", (200, i, 0), ent_num=50 + i) for i in range(7)]
        for bomb in bombs:
            runtime.call_on(bomb, MONKEY_MOD, "bz_monkey_create_attractor_positions", 4, 45)
            for zombie in zombies:
                runtime.call_on(zombie, MONKEY_MOD, "bz_monkey_add_poi_attractor", bomb)
        watchers = [args for who, name, args in runtime.thread_intents
                    if who is zombies[0] and name.endswith("bz_monkey_update_poi_on_death")]
        self.assertEqual(watchers, [[bombs[0]], [bombs[1]]])
        runtime.notifies.clear()
        for args in watchers:
            runtime.call_on(zombies[0], MONKEY_MOD, "bz_monkey_update_poi_on_death", *args)
            # WaW immediately stops every watcher with a matching endon on this zombie.
            self.assertNotIn((zombies[0], "kill_poi"), runtime.notifies)
        for bomb in bombs:
            self.assertEqual(bomb.get_field("attractor_array").to_list(), zombies[1:])
            self.assertEqual(bomb.get_field("claimed_attractor_positions").size, 6)
            replacement = entity("replacement", (300, 0, 0), ent_num=60)
            goal = runtime.call_on(replacement, MONKEY_MOD, "bz_monkey_add_poi_attractor", bomb)
            inner = bomb.get_field("attractor_positions").to_list()[:6]
            self.assertIn(goal, inner)
            self.assertEqual(set(bomb.get_field("claimed_attractor_positions").to_list()[:5] + [goal]), set(inner))

    def test_throw_watcher_rearms_while_the_first_monkey_is_still_bouncing(self) -> None:
        runtime = self.runtime()
        player = add_player(runtime)
        bombs = [entity("grenade", (0, 0, 40), ent_num=n) for n in (70, 71)]
        pending = iter(bombs)
        original = runtime._exec_method

        def engine(receiver, method, args, line):
            if method in ("linkto", "unlink", "resetmissiledetonationtime"):
                return UNDEFINED
            return original(receiver, method, args, line)

        class Waiting(Exception):
            pass

        def throw(receiver, method, args):
            if method == "waittill":
                self.assertEqual((receiver, args[0]), (player, "grenade_fire"))
                bomb = next(pending, None)
                if bomb is None:
                    raise Waiting
                return bomb, MONKEY
            if method == "wait":
                self.fail("the player listener is blocked waiting for a grenade to land")

        runtime.async_driver = throw
        with patch.object(runtime, "_exec_method", side_effect=engine):
            with self.assertRaises(Waiting):
                runtime.call_on(player, MONKEY_MOD, "bz_monkey_watch")
            # Replacing the listener cannot strand either linked model.
            runtime.call_on(player, MONKEY_MOD, "bz_monkey_end_watch")
            runtime.async_driver = None
            for who, name, args in list(runtime.thread_intents):
                if name == "bz_monkey_land":
                    runtime.call_on(who, MONKEY_MOD, name, *args)
        sounds = [who for who, name, _ in runtime.thread_intents if name == "bz_monkey_do_sound"]
        self.assertEqual(sounds, bombs)
        cleanups = [args[0] for _, name, args in runtime.thread_intents if name == "bz_monkey_cleanup"]
        self.assertEqual(cleanups, bombs)

    def test_overlapping_monkeys_stop_only_their_own_groans(self) -> None:
        runtime = self.runtime()
        zombie = entity("zombie", (100, 0, 0))
        bombs = [self.poi(runtime), entity("grenade", (50, 0, 0), ent_num=71)]
        guards = set()

        class Paused(Exception):
            pass

        def step(receiver, method, args):
            if method == "endon":
                guards.add((receiver, args[0]))
            if method == "wait":
                raise Paused

        runtime.async_driver = step
        for bomb in bombs:
            bomb.set_field("attractor_array", GscArray([zombie]))
            with self.assertRaises(Paused):
                runtime.call_on(bomb, MONKEY_MOD, "bz_monkey_monitor_groans")
        workers = [(name, args) for who, name, args in runtime.thread_intents if who is zombie]
        self.assertEqual(len(workers), 2)
        subscriptions = []
        for name, args in workers:
            guards.clear()
            # Pause on the first PlaySound, before the random delay.
            with patch.object(runtime, "_exec_method", side_effect=Paused), self.assertRaises(Paused):
                runtime.call_on(zombie, MONKEY_MOD, name, *args)
            subscriptions.append(guards.copy())

        runtime.async_driver = None
        runtime.notifies.clear()
        runtime.call_on(bombs[0], MONKEY_MOD, "bz_monkey_do_sound", UNDEFINED, UNDEFINED)
        self.assertTrue(subscriptions[0].intersection(runtime.notifies))
        self.assertFalse(subscriptions[1].intersection(runtime.notifies))
        for bomb, events in zip(bombs, subscriptions):
            self.assertIn((bomb, "death"), events, "early detonation must also end the groans")
            self.assertIn((zombie, "death"), events)

    def test_a_monkey_stops_drawing_at_its_attractor_cap(self) -> None:
        runtime = self.runtime()
        grenade = self.poi(runtime)
        grenade.set_field("num_poi_attracts", 1)
        grenade.set_field("attractor_array", GscArray([entity("zombie", (10, 0, 0), ent_num=60)]))
        other = entity("zombie", (20, 0, 0), ent_num=61)
        self.assertFalse(runtime.call_on(grenade, MONKEY_MOD, "bz_monkey_can_attract", other))


# The three functions the lure edits, as Nacht's and Shi No Numa's stock spawners write them (trimmed).
NACHT_SPAWNER = """find_flesh()
{
\tself endon( "death" );
\twhile( 1 )
\t{
\t\tplayers = get_players();
\t\tplayer = get_closest_valid_player( self.origin, self.ignore_player );
\t\tif( !IsDefined( player ) )
\t\t{
\t\t\twait( 1 );
\t\t\tcontinue;
\t\t}
\t\tself.ignore_player = undefined;
\t\tself.favoriteenemy = player;
\t\tself thread zombie_pathing();
\t}
}

zombie_pathing()
{
\tself endon( "death" );
\tself endon( "zombie_acquire_enemy" );
\tlevel endon( "intermission" );

\tself notify( "stop_acquire_acquire_enemy" );
\tself endon( "stop_acquire_acquire_enemy" );

\tif( IsDefined( self.favoriteenemy ) )
\t{
\t\tself thread zombie_follow_enemy();
\t}
}

zombie_follow_enemy()
{
\tself endon( "death" );
\twhile( 1 )
\t{
\t\tif( IsDefined( self.favoriteenemy ) )
\t\t{
\t\t\tself SetGoalPos( self.favoriteenemy.origin );
\t\t}

\t\twait( 0.1 );
\t}
}
"""


class TestMonkeySpawnerHooks(unittest.TestCase):
    def patched(self) -> str:
        return build_mod.inject_monkey_poi_spawner_hooks(NACHT_SPAWNER.replace("\n", "\r\n"), NACHT)

    def body(self, text: str, name: str) -> str:
        text = text.replace("\r\n", "\n")
        start = text.index(f"\n{name}()") if not text.startswith(name) else 0
        return text[start: text.index("\n}\n", start + 2)]

    def test_find_flesh_asks_for_a_lure_first_and_keeps_it_when_no_player_is_valid(self) -> None:
        body = self.body(self.patched(), "find_flesh")
        self.assertLess(body.index("[[ level.bz_monkey_poi_fn ]]( self.origin )"), body.index("players = get_players();"))
        self.assertIn("if( !IsDefined( player ) && !IsDefined( zombie_poi ) )", body)
        self.assertLess(body.index("self.enemyoverride = zombie_poi;"), body.index("self.favoriteenemy = player;"))

    def test_pathing_hands_an_unreachable_spot_back_before_any_breadcrumb(self) -> None:
        body = self.body(self.patched(), "zombie_pathing")
        lure = body.index("if ( IsDefined( self.enemyoverride ) && IsDefined( self.enemyoverride[1] ) )")
        self.assertGreater(lure, body.index('self endon( "stop_acquire_acquire_enemy" );'))
        self.assertLess(lure, body.index("if( IsDefined( self.favoriteenemy ) )"))
        self.assertIn("[[ level.bz_monkey_invalidate_fn ]]( self.enemyoverride, self )", body)

    def test_follow_walks_to_the_lure_and_gives_players_back_after(self) -> None:
        body = self.body(self.patched(), "zombie_follow_enemy")
        self.assertIn("self SetGoalPos( self.enemyoverride[0] );", body)
        self.assertIn("self.ignoreall = true;", body)
        self.assertIn("else if( IsDefined( self.favoriteenemy ) )", body)
        # ignoreall is only given back to a zombie the lure took it from: stock never sets it here.
        restore = body.index("self.ignoreall = false;")
        self.assertGreater(restore, body.index("if ( !bz_lured && IsDefined( self.bz_monkey_lured ) )"))

    def test_without_the_pointers_the_patched_spawner_is_stock(self) -> None:
        patched = self.patched()
        self.assertEqual(patched.count("level.bz_monkey_poi_fn"), 2)  # one IsDefined guard, one call
        self.assertIn("\r\n", patched)
        self.assertNotIn("maps\\_bz_monkey::", patched)

    def test_stock_drift_and_a_second_pass_fail_the_build(self) -> None:
        with self.assertRaisesRegex(ValueError, "no-player check"):
            build_mod.inject_monkey_poi_spawner_hooks(NACHT_SPAWNER.replace("if( !IsDefined( player ) )", "if( 1 )"), NACHT)
        with self.assertRaisesRegex(ValueError, "already carries"):
            build_mod.inject_monkey_poi_spawner_hooks(self.patched(), NACHT)
        with self.assertRaisesRegex(ValueError, "zombie_follow_enemy"):
            build_mod.inject_monkey_poi_spawner_hooks(NACHT_SPAWNER.split("zombie_follow_enemy()\n")[0], NACHT)

    def test_der_riese_keeps_its_own_lure(self) -> None:
        self.assertNotIn(DER_RIESE, box_weapons.MONKEY_PORT_MAPS)
        self.assertNotIn(DER_RIESE, build_mod.BZ_LATE_INIT_MAP_REFS)
        for map_name in PORT_MAPS:
            self.assertEqual(build_mod.BZ_LATE_INIT_MAP_REFS[map_name], ("maps\\_bz_monkey::bz_monkey_init();",))


if __name__ == "__main__":
    unittest.main()
