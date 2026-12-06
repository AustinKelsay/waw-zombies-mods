#!/usr/bin/env python3
"""Animtree registration order: stock vs. mod, per stock Zombies map (#123).

WaW registers a GSC animtree the first time the script compiler meets its
``#using_animtree`` directive. The compiler loads a file's ``#include``s first and
then walks its body, loading each ``maps\\x::f`` file at its first reference. Co-op
guests animate actors through the server's animtree numbering, so a mod that makes
any stock animtree register earlier or later than stock does breaks that animtree
for joining players. In v0.9.9 the mod's ``_laststand.gsc`` (compiled early, via
``_collectibles``) referenced ``_bz_hooks``. That pulled the Base Zombies graph, and
with it ``_zombiemode_dogs`` -> ``animscripts\\dog_init``, ahead of ``_load``, so
``dog`` moved from 5th to 2nd. Guests then saw bind-pose Hellhounds while the host
and every human zombie were fine.

Rule enforced here: the stock animtrees keep their stock order, and any mod-only
animtree registers after all of them.

usage: animtree_order.py [--dist DIR] [--map MAP] [--release]
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_mod  # noqa: E402

STOCK_MAPS = ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory")

_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_DEV_BLOCK_RE = re.compile(r"/#.*?#/", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"//[^\n]*")
_STRING_RE = re.compile(r'"(?:[^"\\\n]|\\.)*"')
_INCLUDE_RE = re.compile(r"#include\s+([A-Za-z_][\w\\]*)\s*;")
_EVENT_RE = re.compile(r'#using_animtree\s*\(\s*"(\w+)"\s*\)|\b([A-Za-z_]\w*(?:\\\w+)+)\s*::|%(\w+)')

Resolver = Callable[[str], "str | None"]


def strip_script(text: str, *, developer_script: bool) -> str:
    """Drop comments and string literals, and /# #/ dev blocks unless developer_script is on."""
    text = _BLOCK_COMMENT_RE.sub(" ", text)
    if not developer_script:
        text = _DEV_BLOCK_RE.sub(" ", text)
    else:
        text = text.replace("/#", " ").replace("#/", " ")
    text = _LINE_COMMENT_RE.sub(" ", text)
    # Keep #using_animtree's quoted name: blank other strings only.
    out = []
    pos = 0
    for m in _STRING_RE.finditer(text):
        prefix = text[max(0, m.start() - 40) : m.start()]
        out.append(text[pos : m.start()])
        out.append(m.group(0) if re.search(r"#using_animtree\s*\(\s*$", prefix) else '""')
        pos = m.end()
    out.append(text[pos:])
    return "".join(out)


@dataclass
class AnimOrder:
    """Script-compile order of animtrees and of (animtree, %anim) references."""

    trees: list[str] = field(default_factory=list)
    anims: list[tuple[str, str]] = field(default_factory=list)
    anim_file: dict[tuple[str, str], str] = field(default_factory=dict)
    tree_file: dict[str, str] = field(default_factory=dict)
    parent: dict[str, str | None] = field(default_factory=dict)

    def chain(self, node: str | None) -> list[str]:
        out: list[str] = []
        while node is not None:
            out.append(node)
            node = self.parent.get(node)
        return out


def anim_order(entry: str, resolve: Resolver, *, developer_script: bool) -> AnimOrder:
    """Walk ``entry`` (e.g. maps\\nazi_zombie_factory) the way the GSC compiler loads files."""
    result = AnimOrder()
    seen: set[str] = set()
    anim_seen: set[tuple[str, str]] = set()
    sys.setrecursionlimit(max(20000, sys.getrecursionlimit()))

    def visit(name: str, parent: str | None) -> None:
        key = name.lower().replace("/", "\\")
        if key in seen:
            return
        seen.add(key)
        result.parent[key] = parent
        text = resolve(key)
        if text is None:
            return
        body = strip_script(text, developer_script=developer_script)
        for inc in _INCLUDE_RE.finditer(body):
            visit(inc.group(1), key)
        tree = ""
        for m in _EVENT_RE.finditer(body):
            if m.group(1):
                tree = m.group(1)
                if tree not in result.trees:
                    result.trees.append(tree)
                    result.tree_file[tree] = key
            elif m.group(2):
                visit(m.group(2), key)
            else:
                item = (tree, m.group(3).lower())
                if item not in anim_seen:
                    anim_seen.add(item)
                    result.anims.append(item)
                    result.anim_file[item] = key

    visit(entry, None)
    return result


def order_problem(stock: AnimOrder, mod: AnimOrder) -> str | None:
    """None when ``mod`` keeps stock's animtree and %anim order and only appends mod-only ones."""
    if mod.trees[: len(stock.trees)] != stock.trees:
        moved = next((t for i, t in enumerate(mod.trees) if i >= len(stock.trees) or stock.trees[i] != t), None)
        where = " <- ".join(mod.chain(mod.tree_file.get(moved))) if moved else ""
        return f"animtree order differs: stock {stock.trees}, mod {mod.trees}; {moved} first registered via {where}"
    n = len(stock.anims)
    if mod.anims[:n] == stock.anims:
        return None
    i = next((k for k in range(min(n, len(mod.anims))) if mod.anims[k] != stock.anims[k]), min(n, len(mod.anims)))
    got = mod.anims[i] if i < len(mod.anims) else None
    want = stock.anims[i]
    where = " <- ".join(mod.chain(mod.anim_file.get(got))) if got else "(missing)"
    return (
        f"%anim order diverges at #{i}: stock {want[0]}:{want[1]}, mod {got[0] + ':' + got[1] if got else None}"
        f" first referenced via {where}"
    )


class StockScripts:
    """Stock script text for one map: <map>_patch.ff, <map>.ff, patch.ff, common.ff, then raw/."""

    def __init__(self, map_name: str, steam_game: Path, tools_root: Path) -> None:
        zone = steam_game / "zone" / "english"
        tzone = tools_root / "zone" / "english"
        names = [f"{map_name}_patch.ff", f"{map_name}.ff", "patch.ff", "common.ff"]
        self._ffs: list[bytes] = []
        for name in names:
            for base in (zone, tzone):
                path = base / name
                if path.is_file():
                    data = path.read_bytes()
                    if data.startswith(b"IWff"):
                        import zlib

                        self._ffs.append(zlib.decompress(data[12:]))
                    break
        self._raw = tools_root / "raw"
        self._cache: dict[str, str | None] = {}

    def __call__(self, key: str) -> str | None:
        if key in self._cache:
            return self._cache[key]
        rel = key.replace("\\", "/") + ".gsc"
        text = None
        needle = rel.encode("ascii") + b"\x00"
        for payload in self._ffs:
            idx = payload.lower().find(needle.lower())
            if idx != -1:
                start = idx + len(needle)
                end = payload.find(b"\x00", start)
                text = payload[start:end].decode("latin1")
                break
        if text is None:
            path = self._raw / rel
            if path.is_file():
                text = path.read_text(encoding="latin1")
        self._cache[key] = text
        return text


def overlay_resolver(overlay: dict[str, str], fallback: Resolver) -> Resolver:
    def resolve(key: str) -> str | None:
        rel = key.replace("\\", "/") + ".gsc"
        if rel in overlay:
            return overlay[rel]
        return fallback(key)

    return resolve


def mod_scripts_from_dist(dist: Path) -> dict[str, str]:
    """Lower-cased maps/ animscripts/ .gsc files from the built IWD (raw files beat mod.ff)."""
    out: dict[str, str] = {}
    iwd = dist / f"{build_mod.MOD_NAME}.iwd"
    with zipfile.ZipFile(iwd) as zf:
        for name in zf.namelist():
            if name.lower().endswith(".gsc"):
                out[name.lower()] = zf.read(name).decode("latin1")
    return out


def mod_scripts_from_stage(stage_dir: Path) -> dict[str, str]:
    """Lower-cased .gsc files of a staged build tree (what build_iwd packs)."""
    out: dict[str, str] = {}
    for path in stage_dir.rglob("*.gsc"):
        out[path.relative_to(stage_dir).as_posix().lower()] = path.read_text(encoding="latin1")
    return out


def stock_zones_available(steam_game: Path, tools_root: Path, maps=STOCK_MAPS) -> bool:
    return all(
        any((base / "zone" / "english" / f"{m}.ff").is_file() for base in (steam_game, tools_root)) for m in maps
    )


def check_overlay(
    overlay: dict[str, str], steam_game: Path, tools_root: Path, maps=STOCK_MAPS, verbose: bool = False
) -> list[str]:
    """Problems (empty = pass) for the mod scripts in ``overlay`` against each map's stock scripts."""
    problems: list[str] = []
    for map_name in maps:
        stock_res = StockScripts(map_name, steam_game, tools_root)
        mod_res = overlay_resolver(overlay, stock_res)
        for dev in (False, True):
            entry = f"maps\\{map_name}"
            stock = anim_order(entry, stock_res, developer_script=dev)
            mod = anim_order(entry, mod_res, developer_script=dev)
            problem = order_problem(stock, mod)
            label = f"{map_name} developer_script={int(dev)}"
            if verbose:
                print(f"{label}: stock {len(stock.anims)} anims {stock.trees}; mod {len(mod.anims)} anims {mod.trees}")
            if problem:
                problems.append(f"{label}: {problem}")
    return problems


def audit_stage(stage_dir: Path, steam_game: Path, tools_root: Path) -> dict:
    """Build-audit entry: compare the staged scripts with the installed stock zones."""
    if not stock_zones_available(steam_game, tools_root):
        return {"status": "not_applicable", "reason": "stock map zones not installed", "findings": []}
    findings = check_overlay(mod_scripts_from_stage(stage_dir), steam_game, tools_root)
    return {"status": "fail" if findings else "pass", "findings": findings}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dist", type=Path, default=None, help="built mod dir (default dist/release/waw_gauntlet)")
    parser.add_argument("--map", action="append", choices=STOCK_MAPS)
    parser.add_argument("--steam-game", type=Path, default=build_mod.DEFAULT_STEAM_GAME)
    parser.add_argument("--tools-root", type=Path, default=build_mod.DEFAULT_TOOLS_ROOT)
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    dist = args.dist or (SCRIPT_DIR.parent / "dist" / "release" / build_mod.MOD_NAME)
    problems = check_overlay(
        mod_scripts_from_dist(dist), args.steam_game, args.tools_root, tuple(args.map or STOCK_MAPS), args.verbose
    )
    for p in problems:
        print(f"FAIL {p}")
    print("animtree order: " + ("FAIL" if problems else "PASS"))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
