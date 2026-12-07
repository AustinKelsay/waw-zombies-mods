"""SDL2 game-only viewer on the operator desktop.

Only events delivered to this explicit window are considered; no desktop input
hooks, evdev, global shortcuts, screen capture or polling of host key state.
SDL handles native relative mouse capture; no host pointer warps are generated.
The leased Xvfb game still receives its ordinary XTest controls.
"""
from __future__ import annotations

import ctypes as C
import ctypes.util
from dataclasses import dataclass

from waw_harness.playerbot_recorder import RecordingError, KEYS

U32, S32, U8, U16, Ptr = C.c_uint32, C.c_int32, C.c_uint8, C.c_uint16, C.c_void_p
WINDOW, KEY_DOWN, KEY_UP = 0x200, 0x300, 0x301
MOTION, BUTTON_DOWN, BUTTON_UP = 0x400, 0x401, 0x402
FOCUS_LOST, WINDOW_CLOSE = 13, 14
FOCUSED = 0x200
SCANCODE = 1 << 30
MODE_KEY, STOP_KEY = SCANCODE | 65, SCANCODE | 67
KEY_NAMES = {ord(key): key for key in KEYS if len(key) == 1}
KEY_NAMES.update({13: "Return", 27: "Escape", 32: "space", SCANCODE | 79: "Right",
                  SCANCODE | 80: "Left", SCANCODE | 81: "Down", SCANCODE | 82: "Up",
                  SCANCODE | 225: "Shift_L", SCANCODE | 229: "Shift_L"})
KEY_CODES = {name: code for code, name in KEY_NAMES.items()}
# A diagnostic injects events into *its own* SDL queue, not into the host
# desktop or kernel. A marker distinguishes them from operator inputs.
SCRIPT_MARKER = 0xA5


class KeySym(C.Structure):
    _fields_ = [("scancode", S32), ("sym", S32), ("mod", U16), ("unused", U32)]


class Keyboard(C.Structure):
    _fields_ = [("type", U32), ("timestamp", U32), ("window", U32), ("state", U8),
                ("repeat", U8), ("marker", U8), ("pad", U8), ("keysym", KeySym)]


class Motion(C.Structure):
    _fields_ = [("type", U32), ("timestamp", U32), ("window", U32), ("which", U32),
                ("state", U32), ("x", S32), ("y", S32), ("dx", S32), ("dy", S32)]


class Button(C.Structure):
    _fields_ = [("type", U32), ("timestamp", U32), ("window", U32), ("which", U32),
                ("button", U8), ("state", U8), ("clicks", U8), ("pad", U8),
                ("x", S32), ("y", S32)]


class Window(C.Structure):
    _fields_ = [("type", U32), ("timestamp", U32), ("window", U32), ("event", U8),
                ("pad", U8 * 3), ("data1", S32), ("data2", S32)]


class Event(C.Union):
    # SDL2's ABI fixes SDL_Event to 56 bytes on 64-bit Linux.
    _fields_ = [("type", U32), ("key", Keyboard), ("motion", Motion),
                ("button", Button), ("window", Window), ("pad", U8 * 56),
                ("alignment", C.c_uint64)]


@dataclass(frozen=True)
class ViewEvent:
    operation: str
    control: object
    queue_age_ms: int
    point: tuple[int, int] | None = None


class GameView:
    def __init__(self, client_size, *, scripted=False):
        self.client_size = client_size
        self.scripted = scripted
        self.relative = False
        self.window = self.renderer = self.texture = None
        library = ctypes.util.find_library("SDL2-2.0") or ctypes.util.find_library("SDL2")
        if not library:
            raise RecordingError("SDL2 is required for the local interactive game window")
        self.sdl = C.CDLL(library)
        self._bind()

    def _bind(self):
        signatures = {
            "SDL_Init": (C.c_int, U32), "SDL_Quit": (None,),
            "SDL_GetError": (C.c_char_p,), "SDL_GetCurrentVideoDriver": (C.c_char_p,),
            "SDL_CreateWindow": (Ptr, C.c_char_p, S32, S32, S32, S32, U32),
            "SDL_DestroyWindow": (None, Ptr), "SDL_GetWindowID": (U32, Ptr),
            "SDL_GetWindowFlags": (U32, Ptr), "SDL_GetWindowSize": (None, Ptr, Ptr, Ptr),
            "SDL_SetWindowTitle": (None, Ptr, C.c_char_p), "SDL_RaiseWindow": (None, Ptr),
            "SDL_SetWindowInputFocus": (S32, Ptr), "SDL_CreateRenderer": (Ptr, Ptr, S32, U32),
            "SDL_DestroyRenderer": (None, Ptr), "SDL_CreateTexture": (Ptr, Ptr, U32, S32, S32, S32),
            "SDL_DestroyTexture": (None, Ptr), "SDL_UpdateTexture": (S32, Ptr, Ptr, Ptr, S32),
            "SDL_RenderClear": (S32, Ptr), "SDL_RenderCopy": (S32, Ptr, Ptr, Ptr, Ptr),
            "SDL_RenderPresent": (None, Ptr), "SDL_PollEvent": (S32, Ptr),
            "SDL_PushEvent": (S32, Ptr), "SDL_GetTicks": (U32,),
            "SDL_SetRelativeMouseMode": (S32, S32), "SDL_StopTextInput": (None,),
            "SDL_SetHint": (S32, C.c_char_p, C.c_char_p),
        }
        for name, (result, *args) in signatures.items():
            fn = getattr(self.sdl, name)
            fn.restype, fn.argtypes = result, args

    def error(self, action):
        return RecordingError(f"{action}: {self.sdl.SDL_GetError().decode(errors='replace')}")

    def __enter__(self):
        if self.sdl.SDL_Init(0x20) != 0:
            raise self.error("Cannot open game viewer on local desktop")
        try:
            self.sdl.SDL_StopTextInput()
            self.sdl.SDL_SetHint(b"SDL_MOUSE_RELATIVE_MODE_WARP", b"0")
            w, h = self.client_size
            self.window = self.sdl.SDL_CreateWindow(b"Player Bot recording - MENU | F8 look / F10 stop",
                                                    0x2FFF0000, 0x2FFF0000, w, h, 4)
            if not self.window:
                raise self.error("Create game view")
            self.window_id = self.sdl.SDL_GetWindowID(self.window)
            self.renderer = self.sdl.SDL_CreateRenderer(self.window, -1, 0)
            if not self.renderer:
                raise self.error("Create game renderer")
            # SDL_PIXELFORMAT_ARGB8888: little-endian B,G,R,X bytes.
            self.texture = self.sdl.SDL_CreateTexture(self.renderer, 0x16362004, 1, w, h)
            if not self.texture:
                raise self.error("Create game texture")
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_):
        self.sdl.SDL_SetRelativeMouseMode(0)
        if self.texture:
            self.sdl.SDL_DestroyTexture(self.texture)
        if self.renderer:
            self.sdl.SDL_DestroyRenderer(self.renderer)
        if self.window:
            self.sdl.SDL_DestroyWindow(self.window)
        self.sdl.SDL_Quit()

    def request_script_focus(self):
        """Only the isolated diagnostic view requests its own keyboard focus."""
        if not self.scripted:
            raise RecordingError("Only the explicit diagnostic may request focus")
        self.sdl.SDL_RaiseWindow(self.window)
        if self.sdl.SDL_SetWindowInputFocus(self.window) != 0:
            raise self.error("Cannot focus isolated diagnostic window")

    @property
    def backend(self):
        return self.sdl.SDL_GetCurrentVideoDriver().decode()

    @property
    def focused(self):
        return bool(self.sdl.SDL_GetWindowFlags(self.window) & FOCUSED)

    @property
    def size(self):
        w, h = S32(), S32()
        self.sdl.SDL_GetWindowSize(self.window, C.byref(w), C.byref(h))
        return w.value, h.value

    def show(self, pixels):
        if (self.sdl.SDL_UpdateTexture(self.texture, None, pixels, self.client_size[0] * 4) != 0
                or self.sdl.SDL_RenderClear(self.renderer) != 0
                or self.sdl.SDL_RenderCopy(self.renderer, self.texture, None, None) != 0):
            raise self.error("Render game client")
        self.sdl.SDL_RenderPresent(self.renderer)

    def set_relative(self, relative):
        if self.sdl.SDL_SetRelativeMouseMode(int(relative)) != 0:
            raise self.error("Relative mouse capture unavailable")
        self.relative = relative
        mode = "LOOK" if relative else "MENU"
        self.sdl.SDL_SetWindowTitle(self.window, f"Player Bot recording - {mode} | F8 toggle / F10 stop".encode())

    def poll(self):
        event = Event()
        while self.sdl.SDL_PollEvent(C.byref(event)):
            kind = event.type
            if kind == 0x100:
                yield ViewEvent("stop", None, 0)
            elif kind == WINDOW and event.window.window == self.window_id:
                if event.window.event == FOCUS_LOST:
                    yield ViewEvent("focus_lost", None, 0)
                elif event.window.event == WINDOW_CLOSE:
                    yield ViewEvent("stop", None, 0)
            elif kind in (KEY_DOWN, KEY_UP):
                key = event.key
                if key.window != self.window_id or self.scripted != (key.marker == SCRIPT_MARKER) or key.repeat:
                    continue
                age = (self.sdl.SDL_GetTicks() - key.timestamp) % (1 << 32)
                if key.keysym.sym in (MODE_KEY, STOP_KEY):
                    if kind == KEY_DOWN:
                        yield ViewEvent("toggle" if key.keysym.sym == MODE_KEY else "stop", None, age)
                elif key.keysym.sym in KEY_NAMES:
                    yield ViewEvent("key_down" if kind == KEY_DOWN else "key_up",
                                    KEY_NAMES[key.keysym.sym], age)
            elif kind == MOTION:
                motion = event.motion
                if motion.window != self.window_id or self.scripted != (motion.which == SCRIPT_MARKER):
                    continue
                age = (self.sdl.SDL_GetTicks() - motion.timestamp) % (1 << 32)
                if self.relative:
                    if motion.dx or motion.dy:
                        yield ViewEvent("move_relative", [motion.dx, motion.dy], age)
                else:
                    yield ViewEvent("move_absolute", [motion.x, motion.y], age)
            elif kind in (BUTTON_DOWN, BUTTON_UP):
                button = event.button
                if button.window != self.window_id or self.scripted != (button.which == SCRIPT_MARKER):
                    continue
                if 1 <= button.button <= 5:
                    age = (self.sdl.SDL_GetTicks() - button.timestamp) % (1 << 32)
                    # SDL numbering (middle=2/right=3) matches X11.
                    yield ViewEvent("button_down" if kind == BUTTON_DOWN else "button_up",
                                    button.button, age, (button.x, button.y))

    def push(self, operation, control):
        """Only the explicit scripted diagnostic can inject local queue events."""
        if not self.scripted:
            raise RecordingError("Synthetic input forbidden in a human reference")
        event = Event()
        if operation in ("key_down", "key_up", "toggle", "stop"):
            event.key.type = KEY_UP if operation == "key_up" else KEY_DOWN
            event.key.window = self.window_id
            event.key.marker = SCRIPT_MARKER
            event.key.keysym.sym = (MODE_KEY if operation == "toggle" else STOP_KEY if operation == "stop"
                                    else KEY_CODES[control])
        elif operation == "move_relative":
            event.motion.type = MOTION
            event.motion.window = self.window_id
            event.motion.which = SCRIPT_MARKER
            event.motion.dx, event.motion.dy = control
        elif operation in ("button_down", "button_up"):
            event.button.type = BUTTON_DOWN if operation == "button_down" else BUTTON_UP
            event.button.window = self.window_id
            event.button.which = SCRIPT_MARKER
            event.button.button = control
        else:
            raise RecordingError("Unsupported diagnostic event")
        if self.sdl.SDL_PushEvent(C.byref(event)) != 1:
            raise self.error("Scripted game-view event lost")
