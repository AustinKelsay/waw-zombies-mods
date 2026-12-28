"""Offline tests for all expanded weapons, perks, stations, styles, and situations."""
from contextlib import nullcontext
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import box_weapons
import run_finite_survival as pilot
from waw_harness import finite_arbiter as arbiter, finite_behaviors as behaviors, finite_catalog as catalog, finite_reflex as reflex
from waw_harness import playerbot_combat as combat
from waw_harness.input import GameWindow
from waw_harness.logtail import LogTail


def make_sample(weapon="colt", distance=200, *, clip=8, stock=32, eye=(0, 0, 50), yaw=0.0, pitch=0.0,
                targets=None, engine_ms=1000, weapon_busy=False):
    now = time.monotonic()
    if targets is None:
        targets = (combat.ZombieTarget(2, (eye[0] + distance, eye[1], eye[2])),)
    return combat.CombatSample(1, 1, 0, engine_ms, now, now, eye, yaw, pitch, weapon, clip, stock,
                               targets, weapon_busy=weapon_busy)


class CatalogParityTests(unittest.TestCase):
    def test_every_box_and_mod_weapon_classifies_cleanly(self):
        all_weapons = [w for _, names in box_weapons.WEIGHT_GROUPS.values() for w in names]
        all_weapons.extend(box_weapons.BOX_SPECIAL_PRIMARIES)
        for name in all_weapons:
            if name == "zombie_cymbal_monkey":
                continue
            for variant in (name, name + "_upgraded", name + "_pap1", name + "_pap2"):
                profile = catalog.classify_weapon(variant)
                self.assertIn(profile.family, catalog.WEAPON_PROFILES)
        self.assertEqual(catalog.classify_weapon("zombie_ppsh_upgraded").family, "automatic")
        self.assertEqual(catalog.classify_weapon("bz_acid_sprayer_pap2").family, "flame_acid")
        self.assertEqual(catalog.classify_weapon("bz_cryo_cannon_pap1").family, "wonder_beam")
        self.assertEqual(catalog.classify_weapon("bz_multi_crossbow").family, "wonder_beam")
        self.assertEqual(catalog.classify_weapon("tesla_gun").splash_safe_dist, 0.0)
        self.assertGreater(catalog.classify_weapon("ray_gun").splash_safe_dist, 0.0)
        self.assertEqual(catalog.classify_weapon("panzerschrek_zombie").family, "launcher")
        self.assertEqual(catalog.classify_weapon("zombie_shotgun").family, "shotgun")
        self.assertEqual(catalog.classify_weapon("ptrs41_zombie").family, "bolt_sniper")

    def test_all_station_buttons_exist_in_menu_rects(self):
        rects_path = ROOT / "dist/test/menu_rects.json"
        data = json.loads(rects_path.read_text())["menus"]
        specs = [
            *(catalog.perk_item_spec(t) for t in catalog.ALL_PERK_TOKENS),
            *(catalog.class_item_spec(c) for c in catalog.CLASS_COSTS),
            *(catalog.pap_item_spec(p) for p in catalog.PAP_COSTS),
            *(catalog.squad_item_spec(s) for s in catalog.SQUAD_ITEMS),
        ]
        self.assertEqual(len(catalog.STANDARD_PERK_COSTS), 9)
        self.assertEqual(len(catalog.PERK_T2_COSTS), 9)
        self.assertEqual(len(catalog.APEX_PERK_COSTS), 6)
        self.assertEqual(len(catalog.CLASS_COSTS), 4)
        for spec in specs:
            self.assertIn(spec.menu, data)
            self.assertIn(spec.button, data[spec.menu]["items"], f"missing {spec.button} in {spec.menu}")

    def test_bargain_bin_pricing_matches_gsc_tier2_doubling(self):
        # 2500 * 75 // 100 = 1875; Tier 2 = 2 * 1875 = 3750.
        t1 = catalog.perk_item_spec("juggernog", price_pct=75)
        t2 = catalog.perk_item_spec("t2:juggernog", price_pct=75)
        apex = catalog.perk_item_spec("lucky", price_pct=75)
        cls = catalog.class_item_spec("titan", price_pct=75)
        ins = catalog.squad_item_spec("apex_insurance", price_pct=75, insurance_renew=True)
        self.assertEqual(t1.cost, 1875)
        self.assertEqual(t2.cost, 3750)
        self.assertEqual(apex.cost, 7500)
        self.assertEqual(cls.cost, 5250)
        self.assertEqual(ins.cost, 9000)


class ExtendedOrderTests(unittest.TestCase):
    def test_accepts_all_goals_styles_perks_stations_and_tactics(self):
        orders = [
            {"goal": "explore", "style": "mobile", "tactics": ["sprint", "slide", "jump", "unstuck"]},
            {"goal": "perks", "style": "careful", "perk": ["speed_cola", "t2:speed_cola", "second_chance"]},
            {"goal": "class", "style": "crouch", "class_id": "titan", "tactics": ["crouch"]},
            {"goal": "pap", "style": "aggressive", "pap": "double_pap", "tactics": ["switch_weapon"]},
            {"goal": "squad", "style": "aggressive", "squad_item": "hire", "tactics": ["companion_order"]},
            {"goal": "box", "style": "grenadier", "tactics": ["grenade", "tactical", "switch_weapon"]},
            {"goal": "melee_wall", "style": "melee", "wall_item": "war_club", "tactics": ["war_club_smash"]},
            {"goal": "portal_wall", "style": "grenadier", "wall_item": "portal_grenade", "tactics": ["tactical"]},
            {"goal": "shotgun", "style": "aggressive", "wall_item": "doublebarrel"},
            {"goal": "bar", "style": "careful", "wall_item": "bar"},
            {"goal": "frags", "style": "grenadier", "wall_item": "stielhandgranate"},
        ]
        for order in orders:
            self.assertEqual(reflex.parse_order(json.dumps(order)), order)

    def test_rejects_invalid_extended_fields(self):
        bad = [
            {"goal": "perks", "style": "careful", "perk": "fake_perk"},
            {"goal": "perks", "style": "careful", "perk": []},
            {"goal": "class", "style": "crouch", "class_id": "sapper"},
            {"goal": "pap", "style": "aggressive", "pap": "triple_pap"},
            {"goal": "squad", "style": "aggressive", "squad_item": "nuke"},
            {"goal": "melee_wall", "style": "melee", "wall_item": "ray_gun"},
            {"goal": "hold", "style": "careful", "tactics": ["godmode"]},
            {"goal": "hold", "style": "god", "tactics": []},
        ]
        for order in bad:
            with self.subTest(order=order), self.assertRaises(ValueError):
                reflex.parse_order(json.dumps(order))


class BehaviorsAndIntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tail = LogTail(None)
        self.tail.feed("Loading fastfile 'nazi_zombie_prototype_load'\n------ Server Initialization ------\n"
                       "BZ_EVENT|ROUND_START|round=3;players=1\n")
        self.player = Mock(stage_cursor=0, out=Path(tmp.name),
                           win=GameWindow(1, "CoDWaW", (0, 0), (1280, 720)))
        self.player.elapsed.return_value = 10.0
        self.player.engine.tail = self.tail
        self.player.x.hold_button.return_value = nullcontext()
        self.bot = reflex.Reflex(self.player)
        self.bot.log = Mock()
        self.bot.station_shopper.log = self.bot.log
        self.bot.wall_box_shopper.log = self.bot.log
        self.bot.tactics_ctrl.log = self.bot.log
        self.bot.round = 3

    @patch.object(behaviors.time, "sleep")
    @patch.object(behaviors.menu_rects, "load_menu_rects", return_value={"menus": {}})
    def test_station_shopper_buys_t2_apex_class_pap_and_squad(self, _layout, _sleep):
        cases = [
            (catalog.perk_item_spec("speed_cola"), 4000, "perks_bought", "speed_cola"),
            (catalog.perk_item_spec("t2:speed_cola"), 7000, "perk_t2_bought", "speed_cola"),
            (catalog.perk_item_spec("grenadier"), 12000, "apex_perks_bought", "grenadier"),
            (catalog.class_item_spec("titan"), 8000, "classes_bought", "titan"),
            (catalog.pap_item_spec("single_pap"), 6000, "pap_upgrades_bought", "single_pap"),
            (catalog.squad_item_spec("hire"), 6000, None, None),
            (catalog.squad_item_spec("adrenaline"), 8000, "requisitions_bought", "adrenaline"),
        ]
        sample = make_sample("thompson", 600)
        for spec, balance, bucket, expected in cases:
            self.bot.world.balance = balance
            def open_station(_key, pred, max_s):
                self.tail.feed(f"BZ_EVENT|STATION_OPEN|menu={spec.menu};station={spec.station};source=ui;score={balance}\n")
                return pred()
            def click_buy(*_args):
                after = balance - spec.cost
                self.tail.feed(
                    f"BZ_EVENT|STATION_PURCHASE|menu={spec.menu};source=ui;category={spec.category};"
                    f"item={spec.item};status=ok;cost={spec.cost};score={after}\n"
                    f"BZ_EVENT|STATION_CLOSE|menu={spec.menu}\n"
                )
            self.player.x.hold_until.side_effect = open_station
            self.player.x.click_menu_item.side_effect = click_buy
            prop = arbiter.InteractProposal("station", f"station_{spec.station}", {"spec": spec, "reserve": 0})
            self.assertTrue(self.bot._dispatch_interact(prop, sample, 10.0))
            self.assertEqual(self.bot.world.balance, balance - spec.cost)
            if bucket:
                self.assertIn(expected, self.bot.coverage.summary()[bucket])
        self.assertEqual(self.bot.world.companions_hired, 1)
        self.bot.world.sync_from_events(self.tail.events, self.bot.world.score_index)
        self.assertEqual(self.bot.world.companions_hired, 1)
        self.assertEqual(self.bot.world.active_class, "titan")
        self.assertIn("speed_cola", self.bot.world.perks_t2)
        self.assertIn("grenadier", self.bot.world.apex_perks)

    @patch.object(behaviors.time, "sleep")
    @patch.object(behaviors.menu_rects, "load_menu_rects", return_value={"menus": {}})
    def test_ui_payment_is_not_a_perk_until_drink_finishes(self, _layout, _sleep):
        self.bot.world.map_name = "nazi_zombie_factory"
        spec = catalog.perk_item_spec("quick_revive")
        prop = arbiter.InteractProposal("station", "perks", {"spec": spec})
        def open_station(_key, pred, max_s):
            self.tail.feed(f"BZ_EVENT|STATION_OPEN|menu={spec.menu};station=perks;source=ui;score=1650\n")
            return pred()
        def pay(*_):
            self.tail.feed(f"BZ_EVENT|STATION_PURCHASE|menu={spec.menu};source=ui;category=perk;"
                           "item=quick_revive;status=ok;cost=1500;score=150\n"
                           f"BZ_EVENT|STATION_CLOSE|menu={spec.menu};reason=drink\n")
        self.player.x.hold_until.side_effect = open_station
        self.player.x.click_menu_item.side_effect = pay
        for result, score in (("refunded", 1650), ("applied", 150)):
            self.assertTrue(self.bot._dispatch_interact(prop, make_sample(), 10))
            self.assertEqual(self.bot.world.balance, 150)
            self.assertNotIn("quick_revive", self.bot.world.perks)
            self.assertFalse(self.bot.coverage.perks_bought)
            self.assertFalse(self.bot.purchases)
            self.tail.feed("GAUNTLET_EVENT|PERK_DRINK|perk=quick_revive;category=perk;"
                           f"result={result};cost=1500;score={score}\n")
            self.bot._sync_events()
            self.assertEqual(self.bot.world.balance, score)
            self.assertEqual("quick_revive" in self.bot.world.perks, result == "applied")
        self.assertEqual(self.bot.coverage.perks_bought, {"quick_revive"})
        self.assertEqual(len(self.bot.purchases), 1)

    def test_t2_perk_plan_buys_t1_prerequisite_first(self):
        self.bot.world.balance = 10000
        order = {"goal": "perks", "style": "careful", "perk": "t2:brawler"}
        sample = make_sample("m1carbine", 600, clip=15, stock=90)
        g1 = self.bot.goal_planner.plan(self.bot.world, sample, order, now=10.0)
        self.assertIsNotNone(g1)
        self.assertEqual(g1.payload["spec"].category, "perk")
        self.assertEqual(g1.payload["spec"].item, "brawler")
        self.bot.world.perks.add("brawler")
        g2 = self.bot.goal_planner.plan(self.bot.world, sample, order, now=20.0)
        self.assertIsNotNone(g2)
        self.assertEqual(g2.payload["spec"].category, "perk_t2")
        self.assertEqual(g2.payload["spec"].item, "brawler")

    def test_upstairs_routing_opens_debris_for_class_and_pap(self):
        self.bot.world.balance = 8500
        self.bot.world.interactables.ingest_probe_records([
            {"group": "barriers", "list": "debris/167/42/167,42,60/0/1000"},
        ])
        order = {"goal": "class", "style": "crouch", "class_id": "assassin"}
        downstairs = make_sample("m1carbine", 600, eye=(130, -40, 50))
        g1 = self.bot.goal_planner.plan(self.bot.world, downstairs, order, now=10.0)
        self.assertIsNotNone(g1)
        self.assertEqual(g1.kind, "barrier")
        self.assertEqual(g1.payload["key"], "167/42")
        # Once debris is open and player is upstairs, route directly to Class Altar.
        self.tail.feed("GAUNTLET_EVENT|WORLD_STATE_CAPTURE|map=nazi_zombie_prototype;kind=zombie_debris;key=167/42\n")
        self.bot.world.score_index = self.bot.world.sync_from_events(self.tail.events, self.bot.world.score_index)
        self.bot.goal_planner.note_barrier_opened()
        upstairs = make_sample("m1carbine", 600, eye=(155, 450, 195))
        g2 = self.bot.goal_planner.plan(self.bot.world, upstairs, order, now=15.0)
        self.assertIsNotNone(g2)
        self.assertEqual(g2.target.name, "station_class")
        self.assertEqual(g2.payload["spec"].item, "assassin")

    @patch.object(combat, "sample_game")
    def test_mod_wallbuy_verifies_receipt_and_updates_melee_slot(self, observe):
        sample = make_sample("m1carbine", 600, eye=(300, 452, 55))
        observe.return_value = sample
        self.bot.world.balance = 5500
        def hold_buy(_key, pred, max_s):
            self.tail.feed("BZ_EVENT|WALLBUY_PURCHASE|wallbuy=wb_war_club;item=war_club;status=ok;cost=5000;score=500\n")
            return pred()
        self.player.x.hold_until.side_effect = hold_buy
        prop = arbiter.InteractProposal("wallbuy", "wall_war_club", {"item": "war_club", "cost": 5000})
        self.assertTrue(self.bot._dispatch_interact(prop, sample, 10.0))
        self.assertEqual(self.bot.world.melee_slot, "war_club")
        self.assertEqual(self.bot.world.balance, 500)
        self.assertIn("war_club", self.bot.coverage.wallbuys_bought)

    @patch.object(behaviors.ocr, "read_words")
    @patch.object(behaviors.ocr, "crop", return_value=object())
    @patch.object(behaviors.ocr, "station_panel_open", return_value=False)
    @patch.object(behaviors.capture, "read_png")
    @patch.object(combat, "sample_game")
    def test_mystery_box_two_phase_spin_and_take_with_broker_discount(self, observe, read_png, _panel, _crop, words):
        read_png.return_value = Mock(width=1280, height=720, channels=3, rows=[b""])
        sample = make_sample("m1carbine", 600, eye=(-118, 694, 55))
        observe.return_value = sample
        self.bot.world.active_class = "broker"
        self.bot.world.balance = 500
        words.return_value = [("Hold", 90), ("F", 90), ("for", 90), ("Random", 90), ("Weapon", 90), ("475", 90)]
        prop = arbiter.InteractProposal("box", "mystery_box", {"discounted": True, "cost": 475})
        self.assertTrue(self.bot._dispatch_interact(prop, sample, 10.0))
        self.assertEqual(self.bot.wall_box_shopper.box_state, "spinning")
        self.assertEqual(self.bot.world.balance, 25)
        self.assertEqual(self.bot.coverage.box_spins, 1)
        # Too early -> waiting
        status = self.bot.wall_box_shopper.interact_mystery_box(sample, self.bot.world.balance, discounted=True, now=12.0)
        self.assertEqual(status, "waiting")
        # Ready -> take weapon verified by BOX_GIVE
        words.return_value = [("Hold", 90), ("F", 90), ("to", 90), ("trade", 90), ("Ray", 90), ("Gun", 90)]
        def hold_take(_key, pred, max_s):
            self.tail.feed("BZ_EVENT|BOX_GIVE|weapon=ray_gun\n")
            return pred()
        self.player.x.hold_until.side_effect = hold_take
        self.assertTrue(self.bot._dispatch_interact(prop, sample, 16.0))
        self.assertEqual(self.bot.wall_box_shopper.box_state, "idle")
        self.assertEqual(self.bot.coverage.box_takes, 1)

    @patch.object(combat, "sample_game")
    def test_roguelite_machine_discovery_and_boon_pick(self, observe):
        self.tail.feed(
            "GAUNTLET_EVENT|ROGUELITE_MACHINE|map=nazi_zombie_prototype;perk=staminup;x=120;y=240;z=10\n"
            "GAUNTLET_EVENT|DIRECTIVE|ids=bargain_bin\n"
        )
        self.bot.world.score_index = self.bot.world.sync_from_events(self.tail.events, self.bot.world.score_index)
        self.assertEqual(self.bot.world.price_pct, 75)
        self.assertIsNotNone(self.bot.world.interactables.get("roguelite", "staminup"))
        self.bot.world.balance = 2000
        order = {"goal": "perks", "style": "mobile", "perk": "staminup"}
        sample = make_sample("m1carbine", 600, clip=15, stock=90, eye=(100, 200, 56))
        planned = self.bot.goal_planner.plan(self.bot.world, sample, order, now=10.0)
        self.assertIsNotNone(planned)
        self.assertEqual(planned.kind, "roguelite")
        self.assertEqual(planned.cost, 1500)
        self.assertEqual(planned.target.name, "rl_staminup")
        observe.return_value = sample
        def hold_rl(_key, pred, max_s):
            self.tail.feed("GAUNTLET_EVENT|ROGUELITE_BUY|perk=staminup;status=ok;cost=1500;score=500\n")
            return pred()
        self.player.x.hold_until.side_effect = hold_rl
        prop = arbiter.InteractProposal("roguelite", "rl_staminup", planned.payload)
        self.assertTrue(self.bot._dispatch_interact(prop, sample, 10.0))
        self.assertIn("staminup", self.bot.world.perks)
        self.assertIn("staminup", self.bot.coverage.roguelite_perks_bought)
        # Boon pick clicks slot 1 and verifies GAUNTLET_EVENT|BOON|event=picked
        self.player.x.click.side_effect = lambda _x, _y: self.tail.feed("GAUNTLET_EVENT|BOON|player=n_wavetest;event=picked;stage=3;pending=0;owned=0HD;offer=0\n")
        with patch.object(reflex.time, "sleep"):
            picked = self.bot.station_shopper.pick_boon(1)
        self.assertEqual(picked, "deadeye")
        self.assertEqual(self.bot.coverage.boons_picked, ["deadeye"])

    @patch.object(reflex.time, "sleep")
    def test_weapon_families_splash_safety_and_dry_switch(self, _sleep):
        # Ray Gun refuses point-blank fire and triggers splash_avoid switch without Blast Shield.
        ray = make_sample("ray_gun", 90, clip=20, stock=160)
        self.assertTrue(self.bot.weapons.splash_danger("ray_gun", 90, set()))
        self.assertEqual(self.bot.weapons.should_switch_weapon(ray, 90, set(), set(), 10.0), "splash_avoid")
        # With Blast Shield, 90u is safe (> 135 * 0.55 = 74.25u).
        self.assertFalse(self.bot.weapons.splash_danger("ray_gun", 90, {"blast_shield"}))
        # Dry weapon triggers dry_weapon_swap.
        dry = make_sample("zombie_ppsh", 300, clip=0, stock=0)
        self.assertEqual(self.bot.weapons.should_switch_weapon(dry, 300, set(), {"switch_weapon"}, 10.0), "dry_weapon_swap")
        # Acid Sprayer fires sustained stream and records coverage.
        acid = make_sample("bz_acid_sprayer", 250, clip=30, stock=120, engine_ms=2000)
        fired = self.bot._dispatch_weapon(arbiter.WeaponProposal("fire", entity=2), acid, 250, 10.0, set())
        self.assertTrue(fired)
        self.assertIn("bz_acid_sprayer", self.bot.coverage.weapons_fired)
        self.assertIn("flame_acid", self.bot.coverage.weapon_families_fired)

    @patch.object(behaviors.time, "sleep")
    def test_melee_style_war_club_smash_crouch_slide_frag_tactical_and_order(self, _sleep):
        # Melee style proposes knife even with full clip.
        near = make_sample("thompson", 70, clip=20, stock=200)
        _aim, wprop = self.bot.combat_proposer.propose(
            near, now=near.ended + 0.01, round_number=2, style="melee", melee_slot="war_club",
            perks=set(), evading=False, next_fire_ms=0, radius=260.0, want_reload_window=False,
        )
        self.assertEqual(wprop.action, "knife")
        # War Club landing smash presses space then v.
        self.assertTrue(self.bot.tactics_ctrl.try_war_club_smash(near, "war_club", set(), 10.0))
        keys = [c.args[0] for c in self.player.x.press.call_args_list]
        self.assertIn("space", keys)
        self.assertIn("v", keys)
        # Crouch stance toggle
        self.assertTrue(self.bot.tactics_ctrl.set_crouch(True))
        self.assertTrue(self.bot.tactics_ctrl.crouched)
        # Slide requires open path and no close threat, and stands up via +gostand (space).
        far = make_sample("thompson", 500, eye=(0, 0, 50), yaw=0.0)
        self.player.x.press.reset_mock()
        self.assertTrue(self.bot.tactics_ctrl.try_slide(far, (), 20.0))
        self.assertFalse(self.bot.tactics_ctrl.crouched)
        slide_keys = [c.args[0] for c in self.player.x.press.call_args_list]
        self.assertEqual(slide_keys, ["space", "c", "space"])
        # Tactic weapon cycle does not ping-pong back to a known-empty secondary.
        self.bot.weapons.observe_weapon(make_sample("zombie_colt", 300, clip=0, stock=0))
        loaded_m1 = make_sample("m1carbine", 300, clip=15, stock=120)
        self.assertIsNone(self.bot.weapons.should_switch_weapon(loaded_m1, 300, set(), {"switch_weapon"}, 50.0))
        # Frag grenade throws at cluster >= 2 at safe distance
        cluster = make_sample("thompson", 300, targets=(
            combat.ZombieTarget(1, (300, 0, 50)),
            combat.ZombieTarget(2, (340, 20, 50)),
        ))
        self.assertTrue(self.bot.tactics_ctrl.try_frag(cluster, set(), 25.0))
        # Tactical / Portal grenade uses bridge.TACTICAL_KEY (F3)
        self.assertTrue(self.bot.tactics_ctrl.try_tactical(cluster, 30.0, force_if_any=True))
        self.assertIn("F3", [c.args[0] for c in self.player.x.press.call_args_list])
        # Companion order checks BZ_EVENT|COMPANION_ORDER
        self.player.x.press.side_effect = lambda *_a: self.tail.feed("BZ_EVENT|COMPANION_ORDER|order=spare_crawlers\n")
        self.assertTrue(self.bot.tactics_ctrl.try_companion_order(far, 1, 120.0))
        self.assertEqual(self.bot.coverage.companion_orders, 1)

    def test_stuck_against_a_wall_dispatches_recovery_instead_of_walking_forever(self):
        self.bot.set_order({"goal": "hold", "style": "careful", "tactics": ["unstuck"]})
        sample = make_sample(targets=())
        walk = arbiter.MovementProposal(keys="w", source="navigation", priority=70)
        self.bot._held_keys = "w"
        with patch.object(combat, "sample_game", return_value=sample) as observe, \
             patch.object(self.bot, "_propose_navigation", return_value=(walk, None, None)), \
             patch.object(self.bot, "_probe_interactables_once"), patch.object(self.bot, "_maybe_scan_walls", return_value=None), \
             patch.object(self.bot, "_dispatch_interact", return_value=True) as dispatch:
            self.bot.tick()
            dispatch.assert_not_called()
            observe.return_value = replace(sample, engine_ms=9000)
            self.bot.tick()
        dispatch.assert_called_once()
        self.assertEqual(dispatch.call_args.args[0].action, "unstuck")
        self.assertFalse(self.bot._held_keys)

    @patch.object(behaviors.time, "sleep")
    def test_recovery_rechecks_pitch_and_only_counts_a_fresh_receipt(self, _sleep):
        ctrl = self.bot.tactics_ctrl
        sample = make_sample(pitch=20.0, targets=())
        self.tail.feed("BZ_EVENT|UNSTUCK|player=Tester;distance=96\n")

        def hold(key, predicate, **kwargs):
            self.assertEqual(key, "f")
            self.assertIsNone(predicate())
            self.tail.feed("BZ_EVENT|UNSTUCK|player=Tester;distance=96\n")
            return predicate()

        self.player.x.hold_until.side_effect = hold
        frames = [replace(sample, pitch=pitch) for pitch in (-8, -36, -64, -80, -52, -24, 4, 20)]
        frames.insert(4, None)  # lost reply on the first turn back after Use
        with patch.object(combat, "sample_game", side_effect=frames):
            self.assertTrue(ctrl.try_unstuck(sample, self.bot.ctx))
        self.assertEqual(ctrl.coverage.tactics["unstuck"], 1)
        self.assertEqual(len(self.player.x.move_relative.call_args_list), 8)
        self.player.x.hold_until.side_effect = None
        self.player.x.hold_until.return_value = None
        self.assertFalse(ctrl.try_unstuck(replace(sample, pitch=-80), self.bot.ctx))
        self.assertEqual(ctrl.coverage.tactics["unstuck"], 1)

    def test_recovery_requires_sustained_attempted_motion_and_no_nearby_threat(self):
        ctrl = self.bot.tactics_ctrl
        sample = make_sample(targets=())
        self.assertFalse(ctrl.recovery_due(sample, moving=True))
        self.assertFalse(ctrl.recovery_due(replace(sample, engine_ms=9100), moving=False))
        self.assertFalse(ctrl.recovery_due(replace(sample, engine_ms=9200), moving=True))
        self.assertFalse(ctrl.recovery_due(make_sample(distance=90, engine_ms=18000), moving=True))
        self.assertFalse(ctrl.recovery_due(replace(sample, engine_ms=18100, eye=(100, 0, 50)), moving=True))
        self.bot.reset()
        self.assertFalse(self.bot.tactics_ctrl.recovery_due(
            replace(sample, engine_ms=27000, eye=(100, 0, 50)), moving=True))

    def test_runner_supports_roguelite_enhanced_and_start_maps(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        engine = Mock(tail=LogTail(None))
        controls = Mock(log=[])
        controls.find_game_window.return_value = GameWindow(1, "CoDWaW", (0, 0), (1280, 720))
        player = pilot.Player(engine, controls, Path(tmp.name), 5, 60)
        player.mode = "roguelite"
        player.start_map_key = "factory"
        self.assertEqual(player.menu_sequence(), ("solo", "roguelite", "factory"))
        self.assertEqual(pilot.parse_choice('{"select":"roguelite"}', "roguelite"), {"select": "roguelite"})
        self.assertEqual(pilot.parse_choice('{"select":"factory"}', "factory"), {"select": "factory"})
        player.mode = "enhanced"
        self.assertEqual(player.menu_sequence(), ("solo", "enhanced"))

    @patch.object(behaviors.ocr, "read_words")
    @patch.object(behaviors.ocr, "crop", return_value=object())
    @patch.object(behaviors.ocr, "station_panel_open", return_value=False)
    @patch.object(behaviors.capture, "read_png")
    @patch.object(combat, "sample_game")
    def test_buy_stock_wall_verifies_weapon_swap_ammo_refill_and_rejects_unconfirmed(
        self, observe, read_png, _panel, _crop, words
    ):
        read_png.return_value = Mock(width=1280, height=720, channels=3, rows=[b""])
        start = make_sample("m1carbine", 600, clip=15, stock=60, eye=(1035, 771, 59))

        # 1. Unconfirmed purchase (Use held, weapon never changes) -> returns None & NOT added to coverage.
        words.return_value = [("Hold", 90), ("F", 90), ("to", 90), ("buy", 90), ("Double", 90), ("Barrel", 90), ("1200", 90)]
        observe.side_effect = [start, start]
        self.player.x.hold_until.side_effect = lambda _key, pred, max_s: pred()
        price = self.bot.wall_box_shopper.buy_stock_wall(start, "doublebarrel", balance=2000, owned=False)
        self.assertIsNone(price)
        self.assertNotIn("doublebarrel", self.bot.coverage.wallbuys_bought)

        # Der Riese exposed the new rifle one probe after Use was released.
        changing = replace(start, weapon_busy=True)
        swapped = replace(changing, weapon="zombie_doublebarrel")
        observe.side_effect = [start, changing, replace(swapped, epoch=2)]
        shopper = self.bot.wall_box_shopper
        self.assertIsNone(shopper.buy_stock_wall(start, "doublebarrel", balance=2000, owned=False))
        self.assertNotIn("doublebarrel", self.bot.coverage.wallbuys_bought)
        observe.side_effect = [start, changing, swapped]
        self.assertEqual(shopper.buy_stock_wall(start, "doublebarrel", balance=2000, owned=False), 1200)
        self.assertEqual(self.player.x.hold_until.call_count, 3)

        # 2. Confirmed weapon swap -> returns gun cost & records wallbuy in coverage.
        swapped = make_sample("zombie_doublebarrel", 600, clip=2, stock=60, eye=(1035, 771, 59))
        observe.side_effect = [start, swapped]
        price = self.bot.wall_box_shopper.buy_stock_wall(start, "doublebarrel", balance=2000, owned=False)
        self.assertEqual(price, 1200)
        self.assertIn("doublebarrel", self.bot.coverage.wallbuys_bought)

        # 3. Confirmed ammo refill on owned weapon (stock increases).
        words.return_value = [("Hold", 90), ("F", 90), ("for", 90), ("Double", 90), ("Barrel", 90), ("Ammo", 90), ("600", 90)]
        low_db = make_sample("doublebarrel", 600, clip=2, stock=12, eye=(1035, 771, 59))
        refilled_db = make_sample("doublebarrel", 600, clip=2, stock=60, eye=(1035, 771, 59))
        observe.side_effect = [low_db, refilled_db]
        refill_price = self.bot.wall_box_shopper.buy_stock_wall(low_db, "doublebarrel", balance=1000, owned=True)
        self.assertEqual(refill_price, 600)

        # 4. Unconfirmed ammo refill (stock stays flat) -> returns None.
        observe.side_effect = [low_db, low_db]
        self.assertIsNone(self.bot.wall_box_shopper.buy_stock_wall(low_db, "doublebarrel", balance=1000, owned=True))

        # 5. Stielhandgranate wall buy: unconfirmed without score drop, confirmed on score drop.
        words.return_value = [("Hold", 90), ("F", 90), ("for", 90), ("Grenades", 90), ("250", 90)]
        observe.side_effect = [start]
        self.assertIsNone(self.bot.wall_box_shopper.buy_stock_wall(start, "stielhandgranate", balance=1000, owned=False))
        self.assertNotIn("stielhandgranate", self.bot.coverage.wallbuys_bought)

        observe.side_effect = [start]
        def hold_frag(_key, pred, max_s):
            self.tail.feed("BZT|COMBAT_SCORE|t=1500;event=wall;score=750\n")
            return pred()
        self.player.x.hold_until.side_effect = hold_frag
        frag_price = self.bot.wall_box_shopper.buy_stock_wall(start, "stielhandgranate", balance=1000, owned=False)
        self.assertEqual(frag_price, 250)
        self.assertIn("stielhandgranate", self.bot.coverage.wallbuys_bought)

    def test_stock_wall_offer_supports_m1carbine_thompson_and_owned_ammo(self):
        self.assertEqual(behaviors.stock_wall_offer("holdftobuym1carbinecost600", "m1carbine", False), 600)
        self.assertEqual(behaviors.stock_wall_offer("weaponcost600ammocost300", "m1carbine", True), 300)
        self.assertEqual(behaviors.stock_wall_offer("holdftobuythompsoncost1500", "thompson", False), 1500)
        self.assertEqual(behaviors.stock_wall_offer("weaponcost1200ammocost600", "thompson", True), 600)
        self.assertEqual(behaviors.stock_wall_offer("weaponcost1500ammocost750", "thompson", True), 750)
        self.assertEqual(behaviors.barrier_offer("pressftojpendoorcost1000", 1000), 1000)


if __name__ == "__main__":
    unittest.main()
