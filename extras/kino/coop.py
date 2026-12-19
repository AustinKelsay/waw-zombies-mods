"""Small, read-only LAN rendezvous. Only the host ever handles Run data."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
import hmac
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import re
import secrets
import socket
import threading
import time

KINO = "kinodertoten"
MAPS = (KINO, "nazi_zombie_factory", "nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf")
MODES = ("gauntlet", "roguelite", "enhanced")


def port(value):
    if not re.fullmatch("[0-9]{1,5}", str(value)) or not 1024 <= int(value) <= 65535:
        raise ValueError("Use a port from 1024 to 65535")
    return int(value)


def endpoint(address, default=28961):
    name, colon, number = address.partition(":")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", name):
        raise ValueError("Enter the host's IPv4 address or hostname, optionally followed by :port")
    number = port(number if colon else default)
    return str(ipaddress.IPv4Address(socket.gethostbyname(name))), number


def code(value):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        raise ValueError("Use letters, digits, - or _ for the pairing code")
    return value


@dataclass(frozen=True)
class State:
    map: str
    mode: str
    game_port: int
    epoch: int
    ready: bool

    def __post_init__(self):
        if (self.map not in MAPS or self.mode not in MODES or type(self.game_port) is not int
                or type(self.epoch) is not int or self.epoch < 1 or type(self.ready) is not bool):
            raise ValueError("Invalid session state")
        port(self.game_port)


def decode(raw):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("Duplicate state field")
        return dict(pairs)

    if len(raw) > 512:
        raise ValueError("Oversized session state")
    try:
        return State(**json.loads(raw.decode("ascii"), object_pairs_hook=unique))
    except TypeError as exc:
        raise ValueError("Unexpected session fields") from exc


class Host:
    def __init__(self, start, game_port, token=None):
        self.token = code(secrets.token_hex(5) if token is None else token)
        self.state = State(start.map, start.mode, game_port, 1, False)

    def advance(self, start):
        self.state = State(start.map, start.mode, self.state.game_port, self.state.epoch + 1, False)

    def observe(self, log):
        """Publish only the current boot, after the requested socket and lobby are live."""
        state = self.state
        if state.ready:
            return
        ports = re.findall(r"^Opening IP socket: [^:\n]+:(\d+)\r?$", log, re.M)
        if not ports or int(ports[-1]) != state.game_port:
            return
        # Creating a party briefly sets the flags, then resets the map
        # to mak. Only trust the last values after the lobby has settled.
        fields = dict(re.findall(r"^      dvar set (systemlinkpartyandhost|party_iamhost|ui_mapname) ([^\r\n]*)\r?$",
                                 log, re.M))
        if fields == dict(systemlinkpartyandhost="1", party_iamhost="1", ui_mapname=state.map):
            self.state = replace(state, ready=True)
            print("Host lobby ready. Wait for every player before starting.", flush=True)

    @contextmanager
    def serve(self, bind, coord_port):
        host = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 3

            def log_message(self, *args):
                pass

            def do_GET(self):
                expected = ("Bearer " + host.token).encode("ascii")
                auth = self.headers.get("Authorization", "").encode("latin1")
                if self.path != "/state" or not hmac.compare_digest(auth, expected):
                    self.send_error(403)
                    return
                body = json.dumps(asdict(host.state)).encode("ascii")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with ThreadingHTTPServer((bind, coord_port), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
            thread.start()
            try:
                print(f"Pairing code: {self.token}   Coordinator port: {server.server_port}", flush=True)
                yield server.server_port
            finally:
                server.shutdown()
                thread.join()


class Guest:
    def __init__(self, address, token, coord_port=28961):
        self.address = endpoint(address, coord_port)
        self.token = code(token)
        self.state = None
        self.last_seen = time.monotonic()

    def poll(self):
        # No proxies or redirects: the pairing code goes only to the entered host.
        conn = HTTPConnection(*self.address, timeout=3)
        try:
            conn.request("GET", "/state", headers={"Authorization": "Bearer " + self.token})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError("Host rejected the pairing code or session request")
            state = decode(response.read(513))
        except (OSError, HTTPException) as exc:
            if time.monotonic() - self.last_seen > 15:
                raise TimeoutError("Lost connection to the host") from exc
            return None
        finally:
            conn.close()
        old = self.state
        if old and state.epoch < old.epoch:
            raise ValueError("Host epoch moved backwards")
        if old and state.epoch == old.epoch and state not in (old, replace(old, ready=True)):
            raise ValueError("Host changed session without advancing epoch")
        self.last_seen = time.monotonic()
        self.state = state
        return state

    def wait_ready(self, timeout=180):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = self.poll()
            if state and state.ready:
                return state
            time.sleep(1)
        raise TimeoutError("Host lobby did not become ready")
