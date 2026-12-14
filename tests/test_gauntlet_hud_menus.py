"""Offline TDD contract suite for Ticket #8: Gauntlet HUD overlay and Solo / Co-op menus.

Tests:
  1. Real WaW 1.7 GSC execution of mod/maps/_gauntlet_hud.gsc via an extended
     GscRuntime (built on tests/gsc_runtime.py) with fake NewHudElem(), level
     struct, and recorded thread and notify intent.
  2. Authentic WaW 1.7 menu syntax, brace balance, dvar-action contracts, and
     build-time stock menu patchers in mod/ui/ and scripts/verify_hud_menus.py.
  3. In-engine console.log HUD analyzers (both passing and failing cases) in
     scripts/verify_hud_menus.py.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
import shutil
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from tests.waw_sim import (
    FakeHudElem,
    FakeDvarStore,
    GscRuntime,
    GscStruct,
    UNDEFINED,
    tokenize,
)

HUD_MOD = "maps\\_gauntlet_hud"
HUD_GSC_PATH = MOD_ROOT / "maps" / "_gauntlet_hud.gsc"


class TestGauntletHudGsc(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.dvars.set("gauntlet_enabled", "1")
        self.gsc = GscRuntime(MOD_ROOT, self.dvars)

    def _make_state(self, cycle: int, stage: int) -> GscStruct:
        s = GscStruct()
        s.set_field("active", True)
        s.set_field("cycle", cycle)
        s.set_field("stage", stage)
        return s

    def _make_stage_info(self, cycle: int, stage: int, target_round: int) -> GscStruct:
        info = GscStruct()
        info.set_field("cycle", cycle)
        info.set_field("stage", stage)
        info.set_field("target_round", target_round)
        return info

    def test_no_foreach_in_gauntlet_hud_gsc(self) -> None:
        source = HUD_GSC_PATH.read_text(encoding="latin1")
        # Must tokenize cleanly under strict WaW 1.7 lexer (rejects foreach)
        tokenize(source, filename=str(HUD_GSC_PATH))
        code_only = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
        self.assertIsNone(re.search(r"\bforeach\b", code_only))

    def test_format_gauntlet_badge_text_is_ascii_and_hides_target_round(self) -> None:
        cases = [
            (1, 1, 5, "GAUNTLET - C1 S1"),
            (1, 4, 19, "GAUNTLET - C1 S4"),
            (2, 5, 24, "GAUNTLET - C2 S5"),
            (3, 11, 52, "GAUNTLET - C3 S11"),
            (5, 18, 91, "GAUNTLET - C5 S18"),
        ]
        for cycle, stage, target, expected in cases:
            actual = self.gsc.call(HUD_MOD, "format_gauntlet_badge_text", cycle, stage, target, "GAUNTLET", "Der Riese")
            self.assertEqual(actual, expected + " | Next: Der Riese")
            self.assertNotIn("TARGET", actual)
            self.assertTrue(all(32 <= ord(ch) <= 126 for ch in actual), f"Non-ASCII in {actual!r}")

    def test_verifier_matches_gsc_at_badge_length_boundaries(self) -> None:
        import verify_hud_menus as verifier

        for cycle, stage in ((1, 4), (3, 12), (32, 127)):
            for target in verifier.MAP_DISPLAYS.values():
                for names in ("", "MARKED", "HEADHUNTER", "BARGAIN BIN+HEADHUNTER"):
                    with self.subTest(stage=stage, target=target, names=names):
                        actual = self.gsc.call(
                            HUD_MOD, "format_gauntlet_badge_text", cycle, stage, 42, "GAUNTLET",
                            target, " " + names if names else "",
                        )
                        expected = verifier.format_expected_badge(
                            cycle, stage, 42, next_display=target, directives=names,
                        )
                        self.assertEqual(expected, actual)

    def test_init_gauntlet_hud_creates_non_overlapping_top_corner_badge_and_emits_event(self) -> None:
        state = self._make_state(1, 1)
        info = self._make_stage_info(1, 1, 5)
        info.set_field("next_display", "Verruckt")

        hud = self.gsc.call(HUD_MOD, "init_gauntlet_hud", state, info, 5)
        self.assertIsInstance(hud, FakeHudElem)
        self.assertEqual(len(self.gsc.live_hud_elems), 1)
        self.assertIs(self.gsc.level.get_field("gauntlet_hud_badge"), hud)

        # Top-right anchor, non-overlapping with center-top Prep Phase (y=24..52),
        # center-middle Stage Clear banner, bottom-left chalk, bottom-right ammo/score.
        self.assertEqual(hud.get_field("alignx"), "right")
        self.assertEqual(hud.get_field("aligny"), "top")
        self.assertEqual(hud.get_field("horzalign"), "right")
        self.assertEqual(hud.get_field("vertalign"), "top")
        self.assertEqual(hud.get_field("x"), -12)
        self.assertEqual(hud.get_field("y"), 12)
        self.assertAlmostEqual(hud.get_field("fontscale"), 1.35)
        self.assertTrue(hud.get_field("hidewheninmenu"))
        self.assertEqual(hud.current_text, "GAUNTLET - C1 S1 | Next: Verruckt")

        self.assertIn(
            "GAUNTLET_EVENT|HUD_INIT|cycle=1;stage=1;target_round=5;text=GAUNTLET - C1 S1 | Next: Verruckt",
            self.gsc.emitted_events,
        )

    def test_update_gauntlet_hud_updates_badge_and_avoids_redundant_settext(self) -> None:
        self.gsc.call(
            HUD_MOD,
            "init_gauntlet_hud",
            self._make_state(1, 1),
            self._make_stage_info(1, 1, 5),
            5,
        )
        badge = self.gsc.level.get_field("gauntlet_hud_badge")
        self.assertEqual(len(badge.set_text_calls), 1)

        # Updating with identical values must NOT re-call SetText (protects configstring budget)
        self.assertTrue(self.gsc.call(HUD_MOD, "update_gauntlet_hud", 1, 1, 5))
        self.assertEqual(len(badge.set_text_calls), 1)

        # Updating to Cycle 2 Stage 3 updates badge text and emits HUD_UPDATE without TARGET spoiler
        self.assertTrue(self.gsc.call(HUD_MOD, "update_gauntlet_hud", 2, 7, 15))
        self.assertEqual(badge.current_text, "GAUNTLET - C2 S7")
        self.assertEqual(len(badge.set_text_calls), 2)
        self.assertIn(
            "GAUNTLET_EVENT|HUD_UPDATE|cycle=2;stage=7;target_round=15;text=GAUNTLET - C2 S7",
            self.gsc.emitted_events,
        )

    def test_cleanup_on_stage_clear_run_wipe_and_end_game_leaves_zero_leaks(self) -> None:
        for trigger_event in ("gauntlet_stage_clear", "gauntlet_run_wipe", "end_game"):
            with self.subTest(trigger_event=trigger_event):
                gsc = GscRuntime(MOD_ROOT, self.dvars, legacy_noop_async=True)
                hud = gsc.call(
                    HUD_MOD,
                    "init_gauntlet_hud",
                    self._make_state(2, 2),
                    self._make_stage_info(2, 2, 15),
                    15,
                )
                self.assertEqual(len(gsc.live_hud_elems), 1)

                self.assertEqual(gsc.thread_intents, [
                    (gsc.level, "watch_hud_cleanup_event", [event])
                    for event in ("gauntlet_stage_clear", "gauntlet_run_wipe", "end_game")
                ])
                # Exercise the watcher body with an explicit legacy wait no-op.
                gsc.call(HUD_MOD, "watch_hud_cleanup_event", trigger_event)

                self.assertTrue(hud.destroyed)
                self.assertEqual(hud.destroy_count, 1)
                self.assertEqual(len(gsc.live_hud_elems), 0)
                self.assertIs(gsc.level.get_field("gauntlet_hud_badge"), UNDEFINED)
                self.assertEqual(gsc.notify_intents, [(gsc.level, ("gauntlet_hud_destroyed",))])
                self.assertIn(
                    f"GAUNTLET_EVENT|HUD_DESTROYED|reason={trigger_event}",
                    gsc.emitted_events,
                )

                # Subsequent end_game / wipe notifications must be safe no-ops
                events_before = len(gsc.emitted_events)
                gsc.call(HUD_MOD, "watch_hud_cleanup_event", "end_game")
                gsc.call(HUD_MOD, "watch_hud_cleanup_event", "gauntlet_run_wipe")
                self.assertEqual(hud.destroy_count, 1)
                self.assertEqual(len(gsc.emitted_events), events_before)

    def test_reinit_destroys_previous_badge_without_leak(self) -> None:
        first = self.gsc.call(
            HUD_MOD,
            "init_gauntlet_hud",
            self._make_state(1, 1),
            self._make_stage_info(1, 1, 10),
            10,
        )
        second = self.gsc.call(
            HUD_MOD,
            "init_gauntlet_hud",
            self._make_state(1, 2),
            self._make_stage_info(1, 2, 10),
            10,
        )
        self.assertTrue(first.destroyed)
        self.assertFalse(second.destroyed)
        self.assertEqual(len(self.gsc.live_hud_elems), 1)
        self.assertIs(self.gsc.level.get_field("gauntlet_hud_badge"), second)

    def test_classic_mode_is_complete_noop(self) -> None:
        self.dvars.set("gauntlet_enabled", "0")
        res = self.gsc.call(
            HUD_MOD,
            "init_gauntlet_hud",
            self._make_state(1, 1),
            self._make_stage_info(1, 1, 10),
            10,
        )
        self.assertIs(res, UNDEFINED)
        self.assertEqual(len(self.gsc.hud_elems), 0)
        self.assertEqual(len(self.gsc.emitted_events), 0)
        self.assertIs(self.gsc.level.get_field("gauntlet_hud_badge"), UNDEFINED)


# ---------------------------------------------------------------------------
# 2. Menu Syntax, Patcher & Contract Validation Tests
# ---------------------------------------------------------------------------


SYNTHETIC_STOCK_MAIN_MENU = """#include "ui/menudef.h"
#include "ui/choices_setup_common.menu"
{
\t#define LOCAL_ZOMBIE_RESET\\
\t\texec "set zombiemode 0";
\tmenuDef
\t{
\t\tname\tmain_solo
#ifdef PC
\t\t\tCHOICE_BUTTON_VIS( 3, "@MENU_MISSION_SELECT", open levels; LOCAL_NETWORK_RESET; LOCAL_ZOMBIE_RESET, when( !localvarBool( ui_hideBack ) ); )
#endif // #ifdef PC
\t\t#include "ui/safearea.menu"
\t}
}
"""

SYNTHETIC_STOCK_LEVELS_MENU = """#include "ui/menudef.h"
#include "ui/choices_setup_common.menu"
#define CHEAT_CONDITION ( 0 )
#define CHEAT_CONDITION_NOT ( 1 )
#define LOCAL_MAP_ACTION_NODIFFICULTY( p_mapname, p_mapname_text, offset ) \\
\tsetdvar credits "0"; \\
\tsetdvar credits_active "0"; \\
\texec "devmap "p_mapname;
{
\tmenuDef
\t{
\t\tname\tlevels_unlock
#if !GERMAN_ZOMBIE_BUILD
\t\tLOCAL_NONGERMAN_MAP_SELECTION_NODIFFICULTY2( 2,\t"@MENU_LEVEL_ZOMBIE_PROTOTYPE", "nazi_zombie_prototype",\t"",\t"@MENU_LEVEL_DESC_ZOM_PROTO",\t15,\texec "set ui_load_index 15" )
#endif
\t}
}
"""

SYNTHETIC_STOCK_XBOXLIVE_LOBBY_MENU = """#include "ui/menudef.h"
#include "ui/choices_setup_common.menu"
{
\tmenuDef
\t{
\t\tname\tmenu_xboxlive_lobby
\t\t#define SETUP_ACTION_STARTMATCH \\
\t\t\t\texecOnDvarIntValue party_playerCount 1 "openmenu startmatch_popup"; \\
\t\t\t\texecOnDvarIntValue party_playerCount 2 "selectStringTableEntryInDvar maps/didyouknow_coop.csv 0 didyouknow; xpartygo";
\t\tCHOICE_BUTTON_FOCUS_VIS_EX( 1, "@MPUI_START_MATCH", SETUP_ACTION_STARTMATCH, exec "set ui_hint_text @MPUI_DESC_START_MATCH", CLEARUIHINT, when( IS_PARTY_HOST ), SETUP_EXTRA_FIRST )
\t\t#include "ui/safearea.menu"
\t}
\tmenuDef
\t{
\t\tname\tleavelobbywarning
\t\t#define LOCAL_ACCEPT_LEAVELOBBY_PC \\
\t\t\t\tplay "mouse_click"; \\
\t\t\t\tclose menu_xboxlive_lobby; \\
\t\t\t\tclose leavelobbywarning;
\t}
}
"""

SYNTHETIC_STOCK_SYSTEMLINK_LOBBY_MENU = """#include "ui/menudef.h"
#include "ui/choices_setup_common.menu"
{
\tmenuDef
\t{
\t\tname\tmenu_systemlink_lobby
\t\tCHOICE_BUTTON_VIS( 1, "@MPUI_START_MATCH", SETUP_ACTION_STARTMATCH, when( dvarbool( systemlinkpartyandhost ) ) )
\t\t#include "ui/safearea.menu"
\t}
\tmenuDef
\t{
\t\tname\tleavesystemlinklobbywarning
\t\t#define LOCAL_ACCEPT_LEAVE \\
\t\t\t\tplay "mouse_click"; \\
\t\t\t\tclose menu_systemlink_lobby;
\t}
}
"""


class TestGauntletMenusAndPatchers(unittest.TestCase):
    def setUp(self) -> None:
        import verify_hud_menus

        self.vhm = verify_hud_menus

    def test_repo_mod_ui_files_pass_full_contract_validation(self) -> None:
        errors = self.vhm.validate_ui_contracts(MOD_ROOT / "ui")
        self.assertEqual(errors, [])

    def test_solo_descriptions_clear_the_longest_mode_name_at_four_three(self) -> None:
        inc = (MOD_ROOT / "ui" / "bz_menus.inc").read_text(encoding="ascii")
        layout = re.search(
            r"solo_mode_summary,\s*(\d+)\s+\(CHOICE_Y\( itemIndex \) \+ 3\)\s+(\d+)\s+18 HORIZONTAL_ALIGN_LEFT",
            inc,
        )
        self.assertIsNotNone(layout)
        left, width = map(int, layout.groups())
        # GAUNTLET ROGUELITE reaches x=524 at 1080p (233 virtual units).
        # Keep room for its shadow, a gutter and the complete longest summary.
        self.assertGreaterEqual(left, 233 + 16)
        self.assertGreaterEqual(width, 350)
        self.assertLessEqual(left + width, 640 - 20)

    def test_validate_menu_braces_detects_imbalance_and_ignores_comments_and_strings(self) -> None:
        self.assertEqual(
            self.vhm.validate_menu_braces('menuDef { // {\n text "}" /* { */ itemDef { } }'),
            [],
        )
        self.assertTrue(len(self.vhm.validate_menu_braces("menuDef { itemDef { }")) > 0)
        self.assertTrue(len(self.vhm.validate_menu_braces("menuDef { } }")) > 0)

    def test_stock_menu_patchers_inject_solo_and_coop_gauntlet_entries(self) -> None:
        patched_main = self.vhm.patch_main_menu(SYNTHETIC_STOCK_MAIN_MENU)
        self.assertEqual(self.vhm.validate_menu_braces(patched_main), [])
        self.assertIn('#include "ui/gauntlet_menus.inc"', patched_main)
        self.assertIn("ZOMBIE GAUNTLET", patched_main)
        self.assertIn("GAUNTLET_SOLO_START_ACTION", patched_main)
        self.assertIn("gauntlet_enabled 0", patched_main)

        patched_levels = self.vhm.patch_levels_menu(SYNTHETIC_STOCK_LEVELS_MENU)
        self.assertEqual(self.vhm.validate_menu_braces(patched_levels), [])
        self.assertIn('#include "ui/gauntlet_menus.inc"', patched_levels)
        self.assertIn("#define NOT_CHEAT_CONDITION", patched_levels)
        self.assertIn("ZOMBIE GAUNTLET", patched_levels)
        self.assertIn("GAUNTLET_SOLO_START_PICKER", patched_levels)
        self.assertIn('setdvar gauntlet_enabled "0"', patched_levels)

        patched_xbox = self.vhm.patch_xboxlive_lobby_menu(SYNTHETIC_STOCK_XBOXLIVE_LOBBY_MENU)
        self.assertEqual(self.vhm.validate_menu_braces(patched_xbox), [])
        self.assertIn('#include "ui/gauntlet_menus.inc"', patched_xbox)
        self.assertIn("GAUNTLET_COOP_LOBBY_STATUS_PANEL", patched_xbox)
        self.assertIn("GAUNTLET_COOP_FRESH_LOCK_ACTION", patched_xbox)
        self.assertIn("GAUNTLET_CLEAR_RUN_STATE_EXEC", patched_xbox)

        patched_syslink = self.vhm.patch_systemlink_lobby_menu(SYNTHETIC_STOCK_SYSTEMLINK_LOBBY_MENU)
        self.assertEqual(self.vhm.validate_menu_braces(patched_syslink), [])
        self.assertIn('#include "ui/gauntlet_menus.inc"', patched_syslink)
        self.assertIn("GAUNTLET_COOP_FRESH_LOCK_ACTION", patched_syslink)
        self.assertIn("GAUNTLET_COOP_LOBBY_STATUS_PANEL", patched_syslink)
        self.assertIn("GAUNTLET_CLEAR_RUN_STATE_EXEC", patched_syslink)

    def test_queued_start_match_reasserts_the_queued_map_and_leaves_classic_start_stock(self) -> None:
        # #130: the host's Start Match sets ui_mapname from gauntlet_next_map, beside SetUINextLevel().
        inc = (self.vhm.DEFAULT_MOD_UI_DIR / "gauntlet_menus.inc").read_text(encoding="ascii")
        macro = inc.split("#define GAUNTLET_COOP_QUEUED_START_ACTION", 1)[1].split("\n\n", 1)[0]
        for map_name in ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory"):
            self.assertIn(
                f'execOnDvarStringValue "gauntlet_next_map" {map_name} "set ui_mapname {map_name}";', macro
            )
        for patched in (
            self.vhm.patch_xboxlive_lobby_menu(SYNTHETIC_STOCK_XBOXLIVE_LOBBY_MENU),
            self.vhm.patch_systemlink_lobby_menu(SYNTHETIC_STOCK_SYSTEMLINK_LOBBY_MENU),
        ):
            starts = [line for line in patched.splitlines() if "( 1, " in line and "SETUP_ACTION_STARTMATCH" in line]
            by_action = {line.split(', ', 2)[2].split("SETUP_ACTION_STARTMATCH", 1)[0].strip(): line for line in starts}
            self.assertEqual(
                set(by_action), {"", "GAUNTLET_COOP_QUEUED_START_ACTION", "GAUNTLET_COOP_FRESH_LOCK_ACTION"}
            )
            self.assertIn('"@MPUI_START_MATCH"', by_action[""])
            self.assertIn('"CONTINUE RUN"', by_action["GAUNTLET_COOP_QUEUED_START_ACTION"])
            self.assertIn('"START FRESH RUN"', by_action["GAUNTLET_COOP_FRESH_LOCK_ACTION"])
            self.assertIn("dvarInt( gauntlet_enabled ) == 0 )", by_action[""])
            self.assertNotIn("gauntlet_pending_transition", by_action[""])
            self.assertIn(
                "dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_pending_transition ) == 1 )",
                by_action["GAUNTLET_COOP_QUEUED_START_ACTION"],
            )
            self.assertIn(
                "dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_pending_transition ) == 0 )",
                by_action["GAUNTLET_COOP_FRESH_LOCK_ACTION"],
            )

    def test_stage_patched_menus_stages_all_four_stock_menus(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_ui = root / "tools" / "raw" / "ui"
            raw_ui.mkdir(parents=True)
            (raw_ui / "main.menu").write_text(SYNTHETIC_STOCK_MAIN_MENU, encoding="latin1")
            (raw_ui / "levels.menu").write_text(SYNTHETIC_STOCK_LEVELS_MENU, encoding="latin1")
            (raw_ui / "xboxlive_lobby.menu").write_text(SYNTHETIC_STOCK_XBOXLIVE_LOBBY_MENU, encoding="latin1")
            (raw_ui / "systemlink_lobby.menu").write_text(SYNTHETIC_STOCK_SYSTEMLINK_LOBBY_MENU, encoding="latin1")

            stage_dir = root / "stage"
            stage_dir.mkdir(parents=True)

            written = self.vhm.stage_patched_menus(root / "tools", stage_dir)
            self.assertEqual(len(written), 4)
            for out_path in written:
                self.assertTrue(out_path.is_file())
                self.assertEqual(
                    self.vhm.validate_menu_braces(out_path.read_text(encoding="latin1")),
                    [],
                )

    def test_validate_ui_contracts_fails_on_broken_menu_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_ui = Path(tmp) / "ui"
            bad_ui.mkdir()
            (bad_ui / "patch_menus.txt").write_text("{\n loadMenu { \"ui/main.menu\" }\n}\n", encoding="latin1")
            (bad_ui / "gauntlet_menus.inc").write_text("// missing all required macros\n", encoding="latin1")
            (bad_ui / "pc_gamesetup_coop.menu").write_text("menuDef { name \"pc_gamesetup_coop\" \n", encoding="latin1")

            errors = self.vhm.validate_ui_contracts(bad_ui)
            self.assertGreaterEqual(len(errors), 3)
            joined = "\n".join(errors)
            self.assertIn("Unbalanced", joined)
            self.assertIn("gauntlet_enabled", joined)
            self.assertIn("gauntlet_lobby_status", joined)

    def test_validate_ui_contracts_requires_the_map_world_state_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ui = Path(tmp) / "ui"
            shutil.copytree(MOD_ROOT / "ui", ui)
            inc = ui / "gauntlet_menus.inc"
            text = inc.read_text(encoding="latin1")
            self.assertEqual(text.count('setdvar gauntlet_world_state ""'), 1)
            inc.write_text(text.replace('setdvar gauntlet_world_state ""', ""), encoding="latin1")
            errors = self.vhm.validate_ui_contracts(ui)
            self.assertEqual(len(errors), 1, errors)
            self.assertIn("gauntlet_world_state", errors[0])

    def test_coop_lobby_return_preserves_mode_and_restores_queued_map(self) -> None:
        import build_mod

        stock_main = (
            SYNTHETIC_STOCK_MAIN_MENU[:-2]
            + '\tmenuDef\n\t{\n\t\tname\tmain_online\n\t\tonOpen\n\t\t{\n\t\t\tCLEARUIHINT\n\t\t\tLOCAL_ZOMBIE_RESET\n\t\t}\n'
            + '\t\t#define SETUP_ACTION_HOSTONLINE \\\n\t\t\texec "onlinegame 1";\n\n'
            + '\t\t#define SETUP_ACTION_GAMEBROWSER \\\n\t\t\topen pc_join_unranked;\n\n'
            + '\t\t#define SETUP_ACTION_HOSTLAN \\\n\t\t\texec "systemlink 1";\n'
            + '\t}\n}\n'
        )
        patched_main = self.vhm.patch_main_menu(stock_main)
        self.assertEqual(self.vhm.validate_menu_braces(patched_main), [])
        on_open = patched_main.split("name\tmain_online", 1)[1].split("}", 1)[0]
        self.assertNotIn("\n\t\t\tLOCAL_ZOMBIE_RESET\n", on_open)
        for macro in ("SETUP_ACTION_HOSTONLINE", "SETUP_ACTION_GAMEBROWSER", "SETUP_ACTION_HOSTLAN"):
            body = patched_main.split(f"#define {macro}", 1)[1].split("\n\n", 1)[0]
            self.assertIn("LOCAL_ZOMBIE_RESET", body)

        stock_xbox = SYNTHETIC_STOCK_XBOXLIVE_LOBBY_MENU.replace(
            "\t\tname\tmenu_xboxlive_lobby\n",
            '\t\tname\tmenu_xboxlive_lobby\n\t\tonOpen\n\t\t{\n\t\t\tuiScript resetServerSettings;\n\t\t\tuiScript openMenuOnDvar "ui_lobbypopup" summary "popup_unlock";\n\t\t}\n',
        )
        patched_xbox = self.vhm.patch_xboxlive_lobby_menu(stock_xbox)
        self.assertIn("GAUNTLET_COOP_LOBBY_RESTORE_ACTION", patched_xbox)
        self.assertIn("GAUNTLET_CLASSIC_MODE_ACTION", patched_xbox)
        beaconed = build_mod.patch_frontend_beacons(patched_xbox, ("menu_xboxlive_lobby",), lobby_handoff=True)
        self.assertGreater(
            beaconed.index("gauntlet_lobby_arrival"),
            beaconed.index("GAUNTLET_COOP_LOBBY_RESTORE_ACTION"),
        )

        inc = (self.vhm.DEFAULT_MOD_UI_DIR / "gauntlet_menus.inc").read_text(encoding="ascii")
        restore_macro = inc.split("#define GAUNTLET_COOP_LOBBY_RESTORE_ACTION", 1)[1].split("\n\n", 1)[0]
        for map_name in ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory"):
            self.assertIn(f'execOnDvarStringValue "gauntlet_next_map" {map_name} "set ui_mapname {map_name}; xupdatepartystate";', restore_macro)
            self.assertIn(f'uiScript closeMenuOnDvar "gauntlet_next_map" {map_name} "popup_summary_body";', restore_macro)
            self.assertNotIn(f'"gauntlet_next_map" "{map_name}"', restore_macro)


# ---------------------------------------------------------------------------
# 3. In-Engine HUD Log Analyzer Tests
# ---------------------------------------------------------------------------


class TestHudLogAnalyzer(unittest.TestCase):
    def setUp(self) -> None:
        import verify_hud_menus

        self.vhm = verify_hud_menus

    def _valid_gauntlet_hud_log(self) -> str:
        return "\n".join(
            [
                "Loading fastfile 'mod'",
                "dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|cycle=1;stage=1;map=nazi_zombie_prototype;start_round=1;target_round=5;run_id=run_1;next_map=nazi_zombie_asylum",
                "dvar set gauntlet_event GAUNTLET_EVENT|HUD_INIT|cycle=1;stage=1;target_round=5;text=GAUNTLET - C1 S1 | Next: Verruckt",
                "dvar set gauntlet_event GAUNTLET_EVENT|STAGE_CLEAR|cycle=1;stage=1;map=nazi_zombie_prototype;completed_round=5;next_cycle=1;next_stage=2;next_map=nazi_zombie_asylum",
                "dvar set gauntlet_event GAUNTLET_EVENT|HUD_DESTROYED|reason=gauntlet_stage_clear",
                "dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|cycle=2;stage=5;map=nazi_zombie_prototype;start_round=10;target_round=14;run_id=run_1;next_map=nazi_zombie_sumpf",
                "dvar set gauntlet_event GAUNTLET_EVENT|HUD_INIT|cycle=2;stage=5;target_round=14;text=GAUNTLET - C2 S5 | Next: Shi No Numa",
                "dvar set gauntlet_event GAUNTLET_EVENT|PREP_PHASE_START|cycle=2;stage=5;map=nazi_zombie_prototype;duration=3",
                "dvar set gauntlet_event GAUNTLET_EVENT|PREP_PHASE_END|cycle=2;stage=5;map=nazi_zombie_prototype;duration=3",
                "dvar set gauntlet_event GAUNTLET_EVENT|HUD_DESTROYED|reason=gauntlet_run_wipe",
            ]
        ) + "\n"

    def test_valid_gauntlet_hud_log_passes(self) -> None:
        _, errors = self.vhm.analyze_hud_log(
            self._valid_gauntlet_hud_log(),
            gauntlet_enabled=1,
            expected_badges=[(1, 1, 5), (2, 5, 14)],
            expected_destroy_reasons=["gauntlet_stage_clear", "gauntlet_run_wipe"],
        )
        self.assertEqual(errors, [])

    def test_announced_directives_must_match_their_own_badge(self) -> None:
        log = self._valid_gauntlet_hud_log()
        for cycle, stage, ids in ((1, 1, "none"), (2, 5, "bargain_bin,marked")):
            hud = f"dvar set gauntlet_event GAUNTLET_EVENT|HUD_INIT|cycle={cycle};stage={stage};"
            directive = f"GAUNTLET_EVENT|DIRECTIVE|stage={stage};cycle={cycle};ids={ids};map=nazi_zombie_prototype"
            log = log.replace(hud, directive + "\n" + hud)
        log = log.replace("GAUNTLET - C2 S5 |", "C2 S5 BARGAIN BIN+MARKED |")
        badges = [(1, 1, 5), (2, 5, 14)]
        self.assertEqual(self.vhm.analyze_hud_log(log, expected_badges=badges)[1], [])
        for before, after in (
            ("BARGAIN BIN+MARKED", "MARKED+BARGAIN BIN"),
            ("BARGAIN BIN+MARKED", "BARGAIN BIN"),
            ("text=C2 S5", "text=GAUNTLET - C2 S5"),
            ("Shi No Numa", "Der Riese"),
            ("DIRECTIVE|stage=5", "DIRECTIVE|stage=2"),
            ("ids=bargain_bin,marked", "ids=bargain_bin,typo"),
            ("ids=none", "ids=blitz"),
        ):
            with self.subTest(after=after):
                changed = log.replace(before, after)
                self.assertTrue(self.vhm.analyze_hud_log(changed, expected_badges=badges)[1])
        lines = log.splitlines()
        pos = next(i for i, line in enumerate(lines) if "DIRECTIVE|stage=5" in line)
        for malformed in (
            [lines[pos + 1], lines[pos]],
            [lines[pos], lines[pos], lines[pos + 1]],
            [lines[pos], lines[pos + 1], lines[pos + 1]],
        ):
            changed = "\n".join(lines[:pos] + malformed + lines[pos + 2:])
            self.assertTrue(self.vhm.analyze_hud_log(changed, expected_badges=badges)[1])

    def test_valid_classic_mode_log_passes_with_zero_hud_events(self) -> None:
        classic_log = "\n".join(
            [
                "Loading fastfile 'mod'",
                "dvar set gauntlet_event GAUNTLET_EVENT|MOD_LOADED|map=nazi_zombie_prototype;gauntlet_enabled=0",
            ]
        ) + "\n"
        _, errors = self.vhm.analyze_hud_log(classic_log, gauntlet_enabled=0)
        self.assertEqual(errors, [])

    def test_classic_mode_with_leaked_hud_init_fails(self) -> None:
        bad_classic = "\n".join(
            [
                "Loading fastfile 'mod'",
                "dvar set gauntlet_event GAUNTLET_EVENT|MOD_LOADED|map=nazi_zombie_prototype;gauntlet_enabled=0",
                "dvar set gauntlet_event GAUNTLET_EVENT|HUD_INIT|cycle=1;stage=1;target_round=5;text=GAUNTLET - C1 S1 | Next: Verruckt",
            ]
        ) + "\n"
        _, errors = self.vhm.analyze_hud_log(bad_classic, gauntlet_enabled=0)
        self.assertTrue(any("Classic Mode" in e for e in errors))

    def test_wrong_badge_text_or_missing_destroy_fails(self) -> None:
        bad_text = self._valid_gauntlet_hud_log().replace(
            "text=GAUNTLET - C2 S5 | Next: Shi No Numa",
            "text=GAUNTLET - C2 S5 | Next: Shi No Numa - TARGET R14",
        )
        _, errors = self.vhm.analyze_hud_log(
            bad_text,
            gauntlet_enabled=1,
            expected_badges=[(1, 1, 5), (2, 5, 14)],
            expected_destroy_reasons=["gauntlet_stage_clear", "gauntlet_run_wipe"],
        )
        self.assertTrue(any("GAUNTLET - C2 S5 | Next: Shi No Numa" in e for e in errors))

        missing_destroy = self._valid_gauntlet_hud_log().replace(
            "dvar set gauntlet_event GAUNTLET_EVENT|HUD_DESTROYED|reason=gauntlet_run_wipe\n",
            "",
        )
        _, errors2 = self.vhm.analyze_hud_log(
            missing_destroy,
            gauntlet_enabled=1,
            expected_badges=[(1, 1, 5), (2, 5, 14)],
            expected_destroy_reasons=["gauntlet_stage_clear", "gauntlet_run_wipe"],
        )
        self.assertTrue(any("HUD_DESTROYED" in e for e in errors2))

    def test_fatal_script_error_fails_hud_log_analysis(self) -> None:
        bad = self._valid_gauntlet_hud_log() + "******* script runtime error *******\n"
        _, errors = self.vhm.analyze_hud_log(
            bad,
            gauntlet_enabled=1,
            expected_badges=[(1, 1, 10), (2, 5, 15)],
        )
        self.assertTrue(any("Script runtime error" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
