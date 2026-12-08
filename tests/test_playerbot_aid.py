"""Offline contract for the explicit test-profile invulnerability aid (#252 finish line).

The aid is a single declared ``invuln 1`` request on the leased test build. It
removes death as a confounder for one movement diagnostic and nothing else. Any
archive carrying it is labelled an aided movement diagnostic and can never earn
survival, combat-skill, reference or cohort credit.
"""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT / "scripts", ROOT / "tests" / "scenarios"):
    sys.path.insert(0, str(path))

from waw_harness import bridge
from waw_harness import playerbot_grader as grader
from waw_harness.playerbot import AttemptAudit, IntegrityError

FIXTURES = ROOT / "tests" / "fixtures" / "playerbot_grader"
GOOD = FIXTURES / "good" / "attempt.json"
SCOPES = ["launch", "settings", "bindings", "bridge", "inputs"]
LAUNCH = {"invulnerability": True, "aim_source": "engine_guided"}
ACK = "BZT|ACK|seq=5;cmd=invuln;nonce=abc1;t=1234;ok=1;invuln=1"


def aid_event(t_ms, *, requested="invuln 1", sent="invuln 1", reply=ACK, seq=5, nonce="abc1", owner="aid"):
    return dict(t_ms=t_ms, kind="audit", source=f"audit:aid:{seq}",
                fields=dict(phase="observation", status="normal", scope="bridge", owner=owner,
                            requested=requested, sent=sent, reply=reply, seq=seq, nonce=nonce))


class AidBridgeTests(unittest.TestCase):
    def test_only_the_declared_invulnerability_command_is_valid_for_the_aid_owner(self):
        self.assertEqual(bridge.AID_COMMAND, "invuln 1")
        self.assertEqual(bridge.validate_command("invuln 1", owner="aid"), "invuln 1")
        for command in ("invuln 0", "invuln 2", "invuln 1;points 99", "points 1000", "probe world"):
            with self.subTest(command=command), self.assertRaises(bridge.BridgeError):
                bridge.validate_command(command, owner="aid")

    def test_grader_and_bridge_agree_on_the_aid_command_and_owner(self):
        self.assertEqual(grader.AID_COMMAND, bridge.AID_COMMAND)
        self.assertEqual(grader.AID_OWNER, bridge.AID_OWNER)


class AidAuditTests(unittest.TestCase):
    def test_undeclared_aid_is_contaminated_and_refused(self):
        audit = AttemptAudit()
        with self.assertRaises(IntegrityError):
            audit.check_command("invuln 1", owner="aid")
        self.assertEqual(audit.report()["eligibility"], "contaminated")

    def test_declared_aid_without_an_engine_reply_is_unauditable_not_aided(self):
        audit = AttemptAudit()
        audit.declare_aid(launch=LAUNCH, launch_sha256="0" * 64)
        audit.check_command("invuln 1", owner="aid")
        self.assertEqual(audit.report()["eligibility"], "unauditable")

    def test_declared_aid_is_accepted_once_and_labels_the_archive_aided(self):
        audit = AttemptAudit()
        audit.declare_aid(launch=LAUNCH, launch_sha256="f" * 64)
        self.assertEqual(audit.check_command("invuln 1", owner="aid"), "invuln 1")
        audit.record("bridge_reply", cmd="invuln 1", seq=1, ack=ACK, owner="aid", events=[], presses=1)
        report = audit.report()
        self.assertEqual(report["eligibility"], "aided")
        declared, = [r for r in report["records"] if r["kind"] == "aid_declared"]
        self.assertEqual(declared["launch_sha256"], "f" * 64)
        self.assertEqual(declared["command"], "invuln 1")

    def test_declaration_requires_the_pre_boot_launch_record(self):
        for launch in ({}, {"invulnerability": False, "aim_source": "engine_guided"},
                       {"invulnerability": True, "aim_source": "human"}):
            with self.subTest(launch=launch), self.assertRaises(IntegrityError):
                AttemptAudit().declare_aid(launch=launch, launch_sha256="0" * 64)

    def test_declaration_after_bridge_traffic_is_refused(self):
        audit = AttemptAudit()
        audit.check_command("probe world")
        with self.assertRaises(IntegrityError):
            audit.declare_aid(launch=LAUNCH, launch_sha256="0" * 64)

    def test_declared_aid_still_rejects_other_mutations_and_observer_invulnerability(self):
        audit = AttemptAudit()
        audit.declare_aid(launch=LAUNCH, launch_sha256="0" * 64)
        for requested, owner in (("invuln 2", "aid"), ("invuln 1", "observer"), ("points 1000", "aid")):
            with self.subTest(requested=requested, owner=owner), self.assertRaises(IntegrityError):
                audit.check_command(requested, owner=owner)
        self.assertEqual(audit.report()["eligibility"], "contaminated")

    def test_unauditable_beats_aided_in_the_label(self):
        audit = AttemptAudit()
        audit.declare_aid(launch=LAUNCH, launch_sha256="0" * 64)
        audit.missing("bridge", "missing ACK", cmd="invuln 1", seq=1)
        self.assertEqual(audit.report()["eligibility"], "unauditable")


class AidGraderTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(GOOD.read_text())
        self.events = [json.loads(line) for line in GOOD.with_name("events.jsonl").read_text().splitlines()]
        self.aided_settings = dict(self.manifest["settings"], invulnerability=True)
        self.begin = next(e for e in self.events if e["kind"] == "audit" and e["fields"]["phase"] == "begin")
        self.end = next(e for e in self.events if e["kind"] == "audit" and e["fields"]["phase"] == "end")
        self.route = [e for e in self.events if e["kind"] not in ("audit", "rig")]
        self.rig = next(e for e in self.events if e["kind"] == "rig")

    def timeline(self, *extra):
        """The good route in time order with extra observations; only the bracket is fixed."""
        body = sorted([self.begin, *self.route, *extra], key=lambda e: e["t_ms"])
        return [*body, self.end, self.rig]

    def replay(self, events, settings):
        manifest = dict(self.manifest, settings=settings)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "attempt.json"
            path.write_text(json.dumps(manifest))
            path.with_name("events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")
            return grader.grade_attempt(path)

    def test_aided_pass_is_labelled_and_never_eligible_for_credit(self):
        verdict = self.replay(self.timeline(aid_event(50)), self.aided_settings)
        self.assertEqual(verdict.outcome, "pass")
        self.assertFalse(verdict.eligibility.eligible)
        self.assertEqual(verdict.eligibility.reason, "aided_movement_diagnostic")
        self.assertEqual(verdict.label, "aided_movement_diagnostic")
        self.assertIn("audit:aid:5", verdict.eligibility.proof)

    def test_ordinary_grader_rejects_the_same_aided_archive(self):
        # Without the aided declaration the same aid observation is an ordinary mutation.
        verdict = self.replay(self.timeline(aid_event(50)), self.manifest["settings"])
        self.assertFalse(verdict.eligibility.eligible)
        self.assertEqual(verdict.eligibility.reason, "mismatched_aid_evidence")
        self.assertIsNone(verdict.label)

    def test_unaided_archive_keeps_its_ordinary_eligibility(self):
        verdict = self.replay(self.timeline(), self.manifest["settings"])
        self.assertTrue(verdict.eligibility.eligible)
        self.assertEqual(verdict.eligibility.reason, "normal_audited_play")
        self.assertIsNone(verdict.label)

    def test_declared_aid_without_engine_evidence_is_missing(self):
        cases = {
            "no_observation": [],
            "unsent": [aid_event(50, sent=None)],
            "no_reply": [aid_event(50, reply=None)],
        }
        for name, extra in cases.items():
            with self.subTest(name=name):
                verdict = self.replay(self.timeline(*extra), self.aided_settings)
                self.assertFalse(verdict.eligibility.eligible)
                self.assertEqual(verdict.eligibility.reason, "missing_aid_evidence")

    def test_mismatched_reply_or_request_is_rejected(self):
        replies = {
            "ok_zero": "BZT|ACK|seq=5;cmd=invuln;nonce=abc1;t=1;ok=0;err=refused",
            "other_level": "BZT|ACK|seq=5;cmd=invuln;nonce=abc1;t=1;ok=1;invuln=2",
            "other_verb": "BZT|ACK|seq=5;cmd=points;nonce=abc1;t=1;ok=1;invuln=1",
            "garbled": "BZT|DUP|seq=5;nonce=abc1",
        }
        for name, reply in replies.items():
            with self.subTest(name=name):
                verdict = self.replay(self.timeline(aid_event(50, reply=reply)), self.aided_settings)
                self.assertFalse(verdict.eligibility.eligible)
                self.assertEqual(verdict.eligibility.reason, "mismatched_aid_evidence")
        requests = {
            "other_command": aid_event(50, requested="invuln 2", sent="invuln 2"),
            "requested_not_sent": aid_event(50, requested="invuln 1 ", sent="invuln 1"),
        }
        for name, event in requests.items():
            with self.subTest(name=name):
                verdict = self.replay(self.timeline(event), self.aided_settings)
                self.assertFalse(verdict.eligibility.eligible)
                self.assertEqual(verdict.eligibility.reason, "mismatched_aid_evidence")

    def test_declaration_without_observation_and_undeclared_observation(self):
        verdict = self.replay(self.timeline(), self.aided_settings)
        self.assertEqual(verdict.eligibility.reason, "missing_aid_evidence")
        verdict = self.replay(self.timeline(aid_event(50)), self.manifest["settings"])
        self.assertEqual(verdict.eligibility.reason, "mismatched_aid_evidence")

    def test_replayed_stale_ack_cannot_stand_in_for_this_request(self):
        # A copied ACK from another request (seq 4, older nonce) does not match this observation's own seq and nonce.
        stale = "BZT|ACK|seq=4;cmd=invuln;nonce=old0;t=1;ok=1;invuln=1"
        verdict = self.replay(self.timeline(aid_event(50, reply=stale)), self.aided_settings)
        self.assertEqual(verdict.eligibility.reason, "mismatched_aid_evidence")

    def test_duplicate_aid_observations_in_one_connection_are_rejected(self):
        second = aid_event(60, seq=6, nonce="abc2", reply=ACK.replace("seq=5", "seq=6").replace("nonce=abc1", "nonce=abc2"))
        verdict = self.replay(self.timeline(aid_event(50), second), self.aided_settings)
        self.assertEqual(verdict.eligibility.reason, "mismatched_aid_evidence")

    def test_reconnect_drops_an_aid_from_the_earlier_connection(self):
        # The aid worked before a reconnect; the connection that finishes the take has none of its own.
        reconnect = dict(self.begin, t_ms=60, source="audit:reconnect")
        verdict = self.replay(self.timeline(aid_event(50), reconnect), self.aided_settings)
        self.assertFalse(verdict.eligibility.eligible)
        self.assertEqual(verdict.eligibility.reason, "missing_aid_evidence")

    def test_fresh_aid_after_reconnect_is_judged_on_its_own_reply(self):
        reconnect = dict(self.begin, t_ms=40, source="audit:reconnect")
        fresh = aid_event(45, seq=7, nonce="new7", reply="BZT|ACK|seq=7;cmd=invuln;nonce=new7;t=9;ok=1;invuln=1")
        verdict = self.replay(self.timeline(aid_event(20), reconnect, fresh), self.aided_settings)
        self.assertEqual(verdict.eligibility.reason, "aided_movement_diagnostic")
        self.assertFalse(verdict.eligibility.eligible)

    def test_aid_observation_with_non_normal_status_is_not_proven(self):
        for status in ("unknown", "mutation", None):
            with self.subTest(status=status):
                event = aid_event(50)
                event["fields"]["status"] = status
                verdict = self.replay(self.timeline(event), self.aided_settings)
                self.assertFalse(verdict.eligibility.eligible)
                self.assertNotEqual(verdict.eligibility.reason, "aided_movement_diagnostic")

    def test_other_normal_settings_stay_strict_under_the_aid(self):
        for key, value in (("zombie_health", "weak"), ("economy", "free"), ("zombie_spawns", "extra"),
                           ("round_forcing", True)):
            with self.subTest(key=key):
                verdict = self.replay(self.timeline(aid_event(50)), dict(self.aided_settings, **{key: value}))
                self.assertFalse(verdict.eligibility.eligible)
                self.assertNotEqual(verdict.eligibility.reason, "aided_movement_diagnostic")

    def test_aided_archive_with_broken_bracket_is_not_an_aided_diagnostic(self):
        events = [e for e in self.timeline(aid_event(50)) if e is not self.end]
        verdict = self.replay(events, self.aided_settings)
        self.assertFalse(verdict.eligibility.eligible)
        self.assertNotEqual(verdict.eligibility.reason, "aided_movement_diagnostic")

    def test_cli_refuses_an_aided_pass_as_credit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "attempt.json"
            path.write_text(json.dumps(dict(self.manifest, settings=self.aided_settings)))
            path.with_name("events.jsonl").write_text(
                "\n".join(json.dumps(e) for e in self.timeline(aid_event(50))) + "\n")
            command = [sys.executable, str(ROOT / "scripts/grade_playerbot.py"), str(path)]
            for args in ([], ["--expect", "pass"]):
                result = subprocess.run(command + args, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                document = json.loads(result.stdout)
                self.assertEqual(document["eligibility"]["reason"], "aided_movement_diagnostic")
                self.assertEqual(document["label"], "aided_movement_diagnostic")

    def test_records_with_missing_or_rejected_writer_entries_are_never_aided(self):
        audit = AttemptAudit()
        audit.declare_aid(launch=LAUNCH, launch_sha256="0" * 64)
        audit.check_command("invuln 1", owner="aid")
        audit.record("bridge_dispatch", cmd="invuln 1", seq=5, nonce="abc1", press=1, owner="aid")
        audit.record("bridge_reply", cmd="invuln 1", seq=5, nonce="abc1", ack=ACK, owner="aid", events=[], presses=1)
        audit.missing("bridge", "missing ACK", cmd="points 1", seq=9)
        incomplete = grader.aid_eligibility_from_records(self.aided_settings, audit.records)
        self.assertFalse(incomplete.eligible)
        self.assertNotEqual(incomplete.reason, "aided_movement_diagnostic")
        rejected = [r for r in audit.records if r["kind"] != "missing"]
        rejected.append({"kind": "rejected", "t_ms": 1, "source": "observer", "requested": "points 9"})
        refused = grader.aid_eligibility_from_records(self.aided_settings, rejected)
        self.assertEqual(refused.reason, "audit_mutation")

    def test_records_from_the_live_writer_grade_as_aided(self):
        audit = AttemptAudit()
        audit.declare_aid(launch=LAUNCH, launch_sha256="0" * 64)
        audit.check_command("invuln 1", owner="aid")
        audit.record("bridge_dispatch", cmd="invuln 1", seq=5, nonce="abc1", press=1, owner="aid")
        audit.record("bridge_reply", cmd="invuln 1", seq=5, nonce="abc1", ack=ACK, owner="aid", events=[], presses=1)
        aided = grader.aid_eligibility_from_records(self.aided_settings, audit.records)
        self.assertFalse(aided.eligible)
        self.assertEqual(aided.reason, "aided_movement_diagnostic")
        ordinary = grader.aid_eligibility_from_records(self.manifest["settings"], audit.records)
        self.assertEqual(ordinary.reason, "mismatched_aid_evidence")


class _FakeReply:
    def __init__(self, raw, *, seq=1, nonce="n1"):
        self.seq, self.nonce, self.presses = seq, nonce, 1
        fields = dict(part.split("=", 1) for part in raw.split("|")[2].split(";"))
        self.ack = type("Ack", (), {"raw": raw, "fields": fields})()
        self.events = []

    @property
    def ok(self):
        return self.ack.fields.get("ok") == "1"


class _FakeBridge:
    """Routes every send through the real AttemptAudit gate, then answers with a scripted ACK."""

    def __init__(self, audit, ack):
        self.audit, self.ack, self.sent = audit, ack, []

    def send(self, cmd, *, owner="observer", **_):
        self.audit.check_command(cmd, owner=owner)
        self.sent.append((cmd, owner))
        reply = _FakeReply(self.ack)
        # The real Bridge.send writes the same reply record into the audit.
        self.audit.record("bridge_reply", cmd=cmd, seq=reply.seq, ack=reply.ack.raw, owner=owner, events=[],
                          presses=reply.presses)
        return reply


class _FakeEvidence:
    def __init__(self, directory):
        self.meta = {}
        self.directory = directory

    def ensure(self):
        return self.directory


class _FakeCtx:
    def __init__(self, bridge, directory):
        self.bridge = bridge
        self.evidence = _FakeEvidence(directory)

    def require(self, label, ok, detail=""):
        if not ok:
            raise AssertionError(f"{label}: {detail}")


class ScenarioAidTests(unittest.TestCase):
    def setUp(self):
        import playerbot_guided_integration as scenario
        self.scenario = scenario
        self.tmp = tempfile.TemporaryDirectory()
        self.launch = Path(self.tmp.name) / "guided-launch.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write_launch(self, **overrides):
        document = {"aim_source": "engine_guided", "invulnerability": True, "seed": 0, **overrides}
        self.launch.write_text(json.dumps(document))

    def test_declared_aid_is_sent_once_and_the_engine_ack_is_logged(self):
        import os
        from unittest.mock import patch
        self.write_launch()
        audit = AttemptAudit()
        bridge_stub = _FakeBridge(audit, "BZT|ACK|seq=1;cmd=invuln;nonce=n1;t=1;ok=1;invuln=1")
        ctx = _FakeCtx(bridge_stub, Path(self.tmp.name))
        with patch.dict(os.environ, {"WAW_GUIDED_LAUNCH": str(self.launch)}):
            aid = self.scenario.enable_declared_aid(ctx, audit)
        self.assertEqual(bridge_stub.sent, [("invuln 1", "aid")])
        self.assertEqual(aid["ack"], "BZT|ACK|seq=1;cmd=invuln;nonce=n1;t=1;ok=1;invuln=1")
        self.assertEqual(ctx.evidence.meta["invulnerability_aid"]["seq"], 1)
        self.assertEqual(json.loads((Path(self.tmp.name) / "aid.json").read_text())["ack"], aid["ack"])
        self.assertEqual(audit.report()["eligibility"], "aided")
        self.assertTrue(any(r["kind"] == "aid_declared" for r in audit.records))

    def test_refused_engine_ack_fails_the_take(self):
        import os
        from unittest.mock import patch
        self.write_launch()
        audit = AttemptAudit()
        ctx = _FakeCtx(_FakeBridge(audit, "BZT|ACK|seq=1;cmd=invuln;nonce=n1;t=1;ok=0;err=refused"), Path(self.tmp.name))
        with patch.dict(os.environ, {"WAW_GUIDED_LAUNCH": str(self.launch)}):
            with self.assertRaisesRegex(AssertionError, "invulnerability_aid_engine_ack"):
                self.scenario.enable_declared_aid(ctx, audit)

    def test_launch_record_without_the_declaration_sends_nothing(self):
        import os
        from unittest.mock import patch
        self.write_launch(invulnerability=False)
        audit = AttemptAudit()
        bridge_stub = _FakeBridge(audit, "BZT|ACK|seq=1;cmd=invuln;nonce=n1;t=1;ok=1;invuln=1")
        with patch.dict(os.environ, {"WAW_GUIDED_LAUNCH": str(self.launch)}):
            with self.assertRaises(IntegrityError):
                self.scenario.enable_declared_aid(_FakeCtx(bridge_stub, Path(self.tmp.name)), audit)
        self.assertEqual(bridge_stub.sent, [])
        self.assertEqual(audit.report()["eligibility"], "contaminated")


class RunnerAidTests(unittest.TestCase):
    def run_with(self, aid):
        import os
        from contextlib import contextmanager
        from unittest.mock import patch
        import run_playerbot_guided as runner
        from waw_harness.playerbot_recorder import digest
        seen = {}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            calibration = root / "calibration.json"
            calibration.write_bytes(b"synthetic passing calibration")
            (root / "dist/test").mkdir(parents=True)
            (root / "dist/test/manifest.json").write_text('{"profile":"test","build_id":"fake"}')

            def fake_main(argv):
                seen["env"] = {k: os.environ[k] for k in ("WAW_GUIDED_AID", "WAW_GUIDED_LAUNCH")}
                seen["launch"] = json.loads(Path(os.environ["WAW_GUIDED_LAUNCH"]).read_text())
                return 0

            @contextmanager
            def lease(*_):
                yield

            log_root = root / "artifacts"
            with (patch.object(runner, "ARTIFACT_ROOT", root),
                  patch.object(runner.build_mod, "DIST_DIR", root / "dist" / "waw_gauntlet"),
                  patch.object(runner, "matching_calibration", return_value=calibration),
                  patch.object(runner.session, "appdata_for", return_value=root / "appdata"),
                  patch.object(runner.session, "playtest_lease", side_effect=lease),
                  patch.object(runner.run_scenarios, "main", side_effect=fake_main)):
                (root / "appdata/players/profiles").mkdir(parents=True)
                (root / "appdata/players/profiles/active.txt").write_bytes(b"WaveTest")
                if aid is None:
                    runner.run(log_root, root)
                else:
                    runner.run(log_root, root, aid=aid)
            return seen, digest

    def test_default_run_declares_no_aid_before_boot(self):
        seen, _ = self.run_with(None)
        self.assertEqual(seen["env"]["WAW_GUIDED_AID"], "none")
        self.assertIs(seen["launch"]["invulnerability"], False)

    def test_aided_run_declares_invulnerability_and_engine_guidance_before_boot(self):
        seen, _ = self.run_with("invulnerability")
        self.assertEqual(seen["env"]["WAW_GUIDED_AID"], "invulnerability")
        self.assertIs(seen["launch"]["invulnerability"], True)
        self.assertEqual(seen["launch"]["aim_source"], "engine_guided")

    def test_aid_is_refused_outside_the_guided_take_and_for_unknown_modes(self):
        import run_playerbot_guided as runner
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner, "ARTIFACT_ROOT", Path(tmp)):
            with self.assertRaisesRegex(ValueError, "only declared for the guided integration"):
                runner.run(Path(tmp), Path(tmp), scenario="playerbot_wall_capture", aid="invulnerability")
            with self.assertRaisesRegex(ValueError, "aid must be one of"):
                runner.run(Path(tmp), Path(tmp), aid="god")


if __name__ == "__main__":
    unittest.main()
