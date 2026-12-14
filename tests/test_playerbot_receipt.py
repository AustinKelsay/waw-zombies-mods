"""Rendered purchase checks for the 720p Nacht diagnostic."""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests" / "scenarios"))

import station_receipt_prototype as receipt  # noqa: E402
from waw_harness import playerbot_ocr as ocr, playerbot_receipt as shop  # noqa: E402
from waw_harness.playerbot import VisibleFrame  # noqa: E402


def panel(*, cursor=False, gold=False, change=None):
    w, h = ocr.CLIENT_SIZE
    pixels = bytearray(w * h * 3)

    def mark(x, y, color):
        i = (y * w + x) * 3
        pixels[i:i + 3] = bytes(color)

    for band in (ocr.BANDS["title"], ocr.BANDS["close"], shop.NAME, shop.ACTION, shop.POINTS):
        mark(*band[:2], (210, 220, 230))
        if band == change:
            mark(band[0] + 2, band[1], (210, 220, 230))
    if cursor:
        for i in range(18):
            mark(370 + i, 496 + i, (240, 198, 92))
            mark(370, 496 + i, (240, 198, 92))
    if gold:
        for x in range(216, 518):
            mark(x, 519, (180, 120, 80))
    return ocr.Picture(w, h, 3, bytes(pixels))


class ReceiptTests(unittest.TestCase):
    def test_read_offers_with_one_bad_letter_and_exact_numbers(self):
        for name in ("Lightweight", "Lichtweight", "Lightwelght"):
            with self.subTest(name=name):
                self.assertEqual(shop.parse_offer(name, "NEED 2500", "POINTS: 2499"), shop.Offer(2499, "need", 2500))
                self.assertEqual(shop.parse_offer(name, "BUY 2500", "POINTS: 2500"), shop.Offer(2500, "buy", 2500))
                self.assertEqual(shop.parse_offer(name, "OWNED", "POINTS: 3300"), shop.Offer(3300, "owned", None))

    def test_wrong_or_ambiguous_row_and_conflicting_numbers_abstain(self):
        for name in ("Juggernog", "Lightweight I", "Lightweight2", "Lxghtweighz", ""):
            self.assertIsNone(shop.parse_offer(name, "BUY 2500", "POINTS: 5800"))
        for action, points in (("BUY 2500", "POINTS: 2499"), ("NEED 2500", "POINTS: 2500"),
                               ("BUY 0", "POINTS: 5000"), ("BUY 25O0", "POINTS: 5800"),
                               ("BUY 2500", "POINTS: 5 800"), ("BUY 2500", "POINTS: 58O0"),
                               ("NEED 2500 BUY 5000", "POINTS: 2499"), ("OWNED 2500", "POINTS: 3300")):
            with self.subTest(action=action, points=points):
                self.assertIsNone(shop.parse_offer("Lightweight", action, points))

    def test_wrong_panel_and_unreadable_frames_never_use_the_row(self):
        with patch.object(ocr, "read_station_panel", return_value="bz_station_class"), patch.object(shop, "_text") as read:
            self.assertIsNone(shop.read_offer(panel()))
            self.assertEqual(shop.read_message(panel()), "")
            read.assert_not_called()
        with patch.object(ocr, "read_station_panel", return_value="bz_station_perks"), \
                patch.object(ocr, "read_words", side_effect=ocr.OcrUnavailable("timeout")):
            self.assertIsNone(shop.read_offer(panel()))
        self.assertFalse(shop.unchanged_panel(None, panel()))

    def test_row_must_keep_focus_price_and_cursor_until_button_down(self):
        before = panel()
        hovered = panel(cursor=True, gold=True)
        ready = shop.Offer(5800, "buy", 2500)
        self.assertTrue(shop.can_click(before, hovered, hovered, ready))
        self.assertFalse(shop.can_click(hovered, hovered, hovered, ready))  # static detail
        self.assertFalse(shop.can_click(before, hovered, panel(gold=True), ready))
        self.assertFalse(shop.can_click(before, hovered, panel(cursor=True), ready))
        self.assertFalse(shop.can_click(before, hovered, hovered, shop.Offer(3300, "owned", None)))
        self.assertFalse(shop.can_click(before, hovered, hovered, shop.Offer(2499, "buy", 2500)))
        for band in (ocr.BANDS["title"], ocr.BANDS["close"], shop.NAME, shop.ACTION, shop.POINTS):
            with self.subTest(band=band):
                changed = panel(cursor=True, gold=True, change=band)
                self.assertFalse(shop.can_click(before, hovered, changed, ready))

    def test_only_the_shortfall_check_accepts_a_dim_row_with_an_arrow(self):
        dim = panel(cursor=True)
        self.assertTrue(shop.can_click(panel(), dim, dim, shop.Offer(2499, "need", 2500)))
        self.assertFalse(shop.can_click(panel(), dim, dim, shop.Offer(5800, "buy", 2500)))
        self.assertFalse(shop.can_click(panel(), dim, dim, shop.Offer(2499, "owned", None)))

    def test_only_name_may_pulse_without_its_shape_changing(self):
        bright = panel(cursor=True)
        for box in (shop.NAME, shop.ACTION, shop.POINTS):
            pixels = bytearray(bright.pixels)
            offset = (box[1] * bright.width + box[0]) * 3
            pixels[offset:offset + 3] = bytes((174, 173, 172))
            dim = ocr.Picture(bright.width, bright.height, 3, bytes(pixels))
            self.assertEqual(shop.unchanged_panel(bright, dim), box == shop.NAME)

    def test_station_description_cannot_set_the_fading_name_brightness(self):
        # On the 720p menu the description begins at y=493. Its first
        # pixels can be brighter than the entire dimmed Lightweight name.
        def pulse(intensity, shift=0):
            source = panel(cursor=True)
            pixels = bytearray(source.pixels)
            for y, x, value in ((473, 252, intensity), (484, 283 + shift, intensity),
                                (493, 310, (201, 192, 172))):
                i = (source.width * y + x) * 3
                pixels[i:i + 3] = bytes(value)
            return ocr.Picture(source.width, source.height, 3, bytes(pixels))

        bright, dim = pulse((239, 231, 215)), pulse((163, 155, 141))
        self.assertTrue(shop.unchanged_panel(bright, dim))
        self.assertTrue(shop.unchanged_panel(dim, bright))
        self.assertFalse(shop.unchanged_panel(bright, pulse((163, 155, 141), shift=1)))


class InputTests(unittest.TestCase):
    def setUp(self):
        self.ctx = MagicMock()
        self.ctx.window.client_origin = (3, 58)
        self.ctx.session.owns_prefix = True
        self.ctx.require.side_effect = lambda label, ok, detail="": self.assertTrue(ok, label)
        self.ctx.fail.side_effect = self.fail
        hovering = panel(cursor=True, gold=True)
        self.frame = VisibleFrame(10.0, 1280, 720, hovering.pixels, 3)
        self.enterContext(patch.object(receipt.time, "sleep"))
        self.clock = self.enterContext(patch.object(receipt.time, "monotonic", return_value=10.1))
        self.enterContext(patch.object(receipt, "live", return_value=self.frame))
        self.enterContext(patch.object(receipt, "verify_offer", return_value=hovering))

    def test_lost_focus_and_expired_captures_stop_before_press(self):
        for focus, now, error in ((False, 10.1, "click_focus"), (True, 10.6, "click_fresh")):
            self.ctx.input.is_focused.return_value = focus
            self.clock.return_value = now
            with self.assertRaisesRegex(AssertionError, error):
                receipt.try_offer(self.ctx, panel(), receipt.FUNDED)
            self.ctx.input.hold_button.assert_not_called()

    def test_slow_receipt_does_not_repeat_the_click(self):
        with patch.object(shop, "read_message", return_value=""), \
                patch.object(shop, "read_offer", side_effect=[receipt.FUNDED, None, receipt.PAID]):
            self.assertIs(receipt.try_offer(self.ctx, panel(), receipt.FUNDED), self.frame)
        self.ctx.input.hold_button.assert_called_once_with(1)


if __name__ == "__main__":
    unittest.main()
