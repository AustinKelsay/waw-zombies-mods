"""OCR readers for the rendered UI of the guided Player Bot take (#289 contract, 2026-12-10).

Tesseract reads cropped bands of one rendered 1280x720 client frame: the interaction prompt, the
Station headers and close buttons, the weapon name, and the HUD score, clip and reserve
digits. The pixel heuristics and digit bitmaps are gone. A reader that cannot run, or a band that
tesseract cannot read, returns ``None`` (unknown), and every caller fails closed on that.

The band geometry is shared with ``scripts/build_playerbot_ocr_corpus.py``, so the golden corpus and
a live frame are cut the same way.
"""
from __future__ import annotations

import difflib
import logging
import os
import re
import shutil
import subprocess
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .capture import Image, encode_png

log = logging.getLogger(__name__)

CLIENT_SIZE = (1280, 720)

# Band name -> (x0, y0, x1, y1) in the 1280x720 client frame.
BANDS = {
    "prompt": (300, 452, 980, 484),   # interaction prompt, centred under the crosshair
    "title": (225, 55, 700, 88),      # SPECIALTY PERK STATION header
    "close": (930, 640, 1075, 675),   # CLOSE [ESC]
    "score": (1120, 606, 1280, 620),  # HUD points
    "name": (1100, 638, 1280, 656),   # equipped weapon name
    "ammo": (1125, 686, 1280, 720),   # clip (top row) and reserve (bottom row)
}
# Inside the ammo band (band-relative boxes): clip digits on the top row, reserve on the bottom row.
AMMO_SPLIT = {"clip": (26, 0, 44, 20), "reserve": (46, 18, 90, 34)}

# The four menus share two rows of header positions. The shorter Squad panel starts lower
# and ends higher. Keep the original title/close bands for the single-band corpus (#289).
PANEL_TITLES = ((225, 55, 700, 104), (225, 176, 530, 208))
PANEL_CLOSES = ((862, 632, 1075, 675), (930, 405, 1075, 440))
# Once a title is known, only its own Close button can certify the layout. Extra words
# from the taller menus spill into the Squad crop and can obscure a real Close.
CLOSE_BUTTONS = {
    "station:perk": BANDS["close"],
    "station:class": (930, 630, 1075, 666),
    "station:arsenal": PANEL_CLOSES[1],
    "station:pap": (861, 630, 1006, 666),
}

# Tesseract settings. Grayscale upscaling (no binarisation) read the real prompts best: a
# binarised or top-hat band crashes tesseract's layout pass on many frames.
UPSCALE = 3
TESSERACT_TIMEOUT_S = 5.0
TEXT_CONF = 60          # a word this confident with >= 3 letters or digits is text
FUZZY = 0.8             # window similarity for a prompt or panel phrase
TITLE_FUZZY = 0.75
NAME_FUZZY = 0.8

WEAPON_NAMES = ("Colt M1911", "Kar98k", "M1 Carbine")
# Prompt label -> rendered words, menu id. The Squad Station retains its old arsenal id.
STATIONS = {
    "station:perk": ("specialty perk station", "bz_station_perks"),
    "station:class": ("class altar", "bz_station_class"),
    "station:arsenal": ("squad station", "bz_station_arsenal"),
    "station:pap": ("pack a punch station", "bz_station_pap"),
}
COMBINED_WALL = "wall:combined"


@dataclass(frozen=True)
class Picture:
    """A rectangular crop of RGB(A) pixels: ``pixels`` is flat, row-major, ``channels`` per sample."""
    width: int
    height: int
    channels: int
    pixels: bytes

    def rows(self) -> list[bytes]:
        stride = self.width * self.channels
        return [self.pixels[i:i + stride] for i in range(0, self.height * stride, stride)]


def crop(frame, box) -> Picture | None:
    """The ``box`` crop of a ``VisibleFrame``-like object, or ``None`` for an unreadable frame.

    ``frame`` carries ``width``, ``height``, ``channels`` and flat ``pixels``. Only the 1280x720 client
    view is cut; any other size is unreadable, never guessed.
    """
    if frame is None:
        return None
    width, height, channels = getattr(frame, "width", None), getattr(frame, "height", None), getattr(frame, "channels", None)
    if (width, height) != CLIENT_SIZE or channels not in (3, 4):
        return None
    pixels = frame.pixels
    if not isinstance(pixels, (bytes, bytearray)) or len(pixels) != width * height * channels:
        return None
    x0, y0, x1, y1 = box
    stride = width * channels
    span = (x1 - x0) * channels
    out = b"".join(bytes(pixels[y * stride + x0 * channels:y * stride + x0 * channels + span])
                   for y in range(y0, y1))
    return Picture(x1 - x0, y1 - y0, channels, out)


def sub(picture: Picture, box) -> Picture:
    """A crop of an existing ``Picture`` (picture-relative ``(x0, y0, x1, y1)``)."""
    x0, y0, x1, y1 = box
    c = picture.channels
    return Picture(x1 - x0, y1 - y0, c, b"".join(r[x0 * c:x1 * c] for r in picture.rows()[y0:y1]))


# --------------------------------------------------------------------------------------
# Tesseract
# --------------------------------------------------------------------------------------


class OcrUnavailable(RuntimeError):
    """tesseract cannot read this band (not installed, timed out, or crashed). Callers read ``None``."""


def tesseract_binary() -> str | None:
    return os.environ.get("WAW_TESSERACT") or shutil.which("tesseract")


BORDER = 12  # white margin (upscaled pixels): tesseract's layout pass crashes on some bare bands


def _value_image(picture: Picture, value, scale: int = UPSCALE) -> Image:
    """A 1-channel, upscaled, white-bordered image of ``value(r, g, b)`` per sample (0-255)."""
    c = picture.channels
    rows = []
    for row in picture.rows():
        r, g, b = row[0::c], row[1::c], row[2::c]
        line = bytes(value(x, y, z) for x, y, z in zip(r, g, b))
        wide = bytes(v for v in line for _ in range(scale))
        line_bytes = bytes([255]) * BORDER + wide + bytes([255]) * BORDER
        rows.extend([line_bytes] * scale)
    width = picture.width * scale + 2 * BORDER
    margin = [bytes([255]) * width] * BORDER
    return Image(width, picture.height * scale + 2 * BORDER, 1, margin + rows + margin)


def luma(r, g, b) -> int:
    return (r * 299 + g * 587 + b * 114) // 1000


def white_text(r, g, b) -> int:
    """White text over anything: only a sample bright in every channel is bright here."""
    return min(r, g, b)


def ink_dark_white(r, g, b) -> int:
    """White score digits over the red HUD bar: dark ink where a sample is bright in every channel."""
    return 255 - min(r, g, b)


def score_ink(r, g, b) -> int:
    """Suppress dark scene texture below the digits while retaining antialiased strokes."""
    black_point = 32
    return min(255, round(ink_dark_white(r, g, b) * 255 / (255 - black_point)))


def digits_bright(r, g, b) -> int:
    """White or red digits, bright on dark (the clip; an empty clip renders red)."""
    return max(r, min(r, g, b))


def digits_dark(r, g, b) -> int:
    """White or red digits as dark ink on light (the reserve, which renders red and white)."""
    return 255 - max(r, min(r, g, b))


def _words(image: Image, psm: int, whitelist: str | None = None) -> list[tuple[str, float]]:
    binary = tesseract_binary()
    if binary is None:
        raise OcrUnavailable("tesseract is not installed")
    # The band goes through stdin: no frame is ever staged on disk (and /tmp is RAM-backed on this machine).
    cmd = [binary, "stdin", "stdout", "--psm", str(psm), "-l", "eng"]
    if whitelist:
        cmd += ["-c", f"tessedit_char_whitelist={whitelist}"]
    cmd += ["tsv"]
    try:
        done = subprocess.run(cmd, input=encode_png(image), capture_output=True, text=False,
                              timeout=TESSERACT_TIMEOUT_S, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OcrUnavailable(f"tesseract failed: {exc}") from exc
    if done.returncode != 0:
        raise OcrUnavailable(f"tesseract exited {done.returncode}")
    words = []
    for line in done.stdout.decode("utf-8", "replace").splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) == 12 and parts[11].strip():
            words.append((parts[11].strip(), float(parts[10])))
    return words


def read_words(picture: Picture, value, psm: int = 7, whitelist: str | None = None,
               scale: int = UPSCALE) -> list[tuple[str, float]]:
    return _words(_value_image(picture, value, scale), psm, whitelist)


# --------------------------------------------------------------------------------------
# Text matching
# --------------------------------------------------------------------------------------


def _tokens(words) -> list[str]:
    out = []
    for text, conf in words:
        if conf < 0:
            continue
        out.extend(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())
    return out


def _has(tokens: list[str], phrase: str, threshold: float = FUZZY) -> bool:
    """True when some run of OCR tokens is similar to ``phrase`` (tolerates extra junk tokens)."""
    want = phrase.split()
    best = 0.0
    for size in range(max(1, len(want) - 1), len(want) + 2):
        for start in range(0, max(0, len(tokens) - size) + 1):
            window = " ".join(tokens[start:start + size])
            if window:
                best = max(best, difflib.SequenceMatcher(None, window, phrase).ratio())
                if best >= threshold:
                    return True
    return False


def _buy_kar(tokens: list[str]) -> bool:
    """``buy`` then a Kar98k token (OCR reads its digits badly: Kar98k, Kar28lk, Kanu), or ``buy`` then
    ``cost 200``, the Kar98k's wall price, when the name is dropped."""
    for i, token in enumerate(tokens[:-1]):
        if difflib.SequenceMatcher(None, token, "buy").ratio() < 0.75:
            continue
        nxt = tokens[i + 1]
        # A fuzzy "cost 200" also matches the Carbine's "cost 600".
        if any(n.isdigit() and n != "200" for n in tokens[i + 1:]):
            return False
        if nxt.startswith(("ka", "kr")):
            return True
        if "200" in tokens[i + 1:] and _has(tokens[i + 1:], "cost 200", 0.8):
            return True
    return False


def _alnum_words(words) -> int:
    return sum(1 for text, conf in words if conf >= TEXT_CONF and len(re.sub(r"[^A-Za-z0-9]", "", text)) >= 3)


def _station_labels(tokens, threshold):
    labels = [label for label, (phrase, _) in STATIONS.items() if _has(tokens, phrase, threshold)]
    # A bright edge across the Class Altar can split the two words into "Cl_a.ss'AILar".
    # Check the joined spelling too, allowing one bad letter, never just "class" or "altar".
    if "station:class" not in labels and any(
        difflib.SequenceMatcher(None, "".join(tokens[i:i + n]), "classaltar").ratio() >= 0.9
        for i in range(len(tokens)) for n in range(1, min(4, len(tokens) - i) + 1)
    ):
        labels.append("station:class")
    return labels


def _rebuild_prompt(tokens):
    # Single and dual bindings. Fragments, prices and overlapping text
    # must never start a repair hold.
    return " ".join(tokens) in ("press hold f to rebuild barrier", "press hold f or o to rebuild barrier")


def _kar_refill(tokens):
    # Require both prices in order. Glare can split Weapon into several
    # tokens or damage a Cost label, but the amounts must never be fuzzy.
    if not tokens or tokens[-1] != "100" or "200" not in tokens:
        return False
    split = tokens.index("200")
    weapon, ammo = tokens[:split], tokens[split + 1:-1]
    if not (3 <= len(weapon) <= 5 and len(ammo) == 3 and all(t.isalpha() for t in weapon + ammo)):
        return False
    heading = "".join(weapon)
    return ("forw" in heading and difflib.SequenceMatcher(None, heading, "forweaponcost").ratio() >= .75
            and difflib.SequenceMatcher(None, "".join(ammo), "forammocost").ratio() >= .8)


def classify_prompt(words) -> str:
    """One interaction-prompt band's OCR words to a label, ``none``, or ``unknown``.

    Only the shop may resolve the combined 200/100 offer to a refill.
    """
    tokens = _tokens(words)
    if _kar_refill(tokens):
        return COMBINED_WALL
    if _has(tokens, "for weapon") or _has(tokens, "for ammo"):
        return "unknown"
    if _has(tokens, "open door"):
        return "unknown"  # other:door (abstain)
    stations = _station_labels(tokens, FUZZY)
    if stations:
        return stations[0] if len(stations) == 1 else "unknown"
    if _rebuild_prompt(tokens):
        return "board:repair"
    if _buy_kar(tokens):
        return "kar98k:gun"
    if _alnum_words(words):
        return "unknown"  # text, but no known prompt
    return "none"


def has_title(words) -> bool:
    return bool(_station_labels(_tokens(words), TITLE_FUZZY))


def has_close(words) -> bool:
    return _has(_tokens(words), "close esc", TITLE_FUZZY)


def match_weapon(words) -> str | None:
    text = " ".join(_tokens(words))
    best, name = 0.0, None
    for candidate in WEAPON_NAMES:
        ratio = difflib.SequenceMatcher(None, text, " ".join(_tokens([(candidate, 100)]))).ratio()
        if ratio > best:
            best, name = ratio, candidate
    return name if best >= NAME_FUZZY else None


def parse_digits(words) -> int | None:
    text = "".join(re.findall(r"\d", " ".join(t for t, c in words if c >= 0)))
    if not text or len(text) > 5:
        return None
    return int(text)


# --------------------------------------------------------------------------------------
# Band readers (take a Picture of the band; never a whole frame)
# --------------------------------------------------------------------------------------


def is_flat(picture: Picture) -> bool:
    """A band with no scene in it (a black fade, a blank canvas): unreadable, never "no prompt"."""
    return max(picture.pixels) - min(picture.pixels) < 6


def _ammo_price(picture):
    # Take 21: the white window behind the last price hides the digits in
    # luma. Isolate the white strokes by their one-pixel lower-right shadow.
    # The price occupies this box in the centred 720p combined offer.
    digits = sub(picture, (504, 3, 541, 25))
    rows = [list(map(min, zip(row[0::digits.channels], row[1::digits.channels], row[2::digits.channels])))
            for row in digits.rows()]
    ink = bytes(255 - max(0, a - b) for row, below in zip(rows, rows[1:])
                for a, b in zip(row, below[1:]) for _ in range(3))
    return _tokens(read_words(Picture(digits.width - 1, digits.height - 1, 3, ink), luma, scale=4, whitelist="0123456789"))


def read_prompt_band(picture: Picture) -> str:
    """Interaction label, ``none``, or ``unknown`` for one prompt band."""
    if is_flat(picture):
        return "unknown"
    words = read_words(picture, luma)
    label = classify_prompt(words)
    if label == "unknown" and (picture.width, picture.height) == (680, 32):
        tokens = _tokens(words)
        # Re-read only a damaged second price on this same frame. Never
        # override a competing price or infer the second price from the first.
        if (tokens[:5] == ["for", "weapon", "cost", "200", "for"] and len(tokens) >= 8
                and not _station_labels(tokens, FUZZY) and not _has(tokens, "open door")
                and not any(re.search(r"[0-9]{2,}", t) for t in tokens[5:])
                and _ammo_price(picture) == ["100"]):
            return COMBINED_WALL
    return label


def read_title_band(picture: Picture) -> bool:
    """True when a Station header is read in this band."""
    return has_title(read_words(picture, luma))


def read_close_band(picture: Picture) -> bool:
    """True when the CLOSE [ESC] text is read in this band."""
    return has_close(read_words(picture, luma))


def read_score_band(picture: Picture) -> int | None:
    """Read the 720p HUD points in one pass, including during the animated count."""
    # The left ten pixels can show the room beyond the torn edge of the red bar.
    # Keep the space on the right so a long reading cannot become a shorter balance.
    if picture.width < 70 or picture.height != 14:
        return None
    digits = sub(picture, (10, 0, 70, picture.height))
    # During a fade a fragment of the bar can read as a plausible number.
    # Require some light ink before OCR, independently of the panel check.
    r, g, b = (digits.pixels[c::digits.channels] for c in range(3))
    if not any(min(rgb) >= 128 for rgb in zip(r, g, b)):
        return None
    return parse_digits(read_words(digits, score_ink, whitelist="0123456789", scale=6))


def read_name_band(picture: Picture) -> str | None:
    return match_weapon(read_words(picture, white_text))


def read_clip_band(picture: Picture) -> int | None:
    """The clip count: the top row of the ammo band, right of the grenade icon (corpus 81%)."""
    box = sub(picture, AMMO_SPLIT["clip"])
    return parse_digits(read_words(box, digits_bright, psm=13, whitelist="0123456789", scale=4))


def read_reserve_band(picture: Picture) -> int | None:
    """The reserve count: the bottom row of the ammo band (corpus 61%, below the 90% gate)."""
    box = sub(picture, AMMO_SPLIT["reserve"])
    return parse_digits(read_words(box, digits_dark, whitelist="0123456789", scale=3))


# --------------------------------------------------------------------------------------
# Frame-level readers: one rendered frame in, one reading out; None is unknown, never a value
# --------------------------------------------------------------------------------------

CACHE_FRAMES = 32
_cache: "OrderedDict[int, tuple[object, dict]]" = OrderedDict()
_unavailable_logged = False


def _read(frame, key, band, fn):
    """Read one band or the frame itself (band=None), memoised by frame and key. Failures read None."""
    global _unavailable_logged
    entry = _cache.get(id(frame))
    if entry is None or entry[0] is not frame:
        entry = (frame, {})
        _cache[id(frame)] = entry
        while len(_cache) > CACHE_FRAMES:
            _cache.popitem(last=False)
    results = entry[1]
    if key in results:
        return results[key]
    try:
        box = BANDS[band] if isinstance(band, str) else band
        picture = crop(frame, box) if box is not None else frame
        result = fn(picture) if picture is not None else None
    except OcrUnavailable as exc:
        if not _unavailable_logged:
            log.warning("playerbot OCR unavailable, readings fail closed: %s", exc)
            _unavailable_logged = True
        result = None
    results[key] = result
    return result


def read_prompt(frame) -> str | None:
    """A purchase, Station, repair or ``none`` from the rendered prompt. ``None`` when unknown.

    ``None`` covers real text that is not a purchase we make (a door), a band tesseract cannot read, and a frame
    without the HUD client size. Only ``none`` means "no prompt".
    """
    if station_panel_open(frame) is not False:
        return None  # an open panel covers the prompt band: the prompt is hidden, never "none"
    return _prompt_label(frame)


def _prompt_label(frame):
    label = _read(frame, "prompt", "prompt", read_prompt_band)
    return None if label in (None, "unknown") else label


def read_refill(frame):
    """Certify one stopped frame. Overlap the two reads to stay inside the shop's half-second window."""
    # Check the panel while the prompt is being read. Discard both values
    # unless the frame proves the HUD is visible, exactly as in read_prompt.
    with ThreadPoolExecutor(max_workers=1) as worker:
        prompt = worker.submit(_prompt_label, frame)
        if station_panel_open(frame) is not False:
            return None, None
        points = read_score(frame)
        return prompt.result(), points


def _stack_words(strips):
    width = max(strip.width for strip in strips)
    rows = [row.ljust(width, b"\xff") for strip in strips for row in strip.rows]
    return _words(Image(width, len(rows), 1, rows), psm=6)


def _repair_balance(frame):
    # The board prompt sits below the crosshair, entirely inside the
    # Station panels. Read it together with the HUD digits in one pass
    # so a stopped player can still use this frame within half a second.
    prompt = crop(frame, (426, 450, 854, 480))
    score = crop(frame, (1120, 606, 1190, 620))
    if prompt is None or score is None or is_flat(prompt) or is_flat(score):
        return None
    words = _stack_words([_value_image(prompt, luma), _value_image(score, ink_dark_white)])
    if not words or not _rebuild_prompt(_tokens(words[:-1])):
        return None
    digits, conf = words[-1]
    if conf >= TEXT_CONF and re.fullmatch(r"[0-9]{1,5}", digits):
        return int(digits)
    return None


def read_repair_balance(frame) -> int | None:
    """Return points only with a complete Rebuild Barrier prompt on the very same frame."""
    return _read(frame, "repair_balance", None, _repair_balance)


def _panel_words(frame, boxes):
    """Stack both rows for one Tesseract call."""
    strips = []
    for box in boxes:
        picture = crop(frame, box)
        if picture is None:
            return None
        strips.append(_value_image(picture, luma, scale=2))
    return _stack_words(strips)


def _panel_titles(frame):
    words = _read(frame, "titles", None, lambda f: _panel_words(f, PANEL_TITLES))
    return None if words is None else _station_labels(_tokens(words), TITLE_FUZZY)


def _panel_close(frame):
    words = _read(frame, "closes", None, lambda f: _panel_words(f, PANEL_CLOSES))
    return None if words is None else has_close(words)


def station_panel_open(frame) -> bool | None:
    """A title OR a close button vetoes Use. An unreadable frame stays unknown."""
    titles = _panel_titles(frame)
    if titles is None:
        return None
    return True if titles else _panel_close(frame)


def read_station_panel(frame) -> str | None:
    """Proof of a specific menu needs one unambiguous title AND Close in the same rendered frame."""
    titles = _panel_titles(frame)
    if not titles or len(titles) != 1:
        return None
    label = titles[0]
    button = _read(frame, "close_" + label, CLOSE_BUTTONS[label], read_close_band)
    return STATIONS[label][1] if button else None


def _hud_visible(frame) -> bool:
    """The HUD is read only on a frame with no Station panel: the panel covers the points and ammo."""
    return station_panel_open(frame) is False


def ammo_legible(name_value, panel_open) -> bool:
    """The clip and reserve readings are informational and trusted only where the HUD is legible:
    no Station panel, and the equipped weapon name read. Corpus: this rule removes every false clip or
    reserve reading on a frame labelled as not legible."""
    return panel_open is False and name_value is not None


def _ammo_legible(frame) -> bool:
    return _hud_visible(frame) and read_weapon(frame) is not None


def read_score(frame) -> int | None:
    return _read(frame, "score", "score", read_score_band) if _hud_visible(frame) else None


def read_weapon(frame) -> str | None:
    return _read(frame, "name", "name", read_name_band) if _hud_visible(frame) else None


def read_clip(frame) -> int | None:
    """INFORMATIONAL ONLY (evidence): no decision path may read it (#289 2026-12-10)."""
    return _read(frame, "clip", "ammo", read_clip_band) if _ammo_legible(frame) else None


def read_reserve(frame) -> int | None:
    """INFORMATIONAL ONLY (evidence): no decision path may read it (#289 2026-12-10)."""
    return _read(frame, "reserve", "ammo", read_reserve_band) if _ammo_legible(frame) else None
