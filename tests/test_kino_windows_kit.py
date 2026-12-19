import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from extras.kino import build, package_windows as kit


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
        for name in (*build.RELEASE_HASHES, "ugx_mod.iwd"):
            (self.root / name).write_bytes(b"test")
        with self.assertRaises(ValueError):
            kit.package(self.runtime, self.output, self.root)
        with patch.dict(build.RELEASE_HASHES, dict.fromkeys(build.RELEASE_HASHES, hashlib.sha256(b"test").hexdigest())):
            kit.package(self.runtime, self.output, self.root)
        with ZipFile(self.output) as archive:
            self.assertEqual({n for n in archive.namelist() if n.startswith("waw_gauntlet/")},
                             {"waw_gauntlet/waw_gauntlet.iwd", "waw_gauntlet/mod.ff"})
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
        for key in ("path", "1"):
            (steam / "steamapps/libraryfolders.vdf").write_text(f'"{key}"\t"{library}"')
            self.assertEqual(build.find_game([steam]), path)
        self.assertEqual(build.find_game([library]), path)
        self.assertEqual(build.library_paths(r'"path" "D:\\Game Files\\Steam"'), [Path(r"D:\Game Files\Steam")])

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
