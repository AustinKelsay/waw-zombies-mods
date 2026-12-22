#!/usr/bin/env python3
"""Local WaW Zombies launcher. Leave this process open across map switches."""
import argparse
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser

if __package__:
    from . import build, coop, play, run_history, steam_sync, updater
else:
    import build
    import coop
    import play
    import run_history
    import steam_sync
    import updater

HERE = Path(__file__).absolute().parent
PRIVATE_HOME = "test/pfx/drive_c/users/steamuser/AppData/Local/Activision/CoDWaW"
EXCLUDE = dict(zip(("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf",
                    "nazi_zombie_factory", play.KINO), play.EXCLUSIONS))


check_game = steam_sync.check_game


def host_info(text):
    ip, _ = coop.parse_invite(text).address
    label = coop.network(ip)
    if label == "shared address space":
        label = "Shared address · confirm Tailscale with host"
        try:
            output = subprocess.check_output(["tailscale", "status", "--json"], timeout=2, stderr=subprocess.DEVNULL)
            if any(ip in p.get("TailscaleIPs", []) for p in json.loads(output)["Peer"].values()):
                label = "Tailscale"
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
            pass
    return dict(ip=ip, network=label)


class Launcher:
    def __init__(self, root, game=None, url=updater.LATEST):
        self.root = root.absolute()
        self.game = game
        self.url = url
        self.windows = os.name == "nt"
        self.appdata = (Path(os.environ["LOCALAPPDATA"]) / "Activision/CoDWaW"
                        if self.windows else self.root / PRIVATE_HOME)
        self.guard = threading.RLock()
        self.stop = threading.Event()
        self.job = self.peer = self.selection = None
        self.message = "Standing by"
        self.restart = False
        self.version = build.VERSION
        if not self.windows and (self.root / build.IDENTITY).is_file():
            try:
                installed = build.read_identity(self.root / play.MOD)["version"]
                if updater.version(installed) > updater.version(build.VERSION):
                    self.version = installed
            except (ValueError, KeyError, OSError, TypeError):
                pass

    def game_path(self):
        game = self.game or (build.find_game() if self.windows else self.root / "game")
        if game and game.name.lower() == "codwaw.exe":
            game = game.parent
        if not game:
            raise FileNotFoundError
        return game

    def preflight(self):
        checks = []

        def add(label, ok, fix):
            checks.append(dict(label=label, ok=ok, fix="" if ok else fix))

        try:
            game = self.game_path()
            check_game(game)
        except (OSError, ValueError, play.BadZipFile):
            add("WaW 1.7", False, "Install English Steam WaW 1.7 and start it once.")
            game = None
        else:
            add("WaW 1.7", True, "")
        try:
            if not game:
                raise FileNotFoundError
            build.verify_lan(self.appdata / "mods" / play.MOD, game, self.root)
        except (OSError, ValueError, KeyError, TypeError, play.BadZipFile):
            add("Mod + Kino", False, "Install A-Grand’s map and run Setup Kino." if self.windows
                else "Verify the five-map build in your private profile.")
        else:
            add("Mod + Kino", True, "")
        if self.windows:
            add("Windows audio", True, "")
        else:
            cmd = play._proton_command(Path.home() / ".local/share/Steam")
            try:
                private = (self.root / ".kino-private").is_file() and updater.plain(self.root / "test/pfx")
            except (OSError, ValueError):
                private = False
            add("Steam runtime", private and len(cmd) > 2 and os.access(play._proton_bin(cmd), os.X_OK),
                "Use a private Kino profile." if not private else "Install Proton Experimental and Steam Linux Runtime.")
        network = next(iter(coop.detect_host_endpoints().values()), "Offline")
        add("Private LAN" if network == "private LAN" else network, network in ("Tailscale", "private LAN"),
            "Connect to Tailscale or home Wi-Fi for co-op.")
        release = self.root / play.MOD if (self.root / build.IDENTITY).is_file() else None
        steam = steam_sync.inspect_steam(game=game if self.windows else None, release=release)
        return dict(checks=checks, windows=self.windows, maps=play.MAP_NAMES, version=self.version, steam=steam)

    def progress(self, message):
        with self.guard:
            self.message = message

    def connected(self, peer, label=""):
        with self.guard:
            self.peer, self.label = peer, label

    def status(self):
        with self.guard:
            data = dict(job=self.job, message=self.message, restart=self.restart, version=self.version)
            peer = self.peer
            if isinstance(peer, coop.Host) and peer.server:
                with peer.lock:
                    guests = sum(time.monotonic() - t < 30 for t in peer.last_seen.values())
                    data.update(host=peer.address[0], network=self.label, guests=guests,
                                pending=bool(peer.pending and peer.pending.expires > time.time()))
                if peer.state.ready:
                    data["message"] = "Lobby ready · " + play.MAP_NAMES[peer.state.map]
            if isinstance(peer, coop.Guest):
                if peer.delay > 1:
                    data["message"] = "Reconnecting · any active match stays open"
                elif not peer.state:
                    data["message"] = "Waiting for host…"
                elif peer.state.ready and self.message != "Switching maps…":
                    data["message"] = "Lobby ready · select the host in Find Game → LAN"
            if self.stop.is_set() and self.job:
                data["message"] = "Stopping…"
            return data

    def history(self):
        game = self.game or steam_sync.find_game()
        folders = [steam_sync.default_mods()]
        if game:
            folders.append((game.parent if game.is_file() else game) / "mods")
        logs = [folder / play.MOD / suffix for folder in folders
                for suffix in ("console.log", "kino/console.log")]
        return run_history.read(self.root, logs)

    def updates(self):
        try:
            release = updater.check(self.url, windows=self.windows, current=self.version)
        except Exception:
            with self.guard:
                self.selection = None
            return dict(available=False, message="Couldn’t verify the release. Check your connection and retry.")
        selection_id = secrets.token_urlsafe(16)
        with self.guard:
            self.selection = (selection_id, release)
        return dict(id=selection_id, version=release.version, notes=release.notes, available=release.available,
                    message="Update available" if release.available else "Up to date")

    def invite(self, action):
        peer = self.peer
        if not isinstance(peer, coop.Host) or not peer.server:
            raise ValueError
        if action == "new":
            peer.issue_invite()
        elif action == "cancel":
            peer.invalidate()
        elif action == "revoke":
            peer.revoke_all()
        elif action == "copy":
            with peer.lock:
                if not peer.pending or peer.pending.expires <= time.time():
                    raise ValueError
                return dict(invite=peer.pending.encode())
        else:
            raise ValueError
        return {}

    def action(self, path, body):
        if path == "/api/inspect":
            return host_info(body["invite"])
        with self.guard:
            if self.restart:
                raise ValueError
            if path.startswith("/api/invite/"):
                return self.invite(path.removeprefix("/api/invite/"))
            if path == "/api/stop" and self.job in ("solo", "host", "join"):
                self.stop.set()
                return {}
            if self.job:
                raise ValueError
            if path == "/api/steam/open":
                if body:
                    raise ValueError
                try:
                    opened = webbrowser.open("steam://rungameid/10090")
                except (OSError, webbrowser.Error):
                    opened = False
                self.message = "Sent launch request to Steam" if opened else "Open World at War in Steam."
                return dict(opened=opened)
            job = path.removeprefix("/api/")
            argv = ["--root", str(self.root)]
            excluded, invite, release = (), None, None
            if job in ("solo", "host"):
                mode, name = body["mode"], body.get("map", "")
                if mode not in ("roguelite", "gauntlet") and not (job == "solo" and mode in ("menu", "enhanced")):
                    raise ValueError
                if (mode == "menu" and name != "") or (mode != "menu" and name not in play.MAPS):
                    raise ValueError
                maps = body.get("excluded", [])
                if not isinstance(maps, list) or name in maps or (maps and mode not in ("gauntlet", "roguelite")):
                    raise ValueError
                excluded = tuple(EXCLUDE[m] for m in maps)
                argv += ["--mode", mode]
                if name:
                    argv += ["--map", name]
                if job == "host":
                    argv.append("--coop-host")
            elif job == "join":
                invite = body["invite"]
                coop.parse_invite(invite)
                argv.append("--coop-join")
            elif job == "setup" and self.windows:
                argv.append("--setup")
            elif job == "update/install" and self.selection:
                selection_id, release = self.selection
                if body.get("id") != selection_id or not release.available:
                    raise ValueError
            else:
                raise ValueError
            self.stop.clear()
            self.job = job
            self.message = "Checking files…"
            threading.Thread(target=self.work, args=(job, argv, excluded, invite, release), daemon=False).start()
            return {}

    def work(self, job, argv, excluded, invite, release):
        result = "Session interrupted"
        try:
            if release:
                if not self.windows and not (self.root / ".kino-private").is_file():
                    raise ValueError
                updater.install(release, self.root, appdata=self.appdata,
                                game=self.game_path() if (self.appdata / "mods" / play.MOD).exists() else None,
                                progress=self.progress)
                with self.guard:
                    self.restart = True
                    self.version = release.version
                result = "Update installed. Close and reopen the launcher."
            else:
                game = self.game_path()
                check_game(game)
                if job == "setup" and updater.game_running():
                    raise RuntimeError
                with ExitStack() as stack:
                    code = play.start_session(stack, argv + ["--game", str(game)], control=self,
                                              excluded=excluded, invite=invite)
                if code:
                    raise RuntimeError
                result = "Kino setup complete" if job == "setup" else "Session ended"
        except updater.UpdateError as exc:
            result = str(exc)
        except (Exception, SystemExit):
            result = {"update/install": "Update failed. Close WaW and check the release and installation folders.",
                      "join": "Couldn’t join. Check your network and ask for a fresh invite.",
                      "setup": "Close WaW and check English game files, the map and the kit."}.get(
                          job, "Couldn’t launch. Close other sessions and check setup.")
        finally:
            with self.guard:
                self.message = "Stopped" if self.stop.is_set() else result
                self.job = self.peer = None


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass

    def reply(self, code, data, *, html=False):
        content = data if html else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'none'; img-src data:; connect-src 'self'; "
                         f"script-src 'nonce-{self.server.nonce}'; style-src 'nonce-{self.server.nonce}'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def send_error(self, code, *args):
        self.reply(code, {"error": "Request refused"})

    def allowed(self, post):
        host = f"127.0.0.1:{self.server.server_port}"
        headers = self.headers
        origin = headers.get_all("Origin", [])
        site = headers.get_all("Sec-Fetch-Site", [])
        if (len(headers) > 40 or headers.get_all("Host") != [host] or "Transfer-Encoding" in headers
                or (post or origin) and origin != ["http://" + host]
                or site and site != ["same-origin"] and not (not post and self.path == "/" and site == ["none"])):
            return False
        if post:
            tokens = headers.get_all("X-WaW-Token", [])
            return (len(tokens) == 1 and tokens[0].isascii() and
                    secrets.compare_digest(tokens[0], self.server.token))
        return "Content-Length" not in headers

    def do_GET(self):
        if not self.allowed(False):
            return self.send_error(403)
        app = self.server.app
        if self.path == "/":
            return self.reply(200, self.server.page, html=True)
        route = {"/api/history": app.history, "/api/status": app.status, "/api/preflight": app.preflight,
                 "/api/update/check": app.updates}.get(self.path)
        if not route:
            return self.send_error(404)
        try:
            response = route()
        except Exception:
            return self.send_error(503)
        self.reply(200, response)

    def do_POST(self):
        if not self.allowed(True):
            return self.send_error(403)
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[1-9][0-9]{0,3}", lengths[0]) or int(lengths[0]) > 4096:
            return self.send_error(413)
        if self.headers.get_all("Content-Type") != ["application/json"]:
            return self.send_error(415)
        try:
            raw = self.rfile.read(int(lengths[0]))
            body = json.loads(raw)
            if len(raw) != int(lengths[0]) or not isinstance(body, dict):
                raise ValueError
            if self.path == "/api/exit":
                with self.server.app.guard:
                    if self.server.app.job:
                        raise ValueError
                    self.server.app.restart = True
                self.reply(200, {})
                self.server.shutdown()
                return
            response = self.server.app.action(self.path, body)
        except (ValueError, KeyError, TypeError, RecursionError, AttributeError):
            return self.send_error(400)
        self.reply(200, response)


class Server(ThreadingHTTPServer):
    def __init__(self, app, port=0):
        self.app = app
        self.token = secrets.token_urlsafe(32)
        self.nonce = secrets.token_urlsafe(24)
        page = (HERE / "ui/index.html").read_text(encoding="utf-8")
        self.page = page.replace("@TOKEN@", self.token).replace("@NONCE@", self.nonce).encode()
        super().__init__(("127.0.0.1", port), Handler)

    def handle_error(self, request, client_address):
        pass  # Never echo request data or tracebacks.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE)
    parser.add_argument("--game", type=Path)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--release-url", default=updater.LATEST)
    argv = sys.argv[1:]
    if any("WAW1-" in arg or arg.startswith("--token") for arg in argv):
        parser.error("Paste private invites only in the launcher.")
    if len(argv) == 1 and Path(argv[0]).name.lower() == "codwaw.exe":
        argv.insert(0, "--game")
    args = parser.parse_args(argv)
    with Server(Launcher(args.root, args.game, args.release_url), args.port) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print("WaW Zombies", url, flush=True)
        # Capture the previous Steam run before a new match replaces console.log.
        threading.Thread(target=server.app.history, daemon=True).start()
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.app.stop.set()


if __name__ == "__main__":
    main()
