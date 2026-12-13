"""Offline unit and contract tests for build_mod patching and Cycle 1 verification."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_mod  # noqa: E402
import smoke_verify  # noqa: E402
import verify_cycle1  # noqa: E402

SYNTHETIC_MAP_PROTOTYPE = (
    "main()\n"
    "{\n"
    "\tmaps\\_zombiemode::main();\n"
    "}\n"
).encode("latin1")

SYNTHETIC_MAP_FACTORY = (
    "main()\r\n"
    "{\r\n"
    "\tmaps\\_zombiemode::main(\"receiver_zone_spawners\");\r\n"
    "}\r\n"
).encode("latin1")

SYNTHETIC_ZOMBIEMODE = (
    "round_start()\n"
    "{\n"
    "\tlevel.round_number = 1;\n"
    "\tlevel thread round_think();\n"
    "}\n"
    "\n"
    "round_think()\n"
    "{\n"
    "\tfor( ;; )\n"
    "\t{\n"
    "\t\tlevel thread round_spawning();\n"
    "\t\tround_wait();\n"
    "\t\tlevel.round_number++;\n"
    "\t}\n"
    "}\n"
    "\n"
    "round_wait()\n"
    "{\n"
    "\twait( 1 );\n"
    "}\n"
    "\n"
    "end_game()\n"
    "{\n"
    "\tlevel waittill ( \"end_game\" );\n"
    "\tlevel.intermission = true;\n"
    "\tupdate_leaderboards();\n"
    "}\n"
).encode("latin1")


class TestBuildModPatching(unittest.TestCase):
    def test_inject_map_hooks_rewires_no_arg_and_arg_main_calls(self) -> None:
        patched_proto = build_mod.inject_map_hooks(
            SYNTHETIC_MAP_PROTOTYPE, "nazi_zombie_prototype"
        ).decode("latin1")
        self.assertIn("maps\\_gauntlet_bootstrap::pre_zombiemode_init();", patched_proto)
        self.assertIn("maps\\_zombiemode_gauntlet_prototype::main();", patched_proto)
        self.assertIn("level thread maps\\_gauntlet_bootstrap::post_zombiemode_init();", patched_proto)
        self.assertNotIn("maps\\_zombiemode::main(", patched_proto)

        patched_factory = build_mod.inject_map_hooks(
            SYNTHETIC_MAP_FACTORY, "nazi_zombie_factory"
        ).decode("latin1")
        self.assertIn(
            'maps\\_zombiemode_gauntlet_factory::main("receiver_zone_spawners");',
            patched_factory,
        )
        self.assertNotIn("maps\\_zombiemode::main(", patched_factory)

    def test_asylum_wire_sequence_only_moves_cosmetic_clients_in_gauntlet(self) -> None:
        wires = ("revive_on", "middle_door_open", "fast_reload_on", "doubletap_on", "jugger_on")
        for nl in ("\n", "\r\n"):
            block = nl.join(f'\tclientnotify("{wire}");' for wire in wires)
            switch = nl.join(("power()", "{", block, '\tlevel notify("switch_flipped");',
                               '\tflag_set("electric_switch_used");', "}"))
            src = SYNTHETIC_MAP_PROTOTYPE.replace(b"\n", nl.encode()) + switch.encode()
            for map_name in build_mod.STOCK_MAPS:
                patched = build_mod.inject_map_hooks(src, map_name).decode("latin1")
                if map_name != "nazi_zombie_asylum":
                    self.assertIn(switch, patched)
                    self.assertNotIn("bz_asylum_wire_surge", patched)
                    continue
                body, surge = patched.split("bz_asylum_wire_surge()" + nl + "{")
                self.assertIn('if ( GetDvarInt( "gauntlet_enabled" ) == 1 )', body)
                self.assertIn('level thread bz_asylum_wire_surge();', body)
                # Keep all five calls and their order on Classic and Enhanced.
                self.assertIn(block.replace("\t", "\t\t"), body)
                self.assertEqual(body.count('level notify("switch_flipped");'), 1)
                self.assertEqual(body.count('flag_set("electric_switch_used");'), 1)
                surge = surge.split(nl + "}")[0]
                self.assertIn('level endon( "end_game" );', surge)
                self.assertNotIn("flag_", surge)
                self.assertNotIn("level notify", surge)
                self.assertLess(surge.index("middle_door_open"), surge.index("revive_on"))
                self.assertEqual(surge.count("wait "), 5)
                for wire in wires:
                    self.assertEqual(surge.count('"' + wire + '"'), 1)
                    self.assertEqual(body.count('"' + wire + '"'), 1)

    def test_asylum_wire_sequence_rejects_a_changed_stock_switch(self) -> None:
        with self.assertRaisesRegex(ValueError, "wire"):
            build_mod.inject_map_hooks(SYNTHETIC_MAP_PROTOTYPE + b'\tclientnotify("revive_on");\n',
                                       "nazi_zombie_asylum")

    def test_inject_zombiemode_hooks_gates_all_seams(self) -> None:
        patched = build_mod.inject_zombiemode_hooks(
            SYNTHETIC_ZOMBIEMODE, "nazi_zombie_factory"
        ).decode("latin1")

        # All 4 hooks present and strictly gated behind is_gauntlet_enabled()
        self.assertEqual(patched.count("maps\\_gauntlet_mode::is_gauntlet_enabled()"), 4)
        self.assertEqual(patched.count("maps\\_gauntlet_mode::on_stage_init();"), 1)
        self.assertEqual(
            patched.count("level thread maps\\_gauntlet_mode::on_round_started( level.round_number );"),
            1,
        )
        self.assertEqual(
            patched.count("if ( maps\\_gauntlet_mode::on_round_completed( level.round_number ) )"),
            1,
        )
        self.assertEqual(patched.count("if ( maps\\_gauntlet_mode::on_end_game() )"), 1)

        # Verify ordering: on_stage_init BEFORE round_think, on_round_started BEFORE round_wait,
        # on_round_completed AFTER round_wait and BEFORE level.round_number++
        self.assertLess(
            patched.index("on_stage_init()"),
            patched.index("level thread round_think();"),
        )
        self.assertLess(
            patched.index("on_round_started("),
            patched.index("round_wait();"),
        )
        self.assertLess(
            patched.index("round_wait();"),
            patched.index("on_round_completed("),
        )
        self.assertLess(
            patched.index("on_round_completed("),
            patched.index("level.round_number++;"),
        )
        self.assertLess(
            patched.index("level.intermission = true;"),
            patched.index("on_end_game()"),
        )

    def test_stock_jugg_heal_loop_clamp_defers_to_base_zombies_max_health(self) -> None:
        loop = (
            "check_for_jugg_perk()\n"
            "{\n"
            "\twhile(true)\n"
            "\t{\n"
            "\t\tplayers = getplayers();\n"
            "\t\tfor(i = 0; i < players.size; i++)\n"
            "\t\t{\n"
            "\t\t\tif(players[i] hasperk(\"specialty_armorvest\"))\n"
            "\t\t\t{\n"
            "\t\t\t\tplayers[i].health += 40;\n"
            "\t\t\t\tif(players[i].health > 160)\n"
            "\t\t\t\t{\n"
            "\t\t\t\t\tplayers[i].health = 160;\n"
            "\t\t\t\t}\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t\twait(0.5);\n"
            "\t}\n"
            "}\n"
        )
        stock = (SYNTHETIC_ZOMBIEMODE.decode("latin1") + "\n" + loop).encode("latin1")
        patched = build_mod.inject_zombiemode_hooks(stock, "nazi_zombie_asylum").decode("latin1")
        self.assertEqual(patched.count("bz_jugg_heal_clamp( players[i] );"), 1)
        # The stock clamp survives as the else branch, so Classic Mode runs the exact stock text.
        self.assertRegex(
            patched,
            r"if \( maps\\_bz_hooks::bz_enabled\(\) \)\n\t+\{\n\t+maps\\_bz_hooks::bz_jugg_heal_clamp\( players\[i\] \);"
            r"\n\t+\}\n\t+else\n\t+if\(players\[i\]\.health > 160\)\n\t+\{\n\t+players\[i\]\.health = 160;",
        )
        # A map without the loop is untouched, and a loop whose clamp is gone is refused.
        plain = build_mod.inject_zombiemode_hooks(SYNTHETIC_ZOMBIEMODE, "nazi_zombie_factory").decode("latin1")
        self.assertNotIn("bz_jugg_heal_clamp", plain)
        broken = (SYNTHETIC_ZOMBIEMODE.decode("latin1") + "\ncheck_for_jugg_perk()\n{\n\twait(0.5);\n}\n").encode("latin1")
        with self.assertRaises(ValueError):
            build_mod.inject_zombiemode_hooks(broken, "nazi_zombie_sumpf")

    def test_inject_zombiemode_hooks_rejects_malformed_script(self) -> None:
        with self.assertRaises(ValueError):
            build_mod.inject_zombiemode_hooks(b"main() {}\n", "nazi_zombie_prototype")

    def test_real_stock_zombiemode_scripts_patch_cleanly_and_preserve_fov(self) -> None:
        if not build_mod.DEFAULT_STEAM_GAME.is_dir():
            self.skipTest("Stock WaW game files not installed on this host")

        for map_name in build_mod.STOCK_MAPS:
            zm_bytes = build_mod.extract_stock_zombiemode(
                map_name, build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT
            )
            patched = build_mod.inject_zombiemode_hooks(zm_bytes, map_name).decode("latin1")
            self.assertEqual(patched.count("maps\\_gauntlet_mode::is_gauntlet_enabled()"), 4)
            self.assertIn("maps\\_gauntlet_mode::on_stage_init();", patched)
            self.assertIn("maps\\_gauntlet_mode::on_round_completed( level.round_number )", patched)
            self.assertIn("maps\\_gauntlet_mode::on_end_game()", patched)
            # Verruckt and Shi No Numa ship the hard 160 Juggernog heal clamp; Nacht and Der Riese do not.
            self.assertEqual(
                patched.count("bz_jugg_heal_clamp( players[i] );"),
                1 if map_name in ("nazi_zombie_asylum", "nazi_zombie_sumpf") else 0,
                map_name,
            )
            if map_name in ("nazi_zombie_sumpf", "nazi_zombie_factory"):
                self.assertIn("waw_solo_fov()", patched)
                dogs_bytes = build_mod.extract_stock_script(
                    map_name,
                    "maps/_zombiemode_dogs.gsc",
                    build_mod.DEFAULT_STEAM_GAME,
                    build_mod.DEFAULT_TOOLS_ROOT,
                )
                dogs_patched = build_mod.inject_zombiemode_dogs_hooks(dogs_bytes).decode("latin1")
                self.assertIn(".bz_spawning_dog = true;", dogs_patched)
                self.assertIn(".bz_spawning_dog = false;", dogs_patched)

    def test_no_foreach_in_tracked_gauntlet_gsc_files(self) -> None:
        gsc_files = sorted((REPO_ROOT / "mod" / "maps").glob("_gauntlet_*.gsc"))
        self.assertGreaterEqual(len(gsc_files), 5)
        foreach_re = re.compile(r"\bforeach\b")
        for gsc_path in gsc_files:
            content = gsc_path.read_text(encoding="latin1")
            # Strip // single-line comments before scanning
            code_only = "\n".join(line.split("//", 1)[0] for line in content.splitlines())
            self.assertIsNone(
                foreach_re.search(code_only),
                f"Forbidden WaW 1.7 keyword 'foreach' found in {gsc_path.name}",
            )


class TestCycle1LogAnalyzer(unittest.TestCase):
    def _build_valid_cycle1_log(self, span: int = 1) -> str:
        seq = verify_cycle1.expected_cycle1_sequence(span)
        lines = ["Loading fastfile 'mod'"]
        prev_saved = 0
        for idx, (c, s, m, sr, tr) in enumerate(seq):
            lines.append(
                f"dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|cycle={c};stage={s};map={m};start_round={sr};target_round={tr};run_id=run_100"
            )
            floor_pts = min(2000, max(500, sr * 100))
            applied = 500 if idx == 0 else max(prev_saved, floor_pts)
            carried = "none" if idx == 0 else str(prev_saved)
            lines.append(
                f"dvar set gauntlet_event GAUNTLET_EVENT|POINTS_APPLIED|player=n_player;points={applied};start_round={sr};map={m};carried={carried};floor={floor_pts}"
            )
            if sr > 1:
                lines.append(
                    f"dvar set gauntlet_event GAUNTLET_EVENT|PREP_PHASE_START|cycle={c};stage={s};map={m};duration=1"
                )
                lines.append(
                    f"dvar set gauntlet_event GAUNTLET_EVENT|PREP_PHASE_END|cycle={c};stage={s};map={m};duration=1"
                )
            if idx < 4:
                prev_saved = applied + 620
                nc, ns, nm, _, _ = seq[idx + 1]
                lines.append(
                    f"dvar set gauntlet_event GAUNTLET_EVENT|POINTS_SAVED|player=n_player;points={prev_saved};map={m}"
                )
                lines.append(
                    f"dvar set gauntlet_event GAUNTLET_EVENT|STAGE_CLEAR|cycle={c};stage={s};map={m};completed_round={tr};next_cycle={nc};next_stage={ns};next_map={nm}"
                )
                lines.append(
                    f"dvar set gauntlet_event GAUNTLET_EVENT|STAGE_TRANSITION|mode=solo;next_map={nm};next_cycle={nc};next_stage={ns}"
                )
        return "\n".join(lines) + "\n"

    def test_valid_cycle1_log_passes(self) -> None:
        for span in (1, 2):
            with self.subTest(span=span):
                log = self._build_valid_cycle1_log(span=span)
                events, errors = verify_cycle1.analyze_cycle1_log(log, expected_stage_span=span)
                self.assertEqual(errors, [])
                self.assertTrue(verify_cycle1.is_cycle1_complete(events, expected_stage_span=span))

    def test_missing_prep_phase_on_stage2_fails(self) -> None:
        log = self._build_valid_cycle1_log().replace(
            "dvar set gauntlet_event GAUNTLET_EVENT|PREP_PHASE_START|cycle=1;stage=2;map=nazi_zombie_sumpf;duration=1\n",
            "",
        )
        _, errors = verify_cycle1.analyze_cycle1_log(log, expected_stage_span=1)
        self.assertTrue(any("Prep Phase" in err for err in errors), errors)

    def test_broken_points_carryover_fails(self) -> None:
        log = self._build_valid_cycle1_log().replace(
            "POINTS_APPLIED|player=n_player;points=1740;start_round=3;map=nazi_zombie_asylum",
            "POINTS_APPLIED|player=n_player;points=1500;start_round=3;map=nazi_zombie_asylum",
        )
        _, errors = verify_cycle1.analyze_cycle1_log(log, expected_stage_span=1)
        self.assertTrue(any("Points carryover mismatch" in err for err in errors))

    def test_lost_carryover_masked_by_floor_fails(self) -> None:
        # span=2 -> Stage 2 starts at R3 (floor=500 < saved=1120), so applied=1120 passes the
        # balance check while carried=none proves carryover was lost.
        log = self._build_valid_cycle1_log(span=2).replace(";carried=1120;", ";carried=none;")
        _, errors = verify_cycle1.analyze_cycle1_log(log, expected_stage_span=2)
        self.assertTrue(any("carried mismatch" in err for err in errors), errors)

        blank_player = self._build_valid_cycle1_log(span=1).replace("player=n_player;", "player=;")
        _, errors2 = verify_cycle1.analyze_cycle1_log(blank_player, expected_stage_span=1)
        self.assertTrue(any("player mismatch" in err for err in errors2), errors2)

    def test_fatal_script_error_fails(self) -> None:
        log = self._build_valid_cycle1_log() + "******* script runtime error *******\n"
        _, errors = verify_cycle1.analyze_cycle1_log(log, expected_stage_span=1)
        self.assertTrue(any("Script runtime error" in err for err in errors))


if __name__ == "__main__":
    unittest.main()


class TestVerifierDeployTargets(unittest.TestCase):
    """Verifiers launch from the playtest prefix and never overwrite the Steam playtest copy unasked."""

    VERIFIERS = (
        "smoke_verify", "verify_base_zombies_p1", "verify_base_zombies_p2", "verify_base_zombies_p3",
        "verify_coop", "verify_cycle1", "verify_cycle2", "verify_hud_menus", "verify_perks", "verify_wipe",
    )

    def test_targets_are_playtest_only_unless_deploy_steam(self) -> None:
        import build_mod

        playtest, steam = Path("/pt"), Path("/steam")
        self.assertEqual(build_mod.verifier_deploy_targets(playtest, steam, False), [playtest])
        self.assertEqual(build_mod.verifier_deploy_targets(playtest, steam, True), [steam, playtest])

    def test_playtest_path_aliasing_steam_is_refused_without_opt_in(self) -> None:
        import tempfile

        import build_mod

        with tempfile.TemporaryDirectory() as tmp:
            steam = Path(tmp) / "steam"
            steam.mkdir()
            alias = Path(tmp) / "playtest"
            alias.symlink_to(steam)
            with self.assertRaisesRegex(ValueError, "resolves to the Steam one"):
                build_mod.verifier_deploy_targets(alias, steam, False)
            self.assertEqual(build_mod.verifier_deploy_targets(alias, steam, True), [steam, alias])

            # Distinct AppData folders whose mods/waw_gauntlet is a symlink to Steam's.
            (steam / "mods" / build_mod.MOD_NAME).mkdir(parents=True)
            playtest = Path(tmp) / "pt_appdata"
            (playtest / "mods").mkdir(parents=True)
            (playtest / "mods" / build_mod.MOD_NAME).symlink_to(steam / "mods" / build_mod.MOD_NAME)
            with self.assertRaisesRegex(ValueError, "resolves to the Steam one"):
                build_mod.verifier_deploy_targets(playtest, steam, False)

    def test_every_verifier_routes_deploys_through_the_opt_in(self) -> None:
        scripts = Path(__file__).resolve().parents[1] / "scripts"
        for name in self.VERIFIERS:
            with self.subTest(verifier=name):
                code = (scripts / f"{name}.py").read_text(encoding="utf-8")
                self.assertIn("build_mod.add_deploy_steam_argument(parser)", code)
                self.assertIn("build_mod.verifier_build_and_deploy(args, playtest_appdata)", code)
                self.assertNotIn("build_mod.deploy_mod(", code)
                self.assertNotIn("build_mod.build_and_optionally_deploy(", code)
                self.assertNotIn("insert(0, args.steam_appdata)", code)
                self.assertNotIn("[args.steam_appdata, playtest_appdata]", code)


class TestRawUiOverlayRecovery(unittest.TestCase):
    """A build killed mid-overlay must not leave patched menus in the Mod Tools' raw/ui."""

    # Child-process prelude: ``kill_at(n)`` SIGKILLs the child right before the nth raw/ui copy.
    CHILD = (
        "import os, signal, sys, time\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import build_mod\n"
        "root = Path(sys.argv[2])\n"
        "def kill_at(nth):\n"
        "    real, seen = build_mod.shutil.copyfile, []\n"
        "    def copyfile(src, dst, *a, **kw):\n"
        "        if Path(dst).is_relative_to(root / 'raw'):\n"
        "            seen.append(dst)\n"
        "            if len(seen) == nth:\n"
        "                os.kill(os.getpid(), signal.SIGKILL)\n"
        "        return real(src, dst, *a, **kw)\n"
        "    build_mod.shutil.copyfile = copyfile\n"
    )

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.raw_ui = self.root / "raw" / "ui"
        self.backup = self.root / "waw_gauntlet_raw_ui_backup.json"
        stage_ui = self.root / "mods" / build_mod.MOD_NAME / "ui"
        (stage_ui / "scriptmenus").mkdir(parents=True)
        self.raw_ui.mkdir(parents=True)
        (stage_ui.parent / "mod.csv").write_bytes(b"mod csv")
        (stage_ui / "main.menu").write_bytes(b"patched main")
        (stage_ui / "patch_menus.txt").write_bytes(b"patched list")
        (stage_ui / "a_added.menu").write_bytes(b"added")
        (stage_ui / "scriptmenus" / "z_added.menu").write_bytes(b"added popup")
        (self.raw_ui / "main.menu").write_bytes(b"stock main \xe9\r\n")
        (self.raw_ui / "patch_menus.txt").write_bytes(b"stock list")
        self.stock = self.raw_files()

    def raw_files(self) -> dict[str, bytes]:
        return {
            p.relative_to(self.raw_ui).as_posix(): p.read_bytes() for p in self.raw_ui.rglob("*") if p.is_file()
        }

    def child_args(self, body: str) -> list[str]:
        return [sys.executable, "-c", self.CHILD + body, str(SCRIPTS_DIR), str(self.root)]

    def run_child(self, body: str) -> subprocess.CompletedProcess:
        return subprocess.run(self.child_args(body), capture_output=True, text=True, timeout=60)

    def next_build(self) -> tuple[dict[str, bytes], str]:
        """Start the next build; returns what staging would read from raw/ui, and the printed output."""
        seen: list[dict[str, bytes]] = []
        out = io.StringIO()
        with patch.object(build_mod, "_build_profile_locked", side_effect=lambda *a: seen.append(self.raw_files())):
            with contextlib.redirect_stdout(out):
                build_mod.build_profile("release", tools_root=self.root)
        return seen[0], out.getvalue()

    def test_kill_mid_overlay_is_restored_by_the_next_build(self) -> None:
        killed = self.run_child("kill_at(4)\nbuild_mod.run_linker(root, root, root)\n")
        self.assertEqual(killed.returncode, -signal.SIGKILL, killed.stderr)
        self.assertEqual(self.raw_files()["main.menu"], b"patched main")
        self.assertIn("a_added.menu", self.raw_files())
        self.assertTrue(self.backup.is_file())

        seen, output = self.next_build()
        self.assertEqual(seen, self.stock)
        self.assertFalse(self.backup.exists())
        self.assertEqual(len(output.strip().splitlines()), 1, output)
        self.assertIn("Restored 4 raw/ui and raw/weapons/sp files", output)
        self.assertEqual(self.next_build(), (self.stock, ""))

    def test_crash_between_backup_and_overlay_is_safe(self) -> None:
        killed = self.run_child("kill_at(1)\nbuild_mod.run_linker(root, root, root)\n")
        self.assertEqual(killed.returncode, -signal.SIGKILL, killed.stderr)
        self.assertEqual(self.raw_files(), self.stock)
        self.assertTrue(self.backup.is_file())
        self.assertEqual(self.next_build()[0], self.stock)
        self.assertFalse(self.backup.exists())

    def test_overlay_refuses_to_replace_an_unrestored_backup(self) -> None:
        self.run_child("kill_at(4)\nbuild_mod.run_linker(root, root, root)\n")
        before, kept = self.raw_files(), self.backup.read_bytes()
        with self.assertRaisesRegex(RuntimeError, "unrestored raw/ui backup"):
            build_mod.run_linker(self.root, self.root, self.root)
        self.assertEqual((self.raw_files(), self.backup.read_bytes()), (before, kept))

    def test_corrupt_backup_fails_loudly_and_changes_nothing(self) -> None:
        self.run_child("kill_at(4)\nbuild_mod.run_linker(root, root, root)\n")
        before = self.raw_files()
        good = json.loads(self.backup.read_text(encoding="utf-8"))
        edited = {**good, "files": {**good["files"], "ui/main.menu": None}}
        corrupt = {
            "truncated": self.backup.read_bytes()[:-20],
            "empty": b"",
            "not an object": b"[]",
            "edited": json.dumps(edited).encode(),
            "missing entry": json.dumps({"files": {}, "sha256": good["sha256"]}).encode(),
            "bare stock bytes": self.sealed({"ui/main.menu": "c3RvY2s="}),
        }
        for bad in ("../outside.txt", "ui/../../outside.txt", "ui/a\0b", "ui/", "ui", "", "ui//a", "ui/./a", "/ui/a"):
            corrupt[f"path {bad!r}"] = self.sealed(
                # A valid entry first: one bad path must stop the whole restore before any write.
                {"ui/a_added.menu": {"stock": None, "overlay": "YWRkZWQ="}, bad: {"stock": None, "overlay": ""}}
            )
        (self.root / "outside.txt").write_bytes(b"")
        for name, data in corrupt.items():
            with self.subTest(name):
                self.backup.write_bytes(data)
                with patch.object(build_mod, "_build_profile_locked") as build:
                    with self.assertRaisesRegex(RuntimeError, "corrupt") as caught:
                        build_mod.build_profile("release", tools_root=self.root)
                build.assert_not_called()
                self.assertIn(str(self.backup), str(caught.exception))
                self.assertEqual(self.raw_files(), before)
                self.assertEqual(self.backup.read_bytes(), data)
        self.assertTrue((self.root / "outside.txt").is_file())

    def sealed(self, files: dict) -> bytes:
        return json.dumps({"files": files, "sha256": build_mod._raw_ui_backup_digest(files)}).encode()

    def assert_recovery_refused(self, message: str) -> None:
        before, kept = self.raw_files(), self.backup.read_bytes()
        with patch.object(build_mod, "_build_profile_locked") as build:
            with self.assertRaisesRegex(RuntimeError, message) as caught:
                build_mod.build_profile("release", tools_root=self.root)
        build.assert_not_called()
        self.assertIn(str(self.backup), str(caught.exception))
        self.assertEqual((self.raw_files(), self.backup.read_bytes()), (before, kept))

    def test_edits_made_after_the_kill_are_never_overwritten(self) -> None:
        for name, edit in {
            "edited stock menu": ("main.menu", b"user edit"),
            "overlay plus an edit": ("main.menu", b"patched main + user edit"),
            "user file at an added path": ("a_added.menu", b"user file"),
            "user file at a path never copied": ("scriptmenus/z_added.menu", b"user file"),
        }.items():
            with self.subTest(name):
                self.run_child("kill_at(4)\nbuild_mod.run_linker(root, root, root)\n")
                target = self.raw_ui / edit[0]
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(edit[1])
                self.assert_recovery_refused(f"changed after the kill.*{edit[0]}")
                # Moving the edit aside, as the message says, lets the next build recover.
                target.rename(self.root / "aside")
                self.assertEqual(self.next_build()[0], self.stock)

    def test_non_file_at_a_recorded_path_is_refused(self) -> None:
        self.run_child("kill_at(4)\nbuild_mod.run_linker(root, root, root)\n")
        (self.raw_ui / "a_added.menu").unlink()
        (self.raw_ui / "a_added.menu").mkdir()
        self.assert_recovery_refused("changed after the kill")

    def test_half_written_files_are_restored(self) -> None:
        # A kill inside copyfile() truncates the overlay; one inside a restore truncates the stock bytes.
        for data in (b"", b"patched m", b"stock m", b"stock main \xe9\r\n"):
            with self.subTest(data):
                self.run_child("kill_at(4)\nbuild_mod.run_linker(root, root, root)\n")
                (self.raw_ui / "main.menu").write_bytes(data)
                (self.raw_ui / "a_added.menu").write_bytes(b"add")
                self.assertEqual(self.next_build()[0], self.stock)

    def test_symlinked_directory_out_of_raw_ui_is_refused(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        (self.raw_ui / "scriptmenus").symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "outside raw/ui and raw/weapons/sp"):
            build_mod._overlay_staged_ui_into_raw(self.root / "mods" / build_mod.MOD_NAME, self.root)
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.raw_files(), self.stock)

        (self.raw_ui / "scriptmenus").unlink()
        self.run_child("kill_at(4)\nbuild_mod.run_linker(root, root, root)\n")
        (self.raw_ui / "scriptmenus").rmdir()
        (self.raw_ui / "scriptmenus").symlink_to(outside)
        (outside / "z_added.menu").write_bytes(b"added popup")
        self.assert_recovery_refused("outside raw/ui and raw/weapons/sp")
        self.assertEqual((outside / "z_added.menu").read_bytes(), b"added popup")

    def test_symlinked_file_out_of_raw_ui_is_refused(self) -> None:
        outside = self.root / "outside.menu"
        for target in (outside, self.root / "gone.menu"):  # live, then dangling
            outside.write_bytes(b"not ours")
            (self.raw_ui / "a_added.menu").symlink_to(target)
            with self.assertRaisesRegex(ValueError, "outside raw/ui and raw/weapons/sp"):
                build_mod._overlay_staged_ui_into_raw(self.root / "mods" / build_mod.MOD_NAME, self.root)
            self.assertFalse(self.backup.exists())
            self.assertEqual(outside.read_bytes(), b"not ours")
            (self.raw_ui / "a_added.menu").unlink()
        self.assertEqual(self.raw_files(), self.stock)

        self.run_child("kill_at(4)\nbuild_mod.run_linker(root, root, root)\n")
        (self.raw_ui / "main.menu").unlink()
        outside.write_bytes(b"")  # an empty file would pass for a half-written overlay
        (self.raw_ui / "main.menu").symlink_to(outside)
        self.assert_recovery_refused("outside raw/ui and raw/weapons/sp")
        self.assertEqual(outside.read_bytes(), b"")

    def test_symlinked_raw_ui_itself_is_supported(self) -> None:
        real = self.root / "real_ui"
        self.raw_ui.rename(real)
        self.raw_ui.symlink_to(real)
        self.run_child("kill_at(4)\nbuild_mod.run_linker(root, root, root)\n")
        self.assertEqual((real / "main.menu").read_bytes(), b"patched main")
        self.next_build()
        self.assertEqual({p.name: p.read_bytes() for p in real.iterdir() if p.is_file()}, self.stock)

    def test_concurrent_live_build_is_refused(self) -> None:
        body = (
            "with build_mod.exclusive_build(root, label='first'):\n"
            "    build_mod._overlay_staged_ui_into_raw(root / 'mods' / build_mod.MOD_NAME, root)\n"
            "    print('ready', flush=True)\n"
            "    sys.stdin.read()\n"
        )
        with subprocess.Popen(self.child_args(body), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(), "ready")
                live = self.raw_files()
                with patch.object(build_mod, "_build_profile_locked") as build:
                    with self.assertRaisesRegex(RuntimeError, f"Another build is running.*pid={child.pid} "):
                        build_mod.build_profile("release", tools_root=self.root)
                build.assert_not_called()
                with self.assertRaisesRegex(RuntimeError, "Another build is running"):
                    build_mod.compile_custom_weapon_assets(self.root, self.root, self.root)
                self.assertEqual(self.raw_files(), live)
                self.assertTrue(self.backup.is_file())
            finally:
                child.kill()

    def test_stale_lock_from_a_dead_pid_is_reclaimed(self) -> None:
        killed = self.run_child(
            "with build_mod.exclusive_build(root, label='dead'):\n    os.kill(os.getpid(), signal.SIGKILL)\n"
        )
        self.assertEqual(killed.returncode, -signal.SIGKILL, killed.stderr)
        lock = self.root / ".waw_harness_linker.lease"
        self.assertIn("label=dead", lock.read_text())
        self.assertEqual(self.next_build(), (self.stock, ""))

    def test_sigterm_restores_raw_ui(self) -> None:
        stopped = self.run_child(
            "def linker(*a, **kw):\n"
            "    assert (root / 'raw/ui/main.menu').read_bytes() == b'patched main'\n"
            "    os.kill(os.getpid(), signal.SIGTERM)\n"
            "    time.sleep(30)\n"
            "build_mod.subprocess.run = linker\n"
            "with build_mod.exclusive_build(root, label='term'):\n"
            "    build_mod.run_linker(root, root, root)\n"
        )
        self.assertEqual(stopped.returncode, 128 + signal.SIGTERM, stopped.stderr)
        self.assertEqual(self.raw_files(), self.stock)
        self.assertFalse(self.backup.exists())

    def test_second_sigterm_does_not_interrupt_the_restore(self) -> None:
        stopped = self.run_child(
            "real = build_mod._restore_raw_ui_overlay\n"
            "def term(*a, **kw):\n"
            "    os.kill(os.getpid(), signal.SIGTERM)\n"
            "    time.sleep(0.2)\n"
            "def restore(backups):\n"
            "    term()\n"
            "    return real(backups)\n"
            "build_mod.subprocess.run = term\n"
            "build_mod._restore_raw_ui_overlay = restore\n"
            "with build_mod.exclusive_build(root, label='term'):\n"
            "    build_mod.run_linker(root, root, root)\n"
        )
        self.assertEqual(stopped.returncode, 128 + signal.SIGTERM, stopped.stderr)
        self.assertEqual(self.raw_files(), self.stock)
        self.assertFalse(self.backup.exists())

    def test_exclusive_build_puts_the_sigterm_handler_back(self) -> None:
        before = signal.getsignal(signal.SIGTERM)
        with build_mod.exclusive_build(self.root, label="outer"):
            with build_mod.exclusive_build(self.root, label="inner"):
                pass
            self.assertNotEqual(signal.getsignal(signal.SIGTERM), before)
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    def test_successful_link_removes_the_backup(self) -> None:
        def linker(*args, **kwargs):
            self.assertTrue(self.backup.is_file())
            self.assertEqual(self.raw_files()["main.menu"], b"patched main")
            return self.fake_link()

        with patch.object(build_mod.subprocess, "run", side_effect=linker):
            built = build_mod.run_linker(self.root, self.root, self.root, out_dir=self.root / "out")
        self.assertEqual(built.read_bytes(), b"IWff linked")
        self.assertEqual(self.raw_files(), self.stock)
        self.assertFalse(self.backup.exists())

    def test_no_staged_ui_files_writes_no_backup(self) -> None:
        (self.root / "empty" / "ui").mkdir(parents=True)
        self.assertEqual(build_mod._overlay_staged_ui_into_raw(self.root / "empty", self.root), [])
        self.assertFalse(self.backup.exists())

    def test_failed_restore_inside_run_linker_keeps_the_backup(self) -> None:
        with (
            patch.object(build_mod.subprocess, "run", side_effect=lambda *a, **kw: self.fake_link()),
            patch.object(build_mod, "_restore_raw_ui_overlay", return_value=["main.menu: disk full"]),
        ):
            with self.assertRaisesRegex(RuntimeError, "disk full"):
                build_mod.run_linker(self.root, self.root, self.root, out_dir=self.root / "out")
        self.assertEqual(self.raw_files()["main.menu"], b"patched main")
        self.assertTrue(self.backup.is_file())
        self.assertEqual(self.next_build()[0], self.stock)

    def fake_link(self) -> subprocess.CompletedProcess:
        zone_out = self.root / "zone" / "english" / "mod.ff"
        zone_out.parent.mkdir(parents=True)
        zone_out.write_bytes(b"IWff linked")
        return subprocess.CompletedProcess([], 0, stdout="")

    def test_failed_restore_keeps_the_backup(self) -> None:
        self.run_child("kill_at(4)\nbuild_mod.run_linker(root, root, root)\n")
        kept = self.backup.read_bytes()
        with patch.object(build_mod, "_restore_raw_ui_overlay", return_value=["main.menu: disk full"]):
            with self.assertRaisesRegex(RuntimeError, "disk full"):
                self.next_build()
        self.assertEqual(self.backup.read_bytes(), kept)
        self.assertEqual(self.next_build()[0], self.stock)


class TestBuildSequenceLease(unittest.TestCase):
    """One lease covers a whole build sequence, so no other build can start between its steps."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "dist").mkdir()
        for name in ("mod.ff", f"{build_mod.MOD_NAME}.iwd"):
            (self.root / "dist" / name).write_bytes(b"built")
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps(
            {"profile": "x", "build_id": "0" * 64, "audits": {"status": "pass", "asset_closure": {"counts": {}}}}
        ))
        self.steps: list[str] = []
        for name, result in (
            ("compile_custom_weapon_assets", {}), ("build_profile", ([], manifest)), ("deploy_mod", []),
        ):
            patcher = patch.object(build_mod, name, side_effect=lambda *a, n=name, r=result, **kw: self.step(n, r))
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (("DIST_DIR", self.root / "dist"), ("profile_dist_dir", lambda profile: self.root / "dist")):
            patcher = patch.object(build_mod, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def step(self, name: str, result):
        self.assertEqual(
            build_mod.harness_lease.is_held(self.root / build_mod.harness_lease.LINKER_LEASE_NAME),
            name != "deploy_mod" or self.deploy_holds_linker,
            f"unexpected linker lease state during {name}",
        )
        self.steps.append(name)
        return result

    def args(self, **extra) -> argparse.Namespace:
        return argparse.Namespace(
            tools_root=self.root, steam_root=self.root, dev_root=self.root, steam_game=self.root,
            steam_appdata=self.root / "steam", skip_build=False,
            playtest_prefix=extra.pop("playtest_prefix", self.root / "prefix"), **extra,
        )

    def test_sequences_hold_one_lease(self) -> None:
        compile_, profile, deploy = "compile_custom_weapon_assets", "build_profile", "deploy_mod"
        roots = [f"--{flag}={self.root}" for flag in ("tools-root", "steam-root", "dev-root", "steam-game")]

        def smoke() -> None:
            def prepare(*args, **kw):
                self.step("prepare_clean_prefix", None)
                raise RuntimeError("stop here")

            with patch.object(smoke_verify, "prepare_clean_prefix", side_effect=prepare):
                smoke_verify.run_clean_prefix_smoke(
                    self.args(profile="release", playtest_prefix=self.root, clean_prefix_parent=self.root)
                )

        sequences = {
            "main": (
                lambda: build_mod.main([*roots, "--profile", "all", "--deploy"]), [compile_, profile, profile, deploy]
            ),
            "build_and_optionally_deploy": (
                lambda: build_mod.build_and_optionally_deploy(
                    self.root, self.root, self.root, self.root, deploy_targets=[self.root]
                ),
                [compile_, profile, deploy],
            ),
            "verifier_build_and_deploy": (
                lambda: build_mod.verifier_build_and_deploy(self.args(deploy_steam=True), self.root / "playtest"),
                [compile_, profile, profile, deploy, deploy],
            ),
            "run_clean_prefix_smoke": (smoke, [compile_, profile, "prepare_clean_prefix"]),
        }
        for name, (run, expected) in sequences.items():
            with self.subTest(name):
                self.steps.clear()
                self.deploy_holds_linker = name == "main"
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    run()
                self.assertEqual(self.steps, expected)

    def test_skip_build_deploy_needs_no_linker_lease(self) -> None:
        args = self.args(deploy_steam=False)
        args.skip_build = True
        code = (
            "import sys; sys.path.insert(0, sys.argv[1])\n"
            "import build_mod\n"
            "from pathlib import Path\n"
            "with build_mod.exclusive_build(Path(sys.argv[2]), label='other'):\n"
            "    print('ready', flush=True)\n"
            "    sys.stdin.read()\n"
        )
        with subprocess.Popen(
            [sys.executable, "-c", code, str(SCRIPTS_DIR), str(self.root)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        ) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(), "ready")
                with patch.object(build_mod, "deploy_mod", return_value=[]) as deploy:
                    build_mod.verifier_build_and_deploy(args, self.root / "playtest")
                deploy.assert_called_once()
            finally:
                child.kill()
