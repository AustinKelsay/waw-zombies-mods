"""Steam installation checks use only disposable prefixes and game fixtures."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from extras.kino import build, steam_sync as sync, updater
from tests import test_kino_addon as fixtures


class SteamSync(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch.object(updater, "game_running", return_value=False))
        fixture = fixtures.KinoAddon()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.game = fixture.root
        (self.game / "CoDWaW.exe").write_bytes('versionNumber="1.7.0.0"'.encode("utf-16le"))
        self.mods = self.root / "compatdata/10090/CoDWaW/mods"
        self.base = self.mods / "waw_gauntlet"
        self.map = self.mods / "kinodertoten_updated"
        self.args = dict(steam_mods=self.mods, game=self.game, release=fixture.release, kino=fixture.kino)

    def inspect(self):
        return sync.inspect_steam(self.mods, self.game)

    def apply(self, **overrides):
        return sync.sync_steam(**(self.args | overrides))

    def legacy(self):
        self.base.mkdir(parents=True)
        with ZipFile(self.base / "waw_gauntlet.iwd", "w") as archive:
            archive.writestr("maps/_bz_version.gsc", 'bz_get_build_version() { return "0.23.0"; }')
        (self.base / "extra").mkdir()
        (self.base / "extra/config").write_bytes(b"custom")

    @unittest.skipIf(os.name == "nt", "Linux Steam libraries")
    def test_linux_defaults_and_library(self):
        steam = self.root / ".local/share/Steam/steamapps"
        steam.mkdir(parents=True)
        lib = self.root / "Steam Library"
        game = lib / "steamapps/common/Call of Duty World at War"
        game.mkdir(parents=True)
        (game / "CoDWaW.exe").touch()
        (steam / "libraryfolders.vdf").write_text(f'"libraryfolders" {{ "1" {{ "path" "{lib}" }} }}')
        self.assertEqual(sync.find_game(), game)
        self.assertEqual(sync.default_mods(), steam / "compatdata/10090/pfx/drive_c/users/steamuser"
                         / "AppData/Local/Activision/CoDWaW/mods")

    def test_check_never_writes_and_reads_legacy(self):
        status = self.inspect()
        self.assertTrue(status["game_ok"])
        self.assertFalse(status["installed"] or status["ready"])
        self.assertTrue(status["action"])
        self.assertEqual(list(self.root.iterdir()), [])
        self.legacy()
        before = set(self.root.rglob("*"))
        self.assertEqual(self.inspect()["version"], "0.23.0")
        self.assertFalse(self.inspect()["lan_ok"])
        self.assertEqual(set(self.root.rglob("*")), before)
        (self.base / "waw_gauntlet.iwd").write_bytes(b"broken")
        self.assertIsNone(self.inspect()["version"])

    def test_cli_check_and_explicit_opt_in(self):
        out = StringIO()
        with redirect_stdout(out):
            sync.main(["--check", "--steam-mods", str(self.mods), "--game", str(self.game)])
        self.assertEqual(json.loads(out.getvalue()), self.inspect())
        self.assertFalse(self.mods.parent.exists())
        with patch("sys.stderr", StringIO()), self.assertRaises(SystemExit):
            sync.main(["--app", "--steam-mods", str(self.mods)])
        self.assertFalse(self.mods.parent.exists())

    def test_first_install_and_repeated_sync(self):
        self.assertIsNone(self.apply())
        self.assertTrue(self.inspect()["ready"])
        backup = self.apply()
        build.verify_lan(backup, self.game)
        self.assertTrue(self.inspect()["ready"])

    def test_cli_uses_selected_manifest_version(self):
        release = self.args["release"]
        fixtures.write_release(release, version="1.2.3")
        args = ["--steam-mods", str(self.mods), "--game", str(self.game), "--release", str(release)]
        with redirect_stdout(StringIO()) as out:
            sync.main(["--apply", *args, "--kino", str(self.args["kino"])])
        self.assertIn("Installed v1.2.3", out.getvalue())
        with redirect_stdout(StringIO()) as out:
            sync.main(["--check", *args])
        self.assertTrue(json.loads(out.getvalue())["ready"])

    def test_staged_map_can_fall_back_to_copies(self):
        with patch.object(os, "link", side_effect=OSError("unsupported")):
            self.apply()
        self.assertTrue(self.inspect()["ready"])
        self.assertFalse((self.base / "kino/kinodertoten.ff").is_symlink())

    def test_wrong_version_and_game_start_during_sync(self):
        identity = build.read_identity(self.args["release"])
        identity["version"] = "0.23.0"
        path = self.args["release"].parent / build.IDENTITY
        path.write_text(json.dumps(identity))
        with self.assertRaises(ValueError):
            self.apply()
        self.assertFalse(self.mods.parent.exists())
        path.unlink()
        self.legacy()
        checks = iter((False, True))

        def running():
            self.assertFalse(self.map.exists())
            self.assertEqual((self.base / "extra/config").read_bytes(), b"custom")
            return next(checks)

        with patch.object(updater, "game_running", side_effect=running), self.assertRaisesRegex(RuntimeError, "Close WaW"):
            self.apply()
        self.assertEqual(set(self.mods.iterdir()), {self.base})
        self.assertEqual(self.inspect()["version"], "0.23.0")

    def test_map_dependency_cannot_disappear_in_swap(self):
        self.legacy()
        shutil.copytree(self.args["kino"], self.map)
        file = self.map / "mod.ff"
        file.rename(self.base / "mod.ff")
        file.symlink_to(self.base / "mod.ff")
        self.assertFalse(self.inspect()["kino_ok"])
        with self.assertRaises(ValueError):
            self.apply()
        self.assertTrue(file.is_file())

    def test_apply_backup_and_independent_files(self):
        self.legacy()
        for name in ("players", "sessions"):
            (self.mods.parent / name).mkdir()
            (self.mods.parent / name / "keep").write_bytes(b"keep")
        backup = self.apply()
        self.assertEqual(backup.parent, self.mods.parent / "backups")
        self.assertRegex(backup.name, r"^waw_gauntlet-\d{8}-\d{6}")
        self.assertEqual((backup / "extra/config").read_bytes(), b"custom")
        self.assertEqual(set(self.mods.iterdir()), {self.map, self.base})
        for name in ("players", "sessions"):
            self.assertEqual((self.mods.parent / name / "keep").read_bytes(), b"keep")
        shutil.rmtree(self.args["release"])
        shutil.rmtree(self.args["kino"])
        status = self.inspect()
        self.assertEqual(status["version"], build.VERSION)
        self.assertTrue(status["ready"] and status["kino_ok"] and status["lan_ok"])
        (self.base / "kino" / build.LAN_FONT).unlink()
        self.assertFalse(self.inspect()["ready"])

    def test_existing_map_and_cli_overrides(self):
        shutil.copytree(self.args["kino"], self.map)
        original = (self.map / "mod.ff").stat()
        self.legacy()
        out = StringIO()
        with redirect_stdout(out):
            sync.main(["--apply", "--steam-mods", str(self.mods), "--game", str(self.game),
                       "--release", str(self.args["release"]), "--backup-root", str(self.root / "archive")])
        backup, = (self.root / "archive").iterdir()
        self.assertIn(str(backup), out.getvalue())
        self.assertTrue(self.inspect()["ready"])
        self.assertEqual((self.map / "mod.ff").stat().st_ino, original.st_ino)

    def test_bad_destination_map_preserved(self):
        self.map.mkdir(parents=True)
        file = self.map / "mod.ff"
        file.write_bytes(b"unknown")
        with self.assertRaises((OSError, ValueError)):
            self.apply()
        self.assertFalse(self.base.exists())
        self.assertEqual(file.read_bytes(), b"unknown")

    def test_bad_inputs_and_game_refused_before_writes(self):
        for path in (self.game / "CoDWaW.exe", self.game / "main/localized_english_iw00.iwd",
                     self.args["release"] / "mod.ff", self.args["kino"] / "mod.ff"):
            old = path.read_bytes()
            path.unlink()
            with self.subTest(path=path), self.assertRaises((OSError, ValueError)):
                self.apply()
            self.assertFalse(self.mods.parent.exists())
            path.write_bytes(old)
        (self.game / "CoDWaW.exe").write_bytes(b"1.6")
        self.assertFalse(self.inspect()["game_ok"])
        with self.assertRaises(ValueError):
            self.apply()

    def test_running_and_contention(self):
        with patch.object(updater, "game_running", return_value=True), patch.object(build, "verify") as verify:
            with self.assertRaises(RuntimeError):
                self.apply()
            verify.assert_not_called()
        self.assertFalse(self.mods.parent.exists())
        self.mods.parent.mkdir(parents=True)
        with sync.steam_lock(self.mods.parent), self.assertRaises((OSError, RuntimeError)):
            self.apply()
        self.assertFalse(self.base.exists())

    def test_protected_paths(self):
        self.legacy()
        for root in (self.mods, self.mods / "backups", self.game / "archive",
                     self.root / "Players/data", self.root / "sessions"):
            with self.subTest(root=root), self.assertRaises(ValueError):
                self.apply(backup_root=root)
        for dest in (self.game / "mods", self.root / "players/mods", self.root / "sessions"):
            with self.assertRaises(ValueError):
                self.apply(steam_mods=dest)
        self.assertFalse((self.game / "mods").exists())
        self.assertFalse(self.map.exists())
        with self.assertRaises(ValueError):
            updater.plain(self.mods)

    def test_linked_targets_refused(self):
        self.mods.mkdir(parents=True)
        for dest in (self.map, self.base, self.mods.parent / "backups"):
            dest.symlink_to(self.game, target_is_directory=True)
            with self.assertRaises(ValueError):
                self.apply()
            dest.unlink()

    def test_backup_corruption_prevents_swap(self):
        self.legacy()
        copy = shutil.copytree

        def corrupt(src, dst, *args, **kwargs):
            result = copy(src, dst, *args, **kwargs)
            if Path(src) == self.base:
                (Path(dst) / "extra/config").write_bytes(b"wrong")
            return result

        with patch.object(shutil, "copytree", corrupt), self.assertRaises(ValueError):
            self.apply()
        self.assertEqual((self.base / "extra/config").read_bytes(), b"custom")
        self.assertFalse(self.map.exists())

    def test_staged_verification_and_swap_failure_restore(self):
        self.legacy()
        with patch.object(build, "verify_lan", side_effect=ValueError), self.assertRaises(ValueError):
            self.apply()
        self.assertFalse(self.map.exists())
        replace = os.replace

        def fail(src, dest):
            if dest == self.base and src.name == "waw_gauntlet":
                raise OSError("simulated swap failure")
            replace(src, dest)

        with patch.object(os, "replace", fail), self.assertRaisesRegex(OSError, "simulated"):
            self.apply()
        self.assertEqual(set(self.mods.iterdir()), {self.base})
        self.assertEqual((self.base / "extra/config").read_bytes(), b"custom")
        self.assertTrue(list((self.mods.parent / "backups").glob("*/extra/config")))
