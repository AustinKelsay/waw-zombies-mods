"""Arrival-to-purchase handoff at a survival wall (#289 operator contract, 2026-12-10).

Engine-guided navigation brings the bot to the wall target. From that arrival the handoff does not walk a pixel
outline. Each pass takes one post-stop frame (its capture is at least ``FRAME_LAG_S`` after the last movement
edge), reads the rendered prompt on exactly that frame through the OCR worker, and hands the read to the shop.
Only the shop's own decision can buy, and the purchase is the certified tap and debit poll (#375). When no wall
prompt is read, one bounded piece moves the bot (a look sweep or a short step) and the next pass re-reads.

Every read reaches the journal, whatever it resolved as, so a failed handoff is explainable from ``shop.json``.
The module is pure: frames, the log, the OCR read, the shop, the clock and the sweep all come in as callables.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

from .playerbot_shop import VISUAL_PROMPTS, WALL_PROMPTS, ShopPolicy
from .playerbot_wallbuy import FRAME_LAG_S, POST_STOP_MAX_FRAMES, last_movement_edge

# The handoff's time bound from arrival (no wall prompt read inside it ends the handoff).
HANDOFF_S = 12.0
# A purchase that has been dispatched must resolve (the rendered debit or unresolved) within this bound.
PURCHASE_RESOLVE_S = 5.0
# The sweep cycles a look left, a step, a look right and a step: each piece is a bounded, envelope-paced move.
SWEEP_PIECES = ("reacquire", "forward", "reacquire_right", "forward")


# The labels ShopView validates. Anything else in an OCR snapshot (score_t, station_prompt) is not the shop's to read.
SHOP_LABEL_KEYS = frozenset(("shop_prompt", "visible_score", "equipped", "clip", "reserve", "ammo_full",
                             "primaries", "offer", "offhands"))
# A certified prompt argument that was never supplied (None is a real answer: the prompt was unread).
NO_CERTIFICATE = object()


def shop_prompt(label):
    """The prompt the shop may see: a canonical purchase prompt or ``none``. Any other rendered prompt (a Station,
    a door) is unknown to the shop, so it never fails the frame and never buys."""
    return label if label in VISUAL_PROMPTS else None


def decision_labels(labels, certified=NO_CERTIFICATE) -> dict:
    """The labels for ``ShopView.from_labels``: the shop's own keys only, with the prompt certified or sanitized.

    ``certified`` is the OCR prompt read on the exact post-stop frame; without it the snapshot's prompt is used.
    """
    out = {key: value for key, value in (labels or {}).items() if key in SHOP_LABEL_KEYS}
    if certified is not NO_CERTIFICATE:
        out["shop_prompt"] = certified
    if "shop_prompt" in out:
        out["shop_prompt"] = shop_prompt(out["shop_prompt"])
    return out


def open_spawn_policy(balance, *, purchases=0):
    """The spawn balance baseline: the first readable HUD balance, taken before any purchase (#289 take 14).

    Take 14 never opened its shop: the baseline was read only within 5 s of the start, and the navigation to the
    wall took 6.4 s. Nothing has been spent before the first purchase, so the baseline holds at any time until then.
    """
    if type(balance) is not int or balance < 0 or purchases:
        return None
    return ShopPolicy(balance)


def classify_read(label) -> str:
    """The kind of one certified prompt read: ``wall`` (a Kar98k/Carbine prompt), ``none``, ``unread`` or ``other``."""
    if label is None or label == "unknown":
        return "unread"
    if label == "none":
        return "none"
    return "wall" if label in WALL_PROMPTS else "other"


def post_stop_frame(next_frame, log, *, max_frames=POST_STOP_MAX_FRAMES):
    """The first frame captured at least ``FRAME_LAG_S`` after the newest movement edge, or None at the bound."""
    last = last_movement_edge(log)
    threshold = -math.inf if last is None else last + FRAME_LAG_S
    for _ in range(max_frames):
        frame = next_frame()
        if frame is None:
            return None
        if frame.t_mono >= threshold:
            return frame
    return None


@dataclass
class WallHandoff:
    """One handoff from arrival to its end. Reads and sweeps are journaled; ``summary`` goes to the evidence."""
    started: float
    bound_s: float = HANDOFF_S
    reads: list = field(default_factory=list)
    sweeps: list = field(default_factory=list)
    end_reason: str | None = None
    attempted: bool = False
    attempt_deadline: float | None = None

    def __post_init__(self):
        self.bound = self.started + self.bound_s

    def expired(self, now: float) -> bool:
        return now >= self.bound

    def piece(self) -> str:
        """The next sweep piece in cycle order. Each one is recorded as taken."""
        name = SWEEP_PIECES[len(self.sweeps) % len(SWEEP_PIECES)]
        self.sweeps.append(name)
        return name

    def read(self, at: float, label, action, reason, **fields) -> dict:
        entry = {"at": at, "prompt": label, "kind": classify_read(label), "action": action, "reason": reason,
                 "certified": True, **fields}
        self.reads.append(entry)
        return entry

    def mark_attempted(self, now: float) -> None:
        self.attempted = True
        self.attempt_deadline = now + PURCHASE_RESOLVE_S

    def end(self, reason: str) -> str:
        self.end_reason = reason
        return reason

    def summary(self) -> dict:
        return {"reads": [dict(r) for r in self.reads], "reads_by_kind": dict(Counter(r["kind"] for r in self.reads)),
                "sweeps": list(self.sweeps), "attempted": self.attempted, "end_reason": self.end_reason,
                "bound_s": self.bound_s}


def run_handoff(plan: WallHandoff, *, next_frame, log, read_prompt, shop_step, sweep, clock, active, threat,
                pending, refresh=None) -> str:
    """Drive one handoff until it ends and return its reason.

    Each pass: one post-stop frame, one OCR prompt read on that frame, one shop decision (``shop_step(frame, label)``
    returns the ShopDecision it made, or None before the baseline exists), then:

    * a dispatched purchase (``use``) waits for the shop to resolve it on fresh frames, never a sweep;
    * a wall prompt the shop refused ends the handoff with the refusal's reason (no decision at all ends it as
      ``no_shop_decision``, so a shop that stops returning its decision cannot pass for a refusal);
    * anything else (no prompt, another prompt, a stale wall read) takes one bounded sweep piece and re-reads.

    ``refresh()``, when given, takes a fresh frame from the port before each sweep piece. The read above waited on OCR
    (up to ~0.6 s), so the frame it read is past a port's fresh-frame bound, and a piece acting on it is refused
    (#289 take 15: the first ``forward`` after an unread prompt raised ``lacks fresh focused frame``).
    """
    while True:
        if not active():
            return plan.end("session_lost")
        if threat():
            return plan.end("zombie_closed")
        now = clock()
        if plan.attempted:
            if not pending():
                return plan.end("purchase_resolved")
            if now >= plan.attempt_deadline:
                return plan.end("purchase_unresolved")
        elif plan.expired(now):
            return plan.end("no_wall_prompt")
        frame = post_stop_frame(next_frame, log)
        if frame is None:
            return plan.end("no_post_stop_frame")
        label = read_prompt(frame)
        decision = shop_step(frame, label)
        action = getattr(decision, "action", None)
        reason = getattr(decision, "reason", None)
        plan.read(frame.t_mono, label, action, reason)
        if action == "use":
            plan.mark_attempted(clock())
            continue
        if plan.attempted:
            continue
        if classify_read(label) == "wall" and action != "wait":
            return plan.end(reason or ("no_shop_decision" if decision is None else "refused"))
        if plan.expired(clock()):
            return plan.end("no_wall_prompt")
        sweep_piece = plan.piece()
        if refresh is not None:
            refresh()
        sweep(sweep_piece)
