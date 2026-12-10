"""Open Station panel guard on OCR readings (#289 takes 10, 11, 13).

The panel is read from the rendered header and close text. A wall-buy prompt is never a panel (the
two are exclusive on screen), so a bright wall cannot veto a real Kar98k prompt. Escape needs the panel
confirmed on consecutive fresh frames.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_ocr as ocr  # noqa: E402
from waw_harness import playerbot_panel as panel  # noqa: E402


class UseVetoTests(unittest.TestCase):
    def test_an_open_panel_vetoes_use(self):
        self.assertEqual(panel.use_veto(panel_open=True, station_prompt=None), "panel_open")

    def test_a_station_prompt_vetoes_use(self):
        self.assertEqual(panel.use_veto(panel_open=False, station_prompt="station:perk"), "station_prompt")

    def test_an_unknown_panel_or_prompt_does_not_veto(self):
        self.assertIsNone(panel.use_veto(panel_open=None, station_prompt=None))
        self.assertIsNone(panel.use_veto(panel_open=False, station_prompt="none"))


class PanelStateTests(unittest.TestCase):
    def test_a_wall_buy_prompt_is_never_a_panel_even_if_the_header_reads(self):
        with_header = {"read": True}
        from unittest import mock
        with mock.patch.object(ocr, "station_panel_open", side_effect=AssertionError("no OCR needed")):
            self.assertIs(panel.panel_state(object(), "kar98k:gun"), False)
        del with_header

    def test_other_frames_read_the_panel_through_ocr(self):
        from unittest import mock
        with mock.patch.object(ocr, "station_panel_open", return_value=True):
            self.assertIs(panel.panel_state(object(), "none"), True)
            self.assertIs(panel.panel_state(object(), None), True)


class PanelGuardTests(unittest.TestCase):
    def test_one_open_reading_is_not_enough_for_an_escape(self):
        guard = panel.PanelGuard()
        self.assertEqual(guard.observe(True, at=1.0), "confirming")

    def test_two_consecutive_open_readings_escape_once(self):
        guard = panel.PanelGuard()
        self.assertEqual(guard.observe(True, at=1.0), "confirming")
        self.assertEqual(guard.observe(True, at=1.1), "escape")
        self.assertEqual(guard.escapes, 1)

    def test_an_unknown_frame_breaks_the_run_and_is_never_closed(self):
        guard = panel.PanelGuard()
        guard.observe(True, at=1.0)
        self.assertEqual(guard.observe(None, at=1.1), "unknown")
        self.assertEqual(guard.observe(True, at=1.2), "confirming")

    def test_a_closed_reading_after_an_escape_is_logged_as_closed(self):
        guard = panel.PanelGuard()
        guard.observe(True, at=1.0)
        guard.observe(True, at=1.1)
        self.assertEqual(guard.observe(False, at=1.2), "clear")
        self.assertEqual(guard.evidence[-1]["event"], "panel_closed")

    def test_escapes_are_bounded_then_the_take_holds(self):
        guard = panel.PanelGuard()
        verdicts = []
        for i in range(2 * (panel.MAX_ESCAPES + 1)):
            verdicts.append(guard.observe(True, at=float(i)))
        self.assertEqual(verdicts.count("escape"), panel.MAX_ESCAPES)
        self.assertEqual(verdicts[-1], "exhausted")

    def test_the_bridge_ack_run_asks_for_a_frame_check(self):
        guard = panel.PanelGuard()
        self.assertFalse(guard.note_ack(False))
        self.assertFalse(guard.note_ack(False))
        self.assertTrue(guard.note_ack(False))
        self.assertFalse(guard.note_ack(True))


if __name__ == "__main__":
    unittest.main()
