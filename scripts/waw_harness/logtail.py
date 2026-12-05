"""Incremental WaW ``console.log`` reader with unified telemetry parsing.

Retail CoDWaW.exe has no working ``println``; every structured line reaches ``console.log``
(``+set logfile 2``) as a ``dvar set <name> <value>`` change. ``LogTail`` reads only the
newly appended complete lines, parses three telemetry families into ``LogEvent`` objects,

- ``BZ_EVENT|<TYPE>|k=v;...``       (Base Zombies, ``maps\\_bz_log``)
- ``GAUNTLET_EVENT|<TYPE>|k=v;...`` (Zombie Gauntlet, ``maps\\_gauntlet_log``)
- ``BZT|<TYPE>|k=v;...``            (test-only agent, ``maps\\_bzt_agent``)

records the full ``dvar set`` history, and counts map loads. Every ``ChangeLevel`` /
``exitLevel`` round trip prints ``Loading fastfile '<map>_load'`` and then
``------ Server Initialization ------``; each marker starts a new map epoch, so callers
can ask for events "since this cursor" or "since the current map loaded" without being
fooled by an identical event from the previous Stage.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

# Fatal / script / asset-limit signatures that must NEVER appear in console.log.
# (Stock WaW emits benign "Error: Could not load xanim/material" messages during
# normal startup; those are intentionally excluded.)
FATAL_LOG_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("400-FX asset limit exceeded", re.compile(r"Exceeded limit of 400 'fx' assets", re.IGNORECASE)),
    ("Asset limit exceeded", re.compile(r"Exceeded limit of \d+ '[^']+' assets", re.IGNORECASE)),
    ("Script compile error", re.compile(r"script compile error", re.IGNORECASE)),
    ("Script runtime error", re.compile(r"script runtime error", re.IGNORECASE)),
    (
        "Missing server script",
        re.compile(r"Could not find script '(?!clientscripts/_zombie_mode')[^']+'", re.IGNORECASE),
    ),
    ("Unknown GSC function", re.compile(r"unknown function", re.IGNORECASE)),
    ("Sys_Error", re.compile(r"Sys_Error|Fatal error", re.IGNORECASE)),
    ("Fastfile load failure", re.compile(r"ERROR: Could not find zone 'mod'", re.IGNORECASE)),
    ("Map BSP load failure", re.compile(r"ERROR: Couldn't find the bsp for this map", re.IGNORECASE)),
    ("Party player minimum", re.compile(r"ERROR: There are not enough players to continue the game\.", re.IGNORECASE)),
    (
        "Missing weapon file",
        re.compile(r"WARNING:\s*Could not load weapon file\s+'weapons/sp/", re.IGNORECASE),
    ),
)

GAUNTLET_EVENT_RE = re.compile(r"GAUNTLET_EVENT\|([A-Z0-9_]+)\|(.*)")
EVENT_RE = re.compile(r"(?<![A-Za-z0-9_])(BZ_EVENT|GAUNTLET_EVENT|BZT)\|([A-Z0-9_]+)\|(.*)")
DVAR_SET_RE = re.compile(r"^\s*dvar set (\S+) ?(.*)$")
MAP_LOAD_RE = re.compile(r"Loading fastfile '([A-Za-z0-9_]+)_load'")
SERVER_INIT_MARKER = "------ Server Initialization ------"
FAMILIES = ("BZ_EVENT", "GAUNTLET_EVENT", "BZT")


def parse_fields(payload: str) -> dict[str, str]:
    """``k1=v1;k2=v2`` -> dict (first ``=`` splits; bare tokens map to "")."""
    fields: dict[str, str] = {}
    for part in payload.strip().split(";"):
        if not part:
            continue
        key, _, value = part.partition("=")
        fields[key.strip()] = value.strip()
    return fields


@dataclass(frozen=True)
class LogEvent:
    family: str
    event_type: str
    fields: dict[str, str]
    raw: str
    offset: int = 0  # character offset of the line in the tailed log
    epoch: int = 0  # map loads seen before this line
    map_name: str = ""

    def matches(self, family: str | None = None, event_type: str | None = None, **expected: str) -> bool:
        if family is not None and self.family != family:
            return False
        if event_type is not None and self.event_type != event_type:
            return False
        return all(self.fields.get(k) == str(v) for k, v in expected.items())


@dataclass(frozen=True)
class DvarChange:
    name: str
    value: str
    offset: int
    epoch: int


@dataclass(frozen=True)
class MapLoad:
    map_name: str
    offset: int
    epoch: int


def parse_event_line(line: str, offset: int = 0, epoch: int = 0, map_name: str = "") -> LogEvent | None:
    match = EVENT_RE.search(line)
    if not match:
        return None
    family, event_type, payload = match.group(1), match.group(2), match.group(3).strip()
    return LogEvent(
        family=family,
        event_type=event_type,
        fields=parse_fields(payload),
        raw=f"{family}|{event_type}|{payload}",
        offset=offset,
        epoch=epoch,
        map_name=map_name,
    )


def parse_events(text: str, families: Iterable[str] = FAMILIES) -> list[LogEvent]:
    """Stateless parse of a whole log (offsets/epochs included)."""
    tail = LogTail(None)
    tail.feed(text if text.endswith("\n") else text + "\n")
    wanted = set(families)
    return [e for e in tail.events if e.family in wanted]


def fatal_errors(text: str) -> list[str]:
    """``<label>: <line>`` for the first line matching each fatal pattern."""
    errors: list[str] = []
    lines = text.splitlines()
    for label, pattern in FATAL_LOG_PATTERNS:
        for line in lines:
            if pattern.search(line):
                errors.append(f"{label}: {line.strip()}")
                break
    return errors


def has_fatal(text: str) -> bool:
    return any(pattern.search(text) for _, pattern in FATAL_LOG_PATTERNS)


def preferred_console_log(appdata: Path, mod_name: str = "waw_gauntlet") -> Path | None:
    """The most recently modified non-empty console.log (mod folder, then main/)."""
    candidates = [appdata / "mods" / mod_name / "console.log", appdata / "main" / "console.log"]
    existing = [p for p in candidates if p.is_file() and p.stat().st_size > 0]
    if not existing:
        return None
    return max(existing, key=lambda p: p.stat().st_mtime)


@dataclass
class LogTail:
    """Incremental reader. ``source`` is a console.log path, an AppData dir, or None (``feed``)."""

    source: Path | None
    mod_name: str = "waw_gauntlet"
    text: str = ""
    events: list[LogEvent] = field(default_factory=list)
    dvars: list[DvarChange] = field(default_factory=list)
    map_loads: list[MapLoad] = field(default_factory=list)
    fatal: list[tuple[int, str]] = field(default_factory=list)  # (offset, "<label>: <line>")
    generation: int = 0
    _path: Path | None = None
    _byte_offset: int = 0
    _pending: bytes = b""
    _pending_map: str = ""

    # -- reading -----------------------------------------------------------------------

    def _resolve(self) -> Path | None:
        if self.source is None:
            return None
        src = Path(self.source)
        if src.is_dir():
            return preferred_console_log(src, self.mod_name)
        return src if src.is_file() else None

    def reset(self) -> None:
        """Forget everything (call before a fresh launch truncates the log)."""
        self.text = ""
        self.events = []
        self.dvars = []
        self.map_loads = []
        self.fatal = []
        self.generation += 1
        self._path = None
        self._byte_offset = 0
        self._pending = b""
        self._pending_map = ""

    def poll(self) -> int:
        """Read newly appended complete lines; returns the number of new characters."""
        path = self._resolve()
        if path is None:
            return 0
        try:
            size = path.stat().st_size
        except OSError:
            return 0
        if self._path is not None and (path != self._path or size < self._byte_offset):
            self.reset()
        if self._path is None:
            self._path = path
        if size == self._byte_offset:
            return 0
        try:
            with path.open("rb") as handle:
                handle.seek(self._byte_offset)
                chunk = handle.read(size - self._byte_offset)
        except OSError:
            return 0
        self._byte_offset += len(chunk)
        data = self._pending + chunk
        cut = data.rfind(b"\n") + 1
        self._pending = data[cut:]
        return self.feed(data[:cut].decode("latin1", errors="replace"))

    def feed(self, chunk: str) -> int:
        """Append complete lines (pure; used by ``poll`` and offline tests)."""
        if not chunk:
            return 0
        base = len(self.text)
        self.text += chunk
        pos = base
        for line in chunk.splitlines(keepends=True):
            stripped = line.rstrip("\r\n")
            map_match = MAP_LOAD_RE.search(stripped)
            if map_match:
                self._pending_map = map_match.group(1)
            elif SERVER_INIT_MARKER in stripped:
                self.map_loads.append(MapLoad(self._pending_map, pos, len(self.map_loads) + 1))
            dvar = DVAR_SET_RE.match(stripped)
            if dvar:
                self.dvars.append(DvarChange(dvar.group(1), dvar.group(2), pos, self.epoch))
            event = parse_event_line(stripped, pos, self.epoch, self.current_map)
            if event is not None:
                self.events.append(event)
            elif not dvar:
                for label, pattern in FATAL_LOG_PATTERNS:
                    if pattern.search(stripped):
                        self.fatal.append((pos, f"{label}: {stripped.strip()}"))
                        break
            pos += len(line)
        return len(chunk)

    # -- cursors & queries -------------------------------------------------------------

    @property
    def epoch(self) -> int:
        return len(self.map_loads)

    @property
    def current_map(self) -> str:
        return self.map_loads[-1].map_name if self.map_loads else ""

    def cursor(self) -> int:
        """Offset after everything read so far; later events are "fresh"."""
        return len(self.text)

    def map_cursor(self) -> int:
        """Offset of the latest map load (0 before the first)."""
        return self.map_loads[-1].offset if self.map_loads else 0

    def events_since(
        self,
        cursor: int = 0,
        family: str | None = None,
        event_type: str | None = None,
        **expected: str,
    ) -> list[LogEvent]:
        return [e for e in self.events if e.offset >= cursor and e.matches(family, event_type, **expected)]

    def first_since(self, cursor: int = 0, family: str | None = None, event_type: str | None = None, **expected: str) -> LogEvent | None:
        for event in self.events:
            if event.offset >= cursor and event.matches(family, event_type, **expected):
                return event
        return None

    def dvar_history(self, name: str, cursor: int = 0) -> list[str]:
        return [d.value for d in self.dvars if d.name == name and d.offset >= cursor]

    def dvar_snapshot(self) -> dict[str, str]:
        """Last logged value of every dvar seen so far."""
        snap: dict[str, str] = {}
        for change in self.dvars:
            snap[change.name] = change.value
        return snap

    def slice(self, start: int, end: int | None = None) -> str:
        return self.text[start:end]

    def fatal_errors(self, cursor: int = 0) -> list[str]:
        return fatal_errors(self.text[cursor:])

    def has_fatal(self, cursor: int = 0) -> bool:
        return any(offset >= cursor for offset, _ in self.fatal)

    def wait_until(
        self,
        predicate: Callable[["LogTail"], object],
        timeout_s: float,
        *,
        poll_s: float = 0.05,
        alive: Callable[[], bool] | None = None,
        clock: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
    ):
        """Poll until ``predicate(self)`` is truthy; returns its value, or None on timeout/fatal/exit."""
        import time

        clock = clock or time.monotonic
        sleep = sleep or time.sleep
        deadline = clock() + timeout_s
        while True:
            self.poll()
            value = predicate(self)
            if value:
                return value
            if self.fatal or (alive is not None and not alive()):
                self.poll()
                return predicate(self) or None
            if clock() >= deadline:
                return None
            sleep(poll_s)
