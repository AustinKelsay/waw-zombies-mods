import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from extras.kino import build, package_windows as kit, play
from tests.test_kino_addon import write_release


class WindowsKit(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runtime = self.root / "embed.zip"
        self.output = self.root / "kit.zip"
        with ZipFile(self.runtime, "w") as archive:
            archive.writestr("python.exe", b"fake")
            archive.writestr("python311._pth", b".")
        self.enterContext(patch.object(kit, "DIGEST", hashlib.sha256(self.runtime.read_bytes()).hexdigest()))

    def test_layout_and_crlf(self):
        kit.package(self.runtime, self.output)
        with ZipFile(self.output) as archive:
            self.assertEqual(archive.read("runtime/python311._pth"), b"python311.zip\r\n.\r\n..\r\n")
            self.assertIn("runtime/python.exe", archive.namelist())
            self.assertIn("coop.py", archive.namelist())
            self.assertFalse(any(n.endswith((".iwd", ".ff")) for n in archive.namelist()))
            for stem in ("Host Kino Co-op", "Join Kino Co-op", "Play WaW Zombies (Solo)", "Setup Kino", "play"):
                content = archive.read(stem + ".cmd")
                self.assertIn(b"\r\n", content)
                self.assertNotIn(b"\n", content.replace(b"\r\n", b""))
                self.assertEqual(content, (kit.HERE / (stem + ".cmd")).read_bytes())

    def test_only_pinned_release_members_and_runtime(self):
        release = self.root / "release"
        release.mkdir()
        (release / "ugx_mod.iwd").write_bytes(b"third party")
        write_release(release, "abcdef1-dirty")
        with self.assertRaisesRegex(ValueError, "Dirty"):
            kit.package(self.runtime, self.output, release)
        kit.package(self.runtime, self.output, release, allow_dirty=True)
        manifest = write_release(release)
        kit.package(self.runtime, self.output, release)
        with ZipFile(self.output) as archive:
            self.assertEqual({n for n in archive.namelist() if n.startswith("waw_gauntlet/")},
                             {"waw_gauntlet/waw_gauntlet.iwd", "waw_gauntlet/mod.ff"})
            self.assertEqual(json.loads(archive.read(build.IDENTITY)), build.release_identity(manifest))
            archive.extractall(self.root / "unpacked")
        installed = self.root / "unpacked/waw_gauntlet"
        identity = build.read_identity(installed)
        build.verify_release(installed, identity)
        for name in build.RELEASE_FILES:
            member = installed / name
            original = member.read_bytes()
            member.write_bytes(original + b"changed")
            with self.assertRaises(ValueError):
                build.verify_release(installed, identity)
            member.write_bytes(original)
        for changes in ({"version": "0.24.0"}, {"sha256": {}}, {"build": "0.25.0-ffffff1"}):
            with self.assertRaises(ValueError):
                build.verify_release(installed, identity | changes)
        self.runtime.write_bytes(b"bogus")
        with self.assertRaises(ValueError):
            kit.package(self.runtime, self.output)

    def test_steam_libraries(self):
        steam = self.root / "Steam"
        (steam / "steamapps").mkdir(parents=True)
        library = self.root / "Games and Apps"
        path = library / "steamapps/common/Call of Duty World at War"
        path.mkdir(parents=True)
        (path / "CoDWaW.exe").touch()
        self.assertIsNone(build.find_game([steam]))
        vdf = ('"LibraryFolders" { "0" { "path" "' + str(library) + '" '
               '"apps" { "10090" "12345" "path" "/wrong" } } "1" { "path" "relative" } '
               '"2" "/wrong" "path" "/wrong" } "path" "/wrong"')
        self.assertEqual(build.library_paths(vdf), [library])
        (steam / "steamapps/libraryfolders.vdf").write_text(vdf)
        self.assertEqual(build.find_game([steam]), path)
        self.assertEqual(build.find_game([library]), path)
        self.assertEqual(build.library_paths(r'"libraryfolders" { "1" { "path" "D:\\Game Files\\Steam" } }'),
                         [Path(r"D:\Game Files\Steam")])

    def test_windows_lock_releases_on_failure_and_rejects_contention(self):
        from unittest.mock import MagicMock, call
        lock = MagicMock(LK_NBLCK=2, LK_UNLCK=0)
        with patch.dict("sys.modules", msvcrt=lock):
            with self.assertRaisesRegex(ValueError, "exit"):
                with play.windows_session(self.root):
                    raise ValueError("exit")
            fd = lock.locking.call_args.args[0]
            self.assertEqual(lock.locking.call_args_list, [call(fd, 2, 1), call(fd, 0, 1)])
            lock.locking.side_effect = OSError()
            with self.assertRaisesRegex(RuntimeError, "already running"), play.windows_session(self.root):
                self.fail("second launcher acquired lock")

    def test_lan_setup_keeps_the_menu_and_font_local(self):
        from tests.test_kino_addon import KinoAddon
        fixture = KinoAddon()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        mods = self.root / "mods"
        mods.mkdir()
        with self.assertRaisesRegex(FileNotFoundError, "kinodertoten_updated"):
            build.setup(mods, self.root, self.root)
        kino = fixture.kino.rename(mods / "kinodertoten_updated")
        fixture.release.rename(self.root / "waw_gauntlet")
        (fixture.root / "manifest.json").rename(self.root / "manifest.json")
        (self.root / "main").mkdir()
        with ZipFile(self.root / "main/localized_english_iw00.iwd", "w") as game:
            game.writestr(build.FONT, b"stock")
        base = build.setup(mods, self.root, self.root)
        self.assertTrue((base / "kino/mod.ff").samefile(base / "mod.ff"))
        self.assertTrue((base / "kino/localized_kinodertoten.ff").samefile(kino / "mod.ff"))
        self.assertEqual(build.setup(mods, self.root, self.root), base)
        with ZipFile(base / "kino" / build.LAN_FONT, "w") as bad:
            bad.writestr(build.FONT, b"bogus")
        with self.assertRaises(ValueError):
            build.setup(mods, self.root, self.root)
