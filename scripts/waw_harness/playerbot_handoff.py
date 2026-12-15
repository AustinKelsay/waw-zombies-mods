"""Arrival-to-purchase handoff at a survival wall (#289 operator contract, 2026-12-10).

Engine-guided navigation brings the bot to the wall target. From that arrival the handoff does not walk a pixel
outline. Each pass takes one post-stop frame (its capture is at least ``FRAME_LAG_S`` after the last movement
edge), reads the rendered prompt on exactly that frame through the OCR worker, and hands the read to the shop.
Only the shop's own decision can buy, and the purchase is the certified tap and debit poll (#375).

Three rules keep the buy from wandering (#289 take 17):

* An arrival burst: the first reads re-read on fresh post-stop frames, up to ``ARRIVAL_READS`` within
  ``ARRIVAL_READ_WINDOW_S``, before any sweep. An unread prompt is a read that has not finished, never an absent one.
* A zombie inside the threat radius is fought where the bot stands (``fight``), not left by ending the handoff. The
  buy resumes on the same spot with a fresh arrival burst once the threat clears.
* The buy effort is capped across the whole take (``SpawnBuyEffort``). Reads and sweeps spend it, fights do not. When it
  is spent the handoff ends as ``effort_exhausted`` and the bot fights from wherever it is.

Every read reaches the journal, whatever it resolved as, so a failed handoff is explainable from ``shop.json``.
The module is pure: frames, the log, the OCR read, the shop, the clock, the sweep and the fight all come in as callables.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

from .playerbot_shop import COMBINED_WALL, VISUAL_PROMPTS, WALL_PROMPTS, ShopPolicy
from .playerbot_wallbuy import FRAME_LAG_S, POST_STOP_MAX_FRAMES, last_movement_edge

# The handoff's time bound on buy effort (fights do not count; no wall prompt read inside it ends the handoff).
HANDOFF_S = 12.0
# An arrival burst: up to this many reads, each on a fresh post-stop frame, within the window, before any sweep.
ARRIVAL_READS = 4
ARRIVAL_READ_WINDOW_S = 1.5
# The spawn-buy effort a survival run may spend across all its handoffs (reads, sweeps and certificates; never fights).
SPAWN_BUY_EFFORT_S = 24.0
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
    if label is None or label in ("unknown", COMBINED_WALL):
        # The combined offer is not terminal here: only the shop resolves it, to kar98k:ammo, and then it is a wall.
        return "unread"
    if label == "none":
        return "none"
    return "wall" if label in WALL_PROMPTS else "other"


class SpawnBuyEffort:
    """The spawn-buy effort a survival run may spend across all its handoffs (#289 take 17).

    Only the buy's own time counts: reads, sweeps and certificates. A fight in place is never charged, so a zombie
    cannot use up the buy; once the cap is spent the bot stops buying and fights from wherever it stands.
    """

    def __init__(self, cap_s: float = SPAWN_BUY_EFFORT_S):
        self.cap_s = cap_s
        self.spent_s = 0.0

    def charge(self, seconds: float) -> None:
        self.spent_s += max(0.0, seconds)

    def remaining(self, in_flight_s: float = 0.0) -> float:
        """The effort left after the handoffs so far and ``in_flight_s`` of the handoff now running."""
        return self.cap_s - self.spent_s - in_flight_s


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
    fights: int = 0
    fought_s: float = 0.0
    burst_started: float | None = None
    burst_reads: int = 0

    def __post_init__(self):
        self.start_burst(self.started)

    def effort_s(self, now: float) -> float:
        """The buy effort so far: the handoff's time from arrival, less every fight in place."""
        return max(0.0, now - self.started - self.fought_s)

    def expired(self, now: float) -> bool:
        return self.effort_s(now) >= self.bound_s

    def start_burst(self, now: float) -> None:
        """Open an arrival burst: the next reads re-read on fresh frames before any sweep (arrival and every resume)."""
        self.burst_started = now
        self.burst_reads = 0

    def burst_open(self, now: float) -> bool:
        return (self.burst_started is not None and self.burst_reads < ARRIVAL_READS
                and now - self.burst_started < ARRIVAL_READ_WINDOW_S)

    def close_burst(self) -> None:
        self.burst_started = None

    def piece(self) -> str:
        """The next sweep piece in cycle order. Each one is recorded as taken."""
        name = SWEEP_PIECES[len(self.sweeps) % len(SWEEP_PIECES)]
        self.sweeps.append(name)
        return name

    def read(self, at: float, label, action, reason, **fields) -> dict:
        entry = {"at": at, "prompt": label, "kind": classify_read(label), "action": action, "reason": reason,
                 "certified": True, **fields}
        self.reads.append(entry)
        if self.burst_started is not None:
            self.burst_reads += 1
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
                "bound_s": self.bound_s, "fights": self.fights, "fought_s": round(self.fought_s, 3)}


def run_handoff(plan: WallHandoff, *, next_frame, log, read_prompt, shop_step, sweep, clock, active, threat,
                pending, refresh=None, fight=None, effort: SpawnBuyEffort | None = None) -> str:
    """Drive one handoff until it ends and return its reason.

    Each pass: one post-stop frame, one OCR prompt read on that frame, one shop decision (``shop_step(frame, label)``
    returns the ShopDecision it made, or None before the baseline exists), then:

    * a dispatched purchase (``use``) waits for the shop to resolve it on fresh frames, never a sweep;
    * a wall prompt the shop refused ends the handoff with the refusal's reason (no decision at all ends it as
      ``no_shop_decision``, so a shop that stops returning its decision cannot pass for a refusal);
    * during the arrival burst (and after each fight) any read that is not a wall prompt re-reads on the next fresh
      frame: an unread prompt is not an absent one (#289 take 17);
    * after the burst, anything else (no prompt, another prompt, a stale wall read) takes one bounded sweep piece and
      re-reads.

    A zombie inside the threat radius: with ``fight`` given, the combat tick runs in place (``fight()``), the fight time
    is not buy effort, and the buy resumes on this spot with a fresh burst. Without ``fight`` the handoff ends as
    ``zombie_closed``. ``effort`` caps the buy effort across handoffs; when it is spent the handoff ends as
    ``effort_exhausted`` and the caller fights from wherever the bot stands.

    ``refresh()``, when given, takes a fresh frame from the port before each sweep piece. The read above waited on OCR
    (up to ~0.6 s), so the frame it read is past a port's fresh-frame bound, and a piece acting on it is refused
    (#289 take 15: the first ``forward`` after an unread prompt raised ``lacks fresh focused frame``).
    """
    while True:
        if not active():
            return plan.end("session_lost")
        if threat():
            if fight is None:
                return plan.end("zombie_closed")
            if effort is not None and effort.remaining(plan.effort_s(clock())) <= 0:
                return plan.end("effort_exhausted")
            fight_started = clock()
            fight()
            plan.fought_s += clock() - fight_started
            plan.fights += 1
            plan.start_burst(clock())  # resume on this spot: a fresh burst of reads before any sweep
            continue
        now = clock()
        if effort is not None and not plan.attempted and effort.remaining(plan.effort_s(now)) <= 0:
            return plan.end("effort_exhausted")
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
        if plan.burst_open(clock()):
            continue  # the burst re-reads on the next fresh post-stop frame; no sweep yet
        if plan.expired(clock()):
            return plan.end("no_wall_prompt")
        plan.close_burst()
        sweep_piece = plan.piece()
        if refresh is not None:
            refresh()
        sweep(sweep_piece)
