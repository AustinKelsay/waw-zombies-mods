"""Offline coverage for the optional add-on. No WaW installation required."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from extras.kino import build, play


class KinoAddon(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.kino = self.root / "map"
        self.release = self.root / "release"
        self.kino.mkdir()
        self.release.mkdir()
        for name in build.KINO_HASHES:
            (self.kino / name).write_text("map dependency " + name)
        (self.release / "mod.ff").write_bytes(b"release")
        with ZipFile(self.release / "waw_gauntlet.iwd", "w") as package:
            package.writestr(build.CALLBACK, "main() {}")
            package.writestr("maps/_bz_version.gsc", 'return "0.25.0";')
        for hashes, root in ((build.KINO_HASHES, self.kino), (build.RELEASE_HASHES, self.release)):
            pins = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in hashes}
            self.enterContext(patch.dict(hashes, pins))

    def test_two_profiles_share_the_release_and_leave_map_in_place(self):
        base = build.install(self.kino, self.release, self.root)
        self.assertEqual(base, self.root / "waw_gauntlet")
        for name in build.RELEASE_HASHES:
            self.assertTrue((base / name).samefile(self.release / name))
        target = base / "kino"
        for name in build.KINO_HASHES:
            self.assertTrue((target / name).samefile(self.kino / name))
        self.assertTrue((target / "localized_kinodertoten.ff").samefile(base / "mod.ff"))
        self.assertTrue((target / "waw_gauntlet.iwd").samefile(base / "waw_gauntlet.iwd"))
        self.assertFalse((target / "zz_kino.iwd").exists())

    def test_add_to_matching_install_once(self):
        base = self.release.rename(self.root / "waw_gauntlet")
        build.install(self.kino, base, self.root)
        self.assertTrue((base / "kino/mod.ff").samefile(self.kino / "mod.ff"))
        with self.assertRaises(FileExistsError):
            build.install(self.kino, base, self.root)

    def test_rejects_other_versions_and_preserves_existing_install(self):
        (self.kino / "mod.ff").write_bytes(b"another map")
        with self.assertRaisesRegex(ValueError, "Unsupported build"):
            build.install(self.kino, self.release, self.root)
        existing = self.root / "waw_gauntlet"
        self.assertFalse(existing.exists())
        existing.mkdir()
        (existing / "mod.ff").write_bytes(b"mine")
        with self.assertRaises(FileExistsError):
            build.install(self.kino, self.release, self.root)
        self.assertEqual((existing / "mod.ff").read_bytes(), b"mine")

    def test_rejects_different_base_build(self):
        (self.release / "mod.ff").write_bytes(b"other version")
        with self.assertRaisesRegex(ValueError, "Unsupported build"):
            build.install(self.kino, self.release, self.root)
        self.assertFalse((self.root / "waw_gauntlet").exists())

    def test_menu_handoff_starts_nested_profile_and_preserves_offline_player(self):
        mods = self.root / "mods"
        mods.mkdir()
        base = build.install(self.kino, self.release, mods)
        active = self.root / "players/profiles/active.txt"
        active.parent.mkdir(parents=True)
        active.write_bytes(b"Player")
        marker = self.root / "__CoDWaW"
        marker.touch()
        calls = []
        loads = []

        def fake_game(command, game, logfile, prefix, show):
            self.assertEqual(active.read_bytes(), b"Player")
            self.assertFalse(marker.exists())
            marker.touch()
            calls.append(command)
            if logfile.parent == base:
                active.write_bytes(b"$$$")
                logfile.write_text("      dvar set bz_kino_request solo\n")
            else:
                self.assertEqual(logfile.parent, base / "kino")
                logfile.write_text("quitting...\n")
            return 0

        with patch.object(play, "launch", fake_game):
            result = play.run(play.Start(), self.root, ["game"], self.root, self.root / "logs", self.root, loads.append)
        self.assertEqual(loads, [play.Start(), play.Start(play.KINO, "enhanced")])
        self.assertEqual(result, 0)
        self.assertEqual(len(calls), 2)
        self.assertIn("mods/waw_gauntlet", calls[0])
        self.assertIn("mods/waw_gauntlet/kino", calls[1])
        self.assertEqual(calls[1][-2:], ["+map", "kinodertoten"])
        self.assertEqual(len(list((self.root / "logs").glob("*/*.log"))), 2)
        self.assertEqual(active.read_bytes(), b"Player")

    def test_incomplete_map_never_offers_the_fifth_option(self):
        mods = self.root / "mods"
        mods.mkdir()
        base = build.install(self.kino, self.release, mods)
        (base / "kino/ugxm_guns.iwd").unlink()
        with patch.object(play, "launch") as launch, self.assertRaises(FileNotFoundError):
            play.run(play.Start(), self.root, ["game"], self.root, self.root / "logs")
        launch.assert_not_called()
