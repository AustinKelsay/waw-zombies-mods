#!/usr/bin/env python3
"""Render the mod's shipped HUD icons at 256 px for the guide (docs/guide/img/icons/).

The in-game icons are drawn procedurally by `_render_hud_icon_64` in
scripts/generate_bz_weapon_models.py; this calls it at a larger size and writes
transparent PNGs. Re-run after adding or changing a HUD icon:

    python3 docs/guide/tools/render_hud_icons.py [out_dir]
"""

import os
import struct
import sys
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import generate_bz_weapon_models as g  # noqa: E402

SIZE = 256


def write_png(path: str, w: int, h: int, rgba: bytes) -> None:
    raw = b"".join(b"\x00" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def icon_specs():
    seen = {}
    for value in vars(g).values():
        if isinstance(value, (list, tuple)):
            for item in value:
                name = getattr(item, "name", None)
                if name in g.HUD_ICON_MATERIALS and name not in seen:
                    seen[name] = item
    return seen


def main() -> None:
    out = sys.argv[1] if len(sys.argv) > 1 else str(REPO_ROOT / "docs" / "guide" / "img" / "icons")
    os.makedirs(out, exist_ok=True)
    specs = icon_specs()
    for name, spec in sorted(specs.items()):
        write_png(os.path.join(out, name + ".png"), SIZE, SIZE, g._render_hud_icon_64(spec, size=SIZE))
    missing = sorted(set(g.HUD_ICON_MATERIALS) - set(specs))
    print(f"rendered {len(specs)} icons to {out}" + (f"; no spec found for {missing}" if missing else ""))


if __name__ == "__main__":
    main()
