"""Open Station/menu panel guard for the guided Player Bot take (#289 takes 10, 11, 13).

Take 10 pressed a held Use at the spawn wall. The Kar98k was bought, but the Specialty Perk
Station opened under the same Use edge (its first STATION_OPEN logged score=500, before the
debit was visible). The open panel covered the HUD, so the debit poll never confirmed, the
hold ran to its bound, and the combat feed went dark for the rest of the take.

The panel is read by OCR from the rendered header and close text (``playerbot_ocr``), never
from pixel luminance: take 13's bright wall read as a panel under the old heuristic, so a
real Kar98k prompt was vetoed (#289 take 13).

* ``panel_state``: the panel reading for one frame. A frame that shows a wall-buy prompt is
  never a Station panel (the two are mutually exclusive on screen).
* ``use_veto``: a Station prompt or an open panel vetoes any Use.
* ``PanelGuard``: closes an open panel with bounded Escape presses. A panel needs
  ``CONFIRM_FRAMES`` consecutive fresh OCR readings before an Escape, and the caller must
  also see the native STATION_OPEN line (the frame alone is not enough).

It never reads a probe, an engine coordinate or a private sample.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import playerbot_ocr

# Bounded Escape presses per open panel before the guard stops trying and holds control.
MAX_ESCAPES = 3
# Fresh OCR readings that must all read the panel open before an Escape is pressed.
CONFIRM_FRAMES = 2
# Consecutive missing bridge ACKs that ask for a check of the frame for an open menu.
ACK_MISS_LIMIT = 3
WALL_BUY_PREFIXES = ("kar98k:", "carbine:")


station_panel_open = playerbot_ocr.station_panel_open


def panel_from_results(panel_value, prompt=None):
    """The panel reading from an OCR result (``panel_value``) and the frame's prompt: a wall buy is never a panel."""
    if isinstance(prompt, str) and prompt.startswith(WALL_BUY_PREFIXES):
        return False
    return panel_value


def panel_state(frame, prompt=None):
    """True (open), False (closed) or None (unknown) for one frame.

    ``prompt`` is the frame's OCR prompt label, if already read. A wall-buy prompt is never a
    panel, so the panel reads False there without another OCR call.
    """
    if isinstance(prompt, str) and prompt.startswith(WALL_BUY_PREFIXES):
        return False
    return playerbot_ocr.station_panel_open(frame)


def use_veto(*, panel_open, station_prompt) -> str | None:
    """The reason a Use is vetoed, or None. A Station prompt or an open panel always vetoes Use."""
    if panel_open is True:
        return "panel_open"
    if station_prompt not in (None, "none"):
        return "station_prompt"
    return None


@dataclass
class PanelGuard:
    """Closes an open panel with bounded Escape presses and records the evidence.

    ``observe(state)`` takes one fresh frame's reading and returns the next step:

    * ``"confirming"``: the panel reads open, but not yet on ``CONFIRM_FRAMES`` consecutive frames: take another frame;
    * ``"escape"``: release every key, then press Escape once (at most ``MAX_ESCAPES`` per panel);
    * ``"clear"``: no open panel (after an escape, the closure is logged once as ``panel_closed``);
    * ``"exhausted"``: the panel stayed open through every bounded Escape, so the take stops and holds;
    * ``"unknown"``: the frame could not be read. It is never treated as closed, and it breaks the run.
    """
    escapes: int = 0
    evidence: list = field(default_factory=list)
    ack_misses: int = 0
    open_run: int = 0
    _open: bool = False

    def observe(self, state, *, at: float) -> str:
        if state is None:
            self.open_run = 0
            return "unknown"
        if state is False:
            self.open_run = 0
            if self._open:
                self._open = False
                self.evidence.append({"event": "panel_closed", "at": round(at, 3), "escapes": self.escapes})
            return "clear"
        self.open_run += 1
        if self.open_run < CONFIRM_FRAMES:
            return "confirming"
        self._open = True
        if self.escapes >= MAX_ESCAPES:
            return "exhausted"
        self.escapes += 1
        self.open_run = 0
        return "escape"

    def note_ack(self, ok: bool) -> bool:
        """Record one bridge ACK. True when the miss run reaches ``ACK_MISS_LIMIT``: check the frame for an open menu."""
        self.ack_misses = 0 if ok else self.ack_misses + 1
        return self.ack_misses >= ACK_MISS_LIMIT
