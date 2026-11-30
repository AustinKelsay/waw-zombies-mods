"""Offline contract suite for P3C-T3 (#115): Companion weapon tiers and squad HUD.

Executes the real `mod/maps/_bz_companions.gsc`, `_bz_rules.gsc` and Arsenal & Squad Station
dispatch through the shared runtime:
  1. Tier prices and order (SMG -> Rifle -> LMG -> Wonder), refusals, max tier.
  2. Per-map stock weapons, each present in the committed stock zone inventory.
  3. Firing with the tier's weapon and fire rate; Wonder splash never lands on players.
  4. Persistence across rounds and the owner's down.
  5. Arsenal menu rows, station feedback.
  6. Squad HUD: one ASCII element per owner, zero leaks.
"""

from __future__ import annotations

import json
import re
import unittest

from tests.gsc_runtime import UNDEFINED
from tests.test_bz_companions import (
    ARSENAL,
    BZ_COMPANIONS_MOD,
    MOD_ROOT,
    REPO_ROOT,
    _companions,
    _hire,
    _purchase_status,
    _setup,
    _zombie,
)
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD

BZ_RULES_MOD = "maps\\_bz_rules"
ARSENAL_MENU = MOD_ROOT / "ui" / "bz_station_arsenal.menu"
STOCK_ASSETS = REPO_ROOT / "tests" / "fixtures" / "stock_map_assets.json"

# Worked examples: SMG is the hired tier; each later entry is one purchase.
TIER_WEAPONS = {
    "nazi_zombie_prototype": ("thompson", "m1garand", "mg42_bipod", "ray_gun"),
    "nazi_zombie_asylum": ("thompson", "m1garand", "mg42_bipod", "ray_gun"),
    "nazi_zombie_sumpf": ("zombie_thompson", "zombie_m1garand", "zombie_mg42", "ray_gun"),
    "nazi_zombie_factory": ("zombie_thompson", "zombie_m1garand", "zombie_mg42", "ray_gun"),
}


def _buy(gsc, player, item: str) -> list[str]:
    before = len(gsc.emitted_events)
    gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, ARSENAL, f"buy_companion:{item}")
    return gsc.emitted_events[before:]


def _upgrade(gsc, player, row: int = 1) -> str:
    return _purchase_status(_buy(gsc, player, f"upgrade_{row}"))


def _feedback(gsc, player) -> str:
    return player.client_dvars.get("ui_bz_feedback", "")


def _squad_huds(gsc) -> list:
    return [h for h in gsc.live_hud_elems if h.current_text.startswith("SQUAD")]


class TestCompanionTierRules(unittest.TestCase):
    def test_tier_prices_labels_and_order(self) -> None:
        _, gsc, _ = _setup()
        tiers = [gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", t, "nazi_zombie_factory") for t in range(4)]
        self.assertEqual([t.get_field("label") for t in tiers], ["SMG", "RIFLE", "LMG", "WONDER"])
        self.assertEqual([t.get_field("price") for t in tiers], [0, 3000, 5000, 10000])
        self.assertEqual([t.get_field("fire_interval_ms") for t in tiers], [500, 600, 300, 1000])
        # Only the Ray Gun explodes, so only it carries a splash keep-clear radius.
        self.assertEqual([t.get_field("splash_radius") for t in tiers], [0, 0, 0, 192])
        for bad in (-1, 4):
            self.assertIs(gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", bad, "nazi_zombie_factory"), UNDEFINED)

    def test_per_map_weapons_exist_in_every_stock_map_zone(self) -> None:
        stock = json.loads(STOCK_ASSETS.read_text(encoding="utf-8"))["maps"]
        _, gsc, _ = _setup()
        for map_name, expected in TIER_WEAPONS.items():
            with self.subTest(map=map_name):
                got = tuple(
                    gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", t, map_name).get_field("weapon") for t in range(4)
                )
                self.assertEqual(got, expected)
                self.assertEqual(set(got) - set(stock[map_name]["weapon"]), set())
                self.assertEqual(len(set(got)), 4)

    def test_unknown_map_falls_back_to_weapons_every_stock_map_ships(self) -> None:
        stock = json.loads(STOCK_ASSETS.read_text(encoding="utf-8"))["maps"]
        common = set.intersection(*(set(m["weapon"]) for m in stock.values()))
        _, gsc, _ = _setup()
        for t in range(4):
            self.assertIn(gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", t, "custom").get_field("weapon"), common)


class TestCompanionUpgradePurchases(unittest.TestCase):
    def test_buys_every_tier_in_order_then_refuses_past_max(self) -> None:
        for map_name, weapons in TIER_WEAPONS.items():
            with self.subTest(map=map_name):
                _, gsc, (player,) = _setup(map_name)
                _hire(gsc, player)
                (comp,) = _companions(gsc)
                self.assertEqual(comp.get_field("bz_weapon"), weapons[0])
                self.assertEqual(player.get_field("score"), 48000)
                for tier, score in ((1, 45000), (2, 40000), (3, 30000)):
                    comp.contents, comp.not_solid = 1, False
                    self.assertEqual(_upgrade(gsc, player), "ok")
                    self.assertEqual(player.get_field("score"), score)
                    self.assertEqual(comp.get_field("bz_tier"), tier)
                    self.assertEqual(comp.get_field("bz_weapon"), weapons[tier])
                    # The right hand holds exactly the current weapon; contents stay cleared after Attach.
                    held = [m for m, tag in comp.attachments if tag == "tag_weapon_right"]
                    self.assertEqual(held, [f"weapon_{weapons[tier]}"])
                    self.assertEqual((comp.contents, comp.not_solid), (0, True))
                    self.assertGreater(comp.method_log[::-1].index("attach"), comp.method_log[::-1].index("setcontents"))
                self.assertEqual(_upgrade(gsc, player), "max_tier")
                self.assertEqual(player.get_field("score"), 30000)
                self.assertEqual(comp.get_field("bz_tier"), 3)
                self.assertIn("max tier", _feedback(gsc, player))

    def test_upgrade_emits_telemetry_and_reports_feedback(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        events = _buy(gsc, player, "upgrade_1")
        (ev,) = [e for e in events if e.startswith("BZ_EVENT|COMPANION_UPGRADE|")]
        for part in ("id=1", "tier=RIFLE", "weapon=zombie_m1garand", "cost=3000"):
            self.assertIn(part, ev)
        self.assertEqual(_feedback(gsc, player), "Nikolai upgraded to RIFLE (-3000 pts)")

    def test_insufficient_points_refused_one_point_short_of_each_price(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        for tier, price in ((1, 3000), (2, 5000), (3, 10000)):
            player.set_field("score", price - 1)
            self.assertEqual(_upgrade(gsc, player), "insufficient_points")
            self.assertEqual(player.get_field("score"), price - 1)
            self.assertEqual(comp.get_field("bz_tier"), tier - 1)
            self.assertIn(f"Need {price} pts", _feedback(gsc, player))
            player.set_field("score", price)
            self.assertEqual(_upgrade(gsc, player), "ok")
            self.assertEqual(player.get_field("score"), 0)

    def test_no_item_can_skip_a_tier(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        for item in ("upgrade", "upgrade_0", "upgrade_4", "upgrade_wonder", "wonder", "upgrade_1_3", "upgrade_01"):
            with self.subTest(item=item):
                self.assertEqual(_purchase_status(_buy(gsc, player, item)), "invalid_item")
        self.assertEqual(comp.get_field("bz_tier"), 0)
        self.assertEqual(player.get_field("score"), 48000)

    def test_upgrades_are_per_companion(self) -> None:
        _, gsc, (player,) = _setup()
        for _ in range(2):
            _hire(gsc, player)
        self.assertEqual(_upgrade(gsc, player, 2), "ok")
        self.assertEqual(_upgrade(gsc, player, 2), "ok")
        self.assertEqual([c.get_field("bz_tier") for c in _companions(gsc)], [0, 2])

    def test_empty_row_is_refused_without_charging(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        self.assertEqual(_upgrade(gsc, player, 2), "no_companion")
        self.assertEqual(player.get_field("score"), 48000)
        self.assertIn("No Companion", _feedback(gsc, player))

    def test_players_only_upgrade_their_own_companions(self) -> None:
        _, gsc, (p1, p2) = _setup(player_count=2)
        _hire(gsc, p1)
        self.assertEqual(_upgrade(gsc, p2), "no_companion")
        _hire(gsc, p2)
        self.assertEqual(_upgrade(gsc, p2), "ok")
        self.assertEqual([c.get_field("bz_tier") for c in _companions(gsc)], [0, 1])
        self.assertEqual(p1.get_field("score"), 48000)

    def test_closed_gate_refuses_upgrades(self) -> None:
        _, gsc, (player,) = _setup(companions_enabled="0")
        self.assertEqual(_upgrade(gsc, player), "gate_disabled")
        self.assertEqual(player.get_field("score"), 50000)
        self.assertEqual(_squad_huds(gsc), [])


class TestCompanionTierCombat(unittest.TestCase):
    def _armed(self, tier: int, map_name: str = "nazi_zombie_factory", player_count: int = 1):
        _, gsc, players = _setup(map_name, player_count=player_count)
        _hire(gsc, players[0])
        (comp,) = _companions(gsc)
        for _ in range(tier):
            self.assertEqual(_upgrade(gsc, players[0]), "ok")
        comp.set_pos(0.0, 0.0, 0.0)
        return gsc, players, comp

    def _fire(self, gsc, comp, *times: int) -> list[str]:
        for now in times:
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, now)
        return [b["weapon"] for b in getattr(gsc, "magic_bullets", [])]

    def test_each_tier_fires_its_weapon_at_its_own_rate_credited_to_owner(self) -> None:
        for tier, interval in enumerate((500, 600, 300, 1000)):
            with self.subTest(tier=tier):
                gsc, (player,), comp = self._armed(tier)
                gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0))
                shots = self._fire(gsc, comp, 1000, 1000 + interval - 1, 1000 + interval, 1000 + 2 * interval)
                self.assertEqual(shots, [TIER_WEAPONS["nazi_zombie_factory"][tier]] * 3)
                self.assertTrue(all(b["owner"] is player for b in gsc.magic_bullets))

    def test_first_shot_of_each_weapon_is_logged(self) -> None:
        gsc, (player,), comp = self._armed(0)
        gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0))
        self._fire(gsc, comp, 1000, 2000)
        _upgrade(gsc, player)
        self._fire(gsc, comp, 3000, 4000)
        fires = [e for e in gsc.emitted_events if "|COMPANION_FIRE|" in e]
        self.assertEqual([re.search(r"weapon=(\w+)", e).group(1) for e in fires], ["zombie_thompson", "zombie_m1garand"])

    def test_wonder_uses_lmg_when_the_blast_would_reach_a_player(self) -> None:
        gsc, (player,), comp = self._armed(3)
        player.set_pos(500.0, 0.0, 0.0)
        gsc.ai_enemies.append(_zombie("Near", 600.0, 0.0))  # 100u from the owner
        self.assertEqual(self._fire(gsc, comp, 1000, 1299, 1300), ["zombie_mg42", "zombie_mg42"])

    def test_wonder_uses_lmg_when_a_teammate_stands_in_the_shot(self) -> None:
        gsc, (owner, mate), comp = self._armed(3, player_count=2)
        owner.set_pos(0.0, -60.0, 0.0)
        gsc.ai_enemies.append(_zombie("Far", 900.0, 0.0))
        mate.set_pos(400.0, 10.0, 0.0)
        self.assertEqual(self._fire(gsc, comp, 1000), ["zombie_mg42"])
        mate.set_pos(400.0, 300.0, 0.0)
        self.assertEqual(self._fire(gsc, comp, 2000), ["zombie_mg42", "ray_gun"])
        mate.set_pos(-300.0, 0.0, 0.0)  # behind the muzzle is not in the shot
        self.assertEqual(self._fire(gsc, comp, 3000)[-1], "ray_gun")


class TestCompanionTierPersistence(unittest.TestCase):
    def test_tiers_survive_rounds_and_the_owners_down(self) -> None:
        _, gsc, (player,) = _setup()
        for _ in range(3):
            _hire(gsc, player)
        for row, buys in ((1, 3), (2, 1)):
            for _ in range(buys):
                _upgrade(gsc, player, row)
        for round_num in (2, 3, 4):
            gsc.level.set_field("round_number", round_num)
            gsc.call(BZ_HOOKS_MOD, "bz_on_round_start", round_num)
        gsc.call(BZ_HOOKS_MOD, "bz_on_player_downed", player)
        comps = _companions(gsc)
        self.assertEqual([c.get_field("bz_tier") for c in comps], [3, 1, 0])
        self.assertEqual([c.get_field("bz_weapon") for c in comps], ["ray_gun", "zombie_m1garand", "zombie_thompson"])
        self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 3: WONDER RIFLE SMG"])

    def test_released_companions_take_their_tier_with_them(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        _upgrade(gsc, player)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        self.assertEqual((comp.get_field("bz_tier"), comp.get_field("bz_weapon")), (0, "zombie_thompson"))


class TestArsenalCompanionUpgradeMenu(unittest.TestCase):
    def test_rows_show_next_upgrade_and_price_per_companion(self) -> None:
        _, gsc, (player,) = _setup()
        rows = lambda: [player.client_dvars.get(f"ui_bz_companion_up{i}") for i in (1, 2, 3)]  # noqa: E731
        _hire(gsc, player)
        self.assertEqual(rows(), ["Nikolai: SMG to RIFLE (3000)", "No Companion", "No Companion"])
        _hire(gsc, player)
        _upgrade(gsc, player, 1)
        self.assertEqual(rows(), ["Nikolai: RIFLE to LMG (5000)", "Takeo: SMG to RIFLE (3000)", "No Companion"])
        _upgrade(gsc, player, 1)
        _upgrade(gsc, player, 1)
        self.assertEqual(rows()[0], "Nikolai: WONDER (MAX)")
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
        self.assertEqual(rows(), ["No Companion"] * 3)

    def test_unchanged_rows_are_not_resent(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        player.client_dvars.clear()
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sync_status_all")
        self.assertEqual([k for k in player.client_dvars if k.startswith("ui_bz_companion_up")], [])

    def test_menu_has_one_gated_button_and_label_per_row(self) -> None:
        text = ARSENAL_MENU.read_text(encoding="ascii")
        items = re.findall(r"itemDef\s*\{(.*?)\n\t\t\}", text, re.DOTALL)
        for row in (1, 2, 3):
            button = [i for i in items if f'scriptMenuResponse "buy_companion:upgrade_{row}"' in i]
            label = [i for i in items if f'dvarString( "ui_bz_companion_up{row}" )' in i]
            self.assertEqual((len(button), len(label)), (1, 1))
            for item in button + label:
                self.assertIn('when( dvarInt( "ui_bz_companions_enabled" ) == 1 )', item)
            self.assertIn("decoration", label[0])

    def test_companion_panel_items_fit_the_panel_without_overlap(self) -> None:
        text = ARSENAL_MENU.read_text(encoding="ascii")
        rects = {}
        for item in re.findall(r"itemDef\s*\{(.*?)\n\t\t\}", text, re.DOTALL):
            name = re.search(r'name\s+"([^"]+)"', item).group(1)
            if name.startswith(("bz_arsenal_p3_", "btn_companion_")):
                rects[name] = [int(v) for v in re.search(r"rect\s+(\d+) (\d+) (\d+) (\d+)", item).groups()]
        px, py, pw, ph = rects.pop("bz_arsenal_p3_panel")
        self.assertEqual(
            set(rects),
            {
                "bz_arsenal_p3_title",
                "bz_arsenal_p3_desc",
                "btn_companion_hire",
                "btn_companion_upgrade_1",
                "btn_companion_upgrade_2",
                "btn_companion_upgrade_3",
            },
        )
        self.assertLessEqual(py + ph, 418)  # footer bar
        placed = sorted(rects.items())
        for i, (name, (x, y, w, h)) in enumerate(placed):
            self.assertTrue(px <= x and x + w <= px + pw and py <= y and y + h <= py + ph, name)
            for other, (ox, oy, ow, oh) in placed[i + 1 :]:
                overlap = x < ox + ow and ox < x + w and y < oy + oh and oy < y + h
                self.assertFalse(overlap, f"{name} overlaps {other}")


class TestSquadHud(unittest.TestCase):
    def test_no_hud_before_the_first_hire(self) -> None:
        _, gsc, _ = _setup()
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sync_status_all")
        self.assertEqual(_squad_huds(gsc), [])

    def test_one_ascii_element_per_owner_updated_in_place(self) -> None:
        _, gsc, (p1, p2) = _setup(player_count=2)
        before = len(gsc.live_hud_elems)
        _hire(gsc, p1)
        (hud,) = _squad_huds(gsc)
        self.assertIs(hud.owner, p1)
        self.assertEqual(hud.current_text, "SQUAD 1: SMG")
        self.assertEqual((hud.get_field("x"), hud.get_field("y")), (-12, 100))
        self.assertTrue(hud.get_field("hidewheninmenu"))
        _hire(gsc, p1)
        _upgrade(gsc, p1, 2)
        self.assertEqual(hud.current_text, "SQUAD 2: SMG RIFLE")
        # A non-owner pays no HUD element; the owner pays exactly one for the whole squad.
        self.assertEqual(len(gsc.live_hud_elems) - before, 1)
        self.assertTrue(all(t.isascii() for t in hud.set_text_calls))

    def test_unchanged_text_is_not_reset(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (hud,) = _squad_huds(gsc)
        writes = len(hud.set_text_calls)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sync_status_all")
        self.assertEqual(len(hud.set_text_calls), writes)

    def test_release_rehire_and_end_game_leak_nothing(self) -> None:
        _, gsc, (player,) = _setup()
        before = len(gsc.live_hud_elems)
        for _ in range(3):
            _hire(gsc, player)
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
            self.assertEqual(_squad_huds(gsc), [])
        _hire(gsc, player)
        gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertEqual(_squad_huds(gsc), [])
        self.assertEqual(len(gsc.live_hud_elems), before)
        self.assertEqual(gsc.level.get_field("bz_companion_hud_elems").size, 0)
        self.assertEqual([h.destroy_count for h in gsc.hud_elems if h.current_text.startswith("SQUAD")], [1] * 4)

    def test_end_game_destroys_huds_of_players_already_gone(self) -> None:
        _, gsc, (p1, p2) = _setup(player_count=2)
        _hire(gsc, p1)
        gsc.players.remove(p1)
        gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertEqual(_squad_huds(gsc), [])

    def test_disconnect_destroys_only_that_players_hud(self) -> None:
        _, gsc, (p1, p2) = _setup(player_count=2)
        _hire(gsc, p1)
        _hire(gsc, p2)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_on_owner_disconnect", p1)
        (hud,) = _squad_huds(gsc)
        self.assertIs(hud.owner, p2)
        self.assertEqual(len(_companions(gsc)), 1)


if __name__ == "__main__":
    unittest.main()
