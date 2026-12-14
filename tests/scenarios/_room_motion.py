"""Check the pixels inside each moving fixture in the centred room_tone_* shots.

The game bridge reports mover positions even if the visible part is behind
the wall. Compare what the camera saw with the still wall on either side.
"""

import subprocess
from pathlib import Path


# Centre crop after normalising the frame height. These windows belong to
# the floor positions and camera angles in living_stations.film_room.
SIDE = 160
WALL = ((6, 62, 22, 100), (138, 62, 154, 100))
# The aisle camera in Verrückt sees a bright edge at x=146. Sample the
# same area of flat plaster just inside the trim on both sides of the tube.
WARD_WALL = ((18, 62, 34, 100), (124, 62, 140, 100))
# Each entry is a rectangle (left, top, right, bottom) and a minimum count
# of pixels whose luma changes by more than 55 levels during the cycle.
WINDOWS = {
    "prototype": {
        "fan_nw": ((53, 53, 80, 80), 80),
        "fan_ne": ((80, 53, 107, 80), 80),
        "fan_sw": ((53, 80, 80, 107), 80),
        "fan_se": ((80, 80, 107, 107), 80),
        "damper": ((56, 111, 105, 135), 95),
    },
    "asylum": {"tube": ((49, 68, 106, 81), 200), "contacts": ((60, 42, 100, 58), 45)},
    # Track the falling bead down the centre, stopping above the lip. The
    # crown rises on impact, so sample its two sides outside the fall.
    "sumpf": {
        "spout": ((85, 43, 92, 77), 10),
        "funnel": ((85, 77, 92, 97), 10),
        "splash_left": ((72, 92, 85, 108), 4),
        "splash_right": ((92, 92, 104, 108), 4),
    },
    "factory": {
        "hand": ((14, 4, 61, 49), 12),
        "cap": ((97, 2, 150, 50), 28),
        "wheel": ((30, 50, 120, 134), 100),
        "band": ((59, 135, 95, 154), 80),
    },
}


def read_clip(path: Path) -> list[bytes]:
    """Decode only the fixture. Bound output to the recorder's 90 seconds at 30 fps."""
    raw = subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-threads", "1", "-filter_threads", "1",
        "-i", str(path), "-vf", f"scale=-2:432:flags=area,crop={SIDE}:{SIDE},format=gray",
        "-frames:v", "2700", "-fps_mode", "passthrough", "-f", "rawvideo", "-",
    ], stdout=subprocess.PIPE, check=True, timeout=60).stdout
    size = SIDE * SIDE
    if len(raw) < 2 * size or len(raw) % size:
        raise ValueError("Expected at least two complete frames of the room fixture")
    return [raw[start:start + size] for start in range(0, len(raw), size)]


def _region(frames, rect):
    left, top, right, bottom = rect
    return [
        b"".join(frame[y * SIDE + left:y * SIDE + right] for y in range(top, bottom))
        for frame in frames
    ]


def _changes(region):
    return sum(max(pixel) - min(pixel) > 55 for pixel in zip(*region))


def _drop_travel(frames: list[bytes]) -> tuple[int, int]:
    """Track the bottom of the bright bead. A clear frame separates falls."""
    left, top, right, _ = WINDOWS["sumpf"]["spout"][0]
    bottom = WINDOWS["sumpf"]["funnel"][0][3]
    region = _region(frames, (left, top, right, bottom))
    background = bytes(map(min, zip(*region)))
    width = right - left
    high = low = None
    fall = rise = 0
    for frame in region:
        rows = [i // width for i, (value, base) in enumerate(zip(frame, background)) if value - base > 55]
        if len(rows) < 7:
            high = low = None
            continue
        # Ignore isolated compression noise just below the bead.
        edge = rows[-2]
        # Compare travel over a whole pass, even if each step is subpixel.
        if high is None:
            high = low = edge
        high = min(high, edge)
        low = max(low, edge)
        fall = max(fall, edge - high)
        rise = max(rise, low - edge)
    return fall, rise


def measure(short: str, frames: list[bytes]) -> dict[str, int]:
    """Measure each part independently so a turning wheel cannot hide a stuck cap."""
    wall = WARD_WALL if short == "asylum" else WALL
    counts = {"wall": sum(_changes(_region(frames, rect)) for rect in wall)}
    for name, (rect, _) in WINDOWS[short].items():
        region = _region(frames, rect)
        counts[name] = _changes(region)
        if name == "tube":
            # A fade to black at the end of a recording is not a relay cycle.
            mean = [sum(frame) // len(frame) for frame in region]
            low = mean.index(min(mean))
            counts["recovery"] = min(max(mean[:low + 1]), max(mean[low:])) - mean[low]
    if short == "sumpf":
        counts["fall_px"], counts["rise_px"] = _drop_travel(frames)
    return counts


def visible(short: str, counts: dict[str, int]) -> dict[str, bool]:
    # A screen flash or camera jump will also move the comparison patches.
    checks = {"wall_steady": counts["wall"] < 120}
    for name, (_, minimum) in WINDOWS[short].items():
        checks[name + "_visible"] = counts[name] >= minimum
    if short == "asylum":
        checks["tube_relights"] = counts["recovery"] >= 50
    if short == "sumpf":
        checks["drops_fall"] = counts["fall_px"] >= 5
        checks["drops_only_fall"] = counts["rise_px"] < 5
    return checks
