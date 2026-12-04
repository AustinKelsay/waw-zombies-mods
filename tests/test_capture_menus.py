"""Offline contracts for the menu lab's presets, input sequence and prefix isolation."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import capture_menus as lab
from waw_harness import bridge, input as xinput, logtail, session


class TestMenuCapture(unittest.TestCase):
    def test_map_names_and_coordinate_systems(self):
        self.assertEqual(lab.map_arg("factory"), "nazi_zombie_factory")
        self.assertEqual(lab.map_arg("nazi_zombie_prototype"), "nazi_zombie_prototype")
        with self.assertRaises(argparse.ArgumentTypeError):
            lab.map_arg("mp_castle")
        window = xinput.GameWindow(42, "WaW", (3, 58), (1280, 720))
        self.assertEqual(lab.point_in_client(window, 100, 186), (103, 244))
        self.assertEqual(lab.menu_rects.virtual_to_screen(100, 186, window.client_origin), (313, 337))

    def test_queued_state_clears_when_switching_to_enhanced(self):
        self.assertIn('set gauntlet_next_map "nazi_zombie_factory"', lab.frontend_mode(2, queued=True))
        self.assertIn('set gauntlet_pending_transition "1"', lab.frontend_mode(2, queued=True))
        enhanced = lab.frontend_mode(1)
        for command in ('set gauntlet_next_map ""', 'set gauntlet_lobby_status ""',
                        'set gauntlet_pending_transition "0"', 'set waw_game_mode "1"',
                        'set ui_currentNetMap "13"'):
            self.assertIn(command, enhanced)

    def test_station_sequence_checks_bridge_text_and_waits_for_real_close(self):
        tail = logtail.LogTail(None)
        engine = Mock(tail=tail)
        engine.alive.return_value = True
        transport = Mock()

        def send(cmd):
            lab.bridge.validate_command(cmd)
            if cmd == "ping":
                tail.feed("BZT|ACK|ok=1;t=16000\n")
            if cmd.startswith("points "):
                points = cmd.split()[1]
                tail.feed("BZT|ACK|seq=1;ok=1;score=" + points + "\n")
            if cmd == "menu_lab perks_mixed":
                tail.feed("BZ_EVENT|STATION_OPEN|station=perks;menu=bz_station_perks;score=1100\n")
                tail.feed("BZT|ACK|ok=1;ui_bz_score=POINTS: 1100;ui_bz_perk_speed_cola=NEED 3000\n")
            return bridge.BridgeReply(1, cmd, "nonce", tail.events[-1], [], 0.1, 1)

        tail.feed("BZT|ACK|ok=1\n")
        transport.send.side_effect = send
        rig = lab.MenuCapture(engine, Path("/unused"))
        rig.press = Mock(side_effect=lambda _: tail.feed("BZ_EVENT|STATION_CLOSE|menu=bz_station_perks\n"))
        rig.grab = Mock()
        preset = lab.StationFrame("perks_mixed", "perks", 1100, (("perk_speed_cola", "NEED 3000"),))
        with patch.object(lab, "STATION_FRAMES", (preset,)), patch.object(lab.time, "sleep"):
            rig.station_frames(transport)

        self.assertEqual([call.args[0] for call in transport.send.call_args_list],
                         ["invuln 1", "freeze_ai 1", "ping", "points 1100", "menu_lab perks_mixed"])
        rig.grab.assert_called_once_with(
            "perks_mixed", menu="bz_station_perks",
            dvars={"ui_bz_perk_speed_cola": "NEED 3000", "ui_bz_score": "POINTS: 1100"},
        )
        rig.press.assert_called_once_with("Escape")
        self.assertFalse(lab.checked_state({"ui_bz_score": "POINTS: 500"}, {"ui_bz_score": "POINTS: 1100"}))

    def test_companion_row_allows_map_specific_name(self):
        self.assertEqual(lab.checked_state({"row": "Takeo: RIFLE to SMG (5000)"}, {"row": ": RIFLE to "}),
                         {"row": "Takeo: RIFLE to SMG (5000)"})
        self.assertEqual(lab.checked_state({"row": "Takeo: LMG to LMG II (9500)"}, {"row": ": RIFLE to "}), {})

    def test_a_private_prefix_cannot_alias_a_shared_mod_or_main_dir(self):
        with self.assertRaisesRegex(ValueError, "private copy"), lab.private_prefix(session.DEFAULT_PLAYTEST_PREFIX):
            self.fail("Accepted the shared playtest")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = root / "private"
            (session.appdata_for(prefix) / "mods").mkdir(parents=True)
            with lab.private_prefix(prefix) as chosen:
                self.assertEqual(chosen, prefix)
            (session.appdata_for(prefix) / "mods" / lab.build_mod.MOD_NAME).symlink_to(root / "shared")
            with self.assertRaisesRegex(ValueError, "private copy"), lab.private_prefix(prefix):
                self.fail("Accepted a symlinked mod directory")

    def test_stock_clears_fs_game(self):
        args = {"proton": Path("proton"), "steam_game": Path("game"), "map_name": "nazi_zombie_factory"}
        modded = session.launch_command(**args)
        stock = session.launch_command(**args, stock=True)
        self.assertEqual(modded[modded.index("fs_game") + 1], "mods/waw_gauntlet")
        self.assertEqual(stock[stock.index("fs_game") + 1], "")
