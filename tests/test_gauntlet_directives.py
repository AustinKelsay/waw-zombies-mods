"""Offline contracts for Zombie Gauntlet Directives (Gauntlet ADR-0005, spec #107).

Runs the real ``mod/maps/_gauntlet_directives.gsc`` (roll, Headhunter, announcement, telemetry) with the
real ``_bz_hooks`` damage dispatch, ``_gauntlet_hud`` badge and ``_gauntlet_mode`` Prep Phase through the
offline WaW GSC simulator, and pins the zero-asset, zero-reference budget.
"""

from __future__ import annotations

import re
import sys
import unittest
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from tests.waw_sim import BzGscRuntime, FakeDvarStore, FakeEntity, GscArray, GscRuntime, GscStruct, UNDEFINED  # noqa: E402

DIR_MOD = "maps\\_gauntlet_directives"
HOOKS_MOD = "maps\\_bz_hooks"
HUD_MOD = "maps\\_gauntlet_hud"
MODE_MOD = "maps\\_gauntlet_mode"
DIR_PATH = MOD_ROOT / "maps" / "_gauntlet_directives.gsc"
FACTORY = "nazi_zombie_factory"
MAPS = (FACTORY, "nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf")
CORE = ["headhunter", "blitz", "bargain_bin", "marked"]
VARIANTS = r"maps\_bz_variants"
RULES = r"maps\_bz_rules"
REF_RE = r"maps\\[a-zA-Z0-9_]+::[a-zA-Z0-9_]+"


def _arr(items) -> GscArray:
    return GscArray(list(items))


def _list(a) -> list:
    if a is UNDEFINED or a is None:
        return []
    return a.to_list()


def _events(gsc, kind: str) -> list[dict[str, str]]:
    prefix = f"GAUNTLET_EVENT|{kind}|"
    return [dict(p.split("=", 1) for p in line[len(prefix):].split(";") if "=" in p)
            for line in gsc.emitted_events if line.startswith(prefix)]


def _state(stage: int, cycle: int = 1) -> GscStruct:
    s = GscStruct()
    s.set_field("stage", stage)
    s.set_field("cycle", cycle)
    return s


def _info(map_name: str = FACTORY, start_round: int = 6) -> GscStruct:
    info = GscStruct()
    info.set_field("map_name", map_name)
    info.set_field("start_round", start_round)
    return info


def _code(path: Path) -> str:
    return "\n".join(line.split("//", 1)[0] for line in path.read_text(encoding="latin1").splitlines())


class PureRules(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT, FakeDvarStore())

    def call(self, fn: str, *args):
        return self.gsc.call(DIR_MOD, fn, *args)

    def test_count_by_stage_and_cycle(self) -> None:
        self.assertEqual(self.call("directive_count", 1, 1), 0)
        for stage in range(2, 9):
            self.assertEqual(self.call("directive_count", stage, (stage - 1) // 4 + 1), 1, stage)
        for stage in (9, 12, 13, 20):
            self.assertEqual(self.call("directive_count", stage, (stage - 1) // 4 + 1), 2, stage)

    def test_pool_on_every_stock_map(self):
        for m in MAPS:
            pool = _list(self.call("directive_pool", m, 13))
            self.assertEqual(pool, CORE + ["blackout"], m)
        self.assertEqual(_list(self.call("directive_pool", "unknown", 13)), [])
        self.assertEqual(_list(self.call("directive_known_ids")), CORE + ["blackout"])

    def test_kino_pool_includes_native_ammo_drop(self):
        self.assertEqual(_list(self.call("directive_pool", "KinoDerToten", 13)), CORE + ["blackout"])

    def test_blackout_rounds(self):
        self.assertEqual([i for i in range(1, 13) if self.call("blackout_drop_round", i)], [2, 4, 6, 8])

    def test_blocklist(self) -> None:
        self.assertTrue(self.call("directive_blocked", "blitz", "blackout"))
        self.assertTrue(self.call("directive_blocked", "blackout", "blitz"))
        self.assertFalse(self.call("directive_blocked", "marked", "blitz"))
        self.assertFalse(self.call("directive_blocked", "headhunter", "headhunter"))

    def test_one_entry_pool_repeats_headhunter(self) -> None:
        pool = _arr(["headhunter"])
        for seed in range(20):
            self.assertEqual(_list(self.call("directive_roll", pool, _arr(["headhunter"]), 1, seed)), ["headhunter"])
        self.assertEqual(_list(self.call("directive_roll", pool, _arr([]), 0, 5)), [])

    def test_roll_skips_previous_while_two_others_remain_and_weights_are_equal(self) -> None:
        pool = _arr(["headhunter", "blitz", "bargain_bin", "marked"])
        counts: Counter = Counter()
        for seed in range(400):
            picked = _list(self.call("directive_roll", pool, _arr(["blitz"]), 1, seed))
            self.assertEqual(len(picked), 1)
            self.assertNotEqual(picked[0], "blitz")
            counts[picked[0]] += 1
        self.assertEqual(set(counts), {"headhunter", "bargain_bin", "marked"})
        self.assertLess(max(counts.values()) - min(counts.values()), 400 * 0.15, counts)
        # Only one other remains: the previous may return.
        seen = {_list(self.call("directive_roll", _arr(["blitz", "marked"]), _arr(["blitz"]), 1, s))[0] for s in range(40)}
        self.assertEqual(seen, {"blitz", "marked"})

    def test_two_stack_are_different_and_never_a_blocked_pair(self) -> None:
        pool = _arr(["blitz", "blackout", "marked"])
        for seed in range(200):
            picked = _list(self.call("directive_roll", pool, _arr([]), 2, seed))
            self.assertEqual(len(picked), 2)
            self.assertEqual(len(set(picked)), 2)
            self.assertNotEqual(set(picked), {"blitz", "blackout"})

    def test_forced_ids(self) -> None:
        self.assertIs(self.call("directive_forced_ids", ""), UNDEFINED)
        self.assertIs(self.call("directive_forced_ids", UNDEFINED), UNDEFINED)
        self.assertEqual(_list(self.call("directive_forced_ids", "none")), [])
        self.assertEqual(_list(self.call("directive_forced_ids", "HeadHunter")), ["headhunter"])
        self.assertEqual(_list(self.call("directive_forced_ids", "bogus,headhunter,headhunter")), ["headhunter"])

    def test_headhunter_multiplier_matrix(self) -> None:
        bullets = ("MOD_PISTOL_BULLET", "MOD_RIFLE_BULLET")
        others = ("MOD_MELEE", "MOD_GRENADE_SPLASH", "MOD_EXPLOSIVE", "MOD_BURNED", "MOD_PROJECTILE",
                  "MOD_PROJECTILE_SPLASH", "MOD_UNKNOWN", "MOD_GAS")
        for mod in bullets:
            for loc in ("head", "helmet", "neck"):
                self.assertEqual(self.call("headhunter_mult", mod, loc, "zombie", "thompson"), 2.0, (mod, loc))
            for loc in ("torso_upper", "torso_lower", "left_arm_upper", "right_leg_lower", "left_foot", "gun"):
                self.assertEqual(self.call("headhunter_mult", mod, loc, "zombie", "kar98k"), 0.7, (mod, loc))
            self.assertEqual(self.call("headhunter_mult", mod, "none", "zombie", "thompson"), 1.0)
            self.assertEqual(self.call("headhunter_mult", mod, UNDEFINED, "zombie", "thompson"), 1.0)
            for animname in ("zombie_dog", "boss_zombie", UNDEFINED):
                self.assertEqual(self.call("headhunter_mult", mod, "head", animname, "thompson"), 1.0, animname)
            for wonder in ("ray_gun", "ray_gun_upgraded", "tesla_gun", "tesla_gun_upgraded", "bz_acid_sprayer",
                           "bz_cryo_cannon_pap1", "bz_multi_crossbow"):
                self.assertEqual(self.call("headhunter_mult", mod, "head", "zombie", wonder), 1.0, wonder)
        for mod in others:
            self.assertEqual(self.call("headhunter_mult", mod, "head", "zombie", "thompson"), 1.0, mod)
            self.assertEqual(self.call("headhunter_mult", mod, "torso_upper", "zombie", "thompson"), 1.0, mod)

    def test_badge_suffix_and_announcement(self) -> None:
        self.assertEqual(self.call("badge_suffix", _arr([])), "")
        self.assertEqual(self.call("badge_suffix", _arr(["headhunter"])), " HEADHUNTER")
        self.assertEqual(self.call("directive_announce_text", _arr(["headhunter"])),
                         "DIRECTIVE: HEADHUNTER - headshots 2x, body shots 0.7x")
        self.assertEqual(self.call("directive_announce_text", _arr([])), "")
        self.assertLessEqual(len(self.call("directive_display_name", "headhunter")), 11)

    def test_longest_badge_stays_within_48_characters(self) -> None:
        from waw_harness.oracles import gauntlet_badge

        for ids in ([], ["blitz"], ["marked"], ["headhunter"], ["headhunter", "bargain_bin"],
                    ["blackout", "bargain_bin"]):
            suffix = self.call("badge_suffix", _arr(ids))
            for label in ("GAUNTLET", "ROGUELITE"):
                for nxt in ("Nacht der Untoten", "Verruckt", "Shi No Numa", "Der Riese"):
                    text = self.gsc.call(HUD_MOD, "format_gauntlet_badge_text", 3, 12, 75, label, nxt, suffix)
                    self.assertEqual(text, gauntlet_badge(label, 3, 12, ",".join(ids) or "none", nxt))
                    self.assertTrue(text.isascii())
                    self.assertIn(f"C3 S12{suffix}", text)
                    self.assertTrue(text.endswith(nxt) or (nxt == "Nacht der Untoten" and text.endswith("Nacht")))
                    self.assertLessEqual(len(text), 48)
        self.assertEqual(self.gsc.call(HUD_MOD, "format_gauntlet_badge_text", 1, 2, 9, "GAUNTLET", "Der Riese"),
                         "GAUNTLET - C1 S2 | Next: Der Riese")


class StageInit(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.dvars.set("gauntlet_enabled", "1")
        self.dvars.set("gauntlet_roguelite", "1")
        self.gsc = GscRuntime(MOD_ROOT, self.dvars)
        self.hooks: list[tuple[str, str]] = []
        ptr = self.gsc.register_py_callback(
            "reg", lambda _self, name, fn, gate, first=UNDEFINED: self.hooks.append((name, gate, first)) or True)
        self.gsc.level.set_field("bz_register_hook_fn", ptr)
        self.host = FakeEntity("Host", ent_num=0)
        self.guest = FakeEntity("Guest", ent_num=1)
        self.gsc.players.extend([self.host, self.guest])

    def init(self, stage: int = 2, cycle: int = 1, map_name: str = FACTORY) -> list:
        self.gsc.call(DIR_MOD, "gauntlet_directives_stage_init", _state(stage, cycle), _info(map_name))
        return _list(self.gsc.level.get_field("gauntlet_directives"))

    def threads(self) -> list[tuple[str, list]]:
        return [(name.split("::")[-1], args) for _, name, args in self.gsc.thread_intents]

    def test_stage_2_on_der_riese_rolls_headhunter(self) -> None:
        self.gsc.level.set_field("gauntlet_test_directive", "headhunter")
        self.assertEqual(self.init(), ["headhunter"])
        self.assertEqual(self.gsc.level.get_field("gauntlet_directive_badge"), " HEADHUNTER")
        self.assertEqual(self.gsc.level.get_field("gauntlet_directive_prep_text"), "HEADHUNTER")
        self.assertIs(self.gsc.level.get_field("gauntlet_directive_prep_s"), UNDEFINED)
        self.assertEqual(_events(self.gsc, "DIRECTIVE"), [{
            "stage": "2", "cycle": "1", "ids": "headhunter", "previous": "none", "pool": ",".join(_list(self.gsc.call(DIR_MOD, "directive_pool", FACTORY, 6))),
            "forced": "1", "map": FACTORY,
        }])
        self.assertEqual(_events(self.gsc, "DIRECTIVE_EFFECT"),
                         [{"id": "headhunter", "event": "apply", "stage": "2", "badge": " HEADHUNTER"}])
        self.assertEqual(self.hooks, [("actor_damage", "core", True), ("round_start", "core", UNDEFINED),
                                      ("player_spawned", "core", UNDEFINED), ("points_modify", "core", UNDEFINED),
                                      ("box_cost_modify", "core", UNDEFINED)])
        self.assertEqual(self.threads(), [("directive_save_on_stage_clear", ["headhunter"]),
                                          ("directive_announce_on_prep", [])])
        self.gsc.call(DIR_MOD, "gauntlet_directives_stage_init", _state(3), _info())
        self.assertEqual(len(self.hooks), 5)  # registered once per map

    def test_previous_comes_from_the_run_dvar(self) -> None:
        self.dvars.set("gauntlet_directive_last", "headhunter")
        self.assertNotIn("headhunter", self.init(stage=3))
        self.assertEqual(_events(self.gsc, "DIRECTIVE")[0]["previous"], "headhunter")

    def test_both_modes_and_stacked_rolls(self):
        for m in MAPS:
            for rogue in ("0", "1"):
                self.dvars.set("gauntlet_roguelite", rogue)
                if rogue == "0":
                    self.assertEqual(self.init(9, 3, m), [])
                    continue
                self.assertEqual(len(self.init(2, 1, m)), 1)
                self.dvars.set("gauntlet_directive_last", "blitz,marked")
                ids = self.init(9, 3, m)
                self.assertEqual(len(set(ids)), 2)
                self.assertTrue(set(ids).isdisjoint({"blitz", "marked"}))

    def test_no_directive_on_stage_1_or_when_off(self) -> None:
        cases = (
            ({}, 1, FACTORY),
            ({"gauntlet_roguelite": "1"}, 1, FACTORY),
            ({"gauntlet_directives": "0"}, 2, FACTORY),
        )
        for dvars, stage, map_name in cases:
            with self.subTest(dvars=dvars, stage=stage, map=map_name):
                self.setUp()
                for k, v in dvars.items():
                    self.dvars.set(k, v)
                self.assertEqual(self.init(stage=stage, map_name=map_name), [])
                self.assertEqual(self.gsc.level.get_field("gauntlet_directive_badge"), "")
                self.assertEqual(self.gsc.level.get_field("gauntlet_directive_prep_text"), "")
                event = _events(self.gsc, "DIRECTIVE")[0]
                self.assertEqual(event["ids"], "none")
                self.assertEqual(_events(self.gsc, "DIRECTIVE_EFFECT"), [])
                self.assertEqual(self.threads(), [("directive_save_on_stage_clear", [""])])

    def test_forced_knob_wins(self) -> None:
        self.gsc.level.set_field("gauntlet_test_directive", "headhunter")
        self.assertEqual(self.init(stage=2, map_name="nazi_zombie_asylum"), ["headhunter"])
        self.assertEqual(_events(self.gsc, "DIRECTIVE")[0]["forced"], "1")
        self.setUp()
        self.gsc.level.set_field("gauntlet_test_directive", "none")
        self.assertEqual(self.init(), [])
        self.assertEqual(_events(self.gsc, "DIRECTIVE")[0]["forced"], "1")

    def test_classic_and_enhanced_do_nothing(self) -> None:
        self.dvars.set("gauntlet_enabled", "0")
        self.assertEqual(self.init(), [])
        self.assertEqual(self.gsc.emitted_events, [])
        self.assertEqual(self.hooks, [])
        self.assertEqual(self.gsc.thread_intents, [])

    def test_announcement_at_prep_first_round_and_late_join(self) -> None:
        self.gsc.level.set_field("gauntlet_test_directive", "headhunter")
        self.init()
        text = "DIRECTIVE: HEADHUNTER - headshots 2x, body shots 0.7x"
        self.gsc.call(DIR_MOD, "directive_announce_all", "prep")
        self.assertEqual(self.gsc.player_bold_prints, [(self.host, text), (self.guest, text)])
        self.gsc.call(DIR_MOD, "directive_on_round_start", 6)
        self.gsc.call(DIR_MOD, "directive_on_round_start", 7)
        self.assertEqual(len(self.gsc.player_bold_prints), 4)  # once more, on the Stage's first round
        late = FakeEntity("LateGuest", ent_num=2)
        self.gsc.call(DIR_MOD, "directive_on_player_spawned", late)
        self.gsc.call(DIR_MOD, "directive_on_player_spawned", late)
        self.gsc.call(DIR_MOD, "directive_on_player_spawned", self.host)  # already told
        self.assertEqual(self.gsc.player_bold_prints[4:], [(late, text)])
        announces = [e for e in _events(self.gsc, "DIRECTIVE_EFFECT") if e["event"] == "announce"]
        self.assertEqual([(e["when"], e["players"]) for e in announces], [("prep", "2"), ("round", "2"), ("spawn", "1")])
        self.assertEqual(announces[0]["text"], text)

    def test_no_announcement_without_a_directive(self) -> None:
        self.init(stage=1)
        self.gsc.call(DIR_MOD, "directive_on_round_start", 1)
        self.gsc.call(DIR_MOD, "directive_on_player_spawned", self.host)
        self.assertEqual(self.gsc.player_bold_prints, [])


class HeadhunterDamage(unittest.TestCase):
    """Through the real _bz_hooks actor_damage dispatch and its published register pointer."""

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        for gate in ("gauntlet_enabled", "gauntlet_roguelite", "bz_enabled"):
            self.dvars.set(gate, "1")
        self.gsc = BzGscRuntime(MOD_ROOT, self.dvars)
        self.gsc.legacy_noop_async = True
        self.gsc.call(HOOKS_MOD, "bz_ensure_default_modules_registered")
        self.gsc.level.set_field("gauntlet_test_directive", "headhunter")
        self.player = FakeEntity("Host", ent_num=0)
        self.gsc.players.append(self.player)
        self.zombie = FakeEntity("Zombie", ent_num=40, is_player=False)
        self.zombie.set_field("health", 5000)
        self.zombie.set_field("animname", "zombie")

    def hit(self, loc: str, mod: str = "MOD_RIFLE_BULLET", weapon: str = "kar98k", target=None) -> int:
        return self.gsc.call(HOOKS_MOD, "bz_actor_damage_dispatch", target or self.zombie, self.player, self.player,
                             100, 0, mod, weapon, UNDEFINED, UNDEFINED, loc, 0)

    def test_register_pointer_is_published_by_bz_hooks(self) -> None:
        ptr = self.gsc.level.get_field("bz_register_hook_fn")
        self.assertIsNot(ptr, UNDEFINED)

    def test_headhunter_doubles_headshots_and_cuts_body_shots(self) -> None:
        self.assertEqual(self.hit("head"), 100)  # no Directive yet
        self.gsc.call(DIR_MOD, "gauntlet_directives_stage_init", _state(2), _info())
        self.assertEqual(self.hit("head"), 200)
        self.gsc.sim_time_ms += 200
        self.assertEqual(self.hit("torso_upper"), 70)
        self.assertEqual(self.hit("helmet", mod="MOD_PISTOL_BULLET"), 200)
        self.assertEqual(self.hit("none"), 100)
        self.assertEqual(self.hit("head", mod="MOD_MELEE"), 100)
        self.assertEqual(self.hit("head", weapon="tesla_gun"), 100)
        dog = FakeEntity("Dog", ent_num=41, is_player=False)
        dog.set_field("health", 500)
        dog.set_field("animname", "zombie_dog")
        self.assertEqual(self.hit("head", target=dog), 100)
        self.assertEqual(self.gsc.level.get_field("gauntlet_directive_hits_head"), 2)
        self.assertEqual(self.gsc.level.get_field("gauntlet_directive_hits_body"), 1)
        hits = [e for e in _events(self.gsc, "DIRECTIVE_EFFECT") if e["event"] == "hit"]
        self.assertEqual([(h["mult"], h["loc"]) for h in hits][:2], [("2", "head"), ("0.7", "torso_upper")])
        self.assertEqual(hits[0]["mod"], "MOD_RIFLE_BULLET")

    def test_the_actor_damage_hook_runs_before_the_elite_armour(self) -> None:
        before = self.gsc.level.get_field("bz_hooks").get_item("actor_damage").size
        self.gsc.call(DIR_MOD, "gauntlet_directives_stage_init", _state(2), _info())
        entries = self.gsc.level.get_field("bz_hooks").get_item("actor_damage")
        self.assertEqual(entries.size, before + 1)
        self.assertEqual(entries.get_item(0).get_field("fn").func_name, "directive_on_actor_damage")

    def engine_hit(self, loc: str, dealt: int = 100) -> int:
        """The engine has dealt ``dealt``; the mod's post-hit dispatch then tops up or gives back."""
        z = FakeEntity("Hit", ent_num=42, is_player=False)
        z.set_field("animname", "zombie")
        z.set_field("maxhealth", 1000)
        z.set_field("health", 1000 - dealt)
        z.set_field("damagetaken", dealt)
        z.set_field("damageweapon", "kar98k")
        self.gsc.sim_time_ms += 500
        self.gsc.call_on(z, HOOKS_MOD, "bz_global_damage_wrapper", "MOD_RIFLE_BULLET", loc, UNDEFINED, self.player)
        return 1000 - z.get_field("health")

    def test_the_dispatch_gives_a_body_shot_reduction_back(self) -> None:
        self.assertEqual(self.engine_hit("torso_upper"), 100)
        self.gsc.call(DIR_MOD, "gauntlet_directives_stage_init", _state(2), _info())
        self.assertEqual(self.engine_hit("torso_upper"), 70)
        self.assertEqual(self.engine_hit("left_leg_lower", dealt=40), 28)
        self.assertEqual(self.engine_hit("head"), 200)

    def test_a_brute_body_shot_takes_035x(self) -> None:
        # Headhunter first (final 70 of 100), then the Brute's 50% armour on the scaled hit.
        plan = self.gsc.call("maps\\_bz_variants", "bz_variants_elite_armour_plan", 50, 100, 100, 70)
        dealt, taken, bonus, refund = (plan.get_field(k) for k in ("dealt", "taken", "bonus_delta", "refund"))
        self.assertEqual((dealt, taken, bonus, refund), (70, 35, 30, 65))
        self.assertEqual(70 + bonus - 100, 0)  # no further top-up or give-back from the dispatch
        self.assertEqual(100 - refund, 35)
        head = self.gsc.call("maps\\_bz_variants", "bz_variants_elite_armour_plan", 100, 100, 100, 200)
        self.assertEqual((head.get_field("taken"), head.get_field("bonus_delta"), head.get_field("refund")), (200, 0, 0))

    def test_stacks_with_an_existing_damage_multiplier(self) -> None:
        self.gsc.call(DIR_MOD, "gauntlet_directives_stage_init", _state(2), _info())
        ctx = GscStruct()
        for k, v in (("mod", "MOD_RIFLE_BULLET"), ("hit_loc", "torso_lower"), ("weapon", "kar98k"),
                     ("damage", 100), ("damage_mult", 0.5)):
            ctx.set_field(k, v)
        self.gsc.call(DIR_MOD, "directive_on_actor_damage", self.zombie, ctx)
        self.assertAlmostEqual(ctx.get_field("damage_mult"), 0.35)  # a Brute's body shot


class DirectiveEffects(unittest.TestCase):
    def setUp(self):
        self.dvars = FakeDvarStore()
        for gate in ("gauntlet_enabled", "gauntlet_roguelite", "bz_enabled", "bz_classes"):
            self.dvars.set(gate, "1")
        self.gsc = BzGscRuntime(MOD_ROOT, self.dvars)
        self.gsc.legacy_noop_async = True
        self.gsc.call(HOOKS_MOD, "bz_ensure_default_modules_registered")
        self.host = FakeEntity("Host", ent_num=0)
        self.gsc.players.append(self.host)

    def activate(self, ids):
        self.gsc.level.set_field("gauntlet_test_directive", ids)
        self.gsc.call(DIR_MOD, "gauntlet_directives_stage_init", _state(9, 3), _info())

    def test_kino_bargain_requotes_the_opening_chest_and_preserves_fire_sale(self):
        prices = []

        def refresh(_self, base):
            prices.append(self.gsc.call(HOOKS_MOD, "bz_box_cost_modify", UNDEFINED, base))

        self.gsc.level.set_field("kino_refresh_chests", self.gsc.register_py_callback("chests", refresh))
        self.gsc.level.set_field("zombie_treasure_chest_cost", 950)
        self.gsc.level.set_field("gauntlet_test_directive", "bargain_bin")
        self.gsc.call(DIR_MOD, "gauntlet_directives_stage_init", _state(2), _info("kinodertoten"))
        self.assertEqual(prices, [475])
        self.assertEqual(self.gsc.call(HOOKS_MOD, "bz_box_cost_modify", self.host, 10), 10)
        self.assertEqual(self.gsc.level.zombie_treasure_chest_cost, 950)

    def test_kino_blitz_and_guest_headshots_use_one_score_event(self):
        self.gsc.level.set_field("script", "kinodertoten")
        self.gsc.level.set_field("gauntlet_test_directive", "blitz,marked")
        self.gsc.call(DIR_MOD, "gauntlet_directives_stage_init", _state(9, 3), _info("kinodertoten", 8))
        self.assertEqual(self.gsc.level.gauntlet_spawn_delay_mult, 0.75)
        self.assertEqual(self.gsc.level.bz_elite_directive, "marked")
        guest = FakeEntity("Guest", ent_num=1)
        self.gsc.players.append(guest)
        self.gsc.level.set_field("gauntlet_test_bounty", "sharpshooter")
        self.gsc.call(r"maps\_gauntlet_bounties", "bounty_start", 9, 3, 8)
        for event in ("damage", "damage_ads", "death"):
            self.assertEqual(self.gsc.call(HOOKS_MOD, "bz_points_modify", guest, 100, event,
                                           "MOD_RIFLE_BULLET", "head"), 125)
        self.assertEqual(self.gsc.level.gauntlet_bounty.progress, 1)
        self.assertEqual(self.gsc.level.gauntlet_bounty.target, 90)

    def test_bargain_prices_prompt_debit_and_reset(self):
        self.activate("bargain_bin")
        self.assertEqual(self.gsc.level.get_field("gauntlet_directive_prep_s"), 30)
        self.assertEqual(self.gsc.call(HOOKS_MOD, "bz_box_cost_modify", self.host, 950), 475)
        self.assertEqual(self.gsc.call(HOOKS_MOD, "bz_box_cost_modify", self.host, 400), 400)
        for fn, item, price in (("standard_perk", "juggernog", 1875), ("perk_t2", "juggernog", 3750),
                                ("apex_perk", "lucky", 7500), ("class", "broker", 5250),
                                ("pap_upgrade", "double_pap", 3750), ("pap_upgrade", "pap_cluster", 3750)):
            self.assertEqual(self.gsc.call(RULES, "bz_get_" + fn + "_price", item), price, item)
        self.assertEqual(self.gsc.call(r"maps\_bz_stations", "bz_stations_get_single_pap_price"), 3750)
        self.assertEqual(self.gsc.call(r"maps\_bz_stations", "bz_wallbuy_price", "pap_cluster"), 5000)
        self.assertEqual(self.gsc.call(r"maps\_bz_companions", "bz_companions_get_hire_price"), 3750)
        self.assertEqual(self.gsc.call(RULES, "bz_get_companion_tier", 1, FACTORY).get_field("price"), 2250)
        self.assertEqual(self.gsc.call(r"maps\_gauntlet_roguelite", "roguelite_price", "perk", "juggernog"), 1875)
        self.host.set_field("score", 1875)
        result = self.gsc.call(r"maps\_bz_state", "bz_try_buy_perk", self.host, "juggernog")
        self.assertEqual((result.get_field("cost"), self.host.get_field("score")), (1875, 0))
        self.host.set_field("bz_class", "broker")
        self.assertEqual(self.gsc.call(HOOKS_MOD, "bz_box_cost_modify", self.host, 950), 475)
        self.activate("none")
        self.assertEqual(self.gsc.call(RULES, "bz_get_standard_perk_price", "juggernog"), 2500)
        self.assertIs(self.gsc.level.get_field("gauntlet_directive_prep_s"), UNDEFINED)

    def test_bargain_preserves_the_cluster_wall_price_on_both_paths(self):
        self.activate("bargain_bin")
        for wall, cost in ((True, 5000), (False, 3750)):
            buyer = FakeEntity("Buyer", ent_num=1)
            buyer.set_field("score", 4999)
            result = self.gsc.call(r"maps\_bz_state", "bz_try_buy_pap_upgrade",
                                   buyer, "pap_cluster", "", True, wall)
            self.assertEqual(result.get_field("cost"), cost)
            self.assertEqual(result.get_field("status"), "insufficient_points" if wall else "ok")
            self.assertEqual(buyer.get_field("score"), 4999 if wall else 1249)

    def test_blackout_drops_once_per_even_stage_round_and_outside_the_cap(self):
        self.activate("blackout")
        level = self.gsc.level
        level.set_field("gauntlet_stage_info", _info(start_round=17))
        level.set_field("powerup_drop_count", 5)
        variables = GscArray()
        variables.set_item("zombie_powerup_drop_max_per_round", 5)
        level.set_field("zombie_vars", variables)
        drops = []
        def drop(_self, origin, name):
            drops.append(name)
            return GscStruct()

        level.set_field("bz_powerup_force_drop_fn", self.gsc.register_py_callback("drop", drop))
        for number in range(17, 25):
            for _ in range(2):
                self.gsc.call(DIR_MOD, "directive_on_round_start", number)
        self.assertEqual(drops, ["full_ammo"] * 4)
        self.assertEqual(level.get_field("powerup_drop_count"), 5)
        emitted = _events(self.gsc, "DIRECTIVE_EFFECT")
        self.assertEqual([e["ordinal"] for e in emitted if e["event"] == "full_ammo"], ["2", "4", "6", "8"])
        self.activate("none")
        self.gsc.call(DIR_MOD, "directive_on_round_start", 18)
        self.assertEqual(len(drops), 4)

    def test_blackout_skips_zombie_host_even_before_sessionstate_changes(self):
        self.activate("blackout")
        self.host.set_field("origin", (0, 0, 400))
        self.host.set_field("sessionstate", "playing")
        self.host.set_field("is_zombie", True)
        guest = FakeEntity("Guest", ent_num=1)
        guest.set_field("origin", (120, 240, 10))
        self.gsc.players.append(guest)
        drops = []

        def drop(_self, origin, name):
            drops.append((origin, name))
            return GscStruct()

        variables = GscArray()
        variables.set_item("zombie_powerup_drop_max_per_round", 5)
        self.gsc.level.set_field("zombie_vars", variables)
        self.gsc.level.set_field("bz_powerup_force_drop_fn", self.gsc.register_py_callback("drop", drop))
        self.gsc.call(DIR_MOD, "blackout_drop", 2)
        self.assertEqual(drops, [((120, 240, 10), "full_ammo")])

    def test_blitz_scoring_and_promotions(self):
        self.activate("blitz,marked")
        self.assertEqual(self.gsc.level.get_field("gauntlet_spawn_delay_mult"), 0.75)
        for src in ("damage", "damage_ads", "death", "bonus_points", "score"):
            expected = 100 if src in ("bonus_points", "score") else 125
            self.assertEqual(self.gsc.call(HOOKS_MOD, "bz_points_modify", self.host, 100, src), expected)
        self.host.set_field("bz_class", "broker")
        self.assertEqual(self.gsc.call(HOOKS_MOD, "bz_points_modify", self.host, 400, "death"), 750)
        z = FakeEntity("Zombie", ent_num=42, is_player=False)
        z.set_field("animname", "zombie_dog")
        self.gsc.call(DIR_MOD, "blitz_apply", z)
        self.assertIs(z.get_field("bz_base_moveplaybackrate"), UNDEFINED)
        z.set_field("animname", "zombie")
        self.gsc.call(DIR_MOD, "blitz_apply", z)
        self.assertAlmostEqual(z.get_field("moveplaybackrate"), 1.15)
        z.set_field("bz_variant_id", "elite_brute")
        self.gsc.call(VARIANTS, "bz_variants_apply_rate", z, self.gsc.call(VARIANTS, "bz_variants_get_brute"))
        self.gsc.call(DIR_MOD, "blitz_apply", z)
        self.assertEqual(z.get_field("bz_base_moveplaybackrate"), 1)

    def test_marked_elite_schedule_caps_and_bounty(self):
        self.activate("marked")
        for players in range(1, 5):
            for r in range(1, 41):
                count = self.gsc.call(VARIANTS, "bz_variants_elite_count", r, players, False, True)
                expected = 0 if r < 8 else 1 if r < 12 else 2 if r < 18 else 3 if r < 24 or players < 3 else 4
                self.assertEqual(count, expected, (r, players))
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_elite_count", 19, 2, True, True), 0)
        for kind in ("brute", "charger", "volatile"):
            spec = self.gsc.call(VARIANTS, "bz_variants_get_" + kind)
            self.assertEqual((spec.get_field("min_round"), spec.get_field("kill_points")), (8, 400))
        self.activate("none")
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_elite_count", 8, 1, False, True), 0)


class Integration(unittest.TestCase):
    def test_badge_reads_the_suffix(self) -> None:
        dvars = FakeDvarStore()
        dvars.set("gauntlet_enabled", "1")
        gsc = GscRuntime(MOD_ROOT, dvars)
        gsc.level.set_field("gauntlet_directive_badge", " HEADHUNTER")
        info = GscStruct()
        info.set_field("next_display", "Shi No Numa")
        hud = gsc.call(HUD_MOD, "init_gauntlet_hud", _state(2), info, 9)
        self.assertEqual(hud.current_text, "GAUNTLET - C1 S2 HEADHUNTER | Next: Shi No Numa")
        gsc.call(HUD_MOD, "update_gauntlet_hud", 1, 3, 9)
        self.assertEqual(hud.current_text, "GAUNTLET - C1 S3 HEADHUNTER | Next: Shi No Numa")

    def test_prep_banner_names_the_directive_and_notifies_the_announcement(self) -> None:
        for prep_text, want in (("HEADHUNTER", "PREP PHASE: 2s - Round 13 - HEADHUNTER"),
                                ("", "PREP PHASE: 2s - Gear up for Round 13")):
            with self.subTest(prep_text=prep_text):
                dvars = FakeDvarStore()
                dvars.set("gauntlet_enabled", "1")
                gsc = GscRuntime(MOD_ROOT, dvars, legacy_noop_async=True)
                gsc.level.set_field("gauntlet_directive_prep_text", prep_text)
                gsc.call(MODE_MOD, "run_prep_phase", _state(2), _info(start_round=13), 2)
                banner = gsc.hud_elems[0]
                self.assertEqual(banner.set_text_calls[0], want)
                self.assertEqual(len(gsc.hud_elems), 1)  # still one element
                self.assertIn("gauntlet_prep_phase_start", [n for _, n in gsc.notifies])

    def test_prep_duration_reads_a_directive_override(self) -> None:
        gsc = GscRuntime(MOD_ROOT, FakeDvarStore())
        info = GscStruct()
        info.set_field("prep_duration", 45)
        self.assertEqual(gsc.call(MODE_MOD, "resolve_prep_phase_duration", info), 45)
        gsc.level.set_field("gauntlet_directive_prep_s", 30)
        self.assertEqual(gsc.call(MODE_MOD, "resolve_prep_phase_duration", info), 30)
        info.set_field("prep_duration", 0)
        self.assertEqual(gsc.call(MODE_MOD, "resolve_prep_phase_duration", info), 0)  # Stage 1 never gets one

    def test_run_dvar_is_cleared_with_the_run_and_summarised(self) -> None:
        dvars = FakeDvarStore()
        dvars.set("gauntlet_directive_last", "headhunter")
        gsc = GscRuntime(MOD_ROOT, dvars)
        gsc.call("maps\\_gauntlet_state", "clear_run_state")
        self.assertEqual(dvars.get("gauntlet_directive_last"), "")
        self.assertEqual(gsc.call("maps\\_gauntlet_wipe", "run_summary_directives"), "none")
        gsc.level.set_field("gauntlet_directives", _arr(["headhunter"]))
        self.assertEqual(gsc.call("maps\\_gauntlet_wipe", "run_summary_directives"), "headhunter")
        wipe = (MOD_ROOT / "maps" / "_gauntlet_wipe.gsc").read_text(encoding="latin1")
        self.assertIn('summary_fields[6] = "directives=" + run_summary_directives();', wipe)

    def test_test_seam_publishes_the_knob_and_release_does_not(self) -> None:
        dvars = FakeDvarStore()
        dvars.set("gauntlet_test_directive", "headhunter")
        gsc = GscRuntime(MOD_ROOT, dvars)
        gsc.call("maps\\_bz_test_seam", "bz_test_publish_client_stage", "stage=2")
        self.assertEqual(gsc.level.get_field("gauntlet_test_directive"), "headhunter")
        self.assertEqual(dvars.get("gauntlet_test_directive"), "")
        dvars.set("gauntlet_test_directive", "none")
        gsc.call("maps\\_bz_test_seam", "bz_test_publish_client_stage", "stage=3")
        self.assertEqual(dvars.get("gauntlet_test_directive"), "none")
        release = (MOD_ROOT / "profiles" / "release" / "maps" / "_bz_test_seam.gsc").read_text(encoding="latin1")
        self.assertNotIn("gauntlet_test_directive", release)
        self.assertNotIn("gauntlet_test", _code(DIR_PATH).replace("level.gauntlet_test_directive", ""))


class Budgets(unittest.TestCase):
    def count_refs(self, prefix: str) -> int:
        return sum(len(re.findall(REF_RE, _code(p))) for p in (MOD_ROOT / "maps").glob(prefix + "*.gsc"))

    def test_zero_net_script_references(self) -> None:
        self.assertLessEqual(self.count_refs("_bz_"), 496)
        self.assertLessEqual(self.count_refs("_gauntlet_"), 335)
        code = _code(DIR_PATH)
        self.assertNotRegex(code, r"#include")
        self.assertNotRegex(code, r"[\w\\]+::\w")  # only local ::func pointers
        mode = _code(MOD_ROOT / "maps" / "_gauntlet_mode.gsc")
        self.assertEqual(mode.count("maps\\_gauntlet_directives::gauntlet_directives_stage_init( state, stage_info );"), 1)
        self.assertNotIn("_gauntlet_hud::on_pre_zombiemode_init", mode)
        self.assertNotIn("on_pre_zombiemode_init", _code(MOD_ROOT / "maps" / "_gauntlet_hud.gsc"))

    def test_zero_assets_and_hud_elements(self) -> None:
        code = _code(DIR_PATH)
        for builtin in ("LoadFX", "Precache", "PlaySound", "PlayLocalSound", "PlayFX", "NewHudElem",
                        "NewClientHudElem", "Spawn(", "SetModel"):
            self.assertNotIn(builtin.lower(), code.lower(), builtin)
        self.assertNotIn(",fx,", (MOD_ROOT / "mod.csv").read_text(encoding="latin1"))
        self.assertIn("rawfile,maps/_gauntlet_directives.gsc", (MOD_ROOT / "mod.csv").read_text(encoding="latin1"))

    def test_bounties_use_existing_assets_and_status_line(self) -> None:
        path = MOD_ROOT / "maps" / "_gauntlet_bounties.gsc"
        self.assertTrue(path.read_bytes().isascii())
        code = _code(path)
        self.assertNotRegex(code, r"(?i)\b(?:foreach|LoadFX|Precache\w*|PlaySound|PlayFX|New\w*HudElem|Spawn|SetModel)\s*\(")
        self.assertEqual(re.findall(r'(?i)\bPlayLocalSound\s*\(\s*([^\)]+?)\s*\)', code), ['"cha_ching"'])
        self.assertIn("rawfile,maps/_gauntlet_bounties.gsc", (MOD_ROOT / "mod.csv").read_text(encoding="latin1"))
        release = MOD_ROOT / "profiles" / "release" / "maps" / "_bz_test_seam.gsc"
        self.assertNotIn("gauntlet_test_bounty", release.read_text(encoding="latin1"))

    def test_no_foreach_and_ascii(self) -> None:
        self.assertTrue(DIR_PATH.read_bytes().isascii())
        self.assertNotRegex(_code(DIR_PATH), r"\bforeach\b")


if __name__ == "__main__":
    unittest.main()
