"""Perk Station and Gauntlet carryover HUD layout, exercised against real GSC."""

from pathlib import Path
import unittest

from tests.waw_sim import FakeHudElem, FakePlayer, GscRuntime, UNDEFINED

MOD_ROOT = Path(__file__).resolve().parent.parent / "mod"
HOOKS = r"maps\_bz_hooks"
PERKS = r"maps\_bz_perks"
CARRYOVER = r"maps\_gauntlet_perks"
FACTORY = "nazi_zombie_factory"
ASYLUM = "nazi_zombie_asylum"
JUGGERNOG = "specialty_armorvest"
STAMINUP = "bz_perk_staminup"


class TestPerkHudLayoutContract(unittest.TestCase):
    def setUp(self) -> None:
        self.runtime = GscRuntime(MOD_ROOT)
        for key in ("bz_enabled", "bz_perks_enabled", "gauntlet_enabled"):
            self.runtime.dvars.set(key, "1")
        self.runtime.call(PERKS, "bz_perks_register")
        self.runtime.call(HOOKS, "bz_pre_init")
        self.runtime.call(HOOKS, "bz_init")
        self.player = self.make_player()

    def make_player(self) -> FakePlayer:
        player = FakePlayer("Perk Station buyer")
        player.set_field("guid", "123456")
        player.set_field("score", 50000)
        player.set_field("sessionstate", "playing")
        self.runtime.players.append(player)
        return player

    def buy(self, player: FakePlayer, token: str) -> None:
        self.assertTrue(self.runtime.call(HOOKS, "bz_on_menu_response", player, "bz_station_perks", token))

    def icon(self, player: FakePlayer, slot: str):
        slots = player.perk_hud
        return slots[slot] if slots is not UNDEFINED else UNDEFINED

    def assert_icon(self, player: FakePlayer, slot: str, shader: str, x: int) -> FakeHudElem:
        icon = self.icon(player, slot)
        self.assertIsInstance(icon, FakeHudElem)
        self.assertIs(icon.owner, player)
        self.assertIn(icon, self.runtime.live_hud_elems)
        self.assertEqual(icon.shader_history[-1], (shader, 24, 24))
        self.assertEqual((icon.x, icon.y), (x, -70))
        self.assertEqual((icon.alignx, icon.aligny), ("left", "bottom"))
        return icon

    def down_and_revive(self, player: FakePlayer) -> None:
        player.set_field("in_last_stand", True)
        self.runtime.call(HOOKS, "bz_on_player_downed", player)
        player.set_field("in_last_stand", False)
        self.runtime.call(HOOKS, "bz_on_player_revived", player, player)

    def test_issue_129_tier_one_stock_station_purchases_draw_and_rebuild_icons(self) -> None:
        wanted = (
            ("juggernog", "specialty_armorvest", "specialty_juggernaut_zombies", 0),
            ("speed_cola", "specialty_fastreload", "specialty_fastreload_zombies", 30),
            ("double_tap", "specialty_rof", "specialty_doubletap_zombies", 60),
            ("quick_revive", "specialty_quickrevive", "specialty_quickrevive_zombies", 90),
        )
        for game_map in (FACTORY, ASYLUM):
            for buyer in ("first buyer", "second buyer"):
                with self.subTest(game_map=game_map, buyer=buyer):
                    self.runtime.level.set_field("script", game_map)
                    player = self.make_player()
                    previous: list[FakeHudElem] = []
                    for _life in range(2):  # first buy, then a re-buy after down and revive
                        icons = []
                        for token, slot, shader, x in wanted:
                            self.assertFalse(player.has_perk(slot))
                            self.buy(player, "buy_perk:" + token)
                            self.assertTrue(player.has_perk(slot))
                            icons.append(self.assert_icon(player, slot, shader, x))
                        self.assertEqual([h for h in self.runtime.live_hud_elems if h.owner is player], icons)
                        self.assertTrue(all(icon not in previous for icon in icons))
                        # Tier 2 reuses the Tier 1 element in its slot.
                        self.buy(player, "buy_t2:juggernog")
                        self.assertIs(self.assert_icon(player, JUGGERNOG, "bz_icon_perk_jugg_t2", 0), icons[0])
                        self.down_and_revive(player)
                        self.assertTrue(all(self.icon(player, slot) is UNDEFINED for _, slot, _, _ in wanted))
                        self.assertEqual([icon.destroy_count for icon in icons], [1, 1, 1, 1])
                        self.assertEqual([h for h in self.runtime.live_hud_elems if h.owner is player], [])
                        previous = icons

    def test_issue_129_every_map_precaches_the_tier_one_stock_icons(self) -> None:
        # Nacht has no stock vending machines, so nothing else precaches these in Enhanced Mode.
        source = (MOD_ROOT / "maps" / "_bz_perks.gsc").read_text()
        pre_init = source.split("bz_perks_pre_init()", 1)[1].split("\n}", 1)[0]
        for shader in ("specialty_juggernaut_zombies", "specialty_fastreload_zombies",
                       "specialty_doubletap_zombies", "specialty_quickrevive_zombies"):
            self.assertIn(f'PrecacheShader( "{shader}" );', pre_init)

    def test_issue_129_stock_vending_icon_is_left_to_stock(self) -> None:
        # Stock sets the perk 0.1 s before it creates its own icon: the Station sync that runs in
        # between must not draw a second one.
        self.player.give_perk(JUGGERNOG)
        self.runtime.call(PERKS, "bz_perks_sync_stock_perks", self.player)
        self.assertIs(self.icon(self.player, JUGGERNOG), UNDEFINED)
        self.assertEqual(self.runtime.hud_elems, [])

    def test_issue_129_station_refuses_perks_while_a_stock_bottle_is_in_hand(self) -> None:
        # Stock has charged but not set the perk or drawn its icon: a Station buy here used to
        # charge twice and leave an orphan icon.
        for bottle in ("jugg", "sleight", "doubletap", "revive"):
            for token in ("buy_perk:juggernog", "buy_perk:staminup", "buy_t2:juggernog"):
                with self.subTest(bottle=bottle, token=token):
                    player = self.make_player()
                    if token.startswith("buy_t2"):
                        self.buy(player, "buy_perk:juggernog")
                    before = player.get_field("score")
                    icons = list(self.runtime.live_hud_elems)
                    player.give_weapon(f"zombie_perk_bottle_{bottle}")
                    self.buy(player, token)
                    self.assertEqual(player.get_field("score"), before)
                    self.assertEqual(self.runtime.live_hud_elems, icons)
                    self.assertEqual(player.has_perk("specialty_longersprint"), False)
                    player.weapons.discard(f"zombie_perk_bottle_{bottle}")
                    self.buy(player, token)
                    self.assertLess(player.get_field("score"), before)

    def test_issue_129_owned_icon_flag_is_cleared_on_down_before_a_stock_rebuy(self) -> None:
        self.buy(self.player, "buy_perk:juggernog")
        self.down_and_revive(self.player)
        self.player.give_perk(JUGGERNOG)
        self.runtime.call(PERKS, "bz_perks_sync_stock_perks", self.player)
        self.assertIs(self.icon(self.player, JUGGERNOG), UNDEFINED)
        self.assertEqual(self.runtime.live_hud_elems, [])

    def test_standard_tiers_rebuy_and_stock_carryover_share_stock_layout(self) -> None:
        self.buy(self.player, "buy_perk:staminup")
        first = self.assert_icon(self.player, STAMINUP, "bz_icon_perk_staminup", 0)
        self.buy(self.player, "buy_t2:staminup")
        self.assertIs(self.assert_icon(self.player, STAMINUP, "bz_icon_perk_staminup_t2", 0), first)
        self.assertEqual(self.runtime.hud_elems, [first])

        self.down_and_revive(self.player)
        self.assertIs(self.icon(self.player, STAMINUP), UNDEFINED)
        self.assertEqual(first.destroy_count, 1)
        self.assertEqual(self.runtime.live_hud_elems, [])
        self.buy(self.player, "buy_perk:staminup")
        rebought = self.assert_icon(self.player, STAMINUP, "bz_icon_perk_staminup", 0)
        self.assertNotEqual(rebought.elem_id, first.elem_id)

        # Stock vending granted this specialty before Gauntlet checkpoints the player.
        self.player.give_perk(JUGGERNOG)
        saved = self.runtime.call(CARRYOVER, "snapshot_player_perks", self.player, FACTORY)
        self.assertEqual(saved.to_list(), [JUGGERNOG])
        self.runtime.call(HOOKS, "bz_on_player_downed", self.player)
        self.assertEqual(rebought.destroy_count, 1)
        self.assertEqual(self.runtime.live_hud_elems, [])

        self.runtime.level.set_field("script", ASYLUM)
        next_stage = self.make_player()
        restored = self.runtime.call(CARRYOVER, "restore_player_perks", next_stage, ASYLUM)
        self.assertEqual(restored.to_list(), [JUGGERNOG])
        carried = self.assert_icon(next_stage, JUGGERNOG, "specialty_juggernaut_zombies", 0)
        self.buy(next_stage, "buy_perk:staminup")
        staminup = self.assert_icon(next_stage, STAMINUP, "bz_icon_perk_staminup", 30)
        self.buy(next_stage, "buy_t2:juggernog")
        self.assertIs(self.assert_icon(next_stage, JUGGERNOG, "bz_icon_perk_jugg_t2", 0), carried)
        self.assertEqual(self.runtime.hud_elems, [first, rebought, carried, staminup])
        self.assertEqual(self.runtime.live_hud_elems, [carried, staminup])

        self.runtime.call(HOOKS, "bz_on_player_downed", next_stage)
        self.runtime.call(CARRYOVER, "handle_carried_perk_lost", next_stage, JUGGERNOG)
        self.assertEqual(self.runtime.live_hud_elems, [])
        self.assertEqual([hud.destroy_count for hud in self.runtime.hud_elems], [1, 1, 1, 1])
