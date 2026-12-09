"""Offline contracts for Lucky (PT2-T4, #132).

Worked examples come from #132 and the stock scripts (extracted read-only from the installed
fastfiles): a stock kill drops a powerup when its 0-99 roll is 0-2 (3%) or when the score-threshold
flag ``zombie_drop_item`` is set, and never once ``powerup_drop_count`` has reached 4 for the round.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_mod  # noqa: E402
import generate_bz_weapon_models as bz_models  # noqa: E402

from tests.waw_sim import FakePlayer, GscArray, GscRuntime, UNDEFINED  # noqa: E402

HOOKS = r"maps\_bz_hooks"
PERKS = r"maps\_bz_perks"
RULES = r"maps\_bz_rules"
BRIDGE = r"maps\_bz_gauntlet_bridge"
DROPS = r"maps\_zombiemode_powerups_bz_test"
MENU = MOD_ROOT / "ui" / "bz_station_perks.menu"

# Minimal stand-in for stock powerup_drop(): same gates and bookkeeping, no world entities.
# Nacht, Verruckt and Shi No Numa compare the cap with ==, Der Riese with >=.
STOCK_DROP = """powerup_drop(drop_point)
{{
	rand_drop = randomint(100);

	if( level.powerup_drop_count {cmp} level.zombie_vars["zombie_powerup_drop_max_per_round"] )
	{{
		println( "^3POWERUP DROP EXCEEDED THE MAX PER ROUND!" );
		return;
	}}

	// some guys randomly drop, but most of the time they check for the drop flag
	if (rand_drop > 2)
	{{
		if (!level.zombie_vars["zombie_drop_item"])
		{{
			return;
		}}
	}}

	if(!level.valid_drop)
	{{
		return;
	}}

	level.powerup_drop_count++;

	level.zombie_vars["zombie_drop_item"] = 0;
}}

special_powerup_drop(drop_point)
{{
// 	if( level.powerup_drop_count == level.zombie_vars["zombie_powerup_drop_max_per_round"] )
}}
"""
STOCK_SPAWNER = """zombie_death_points( origin, mod, hit_location, player{extra} )
{{
	level thread maps\\_zombiemode_powerups::powerup_drop( origin );

	if( !IsDefined( player ) || !IsPlayer( player ) )
	{{
		return;
	}}
}}
"""
BOTH = ("==", ">=")


class LuckyCase(unittest.TestCase):
    def boot(self, *, cmp: str = "==", enabled: bool = True, seed: int = 1337, players: int = 1) -> GscRuntime:
        rt = GscRuntime(MOD_ROOT, rng_seed=seed)
        for key in ("bz_enabled", "bz_perks_enabled"):
            rt.dvars.set(key, "1" if enabled else "0")
        self.players = [FakePlayer(f"P{i}") for i in range(players)]
        for i, p in enumerate(self.players):
            p.set_field("score", 100000)
            p.set_field("guid", str(i + 1))
            p.set_field("sessionstate", "playing")
            rt.players.append(p)
        rt.call(PERKS, "bz_perks_register")
        rt.call(HOOKS, "bz_pre_init")
        rt.call(HOOKS, "bz_init")
        patched = build_mod.inject_powerup_drop_hooks(STOCK_DROP.format(cmp=cmp).encode("latin1"), "test")
        rt.load_source_module(DROPS, patched.decode("latin1"))
        zvars = GscArray()
        zvars.set_item("zombie_powerup_drop_max_per_round", 4)
        zvars.set_item("zombie_drop_item", 0)
        rt.level.set_field("zombie_vars", zvars)
        rt.level.set_field("powerup_drop_count", 0)
        rt.level.set_field("valid_drop", True)
        self.rt = rt
        return rt

    def buy(self, *tokens: str, player: FakePlayer | None = None) -> None:
        for token in tokens:
            self.rt.call(HOOKS, "bz_on_menu_response", player or self.players[0], "bz_station_perks", token)

    @property
    def count(self) -> int:
        return self.rt.level.get_field("powerup_drop_count")

    def new_round(self) -> None:
        self.rt.level.set_field("powerup_drop_count", 0)

    def kill(self, killer=UNDEFINED, *, flag: bool = False) -> bool:
        """One zombie kill; True when a powerup dropped."""
        if flag:
            self.rt.level.get_field("zombie_vars").set_item("zombie_drop_item", 1)
        before = self.count
        self.rt.call(DROPS, "powerup_drop", GscArray([0, 0, 0]), killer)
        return self.count > before

    def script_rng(self, *rolls: int) -> None:
        """Serve exact RandomInt results: stock's 0-99 drop roll, then Lucky's 0-99 bonus roll."""
        queue = list(rolls)
        test = self

        class Scripted:
            def randrange(self, lo, hi):
                test.assertTrue(queue, "unexpected RandomInt")
                value = queue.pop(0)
                test.assertTrue(lo <= value < hi, value)
                return value

        self.rt._rng = Scripted()
        self.rolls = queue


class TestLuckyCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self.rt = GscRuntime(MOD_ROOT)

    def test_lucky_is_a_one_tier_apex_perk_at_10000(self) -> None:
        self.assertNotIn("lucky", self.rt.call(RULES, "bz_get_standard_perk_ids").to_list())
        self.assertNotIn("lucky", self.rt.call(RULES, "bz_get_perk_t2_ids").to_list())
        self.assertEqual(len(self.rt.call(RULES, "bz_get_apex_perk_ids").to_list()), 6)
        self.assertIn("lucky", self.rt.call(RULES, "bz_get_apex_perk_ids").to_list())
        self.assertEqual(self.rt.call(RULES, "bz_get_apex_perk_price", "lucky"), 10000)
        self.assertIs(self.rt.call(RULES, "bz_get_standard_perk_price", "lucky"), UNDEFINED)
        self.assertIs(self.rt.call(RULES, "bz_get_perk_t2_price", "LUCKY"), UNDEFINED)
        self.assertEqual(self.rt.call(RULES, "bz_get_item_display_name", "apex", "lucky"), "Lucky")
        self.assertIs(self.rt.call(RULES, "bz_get_item_display_name", "perk_t2", "lucky"), UNDEFINED)

    def test_bonus_percent_is_flat_33(self) -> None:
        self.assertEqual(self.rt.call(RULES, "bz_get_lucky_bonus_pct"), 33)


class TestLuckyDropMath(LuckyCase):
    def rate(self, tokens, kills=12000, *, flag_every=20, cmp="==") -> tuple[int, int]:
        self.boot(cmp=cmp, players=2)
        self.buy(*tokens)
        total = []
        for killer in self.players:
            drops = 0
            for i in range(kills):
                self.new_round()  # the round cap is tested on its own
                drops += self.kill(killer, flag=i % flag_every == 0)
            total.append(drops)
        return total[0], total[1]

    def test_owner_gets_about_33_percent_more_drops_than_a_teammate(self) -> None:
        baseline_owner, baseline_mate = self.rate(())
        for tokens, want in ((("buy_apex:lucky",), 1.33),):
            with self.subTest(want=want):
                owner, mate = self.rate(tokens)
                self.assertAlmostEqual(owner / baseline_mate, want, delta=0.10)
                self.assertAlmostEqual(mate / baseline_mate, 1.0, delta=0.05)
        self.assertAlmostEqual(baseline_owner / baseline_mate, 1.0, delta=0.05)

    def test_a_drop_that_wins_the_bonus_roll_gives_exactly_one_extra_drop(self) -> None:
        for tokens, win, lose in ((("buy_apex:lucky",), 32, 33),):
            with self.subTest(tokens=tokens):
                self.boot()
                self.buy(*tokens)
                owner = self.players[0]
                # Stock roll 2 drops; the losing bonus roll arms nothing; roll 3 does not drop.
                self.script_rng(2, lose, 3)
                self.assertTrue(self.kill(owner))
                self.assertFalse(self.kill(owner))
                # A winning roll makes the next no-drop kill drop, and that bonus rolls no bonus itself.
                self.script_rng(2, win, 99, 99)
                self.assertTrue(self.kill(owner))
                self.assertTrue(self.kill(owner))
                self.assertFalse(self.kill(owner))
                self.assertEqual(self.rolls, [])

    def test_score_threshold_drops_earn_the_bonus_and_never_spend_it(self) -> None:
        self.boot()
        self.buy("buy_apex:lucky")
        owner = self.players[0]
        self.script_rng(99, 0, 99, 33, 99)
        self.assertTrue(self.kill(owner, flag=True))  # arms
        self.assertTrue(self.kill(owner, flag=True))  # stock flag drop, the armed bonus stays
        self.assertTrue(self.kill(owner))  # the bonus
        self.assertEqual(self.rolls, [])

    def test_a_kill_outside_the_playable_area_keeps_the_bonus(self) -> None:
        self.boot()
        self.buy("buy_apex:lucky")
        owner = self.players[0]
        self.script_rng(2, 0, 99, 99)
        self.assertTrue(self.kill(owner))
        self.rt.level.set_field("valid_drop", False)
        self.assertFalse(self.kill(owner))
        self.rt.level.set_field("valid_drop", True)
        self.rt.sim_time_ms += 500
        self.assertTrue(self.kill(owner))

    def test_simultaneous_kills_cannot_spend_one_bonus_twice(self) -> None:
        self.boot()
        self.buy("buy_apex:lucky")
        owner = self.players[0]
        owner.set_field("bz_lucky_bonus", 1)
        first = self.rt.call(HOOKS, "bz_powerup_drop_plan", 99, owner)
        second = self.rt.call(HOOKS, "bz_powerup_drop_plan", 99, owner)
        self.assertEqual((first.rand_drop, second.rand_drop), (0, 99))

    def test_downed_owner_loses_the_perk_and_the_armed_bonus(self) -> None:
        self.boot()
        self.buy("buy_apex:lucky")
        owner = self.players[0]
        owner.set_field("bz_lucky_bonus", 1)
        self.rt.call(HOOKS, "bz_on_player_downed", owner)
        self.assertEqual(owner.get_field("bz_lucky_bonus"), 0)
        self.script_rng(99, 99)
        self.assertFalse(self.kill(owner))
        self.buy("buy_apex:lucky")
        self.assertFalse(self.kill(owner))

    def test_world_and_companion_kills_use_stock_odds(self) -> None:
        self.boot()
        self.buy("buy_apex:lucky")
        self.script_rng(2, 3)
        self.assertTrue(self.kill(UNDEFINED))
        self.assertFalse(self.kill(UNDEFINED))


class TestLuckyRoundCap(LuckyCase):
    def fill(self, killer, limit=12) -> int:
        drops = 0
        for _ in range(limit):
            drops += self.kill(killer, flag=True)
        return drops

    def test_cap_is_4_stock_5_lucky_on_both_stock_comparisons(self) -> None:
        for cmp in BOTH:
            for tokens, cap in (((), 4), (("buy_apex:lucky",), 5)):
                with self.subTest(cmp=cmp, cap=cap):
                    self.boot(cmp=cmp)
                    self.buy(*tokens)
                    self.assertEqual(self.fill(self.players[0]), cap)
                    self.new_round()
                    self.assertEqual(self.fill(self.players[0]), cap)

    def test_teammate_stays_on_the_stock_cap_after_the_owner_passes_it(self) -> None:
        # Stock's == would never match again once the owner's drops passed 4.
        for cmp in BOTH:
            with self.subTest(cmp=cmp):
                self.boot(cmp=cmp, players=2)
                owner, mate = self.players
                self.buy("buy_apex:lucky")
                self.fill(owner)
                self.assertEqual(self.count, 5)
                self.assertEqual(self.fill(mate), 0)

    def test_bonus_drops_do_not_eat_the_teammates_four(self) -> None:
        self.boot(players=2)
        owner, mate = self.players
        self.buy("buy_apex:lucky")
        self.script_rng(2, 0, 99, *[99] * 15)
        self.kill(owner)
        self.kill(owner)  # bonus
        self.assertEqual(self.count, 2)
        self.assertEqual(self.fill(mate), 3)  # with the owner's stock drop: 4 non-bonus drops
        self.assertEqual(self.fill(mate, 3), 0)

    def arm(self, owner: FakePlayer, bonuses: int) -> None:
        owner.set_field("bz_lucky_bonus", bonuses)

    def test_armed_bonuses_never_push_the_round_past_the_tier_cap(self) -> None:
        for cmp in BOTH:
            for tokens, cap in ((("buy_apex:lucky",), 5),):
                for armed in (2, 3, 8):
                    with self.subTest(cmp=cmp, cap=cap, armed=armed):
                        self.boot(cmp=cmp)
                        self.buy(*tokens)
                        owner = self.players[0]
                        self.arm(owner, armed)
                        for _ in range(30):
                            self.kill(owner)
                            owner.set_field("bz_lucky_spend_until", 0)
                        self.fill(owner)
                        self.assertEqual(self.count, cap)
                        self.assertEqual(self.rt.level.get_field("bz_lucky_bonus_drops"), cap - 4)
                        self.assertGreater(owner.get_field("bz_lucky_bonus"), 0)

    def test_last_rounds_bonuses_never_raise_this_rounds_cap(self) -> None:
        # Also when a drop that waited for its spawn slot lands after stock's reset.
        for late_drop in (0, 1):
            with self.subTest(late_drop=late_drop):
                self.boot(players=2)
                owner, mate = self.players
                self.buy("buy_apex:lucky")
                self.arm(owner, 1)
                for _ in range(30):
                    self.kill(owner)
                self.assertEqual(self.rt.level.get_field("bz_lucky_bonus_drops"), 1)
                self.fill(owner)
                self.assertEqual(self.count, 5)
                self.rt.level.set_field("powerup_drop_count", late_drop)
                self.kill(mate, flag=True)
                self.assertEqual(self.rt.level.get_field("bz_lucky_bonus_drops"), 0)
                self.assertEqual(self.fill(mate), 3 - late_drop)

    def test_bonus_waits_for_the_next_round_when_the_raised_cap_is_full(self) -> None:
        self.boot()
        self.buy("buy_apex:lucky")
        owner = self.players[0]
        self.rt.level.set_field("powerup_drop_count", 5)
        owner.set_field("bz_lucky_bonus", 1)
        self.script_rng(99, 99)
        self.assertFalse(self.kill(owner))
        self.new_round()
        self.assertTrue(self.kill(owner))


class TestLuckyFeatureGate(LuckyCase):
    def test_classic_mode_installs_nothing_and_keeps_the_stock_condition(self) -> None:
        for cmp in BOTH:
            with self.subTest(cmp=cmp):
                self.boot(cmp=cmp, enabled=False)
                self.assertIs(self.rt.level.get_field("bz_powerup_drop_plan_fn"), UNDEFINED)
                drops = sum(self.kill(self.players[0], flag=True) for _ in range(9))
                self.assertEqual(drops, 4)
                self.assertEqual([e for e in self.rt.emitted_events if e.startswith("BZ_EVENT")], [])

    def test_perks_gate_off_keeps_the_stock_cap(self) -> None:
        self.boot()
        self.buy("buy_apex:lucky")
        self.rt.dvars.set("bz_perks_enabled", "0")
        self.assertEqual(sum(self.kill(self.players[0], flag=True) for _ in range(9)), 4)


class TestLuckyBuildPatches(unittest.TestCase):
    def test_both_stock_stages_are_wired_into_the_build(self) -> None:
        import inspect

        source = inspect.getsource(build_mod)
        for call in (
            "spawner_text = inject_spawner_drop_killer(spawner_text, map_name)",
            "powerups_patched = inject_powerup_drop_hooks(powerups_patched, map_name)",
        ):
            self.assertEqual(source.count("            " + call), 1, call)

    def test_powerup_drop_patch_keeps_stock_line_endings_and_other_functions(self) -> None:
        for newline in ("\n", "\r\n"):
            stock = STOCK_DROP.format(cmp="==").replace("\n", newline)
            patched = build_mod.inject_powerup_drop_hooks(stock.encode("latin1"), "test").decode("latin1")
            self.assertEqual(patched.count("\r\n"), patched.count("\n") if newline == "\r\n" else 0)
            self.assertIn("powerup_drop(drop_point, bz_killer)", patched)
            self.assertIn('level.powerup_drop_count == level.zombie_vars["zombie_powerup_drop_max_per_round"]', patched)
            self.assertEqual(patched.split("special_powerup_drop")[1], stock.split("special_powerup_drop")[1])
            # No cross-file references: WaW 1.7's precache table is nearly full.
            self.assertNotIn("maps\\", patched)

    def test_patch_fails_the_build_when_stock_text_is_not_recognized(self) -> None:
        for needle in ("randomint(100)", "powerup_drop_count++", "powerup_drop(drop_point)", "max_per_round"):
            broken = STOCK_DROP.format(cmp="==").replace(needle, "x", 1).encode("latin1")
            with self.subTest(needle=needle), self.assertRaises(ValueError):
                build_mod.inject_powerup_drop_hooks(broken, "test")

    def test_spawner_credits_the_killer_on_every_map_signature(self) -> None:
        for extra in ("", ",zombie"):
            patched = build_mod.inject_spawner_drop_killer(STOCK_SPAWNER.format(extra=extra), "test")
            self.assertIn("::powerup_drop( origin, player );", patched)
        with self.assertRaises(ValueError):
            build_mod.inject_spawner_drop_killer("zombie_death_points( origin )\n{\n}\n", "test")


class TestLuckyHudMenuAndCarryover(LuckyCase):
    def test_icon_appears_on_purchase_and_clears_on_down(self) -> None:
        self.boot()
        owner = self.players[0]
        self.buy("buy_apex:lucky")
        self.assertEqual(owner.score, 90000)
        icon = owner.get_field("perk_hud")["bz_apex_lucky"]
        self.assertEqual(icon.shader_history[-1], ("bz_icon_perk_lucky", 24, 24))
        self.assertEqual((icon.x, icon.y), (0, -70))
        self.buy("buy_t2:lucky", "buy_perk:lucky", "buy_apex:lucky")
        self.assertEqual(owner.score, 90000)
        self.assertIs(owner.get_field("perk_hud")["bz_apex_lucky"], icon)
        self.rt.call(HOOKS, "bz_on_player_downed", owner)
        self.assertIs(owner.get_field("perk_hud")["bz_apex_lucky"], UNDEFINED)
        self.assertEqual(icon.destroy_count, 1)

    def test_only_lucky_icon_is_precached(self) -> None:
        perks_gsc = (MOD_ROOT / "maps" / "_bz_perks.gsc").read_text()
        self.assertIn("bz_icon_perk_lucky", bz_models.HUD_ICON_MATERIALS)
        self.assertIn('PrecacheShader( "bz_icon_perk_lucky" );', perks_gsc)
        self.assertNotIn('PrecacheShader( "bz_icon_perk_lucky_t2" );', perks_gsc)

    def test_perk_station_sells_lucky_only_in_the_apex_panel(self) -> None:
        menu = MENU.read_text(encoding="ascii")
        self.assertIn('scriptMenuResponse "buy_apex:lucky";', menu)
        self.assertNotIn('scriptMenuResponse "buy_perk:lucky";', menu)
        self.assertNotIn('scriptMenuResponse "buy_t2:lucky";', menu)
        rects = {}
        for m in re.finditer(r'name\s+"(btn_(?:perk|t2|apex)_\w+|bz_perks_footer_bg)"[^{}]*?rect\s+(\d+) (\d+) (\d+) (\d+)', menu):
            rects[m.group(1)] = tuple(map(int, m.groups()[1:]))
        footer_y = rects["bz_perks_footer_bg"][1]
        for tier, count in (("perk", 9), ("t2", 9), ("apex", 6)):
            rows = sorted(r for n, r in rects.items() if n.startswith(f"btn_{tier}_"))
            self.assertEqual(len(rows), count)
            for above, below in zip(rows, rows[1:]):
                self.assertLessEqual(above[1] + above[3], below[1])
            self.assertLessEqual(rows[-1][1] + rows[-1][3], footer_y)
        x, y, w, h = rects["btn_apex_lucky"]
        self.assertRegex(menu, rf'PERK_STATES\("stat_apex_lucky", {x} {y} {w} {h}, \d+, "ui_bz_apex_lucky", "ui_bz_apex_lucky_state"\)')

    def test_lucky_round_trips_through_the_gauntlet_ledger(self) -> None:
        self.boot()
        owner = self.players[0]
        self.buy("buy_apex:lucky")
        raw = self.rt.call(BRIDGE, "encode_perks_record", owner)
        self.assertEqual(raw, "-|-|lk")
        record = self.rt.call(BRIDGE, "parse_perks_record", raw)
        self.assertEqual((record.t1.to_list(), record.t2.to_list(), record.apex.to_list()), ([], [], ["lucky"]))

    def test_legacy_lucky_is_migrated_once_without_an_upgrade(self) -> None:
        self.boot()
        for raw in ("lk|-|-", "lk|lk|-", "lk|lk|lk"):
            record = self.rt.call(BRIDGE, "parse_perks_record", raw)
            self.assertEqual((record.t1.to_list(), record.t2.to_list(), record.apex.to_list()), ([], [], ["lucky"]))
        record = self.rt.call(BRIDGE, "parse_perks_record", "jg,lk|jg,lk|gr")
        self.assertEqual((record.t1.to_list(), record.t2.to_list()), (["juggernog"], ["juggernog"]))
        self.assertEqual(set(record.apex.to_list()), {"lucky", "grenadier"})
        self.assertEqual(self.rt.call(BRIDGE, "parse_perks_record", "-|lk|-").apex.to_list(), [])


if __name__ == "__main__":
    unittest.main()
