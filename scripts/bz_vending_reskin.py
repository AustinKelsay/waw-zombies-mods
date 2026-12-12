#!/usr/bin/env python3
"""Gauntlet Roguelite Perk Machine reskins of the stock Speed Cola vending machine (stdlib only).

Each mod-added perk gets ``bz_vending_<perk>``: a byte copy of the stock compiled
``raw/xmodel/zombie_vending_sleight_on`` whose material list points at that perk's own materials,
so the stock mesh, LODs and collision ship unchanged (the stock xmodelparts/xmodelsurfs and the
two untouched stock materials ride along in mod.ff, which is how Nacht gets them). The perk's
materials use two generated textures:

* ``bz_vend_<perk>_c`` (body atlas): the stock Speed Cola atlas with its green paint and lit
  window recoloured to the perk colour and the "Drink Speed Cola" lettering replaced by the
  perk name.
* ``bz_vend_<perk>_logo_c`` (top badge): the stock badge with the perk's own HUD icon in place
  of the Speed Cola hand, inside a ring of the perk colour.

The stock textures are decoded from the game's own ``iw_*.iwd`` (DXT1/3/5 ``.iwi``). Without
them (offline tests) a plain synthetic atlas stands in; ``build_mod.py`` refuses that fallback.
"""

from __future__ import annotations

import colorsys
import math
import re
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

STOCK_BASE_XMODEL = "zombie_vending_sleight_on"
STOCK_BODY_IMAGE = "zombie_vending_sleight_c"
STOCK_LOGO_IMAGE = "zombie_vending_sleight_logo_c"
GENERIC_PERK_ID = "generic"

# Stock material on the base model -> role of the replacement (None keeps the stock material).
STOCK_MATERIAL_ROLES: dict[str, str | None] = {
    "mtl_zombie_vend_sleight": "body",
    "mtl_zombie_vending_sleight_glass": "body",
    "mtl_zombie_vending_sleight_lit": "lit",
    "mtl_zombie_vending_sleight_logo_lit": "logo",
    "mtl_zombie_vending_sign_frame": "logo",
    "mtl_zombie_vending_vent_power_on": None,
    "mtl_zombie_perk_bottle_sleight": None,
}

# Body atlas regions in 0..1 UV of the 1024px stock atlas.
NAME_FILL = (0.520, 0.272, 0.848, 0.416)     # "Drink Speed Cola" lettering on the front panel
# The right side of the panel wraps behind the coin slot. Leave clearance for
# the outline on two-line labels as well as the painted ICE COLD stencil.
NAME_REGION = (0.550, 0.286, 0.798, 0.365)
BADGE_CENTER = (0.7227, 0.5762)              # top badge (logo atlas) disc centre
BADGE_RING = (0.168, 0.196)                  # inner/outer radius of the coloured ring
BADGE_DISC = 0.168                           # icon disc radius


@dataclass(frozen=True)
class VendingSpec:
    """One Perk Machine. Paint colours stay clear of each other and of the stock machines
    (Juggernog red, Speed Cola green, Double Tap amber, Quick Revive pale blue)."""

    perk_id: str
    lines: tuple[str, ...]        # perk name lettering, one or two lines
    rgb: tuple[int, int, int]     # machine paint colour
    icon: str | None              # 2D HUD icon material rendered into the top badge


VENDING_MACHINE_SPECS: tuple[VendingSpec, ...] = (
    VendingSpec("staminup", ("STAMIN-UP",), (235, 125, 30), "bz_icon_perk_staminup"),
    VendingSpec("mule_kick", ("MULE KICK",), (40, 110, 50), "bz_icon_perk_mulekick"),
    VendingSpec("ap", ("ARMOR", "PIERCING"), (47, 127, 208), "bz_icon_perk_armorpiercing"),
    VendingSpec("lucky", ("LUCKY",), (232, 200, 48), "bz_icon_perk_lucky"),
    VendingSpec("lightweight", ("LIGHTWEIGHT",), (92, 214, 208), "bz_icon_perk_lightweight"),
    VendingSpec("double_ammo", ("DOUBLE", "AMMO"), (120, 60, 170), "bz_icon_apex_dblammo"),
    VendingSpec("lightweight_heavy", ("LIGHTWEIGHT", "HEAVY"), (30, 60, 120), "bz_icon_apex_lightheavy"),
    VendingSpec("second_chance", ("SECOND", "CHANCE"), (208, 74, 140), "bz_icon_apex_secondchance"),
    VendingSpec("blast_shield", ("BLAST", "SHIELD"), (112, 124, 136), "bz_icon_apex_blastshield"),
    VendingSpec("grenadier", ("GRENADIER",), (139, 90, 43), "bz_icon_apex_grenadier"),
    VendingSpec("brawler", ("BRAWLER",), (150, 160, 30), "bz_icon_perk_brawler"),
    VendingSpec(GENERIC_PERK_ID, ("PERK",), (220, 220, 215), None),
)


def vending_xmodel_name(perk_id: str) -> str:
    return f"bz_vending_{perk_id}"


def vending_material_names(perk_id: str) -> dict[str, str]:
    return {
        "body": f"mtl_bz_vend_{perk_id}",
        "lit": f"mtl_bz_vend_{perk_id}_lit",
        "logo": f"mtl_bz_vend_{perk_id}_logo",
    }


def vending_image_stems(perk_id: str) -> dict[str, str]:
    return {"body": f"bz_vend_{perk_id}_c", "logo": f"bz_vend_{perk_id}_logo_c"}


VENDING_XMODELS: tuple[str, ...] = tuple(vending_xmodel_name(s.perk_id) for s in VENDING_MACHINE_SPECS)
VENDING_MATERIALS: tuple[str, ...] = tuple(
    name for s in VENDING_MACHINE_SPECS for name in vending_material_names(s.perk_id).values()
)
VENDING_IMAGES: tuple[str, ...] = tuple(
    name for s in VENDING_MACHINE_SPECS for name in vending_image_stems(s.perk_id).values()
)


# ---------------------------------------------------------------------------
# Compiled WaW xmodel (version 25) material list patching
# ---------------------------------------------------------------------------


def _parse_material_groups(data: bytes, start: int, lods: int) -> tuple[list[list[str]], int] | None:
    pos = start
    groups: list[list[str]] = []
    for _ in range(lods):
        if pos + 2 > len(data):
            return None
        (count,) = struct.unpack_from("<H", data, pos)
        if not 1 <= count <= 64:
            return None
        pos += 2
        names: list[str] = []
        for _ in range(count):
            end = data.find(b"\x00", pos)
            if end == -1 or end - pos > 64:
                return None
            raw = data[pos:end]
            if not raw or not all(32 < c < 127 for c in raw):
                return None
            names.append(raw.decode("ascii"))
            pos = end + 1
        groups.append(names)
    return groups, pos


def find_material_section(data: bytes) -> tuple[int, list[list[str]]]:
    """Locate the per-LOD material lists that end 24 bytes (the bounds) before the end of a v25 xmodel."""
    if len(data) < 32 or struct.unpack_from("<H", data, 0)[0] != 25:
        raise ValueError("Not a WaW version-25 compiled xmodel")
    for match in re.finditer(rb"mtl_", data):
        start = match.start() - 2
        if start < 0:
            continue
        for lods in range(1, 5):
            parsed = _parse_material_groups(data, start, lods)
            if parsed is not None and parsed[1] == len(data) - 24:
                return start, parsed[0]
    raise ValueError("Could not locate the xmodel material lists")


def reskin_xmodel_bytes(stock: bytes, material_map: dict[str, str]) -> bytes:
    """Return a copy of a compiled xmodel with material names replaced per ``material_map``."""
    start, groups = find_material_section(stock)
    out = bytearray(stock[:start])
    for names in groups:
        out += struct.pack("<H", len(names))
        for name in names:
            out += material_map.get(name, name).encode("ascii") + b"\x00"
    out += stock[-24:]
    return bytes(out)


def vending_material_map(perk_id: str) -> dict[str, str]:
    names = vending_material_names(perk_id)
    return {stock: names[role] for stock, role in STOCK_MATERIAL_ROLES.items() if role is not None}


def build_vending_xmodels(stock_xmodel: Path, out_dir: Path) -> list[Path]:
    """Write every ``bz_vending_<perk>`` compiled xmodel next to the stock one (``raw/xmodel``)."""
    stock = stock_xmodel.read_bytes()
    _, groups = find_material_section(stock)
    found = {name for names in groups for name in names}
    missing = set(STOCK_MATERIAL_ROLES) - found
    if missing:
        raise ValueError(f"{stock_xmodel.name} lacks expected stock materials: {sorted(missing)}")
    written = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for spec in VENDING_MACHINE_SPECS:
        path = out_dir / vending_xmodel_name(spec.perk_id)
        data = reskin_xmodel_bytes(stock, vending_material_map(spec.perk_id))
        if not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)
        written.append(path)
    return written


# ---------------------------------------------------------------------------
# Stock .iwi decoding (DXT1 / DXT3 / DXT5, top mip only)
# ---------------------------------------------------------------------------


def _c565(c: int) -> tuple[int, int, int]:
    return ((c >> 11) & 31) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31


def _color_block(block: bytes, dxt1: bool) -> list[tuple[int, int, int]]:
    c0, c1, bits = struct.unpack("<HHI", block)
    a, b = _c565(c0), _c565(c1)
    if c0 > c1 or not dxt1:
        cols = [a, b, tuple((2 * x + y) // 3 for x, y in zip(a, b)), tuple((x + 2 * y) // 3 for x, y in zip(a, b))]
    else:
        cols = [a, b, tuple((x + y) // 2 for x, y in zip(a, b)), (0, 0, 0)]
    return [cols[(bits >> (2 * i)) & 3] for i in range(16)]


def decode_iwi(data: bytes) -> tuple[int, int, bytearray]:
    """Decode the largest mip of a WaW ``.iwi`` (version 6, DXT1=11, DXT3=12, DXT5=13) to RGBA."""
    if data[:3] != b"IWi" or data[3] != 6:
        raise ValueError("Not a WaW version-6 .iwi image")
    fmt = data[4]
    width, height = struct.unpack_from("<HH", data, 6)
    if fmt not in (11, 12, 13):
        raise ValueError(f"Unsupported .iwi format {fmt}")
    block_bytes = 8 if fmt == 11 else 16
    bw, bh = max(1, width // 4), max(1, height // 4)
    top = data[len(data) - bw * bh * block_bytes:]
    px = bytearray(width * height * 4)
    i = 0
    for by in range(bh):
        for bx in range(bw):
            blk = top[i:i + block_bytes]
            i += block_bytes
            if fmt == 11:
                cols = _color_block(blk, True)
            else:
                cols = _color_block(blk[8:], False)
            for k in range(16):
                o = ((by * 4 + k // 4) * width + bx * 4 + k % 4) * 4
                px[o:o + 3] = bytes(cols[k])
                px[o + 3] = 255
    return width, height, px


def find_stock_image(iwd_dirs: Iterable[Path], image: str) -> bytes | None:
    """Return ``images/<image>.iwi`` from the highest-numbered ``iw_*.iwd`` that has it."""
    member = f"images/{image}.iwi"
    for iwd_dir in iwd_dirs:
        if not iwd_dir.is_dir():
            continue
        for iwd in sorted(iwd_dir.glob("iw_*.iwd"), reverse=True):
            try:
                with zipfile.ZipFile(iwd) as zf:
                    if member in zf.namelist():
                        return zf.read(member)
            except (OSError, zipfile.BadZipFile):
                continue
    return None


def resample(width: int, height: int, px: bytearray, size: int) -> bytearray:
    """Nearest/box resample a square RGBA image to ``size`` x ``size``."""
    if width == size and height == size:
        return bytearray(px)
    out = bytearray(size * size * 4)
    for y in range(size):
        sy0, sy1 = y * height // size, max(y * height // size + 1, (y + 1) * height // size)
        for x in range(size):
            sx0, sx1 = x * width // size, max(x * width // size + 1, (x + 1) * width // size)
            acc = [0, 0, 0, 0]
            n = 0
            for sy in range(sy0, sy1):
                row = sy * width
                for sx in range(sx0, sx1):
                    o = (row + sx) * 4
                    for c in range(4):
                        acc[c] += px[o + c]
                    n += 1
            o = (y * size + x) * 4
            out[o:o + 4] = bytes(v // n for v in acc)
    return out


def synthetic_body(size: int) -> bytearray:
    """Offline stand-in for the stock atlas: off-white upper band over green paint."""
    px = bytearray(size * size * 4)
    for y in range(size):
        for x in range(size):
            o = (y * size + x) * 4
            if y < size * 0.45:
                px[o:o + 4] = bytes((206, 204, 196, 255))
            else:
                px[o:o + 4] = bytes((70, 124, 78, 255))
    return px


def synthetic_logo(size: int) -> bytearray:
    px = bytearray(size * size * 4)
    for i in range(0, len(px), 4):
        px[i:i + 4] = bytes((118, 120, 120, 255))
    return px


# ---------------------------------------------------------------------------
# Recolour, lettering and badge
# ---------------------------------------------------------------------------


def _luma(r: float, g: float, b: float) -> float:
    return 0.299 * r + 0.587 * g + 0.114 * b


def paint_mask(px: bytearray) -> list[tuple[int, float, float]]:
    """(offset, mix, luma) for every pixel of stock green paint or lime lit window."""
    mask = []
    for o in range(0, len(px), 4):
        r, g, b = px[o], px[o + 1], px[o + 2]
        h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        hue = h * 360.0
        if not (55.0 <= hue <= 175.0) or s < 0.16 or v < 0.08:
            continue
        mask.append((o, min(1.0, (s - 0.16) / 0.20), _luma(r, g, b)))
    return mask


def recolor_paint(px: bytearray, rgb: tuple[int, int, int], mask: list[tuple[int, float, float]] | None = None) -> None:
    """Repaint the stock green (and the lime lit window) in ``rgb``, keeping grime and shading."""
    if mask is None:
        mask = paint_mask(px)
    t_luma = max(_luma(*rgb), 1.0)
    for o, mix, luma in mask:
        scale = luma / t_luma
        for c in range(3):
            old = px[o + c]
            px[o + c] = max(0, min(255, int(old + (rgb[c] * scale - old) * mix)))


# Stroke font: glyph polylines in a 0.62 x 1.0 box (y down).
_GLYPHS: dict[str, tuple[tuple[tuple[float, float], ...], ...]] = {
    "A": (((0, 1), (0.31, 0), (0.62, 1)), ((0.11, 0.64), (0.51, 0.64))),
    "B": (((0, 1), (0, 0), (0.42, 0), (0.56, 0.1), (0.56, 0.38), (0.42, 0.48), (0, 0.48)),
          ((0.42, 0.48), (0.62, 0.6), (0.62, 0.88), (0.48, 1), (0, 1))),
    "C": (((0.62, 0.12), (0.5, 0), (0.14, 0), (0, 0.14), (0, 0.86), (0.14, 1), (0.5, 1), (0.62, 0.88)),),
    "D": (((0, 0), (0, 1), (0.38, 1), (0.62, 0.8), (0.62, 0.2), (0.38, 0), (0, 0)),),
    "E": (((0.62, 0), (0, 0), (0, 1), (0.62, 1)), ((0, 0.5), (0.46, 0.5))),
    "F": (((0.62, 0), (0, 0), (0, 1)), ((0, 0.5), (0.46, 0.5))),
    "G": (((0.62, 0.12), (0.5, 0), (0.14, 0), (0, 0.14), (0, 0.86), (0.14, 1), (0.5, 1), (0.62, 0.88),
           (0.62, 0.56), (0.34, 0.56)),),
    "H": (((0, 0), (0, 1)), ((0.62, 0), (0.62, 1)), ((0, 0.5), (0.62, 0.5))),
    "I": (((0.31, 0), (0.31, 1)), ((0.12, 0), (0.5, 0)), ((0.12, 1), (0.5, 1))),
    "J": (((0.62, 0), (0.62, 0.86), (0.48, 1), (0.14, 1), (0, 0.86)),),
    "K": (((0, 0), (0, 1)), ((0.62, 0), (0, 0.6)), ((0.2, 0.44), (0.62, 1))),
    "L": (((0, 0), (0, 1), (0.6, 1)),),
    "M": (((0, 1), (0, 0), (0.31, 0.55), (0.62, 0), (0.62, 1)),),
    "N": (((0, 1), (0, 0), (0.62, 1), (0.62, 0)),),
    "O": (((0.14, 0), (0.48, 0), (0.62, 0.14), (0.62, 0.86), (0.48, 1), (0.14, 1), (0, 0.86), (0, 0.14), (0.14, 0)),),
    "P": (((0, 1), (0, 0), (0.46, 0), (0.62, 0.13), (0.62, 0.4), (0.46, 0.52), (0, 0.52)),),
    "Q": (((0.14, 0), (0.48, 0), (0.62, 0.14), (0.62, 0.86), (0.48, 1), (0.14, 1), (0, 0.86), (0, 0.14), (0.14, 0)),
          ((0.38, 0.72), (0.64, 1.0))),
    "R": (((0, 1), (0, 0), (0.46, 0), (0.62, 0.13), (0.62, 0.4), (0.46, 0.52), (0, 0.52)), ((0.3, 0.52), (0.62, 1))),
    "S": (((0.62, 0.12), (0.5, 0), (0.12, 0), (0, 0.12), (0, 0.38), (0.12, 0.5), (0.5, 0.5), (0.62, 0.62),
           (0.62, 0.88), (0.5, 1), (0.12, 1), (0, 0.88)),),
    "T": (((0, 0), (0.62, 0)), ((0.31, 0), (0.31, 1))),
    "U": (((0, 0), (0, 0.86), (0.14, 1), (0.48, 1), (0.62, 0.86), (0.62, 0)),),
    "V": (((0, 0), (0.31, 1), (0.62, 0)),),
    "W": (((0, 0), (0.14, 1), (0.31, 0.45), (0.48, 1), (0.62, 0)),),
    "X": (((0, 0), (0.62, 1)), ((0.62, 0), (0, 1))),
    "Y": (((0, 0), (0.31, 0.5), (0.62, 0)), ((0.31, 0.5), (0.31, 1))),
    "Z": (((0, 0), (0.62, 0), (0, 1), (0.62, 1)),),
    "-": (((0.1, 0.52), (0.52, 0.52)),),
    " ": (),
}
GLYPH_WIDTH = 0.62
GLYPH_ADVANCE = 0.84


def can_letter(text: str) -> bool:
    return all(ch in _GLYPHS for ch in text)


def _seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    denom = vx * vx + vy * vy
    t = 0.0 if denom <= 1e-9 else max(0.0, min(1.0, (wx * vx + wy * vy) / denom))
    dx, dy = wx - vx * t, wy - vy * t
    return (dx * dx + dy * dy) ** 0.5


def _blend(px: bytearray, size: int, x: int, y: int, rgb: tuple[int, int, int], alpha: float) -> None:
    if alpha <= 0.0 or not (0 <= x < size and 0 <= y < size):
        return
    o = (y * size + x) * 4
    a = min(1.0, alpha)
    for c in range(3):
        px[o + c] = int(px[o + c] + (rgb[c] - px[o + c]) * a)


def draw_text(
    px: bytearray,
    size: int,
    lines: Sequence[str],
    box: tuple[float, float, float, float],
    fill: tuple[int, int, int],
    outline: tuple[int, int, int],
    edge_scale: float = 0.06,
) -> None:
    """Letter ``lines`` centred in ``box`` (u0, v0, u1, v1) with an outline, scaled to fit."""
    for line in lines:
        if not can_letter(line):
            raise ValueError(f"Unsupported lettering {line!r}")
    x0, y0, x1, y1 = box[0] * size, box[1] * size, box[2] * size, box[3] * size
    bw, bh = x1 - x0, y1 - y0
    longest = max(len(line) for line in lines)
    line_gap = 0.55
    h = min(bh / (len(lines) + line_gap * (len(lines) - 1)), bw / (longest * GLYPH_ADVANCE - (GLYPH_ADVANCE - GLYPH_WIDTH)))
    stroke = 0.15 * h
    edge = edge_scale * h + 0.5
    total_h = h * len(lines) + h * line_gap * (len(lines) - 1)
    top = y0 + (bh - total_h) / 2
    segments: list[tuple[float, float, float, float]] = []
    for li, line in enumerate(lines):
        width = len(line) * GLYPH_ADVANCE * h - (GLYPH_ADVANCE - GLYPH_WIDTH) * h
        left = x0 + (bw - width) / 2
        oy = top + li * h * (1 + line_gap)
        for ci, ch in enumerate(line):
            ox = left + ci * GLYPH_ADVANCE * h
            for poly in _GLYPHS[ch]:
                for (ax, ay), (bx, by) in zip(poly, poly[1:]):
                    segments.append((ox + ax * h, oy + ay * h, ox + bx * h, oy + by * h))
    if not segments:
        return
    pad = stroke + edge + 2
    sx0 = max(0, int(min(min(s[0], s[2]) for s in segments) - pad))
    sx1 = min(size - 1, int(max(max(s[0], s[2]) for s in segments) + pad))
    sy0 = max(0, int(min(min(s[1], s[3]) for s in segments) - pad))
    sy1 = min(size - 1, int(max(max(s[1], s[3]) for s in segments) + pad))
    for y in range(sy0, sy1 + 1):
        cy = y + 0.5
        near = [s for s in segments if min(s[1], s[3]) - pad <= cy <= max(s[1], s[3]) + pad]
        if not near:
            continue
        for x in range(sx0, sx1 + 1):
            cx = x + 0.5
            d = min(_seg_dist(cx, cy, *s) for s in near)
            _blend(px, size, x, y, outline, 0.5 - (d - stroke / 2 - edge))
            _blend(px, size, x, y, fill, 0.5 - (d - stroke / 2))


def erase_lettering(px: bytearray, size: int, box: tuple[float, float, float, float]) -> None:
    """Erase the stock painted lettering in ``box``: lettering pixels (saturated or dark) take the
    panel's own paint, sampled from the clean pixels around them, so the panel grain survives."""
    x0, y0, x1, y1 = (int(box[0] * size), int(box[1] * size), int(box[2] * size), int(box[3] * size))

    def is_letter(o: int) -> bool:
        r, g, b = px[o], px[o + 1], px[o + 2]
        _, sat, val = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        return sat >= 0.10 or val < 0.62

    core = {(x, y) for y in range(y0, y1) for x in range(x0, x1) if is_letter((y * size + x) * 4)}
    # Grow the lettering mask so its anti-aliased rim goes too.
    grow = max(1, size // 400)
    mask = {(x + dx, y + dy) for (x, y) in core for dx in range(-grow, grow + 1) for dy in range(-grow, grow + 1)
            if x0 <= x + dx < x1 and y0 <= y + dy < y1}
    clean = [(px[o], px[o + 1], px[o + 2]) for y in range(y0, y1) for x in range(x0, x1)
             for o in [(y * size + x) * 4] if (x, y) not in mask]
    if not clean:
        return
    avg = tuple(sum(c[i] for c in clean) // len(clean) for i in range(3))
    lettered = [(y * size + x) * 4 for (x, y) in sorted(mask)]
    for o in lettered:
        # Avoid a regular diagonal screen on the exposed paint.
        noise = (o * 2654435761) & 0xFFFFFFFF
        grain = ((noise ^ (noise >> 17)) % 27) - 13
        for c in range(3):
            px[o + c] = max(0, min(255, avg[c] + grain))


def _lighten(rgb: tuple[int, int, int], f: float) -> tuple[int, int, int]:
    return tuple(int(c + (255 - c) * f) for c in rgb)


def _darken(rgb: tuple[int, int, int], f: float) -> tuple[int, int, int]:
    return (int(rgb[0] * f), int(rgb[1] * f), int(rgb[2] * f))


def _enamel_plate(px: bytearray, size: int, spec: VendingSpec) -> None:
    """Stepped porcelain sign over the lettering, clear of the coin slot."""
    # Lay out in stock atlas pixels so the bevel and fasteners stay round.
    scale = size / 1024
    cream = (220, 202, 161)
    dark = (28, 25, 23)
    paint = _darken(spec.rgb, 0.50)
    for y in range(int(262 * scale), int(401 * scale)):
        for x in range(int(530 * scale), int(850 * scale)):
            dx, dy = abs((x + 0.5) / scale - 690), (y + 0.5) / scale - 333
            # Clip the corners twice, leaving a short ear for each screw.
            d = min(156 - dx, 62 - abs(dy), 190 - dx - abs(dy), 287 - 2 * dx + max(0, 27 - abs(dy)))
            if d < -2:
                continue
            noise = (x * 374761393 + y * 668265263) & 0xFFFFFFFF
            grain = ((noise ^ (noise >> 13)) % 31) - 15
            if d < 1.5:
                color = dark
            elif d < 5:
                color = cream if dy < 0 else (137, 114, 77)
            elif d < 8:
                color = dark
            elif d < 10:
                color = _lighten(spec.rgb, 0.46)
            else:
                # A little rubbed paint along the return, diffuse grime below.
                amount = (1.05 - dy / 320) * (0.92 + 0.08 * math.cos(dx / 34))
                color = _darken(paint, amount)
            if abs(dy) < 7 and dx > 139:
                radius = math.hypot(dx - 146, dy)
                if radius < 5:
                    color = dark if radius > 3.6 or abs(dx - 146 + dy * 0.5) < 0.85 else cream
            patina = 0.50 if d < 11 and grain < -12 else 0.86
            tint = tuple(max(0, min(255, int(c + grain * 0.67))) for c in color)
            _blend(px, size, x, y, tint, patina * min(1.0, (d + 2) * scale))


def compose_body(
    base: bytearray, size: int, spec: VendingSpec, mask: list[tuple[int, float, float]] | None = None
) -> bytearray:
    px = bytearray(base)
    recolor_paint(px, spec.rgb, mask)
    erase_lettering(px, size, NAME_FILL)
    _enamel_plate(px, size, spec)
    draw_text(px, size, spec.lines, NAME_REGION, (255, 240, 196), (21, 18, 16), edge_scale=0.065)
    return px


def compose_logo(
    base: bytearray,
    size: int,
    spec: VendingSpec,
    icon_rgba: bytearray | None,
    icon_size: int,
) -> bytearray:
    px = bytearray(base)
    cx, cy = BADGE_CENTER[0] * size, BADGE_CENTER[1] * size
    r_in, r_out = BADGE_RING[0] * size, BADGE_RING[1] * size
    disc = BADGE_DISC * size
    ring = spec.rgb
    for y in range(int(cy - r_out - 2), int(cy + r_out + 3)):
        for x in range(int(cx - r_out - 2), int(cx + r_out + 3)):
            d = ((x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2) ** 0.5
            if d <= disc:
                # Cream enamel with a recessed rim. Keep the centre bright
                # behind the same icon that appears on the player's HUD.
                shade = 1.0 - 0.17 * (d / disc) ** 4 - 0.045 * (y - cy) / disc
                # Fluted reflector inside the coloured rim. Keep the icon
                # field plain and leave its alpha untouched.
                if d > 0.70 * disc:
                    theta = math.atan2(y + 0.5 - cy, x + 0.5 - cx)
                    shade *= 0.83 + 0.13 * math.cos(24 * theta)
                    if 0.90 < d / disc < 0.94:
                        shade *= 0.55
                _blend(px, size, x, y, _darken((245, 239, 215), shade), 1.0)
            elif d <= r_out:
                bevel = max(0.0, 1.0 - abs(d - r_out + 2) * 0.55)
                paint = _lighten(ring, bevel * 0.45) if y < cy else _darken(ring, 1 - bevel * 0.42)
                _blend(px, size, x, y, paint, min(1.0, r_out - d + 0.5))
                _blend(px, size, x, y, (30, 26, 22), max(0.0, 1.0 - abs(d - r_in) * 0.9))
    if icon_rgba is not None:
        left = int(cx - icon_size / 2)
        top = int(cy - icon_size / 2)
        for y in range(icon_size):
            for x in range(icon_size):
                o = (y * icon_size + x) * 4
                a = icon_rgba[o + 3] / 255.0
                if a > 0:
                    _blend(px, size, left + x, top + y, (icon_rgba[o], icon_rgba[o + 1], icon_rgba[o + 2]), a)
    else:
        box = (
            (cx - disc * 0.8) / size,
            (cy - disc * 0.45) / size,
            (cx + disc * 0.8) / size,
            (cy + disc * 0.45) / size,
        )
        draw_text(px, size, spec.lines, box, _darken(ring, 0.6), (20, 18, 16))
    return px


def load_stock_bases(iwd_dirs: Sequence[Path], body_size: int, logo_size: int) -> tuple[bytearray, bytearray, bool]:
    """Return (body, logo, from_stock). Falls back to synthetic bases when the stock .iwd is absent."""
    body_raw = find_stock_image(iwd_dirs, STOCK_BODY_IMAGE)
    logo_raw = find_stock_image(iwd_dirs, STOCK_LOGO_IMAGE)
    if body_raw is None or logo_raw is None:
        return synthetic_body(body_size), synthetic_logo(logo_size), False
    bw, bh, body = decode_iwi(body_raw)
    lw, lh, logo = decode_iwi(logo_raw)
    return resample(bw, bh, body, body_size), resample(lw, lh, logo, logo_size), True


def generate_vending_textures(
    tex_dir: Path,
    iwd_dirs: Sequence[Path],
    body_size: int,
    logo_size: int,
    write_tga: Callable[[Path, int, int, bytearray], None],
    render_icon: Callable[[str, int], bytearray],
) -> tuple[dict[str, dict[str, str]], bool]:
    """Write every machine's body and badge TGA; return per-perk texture paths and whether stock bases were used."""
    body_base, logo_base, from_stock = load_stock_bases(iwd_dirs, body_size, logo_size)
    icon_size = max(8, int(BADGE_DISC * 1.5 * logo_size))
    mask = paint_mask(body_base)
    paths: dict[str, dict[str, str]] = {}
    for spec in VENDING_MACHINE_SPECS:
        stems = vending_image_stems(spec.perk_id)
        body = compose_body(body_base, body_size, spec, mask)
        icon = render_icon(spec.icon, icon_size) if spec.icon else None
        logo = compose_logo(logo_base, logo_size, spec, icon, icon_size)
        write_tga(tex_dir / f"{stems['body']}.tga", body_size, body_size, body)
        write_tga(tex_dir / f"{stems['logo']}.tga", logo_size, logo_size, logo)
        paths[spec.perk_id] = {"body": f"{stems['body']}.tga", "logo": f"{stems['logo']}.tga"}
    return paths, from_stock


# ---------------------------------------------------------------------------
# Source assets for converter.exe (own GDT, own texture folder)
# ---------------------------------------------------------------------------

ASSET_SUBDIR = "bz_vending"
GDT_FILENAME = "bz_vending.gdt"
DEFAULT_TEX_SIZE = 512


def vending_material_entries(perk_id: str, files: dict[str, str]) -> dict[str, tuple[object, dict[str, str]]]:
    """GDT material entries (generate_bz_weapon_models.MaterialSpec, texture paths) for one machine."""
    import generate_bz_weapon_models as gen

    names = vending_material_names(perk_id)
    body = f"texture_assets\\\\{ASSET_SUBDIR}\\\\{files['body']}"
    logo = f"texture_assets\\\\{ASSET_SUBDIR}\\\\{files['logo']}"
    grey = (128, 128, 128)
    return {
        names["body"]: (gen.MaterialSpec(names["body"], "model phong", "metal", "vending_body", grey, grey, (60, 60, 60), 150),
                        {"colorMap": body}),
        names["lit"]: (gen.MaterialSpec(names["lit"], "model unlit", "glass", "vending_body", grey, grey), {"colorMap": body}),
        names["logo"]: (gen.MaterialSpec(names["logo"], "model unlit", "glass", "vending_logo", grey, grey), {"colorMap": logo}),
    }


def render_named_hud_icon(material_name: str, size: int) -> bytearray:
    """Render one of the mod's 2D HUD icon materials (by name) at ``size`` px for a machine badge."""
    import generate_bz_weapon_models as gen

    for spec in gen.MATERIAL_SPECS:
        if spec.name == material_name and spec.material_type == "2d":
            return gen._render_hud_icon_64(spec, size=size)
    raise KeyError(f"No 2D HUD icon material named {material_name!r}")


def generate_vending_assets(tools_root: Path, tex_size: int = DEFAULT_TEX_SIZE) -> dict:
    """Write every machine's textures and ``source_data/bz_vending.gdt`` under ``tools_root``.

    Returns ``{"materials", "images", "from_stock"}``. ``from_stock`` is False when the game's
    ``main/iw_*.iwd`` lacks the stock Speed Cola textures (a synthetic base was used instead).
    """
    import generate_bz_weapon_models as gen

    tex_dir = tools_root / "texture_assets" / ASSET_SUBDIR
    tex_dir.mkdir(parents=True, exist_ok=True)
    paths, from_stock = generate_vending_textures(
        tex_dir,
        [tools_root / "main"],
        body_size=tex_size * 2,
        logo_size=tex_size,
        write_tga=gen.write_tga_rgba,
        render_icon=render_named_hud_icon,
    )
    entries: dict[str, tuple[object, dict[str, str]]] = {}
    for spec in VENDING_MACHINE_SPECS:
        entries.update(vending_material_entries(spec.perk_id, paths[spec.perk_id]))
    gdt_dir = tools_root / "source_data"
    gdt_dir.mkdir(parents=True, exist_ok=True)
    (gdt_dir / GDT_FILENAME).write_text(gen.build_gdt_text(entries, []), encoding="ascii")
    return {"materials": list(VENDING_MATERIALS), "images": list(VENDING_IMAGES), "from_stock": from_stock}
