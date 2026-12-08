"""Rendered-frame HUD and prompt labels for the #253 shopping policy.

Every value returned here comes from pixels in one exact rendered client frame.
Nothing accepts a probe, an engine coordinate, a game log or an unrendered offer,
and an unreadable or ambiguous element is reported as unknown, never as an
absent prompt or a zero. The shopping policy treats unknown as "do not act".

The bands below were measured on the leased rig's 1280x720 client from recorded
#252 takes and are only valid for that exact client size; any other frame size is
unknown. ``tests/test_playerbot_hud.py`` replays committed crops of those bands.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

CLIENT_WIDTH = 1280
CLIENT_HEIGHT = 720
# Measured stock WaW 1.7 zombie HUD bands (x0, y0, x1, y1) on the 1280x720 client.
SCORE_BAND = (1120, 606, 1280, 620)
NAME_BAND = (1100, 638, 1280, 656)
PIP_BAND = (1125, 706, 1172, 720)
RESERVE_BAND = (1171, 706, 1280, 720)
PROMPT_BAND = (300, 452, 980, 484)

GLYPH_WIDTH = 11
MAX_DIGITS = 5
# A digit must match its template closely and beat every other template clearly.
DIGIT_MAX_DISTANCE = 16
DIGIT_MIN_MARGIN = 5
DIGIT_MAX_SHIFT = 2
# At most this many separate ink columns may appear in one digit band.
MAX_GLYPHS = MAX_DIGITS
# The clip is rendered as one pip per round; the stock Colt and Kar98k clips are
# both far below this, so a longer run is an unreadable HUD, not a large clip.
MAX_PIPS = 24
PIP_MIN_ROWS = 4
SIGNATURE_COLUMNS = 24
SIGNATURE_ROWS = 8
SIGNATURE_MAX_DISTANCE = 26
# The weapon name band sits on textured scenery that changes its ink grid. Live Kar98k reads
# were 59 and 85 from their nearest labelled exemplar, while the nearest other label was 4182
# away, so the name band takes a wider distance limit. The margin rule is unchanged.
NAME_MAX_DISTANCE = 120
SIGNATURE_MIN_MARGIN = 8
# Prompt text is white on a varying background. Glyph-sized white runs in the
# band (lit, nearly neutral, small boxes) form the text; chalk outlines and
# bright scenery are larger components and are not glyphs.
PROMPT_LUMA = 200
PROMPT_SATURATION = 40
PROMPT_GLYPH_MIN_PIXELS = 3
PROMPT_GLYPH_MIN_HEIGHT = 4
PROMPT_GLYPH_MAX_HEIGHT = 18
PROMPT_GLYPH_MAX_WIDTH = 14
PROMPT_MIN_GLYPHS = 25
PROMPT_MIN_RIGHT = 480
# Fitted on the labelled f069 render (left edge 143); the video render f_0157
# (143) is held out. Stations and other wall prompts start at 150 and 156.
PROMPT_EDGE_TOLERANCE = 2


def _luminance(r, g, b):
    return (r * 299 + g * 587 + b * 114) // 1000


def _neutral(r, g, b):
    return _luminance(r, g, b) >= 150 and max(r, g, b) - min(r, g, b) <= 80


def _reddish(r, g, b):
    return r >= 95 and r - max(g, b) >= 40


def _neutral_strength(r, g, b):
    return _luminance(r, g, b) if max(r, g, b) - min(r, g, b) <= 80 else 0


def _reddish_strength(r, g, b):
    return r - max(g, b) if r >= 95 else 0


# Medoid glyph bitmaps measured from recorded #252 takes. The reserve font has no
# observed 8 on this rig; an 8 in the reserve therefore stays unknown.
SCORE_TEMPLATES = {
    '0': ('...........', '...........', '....####...', '..###.###..', '..##...##..',
          '..##...##..', '..##...##..', '..##...##..', '..##...##..', '..##...##..',
          '..##..###..', '...#####...', '...........', '...........'),
    '1': ('...........', '...........', '......#....', '....###....', '...####....',
          '......#....', '......#....', '......#....', '......#....', '......#....',
          '......#....', '......#....', '......#....', '...........'),
    '2': ('...........', '...........', '...####....', '..##.###...', '..#...##...',
          '......##...', '......##...', '.....##....', '....##.....', '....#......',
          '...##......', '..######...', '..######...', '...........'),
    '3': ('...........', '...........', '....####...', '...#..##...', '......###..',
          '......##...', '.....###...', '......###..', '.......##..', '.......##..',
          '...#...##..', '..######...', '...........', '...........'),
    '4': ('...........', '...........', '......###..', '....###....', '....##.....',
          '...##......', '...##......', '...######..', '..##....#..', '..##....#..',
          '...##...#..', '...######..', '...........', '...........'),
    '5': ('...........', '...........', '...#####...', '...####....', '..##.......',
          '..##.......', '..####.....', '....###....', '.....###...', '......##...',
          '..#...##...', '..#####....', '...........', '...........'),
    '6': ('...........', '...........', '.....###...', '....##.....', '...##......',
          '..###......', '..##.......', '..######...', '..##...##..', '..##...##..',
          '..##...##..', '..######...', '...........', '...........'),
    '7': ('...........', '...........', '..#######..', '..#######..', '......##...',
          '......##...', '.....##....', '.....##....', '....##.....', '....##.....',
          '...##......', '...##......', '...#.......', '...........'),
    '8': ('...........', '...........', '...####....', '..###.##...', '..##..##...',
          '..##..##...', '...####....', '...#####...', '..##..##...', '..#....##..',
          '..#....#...', '..######...', '...........', '...........'),
    '9': ('...........', '...........', '...####....', '..###.##...', '..##...##..',
          '..##...##..', '..##...##..', '..###.###..', '...######..', '......##...',
          '......##...', '...####....', '...........', '...........'),
}
RESERVE_TEMPLATES = {
    '0': ('...........', '...........', '..######...', '..##..##...', '..##..###..',
          '..##..###..', '###.....##.', '###.....##.', '###.....##.', '###.....##.',
          '..#...###..', '..##..###..', '..##..##...', '..##..##...'),
    '1': ('...........', '...........', '.....###...', '.....###...', '...#####...',
          '...#.###...', '.....###...', '.....###...', '.....###...', '.....###...',
          '.....###...', '.....###...', '.....###...', '.....###...'),
    '2': ('...........', '...........', '...######..', '...######..', '.......##..',
          '.......##..', '.......##..', '.......##..', '.....##....', '.....##....',
          '...........', '...........', '...######..', '...######..'),
    '3': ('...........', '...........', '...######..', '...#..###..', '.......##..',
          '.......##..', '.....####..', '.....####..', '.......##..', '.......##..',
          '.......##..', '.......##..', '...##..##..', '...##..##..'),
    '4': ('...........', '...........', '......##...', '......##...', '....####...',
          '....####...', '..##..##...', '..##..##...', '##....##...', '##....##...',
          '....####...', '.....###...', '......##...', '......##...'),
    '5': ('...........', '...........', '...####....', '...####....', '.##........',
          '.##........', '.####......', '.####......', '...#####...', '.....###...',
          '.......##..', '.......##..', '.##..##....', '.##..##....'),
    '6': ('...........', '...........', '....##.....', '....##.....', '..##.......',
          '..##.......', '..##.###...', '..######...', '####..####.', '###...####.',
          '..#.....##.', '..##....##.', '..##..##...', '..##..##...'),
    '7': ('...........', '...........', '.########..', '.########..', '.......##..',
          '.......#...', '.....##....', '.....##....', '.....##....', '.....#.....',
          '...##......', '...##......', '...##......', '...#.......'),
    '9': ('...........', '...........', '..##..##...', '..##..##...', '..#...##...',
          '..#....#...', '.###...###.', '.###..####.', '..########.', '..#######..',
          '......##...', '......##...', '....##.....', '....##.....'),
}


@dataclass(frozen=True)
class HudExemplar:
    """One independently labelled rendered region of an exact captured frame.

    ``left`` is the prompt-text left edge (prompts only): the rendered run is
    centred on the client, so the edge fixes the string's rendered width.
    """

    signature: tuple[int, ...]
    label: str
    left: int | None = None


def _rows(frame):
    """Row views of one exact client frame, or None for any other frame."""
    if frame is None or (frame.width, frame.height) != (CLIENT_WIDTH, CLIENT_HEIGHT):
        return None
    if frame.channels not in (3, 4):
        return None
    stride = frame.width * frame.channels
    if len(frame.pixels) != stride * frame.height:
        return None
    return [frame.pixels[i:i + stride] for i in range(0, len(frame.pixels), stride)]


def _ink_columns(rows, band, predicate):
    x0, y0, x1, y1 = band
    channels = len(rows[0]) // CLIENT_WIDTH
    columns = {}
    for y in range(y0, y1):
        row = rows[y]
        for x in range(x0, x1):
            if predicate(*row[x * channels:x * channels + 3]):
                columns.setdefault(x, set()).add(y)
    return columns


def _glyphs(rows, band, predicate, strength):
    """Centre each ink column run on the fixed band canvas."""
    x0, y0, x1, y1 = band
    channels = len(rows[0]) // CLIENT_WIDTH
    columns = _ink_columns(rows, band, predicate)
    if not columns:
        return []
    xs = sorted(columns)
    runs = []
    current = [xs[0]]
    for x in xs[1:]:
        if x - current[-1] <= 1:
            current.append(x)
        else:
            runs.append(current)
            current = [x]
    runs.append(current)
    out = []
    for run in runs:
        width = run[-1] - run[0] + 1
        if not 3 <= width <= GLYPH_WIDTH:
            continue
        values = {}
        peak = 0
        for y in range(y0, y1):
            row = rows[y]
            for x in range(run[0], run[-1] + 1):
                value = strength(*row[x * channels:x * channels + 3])
                values[(x, y)] = value
                peak = max(peak, value)
        if peak <= 0:
            continue
        threshold = peak * 0.55
        bitmap = [''.join('#' if values[(x, y)] >= threshold else '.'
                          for x in range(run[0], run[-1] + 1)) for y in range(y0, y1)]
        pad = GLYPH_WIDTH - width
        left = pad // 2
        out.append(tuple('.' * left + line + '.' * (pad - left) for line in bitmap))
    return out


def _distance(left, right):
    return sum(1 for a, b in zip(left, right) for ca, cb in zip(a, b) if ca != cb)


def _shifted(bitmap, offset):
    """Slide one glyph bitmap horizontally inside its fixed canvas."""
    if not offset:
        return bitmap
    width = len(bitmap[0])
    if offset > 0:
        return tuple('.' * offset + row[:width - offset] for row in bitmap)
    return tuple(row[-offset:] + '.' * -offset for row in bitmap)


def match_digit(bitmap, templates):
    """Nearest template over a bounded horizontal slide; ambiguous stays unknown.

    A rendered glyph's anti-aliased edge can move its ink bounding box by one
    column, so the comparison allows a small slide instead of rejecting a
    readable digit. The margin is still measured against the best other digit.
    """
    ranked = []
    for digit, template in templates.items():
        best = min(_distance(_shifted(bitmap, offset), template)
                   for offset in range(-DIGIT_MAX_SHIFT, DIGIT_MAX_SHIFT + 1))
        ranked.append((best, digit))
    ranked.sort()
    if not ranked or ranked[0][0] > DIGIT_MAX_DISTANCE:
        return None
    if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < DIGIT_MIN_MARGIN:
        return None
    return ranked[0][1]


def read_digits(frame, band, predicate, strength, templates, *, max_glyphs=MAX_GLYPHS):
    rows = _rows(frame)
    if rows is None:
        return None
    glyphs = _glyphs(rows, band, predicate, strength)
    if not glyphs or len(glyphs) > max_glyphs:
        return None
    digits = []
    for bitmap in glyphs:
        digit = match_digit(bitmap, templates)
        if digit is None:
            return None
        digits.append(digit)
    return int("".join(digits))


def read_score(frame):
    """Rendered HUD points; unknown when any digit is unreadable or ambiguous."""
    return read_digits(frame, SCORE_BAND, _neutral, _neutral_strength, SCORE_TEMPLATES)


def read_reserve(frame):
    """Rendered reserve rounds; unknown when any digit is unreadable."""
    return read_digits(frame, RESERVE_BAND, _reddish, _reddish_strength, RESERVE_TEMPLATES,
                       max_glyphs=3)


def read_clip(frame):
    """Rendered clip rounds, counted from the HUD's one-pip-per-round row.

    A pip is a narrow, tall near-white stroke. A wide or short run of bright
    pixels is scenery or an icon, so an unreadable row stays unknown rather
    than becoming a plausible-looking count.
    """
    rows = _rows(frame)
    if rows is None:
        return None
    x0, y0, x1, y1 = PIP_BAND
    channels = len(rows[0]) // CLIENT_WIDTH
    columns = {}
    for y in range(y0, y1):
        row = rows[y]
        for x in range(x0, x1):
            if _neutral(*row[x * channels:x * channels + 3]):
                columns.setdefault(x, 0)
                columns[x] += 1
    strokes = [x for x in sorted(columns) if columns[x] >= PIP_MIN_ROWS]
    if not strokes:
        return None
    pips = 1
    for previous, x in zip(strokes, strokes[1:]):
        if x - previous > 1:
            pips += 1
    return pips if pips <= MAX_PIPS else None


def signature(frame, band):
    """Bounded normalized ink grid of one rendered band; None for another client."""
    rows = _rows(frame)
    if rows is None:
        return None
    x0, y0, x1, y1 = band
    channels = len(rows[0]) // CLIENT_WIDTH
    width, height = x1 - x0, y1 - y0
    out = []
    for gy in range(SIGNATURE_ROWS):
        top = y0 + height * gy // SIGNATURE_ROWS
        bottom = max(top + 1, y0 + height * (gy + 1) // SIGNATURE_ROWS)
        for gx in range(SIGNATURE_COLUMNS):
            left = x0 + width * gx // SIGNATURE_COLUMNS
            right = max(left + 1, x0 + width * (gx + 1) // SIGNATURE_COLUMNS)
            ink = 0
            for y in range(top, bottom):
                row = rows[y]
                for x in range(left, right):
                    if _neutral(*row[x * channels:x * channels + 3]):
                        ink += 1
            out.append(ink * 255 // ((right - left) * (bottom - top)))
    return tuple(out)


def match_signature(value, exemplars, *, band_signature=signature, max_distance=SIGNATURE_MAX_DISTANCE):
    """Nearest labelled exemplar, or None when unknown or ambiguous.

    Several exemplars may share a label (one rendered string on different
    backgrounds), so the margin is measured against the nearest exemplar of a
    *different* label. Same-label neighbours never make a read ambiguous.
    """
    if value is None or not exemplars:
        return None
    ranked = sorted((sum(abs(a - b) for a, b in zip(value, item.signature)), item.label)
                    for item in exemplars if len(item.signature) == len(value))
    if not ranked or ranked[0][0] > max_distance:
        return None
    best_distance, best_label = ranked[0]
    other = next((distance for distance, label in ranked if label != best_label), None)
    if other is not None and other - best_distance < SIGNATURE_MIN_MARGIN:
        return None
    return best_label


EXEMPLAR_FILE = Path(__file__).with_name("playerbot_hud_exemplars.json")


def load_exemplars():
    """Labelled (name, prompt) exemplars from the committed visual labels."""
    data = json.loads(EXEMPLAR_FILE.read_text(encoding="utf-8"))
    names = tuple(HudExemplar(tuple(item["signature"]), item["label"]) for item in data["name"])
    prompts = tuple(HudExemplar(tuple(item["signature"]), item["label"], item.get("left")) for item in data["prompt"])
    return names, prompts


def read_weapon(frame, exemplars):
    return match_signature(signature(frame, NAME_BAND), exemplars, max_distance=NAME_MAX_DISTANCE)


@dataclass(frozen=True)
class PromptRun:
    ink: int
    glyphs: int
    left: int | None  # band-relative, so the fixed prompt origin is not part of the fingerprint
    right: int | None


def prompt_run(frame) -> PromptRun | None:
    """White ink and glyph-sized components in the prompt band; None for a bad frame."""
    rows = _rows(frame)
    if rows is None:
        return None
    channels = len(rows[0]) // CLIENT_WIDTH
    x0, y0, x1, y1 = PROMPT_BAND
    width, height = x1 - x0, y1 - y0
    lit = bytearray(width * height)
    ink = 0
    for y in range(height):
        row = rows[y0 + y]
        for x in range(width):
            r, g, b = row[(x0 + x) * channels:(x0 + x) * channels + 3]
            if (r * 299 + g * 587 + b * 114) // 1000 >= PROMPT_LUMA and max(r, g, b) - min(r, g, b) <= PROMPT_SATURATION:
                lit[y * width + x] = 1
                ink += 1
    seen = bytearray(width * height)
    glyphs, lefts, rights = 0, [], []
    for start in range(width * height):
        if not lit[start] or seen[start]:
            continue
        seen[start] = 1
        stack, pixels, xs, ys = [start], 0, [], []
        while stack:
            cell = stack.pop()
            pixels += 1
            cx, cy = cell % width, cell // width
            xs.append(cx)
            ys.append(cy)
            for ny in (cy - 1, cy, cy + 1):
                for nx in (cx - 1, cx, cx + 1):
                    if 0 <= nx < width and 0 <= ny < height:
                        other = ny * width + nx
                        if lit[other] and not seen[other]:
                            seen[other] = 1
                            stack.append(other)
        box_w, box_h = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        if (pixels >= PROMPT_GLYPH_MIN_PIXELS and PROMPT_GLYPH_MIN_HEIGHT <= box_h <= PROMPT_GLYPH_MAX_HEIGHT
                and box_w <= PROMPT_GLYPH_MAX_WIDTH):
            glyphs += 1
            lefts.append(min(xs))
            rights.append(max(xs))
    return PromptRun(ink, glyphs, min(lefts) if lefts else None, max(rights) if rights else None)


def read_prompt(frame, exemplars):
    """Rendered interaction prompt label, or ``None`` when unknown.

    ``None`` is never "no prompt": a band with white text that matches no
    labelled prompt edge is unknown, and so is a faded render. Only a band with no
    white ink at all reads ``"none"``, and only when a labelled ``none`` exists.
    """
    if not exemplars:
        return None
    run = prompt_run(frame)
    if run is None:
        return None
    if run.ink == 0:
        return "none" if any(item.label == "none" for item in exemplars) else None
    if run.glyphs < PROMPT_MIN_GLYPHS or run.right is None or run.right < PROMPT_MIN_RIGHT:
        return None
    labels = {item.label for item in exemplars
              if item.left is not None and abs(run.left - item.left) <= PROMPT_EDGE_TOLERANCE}
    return labels.pop() if len(labels) == 1 else None


def shop_labels(frame, *, weapon_exemplars=(), prompt_exemplars=(), room=None, crossed=False):
    """Visible shopping labels for ``ShopView.from_labels``; unknown keys stay absent.

    ``room`` is a scene-recognition result supplied by the caller, never a probe.
    An unknown prompt is omitted so the route cannot mistake it for ``none``.
    """
    labels = {}
    prompt = read_prompt(frame, prompt_exemplars)
    if prompt is not None:
        labels["shop_prompt"] = prompt
    for key, value in (("visible_score", read_score(frame)),
                       ("equipped", read_weapon(frame, weapon_exemplars)),
                       ("clip", read_clip(frame)),
                       ("reserve", read_reserve(frame))):
        if value is not None:
            labels[key] = value
    return labels
