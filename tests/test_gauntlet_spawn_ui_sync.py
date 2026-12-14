"""A Gauntlet Stage spawn sends the Station UI once, after the carryover restore (#294).

Syncing the empty kit at connect and again after the restore sent every Station row twice while the
client was still loading. With a full kit carried over, that burst overflowed the client's reliable
command queue (EXE_SERVERCOMMANDOVERFLOW) and dropped the player to the main menu on arrival.
"""

from __future__ import annotations

import unittest

from tests.test_gauntlet_bz_integration import (
    BRIDGE_MOD,
    BZ_HOOKS_MOD,
    BZ_STATIONS_MOD,
    MOD_ROOT,
    GauntletBzRuntime,
    _make_enhanced_dvars,
    _make_player,
)

FULL_KIT_PERKS = "g_1001=jg,sc,dt,qr,su,mk,ap,lk,lw,br|jg,sc,dt,qr,su,mk,ap,lk,lw,br|da,lh,sc,bs,gr"


class CountingDvars(dict):
    """client_dvars that also counts every SetClientDvar (one reliable server command each)."""

    def __init__(self) -> None:
        super().__init__()
        self.sends: dict[str, int] = {}

    def __setitem__(self, key, value) -> None:
        self.sends[key] = self.sends.get(key, 0) + 1
        super().__setitem__(key, value)

    def station_rows(self) -> dict[str, int]:
        # The Squad Station's Companion rows belong to _bz_companions (a handful, cached on their own).
        return {k: n for k, n in self.sends.items() if k.startswith("ui_bz_") and not k.startswith("ui_bz_companion_")}


class TestGauntletSpawnUiSync(unittest.TestCase):
    def arrive(self, gauntlet: str = "1"):
        dvars = _make_enhanced_dvars()
        dvars.set("gauntlet_enabled", gauntlet)
        dvars.set("gauntlet_bz_perks", FULL_KIT_PERKS)
        dvars.set("gauntlet_bz_weapons", "g_1001=ac:2,cr:1")
        gsc = GauntletBzRuntime(MOD_ROOT, dvars)
        gsc.level.set_field("script", "nazi_zombie_asylum")
        gsc.call(BZ_HOOKS_MOD, "bz_init")
        player = _make_player(gsc, "1001", "Host", score=40000)
        player.client_dvars = CountingDvars()
        gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", player)
        return gsc, player

    def test_station_rows_wait_for_the_restore_and_go_out_once(self) -> None:
        gsc, player = self.arrive()
        gsc.call(BZ_STATIONS_MOD, "bz_stations_sync_player_ui", player, "Select an item to purchase.", True)
        # Only the host's Companions gate mirror goes out before the restore (co-op guests read it).
        self.assertEqual(player.client_dvars.station_rows(), {"ui_bz_companions_enabled": 1},
                         "Station rows sent before the restore")

        self.assertTrue(gsc.call(BRIDGE_MOD, "restore_player_bz_state", player, "nazi_zombie_asylum"))
        rows = player.client_dvars.station_rows()
        self.assertGreater(len(rows), 40)
        self.assertEqual({k: n for k, n in rows.items() if n != 1}, {}, "Station rows sent more than once")
        self.assertEqual(player.client_dvars["ui_bz_apex_lucky"], "OWNED")
        self.assertNotIn("ui_bz_perk_lucky", player.client_dvars)
        self.assertNotIn("ui_bz_t2_lucky", player.client_dvars)
        self.assertTrue(player.get_field("bz_apex_perks").get_item("lucky"))
        self.assertFalse(gsc.call(r"maps\_bz_state", "bz_state_has_perk", player, "lucky"))
        self.assertFalse(gsc.call(r"maps\_bz_state", "bz_state_has_perk_t2", player, "lucky"))
        self.assertEqual(player.client_dvars["ui_bz_apex_grenadier"], "OWNED")
        self.assertEqual(player.client_dvars["ui_bz_score"], "POINTS: 40000")

    def test_the_hold_lapses_and_a_station_open_releases_it(self) -> None:
        gsc, player = self.arrive()
        gsc.sim_time_ms += 20001
        gsc.call(BZ_STATIONS_MOD, "bz_stations_sync_player_ui", player)
        self.assertIn("ui_bz_score", player.client_dvars)

        gsc, player = self.arrive()
        gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", player, "pap", "ui")
        self.assertIn("ui_bz_pap_single_pap", player.client_dvars)

    def test_enhanced_mode_syncs_at_connect(self) -> None:
        _gsc, player = self.arrive(gauntlet="0")
        self.assertIn("ui_bz_score", player.client_dvars)

    def test_balance_watcher_sends_no_idle_traffic_or_restore_burst(self) -> None:
        gsc, player = self.arrive()
        player.set_field("score", 41000)
        gsc.call(BZ_STATIONS_MOD, "bz_stations_refresh_open_balance", player)
        self.assertEqual(player.client_dvars.station_rows(), {"ui_bz_companions_enabled": 1})
        gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", player, "perks", "ui")
        player.client_dvars.sends.clear()
        for _ in range(20):
            gsc.call(BZ_STATIONS_MOD, "bz_stations_refresh_open_balance", player)
        self.assertEqual(player.client_dvars.sends, {})
        player.set_field("score", 41500)
        for _ in range(20):
            gsc.call(BZ_STATIONS_MOD, "bz_stations_refresh_open_balance", player)
        self.assertEqual(player.client_dvars.sends, {"ui_bz_score": 1})


if __name__ == "__main__":
    unittest.main()
