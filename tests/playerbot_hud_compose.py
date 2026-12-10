"""Shared helpers: compose committed HUD band crops onto a blank 1280x720 client frame (#253 shopping).

The crops in tests/fixtures/playerbot_hud are exact HUD bands from recorded takes. Placed at their
band origins on a blank canvas they read through the same OCR readers as a live frame.
"""
import json
from pathlib import Path
from types import SimpleNamespace

from waw_harness import playerbot_ocr as ocr

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "playerbot_hud"
BANDS = {"score": ocr.BANDS["score"], "name": ocr.BANDS["name"], "prompt": ocr.BANDS["prompt"],
         "pips": (1125, 706, 1172, 720), "reserve": (1171, 706, 1280, 720)}


def blank_frame(width=1280, height=720, channels=3):
    return SimpleNamespace(t_mono=0.0, width=width, height=height, channels=channels,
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
