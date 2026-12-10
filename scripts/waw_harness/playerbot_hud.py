"""HUD and prompt readings for the Player Bot shop, read from rendered text by OCR (#289 2026-12-10).

Every value comes from one exact rendered 1280x720 client frame through ``playerbot_ocr``: the
interaction prompt, the HUD points, the equipped weapon name, and the clip and reserve digits. A
reading that OCR cannot make is absent (``None``), so the shop never mistakes an unread value for
"none" or zero. The bitmap digit templates and the glyph-run prompt fingerprint are gone.

``weapon_exemplars`` and ``prompt_exemplars`` are still accepted by ``shop_labels`` and the callers
that pass them, and are ignored: OCR needs no labelled exemplars.
"""
from __future__ import annotations

from . import playerbot_ocr

CLIENT_WIDTH = playerbot_ocr.CLIENT_SIZE[0]
CLIENT_HEIGHT = playerbot_ocr.CLIENT_SIZE[1]
# The rendered weapon name -> the shop's weapon key.
WEAPON_KEYS = {"Colt M1911": "colt", "Kar98k": "kar98k", "M1 Carbine": "carbine"}


def labels_from_readings(prompt, score, weapon):
    """The decision labels for one set of OCR readings (prompt label, HUD points, weapon name)."""
    labels = {}
    if prompt is not None:
        labels["shop_prompt"] = prompt
        if prompt.startswith("station:"):
            labels["station_prompt"] = prompt
    if score is not None:
        labels["visible_score"] = score
    key = WEAPON_KEYS.get(weapon)
    if key is not None:
        labels["equipped"] = key
    return labels


def read_prompt(frame, exemplars=()):
    """The rendered interaction prompt label (``kar98k:gun``, ``station:perk``, ``none``), or ``None`` when unknown."""
    return playerbot_ocr.read_prompt(frame)


def read_score(frame):
    return playerbot_ocr.read_score(frame)


def read_weapon(frame, exemplars=()):
    return playerbot_ocr.read_weapon(frame)


def shop_labels(frame, *, weapon_exemplars=(), prompt_exemplars=(), room=None, crossed=False):
    """Visible shopping labels for ``ShopView.from_labels``; unknown keys stay absent.

    ``room`` is a scene-recognition result supplied by the caller, never a probe.
    An unknown prompt is omitted so the route cannot mistake it for ``none``.
    """
    labels = {}
    prompt = read_prompt(frame)
    if prompt is not None:
        labels["shop_prompt"] = prompt
        if prompt.startswith("station:"):
            labels["station_prompt"] = prompt  # a Station prompt vetoes Use (#289 take 10)
    weapon = read_weapon(frame)
    for key, value in (("visible_score", read_score(frame)),
                       ("equipped", WEAPON_KEYS.get(weapon))):
        if value is not None:
            labels[key] = value
    return labels  # clip and reserve are never decision labels (informational evidence only)
