"""Rendered HUD readers replayed on committed 1280x720 band crops (#253 shopping).

The fixture crops are the exact HUD bands from recorded #252 takes. They are
placed at their band origins on a blank client canvas, so the production
readers run unchanged. Expected values are the labels recorded in the fixture
manifest, which were checked against the rendered frames by eye.
"""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_hud as hud  # noqa: E402
from waw_harness.capture import read_png  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "playerbot_hud"
BANDS = {"score": hud.SCORE_BAND, "name": hud.NAME_BAND,
         "pips": hud.PIP_BAND, "reserve": hud.RESERVE_BAND, "prompt": hud.PROMPT_BAND}


def blank_frame(width=hud.CLIENT_WIDTH, height=hud.CLIENT_HEIGHT, channels=3):
    return SimpleNamespace(width=width, height=height, channels=channels,
                           pixels=bytes(width * height * channels))


def compose(crops):
    """Place band crops at their HUD origins on a blank exact client frame."""
    frame = blank_frame()
    px = bytearray(frame.pixels)
    width, channels = frame.width, frame.channels
    for band, image in crops.items():
        x0, y0, x1, y1 = BANDS[band]
        assert (image.width, image.height) == (x1 - x0, y1 - y0), band
        for y in range(y1 - y0):
            src = image.rows[y]
            for x in range(x1 - x0):
                s = x * image.channels
                d = ((y0 + y) * width + (x0 + x)) * channels
                px[d:d + 3] = src[s:s + 3]
    frame.pixels = bytes(px)
    return frame


def manifest():
    return json.loads((FIXTURES / "manifest.json").read_text())


class FixtureReadTests(unittest.TestCase):
    def test_committed_bands_read_the_labelled_score_clip_and_reserve(self):
        for entry in manifest()["frames"]:
            with self.subTest(frame=entry["tag"]):
                crops = {name: read_png(FIXTURES / path) for name, path in entry["crops"].items()}
                frame = compose(crops)
                self.assertEqual(hud.read_score(frame), entry["expect"]["score"])
                self.assertEqual(hud.read_clip(frame), entry["expect"]["clip"])
                self.assertEqual(hud.read_reserve(frame), entry["expect"]["reserve"])

    def test_manifest_bands_match_the_reader_constants(self):
        data = manifest()
        for name, (x0, y0, x1, y1) in data["bands"].items():
            self.assertEqual((x0, y0, x1, y1), BANDS.get(name, hud.PROMPT_BAND), name)
        self.assertEqual(data["client"], [hud.CLIENT_WIDTH, hud.CLIENT_HEIGHT])


class UnknownIsNotZeroTests(unittest.TestCase):
    def test_other_client_sizes_are_unknown(self):
        for size in ((1279, 720), (1280, 719), (1920, 1080)):
            frame = blank_frame(*size)
            self.assertIsNone(hud.read_score(frame), size)
            self.assertIsNone(hud.read_clip(frame), size)
            self.assertIsNone(hud.read_reserve(frame), size)

    def test_malformed_pixel_buffers_are_unknown(self):
        frame = compose({"score": read_png(FIXTURES / manifest()["frames"][0]["crops"]["score"])})
        frame.pixels = frame.pixels[:-1]
        self.assertIsNone(hud.read_score(frame))
        self.assertIsNone(hud.read_score(None))

    def test_blank_bands_have_no_readable_value(self):
        frame = blank_frame()
        self.assertIsNone(hud.read_score(frame))
        self.assertIsNone(hud.read_clip(frame))
        self.assertIsNone(hud.read_reserve(frame))

    def test_an_ink_blob_is_not_a_digit(self):
        solid = ("#" * 11,) * 14
        self.assertIsNone(hud.match_digit(solid, hud.SCORE_TEMPLATES))


class ShopLabelTests(unittest.TestCase):
    def test_fixture_frame_yields_only_the_rendered_numbers(self):
        entry = manifest()["frames"][0]
        frame = compose({name: read_png(FIXTURES / path) for name, path in entry["crops"].items()})
        labels = hud.shop_labels(frame)
        self.assertEqual(labels["visible_score"], 500)
        self.assertEqual(labels["clip"], 8)
        self.assertEqual(labels["reserve"], 32)
        # No committed prompt or weapon-name exemplar exists, so neither can be known.
        self.assertNotIn("shop_prompt", labels)
        self.assertNotIn("equipped", labels)

    def test_unknown_values_are_omitted_not_defaulted(self):
        labels = hud.shop_labels(blank_frame())
        self.assertEqual(labels, {})

    def test_prompt_and_weapon_need_exemplars_and_default_to_unknown(self):
        entry = manifest()["frames"][0]
        frame = compose({name: read_png(FIXTURES / path) for name, path in entry["crops"].items()})
        self.assertIsNone(hud.read_prompt(frame, ()))
        self.assertIsNone(hud.read_weapon(frame, ()))


def shift_band(frame, band, dx):
    """The same band content moved dx pixels right on a copy of the client frame."""
    x0, y0, x1, y1 = band
    channels = len(frame.pixels) // (frame.width * frame.height)
    rows = [bytearray(frame.pixels[y * frame.width * channels:(y + 1) * frame.width * channels])
            for y in range(frame.height)]
    for y in range(y0, y1):
        original = bytes(rows[y][x0 * channels:x1 * channels])
        rows[y][x0 * channels:x1 * channels] = b"\0" * len(original)
        rows[y][(x0 + dx) * channels:(x1 + dx) * channels] = original
    return SimpleNamespace(width=frame.width, height=frame.height, channels=channels,
                           pixels=bytes(b"".join(rows)))


def prompt_frame(name):
    """A committed prompt-band crop placed at its HUD origin on a blank client frame."""
    return compose({"prompt": read_png(FIXTURES / name)})


class PromptExemplarTests(unittest.TestCase):
    def test_prompt_exemplars_reproduce_from_their_committed_crops(self):
        _, prompts = hud.load_exemplars()
        stored = json.loads(Path(hud.__file__).with_name("playerbot_hud_exemplars.json").read_text())["prompt"]
        for item, record in zip(prompts, stored):
            with self.subTest(label=item.label):
                computed = hud.signature(prompt_frame(record["frame"]), hud.PROMPT_BAND)
                self.assertEqual(tuple(computed), tuple(record["signature"]))

    def test_the_labelled_buy_prompt_reads_as_kar98k_and_the_perk_prompt_stays_unknown(self):
        _, prompts = hud.load_exemplars()
        self.assertEqual(hud.read_prompt(prompt_frame("prompt-kar98k-gun-cap3-f069.png"), prompts), "kar98k:gun")
        # The perk-station prompt is a different rendered string and must not read as a purchase.
        self.assertIsNone(hud.read_prompt(prompt_frame("prompt-perk-cap3-f068.png"), prompts))

    def test_a_band_without_prompt_text_reads_none_only_from_its_own_label(self):
        _, prompts = hud.load_exemplars()
        self.assertEqual(hud.read_prompt(prompt_frame("prompt-none-cap3-f071.png"), prompts), "none")

    def test_the_video_kar98k_render_on_another_wall_background_reads_by_its_text_edge(self):
        # Fitted on f069 only; the render from the capture video (f_0157) is held out.
        _, prompts = hud.load_exemplars()
        self.assertEqual(hud.read_prompt(prompt_frame("prompt-kar98k-gun-cap3-vid0157.png"), prompts), "kar98k:gun")

    def test_a_faded_kar98k_render_is_unknown_never_none(self):
        _, prompts = hud.load_exemplars()
        self.assertIsNone(hud.read_prompt(prompt_frame("prompt-kar98k-faded-cap3-vid0158.png"), prompts))

    def test_the_station_and_other_wall_prompts_are_unknown_not_a_purchase(self):
        _, prompts = hud.load_exemplars()
        for name in ("prompt-station-cap3-vid0154.png", "prompt-bowie-cap3-vid0164.png"):
            with self.subTest(name=name):
                self.assertIsNone(hud.read_prompt(prompt_frame(name), prompts))

    def test_a_text_edge_outside_the_labelled_tolerance_is_unknown(self):
        _, prompts = hud.load_exemplars()
        frame = prompt_frame("prompt-kar98k-gun-cap3-f069.png")
        # Shifting the same rendered run by four pixels is a different string position.
        shifted = shift_band(frame, hud.PROMPT_BAND, 4)
        self.assertIsNone(hud.read_prompt(shifted, prompts))


class ExemplarTests(unittest.TestCase):
    def test_committed_name_exemplars_reproduce_from_the_fixture_crops(self):
        weapons, prompts = hud.load_exemplars()
        self.assertEqual({item.label for item in prompts}, {"kar98k:gun", "none"})
        stored = json.loads(Path(hud.__file__).with_name("playerbot_hud_exemplars.json").read_text())
        by_frame = {item["frame"]: item for item in stored["name"]}
        for entry in manifest()["frames"]:
            with self.subTest(frame=entry["tag"]):
                frame = compose({name: read_png(FIXTURES / path) for name, path in entry["crops"].items()})
                self.assertEqual(tuple(hud.signature(frame, hud.NAME_BAND)),
                                 tuple(by_frame[entry["tag"]]["signature"]))

    def test_every_labelled_fixture_reads_as_colt_and_blank_stays_unknown(self):
        weapons, _ = hud.load_exemplars()
        self.assertEqual({item.label for item in weapons}, {"colt", "kar98k"})
        for entry in manifest()["frames"]:
            with self.subTest(frame=entry["tag"]):
                frame = compose({name: read_png(FIXTURES / path) for name, path in entry["crops"].items()})
                self.assertEqual(hud.read_weapon(frame, weapons), "colt")
        self.assertIsNone(hud.read_weapon(blank_frame(), weapons))

    def test_the_live_kar98k_band_after_the_wall_buy_reads_as_kar98k_not_colt(self):
        # The live guided wall buy (score 300): the weapon band changes to Kar98k (#253 HUD confirmation).
        weapons, _ = hud.load_exemplars()
        for name in ("name-kar98k-live-wallbuy-p2.png", "name-kar98k-live-wallbuy-p1.png", "name-kar98k-live-wallbuy-p3.png"):
            with self.subTest(band=name):
                frame = compose({"name": read_png(FIXTURES / name)})
                self.assertEqual(hud.read_weapon(frame, weapons), "kar98k")

    def test_a_live_kar98k_band_on_grey_scenery_reads_and_colt_stays_far(self):
        # Live wall buy (score 300, Kar98k in the engine): the band is 59 from its nearest Kar98k
        # exemplar, while the nearest colt exemplar is thousands away. The read must not miss it.
        weapons, _ = hud.load_exemplars()
        frame = compose({"name": read_png(FIXTURES / "name-kar98k-live-wallbuy-p4.png")})
        self.assertEqual(hud.read_weapon(frame, weapons), "kar98k")
        blank = blank_frame()
        self.assertIsNone(hud.read_weapon(blank, weapons))

    def test_the_live_spawn_name_band_on_light_scenery_reads_as_colt(self):
        # A live Nacht spawn frame (attempt 1, wall cue 1). The five stock-frame exemplars miss it.
        weapons, _ = hud.load_exemplars()
        frame = compose({"name": read_png(FIXTURES / "name-colt-live-a1-cue1.png")})
        self.assertEqual(hud.read_weapon(frame, weapons), "colt")

    def test_repeated_exemplars_of_one_label_are_not_ambiguous(self):
        base = (0,) * 192
        near = (3,) + (0,) * 191
        exemplars = (hud.HudExemplar(base, "colt"), hud.HudExemplar(near, "colt"))
        # Two colt exemplars 3 apart are the same label, so the read must not be ambiguous.
        self.assertEqual(hud.match_signature(base, exemplars), "colt")

    def test_a_close_other_label_is_ambiguous(self):
        base = (0,) * 192
        exemplars = (hud.HudExemplar(base, "colt"), hud.HudExemplar((4,) + (0,) * 191, "kar98k"))
        self.assertIsNone(hud.match_signature(base, exemplars))


if __name__ == "__main__":
    unittest.main()
