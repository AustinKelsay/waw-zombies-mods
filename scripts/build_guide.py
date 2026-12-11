#!/usr/bin/env python3
"""Build the official player guide PDF (docs/guide/guide.html) with headless Chromium.

The guide is the canonical player-facing document for the mod: every release ships
`WaW_Zombies_v<version>_Guide.pdf` built by this script. See docs/guide/README.md.

    python3 scripts/build_guide.py              # check + build dist/guide/WaW_Zombies_v<ver>_Guide.pdf
    python3 scripts/build_guide.py --art        # companion concept art book
    python3 scripts/build_guide.py --check      # static checks only (assets, version), no Chromium
    python3 scripts/build_guide.py --previews dist/guide/previews   # also render page PNGs (needs pdftoppm)

Chromium is found via $CHROMIUM, then chromium / chromium-browser / google-chrome(-stable) on PATH.
"""

from __future__ import annotations

import argparse
import html.parser
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GUIDE_DIR = REPO_ROOT / "docs" / "guide"
GUIDE_HTML = GUIDE_DIR / "guide.html"
ART_HTML = REPO_ROOT / "docs" / "art" / "field.html"
BUILD_MOD = REPO_ROOT / "scripts" / "build_mod.py"
DEFAULT_OUT_DIR = REPO_ROOT / "dist" / "guide"
CHROMIUM_NAMES = ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome")


def mod_version() -> str:
    match = re.search(r'^BZ_BUILD_VERSION\s*=\s*"([^"]+)"', BUILD_MOD.read_text(encoding="utf-8"), re.M)
    if not match:
        raise SystemExit(f"BZ_BUILD_VERSION not found in {BUILD_MOD}")
    return match.group(1)


def guide_version(text: str | None = None) -> str | None:
    text = GUIDE_HTML.read_text(encoding="utf-8") if text is None else text
    match = re.search(r'<meta name="guide-version" content="([^"]+)">', text)
    return match.group(1) if match else None


class _RefCollector(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.refs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if value and ((name == "src") or (tag == "link" and name == "href")):
                self.refs.append(value)
            if name == "style" and value:
                self.refs.extend(_css_urls(value))


def _css_urls(css: str) -> list[str]:
    return [m.strip("'\" ") for m in re.findall(r"url\(([^)]+)\)", css)]


def asset_refs(source: Path = GUIDE_HTML) -> list[tuple[Path, str]]:
    """Every local file the document loads: (file that references it, reference as written)."""
    collector = _RefCollector()
    text = source.read_text(encoding="utf-8")
    collector.feed(text)
    refs = [(source, r) for r in collector.refs]
    refs += [(source, r) for block in re.findall(r"<style>(.*?)</style>", text, re.S) for r in _css_urls(block)]
    pending = [source.parent / r for _, r in refs if r.endswith(".css")]
    seen: set[Path] = set()
    while pending:
        css = pending.pop()
        if css in seen or not css.is_file():
            continue
        seen.add(css)
        for ref in _css_urls(css.read_text(encoding="utf-8")):
            refs.append((css, ref))
            if ref.endswith(".css"):
                pending.append(css.parent / ref)
    return [(src, ref) for src, ref in refs if not re.match(r"^(data:|#|https?:)", ref)]


def missing_assets(source: Path = GUIDE_HTML) -> list[str]:
    return [f"{src.relative_to(REPO_ROOT)} -> {ref}" for src, ref in asset_refs(source) if not (src.parent / ref).is_file()]


def static_problems(source: Path = GUIDE_HTML) -> list[str]:
    problems = [f"missing asset: {m}" for m in missing_assets(source)]
    mod_ver, guide_ver = mod_version(), guide_version(source.read_text(encoding="utf-8"))
    if guide_ver != mod_ver:
        problems.append(
            f'guide version {guide_ver!r} != BZ_BUILD_VERSION {mod_ver!r}: update <meta name="guide-version"> '
            f"and the visible version text in {source.name}"
        )
    return problems


def find_chromium() -> str:
    env = os.environ.get("CHROMIUM")
    if env:
        return env
    for name in CHROMIUM_NAMES:
        path = shutil.which(name)
        if path:
            return path
    raise SystemExit("Chromium not found: install chromium or set $CHROMIUM")


def build_pdf(out_pdf: Path, chromium: str, source: Path = GUIDE_HTML) -> None:
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="guide-chromium-") as profile:
        cmd = [
            chromium, "--headless", "--disable-gpu", "--no-sandbox", "--no-first-run",
            f"--user-data-dir={profile}", "--allow-file-access-from-files",
            "--no-pdf-header-footer", "--run-all-compositor-stages-before-draw",
            "--virtual-time-budget=10000", f"--print-to-pdf={out_pdf}", source.as_uri(),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if result.returncode != 0 or not out_pdf.is_file():
        sys.stderr.write(result.stderr[-4000:])
        raise SystemExit(f"Chromium failed to print {source}")


def pdf_page_count(pdf: Path) -> int:
    return len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf.read_bytes()))


def html_page_count(source: Path = GUIDE_HTML) -> int:
    return len(re.findall(r'<section class="page[ "]', source.read_text(encoding="utf-8")))


def render_previews(pdf: Path, out_dir: Path, dpi: int) -> None:
    if not shutil.which("pdftoppm"):
        raise SystemExit("--previews needs pdftoppm (poppler)")
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["pdftoppm", "-r", str(dpi), "-png", str(pdf), str(out_dir / "p")], check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--art", action="store_true", help="build the companion art book instead of the player guide")
    parser.add_argument("--check", action="store_true", help="static checks only; do not build")
    parser.add_argument("--out", type=Path, help="output PDF (default dist/guide/WaW_Zombies_v<ver>_Guide.pdf)")
    parser.add_argument("--previews", type=Path, help="also render one PNG per page into this directory")
    parser.add_argument("--preview-dpi", type=int, default=72)
    parser.add_argument("--allow-version-mismatch", action="store_true", help="build a draft even if versions differ")
    args = parser.parse_args(argv)

    source = ART_HTML if args.art else GUIDE_HTML
    title = "Concept_Art" if args.art else "Guide"
    problems = static_problems(source)
    if args.allow_version_mismatch:
        problems = [p for p in problems if not p.startswith("guide version")]
    for problem in problems:
        print(f"guide: {problem}", file=sys.stderr)
    if problems:
        return 1
    if args.check:
        print(f"guide: ok ({source.name}, {html_page_count(source)} pages, {len(asset_refs(source))} asset refs)")
        return 0

    out = args.out or DEFAULT_OUT_DIR / f"WaW_Zombies_v{mod_version()}_{title}.pdf"
    build_pdf(out.resolve(), find_chromium(), source)
    pages, expected = pdf_page_count(out), html_page_count(source)
    if pages != expected:
        print(f"guide: PDF has {pages} pages but {source.name} has {expected} sections (layout overflow?)", file=sys.stderr)
        return 1
    if args.previews:
        render_previews(out, args.previews, args.preview_dpi)
    print(f"guide: wrote {out} ({pages} pages, {out.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
