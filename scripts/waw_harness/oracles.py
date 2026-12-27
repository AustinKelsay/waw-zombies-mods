"""Pure visual and metric oracles for live scenarios (TH-T4, #141).

Everything here works on decoded ``capture.Image`` objects or on agent probe/trace fields,
so each oracle runs offline in milliseconds (``tests/test_waw_oracles.py``):

- ``perk_icon_lane_region`` / ``hud_region_check``: the bottom-left perk icon lane, compared
  against an empty-HUD negative control frame (#129).
- ``save_label_expiry``: visible movement of the right-aligned STATUS text when INVULN expires.
- ``center_region`` / ``detail_loss`` / ``burst_metrics``: how much of the screen centre a
  burst of frames loses to FX (dust hides edges, so gradient energy drops). Camera shake
  moves edges but keeps their energy, so shake alone does not read as obscuration (#122).
- ``weapon_swap_metrics``: swap count and recovery time from the agent's run-length
  ``trace weapon`` timeline (#122).
- ``jump_clearance``: apex height from ``trace origin`` above a zombie's head (#120/#121).
- ``jump_trace_complete`` / ``diagnose_jump``: was the whole flight sampled, and which #121
  hypothesis the ``LIGHTWEIGHT_JUMP`` telemetry of that jump supports.
- ``parse_icon_list`` / ``parse_door_list`` / ``parse_ai``: probe field parsers.
- ``hellhound_gait_check``: a moving Hellhound's limbs must change pose relative to its torso;
  a bind-pose dog sliding or growing on screen fails (#123, TH-T6).
- ``elemental_fx_check``: Acid (green) vs Cryo (white-blue) FX colour signature on the host's
  and the client's view of the same shot (#131, TH-T6).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Sequence

from waw_harness.capture import Image, region_diff

TICK_MS = 50  # the agent samples every wait( 0.05 )
VIRTUAL_H = 480  # WaW HUD virtual height; the 1280x720 client scales it by 1.5
ZOMBIE_HEAD_HEIGHT = 72  # standing zombie: origin (feet) to top of head, in world units

# Stock/ADR-0004 perk icon layout: x = slot * 30, y = -70, 24x24, bottom-left aligned.
PERK_ICON_STEP = 30
PERK_ICON_SIZE = 24
PERK_ICON_Y = -70


# --------------------------------------------------------------------------------------
# Regions
# --------------------------------------------------------------------------------------


def perk_icon_lane_region(
    client_origin: tuple[int, int], client_size: tuple[int, int], slots: int = 4, pad: int = 6
) -> tuple[int, int, int, int]:
    """Screen rect covering perk icon slots ``0..slots-1`` (bottom-left HUD lane).

    ``horzAlign left`` / ``vertAlign bottom`` anchor to the client's left and bottom edges;
    virtual units scale by ``client_h / 480``.
    """
    (ox, oy), (w, h) = client_origin, client_size
    scale = h / VIRTUAL_H
    lane_w = int(round(scale * (PERK_ICON_STEP * (slots - 1) + PERK_ICON_SIZE))) + 2 * pad
    icon_bottom = h + int(round(scale * PERK_ICON_Y))  # y = -70 is the icon's bottom edge
    icon_h = int(round(scale * PERK_ICON_SIZE))
    y0 = max(0, icon_bottom - icon_h - pad)
    return ox, oy + y0, min(w, lane_w), min(h - y0, icon_h + 2 * pad)


def perk_icon_slot_region(
    client_origin: tuple[int, int], client_size: tuple[int, int], slot: int, pad: int = 3
) -> tuple[int, int, int, int]:
    (ox, oy), (w, h) = client_origin, client_size
    scale = h / VIRTUAL_H
    x0 = int(round(scale * PERK_ICON_STEP * slot)) - pad
    size = int(round(scale * PERK_ICON_SIZE)) + 2 * pad
    y0 = h + int(round(scale * PERK_ICON_Y)) - int(round(scale * PERK_ICON_SIZE)) - pad
    return ox + max(0, x0), oy + max(0, y0), size, size


def center_region(client_origin: tuple[int, int], client_size: tuple[int, int], frac: float = 0.4) -> tuple[int, int, int, int]:
    (ox, oy), (w, h) = client_origin, client_size
    rw, rh = int(w * frac), int(h * frac)
    return ox + (w - rw) // 2, oy + (h - rh) // 2, rw, rh


def to_local(region: tuple[int, int, int, int], within: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """``region`` (root coords) relative to an image captured at ``within`` (root coords)."""
    return region[0] - within[0], region[1] - within[1], region[2], region[3]


# --------------------------------------------------------------------------------------
# HUD region oracle (#129)
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RegionCheck:
    changed_fraction: float
    mean_abs: float
    min_changed: float

    @property
    def drawn(self) -> bool:
        return self.changed_fraction >= self.min_changed

    def as_dict(self) -> dict:
        d = asdict(self)
        d["drawn"] = self.drawn
        d["changed_fraction"] = round(self.changed_fraction, 4)
        d["mean_abs"] = round(self.mean_abs, 2)
        return d


def hud_region_check(
    negative: Image, candidate: Image, region: tuple[int, int, int, int] | None = None,
    *, min_changed: float = 0.08, threshold: int = 24,
) -> RegionCheck:
    """Compare a HUD region against its empty-HUD negative control.

    ``drawn`` is true when at least ``min_changed`` of the region's pixels moved by more
    than ``threshold`` on some channel, i.e. something was painted over the control.
    """
    diff = region_diff(negative, candidate, region, threshold=threshold)
    return RegionCheck(diff.changed_fraction, diff.mean_abs, min_changed)


@dataclass(frozen=True)
class SaveLabelCheck:
    shift: float
    suffix_ink: float
    remaining_ink: float
    fixed_overlap: float
    shifted_overlap: float

    @property
    def passed(self) -> bool:
        return (self.suffix_ink >= 32 and self.remaining_ink >= 100
                and self.shifted_overlap >= 0.60 and self.fixed_overlap < 0.50)


def save_label_expiry(protected: Image, expired: Image) -> SaveLabelCheck:
    """Look for the same cyan STATUS text moving right by the width of ' | INVULN'.

    The probe verifies the exact wording. This checks that the client actually
    drew both states. The camera faces the same dark wall in both frames. All
    distances and ink areas use WaW's 480-high virtual canvas.
    """
    if (protected.width, protected.height) != (expired.width, expired.height):
        raise ValueError("Save frames must have the same client size")
    scale = protected.height / VIRTUAL_H

    def ink(frame: Image) -> set[tuple[int, int]]:
        pixels = set()
        for y in range(round(47 * scale), round(65 * scale)):
            for x in range(1, min(frame.width, round(240 * scale)) + 1):
                r, g, b = frame.pixel(frame.width - x, y)[:3]
                if b >= 137 and b - r >= 40 and g - r >= 26 and b >= g - 9:
                    pixels.add((x, y))
        return pixels

    before, after = ink(protected), ink(expired)
    # x is measured from the right edge. Ignore strokes shifted into the
    # margin when comparing the rest of the line with the shortened text.
    margin = round(9 * scale)

    def overlap(dx: int) -> float:
        moved = {(x - dx, y) for x, y in before if x - dx >= margin}
        return len(moved & after) / max(1, len(moved | after))

    # The suffix measured 61 pixels at 600p and 74 at 720p. Allow for
    # integer glyph placement and font rasterization on other clients.
    best, dx = max((overlap(i), i) for i in range(round(42 * scale), round(56 * scale) + 1))
    suffix = sum(x <= 50 * scale for x, _ in before)
    return SaveLabelCheck(dx / scale, suffix / scale**2, len(after) / scale**2, overlap(0), best)


# --------------------------------------------------------------------------------------
# Burst / obscuration oracle (#122)
# --------------------------------------------------------------------------------------


def powerup_text_lines(image: Image) -> list[tuple[int, int]]:
    """Find distinct lines of white text in the centre of the Der Riese pickup frames.

    Stock Max Ammo slides from y=290 to 270 in 480-high HUD space. Include a
    line above it and ignore the bright pickup flash and thin weapon edges.
    Return inclusive row spans in image pixels for the evidence bundle.
    """
    scale = image.height / VIRTUAL_H
    middle, radius = image.width // 2, round(120 * scale)
    spans = []
    for y in range(round(250 * scale), round(316 * scale)):
        white = 0
        for x in range(max(0, middle - radius), min(image.width, middle + radius)):
            rgb = image.pixel(x, y)[:3]
            if min(rgb) >= 135 and max(rgb) - min(rgb) <= 18:
                white += 1
        if white > 135 * scale:
            return []  # Pickup glow fills most of the line.
        if white < 10 * scale:
            continue
        if spans and y - spans[-1][1] <= round(scale):
            spans[-1] = (spans[-1][0], y)
        else:
            spans.append((y, y))
    return [(top, bottom) for top, bottom in spans if 7 * scale <= bottom - top + 1 <= 19 * scale]


def _luma_rows(image: Image, region: tuple[int, int, int, int] | None, step: int) -> list[list[float]]:
    if region is None:
        x, y, w, h = 0, 0, image.width, image.height
    else:
        x, y, w, h = region
        x, y = max(0, x), max(0, y)
        w, h = min(image.width - x, w), min(image.height - y, h)
    c = image.channels
    rows = []
    for r in range(y, y + h, step):
        row = image.rows[r]
        if c == 1:
            rows.append([float(row[px]) for px in range(x, x + w, step)])
        else:
            rows.append([0.299 * row[px * c] + 0.587 * row[px * c + 1] + 0.114 * row[px * c + 2] for px in range(x, x + w, step)])
    return rows


def gradient_energy(image: Image, region: tuple[int, int, int, int] | None = None, step: int = 2) -> float:
    """Mean absolute horizontal + vertical luma gradient (edge/detail content)."""
    rows = _luma_rows(image, region, step)
    total = 0.0
    n = 0
    for r in range(len(rows) - 1):
        row, below = rows[r], rows[r + 1]
        for i in range(len(row) - 1):
            total += abs(row[i + 1] - row[i]) + abs(below[i] - row[i])
            n += 1
    return total / n if n else 0.0


def mean_luma(image: Image, region: tuple[int, int, int, int] | None = None, step: int = 2) -> float:
    rows = _luma_rows(image, region, step)
    count = sum(len(r) for r in rows)
    return sum(sum(r) for r in rows) / count if count else 0.0


def detail_loss(baseline: Image, frame: Image, region: tuple[int, int, int, int] | None = None, step: int = 2) -> float:
    """``1 - E(frame) / E(baseline)`` clipped to [0, 1]: 0 = as detailed as the baseline."""
    base = gradient_energy(baseline, region, step)
    if base <= 0:
        return 0.0
    return max(0.0, min(1.0, 1.0 - gradient_energy(frame, region, step) / base))


@dataclass(frozen=True)
class BurstMetrics:
    samples: tuple[tuple[float, float, float], ...]  # (t since first frame s, detail_loss, luma delta)
    over: float
    interval_s: float

    @property
    def peak(self) -> float:
        return max((s[1] for s in self.samples), default=0.0)

    @property
    def frames_over(self) -> int:
        return sum(1 for s in self.samples if s[1] >= self.over)

    @property
    def obscured_s(self) -> float:
        """Span from the first to the last frame at/over ``over`` (plus one interval), 0 if none."""
        hits = [s[0] for s in self.samples if s[1] >= self.over]
        return (hits[-1] - hits[0] + self.interval_s) if hits else 0.0

    def as_dict(self) -> dict:
        return {
            "peak_detail_loss": round(self.peak, 3),
            "frames_over": self.frames_over,
            "obscured_s": round(self.obscured_s, 3),
            "over": self.over,
            "samples": [[round(t, 3), round(d, 3), round(l, 1)] for t, d, l in self.samples],
        }


def burst_metrics(
    baseline: Image, frames: list[tuple[float, Image]], region: tuple[int, int, int, int] | None = None,
    *, over: float = 0.5, interval_s: float = 0.1, step: int = 2,
) -> BurstMetrics:
    """Per-frame centre obscuration for ``frames`` = [(t_mono, image), ...] against ``baseline``."""
    if not frames:
        return BurstMetrics((), over, interval_s)
    t0 = frames[0][0]
    base_luma = mean_luma(baseline, region, step)
    samples = tuple(
        (t - t0, detail_loss(baseline, img, region, step), mean_luma(img, region, step) - base_luma) for t, img in frames
    )
    return BurstMetrics(samples, over, interval_s)


# --------------------------------------------------------------------------------------
# Agent trace oracles
# --------------------------------------------------------------------------------------


def parse_runs(runs: str) -> list[tuple[str, int, int]]:
    """``kar98k@0+2,bz_war_club@2+3`` -> [("kar98k", 0, 2), ("bz_war_club", 2, 3)]."""
    out = []
    if not runs or runs == "-":
        return out
    for part in runs.split(","):
        name, _, span = part.rpartition("@")
        start, _, length = span.partition("+")
        out.append((name, int(start), int(length)))
    return out


def gauntlet_badge(label: str, cycle: int, stage: int, directive_ids: str, destination: str) -> str:
    """Predict the 48-character HUD badge from the separate Stage and Directive events."""
    prefix = f"C{cycle} S{stage}"
    if directive_ids != "none":
        prefix += " " + directive_ids.replace("_", " ").replace(",", "+").upper()
    if destination == "Nacht der Untoten" and len(f"{prefix} | Next: {destination}") > 48:
        destination = "Nacht"
    text = f"{prefix} | Next: {destination}"
    if len(text) > 48:
        text = f"{prefix} > {destination}"
    full = f"{label} - {text}"
    return full if len(full) <= 48 or directive_ids == "none" else text


def weapon_swap_metrics(runs: str, primary: str, tick_ms: int = TICK_MS) -> dict:
    """Swaps and recovery for one melee: how long the held weapon was not ``primary``.

    ``recovery_ms`` runs from the first tick off ``primary`` to the first tick back on it
    (``None`` if it never came back inside the trace).
    """
    timeline = parse_runs(runs)
    swaps = max(0, len(timeline) - 1)
    off = [(name, start, length) for name, start, length in timeline if name != primary]
    first_off = off[0][1] if off else None
    back_on = None
    if first_off is not None:
        for name, start, _ in timeline:
            if name == primary and start > first_off:
                back_on = start
                break
    off_ticks = sum(length for _, _, length in off)
    seen = [name for name, _, _ in timeline]
    return {
        "swaps": swaps,
        "weapons": seen,
        "off_primary_ticks": off_ticks,
        "first_off_tick": first_off,
        "back_on_tick": back_on,
        "recovery_ms": None if first_off is None or back_on is None else (back_on - first_off) * tick_ms,
        "ends_on_primary": bool(timeline) and timeline[-1][0] == primary,
    }


def jump_clearance(trace: dict, zombie_z: float, head_height: float = ZOMBIE_HEAD_HEIGHT) -> dict:
    """Apex height of a jump (player origin = feet) and its clearance over a zombie's head."""
    z0, zmax = int(trace["z0"]), int(trace["zmax"])
    apex_above_zombie = zmax - zombie_z
    return {
        "z0": z0,
        "zmax": zmax,
        "jump_height": zmax - z0,
        "zombie_z": zombie_z,
        "head_z": zombie_z + head_height,
        "apex_above_head": apex_above_zombie - head_height,
        "clears_head": apex_above_zombie > head_height,
        "air_ticks": int(trace.get("air_ticks", "0")),
    }


def jump_trace_complete(trace: dict) -> bool:
    """The sampler saw the ground before and after the flight, so ``zmax`` is the real apex."""
    first, last = int(trace.get("air_first", "-1")), int(trace.get("air_last", "-1"))
    return int(trace.get("air_ticks", "0")) > 0 and first > 0 and last < int(trace["ticks"]) - 1


# Measured on the rig (2026-11-30): the next move cuts an upward SetVelocity to about 300 u/s, so a
# 3x jump (launch 433 u/s, #387) needs corrections. Downward speed is not cut.
JUMP_ENGINE_UP_CAP = 300
JUMP_MAX_FIXES = 12  # the shipped correction bound
JUMP_APEX_SHORTFALL = 2  # 115u of the 117u target counts as reached (a 4x build measured 154-155u of 156u)
# #195: the script's ``vz1`` read can land one 0.05 s tick late when the agent's loop misses a frame, so it
# reads one more tick of gravity (40 u/s at 800). That late read is tolerated only when the apex still
# reached the target; a boost that never applied also leaves the apex near the stock 39u, so it still fails.
JUMP_LATE_READ_TICKS = 1


def diagnose_jump(fields: dict, trace_apex: int, *, tolerance: int = 12) -> list[str]:
    """#121 findings for one ``LIGHTWEIGHT_JUMP`` event (empty: boost, apex, and trace all agree).

    ``vz1`` is the speed the script read one 0.05 s tick after its ``SetVelocity``: a boost reads
    ``min(boost, engine cap) - gravity * 0.05``. Corrections of a capped boost are expected, and are
    a finding only when the apex is still too low. A ``vz1`` read one tick late (one more tick of
    gravity) is no finding when the apex reached the target (``JUMP_LATE_READ_TICKS``, #195).
    """
    value = {k: int(fields.get(k, "0")) for k in ("apex", "target", "rise0", "boost", "vz1", "fixes", "air_tick", "gravity")}
    gravity = value["gravity"] or 800
    out = []
    if gravity != 800:
        out.append("gravity_not_800")
    if value["air_tick"] > 2 or value["rise0"] > 24:
        out.append("late_application")
    too_low = value["apex"] < value["target"] - JUMP_APEX_SHORTFALL
    tick_loss = gravity * TICK_MS / 1000
    floor = min(value["boost"], JUMP_ENGINE_UP_CAP) - tick_loss - 30
    late_read = not too_low and value["vz1"] >= floor - JUMP_LATE_READ_TICKS * tick_loss
    lost_at_once = value["vz1"] < floor and not late_read
    if lost_at_once:
        out.append("setvelocity_lost_at_once")
    elif value["fixes"] > 0 and (too_low or value["boost"] <= JUMP_ENGINE_UP_CAP):
        out.append("boost_lost_later")
    if too_low:
        out.append("apex_below_target")
        if value["fixes"] >= JUMP_MAX_FIXES:
            out.append("corrections_exhausted")
        if not lost_at_once and value["fixes"] == 0:
            out.append("clean_boost_but_low")
    if abs(trace_apex - value["apex"]) > tolerance:
        out.append("trace_disagrees_with_script")
    return out


# --------------------------------------------------------------------------------------
# Probe field parsers
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PerkIcon:
    key: str
    shader: str
    x: int
    y: int

    @property
    def slot(self) -> int:
        return self.x // PERK_ICON_STEP


def parse_icon_list(value: str) -> list[PerkIcon]:
    if not value or value == "-":
        return []
    icons = []
    for item in value.split(","):
        key, shader, x, y = item.split(":")
        icons.append(PerkIcon(key, shader, int(x), int(y)))
    return icons


def icon_layout_problems(icons: list[PerkIcon]) -> list[str]:
    """Duplicate keys, two icons in one slot, or icons off the stock lane."""
    problems = []
    keys = [i.key for i in icons]
    for key in sorted({k for k in keys if keys.count(k) > 1}):
        problems.append(f"duplicate key {key}")
    xs = [i.x for i in icons]
    for x in sorted({x for x in xs if xs.count(x) > 1}):
        problems.append(f"two icons at x={x}")
    for icon in icons:
        if icon.y != PERK_ICON_Y or icon.x % PERK_ICON_STEP:
            problems.append(f"{icon.key} off lane at ({icon.x},{icon.y})")
    return problems


@dataclass(frozen=True)
class Blocker:
    x: int
    y: int
    kind: str  # door | elec | debris
    open: bool
    cost: int


def parse_door_list(value: str) -> list[Blocker]:
    if not value or value == "-":
        return []
    out = []
    for item in value.split(","):
        x, y, kind, is_open, cost = item.split("/")
        out.append(Blocker(int(x), int(y), kind, is_open == "1", int(cost)))
    return out


def parse_debris_list(value: str) -> list[Blocker]:
    if not value or value == "-":
        return []
    out = []
    for item in value.split(","):
        x, y, cost = item.split("/")
        out.append(Blocker(int(x), int(y), "debris", False, int(cost)))
    return out


def nearest_blocker(blockers: list[Blocker], x: float, y: float) -> Blocker | None:
    return min(blockers, key=lambda b: (b.x - x) ** 2 + (b.y - y) ** 2, default=None)


@dataclass(frozen=True)
class ZombieSample:
    x: int
    y: int
    z: int
    health: int


def parse_ai(fields: dict[str, str]) -> list[ZombieSample]:
    """``probe ai`` -> up to 4 live zombies (``z0=x,y,z/health`` ...)."""
    out = []
    for i in range(4):
        raw = fields.get(f"z{i}")
        if not raw:
            continue
        pos, _, health = raw.partition("/")
        x, y, z = (int(v) for v in pos.split(","))
        out.append(ZombieSample(x, y, z, int(health)))
    return out


def parse_vec(value: str) -> tuple[int, int, int]:
    x, y, z = (int(v) for v in value.split(","))
    return x, y, z


# --------------------------------------------------------------------------------------
# Hellhound gait oracle (#123)
# --------------------------------------------------------------------------------------

GAIT_MIN_FRAMES = 3
GAIT_MIN_SPACING_S = 0.2
# Upper-quartile pose change between neighbouring frames that counts as an animating gait.
# Measured on the Der Riese lane (plebdev-ultra, final thresholds): bind-pose glide 0.04-0.05,
# running dog 0.13-0.17.
GAIT_MIN_POSE_CHANGE = 0.095
GAIT_MIN_AREA = 300  # sampled cells; smaller blobs are noise, not a dog


@dataclass(frozen=True)
class Silhouette:
    cells: frozenset  # (column, row) sample cells of the largest foreground blob
    area: int
    cx: float
    cy: float
    touches_edge: bool  # clipped by the region: shape is incomplete


def _is_emissive(r: int, g: int, b: int) -> bool:
    """Fire trail, eye glow, lightning: animated FX that must not count as limb motion."""
    return min(r, g, b) >= 200 or (r >= 110 and r - b >= 55)


def median_background(frames: Sequence[Image]) -> Image:
    """Per-pixel channel median of a static-camera burst (the moving subject drops out)."""
    first = frames[0]
    if any((f.width, f.height, f.channels) != (first.width, first.height, first.channels) for f in frames):
        raise ValueError("background needs frames of one size")
    mid = len(frames) // 2
    rows = [bytes(sorted(column)[mid] for column in zip(*(f.rows[y] for f in frames))) for y in range(first.height)]
    return Image(first.width, first.height, first.channels, rows)


def _is_shadow(pixel: tuple[int, int, int], back: tuple[int, int, int]) -> bool:
    """A cast shadow dims a lit floor evenly (measured live: 0.60-0.80x, channel spread <= 0.09)."""
    if max(back) < 50:
        return False
    ratios = [p / max(1, b) for p, b in zip(pixel, back)]
    return 0.56 <= min(ratios) and max(ratios) <= 0.86 and max(ratios) - min(ratios) <= 0.10


LINK = tuple((dx, dy) for dx in range(-3, 4) for dy in range(-3, 4) if dx or dy)  # bridges a leg cut by camouflage
AROUND = tuple((dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy)


def _grow(cells: set, around) -> set:
    return cells | {(x + dx, y + dy) for x, y in cells for dx, dy in around}


def silhouette(
    frame: Image, background: Image, region: tuple[int, int, int, int] | None = None,
    *, min_delta: int = 6, rel_delta: float = 0.20, step: int = 2,
) -> Silhouette | None:
    """Largest connected foreground blob (sampled every ``step`` px), or None below the area floor.

    Foreground differs from ``background`` by ``max(min_delta, rel_delta * brightness)``: a
    black dog on an unlit stairwell is only a few levels darker than it. Emissive pixels and
    cast shadows (which join and leave the body as it crosses a light pool) are dropped, then a
    one-cell closing bridges camouflaged gaps.
    """
    if (frame.width, frame.height) != (background.width, background.height):
        raise ValueError("gait frames and background differ in size")
    x0, y0, w, h = region or (0, 0, frame.width, frame.height)
    x0, y0 = max(0, x0), max(0, y0)
    w, h = min(w, frame.width - x0), min(h, frame.height - y0)
    cf, cb = frame.channels, background.channels
    mask = set()
    for row, y in enumerate(range(y0, y0 + h, step)):
        fr, br = frame.rows[y], background.rows[y]
        for col, x in enumerate(range(x0, x0 + w, step)):
            i, j = x * cf, x * cb
            f3 = (fr[i], fr[i + 1], fr[i + 2]) if cf >= 3 else (fr[i],) * 3
            b3 = (br[j], br[j + 1], br[j + 2]) if cb >= 3 else (br[j],) * 3
            delta = max(abs(p - q) for p, q in zip(f3, b3))
            if delta > max(min_delta, rel_delta * max(b3)) and not _is_emissive(*f3) and not _is_shadow(f3, b3):
                mask.add((col, row))
    # Denoise (embers and dither specks rarely have 3 of 8 foreground neighbours), then close.
    mask = {c for c in mask if sum((c[0] + dx, c[1] + dy) in mask for dx, dy in AROUND) >= 3}
    grown = _grow(mask, AROUND)
    mask = {c for c in grown if all((c[0] + dx, c[1] + dy) in grown for dx, dy in AROUND)} | mask
    best: set = set()
    while mask:
        seed = mask.pop()
        blob, stack = {seed}, [seed]
        while stack:
            cx, cy = stack.pop()
            for dx, dy in LINK:
                n = (cx + dx, cy + dy)
                if n in mask:
                    mask.discard(n)
                    blob.add(n)
                    stack.append(n)
        if len(blob) > len(best):
            best = blob
    if len(best) < GAIT_MIN_AREA:
        return None
    n = len(best)
    last_col, last_row = (w - 1) // step, (h - 1) // step
    edge = any(c[0] <= 1 or c[1] <= 1 or c[0] >= last_col - 1 or c[1] >= last_row - 1 for c in best)
    return Silhouette(frozenset(best), n, sum(c[0] for c in best) / n, sum(c[1] for c in best) / n, edge)


def _disk(radius: int) -> tuple[tuple[int, int], ...]:
    return tuple((dx, dy) for dx in range(-radius, radius + 1) for dy in range(-radius, radius + 1)
                 if dx * dx + dy * dy <= radius * radius)


def _dilate(cells, radius: int) -> set:
    disk = _disk(radius)
    return {(x + dx, y + dy) for x, y in cells for dx, dy in disk}


def _solid(cells, radius: int = 3) -> set:
    """Closing: fills camouflage holes inside the body so both shapes compare as solids."""
    grown, disk = _dilate(cells, radius), _disk(radius)
    return {(x, y) for x, y in grown if all((x + dx, y + dy) in grown for dx, dy in disk)} | set(cells)


def _centroid(cells) -> tuple[float, float]:
    n = len(cells)
    return sum(x for x, _ in cells) / n, sum(y for _, y in cells) / n


def _registered(a: set, b: set) -> set:
    """``a`` moved and uniformly scaled onto ``b`` for the best overlap (rigid registration).

    Starts from the centroids; the scale covers a dog running towards the camera. Limbs that
    changed pose cannot be registered away by a translation plus one scale.
    """
    (ax, ay), (bx, by) = _centroid(a), _centroid(b)
    size = max(8.0, len(b) ** 0.5)
    ratio = (len(b) / len(a)) ** 0.5

    def placed(scale: float, dx: int, dy: int) -> set:
        return {(round(bx + dx + scale * (x - ax)), round(by + dy + scale * (y - ay))) for x, y in a}

    best, best_key = -1.0, (1.0, 0, 0)
    for scale in sorted({1.0, *(ratio * m for m in (0.9, 0.95, 1.0, 1.05, 1.1))}):
        base = placed(scale, 0, 0)
        sample = sorted(base)[:: max(1, len(base) // 400)]
        weight = len(base) / len(sample)
        coarse = max(1, round(size / 20))
        for dx in range(-6 * coarse, 6 * coarse + 1, coarse):
            for dy in range(-4 * coarse, 4 * coarse + 1, coarse):
                hit = sum(1 for x, y in sample if (x + dx, y + dy) in b) * weight
                value = hit / (len(base) + len(b) - min(hit, len(b)) + 1e-9)
                if value > best:
                    best, best_key = value, (scale, dx, dy)
    scale, dx0, dy0 = best_key
    candidates = [placed(scale, dx0 + dx, dy0 + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
    return max(candidates, key=lambda c: len(c & b) / len(c | b))


def pose_change(a: Silhouette, b: Silhouette) -> float:
    """Pose difference (0-1) left over after ``a`` is rigidly registered onto ``b``.

    Counts cells of either shape farther than a tolerance (about 1/20 of the body) from the
    other. Sliding, growing, resampling, and a one-cell fringe all cancel; a stride does not.
    """
    target = _solid(b.cells)
    moved = _registered(_solid(a.cells), target)
    tolerance = max(1, round(len(target) ** 0.5 / 22))
    far = len(moved - _dilate(target, tolerance)) + len(target - _dilate(moved, tolerance))
    return far / (len(moved) + len(target))


@dataclass(frozen=True)
class GaitCheck:
    changes: tuple[float, ...]  # neighbouring usable frames, in order
    path: tuple[tuple[float, float, int], ...]  # (centroid x, centroid y, area) per frame
    moved: bool
    min_change: float
    problem: str = ""

    @property
    def score(self) -> float:
        """Upper-quartile change: a gait cycle aliases some neighbouring frames, and with four or
        more pairs a single noisy one cannot pass a bind pose."""
        ordered = sorted(self.changes)
        return ordered[int(0.75 * (len(ordered) - 1) + 0.5)] if ordered else 0.0

    @property
    def animated(self) -> bool:
        return not self.problem and self.score >= self.min_change

    @property
    def ok(self) -> bool:
        return self.moved and self.animated

    @property
    def reason(self) -> str:
        if self.problem:
            return self.problem
        if not self.moved:
            return "the dog never moved across the frames"
        if not self.animated:
            return f"bind pose: pose change {self.score:.3f} < {self.min_change}"
        return "limbs animate"

    def as_dict(self) -> dict:
        return {
            "ok": self.ok, "animated": self.animated, "moved": self.moved, "score": round(self.score, 4),
            "min_change": self.min_change, "changes": [round(c, 4) for c in self.changes],
            "path": [[round(x, 1), round(y, 1), a] for x, y, a in self.path], "reason": self.reason,
        }


def hellhound_gait_check(
    frames: Sequence[tuple[float, Image]], background: Image | None = None,
    region: tuple[int, int, int, int] | None = None,
    *, min_change: float = GAIT_MIN_POSE_CHANGE, min_travel: float = 0.3, step: int = 2,
) -> GaitCheck:
    """Does a moving Hellhound change limb pose, or does one fixed pose slide across the screen?

    ``frames`` = [(t_s, image), ...], at least three, each >= 200 ms after the previous one,
    from one static camera. ``background`` is the same view without the dog (the per-pixel
    median of the burst when omitted). Frames where the dog has not entered, already left, or
    is clipped by ``region`` are dropped; the longest run of complete silhouettes is graded.
    ``moved`` needs the centroid to travel, or the area to grow, by ``min_travel`` of the dog's
    own size, so an idle dog is never graded as running.
    """
    if len(frames) < GAIT_MIN_FRAMES:
        raise ValueError(f"gait needs at least {GAIT_MIN_FRAMES} frames, got {len(frames)}")
    times = [t for t, _ in frames]
    if any(b - a < GAIT_MIN_SPACING_S - 1e-6 for a, b in zip(times, times[1:])):
        raise ValueError(f"gait frames must be >= {GAIT_MIN_SPACING_S * 1000:.0f} ms apart: {times}")
    back = background or median_background([image for _, image in frames])
    runs: list[list[Silhouette]] = [[]]
    for _, image in frames:
        sil = silhouette(image, back, region, step=step)
        if sil is None or sil.touches_edge:
            runs.append([])
        else:
            runs[-1].append(sil)
    sils = max(runs, key=len)
    path = tuple((s.cx, s.cy, s.area) for s in sils)
    if len(sils) < GAIT_MIN_FRAMES:
        return GaitCheck((), path, False, min_change,
                         f"only {len(sils)} consecutive complete Hellhound silhouette(s), need {GAIT_MIN_FRAMES}")
    size = max(s.area for s in sils) ** 0.5
    travel = max(((a.cx - b.cx) ** 2 + (a.cy - b.cy) ** 2) ** 0.5 for a in sils for b in sils) / size
    growth = max(s.area for s in sils) / min(s.area for s in sils) - 1
    changes = tuple(pose_change(a, b) for a, b in zip(sils, sils[1:]))
    return GaitCheck(changes, path, max(travel, growth) >= min_travel, min_change)


# --------------------------------------------------------------------------------------
# Elemental FX oracle (#131)
# --------------------------------------------------------------------------------------

# Colour shares of the light a shot adds to the blast region (see fx_signature). Measured live on
# plebdev-ultra at each element's peak frame: Acid (0.13-0.23, 0.51-0.56, 0.22-0.33), Cryo
# (0.28-0.30, 0.30-0.31, 0.39-0.42). Acid decays through yellow to orange embers, so grade the peak
# frame of a burst (fx_peak), not a fixed moment.
FX_MIN_COVERAGE = 0.01
FX_MIN_DELTA = 40
FX_CLIPPED = 240  # a pixel with every channel above this is a clipped highlight: no hue left
FX_SHARE_TOLERANCE = 0.14


@dataclass(frozen=True)
class FxSignature:
    coverage: float  # fraction of the region the FX brightened
    share: tuple[float, float, float]  # R, G, B share of the added light

    @property
    def kind(self) -> str:
        r, g, b = self.share
        if self.coverage < FX_MIN_COVERAGE:
            return "none"
        if g >= 0.40 and g >= 1.25 * max(r, b):
            return "acid"
        if b >= 1.10 * r and b >= 0.95 * g:
            return "cryo"
        return "other"

    def strength(self, element: str) -> float:
        """How strongly (coverage x colour margin) this frame shows ``element``; < 0 when it does not."""
        r, g, b = self.share
        return self.coverage * ((g - max(r, b)) if element == "acid" else (b - max(r, g)))

    def as_dict(self) -> dict:
        return {"kind": self.kind, "coverage": round(self.coverage, 4), "share": [round(v, 3) for v in self.share]}


def fx_signature(
    baseline: Image, frame: Image, region: tuple[int, int, int, int] | None = None, *, step: int = 2,
) -> FxSignature:
    """Colour of the light ``frame`` adds over ``baseline`` (the same view before the shot)."""
    if (baseline.width, baseline.height) != (frame.width, frame.height):
        raise ValueError("FX frames differ in size")
    if min(baseline.channels, frame.channels) < 3:
        raise ValueError("FX signature needs colour frames")
    x0, y0, w, h = region or (0, 0, frame.width, frame.height)
    total = [0, 0, 0]
    hits = count = 0
    ca, cb = baseline.channels, frame.channels
    for y in range(max(0, y0), min(frame.height, y0 + h), step):
        ra, rb = baseline.rows[y], frame.rows[y]
        for x in range(max(0, x0), min(frame.width, x0 + w), step):
            i, j = x * ca, x * cb
            added = (rb[j] - ra[i], rb[j + 1] - ra[i + 1], rb[j + 2] - ra[i + 2])
            count += 1
            if max(added) >= FX_MIN_DELTA:
                hits += 1
                if min(rb[j], rb[j + 1], rb[j + 2]) < FX_CLIPPED:
                    for c in range(3):
                        total[c] += max(0, added[c])
    light = sum(total)
    share = tuple(t / light for t in total) if light else (0.0, 0.0, 0.0)
    return FxSignature(hits / count if count else 0.0, share)


def fx_peak(
    element: str, baseline: Image, frames: Sequence[Image], region: tuple[int, int, int, int] | None = None, *, step: int = 4,
) -> Image:
    """The burst frame that shows ``element`` most clearly (FX last a few hundred ms)."""
    return max(frames, key=lambda f: fx_signature(baseline, f, region, step=step).strength(element))


@dataclass(frozen=True)
class FxCheck:
    expected: str
    host: FxSignature
    client: FxSignature
    tolerance: float

    @property
    def share_distance(self) -> float:
        return max(abs(a - b) for a, b in zip(self.host.share, self.client.share))

    @property
    def ok(self) -> bool:
        return self.host.kind == self.client.kind == self.expected and self.share_distance <= self.tolerance

    @property
    def reason(self) -> str:
        for role, sig in (("host", self.host), ("client", self.client)):
            if sig.kind != self.expected:
                return f"{role} drew {sig.kind} FX, expected {self.expected} ({sig.as_dict()})"
        if self.share_distance > self.tolerance:
            return f"host and client {self.expected} colours differ by {self.share_distance:.3f} > {self.tolerance}"
        return "matched"

    def as_dict(self) -> dict:
        return {
            "ok": self.ok, "expected": self.expected, "host": self.host.as_dict(), "client": self.client.as_dict(),
            "share_distance": round(self.share_distance, 3), "tolerance": self.tolerance, "reason": self.reason,
        }


def elemental_fx_check(
    expected: str, host: tuple[Image, Image], client: tuple[Image, Image], *,
    host_region: tuple[int, int, int, int] | None = None, client_region: tuple[int, int, int, int] | None = None,
    tolerance: float = FX_SHARE_TOLERANCE, step: int = 2,
) -> FxCheck:
    """``host`` / ``client`` = (baseline, frame) of one shot. Both views must show ``expected``
    (``acid`` green, ``cryo`` white-blue) with colour shares within ``tolerance``."""
    if expected not in ("acid", "cryo"):
        raise ValueError(f"expected must be 'acid' or 'cryo', got {expected!r}")
    return FxCheck(
        expected, fx_signature(*host, host_region, step=step), fx_signature(*client, client_region, step=step), tolerance,
    )
