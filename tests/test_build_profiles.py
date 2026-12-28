"""Offline contracts for build profiles, the test seam, build audits, the dist manifest, and fingerprints (#138)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import unittest
from argparse import Namespace
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import sys

from tests.gsc_runtime import FakeDvarStore, GscRuntime, GscStruct, UNDEFINED

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_audit  # noqa: E402
import build_mod  # noqa: E402
import preflight_fingerprint  # noqa: E402
import smoke_verify  # noqa: E402
import verify_hud_menus  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
MOD_ROOT = REPO_ROOT / "mod"
TEST_SEAM = MOD_ROOT / "maps" / "_bz_test_seam.gsc"
RELEASE_SEAM = MOD_ROOT / "profiles" / "release" / "maps" / "_bz_test_seam.gsc"
SEAM_MODULE = "maps/_bz_test_seam"
FUNC_DEF_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)\s*$", re.MULTILINE)
DVAR_CALL_RE = re.compile(r"\b(?:Get|Set)Dvar(?:Int|Float|Bool)?\s*\(", re.IGNORECASE)

# Every knob a verifier sets, with a value that differs from the production default.
TEST_DVARS = {
    "gauntlet_test_force_coop": "1",
    "gauntlet_test_target_round": "3",
    "gauntlet_test_banner_delay": "0.5",
    "gauntlet_test_prep_duration": "2",
    "gauntlet_test_autoclear": "1",
    "gauntlet_test_stage_span": "1",
    "gauntlet_test_cycle_order": "nazi_zombie_factory,nazi_zombie_sumpf,nazi_zombie_asylum,nazi_zombie_prototype",
    "gauntlet_test_next_cycle_order": "nazi_zombie_sumpf,nazi_zombie_factory,nazi_zombie_asylum,nazi_zombie_prototype",
    "gauntlet_test_grant_perks": "specialty_armorvest",
    "gauntlet_test_summary_delay": "1.5",
    "gauntlet_test_force_wipe": "1",
    "gauntlet_test_wipe_round": "4",
    "bz_test_p2_selftest": "1",
    "bz_test_p3_selftest": "1",
    "bz_test_coop_selftest": "1",
}


def _seam_functions(path: Path) -> dict[str, str]:
    text = build_audit.strip_comments(path.read_text(encoding="ascii"))
    return {m.group(1): m.group(2).strip() for m in FUNC_DEF_RE.finditer(text)}


# Knob consumers exercised through the seam. The offline runtime cannot parse all of
# _gauntlet_mode/_gauntlet_wipe, so only these whole functions are lifted out verbatim.
SEAM_CONSUMERS = {
    "_gauntlet_mode": ("resolve_effective_target_round", "resolve_banner_delay", "resolve_prep_phase_duration"),
    "_gauntlet_wipe": ("resolve_summary_delay", "should_trigger_test_wipe"),
}


def _lift_functions(source: str, names: tuple[str, ...]) -> str:
    out = []
    for name in names:
        start = re.search(rf"^{name}\s*\(", source, re.MULTILINE)
        assert start is not None, name
        open_idx = source.index("{", start.end())
        depth, i = 0, open_idx
        while True:
            depth += {"{": 1, "}": -1}.get(source[i], 0)
            if depth == 0:
                break
            i += 1
        out.append(source[start.start() : i + 1])
    return "\n\n".join(out) + "\n"


def _seam_mod_root(tmp: Path, seam: Path) -> Path:
    """A mod root holding the given seam variant, _gauntlet_state, and the lifted knob consumers."""
    root = tmp / seam.parent.parent.name
    (root / "maps").mkdir(parents=True)
    shutil.copy2(seam, root / "maps" / "_bz_test_seam.gsc")
    for module in ("_gauntlet_state", "_gauntlet_rules"):
        shutil.copy2(MOD_ROOT / "maps" / f"{module}.gsc", root / "maps" / f"{module}.gsc")
    for module, names in SEAM_CONSUMERS.items():
        source = (MOD_ROOT / "maps" / f"{module}.gsc").read_text(encoding="latin1")
        (root / "maps" / f"{module}.gsc").write_text(_lift_functions(source, names), encoding="latin1")
    return root


def _dvars(values: dict[str, str]) -> FakeDvarStore:
    store = FakeDvarStore()
    for name, value in values.items():
        store.set(name, value)
    return store


class TestTestSeam(unittest.TestCase):
    def test_release_stub_defines_exactly_the_test_seam_functions(self) -> None:
        test_funcs = _seam_functions(TEST_SEAM)
        release_funcs = _seam_functions(RELEASE_SEAM)
        self.assertGreaterEqual(len(test_funcs), 16)
        self.assertEqual(release_funcs, test_funcs)

    def test_release_stub_reads_no_dvars_and_links_no_selftest(self) -> None:
        text = build_audit.strip_comments(RELEASE_SEAM.read_text(encoding="ascii"))
        self.assertIsNone(DVAR_CALL_RE.search(text))
        self.assertNotIn("_bz_selftest", RELEASE_SEAM.read_text(encoding="ascii"))
        self.assertNotRegex(text, r'"[A-Za-z0-9_]*_test_[A-Za-z0-9_]*"')
        self.assertTrue(RELEASE_SEAM.read_bytes().isascii())

    def test_no_test_dvar_reads_outside_the_seam_and_selftest(self) -> None:
        offenders = []
        for path in sorted((MOD_ROOT / "maps").glob("*.gsc")):
            if path.name in ("_bz_test_seam.gsc", "_bz_selftest.gsc"):
                continue
            code = build_audit.strip_comments(path.read_text(encoding="latin1"))
            for m in re.finditer(r'\b(?:Get|Set)Dvar(?:Int|Float|Bool)?\s*\(\s*"([A-Za-z0-9_]*_test_[A-Za-z0-9_]*)"', code, re.I):
                offenders.append(f"{path.name}: {m.group(1)}")
            if "maps\\_bz_selftest::" in code:
                offenders.append(f"{path.name}: calls maps\\_bz_selftest directly")
        self.assertEqual(offenders, [])

    def test_injected_stock_hooks_read_test_switches_through_the_seam(self) -> None:
        stock = b"main()\n{\n\tmaps\\_zombiemode::main(\"spawners\");\n}\n"
        patched = build_mod.inject_map_hooks(
            stock,
            "nazi_zombie_factory",
            rewire_dogs_module="_zombiemode_dogs_bz_factory",
            rewire_powerups_module="_zombiemode_powerups_bz_factory",
        ).decode("latin1")
        self.assertIn("maps\\_bz_test_seam::bz_test_coop_selftest()", patched)
        self.assertIn("maps\\_bz_test_seam::bz_test_p2_selftest()", patched)
        self.assertNotRegex(patched, r'GetDvar\w*\(\s*"bz_test_')

    def test_test_seam_reads_every_knob(self) -> None:
        gsc = GscRuntime(MOD_ROOT, _dvars(TEST_DVARS))
        self.assertEqual(gsc.call(SEAM_MODULE, "bz_test_seam_profile"), "test")
        self.assertTrue(gsc.call(SEAM_MODULE, "gauntlet_test_force_coop"))
        self.assertEqual(gsc.call(SEAM_MODULE, "gauntlet_test_target_round"), 3)
        self.assertEqual(gsc.call(SEAM_MODULE, "gauntlet_test_stage_span"), 1)
        self.assertTrue(gsc.call(SEAM_MODULE, "bz_test_p3_selftest"))
        # The grant-perks knob is consumed once.
        self.assertEqual(gsc.call(SEAM_MODULE, "gauntlet_test_take_grant_perks"), "specialty_armorvest")
        self.assertEqual(gsc.call(SEAM_MODULE, "gauntlet_test_take_grant_perks"), "")

    def test_shop_observation_is_private_test_profile_only(self):
        # Same real purchase seam called by stock wall/refill and box debit.
        with TemporaryDirectory() as tmp:
            dvars = _dvars({"bz_enabled": 1})
            test = GscRuntime(_seam_mod_root(Path(tmp), TEST_SEAM), dvars)
            player = GscStruct()
            test.call(SEAM_MODULE, "bz_test_observe_shop", player, "zombie_kar98k:gun", -1)
            test.call(SEAM_MODULE, "bz_test_observe_shop", player, "box:spin", 950)
            self.assertEqual(player.get_field("bz_shop_serial"), 2)
            self.assertEqual(player.get_field("bz_shop_target"), "box:spin")
            self.assertEqual(player.get_field("bz_shop_cost"), 950)
        with TemporaryDirectory() as tmp:
            release = GscRuntime(_seam_mod_root(Path(tmp), RELEASE_SEAM), dvars)
            player = GscStruct()
            release.call(SEAM_MODULE, "bz_test_observe_shop", player, "box:spin", 950)
            self.assertIs(player.get_field("bz_shop_serial"), UNDEFINED)

    def test_release_seam_keeps_production_defaults_with_every_knob_set(self) -> None:
        stage_info = GscStruct()
        stage_info.set_field("target_round", 6)
        stage_info.set_field("prep_duration", 20)
        with TemporaryDirectory() as tmp:
            release = GscRuntime(_seam_mod_root(Path(tmp), RELEASE_SEAM), _dvars(TEST_DVARS))
            test = GscRuntime(_seam_mod_root(Path(tmp), TEST_SEAM), _dvars(TEST_DVARS))
            self.assertEqual(release.call(SEAM_MODULE, "bz_test_seam_profile"), "release")
            self.assertEqual(release.call("maps/_gauntlet_mode", "resolve_effective_target_round", stage_info), 6)
            self.assertEqual(release.call("maps/_gauntlet_mode", "resolve_banner_delay"), 5.0)
            self.assertEqual(release.call("maps/_gauntlet_mode", "resolve_prep_phase_duration", stage_info), 20)
            self.assertEqual(release.call("maps/_gauntlet_wipe", "resolve_summary_delay"), 6.0)
            self.assertFalse(release.call("maps/_gauntlet_wipe", "should_trigger_test_wipe", 9))
            self.assertIs(release.call("maps/_gauntlet_state", "resolve_stage_span_override", UNDEFINED), UNDEFINED)
            self.assertEqual(release.call(SEAM_MODULE, "gauntlet_test_take_grant_perks"), "")
            self.assertEqual(release.dvars.get("gauntlet_test_grant_perks"), "specialty_armorvest")
            self.assertFalse(release.call(SEAM_MODULE, "bz_test_coop_selftest"))
            self.assertIs(release.call(SEAM_MODULE, "bz_test_start_selftests"), UNDEFINED)

            # Same calls through the test seam honor the knobs (worked example literals).
            self._assert_test_knobs(test, stage_info)

    def _assert_test_knobs(self, test: GscRuntime, stage_info: GscStruct) -> None:
        self.assertEqual(test.call("maps/_gauntlet_mode", "resolve_effective_target_round", stage_info), 3)
        self.assertEqual(test.call("maps/_gauntlet_mode", "resolve_banner_delay"), 0.5)
        self.assertEqual(test.call("maps/_gauntlet_mode", "resolve_prep_phase_duration", stage_info), 2)
        self.assertEqual(test.call("maps/_gauntlet_wipe", "resolve_summary_delay"), 1.5)
        self.assertTrue(test.call("maps/_gauntlet_wipe", "should_trigger_test_wipe", 4))
        self.assertFalse(test.call("maps/_gauntlet_wipe", "should_trigger_test_wipe", 3))
        self.assertEqual(test.call("maps/_gauntlet_state", "resolve_stage_span_override", UNDEFINED), 1)


class TestReleaseStaging(unittest.TestCase):
    """stage_mod_files() per profile with Steam extraction stubbed out (as in test_bz_build_parity)."""

    def _stage(self, root: Path, profile: str) -> Path:
        def stage_stock_fixture(tools_root, stage_dir):
            for filename, names in build_mod.FRONTEND_BEACON_MENUS.items():
                if filename == "pc_gamesetup_coop.menu":
                    continue
                body = "\n".join(f'menuDef {{ name {name} onOpen {{ exec "stock"; }} }}' for name in names)
                (stage_dir / "ui" / filename).write_text("{\n" + body + "\n}", encoding="ascii")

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
            ):
                stack.enter_context(patch.object(build_mod, target, **kwargs))
            stack.enter_context(patch("verify_hud_menus.stage_patched_menus", side_effect=stage_stock_fixture))
            stack.enter_context(patch.object(build_mod, "DIST_DIR", root / "dist" / build_mod.MOD_NAME))
            # The staged Gauntlet Roguelite script needs its Perk Machine xmodels and images (stand-ins here).
            (xm_dir := root / "tools" / "raw" / "xmodel").mkdir(parents=True, exist_ok=True)
            for xm in build_mod.bz_vending_reskin.VENDING_XMODELS:
                (xm_dir / xm).write_bytes(b"xmodel")
            (img_dir := xm_dir.parent / "images").mkdir(exist_ok=True)
            for img in build_mod.bz_vending_reskin.VENDING_IMAGES:
                (img_dir / f"{img}.iwi").write_bytes(b"IWi")
            stage = build_mod.stage_mod_files(root / "tools", root / "steam", profile=profile)
            snapshot = root / f"stage_{profile}"
            shutil.copytree(stage, snapshot)
            build_mod.build_iwd(stage, out_dir=root / "dist" / profile / build_mod.MOD_NAME)
        return snapshot

    def test_agent_field_packing_round_trips_every_label(self) -> None:
        source = (MOD_ROOT / "maps/_bzt_agent.gsc").read_bytes()
        packed = build_mod.pack_agent_fields(source)
        token = rb'GetSubStr\( "([a-zA-Z0-9_;=]+)", (\d+), (\d+) \)'
        labels = re.findall(token, packed)
        self.assertGreater(len(labels), 200)
        self.assertLess(len({block for block, _, _ in labels}), 40)
        restored = re.sub(token, lambda m: b'"' + m[1][int(m[2]):int(m[3])] + b'"', packed)
        self.assertEqual(restored, source)
        self.assertEqual(packed.count(b"\n"), source.count(b"\n"))

    def test_factory_chase_only_redirects_the_marked_actor_before_window_selection(self) -> None:
        source = 'zombie_think()\r\n{\r\n    self endon( "death" );\r\n    select_window();\r\n}'
        staged = build_mod.inject_factory_test_chase(source)
        self.assertLess(staged.index('self endon'), staged.index('IsDefined( self.bzt_combat_chaser )'))
        self.assertLess(staged.index('while ( self.bzt_combat_chaser == "ready" )'), staged.index("zombie_setup_attack_properties()"))
        self.assertLess(staged.index("self thread find_flesh()"), staged.index("select_window()"))
        for invalid in ("", source + "\n" + source, staged):
            with self.assertRaises(ValueError):
                build_mod.inject_factory_test_chase(invalid)

    def test_release_drops_selftest_and_swaps_the_seam(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            release = self._stage(root, build_mod.PROFILE_RELEASE)
            test = self._stage(root, build_mod.PROFILE_TEST)

            def files(stage: Path) -> set[str]:
                return {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}

            self.assertEqual(files(test) - files(release), {
                "maps/_bz_selftest.gsc", "maps/_bzt_agent.gsc", "maps/_bzt_menu_lab.gsc",
            })
            self.assertEqual(files(release) - files(test), set())
            self.assertNotIn("profiles/release/maps/_bz_test_seam.gsc", files(test))
            self.assertEqual((release / "maps/_bz_test_seam.gsc").read_bytes(), RELEASE_SEAM.read_bytes())
            self.assertEqual((test / "maps/_bz_test_seam.gsc").read_bytes(), TEST_SEAM.read_bytes())

            release_csv = (release / "mod.csv").read_text(encoding="latin1")
            entries = build_audit.parse_mod_csv(release_csv)
            self.assertIn(("rawfile", "maps/_bz_test_seam.gsc"), entries)
            self.assertFalse([e for e in entries if re.search(r"_bz_selftest|_bzt_", e[1], re.I)])
            self.assertFalse([e for e in entries if e[0] == "fx"])
            test_entries = build_audit.parse_mod_csv((test / "mod.csv").read_text(encoding="latin1"))
            self.assertIn(("rawfile", "maps/_bz_selftest.gsc"), test_entries)
            self.assertIn(("rawfile", "maps/_bzt_agent.gsc"), test_entries)
            self.assertIn(("rawfile", "maps/_bzt_menu_lab.gsc"), test_entries)

            with ZipFile(root / "dist/release" / build_mod.MOD_NAME / f"{build_mod.MOD_NAME}.iwd") as zf:
                names = zf.namelist()
                self.assertNotIn("maps/_bz_selftest.gsc", names)
                self.assertNotIn("maps/_bzt_agent.gsc", names)
                self.assertFalse([n for n in names if build_audit.is_release_excluded(n)])
                for name in names:
                    if name.endswith((".gsc", ".csc")):
                        code = build_audit.strip_comments(zf.read(name).decode("latin1"))
                        self.assertNotRegex(code, r"_bz_selftest|_bzt_", name)
                        self.assertNotRegex(code, r'"(?:gauntlet|bz)_test_[A-Za-z0-9_]*"', name)
            with ZipFile(root / "dist/test" / build_mod.MOD_NAME / f"{build_mod.MOD_NAME}.iwd") as zf:
                self.assertIn("maps/_bz_selftest.gsc", zf.namelist())
                self.assertIn("maps/_bzt_menu_lab.gsc", zf.namelist())

            owned = build_mod.owned_mod_relpaths(build_mod.PROFILE_RELEASE)
            audits = build_audit.run_staged_audits(
                release, "release", build_mod.VERIFIED_ALL_4_MAP_FX, build_audit.load_stock_inventory(), owned=owned
            )
            self.assertEqual(audits["forbidden_symbols"], {"status": "pass", "findings": []})
            self.assertEqual(audits["zero_fx"]["status"], "pass")
            # The same audit catches the test build's selftest module and knobs.
            test_audit = build_audit.audit_forbidden_symbols(build_audit.read_staged_text_files(test), owned)
            kinds = {(f["file"], f["kind"]) for f in test_audit}
            self.assertIn(("maps/_bz_selftest.gsc", "excluded_path"), kinds)
            self.assertIn(("maps/_bzt_agent.gsc", "excluded_path"), kinds)
            self.assertIn(("maps/_bz_test_seam.gsc", "test_dvar"), kinds)
            self.assertIn(("mod.csv", "forbidden_symbol"), kinds)

    def test_beacons_are_test_only_and_both_profiles_stamp_parity(self) -> None:
        with TemporaryDirectory() as tmp:
            ids = set()
            for profile in (build_mod.PROFILE_RELEASE, build_mod.PROFILE_TEST):
                stage = self._stage(Path(tmp), profile)
                for filename, names in build_mod.FRONTEND_BEACON_MENUS.items():
                    source = (stage / "ui" / filename).read_text(encoding="latin1")
                    self.assertEqual(verify_hud_menus.validate_menu_braces(source), [])
                    if filename in ("systemlink_lobby.menu", "xboxlive_lobby.menu"):
                        name = names[0]
                        self.assertEqual(source.count(f'set gauntlet_lobby_arrival {name};'), 1)
                        self.assertIn('execOnDvarStringValue "gauntlet_lobby_arrival" awaiting', source)
                        self.assertIn("gauntlet_pending_transition; gauntlet_run_id;", source)
                        self.assertNotIn("set gauntlet_pending_transition", source)
                    else:
                        self.assertNotIn("gauntlet_lobby_arrival", source)
                    if profile == build_mod.PROFILE_TEST:
                        for name in names:
                            self.assertIn(f'setdvar bzt_menu "{name}";', source)
                        if set(names) & build_mod.MENU_LAB_FRONTEND_MENUS:
                            self.assertIn('execOnDvarIntValue bzt_menu_lab 1 "exec bzt_menu_lab.cfg";', source)
                    else:
                        self.assertNotIn("bzt_menu", source)
                        self.assertNotIn('exec "gauntlet_next_map";', source)
                rel = "ui/scriptmenus/bz_parity.menu"
                menu = (stage / rel).read_text(encoding="ascii")
                digest = GscRuntime(stage).call("maps/_bz_version", "bz_get_parity_build_id")
                self.assertRegex(digest, r"^[a-f0-9]{64}$")
                self.assertIn(f'scriptMenuResponse "build:{digest}";', menu)
                self.assertIn("close self;", menu)
                self.assertEqual(verify_hud_menus.validate_menu_braces(menu), [])
                entries = build_audit.parse_mod_csv((stage / "mod.csv").read_text(encoding="latin1"))
                self.assertIn(("menufile", rel), entries)
                self.assertFalse([asset for asset in entries if asset[0] == "fx"])
                ids.add(digest)
            self.assertEqual(len(ids), 2)

    def test_unknown_profile_is_refused(self) -> None:
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "Unknown build profile"):
                build_mod._copy_mod_sources(Path(tmp), "debug")

    def test_release_mod_csv_filter_keeps_comments_and_other_entries(self) -> None:
        text = "// header _bz_selftest note\r\nrawfile,maps/_bz_hooks.gsc\r\nrawfile,maps/_bz_selftest.gsc\r\nmenufile,ui/_bzt_beacon.menu\r\n"
        self.assertEqual(
            build_audit.filter_release_mod_csv(text),
            "// header _bz_selftest note\r\nrawfile,maps/_bz_hooks.gsc\r\n",
        )


class TestZeroFxAndForbiddenSymbols(unittest.TestCase):
    def test_fx_entries_and_weapon_fx_outside_the_stock_set_fail(self) -> None:
        entries = [("weapon", "sp/bz_clean"), ("weapon", "sp/bz_dirty"), ("fx", "misc/fx_custom")]
        weapons = {
            "bz_clean": "WEAPONFILE\\displayName\\Clean\\viewFlashEffect\\weapon/muzzleflashes/fx_stock\\",
            "bz_dirty": "WEAPONFILE\\displayName\\Dirty\\projExplosionEffect\\weapon/fx_brand_new\\",
        }
        result = build_audit.audit_zero_fx(entries, weapons, {"weapon/muzzleflashes/fx_stock"})
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["fx_entries"], ["misc/fx_custom"])
        self.assertEqual(
            result["weapon_fx_outside_stock_set"],
            [{"weapon": "sp/bz_dirty", "field": "projExplosionEffect", "fx": "weapon/fx_brand_new"}],
        )
        clean = build_audit.audit_zero_fx(entries[:1], weapons, {"weapon/muzzleflashes/fx_stock"})
        self.assertEqual(clean["status"], "pass")

    def test_tracked_mod_csv_adds_zero_fx(self) -> None:
        entries = build_audit.parse_mod_csv((MOD_ROOT / "mod.csv").read_text(encoding="latin1"))
        self.assertFalse([name for kind, name in entries if kind == "fx"])

    def test_stock_derived_files_keep_their_own_stock_dvars(self) -> None:
        files = {
            "maps/_zombiemode_spawner_bz_factory.gsc": 'f() { if ( GetDvar( "zombie_test_map" ) != "" ) {} }',
            "maps/_bz_rules.gsc": 'f() { x = GetDvarInt( "bz_debug_test_knob" ); }',
        }
        findings = build_audit.audit_forbidden_symbols(files, owned={"maps/_bz_rules.gsc"})
        self.assertEqual([(f["file"], f["match"]) for f in findings], [("maps/_bz_rules.gsc", "bz_debug_test_knob")])
        injected = {"maps/_zombiemode_dogs_bz_factory.gsc": 'f() { x = GetDvarInt( "bz_test_coop_selftest" ); }'}
        self.assertEqual(len(build_audit.audit_forbidden_symbols(injected, owned=set())), 1)

    def test_comment_mentions_are_not_findings(self) -> None:
        files = {"maps/_bz_hooks.gsc": '// was maps\\_bz_selftest::start() and "gauntlet_test_x"\nf() {}\n'}
        self.assertEqual(build_audit.audit_forbidden_symbols(files), [])


def _inventory(**maps: dict) -> dict:
    base = {kind: [] for kind in build_audit.CLOSURE_KINDS}
    base.update({"animtree_nodes": {}, "fx_key": [], "stock_script_mentions": []})
    return {"schema": 1, "maps": {name: {**base, **entry} for name, entry in maps.items()}}


class TestAssetClosure(unittest.TestCase):
    DOGS = "maps/_zombiemode_dogs_bz_factory.gsc"
    DOG_SCRIPT = '#using_animtree( "dog" );\ninit()\n{\n\tself SetAnim( %zombie_dog_run, 1 );\n}\n'

    def _audit(self, inventory: dict, csv: str = "", owned: set[str] | None = None, mod_trees=None) -> dict:
        entries = build_audit.parse_mod_csv(csv)
        return build_audit.audit_asset_closure(
            {self.DOGS: self.DOG_SCRIPT},
            build_audit.mod_csv_assets(entries),
            set(),
            inventory,
            mod_animtrees=mod_trees,
            owned=owned,
        )

    def test_missing_dog_animtree_and_xanim_are_flagged(self) -> None:
        # #123 class: the factory dogs script binds the dog animtree, but neither mod.ff nor the zones carry it.
        result = self._audit(_inventory(nazi_zombie_factory={"zones": ["nazi_zombie_factory.ff"]}))
        self.assertEqual(result["status"], "fail")
        self.assertEqual(
            sorted((m["kind"], m["name"], tuple(m["maps"])) for m in result["missing"]),
            [("animtree", "dog", ("nazi_zombie_factory",)), ("xanim", "zombie_dog_run", ("nazi_zombie_factory",))],
        )

    def test_animtree_present_but_dog_xanim_asset_absent_is_flagged(self) -> None:
        inventory = _inventory(
            nazi_zombie_factory={
                "animtree": ["dog"],
                "animtree_nodes": {"dog": {"zone": "common.ff", "branches": [], "leaves": ["zombie_dog_run"]}},
            }
        )
        result = self._audit(inventory)
        self.assertEqual([(m["kind"], m["name"]) for m in result["missing"]], [("xanim", "zombie_dog_run")])
        # Not inherited either: owned or stock-derived, an xanim leaf without its asset stays missing.
        self.assertEqual(self._audit(inventory, owned=set())["status"], "fail")

    def test_stock_zones_or_mod_ff_resolve_the_dog_references(self) -> None:
        stock = _inventory(
            nazi_zombie_factory={
                "animtree": ["dog"],
                "xanim": ["zombie_dog_run"],
                "animtree_nodes": {"dog": {"zone": "x.ff", "branches": [], "leaves": ["zombie_dog_run"]}},
            }
        )
        self.assertEqual(self._audit(stock)["status"], "pass")
        packed = self._audit(
            _inventory(nazi_zombie_factory={}),
            csv="rawfile,animtrees/dog.atr\nxanim,zombie_dog_run\n",
            mod_trees={"dog": "dog_root\n{\n\tzombie_dog_run\n}\n"},
        )
        self.assertEqual(packed["status"], "pass")
        self.assertEqual(packed["counts"]["resolved_mod"], 2)

    def test_branch_nodes_need_no_xanim_asset(self) -> None:
        refs = {"maps/_bz_companions.gsc": '#using_animtree( "bz_companion" );\nf()\n{\n\tself SetAnim( %bz_companion_legs, 1 );\n}\n'}
        result = build_audit.audit_asset_closure(
            refs,
            build_audit.mod_csv_assets([("rawfile", "animtrees/bz_companion.atr")]),
            set(),
            _inventory(**{m: {} for m in build_audit.STOCK_MAPS}),
            mod_animtrees={"bz_companion": (MOD_ROOT / "animtrees/bz_companion.atr").read_text()},
        )
        self.assertEqual(result["missing"], [])

    def test_map_guards_and_inherited_stock_references(self) -> None:
        files = {
            "maps/_zombiemode_tesla.gsc": (
                'init()\n{\n\tif ( tolower( level.script ) == "nazi_zombie_factory" ) { x = loadfx( "maps/zombie/fx_ug" ); }\n}\n'
            ),
            "maps/_zombiemode_perks_bz_sumpf.gsc": 'init()\n{\n\tPrecacheModel( "zombie_vending_jugg_on" );\n}\n',
        }
        inventory = _inventory(
            **{m: {} for m in build_audit.STOCK_MAPS if m != "nazi_zombie_factory"},
            nazi_zombie_factory={"fx": ["maps/zombie/fx_ug"]},
        )
        inventory["maps"]["nazi_zombie_sumpf"]["stock_script_mentions"] = ["zombie_vending_jugg_on"]
        result = build_audit.audit_asset_closure(files, {}, set(), inventory, owned=set())
        self.assertEqual(result["missing"], [])
        self.assertEqual([(i["kind"], i["name"]) for i in result["inherited"]], [("xmodel", "zombie_vending_jugg_on")])
        # The same reference in a mod-owned file is ours to fix.
        owned = build_audit.audit_asset_closure(files, {}, set(), inventory, owned=set(files))
        self.assertEqual([(m["kind"], m["name"]) for m in owned["missing"]], [("xmodel", "zombie_vending_jugg_on")])

    def test_map_scopes_follow_script_references_from_each_entry(self) -> None:
        refs = build_audit.collect_refs(
            {
                "maps/nazi_zombie_factory.gsc": "#include maps\\_utility;\nmain() { maps\\_bz_hooks::bz_init(); }",
                "maps/nazi_zombie_prototype.gsc": "main() { maps\\_gauntlet_mode::init(); }",
                "maps/_bz_hooks.gsc": "bz_init() { maps\\_bz_pap::init(); }",
                "maps/_bz_pap.gsc": "init() {}",
                "maps/_gauntlet_mode.gsc": "init() {}",
                "maps/_bz_orphan.gsc": "f() {}",
            }
        )
        scopes = build_audit.compute_map_scopes(refs)
        self.assertEqual(scopes["maps/_bz_pap.gsc"], ("nazi_zombie_factory",))
        self.assertEqual(scopes["maps/_gauntlet_mode.gsc"], ("nazi_zombie_prototype",))
        self.assertEqual(scopes["maps/_bz_orphan.gsc"], build_audit.STOCK_MAPS)

    def test_tracked_sources_close_over_mod_csv_and_the_stock_fixture(self) -> None:
        files = {
            p.relative_to(MOD_ROOT).as_posix(): p.read_text(encoding="latin1")
            for p in sorted(MOD_ROOT.rglob("*"))
            if p.is_file() and p.suffix in (".gsc", ".csc", ".menu") and "profiles" not in p.parts
            and p.name != "_bz_selftest.gsc"  # test-only; its stock weapons ship via the staged .iwd
        }
        entries = build_audit.parse_mod_csv((MOD_ROOT / "mod.csv").read_text(encoding="latin1"))
        # Cloned bz_* weapons/xmodels/materials are appended to mod.csv at staging time.
        import generate_bz_weapon_models as bz_models

        assets = build_audit.mod_csv_assets(entries)
        weapons_from_staging = {
            name.lower()
            for name in re.findall(r'"(bz_[a-z0-9_]+)"', (REPO_ROOT / "scripts/build_mod.py").read_text())
        }
        assets["weapon"] |= weapons_from_staging | {f"{w}_pap{n}" for w in weapons_from_staging for n in (1, 2)}
        assets["xmodel"] |= {x.lower() for x in (*bz_models.ALL_CUSTOM_XMODELS, *build_mod.DER_RIESE_COMPAT_XMODELS)}
        assets["material"] |= {m.lower() for m in (*bz_models.EFFECT_MATERIALS, *bz_models.HUD_ICON_MATERIALS)}
        # The Mystery Box union's stock assets are appended at staging too (Base Zombies ADR-0012).
        import box_weapons

        for kind, names in build_audit.mod_csv_assets(build_audit.parse_mod_csv("\n".join(box_weapons.mod_csv_lines()))).items():
            assets.setdefault(kind, set()).update(names)
        result = build_audit.audit_asset_closure(
            files,
            assets,
            set(),
            build_audit.load_stock_inventory(),
            mod_animtrees={
                "bz_companion": (MOD_ROOT / "animtrees/bz_companion.atr").read_text(),
                # #398: staged by build_mod.stage_box_union_assets (the Mod Tools copy is a bad extract).
                "zombie_cymbal_monkey": box_weapons.MONKEY_ANIMTREE_TEXT,
            },
        )
        self.assertEqual(result["missing"], [], result["missing"][:5])
        self.assertGreater(result["counts"]["references"], 40)
        companion = build_audit.extract_script_refs((MOD_ROOT / "maps/_bz_companion_anims.gsc").read_text(encoding="latin1"))
        self.assertTrue({"pb_stand_alert", "pt_stand_shoot_ads", "bz_companion_legs"} <= companion.xanim)

    def test_stock_fixture_covers_all_four_maps(self) -> None:
        inventory = build_audit.load_stock_inventory()
        self.assertEqual(sorted(inventory["maps"]), sorted(build_audit.STOCK_MAPS))
        for map_name, entry in inventory["maps"].items():
            self.assertIn(f"{map_name}.ff", entry["zones"])
            self.assertIn("generic_human", entry["animtree"])
            self.assertIn("pb_stand_alert", entry["xanim"])

    def test_parse_atr_splits_branches_and_leaves(self) -> None:
        branches, leaves = build_audit.parse_atr(
            "// c\nattack_player : nonloopsync\n{\n\tgerman_shepherd_attack_player\n}\ngerman_shepherd_idle\n"
        )
        self.assertEqual(branches, {"attack_player"})
        self.assertEqual(leaves, {"german_shepherd_attack_player", "german_shepherd_idle"})

    def test_modulo_and_strings_are_not_xanims(self) -> None:
        refs = build_audit.extract_script_refs('f() { x = i % 2; y = a%b; s = "100%done"; z = %pb_stand_alert; }')
        self.assertEqual(refs.xanim, {"pb_stand_alert"})


class TestManifest(unittest.TestCase):
    def _artifacts(self, root: Path, ff_bytes: bytes) -> tuple[Path, Path, Path]:
        stage = root / "stage"
        (stage / "maps").mkdir(parents=True)
        (stage / "maps/_bz_hooks.gsc").write_text("f() {}\n")
        (stage / "mod.csv").write_text("rawfile,maps/_bz_hooks.gsc\nxanim,pb_stand_alert\n")
        ff = root / "mod.ff"
        ff.write_bytes(ff_bytes)
        iwd = root / "waw_gauntlet.iwd"
        with ZipFile(iwd, "w") as zf:
            zf.writestr("maps/_bz_hooks.gsc", "f() {}\n")
        return stage, ff, iwd

    def test_manifest_is_deterministic_and_build_id_tracks_content_and_profile(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage, ff, iwd = self._artifacts(root, b"IWff-one")
            audits = {"status": "pass"}
            a = build_audit.build_manifest("release", "waw_gauntlet", "0.9.0-abc", stage, ff, iwd, audits)
            b = build_audit.build_manifest("release", "waw_gauntlet", "0.9.0-abc", stage, ff, iwd, audits)
            self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
            self.assertEqual(a["profile"], "release")
            self.assertEqual(a["artifacts"]["mod.ff"]["sha256"], build_audit.sha256_bytes(b"IWff-one"))
            self.assertEqual([m["path"] for m in a["iwd_members"]], ["maps/_bz_hooks.gsc"])
            self.assertEqual(a["iwd_members"][0]["sha256"], build_audit.sha256_bytes(b"f() {}\n"))
            self.assertEqual(
                a["fastfile_inputs"],
                [
                    {"type": "rawfile", "name": "maps/_bz_hooks.gsc", "sha256": build_audit.sha256_bytes(b"f() {}\n")},
                    {"type": "xanim", "name": "pb_stand_alert"},
                ],
            )
            test = build_audit.build_manifest("test", "waw_gauntlet", "0.9.0-abc", stage, ff, iwd, audits)
            self.assertNotEqual(test["build_id"], a["build_id"])
            ff.write_bytes(b"IWff-two")
            changed = build_audit.build_manifest("release", "waw_gauntlet", "0.9.0-abc", stage, ff, iwd, audits)
            self.assertNotEqual(changed["build_id"], a["build_id"])
            path = build_audit.write_json(root / "dist/release/manifest.json", a)
            self.assertEqual(json.loads(path.read_text()), a)


class TestProfileDistAndDeploy(unittest.TestCase):
    def test_compat_dist_is_a_link_to_the_test_profile(self) -> None:
        with TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            compat = dist / build_mod.MOD_NAME
            compat.mkdir(parents=True)
            (compat / "mod.ff").write_bytes(b"old")
            with patch.object(build_mod, "DIST_DIR", compat):
                test_dir = build_mod.profile_dist_dir("test")
                self.assertEqual(test_dir, dist / "test" / build_mod.MOD_NAME)
                self.assertEqual(build_mod.profile_manifest_path("release"), dist / "release" / "manifest.json")
                test_dir.mkdir(parents=True)
                (test_dir / "mod.ff").write_bytes(b"test")
                build_mod._refresh_compat_dist(test_dir)
                build_mod._refresh_compat_dist(test_dir)
                self.assertTrue(compat.is_symlink())
                self.assertEqual((compat / "mod.ff").read_bytes(), b"test")

    def _args(self, root: Path, deploy_steam: bool) -> Namespace:
        return Namespace(
            steam_appdata=root / "steam",
            playtest_prefix=root / "prefix",
            deploy_steam=deploy_steam,
            skip_build=True,
            tools_root=root / "tools",
            steam_root=root,
            dev_root=root,
            steam_game=root / "game",
        )

    def test_verifier_deploys_test_to_playtest_and_release_only_to_steam(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            compat = root / "dist" / build_mod.MOD_NAME
            for d in (root / "dist/test" / build_mod.MOD_NAME, root / "dist/release" / build_mod.MOD_NAME):
                d.mkdir(parents=True)
                for name in ("mod.ff", f"{build_mod.MOD_NAME}.iwd"):
                    (d / name).write_bytes(d.parent.name.encode())
            compat.symlink_to(Path("test") / build_mod.MOD_NAME)
            playtest = root / "playtest"
            for appdata in (playtest, root / "steam"):
                appdata.mkdir()
            with patch.object(build_mod, "DIST_DIR", compat), redirect_stdout(StringIO()):
                build_mod.verifier_build_and_deploy(self._args(root, True), playtest)
                self.assertEqual((playtest / "mods" / build_mod.MOD_NAME / "mod.ff").read_bytes(), b"test")
                self.assertEqual((root / "steam/mods" / build_mod.MOD_NAME / "mod.ff").read_bytes(), b"release")

                (root / "steam/mods" / build_mod.MOD_NAME / "mod.ff").write_bytes(b"player")
                build_mod.verifier_build_and_deploy(self._args(root, False), playtest)
                self.assertEqual((root / "steam/mods" / build_mod.MOD_NAME / "mod.ff").read_bytes(), b"player")

                shutil.rmtree(root / "dist/release")
                with self.assertRaisesRegex(FileNotFoundError, "release"):
                    build_mod.verifier_build_and_deploy(self._args(root, True), playtest)

    def test_playtest_deploy_waits_for_other_process_lease(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = root / "prefix"
            appdata = root / "appdata"
            dist = root / "dist"
            appdata.mkdir()
            dist.mkdir()
            for name in ("mod.ff", f"{build_mod.MOD_NAME}.iwd"):
                (dist / name).write_bytes(b"leased build")
            code = (
                "import sys, time; sys.path.insert(0, %r); "
                "from pathlib import Path; from waw_harness import lease; "
                "cm=lease.prefix_lease(Path(%r), label='test-holder'); cm.__enter__(); "
                "print('acquired', flush=True); time.sleep(0.5); cm.__exit__(None, None, None)"
            ) % (str(REPO_ROOT / "scripts"), str(prefix))
            holder = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(holder.stdout.readline().strip(), "acquired")
                started = time.monotonic()
                build_mod.deploy_mod(dist, appdata, playtest_prefix=prefix, lease_timeout_s=3)
                self.assertGreater(time.monotonic() - started, 0.25)
                self.assertEqual((appdata / "mods" / build_mod.MOD_NAME / "mod.ff").read_bytes(), b"leased build")
            finally:
                holder.wait(timeout=3)
                holder.stdout.close()

    def test_verifier_deploy_requires_an_explicit_playtest_prefix(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = self._args(root, False)
            del args.playtest_prefix
            with self.assertRaisesRegex(ValueError, "requires the Proton playtest prefix"):
                build_mod.verifier_build_and_deploy(args, root / "appdata")

    def test_build_sequence_releases_linker_before_waiting_with_a_snapshot(self) -> None:
        code = """
import sys
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, sys.argv[1])
import build_mod

root = Path(sys.argv[2])
sys.stdin.readline()
args = Namespace(tools_root=root / 'tools', playtest_prefix=root / 'prefix', skip_build=False,
                 steam_appdata=root / 'steam', deploy_steam=False, steam_root=root,
                 dev_root=root, steam_game=root / 'game')
dist = root / 'dist/test' / build_mod.MOD_NAME
with (patch.object(build_mod, 'DIST_DIR', root / 'dist' / build_mod.MOD_NAME),
      patch.object(build_mod, 'compile_custom_weapon_assets'),
      patch.object(build_mod, 'build_profile', return_value=([], dist.parent / 'manifest.json'))):
    if sys.argv[3] == 'verifier':
        build_mod.verifier_build_and_deploy(args, root / 'appdata')
    else:
        build_mod.build_and_optionally_deploy(
            args.tools_root, args.steam_root, args.dev_root, args.steam_game,
            [root / 'appdata'], playtest_prefix=args.playtest_prefix)
"""
        for mode in ("verifier", "legacy"):
            with self.subTest(mode=mode), TemporaryDirectory() as tmp:
                root = Path(tmp)
                prefix, appdata, tools = root / "prefix", root / "appdata", root / "tools"
                dist = root / "dist/test" / build_mod.MOD_NAME
                appdata.mkdir()
                dist.mkdir(parents=True)
                (root / "dist" / build_mod.MOD_NAME).symlink_to(dist, target_is_directory=True)
                names = ("mod.ff", f"{build_mod.MOD_NAME}.iwd")
                for name in names:
                    (dist / name).write_bytes(b"first build")
                log = root / "child.log"
                with log.open("w") as output, subprocess.Popen(
                    [sys.executable, "-u", "-c", code, str(SCRIPTS_DIR), str(root), mode],
                    stdout=output, stderr=subprocess.STDOUT,
                    stdin=subprocess.PIPE, text=True,
                ) as child:
                    try:
                        with build_mod.harness_lease.prefix_lease(prefix):
                            child.stdin.write("\n")
                            child.stdin.flush()
                            deadline = time.monotonic() + 5
                            while "Waiting for playtest prefix lease" not in log.read_text():
                                self.assertIsNone(child.poll(), log.read_text())
                                self.assertLess(time.monotonic(), deadline, log.read_text())
                                time.sleep(0.02)
                            with build_mod.exclusive_build(tools, label="second worktree"):
                                for name in names:
                                    (dist / name).write_bytes(b"second build")
                        self.assertEqual(child.wait(timeout=5), 0, log.read_text())
                    finally:
                        if child.poll() is None:
                            child.kill()
                installed = appdata / "mods" / build_mod.MOD_NAME
                for name in names:
                    self.assertEqual((installed / name).read_bytes(), b"first build")

    def test_playtest_deploy_is_reentrant_for_current_lease_holder(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix, appdata, dist = root / "prefix", root / "appdata", root / "dist"
            appdata.mkdir()
            dist.mkdir()
            for name in ("mod.ff", f"{build_mod.MOD_NAME}.iwd"):
                (dist / name).write_bytes(b"same process")
            with build_mod.harness_lease.prefix_lease(prefix, label="scenario"):
                build_mod.deploy_mod(dist, appdata, playtest_prefix=prefix, lease_timeout_s=0.1)
            self.assertEqual((appdata / "mods" / build_mod.MOD_NAME / "mod.ff").read_bytes(), b"same process")

    def test_compiled_fastfile_scan_finds_test_symbols(self) -> None:
        import zlib

        with TemporaryDirectory() as tmp:
            ff = Path(tmp) / "mod.ff"
            body = b'maps/_bz_hooks.gsc\x00f() { x = maps\\_bz_test_seam::gauntlet_test_force_coop(); }\x00'
            ff.write_bytes(b"IWffu100" + b"\x00" * 4 + zlib.compress(body))
            self.assertEqual(build_mod.fastfile_test_symbol_hits(ff), [])
            ff.write_bytes(b"IWffu100" + b"\x00" * 4 + zlib.compress(body + b'maps/_bz_selftest.gsc\x00GetDvarInt( "bz_test_selftest" )\x00'))
            self.assertEqual(build_mod.fastfile_test_symbol_hits(ff), ["_bz_selftest", "bz_test_selftest"])

    def test_hellhound_manifest_and_linked_names(self) -> None:
        import zlib

        csv = (MOD_ROOT / "mod.csv").read_text(encoding="latin1")
        entries = build_audit.parse_mod_csv(csv)
        dogs = [name for kind, name in entries if kind == "xanim" and name.startswith("zombie_dog_")]
        self.assertEqual(len(dogs), 96)
        self.assertEqual(len(set(dogs)), 96)
        self.assertIn(("xanim", "ai_zombie_dog_attack_v1"), entries)
        self.assertEqual(entries.count(("rawfile", "animtrees/dog.atr")), 1)
        with TemporaryDirectory() as tmp:
            ff = Path(tmp) / "mod.ff"
            names = dogs + ["ai_zombie_dog_attack_v1", "animtrees/dog.atr"]

            def write(names):
                body = b"".join(name.encode("ascii") + b"\x00" for name in names)
                ff.write_bytes(b"IWffu100" + b"\x00" * 4 + zlib.compress(body))

            write(names)
            self.assertEqual(build_mod.audit_hellhound_fastfile(ff, csv),
                             {"declared": 98, "missing": [], "status": "pass"})
            write(names[1:] + [names[0] + "_suffix"])
            self.assertEqual(build_mod.audit_hellhound_fastfile(ff, csv)["missing"], [names[0]])
            write(names[:-1])
            self.assertEqual(build_mod.audit_hellhound_fastfile(ff, csv)["status"], "fail")

    def test_cli_refuses_to_deploy_a_test_build(self) -> None:
        with redirect_stderr(StringIO()) as err, self.assertRaises(SystemExit):
            build_mod.main(["--profile", "test", "--deploy"])
        self.assertIn("never goes to the Steam prefix", err.getvalue())


class TestCleanPrefixSmoke(unittest.TestCase):
    def test_clean_prefix_holds_only_the_two_artifacts(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "playtest"
            appdata = source / smoke_verify.APPDATA_REL
            loose = appdata / "mods" / build_mod.MOD_NAME
            loose.mkdir(parents=True)
            for name in ("mod.ff", "waw_gauntlet.iwd", "custom_r3.cfg", "missingasset.csv"):
                (loose / name).write_text("stale")
            (appdata / "mods" / "other_mod").mkdir()
            (appdata / "players").mkdir()
            dist = root / "dist"
            dist.mkdir()
            (dist / "mod.ff").write_bytes(b"release-ff")
            (dist / "waw_gauntlet.iwd").write_bytes(b"release-iwd")

            clean = smoke_verify.prepare_clean_prefix(source, dist, parent=root / "dev")
            clean_appdata = clean / smoke_verify.APPDATA_REL
            self.assertEqual(sorted(p.name for p in (clean_appdata / "mods").iterdir()), [build_mod.MOD_NAME])
            mod_dir = clean_appdata / "mods" / build_mod.MOD_NAME
            self.assertEqual(sorted(p.name for p in mod_dir.iterdir()), ["mod.ff", "waw_gauntlet.iwd"])
            self.assertEqual((mod_dir / "mod.ff").read_bytes(), b"release-ff")
            self.assertTrue((clean_appdata / "players").is_dir())
            # The source prefix is untouched.
            self.assertEqual((loose / "custom_r3.cfg").read_text(), "stale")

            (mod_dir / "missingasset.csv").write_text("xanim,ai_flamethrower_stand_pain\nmaterial,bz_icon_pap2_badge\n")
            missing = smoke_verify.read_missing_assets(clean_appdata)
            self.assertEqual(smoke_verify.own_missing_assets(missing), ["material,bz_icon_pap2_badge"])
            with patch.object(smoke_verify, "kill_prefix_wineserver") as kill:
                smoke_verify.remove_clean_prefix(Path("/proton"), clean)
            kill.assert_called_once()
            self.assertFalse(clean.exists())


def plant_user_names(game: Path, appdata: Path) -> None:
    """Put a person's name everywhere a fingerprint lists or hashes files."""
    mod_dir = appdata / "mods/waw_gauntlet"
    for rel, data in (
        ("players/profiles/JohnSmith/config.cfg", b""), ("Players/profiles/JohnSmith/config_mp.CFG", b""),
        ("JohnSmith backup/mod.ff", b""), ("JohnSmith backup/x.JohnSmith", b""),
        ("JohnSmith.txt", b""), ("noext-JohnSmith", b""),
    ):
        path = mod_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (game / "main").mkdir(exist_ok=True)
    (game / "zone/JohnSmith").mkdir(parents=True)
    for rel, data in (
        ("zone/JohnSmith/common.ff", b"c"), ("zone/english/JohnSmith_patch.ff", b"p1"),
        ("main/iw_JohnSmith.iwd", b"i1"), ("main/iw_00.iwd", b"00"), ("main/localized_english_iw00.iwd", b"l0"),
    ):
        (game / rel).write_bytes(data)


class TestFingerprint(unittest.TestCase):
    def _install(self, root: Path) -> tuple[Path, Path]:
        game = root / "game"
        zone = game / "zone" / "english"
        zone.mkdir(parents=True)
        (game / "CoDWaW.exe").write_bytes(b"exe")
        for name in (
            "common.ff", "code_post_gfx.ff", "patch.ff", "nazi_zombie_factory.ff", "nazi_zombie_factory_patch.ff",
            "localized_nazi_zombie_factory.ff", "mp_airfield.ff", "default.ff",
        ):
            (zone / name).write_bytes(name.encode())
        appdata = root / "appdata"
        mod_dir = appdata / "mods" / "waw_gauntlet"
        mod_dir.mkdir(parents=True)
        (mod_dir / "mod.ff").write_bytes(b"ff")
        (mod_dir / "waw_gauntlet.iwd").write_bytes(b"iwd")
        (mod_dir / "console.log").write_text("ignored")
        return game, appdata

    def test_report_hashes_the_parity_files_and_diff_lists_differences(self) -> None:
        with TemporaryDirectory() as tmp:
            game, appdata = self._install(Path(tmp))
            report = preflight_fingerprint.build_report(game, appdata, label="host")
            self.assertEqual(
                sorted(report["files"]),
                [
                    "game/codwaw.exe",
                    "mod/mod.ff",
                    "mod/waw_gauntlet.iwd",
                    "zone/english/code_post_gfx.ff",
                    "zone/english/common.ff",
                    "zone/english/localized_nazi_zombie_factory.ff",
                    "zone/english/nazi_zombie_factory.ff",
                    "zone/english/nazi_zombie_factory_patch.ff",
                    "zone/english/patch.ff",
                ],
            )
            self.assertEqual(report["files"]["mod/mod.ff"]["sha256"], build_audit.sha256_bytes(b"ff"))
            self.assertEqual(
                report["missing"],
                [
                    "zone/english/nazi_zombie_prototype.ff", "zone/english/nazi_zombie_asylum.ff", "zone/english/nazi_zombie_sumpf.ff",
                    "zone/english/nazi_zombie_asylum_patch.ff", "zone/english/nazi_zombie_sumpf_patch.ff",
                ],
            )
            self.assertFalse(preflight_fingerprint.diff_reports(report, report)["identical"])  # required zones are missing

            (appdata / "mods/waw_gauntlet/mod.ff").write_bytes(b"other")
            (game / "zone/english/patch.ff").unlink()
            client = preflight_fingerprint.build_report(game, appdata, label="client")
            diff = preflight_fingerprint.diff_reports(report, client)
            self.assertEqual(diff["changed"], ["mod/mod.ff"])
            self.assertEqual(diff["only_a"], ["zone/english/patch.ff"])
            self.assertFalse(diff["identical"])

            host_json = Path(tmp) / "host.json"
            client_json = Path(tmp) / "client.json"
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(
                    preflight_fingerprint.main(
                        ["--game-dir", str(game), "--appdata", str(appdata), "--label", "client", "--out", str(client_json)]
                    ),
                    0,
                )
            host_json.write_text(json.dumps(report))
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(preflight_fingerprint.main(["--diff", str(host_json), str(client_json)]), 1)
            self.assertIn("DIFFERS   mod/mod.ff", out.getvalue())
            self.assertIn("MISMATCH", out.getvalue())
            rc, out, _ = self._diff(Path(tmp), client, preflight_fingerprint.build_report(game, appdata, label="copy"))
            self.assertEqual(rc, 1)
            self.assertIn("INCOMPLETE", out)

    def _full_install(self, root: Path) -> tuple[Path, Path]:
        """An install with every required file."""
        game, appdata = self._install(root)
        for key in preflight_fingerprint.REQUIRED_KEYS:
            if key.startswith("zone/"):
                name = key.rsplit("/", 1)[-1]
                (game / "zone/english" / name).write_bytes(name.encode())
        return game, appdata

    def _diff(self, root: Path, *reports: dict) -> tuple[int, str, str]:
        paths = []
        for i, report in enumerate(reports):
            paths.append(root / f"report{i}.json")
            paths[-1].write_text(json.dumps(report))
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            rc = preflight_fingerprint.main(["--diff", *map(str, paths)])
        return rc, out.getvalue(), err.getvalue()

    def test_paste_block_has_no_paths_and_diffs_like_json(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._full_install(root)
            host = preflight_fingerprint.build_report(game, appdata, label="host")
            (game / "zone/english/nazi_zombie_factory_patch.ff").unlink()
            argv = ["--game-dir", str(game), "--appdata", str(appdata), "--label", "client", "--paste"]
            with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()):
                self.assertEqual(preflight_fingerprint.main(argv), 0)
            pasted = out.getvalue()
            self.assertNotIn(tmp, pasted)
            self.assertIn(f"file {build_audit.sha256_bytes(b'ff')} 2 mod/mod.ff\n", pasted)
            self.assertIn("missing zone/english/nazi_zombie_factory_patch.ff\n", pasted)
            self.assertIn("layout zone_langs=english\n", pasted)

            host_json = root / "host.json"
            host_json.write_text(json.dumps(host))
            # A chat quote, and the UTF-16 file PowerShell 5.1 writes on ">".
            for name, data in (
                ("quoted.txt", "hi\n" + "".join(f"> {line}\n" for line in pasted.splitlines()) + "bye\n"),
                ("utf16.txt", pasted.replace("\n", "\r\n")),
            ):
                client_txt = root / name
                client_txt.write_text(data, encoding="utf-16" if name.startswith("utf16") else "utf-8")
                with redirect_stdout(StringIO()) as out:
                    self.assertEqual(preflight_fingerprint.main(["--diff", str(host_json), str(client_txt)]), 1)
                self.assertIn(
                    "ONLY host  zone/english/nazi_zombie_factory_patch.ff  (Der Riese's dog.atr resolves to this zone)",
                    out.getvalue(),
                )
                self.assertIn("MISSING   client  zone/english/nazi_zombie_factory_patch.ff", out.getvalue())

    def test_saved_report_path_stays_off_stdout(self) -> None:
        with TemporaryDirectory() as tmp:
            game, appdata = self._full_install(Path(tmp))
            argv = ["--game-dir", str(game), "--appdata", str(appdata), "--paste", "--out", str(Path(tmp) / "r.json")]
            with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
                self.assertEqual(preflight_fingerprint.main(argv), 0)
            self.assertTrue(out.getvalue().startswith(preflight_fingerprint.PASTE_BEGIN))
            self.assertNotIn(tmp, out.getvalue())
            self.assertIn("Wrote ", err.getvalue())

    def test_diff_is_not_a_match_when_both_sides_lack_a_required_file(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._full_install(root)
            complete = preflight_fingerprint.build_report(game, appdata, label="host")
            rc, out, _ = self._diff(root, complete, preflight_fingerprint.build_report(game, appdata, label="client"))
            self.assertEqual(rc, 0)
            self.assertIn("MATCH: every hashed file is identical", out)
            self.assertIn("NOTE      main/*.iwd not hashed", out)

            (game / "zone/english/nazi_zombie_factory_patch.ff").unlink()
            host = preflight_fingerprint.build_report(game, appdata, label="host")
            client = preflight_fingerprint.build_report(game, appdata, label="client")
            rc, out, _ = self._diff(root, host, client)
            self.assertEqual(rc, 1)
            self.assertNotIn("MATCH", out)
            self.assertIn("INCOMPLETE", out)
            for side in ("host", "client"):
                self.assertIn(f"MISSING   {side}  zone/english/nazi_zombie_factory_patch.ff", out)
            # A report that omits its own "missing" list cannot hide the gap.
            result = preflight_fingerprint.diff_reports({**host, "missing": []}, {**client, "missing": []})
            self.assertFalse(result["identical"])
            self.assertEqual(result["missing_a"], ["zone/english/nazi_zombie_factory_patch.ff"])

    def test_diff_of_two_empty_reports_is_not_a_match(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "wrong").mkdir()
            empty = preflight_fingerprint.build_report(root / "wrong", None, label="host")
            self.assertEqual(empty["files"], {})
            rc, out, _ = self._diff(root, empty, preflight_fingerprint.build_report(root / "wrong", None, label="client"))
            self.assertEqual(rc, 1)
            self.assertNotIn("MATCH", out)
            self.assertIn("EMPTY     host  no files hashed", out)
            self.assertIn("EMPTY     client  no files hashed", out)

    def test_diff_refuses_the_same_report_twice(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._full_install(root)
            report = preflight_fingerprint.build_report(game, appdata, label="host")
            rc, out, err = self._diff(root, report, {**report, "roots": {}})
            self.assertEqual((rc, out), (2, ""))
            self.assertIn("same report", err)
            self.assertIn("--label", err)
            # A pasted copy of the same report is the same report too.
            (root / "p.txt").write_text(preflight_fingerprint.format_paste(report))
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(preflight_fingerprint.main(["--diff", str(root / "report0.json"), str(root / "p.txt")]), 2)
            # An edited copy is not reported as "the same", it is rejected.
            self.assertIn("check mismatch", self._diff(root, report, {**report, "label": "client"})[2])

    def test_empty_required_files_are_missing(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._full_install(root)
            (game / "zone/english/nazi_zombie_factory_patch.ff").write_bytes(b"")
            (appdata / "mods/waw_gauntlet/mod.ff").write_bytes(b"")
            host, client = (preflight_fingerprint.build_report(game, appdata, label=label) for label in ("host", "client"))
            self.assertEqual(host["missing"], ["zone/english/nazi_zombie_factory_patch.ff", "mod/mod.ff"])
            rc, out, _ = self._diff(root, host, client)
            self.assertEqual(rc, 1)
            self.assertIn("MISSING   host  zone/english/nazi_zombie_factory_patch.ff", out)
            self.assertIn("INCOMPLETE", out)
            # An optional file may be empty.
            (game / "zone/english/mp_x_patch.ff").write_bytes(b"")
            self.assertEqual(len(preflight_fingerprint.build_report(game, appdata)["missing"]), 2)

    def test_errors_have_no_paths_and_exit_2(self) -> None:
        def run(*argv: str) -> str:
            with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
                self.assertEqual(preflight_fingerprint.main(list(argv)), 2, argv)
            self.assertEqual(out.getvalue(), "")
            self.assertTrue(err.getvalue().startswith("ERROR: "), err.getvalue())
            self.assertEqual(len(err.getvalue().splitlines()), 1)
            for private in (tmp, "JohnSmith"):
                self.assertNotIn(private, err.getvalue())
            return err.getvalue()

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._full_install(root)
            good = ("--game-dir", str(game), "--appdata", str(appdata), "--paste")
            (root / "JohnSmith").mkdir()
            run("--game-dir", str(root / "JohnSmith/nope"), "--paste")
            self.assertIn("not a World at War folder", run("--game-dir", str(root / "JohnSmith"), "--paste"))
            run("--diff", str(root / "JohnSmith.json"), str(root / "JohnSmith.json"))
            run("--diff", str(root / "JohnSmith"), str(root / "JohnSmith"))
            run(*good, "--out", str(root / "JohnSmith"))
            run(*good, "--label", "my WAW-FINGERPRINT BEGIN")
            deep = root / "JohnSmith/deep.json"
            for text in ("[" * 200_000, '{"a":' * 200_000):
                deep.write_text(text)
                run("--diff", str(deep), str(deep))
            real = preflight_fingerprint.sha256_file
            for victim in ("codwaw.exe", "johnsmith.txt"):
                (appdata / "mods/waw_gauntlet/JohnSmith.txt").write_bytes(b"x")

                def locked(path: Path) -> str:
                    if path.name.lower() == victim:
                        raise PermissionError(13, "Permission denied", str(path))
                    return real(path)

                with patch.object(preflight_fingerprint, "sha256_file", locked):
                    self.assertIn("cannot read", run(*good))

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "needs POSIX permissions")
    def test_unreadable_stray_folder_is_an_error_not_an_empty_one(self) -> None:
        with TemporaryDirectory() as tmp:
            game, appdata = self._full_install(Path(tmp))
            locked = game / "raw/JohnSmith"
            locked.mkdir(parents=True)
            locked.chmod(0)
            try:
                with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
                    rc = preflight_fingerprint.main(["--game-dir", str(game), "--appdata", str(appdata), "--paste"])
            finally:
                locked.chmod(0o700)
            self.assertEqual((rc, out.getvalue()), (2, ""))
            self.assertNotIn("JohnSmith", err.getvalue())

    def test_keys_and_lookups_ignore_letter_case(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._full_install(root / "a")
            host = preflight_fingerprint.build_report(game, appdata)
            self.assertIn("game/codwaw.exe", host["files"])
            game2, appdata2 = self._full_install(root / "b")
            zone = game2 / "zone"
            patch_zone = zone / "english/nazi_zombie_factory_patch.ff"
            # Two steps: a case-only rename is a no-op on some case-insensitive file systems.
            for src, name in (
                (patch_zone, "Nazi_Zombie_Factory_Patch.ff"), (zone / "english", "English"), (zone, "Zone"),
                (game2 / "CoDWaW.exe", "CODWAW.EXE"), (appdata2 / "mods/waw_gauntlet/mod.ff", "Mod.FF"),
                (appdata2 / "mods/waw_gauntlet", "WaW_Gauntlet"), (appdata2 / "mods", "Mods"),
            ):
                src.rename(src.with_name("renaming")).rename(src.with_name(name))
            client = preflight_fingerprint.build_report(game2, appdata2)
            for key in ("lang", "files", "missing", "layout", "digest"):
                self.assertEqual(client[key], host[key], key)
            (game2 / "Raw").mkdir()
            (game2 / "FX").mkdir()
            nothing = build_audit.sha256_bytes(b"")[:12]
            self.assertEqual(preflight_fingerprint.build_report(game2, appdata2)["layout"]["loose_game_dirs"], [f"{d} x0 #{nothing}" for d in ("fx", "raw")])
            self.assertEqual(preflight_fingerprint.build_report(game2, appdata2, lang="ENGLISH")["files"], host["files"])

    def test_language_mismatch_is_named_and_is_not_a_missing_zone(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._full_install(root)
            host = preflight_fingerprint.build_report(game, appdata, label="host")
            (game / "zone/english").rename(game / "zone/german")
            client = preflight_fingerprint.build_report(game, appdata, label="client")
            self.assertEqual(client["missing"], [])
            rc, out, _ = self._diff(root, host, client)
            self.assertEqual(rc, 1)
            self.assertIn("LANGUAGE  host=english client=german", out)
            self.assertIn("MISMATCH: different language folders", out)
            for wrong in ("ONLY", "MISSING", "_patch.ff"):
                self.assertNotIn(wrong, out)
            # A zone the client really lacks is still reported, under its own language.
            (game / "zone/german/nazi_zombie_sumpf_patch.ff").unlink()
            rc, out, _ = self._diff(root, host, preflight_fingerprint.build_report(game, appdata, label="client"))
            self.assertIn("MISSING   client  zone/german/nazi_zombie_sumpf_patch.ff", out)

    def test_paste_and_json_reject_every_edit(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._full_install(root)
            (game / "raw").mkdir()
            (game / "zone/english/nazi_zombie_sumpf_patch.ff").unlink()
            report = preflight_fingerprint.build_report(game, appdata, label="host")
            pasted = preflight_fingerprint.format_paste(report)
            self.assertEqual(preflight_fingerprint.parse_paste(pasted)["files"], report["files"])
            lines = pasted.splitlines()
            # Dropping any one line breaks the block, not only the "file" lines.
            broken = ["\n".join(lines[:i] + lines[i + 1 :]) for i in range(len(lines))]
            broken += [
                pasted.replace("patch.ff", "common2.ff", 1),
                re.sub(r"^(file \S+) \d+", r"\1 1", pasted, flags=re.MULTILINE),
                pasted.replace("loose_game_dirs=raw", "loose_game_dirs="),
                pasted.replace("lang english", "lang german"),
                pasted.replace("label host", "label client"),
                pasted + "\n" + pasted,
                pasted + "\nsorry, use this one\n" + pasted.replace("label host", "label client"),
            ]
            # A chat prefix on a BEGIN or END line does not hide a second block.
            begin, end = preflight_fingerprint.PASTE_BEGIN, preflight_fingerprint.PASTE_END
            other = pasted.replace("label host", "label client")
            broken += [
                other.replace(begin, f"[12:30] Bob: {begin}") + "\n" + pasted,
                pasted + "\n" + other.replace(begin, f"[12:30] Bob: {begin}"),
                pasted + "\n" + other.replace(begin, f"Bob: {begin}").replace(end, f"{end} (edited)"),
                pasted + f"\nBob: {end}",
                pasted.replace(end, f"{end} (edited)\n{end}"),
            ]
            # Repeated lines are never resolved by "last one wins".
            broken += ["\n".join(lines[:i] + [lines[i]] + lines[i:]) for i in range(len(lines))]
            broken += [
                pasted.replace("label host", "label client\nlabel host"),
                pasted.replace("\nlayout zone_langs=", "\nlayout zone_langs=german\nlayout zone_langs="),
                pasted.replace("\nfile ", "\nfile " + "0" * 64 + " 3 game/codwaw.exe\nfile ", 1),
            ]
            bad = root / "bad.txt"
            for text in broken:
                with self.assertRaises(ValueError, msg=text):
                    preflight_fingerprint.parse_paste(text)
                bad.write_text(text)
                with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as err:
                    self.assertEqual(preflight_fingerprint.main(["--diff", str(bad), str(bad)]), 2, text)
                self.assertIn("ERROR", err.getvalue())
            # JSON: the same checks, and malformed shapes exit 2 instead of a traceback.
            some = next(iter(report["files"]))
            for edit in (
                {"files": {k: v for k, v in report["files"].items() if k != some}},
                {"files": {**report["files"], some: {**report["files"][some], "size": 1}}},
                {"missing": []},
                {"layout": {}},
                {"layout": []},
                {"layout": {"main_iwds": "x"}},
                {"layout": None},
                {"missing": "x"},
                {"files": []},
                {"files": {some: "x"}},
                {"lang": 3},
                {"digest": None},
                {"check": ""},
                {"schema": 1},
            ):
                rc, out, err = self._diff(root, {**report, **edit}, report)
                self.assertEqual((rc, out), (2, ""), edit)
                self.assertIn("ERROR", err)
            client = preflight_fingerprint.build_report(game, appdata, label="client")
            self.assertEqual(self._diff(root, report, client)[0], 1)  # readable, but the zone is missing

    def test_layout_lists_loose_assets_and_stray_mod_files(self) -> None:
        with TemporaryDirectory() as tmp:
            game, appdata = self._full_install(Path(tmp))
            host = preflight_fingerprint.build_report(game, appdata, label="host")
            self.assertEqual(
                host["layout"], {"loose_game_dirs": [], "main_iwds": [], "mod_extra_files": [], "zone_langs": ["english"]}
            )
            (game / "raw").mkdir()
            (game / "main").mkdir()
            (game / "main/iw_00.iwd").write_bytes(b"iwd")
            nested = appdata / "mods/waw_gauntlet/waw_gauntlet"
            nested.mkdir()
            (nested / "mod.ff").write_bytes(b"old")
            client = preflight_fingerprint.build_report(game, appdata, label="client")
            self.assertEqual(
                client["layout"],
                {
                    "loose_game_dirs": [f"raw x0 #{build_audit.sha256_bytes(b'')[:12]}"], "main_iwds": ["iw_00.iwd"],
                    "mod_extra_files": [f"waw_gauntlet:ff x1 #{self._group(b'old')}"], "zone_langs": ["english"],
                },
            )
            diff = preflight_fingerprint.diff_reports(host, client)
            self.assertFalse(diff["identical"])
            self.assertEqual(diff["layout"], ["loose_game_dirs", "main_iwds", "mod_extra_files"])
            out = preflight_fingerprint.format_diff(host, client, diff)
            self.assertIn(f"LAYOUT    mod_extra_files  host=[none] client=[waw_gauntlet:ff x1 #{self._group(b'old')}]", out)
            self.assertIn("MISMATCH: stray files differ", out)

    @staticmethod
    def _group(*contents: bytes) -> str:
        """The short hash of a masked group: its files' hashes in path order, without their names."""
        return build_audit.sha256_bytes("\n".join(build_audit.sha256_bytes(data) for data in contents).encode())[:12]

    def test_different_strays_with_the_same_mask_are_not_a_match(self) -> None:
        cases = (
            # group, one side's files, the other side's files
            ("mod_extra_files", {"app/players/JohnSmith/a.cfg": b"1"}, {"app/players/JohnSmith/a.cfg": b"2"}),
            ("mod_extra_files", {"app/JohnSmith.txt": b"1"}, {"app/Other.txt": b"2"}),
            ("mod_extra_files", {"app/maps/a.gsc": b"1", "app/maps/b.gsc": b"2"}, {"app/maps/a.gsc": b"2", "app/maps/b.gsc": b"1"}),
            ("main_iwds", {"main/zz_JohnSmith.iwd": b"1"}, {"main/zz_JohnSmith.iwd": b"2"}),
            ("main_iwds", {"main/iw_JohnSmith.iwd": b"1"}, {"main/zz_mod.iwd": b"2"}),
            ("loose_game_dirs", {"raw/animtrees/dog.atr": b"1"}, {"raw/animtrees/dog.atr": b"2"}),
            ("loose_game_dirs", {"raw/animtrees/dog.atr": b"1"}, {"raw/animtrees/cat.atr": b"1"}),
            ("loose_game_dirs", {"fx/a.efx": b"1"}, {"fx/a.efx": b"1", "fx/b.efx": b""}),
            ("loose_game_dirs", {"mods/JohnSmith/mod.ff": b"1"}, {"mods/JohnSmith/mod.ff": b"2"}),
        )
        for group, *sides in cases:
            with self.subTest(group=group, sides=sides), TemporaryDirectory() as tmp:
                root = Path(tmp)
                reports = []
                for label, files in zip(("host", "client", "twin"), (*sides, sides[0])):
                    game, appdata = self._full_install(root / label)
                    for rel, data in files.items():
                        top, _, rest = rel.partition("/")
                        path = appdata / "mods/waw_gauntlet" / rest if top == "app" else game / rel
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(data)
                    reports.append(preflight_fingerprint.build_report(game, appdata, label=label))
                host, client, twin = reports
                rc, out, _ = self._diff(root, host, client)
                self.assertEqual(rc, 1)
                self.assertIn(f"LAYOUT    {group}  ", out)
                self.assertIn("MISMATCH: stray files differ", out)
                # The same strays on both sides are equal, and no name leaves the machine.
                self.assertEqual(self._diff(root, host, twin)[0], 0)
                self.assertNotIn("johnsmith", (out + preflight_fingerprint.format_paste(host)).lower())

    def test_a_renamed_private_stray_does_not_change_the_report(self) -> None:
        # Names a player chose are not part of any hash, so a hash cannot confirm a guessed name.
        with TemporaryDirectory() as tmp:
            reports = []
            for name in ("JohnSmith", "Other"):
                game, appdata = self._full_install(Path(tmp) / name)
                for path in (
                    appdata / f"mods/waw_gauntlet/players/{name}/c.cfg", game / f"main/{name}.iwd", game / f"mods/{name}/mod.ff",
                ):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"x")
                reports.append(preflight_fingerprint.build_report(game, appdata))
            self.assertEqual(reports[0]["layout"], reports[1]["layout"])

    def test_extra_language_folder_alone_stays_advisory(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._full_install(root)
            host = preflight_fingerprint.build_report(game, appdata, label="host")
            (game / "zone/german").mkdir()
            (game / "zone/german/common.ff").write_bytes(b"de")
            rc, out, _ = self._diff(root, host, preflight_fingerprint.build_report(game, appdata, label="client"))
            self.assertEqual(rc, 0)
            self.assertIn("LAYOUT    zone_langs", out)

    def test_deploy_leaves_no_stray_mod_file(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._full_install(root)
            dist = root / "dist"
            dist.mkdir()
            for name in ("mod.ff", "waw_gauntlet.iwd"):
                (dist / name).write_bytes(b"new")
            build_mod.deploy_mod(dist, appdata)
            self.assertTrue((appdata / "mods/waw_gauntlet/.deploy.lock").exists())
            self.assertEqual(preflight_fingerprint.build_report(game, appdata)["layout"]["mod_extra_files"], [])

    def test_paste_never_prints_user_controlled_names(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._full_install(root)
            plant_user_names(game, appdata)
            argv = ["--game-dir", str(game), "--appdata", str(appdata), "--label", "a\nfile b", "--include-main-iwds", "--paste"]
            with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
                self.assertEqual(preflight_fingerprint.main(argv), 0)
            pasted = out.getvalue()
            self.assertNotIn("johnsmith", (pasted + err.getvalue()).lower())
            one, two = self._group(b""), self._group(b"", b"")
            self.assertIn(
                f"layout mod_extra_files=other:ff x1 #{one}|other:other x1 #{one}|players:cfg x2 #{two}|top:other x1 #{one}|top:txt x1 #{one}\n",
                pasted,
            )
            self.assertIn(f"layout main_iwds=iw_00.iwd|localized_english_iw00.iwd|other x1 #{self._group(b'i1')}\n", pasted)
            self.assertIn("layout zone_langs=english|other x1\n", pasted)
            self.assertIn("label a file b\n", pasted)
            # Still hashed, under a name that identifies the content only.
            for prefix, data in (("zone/english", b"p1"), ("main", b"i1")):
                digest = build_audit.sha256_bytes(data)
                suffix = "ff" if prefix != "main" else "iwd"
                self.assertIn(f"file {digest} 2 {prefix}/other-{digest[:12]}.{suffix}\n", pasted)
            client = preflight_fingerprint.build_report(game, appdata, label="client", include_main_iwds=True)
            rc, out, _ = self._diff(root, preflight_fingerprint.parse_paste(pasted), client)
            self.assertEqual(rc, 0, out)
            # A language folder that is not a stock one is never picked, and cannot be named.
            shutil.rmtree(game / "zone/english")
            self.assertEqual(preflight_fingerprint.build_report(game, appdata)["lang"], "english")
            with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
                self.assertEqual(preflight_fingerprint.main([*argv, "--lang", "JohnSmith"]), 2)
            self.assertEqual(out.getvalue(), "")

    def test_auto_language_finds_a_non_english_install(self) -> None:
        with TemporaryDirectory() as tmp:
            game, _ = self._install(Path(tmp))
            (game / "zone/german").mkdir()
            (game / "zone/german/common.ff").write_bytes(b"de")
            self.assertEqual(preflight_fingerprint.build_report(game, None)["lang"], "english")
            shutil.rmtree(game / "zone/english")
            report = preflight_fingerprint.build_report(game, None)
            self.assertEqual(report["lang"], "german")
            self.assertIn("zone/german/common.ff", report["files"])
            self.assertEqual(preflight_fingerprint.build_report(game, None, lang="French")["lang"], "french")

    def test_run_changes_nothing_in_the_install(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            game, appdata = self._install(root)

            def snapshot() -> dict:
                return {p: (p.stat().st_mtime_ns, p.is_file() and p.read_bytes()) for p in sorted(root.rglob("*"))}

            before = snapshot()
            for extra in ([], ["--paste"], ["--json"], ["--include-main-iwds"]):
                with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                    preflight_fingerprint.main(["--game-dir", str(game), "--appdata", str(appdata), *extra])
            self.assertEqual(snapshot(), before)

    def test_fingerprint_scripts_cannot_upload(self) -> None:
        py = (REPO_ROOT / "scripts/preflight_fingerprint.py").read_text(encoding="utf-8")
        imported = set(re.findall(r"^(?:import|from)\s+(\w+)", py, re.MULTILINE))
        self.assertEqual(
            imported, {"__future__", "argparse", "fnmatch", "hashlib", "json", "os", "pathlib", "platform", "re", "sys"}
        )
        self.assertNotRegex(py, r"os\.(?:system|popen|exec|spawn)")
        ps1 = (REPO_ROOT / "scripts/preflight_fingerprint.ps1").read_text(encoding="utf-8")
        self.assertNotRegex(
            ps1, r"(?i)Invoke-(?:WebRequest|RestMethod|Expression|Command)|System\.Net|Net\.|BitsTransfer|Start-Process|\bcurl\b|\biwr\b"
        )
        # A PowerShell host wraps or recodes Write-Output; a paste line must come out as it is.
        self.assertIn("[Console]::Out.WriteLine", ps1)
        self.assertNotIn("Write-Output (Format-Paste", ps1)
        self.assertNotIn("Write-Warning", ps1)
        self.assertNotRegex(ps1, r"(?i)\b(?:Remove|Move|Rename|Copy|Set|Add|Clear)-(?:Item|Content|ItemProperty)\b")

    def test_every_hellhound_animtree_zone_is_a_required_file(self) -> None:
        # The fixture resolves Der Riese's and Shi No Numa's dog.atr to <map>_patch.ff. That an install
        # without that zone falls back to common.ff's tree, and that the tree has no zombie_dog nodes,
        # was observed on the host and is not reproducible from this repo (#123).
        inventory = build_audit.load_stock_inventory()
        for map_name in ("nazi_zombie_sumpf", "nazi_zombie_factory"):
            zone = inventory["maps"][map_name]["animtree_nodes"]["dog"]["zone"]
            self.assertEqual(zone, f"{map_name}_patch.ff")
            self.assertIn(f"zone/{{lang}}/{zone}", preflight_fingerprint.REQUIRED_KEYS)
            self.assertIn(zone, preflight_fingerprint.ZONE_HINTS)

    def test_powershell_twin_writes_the_same_report_shape(self) -> None:
        ps1 = (REPO_ROOT / "scripts/preflight_fingerprint.ps1").read_text(encoding="utf-8")
        self.assertTrue(ps1.isascii())
        for key in ("schema", "tool", "label", "platform", "lang", "roots", "files", "missing", "layout", "digest", "check"):
            self.assertRegex(ps1, rf"\b{key}\s*=")
        for pattern in preflight_fingerprint.ZONE_PATTERNS:
            self.assertIn(f'"{pattern}"', ps1)
        self.assertIn(f'"{preflight_fingerprint.TOOL_NAME}"', ps1)
        self.assertIn("[System.StringComparer]::Ordinal", ps1)
        for key in preflight_fingerprint.REQUIRED_KEYS:
            self.assertIn(f'"{key}"'.replace("mod/waw_gauntlet.iwd", "mod/$ModName.iwd"), ps1)
        for name in (
            *preflight_fingerprint.LOOSE_GAME_DIRS, *preflight_fingerprint.MOD_RUNTIME_FILES,
            *preflight_fingerprint.STOCK_LANGS, *preflight_fingerprint.KNOWN_MOD_DIRS, *preflight_fingerprint.KNOWN_EXTS,
            *preflight_fingerprint.ZONE_HINTS, *preflight_fingerprint.ZONE_HINTS.values(),
            preflight_fingerprint.PASTE_BEGIN, preflight_fingerprint.PASTE_END,
        ):
            self.assertIn(f'"{name}"', ps1)
        for name in preflight_fingerprint.STOCK_ZONE_STEMS:
            self.assertRegex(ps1, rf'"{name}"')
        # Hidden files count on both sides, so every listing passes -Force.
        for line in ps1.splitlines():
            if "Get-ChildItem" in line:
                self.assertIn("-Force", line)
        for name in ("loose_game_dirs", "main_iwds", "mod_extra_files", "zone_langs"):
            self.assertRegex(ps1, rf"\b{name}\s*=")


@unittest.skipUnless(shutil.which("pwsh"), "PowerShell 7 (pwsh) is not installed")
class TestFingerprintTwins(unittest.TestCase):
    """Run scripts/preflight_fingerprint.ps1 next to the Python script on the same fake installs."""

    SCRIPT = REPO_ROOT / "scripts/preflight_fingerprint"

    def _run(self, *args: str, lang: str) -> subprocess.CompletedProcess:
        prefix = [sys.executable, f"{self.SCRIPT}.py"] if lang == "py" else ["pwsh", "-NoProfile", "-File", f"{self.SCRIPT}.ps1"]
        return subprocess.run([*prefix, *args], capture_output=True, text=True, timeout=180)

    def _report(self, game: Path, appdata: Path, label: str, out: Path, *, lang: str) -> dict:
        names = ("--game-dir", "--appdata", "--label", "--out", "--include-main-iwds", "--paste")
        if lang == "ps":
            names = ("-GameDir", "-AppData", "-Label", "-Out", "-IncludeMainIwds", "-Paste")
        g, a, lb, o, iwds, paste = names
        result = self._run(g, str(game), a, str(appdata), lb, label, o, str(out), iwds, paste, lang=lang)
        self.assertEqual(result.returncode, 0, result.stderr)
        begin = result.stdout.index(preflight_fingerprint.PASTE_BEGIN)
        end = result.stdout.index(preflight_fingerprint.PASTE_END) + len(preflight_fingerprint.PASTE_END)
        self.assertEqual(begin, 0)
        self.assertNotIn(str(out), result.stdout)
        out.with_suffix(".txt").write_text(result.stdout[begin:end] + "\n")
        return json.loads(out.read_text(encoding="utf-8-sig"))

    def test_same_reports_and_same_diffs(self) -> None:
        make = TestFingerprint()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            installs = {}
            for name in ("full", "gap", "german", "odd", "empty"):
                installs[name] = make._full_install(root / name)
            (installs["gap"][0] / "zone/english/nazi_zombie_factory_patch.ff").unlink()
            (installs["german"][0] / "zone/english").rename(installs["german"][0] / "zone/German")
            game, appdata = installs["odd"]
            plant_user_names(game, appdata)
            hidden = appdata / "mods/waw_gauntlet/.hid"
            hidden.mkdir()
            (hidden / "f.cfg").write_bytes(b"")
            (appdata / "mods/waw_gauntlet/.DS_Store").write_bytes(b"")
            (appdata / "mods/waw_gauntlet/.deploy.lock").write_bytes(b"")
            (game / "Raw").mkdir()
            (game / "zone/english/.hidden_patch.ff").write_bytes(b"h")
            patch_zone = game / "zone/english/nazi_zombie_factory_patch.ff"
            patch_zone.rename(patch_zone.with_name("r")).rename(patch_zone.with_name("Nazi_Zombie_Factory_Patch.ff"))
            shutil.rmtree(installs["empty"][0])
            (installs["empty"][0] / "zone").mkdir(parents=True)  # nothing to hash in it
            game, appdata = installs["strays"] = make._full_install(root / "strays")
            for path, data in (
                (game / "Raw/AnimTrees/Dog.atr", b"1"), (game / "Raw/b.txt", b"2"), (game / "fx/z_a.efx", b"3"), (game / "fx/z/a.efx", b"4"),
                (game / "mods/JohnSmith/mod.ff", b"5"), (game / "main/zz_JohnSmith.iwd", b"6"), (game / "main/ab.iwd", b"7"),
                (appdata / "mods/waw_gauntlet/players/JohnSmith/B.cfg", b"8"), (appdata / "mods/waw_gauntlet/players/JohnSmith/a.cfg", b"9"),
            ):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            shutil.copytree(root / "strays", root / "strays2")
            (root / "strays2/appdata/mods/waw_gauntlet/players/JohnSmith/a.cfg").write_bytes(b"!")
            installs["strays2"] = (root / "strays2/game", root / "strays2/appdata")
            installs["zero"] = make._full_install(root / "zero")
            (installs["zero"][0] / "zone/english/nazi_zombie_sumpf_patch.ff").write_bytes(b"")

            for name, (game, appdata) in installs.items():
                with self.subTest(install=name):
                    py = self._report(game, appdata, name, root / f"{name}-py.json", lang="py")
                    ps = self._report(game, appdata, name, root / f"{name}-ps.json", lang="ps")
                    for key in ("platform", "roots", "check"):
                        py.pop(key), ps.pop(key)
                    self.assertEqual(py, ps)

            bad_json = root / "bad.json"
            bad_json.write_text(json.dumps({**json.loads((root / "gap-ps.json").read_text()), "missing": []}))
            bad_layout = root / "layout.json"
            bad_layout.write_text(json.dumps({**json.loads((root / "gap-ps.json").read_text()), "layout": []}))
            text = (root / "full-ps.txt").read_text()
            (root / "two.txt").write_text(text + text)
            (root / "cut.txt").write_text(text.replace(preflight_fingerprint.PASTE_END, ""))
            (root / "size.txt").write_text(re.sub(r"^(file \S+) \d+", r"\1 1", text, count=1, flags=re.MULTILINE))
            begin = preflight_fingerprint.PASTE_BEGIN
            (root / "prefix.txt").write_text(text + text.replace(begin, f"Bob: {begin}"))
            (root / "twice.txt").write_text(text.replace("\ndigest ", "\nlabel full\ndigest "))
            (root / "twokeys.txt").write_text(re.sub(r"^(file .*\n)", r"\1\1", text, count=1, flags=re.MULTILINE))
            (root / "twolayout.txt").write_text(re.sub(r"^(layout .*\n)", r"\1\1", text, count=1, flags=re.MULTILINE))
            (root / "deep.json").write_text('{"a":' * 100_000)
            (root / "quoted.txt").write_text(
                "hi\n" + "".join(f"> {line}\n" for line in (root / "full-py.txt").read_text().splitlines())
            )
            (root / "utf16.txt").write_text(text.replace("\n", "\r\n"), encoding="utf-16")
            cases = [
                (("full-py.txt", "full-ps.txt"), 0), (("full-ps.json", "quoted.txt"), 0), (("utf16.txt", "full-py.json"), 0),
                (("full-py.txt", "gap-ps.txt"), 1), (("gap-py.json", "gap-ps.txt"), 1), (("full-py.txt", "german-ps.txt"), 1),
                (("full-py.txt", "odd-ps.txt"), 1), (("empty-py.txt", "empty-ps.json"), 1), (("odd-py.txt", "odd-ps.txt"), 0),
                (("two.txt", "full-py.txt"), 2), (("cut.txt", "full-py.txt"), 2), (("size.txt", "full-py.txt"), 2),
                (("strays-py.txt", "strays-ps.txt"), 0), (("strays-py.txt", "strays2-ps.txt"), 1), (("full-py.txt", "strays-ps.txt"), 1),
                (("zero-py.txt", "zero-ps.txt"), 1), (("full-py.txt", "zero-ps.txt"), 1),
                (("prefix.txt", "full-py.txt"), 2), (("twice.txt", "full-py.txt"), 2), (("twokeys.txt", "full-py.txt"), 2),
                (("twolayout.txt", "full-py.txt"), 2), (("deep.json", "full-py.txt"), 2),
                (("full-ps.txt", "full-ps.json"), 2), (("full-py.txt", "full-py.txt"), 2),
                (("bad.json", "full-py.txt"), 2), (("layout.json", "full-py.txt"), 2), (("nope.json", "full-py.txt"), 2),
            ]
            for names, rc in cases:
                with self.subTest(diff=names):
                    a, b = (str(root / n) for n in names)
                    py = self._run("--diff", a, b, lang="py")
                    ps = self._run("-Diff", f"{a},{b}", lang="ps")
                    self.assertEqual((py.returncode, ps.returncode), (rc, rc), py.stderr + ps.stderr)
                    self.assertEqual(ps.stdout, py.stdout)
                    if rc == 2:
                        for err in (ps.stderr, py.stderr):
                            self.assertTrue(err.startswith("ERROR: "), err)
                            self.assertEqual(len(err.splitlines()), 1, err)
                            self.assertNotIn(tmp, err)
            a, b = str(root / "full-py.txt"), str(root / "gap-ps.txt")
            py = self._run("--diff", a, b, "--json", lang="py")
            ps = self._run("-Diff", f"{a},{b}", "-Json", lang="ps")
            self.assertEqual(json.loads(ps.stdout), json.loads(py.stdout))
            bad_lang = self._run("-GameDir", str(installs["full"][0]), "-Lang", "JohnSmith", "-Paste", lang="ps")
            self.assertEqual((bad_lang.returncode, bad_lang.stdout), (2, ""))
            # Unreadable files and wrong folders: the same one-line error from both, with no path in it.
            game, appdata = (str(path) for path in installs["strays"])
            wrong = root / "JohnSmith"
            wrong.mkdir()
            locked = Path(appdata) / "mods/waw_gauntlet/players/JohnSmith/a.cfg"
            locked.chmod(0)
            runs = [(str(wrong), appdata, "x"), (str(wrong / "nope"), appdata, "x"), (str(installs["full"][0]), appdata, "WAW-FINGERPRINT END")]
            if os.name != "nt" and os.geteuid() != 0:
                runs.append((game, appdata, "x"))
            for g, a, label in runs:
                with self.subTest(game=g, label=label):
                    py = self._run("--game-dir", g, "--appdata", a, "--label", label, "--paste", lang="py")
                    ps = self._run("-GameDir", g, "-AppData", a, "-Label", label, "-Paste", lang="ps")
                    self.assertEqual((py.returncode, py.stdout, ps.returncode, ps.stdout), (2, "", 2, ""), py.stderr + ps.stderr)
                    for err in (ps.stderr, py.stderr):
                        self.assertTrue(err.startswith("ERROR: "), err)
                        self.assertEqual(len(err.splitlines()), 1, err)
                        self.assertNotIn(tmp, err)
                        self.assertNotIn("JohnSmith", err)
                    self.assertEqual(ps.stderr.replace("-GameDir", "--game-dir").replace("-Label", "--label"), py.stderr)


if __name__ == "__main__":
    unittest.main()
