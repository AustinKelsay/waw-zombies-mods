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
# The debit is judged on the score that settles after the press. Take 16's integration.mp4, read at 20 fps with the score
# OCR, puts the count's start .32 s after the press, the first read at its floor 2.17 s after it, and the first stable pair
# at that floor (310 from a pre-press 510) at 2.22 s after it; the count then holds 310 until 88.75 s of the clip. Take 15
# measured the same shape (300 at about 2.1 s). Live polls were .4-.65 s apart, so a settled pair can need two polls after
# that. The window runs from the PRESS, not the release, and is pinned at 5 s: about twice the measured settle plus margin.
DEBIT_SETTLE_MAX_S = 5.0
# A read is a count value only if it is no lower than ``price * (1 + DEBIT_OVERSHOOT_PRICES)`` below the pre-press balance:
# the score OCR misreads a settled count as 4, 37, 7 or 0 mid-animation (take 16, take 16's video at 82.4-82.6 s).
DEBIT_OVERSHOOT_PRICES = 1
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
             presses=WALL_PRESSES, debit_absent=None, max_frames=POST_STOP_MAX_FRAMES):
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
        frame, label = certify_post_stop_frame(next_frame, log, read_prompt, max_frames=max_frames)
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

    def poll(self, next_frame, *, settle, read_score):
        """The frame on which the settle confirms the debit, or None while it does not.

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
        if not settle.offer(frame.t_mono, value):
            return None
        self.confirmed = frame
        return frame


def await_debit(scene, next_frame, *, until, before, price, since, read_score, clock=time.monotonic,
                pause=lambda: None):
    """Poll fresh frames until the debit settles, or ``clock()`` reaches ``until``; then close the window.

    ``before`` is the balance read at the press and ``since`` the press time. Returns the finished DebitSettle: its
    ``state`` is the verdict (confirmed, no_debit, wrong_amount, in_progress or unread). The caller bounds the window
    with ``until``, normally ``settle.deadline``; each poll takes its own fresh frame.
    """
    settle = DebitSettle(before=before, price=price, since=since)
    while clock() < until and not settle.confirmed:
        scene.poll(next_frame, settle=settle, read_score=read_score)
        if settle.confirmed:
            break
        pause()
    settle.finish()
    return settle


class DebitSettle:
    """The wall debit, judged from certified score reads taken after the press (#289 take 16).

    ``before`` is the balance read at the press, never an older decision read, and ``price`` the published price. A read
    is accepted as a count value when it is at most ``before`` (a rise is never a debit) and at least
    ``before - price * (1 + DEBIT_OVERSHOOT_PRICES)``. Unreadable reads are neither accepted nor counted. Two consecutive
    accepted reads at ``before - price`` settle the debit as confirmed, at once.

    When the window closes, the last two accepted reads give the verdict: equal at ``before`` is ``no_debit``, equal at
    another value is ``wrong_amount`` (recorded, never confirmed), and anything else is ``in_progress``. With no accepted
    read it is ``unread``. Only ``no_debit`` lets a press be repeated.
    """

    def __init__(self, *, before, price, since):
        self.before = before
        self.price = price
        self.since = since
        self.floor = before - price
        self.low = before - price * (1 + DEBIT_OVERSHOOT_PRICES)
        self.reads = []
        self.confirmed_t = None
        self.state = None
        self.settled = None
        self._valid = []
        self._last_t = since

    @property
    def confirmed(self) -> bool:
        return self.confirmed_t is not None

    @property
    def deadline(self) -> float:
        return self.since + DEBIT_SETTLE_MAX_S

    def valid_values(self) -> list:
        return [value for _, value in self._valid]

    def offer(self, t, value) -> bool:
        """Judge one certified read taken at monotonic time ``t``. True when it settles the debit as confirmed."""
        if self.state is not None or not t > self._last_t:
            return self.confirmed
        self._last_t = t
        if type(value) is not int:
            self.reads.append({"t": round(t, 3), "score": None, "accepted": False, "why": "unreadable"})
            return False
        if value > self.before:
            why = "above_pre_press"
        elif value < max(0, self.low):
            why = "implausibly_low"
        else:
            why = None
        self.reads.append({"t": round(t, 3), "score": value, "accepted": why is None, "why": why})
        if why is not None:
            return False
        self._valid.append((t, value))
        if self.valid_values()[-2:] == [self.floor, self.floor]:
            self.confirmed_t, self.state, self.settled = t, "confirmed", self.floor
            return True
        return False

    def finish(self) -> str:
        """Close the window and return the verdict; a confirmed debit stays confirmed."""
        if self.confirmed:
            return self.state
        last = self.valid_values()[-2:]
        if not last:
            self.state = "unread"
        elif len(last) == 2 and last[0] == last[1]:
            self.settled = last[0]
            self.state = "no_debit" if last[0] == self.before else "wrong_amount"
        else:
            self.state = "in_progress"
        return self.state

    def summary(self) -> dict:
        return {"before": self.before, "price": self.price, "state": self.state, "settled": self.settled,
                "confirmed": self.confirmed, "reads": list(self.reads)}


WALL_WEAPON_NAMES = {"kar98k:gun": "Kar98k", "carbine:gun": "M1 Carbine"}
AMMO_REFILL = "kar98k:ammo"
REFILL_PRICE = 100
REBUY_DEBIT = 200


def ammo_verdict(settle, prompt, before) -> str | None:
    """The verdict of a wall debit for ``prompt``: the DebitSettle state, except for the Kar98k refill.

    A refill settled at exactly -100 is ``refill_confirmed``. A refill settled at -200 (the gun's price) is
    ``weapon_rebought``: the wall sold the weapon again. Anything else keeps the DebitSettle state.
    """
    if settle is None:
        return None
    if prompt != AMMO_REFILL:
        return settle.state
    if type(before) is not int or settle.before != before:
        return "unsettled"
    if settle.state in ("confirmed", "wrong_amount") and settle.settled == before - REBUY_DEBIT:
        return "weapon_rebought"
    if settle.price != REFILL_PRICE:
        return "unsettled"
    if settle.state == "confirmed":
        return "refill_confirmed" if settle.settled == before - REFILL_PRICE else "unsettled"
    return settle.state


def repress_allowed(settle, frame_score, before) -> bool:
    """A press may be repeated only after the window closed with no debit (``no_debit``) and the certified frame still
    reads the pre-press balance. A count in progress, a wrong amount, an unread score or a confirmed debit never allows it."""
    return (settle is not None and settle.state == "no_debit" and type(frame_score) is int
            and frame_score == before == settle.before == settle.settled)


def weapon_corroboration(prompt, band) -> str:
    """The equipped-weapon name band as evidence for the bought wall gun. Recorded beside the debit, never a gate."""
    name = WALL_WEAPON_NAMES.get(prompt)
    if name is None or band is None:
        return "unreadable"
    return "corroborated" if band == name else "conflict"


def debit_confirmed(labels, *, before, price, frame_t, since) -> bool:
    """The rendered score is exactly the price lower than ``before``, on a frame after the press.

    ``before`` is the balance the purchase was decided from; ``since`` is the monotonic time
    the press began. The debit alone confirms the purchase (#253): the weapon name band is not
    read for the decision, because it is unreliable on the wall scenery. The engine's weapon
    list is kept as private evidence only (playerbot_integration_evidence).
    """
    score = labels.get("visible_score")
    return frame_t > since and type(score) is int and score == before - price
