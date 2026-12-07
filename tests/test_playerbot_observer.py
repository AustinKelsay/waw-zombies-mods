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
from waw_harness.playerbot import GameplayAction
from waw_harness.playerbot_grader import grade_attempt, NORMAL_SETTINGS
from waw_harness.playerbot_observer import NachtObserver, PixelRecognizer, PixelExample, ProbeSample


class ObserverTests(unittest.TestCase):
    def test_same_visible_stream_different_private_crossing(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from waw_harness import bridge, frontend, logtail, playerbot, session

        # Replay the same Player pixels/actions through the real restricted
        # ports with an archived-format fake session/input owner.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            results = []
            for bad in (False, True):
                bundle = EvidenceBundle("nacht_observer", root / str(bad), started_mono=100)
                writer = bundle.start_playerbot_attempt(build_id="test", build_digest="digest",
                    settings=NORMAL_SETTINGS, route_version="reference",
                    controller_version="fake", calibration_id="synthetic")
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
                observer = NachtObserver(writer, PixelRecognizer(
                    [PixelExample(image, labels[name]) for name, image in images.items()]))
                observer.begin(100, "fresh frontend launch")
                now = 100.0
                tail = logtail.LogTail(None)
                audit = playerbot.AttemptAudit(started=100)
                visible = []
                dispatches = []
                scheduled_frame = None
                reply_line = None
                during_press = None

                class FakeInput:
                    def __init__(self):
                        self.log = []

                    def focus(self, _window):
                        pass

                    def is_focused(self, _window):
                        return True

                    def press(self, key, duration_s=0.08):
                        nonlocal now
                        dispatches.append((now, key, duration_s))
                        end = now + duration_s
                        self.log.append((now, "key_down", key))
                        observer.input_log(self.log, dispatch_ok=True)
                        if during_press is not None:
                            during_press()
                        now = end
                        self.log.append((now, "key_up", key))
                        observer.input_log(self.log, dispatch_ok=True)

                class FakeBridge:
                    seq = 0

                    def send(self, command, **budget):
                        self.seq += 1
                        self.assert_read_only(command, budget)
                        offset = tail.cursor()
                        seq = self.seq
                        tail.feed(f"BZT|PROBE|seq={seq};kind=world;{reply_line}\n"
                                  f"BZT|ACK|seq={seq};nonce=n{seq};ok=1\n")
                        probe, ack = tail.events_since(offset, "BZT")
                        audit.record("bridge_requested", requested=command)
                        audit.record("bridge_dispatch", cmd=command, seq=seq, nonce=f"n{seq}")
                        audit.record("bridge_reply", cmd=command, seq=seq, ack=ack.raw)
                        return bridge.BridgeReply(seq, command, f"n{seq}", ack, [probe, ack], 0, 1)

                    def assert_read_only(self, command, budget):
                        if command != "probe world" or budget["max_presses"] != 1:
                            raise AssertionError("unexpected observation traffic")

                def grab(_label):
                    name = scheduled_frame
                    image = images[name]
                    png = capture.encode_png(image)
                    path = root / "capture.png"
                    path.write_bytes(png)
                    f = capture.Frame(name, path, hashlib.sha256(png).hexdigest(),
                                      now, now, "synthetic", "synthetic")
                    observer.frame(f, png, focused=True)
                    return f

                ctx = SimpleNamespace(input=FakeInput(), window=object(), bridge=FakeBridge(),
                                      tail=tail, capture=grab)
                player, private, revoke = playerbot.ports(ctx, audit)

                def frame(t, name):
                    nonlocal now, scheduled_frame
                    now, scheduled_frame = t, name
                    pixels = player.frame().pixels
                    visible.append(hashlib.sha256(pixels).hexdigest())
                    return tuple(pixels[:3])

                def snapshot(t, score, origin, yaw, closed=True):
                    nonlocal now, reply_line
                    now = t
                    doors = "178/574/door/0/1000,176/607/door/0/1000" if closed else "-"
                    reply_line = (f"map=nazi_zombie_prototype;players=1;door_list={doors};"
                        f"doors={2 if closed else 0};doors_open=0;debris_list=167/42/1000,5/1060/1000;"
                        f"debris_left=2;ddoor_list=-;ddoors_left=0;help_trace={'solid' if closed else 'clear'};"
                        f"solo_origin={origin};solo_yaw={yaw};solo_score={score};solo_alive=1;solo_player=Solo")
                    # The fake caller invokes the restricted measurement seam.
                    # A separate frame can remain unchanged during a probe.
                    observer.sample(private, t)

                def act(t, name, duration, callback=None):
                    nonlocal now, during_press
                    now, during_press = t, callback
                    player.act(GameplayAction(name, duration))
                    during_press = None

                with patch.object(playerbot.time, "monotonic", lambda: now):
                    appdata = root / str(bad) / "appdata"
                    profile = appdata / "players" / "profiles" / "Player"
                    profile.mkdir(parents=True)
                    (profile.parent / "active.txt").write_text("Player")
                    (profile / "config.cfg").write_text(
                        "unbindall\n" + "".join(
                            f'bind {key} "{binding}"\n'
                            for key, binding in playerbot.KEY_BINDINGS.items()
                            if binding is not None and key != "shift_l"))
                    binds_path = appdata / "main" / bridge.BINDS_CFG_NAME
                    binds_path.parent.mkdir()
                    binds_path.write_text(bridge.binds_cfg_text())
                    audit.config(appdata, binds_path)
                    argv = session.launch_command(proton=Path("proton"), steam_game=Path("game"),
                        map_name="", dvars=tuple({**dict(bridge.BRIDGE_BOOT_DVARS),
                            **dict(frontend.FRONTEND_DVARS), **playerbot.EFFECTIVE_DEFAULTS}.items()),
                        launch_cmd="", extra_args=bridge.launch_args(), fullscreen=False)
                    audit.argv(argv, attempt=1)
                    tail.feed("execing profiles/Player/config.cfg from disk\n"
                              "execing bzt_binds.cfg from disk\n" +
                              "".join(f"dvar set {argv[i+1]} {argv[i+2]}\n"
                                      for i, arg in enumerate(argv) if arg == "+set") +
                              "dvar set bzt_menu main\n")
                    observer.logs(now, tail)
                    self.assertEqual(frame(100.1, "selection"), (120, 25, 10))
                    act(100.2, "menu_accept", 0.08)
                    now = 100.5
                    tail.feed("Loading fastfile 'nazi_zombie_prototype_load'\n"
                              "------ Server Initialization ------\n"
                              "dvar set bz_enabled 1\ndvar set gauntlet_enabled 0\n"
                              "BZT|READY|map=nazi_zombie_prototype;player=Solo\n")
                    observer.logs(now, tail)
                    frame(100.51, "game")
                    snapshot(100.55, 500, "178,540,1", 90)
                    frame(106.0, "game")
                    snapshot(106.01, 1500, "178,540,1", 90)
                    self.assertEqual(frame(106.1, "help"), (10, 120, 25))
                    snapshot(106.15, 1500, "178,540,1", 90)
                    act(106.2, "use", 0.2, lambda: snapshot(106.3, 500, "178,540,1", 90, False))
                    frame(106.42, "game")

                    def cross():
                        snapshot(106.46, 500, "178,550,1", 90, False)
                        snapshot(106.56, 500, "260,590,1" if bad else "177,590,1", 90, False)
                        snapshot(106.69, 500, "178,625,1", 90, False)
                        snapshot(106.81, 500, "178,650,1", 90, False)

                    act(106.45, "forward", 0.4, cross)
                    frame(108.0, "game")
                    snapshot(108.01, 500, "860,951,1", 90, False)

                    def station():
                        nonlocal now
                        now = 108.12
                        observer.logs(now, tail)
                        now = 108.3
                        tail.feed("BZ_EVENT|STATION_OPEN|station=arsenal;menu=bz_station_arsenal;source=ui\n")
                        observer.logs(now, tail)

                    act(108.1, "use", 0.4, station)
                    self.assertEqual(frame(108.6, "panel"), (120, 120, 25))
                    revoke()
                    audit.config(appdata, binds_path, final=True)
                    audit.effective(tail, frontend_ready=True, generation=0)
                    self.assertEqual(audit.report()["eligibility"], "eligible", audit.report())
                    observer.finish(108.7, audit.report(), complete=True)
                report = bundle.finalize(playerbot_ended_mono=108.7)
                self.assertTrue(report.is_file())
                results.append(((visible, dispatches), grade_attempt(writer.directory / "attempt.json")))
            self.assertEqual(results[0][0], results[1][0])
            self.assertEqual(results[0][1].outcome, "pass", results[0][1])
            self.assertTrue(results[0][1].eligibility.eligible)
            self.assertTrue(results[1][1].eligibility.eligible)
            self.assertEqual(results[1][1].outcome, "rig_failed", results[1][1])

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
            missing = capture.Frame("missing", root / "unused.png", digest, 100.35, 100.35, "synthetic", "synthetic")
            recorder.frame(missing, None, focused=True)
            recorder.finish(100.4, {"eligibility": "unauditable"}, complete=False)
            writer.finalize(status="failed", errors=[], blocked_reason="")
            rows = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines()]
            frames = [row["fields"] for row in rows if row["kind"] == "frame"]
            self.assertEqual([frame["help_prompt"] for frame in frames], [None, "1000", None, None])
            self.assertEqual(frames[1]["human_label"]["author"], "reviewer")
            self.assertTrue(any(row["kind"] == "rig" and row["fields"].get("reason") == "focus_lost" for row in rows))

    def test_native_shop_serial_attributes_exact_debit_but_not_mixed_delta(self):
        from waw_harness.playerbot_review import ReplayWriter

        for next_balance, expected in ((300, "spend"), (360, None), (500, None)):
            with self.subTest(balance=next_balance):
                writer = ReplayWriter()
                observer = NachtObserver(writer, PixelRecognizer())
                observer.spawn(0, "nazi_zombie_prototype", "enhanced", "spawn")
                def snapshot(t, balance, serial, target="-"):
                    fields = ("map=nazi_zombie_prototype;players=1;doors=2;"
                              "door_list=178/574/door/0/1000,176/607/door/0/1000;"
                              "debris_list=-;debris_left=0;ddoor_list=-;ddoors_left=0;"
                              "help_trace=solid;round=1;solo_weapons=zombie_colt;"
                              f"solo_shop_serial={serial};solo_shop_target={target};solo_shop_cost=-1")
                    observer.snapshot(
                        ProbeSample.from_line(t, t, "BZT|PROBE|kind=world;" + fields),
                        ProbeSample.from_line(t, t, "BZT|PROBE|kind=players;index=0;"
                                              f"origin=178,540,1;yaw=90;score={balance};alive=1"))
                snapshot(.1, 500, 0)
                snapshot(.2, next_balance, 1, "zombie_kar98k:gun")
                scores = [e for e in writer.events if e["kind"] == "score"]
                self.assertEqual(scores[-1]["fields"]["change"], expected)
                if expected:
                    self.assertEqual(scores[-1]["fields"]["target"], "kar98k:gun")
                    self.assertEqual(scores[-1]["fields"]["amount"], 200)
                    self.assertEqual([e["fields"]["target"] for e in writer.events
                                      if e["kind"] == "purchase"], ["kar98k:gun"])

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

    def test_observer_does_not_wait_on_active_input_or_hold_the_release_path(self):
        import threading
        from types import SimpleNamespace
        from waw_harness import playerbot

        active = threading.Event()
        release = threading.Event()
        released = threading.Event()
        dispatch_failed = []

        class InputOwner:
            def focus(self, _window):
                pass

            def press(self, key, duration):
                active.set()
                if not release.wait(2):
                    dispatch_failed.append("release timeout")
                released.set()

        ctx = SimpleNamespace(input=InputOwner(), window=object())
        player, private, revoke = playerbot.ports(ctx, playerbot.AttemptAudit())
        worker = threading.Thread(target=lambda: player.act(GameplayAction("forward")))
        worker.start()
        try:
            self.assertTrue(active.wait(1))
            # No probe or focus call can run inside this active action, and
            # sampling returns immediately rather than waiting for release.
            self.assertIsNone(private.measure("world"))
        finally:
            release.set()
            worker.join(2)
            revoke()
        self.assertTrue(released.is_set())
        self.assertEqual(dispatch_failed, [])

    def test_pixel_regions_use_overlay_not_unrelated_background(self):
        # Synthetic contrast pattern in a small HUD region; the surrounding
        # scene changes independently, and the no-prompt negative is explicit.
        def image(background, overlay):
            rows = [bytearray(bytes(background) * 32) for _ in range(16)]
            for y in range(4, 8):
                for x in range(8, 24):
                    rgb = overlay if (x // 2) % 2 else (18, 18, 18)
                    rows[y][x*3:x*3+3] = bytes(rgb)
            return capture.Image(32, 16, 3, [bytes(row) for row in rows])

        region = (0.25, 0.25, 0.75, 0.5)
        recognizer = PixelRecognizer([
            PixelExample(image((0, 0, 0), (220, 220, 220)), {"help_prompt": "1000"}, region),
            PixelExample(image((0, 0, 0), (18, 18, 18)), {"help_prompt": "none"}, region),
        ])
        self.assertEqual(recognizer.recognize(image((160, 80, 4), (220, 220, 220))),
                         {"help_prompt": "1000"})
        self.assertEqual(recognizer.recognize(image((160, 80, 4), (18, 18, 18))),
                         {"help_prompt": "none"})
        self.assertEqual(recognizer.recognize(image((160, 80, 4), (120, 120, 120))), {})
