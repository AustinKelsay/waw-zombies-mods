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

            def show(start, *, arm=True):
                if server.poll() is not None:
                    raise RuntimeError("WaW display closed")
                if backdrop.poll() is None:
                    data = None
                    if start is not None:
                        stage = re.search(r'^set gauntlet_stage "([0-9]+)"$', start.config, re.M)
                        first = "1" if start.map and not start.lobby and start.mode in ("gauntlet", "roguelite") else ""
                        data = [start.map, start.mode, start.lobby, stage[1] if stage else first, bool(arm)]
                    try:
                        backdrop.stdin.write(json.dumps(data).encode() + b"\n")
                        backdrop.stdin.flush()
                    except BrokenPipeError:
                        pass

            show._supports_arm = True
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


WAW_CLASS = ("steam_app_10090", "steam_app_10090")


def is_settings_dialog(title, wm_class):
    return wm_class == WAW_CLASS and title in ("Set Optimal Settings?", "Improper Quit Detected", "Run in Safe Mode?")


def watch_startup(GLib, mapped):
    """Watch this private root only until WaW maps its game window."""
    try:
        from Xlib import X, XK, display, error
        from Xlib.ext import xtest
        connection = display.Display()
    except (ImportError, OSError):
        return
    except error.DisplayError:
        return

    deadline = GLib.get_monotonic_time() + 30_000_000

    def check():
        try:
            if GLib.get_monotonic_time() < deadline:
                focus = connection.get_input_focus().focus
                unclaimed = focus in (X.NONE, X.PointerRoot)
                # Wine may map the modal above an existing game window.
                for win in reversed(connection.screen().root.query_tree().children):
                    if win.get_attributes().map_state != X.IsViewable or win.get_wm_class() != WAW_CLASS:
                        continue
                    title = win.get_wm_name() or ""
                    if is_settings_dialog(title, WAW_CLASS):
                        if unclaimed:
                            win.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
                        if connection.has_extension("XTEST") and connection.get_input_focus().focus == win:
                            alt, no = (connection.keysym_to_keycode(XK.string_to_keysym(k)) for k in ("Alt_L", "n"))
                            for action, key in ((X.KeyPress, alt), (X.KeyPress, no), (X.KeyRelease, no), (X.KeyRelease, alt)):
                                xtest.fake_input(connection, action, key)
                            connection.sync()
                        return True
                    if title.startswith("Call of Duty") and win.get_geometry().width >= 640:
                        if unclaimed:
                            win.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
                            connection.sync()
                        mapped()
                        break
                else:
                    return True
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
    animating = False

    def render(widget, ctx):
        width, height = widget.get_allocated_width(), widget.get_allocated_height()
        scale = min(width / 1280, height / 720)
        ctx.translate((width - 1280 * scale) / 2, (height - 720 * scale) / 2)
        ctx.scale(scale, scale)
        name, mode, lobby, stage = state
        ctx.set_source_rgb(.025, .025, .023)
        ctx.paint()
        ctx.select_font_face("DejaVu Sans", 0, 1)
        ctx.set_source_rgb(.96, .68, .30)
        ctx.rectangle(106, 408, 44, 4)
        ctx.fill()
        ctx.set_font_size(18)
        ctx.move_to(104, 454)
        label = "COOPERATIVE" if lobby else modes[mode]
        ctx.show_text(label + ("    /    STAGE " + stage if stage else ""))
        ctx.set_source_rgb(.94, .92, .86)
        ctx.set_font_size(54)
        ctx.move_to(102, 522)
        ctx.show_text(maps[name])
        ctx.set_source_rgb(.68, .69, .66)
        ctx.set_font_size(17)
        ctx.move_to(105, 570)
        ctx.show_text("Opening lobby" if lobby else "Loading map" if name else "Opening main menu")
        # A moving light signals activity without inventing a completion percentage.
        ctx.set_source_rgb(.19, .19, .17)
        ctx.rectangle(106, 605, 1068, 2)
        ctx.fill()
        phase = GLib.get_monotonic_time() % 3_600_000 / 1_800_000
        ctx.set_source_rgb(.80, .57, .27)
        ctx.rectangle(106 + 972 * abs(phase - 1), 605, 96, 2)
        ctx.fill()
        return True

    def reveal():
        window.get_window().lower()
        return False

    def receive(fd, condition):
        nonlocal announced, animating
        line = sys.stdin.readline()
        if not line:
            Gtk.main_quit()
            return False
        data = json.loads(line)
        if data is None:
            announced = None
            animating = False
            GLib.timeout_add(250, reveal)
            return True
        arm = bool(data[4]) if len(data) > 4 else True
        state[:] = data[:4]
        animating = True
        # Cover the black cinematic only for automatic solo loads. Never cover
        # profile selection, a party lobby or a startup dialog. Fail open on timeout.
        # Only arm the startup watcher immediately before launching a new process,
        # never on the pre-exit destination preview while the old window is still mapped.
        if arm:
            token = object()
            announced = token

            def mapped():
                nonlocal announced, animating
                if announced is not token:
                    return
                if not state[0] or state[2]:
                    announced = None
                    animating = False
                    return
                window.get_window().raise_()
                GLib.timeout_add_seconds(15, lambda: announced is token and reveal())

            watch_startup(GLib, mapped)
        window.queue_draw()
        return True

    def animate():
        if animating:
            width, height = window.get_size()
            scale = min(width / 1280, height / 720)
            # Invalidate only the light strip, especially on high-resolution desktops.
            window.queue_draw_area(0, int(height / 2 + 244 * scale), width, int(5 * scale) + 2)
        return True

    window.connect("draw", render)
    window.show_all()
    window.get_window().set_pass_through(True)
    window.get_window().lower()
    GLib.io_add_watch(0, GLib.IO_IN | GLib.IO_HUP, receive)
    GLib.timeout_add(50, animate)
    Gtk.main()


if __name__ == "__main__":
    draw_loading_screen(sys.argv[1])
