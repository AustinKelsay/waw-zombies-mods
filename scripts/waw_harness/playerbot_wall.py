"""Static-scenery recognition of a Nacht wall-buy chalk outline.

This is a rendered-frame landmark like the Station facade: it consumes only
pixels and returns a coarse alignment cue. It never outputs an engine
coordinate, never steers aim and never identifies which gun is on the wall.
The exact item and price come from the rendered prompt alone.
"""
from __future__ import annotations

from dataclasses import dataclass

# Excludes the HUD, the held gun and the top of the frame.
WALL_REGION = (.02, .14, .98, .68)
# A stock wall-buy outline is a thin, wide, sparse near-white stroke drawing.
TOLERANCE = {"luminance": 170, "saturation": 60, "aspect": [2.5, 12.0],
             "height_fraction": [.008, .12], "fill": [.04, .60], "min_pixels": 30}


@dataclass(frozen=True)
class WallScene:
    recognized: bool
    lit_pixels: int = 0
    aspect: float = 0.0
    fill: float = 0.0
    relative_height: float = 0.0
    center: float = 0.5
    bounds: tuple[int, int, int, int] | None = None


def _rows(frame):
    if frame is None or frame.channels not in (3, 4) or frame.width <= 0 or frame.height <= 0:
        return None
    stride = frame.width * frame.channels
    if len(frame.pixels) != stride * frame.height:
        return None
    return [frame.pixels[i:i + stride] for i in range(0, len(frame.pixels), stride)]


def wall_scene(frame) -> WallScene:
    """Recognize one thin near-white outline; a large bright area is not one."""
    rows = _rows(frame)
    if rows is None:
        return WallScene(False)
    channels = frame.channels
    x0, x1 = int(frame.width * WALL_REGION[0]), int(frame.width * WALL_REGION[2])
    y0, y1 = int(frame.height * WALL_REGION[1]), int(frame.height * WALL_REGION[3])
    xs, ys = [], []
    for y in range(y0, y1):
        row = rows[y]
        for x in range(x0, x1):
            r, g, b = row[x * channels:x * channels + 3]
            if (r * 299 + g * 587 + b * 114) // 1000 >= TOLERANCE["luminance"] \
                    and max(r, g, b) - min(r, g, b) <= TOLERANCE["saturation"]:
                xs.append(x)
                ys.append(y)
    if len(xs) < TOLERANCE["min_pixels"]:
        return WallScene(False, lit_pixels=len(xs))
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    width, height = right - left + 1, bottom - top + 1
    aspect = width / height
    fill = len(xs) / (width * height)
    relative_height = height / frame.height
    recognized = all(lo <= value <= hi for value, (lo, hi) in (
        (aspect, TOLERANCE["aspect"]),
        (relative_height, TOLERANCE["height_fraction"]),
        (fill, TOLERANCE["fill"])))
    return WallScene(recognized, len(xs), aspect, fill, relative_height,
                     (left + right) / 2 / frame.width, (left, top, right, bottom))


def wall_visible(frame) -> bool:
    return wall_scene(frame).recognized


def wall_approach_cue(scene: WallScene) -> bool:
    """A recognized outline, or a close partly cropped one, permits an approach."""
    if scene.recognized:
        return True
    return (scene.lit_pixels >= TOLERANCE["min_pixels"]
            and 1.5 <= scene.aspect <= 20.0
            and .008 <= scene.relative_height <= .30
            and .02 <= scene.fill <= .75)
