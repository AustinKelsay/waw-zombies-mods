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

    def test_guide_version_matches_mod_version(self) -> None:
        # Every release bumps BZ_BUILD_VERSION; the guide must be updated in the same change.
        self.assertEqual(build_guide.guide_version(), build_guide.mod_version())

    def test_visible_version_text_matches_meta(self) -> None:
        text = build_guide.GUIDE_HTML.read_text(encoding="utf-8")
        version = build_guide.guide_version(text)
        self.assertIn(f"Version {version}", text, "cover version line is stale")
        self.assertIn(f"· v{version}<br>", text, "back-cover version line is stale")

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
