"""#123: co-op guests animate actors by the server's %anim compile order.

The model in scripts/animtree_order.py reproduced all 11 two-instance Plutonium rig runs
of 2026-12-06: every run that kept stock's order showed animated Hellhounds on the guest,
and every run that moved them showed bind-pose dogs. These tests pin the model and the
build hooks that keep the mod inside it.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import animtree_order  # noqa: E402
import build_mod  # noqa: E402

# A miniature stock graph: the level script includes _utility (which reaches _load and the
# "vehicles" tree early), then names _zombiemode_dogs, whose animscript registers "dog".
STOCK = {
    "maps\\level": (
        "#include maps\\_utility;\n"
        "main()\n{\n\tmaps\\_zombiemode_dogs::init();\n}\n"
        '#using_animtree( "level_props" );\nprops() { a = %o_gate; }\n'
    ),
    "maps\\_utility": "#include maps\\_laststand;\nfoo() { maps\\_load::main(); }\n",
    "maps\\_laststand": "revive() { }\n",
    "maps\\_load": '#using_animtree( "generic_human" );\nmain() { a = %ai_run; b = %ai_walk; maps\\_vehicle::init(); }\n',
    "maps\\_vehicle": '#using_animtree( "vehicles" );\ninit() { a = %v_drive; }\n',
    "maps\\_zombiemode_dogs": "init() { animscripts\\dog_init::main(); }\n",
    "animscripts\\dog_init": '#using_animtree( "dog" );\nmain() { a = %dog_run; b = %dog_idle; }\n',
}


def resolver(files):
    return lambda key: files.get(key)


def order(files, dev=False):
    return animtree_order.anim_order("maps\\level", resolver(files), developer_script=dev)


class TestAnimOrderModel(unittest.TestCase):
    def test_stock_order(self) -> None:
        o = order(STOCK)
        self.assertEqual(o.trees, ["generic_human", "vehicles", "dog", "level_props"])
        self.assertEqual(
            [a for _, a in o.anims], ["ai_run", "ai_walk", "v_drive", "dog_run", "dog_idle", "o_gate"]
        )

    def test_early_mod_edge_pulls_dogs_ahead_and_fails(self) -> None:
        # v0.9.9: the patched _laststand (included before _load) called maps\_bz_hooks, whose
        # graph reaches _zombiemode_dogs, so the dog anims compiled first.
        mod = dict(STOCK)
        mod["maps\\_laststand"] = "revive() { if ( maps\\_bz_hooks::bz_enabled() ) {} }\n"
        mod["maps\\_bz_hooks"] = "bz_enabled() { maps\\_zombiemode_dogs::init(); }\n"
        problem = animtree_order.order_problem(order(STOCK), order(mod))
        self.assertIsNotNone(problem)
        self.assertIn("maps\\_laststand", problem)

    def test_pointer_hook_keeps_stock_order(self) -> None:
        mod = dict(STOCK)
        mod["maps\\_laststand"] = 'revive() { if ( IsDefined( level.bz_laststand_fn ) ) [[ level.bz_laststand_fn ]]( "x" ); }\n'
        self.assertIsNone(animtree_order.order_problem(order(STOCK), order(mod)))

    def test_mod_tree_must_register_after_every_stock_tree(self) -> None:
        early = dict(STOCK)
        early["maps\\level"] = STOCK["maps\\level"].replace(
            "main()\n{\n", "main()\n{\n\tmaps\\_bz_companion_anims::init();\n"
        )
        early["maps\\_bz_companion_anims"] = '#using_animtree( "bz_companion" );\ninit() { a = %pb_run; }\n'
        self.assertIn("animtree order differs", animtree_order.order_problem(order(STOCK), order(early)))

        late = dict(early)
        late["maps\\level"] = (
            STOCK["maps\\level"].replace("main()\n{\n", "main()\n{\n\tbz_late_compiled_init();\n")
            + "bz_late_compiled_init()\n{\n\tmaps\\_bz_companion_anims::init();\n}\n"
        )
        o = order(late)
        self.assertIsNone(animtree_order.order_problem(order(STOCK), o))
        self.assertEqual(o.trees[-1], "bz_companion")

    def test_dev_blocks_only_count_with_developer_script(self) -> None:
        mod = dict(STOCK)
        mod["maps\\_laststand"] = "revive() {\n/#\n\tmaps\\_zombiemode_dogs::init();\n#/\n}\n"
        self.assertIsNone(animtree_order.order_problem(order(STOCK), order(mod, dev=False)))
        self.assertIsNotNone(animtree_order.order_problem(order(STOCK, dev=True), order(mod, dev=True)))

    def test_comments_and_strings_are_not_references(self) -> None:
        mod = dict(STOCK)
        mod["maps\\_laststand"] = (
            "// maps\\_zombiemode_dogs::init();\n"
            'revive() { s = "maps\\_zombiemode_dogs::init"; /* maps\\_zombiemode_dogs::init(); */ }\n'
        )
        self.assertIsNone(animtree_order.order_problem(order(STOCK), order(mod)))


class TestBuildHooksKeepStockOrder(unittest.TestCase):
    def test_level_script_defines_late_init_last_and_calls_it(self) -> None:
        src = (
            "#include maps\\_utility;\r\nmain()\r\n{\r\n\tmaps\\_zombiemode::main(\"spawners\");\r\n}\r\n"
            '#using_animtree( "zombie_factory" );\r\nanims() { a = %o_gate; }\r\n'
        ).encode("latin1")
        out = build_mod.inject_map_hooks(src, "nazi_zombie_factory").decode("latin1")
        self.assertIn(build_mod.BZ_LATE_INIT_CALL, out)
        last_func = re.findall(r"(?m)^(\w+)\(\)\r?$", out)[-1]
        self.assertEqual(last_func, build_mod.BZ_LATE_INIT_FUNC)
        self.assertGreater(out.index("maps\\_bz_companion_anims::"), out.index('#using_animtree( "zombie_factory" );'))
        self.assertEqual(out.count("maps\\_bz_companion_anims::"), 1)

    def test_laststand_never_names_base_zombies_scripts(self) -> None:
        src = (
            "PlayerLastStand()\n{\n\tif( player_all_players_in_laststand() )\n\t{\n\t\treturn;\n\t}\n}\n"
            "revive_trigger_think()\n{\n\twhile ( 1 )\n\t{\n\t\tself.revivetrigger setHintString( \"\" );\n\t}\n}\n"
            "revive_do_revive( playerBeingRevived, reviverGun )\n{\n\treviveTime = 3;\n"
            "\tif ( !revived )\n\t{\n\t\tplayerBeingRevived stoprevive( self );\n\t}\n}\n"
            "revive_success( reviver )\n{\n\tself reviveplayer();\n\tself laststand_giveback_player_weapons();\n}\n"
        ).encode("latin1")
        out = build_mod.inject_laststand_hooks(src).decode("latin1")
        self.assertNotRegex(out, r"maps\\_(?:bz|gauntlet)_\w+::")
        for event in ("revive_time", "max_health", "try_solo_revive", "revive_completed", "revived"):
            self.assertIn(f'[[ level.bz_laststand_fn ]]( "{event}"', out)

    def test_bz_hooks_dispatches_every_laststand_event(self) -> None:
        hooks = (REPO_ROOT / "mod" / "maps" / "_bz_hooks.gsc").read_text(encoding="latin1")
        self.assertIn("level.bz_laststand_fn = ::bz_laststand_event;", hooks)
        for event in ("revive_time", "max_health", "try_solo_revive", "revive_completed", "revived"):
            self.assertIn(f'event == "{event}"', hooks)


@unittest.skipUnless(
    animtree_order.stock_zones_available(build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT),
    "stock WaW zones not installed",
)
class TestRepoScriptsAgainstInstalledStock(unittest.TestCase):
    """Staged-equivalent check on this host's real zones; the build runs the same audit."""

    def test_v099_laststand_edge_is_detected(self) -> None:
        ls = build_mod.extract_stock_script(
            "nazi_zombie_factory", "maps/_laststand.gsc", build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT
        ).decode("latin1")
        bad = ls.replace("init()\n", "init()\n", 1) + "\nzz() { maps\\_zombiemode_dogs::init(); }\n"
        problems = animtree_order.check_overlay(
            {"maps/_laststand.gsc": bad},
            build_mod.DEFAULT_STEAM_GAME,
            build_mod.DEFAULT_TOOLS_ROOT,
            maps=("nazi_zombie_factory",),
        )
        self.assertTrue(problems)


if __name__ == "__main__":
    unittest.main()
