#!/usr/bin/env python3
"""Stream WaW console logs and summarize FX_ELEM_LIMIT warning bursts.

Nearby markers show log proximity only. This report cannot identify which
effect filled the engine pool or prove that an adjacent event caused it.
"""

from __future__ import annotations

import argparse
import io
import re
import sys
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Callable, Iterable, Iterator, TextIO

FX_LIMIT_RE = re.compile(
    r"(?:\b|(?<=\^[0-9]))FX_ELEM_LIMIT\s*\(\s*(\d{1,9})\s*\)\s*exceeded\s*-\s*not spawning fx elem", re.I,
)
MAP_LOAD_RE = re.compile(r"Loading fastfile\s+'([A-Za-z0-9_]+)_load'", re.I)
EVENT_RE = re.compile(r"(?<![A-Za-z0-9_])(BZ_EVENT|GAUNTLET_EVENT|BZT)\|([A-Z][A-Z0-9_]{0,47})\|")
ROUND_RE = re.compile(r"round=([1-9][0-9]{0,4})(?=;|\s*$)")
PUDDLE_RE = re.compile(r";floor_flash=([01]);glow=([01])\s*$")
SHUTDOWN_RE = re.compile(r"^\s*(?:-+\s*server\s+shutdown|sv_shutdown\b|exiting level\b)", re.I)
RECOGNIZED_LOG_RE = re.compile(
    r"^(?:console(?:_mod_\d+|_mp|_sp)?|(?:main|mod)\.console|(?:host|guest|client)(?:[-_.]console)?)\.log$",
    re.I,
)
MAX_ZIP_MEMBERS = 1000
MAX_ZIP_MEMBER_BYTES = 512 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 1024 * 1024 * 1024
MAX_ZIP_RATIO = 200
MAX_LINE_BYTES = 1024 * 1024
MAX_MARKERS_PER_BURST = 5
MAX_CONTEXT_LINES = 10_000


@dataclass(frozen=True)
class BurstSummary:
    map_name: str
    epoch: int
    first_line: int
    last_line: int
    warning_lines: int
    pool_limits: tuple[int, ...]
    markers: tuple[str, ...]
    opening_round: int | None


@dataclass(frozen=True)
class ScanSummary:
    warning_lines: int
    burst_count: int
    map_counts: dict[str, int]
    maps_seen: tuple[str, ...]
    puddles: int
    measured_puddles: int
    floor_flashes: int
    glows: int


@dataclass
class _ActiveBurst:
    map_name: str
    epoch: int
    first_line: int
    last_line: int
    opening_round: int | None
    warning_lines: int = 0
    pool_limits: set[int] = field(default_factory=set)
    markers: dict[str, tuple[int, int]] = field(default_factory=dict)

    def consider(self, marker: str, line: int, distance: int) -> None:
        # Retain the nearest distinct event types, in log order for ties.
        rank = (distance, line)
        if marker in self.markers and self.markers[marker] <= rank:
            return
        self.markers[marker] = rank
        if len(self.markers) > MAX_MARKERS_PER_BURST:
            del self.markers[max(self.markers, key=self.markers.__getitem__)]

    def summary(self) -> BurstSummary:
        markers = sorted(self.markers, key=lambda name: self.markers[name][1])
        return BurstSummary(self.map_name, self.epoch, self.first_line, self.last_line,
                            self.warning_lines, tuple(sorted(self.pool_limits)), tuple(markers), self.opening_round)


def _map_name(raw: str) -> str:
    """Permit known stock maps only; unknown map identifiers are hidden."""
    allowed = {"nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory"}
    return raw.lower() if raw.lower() in allowed else "unknown-map"


def scan_lines(
    lines: Iterable[str], *, burst_gap_lines: int = 10, context_lines: int = 200,
    on_burst: Callable[[BurstSummary], None] | None = None,
) -> tuple[ScanSummary, tuple[BurstSummary, ...]]:
    """Analyze an iterable once, retaining only bounded marker and burst state."""
    if burst_gap_lines < 0 or context_lines < 0 or context_lines > MAX_CONTEXT_LINES:
        raise ValueError(f"line windows must be non-negative and context_lines at most {MAX_CONTEXT_LINES}")

    current_map = "unknown-map"
    current_round: int | None = None
    puddles = measured_puddles = floor_flashes = glows = 0
    epoch = 0
    maps_seen: set[str] = set()
    map_counts: Counter[str] = Counter()
    warning_lines = 0
    burst_count = 0
    active: _ActiveBurst | None = None
    # Five latest distinct types suffice. Every older candidate already has
    # five closer types preceding the next warning, even in dense logs.
    recent_events: dict[str, int] = {}
    summaries: list[BurstSummary] | None = [] if on_burst is None else None

    def emit() -> None:
        nonlocal active, burst_count
        if active is None:
            return
        summary = active.summary()
        burst_count += 1
        if on_burst is not None:
            on_burst(summary)
        else:
            assert summaries is not None
            summaries.append(summary)
        active = None

    for number, line in enumerate(lines, 1):
        map_match = MAP_LOAD_RE.search(line)
        if map_match or SHUTDOWN_RE.search(line):
            emit()
            epoch += 1
            recent_events.clear()
            current_round = None
            current_map = _map_name(map_match.group(1)) if map_match else "unknown-map"
            if map_match:
                maps_seen.add(current_map)

        hit = FX_LIMIT_RE.search(line)
        if hit and active is not None and number - active.last_line - 1 > burst_gap_lines:
            emit()
        event = EVENT_RE.search(line)
        if event:
            marker = " ".join(event.groups())
            if event[1] in ("BZ_EVENT", "GAUNTLET_EVENT") and event[2] == "ROUND_START":
                # Only trust the leading field. Never print the rest of a
                # server message or infer a guest's round from the host.
                number_field = ROUND_RE.match(line, event.end())
                current_round = int(number_field[1]) if number_field else None
            if marker == "BZ_EVENT ELEM_ACID_PUDDLE":
                puddles += 1
                request = PUDDLE_RE.search(line, event.end())
                if request:
                    measured_puddles += 1
                    floor_flashes += int(request[1])
                    glows += int(request[2])
            recent_events.pop(marker, None)
            recent_events[marker] = number
            if len(recent_events) > MAX_MARKERS_PER_BURST:
                del recent_events[next(iter(recent_events))]
            if active is not None and number - active.last_line <= context_lines:
                active.consider(marker, number, number - active.last_line)

        if hit:
            warning_lines += 1
            map_counts[current_map] += 1
            if active is None:
                active = _ActiveBurst(current_map, epoch, number, number, current_round)
            active.last_line = number
            active.warning_lines += 1
            if len(active.pool_limits) < 8:
                active.pool_limits.add(int(hit.group(1)))
            for marker, event_line in recent_events.items():
                if number - event_line <= context_lines:
                    active.consider(marker, event_line, number - event_line)

    emit()
    summary = ScanSummary(warning_lines, burst_count, dict(sorted(map_counts.items())), tuple(sorted(maps_seen)),
                          puddles, measured_puddles, floor_flashes, glows)
    return summary, tuple(summaries or ())


def analyze(text: str, *, burst_gap_lines: int = 10, context_lines: int = 200) -> tuple[ScanSummary, tuple[BurstSummary, ...]]:
    """Convenience wrapper used by offline tests; CLI reads streams directly."""
    return scan_lines(text.splitlines(), burst_gap_lines=burst_gap_lines, context_lines=context_lines)


def _label(name: str, source: str) -> str:
    """Keep two clients or installations distinct without disclosing their paths."""
    lowered = name.lower()
    if lowered in {"main.console.log", "mod.console.log"}:
        return f"{source} / guest/client ({lowered.split('.')[0]})"
    if re.fullmatch(r"host(?:[-_.]console)?\.log", lowered):
        return f"{source} / host"
    if re.fullmatch(r"(?:guest|client)(?:[-_.]console)?\.log", lowered):
        return f"{source} / guest/client"
    if re.fullmatch(r"console_mod_\d+\.log", lowered):
        return f"{source} / guest/client"
    return source


class _LongLine(ValueError):
    pass


def _lines(stream: TextIO) -> Iterator[str]:
    # Latin-1 and untranslated newlines preserve the byte count. Never turn
    # a broken log into a single huge allocation or split it into fake lines.
    while line := stream.readline(MAX_LINE_BYTES + 1):
        if len(line) > MAX_LINE_BYTES:
            raise _LongLine
        yield line


def _format_burst(index: int, burst: BurstSummary) -> str:
    locations = f"line {burst.first_line}" if burst.first_line == burst.last_line else f"lines {burst.first_line}-{burst.last_line}"
    marker_text = ", ".join(burst.markers) if burst.markers else "no recognized markers"
    round_text = f"starts in round {burst.opening_round}" if burst.opening_round else "round unknown"
    return (f"  burst {index}: {burst.map_name}, {round_text}, {locations}, {burst.warning_lines} warning line(s), "
            f"pool {','.join(map(str, burst.pool_limits))}; nearby: {marker_text}")


def _print_scan(role: str, lines: Iterable[str], *, burst_gap_lines: int, context_lines: int) -> None:
    print(f"{role}:")
    index = 0

    def show(burst: BurstSummary) -> None:
        nonlocal index
        index += 1
        print(_format_burst(index, burst))

    summary, _ = scan_lines(lines, burst_gap_lines=burst_gap_lines, context_lines=context_lines,
                            on_burst=show)
    print(f"  total: {summary.warning_lines} warning line(s), {summary.burst_count} burst(s)")
    if summary.measured_puddles:
        print(f"  script requests for {summary.measured_puddles}/{summary.puddles} logged puddles: "
              f"{summary.floor_flashes} floor flashes, {summary.glows} glows")
    elif summary.puddles:
        print(f"  {summary.puddles} logged puddles, request counts unavailable")
    counts = {name: summary.map_counts.get(name, 0) for name in summary.maps_seen}
    counts.update(summary.map_counts)
    if counts:
        print("  maps: " + ", ".join(f"{name}={count}" for name, count in sorted(counts.items())))
    else:
        print("  maps: no map-load marker observed")


def _zip_logs(path: Path, archive_number: int, *, burst_gap_lines: int, context_lines: int) -> int:
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ZIP_MEMBERS:
                print(f"archive{archive_number}: rejected (too many entries)", file=sys.stderr)
                return 2
            selected = [info for info in infos if not info.is_dir()
                        and RECOGNIZED_LOG_RE.fullmatch(PureWindowsPath(info.filename).name)]
            if not selected:
                print(f"archive{archive_number}: no recognized console log members", file=sys.stderr)
                return 2
            total = sum(info.file_size for info in selected)
            if total > MAX_ZIP_TOTAL_BYTES or any(info.file_size > MAX_ZIP_MEMBER_BYTES for info in selected):
                print(f"archive{archive_number}: rejected (uncompressed log size exceeds safety limit)", file=sys.stderr)
                return 2
            if any(info.file_size and info.file_size / max(info.compress_size, 1) > MAX_ZIP_RATIO for info in selected):
                print(f"archive{archive_number}: rejected (compression ratio exceeds safety limit)", file=sys.stderr)
                return 2
            selected.sort(key=lambda info: (PureWindowsPath(info.filename).name.lower(), info.header_offset))
            for index, info in enumerate(selected, 1):
                label = _label(PureWindowsPath(info.filename).name, f"archive{archive_number}-log{index}")
                with archive.open(info) as binary:
                    with io.TextIOWrapper(binary, encoding="latin1", newline="") as stream:
                        _print_scan(label, _lines(stream), burst_gap_lines=burst_gap_lines, context_lines=context_lines)
    except _LongLine:
        print(f"{label}: line exceeds {MAX_LINE_BYTES} bytes", file=sys.stderr)
        return 2
    except (OSError, zipfile.BadZipFile, RuntimeError, EOFError, NotImplementedError, ValueError, zlib.error):
        print(f"archive{archive_number}: cannot read archive", file=sys.stderr)
        return 2
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path, help="host/client console logs or native guest evidence ZIP bundles")
    parser.add_argument("--burst-gap-lines", type=int, default=10, help="max intervening lines in one burst (default: 10)")
    parser.add_argument("--context-lines", type=int, default=200, help="nearby event search radius (default: 200)")
    args = parser.parse_args(argv)
    if args.burst_gap_lines < 0 or args.context_lines < 0 or args.context_lines > MAX_CONTEXT_LINES:
        parser.error(f"line windows must be non-negative and context-lines at most {MAX_CONTEXT_LINES}")

    for index, path in enumerate(args.logs, 1):
        if path.suffix.lower() == ".zip":
            result = _zip_logs(path, index, burst_gap_lines=args.burst_gap_lines, context_lines=args.context_lines)
            if result:
                return result
            continue
        try:
            with path.open("r", encoding="latin1", newline="") as stream:
                _print_scan(_label(path.name, f"log{index}"), _lines(stream),
                            burst_gap_lines=args.burst_gap_lines, context_lines=args.context_lines)
        except _LongLine:
            print(f"log{index}: line exceeds {MAX_LINE_BYTES} bytes", file=sys.stderr)
            return 2
        except OSError:
            print(f"log{index}: cannot read input", file=sys.stderr)
            return 2
    print("Each matching line counts once. A map load or shutdown ends the burst. "
          "Nearby events alone cannot establish cause. Compare both logs from the same playtest.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
