"""Kino gameplay through the offline GSC simulator, with only UGX guns in the map registry."""
import math
import unittest
from pathlib import Path

from tests.gsc_runtime import FakeDvarStore, GscArray, GscStruct, UNDEFINED
from tests.waw_sim.domains.pap import PapFakeEntity, PapGscRuntime

MOD = Path(__file__).resolve().parents[1] / "mod"
KINO = "kinodertoten"
HOOKS = r"maps\_bz_hooks"
STATIONS = r"maps\_bz_stations"
COMPANIONS = r"maps\_bz_companions"
ROGUE = r"maps\_gauntlet_roguelite"
PAP = r"maps\_bz_pap"
PERKS = r"maps\_bz_perks"
BRIDGE = r"maps\_bz_gauntlet_bridge"


class KinoLogChecks(unittest.TestCase):
    def test_short_route_checks_survival_and_deferred_boons(self):
        from tests.scenarios._kino import check_stage_rules
        from tests.scenarios._kino_route import short_route

        seam = short_route((MOD / "profiles/release/maps/_bz_test_seam.gsc").read_text())
        self.assertIn("nazi_zombie_factory,kinodertoten,nazi_zombie_prototype", seam)
        with self.assertRaises(ValueError):
            short_route("")
        plain = """GAUNTLET_EVENT|DIRECTIVE|ids=none;pool=none
BZ_EVENT|STATION_SPAWN|station=perks
"""
        check_stage_rules(plain, 1, False, None)
        for extra in ("BOON|event=offer", "BOUNTY|event=roll", "DIRECTIVE_EFFECT|event=apply"):
            with self.assertRaises(ValueError):
                check_stage_rules(plain + "GAUNTLET_EVENT|" + extra, 1, False, None)

        kino = """GAUNTLET_EVENT|DIRECTIVE|ids=blitz
GAUNTLET_EVENT|BOUNTY|event=roll
GAUNTLET_EVENT|BOON|event=offer;pending=1;offer=0HAE
GAUNTLET_EVENT|BOON|event=earned;pending=2;offer=0HAE
"""
        cards = check_stage_rules(kino, 1, True, None)
        nacht = kino.replace("pending=1", "pending=2")
        check_stage_rules(nacht, 2, True, cards)
        for bad in (nacht.replace("HAE", "TAE"), nacht.replace("pending=2", "pending=1"),
                    nacht.replace("blitz", "none"), nacht.replace("roll", "expired")):
            with self.assertRaises(ValueError):
                check_stage_rules(bad, 2, True, cards)

    def test_rejects_partial_rewards_duplicate_payment_and_ugx_errors(self):
        from tests.scenarios._kino import check_blackout_bounty

        log = """BZ_EVENT|BZ_INIT|map=kinodertoten;perks=1;classes=1;elements=1;pap=1;companions=1
BZ_EVENT|BUILD_PARITY_ACK|match=1
GAUNTLET_EVENT|STAGE_INIT|map=kinodertoten;stage=2;start_round=6
GAUNTLET_EVENT|DIRECTIVE|ids=blackout;pool=headhunter,blitz,bargain_bin,marked,blackout;map=kinodertoten
GAUNTLET_EVENT|DIRECTIVE_EFFECT|id=blackout;event=apply
BZ_EVENT|ROUND_START|round=6
GAUNTLET_EVENT|BOUNTY_PAID|slot=0;amount=1500
GAUNTLET_EVENT|BOUNTY_COMPLETE|id=untouchable;players=1;amount=1500;ammo=1
BZ_EVENT|ROUND_START|round=7
GAUNTLET_EVENT|DIRECTIVE_EFFECT|id=blackout;event=full_ammo;ordinal=2;cap=5
"""
        check_blackout_bounty(log)
        for bad in (log.replace("ammo=1", "ammo=0"), log.replace("cap=5", "cap=4"),
                    log.replace("round=7", "round=8"), log + "GAUNTLET_EVENT|BOUNTY_PAID|slot=0;amount=1500",
                    log + "script runtime error: maps/_zombiemode_perks.gsc"):
            with self.assertRaises(ValueError):
                check_blackout_bounty(bad)


class KinoGameplay(unittest.TestCase):
    def setUp(self):
        self.dvars = FakeDvarStore()
        self.gsc = PapGscRuntime(MOD, self.dvars)
        self.call = self.gsc.call
        self.gsc.level.set_field("script", KINO)
        self.registry = GscArray()
        self.gsc.level.set_field("zombie_weapons", self.registry)
        self.player = PapFakeEntity("Host")
        self.player.set_field("score", 20000)
        self.player.set_field("sessionstate", "playing")
        self.player.give_weapon("m9", make_current=True)
        self.gsc.weapon_max_ammo["m9"] = 60
        self.gsc.players.append(self.player)

    def boot(self, enabled=True):
        if enabled:
            for gate in ("bz", "bz_companions", "bz_perks", "bz_elements", "bz_pap"):
                self.dvars.set(gate + "_enabled", "1")
        self.call(HOOKS, "bz_pre_init")
        self.call(HOOKS, "bz_init")

    def test_lobby_stations(self):
        specs = self.call(STATIONS, "bz_stations_get_map_specs", KINO.upper()).to_list()
        self.assertEqual([
            (s.id, s.origin.to_list(), s.angles.to_list()) for s in specs
        ], [
            ("perks", [110, 320, 4096], [0, 180, 0]),
            ("class", [-110, 320, 4096], [0, 0, 0]),
            ("arsenal", [160, 22, 4096], [0, 270, 0]),
            ("pap", [-160, 22, 4096], [0, 270, 0]),
        ])
        for s in specs:
            self.assertFalse(s.is_fallback)
            self.assertFalse(s.paired_with_native_pap)
            self.assertEqual(s.menu_name, "bz_station_" + s.id)

    def test_roguelite_has_five_fixed_spots_and_three_distinct_rolls(self):
        spots = self.call(ROGUE, "roguelite_get_map_spots", KINO.upper())
        self.assertEqual([
            (s.id, s.zone, s.origin.to_list(), s.yaw) for s in spots.to_list()
        ], [
            ("k_lobby", "start_zone", [370, 0, 4096], 180),
            ("k_hall", "zone2", [1584, 1238, 3912], 90),
            ("k_dressing", "zone3", [1220, 1886, 3912], 90),
            ("k_stage", "zone4", [-60, 2666, 3944], 270),
            ("k_alley", "zone6", [-854, 1464, 4016], 180),
        ])
        self.assertTrue(all(s.fixed for s in spots.to_list()))
        # Closest use trigger or barricade at each floor in the A-Grand update.
        obstacles = [(554, -75), (1436, 1220), (1036, 1868), (169, 2637), (-692, 1696)]
        stations = self.call(STATIONS, "bz_stations_get_map_specs", KINO).to_list()
        for spot in spots.to_list():
            xy = spot.origin.to_list()[:2]
            self.assertGreater(min(math.dist(xy, p) for p in obstacles), 140)
            self.assertGreater(min(math.dist(xy, s.origin.to_list()[:2]) for s in stations), 128)
        picked = self.call(ROGUE, "roguelite_pick_spots", spots, 3).to_list()
        self.assertEqual(len({s.zone for s in picked}), 3)

    def test_kino_machine_power_follows_switch_not_open_zone_or_trap(self):
        flags = GscArray()
        self.gsc.level.set_field("flag", flags)
        for flag in ("enter_zone4", "enter_zone8", "teleporter_pad_link_1", "electric_switch_used"):
            flags.set_item(flag, True)
        self.assertFalse(self.call(ROGUE, "roguelite_machines_powered"))
        flags.set_item("electricity_on", True)
        self.assertTrue(self.call(ROGUE, "roguelite_machines_powered"))

    def test_kino_forced_pickup_keeps_ugx_counter_and_queue(self):
        from tests.waw_sim import BuiltinRegistry

        def sound(runtime, receiver, method, args, line):
            return (True, UNDEFINED) if method == "playloopsound" else (False, None)

        self.gsc.registries = (BuiltinRegistry(methods=sound), *self.gsc.registries)
        adapter = r"maps\createfx\kinodertoten_fx"
        spec = GscStruct()
        spec.set_field("model_name", "zombie_ammocan")
        spec.set_field("hint", "ammo")
        registry = GscArray()
        registry.set_item("full_ammo", spec)
        self.gsc.level.set_field("zombie_powerups", registry)
        self.gsc.level.set_field("powerup_drop_count", 5)
        self.gsc.level.set_field("zombie_powerup_index", 3)
        origin = GscArray([110, 320, 4096])
        self.assertIs(self.call(adapter, "kino_reward_drop", origin, "absent"), UNDEFINED)
        drop = self.call(adapter, "kino_reward_drop", origin, "full_ammo")
        self.assertEqual(drop.powerup_name, "full_ammo")
        self.assertEqual(drop.origin.to_list(), [110, 320, 4136])
        self.assertEqual(self.gsc.level.powerup_drop_count, 5)
        self.assertEqual(self.gsc.level.zombie_powerup_index, 3)
        self.assertEqual([name.split("::")[-1] for owner, name, _ in self.gsc._threads if owner is drop],
                         ["powerup_timeout", "powerup_wobble", "powerup_grab"])

    def test_kino_supplies_missing_map_entities_and_preserves_active_chest(self):
        pad, closed, open_box = GscStruct(), GscStruct(), GscStruct()
        pad.set_field("origin", GscArray([-362.7, 1951.6, 3976]))
        open_box.set_field("grab_weapon_hint", True)
        self.gsc.world_entities[("targetname", "kino_teleporter_fxspot")] = [pad]
        self.gsc.world_entities[("targetname", "treasure_chest_use")] = [closed, open_box]
        self.call(r"maps\createfx\kinodertoten_fx", "kino_prepare_entities")
        point, = self.gsc.spawned_entities
        self.assertEqual(point.get_field("targetname"), "kino_teleporter_zombiegoto")
        self.assertEqual(point.get_field("origin").to_list(), [-362.7, 1951.6, 3976])
        self.assertFalse(closed.grab_weapon_hint)
        self.assertTrue(open_box.grab_weapon_hint)
        self.gsc.world_entities[("targetname", "kino_teleporter_zombiegoto")] = [point]
        self.call(r"maps\createfx\kinodertoten_fx", "kino_prepare_entities")
        self.assertEqual(self.gsc.spawned_entities, [point])

    def test_kino_single_pap_tracks_pickups_without_starting_the_mover(self):
        self.gsc.level.set_field("flag", GscArray())
        self.gsc.level.set_field("vending_upgrade_trigger", GscArray([GscStruct()]))
        self.call(r"maps\createfx\kinodertoten_fx", "kino_prepare_round")
        self.assertIs(self.gsc.level.flag["dog_round"], False)
        self.gsc.level.flag.set_item("dog_round", True)
        self.assertEqual(self.gsc.level.ugx_current_pap_trig, 0)
        self.assertEqual(self.gsc.level.ugx_pap_uses, 0)
        self.assertGreater(self.gsc.level.ugx_pap_uses_before_move, 0)
        self.gsc.level.set_field("ugx_pap_uses", 3)
        self.call(r"maps\createfx\kinodertoten_fx", "kino_prepare_round")
        self.assertEqual(self.gsc.level.ugx_pap_uses, 3)
        self.assertIs(self.gsc.level.flag["dog_round"], True)

    def test_kino_spawn_keeps_live_ugx_powerup_timers(self):
        self.boot()
        self.call(HOOKS, "bz_on_player_spawned", self.player)
        timers = self.player.get_field("ugxm_powerup_time")
        timers.set_item("killshot", 10)
        self.call(HOOKS, "bz_on_player_spawned", self.player)
        self.assertEqual(self.player.get_field("ugxm_powerup_time")["killshot"], 10)

    def test_squad_follows_both_legs_through_the_image_room(self):
        from tests.test_bz_companions import _companions, _hire, _setup

        _, gsc, (owner,) = _setup(KINO)
        owner.set_pos(-360, 1948, 3976)
        # The simulator's default plane is z=0. Use the floor at each landing.
        gsc.bullet_trace_fn = lambda start, end: {
            "fraction": .333, "position": GscArray([start[0], start[1], owner.get_pos()[2]])
        }
        _hire(gsc, owner)
        companion, = _companions(gsc)
        transfer = (2520, 1918, 4228)
        for pos in (transfer, (32, 704, 4320), transfer, (-32, -144, 4105)):
            owner.set_pos(*pos)
            gsc.call(COMPANIONS, "bz_companions_sample_owner", owner)
            self.assertEqual(gsc.call(COMPANIONS, "bz_companions_tick_follow", companion, .1), "warp")
            self.assertLess(sum((a - b)**2 for a, b in zip(companion.get_pos(), pos)), 120**2)

    def test_ultimis_and_ugx_companion_tiers(self):
        self.boot()
        self.assertEqual(self.call(COMPANIONS, "bz_companions_get_character", KINO, 0).display_name, "Dempsey")
        for tier, (held, bullet) in enumerate([
            ("m14", "m14"), ("mp5", "mp5"), ("m249saw", "m249saw"), ("ray_gun", "m249saw")
        ]):
            spec = self.call(COMPANIONS, "bz_companions_get_tier", tier)
            self.assertEqual((spec.weapon, spec.fire_weapon), (held, bullet))
            self.assertIn(held, self.gsc.precached_items)
        self.assertIs(self.call(COMPANIONS, "bz_companions_get_tier", 4), UNDEFINED)
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.assertEqual(self.call(COMPANIONS, "bz_companions_get_tier", 0).weapon, "m1garand")

    def test_classic_leaves_ugx_alone(self):
        self.boot(enabled=False)
        self.assertEqual(self.gsc.precached_items, [])
        self.assertEqual(self.registry.size, 0)
        self.assertEqual(self.gsc.emitted_events, [])

    def test_registers_elemental_primaries_without_stock_imports(self):
        self.boot()
        for weapon in ("bz_acid_sprayer", "bz_cryo_cannon", "bz_multi_crossbow"):
            self.assertTrue(self.registry[weapon].is_in_box)
            for suffix in ("", "_pap1", "_pap2"):
                self.assertIn(weapon + suffix, self.gsc.precached_items)
        self.assertEqual(self.registry.size, 3)

    def test_m9_station_fallback_and_native_upgrade_require_registered_variant(self):
        self.registry.set_item("m9", GscStruct())
        self.registry["m9"].set_field("upgrade_name", "m9_upgraded")
        self.boot()
        self.assertTrue(self.call(HOOKS, "bz_on_menu_response", self.player, "bz_station_pap", "buy_pap:single_pap"))
        self.assertEqual(self.player.current_weapon, "m9")
        self.assertEqual(self.player.weapon_stock["m9"], 60)
        self.assertTrue(self.call(PAP, "bz_pap_is_scripted_single_pap", self.player, "m9"))
        self.assertEqual(self.player.get_field("score"), 15000)
        self.registry.set_item("m9_upgraded", GscStruct())
        self.assertEqual(self.call(PAP, "bz_pap_resolve_native_upgrade", "m9"), "m9_upgraded")
        self.gsc.level.set_field("script", "nazi_zombie_sumpf")
        self.assertEqual(self.call(PAP, "bz_pap_resolve_native_upgrade", "m9"), "")

    def test_stock_perks_and_lightweight_heavy_use_ugx_movement(self):
        self.player.give_perk("specialty_fastreload")
        self.call(STATIONS, "bz_stations_sync_stock_perks", self.player)
        self.assertTrue(self.player.get_field("bz_perks")["speed_cola"])
        for weapon, speed in (("m9", 1), ("m60", .9), ("m60_upgraded", 1), ("thunderg_upgraded", .75),
                              ("m249saw_upgraded", .9), ("ak47", .9), ("m14", 1)):
            self.assertEqual(self.call(PERKS, "bz_perks_get_weapon_move_scale", weapon), speed, weapon)
        self.gsc.level.set_field("script", "nazi_zombie_factory")
        self.assertEqual(self.call(PERKS, "bz_perks_get_weapon_move_scale", "m60"), 1)

    def test_registered_m9_native_swap_and_double_pap(self):
        for name in ("m9", "m9_upgraded"):
            self.registry.set_item(name, GscStruct())
        self.gsc.weapon_max_ammo["m9_upgraded"] = 60
        self.boot()
        for tier in ("single_pap", "double_pap"):
            self.assertTrue(self.call(HOOKS, "bz_on_menu_response", self.player, "bz_station_pap", "buy_pap:" + tier))
        self.assertEqual(self.player.weapons, {"m9_upgraded"})
        self.assertEqual(self.player.weapon_stock["m9_upgraded"], 90)
        self.assertEqual(self.player.get_field("score"), 10000)
        self.assertEqual(self.call(BRIDGE, "encode_weapons_record", self.player), "pc:2")

    def test_arriving_guns_require_ugx_registry_and_preserve_tiers(self):
        self.boot()
        # Even an upgraded stock spawn pistol must never force a Colt into Kino.
        self.assertEqual(self.call(BRIDGE, "restore_weapons_record", self.player, "pc:1,th:2").weapons, 0)
        self.assertEqual(self.player.given_weapons, ["m9"])
        for weapon in ("m9", "mp5", "mp5_upgraded"):
            self.registry.set_item(weapon, GscStruct())
        applied = self.call(BRIDGE, "restore_weapons_record", self.player, "pc:1,th:2")
        self.assertEqual((applied.weapons, applied.dpap), (2, 1))
        self.assertEqual(self.player.weapons, {"m9", "mp5_upgraded"})
        self.assertEqual(self.call(BRIDGE, "encode_weapons_record", self.player), "pc:1,th:2")

    def test_kino_to_stock_and_back_with_an_elemental_primary(self):
        self.boot()
        self.player.give_weapon("m14_upgraded", make_current=True)
        self.assertEqual(self.call(BRIDGE, "encode_weapons_record", self.player), "mg:1")
        stock = PapGscRuntime(MOD, self.dvars)
        stock.level.set_field("script", "nazi_zombie_prototype")
        weapons = GscArray()
        weapons.set_item("m1garand", GscStruct())
        stock.level.set_field("zombie_weapons", weapons)
        guest = PapFakeEntity("Guest")
        guest.set_field("sessionstate", "playing")
        guest.give_weapon("zombie_colt", make_current=True)
        stock.players.append(guest)
        stock.call(BRIDGE, "restore_weapons_record", guest, "mg:1,cr:2")
        self.assertEqual(guest.weapons, {"m1garand", "bz_cryo_cannon_pap2"})
        ledger = stock.call(BRIDGE, "encode_weapons_record", guest)
        self.assertEqual(ledger, "mg:1,cr:2")
        self.registry.set_item("m14", GscStruct())
        self.player.weapons.discard("m14_upgraded")
        self.player.current_weapon = "m9"
        self.call(BRIDGE, "restore_weapons_record", self.player, ledger)
        self.assertEqual(self.player.weapons, {"m14", "bz_cryo_cannon_pap2"})
        self.assertTrue(self.call(PAP, "bz_pap_is_scripted_single_pap", self.player, "m14"))

    def test_ugx_primaries_have_distinct_codes_and_only_resolve_registered_guns(self):
        guns = (
            "ak47 ak74u aug barrett commando crossbow_exp dragunov freezegun_sp g3 g36c m1014 m14 m16 "
            "m249saw m40a3 m4a1 m60 m9 mp5 p90 pp19 r700 ray_gun rpd silver_deagle skorpion stoner "
            "thunderg ump45 usas12 uzi winchester xm8"
        ).split()
        codes = set()
        for gun in guns:
            with self.subTest(gun=gun):
                code = self.call(BRIDGE, "bz_gauntlet_stock_weapon_to_code", self.player, gun + "_upgraded")
                self.assertTrue(code)
                self.assertNotIn(code, codes)
                codes.add(code)
                self.assertEqual(self.call(BRIDGE, "bz_gauntlet_find_stock_weapon", code, GscArray()), "")
                self.registry.set_item(gun, GscStruct())
                self.assertEqual(self.call(BRIDGE, "bz_gauntlet_find_stock_weapon", code, GscArray()), gun)

    def test_extra_ugx_gun_uses_a_free_stand_in_and_returns_to_kino(self):
        self.dvars.set("bz_kino_installed", "1")
        self.boot()
        self.player.weapons.discard("m9")
        self.player.give_weapon("ak74u_upgraded", make_current=True)
        self.player.give_weapon("ak47")
        ledger = self.call(BRIDGE, "encode_weapons_record", self.player)
        self.assertEqual(ledger, "st:0,ka:1")
        stock = PapGscRuntime(MOD, self.dvars)
        stock.level.set_field("script", "nazi_zombie_asylum")
        weapons = GscArray()
        for gun in ("stg44", "thompson"):
            weapons.set_item(gun, GscStruct())
        stock.level.set_field("zombie_weapons", weapons)
        guest = PapFakeEntity("Guest")
        guest.give_weapon("zombie_colt", make_current=True)
        stock.players.append(guest)
        stock.call(BRIDGE, "restore_weapons_record", guest, ledger)
        self.assertEqual(guest.weapons, {"stg44", "thompson"})
        self.assertEqual(stock.call(BRIDGE, "encode_weapons_record", guest), ledger)
        for gun in ("ak47", "ak74u", "ak74u_upgraded"):
            self.registry.set_item(gun, GscStruct())
        self.player.weapons.clear()
        self.player.give_weapon("m9", make_current=True)
        self.call(BRIDGE, "restore_weapons_record", self.player, ledger)
        self.assertEqual(self.player.weapons, {"ak47", "ak74u_upgraded"})

    def test_squad_purchases_and_magic_bullets(self):
        from tests.test_bz_companions import _companions, _hire, _setup, _zombie

        _, gsc, (owner,) = _setup(KINO)
        _hire(gsc, owner)
        (companion,) = _companions(gsc)
        companion.set_pos(0, 0, 0)
        owner.set_pos(-2000, 0, 0)
        gsc.ai_enemies.append(_zombie("Target", 600, 0, health=10000))
        for tier, bullet in enumerate(("m14", "mp5", "m249saw", "m249saw")):
            if tier:
                gsc.call(HOOKS, "bz_on_menu_response", owner, "bz_station_arsenal", "buy_companion:upgrade_1")
            self.assertEqual(companion.get_field("bz_tier"), tier)
            companion.set_field("bz_miss_pct", 0)
            companion.set_field("bz_spread", 0)
            for now in (10000 * tier + 700, 10000 * tier + 1000):
                gsc.sim_time_ms = now
                gsc.call(COMPANIONS, "bz_companions_tick_combat", companion, now)
            self.assertEqual(len(gsc.magic_bullets), tier + 1)
            self.assertEqual(gsc.magic_bullets[-1]["weapon"], bullet)
            self.assertIs(gsc.magic_bullets[-1]["owner"], owner)

    def test_all_elemental_primaries_take_both_upgrades_with_ugx_pistol_in_other_slot(self):
        self.boot()
        for gun, ammo in (("bz_acid_sprayer", 180), ("bz_cryo_cannon", 144), ("bz_multi_crossbow", 54)):
            with self.subTest(weapon=gun):
                self.player.give_weapon(gun, make_current=True)
                self.assertEqual(self.call(PAP, "bz_pap_apply_single_pap", self.player, gun), gun + "_pap1")
                self.assertTrue(self.call(PAP, "bz_pap_apply_double_pap", self.player, gun + "_pap1"))
                self.assertEqual(self.player.weapons, {"m9", gun + "_pap2"})
                self.assertEqual(self.player.weapon_stock[gun + "_pap2"], ammo)
                self.player.weapons.remove(gun + "_pap2")

    def test_full_mule_kick_loadout_reserves_exact_families_before_stand_ins(self):
        self.dvars.set("bz_kino_installed", "1")
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        for weapon in ("thompson", "mp40", "stg44", "gewehr43"):
            self.registry.set_item(weapon, GscStruct())
        records = self.call(BRIDGE, "parse_weapons_record", "ka:1,th:0,mp:2,st:0")
        self.call(BRIDGE, "bz_gauntlet_resolve_weapon_records", records)
        self.assertEqual([r.base_weapon for r in records.to_list()], ["gewehr43", "thompson", "mp40", "stg44"])
        self.assertEqual(records[0].stand_in_for, "ka")


class KinoOpening(unittest.TestCase):
    def test_spawn_barrier_covers_prep_and_waits_for_listener(self):
        source = (MOD / "maps/createfx/kinodertoten_fx.gsc").read_text()
        session = source.split("\nkino_session()\n")[1]
        order = ["level.round_spawn_func = ::kino_opening_spawn", "on_stage_init();",
                 "level thread kino_rounds();", "level.kino_ready = true;"]
        self.assertEqual([session.index(x) for x in order], sorted(session.index(x) for x in order))
        spawn = session.split("\nkino_opening_spawn()\n")[1].split("\n}")[0]
        self.assertLess(spawn.index("level.zombie_total = 1"), spawn.index("while ( !level.kino_ready )"))
        self.assertLess(spawn.index("wait("), spawn.index("[[level.round_spawn_func]]()"))
        rounds = session.split("\nkino_rounds()\n")[1]
        self.assertLess(rounds.index('waittill( "round_over" )'), rounds.index("on_round_completed("))

    def test_native_wipe_keeps_reset_and_skips_second_overlay_and_exit(self):
        wipe = (MOD / "maps/_gauntlet_wipe.gsc").read_text().split("\nhandle_team_wipe()")[1]
        guard = wipe.index("IsDefined( level.kino_adapter )")
        self.assertLess(wipe.index("clear_all_run_dvars();"), guard)
        self.assertIn("return true;", wipe[guard:wipe.index("show_run_summary_overlay(")])

    def test_kino_revive_power_latched_before_stock_scan(self):
        from tests.waw_sim.domains.stations import StationHudRuntime
        from tests.waw_sim import FakeEntity
        game = StationHudRuntime(MOD, FakeDvarStore())
        source = (MOD / "maps/createfx/kinodertoten_fx.gsc").read_text()
        self.assertLess(source.index("level thread kino_quick_revive_power();"),
                        source.index("level thread kino_accept_mode();"))
        triggers = [FakeEntity("machine", ent_num=i, is_player=False) for i in (1, 2)]
        triggers[0].set_field("script_noteworthy", "specialty_quickrevive")
        triggers[1].set_field("script_noteworthy", "specialty_armorvest")
        game.world_entities[("targetname", "zombie_vending")] = triggers
        for latched in (False, True):
            if latched:
                game.level.set_field("kino_revive_powered", True)
            game.call(ROGUE, "roguelite_init_stock_machines")
            self.assertEqual([m.powered for m in game.level.gauntlet_rl_stock.to_list()], [latched, False])

    def test_ugx_wipe_clears_run_without_hud_or_exit(self):
        from tests.waw_sim.domains.wipe import WipeGscRuntime
        game = WipeGscRuntime(MOD, FakeDvarStore())
        game.dvars.set("gauntlet_enabled", "1")
        game.dvars.set("bz_kino_installed", "1")
        game.level.set_field("script", KINO)
        game.level.set_field("kino_adapter", True)
        game.call(r"maps\_gauntlet_state", "init_fresh_run", "run_411", KINO)
        self.assertTrue(game.call(r"maps\_gauntlet_wipe", "handle_team_wipe"))
        self.assertEqual(game.dvars.get("gauntlet_active"), "0")
        self.assertFalse(game.created_huds or game.exit_level_calls or game.waits)
