"""Lightweight Tier I and carryover contracts (ADR-0009): sprint, fall damage, HUD icon, ledger.

The Tier II jump is in ``tests/test_bz_lightweight_jump.py``; live behaviour is proven by
``tests/scenarios/lightweight_station_buy.py`` and ``lightweight_fall_sprint.py``.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from tests.gsc_runtime import FakeDvarStore, GscArray, UNDEFINED
from tests.waw_sim.domains.classes import BzClassesRuntime, ClassFakeEntity

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import generate_bz_weapon_models as bz_models  # noqa: E402

MOD_ROOT = REPO_ROOT / "mod"
HOOKS = "maps\\_bz_hooks"
PERKS = "maps\\_bz_perks"
RULES = "maps\\_bz_rules"
STATE = "maps\\_bz_state"
BRIDGE = "maps\\_bz_gauntlet_bridge"
FALL = ("MOD_FALLING", "none")


class LightweightCase(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzClassesRuntime(MOD_ROOT, self.dvars)
        self.p1 = ClassFakeEntity("PlayerOne", ent_num=0, origin=(0, 0, 64))
        self.p1.set_field("score", 50000)
        self.p1.give_weapon("thompson", make_current=True)
        self.gsc.players.append(self.p1)
        for gate in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled"):
            self.dvars.set(gate, "1")
        self.gsc.call(HOOKS, "bz_pre_init")
        self.gsc.call(HOOKS, "bz_init")

    def buy(self, *tokens: str, player=None) -> None:
        for token in tokens:
            self.gsc.call(HOOKS, "bz_on_menu_response", player or self.p1, "bz_station_perks", token)

    def fall(self, damage: int = 40, player=None):
        player = player or self.p1
        pos = GscArray([0, 0, 0])
        return self.gsc.call_on(
            player, HOOKS, "bz_player_damage_override", UNDEFINED, UNDEFINED, damage, 0, FALL[0], FALL[1],
            pos, pos, "none", 0, 0,
        )


class TestLightweightTierOne(LightweightCase):
    def test_prices_are_2500_then_5000_and_tier_two_needs_tier_one(self) -> None:
        self.buy("buy_t2:lightweight")
        self.assertEqual(self.p1.get_field("score"), 50000)
        self.buy("buy_perk:lightweight")
        self.assertEqual(self.p1.get_field("score"), 47500)
        self.buy("buy_t2:lightweight")
        self.assertEqual(self.p1.get_field("score"), 42500)
        self.assertTrue(self.gsc.call(STATE, "bz_state_has_perk_t2", self.p1, "lightweight"))

    def test_tier_one_gives_the_longer_sprint_through_the_stock_perk_and_the_solo_dvar(self) -> None:
        self.buy("buy_perk:lightweight")
        self.assertTrue(self.p1.has_perk("specialty_longersprint"))
        self.assertEqual(self.p1.client_dvars["player_sprinttime"], "6")
        self.assertNotIn("player_sprintspeedscale", self.p1.client_dvars, "no sprint speed bonus")
        self.assertEqual(self.gsc.call(RULES, "bz_get_lightweight_sprint_time"), 6)

    def test_staminup_keeps_its_longer_sprint(self) -> None:
        self.buy("buy_perk:staminup", "buy_perk:lightweight")
        self.assertEqual(self.p1.client_dvars["player_sprinttime"], "8")

    def test_tier_one_takes_no_fall_damage_and_the_control_does(self) -> None:
        self.assertGreater(self.fall(), 0)
        self.buy("buy_perk:lightweight")
        self.assertEqual(self.fall(), 0)
        self.buy("buy_t2:lightweight")
        self.assertEqual(self.fall(), 0)

    def test_other_damage_is_still_taken_with_lightweight(self) -> None:
        self.buy("buy_perk:lightweight")
        pos = GscArray([0, 0, 0])
        dmg = self.gsc.call_on(
            self.p1, HOOKS, "bz_player_damage_override", UNDEFINED, UNDEFINED, 40, 0, "MOD_MELEE", "none",
            pos, pos, "none", 0, 0,
        )
        self.assertGreater(dmg, 0)

    def test_tier_one_alone_has_no_jump_boost(self) -> None:
        self.buy("buy_perk:lightweight")
        self.p1.on_ground = False
        self.p1.set_velocity(100, 0, 250)
        for _ in range(4):
            self.gsc.call(PERKS, "bz_lightweight_movement_tick", self.p1)
        self.assertEqual(self.p1.velocity_calls, [])

    def test_going_down_loses_the_perk_its_sprint_and_its_fall_immunity(self) -> None:
        self.buy("buy_perk:lightweight", "buy_t2:lightweight")
        self.gsc.call(HOOKS, "bz_on_player_downed", self.p1)
        self.assertFalse(self.gsc.call(STATE, "bz_state_has_perk", self.p1, "lightweight"))
        self.assertFalse(self.p1.has_perk("specialty_longersprint"))
        self.assertGreater(self.fall(), 0)

    def test_the_perk_is_the_ninth_of_ten(self) -> None:
        ids = self.gsc.call(RULES, "bz_get_standard_perk_ids").to_list()
        self.assertEqual(len(ids), 10)  # Brawler (ADR-0011) is the tenth
        self.assertEqual(ids[8], "lightweight")
        self.assertEqual(self.gsc.call(RULES, "bz_get_item_display_name", "perk", "lightweight"), "Lightweight")
        self.assertEqual(self.gsc.call(RULES, "bz_get_item_display_name", "perk_t2", "lightweight"), "Lightweight II")
        self.assertEqual(self.gsc.call(RULES, "bz_get_standard_perk_price", "lightweight"), 2500)
        self.assertEqual(self.gsc.call(RULES, "bz_get_perk_t2_price", "lightweight"), 5000)

    def test_item_info_text_says_what_each_tier_does(self) -> None:
        for tier in ("perk", "perk_t2"):
            text = self.gsc.call(RULES, "bz_get_item_info", tier, "lightweight")
            self.assertTrue(str(text), tier)


class TestLightweightHudAndLedger(LightweightCase):
    def test_icon_appears_on_purchase_changes_with_tier_two_and_clears_on_down(self) -> None:
        self.buy("buy_perk:lightweight")
        icon = self.p1.get_field("perk_hud")["bz_perk_lightweight"]
        self.assertEqual(icon.shader_history[-1], ("bz_icon_perk_lightweight", 24, 24))
        self.assertEqual((icon.x, icon.y), (0, -70))
        self.buy("buy_t2:lightweight")
        self.assertIs(self.p1.get_field("perk_hud")["bz_perk_lightweight"], icon)
        self.assertEqual(icon.shader_history[-1][0], "bz_icon_perk_lightweight_t2")
        self.gsc.call(HOOKS, "bz_on_player_downed", self.p1)
        self.assertIs(self.p1.get_field("perk_hud")["bz_perk_lightweight"], UNDEFINED)

    def test_two_linked_icon_materials_are_generated_and_precached(self) -> None:
        names = [m for m in bz_models.ALL_CUSTOM_MATERIALS if "lightweight" in m]
        self.assertEqual(sorted(names), ["bz_icon_perk_lightweight", "bz_icon_perk_lightweight_t2"])
        source = (MOD_ROOT / "maps" / "_bz_perks.gsc").read_text()
        for name in names:
            self.assertIn(name, bz_models.HUD_ICON_MATERIALS)
            self.assertIn(f'PrecacheShader( "{name}" );', source)

    def test_the_perk_round_trips_through_the_gauntlet_ledger(self) -> None:
        self.buy("buy_perk:lightweight", "buy_t2:lightweight")
        raw = self.gsc.call(BRIDGE, "encode_perks_record", self.p1)
        self.assertEqual(raw, "lw|lw|-")
        record = self.gsc.call(BRIDGE, "parse_perks_record", raw)
        self.assertEqual((record.t1.to_list(), record.t2.to_list()), (["lightweight"], ["lightweight"]))

    def test_tier_one_only_round_trips_as_tier_one(self) -> None:
        self.buy("buy_perk:lightweight")
        raw = self.gsc.call(BRIDGE, "encode_perks_record", self.p1)
        self.assertEqual(raw, "lw|-|-")
        record = self.gsc.call(BRIDGE, "parse_perks_record", raw)
        self.assertEqual((record.t1.to_list(), record.t2.to_list()), (["lightweight"], []))


if __name__ == "__main__":
    unittest.main()
