"""Frame capture with real capture timestamps, plus stdlib PNG region helpers.

``capture_frame`` records the monotonic and wall-clock time around the actual grab
(``import -window root`` or ``ffmpeg -f x11grab``), not the game-time stamp of whatever
event triggered it (the visual tour used to copy the event's ``t=`` into the frame).

The PNG helpers decode 8-bit (and packed 1/2/4-bit gray/palette) non-interlaced PNGs into
RGB(A) rows with nothing but ``zlib``, so scenarios can assert on a region's mean colour,
variance, or difference between two frames.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
import time
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class CaptureError(RuntimeError):
    pass


@dataclass(frozen=True)
class Frame:
    label: str
    path: Path
    sha256: str
    t_mono_start: float
    t_mono_end: float
    wall_time: str
    backend: str
    region: tuple[int, int, int, int] | None = None  # x, y, w, h on the root window

    @property
    def t_mono(self) -> float:
        """Midpoint of the grab, the best estimate of when the pixels were sampled."""
        return (self.t_mono_start + self.t_mono_end) / 2

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "path": str(self.path),
            "sha256": self.sha256,
            "t_mono": round(self.t_mono, 4),
            "t_mono_start": round(self.t_mono_start, 4),
            "t_mono_end": round(self.t_mono_end, 4),
            "wall_time": self.wall_time,
            "backend": self.backend,
            "region": list(self.region) if self.region else None,
        }


def available_backend() -> str | None:
    if shutil.which("import"):
        return "import"
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    return None


def capture_command(backend: str, display: str, path: Path, region: tuple[int, int, int, int] | None) -> list[str]:
    if backend == "import":
        cmd = ["import", "-window", "root"]
        if region is not None:
            x, y, w, h = region
            cmd += ["-crop", f"{w}x{h}+{x}+{y}", "+repage"]
        return cmd + [str(path)]
    if backend == "ffmpeg":
        if region is None:
            raise CaptureError("ffmpeg x11grab needs an explicit region")
        x, y, w, h = region
        return [
            "ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-video_size", f"{w}x{h}",
            "-i", f"{display}+{x},{y}", "-frames:v", "1", str(path),
        ]
    raise CaptureError(f"Unknown capture backend {backend!r}")


def capture_frame(
    display: str,
    path: Path,
    *,
    label: str | None = None,
    region: tuple[int, int, int, int] | None = None,
    backend: str | None = None,
    timeout_s: float = 5.0,
    fast_png: bool = False,
) -> Frame:
    backend = backend or available_backend()
    if backend is None:
        raise CaptureError("No frame capture backend: install ImageMagick (import) or ffmpeg")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    cmd = capture_command(backend, display, path, region)
    if fast_png and backend == "import":
        # Keep the measured capture backend and full resolution; avoid slow
        # adaptive filters/compression on the recorder's continuous stream.
        cmd[-1:-1] = ["-define", "png:compression-level=1", "-define", "png:compression-filter=0",
                      "-define", "png:color-type=2"]
    env = dict(os.environ, DISPLAY=display)
    wall = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    t_start = time.monotonic()
    try:
        subprocess.run(cmd, env=env, check=True, capture_output=True, timeout=timeout_s)
    except (OSError, subprocess.SubprocessError) as exc:
        raise CaptureError(f"{backend} capture failed: {exc}") from exc
    t_end = time.monotonic()
    if not path.is_file():
        raise CaptureError(f"{backend} wrote no file at {path}")
    return Frame(label or path.stem, path, hashlib.sha256(path.read_bytes()).hexdigest(), t_start, t_end, wall, backend, region)


def unused_frame_path(path: Path) -> Path:
    """Keep the first name stable and preserve earlier takes in a scenario's frame directory."""
    candidate = path
    take = 1
    while candidate.exists():
        take += 1
        candidate = path.with_name(f"{path.stem}__{take:02d}{path.suffix}")
    return candidate


def capture_burst(
    display: str,
    out_dir: Path,
    label: str,
    count: int,
    interval_s: float,
    **kwargs,
) -> list[Frame]:
    """``count`` frames ``interval_s`` apart (measured from each grab's start)."""
    frames: list[Frame] = []
    next_at = time.monotonic()
    for i in range(count):
        delay = next_at - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        name = f"{label}_{i:02d}"
        path = unused_frame_path(Path(out_dir) / f"{name}.png")
        frames.append(capture_frame(display, path, label=name, **kwargs))
        next_at = frames[-1].t_mono_start + interval_s
    return frames


# --------------------------------------------------------------------------------------
# PNG decode / encode (stdlib)
# --------------------------------------------------------------------------------------


@dataclass
class Image:
    width: int
    height: int
    channels: int  # 1 (gray), 3 (RGB), or 4 (RGBA)
    rows: list[bytes]

    def pixel(self, x: int, y: int) -> tuple[int, ...]:
        c = self.channels
        return tuple(self.rows[y][x * c : x * c + c])


def _chunks(data: bytes):
    if not data.startswith(PNG_SIGNATURE):
        raise CaptureError("Not a PNG")
    offset = len(PNG_SIGNATURE)
    while offset + 12 <= len(data):
        (length,) = struct.unpack(">I", data[offset : offset + 4])
        ctype = data[offset + 4 : offset + 8]
        body = data[offset + 8 : offset + 8 + length]
        offset += 12 + length
        yield ctype, body
        if ctype == b"IEND":
            return


def _unfilter(raw: bytes, height: int, stride: int, bpp: int) -> list[bytes]:
    rows: list[bytes] = []
    prev = bytearray(stride)
    pos = 0
    for _ in range(height):
        ftype = raw[pos]
        cur = bytearray(raw[pos + 1 : pos + 1 + stride])
        pos += 1 + stride
        if ftype == 1:
            for i in range(bpp, stride):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                cur[i] = (cur[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                cur[i] = (cur[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xFF
        elif ftype != 0:
            raise CaptureError(f"Bad PNG filter type {ftype}")
        rows.append(bytes(cur))
        prev = cur
    return rows


def decode_png(data: bytes) -> Image:
    width = height = depth = ctype = interlace = 0
    palette = b""
    trns = b""
    idat: list[bytes] = []
    for kind, body in _chunks(data):
        if kind == b"IHDR":
            width, height, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
    if interlace:
        raise CaptureError("Interlaced PNGs are not supported")
    samples = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if samples is None or depth not in (1, 2, 4, 8) or (depth != 8 and ctype not in (0, 3)):
        raise CaptureError(f"Unsupported PNG colour type {ctype} / depth {depth}")
    stride = (width * samples * depth + 7) // 8
    bpp = max(1, samples * depth // 8)
    rows = _unfilter(zlib.decompress(b"".join(idat)), height, stride, bpp)
    if depth != 8:
        per_byte = 8 // depth
        mask = (1 << depth) - 1
        unpacked = []
        for row in rows:
            vals = bytearray()
            for byte in row:
                for k in range(per_byte):
                    vals.append((byte >> (8 - depth * (k + 1))) & mask)
            del vals[width:]
            if ctype == 0:
                vals = bytearray(v * 255 // mask for v in vals)
            unpacked.append(bytes(vals))
        rows = unpacked
    if ctype == 3:
        has_alpha = bool(trns)
        out_rows = []
        for row in rows:
            buf = bytearray()
            for idx in row:
                buf += palette[idx * 3 : idx * 3 + 3]
                if has_alpha:
                    buf.append(trns[idx] if idx < len(trns) else 255)
            out_rows.append(bytes(buf))
        return Image(width, height, 4 if has_alpha else 3, out_rows)
    if ctype == 4:  # gray+alpha -> RGBA
        return Image(width, height, 4, [bytes(b for i in range(0, len(r), 2) for b in (r[i], r[i], r[i], r[i + 1])) for r in rows])
    return Image(width, height, samples, rows)


def read_png(path: Path) -> Image:
    return decode_png(Path(path).read_bytes())


def encode_png(image: Image) -> bytes:
    ctype = {1: 0, 3: 2, 4: 6}[image.channels]
    raw = b"".join(b"\x00" + row for row in image.rows)

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", image.width, image.height, 8, ctype, 0, 0, 0)
    return PNG_SIGNATURE + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


def write_png(image: Image, path: Path) -> Path:
    Path(path).write_bytes(encode_png(image))
    return Path(path)


def solid(width: int, height: int, rgb: Sequence[int]) -> Image:
    row = bytes(rgb) * width
    return Image(width, height, len(rgb), [row] * height)


# --------------------------------------------------------------------------------------
# Region statistics
# --------------------------------------------------------------------------------------


def _clip(image: Image, region: tuple[int, int, int, int] | None) -> tuple[int, int, int, int]:
    if region is None:
        return 0, 0, image.width, image.height
    x, y, w, h = region
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(image.width, x + w), min(image.height, y + h)
    if x1 <= x0 or y1 <= y0:
        raise CaptureError(f"Region {region} lies outside the {image.width}x{image.height} image")
    return x0, y0, x1 - x0, y1 - y0


def crop(image: Image, region: tuple[int, int, int, int]) -> Image:
    x, y, w, h = _clip(image, region)
    c = image.channels
    return Image(w, h, c, [image.rows[r][x * c : (x + w) * c] for r in range(y, y + h)])


def _color_channels(image: Image) -> int:
    return 1 if image.channels == 1 else 3


def region_mean(image: Image, region: tuple[int, int, int, int] | None = None) -> tuple[float, ...]:
    """Mean of each colour channel (alpha ignored) over the region."""
    x, y, w, h = _clip(image, region)
    c, cc = image.channels, _color_channels(image)
    sums = [0] * cc
    for r in range(y, y + h):
        row = image.rows[r][x * c : (x + w) * c]
        for ch in range(cc):
            sums[ch] += sum(row[ch::c])
    n = w * h
    return tuple(s / n for s in sums)


def region_variance(image: Image, region: tuple[int, int, int, int] | None = None) -> float:
    """Variance of per-pixel luma (Rec.601) over the region; ~0 means flat/blank."""
    x, y, w, h = _clip(image, region)
    c = image.channels
    total = total_sq = 0.0
    for r in range(y, y + h):
        row = image.rows[r]
        for px in range(x, x + w):
            i = px * c
            luma = row[i] if c == 1 else 0.299 * row[i] + 0.587 * row[i + 1] + 0.114 * row[i + 2]
            total += luma
            total_sq += luma * luma
    n = w * h
    mean = total / n
    return max(0.0, total_sq / n - mean * mean)


@dataclass(frozen=True)
class Diff:
    mean_abs: float  # mean absolute per-channel difference (0-255)
    changed_fraction: float  # fraction of pixels whose max channel delta exceeds the threshold


def region_diff(a: Image, b: Image, region: tuple[int, int, int, int] | None = None, threshold: int = 16) -> Diff:
    if (a.width, a.height) != (b.width, b.height):
        raise CaptureError(f"Image sizes differ: {a.width}x{a.height} vs {b.width}x{b.height}")
    x, y, w, h = _clip(a, region)
    ca, cb = a.channels, b.channels
    cc = min(_color_channels(a), _color_channels(b))
    total = 0
    changed = 0
    for r in range(y, y + h):
        ra, rb = a.rows[r], b.rows[r]
        for px in range(x, x + w):
            ia, ib = px * ca, px * cb
            worst = 0
            for ch in range(cc):
                d = abs(ra[ia + ch] - rb[ib + ch])
                total += d
                if d > worst:
                    worst = d
            if worst > threshold:
                changed += 1
    n = w * h
    return Diff(total / (n * cc), changed / n)
