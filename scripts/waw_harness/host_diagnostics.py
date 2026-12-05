"""Small helpers for isolated, host-only frontend diagnostics."""
from __future__ import annotations

import re
import time
from pathlib import Path

import build_mod
from waw_harness import menu_rects, session


def require_private(prefix: Path, game: Path) -> tuple[Path, Path]:
    prefix, game = prefix.resolve(), game.resolve()
    protected = (session.DEFAULT_PLAYTEST_PREFIX.resolve(), build_mod.DEFAULT_STEAM_ROOT.resolve(),
                 build_mod.DEFAULT_TOOLS_ROOT.resolve())
    appdata = session.appdata_for(prefix).resolve()
    for path in (prefix, appdata, game):
        if any(path == root or root in path.parents or path in root.parents for root in protected):
            raise ValueError(f"Use disposable private copies, not {path}")
    if prefix not in appdata.parents or not appdata.is_dir() or not (game / "CoDWaW.exe").is_file():
        raise ValueError("Missing private prefix AppData or private game executable")
    for parent, rels in ((prefix, (appdata / "players", appdata / "mods", appdata / "main")),
                         (game, (game / "CoDWaW.exe", game / "main", game / "zone"))):
        if any(parent not in path.resolve().parents for path in rels):
            raise ValueError("Private game or AppData path escapes its disposable directory")
    return prefix, game


def enable_private_console(prefix: Path) -> None:
    """The offline profile can reload config.cfg after launch dvars are applied."""
    profiles = session.appdata_for(prefix) / "players" / "profiles"
    for config in profiles.glob("*/config.cfg"):
        if prefix not in config.resolve().parents:
            raise ValueError("Profile config escapes the private prefix")
        source = config.read_bytes()
        patched, count = re.subn(rb'(?m)^seta monkeytoy "[^"\r\n]*"', b'seta monkeytoy "0"', source)
        if not count:
            patched += b'\r\nseta monkeytoy "0"\r\n'
        if patched != source:
            config.write_bytes(patched)


def click(xin, window, x, y):
    window = xin.find_game_window() or window
    xin.focus(window)
    pos = menu_rects.virtual_to_screen(x, y, window.client_origin, window.client_size)
    xin.click(*(round(v) for v in pos))


def ui_actions(xin, window, actions):
    """Calibrated virtual clicks, key presses, and explicit waits."""
    for action in actions:
        if isinstance(action, dict):
            time.sleep(float(action["wait_s"]))
        elif isinstance(action, str):
            xin.focus(xin.find_game_window() or window)
            xin.press(action)
        else:
            click(xin, window, *action)
        time.sleep(0.4)


def console(xin, window, commands):
    """Type a narrow set of ASCII diagnostic commands using actual XTest keys."""
    xin.focus(xin.find_game_window() or window)
    xin.press("grave")
    time.sleep(0.2)
    for command in commands:
        for char in command:
            if char == "_":
                with xin.hold("Shift_L"):
                    xin.press("minus", 0.025)
            else:
                xin.press("space" if char == " " else char, 0.025)
            time.sleep(0.015)
        xin.press("Return")
        time.sleep(0.2)
    xin.press("grave")
