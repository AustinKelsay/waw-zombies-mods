#!/usr/bin/env python3
"""Fingerprint a World at War install and its deployed waw_gauntlet mod for co-op parity checks (#131).

Zero dependencies (Python 3 standard library). It only reads: nothing is uploaded, and the one
file it can write is the ``--out`` report. Each player runs it on their own machine and shares the
``--paste`` block (full hashes; no folder paths or names a player chose, apart from ``--label``);
``--diff`` then lists every file that differs between two installs. It also reads JSON reports, but
those hold local folder paths. A report's checks catch truncation and hand edits; they are not a
signature. The Windows twin is ``scripts/preflight_fingerprint.ps1``, which writes the same report shape.

Keys are lowercase and lookups ignore letter case, like the game does on Windows and Proton.

Hashed (SHA-256):
  game/CoDWaW.exe
  zone/<lang>/nazi_zombie_*.ff, localized_nazi_zombie_*.ff, *_patch.ff, patch.ff,
  zone/<lang>/common*.ff, code_post_gfx*.ff
  mod/mod.ff, mod/waw_gauntlet.iwd   (from <appdata>/mods/waw_gauntlet/)
  main/iw_*.iwd, main/localized_*.iwd (only with --include-main-iwds; slower)
  Zones and .iwd files without a stock name are reported as other-<start of hash>.
Listed, not hashed ("layout"): zone language folders, main/*.iwd names, loose asset folders in the
game folder, and counts of unexpected files in the deployed mod folder. Names that are not stock
are only counted.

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

REPORT_SCHEMA = 2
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
    "game/codwaw.exe",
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
    "nazi_zombie_sumpf_patch.ff": "Shi No Numa's dog.atr resolves to this zone",
    "nazi_zombie_factory_patch.ff": "Der Riese's dog.atr resolves to this zone",
    "nazi_zombie_sumpf.ff": "Shi No Numa dog xanim names and Acid/Cryo FX, as observed on the host",
    "nazi_zombie_factory.ff": "Der Riese dog xanim names and Acid/Cryo FX, as observed on the host",
}
STOCK_LANGS = (
    "chinese", "english", "french", "german", "italian", "japanese", "korean", "polish", "russian", "spanish", "taiwanese",
)
# Zone names that may be printed, without "localized_", "_patch" and ".ff". Any other name may be a
# player's own, so it is replaced by the start of the file's hash.
STOCK_ZONE_STEMS = (
    "code_post_gfx", "code_post_gfx_mp", "common", "common_mp", "patch", "patch_mp",
    "nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory",
    "ber1", "ber2", "ber3", "ber3b", "credits", "mak", "oki2", "oki3", "outro", "pby_fly", "pel1", "pel1a", "pel1b", "pel2",
    "see1", "see2", "sniper",
    "mp_airfield", "mp_asylum", "mp_bgate", "mp_castle", "mp_courtyard", "mp_docks", "mp_dome", "mp_downfall", "mp_drum",
    "mp_hangar", "mp_kneedeep", "mp_kwai", "mp_makin", "mp_makin_day", "mp_nachtfeuer", "mp_outskirts", "mp_roundhouse",
    "mp_seelow", "mp_shrine", "mp_stalingrad", "mp_suburban", "mp_subway", "mp_vodka",
)
STOCK_IWD_RE = re.compile(r"(?:iw_|localized_(?:" + "|".join(STOCK_LANGS) + r")_iw)[0-9]{2}\.iwd")
# Folders that let the game load loose files a clean install does not have.
LOOSE_GAME_DIRS = ("animtrees", "fx", "maps", "mods", "raw", "weapons", "xanim")
# Written next to the deployed mod by the game, or by build_mod.deploy_mod (.deploy.lock).
MOD_RUNTIME_FILES = ("console.log", "console_mp.log", "missingasset.csv", ".deploy.lock")
# The only folder names and extensions a stray mod file may show; the rest print as "other".
KNOWN_MOD_DIRS = (
    "animscripts", "animtrees", "clientscripts", "fx", "images", "maps", "materials", "mods", "players", "raw", "screenshots",
    "sound", "ui", "ui_mp", "video", "vision", "waw_gauntlet", "weapons", "xanim", "xmodel", "zone",
)
KNOWN_EXTS = (
    "arena", "atr", "bak", "bik", "cfg", "csc", "csv", "dds", "dll", "efx", "exe", "ff", "gsc", "iwd", "iwi", "log", "menu", "str",
    "txt", "vision", "wav", "zip",
)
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


def _entries(folder: Path | None) -> dict[str, Path]:
    """Lowercase name -> path. The all-lowercase spelling wins over another one of the same name."""
    found: dict[str, Path] = {}
    if folder is not None and folder.is_dir():
        for path in sorted(folder.iterdir(), key=lambda p: (p.name != p.name.lower(), p.name)):
            found.setdefault(path.name.lower(), path)
    return found


def _find(folder: Path | None, *names: str) -> Path | None:
    """The file or folder at ``folder/names...``, ignoring letter case."""
    for name in names:
        folder = _entries(folder).get(name)
    return folder


def _is_stock_zone(name: str) -> bool:
    stem = name.removesuffix(".ff").removeprefix("localized_")
    return stem in STOCK_ZONE_STEMS or stem.removesuffix("_patch") in STOCK_ZONE_STEMS


def collect_targets(game_dir: Path, appdata: Path | None, lang: str, include_main_iwds: bool) -> dict[str, Path]:
    """Report key -> file path for every file to hash (keys are lowercase with forward slashes).

    A name that is not stock has the key prefix ``?``; ``build_report`` replaces it by the hash."""
    targets: dict[str, Path] = {}
    targets["game/codwaw.exe"] = _find(game_dir, "codwaw.exe")
    for name, path in _entries(_find(game_dir, "zone", lang)).items():
        if _matches(name, ZONE_PATTERNS):
            targets[("" if _is_stock_zone(name) else "?") + f"zone/{lang}/{name}"] = path
    if include_main_iwds:
        for name, path in _entries(_find(game_dir, "main")).items():
            if _matches(name, MAIN_IWD_PATTERNS):
                targets[("" if STOCK_IWD_RE.fullmatch(name) else "?") + f"main/{name}"] = path
    for name in ("mod.ff", f"{MOD_NAME}.iwd"):
        targets[f"mod/{name}"] = _find(appdata, "mods", MOD_NAME, name)
    return {key: path for key, path in targets.items() if path is not None and path.is_file()}


def _installed_langs(game_dir: Path) -> list[str]:
    """Lowercase names of the folders under zone/ that hold a common.ff."""
    return sorted(name for name, path in _entries(_find(game_dir, "zone")).items() if _find(path, "common.ff"))


def resolve_lang(game_dir: Path, lang: str) -> str:
    """``auto`` picks english when installed, else the first installed stock language folder."""
    lang = lang.lower()
    if lang == "auto":
        langs = [name for name in _installed_langs(game_dir) if name in STOCK_LANGS]
        return DEFAULT_LANG if DEFAULT_LANG in langs or not langs else langs[0]
    if lang not in STOCK_LANGS:
        raise ValueError("unknown language folder; use one of " + ", ".join(STOCK_LANGS))
    return lang


def _stock_names(names: list[str], stock: list[str]) -> list[str]:
    """Stock names as they are; any other name may be a player's own, so those are only counted."""
    others = len(names) - len(stock)
    return sorted(stock) + ([f"other x{others}"] if others else [])


def _mask_mod_files(rels: list[str]) -> list[str]:
    """``players/profiles/Someone/config.cfg`` -> ``players:cfg x1``: no name a player chose survives."""
    counts: dict[str, int] = {}
    for rel in rels:
        parts = rel.split("/")
        top = "top" if len(parts) == 1 else parts[0] if parts[0] in KNOWN_MOD_DIRS else "other"
        ext = parts[-1].rpartition(".")[2] if "." in parts[-1] else ""
        token = f"{top}:{ext if ext in KNOWN_EXTS else 'other'}"
        counts[token] = counts.get(token, 0) + 1
    return sorted(f"{token} x{n}" for token, n in counts.items())


def collect_layout(game_dir: Path, appdata: Path | None) -> dict[str, list[str]]:
    """Install differences that no hash of an expected file would show. Holds stock names and counts only."""
    game = _entries(game_dir)
    iwds = [name for name, path in _entries(game.get("main")).items() if name.endswith(".iwd") and path.is_file()]
    langs = _installed_langs(game_dir)
    mod_dir = _find(appdata, "mods", MOD_NAME)
    rels = []
    if mod_dir is not None:
        rels = [p.relative_to(mod_dir).as_posix().lower() for p in mod_dir.rglob("*") if p.is_file()]
    expected = {"mod.ff", f"{MOD_NAME}.iwd", *MOD_RUNTIME_FILES}
    return {
        "loose_game_dirs": [name for name in LOOSE_GAME_DIRS if name in game and game[name].is_dir()],
        "main_iwds": _stock_names(iwds, [name for name in iwds if STOCK_IWD_RE.fullmatch(name)]),
        "mod_extra_files": _mask_mod_files([rel for rel in rels if rel not in expected]),
        "zone_langs": _stock_names(langs, [name for name in langs if name in STOCK_LANGS]),
    }


def files_digest(files: dict[str, dict]) -> str:
    return hashlib.sha256(
        "\n".join(f"{k} {v['sha256']}" for k, v in sorted(files.items())).encode("utf-8")
    ).hexdigest()


def _one_line(text: str) -> str:
    """Printable ASCII on one line, so a label survives any console and chat."""
    return re.sub(r"[^\x21-\x7e]+", " ", text).strip()


def missing_keys(report: dict) -> list[str]:
    """Required files the report has no hash for."""
    return [key for key in (k.format(lang=report["lang"]) for k in REQUIRED_KEYS) if key not in report["files"]]


def build_report(
    game_dir: Path,
    appdata: Path | None,
    lang: str = "auto",
    label: str = "",
    include_main_iwds: bool = False,
) -> dict:
    lang = resolve_lang(game_dir, lang)
    files = {}
    for key, path in collect_targets(game_dir, appdata, lang, include_main_iwds).items():
        sha256 = sha256_file(path)
        if key.startswith("?"):
            folder, _, name = key[1:].rpartition("/")
            key = f"{folder}/other-{sha256[:12]}.{name.rpartition('.')[2]}"
        files[key] = {"size": path.stat().st_size, "sha256": sha256}
    report = {
        "schema": REPORT_SCHEMA,
        "tool": TOOL_NAME,
        "label": _one_line(label),
        "platform": _one_line(f"{platform.system()} {platform.release()}"),
        "lang": lang,
        "roots": {"game": str(game_dir), "appdata": str(appdata) if appdata is not None else ""},
        "files": dict(sorted(files.items())),
        "layout": collect_layout(game_dir, appdata),
        "digest": files_digest(files),
    }
    report["missing"] = missing_keys(report)
    report["check"] = report_check(report)
    return report


def diff_reports(a: dict, b: dict) -> dict:
    """What differs, what is missing, and whether the pair may be called identical."""
    fa, fb = a["files"], b["files"]
    only_a = sorted(set(fa) - set(fb))
    only_b = sorted(set(fb) - set(fa))
    changed = sorted(key for key in set(fa) & set(fb) if fa[key]["sha256"] != fb[key]["sha256"])
    same = len(set(fa) & set(fb)) - len(changed)
    not_compared = 0
    if a["lang"] != b["lang"]:
        # Zone names carry the language, so these are not "missing" on either side.
        def comparable(keys: list[str]) -> list[str]:
            return [key for key in keys if not key.startswith(("zone/", "main/localized_"))]

        not_compared = len(only_a) + len(only_b)
        only_a, only_b = comparable(only_a), comparable(only_b)
        not_compared -= len(only_a) + len(only_b)
    missing_a, missing_b = missing_keys(a), missing_keys(b)
    la, lb = a["layout"], b["layout"]
    return {
        "only_a": only_a, "only_b": only_b, "changed": changed, "same": same,
        "missing_a": missing_a, "missing_b": missing_b,
        "lang_a": a["lang"], "lang_b": b["lang"], "not_compared": not_compared,
        # Advisory: these two do not decide "identical".
        "layout": sorted(key for key in set(la) | set(lb) if la.get(key, []) != lb.get(key, [])),
        "main_iwds_compared": all(any(key.startswith("main/") for key in files) for files in (fa, fb)),
        "identical": bool(fa and fb) and a["lang"] == b["lang"] and not (only_a or only_b or changed or missing_a or missing_b),
    }


def _paste_body(report: dict) -> list[str]:
    """Every line of the paste block that ``check`` covers."""
    lines = [f"schema {report['schema']}"]
    lines += [f"{key} {report[key]}".rstrip() for key in ("label", "platform", "lang")]
    lines += [f"file {info['sha256']} {info['size']} {key}" for key, info in sorted(report["files"].items())]
    lines += [f"missing {key}" for key in report["missing"]]
    lines += [f"layout {name}=" + "|".join(values) for name, values in sorted(report["layout"].items())]
    return lines + [f"digest {report['digest']}"]


def report_check(report: dict) -> str:
    return hashlib.sha256("\n".join(_paste_body(report)).encode("utf-8")).hexdigest()


def format_paste(report: dict) -> str:
    """Plain-text block to paste into chat: full hashes, no folder paths."""
    return "\n".join([PASTE_BEGIN, *_paste_body(report), f"check {report['check']}", PASTE_END])


def verify_report(report: object) -> dict:
    """The report, if it has the right shape and its digest and check fit its content."""
    def strings(value: object) -> bool:
        return isinstance(value, list) and all(isinstance(v, str) for v in value)

    if not isinstance(report, dict):
        raise ValueError("not a fingerprint report")
    if report.get("schema") != REPORT_SCHEMA:
        raise ValueError(f"unsupported schema {report.get('schema')!r}: re-run the current script on that machine")
    files, layout = report.get("files"), report.get("layout")
    if not (
        all(isinstance(report.get(key), str) for key in ("label", "platform", "lang", "digest", "check"))
        and report["lang"] in STOCK_LANGS
        and strings(report.get("missing"))
        and isinstance(layout, dict) and all(strings(values) for values in layout.values())
        and isinstance(files, dict)
        and all(
            key == key.lower() and isinstance(info, dict) and type(info.get("size")) is int
            and isinstance(info.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", info["sha256"])
            for key, info in files.items()
        )
    ):
        raise ValueError("malformed fingerprint report")
    if files_digest(files) != report["digest"] or report_check(report) != report["check"]:
        raise ValueError("check mismatch: the report is truncated or edited")
    return report


def parse_paste(text: str) -> dict:
    """Read a ``--paste`` block back. Chat lines around and between its lines are ignored."""
    lines = [re.sub(r"^[\s>`]+", "", line).rstrip() for line in text.splitlines()]
    if lines.count(PASTE_BEGIN) > 1:
        raise ValueError(f"more than one {PASTE_BEGIN} block: save each block to its own file")
    if PASTE_BEGIN not in lines or PASTE_END not in lines[lines.index(PASTE_BEGIN):]:
        raise ValueError(f"no complete {PASTE_BEGIN} .. {PASTE_END} block")
    start = lines.index(PASTE_BEGIN)
    report: dict = {
        "schema": "", "tool": TOOL_NAME, "label": "", "platform": "", "lang": "",
        "files": {}, "missing": [], "layout": {}, "digest": "", "check": "",
    }
    for line in lines[start + 1 : lines.index(PASTE_END, start)]:
        kind, _, rest = line.partition(" ")
        if kind == "file":
            match = re.fullmatch(r"(\S+) ([0-9]+) (.+)", rest)
            if not match:
                raise ValueError(f"bad line: {line!r}")
            report["files"][match[3]] = {"sha256": match[1], "size": int(match[2])}
        elif kind == "missing":
            report["missing"].append(rest)
        elif kind == "layout":
            name, _, values = rest.partition("=")
            report["layout"][name] = values.split("|") if values else []
        elif kind == "schema":
            report["schema"] = REPORT_SCHEMA if rest == str(REPORT_SCHEMA) else rest
        elif kind in ("label", "platform", "lang", "digest", "check"):
            report[kind] = rest
    return verify_report(report)


def load_report(path: Path) -> dict:
    """A JSON report (``--out`` / ``-Out``) or a saved paste block."""
    # Windows PowerShell 5.1 redirection writes UTF-16.
    raw = path.read_bytes()
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")
    if PASTE_BEGIN in text:
        return parse_paste(text)
    return verify_report(json.loads(text))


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
    name_a, name_b = a["label"] or "a", b["label"] or "b"
    if name_a == name_b:
        name_a, name_b = "a", "b"

    def hint(key: str) -> str:
        why = ZONE_HINTS.get(key.rsplit("/", 1)[-1])
        return f"  ({why})" if why else ""

    lines = [f"Fingerprint diff {name_a} vs {name_b}: {result['same']} identical"]
    if result["lang_a"] != result["lang_b"]:
        lines.append(
            f"  LANGUAGE  {name_a}={result['lang_a']} {name_b}={result['lang_b']}: {result['not_compared']} zone and localized files"
            " were not compared; use the same language on both machines"
        )
    for name, report in ((name_a, a), (name_b, b)):
        if not report["files"]:
            lines.append(f"  EMPTY     {name}  no files hashed (wrong game folder?)")
    for name, keys in ((name_a, result["missing_a"]), (name_b, result["missing_b"])):
        for key in keys:
            lines.append(f"  MISSING   {name}  {key}{hint(key)}")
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
    if not result["main_iwds_compared"]:
        lines.append("  NOTE      main/*.iwd not hashed on both sides: re-run both with --include-main-iwds / -IncludeMainIwds")
    if result["identical"]:
        lines.append("MATCH: every hashed file is identical")
    elif result["lang_a"] != result["lang_b"]:
        lines.append("MISMATCH: different language folders")
    elif result["only_a"] or result["only_b"] or result["changed"]:
        lines.append("MISMATCH: installs differ")
    else:
        lines.append("INCOMPLETE: required files are missing, so the installs cannot be called identical")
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
    parser.add_argument("--lang", default="auto", help="Zone language folder (default: english if installed, else the one found); ignores case.")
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
    try:
        report = build_report(game_dir, appdata, args.lang, args.label, args.include_main_iwds)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Wrote {args.out} ({len(report['files'])} files, digest {report['digest'][:16]})", file=sys.stderr)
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
