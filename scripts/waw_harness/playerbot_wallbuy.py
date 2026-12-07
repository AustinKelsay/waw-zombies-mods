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
from dataclasses import dataclass, field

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
    outcome: str  # "pressed" | "prompt_lost" | "no_post_stop_frame"
    trace: list = field(default_factory=list)


def buy_wall(expected, *, next_frame, log, read_prompt, press, back_up, retries=WALL_RETRIES):
    """Stop, certify, then press only on a certified frame that still reads ``expected``.

    ``press(frame)`` holds Use and returns whether the HUD confirmed the purchase; it is
    called at most once. ``back_up()`` dispatches one bounded back-up; it runs only after a
    certified frame that reads a different, labelled prompt. The loop is bounded by
    ``retries`` certifications, so an overshoot that never recovers ends the purchase.
    """
    trace = []
    for round_number in range(1, retries + 1):
        frame, label = certify_post_stop_frame(next_frame, log, read_prompt)
        if frame is None:
            trace.append({"round": round_number, "outcome": "no_post_stop_frame"})
            return WallBuy("no_post_stop_frame", trace)
        entry = {"round": round_number, "frame_t": frame.t_mono, "prompt": label,
                 "last_edge": last_movement_edge(log)}
        trace.append(entry)
        if label == expected:
            entry["confirmed_by_hud"] = bool(press(frame))
            entry["pressed"] = True
            return WallBuy("pressed", trace)
        if round_number == retries:
            break
        back_up()
        trace.append({"round": round_number, "backed_up": True})
    return WallBuy("prompt_lost", trace)


def debit_confirmed(labels, *, before, price, gun, frame_t, since) -> bool:
    """The HUD shows the wall's price debited and the Kar98k band, on a frame after the press.

    ``before`` is the balance the purchase was decided from; ``since`` is the monotonic time
    the press began. Both the score and the weapon band must read on the same frame.
    """
    score = labels.get("visible_score")
    return (frame_t > since and type(score) is int and score <= before - price
            and labels.get("equipped") == gun)
