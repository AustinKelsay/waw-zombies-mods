"""Offline contracts for the Zombie Variant module and the Pack Leader (Base Zombies ADR-0013, #267)."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.gsc_runtime import FakeDvarStore, GscArray, GscStruct, UNDEFINED
from tests.waw_sim import BuiltinRegistry, BzGscRuntime, FakeEntity

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
VARIANTS = "maps\\_bz_variants"
HOOKS = "maps\\_bz_hooks"
DER_RIESE = "nazi_zombie_factory"
SHI_NO_NUMA = "nazi_zombie_sumpf"
NACHT = "nazi_zombie_prototype"
VERRUCKT = "nazi_zombie_asylum"

# Stock zombie health by round, worked by hand from _zombiemode.gsc ai_calculate_health():
# 150, +100 a round through round 9, then +10% (truncated) a round.
ROUND_HEALTH = {1: 150, 2: 250, 6: 650, 9: 950, 10: 1045, 11: 1149, 12: 1263, 13: 1389, 14: 1527, 15: 1679}
# Every stock table Der Riese keys by animname (_zombiemode, _zombiemode_spawner, _zombiemode_tesla,
# and the patched zombie melee animscript).
ANIM_TABLES = (
    "scr_anim", "_zombie_deaths", "_zombie_rise_anims", "_zombie_rise_death_anims", "_zombie_tesla_death",
    "_zombie_tesla_crawl_death", "_zombie_board_taunt", "_zombie_taunt", "_zombie_run_taunt", "_zombie_melee",
    "_zombie_run_melee", "_zombie_walk_melee", "_zombie_stumpy_melee", "_zombie_melee_crawl",
)


class VariantWorld:
    """Spawners and AI the engine doubles hand back: StalingradSpawn, ForceTeleport, GetAiSpeciesArray."""

    def __init__(self) -> None:
        self.ai: list[FakeEntity] = []
        self.next_spawn: FakeEntity | None = None
        self.spawned_from: list[FakeEntity] = []

    def functions(self, runtime, name, args, line):
        if name == "getaispeciesarray":
            return True, GscArray([z for z in self.ai if int(z.get_field("health")) > 0])
        return False, UNDEFINED

    def methods(self, runtime, receiver, method, args, line):
        if method == "stalingradspawn":
            self.spawned_from.append(receiver)
            ai = self.next_spawn
            if ai is not None:
                self.ai.append(ai)
            return True, ai if ai is not None else UNDEFINED
        if method == "forceteleport":
            receiver.set_field("origin", args[0])
            receiver.__dict__.setdefault("teleports", []).append(args[0])
            return True, UNDEFINED
        return False, UNDEFINED


def vec(x, y, z) -> GscArray:
    return GscArray([x, y, z])


def entity(name: str, origin, *, player: bool = False, health: int = 100) -> FakeEntity:
    ent = FakeEntity(name, is_player=player)
    ent.set_field("origin", vec(*origin))
    ent.set_field("angles", vec(0, 0, 0))
    ent.set_field("health", health)
    return ent


def stock_zombie(origin=(0, 0, 0)) -> FakeEntity:
    """A zombie as stock zombie_spawn_init() leaves it: animname "zombie", round health, a walk cycle."""
    z = entity("zombie", origin, health=950)
    z.set_field("maxhealth", 950)
    z.set_field("animname", "zombie")
    z.set_field("zombie_move_speed", "walk")
    z.set_field("has_legs", True)
    z.set_field("a", GscStruct())
    return z


def anim_tables(level: GscStruct) -> None:
    scr = GscArray()
    zombie_set = GscArray()
    for n in range(1, 8):
        zombie_set.set_item(f"walk{n}", f"%walk{n}")
    for n in range(1, 6):
        zombie_set.set_item(f"run{n}", f"%run{n}")
    for n in range(1, 4):
        zombie_set.set_item(f"sprint{n}", f"%sprint{n}")
    scr.set_item("zombie", zombie_set)
    scr.set_item("zombie_dog", GscArray(["%dog_run"]))
    level.set_field("scr_anim", scr)
    for table in ANIM_TABLES[1:]:
        arr = GscArray()
        arr.set_item("zombie", GscArray([f"%{table}_a", f"%{table}_b"]))
        level.set_field(table, arr)


class VariantCase(unittest.TestCase):
    map_name = DER_RIESE

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        for gate in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled", "bz_elements_enabled"):
            self.dvars.set(gate, "1")
        self.dvars.set("gauntlet_enabled", "0")
        self.dvars.set("bz_companions_enabled", "0")
        self.world = VariantWorld()
        registry = BuiltinRegistry(functions=self.world.functions, methods=self.world.methods)
        self.gsc = BzGscRuntime(MOD_ROOT, self.dvars, registries=(registry,))
        self.level = self.gsc.level
        self.level.set_field("script", self.map_name)
        zv = GscArray()
        zv.set_item("zombie_point_scalar", 1)
        self.level.set_field("zombie_vars", zv)
        anim_tables(self.level)
        self.p1 = entity("PlayerOne", (0, 0, 0), player=True)
        self.p1.set_field("score", 500)
        self.p1.set_field("score_total", 500)
        self.p1.set_field("sessionstate", "playing")
        self.gsc.players.append(self.p1)

    def init(self) -> None:
        if self.level.get_field("bz_variants_api") is UNDEFINED or self.dvars.get_int("bz_enabled") != 1:
            self.gsc.call(HOOKS, "bz_pre_init")
            self.gsc.call(HOOKS, "bz_init")

    def pack_leader(self):
        return self.gsc.call(VARIANTS, "bz_variants_get", "pack_leader")

    def events(self, event: str | None = None) -> list[dict[str, str]]:
        out = []
        for line in self.gsc.emitted_events:
            if not line.startswith("BZ_EVENT|VARIANT|"):
                continue
            fields = dict(kv.split("=", 1) for kv in line.split("|", 2)[2].split(";"))
            if event is None or fields.get("event") == event:
                out.append(fields)
        return out

    def dog_round(self, round_num: int, hounds_left: int) -> None:
        flags = GscArray()
        flags.set_item("dog_round", True)
        self.level.set_field("flag", flags)
        self.level.set_field("round_number", round_num)
        self.level.set_field("zombie_total", hounds_left)

    def spawn_pack_leader(self, round_num: int = 10, origin=(400, 0, 0)) -> tuple[FakeEntity, GscStruct]:
        self.init()
        z = stock_zombie(origin)
        rec = self.gsc.call(VARIANTS, "bz_variants_apply", z, self.pack_leader(), round_num, len(self.gsc.players))
        self.world.ai.append(z)
        return z, rec


class TestPackLeaderHealth(VariantCase):
    def test_round_zombie_health_matches_stock(self) -> None:
        for round_num, hp in ROUND_HEALTH.items():
            with self.subTest(round=round_num):
                self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_round_zombie_health", round_num), hp)

    def test_adr_worked_examples(self) -> None:
        v = self.pack_leader()
        # ADR-0013: solo at round 10 is 8 x 1,045 = 8,360; four players at round 15 is 8 x 1,679 x 2.5 = 33,580.
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_calc_health", v, 10, 1), 8360)
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_calc_health", v, 15, 4), 33580)
        # Two players at round 10: 8 x 1,045 x 1.5.
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_calc_health", v, 10, 2), 12540)
        # Three players at round 12: 8 x 1,263 x 2.
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_calc_health", v, 12, 3), 20208)

    def test_minimum_4000(self) -> None:
        v = self.pack_leader()
        # 8 x 250 = 2,000 and 8 x 150 = 1,200 both lift to the 4,000 floor; 8 x 650 = 5,200 does not.
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_calc_health", v, 2, 1), 4000)
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_calc_health", v, 1, 1), 4000)
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_calc_health", v, 6, 1), 5200)

    def test_far_rounds_stay_below_2_pow_31(self) -> None:
        hp = self.gsc.call(VARIANTS, "bz_variants_calc_health", self.pack_leader(), 400, 4)
        self.assertLessEqual(hp, 2_000_000_000)
        self.assertGreater(hp, 0)

    def test_unknown_variant_has_no_row(self) -> None:
        self.assertIs(self.gsc.call(VARIANTS, "bz_variants_get", "elite"), UNDEFINED)


class TestPackLeaderGates(VariantCase):
    def reason(self, enabled, round_num, map_name) -> str:
        return self.gsc.call(VARIANTS, "bz_variants_pack_leader_skip_reason", enabled, round_num, map_name)

    def test_round_10_gate(self) -> None:
        self.assertEqual(self.reason(True, 10, DER_RIESE), "")
        self.assertEqual(self.reason(True, 17, DER_RIESE), "")
        self.assertEqual(self.reason(True, 9, DER_RIESE), "round")
        self.assertEqual(self.reason(True, 6, DER_RIESE), "round")

    def test_hellhound_map_gate(self) -> None:
        # Nacht and Verruckt have no Hellhound Rounds; Shi No Numa waits for its own exemptions (#268).
        for map_name in (NACHT, VERRUCKT, SHI_NO_NUMA):
            with self.subTest(map=map_name):
                self.assertEqual(self.reason(True, 12, map_name), "map")

    def test_classic_gate(self) -> None:
        for map_name in (NACHT, VERRUCKT, SHI_NO_NUMA, DER_RIESE):
            with self.subTest(map=map_name):
                self.assertEqual(self.reason(False, 12, map_name), "classic")

    def test_classic_mode_registers_nothing(self) -> None:
        self.dvars.set("bz_enabled", "0")
        self.init()
        self.assertIs(self.level.get_field("bz_variants_started"), UNDEFINED)
        self.assertIs(self.level.get_field("bz_hooks"), UNDEFINED)
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_on_hellhound_round", 12))
        self.assertEqual(self.gsc.emitted_events, [])
        self.assertEqual(self.gsc.thread_intents, [])

    def test_enhanced_init_watches_hellhound_rounds(self) -> None:
        self.init()
        self.assertIs(self.level.get_field("bz_variants_started"), True)
        threads = [name for _, name, _ in self.gsc.thread_intents]
        self.assertIn("bz_variants_watch_hellhound_rounds", threads)

    def test_round_6_hellhound_round_skips_and_says_why(self) -> None:
        self.init()
        self.gsc.thread_intents.clear()
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_on_hellhound_round", 6))
        self.assertEqual(self.events("skip"), [{"id": "pack_leader", "event": "skip", "round": "6", "reason": "round"}])
        self.assertEqual(self.gsc.thread_intents, [])

    def test_round_10_hellhound_round_starts_one_pack_leader(self) -> None:
        self.init()
        self.gsc.thread_intents.clear()
        self.assertTrue(self.gsc.call(VARIANTS, "bz_variants_on_hellhound_round", 10))
        self.assertEqual(
            [(name, args) for _, name, args in self.gsc.thread_intents],
            [("bz_variants_pack_leader_round", [10])],
        )

    def test_player_damage_hook_runs_before_class_and_perk_saves(self) -> None:
        self.init()
        entries = self.level.get_field("bz_hooks").get_item("player_damage").to_list()
        self.assertEqual(entries[0].get_field("fn").func_name, "bz_variants_on_player_damage")


class TestPackLeaderSpawn(VariantCase):
    def test_apply_turns_a_stock_zombie_into_a_running_boss(self) -> None:
        self.dog_round(10, 6)
        z, rec = self.spawn_pack_leader(10)
        self.assertEqual(z.get_field("animname"), "boss_zombie")
        self.assertEqual(z.get_field("bz_variant_id"), "pack_leader")
        self.assertEqual((z.get_field("health"), z.get_field("maxhealth")), (8360, 8360))
        self.assertEqual(z.get_field("zombie_move_speed"), "run")
        run = z.get_field("run_combatanim")
        self.assertRegex(run, r"^%run[1-5]$")
        self.assertEqual(z.get_field("a").get_field("combatrunanim"), run)
        self.assertEqual(z.get_field("run_noncombatanim"), run)
        # One enemy still to come for stock dog_death() / round_wait().
        self.assertEqual(self.level.get_field("zombie_total"), 7)
        self.assertEqual(rec.get_field("round"), 10)
        spawn = self.events("spawn")
        self.assertEqual(len(spawn), 1)
        self.assertEqual((spawn[0]["id"], spawn[0]["health"], spawn[0]["round"], spawn[0]["move"]),
                         ("pack_leader", "8360", "10", "run"))

    def test_every_animname_table_is_aliased(self) -> None:
        self.spawn_pack_leader(10)
        for table in ANIM_TABLES:
            with self.subTest(table=table):
                arr = self.level.get_field(table)
                self.assertIs(arr.get_item("boss_zombie"), arr.get_item("zombie"))
        self.assertEqual(self.level.get_field("scr_anim").get_item("boss_zombie").get_item("run3"), "%run3")

    def test_alias_keeps_an_existing_boss_set_and_skips_missing_tables(self) -> None:
        own = GscArray(["%own_boss_melee"])
        self.level.get_field("_zombie_melee").set_item("boss_zombie", own)
        self.level.set_field("_zombie_stumpy_melee", UNDEFINED)
        self.init()
        self.gsc.call(VARIANTS, "bz_variants_alias_anims", "boss_zombie")
        self.assertEqual(self.level.get_field("_zombie_melee").get_item("boss_zombie").to_list(), ["%own_boss_melee"])
        self.assertIs(self.level.get_field("_zombie_stumpy_melee"), UNDEFINED)

    def test_spawn_uses_an_open_spawner_after_stock_init(self) -> None:
        self.init()
        locked = entity("spawner_locked", (10, 0, 0))
        locked.set_field("locked_spawner", True)
        open_spawner = entity("spawner_open", (900, 0, 0))
        self.level.set_field("enemy_spawns", GscArray([locked, open_spawner]))
        self.dog_round(11, 8)
        self.world.next_spawn = stock_zombie((900, 0, 0))
        self.gsc.async_driver = lambda receiver, name, args: None
        ai = self.gsc.call(VARIANTS, "bz_variants_spawn", "pack_leader", 11)
        self.assertIs(ai, self.world.next_spawn)
        self.assertEqual(self.world.spawned_from, [open_spawner])
        self.assertIs(open_spawner.get_field("script_moveoverride"), True)
        self.assertEqual(ai.get_field("health"), 9192)  # 8 x 1,149
        self.assertEqual(self.level.get_field("zombie_total"), 9)
        watchers = sorted(name for _, name, _ in self.gsc.thread_intents if name.startswith("bz_variants_") and name != "bz_variants_watch_hellhound_rounds")
        self.assertEqual(watchers, [
            "bz_variants_think",
            "bz_variants_watch_death",
            "bz_variants_watch_removed",
        ])

    def test_spawn_waits_for_the_hounds_and_reports_a_round_without_them(self) -> None:
        self.init()
        self.dog_round(10, 0)
        self.level.set_field("enemy_spawns", GscArray([entity("spawner", (0, 0, 0))]))
        waits = []
        self.gsc.async_driver = lambda receiver, name, args: waits.append(name)
        self.gsc.call(VARIANTS, "bz_variants_pack_leader_round", 10)
        self.assertEqual(self.world.spawned_from, [])
        self.assertEqual(waits.count("wait"), 400)  # 20 s for dog_round_spawning() to set zombie_total
        self.assertEqual(self.events("spawn_failed"),
                         [{"id": "pack_leader", "event": "spawn_failed", "round": "10", "reason": "no_hounds"}])

    def test_a_refused_spawn_retries_then_reports(self) -> None:
        self.init()
        self.dog_round(19, 8)
        spawner = entity("spawner", (0, 0, 0))
        self.level.set_field("enemy_spawns", GscArray([spawner]))
        self.world.next_spawn = None
        self.gsc.async_driver = lambda receiver, name, args: None
        self.assertIs(self.gsc.call(VARIANTS, "bz_variants_spawn", "pack_leader", 19), UNDEFINED)
        self.assertEqual(len(self.world.spawned_from), 20)
        self.assertEqual(self.level.get_field("zombie_total"), 8)
        self.assertEqual(self.events("spawn_failed")[0]["reason"], "spawn_failed")

    def test_no_spawner_spawns_nothing_and_holds_nothing(self) -> None:
        self.init()
        self.dog_round(10, 6)
        self.level.set_field("enemy_spawns", GscArray([]))
        self.assertIs(self.gsc.call(VARIANTS, "bz_variants_spawn", "pack_leader", 10), UNDEFINED)
        self.assertEqual(self.level.get_field("zombie_total"), 6)
        self.assertEqual(self.events("spawn_failed")[0]["reason"], "no_spawner")


class TestPackLeaderCombat(VariantCase):
    def damage(self, attacker, amount: int, mod: str = "MOD_MELEE") -> int:
        ctx = GscStruct()
        ctx.set_field("attacker", attacker)
        ctx.set_field("damage", amount)
        ctx.set_field("mod", mod)
        self.gsc.call(VARIANTS, "bz_variants_on_player_damage", self.p1, ctx)
        return ctx.get_field("damage")

    def test_hits_twice_as_hard_as_a_regular_zombie(self) -> None:
        z, _ = self.spawn_pack_leader(10)
        self.p1.set_field("origin", vec(400, 87, 30))
        self.assertEqual(self.damage(z, 50), 100)
        # Each landed hit logs its 2D reach for the dog-round ai_meleeRange check.
        self.assertEqual(self.events("hit"), [{"id": "pack_leader", "event": "hit", "base": "50", "damage": "100", "dist": "87"}])
        self.assertEqual(self.damage(z, 45), 90)
        self.assertEqual(self.damage(stock_zombie(), 50), 50)
        self.assertEqual(self.damage(UNDEFINED, 50), 50)

    def test_never_sprints_but_keeps_a_crawl(self) -> None:
        z, _ = self.spawn_pack_leader(10)
        run = z.get_field("run_combatanim")
        # Stock round_spawning() makes the round's last zombie sprint.
        z.set_field("run_combatanim", "%sprint2")
        z.get_field("a").set_field("combatrunanim", "%sprint2")
        self.assertTrue(self.gsc.call(VARIANTS, "bz_variants_keep_run", z))
        self.assertEqual((z.get_field("run_combatanim"), z.get_field("a").get_field("combatrunanim")), (run, run))
        z.set_field("zombie_move_speed", "sprint")
        self.assertTrue(self.gsc.call(VARIANTS, "bz_variants_keep_run", z))
        self.assertEqual(z.get_field("zombie_move_speed"), "run")
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_keep_run", z))
        z.set_field("has_legs", False)
        z.set_field("run_combatanim", "%sprint1")
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_keep_run", z))

    def test_killer_gets_500_points_scaled_like_any_kill(self) -> None:
        self.init()
        v = self.pack_leader()
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_award_kill", v, self.p1), 500)
        self.assertEqual((self.p1.get_field("score"), self.p1.get_field("score_total")), (1000, 1000))
        # Double Points (stock zombie_point_scalar 2) doubles it, as it does a stock kill.
        self.level.get_field("zombie_vars").set_item("zombie_point_scalar", 2)
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_award_kill", v, self.p1), 1000)
        self.assertEqual(self.p1.get_field("score"), 2000)
        # Only players earn it.
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_award_kill", v, stock_zombie()), 0)
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_award_kill", v, UNDEFINED), 0)

    def test_points_hooks_scale_the_kill(self) -> None:
        self.init()
        doubler = self.gsc.register_py_callback("doubler", lambda _self, player, ctx: ctx.set_field("multiplier", 1.5))
        self.gsc.call(HOOKS, "bz_register_hook", "points_modify", doubler, "core")
        # 500 x 1.5 = 750, as bz_points_modify scales a stock "death" award.
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_award_kill", self.pack_leader(), self.p1), 750)


class TestPackLeaderRoundHold(VariantCase):
    def setUp(self) -> None:
        super().setUp()
        self.init()

    def test_holds_the_round_while_the_hounds_finish(self) -> None:
        self.dog_round(10, 0)
        z, rec = self.spawn_pack_leader(10)
        self.assertEqual(self.level.get_field("zombie_total"), 1)
        # The last hound dies first: stock dog_death() needs zombie_total == 0, so no last_dog_down yet.
        z.set_field("health", 0)
        self.assertTrue(self.gsc.call(VARIANTS, "bz_variants_release_round_hold", rec, vec(32, 64, 0)))
        self.assertEqual(self.level.get_field("zombie_total"), 0)
        self.assertEqual(self.gsc.notifies, [(self.level, "last_dog_down")])
        self.assertEqual(self.level.get_field("last_dog_origin").to_list(), [32, 64, 0])
        # Released once only.
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_release_round_hold", rec, vec(0, 0, 0)))
        self.assertEqual(len(self.gsc.notifies), 1)

    def test_dying_before_the_last_hound_leaves_the_stock_ending_to_the_hounds(self) -> None:
        self.dog_round(10, 2)
        z, rec = self.spawn_pack_leader(10)
        hound = entity("dog", (100, 0, 0))
        hound.set_field("animname", "zombie_dog")
        self.world.ai.append(hound)
        z.set_field("health", 0)
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_release_round_hold", rec, vec(0, 0, 0)))
        self.assertEqual(self.level.get_field("zombie_total"), 2)
        self.assertEqual(self.gsc.notifies, [])

    def test_a_live_hound_still_blocks_last_dog_down(self) -> None:
        self.dog_round(10, 0)
        z, rec = self.spawn_pack_leader(10)
        hound = entity("dog", (100, 0, 0))
        hound.set_field("animname", "zombie_dog")
        self.world.ai.append(hound)
        z.set_field("health", 0)
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_release_round_hold", rec, vec(0, 0, 0)))
        self.assertEqual(self.level.get_field("zombie_total"), 0)
        self.assertEqual(self.gsc.notifies, [])

    def test_never_touches_a_later_round(self) -> None:
        self.dog_round(10, 0)
        z, rec = self.spawn_pack_leader(10)
        self.level.set_field("round_number", 11)
        self.level.get_field("flag").set_item("dog_round", False)
        self.level.set_field("zombie_total", 24)
        z.set_field("health", 0)
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_release_round_hold", rec, vec(0, 0, 0)))
        self.assertEqual(self.level.get_field("zombie_total"), 24)
        self.assertEqual(self.gsc.notifies, [])

    def test_death_pays_the_killer_and_logs_it(self) -> None:
        self.dog_round(10, 0)
        z, rec = self.spawn_pack_leader(10)
        z.set_field("health", 0)
        self.gsc.call(VARIANTS, "bz_variants_on_death", rec, self.p1)
        self.assertEqual(self.p1.get_field("score"), 1000)
        death = self.events("death")
        self.assertEqual(len(death), 1)
        self.assertEqual((death[0]["killer"], death[0]["points"], death[0]["last"], death[0]["round"]),
                         ("PlayerOne", "500", "1", "10"))
        self.assertEqual(self.level.get_field("bz_variants_live").to_list(), [])


class TestPackLeaderAntiStall(VariantCase):
    def setUp(self) -> None:
        super().setUp()
        self.init()
        self.near = entity("spawner_near", (1200, 0, 0))
        self.far = entity("spawner_far", (-3000, 0, 0))
        self.spawns = GscArray([self.far, self.near])
        self.p1.set_field("origin", vec(1000, 0, 0))

    def tick(self, rec, t_ms: int) -> bool:
        return self.gsc.call(VARIANTS, "bz_variants_stall_tick", rec, t_ms, GscArray(self.gsc.players), self.spawns)

    def test_twenty_seconds_without_progress_moves_it_to_the_spawn_nearest_the_players(self) -> None:
        self.dog_round(10, 0)
        z, rec = self.spawn_pack_leader(10, origin=(0, 0, 0))
        rec.set_field("anchor", vec(0, 0, 0))
        rec.set_field("progress_ms", 1000)
        self.assertFalse(self.tick(rec, 11000))
        self.assertFalse(self.tick(rec, 20999))
        self.assertTrue(self.tick(rec, 21000))
        self.assertEqual(z.get_field("origin").to_list(), [1200, 0, 0])
        unstuck = self.events("unstuck")
        self.assertEqual(len(unstuck), 1)
        self.assertEqual((unstuck[0]["from"], unstuck[0]["to"], unstuck[0]["round"], unstuck[0]["stall_ms"]),
                         ("0,0,0", "1200,0,0", "10", "20000"))
        # The clock restarts from the move.
        self.assertFalse(self.tick(rec, 40000))

    def test_moving_fighting_or_tearing_boards_is_progress(self) -> None:
        self.dog_round(10, 0)
        z, rec = self.spawn_pack_leader(10, origin=(0, 0, 0))
        rec.set_field("anchor", vec(0, 0, 0))
        rec.set_field("progress_ms", 1000)
        z.set_field("origin", vec(64, 0, 0))
        self.assertFalse(self.tick(rec, 30000))
        self.assertEqual(rec.get_field("progress_ms"), 30000)
        # Swinging at a player 100 units away (dog-round ai_meleeRange 100) is not a stall.
        z.set_field("origin", vec(900, 0, 0))
        self.tick(rec, 31000)
        self.assertFalse(self.tick(rec, 60000))
        self.assertEqual(rec.get_field("progress_ms"), 60000)
        # A board torn within 5 s is progress.
        self.p1.set_field("origin", vec(5000, 0, 0))
        z.set_field("lastchunk_destroy_time", 78000)
        self.assertFalse(self.tick(rec, 82000))
        self.assertEqual(rec.get_field("progress_ms"), 82000)
        self.assertEqual(self.events("unstuck"), [])

    def test_no_live_player_means_no_teleport(self) -> None:
        self.dog_round(10, 0)
        z, rec = self.spawn_pack_leader(10, origin=(0, 0, 0))
        rec.set_field("progress_ms", 1000)
        self.p1.set_field("health", 0)
        self.assertFalse(self.tick(rec, 60000))
        self.assertEqual(z.__dict__.get("teleports"), None)


class TestPackLeaderAntiStallSpots(VariantCase):
    def test_a_hunting_pack_leader_goes_to_an_inside_hound_spot_and_an_outside_one_to_a_window(self) -> None:
        self.init()
        window = entity("spawner", (0, 900, 0))
        hound = GscStruct()
        hound.set_field("origin", vec(100, 0, 0))
        rise = GscStruct()
        rise.set_field("origin", vec(200, 0, 0))
        self.level.set_field("enemy_spawns", GscArray([window]))
        self.level.set_field("enemy_dog_locations", GscArray([hound]))
        self.level.set_field("zombie_rise_spawners", GscArray([rise]))
        z = stock_zombie()
        z.set_field("ignoreall", True)  # stock zombie_spawn_init(): still outside the barriers
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_spawn_points", z).to_list(), [window])
        z.set_field("ignoreall", False)  # stock find_flesh(): past a window
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_spawn_points", z).to_list(), [hound, rise])
        # A map without inside spots falls back to its window spawners.
        self.level.set_field("enemy_dog_locations", UNDEFINED)
        self.level.set_field("zombie_rise_spawners", GscArray([]))
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_spawn_points", z).to_list(), [window])


class TestVariantModuleBudget(unittest.TestCase):
    def test_module_adds_no_cross_file_reference_and_no_assets(self) -> None:
        source = (MOD_ROOT / "maps" / "_bz_variants.gsc").read_text(encoding="latin1")
        code = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
        self.assertTrue(source.isascii())
        self.assertNotRegex(code, r"maps\\[A-Za-z0-9_]+::")
        self.assertNotRegex(code, r"(?i)\b(?:LoadFX|PlayFX|PlayFXOnTag|PrecacheModel|PrecacheItem|PrecacheShader|PlaySound\w*|SetModel)\s*\(")
        self.assertNotRegex(code, r"(?i)\b(?:GetDvar\w*|SetDvar)\s*\(")
        self.assertNotRegex(code, r"(?i)\bforeach\b")
        csv = (MOD_ROOT / "mod.csv").read_text(encoding="latin1")
        self.assertIn("rawfile,maps/_bz_variants.gsc", csv.splitlines())

    def test_dog_round_spawning_is_not_patched(self) -> None:
        build = (REPO_ROOT / "scripts" / "build_mod.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"dog_round_spawning\s*\(", build))


if __name__ == "__main__":
    unittest.main()
