"""Run the real stage scripts and exercise two launchers over loopback."""
import json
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
        for bad in ("test;quit", "example.com/path", "a:22", "foo:28960 +quit"):
            with self.assertRaises(ValueError):
                coop.endpoint(bad)

    def test_auth_timeouts_and_disconnect(self):
        host = coop.Host(play.Start(play.KINO, "gauntlet"), 28960)
        with host.serve("127.0.0.1", 0) as number:
            addr = f"127.0.0.1:{number}"
            with self.assertRaises(ValueError):
                coop.Guest(addr, "wrong").poll()
            guest = coop.Guest(addr, host.token)
            self.assertEqual(guest.poll(), host.state)
            with self.assertRaises(TimeoutError):
                guest.wait_ready(0)
            host.observe("Opening IP socket: localhost:28961\n      dvar set systemlinkpartyandhost 1\n      dvar set party_iamhost 1\n"
                         "      dvar set ui_mapname kinodertoten\n")
            self.assertFalse(host.state.ready)
        self.assertIsNone(guest.poll())
        guest.last_seen -= 16
        with self.assertRaises(TimeoutError):
            guest.poll()


class TwoLaunchers(unittest.TestCase):
    def test_guest_closes_its_process_on_epoch_change_or_loss(self):
        guest = coop.Guest("127.0.0.1", "test")
        guest.state = coop.State(play.KINO, "gauntlet", 28960, 1, True)
        new = coop.State(play.MAPS[1], "gauntlet", 28960, 2, False)
        for outcome in (new, TimeoutError("Lost connection")):
            child = MagicMock()
            child.poll.return_value = None
            child.wait.side_effect = subprocess.TimeoutExpired("CoDWaW.exe", 1)
            with patch.object(guest, "poll", side_effect=[outcome]), patch.object(play, "stop_game") as stop, \
                    patch.object(subprocess, "Popen") as popen:
                popen.return_value.__enter__.return_value = child
                args = (["CoDWaW.exe"], Path("."), Path("console.log"), None)
                if outcome is new:
                    self.assertEqual(play.launch(*args, coordinator=guest), 0)
                else:
                    with self.assertRaises(TimeoutError):
                        play.launch(*args, coordinator=guest)
                stop.assert_called_once_with(child, args[0], None)

    def test_stock_kino_stock(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        import time

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        route = [play.MAPS[1], play.KINO, play.MAPS[2]]
        first = play.Start(route[0], "roguelite", lobby=True)
        host = coop.Host(first, 29871)
        port = self.enterContext(host.serve("127.0.0.1", 0))
        guest = coop.Guest(f"127.0.0.1:{port}", host.token)
        joined = [Event() for _ in route]
        calls = {"host": [], "guest": []}
        for role in calls:
            base = root / role / "mods" / play.MOD
            (base / "kino").mkdir(parents=True)
            for name in ("mod.ff", "waw_gauntlet.iwd", "kino/localized_kinodertoten.ff",
                         "kino/waw_gauntlet.iwd", *("kino/" + n for n in play.build.KINO_HASHES)):
                (base / name).touch()

        def game(command, folder, logfile, prefix, show, coordinator):
            role = command[0]
            index = len(calls[role])
            config = (logfile.parent / command[-1]).read_text() if role == "host" else ""
            if role == "guest":
                self.assertNotIn("+exec", command)
            calls[role].append(config)
            self.assertEqual(coordinator.state.epoch, index + 1)
            self.assertEqual(coordinator.state.map, route[index])
            self.assertEqual(logfile.parent.name, "kino" if index == 1 else play.MOD)
            if role == "host":
                self.assertFalse(host.state.ready)
                self.assertIn("set bz_kino_coop_coord 1", config)
                if index:
                    self.assertIn('set gauntlet_player_points "n_host=3200;n_guest=600"', config)
                host.observe("Opening IP socket: localhost:29871\n      dvar set systemlinkpartyandhost 1\n      dvar set party_iamhost 1\n"
                             f"      dvar set ui_mapname {route[index]}\n")
                self.assertTrue(joined[index].wait(6))
                logfile.write_text(snapshot(route[index+1], player_points="n_host=3200;n_guest=600")
                                   if index < 2 else "done")
            else:
                self.assertTrue(guest.state.ready)
                self.assertNotIn("gauntlet_", config)
                self.assertNotIn(host.token, str(command))
                self.assertNotIn("+map", command)
                joined[index].set()
                logfile.write_text(snapshot(play.KINO))  # never consume a guest log as a host
                if index < 2:
                    deadline = time.monotonic() + 5
                    while guest.poll().epoch == index + 1:
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.01)
            return 0

        with patch.object(play.build, "verify_lan"), patch.object(play, "launch", game), ThreadPoolExecutor(2) as pool:
            runs = [pool.submit(play.run, first, root / role, [role], root, root / role / "sessions",
                                coordinator=peer) for role, peer in (("host", host), ("guest", guest))]
            for future in runs:
                self.assertEqual(future.result(timeout=15), 0)
        self.assertEqual([len(v) for v in calls.values()], [3, 3])


class Readiness(unittest.TestCase):
    def test_departure_and_reentry_in_one_epoch(self):
        host = coop.Host(play.Start(play.KINO, "gauntlet"), 28960)
        ready = ("      dvar set systemlinkpartyandhost 1\n      dvar set party_iamhost 1\n"
                 "      dvar set ui_mapname kinodertoten\n")
        log = "Opening IP socket: localhost:28960\n" + ready
        with host.serve("127.0.0.1", 0) as port:
            guest = coop.Guest(f"127.0.0.1:{port}", host.token)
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
        host = coop.Host(play.Start(play.KINO, "gauntlet"), 28960)
        with patch.object(coop.CoordinatorServer, "max_clients", 1), host.serve("127.0.0.1", 0) as port:
            with socket.create_connection(("127.0.0.1", port), timeout=2) as slow:
                slow.sendall(b"GET /state HTTP/1.0\r\n")
                with socket.create_connection(("127.0.0.1", port), timeout=2) as busy:
                    self.assertIn(b"503", busy.recv(128))
                slow.sendall(f"Authorization: Bearer {host.token}\r\n\r\n".encode())
                while slow.recv(1024):
                    pass
            guest = coop.Guest(f"127.0.0.1:{port}", host.token)
            self.assertEqual(guest.poll(), host.state)
