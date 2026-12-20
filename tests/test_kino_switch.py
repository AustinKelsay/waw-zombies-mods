import argparse
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from extras.kino import play


class KinoSwitch(unittest.TestCase):
    def test_coop_log_redaction_even_on_crash_and_previous_session(self):
        from extras.kino import coop
        from io import StringIO
        import sys
        root = Path(self.enterContext(TemporaryDirectory()))
        mod = root / "mods" / play.MOD / "kino"
        mod.mkdir(parents=True)
        for name in ("mod.ff", "waw_gauntlet.iwd"):
            (mod / name).touch()
        start = play.Start(play.KINO, "gauntlet", lobby=True)
        host = coop.Host(start, 28960)
        self.enterContext(host.serve("127.0.0.1", 0))
        invite = host.issue_invite()
        output = StringIO()
        with patch.object(sys, "stdin", StringIO(invite + "\n")), patch.object(sys, "stdout", output):
            guest = play.join()
        host.state = coop.State(play.KINO, "gauntlet", 28960, 1, True)
        (mod / "console.log").write_text('earlier old-secret and other-key\n'
                                        'dvar set G_PASSWORD old-secret\n"password" is: "other-key"\n'
                                        '--token=old-token\nlater old-token\nprevious\n'
                                        '"g_password" is: "older-pass^7" default: ""\necho older-pass\n')

        def fail(command, folder, logfile, *args, **kwargs):
            self.assertNotIn(guest.password, str(command))
            self.assertNotIn(invite, str(command))
            self.assertNotIn(guest.key.hex(), str(command))
            cfg = (mod / command[-1]).read_text()
            self.assertIn(f'set g_password "{host.password}"', cfg)
            self.assertIn(f'set password "{host.password}"', cfg)
            logfile.write_text(f'dvar set g_password {host.password}\n"password" is: "{host.password}"\n'
                               f'{invite}\n{guest.key.hex()}\nother {host.password}\ncheckpoint\n')
            raise OSError("simulated game error")

        with patch.object(play.build, "verify_lan"), patch.object(play, "launch", fail), \
                patch.object(sys, "stdout", output), self.assertRaisesRegex(OSError, "simulated"):
            play.run(start, root, ["game"], root, root / "sessions", coordinator=guest)
        self.assertFalse(list(root.rglob("resume.cfg")))
        self.assertFalse((mod / "console.log").exists())
        archives = "".join(p.read_text() for p in (root / "sessions").rglob("*.log"))
        self.assertIn("previous", archives)
        self.assertIn("checkpoint", archives)
        for sensitive in ("old-secret", "other-key", "old-token", "older-pass", guest.password, invite, guest.key.hex()):
            self.assertNotIn(sensitive, archives + output.getvalue())

    def test_coop_resume_cleared_while_game_is_open_without_a_backdrop(self):
        from extras.kino import coop
        root = Path(self.enterContext(TemporaryDirectory()))
        host = coop.Host(play.Start(play.KINO, "gauntlet"), 28960)
        self.enterContext(host.serve("127.0.0.1", 0))
        guest = coop.Guest(host.issue_invite())
        guest.poll()
        cfg = root / "resume.cfg"
        log = root / "console.log"
        for peer, role, marker in ((host, "host", "      dvar set party_iamhost 1"),
                                   (guest, "guest", "Scanning for servers on the local network")):
            cfg.write_text(f'set gauntlet_run_id "run_23"\nset g_password "{host.password}"\n')
            log.write_text("starting\n")

            def wait(timeout):
                if child.wait.call_count == 3:
                    self.assertEqual(cfg.read_bytes(), b"")
                    return 0
                self.assertIn(host.password, cfg.read_text())
                if child.wait.call_count == 2:
                    with log.open("a") as stream:
                        stream.write(marker + "\n")
                raise subprocess.TimeoutExpired("game", timeout)

            with self.subTest(role=role), patch.object(subprocess, "Popen") as popen:
                child = popen.return_value.__enter__.return_value
                child.wait.side_effect = wait
                play.launch(["game", "+set", "bz_kino_boot", role, "+exec", "resume.cfg"],
                            root, log, None, coordinator=peer, resume_cfg=cfg)

    def test_command_line_secrets_are_rejected_without_echo(self):
        from io import StringIO
        for args in (["--token", "retired-code"], ["--coop-join", "WAW1-private"]):
            with patch("sys.argv", ["play.py", *args]), patch("sys.stderr", new_callable=StringIO) as err:
                with self.assertRaises(SystemExit):
                    play.main()
                self.assertNotIn(args[-1], err.getvalue())

    def test_linux_runtime_selection_and_teardown_binary(self):
        with TemporaryDirectory() as tmp:
            steam = Path(tmp) / "Steam Library"
            common = steam / "steamapps/common"
            proton = str(common / "Proton - Experimental/proton")
            bare = [proton, "waitforexitandrun"]
            self.assertEqual(play._proton_command(steam), bare)
            self.assertEqual(play._proton_bin(bare), proton)
            for name in ("SteamLinuxRuntime_sniper", "SteamLinuxRuntime_4"):
                run = common / name / "run"
                run.parent.mkdir(parents=True)
                run.touch(mode=0o755)
                cmd = play._proton_command(steam)
                self.assertEqual(cmd, [str(run), "--", *bare])
                self.assertEqual(play._proton_bin(cmd), proton)
            self.assertEqual(play._proton_bin(["custom-launcher"]), "custom-launcher")
            with patch("subprocess.run") as invoke:
                play.stop_prefix(cmd, steam / "private")
                for call, flag in zip(invoke.call_args_list, ("-k", "-w"), strict=True):
                    self.assertEqual(call.args[0], [Path(proton).parent / "files/bin/wineserver", flag])
                    self.assertEqual(call.kwargs["env"]["WINEPREFIX"], str(steam / "private/pfx"))

    def test_spawn_before_a_large_log_burst_reveals_the_game_once(self):
        with TemporaryDirectory() as tmp, patch.object(play.subprocess, "Popen") as popen:
            folder = Path(tmp)
            log = folder / "console.log"
            cfg = folder / "resume.cfg"
            cfg.write_text('set gauntlet_active "1"\n', encoding="ascii")
            log.write_bytes(b"*** CLIENT SPAWN 0 " + b"." * 85000)
            child = popen.return_value.__enter__.return_value
            child.wait.side_effect = [subprocess.TimeoutExpired("game", 0.1)] * 2 + [0]
            shown = []
            self.assertEqual(
                play.launch(["WaW", "+map", play.KINO], folder, log, folder, shown.append, resume_cfg=cfg),
                0,
            )
            self.assertEqual(shown, [None])
            self.assertEqual(cfg.read_text(encoding="ascii"), "")

    def test_resume_cfg_cleared_on_windows_after_stage_init(self):
        with TemporaryDirectory() as tmp, patch.object(play.subprocess, "Popen") as popen:
            folder = Path(tmp)
            log = folder / "console.log"
            cfg = folder / "resume.cfg"
            cfg.write_text('set gauntlet_active "1"\n', encoding="ascii")
            log.write_bytes(b"GAUNTLET_EVENT|STAGE_INIT|cycle=1;stage=3\n")
            child = popen.return_value.__enter__.return_value
            child.wait.side_effect = [subprocess.TimeoutExpired("game", 0.1), 0]
            self.assertEqual(
                play.launch(["WaW", "+map", play.KINO], folder, log, None, None, resume_cfg=cfg),
                0,
            )
            self.assertEqual(cfg.read_text(encoding="ascii"), "")

    def test_coordinated_host_and_guest_args_and_lobby_normalization(self):
        from extras.kino import coop
        host = coop.Host(play.Start(play.KINO, "roguelite", lobby=True), 28960)
        switched = play.follow(self.session(), False)
        self.assertFalse(switched.lobby)
        normalized = play.coordinated_start(switched, host)
        self.assertTrue(normalized.lobby)
        self.enterContext(host.serve("127.0.0.1", 0))
        guest = coop.Guest(host.issue_invite())
        guest_args = play.arguments(play.Start(play.KINO, "roguelite", lobby=True), "resume.cfg",
                                    coordinator=guest)
        self.assertEqual(guest_args[guest_args.index("bz_kino_installed") + 1], "1")
        self.assertNotIn("ui_autoContinue", guest_args)

    def test_enhanced_reveal_waits_for_script_spawn_after_engine_spawn(self):
        with TemporaryDirectory() as tmp, patch.object(play.subprocess, "Popen") as popen:
            folder = Path(tmp)
            log = folder / "console.log"
            log.write_bytes(b"*** CLIENT SPAWN 0\n")
            shown = []

            def wait(timeout):
                if shown:
                    return 0
                if log.stat().st_size > 30:
                    self.fail("script spawn never revealed the game")
                if child.wait.call_count == 2:
                    with log.open("ab") as stream:
                        stream.write(b"BZ_EVENT|PLAYER_SPAWN|t=1250\n")
                raise subprocess.TimeoutExpired("WaW", timeout)

            child = popen.return_value.__enter__.return_value
            child.wait.side_effect = wait
            play.launch(["WaW", "+set", "bz_enabled", "1", "+map", play.KINO], folder, log, folder, shown.append)
            self.assertEqual(child.wait.call_count, 3)
            self.assertEqual(shown, [None])

    def test_frontend_reveal_waits_for_profile_or_lobby_readiness(self):
        cases = (
            ([], b"dvar set ui_playerProfileAlreadyChosen 1"),
            (["+set", "bz_kino_boot", "host"], b"dvar set party_iamhost 1"),
            (["+set", "bz_kino_boot", "guest"], b"Scanning for servers on the local network"),
        )
        for args, marker in cases:
            with self.subTest(args=args), TemporaryDirectory() as tmp, patch.object(play.subprocess, "Popen") as popen:
                folder = Path(tmp)
                log = folder / "console.log"
                log.write_bytes(marker + b"\n" + b"." * 70000)
                child = popen.return_value.__enter__.return_value
                child.wait.side_effect = [subprocess.TimeoutExpired("game", 0.1)] * 2 + [0]
                shown = []
                play.launch(["WaW", *args], folder, log, folder, shown.append)
                self.assertEqual(shown, [None])

    def test_backdrop_names_the_role_and_clipboard_result(self):
        from extras.kino import window
        for status, expected in (("waiting", "Waiting"), ("guest", "Find Game"), ("copied", "INVITE COPIED")):
            self.assertIn(expected, " ".join(window.loading_text("ROGUELITE", True, status, play.KINO)))
        self.assertNotIn("COPIED", window.loading_text("ROGUELITE", True, "", play.KINO)[0])

    def test_named_profile_validation_rejects_empty_and_temp(self):
        with TemporaryDirectory() as tmp:
            app = Path(tmp)
            self.assertFalse(play.has_named_profile(app))
            active = app / "players/profiles/active.txt"
            active.parent.mkdir(parents=True)
            for bad in (b"", b"   \n", b"$$$\n"):
                active.write_bytes(bad)
                self.assertFalse(play.has_named_profile(app))
            active.write_bytes(b"Player\n")
            self.assertTrue(play.has_named_profile(app))

    def test_managed_solo_identity_survives_offline_profile_rename(self):
        from tests.gsc_runtime import GscRuntime
        rt = GscRuntime(Path(__file__).resolve().parents[1] / "mod")
        rt.dvars.set("bz_kino_managed", "1")
        rt.dvars.set("bz_kino_coop_coord", "0")
        rt.dvars.set("onlinegame", "0")
        rt.dvars.set("systemlink", "0")
        rt.dvars.set("splitscreen", "0")
        rt.call("maps/_gauntlet_state.gsc", "record_player_points", "0", "Unknown Soldier", 7876)
        self.assertEqual(
            rt.call("maps/_gauntlet_state.gsc", "get_recorded_player_points", "0", "Player"),
            7876,
        )
        # Co-op / online preserves distinct per-player identities.
        rt.dvars.set("onlinegame", "1")
        self.assertEqual(rt.call("maps/_gauntlet_state.gsc", "make_player_key", "0", "Player"), "n_player")
        self.assertEqual(
            rt.call("maps/_gauntlet_state.gsc", "make_player_key", "0", "Unknown Soldier"),
            "n_unknown_20soldier",
        )

    def session(self, **changes):
        values = dict.fromkeys(play.FIELDS, "")
        values.update(run_id="run_4100", current_map=play.KINO, active="1", pending_transition="1",
                      stage="2", cycle="1", start_round="7", target_round="13", total_rounds="6",
                      announced_map="nazi_zombie_factory", player_points="n_wave=5590;n_friend=820",
                      world_state="factory:1:-200/56", roguelite="1")
        values.update(changes)
        lines = ["KINO_SAVE|begin", *[f"KINO_FIELD|{k}={v}" for k,v in values.items()],
                 "KINO_SWITCH|" + values["current_map"]]
        return "\n".join("      dvar set gauntlet_event GAUNTLET_EVENT|" + row for row in lines)

    def test_exclusions_survive_fresh_picker_and_run_restarts(self):
        prefix = "      dvar set "
        log = "".join(prefix + row + "\n" for row in (
            "gauntlet_enabled 1", "gauntlet_excl_factory 1", "gauntlet_excl_kino 0",
            "gauntlet_excl_asylum 1", "gauntlet_excl_asylum 0", "bz_kino_request coop"))
        start = play.follow(log, False)
        self.assertIn("set gauntlet_excl_factory 1", play.lan_config(start))
        self.assertNotIn("set gauntlet_excl_asylum 1", play.lan_config(start))
        self.assertNotIn("gauntlet_next_map", play.lan_config(start))
        for kino, target in ((False, play.KINO), (True, "nazi_zombie_prototype")):
            start = play.follow(self.session(current_map=target, excl_sumpf="1"), kino)
            self.assertIn('set gauntlet_excl_sumpf "1"', start.config)
            self.assertIn('set gauntlet_excl_factory "0"', start.config)
        with self.assertRaises(ValueError):
            play.follow(self.session(excl_sumpf="2"), False)

    def test_cycle(self):
        nxt = play.follow(self.session(), False)
        self.assertEqual((nxt.map, nxt.mode), (play.KINO, "roguelite"))
        self.assertIn('set gauntlet_player_points "n_wave=5590;n_friend=820"', nxt.config)
        self.assertIn('set gauntlet_world_state "factory:1:-200/56"', nxt.config)
        self.assertNotIn("bz_kino_managed", nxt.config)

    def test_normal_exit_and_incomplete_snapshot(self):
        self.assertIsNone(play.follow("quit", False))
        self.assertIsNone(play.follow(self.session().split("KINO_SWITCH")[0], False))
        with self.assertRaises(ValueError):
            play.follow(self.session().replace("KINO_FIELD|cycle", "IGNORED|cycle"), False)

    def test_rejects_malformed_or_wrong_direction(self):
        for bad in (dict(stage="0"),dict(player_points='evil";quit'),dict(current_map="unknown"),
                    dict(pending_transition="0"),dict(stage="2\nquit")):
            with self.assertRaises(ValueError):
                play.follow(self.session(**bad), False)
        with self.assertRaises(ValueError):
            play.follow(self.session(), True)

    def test_picker(self):
        for mode, gauntlet, rogue in (("enhanced",0,0), ("gauntlet",1,0), ("roguelite",1,1)):
            log = f"      dvar set gauntlet_enabled {gauntlet}\n      dvar set gauntlet_roguelite {rogue}\n      dvar set bz_kino_request solo\n"
            self.assertEqual(play.follow(log, False), play.Start(play.KINO, mode))
            self.assertIsNone(play.follow("chat: " + log.splitlines()[-1], False))

    @patch("subprocess.check_output")
    def test_focused_monitor_and_fallbacks(self, query):
        query.return_value = '[{"width":1920,"height":1080},{"focused":true,"width":2560,"height":1440}]'
        self.assertEqual(play.detect_resolution(), "2560x1440")
        query.side_effect = [FileNotFoundError(), '[{"modes":[{"width":1920,"height":1200,"current":true}]}]']
        self.assertEqual(play.detect_resolution(), "1920x1200")
        query.side_effect = ["bad", subprocess.TimeoutExpired("wlr-randr", 2),
                             "DP-1 connected 800x600+0+0\nDP-2 connected primary 1600x900+800+0"]
        self.assertEqual(play.detect_resolution(), "1600x900")
        query.side_effect = OSError()
        self.assertEqual(play.detect_resolution(), "1280x720")

    def test_resolution_argument(self):
        self.assertEqual(play.resolution("1920X1080"), "1920x1080")
        for value in ("0x0", "1920x", "-1x720", "1280x720 +quit", "99999x99999"):
            with self.assertRaises(argparse.ArgumentTypeError):
                play.resolution(value)

    def test_only_waw_startup_dialogs_are_eligible(self):
        from extras.kino.window import is_settings_dialog
        waw = ("steam_app_10090", "steam_app_10090")
        for title in ("Set Optimal Settings?", "Improper Quit Detected", "Run in Safe Mode?"):
            self.assertTrue(is_settings_dialog(title, waw))
            self.assertFalse(is_settings_dialog(title, ("other", "other")))
        self.assertFalse(is_settings_dialog("Set Optimal Settings?", ("other", "other")))
        self.assertFalse(is_settings_dialog("Set Optimal Settings?", None))
        self.assertFalse(is_settings_dialog("Create Online Profile", waw))
        self.assertFalse(is_settings_dialog("Call of Duty", waw))

    def test_fallback_without_wayland_keeps_the_user_display(self):
        import os
        from extras.kino.window import game_window
        with patch.dict(os.environ, {"DISPLAY": ":7"}, clear=True):
            with game_window("1920x1080") as show:
                self.assertIsNone(show)
            self.assertEqual(os.environ["DISPLAY"], ":7")

    def test_kino_starts_with_the_waw_mode_already_selected(self):
        from pathlib import Path
        path = Path(__file__).resolve().parents[1] / "mod/maps/createfx/kinodertoten_fx.gsc"
        source = path.read_text()
        self.assertLess(source.index("bz_enabled()"), source.index("level thread kino_accept_mode()"))
        self.assertLess(source.index("ugxm_vote_menu_before_show"), source.index('"ugxm_vote_host", "start"'))
        self.assertIn('notify( "menuresponse", "ugxm_vote_host", "start" )', source)
        self.assertNotIn('"start_all"', source)
        self.assertLess(source.index('["gamemode_classic"] = undefined'), source.index('"ugxm_vote_host", "start"'))
        self.assertNotIn("setstat", source.lower())

    def test_wipe_exits_solo_only_after_clearing_the_run(self):
        path = Path(__file__).resolve().parents[1] / "mod/maps/createfx/kinodertoten_fx.gsc"
        end = path.read_text().split("\nkino_end()\n")[1].split("\n}")[0]
        self.assertLess(end.index("!level.gauntlet_stage_cleared"), end.index("_gauntlet_mode::on_end_game()"))
        guard = end.index(r"if ( !maps\_gauntlet_transition::use_coop_path() )")
        self.assertLess(end.index("_gauntlet_mode::on_end_game()"), guard)
        self.assertLess(guard, end.index('exit_solo( "team_wipe" )'))

    def test_menu_directions_and_modes(self):
        for mode in ("classic", "enhanced", "gauntlet", "roguelite"):
            for name in play.MAPS:
                for kind in ("solo", "coop"):
                    if mode == "classic" and name == play.KINO:
                        continue
                    request = kind if name == play.KINO else f"{kind}:{name}"
                    log = "".join(f"      dvar set {key} {value}\n" for key, value in
                                  play.mode_settings(play.Start("", mode)).items())
                    log += f"      dvar set bz_kino_request {request}\n"
                    start = play.follow(log, name != play.KINO)
                    self.assertEqual(start, play.Start(name, mode, lobby=kind == "coop"))
                    self.assertIsNone(play.follow(log, name == play.KINO))
                    args = play.arguments(start, "resume.cfg")
                    self.assertIn("mods/waw_gauntlet" + ("/kino" if name == play.KINO else ""), args)
                    self.assertEqual("+map" in args, kind == "solo")
                    self.assertEqual("ui_autoContinue" in args, kind == "solo" and mode != "classic")
                    self.assertNotIn("+devmap", args)
        for invalid in ("solo:mak", "coop:kinodertoten", "solo:nazi_zombie_factory;quit"):
            with self.assertRaises(ValueError):
                play.follow("      dvar set bz_kino_request " + invalid, True)

    def test_display_shutdown_reports_a_cli_error(self):
        with patch.object(play, "main", side_effect=RuntimeError("Display closed")):
            with self.assertRaisesRegex(SystemExit, "Could not start or continue WaW: Display closed"):
                play.cli()
