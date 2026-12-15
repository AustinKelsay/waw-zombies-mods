"""OCR readers for the rendered Player Bot UI: geometry, text classification and fail-closed reads (#289).

The golden-corpus acceptance gate lives in tests/test_playerbot_ocr_corpus.py. These tests pin the
rules the readers apply to OCR words and to frames, with worked examples rather than the readers' own
formulas.
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_ocr as ocr  # noqa: E402


def frame(width=1280, height=720, channels=3, fill=0):
    return SimpleNamespace(t_mono=1.0, width=width, height=height, channels=channels,
                           pixels=bytes([fill]) * (width * height * channels))


def words(*texts, conf=90):
    return [(t, conf) for t in texts]


class GeometryTests(unittest.TestCase):
    def test_bands_are_inside_the_client_frame_and_nonempty(self):
        for name, (x0, y0, x1, y1) in ocr.BANDS.items():
            self.assertTrue(0 <= x0 < x1 <= 1280 and 0 <= y0 < y1 <= 720, name)

    def test_crop_returns_the_band_size_and_the_band_pixels(self):
        f = frame()
        pixels = bytearray(f.pixels)
        x0, y0, x1, y1 = ocr.BANDS["prompt"]
        # mark the band's first sample so the crop must start exactly at its origin
        i = (y0 * 1280 + x0) * 3
        pixels[i:i + 3] = bytes([9, 8, 7])
        f = SimpleNamespace(t_mono=1.0, width=1280, height=720, channels=3, pixels=bytes(pixels))
        picture = ocr.crop(f, ocr.BANDS["prompt"])
        self.assertEqual((picture.width, picture.height), (x1 - x0, y1 - y0))
        self.assertEqual(picture.rows()[0][:3], bytes([9, 8, 7]))

    def test_a_frame_that_is_not_the_client_size_is_unreadable_not_guessed(self):
        self.assertIsNone(ocr.crop(frame(width=1024, height=576), ocr.BANDS["prompt"]))
        self.assertIsNone(ocr.crop(None, ocr.BANDS["prompt"]))

    def test_sub_crops_an_existing_picture_relative_to_the_band(self):
        picture = ocr.crop(frame(), ocr.BANDS["ammo"])
        clip = ocr.sub(picture, ocr.AMMO_SPLIT["clip"])
        self.assertEqual((clip.width, clip.height), (18, 20))

    def test_score_ignores_the_torn_edge_and_abstains_during_a_fade(self):
        for channels in (3, 4):
            def band(white):
                edge = bytes([255] * channels) * 10
                ink = bytes((180, white, white, 255)[:channels])
                row = edge + ink * 60 + bytes([255] * channels) * 90
                return ocr.Picture(160, 14, channels, row * 14)

            with self.subTest(channels=channels), mock.patch.object(ocr, "_words", return_value=words("2290")) as read:
                self.assertIsNone(ocr.read_score_band(band(70)))
                self.assertIsNone(ocr.read_score_band(ocr.sub(band(200), (0, 0, 60, 14))))
                read.assert_not_called()
                self.assertEqual(ocr.read_score_band(band(200)), 2290)
                read.assert_called_once()


class PromptClassificationTests(unittest.TestCase):
    def test_only_the_complete_rebuild_instruction_identifies_a_board(self):
        for key in ("F", "F or O"):
            prompt = words("Press & hold", key, "to Rebuild Barrier")
            self.assertEqual(ocr.classify_prompt(prompt), "board:repair")
            self.assertEqual(ocr.classify_prompt(prompt + words("Cost: 200")), "unknown")
            self.assertEqual(ocr.classify_prompt(prompt + words("Squad Station")), "station:arsenal")
        for text in ("Rebuild Barrier", "Press & hold F to Rebuild", "Press & hold F to Open Barrier"):
            self.assertEqual(ocr.classify_prompt(words(text)), "unknown")

    def test_board_and_score_need_to_read_together(self):
        prompt = words("Press", "&", "hold", "F", "to", "Rebuild", "Barrier")
        for seen, expected in ((prompt + words("-", "2480"), 2480), (prompt + words("0"), 0),
                               (prompt, None), (prompt + words("580", conf=12), None),
                               (prompt + words("580 pts"), None), (prompt + words("2", "500"), None),
                               (words("Hold F to open the Squad Station", "500"), None)):
            with self.subTest(seen=seen), mock.patch.object(ocr, "_words", return_value=seen) as read:
                f = frame()
                f.pixels = b"\x00\x40\x80" * (f.width * f.height)
                self.assertEqual(ocr.read_repair_balance(f), expected)
                read.assert_called_once()
        with mock.patch.object(ocr, "_words") as read:
            self.assertIsNone(ocr.read_repair_balance(frame()))
            self.assertIsNone(ocr.read_repair_balance(frame(800, 600)))
            read.assert_not_called()

    def test_the_wall_buy_for_the_kar98k_reads_kar98k_gun(self):
        text = words("Press", "&", "hold", "F", "or", "O", "to", "buy", "Kar98k", "[Cost:", "200]")
        self.assertEqual(ocr.classify_prompt(text), "kar98k:gun")

    def test_an_ocr_damaged_kar98k_prompt_still_reads_kar98k_gun(self):
        text = words("Press", "&", "hold", "F", "or", "O", "to", "buy", "Kar28lk", "[Cost:", "200]", conf=70)
        self.assertEqual(ocr.classify_prompt(text), "kar98k:gun")

    def test_a_wall_buy_whose_weapon_name_is_dropped_still_reads_kar98k_gun_on_price(self):
        text = words("Press", "Hold", "buy", "[Cost:", "200]")
        self.assertEqual(ocr.classify_prompt(text), "kar98k:gun")

    def test_the_station_prompt_reads_station_perk(self):
        text = words("Hold", "F", "or", "O", "to", "open", "the", "Specialty", "Perk", "Station")
        self.assertEqual(ocr.classify_prompt(text), "station:perk")

    def test_every_station_vetoes_a_wall_buy_under_its_current_name(self):
        for prompt, label in (("Class Altar", "station:class"), ("Squad Station", "station:arsenal"),
                              ("Pack-a-Punch Station", "station:pap")):
            with self.subTest(prompt=prompt):
                self.assertEqual(ocr.classify_prompt(words("Hold F or O to open the", prompt)), label)
        self.assertEqual(ocr.classify_prompt(words("Hold F to open Station")), "unknown")
        self.assertEqual(ocr.classify_prompt(words("Class Altar", "Squad Station")), "unknown")
        self.assertEqual(ocr.classify_prompt(words("Hold F or O to open the", "Cl_a.ss'AILar:")), "station:class")
        self.assertEqual(ocr.classify_prompt(words("Class:", "NONE")), "unknown")

    def test_the_combined_wall_string_reads_wall_combined_for_the_shop_to_resolve(self):
        text = words("For", "Weapon", "[Cost:", "200],", "For", "Ammo", "[Cost:", "100]")
        self.assertEqual(ocr.classify_prompt(text), "wall:combined")

    def test_only_the_complete_kar98k_price_pair_can_offer_a_refill(self):
        for text in ("For Ammo [Cost: 100]", "For Weapon [Cost: 200]",
                     "For Weapon 200 For Ammo 100", "For Weapon Cost 200 For Ammo Cost",
                     "For Weapon Cost 600 For Ammo Cost 300", "For Weapon Cost 600 For Ammo Cost 100",
                     "For Weapon Cost 200 For Ammo Cost 300", "For Weapon Cost 100 For Ammo Cost 200",
                     "For Weapon Cost 200 For Ammo Cost 1000", "For Weapon Cost 200 For Ammo Cost 100 300",
                     "For Weapon Cost 200 For Ammo Cost 10O", "For Weapon Cost 200 For Ammo Cost 100 Open Door",
                     "Press F to buy M1 Carbine [Cost: 600]"):
            with self.subTest(text=text):
                self.assertEqual(ocr.classify_prompt(words(text)), "unknown")

    def test_a_door_prompt_is_real_text_and_abstains(self):
        text = words("Press", "&", "hold", "F", "or", "O", "to", "Open", "Door", "[Cost:", "1000]")
        self.assertEqual(ocr.classify_prompt(text), "unknown")

    def test_no_text_reads_none(self):
        self.assertEqual(ocr.classify_prompt([]), "none")

    def test_low_confidence_noise_reads_none_not_a_prompt(self):
        self.assertEqual(ocr.classify_prompt([("sEE", 0.0), ("-", 95)]), "none")

    def test_text_that_is_not_a_known_prompt_is_unknown_not_none(self):
        self.assertEqual(ocr.classify_prompt(words("Grenadier")), "unknown")


class PanelAndWeaponTests(unittest.TestCase):
    def test_the_panel_title_and_close_text_are_recognised(self):
        self.assertTrue(ocr.has_title(words("SPECIALTY", "PERK", "STATION")))
        self.assertTrue(ocr.has_close(words("CLOSE", "[ESC]")))

    def test_gameplay_text_is_not_the_panel(self):
        self.assertFalse(ocr.has_title(words("Colt", "M1911")))
        self.assertFalse(ocr.has_close(words("Hold", "F", "or", "O")))

    def test_weapon_names_match_with_ocr_damage(self):
        self.assertEqual(ocr.match_weapon(words("Colt", "M1911")), "Colt M1911")
        self.assertEqual(ocr.match_weapon(words("Ka98k")), "Kar98k")
        self.assertIsNone(ocr.match_weapon(words("Grenadier")))

    def test_digits_parse_and_reject_noise(self):
        self.assertEqual(ocr.parse_digits(words("500")), 500)
        self.assertEqual(ocr.parse_digits(words("1O")), 1)
        self.assertIsNone(ocr.parse_digits([]))
        self.assertIsNone(ocr.parse_digits(words("123456")))


class FailClosedTests(unittest.TestCase):
    def setUp(self):
        ocr._cache.clear()

    def test_without_tesseract_every_reading_is_unknown(self):
        with mock.patch.object(ocr, "tesseract_binary", return_value=None):
            f = frame()
            self.assertIsNone(ocr.read_prompt(f))
            self.assertIsNone(ocr.station_panel_open(f))
            self.assertIsNone(ocr.read_station_panel(f))
            self.assertIsNone(ocr.read_score(f))
            self.assertIsNone(ocr.read_weapon(f))
            self.assertIsNone(ocr.read_clip(f))
            self.assertIsNone(ocr.read_reserve(f))

    def test_a_named_panel_needs_both_title_and_close_from_the_same_frame(self):
        for title, station in (("SPECIALTY PERK STATION", "perks"), ("SQUAD STATION", "arsenal"),
                               ("CLASS ALTAR", "class"), ("PACK-A-PUNCH STATION", "pap")):
            with self.subTest(title=title), mock.patch.object(
                    ocr, "_words", side_effect=[words(title), words("CLOSE", "[ESC]")]) as read:
                f = frame()
                self.assertTrue(ocr.station_panel_open(f))
                self.assertEqual(ocr.read_station_panel(f), "bz_station_" + station)
                self.assertIsNone(ocr.read_prompt(f))
                self.assertIsNone(ocr.read_score(f))
                self.assertEqual(read.call_count, 2)

    def test_only_the_close_button_from_the_named_panel_confirms_it(self):
        # White sample in Squad's lower corner, outside PaP's Close button.
        f = frame()
        f.pixels = bytearray(f.pixels)
        f.pixels[(425 * 1280 + 1030) * 3] = 255
        with mock.patch.object(ocr, "_words", return_value=words("PACK-A-PUNCH STATION")), \
                mock.patch.object(ocr, "read_close_band", side_effect=lambda img: 255 in img.pixels):
            self.assertTrue(ocr.station_panel_open(f))
            self.assertIsNone(ocr.read_station_panel(f))
        ocr._cache.clear()
        with mock.patch.object(ocr, "_words", return_value=words("SQUAD STATION")), \
                mock.patch.object(ocr, "read_close_band", side_effect=lambda img: 255 in img.pixels):
            self.assertEqual(ocr.read_station_panel(f), "bz_station_arsenal")

    def test_unreadable_button_cannot_certify_a_known_title(self):
        with mock.patch.object(ocr, "_panel_titles", return_value=["station:class"]), \
                mock.patch.object(ocr, "read_close_band") as read:
            self.assertIsNone(ocr.read_station_panel(frame(800, 600)))
            read.assert_not_called()

    def test_an_ambiguous_panel_blocks_use_but_proves_no_identity(self):
        for title, close in (("SQUAD STATION", ""), ("", "CLOSE [ESC]"),
                             ("SQUAD STATION CLASS ALTAR", "CLOSE [ESC]")):
            with self.subTest(title=title), mock.patch.object(ocr, "_words", side_effect=[words(title), words(close)]):
                f = frame()
                self.assertIsNone(ocr.read_station_panel(f))
                self.assertTrue(ocr.station_panel_open(f))

    def test_unreadable_panels_do_not_authorize_a_press(self):
        with mock.patch.object(ocr, "_words", side_effect=ocr.OcrUnavailable("failed")), \
                mock.patch.object(ocr, "read_prompt_band", return_value="kar98k:gun") as prompt:
            f = frame()
            self.assertIsNone(ocr.read_prompt(f))
            prompt.assert_not_called()
        self.assertIsNone(ocr.read_station_panel(frame(800, 600)))

    def test_a_tesseract_crash_on_a_band_is_unknown_for_that_reading_only(self):
        def crash(picture):
            raise ocr.OcrUnavailable("tesseract exited -8")
        with mock.patch.object(ocr, "read_prompt_band", side_effect=crash):
            self.assertIsNone(ocr.read_prompt(frame()))

    def test_a_frame_is_read_once_and_then_served_from_the_cache(self):
        f = frame()
        with mock.patch.object(ocr, "read_prompt_band", return_value="none") as band:
            self.assertEqual(ocr.read_prompt(f), "none")
            self.assertEqual(ocr.read_prompt(f), "none")
        self.assertEqual(band.call_count, 1)

    def test_no_hud_value_is_read_under_an_open_station_panel(self):
        f = frame()
        with mock.patch.object(ocr, "station_panel_open", return_value=True), \
                mock.patch.object(ocr, "read_score_band", side_effect=AssertionError("must not OCR under a panel")):
            self.assertIsNone(ocr.read_score(f))
            self.assertIsNone(ocr.read_clip(f))


if __name__ == "__main__":
    unittest.main()
