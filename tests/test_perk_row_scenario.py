"""Offline contracts for the #384 live scenarios' pure helpers (``tests/scenarios/_perk_row.py``)."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for path in (REPO_ROOT / "scripts", REPO_ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import _perk_row as pr  # noqa: E402
import perk_row_station_order_factory as station_order  # noqa: E402


class TestPerkRowHelpers(unittest.TestCase):
    def test_the_order_matches_the_gsc_catalog_and_stock_keys(self) -> None:
        rules = (REPO_ROOT / "mod" / "maps" / "_bz_rules.gsc").read_text(encoding="latin1")

        def ids(func: str) -> list[str]:
            body = rules.split(f"\n{func}()\n", 1)[1].split("\n}", 1)[0]
            return re.findall(r'ids\[\d+\] = "([a-z_]+)";', body)

        standard = ids("bz_get_standard_perk_ids")
        self.assertEqual(standard[:4], [p for p, _ in pr.STOCK])
        self.assertEqual(tuple(standard[4:]), pr.STANDARD)
        self.assertEqual(tuple(ids("bz_get_apex_perk_ids")), pr.APEX)
        self.assertEqual(len(pr.ORDER), pr.FULL_ROW)
        self.assertEqual(len(set(pr.ORDER)), pr.FULL_ROW)

    def test_expected_row_packs_any_owned_set_in_order(self) -> None:
        owned = ["bz_apex_lucky", "bz_perk_staminup", "specialty_rof"]
        self.assertEqual(pr.expected_row(owned), [("specialty_rof", 0, -70), ("bz_perk_staminup", 30, -70),
                                                  ("bz_apex_lucky", 60, -70)])
        self.assertEqual(pr.expected_row(()), [])
        self.assertEqual([x for _, x, _ in pr.expected_row(pr.ORDER)], [30 * i for i in range(15)])

    def test_station_buys_every_perk_back_to_front(self) -> None:
        keys = [pr.key_for(item) for _, item in station_order.BUY_ORDER]
        self.assertEqual(keys, list(reversed(pr.ORDER)))
        menu = (REPO_ROOT / "mod" / "ui" / "bz_station_perks.menu").read_text(encoding="latin1")
        for button, _ in station_order.BUY_ORDER:
            self.assertIn(f'name\t\t\t"{button}"', menu)

    def test_budget_leaves_two_spare_under_the_cap(self) -> None:
        self.assertEqual(pr.HUD_CAP - pr.HUD_BUDGET, 2)


if __name__ == "__main__":
    unittest.main()
