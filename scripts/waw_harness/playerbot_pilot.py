"""Headless reference input adapter. Only rendered frames and bounded requests cross the socket."""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import socketserver
import threading
import time
import tempfile
from pathlib import Path

from waw_harness.playerbot_recorder import RecordingError
from waw_harness.playerbot_view import ViewEvent
from waw_harness.playerbot_shop import SHOP_PRICES, validate_visual_labels

INTERFACE = "reference-socket-v1"
ROUTE_BRIEF = ("Fresh Solo > Mission Select > ENHANCED: NACHT. Record spawn balance. "
               "Use a bounded combat phase or ordinary optional visible repair. "
               "Earn +1000, buy HELP once, cross opening, approach far-wall Arsenal Station "
               "before Thompson, hold Use, observe panel for two seconds, stop. "
               "Use scenery/menu/HUD only; never use enemy positions or movement. "
               "At low starter ammo prefer the 200 Kar98k in spawn (100 refill); "
               "600 Carbine (300 refill) is the alternative. Reload with reserve. "
               "Use each exact visible prompt once, release, and check fresh balance and weapon/ammo. "
               "Earn net +1000 over the observed spawn HUD, after spending, then stop discretionary buys. "
               "Only after the visible HELP crossing, consider the fixed 950 Mystery Box if depleted "
               "or explicitly collecting a box example; otherwise record skip. "
               "Select an expendable active slot before spinning; never replace a usable wall gun "
               "if another slot is expendable. One spin, wait for distinct trade prompt, then a separate Use "
               "for a suitable offer (generic label: accept-any only for depleted slot). "
               "Decline or wait out an unrecognized offer, no reroll. Record actual before/after HUD, "
               "offer or unknown, retained/replaced gun or offhand. Use shop_use and shop_note "
               "to journal observed shopping frames; reload and switch are bounded taps.")
TOKEN_SECONDS = 20
MELEE_PERIOD_MS = 750
MELEE_TAP_MS = 80
MAX_HOLD_MS = 1500
MAX_LOOK_COUNTS = 64


def session_identity(session_id, root=None):
    """Read only the actual Codex session/turn identity, never conversation text."""
    if not isinstance(session_id, str) or not re.fullmatch(r"[0-9a-f-]{36}", session_id):
        raise RecordingError("Invalid Codex pilot session identity")
    root = Path(root or os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "sessions"
    paths = list(root.rglob(f"*{session_id}.jsonl"))
    if len(paths) != 1:
        raise RecordingError("Cannot verify pilot session metadata")
    meta = {}
    model = None
    with paths[0].open() as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue  # A concurrent append may not yet be complete.
            if event.get("type") == "session_meta":
                payload = event["payload"]
                meta = {"session_id": payload.get("id"), "provider": payload.get("model_provider")}
            elif event.get("type") == "turn_context":
                model = event["payload"].get("model")
    if meta.get("session_id") != session_id or meta.get("provider") != "openai" or not model:
        raise RecordingError("Incomplete pilot session metadata")
    return {**meta, "model": model}


def action_plan(action):
    """Validate one request and produce bounded, timestamp-relative game edges."""
    kind = action.get("kind")
    if kind == "combat" and set(action) == {"kind", "ms"} and type(action["ms"]) is int and 500 <= action["ms"] <= 15000:
        return []
    if kind == "stop_combat" and set(action) == {"kind"}:
        return []
    if kind == "maneuver" and set(action) == {"kind", "name"}:
        from waw_harness.playerbot_motion import maneuver_plan
        try:
            return maneuver_plan(action["name"])
        except (TypeError, ValueError):
            raise RecordingError("Unknown movement maneuver") from None
    if kind == "stop" and set(action) == {"kind"}:
        return []
    if kind in {"reload", "switch"} and set(action) == {"kind"}:
        key = "r" if kind == "reload" else "1"
        return [(0, "key_down", key), (80, "key_up", key)]
    if kind in {"shop_use", "shop_note"}:
        expected = {"kind", "view"} if kind == "shop_use" else {"kind", "view", "reason"}
        if set(action) != expected:
            raise RecordingError("Shopping action requires visible frame labels")
        try:
            view = validate_visual_labels(action["view"])
        except ValueError as exc:
            raise RecordingError(str(exc)) from exc
        if kind == "shop_note":
            if not isinstance(action["reason"], str) or not action["reason"].strip() or len(action["reason"]) > 300:
                raise RecordingError("Shopping note requires a bounded reason")
            return []
        prompt, balance = view.get("shop_prompt"), view.get("visible_score")
        if (prompt not in (*SHOP_PRICES, "box:trade") or type(balance) is not int
                or balance < SHOP_PRICES.get(prompt, 0)
                or not view.get("equipped") or any(type(view.get(key)) is not int for key in ("clip", "reserve"))):
            raise RecordingError("No exact affordable shop prompt and loadout")
        return [(0, "key_down", "f"), (80, "key_up", "f")]
    if kind in {"pause", "resume"} and set(action) == {"kind"}:
        return [(0, "key_down", "Escape"), (80, "key_up", "Escape")]
    if kind == "buy_then_forward" and set(action) == {"kind", "ms"}:
        ms = action["ms"]
        if type(ms) is int and 600 <= ms <= MAX_HOLD_MS:
            return [(0, "key_down", "f"), (80, "key_up", "f"),
                    (500, "key_down", "w"), (500+ms, "key_up", "w")]
    if kind == "look" and set(action) == {"kind", "dx", "dy"}:
        counts = [action["dx"], action["dy"]]
        if all(type(n) is int and abs(n) <= MAX_LOOK_COUNTS for n in counts) and any(counts):
            return [(0, "move_relative", counts)]
    if kind == "hold" and set(action) == {"kind", "key", "ms"}:
        key, ms = action["key"], action["ms"]
        if key in {"w", "a", "s", "d", "f", "space", "c", "Return", "Escape",
                   "Up", "Down", "Left", "Right"} and type(ms) is int and 60 <= ms <= MAX_HOLD_MS:
            if key in {"w", "a", "s", "d", "f"} or ms <= 200:
                return [(0, "key_down", key), (ms, "key_up", key)]
    if kind == "melee" and set(action) == {"kind", "taps"}:
        taps = action["taps"]
        if type(taps) is int and 1 <= taps <= 12:
            return [(i*MELEE_PERIOD_MS + offset, op, "v") for i in range(taps)
                    for offset, op in ((0, "key_down"), (MELEE_TAP_MS, "key_up"))]
    if kind == "click" and set(action) == {"kind", "x", "y"}:
        if all(type(action[n]) is int for n in ("x", "y")):
            return [(0, "button_down", 1), (80, "button_up", 1)]
    raise RecordingError("Unsupported or unbounded pilot action")


class PilotView:
    """Socket worker supplies requests; the existing recorder is the only dispatcher."""

    backend = INTERFACE
    focused = True

    def __init__(self, directory, frame_stream, model, size, *, guided=False):
        self.directory, self.frames = directory, frame_stream.frames
        self.model, self.size = model, size
        self.relative = False
        self.guided = guided
        self.combat_until = 0.0
        self.spawned = False
        # Private recorder-side watermark: a UI-changing edge consumes the
        # prior opening beacon. Never reuse it as authority for another click.
        self.menu_input_cursor = 0
        self.menu_input_generation = None
        self.paused = False
        self.probing = False
        self.lock = threading.Lock()
        self.tokens = {}
        self.decisions = []
        self.plan = []
        self.active = None
        self.last_seen = time.monotonic()
        self.connected = False
        self.session_id = None
        self.identity = None
        self.stopped = False
        self.temp = None

    def __enter__(self):
        self.temp = tempfile.TemporaryDirectory(prefix="waw-pilot-", dir="/tmp")
        self.path = str(Path(self.temp.name) / "pilot.sock")
        owner = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.request.settimeout(3)
                try:
                    data = json.loads(self.rfile.readline(8192))
                    result = owner.request(data)
                except (ValueError, OSError, RecordingError) as exc:
                    result = {"error": str(exc)}
                self.wfile.write(json.dumps(result).encode() + b"\n")

        self.server = socketserver.ThreadingUnixStreamServer(self.path, Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        print(f"Pilot endpoint: {self.path}", flush=True)
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, request):
        with self.lock:
            now = time.monotonic()
            if request.get("model") != self.model:
                raise RecordingError("Pilot model does not match requested model")
            session_id = request.get("session_id")
            if not isinstance(session_id, str) or not session_id:
                raise RecordingError("Pilot session identity missing")
            if self.session_id not in (None, session_id):
                raise RecordingError("Different pilot session attempted takeover")
            if self.identity is None:
                identity = session_identity(session_id)
                if identity["model"] != self.model:
                    raise RecordingError("Actual session model does not match requested model")
                self.identity = identity
            self.session_id = session_id
            command = request.get("command")
            if command == "frame":
                if not self.frames:
                    raise RecordingError("Frame not ready")
                frame = dict(self.frames[-1])
                if self.relative_ms(now)-frame["end_ms"] > 500:
                    raise RecordingError("Latest client frame is stale")
                token = secrets.token_hex(16)
                self.tokens = {token: (frame, now)}
                self.connected = True
                self.last_seen = now
                recent = [{k: d[k] for k in ("action", "status")} for d in self.decisions[-6:]]
                result = {"token": token, "index": frame["index"], "t_ms": frame["t_ms"],
                          "sha256": frame["sha256"], "recent": recent, "busy": bool(self.plan)}
            elif command == "action":
                action = request.get("action")
                token = request.get("token")
                receipt = self.tokens.pop(token, None)
                decision = {"action": action, "token": token, "frame": receipt[0]["index"] if receipt else None,
                            "sha256": receipt[0]["sha256"] if receipt else None,
                            "requested_ms": self.relative_ms(now), "status": "rejected"}
                self.decisions.append(decision)
                try:
                    if receipt is None or now-receipt[1] > TOKEN_SECONDS:
                        raise RecordingError("Stale or unknown frame token")
                    if self.plan or self.active is not None:
                        raise RecordingError("Previous action still running")
                    if not isinstance(action, dict):
                        raise RecordingError("Malformed pilot action")
                    plan = action_plan(action)
                    if self.guided and action["kind"] == "melee":
                        raise RecordingError("Guided melee belongs to the local combat controller")
                    if action["kind"] in {"combat", "stop_combat"}:
                        if not self.guided or not self.spawned or self.paused or not self.relative:
                            raise RecordingError("Combat requires a live calibrated gameplay phase")
                        self.combat_until = now + action["ms"]/1000 if action["kind"] == "combat" else 0
                        self.last_seen = now
                        decision.update(status="dispatched", first_seq=None, last_seq=None)
                        return {"accepted": True, "decision": len(self.decisions)-1}
                    # Every navigation, purchase, pause and stop request revokes combat
                    # before the sole owner sees any route edges.
                    self.combat_until = 0
                    if action["kind"] == "click":
                        if self.spawned or not (0 <= action["x"] < self.size[0] and 0 <= action["y"] < self.size[1]):
                            raise RecordingError("Menu click outside frontend client")
                    elif action["kind"] in {"melee", "look", "buy_then_forward", "shop_use", "shop_note",
                                             "switch", "reload", "maneuver"} and not self.spawned:
                        raise RecordingError("Gameplay action before spawn")
                    if action["kind"] in {"pause", "resume"}:
                        if not self.spawned or self.paused == (action["kind"] == "pause"):
                            raise RecordingError("Invalid pause/resume transition")
                        self.paused = action["kind"] == "pause"
                    elif self.paused and action["kind"] != "stop":
                        raise RecordingError("Resume before gameplay")
                    elif self.spawned and action["kind"] == "hold" and action["key"] == "Escape":
                        raise RecordingError("Use explicit pause/resume")
                    self.last_seen = now
                    decision.update(status="accepted", first_seq=None, last_seq=None)
                    self.active = decision
                    self.plan = [(now+offset/1000, op, control) for offset, op, control in plan]
                    if not plan:
                        self.stopped = action["kind"] == "stop"
                        decision["status"] = "dispatched"
                        self.active = None
                    return {"accepted": True, "decision": len(self.decisions)-1}
                except RecordingError as exc:
                    decision["reason"] = str(exc)
                    raise
            else:
                raise RecordingError("Unknown pilot request")
        # Copy only the selected immutable client PNG, never archive paths.
        result["png"] = base64.b64encode((self.directory / frame["path"]).read_bytes()).decode()
        return result

    def relative_ms(self, now):
        return round((now-self.started)*1000, 3)

    def poll(self):
        with self.lock:
            if self.stopped:
                return [ViewEvent("stop", None, 0)]
            now = time.monotonic()
            if now-self.last_seen > (TOKEN_SECONDS+5 if self.connected else 90):
                raise RecordingError("Pilot response deadline expired")
            if not self.plan or self.plan[0][0] > now:
                return []
            due, op, control = self.plan.pop(0)
            if now-due > .38:
                raise RecordingError("Pilot dispatch deadline missed")
            if self.active["first_seq"] is None:
                self.plan = [(at+now-due, op, control) for at, op, control in self.plan]
            point = None
            if op.startswith("button_"):
                point = (self.active["action"]["x"], self.active["action"]["y"])
            return [ViewEvent(op, control, 0, point)]

    def menu_frame_path(self):
        """The rendered frame explicitly selected by an active menu click."""
        with self.lock:
            if self.spawned or self.relative or not self.active or self.active["action"]["kind"] != "click":
                return None
            index = self.active["frame"]
            if index is None or not 0 <= index < len(self.frames):
                return None
            frame = self.frames[index]
            if frame["sha256"] != self.active["sha256"]:
                return None
            return self.directory / frame["path"]

    def confirm(self, sequence):
        with self.lock:
            self.active["first_seq"] = sequence if self.active["first_seq"] is None else self.active["first_seq"]
            self.active["last_seq"] = sequence
            if not self.plan:
                self.active["status"] = "dispatched"
                self.active = None

    def combat_active(self, now):
        with self.lock:
            return (self.guided and self.connected and self.spawned and self.relative
                    and not self.paused and not self.stopped and self.active is None
                    and now < self.combat_until and now-self.last_seen < TOKEN_SECONDS)

    def begin_probe(self, now):
        with self.lock:
            if self.paused or (self.plan and self.plan[0][0]-now <= .38):
                return False
            self.probing = True
            return True

    def end_probe(self):
        with self.lock:
            self.probing = False

    def check_held(self, keys, buttons):
        pass  # The sole owner dispatches every scheduled edge; no external key source.

    def show(self, pixels):
        pass

    def metadata(self):
        return {"model": self.model, "session_id": self.session_id, "identity": self.identity,
                "interface": INTERFACE, "route_brief": ROUTE_BRIEF,
                "decisions": self.decisions}
