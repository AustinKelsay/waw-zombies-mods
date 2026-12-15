"""CI gate: every OCR reader over the golden corpus of real #289 frames (offline).

``tests/fixtures/playerbot_ocr`` holds 97 frames cut from the recorded takes (65 from integration.mp4
frames at 10 s, 32 from full-frame captures), each with the labels read by eye. The gate asserts:

* zero false positives: no canonical prompt where the frame has none, and no panel where it is closed;
* at least 95% exact on prompts and on the panel;
* at least 90% exact on the score and the weapon name where the label is legible.
* clip and reserve are INFORMATIONAL (#289 2026-12-10): no decision reads them, so the gate asserts zero
  readings where the label is not legible (the HUD hidden, or no weapon name), and only reports their accuracy.

It skips loudly, and only, when the tesseract binary is missing.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_ocr as ocr  # noqa: E402
from waw_harness.capture import read_png  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_ocr"
CANONICAL = ("kar98k:gun", "wall:combined", "board:repair", *ocr.STATIONS)
PROMPT_EXACT = 0.95
DIGIT_EXACT = 0.90


def _picture(path):
    image = read_png(path)
    return ocr.Picture(image.width, image.height, image.channels, b"".join(image.rows))


def _expected_prompt_ok(gold, read):
    """Exact-match rule per gold label. Panels and abstain classes accept only what they must."""
    if gold in CANONICAL or gold == "none":
        return read == gold
    if gold == "menu":
        return read in ("none", "unknown")
    return read == "unknown"  # other:door: real text that must abstain


class OcrCorpusGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if ocr.tesseract_binary() is None:
            message = "tesseract is not installed: the OCR corpus gate did NOT run"
            print(f"\n*** SKIP {message} ***", file=sys.stderr)
            raise unittest.SkipTest(message)
        cls.labels = json.loads((FIXTURE / "labels.json").read_text())["frames"]
        cls.stats = {}
        cls.misses = {}

    def _band(self, entry, name):
        return _picture(FIXTURE / "frames" / entry["id"] / f"{name}.png")

    def _score(self, key, ok, gold, read, entry_id):
        stats = self.stats.setdefault(key, {"n": 0, "exact": 0})
        stats["n"] += 1
        stats["exact"] += int(ok)
        if not ok:
            self.misses.setdefault(key, []).append((entry_id, gold, read))

    def test_prompt_and_panel_readers_meet_the_gate(self):
        false_prompt, false_panel = [], []
        for entry in self.labels:
            read = ocr.read_prompt_band(self._band(entry, "prompt"))
            gold = entry["prompt"]
            ok = _expected_prompt_ok(gold, read)
            self._score("prompt", ok, gold, read, entry["id"])
            if gold == "wall:combined":
                self.assertEqual(read, gold, entry["id"])
            if read in CANONICAL and read != gold:
                false_prompt.append((entry["id"], gold, read))
            title = ocr.read_title_band(self._band(entry, "title"))
            opened = title or ocr.read_close_band(self._band(entry, "close"))
            self._score("panel", bool(opened) == entry["panel_open"], entry["panel_open"], bool(opened), entry["id"])
            if opened and not entry["panel_open"]:
                false_panel.append(entry["id"])
        self.assertEqual(false_prompt, [], "false positive prompt reads")
        self.assertEqual(false_panel, [], "false positive panel reads")
        for key in ("prompt", "panel"):
            s = self.stats[key]
            self.assertGreaterEqual(s["exact"] / s["n"], PROMPT_EXACT, f"{key}: {self.misses.get(key)}")

    def test_digit_and_weapon_readers_meet_the_gate(self):
        informational_false = {"clip": [], "reserve": []}
        for entry in self.labels:
            name = ocr.read_name_band(self._band(entry, "name"))
            score = ocr.read_score_band(self._band(entry, "score"))
            if entry["score"] is not None:
                self._score("score", score == entry["score"], entry["score"], score, entry["id"])
                self._score("weapon", name == entry["weapon"], entry["weapon"], name, entry["id"])
            else:
                self.assertIsNone(score, f"points hidden under a panel in {entry['id']}")
            # The informational rule of the production reader: no clip or reserve without a legible HUD.
            legible = ocr.ammo_legible(name, panel_open=entry["panel_open"])
            ammo = self._band(entry, "ammo")
            readings = {"clip": ocr.read_clip_band(ammo) if legible else None,
                        "reserve": ocr.read_reserve_band(ammo) if legible else None}
            for key in ("clip", "reserve"):
                gold = entry[key]
                if gold is None:
                    if readings[key] is not None:
                        informational_false[key].append((entry["id"], readings[key]))
                else:
                    self._score(key, readings[key] == gold, gold, readings[key], entry["id"])
        for key in ("score", "weapon"):
            s = self.stats[key]
            self.assertGreaterEqual(s["exact"] / s["n"], DIGIT_EXACT, f"{key}: {self.misses.get(key)}")
        for key in ("clip", "reserve"):
            self.assertEqual(informational_false[key], [], f"{key}: false readings where not legible")

    @classmethod
    def tearDownClass(cls):
        stats = getattr(cls, "stats", {})
        report = []
        for key in ("score", "weapon", "clip", "reserve", "prompt", "panel"):
            s = stats.get(key)
            if s and s["n"]:
                tag = " (informational)" if key in ("clip", "reserve") else ""
                report.append(f"{key:8} {s['exact']:3d}/{s['n']:<3d} {100 * s['exact'] / s['n']:5.1f}%{tag}")
        if report:
            print("\nOCR corpus accuracy (exact):\n  " + "\n  ".join(report), file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
