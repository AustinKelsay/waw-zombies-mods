"""Read the Lightweight offer from the rendered 720p Perk Station (#217).

The offer, client score and hovered cursor all come from the game image.
No menu definitions, log events or engine score are inputs to these checks.
"""

from dataclasses import dataclass
import re

from . import playerbot_ocr as ocr


NAME = (252, 473, 378, 494)
# The last scanline helps OCR resolve the descenders, but also catches
# the non-pulsing description. Only the name may set the hover brightness.
NAME_STROKES = (*NAME[:3], NAME[3] - 1)
ACTION = (395, 474, 531, 496)
POINTS = (899, 53, 1076, 83)
MESSAGE = (214, 636, 856, 675)
TARGET = (368, 496)
CURSOR = (348, 492, 412, 517)
BOTTOM_EDGE = (216, 514, 518, 523)


@dataclass(frozen=True)
class Offer:
    balance: int
    state: str
    price: int | None


def parse_offer(name: str, action: str, points: str) -> Offer | None:
    """One misread letter is common on the highlighted label. Be exact about every digit."""
    expected = "lightweight"
    if not name.isalpha() or len(name) != len(expected):
        return None
    if sum(a != b for a, b in zip(name.lower(), expected)) > 1:
        return None
    money = re.fullmatch(r"POINTS:? ([0-9]{1,5})", points.upper())
    if not money:
        return None
    balance = int(money[1])
    if action.upper() == "OWNED":
        return Offer(balance, "owned", None)
    status = re.fullmatch(r"(BUY|NEED) ([0-9]{1,5})", action.upper())
    if not status:
        return None
    price = int(status[2])
    if price <= 0 or (balance >= price) != (status[1] == "BUY"):
        return None
    return Offer(balance, status[1].lower(), price)


def _text(frame, band, value=ocr.luma, scale=3):
    picture = ocr.crop(frame, band)
    if picture is None or ocr.is_flat(picture):
        return ""
    words = ocr.read_words(picture, value, scale=scale)
    # A sliver of the focus border can form a separate token to the left.
    return " ".join(text for text, _ in words if text not in ("|", "~"))


def read_offer(frame) -> Offer | None:
    """Require the name, row status, score, Station title and matching Close button together."""
    if ocr.read_station_panel(frame) != "bz_station_perks":
        return None
    try:
        name = _text(frame, NAME, ocr.digits_dark) or _text(frame, NAME, ocr.ink_dark_white)
        action = _text(frame, ACTION) or _text(frame, ACTION, ocr.digits_dark)
        return parse_offer(name.lstrip("‘“"), action, _text(frame, POINTS))
    except ocr.OcrUnavailable:
        return None


def read_message(frame) -> str:
    if ocr.read_station_panel(frame) != "bz_station_perks":
        return ""
    try:
        return _text(frame, MESSAGE, scale=2)
    except ocr.OcrUnavailable:
        return ""


def _rgb(picture):
    data, n = picture.pixels, picture.channels
    return zip(data[::n], data[1::n], data[2::n])


def pointed_at_row(before, hovered, *, enabled: bool) -> bool:
    """Check the moving gold arrow inside the row, plus the gold focus line on a ready offer.

    A shortfall leaves the row dim. Comparing the same area before the move
    rejects a static gold price or icon even when the pointer missed its target.
    """
    base = ocr.crop(before, CURSOR)
    tip = ocr.crop(hovered, CURSOR)
    edge = ocr.crop(hovered, BOTTOM_EDGE)
    if base is None or tip is None or edge is None:
        return False
    moved = [(i % tip.width, i // tip.width) for i, ((r, g, b), (r0, g0, _)) in
             enumerate(zip(_rgb(tip), _rgb(base))) if r - r0 > 80 and g - g0 > 60 and r - b > 42]
    if not 22 <= len(moved) <= 95:
        return False
    xs, ys = zip(*moved)
    if not (12 <= max(xs) - min(xs) <= 28 and 12 <= max(ys) - min(ys) <= 24):
        return False
    gold = [r - b for r, _, b in _rgb(edge)]
    lit = any(sum(gold[k:k + edge.width]) > 70 * edge.width for k in range(0, len(gold), edge.width))
    return lit == enabled


def unchanged_panel(verified, current) -> bool:
    """Recheck the five text bands at the input edge, allowing faint scene motion behind the panel."""
    for band in (ocr.BANDS["title"], ocr.BANDS["close"], NAME_STROKES, ACTION, POINTS):
        old, new = ocr.crop(verified, band), ocr.crop(current, band)
        if old is None or new is None or ocr.is_flat(old):
            return False
        # The panel is translucent. Compare visible strokes, not the dark backdrop.
        for channel in range(3):
            prev = old.pixels[channel::old.channels]
            now = new.pixels[channel::new.channels]
            if band == NAME_STROKES:
                # Only the name pulses as the pointer settles. Compare its
                # glyphs at the same brightness. Never rescale money digits.
                if min(max(prev), max(now)) < 128:
                    return False
                ratio = max(prev) / max(now)
                if any(abs(a - ratio * b) > 48 for a, b in zip(prev, now)):
                    return False
                continue
            if any(abs(a - b) > 48 for a, b in zip(prev, now)):
                return False
    return True


def can_click(before, hovered, current, offer: Offer) -> bool:
    """Only a deliberate shortfall test or a ready offer may send one button press."""
    if offer.state not in ("need", "buy") or offer.price is None or offer.price <= 0:
        return False
    ready = offer.state == "buy"
    return ((offer.balance >= offer.price) == ready
            and pointed_at_row(before, hovered, enabled=ready)
            and unchanged_panel(hovered, current)
            and pointed_at_row(before, current, enabled=ready))
