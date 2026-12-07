"""Local Player Bot control loop, independent of capture, planning and recording.

A capture producer submits visible observations and locally selected Chords. A goal
picker receives only GoalRequests and returns a token plus one declared objective.
It never receives the display. No user callback runs under the controller lock.
One controller has exclusive ownership of its display for its lifetime; a separate
watchdog expires acquisitions even if the producer or goal picker stops responding.
All times use the same monotonic timebase as capture.Frame.t_mono.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from waw_harness.capture import Frame
from waw_harness.input import MAX_HOLD_S, InputError

Control = str | int
GAMEPLAY_CONTROLS = frozenset(("w", "a", "s", "d", "r", "f", "1", "space", "Shift_L", "Control_L", 1, 3))
MAX_LOOK_DELTA = 512


@dataclass(frozen=True)
class Observation:
    captured_at: float
    pixels: bytes
    landmark: str | None = None

    @classmethod
    def from_frame(cls, frame: Frame, pixels: bytes, landmark: str | None = None) -> Observation:
        """Use the capture midpoint, not delivery time or engine telemetry."""
        return cls(frame.t_mono, pixels, landmark)


@dataclass(frozen=True)
class Chord:
    controls: tuple[Control, ...] = ()
    look: tuple[int, int] = (0, 0)
    hold_s: float = 0.25

    def __post_init__(self):
        if (len(set(self.controls)) != len(self.controls)
                or any(type(c) not in (str, int) or c not in GAMEPLAY_CONTROLS for c in self.controls)):
            raise ValueError("Chord must contain distinct ordinary gameplay controls")
        if len(self.look) != 2 or any(type(d) is not int or abs(d) > MAX_LOOK_DELTA for d in self.look):
            raise ValueError("Relative look exceeds bounded delta")
        if not 0 < self.hold_s <= MAX_HOLD_S:
            raise ValueError("Chord requires a bounded hold duration")


@dataclass(frozen=True)
class GoalRequest:
    token: int
    observation: Observation
    objectives: tuple[str, ...]
    expires_at: float


class PlayerController:
    """Accept fresh observations and bounded chords; never wait for a goal reply.

    Supply a focus_probe (e.g. lambda: display.is_focused(window)) for independent
    focus polling, or report focus changes via focus_lost()/focus_restored() from
    an external focus event source. A blocked probe expires its focus lease; it
    never executes on the deadline/release path.
    A returned GoalRequest can be sent to a slow picker on another thread. reply()
    only installs a goal; the first observation sampled *after* that reply can act.
    Inspect rig_error after asynchronous failures, including failed releases.
    """

    def __init__(self, display, *, objectives: tuple[str, ...], clock=time.monotonic,
                 frame_timeout_s: float = 0.5, goal_timeout_s: float = 2.0,
                 stall_s: float = 3.0, reply_timeout_s: float = 1.0,
                 focus_probe: Callable[[], bool] | None = None):
        for interval in (frame_timeout_s, goal_timeout_s, stall_s, reply_timeout_s):
            if not math.isfinite(interval) or interval <= 0:
                raise ValueError("Timeouts must be finite and positive")
        if not objectives or any(not isinstance(o, str) or not o for o in objectives):
            raise ValueError("Declare allowed objectives")
        self._display = display
        self._clock = clock
        self._objectives = tuple(objectives)
        self._frame_timeout = frame_timeout_s
        self._goal_timeout = goal_timeout_s
        self._stall = stall_s
        self._reply_timeout = reply_timeout_s
        self._lock = threading.Condition()
        self._held: dict[Control, float] = {}
        self._observation_at: float | None = None
        self._landmark: str | None = None
        self._last_request_at = clock()
        self._token = 0
        self._pending: GoalRequest | None = None
        self._goal: str | None = None
        self._reply_at = 0.0
        self._goal_deadline = 0.0
        self._rig_error: str | None = None
        self._closed = False
        self._focused = focus_probe is None
        self._focus_restored_at = -math.inf
        self._focus_probe = focus_probe
        self._focus_checked_at = clock()
        self._stop_focus = threading.Event()
        self._dispatching = False
        self._acquiring: Control | None = None
        self._watchdog = threading.Thread(target=self._watch, name="playerbot-release", daemon=True)
        self._watchdog.start()
        if focus_probe is not None:
            threading.Thread(target=self._monitor_focus, name="playerbot-focus", daemon=True).start()

    @property
    def rig_error(self) -> str | None:
        with self._lock:
            return self._rig_error

    @property
    def focused(self) -> bool:
        with self._lock:
            return self._focused

    @property
    def goal(self) -> str | None:
        with self._lock:
            return self._goal

    def _edge(self, control: Control, down: bool) -> None:
        if isinstance(control, str):
            return (self._display.key_down if down else self._display.key_up)(control)
        else:
            return (self._display.button_down if down else self._display.button_up)(control)

    def _release(self, controls) -> None:
        for control in reversed(tuple(controls)):
            if self._acquiring == control:
                # Down may still arrive after this up. Neutralize now, and retry
                # after the in-flight acquisition settles. Never resume play.
                self._rig_error = f"Cannot confirm release of in-flight acquisition {control!r}"
            try:
                self._edge(control, False)
            except BaseException as exc:
                # Keep uncertain controls tracked for a final retry on close.
                self._rig_error = f"Cannot confirm release of {control!r}: {exc}"
            else:
                if self._acquiring != control:
                    del self._held[control]

    def _neutralize(self) -> None:
        self._pending = None
        self._goal = None
        self._release(self._held)

    def _expire(self, now: float) -> None:
        if self._rig_error:
            return
        if self._focus_probe is not None and now >= self._focus_checked_at + self._frame_timeout:
            self._focused = False
            self._neutralize()
        elif self._observation_at is not None and now >= self._observation_at + self._frame_timeout:
            self._neutralize()
            self._landmark = None
        elif ((self._pending and now >= self._pending.expires_at)
              or (self._goal and now >= self._goal_deadline)):
            self._neutralize()
        else:
            self._release(c for c, deadline in self._held.items() if now >= deadline)
        if self._rig_error:
            self._neutralize()

    def _watch(self) -> None:
        with self._lock:
            while not self._closed:
                now = self._clock()
                self._expire(now)
                deadlines = list(self._held.values())
                if self._focus_probe is not None:
                    deadlines.append(self._focus_checked_at + self._frame_timeout)
                if self._observation_at is not None:
                    deadlines.append(self._observation_at + self._frame_timeout)
                if self._pending:
                    deadlines.append(self._pending.expires_at)
                if self._goal:
                    deadlines.append(self._goal_deadline)
                future = [deadline - now for deadline in deadlines if deadline > now]
                # Poll minimally so an injected monotonic clock can advance without
                # requiring a producer callback to wake the independently running watchdog.
                self._lock.wait(min(future + [0.01]))

    def _monitor_focus(self) -> None:
        while not self._stop_focus.is_set():
            sampled_at = self._clock()
            try:
                focused = self._focus_probe()
            except Exception as exc:
                with self._lock:
                    if not self._closed:
                        self._rig_error = f"Focus check failed: {exc}"
                        self._neutralize()
                return
            with self._lock:
                if self._closed or self._rig_error:
                    return
                now = self._clock()
                if now >= sampled_at + self._frame_timeout:
                    self.focus_lost()
                else:
                    self._focus_checked_at = sampled_at
                    if focused and not self._focused:
                        self.focus_restored()
                    elif not focused and self._focused:
                        self.focus_lost()
                self._lock.notify_all()
            self._stop_focus.wait(0.02)

    def _send(self, operation, *args) -> None:
        # A slow acquisition/look must not monopolize the state lock. The
        # watchdog may issue an emergency up while another request is in flight.
        # Only one producer can dispatch; ambiguous in-flight downs are terminal.
        self._lock.release()
        try:
            return operation(*args)
        finally:
            self._lock.acquire()

    def _dispatch(self, chord: Chord) -> None:
        self._release(c for c in self._held if c not in chord.controls)
        if self._rig_error:
            self._neutralize()
            return
        self._dispatching = True
        try:
            for control in chord.controls:
                self._expire(self._clock())
                if self._goal is None or self._rig_error:
                    return
                if control not in self._held:
                    self._held[control] = self._clock() + chord.hold_s
                    self._acquiring = control
                    try:
                        acquired = self._send(self._edge, control, True)
                    finally:
                        self._acquiring = None
                    if acquired is False:
                        self._held.pop(control, None)
                    if self._rig_error or not self._goal or self._closed:
                        self._neutralize()
                        return
            self._expire(self._clock())
            if self._goal and not self._rig_error and chord.look != (0, 0):
                self._send(self._display.move_relative, *chord.look)
        except BaseException as exc:
            self._rig_error = f"Input dispatch failed: {exc}"
            self._neutralize()
            raise
        finally:
            self._dispatching = False
            self._expire(self._clock())
            self._lock.notify_all()

    def observe(self, observation: Observation, chord: Chord = Chord()) -> GoalRequest | None:
        """Apply a local chord from a new visible frame, or request a bounded goal.

        Landmarks are declared by the local visible-frame reader; repeats of the
        same landmark do not request goals. A bounded stall permits a new request
        if progress stops. Delayed/duplicate frames never refresh an acquisition.
        """
        with self._lock:
            now = self._clock()
            self._expire(now)
            if self._closed or self._rig_error or not self._focused or self._dispatching:
                return None
            sampled = observation.captured_at
            if (not math.isfinite(sampled) or sampled > now or sampled < self._focus_restored_at
                    or sampled + self._frame_timeout <= now
                    or (self._observation_at is not None and sampled <= self._observation_at)):
                self._neutralize()
                return None
            self._observation_at = sampled
            landmark = observation.landmark
            arrived = landmark is not None and landmark != self._landmark
            self._landmark = landmark
            stalled = now - self._last_request_at >= self._stall
            if arrived or stalled:
                self._neutralize()
                if self._rig_error:
                    return None
                self._token += 1
                self._last_request_at = now
                self._pending = GoalRequest(self._token, observation, self._objectives, now + self._reply_timeout)
                return self._pending
            if self._goal and sampled > self._reply_at:
                self._dispatch(chord)
            self._lock.notify_all()
            return None

    def reply(self, token: int, objective: str) -> bool:
        """Reject missing/late/wrong-token replies; never directly dispatch input."""
        with self._lock:
            now = self._clock()
            self._expire(now)
            if (self._closed or self._rig_error or not self._pending
                    or token != self._pending.token or objective not in self._objectives):
                return False
            self._pending = None
            self._goal = objective
            self._reply_at = now
            self._goal_deadline = now + self._goal_timeout
            self._lock.notify_all()
            return True

    def focus_lost(self) -> None:
        with self._lock:
            self._focused = False
            self._neutralize()

    def focus_restored(self) -> None:
        with self._lock:
            self._focused = True
            self._focus_restored_at = self._clock()
            self._landmark = None

    def cancel(self) -> None:
        """Terminal cancellation; no later goal or frame can resume this controller."""
        self.close()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._stop_focus.set()
            self._neutralize()
            self._lock.notify_all()
        self._watchdog.join()
        if self.rig_error:
            raise InputError(self.rig_error)

    def __enter__(self) -> PlayerController:
        return self

    def __exit__(self, *_exc):
        self.close()
