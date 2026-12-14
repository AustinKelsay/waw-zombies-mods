"""Client ``console.log`` asset-error scraper and host pairing (TH-T6, #143; #123, #131).

Retail WaW prints hundreds of benign ``Error: Could not load xanim/material/fx`` lines on every
install, so an absolute count proves nothing. ``pair_asset_errors`` compares the client's
``+set logfile 2 +set developer 1`` log with the host's log of the same match: whatever only
the client failed to load is what #123 / #131 look like. Pure text in, plain data out; works on
every OS.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import asdict, dataclass

from waw_harness.logtail import FATAL_LOG_PATTERNS

# A WaW color code such as ^1 can touch the first letter of the warning.
FX_LIMIT_RE = re.compile(
    r"(?:\b|(?<=\^[0-9]))FX_\w+_LIMIT[ \t]*\([ \t]*\d+[ \t]*\)[ \t]+exceeded\b[^\r\n]*", re.I,
)


def fx_limit_lines(text: str) -> list[str]:
    return FX_LIMIT_RE.findall(text)


def fx_limit_report(text: str) -> dict:
    """Locate drops in either console. Nearby events are context, not a causal attribution."""
    count = len(fx_limit_lines(text))
    samples = []
    if count:
        # A busy co-op console can print thousands of unrelated lines between game events.
        events = deque(maxlen=8)
        for number, line in enumerate(text.splitlines(), 1):
            if "BZ_EVENT|" in line or "GAUNTLET_EVENT|" in line:
                if "GAUNTLET_EVENT|STAGE_INIT|" in line:
                    events.clear()
                events.append({"line": number, "event": line.strip()})
            if FX_LIMIT_RE.search(line):
                samples.append({"line": number, "warning": line.strip(), "events_before": list(events)})
                if len(samples) == 12:
                    break
    return {"count": count, "samples": samples}


_NAME = r"""['"](?P<name>[^'"]+)['"]"""
_BARE = r"""['"]?(?P<name>[A-Za-z0-9_./\\-]+)['"]?"""
# kind=None takes the asset kind from the line itself ("Could not load xanim ...").
ASSET_ERROR_PATTERNS: tuple[tuple[str | None, re.Pattern[str]], ...] = (
    ("weapon", re.compile(rf"Could not (?:load|find) weapon file\s+{_NAME}", re.IGNORECASE)),
    ("zone", re.compile(rf"Could not (?:load|find) zone\s+{_NAME}", re.IGNORECASE)),
    ("script", re.compile(rf"Could not (?:load|find) script\s+{_NAME}", re.IGNORECASE)),
    (None, re.compile(rf"Could not (?:load|find) (?P<kind>\w+)\s+{_NAME}", re.IGNORECASE)),
    ("xanim", re.compile(rf"missing x?anim(?:ation)?(?:\s+for|\s*:)?\s+{_BARE}", re.IGNORECASE)),
    ("fx", re.compile(rf"missing (?:fx|effect)(?:\s*:)?\s+{_BARE}", re.IGNORECASE)),
    ("material", re.compile(rf"missing (?:material|image)(?:\s*:)?\s+{_BARE}", re.IGNORECASE)),
    ("material", re.compile(rf"(?:material|image)\s+{_NAME}\s+(?:is\s+)?(?:missing|not found)", re.IGNORECASE)),
    ("script", re.compile(rf"(?:unknown function|script compile error|script runtime error)(?:[^\w'\"]+{_BARE})?", re.IGNORECASE)),
    ("rawfile", re.compile(rf"couldn't (?:open|load|find)\s+{_NAME}", re.IGNORECASE)),
)
KIND_ALIASES = {"effect": "fx", "animation": "xanim", "anim": "xanim", "image": "material", "menufile": "menu"}
# Kinds whose client-only failure breaks what the player sees. Zones, menus, and raw files are
# reported but not graded: language packs and install layout differ between honest installs.
BLOCKING_KINDS = frozenset({"xanim", "fx", "material", "xmodel", "script", "weapon"})
# Telemetry, dvar dumps, and echoed commands: never engine asset errors.
_NOISE = re.compile(r'^\s*(?:dvar set\b|"[^"]+" is:|\]|snd_errorOnMissing\b|r_showMissing\w*\b)')


@dataclass(frozen=True)
class AssetError:
    kind: str  # xanim | fx | material | xmodel | script | weapon | zone | rawfile | menu | ...
    name: str
    line: str
    line_no: int

    @property
    def key(self) -> tuple[str, str]:
        return self.kind, self.name

    def as_dict(self) -> dict:
        return asdict(self)


def _asset_name(kind: str, raw: str) -> str:
    name = raw.strip().replace("\\", "/").lower()
    # Zone messages carry each machine's absolute install path: compare the file name only.
    return name.rsplit("/", 1)[-1] if kind == "zone" else name


def scan_client_asset_errors(log_text: str) -> list[AssetError]:
    """Missing xanim / FX / material / model / script / zone lines, one entry per asset, in log order."""
    found: dict[tuple[str, str], AssetError] = {}
    for line_no, line in enumerate(log_text.splitlines(), start=1):
        if _NOISE.match(line):
            continue
        # The log glues async loader output together, so one line can hold several errors.
        for part in re.split(r"(?=\b(?:Error|ERROR|WARNING):)", line):
            for kind, pattern in ASSET_ERROR_PATTERNS:
                match = pattern.search(part)
                if match is None:
                    continue
                groups = match.groupdict()
                resolved = kind or groups["kind"].lower()
                resolved = KIND_ALIASES.get(resolved, resolved)
                name = _asset_name(resolved, groups.get("name") or match.group(0))
                error = AssetError(resolved, name, part.strip(), line_no)
                found.setdefault(error.key, error)
                break
    return list(found.values())


@dataclass(frozen=True)
class PairedAssetErrors:
    client_only: tuple[AssetError, ...]
    host_only: tuple[AssetError, ...]
    shared: tuple[AssetError, ...]
    client_fatal: tuple[str, ...]

    @property
    def blocking(self) -> tuple[AssetError, ...]:
        return tuple(e for e in self.client_only if e.kind in BLOCKING_KINDS)

    @property
    def ok(self) -> bool:
        return not self.blocking and not self.client_fatal

    def summary(self, limit: int = 12) -> str:
        lines = [f"{e.kind}:{e.name}" for e in self.blocking[:limit]]
        more = len(self.blocking) - limit
        return "; ".join([*lines, *([f"+{more} more"] if more > 0 else []), *self.client_fatal]) or "none"

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "blocking": [f"{e.kind}:{e.name}" for e in self.blocking],
            "client_only": [e.as_dict() for e in self.client_only],
            "host_only": [f"{e.kind}:{e.name}" for e in self.host_only],
            "shared_count": len(self.shared),
            "client_fatal": list(self.client_fatal),
        }


def pair_asset_errors(client_log: str, host_log: str) -> PairedAssetErrors:
    """Split asset errors into client-only (the failure signal), host-only, and shared (benign stock)."""
    client = scan_client_asset_errors(client_log)
    host = scan_client_asset_errors(host_log)
    client_keys, host_keys = {e.key for e in client}, {e.key for e in host}
    fatal = []
    lines = [line for line in client_log.splitlines() if not _NOISE.match(line)]
    for label, pattern in FATAL_LOG_PATTERNS:
        hit = next((line for line in lines if pattern.search(line)), None)
        if hit:
            fatal.append(f"{label}: {hit.strip()}")
    return PairedAssetErrors(
        tuple(e for e in client if e.key not in host_keys),
        tuple(e for e in host if e.key not in client_keys),
        tuple(e for e in client if e.key in host_keys),
        tuple(fatal),
    )
