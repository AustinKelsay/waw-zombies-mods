"""Offline TDD contract suite for P1-T5 (#16): four-Class roster
(Field Medic, Titan, Assassin, Broker).

Executes real WaW 1.7 `.gsc` scripts (`mod/maps/_bz_classes.gsc` composed with
`_bz_hooks.gsc`, `_bz_rules.gsc`, `_bz_state.gsc`, `_bz_stations.gsc`, `_bz_log.gsc`)
through the synchronous WaW simulator.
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

from tests.waw_sim.domains.classes import BzClassesRuntime, ClassFakeEntity
from tests.gsc_runtime import FakeDvarStore, GscArray, UNDEFINED, tokenize  # noqa: E402
from tests.test_bz_hooks_and_build import (  # noqa: E402
    BZ_HOOKS_MOD,
    _ast_contains_method_call,
)

BZ_CLASSES_MOD = "maps\\_bz_classes"
BZ_STATE_MOD = "maps\\_bz_state"
BZ_RULES_MOD = "maps\\_bz_rules"
BZ_STATIONS_MOD = "maps\\_bz_stations"
BZ_CLASSES_PATH = MOD_ROOT / "maps" / "_bz_classes.gsc"

ALL_CLASS_IDS = ("medic", "titan", "assassin", "broker")


class TestBzClassesLifecycleHudAndCompliance(unittest.TestCase):
    """Slice 1: Registration, Classic/gate isolation, persistence across down/spawn, swap teardown, HUD & WaW 1.7 compliance."""

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzClassesRuntime(MOD_ROOT, self.dvars)
        self.p1 = ClassFakeEntity("PlayerOne", ent_num=0, origin=(0, 0, 64))
        self.p2 = ClassFakeEntity("PlayerTwo", ent_num=1, origin=(120, 0, 64))
        self.p1.set_field("score", 100000)
        self.p2.set_field("score", 100000)
        self.p1.give_weapon("thompson", make_current=True)
        self.p1.give_weapon("stielhandgranate")
        self.p1.ammo_clip["stielhandgranate"] = 4
        self.p2.give_weapon("stg44", make_current=True)
        self.p2.give_weapon("stielhandgranate")
        self.p2.ammo_clip["stielhandgranate"] = 4
        self.gsc.players.extend([self.p1, self.p2])

    def _enable_classes(self) -> None:
        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_perks_enabled", "1")
        self.dvars.set("bz_classes_enabled", "1")
        self.dvars.set("bz_pap_enabled", "1")
        self.gsc.call(BZ_CLASSES_MOD, "bz_classes_register")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")

    def test_classic_mode_and_disabled_classes_gate_are_complete_noops(self) -> None:
        self.dvars.set("bz_enabled", "0")
        self.dvars.set("bz_classes_enabled", "1")
        self.gsc.call(BZ_CLASSES_MOD, "bz_classes_register")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")

        self.assertEqual(self.gsc.hud_elems, [])
        self.assertEqual(self.gsc.emitted_events, [])

        # Enable bz_enabled but keep bz_classes_enabled=0
        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_classes_enabled", "0")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        self.assertEqual(self.gsc.hud_elems, [])
        self.assertEqual(self.gsc.call(BZ_STATE_MOD, "bz_state_get_class", self.p1), "")
        self.assertEqual(self.p1.get_field("maxhealth"), 100)

    def test_register_is_idempotent_and_wires_all_class_hooks_under_classes_gate(self) -> None:
        self.gsc.call(BZ_CLASSES_MOD, "bz_classes_register")
        self.gsc.call(BZ_CLASSES_MOD, "bz_classes_register")  # second call must be a noop

        expected_hooks = (
            "init",
            "player_connect",
            "player_spawned",
            "player_downed",
            "end_game",
            "item_purchased",
            "actor_damage",
            "points_modify",
            "box_cost_modify",
        )
        hooks_table = self.gsc.level.get_field("bz_hooks")
        for hook_name in expected_hooks:
            entries = hooks_table[hook_name]
            self.assertIsNot(entries, UNDEFINED, f"Missing hook registration for {hook_name}")
            class_entries = [
                entries[i]
                for i in range(entries.size)
                if entries[i].get_field("gate") == "classes"
            ]
            self.assertEqual(len(class_entries), 1, f"Expected exactly 1 'classes' entry for {hook_name}")

    def test_class_purchase_swap_teardown_and_ascii_top_right_hud_without_leaks(self) -> None:
        self._enable_classes()
        # No HUD created before player owns a Class
        self.assertEqual(self.gsc.hud_elems, [])

        # Buy Titan (7,000 pts) via Class Altar menu response
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        )
        self.assertEqual(self.p1.get_field("score"), 93000)
        self.assertEqual(self.p1.get_field("maxhealth"), 200)
        self.assertAlmostEqual(self.p1.get_field("bz_aggro_weight"), 2.0)

        # Wave 4 (Sheet 11): Bottom-left Class Heraldic Shield icon (28x28u at x=12, y=-118) replaces static text spam
        self.assertEqual(len(self.gsc.hud_elems), 1)
        icon = self.gsc.hud_elems[0]
        self.assertIs(icon.owner, self.p1)
        self.assertEqual(icon.get_field("alignX"), "left")
        self.assertEqual(icon.get_field("horzAlign"), "left")
        self.assertEqual(icon.get_field("vertAlign"), "bottom")
        self.assertEqual(icon.get_field("x"), 12)
        self.assertEqual(icon.get_field("y"), -118)
        self.assertEqual(icon.shader, "bz_icon_class_titan")
        self.assertEqual(icon.shader_history[-1], ("bz_icon_class_titan", 28, 28))
        self.assertFalse(icon.destroyed)

        # Emitted CLASS_EQUIPPED telemetry
        self.assertIn(
            "BZ_EVENT|CLASS_EQUIPPED|player=PlayerOne;class=titan;previous=;swapped=0",
            self.gsc.emitted_events,
        )

        # Swap Titan -> Assassin: tears down Titan 2x HP & aggro, reuses same icon elem
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:assassin")
        )
        self.assertEqual(self.p1.get_field("score"), 86000)
        self.assertEqual(self.p1.get_field("maxhealth"), 100)
        self.assertAlmostEqual(self.p1.get_field("bz_aggro_weight"), 1.0)
        self.assertEqual(len(self.gsc.hud_elems), 1, "Class icon HUD elem must be reused on swap, not leaked")
        self.assertEqual(icon.shader, "bz_icon_class_assassin")

        self.assertIn(
            "BZ_EVENT|CLASS_EQUIPPED|player=PlayerOne;class=assassin;previous=titan;swapped=1",
            self.gsc.emitted_events,
        )

        # Swap Assassin -> Field Medic: updates Class Shield icon to bz_icon_class_medic
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:medic")
        )
        self.assertEqual(icon.shader, "bz_icon_class_medic")

        # Co-op p2 buys Broker -> p2 gets its own Class Shield icon, p1 unaffected
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p2, "bz_station_class", "buy_class:broker")
        )
        p2_icon = self.p2.get_field("bz_class_icon_hud")
        self.assertEqual(p2_icon.shader, "bz_icon_class_broker")

        # Disconnect p2 destroys ONLY p2's HUD
        self.gsc.call(BZ_CLASSES_MOD, "bz_class_on_disconnect", self.p2)
        self.assertTrue(p2_icon.destroyed)
        self.assertFalse(icon.destroyed)

        # end_game destroys remaining p1 HUD with zero leaks
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertTrue(all(elem.destroyed for elem in self.gsc.hud_elems))

    def test_class_persists_across_down_bleedout_and_spawn_and_recomputes_titan_hp(self) -> None:
        self._enable_classes()
        # Equip Titan + Juggernog I + Juggernog II -> 440 HP
        self.p1.give_perk("specialty_armorvest")
        self.gsc.call(BZ_HOOKS_MOD, "bz_set_base_max_health", self.p1, "juggernog_t2", 220)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        self.assertEqual(self.p1.get_field("maxhealth"), 440)

        # Simulate player down: perks cleared, Class MUST persist -> 200 HP
        self.p1.clear_perks()
        self.gsc.call(BZ_HOOKS_MOD, "bz_clear_base_max_health", self.p1, "juggernog_t2")
        self.gsc.call(BZ_STATE_MOD, "bz_state_on_player_downed", self.p1, 2)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_downed", self.p1)

        self.assertEqual(self.gsc.call(BZ_STATE_MOD, "bz_state_get_class", self.p1), "titan")
        self.assertEqual(self.p1.get_field("maxhealth"), 200)
        self.assertFalse(self.gsc.hud_elems[0].destroyed)

        # Simulate revive / respawn after bleedout: Class stays Titan and HP stays 200
        self.p1.set_field("maxhealth", 100)
        self.p1.set_field("health", 100)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", self.p1)
        self.assertEqual(self.gsc.call(BZ_STATE_MOD, "bz_state_get_class", self.p1), "titan")
        self.assertEqual(self.p1.get_field("maxhealth"), 200)

        # Re-buying Jugg I after revive composes cleanly back to 320 HP
        self.p1.give_perk("specialty_armorvest")
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_recompute_player_max_health", self.p1), 320)

    def test_stock_jugg_heal_clamp_keeps_titan_and_juggernog_ii_max_health(self) -> None:
        self._enable_classes()
        self.p1.give_perk("specialty_armorvest")
        self.gsc.call(BZ_HOOKS_MOD, "bz_set_base_max_health", self.p1, "bz_jugg_t2", 220)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        self.assertEqual(self.p1.get_field("maxhealth"), 440)

        # The compute alone never writes the player.
        self.p1.set_field("maxhealth", 77)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_compute_player_max_health", self.p1), 440)
        self.assertEqual(self.p1.get_field("maxhealth"), 77)

        # Stock Verruckt / Shi No Numa: health += 40 wrote maxhealth down to 160; the clamp puts 440 back
        # and caps the heal at the composed max rather than the stock 160.
        self.p1.set_field("health", 300)
        self.p1.set_field("maxhealth", 300)
        self.gsc.call(BZ_HOOKS_MOD, "bz_jugg_heal_clamp", self.p1)
        self.assertEqual((self.p1.get_field("health"), self.p1.get_field("maxhealth")), (300, 440))

        self.p1.set_field("health", 470)
        self.p1.set_field("maxhealth", 160)
        self.gsc.call(BZ_HOOKS_MOD, "bz_jugg_heal_clamp", self.p1)
        self.assertEqual((self.p1.get_field("health"), self.p1.get_field("maxhealth")), (440, 440))

        # Titan without Juggernog (cleared on down) is 200 and Juggernog I alone is 160.
        self.p1.clear_perks()
        self.gsc.call(BZ_HOOKS_MOD, "bz_clear_base_max_health", self.p1, "bz_jugg_t2")
        self.gsc.call(BZ_STATE_MOD, "bz_state_on_player_downed", self.p1, 2)
        self.p1.set_field("health", 100)
        self.p1.set_field("maxhealth", 100)
        self.gsc.call(BZ_HOOKS_MOD, "bz_jugg_heal_clamp", self.p1)
        self.assertEqual(self.p1.get_field("maxhealth"), 200)

    def test_titan_keeps_2x_max_health_through_a_co_op_revive(self) -> None:
        """Stock revive_success() notifies player_revived BEFORE reviveplayer(), which drops maxhealth to 100."""
        from scripts import build_mod
        from tests.gsc_runtime import _waw_to_str
        from tests.test_bz_hooks_and_build import BzGscParser

        self._enable_classes()
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        self.assertEqual(self.p1.get_field("maxhealth"), 200)

        stock = (
            "revive_success( reviver )\n{\n\tself notify( \"player_revived\", reviver );\n"
            "\tself reviveplayer();\n\tself laststand_giveback_player_weapons();\n}\n"
            "laststand_giveback_player_weapons() { return; }\n"
        )
        patched = build_mod.inject_laststand_hooks(
            ("revive_trigger_think()\n{\n\twhile ( 1 )\n\t{\n\t\tself.revivetrigger setHintString( \"\" );\n\t}\n}\n"
             "revive_do_revive( playerBeingRevived, reviverGun )\n{\n\treviveTime = 3;\n\trevived = false;\n"
             "\tif ( !revived )\n\t{\n\t\tplayerBeingRevived stoprevive( self );\n\t}\n\treturn revived;\n}\n"
             "PlayerLastStand()\n{\n\tif ( player_all_players_in_laststand() )\n\t{\n\t}\n}\n"
             + stock).encode("latin1")
        ).decode("latin1")
        self.gsc._modules["maps/_laststand"] = BzGscParser(
            tokenize(patched, filename="maps/_laststand"), filename="maps/_laststand"
        ).parse_module()

        order: list[str] = []
        engine = self.gsc._exec_method

        def exec_method(receiver, method, args, line):
            if method == "notify" and args and _waw_to_str(args[0]) == "player_revived":
                # The player_revived watcher thread runs the hook before reviveplayer().
                order.append("hook")
                self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_revived", receiver, args[1])
                return UNDEFINED
            if method == "reviveplayer":
                order.append("reviveplayer")
                receiver.set_field("health", 100)
                receiver.set_field("maxhealth", 100)  # WaW 1.7: a health write drops maxhealth
                return UNDEFINED
            return engine(receiver, method, args, line)

        self.gsc._exec_method = exec_method
        self.p1.set_field("health", 1)
        self.p1.set_field("maxhealth", 100)
        set_field = self.p1.set_field

        def waw_set_field(name, value):
            set_field(name, value)
            if name.lower() == "health":
                set_field("maxhealth", 100)  # WaW 1.7: every script health write drops maxhealth too

        self.p1.set_field = waw_set_field
        self.gsc.call_on(self.p1, "maps/_laststand", "revive_success", self.p2)
        self.assertEqual(order, ["hook", "reviveplayer"])
        self.assertEqual((self.p1.get_field("health"), self.p1.get_field("maxhealth")), (200, 200))

    def test_max_health_watchdog_puts_titan_2x_back_after_a_stray_health_write(self) -> None:
        """Playtest 3: a revived Titan died in two hits. Any unhooked health write drops maxhealth."""
        self._enable_classes()
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        self.assertEqual(self.p1.get_field("maxhealth"), 200)
        self.p1.set_field("sessionstate", "playing")

        # In sync: nothing to do.
        self.assertFalse(self.gsc.call(BZ_HOOKS_MOD, "bz_enforce_player_max_health", self.p1))

        # Downed (revive trigger up) or spectating: left alone.
        self.p1.set_field("health", 1)
        self.p1.set_field("maxhealth", 1)
        self.p1.set_field("revivetrigger", self.p2)
        self.assertFalse(self.gsc.call(BZ_HOOKS_MOD, "bz_enforce_player_max_health", self.p1))
        self.p1.set_field("revivetrigger", UNDEFINED)
        self.p1.set_field("sessionstate", "spectator")
        self.assertFalse(self.gsc.call(BZ_HOOKS_MOD, "bz_enforce_player_max_health", self.p1))

        # Up again after a write that dropped maxhealth to 100: 2x comes back.
        self.p1.set_field("sessionstate", "playing")
        self.p1.set_field("health", 100)
        self.p1.set_field("maxhealth", 100)
        self.assertTrue(self.gsc.call(BZ_HOOKS_MOD, "bz_enforce_player_max_health", self.p1))
        self.assertEqual((self.p1.get_field("health"), self.p1.get_field("maxhealth")), (200, 200))

        # #356: a pool the test agent pinned is left alone while maxhealth still equals the pin...
        self.p1.set_field("bzt_health_pinned", 100000)
        self.p1.set_field("health", 100000)
        self.p1.set_field("maxhealth", 100000)
        self.assertFalse(self.gsc.call(BZ_HOOKS_MOD, "bz_enforce_player_max_health", self.p1))
        self.assertEqual((self.p1.get_field("health"), self.p1.get_field("maxhealth")), (100000, 100000))
        # ...and enforced again once anything else rewrites maxhealth (an engine reset on revive).
        self.p1.set_field("health", 100)
        self.p1.set_field("maxhealth", 100)
        self.assertTrue(self.gsc.call(BZ_HOOKS_MOD, "bz_enforce_player_max_health", self.p1))
        self.assertEqual((self.p1.get_field("health"), self.p1.get_field("maxhealth")), (200, 200))

    def test_stock_jugg_heal_clamp_is_a_noop_in_classic_mode(self) -> None:
        self.dvars.set("bz_enabled", "0")
        self.p1.set_field("health", 160)
        self.p1.set_field("maxhealth", 160)
        self.gsc.call(BZ_HOOKS_MOD, "bz_jugg_heal_clamp", self.p1)
        self.assertEqual((self.p1.get_field("health"), self.p1.get_field("maxhealth")), (160, 160))

    def test_bz_classes_is_strictly_waw17_compliant(self) -> None:
        source = BZ_CLASSES_PATH.read_text(encoding="latin1")
        tokenize(source, filename=str(BZ_CLASSES_PATH))
        code_only = "\n".join(line.split("//", 1)[0] for line in source.splitlines())

        # Zero foreach, zero NotSolid, zero global jump_height dvar mutation
        self.assertIsNone(re.search(r"\bforeach\b", code_only), "Forbidden foreach in _bz_classes.gsc")
        self.assertIsNone(re.search(r"\bNotSolid\b", code_only, re.IGNORECASE), "Forbidden NotSolid() in _bz_classes.gsc")
        self.assertIsNone(re.search(r"jump_height", code_only, re.IGNORECASE), "Must never mutate global jump_height")

        # ASCII-only file contents (safe for WaW bitmap HUD & console.log telemetry)
        non_ascii = [ch for ch in source if ord(ch) > 126 or (ord(ch) < 32 and ch not in "\t\r\n")]
        self.assertEqual(non_ascii, [], f"Non-ASCII characters in _bz_classes.gsc: {non_ascii!r}")

        # Zero endon() inside any synchronous hook/entry function
        classes_mod = self.gsc.load_module(BZ_CLASSES_MOD)
        sync_funcs = (
            "bz_classes_register",
            "bz_classes_init",
            "bz_classes_on_player_connect",
            "bz_classes_on_player_spawned",
            "bz_classes_on_player_downed",
            "bz_classes_on_end_game",
            "bz_classes_on_item_purchased",
            "bz_classes_on_actor_damage",
            "bz_classes_on_points_modify",
            "bz_classes_on_box_cost_modify",
            "bz_class_apply",
            "bz_class_teardown",
            "bz_class_update_hud",
            "bz_class_destroy_hud",
            "bz_class_on_disconnect",
            "bz_medic_get_revive_time",
            "bz_medic_is_instant_revive",
            "bz_medic_ammo_regen_tick",
            "bz_titan_update_stance_state",
            "bz_titan_apply_aggro_bias",
            "bz_assassin_ghost_tick",
            "bz_assassin_restore_contents",
            "bz_broker_is_near_ally",
        )
        for fn_name in sync_funcs:
            self.assertIn(fn_name, classes_mod, f"Missing exported function {fn_name}() in _bz_classes.gsc")
            self.assertFalse(
                _ast_contains_method_call(classes_mod[fn_name].body, "endon"),
                f"Forbidden endon() inside synchronous function {fn_name}()",
            )


class TestFieldMedicAndTitanClasses(unittest.TestCase):
    """Slice 2: Field Medic (revive speed + ammo regen/ally trickle) & Titan (2x HP, 2x aggro, 2x crouch/prone dmg)."""

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzClassesRuntime(MOD_ROOT, self.dvars)
        self.p1 = ClassFakeEntity("PlayerOne", ent_num=0, origin=(0, 0, 64))
        self.p2 = ClassFakeEntity("PlayerTwo", ent_num=1, origin=(150, 0, 64))
        self.p3 = ClassFakeEntity("FarAlly", ent_num=2, origin=(400, 0, 64))
        for p in (self.p1, self.p2, self.p3):
            p.set_field("score", 50000)
            p.give_weapon("thompson", make_current=True)
            p.ammo_stock["thompson"] = 40
            p.give_weapon("stielhandgranate")
            p.ammo_clip["stielhandgranate"] = 4
        self.gsc.players.extend([self.p1, self.p2, self.p3])

        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_perks_enabled", "1")
        self.dvars.set("bz_classes_enabled", "1")
        self.dvars.set("bz_pap_enabled", "1")
        self.gsc.call(BZ_CLASSES_MOD, "bz_classes_register")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")

    def test_field_medic_revive_speed_with_and_without_quick_revive(self) -> None:
        # Baseline non-medic without QR = 3.0s, with QR = 1.5s
        self.assertAlmostEqual(
            self.gsc.call(BZ_CLASSES_MOD, "bz_medic_get_revive_time", self.p1, 3.0),
            3.0,
        )
        self.assertFalse(self.gsc.call(BZ_CLASSES_MOD, "bz_medic_is_instant_revive", self.p1))

        # Equip Field Medic without Quick Revive -> 2x faster (1.5s), not instant
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:medic")
        self.assertAlmostEqual(
            self.gsc.call(BZ_CLASSES_MOD, "bz_medic_get_revive_time", self.p1, 3.0),
            1.5,
        )
        self.assertFalse(self.gsc.call(BZ_CLASSES_MOD, "bz_medic_is_instant_revive", self.p1))

        # Acquire Quick Revive -> instant revive (0.05s engine floor + instant helper true)
        self.p1.give_perk("specialty_quickrevive")
        self.assertAlmostEqual(
            self.gsc.call(BZ_CLASSES_MOD, "bz_medic_get_revive_time", self.p1, 3.0),
            0.05,
        )
        self.assertTrue(self.gsc.call(BZ_CLASSES_MOD, "bz_medic_is_instant_revive", self.p1))

        # Swap away to Broker -> loses instant revive, returns to normal QR (1.5s)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:broker")
        self.assertAlmostEqual(
            self.gsc.call(BZ_CLASSES_MOD, "bz_medic_get_revive_time", self.p1, 3.0),
            1.5,
        )
        self.assertFalse(self.gsc.call(BZ_CLASSES_MOD, "bz_medic_is_instant_revive", self.p1))

    def test_field_medic_passive_reserve_ammo_regen_clamping_and_coop_ally_trickle(self) -> None:
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:medic")
        # Thompson clip=20, max_ammo=200. p1 at 190 -> clamps cleanly at 200 (+10).
        # p2 at 150u (within 280u aura) at 40 -> +25% of 20 = +5 -> 45.
        # p3 at 400u (outside 280u aura) at 40 -> untouched (40).
        self.p1.ammo_stock["thompson"] = 190
        self.p2.ammo_stock["thompson"] = 40
        self.p3.ammo_stock["thompson"] = 40

        summary = self.gsc.call(BZ_CLASSES_MOD, "bz_medic_ammo_regen_tick", self.p1)
        self.assertEqual(self.p1.ammo_stock["thompson"], 200)
        self.assertEqual(summary.get_field("self_added"), 10)
        self.assertEqual(self.p2.ammo_stock["thompson"], 45)
        self.assertEqual(summary.get_field("allies_helped"), 1)
        self.assertEqual(self.p3.ammo_stock["thompson"], 40)

        # Full magazine grant when well below max stock
        self.p1.ammo_stock["thompson"] = 40
        summary2 = self.gsc.call(BZ_CLASSES_MOD, "bz_medic_ammo_regen_tick", self.p1)
        self.assertEqual(self.p1.ammo_stock["thompson"], 60)
        self.assertEqual(summary2.get_field("self_added"), 20)

        # Verify Double Ammo Apex Perk raises clamp ceiling to 400
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "buy_apex:double_ammo")
        self.p1.ammo_stock["thompson"] = 390
        self.gsc.call(BZ_CLASSES_MOD, "bz_medic_ammo_regen_tick", self.p1)
        self.assertEqual(self.p1.ammo_stock["thompson"], 400)

        # Downed medic does not regen ammo
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_downed", self.p1)
        self.p1.ammo_stock["thompson"] = 40
        self.p2.ammo_stock["thompson"] = 40
        self.gsc.call(BZ_CLASSES_MOD, "bz_medic_ammo_regen_tick", self.p1)
        self.assertEqual(self.p1.ammo_stock["thompson"], 40)
        self.assertEqual(self.p2.ammo_stock["thompson"], 40)

        # Co-op revive clears bz_is_downed and restores Medic ammo regen immediately
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_revived", self.p1, self.p2)
        self.assertFalse(self.p1.get_field("bz_is_downed"))
        revived_summary = self.gsc.call(BZ_CLASSES_MOD, "bz_medic_ammo_regen_tick", self.p1)
        self.assertEqual(revived_summary.get_field("self_added"), 20)
        self.assertEqual(self.p1.ammo_stock["thompson"], 60)

    def test_medic_ammo_is_shared_only_between_active_survivors(self) -> None:
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:medic")
        self.p2.set_field("sessionstate", "spectator")
        tick = self.gsc.call(BZ_CLASSES_MOD, "bz_medic_ammo_regen_tick", self.p1)
        self.assertEqual(tick.get_field("allies_helped"), 0)
        self.assertEqual(self.p2.ammo_stock["thompson"], 40)

        self.p2.set_field("sessionstate", "playing")
        self.p1.set_field("is_zombie", True)
        self.gsc.call(BZ_CLASSES_MOD, "bz_medic_ammo_regen_tick", self.p1)
        self.assertEqual(self.p1.ammo_stock["thompson"], 60)
        self.assertEqual(self.p2.ammo_stock["thompson"], 40)
        self.p1.set_field("is_zombie", False)
        self.gsc.call(BZ_CLASSES_MOD, "bz_medic_ammo_regen_tick", self.p1)
        self.assertEqual(self.p2.ammo_stock["thompson"], 45)

    def test_titan_aggro_ignores_spectators_and_clears_only_its_own_target(self) -> None:
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        zombie = ClassFakeEntity("Zombie", ent_num=10, is_player=False, origin=(150, 0, 64))
        zombie.set_field("health", 500)
        self.gsc.zombies.append(zombie)
        self.p2.set_field("sessionstate", "spectator")  # spectator camera on the zombie
        self.assertEqual(self.gsc.call(BZ_CLASSES_MOD, "bz_titan_apply_aggro_bias", self.p1), 1)
        self.assertIs(zombie.get_field("favoriteenemy"), self.p1)
        self.p1.set_field("is_zombie", True)
        self.assertEqual(self.gsc.call(BZ_CLASSES_MOD, "bz_titan_apply_aggro_bias", self.p1), 0)
        self.assertIs(zombie.get_field("favoriteenemy"), UNDEFINED)
        self.assertIs(zombie.get_field("bz_aggro_biased_by"), UNDEFINED)

    def test_titan_teardown_preserves_stock_targets_and_forgets_retargeted_zombies(self) -> None:
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        stock = ClassFakeEntity("Stock", ent_num=10, is_player=False)
        stock.set_field("favoriteenemy", self.p1)
        redirected = ClassFakeEntity("Redirected", ent_num=11, is_player=False)
        redirected.set_field("bz_aggro_biased_by", self.p1)
        redirected.set_field("favoriteenemy", self.p2)
        self.gsc.zombies.extend([stock, redirected])
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:broker")
        self.assertIs(stock.get_field("favoriteenemy"), self.p1)
        self.assertIs(redirected.get_field("favoriteenemy"), self.p2)
        self.assertIs(redirected.get_field("bz_aggro_biased_by"), UNDEFINED)

    def test_titan_health_aggro_priority_and_stance_double_damage(self) -> None:
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        # 2x HP composition: 200 base / 320 Jugg I / 440 Jugg II
        self.assertEqual(self.p1.get_field("maxhealth"), 200)
        self.p1.give_perk("specialty_armorvest")
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_recompute_player_max_health", self.p1), 320)
        self.gsc.call(BZ_HOOKS_MOD, "bz_set_base_max_health", self.p1, "juggernog_t2", 220)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_recompute_player_max_health", self.p1), 440)

        # 2x Zombie Aggro Priority:
        # Titan at (0,0,64), p2 at (400,0,64), Zombie at (260,0,64):
        # dist to Titan = 260 -> weighted = 130; dist to p2 = 140 -> weighted = 140.
        # Titan wins aggro despite being physically farther!
        self.p2.set_origin(400, 0, 64)
        z_mid = ClassFakeEntity("ZombieMid", ent_num=10, is_player=False, origin=(260, 0, 64))
        z_mid.set_field("health", 500)
        # Zombie right next to p2 (390,0,64): dist to Titan=390 (weighted 195), dist to p2=10 (weighted 10) -> p2 wins
        z_p2 = ClassFakeEntity("ZombieNearP2", ent_num=11, is_player=False, origin=(390, 0, 64))
        z_p2.set_field("health", 500)
        self.gsc.zombies.extend([z_mid, z_p2])

        biased = self.gsc.call(BZ_CLASSES_MOD, "bz_titan_apply_aggro_bias", self.p1)
        self.assertEqual(biased, 1)
        self.assertIs(z_mid.get_field("favoriteenemy"), self.p1)
        self.assertIsNot(z_p2.get_field("favoriteenemy"), self.p1)

        # A single stance tick is enough. Movement (and ground state) does not gate the bonus.
        for stance, velocity, grounded, expected in (
            ("stand", (180, 0, 0), True, 100),
            ("stand", (0, 0, 0), True, 100),
            ("crouch", (0, 0, 0), True, 200),
            ("crouch", (120, 0, 0), True, 200),
            ("prone", (0, 0, 0), True, 200),
            ("prone", (50, 0, 0), True, 200),
            ("crouch", (0, 0, -40), False, 200),
            ("stand", (0, 0, 0), True, 100),
        ):
            with self.subTest(stance=stance, velocity=velocity):
                self.p1.stance = stance
                self.p1.set_velocity(*velocity)
                self.p1.on_ground = grounded
                active = self.gsc.call(BZ_CLASSES_MOD, "bz_titan_update_stance_state", self.p1)
                self.assertEqual(active, expected == 200)
                dmg = self.gsc.call(
                    BZ_HOOKS_MOD, "bz_actor_damage_dispatch", z_mid, self.p1, self.p1,
                    100, 0, "MOD_RIFLE_BULLET", "thompson",
                    UNDEFINED, UNDEFINED, "torso_upper", 0,
                )
                self.assertEqual(dmg, expected)
                self.assertEqual(
                    self.gsc.call(BZ_CLASSES_MOD, "bz_class_format_dynamic_status", self.p1),
                    "2X DMG" if active else "",
                )
                self.assertEqual(
                    self.gsc.call("maps\\_bz_elem_new", "bz_elem_new_get_titan_mult", self.p1),
                    expected / 100,
                )

        # Classic Mode: even if a stale Titan state is present, no damage modifier applies.
        self.p1.stance = "crouch"
        self.gsc.call(BZ_CLASSES_MOD, "bz_titan_update_stance_state", self.p1)
        self.dvars.set("bz_enabled", "0")
        self.assertFalse(self.gsc.call(BZ_CLASSES_MOD, "bz_titan_update_stance_state", self.p1))
        self.assertEqual(self.gsc.call("maps\\_bz_elem_new", "bz_elem_new_get_titan_mult", self.p1), 1.0)
        self.assertEqual(self.gsc.call(
            BZ_HOOKS_MOD, "bz_actor_damage_dispatch", z_mid, self.p1, self.p1,
            100, 0, "MOD_RIFLE_BULLET", "thompson",
            UNDEFINED, UNDEFINED, "torso_upper", 0,
        ), 100)
        self.dvars.set("bz_enabled", "1")

        # 5. Swapping off Titan clears favoriteenemy bias
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:broker")
        self.assertIs(z_mid.get_field("favoriteenemy"), UNDEFINED)


class TestBrokerClass(unittest.TestCase):
    """Slice 3: Broker (1.5x pts, 1.25x aura within 384u, 50% box). Playtest 4 retune, #265."""

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzClassesRuntime(MOD_ROOT, self.dvars)
        self.p1 = ClassFakeEntity("PlayerOne", ent_num=0, origin=(0, 0, 64))
        self.p2 = ClassFakeEntity("NearAlly", ent_num=1, origin=(200, 0, 64))
        self.p3 = ClassFakeEntity("FarAlly", ent_num=2, origin=(500, 0, 64))
        for p in (self.p1, self.p2, self.p3):
            p.set_field("score", 50000)
            p.give_weapon("thompson", make_current=True)
            p.give_weapon("stielhandgranate")
            p.ammo_clip["stielhandgranate"] = 4
        self.gsc.players.extend([self.p1, self.p2, self.p3])

        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_perks_enabled", "1")
        self.dvars.set("bz_classes_enabled", "1")
        self.dvars.set("bz_pap_enabled", "1")
        self.gsc.call(BZ_CLASSES_MOD, "bz_classes_register")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")

    def test_broker_aura_stops_while_spectating_and_returns_on_respawn(self) -> None:
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:broker")
        for session, zombie, award in (("spectator", False, 100), ("playing", True, 100), ("playing", False, 125)):
            with self.subTest(session=session, zombie=zombie):
                self.p1.set_field("sessionstate", session)
                self.p1.set_field("is_zombie", zombie)
                self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p2, 100, "kill"), award)

    def test_broker_personal_1_5x_team_aura_no_double_stack_and_box_discount(self) -> None:
        # Baseline: 1x points, 950 Mystery Box
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p1, 130, "kill"), 130)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_box_cost_modify", self.p1, 950), 950)

        # Equip Broker on p1
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:broker")

        # 1.5x personal points (130 -> 195, 10 -> 15) and 50% off Mystery Box (950 -> 475)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p1, 130, "kill"), 195)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p1, 10, "damage"), 15)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_box_cost_modify", self.p1, 950), 475)

        # Near Co-op ally p2 (200u <= 384u) gets 1.25x Team Points Aura (100 -> 125), pays full 950 box
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p2, 100, "kill"), 125)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_box_cost_modify", self.p2, 950), 950)
        # Fractional results truncate like every other multiplier (10 -> 12.5 -> 12)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p2, 10, "damage"), 12)

        # Far Co-op ally p3 (500u > 384u) gets 1.0x (100 -> 100)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p3, 100, "kill"), 100)

        # Aura edge: an ally exactly on the 384u ring still earns 1.25x; one unit past it earns 1.0x
        self.p3.set_origin(384, 0, 64)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p3, 100, "kill"), 125)
        self.p3.set_origin(385, 0, 64)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p3, 100, "kill"), 100)
        self.p3.set_origin(500, 0, 64)

        # Two Brokers standing right next to each other MUST NOT stack (strictly 1.5x, never 1.875x)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p2, "bz_station_class", "buy_class:broker")
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p1, 100, "kill"), 150)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p2, 100, "kill"), 150)

        # Downed Broker stops providing Team Points Aura to non-Broker allies
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p2, "bz_station_class", "buy_class:medic")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_downed", self.p1)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p2, 100, "kill"), 100)

        # Swapping p1 off Broker restores 1x personal points and 950 box cost
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", self.p1)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.p1, 130, "kill"), 130)
        self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_box_cost_modify", self.p1, 950), 950)


class TestAssassinClass(unittest.TestCase):
    """Assassin (ADR-0009): 5x headshot and safe SetContents(0)/restore Ghost Slip-Through with normal melee damage.
    No jump, slam, burst or fall immunity (the jump is the Lightweight II perk)."""

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzClassesRuntime(MOD_ROOT, self.dvars)
        self.p1 = ClassFakeEntity("PlayerOne", ent_num=0, origin=(0, 0, 64))
        self.p2 = ClassFakeEntity("PlayerTwo", ent_num=1, origin=(100, 0, 64))
        for p in (self.p1, self.p2):
            p.set_field("score", 50000)
            p.give_weapon("thompson", make_current=True)
            p.give_weapon("stielhandgranate")
            p.ammo_clip["stielhandgranate"] = 4
        self.gsc.players.extend([self.p1, self.p2])

        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_perks_enabled", "1")
        self.dvars.set("bz_classes_enabled", "1")
        self.dvars.set("bz_pap_enabled", "1")
        self.gsc.call(BZ_CLASSES_MOD, "bz_classes_register")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")

    def test_assassin_5x_headshot_and_safe_ghost_slip_through_contents_restore(self) -> None:
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:assassin")

        z_close = ClassFakeEntity("ZClose", ent_num=50, is_player=False, origin=(36, 0, 64))
        z_close.set_field("health", 1000)
        orig_contents = z_close.contents  # 16777216
        z_far = ClassFakeEntity("ZFar", ent_num=51, is_player=False, origin=(250, 0, 64))
        z_far.set_field("health", 1000)
        self.gsc.zombies.extend([z_close, z_far])

        # 1. 5x headshot/critical damage on head, helmet, neck; 1x on torso
        for loc in ("head", "helmet", "neck"):
            dmg = self.gsc.call(
                BZ_HOOKS_MOD,
                "bz_actor_damage_dispatch",
                z_close,
                self.p1,
                self.p1,
                100,
                0,
                "MOD_RIFLE_BULLET",
                "thompson",
                UNDEFINED,
                UNDEFINED,
                loc,
                0,
            )
            self.assertEqual(dmg, 500, f"Assassin should deal 5x on {loc}")

        dmg_body = self.gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_close,
            self.p1,
            self.p1,
            100,
            0,
            "MOD_RIFLE_BULLET",
            "thompson",
            UNDEFINED,
            UNDEFINED,
            "torso_upper",
            0,
        )
        self.assertEqual(dmg_body, 100)

        # 2. Ghost Slip-Through inactive while standing still
        orig_p1_contents = self.p1.contents
        orig_p2_contents = self.p2.contents
        self.p1.set_velocity(0, 0, 0)
        self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1)
        self.assertEqual(z_close.contents, orig_contents)
        self.assertEqual(self.p1.contents, orig_p1_contents)

        # 3. Moving near zombie applies player-side SetContents(0) on Assassin ONLY:
        #    zombies NEVER lose contents (so bullets ALWAYS hit zombies in Solo & Co-op!)
        self.p1.set_velocity(200, 0, 0)
        self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1)
        self.assertEqual(self.p1.contents, 0)
        self.assertEqual(z_close.contents, orig_contents)
        self.assertEqual(z_far.contents, orig_contents)

        # 4. Zombies STILL land full normal melee damage while ghosted
        melee_dmg = self.gsc.call_on(
            self.p1,
            BZ_HOOKS_MOD,
            "bz_player_damage_override",
            z_close,
            z_close,
            50,
            0,
            "MOD_MELEE",
            "none",
            UNDEFINED,
            UNDEFINED,
            "none",
            0,
            0,
        )
        self.assertEqual(melee_dmg, 50)

        # 5. Stopping restores player original contents cleanly (and never touched zombie contents)
        self.p1.set_velocity(0, 0, 0)
        self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1)
        self.assertEqual(self.p1.contents, orig_p1_contents)
        self.assertEqual(z_close.contents, orig_contents)

        # 6. Co-op isolation: two moving Assassins slip independently without ever making zombies bulletproof
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p2, "bz_station_class", "buy_class:assassin")
        self.p2.set_origin(50, 0, 64)
        self.p1.set_velocity(200, 0, 0)
        self.p2.set_velocity(-200, 0, 0)
        self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1)
        self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p2)
        self.assertEqual(self.p1.contents, 0)
        self.assertEqual(self.p2.contents, 0)
        self.assertEqual(z_close.contents, orig_contents)

        # p1 goes down -> p1 restores contents while p2 still moving nearby keeps slip-through
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_downed", self.p1)
        self.assertEqual(self.p1.contents, orig_p1_contents)
        self.assertEqual(self.p2.contents, 0)
        self.assertEqual(z_close.contents, orig_contents)

        # p2 swaps off Assassin -> p2 restores contents cleanly!
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p2, "bz_station_class", "buy_class:broker")
        self.assertEqual(self.p2.contents, orig_p2_contents)
        self.assertEqual(z_close.contents, orig_contents)

    def test_assassin_spectator_releases_slip_through_until_respawn(self) -> None:
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:assassin")
        self.p1.set_velocity(120, 0, 0)
        zombie = ClassFakeEntity("Zombie", ent_num=60, is_player=False, origin=(40, 0, 64))
        zombie.set_field("health", 500)
        self.gsc.zombies.append(zombie)
        contents = self.p1.contents
        for session, expected in (("playing", 0), ("spectator", contents), ("playing", 0)):
            self.p1.set_field("sessionstate", session)
            self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1)
            self.assertEqual(self.p1.contents, expected)

    def test_assassin_contact_radius_speed_gate_release_and_hellhound_protection(self) -> None:
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:assassin")
        self.p1.set_origin(0, 0, 64)
        orig_p1_contents = self.p1.contents

        z_contact = ClassFakeEntity("ZContact", ent_num=60, is_player=False, origin=(40, 0, 64))
        z_contact.set_field("health", 1000)
        z_mid_48 = ClassFakeEntity("ZMid48", ent_num=61, is_player=False, origin=(48, 0, 64))
        z_mid_48.set_field("health", 1000)
        z_mid_64 = ClassFakeEntity("ZMid64", ent_num=62, is_player=False, origin=(64, 0, 64))
        z_mid_64.set_field("health", 1000)
        z_mid_96 = ClassFakeEntity("ZMid96", ent_num=63, is_player=False, origin=(96, 0, 64))
        z_mid_96.set_field("health", 1000)

        dog_contact = ClassFakeEntity("DogContact", ent_num=64, is_player=False, origin=(24, 0, 64))
        dog_contact.set_field("species", "dog")
        dog_contact.set_field("animname", "zombie_dog")
        dog_contact.set_field("health", 600)

        orig_contents = z_contact.contents
        self.gsc.zombies.extend([z_contact, z_mid_48, z_mid_64, z_mid_96, dog_contact])

        # 1. Slow ADS strafe (35 u/s < 40 u/s) must NOT trigger ghosting even at contact range
        self.p1.set_velocity(35, 0, 0)
        self.assertEqual(self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1), 0)
        self.assertEqual(self.p1.contents, orig_p1_contents)
        self.assertEqual(z_contact.contents, orig_contents)
        self.assertEqual(dog_contact.contents, orig_contents)

        # 1b. Moving AWAY from zombie at >= 40 u/s must NOT acquire ghosting
        self.p1.set_velocity(-120, 0, 0)
        self.assertEqual(self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1), 0)
        self.assertEqual(self.p1.contents, orig_p1_contents)

        # 2. Moving TOWARD zombie (>= 40 u/s): tracks ONLY zombie <= 42u, sets player-side slip contents,
        #    while keeping ALL zombies & Hellhound 100% bullet-hittable!
        self.p1.set_velocity(120, 0, 0)
        self.assertEqual(self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1), 1)
        self.assertEqual(self.p1.contents, 0)
        self.assertEqual(z_contact.contents, orig_contents)
        self.assertEqual(z_mid_48.contents, orig_contents)
        self.assertEqual(z_mid_64.contents, orig_contents)
        self.assertEqual(z_mid_96.contents, orig_contents)
        self.assertEqual(dog_contact.contents, orig_contents)

        # Direct acquire call on a Hellhound is also rejected
        self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_acquire_ghost_on_zombie", self.p1, dog_contact)
        self.assertEqual(dog_contact.contents, orig_contents)

        # 2b. Reversing direction at 40u (still inside 42u contact radius, outside 16u overlap) restores immediately!
        self.p1.set_velocity(-200, 0, 0)
        self.assertEqual(self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1), 0)
        self.assertEqual(self.p1.contents, orig_p1_contents)

        # Re-acquire moving forward, then back out past 42u -> restores immediately!
        self.p1.set_velocity(200, 0, 0)
        self.assertEqual(self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1), 1)
        self.assertEqual(self.p1.contents, 0)

        # 3. Immediate release outside 42u contact radius
        self.p1.set_origin(-10, 0, 64)
        self.p1.set_velocity(-200, 0, 0)
        self.assertEqual(self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1), 0)
        self.assertEqual(self.p1.contents, orig_p1_contents)

        # 4. Spawning Hellhounds are skipped by Titan aggro
        dog_spawning = ClassFakeEntity("DogSpawning", ent_num=65, is_player=False, origin=(60, 0, 64))
        dog_spawning.set_field("species", "dog")
        dog_spawning.set_field("ignoreall", True)
        dog_spawning.set_field("magic_bullet_shield", True)
        dog_spawning.set_field("health", 600)
        self.gsc.zombies = [dog_spawning]

        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        self.assertEqual(self.gsc.call(BZ_CLASSES_MOD, "bz_titan_apply_aggro_bias", self.p1), 0)
        self.assertIs(dog_spawning.get_field("favoriteenemy"), UNDEFINED)

        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:assassin")
        self.assertEqual(self.gsc.call(BZ_CLASSES_MOD, "bz_assassin_ghost_tick", self.p1), 0)
        self.assertEqual(dog_spawning.damage_taken, [])

    def test_p2o_t7_medic_stowed_spill_and_titan_stance_phase2_scripted_damage(self) -> None:
        # 1. Field Medic spills 23s ammo regen into stowed primary when held weapon is full (or Boomerang)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:medic")
        self.p1.give_weapon("thompson", make_current=True)
        self.p1.give_weapon("stg44")
        self.p1.ammo_stock["thompson"] = 200  # full (max=200)
        self.p1.ammo_stock["stg44"] = 60  # below max (max=180)
        tick = self.gsc.call(BZ_CLASSES_MOD, "bz_medic_ammo_regen_tick", self.p1)
        self.assertGreater(tick.get_field("self_added"), 0)
        self.assertGreater(self.p1.ammo_stock["stg44"], 60)
        self.assertFalse(self.gsc.call(BZ_CLASSES_MOD, "bz_medic_is_primary_ammo_weapon", "bz_blade_boomerang"))
        self.assertFalse(self.gsc.call(BZ_CLASSES_MOD, "bz_medic_is_primary_ammo_weapon", "zombie_perk_bottle_jugg"))

        # 2. Titan crouch/prone 2x applies to scripted Phase 2 damage via bz_elem_new_apply_status_damage_mult
        self.dvars.set("bz_elements_enabled", "1")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        self.p1.stance = "crouch"
        self.gsc.call(BZ_CLASSES_MOD, "bz_titan_update_stance_state", self.p1)
        z_t = ClassFakeEntity("ZTitanP2", ent_num=66, is_player=False, origin=(120, 0, 64))
        z_t.set_field("health", 5000)
        boosted = self.gsc.call(
            "maps\\_bz_elem_new",
            "bz_elem_new_apply_status_damage_mult",
            z_t,
            1000,
            "MOD_EXPLOSIVE",
            "bz_multi_crossbow",
            self.p1,
            GscArray([120, 0, 64]),
        )
        self.assertEqual(boosted, 2000)


if __name__ == "__main__":
    unittest.main()
