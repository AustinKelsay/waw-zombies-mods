"""Frontend (main menu / lobby) boot dvars and ``bzt_menu`` beacon parsing.

Split out of ``coop`` so the Windows peer adapter can use it without ``fcntl`` / Proton.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

LOBBIES = {"menu_systemlink_lobby", "menu_xboxlive_lobby"}
BEACON = re.compile(r'^\s*dvar set bzt_menu "?([\w]+)"?\s*$')
DVAR_READ = re.compile(r'^\s*"([^"]+)" is:\s*"([^"]*)"')
HANDOFF_KEYS = {"gauntlet_next_map", "gauntlet_lobby_status", "ui_mapname", "party_playerCount"}
FRONTEND_DVARS = (
    ("net_ip", "0.0.0.0"), ("bzt_menu", "boot"), ("bzt_stage_init", "boot"),
    ("gauntlet_next_map", ""), ("gauntlet_lobby_status", ""),
)


@dataclass(frozen=True)
class MenuBeacon:
    menu: str
    offset: int
    dvars: dict[str, str]


def parse_menu_beacons(log: str) -> list[MenuBeacon]:
    """Pair each onOpen with its own dvar reads, preserving empty values."""
    beacons = []
    current = None
    offset = 0
    for line in log.splitlines(keepends=True):
        match = BEACON.match(line)
        value = DVAR_READ.match(line)
        if match:
            name = match[1]
            current = None
            if name not in {"opening", "boot"}:
                current = MenuBeacon(name, offset, {})
                beacons.append(current)
        elif current is not None and value and value[1] in HANDOFF_KEYS:
            current.dvars.setdefault(value[1], value[2].removesuffix("^7"))
        offset += len(line)
    return beacons
