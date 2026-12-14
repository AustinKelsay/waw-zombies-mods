"""Native Windows client kit: real input, GDI capture, and playtest bundles (TH-T6, #143).

Standard library only (``ctypes`` Win32). Two uses, both through ``scripts/run_coop_peer_win.py``:

- **Peer adapter.** ``WinEndpoint`` has the ``coop.PeerEndpoint`` shape, so
  ``peer_protocol.serve`` answers the host over SSH exactly like the Linux adapter:
  ``SendInput`` for keys and clicks, ``BitBlt`` + ``GetDIBits`` for frames, and the
  ``+set logfile 2 +set developer 1`` console log.
- **Operator bundle.** ``collect_bundle`` is the one-command mode for a human playtester: it
  grabs frame bursts on hotkeys while they play, then gathers client logs, a scraped
  asset-error report, and the ``preflight_fingerprint.ps1`` hashes into one zip.

Everything that decides something (launch line, key map, coordinates, DIB -> PNG, protocol,
log scan, bundle layout) is pure and tested on Linux/macOS; only ``Win32`` touches ``windll``.
This module must not import ``session`` / ``coop`` / ``build_mod`` (they need ``fcntl``).
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

from waw_harness import bridge, capture, menu_rects
from waw_harness.client_log import AssetError, PairedAssetErrors, pair_asset_errors, scan_client_asset_errors
from waw_harness.frontend import FRONTEND_DVARS, parse_menu_beacons
from waw_harness.logtail import LogTail, preferred_console_log

__all__ = (
    "AssetError", "PairedAssetErrors", "pair_asset_errors", "scan_client_asset_errors",
    "WinClientError", "WinEndpoint", "Win32", "absolute_coords", "collect_bundle", "dib_to_image",
    "dib_to_png", "launch_command", "launch_env", "vk_for_key",
)

MOD_NAME = "waw_gauntlet"
GAME_TITLE_RE = re.compile(r"Call of Duty|CoDWaW", re.IGNORECASE)
R_MODE = "1280x720"
OPEN_TIMEOUT_S = 140.0
MAX_HOLD_S = 10.0
APPROACH_PX = 4
FINGERPRINT_PS1 = Path(__file__).resolve().parents[1] / "preflight_fingerprint.ps1"
BUNDLE_SCHEMA = 1
# Hotkeys polled during an operator bundle (WaW binds none of these by default).
BUNDLE_HOTKEYS: tuple[tuple[str, str], ...] = (("F6", "hellhound"), ("F7", "acid"), ("F8", "cryo"))
BUNDLE_FINISH_KEY = "F9"
BURST_FRAMES = 4
BURST_INTERVAL_S = 0.25  # the gait oracle needs >= 200 ms between frames

# X11 key names (what the host sends) -> Windows virtual-key codes.
VK_CODES: dict[str, int] = {
    "escape": 0x1B, "return": 0x0D, "space": 0x20, "tab": 0x09, "backspace": 0x08,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "shift_l": 0xA0, "control_l": 0xA2, "alt_l": 0xA4,
    "prior": 0x21, "next": 0x22, "home": 0x24, "end": 0x23, "grave": 0xC0,
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
}
EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28}


class WinClientError(RuntimeError):
    pass


# --------------------------------------------------------------------------------------
# Pure helpers (tested on every OS)
# --------------------------------------------------------------------------------------


def vk_for_key(key: str) -> int:
    """Virtual-key code for an X11 key name (``Escape``, ``F11``, ``w``, ``3`` ...)."""
    if len(key) == 1 and key.isascii() and key.isalnum():
        return ord(key.upper())
    try:
        return VK_CODES[key.lower()]
    except KeyError:
        raise WinClientError(f"Unknown key {key!r}") from None


def absolute_coords(x: int, y: int, desktop: tuple[int, int, int, int]) -> tuple[int, int]:
    """Screen pixel -> ``MOUSEEVENTF_ABSOLUTE | VIRTUALDESK`` units (0-65535) over ``desktop`` (x, y, w, h)."""
    dx, dy, dw, dh = desktop
    return round((x - dx) * 65535 / max(1, dw - 1)), round((y - dy) * 65535 / max(1, dh - 1))


def dib_to_image(bits: bytes, width: int, height: int, bpp: int = 32, *, top_down: bool = True) -> capture.Image:
    """BGR(A) device-independent bitmap rows (DWORD aligned) -> an RGB ``capture.Image``.

    Alpha is dropped: ``BitBlt`` from the screen leaves it zero, which a PNG viewer would
    show as fully transparent.
    """
    if bpp not in (24, 32):
        raise WinClientError(f"Unsupported DIB depth {bpp}")
    size = bpp // 8
    stride = (width * size + 3) & ~3
    if len(bits) < stride * height:
        raise WinClientError(f"DIB holds {len(bits)} bytes, expected {stride * height} for {width}x{height}x{bpp}")
    rows = []
    for y in range(height):
        start = stride * (y if top_down else height - 1 - y)
        row = bits[start : start + width * size]
        rgb = bytearray(width * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = row[2::size], row[1::size], row[0::size]
        rows.append(bytes(rgb))
    return capture.Image(width, height, 3, rows)


def dib_to_png(bits: bytes, width: int, height: int, bpp: int = 32, *, top_down: bool = True) -> bytes:
    return capture.encode_png(dib_to_image(bits, width, height, bpp, top_down=top_down))


def default_game_dir(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    if env.get("WAW_GAME_DIR"):
        return Path(env["WAW_GAME_DIR"])
    return Path(env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam/steamapps/common/Call of Duty World at War"


def default_appdata(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    if env.get("WAW_APPDATA"):
        return Path(env["WAW_APPDATA"])
    return Path(env.get("LOCALAPPDATA", "")) / "Activision" / "CoDWaW"


def launch_command(
    game_dir: Path, appdata: Path, dvars: Sequence[tuple[str, str]] = (), extra_args: Sequence[str] = (),
) -> list[str]:
    """Windowed ``CoDWaW.exe`` with the mod, ``logfile 2``, and ``developer 1``."""
    cmd = [str(Path(game_dir) / "CoDWaW.exe")]
    base = (
        ("fs_homepath", str(appdata)), ("fs_game", f"mods/{MOD_NAME}"), ("logfile", "2"), ("developer", "1"),
        ("r_fullscreen", "0"), ("r_mode", R_MODE), ("com_introPlayed", "1"), ("vid_xpos", "0"), ("vid_ypos", "0"),
    )
    for key, value in (*base, *dvars):
        cmd += ["+set", str(key), str(value)]
    return cmd + list(extra_args)


def launch_env(base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    env["SteamAppId"] = env["SteamGameId"] = "10090"
    return env


def fingerprint_command(out: Path, *, game_dir: Path, appdata: Path, label: str, script: Path = FINGERPRINT_PS1) -> list[str]:
    """``preflight_fingerprint.ps1`` on Windows; its Python twin everywhere else."""
    if sys.platform == "win32":
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                "-GameDir", str(game_dir), "-AppData", str(appdata), "-Label", label, "-Out", str(out)]
    return [sys.executable, str(script.with_suffix(".py")), "--game-dir", str(game_dir), "--appdata", str(appdata),
            "--label", label, "--out", str(out)]


# --------------------------------------------------------------------------------------
# Win32 (the only part that needs Windows)
# --------------------------------------------------------------------------------------

_ULONG_PTR = ctypes.c_size_t
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x8
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x1, 0x2, 0x4
MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
SRCCOPY, CAPTUREBLT, DIB_RGB_COLORS, BI_RGB = 0x00CC0020, 0x40000000, 0, 0
SM_VIRTUAL = (76, 77, 78, 79)  # x, y, cx, cy of the virtual desktop


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_int32), ("dy", ctypes.c_int32), ("mouseData", ctypes.c_uint32),
                ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32), ("dwExtraInfo", _ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_uint16), ("wScan", ctypes.c_uint16), ("dwFlags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("dwExtraInfo", _ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_uint32), ("u", _INPUTUNION)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int32), ("top", ctypes.c_int32), ("right", ctypes.c_int32), ("bottom", ctypes.c_int32)]


def key_input(vk: int, scan: int, *, up: bool) -> INPUT:
    """Scan-code key event (DirectInput-style games ignore pure virtual-key events)."""
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0)
    return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0, scan, flags, 0, 0))


def mouse_input(flags: int, x: int = 0, y: int = 0) -> INPUT:
    return INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(x, y, 0, flags, 0, 0))


class Win32:
    """Thin ``user32`` / ``gdi32`` wrapper bound to the game window."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise WinClientError("The Windows client kit needs a Windows desktop session")
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        handle = ctypes.c_void_p
        for dll, name, res, args in (
            (self.user32, "GetDC", handle, [handle]),
            (self.user32, "ReleaseDC", ctypes.c_int, [handle, handle]),
            (self.user32, "GetClientRect", ctypes.c_int, [handle, handle]),
            (self.user32, "ClientToScreen", ctypes.c_int, [handle, handle]),
            (self.user32, "GetWindowTextW", ctypes.c_int, [handle, ctypes.c_wchar_p, ctypes.c_int]),
            (self.user32, "IsWindowVisible", ctypes.c_int, [handle]),
            (self.user32, "SetForegroundWindow", ctypes.c_int, [handle]),
            (self.user32, "GetForegroundWindow", handle, []),
            (self.user32, "SendInput", ctypes.c_uint, [ctypes.c_uint, handle, ctypes.c_int]),
            (self.user32, "MapVirtualKeyW", ctypes.c_uint, [ctypes.c_uint, ctypes.c_uint]),
            (self.user32, "GetAsyncKeyState", ctypes.c_short, [ctypes.c_int]),
            (self.gdi32, "CreateCompatibleDC", handle, [handle]),
            (self.gdi32, "CreateCompatibleBitmap", handle, [handle, ctypes.c_int, ctypes.c_int]),
            (self.gdi32, "SelectObject", handle, [handle, handle]),
            (self.gdi32, "DeleteObject", ctypes.c_int, [handle]),
            (self.gdi32, "DeleteDC", ctypes.c_int, [handle]),
            (self.gdi32, "BitBlt", ctypes.c_int, [handle, *[ctypes.c_int] * 4, handle, ctypes.c_int, ctypes.c_int, ctypes.c_uint32]),
            (self.gdi32, "GetDIBits", ctypes.c_int,
             [handle, handle, ctypes.c_uint, ctypes.c_uint, handle, handle, ctypes.c_uint]),
        ):
            fn = getattr(dll, name)
            fn.restype, fn.argtypes = res, args
        try:  # physical pixels on scaled desktops, or clicks and frames land off the client area
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
        except (OSError, AttributeError):
            self.user32.SetProcessDPIAware()

    def find_window(self) -> int | None:
        found: list[int] = []
        proto = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

        def visit(hwnd, _param) -> int:
            title = ctypes.create_unicode_buffer(256)
            if self.user32.IsWindowVisible(hwnd) and self.user32.GetWindowTextW(hwnd, title, 256) and GAME_TITLE_RE.search(title.value):
                _, _, w, h = self.client_rect(hwnd)
                if w >= 640 and h >= 480:
                    found.append(hwnd)
            return 1

        self.user32.EnumWindows(proto(visit), None)
        return found[0] if found else None

    def client_rect(self, hwnd: int) -> tuple[int, int, int, int]:
        rect, origin = RECT(), POINT(0, 0)
        self.user32.GetClientRect(hwnd, ctypes.byref(rect))
        self.user32.ClientToScreen(hwnd, ctypes.byref(origin))
        return origin.x, origin.y, rect.right - rect.left, rect.bottom - rect.top

    def focus(self, hwnd: int) -> None:
        if self.user32.GetForegroundWindow() == hwnd:
            return
        # A background process may only steal the foreground right after synthetic input.
        self.send([key_input(0x12, 0x38, up=False), key_input(0x12, 0x38, up=True)])
        self.user32.SetForegroundWindow(hwnd)
        deadline = time.monotonic() + 2.0
        while self.user32.GetForegroundWindow() != hwnd:
            if time.monotonic() >= deadline:
                raise WinClientError("CoDWaW window did not take the foreground (locked desktop or UAC prompt?)")
            time.sleep(0.05)

    def send(self, inputs: Sequence[INPUT]) -> None:
        array = (INPUT * len(inputs))(*inputs)
        sent = self.user32.SendInput(len(inputs), array, ctypes.sizeof(INPUT))
        if sent != len(inputs):
            raise WinClientError(f"SendInput delivered {sent}/{len(inputs)} events (is the desktop interactive?)")

    def key(self, vk: int, *, up: bool) -> None:
        self.send([key_input(vk, self.user32.MapVirtualKeyW(vk, 0), up=up)])

    def desktop(self) -> tuple[int, int, int, int]:
        return tuple(self.user32.GetSystemMetrics(i) for i in SM_VIRTUAL)

    def move(self, x: int, y: int) -> None:
        ax, ay = absolute_coords(x, y, self.desktop())
        self.send([mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, ax, ay)])

    def button(self, *, up: bool) -> None:
        self.send([mouse_input(MOUSEEVENTF_LEFTUP if up else MOUSEEVENTF_LEFTDOWN)])

    def pressed(self, vk: int) -> bool:
        return bool(self.user32.GetAsyncKeyState(vk) & 0x8000)

    def grab(self, rect: tuple[int, int, int, int]) -> bytes:
        """PNG of a screen rectangle: ``BitBlt`` off the desktop DC, then top-down 32-bit ``GetDIBits``."""
        x, y, w, h = rect
        screen = memory = bitmap = old = None
        selected = False
        try:
            screen = self.user32.GetDC(None)
            if not screen:
                raise WinClientError("GetDC(None) returned NULL")
            memory = self.gdi32.CreateCompatibleDC(screen)
            if not memory:
                raise WinClientError("CreateCompatibleDC returned NULL")
            bitmap = self.gdi32.CreateCompatibleBitmap(screen, w, h)
            if not bitmap:
                raise WinClientError("CreateCompatibleBitmap returned NULL")
            old = self.gdi32.SelectObject(memory, bitmap)
            if not old:
                raise WinClientError("SelectObject(bitmap) failed")
            selected = True
            if not self.gdi32.BitBlt(memory, 0, 0, w, h, screen, x, y, SRCCOPY | CAPTUREBLT):
                raise WinClientError(f"BitBlt failed ({ctypes.get_last_error()})")
            self.gdi32.SelectObject(memory, old)  # GetDIBits needs the bitmap deselected
            selected = False
            header = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, BI_RGB, 0, 0, 0, 0, 0)
            buffer = ctypes.create_string_buffer(w * h * 4)
            lines = self.gdi32.GetDIBits(memory, bitmap, 0, h, buffer, ctypes.byref(header), DIB_RGB_COLORS)
            if lines != h:
                raise WinClientError(f"GetDIBits returned {lines}/{h} rows")
            return dib_to_png(buffer.raw, w, h)
        finally:
            if selected and memory and old:
                self.gdi32.SelectObject(memory, old)
            if bitmap:
                self.gdi32.DeleteObject(bitmap)
            if memory:
                self.gdi32.DeleteDC(memory)
            if screen:
                self.user32.ReleaseDC(None, screen)


# --------------------------------------------------------------------------------------
# Peer endpoint (coop.PeerEndpoint shape)
# --------------------------------------------------------------------------------------


class WinEndpoint:
    """One real CoDWaW.exe on an interactive Windows desktop, driven like ``coop.LocalEndpoint``."""

    def __init__(
        self, game_dir: Path, appdata: Path, *, api: Win32 | None = None,
        popen: Callable = subprocess.Popen, sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic, open_timeout_s: float = OPEN_TIMEOUT_S,
    ):
        self.game_dir, self.appdata = Path(game_dir), Path(appdata)
        self.api = api if api is not None else Win32()
        self.popen, self.sleep, self.clock, self.open_timeout_s = popen, sleep, clock, open_timeout_s
        self.tail = LogTail(self.appdata, MOD_NAME)
        self.proc = None
        self.hwnd: int | None = None
        self.held: list[int] = []

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _clear_previous_run(self) -> None:
        (self.appdata / "__CoDWaW").unlink(missing_ok=True)  # "Run in Safe Mode?" sentinel
        for rel in (f"mods/{MOD_NAME}/console.log", "main/console.log"):
            (self.appdata / rel).unlink(missing_ok=True)

    def open(self, dvars: tuple) -> None:
        if not (self.game_dir / "CoDWaW.exe").is_file():
            raise WinClientError(f"CoDWaW.exe not found in {self.game_dir}")
        self.close()
        self._clear_previous_run()
        bridge.install_binds(self.appdata)
        self.tail.reset()
        cmd = launch_command(
            self.game_dir, self.appdata, (*bridge.BRIDGE_BOOT_DVARS, *FRONTEND_DVARS, *dvars), bridge.launch_args(),
        )
        self.proc = self.popen(cmd, cwd=str(self.game_dir), env=launch_env(),
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = self.clock() + self.open_timeout_s
            while not parse_menu_beacons(self.tail.text):
                self.tail.poll()
                if self.tail.fatal:
                    raise WinClientError(f"Fatal engine error during boot: {self.tail.fatal[0][1]}")
                if not self.alive():
                    raise WinClientError("CoDWaW.exe exited during boot (is Steam running and signed in?)")
                if self.clock() >= deadline:
                    raise WinClientError(f"No frontend menu beacon within {self.open_timeout_s:.0f}s (test-profile mod.ff installed?)")
                self.sleep(0.2)
            self.hwnd = self.api.find_window()
            if self.hwnd is None:
                raise WinClientError("CoDWaW window not found")
        except BaseException:
            self.close()
            raise

    def poll(self) -> None:
        self.tail.poll()
        if not self.alive():
            raise WinClientError("guest CoDWaW exited")

    def _window(self) -> tuple[int, int, int, int]:
        if self.hwnd is None:
            raise WinClientError("CoDWaW is not open")
        return self.api.client_rect(self.hwnd)

    def click(self, x: float, y: float) -> None:
        rect = self._window()
        self.api.focus(self.hwnd)
        sx, sy = (round(v) for v in menu_rects.virtual_to_screen(x, y, rect[:2], rect[2:]))
        # Same two-step approach as XInput.click: WaW can drop the first motion after a menu opens.
        self.api.move(sx + APPROACH_PX, sy + APPROACH_PX)
        self.sleep(0.06)
        self.api.move(sx, sy)
        self.sleep(0.12)
        self.api.button(up=False)
        try:
            self.sleep(0.05)
        finally:
            self.api.button(up=True)

    def press(self, key: str, seconds: float = 0.08) -> None:
        if not 0 <= seconds <= MAX_HOLD_S:
            raise WinClientError(f"press duration must be within [0, {MAX_HOLD_S}]s")
        if key == "mouse1":
            # An in-game hold must leave the camera alone. Menu clicks move it.
            self._window()
            self.api.focus(self.hwnd)
            self.api.button(up=False)
            try:
                self.sleep(seconds)
            finally:
                self.api.button(up=True)
            return
        vk = vk_for_key(key)
        self._window()
        self.api.focus(self.hwnd)
        self.api.key(vk, up=False)
        self.held.append(vk)
        try:
            self.sleep(seconds)
        finally:
            self.api.key(vk, up=True)
            self.held.remove(vk)

    def frame(self, path: Path) -> None:
        rect = self._window()
        self.api.focus(self.hwnd)  # BitBlt reads the screen: an overlapping window would be captured
        Path(path).write_bytes(self.api.grab(rect))

    def close(self) -> None:
        for vk in list(self.held):
            try:
                self.api.key(vk, up=True)
            except WinClientError:
                pass
        self.held.clear()
        proc, self.proc, self.hwnd = self.proc, None, None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
        finally:
            bridge.remove_bridge_files(self.appdata)
            (self.appdata / "__CoDWaW").unlink(missing_ok=True)


# --------------------------------------------------------------------------------------
# Operator-assisted bundle
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BundleFrame:
    label: str
    path: Path
    t_s: float


def grab_burst(
    grab: Callable[[], bytes], frames_dir: Path, label: str, *, count: int = BURST_FRAMES,
    interval_s: float = BURST_INTERVAL_S, clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> list[BundleFrame]:
    """``count`` frames at least ``interval_s`` apart (grab time included)."""
    frames_dir.mkdir(parents=True, exist_ok=True)
    out: list[BundleFrame] = []
    for i in range(count):
        if out:
            delay = out[-1].t_s + interval_s - clock()
            if delay > 0:
                sleep(delay)
        t = clock()
        path = frames_dir / f"{label}_{i:02d}.png"
        path.write_bytes(grab())
        out.append(BundleFrame(path.stem, path, t))
    return out


def capture_until_done(
    api, frames_dir: Path, *, out: Callable[[str], None] = print, clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep, timeout_s: float = 3600.0,
) -> list[BundleFrame]:
    """Poll the bundle hotkeys while the operator plays; one burst per press until the finish key."""
    frames: list[BundleFrame] = []
    bursts: dict[str, int] = {}
    deadline = clock() + timeout_s
    while clock() < deadline:
        if api.pressed(vk_for_key(BUNDLE_FINISH_KEY)):
            break
        for key, label in BUNDLE_HOTKEYS:
            if not api.pressed(vk_for_key(key)):
                continue
            hwnd = api.find_window()
            if hwnd is None:
                out(f"{key}: no CoDWaW window, nothing captured")
            else:
                bursts[label] = bursts.get(label, 0) + 1
                burst = grab_burst(lambda: api.grab(api.client_rect(hwnd)), frames_dir, f"{label}_{bursts[label]:02d}",
                                   clock=clock, sleep=sleep)
                frames += burst
                out(f"{key}: captured {label} burst {bursts[label]} ({len(burst)} frames)")
            while api.pressed(vk_for_key(key)) and clock() < deadline:
                sleep(0.05)
        sleep(0.03)
    return frames


def collect_bundle(
    out_dir: Path, *, game_dir: Path, appdata: Path, label: str = "client", frames: Sequence[BundleFrame] = (),
    host_log: Path | None = None, run: Callable = subprocess.run, out: Callable[[str], None] = print,
) -> Path:
    """Write the playtest bundle folder plus ``<out_dir>.zip``; returns the zip path.

    Contents: ``logs/`` (every client console.log), ``asset_errors.json`` (scraped, and paired
    against ``host_log`` when given), ``fingerprint.json`` (install + mod hashes), ``frames/``,
    and ``manifest.json``. A step that fails is recorded in the manifest; the rest still ships.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []

    logs_dir = out_dir / "logs"
    logs_dir.mkdir(exist_ok=True)
    for name, source in (("mod.console.log", appdata / "mods" / MOD_NAME / "console.log"), ("main.console.log", appdata / "main" / "console.log")):
        if source.is_file():
            shutil.copyfile(source, logs_dir / name)
    newest = preferred_console_log(appdata, MOD_NAME)
    if newest is None:
        problems.append(f"no console.log under {appdata}: start the game through this kit (+set logfile 2 +set developer 1) first")
        log_text = ""
    else:
        log_text = newest.read_text(encoding="latin1", errors="replace")
    errors = scan_client_asset_errors(log_text)
    report: dict = {"source": str(newest) if newest else None, "errors": [e.as_dict() for e in errors]}
    if host_log is not None:
        report["paired"] = pair_asset_errors(log_text, Path(host_log).read_text(encoding="latin1", errors="replace")).as_dict()
    (out_dir / "asset_errors.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    out(f"client log: {len(errors)} asset error(s)")

    fingerprint = out_dir / "fingerprint.json"
    try:
        result = run(fingerprint_command(fingerprint, game_dir=game_dir, appdata=appdata, label=label),
                     capture_output=True, text=True, timeout=600)
        if result.returncode != 0 or not fingerprint.is_file():
            problems.append(f"fingerprint failed ({result.returncode}): {(result.stderr or result.stdout or '').strip()[-400:]}")
    except (OSError, subprocess.SubprocessError) as exc:
        problems.append(f"fingerprint failed: {exc}")

    files = {
        path.relative_to(out_dir).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(out_dir.rglob("*")) if path.is_file() and path.name != "manifest.json"
    }
    manifest = {
        "schema": BUNDLE_SCHEMA,
        "label": label,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "asset_error_count": len(errors),
        "frames": [{"label": f.label, "path": f.path.relative_to(out_dir).as_posix(), "t_s": round(f.t_s, 3)} for f in frames],
        "files": files,
        "problems": problems,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    zip_path = out_dir.with_name(out_dir.name + ".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(out_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(out_dir).as_posix())
    for problem in problems:
        out(f"WARNING: {problem}")
    return zip_path
