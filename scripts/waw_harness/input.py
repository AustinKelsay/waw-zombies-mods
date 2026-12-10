"""Real input on one Xvfb display: bounded XTest key presses/holds and calibrated clicks.

Backends: python-xlib's XTEST extension (preferred, already a rig tool for the startup
dialog responder) or the ``xdotool`` CLI. The existing context-managed helpers release controls in a
``finally`` block. ``close`` attempts all outstanding key/button releases and reports
unconfirmed releases. Player Bot deadlines belong to its exclusive local controller
(``playerbot_controls``); legacy timed press/hold_until helpers retain their API.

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
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import Callable, Iterator

from waw_harness.playerbot_motion import MotionEnvelope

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
    held_buttons: list[int] = field(default_factory=list, init=False)
    log: list[tuple[float, str, str]] = field(default_factory=list)  # confirmed (dispatch start, action, detail)
    attempt_log: list[tuple[float, str, str]] = field(default_factory=list, init=False)
    motion: MotionEnvelope | None = None  # Opt in only with matching measured Player Bot calibration.
    _conn: object = None
    _x_errors: list[object] = field(default_factory=list, init=False, repr=False)

    def __post_init__(self) -> None:
        self.backend = self.backend or available_backend()
        if self.backend is None:
            raise InputError("No XTest backend: install python-xlib or xdotool")
        if self.backend == "xlib":
            from Xlib import display

            self._conn = display.Display(self.display_name)
            self._conn.set_error_handler(lambda error, _request: self._x_errors.append(error))
            if not self._conn.has_extension("XTEST"):
                raise InputError(f"{self.display_name} has no XTEST extension")

    # -- low level -------------------------------------------------------------------

    def _record(self, action: str, detail: str) -> None:
        self.log.append((time.monotonic(), action, detail))

    def _attempt(self, action: str, detail: str):
        record = (time.monotonic(), action, detail)
        self.attempt_log.append(record)
        return record

    def _xdotool(self, *args: str) -> str:
        env = dict(os.environ, DISPLAY=self.display_name)
        res = subprocess.run(["xdotool", *args], env=env, capture_output=True, text=True, timeout=5, check=False)
        if res.returncode != 0:
            raise InputError(f"xdotool {' '.join(args)} failed: {res.stderr.strip()}")
        return res.stdout

    def _sync(self, errors_before: int) -> None:
        self._conn.sync()
        # An emergency release can overlap an in-flight X request. Do not
        # consume another request's errors: overlapping requests conservatively
        # fail confirmation if either produces an asynchronous X error.
        errors = self._x_errors[errors_before:]
        if errors:
            raise InputError(f"XTest request failed on {self.display_name}: {errors!r}")

    def _keycode(self, key: str) -> int:
        from Xlib import XK

        keysym = XK.string_to_keysym(key)
        if keysym == 0 and len(key) == 1:
            keysym = XK.string_to_keysym(key.lower())
        code = self._conn.keysym_to_keycode(keysym) if keysym else 0
        if not code:
            raise InputError(f"Unknown key {key!r}")
        return code

    def _edge(self, control: str | int, down: bool) -> bool:
        is_key = isinstance(control, str)
        if down and is_key and self.motion is not None and not self.motion.allow_down(control, self.held):
            return False
        held = self.held if is_key else self.held_buttons
        # A backend can fail after dispatch; retain ambiguous acquisitions until
        # a release succeeds, rather than assuming the failed request did nothing.
        if down and control not in held:
            held.append(control)
        action = ("key" if is_key else "button") + ("_down" if down else "_up")
        attempt = self._attempt(action, str(control))
        if self.backend == "xlib":
            from Xlib import X
            from Xlib.ext import xtest

            event = (X.KeyPress if down else X.KeyRelease) if is_key else (X.ButtonPress if down else X.ButtonRelease)
            errors_before = len(self._x_errors)
            xtest.fake_input(self._conn, event, self._keycode(control) if is_key else control)
            self._sync(errors_before)
        else:
            command = ("key" if is_key else "mouse") + ("down" if down else "up")
            self._xdotool(command, str(control))
        self.log.append(attempt)  # Only successfully confirmed backend requests.
        if not down and control in held:
            held.remove(control)
        return True

    def key_down(self, key: str) -> bool:
        return self._edge(key, True)

    def key_up(self, key: str) -> bool:
        return self._edge(key, False)

    def button_down(self, button: int) -> None:
        self._edge(button, True)

    def button_up(self, button: int) -> None:
        self._edge(button, False)

    def release_all(self) -> None:
        if self.motion is not None:
            self.motion.safety_release([*self.held, *self.held_buttons])
        failures = []
        for control in list(reversed(self.held_buttons)) + list(reversed(self.held)):
            try:
                self.button_up(control) if isinstance(control, int) else self.key_up(control)
            except Exception as exc:
                failures.append(f"{control}: {exc}")
        if failures:
            raise InputError("Cannot confirm input release: " + "; ".join(failures))

    # -- bounded actions -------------------------------------------------------------

    @contextmanager
    def hold(self, key: str) -> Iterator[None]:
        """Hold ``key`` for the ``with`` body; always released."""
        try:
            self.key_down(key)
            yield
        finally:
            self.key_up(key)

    def press(self, key: str, duration_s: float = 0.08, *, pump=None) -> None:
        """Hold ``key`` for ``duration_s``. ``pump()`` runs every few ms while the key is down (#289 take 14).

        A blocking sleep here stopped the frame consumer for the whole piece (0.5 s walk pieces produced the
        take's 0.55 s frame gaps). ``pump`` keeps frames and scene readings flowing for the same duration.
        """
        if not 0 <= duration_s <= MAX_HOLD_S:
            raise InputError(f"press duration must be within [0, {MAX_HOLD_S}]s")
        with self.hold(key):
            _hold_for(duration_s, pump)

    def press_chord(self, keys, duration_s, *, allowed=lambda: True, pump=None):
        """Bounded concurrent keyboard chord at the existing input owner."""
        if not 0 <= duration_s <= MAX_HOLD_S:
            raise InputError(f"press duration must be within [0, {MAX_HOLD_S}]s")
        if len(set(keys)) != len(keys):
            raise InputError("Chord contains duplicate keys")
        with ExitStack() as releases:
            for key in keys:
                if not allowed():
                    return
                releases.enter_context(self.hold(key))
            if allowed():
                _hold_for(duration_s, pump)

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

            errors_before = len(self._x_errors)
            xtest.fake_input(self._conn, X.MotionNotify, x=int(x), y=int(y))
            self._sync(errors_before)
        else:
            self._xdotool("mousemove", str(int(x)), str(int(y)))
        self._record("move", f"{int(x)},{int(y)}")

    def move_relative(self, dx: int, dy: int) -> tuple[int, int]:
        """Relative XTest motion for in-game mouse look, never menu positioning."""
        dx, dy = int(dx), int(dy)
        if self.motion is not None:
            dx, dy = self.motion.look(dx, dy)
            if not (dx or dy):
                return (0, 0)
        attempt = self._attempt("move_relative", f"{dx},{dy}")
        if self.backend == "xlib":
            from Xlib import X
            from Xlib.ext import xtest

            # XTEST FakeInput uses detail=True for relative MotionNotify.
            errors_before = len(self._x_errors)
            xtest.fake_input(self._conn, X.MotionNotify, detail=1, x=dx, y=dy)
            self._sync(errors_before)
        else:
            self._xdotool("mousemove_relative", "--", str(dx), str(dy))
        self.log.append(attempt)
        return dx, dy

    @contextmanager
    def hold_button(self, button: int) -> Iterator[None]:
        """Hold a real mouse button without moving the pointer."""
        try:
            self.button_down(button)
            yield
        finally:
            self.button_up(button)

    def click(self, x: int, y: int, button: int = 1, settle_s: float = 0.12,
              *, before_press: Callable[[], None] | None = None) -> None:
        # Approach from a few pixels away first: right after a menu opens, WaW (via Wine's
        # mouse-look pointer warp) can drop the first motion event, and the press then lands on
        # the item under the stale centre cursor (TH-T4: a Quick Revive click bought Tier 2).
        self.move(x + APPROACH_PX, y + APPROACH_PX)
        time.sleep(0.06)
        self.move(x, y)
        time.sleep(settle_s)
        if before_press is not None:
            before_press()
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

    def client_pixels(self, window: GameWindow) -> bytes:
        """Read only the game client for the local operator's live preview.

        The dedicated Xvfb uses 24-bit depth in 32-bit little-endian pixels.
        The recorder's separately timed evidence captures use capture.py.
        """
        if self.backend != "xlib":
            raise InputError("Local game view requires the rig's Xlib backend")
        from Xlib import X

        width, height = window.client_size
        resource = self._conn.create_resource_object("window", window.window_id)
        image = resource.get_image(0, 0, width, height, X.ZPixmap, 0xffffff)
        if image.depth != 24 or len(image.data) != width * height * 4:
            raise InputError("Unsupported dedicated game client pixel format")
        return image.data

    def focus(self, window: GameWindow) -> None:
        if self.backend == "xlib":
            from Xlib import X

            win = self._conn.create_resource_object("window", window.window_id)
            errors_before = len(self._x_errors)
            win.set_input_focus(X.RevertToParent, X.CurrentTime)
            self._sync(errors_before)
        else:
            self._xdotool("windowfocus", str(window.window_id))
        self._record("focus", str(window.window_id))

    def focus_root(self) -> None:
        """Move focus to the leased display root for a controlled focus-loss test."""
        if self.backend == "xlib":
            from Xlib import X

            errors_before = len(self._x_errors)
            self._conn.screen().root.set_input_focus(X.RevertToParent, X.CurrentTime)
            self._sync(errors_before)
        else:
            # xdotool accepts the root window ID returned by xwininfo.
            import re

            info = subprocess.check_output(["xwininfo", "-root"],
                                           env=dict(os.environ, DISPLAY=self.display_name), text=True)
            match = re.search(r"Window id: (0x[0-9a-fA-F]+)", info)
            if match is None:
                raise InputError("Cannot identify display root window")
            self._xdotool("windowfocus", match.group(1))
        self._record("focus_root", "")

    def is_focused(self, window: GameWindow) -> bool:
        """Read, never steal, focus. Suitable for a separate Player Bot monitor."""
        if self.backend != "xlib":
            return int(self._xdotool("getwindowfocus").strip()) == window.window_id
        from Xlib import X

        focused = self._conn.get_input_focus().focus
        while hasattr(focused, "id"):
            if focused.id == window.window_id:
                return True
            parent = focused.query_tree().parent
            if parent == X.NONE or parent.id == focused.id:
                break
            focused = parent
        return False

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


HOLD_PUMP_SLICE_S = .01


def _hold_for(duration_s: float, pump) -> None:
    """Sleep ``duration_s`` in short slices, calling ``pump()`` between them when given."""
    end = time.monotonic() + duration_s
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0:
            return
        if pump is not None:
            pump()
        time.sleep(min(HOLD_PUMP_SLICE_S, remaining))
