"""Pure visual and metric oracles for live scenarios (TH-T4, #141).

Everything here works on decoded ``capture.Image`` objects or on agent probe/trace fields,
so each oracle runs offline in milliseconds (``tests/test_waw_oracles.py``):

- ``perk_icon_lane_region`` / ``hud_region_check``: the bottom-left perk icon lane, compared
  against an empty-HUD negative control frame (#129).
- ``center_region`` / ``detail_loss`` / ``burst_metrics``: how much of the screen centre a
  burst of frames loses to FX (dust hides edges, so gradient energy drops). Camera shake
  moves edges but keeps their energy, so shake alone does not read as obscuration (#122).
- ``weapon_swap_metrics``: swap count and recovery time from the agent's run-length
  ``trace weapon`` timeline (#122).
- ``jump_clearance``: apex height from ``trace origin`` above a zombie's head (#120/#121).
- ``parse_icon_list`` / ``parse_door_list`` / ``parse_ai``: probe field parsers.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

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


# --------------------------------------------------------------------------------------
# Burst / obscuration oracle (#122)
# --------------------------------------------------------------------------------------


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
