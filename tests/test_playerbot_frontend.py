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


class GuidedPortTests(unittest.TestCase):
    def test_fresh_navigation_only_and_interaction_arbitration(self):
        import time
        from types import SimpleNamespace
        from unittest.mock import Mock

        owner = Mock()
        owner.is_focused.return_value = True
        owner.held = []
        owner.held_buttons = []
        owner.log = []
        ctx = SimpleNamespace(input=owner, window=object(),
                              session=SimpleNamespace(owns_prefix=True),
                              capture=lambda _: SimpleNamespace(t_mono=time.monotonic(), path="frame"))
        combat = Mock()
        image = SimpleNamespace(width=1, height=1, channels=3, rows=[b"abc"])
        hud = []
        audit = playerbot.AttemptAudit()
        with patch.object(capture, "read_png", return_value=image):
            port, _, revoke = playerbot.ports(ctx, audit, lambda _: hud, combat=combat)
            port.frame()
            port.combat_tick()
            combat.tick.assert_not_called()
            port.set_phase("navigation")
            port.combat_tick()
            combat.tick.assert_not_called()
            port.frame()
            self.assertIsNone(port.combat_tick())
            combat.tick.assert_called_once()
            port.combat_tick()
            self.assertEqual(combat.tick.call_count, 1)
            # A navigation maneuver consumes the same rendered-frame authority.
            from waw_harness.playerbot_motion import MotionEnvelope
            owner.motion = MotionEnvelope((-.1, .1))
            owner.move_relative.return_value = (4, 0)
            port.frame()
            port.maneuver_tick("strafe_right")
            owner.move_relative.assert_called_once_with(4, 0)
            port.combat_tick()
            self.assertEqual(combat.tick.call_count, 1)
            for phase in ("recovery", "price", "crossing", "station", "paused", "menu"):
                port.set_phase(phase)
                port.frame()
                port.combat_tick()
            self.assertEqual(combat.tick.call_count, 1)
            port.set_phase("navigation")
            hud[:] = [("shop_prompt", "wall")]
            port.frame()
            port.combat_tick()
            self.assertEqual(combat.tick.call_count, 1)
            hud[:] = []
            owner.is_focused.return_value = False
            port.frame()
            with self.assertRaises(playerbot.IntegrityError):
                port.act(playerbot.GameplayAction("forward"))
            owner.focus.assert_not_called()
            port.frame()
            port.combat_tick()
            self.assertEqual(combat.tick.call_count, 1)
            revoke()
            owner.release_all.assert_called()
            combat.reset.assert_called()
            with self.assertRaises(playerbot.IntegrityError):
                port.combat_tick()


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
        (profiles / "WaveTest").mkdir(parents=True)
        (profiles / "active.txt").write_text("WaveTest")
        self.profile = profiles / "WaveTest" / "config.cfg"
        self.clean_config = (
            'unbindall\n'
            'bind W "+forward"\nbind S "+back"\nbind A "+moveleft"\nbind D "+moveright"\n'
            'bind 1 "weapnext"\nbind F "+activate"\nbind R "+reload"\nbind V "+melee"\nbind SHIFT "+breath_sprint"\n'
            'bind SPACE "+gostand"\nbind C "gocrouch"\nbind ESCAPE "togglemenu"\n'
            'bind MOUSE1 "+attack"\n'
        )
        self.profile.write_text(self.clean_config)
        self.menu_ready = True
        self.preexisting = False
        self.missing_effective = False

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
                if not test.missing_effective:
                    self.tail.feed("execing profiles/WaveTest/config.cfg from disk\n"
                                   "execing bzt_binds.cfg from disk\n"
                                   f"execing {bridge.FRONTEND_DEFAULTS_CFG_NAME} from disk\n")
                    defaults = self.appdata / "main" / bridge.FRONTEND_DEFAULTS_CFG_NAME
                    self.tail.feed("".join(f"dvar set {name} {value}\n"
                                           for _, name, value in map(shlex.split, defaults.read_text().splitlines())))
                    self.tail.feed("".join(f"dvar set {argv[i+1]} {argv[i+2]}\n"
                                           for i, arg in enumerate(argv) if arg == "+set"))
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
            held = ()
            held_buttons = ()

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

            def click(self, x, y, *, before_press=None):
                if before_press is not None:
                    before_press()
                test.events.append(("click", x, y))

            def is_focused(self, window):
                return True

            def release_all(self):
                test.events.append("release_all")

            def close(self):
                test.events.append("input_close")

        xin = FakeInput()
        window = SimpleNamespace(client_origin=(4, 8), client_size=(1, 1))
        return xin, window, bridge.Bridge(engine.appdata, engine.tail, xin.press, ack_timeout_s=0)

    def capture(self, display, path, *, label, region, fast_png=False):
        self.assertFalse(fast_png)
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
        command_line = " ".join(argv[2:])
        self.assertLess(len(command_line), 1024)
        self.assertIn(bridge.FRONTEND_DEFAULTS_CFG_NAME, argv)
        self.assertTrue(any(r["kind"] == "frontend_defaults" for r in integrity["records"]))
        self.assertIn(("key", "w"), self.events)
        self.assertEqual(self.events.count(("key", "F11")), 2)
        self.assertEqual([r["press"] for r in integrity["records"] if r["kind"] == "bridge_dispatch"], [1, 2])
        self.assertEqual(self.events[-3:], ["input_close", "stop", "close"])
        self.assertFalse((self.appdata / "main" / bridge.NEXT_CFG_NAME).exists())
        self.assertFalse((self.appdata / "main" / bridge.FRONTEND_DEFAULTS_CFG_NAME).exists())
        self.assertFalse(self.sessions[-1].owns_prefix)

    def test_standalone_guided_diagnostic_keeps_launch_record_on_boot_failure(self):
        from waw_harness.playerbot_combat import AimSettings
        from waw_harness.playerbot_recorder import digest

        loaded = scenarios.discover()["playerbot_combat_diagnostic"]
        calibration = self.root / "calibration.json"
        calibration.write_text("synthetic exact-build calibration")
        self.config.dist_test_dir.mkdir()
        (self.config.dist_test_dir / "manifest.json").write_text('{"profile":"test","build_id":"fake"}')
        expected = AimSettings().provenance(digest(calibration))

        def fail_boot(*args):
            launch, = self.config.log_root.rglob("guided-launch.json")
            self.assertEqual(json.loads(launch.read_text()), expected)
            raise RuntimeError("boot failed")

        with (patch.dict("os.environ", {"WAW_COMBAT_CALIBRATION_ROOT": str(self.root)}),
              patch("waw_harness.playerbot_calibration.latest_for_test_build", return_value=calibration),
              patch.object(scenarios, "_boot", side_effect=fail_boot)):
            outcome, = scenarios.run_selected([loaded], self.config,
                                              session_factory=self.session_factory, out=lambda _: None)
        self.assertFalse(outcome.passed)
        self.assertIn("RuntimeError: boot failed", outcome.errors)
        self.assertEqual(json.loads((outcome.bundle_dir / "guided-launch.json").read_text()), expected)

    def test_opt_in_guidance_is_selected_before_boot_and_attached_privately(self):
        import time
        from dataclasses import replace
        from unittest.mock import Mock
        from waw_harness.playerbot_combat import AimSettings, GuidedGameCombat

        settings = AimSettings()
        guidance = settings.provenance("synthetic-digest")
        previous_capture = self.capture

        def fresh_capture(*args, **kwargs):
            frame = previous_capture(*args, **kwargs)
            now = time.monotonic()
            return replace(frame, t_mono_start=now, t_mono_end=now)

        self.capture = fresh_capture

        def select(_):
            self.assertFalse(any(isinstance(item, tuple) and item[0] == "launch"
                                 for item in self.events))
            return guidance

        configuration = SimpleNamespace(settings=settings, provenance=select)
        self.config = replace(self.config, player_guidance=configuration)
        combat = Mock(track=[])

        def run(player, _observer):
            player.set_phase("navigation")
            player.frame()
            self.assertIsNone(player.combat_tick())

        with patch.object(GuidedGameCombat, "deferred", return_value=combat) as attach:
            outcome, integrity = self.run_attempt(run)
        self.assertTrue(outcome.passed, outcome.errors)
        attach.assert_called_once()
        combat.tick.assert_called_once()
        self.assertEqual(json.loads((outcome.bundle_dir / "guided-launch.json").read_text()), guidance)
        self.assertTrue((outcome.bundle_dir / "combat-private.json").is_file())
        self.assertTrue(any(r["kind"] == "guided_launch" for r in integrity["records"]))

    def test_route_port_rejects_direct_combat_and_gameplay_menu_clicks(self):
        def run(player, observer):
            player.set_phase("navigation")
            for action in (playerbot.GameplayAction("fire"),
                           playerbot.GameplayAction("melee"),
                           playerbot.GameplayAction("menu_click", point=(0, 0))):
                with self.assertRaises(playerbot.IntegrityError):
                    player.act(action)
        outcome, integrity = self.run_attempt(run)
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "contaminated")
        self.assertFalse(any(isinstance(e, tuple) and e[:1] == ("key",) for e in self.events))
        refused = [r for r in integrity["records"] if r["kind"] == "rejected"]
        self.assertEqual(len(refused), 3)

    def test_pause_cannot_dispatch_gameplay_keys(self):
        def run(player, observer):
            player.set_phase("paused")
            with self.assertRaises(playerbot.IntegrityError):
                player.act(playerbot.GameplayAction("forward"))
        outcome, integrity = self.run_attempt(run)
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "contaminated")
        self.assertNotIn(("key", "w"), self.events)

    def test_menu_click_requires_new_rendered_menu_confirmation(self):
        import time
        from dataclasses import replace
        previous_capture = self.capture

        def fresh_capture(*args, **kwargs):
            frame = previous_capture(*args, **kwargs)
            now = time.monotonic()
            return replace(frame, t_mono_start=now, t_mono_end=now)

        self.capture = fresh_capture
        self.config = replace(self.config, player_hud_reader=lambda frame: (("menu_open", "true"),))

        def run(player, observer):
            action = playerbot.GameplayAction("menu_click", point=(0, 0))
            player.frame()
            player.act(action)
            # A dispatched click could have left the menu.
            with self.assertRaises(playerbot.IntegrityError):
                player.act(action)

        outcome, integrity = self.run_attempt(run)
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "contaminated")
        self.assertEqual([e for e in self.events if isinstance(e, tuple) and e[0] == "click"],
                         [("click", 4, 8)])

    def test_frontend_defaults_file_mutation_is_not_eligible(self):
        def run(player, observer):
            path = self.appdata / "main" / bridge.FRONTEND_DEFAULTS_CFG_NAME
            path.write_text(path.read_text().replace('set bz_test_selftest "0"', 'set bz_test_selftest "1"'))

        outcome, integrity = self.run_attempt(run)
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "contaminated")
        self.assertTrue(any(r.get("reason") == "unexpected frontend defaults" for r in integrity["records"]))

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
        self.profile.write_text(self.clean_config)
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


    def test_frontend_beacon_without_effective_settings_is_unauditable(self):
        self.missing_effective = True
        outcome, integrity = self.run_attempt()
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "unauditable")
        absent, = [r for r in integrity["records"] if r.get("reason") == "effective settings absent"]
        self.assertIn("sv_cheats", absent["dvars"])
        self.assertIn("gauntlet_test_autoclear", absent["dvars"])

    def test_missing_frontend_window_cannot_be_eligible(self):
        spec = scenarios.Scenario("diagnostic", "Diagnostic", "nazi_zombie_prototype",
                                  frontend_boot=True, explicit_only=True)
        loaded = scenarios.LoadedScenario(spec, lambda *_: self.fail("unexpected Player run"),
                                          Path("diagnostic.py"))
        with patch.object(scenarios, "_attach", side_effect=RuntimeError("missing window")):
            outcome, = scenarios.run_selected([loaded], self.config,
                                              session_factory=self.session_factory, out=lambda _: None)
        integrity = json.loads((outcome.bundle_dir / "report.json").read_text())["meta"]["integrity"]
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "unauditable")
        self.assertFalse(self.sessions[-1].owns_prefix)

    def test_persisted_cheat_and_unknown_privileged_setting_are_rejected(self):
        for line in ('seta cheat_points "1"', 'seta player_health "1000"'):
            with self.subTest(line=line):
                self.profile.write_text(line + "\n")
                outcome, integrity = self.run_attempt()
                self.assertFalse(outcome.passed)
                self.assertEqual(integrity["eligibility"], "contaminated")
        self.profile.write_text(self.clean_config)
        outcome, integrity = self.run_attempt(
            lambda *_: self.profile.write_text('bind W "god"\n'))
        self.assertFalse(outcome.passed)
        self.assertEqual(integrity["eligibility"], "contaminated")

    def test_retry_retains_first_attempt_and_uses_fresh_session(self):
        def run(player, observer):
            if len(self.sessions) == 1:
                observer.request("p0 invuln 1")
        spec = scenarios.Scenario("diagnostic", "Diagnostic", "nazi_zombie_prototype",
                                  frontend_boot=True, explicit_only=True)
        loaded = scenarios.LoadedScenario(spec, run, Path("diagnostic.py"))
        with patch.object(scenarios, "_attach", self.attach):
            outcome, = scenarios.run_with_retries(
                [loaded], lambda selected: scenarios.run_selected(
                    selected, self.config, session_factory=self.session_factory, out=lambda _: None),
                retries=1, out=lambda _: None)
        self.assertEqual(outcome.status, "FLAKY")
        self.assertEqual(len(self.sessions), 2)
        self.assertTrue(all(not item.owns_prefix for item in self.sessions))
        first = json.loads((outcome.earlier[0].bundle_dir / "report.json").read_text())
        self.assertEqual(first["meta"]["integrity"]["eligibility"], "contaminated")

    def test_actual_engine_launch_retry_preserves_late_failed_boot_mutation(self):
        from waw_harness import session
        test = self

        class FakeEngine(session.EngineSession):
            @property
            def appdata(self):
                return test.appdata

            @property
            def owns_prefix(self):
                return self.opened

            def open(self):
                self.opened = True
                return self

            def close(self):
                self.stop_game()
                self.opened = False

        engine = FakeEngine(prefix=self.root, proton=Path("proton"), steam_root=Path("steam"),
                            steam_game=Path("game"), display=SimpleNamespace(number=150,
                            xdg_config_home=str(self.root), name=":fake"))
        engine.opened = False
        engine.tail = logtail.LogTail(None)

        def fake_popen(argv, **kwargs):
            if engine.launch_count == 1:
                return SimpleNamespace(poll=lambda: 1)
            for i, arg in enumerate(argv):
                if arg == "+set":
                    engine.tail.feed(f"dvar set {argv[i+1]} {argv[i+2]}\n")
            defaults = engine.appdata / "main" / bridge.FRONTEND_DEFAULTS_CFG_NAME
            engine.tail.feed("".join(f"dvar set {name} {value}\n"
                                     for _, name, value in map(shlex.split, defaults.read_text().splitlines())))
            engine.tail.feed("execing profiles/WaveTest/config.cfg from disk\n"
                             "execing bzt_binds.cfg from disk\n"
                             f"execing {bridge.FRONTEND_DEFAULTS_CFG_NAME} from disk\n"
                             "dvar set bzt_menu main\n")
            return SimpleNamespace(poll=lambda: None)

        def fake_terminate(_):
            if engine.launch_count == 1:
                # A final line arrives only during teardown, after the initial failure.
                engine.tail.feed("dvar set bz_test_p2_selftest 1\n")
            else:
                # The guard must not conceal an illicit shutdown config from the final audit.
                self.profile.write_text('bind W "god"\n')

        spec = scenarios.Scenario("diagnostic", "Diagnostic", "nazi_zombie_prototype",
                                  frontend_boot=True, explicit_only=True)
        loaded = scenarios.LoadedScenario(spec, lambda *_: None, Path("diagnostic.py"))
        with (patch.object(session, "ensure_expected_build", return_value=None),
              patch.object(session, "popen_game", side_effect=fake_popen),
              patch.object(session, "terminate_process_group", side_effect=fake_terminate),
              patch.object(session, "kill_prefix_wineserver"),
              patch.object(session.time, "sleep"),
              patch.object(scenarios, "_attach", self.attach)):
            outcome, = scenarios.run_selected([loaded], self.config,
                                              session_factory=lambda: engine, out=lambda _: None)
        integrity = json.loads((outcome.bundle_dir / "report.json").read_text())["meta"]["integrity"]
        self.assertEqual(engine.launch_count, 2)
        self.assertEqual(integrity["eligibility"], "contaminated")
        self.assertEqual([r["attempt"] for r in integrity["records"] if r["kind"] == "launch_executed"], [1, 2])
        self.assertTrue(any(r.get("reason") == "non-default test override" for r in integrity["records"]))
        self.assertTrue(any(r.get("reason") == "non-gameplay or mismatched binding" for r in integrity["records"]))
        self.assertEqual(self.profile.read_text(), self.clean_config)
        self.assertFalse(engine.owns_prefix)


if __name__ == "__main__":
    unittest.main()
