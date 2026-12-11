"""End-of-game evidence writer, end to end, offline (#289 take 9).

Take 9 crashed while saving survival.json (a stale RoundLull field). A live take must never crash while
it saves its results, so these tests run the real writer with realistic state: a real RoundLull driven
through a round change and a cleared wave, combat track entries, shop journal, motion and report payloads.
The output directory is repo-local (``.test-scratch``, git-ignored), never /tmp.
"""
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_evidence_writer as writer  # noqa: E402
from waw_harness.playerbot_survival_mode import RoundLull  # noqa: E402

SCRATCH = ROOT / ".test-scratch"


def scratch_dir():
    SCRATCH.mkdir(exist_ok=True)
    return tempfile.TemporaryDirectory(prefix="evidence-", dir=SCRATCH)


def navigation_record(reason, outcome, abort_reason=None):
    """One navigation trip record as the survival pilot keeps it (#372): the navigate evidence plus its reason."""
    return {"reason": reason, "navigation_source": "engine_guided", "target": "pf587_auto1" if reason == "repair"
            else "kar98k_wall", "outcome": outcome, "abort_reason": abort_reason,
            "start": {"eye": [-120.0, 40.0], "yaw": 90.0}, "arrival": {"units": 9.4, "reach": 36} if outcome == "arrived" else None,
            "pieces": {"forward": 14, "turn": 6}, "side_steps": 0, "turn_applied_counts": [4, 3],
            "path": [[-120.0, 40.0], [-96.0, 40.0]], "path_truncated": False}


def repair_record(outcome="arrived"):
    """A repair trip record carrying its own navigation block (#372)."""
    navigation = navigation_record("repair", outcome, None if outcome == "arrived" else "zombie_threat")
    return {"window": "pf587_auto1", "round": 2, "target": "pf587_auto1", "navigation_source": "engine_guided",
            "start_units_from_board": 271.0, "outcome": "repaired" if outcome == "arrived" else None,
            "abort_reason": navigation["abort_reason"], "navigation": navigation, "return": None, "end": None}


class FakePilot:
    """The survival pilot's evidence surface: a real RoundLull, navigation and repair trip records, finished flag."""

    def __init__(self):
        self.lull = RoundLull()
        self.navigation_trips = [navigation_record("spawn", "arrived"),
                                 navigation_record("resupply", "aborted", "zombie_threat")]
        self.repair_trips = [repair_record("arrived")]
        self._finished = False

    def finished(self):
        return self._finished


def realistic_pilot():
    pilot = FakePilot()
    pilot.lull.observe_round(2, 100.0)     # round 2 begins: no lull yet
    pilot.lull.observe_targets(9, 101.0)   # a wave spawns: active
    pilot.lull.observe_targets(0, 140.5)   # the wave clears: between waves from 140.5
    pilot._finished = False
    return pilot


def realistic_track():
    return [
        {"movement": "kite_left", "advance_gate": "hold", "emergency_gate": None,
         "sample": {"eye": [10.0, 4.0, 60.0]}},
        {"movement": None, "advance_gate": "advance", "emergency_gate": None,
         "sample": {"eye": [12.0, 4.5, 60.0]}},
        {"movement": "retreat", "advance_gate": "hold", "emergency_gate": "backpedal",
         "sample": {"eye": [11.0, 4.2, 60.0]}},
    ]


def realistic_report():
    return {"shots": 91, "hit_awards": 38, "kills": 15, "reload_completions": 2, "knife_attempts": 3,
            "angular_error_denominator": 91, "shot_brackets": []}


def realistic_motion():
    return {"passed": True, "maneuver_dwell": {"reload_walk": {"reload_overlap_s": 1.25}}}


class SurvivalEvidenceTests(unittest.TestCase):
    def test_the_survival_payload_reads_the_real_lull_fields_and_counts_the_gates(self):
        payload = writer.survival_evidence(
            pilot=realistic_pilot(), resupply_log=[{"trip": 1}], resupply_pending=None,
            repair_log=[{"repair": "started"}], repair_frames=4, track=realistic_track(),
            scene_status={"recognized": 3}, spawn_gun_tries=2, run_s=412.5)
        self.assertEqual(payload["lull"], {"wave_active": False, "cleared_at": 140.5})
        self.assertEqual(payload["advance_gates"], {"hold": 2, "advance": 1})
        self.assertEqual(payload["emergency_gates"], {"backpedal": 1})
        self.assertEqual(payload["kite_decisions"], ["kite_left", "retreat"])
        self.assertEqual([t["outcome"] for t in payload["repair_trips"]], ["repaired"])
        self.assertEqual(payload["spawn_gun_tries"], 2)

    def test_engine_guided_pieces_carry_their_provenance_and_stay_out_of_the_landmark_decisions(self):
        # #289 take 19: an engine piece records kite_source, heading and gain. Only pressed pieces are listed as kites.
        engine_entry = {
            "movement": "retreat", "movement_dispatched": True, "kite_source": "engine_guided",
            "advance_gate": "hold", "emergency_gate": "far", "engine_gate": "kite", "round": 2, "decision_at": 150.25,
            "engine": {"maneuver": "retreat", "key": "s", "heading_deg": 180.0, "relative_heading_deg": 180.0,
                       "gain_units": 123.5, "trigger": "swarm"},
            "sample": {"eye": [0.0, 0.0, 64.0]}}
        refused_entry = {
            "movement": "strafe_left", "movement_dispatched": False, "kite_source": None,
            "advance_gate": "hold", "emergency_gate": "far", "engine_gate": "kite",
            "engine": {"maneuver": "strafe_left", "key": "a", "heading_deg": 90.0, "relative_heading_deg": 90.0,
                       "gain_units": 27.9, "trigger": "swarm"}, "sample": None}
        cornered_entry = {"movement": None, "advance_gate": "hold", "emergency_gate": "far",
                          "engine_gate": "cornered", "sample": None}
        payload = writer.survival_evidence(
            pilot=realistic_pilot(), resupply_log=[], resupply_pending=None, repair_log=[], repair_frames=0,
            track=realistic_track() + [engine_entry, refused_entry, cornered_entry],
            scene_status={}, spawn_gun_tries=0, run_s=412.5)
        self.assertEqual(payload["kite_decisions"], ["kite_left", "retreat"])
        self.assertEqual(payload["engine_kites"], [{
            "maneuver": "retreat", "kite_source": "engine_guided", "key": "s", "heading_deg": 180.0,
            "relative_heading_deg": 180.0, "gain_units": 123.5, "trigger": "swarm", "round": 2, "decision_at": 150.25}])
        self.assertEqual(payload["engine_gates"], {"kite": 2, "cornered": 1})
        self.assertEqual(payload["run_s"], 412.5)
        self.assertFalse(payload["finished"])

    def test_navigation_trips_and_repair_navigation_are_carried_through_unchanged(self):
        pilot = realistic_pilot()
        payload = writer.survival_evidence(pilot=pilot, resupply_log=[], resupply_pending=None, repair_log=[],
                                           repair_frames=0, track=[], scene_status={}, spawn_gun_tries=0, run_s=0.0)
        self.assertEqual([t["reason"] for t in payload["navigation_trips"]], ["spawn", "resupply"])
        self.assertEqual(payload["navigation_trips"][0]["outcome"], "arrived")
        self.assertEqual(payload["navigation_trips"][1]["abort_reason"], "zombie_threat")
        self.assertEqual(payload["repair_trips"][0]["navigation"]["outcome"], "arrived")
        self.assertEqual(payload["repair_trips"][0]["navigation"]["arrival"]["reach"], 36)
        self.assertEqual(payload["repair_trips"][0]["navigation"]["path"], [[-120.0, 40.0], [-96.0, 40.0]])

    def test_an_aborted_repair_navigation_keeps_its_abort_reason_on_the_trip(self):
        pilot = FakePilot()
        pilot.repair_trips = [repair_record("aborted")]
        payload = writer.survival_evidence(pilot=pilot, resupply_log=[], resupply_pending=None, repair_log=[],
                                           repair_frames=0, track=[], scene_status={}, spawn_gun_tries=0, run_s=0.0)
        self.assertIsNone(payload["repair_trips"][0]["outcome"])
        self.assertEqual(payload["repair_trips"][0]["abort_reason"], "zombie_threat")

    def test_a_lull_that_is_still_in_a_wave_reports_it_active_and_no_clear_time(self):
        pilot = FakePilot()
        pilot.lull.observe_round(1, 0.0)
        pilot.lull.observe_targets(6, 5.0)
        payload = writer.survival_evidence(pilot=pilot, resupply_log=[], resupply_pending=None, repair_log=[],
                                           repair_frames=0, track=[], scene_status={}, spawn_gun_tries=0, run_s=0.0)
        self.assertEqual(payload["lull"], {"wave_active": True, "cleared_at": None})


class ShopEvidenceTests(unittest.TestCase):
    def test_only_hud_confirmed_purchases_are_listed_as_purchases(self):
        journal = [{"reason": "wall", "balance": 500}, {"reason": "wall_hud_confirmed", "balance": 300},
                   {"reason": "box_decline"}]
        payload = writer.shop_evidence(
            enabled=True, spawn_balance=500, name_labels=["colt"], prompt_labels=["kar98k:gun"],
            wall_cues=[], ticks=[{"tick": 1}], dispatched_use=[{"reason": "wall"}], journal=journal,
            spawn_approach={"tries": 1}, purchase_corroboration=[],
            ocr_informational={"clip": {"value": 2, "frame_t": 4.0, "done_t": 4.1}})
        self.assertEqual(payload["purchases"], [{"reason": "wall_hud_confirmed", "balance": 300}])
        self.assertEqual(payload["ocr_informational"]["clip"]["value"], 2)  # evidence only
        self.assertEqual(payload["exemplar_labels"], {"name": ["colt"], "prompt": ["kar98k:gun"]})
        self.assertEqual(payload["spawn_approach"], {"tries": 1})


class ReportChecksTests(unittest.TestCase):
    def test_a_good_take_passes_every_report_check(self):
        checks = writer.report_checks(realistic_report(), continuity={"passed": True},
                                      motion=realistic_motion(), recoveries=[{"passed": True}])
        self.assertEqual([name for name, _, _ in checks][:3], ["real_shots", "real_hit_awards", "real_kills"])
        self.assertTrue(all(passed for _, passed, _ in checks))

    def test_a_take_with_no_kills_fails_only_the_kill_check(self):
        report = dict(realistic_report(), kills=0)
        checks = dict((name, passed) for name, passed, _ in writer.report_checks(
            report, continuity={"passed": True}, motion=realistic_motion(), recoveries=[{"passed": True}]))
        self.assertFalse(checks["real_kills"])
        self.assertTrue(checks["real_shots"])

    def test_the_shot_pose_check_needs_one_denominator_per_shot(self):
        report = dict(realistic_report(), angular_error_denominator=90)
        checks = dict((name, passed) for name, passed, _ in writer.report_checks(
            report, continuity={"passed": True}, motion=realistic_motion(), recoveries=[]))
        self.assertFalse(checks["shot_notification_pose"])


class EndOfGameWriteTests(unittest.TestCase):
    def files(self, pilot=None):
        track = realistic_track()
        shop = writer.shop_evidence(
            enabled=True, spawn_balance=500, name_labels=["colt"], prompt_labels=["kar98k:gun"],
            wall_cues=[{"centre": .5}], ticks=[{"tick": 1}], dispatched_use=[{"reason": "wall"}],
            journal=[{"reason": "wall_hud_confirmed", "balance": 300}], spawn_approach={"tries": 1},
            purchase_corroboration=[{"engine_weapons_private": ["kar98k"]}])
        files = {
            "shop.json": shop,
            "combat-private.json": {"samples": track, "events": [], "report": realistic_report()},
            "combat-metrics.json": realistic_report(),
            "motion.json": realistic_motion(),
            "input_log.json": [[1.0, "key_down", "w"]],
            "input_attempt_log.json": [],
            "audit.json": {"eligibility": {"invulnerability": False}},
        }
        if pilot is not None:
            files["survival.json"] = writer.survival_evidence(
                pilot=pilot, resupply_log=[], resupply_pending=None, repair_log=[], repair_frames=2,
                track=track, scene_status={"recognized": 1}, spawn_gun_tries=1, run_s=300.0)
        return files

    def test_a_survival_take_writes_every_evidence_file_as_strict_json(self):
        with scratch_dir() as directory:
            errors = writer.write_evidence_files(directory, self.files(realistic_pilot()))
            self.assertEqual(errors, {})
            written = sorted(p.name for p in Path(directory).iterdir())
            self.assertEqual(written, ["audit.json", "combat-metrics.json", "combat-private.json", "input_attempt_log.json",
                                       "input_log.json", "motion.json", "shop.json", "survival.json"])
            survival = json.loads((Path(directory) / "survival.json").read_text())
            self.assertEqual(survival["lull"], {"wave_active": False, "cleared_at": 140.5})
            self.assertEqual([t["reason"] for t in survival["navigation_trips"]], ["spawn", "resupply"])
            self.assertEqual(survival["navigation_trips"][1]["abort_reason"], "zombie_threat")
            self.assertEqual(survival["repair_trips"][0]["navigation"]["outcome"], "arrived")
            self.assertEqual(json.loads((Path(directory) / "shop.json").read_text())["purchases"][0]["balance"], 300)

    def test_a_non_survival_take_writes_no_survival_file(self):
        with scratch_dir() as directory:
            writer.write_evidence_files(directory, self.files(None))
            self.assertFalse((Path(directory) / "survival.json").exists())

    def test_one_payload_that_cannot_be_serialised_does_not_stop_the_other_files(self):
        with scratch_dir() as directory:
            files = self.files(realistic_pilot())
            files["motion.json"] = dict(realistic_motion(), speed=math.nan)  # strict JSON rejects NaN
            errors = writer.write_evidence_files(directory, files)
            self.assertIn("motion.json", errors)
            self.assertFalse((Path(directory) / "motion.json").exists())
            self.assertTrue((Path(directory) / "survival.json").exists())
            self.assertTrue((Path(directory) / "shop.json").exists())
            recorded = json.loads((Path(directory) / writer.ERRORS_FILE).read_text())
            self.assertIn("motion.json", recorded)

    def test_a_payload_with_a_non_json_object_is_recorded_not_raised(self):
        with scratch_dir() as directory:
            files = self.files(realistic_pilot())
            files["audit.json"] = {"bad": object()}
            errors = writer.write_evidence_files(directory, files)
            self.assertIn("audit.json", errors)
            self.assertTrue((Path(directory) / "survival.json").exists())

    def test_a_take_without_errors_writes_no_error_file(self):
        with scratch_dir() as directory:
            writer.write_evidence_files(directory, self.files(realistic_pilot()))
            self.assertFalse((Path(directory) / writer.ERRORS_FILE).exists())


if __name__ == "__main__":
    unittest.main()
