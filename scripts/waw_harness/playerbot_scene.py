"""Off-loop reading of the rendered scene for the guided route (#252/#253).

Static-scenery recognition and HUD reads cost tens of milliseconds of pixel
work per frame. Run on the control loop they delay the next active-look packet
(the #252 gap check is 150 ms), so the control loop only *offers* each fresh
frame here and reads the most recent completed reading, which is bounded by
``SCENE_MAX_AGE_S``. A reading older than that is unknown, never reused.

The worker is latest-only: while it is busy an older pending frame is replaced,
never queued, so the reader can never fall behind the capture cadence.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

# A reading may be used only while its frame is recent; a stale one is unknown.
SCENE_MAX_AGE_S = .35
# At most one analysis per interval: ~40 ms of pixel work on every 20 fps frame
# would hold the interpreter for most of each frame and delay the look loop.
SCENE_MIN_INTERVAL_S = .1


@dataclass(frozen=True)
class SceneReading:
    t_mono: float
    station: dict
    station_wide: dict
    wall: object
    labels: dict


class SceneReader:
    """Latest-only worker: ``offer`` never blocks, ``latest`` never blocks."""

    def __init__(self, analyze, *, clock=time.monotonic, max_age=SCENE_MAX_AGE_S,
                 min_interval=SCENE_MIN_INTERVAL_S):
        self._analyze = analyze
        self._clock = clock
        self._max_age = max_age
        self._min_interval = min_interval
        self._last_start = -float("inf")
        self._condition = threading.Condition()
        self._pending = None
        self._latest = None
        self._closed = False
        self._offered = None
        self.errors = []
        self.completed = 0
        self.thread = threading.Thread(target=self._run, name="playerbot-scene-reader", daemon=True)
        self.thread.start()

    def offer(self, frame):
        """Hand the newest frame to the worker; an older pending frame is dropped."""
        with self._condition:
            if self._closed or frame is None:
                return
            if self._offered is not None and frame.t_mono <= self._offered:
                return
            self._offered = frame.t_mono
            self._pending = frame
            self._condition.notify()

    def latest(self, now=None):
        """The newest completed reading if it is still fresh, otherwise None."""
        now = self._clock() if now is None else now
        with self._condition:
            reading = self._latest
        if reading is None or not 0 <= now - reading.t_mono <= self._max_age:
            return None
        return reading

    def newest(self):
        """The newest completed reading whatever its age: evidence only, never a decision input."""
        with self._condition:
            return self._latest

    def age(self, now=None):
        """Seconds since the newest completed reading's frame, fresh or not; None when there is none.

        Evidence only: a stale reading is still unknown to ``latest``.
        """
        now = self._clock() if now is None else now
        with self._condition:
            reading = self._latest
        return None if reading is None else now - reading.t_mono

    def read_through(self, frame, timeout=1.5):
        """Bounded wait for this frame's own reading; for the one-time scenario start only.

        The look loop never waits here: after the start it uses ``latest``.
        """
        self.offer(frame)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            reading = self.latest()
            if reading is not None and reading.t_mono >= frame.t_mono:
                return reading
            time.sleep(.005)
        return None

    def close(self, timeout=2.0):
        with self._condition:
            self._closed = True
            self._pending = None
            self._condition.notify_all()
        self.thread.join(timeout)

    def _run(self):
        while True:
            with self._condition:
                while not self._closed and (self._pending is None
                                            or self._clock() - self._last_start < self._min_interval):
                    timeout = max(0.0, self._last_start + self._min_interval - self._clock())
                    self._condition.wait(timeout if self._pending is not None else None)
                if self._closed:
                    return
                frame, self._pending = self._pending, None
                self._last_start = self._clock()
            try:
                reading = self._analyze(frame)
            except Exception as exc:  # an unreadable frame is unknown, not fatal
                self.errors.append(str(exc))
                continue
            with self._condition:
                if self._latest is None or reading.t_mono >= self._latest.t_mono:
                    self._latest = reading
                self.completed += 1


class SceneTimeline:
    """Every completed reading, once and in completion order: the scene evidence the gap check reads.

    The timeline records what the worker completed, not what the control loop happened to sample. Take 15
    sampled the reader only once per handoff pass, and each pass waits 0.6 to 0.9 s on OCR, so its timeline
    showed 92 gaps the reader never had. ``drain`` is called wherever the control loop pumps frames, so every
    completion is recorded at its own time, whichever phase (certificate wait, hold, decision) was running.
    """

    def __init__(self, reader, log):
        self.reader = reader
        self.log = log
        self._last = None

    def observe(self, frame, phase):
        """Offer every delivered frame, even on a turn that needs no scene decision.

        Only the reader's completions belong in the timeline. A poll with
        no new frame can still collect a previously pending reading.
        """
        if frame is not None:
            self.reader.offer(frame)
        self.drain(phase)
        return frame

    def drain(self, phase):
        """Append the newest completed reading if it is new; return it (or None when there is none yet)."""
        reading = self.reader.newest()
        if reading is None or reading.t_mono == self._last:
            return reading
        self._last = reading.t_mono
        self.log.append({"at": reading.t_mono, "phase": phase,
                         "recognized": bool(reading.station.get("recognized"))})
        return reading


def analyze_frame(frame, *, weapon_exemplars=(), prompt_exemplars=(), ocr=None) -> SceneReading:
    """Every static-scenery and HUD reading for one rendered frame (worker thread only).

    With an ``OcrWorker``, the text labels are the worker's fresh readings: this never waits for OCR, so a
    scene reading costs the pixel readers only. Without one (tests), the labels are read synchronously.
    """
    from waw_harness.playerbot_hud import shop_labels
    from waw_harness.playerbot_navigation import station_scene
    from waw_harness.playerbot_wall import wall_scene

    if ocr is not None:
        ocr.request(frame)
        labels = ocr.snapshot_labels()
    else:
        labels = shop_labels(frame, weapon_exemplars=weapon_exemplars, prompt_exemplars=prompt_exemplars)
    return SceneReading(frame.t_mono, station_scene(frame), station_scene(frame, wide=True), wall_scene(frame),
                        labels)
