"""Offline contracts for stock gun carryover between Gauntlet Stages (per-map weapon names, PaP, stand-ins).

Since Base Zombies ADR-0012 every Stage registers every gun family (its Mystery Box imports), so a carried
gun arrives as that map's copy of the same gun (TestCarryoverWithBoxUnion). Stand-ins remain the fallback
for a family a map cannot register; TestStockWeaponCarryover withholds the imports to keep that path covered.
"""

from __future__ import annotations

import unittest

from tests.gsc_runtime import FakeDvarStore, GscArray, GscStruct, UNDEFINED
from tests.test_bz_pap import PapFakeEntity, PapGscRuntime
from tests.test_gauntlet_bz_integration import (
    BRIDGE_MOD,
    BZ_HOOKS_MOD,
    BZ_STATE_MOD,
    MOD_ROOT,
    _make_enhanced_dvars,
)

NACHT = "nazi_zombie_prototype"
VERRUCKT = "nazi_zombie_asylum"
SHI_NO = "nazi_zombie_sumpf"
DER_RIESE = "nazi_zombie_factory"
LEDGER = "gauntlet_bz_weapons"

# Primaries each stock map script precaches (its include_weapon() calls).
WW2_BASE = (
    "sw_357 m1carbine m1garand gewehr43 stg44 thompson mp40 kar98k springfield ptrs41_zombie "
    "m2_flamethrower_zombie doublebarrel doublebarrel_sawed_grip shotgun fg42_bipod mg42_bipod 30cal_bipod bar ray_gun"
).split()
DR_PAP_GUNS = (
    "zombie_colt zombie_sw_357 zombie_kar98k zombie_m1carbine zombie_m1garand zombie_gewehr43 zombie_stg44 "
    "zombie_thompson zombie_mp40 zombie_type100_smg ptrs41_zombie m1garand_gl_zombie m2_flamethrower_zombie "
    "zombie_doublebarrel zombie_shotgun zombie_bar zombie_fg42 zombie_30cal zombie_mg42 zombie_ppsh "
    "panzerschrek_zombie ray_gun tesla_gun"
).split()
MAP_GUNS = {
    NACHT: [*WW2_BASE, "kar98k_scoped_zombie", "m1garand_gl", "panzerschrek"],
    VERRUCKT: [*WW2_BASE, "ppsh", "m1garand_gl_zombie", "bar_bipod", "panzerschrek_zombie"],
    SHI_NO: (
        "zombie_colt sw_357 zombie_m1carbine zombie_m1garand zombie_gewehr43 zombie_type99_rifle zombie_stg44 "
        "zombie_thompson zombie_mp40 zombie_type100_smg ptrs41_zombie m1garand_gl_zombie m2_flamethrower_zombie "
        "zombie_doublebarrel zombie_doublebarrel_sawed zombie_shotgun zombie_bar zombie_30cal zombie_fg42 "
        "zombie_mg42 zombie_ppsh panzerschrek_zombie ray_gun tesla_gun"
    ).split(),
    DER_RIESE: [*DR_PAP_GUNS, *(f"{gun}_upgraded" for gun in DR_PAP_GUNS)],
}
STAND_INS = {  # (destination, gun) -> what is played there
    (NACHT, "bar_bipod"): "bar",
    (NACHT, "zombie_ppsh"): "thompson",
    (NACHT, "ppsh"): "thompson",
    (NACHT, "zombie_type100_smg"): "mp40",
    (NACHT, "zombie_type99_rifle"): "kar98k",
    (NACHT, "tesla_gun"): "ray_gun",
    (VERRUCKT, "kar98k_scoped_zombie"): "kar98k",
    (VERRUCKT, "zombie_type100_smg"): "mp40",
    (VERRUCKT, "zombie_type99_rifle"): "kar98k",
    (VERRUCKT, "tesla_gun"): "ray_gun",
    (SHI_NO, "bar_bipod"): "zombie_bar",
    (SHI_NO, "kar98k"): "zombie_type99_rifle",
    (SHI_NO, "zombie_kar98k"): "zombie_type99_rifle",
    (SHI_NO, "springfield"): "zombie_type99_rifle",
    (SHI_NO, "kar98k_scoped_zombie"): "zombie_type99_rifle",
    (DER_RIESE, "bar_bipod"): "zombie_bar",
    (DER_RIESE, "springfield"): "zombie_kar98k",
    (DER_RIESE, "zombie_type99_rifle"): "zombie_kar98k",
    (DER_RIESE, "kar98k_scoped_zombie"): "zombie_kar98k",
    (DER_RIESE, "doublebarrel_sawed_grip"): "zombie_doublebarrel",
    (DER_RIESE, "zombie_doublebarrel_sawed"): "zombie_doublebarrel",
}


def gun_core(weapon: str) -> str:
    for prefix in ("zombie_",):
        weapon = weapon.removeprefix(prefix)
    for suffix in ("_upgraded", "_zombie", "_bipod", "_grip"):
        weapon = weapon.removesuffix(suffix)
    return weapon


class TestStockWeaponCarryover(unittest.TestCase):
    """The stand-in fallback: the Stage's Mystery Box imports are withheld, so only its stock guns exist."""

    BOX_UNION = False
    # What a Wunderwaffe carried from Shi No Numa is played as on Nacht.
    NACHT_WUNDERWAFFE = "ray_gun"

    def make_stage(self, dvars: FakeDvarStore, map_name: str) -> PapGscRuntime:
        runtime = PapGscRuntime(MOD_ROOT, dvars)
        runtime.level.set_field("script", map_name)
        guns = GscArray()
        for gun in MAP_GUNS[map_name]:
            entry = GscStruct()
            entry.set_field("weapon_name", gun)
            guns.set_item(gun, entry)
        runtime.level.set_field("zombie_weapons", guns)
        if not getattr(self, "BOX_UNION", False):
            # maps\_bz_box treats the imports as already registered and adds none.
            runtime.level.set_field("bz_box_imports_registered", True)
        runtime.call(BZ_HOOKS_MOD, "bz_init")
        return runtime

    def add_player(self, runtime: PapGscRuntime, guns=(), guid: str = "1") -> PapFakeEntity:
        player = PapFakeEntity(f"Player {guid}", ent_num=len(runtime.players))
        player.set_field("guid", guid)
        player.set_field("sessionstate", "playing")
        player.set_field("initialized", True)
        player.set_field("score", 50000)
        player.give_weapon("zombie_colt", make_current=True)
        runtime.players.append(player)
        runtime.call(BZ_HOOKS_MOD, "bz_on_player_connect", player)
        for gun in guns:
            player.give_weapon(gun, make_current=True)
        if len(guns) > 1:
            player.weapons.discard("zombie_colt")
        return player

    def save(self, runtime: PapGscRuntime) -> None:
        runtime.call(BRIDGE_MOD, "save_all_players_bz_state", runtime.level.get_field("script"))

    def arrive(self, dvars: FakeDvarStore, map_name: str):
        runtime = self.make_stage(dvars, map_name)
        player = self.add_player(runtime)
        self.assertTrue(runtime.call(BRIDGE_MOD, "restore_player_bz_state", player, map_name))
        return runtime, player

    def carry(self, source_map: str, dest_map: str, guns, *, pap=(), dpap=()):
        dvars = _make_enhanced_dvars()
        source = self.make_stage(dvars, source_map)
        player = self.add_player(source, guns)
        for gun in (*pap, *dpap):
            if not gun.endswith("_upgraded"):
                flags = player.get_field("bz_single_pap_weapons")
                flags.set_item(gun, True)
        for gun in dpap:
            source.call(BZ_STATE_MOD, "bz_state_mark_weapon_double_pap", player, gun)
        self.save(source)
        runtime, arrived = self.arrive(dvars, dest_map)
        return dvars, runtime, arrived

    def test_every_gun_reaches_every_map_as_that_maps_own_weapon(self) -> None:
        nobody = PapFakeEntity("nobody")
        for dest_map in MAP_GUNS:
            runtime = self.make_stage(_make_enhanced_dvars(), dest_map)
            for source_map, guns in MAP_GUNS.items():
                for gun in guns:
                    with self.subTest(source=source_map, dest=dest_map, gun=gun):
                        code = runtime.call(BRIDGE_MOD, "bz_gauntlet_stock_weapon_to_code", nobody, gun)
                        records = runtime.call(BRIDGE_MOD, "parse_weapons_record", f"{code}:0")
                        runtime.call(BRIDGE_MOD, "bz_gauntlet_resolve_weapon_records", records)
                        (record,) = records.to_list()
                        arrived = record.get_field("base_weapon")
                        base = gun.removesuffix("_upgraded")
                        self.assertIn(arrived, [*MAP_GUNS[dest_map], "zombie_colt"])
                        expected = STAND_INS.get((dest_map, base))
                        self.assertEqual(record.get_field("stand_in_for"), code if expected else "")
                        if expected:
                            self.assertEqual(arrived, expected)
                        else:
                            self.assertEqual(gun_core(arrived), gun_core(base))

    def test_single_gun_is_in_hand_with_ammo(self) -> None:
        _dvars, _runtime, player = self.carry(NACHT, SHI_NO, ["thompson"])
        self.assertEqual(player.current_weapon, "zombie_thompson")
        self.assertEqual(player.weapon_stock["zombie_thompson"], 120)

    def test_two_guns_replace_the_issued_pistol_and_one_gun_keeps_it(self) -> None:
        _d, _r, player = self.carry(NACHT, SHI_NO, ["thompson", "mg42_bipod"])
        self.assertEqual(player.weapons, {"zombie_thompson", "zombie_mg42"})
        _d, _r, player = self.carry(NACHT, SHI_NO, ["thompson"])
        self.assertEqual(player.weapons, {"zombie_colt", "zombie_thompson"})

    def test_plain_pistol_is_not_a_record(self) -> None:
        dvars, _r, player = self.carry(NACHT, VERRUCKT, [])
        self.assertEqual(dvars.get(LEDGER), "")
        self.assertEqual(player.weapons, {"zombie_colt"})
        self.assertEqual(player.current_weapon, "zombie_colt")

    def test_pap_tiers_become_native_on_der_riese_and_scripted_elsewhere(self) -> None:
        pap_mod = r"maps\_bz_pap"
        for source_map, gun, tier, dest_map, expected in (
            (NACHT, "thompson", 1, DER_RIESE, "zombie_thompson_upgraded"),
            (NACHT, "thompson", 2, DER_RIESE, "zombie_thompson_upgraded"),
            (DER_RIESE, "zombie_thompson_upgraded", 1, SHI_NO, "zombie_thompson"),
            (DER_RIESE, "zombie_thompson_upgraded", 2, NACHT, "thompson"),
            (DER_RIESE, "zombie_thompson_upgraded", 2, DER_RIESE, "zombie_thompson_upgraded"),
            (DER_RIESE, "zombie_colt_upgraded", 1, NACHT, "zombie_colt"),
            (NACHT, "zombie_colt", 1, DER_RIESE, "zombie_colt_upgraded"),
            (DER_RIESE, "tesla_gun_upgraded", 2, VERRUCKT, "ray_gun"),
        ):
            with self.subTest(gun=gun, tier=tier, dest=dest_map):
                kwargs = {"pap": [gun]} if tier == 1 else {"dpap": [gun]}
                _dvars, runtime, player = self.carry(source_map, dest_map, [gun], **kwargs)
                self.assertEqual(player.weapons - {"zombie_colt"}, {expected} - {"zombie_colt"})
                self.assertIn(expected, player.weapons)
                self.assertTrue(runtime.call(pap_mod, "bz_pap_is_weapon_papped", player, expected))
                self.assertEqual(bool(runtime.call(BZ_STATE_MOD, "bz_state_is_weapon_double_pap", player, expected)), tier == 2)
                record = runtime.call(BRIDGE_MOD, "encode_weapons_record", player)
                self.assertTrue(record.endswith(f":{tier}"), record)

    def test_unpapped_gun_stays_unpapped(self) -> None:
        _dvars, runtime, player = self.carry(NACHT, DER_RIESE, ["thompson"])
        self.assertIn("zombie_thompson", player.weapons)
        self.assertFalse(runtime.call(r"maps\_bz_pap", "bz_pap_is_weapon_papped", player, "zombie_thompson"))

    def test_wunderwaffe_is_a_ray_gun_on_nacht_and_itself_again_on_der_riese(self) -> None:
        dvars, runtime, player = self.carry(SHI_NO, NACHT, ["tesla_gun", "zombie_mp40"])
        self.assertEqual(player.weapons, {"ray_gun", "mp40"})
        self.assertEqual(runtime.call(BRIDGE_MOD, "encode_weapons_record", player), "tg:0,mp:0")
        self.save(runtime)
        runtime, player = self.arrive(dvars, DER_RIESE)
        self.assertEqual(player.weapons, {"tesla_gun", "zombie_mp40"})

    def test_stand_in_never_takes_a_gun_the_player_really_carries(self) -> None:
        dvars, runtime, player = self.carry(SHI_NO, NACHT, ["tesla_gun", "ray_gun"])
        self.assertEqual(player.weapons, {"ray_gun", "panzerschrek"})
        self.save(runtime)
        self.assertEqual(set(dvars.get(LEDGER).split("=")[1].split(",")), {"rg:0", "tg:0"})
        _runtime, player = self.arrive(dvars, SHI_NO)
        self.assertEqual(player.weapons, {"tesla_gun", "ray_gun"})

    def test_traded_stand_in_is_forgotten(self) -> None:
        _dvars, runtime, player = self.carry(SHI_NO, NACHT, ["tesla_gun", "zombie_mp40"])
        player.weapons.discard("ray_gun")
        player.give_weapon("thompson", make_current=True)
        self.assertCountEqual(runtime.call(BRIDGE_MOD, "encode_weapons_record", player).split(","), ["mp:0", "th:0"])
        player.weapons.discard("thompson")
        player.give_weapon("ray_gun", make_current=True)
        self.assertCountEqual(runtime.call(BRIDGE_MOD, "encode_weapons_record", player).split(","), ["mp:0", "rg:0"])

    def test_a_stand_in_inside_the_pap_machine_is_not_forgotten(self) -> None:
        _dvars, runtime, player = self.carry(SHI_NO, DER_RIESE, ["zombie_doublebarrel_sawed", "zombie_mp40"])
        self.assertIn("ds:0", runtime.call(BRIDGE_MOD, "encode_weapons_record", player).split(","))
        machine = GscStruct()
        machine.set_field("current_weapon", "zombie_doublebarrel")
        runtime.world_entities[("targetname", "zombie_vending_upgrade")] = [machine]
        player.weapons.discard("zombie_doublebarrel")
        runtime.call(BRIDGE_MOD, "encode_weapons_record", player)  # the disconnect watcher samples twice a second
        machine.set_field("current_weapon", "")
        player.give_weapon("zombie_doublebarrel_upgraded", make_current=True)
        self.assertIn("ds:1", runtime.call(BRIDGE_MOD, "encode_weapons_record", player).split(","))

    def test_pap_on_a_stand_in_survives_to_the_real_gun(self) -> None:
        dvars, runtime, player = self.carry(SHI_NO, NACHT, ["tesla_gun"])
        runtime.call(r"maps\_bz_pap", "bz_pap_on_pre_init")
        runtime.call(r"maps\_bz_pap", "bz_pap_apply_single_pap", player, "ray_gun")
        self.assertEqual(player.get_field("client_system_bzPapVisual"), "ray_gun")
        self.assertEqual(player.get_field("bz_pap_hud_text"), "Ray Gun (PaP I)")
        self.save(runtime)
        restored, player = self.arrive(dvars, DER_RIESE)
        self.assertIn("tesla_gun_upgraded", player.weapons)
        restored.call(r"maps\_bz_pap", "bz_pap_on_pre_init")
        restored.call(r"maps\_bz_pap", "bz_pap_update_hud", player)
        self.assertEqual(player.get_field("client_system_bzPapVisual"), "tesla_gun_upgraded")
        self.assertEqual(player.get_field("bz_pap_hud_text"), "Wunderwaffe DG-2 (PaP I)")

    def test_the_player_is_told_about_a_stand_in_once_they_can_see_it(self) -> None:
        _dvars, runtime, player = self.carry(SHI_NO, NACHT, ["tesla_gun", "zombie_bar"])
        notices = [(who, args) for who, name, args in runtime.thread_intents if "bz_tell_after_spawn_in" in name]
        self.assertEqual([(who, list(args)) for who, args in notices],
                         [(player, ["Wunderwaffe DG-2 is not on this map: Ray Gun until it is"])])
        self.assertFalse(any("until it is" in text for _who, text in runtime.player_prints))

    def test_a_carried_gun_is_drawn_again_after_the_stock_spawn(self) -> None:
        _dvars, runtime, player = self.carry(SHI_NO, NACHT, ["tesla_gun"])
        draws = [(who, args[1]) for who, name, args in runtime.thread_intents if "bz_draw_after_spawn_in" in name]
        self.assertEqual(draws, [(player, self.NACHT_WUNDERWAFFE)])

    def test_only_the_issued_pistol_is_put_away_after_the_stock_spawn(self) -> None:
        for in_hand, expected in (
            ("zombie_colt", self.NACHT_WUNDERWAFFE),
            ("thompson", "thompson"),  # bought while the Stage fades in
            ("zombie_colt_upgraded", "zombie_colt_upgraded"),
            ("ray_gun", "ray_gun"),
        ):
            with self.subTest(in_hand=in_hand):
                _dvars, runtime, player = self.carry(SHI_NO, NACHT, ["tesla_gun"])
                (args,) = [a for _who, name, a in runtime.thread_intents if "bz_draw_after_spawn_in" in name]
                player.give_weapon(in_hand, make_current=True)
                runtime.load_source_module(
                    "maps/test_draw", "run( p, carried, weapon ) { p maps\\_bz_hooks::bz_draw_after_spawn_in( carried, weapon ); }"
                )
                runtime.call("maps/test_draw", "run", player, *args)
                self.assertEqual(player.current_weapon, expected)

    def test_stock_and_elemental_guns_travel_together_under_the_slot_cap(self) -> None:
        for perks, expected in (
            ("", {"zombie_thompson", "bz_acid_sprayer_pap2"}),
            ("g_1=mk|-|-", {"zombie_thompson", "bz_acid_sprayer_pap2", "zombie_bar"}),
            ("g_1=mk|mk|-", {"zombie_thompson", "bz_acid_sprayer_pap2", "zombie_bar", "ray_gun"}),
        ):
            with self.subTest(perks=perks):
                dvars = _make_enhanced_dvars()
                dvars.set("gauntlet_bz_perks", perks)
                dvars.set(LEDGER, "g_1=th:0,ac:2,br:0,rg:1")
                _runtime, player = self.arrive(dvars, SHI_NO)
                self.assertEqual(player.weapons, expected)

    def test_dead_players_lose_stock_guns_and_downed_players_keep_them(self) -> None:
        dvars = _make_enhanced_dvars()
        runtime = self.make_stage(dvars, NACHT)
        player = self.add_player(runtime, ["thompson", "mp40"])
        player.set_field("revivetrigger", GscStruct())
        held = GscArray()
        held.set_item(0, "thompson")
        held.set_item(1, "mp40")
        player.set_field("weaponInventory", held)
        player.weapons.clear()
        player.give_weapon("zombie_colt", make_current=True)
        self.assertEqual(runtime.call(BRIDGE_MOD, "encode_weapons_record", player), "th:0,mp:0")
        player.set_field("health", 0)
        self.assertEqual(runtime.call(BRIDGE_MOD, "encode_weapons_record", player), "")

    def test_acquisition_order_travels_so_mule_kick_strips_the_newest_gun(self) -> None:
        dvars = _make_enhanced_dvars()
        dvars.set("gauntlet_bz_perks", "g_1=mk|-|-")
        source = self.make_stage(dvars, NACHT)
        player = self.add_player(source, ["thompson", "ray_gun", "bar"])  # engine order: bar first
        order = GscArray()
        for i, gun in enumerate(("thompson", "ray_gun", "bar")):
            order.set_item(i, gun)
        player.set_field("bz_primary_weapon_order", order)
        source.call(BZ_STATE_MOD, "bz_state_ensure_init", player)
        self.assertEqual(source.call(BRIDGE_MOD, "encode_weapons_record", player), "th:0,rg:0,br:0")
        dvars.set(LEDGER, "g_1=th:0,rg:0,br:0")
        runtime, arrived = self.arrive(dvars, SHI_NO)
        self.assertEqual(arrived.weapons, {"zombie_thompson", "ray_gun", "zombie_bar"})
        stripped = runtime.call(r"maps\_bz_perks", "bz_perks_strip_excess_mule_weapons", arrived, 2)
        self.assertEqual(stripped.to_list(), ["zombie_bar"])

    def test_last_stand_without_an_inventory_keeps_the_stand_in(self) -> None:
        _dvars, runtime, player = self.carry(SHI_NO, NACHT, ["tesla_gun", "zombie_mp40"])
        player.set_field("revivetrigger", GscStruct())
        held = set(player.weapons)
        player.weapons.clear()
        player.give_weapon("colt", make_current=True)
        runtime.call(BRIDGE_MOD, "encode_weapons_record", player)
        player.set_field("revivetrigger", UNDEFINED)
        player.weapons.clear()
        for gun in held:
            player.give_weapon(gun)
        self.assertIn("tg:0", runtime.call(BRIDGE_MOD, "encode_weapons_record", player))

    def test_four_full_loadouts_fit_one_dvar(self) -> None:
        dvars = _make_enhanced_dvars()
        runtime = self.make_stage(dvars, NACHT)
        for index in range(4):
            self.add_player(runtime, ["thompson", "mp40", "ray_gun", "bar"], guid=f"7656119826385510{index}")
        self.save(runtime)
        self.assertEqual(len(dvars.get(LEDGER).split(";")), 4)
        self.assertLess(len(dvars.get(LEDGER)), 256)

    def test_double_ammo_and_full_reserve_on_arrival(self) -> None:
        # The runtime's engine maximum is 120 for every gun.
        for perks, stock in (("", 120), ("g_1=-|-|da", 240)):
            with self.subTest(perks=perks):
                dvars = _make_enhanced_dvars()
                dvars.set("gauntlet_bz_perks", perks)
                dvars.set(LEDGER, "g_1=th:0")
                _runtime, player = self.arrive(dvars, SHI_NO)
                self.assertEqual(player.weapon_stock["zombie_thompson"], stock)


class TestCarryoverWithBoxUnion(TestStockWeaponCarryover):
    """Every Stage registers every gun family, so a carried gun is never a stand-in (Base Zombies ADR-0012)."""

    BOX_UNION = True
    NACHT_WUNDERWAFFE = "tesla_gun"

    def test_every_gun_reaches_every_map_as_that_maps_own_weapon(self) -> None:
        nobody = PapFakeEntity("nobody")
        for dest_map in MAP_GUNS:
            runtime = self.make_stage(_make_enhanced_dvars(), dest_map)
            for source_map, guns in MAP_GUNS.items():
                for gun in guns:
                    with self.subTest(source=source_map, dest=dest_map, gun=gun):
                        code = runtime.call(BRIDGE_MOD, "bz_gauntlet_stock_weapon_to_code", nobody, gun)
                        records = runtime.call(BRIDGE_MOD, "parse_weapons_record", f"{code}:0")
                        runtime.call(BRIDGE_MOD, "bz_gauntlet_resolve_weapon_records", records)
                        (record,) = records.to_list()
                        self.assertEqual(record.get_field("stand_in_for"), "")
                        self.assertEqual(gun_core(record.get_field("base_weapon")), gun_core(gun.removesuffix("_upgraded")))

    # The stand-in version of this test belongs to the fallback class.
    test_wunderwaffe_is_a_ray_gun_on_nacht_and_itself_again_on_der_riese = None

    def test_wunderwaffe_is_itself_on_nacht_and_on_der_riese(self) -> None:
        dvars, runtime, player = self.carry(SHI_NO, NACHT, ["tesla_gun", "zombie_mp40"])
        self.assertEqual(player.weapons, {"tesla_gun", "mp40"})
        self.assertEqual(runtime.call(BRIDGE_MOD, "encode_weapons_record", player), "tg:0,mp:0")
        self.save(runtime)
        runtime, player = self.arrive(dvars, DER_RIESE)
        self.assertEqual(player.weapons, {"tesla_gun", "zombie_mp40"})

    def test_pap_tiers_become_native_on_der_riese_and_scripted_elsewhere(self) -> None:
        pap_mod = r"maps\_bz_pap"
        for source_map, gun, tier, dest_map, expected in (
            (DER_RIESE, "tesla_gun_upgraded", 2, VERRUCKT, "tesla_gun"),
            (NACHT, "kar98k_scoped_zombie", 1, DER_RIESE, "kar98k_scoped_zombie_upgraded"),
            (SHI_NO, "zombie_type99_rifle", 1, DER_RIESE, "zombie_type99_rifle_upgraded"),
            (DER_RIESE, "zombie_type99_rifle_upgraded", 1, NACHT, "zombie_type99_rifle"),
            (VERRUCKT, "bar_bipod", 2, SHI_NO, "bar_bipod"),
        ):
            with self.subTest(gun=gun, tier=tier, dest=dest_map):
                kwargs = {"pap": [gun]} if tier == 1 else {"dpap": [gun]}
                _dvars, runtime, player = self.carry(source_map, dest_map, [gun], **kwargs)
                self.assertEqual(player.weapons - {"zombie_colt"}, {expected})
                self.assertTrue(runtime.call(pap_mod, "bz_pap_is_weapon_papped", player, expected))
                self.assertEqual(bool(runtime.call(BZ_STATE_MOD, "bz_state_is_weapon_double_pap", player, expected)), tier == 2)

    # Stand-in behaviour is the fallback class's subject; with the union no gun is a stand-in.
    test_stand_in_never_takes_a_gun_the_player_really_carries = None
    test_traded_stand_in_is_forgotten = None
    test_a_stand_in_inside_the_pap_machine_is_not_forgotten = None
    test_pap_on_a_stand_in_survives_to_the_real_gun = None
    test_the_player_is_told_about_a_stand_in_once_they_can_see_it = None
    test_last_stand_without_an_inventory_keeps_the_stand_in = None


if __name__ == "__main__":
    unittest.main()
