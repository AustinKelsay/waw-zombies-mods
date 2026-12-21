"""Offline frontend, parity and paired LAN contracts for TH-T5."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import build_mod
import verify_hud_menus


class FrontendBeaconTests(unittest.TestCase):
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
            ("build:0.30.0-dev", "0.30.0-dev", ""),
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
                fields = f"player=Guest;client_build={expected};host_build=0.30.0-dev;match={int(not reason)}"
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
            ("ui/scriptmenus/bz_parity.menu", "build:0.30.0-dev", "0.30.0-dev", ""),
            ("-1", "build:0.30.0-dev", "0.30.0-dev", ""),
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
                fields = f"player=Guest;client_build={expected};host_build=0.30.0-dev;match={int(not reason)}"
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

        status = "NEXT STAGE: C1 S2 - Verruckt (Starting R5)"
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
    def test_melee_bleed_out_uses_a_real_prep_phase_before_autoclear(self):
        from unittest.mock import Mock, call, patch
        from tests.scenarios import coop_melee_slot_revive as melee

        dvars = dict(melee.GAUNTLET_DVARS)
        self.assertEqual(dvars["gauntlet_test_cycle_order"].split(",")[:2], [melee.NACHT, melee.FACTORY])
        self.assertEqual(dvars["gauntlet_test_stage_span"], "2")
        self.assertNotIn("gauntlet_test_target_round", dvars)
        pair = Mock()
        first, second = {"host": 10}, {"host": 100}
        with (patch.object(melee, "start_map", side_effect=[first, second]) as start,
              patch.object(melee, "wait_parity") as parity):
            self.assertIs(melee.start_bleed_out_stage(pair), second)
        self.assertEqual(start.call_args_list, [call(pair, melee.NACHT), call(pair, melee.FACTORY)])
        self.assertEqual(parity.call_args_list, [call(pair, 10), call(pair, 100)])
        pair.handoff.assert_called_once_with(first, melee.FACTORY, "NEXT STAGE: C1 S2 - Der Riese (Starting R3)")
        pair.wait_host.assert_called_with(100, "GAUNTLET_EVENT", "PREP_PHASE_START", stage=2, map=melee.FACTORY)
        self.assertFalse(melee.back_in_play(dict(playing="0", alive="1", downed="0")))
        self.assertTrue(melee.back_in_play(dict(playing="1", alive="1", downed="0")))


    def test_bounty_at_handoff_requires_one_payment_each_or_unpaid_expiry(self):
        from waw_harness.coop import assert_bounty_settled
        from waw_harness.scenarios import ScenarioFailure

        host = "GAUNTLET_EVENT|BOUNTY_PAID|slot=0;amount=1500;score=3400\n"
        guest = "GAUNTLET_EVENT|BOUNTY_PAID|slot=1;amount=1500;score=1500\n"
        done = "GAUNTLET_EVENT|BOUNTY|id=untouchable;event=complete\n"
        drop = "GAUNTLET_EVENT|BOUNTY_COMPLETE|id=untouchable;players=2;amount=1500;ammo=1\n"
        expired = "GAUNTLET_EVENT|BOUNTY|id=untouchable;event=expired\n"
        assert_bounty_settled(host + guest + done + drop, "untouchable", 1500)
        assert_bounty_settled(expired, "untouchable", 1500)
        for log in ("", expired + host, host + done + drop, host * 2 + done + drop,
                    host + guest + done + drop * 2, host + guest + done + drop.replace("ammo=1", "ammo=0")):
            with self.subTest(log=log), self.assertRaises(ScenarioFailure):
                assert_bounty_settled(log, "untouchable", 1500)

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

    def test_guest_rebuy_rejects_stale_tier_and_checks_exact_charge(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from waw_harness.scenarios import ScenarioFailure

        with patch.object(sys, "path", [str(Path(__file__).parent / "scenarios"), *sys.path]):
            import coop_guest_bleedout_rebuy as rebuy
        check = rebuy.check_tiers
        check({"t1": "speed_cola", "t2": "-"}, (False, False))
        for tier in ("t1", "t2"):
            state = dict(t1="-", t2="-")
            state[tier] = "juggernog"
            with self.assertRaises(ScenarioFailure):
                check(state, (False, False))

        pair = Mock()
        pair.host.config.dist_test_dir = Path(".")
        pair.config = {"guest_name": "guest"}
        pair.endpoints = {"guest": Mock()}
        pair.cursors.return_value = {"host": 0}
        rects = {"menus": {rebuy.MENU: {"items": {"btn_perk_juggernog": {"rect": [0, 0, 20, 30]}}}}}
        with (patch.object(rebuy, "arrange"),
              patch.object(rebuy, "player_probe", return_value=dict(t1="juggernog", t2="-")),
              patch.object(rebuy.time, "sleep"),
              patch.object(rebuy.menu_rects, "load_menu_rects", return_value=rects)):
            for status, score in (("ok", "5131"), ("owned", "7631"), ("ok", "2631")):
                pair.wait_host.side_effect = [
                    SimpleNamespace(fields=dict(score="7631")),
                    SimpleNamespace(fields=dict(status=status, source="ui", cost="2500", score=score), raw=status),
                    SimpleNamespace(fields=dict(result="applied")),
                ]
                if score == "5131":
                    rebuy.buy(pair, "guest", "rebuy")
                    pair.endpoints["guest"].click.assert_called_once_with(10, 15)
                else:
                    with self.assertRaises(ScenarioFailure):
                        rebuy.buy(pair, "guest", "rebuy")

    def test_no_config_blocks_every_nightly_scenario_without_opening_the_host(self):
        import json
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock

        from waw_harness import scenarios

        selected = scenarios.select(scenarios.discover(), ["coop_*"], "nightly")
        self.assertEqual({s.spec.id for s in selected}, {
            "coop_gauntlet_transitions", "coop_down_revive_rebuy", "coop_guest_bleedout_rebuy",
            "coop_client_visuals", "coop_puddle_overlap",
            "coop_puddle_round", "coop_mutual_pause",
            "coop_class_persistence", "coop_borrowed_weapon_revive", "coop_melee_slot_revive",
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
                self.assertEqual(json.loads((folder / "matched.fx_limits.json").read_text()),
                                 {"count": 0, "samples": []})
                self.assertTrue((folder / "frames/handoff.png").is_file())
