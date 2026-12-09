"""Phase decisions for the integrated Player Bot sequence (#319 sequencing).

The live loop takes one decision per fresh rendered reading (``on_reading``) and then asks for the single
action to run next (``next_action``). Inputs are only: the static facade's strict recognition
in each frame, the bot's own dispatched fire and named movement edges, and the HUD-confirmed spawn debit.
No engine pose, engine event or host-witnessed shot is read here. Those stay in post-run grading.

Order of the sequence for one take:
  debit -> engagement (fresh strict sighting) -> ordinary combat, with named walk pieces only after a
  dispatched fire -> a loss freezes its timestamp -> a pre-shot loss gets one bounded retrace, then the same
  bounded recovery attempts as a post-shot loss -> only a strict return ends recovery.
  The Station opens only after an eligible (post-shot) recovery, walk coverage, a current strict sighting and the budgets.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from waw_harness import playerbot_retrace as retrace
from waw_harness import playerbot_station as station

WALK_NAMES = ("strafe_left", "retreat", "reposition", "reload_walk")
# One named walk piece every WALK_EVERY_S, interleaved with combat ticks, each WALK_PIECE_S long.
WALK_EVERY_S = 3.0
WALK_PIECE_S = .4
# A strict dropout shorter than this is coasted through, never a loss (the take 4-6 flicker).
COAST_S = station.COAST_S
# A sighting counts as current for this long after its reading (the loop's old freshness bound).
FRESH_READING_S = .5
# A reacquired landmark is dwelt on before the next post-shot recovery may start (the old search's hold).
RECOVERY_HOLD_S = 10.0
# Recovery attempts per loss episode. An attempt starts only if it can finish within the episode's budget.
LOSS_ATTEMPTS = 2
LOSS_BUDGET_S = 60.0
# The longest single attempt: the sweep, then one bounded retrace inside the same attempt.
SEARCH_SWEEP_S = 8.0
ATTEMPT_MAX_S = SEARCH_SWEEP_S + retrace.MAX_RETRACE_S
# Recovery attempts per take (the old bound).
MAX_RECOVERIES = 8
# The shot phase has a bounded deadline. It is reported as unmet and never treated as permission to enter.
SHOT_DEADLINE_S = 120.0
STATION_MAX_ENTRIES = station.MAX_ATTEMPTS
STATION_RETRY_S = 8.0


@dataclass(frozen=True)
class Action:
    """What the loop runs next: "combat", "walk" (a named piece), "retrace", "recover" or "station".

    "busy" means an attempt is still running and the caller has not reported its end.
    """

    kind: str
    trigger: str = ""
    name: str = ""


@dataclass
class Attempt:
    kind: str
    trigger: str
    started: float


@dataclass
class Loss:
    """One episode of an unseen facade. ``at`` is its frozen timestamp: the first unrecognised reading."""

    at: float
    eligible: bool
    attempts: int = 0
    retrace_used: bool = False
    closed: Optional[str] = None
    recovered_at: Optional[float] = None


class Sequence:
    def __init__(self, *, started: float, departure_at: Optional[float] = None, end_at: Optional[float] = None):
        self.started = started
        self.departure_at = started if departure_at is None else departure_at
        # No retrace or recovery may start unless its longest case finishes before the take's loop ends.
        self.end_at = math.inf if end_at is None else end_at
        self.debited = False
        self.engaged = False
        self.fires: list[float] = []
        self.moves: list[tuple[float, str]] = []
        self.recognized = False
        self.reading_at: Optional[float] = None
        self.last_seen: Optional[float] = None
        self.gap_at: Optional[float] = None
        self.loss: Optional[Loss] = None
        self.losses: list[Loss] = []
        self.recoveries = 0
        self.hold_until = -math.inf
        self.eligible_recovery = False
        self.station_entries = 0
        # One opened Station ends the Station phase for the take (#319 take 2). The engagement then runs to the window end.
        self.station_done = False
        self.station_not_before = -math.inf
        self.active: Optional[Attempt] = None
        self.piece: Optional[tuple[str, float]] = None
        self.next_walk_at = -math.inf
        self.walk_index = 0
        self.block: Optional[str] = None
        self.deadline_logged = False
        self.log: list[dict] = []

    # Inputs -------------------------------------------------------------------------------------------

    def mark_debited(self, at: float) -> None:
        self.debited = True
        self._event(at, "debit_confirmed")

    def note_fire(self, at: float) -> None:
        """A fire input the bot dispatched (never a host-witnessed shot)."""
        self.fires.append(at)
        self._event(at, "fire_dispatched", phase="shot")

    def note_move(self, at: float, name: str) -> None:
        """A named movement piece the bot dispatched."""
        self.moves.append((at, name))

    def on_reading(self, at: float, *, recognized: bool) -> None:
        """Fold in one fresh rendered reading, whichever phase took it. Only a strict recognition is a sighting."""
        self.reading_at = at
        self.recognized = bool(recognized)
        if recognized:
            self.last_seen = at
            self.gap_at = None
            self._engage(at)
            if self.loss is not None:
                self._close_loss(at)
            return
        if self.last_seen is None:
            return
        if self.gap_at is None:
            self.gap_at = at
        if self.loss is None and at - self.last_seen > COAST_S:
            self._open_loss(self.gap_at)

    # Decisions ----------------------------------------------------------------------------------------

    def next_action(self, now: float) -> Action:
        """The single action the loop runs next. Structural decisions are taken once and then ``active``."""
        self._deadline(now)
        if self.active is not None:
            return Action("busy", self.active.trigger)
        if self.station_block(now) is None:
            self.station_entries += 1
            self._begin("station", "eligible_recovery_sighting_and_walk_coverage", now)
            return Action("station", "eligible_recovery_sighting_and_walk_coverage")
        loss = self.loss
        # After an opened Station the facade is no longer needed: no retrace or recovery may start (take 2 loop exit).
        if self.engaged and loss is not None and now >= self.departure_at and not self.station_done:
            # A pre-shot loss gets one retrace first, then the same bounded attempts as a post-shot loss (live take 1:
            # a single ~4 degree retrace left the facade unseen for 160 s). Only eligibility, not recovery, opens the Station.
            if not loss.eligible and not loss.retrace_used and now + retrace.MAX_RETRACE_S <= self.end_at:
                loss.retrace_used = True
                self._begin("retrace", "pre_shot_loss", now)
                return Action("retrace", "pre_shot_loss")
            if self._may_recover(loss, now):
                trigger = "post_shot_loss" if loss.eligible else "pre_shot_loss"
                loss.attempts += 1
                self.recoveries += 1
                self._begin("recover", trigger, now)
                return Action("recover", trigger)
        if self.engaged and self.piece is not None and now < self.piece[1]:
            return Action("walk", "piece", self.piece[0])
        if self.engaged and self.fires and self._fresh(now) and loss is None and now >= self.next_walk_at:
            name = WALK_NAMES[self.walk_index % len(WALK_NAMES)]
            self.walk_index += 1
            self.piece = (name, now + WALK_PIECE_S)
            self.next_walk_at = now + WALK_EVERY_S
            return Action("walk", "scheduled", name)
        return Action("combat")

    def station_block(self, now: float) -> Optional[str]:
        """The first unmet station phase, or None when the Station may open now. Logged once per change.

        ``station.station_entry_due`` is the one authority for the detection, walk, budget and retry gate.
        """
        if self.station_done:
            reason = "done"
        elif not self.fires:
            reason = "no_shot"
        elif not self.eligible_recovery:
            reason = "no_eligible_recovery"
        elif station.station_entry_due(now=now, detected=self._fresh(now), walked=self._walk_covered(),
                                       attempts=self.station_entries, not_before=self.station_not_before, shot=True):
            reason = None
        else:
            reason = self._unmet_budget(now)
        if reason != self.block:
            self.block = reason
            if reason is not None:
                self._event(now, "station_blocked", phase="station", reason=reason)
        return reason

    def finish(self, now: float, outcome: str) -> None:
        """The loop reports how the attempt it ran ended: reacquired, timeout, opened, not_opened or similar."""
        attempt, self.active = self.active, None
        if attempt is None:
            return
        if attempt.kind == "station" and outcome == "opened":
            self.station_done = True
        elif attempt.kind == "station":
            self.station_not_before = now + STATION_RETRY_S
        self._event(now, "end", phase=attempt.kind, trigger=attempt.trigger, reason=outcome)

    # Internals ----------------------------------------------------------------------------------------

    def _engage(self, at: float) -> None:
        if not self.engaged and self.debited:
            self.engaged = True
            self.next_walk_at = at
            self._event(at, "engaged", phase="engagement", trigger="debit_and_sighting")

    def _open_loss(self, at: float) -> None:
        first = self.fires[0] if self.fires else None
        # Eligible only when the shot came first and the bot moved after it, before the loss. A shot
        # fired during a loss never upgrades it, because this is decided once, at the opening.
        eligible = first is not None and first < at and any(first < t < at for t, _ in self.moves)
        self.loss = Loss(at=at, eligible=eligible)
        self._event(at, "loss_opened", phase="recovery", trigger="eligible" if eligible else "pre_shot")

    def _close_loss(self, at: float) -> None:
        loss = self.loss
        loss.closed, loss.recovered_at = "reacquired", at
        self.losses.append(loss)
        self.loss = None
        # Only a reacquisition by a recovery attempt is a recovery. Ordinary combat bringing the facade back is not,
        # so it starts no dwell and cannot open the Station. A pre-shot retrace is not one either.
        # A pre-shot recovery starts no post-shot dwell: the dwell belongs to the post-shot recovery only.
        if self.active is not None and self.active.kind == "recover" and loss.eligible:
            self.hold_until = at + RECOVERY_HOLD_S
            self.eligible_recovery = True
        self._event(at, "loss_closed", phase="recovery", reason="reacquired")

    def _may_recover(self, loss: Loss, now: float) -> bool:
        return (loss.attempts < LOSS_ATTEMPTS and now + ATTEMPT_MAX_S - loss.at <= LOSS_BUDGET_S
                and now >= self.hold_until and self.recoveries < MAX_RECOVERIES
                and now + ATTEMPT_MAX_S <= self.end_at)

    def _fresh(self, now: float) -> bool:
        return self.recognized and self.reading_at is not None and now - self.reading_at <= FRESH_READING_S

    def _walk_covered(self) -> bool:
        first = self.fires[0]
        walked = {name for at, name in self.moves if at > first and name in WALK_NAMES}
        return set(WALK_NAMES) <= walked

    def _unmet_budget(self, now: float) -> str:
        """Names the first unmet condition for the phase log. The gate itself is station_entry_due."""
        if not self._fresh(now):
            return "no_sighting"
        if not self._walk_covered():
            return "walk_coverage"
        if self.station_entries >= STATION_MAX_ENTRIES:
            return "budget"
        return "retry_wait" if now < self.station_not_before else "unmet"

    def _deadline(self, now: float) -> None:
        if not self.fires and not self.deadline_logged and now - self.started >= SHOT_DEADLINE_S:
            self.deadline_logged = True
            self._event(now, "shot_deadline", phase="shot", reason="no_shot_within_120s", unmet=True)

    def _begin(self, kind: str, trigger: str, now: float) -> None:
        self.active = Attempt(kind, trigger, now)
        self._event(now, "begin", phase=kind, trigger=trigger)

    def _event(self, at: float, event: str, **fields) -> None:
        # ``frame`` is the rendered reading that the decision was taken on; ``at`` is the event's own input time.
        frame = None if self.reading_at is None else round(self.reading_at, 3)
        self.log.append({"at": round(at, 3), "frame": frame, "event": event,
                         **{key: value for key, value in fields.items() if value is not None}})
