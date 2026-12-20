"""Offline launcher contracts. Chromium is optional outside the visual gate."""
import base64
from contextlib import contextmanager
import hashlib
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from extras.kino import build, coop, gui, play, updater
from tests import test_kino_addon as fixtures


@contextmanager
def serving(server):
    with server:
        worker = threading.Thread(target=server.serve_forever, args=(0.05,))
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def packed(files):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, data in files:
            archive.writestr(name, data)
    return stream.getvalue()


class Updates(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        responses = self.responses = {}

        class MockRelease(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "http://example.org/bad")
                    self.end_headers()
                    return
                data = responses[self.path]
                self.send_response(200)
                self.send_header("Content-Length", str(len(data) + int(self.path == "/short")))
                self.end_headers()
                self.wfile.write(data)

        server = self.enterContext(serving(ThreadingHTTPServer(("127.0.0.1", 0), MockRelease)))
        self.url = f"http://127.0.0.1:{server.server_port}/"
        self.files = [("waw_gauntlet/mod.ff", b"new"),
                      ("waw_gauntlet/waw_gauntlet.iwd", packed([
                          (build.CALLBACK, b""), ("maps/_bz_version.gsc", b'return "1.2.3"; return "abcdef1";')]))]
        self.publish(self.files)

    def publish(self, files, name="waw_gauntlet.zip"):
        data = self.responses["/zip"] = packed(files)
        self.responses["/sums"] = f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode()
        self.responses["/"] = json.dumps(dict(tag_name="v1.2.3", body="Notes", assets=[
            dict(name=name, browser_download_url=self.url + "zip", size=len(data)),
            dict(name="SHA256SUMS.txt", browser_download_url=self.url + "sums")])).encode()

    def install(self):
        updater.install(updater.check(self.url, windows=False), self.root)

    def test_versions_redirects_limits(self):
        self.assertGreater(updater.version("0.10.0"), updater.version("0.9.99"))
        for tag in ("0.1", "01.2.3", "0.2.3-rc1", "v2.0.0+bad"):
            with self.assertRaises(ValueError):
                updater.version(tag)
        self.responses["/short"] = b"abc"
        for url in ("http://example.org/", "file:///tmp", self.url + "redirect", self.url + "short", self.url):
            with self.assertRaises(ValueError):
                updater.download(url, 10)
        self.assertTrue(updater.check(self.url, windows=False).available)
        self.publish(self.files, "WaW-Zombies-1.2.3-Kino-Windows-Kit.zip")
        self.assertTrue(updater.check(self.url, windows=True).available)

    def test_install_preserves_player_data(self):
        paths = ["sessions/last.log", "players/profiles/active.txt", "kinodertoten_updated/mod.ff", "test/pfx/keep"]
        for name in paths:
            (self.root / name).parent.mkdir(parents=True)
            (self.root / name).write_bytes(b"keep")
        self.install()
        self.assertEqual((self.root / "waw_gauntlet/mod.ff").read_bytes(), b"new")
        for name in paths:
            self.assertEqual((self.root / name).read_bytes(), b"keep")

    def test_hash_and_unsafe_members(self):
        self.responses["/sums"] = b"0" * 64 + b"  waw_gauntlet.zip\n"
        with patch.object(updater, "ZipFile", side_effect=AssertionError), self.assertRaisesRegex(updater.UpdateError, "SHA"):
            self.install()
        link = ZipInfo("symlink")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for item in (link, "../outside", "/absolute", "C:/evil", "a\\b", "sessions/log", "a:stream", "CON"):
            self.publish([*self.files, (item, b"bad")])
            with self.subTest(item=item), self.assertRaises(ValueError):
                self.install()
        self.assertFalse((self.root / "waw_gauntlet").exists())

    def test_busy_links_and_rollback(self):
        with patch.object(updater, "game_running", return_value=True), self.assertRaises(RuntimeError):
            self.install()
        with updater.lock(self.root), self.assertRaises((RuntimeError, OSError)):
            self.install()
        target = self.root / "waw_gauntlet"
        target.symlink_to(self.root)
        with self.assertRaises(ValueError):
            self.install()
        target.unlink()
        target.mkdir()
        (target / "mod.ff").write_bytes(b"old")
        real = os.replace

        def fail(src, dst):
            if Path(dst) == self.root / build.IDENTITY:
                raise OSError("simulated")
            real(src, dst)

        with patch.object(os, "replace", fail), self.assertRaises(OSError):
            self.install()
        self.assertEqual((target / "mod.ff").read_bytes(), b"old")
        self.assertTrue(list(self.root.glob("rollback-*")))

    def test_windows_kit_and_runtime(self):
        runtime = self.root / "runtime/python.exe"
        runtime.parent.mkdir()
        runtime.write_bytes(b"embedded")
        hashes = {Path(n).name: hashlib.sha256(d).hexdigest() for n, d in self.files}
        identity = dict(version="1.2.3", build="1.2.3-abcdef1", sha256=hashes)
        source = [*self.files, (build.IDENTITY, json.dumps(identity)), ("runtime/python.exe", b"embedded")]
        source += [(n, 'VERSION = "1.2.3"' if n == "build.py" else "updated") for n in updater.KIT_FILES]
        self.publish(source, "WaW-Zombies-1.2.3-Kino-Windows-Kit.zip")
        release = updater.check(self.url, windows=True)
        linked = self.root / "gui.py"
        linked.hardlink_to(runtime)
        with self.assertRaises(ValueError):
            updater.install(release, self.root)
        linked.unlink()
        linked.write_text("original")
        updater.install(release, self.root)
        self.assertEqual((self.root / "ui/index.html").read_text(), "updated")
        self.assertEqual(runtime.read_bytes(), b"embedded")
        self.assertTrue(any(p.read_text() == "original" for p in self.root.glob("rollback-*/gui.py")))
        with self.assertRaises(ValueError):
            updater.install(release, self.root)

    def test_gui_installs_only_the_checked_release(self):
        (self.root / ".kino-private").touch()
        app = gui.Launcher(self.root, url=self.url)
        with self.assertRaises(ValueError):
            app.action("/api/update/install", {})
        self.assertTrue(app.updates()["available"])
        app.action("/api/update/install", {"url": "file:///ignored"})
        for _ in range(200):
            if not app.status()["job"]:
                break
            time.sleep(.01)
        self.assertTrue(app.status()["restart"])
        self.assertEqual(app.status()["version"], "1.2.3")

    def test_upgrade_real_linked_layout(self):
        fixture = fixtures.KinoAddon()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        appdata = self.root / "profile"
        mods = appdata / "mods"
        mods.mkdir(parents=True)
        base = build.install(fixture.kino, fixture.release, mods, fixture.root)
        old = (fixture.release / "mod.ff").read_bytes()
        with ZipFile(fixture.release / "waw_gauntlet.iwd") as original:
            iwd = packed([(n, original.read(n).replace(b"0.29.0", b"1.2.3")) for n in original.namelist()])
        self.publish([self.files[0], ("waw_gauntlet/waw_gauntlet.iwd", iwd)])
        updater.install(updater.check(self.url, windows=False), self.root, appdata=appdata, game=fixture.root)
        build.verify_lan(base, fixture.root, self.root)
        self.assertEqual((fixture.release / "mod.ff").read_bytes(), old)
        self.assertEqual((base / "kino/mod.ff").read_bytes(), b"new")
        build.verify(fixture.kino, build.KINO_HASHES)


class LauncherHTTP(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(gui.steam_sync, "default_mods", return_value=self.root / "steam/mods"))
        self.enterContext(patch.object(gui.steam_sync, "find_game", return_value=self.root / "steam/game"))
        self.app = gui.Launcher(self.root)
        self.server = self.enterContext(serving(gui.Server(self.app)))
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.headers = {"Content-Type": "application/json", "Origin": self.url,
                        "X-WaW-Token": self.server.token, "Sec-Fetch-Site": "same-origin"}

    def request(self, path, body=None, status=200, headers=None):
        connection = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            if headers is None:
                headers = {} if body is None else self.headers
            raw = json.dumps(body) if body is not None else None
            connection.request("GET" if body is None else "POST", path, raw, headers)
            response = connection.getresponse()
            self.assertEqual(response.status, status)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            data = response.read().decode()
            return data if path == "/" else json.loads(data)
        finally:
            connection.close()

    def test_http_boundaries(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        page = self.request("/")
        self.assertIn(self.server.token, page)
        self.assertNotIn("innerHTML", page)
        self.assertIn('type="password"', page)
        for key, value in (("Origin", "https://evil.invalid"), ("Host", "localhost"), ("Sec-Fetch-Site", "same-site"),
                           ("X-WaW-Token", "wrong"), ("Transfer-Encoding", "identity")):
            self.request("/api/stop", {}, 403, self.headers | {key: value})
        for missing in ("Origin", "X-WaW-Token"):
            self.request("/api/stop", {}, 403, {k: v for k, v in self.headers.items() if k != missing})
        self.request("/api/stop", {}, 403, self.headers | {f"X-{i}": "x" for i in range(41)})
        self.request("/api/stop", {"data": "a" * 4096}, 413)
        self.request("/", headers={"Host": "attacker.invalid"}, status=403)
        self.request("/api/status?invite=never", status=404)
        self.request("/api/solo", dict(mode="menu", map=play.KINO), 400)
        self.request("/api/host", dict(mode="enhanced", map=play.KINO), 400)
        self.request("/api/solo", dict(mode="roguelite", map=play.KINO, excluded=[play.KINO]), 400)

    def test_steam_preflight_is_read_only(self):
        with patch.object(coop, "detect_host_endpoints", return_value={}):
            info = self.request("/api/preflight")
            self.assertFalse(info["steam"]["ready"])
            self.assertFalse((self.root / "steam").exists())
            status = dict(ready=True, version=build.VERSION)
            with patch.object(gui.steam_sync, "inspect_steam", return_value=status):
                self.assertEqual(self.request("/api/preflight")["steam"], status)
        page = self.request("/")
        self.assertIn("Steam Online Friends", page)
        self.assertIn("+set fs_game mods/waw_gauntlet/kino +set bz_kino_installed 1 +set bz_kino_mounted 1", page)

    def test_steam_open_only_accepts_authenticated_empty_post(self):
        with patch.object(gui.webbrowser, "open", return_value=True) as launch, \
                patch.object(gui.steam_sync, "sync_steam") as write:
            path = "/api/steam/open"
            self.request(path, status=404)
            self.request(path, {}, 403, self.headers | {"X-WaW-Token": "bad"})
            self.request(path, {"url": "file:///ignored"}, 400)
            self.request(path + "?args=bad", {}, 400)
            self.request("/api/steam/apply", {}, 400)
            self.app.job = "solo"
            self.request(path, {}, 400)
            self.app.job = None
            launch.assert_not_called()
            self.assertTrue(self.request(path, {})["opened"])
            launch.assert_called_once_with("steam://rungameid/10090")
            launch.side_effect = OSError
            self.assertFalse(self.request(path, {})["opened"])
            write.assert_not_called()

    def test_preflight_launch_and_stop(self):
        with patch.object(coop, "detect_host_endpoints", return_value={}):
            info = self.request("/api/preflight")
        self.assertEqual(len(info["checks"]), 4)
        self.assertEqual(info["checks"][-1]["label"], "Offline")
        self.assertEqual(len(info["maps"]), 5)
        started = threading.Event()

        def launch(stack, argv, **options):
            started.set()
            options["control"].stop.wait(2)
            return 0

        with patch.object(gui, "check_game"), patch.object(play, "start_session", side_effect=launch) as run:
            self.request("/api/solo", dict(mode="roguelite", map=play.KINO, excluded=["nazi_zombie_factory"]))
            self.assertTrue(started.wait(2))
            self.assertEqual(run.call_args.kwargs["excluded"], ("excl_factory",))
            self.assertIn("roguelite", run.call_args.args[1])
            self.assertIn(play.KINO, run.call_args.args[1])
            self.assertEqual(self.request("/api/status")["job"], "solo")
            self.request("/api/stop", {})

    def test_invites_and_redaction(self):
        host = coop.Host(play.Start(play.KINO, "gauntlet"), 28960)
        self.enterContext(host.serve("127.0.0.1", 0))
        self.app.connected(host, "local test")
        self.app.job = "host"
        password = host.password
        with patch("sys.stdout", new_callable=StringIO) as out, patch("sys.stderr", new_callable=StringIO) as err:
            self.request("/api/invite/new", {})
            first = self.request("/api/invite/copy", {})["invite"]
            self.request("/api/invite/cancel", {})
            self.request("/api/invite/copy", {}, 400)
            self.request("/api/invite/new", {})
            token = self.request("/api/invite/copy", {})["invite"]
            self.assertNotEqual(token, first)
            self.assertEqual(self.request("/api/inspect", {"invite": token})["ip"], "127.0.0.1")
            guest = coop.Guest(token)
            self.assertEqual(password, guest.password)
            status = self.request("/api/status")
            self.assertEqual(status["guests"], 1)
            self.assertFalse(status["pending"])
            self.request("/api/invite/revoke", {})
            self.assertEqual(self.request("/api/status")["guests"], 0)
            self.assertIsNone(guest.poll())
            for value in (token, password, first):
                self.assertNotIn(value, str(status) + out.getvalue() + err.getvalue())

    def test_host_launch_uses_coordinator_without_console_sharing(self):
        game = self.root / "game"
        game.mkdir()
        (game / "CoDWaW.exe").touch()
        (self.root / ".kino-private").touch()
        started = threading.Event()
        serve = coop.Host.serve

        def running(*args):
            started.set()
            self.app.stop.wait(3)
            return 0

        with patch.object(gui, "check_game"), patch.object(play, "run", side_effect=running), \
                patch.object(play, "host_address", return_value=("127.0.0.1", "local test")), \
                patch.object(coop.Host, "serve", lambda host, ip, port: serve(host, ip, 0)), \
                patch.object(play, "detect_resolution", return_value="1280x720"), \
                patch.dict(os.environ, WAYLAND_DISPLAY=""), patch("sys.stdout", new_callable=StringIO) as out:
            self.request("/api/host", dict(mode="gauntlet", map=play.KINO))
            self.assertTrue(started.wait(2))
            token = self.request("/api/invite/copy", {})["invite"]
            self.assertEqual(self.request("/api/status")["host"], "127.0.0.1")
            self.assertNotIn(token, out.getvalue())
            self.request("/api/stop", {})
            for _ in range(100):
                if not self.app.status()["job"]:
                    break
                time.sleep(.01)
            self.assertIsNone(self.app.status()["job"])

    def test_join_keeps_invite_out_of_command(self):
        host = coop.Host(play.Start(play.KINO, "roguelite"), 28960)
        self.enterContext(host.serve("127.0.0.1", 0))
        token = host.issue_invite()
        with patch.object(gui, "check_game"), patch.object(play, "start_session", return_value=0) as run:
            self.request("/api/join", {"invite": token})
            for _ in range(100):
                if run.called:
                    break
                time.sleep(.01)
            self.assertIn("--coop-join", run.call_args.args[1])
            self.assertNotIn(token, str(run.call_args.args))
            self.assertEqual(run.call_args.kwargs["invite"], token)

    @unittest.skipUnless(shutil.which("chromium"), "Chromium required for the visual gate")
    def test_headless_layout(self):
        target = Path(os.environ.get("KINO_SCREENSHOTS", self.root))
        target.mkdir(exist_ok=True)
        checks = [dict(label=n, ok=True, fix="") for n in ("WaW 1.7", "Mod + Kino", "Steam runtime", "Tailscale")]
        self.app.preflight = lambda: dict(checks=checks, windows=False, maps=play.MAP_NAMES, version=build.VERSION,
                                          steam=dict(ready=True, version=build.VERSION))
        # Chrome's --window-size can resize only the PNG while JS still sees a
        # 500px minimum. Use its private pipe to assert the actual CSS viewport.
        command = ["sh", "-c", 'exec chromium --headless --remote-debugging-pipe 3<&0 4>&1 </dev/null >/dev/null "$@"',
                   "chrome", "--no-first-run", "--disable-background-networking", "--disable-gpu",
                   f"--user-data-dir={self.root / 'browser'}", "about:blank"]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            timer = threading.Timer(30, proc.kill)
            timer.start()
            try:
                self.render(proc, target)
            finally:
                timer.cancel()
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def render(self, proc, target):
        buffer = bytearray()
        session = {}
        sequence = 0
        errors = []

        def call(method, **params):
            nonlocal sequence
            sequence += 1
            packet = dict(id=sequence, method=method, params=params, **session)
            proc.stdin.write(json.dumps(packet).encode() + b"\0")
            proc.stdin.flush()
            while True:
                while 0 not in buffer:
                    chunk = proc.stdout.read1(65536)
                    if not chunk:
                        self.fail("Chromium exited or timed out")
                    buffer.extend(chunk)
                index = buffer.index(0)
                msg = json.loads(buffer[:index])
                del buffer[:index + 1]
                if msg.get("id") == sequence:
                    self.assertNotIn("error", msg)
                    return msg["result"]
                event, data = msg.get("method"), msg.get("params", {})
                if (event == "Runtime.exceptionThrown" or event == "Runtime.consoleAPICalled" and data["type"] == "error"
                        or event == "Log.entryAdded" and data["entry"]["level"] == "error"):
                    errors.append(event)

        tab = call("Target.createTarget", url="about:blank")
        session.update(call("Target.attachToTarget", targetId=tab["targetId"], flatten=True))
        call("Runtime.enable")
        call("Log.enable")
        call("Page.navigate", url=self.url)
        for _ in range(100):
            if call("Runtime.evaluate", expression="document.querySelector('#hostMap')?.length")["result"].get("value") == 5:
                break
            time.sleep(.03)
        else:
            self.fail("Preflight never rendered")
        for width, height in ((1280, 800), (460, 820)):
            call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
            for panel in ("solo", "coop", "setup"):
                probe = """
                document.querySelector('[data-panel="%s"]').click();
                $('mode').value='roguelite';
                $('mode').dispatchEvent(new Event('change'));
                [...document.querySelectorAll('button,label,nav,footer,section,select,input')].every(
                  e=>e.scrollWidth<=e.clientWidth+1 && e.getBoundingClientRect().right<=innerWidth+1)
                  && document.documentElement.scrollWidth<=innerWidth && document.documentElement.scrollHeight<=innerHeight
                  && innerWidth===%d && innerHeight===%d && !$('launch').disabled
                """ % (panel, width, height)
                result = call("Runtime.evaluate", expression=probe)
                shot = target / f"{panel}-{width}.png"
                shot.write_bytes(base64.b64decode(call("Page.captureScreenshot")["data"]))
                self.assertTrue(result["result"].get("value"), (panel, width))
                self.assertEqual(shot.read_bytes()[16:24], width.to_bytes(4, "big") + height.to_bytes(4, "big"))
        self.assertEqual(errors, [])
