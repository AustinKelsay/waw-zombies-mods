"""Run the real stage scripts and exercise two launchers over loopback."""
import json
import time
from dataclasses import replace
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, patch
import subprocess
import unittest

from extras.kino import coop, play
from tests.test_gauntlet_transition import RULES, TRANSITION, TransitionRuntime, FakeEntity


class PartySwitch(unittest.TestCase):
    def party(self, size=2, systemlink="1", onlinegame="0"):
        game = TransitionRuntime(systemlink, onlinegame)
        for key in ("managed", "installed", "coop_coord"):
            game.dvars.set("bz_kino_" + key, "1")
        game.players.extend(FakeEntity(str(i), ent_num=i) for i in reversed(range(size)))
        return game

    def test_only_the_host_quits_and_all_keys_are_saved(self):
        for size in (1, 2, 3, 4):
            game = self.party(size)
            game.transition_to(play.KINO)
            self.assertEqual(game.engine_calls, [])
            self.assertEqual(game.players[-1].opened_menus, ["bz_kino_switch"])
            self.assertTrue(all(not p.opened_menus for p in game.players[:-1]))
            self.assertEqual([line.split("|")[2].split("=")[0] for line in game.events("KINO_FIELD")], play.FIELDS)

    def test_gsc_split_ledgers_roundtrip(self):
        game = self.party(4)
        fields = dict(active="1", run_id="run_900", cycle="1", stage="2", current_map=play.KINO,
                      start_round="6", target_round="12", total_rounds="5", pending_transition="1",
                      roguelite="0", world_state="g" * 1000, bz_weapons="w" * 960)
        for key, value in fields.items():
            game.dvars.set("gauntlet_" + key, value)
        game.transition_to(play.KINO)
        self.assertEqual(len(game.events("KINO_PART")), 2)
        log = "".join("      dvar set gauntlet_event " + event + "\r\n" for event in game.emitted_events)
        start = play.follow(log, False)
        for key, value in fields.items():
            self.assertIn(f'set gauntlet_{key} "{value}"\n', start.config)

    def test_real_offline_keys_survive_package_switch(self):
        from tests.test_build_profiles import build_mod
        from tests.test_gauntlet_transition import MOD_ROOT, STATE

        game = self.party()
        source = build_mod.render_key_alphabet((MOD_ROOT / "maps/_gauntlet_state.gsc").read_bytes())
        game.load_source_module(STATE, source.decode("latin1"))
        fields = dict(active="1", run_id="run_900", cycle="1", stage="2", current_map=play.KINO,
                      start_round="6", target_round="12", total_rounds="5", pending_transition="1", roguelite="0")
        for key, value in fields.items():
            game.dvars.set("gauntlet_" + key, value)
        names = ["pilot", "pilot$", "<pilot>", 'pilot"', "pilot;", "pilot//", "café", "cafè", "pilot_24", "$$$"]
        for n, name in enumerate(names):
            game.call(STATE, "record_player_points", -1, name, 800 + n)
        game.transition_to(play.KINO)
        log = "".join("      dvar set gauntlet_event " + event + "\r\n" for event in game.emitted_events)
        start = play.follow(log, False)
        self.assertIn('set gauntlet_next_display "Kino der Toten"', start.config)
        self.assertIn('set gauntlet_lobby_status "NEXT STAGE: C1 S2 - Kino der Toten (Starting R6)"', start.config)
        ledger = start.config.split('set gauntlet_player_points "')[1].split('"')[0]
        self.assertRegex(ledger, r"^[a-z0-9_=;]+$")
        self.assertIn("n_pilot_24=801", ledger)
        self.assertIn("n_caf_e9=806", ledger)
        restored = self.party()
        restored.load_source_module(STATE, source.decode("latin1"))
        restored.dvars.set("gauntlet_player_points", ledger)
        for n, name in enumerate(names):
            self.assertEqual(restored.call(STATE, "get_recorded_player_points", 0, name), 800 + n)

    def test_gate_and_rotation(self):
        for key in ("managed", "installed", "coop_coord"):
            for flag in ("", "0", "2"):
                game = self.party()
                game.dvars.set("bz_kino_" + key, flag)
                self.assertFalse(game.call(TRANSITION, "switch_map_package", play.KINO))
                self.assertFalse(game.events("KINO_SWITCH"))
                if key != "installed":
                    self.assertEqual(game.call(RULES, "roll_next_map", play.KINO), play.KINO)
        game = self.party()
        self.assertIn(game.call(RULES, "roll_next_map", play.KINO), play.MAPS[1:])
        self.assertFalse(game.call(TRANSITION, "switch_map_package", play.MAPS[1]))
        self.assertFalse(self.party(0).call(TRANSITION, "switch_map_package", play.KINO))
        for size, lan, online in ((1, "0", "0"), (2, "0", "0"), (1, "0", "1"), (1, "1", "0")):
            game = self.party(size, lan, online)
            game.dvars.set("bz_kino_coop_coord", "0")
            self.assertEqual(game.call(TRANSITION, "switch_map_package", play.KINO),
                             size == 1 and lan == online == "0")


def snapshot(target, **changes):
    values = dict.fromkeys(play.FIELDS, "")
    values.update(run_id="run_2300", current_map=target, active="1", pending_transition="1",
                  stage="2", cycle="1", start_round="6", target_round="12", total_rounds="5",
                  announced_map=target, roguelite="1")
    values.update(changes)
    events = ["KINO_SAVE|begin"]
    for key, value in values.items():
        if len(value) > 900:
            events.append(f"KINO_PART|{key}={value[:900]}")
            value = value[900:]
        events.append(f"KINO_FIELD|{key}={value}")
    events.append(f"KINO_SWITCH|{target}")
    return "".join("      dvar set gauntlet_event GAUNTLET_EVENT|" + e + "\r\n" for e in events)


class Roster(unittest.TestCase):
    def test_rosters(self):
        for size in (2, 3, 4):
            ids = ["g_12345678901234", "n_[clan]^2pilot", "n_o'neil", "n_(p4)!"][:size]
            fields = {}
            for field, value in (("player_points", "6080"), ("player_perks", "juggernaut,revive"),
                                 ("bz_perm", "medic|b,rf|bowie"), ("bz_perks", "jg:2,sc:1"),
                                 ("bz_gear", "fr:2,mk:1"), ("bz_companions", "hound:3|medic:2"),
                                 ("bz_weapons", "th:1:20:120:fire:1,rg:0:5:30:-:0")):
                fields[field] = ";".join(f"{player}={value}" for player in ids)
            fields["disconnected_players"] = ids[-1]
            fields["spectators"] = ids[0]
            fields["world_state"] = "factory:1:" + "-109/256," * 109
            start = play.follow(snapshot(play.KINO, **fields), False)
            for field, value in fields.items():
                self.assertIn(f'set gauntlet_{field} "{value}"\n', start.config)

    def test_invalid_snapshots(self):
        for bad in ('";quit', "a\\b", "a\nquit", "x//y", "a" * 961, "a" * 899 + "//", "bad\x00"):
            with self.assertRaises(ValueError):
                play.follow(snapshot(play.KINO, bz_weapons=bad), False)
        broken = snapshot(play.KINO, bz_weapons="a" * 910)
        with self.assertRaises(ValueError):
            play.follow(broken.replace("KINO_PART|bz_weapons", "KINO_PART|bz_perm"), False)


class Protocol(unittest.TestCase):
    def test_rejects_invalid_fields(self):
        valid = dict(map=play.KINO, mode="roguelite", epoch=1, ready=False, game_port=28960)
        for changes in ({"map": "bad"}, {"mode": "menu"}, {"epoch": True}, {"epoch": -2},
                        {"epoch": 0}, {"game_port": 65536}, {"game_port": 1023}, {"ready": 1},
                        {"game_port": "28960"}, {"config": "evil"}, {"map": ["evil"]}):
            with self.assertRaises(ValueError):
                coop.decode(json.dumps(valid | changes).encode())
        for raw in (b'{"ready":true,"ready":false}', b'[]', b'{}', b'x' * 513):
            with self.assertRaises(ValueError):
                coop.decode(raw)
    def host(self):
        host = coop.Host(play.Start(play.KINO, "gauntlet"), 28960)
        self.enterContext(host.serve("127.0.0.1", 0))
        return host

    def test_invite_lifecycle(self):
        host = self.host()
        invite = host.issue_invite()
        info = coop.parse_invite(invite)
        self.assertEqual(len(info.secret), 32)
        self.assertAlmostEqual(info.expires, time.time() + 300, delta=2)
        with self.assertRaises(ValueError):
            coop.Guest(replace(info, secret=b"x" * 32).encode())
        guest = coop.Guest(invite)
        with self.assertRaises(ValueError):
            coop.Guest(invite)
        self.assertEqual(guest.poll(), host.state)
        with self.assertRaises(TimeoutError):
            guest.wait_ready(0)
        second = coop.Guest(host.issue_invite())
        self.assertNotEqual(second.key, guest.key)
        self.assertEqual(guest.password, second.password)
        host.revoke(guest.guest_id)
        self.assertIsNone(guest.poll())
        self.assertEqual(second.poll(), host.state)
        unused = host.issue_invite()
        host.invalidate()
        with self.assertRaises(ValueError):
            coop.Guest(unused)
        expired = host.issue_invite()
        with patch.object(coop.time, "time", return_value=time.time() + 301), self.assertRaises(ValueError):
            coop.Guest(expired)

    def test_addresses(self):
        candidates = ["172.20.0.2", "8.8.8.8", "100.75.199.47", "0.0.0.0", "127.0.0.1", "169.254.0.1"]
        with patch.object(coop, "_local_addresses", return_value=[(ip, False) for ip in candidates]):
            self.assertEqual(list(coop.detect_host_endpoints()), ["172.20.0.2", "100.75.199.47"])
        for bad in ("0.0.0.0", "example.com", "100.128.0.1", "8.8.8.8", "172.32.0.1", ""):
            with self.assertRaises(ValueError):
                with coop.Host(play.Start(play.KINO, "gauntlet"), 28960).serve(bad, 0):
                    self.fail("unsafe listener")

    def test_enrollment_rejects_forgery_and_expiry_on_server(self):
        host = self.host()
        invite = host.issue_invite()
        info = coop.parse_invite(invite)
        with patch.object(coop, "post", return_value=bytes(coop.WELCOME.size + 32)):
            with self.assertRaisesRegex(ValueError, "proof"):
                coop.Guest(invite)
        request = coop.ENROLL.pack(info.session, bytes(16))
        packet = coop.signed(info.secret, b"enroll", request)
        with patch.object(coop.time, "time", return_value=info.expires):
            with self.assertRaises(ValueError):
                host.enroll(packet)
        self.assertFalse(host.guests)

    def test_atomic_enrollment(self):
        from concurrent.futures import ThreadPoolExecutor
        host = self.host()
        invite = host.issue_invite()
        with ThreadPoolExecutor(2) as pool:
            results = [pool.submit(coop.Guest, invite) for _ in range(2)]
        self.assertEqual(sum(f.exception() is None for f in results), 1)
        self.assertEqual(len(host.guests), 1)

    def test_wire_contains_no_credentials_and_proofs_are_single_use(self):
        host = self.host()
        invite = host.issue_invite()
        packets = []
        send = coop.post

        def record(address, path, packet):
            reply = send(address, path, packet)
            packets.extend((packet, reply))
            return reply

        with patch.object(coop, "post", record):
            guest = coop.Guest(invite)
            self.assertEqual(guest.poll(), host.state)
        for secret in (invite.encode(), coop.parse_invite(invite).secret, guest.key, host.password.encode()):
            self.assertNotIn(secret, b"".join(packets))
        for path, index in (("/enroll", 0), ("/state", 2)):
            with self.assertRaises(ValueError):
                send(guest.address, path, packets[index])
        for session, age in ((guest.session, 61), (bytes(16), 0)):
            data = coop.POLL.pack(session, guest.guest_id, bytes(16), int(time.time()) - age)
            with self.assertRaises(ValueError):
                send(guest.address, "/state", coop.signed(guest.key, b"poll", data))
        with self.assertRaises(ValueError):
            send(guest.address, "/state", packets[2][:-32] + bytes(32))

    def test_replay_tampering_and_outages_cannot_stop_a_running_guest(self):
        host = self.host()
        guest = coop.Guest(host.issue_invite())
        old = guest.poll()
        host.advance(play.Start(play.MAPS[1], "gauntlet"))
        request = coop.POLL.pack(guest.session, guest.guest_id, bytes(16), int(time.time()))
        replay = host.state_reply(coop.signed(guest.key, b"poll", request))
        outcomes = [replay, replay[:-32], replay[:-1] + bytes([replay[-1] ^ 1]),
                    replay.replace(b'"epoch": 2', b'"epoch": 9'), TimeoutError(), ConnectionResetError(),
                    coop.HTTPException(), ValueError(), ConnectionError("503")]
        child = MagicMock()
        child.wait.side_effect = [subprocess.TimeoutExpired("game", 1)] * len(outcomes) + [0]
        with patch.object(coop, "post", side_effect=outcomes), patch.object(play, "stop_game") as stop, \
                patch.object(subprocess, "Popen") as popen:
            popen.return_value.__enter__.return_value = child
            self.assertEqual(play.launch(["game"], Path("."), Path("unused"), None, coordinator=guest), 0)
            stop.assert_not_called()
            self.assertEqual([call.kwargs["timeout"] for call in child.wait.call_args_list],
                             [1, 2, 4] + [8] * 7)
        self.assertEqual(guest.state, old)
        self.assertEqual(guest.poll(), host.state)
        self.assertEqual(guest.delay, 1)

    def test_busy_response_preserves_epoch_and_retry_recovers(self):
        host = self.host()
        guest = coop.Guest(host.issue_invite())
        old = guest.poll()
        host.advance(play.Start(play.MAPS[1], "gauntlet"))
        with patch.object(coop.CoordinatorServer, "admit", return_value=False):
            self.assertIsNone(guest.poll())
            self.assertEqual(guest.state, old)
        self.assertEqual(guest.poll(), host.state)

    def test_ip_burst_limit_and_refill(self):
        server = self.enterContext(coop.CoordinatorServer(("127.0.0.1", 0), None))
        with patch.object(coop.time, "monotonic", return_value=1) as clock:
            for _ in range(20):
                self.assertTrue(server.admit("one"))
                server.release("one")
            self.assertFalse(server.admit("one"))
            self.assertTrue(server.admit("other"))
            server.release("other")
            for second in range(2, 31):
                clock.return_value = second
                for _ in range(3):
                    self.assertTrue(server.admit("one"))
                    server.release("one")

    def test_windows_hostname_fallback_and_linux_interfaces(self):
        with patch.object(subprocess, "check_output", side_effect=FileNotFoundError), \
                patch.object(coop.socket, "gethostbyname_ex", return_value=("pc", [], ["10.0.0.5", "100.64.1.2"])):
            self.assertEqual(play.host_address(None), ("10.0.0.5", "private LAN"))
            self.assertEqual(play.host_address("100.64.1.2"), ("100.64.1.2", "shared address space"))
        adapters = [{"operstate": status, "addr_info": [{"local": ip}]}
                    for status, ip in (("DOWN", "172.17.0.1"), ("UP", "192.168.0.9"), ("UP", "9.9.9.9"))]
        with patch.object(subprocess, "check_output", side_effect=[b"100.75.199.47\n", json.dumps(adapters)]):
            self.assertEqual(play.host_address(None), ("100.75.199.47", "Tailscale"))

    def test_shared_address_space_requires_tailscale_evidence(self):
        adapters = [{"ifname": name, "operstate": "UNKNOWN", "addr_info": [{"local": ip}]}
                    for name, ip in (("eth0", "100.64.0.1"), ("wlan0", "192.168.1.2"),
                                     ("tailscale0", "100.64.0.2"), ("utun3", "100.64.0.3"))]
        with patch.object(subprocess, "check_output", side_effect=[FileNotFoundError(), json.dumps(adapters)]):
            endpoints = coop.detect_host_endpoints()
        self.assertEqual(list(endpoints), ["100.64.0.2", "100.64.0.3", "192.168.1.2", "100.64.0.1"])
        self.assertEqual(list(endpoints.values()), ["Tailscale", "Tailscale", "private LAN", "shared address space"])
        self.assertEqual(coop.network("100.64.0.2"), "shared address space")  # invite alone

    def test_no_wildcard_fallback(self):
        with patch.object(coop, "detect_host_endpoints", return_value=[]):
            with self.assertRaisesRegex(ValueError, "Tailscale"):
                play.host_address(None)
        with patch.object(coop, "detect_host_endpoints", return_value={"192.168.1.2": "private LAN"}):
            self.assertEqual(play.host_address(None), ("192.168.1.2", "private LAN"))
            self.assertEqual(play.host_address("10.2.1.9"), ("10.2.1.9", "private LAN"))
        with patch.object(coop, "CoordinatorServer", side_effect=OSError) as server:
            with self.assertRaisesRegex(OSError, "Cannot listen"):
                with coop.Host(play.Start(play.KINO, "gauntlet"), 28960).serve("10.0.0.1", 28961):
                    self.fail()
            server.assert_called_once()

    def test_poll_rejections_leave_last_state_untouched(self):
        host = self.host()
        guest = coop.Guest(host.issue_invite())
        original = guest.poll()
        self.assertEqual(original, host.state)
        for state in (replace(original, map=play.MAPS[1]), replace(original, game_port=28961)):
            host.state = state
            self.assertIsNone(guest.poll())
            self.assertEqual(guest.state, original)
        host.advance(play.Start(play.MAPS[1], "gauntlet"))
        self.assertEqual(guest.poll(), host.state)
        host.state = original
        self.assertIsNone(guest.poll())
        self.assertEqual(guest.state.epoch, 2)


class TwoLaunchers(unittest.TestCase):
    def test_host_seeds_zombies_before_lobby_and_preserves_queued_map(self):
        for target in play.MAPS:
            for mode, number in (("gauntlet", 2), ("roguelite", 3)):
                with self.subTest(target=target, mode=mode):
                    start = play.follow(snapshot(target, roguelite=str(number - 2)), target != play.KINO)
                    host = coop.Host(start, 28960)
                    cfg = play.lan_config(play.coordinated_start(start, host))
                    for key, value in (("ui_gametype", "zom"), ("ui_netGametypeName", "zom"),
                                       ("waw_game_mode", number), ("gauntlet_start_map", target),
                                       ("ui_mapname", target), ("gauntlet_next_map", target)):
                        self.assertIn(f"set {key} {value}\n", cfg)
                    self.assertIn('set gauntlet_pending_transition "1"', cfg)

    def test_guest_only_stops_for_a_new_epoch(self):
        host = coop.Host(play.Start(play.KINO, "gauntlet"), 28960)
        with host.serve("127.0.0.1", 0):
            guest = coop.Guest(host.issue_invite())
            old = guest.poll()
        self.assertIsNone(guest.poll())
        for outcome in (TimeoutError(), ConnectionResetError(), ValueError(), None, old, replace(old, epoch=2)):
            child = MagicMock()
            child.poll.return_value = None
            child.wait.side_effect = [subprocess.TimeoutExpired("CoDWaW.exe", 1), 0]
            with patch.object(guest, "poll", side_effect=[outcome]), patch.object(play, "stop_game") as stop, \
                    patch.object(subprocess, "Popen") as popen:
                popen.return_value.__enter__.return_value = child
                args = (["CoDWaW.exe"], Path("."), Path("console.log"), None)
                self.assertEqual(play.launch(*args, coordinator=guest), 0)
                if outcome and isinstance(outcome, coop.State) and outcome.epoch > 1:
                    stop.assert_called_once_with(child, args[0], None)
                else:
                    self.assertEqual(child.wait.call_count, 2)
                    stop.assert_not_called()

    def test_stock_kino_stock(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        route = [play.MAPS[1], play.KINO, play.MAPS[2], play.KINO, play.MAPS[3], play.KINO, play.MAPS[4]]
        first = play.Start(route[0], "roguelite", lobby=True)
        host = coop.Host(first, 29871)
        self.enterContext(host.serve("127.0.0.1", 0))
        guest = coop.Guest(host.issue_invite())
        joined = [Event() for _ in route]
        calls = {"host": [], "guest": []}
        for role in calls:
            base = root / role / "mods" / play.MOD
            (base / "kino").mkdir(parents=True)
            for name in ("mod.ff", "waw_gauntlet.iwd", "kino/localized_kinodertoten.ff",
                         "kino/waw_gauntlet.iwd", *("kino/" + n for n in play.build.KINO_HASHES)):
                (base / name).touch()

        def game(command, folder, logfile, prefix, show, coordinator, resume_cfg):
            role = command[0]
            index = len(calls[role])
            self.assertEqual(resume_cfg, logfile.parent / command[-1])
            config = resume_cfg.read_text()
            self.assertIn("set bz_kino_hide_password 1", config)
            self.assertIn(host.password, config)
            self.assertNotIn(host.password, str(command))
            self.assertNotIn(guest.key.hex(), str(command))
            if role == "guest":
                self.assertIn("+exec", command)
            calls[role].append(config)
            self.assertEqual(coordinator.state.epoch, index + 1)
            self.assertEqual(coordinator.state.map, route[index])
            self.assertEqual(logfile.parent.name, "kino" if route[index] == play.KINO else play.MOD)
            if role == "host":
                self.assertFalse(host.state.ready)
                self.assertIn("set bz_kino_coop_coord 1", config)
                if index:
                    self.assertIn('set gauntlet_player_points "n_host=3200;n_guest=600"', config)
                host.observe("Opening IP socket: localhost:29871\n      dvar set systemlinkpartyandhost 1\n      dvar set party_iamhost 1\n"
                             f"      dvar set ui_mapname {route[index]}\n")
                self.assertTrue(joined[index].wait(6))
                logfile.write_text(snapshot(route[index+1], player_points="n_host=3200;n_guest=600")
                                   if index + 1 < len(route) else "done")
            else:
                self.assertTrue(guest.state.ready)
                self.assertNotIn("gauntlet_", config)
                self.assertEqual(guest.password, host.password)
                self.assertNotIn("+map", command)
                joined[index].set()
                logfile.write_text(snapshot(play.KINO))  # never consume a guest log as a host
                if index + 1 < len(route):
                    deadline = time.monotonic() + 5
                    while guest.poll().epoch == index + 1:
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.1)
            return 0

        with patch.object(play.build, "verify_lan"), patch.object(play, "launch", game), ThreadPoolExecutor(2) as pool:
            runs = [pool.submit(play.run, first, root / role, [role], root, root / role / "sessions",
                                coordinator=peer) for role, peer in (("host", host), ("guest", guest))]
            for future in runs:
                self.assertEqual(future.result(timeout=15), 0)
        self.assertEqual([len(v) for v in calls.values()], [len(route)] * 2)


class Readiness(unittest.TestCase):
    def test_quitting_host_is_unavailable_until_a_new_socket_and_lobby(self):
        host = coop.Host(play.Start(play.KINO, "roguelite"), 28960)
        self.enterContext(host.serve("127.0.0.1", 0))
        guest = coop.Guest(host.issue_invite())
        socket = "Opening IP socket: localhost:28960\n"
        lobby = ("      dvar set systemlinkpartyandhost 1\n      dvar set ui_mapname kinodertoten\n"
                 "      dvar set party_iamhost 1\n")
        host.observe(socket + lobby)
        ready = guest.poll()
        self.assertTrue(ready.ready)
        host.observe("      dvar set cl_chat_output0 quitting...\n")
        self.assertEqual(guest.poll(), ready)
        # WaW can shut down without a Party_StopParty or a change to either host flag.
        host.observe("quitting...\r\n----- CL_Shutdown -----\r\nUnloaded fastfile code_post_gfx\r\n")
        self.assertEqual(guest.poll(), replace(ready, ready=False))
        host.observe(lobby)
        self.assertFalse(guest.poll().ready)
        host.advance(play.Start(play.MAPS[1], "roguelite"))
        self.assertFalse(guest.poll().ready)
        host.observe(socket + lobby.replace(play.KINO, play.MAPS[1]))
        self.assertEqual(guest.poll(), replace(ready, map=play.MAPS[1], epoch=2))

    def test_fast_host_exit_withdraws_lobby_before_archiving(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        mod = root / "mods" / play.MOD / "kino"
        mod.mkdir(parents=True)
        for name in ("mod.ff", "waw_gauntlet.iwd"):
            (mod / name).touch()
        start = play.Start(play.KINO, "gauntlet", lobby=True)
        host = coop.Host(start, 28960)

        def game(command, folder, logfile, *args, **kwargs):
            logfile.write_text("Opening IP socket: localhost:28960\n      dvar set systemlinkpartyandhost 1\n"
                               "      dvar set party_iamhost 1\n      dvar set ui_mapname kinodertoten\n")
            host.observe_file(logfile)
            self.assertTrue(host.state.ready)
            return 0

        archive = play.archive

        def check_archive(logfile, saved, coordinator):
            self.assertFalse(host.state.ready)
            archive(logfile, saved, coordinator)

        with patch.object(play.build, "verify_lan"), patch.object(play, "launch", game), \
                patch.object(play, "archive", check_archive):
            self.assertEqual(play.run(start, root, ["game"], root, root / "sessions", coordinator=host), 0)

    def test_lobby_edits_keep_guests_running_and_new_guests_can_join(self):
        first, second = play.MAPS[1:3]
        host = coop.Host(play.Start(first, "gauntlet"), 28960)
        self.enterContext(host.serve("127.0.0.1", 0))
        host.observe("Opening IP socket: localhost:28960\n      dvar set systemlinkpartyandhost 1\n"
                     f"      dvar set party_iamhost 1\n      dvar set ui_mapname {first}\n")
        guest = coop.Guest(host.issue_invite())
        self.assertTrue(guest.poll().ready)
        for change, name, mode in (("gauntlet_roguelite 1", first, "roguelite"),
                                   (f"ui_mapname {second}", second, "roguelite"),
                                   ("gauntlet_roguelite 0", second, "gauntlet"),
                                   ("gauntlet_enabled 0", second, "enhanced"),
                                   ("bz_enabled 0", second, "classic")):
            host.observe("      dvar set " + change + "\n")
            with patch.object(subprocess, "Popen") as popen, patch.object(play, "stop_game") as stop:
                child = popen.return_value.__enter__.return_value
                child.wait.side_effect = [subprocess.TimeoutExpired("game", 1), 0]
                play.launch(["game"], Path("."), Path("unused"), None, coordinator=guest)
                stop.assert_not_called()
            self.assertEqual(guest.state, coop.State(name, mode, 28960, 1, True))
        self.assertEqual(coop.Guest(host.issue_invite()).wait_ready(1), guest.state)
        host.observe("      dvar set ui_mapname kinodertoten\n")
        self.assertEqual(guest.poll(), coop.State(second, "classic", 28960, 1, False))

    def test_departure_and_reentry_in_one_epoch(self):
        host = coop.Host(play.Start(play.KINO, "gauntlet"), 28960)
        ready = ("      dvar set systemlinkpartyandhost 1\n      dvar set party_iamhost 1\n"
                 "      dvar set ui_mapname kinodertoten\n")
        log = "Opening IP socket: localhost:28960\n" + ready
        with host.serve("127.0.0.1", 0):
            guest = coop.Guest(host.issue_invite())
            for loss in ("      dvar set systemlinkpartyandhost 0", "      dvar set party_iamhost 0",
                         "      dvar set ui_mapname mak", "CL_Disconnect", "Returning to main menu"):
                host.observe(log)
                self.assertTrue(guest.poll().ready)
                log += loss + "\n"
                host.observe(log)
                self.assertFalse(guest.poll().ready)
                log += ready
            host.observe(log)
            self.assertTrue(guest.poll().ready)

    def test_live_log_only_consumes_complete_lines_and_resets_on_truncation(self):
        host = coop.Host(play.Start(play.KINO, "gauntlet"), 28960)
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "console.log"
        ready = ("Opening IP socket: localhost:28960\n      dvar set systemlinkpartyandhost 1\n"
                 "      dvar set party_iamhost 1\n      dvar set ui_mapname kinodertoten\n")
        path.write_text(ready + "Calling Party_StopParty()")
        host.observe_file(path)
        self.assertTrue(host.state.ready)
        with path.open("a") as log:
            log.write(" on lobby\n")
        host.observe_file(path)
        self.assertFalse(host.state.ready)
        with path.open("a") as log:
            log.write(ready)
        host.observe_file(path)
        self.assertTrue(host.state.ready)
        path.write_text("")
        host.observe_file(path)
        self.assertFalse(host.state.ready)

    def test_capacity_returns_busy_and_releases_slot(self):
        import socket
        import threading

        # The worker closes its socket before its finally block returns the slot.
        # Wait for actual cleanup before each request to this one-slot server.
        released = threading.Event()
        release = coop.CoordinatorServer.release

        def observe_release(server, ip):
            release(server, ip)
            released.set()

        self.enterContext(patch.object(coop.CoordinatorServer, "release", observe_release))
        host = coop.Host(play.Start(play.KINO, "gauntlet"), 28960)
        with patch.object(coop.CoordinatorServer, "max_clients", 1), host.serve("127.0.0.1", 0) as port:
            with socket.create_connection(("127.0.0.1", port), timeout=2) as slow:
                slow.sendall(b"GET /state HTTP/1.0\r\n")
                with socket.create_connection(("127.0.0.1", port), timeout=2) as busy:
                    self.assertIn(b"503", busy.recv(128))
                slow.sendall(b"\r\n")
                while slow.recv(1024):
                    pass
            self.assertTrue(released.wait(2))
            released.clear()
            guest = coop.Guest(host.issue_invite())
            self.assertTrue(released.wait(2))
            self.assertEqual(guest.poll(), host.state)
