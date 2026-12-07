"""Witnessed terminal Solo observations through the real evidence writer."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness import capture
from waw_harness.playerbot_evidence import PlayerBotEvidence
from waw_harness.playerbot_grader import grade_attempt
from waw_harness.playerbot_observer import NachtObserver, PixelRecognizer, ProbeSample
from waw_harness.playerbot_recorder import seal_recording, digest
from waw_harness.playerbot_review import review_failed_recording

PNG = Path(__file__).parent / "fixtures/playerbot_death/game_over.png"
WORLD = ("BZT|PROBE|seq=284;kind=world;map=nazi_zombie_prototype;players=1;"
         "doors=2;door_list=178/574/door/0/1000,176/607/door/0/1000;"
         "debris_left=0;debris_list=-;ddoors_left=0;ddoor_list=-;help_trace=solid;"
         "solo_origin=23,351,1;solo_yaw=175;solo_score=600;solo_alive=1;solo_player=WaveTest")


class DeathTests(unittest.TestCase):
    def record(self, *, log=True, pixels=True, earlier=None, duplicate=False, atomic=False,
               wrong_map=False, reset=False, reference=True, stale=False,
               focused=True, review=False, prior_frame=False, render=True, held_cleanup=False):
        import hashlib
        with tempfile.TemporaryDirectory() as temp:
            route = Path(temp) / "route"
            writer = PlayerBotEvidence(route / "observer", attempt_id="test", started_mono=100,
                build_id="test", build_digest="digest", settings={}, route_version="1",
                controller_version="reference", calibration_id="test")
            observer = NachtObserver(writer, PixelRecognizer())
            frames = []
            observer.begin(100, "frontend")
            observer.spawn(100.1, "nazi_zombie_prototype", "enhanced", "console.log:100")
            def probe(t, dead=False):
                raw = WORLD.replace("solo_alive=1", "solo_alive=0") if dead else WORLD
                world = ProbeSample.from_line(t-.01, t, raw)
                player = ProbeSample(world.started, world.ended,
                    {**{k: world.fields["solo_"+k] for k in ("origin", "yaw", "score", "alive", "player")},
                     "kind": "players", "index": "0"}, world.raw)
                observer.snapshot(world, player)
            probe(101, dead=atomic)
            if earlier:
                writer.record_event(101.1, earlier,
                    {"state": "failed"} if earlier == "rig" else {"message": "script failed"}, "earlier")
            if reset:
                observer.log_line(101.15, "------ Server Initialization ------", source="console.log:150",
                                  observed_since=101.1)
            if log:
                map_name = "nazi_zombie_asylum" if wrong_map else "nazi_zombie_prototype"
                observer.log_line(101.2, f"BZ_EVENT|END_GAME|map={map_name}",
                                  source="console.log:200", observed_since=100 if stale else 101.1)
            png = (PNG.with_name("before_game_over.png").read_bytes() if prior_frame else
                   PNG.read_bytes() if pixels else capture.encode_png(capture.solid(1280, 720, (0, 0, 0))))
            def frame(t):
                f = capture.Frame("game-over", PNG, hashlib.sha256(png).hexdigest(),
                                  t-.02, t+.02, "wall", "synthetic")
                if reference:
                    path = observer.reference_frame(f, png, focused=focused)
                    frames.append({"index": len(frames), "path": "observer/" + path,
                                   "sha256": f.sha256, "t_ms": round((t-100)*1000, 3),
                                   "start_ms": round((f.t_mono_start-100)*1000, 3),
                                   "end_ms": round((f.t_mono_end-100)*1000, 3)})
                else:
                    observer.frame(f, png, focused=focused)
            if render:
                frame(101.5)
            if duplicate:
                frame(101.7)
                probe(101.8, dead=True)
            observer.finish(102, {"eligibility": "unknown_settings"}, complete=False)
            writer.finalize(status="FAIL", errors=["ACK timeout"], blocked_reason="", ended_mono=102)
            raw = writer.directory / "attempt.json"
            verdict = grade_attempt(raw)
            events = [json.loads(line) for line in (writer.directory / "events.jsonl").read_text().splitlines()]
            if review:
                inputs = [{"seq": 0, "t_ms": 1200, "dispatch_ms": 1201, "operation": "key_down",
                           "control": "w", "mode": "relative"}] if held_cleanup else []
                dispatch = [{"t_ms": 1201, "operation": "key_down", "control": "w"},
                            {"t_ms": 1900, "operation": "key_up", "control": "w"}] if held_cleanup else []
                seal_recording(route, provenance="human", settings={}, calibration=None,
                               frames=frames, inputs=inputs, dispatch=dispatch, duration_ms=2000,
                               observer="observer/events.jsonl", errors=["ACK timeout"],
                               audit={"eligibility": "unknown_settings"})
                before = digest(raw)
                reviewed = Path(temp) / "reviewed"
                digests = []
                for _ in range(3):
                    replay = review_failed_recording(route, reviewed)
                    self.assertEqual(digest(raw), before)
                    digests.append(digest(replay))
                self.assertEqual(len(set(digests)), 1)
                verdict = grade_attempt(replay)
                events = [json.loads(line) for line in (reviewed / "events.jsonl").read_text().splitlines()]
                self.assertTrue(any(e["kind"] == "rig" and e["t_ms"] == 2000 for e in events))
                self.assertEqual(verdict.eligibility.reason, "unknown_settings")
                if held_cleanup:
                    self.assertEqual([e["fields"]["operation"] for e in events if e["kind"] == "cleanup"],
                                     ["key_up"])
            return verdict, [e for e in events if e["kind"] == "death"]

    def test_live_recorder_terminal_frame_precedes_later_timeout(self):
        for reference in (True, False):
            with self.subTest(reference=reference):
                result, deaths = self.record(reference=reference, duplicate=True)
                self.assertEqual((result.outcome, result.reason, result.t_ms),
                                 ("player_died", "player_died", 1520))
                self.assertEqual(len(deaths), 1)
                self.assertEqual(deaths[0]["fields"]["player"], "WaveTest")
                self.assertFalse(result.eligibility.eligible)

    def test_incomplete_or_unattributed_evidence_cannot_be_death(self):
        for options in ({"log": False}, {"pixels": False}, {"wrong_map": True}, {"reset": True},
                        {"stale": True}, {"focused": False}, {"prior_frame": True}):
            with self.subTest(**options):
                result, deaths = self.record(**options)
                self.assertEqual((result.outcome, result.reason), ("rig_failed", "rig_failure"))
                self.assertEqual(deaths, [])

    def test_atomic_dead_player_probe_wins_without_a_frame(self):
        result, deaths = self.record(atomic=True, log=False, render=False)
        self.assertEqual((result.outcome, result.t_ms), ("player_died", 1000))
        self.assertEqual(deaths[0]["fields"]["witness"], "atomic_dead_player_probe")

    def test_prior_causal_failure_wins(self):
        for kind, expected in (("rig", "rig_failed"), ("script_error", "game_assertion_failed")):
            with self.subTest(kind=kind):
                result, deaths = self.record(earlier=kind)
                self.assertEqual((result.outcome, result.t_ms), (expected, 1100))
                self.assertEqual(len(deaths), 1)

    def test_sealed_failure_review_repeats_without_rewriting_raw(self):
        for options, expected in (({}, "player_died"), ({"held_cleanup": True}, "player_died"),
                                  ({"pixels": False}, "rig_failed"),
                                  ({"log": False, "render": False}, "rig_failed"),
                                  ({"earlier": "rig"}, "rig_failed"),
                                  ({"earlier": "script_error"}, "game_assertion_failed")):
            with self.subTest(**options):
                result, deaths = self.record(review=True, **options)
                self.assertEqual(result.outcome, expected)
                if expected == "player_died":
                    self.assertEqual(result.t_ms, 1520)
                    self.assertEqual(len(deaths), 1)
                    self.assertEqual(deaths[0]["fields"]["frame_sha256"], digest(PNG))

    def test_recorder_forwards_end_game_during_failed_bridge_wait(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from waw_harness import bridge, logtail
        from waw_harness.playerbot_record_session import probe_world

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "main").mkdir()
            writer = PlayerBotEvidence(root / "observer", attempt_id="test", started_mono=100,
                build_id="test", build_digest="digest", settings={}, route_version="1",
                controller_version="reference", calibration_id="test")
            observer = NachtObserver(writer, PixelRecognizer())
            observer.begin(100, "frontend")
            observer.spawn(100.1, "nazi_zombie_prototype", "enhanced", "console.log:100")
            world = ProbeSample.from_line(101-.01, 101, WORLD)
            player = ProbeSample(world.started, world.ended,
                {**{k: world.fields["solo_"+k] for k in ("origin", "yaw", "score", "alive", "player")},
                 "kind": "players", "index": "0"}, world.raw)
            observer.snapshot(world, player)
            tail = logtail.LogTail(None)
            tail.feed("x"*200 + "\n")
            observer.logs(101, tail, reference=True)
            png = PNG.read_bytes()
            frame = capture.Frame("terminal", PNG, digest(PNG), 101.1, 101.15, "wall", "synthetic")
            observer.reference_frame(frame, png, focused=True)
            now = 101.2
            def clock():
                return now
            def sleep(dt):
                nonlocal now
                now += dt
                if not tail.events:
                    tail.feed("BZ_EVENT|END_GAME|map=nazi_zombie_prototype\n")
            game_bridge = bridge.Bridge(root, tail, lambda key: None, clock=clock, sleep=sleep)
            ctx = SimpleNamespace(bridge=game_bridge, tail=tail, input=SimpleNamespace(press=lambda *args: None))
            with patch("waw_harness.playerbot_record_session.time.monotonic", clock):
                with self.assertRaises(bridge.BridgeError):
                    probe_world(ctx, observer)
            observer.finish(now, {"eligibility": "unknown_settings"}, complete=False)
            writer.finalize(status="FAIL", errors=["ACK timeout"], blocked_reason="", ended_mono=now)
            verdict = grade_attempt(writer.directory / "attempt.json")
            self.assertEqual(verdict.outcome, "player_died")
            # Both witnesses first existed at log arrival, not capture time.
            self.assertAlmostEqual(verdict.t_ms, 1220)
            self.assertLess(verdict.t_ms, (now-100)*1000)
