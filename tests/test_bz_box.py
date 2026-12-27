"""Offline contracts for the Mystery Box weapon union (Base Zombies ADR-0012)."""

from __future__ import annotations

import math
import random
import sys
import unittest
from pathlib import Path

from tests.gsc_runtime import BuiltinRegistry, FakeDvarStore, GscArray, GscStruct, UNDEFINED
from tests.test_bz_pap import PapFakeEntity, PapGscRuntime

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import box_weapons  # noqa: E402
import build_audit  # noqa: E402
import build_mod  # noqa: E402
import streamed_wav  # noqa: E402

BOX_MOD = "maps\\_bz_box"


def riff_wav(form: bytes = b"WAVE", tag: int = 2, *, block_align: int = 262, data_size: int = 3 * 262, tail: bytes = b"") -> bytes:
    """A wav laid out like the retail streamed ones (fmt, PRIV, data chunks), plus ``tail`` after its RIFF body.

    Worked example of the Mod Tools Wunderwaffe copies (#281): ``tail=b"\\xff" * 7``."""
    import struct

    fmt = struct.pack("<HHIIHH", tag, 1, 44166, 22050, block_align, 4) + b"\x20\x00" + bytes(32)  # 50-byte ADPCM fmt
    priv = bytes(10)  # stock files carry a PRIV chunk between fmt and data
    data = bytes(data_size)
    body = form
    for chunk_id, payload in ((b"fmt ", fmt), (b"PRIV", priv), (b"data", data)):
        body += chunk_id + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", len(body)) + body + tail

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

# The weight groups as #308 pins them (ADR-0012 decision 4, amended). Written out here, not read from
# scripts/box_weapons.py, so a change to the mirror alone fails. Keyed by weight.
PINNED_GROUPS = {
    6: set(
        "sw_357 zombie_sw_357 thompson zombie_thompson mp40 zombie_mp40 ppsh zombie_ppsh zombie_type100_smg "
        "stg44 zombie_stg44 fg42_bipod zombie_fg42 bar zombie_bar bar_bipod mg42_bipod zombie_mg42 "
        "30cal_bipod zombie_30cal shotgun zombie_shotgun doublebarrel zombie_doublebarrel "
        "doublebarrel_sawed_grip zombie_doublebarrel_sawed".split()
    ),
    3: set(
        "m1carbine zombie_m1carbine kar98k zombie_kar98k springfield zombie_type99_rifle kar98k_scoped_zombie "
        "ptrs41_zombie m1garand zombie_m1garand m1garand_gl m1garand_gl_zombie gewehr43 zombie_gewehr43 "
        "panzerschrek panzerschrek_zombie m2_flamethrower_zombie zombie_cymbal_monkey".split()
    ),
    2: {"bz_acid_sprayer", "bz_multi_crossbow"},
    1: {"ray_gun", "tesla_gun", "bz_cryo_cannon"},
}
SPINS = 100_000
SEED = 308


def box_pool(map_name: str) -> list[str]:
    """The guns the union's chooser can draw on a map with nothing held: the stock box and wall guns, the imports
    and the special primaries, less the never-box guns (maps\\_bz_box::bz_box_candidates, minus the holdings)."""
    pool: list[str] = []
    imports = [weapon for weapon, _code, _upgraded in box_weapons.BOX_IMPORTS[map_name]]
    for weapon in [*STOCK_GUNS[map_name], *imports, *box_weapons.BOX_SPECIAL_PRIMARIES]:
        if weapon in box_weapons.BOX_NEVER or weapon in pool:
            continue
        pool.append(weapon)
    return pool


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
            if has_port_fx:
                for key, fx in zip(("bolt", "shock", "shock_secondary"), box_weapons.BOX_CHAIN_FX):
                    self.assertEqual(effects.get_item("bz_box_tesla_" + key), "fx:" + fx, map_name)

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

    def test_the_group_table_is_pinned(self) -> None:
        self.assertEqual({g: box_weapons.WEIGHT_GROUPS[g][0] for g in ("automatic", "marksman", "special", "wonder")},
                         {"automatic": 6, "marksman": 3, "special": 2, "wonder": 1})
        mirror = {weight: set(members) for weight, members in box_weapons.WEIGHT_GROUPS.values()}
        self.assertEqual(mirror, PINNED_GROUPS)
        # Each name is in exactly one group.
        names = [name for group in PINNED_GROUPS.values() for name in group]
        self.assertEqual(len(names), len(set(names)))

    def test_every_map_box_gun_is_in_exactly_one_group(self) -> None:
        # An unmapped name would silently weigh the fallback 3: flag it here.
        for map_name in MAPS:
            for weapon in box_pool(map_name):
                groups = [weight for weight, members in PINNED_GROUPS.items() if weapon in members]
                self.assertEqual(len(groups), 1, f"{map_name} {weapon} in groups {groups}")

    def test_gsc_and_mirror_weigh_every_map_box_gun_alike(self) -> None:
        runtime = PapGscRuntime(MOD_ROOT, enhanced_dvars())
        for map_name in MAPS:
            for weapon in box_pool(map_name):
                with self.subTest(map=map_name, weapon=weapon):
                    gsc = runtime.call(BOX_MOD, "bz_box_weight", weapon)
                    self.assertEqual(gsc, box_weapons.box_weight(weapon))
                    self.assertEqual(gsc, next(w for w, members in PINNED_GROUPS.items() if weapon in members))

    def test_a_gun_in_no_group_weighs_the_marksman_fallback(self) -> None:
        runtime = PapGscRuntime(MOD_ROOT, enhanced_dvars())
        self.assertEqual(runtime.call(BOX_MOD, "bz_box_weight", "not_a_box_gun"), 3)
        self.assertEqual(box_weapons.box_weight("not_a_box_gun"), 3)
        self.assertIsNone(box_weapons.box_group("not_a_box_gun"))

    def test_weighted_pick_walks_the_rolls(self) -> None:
        runtime = PapGscRuntime(MOD_ROOT, enhanced_dvars())
        cands = GscArray()
        for i, weapon in enumerate(("ray_gun", "zombie_thompson", "tesla_gun")):
            cands.set_item(i, weapon)
        # Weights 1, 6, 1: rolls 0 | 1-6 | 7.
        expected = ["ray_gun"] + ["zombie_thompson"] * 6 + ["tesla_gun"]
        for roll, weapon in enumerate(expected):
            self.assertEqual(runtime.call(BOX_MOD, "bz_box_pick_weighted", cands, roll), weapon, roll)
            self.assertEqual(box_weapons.box_pick(["ray_gun", "zombie_thompson", "tesla_gun"], roll), weapon, roll)
        self.assertEqual(runtime.call(BOX_MOD, "bz_box_total_weight", cands), 8)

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


class TestBoxOddsSimulation(unittest.TestCase):
    """100,000 seeded spins on the Python mirror of the union chooser, on every Stock Map, against the expected
    shares (weight / total weight). Tolerance: 5 binomial standard deviations per gun and per group."""

    def simulate(self, map_name: str) -> tuple[list[str], dict[str, int], list[int]]:
        pool = box_pool(map_name)
        weights = [box_weapons.box_weight(w) for w in pool]
        total = sum(weights)
        rng = random.Random(SEED)
        counts = dict.fromkeys(pool, 0)
        for _ in range(SPINS):
            counts[box_weapons.box_pick(pool, rng.randrange(total), weights)] += 1
        return pool, counts, weights

    def check_share(self, label: str, observed: int, p: float) -> None:
        sigma = math.sqrt(p * (1 - p) / SPINS)
        self.assertLessEqual(abs(observed / SPINS - p), 5 * sigma, f"{label}: {observed} of {SPINS}, expected {p:.4f}")

    def test_every_map_matches_its_expected_shares(self) -> None:
        for map_name in MAPS:
            with self.subTest(map=map_name):
                pool, counts, weights = self.simulate(map_name)
                total = sum(weights)
                self.assertEqual(sum(counts.values()), SPINS)
                for weapon, weight in zip(pool, weights):
                    self.check_share(f"{map_name} {weapon}", counts[weapon], weight / total)
                for weight, members in PINNED_GROUPS.items():
                    in_pool = [w for w in pool if w in members]
                    if not in_pool:
                        continue
                    observed = sum(counts[w] for w in in_pool)
                    self.check_share(f"{map_name} group weight {weight}", observed, weight * len(in_pool) / total)

    def test_each_group_draws_more_per_gun_than_the_group_below(self) -> None:
        # Automatic (6) > marksman (3) > special (2) > wonder (1), gun by gun, on every map.
        for map_name in MAPS:
            with self.subTest(map=map_name):
                pool, counts, _weights = self.simulate(map_name)
                per_group = [[counts[w] for w in pool if w in PINNED_GROUPS[weight]] for weight in (6, 3, 2, 1)]
                for above, below in zip(per_group, per_group[1:]):
                    self.assertGreater(min(above), max(below))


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

    def test_weapons_probe_reports_the_held_guns_max_ammo(self) -> None:
        # Live check for which copy of a weapon file a map runs (ADR-0012): zone 1x vs .iwd / mod.ff 3x.
        runtime = make_map(DER_RIESE, classic_dvars(), init=False)
        runtime.weapon_max_ammo["zombie_ppsh"] = 1065
        player = add_player(runtime, guns=("zombie_ppsh",))
        got = self.fields(runtime.call(self.AGENT, "bzt_agent_probe_weapons", player))
        self.assertEqual((got["current"], got["max"]), ("zombie_ppsh", "1065"))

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
    def test_delayed_arcs_finish_after_the_chain_has_stopped_queuing_targets(self) -> None:
        runtime = make_map(NACHT, enhanced_dvars())
        player = add_player(runtime, guns=("tesla_gun",))
        player.set_field("bz_tesla_enemies_hit", 0)
        player.set_field("bz_tesla_death_choke", 0)
        runtime.level.set_field("_effect", GscArray())

        def fixed_delay(_runtime, name, args, line):
            return (True, 0.4) if name == "randomfloatrange" else (False, UNDEFINED)

        runtime.registries = (BuiltinRegistry(functions=fixed_delay), *runtime.registries)
        ticks = []

        def wait_frame(_self, action, args):
            if action != "wait":
                return
            if args[0] == 0.05:
                ticks.append(runtime.sim_time_ms)
                self.assertLessEqual(len(ticks), 1, "delayed Tesla damage still blocked on a new frame")
                runtime.sim_time_ms += 50

        # Eight secondary arcs wake together after the source is gone. With the stock
        # > 4 network choke, five can land immediately and three wait for the next tick.
        runtime.async_driver = wait_frame
        deaths = []
        for i in range(8):
            zombie = PapFakeEntity(f"z{i}", ent_num=10 + i, is_player=False)
            zombie.set_field("health", 1000)
            runtime.call_on(zombie, BOX_MOD, "bz_box_tesla_do_damage", UNDEFINED, 2, player)
            self.assertEqual(zombie.get_field("health"), 0)
            self.assertEqual(len(zombie.damage_events), 1)
            deaths.append(runtime.sim_time_ms)
        self.assertEqual(deaths, [1000] * 5 + [1050] * 3)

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

    def test_mod_csv_lines_link_every_import_and_one_sound_file_and_only_tesla_fx(self) -> None:
        lines = box_weapons.mod_csv_lines()
        # PrecacheItem only finds weapons a loaded zone carries: every import is linked into mod.ff.
        # Independent of the implementation's lists: every gun some map imports, except kar98k (Shi No
        # Numa's own zone carries it), plus the BAR bipod's three mounted weapdefs.
        self.assertEqual(
            sorted(line for line in lines if line.startswith("weapon,")),
            sorted(f"weapon,sp/{w}" for w in (
                "zombie_type99_rifle", "zombie_type99_rifle_upgraded", "zombie_type100_smg", "zombie_ppsh",
                "bar_bipod", "bar_bipod_stand", "bar_bipod_crouch", "bar_bipod_prone", "tesla_gun",
                "kar98k_scoped_zombie", "kar98k_scoped_zombie_upgraded", "springfield",
                "zombie_doublebarrel_sawed", "zombie_doublebarrel_sawed_upgraded",
                "zombie_cymbal_monkey",  # #398: equipment for Nacht, Verruckt and Shi No Numa
            )),
        )
        self.assertNotIn("weapon,sp/kar98k", lines)  # Shi No Numa's own zone carries it
        # The BAR bipod is refused without its mounted weapdefs.
        self.assertTrue(
            {"weapon,sp/bar_bipod_stand", "weapon,sp/bar_bipod_crouch", "weapon,sp/bar_bipod_prone"} <= set(lines),
        )
        # #310: the exact seven FX, including the shock's sub-effect, and no other import FX.
        expected_fx = {
            "maps/zombie/fx_zombie_tesla_bolt_secondary",
            "maps/zombie/fx_zombie_tesla_shock",
            "maps/zombie/fx_zombie_tesla_shock_secondary",
            "maps/zombie/fx_zombie_tesla_shock_ground",
            "maps/zombie/fx_zombie_tesla_electric_bolt",
            "weapon/muzzleflashes/fx_tesla_view",
            "weapon/muzzleflashes/fx_tesla_world",
        }
        self.assertEqual(set(box_weapons.BOX_STOCK_FX), expected_fx)
        # #398 adds none: the Monkey Bomb's glow overflowed Der Riese's 400-FX pool live (stock 393 + these 7 = 400).
        self.assertEqual(box_weapons.MONKEY_FX, ())
        self.assertEqual({line.removeprefix("fx,") for line in lines if line.startswith("fx,")}, expected_fx)
        self.assertEqual(build_mod.MOD_FF_FX_ALLOWLIST, expected_fx)
        self.assertEqual(
            [line for line in lines if line.startswith("sound,")], ["sound,bz_box_weapons,,all_sp", "sound,bz_monkey,,all_sp"]
        )
        self.assertEqual(len([line for line in lines if line.startswith("xmodel,")]), 23 + 2)
        self.assertEqual(len([line for line in lines if line.startswith("xanim,")]), 78 + 4)
        self.assertIn("rawfile,animtrees/zombie_cymbal_monkey.atr", lines)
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
        # #281: the three whose stock wav is WMA stay loaded (empty type, as in the stock zones); the rest stream.
        loaded = ("wpn_tesla_fire_npc_last", "wpn_tesla_proj_flux_left", "wpn_tesla_proj_flux_right")
        self.assertIn("wpn_tesla_fire_npc_last,SFX\\wpn_tesla_fire_npc_last.wav,,,all_sp,", rows)
        self.assertEqual(
            box_weapons.sound_alias_files(out),
            [f"SFX/{a}.wav" for a in box_weapons.BOX_SOUND_ALIASES if a not in loaded],
        )
        self.assertEqual(box_weapons.sound_alias_files(out, streamed=False), [f"SFX/{a}.wav" for a in sorted(loaded)])
        with self.assertRaises(ValueError):
            box_weapons.build_sound_alias_csv({"dlc_share.csv": "name,file,loadspec\n"})

    def test_sound_alias_file_stages_every_secondary_alias_it_names(self) -> None:
        # #281: Nacht printed "unable to find secondary alias 'wpn_tesla_proj_flux_left'": the impact's secondary
        # (and that one's own secondary) must ship with it. Worked example from the stock dlc_share.csv rows.
        for alias in ("wpn_tesla_proj_flux_left", "wpn_tesla_proj_flux_right", "wpn_tesla_flux_left", "wpn_tesla_flux_right"):
            self.assertIn(alias, box_weapons.BOX_SOUND_ALIASES)
        header = "name,file,type,loadspec,secondaryaliasname,chainaliasname\n"
        rows = "".join(f"{a},SFX\\{a}.wav,,,,\n" for a in box_weapons.BOX_SOUND_ALIASES)
        linked = rows.replace("wpn_tesla_proj_impact,SFX\\wpn_tesla_proj_impact.wav,,,,",
                              "wpn_tesla_proj_impact,SFX\\wpn_tesla_proj_impact.wav,,,wpn_tesla_proj_flux_left,")
        self.assertIn(",wpn_tesla_proj_flux_left,", box_weapons.build_sound_alias_csv({"dlc_share.csv": header + linked}))
        dangling = rows.replace("wpn_tesla_proj_impact,SFX\\wpn_tesla_proj_impact.wav,,,,",
                                "wpn_tesla_proj_impact,SFX\\wpn_tesla_proj_impact.wav,,,,tesla_sizzle")
        with self.assertRaisesRegex(ValueError, "wpn_tesla_proj_impact -> tesla_sizzle"):
            box_weapons.build_sound_alias_csv({"dlc_share.csv": header + dangling})

    def test_zero_fx_audit_accepts_only_the_approved_stock_fx(self) -> None:
        approved = ("weapon/muzzleflashes/fx_kar98k",)
        entries = [("fx", approved[0]), ("fx", "misc/fx_custom")]
        result = build_audit.audit_zero_fx(entries, {}, set(), approved)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["fx_entries"], ["misc/fx_custom"])
        self.assertEqual(result["approved_stock_fx"], list(approved))
        self.assertEqual(build_audit.audit_zero_fx(entries[:1], {}, set(), approved)["status"], "pass")
        # The shipped list does not allow other stock weapon FX.
        self.assertEqual(build_audit.audit_zero_fx(entries[:1], {}, set(), box_weapons.BOX_STOCK_FX)["status"], "fail")

    def test_linked_imports_are_zero_fx_copies(self) -> None:
        raw = "WEAPONFILE\\viewFlashEffect\\weapon/muzzleflashes/fx_muz_ppsh_view\\worldFlashEffect\\misc/fx_zombie_bloodsplat\\viewModel\\viewmodel_rus_ppsh_smg"
        cleaned = build_mod.clone_zero_fx_weapon_file(raw, {})
        texts = {"ppsh": cleaned}
        self.assertEqual(build_audit.audit_zero_fx([("weapon", "sp/ppsh")], texts, build_mod.VERIFIED_ALL_4_MAP_FX)["status"], "pass")
        self.assertNotIn("fx_muz_ppsh_view", cleaned)
        self.assertIn("viewmodel_rus_ppsh_smg", cleaned)
        self.assertTrue(set(box_weapons.BOX_CHAIN_FX) <= set(box_weapons.BOX_STOCK_FX))

    def test_closure_audit_checks_in_zone_imports_and_trusts_the_linker_for_linked_ones(self) -> None:
        inventory = build_audit.load_stock_inventory()
        refs = inventory["box_weapon_refs"]
        self.assertEqual(set(refs), {*box_weapons.all_import_weapons(), box_weapons.MONKEY_WEAPON})
        mod_assets = build_audit.mod_csv_assets(build_audit.parse_mod_csv("\n".join(box_weapons.mod_csv_lines())))
        result = build_audit.audit_box_weapon_closure(refs, mod_assets, inventory)
        self.assertEqual(result["status"], "pass", result["missing"][:5])
        # kar98k is precached from Shi No Numa's own zone: its references must be stock there.
        broken = {k: dict(v) for k, v in refs.items()}
        broken["kar98k"] = {**refs["kar98k"], "xmodel": [*refs["kar98k"]["xmodel"], "not_a_stock_model"]}
        failed = build_audit.audit_box_weapon_closure(broken, mod_assets, inventory)
        self.assertEqual(failed["status"], "fail")
        self.assertEqual({(m["map"], m["weapon"]) for m in failed["missing"]}, {(SHI_NO, "kar98k")})

    def test_engine_named_hud_materials_come_from_the_weapon_name_and_counter_clip(self) -> None:
        # #286: the engine draws the ammo counter with materials no weapon file names.
        tesla = "WEAPONFILE\\hudIcon\\hud_icon_double_barrel\\ammoCounterClip\\Shotgun\\clipSize\\3"
        self.assertEqual(
            box_weapons.engine_materials("tesla_gun", tesla),
            {"ammo_counter_tesla", *box_weapons.ENGINE_CLIP_COUNTER_MATERIALS},
        )
        self.assertNotIn("ammo_counter_tesla", box_weapons.weapon_file_refs(tesla)["material"])
        self.assertEqual(box_weapons.engine_materials("zombie_ppsh", "WEAPONFILE\\ammoCounterClip\\Beltfed"),
                         set(box_weapons.ENGINE_CLIP_COUNTER_MATERIALS))
        self.assertEqual(box_weapons.engine_materials("zombie_ppsh", "WEAPONFILE\\ammoCounterClip\\None"), set())
        self.assertEqual(box_weapons.engine_materials("zombie_ppsh", "WEAPONFILE\\hudIcon\\hud_icon_ppsh"), set())
        # The scoped Kar98k's scope overlay is a material field too.
        scoped = "WEAPONFILE\\adsOverlayShader\\scope_overlay_german\\adsOverlayShaderLowRes\\scope_overlay_german_lowres"
        self.assertEqual(box_weapons.weapon_file_refs(scoped)["material"], {"scope_overlay_german", "scope_overlay_german_lowres"})

    def test_runtime_sounds_include_notetrack_aliases(self) -> None:
        text = ("WEAPONFILE\\fireSound\\wpn_tesla_fire_npc\\notetrackSoundMap\\tesla_clip_in tesla_clip_in\n"
                "tesla_to_idle tesla_to_idle\\raiseSoundPlayer\\tesla_foley")
        self.assertEqual(box_weapons.weapon_runtime_sounds(text),
                         {"wpn_tesla_fire_npc", "tesla_clip_in", "tesla_to_idle", "tesla_foley"})

    def test_closure_audit_fails_on_an_engine_named_material_a_linked_import_lacks(self) -> None:
        # #286: the Wunderwaffe is linked, so the old audit trusted the linker, but the engine names its ammo
        # counter (ammo_counter_tesla) itself. Nacht's and Verruckt's stock zones lack it.
        inventory = build_audit.load_stock_inventory()
        refs = inventory["box_weapon_refs"]
        self.assertIn("ammo_counter_tesla", refs["tesla_gun"]["engine_material"])
        shipped = [line for line in box_weapons.mod_csv_lines()]
        self.assertIn("material,ammo_counter_tesla", shipped)
        without = [line for line in shipped if line != "material,ammo_counter_tesla"]
        sounds = {*box_weapons.BOX_SOUND_ALIASES, *box_weapons.MONKEY_SOUND_ALIASES}
        failed = build_audit.audit_box_weapon_closure(
            refs, build_audit.mod_csv_assets(build_audit.parse_mod_csv("\n".join(without))), inventory, mod_sound_aliases=sounds
        )
        self.assertEqual(failed["status"], "fail")
        self.assertEqual(
            {(m["map"], m["weapon"], m["kind"], m["name"]) for m in failed["missing"]},
            {(NACHT, "tesla_gun", "engine_material", "ammo_counter_tesla"),
             (VERRUCKT, "tesla_gun", "engine_material", "ammo_counter_tesla")},
        )
        self.assertIn("box weapon tesla_gun on nazi_zombie_prototype: missing engine_material 'ammo_counter_tesla'",
                      build_audit.audit_failure_summary({
                          "forbidden_symbols": {"findings": []}, "zero_fx": {"fx_entries": [], "weapon_fx_outside_stock_set": []},
                          "asset_closure": {"missing": []}, "box_weapon_closure": failed,
                      }))
        # Every import, all four maps: the shipped mod.csv and staged aliases resolve every runtime name.
        passed = build_audit.audit_box_weapon_closure(
            refs, build_audit.mod_csv_assets(build_audit.parse_mod_csv("\n".join(shipped))), inventory, mod_sound_aliases=sounds
        )
        self.assertEqual(passed["status"], "pass", passed["missing"][:5])

    def test_closure_audit_fails_on_an_alias_no_zone_or_staged_file_carries(self) -> None:
        inventory = build_audit.load_stock_inventory()
        refs = {k: dict(v) for k, v in inventory["box_weapon_refs"].items()}
        mod_assets = build_audit.mod_csv_assets(build_audit.parse_mod_csv("\n".join(box_weapons.mod_csv_lines())))
        # Unstaging the Wunderwaffe aliases leaves them on Shi No Numa and Der Riese (their own zones) only.
        unstaged = {*box_weapons.BOX_SOUND_ALIASES, *box_weapons.MONKEY_SOUND_ALIASES} - {"tesla_clip_in"}
        failed = build_audit.audit_box_weapon_closure(refs, mod_assets, inventory, mod_sound_aliases=unstaged)
        self.assertEqual(
            {(m["map"], m["name"]) for m in failed["missing"]},
            {(NACHT, "tesla_clip_in"), (VERRUCKT, "tesla_clip_in")},
        )
        refs["zombie_ppsh"] = {**refs["zombie_ppsh"], "sound": [*refs["zombie_ppsh"]["sound"], "not_a_stock_alias"]}
        staged = {*box_weapons.BOX_SOUND_ALIASES, *box_weapons.MONKEY_SOUND_ALIASES}
        failed = build_audit.audit_box_weapon_closure(refs, mod_assets, inventory, mod_sound_aliases=staged)
        self.assertEqual({(m["map"], m["weapon"], m["name"]) for m in failed["missing"]}, {(NACHT, "zombie_ppsh", "not_a_stock_alias")})

    def test_staged_sound_aliases_read_the_alias_files_first_column(self) -> None:
        files = {
            "soundaliases/bz_box_weapons.csv": "name,file,type\n# note\ntesla_clip_in,SFX/a.wav,streamed\n\nWPN_X,b.wav,\n",
            "maps/x.gsc": "tesla_foley,not,an alias file\n",
        }
        self.assertEqual(build_audit.staged_sound_aliases(files), {"tesla_clip_in", "wpn_x"})

    def test_import_copies_overlay_raw_for_the_link_and_are_restored(self) -> None:
        # linker_pc reads raw/ ahead of mods/<mod>/ for a stock file name, so the link-only zero-FX copies
        # overlay raw/weapons/sp during the link, under the raw/ui backup that survives a killed build.
        # The .iwd copies in weapons/sp are never the overlay source.
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw" / "weapons" / "sp"
            stage = root / "mods" / build_mod.MOD_NAME
            link = stage / box_weapons.BOX_LINK_DIR / "weapons" / "sp"
            raw.mkdir(parents=True)
            link.mkdir(parents=True)
            (stage / "weapons" / "sp").mkdir(parents=True)
            for name in ("springfield", "thompson"):
                (raw / name).write_text("stock")
                (link / name).write_text("zero-fx")
                (stage / "weapons" / "sp" / name).write_text("iwd-3x")
            backups = build_mod._overlay_staged_ui_into_raw(stage, root)
            self.assertEqual((raw / "springfield").read_text(), "zero-fx")
            self.assertEqual((raw / "thompson").read_text(), "stock")  # not an import
            self.assertTrue((root / build_mod.RAW_UI_BACKUP_NAME).is_file())
            self.assertEqual(build_mod._restore_raw_ui_overlay(backups), [])
            self.assertEqual((raw / "springfield").read_text(), "stock")
        with self.assertRaises(ValueError):
            build_mod._raw_ui_target(Path("/x"), "weapons/sp/sub/thompson")
        with self.assertRaises(ValueError):
            build_mod._raw_ui_target(Path("/x"), "weapons/mp/thompson")

    def test_loaded_wavs_overlay_raw_sound_trimmed_for_the_link_and_are_restored(self) -> None:
        # #281: linker_pc embeds a loaded wav as raw/ holds it, junk tail included (the stock zones hold the RIFF
        # body alone). The trimmed copy overlays raw/sound under the raw/ spelling for the link only.
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_wav = root / "raw" / "sound" / "SFX" / "weapon" / "tesla" / "new" / "wpn_tesla_fire_mn_lst.wav"
            raw_wav.parent.mkdir(parents=True)
            junk = riff_wav(tail=b"\xff" * 7)
            raw_wav.write_bytes(junk)
            stage = root / "mods" / build_mod.MOD_NAME
            link = stage / box_weapons.BOX_LINK_DIR / raw_wav.relative_to(root / "raw")
            link.parent.mkdir(parents=True)
            link.write_bytes(riff_wav())
            backups = build_mod._overlay_staged_ui_into_raw(stage, root)
            self.assertEqual(raw_wav.read_bytes(), riff_wav())
            self.assertEqual(build_mod._restore_raw_ui_overlay(backups), [])
            self.assertEqual(raw_wav.read_bytes(), junk)
        with self.assertRaises(ValueError):
            build_mod._raw_ui_target(Path("/x"), "sound/SFX/../../weapons/x.wav")
        with self.assertRaises(ValueError):
            build_mod._raw_ui_target(Path("/x"), "sound/SFX/notes.txt")

    def test_a_killed_builds_backup_restores_any_weapon_name(self) -> None:
        # Another branch's killed build may have overlaid a weapon outside today's import list; its
        # backup must still restore, or every later build ships that zero-FX copy.
        import base64
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw" / "weapons" / "sp"
            raw.mkdir(parents=True)
            (raw / "some_other_gun").write_text("zero-fx")
            files = {"weapons/sp/some_other_gun": {
                "stock": base64.b64encode(b"stock").decode("ascii"),
                "overlay": base64.b64encode(b"zero-fx").decode("ascii"),
            }}
            (root / build_mod.RAW_UI_BACKUP_NAME).write_text(
                json.dumps({"files": files, "sha256": build_mod._raw_ui_backup_digest(files)})
            )
            build_mod._recover_raw_ui_overlay(root)
            self.assertEqual((raw / "some_other_gun").read_text(), "stock")
            self.assertFalse((root / build_mod.RAW_UI_BACKUP_NAME).exists())

    def test_a_stale_main_override_iwd_is_removed_before_the_next_build(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stale = build_mod._link_override_iwd_path(root)
            stale.parent.mkdir(parents=True)
            stale.write_bytes(b"PK")
            build_mod._remove_stale_link_override_iwd(root)
            self.assertFalse(stale.exists())
            build_mod._remove_stale_link_override_iwd(root)  # nothing left: no error

    def test_retail_imports_go_into_a_link_only_override_iwd(self) -> None:
        import tempfile
        from zipfile import ZipFile

        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            link = stage / box_weapons.BOX_LINK_DIR / "weapons" / "sp"
            link.mkdir(parents=True)
            (stage / "weapons" / "sp").mkdir(parents=True)
            for name in (*box_weapons.BOX_RETAIL_WEAPONS, "zombie_ppsh"):
                (link / name).write_text("zero-fx")
                (stage / "weapons" / "sp" / name).write_text("iwd-3x")
            path = build_mod._write_link_override_iwd(stage, build_mod._link_override_iwd_path(stage / "tools"))
            self.assertEqual(path, stage / "tools" / "main" / "iw_zz_bz_box_link.iwd")
            with ZipFile(path) as archive:
                self.assertEqual(sorted(archive.namelist()), sorted(f"weapons/sp/{w}" for w in box_weapons.BOX_RETAIL_WEAPONS))
                self.assertEqual({archive.read(n) for n in archive.namelist()}, {b"zero-fx"})

    def _fake_ff(self, path: Path, *names: str) -> None:
        import struct
        import zlib

        path.parent.mkdir(parents=True, exist_ok=True)
        records = b"".join(struct.pack("<II", 32 if name.endswith(".gsc") else 26, 0xffffffff) for name in names)
        body = struct.pack("<4I", 0, 0, len(names), 0xffffffff if names else 0)
        body += records + b"\x00" + b"\x00".join(n.encode() for n in names) + b"\x00"
        path.write_bytes(b"IWff" + bytes(8) + zlib.compress(struct.pack("<I", len(body)) + bytes(32) + body))

    def _fake_raw_fx(self, root: Path) -> None:
        for fx in ("weapon/muzzleflashes/fx_kar98k", "env/electrical/fx_elec_short_oneshot", *box_weapons.BOX_STOCK_FX):
            (root / "raw" / "fx" / f"{fx}.efx").parent.mkdir(parents=True, exist_ok=True)
            (root / "raw" / "fx" / f"{fx}.efx").write_text("x")

    def test_build_fails_on_any_fx_outside_mod_ff_allowlist(self) -> None:
        # Every FX mod.ff carries costs a slot on each map, all-maps FX included (ADR-0012).
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fake_raw_fx(root)
            ff = root / "mod.ff"
            self._fake_ff(ff, "maps/_bz_box.gsc")
            self.assertEqual(build_mod.require_allowlisted_mod_ff_fx(ff, root)["status"], "pass")
            self._fake_ff(ff, *box_weapons.BOX_STOCK_FX)
            self.assertEqual(build_mod.require_allowlisted_mod_ff_fx(ff, root)["status"], "pass")
            for fx in ("env/electrical/fx_elec_short_oneshot", "weapon/muzzleflashes/fx_kar98k"):
                self._fake_ff(ff, fx)
                self.assertEqual(box_weapons.mod_ff_fx(ff, root), [fx])
                with self.assertRaises(RuntimeError):
                    build_mod.require_allowlisted_mod_ff_fx(ff, root)
            # An unnamed/custom sub-effect still occupies a slot even if absent from raw/fx.
            self._fake_ff(ff, *box_weapons.BOX_STOCK_FX, "custom/fx_not_in_raw")
            with self.assertRaisesRegex(RuntimeError, "FX table has 8 entries"):
                build_mod.require_allowlisted_mod_ff_fx(ff, root)
            self.assertEqual(build_mod.audit_mod_ff_fx(ff, root / "no_tools")["status"], "not_applicable")

    def test_loaded_sound_audit_counts_inline_wavs_and_enforces_every_map(self) -> None:
        import tempfile
        import zlib
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zone = root / "zone/english"
            zone.mkdir(parents=True)
            for map_name in MAPS:
                (zone / f"{map_name}.ff").touch()
            ff = zone / "mod.ff"
            # Two inline loaded wavs, and one embedded music RIFF without an adjacent wav name.
            blob = b"a.wav\x00RIFF\x00\x00\x00\x00WAVE"
            blob += b"b.wav\x00RIFF\x00\x00\x00\x00XWMA"
            blob += b"music.wav\x00junkRIFF\x00\x00\x00\x00WAVE"
            ff.write_bytes(b"IWff" + bytes(8) + zlib.compress(blob))
            stock = {map_name: {"loaded_sound": 1598} for map_name in MAPS}
            with patch.object(box_weapons, "stock_pool_counts", return_value=stock):
                self.assertEqual(build_mod.audit_loaded_sound_budget(ff, root)["status"], "pass")
                stock[VERRUCKT]["loaded_sound"] = 1599
                result = build_mod.audit_loaded_sound_budget(ff, root)
                self.assertEqual(result["added"], 2)
                self.assertEqual(result["status"], "fail")
                self.assertEqual(result["over_cap"], {VERRUCKT: 1601})

    def test_a_mod_ff_over_the_fx_baseline_is_never_published(self) -> None:
        import subprocess
        import tempfile
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools = root / "tools"
            self._fake_raw_fx(tools)
            stage = tools / "mods" / build_mod.MOD_NAME
            stage.mkdir(parents=True)
            (stage / "mod.csv").write_text("rawfile,maps/x.gsc\n")
            out = root / "dist"
            out.mkdir()
            (out / "mod.ff").write_bytes(b"older build")
            zone_out = tools / "zone" / "english" / "mod.ff"

            def fake_linker(*_args, **_kwargs):
                self._fake_ff(zone_out, "weapon/muzzleflashes/fx_kar98k")
                return subprocess.CompletedProcess([], 0, stdout="")

            with patch.object(build_mod.subprocess, "run", side_effect=fake_linker):
                with self.assertRaises(RuntimeError):
                    build_mod.run_linker(tools, root, root, out_dir=out)
            self.assertFalse((out / "mod.ff").exists())  # neither the new one nor a stale one
            self.assertFalse(build_mod._link_override_iwd_path(tools).exists())

    def test_chain_fx_are_explicitly_shipped(self) -> None:
        lines = box_weapons.mod_csv_lines()
        for fx in box_weapons.BOX_CHAIN_FX:
            self.assertIn(f"fx,{fx}", lines)

    def test_only_tesla_link_keeps_tesla_weapon_fx(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            (raw / "weapons/sp").mkdir(parents=True)
            text = (
                r"WEAPONFILE\maxAmmo\15\viewFlashEffect\weapon/muzzleflashes/fx_tesla_view"
                r"\worldFlashEffect\weapon/muzzleflashes/fx_tesla_world"
                r"\projTrailEffect\maps/zombie/fx_zombie_tesla_electric_bolt"
                r"\shellEjectEffect\weapon/shellejects/fx_ppsh"
            )
            for weapon in ("tesla_gun", "zombie_ppsh"):
                (raw / "weapons/sp" / weapon).write_text(text)
                fields = dict(build_mod.parse_weapon_file(build_mod.box_link_weapon_text(raw, root, weapon, {})))
                expected = box_weapons.BOX_TESLA_WEAPON_FX if weapon == "tesla_gun" else ()
                self.assertEqual({v for k, v in fields.items() if k.endswith("Effect") and v}, set(expected))

class TestStreamedWavs(unittest.TestCase):
    """#281: the engine refuses a streamed wav whose size disagrees with its RIFF header
    ("Invalid file (incorrect length)"). The Mod Tools Wunderwaffe wavs carry junk after their RIFF body."""

    def test_a_retail_shaped_wav_has_no_problems(self) -> None:
        self.assertEqual(streamed_wav.streamed_wav_problems(riff_wav()), [])  # MS-ADPCM in WAVE
        self.assertEqual(streamed_wav.streamed_wav_problems(riff_wav(tag=1, block_align=2, data_size=200)), [])  # PCM
        # The engine streams no WMA: every retail XWMA file is loaded, and a streamed one is refused live (#281).
        self.assertEqual(
            streamed_wav.streamed_wav_problems(riff_wav(b"XWMA", 0x161, block_align=2230, data_size=4460)),
            ["RIFF form b'XWMA' is not WAVE (the engine streams no XWMA)"],
        )

    def test_trailing_junk_is_an_incorrect_length_and_trimming_fixes_it(self) -> None:
        good = riff_wav()
        junk = riff_wav(tail=b"\xff" * 7)  # tesla_clip_in.wav: 7,081 bytes, header says 7,074
        self.assertEqual(len(junk), len(good) + 7)
        self.assertEqual(
            streamed_wav.streamed_wav_problems(junk), [f"RIFF length {len(good)} != file size {len(good) + 7}"]
        )
        self.assertEqual(streamed_wav.trim_to_riff_length(junk), good)
        # A 223-byte tail (wpn_tesla_flux_l.wav) trims the same way; a clean file is left alone.
        self.assertEqual(streamed_wav.trim_to_riff_length(riff_wav(tail=bytes(223))), good)
        self.assertIs(streamed_wav.trim_to_riff_length(good), good)

    def test_truncated_or_foreign_files_are_refused_and_never_padded(self) -> None:
        good = riff_wav()
        short = good[:-100]
        self.assertEqual(streamed_wav.trim_to_riff_length(short), short)
        problems = streamed_wav.streamed_wav_problems(short)
        self.assertIn(f"RIFF length {len(good)} != file size {len(short)}", problems)
        self.assertTrue(any("past the RIFF end" in p for p in problems), problems)
        self.assertEqual(streamed_wav.streamed_wav_problems(b"OggS" + bytes(40)), ["not a RIFF file"])
        self.assertEqual(
            streamed_wav.streamed_wav_problems(riff_wav(b"AVI ")), ["RIFF form b'AVI ' is not WAVE (the engine streams no XWMA)"]
        )
        self.assertEqual(
            streamed_wav.streamed_wav_problems(riff_wav(tag=0x55)), ["format tag 0x55 is not streamed in a WAVE file"]
        )
        self.assertEqual(
            streamed_wav.streamed_wav_problems(riff_wav(tag=0x161)), ["format tag 0x161 is not streamed in a WAVE file"]
        )
        self.assertEqual(
            streamed_wav.streamed_wav_problems(riff_wav(data_size=100)), ["data chunk (100 bytes) is not a whole number of 262-byte blocks"]
        )

    def test_audit_fails_on_any_staged_wav_off_its_riff_length(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            ok = stage / "sound" / "SFX" / "Weapon" / "tesla" / "reload" / "tesla_clip_in.wav"
            ok.parent.mkdir(parents=True)
            ok.write_bytes(riff_wav())
            self.assertEqual(build_audit.audit_streamed_sounds(stage), {"status": "pass", "checked": 1, "findings": []})
            bad = ok.with_name("tesla_handle_release.wav")
            bad.write_bytes(riff_wav(tail=b"\xff" * 7))
            result = build_audit.audit_streamed_sounds(stage)
            self.assertEqual(result["status"], "fail")
            self.assertEqual([f["file"] for f in result["findings"]], ["sound/SFX/Weapon/tesla/reload/tesla_handle_release.wav"])
            summary = build_audit.audit_failure_summary(
                {"forbidden_symbols": {"findings": []}, "zero_fx": {"fx_entries": [], "weapon_fx_outside_stock_set": []},
                 "asset_closure": {"missing": []}, "streamed_sounds": result}
            )
            self.assertIn("streamed wav sound/SFX/Weapon/tesla/reload/tesla_handle_release.wav: RIFF length", summary)
        with tempfile.TemporaryDirectory() as tmp:  # no streamed sounds staged at all
            self.assertEqual(build_audit.audit_streamed_sounds(Path(tmp))["status"], "pass")


class TestStageModFilesKeepsTheIwdWeapons(unittest.TestCase):
    """Review B1: the full stage_mod_files() sequence must not let the link-only zero-FX box copies replace
    the ADR-0005 weapons/sp files (3x maxAmmo, stock FX) that waw_gauntlet.iwd ships."""

    NINE = (
        "tesla_gun", "zombie_ppsh", "zombie_type100_smg", "zombie_type99_rifle", "zombie_type99_rifle_upgraded",
        "springfield", "bar_bipod", "kar98k_scoped_zombie", "zombie_doublebarrel_sawed",
    )
    FLASH = "weapon/muzzleflashes/fx_box_test_view"

    def _fake_tools(self, tools: Path) -> None:
        import generate_bz_weapon_models as bz_models

        raw = tools / "raw"
        for sub in ("weapons/sp", "xmodel", "xanim", "materials", "soundaliases", "sound"):
            (raw / sub).mkdir(parents=True, exist_ok=True)
        for weapon in {*box_weapons.linked_weapons(), *self.NINE}:
            base = build_mod.STOCK_3X_AMMO_WEAPONS.get(weapon, 7)
            (raw / "weapons" / "sp" / weapon).write_text(
                f"WEAPONFILE\\displayName\\{weapon}\\maxAmmo\\{base}\\viewFlashEffect\\{self.FLASH}"
                f"\\worldFlashEffect\\misc/fx_zombie_bloodsplat\\viewModel\\viewmodel_{weapon}",
                encoding="latin1",
            )
        for name in (*box_weapons.BOX_XMODELS, *box_weapons.MONKEY_XMODELS, *bz_models.ALL_CUSTOM_XMODELS):
            (raw / "xmodel" / name).write_bytes(b"x")
        # The staged Gauntlet Roguelite script needs its Perk Machine xmodels and images (stand-ins here).
        for name in build_mod.bz_vending_reskin.VENDING_XMODELS:
            (raw / "xmodel" / name).write_bytes(b"x")
        (raw / "images").mkdir(parents=True, exist_ok=True)
        for img in build_mod.bz_vending_reskin.VENDING_IMAGES:
            (raw / "images" / f"{img}.iwi").write_bytes(b"IWi")
        for name in (*box_weapons.BOX_XANIMS, *box_weapons.MONKEY_XANIMS):
            (raw / "xanim" / name).write_bytes(b"x")
        for name in (*box_weapons.BOX_MATERIALS, *box_weapons.MONKEY_MATERIALS):
            (raw / "materials" / name).write_bytes(b"x")
        for name in (*box_weapons.BOX_STOCK_FX, *box_weapons.MONKEY_FX):
            fx = raw / "fx" / f"{name}.efx"
            fx.parent.mkdir(parents=True, exist_ok=True)
            fx.write_text("stock fx")
        aliases = (*box_weapons.BOX_SOUND_ALIASES, *box_weapons.MONKEY_SOUND_ALIASES)
        rows = "".join(f"{a},SFX\\box\\{a}.wav,,all_sp\n" for a in aliases)
        (raw / "soundaliases" / "dlc_share.csv").write_text("name,file,type,loadspec\n" + rows, encoding="latin1")
        for alias in aliases:
            wav = raw / "sound" / "SFX" / "box" / f"{alias}.wav"
            wav.parent.mkdir(parents=True, exist_ok=True)
            wav.write_bytes(riff_wav(tail=b"\xff" * 7))  # the Mod Tools copies carry junk (#281)
        # #398: the Mod Tools' bad extract of the Monkey Bomb animtree (the tree, a NUL, then zone bytes).
        (raw / "animtrees").mkdir(parents=True, exist_ok=True)
        (raw / "animtrees" / "zombie_cymbal_monkey.atr").write_bytes(b"o_monkey_bomb\x00\xff\xff\xffmp/zombiemode.csv")

    def _stage(self, root: Path, element_weapons: list[str]) -> Path:
        from contextlib import ExitStack
        from unittest.mock import patch

        with ExitStack() as stack:
            for target, kwargs in (
                ("STOCK_MAPS", {"new": ()}),
                ("extract_stock_script", {"return_value": b""}),
                ("try_extract_stock_script", {"return_value": None}),
                ("inject_zombiemode_score_hooks", {"return_value": b""}),
                ("inject_laststand_hooks", {"return_value": b""}),
                ("check_callbackglobal_override_applies_damage", {"side_effect": lambda b: b}),
                ("require_override_applies_damage", {"return_value": None}),
                ("patch_sumpf_solo_hit", {"side_effect": lambda b, rel: b}),
                ("check_gameskill_regen_fills_max_health", {"side_effect": lambda b: b}),
                ("apply_bz_menu_patches", {}),
                ("resolve_git_short_sha", {"return_value": "abc1234"}),
                ("stage_bz_element_weapons", {"return_value": list(element_weapons)}),
                ("stage_bz_pap_variant_weapons", {"return_value": []}),
                ("stage_bz_special_item_weapons", {"return_value": []}),
                ("stage_bz_offhand_weapons", {"return_value": []}),
            ):
                stack.enter_context(patch.object(build_mod, target, **kwargs))

            def stage_stock_menus(tools_root, stage_dir):
                for filename, menus in build_mod.FRONTEND_BEACON_MENUS.items():
                    if filename == "pc_gamesetup_coop.menu":
                        continue
                    body = "\n".join(f'menuDef {{ name {name} onOpen {{ exec "stock"; }} }}' for name in menus)
                    (stage_dir / "ui" / filename).write_text("{\n" + body + "\n}", encoding="ascii")

            stack.enter_context(patch("verify_hud_menus.stage_patched_menus", side_effect=stage_stock_menus))
            return build_mod.stage_mod_files(root / "tools", root / "steam", profile=build_mod.PROFILE_RELEASE)

    def test_no_staged_bz_weapons_with_real_mod_tools_fails_the_build(self) -> None:
        # Review N5: the GSC precaches the imports whatever happened at staging.
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fake_tools(root / "tools")
            with self.assertRaisesRegex(RuntimeError, "Mystery Box imports"):
                self._stage(root, [])

    def test_iwd_weapons_keep_3x_ammo_and_fx_while_link_copies_are_zero_fx(self) -> None:
        import shutil
        import tempfile
        from contextlib import ExitStack
        from unittest.mock import patch
        from zipfile import ZipFile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fake_tools(root / "tools")
            stage = self._stage(root, ["weapons/sp/bz_acid_sprayer"])
            iwd = build_mod.build_iwd(stage, out_dir=root / "dist")

            def fields(text: str) -> dict[str, str]:
                return dict(build_mod.parse_weapon_file(text))

            link_dir = stage / box_weapons.BOX_LINK_DIR / "weapons" / "sp"
            with ZipFile(iwd) as archive:
                names = set(archive.namelist())
                self.assertFalse([n for n in names if box_weapons.BOX_LINK_DIR in n], "link copies must not ship")
                for weapon in self.NINE:
                    with self.subTest(weapon=weapon):
                        three_x = str(build_mod.STOCK_3X_AMMO_WEAPONS[weapon] * 3)
                        shipped = fields(archive.read(f"weapons/sp/{weapon}").decode("latin1"))
                        self.assertEqual(shipped["maxAmmo"], three_x)
                        self.assertEqual(shipped["viewFlashEffect"], self.FLASH)
                        if weapon in box_weapons.linked_weapons():
                            linked = fields((link_dir / weapon).read_text(encoding="latin1"))
                            self.assertEqual(linked["maxAmmo"], three_x)
                            self.assertEqual(linked["viewFlashEffect"], "")
                            self.assertEqual(linked["worldFlashEffect"], "misc/fx_zombie_bloodsplat")  # all-maps FX kept
            # #281: the loaded aliases' wavs go to the link-only folder, trimmed, never into the .iwd.
            for alias in box_weapons.BOX_LOADED_SOUND_ALIASES:
                self.assertEqual(
                    (stage / box_weapons.BOX_LINK_DIR / "sound" / "SFX" / "box" / f"{alias}.wav").read_bytes(), riff_wav()
                )
            staged_csv = (stage / "mod.csv").read_text(encoding="latin1")
            for weapon in box_weapons.linked_weapons():
                self.assertIn(f"weapon,sp/{weapon}", staged_csv)
            # #398: the Monkey Bomb's own alias file and the clean animtree are staged; its song stays loaded.
            self.assertIn("sound,bz_monkey,,all_sp", staged_csv)
            self.assertIn("rawfile,animtrees/zombie_cymbal_monkey.atr", staged_csv)
            self.assertEqual((stage / "animtrees" / "zombie_cymbal_monkey.atr").read_bytes(), b"o_monkey_bomb")
            self.assertEqual(
                (stage / box_weapons.BOX_LINK_DIR / "sound" / "SFX" / "box" / "monkey_song.wav").read_bytes(), riff_wav()
            )
            monkey_csv = (stage / "soundaliases" / "bz_monkey.csv").read_text(encoding="latin1")
            self.assertIn("monkey_song,SFX\\box\\monkey_song.wav,,all_sp", monkey_csv)
            self.assertIn("monk_cymb_1,SFX\\box\\monk_cymb_1.wav,streamed,all_sp", monkey_csv)
            # #281: every streamed wav ships cut to its RIFF length, stored, and passes the pre-link audit.
            self.assertEqual(build_audit.audit_streamed_sounds(stage)["status"], "pass")
            with ZipFile(iwd) as archive:
                for alias in box_weapons.BOX_SOUND_ALIASES:
                    with self.subTest(wav=alias):
                        if alias in box_weapons.BOX_LOADED_SOUND_ALIASES:  # loaded: the linker puts it in mod.ff
                            self.assertNotIn(f"sound/SFX/box/{alias}.wav", archive.namelist())
                            continue
                        info = archive.getinfo(f"sound/SFX/box/{alias}.wav")
                        self.assertEqual(archive.read(info), riff_wav())
                        self.assertEqual(info.compress_type, 0)  # ZIP_STORED: the engine streams from the file
            shutil.rmtree(root)


if __name__ == "__main__":
    unittest.main()
