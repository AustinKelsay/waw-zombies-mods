"""Offline contracts for the #384 live scenarios' pure helpers (``tests/scenarios/_perk_row.py``)."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

REPO_ROOT = Path(__file__).resolve().parents[1]
for path in (REPO_ROOT / "scripts", REPO_ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import _perk_row as pr  # noqa: E402
import perk_row_station_order_factory as station_order  # noqa: E402
from waw_harness.capture import Image  # noqa: E402


class TestPerkRowHelpers(unittest.TestCase):
    def test_location_title_uses_game_time_on_a_slow_display(self) -> None:
        # The slow client had advanced only 9.95 game seconds after 15 real seconds.
        ctx = Mock()
        ctx.send.side_effect = [SimpleNamespace(ack=SimpleNamespace(fields={"t": str(t)}))
                                for t in (3600, 13550, 18550, 18600)]
        with patch.object(pr.time, "sleep"):
            pr.wait_for_location_title(ctx, 15000)
        self.assertEqual(ctx.send.call_args_list, [call("ping")] * 4)
        ctx.fail.assert_not_called()

    def test_location_title_cannot_wait_through_a_stall_or_a_map_restart(self) -> None:
        for ticks, wall in [((3600, 3600), (0, 65)), ((3600, 100), (0, 1))]:
            with self.subTest(ticks=ticks):
                ctx = Mock()
                ctx.send.side_effect = [SimpleNamespace(ack=SimpleNamespace(fields={"t": str(t)}))
                                        for t in ticks]
                ctx.fail.side_effect = RuntimeError
                with patch.object(pr.time, "sleep"), patch.object(pr.time, "monotonic", side_effect=wall):
                    with self.assertRaises(RuntimeError):
                        pr.wait_for_location_title(ctx, 12000)

    def test_hud_count_is_sampled_after_the_empty_pictures_and_just_before_fill(self) -> None:
        ctx = Mock()
        ctx.probe.return_value = {"elems": "11"}
        ctx.send.return_value.ack.raw = "filled=30"
        with patch.object(pr, "fill_cell_images", side_effect=ctx.photos), \
             patch.object(pr, "cells_drawn", return_value=list(range(20))), \
             patch.object(pr.common, "record"):
            result = pr.measure_free_slots(ctx, "calibration")
        self.assertEqual(ctx.mock_calls[:3], [
            call.photos(ctx, "calibration_before_fill", pr.LOOK_UP_FACTORY),
            call.probe("hud_census"),
            call.send("hud_fill 30"),
        ])
        self.assertEqual(result["uncounted"], 0)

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

    def test_dark_icon_is_scored_inside_its_own_square(self) -> None:
        # 800x600, slot 4. A 12x30 mark covers 40% of this 30x30 icon,
        # but only 28% of a capture with three extra pixels on each edge.
        window = SimpleNamespace(client_origin=(3, 58), client_size=(800, 600))
        empty = Image(567, 42, 1, [bytes(567)] * 42)
        line = bytes(150) + bytes([110]) * 12 + bytes(405)
        filled = Image(567, 42, 1, [bytes(567)] * 6 + [line] * 30 + [bytes(567)] * 6)
        checks = pr.slot_checks(SimpleNamespace(window=window), empty, filled)
        self.assertEqual(len(checks), 15)
        self.assertEqual([i for i, result in enumerate(checks) if result.drawn], [4])
        self.assertAlmostEqual(checks[4].changed_fraction, 0.4)
        self.assertEqual(checks[4].min_changed, 0.3)

    def test_padding_and_gaps_cannot_fill_a_missing_slot(self) -> None:
        # 1280x720. Paint the margins, every gap and the two end icons.
        window = SimpleNamespace(client_origin=(18, 42), client_size=(1280, 720))
        empty = Image(678, 48, 1, [bytes(678)] * 48)
        edge = bytes([130]) * 678
        line = edge[:45] + (bytes(36) + edge[:9]) * 13 + edge[:48]
        filled = Image(678, 48, 1, [edge] * 6 + [line] * 36 + [edge] * 6)
        checks = pr.slot_checks(SimpleNamespace(window=window), empty, filled)
        self.assertEqual([c.changed_fraction for c in checks], [1.0] + [0.0] * 13 + [1.0])


if __name__ == "__main__":
    unittest.main()
