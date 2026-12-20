import argparse
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from extras.kino import play


class KinoSwitch(unittest.TestCase):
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

    def test_only_waw_hardware_dialog_is_eligible(self):
        from extras.kino.window import is_settings_dialog
        waw = ("steam_app_10090", "steam_app_10090")
        self.assertTrue(is_settings_dialog("Set Optimal Settings?", waw))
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
        for invalid in ("solo:mak", "coop:kinodertoten", "solo:nazi_zombie_factory;quit"):
            with self.assertRaises(ValueError):
                play.follow("      dvar set bz_kino_request " + invalid, True)

    def test_display_shutdown_reports_a_cli_error(self):
        with patch.object(play, "main", side_effect=RuntimeError("Display closed")):
            with self.assertRaisesRegex(SystemExit, "Could not start or continue WaW: Display closed"):
                play.cli()
