"""Certified stop-then-press for the guided wall purchase (#252/#253 overshoot fix).

Attempt 6 of the guided take stopped walking, then pressed F from a frame that was
captured 0.27 ms after the last ``w`` key-up. Rendered frames lag the input by about
``FRAME_LAG_S`` (the same lag ``tests/scenarios/_common.py`` waits out), so that frame
still showed the walk that had just ended. The bot pressed from a position it had
already left, and the stock purchase never charged.

The rule implemented here:

* the stop is the last movement edge in the input log (WASD key edges and look packets),
* a frame certifies the stop only if its *capture* time is at least ``FRAME_LAG_S``
  after that edge, so its picture reflects the stopped position,
* F is pressed only if the wall prompt is still read on that certified frame,
* a certified frame that reads a different (labelled) prompt means the bot overshot:
  it backs up in bounded pieces and certifies again, for at most ``WALL_RETRIES`` rounds.

Frames that cannot be read are unknown, never "gone" and never "present". Nothing here
reads a probe, an engine coordinate or a position; every input is a rendered label or
an input-log timestamp.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from .playerbot_scene import SceneTimeline

# Rendered frames lag input by about this much (tests/scenarios/_common.py settle()).
FRAME_LAG_S = .4
MOVEMENT_KEYS = frozenset(("w", "a", "s", "d"))
KEY_EDGES = frozenset(("key_down", "key_up"))
LOOK_PACKET = "move_relative"
# The approach walks in pieces this long, so a rendered prompt stops it within one piece.
FORWARD_PIECE_S = .06
# A bounded back-up after an overshoot: a few short pieces, never a sustained reverse.
BACK_PIECE_S = .12
BACK_PIECES = 2
# Certify-and-press rounds per purchase; overshoot backs up between rounds.
WALL_RETRIES = 3
# Use is tapped, not held: pressed this long, released, then the HUD debit is polled (#289 item 4).
TAP_HOLD_S = .35
# The rendered score counts down from the pre-press balance to the price below it. In take 15's video, read with the
# score OCR, the count began at the press and first read exactly 300 about 2.1 s after it (about 1.75 s after the
# release), passing 318, 310 and 304 on the way. The old 1.5 s window closed about 0.25 s before that (#289 take 15).
TAP_POLL_S = 2.5
# Presses per purchase. A re-press needs a fresh frame whose OCR prompt reads the expected wall buy again.
WALL_PRESSES = 3
# Frames read before a certified one is found; a frame source that never yields one ends the buy.
POST_STOP_MAX_FRAMES = 60


def last_movement_edge(log) -> float | None:
    """Capture-clock time of the newest movement edge (WASD key edge or look packet) in ``log``."""
    for when, action, detail in reversed(log):
        if (action in KEY_EDGES and detail in MOVEMENT_KEYS) or action == LOOK_PACKET:
            return when
    return None


def certify_post_stop_frame(next_frame, log, read_prompt, *, max_frames=POST_STOP_MAX_FRAMES):
    """The first frame captured at least ``FRAME_LAG_S`` after the stop, with a known prompt label.

    Returns ``(frame, label)``, or ``(None, None)`` when the frame source ends or the bound is
    reached. Frames captured before the lag window are consumed and ignored, never certified.
    """
    last = last_movement_edge(log)
    threshold = -math.inf if last is None else last + FRAME_LAG_S
    for _ in range(max_frames):
        frame = next_frame()
        if frame is None:
            break
        if frame.t_mono < threshold:
            continue
        label = read_prompt(frame)
        if label is not None:
            return frame, label
    return None, None


@dataclass
class WallBuy:
    outcome: str  # "pressed" (HUD debit confirmed) | "vetoed" | "prompt_lost" | "unconfirmed" | "no_post_stop_frame"
    trace: list = field(default_factory=list)


def buy_wall(expected, *, next_frame, log, read_prompt, press, back_up, retries=WALL_RETRIES, veto=None,
             presses=WALL_PRESSES, debit_absent=None):
    """Stop, certify, then tap Use only on a certified frame whose OCR prompt reads ``expected``.

    ``press(frame)`` taps Use, polls the HUD debit, and returns whether the purchase was confirmed. A re-press
    after an unconfirmed tap needs two things on its own certified frame: the prompt reads ``expected`` again, and
    ``debit_absent(frame)`` is true, so the rendered score still reads the pre-press balance. The debit can land
    after the poll window (#289 take 15), so an unconfirmed tap is not evidence that nothing was charged: without
    ``debit_absent`` there is no re-press. At most ``presses`` taps are made. ``back_up()`` runs only
    after a certified frame that reads a different, labelled prompt. ``veto(frame)`` returns a reason when
    the certified frame shows a Station prompt or an open panel (#289 take 10); a vetoed frame never presses.
    """
    trace = []
    pressed = 0
    for round_number in range(1, retries + 1):
        frame, label = certify_post_stop_frame(next_frame, log, read_prompt)
        if frame is None:
            trace.append({"round": round_number, "outcome": "no_post_stop_frame"})
            return WallBuy("no_post_stop_frame", trace)
        entry = {"round": round_number, "frame_t": frame.t_mono, "prompt": label,
                 "last_edge": last_movement_edge(log)}
        trace.append(entry)
        if label == expected:
            if pressed and not (debit_absent is not None and debit_absent(frame)):
                entry["repress_blocked"] = "debit_not_shown_absent"
                return WallBuy("unconfirmed", trace)
            reason = veto(frame) if veto is not None else None
            if reason:
                entry["vetoed"] = reason
                return WallBuy("vetoed", trace)
            confirmed = bool(press(frame))
            pressed += 1
            entry["pressed"] = True
            entry["confirmed_by_hud"] = confirmed
            if confirmed:
                return WallBuy("pressed", trace)
            if pressed >= presses:
                return WallBuy("unconfirmed", trace)
            continue  # a re-press waits for its own fresh, confirmed prompt
        if round_number == retries:
            break
        back_up()
        trace.append({"round": round_number, "backed_up": True})
    return WallBuy("prompt_lost", trace)


class WallHoldScene:
    """The predicate polled while Use is held for a wall purchase (#253).

    Each poll takes one rendered frame, offers it to the off-loop scene/HUD worker, and
    records every completed reading on the timeline (``timeline``, when given). The worker keeps its
    10 Hz cadence through the hold, so the timeline has no gap across a blocking purchase.
    The debit is read on the polled frame itself by ``read_score`` (an exact-frame certificate), never
    from the newest background snapshot, which can be older than the debit (#289 take 15).
    """

    def __init__(self, reader, scene_log, *, phase="wall_hold", timeline=None):
        self.reader = reader
        self.scene_log = scene_log
        self.phase = phase
        # The completion timeline, when the caller keeps one. It is separate from the sampled scene_log rows.
        self.timeline = timeline
        self.confirmed = None
        # Each certified score read on a polled frame: frame time and the exact rendered value (evidence).
        self.reads = []
        self._last_t = None

    def observe(self, frame):
        """Offer one rendered frame to the worker; record the newest completed reading if it is new (as before),
        and every completion on the timeline when one is given."""
        self.reader.offer(frame)
        reading = self.reader.latest()
        if reading is not None and reading.t_mono != self._last_t:
            self._last_t = reading.t_mono
            self.scene_log.append({"at": reading.t_mono, "phase": self.phase,
                                   "recognized": bool(reading.station.get("recognized"))})
        if self.timeline is not None:
            self.timeline.drain(self.phase)
        return reading

    def frame(self, next_frame):
        """``next_frame()`` with its scene reading recorded: for the certification and back-up frames."""
        frame = next_frame()
        self.observe(frame)
        return frame

    def poll(self, next_frame, *, before, price, since, read_score):
        """The frame on which the score certifies the debit after ``since``, or None while it does not.

        The score is read on the polled frame itself (``read_score(frame)``, an exact-frame OCR certificate), never
        from the background snapshot: a background reading can be older than the debit it should show, and the take
        15 poll never saw the final 300 for that reason.
        """
        frame = next_frame()
        if frame is None:
            return None
        self.observe(frame)
        value = read_score(frame)
        self.reads.append({"t": round(frame.t_mono, 3), "score": value})
        if not debit_confirmed({"visible_score": value}, before=before, price=price,
                               frame_t=frame.t_mono, since=since):
            return None
        self.confirmed = frame
        return frame


def await_debit(scene, next_frame, *, until, before, price, since, read_score, clock=time.monotonic,
                pause=lambda: None):
    """Poll fresh frames until the certified score shows the debit, or ``clock()`` reaches ``until``.

    Returns the confirming frame, or None. The caller bounds the window; each poll takes its own fresh frame.
    """
    while clock() < until:
        if scene.poll(next_frame, before=before, price=price, since=since, read_score=read_score) is not None:
            return scene.confirmed
        pause()
    return None


def debit_confirmed(labels, *, before, price, frame_t, since) -> bool:
    """The rendered score is exactly the price lower than ``before``, on a frame after the press.

    ``before`` is the balance the purchase was decided from; ``since`` is the monotonic time
    the press began. The debit alone confirms the purchase (#253): the weapon name band is not
    read for the decision, because it is unreliable on the wall scenery. The engine's weapon
    list is kept as private evidence only (playerbot_integration_evidence).
    """
    score = labels.get("visible_score")
    return frame_t > since and type(score) is int and score == before - price
