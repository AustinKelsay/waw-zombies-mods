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


# #384: a stock-shaped perk_hud_create()/perk_hud_destroy(), patched the way the build patches the real
# _zombiemode_perks.gsc (running-count x, then the level pointer re-packs the row).
STOCK_PERK_HUD = """perk_hud_create( perk )
{
	if ( !IsDefined( self.perk_hud ) )
	{
		self.perk_hud = [];
	}
	hud = NewClientHudElem( self );
	hud.foreground = true;
	hud.alignX = "left";
	hud.alignY = "bottom";
	hud.x = self.perk_hud.size * 30;
	hud.y = -70;
	hud SetShader( "specialty_juggernaut_zombies", 24, 24 );
	self.perk_hud[ perk ] = hud;
}

perk_hud_destroy( perk )
{
	self.perk_hud[ perk ] Destroy();
	self.perk_hud[ perk ] = undefined;
}
"""
STOCK_ROW = (("juggernog", "specialty_armorvest"), ("speed_cola", "specialty_fastreload"),
             ("double_tap", "specialty_rof"), ("quick_revive", "specialty_quickrevive"))
STANDARD_ROW = ("staminup", "mule_kick", "ap", "lightweight", "brawler")
APEX_ROW = ("double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier", "lucky")
# The fixed order: stock 4 by machine order, then Standard Perks in catalog order, then Apex Perks.
ROW_ORDER = (*(key for _, key in STOCK_ROW), *(f"bz_perk_{p}" for p in STANDARD_ROW),
             *(f"bz_apex_{a}" for a in APEX_ROW))


class TestPerkRowLayout(unittest.TestCase):
    """#384: every owned icon gets its own x, in the fixed order, after any add or remove."""

    def setUp(self) -> None:
        import sys
        scripts = Path(__file__).resolve().parent.parent / "scripts"
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        import build_mod

        self.runtime = GscRuntime(MOD_ROOT)
        for key in ("bz_enabled", "bz_perks_enabled", "gauntlet_enabled"):
            self.runtime.dvars.set(key, "1")
        self.runtime.call(PERKS, "bz_perks_register")
        self.runtime.call(HOOKS, "bz_pre_init")
        self.runtime.call(HOOKS, "bz_init")
        self.runtime.load_source_module("stock_perks", build_mod.inject_perk_row_layout_hooks(STOCK_PERK_HUD, "\n"))

    def make_player(self, name: str) -> FakePlayer:
        player = FakePlayer(name)
        player.set_field("sessionstate", "playing")
        self.runtime.players.append(player)
        self.runtime.call("maps\\_bz_state", "bz_state_ensure_init", player)
        return player

    def row(self, player: FakePlayer) -> list[tuple[str, int]]:
        slots = player.perk_hud
        if slots is UNDEFINED:
            return []
        live = [(key, slots[key]) for key in slots.keys()
                if isinstance(slots[key], FakeHudElem) and not slots[key].destroyed]
        return sorted(((key, hud.x) for key, hud in live), key=lambda item: item[1])

    def assert_packed(self, player: FakePlayer, owned: set[str], label: str) -> None:
        want = [(key, 30 * i) for i, key in enumerate(k for k in ROW_ORDER if k in owned)]
        self.assertEqual(self.row(player), want, label)
        live = [h for h in self.runtime.live_hud_elems if h.owner is player]
        self.assertEqual(len(live), len(owned), label)
        self.assertTrue(all(h.y == -70 for h in live), label)

    def set_state(self, player: FakePlayer, table: str, item: str, value: bool) -> None:
        player.get_field(table).set_item(item, value)
        self.runtime.call(PERKS, "bz_perks_sync_perk_icons", player)

    def add(self, player: FakePlayer, key: str, source: str) -> None:
        if key.startswith("bz_apex_"):
            self.set_state(player, "bz_apex_perks", key[len("bz_apex_"):], True)
        elif key.startswith("bz_perk_"):
            self.set_state(player, "bz_perks", key[len("bz_perk_"):], True)
        elif source == "stock":
            self.runtime.call_on(player, "stock_perks", "perk_hud_create", key)
        else:
            self.runtime.call(CARRYOVER, "create_perk_hud_icon", player, key)

    def remove(self, player: FakePlayer, key: str, source: str) -> None:
        if key.startswith("bz_apex_"):
            self.set_state(player, "bz_apex_perks", key[len("bz_apex_"):], False)
        elif key.startswith("bz_perk_"):
            self.set_state(player, "bz_perks", key[len("bz_perk_"):], False)
        elif source == "stock":
            self.runtime.call_on(player, "stock_perks", "perk_hud_destroy", key)
        else:
            self.runtime.call(CARRYOVER, "destroy_perk_hud_icon", player, key)

    def test_issue_384_full_row_is_fifteen_unique_slots_in_the_fixed_order(self) -> None:
        player = self.make_player("full row")
        owned: set[str] = set()
        # Bought back to front: Apex first, stock last, so a running count would put each one elsewhere.
        for key in reversed(ROW_ORDER):
            self.add(player, key, "stock")
            owned.add(key)
            self.assert_packed(player, owned, f"after adding {key}")
        self.assertEqual([x for _, x in self.row(player)], [30 * i for i in range(15)])

    def test_issue_384_any_owned_set_after_adds_and_removes_from_every_source(self) -> None:
        import random

        rng = random.Random(384)
        for trial in range(60):
            with self.subTest(trial=trial):
                player = self.make_player(f"trial {trial}")
                sources = {key: rng.choice(("stock", "carryover")) for _, key in STOCK_ROW}
                owned: set[str] = set()
                for step in range(rng.randint(4, 30)):
                    key = rng.choice(ROW_ORDER)
                    if key in owned:
                        self.remove(player, key, sources.get(key, ""))
                        owned.discard(key)
                    else:
                        self.add(player, key, sources.get(key, ""))
                        owned.add(key)
                    self.assert_packed(player, owned, f"step {step} {key}")

    def test_issue_384_a_gap_left_by_one_source_is_closed_for_the_next_icon(self) -> None:
        # The Playtest 6 shape: stock Juggernog and Speed Cola, a carried Double Tap, and Stamin-Up.
        player = self.make_player("gap")
        self.add(player, "specialty_armorvest", "stock")
        self.add(player, "specialty_fastreload", "stock")
        self.add(player, "specialty_rof", "carryover")
        self.add(player, "bz_perk_staminup", "")
        # Stock loses Speed Cola on its own (a running count would now draw the next icon at x = 90,
        # on top of Stamin-Up).
        self.remove(player, "specialty_fastreload", "stock")
        self.assert_packed(player, {"specialty_armorvest", "specialty_rof", "bz_perk_staminup"}, "after the gap")
        self.add(player, "bz_apex_lucky", "")
        self.add(player, "specialty_fastreload", "stock")
        self.assertEqual(self.row(player), [("specialty_armorvest", 0), ("specialty_fastreload", 30),
                                            ("specialty_rof", 60), ("bz_perk_staminup", 90), ("bz_apex_lucky", 120)])

    def test_issue_384_a_down_and_rebuy_repacks_the_row(self) -> None:
        player = self.make_player("down")
        for key in ROW_ORDER:
            self.add(player, key, "carryover")
        player.set_field("in_last_stand", True)
        self.runtime.call(HOOKS, "bz_on_player_downed", player)
        for _, key in STOCK_ROW:
            self.runtime.call(CARRYOVER, "handle_carried_perk_lost", player, key)
        player.set_field("in_last_stand", False)
        self.runtime.call(HOOKS, "bz_on_player_revived", player, player)
        self.assertEqual(self.row(player), [])
        owned = set()
        for key in ("bz_apex_grenadier", "bz_perk_brawler", "bz_perk_staminup", "bz_apex_double_ammo"):
            self.add(player, key, "")
            owned.add(key)
            self.assert_packed(player, owned, f"re-buy {key}")

    def test_issue_384_without_base_zombies_the_carried_icon_keeps_the_stock_running_count(self) -> None:
        runtime = GscRuntime(MOD_ROOT)
        runtime.dvars.set("gauntlet_enabled", "1")
        player = FakePlayer("classic")
        runtime.players.append(player)
        runtime.call(CARRYOVER, "create_perk_hud_icon", player, JUGGERNOG)
        second = runtime.call(CARRYOVER, "create_perk_hud_icon", player, "specialty_rof")
        self.assertEqual(second.x, 30)
