"""Between-waves paid board repair (#289): one held Use per window, confirmed by a score delta.

The repair prompt is read from a fresh HUD frame. A repair is attempted only
while no zombie is engaged, once per window, and is confirmed by a positive score
change during the hold (no board-state reader exists yet). A restored board with
no score change is logged as a capped repair at its actual zero award.
"""

from __future__ import annotations

from dataclasses import dataclass

from .playerbot_shop import FRESH_S
# An ordinary held Use. A policy constant to confirm on the live rig, not a measured game value.
REPAIR_HOLD_MS = 1000
REPAIR_CONFIRM_S = 3.0
# The prompt label a labelled HUD exemplar must carry to count as a board repair (no exemplar exists yet).
REPAIR_PROMPT = "board:repair"


@dataclass(frozen=True)
class RepairView:
    t: float
    window: str
    prompt: str | None
    balance: int | None
    board: str | None  # "open", "restored", or None when unreadable
    combat_active: bool
    healthy: bool = True


@dataclass(frozen=True)
class RepairDecision:
    action: str
    reason: str
    hold_ms: int = 0
    delta: int | None = None


class RepairPolicy:
    def __init__(self):
        self.pending = None  # (window, view at press)
        self.attempted = set()
        self.journal = []

    def _log(self, view, decision):
        self.journal.append({"t": view.t, "window": view.window, "action": decision.action,
                             "reason": decision.reason, "delta": decision.delta})
        return decision

    def decide(self, view: RepairView, now: float) -> RepairDecision:
        if not view.healthy or not 0 <= now - view.t <= FRESH_S or type(view.balance) is not int:
            return RepairDecision("wait", "stale_or_unhealthy_hud")
        if self.pending is not None:
            window, before = self.pending
            delta = view.balance - before.balance
            if delta > 0:
                # A positive score delta during the hold confirms the repair (#289). No board-state reader exists
                # yet (#345), so a restored board cannot be required for this confirmation.
                self.pending = None
                return self._log(view, RepairDecision("continue", "repair_confirmed", delta=delta))
            if view.board == "restored":
                self.pending = None
                if delta == 0:
                    return self._log(view, RepairDecision("continue", "capped_zero_award", delta=0))
                return self._log(view, RepairDecision("continue", "repair_unresolved", delta=delta))
            if view.t - before.t >= REPAIR_CONFIRM_S:
                self.pending = None
                return self._log(view, RepairDecision("continue", "repair_unresolved"))
            return RepairDecision("wait", "await_fresh_result")
        if view.prompt is None:
            # An unreadable prompt is unknown, not a window with no prompt (the #343 shop fix, applied here).
            return RepairDecision("skip", "prompt_unknown")
        if view.prompt != REPAIR_PROMPT:
            return RepairDecision("skip", "no_repair_prompt")
        if view.combat_active:
            return RepairDecision("skip", "combat_active")
        if view.board != "open":
            return RepairDecision("skip", "board_not_open")
        if view.window in self.attempted:
            return RepairDecision("skip", "already_attempted")
        self.attempted.add(view.window)
        self.pending = (view.window, view)
        return self._log(view, RepairDecision("use", "paid_repair", hold_ms=REPAIR_HOLD_MS))
