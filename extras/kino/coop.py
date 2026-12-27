"""Authenticated private co-op rendezvous. Only the host ever handles Run data."""
import base64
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
import struct
import subprocess
import threading
import time

KINO = "kinodertoten"
MAPS = (KINO, "nazi_zombie_factory", "nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf")
MODES = ("gauntlet", "roguelite", "enhanced", "classic")


def port(value):
    if not re.fullmatch("[0-9]{1,5}", str(value)) or not 1024 <= int(value) <= 65535:
        raise ValueError("Use a port from 1024 to 65535")
    return int(value)


SHARED = ipaddress.IPv4Network("100.64.0.0/10")
LAN = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def network(address, *, tailscale=False):
    ip = ipaddress.IPv4Address(address)
    if ip in SHARED:
        return "Tailscale" if tailscale else "shared address space"
    if any(ip in subnet for subnet in LAN):
        return "private LAN"
    if ip.is_loopback:
        return "local test"
    raise ValueError("Use a Tailscale or private LAN IPv4 address for --bind.")


def _local_addresses():
    try:
        output = subprocess.check_output(["tailscale", "ip", "-4"], timeout=2, stderr=subprocess.DEVNULL)
        for address in output.decode("ascii", "ignore").split():
            yield address, True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        output = subprocess.check_output(["ip", "-j", "-4", "addr", "show", "up"],
                                         timeout=2, stderr=subprocess.DEVNULL)
        for adapter in json.loads(output):
            if adapter.get("operstate") != "DOWN":
                for entry in adapter["addr_info"]:
                    yield entry["local"], adapter.get("ifname", "").startswith(("tailscale", "utun"))
        return
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        pass
    # Windows resolves the local hostname to adapter IPs without iproute2.
    try:
        for address in socket.gethostbyname_ex(socket.gethostname())[2]:
            yield address, False
    except OSError:
        pass


def detect_host_endpoints():
    """Keep interface evidence with the address, including for an explicit bind."""
    priority = ("Tailscale", "private LAN", "shared address space")
    found = {}
    for address, confirmed in _local_addresses():
        try:
            label = network(address, tailscale=confirmed)
        except ValueError:
            continue
        if label in priority and found.get(address) != "Tailscale":
            found[address] = label
    return dict(sorted(found.items(), key=lambda item: priority.index(item[1])))


# WAW1 uses network byte order, fixed-width fields and distinct MAC domains.
# Each response authenticates the exact request as well as its own payload.
INVITE = struct.Struct("!4sHI16s32s")  # IPv4, port, expiry, session, secret
ENROLL = struct.Struct("!16s16s")      # session, client nonce
WELCOME = struct.Struct("!16s16s12s")  # guest ID, host nonce, masked password
POLL = struct.Struct("!16s16s16sQ")    # session, guest ID, nonce, Unix seconds
SKEW = 60
DEADLINE = 4


@dataclass(frozen=True, repr=False)
class Invite:
    address: tuple[str, int]
    expires: int
    session: bytes
    secret: bytes

    def encode(self):
        ip, number = self.address
        raw = INVITE.pack(socket.inet_aton(ip), number, self.expires, self.session, self.secret)
        return "WAW1-" + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def parse_invite(text):
    try:
        if not text.startswith("WAW1-") or len(text) > 100:
            raise ValueError
        ip, number, expires, session, secret = INVITE.unpack(base64.urlsafe_b64decode(text[5:] + "=="))
        address = socket.inet_ntoa(ip)
        network(address)
        invite = Invite((address, port(number)), expires, session, secret)
        if invite.encode() != text:
            raise ValueError
    except (ValueError, struct.error):
        raise ValueError("Paste the complete WAW1- invite from the host.") from None
    if expires <= time.time():
        raise ValueError("Invite expired. Ask for a fresh invite and check both PCs' clocks.")
    return invite


def mac(key, label, data):
    return hmac.digest(key, b"WAW1/" + label + b"\0" + data, "sha256")


def signed(key, label, data, request=b""):
    return data + mac(key, label, request + data)


def verified(key, label, packet, request=b""):
    data, tag = packet[:-32], packet[-32:]
    if not hmac.compare_digest(mac(key, label, request + data), tag):
        raise ValueError("Invalid co-op proof")
    return data


def mask_password(key, value):
    # One 12-byte password per independent enrollment key, authenticated by WELCOME.
    pad = mac(key, b"lobby", b"")
    return bytes(a ^ b for a, b in zip(value, pad))


@contextmanager
def deadline(sock):
    # An inactivity timeout alone permits indefinitely trickling headers.
    def expire():
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    timer = threading.Timer(DEADLINE, expire)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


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


class CoordinatorServer(ThreadingHTTPServer):
    request_queue_size = 8
    max_clients = 8

    def __init__(self, *args):
        self.clients = {}
        self.guard = threading.Lock()
        self.slots = threading.BoundedSemaphore(self.max_clients)
        super().__init__(*args)

    def admit(self, ip):
        # Only the accept thread admits clients. Bound both bursts and slow readers.
        now = time.monotonic()
        with self.guard:
            if len(self.clients) >= 256:
                self.clients = {k: v for k, v in self.clients.items() if now - v[0] < 5 or v[2]}
                if ip not in self.clients and len(self.clients) >= 256:
                    return False
            last, credit, active = self.clients.get(ip, (now, 20, 0))
            credit = min(20, credit + (now - last) * 5)
            if credit < 1 or active >= 3 or not self.slots.acquire(blocking=False):
                return False
            self.clients[ip] = (now, credit - 1, active + 1)
            return True

    def release(self, ip):
        with self.guard:
            last, credit, active = self.clients[ip]
            self.clients[ip] = (last, credit, active - 1)
            self.slots.release()

    def handle_error(self, request, client_address):
        # Peer disconnects and malformed requests should never dump a traceback.
        pass

    def process_request(self, request, client_address):
        if not self.admit(client_address[0]):
            try:
                request.settimeout(0.1)
                request.sendall(b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n")
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.release(client_address[0])
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.release(client_address[0])


SOCKET = re.compile(r"Opening IP socket: [^:]+:(\d+)")
LOBBY_FIELD = re.compile(r"      dvar set (systemlinkpartyandhost|party_iamhost|ui_mapname|"
                         r"gauntlet_enabled|gauntlet_roguelite|bz_enabled) (.*)")
DEPARTURE = re.compile(
    r"\s*(?:disconnect(?:ed)?\b|CL_Disconnect\b|Returning to (?:the )?main menu\b|"
    r"Opening menu main\b|Calling Party_StopParty\(\) on lobby|"
    r"dvar set (?:ui_mainmenu 1|ui_currentMenu main|ui_showOnlineOfflineButton 1)\b)", re.I)


class Host:
    def __init__(self, start, game_port):
        self.state = State(start.map, start.mode, game_port, 1, False)
        self.session = secrets.token_bytes(16)
        self.password = secrets.token_urlsafe(9)
        self.lock = threading.Lock()
        self.pending = None
        self.guests = {}
        self.last_seen = {}
        self.server = None
        self.reset_log()

    def issue_invite(self):
        with self.lock:
            self.pending = Invite(self.address, int(time.time()) + 300, self.session, secrets.token_bytes(32))
            return self.pending.encode()

    def invalidate(self):
        with self.lock:
            self.pending = None

    def revoke(self, guest_id):
        with self.lock:
            self.guests.pop(guest_id, None)
            self.last_seen.pop(guest_id, None)

    def revoke_all(self):
        with self.lock:
            self.guests.clear()
            self.last_seen.clear()
            self.pending = None

    def enroll(self, packet):
        with self.lock:
            invite = self.pending
            if not invite or time.time() >= invite.expires:
                raise ValueError
            request = verified(invite.secret, b"enroll", packet)
            session, _ = ENROLL.unpack(request)
            if session != self.session:
                raise ValueError
            guest_id, nonce = secrets.token_bytes(16), secrets.token_bytes(16)
            key = mac(invite.secret, b"guest", request + guest_id + nonce)
            reply = WELCOME.pack(guest_id, nonce, mask_password(key, self.password.encode()))
            self.guests[guest_id] = key, {}
            self.last_seen[guest_id] = time.monotonic()
            self.pending = None
            return signed(key, b"welcome", reply, request)

    def state_reply(self, packet):
        session, guest_id, nonce, stamp = POLL.unpack(packet[:-32])
        with self.lock:
            key, seen = self.guests[guest_id]
            request = verified(key, b"poll", packet)
            now = time.time()
            if session != self.session or abs(now - stamp) > SKEW or nonce in seen:
                raise ValueError
            for old in [n for n, expires in seen.items() if expires < now]:
                del seen[old]
            if len(seen) >= 1024:
                raise ValueError
            seen[nonce] = stamp + SKEW
            self.last_seen[guest_id] = time.monotonic()
            data = json.dumps(asdict(self.state)).encode("ascii")
            return signed(key, b"state", data, request)

    def game_stopped(self):
        # WaW can quit without clearing the party flags or logging a disconnect.
        if self.state.ready:
            self.state = replace(self.state, ready=False)
        self.bound_port = None
        self.fields = {}

    def reset_log(self):
        self.offset = 0
        self.game_stopped()
        self.gates = dict(gauntlet_enabled=self.state.mode in ("gauntlet", "roguelite"),
                          gauntlet_roguelite=self.state.mode == "roguelite",
                          bz_enabled=self.state.mode != "classic")

    def advance(self, start):
        self.state = State(start.map, start.mode, self.state.game_port, self.state.epoch + 1, False)
        self.reset_log()

    def observe_file(self, logfile):
        # Long Runs can produce large logs. Consume complete lines only.
        with logfile.open("rb") as stream:
            if stream.seek(0, 2) < self.offset:
                self.reset_log()
            stream.seek(self.offset)
            data = stream.read()
        complete = data.rfind(b"\n") + 1
        self.offset += complete
        self.observe(data[:complete].decode("latin1"))

    def observe(self, log):
        """Track the last socket and lobby values, including departures and re-entry."""
        for line in log.splitlines():
            if line == "quitting...":
                self.game_stopped()
            elif match := SOCKET.fullmatch(line):
                self.bound_port = int(match[1])
                self.fields.clear()
            elif match := LOBBY_FIELD.fullmatch(line):
                key, value = match.groups()
                if key in self.gates:
                    if value in ("0", "1"):
                        self.gates[key] = value == "1"
                else:
                    self.fields[key] = value
            elif DEPARTURE.match(line):
                self.fields.clear()
        state = self.state
        name = self.fields.get("ui_mapname")
        ready = (self.bound_port == state.game_port and self.fields.get("systemlinkpartyandhost") == "1"
                 and self.fields.get("party_iamhost") == "1" and name in MAPS
                 and (name == KINO) == (state.map == KINO))
        if ready:
            mode = "enhanced" if self.gates["bz_enabled"] else "classic"
            if self.gates["gauntlet_enabled"]:
                mode = "roguelite" if self.gates["gauntlet_roguelite"] else "gauntlet"
            self.state = replace(state, map=name, mode=mode, ready=True)
            if not state.ready:
                print("Host lobby ready. Wait for every player before starting.", flush=True)
        elif state.ready:
            self.state = replace(state, ready=False)

    def close(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        self.revoke_all()
        self.password = None

    @contextmanager
    def serve(self, bind, coord_port):
        network(bind)
        host = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 3

            def log_message(self, *args):
                pass

            def handle(self):
                with deadline(self.connection):
                    super().handle()

            def do_POST(self):
                try:
                    size, respond = {"/enroll": (ENROLL.size, host.enroll),
                                     "/state": (POLL.size, host.state_reply)}[self.path]
                    length = size + 32
                    if self.headers.get_all("Content-Length") != [str(length)] or "Transfer-Encoding" in self.headers:
                        raise ValueError
                    body = respond(self.rfile.read(length))
                except (KeyError, ValueError, struct.error):
                    self.send_error(403)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        try:
            server = CoordinatorServer((bind, coord_port), Handler)
        except OSError as exc:
            raise OSError(f"Cannot listen on {bind}:{coord_port}. Check --bind, close other hosts "
                          "or choose another --coord-port. Allow private TCP access.") from exc
        self.address = server.server_address
        thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
        thread.start()
        self.server = server
        try:
            yield server.server_port
        finally:
            self.close()
            thread.join()


def post(address, path, packet):
    # Numeric addresses only, no proxies, redirects or unbounded response bodies.
    conn = HTTPConnection(*address, timeout=3)
    try:
        conn.connect()
        with deadline(conn.sock):
            conn.request("POST", path, body=packet)
            response = conn.getresponse()
            if response.status in (429, 503):
                raise ConnectionError("Host busy")
            if response.status != 200:
                raise ValueError("Host rejected request. Ask for a new invite and check both clocks.")
            if response.length is None or response.length > 544 or response.chunked:
                raise ValueError("Invalid coordinator reply")
            return response.read()
    finally:
        conn.close()


class Guest:
    def __init__(self, text):
        invite = parse_invite(text)
        self.address, self.session = invite.address, invite.session
        request = ENROLL.pack(self.session, secrets.token_bytes(16))
        try:
            packet = post(self.address, "/enroll", signed(invite.secret, b"enroll", request))
        except (OSError, HTTPException) as exc:
            raise ConnectionError("Cannot reach host. Check Tailscale or LAN, allow the host TCP port "
                                  "through the firewall and ask for a fresh invite.") from exc
        if len(packet) != WELCOME.size + 32:
            raise ValueError("Invalid enrollment reply")
        guest_id, nonce, masked = WELCOME.unpack(packet[:-32])
        key = mac(invite.secret, b"guest", request + guest_id + nonce)
        verified(key, b"welcome", packet, request)
        self.guest_id, self.key = guest_id, key
        self.password = mask_password(key, masked).decode("ascii")
        if not re.fullmatch("[a-zA-Z0-9_-]{12}", self.password):
            raise ValueError("Invalid lobby password")
        self.state = None
        self.delay = 1

    def close(self):
        self.password = self.key = None

    def poll(self):
        request = POLL.pack(self.session, self.guest_id, secrets.token_bytes(16), int(time.time()))
        try:
            packet = post(self.address, "/state", signed(self.key, b"poll", request))
            state = decode(verified(self.key, b"state", packet, request))
            old = self.state
            # Lobby edits can change mode and stock map without reloading the package.
            if old and state.epoch < old.epoch:
                raise ValueError("Inconsistent epoch")
            if old and state.epoch == old.epoch:
                if state.game_port != old.game_port or (state.map == KINO) != (old.map == KINO):
                    raise ValueError("Package or port changed without a restart")
        except (OSError, HTTPException, ValueError, OverflowError):
            if self.delay == 1:
                print("No verified host update. Retrying automatically. Any active match stays open.", flush=True)
            self.delay = min(8, self.delay * 2)
            return None
        if self.delay > 1:
            print("Host contact restored.", flush=True)
        self.delay = 1
        self.state = state
        return state

    def wait_ready(self, timeout=180, *, stop=None):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            state = self.poll()
            if state and state.ready:
                return state
            delay = min(self.delay, max(0, end - time.monotonic()))
            if stop is None:
                time.sleep(delay)
            elif stop.wait(delay):
                raise InterruptedError("Stopped waiting for the host")
        raise TimeoutError("No verified lobby after 3 minutes. Check the host, firewall and both clocks.")
