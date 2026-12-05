"""Pure oracles for the single-machine party and dog asset diagnostics."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import diagnose_dog_assets as dogs
import diagnose_party_handoff as party
from waw_harness import host_diagnostics as helpers, session


class TestDogWarnings(unittest.TestCase):
    def test_only_dog_xanim_warnings_are_deduplicated(self):
        log = ('Error: Could not load xanim "zombie_dog_pain_hit_left".\r\n'
               'Error: Could not load xanim "zombie_dog_pain_hit_left".\r\n'
               'Error: Could not load xanim "player_view_dog_knockdown_neck_snap".\n'
               'Error: Could not load xanim "ai_zombie_dog_attack_v1".\n'
               'Error: Could not load xanim "other_dog".\n'
               'Error: Could not load xmodel "zombie_dog_walk".\n')
        self.assertEqual(dogs.dog_xanim_warnings(log), [
            "ai_zombie_dog_attack_v1", "player_view_dog_knockdown_neck_snap", "zombie_dog_pain_hit_left"])


class TestPartyOutcome(unittest.TestCase):
    def test_native_errors_are_not_success(self):
        self.assertEqual(party.outcome(party.MIN_ERROR, "nazi_zombie_asylum", "run_1"), "minimum_players_error")
        self.assertEqual(party.outcome("ERROR: Couldn't find the bsp for this map.", "nazi_zombie_asylum", "run_1"), "missing_bsp")
        self.assertEqual(party.outcome("dvar set bzt_menu main_text\n", "nazi_zombie_asylum", "run_1"), "main_menu")

    def test_lobby_requires_fresh_correct_queue(self):
        log = ('dvar set gauntlet_event GAUNTLET_EVENT|LOBBY_HANDOFF|path=stage_clear;step=next_level_queued;next_map=nazi_zombie_asylum\n'
               'dvar set bzt_menu menu_xboxlive_lobby\n'
               '"gauntlet_next_map" is: "nazi_zombie_asylum^7"\n'
               '"ui_mapname" is: "nazi_zombie_asylum^7"\n'
               '"party_playerCount" is: "1^7"\n'
               '"gauntlet_lobby_status" is: "Cycle 1 Stage 2^7"\n')
        self.assertEqual(party.outcome(log, "nazi_zombie_asylum", "run_1"), "lobby")
        self.assertEqual(party.outcome(log.replace('"ui_mapname" is: "nazi_zombie_asylum', '"ui_mapname" is: "nazi_zombie_prototype'),
                                       "nazi_zombie_asylum", "run_1"), "wrong_lobby")
        self.assertIsNone(party.outcome(log.split('"gauntlet_lobby_status"')[0], "nazi_zombie_asylum", "run_1"))

    def test_fresh_stage_requires_matching_run(self):
        log = 'dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|map=nazi_zombie_asylum;run_id=run_1\n'
        self.assertEqual(party.outcome(log, "nazi_zombie_asylum", "run_1"), "next_stage")
        self.assertIsNone(party.outcome(log, "nazi_zombie_asylum", "run_2"))
        self.assertEqual(party.outcome(log + party.MIN_ERROR, "nazi_zombie_asylum", "run_1"), "next_stage_then_minimum_error")

    def test_timeline_reports_observation_not_engine_clock(self):
        rows = party.marker_rows('unrelated\nServer: nazi_zombie_prototype\n' + party.MIN_ERROR + '\n', 1.23456)
        self.assertEqual(rows, [{"observed_s": 1.235, "line": "Server: nazi_zombie_prototype"},
                                {"observed_s": 1.235, "line": party.MIN_ERROR}])


class TestPrivateDiagnostics(unittest.TestCase):
    def test_refuses_shared_and_steam_paths(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            shared = root / "playtest"
            steam = root / "Steam"
            tools = root / "tools"
            prefix = root / "copy"
            game = root / "game"
            game.mkdir()
            (game / "CoDWaW.exe").touch()
            session.appdata_for(prefix).mkdir(parents=True)
            with patch.object(session, "DEFAULT_PLAYTEST_PREFIX", shared), \
                    patch.object(helpers.build_mod, "DEFAULT_STEAM_ROOT", steam), \
                    patch.object(helpers.build_mod, "DEFAULT_TOOLS_ROOT", tools):
                self.assertEqual(helpers.require_private(prefix, game), (prefix, game))
                for path in (shared, steam / "steamapps/compatdata/10090", tools):
                    with self.assertRaises(ValueError):
                        helpers.require_private(path, game)
                    with self.assertRaises(ValueError):
                        helpers.require_private(prefix, path)

    def test_console_setting_only_changes_private_profile(self):
        with tempfile.TemporaryDirectory() as root:
            prefix = Path(root)
            profile = session.appdata_for(prefix) / "players/profiles/offline/config.cfg"
            profile.parent.mkdir(parents=True)
            profile.write_bytes(b'seta monkeytoy "1"\r\nseta other "2"\r\n')
            helpers.enable_private_console(prefix)
            self.assertEqual(profile.read_bytes(), b'seta monkeytoy "0"\r\nseta other "2"\r\n')


if __name__ == "__main__":
    unittest.main()
