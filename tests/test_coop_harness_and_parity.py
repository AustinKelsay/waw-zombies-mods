"""Offline frontend, parity and paired LAN contracts for TH-T5."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import build_mod
import verify_hud_menus


class FrontendBeaconTests(unittest.TestCase):
    def test_test_party_start_keeps_stock_popup_unless_explicitly_enabled(self):
        source = (
            '#define SETUP_ACTION_STARTMATCH \\\n'
            '\texecOnDvarIntValue party_playerCount 1 "openmenu startmatch_popup"; \\\n'
            '\texecOnDvarIntValue party_playerCount 2 "xpartygo";\n'
        )
        patched = build_mod.patch_test_party_start(source)
        self.assertIn('setdvar bzt_party_start_one "openmenu startmatch_popup"; \\\n', patched)
        self.assertIn('execOnDvarIntValue bzt_party_one 1 "set party_minplayers 1; set bzt_party_start_one xpartygo";', patched)
        self.assertIn('execOnDvarIntValue party_playerCount 1 "vstr bzt_party_start_one";', patched)
        self.assertIn('execOnDvarIntValue party_playerCount 2 "xpartygo";', patched)
        self.assertNotIn("bzt_party_one", source)
        with self.assertRaisesRegex(ValueError, "stock one-player party start rule"):
            build_mod.patch_test_party_start("no anchor")

    def test_beacons_preserve_stock_actions_and_scope_to_named_menus(self):
        source = '''{
            menuDef { name main onOpen { open main_text; } }
            // menuDef { name main onOpen { wrong; } }
            menuDef { name "main_text" onOpen { exec "some { command }"; } }
            menuDef { name main_lockout onOpen { open other; } }
        }'''
        patched = build_mod.patch_frontend_beacons(source, ("main", "main_text"))
        self.assertEqual(verify_hud_menus.validate_menu_braces(patched), [])
        self.assertIn('setdvar bzt_menu "main";', patched)
        self.assertIn('setdvar bzt_menu "main_text";', patched)
        self.assertNotIn('setdvar bzt_menu "main_lockout";', patched)
        self.assertEqual(patched.count('exec "gauntlet_next_map";'), 2)
        self.assertEqual(patched.count('exec "gauntlet_lobby_status";'), 2)
        self.assertIn("open main_text;", patched)
        self.assertNotIn('exec "echo', patched)


class ParityHandshakeTests(unittest.TestCase):
    def test_spawned_players_report_match_mismatch_or_timeout_once(self):
        from tests.gsc_runtime import FakeDvarStore
        from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD, MOD_ROOT, BzGscRuntime, FakeEntity

        for response, expected, reason in (
            ("build:0.9.8-dev", "0.9.8-dev", ""),
            ("build:older", "older", "different_build"),
            ("", "none", "timeout"),
        ):
            with self.subTest(response=response):
                dvars = FakeDvarStore()
                dvars.set("gauntlet_enabled", "1")
                runtime = BzGscRuntime(MOD_ROOT, dvars)
                host = FakeEntity("Host", ent_num=0)
                guest = FakeEntity("Guest", ent_num=1)
                runtime.players.extend((host, guest))
                runtime.call(BZ_HOOKS_MOD, "bz_pre_init")
                runtime.call(BZ_HOOKS_MOD, "bz_on_player_spawned", guest)
                runtime.call(BZ_HOOKS_MOD, "bz_begin_build_parity", guest)
                if response:
                    runtime.call(BZ_HOOKS_MOD, "bz_on_menu_response", guest, "bz_parity", response)
                runtime.call(BZ_HOOKS_MOD, "bz_expire_build_parity", guest)
                runtime.call(BZ_HOOKS_MOD, "bz_on_menu_response", guest, "bz_parity", "build:late")
                fields = f"player=Guest;client_build={expected};host_build=0.9.8-dev;match={int(not reason)}"
                acks = [line for line in runtime.emitted_events if "|BUILD_PARITY_ACK|" in line]
                self.assertEqual(acks, ["BZ_EVENT|BUILD_PARITY_ACK|" + fields] if response else [])
                mismatches = [line for line in runtime.emitted_events if "|BUILD_PARITY_MISMATCH|" in line]
                self.assertEqual(mismatches, ["BZ_EVENT|BUILD_PARITY_MISMATCH|" + fields + ";reason=" + reason] if reason else [])
                mismatch_prints = [player for player, msg in runtime.player_prints if msg.startswith("BUILD MISMATCH:")]
                self.assertEqual(mismatch_prints, [host, guest] if reason else [])

    def test_parity_accepts_retail_menu_path_and_minus_one_and_flags_invalid(self):
        from tests.gsc_runtime import FakeDvarStore
        from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD, MOD_ROOT, BzGscRuntime, FakeEntity

        for menu_arg, response, expected, reason in (
            ("ui/scriptmenus/bz_parity.menu", "build:0.9.8-dev", "0.9.8-dev", ""),
            ("-1", "build:0.9.8-dev", "0.9.8-dev", ""),
            ("bz_parity", "unexpected", "invalid", "invalid_response"),
        ):
            with self.subTest(menu_arg=menu_arg, response=response):
                dvars = FakeDvarStore()
                dvars.set("bz_enabled", "1")
                runtime = BzGscRuntime(MOD_ROOT, dvars)
                guest = FakeEntity("Guest", ent_num=1)
                runtime.players.append(guest)
                runtime.call(BZ_HOOKS_MOD, "bz_pre_init")
                runtime.call(BZ_HOOKS_MOD, "bz_on_player_spawned", guest)
                runtime.call(BZ_HOOKS_MOD, "bz_begin_build_parity", guest)
                runtime.call(BZ_HOOKS_MOD, "bz_on_menu_response", guest, menu_arg, response)
                fields = f"player=Guest;client_build={expected};host_build=0.9.8-dev;match={int(not reason)}"
                acks = [line for line in runtime.emitted_events if "|BUILD_PARITY_ACK|" in line]
                self.assertEqual(acks, ["BZ_EVENT|BUILD_PARITY_ACK|" + fields])
                mismatches = [line for line in runtime.emitted_events if "|BUILD_PARITY_MISMATCH|" in line]
                self.assertEqual(mismatches, ["BZ_EVENT|BUILD_PARITY_MISMATCH|" + fields + ";reason=" + reason] if reason else [])

    def test_parity_menu_waits_for_an_open_station(self):
        """#149: a Station opened in the first 2 s must never be replaced by bz_parity.menu."""
        from tests.gsc_runtime import FakeDvarStore
        from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD, MOD_ROOT, BzGscRuntime, FakeEntity
        from tests.waw_sim import UNDEFINED, BuiltinRegistry

        for open_waits in (0, 1, 5):
            with self.subTest(open_waits=open_waits):
                dvars = FakeDvarStore()
                dvars.set("bz_enabled", "1")
                guest = FakeEntity("Guest", ent_num=0)
                waits = []

                def functions(rt, name, args, line):
                    if name != "wait":
                        return False, None
                    waits.append((args[0], list(guest.opened_menus)))
                    # The player opens a Station during the 2 s connect wait and closes it later.
                    if open_waits:
                        guest.set_field("bz_station_open", len(waits) <= open_waits)
                    if len(waits) > 50:
                        raise AssertionError("parity never resumed after the Station closed")
                    return True, UNDEFINED

                runtime = BzGscRuntime(MOD_ROOT, dvars)
                runtime.registries = (BuiltinRegistry(functions=functions), *runtime.registries)
                runtime.players.append(guest)
                runtime.call(BZ_HOOKS_MOD, "bz_pre_init")
                runtime.call_on(guest, BZ_HOOKS_MOD, "bz_watch_build_parity")
                # 2.0 s connect wait, one 0.25 s poll per tick the Station stayed open, then the reply window.
                self.assertEqual([w for w, _ in waits], [2.0] + [0.25] * open_waits + [5.0])
                self.assertEqual([menus for _, menus in waits[:-1]], [[]] * (1 + open_waits))
                self.assertEqual(guest.opened_menus, ["bz_parity"])

    def test_parity_is_inert_in_classic_mode(self):
        from tests.gsc_runtime import FakeDvarStore
        from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD, MOD_ROOT, BzGscRuntime, FakeEntity

        dvars = FakeDvarStore()
        dvars.set("bz_enabled", "0")
        dvars.set("gauntlet_enabled", "0")
        runtime = BzGscRuntime(MOD_ROOT, dvars)
        guest = FakeEntity("Guest", ent_num=1)
        runtime.players.append(guest)
        runtime.call(BZ_HOOKS_MOD, "bz_on_player_spawned", guest)
        self.assertEqual(runtime.emitted_events, [])
        self.assertEqual(runtime.player_prints, [])


class LobbyOracleTests(unittest.TestCase):
    def test_main_fallback_fails_even_with_correct_persisted_dvars(self):
        from waw_harness.coop import assert_lobby_handoff, assert_stage_entry, parse_menu_beacons
        from waw_harness.scenarios import ScenarioFailure

        status = "NEXT STAGE: C1 S2/4 - Verruckt (Starting R5)"
        trace = (
            "dvar set bzt_menu opening\ndvar set bzt_menu {menu}\n"
            '"gauntlet_next_map" is: "nazi_zombie_asylum^7"\n'
            f'"gauntlet_lobby_status" is: "{status}^7"\n'
            '"ui_mapname" is: "nazi_zombie_asylum^7"\n'
            '"party_playerCount" is: "2^7"\n'
            "GAUNTLET_EVENT|STAGE_INIT|cycle=1;stage=2;map=nazi_zombie_asylum;start_round=5;run_id=42\n"
        )
        for menu in ("main", "main_text", "menu_systemlink_lobby", "menu_xboxlive_lobby"):
            log = trace.format(menu=menu)
            with self.subTest(menu=menu):
                beacons = parse_menu_beacons(log)
                if menu.startswith("main"):
                    with self.assertRaisesRegex(ScenarioFailure, "main"):
                        assert_lobby_handoff(beacons, "nazi_zombie_asylum", status)
                else:
                    beacon = assert_lobby_handoff(beacons, "nazi_zombie_asylum", status)
                    self.assertEqual(beacon.dvars["gauntlet_next_map"], "nazi_zombie_asylum")
                    assert_stage_entry(log[beacon.offset:], "nazi_zombie_asylum", 2, "42", 5)
                    with self.assertRaises(ScenarioFailure):
                        assert_stage_entry(log.split("GAUNTLET_EVENT")[0], "nazi_zombie_asylum", 2, "42", 5)


class PairedSessionTests(unittest.TestCase):
    def test_host_only_party_diagnostic_does_not_create_a_guest(self):
        from unittest.mock import Mock, patch
        from waw_harness import coop, scenarios

        host = Mock()
        pair = coop.CoopSession(host, None, {
            "transport": "local", "host_name": "Host", "host_port": 28960,
        }, {})
        self.assertEqual(pair.endpoints, {"host": host})
        with patch.object(pair, "frames"), patch.object(pair, "_save"):
            with pair.match((("bzt_party_one", "1"), ("party_minplayers", "1"))):
                host.open.assert_called_once_with((
                    ("net_port", "28960"), ("name", "Host"),
                    ("bzt_party_one", "1"), ("party_minplayers", "1"),
                ))
            host.close.assert_called_once()
            self.assertEqual(pair.endpoints, {"host": host})
        with self.assertRaisesRegex(scenarios.ScenarioFailure, "requires a guest"):
            pair.setup_lobby("gauntlet", "nazi_zombie_prototype")

    def test_party_probe_requires_real_session_flags_not_forced_coop(self):
        from unittest.mock import Mock
        import run_party_host

        pair = Mock()
        init = pair.wait_host.return_value
        self.assertIs(run_party_host.wait_host_stage(pair, 5, "nazi_zombie_prototype", 1, 1), init)
        pair.wait_host.assert_any_call(5, "GAUNTLET_EVENT", "SESSION_MODE", timeout=30,
                                      coop=1, systemlink=1, onlinegame=1, players=1,
                                      map="nazi_zombie_prototype")

    def test_loopback_probe_records_unknown_command_and_echo_separately(self):
        from unittest.mock import Mock, patch
        import run_party_host
        from waw_harness.logtail import LogTail

        pair = Mock()
        guest = Mock()
        guest.tail = LogTail(None)
        guest.connect_loopback.side_effect = lambda port: guest.tail.feed(
            f']connect 127.0.0.1:{port}\nUnknown command "connect"\n')
        pair.endpoints = {"guest": guest}
        pair.config = {"host_port": 28963}
        pair.bundles = {"guest": Mock(meta={})}
        pair.host.tail.text = "Opening IP socket: 0.0.0.0:28963\n"
        with patch.object(run_party_host.time, "sleep"):
            run_party_host.probe_connect(pair, "lobby")
        result = pair.bundles["guest"].meta["direct_connect"]["lobby"]
        self.assertTrue(result["echoed"])
        self.assertTrue(result["unknown_command"])
        guest.connect_loopback.assert_called_once_with(28963)

    def test_loopback_probe_rejects_a_server_port_collision(self):
        import run_party_host
        from waw_harness import scenarios

        run_party_host.assert_configured_host_port("Opening IP socket: 0.0.0.0:28963\n", 28963)
        for log in (
            "Opening IP socket: 0.0.0.0:28963\nWARNING: UDP_OpenSocket: bind: WSAEADDRINUSE\n",
            "Opening IP socket: 0.0.0.0:28963\nWARNING: UDP_OpenSocket: bind: WSAEADDRINUSE\n"
            "Opening IP socket: 0.0.0.0:28964\n",
            "",
        ):
            with self.subTest(log=log), self.assertRaises(scenarios.ScenarioFailure):
                run_party_host.assert_configured_host_port(log, 28963)

    def test_context_cmdlist_requires_complete_exact_command(self):
        import run_party_host

        log = ']cmdlist\r\ncmdlist\r\ndwconnect\r\ndisconnect\r\n3 commands\r\n'
        self.assertEqual(run_party_host.parse_cmdlist(log), {"count": 3, "connect": False, "dwconnect": True})
        self.assertIsNone(run_party_host.parse_cmdlist(log.rsplit("3 commands", 1)[0]))
        self.assertTrue(run_party_host.parse_cmdlist(log.replace("disconnect", "connect"))["connect"])

    def test_context_join_requires_native_host_and_guest_evidence(self):
        import run_party_host

        host = "Request for 1 players to join the gameSession\nAdded player to party\n"
        guest = "      dvar set bzt_menu menu_xboxlive_lobby\n"
        self.assertTrue(run_party_host.real_join_observed(host, guest, "2"))
        for h, g, count in (("", guest, "2"), (host, "", "2"), (host, guest, "1")):
            with self.subTest(host=h, guest=g, count=count):
                self.assertFalse(run_party_host.real_join_observed(h, g, count))

    def test_local_config_constructs_independent_slotted_endpoints(self):
        import json
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from waw_harness import coop, scenarios, session

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            host, guest, steam = root / "host", root / "guest", root / "steam"
            for prefix in (host, guest):
                session.appdata_for(prefix).mkdir(parents=True)
            launcher = root / "gameslot.sh"
            launcher.write_text("#!/bin/sh\nexec \"$@\"\n")
            launcher.chmod(0o700)
            settings = {
                "transport": "local", "guest_prefix": str(guest), "game_slot": str(launcher),
                "host_name": "Host", "guest_name": "Guest", "host_port": 28960, "guest_port": 28961,
                "host_create": [], "guest_join": [], "setup": {}, "start": [0, 0],
            }
            config_path = root / "local.json"
            config_path.write_text(json.dumps(settings))
            with patch.dict("os.environ", {coop.CONFIG_ENV: str(config_path)}):
                self.assertEqual(coop.load_config(), settings)
                config_path.write_text(json.dumps({**settings, "guest_port": "28960"}))
                with self.assertRaisesRegex(ValueError, "distinct ports"):
                    coop.load_config()
            config = scenarios.RunnerConfig(host, root / "proton", steam, root / "game", root / "dist")
            left, right = coop.make_pair(config, settings)
            self.assertIsInstance(left, coop.LocalEndpoint)
            self.assertIsInstance(right, coop.LocalEndpoint)
            self.assertEqual((left.engine.prefix, right.engine.prefix), (host, guest))
            self.assertEqual(right.config.prefix, guest)
            self.assertEqual((left.engine.role, right.engine.role), ("host", "guest"))
            self.assertIsNot(left.tail, right.tail)
            for endpoint in (left, right):
                self.assertEqual(endpoint.engine.game_launcher, (str(launcher),))
            with self.assertRaisesRegex(ValueError, "independent"):
                coop.validate_local_prefixes(settings, guest, steam)
            with patch.object(session, "DEFAULT_PLAYTEST_PREFIX", host):
                with self.assertRaisesRegex(ValueError, "shared or Steam"):
                    coop.validate_local_prefixes(settings, host, steam)
            protected = steam / "steamapps/compatdata/10090"
            session.appdata_for(protected).mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "shared or Steam"):
                coop.validate_local_prefixes(settings, protected, steam)
            linked = root / "linked-prefix"
            linked.symlink_to(guest, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "independent"):
                coop.validate_local_prefixes(settings, linked, steam)

    def test_local_match_uses_distinct_names_and_ports(self):
        from unittest.mock import Mock, patch
        from waw_harness import coop

        host, guest = Mock(), Mock()
        pair = coop.CoopSession(host, guest, {
            "transport": "local", "host_name": "Host", "guest_name": "Guest",
            "host_port": 28960, "guest_port": 28961,
        }, {})
        with patch.object(pair, "frames"), patch.object(pair, "_save"):
            with pair.match((("developer", "1"),)):
                host.open.assert_called_once_with((("net_port", "28960"), ("name", "Host"), ("developer", "1")))
                guest.open.assert_called_once_with((("net_port", "28961"), ("name", "Guest")))
            host.close.assert_called_once()
            guest.close.assert_called_once()
            with self.assertRaisesRegex(Exception, "parity mismatch"):
                with pair.match((), variant="mismatched"):
                    self.fail("Cannot report a matched local build as a mismatch")

    def test_local_endpoint_refocuses_recreated_window_for_bridge_input(self):
        from unittest.mock import Mock, patch
        from waw_harness import coop

        engine = Mock()
        endpoint = coop.LocalEndpoint(engine, Mock())
        old, current, xin, bridge = Mock(), Mock(), Mock(), Mock()
        xin.find_game_window.return_value = current
        with patch.object(coop.scenarios, "_attach", return_value=(xin, old, bridge)):
            endpoint.open(())
        bridge.press_key("F11")
        self.assertIs(endpoint.window, current)
        xin.focus.assert_called_once_with(current)
        xin.press.assert_called_once_with("F11", 0.08)

    def test_ui_calibration_supports_explicit_waits(self):
        from unittest.mock import Mock, patch
        from waw_harness import coop

        host = Mock()
        pair = coop.CoopSession(host, Mock(), {}, {})
        with patch.object(coop.time, "sleep") as sleep:
            pair._ui_actions("host", [[15, 124], {"wait_s": 5}, "Escape"])
            host.click.assert_called_once_with(15, 124)
            host.press.assert_called_once_with("Escape")
            self.assertIn(5.0, [call.args[0] for call in sleep.call_args_list])

    def test_start_map_waits_for_the_guest_roster_after_host_ready(self):
        from unittest.mock import Mock
        from waw_harness import coop, scenarios

        pair = Mock()
        cursors = pair.cursors.return_value = {"host": 5, "guest": 8}
        roster = {"Host": {}, "Guest": {}}
        pair.players.side_effect = [scenarios.ScenarioFailure("one player"), roster]

        def poll(predicate, timeout, what):
            self.assertFalse(predicate())
            return predicate()

        pair.poll.side_effect = poll
        self.assertEqual(coop.start_map(pair, "nazi_zombie_asylum"), cursors)
        pair.start.assert_called_once()
        pair.wait_host.assert_called_once_with(5, "BZT", "READY", timeout=120, map="nazi_zombie_asylum")
        self.assertEqual(pair.players.call_count, 2)

    def test_mismatch_match_uses_the_separate_guest_command(self):
        from unittest.mock import Mock, patch

        from waw_harness import coop

        host = Mock()
        normal_guest = coop.RemotePeerSession("peer", "adapter --prefix matching")
        pair = coop.CoopSession(host, normal_guest, {
            "ssh_host": "peer", "mismatch_command": "adapter --prefix mismatched",
            "host_port": 28960, "guest_port": 28961,
        }, {})
        with (patch.object(coop.RemotePeerSession, "open", autospec=True) as open_guest,
              patch.object(pair, "frames"), patch.object(pair, "_save")):
            with pair.match((), variant="mismatched"):
                mismatch = pair.endpoints["guest"]
                self.assertEqual(mismatch.command, "adapter --prefix mismatched")
                open_guest.assert_called_once_with(mismatch, (("net_port", "28961"),))
                host.open.assert_called_once_with((("net_port", "28960"),))
        self.assertIs(pair.endpoints["guest"], normal_guest)

    def test_no_config_blocks_every_nightly_scenario_without_opening_the_host(self):
        import json
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock

        from waw_harness import scenarios

        selected = scenarios.select(scenarios.discover(), ["coop_*"], "nightly")
        self.assertEqual({s.spec.id for s in selected}, {
            "coop_gauntlet_transitions", "coop_gauntlet_stage_in_place",
            "coop_down_revive_rebuy", "coop_client_visuals",
        })
        self.assertTrue(all(s.spec.requires_peer and s.spec.tiers == ("nightly",) for s in selected))
        host_factory = Mock(side_effect=AssertionError("Cannot launch without a second peer"))
        with TemporaryDirectory() as tmp:
            config = scenarios.RunnerConfig(Path(tmp), Path(tmp), Path(tmp), Path(tmp), Path(tmp), Path(tmp))
            outcomes = scenarios.run_selected(selected, config, session_factory=host_factory, out=lambda msg: None)
            host_factory.assert_not_called()
            for outcome in outcomes:
                self.assertEqual(outcome.status, "BLOCKED")
                self.assertFalse(outcome.passed)
                self.assertIn("Second licensed LAN peer unavailable", outcome.blocked_reason)
                self.assertEqual(json.loads((outcome.bundle_dir / "report.json").read_text())["status"], "blocked")

    def test_endpoints_keep_independent_logs_frames_and_lifetimes(self):
        import json
        from tempfile import TemporaryDirectory

        from waw_harness import capture, coop, scenarios
        from waw_harness.bridge import BridgeReply
        from waw_harness.logtail import LogTail, parse_event_line

        trace = (
            "dvar set bzt_menu menu_systemlink_lobby\n"
            '"gauntlet_next_map" is: "nazi_zombie_asylum^7"\n'
            '"gauntlet_lobby_status" is: "NEXT^7"\n'
            '"ui_mapname" is: "nazi_zombie_asylum^7"\n'
            '"party_playerCount" is: "2^7"\n'
        )
        events = []

        class FakeEndpoint:
            def __init__(self, role):
                self.role = role
                self.tail = LogTail(None)
                self.bridge = self

            def open(self, dvars):
                events.append((self.role, "open", dvars))
                self.tail.feed(f"dvar set player {self.role}\n")

            def close(self):
                events.append((self.role, "close"))

            def poll(self):
                pass

            def frame(self, path):
                width = height = 12
                rows = [bytes((i * 17 + y * 47) % 256 for i in range(width * 3)) for y in range(height)]
                capture.write_png(capture.Image(width, height, 3, rows), path)

            def send(self, cmd):
                ack = parse_event_line("BZT|ACK|seq=1;ok=1")
                probes = [parse_event_line(f"BZT|PROBE|seq=1;player={name};index={i}")
                          for i, name in enumerate(("Host", "Guest"))]
                return BridgeReply(1, cmd, "nonce", ack, [*probes, ack], 0.01, 1)

        host, guest = FakeEndpoint("host"), FakeEndpoint("guest")

        def action(pair):
            with pair.match((("gauntlet_enabled", "1"),), shared_dvars=(("developer", "1"),)):
                self.assertEqual(set(pair.players()), {"Host", "Guest"})
                cursors = pair.cursors()
                host.tail.feed(trace)
                guest.tail.feed(trace)
                pair.handoff(cursors, "nazi_zombie_asylum", "NEXT")
                pair.frames("handoff")
                self.assertEqual([ev[1] for ev in events], ["open", "open"])

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = scenarios.RunnerConfig(root, root, root, root, root, root)
            spec = scenarios.Scenario("fake_coop", "Fake licensed peer", "sample", requires_peer=True)
            loaded = scenarios.LoadedScenario(spec, action, root)
            outcome = coop.run_scenario(loaded, config, {
                "host_port": 28960, "guest_port": 28961, "host_name": "Host", "guest_name": "Guest",
            }, pair_factory=lambda: (host, guest))
            self.assertTrue(outcome.passed, outcome.errors)
            self.assertEqual(events, [
                ("host", "open", (("net_port", "28960"), ("developer", "1"), ("gauntlet_enabled", "1"))),
                ("guest", "open", (("net_port", "28961"), ("developer", "1"))),
                ("guest", "close"), ("host", "close"),
            ])
            for role in ("host", "guest"):
                manifest = json.loads((outcome.bundle_dir / "report.json").read_text())
                folder = outcome.bundle_dir / manifest["meta"]["roles"][role]
                self.assertIn(f"dvar set player {role}", (folder / "matched.console.log").read_text())
                self.assertEqual(json.loads((folder / "matched.dvars.json").read_text())["player"], role)
                self.assertTrue((folder / "frames/handoff.png").is_file())
