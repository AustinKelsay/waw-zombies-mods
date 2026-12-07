"""Offline contracts for the Mystery Box weapon union (Base Zombies ADR-0012)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from tests.gsc_runtime import FakeDvarStore, GscArray, GscStruct, UNDEFINED
from tests.test_bz_pap import PapFakeEntity, PapGscRuntime

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import box_weapons  # noqa: E402
import build_audit  # noqa: E402
import build_mod  # noqa: E402

BOX_MOD = "maps\\_bz_box"
BZ_HOOKS_MOD = "maps\\_bz_hooks"
BRIDGE_MOD = "maps\\_bz_gauntlet_bridge"
NACHT = "nazi_zombie_prototype"
VERRUCKT = "nazi_zombie_asylum"
SHI_NO = "nazi_zombie_sumpf"
DER_RIESE = "nazi_zombie_factory"
MAPS = (NACHT, VERRUCKT, SHI_NO, DER_RIESE)

# Each map's stock box and wall guns (its include_weapons() and wall-buy entities), worked out from
# the stock 1.7 scripts in the ADR-0012 inventory. Independent of the implementation's tables.
STOCK_GUNS = {
    NACHT: (
        "sw_357 m1carbine m1garand gewehr43 stg44 thompson mp40 kar98k springfield ptrs41_zombie "
        "kar98k_scoped_zombie m1garand_gl m2_flamethrower_zombie doublebarrel doublebarrel_sawed_grip shotgun "
        "fg42_bipod mg42_bipod 30cal_bipod bar panzerschrek ray_gun"
    ).split(),
    VERRUCKT: (
        "sw_357 m1carbine m1garand gewehr43 stg44 thompson mp40 ppsh kar98k springfield ptrs41_zombie "
        "m1garand_gl_zombie m2_flamethrower_zombie doublebarrel doublebarrel_sawed_grip shotgun fg42_bipod "
        "mg42_bipod 30cal_bipod bar bar_bipod panzerschrek_zombie ray_gun"
    ).split(),
    SHI_NO: (
        "zombie_colt sw_357 zombie_m1carbine zombie_m1garand zombie_gewehr43 zombie_type99_rifle zombie_stg44 "
        "zombie_thompson zombie_mp40 zombie_type100_smg ptrs41_zombie m1garand_gl_zombie m2_flamethrower_zombie "
        "zombie_doublebarrel zombie_doublebarrel_sawed zombie_shotgun zombie_bar zombie_30cal zombie_fg42 "
        "zombie_mg42 zombie_ppsh panzerschrek_zombie ray_gun tesla_gun"
    ).split(),
    DER_RIESE: (
        "zombie_colt zombie_sw_357 zombie_kar98k zombie_m1carbine zombie_m1garand zombie_gewehr43 zombie_stg44 "
        "zombie_thompson zombie_mp40 zombie_type100_smg ptrs41_zombie m1garand_gl_zombie m2_flamethrower_zombie "
        "zombie_doublebarrel zombie_shotgun zombie_bar zombie_fg42 zombie_30cal zombie_mg42 zombie_ppsh "
        "panzerschrek_zombie ray_gun tesla_gun zombie_cymbal_monkey"
    ).split(),
}
# Every gun family in the Gauntlet table but the starting pistol.
GUN_FAMILIES = set("sw k9 sp t9 ks mc mg gl gw st th mp t1 pp pt fl db ds sh fg m4 3c br bb pz rg tg".split())


def enhanced_dvars(elements: bool = True) -> FakeDvarStore:
    dvars = FakeDvarStore()
    dvars.set("gauntlet_enabled", "0")
    dvars.set("bz_enabled", "1")
    dvars.set("bz_perks_enabled", "1")
    dvars.set("bz_classes_enabled", "1")
    dvars.set("bz_pap_enabled", "1")
    dvars.set("bz_elements_enabled", "1" if elements else "0")
    dvars.set("bz_companions_enabled", "0")
    return dvars


def classic_dvars() -> FakeDvarStore:
    dvars = FakeDvarStore()
    dvars.set("gauntlet_enabled", "0")
    dvars.set("bz_enabled", "0")
    return dvars


def make_map(map_name: str, dvars: FakeDvarStore, *, init: bool = True) -> PapGscRuntime:
    runtime = PapGscRuntime(MOD_ROOT, dvars)
    runtime.level.set_field("script", map_name)
    guns = GscArray()
    include = GscArray()
    for gun in STOCK_GUNS[map_name]:
        entry = GscStruct()
        entry.set_field("weapon_name", gun)
        if map_name != NACHT:
            entry.set_field("is_in_box", True)
        guns.set_item(gun, entry)
        include.set_item(gun, True)
    runtime.level.set_field("zombie_weapons", guns)
    runtime.level.set_field("zombie_include_weapons", include)
    if init:
        runtime.call(BZ_HOOKS_MOD, "bz_init")
    return runtime


def add_player(runtime: PapGscRuntime, guns=(), name: str = "p1") -> PapFakeEntity:
    player = PapFakeEntity(name, ent_num=len(runtime.players))
    player.set_field("sessionstate", "playing")
    player.give_weapon("zombie_colt", make_current=True)
    for gun in guns:
        player.give_weapon(gun, make_current=True)
    runtime.players.append(player)
    return player


def keys(arr: GscArray) -> list[str]:
    return [str(k) for k in arr.keys()]


def as_list(value: GscArray) -> list[str]:
    return value.to_list()


class TestBoxTablesStayInStep(unittest.TestCase):
    def test_gsc_import_rows_match_the_build_manifest(self) -> None:
        runtime = PapGscRuntime(MOD_ROOT, enhanced_dvars())
        for map_name in MAPS:
            rows = as_list(runtime.call(BOX_MOD, "bz_box_import_rows", map_name))
            expected = [f"{w}|{code}|{up or '-'}" for w, code, up in box_weapons.BOX_IMPORTS[map_name]]
            self.assertEqual(rows, expected, map_name)

    def test_every_map_offers_every_gun_family_once(self) -> None:
        runtime = PapGscRuntime(MOD_ROOT, enhanced_dvars())
        runtime.call(BRIDGE_MOD, "bz_gauntlet_ensure_stock_families")
        codes = runtime.level.get_field("gauntlet_stock_codes")
        for map_name in MAPS:
            imports = [w for w, _code, _up in box_weapons.BOX_IMPORTS[map_name]]
            families = {}
            for gun in [*STOCK_GUNS[map_name], *imports]:
                code = codes.get_item(gun)
                if code is UNDEFINED or code == "pc":
                    continue
                families.setdefault(code, []).append(gun)
            self.assertEqual(set(families), GUN_FAMILIES, map_name)
            for code, guns in families.items():
                self.assertEqual(len(guns), 1, f"{map_name} {code} {guns}")

    def test_import_family_codes_match_the_gauntlet_table(self) -> None:
        runtime = PapGscRuntime(MOD_ROOT, enhanced_dvars())
        runtime.call(BRIDGE_MOD, "bz_gauntlet_ensure_stock_families")
        codes = runtime.level.get_field("gauntlet_stock_codes")
        for map_name in MAPS:
            for weapon, code, _up in box_weapons.BOX_IMPORTS[map_name]:
                self.assertEqual(codes.get_item(weapon), code, weapon)

    def test_der_riese_imports_with_a_stock_upgrade_register_it(self) -> None:
        upgrades = {w: up for w, _c, up in box_weapons.BOX_IMPORTS[DER_RIESE] if up}
        self.assertEqual(
            upgrades,
            {
                "kar98k_scoped_zombie": "kar98k_scoped_zombie_upgraded",
                "zombie_type99_rifle": "zombie_type99_rifle_upgraded",
                "zombie_doublebarrel_sawed": "zombie_doublebarrel_sawed_upgraded",
            },
        )
        for map_name in (NACHT, VERRUCKT, SHI_NO):
            self.assertFalse([up for _w, _c, up in box_weapons.BOX_IMPORTS[map_name] if up], map_name)


class TestBoxRegistration(unittest.TestCase):
    def test_classic_registers_nothing_and_never_chooses(self) -> None:
        runtime = make_map(DER_RIESE, classic_dvars(), init=False)
        self.assertFalse(runtime.call(BOX_MOD, "bz_box_register_imports"))
        self.assertEqual(sorted(keys(runtime.level.get_field("zombie_weapons"))), sorted(STOCK_GUNS[DER_RIESE]))
        player = add_player(runtime)
        self.assertIs(runtime.call(BOX_MOD, "bz_box_choose_weapon", player, True), UNDEFINED)
        runtime.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.assertFalse(set(runtime.precached_items) & set(box_weapons.all_import_weapons()))
        self.assertIs(runtime.level.get_field("bz_box_choose_fn"), UNDEFINED)

    def test_enhanced_registers_each_maps_imports_and_der_riese_upgrades(self) -> None:
        for map_name in MAPS:
            runtime = make_map(map_name, enhanced_dvars())
            guns = runtime.level.get_field("zombie_weapons")
            include = runtime.level.get_field("zombie_include_weapons")
            for weapon, _code, upgraded in box_weapons.BOX_IMPORTS[map_name]:
                entry = guns.get_item(weapon)
                self.assertIsNot(entry, UNDEFINED, f"{map_name} {weapon}")
                self.assertTrue(entry.get_field("is_in_box"), weapon)
                self.assertEqual(entry.get_field("sound"), "", weapon)
                self.assertTrue(include.get_item(weapon), weapon)
                if upgraded:
                    self.assertIsNot(guns.get_item(upgraded), UNDEFINED, upgraded)
                    self.assertFalse(guns.get_item(upgraded).get_field("is_in_box"), upgraded)
                    self.assertIs(include.get_item(upgraded), False, upgraded)
            events = [e for e in runtime.emitted_events if "BOX_UNION_REGISTER" in e]
            self.assertEqual(len(events), 1, map_name)
            self.assertIn(f"map={map_name}", events[0])
            self.assertIn(f"tesla_port={1 if map_name in (NACHT, VERRUCKT) else 0}", events[0])

    def test_precache_covers_imports_upgrades_and_the_chain_fx_on_nacht_and_verruckt(self) -> None:
        for map_name in MAPS:
            runtime = make_map(map_name, enhanced_dvars(), init=False)
            runtime.call(BZ_HOOKS_MOD, "bz_pre_init")
            imports = box_weapons.import_weapons(map_name)
            self.assertEqual([w for w in runtime.precached_items if w in imports], imports, map_name)
            effects = runtime.level.get_field("_effect")
            has_port_fx = effects is not UNDEFINED and effects.get_item("bz_box_tesla_bolt") is not UNDEFINED
            self.assertEqual(has_port_fx, map_name in (NACHT, VERRUCKT), map_name)

    def test_registration_never_creates_a_table_the_stock_map_lacks(self) -> None:
        # Elements off: the special primaries' registration (maps\_bz_hooks) creates its own tables.
        runtime = make_map(NACHT, enhanced_dvars(elements=False), init=False)
        runtime.level.set_field("zombie_include_weapons", UNDEFINED)
        runtime.call(BZ_HOOKS_MOD, "bz_init")
        self.assertIs(runtime.level.get_field("zombie_include_weapons"), UNDEFINED)
        self.assertIs(runtime.level.get_field("weapon_weighting_funcs"), UNDEFINED)
        self.assertIsNot(runtime.level.get_field("zombie_weapons").get_item("tesla_gun"), UNDEFINED)

    def test_special_primaries_are_in_the_box_without_the_boomerang(self) -> None:
        runtime = make_map(VERRUCKT, enhanced_dvars())
        guns = runtime.level.get_field("zombie_weapons")
        for weapon in ("bz_acid_sprayer", "bz_cryo_cannon", "bz_multi_crossbow"):
            self.assertTrue(guns.get_item(weapon).get_field("is_in_box"), weapon)
        self.assertIs(guns.get_item("bz_blade_boomerang"), UNDEFINED)
        event = [e for e in runtime.emitted_events if "ELEMENTS_BOX_REGISTER" in e][0]
        self.assertIn("count=3", event)
        self.assertNotIn("boomerang", event)


class TestBoxChooser(unittest.TestCase):
    def candidates(self, runtime, player) -> list[str]:
        return as_list(runtime.call(BOX_MOD, "bz_box_candidates", player))

    def test_weights_make_wonder_weapons_rarer(self) -> None:
        runtime = PapGscRuntime(MOD_ROOT, enhanced_dvars())
        for weapon, weight in (
            ("ray_gun", 1), ("tesla_gun", 1), ("bz_acid_sprayer", 1), ("bz_cryo_cannon", 1), ("bz_multi_crossbow", 1),
            ("zombie_thompson", 3), ("springfield", 3), ("m2_flamethrower_zombie", 3), ("zombie_cymbal_monkey", 3),
        ):
            self.assertEqual(runtime.call(BOX_MOD, "bz_box_weight", weapon), weight, weapon)
            self.assertEqual(box_weapons.box_weight(weapon), weight, weapon)

    def test_weighted_pick_walks_the_rolls(self) -> None:
        runtime = PapGscRuntime(MOD_ROOT, enhanced_dvars())
        cands = GscArray()
        for i, weapon in enumerate(("ray_gun", "zombie_thompson", "tesla_gun")):
            cands.set_item(i, weapon)
        # Weights 1, 3, 1: rolls 0 | 1-3 | 4.
        expected = ["ray_gun", "zombie_thompson", "zombie_thompson", "zombie_thompson", "tesla_gun"]
        for roll, weapon in enumerate(expected):
            self.assertEqual(runtime.call(BOX_MOD, "bz_box_pick_weighted", cands, roll), weapon, roll)
        self.assertEqual(runtime.call(BOX_MOD, "bz_box_total_weight", cands), 5)

    def test_candidates_cover_the_union_and_skip_held_and_excluded_guns(self) -> None:
        runtime = make_map(NACHT, enhanced_dvars())
        player = add_player(runtime, guns=("thompson", "bz_cryo_cannon_pap1"))
        cands = self.candidates(runtime, player)
        for weapon in ("tesla_gun", "zombie_ppsh", "zombie_type100_smg", "zombie_type99_rifle", "bar_bipod", "ray_gun",
                       "bz_acid_sprayer", "bz_multi_crossbow", "springfield", "kar98k"):
            self.assertIn(weapon, cands)
        for weapon in ("thompson", "bz_cryo_cannon", "zombie_colt", "bz_blade_boomerang"):
            self.assertNotIn(weapon, cands)

    def test_wall_only_guns_join_the_box_on_shi_no_numa_and_der_riese(self) -> None:
        for map_name in (SHI_NO, DER_RIESE):
            runtime = make_map(map_name, enhanced_dvars())
            cands = self.candidates(runtime, add_player(runtime))
            for weapon in ("zombie_gewehr43", "zombie_m1garand", "zombie_type99_rifle"):
                self.assertIn(weapon, cands, map_name)
            self.assertNotIn("zombie_colt", cands)

    def test_one_wunderwaffe_squad_wide_any_tier_or_in_the_pap_machine(self) -> None:
        runtime = make_map(DER_RIESE, enhanced_dvars())
        upgraded = GscStruct()
        upgraded.set_field("is_in_box", False)
        runtime.level.get_field("zombie_weapons").set_item("tesla_gun_upgraded", upgraded)  # Der Riese registers it
        p1 = add_player(runtime, guns=("tesla_gun_upgraded",), name="p1")
        p2 = add_player(runtime, name="p2")
        self.assertNotIn("tesla_gun", self.candidates(runtime, p2))
        p1.weapons.discard("tesla_gun_upgraded")
        self.assertIn("tesla_gun", self.candidates(runtime, p2))
        machine = PapFakeEntity("pap", is_player=False)
        machine.set_field("current_weapon", "tesla_gun")
        runtime.world_entities[("targetname", "zombie_vending_upgrade")] = [machine]
        self.assertNotIn("tesla_gun", self.candidates(runtime, p2))

    def test_hasweapon_is_only_asked_about_weapons_the_map_precached(self) -> None:
        # WaW 1.7: HasWeapon() on an unprecached weapon is a script runtime error (live, Nacht:
        # "Unknown weapon name tesla_gun_upgraded").
        for map_name, dvars in ((NACHT, enhanced_dvars()), (VERRUCKT, enhanced_dvars()), (SHI_NO, enhanced_dvars(elements=False))):
            runtime = make_map(map_name, dvars)
            asked: list[str] = []
            orig = runtime._exec_method

            def spy(receiver, method, args, line, orig=orig, asked=asked):
                if method == "hasweapon" and args:
                    asked.append(str(args[0]).lower())
                return orig(receiver, method, args, line)

            runtime._exec_method = spy
            p1 = add_player(runtime, guns=("tesla_gun",), name="p1")
            add_player(runtime, name="p2")
            self.candidates(runtime, p1)
            registered = set(keys(runtime.level.get_field("zombie_weapons")))
            custom_pap = dvars.get_int("bz_elements_enabled") == 1 and dvars.get_int("bz_pap_enabled") == 1
            bad = sorted(
                {w for w in asked if w not in registered and not (custom_pap and w.startswith("bz_") and w.endswith(("_pap1", "_pap2")))}
            )
            self.assertEqual(bad, [], map_name)

    def test_a_downed_players_stored_flamethrower_still_counts(self) -> None:
        runtime = make_map(VERRUCKT, enhanced_dvars())
        p1 = add_player(runtime, name="p1")
        stored = GscArray()
        stored.set_item(0, "m2_flamethrower_zombie")
        p1.set_field("weaponInventory", stored)
        p1.set_field("revivetrigger", GscStruct())
        p2 = add_player(runtime, name="p2")
        self.assertNotIn("m2_flamethrower_zombie", self.candidates(runtime, p2))
        p1.set_field("revivetrigger", UNDEFINED)
        self.assertIn("m2_flamethrower_zombie", self.candidates(runtime, p2))

    def test_special_primaries_need_the_elements_gate(self) -> None:
        runtime = make_map(SHI_NO, enhanced_dvars(elements=False))
        cands = self.candidates(runtime, add_player(runtime))
        self.assertFalse([w for w in cands if w.startswith("bz_")])
        self.assertIn("springfield", cands)

    def test_choose_returns_a_candidate_and_undefined_when_none_left(self) -> None:
        runtime = make_map(SHI_NO, enhanced_dvars())
        player = add_player(runtime)
        cands = set(self.candidates(runtime, player))
        for _ in range(40):
            self.assertIn(runtime.call(BOX_MOD, "bz_box_choose_weapon", player, True), cands)
        runtime.level.set_field("zombie_weapons", GscArray())
        self.assertIs(runtime.call(BOX_MOD, "bz_box_choose_weapon", player, True), UNDEFINED)

    def test_forced_box_weapon_through_the_test_seam(self) -> None:
        dvars = enhanced_dvars()
        dvars.set("bz_test_box_force", "tesla_gun")
        runtime = make_map(NACHT, dvars)
        player = add_player(runtime)
        self.assertEqual(runtime.call(BOX_MOD, "bz_box_choose_weapon", player, True), "tesla_gun")
        dvars.set("bz_test_box_force", "not_a_box_gun")
        self.assertNotEqual(runtime.call(BOX_MOD, "bz_box_choose_weapon", player, True), "not_a_box_gun")

    def test_box_give_reports_imports(self) -> None:
        runtime = make_map(NACHT, enhanced_dvars())
        player = add_player(runtime)
        runtime.call(BOX_MOD, "bz_box_on_give", player, "tesla_gun")
        runtime.call(BOX_MOD, "bz_box_on_give", player, "thompson")
        gives = [e for e in runtime.emitted_events if "BOX_GIVE" in e]
        self.assertIn("weapon=tesla_gun;import=1", gives[0])
        self.assertIn("weapon=thompson;import=0", gives[1])


class TestHarnessBoxProbes(unittest.TestCase):
    """The test-only agent's probe box / probe box_draw the live scenarios read."""

    AGENT = "maps\\_bzt_agent"

    def fields(self, payload: str) -> dict[str, str]:
        return dict(part.split("=", 1) for part in payload.split(";"))

    def test_classic_reports_the_stock_list_and_no_union(self) -> None:
        runtime = make_map(VERRUCKT, classic_dvars(), init=False)
        got = self.fields(runtime.call(self.AGENT, "bzt_agent_probe_box"))
        self.assertEqual(got["union"], "0")
        self.assertEqual(sorted(got["in_box"].split(",")), sorted(STOCK_GUNS[VERRUCKT]))
        draw = self.fields(runtime.call(self.AGENT, "bzt_agent_probe_box_draw", add_player(runtime)))
        self.assertEqual((draw["union"], draw["draws"]), ("0", "0"))

    def test_enhanced_draws_imports_and_rarely_wonder_weapons(self) -> None:
        runtime = make_map(NACHT, enhanced_dvars())
        got = self.fields(runtime.call(self.AGENT, "bzt_agent_probe_box"))
        self.assertEqual(got["union"], "1")
        self.assertTrue({"tesla_gun", "zombie_ppsh", "bz_cryo_cannon"} <= set(got["in_box"].split(",")))
        draw = self.fields(runtime.call(self.AGENT, "bzt_agent_probe_box_draw", add_player(runtime)))
        self.assertEqual(draw["draws"], "120")
        self.assertNotIn("zombie_colt", draw["drawn"].split(","))
        self.assertLess(int(draw["wonder"]), 40)


class TestWunderwaffePort(unittest.TestCase):
    def test_chain_ends_like_stock(self) -> None:
        runtime = PapGscRuntime(MOD_ROOT, enhanced_dvars())
        cases = (((5, 1), True), ((4, 19), False), ((4, 20), True), ((2, 3), False))
        for (arc, hit), ends in cases:
            self.assertEqual(runtime.call(BOX_MOD, "bz_box_tesla_chain_ends", arc, hit), ends, (arc, hit))

    def test_only_wunderwaffe_projectile_hits_start_the_chain(self) -> None:
        runtime = PapGscRuntime(MOD_ROOT, enhanced_dvars())
        for weapon, mod, hit in (
            ("tesla_gun", "MOD_PROJECTILE", True),
            ("tesla_gun_upgraded", "MOD_PROJECTILE_SPLASH", True),
            ("tesla_gun", "MOD_MELEE", False),
            ("ray_gun", "MOD_PROJECTILE", False),
        ):
            self.assertEqual(runtime.call(BOX_MOD, "bz_box_is_tesla_hit", weapon, mod), hit, (weapon, mod))

    def test_port_runs_only_on_nacht_and_verruckt(self) -> None:
        for map_name in MAPS:
            runtime = make_map(map_name, enhanced_dvars())
            player = add_player(runtime, guns=("tesla_gun",))
            zombie = PapFakeEntity("zombie", ent_num=9, is_player=False)
            ctx = GscStruct()
            ctx.set_field("weapon", "tesla_gun")
            ctx.set_field("mod", "MOD_PROJECTILE_SPLASH")
            ctx.set_field("attacker", player)
            runtime.call(BOX_MOD, "bz_box_on_actor_damage", zombie, ctx)
            started = player.get_field("bz_tesla_enemies_hit") == 1
            self.assertEqual(started, map_name in (NACHT, VERRUCKT), map_name)


class TestBoxBuildAndAudit(unittest.TestCase):
    NACHT_LIKE = (
        "treasure_chest_ChooseRandomWeapon( player )\r\n{\r\n\tkeys = GetArrayKeys( level.zombie_weapons );\r\n}\r\n"
        "treasure_chest_give_weapon( weapon_string )\r\n{\r\n\tprimaryWeapons = self GetWeaponsListPrimaries();\r\n}\r\n"
    )

    def test_nacht_style_chooser_weighs_every_cycle(self) -> None:
        out = build_mod.inject_box_union_hooks(self.NACHT_LIKE, "\r\n")
        self.assertIn("bz_pick = [[ level.bz_box_choose_fn ]]( player, true );", out)
        self.assertIn("if ( IsDefined( bz_pick ) ) { return bz_pick; }\r\n\tkeys = GetArrayKeys", out)
        self.assertIn("{ [[ level.bz_box_on_give_fn ]]( self, weapon_string ); }\r\n\tprimaryWeapons", out)
        # Level pointers, never cross-file calls: the patch adds nothing to MAX_PRECACHE_ENTRIES.
        self.assertNotRegex(out, r"maps\\\w+::")

    def test_der_riese_style_animates_uniformly_and_weighs_the_final_draw(self) -> None:
        text = self.NACHT_LIKE + "treasure_chest_ChooseWeightedRandomWeapon( player )\r\n{\r\n\tkeys = [];\r\n}\r\n"
        out = build_mod.inject_box_union_hooks(text, "\r\n")
        plain = out.index("treasure_chest_ChooseRandomWeapon(")
        weighted = out.index("treasure_chest_ChooseWeightedRandomWeapon(")
        self.assertIn("[[ level.bz_box_choose_fn ]]( player, false )", out[plain:weighted])
        self.assertIn("[[ level.bz_box_choose_fn ]]( player, true )", out[weighted:])

    def test_a_real_map_without_the_hooks_is_a_build_error(self) -> None:
        self.assertEqual(build_mod.inject_box_union_hooks("foo()\n{\n}\n", "\n"), "foo()\n{\n}\n")
        chooser_only = build_mod.inject_box_union_hooks("treasure_chest_ChooseRandomWeapon( player )\n{\n}\n", "\n")
        with self.assertRaises(ValueError):
            build_mod.require_box_union_hooks(NACHT, chooser_only.encode("latin1"))
        patched = build_mod.inject_box_union_hooks(self.NACHT_LIKE, "\r\n").encode("latin1")
        build_mod.require_box_union_hooks(NACHT, patched)

    def test_mod_csv_lines_link_every_import_and_one_sound_file_and_no_fx(self) -> None:
        lines = box_weapons.mod_csv_lines()
        # PrecacheItem only finds weapons a loaded zone carries: every import is linked into mod.ff.
        self.assertEqual(
            [line for line in lines if line.startswith("weapon,")],
            [f"weapon,sp/{w}" for w in box_weapons.linked_weapons()],
        )
        self.assertNotIn("weapon,sp/kar98k", lines)  # Shi No Numa's own zone carries it
        # The BAR bipod is refused without its mounted weapdefs.
        self.assertTrue(
            {"weapon,sp/bar_bipod_stand", "weapon,sp/bar_bipod_crouch", "weapon,sp/bar_bipod_prone"} <= set(lines),
        )
        # Zero added FX: Der Riese overflowed its 400 with the imports' 39 stock FX in mod.ff.
        self.assertEqual([line for line in lines if line.startswith("fx,")], [])
        self.assertEqual(box_weapons.BOX_STOCK_FX, ())
        self.assertEqual([line for line in lines if line.startswith("sound,")], ["sound,bz_box_weapons,,all_sp"])
        self.assertEqual(len([line for line in lines if line.startswith("xmodel,")]), 23)
        self.assertEqual(len([line for line in lines if line.startswith("xanim,")]), 78)
        self.assertEqual(len(set(lines)), len(lines))

    def test_sound_alias_file_forces_all_sp_and_keeps_column_order(self) -> None:
        dlc = (
            "name,file,platform,type,loadspec,secondaryaliasname\n"
            + "".join(f"{a},SFX\\{a}.wav,,,nazi_zombie_factory,\n" for a in box_weapons.BOX_SOUND_ALIASES)
            + "unrelated,SFX\\x.wav,,,,\n"
        )
        weapons = "name,platform,file,type,loadspec\nwpn_tesla_fire_plr,,SFX\\dupe.wav,,\n"
        out = box_weapons.build_sound_alias_csv({"dlc_share.csv": dlc, "weapons.csv": weapons})
        rows = out.strip().split("\r\n")
        self.assertEqual(rows[0], "name,file,platform,type,loadspec,secondaryaliasname")
        self.assertEqual(len(rows), 1 + len(box_weapons.BOX_SOUND_ALIASES))
        # Streamed: no slot in the 1600 'loaded_sound' pool, which Verruckt and Der Riese nearly fill.
        self.assertIn("wpn_tesla_fire_plr,SFX\\wpn_tesla_fire_plr.wav,,streamed,all_sp,", rows)
        self.assertNotIn("dupe", out)
        self.assertEqual(box_weapons.sound_alias_files(out), [f"SFX/{a}.wav" for a in box_weapons.BOX_SOUND_ALIASES])
        with self.assertRaises(ValueError):
            box_weapons.build_sound_alias_csv({"dlc_share.csv": "name,file,loadspec\n"})

    def test_zero_fx_audit_accepts_only_the_approved_stock_fx(self) -> None:
        approved = ("weapon/muzzleflashes/fx_kar98k",)
        entries = [("fx", approved[0]), ("fx", "misc/fx_custom")]
        result = build_audit.audit_zero_fx(entries, {}, set(), approved)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["fx_entries"], ["misc/fx_custom"])
        self.assertEqual(result["approved_stock_fx"], list(approved))
        self.assertEqual(build_audit.audit_zero_fx(entries[:1], {}, set(), approved)["status"], "pass")
        # The shipped list is empty: any fx entry fails the release audit.
        self.assertEqual(build_audit.audit_zero_fx(entries[:1], {}, set(), box_weapons.BOX_STOCK_FX)["status"], "fail")

    def test_linked_imports_are_zero_fx_copies(self) -> None:
        raw = "WEAPONFILE\\viewFlashEffect\\weapon/muzzleflashes/fx_muz_ppsh_view\\worldFlashEffect\\misc/fx_zombie_bloodsplat\\viewModel\\viewmodel_rus_ppsh_smg"
        cleaned = build_mod.clone_zero_fx_weapon_file(raw, {})
        texts = {"ppsh": cleaned}
        self.assertEqual(build_audit.audit_zero_fx([("weapon", "sp/ppsh")], texts, build_mod.VERIFIED_ALL_4_MAP_FX)["status"], "pass")
        self.assertNotIn("fx_muz_ppsh_view", cleaned)
        self.assertIn("viewmodel_rus_ppsh_smg", cleaned)
        self.assertTrue(set(box_weapons.BOX_CHAIN_FX) <= build_mod.VERIFIED_ALL_4_MAP_FX)

    def test_every_import_resolves_on_its_map_with_the_shipped_assets(self) -> None:
        inventory = build_audit.load_stock_inventory()
        refs = inventory["box_weapon_refs"]
        self.assertEqual(set(refs), set(box_weapons.all_import_weapons()))
        mod_assets = build_audit.mod_csv_assets(build_audit.parse_mod_csv("\n".join(box_weapons.mod_csv_lines())))
        result = build_audit.audit_box_weapon_closure(refs, mod_assets, inventory)
        self.assertEqual(result["status"], "pass", result["missing"][:5])
        # kar98k is precached from Shi No Numa's own zone: its references must be stock there.
        broken = {k: dict(v) for k, v in refs.items()}
        broken["kar98k"] = {**refs["kar98k"], "xmodel": [*refs["kar98k"]["xmodel"], "not_a_stock_model"]}
        failed = build_audit.audit_box_weapon_closure(broken, mod_assets, inventory)
        self.assertEqual(failed["status"], "fail")
        self.assertEqual({(m["map"], m["weapon"]) for m in failed["missing"]}, {(SHI_NO, "kar98k")})

    def test_import_copies_overlay_raw_for_the_link_and_are_restored(self) -> None:
        # linker_pc reads raw/ ahead of mods/<mod>/ for a stock file name, so the zero-FX copies must
        # overlay raw/weapons/sp during the link, under the raw/ui backup that survives a killed build.
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw" / "weapons" / "sp"
            stage = root / "mods" / build_mod.MOD_NAME / "weapons" / "sp"
            raw.mkdir(parents=True)
            stage.mkdir(parents=True)
            for name in ("springfield", "thompson"):
                (raw / name).write_text("stock")
                (stage / name).write_text("zero-fx")
            backups = build_mod._overlay_staged_ui_into_raw(root / "mods" / build_mod.MOD_NAME, root)
            self.assertEqual((raw / "springfield").read_text(), "zero-fx")
            self.assertEqual((raw / "thompson").read_text(), "stock")  # not an import
            self.assertTrue((root / build_mod.RAW_UI_BACKUP_NAME).is_file())
            self.assertEqual(build_mod._restore_raw_ui_overlay(backups), [])
            self.assertEqual((raw / "springfield").read_text(), "stock")
        with self.assertRaises(ValueError):
            build_mod._raw_ui_target(Path("/x"), "weapons/sp/thompson")

    def test_retail_imports_go_into_a_link_only_override_iwd(self) -> None:
        import tempfile
        from zipfile import ZipFile

        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            (stage / "weapons" / "sp").mkdir(parents=True)
            for name in (*box_weapons.BOX_RETAIL_WEAPONS, "zombie_ppsh"):
                (stage / "weapons" / "sp" / name).write_text("zero-fx")
            path = build_mod._write_link_override_iwd(stage, build_mod._link_override_iwd_path(stage / "tools"))
            self.assertEqual(path, stage / "tools" / "main" / "iw_zz_bz_box_link.iwd")
            with ZipFile(path) as archive:
                self.assertEqual(sorted(archive.namelist()), sorted(f"weapons/sp/{w}" for w in box_weapons.BOX_RETAIL_WEAPONS))

    def test_build_fails_when_the_linked_mod_ff_carries_fx(self) -> None:
        import tempfile
        import zlib

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for fx in ("weapon/muzzleflashes/fx_kar98k", "env/electrical/fx_elec_short_oneshot"):
                (root / "raw" / "fx" / f"{fx}.efx").parent.mkdir(parents=True, exist_ok=True)
                (root / "raw" / "fx" / f"{fx}.efx").write_text("x")
            ff = root / "mod.ff"
            ff.write_bytes(b"IWff" + bytes(8) + zlib.compress(b"\x00env/electrical/fx_elec_short_oneshot\x00"))
            build_mod.require_zero_fx_mod_ff(ff, root)  # an all-maps FX is allowed
            ff.write_bytes(b"IWff" + bytes(8) + zlib.compress(b"\x00weapon/muzzleflashes/fx_kar98k\x00"))
            self.assertEqual(box_weapons.mod_ff_fx(ff, root), ["weapon/muzzleflashes/fx_kar98k"])
            with self.assertRaises(RuntimeError):
                build_mod.require_zero_fx_mod_ff(ff, root)

    def test_chain_fx_are_loaded_by_every_stock_map(self) -> None:
        inventory = build_audit.load_stock_inventory()
        for fx in box_weapons.BOX_CHAIN_FX:
            self.assertTrue(all(fx in inventory["maps"][m].get("fx", []) for m in MAPS), fx)

if __name__ == "__main__":
    unittest.main()
