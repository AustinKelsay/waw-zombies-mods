"""Offline contracts for frontend attempt dispatch and capability boundaries."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
import shlex
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from waw_harness import bridge, capture, logtail, playerbot, scenarios


class FrontendTests(unittest.TestCase):
    def test_diagnostic_requires_explicit_id(self):
        spec = scenarios.Scenario("diagnostic", "Diagnostic", "", tiers=("pr",),
                                  frontend_boot=True, explicit_only=True)
        item = scenarios.LoadedScenario(spec, lambda *_: None, Path("diagnostic.py"))
        registry = {spec.id: item}
        for tier in (None, "pr", "nightly"):
            self.assertEqual(scenarios.select(registry, tier=tier), [])
            self.assertEqual(scenarios.select(registry, ["diagnostic"], tier=tier), [item])
        self.assertEqual(scenarios.select(registry, ["diagnostic"], tier="offline"), [])


class RunnerTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.config = scenarios.RunnerConfig(self.root, Path("proton"), Path("steam"),
                                             Path("game"), self.root / "dist",
                                             log_root=self.root / "reports", render_timeout_s=0,
                                             player_hud_reader=lambda frame: (("red", str(frame.pixels[0])),))
        self.events = []
        self.sessions = []
        self.appdata = self.root / "appdata"
        profiles = self.appdata / "players" / "profiles"
        (profiles / "Player").mkdir(parents=True)
        (profiles / "active.txt").write_text("Player")
        self.profile = profiles / "Player" / "config.cfg"
        self.profile.write_text('unbindall\nbind W "+forward"\nbind MOUSE1 "+attack"\n')
        self.menu_ready = True
        self.preexisting = False

    def session_factory(self):
        test = self

        class FakeSession:
            appdata = test.appdata
            display_name = ":fake"
            launch_count = 0
            build_redeploy = None
            owns_prefix = False

            def __init__(self):
                self.tail = logtail.LogTail(None)
                self.running = test.preexisting

            def open(self):
                self.owns_prefix = True
                test.events.append("open")

            def alive(self):
                return self.running

            def launch(self, map_name, dvars, *, ready, launch_cmd, extra_args,
                       timeout_s, before_launch, expected_dist, launch_audit=None):
                before_launch()
                from waw_harness.session import launch_command
                argv = launch_command(proton=test.config.proton, steam_game=test.config.steam_game,
                                      map_name=map_name, dvars=dvars, launch_cmd=launch_cmd,
                                      extra_args=extra_args, fullscreen=False)
                if launch_audit:
                    launch_audit.argv(argv, attempt=1)
                self.launch_count += 1
                self.running = True
                test.events.append(("launch", map_name, launch_cmd, expected_dist))
                self.tail.feed("dvar set bzt_event BZT|READY|map=other\n")
                # An arranged map READY is not sufficient for a frontend attempt.
                assert not ready(self.tail)
                if not test.menu_ready:
                    raise RuntimeError("frontend timeout")
                self.tail.feed("dvar set bzt_menu main\n")
                assert ready(self.tail)

            def stop_game(self):
                self.running = False
                test.events.append("stop")

            def close(self):
                self.owns_prefix = False
                self.running = False
                test.events.append("close")

        engine = FakeSession()
        self.sessions.append(engine)
        return engine

    def attach(self, engine, config):
        test = self

        class FakeInput:
            f11_presses = 0

            def focus(self, window):
                pass

            def press(self, key, duration_s=0.08):
                test.events.append(("key", key))
                if key != "F11":
                    return
                self.f11_presses += 1
                if self.f11_presses == 1:
                    return  # simulate a swallowed menu press
                cfg = engine.appdata / "main" / bridge.NEXT_CFG_NAME
                dvars = dict(shlex.split(line)[1:] for line in cfg.read_text().splitlines())
                seq, nonce = dvars["bzt_seq"], dvars["bzt_nonce"]
                for name, value in dvars.items():
                    engine.tail.feed(f"dvar set {name} {value}\n")
                engine.tail.feed(f"dvar set bzt_event BZT|PROBE|seq={seq};nonce={nonce};score=500\n")
                engine.tail.feed(f"dvar set bzt_event BZT|ACK|seq={seq};nonce={nonce};ok=1\n")

            def close(self):
                test.events.append("input_close")

        xin = FakeInput()
        window = SimpleNamespace(client_origin=(4, 8), client_size=(1, 1))
        return xin, window, bridge.Bridge(engine.appdata, engine.tail, xin.press, ack_timeout_s=0)

    def capture(self, display, path, *, label, region):
        self.assertEqual(region, (4, 8, 1, 1))
        capture.write_png(capture.Image(1, 1, 3, [b"\x12\x34\x56"]), path)
        return capture.Frame(label, path, "digest", 1.0, 1.2, "fake", "fake", region)

    def run_attempt(self, run=lambda *_: None, **kwargs):
        spec = scenarios.Scenario("diagnostic", "Diagnostic", "nazi_zombie_prototype",
                                  frontend_boot=True, explicit_only=True, **kwargs)
        loaded = scenarios.LoadedScenario(spec, run, Path("diagnostic.py"))
        with patch.object(scenarios, "_attach", self.attach), patch.object(capture, "capture_frame", self.capture):
            outcome, = scenarios.run_selected([loaded], self.config,
                                              session_factory=self.session_factory, out=lambda _: None)
        report = json.loads((outcome.bundle_dir / "report.json").read_text())
        return outcome, report["meta"]["integrity"]

    def test_clean_attempt_has_distinct_player_and_observer_ports(self):
        def run(player, observer):
            self.assertIsInstance(player, playerbot.PlayerPort)
            self.assertIsInstance(observer, playerbot.ObserverPort)
            for name in ("session", "input", "bridge", "menu_rects", "tail", "display", "send"):
                self.assertFalse(hasattr(player, name))
            frame = player.frame()
            self.assertEqual((frame.pixels, frame.hud), (b"\x12\x34\x56", (("red", "18"),)))
            self.assertFalse(hasattr(frame, "path"))
            player.act(playerbot.GameplayAction("forward"))
            self.assertEqual(player.recent_actions()[-1][1].name, "forward")
            self.assertEqual(observer.request("probe hud")["score"], "500")

        outcome, integrity = self.run_attempt(run)
        self.assertTrue(outcome.passed, outcome.errors)
        self.assertEqual(integrity["eligibility"], "eligible")
        self.assertIn(("launch", "", "", self.config.test_artifacts), self.events)
        argv, = [r["argv"] for r in integrity["records"] if r["kind"] == "launch_executed"]
        self.assertNotIn("+map", argv)
        self.assertNotIn("+devmap", argv)
        self.assertIn("mods/waw_gauntlet", argv)
        self.assertIn(("key", "w"), self.events)
        self.assertEqual(self.events.count(("key", "F11")), 2)
        self.assertEqual([r["press"] for r in integrity["records"] if r["kind"] == "bridge_dispatch"], [1, 2])
        self.assertEqual(self.events[-3:], ["input_close", "stop", "close"])
        self.assertFalse((self.appdata / "main" / bridge.NEXT_CFG_NAME).exists())
        self.assertFalse(self.sessions[-1].owns_prefix)

    def test_unsafe_inherited_binding_is_rejected_before_launch(self):
        self.profile.write_text('bind W "+forward; give ammo"\n')
        outcome, audit = self.run_attempt()
        self.assertFalse(outcome.passed)
        self.assertEqual(audit["eligibility"], "contaminated")
        self.assertFalse(any(isinstance(e, tuple) and e[0] == "launch" for e in self.events))
        self.assertEqual(self.events[-1], "close")

    def test_non_default_test_override_and_devmap_are_rejected(self):
        for kwargs in ({"dvars": (("gauntlet_test_autoclear", "1"),)},
                       {"launch_cmd": "+devmap"}):
            with self.subTest(kwargs=kwargs):
                result, integrity = self.run_attempt(**kwargs)
                self.assertFalse(result.passed)
                self.assertEqual(integrity["eligibility"], "contaminated")

    def test_denied_observer_commands_are_recorded_even_if_caught(self):
        def run(player, observer):
            for command in ("p0 zombie_health 1", "points 60000", "unknown", "p1 probe hud"):
                with self.assertRaises(playerbot.IntegrityError):
                    observer.request(command)
        outcome, integrity = self.run_attempt(run)
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "contaminated")
        self.assertNotIn(("key", "F11"), self.events)
        self.assertEqual(len([r for r in integrity["records"] if r["kind"] == "rejected"]), 4)

    def test_missing_config_and_frontend_timeout_are_unauditable(self):
        self.profile.unlink()
        outcome, integrity = self.run_attempt()
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "unauditable")
        self.profile.write_text("unbindall\n")
        self.menu_ready = False
        outcome, integrity = self.run_attempt()
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "unauditable")
        self.assertEqual(self.events[-1], "close")

    def test_assisted_engine_is_not_reused(self):
        self.preexisting = True
        outcome, integrity = self.run_attempt()
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "contaminated")

    def test_effective_mutation_survives_reset_to_default(self):
        def run(player, observer):
            self.sessions[-1].tail.feed("dvar set bz_test_p2_selftest 1\n"
                                        "dvar set bz_test_p2_selftest 0\n")
        outcome, integrity = self.run_attempt(run)
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "contaminated")


if __name__ == "__main__":
    unittest.main()
