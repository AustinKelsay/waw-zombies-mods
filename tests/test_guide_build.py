"""Release filenames and page-count gates for both printed books."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import build_guide


class GuideBuild(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(build_guide, "DEFAULT_OUT_DIR", self.folder))
        self.enterContext(patch.object(build_guide, "find_chromium", return_value="chromium"))
        self.enterContext(redirect_stdout(StringIO()))

    def test_release_outputs(self):
        def print_book(path, chromium, source):
            path.write_bytes(b"/Type /Pages\n" + b"/Type /Page\n" * build_guide.html_page_count(source))

        for args, source, book in (([], build_guide.GUIDE_HTML, "Guide"),
                                   (["--art"], build_guide.ART_HTML, "Concept_Art")):
            with self.subTest(book=book), patch.object(build_guide, "build_pdf", side_effect=print_book) as render:
                self.assertEqual(build_guide.main(args), 0)
                dest = self.folder / f"WaW_Zombies_v{build_guide.mod_version()}_{book}.pdf"
                render.assert_called_once_with(dest, "chromium", source)

    def test_extra_printed_page_fails(self):
        pages = build_guide.html_page_count()
        with patch.object(build_guide, "build_pdf"), patch.object(build_guide, "pdf_page_count", return_value=pages + 1), \
                redirect_stderr(StringIO()) as errors:
            self.assertEqual(build_guide.main([]), 1)
        self.assertIn("layout overflow", errors.getvalue())
