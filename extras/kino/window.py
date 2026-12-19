"""Keep a private Xwayland display alive across WaW's incompatible asset sets."""
from contextlib import contextmanager
import json
import os
import re
from pathlib import Path
import secrets
import select
import shutil
import socket
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory


def _cookie(path):
    # FamilyWild with an empty display number also works with -displayfd.
    # This file only lives in the private, mode-0700 session directory.
    cookie = secrets.token_bytes(16)
    fields = (b"", b"", b"MIT-MAGIC-COOKIE-1", cookie)
    path.write_bytes(b"\xff\xff" + b"".join(struct.pack(">H", len(v)) + v for v in fields))
    return cookie


def _stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


@contextmanager
def game_window(size):
    if not os.environ.get("WAYLAND_DISPLAY") or not shutil.which("Xwayland"):
        yield None
        return
    with TemporaryDirectory(prefix="waw-display-") as tmp:
        auth = Path(tmp) / "Xauthority"
        cookie = _cookie(auth)
        cmd = ["Xwayland", ":" + str(200 + secrets.randbelow(30000)), "-displayfd", "1", "-noreset", "-nolisten", "tcp",
               "-geometry", size, "-fullscreen", "-auth", str(auth)]
        server = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        backdrop = None
        saved = dict(os.environ)
        try:
            ready, _, _ = select.select([server.stdout], [], [], 8)
            number = server.stdout.readline().strip() if ready else b""
            if not number.isdigit():
                yield None
                return
            # Some Xlib clients require an explicit FamilyLocal record.
            fields = (socket.gethostname().encode(), number, b"MIT-MAGIC-COOKIE-1", cookie)
            with auth.open("ab") as stream:
                stream.write(b"\x01\x00" + b"".join(struct.pack(">H", len(v)) + v for v in fields))
            os.environ.update(DISPLAY=":" + number.decode("ascii"), XAUTHORITY=str(auth),
                              XDG_SESSION_TYPE="x11")
            os.environ.pop("WAYLAND_DISPLAY", None)
            backdrop = subprocess.Popen([sys.executable, __file__, size], stdin=subprocess.PIPE,
                                        env=dict(os.environ, GDK_BACKEND="x11", GDK_SCALE="1",
                                                 GDK_DPI_SCALE="1", NO_AT_BRIDGE="1"))
            print("WaW display", os.environ["DISPLAY"], flush=True)

            def show(start):
                if server.poll() is not None:
                    raise RuntimeError("WaW display closed")
                if backdrop.poll() is None:
                    stage = re.search(r'^set gauntlet_stage "([0-9]+)"$', start.config, re.M)
                    data = [start.map, start.mode, start.lobby, stage[1] if stage else ""]
                    try:
                        backdrop.stdin.write(json.dumps(data).encode() + b"\n")
                        backdrop.stdin.flush()
                    except BrokenPipeError:
                        pass

            yield show
        finally:
            for name in ("WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE"):
                if name in saved:
                    os.environ[name] = saved[name]
                else:
                    os.environ.pop(name, None)
            if backdrop is not None:
                _stop(backdrop)
                backdrop.stdin.close()
            _stop(server)
            server.stdout.close()


def is_settings_dialog(title, wm_class):
    return title == "Set Optimal Settings?" and wm_class == ("steam_app_10090", "steam_app_10090")


def watch_startup(GLib):
    # Only the private Xwayland backdrop runs this. WaW can re-detect the CPU
    # on a map switch even when its crash marker and profile are both clean.
    try:
        from Xlib import X, XK, display, error
        from Xlib.ext import xtest
    except ImportError:
        return
    try:
        connection = display.Display()
    except (OSError, error.DisplayError):
        return

    deadline = GLib.get_monotonic_time() + 20_000_000

    def check():
        try:
            if GLib.get_monotonic_time() < deadline:
                # Rootful Xwayland has no window manager. Focus may still be PointerRoot.
                focus = connection.get_input_focus().focus
                candidates = connection.screen().root.query_tree().children if focus in (X.NONE, X.PointerRoot) else [focus]
                dialog = next((w for w in candidates if w.get_attributes().map_state == X.IsViewable
                               and is_settings_dialog(w.get_wm_name(), w.get_wm_class())), None)
                if dialog is None:
                    return True
                # Alt+N keeps the player's settings. Scope input to this one Wine dialog.
                if focus in (X.NONE, X.PointerRoot):
                    dialog.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
                if connection.has_extension("XTEST") and connection.get_input_focus().focus == dialog:
                    alt, no = (connection.keysym_to_keycode(XK.string_to_keysym(k)) for k in ("Alt_L", "n"))
                    for action, key in ((X.KeyPress, alt), (X.KeyPress, no), (X.KeyRelease, no), (X.KeyRelease, alt)):
                        xtest.fake_input(connection, action, key)
                    connection.sync()
        except error.BadWindow:
            return True
        except (OSError, error.DisplayError, error.XError):
            pass
        connection.close()
        return False

    GLib.timeout_add(100, check)


def draw_loading_screen(size):
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk, GLib

    maps = {"kinodertoten": "Kino der Toten", "nazi_zombie_factory": "Der Riese",
            "nazi_zombie_asylum": "Verrückt", "nazi_zombie_prototype": "Nacht der Untoten",
            "nazi_zombie_sumpf": "Shi No Numa", "": "WaW Zombies"}
    modes = {"enhanced": "ENHANCED", "roguelite": "GAUNTLET ROGUELITE",
             "gauntlet": "ZOMBIE GAUNTLET", "classic": "CLASSIC", "menu": "NAZI ZOMBIES"}
    window = Gtk.Window(type=Gtk.WindowType.POPUP)
    window.set_accept_focus(False)
    window.set_focus_on_map(False)
    window.set_default_size(*map(int, size.split("x")))
    window.set_title("WaW Zombies")
    window.move(0, 0)
    state = ["", "menu", False, ""]
    announced = None

    def render(widget, ctx):
        width, height = widget.get_allocated_width(), widget.get_allocated_height()
        scale = min(width / 1280, height / 720)
        ctx.translate((width - 1280 * scale) / 2, (height - 720 * scale) / 2)
        ctx.scale(scale, scale)
        name, mode, lobby, stage = state
        ctx.set_source_rgb(.025, .025, .023)
        ctx.paint()
        ctx.select_font_face("DejaVu Sans", 0, 1)
        ctx.set_source_rgb(.80, .60, .28)
        ctx.set_font_size(17)
        ctx.move_to(105, 452)
        label = "COOPERATIVE" if lobby else modes[mode]
        ctx.show_text(label + ("    /    STAGE " + stage if stage else ""))
        ctx.set_source_rgb(.92, .90, .85)
        ctx.set_font_size(49)
        ctx.move_to(102, 520)
        ctx.show_text(maps[name])
        ctx.set_source_rgb(.56, .55, .52)
        ctx.set_font_size(18)
        ctx.move_to(105, 566)
        ctx.show_text("Loading" + "." * (1 + GLib.get_monotonic_time() // 350000 % 3))
        return True

    def receive(fd, condition):
        nonlocal announced
        line = sys.stdin.readline()
        if not line:
            Gtk.main_quit()
            return False
        state[:] = json.loads(line)
        # A handoff is announced during shutdown and again before Proton starts.
        if announced != line:
            watch_startup(GLib)
            announced = line
        window.queue_draw()
        return True

    window.connect("draw", render)
    window.show_all()
    window.get_window().lower()
    GLib.io_add_watch(0, GLib.IO_IN | GLib.IO_HUP, receive)
    GLib.timeout_add(350, lambda: window.queue_draw() or True)
    Gtk.main()


if __name__ == "__main__":
    draw_loading_screen(sys.argv[1])
