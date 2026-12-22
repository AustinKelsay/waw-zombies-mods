"""F11 ``.cfg`` command bridge to the test-only ``maps\\_bzt_agent`` (S1, #137).

Transport (verified 10/10 on plebdev-ultra, ~0.28 s round trip):

1. ``install_binds`` writes ``<AppData>/CoDWaW/main/bzt_binds.cfg`` (``bind F11 "exec
   bzt_next.cfg"``); the launch line adds ``+exec bzt_binds.cfg``. Both cfgs live in
   ``main/`` so the mod folder keeps only ``mod.ff`` + ``.iwd``.
2. ``Bridge.send`` writes ``main/bzt_next.cfg`` atomically::

       set bzt_cmd "teleport -245 -140 1 180"
       set bzt_seq 7
       set bzt_nonce "r1a2b7"

   then presses F11. An exec'd cfg runs every line in one frame (``wait N`` is a no-op),
   so the agent sees cmd, seq, and nonce change together.
3. The agent (polling every 0.05 s) acts only when the nonce changes **and** ``seq`` is
   above the last one it ran; it answers ``BZT|ACK|seq=<n>;nonce=<nonce>;...``. A nonce
   change with a stale seq answers ``BZT|DUP`` and does nothing (replay protection).

Script menus swallow F11 (``KEYCATCH_UI``), so close them (ESC) before sending. If the
ACK does not arrive, ``send`` re-presses F11 with the *same* file: a swallowed press is
retried, and a press that did land is harmless because the nonce no longer changes.
"""

from __future__ import annotations

import os
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from waw_harness.logtail import LogEvent, LogTail

BRIDGE_KEY = "F11"
TACTICAL_KEY = "F3"  # the rig profile has no +smoke key (Monkey Bombs, Molotovs)
BINDS_CFG_NAME = "bzt_binds.cfg"
NEXT_CFG_NAME = "bzt_next.cfg"
FRONTEND_DEFAULTS_CFG_NAME = "bzt_frontend_defaults.cfg"
# Dvars the agent reads; pre-registered on the launch line so their changes are logged.
BRIDGE_BOOT_DVARS: tuple[tuple[str, str], ...] = (
    ("bzt_agent", "1"),
    ("bzt_event", "boot"),
    ("bzt_cmd", "none"),
    ("bzt_seq", "0"),
    ("bzt_nonce", "boot"),
)
SAFE_CMD_RE = re.compile(r"^[A-Za-z0-9_ .,:\-+]{1,200}$")
NONCE_RE = re.compile(r"^[A-Za-z0-9]{1,32}$")
ARRANGE_VERBS = (
    "ping", "teleport", "face", "points", "health", "invuln", "give_weapon",
    "spawn_zombie_at", "freeze_ai", "set_round", "damage_from_zombie", "override_hit", "spawn_dog_at", "glide_dog_model", "trace",
    "roll_drops", "zombie_health", "round_health", "show_model", "face_companions", "stage_companion", "show_tracers", "menu_lab",
    "wallscan", "drop_bonus_points", "dog_round", "drop_powerup", "move_variant", "fill_powerup_cap",
    "force_elite", "pin_elite",
    "play_sound",
    "refill_ammo", "drain_reserve", "set_class",
    "hud_peak_reset", "hud_fill",
)
PROBE_KINDS = ("hud", "perks", "weapons", "melee_slot", "world", "players", "ai", "companions", "wall_use", "class", "wallbuys", "station_motion", "walls", "box", "box_draw", "powerups", "variant", "directive", "bounty", "perks_owned", "stock_jugg",
               "perk_row", "hud_census", "hud_now", "interactables")
COMBAT_COMMAND = "probe combat_sample"
# The only mutation the declared test-profile aid may send (#252 finish line). Its owner
# is refused everywhere else; the observer and the pilot never reach it.
AID_COMMAND = "invuln 1"
AID_OWNER = "aid"
TRACE_KINDS = ("weapon", "origin", "spine", "melee", "titan", "vend")
MAX_TRACE_TICKS = 80


class BridgeError(RuntimeError):
    pass


def binds_cfg_text(key: str = BRIDGE_KEY) -> str:
    return f'bind {key} "exec {NEXT_CFG_NAME}"\nbind {TACTICAL_KEY} "+smoke"\n'


def launch_args() -> tuple[str, ...]:
    """Extra launch arguments that load the bind (after the dvars, before ``+map``)."""
    return ("+exec", BINDS_CFG_NAME)


def command_action(cmd: str) -> str:
    """Remove the optional agent target prefix from a normalized command."""
    return cmd[3:] if cmd.startswith(("p0 ", "p1 ")) else cmd


def validate_command(cmd: str, *, owner: str = "observer") -> str:
    cmd = " ".join(cmd.split())
    if not SAFE_CMD_RE.match(cmd):
        raise BridgeError(f"Bridge command must be 1-200 safe ASCII chars (no quotes/semicolons): {cmd!r}")
    if owner == "combat":
        if cmd != COMBAT_COMMAND:
            raise BridgeError("Combat consumer accepts only the named Solo sample")
        return cmd
    if owner == AID_OWNER:
        if cmd != AID_COMMAND:
            raise BridgeError("Aid consumer accepts only the declared invulnerability command")
        return cmd
    if owner != "observer":
        raise BridgeError("Unknown bridge consumer")
    action = command_action(cmd)
    verb = action.split(" ", 1)[0].lower()
    if verb == "probe":
        parts = action.split()
        if len(parts) != 2 or parts[1].lower() not in PROBE_KINDS:
            raise BridgeError(f"probe takes one of {', '.join(PROBE_KINDS)}: {cmd!r}")
    elif verb == "trace":
        parts = action.split()
        if len(parts) != 3 or parts[1].lower() not in TRACE_KINDS or not parts[2].isdigit() or not 1 <= int(parts[2]) <= MAX_TRACE_TICKS:
            raise BridgeError(f"trace takes one of {', '.join(TRACE_KINDS)} and 1-{MAX_TRACE_TICKS} ticks: {cmd!r}")
    elif verb not in ARRANGE_VERBS:
        raise BridgeError(f"Unknown bridge verb {verb!r}; closed vocabulary: {', '.join(ARRANGE_VERBS + ('probe',))}")
    return cmd


def format_next_cfg(cmd: str, seq: int, nonce: str, *, owner: str = "observer") -> str:
    cmd = validate_command(cmd, owner=owner)
    if seq < 1:
        raise BridgeError("seq must be >= 1")
    if not NONCE_RE.match(nonce):
        raise BridgeError(f"nonce must be 1-32 alphanumerics: {nonce!r}")
    return f'set bzt_cmd "{cmd}"\nset bzt_seq {seq}\nset bzt_nonce "{nonce}"\n'


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    tmp.write_bytes(text.encode("ascii"))
    os.replace(tmp, path)


def install_binds(appdata: Path, binds_src: Path | None = None, *, frontend_defaults: str | None = None) -> Path:
    """Write ``main/bzt_binds.cfg`` (from the test build's copy when given) and drop stale commands."""
    main_dir = Path(appdata) / "main"
    text = binds_src.read_text(encoding="ascii") if binds_src is not None and binds_src.is_file() else binds_cfg_text()
    dest = main_dir / BINDS_CFG_NAME
    _atomic_write(dest, text)
    (main_dir / NEXT_CFG_NAME).unlink(missing_ok=True)
    setup = main_dir / FRONTEND_DEFAULTS_CFG_NAME
    if frontend_defaults is None:
        setup.unlink(missing_ok=True)
    else:
        _atomic_write(setup, frontend_defaults)
    return dest


def remove_bridge_files(appdata: Path) -> None:
    for name in (BINDS_CFG_NAME, NEXT_CFG_NAME, FRONTEND_DEFAULTS_CFG_NAME):
        (Path(appdata) / "main" / name).unlink(missing_ok=True)


@dataclass
class BridgeReply:
    seq: int
    cmd: str
    nonce: str
    ack: LogEvent
    events: list[LogEvent]  # every BZT event for this seq (PROBE lines, then ACK)
    latency_s: float
    presses: int

    @property
    def ok(self) -> bool:
        return self.ack.fields.get("ok") == "1"

    @property
    def probes(self) -> list[LogEvent]:
        return [e for e in self.events if e.event_type == "PROBE"]

    def probe_fields(self) -> dict[str, str]:
        merged: dict[str, str] = {}
        for event in self.probes:
            merged.update(event.fields)
        return merged

    def probe_records(self) -> list[dict[str, str]]:
        return [dict(event.fields) for event in self.probes]


@dataclass
class Bridge:
    """Sends one Arrange/Probe command per F11 press and waits for its ACK."""

    appdata: Path
    tail: LogTail
    press_key: Callable[[str], None]
    run_tag: str = field(default_factory=lambda: "r" + secrets.token_hex(3))
    ack_timeout_s: float = 4.0
    max_presses: int = 3
    seq: int = 0
    acked: set[int] = field(default_factory=set)
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    audit: object | None = None  # restricted frontend attempts only

    @property
    def cfg_path(self) -> Path:
        return Path(self.appdata) / "main" / NEXT_CFG_NAME

    def next_nonce(self, seq: int) -> str:
        return f"{self.run_tag}n{seq}"

    def find_ack(self, seq: int, nonce: str, cursor: int) -> LogEvent | None:
        for event in self.tail.events_since(cursor, family="BZT", event_type="ACK"):
            if event.fields.get("seq") == str(seq) and event.fields.get("nonce") == nonce:
                return event
        return None

    def send(self, cmd: str, *, timeout_s: float | None = None,
             max_presses: int | None = None, press_key: Callable[[str], None] | None = None,
             on_poll: Callable[[], None] | None = None, owner: str = "observer") -> BridgeReply:
        cmd = self.audit.check_command(cmd, owner=owner) if self.audit else validate_command(cmd, owner=owner)
        self.seq += 1
        seq, nonce = self.seq, self.next_nonce(self.seq)
        self.tail.poll()
        if on_poll is not None:
            on_poll()
        cursor = self.tail.cursor()
        _atomic_write(self.cfg_path, format_next_cfg(cmd, seq, nonce, owner=owner))
        per_press = self.ack_timeout_s if timeout_s is None else timeout_s
        t0 = self.clock()
        presses = 0
        ack: LogEvent | None = None
        while ack is None and presses < (self.max_presses if max_presses is None else max_presses):
            if self.audit:
                self.audit.record("bridge_dispatch", cmd=cmd, seq=seq, nonce=nonce, press=presses + 1, owner=owner)
            (press_key or self.press_key)(BRIDGE_KEY)
            presses += 1
            deadline = self.clock() + per_press
            while True:
                self.tail.poll()
                if on_poll is not None:
                    on_poll()
                ack = self.find_ack(seq, nonce, cursor)
                if ack is not None or self.clock() >= deadline:
                    break
                if self.tail.fatal:
                    raise BridgeError(f"Engine error while waiting for seq={seq}: {self.tail.fatal[-1][1]}")
                self.sleep(0.005 if owner == "combat" else 0.02)
        if ack is None:
            if self.audit:
                self.audit.missing("bridge", "missing ACK", cmd=cmd, seq=seq)
            raise BridgeError(f"No BZT|ACK for seq={seq} cmd={cmd!r} after {presses} F11 presses (menu open?)")
        if seq in self.acked:
            raise BridgeError(f"Duplicate ACK for seq={seq}")
        self.acked.add(seq)
        events = [
            e for e in self.tail.events_since(cursor, family="BZT")
            if e.fields.get("seq") == str(seq) and e.offset <= ack.offset
        ]
        if self.audit:
            self.audit.record("bridge_reply", cmd=cmd, seq=seq, ack=ack.raw, owner=owner,
                              events=[event.raw for event in events], presses=presses)
        return BridgeReply(seq, cmd, nonce, ack, events, self.clock() - t0, presses)

    def replay_stale(self, seq: int) -> str:
        """Write a cfg reusing an old ``seq`` under a fresh nonce (the agent must answer DUP)."""
        if self.audit:
            self.audit.reject("bridge", seq, "stale command replay is prohibited")
        nonce = f"{self.run_tag}d{seq}x{secrets.token_hex(2)}"
        _atomic_write(self.cfg_path, format_next_cfg("ping", seq, nonce))
        return nonce
