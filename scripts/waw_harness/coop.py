"""Real System Link sessions with independent client logs and framebuffers."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import select
import subprocess
import time
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from waw_harness import bridge, capture, evidence, menu_rects, scenarios, session
from waw_harness.frontend import FRONTEND_DVARS, HANDOFF_KEYS, LOBBIES, MenuBeacon, parse_menu_beacons
from waw_harness.logtail import LogTail, parse_events

CONFIG_ENV = "WAW_COOP_CONFIG"
UNAVAILABLE = f"Second licensed LAN peer unavailable. Set {CONFIG_ENV} on the host."
DEFAULT_GAME_SLOT = Path.home() / "Games/waw-zombies-dev/menu-hc/gameslot.sh"


def assert_lobby_handoff(beacons: list[MenuBeacon], next_map: str, status: str) -> MenuBeacon:
    if not beacons or any(b.menu.startswith("main") for b in beacons) or beacons[-1].menu not in LOBBIES:
        raise scenarios.ScenarioFailure(f"Expected co-op lobby, saw {[b.menu for b in beacons]}")
    beacon = beacons[-1]
    expected = {"gauntlet_next_map": next_map, "gauntlet_lobby_status": status}
    if any(beacon.dvars.get(key) != value for key, value in expected.items()):
        raise scenarios.ScenarioFailure(f"Lobby handoff expected {expected}, saw {beacon.dvars}")
    return beacon


def assert_stage_entry(log: str, map_name: str, stage: int, run_id: str, start_round: int):
    for event in parse_events(log):
        if event.matches("GAUNTLET_EVENT", "STAGE_INIT", cycle=1, stage=stage,
                         map=map_name, run_id=run_id, start_round=start_round):
            return event
    raise scenarios.ScenarioFailure(f"No STAGE_INIT for C1 S{stage} on {map_name}, run {run_id}, R{start_round}")


def player_records(reply: bridge.BridgeReply) -> dict[str, dict[str, str]]:
    records = reply.probe_records()
    players = {record["player"]: record for record in records if "player" in record}
    if len(records) != 2 or len(players) != 2:
        raise scenarios.ScenarioFailure(f"Expected two distinct player probes, got {records}")
    return players


class PeerEndpoint(Protocol):
    tail: LogTail

    def open(self, dvars: tuple) -> None: ...
    def close(self) -> None: ...
    def poll(self) -> None: ...
    def click(self, x: float, y: float) -> None: ...
    def press(self, key: str, seconds: float = 0.08) -> None: ...
    def frame(self, path: Path) -> None: ...


class LocalEndpoint:
    """CoDWaW frontend boot and real input on one EngineSession display."""

    def __init__(self, engine: session.EngineSession, config: scenarios.RunnerConfig):
        self.engine = engine
        self.tail = engine.tail
        self.config = config
        self.input = None

    def open(self, dvars: tuple) -> None:
        self.engine.launch(
            "", (*bridge.BRIDGE_BOOT_DVARS, *FRONTEND_DVARS, *dvars),
            ready=lambda t: bool(parse_menu_beacons(t.text)),
            launch_cmd="", extra_args=bridge.launch_args(),
            before_launch=lambda: bridge.install_binds(
                self.engine.appdata, self.config.dist_test_dir / bridge.BINDS_CFG_NAME),
            expected_dist=self.config.test_artifacts,
        )
        self.input, self.window, self.bridge = scenarios._attach(self.engine, self.config)
        # The bridge must refresh/focus the current window just like other input.
        # _attach's default closure captures the original (frontend) XID.
        self.bridge.press_key = self.press

    def poll(self) -> None:
        self.tail.poll()
        if not self.engine.alive():
            raise scenarios.ScenarioFailure(f"{self.engine.role} CoDWaW exited")

    def click(self, x: float, y: float) -> None:
        self._refresh_window()
        self.input.focus(self.window)
        screen = menu_rects.virtual_to_screen(x, y, self.window.client_origin, self.window.client_size)
        self.input.click(*(round(value) for value in screen))

    def press(self, key: str, seconds: float = 0.08) -> None:
        self._refresh_window()
        self.input.focus(self.window)
        self.input.press(key, seconds)

    def frame(self, path: Path) -> None:
        self._refresh_window()
        region = (*self.window.client_origin, *self.window.client_size)
        capture.capture_frame(self.engine.display_name, path, label=path.stem, region=region)

    def connect_loopback(self, port: int, *, slash: bool = False) -> None:
        """Type the stock connect command on the private guest's enabled console.

        Only the explicitly configured local host is supported; this probe is
        not a substitute for verifying a System Link party join.
        """
        if not 1 <= port <= 65535:
            raise ValueError("Invalid loopback port")
        self._type_console(f"{'/' if slash else ''}connect 127.0.0.1:{port}")

    def console_cmdlist(self) -> None:
        self._type_console("cmdlist")

    def _type_console(self, command: str) -> None:
        self.press("grave")
        time.sleep(0.25)
        for char in command:
            if char == ":":
                with self.input.hold("Shift_L"):
                    self.press("semicolon", 0.025)
            else:
                self.press({" ": "space", ".": "period", "/": "slash"}.get(char, char), 0.025)
        self.press("Return")
        time.sleep(0.15)
        self.press("grave")

    def _refresh_window(self) -> None:
        # Selecting/dismissing a profile can recreate the Wine X11 window.
        if self.input is None:
            raise scenarios.ScenarioFailure(f"{self.engine.role} input is not attached")
        window = self.input.find_game_window()
        if window is None:
            raise scenarios.ScenarioFailure(f"{self.engine.role} CoDWaW window not found")
        self.window = window

    def close(self) -> None:
        try:
            if self.input is not None:
                self.input.close()
                self.input = None
        finally:
            try:
                if self.engine.owns_prefix:
                    bridge.remove_bridge_files(self.engine.appdata)
            finally:
                self.engine.close()


class RemotePeerSession:
    """JSON line RPC over a single SSH session to a licensed LAN peer adapter."""

    def __init__(self, ssh_host: str, command: str):
        self.ssh_host = ssh_host
        self.command = command
        self.tail = LogTail(None)
        self.proc = None
        self.pending = b""
        self.generation = None

    def _call(self, action: str, **args):
        proc = self.proc
        if proc is None:
            raise scenarios.ScenarioFailure("LAN peer session is closed")
        proc.stdin.write(json.dumps({"action": action, **args}).encode("ascii") + b"\n")
        proc.stdin.flush()
        deadline = time.monotonic() + (150 if action == "open" else 25)
        while b"\n" not in self.pending:
            remaining = max(0, deadline - time.monotonic())
            if not select.select([proc.stdout], [], [], remaining)[0]:
                raise scenarios.ScenarioFailure(f"LAN peer timed out during {action}")
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                raise scenarios.ScenarioFailure(f"LAN peer SSH session ended during {action}")
            self.pending += chunk
        line, self.pending = self.pending.split(b"\n", 1)
        reply = json.loads(line)
        if "error" in reply:
            raise scenarios.ScenarioFailure(f"LAN peer {action}: {reply['error']}")
        return reply["result"]

    def open(self, dvars: tuple) -> None:
        self.tail.reset()
        self.generation = None
        self.pending = b""
        self.proc = subprocess.Popen(
            ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
             "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2",
             "--", self.ssh_host, self.command],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )
        self._call("open", dvars=dvars)

    def poll(self) -> None:
        result = self._call("poll", generation=self.generation, cursor=self.tail.cursor())
        if self.generation != result["generation"]:
            self.tail.reset()
            self.generation = result["generation"]
        self.tail.feed(result["log"])

    def click(self, x: float, y: float) -> None:
        self._call("click", x=x, y=y)

    def press(self, key: str, seconds: float = 0.08) -> None:
        self._call("press", key=key, seconds=seconds)

    def frame(self, path: Path) -> None:
        data = base64.b64decode(self._call("frame"), validate=True)
        capture.decode_png(data)
        path.write_bytes(data)

    def close(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            try:
                proc.stdin.close()  # EOF tells the adapter to release input and close CoDWaW.
            except OSError:
                pass
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        finally:
            try:
                proc.stdout.close()
            except OSError:
                pass


def load_config() -> dict | None:
    path = os.environ.get(CONFIG_ENV)
    if not path:
        return None
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError(f"{CONFIG_ENV} must point to a JSON object")
    required = {
        "host_name", "guest_name", "host_port", "guest_port", "host_create",
        "guest_join", "setup", "start",
    }
    transport = document.get("transport", "ssh")
    if transport not in {"ssh", "local"}:
        raise ValueError(f"Unknown co-op transport: {transport}")
    required |= {"guest_prefix"} if transport == "local" else {"peer_command", "ssh_host"}
    if missing := required - document.keys():
        raise ValueError(f"Missing {CONFIG_ENV} fields: {', '.join(sorted(missing))}")
    names = (document["host_name"], document["guest_name"])
    if any(not isinstance(name, str) or not name.strip() for name in names):
        raise ValueError("Co-op profiles must have nonempty player names")
    if names[0] == names[1]:
        raise ValueError("Co-op profiles must have distinct player names")
    ports = []
    for role in ("host", "guest"):
        value = document[f"{role}_port"]
        if not isinstance(value, (int, str)) or isinstance(value, bool):
            raise ValueError(f"Invalid {role}_port: {value}")
        try:
            port = int(value)
        except ValueError:
            raise ValueError(f"Invalid {role}_port: {value}") from None
        if not 1 <= port <= 65535:
            raise ValueError(f"Invalid {role}_port: {value}")
        ports.append(port)
    if ports[0] == ports[1]:
        raise ValueError("Co-op endpoints must use distinct ports")
    return document


def validate_private_prefix(prefix: Path, steam_root: Path) -> Path:
    prefix = prefix.expanduser().resolve()
    protected = (session.DEFAULT_PLAYTEST_PREFIX.resolve(),
                 (steam_root / "steamapps/compatdata").resolve())
    appdata = session.appdata_for(prefix).resolve()
    if any(prefix == p or p in prefix.parents or appdata == p or p in appdata.parents for p in protected):
        raise ValueError(f"Local co-op cannot use a shared or Steam prefix: {prefix}")
    if prefix not in appdata.parents or not appdata.is_dir():
        raise ValueError(f"Local co-op prefix must contain private WaW AppData: {prefix}")
    return prefix


def local_game_launcher(config: dict) -> tuple[str, ...]:
    launcher = Path(config.get("game_slot", DEFAULT_GAME_SLOT)).expanduser().resolve()
    if not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise ValueError(f"Local co-op game slot launcher is not executable: {launcher}")
    return (str(launcher),)


def validate_local_prefixes(config: dict, host_prefix: Path, steam_root: Path) -> Path:
    """Reject shared/Steam destinations before either endpoint deploys a test build."""
    host = validate_private_prefix(host_prefix, steam_root)
    guest = validate_private_prefix(Path(config["guest_prefix"]), steam_root)
    if host == guest or host in guest.parents or guest in host.parents:
        raise ValueError("Local co-op requires two independent private prefix copies")
    local_game_launcher(config)
    return guest


def make_pair(config: scenarios.RunnerConfig, settings: dict):
    local = settings.get("transport") == "local"
    launcher = local_game_launcher(settings) if local else ()
    host = LocalEndpoint(session.EngineSession(
        prefix=config.prefix, proton=config.proton, steam_root=config.steam_root,
        steam_game=config.steam_game, game_launcher=launcher,
    ), config)
    if not local:
        return host, RemotePeerSession(settings["ssh_host"], settings["peer_command"])
    guest_prefix = validate_local_prefixes(settings, config.prefix, config.steam_root)
    guest_config = replace(config, prefix=guest_prefix)
    guest = LocalEndpoint(session.EngineSession(
        role="guest", prefix=guest_prefix, proton=config.proton, steam_root=config.steam_root,
        steam_game=config.steam_game, game_launcher=launcher,
    ), guest_config)
    return host, guest


class CoopSession:
    def __init__(self, host: LocalEndpoint, guest: PeerEndpoint | None, config: dict, bundles: dict):
        # The normal nightly scenarios always have two endpoints; the explicit
        # one-player party diagnostic may use just the host.
        self.endpoints = {"host": host}
        if guest is not None:
            self.endpoints["guest"] = guest
        self.host = host
        self.config = config
        self.bundles = bundles
        self.deadline = float("inf")

    def poll(self, predicate, timeout: float, what: str):
        deadline = min(self.deadline, time.monotonic() + timeout)
        while time.monotonic() < deadline:
            for role, endpoint in self.endpoints.items():
                endpoint.poll()
                if endpoint.tail.fatal:
                    raise scenarios.ScenarioFailure(f"{role}: {endpoint.tail.fatal[-1][1]}")
            if result := predicate():
                return result
            time.sleep(0.2)
        raise scenarios.ScenarioFailure(f"Timed out waiting for {what}")

    def cursors(self) -> dict[str, int]:
        for endpoint in self.endpoints.values():
            endpoint.poll()
        return {role: endpoint.tail.cursor() for role, endpoint in self.endpoints.items()}

    def _ui_actions(self, role: str, actions: list) -> None:
        endpoint = self.endpoints[role]
        for action in actions:
            if isinstance(action, dict) and set(action) == {"wait_s"}:
                seconds = float(action["wait_s"])
                if not 0 <= seconds <= 60:
                    raise ValueError("UI wait_s must be in [0, 60]")
                time.sleep(seconds)
            elif isinstance(action, str):
                endpoint.press(action)
            else:
                endpoint.click(*action)
            time.sleep(0.4)

    def create_host_lobby(self) -> None:
        self._ui_actions("host", self.config["host_create"])
        self.poll(lambda: self.beacons("host", 0)[-1:] and self.beacons("host", 0)[-1].menu in LOBBIES,
                  30, "host System Link lobby")

    def setup_lobby(self, mode: str, map_name: str) -> None:
        """Create, join and configure the session through stock clickable menus."""
        if "guest" not in self.endpoints:
            raise scenarios.ScenarioFailure("A two-player lobby requires a guest endpoint")
        self.create_host_lobby()
        setup = self.config["setup"][mode][map_name]
        if self.config.get("setup_before_join"):
            self._ui_actions("host", setup)
        self._ui_actions("guest", self.config["guest_join"])
        self.poll(lambda: self.beacons("guest", 0)[-1:] and self.beacons("guest", 0)[-1].menu in LOBBIES,
                  30, "guest System Link lobby")
        if not self.config.get("setup_before_join"):
            self._ui_actions("host", setup)

    def beacons(self, role: str, since: int) -> list[MenuBeacon]:
        return parse_menu_beacons(self.endpoints[role].tail.slice(since))

    def start(self) -> None:
        self.host.click(*self.config["start"])

    def wait_host(self, since: int, family: str, kind: str, timeout: float = 30, **fields):
        return self.poll(lambda: self.host.tail.first_since(since, family, kind, **fields), timeout, kind)

    def handoff(self, cursors: dict[str, int], next_map: str, status: str) -> None:
        def check():
            for role, cursor in cursors.items():
                beacons = self.beacons(role, cursor)
                if any(b.menu.startswith("main") for b in beacons):
                    raise scenarios.ScenarioFailure(f"{role} fell back to {beacons[-1].menu}")
                if not beacons:
                    return False
                if role == "host":
                    if not HANDOFF_KEYS <= beacons[-1].dvars.keys():
                        return False
                    beacon = assert_lobby_handoff(beacons, next_map, status)
                    expected_ui_map = next_map or "nazi_zombie_prototype"
                    if beacon.dvars["ui_mapname"] != expected_ui_map:
                        raise scenarios.ScenarioFailure(f"Host did not select {expected_ui_map}: {beacon.dvars}")
                    if beacon.dvars["party_playerCount"] != "2":
                        raise scenarios.ScenarioFailure(f"Host lobby lost a party member: {beacon.dvars}")
                else:
                    if beacons[-1].menu not in LOBBIES:
                        return False
            return True

        self.poll(check, 45, "both co-op lobby beacons and queued map")

    def send(self, command: str) -> bridge.BridgeReply:
        reply = self.host.bridge.send(command)
        if not reply.ok:
            raise scenarios.ScenarioFailure(reply.ack.raw)
        self.bundles["host"].meta.setdefault("bridge", []).append(
            {"command": command, "ack": reply.ack.raw, "probes": reply.probe_records()})
        return reply

    def players(self):
        players = player_records(self.send("probe players"))
        if set(players) != {self.config["host_name"], self.config["guest_name"]}:
            raise scenarios.ScenarioFailure(f"Unexpected System Link roster: {players}")
        return players

    def capture(self, label: str, role: str) -> Path:
        bundle = self.bundles[role]
        path = bundle.frame_path(label)
        t0 = time.monotonic()
        self.endpoints[role].frame(path)
        image = capture.read_png(path)
        bundle.add_frame(capture.Frame(
            label, path, hashlib.sha256(path.read_bytes()).hexdigest(), t0, time.monotonic(),
            datetime.now(timezone.utc).isoformat(), role,
        ))
        if capture.region_variance(image) < 5:
            raise scenarios.ScenarioFailure(f"{role} framebuffer is blank at {label}")
        return path

    def frames(self, label: str) -> None:
        for role in self.endpoints:
            self.capture(label, role)

    @contextmanager
    def match(self, dvars: tuple, *, variant: str = "matched", shared_dvars: tuple = ()):
        """Own both endpoints for one lobby lifetime, including every stage reload.

        ``dvars`` go to the host only; ``shared_dvars`` (e.g. ``developer 1`` for paired asset
        logs) go on both launch lines.
        """
        guest = self.endpoints.get("guest")
        if variant == "mismatched" and self.config.get("transport") == "local":
            raise scenarios.ScenarioFailure("Local matched-build mode cannot exercise the parity mismatch; use a separate SSH guest build")
        if variant == "mismatched" and isinstance(guest, RemotePeerSession):
            if not self.config.get("mismatch_command"):
                raise scenarios.ScenarioFailure("The parity mismatch case needs mismatch_command in WAW_COOP_CONFIG")
            self.endpoints["guest"] = RemotePeerSession(self.config["ssh_host"], self.config["mismatch_command"])
        try:
            with ExitStack() as stack:
                for role, endpoint in self.endpoints.items():
                    stack.callback(endpoint.close)
                    stack.callback(self._save, role, variant)
                    boot_dvars = (("net_port", str(self.config[f"{role}_port"])), *shared_dvars)
                    if self.config.get("transport") == "local":
                        boot_dvars = (*boot_dvars, ("name", self.config[f"{role}_name"]))
                    endpoint.open((*boot_dvars, *dvars) if role == "host" else boot_dvars)
                self.frames(f"{variant}_frontend")
                try:
                    yield
                except Exception:
                    for role in self.endpoints:
                        try:
                            self.capture(f"{variant}_failure", role)
                        except (OSError, ValueError, RuntimeError, scenarios.ScenarioFailure):
                            pass
                    raise
        finally:
            if guest is not None:
                self.endpoints["guest"] = guest

    def _save(self, role: str, variant: str) -> None:
        endpoint, bundle = self.endpoints[role], self.bundles[role]
        # Keep the last successful poll even if the peer disconnected on failure.
        try:
            endpoint.poll()
        except (OSError, RuntimeError, ValueError, scenarios.ScenarioFailure):
            pass
        bundle.write_text(f"{variant}.console.log", endpoint.tail.text)
        bundle.write_json(f"{variant}.dvars.json", {
            **endpoint.tail.dvar_snapshot(),
            "menu_beacons": [asdict(b) for b in parse_menu_beacons(endpoint.tail.text)],
        })


def run_scenario(loaded, config, settings: dict | None, *, pair_factory=None):
    spec = loaded.spec
    root = evidence.EvidenceBundle(spec.id, config.log_root)
    t0 = time.monotonic()
    if settings is None:
        root.blocked_reason = UNAVAILABLE
        root.meta["reason"] = UNAVAILABLE
        root.finalize()
        return scenarios.ScenarioOutcome(spec.id, False, time.monotonic() - t0, root.dir, [], UNAVAILABLE)
    bundles = {role: evidence.EvidenceBundle(role, root.ensure()) for role in ("host", "guest")}

    try:
        host, guest = pair_factory() if pair_factory else make_pair(config, settings)
        pair = CoopSession(host, guest, settings, bundles)
        prefix_cm = session.playtest_lease(config.prefix, "coop") if pair_factory is None else nullcontext()
        with prefix_cm:
            pair.deadline = time.monotonic() + spec.timeout_s
            loaded.run(pair)
            if time.monotonic() > pair.deadline:
                raise scenarios.ScenarioFailure(f"Exceeded {spec.timeout_s}s scenario budget")
    except Exception as exc:
        root.errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        for role, bundle in bundles.items():
            bundle.meta.update(role=role, scenario=spec.id)
            bundle.errors.extend(root.errors)
            bundle.finalize()
        root.meta["roles"] = {role: str(bundle.dir.relative_to(root.dir)) for role, bundle in bundles.items()}
        root.finalize()
    return scenarios.ScenarioOutcome(spec.id, root.passed, time.monotonic() - t0, root.dir, root.errors)


def player_probe(pair: CoopSession, name: str, kind: str) -> dict[str, str]:
    index = pair.players()[name]["index"]
    records = pair.send(f"p{index} probe {kind}").probe_records()
    if len(records) != 1:
        raise scenarios.ScenarioFailure(f"Expected one {kind} probe for {name}: {records}")
    return records[0]


def arrange(pair: CoopSession, name: str, command: str):
    index = pair.players()[name]["index"]
    return pair.send(f"p{index} {command}")


def wait_parity(pair: CoopSession, since: int, *, guest_matches: bool = True) -> None:
    host_name, guest_name = (pair.config[f"{role}_name"] for role in ("host", "guest"))
    host = pair.wait_host(since, "BZ_EVENT", "BUILD_PARITY_ACK", player=host_name, match="1")
    guest = pair.wait_host(since, "BZ_EVENT", "BUILD_PARITY_ACK", player=guest_name, match=int(guest_matches))
    if not guest_matches:
        pair.wait_host(since, "BZ_EVENT", "BUILD_PARITY_MISMATCH", player=guest_name, reason="different_build")
        if guest.fields.get("client_build") in {"", None, "invalid", "none", host.fields.get("host_build")}:
            raise scenarios.ScenarioFailure(f"Mismatch did not read back an older build: {guest.raw}")
    elif pair.host.tail.events_since(since, "BZ_EVENT", "BUILD_PARITY_MISMATCH"):
        raise scenarios.ScenarioFailure("Matching pair reported a parity mismatch")


def start_map(pair: CoopSession, map_name: str) -> dict[str, int]:
    cursors = pair.cursors()
    pair.start()
    pair.wait_host(cursors["host"], "BZT", "READY", timeout=120, map=map_name)
    # The host test agent may become ready before the guest finishes loading the
    # map. Wait for the real two-player roster instead of racing the remote spawn.
    def roster_ready():
        try:
            return pair.players()
        except scenarios.ScenarioFailure:
            return False
    pair.poll(roster_ready, 45, "both named System Link players")
    return cursors
