"""Offline contracts for the official player guide (docs/guide/, built by scripts/build_guide.py)."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_guide  # noqa: E402


class GuideContractTests(unittest.TestCase):
    def test_every_referenced_asset_exists(self) -> None:
        self.assertEqual(build_guide.missing_assets(), [])

    def test_art_book_assets_and_version(self) -> None:
        source = build_guide.ART_HTML
        self.assertEqual(build_guide.static_problems(source), [])
        text = source.read_text(encoding="utf-8")
        self.assertEqual(text.count(f"· v{build_guide.mod_version()}</span>"), build_guide.html_page_count(source))

    def test_field_paintings_appear_in_both_books(self) -> None:
        paintings = set((build_guide.ART_HTML.parent / "field").glob("*.jpg"))
        self.assertTrue(paintings)
        for book in (build_guide.GUIDE_HTML, build_guide.ART_HTML):
            refs = {(src.parent / ref).resolve() for src, ref in build_guide.asset_refs(book)}
            self.assertFalse(paintings - refs, f"Unused paintings in {book.name}: {paintings - refs}")

    def test_opener_lists_cover_the_pages_before_the_next_part(self) -> None:
        text = build_guide.GUIDE_HTML.read_text(encoding="utf-8")
        sections = re.findall(r'<section class="page .*?</section>', text, re.S)
        parts = [index for index, section in enumerate(sections) if section.startswith('<section class="page dv ')]
        self.assertEqual(len(parts), text.count('class="toc-r"'))
        for start, end in zip(parts, parts[1:] + [len(sections) - 1]):
            listing = sections[start].split('class="dv-list">', 1)[1]
            entries = re.findall(r"<div>\s*<b>\d+</b>", listing)
            self.assertEqual(len(entries), end - start - 1, f"Part opener on page {start + 1}")

    def test_guide_version_matches_mod_version(self) -> None:
        # Every release bumps BZ_BUILD_VERSION; the guide must be updated in the same change.
        self.assertEqual(build_guide.guide_version(), build_guide.mod_version())

    def test_visible_version_text_matches_meta(self) -> None:
        text = build_guide.GUIDE_HTML.read_text(encoding="utf-8")
        version = build_guide.guide_version(text)
        self.assertIn(f"Version {version}", text, "cover version line is stale")
        self.assertIn(f"· v{version}<br>", text, "back-cover version line is stale")

    def test_private_invites_and_stage_rejoin_are_explained(self) -> None:
        text = build_guide.GUIDE_HTML.read_text(encoding="utf-8")
        page = text.split("<!-- PRIVATE CO-OP -->", 1)[1].split("</section>", 1)[0]
        for term in ("Tailscale", "LAN", "Host Kino Co-op.cmd", "Join Kino Co-op.cmd", "5 min",
                     "Start Fresh Run", "Continue Run", "select the host again"):
            self.assertIn(term, page)
        self.assertNotIn("WAW1-", page)

    def test_guide_has_pages(self) -> None:
        self.assertGreater(build_guide.html_page_count(), 0)

    def test_no_absolute_local_paths(self) -> None:
        text = build_guide.GUIDE_HTML.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"(file://|/home/|/tmp/)", text))

    def test_reference_collector_sees_css_and_nested_imports(self) -> None:
        refs = {ref for _, ref in build_guide.asset_refs()}
        self.assertIn("base.css", refs)
        self.assertIn("fonts/fonts.css", refs)
        self.assertTrue(any(ref.endswith(".woff") or ref.endswith(".woff2") for ref in refs))


if __name__ == "__main__":
    unittest.main()
