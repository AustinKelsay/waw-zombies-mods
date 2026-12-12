"""Offline TDD contract suite for mod/maps/_gauntlet_wipe.gsc and scripts/verify_wipe.py.

Executes the real WaW 1.7 GSC scripts (mod/maps/_gauntlet_wipe.gsc along with
_gauntlet_rules.gsc, _gauntlet_state.gsc, and _gauntlet_log.gsc) through an
extended GscRuntime harness built on tests/gsc_runtime.py, plus unit tests for
scripts/verify_wipe.py's console.log analyzers.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from tests.gsc_runtime import FakeDvarStore, GscStruct, UNDEFINED, tokenize  # noqa: E402

WIPE_MOD = "maps\\_gauntlet_wipe"
STATE_MOD = "maps\\_gauntlet_state"
RULES_MOD = "maps\\_gauntlet_rules"


from tests.waw_sim.domains.wipe import WipeGscRuntime


# ---------------------------------------------------------------------------
# GSC Contract Tests for mod/maps/_gauntlet_wipe.gsc
# ---------------------------------------------------------------------------


class TestGauntletWipeGsc(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = WipeGscRuntime(MOD_ROOT, self.dvars)

    def test_no_foreach_in_gauntlet_wipe_gsc(self) -> None:
        wipe_path = MOD_ROOT / "maps" / "_gauntlet_wipe.gsc"
        self.assertTrue(wipe_path.is_file(), f"Missing {wipe_path}")
        source = wipe_path.read_text(encoding="latin1")
        code_only = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
        self.assertIsNone(re.search(r"\bforeach\b", code_only))
        # Also verify gsc_runtime.tokenize accepts the full file cleanly
        tokens = tokenize(source, filename=str(wipe_path))
        self.assertGreater(len(tokens), 10)

    def test_build_wipe_summary_cycle1_round1_zero_cleared(self) -> None:
        state = GscStruct()
        state.set_field("cycle", 1)
        state.set_field("stage", 1)
        state.set_field("total_rounds", 0)
        state.set_field("run_id", "run_c1r1")
        stage_info = self.gsc.call(RULES_MOD, "get_stage_info", 1, "nazi_zombie_prototype")

        summary = self.gsc.call(WIPE_MOD, "build_wipe_summary", state, stage_info, 1, "nazi_zombie_prototype")
        self.assertEqual(summary.final_cycle, 1)
        self.assertEqual(summary.final_stage, 1)
        self.assertEqual(summary.map_name, "nazi_zombie_prototype")
        self.assertEqual(summary.display_name, "Nacht der Untoten")
        self.assertEqual(summary.final_round, 1)
        self.assertEqual(summary.total_rounds_cleared, 0)
        self.assertEqual(summary.title_line, "RUN OVER - TEAM WIPE")
        self.assertEqual(summary.stage_line, "Final Cycle: 1 | Stage: 1 (Nacht der Untoten)")
        self.assertEqual(summary.round_line, "Final Round Reached: 1")
        self.assertEqual(summary.total_line, "Total Rounds Cleared: 0")

    def test_build_wipe_summary_cycle1_round5_four_cleared(self) -> None:
        state = GscStruct()
        state.set_field("cycle", 1)
        state.set_field("stage", 1)
        state.set_field("total_rounds", 0)
        state.set_field("run_id", "run_c1r5")
        stage_info = self.gsc.call(RULES_MOD, "get_stage_info", 1, "nazi_zombie_prototype")

        summary = self.gsc.call(WIPE_MOD, "build_wipe_summary", state, stage_info, 5, "nazi_zombie_prototype")
        self.assertEqual(summary.final_cycle, 1)
        self.assertEqual(summary.final_stage, 1)
        self.assertEqual(summary.final_round, 5)
        self.assertEqual(summary.total_rounds_cleared, 4)
        self.assertEqual(summary.round_line, "Final Round Reached: 5")
        self.assertEqual(summary.total_line, "Total Rounds Cleared: 4")

    def test_build_wipe_summary_cycle2_stage2_round12_with_prior_45_cleared(self) -> None:
        state = GscStruct()
        state.set_field("cycle", 2)
        state.set_field("stage", 6)
        state.set_field("total_rounds", 45)
        state.set_field("run_id", "run_c2s2")
        stage_info = self.gsc.call(RULES_MOD, "get_stage_info", 6, "nazi_zombie_asylum", 10, 14)

        summary = self.gsc.call(WIPE_MOD, "build_wipe_summary", state, stage_info, 12, "nazi_zombie_asylum")
        self.assertEqual(summary.final_cycle, 2)
        self.assertEqual(summary.final_stage, 6)
        self.assertEqual(summary.map_name, "nazi_zombie_asylum")
        self.assertEqual(summary.display_name, "Verruckt")
        self.assertEqual(summary.final_round, 12)
        self.assertEqual(summary.total_rounds_cleared, 47)
        self.assertEqual(summary.title_line, "RUN OVER - TEAM WIPE")
        self.assertEqual(summary.stage_line, "Final Cycle: 2 | Stage: 6 (Verruckt)")
        self.assertEqual(summary.round_line, "Final Round Reached: 12")
        self.assertEqual(summary.total_line, "Total Rounds Cleared: 47")

    def test_handle_team_wipe_clears_all_state_and_lobby_dvars_before_overlay_wait(self) -> None:
        # Seed active Cycle 2 Stage 2 Run with saved points and Co-op lobby handoff dvars
        self.dvars.set("gauntlet_enabled", "1")
        self.dvars.set("gauntlet_test_summary_delay", "1.5")
        state = self.gsc.call(STATE_MOD, "init_fresh_run", "run_wipe_777")
        state.set_field("cycle", 2)
        state.set_field("stage", 6)
        state.set_field("total_rounds", 45)
        state.set_field("pending_transition", True)
        state = self.gsc.call(STATE_MOD, "save_run_state", state)
        self.gsc.call(STATE_MOD, "record_player_points", 10001, "Dempsey", 18500)
        self.gsc.call(STATE_MOD, "record_player_points", 0, "Nikolai", 9200)
        self.dvars.set("gauntlet_bounty_last", "untouchable")
        self.dvars.set("gauntlet_boons", "host=2|1|0S|0HAT")
        self.dvars.set("gauntlet_next_map", "nazi_zombie_sumpf")
        self.dvars.set("gauntlet_next_display", "Shi No Numa")
        self.dvars.set("gauntlet_lobby_status", "Next: Cycle 2 Stage 3 (Shi No Numa)")

        self.gsc.level.set_field("script", "nazi_zombie_asylum")
        self.gsc.level.set_field("round_number", 12)
        self.gsc.level.set_field("gauntlet_state", state)
        self.gsc.level.set_field("gauntlet_stage_info", self.gsc.call(RULES_MOD, "get_stage_info", 6, "nazi_zombie_asylum", 10, 14))
        self.gsc.level.set_field("gauntlet_stage_cleared", False)

        handled = self.gsc.call(WIPE_MOD, "handle_team_wipe")
        self.assertTrue(handled)

        # HUD cleanup notification fired
        self.assertIn("gauntlet_run_wipe", self.gsc.notifications)

        # State and ledger were ALREADY wiped BEFORE the first overlay wait()
        self.assertGreaterEqual(len(self.gsc.dvar_snapshots_at_wait), 1)
        snap_before_wait = self.gsc.dvar_snapshots_at_wait[0]
        self.assertEqual(snap_before_wait.get("gauntlet_active"), "0")
        self.assertEqual(snap_before_wait.get("gauntlet_bounty_last"), "")
        self.assertEqual(snap_before_wait.get("gauntlet_boons"), "")
        self.assertEqual(snap_before_wait.get("gauntlet_player_points"), "")
        self.assertEqual(snap_before_wait.get("gauntlet_next_map"), "")
        self.assertEqual(snap_before_wait.get("gauntlet_next_display"), "")
        self.assertEqual(snap_before_wait.get("gauntlet_lobby_status"), "")
        self.assertEqual(snap_before_wait.get("gauntlet_pending_transition"), "0")

        # Final dvar store after return: all Run & lobby dvars wiped, mode gate preserved
        self.assertEqual(self.dvars.get("gauntlet_enabled"), "1")
        self.assertEqual(self.dvars.get("gauntlet_active"), "0")
        self.assertEqual(self.dvars.get("gauntlet_run_id"), "")
        self.assertEqual(self.dvars.get("gauntlet_cycle"), "")
        self.assertEqual(self.dvars.get("gauntlet_stage"), "")
        self.assertEqual(self.dvars.get("gauntlet_total_rounds"), "")
        self.assertEqual(self.dvars.get("gauntlet_pending_transition"), "0")
        self.assertEqual(self.dvars.get("gauntlet_player_points"), "")
        self.assertEqual(self.dvars.get("gauntlet_next_map"), "")
        self.assertEqual(self.dvars.get("gauntlet_next_display"), "")
        self.assertEqual(self.dvars.get("gauntlet_lobby_status"), "")

        # Structured telemetry assertions
        self.assertIn(
            "GAUNTLET_EVENT|RUN_WIPE|cycle=2;stage=6;map=nazi_zombie_asylum;display=Verruckt;final_round=12;total_rounds=47;run_id=run_wipe_777",
            self.gsc.emitted_events,
        )
        self.assertIn(
            "GAUNTLET_EVENT|RUN_RESET|run_id=run_wipe_777;active=0;ledger_cleared=1;perks_cleared=1;handoff_cleared=1;progression_cleared=1",
            self.gsc.emitted_events,
        )
        self.assertIn(
            "GAUNTLET_EVENT|RUN_SUMMARY|cycle=2;stage=6;map=nazi_zombie_asylum;display=Verruckt;final_round=12;total_rounds=47;directives=none;bounties=none",
            self.gsc.emitted_events,
        )
        # RUN_WIPE -> RUN_RESET -> RUN_SUMMARY ordering
        idx_wipe = next(i for i, e in enumerate(self.gsc.emitted_events) if e.startswith("GAUNTLET_EVENT|RUN_WIPE|"))
        idx_reset = next(i for i, e in enumerate(self.gsc.emitted_events) if e.startswith("GAUNTLET_EVENT|RUN_RESET|"))
        idx_summary = next(i for i, e in enumerate(self.gsc.emitted_events) if e.startswith("GAUNTLET_EVENT|RUN_SUMMARY|"))
        self.assertLess(idx_wipe, idx_reset)
        self.assertLess(idx_reset, idx_summary)

        # HUD lifecycle: 4 lines created with exact text, and every single one destroyed cleanly
        self.assertEqual(len(self.gsc.created_huds), 4)
        rendered_texts = [h.set_text_calls[-1] for h in self.gsc.created_huds]
        self.assertEqual(
            rendered_texts,
            [
                "RUN OVER - TEAM WIPE",
                "Final Cycle: 2 | Stage: 6 (Verruckt)",
                "Final Round Reached: 12",
                "Total Rounds Cleared: 47",
            ],
        )
        leaked = [h for h in self.gsc.created_huds if not h.destroyed]
        self.assertEqual(leaked, [], "All Run Summary HUD elements must be destroyed cleanly")

        # Clean exitLevel(false)
        self.assertEqual(self.gsc.exit_level_calls, [False])

    def test_fresh_run_immediately_after_wipe_starts_cycle1_stage1_round1_with_500_points(self) -> None:
        # Run a Cycle 2 Stage 2 wipe with wealthy saved players
        self.dvars.set("gauntlet_enabled", "1")
        self.dvars.set("gauntlet_test_summary_delay", "0.5")
        state = self.gsc.call(STATE_MOD, "init_fresh_run", "run_old")
        state.set_field("cycle", 2)
        state.set_field("stage", 6)
        state.set_field("total_rounds", 45)
        state = self.gsc.call(STATE_MOD, "save_run_state", state)
        self.gsc.call(STATE_MOD, "record_player_points", 10001, "Dempsey", 25000)
        self.gsc.call(STATE_MOD, "record_player_points", 0, "SoloHost", 14000)

        self.gsc.level.set_field("script", "nazi_zombie_asylum")
        self.gsc.level.set_field("round_number", 12)
        self.gsc.level.set_field("gauntlet_state", state)
        self.gsc.level.set_field("gauntlet_stage_info", self.gsc.call(RULES_MOD, "get_stage_info", 6, "nazi_zombie_asylum", 10, 14))
        self.gsc.call(WIPE_MOD, "handle_team_wipe")

        # Reload persisted state -> inactive
        after_wipe = self.gsc.call(STATE_MOD, "load_run_state")
        self.assertFalse(after_wipe.active)
        self.assertIs(self.gsc.call(STATE_MOD, "get_recorded_player_points", 10001, "Dempsey"), UNDEFINED)
        self.assertIs(self.gsc.call(STATE_MOD, "get_recorded_player_points", 0, "SoloHost"), UNDEFINED)

        # Start fresh Run immediately on Nacht der Untoten
        fresh = self.gsc.call(STATE_MOD, "init_fresh_run", "run_new_after_wipe")
        fresh_info = self.gsc.call(RULES_MOD, "get_stage_info", fresh.stage, fresh.current_map)
        self.assertTrue(fresh.active)
        self.assertEqual(fresh.cycle, 1)
        self.assertEqual(fresh.stage, 1)
        self.assertEqual(fresh.total_rounds, 0)
        self.assertEqual(fresh_info.map_name, "nazi_zombie_prototype")
        self.assertEqual(fresh_info.start_round, 1)
        self.assertEqual(
            self.gsc.call(STATE_MOD, "resolve_player_starting_points", 10001, "Dempsey", fresh_info.start_round),
            500,
        )
        self.assertEqual(
            self.gsc.call(STATE_MOD, "resolve_player_starting_points", 0, "SoloHost", fresh_info.start_round),
            500,
        )

    def test_coop_wipe_exits_to_lobby_cleanly(self) -> None:
        self.gsc.coop_game = True
        self.dvars.set("gauntlet_enabled", "1")
        self.dvars.set("gauntlet_test_summary_delay", "0.5")
        state = self.gsc.call(STATE_MOD, "init_fresh_run", "coop_run_1")
        self.gsc.level.set_field("script", "nazi_zombie_asylum")
        self.gsc.level.set_field("round_number", 4)
        self.gsc.level.set_field("gauntlet_state", state)
        self.gsc.level.set_field("gauntlet_stage_info", self.gsc.call(RULES_MOD, "get_stage_info", 2, "nazi_zombie_asylum"))

        self.assertTrue(self.gsc.call(WIPE_MOD, "handle_team_wipe"))
        # Queued before and after exitLevel(): stock _endmission.gsc uses the second order (#130).
        self.assertEqual(self.gsc.next_level_calls, ["nazi_zombie_prototype"])
        self.assertEqual(self.gsc.exit_level_calls, [False])
        self.assertEqual(len(self.gsc.created_huds), 4)
        self.assertTrue(all(h.destroyed for h in self.gsc.created_huds))

    def test_handle_team_wipe_fallback_preserves_shuffled_order_and_start_round(self) -> None:
        self.dvars.set("gauntlet_enabled", "1")
        self.dvars.set("gauntlet_test_summary_delay", "0.5")
        state = self.gsc.call(STATE_MOD, "init_fresh_run", "run_shuffled_fallback")
        state.set_field("cycle", 1)
        state.set_field("stage", 2)
        state.set_field(
            "cycle_order",
            "nazi_zombie_prototype,nazi_zombie_factory,nazi_zombie_sumpf,nazi_zombie_asylum",
        )
        state.set_field("start_round", 6)
        state.set_field("target_round", 10)
        state.set_field("total_rounds", 5)
        state = self.gsc.call(STATE_MOD, "save_run_state", state)

        # Leave level.gauntlet_stage_info UNDEFINED to exercise the fallback path
        self.gsc.level.set_field("script", "nazi_zombie_factory")
        self.gsc.level.set_field("round_number", 8)
        self.gsc.level.set_field("gauntlet_state", state)
        self.gsc.level.set_field("gauntlet_stage_info", UNDEFINED)

        self.assertTrue(self.gsc.call(WIPE_MOD, "handle_team_wipe"))
        self.assertIn(
            "GAUNTLET_EVENT|RUN_WIPE|cycle=1;stage=2;map=nazi_zombie_factory;display=Der Riese;final_round=8;total_rounds=7;run_id=run_shuffled_fallback",
            self.gsc.emitted_events,
        )
        self.assertIn(
            "GAUNTLET_EVENT|RUN_RESET|run_id=run_shuffled_fallback;active=0;ledger_cleared=1;perks_cleared=1;handoff_cleared=1;progression_cleared=1",
            self.gsc.emitted_events,
        )

    def test_double_trigger_guard_prevents_duplicate_wipe(self) -> None:
        self.dvars.set("gauntlet_enabled", "1")
        self.dvars.set("gauntlet_test_summary_delay", "0.5")
        state = self.gsc.call(STATE_MOD, "init_fresh_run", "run_once")
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.gsc.level.set_field("round_number", 3)
        self.gsc.level.set_field("gauntlet_state", state)
        self.gsc.level.set_field("gauntlet_stage_info", self.gsc.call(RULES_MOD, "get_stage_info", 1, "nazi_zombie_prototype"))

        self.assertTrue(self.gsc.call(WIPE_MOD, "handle_team_wipe"))
        events_after_first = list(self.gsc.emitted_events)
        huds_after_first = len(self.gsc.created_huds)

        # Second call must be a clean no-op returning True
        self.assertTrue(self.gsc.call(WIPE_MOD, "handle_team_wipe"))
        self.assertEqual(self.gsc.emitted_events, events_after_first)
        self.assertEqual(len(self.gsc.created_huds), huds_after_first)
        self.assertEqual(self.gsc.exit_level_calls, [False])

    def test_stage_clear_collision_guard_skips_wipe_and_preserves_state(self) -> None:
        self.dvars.set("gauntlet_enabled", "1")
        state = self.gsc.call(STATE_MOD, "init_fresh_run", "run_transitioning")
        self.gsc.call(STATE_MOD, "record_player_points", 5555, "Survivor", 11200)
        advanced = self.gsc.call(STATE_MOD, "advance_run_state", state, 10)

        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.gsc.level.set_field("round_number", 10)
        self.gsc.level.set_field("gauntlet_state", advanced)
        self.gsc.level.set_field("gauntlet_stage_info", self.gsc.call(RULES_MOD, "get_stage_info", 1, "nazi_zombie_prototype"))
        self.gsc.level.set_field("gauntlet_stage_cleared", True)

        self.assertTrue(self.gsc.call(WIPE_MOD, "handle_team_wipe"))
        self.assertEqual(self.gsc.emitted_events, [])
        self.assertEqual(self.gsc.created_huds, [])
        self.assertEqual(self.gsc.exit_level_calls, [])
        # Persisted state & player points remain intact for the upcoming Stage Transition
        self.assertEqual(self.dvars.get("gauntlet_active"), "1")
        self.assertEqual(self.dvars.get("gauntlet_stage"), "2")
        self.assertEqual(
            self.gsc.call(STATE_MOD, "get_recorded_player_points", 5555, "Survivor"),
            11200,
        )

    def test_classic_mode_disabled_returns_false_without_side_effects(self) -> None:
        self.dvars.set("gauntlet_enabled", "0")
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.gsc.level.set_field("round_number", 7)

        self.assertFalse(self.gsc.call(WIPE_MOD, "handle_team_wipe"))
        self.assertEqual(self.gsc.emitted_events, [])
        self.assertEqual(self.gsc.created_huds, [])
        self.assertEqual(self.gsc.notifications, [])
        self.assertEqual(self.gsc.exit_level_calls, [])

    def test_resolve_summary_delay_default_and_override(self) -> None:
        self.assertAlmostEqual(self.gsc.call(WIPE_MOD, "resolve_summary_delay"), 6.0)
        self.dvars.set("gauntlet_test_summary_delay", "2.25")
        self.assertAlmostEqual(self.gsc.call(WIPE_MOD, "resolve_summary_delay"), 2.25)
        self.dvars.set("gauntlet_test_summary_delay", "-1")
        self.assertAlmostEqual(self.gsc.call(WIPE_MOD, "resolve_summary_delay"), 6.0)

    def test_maybe_run_test_force_wipe_deterministic_trigger(self) -> None:
        # Disabled by default
        self.assertFalse(self.gsc.call(WIPE_MOD, "maybe_run_test_force_wipe", 1))
        self.assertEqual(self.gsc.notifications, [])

        # Enabled with specific target wipe round 12
        self.dvars.set("gauntlet_test_force_wipe", "1")
        self.dvars.set("gauntlet_test_wipe_round", "12")
        self.assertFalse(self.gsc.call(WIPE_MOD, "maybe_run_test_force_wipe", 10))
        self.assertFalse(self.gsc.call(WIPE_MOD, "maybe_run_test_force_wipe", 11))
        self.assertEqual(self.gsc.notifications, [])

        self.assertTrue(self.gsc.call(WIPE_MOD, "maybe_run_test_force_wipe", 12))
        self.assertEqual(self.gsc.notifications, ["end_game"])

        # Skips if stage already cleared
        self.gsc.notifies.clear()
        self.gsc.level.set_field("gauntlet_stage_cleared", True)
        self.assertFalse(self.gsc.call(WIPE_MOD, "maybe_run_test_force_wipe", 12))
        self.assertEqual(self.gsc.notifications, [])

    def test_maybe_run_test_force_wipe_invokes_on_end_game_fallback_on_direct_call_maps(self) -> None:
        # On Nacht/Verruckt/Shi No Numa, stock end_game() does NOT waittill("end_game"),
        # so maybe_run_test_force_wipe must fall back to maps\_gauntlet_mode::on_end_game().
        self.dvars.set("gauntlet_enabled", "1")
        self.dvars.set("gauntlet_test_force_wipe", "1")
        self.dvars.set("gauntlet_test_wipe_round", "12")
        self.dvars.set("gauntlet_test_summary_delay", "0.5")
        state = self.gsc.call(STATE_MOD, "init_fresh_run", "run_asylum_wipe")
        state.set_field("cycle", 2)
        state.set_field("stage", 6)
        state.set_field("total_rounds", 45)
        state = self.gsc.call(STATE_MOD, "save_run_state", state)

        self.gsc.level.set_field("script", "nazi_zombie_asylum")
        self.gsc.level.set_field("round_number", 12)
        self.gsc.level.set_field("gauntlet_state", state)
        self.gsc.level.set_field("gauntlet_stage_info", self.gsc.call(RULES_MOD, "get_stage_info", 6, "nazi_zombie_asylum", 10, 14))
        self.gsc.level.set_field("gauntlet_stage_cleared", False)

        self.assertTrue(self.gsc.call(WIPE_MOD, "maybe_run_test_force_wipe", 12))
        self.assertTrue(self.gsc.level.get_field("intermission"))
        self.assertTrue(self.gsc.level.get_field("gauntlet_wipe_handled"))
        self.assertIn(
            "GAUNTLET_EVENT|RUN_WIPE|cycle=2;stage=6;map=nazi_zombie_asylum;display=Verruckt;final_round=12;total_rounds=47;run_id=run_asylum_wipe",
            self.gsc.emitted_events,
        )
        self.assertEqual(self.gsc.exit_level_calls, [False])


# ---------------------------------------------------------------------------
# Unit Tests for scripts/verify_wipe.py Log Analyzers
# ---------------------------------------------------------------------------


class TestVerifyWipeLogAnalyzers(unittest.TestCase):
    def setUp(self) -> None:
        import verify_wipe  # noqa: E402

        self.verify_wipe = verify_wipe

    def _valid_wipe_log(self) -> str:
        lines = [
            "Loading fastfile 'mod'",
            "dvar set gauntlet_event GAUNTLET_EVENT|MOD_LOADED|map=nazi_zombie_asylum;gauntlet_enabled=1",
            "dvar set gauntlet_event GAUNTLET_EVENT|GAUNTLET_READY|map=nazi_zombie_asylum",
            "dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|cycle=2;stage=6;map=nazi_zombie_asylum;start_round=10;target_round=15;run_id=verify_wipe_c2s2",
            "dvar set gauntlet_event GAUNTLET_EVENT|POINTS_APPLIED|player=n_player;points=12500;start_round=10;map=nazi_zombie_asylum;carried=12500;floor=5000",
            "dvar set gauntlet_event GAUNTLET_EVENT|HIGH_ROUND_APPLIED|cycle=2;stage=6;map=nazi_zombie_asylum;start_round=10;zombie_health=1045;zombie_move_speed=80;spawn_delay=1.2605;next_dog_round=none",
            "dvar set gauntlet_event GAUNTLET_EVENT|PREP_PHASE_START|cycle=2;stage=6;map=nazi_zombie_asylum;duration=2",
            "dvar set gauntlet_event GAUNTLET_EVENT|PREP_PHASE_END|cycle=2;stage=6;map=nazi_zombie_asylum;duration=2",
            "dvar set gauntlet_event GAUNTLET_EVENT|RUN_WIPE|cycle=2;stage=6;map=nazi_zombie_asylum;display=Verruckt;final_round=12;total_rounds=47;run_id=verify_wipe_c2s2",
            "dvar set gauntlet_event GAUNTLET_EVENT|RUN_RESET|run_id=verify_wipe_c2s2;active=0;ledger_cleared=1;perks_cleared=1;handoff_cleared=1;progression_cleared=1",
            "dvar set gauntlet_event GAUNTLET_EVENT|RUN_SUMMARY|cycle=2;stage=6;map=nazi_zombie_asylum;display=Verruckt;final_round=12;total_rounds=47",
        ]
        return "\n".join(lines) + "\n"

    def _valid_post_wipe_fresh_run_log(self) -> str:
        lines = [
            "Loading fastfile 'mod'",
            "dvar set gauntlet_event GAUNTLET_EVENT|MOD_LOADED|map=nazi_zombie_prototype;gauntlet_enabled=1",
            "dvar set gauntlet_event GAUNTLET_EVENT|GAUNTLET_READY|map=nazi_zombie_prototype",
            "dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|cycle=1;stage=1;map=nazi_zombie_prototype;start_round=1;target_round=10;run_id=run_90210",
            "dvar set gauntlet_event GAUNTLET_EVENT|POINTS_APPLIED|player=n_player;points=500;start_round=1;map=nazi_zombie_prototype;carried=none;floor=500",
        ]
        return "\n".join(lines) + "\n"

    def _valid_classic_gameover_log(self) -> str:
        lines = [
            "Loading fastfile 'mod'",
            "dvar set gauntlet_event GAUNTLET_EVENT|MOD_LOADED|map=nazi_zombie_prototype;gauntlet_enabled=0",
        ]
        return "\n".join(lines) + "\n"

    def test_analyze_wipe_log_valid_passes(self) -> None:
        _, errors = self.verify_wipe.analyze_wipe_log(
            self._valid_wipe_log(),
            expected_cycle=2,
            expected_stage=6,
            expected_map="nazi_zombie_asylum",
            expected_display="Verruckt",
            expected_final_round=12,
            expected_total_rounds=47,
            expected_run_id="verify_wipe_c2s2",
        )
        self.assertEqual(errors, [])

    def test_analyze_wipe_log_negative_cases(self) -> None:
        # Wrong total_rounds
        bad_total = self._valid_wipe_log().replace("total_rounds=47", "total_rounds=45")
        _, errs = self.verify_wipe.analyze_wipe_log(
            bad_total, 2, 2, "nazi_zombie_asylum", "Verruckt", 12, 47
        )
        self.assertTrue(any("total_rounds" in e for e in errs))

        # Missing RUN_RESET
        no_reset = "\n".join(
            l for l in self._valid_wipe_log().splitlines() if "RUN_RESET" not in l
        )
        _, errs = self.verify_wipe.analyze_wipe_log(
            no_reset, 2, 2, "nazi_zombie_asylum", "Verruckt", 12, 47
        )
        self.assertTrue(any("RUN_RESET" in e for e in errs))

        # RUN_RESET reports ledger_cleared=0
        dirty_ledger = self._valid_wipe_log().replace("ledger_cleared=1", "ledger_cleared=0")
        _, errs = self.verify_wipe.analyze_wipe_log(
            dirty_ledger, 2, 2, "nazi_zombie_asylum", "Verruckt", 12, 47
        )
        self.assertTrue(any("ledger_cleared" in e for e in errs))

        # RUN_RESET reports progression_cleared=0
        dirty_prog = self._valid_wipe_log().replace("progression_cleared=1", "progression_cleared=0")
        _, errs = self.verify_wipe.analyze_wipe_log(
            dirty_prog, 2, 2, "nazi_zombie_asylum", "Verruckt", 12, 47
        )
        self.assertTrue(any("progression_cleared" in e for e in errs))

        # Duplicate RUN_WIPE event
        dup_wipe = self._valid_wipe_log() + (
            "dvar set gauntlet_event GAUNTLET_EVENT|RUN_WIPE|cycle=2;stage=6;map=nazi_zombie_asylum;"
            "display=Verruckt;final_round=12;total_rounds=47;run_id=verify_wipe_c2s2\n"
        )
        _, errs = self.verify_wipe.analyze_wipe_log(
            dup_wipe, 2, 2, "nazi_zombie_asylum", "Verruckt", 12, 47
        )
        self.assertTrue(any("duplicate" in e.lower() or "expected 1" in e.lower() for e in errs))

        # Fatal script runtime error
        fatal_log = self._valid_wipe_log() + "******* script runtime error *******\n"
        _, errs = self.verify_wipe.analyze_wipe_log(
            fatal_log, 2, 2, "nazi_zombie_asylum", "Verruckt", 12, 47
        )
        self.assertTrue(any("Script runtime error" in e for e in errs))

    def test_analyze_post_wipe_fresh_run_log_pass_and_fail(self) -> None:
        _, errors = self.verify_wipe.analyze_post_wipe_fresh_run_log(
            self._valid_post_wipe_fresh_run_log(), prior_run_id="verify_wipe_c2s2"
        )
        self.assertEqual(errors, [])

        # Stale carried points leak fails
        stale_pts = self._valid_post_wipe_fresh_run_log().replace(
            "points=500;start_round=1;map=nazi_zombie_prototype;carried=none;floor=500",
            "points=12500;start_round=1;map=nazi_zombie_prototype;carried=12500;floor=500",
        )
        _, errs = self.verify_wipe.analyze_post_wipe_fresh_run_log(
            stale_pts, prior_run_id="verify_wipe_c2s2"
        )
        self.assertTrue(any("carried" in e or "points" in e for e in errs))

        # Stale cycle=2 fails
        stale_cycle = self._valid_post_wipe_fresh_run_log().replace("cycle=1;", "cycle=2;")
        _, errs = self.verify_wipe.analyze_post_wipe_fresh_run_log(
            stale_cycle, prior_run_id="verify_wipe_c2s2"
        )
        self.assertTrue(any("cycle" in e for e in errs))

        # Reused prior run_id fails
        reused_id = self._valid_post_wipe_fresh_run_log().replace("run_90210", "verify_wipe_c2s2")
        _, errs = self.verify_wipe.analyze_post_wipe_fresh_run_log(
            reused_id, prior_run_id="verify_wipe_c2s2"
        )
        self.assertTrue(any("run_id" in e for e in errs))

    def test_analyze_classic_gameover_log_pass_and_fail(self) -> None:
        _, errors = self.verify_wipe.analyze_classic_gameover_log(
            self._valid_classic_gameover_log(), expected_map="nazi_zombie_prototype"
        )
        self.assertEqual(errors, [])

        # Any leaked RUN_WIPE / RUN_SUMMARY / RUN_RESET event fails Classic Mode check
        for bad_ev in (
            "GAUNTLET_EVENT|RUN_WIPE|cycle=1;stage=1;map=nazi_zombie_prototype;display=Nacht der Untoten;final_round=3;total_rounds=2;run_id=r1",
            "GAUNTLET_EVENT|RUN_SUMMARY|cycle=1;stage=1;map=nazi_zombie_prototype;display=Nacht der Untoten;final_round=3;total_rounds=2",
            "GAUNTLET_EVENT|RUN_RESET|run_id=r1;active=0;ledger_cleared=1",
        ):
            bad_log = self._valid_classic_gameover_log() + f"dvar set gauntlet_event {bad_ev}\n"
            _, errs = self.verify_wipe.analyze_classic_gameover_log(
                bad_log, expected_map="nazi_zombie_prototype"
            )
            self.assertTrue(len(errs) > 0, f"Expected failure when {bad_ev} leaks into Classic Mode")


if __name__ == "__main__":
    unittest.main()
