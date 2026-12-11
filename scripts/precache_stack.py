#!/usr/bin/env python3
"""WaW 1.7 ``MAX_PRECACHE_ENTRIES`` simulator and the per-root precache-stack build audit (#426, #107).

Engine model (static disassembly of ``t4sp.exe``; retail ``CoDWaW.exe`` 1.7 has the same bytes at
``0x688ec8``-``0x688efa``):

- ``Scr_LoadScript(root)`` gives each root it compiles a stack of 1,024 ``PrecacheEntry`` slots.
- A file is charged once, when it is first compiled: what its loader was charged plus its own cost.
  ``ScriptCompile`` (``0x688e70``) raises ``MAX_PRECACHE_ENTRIES exceeded`` (ERR_DROP) when
  ``entriesCount + far_function_count > 1024``. Exactly 1,024 passes.
- A file's own cost is its ``#include`` count plus **every occurrence** of ``path::func``
  (duplicates are not merged). References inside ``/# #/`` blocks are charged too, but with
  ``developer_script 0`` they do not load the file they name. Comments, strings and local
  ``::func`` pointers cost nothing.
- Loading is depth first: the includes in source order, then each ``path::func`` outside
  ``/# #/`` in source order. A file already loaded (under any root) costs 0 and is not walked.
- The stack starts again at 0 for each root, in this order: ``codescripts/delete``,
  ``codescripts/struct``, ``maps/_callbacksetup``, the fixed ``animscripts/*`` roots,
  ``maps/<mapname>``, then ``aitype/*`` (not modelled; the audit margin covers it).
- The file set is the stock rawfiles of ``code_post_gfx.ff``, ``common.ff``, ``<map>.ff``,
  ``patch.ff`` and ``<map>_patch.ff`` (later ones win), overlaid by every staged ``.gsc``.

The model reproduces all ten 2026-11-24 diagnosis boots (Der Riese overflowed at ``maps/_vehicle`` = 1038,
Shi No Numa at 1037). The old per-module ``_bz_*`` total (499) is not what the engine charges; it stays
only as a soft warning in the tests.

Build audit (``build_audit.audit_precache_entries`` -> :func:`audit_stage`): every map's simulated peak
must stay at or under ``AUDIT_PEAK_MAX`` (1,024 minus a 128 margin), and no staged script loaded under a
stock root may reference a ``_bz_*`` or ``_gauntlet_*`` module. A failure names the map, the root and the
full chain.

CLI (``plebdev-ultra``; stages each profile into a repo-local scratch tools root, never the shared one)::

    python3 scripts/precache_stack.py                 # both profiles, all four maps
    python3 scripts/precache_stack.py --stage DIR     # an already staged waw_gauntlet tree
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping

LIMIT = 1024
MARGIN = 128
AUDIT_PEAK_MAX = LIMIT - MARGIN  # 896

STOCK_MAPS = (
    "nazi_zombie_prototype",
    "nazi_zombie_asylum",
    "nazi_zombie_sumpf",
    "nazi_zombie_factory",
)

# GScr_LoadScripts' fixed roots before the level script (engine order).
ANIM_ROOTS = tuple(
    [f"animscripts/{n}" for n in (
        "combat concealment_crouch concealment_prone concealment_stand cover_arrival cover_crouch cover_left "
        "cover_prone cover_right cover_stand cover_wide_left cover_wide_right death grenade_return_throw init "
        "pain move scripted stop grenade_cower flashed"
    ).split()]
    + ["animscripts/init"]
    + [f"animscripts/{n}" for n in "dog_combat dog_death dog_init dog_pain dog_move dog_scripted dog_stop dog_flashed".split()]
)
STOCK_ROOTS = ("codescripts/delete", "codescripts/struct", "maps/_callbacksetup", *ANIM_ROOTS)

# Mod modules that must never be reached from a stock root (they pull the whole mod graph onto the
# ~530-entry stock chain: the 2026-11-24 overflow).
MOD_MODULE_RE = re.compile(r"(?:^|/)(?:_bz_|_bzt_|_gauntlet_)", re.IGNORECASE)


def zone_layers(map_name: str) -> tuple[str, ...]:
    """Stock fastfiles in load order; a later file's rawfile replaces an earlier one's."""
    return ("code_post_gfx.ff", "common.ff", f"{map_name}.ff", "patch.ff", f"{map_name}_patch.ff")


def roots_for(map_name: str) -> list[str]:
    return [*STOCK_ROOTS, f"maps/{map_name}"]


# --------------------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------------------

def strip_comments_and_strings(src: str) -> str:
    """Drop ``//`` and ``/* */`` comments; blank string literals to ``""``. ``/# #/`` markers stay."""
    out: list[str] = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif c == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            out.append('""')
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


INCLUDE_RE = re.compile(r"#include\s+([A-Za-z_][\w\\/]*)\s*;")
FAR_RE = re.compile(r"(?<![\w\\])([A-Za-z_]\w*(?:\\\w+)*)\s*::\s*([A-Za-z_]\w*)")
_TOKEN_RE = re.compile(r"(?P<dev>/#|#/)|(?<![\w\\])(?P<path>[A-Za-z_]\w*(?:\\\w+)*)\s*::\s*[A-Za-z_]\w*")


def norm(name: str) -> str:
    return name.replace("\\", "/").lower()


@dataclass(frozen=True)
class Parsed:
    includes: tuple[str, ...]
    refs: tuple[tuple[str, bool], ...]  # (target file, inside /# #/), every occurrence, source order

    @property
    def cost(self) -> int:
        return len(self.includes) + len(self.refs)

    @property
    def loads(self) -> list[str]:
        """What the compiler walks next: includes, then the live (non-dev) far refs."""
        return [*self.includes, *(t for t, dev in self.refs if not dev)]


def parse(src: str | bytes) -> Parsed:
    if isinstance(src, bytes):
        src = src.decode("latin1")
    code = strip_comments_and_strings(src)
    includes = tuple(norm(m.group(1)) for m in INCLUDE_RE.finditer(code))
    refs: list[tuple[str, bool]] = []
    dev = False
    for m in _TOKEN_RE.finditer(code):
        if m.group("dev"):
            dev = m.group("dev") == "/#"
        else:
            refs.append((norm(m.group("path")), dev))
    return Parsed(includes, tuple(refs))


# --------------------------------------------------------------------------------------
# Simulation
# --------------------------------------------------------------------------------------

Chain = tuple[tuple[str, int], ...]  # (file, own cost) from the root down


@dataclass
class SimResult:
    peak: int = 0
    peak_root: str = ""
    peak_chain: Chain = ()
    root_peaks: dict[str, tuple[int, Chain]] = field(default_factory=dict)
    first_fail: tuple[str, int, Chain] | None = None  # (file, stack depth, chain) of the first overflow
    loaded_under: dict[str, str] = field(default_factory=dict)  # file -> the root that compiled it
    missing: set[str] = field(default_factory=set)


class Simulator:
    """Walks roots over ``files`` (``"maps/_load"`` -> source, no ``.gsc``, lower case)."""

    def __init__(self, files: Mapping[str, str | bytes], limit: int = LIMIT) -> None:
        self.files = files
        self.limit = limit
        self._parsed: dict[str, Parsed] = {}
        self.result = SimResult()

    def parsed(self, name: str) -> Parsed:
        if name not in self._parsed:
            self._parsed[name] = parse(self.files[name])
        return self._parsed[name]

    def run(self, roots: Iterable[str]) -> SimResult:
        limit = sys.getrecursionlimit()
        sys.setrecursionlimit(max(limit, 20000))
        try:
            for root in roots:
                self._load(norm(root), 0, (), root)
        finally:
            sys.setrecursionlimit(limit)
        return self.result

    def _load(self, name: str, count: int, chain: Chain, root: str) -> None:
        r = self.result
        if name in r.loaded_under:
            return
        if name not in self.files:
            r.missing.add(name)
            return
        r.loaded_under[name] = root
        p = self.parsed(name)
        total = count + p.cost
        chain = chain + ((name, p.cost),)
        if total > r.root_peaks.get(root, (0, ()))[0]:
            r.root_peaks[root] = (total, chain)
        if total > r.peak:
            r.peak, r.peak_root, r.peak_chain = total, root, chain
        if total > self.limit and r.first_fail is None:
            r.first_fail = (name, total, chain)
        for target in p.loads:
            self._load(target, total, chain, root)


def format_chain(chain: Chain) -> str:
    return " > ".join(f"{name}({cost})" for name, cost in chain)


# --------------------------------------------------------------------------------------
# File sets
# --------------------------------------------------------------------------------------

_RAW_RE = re.compile(rb"\xff\xff\xff\xff(....)\xff\xff\xff\xff([a-z0-9_/\\]+\.gsc)\x00", re.S | re.I)
_ZONE_CACHE: dict[Path, dict[str, bytes]] = {}


def index_ff(path: Path) -> dict[str, bytes]:
    """``.gsc`` rawfiles of one stock fastfile (``maps/_load`` -> bytes)."""
    path = path.resolve()
    if path not in _ZONE_CACHE:
        data = path.read_bytes()
        if not data.startswith(b"IWff"):
            raise ValueError(f"not a WaW fastfile: {path}")
        raw = zlib.decompress(data[12:])
        out: dict[str, bytes] = {}
        for m in _RAW_RE.finditer(raw):
            size = int.from_bytes(m.group(1), "little")
            name = norm(m.group(2).decode("latin1"))[: -len(".gsc")]
            out[name] = raw[m.end(): m.end() + size]
        _ZONE_CACHE[path] = out
    return _ZONE_CACHE[path]


def zone_dirs(steam_game: Path | None, tools_root: Path | None) -> list[Path]:
    return [b / "zone" / "english" for b in (steam_game, tools_root) if b is not None]


def find_zone(name: str, dirs: list[Path]) -> Path | None:
    for d in dirs:
        if (d / name).is_file():
            return d / name
    return None


def zones_available(dirs: list[Path], maps: Iterable[str] = STOCK_MAPS) -> bool:
    return all(find_zone(f"{m}.ff", dirs) is not None for m in maps) and find_zone("common.ff", dirs) is not None


def stock_scripts(map_name: str, dirs: list[Path]) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for ff in zone_layers(map_name):
        path = find_zone(ff, dirs)
        if path is not None:
            files.update(index_ff(path))
    return files


def staged_scripts(stage_dir: Path) -> dict[str, bytes]:
    """Every staged ``.gsc`` (what build_iwd packs), keyed like the stock set."""
    return {
        p.relative_to(stage_dir).as_posix().lower()[: -len(".gsc")]: p.read_bytes()
        for p in stage_dir.rglob("*.gsc")
    }


# --------------------------------------------------------------------------------------
# Audit
# --------------------------------------------------------------------------------------

def mod_module_refs(source: str | bytes) -> list[str]:
    """``_bz_*`` / ``_gauntlet_*`` modules a script includes or references (``/# #/`` too)."""
    p = parse(source)
    return sorted({t for t in (*p.includes, *(t for t, _ in p.refs)) if MOD_MODULE_RE.search(t)})


def stock_root_leaks(result: SimResult, files: Mapping[str, str | bytes], staged: Iterable[str],
                     map_name: str) -> list[dict]:
    """Staged scripts compiled under a stock root that reference a mod module."""
    level_root = f"maps/{map_name}"
    out = []
    for name in sorted(set(staged)):
        root = result.loaded_under.get(name)
        if root is None or root == level_root:
            continue
        refs = mod_module_refs(files[name])
        if refs:
            out.append({"file": name, "root": root, "refs": refs})
    return out


def measure_map(map_name: str, staged: Mapping[str, bytes], stock: Mapping[str, bytes],
                limit: int = AUDIT_PEAK_MAX) -> dict:
    files = {**stock, **staged}
    result = Simulator(files).run(roots_for(map_name))
    level_peak, level_chain = result.root_peaks.get(f"maps/{map_name}", (0, ()))
    leaks = stock_root_leaks(result, files, staged, map_name)
    return {
        "peak": result.peak,
        "headroom": LIMIT - result.peak,
        "root": result.peak_root,
        "chain": format_chain(result.peak_chain),
        "level_root_peak": level_peak,
        "level_root_chain": format_chain(level_chain),
        "stock_root_staged": sorted(n for n in staged if result.loaded_under.get(n, f"maps/{map_name}") != f"maps/{map_name}"),
        "stock_root_leaks": leaks,
        "status": "pass" if result.peak <= limit and not leaks else "fail",
    }


def audit_file_sets(staged: Mapping[str, bytes], stock_by_map: Mapping[str, Mapping[str, bytes]],
                    limit: int = AUDIT_PEAK_MAX) -> dict:
    """Measure every map in ``stock_by_map`` with ``staged`` overlaid; findings name map, root and chain."""
    per_map = {m: measure_map(m, staged, stock, limit) for m, stock in stock_by_map.items()}
    findings = []
    for m, r in per_map.items():
        if r["peak"] > limit:
            findings.append(
                f"{m}: precache stack peak {r['peak']} > {limit} (engine limit {LIMIT}) under root {r['root']}: {r['chain']}"
            )
        for leak in r["stock_root_leaks"]:
            findings.append(
                f"{m}: staged {leak['file']} loads under stock root {leak['root']} and references {', '.join(leak['refs'])}"
            )
    return {
        "status": "fail" if findings else "pass",
        "limit": limit,
        "engine_limit": LIMIT,
        "maps": per_map,
        "findings": findings,
    }


def audit_stage(stage_dir: Path, steam_game: Path | None, tools_root: Path | None,
                maps: Iterable[str] = STOCK_MAPS, limit: int = AUDIT_PEAK_MAX) -> dict:
    """Build-audit entry for one staged profile (``not_applicable`` without the stock zones)."""
    maps = tuple(maps)
    dirs = zone_dirs(steam_game, tools_root)
    if not zones_available(dirs, maps):
        return {"status": "not_applicable", "reason": "stock map zones not installed", "limit": limit,
                "engine_limit": LIMIT, "maps": {}, "findings": []}
    return audit_file_sets(staged_scripts(stage_dir), {m: stock_scripts(m, dirs) for m in maps}, limit)


def summary_lines(audit: dict) -> list[str]:
    lines = []
    for m, r in audit.get("maps", {}).items():
        lines.append(f"{m}: peak {r['peak']} ({r['root']}), level root {r['level_root_peak']}, headroom {r['headroom']}")
    return lines


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------

def stage_scripts_for_audit(profile: str, scratch: Path, steam_game: Path) -> Path:
    """Stage ``profile`` into a private tools root under ``scratch`` (never the shared linker workspace).

    A scratch tools root has no compiled Perk Machine xmodels, so staging stops at that check, after
    every ``.gsc`` is written; any other error is raised.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_mod

    tools_root = scratch / f"tools_{profile}"
    try:
        build_mod.stage_mod_files(tools_root=tools_root, steam_game=steam_game, profile=profile)
    except (RuntimeError, FileNotFoundError) as exc:
        if "xmodel" not in str(exc):
            raise
    return tools_root / "mods" / build_mod.MOD_NAME


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_mod

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage", type=Path, help="an already staged waw_gauntlet directory")
    parser.add_argument("--profile", action="append", choices=("release", "test"))
    parser.add_argument("--scratch", type=Path, default=build_mod.REPO_ROOT / ".test-scratch" / "precache")
    parser.add_argument("--steam-game", type=Path, default=build_mod.DEFAULT_STEAM_GAME)
    parser.add_argument("--tools-root", type=Path, default=build_mod.DEFAULT_TOOLS_ROOT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    stages = {"stage": args.stage} if args.stage else {
        p: stage_scripts_for_audit(p, args.scratch, args.steam_game) for p in (args.profile or ("release", "test"))
    }
    failed = False
    for label, stage in stages.items():
        audit = audit_stage(stage, args.steam_game, args.tools_root)
        failed |= audit["status"] == "fail"
        if args.json:
            print(json.dumps({"profile": label, **audit}))
            continue
        print(f"[{label}] precache stack audit: {audit['status'].upper()} (limit {audit['limit']})")
        for line in summary_lines(audit):
            print("  " + line)
        for m, r in audit.get("maps", {}).items():
            print(f"  {m} peak chain: {r['chain']}")
            print(f"  {m} level chain: {r['level_root_chain']}")
        for f in audit["findings"]:
            print("  FAIL " + f)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
