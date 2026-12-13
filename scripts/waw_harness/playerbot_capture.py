"""One rendered capture feeds the uncut diagnostic clip and visual route.

The route consumes the latest fresh RGB frame, never a queued or reused frame.
No capture worker has an input owner or a combat observation.
"""
from __future__ import annotations

import queue
import re
import subprocess
import threading
import time
from pathlib import Path

from waw_harness.playerbot import FRESH_FRAME_S, VisibleFrame


def _grab_client(display: str, region: tuple[int, int, int, int]) -> list[str]:
    x, y, width, height = region
    return ["-probesize", "32", "-analyzeduration", "0", "-f", "x11grab", "-framerate", "20",
            "-video_size", f"{width}x{height}", "-draw_mouse", "0", "-i", f"{display}+{x},{y}"]


def _uncut_clip(path: Path) -> list[str]:
    # Keep the microsecond x11grab clock. Rounding input times to 20 Hz can
    # turn a jittery pair into a duplicate timestamp followed by a false gap.
    return ["-c:v", "libx264", "-threads:v", "2", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-fps_mode", "passthrough", "-enc_time_base:v", "1:1000000", str(path)]


def diagnostic_clip_command(display: str, region: tuple[int, int, int, int], path: Path) -> list[str]:
    """Record the game client alone for the scripted movement and landmark checks."""
    return ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-filter_threads", "1",
            *_grab_client(display, region), *_uncut_clip(path)]


class CaptureClock:
    """Correlate x11grab's microsecond wall-clock PTS with host monotonic time."""

    def __init__(self, wall_to_mono):
        self.offset = wall_to_mono
        self.index = -1
        self.pts = -1

    def parse(self, line):
        match = re.search(r"Parsed_showinfo_\d+.*\bn:\s*(\d+)\s+pts:\s*(\d+)", line)
        if not match:
            return None
        index, pts = map(int, match.groups())
        if index != self.index + 1 or pts <= self.pts:
            raise ValueError("Non-contiguous rendered capture metadata")
        self.index, self.pts = index, pts
        return index, pts / 1_000_000 + self.offset


class FrameMailbox:
    """Bounded latest-only exchange; observation tokens cannot be reused."""

    def __init__(self, *, clock=time.monotonic):
        self.clock = clock
        self.condition = threading.Condition()
        self.latest = None
        self.delivered = -float("inf")
        self.error = None

    def publish(self, frame):
        with self.condition:
            if self.latest is not None and frame.t_mono <= self.latest.t_mono:
                raise ValueError("Non-increasing rendered capture time")
            self.latest = frame
            self.condition.notify_all()

    def fail(self, error):
        with self.condition:
            self.error = error
            self.condition.notify_all()

    def poll(self):
        """The newest fresh frame not yet delivered, or None at once. Never waits (#289 take 14 hold pump)."""
        try:
            return self.take(timeout=0)
        except TimeoutError:
            return None

    def take(self, *, timeout=.3):
        def ready():
            return (self.error is not None or (self.latest is not None
                    and self.latest.t_mono > self.delivered
                    and 0 <= self.clock() - self.latest.t_mono < FRESH_FRAME_S))

        with self.condition:
            if not self.condition.wait_for(ready, timeout):
                raise TimeoutError("No new fresh rendered capture")
            if self.error is not None:
                raise RuntimeError("Rendered capture failed") from self.error
            self.delivered = self.latest.t_mono
            return self.latest


class RenderedClip:
    """A single x11grab split into a timestamped RGB stream and uncut MP4."""

    def __init__(self, display, region, clip: Path, log: Path):
        self.width, self.height = region[2:]
        self.clip, self.log = clip, log
        self.mailbox = FrameMailbox()
        self.metadata = queue.Queue()
        self.frames = 0
        self.max_latency_s = 0.
        self.capture_times = []
        self.delivery_times = []
        self.errors = []
        self.closing = False
        # x11grab uses a 1/1,000,000 time base with Unix wall-clock PTS.
        # The video branch begins at zero; the route retains original PTS.
        self.clock = CaptureClock(time.monotonic() - time.time())
        self.process = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-nostats", "-loglevel", "info", "-copyts",
             *_grab_client(display, region),
             "-filter_complex", "[0:v]split=2[clip][raw];[clip]setpts=PTS-STARTPTS[video];"
             "[raw]showinfo=checksum=0[route]",
             "-map", "[video]", *_uncut_clip(clip),
             "-map", "[route]", "-c:v", "rawvideo", "-threads:v", "1",
             "-pix_fmt", "rgb24", "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.workers = [threading.Thread(target=worker, daemon=True, name=name)
                        for worker, name in ((self._timestamps, "playerbot-video-pts"),
                                             (self._pixels, "playerbot-video-frames"))]
        for worker in self.workers:
            worker.start()

    def _failed(self, error):
        self.errors.append(str(error))
        self.mailbox.fail(error)

    def _timestamps(self):
        try:
            with self.log.open("wb") as log:
                for raw in self.process.stderr:
                    log.write(raw)
                    item = self.clock.parse(raw.decode("utf-8", errors="replace"))
                    if item is not None:
                        self.metadata.put(item)
        except Exception as exc:
            self._failed(exc)
        finally:
            self.metadata.put(None)

    def _pixels(self):
        frame_bytes = self.width * self.height * 3
        try:
            while True:
                pixels = self.process.stdout.read(frame_bytes)
                if not pixels:
                    if not self.closing:
                        raise RuntimeError("Rendered capture ended unexpectedly")
                    break
                if len(pixels) != frame_bytes:
                    raise RuntimeError("Truncated rendered capture frame")
                item = self.metadata.get(timeout=2)
                if item is None or item[0] != self.frames:
                    raise ValueError("Rendered bytes do not match capture PTS")
                captured_at = item[1]
                self.max_latency_s = max(self.max_latency_s, time.monotonic() - captured_at)
                self.mailbox.publish(VisibleFrame(captured_at, self.width, self.height, pixels, 3))
                self.frames += 1
                self.capture_times.append(captured_at)
        except Exception as exc:
            self._failed(exc)

    def frame(self):
        frame = self.mailbox.take(timeout=4 if self.mailbox.latest is None else .3)
        self.delivery_times.append((frame.t_mono, time.monotonic()))
        return frame

    def pump(self):
        """The newest fresh frame if one is ready, else None. Used while the control thread holds a key or waits on
        an OCR certificate, so the frame stream keeps being consumed (a delivery is a consumer take, as in frame())."""
        frame = self.mailbox.poll()
        if frame is not None:
            self.delivery_times.append((frame.t_mono, time.monotonic()))
        return frame

    def close(self):
        self.closing = True
        if self.process.poll() is None:
            try:
                self.process.stdin.write(b"q\n")
                self.process.stdin.flush()
                self.process.wait(timeout=15)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()
                self.process.wait()
        for worker in self.workers:
            worker.join(3)
            if worker.is_alive():
                self.errors.append(f"{worker.name} did not finish")
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            stream.close()

    def report(self):
        return {"frame_count": self.frames, "max_pipe_latency_s": self.max_latency_s,
                "errors": self.errors, "returncode": self.process.returncode,
                "delivery_count": len(self.delivery_times),
                "delivery_gaps": [(a[0], b[0]) for a,b in zip(self.delivery_times, self.delivery_times[1:])
                                  if b[0] - a[0] >= FRESH_FRAME_S],
                "capture_pts_gaps": [(a, b) for a,b in zip(self.capture_times, self.capture_times[1:])
                                     if b-a > .15]}
