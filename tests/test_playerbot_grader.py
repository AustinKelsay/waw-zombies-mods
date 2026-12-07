"""Offline Grader contract at the attempt manifest and command-line seams."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness.playerbot_grader import grade_attempt

FIXTURES = ROOT / "tests" / "fixtures" / "playerbot_grader"
GOOD = FIXTURES / "good" / "attempt.json"


class TestPlayerbotGrader(unittest.TestCase):
    def test_independently_labelled_good_route(self):
        verdict = grade_attempt(GOOD)
        self.assertEqual(verdict.outcome, "pass")
        self.assertTrue(verdict.eligibility.eligible)
        self.assertEqual(verdict.t_ms, 8700)
        self.assertEqual(verdict.last_objective, "open_arsenal")
        self.assertIn("frame:4", verdict.proof)
        self.assertIn("log:debit1", verdict.proof)

    def test_paid_but_solid_requires_traversal_and_specific_blocker(self):
        verdict = grade_attempt(FIXTURES / "paid_solid" / "attempt.json")
        self.assertEqual((verdict.outcome, verdict.reason),
                         ("game_assertion_failed", "help_door_still_solid"))
        self.assertTrue(verdict.eligibility.eligible)
        self.assertEqual(verdict.t_ms, 7750)
        self.assertIn("probe:solid3", verdict.proof)
        self.assertIn("input:3", verdict.proof)

    def test_cli_labelled_replay_prints_verdict_and_checks_reason(self):
        command = [sys.executable, str(ROOT / "scripts/grade_playerbot.py"),
                   str(FIXTURES / "paid_solid" / "attempt.json")]
        normal = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(normal.returncode, 0)
        self.assertEqual(json.loads(normal.stdout)["reason"], "help_door_still_solid")
        matching = subprocess.run(command + ["--expect", "game_assertion_failed", "--reason",
                                              "help_door_still_solid"], capture_output=True, text=True)
        self.assertEqual(matching.returncode, 0, matching.stderr)
        self.assertEqual(json.loads(matching.stdout)["outcome"], "game_assertion_failed")
        mismatch = subprocess.run(command + ["--expect", "pass"], capture_output=True, text=True)
        self.assertNotEqual(mismatch.returncode, 0)

    def setUp(self):
        self.manifest = json.loads(GOOD.read_text())
        self.events = [json.loads(line) for line in GOOD.with_name("events.jsonl").read_text().splitlines()]

    def replay(self, events=None, *, settings=None):
        manifest = dict(self.manifest)
        if settings is not None:
            manifest["settings"] = settings
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "attempt.json"
            path.write_text(json.dumps(manifest))
            events = self.events if events is None else events
            path.with_name("events.jsonl").write_text(
                "\n".join(json.dumps(event) for event in events) + "\n")
            return grade_attempt(path)

    @staticmethod
    def event(t_ms, kind, source, **fields):
        return dict(t_ms=t_ms, kind=kind, fields=fields, source=source)

    def finish(self, prefix, end_ms):
        return prefix + [
            self.event(end_ms, "audit", "audit:finished", phase="end", status="normal",
                       coverage=["launch", "settings", "bindings", "bridge", "inputs"]),
            self.event(end_ms, "rig", "rig:finished", state="complete"),
        ]

    def until(self, timestamp):
        return [event for event in self.events if event["t_ms"] < timestamp]

    def test_spawn_points_do_not_count_as_earned(self):
        for event in self.events:
            if event["source"] == "probe:spawn":
                event["fields"]["balance"] = 1500
            if event["source"] == "log:earned1":
                event["fields"].update(amount=200, balance=1700)
            if event["source"] == "log:debit1":
                event["fields"]["balance"] = 700
        verdict = self.replay()
        self.assertEqual((verdict.outcome, verdict.reason),
                         ("controller_stuck", "help_spent_before_earning"))

    def test_concurrent_income_is_reconciled_separately(self):
        debit = next(i for i, event in enumerate(self.events) if event["source"] == "log:debit1")
        self.events.insert(debit, self.event(6500, "score", "log:concurrent", change="income",
                                            amount=60, balance=1560))
        self.events[debit + 1]["fields"]["balance"] = 560
        self.assertEqual(self.replay().outcome, "pass")

    def test_combined_unattributed_delta_does_not_prove_debit(self):
        next(event for event in self.events if event["source"] == "log:debit1")["fields"]["balance"] = 560
        self.assertEqual(self.replay().outcome, "rig_failed")

    def test_repeated_help_charge(self):
        events = self.until(8800)
        events += [
            self.event(8800, "score", "log:earned2", change="income", amount=600, balance=1100),
            self.event(8800, "score", "log:debit2", change="spend", amount=1000,
                       balance=100, target="nacht_help"),
        ]
        verdict = self.replay(self.finish(events, 9000))
        self.assertEqual((verdict.outcome, verdict.reason),
                         ("game_assertion_failed", "help_repeated_charge"))
        self.assertIn("log:debit2", verdict.proof)

    def prompt_attempt(self, *, prompt, angle, healthy=True):
        events = self.until(6200)
        for t_ms in (6200, 6450, 6700, 6950, 7200):
            events += [
                self.event(t_ms, "door", f"blocker:{t_ms}", blocker="nacht_help",
                           state="closed", solid=True),
                self.event(t_ms, "position", f"position:{t_ms}", target="nacht_help",
                           along=-35, across=0, floor_delta=0, facing_error=angle),
                self.event(t_ms, "frame", f"frame:{t_ms}", healthy=healthy, help_prompt=prompt),
            ]
        return self.finish(events, 7250)

    def test_no_prompt_at_verified_valid_approach(self):
        verdict = self.replay(self.prompt_attempt(prompt="none", angle=10))
        self.assertEqual((verdict.outcome, verdict.reason),
                         ("game_assertion_failed", "help_prompt_missing"))
        self.assertEqual(verdict.t_ms, 7200)
        self.assertIn("position:7200", verdict.proof)

    def test_visible_prompt_ignored(self):
        verdict = self.replay(self.prompt_attempt(prompt="1000", angle=10))
        self.assertEqual((verdict.outcome, verdict.reason),
                         ("controller_stuck", "help_prompt_ignored"))

    def test_wrong_angle_is_not_missing_prompt_defect(self):
        verdict = self.replay(self.prompt_attempt(prompt="none", angle=100))
        self.assertEqual((verdict.outcome, verdict.reason),
                         ("controller_stuck", "help_wrong_angle"))

    def test_ambiguous_or_unhealthy_frames_do_not_prove_missing_prompt(self):
        for prompt, healthy in ((None, True), ("none", False)):
            with self.subTest(prompt=prompt, healthy=healthy):
                self.assertEqual(self.replay(self.prompt_attempt(prompt=prompt, angle=10,
                                                                healthy=healthy)).outcome,
                                 "rig_failed")

    def test_wrong_door_cannot_establish_crossing(self):
        for event in self.events:
            if event["source"] == "probe:blocker2":
                event["fields"]["blocker"] = "nacht_stairs"
        self.assertEqual(self.replay().outcome, "rig_failed")

    def test_far_position_alone_does_not_establish_crossing(self):
        events = [event for event in self.events
                  if event["source"] not in ("probe:origin2", "probe:origin3")]
        self.assertEqual(self.replay(events).outcome, "rig_failed")

    def test_interrupted_movement_does_not_establish_crossing(self):
        index = next(i for i, event in enumerate(self.events) if event["source"] == "probe:origin3")
        self.events.insert(index, self.event(6900, "input", "release:early", action="move_forward", edge="up"))
        self.assertEqual(self.replay().outcome, "rig_failed")

    def test_station_event_cannot_substitute_for_panel(self):
        events = self.until(8700)
        for t_ms in (8700, 9100, 9500, 9900, 10300, 10700, 11000):
            events.append(self.event(t_ms, "frame", f"wrong_panel:{t_ms}", healthy=True,
                                     panel="bz_station_perks"))
        verdict = self.replay(self.finish(events, 11100))
        self.assertEqual((verdict.outcome, verdict.reason),
                         ("game_assertion_failed", "arsenal_panel_missing"))
        self.assertIn("log:station1", verdict.proof)
        self.assertIn("wrong_panel:11000", verdict.proof)

    def test_incomplete_panel_capture_not_a_game_defect(self):
        events = self.until(8700)
        events.append(self.event(9000, "frame", "capture:blank", healthy=False, panel=None))
        verdict = self.replay(self.finish(events, 11100))
        self.assertEqual((verdict.outcome, verdict.reason),
                         ("rig_failed", "arsenal_panel_evidence_incomplete"))

    def test_panel_without_new_use_or_station_event_fails(self):
        for source in ("input:5", "log:station1", "input:2"):
            with self.subTest(source=source):
                self.assertEqual(self.replay([event for event in self.events
                                              if event["source"] != source]).outcome,
                                 "rig_failed")

    def test_death_stops_route_even_with_later_success_noise(self):
        index = next(i for i, event in enumerate(self.events) if event["source"] == "log:debit1")
        self.events.insert(index, self.event(6400, "death", "log:death"))
        verdict = self.replay()
        self.assertEqual((verdict.outcome, verdict.reason, verdict.t_ms),
                         ("player_died", "player_died", 6400))
        self.assertNotIn("frame:4", verdict.proof)
        self.assertEqual(verdict.last_objective, "buy_help")

    def test_script_error_and_rig_failure_are_distinct(self):
        events = self.until(6000)
        for kind, fields, expected in (
                ("script_error", {"message": "script runtime error"}, "game_assertion_failed"),
                ("rig", {"state": "failed"}, "rig_failed")):
            with self.subTest(kind=kind):
                verdict = self.replay(self.finish(events + [self.event(6000, kind, "failure", **fields)], 6100))
                self.assertEqual(verdict.outcome, expected)
                self.assertIn("failure", verdict.proof)
                self.assertEqual(verdict.t_ms, 6000)

    def test_missing_unknown_or_mutating_audit_never_eligible(self):
        for status, expected in ((None, "missing_audit"), ("unknown", "unknown_audit"),
                                 ("mutation", "audit_mutation")):
            with self.subTest(status=status):
                events = [event for event in self.events
                          if status is not None or event["kind"] != "audit"]
                if status is not None:
                    events = events[:2] + [self.event(1, "audit", "audit:bridge", status=status)] + events[2:]
                verdict = self.replay(events)
                self.assertFalse(verdict.eligibility.eligible)
                self.assertEqual(verdict.eligibility.reason, expected)

    def test_weak_zombies_ineligible_even_with_clean_route(self):
        settings = dict(self.manifest["settings"], zombie_health="weak")
        verdict = self.replay(settings=settings)
        self.assertFalse(verdict.eligibility.eligible)
        self.assertEqual(verdict.eligibility.reason, "assisted_settings")

    def test_ineligible_cli_nonzero_even_with_expected_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "attempt.json"
            path.write_text(GOOD.read_text())
            path.with_name("events.jsonl").write_text("\n".join(json.dumps(event) for event in self.events
                                                                   if event["kind"] != "audit"))
            command = [sys.executable, str(ROOT / "scripts/grade_playerbot.py"), str(path)]
            for args in ([], ["--expect", "pass"]):
                result = subprocess.run(command + args, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(json.loads(result.stdout)["eligibility"]["eligible"])

    def test_unordered_timeline_is_rig_failure(self):
        self.events[0], self.events[2] = self.events[2], self.events[0]
        verdict = self.replay()
        self.assertEqual((verdict.outcome, verdict.reason),
                         ("rig_failed", "invalid_attempt_evidence"))

    def test_refused_injection_is_ineligible_even_if_marked_normal(self):
        self.events.insert(2, self.event(1, "audit", "audit:refused", status="normal",
                                         phase="observation", scope="bridge",
                                         requested="points 60000", sent=None, reply="refused"))
        verdict = self.replay()
        self.assertFalse(verdict.eligibility.eligible)
        self.assertEqual(verdict.eligibility.reason, "audit_mutation")

    def test_read_only_probe_is_eligible(self):
        self.events.insert(2, self.event(1, "audit", "audit:probe", status="normal",
                                         phase="observation", scope="bridge",
                                         requested="probe players", sent="probe players", reply="ok"))
        self.assertTrue(self.replay().eligibility.eligible)

    def test_no_prompt_short_window_not_enough(self):
        events = [event for event in self.prompt_attempt(prompt="none", angle=10)
                  if event["t_ms"] < 7000]
        self.assertEqual(self.replay(self.finish(events, 7250)).outcome, "rig_failed")

    def test_wrong_angle_missing_capture_is_not_proven_controller_failure(self):
        events = self.prompt_attempt(prompt=None, angle=100, healthy=False)
        self.assertEqual(self.replay(events).outcome, "rig_failed")

    def test_paid_solid_requires_reaching_doorway(self):
        events = [json.loads(line) for line in
                  (FIXTURES / "paid_solid" / "events.jsonl").read_text().splitlines()]
        for event in events:
            if event["kind"] == "position" and event["t_ms"] >= 6750:
                event["fields"]["along"] = -80
        self.assertEqual(self.replay(events).outcome, "rig_failed")

    def test_equal_time_failure_retains_capture_order(self):
        events = self.prompt_attempt(prompt="none", angle=10)
        events.insert(-2, self.event(7200, "death", "log:death"))
        verdict = self.replay(events)
        self.assertEqual(verdict.reason, "help_prompt_missing")

    def test_help_use_requires_a_real_edge_not_duplicate_down(self):
        index = next(i for i, event in enumerate(self.events) if event["source"] == "input:1")
        self.events.insert(index, self.event(6250, "input", "duplicate:down", action="use", edge="down"))
        self.assertEqual(self.replay().outcome, "rig_failed")

    def test_wrong_map_or_no_frontend_cannot_pass(self):
        for source in ("frame:1", "log:spawn"):
            with self.subTest(source=source):
                self.assertEqual(self.replay([event for event in self.events
                                              if event["source"] != source]).outcome,
                                 "rig_failed")

    def test_prompt_window_does_not_require_exact_sample_at_deadline(self):
        events = self.prompt_attempt(prompt="none", angle=10)
        for event in events:
            if event["t_ms"] == 7200:
                event["t_ms"] = 7210
        self.assertEqual(self.replay(events).reason, "help_prompt_missing")

    def test_closed_blocker_must_be_fresh_before_use(self):
        events = [event for event in self.events if event["source"] != "probe:before_use"]
        self.assertEqual(self.replay(events).outcome, "rig_failed")

    def test_open_blocker_must_be_fresh_at_crossing(self):
        events = [event for event in self.events if event["source"] != "probe:after_cross"]
        self.assertEqual(self.replay(events).outcome, "rig_failed")

    def test_earlier_supported_solid_failure_not_replaced_by_later_debit(self):
        events = [json.loads(line) for line in
                  (FIXTURES / "paid_solid" / "events.jsonl").read_text().splitlines()]
        events = [event for event in events if event["t_ms"] < 7900]
        events += [
            self.event(7900, "score", "log:earned_more", change="income", amount=600, balance=1100),
            self.event(7900, "score", "log:charged_again", change="spend", amount=1000,
                       balance=100, target="nacht_help"),
        ]
        verdict = self.replay(self.finish(events, 8000))
        self.assertEqual(verdict.reason, "help_door_still_solid")
        self.assertEqual(verdict.t_ms, 7750)

    def test_wrong_debit_without_witnessed_use_is_not_a_game_defect(self):
        events = [event for event in self.events if event["source"] != "input:1"]
        next(event for event in events if event["source"] == "log:debit1")["fields"].update(
            amount=900, balance=600)
        self.assertEqual(self.replay(events).outcome, "rig_failed")

    def test_missing_prompt_even_if_use_attempted(self):
        events = self.prompt_attempt(prompt="none", angle=10)
        events.insert(next(i for i, event in enumerate(events) if event["t_ms"] == 6700),
                      self.event(6600, "input", "blind_use", action="use", edge="down"))
        self.assertEqual(self.replay(events).reason, "help_prompt_missing")

    def test_missing_prompt_precedes_late_corrupt_score(self):
        events = self.prompt_attempt(prompt="none", angle=10)[:-2]
        events.append(self.event(7300, "score", "unknown:score", change=None, balance=None))
        self.assertEqual(self.replay(self.finish(events, 7400)).reason, "help_prompt_missing")

    def test_unknown_spend_after_earning_is_not_allowed(self):
        debit = next(i for i, event in enumerate(self.events) if event["source"] == "log:debit1")
        self.events.insert(debit, self.event(6400, "score", "log:ammo", change="spend",
                                            target="ammo", amount=200, balance=1300))
        self.events[debit + 1]["fields"]["balance"] = 300
        self.assertEqual(self.replay().reason, "spend_target_unknown")

    def wall_buy(self, *, target="kar98k:gun", amount=200, earned=1200):
        index = next(i for i, event in enumerate(self.events) if event["source"] == "objective:1")
        self.events[index:index] = [
            self.event(610, "frame", "wall:before", healthy=True, shop_prompt=target,
                       visible_score=500, equipped="colt", clip=0, reserve=0),
            self.event(620, "input", "wall:use", action="use", edge="down"),
            self.event(630, "purchase", "wall:accepted", target=target),
            self.event(640, "score", "wall:debit", change="spend", target=target,
                       amount=amount, balance=500-amount),
            self.event(650, "input", "wall:release", action="use", edge="up"),
            self.event(660, "frame", "wall:after", healthy=True, shop_prompt=None,
                       visible_score=500-amount, equipped="kar98k", clip=5, reserve=25),
        ]
        next(e for e in self.events if e["source"] == "log:earned1")["fields"].update(
            balance=500-amount+earned, amount=earned, round=2)
        next(e for e in self.events if e["source"] == "frame:2")["fields"]["visible_score"] = 500-amount+earned
        next(e for e in self.events if e["source"] == "log:debit1")["fields"]["balance"] = 500-amount+earned-1000

    def test_wall_debit_requires_gross_1200_to_fund_help(self):
        self.wall_buy()
        verdict = self.replay()
        self.assertEqual(verdict.outcome, "pass")
        self.assertEqual(verdict.economy["gross_income"], 1200)
        self.assertEqual(verdict.economy["wall_spend"], 200)
        self.assertEqual(verdict.economy["first_funded"], {"balance": 1500, "round": 2, "t_ms": 6000})
        self.assertEqual(verdict.economy["help_spend"], 1000)
        self.assertIn("wall:accepted", verdict.proof)

    def test_carbine_purchase_with_separately_reconciled_income(self):
        self.wall_buy(target="carbine:gun", amount=600, earned=1500)
        self.events.append(self.event(605, "score", "income:before_carbine",
                                      change="income", amount=100, balance=600))
        for event in self.events:
            if event["source"] == "wall:before":
                event["fields"]["visible_score"] = 600
            if event["source"] == "wall:debit":
                event["fields"]["balance"] = 0
            if event["source"] == "wall:after":
                event["fields"].update(visible_score=0, equipped="carbine")
            if event["source"] == "log:earned1":
                event["fields"]["balance"] = 1500
            if event["source"] == "frame:2":
                event["fields"]["visible_score"] = 1500
            if event["source"] == "log:debit1":
                event["fields"]["balance"] = 500
        self.events.sort(key=lambda e: e["t_ms"])
        verdict = self.replay()
        self.assertEqual(verdict.outcome, "pass")
        self.assertEqual(verdict.economy["gross_income"], 1600)
        self.assertEqual(verdict.economy["wall_spend"], 600)

    def test_matching_ammo_refill_debit_requires_hud_ammo_increase(self):
        self.wall_buy(earned=1300)
        self.events += [
            self.event(800, "frame", "ammo:before", healthy=True, shop_prompt="kar98k:ammo",
                       visible_score=300, equipped="kar98k", clip=0, reserve=0),
            self.event(850, "input", "ammo:use", action="use", edge="down"),
            self.event(870, "purchase", "ammo:accepted", target="kar98k:ammo"),
            self.event(890, "score", "ammo:debit", change="spend", target="kar98k:ammo",
                       amount=100, balance=200),
            self.event(930, "input", "ammo:release", action="use", edge="up"),
            self.event(970, "frame", "ammo:after", healthy=True, visible_score=200,
                       equipped="kar98k", clip=0, reserve=25),
        ]
        next(e for e in self.events if e["source"] == "log:earned1")["fields"]["balance"] = 1500
        next(e for e in self.events if e["source"] == "frame:2")["fields"]["visible_score"] = 1500
        next(e for e in self.events if e["source"] == "log:debit1")["fields"]["balance"] = 500
        self.events.sort(key=lambda e: e["t_ms"])
        verdict = self.replay()
        self.assertEqual(verdict.outcome, "pass")
        self.assertEqual(verdict.economy["ammo_spend"], 100)
        next(e for e in self.events if e["source"] == "ammo:after")["fields"]["reserve"] = 0
        self.assertEqual(self.replay().outcome, "rig_failed")

    def test_early_help_after_wall_purchase_is_red(self):
        self.wall_buy(earned=1000)
        self.assertEqual(self.replay().reason, "help_spent_before_earning")

    def test_wall_debit_needs_actual_purchase_and_fresh_hud(self):
        self.wall_buy()
        for source in ("wall:accepted", "wall:before", "wall:after"):
            with self.subTest(source=source):
                events = [e for e in self.events if e["source"] != source]
                self.assertEqual(self.replay(events).outcome, "rig_failed")

    def test_wall_wrong_price_is_rejected(self):
        self.wall_buy(amount=100)
        self.assertNotEqual(self.replay().outcome, "pass")

    def box_trade(self, *, take=True):
        for event in self.events:
            if event["source"] == "log:earned1":
                event["fields"].update(amount=1450, balance=1950)
            if event["source"] == "frame:2":
                event["fields"]["visible_score"] = 1950
            if event["source"] == "log:debit1":
                event["fields"]["balance"] = 950
            if event["t_ms"] >= 7500:
                event["t_ms"] += 4000
        i = next(i for i, event in enumerate(self.events) if event["source"] == "objective:4")
        rows = [
            self.event(7500, "frame", "box:before", healthy=True, shop_prompt="box:spin",
                       visible_score=950, equipped="colt", clip=0, reserve=0,
                       primaries=["colt", "kar98k"]),
            self.event(7550, "input", "box:spin_use", action="use", edge="down"),
            self.event(7600, "purchase", "box:accepted", target="box:spin"),
            self.event(7601, "score", "box:debit", change="spend", target="box:spin", amount=950, balance=0),
            self.event(7630, "input", "box:spin_release", action="use", edge="up"),
            self.event(7700, "frame", "box:spinning", healthy=True, shop_prompt="box:spinning", visible_score=0),
            self.event(9000, "frame", "box:offer", healthy=True, shop_prompt="box:trade",
                       visible_score=0, equipped="colt", clip=0, reserve=0, offer=None,
                       primaries=["colt", "kar98k"]),
        ]
        if take:
            rows += [
                self.event(9020, "inventory", "box:old_inventory",
                           primaries=["zombie_colt", "zombie_kar98k"],
                           weapons=["zombie_colt", "zombie_kar98k"]),
                self.event(9050, "input", "box:trade_use", action="use", edge="down"),
                self.event(9080, "box_give", "box:native_give", weapon="zombie_thompson",
                           fresh=True, map="nazi_zombie_prototype"),
                self.event(9130, "input", "box:trade_release", action="use", edge="up"),
                self.event(9250, "inventory", "box:new_inventory",
                           primaries=["zombie_thompson", "zombie_kar98k"],
                           weapons=["zombie_thompson", "zombie_kar98k"]),
                self.event(9300, "frame", "box:after_trade", healthy=True, shop_prompt="none",
                           visible_score=0, equipped="thompson", clip=20, reserve=100,
                           primaries=["thompson", "kar98k"]),
            ]
        self.events[i:i] = rows

    def test_box_grant_requires_second_use_and_inventory(self):
        self.box_trade()
        verdict = self.replay()
        self.assertEqual(verdict.outcome, "pass", verdict)
        self.assertEqual(verdict.economy["box_spend"], 950)
        self.assertEqual(verdict.economy["box"]["granted"], "zombie_thompson")
        self.assertEqual(verdict.economy["box"]["retained"], ["zombie_kar98k"])
        self.assertEqual(verdict.economy["box"]["replaced"], ["zombie_colt"])
        for source in ("box:trade_use", "box:native_give", "box:new_inventory", "box:after_trade"):
            with self.subTest(source=source):
                self.assertEqual(self.replay([e for e in self.events if e["source"] != source]).outcome,
                                 "rig_failed")

    def test_box_spin_alone_does_not_prove_receipt(self):
        self.box_trade(take=False)
        verdict = self.replay()
        self.assertEqual(verdict.outcome, "pass")
        self.assertEqual(verdict.economy["box"]["outcome"], "not_taken")
        self.assertIsNone(verdict.economy["box"]["granted"])

    def test_box_charge_before_physical_crossing_is_red(self):
        self.box_trade(take=False)
        rows = [e for e in self.events if e["source"].startswith("box:")]
        self.events = [e for e in self.events if not e["source"].startswith("box:")]
        for i, event in enumerate(rows):
            event["t_ms"] = 6610 + 5*i
        self.events.extend(rows)
        self.events.sort(key=lambda e: e["t_ms"])
        self.assertEqual(self.replay().reason, "box_before_help_crossing")

    def test_box_offhand_grant_retains_both_primary_slots(self):
        self.box_trade()
        for e in self.events:
            if e["source"] == "box:native_give":
                e["fields"]["weapon"] = "stielhandgranate"
            if e["source"] == "box:new_inventory":
                e["fields"].update(primaries=["zombie_colt", "zombie_kar98k"],
                                   weapons=["zombie_colt", "zombie_kar98k", "stielhandgranate"])
            if e["source"] == "box:after_trade":
                e["fields"].update(equipped="colt", clip=0, reserve=0,
                                   primaries=["colt", "kar98k"], offhands={"stick_grenade": 2})
        verdict = self.replay()
        self.assertEqual(verdict.outcome, "pass")
        self.assertTrue(verdict.economy["box"]["offhand"])
        self.assertEqual(verdict.economy["box"]["replaced"], [])
        self.assertEqual(verdict.economy["box"]["retained"], ["zombie_colt", "zombie_kar98k"])

    def test_shop_debit_can_be_observed_after_bounded_release(self):
        self.wall_buy()
        next(e for e in self.events if e["source"] == "wall:release")["t_ms"] = 625
        self.events.sort(key=lambda e: e["t_ms"])
        self.assertEqual(self.replay().outcome, "pass")

    def test_unknown_spend_identity_is_evidence_failure(self):
        next(event for event in self.events if event["source"] == "log:debit1")["fields"]["target"] = None
        self.assertEqual(self.replay().outcome, "rig_failed")

    def test_ambiguous_panel_label_cannot_prove_mismatch(self):
        events = self.until(8700)
        for t_ms in range(8700, 11101, 400):
            events.append(self.event(t_ms, "frame", f"ambiguous:{t_ms}", healthy=True, panel="unknown"))
        self.assertEqual(self.replay(self.finish(events, 11200)).outcome, "rig_failed")

    def test_open_help_no_traversal_is_controller_stall_when_witnessed(self):
        events = self.until(6700)
        for t_ms in (6750, 7000, 7250, 7500, 7750):
            events += [
                self.event(t_ms, "position", f"pos:{t_ms}", target="nacht_help",
                           along=-35, across=2, floor_delta=0, facing_error=10),
                self.event(t_ms, "door", f"door:{t_ms}", blocker="nacht_help",
                           state="open", solid=False),
                self.event(t_ms, "frame", f"frame:{t_ms}", healthy=True, panel="none"),
            ]
        verdict = self.replay(self.finish(events, 7800))
        self.assertEqual((verdict.outcome, verdict.reason),
                         ("controller_stuck", "help_traversal_not_attempted"))

    def test_station_prompt_ignored_is_controller_stall_when_witnessed(self):
        events = self.until(8000)
        for t_ms in (8000, 8250, 8500, 8750, 9000):
            events += [
                self.event(t_ms, "position", f"pos:{t_ms}", target="arsenal",
                           distance=40, facing_error=5),
                self.event(t_ms, "frame", f"frame:{t_ms}", healthy=True,
                           station_prompt="arsenal", panel="none"),
            ]
        verdict = self.replay(self.finish(events, 9100))
        self.assertEqual((verdict.outcome, verdict.reason),
                         ("controller_stuck", "arsenal_prompt_ignored"))

    def test_frontend_highlight_without_actual_selection_cannot_pass(self):
        self.assertEqual(self.replay([event for event in self.events
                                      if event["source"] != "input:frontend"]).outcome,
                         "rig_failed")
