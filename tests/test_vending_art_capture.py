"""The Nacht sign survey must reject an empty bay or a frame caught in the fade."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT / "scripts", ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import roguelite_art_prototype as survey  # noqa: E402
from waw_harness.capture import Image  # noqa: E402


class TestVendingPhotography(unittest.TestCase):
    def test_sign_patch_stays_centred_at_both_aspect_ratios(self):
        for width, height in ((800, 600), (1280, 720)):
            x, y, w, h = survey.sign_patch(width, height)
            self.assertEqual((x + w // 2, y + h // 2), (width // 2, height // 5))
            self.assertEqual(w, h)

    def test_waits_for_lamp_and_checks_saved_photo_independently(self):
        ctx = Mock()
        ctx.client_region.return_value = (3, 58, 800, 600)
        dark = Image(60, 60, 1, [bytes([44]) * 60] * 60)
        bright = Image(60, 60, 1, [bytes([180]) * 60] * 60)
        photo = Image(800, 600, 1, [bytes([44]) * 800] * 600)
        with patch.object(survey.time, "sleep"), patch.object(
            survey.common, "capture_region_image", side_effect=[dark, bright]
        ) as probe, patch.object(survey, "read_png", return_value=photo):
            survey.capture_machine(ctx, "test_sign")
        self.assertEqual(probe.call_count, 2)
        self.assertEqual(probe.call_args.args[-1], (373, 148, 60, 60))
        ctx.capture.assert_called_once_with("test_sign")
        self.assertFalse(ctx.require.call_args.args[1])
