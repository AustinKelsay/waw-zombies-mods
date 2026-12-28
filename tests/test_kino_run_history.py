import json
from pathlib import Path
import tempfile
import unittest

from extras.kino import play

START = """      dvar set gauntlet_roguelite 1
      dvar set bz_event BZ_EVENT|BZ_INIT|map=nazi_zombie_factory
      dvar set gauntlet_event GAUNTLET_EVENT|SESSION_MODE|players=2
      dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|stage=1;map=nazi_zombie_factory;run_id=run_100;roguelite=0
      dvar set bz_event BZ_EVENT|ROUND_START|round=5;epoch=10-99
      dvar set bz_event BZ_EVENT|VARIANT|id=elite_brute;event=death
      dvar set bz_event BZ_EVENT|VARIANT|id=elite_brute;event=reward
      dvar set gauntlet_event GAUNTLET_EVENT|BOUNTY_COMPLETE|player=Private
      dvar set gauntlet_event GAUNTLET_EVENT|STAGE_CLEAR|stage=1;completed_round=5
"""
END = """      dvar set bz_event BZ_EVENT|BZ_INIT|map=kinodertoten
      dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|stage=2;map=kinodertoten;run_id=run_100;roguelite=0
      dvar set bz_event BZ_EVENT|ROUND_START|round=6;epoch=30-88
      dvar set bz_event BZ_EVENT|PLAYER_DOWNED|player=Private
      dvar set gauntlet_event GAUNTLET_EVENT|RUN_WIPE|final_round=7
"""


class History(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "sessions/20261220-122200-example"
        self.folder.mkdir(parents=True)

    def test_merge_packages_and_count_once(self):
        (self.folder / "001.log").write_text(START)
        (self.folder / "002.log").write_text(END)
        cards = play.read_history(self.root, [])
        self.assertEqual(len(cards), 1)
        card = cards[0]
        self.assertEqual((card["mode"], card["round"], card["clears"], card["players"]), ("Gauntlet", 7, 1, 2))
        self.assertEqual((card["elites"], card["downs"], card["bounties"]), (1, 1, 1))
        self.assertEqual(card["maps"], {"nazi_zombie_factory": 5, "kinodertoten": 7})
        self.assertTrue(card["wipe"])
        self.assertNotIn("Private", json.dumps(cards))

    def test_steam_retains_only_summary_after_log_replaced(self):
        log = self.root / "console.log"
        log.write_text("WAW1-secret\n" + START)
        self.assertEqual(play.read_history(self.root, [log, log])[0]["round"], 5)
        log.write_text(START + END)
        self.assertEqual(len(play.read_history(self.root, [log])), 1)
        log.write_text(START.replace("10-99", "10-100").replace("roguelite=0", "roguelite=1"))
        cards = play.read_history(self.root, [log])
        self.assertEqual({c["mode"] for c in cards}, {"Gauntlet", "Roguelite"})
        log.unlink()
        self.assertEqual(len(play.read_history(self.root, [log])), 2)
        self.assertNotIn("secret", (self.root / "run-history.json").read_text())

    def test_refresh_during_kino_then_archive_keeps_one_run(self):
        (self.folder / "001-nazi_zombie_factory.log").write_text(START)
        live = self.root / "console.log"
        live.write_text(END)
        play.read_history(self.root, [live])
        live.rename(self.folder / "002-kinodertoten.log")
        for _ in range(2):
            cards = play.read_history(self.root, [live])
            self.assertEqual([row["id"] for row in cards], ["10-99"])
            self.assertEqual((cards[0]["clears"], cards[0]["downs"]), (1, 1))

    def test_previous_package_log_is_not_part_of_current_route(self):
        (self.folder / "001-nazi_zombie_factory.log").write_text(START)
        (self.folder / "001-previous.log").write_text(START.replace("10-99", "10-22"))
        (self.folder / "002-kinodertoten.log").write_text(END)
        cards = {row["id"]: row for row in play.read_history(self.root, [])}
        self.assertEqual(cards["10-99"]["round"], 7)
        self.assertEqual(cards["10-22"]["round"], 5)

    def test_stale_copy_at_same_round_cannot_erase_a_wipe_or_down(self):
        log = self.root / "console.log"
        full = START + END.replace("final_round=7", "final_round=6")
        log.write_text(full)
        saved = play.read_history(self.root, [log])
        log.write_text(full.split("      dvar set bz_event BZ_EVENT|PLAYER_DOWNED")[0])
        self.assertEqual(play.read_history(self.root, [log]), saved)

    def test_ignore_menu_and_incomplete_lines(self):
        (self.folder / "001.log").write_text("      dvar set bz_event BZ_EVENT|BZ_INIT|map=kinodertoten\n"
            "      dvar set bz_event BZ_EVENT|ROUND_START|round=bad;epoch=8-6\n")
        self.assertEqual(play.read_history(self.root, []), [])
