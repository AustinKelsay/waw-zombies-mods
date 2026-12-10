"""Open Station/menu panel guard for the guided Player Bot take (#289 take 10).

Take 10 pressed a held Use at the spawn wall. The Kar98k was bought, but the Specialty Perk
Station opened under the same Use edge (its first STATION_OPEN logged score=500, before the
debit was visible). The open panel covered the HUD, so the debit poll never confirmed, the
hold ran to its bound, and the combat feed went dark for the rest of the take.

This module reads only rendered pixels and labels:

* ``use_veto``: a Station prompt, or an open panel on a frame that does not read the wall prompt, vetoes any Use
  (checked before the press and during the held Use, which is released on the veto). The pixel guess is not
  trusted on a frame that shows the buy prompt (#289 take 13).
* ``station_panel_open``: the static regions of the SPECIALTY PERK STATION panel, read from a
  fixed 1280x720 client frame. An unreadable or differently sized frame is ``None``, which is
  never read as "closed".
* ``PanelGuard``: releases every key, closes the panel with bounded Escape presses, and logs a
  ``panel_closed`` evidence row once the panel reads closed. Consecutive missing bridge ACKs
  ask for a fresh panel check.

It never reads a probe, an engine coordinate or a private sample.
"""
from __future__ import annotations

from dataclasses import dataclass, field

FRAME_SIZE = (1280, 720)
# Static regions of the open SPECIALTY PERK STATION panel (take 10, wall-after-press-1.png):
# (name, (x0, y0, x1, y1), minimum mean luminance). Closed gameplay frames read 14-51 here.
STATION_PANEL_REGIONS = (
    ("title", (240, 55, 690, 65), 60),
    ("points", (905, 62, 1065, 80), 50),
    ("close", (940, 645, 1065, 670), 60),
)
# Two of three regions must read as the panel, so one occluded region does not hide it.
PANEL_REGIONS_NEEDED = 2
# Bounded Escape presses per open panel before the guard stops trying and holds control.
MAX_ESCAPES = 3
# Consecutive missing bridge ACKs that ask for a check of the frame for an open menu.
ACK_MISS_LIMIT = 3


def use_veto(*, panel_open, station_prompt, wall_prompt_read=False) -> str | None:
    """The reason a Use is vetoed, or None. A Station prompt always vetoes Use.

    The pixel guess vetoes Use only on a frame that does not read the wall prompt. The open panel covers the HUD,
    so a frame that still shows the buy prompt is gameplay, whatever the static regions read. On the main build the
    guess read the bright spawn wall as an open panel and vetoed a certified kar98k:gun frame (#289 take 13).
    """
    if panel_open is True and not wall_prompt_read:
        return "panel_open"
    if station_prompt not in (None, "none"):
        return "station_prompt"
    return None


def frame_veto(*, panel_open, station_prompt, prompt_label, expected) -> str | None:
    """The veto for one rendered frame: the wall prompt label read on it is compared with the expected purchase."""
    return use_veto(panel_open=panel_open, station_prompt=station_prompt, wall_prompt_read=prompt_label == expected)


def _mean_luminance(pixels, width: int, channels: int, box) -> float:
    x0, y0, x1, y1 = box
    total = 0
    count = 0
    for y in range(y0, y1):
        base = y * width * channels
        for x in range(x0, x1):
            i = base + x * channels
            total += pixels[i] + pixels[i + 1] + pixels[i + 2]
            count += 3
    return total / count


def station_panel_open(frame) -> bool | None:
    """True when the panel's static regions read open, False when they read closed, None when unreadable.

    ``frame`` carries ``width``, ``height``, ``channels`` and flat ``pixels`` (a VisibleFrame). Only the
    1280x720 client view is read; any other size is unknown.
    """
    if frame is None:
        return None
    width, height, channels = getattr(frame, "width", None), getattr(frame, "height", None), getattr(frame, "channels", None)
    if (width, height) != FRAME_SIZE or channels not in (3, 4):
        return None
    pixels = frame.pixels
    if not isinstance(pixels, (bytes, bytearray)) or len(pixels) != width * height * channels:
        return None
    hits = sum(1 for _, box, floor in STATION_PANEL_REGIONS
               if _mean_luminance(pixels, width, channels, box) >= floor)
    return hits >= PANEL_REGIONS_NEEDED


@dataclass
class PanelGuard:
    """Closes an open panel with bounded Escape presses and records the evidence.

    ``observe(state)`` takes one frame's reading and returns the next step:

    * ``"escape"``: release every key, then press Escape once (at most ``MAX_ESCAPES`` per panel);
    * ``"clear"``: no open panel (after an escape, the closure is logged once as ``panel_closed``);
    * ``"exhausted"``: the panel stayed open through every bounded Escape, so the take stops and holds;
    * ``"unknown"``: the frame could not be read. It is never treated as closed.
    """
    escapes: int = 0
    evidence: list = field(default_factory=list)
    ack_misses: int = 0
    _open: bool = False

    def observe(self, state, *, at: float) -> str:
        if state is None:
            return "unknown"
        if state is False:
            if self._open:
                self._open = False
                self.evidence.append({"event": "panel_closed", "at": round(at, 3), "escapes": self.escapes})
            return "clear"
        self._open = True
        if self.escapes >= MAX_ESCAPES:
            return "exhausted"
        self.escapes += 1
        return "escape"

    def note_ack(self, ok: bool) -> bool:
        """Record one bridge ACK. True when the miss run reaches ``ACK_MISS_LIMIT``: check the frame for an open menu."""
        self.ack_misses = 0 if ok else self.ack_misses + 1
        return self.ack_misses >= ACK_MISS_LIMIT
