#!/usr/bin/env python3
"""Fingerprint a World at War install and its deployed waw_gauntlet mod for co-op parity checks (#131).

Zero dependencies (Python 3 standard library). It only reads: nothing is uploaded, and the one
file it can write is the ``--out`` report. Each player runs it on their own machine and shares the
``--paste`` block (full hashes, no folder paths) or the JSON report; ``--diff`` then lists every
file that differs between two installs and accepts either form.
The Windows twin is ``scripts/preflight_fingerprint.ps1``, which writes the same report shape.

Hashed (SHA-256):
  game/CoDWaW.exe
  zone/<lang>/nazi_zombie_*.ff, localized_nazi_zombie_*.ff, *_patch.ff, patch.ff,
  zone/<lang>/common*.ff, code_post_gfx*.ff
  mod/mod.ff, mod/waw_gauntlet.iwd   (from <appdata>/mods/waw_gauntlet/)
  main/iw_*.iwd, main/localized_*.iwd (only with --include-main-iwds; slower)
Listed, not hashed ("layout"): zone language folders, main/*.iwd names, loose asset folders in the
game folder, and unexpected files in the deployed mod folder.

Examples:
  python3 scripts/preflight_fingerprint.py --label host --paste
  python3 scripts/preflight_fingerprint.py --label host --out host.json
  python3 scripts/preflight_fingerprint.py --diff host.json client.txt
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import platform
import re
import sys
from pathlib import Path

REPORT_SCHEMA = 1
TOOL_NAME = "waw_gauntlet-preflight-fingerprint"
MOD_NAME = "waw_gauntlet"
ZONE_PATTERNS = (
    "nazi_zombie_*.ff",
    "localized_nazi_zombie_*.ff",
    "*_patch.ff",
    "patch.ff",
    "common*.ff",
    "code_post_gfx*.ff",
)
MAIN_IWD_PATTERNS = ("iw_*.iwd", "localized_*.iwd")
# Files every compatible install must have; absent ones are listed under "missing".
REQUIRED_KEYS = (
    "game/CoDWaW.exe",
    "zone/{lang}/common.ff",
    "zone/{lang}/code_post_gfx.ff",
    "zone/{lang}/nazi_zombie_prototype.ff",
    "zone/{lang}/nazi_zombie_asylum.ff",
    "zone/{lang}/nazi_zombie_sumpf.ff",
    "zone/{lang}/nazi_zombie_factory.ff",
    "zone/{lang}/nazi_zombie_asylum_patch.ff",
    "zone/{lang}/nazi_zombie_sumpf_patch.ff",
    "zone/{lang}/nazi_zombie_factory_patch.ff",
    "mod/mod.ff",
    f"mod/{MOD_NAME}.iwd",
)
# Why a zone matters, appended to its line in a diff (#123, #131).
ZONE_HINTS = {
    "nazi_zombie_sumpf_patch.ff": "only stock zone with Shi No Numa's zombie_dog animtree",
    "nazi_zombie_factory_patch.ff": "only stock zone with Der Riese's zombie_dog animtree",
    "nazi_zombie_sumpf.ff": "Shi No Numa dog xanims and the Acid/Cryo FX",
    "nazi_zombie_factory.ff": "Der Riese dog xanims and the Acid/Cryo FX",
}
# Folders that let the game load loose files a clean install does not have.
LOOSE_GAME_DIRS = ("animtrees", "fx", "maps", "mods", "raw", "weapons", "xanim")
# Written by the game itself next to the deployed mod.
MOD_RUNTIME_FILES = ("console.log", "console_mp.log", "missingasset.csv")
DEFAULT_LANG = "english"
PASTE_BEGIN = "WAW-FINGERPRINT BEGIN"
PASTE_END = "WAW-FINGERPRINT END"


def default_game_dir() -> Path:
    env = os.environ.get("WAW_GAME_DIR")
    if env:
        return Path(env)
    steam_root = Path(os.environ.get("WAW_STEAM_ROOT", Path.home() / ".local/share/Steam"))
    if sys.platform == "darwin":
        steam_root = Path(os.environ.get("WAW_STEAM_ROOT", Path.home() / "Library/Application Support/Steam"))
    return steam_root / "steamapps/common/Call of Duty World at War"


def default_appdata() -> Path:
    env = os.environ.get("WAW_APPDATA")
    if env:
        return Path(env)
    steam_root = Path(os.environ.get("WAW_STEAM_ROOT", Path.home() / ".local/share/Steam"))
    return steam_root / (
        "steamapps/compatdata/10090/pfx/drive_c/users/steamuser/AppData/Local/Activision/CoDWaW"
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, pat.lower()) for pat in patterns)


def collect_targets(game_dir: Path, appdata: Path | None, lang: str, include_main_iwds: bool) -> dict[str, Path]:
    """Report key -> file path for every file to hash (keys use forward slashes, lowercase dirs)."""
    targets: dict[str, Path] = {}
    exe = game_dir / "CoDWaW.exe"
    if exe.is_file():
        targets["game/CoDWaW.exe"] = exe
    zone_dir = game_dir / "zone" / lang
    if zone_dir.is_dir():
        for path in sorted(zone_dir.iterdir()):
            if path.is_file() and _matches(path.name, ZONE_PATTERNS):
                targets[f"zone/{lang}/{path.name}"] = path
    if include_main_iwds:
        main_dir = game_dir / "main"
        if main_dir.is_dir():
            for path in sorted(main_dir.iterdir()):
                if path.is_file() and _matches(path.name, MAIN_IWD_PATTERNS):
                    targets[f"main/{path.name}"] = path
    if appdata is not None:
        mod_dir = appdata / "mods" / MOD_NAME
        for name in ("mod.ff", f"{MOD_NAME}.iwd"):
            if (mod_dir / name).is_file():
                targets[f"mod/{name}"] = mod_dir / name
    return targets


def zone_langs(game_dir: Path) -> list[str]:
    """Language folders under zone/ that hold a common.ff."""
    zone = game_dir / "zone"
    if not zone.is_dir():
        return []
    return sorted(p.name for p in zone.iterdir() if (p / "common.ff").is_file())


def resolve_lang(game_dir: Path, lang: str) -> str:
    """``auto`` picks english when installed, else the first installed language folder."""
    if lang != "auto":
        return lang
    langs = zone_langs(game_dir)
    return DEFAULT_LANG if DEFAULT_LANG in langs or not langs else langs[0]


def collect_layout(game_dir: Path, appdata: Path | None) -> dict[str, list[str]]:
    """Names only: install differences that no hash of an expected file would show."""
    main_dir = game_dir / "main"
    layout = {
        "loose_game_dirs": [name for name in LOOSE_GAME_DIRS if (game_dir / name).is_dir()],
        "main_iwds": sorted(p.name for p in main_dir.iterdir() if p.name.lower().endswith(".iwd")) if main_dir.is_dir() else [],
        "mod_extra_files": [],
        "zone_langs": zone_langs(game_dir),
    }
    if appdata is not None:
        mod_dir = appdata / "mods" / MOD_NAME
        expected = {"mod.ff", f"{MOD_NAME}.iwd", *MOD_RUNTIME_FILES}
        layout["mod_extra_files"] = sorted(
            rel for rel in (p.relative_to(mod_dir).as_posix() for p in mod_dir.rglob("*") if p.is_file())
            if rel.lower() not in expected
        ) if mod_dir.is_dir() else []
    return layout


def files_digest(files: dict[str, dict]) -> str:
    return hashlib.sha256(
        "\n".join(f"{k} {v['sha256']}" for k, v in sorted(files.items())).encode("utf-8")
    ).hexdigest()


def build_report(
    game_dir: Path,
    appdata: Path | None,
    lang: str = "auto",
    label: str = "",
    include_main_iwds: bool = False,
) -> dict:
    lang = resolve_lang(game_dir, lang)
    targets = collect_targets(game_dir, appdata, lang, include_main_iwds)
    files = {key: {"size": path.stat().st_size, "sha256": sha256_file(path)} for key, path in sorted(targets.items())}
    required = [key.format(lang=lang) for key in REQUIRED_KEYS]
    return {
        "schema": REPORT_SCHEMA,
        "tool": TOOL_NAME,
        "label": label,
        "platform": f"{platform.system()} {platform.release()}".strip(),
        "lang": lang,
        "roots": {"game": str(game_dir), "appdata": str(appdata) if appdata is not None else ""},
        "files": files,
        "missing": [key for key in required if key not in files],
        "layout": collect_layout(game_dir, appdata),
        "digest": files_digest(files),
    }


def diff_reports(a: dict, b: dict) -> dict:
    """Keys only in one report, keys whose hash differs, and how many match."""
    fa, fb = a.get("files", {}), b.get("files", {})
    only_a = sorted(set(fa) - set(fb))
    only_b = sorted(set(fb) - set(fa))
    changed = sorted(
        key for key in set(fa) & set(fb) if str(fa[key].get("sha256", "")).lower() != str(fb[key].get("sha256", "")).lower()
    )
    same = len(set(fa) & set(fb)) - len(changed)
    # Advisory: reports from before "layout" existed have nothing to compare.
    la, lb = a.get("layout"), b.get("layout")
    layout = sorted(key for key in set(la) | set(lb) if la.get(key, []) != lb.get(key, [])) if la and lb else []
    return {
        "only_a": only_a, "only_b": only_b, "changed": changed, "same": same, "layout": layout,
        "identical": not (only_a or only_b or changed),
    }


def format_paste(report: dict) -> str:
    """Plain-text block to paste into chat: full hashes, no folder paths."""
    lines = [PASTE_BEGIN, f"schema {report['schema']}"]
    for key in ("label", "platform", "lang"):
        lines.append(f"{key} {report.get(key, '')}".rstrip())
    for key, info in sorted(report["files"].items()):
        lines.append(f"file {info['sha256']} {info['size']} {key}")
    for key in report["missing"]:
        lines.append(f"missing {key}")
    for name, values in sorted(report["layout"].items()):
        lines.append(f"layout {name}=" + "|".join(values))
    lines += [f"digest {report['digest']}", PASTE_END]
    return "\n".join(lines)


def parse_paste(text: str) -> dict:
    """Read a ``--paste`` block back; a truncated or edited block fails its digest check."""
    lines = [re.sub(r"^[\s>`]+", "", line).rstrip() for line in text.splitlines()]
    if PASTE_BEGIN not in lines or PASTE_END not in lines[lines.index(PASTE_BEGIN):]:
        raise ValueError(f"no complete {PASTE_BEGIN} .. {PASTE_END} block")
    start = lines.index(PASTE_BEGIN)
    report: dict = {"tool": TOOL_NAME, "files": {}, "missing": [], "layout": {}, "digest": ""}
    for line in lines[start + 1 : lines.index(PASTE_END, start)]:
        kind, _, rest = line.partition(" ")
        if kind == "file":
            parts = rest.split(" ", 2)
            if len(parts) != 3 or not parts[1].isdigit():
                raise ValueError(f"bad line: {line!r}")
            report["files"][parts[2]] = {"sha256": parts[0].lower(), "size": int(parts[1])}
        elif kind == "missing":
            report["missing"].append(rest)
        elif kind == "layout":
            name, _, values = rest.partition("=")
            report["layout"][name] = values.split("|") if values else []
        elif kind == "schema":
            if rest != str(REPORT_SCHEMA):
                raise ValueError(f"unsupported schema {rest!r}")
            report["schema"] = REPORT_SCHEMA
        elif kind in ("label", "platform", "lang", "digest"):
            report[kind] = rest
    if files_digest(report["files"]) != report["digest"]:
        raise ValueError("digest mismatch: the pasted block is truncated or edited")
    return report


def load_report(path: Path) -> dict:
    """A JSON report (``--out`` / ``-Out``) or a saved paste block."""
    # Windows PowerShell 5.1 redirection writes UTF-16.
    raw = path.read_bytes()
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    if PASTE_BEGIN in text:
        return parse_paste(text)
    report = json.loads(text)
    if not isinstance(report, dict) or not isinstance(report.get("files"), dict):
        raise ValueError(f"{path} is not a fingerprint report")
    return report


def format_report(report: dict) -> str:
    lines = [f"{TOOL_NAME} ({report.get('label') or 'unlabeled'}, {report.get('platform', '')}, lang={report['lang']})"]
    for key, info in report["files"].items():
        lines.append(f"  {info['sha256'][:16]}  {info['size']:>12}  {key}")
    if report["missing"]:
        lines.append("  MISSING: " + ", ".join(report["missing"]))
    for name, values in sorted(report["layout"].items()):
        lines.append(f"  layout {name}: " + (", ".join(values) or "none"))
    lines.append(f"  digest {report['digest']}")
    return "\n".join(lines)


def format_diff(a: dict, b: dict, result: dict) -> str:
    name_a = a.get("label") or "a"
    name_b = b.get("label") or "b"

    def hint(key: str) -> str:
        why = ZONE_HINTS.get(key.rsplit("/", 1)[-1].lower())
        return f"  ({why})" if why else ""

    lines = [f"Fingerprint diff {name_a} vs {name_b}: {result['same']} identical"]
    for key in result["changed"]:
        ha = a["files"][key]["sha256"][:16]
        hb = b["files"][key]["sha256"][:16]
        lines.append(f"  DIFFERS   {key}  {name_a}={ha} {name_b}={hb}{hint(key)}")
    for key in result["only_a"]:
        lines.append(f"  ONLY {name_a}  {key}{hint(key)}")
    for key in result["only_b"]:
        lines.append(f"  ONLY {name_b}  {key}{hint(key)}")
    for key in result["layout"]:
        va, vb = (", ".join(r["layout"].get(key, [])) or "none" for r in (a, b))
        lines.append(f"  LAYOUT    {key}  {name_a}=[{va}] {name_b}=[{vb}]")
    lines.append("MATCH: installs are identical" if result["identical"] else "MISMATCH: installs differ")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--game-dir", type=Path, default=None, help="World at War install folder (holds CoDWaW.exe).")
    parser.add_argument(
        "--appdata",
        type=Path,
        default=None,
        help="CoDWaW AppData folder holding mods/waw_gauntlet/ (Windows: %%LOCALAPPDATA%%\\Activision\\CoDWaW).",
    )
    parser.add_argument("--no-mod", action="store_true", help="Skip the deployed mod.ff / waw_gauntlet.iwd.")
    parser.add_argument("--lang", default="auto", help="Zone language folder (default: english if installed, else the one found).")
    parser.add_argument("--label", default="", help="Name for this install in diffs (e.g. host, client).")
    parser.add_argument("--include-main-iwds", action="store_true", help="Also hash main/iw_*.iwd (slow).")
    parser.add_argument("--out", type=Path, help="Write the JSON report here (default: print text).")
    parser.add_argument("--json", action="store_true", help="Print the JSON report to stdout.")
    parser.add_argument("--paste", action="store_true", help="Print a block to paste into chat (full hashes, no folder paths).")
    parser.add_argument("--diff", nargs=2, type=Path, metavar=("A", "B"), help="Compare two JSON reports or saved paste blocks.")
    args = parser.parse_args(argv)

    if args.diff:
        try:
            a, b = (load_report(p) for p in args.diff)
        except (OSError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        result = diff_reports(a, b)
        print(json.dumps(result, indent=2) if args.json else format_diff(a, b, result))
        return 0 if result["identical"] else 1

    game_dir = args.game_dir or default_game_dir()
    if not game_dir.is_dir():
        print(f"ERROR: game folder not found: {game_dir} (pass --game-dir)", file=sys.stderr)
        return 2
    appdata = None if args.no_mod else (args.appdata or default_appdata())
    report = build_report(game_dir, appdata, args.lang, args.label, args.include_main_iwds)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Wrote {args.out} ({len(report['files'])} files, digest {report['digest'][:16]})")
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    if args.paste:
        print(format_paste(report))
    elif not args.json and not args.out:
        print(format_report(report))
    if report["missing"]:
        print("WARNING: missing " + ", ".join(report["missing"]), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
