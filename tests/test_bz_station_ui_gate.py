"""Offline contracts for the Station open gate on real UI menuresponses (TH-T4, #141).

A real engine ``menuresponse`` reaches Stations through ``bz_watch_player_menu_response``
-> ``bz_on_menu_response_from_ui`` (``source=ui``). That path must only buy from the menu
the server opened for this player (``bz_station_open`` + matching ``bz_active_station_menu``)
while the player is still at that station. Direct script callers (``bz_on_menu_response``:
offline contracts, the frozen ``_bz_selftest.gsc``, the companions self-test) stay ``api``
and keep the legacy payload, so this file also pins that the API path is unchanged.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.gsc_runtime import UNDEFINED, FakeDvarStore, GscArray
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD, BzGscRuntime, FakeEntity

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
BZ_STATIONS_MOD = "maps\\_bz_stations"
STATIONS_SRC = MOD_ROOT / "maps" / "_bz_stations.gsc"
HOOKS_SRC = MOD_ROOT / "maps" / "_bz_hooks.gsc"
JUGG_COST = 2500


class TestStationUiOpenGate(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzGscRuntime(MOD_ROOT, self.dvars)
        self.p1 = FakeEntity("PlayerOne", ent_num=0)
        self.p1.set_field("score", 50000)
        self.p1.give_weapon("thompson", make_current=True)
        self.gsc.players.append(self.p1)
        for name, value in (
            ("bz_enabled", "1"), ("bz_perks_enabled", "1"), ("bz_classes_enabled", "1"),
            ("bz_pap_enabled", "1"), ("bz_elements_enabled", "0"), ("bz_companions_enabled", "0"),
        ):
            self.dvars.set(name, value)
        self.gsc.level.set_field("script", "nazi_zombie_factory")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        self.purchased: list[str] = []
        self.gsc.call(
            BZ_HOOKS_MOD, "bz_register_hook", "item_purchased",
            self.gsc.register_py_callback("ui_gate_purchased", lambda _s, ctx: self.purchased.append(ctx.get_field("item_id"))),
            "core",
        )
        perks = self.gsc.level.get_field("bz_stations")["perks"]
        o = perks.get_field("origin")
        self.perks_origin = (o[0], o[1], o[2])
        self._stand(self.perks_origin[0] + 40, self.perks_origin[1], self.perks_origin[2])

    def _stand(self, x, y, z) -> None:
        self.p1.set_field("origin", GscArray([x, y, z]))
        self.p1.set_field("angles", GscArray([0, 180, 0]))

    def _ui(self, menu: str, response: str):
        return self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response_from_ui", self.p1, menu, response)

    def _purchase_events(self) -> list[str]:
        return [e for e in self.gsc.emitted_events if "|STATION_PURCHASE|" in e]

    def test_closed_station_ui_response_is_rejected_without_debit(self) -> None:
        self.assertTrue(self._ui("bz_station_perks", "buy_perk:juggernog"))
        self.assertEqual(self.p1.get_field("score"), 50000)
        self.assertEqual(self.purchased, [])
        self.assertFalse(self.p1.has_perk("specialty_armorvest"))
        self.assertEqual(
            self._purchase_events(),
            ["BZ_EVENT|STATION_PURCHASE|player=PlayerOne;menu=bz_station_perks;category=blocked;"
             "item=buy_perk:juggernog;status=station_closed;cost=0;score=50000;source=ui"],
        )
        self.assertEqual(self.gsc.played_local_sounds, [(self.p1, "no_cha_ching")])
        # The source tag never outlives the dispatch.
        self.assertIsNone(self._source_field())

    def test_open_matching_station_ui_purchase_debits_and_is_tagged_source_ui(self) -> None:
        self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.p1, "perks", "ui"))
        self.assertIn(
            "BZ_EVENT|STATION_OPEN|player=PlayerOne;station=perks;menu=bz_station_perks;score=50000;source=ui",
            self.gsc.emitted_events,
        )
        self.assertTrue(self._ui("bz_station_perks", "buy_perk:juggernog"))
        self.assertEqual(self.p1.get_field("score"), 50000 - JUGG_COST)
        self.assertEqual(self.purchased, ["juggernog"])
        self.assertEqual(
            self._purchase_events(),
            ["BZ_EVENT|STATION_PURCHASE|player=PlayerOne;menu=bz_station_perks;category=perk;"
             f"item=juggernog;status=ok;cost={JUGG_COST};score={50000 - JUGG_COST};source=ui"],
        )
        self.assertIsNone(self._source_field())

    def test_ui_insufficient_points_is_refused_and_tagged(self) -> None:
        self.p1.set_field("score", 500)
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.p1, "perks", "ui")
        self._ui("bz_station_perks", "buy_perk:juggernog")
        self.assertEqual(self.p1.get_field("score"), 500)
        self.assertEqual(self.purchased, [])
        self.assertEqual(
            self._purchase_events(),
            ["BZ_EVENT|STATION_PURCHASE|player=PlayerOne;menu=bz_station_perks;category=perk;"
             f"item=juggernog;status=insufficient_points;cost={JUGG_COST};score=500;source=ui"],
        )

    def test_scriptmenu_minus_one_resolves_to_the_open_station(self) -> None:
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.p1, "perks", "ui")
        self.assertTrue(self._ui("-1", "buy_perk:juggernog"))
        self.assertEqual(self.purchased, ["juggernog"])

    def test_ui_response_for_a_different_station_menu_is_rejected(self) -> None:
        class_st = self.gsc.level.get_field("bz_stations")["class"].get_field("origin")
        self._stand(class_st[0] + 40, class_st[1], class_st[2])
        self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.p1, "class", "ui"))
        self._ui("bz_station_perks", "buy_perk:juggernog")
        self.assertEqual(self.p1.get_field("score"), 50000)
        self.assertEqual(self.purchased, [])
        self.assertIn("status=menu_mismatch", self._purchase_events()[-1])
        self.assertTrue(self.p1.get_field("bz_station_open"), "a mismatched response must not close the real menu")

    def test_out_of_range_ui_response_is_rejected_and_closes_the_menu(self) -> None:
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.p1, "perks", "ui")
        self._stand(self.perks_origin[0] + 400, self.perks_origin[1], self.perks_origin[2])
        self._ui("bz_station_perks", "buy_perk:juggernog")
        self.assertEqual(self.p1.get_field("score"), 50000)
        self.assertEqual(self.purchased, [])
        self.assertIn("status=out_of_range", self._purchase_events()[-1])
        self.assertIn(";source=ui", self._purchase_events()[-1])
        self.assertFalse(self.p1.get_field("bz_station_open"))
        self.assertEqual(self.p1.closed_menus, 1)

    def test_ui_close_is_always_honoured(self) -> None:
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.p1, "perks", "ui")
        self.assertTrue(self._ui("bz_station_perks", "close"))
        self.assertFalse(self.p1.get_field("bz_station_open"))
        self.assertTrue(self._ui("bz_station_perks", "close"))  # already closed: handled, no purchase
        self.assertEqual(self._purchase_events(), [])

    def test_api_path_is_unchanged_for_offline_and_frozen_selftest_callers(self) -> None:
        # Closed station, direct script call: the legacy contract still buys (source=api, untagged).
        self.assertTrue(self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "buy_perk:juggernog"))
        self.assertEqual(self.p1.get_field("score"), 50000 - JUGG_COST)
        self.assertEqual(
            self._purchase_events(),
            ["BZ_EVENT|STATION_PURCHASE|player=PlayerOne;menu=bz_station_perks;category=perk;"
             f"item=juggernog;status=ok;cost={JUGG_COST};score={50000 - JUGG_COST}"],
        )
        self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.p1, "perks"))
        self.assertIn(
            f"BZ_EVENT|STATION_OPEN|player=PlayerOne;station=perks;menu=bz_station_perks;score={50000 - JUGG_COST}",
            self.gsc.emitted_events,
        )

    def _source_field(self):
        value = self.p1.get_field("bz_menu_source")
        return None if value is None or value is UNDEFINED else value


class TestStationUiSourceWiring(unittest.TestCase):
    """The real seams route through the tagged entry points."""

    def test_engine_menuresponse_loop_dispatches_as_ui(self) -> None:
        src = HOOKS_SRC.read_text(encoding="latin1")
        loop = re.search(r"bz_watch_player_menu_response\(\)\s*\{(.*?)\n\}", src, re.S).group(1)
        self.assertIn('self waittill( "menuresponse", menu, response );', loop)
        self.assertIn("bz_on_menu_response_from_ui( self, menu, response );", loop)
        self.assertNotRegex(loop, r"\bbz_on_menu_response\(")

    def test_held_use_trigger_opens_stations_as_ui(self) -> None:
        src = STATIONS_SRC.read_text(encoding="latin1")
        think = re.search(r"bz_station_trigger_think\(\)\s*\{(.*?)\n\}", src, re.S).group(1)
        self.assertIn('bz_stations_open_for_player( player, target_id, "ui" );', think)

    def test_frozen_selftest_still_uses_the_api_entry_point(self) -> None:
        selftest = (MOD_ROOT / "maps" / "_bz_selftest.gsc").read_text(encoding="latin1")
        self.assertNotIn("bz_on_menu_response_from_ui", selftest)


if __name__ == "__main__":
    unittest.main()
