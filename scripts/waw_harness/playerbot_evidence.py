"""Private-to-harness writer for a Player Bot attempt (#220).

Artifact paths in attempt.json and generated frame sources are relative to its
directory. The writer does not interpret Grader fields or expose the combined
timeline to the Player. Call record_event from the input/observer producers,
record_frame on the capture producer, and finalize after stopping all producers.

Rolling clip budget: last 6 seconds, at most 16 MiB of encoded PNG payloads and
120 frames. Eviction drops oldest images first, never their event metadata.
No rolling images are written during capture. At finalization disk use is the
retained PNG payload plus a small HTML/JSON index (bounded by the frame count).
Capture should reuse a scratch file outside the bundle, not archive every grab.
Explicit proof frames are separately saved on the capture producer; neither
proof images nor the lossless event journal consume the rolling clip budget.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import struct
import threading
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from waw_harness.capture import Frame, PNG_SIGNATURE

LEAD_IN_MS = 6000
CLIP_MAX_BYTES = 16 * 1024 * 1024
CLIP_MAX_FRAMES = 120


def _complete_png(png: bytes, digest: str) -> bool:
    """Validate the captured byte stream without decoding or re-encoding pixels."""
    if not png.startswith(PNG_SIGNATURE) or hashlib.sha256(png).hexdigest() != digest:
        return False
    offset = len(PNG_SIGNATURE)
    view = memoryview(png)
    have_header = have_data = False
    while offset + 12 <= len(view):
        length, kind = struct.unpack_from(">I4s", view, offset)
        end = offset + 8 + length
        if end + 4 > len(view):
            return False
        body = view[offset + 4:end]
        if zlib.crc32(body) != struct.unpack_from(">I", view, end)[0]:
            return False
        if not have_header:
            if kind != b"IHDR" or length != 13:
                return False
            width, height = struct.unpack_from(">II", view, offset + 8)
            if not width or not height:
                return False
            have_header = True
        elif kind == b"IDAT":
            have_data |= length > 0
        elif kind == b"IEND":
            return have_data and length == 0 and end + 4 == len(view)
        offset = end + 4
    return False


@dataclass
class ClipFrame:
    event: dict
    png: bytes
    path: str

    @property
    def t_ms(self) -> float:
        return self.event["t_ms"]


def _frame_player(timeline: dict) -> str:
    # Only generated relative paths and numeric timestamps go into this HTML.
    return """<!doctype html>
<meta charset="utf-8"><title>Player Bot failure lead-in</title>
<style>
body { background:#161616; color:#eee; font:16px system-ui; max-width:1100px; margin:1em auto; padding:0 1em }
img { display:block; max-width:100%; max-height:75vh; margin:1em auto; }
button,input { font:inherit; } input { width:60%; } output { display:block; }
</style>
<h1>Player Bot failure lead-in</h1>
<p>Recorded captures at their actual intervals. Gaps show the last available
capture, not interpolated gameplay. Open attempt.json for the full timeline.</p>
<button id="play">Play</button> <button id="restart">Restart</button>
<input id="seek" type="range" min="0" step="any" value="0" aria-label="Seek playback">
<output id="time"></output><img id="frame" alt="Recorded game frame">
<script id="timeline" type="application/json">""" + json.dumps(timeline) + """</script>
<script>
const {frames, end_ms} = JSON.parse(document.getElementById("timeline").textContent);
const first = frames[0].t_ms, duration = end_ms - first;
const play = document.getElementById("play"), seek = document.getElementById("seek");
const frame = document.getElementById("frame"), time = document.getElementById("time");
let elapsed = 0, origin = null, shown = -1, animation = null;
const images = frames.map(info => { const img = new Image(); img.src = info.path; return img; });
seek.max = duration;
function render(ms) {
  elapsed = Math.max(0, Math.min(duration, ms));
  seek.value = elapsed;
  let i = 0;
  while (i + 1 < frames.length && frames[i + 1].t_ms <= first + elapsed) i++;
  if (shown !== i) { frame.src = images[i].src; shown = i; }
  time.textContent = `Attempt: ${((first + elapsed)/1000).toFixed(3)}s · Captured: ${(frames[i].t_ms/1000).toFixed(3)}s`;
}
function pause() {
  origin = null; play.textContent = "Play";
  if (animation !== null) cancelAnimationFrame(animation);
  animation = null;
}
function tick(now) {
  if (origin === null) return;
  render(now - origin);
  if (elapsed >= duration) pause(); else animation = requestAnimationFrame(tick);
}
play.onclick = () => {
  if (origin !== null) { pause(); return; }
  if (elapsed >= duration) render(0);
  origin = performance.now() - elapsed;
  play.textContent = "Pause";
  animation = requestAnimationFrame(tick);
};
document.getElementById("restart").onclick = () => { pause(); render(0); };
seek.oninput = () => { pause(); render(Number(seek.value)); };
render(0);
</script>
"""


class PlayerBotEvidence:
    """Collect one attempt's raw observations, then publish portable evidence."""

    def __init__(
        self, directory: Path, *, attempt_id: str, started_mono: float,
        build_id: str | None, build_digest: str | None, settings: dict | None,
        route_version: str | None, controller_version: str | None,
        calibration_id: str | None, lead_in_ms: int = LEAD_IN_MS,
        clip_max_bytes: int = CLIP_MAX_BYTES, clip_max_frames: int = CLIP_MAX_FRAMES,
    ):
        if lead_in_ms <= 0 or clip_max_bytes <= 0 or clip_max_frames <= 0:
            raise ValueError("clip budgets must be positive")
        self.directory = directory
        self.started_mono = started_mono
        self.metadata = copy.deepcopy({
            "schema_version": 1,
            "attempt_id": attempt_id,
            "build_id": build_id,
            "build_digest": build_digest,
            "settings": settings,
            "route_version": route_version,
            "controller_version": controller_version,
            "calibration_id": calibration_id,
        })
        self.lead_in_ms = lead_in_ms
        self.clip_max_bytes = clip_max_bytes
        self.clip_max_frames = clip_max_frames
        self._lock = threading.Lock()
        self._events: list[dict] = []
        self._rolling: list[ClipFrame] = []
        self._rolling_bytes = 0
        self._last_ms = 0.0
        self._captures = 0
        self._usable_captures = 0
        self._closed = False
        self._links: dict | None = None

    def _relative_ms(self, t_mono: float) -> float:
        t_ms = (t_mono - self.started_mono) * 1000
        if not math.isfinite(t_ms) or t_ms < 0:
            raise ValueError("evidence timestamp must be finite and not precede the attempt")
        return round(t_ms, 6)  # nanosecond resolution, in milliseconds

    def _add_event(self, event: dict) -> None:
        if self._closed:
            raise RuntimeError("attempt already finalized")
        self._events.append(event)
        self._last_ms = max(self._last_ms, event["t_ms"])

    def record_event(self, t_mono: float, kind: str, fields: dict, source) -> None:
        """Keep the full JSON observation, including null fields/sources.

        No disk I/O or JSON encoding happens on this path. A short lock only
        protects the event append; callers should provide small JSON metadata,
        not image data. The Grader owns kind-specific field semantics.
        """
        event = {
            "t_ms": self._relative_ms(t_mono), "kind": kind,
            "fields": copy.deepcopy(fields), "source": copy.deepcopy(source),
        }
        with self._lock:
            self._add_event(event)

    @property
    def rolling_usage(self) -> dict:
        """Payload and frame count currently retained in the rolling buffer."""
        with self._lock:
            return {"bytes": self._rolling_bytes, "frames": len(self._rolling)}

    def _evict(self, reason: str) -> None:
        oldest = self._rolling.pop(0)
        self._rolling_bytes -= len(oldest.png)
        capture = oldest.event["fields"]["capture"]
        capture["clip_missing_reason"] = reason
        if oldest.event["source"] == oldest.path:
            oldest.event["source"] = None
            capture["image_missing_reason"] = reason

    def _prune(self) -> None:
        while self._rolling and self._rolling[0].t_ms < self._last_ms - self.lead_in_ms:
            self._evict("outside_lead_in")
        while self._rolling_bytes > self.clip_max_bytes or len(self._rolling) > self.clip_max_frames:
            self._evict("clip_budget")

    def record_frame(
        self, frame: Frame, png: bytes | None, *, proof: bool = False,
        fields: dict | None = None,
    ) -> str | None:
        """Record a capture and optionally permanently retain it as key proof.

        The capture producer supplies immutable PNG bytes (None for missing).
        Existing Frame metadata is copied without the machine-local path.
        Grader observations can accompany it in fields; 'capture' is reserved
        for writer metadata. Proof writes happen only on this producer, outside
        the input-event lock. Missing/truncated images remain timeline events.
        """
        capture = frame.to_dict()
        del capture["path"]
        missing = None
        if png is None:
            missing = "capture_missing"
        elif not _complete_png(png, frame.sha256):
            missing = "capture_truncated_or_invalid"
        observations = copy.deepcopy(fields) if fields is not None else {}
        if "capture" in observations:
            raise ValueError("'capture' is reserved for capture metadata")
        observations["capture"] = capture
        capture.update(image_missing_reason=missing, clip_missing_reason=missing, proof_requested=proof)
        event = {"t_ms": self._relative_ms(frame.t_mono), "kind": "frame", "fields": observations, "source": None}
        with self._lock:
            index = len(self._events)
            self._add_event(event)
            self._captures += 1
            if missing is None:
                self._usable_captures += 1
                if len(png) > self.clip_max_bytes:
                    capture["clip_missing_reason"] = "clip_budget"
                    capture["image_missing_reason"] = "clip_budget"
                else:
                    path = f"clip_frames/{index:08d}.png"
                    event["source"] = path
                    self._rolling.append(ClipFrame(event, png, path))
                    self._rolling_bytes += len(png)
                    # Captures from separate producers may arrive after newer events.
                    self._rolling.sort(key=lambda sample: sample.t_ms)
            self._prune()

        if proof and missing is None:
            rel = f"proof/{index:08d}.png"
            path = self.directory / rel
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(png)
            except OSError as exc:
                with self._lock:
                    capture["proof_missing_reason"] = f"{type(exc).__name__}: {exc}"
            else:
                with self._lock:
                    event["source"] = rel
                    capture["image_missing_reason"] = None
                return rel
        return None

    def _write_clip(self) -> tuple[str | None, str | None]:
        if not self._rolling:
            reason = ("no_frames_captured" if not self._captures else
                      "no_usable_frames" if not self._usable_captures else "no_frames_in_lead_in_or_budget")
            return None, reason
        directory = self.directory / "clip_frames"
        directory.mkdir(exist_ok=True)
        frames = []
        for sample in self._rolling:
            (self.directory / sample.path).write_bytes(sample.png)
            frames.append({"t_ms": sample.t_ms, "path": sample.path})
        timeline = {"frames": frames, "end_ms": self._last_ms}
        (self.directory / "clip_timeline.json").write_text(json.dumps(timeline) + "\n", encoding="utf-8")
        (self.directory / "clip.html").write_text(_frame_player(timeline), encoding="utf-8")
        return "clip.html", None

    def finalize(
        self, *, status: str, errors: list[str], blocked_reason: str,
        ended_mono: float | None = None,
    ) -> dict:
        """Flush after producers stop; return relative scenario report links.

        When supplied, ended_mono anchors the lead-in at the actual attempt
        end, including time after the last observed frame or event.
        """
        with self._lock:
            if self._links is not None:
                return dict(self._links)
            if ended_mono is not None:
                self._last_ms = max(self._last_ms, self._relative_ms(ended_mono))
            self._closed = True
            self._prune()
        # No producer lock is held during filesystem work.
        self.directory.mkdir(parents=True, exist_ok=True)
        clip_error = None
        try:
            clip, reason = self._write_clip()
        except OSError as exc:
            # An optional clip failing must not erase the journal or scenario report.
            clip, reason = None, "clip_write_failed"
            clip_error = f"{type(exc).__name__}: {exc}"
            while self._rolling:
                self._evict(reason)
        events = sorted(self._events, key=lambda event: event["t_ms"])
        with (self.directory / "events.jsonl").open("w", encoding="utf-8") as stream:
            for event in events:
                stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
        manifest = {
            **self.metadata,
            "events": "events.jsonl",
            "clip": clip,
            "clip_missing_reason": reason,
            "clip_error": clip_error,
            "clip_timeline": "clip_timeline.json" if clip else None,
            "clip_budget": {
                "lead_in_ms": self.lead_in_ms,
                "max_png_bytes": self.clip_max_bytes,
                "max_frames": self.clip_max_frames,
                "retained_png_bytes": self._rolling_bytes,
                "retained_frames": len(self._rolling),
            },
            "end_ms": self._last_ms,
            "failure": {"status": status, "errors": list(errors), "blocked_reason": blocked_reason or None},
        }
        (self.directory / "attempt.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8",
        )
        self._links = {"manifest": "playerbot/attempt.json", "clip": f"playerbot/{clip}" if clip else None,
                       "clip_missing_reason": reason}
        with self._lock:
            self._rolling.clear()
            self._rolling_bytes = 0
            self._events.clear()
        return dict(self._links)


def replay_clip(
    manifest_path: Path, *, clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[tuple[float, bytes]]:
    """Replay PNG bytes and attempt-relative timestamps at original intervals.

    A headless consumer can render or inspect each yielded capture. The HTML
    player uses the same timeline, including the trailing elapsed time. A
    virtual clock allows deterministic replay on a machine without a display.
    """
    directory = manifest_path.parent
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest["clip"]:
        raise ValueError(f"No clip: {manifest['clip_missing_reason']}")
    timeline = json.loads((directory / manifest["clip_timeline"]).read_text(encoding="utf-8"))
    frames = timeline["frames"]
    first_ms = frames[0]["t_ms"]
    start = clock()

    def wait_until(t_ms: float) -> None:
        delay = start + (t_ms - first_ms) / 1000 - clock()
        if delay > 0:
            sleep(delay)

    for frame in frames:
        png = (directory / frame["path"]).read_bytes()
        wait_until(frame["t_ms"])
        yield frame["t_ms"], png
    wait_until(timeline["end_ms"])
