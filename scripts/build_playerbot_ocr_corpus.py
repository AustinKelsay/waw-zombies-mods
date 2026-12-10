"""Build the golden OCR corpus crops from the real #289 captures (offline).

``tests/fixtures/playerbot_ocr/labels.json`` names each frame's source (an ``integration.mp4`` frame
number, or a full-frame PNG under the recordings root) and carries the labels read by eye. This script
cuts every frame's bands with ``waw_harness.playerbot_ocr.BANDS`` and writes them as PNG crops under
``tests/fixtures/playerbot_ocr/frames/<id>/<band>.png``.

Usage: python3 scripts/build_playerbot_ocr_corpus.py --recordings /path/to/playerbot-recordings
"""
from __future__ import annotations

import argparse
import glob
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness.capture import Image, encode_png, read_png  # noqa: E402
from waw_harness.playerbot_ocr import BANDS, CLIENT_SIZE, Picture, crop  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_ocr"


def _mp4_frame(mp4: str, index: int):
    """Exact frame ``index`` of an integration.mp4, as the 1280x720 rgb24 rows."""
    w, h = CLIENT_SIZE
    cmd = ["ffmpeg", "-v", "error", "-i", mp4, "-vf", f"select=eq(n\\,{index})", "-fps_mode", "vfr",
           "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    data = subprocess.run(cmd, capture_output=True, check=True).stdout
    if len(data) != w * h * 3:
        raise SystemExit(f"frame {index} of {mp4}: got {len(data)} bytes")
    return type("VisibleFrame", (), {"width": w, "height": h, "channels": 3, "pixels": data})()


def _source_frame(recordings: Path, source: dict):
    if source["kind"] == "mp4":
        matches = sorted(glob.glob(str(recordings / source["take"] / "playerbot_guided_integration" / "*" / "integration.mp4")))
        if not matches:
            raise SystemExit(f"no integration.mp4 under {source['take']}")
        return _mp4_frame(matches[0], source["frame"])
    image: Image = read_png(recordings / source["path"])
    if (image.width, image.height) != CLIENT_SIZE:
        raise SystemExit(f"{source['path']}: not a client frame")
    return type("VisibleFrame", (), {"width": image.width, "height": image.height,
                                     "channels": image.channels, "pixels": b"".join(image.rows)})()


def build(recordings: Path) -> int:
    labels = json.loads((FIXTURE / "labels.json").read_text())
    written = 0
    for entry in labels["frames"]:
        frame = _source_frame(recordings, entry["source"])
        for band, box in BANDS.items():
            picture: Picture = crop(frame, box)
            image = Image(picture.width, picture.height, picture.channels, picture.rows())
            path = FIXTURE / "frames" / entry["id"] / f"{band}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(encode_png(image))
            written += 1
    return written


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--recordings", type=Path, required=True)
    args = parser.parse_args(argv)
    print(f"wrote {build(args.recordings)} band crops")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
