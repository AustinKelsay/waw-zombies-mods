"""Offline observer-to-bundle seam; no game or display."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness import capture
from waw_harness.playerbot_evidence import PlayerBotEvidence
from waw_harness.evidence import EvidenceBundle
from waw_harness.playerbot import PlayerPort, GameplayAction
from waw_harness.playerbot_grader import grade_attempt, NORMAL_SETTINGS
from waw_harness.playerbot_observer import NachtObserver, PixelRecognizer, PixelExample, ProbeSample


class ObserverTests(unittest.TestCase):
    def test_same_visible_stream_different_private_crossing(self):
        # Worked virtual map samples: opposing trigger origins are (178,574)
        # and (176,607); crossing the opening requires a continuous path.
        # The second replay instead walks outside the opening.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            results = []
            for bad in (False, True):
                bundle = EvidenceBundle("nacht_observer", root / str(bad), started_mono=100)
                writer = bundle.start_playerbot_attempt(build_id="test", build_digest="digest", settings=NORMAL_SETTINGS,
                    route_version="reference", controller_version="fake", calibration_id="synthetic")
                images = {
                    "selection": capture.solid(4, 4, (120, 25, 10)),
                    "help": capture.solid(4, 4, (10, 120, 25)),
                    "game": capture.solid(4, 4, (25, 10, 120)),
                    "panel": capture.solid(4, 4, (120, 120, 25)),
                }
                labels = {
                    "selection": dict(selection="ENHANCED: NACHT", panel=None),
                    "help": dict(help_prompt="1000", panel="none"),
                    "game": dict(help_prompt="none", panel="none"),
                    "panel": dict(panel="bz_station_arsenal"),
                }
                recognizer = PixelRecognizer([PixelExample(image, labels[name]) for name, image in images.items()])
                observer = NachtObserver(writer, recognizer)
                observer.begin(100, "fresh frontend launch")
                actions = []
                dispatched = []
                current = None

                def read_frame():
                    return current

                def dispatch(action):
                    dispatched.append(action.name)

                port = PlayerPort(read_frame, lambda: (), dispatch)

                # Deterministic QA Player: only pixels through its public
                # port; the private observations are never supplied.
                def player_step():
                    pixels = port.frame().pixels
                    actions.append(hashlib.sha256(pixels).hexdigest())
                    names = {(120, 25, 10): "menu_accept", (10, 120, 25): "use",
                             (25, 10, 120): "use", (120, 120, 25): "menu_back"}
                    port.act(GameplayAction(names[tuple(pixels[:3])]))

                def frame(t, name):
                    nonlocal current
                    png = capture.encode_png(images[name])
                    f = capture.Frame(name, root / "unused.png", hashlib.sha256(png).hexdigest(),
                                      t, t, "synthetic", "synthetic")
                    current = observer.frame(f, png, focused=True)
                    player_step()

                def input_edge(t, action, edge):
                    actions.append((t, action, edge))
                    observer.input_edge(t, action, edge, f"dispatch:{t}")

                def snapshot(t, score, origin, yaw, closed=True):
                    doors = "178/574/door/0/1000,176/607/door/0/1000" if closed else "-"
                    world = f"map=nazi_zombie_prototype;players=1;door_list={doors};doors={2 if closed else 0};doors_open=0;debris_list=167/42/1000,5/1060/1000;debris_left=2;ddoor_list=-;ddoors_left=0;help_trace={'solid' if closed else 'clear'}"
                    player = f"index=0;player=Solo;origin={origin};yaw={yaw};alive=1;score={score}"
                    observer.snapshot(ProbeSample.from_line(t, t, f"BZT|PROBE|seq=1;kind=world;{world}"),
                                      ProbeSample.from_line(t, t, f"BZT|PROBE|seq=2;kind=players;{player}"),
                                      ProbeSample.from_line(t, t, f"BZT|PROBE|seq=3;kind=hud;score={score}"))

                frame(100.1, "selection")
                input_edge(100.2, "select_map", "down")
                observer.spawn(100.5, "nazi_zombie_prototype", "enhanced", "fresh map epoch")
                snapshot(100.5, 500, "178,540,1", 90)
                snapshot(106, 1500, "178,540,1", 90)
                frame(106.1, "help")
                snapshot(106.15, 1500, "178,540,1", 90)
                input_edge(106.2, "use", "down")
                snapshot(106.3, 500, "178,540,1", 90, False)
                input_edge(106.4, "use", "up")
                input_edge(106.45, "move_forward", "down")
                snapshot(106.5, 500, "178,550,1", 90, False)
                snapshot(106.7, 500, "260,590,1" if bad else "177,590,1", 90, False)
                snapshot(106.9, 500, "178,625,1", 90, False)
                snapshot(107.1, 500, "178,650,1", 90, False)
                input_edge(107.2, "move_forward", "up")
                snapshot(108, 500, "860,951,1", 90, False)
                frame(108.05, "game")
                input_edge(108.1, "use", "down")
                observer.log_line(108.3, "BZ_EVENT|STATION_OPEN|station=arsenal;menu=bz_station_arsenal;source=ui",
                                  source="console.log:100", observed_since=108.2)
                frame(108.5, "panel")
                input_edge(108.6, "use", "up")
                observer.finish(108.7, {"eligibility": "eligible", "records": [{"kind": kind} for kind in
                                 ("launch_executed", "effective_dvars", "config", "bridge_binds")]}, complete=True)
                report = bundle.finalize(playerbot_ended_mono=108.7)
                self.assertTrue(report.is_file())
                results.append(((actions, dispatched), grade_attempt(writer.directory / "attempt.json")))
            self.assertEqual(results[0][0], results[1][0])
            self.assertEqual(results[0][1].outcome, "pass", results[0][1])
            self.assertTrue(results[0][1].eligibility.eligible)
            self.assertTrue(results[1][1].eligibility.eligible)
            self.assertNotEqual(results[1][1].outcome, "pass", results[1][1])

    def test_timed_port_measures_through_single_input_owner_and_skips_menu(self):
        from types import SimpleNamespace
        import shlex
        import time
        from waw_harness import bridge, logtail, playerbot

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            started = time.monotonic()
            writer = PlayerBotEvidence(root / "attempt", attempt_id="test", started_mono=started,
                build_id="test", build_digest="digest", settings=NORMAL_SETTINGS,
                route_version="human", controller_version="fake", calibration_id="synthetic")
            game = capture.solid(4, 4, (10, 120, 25))
            panel = capture.solid(4, 4, (120, 120, 25))
            recorder = NachtObserver(writer, PixelRecognizer([
                PixelExample(game, {"panel": "none"}),
                PixelExample(panel, {"panel": "bz_station_arsenal"}),
            ]))
            tail = logtail.LogTail(None)
            audit = playerbot.AttemptAudit()
            commands = []

            class FakeInput:
                def is_focused(self, _window):
                    return True

                def press(self, key, duration_s=0.08):
                    commands.append(key)
                    self.assert_bridge(key)

                def assert_bridge(self, key):
                    if key != "F11":
                        raise AssertionError("unexpected gameplay input")
                    cfg = root / "main" / bridge.NEXT_CFG_NAME
                    dvars = dict(shlex.split(line)[1:] for line in cfg.read_text().splitlines())
                    seq, nonce = dvars["bzt_seq"], dvars["bzt_nonce"]
                    tail.feed(f"BZT|PROBE|seq={seq};kind=world;map=nazi_zombie_prototype;players=1;"
                              "doors=2;door_list=178/574/door/0/1000,176/607/door/0/1000;"
                              "debris_left=0;debris_list=-;ddoors_left=0;ddoor_list=-;"
                              "help_trace=solid;solo_origin=178,540,1;solo_yaw=90;"
                              "solo_score=500;solo_alive=1;solo_player=Solo\n")
                    tail.feed(f"BZT|ACK|seq={seq};nonce={nonce};ok=1\n")

            xin = FakeInput()
            engine_bridge = bridge.Bridge(root, tail, lambda key: self.fail("observer refocused"), audit=audit)
            session = SimpleNamespace(input=xin, window=object(), bridge=engine_bridge, tail=tail)
            player, private, revoke = playerbot.ports(session, audit)
            self.addCleanup(revoke)
            self.assertFalse(hasattr(player, "measure"))
            recorder.begin(started, "launcher")
            recorder.spawn(started, "nazi_zombie_prototype", "enhanced", "ready")

            def record(image):
                png = capture.encode_png(image)
                now = time.monotonic()
                f = capture.Frame("sample", root / "capture.png", hashlib.sha256(png).hexdigest(),
                                  now, now, "synthetic", "synthetic")
                recorder.frame(f, png, focused=True)

            record(game)
            recorder.sample(private, time.monotonic())
            self.assertEqual(commands, ["F11"])
            # A menu must never incur an F11 retry or Escape.
            record(panel)
            recorder.sample(private, time.monotonic())
            self.assertEqual(commands, ["F11"])
            recorder.finish(time.monotonic(), audit.report(), complete=True)
            writer.finalize(status="passed", errors=[], blocked_reason="")
            import json
            events = [json.loads(line) for line in (writer.directory / "events.jsonl").read_text().splitlines()]
            score, = [e for e in events if e["kind"] == "score"]
            self.assertEqual(score["fields"], {"change": "spawn", "balance": 500})
            self.assertTrue(any(e["kind"] == "door" and e["fields"]["solid"] is True for e in events))
            self.assertFalse(grade_attempt(writer.directory / "attempt.json").eligibility.eligible)

    def test_ambiguous_visuals_and_timestamped_human_reference(self):
        import json
        from waw_harness.playerbot_observer import HumanLabel
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            writer = PlayerBotEvidence(root, attempt_id="test", started_mono=100,
                build_id="test", build_digest="digest", settings=NORMAL_SETTINGS,
                route_version="human", controller_version="fake", calibration_id="synthetic")
            image = capture.solid(6, 6, (70, 90, 30))
            negative = capture.solid(6, 6, (75, 95, 35))
            recognizer = PixelRecognizer([PixelExample(image, {"help_prompt": "1000"}),
                                          PixelExample(negative, {"help_prompt": "none"})],
                                         ambiguity=6)
            self.assertNotIn("help_prompt", recognizer.recognize(image))
            recorder = NachtObserver(writer, recognizer)
            recorder.begin(100, "launch")
            png = capture.encode_png(image)
            digest = hashlib.sha256(png).hexdigest()
            for t, focused, label in (
                (100.1, True, HumanLabel(100.0, digest, {"help_prompt": "1000"}, "reviewer")),
                (100.2, True, HumanLabel(100.2, digest, {"help_prompt": "1000"}, "reviewer")),
                (100.3, False, HumanLabel(100.3, digest, {"help_prompt": "1000"}, "reviewer")),
            ):
                frame = capture.Frame("screen", root / "unused.png", digest, t, t, "synthetic", "synthetic")
                recorder.frame(frame, png, focused=focused, label=label)
            recorder.finish(100.4, {"eligibility": "unauditable"}, complete=False)
            writer.finalize(status="failed", errors=[], blocked_reason="")
            rows = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines()]
            frames = [row["fields"] for row in rows if row["kind"] == "frame"]
            self.assertEqual([frame["help_prompt"] for frame in frames], [None, "1000", None])
            self.assertEqual(frames[1]["human_label"]["author"], "reviewer")
            self.assertTrue(any(row["kind"] == "rig" and row["fields"].get("reason") == "focus_lost" for row in rows))

    def test_unrelated_charge_and_unproven_trigger_deletion_are_not_help_purchase(self):
        import json
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            writer = PlayerBotEvidence(root, attempt_id="test", started_mono=100,
                build_id="test", build_digest="digest", settings=NORMAL_SETTINGS,
                route_version="human", controller_version="fake", calibration_id="synthetic")
            recorder = NachtObserver(writer, PixelRecognizer())
            recorder.begin(100, "launch")
            recorder.spawn(100, "nazi_zombie_prototype", "enhanced", "ready")

            def observe(t, balance, doors, debris, trace):
                world = f"map=nazi_zombie_prototype;players=1;door_list={doors};doors={0 if doors == '-' else 2};debris_list={debris};debris_left={0 if debris == '-' else 1};ddoor_list=-;ddoors_left=0;help_trace={trace}"
                recorder.snapshot(ProbeSample.from_line(t, t, "BZT|PROBE|seq=1;kind=world;" + world),
                    ProbeSample.from_line(t, t, f"BZT|PROBE|seq=2;kind=players;index=0;origin=178,540,1;yaw=90;score={balance};alive=1"))

            doors = "178/574/door/0/1000,176/607/door/0/1000"
            observe(100.1, 500, doors, "167/42/1000", "solid")
            observe(101, 1500, doors, "167/42/1000", "solid")
            observe(101.1, 500, doors, "-", "solid")
            observe(101.2, 500, "-", "-", "unknown")
            recorder.finish(101.3, {"eligibility": "unauditable"}, complete=False)
            writer.finalize(status="failed", errors=[], blocked_reason="")
            rows = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines()]
            scores = [row["fields"] for row in rows if row["kind"] == "score"]
            self.assertEqual(scores[2], {"balance": 500, "amount": 1000, "change": "spend", "target": "debris:167:42"})
            self.assertIsNone(scores[3]["change"])
            self.assertEqual([row["fields"] for row in rows if row["kind"] == "door"][-1],
                {"blocker": "nacht_help", "state": "open", "solid": None})

    def test_stale_log_cursor_or_station_line_cannot_prove_panel_event(self):
        import json
        from waw_harness.logtail import LogTail
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            writer = PlayerBotEvidence(root, attempt_id="test", started_mono=100,
                build_id="test", build_digest="digest", settings=NORMAL_SETTINGS,
                route_version="human", controller_version="fake", calibration_id="synthetic")
            recorder = NachtObserver(writer, PixelRecognizer())
            recorder.begin(100, "launch")
            tail = LogTail(None)
            recorder.logs(100, tail)
            recorder.input_edge(100.2, "use", "down", "input:1")
            tail.feed("BZ_EVENT|STATION_OPEN|station=arsenal;menu=bz_station_arsenal;source=ui\n")
            recorder.logs(100.3, tail)  # Poll interval overlaps Use: unknown order.
            recorder.logs(100.4, tail)  # The same line cannot be counted a second time.
            tail.reset()
            recorder.logs(100.5, tail)
            recorder.finish(100.6, {"eligibility": "unauditable"}, complete=False)
            writer.finalize(status="failed", errors=[], blocked_reason="")
            rows = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines()]
            self.assertFalse(any(row["kind"] == "station" for row in rows))
            self.assertTrue(any(row["fields"].get("reason") == "log_cursor_reset" for row in rows))
