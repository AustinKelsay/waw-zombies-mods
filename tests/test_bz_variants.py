"""Offline contracts for the Zombie Variant module and the Pack Leader (Base Zombies ADR-0013, #267-#269)."""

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
    """Spawners and AI the engine doubles hand back: StalingradSpawn, ForceTeleport, GetAiSpeciesArray,
    plus the FX, sound and playable-area calls of #269."""

    def __init__(self) -> None:
        self.ai: list[FakeEntity] = []
        self.next_spawn: FakeEntity | None = None
        self.spawned_from: list[FakeEntity] = []
        self.fx: list[tuple] = []  # ("playfx", fx, origin) / ("playfxontag", fx, ent, tag)
        self.sounds: list[tuple] = []
        self.inside = lambda origin: True  # playable_area test for a probe at origin (drop height)

    def functions(self, runtime, name, args, line):
        if name == "getaispeciesarray":
            return True, GscArray([z for z in self.ai if int(z.get_field("health")) > 0])
        if name == "playfx":
            self.fx.append(("playfx", args[0], tuple(args[1].to_list())))
            return True, UNDEFINED
        if name == "playfxontag":
            self.fx.append(("playfxontag", args[0], args[1], args[2]))
            return True, UNDEFINED
        if name == "playsoundatposition":
            self.sounds.append((args[0], tuple(args[1].to_list())))
            return True, UNDEFINED
        return False, UNDEFINED

    def methods(self, runtime, receiver, method, args, line):
        if method == "gettagangles":
            return True, vec(0, 90, 0)
        if method == "linkto":
            receiver.linked_to = (args[0], args[1])
            return True, UNDEFINED
        if method == "playloopsound":
            receiver.loop_sound = args[0]
            return True, UNDEFINED
        if method == "stoploopsound":
            receiver.loop_sound = None
            return True, UNDEFINED
        if method == "delete":
            receiver.deleted = True
            return True, UNDEFINED
        if method == "istouching":
            o = receiver.get_field("origin")
            return True, bool(self.inside((o[0], o[1], o[2])))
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
        for map_name in (DER_RIESE, SHI_NO_NUMA):
            with self.subTest(map=map_name):
                self.assertEqual(self.reason(True, 10, map_name), "")
                self.assertEqual(self.reason(True, 17, map_name), "")
                self.assertEqual(self.reason(True, 9, map_name), "round")
                self.assertEqual(self.reason(True, 6, map_name), "round")

    def test_hellhound_map_gate(self) -> None:
        # Nacht and Verruckt have no Hellhound Rounds, so no Pack Leader in any mode or round.
        for map_name in (NACHT, VERRUCKT):
            for round_num in (10, 12, 30):
                with self.subTest(map=map_name, round=round_num):
                    self.assertEqual(self.reason(True, round_num, map_name), "map")
        self.assertEqual(self.reason(True, 12, "nazi_zombie_unknown"), "map")
        self.assertEqual(self.reason(True, 12, UNDEFINED), "map")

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


class TestPackLeaderOnShiNoNuma(VariantCase):
    map_name = SHI_NO_NUMA

    def test_round_10_hellhound_round_starts_one_pack_leader(self) -> None:
        self.init()
        self.gsc.thread_intents.clear()
        self.assertTrue(self.gsc.call(VARIANTS, "bz_variants_on_hellhound_round", 12))
        self.assertEqual([(name, args) for _, name, args in self.gsc.thread_intents],
                         [("bz_variants_pack_leader_round", [12])])

    def test_classic_mode_never_starts_one(self) -> None:
        self.dvars.set("bz_enabled", "0")
        self.init()
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_on_hellhound_round", 12))
        self.assertEqual((self.gsc.emitted_events, self.gsc.thread_intents), ([], []))

    def test_spawns_from_an_open_zone_spawner(self) -> None:
        # Shi No Numa's zone manager keeps only the spawners of zones with a player in level.enemy_spawns
        # and marks the others locked_spawner.
        self.init()
        hut = entity("hut_window", (100, 0, 0))
        hut.set_field("locked_spawner", True)
        swamp = entity("swamp_spawner", (800, 0, 0))
        self.level.set_field("enemy_spawns", GscArray([hut, swamp]))
        self.dog_round(12, 8)
        self.world.next_spawn = stock_zombie((800, 0, 0))
        self.gsc.async_driver = lambda receiver, name, args: None
        ai = self.gsc.call(VARIANTS, "bz_variants_spawn", "pack_leader", 12)
        self.assertEqual(self.world.spawned_from, [swamp])
        self.assertEqual((ai.get_field("animname"), ai.get_field("health")), ("boss_zombie", 10104))  # 8 x 1,263
        self.assertEqual(self.level.get_field("zombie_total"), 9)

    def test_a_hunting_pack_leader_goes_to_an_open_area_hound_spawner(self) -> None:
        # Shi No Numa has no level.enemy_dog_locations: its hound spawners join level.enemy_dog_spawns as
        # each area opens (add_area_dog_spawners), and stock spawns its hounds there inside the swamp.
        self.init()
        window = entity("spawner", (0, 900, 0))
        hound = entity("zombie_spawner_dog_init", (100, 0, 0))
        rise = GscStruct()
        rise.set_field("origin", vec(200, 0, 0))
        self.level.set_field("enemy_spawns", GscArray([window]))
        self.level.set_field("enemy_dog_spawns", GscArray([hound]))
        self.level.set_field("zombie_rise_spawners", GscArray([rise]))
        z = stock_zombie()
        z.set_field("ignoreall", False)
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_spawn_points", z).to_list(), [hound, rise])
        z.set_field("ignoreall", True)
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_spawn_points", z).to_list(), [window])

    def test_der_riese_hound_spawner_entities_are_never_anti_stall_spots(self) -> None:
        # Der Riese's level.enemy_dog_spawns are the spawner entities; its hounds arrive at the
        # zone-managed level.enemy_dog_locations.
        self.init()
        spot = GscStruct()
        spot.set_field("origin", vec(100, 0, 0))
        self.level.set_field("enemy_dog_locations", GscArray([spot]))
        self.level.set_field("enemy_dog_spawns", GscArray([entity("zombie_spawner_dog_init", (9000, 0, 0))]))
        z = stock_zombie()
        z.set_field("ignoreall", False)
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_spawn_points", z).to_list(), [spot])


class TestPackLeaderStageEnd(VariantCase):
    """Zombie Gauntlet and Roguelite: no Pack Leader outlives its Stage (Stage Clear, team wipe, end_game)."""

    def setUp(self) -> None:
        super().setUp()
        self.dvars.set("gauntlet_enabled", "1")
        self.init()

    def test_init_watches_stage_clear_team_wipe_and_end_game(self) -> None:
        watched = [args for _, name, args in self.gsc.thread_intents if name == "bz_variants_watch_end"]
        self.assertEqual(watched, [["gauntlet_stage_clear"], ["gauntlet_run_wipe"], ["end_game"]])

    def test_stage_clear_removes_a_live_pack_leader_without_a_kill(self) -> None:
        self.dog_round(14, 0)
        z, rec = self.spawn_pack_leader(14)
        eye = entity("tag_origin", (400, 0, 60))
        rec.set_field("fx_ents", GscArray([eye]))
        self.gsc.notifies.clear()
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_remove_all", "gauntlet_stage_clear"), 1)
        self.assertTrue(getattr(z, "deleted", False))
        # Its tag FX anchors go with it (#269).
        self.assertTrue(getattr(eye, "deleted", False))
        self.assertEqual(rec.get_field("fx_ents").to_list(), [])
        self.assertIs(rec.get_field("released"), True)
        self.assertEqual(self.level.get_field("bz_variants_live").to_list(), [])
        self.assertEqual(self.events("removed"),
                         [{"id": "pack_leader", "event": "removed", "round": "14", "reason": "gauntlet_stage_clear"}])
        # No kill: no points, no last_dog_down (no Max Ammo), and its round hold is simply dropped with the round.
        self.assertEqual(self.p1.get_field("score"), 500)
        self.assertEqual(self.gsc.notifies, [])
        self.assertEqual(self.events("death"), [])
        # Its own watchers find it released and do nothing more.
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_release_round_hold", rec, vec(0, 0, 0)))
        self.assertEqual(len(self.events("removed")), 1)

    def test_a_dead_pack_leader_is_not_removed_again(self) -> None:
        self.dog_round(14, 0)
        z, rec = self.spawn_pack_leader(14)
        z.set_field("health", 0)
        self.gsc.call(VARIANTS, "bz_variants_on_death", rec, self.p1)
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_remove_all", "gauntlet_run_wipe"), 0)
        self.assertEqual(self.events("removed"), [])

    def test_no_pack_leader_after_the_stage_ends(self) -> None:
        self.gsc.call(VARIANTS, "bz_variants_remove_all", "gauntlet_run_wipe")
        self.gsc.thread_intents.clear()
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_on_hellhound_round", 15))
        self.assertEqual(self.events("skip"), [{"id": "pack_leader", "event": "skip", "round": "15", "reason": "closed"}])
        self.assertEqual(self.gsc.thread_intents, [])

    def test_a_spawn_already_under_way_is_undone(self) -> None:
        self.level.set_field("enemy_spawns", GscArray([entity("spawner", (0, 0, 0))]))
        self.dog_round(14, 8)
        zombie = stock_zombie()
        zombie.set_field("zombie_move_speed", UNDEFINED)
        self.world.next_spawn = zombie

        def stage_clears_during_stock_init(receiver, name, args):
            if name == "wait":
                self.level.set_field("bz_variants_closed", True)
                zombie.set_field("zombie_move_speed", "walk")

        self.gsc.async_driver = stage_clears_during_stock_init
        self.assertIs(self.gsc.call(VARIANTS, "bz_variants_spawn", "pack_leader", 14), UNDEFINED)
        self.assertTrue(getattr(zombie, "deleted", False))
        self.assertEqual(self.events("spawn_failed")[0]["reason"], "closed")
        self.assertEqual(self.events("spawn"), [])
        self.assertEqual(self.level.get_field("zombie_total"), 8)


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
        watchers = sorted(name for _, name, _ in self.gsc.thread_intents if name.startswith("bz_variants_") and name not in ("bz_variants_watch_hellhound_rounds", "bz_variants_watch_end"))
        self.assertEqual(watchers, [
            "bz_variants_fx_think",
            "bz_variants_hud_think",
            "bz_variants_spawn_lightning",
            "bz_variants_think",
            "bz_variants_watch_death",
            "bz_variants_watch_removed",
        ])
        self.assertIsNot(self.level.get_field("bz_variants_hud"), UNDEFINED)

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

    def test_timed_out_stock_actor_cannot_keep_the_hound_round_open(self) -> None:
        self.init()
        self.dog_round(10, 6)
        self.level.set_field("enemy_spawns", GscArray([entity("window", (0, 0, 0))]))
        self.world.next_spawn = stock_zombie()
        self.world.next_spawn.set_field("zombie_move_speed", UNDEFINED)
        self.gsc.async_driver = lambda *_: None
        self.assertIs(self.gsc.call(VARIANTS, "bz_variants_spawn", "pack_leader", 10), UNDEFINED)
        self.assertEqual(self.events("spawn_failed")[0]["reason"], "init_timeout")
        self.assertTrue(getattr(self.world.next_spawn, "deleted", False))
        self.assertEqual(self.level.get_field("zombie_total"), 6)
        self.assertEqual(self.events("spawn"), [])

    def test_delayed_pack_leader_cannot_take_a_later_round_slot(self) -> None:
        self.init()
        self.dog_round(10, 0)
        self.level.set_field("enemy_spawns", GscArray([entity("window", (0, 0, 0))]))
        self.world.next_spawn = stock_zombie()

        def next_wave(receiver, name, args):
            if name == "wait":
                self.level.set_field("round_number", 11)
                self.level.get_field("flag").set_item("dog_round", False)
                self.level.set_field("zombie_total", 32)

        self.gsc.async_driver = next_wave
        self.gsc.call(VARIANTS, "bz_variants_pack_leader_round", 10)
        self.assertEqual(self.world.spawned_from, [])
        self.assertEqual(self.level.get_field("zombie_total"), 32)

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

    def test_hits_like_a_regular_zombie(self) -> None:
        # Operator decision 2026-12-08: no extra damage, so a Pack Leader hit is a regular zombie hit.
        z, _ = self.spawn_pack_leader(10)
        self.p1.set_field("origin", vec(400, 87, 30))
        self.assertEqual(self.damage(z, 50), 50)
        # Each landed hit logs its 2D reach for the dog-round ai_meleeRange check.
        self.assertEqual(self.events("hit"), [{"id": "pack_leader", "event": "hit", "base": "50", "damage": "50", "dist": "87"}])
        self.assertEqual(self.damage(z, 61), 61)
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

    def test_downed_teammate_cannot_keep_a_stalled_pack_leader_in_place(self) -> None:
        self.dog_round(10, 0)
        z, rec = self.spawn_pack_leader(10, origin=(0, 0, 0))
        rec.set_field("progress_ms", 1000)
        guest = entity("Guest", (40, 0, 0), player=True)
        guest.set_field("sessionstate", "playing")
        guest.set_field("revivetrigger", entity("trigger", (40, 0, 0)))
        self.gsc.players.append(guest)
        self.assertTrue(self.tick(rec, 21000))
        self.assertEqual(z.get_field("origin").to_list(), [1200, 0, 0])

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
        self.assertNotRegex(code, r"(?i)\bPrecache\w*\s*\(")
        # #360, #362, #363: the only LoadFX are the Elite pulses' verified all-4-map stock paths (tests/test_bz_variants_elites.py).
        self.assertEqual(re.findall(r'(?i)\bLoadFX\(\s*"([^"]+)"\s*\)', code), ["env/electrical/fx_elec_short_oneshot", "misc/fx_zombie_bloodsplat", "misc/fx_exp_raygun_impact"])
        # #269 plays only effects the stock Hellhound scripts already loaded, through level._effect.
        fx_names = set(re.findall(r'bz_variants_stock_fx\(\s*"(\w+)"\s*\)', code))
        self.assertEqual(fx_names, {"lightning_dog_spawn", "dog_eye_glow", "dog_trail_fire"})
        # The Elite pulse, and the Volatile's burst: the same pulse effect five times over (#363).
        self.assertEqual(re.findall(r"(?i)\bPlayFx\w*\(\s*(\w+)", code), ["fx", "eye_fx", "trail_fx", "fx"] + ["fx"] * 5)
        self.assertEqual(re.findall(r"(?i)\bSetModel\(\s*([^)]*?)\s*\)", code), ['"tag_origin"'])
        # Stock Hellhound sound aliases, and the stock grenade explosion the mod already plays on all four maps
        # (the Multi-Crossbow and the PaP cluster) for the Volatile's burst (#363).
        sounds = re.findall(r'(?i)\b(?:playsoundatposition|PlayLoopSound)\(\s*"(\w+)"', code)
        self.assertEqual(sorted(sounds), ["bolt", "dog_trail_fire", "grenade_explode_default", "pre_spawn", "spawn"])
        self.assertEqual(re.findall(r'(?i)\bSetShader\(\s*"(\w+)"', code), ["white", "white", "white"])
        self.assertNotRegex(code, r"(?i)\b(?:GetDvar\w*|SetDvar)\s*\(")
        self.assertNotRegex(code, r"(?i)\bforeach\b")
        csv = (MOD_ROOT / "mod.csv").read_text(encoding="latin1")
        self.assertIn("rawfile,maps/_bz_variants.gsc", csv.splitlines())

    def test_dog_round_spawning_is_not_patched(self) -> None:
        # Shi No Numa's only change inside it is Der Riese's boss-free enemy count (#268,
        # tests/test_bz_variants_sumpf.py); the Hellhound Round integration stays on "dog_round_starting".
        build = (REPO_ROOT / "scripts" / "build_mod.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"dog_round_spawning\s*\(", build))


DOG_FX = {"lightning_dog_spawn": "fx:lightning", "dog_eye_glow": "fx:eyes", "dog_trail_fire": "fx:fire", "dog_trail_ash": "fx:ash"}


class ReadableCase(VariantCase):
    def setUp(self) -> None:
        super().setUp()
        self.gsc.async_driver = lambda receiver, name, args: None
        self.hud_quarter_events: list = []

    def stock_dog_fx(self) -> None:
        fx = GscArray()
        for k, v in DOG_FX.items():
            fx.set_item(k, v)
        self.level.set_field("_effect", fx)

    def pack_leader_with_tags(self, round_num: int = 10, origin=(400, 0, 0)):
        self.dog_round(round_num, 6)
        z, rec = self.spawn_pack_leader(round_num, origin)
        z.tag_origins = {"J_Eyeball_LE": vec(origin[0], origin[1], origin[2] + 64), "tag_origin": vec(*origin)}
        return z, rec


class TestPackLeaderFx(ReadableCase):
    def test_stock_hound_eye_glow_and_fire_trail_ride_its_tags(self) -> None:
        self.stock_dog_fx()
        z, rec = self.pack_leader_with_tags()
        self.assertTrue(self.gsc.call(VARIANTS, "bz_variants_fx_think", rec))
        eye, trail = rec.get_field("fx_ents").to_list()
        self.assertEqual((eye.get_field("model"), eye.linked_to), ("tag_origin", (z, "J_Eyeball_LE")))
        self.assertEqual((trail.get_field("model"), trail.linked_to), ("tag_origin", (z, "tag_origin")))
        self.assertEqual(eye.get_field("origin").to_list(), [400, 0, 64])
        self.assertEqual(self.world.fx, [("playfxontag", "fx:eyes", eye, "tag_origin"),
                                         ("playfxontag", "fx:fire", trail, "tag_origin")])
        self.assertEqual(trail.loop_sound, "dog_trail_fire")
        self.assertEqual(self.events("fx"), [{"id": "pack_leader", "event": "fx", "round": "10", "eye": "1", "trail": "1", "lightning": "1"}])

    def test_death_deletes_the_fx_anchors(self) -> None:
        self.stock_dog_fx()
        z, rec = self.pack_leader_with_tags()
        self.gsc.call(VARIANTS, "bz_variants_fx_think", rec)
        anchors = rec.get_field("fx_ents").to_list()
        z.set_field("health", 0)
        self.gsc.call(VARIANTS, "bz_variants_on_death", rec, self.p1)
        self.assertTrue(all(getattr(a, "deleted", False) for a in anchors))
        self.assertIsNone(anchors[1].loop_sound)
        self.assertEqual(rec.get_field("fx_ents").to_list(), [])

    def test_a_death_before_the_effects_start_leaves_nothing_behind(self) -> None:
        self.stock_dog_fx()
        z, rec = self.pack_leader_with_tags()
        before = len(self.gsc.spawned_entities)
        # The anchors go out, then it dies during the one-frame wait.
        self.gsc.async_driver = lambda receiver, name, args: z.set_field("health", 0)
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_fx_think", rec))
        self.assertEqual(self.world.fx, [])
        models = self.gsc.spawned_entities[before:]
        self.assertEqual(len(models), 2)
        self.assertTrue(all(getattr(e, "deleted", False) for e in models))

    def test_a_map_without_hound_fx_plays_none(self) -> None:
        _, rec = self.pack_leader_with_tags()
        before = len(self.gsc.spawned_entities)
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_fx_think", rec))
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_spawn_lightning", rec, vec(1, 2, 3)))
        self.assertEqual((self.world.fx, self.world.sounds, self.gsc.spawned_entities[before:]), ([], [], []))
        self.assertEqual(self.events("fx")[0]["eye"], "0")

    def test_arrives_with_the_stock_hound_spawn_lightning(self) -> None:
        self.stock_dog_fx()
        _, rec = self.pack_leader_with_tags()
        self.assertTrue(self.gsc.call(VARIANTS, "bz_variants_spawn_lightning", rec, vec(10, 20, 30)))
        self.assertEqual(self.world.fx, [("playfx", "fx:lightning", (10, 20, 30))])
        self.assertEqual([name for name, _ in self.world.sounds], ["pre_spawn", "bolt", "spawn"])


class TestPackLeaderHud(ReadableCase):
    def show(self, gauntlet: bool = False):
        self.dvars.set("gauntlet_enabled", "1" if gauntlet else "0")
        z, rec = self.pack_leader_with_tags()
        self.assertTrue(self.gsc.call(VARIANTS, "bz_variants_hud_show", rec))
        hud = self.level.get_field("bz_variants_hud")
        return z, rec, hud

    def test_callout_and_full_bar_in_the_top_right_lane_below_squad(self) -> None:
        _, _, hud = self.show()
        label, track, fill = (hud.get_field(k) for k in ("label", "track", "fill"))
        self.assertEqual(label.current_text, "PACK LEADER")
        self.assertTrue(label.current_text.isascii())
        for elem in (label, track, fill):
            self.assertEqual((elem.get_field("horzalign"), elem.get_field("vertalign")), ("right", "top"))
            self.assertTrue(elem.get_field("hidewheninmenu"))
        # SQUAD and its order line sit at lane y 100 and 114 (_bz_companions.gsc); the callout goes below.
        self.assertEqual((label.get_field("y"), track.get_field("y"), fill.get_field("y")), (132, 150, 150))
        self.assertEqual((track.get_field("alignx"), track.get_field("x")), ("right", -12))
        self.assertEqual((fill.get_field("alignx"), fill.get_field("x")), ("left", -132))
        self.assertEqual(track.shader_history, [("white", 120, 6)])
        self.assertEqual(fill.shader_history, [("white", 120, 6)])
        self.assertEqual(len(self.gsc.live_hud_elems), 3)
        self.assertEqual(self.events("hud"), [{"id": "pack_leader", "event": "hud", "state": "show", "round": "10", "y": "132"}])

    def test_gauntlet_moves_it_down_with_the_lanes_under_its_badge(self) -> None:
        _, _, hud = self.show(gauntlet=True)
        self.assertEqual((hud.get_field("label").get_field("y"), hud.get_field("fill").get_field("y")), (150, 168))

    def test_one_hud_at_a_time(self) -> None:
        _, rec, _ = self.show()
        z2 = stock_zombie((0, 0, 0))
        rec2 = self.gsc.call(VARIANTS, "bz_variants_apply", z2, self.pack_leader(), 10, 1)
        self.assertFalse(self.gsc.call(VARIANTS, "bz_variants_hud_show", rec2))
        self.assertEqual(len(self.gsc.live_hud_elems), 3)

    def test_fill_width(self) -> None:
        cases = [((8360, 8360), 120), ((9000, 8360), 120), ((4180, 8360), 60), ((4179, 8360), 59),
                 ((1, 8360), 1), ((0, 8360), 0), ((-5, 8360), 0), ((100, 0), 0)]
        for (health, full), want in cases:
            with self.subTest(health=health, full=full):
                self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_hud_fill_width", health, full, 120), want)

    def test_bar_follows_damage_and_logs_each_quarter(self) -> None:
        z, rec, hud = self.show()
        fill = hud.get_field("fill")
        for health in (8000, 6400, 6270, 4180, 2000, 50):
            self.gsc.call(VARIANTS, "bz_variants_hud_update", rec, health)
        self.assertEqual([w for _, w, _ in fill.shader_history], [120, 114, 91, 90, 60, 28, 1])
        # Logged once per quarter of the bar it falls into: 75%, 50%, 25%.
        bars = self.events("bar")
        self.assertEqual([(b["health"], b["width"]) for b in bars], [("6270", "90"), ("4180", "60"), ("2000", "28")])
        self.assertTrue(all(b["of"] == "120" for b in bars))

    def test_clear_reasons(self) -> None:
        cases = [
            ((True, False, 10, 10, True, False), ""),
            ((False, False, 10, 10, True, False), "death"),
            ((True, True, 10, 10, True, False), "death"),
            ((True, False, 10, 10, True, True), "end_game"),
            ((True, False, 10, 10, False, False), "round_end"),
            ((True, False, 11, 10, True, False), "round_end"),
        ]
        for args, want in cases:
            with self.subTest(args=args):
                self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_hud_clear_reason", *args), want)

    def test_death_clears_every_element(self) -> None:
        z, rec, _ = self.show()
        z.set_field("health", 0)
        self.gsc.call(VARIANTS, "bz_variants_on_death", rec, self.p1)
        self.assertEqual(self.gsc.live_hud_elems, [])
        self.assertIs(self.level.get_field("bz_variants_hud"), UNDEFINED)
        self.assertEqual(self.events("hud")[-1]["reason"], "death")
        # The think loop then finds the HUD gone and stops without touching a destroyed element.
        self.gsc.call(VARIANTS, "bz_variants_hud_think", rec)

    def test_round_end_clears_it(self) -> None:
        _, rec, _ = self.show()
        self.level.get_field("flag").set_item("dog_round", False)
        self.gsc.call(VARIANTS, "bz_variants_hud_think", rec)
        self.assertEqual(self.gsc.live_hud_elems, [])
        self.assertEqual(self.events("hud")[-1]["reason"], "round_end")

    def test_end_game_clears_it(self) -> None:
        _, rec, _ = self.show()
        self.level.set_field("intermission", True)
        self.gsc.call(VARIANTS, "bz_variants_hud_think", rec)
        self.assertEqual(self.gsc.live_hud_elems, [])
        self.assertEqual(self.events("hud")[-1]["reason"], "end_game")

    def test_think_follows_its_health_while_it_lives(self) -> None:
        z, rec, hud = self.show()
        ticks = []

        def tick(receiver, name, args):
            ticks.append(name)
            if len(ticks) == 1:
                z.set_field("health", 4180)
            else:
                z.set_field("health", 0)

        self.gsc.async_driver = tick
        self.gsc.call(VARIANTS, "bz_variants_hud_think", rec)
        self.assertEqual([w for _, w, _ in hud.get_field("fill").shader_history], [120, 60])
        self.assertEqual(self.gsc.live_hud_elems, [])

    def test_a_removed_pack_leader_clears_its_hud_and_fx(self) -> None:
        self.stock_dog_fx()
        z, rec, _ = self.show()
        self.gsc.call(VARIANTS, "bz_variants_fx_think", rec)
        anchors = rec.get_field("fx_ents").to_list()
        rec.set_field("ai", UNDEFINED)
        self.gsc.call(VARIANTS, "bz_variants_watch_removed", rec)
        self.assertEqual(self.gsc.live_hud_elems, [])
        self.assertEqual(self.events("hud")[-1]["reason"], "removed")
        self.assertTrue(all(a.deleted for a in anchors))
        self.assertEqual(self.events("reward"), [])

    def test_a_stage_clear_clears_its_hud_and_fx_with_the_reason(self) -> None:
        # #268: Zombie Gauntlet's Stage Clear (or a team wipe) removes a live Pack Leader with its HUD and FX.
        self.stock_dog_fx()
        z, rec, _ = self.show(gauntlet=True)
        self.gsc.call(VARIANTS, "bz_variants_fx_think", rec)
        anchors = rec.get_field("fx_ents").to_list()
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_remove_all", "gauntlet_stage_clear"), 1)
        self.assertEqual(self.gsc.live_hud_elems, [])
        self.assertEqual(self.events("hud")[-1]["reason"], "gauntlet_stage_clear")
        self.assertTrue(all(a.deleted for a in anchors) and z.deleted)
        self.assertEqual((self.events("reward"), self.events("death")), ([], []))


class TestPackLeaderReward(ReadableCase):
    def setUp(self) -> None:
        super().setUp()
        self.drops: list = []
        self.init()
        zv = self.level.get_field("zombie_vars")
        zv.set_item("zombie_powerup_drop_max_per_round", 4)
        self.level.set_field("powerup_drop_count", 4)  # the round's cap is already reached

        def force_drop(receiver, origin, name):
            drop = FakeEntity("powerup")
            drop.set_field("powerup_name", name)
            drop.set_field("origin", origin)
            self.drops.append((tuple(origin.to_list()), name))
            return drop

        self.level.set_field("bz_powerup_force_drop_fn", self.gsc.register_py_callback("force_drop", force_drop))
        self.area = entity("playable_area", (0, 0, 0))
        self.gsc.world_entities[("targetname", "playable_area")] = [self.area]
        # Inside the map: x below 1000. A window spawner sits outside at x 1100.
        self.world.inside = lambda o: o[0] < 1000

    def kill(self, origin):
        self.dog_round(10, 0)
        z, rec = self.spawn_pack_leader(10, origin)
        z.set_field("health", 0)
        self.spawned_before = len(self.gsc.spawned_entities)
        self.gsc.call(VARIANTS, "bz_variants_on_death", rec, self.p1)
        return self.events("reward")

    def test_guaranteed_bonus_points_at_the_death_spot_past_the_round_cap(self) -> None:
        reward = self.kill((400, 50, 8))
        self.assertEqual(self.drops, [((400, 50, 8), "bonus_points")])
        self.assertEqual(reward, [{"id": "pack_leader", "event": "reward", "round": "10", "powerup": "bonus_points",
                                   "dropped": "1", "moved": "0", "origin": "400,50,8", "death": "400,50,8"}])
        self.assertEqual(self.level.get_field("powerup_drop_count"), 4)
        forced = [e for e in self.gsc.emitted_events if e.startswith("BZ_EVENT|POWERUP_DROP|")]
        self.assertEqual(len(forced), 1)
        self.assertIn("forced=1", forced[0])
        # The probe that tested the spot is gone.
        probes = self.gsc.spawned_entities[self.spawned_before:]
        self.assertEqual([p.get_field("origin").to_list() for p in probes], [[400, 50, 48]])
        self.assertTrue(all(getattr(p, "deleted", False) for p in probes))

    def test_a_death_outside_a_window_moves_it_to_the_nearest_spot_inside(self) -> None:
        self.level.set_field("enemy_dog_locations", GscArray([entity("hound_far", (-2000, 0, 0)), entity("hound_near", (800, 0, 0))]))
        self.level.set_field("zombie_rise_spawners", GscArray([entity("rise_outside", (1050, 0, 0))]))
        self.p1.set_field("origin", vec(0, 0, 0))
        reward = self.kill((1100, 0, 0))
        self.assertEqual(self.drops, [((800, 0, 0), "bonus_points")])
        self.assertEqual((reward[0]["moved"], reward[0]["origin"], reward[0]["death"]), ("1", "800,0,0", "1100,0,0"))
        # Stock dog_round_aftermath reads last_dog_origin for Max Ammo. Its
        # powerup_drop deletes a drop outside every playable_area trigger.
        self.assertEqual(self.level.get_field("last_dog_origin").to_list(), [800, 0, 0])
        self.assertEqual(self.gsc.notifies.count((self.level, "last_dog_down")), 1)
        self.assertEqual(self.events("death")[0]["origin"], "1100,0,0")

    def test_deleted_last_leader_releases_max_ammo_inside_without_a_kill_reward(self) -> None:
        self.dog_round(10, 0)
        z, rec = self.spawn_pack_leader(10, (1100, 0, 0))
        self.world.ai.remove(z)
        rec.set_field("ai", UNDEFINED)
        self.gsc.call(VARIANTS, "bz_variants_watch_removed", rec)
        self.assertEqual(self.level.get_field("last_dog_origin").to_list(), [0, 0, 0])
        self.assertEqual(self.gsc.notifies.count((self.level, "last_dog_down")), 1)
        self.assertEqual(self.drops, [])
        self.assertEqual(self.p1.get_field("score"), 500)

    def test_a_live_player_is_the_last_resort_spot(self) -> None:
        self.p1.set_field("origin", vec(-300, 0, 0))
        reward = self.kill((1100, 0, 0))
        self.assertEqual(self.drops, [((-300, 0, 0), "bonus_points")])
        self.assertEqual(reward[0]["moved"], "1")

    def test_drop_fallback_prefers_the_standing_player_to_a_downed_guest(self) -> None:
        guest = entity("Guest", (900, 0, 0), player=True)
        guest.set_field("sessionstate", "playing")
        guest.set_field("revivetrigger", entity("trigger", (900, 0, 0)))
        self.gsc.players.append(guest)
        self.p1.set_field("origin", vec(-300, 0, 0))
        self.kill((1100, 0, 0))
        self.assertEqual(self.drops, [((-300, 0, 0), "bonus_points")])

    def test_shi_no_numa_uses_the_open_hound_spawner_inside_the_window(self) -> None:
        self.level.set_field("script", SHI_NO_NUMA)
        self.level.set_field("enemy_dog_spawns", GscArray([entity("swamp_hound", (900, 0, 0))]))
        self.kill((1100, 0, 0))
        self.assertEqual(self.drops, [((900, 0, 0), "bonus_points")])
        self.assertEqual(self.level.get_field("last_dog_origin").to_list(), [900, 0, 0])

    def test_with_nowhere_inside_it_still_drops_at_the_death_spot(self) -> None:
        self.world.inside = lambda o: False
        reward = self.kill((1100, 0, 0))
        self.assertEqual(self.drops, [((1100, 0, 0), "bonus_points")])
        self.assertEqual(reward[0]["moved"], "0")

    def test_a_map_without_playable_area_triggers_uses_the_death_spot(self) -> None:
        self.gsc.world_entities.clear()
        self.world.inside = lambda o: False
        self.kill((1100, 0, 0))
        self.assertEqual(self.drops, [((1100, 0, 0), "bonus_points")])

    def test_drops_even_when_it_was_not_the_last_enemy(self) -> None:
        self.dog_round(10, 3)
        z, rec = self.spawn_pack_leader(10, (10, 0, 0))
        z.set_field("health", 0)
        self.gsc.call(VARIANTS, "bz_variants_on_death", rec, self.p1)
        self.assertEqual(self.events("death")[0]["last"], "0")
        self.assertEqual(self.drops, [((10, 0, 0), "bonus_points")])
        self.assertIs(self.level.get_field("last_dog_origin"), UNDEFINED)

    def test_without_bonus_points_registered_it_logs_no_drop(self) -> None:
        self.level.set_field("bz_drop_bonus_points_fn", UNDEFINED)
        reward = self.kill((400, 0, 0))
        self.assertEqual(self.drops, [])
        self.assertEqual(reward[0]["dropped"], "0")


if __name__ == "__main__":
    unittest.main()
