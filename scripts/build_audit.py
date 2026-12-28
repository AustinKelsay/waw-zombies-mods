#!/usr/bin/env python3
"""Build audits for waw_gauntlet: test-symbol and zero-FX checks, asset closure, and the dist manifest.

Pure logic over a staged mod directory (``<tools_root>/mods/waw_gauntlet``), its mod.csv,
and stock zone inventories, so every rule runs offline. ``scripts/build_mod.py`` runs these
audits on each staged profile before linking and records the results in
``dist/<profile>/manifest.json``.

CLI (``plebdev-ultra``): refresh the committed stock-zone inventory fixture from a staged
build and the installed stock fastfiles::

    python3 scripts/build_audit.py --refresh-stock-inventory
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from zipfile import ZipFile

REPO_ROOT = Path(__file__).resolve().parent.parent
STOCK_ASSETS_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "stock_map_assets.json"
MANIFEST_SCHEMA = 1
STOCK_INVENTORY_SCHEMA = 1

STOCK_MAPS = (
    "nazi_zombie_prototype",
    "nazi_zombie_asylum",
    "nazi_zombie_sumpf",
    "nazi_zombie_factory",
)
STOCK_MAP_SLUGS = {
    "nazi_zombie_prototype": "prototype",
    "nazi_zombie_asylum": "asylum",
    "nazi_zombie_sumpf": "sumpf",
    "nazi_zombie_factory": "factory",
}

# Asset kinds the closure audit resolves. fx_key (level._effect["key"] reads) is advisory:
# every mod read is IsDefined-guarded, so a key a map never defines skips its FX, never errors.
CLOSURE_KINDS = ("animtree", "xanim", "weapon", "material", "xmodel", "fx")
ADVISORY_KINDS = ("fx_key",)
# Inventory kinds the stock-zone probe also records, for the box imports' run-time names (sound aliases).
BOX_INVENTORY_KINDS = ("sound",)

# --------------------------------------------------------------------------------------
# Release test-symbol rules
# --------------------------------------------------------------------------------------

# Staged paths that never ship in a release build.
RELEASE_EXCLUDED_PATH_RE = re.compile(r"(?:^|/)(?:_bz_selftest\.gsc|_?bzt_[^/]*)$", re.IGNORECASE)
# Symbols that must not appear in release text (after comments are stripped).
FORBIDDEN_RELEASE_SYMBOL_PATTERN = r"_bz_selftest|_bzt_|\bbzt_menu(?:_lab)?\b|\bbzt_stage_init\b|\bbzt_(?:agent_)?combat_\w+|\bcombat_(?:sample|target|shot|shot_target|score|reload_start|vitals|busy|solo_only|player_unavailable)\b"
FORBIDDEN_RELEASE_SYMBOL_RE = re.compile(FORBIDDEN_RELEASE_SYMBOL_PATTERN, re.IGNORECASE)
# A quoted test knob: our gauntlet_test_* / bz_test_* namespaces anywhere, and any dvar-shaped
# *_test_* string in mod-owned files. Stock-derived scripts keep their own stock dvars (e.g.
# zombie_test_map in _zombiemode_spawner), which are not ours to strip.
OWN_TEST_DVAR_RE = re.compile(r'"((?:gauntlet|bz)_test_[A-Za-z0-9_]*)"', re.IGNORECASE)
ANY_TEST_DVAR_RE = re.compile(r'"([A-Za-z0-9_]*_test_[A-Za-z0-9_]*)"')
AUDITED_TEXT_SUFFIXES = (".gsc", ".csc", ".menu", ".inc", ".txt", ".csv", ".atr", ".cfg", ".str")


def is_release_excluded(relpath: str) -> bool:
    return bool(RELEASE_EXCLUDED_PATH_RE.search(relpath.replace("\\", "/")))


def filter_release_mod_csv(text: str) -> str:
    """Drop mod.csv entries whose asset path is release-excluded (comments and blanks kept)."""
    newline = "\r\n" if "\r\n" in text else "\n"
    kept = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("//") and "," in stripped:
            asset = stripped.split(",", 1)[1].strip()
            if is_release_excluded(asset):
                continue
        kept.append(line)
    out = newline.join(kept)
    return out + newline if text.endswith(("\n", "\r")) else out


def strip_comments(text: str) -> str:
    """Remove // and /* */ comments while leaving string literals (and line numbers) intact."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"' and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            out.append(text[i : j + 1])
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j == -1 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            end = n if j == -1 else j + 2
            out.append("\n" * text.count("\n", i, end))
            i = end
        else:
            out.append(c)
            i += 1
    return "".join(out)


def strip_strings(text: str) -> str:
    return re.sub(r'"(?:\\.|[^"\\\n])*"', '""', text)


def audit_forbidden_symbols(files: dict[str, str], owned: set[str] | None = None) -> list[dict]:
    """Findings for release text: excluded paths, _bz_selftest/_bzt_ symbols, and test dvar strings.

    ``owned`` names the mod-owned relpaths (default: every file); only those get the generic
    *_test_* string rule.
    """
    findings: list[dict] = []
    for rel in sorted(files):
        if is_release_excluded(rel):
            findings.append({"file": rel, "line": 0, "kind": "excluded_path", "match": rel})
        dvar_re = ANY_TEST_DVAR_RE if owned is None or rel in owned else OWN_TEST_DVAR_RE
        text = strip_comments(files[rel])
        for lineno, line in enumerate(text.splitlines(), start=1):
            for m in FORBIDDEN_RELEASE_SYMBOL_RE.finditer(line):
                findings.append({"file": rel, "line": lineno, "kind": "forbidden_symbol", "match": m.group(0)})
            for m in dvar_re.finditer(line):
                findings.append({"file": rel, "line": lineno, "kind": "test_dvar", "match": m.group(1)})
    return findings


# --------------------------------------------------------------------------------------
# mod.csv and zero-FX rules
# --------------------------------------------------------------------------------------


def parse_mod_csv(text: str) -> list[tuple[str, str]]:
    """(asset_type, name) pairs in file order; comments and blank lines skipped."""
    entries: list[tuple[str, str]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("//") or "," not in stripped:
            continue
        kind, name = stripped.split(",", 1)
        entries.append((kind.strip().lower(), name.strip().replace("\\", "/")))
    return entries


def mod_csv_assets(entries: list[tuple[str, str]]) -> dict[str, set[str]]:
    """Asset names mod.ff provides, keyed by closure kind."""
    assets: dict[str, set[str]] = {kind: set() for kind in CLOSURE_KINDS}
    for kind, name in entries:
        low = name.lower()
        if kind == "rawfile" and low.startswith("animtrees/") and low.endswith(".atr"):
            assets["animtree"].add(low[len("animtrees/") : -len(".atr")])
        elif kind == "xanim":
            assets["xanim"].add(low)
        elif kind == "weapon":
            assets["weapon"].add(low.removeprefix("sp/"))
        elif kind == "material":
            assets["material"].add(low)
        elif kind == "xmodel":
            assets["xmodel"].add(low)
        elif kind == "fx":
            assets["fx"].add(low)
    return assets


def parse_weapon_fields(text: str) -> list[tuple[str, str]]:
    """Key/value pairs from a WaW weapon file (WEAPONFILE\\key\\value\\...)."""
    body = text.strip()
    if body.upper().startswith("WEAPONFILE"):
        body = body[len("WEAPONFILE") :]
    parts = body.strip("\\").split("\\")
    return [(parts[i], parts[i + 1]) for i in range(0, len(parts) - 1, 2)]


def audit_zero_fx(
    entries: list[tuple[str, str]],
    weapon_texts: dict[str, str],
    allowed_fx: set[str] | frozenset[str],
    allowed_fx_entries: tuple[str, ...] | frozenset[str] = (),
) -> dict:
    """mod.ff adds no FX but the ADR-approved stock list: fx entries outside it fail, as does a linked
    weapon pulling an FX outside the stock set (Base Zombies ADR-0003, amended by ADR-0012)."""
    allowed = {fx.strip().replace("\\", "/").lower() for fx in allowed_fx if fx and fx.strip()}
    approved = {fx.strip().replace("\\", "/").lower() for fx in allowed_fx_entries}
    approved_entries = sorted(name for kind, name in entries if kind == "fx" and name.lower() in approved)
    fx_entries = sorted(name for kind, name in entries if kind == "fx" and name.lower() not in approved)
    added_weapon_fx: list[dict] = []
    for kind, name in entries:
        if kind != "weapon":
            continue
        text = weapon_texts.get(name.lower().removeprefix("sp/"))
        if text is None:
            continue
        for key, value in parse_weapon_fields(text):
            key_low = key.lower()
            norm = value.strip().replace("\\", "/").lower()
            # A linked weapon may name an FX every map loads, or one on the ADR-approved stock list.
            if (key_low.endswith("effect") or key_low.endswith("fx")) and norm and norm not in allowed | approved:
                added_weapon_fx.append({"weapon": name, "field": key, "fx": norm})
    ok = not fx_entries and not added_weapon_fx
    return {
        "status": "pass" if ok else "fail",
        "fx_entries": fx_entries,
        "approved_stock_fx": approved_entries,
        "weapon_fx_outside_stock_set": added_weapon_fx,
        "linked_weapons": sum(1 for kind, _ in entries if kind == "weapon"),
    }


# --------------------------------------------------------------------------------------
# Asset references in scripts and menus
# --------------------------------------------------------------------------------------

_Q = r'"([^"\\\n]+)"\s*[,)]'
ANIMTREE_RE = re.compile(r'#using_animtree\s*\(\s*"([^"]+)"\s*\)', re.IGNORECASE)
XANIM_RE = re.compile(r"(?<![A-Za-z0-9_)])%([A-Za-z_][A-Za-z0-9_]*)")
WEAPON_REF_RE = re.compile(
    r"\b(?:PrecacheItem|GiveWeapon|SwitchToWeapon|MagicBullet|include_weapon|include_zombie_weapon|add_zombie_weapon)"
    r"\s*\(\s*" + _Q,
    re.IGNORECASE,
)
MATERIAL_REF_RE = re.compile(r"\b(?:PrecacheShader|SetShader)\s*\(\s*" + _Q, re.IGNORECASE)
XMODEL_REF_RE = re.compile(r"\b(?:PrecacheModel|SetModel|Attach)\s*\(\s*" + _Q, re.IGNORECASE)
LOADFX_RE = re.compile(r"\bLoadFX\s*\(\s*" + _Q, re.IGNORECASE)
FX_KEY_READ_RE = re.compile(r'_effect\s*\[\s*"([^"]+)"\s*\](?!\s*=[^=])')
FX_KEY_DEF_RE = re.compile(rb'_effect\s*\[\s*"([A-Za-z0-9_]+)"\s*\]\s*=[^=]')
MENU_MATERIAL_RE = re.compile(r'\b(?:background|material)\b\s*\(?\s*"([^"\n]+)"', re.IGNORECASE)
SCRIPT_DEP_RE = re.compile(r"\b((?:maps|animscripts|clientscripts|character|xmodelalias)\\[A-Za-z0-9_\\]+)(?:::|\s*;)")


MAP_GUARD_RE = re.compile(r'==\s*"(nazi_zombie_[a-z]+)"', re.IGNORECASE)


@dataclass
class FileRefs:
    animtree: set[str] = field(default_factory=set)
    xanim: set[str] = field(default_factory=set)
    weapon: set[str] = field(default_factory=set)
    material: set[str] = field(default_factory=set)
    xmodel: set[str] = field(default_factory=set)
    fx: set[str] = field(default_factory=set)
    fx_key: set[str] = field(default_factory=set)
    deps: set[str] = field(default_factory=set)
    # (kind, name) -> maps named by an == "nazi_zombie_*" guard on every line making that reference.
    guards: dict[tuple[str, str], set[str]] = field(default_factory=dict)

    def kinds(self) -> dict[str, set[str]]:
        return {k: getattr(self, k) for k in (*CLOSURE_KINDS, *ADVISORY_KINDS)}


def extract_script_refs(text: str) -> FileRefs:
    """Asset references a GSC/CSC file makes (string-built names such as "hud_chalk_" + n are skipped)."""
    code = strip_comments(text)
    no_strings = strip_strings(code)
    refs = FileRefs()
    refs.animtree = {m.group(1).lower() for m in ANIMTREE_RE.finditer(code)}
    refs.xanim = {m.group(1).lower() for m in XANIM_RE.finditer(no_strings)}
    refs.weapon = {m.group(1).lower() for m in WEAPON_REF_RE.finditer(code)}
    refs.material = {m.group(1).lower() for m in MATERIAL_REF_RE.finditer(code)}
    refs.xmodel = {m.group(1).lower() for m in XMODEL_REF_RE.finditer(code)}
    refs.fx = {m.group(1).replace("\\", "/").lower() for m in LOADFX_RE.finditer(code)}
    refs.fx_key = {m.group(1).lower() for m in FX_KEY_READ_RE.finditer(code)}
    refs.deps = {
        m.group(1).replace("\\", "/").lower() + (".csc" if m.group(1).lower().startswith("clientscripts") else ".gsc")
        for m in SCRIPT_DEP_RE.finditer(no_strings)
    }
    unguarded: set[tuple[str, str]] = set()
    for line in code.splitlines():
        line_maps = {m.group(1).lower() for m in MAP_GUARD_RE.finditer(line)}
        line_refs = [("weapon", m.group(1).lower()) for m in WEAPON_REF_RE.finditer(line)]
        line_refs += [("material", m.group(1).lower()) for m in MATERIAL_REF_RE.finditer(line)]
        line_refs += [("xmodel", m.group(1).lower()) for m in XMODEL_REF_RE.finditer(line)]
        line_refs += [("fx", m.group(1).replace("\\", "/").lower()) for m in LOADFX_RE.finditer(line)]
        for key in line_refs:
            if not line_maps:
                unguarded.add(key)
            elif key not in unguarded:
                refs.guards[key] = refs.guards.get(key, set()) | line_maps
    for key in unguarded:
        refs.guards.pop(key, None)
    return refs


def extract_menu_refs(text: str) -> FileRefs:
    refs = FileRefs()
    code = strip_comments(text)
    refs.material = {
        m.group(1).lower() for m in MENU_MATERIAL_RE.finditer(code) if not m.group(1).lower().startswith(("@", "$"))
    }
    return refs


def extract_refs(relpath: str, text: str) -> FileRefs | None:
    low = relpath.lower()
    if low.endswith((".gsc", ".csc")):
        return extract_script_refs(text)
    if low.endswith(".menu"):
        return extract_menu_refs(text)
    return None


def parse_atr(text: str) -> tuple[set[str], set[str]]:
    """(branch nodes, leaf xanims) of an animtree. A node followed by '{' is a branch."""
    tokens = re.findall(r"[{}]|[A-Za-z_][A-Za-z0-9_]*(?:\s*:\s*[A-Za-z_ \t]+)?", strip_comments(text))
    names: list[str | None] = []
    for tok in tokens:
        if tok in "{}":
            names.append(tok)
        else:
            names.append(tok.split(":", 1)[0].strip().lower())
    branches: set[str] = set()
    leaves: set[str] = set()
    for i, tok in enumerate(names):
        if tok in ("{", "}"):
            continue
        if i + 1 < len(names) and names[i + 1] == "{":
            branches.add(tok)
        else:
            leaves.add(tok)
    return branches, leaves


def map_scope_from_name(relpath: str) -> tuple[str, ...] | None:
    """The single stock map a per-map staged script belongs to, by its file name."""
    stem = Path(relpath).stem.lower()
    for map_name, slug in STOCK_MAP_SLUGS.items():
        if stem == map_name or stem.startswith(map_name + "_") or stem.endswith("_" + slug):
            return (map_name,)
    return None


def compute_map_scopes(refs: dict[str, FileRefs], maps: tuple[str, ...] = STOCK_MAPS) -> dict[str, tuple[str, ...]]:
    """Which stock maps load each staged script.

    With staged map entry scripts (maps/<map>.gsc) present, follows maps\\x:: and #include
    references from each entry. Scripts no entry reaches (and every script when no entry is
    staged) fall back to their file-name map, else all four maps.
    """
    scopes: dict[str, set[str]] = {rel: set() for rel in refs}
    lower_index = {rel.lower(): rel for rel in refs}
    entries = [m for m in maps if f"maps/{m}.gsc" in lower_index]
    for map_name in entries:
        seen: set[str] = set()
        stack = [lower_index[f"maps/{map_name}.gsc"]]
        while stack:
            rel = stack.pop()
            if rel in seen:
                continue
            seen.add(rel)
            scopes[rel].add(map_name)
            for dep in refs[rel].deps:
                target = lower_index.get(dep)
                if target is not None and target not in seen:
                    stack.append(target)
    out: dict[str, tuple[str, ...]] = {}
    for rel, found in scopes.items():
        if found:
            out[rel] = tuple(m for m in maps if m in found)
        else:
            out[rel] = map_scope_from_name(rel) or tuple(maps)
    return out


# --------------------------------------------------------------------------------------
# Stock zone inventory
# --------------------------------------------------------------------------------------


def stock_zone_names(map_name: str, zone_dir: Path) -> list[str]:
    """Stock fastfiles a solo map loads, in load order (later zones override earlier ones)."""
    candidates = ["code_post_gfx.ff", "patch.ff", "common.ff", f"{map_name}.ff", f"{map_name}_patch.ff"]
    return [name for name in candidates if (zone_dir / name).is_file()]


class ZoneReader:
    """Lazily decompresses stock zones and indexes their null-terminated name strings."""

    TOKEN_RE = re.compile(rb"([A-Za-z0-9_/.\-]{2,160})\x00")

    def __init__(self, zone_dir: Path) -> None:
        self.zone_dir = zone_dir
        self._blobs: dict[str, bytes] = {}
        self._tokens: dict[str, set[bytes]] = {}
        self._quoted: dict[str, set[str]] = {}

    def blob(self, zone: str) -> bytes:
        if zone not in self._blobs:
            data = (self.zone_dir / zone).read_bytes()
            if len(data) < 12 or not data.startswith(b"IWff"):
                raise ValueError(f"Not a valid WaW fastfile: {self.zone_dir / zone}")
            self._blobs[zone] = zlib.decompress(data[12:])
        return self._blobs[zone]

    def tokens(self, zone: str) -> set[bytes]:
        if zone not in self._tokens:
            self._tokens[zone] = {t.lower() for t in self.TOKEN_RE.findall(self.blob(zone))}
        return self._tokens[zone]

    def rawfile(self, zone: str, name: str) -> bytes | None:
        data = self.blob(zone)
        needle = name.encode("ascii") + b"\x00"
        idx = data.find(needle)
        while idx != -1:
            if idx == 0 or not re.match(rb"[A-Za-z0-9_/.\-]", data[idx - 1 : idx]):
                end = data.find(b"\x00", idx + len(needle))
                if end != -1:
                    return data[idx + len(needle) : end]
            idx = data.find(needle, idx + 1)
        return None

    def quoted(self, zone: str) -> set[str]:
        if zone not in self._quoted:
            found = re.findall(rb'"([A-Za-z0-9_/.\\-]{2,160})"', self.blob(zone))
            self._quoted[zone] = {q.decode("ascii").replace("\\", "/").lower() for q in found}
        return self._quoted[zone]

    def fx_keys(self, zone: str) -> set[str]:
        return {m.decode("ascii").lower() for m in FX_KEY_DEF_RE.findall(self.blob(zone))}


def _stock_candidates(kind: str, name: str) -> list[bytes]:
    if kind == "animtree":
        return [f"animtrees/{name}.atr".encode()]
    if kind == "weapon":
        return [name.encode(), f"sp/{name}".encode()]
    return [name.encode()]


def build_stock_inventory(
    zone_dir: Path,
    candidates: dict[str, set[str]],
    maps: tuple[str, ...] = STOCK_MAPS,
) -> dict:
    """Fixture-shaped inventory of which candidate names each map's stock zones carry.

    Records, per map, the zones read, every candidate name present (by kind), the stock
    animtrees' branch/leaf nodes (from the highest-priority zone carrying each .atr), and the
    level._effect keys stock scripts assign.
    """
    reader = ZoneReader(zone_dir)
    inventory: dict = {"schema": STOCK_INVENTORY_SCHEMA, "maps": {}}
    for map_name in maps:
        zones = stock_zone_names(map_name, zone_dir)
        entry: dict = {"zones": zones}
        for kind in (*CLOSURE_KINDS, *BOX_INVENTORY_KINDS):
            present = []
            for name in sorted(candidates.get(kind, set())):
                if any(c.lower() in reader.tokens(z) for z in zones for c in _stock_candidates(kind, name)):
                    present.append(name)
            entry[kind] = present
        nodes: dict[str, dict[str, list[str]]] = {}
        for tree in entry["animtree"]:
            for zone in reversed(zones):
                text = reader.rawfile(zone, f"animtrees/{tree}.atr")
                if text is not None:
                    branches, leaves = parse_atr(text.decode("latin1"))
                    wanted_anims = candidates.get("xanim", set())
                    nodes[tree] = {
                        "zone": zone,
                        "branches": sorted(branches & wanted_anims),
                        "leaves": sorted(leaves & wanted_anims),
                    }
                    break
        entry["animtree_nodes"] = nodes
        fx_keys: set[str] = set()
        for zone in zones:
            fx_keys |= reader.fx_keys(zone)
        wanted = candidates.get("fx_key", set())
        entry["fx_key"] = sorted(fx_keys & wanted) if wanted else sorted(fx_keys)
        # Candidate names the map's own stock scripts quote: a stock-derived script inherits those
        # references (often on stock code paths the map never runs), so they are not our regressions.
        all_names = set().union(*(candidates.get(k, set()) for k in CLOSURE_KINDS))
        quoted: set[str] = set()
        for zone in zones:
            quoted |= reader.quoted(zone)
        entry["stock_script_mentions"] = sorted(all_names & quoted)
        inventory["maps"][map_name] = entry
    return inventory


def load_stock_inventory(path: Path = STOCK_ASSETS_FIXTURE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------------------
# Asset closure
# --------------------------------------------------------------------------------------


def collect_refs(files: dict[str, str]) -> dict[str, FileRefs]:
    out: dict[str, FileRefs] = {}
    for rel in sorted(files):
        refs = extract_refs(rel, files[rel])
        if refs is not None:
            out[rel] = refs
    return out


def union_candidates(refs: dict[str, FileRefs]) -> dict[str, set[str]]:
    union: dict[str, set[str]] = {k: set() for k in (*CLOSURE_KINDS, *ADVISORY_KINDS)}
    for file_refs in refs.values():
        for kind, names in file_refs.kinds().items():
            union[kind] |= names
    return union


def audit_asset_closure(
    files: dict[str, str],
    mod_assets: dict[str, set[str]],
    iwd_members: set[str],
    stock_inventory: dict,
    mod_animtrees: dict[str, str] | None = None,
    maps: tuple[str, ...] = STOCK_MAPS,
    owned: set[str] | None = None,
) -> dict:
    """Resolve every script/menu asset reference against mod.ff, the .iwd, or each loading map's stock zones.

    ``mod_animtrees`` maps animtree name -> staged .atr text (mod-owned trees). A ``%name`` resolves
    when it is a node of an animtree the file uses; a leaf also needs its xanim asset. Missing
    closure kinds fail the audit; ``fx_key`` gaps are reported as advisories.

    ``owned`` names the mod-owned relpaths (default: every file). In a stock-derived file, a
    reference the map's own stock scripts also make is reported as ``inherited`` instead of
    missing. A reference on a line guarded by ``== "nazi_zombie_<map>"`` only needs that map.
    """
    refs = collect_refs(files)
    scopes = compute_map_scopes(refs, maps)
    iwd_weapons = {
        m.lower()[len("weapons/sp/") :] for m in iwd_members if m.lower().startswith("weapons/sp/")
    }
    mod_trees: dict[str, tuple[set[str], set[str]]] = {
        name.lower(): parse_atr(text) for name, text in (mod_animtrees or {}).items()
    }
    stock_maps = stock_inventory.get("maps", {})

    def in_mod(kind: str, name: str) -> bool:
        if name in mod_assets.get(kind, set()):
            return True
        return kind == "weapon" and name in iwd_weapons

    def in_stock(kind: str, name: str, map_name: str) -> bool:
        return name in set(stock_maps.get(map_name, {}).get(kind, []))

    def tree_nodes(tree: str, map_name: str) -> tuple[set[str], set[str]] | None:
        if tree in mod_trees and tree in mod_assets.get("animtree", set()):
            return mod_trees[tree]
        node = stock_maps.get(map_name, {}).get("animtree_nodes", {}).get(tree)
        if node is None:
            return None
        return set(node.get("branches", [])), set(node.get("leaves", []))

    def inherited(name: str, map_name: str) -> bool:
        return name in set(stock_maps.get(map_name, {}).get("stock_script_mentions", []))

    missing: list[dict] = []
    advisories: list[dict] = []
    inherited_refs: list[dict] = []
    counts = {"references": 0, "resolved_mod": 0, "resolved_stock": 0, "inherited": 0, "missing": 0}

    for rel in sorted(refs):
        file_refs = refs[rel]
        file_scope = scopes[rel]
        stock_derived = owned is not None and rel not in owned
        for kind in CLOSURE_KINDS:
            for name in sorted(file_refs.kinds()[kind]):
                counts["references"] += 1
                guard = file_refs.guards.get((kind, name))
                scope = tuple(m for m in file_scope if guard is None or m in guard)
                if kind == "xanim":
                    bad_maps = []
                    via_mod = True
                    for map_name in scope:
                        trees = [tree_nodes(t, map_name) for t in sorted(file_refs.animtree)]
                        branch = any(t is not None and name in t[0] for t in trees)
                        leaf = any(t is not None and name in t[1] for t in trees)
                        if branch:
                            continue
                        if not leaf:
                            bad_maps.append(map_name)
                            continue
                        if in_mod("xanim", name):
                            continue
                        via_mod = False
                        if not in_stock("xanim", name, map_name):
                            bad_maps.append(map_name)
                    reason = "xanim not in mod.ff, stock zones, or a used animtree"
                else:
                    if in_mod(kind, name):
                        counts["resolved_mod"] += 1
                        continue
                    via_mod = False
                    bad_maps = [m for m in scope if not in_stock(kind, name, m)]
                    reason = f"{kind} not in mod.ff/{'.iwd' if kind == 'weapon' else 'mod.csv'} or stock zones"
                if bad_maps and stock_derived and all(inherited(name, m) for m in bad_maps):
                    counts["inherited"] += 1
                    inherited_refs.append({"file": rel, "kind": kind, "name": name, "maps": bad_maps})
                elif bad_maps:
                    counts["missing"] += 1
                    missing.append({"file": rel, "kind": kind, "name": name, "maps": bad_maps, "reason": reason})
                elif via_mod:
                    counts["resolved_mod"] += 1
                else:
                    counts["resolved_stock"] += 1
        for name in sorted(file_refs.fx_key):
            absent = [m for m in file_scope if name not in set(stock_maps.get(m, {}).get("fx_key", []))]
            if absent:
                advisories.append({"file": rel, "kind": "fx_key", "name": name, "maps": absent})

    return {
        "status": "pass" if not missing else "fail",
        "counts": counts,
        "missing": missing,
        "advisories": advisories,
        "inherited": inherited_refs,
        "scanned_files": len(refs),
    }


# --------------------------------------------------------------------------------------
# Mystery Box union: every import's references on its map (Base Zombies ADR-0012)
# --------------------------------------------------------------------------------------

BOX_REF_KINDS = ("xmodel", "xanim", "material", "fx")
# Names an import resolves only at run time, against whatever zones are loaded: the linker never pulls them
# into mod.ff with the weapon, so they are checked for every import, linked or not (#286). engine_material is a
# HUD material the engine names itself (box_weapons.engine_materials); sound is every alias the weapon file
# plays, notetrack aliases included.
BOX_RUNTIME_KINDS = ("engine_material", "sound")
# The stock-inventory kind each runtime kind resolves against.
BOX_RUNTIME_INVENTORY_KIND = {"engine_material": "material", "sound": "sound"}


def box_weapon_refs(weapon_texts: dict[str, str]) -> dict[str, dict[str, list[str]]]:
    """Each box import's xmodel, xanim, material and fx references from its weapon file text, and the names it
    resolves at run time (``BOX_RUNTIME_KINDS``)."""
    import box_weapons

    out: dict[str, dict[str, list[str]]] = {}
    for weapon in (*box_weapons.all_import_weapons(), box_weapons.MONKEY_WEAPON):
        text = weapon_texts.get(weapon)
        if text is None:
            continue
        refs = box_weapons.weapon_file_refs(text)
        # The linked copy is zero-FX: only FX every Stock Map loads survive (build_mod.clone_zero_fx_weapon_file).
        refs["fx"] = {fx for fx in refs["fx"] if fx in _all_maps_fx()}
        refs["engine_material"] = box_weapons.engine_materials(weapon, text)
        refs["sound"] = box_weapons.weapon_runtime_sounds(text)
        if weapon == box_weapons.MONKEY_WEAPON:
            refs["sound"] -= set(box_weapons.MONKEY_UNPLAYED_SOUNDS)
        out[weapon] = {kind: sorted(refs[kind]) for kind in (*BOX_REF_KINDS, *BOX_RUNTIME_KINDS)}
    return out


def _all_maps_fx() -> frozenset[str]:
    import build_mod

    return frozenset(fx.lower() for fx in build_mod.VERIFIED_ALL_4_MAP_FX)


def add_box_candidates(candidates: dict[str, set[str]], box_refs: dict[str, dict[str, list[str]]]) -> dict[str, set[str]]:
    """Adds every import's references, and the approved stock FX, to the names the inventory probes."""
    import box_weapons

    candidates.setdefault("fx", set()).update((*box_weapons.BOX_STOCK_FX, *box_weapons.MONKEY_FX))
    for refs in box_refs.values():
        for kind in BOX_REF_KINDS:
            candidates.setdefault(kind, set()).update(refs.get(kind, []))
        for kind, inventory_kind in BOX_RUNTIME_INVENTORY_KIND.items():
            candidates.setdefault(inventory_kind, set()).update(refs.get(kind, []))
    return candidates


def audit_box_weapon_closure(
    box_refs: dict[str, dict[str, list[str]]],
    mod_assets: dict[str, set[str]],
    stock_inventory: dict,
    maps: tuple[str, ...] = STOCK_MAPS,
    mod_sound_aliases: set[str] | None = None,
) -> dict:
    """Every import resolves on the map that imports it.

    A linked import (``box_weapons.linked_weapons()``) carries the references its weapon file names into
    mod.ff: the linker pulls them in and fails the build on a missing one. An import precached from the
    map's own zone (``BOX_IN_ZONE``) must find each one in mod.ff or that map's stock zones. A missing one
    fails: the gun would show a default model, a frozen viewmodel or an invisible effect.

    The names an import resolves only at run time (``BOX_RUNTIME_KINDS``) are checked for every import,
    linked or not: each must be in mod.ff (a ``mod.csv`` material, or an alias in ``mod_sound_aliases``,
    the staged alias files) or in that map's stock zones. A missing HUD material prints ``Could not load
    material`` and draws a flat placeholder (#286); a missing alias is a silent sound. ``mod_sound_aliases=None`` skips
    the sound check (no staged alias files to read).
    """
    import box_weapons

    stock_maps = stock_inventory.get("maps", {})
    missing: list[dict] = []
    checked = 0
    for map_name in maps:
        stock = stock_maps.get(map_name, {})
        for weapon in (*box_weapons.import_weapons(map_name), *box_weapons.equipment_imports(map_name)):
            refs = box_refs.get(weapon)
            if refs is None:
                missing.append({"map": map_name, "weapon": weapon, "kind": "weapon", "name": weapon})
                continue
            wanted: list[tuple[str, str, set[str]]] = []
            if weapon in box_weapons.linked_weapons():
                checked += 1
            else:
                wanted += [(kind, kind, mod_assets.get(kind, set())) for kind in BOX_REF_KINDS]
            wanted.append(("engine_material", "material", mod_assets.get("material", set())))
            if mod_sound_aliases is not None:
                wanted.append(("sound", "sound", mod_sound_aliases))
            for kind, inventory_kind, in_mod in wanted:
                stock_names = set(stock.get(inventory_kind, []))
                for name in refs.get(kind, []):
                    checked += 1
                    if name in in_mod or name in stock_names:
                        continue
                    missing.append({"map": map_name, "weapon": weapon, "kind": kind, "name": name})
    return {"status": "pass" if not missing else "fail", "checked": checked, "missing": missing}


def staged_sound_aliases(files: dict[str, str]) -> set[str]:
    """Alias names the staged ``soundaliases/*.csv`` files give mod.ff (first column, header and comments skipped)."""
    names: set[str] = set()
    for rel, text in files.items():
        low = rel.lower()
        if not (low.startswith("soundaliases/") and low.endswith(".csv")):
            continue
        for line in text.splitlines():
            name = line.split(",", 1)[0].strip().lower()
            if name and name != "name" and not name.startswith(("#", "//")):
                names.add(name)
    return names


# --------------------------------------------------------------------------------------
# Staged-directory helpers and the dist manifest
# --------------------------------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_staged_text_files(stage_dir: Path) -> dict[str, str]:
    """Every audited text file under the staged mod directory, keyed by posix relpath."""
    files: dict[str, str] = {}
    for path in sorted(stage_dir.rglob("*")):
        if path.is_file() and path.suffix.lower() in AUDITED_TEXT_SUFFIXES:
            files[path.relative_to(stage_dir).as_posix()] = path.read_text(encoding="latin1")
    return files


def staged_weapon_texts(stage_dir: Path) -> dict[str, str]:
    weapons_dir = stage_dir / "weapons" / "sp"
    if not weapons_dir.is_dir():
        return {}
    return {p.name.lower(): p.read_text(encoding="latin1") for p in sorted(weapons_dir.iterdir()) if p.is_file()}


def staged_mod_animtrees(stage_dir: Path) -> dict[str, str]:
    tree_dir = stage_dir / "animtrees"
    if not tree_dir.is_dir():
        return {}
    return {p.stem.lower(): p.read_text(encoding="latin1") for p in sorted(tree_dir.glob("*.atr"))}


def iwd_member_hashes(iwd_path: Path) -> list[dict]:
    with ZipFile(iwd_path, "r") as archive:
        return [
            {"path": info.filename, "size": info.file_size, "sha256": sha256_bytes(archive.read(info.filename))}
            for info in sorted(archive.infolist(), key=lambda i: i.filename)
            if not info.is_dir()
        ]


def fastfile_inputs(stage_dir: Path, entries: list[tuple[str, str]]) -> list[dict]:
    """Every mod.csv entry with the SHA-256 of its staged source file when the stage holds one."""
    out: list[dict] = []
    for kind, name in entries:
        if kind in ("rawfile", "menufile"):
            candidate = stage_dir / name
        elif kind == "weapon":
            candidate = stage_dir / "weapons" / name
        else:
            candidate = None
        item: dict = {"type": kind, "name": name}
        if candidate is not None and candidate.is_file():
            item["sha256"] = sha256_file(candidate)
        out.append(item)
    return out


def audit_streamed_sounds(stage_dir: Path) -> dict:
    """Every staged wav under ``sound/`` (packed into waw_gauntlet.iwd and streamed) must look like a retail
    streamed wav: its size equal to its RIFF length and a format the engine streams (#281). A wav off by a
    byte prints ``Invalid file (incorrect length)`` in game and plays nothing."""
    import streamed_wav

    sound_dir = stage_dir / "sound"
    wavs = sorted(p for p in sound_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".wav") if sound_dir.is_dir() else []
    findings = []
    for path in wavs:
        problems = streamed_wav.streamed_wav_problems(path.read_bytes())
        if problems:
            findings.append({"file": path.relative_to(stage_dir).as_posix(), "problems": problems})
    return {"status": "fail" if findings else "pass", "checked": len(wavs), "findings": findings}


def run_staged_audits(
    stage_dir: Path,
    profile: str,
    allowed_fx: set[str] | frozenset[str],
    stock_inventory: dict,
    iwd_members: set[str] | None = None,
    owned: set[str] | None = None,
) -> dict:
    """All pre-link audits for one staged profile. ``status`` is ``fail`` when any check fails."""
    files = read_staged_text_files(stage_dir)
    csv_text = files.get("mod.csv", "")
    entries = parse_mod_csv(csv_text)
    if iwd_members is None:
        iwd_members = {rel for rel in files if rel.lower().startswith("weapons/sp/")}
        weapons_dir = stage_dir / "weapons" / "sp"
        if weapons_dir.is_dir():
            iwd_members |= {f"weapons/sp/{p.name}" for p in weapons_dir.iterdir() if p.is_file()}
    forbidden = audit_forbidden_symbols(files, owned) if profile == "release" else []
    forbidden_status = "pass" if not forbidden else "fail"
    if profile != "release":
        forbidden_status = "not_applicable"
    import box_weapons

    # Linked weapons as the linker reads them: the box imports' link-only zero-FX copies win over the
    # .iwd copies of the same name in weapons/sp (Base Zombies ADR-0012).
    weapon_texts = {**staged_weapon_texts(stage_dir), **staged_weapon_texts(stage_dir / box_weapons.BOX_LINK_DIR)}
    zero_fx = audit_zero_fx(entries, weapon_texts, allowed_fx, (*box_weapons.BOX_STOCK_FX, *box_weapons.MONKEY_FX))
    box_refs = box_weapon_refs(weapon_texts) or stock_inventory.get("box_weapon_refs", {})
    box_closure = audit_box_weapon_closure(
        box_refs, mod_csv_assets(entries), stock_inventory, mod_sound_aliases=staged_sound_aliases(files)
    )
    closure = audit_asset_closure(
        {rel: text for rel, text in files.items() if rel.lower().endswith((".gsc", ".csc", ".menu"))},
        mod_csv_assets(entries),
        iwd_members,
        stock_inventory,
        mod_animtrees=staged_mod_animtrees(stage_dir),
        owned=owned,
    )
    sounds = audit_streamed_sounds(stage_dir)
    statuses = (forbidden_status, zero_fx["status"], closure["status"], box_closure["status"], sounds["status"])
    return {
        "status": "fail" if "fail" in statuses else "pass",
        "forbidden_symbols": {"status": forbidden_status, "findings": forbidden},
        "zero_fx": zero_fx,
        "asset_closure": closure,
        "box_weapon_closure": box_closure,
        "streamed_sounds": sounds,
        "stock_inventory_source": stock_inventory.get("source", "fixture"),
    }


def audit_precache_entries(stage_dir: Path, steam_game: Path | None, tools_root: Path | None) -> dict:
    """Per-root ``MAX_PRECACHE_ENTRIES`` stack audit of one staged profile on all four maps (#426).

    ``status`` is ``fail`` when a map's simulated peak passes ``precache_stack.AUDIT_PEAK_MAX`` (896) or a
    staged script compiled under a stock root references a ``_bz_*`` / ``_gauntlet_*`` module, and
    ``not_applicable`` without the installed stock zones. See ``scripts/precache_stack.py``.
    """
    import precache_stack

    return precache_stack.audit_stage(stage_dir, steam_game, tools_root)


def audit_failure_summary(audits: dict, limit: int = 12) -> str:
    lines: list[str] = []
    for item in audits["forbidden_symbols"]["findings"][:limit]:
        lines.append(f"  test symbol {item['match']!r} in {item['file']}:{item['line']}")
    fx = audits["zero_fx"]
    for name in fx["fx_entries"][:limit]:
        lines.append(f"  fx entry in mod.csv: {name}")
    for item in fx["weapon_fx_outside_stock_set"][:limit]:
        lines.append(f"  weapon {item['weapon']} {item['field']} adds fx {item['fx']}")
    for item in audits["asset_closure"]["missing"][:limit]:
        lines.append(f"  missing {item['kind']} {item['name']!r} ({item['file']}) on {', '.join(item['maps'])}")
    for item in audits.get("box_weapon_closure", {}).get("missing", [])[:limit]:
        lines.append(f"  box weapon {item['weapon']} on {item['map']}: missing {item['kind']} {item['name']!r}")
    for item in audits.get("streamed_sounds", {}).get("findings", [])[:limit]:
        lines.append(f"  streamed wav {item['file']}: {'; '.join(item['problems'])}")
    for item in audits.get("precache_entries", {}).get("findings", [])[:limit]:
        lines.append(f"  precache stack: {item}")
    return "\n".join(lines)


def build_manifest(
    profile: str,
    mod_name: str,
    version_id: str,
    stage_dir: Path,
    mod_ff: Path,
    iwd: Path,
    audits: dict,
) -> dict:
    """Deterministic dist manifest. build_id is a digest of the profile and both artifacts' bytes."""
    entries = parse_mod_csv((stage_dir / "mod.csv").read_text(encoding="latin1"))
    artifacts = {
        "mod.ff": {"size": mod_ff.stat().st_size, "sha256": sha256_file(mod_ff)},
        iwd.name: {"size": iwd.stat().st_size, "sha256": sha256_file(iwd)},
    }
    build_id = sha256_bytes(
        json.dumps({"profile": profile, "artifacts": artifacts}, sort_keys=True).encode("ascii")
    )
    return {
        "schema": MANIFEST_SCHEMA,
        "mod": mod_name,
        "profile": profile,
        "build_id": build_id,
        "version": version_id,
        "artifacts": artifacts,
        "iwd_members": iwd_member_hashes(iwd),
        "fastfile_inputs": fastfile_inputs(stage_dir, entries),
        "audits": audits,
    }


def write_json(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def box_weapon_texts(stage_dir: Path, steam_game: Path, tools_root: Path) -> dict[str, str]:
    """Weapon files as the game resolves them under fs_game: staged .iwd copies, then main/iw_*.iwd, then raw/."""
    texts: dict[str, str] = {}
    raw = tools_root / "raw" / "weapons" / "sp"
    if raw.is_dir():
        for path in raw.iterdir():
            if path.is_file():
                texts[path.name.lower()] = path.read_text(encoding="latin1")
    main_dir = steam_game / "main"
    if main_dir.is_dir():
        for iwd in sorted(main_dir.glob("iw_*.iwd")):
            with ZipFile(iwd) as archive:
                for name in archive.namelist():
                    norm = name.replace("\\", "/")
                    if norm.startswith("weapons/sp/") and not norm.endswith("/"):
                        texts[norm[len("weapons/sp/"):].lower()] = archive.read(name).decode("latin1")
    texts.update(staged_weapon_texts(stage_dir))
    return texts


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_mod

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage-dir", type=Path, default=build_mod.DEFAULT_TOOLS_ROOT / "mods" / build_mod.MOD_NAME)
    parser.add_argument("--steam-game", type=Path, default=build_mod.DEFAULT_STEAM_GAME)
    parser.add_argument("--fixture", type=Path, default=STOCK_ASSETS_FIXTURE)
    parser.add_argument(
        "--refresh-stock-inventory",
        action="store_true",
        help="Probe the installed stock zones for every reference in --stage-dir and mod/ and rewrite --fixture.",
    )
    args = parser.parse_args(argv)

    if not args.refresh_stock_inventory:
        parser.error("nothing to do: pass --refresh-stock-inventory")
    zone_dir = args.steam_game / "zone" / "english"
    if not zone_dir.is_dir():
        print(f"ERROR: stock zone directory missing: {zone_dir}", file=sys.stderr)
        return 1
    files = read_staged_text_files(args.stage_dir) if args.stage_dir.is_dir() else {}
    for path in sorted((REPO_ROOT / "mod").rglob("*")):
        if path.is_file() and path.suffix.lower() in (".gsc", ".csc", ".menu"):
            files.setdefault(path.relative_to(REPO_ROOT / "mod").as_posix(), path.read_text(encoding="latin1"))
    candidates = union_candidates(collect_refs(files))
    box_refs = box_weapon_refs(box_weapon_texts(args.stage_dir, args.steam_game, build_mod.DEFAULT_TOOLS_ROOT))
    add_box_candidates(candidates, box_refs)
    inventory = build_stock_inventory(zone_dir, candidates)
    inventory["box_weapon_refs"] = box_refs
    write_json(args.fixture, inventory)
    print(f"Wrote {args.fixture} ({sum(len(v) for v in candidates.values())} candidate names)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
