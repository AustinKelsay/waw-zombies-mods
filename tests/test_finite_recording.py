"""Game capture stays on the leased screen with a private audio device."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from waw_harness import finite_recording as rec
from waw_harness.input import GameWindow


class RecordingTests(unittest.TestCase):
    @patch.object(rec.shutil, "which", return_value="pactl")
    @patch.object(rec.subprocess, "run")
    def test_both_wine_backends_routed_and_restored_even_on_failure(self, run, which):
        run.return_value = Mock(returncode=0, stdout="123\n")
        with patch.dict(os.environ, {"PULSE_SINK": "original", "PIPEWIRE_NODE": "previous"}):
            with self.assertRaises(InterruptedError):
                with rec.game_audio() as mon:
                    self.assertTrue(mon.startswith("waw_finite_"))
                    for key in ("PULSE_SINK", "PIPEWIRE_NODE"):
                        self.assertEqual(mon, os.environ[key] + ".monitor")
                    raise InterruptedError
            self.assertEqual(os.environ["PULSE_SINK"], "original")
            self.assertEqual(os.environ["PIPEWIRE_NODE"], "previous")
        self.assertEqual(run.call_args.args[0], ["pactl", "unload-module", "123"])

    @patch.object(rec.shutil, "which", return_value=None)
    def test_no_default_microphone_fallback(self, which):
        with rec.game_audio() as mon:
            self.assertIsNone(mon)

    @patch.object(rec.subprocess, "Popen")
    def test_unexpected_display_and_geometry_rejected(self, popen):
        for name, size in (("remote:1", (1280, 720)), (":125", (1600, 900))):
            with self.assertRaises(RuntimeError):
                with rec.record(name, GameWindow(1, "WaW", (3, 58), size), Path(".")):
                    self.fail()
        popen.assert_not_called()

    @patch.object(rec.time, "sleep")
    @patch.object(rec.subprocess, "run")
    @patch.object(rec.subprocess, "Popen")
    def test_recorder_finalized_even_on_wipe(self, popen, remux, sleep):
        proc = popen.return_value
        proc.poll.return_value = None
        proc.returncode = 0
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            win = GameWindow(1, "WaW", (3, 58), (1280, 720))
            with self.assertRaises(InterruptedError):
                with rec.record(":125", win, out, "waw_finite_1.monitor"):
                    (out / "gameplay.mkv").touch()
                    raise InterruptedError
            cmd = popen.call_args.args[0]
            self.assertIn(":125+3,58", cmd)
            self.assertIn("waw_finite_1.monitor", cmd)
            self.assertIn("1280x720", cmd)
            proc.communicate.assert_called_once_with(b"q\n", timeout=15)
            self.assertEqual(remux.call_args.args[0][-1], str(out / "gameplay.mp4"))
