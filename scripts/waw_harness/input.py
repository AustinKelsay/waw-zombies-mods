"""Real input on one Xvfb display: bounded XTest key presses/holds and calibrated clicks.

Backends: python-xlib's XTEST extension (preferred, already a rig tool for the startup
dialog responder) or the ``xdotool`` CLI. Every key that goes down is released in a
``finally`` block (``hold`` / ``press``), and ``close`` releases anything still held, so
a failing scenario never leaves ``+activate`` or ``+forward`` stuck in the next one.
Holds are capped at ``MAX_HOLD_S``.

Menu clicks use absolute pointer motion + Button1 (S2: 20/20). In menus the game cursor
tracks the X pointer absolutely; ``click_menu_item`` maps a ``menu_rects.json`` rect with
the verified pillarbox transform. ``activate_menu_item`` is the S2 fallback: move the
cursor over the item and press Return.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator

from waw_harness import menu_rects

MAX_HOLD_S = 10.0
APPROACH_PX = 4
GAME_WINDOW_RE = re.compile(r"Call of Duty|CoDWaW", re.IGNORECASE)


class InputError(RuntimeError):
    pass


def available_backend() -> str | None:
    if importlib.util.find_spec("Xlib") is not None:
        return "xlib"
    if shutil.which("xdotool") is not None:
        return "xdotool"
    return None


@dataclass
class GameWindow:
    window_id: int
    title: str
    client_origin: tuple[int, int]
    client_size: tuple[int, int]


@dataclass
class XInput:
    """XTest input bound to ``display_name``."""

    display_name: str
    backend: str | None = None
    held: list[str] = field(default_factory=list)
    log: list[tuple[float, str, str]] = field(default_factory=list)  # (monotonic, action, detail)
    _conn: object = None

    def __post_init__(self) -> None:
        self.backend = self.backend or available_backend()
        if self.backend is None:
            raise InputError("No XTest backend: install python-xlib or xdotool")
        if self.backend == "xlib":
            from Xlib import display

            self._conn = display.Display(self.display_name)
            if not self._conn.has_extension("XTEST"):
                raise InputError(f"{self.display_name} has no XTEST extension")

    # -- low level -------------------------------------------------------------------

    def _record(self, action: str, detail: str) -> None:
        self.log.append((time.monotonic(), action, detail))

    def _xdotool(self, *args: str) -> str:
        env = dict(os.environ, DISPLAY=self.display_name)
        res = subprocess.run(["xdotool", *args], env=env, capture_output=True, text=True, timeout=5, check=False)
        if res.returncode != 0:
            raise InputError(f"xdotool {' '.join(args)} failed: {res.stderr.strip()}")
        return res.stdout

    def _keycode(self, key: str) -> int:
        from Xlib import XK

        keysym = XK.string_to_keysym(key)
        if keysym == 0 and len(key) == 1:
            keysym = XK.string_to_keysym(key.lower())
        code = self._conn.keysym_to_keycode(keysym) if keysym else 0
        if not code:
            raise InputError(f"Unknown key {key!r}")
        return code

    def key_down(self, key: str) -> None:
        if self.backend == "xlib":
            from Xlib import X
            from Xlib.ext import xtest

            xtest.fake_input(self._conn, X.KeyPress, self._keycode(key))
            self._conn.sync()
        else:
            self._xdotool("keydown", key)
        self.held.append(key)
        self._record("key_down", key)

    def key_up(self, key: str) -> None:
        try:
            if self.backend == "xlib":
                from Xlib import X
                from Xlib.ext import xtest

                xtest.fake_input(self._conn, X.KeyRelease, self._keycode(key))
                self._conn.sync()
            else:
                self._xdotool("keyup", key)
        finally:
            if key in self.held:
                self.held.remove(key)
            self._record("key_up", key)

    def release_all(self) -> None:
        for key in list(reversed(self.held)):
            try:
                self.key_up(key)
            except Exception:  # noqa: BLE001 - best-effort cleanup
                self.held = [k for k in self.held if k != key]

    # -- bounded actions -------------------------------------------------------------

    @contextmanager
    def hold(self, key: str) -> Iterator[None]:
        """Hold ``key`` for the ``with`` body; always released."""
        self.key_down(key)
        try:
            yield
        finally:
            self.key_up(key)

    def press(self, key: str, duration_s: float = 0.08) -> None:
        if not 0 <= duration_s <= MAX_HOLD_S:
            raise InputError(f"press duration must be within [0, {MAX_HOLD_S}]s")
        with self.hold(key):
            time.sleep(duration_s)

    def hold_until(self, key: str, predicate, max_s: float, poll_s: float = 0.05):
        """Hold ``key`` until ``predicate()`` is truthy or ``max_s`` passes; returns its last value."""
        if not 0 < max_s <= MAX_HOLD_S:
            raise InputError(f"hold duration must be within (0, {MAX_HOLD_S}]s")
        deadline = time.monotonic() + max_s
        with self.hold(key):
            while True:
                value = predicate()
                if value or time.monotonic() >= deadline:
                    return value
                time.sleep(poll_s)

    def move(self, x: int, y: int) -> None:
        if self.backend == "xlib":
            from Xlib import X
            from Xlib.ext import xtest

            xtest.fake_input(self._conn, X.MotionNotify, x=int(x), y=int(y))
            self._conn.sync()
        else:
            self._xdotool("mousemove", str(int(x)), str(int(y)))
        self._record("move", f"{int(x)},{int(y)}")

    @contextmanager
    def hold_button(self, button: int) -> Iterator[None]:
        """Hold a real mouse button without moving the pointer."""
        if self.backend == "xlib":
            from Xlib import X
            from Xlib.ext import xtest

            def send(down: bool) -> None:
                xtest.fake_input(self._conn, X.ButtonPress if down else X.ButtonRelease, button)
                self._conn.sync()
        else:
            def send(down: bool) -> None:
                self._xdotool("mousedown" if down else "mouseup", str(button))

        send(True)
        self._record("button_down", str(button))
        try:
            yield
        finally:
            send(False)
            self._record("button_up", str(button))

    def click(self, x: int, y: int, button: int = 1, settle_s: float = 0.12) -> None:
        # Approach from a few pixels away first: right after a menu opens, WaW (via Wine's
        # mouse-look pointer warp) can drop the first motion event, and the press then lands on
        # the item under the stale centre cursor (TH-T4: a Quick Revive click bought Tier 2).
        self.move(x + APPROACH_PX, y + APPROACH_PX)
        time.sleep(0.06)
        self.move(x, y)
        time.sleep(settle_s)
        if self.backend == "xlib":
            with self.hold_button(button):
                time.sleep(0.05)
        else:
            self._xdotool("click", str(button))
        self._record("click", f"{int(x)},{int(y)} button={button}")

    # -- windows -----------------------------------------------------------------------

    def find_game_window(self, title_re: re.Pattern[str] = GAME_WINDOW_RE) -> GameWindow | None:
        if self.backend != "xlib":
            try:
                out = self._xdotool("search", "--onlyvisible", "--name", title_re.pattern)
            except InputError:
                return None
            ids = [int(w) for w in out.split()]
            if not ids:
                return None
            wid = ids[-1]
            geo = self._xdotool("getwindowgeometry", "--shell", str(wid))
            vals = dict(line.split("=", 1) for line in geo.split() if "=" in line)
            return GameWindow(wid, title_re.pattern, (int(vals["X"]), int(vals["Y"])), (int(vals["WIDTH"]), int(vals["HEIGHT"])))
        from Xlib import X, error

        root = self._conn.screen().root
        best: GameWindow | None = None
        stack = list(root.query_tree().children)
        while stack:
            window = stack.pop()
            try:
                attrs = window.get_attributes()
                stack.extend(window.query_tree().children)
                if attrs.map_state != X.IsViewable:
                    continue
                title = window.get_wm_name() or ""
                if isinstance(title, bytes):
                    title = title.decode("latin1", "replace")
                if not title_re.search(title):
                    continue
                geo = window.get_geometry()
                coords = window.translate_coords(root, 0, 0)
                cand = GameWindow(window.id, title, (-coords.x, -coords.y), (geo.width, geo.height))
                if best is None or geo.width * geo.height > best.client_size[0] * best.client_size[1]:
                    best = cand
            except (error.BadWindow, error.BadDrawable):
                continue
        return best

    def focus(self, window: GameWindow) -> None:
        if self.backend == "xlib":
            from Xlib import X

            win = self._conn.create_resource_object("window", window.window_id)
            win.set_input_focus(X.RevertToParent, X.CurrentTime)
            self._conn.sync()
        else:
            self._xdotool("windowfocus", str(window.window_id))
        self._record("focus", str(window.window_id))

    # -- menus ---------------------------------------------------------------------------

    def menu_item_rect(self, doc: dict, window: GameWindow, menu: str, item: str) -> menu_rects.ScreenRect:
        return menu_rects.item_screen_rect(doc, menu, item, window.client_origin, window.client_size)

    def click_menu_item(self, doc: dict, window: GameWindow, menu: str, item: str, point: tuple[int, int] | None = None) -> tuple[int, int]:
        rect = self.menu_item_rect(doc, window, menu, item)
        x, y = point or rect.center
        if not rect.contains(x, y):
            raise InputError(f"Click {x},{y} is outside {menu}/{item} {rect}")
        self.click(x, y)
        return x, y

    def activate_menu_item(self, doc: dict, window: GameWindow, menu: str, item: str) -> tuple[int, int]:
        """S2 fallback: hover the item, then Return."""
        x, y = self.menu_item_rect(doc, window, menu, item).center
        self.move(x, y)
        time.sleep(0.15)
        self.press("Return")
        return x, y

    def close(self) -> None:
        try:
            self.release_all()
        finally:
            if self._conn is not None:
                try:
                    self._conn.close()
                finally:
                    self._conn = None

    def __enter__(self) -> "XInput":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
