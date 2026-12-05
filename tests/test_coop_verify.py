"""Offline unit tests for scripts/verify_coop.py log analyzers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import verify_coop  # noqa: E402


class TestCoopLogAnalyzers(unittest.TestCase):
    def _build_valid_coop_transition_log(self) -> str:
        lines = [
            "Loading fastfile 'mod'",
            "      dvar set gauntlet_active 1",
            "      dvar set gauntlet_run_id run_1234",
            "      dvar set gauntlet_cycle 1",
            "      dvar set gauntlet_stage 1",
            "      dvar set gauntlet_pending_transition 0",
            "      dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|cycle=1;stage=1;map=nazi_zombie_prototype;start_round=1;target_round=1;run_id=run_1234",
            "      dvar set gauntlet_event GAUNTLET_EVENT|PLAYER_ROSTER_RESOLVED|player=n_player;role=late_joiner;points=500;carried=none;floor=500;map=nazi_zombie_prototype",
            "      dvar set gauntlet_event GAUNTLET_EVENT|POINTS_APPLIED|player=n_player;points=500;start_round=1;map=nazi_zombie_prototype;carried=none;floor=500",
            "      dvar set gauntlet_event GAUNTLET_EVENT|POINTS_SAVED|player=n_player;points=560;map=nazi_zombie_prototype",
            "      dvar set gauntlet_cycle 1",
            "      dvar set gauntlet_stage 2",
            "      dvar set gauntlet_pending_transition 1",
            "      dvar set gauntlet_next_map nazi_zombie_asylum",
            "      dvar set gauntlet_next_display Verruckt",
            "      dvar set gauntlet_lobby_status NEXT STAGE: C1 S2/4 - Verruckt (Starting R2)",
            "      dvar set gauntlet_event GAUNTLET_EVENT|STAGE_CLEAR|cycle=1;stage=1;map=nazi_zombie_prototype;completed_round=1;next_cycle=1;next_stage=2;next_map=nazi_zombie_asylum",
            "      dvar set gauntlet_event GAUNTLET_EVENT|STAGE_TRANSITION|mode=coop;next_map=nazi_zombie_asylum;next_cycle=1;next_stage=2;player_count=1",
            "      dvar set gauntlet_event GAUNTLET_EVENT|TRANSITION_PATH|path=stage_clear;branch=coop_lobby;latched=1;live=1;systemlink=1;onlinegame=1;players=1;next_map=nazi_zombie_asylum",
            "      dvar set gauntlet_event GAUNTLET_EVENT|TRANSITION_POLICY|requested=unset;chosen=lobby;reason=real_party_default",
            *[f"      dvar set gauntlet_event GAUNTLET_EVENT|LOBBY_HANDOFF|path=stage_clear;step={step};next_map=nazi_zombie_asylum"
              for step in ("closing_menus", "players_frozen", "settled", "exit_level", "exit_returned", "next_level_queued")],
            "----- Server Shutdown -----",
            "Loading fastfile 'ui'",
            "      dvar set cl_ingame 0",
        ]
        return "\n".join(lines) + "\n"

    def _build_valid_roster_log(
        self,
        role: str,
        points: int,
        carried: str,
    ) -> str:
        lines = [
            "Loading fastfile 'mod'",
            "      dvar set gauntlet_pending_transition 0",
            "      dvar set gauntlet_next_map ",
            "      dvar set gauntlet_lobby_status ",
            "      dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|cycle=2;stage=2;map=nazi_zombie_asylum;start_round=10;target_round=15;run_id=coop_roster_test",
            f"      dvar set gauntlet_event GAUNTLET_EVENT|PLAYER_ROSTER_RESOLVED|player=n_player;role={role};points={points};carried={carried};floor=5000;map=nazi_zombie_asylum",
            f"      dvar set gauntlet_event GAUNTLET_EVENT|POINTS_APPLIED|player=n_player;points={points};start_round=10;map=nazi_zombie_asylum;carried={carried};floor=5000",
        ]
        return "\n".join(lines) + "\n"

    def _build_valid_stale_reset_log(self, reason: str = "stale_no_pending_transition") -> str:
        lines = [
            "Loading fastfile 'mod'",
            f"      dvar set gauntlet_event GAUNTLET_EVENT|RUN_RESET|reason={reason};prev_cycle=2;prev_stage=3;prev_run_id=stale_run;map=nazi_zombie_prototype",
            "      dvar set gauntlet_active 0",
            "      dvar set gauntlet_next_map ",
            "      dvar set gauntlet_lobby_status ",
            "      dvar set gauntlet_fresh_run 0",
            "      dvar set gauntlet_active 1",
            "      dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|cycle=1;stage=1;map=nazi_zombie_prototype;start_round=1;target_round=10;run_id=run_9999",
            "      dvar set gauntlet_event GAUNTLET_EVENT|PLAYER_ROSTER_RESOLVED|player=n_player;role=late_joiner;points=500;carried=none;floor=500;map=nazi_zombie_prototype",
            "      dvar set gauntlet_event GAUNTLET_EVENT|POINTS_APPLIED|player=n_player;points=500;start_round=1;map=nazi_zombie_prototype;carried=none;floor=500",
        ]
        return "\n".join(lines) + "\n"

    def test_partyless_coop_requires_actual_next_stage_and_same_run(self) -> None:
        log = self._build_valid_coop_transition_log()
        log = "\n".join(line for line in log.splitlines() if "|LOBBY_HANDOFF|" not in line)
        log = log.replace("branch=coop_lobby", "branch=coop_changelevel").replace(
            "systemlink=1;onlinegame=1", "systemlink=0;onlinegame=0").replace(
            "chosen=lobby;reason=real_party_default", "chosen=map;reason=partyless")
        log += (
            "\nLoading fastfile 'nazi_zombie_asylum'\n"
            "      dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|cycle=1;stage=2;map=nazi_zombie_asylum;start_round=2;target_round=4;run_id=run_1234\n"
            "      dvar set gauntlet_event GAUNTLET_EVENT|POINTS_APPLIED|player=n_player;points=1000;carried=560;floor=1000;map=nazi_zombie_asylum\n"
        )
        self.assertEqual(verify_coop.analyze_partyless_coop_advance_log(log)[1], [])
        surplus = log.replace("points=560;map=nazi_zombie_prototype", "points=6200;map=nazi_zombie_prototype").replace(
            "points=1000;carried=560", "points=6200;carried=6200")
        self.assertEqual(verify_coop.analyze_partyless_coop_advance_log(surplus)[1], [])
        for broken in (log.replace("run_id=run_1234\n", "run_id=other\n", 1),
                       log.replace("points=1000;carried=560", "points=500;carried=560"),
                       log.replace("carried=560;floor=1000", "carried=0;floor=1000"),
                       log.replace("chosen=map;reason=partyless", "chosen=lobby;reason=real_party_default")):
            self.assertTrue(verify_coop.analyze_partyless_coop_advance_log(broken)[1])

    def test_valid_coop_transition_passes(self) -> None:
        _, errors = verify_coop.analyze_coop_stage_clear_log(
            self._build_valid_coop_transition_log()
        )
        self.assertEqual(errors, [])

    def test_coop_transition_rejects_solo_mode_or_changelevel_load(self) -> None:
        solo_mode = self._build_valid_coop_transition_log().replace(
            "mode=coop;", "mode=solo;"
        )
        _, errors = verify_coop.analyze_coop_stage_clear_log(solo_mode)
        self.assertTrue(any("mode" in err for err in errors))

        leaked_changelevel = (
            self._build_valid_coop_transition_log()
            + "Loading fastfile 'nazi_zombie_asylum'\n"
        )
        _, errors = verify_coop.analyze_coop_stage_clear_log(leaked_changelevel)
        self.assertTrue(any("ChangeLevel" in err for err in errors))

    def test_coop_transition_requires_the_logged_lobby_branch(self) -> None:
        log = self._build_valid_coop_transition_log()
        path = next(line for line in log.splitlines() if "|TRANSITION_PATH|" in line)
        for mutated in (
            log.replace(path + "\n", ""),
            log.replace("branch=coop_lobby", "branch=solo_changelevel"),
            log.replace("latched=1", "latched=0"),
        ):
            _, errors = verify_coop.analyze_coop_stage_clear_log(mutated)
            self.assertTrue(any("TRANSITION_PATH" in err for err in errors), errors)

    def test_coop_transition_requires_policy_and_ordered_handoff(self) -> None:
        log = self._build_valid_coop_transition_log()
        no_policy = "\n".join(line for line in log.splitlines() if "|TRANSITION_POLICY|" not in line)
        _, errors = verify_coop.analyze_coop_stage_clear_log(no_policy)
        self.assertTrue(any("transition policy" in err for err in errors), errors)
        for mutated in (
            log.replace("step=settled;", "step=exit_level;"),
            log.replace("step=exit_returned;", "step=next_level_queued;").replace(
                "step=next_level_queued;next_map=nazi_zombie_asylum\n----- Server Shutdown",
                "step=exit_returned;next_map=nazi_zombie_asylum\n----- Server Shutdown",
            ),
        ):
            _, errors = verify_coop.analyze_coop_stage_clear_log(mutated)
            self.assertTrue(any("out-of-order lobby handoff" in err for err in errors), errors)

    def test_level_exit_evidence_must_follow_the_transition(self) -> None:
        # The boot-time UI load is in every log, so it proves nothing about exitLevel() (#130).
        log = self._build_valid_coop_transition_log()
        for line in ("----- Server Shutdown -----", "Loading fastfile 'ui'", "      dvar set cl_ingame 0"):
            self.assertIn(line, log)
            log = log.replace(line + "\n", "")
        log = "Loading fastfile 'ui'\n      dvar set cl_ingame 0\n" + log
        _, errors = verify_coop.analyze_coop_stage_clear_log(log)
        self.assertTrue(any("exitLevel(false)" in err for err in errors), errors)
        # Real rig logs stop 2.5s after the handoff, at this line.
        _, errors = verify_coop.analyze_coop_stage_clear_log(log + "----- Server Shutdown -----\n")
        self.assertEqual(errors, [])

    def test_coop_transition_requires_lobby_handoff_dvars(self) -> None:
        missing_status = self._build_valid_coop_transition_log().replace(
            "      dvar set gauntlet_lobby_status NEXT STAGE: C1 S2/4 - Verruckt (Starting R2)\n",
            "",
        )
        _, errors = verify_coop.analyze_coop_stage_clear_log(missing_status)
        self.assertTrue(any("gauntlet_lobby_status" in err for err in errors))

    def test_roster_recovery_analyzers_all_four_roles(self) -> None:
        cases = (
            ("returning", 12400, "12400"),
            ("spectator", 5000, "0"),
            ("late_joiner", 5000, "none"),
            ("reconnecting", 8750, "8750"),
        )
        for role, pts, carried in cases:
            log = self._build_valid_roster_log(role=role, points=pts, carried=carried)
            _, errors = verify_coop.analyze_roster_recovery_log(
                log,
                expected_role=role,
                expected_points=pts,
                expected_carried=carried,
                expected_floor=5000,
            )
            self.assertEqual(errors, [], f"Failed for role={role}: {errors}")

        # Wrong role fails
        bad_role = self._build_valid_roster_log("returning", 5000, "0")
        _, errors = verify_coop.analyze_roster_recovery_log(
            bad_role,
            expected_role="spectator",
            expected_points=5000,
            expected_carried="0",
            expected_floor=5000,
        )
        self.assertTrue(any("role" in err for err in errors))

    def test_stale_reset_analyzer_pass_and_leak_failures(self) -> None:
        _, errors = verify_coop.analyze_stale_reset_log(
            self._build_valid_stale_reset_log("stale_no_pending_transition"),
            expected_reason="stale_no_pending_transition",
            stale_run_id="stale_run",
        )
        self.assertEqual(errors, [])

        _, errors_fresh = verify_coop.analyze_stale_reset_log(
            self._build_valid_stale_reset_log("fresh_run_requested"),
            expected_reason="fresh_run_requested",
            stale_run_id="stale_run",
        )
        self.assertEqual(errors_fresh, [])

        # Leaked stale points fails
        leaked_pts = self._build_valid_stale_reset_log().replace(
            "points=500;carried=none", "points=25000;carried=25000"
        )
        _, errors = verify_coop.analyze_stale_reset_log(
            leaked_pts,
            expected_reason="stale_no_pending_transition",
            stale_run_id="stale_run",
        )
        self.assertTrue(any("500" in err for err in errors))


if __name__ == "__main__":
    unittest.main()
