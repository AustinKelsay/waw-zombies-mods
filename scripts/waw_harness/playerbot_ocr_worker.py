"""Off-path OCR worker for the guided Player Bot (#289, 2026-12-10 latency requirement).

One band read costs about 100 to 270 ms and a full frame about 0.9 s, so OCR never runs on the look
or combat tick. Two threads do the reading:

* the background thread runs the scene's decision bands. ``request(frame)`` never blocks. It schedules only the bands
  due now (see ``due_keys``) and merges them with what is pending, so the newest frame is read for every band still
  wanted. ``result(key)`` returns the newest completed reading if it is fresh (``MAX_AGE_S``), else ``None``.
  ``snapshot_labels()`` builds the decision labels from fresh readings only.
* the certificate thread runs certificates only. ``wait_for(key, frame)`` is the certification path: the value that
  ``key`` reads on exactly this frame, or ``None`` after a bound. It is used on the purchase, hold and escape paths,
  never on the look tick.

Certificates never queue behind background work (#289 take 17). A background batch is scheduled a scene reading at a
time, so a certificate that waited for it behind a three-band prompt read took 8 to 16 s after the stop. A certificate's
wait is bounded by its own read, ``CERTIFY_WAIT_S``. A caller that gives up cancels its queued job, so a stale frame
never holds the worker, and a read that finishes after its caller left is kept only for that exact frame.

Certification stays strict: a press needs ``wait_for("prompt", certified_frame)`` to read the expected label on that
frame, and a debit needs a score reading captured after the press. A stale reading is never used to certify. An
exception in a reader reads ``None`` (unknown) and the worker keeps running.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass

from . import playerbot_hud
from . import playerbot_ocr as ocr

# Seconds between reads of each band. 0 means "on every request" (the worker reads the newest frame).
CADENCE_S = {"prompt": 0.0, "panel": 0.0, "score": 1.0, "name": 5.0, "clip": 1.0, "reserve": 1.0}
# The score during a wall-buy hold: the debit must be seen quickly.
FAST_SCORE_CADENCE_S = 0.25
# A reading older than this (since it completed) is unknown to every caller.
MAX_AGE_S = {"prompt": 0.5, "panel": 0.5, "score": 1.2, "name": 6.0, "clip": 2.0, "reserve": 2.0}
# Bands wanted per phase. Clip and reserve are informational and always scheduled at 1 Hz outside idle.
PHASE_KEYS = {
    "idle": (),
    "shop": ("prompt", "panel", "score", "name"),
    "wall_buy": ("prompt", "panel", "score"),
}
INFORMATIONAL = ("clip", "reserve")
DECISION_KEYS = ("prompt", "panel", "score", "name")
MAX_ERRORS = 20
# How often a pumped certificate wait services its pump (seconds).
PUMP_SLICE_S = 0.02
# How long a certificate may take from its request to its reading: one prompt certificate reads three bands (about
# 0.45 s at 150 ms a band) and a certificate never waits behind background work, so this is the bound a caller sees.
CERTIFY_WAIT_S = 1.0
# Certified readings kept until their caller collects them, and certificates queued at once (a bound, never a backlog).
CERTIFY_KEEP = 32
CERTIFY_QUEUE_MAX = 8


@dataclass(frozen=True)
class Reading:
    key: str
    value: object
    frame_t: float  # the rendered frame's capture time
    done_t: float   # when the reading completed (worker clock)


class _Certificate:
    """One queued certificate. ``cancelled`` is set by a caller that gave up, so the worker never reads it."""

    __slots__ = ("key", "frame", "cancelled")

    def __init__(self, key, frame):
        self.key = key
        self.frame = frame
        self.cancelled = False


def default_readers():
    # Named panels are requested for an exact frame only. No extra work on the control tick.
    return {"prompt": ocr.read_prompt, "panel": ocr.station_panel_open, "station_panel": ocr.read_station_panel,
            "score": ocr.read_score, "repair_balance": ocr.read_repair_balance, "refill": ocr.read_refill,
            "name": ocr.read_weapon, "clip": ocr.read_clip, "reserve": ocr.read_reserve}


class OcrWorker:
    def __init__(self, readers=None, *, clock=time.monotonic, cadence=None, max_age=None):
        self._readers = dict(default_readers() if readers is None else readers)
        self._clock = clock
        self._cadence = {**CADENCE_S, **(cadence or {})}
        self._max_age = {**MAX_AGE_S, **(max_age or {})}
        self._cond = threading.Condition()
        self._phase = "idle"
        self._fast = False
        self._pending = None          # (frame, set of keys): background work only
        self._results: dict[str, Reading] = {}
        self._last_due: dict[str, float] = {}
        self._certify_queue: deque[_Certificate] = deque()  # certificates, served by their own thread
        self._certified: OrderedDict = OrderedDict()        # (key, frame capture time) -> value, exact frames only
        self._closed = False
        self.completed = 0
        self.dropped = 0              # certificates refused because the queue was full (evidence, never a reading)
        self.errors: list[str] = []
        self.thread = threading.Thread(target=self._run, name="playerbot-ocr", daemon=True)
        self.certify_thread = threading.Thread(target=self._run_certify, name="playerbot-ocr-certify", daemon=True)
        self.thread.start()
        self.certify_thread.start()

    # ----- control (never blocks on OCR) ---------------------------------------------------------

    def set_phase(self, phase: str) -> None:
        with self._cond:
            self._phase = phase

    def set_fast_score(self, on: bool) -> None:
        with self._cond:
            self._fast = bool(on)

    def due_keys(self, now: float) -> tuple[str, ...]:
        """The bands due for a request at ``now``: the phase's decision bands, plus informational ones."""
        with self._cond:
            return self._due_locked(now)

    def request(self, frame, *, now=None, keys=None) -> tuple[str, ...]:
        """Schedule the due bands for ``frame``. Returns at once; the newest frame wins, keys merge."""
        if frame is None:
            return ()
        now = self._clock() if now is None else now
        with self._cond:
            if self._closed:
                return ()
            due = tuple(keys) if keys is not None else self._due_locked(now)
            if not due:
                return ()
            for key in due:
                self._last_due[key] = now
            pending_keys = self._pending[1] if self._pending is not None else set()
            self._pending = (frame, set(pending_keys) | set(due))
            self._cond.notify_all()
            return due

    def _due_locked(self, now):
        keys = []
        phase, fast = self._phase, self._fast
        if phase == "idle":
            return ()
        for key in PHASE_KEYS.get(phase, ()) + INFORMATIONAL:
            cadence = FAST_SCORE_CADENCE_S if (fast and key == "score") else self._cadence[key]
            if now - self._last_due.get(key, float("-inf")) >= cadence:
                keys.append(key)
        return tuple(keys)

    # ----- results (never block) -------------------------------------------------------------------

    def result(self, key: str, *, now=None) -> Reading | None:
        """The newest completed reading for ``key`` if it is still fresh, else None."""
        now = self._clock() if now is None else now
        with self._cond:
            reading = self._results.get(key)
        if reading is None or not 0 <= now - reading.done_t <= self._max_age[key]:
            return None
        return reading

    def value(self, key: str, *, now=None):
        reading = self.result(key, now=now)
        return None if reading is None else reading.value

    def snapshot_labels(self, *, now=None) -> dict:
        """The decision labels from fresh readings only; clip and reserve are never included."""
        now = self._clock() if now is None else now
        prompt = self.result("prompt", now=now)
        score = self.result("score", now=now)
        name = self.result("name", now=now)
        labels = playerbot_hud.labels_from_readings(
            prompt.value if prompt is not None and prompt.value not in (None, "unknown") else None,
            score.value if score is not None else None,
            name.value if name is not None else None)
        if score is not None and score.value is not None:
            labels["score_t"] = score.frame_t  # the debit is judged on the score's own frame (#253)
        return labels

    def informational(self) -> dict:
        """The latest clip and reserve readings for evidence only. Never a decision input."""
        out = {}
        with self._cond:
            for key in INFORMATIONAL:
                reading = self._results.get(key)
                if reading is not None:
                    out[key] = {"value": reading.value, "frame_t": reading.frame_t, "done_t": reading.done_t}
        return out

    def wait_for(self, key: str, frame, *, timeout: float = CERTIFY_WAIT_S, pump=None) -> object:
        """The value ``key`` reads on exactly ``frame``, or None after ``timeout``. Certification only.

        A reading from any other frame, however fresh, is not this frame's reading and is never returned. A caller that
        gives up cancels its queued certificate, so no stale frame delays the next wait. ``pump()``, when given, runs
        every ``PUMP_SLICE_S`` while waiting (outside the lock), so the caller keeps consuming frames for the whole
        certificate (#289 take 14: a parked consumer is a frame gap).
        """
        if frame is None:
            return None
        token = (key, frame.t_mono)
        deadline = self._clock() + timeout
        with self._cond:
            if token in self._certified:
                return self._certified[token]
            certificate = _Certificate(key, frame)
            if len(self._certify_queue) < CERTIFY_QUEUE_MAX and not self._closed:
                self._certify_queue.append(certificate)
                self._cond.notify_all()
            else:
                self.dropped += 1
        try:
            while True:
                with self._cond:
                    if token in self._certified:
                        return self._certified[token]
                    remaining = deadline - self._clock()
                    if remaining <= 0 or self._closed:
                        return None
                    self._cond.wait(timeout=remaining if pump is None else min(remaining, PUMP_SLICE_S))
                if pump is not None:
                    pump()
        finally:
            with self._cond:
                certificate.cancelled = True
                try:
                    self._certify_queue.remove(certificate)
                except ValueError:
                    pass  # already taken by the certificate thread

    # ----- worker threads --------------------------------------------------------------------------

    def _read(self, key, frame):
        try:
            return self._readers[key](frame)
        except Exception as exc:  # any reader failure reads unknown; the worker keeps running
            if len(self.errors) < MAX_ERRORS:
                self.errors.append(f"{key}: {type(exc).__name__}: {exc}")
            return None

    def _certify(self, certificate):
        value = self._read(certificate.key, certificate.frame)
        with self._cond:
            self._certified[(certificate.key, certificate.frame.t_mono)] = value
            while len(self._certified) > CERTIFY_KEEP:
                self._certified.popitem(last=False)
            self.completed += 1
            self._cond.notify_all()

    def _run_certify(self):
        while True:
            with self._cond:
                while not self._certify_queue and not self._closed:
                    self._cond.wait()
                if not self._certify_queue:
                    return
                certificate = self._certify_queue.popleft()
                if certificate.cancelled:
                    continue
            self._certify(certificate)

    def _run(self):
        while True:
            with self._cond:
                while self._pending is None and not self._closed:
                    self._cond.wait()
                if self._pending is None:
                    return
                frame, keys = self._pending
                self._pending = None
            for key in sorted(keys):
                value = self._read(key, frame)
                reading = Reading(key, value, frame.t_mono, self._clock())
                with self._cond:
                    self._results[key] = reading
                    self.completed += 1
                    self._cond.notify_all()

    def close(self, timeout: float = 2.0) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()
        self.thread.join(timeout)
        self.certify_thread.join(timeout)
