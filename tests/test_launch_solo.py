"""Offline checks for isolated fullscreen launches."""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import launch_solo as solo


class TestSoloLaunch(unittest.TestCase):
    def test_native_modes_and_explicit_secondary(self):
        monitors = [
            dict(name="HDMI-A-1", width=1920, height=1080, refreshRate=59.94),
            dict(name="DP-2", width=2560, height=1440, refreshRate=143.97),
            dict(name="DP-3", disabled=True, refreshRate=240),
        ]
        self.assertEqual(solo.monitor_mode(monitors, None), ("DP-2", "2560x1440", "144 Hz"))
        self.assertEqual(solo.monitor_mode(monitors, "HDMI-A-1"), ("HDMI-A-1", "1920x1080", "60 Hz"))
        with self.assertRaises(ValueError):
            solo.monitor_mode(monitors, "DP-3")

    def test_package_requires_clean_release_and_matching_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = {name: name.encode() for name in solo.FILES}
            artifacts = {k: dict(size=len(v), sha256=hashlib.sha256(v).hexdigest()) for k, v in data.items()}
            manifest = dict(profile="release", mod="waw_gauntlet", audits={"status": "pass"},
                            version="local", artifacts=artifacts)
            for directory in (root, root / "waw_gauntlet"):
                directory.mkdir(exist_ok=True)
                for name, blob in data.items():
                    (directory / name).write_bytes(blob)
                (root / "manifest.json").write_text(json.dumps(manifest))
                self.assertEqual(solo.checked_package(root), ("local", data))
                (directory / "mod.ff").write_bytes(b"broken")
                with self.assertRaises(ValueError):
                    solo.checked_package(root)
                (directory / "mod.ff").write_bytes(data["mod.ff"])
                (root / "manifest.json").write_text(json.dumps(dict(manifest, profile="test")))
                with self.assertRaises(ValueError):
                    solo.checked_package(root)

    def test_linked_prefix_cannot_redirect_staging(self):
        with tempfile.TemporaryDirectory() as tmp:
            dev = Path(tmp)
            root = dev / "native-solo"
            seed = dev / "solo-playtest"
            profiles = seed / "pfx/drive_c" / solo.HOME_PATH / "players/profiles"
            profiles.mkdir(parents=True)
            (profiles / "active.txt").touch()
            (root / "client").mkdir(parents=True)
            (root / "DP-2").symlink_to(seed, target_is_directory=True)
            with patch.multiple(solo, DEV=dev, SOLO=root):
                with self.assertRaisesRegex(ValueError, "linked playtest"):
                    solo.prepare("DP-2", {"mod.ff": b"local"})
            self.assertFalse((profiles.parent.parent / "mods").exists())
