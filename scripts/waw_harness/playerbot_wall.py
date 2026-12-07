"""Static-scenery recognition of a Nacht wall-buy chalk outline (#253).

This is a rendered-frame landmark like the Station facade: it consumes only
pixels and returns a coarse alignment cue. It never outputs an engine
coordinate, never steers aim and never identifies which gun is on the wall.
The exact item and price come from the rendered prompt alone.

A chalk outline is one thin, near-white stroke that runs across the scenery.
Bright scenery (windows, sky, lamps, pale walls) is a filled blob, so the rule
looks at connected components of near-white samples: an outline component is
large, sparse (low fill of its bounding box) and thin (few lit samples per unit
of its extent). The 1280x720 frame is sampled on a 4-pixel grid to keep the
per-frame cost bounded; the reader runs off the control loop.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

# Excludes the HUD, the held gun and the top of the frame.
WALL_REGION = (.02, .14, .98, .68)
STEP = 4
LUMA_MIN = 225
SATURATION_MAX = 25
# Fitted on the labelled capture-3 outlines (f069 frame, video f_0157, f_0158)
# and checked for false positives on all 1154 captured frames (none). The
# fitted values sit well inside the observed margins; see the validation report.
OUTLINE = {"min_pixels": 800, "min_extent": 120, "max_fill": .45, "max_thinness": 16.0}
APPROACH = {"min_pixels": 300, "max_fill": .45, "max_thinness": 16.0}


@dataclass(frozen=True)
class WallScene:
    recognized: bool
    lit_pixels: int = 0
    aspect: float = 0.0
    fill: float = 0.0
    relative_height: float = 0.0
    center: float = 0.5
    bounds: tuple[int, int, int, int] | None = None
    thinness: float = 0.0


def _rows(frame):
    if frame is None or frame.channels not in (3, 4) or frame.width <= 0 or frame.height <= 0:
        return None
    stride = frame.width * frame.channels
    if len(frame.pixels) != stride * frame.height:
        return None
    return [frame.pixels[i:i + stride] for i in range(0, len(frame.pixels), stride)]


def _components(frame, rows):
    """8-connected components of near-white samples in the scenery region."""
    channels = frame.channels
    x0, x1 = int(frame.width * WALL_REGION[0]), int(frame.width * WALL_REGION[2])
    y0, y1 = int(frame.height * WALL_REGION[1]), int(frame.height * WALL_REGION[3])
    xs = list(range(x0, x1, STEP))
    ys = list(range(y0, y1, STEP))
    cols, grid_rows = len(xs), len(ys)
    lit = bytearray(cols * grid_rows)
    for gy, y in enumerate(ys):
        row = rows[y]
        for gx, x in enumerate(xs):
            r, g, b = row[x * channels:x * channels + 3]
            if min(r, g, b) >= LUMA_MIN and max(r, g, b) - min(r, g, b) <= SATURATION_MAX:
                lit[gy * cols + gx] = 1
    seen = bytearray(cols * grid_rows)
    out = []
    for start in range(cols * grid_rows):
        if not lit[start] or seen[start]:
            continue
        seen[start] = 1
        queue = deque([start])
        cells = []
        while queue:
            cell = queue.popleft()
            cells.append(cell)
            cx, cy = cell % cols, cell // cols
            for ny in (cy - 1, cy, cy + 1):
                if not 0 <= ny < grid_rows:
                    continue
                for nx in (cx - 1, cx, cx + 1):
                    if 0 <= nx < cols:
                        other = ny * cols + nx
                        if lit[other] and not seen[other]:
                            seen[other] = 1
                            queue.append(other)
        xs_c = [c % cols for c in cells]
        ys_c = [c // cols for c in cells]
        left, right = xs[min(xs_c)], xs[max(xs_c)] + STEP - 1
        top, bottom = ys[min(ys_c)], ys[max(ys_c)] + STEP - 1
        width, height = right - left + 1, bottom - top + 1
        pixels = len(cells) * STEP * STEP
        out.append({"pixels": pixels, "bounds": (left, top, right, bottom), "width": width,
                    "height": height, "fill": min(1.0, pixels / (width * height)),
                    "thinness": pixels / (width + height)})
    return out


def _scene(frame, component, recognized):
    left, top, right, bottom = component["bounds"]
    return WallScene(recognized, component["pixels"], component["width"] / component["height"],
                     component["fill"], component["height"] / frame.height,
                     (left + right) / 2 / frame.width, component["bounds"], component["thinness"])


def wall_scene(frame) -> WallScene:
    """Recognize one chalk outline: a large, sparse, thin near-white stroke."""
    rows = _rows(frame)
    if rows is None:
        return WallScene(False)
    components = _components(frame, rows)
    best = None
    for component in components:
        ok = (component["pixels"] >= OUTLINE["min_pixels"]
              and max(component["width"], component["height"]) >= OUTLINE["min_extent"]
              and component["fill"] <= OUTLINE["max_fill"]
              and component["thinness"] <= OUTLINE["max_thinness"])
        if ok and (best is None or component["pixels"] > best["pixels"]):
            best = component
    if best is not None:
        return _scene(frame, best, True)
    # Otherwise report the largest sparse thin stroke, for the approach cue only.
    candidates = [c for c in components if c["fill"] <= APPROACH["max_fill"]
                  and c["thinness"] <= APPROACH["max_thinness"]]
    if not candidates:
        return WallScene(False)
    return _scene(frame, max(candidates, key=lambda c: c["pixels"]), False)


def wall_visible(frame) -> bool:
    return wall_scene(frame).recognized


def wall_approach_cue(scene: WallScene) -> bool:
    """A recognized outline, or a close partly cropped stroke, permits an approach.

    A partial stroke is only a cue to keep moving toward the scenery; it never
    certifies a purchase, which still needs the rendered prompt.
    """
    if scene.recognized:
        return True
    return (scene.lit_pixels >= APPROACH["min_pixels"]
            and scene.fill <= APPROACH["max_fill"]
            and scene.thinness <= APPROACH["max_thinness"])
