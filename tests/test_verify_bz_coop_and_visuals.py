"""Offline contracts for the gated Base Zombies live verification scenarios."""

from __future__ import annotations

import contextlib
import hashlib
import io
import re
import sys
import unittest
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import verify_bz_coop_and_visuals as verifier  # noqa: E402
from tests.gsc_runtime import FakeDvarStore  # noqa: E402
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD, BzGscRuntime, FakeEntity  # noqa: E402

BZ_SELFTEST_MOD = r"maps\_bz_selftest"
FACTORY_VISUAL_PHASES = (
    "factory_perks_prompt", "factory_class_prompt", "factory_arsenal_prompt",
    *(f"{weapon}_{state}" for weapon in ("acid", "cryo", "crossbow", "boomerang")
      for state in ("idle", "active", "post")),
    "native_pap_prompt", "native_pap_ii_badge",
    "war_club_active", "portal_active", "portal_post",
    "menu_perks", "menu_class", "menu_arsenal", "menu_pap",
)

ASYLUM_VISUAL_PHASES = (
    "asylum_perks_prompt", "asylum_class_prompt", "asylum_arsenal_prompt", "asylum_pap_prompt",
)

COOP_LOG = """Loading fastfile 'mod'
dvar set bz_event BZ_EVENT|BUILD_PARITY|build_id=0.7.0-dev;player=Host;map=nazi_zombie_factory
dvar set bz_event BZ_EVENT|PAP_DOUBLE_UPGRADE|map=nazi_zombie_factory;weapon=zombie_colt_upgraded;console=native
dvar set bz_event BZ_EVENT|BZ_COOP_SELFTEST_PASS|map=nazi_zombie_factory;checks=10;build_id=0.7.0-dev;dog_rate=0.55
"""


class TestCoopAnalyzer(unittest.TestCase):
    def test_accepts_build_parity_native_purchase_and_passing_dog_checks(self) -> None:
        _, errors = verifier.analyze_bz_coop_selftest_log(COOP_LOG)
        self.assertEqual(errors, [])

    def test_rejects_missing_parity_non_native_purchase_and_selftest_failure(self) -> None:
        cases = (
            (COOP_LOG.replace("BUILD_PARITY", "IGNORED"), "BUILD_PARITY"),
            (
                COOP_LOG + "BZ_EVENT|BUILD_PARITY_MISMATCH|host=0.7.0-dev;client=0.7.0-old\n",
                "BUILD_PARITY_MISMATCH",
            ),
            (
                COOP_LOG + "BZ_EVENT|BUILD_PARITY|version=0.7.0;player=Guest;map=nazi_zombie_factory\n",
                "missing build_id",
            ),
            (COOP_LOG.replace("checks=10;build_id=0.7.0-dev", "checks=10;build_id=0.7.0-different"), "Conflicting build_id"),
            (
                COOP_LOG
                + "BZ_EVENT|BUILD_PARITY|build_id=0.7.0-other;player=Client;map=nazi_zombie_factory\n",
                "Conflicting BUILD_PARITY",
            ),
            (COOP_LOG.replace("console=native", "console=station"), "console=native"),
            (COOP_LOG + "BZ_EVENT|BZ_COOP_SELFTEST_FAIL|reasons=dog_floor\n", "dog_floor"),
            (COOP_LOG.replace("Loading fastfile 'mod'", ""), "mod.ff"),
        )
        for log, expected in cases:
            with self.subTest(expected=expected):
                _, errors = verifier.analyze_bz_coop_selftest_log(log)
                self.assertTrue(any(expected in error for error in errors), errors)


GAUNTLET_STAGES = (
    ("prototype", 1, 1), ("asylum", 1, 2), ("sumpf", 1, 3), ("factory", 1, 4), ("prototype", 2, 5),
)
SEEDED_LOADOUT = "weapons=ac:2,cr:0;bz_weapons=2;bz_dpap=1"


def make_gauntlet_log(stages=GAUNTLET_STAGES) -> str:
    lines = ["Loading fastfile 'mod'"]
    for index, (slug, cycle, stage) in enumerate(stages):
        map_name = f"nazi_zombie_{slug}"
        if slug == "factory":
            for station in ("perks", "class", "arsenal"):
                lines.append(f"BZ_EVENT|STATION_SPAWN|map={map_name};station={station}")
        stage_fields = f"cycle={cycle};stage={stage};map={map_name}"
        next_slug = stages[index + 1][0] if index < 4 else "asylum"
        displays = {"prototype": "Nacht der Untoten", "asylum": "Verruckt", "sumpf": "Shi No Numa", "factory": "Der Riese"}
        lines.append(f"GAUNTLET_EVENT|STAGE_INIT|{stage_fields};run_id=run_10;next_map=nazi_zombie_{next_slug}")
        lines.append(f"GAUNTLET_EVENT|HUD_INIT|cycle={cycle};stage={stage};text=GAUNTLET - C{cycle} S{stage} | Next: {displays[next_slug]}")
        if index == 0:
            lines.append(f"BZ_EVENT|GAUNTLET_BZ_SEEDED|map={map_name};class=titan;weapons=2")
        else:
            lines.append(
                f"BZ_EVENT|GAUNTLET_BZ_RESTORED|player=host;map={map_name};class=titan;"
                f"t1=2;t2=0;apex=0;war_club=1;brawler=0;melee_slot=war_club;{SEEDED_LOADOUT};label=host"
            )
            if slug == "factory":
                lines.append(
                    f"BZ_EVENT|PAP_DOUBLE_UPGRADE|player=host;map={map_name};weapon=zombie_colt_upgraded;console=native"
                )
        if index < 4:
            next_slug, next_cycle, next_stage = stages[index + 1]
            next_fields = f"next_map=nazi_zombie_{next_slug};next_cycle={next_cycle};next_stage={next_stage}"
            lines.extend((
                f"BZ_EVENT|GAUNTLET_BZ_SAVED|player=host;map={map_name};"
                f"perm=titan|wc|war_club;perks=su,mk|-|-;{SEEDED_LOADOUT}",
                f"GAUNTLET_EVENT|STAGE_CLEAR|{stage_fields};{next_fields}",
                f"GAUNTLET_EVENT|STAGE_TRANSITION|mode=solo;{next_fields}",
            ))
    lines.extend((
        "GAUNTLET_EVENT|RUN_SUMMARY|cycle=2;stage=5;map=nazi_zombie_prototype",
        "BZ_EVENT|GAUNTLET_BZ_WIPED|map=nazi_zombie_prototype;bz_cleanup=1;perm_empty=1;perks_empty=1;weapons_empty=1",
    ))
    return "\n".join(lines)


GAUNTLET_LOG = make_gauntlet_log()


class TestEnhancedGauntletAnalyzer(unittest.TestCase):
    def test_live_directives_and_compact_stage_badges_follow_the_announced_route(self) -> None:
        log = GAUNTLET_LOG
        for (slug, cycle, stage), ids in zip(GAUNTLET_STAGES, ("none", "headhunter", "blitz", "marked", "bargain_bin")):
            hud = f"GAUNTLET_EVENT|HUD_INIT|cycle={cycle};stage={stage};"
            log = log.replace(hud, f"GAUNTLET_EVENT|DIRECTIVE|stage={stage};cycle={cycle};ids={ids};map=nazi_zombie_{slug}\n" + hud)
        log = (log.replace("C1 S2 |", "C1 S2 HEADHUNTER |")
               .replace("C1 S3 |", "C1 S3 BLITZ |")
               .replace("GAUNTLET - C1 S4 |", "C1 S4 MARKED |")
               .replace("C2 S5 |", "C2 S5 BARGAIN BIN |"))
        self.assertEqual(verifier.analyze_enhanced_gauntlet_log(log)[1], [])
        for before, after in (
            ("S3 BLITZ", "S3 MARKED"),
            ("S2 HEADHUNTER", "S2"),
            ("S4 MARKED | Next: Nacht der Untoten", "S4 MARKED | Next: Verruckt"),
            ("ids=marked;map=nazi_zombie_factory", "ids=marked;map=nazi_zombie_asylum"),
            ("DIRECTIVE|stage=4", "DIRECTIVE|stage=3"),
            ("DIRECTIVE|stage=4", "UNRELATED|stage=4"),
            ("HUD_INIT|cycle=1;stage=4", "HUD_INIT|cycle=2;stage=4"),
        ):
            with self.subTest(after=after):
                self.assertTrue(verifier.analyze_enhanced_gauntlet_log(log.replace(before, after))[1])

    def test_accepts_all_four_handoffs_and_wipe(self) -> None:
        _, errors = verifier.analyze_enhanced_gauntlet_log(GAUNTLET_LOG)
        self.assertEqual(errors, [])

    def test_accepts_noncanonical_route_with_a_gap_revisit(self) -> None:
        route = (("prototype", 1, 1), ("factory", 1, 2), ("asylum", 1, 3),
                 ("factory", 1, 4), ("prototype", 2, 5))
        _, errors = verifier.analyze_enhanced_gauntlet_log(make_gauntlet_log(route))
        self.assertEqual(errors, [])

    def test_rejects_broken_run_evidence(self) -> None:
        reseed = next(line for line in GAUNTLET_LOG.splitlines() if "GAUNTLET_BZ_SEEDED" in line)
        cases = (
            ("GAUNTLET_BZ_SEEDED", "IGNORED", "GAUNTLET_BZ_SEEDED"),
            ("perm=titan|wc|war_club", "perm=none", "GAUNTLET_BZ_SAVED"),
            ("perm=titan|wc|war_club", "perm=titan|bw|war_club", "GAUNTLET_BZ_SAVED"),
            ("perks=su,mk|-|-", "perks=su|-|-", "GAUNTLET_BZ_SAVED"),
            ("weapons=ac:2,cr:0;bz_weapons=2", "weapons=ac:20,cr:0;bz_weapons=2", "GAUNTLET_BZ_SAVED"),
            ("melee_slot=war_club;weapons=ac:2,cr:0", "melee_slot=war_club;weapons=ac:2,cr:1", "GAUNTLET_BZ_RESTORED"),
            ("melee_slot=war_club;" + SEEDED_LOADOUT, "melee_slot=war_club;weapons=ac:2,cr:0;bz_weapons=0;bz_dpap=1", "GAUNTLET_BZ_RESTORED"),
            ("melee_slot=war_club;" + SEEDED_LOADOUT, "melee_slot=war_club;weapons=ac:2,cr:0;bz_weapons=2;bz_dpap=0", "GAUNTLET_BZ_RESTORED"),
            ("t1=2", "t1=0", "GAUNTLET_BZ_RESTORED"),
            ("war_club=1;brawler", "war_club=0;brawler", "GAUNTLET_BZ_RESTORED"),
            ("melee_slot=war_club", "melee_slot=knife", "GAUNTLET_BZ_RESTORED"),
            ("STAGE_TRANSITION|mode=solo;next_map=nazi_zombie_asylum",
             "STAGE_TRANSITION|mode=solo;next_map=nazi_zombie_sumpf", "STAGE_TRANSITION"),
            ("text=GAUNTLET - C1 S1 | Next: Verruckt",
             "text=GAUNTLET - C1 S1 | Next: Der Riese", "HUD_INIT"),
            ("run_id=run_10;next_map=nazi_zombie_asylum",
             "run_id=run_10;next_map=nazi_zombie_prototype", "STAGE_INIT"),
            ("STAGE_INIT|cycle=2;stage=5", "STAGE_INIT|cycle=1;stage=1", "STAGE_INIT"),
            ("STAGE_INIT|cycle=1;stage=2", "STAGE_INIT|cycle=1;stage=3", "STAGE_INIT"),
            ("STATION_SPAWN|map=nazi_zombie_factory;station=arsenal",
             "STATION_SPAWN|map=nazi_zombie_factory;station=pap", "STATION_SPAWN"),
            ("PAP_DOUBLE_UPGRADE|player=host;map=nazi_zombie_factory;weapon=zombie_colt_upgraded;console=native",
             "PAP_DOUBLE_UPGRADE|player=host;map=nazi_zombie_factory;weapon=zombie_colt_upgraded;console=station",
             "PAP_DOUBLE_UPGRADE"),
            ("PAP_DOUBLE_UPGRADE|player=host;map=nazi_zombie_factory;weapon=zombie_colt_upgraded;console=native",
             "PAP_DOUBLE_UPGRADE|player=other;map=nazi_zombie_factory;weapon=zombie_colt_upgraded;console=native",
             "PAP_DOUBLE_UPGRADE"),
            ("PAP_DOUBLE_UPGRADE|player=host;map=nazi_zombie_factory;weapon=zombie_colt_upgraded;console=native",
             "PAP_DOUBLE_UPGRADE|player=host;map=nazi_zombie_factory;weapon=bz_acid_sprayer;console=native",
             "PAP_DOUBLE_UPGRADE"),
            ("BZ_EVENT|PAP_DOUBLE_UPGRADE|player=host;map=nazi_zombie_factory;weapon=zombie_colt_upgraded;console=native\n",
             "", "PAP_DOUBLE_UPGRADE"),
            ("RUN_SUMMARY", "IGNORED", "RUN_SUMMARY"),
            ("RUN_SUMMARY|cycle=2", "RUN_SUMMARY|cycle=1", "RUN_SUMMARY"),
            ("GAUNTLET_BZ_WIPED", "IGNORED", "GAUNTLET_BZ_WIPED"),
            ("bz_cleanup=1", "bz_cleanup=0", "GAUNTLET_BZ_WIPED"),
            ("perm_empty=1", "perm_empty=0", "GAUNTLET_BZ_WIPED"),
            ("perks_empty=1", "perks_empty=0", "GAUNTLET_BZ_WIPED"),
            ("weapons_empty=1", "weapons_empty=0", "GAUNTLET_BZ_WIPED"),
            ("BZ_EVENT|GAUNTLET_BZ_RESTORED|player=host;map=nazi_zombie_prototype",
             reseed + "\nBZ_EVENT|GAUNTLET_BZ_RESTORED|player=host;map=nazi_zombie_prototype",
             "GAUNTLET_BZ_SEEDED"),
        )
        for original, replacement, expected in cases:
            with self.subTest(original=original, replacement=replacement):
                _, errors = verifier.analyze_enhanced_gauntlet_log(GAUNTLET_LOG.replace(original, replacement))
                self.assertTrue(any(expected in error for error in errors), errors)

    def test_requires_each_save_and_restore_in_its_stage_for_the_same_player(self) -> None:
        for line in GAUNTLET_LOG.splitlines():
            if "GAUNTLET_BZ_SAVED" not in line and "GAUNTLET_BZ_RESTORED" not in line:
                continue
            event_type = line.split("|")[1]
            for replacement in ("", line.replace("player=host", "player=guest")):
                with self.subTest(line=line, replacement=replacement):
                    _, errors = verifier.analyze_enhanced_gauntlet_log(GAUNTLET_LOG.replace(line, replacement))
                    self.assertTrue(any("GAUNTLET_BZ_SAVED" in e or "GAUNTLET_BZ_RESTORED" in e for e in errors))
            with self.subTest(moved=event_type, line=line):
                moved = GAUNTLET_LOG.replace(line + "\n", "") + "\n" + line
                _, errors = verifier.analyze_enhanced_gauntlet_log(moved)
                self.assertTrue(any(event_type in error for error in errors), errors)

    def test_rejects_later_bad_save_before_clear_and_out_of_window_factory_stations(self) -> None:
        lines = GAUNTLET_LOG.splitlines()
        idx = next(i for i, line in enumerate(lines) if "GAUNTLET_BZ_SAVED" in line and "asylum" in line)
        later_bad = list(lines)
        later_bad.insert(idx + 1, lines[idx].replace("perks=su,mk|-|-", "perks=mk|-|-"))
        _, errors = verifier.analyze_enhanced_gauntlet_log("\n".join(later_bad))
        self.assertTrue(any("GAUNTLET_BZ_SAVED" in err and "asylum" in err for err in errors), errors)

        stations = [line for line in lines if "STATION_SPAWN" in line]
        after_wipe = [line for line in lines if line not in stations] + stations
        _, errors = verifier.analyze_enhanced_gauntlet_log("\n".join(after_wipe))
        self.assertTrue(any("STATION_SPAWN" in err for err in errors), errors)

        native_pap = [line for line in lines if "PAP_DOUBLE_UPGRADE" in line]
        after_clear = [line for line in lines if line not in native_pap] + native_pap
        _, errors = verifier.analyze_enhanced_gauntlet_log("\n".join(after_clear))
        self.assertTrue(any("PAP_DOUBLE_UPGRADE" in err for err in errors), errors)

        restore_idx = next(
            i for i, line in enumerate(lines)
            if "GAUNTLET_BZ_RESTORED" in line and "nazi_zombie_factory" in line
        )
        before_restore = [line for line in lines if line not in native_pap]
        before_restore.insert(restore_idx, native_pap[0])
        _, errors = verifier.analyze_enhanced_gauntlet_log("\n".join(before_restore))
        self.assertTrue(any("PAP_DOUBLE_UPGRADE" in err for err in errors), errors)

        for label_replacement in ("", ";label="):
            missing_label = list(lines)
            missing_label[restore_idx] = missing_label[restore_idx].replace(";label=host", label_replacement)
            _, errors = verifier.analyze_enhanced_gauntlet_log("\n".join(missing_label))
            self.assertTrue(any("PAP_DOUBLE_UPGRADE" in err for err in errors), errors)

    def test_restore_telemetry_reports_applied_state_when_destination_gates_disabled(self) -> None:
        dvars = FakeDvarStore()
        dvars.set("bz_enabled", "1")
        dvars.set("bz_perks_enabled", "1")
        dvars.set("bz_classes_enabled", "0")
        dvars.set("bz_pap_enabled", "1")
        dvars.set("bz_elements_enabled", "0")
        # A pre-ADR-0011 record: the legacy pwc (PaP War Club) flag is read and ignored.
        dvars.set("gauntlet_bz_perm", "n_host=titan|wc,pwc|war_club")
        dvars.set("gauntlet_bz_perks", "n_host=su,mk|-|-")
        runtime = BzGscRuntime(REPO_ROOT / "mod", dvars)
        runtime.level.set_field("script", "nazi_zombie_asylum")
        host = FakeEntity("Host", ent_num=0)
        runtime.players.append(host)
        runtime.call(BZ_HOOKS_MOD, "bz_init")
        runtime.call(r"maps\_bz_gauntlet_bridge", "restore_player_bz_state", host, "nazi_zombie_asylum")

        restored = [ev for ev in runtime.emitted_events if ev.startswith("BZ_EVENT|GAUNTLET_BZ_RESTORED|")]
        self.assertEqual(len(restored), 1)
        self.assertIn("class=none;", restored[0])
        self.assertIn("war_club=0;", restored[0])
        self.assertIn("brawler=0;", restored[0])
        self.assertNotIn("pap_war_club", restored[0])
        self.assertIn("melee_slot=knife", restored[0])


class TestVisualTourAnalyzer(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out_dir = Path(directory.name)

    def make_tour(self, slug: str, phases: Sequence[str], frozen_phases: tuple[str, ...] = ()):
        log = ["Loading fastfile 'mod'"]
        frames = []
        for index, phase in enumerate(phases):
            game_time = 2000 + index * 1000
            log.append(f"dvar set bz_event BZ_EVENT|VISUAL_TOUR_PHASE|phase={phase};t={game_time}")
            path = self.out_dir / f"{phase}.png"
            img = b"fixed screenshot" if phase in frozen_phases else phase.encode("ascii")
            path.write_bytes(img)
            frames.append(verifier.CapturedFrame(phase, path, hashlib.sha256(img).hexdigest(), game_time))
        log.append(f"BZ_EVENT|VISUAL_TOUR_DONE|map=nazi_zombie_{slug};phases={len(phases)}")
        return "\n".join(log), frames

    def test_accepts_all_twenty_four_factory_capture_phases(self) -> None:
        self.assertEqual(verifier.expected_visual_phases("factory"), FACTORY_VISUAL_PHASES)
        self.assertEqual(sum(len(verifier.expected_visual_phases(slug)) for slug in verifier.MAP_SLUGS), 36)
        log, frames = self.make_tour("factory", FACTORY_VISUAL_PHASES)
        _, errors = verifier.analyze_visual_tour_result(log, frames)
        self.assertEqual(errors, [])

    def test_accepts_four_station_phases_on_other_stock_maps(self) -> None:
        for slug in ("prototype", "sumpf"):
            with self.subTest(map=slug):
                phases = [
                    f"{slug}_perks_prompt",
                    f"{slug}_class_prompt",
                    f"{slug}_arsenal_prompt",
                    f"{slug}_pap_prompt",
                ]
                log, frames = self.make_tour(slug, phases)
                _, errors = verifier.analyze_visual_tour_result(log, frames)
                self.assertEqual(errors, [])

    def test_accepts_four_station_phases_on_verruckt(self) -> None:
        self.assertEqual(verifier.expected_visual_phases("asylum"), ASYLUM_VISUAL_PHASES)
        log, frames = self.make_tour("asylum", ASYLUM_VISUAL_PHASES)
        _, errors = verifier.analyze_visual_tour_result(log, frames)
        self.assertEqual(errors, [])

    def test_rejects_verruckt_tour_without_pack_a_punch(self) -> None:
        log, frames = self.make_tour("asylum", ASYLUM_VISUAL_PHASES[:3])
        _, errors = verifier.analyze_visual_tour_result(log, frames)
        self.assertTrue(any("Expected 4 phases" in error for error in errors), errors)
        self.assertTrue(any("asylum_pap_prompt" in error for error in errors), errors)

    def test_rejects_frozen_verruckt_frames(self) -> None:
        for frozen_phases, expected in (
            (ASYLUM_VISUAL_PHASES, "all captured frames"),
            (("asylum_class_prompt", "asylum_arsenal_prompt"), "asylum_arsenal_prompt"),
            (("asylum_perks_prompt", "asylum_pap_prompt"), "asylum_pap_prompt"),
        ):
            with self.subTest(frozen_phases=frozen_phases):
                log, frames = self.make_tour("asylum", ASYLUM_VISUAL_PHASES, frozen_phases)
                _, errors = verifier.analyze_visual_tour_result(log, frames)
                self.assertTrue(any("frozen" in error and expected in error for error in errors), errors)

    def test_rejects_frozen_portal_frames_or_station_menus_in_an_otherwise_moving_tour(self) -> None:
        for frozen_phases, expected in (
            (("portal_active", "portal_post"), "portal_active, portal_post"),
            (("menu_perks", "menu_class"), "menu_perks, menu_class"),
            (
                ("menu_perks", "menu_class", "menu_arsenal", "menu_pap"),
                "menu_perks, menu_class, menu_arsenal, menu_pap",
            ),
        ):
            with self.subTest(frozen_phases=frozen_phases):
                log, frames = self.make_tour("factory", FACTORY_VISUAL_PHASES, frozen_phases)
                _, errors = verifier.analyze_visual_tour_result(log, frames)
                self.assertTrue(any("frozen" in error and expected in error for error in errors), errors)

    def test_rejects_pixel_identical_station_pngs_with_different_metadata_chunks(self) -> None:
        import struct
        import zlib

        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        def make_png(red: int, stamp: str) -> bytes:
            ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
            return (
                b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", ihdr)
                + chunk(b"tEXt", f"date:create\x00{stamp}".encode("ascii"))
                + chunk(b"IDAT", zlib.compress(bytes((0, red, 0, 0))))
                + chunk(b"IEND", b"")
            )

        log = ["Loading fastfile 'mod'"]
        frames = []
        for idx, phase in enumerate(FACTORY_VISUAL_PHASES):
            t_ms = 2000 + idx * 1000
            log.append(f"dvar set bz_event BZ_EVENT|VISUAL_TOUR_PHASE|phase={phase};t={t_ms}")
            red = 250 if phase in ("menu_perks", "menu_class") else idx
            img = make_png(red, f"2026-11-24T12:00:{idx:02d}+00:00")
            path = self.out_dir / f"meta_{phase}.png"
            path.write_bytes(img)
            frames.append(verifier.CapturedFrame(phase, path, hashlib.sha256(img).hexdigest(), t_ms))
        log.append(f"BZ_EVENT|VISUAL_TOUR_DONE|map=nazi_zombie_factory;phases={len(FACTORY_VISUAL_PHASES)}")

        _, errors = verifier.analyze_visual_tour_result("\n".join(log), frames)
        self.assertTrue(any("menu_perks, menu_class" in error for error in errors), errors)

    def test_rejects_missing_phase_empty_png_and_missing_done(self) -> None:
        phases = [
            "sumpf_perks_prompt",
            "sumpf_class_prompt",
            "sumpf_arsenal_prompt",
            "sumpf_pap_prompt",
        ]
        log, frames = self.make_tour("sumpf", phases)
        frames[0].path.write_bytes(b"")
        _, errors = verifier.analyze_visual_tour_result(log, frames[:3])
        self.assertTrue(any("sumpf_pap_prompt" in error for error in errors), errors)
        self.assertTrue(any("empty" in error for error in errors), errors)
        _, errors = verifier.analyze_visual_tour_result(log.replace("VISUAL_TOUR_DONE", "IGNORED"), frames)
        self.assertTrue(any("VISUAL_TOUR_DONE" in error for error in errors), errors)

    def test_all_analyzers_reject_engine_errors(self) -> None:
        phases = [
            "prototype_perks_prompt",
            "prototype_class_prompt",
            "prototype_arsenal_prompt",
            "prototype_pap_prompt",
        ]
        visual_log, frames = self.make_tour("prototype", phases)
        for suffix in ("Error: script runtime error", "Exceeded limit of 400 'fx' assets", "Fatal error"):
            with self.subTest(error=suffix):
                for result in (
                    verifier.analyze_bz_coop_selftest_log(COOP_LOG + "\n" + suffix),
                    verifier.analyze_enhanced_gauntlet_log(GAUNTLET_LOG + "\n" + suffix),
                    verifier.analyze_visual_tour_result(visual_log + "\n" + suffix, frames),
                ):
                    self.assertTrue(any(suffix in error for error in result[1]), result[1])

    def test_capture_visuals_alias_and_missing_dialog_responder_error(self) -> None:
        import builtins
        from threading import Event

        with patch.object(verifier.shutil, "which", return_value=None), patch.object(
            verifier.importlib.util, "find_spec", return_value=None
        ):
            with self.assertRaises(RuntimeError):
                verifier.require_dialog_responder()

        real_import = builtins.__import__

        def block_xlib(name, *args, **kwargs):
            if name.split(".")[0] == "Xlib":
                raise ImportError(name)
            return real_import(name, *args, **kwargs)

        with patch.object(verifier.shutil, "which", return_value=None), patch(
            "builtins.__import__", side_effect=block_xlib
        ):
            with self.assertRaises(RuntimeError):
                verifier.dismiss_optimal_settings(":121", Event())

        # Verify --capture-visuals is accepted by CLI argparse (fails at preflight, not exit code 2).
        with patch.object(verifier.shutil, "which", return_value=None):
            with self.assertRaises(SystemExit) as ctx:
                verifier.main(["--capture-visuals", "/tmp/unused_bz_visuals"])
            self.assertEqual(ctx.exception.code, 1)

    def test_busy_linker_lease_is_reported_as_an_error(self) -> None:
        busy = verifier.build_mod.harness_lease.LeaseBusy("Another build is running; pid=7")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            verifier.harness.appdata_for(root).mkdir(parents=True)
            (root / "proton").touch()
            err = io.StringIO()
            with (
                patch.object(verifier.shutil, "which", return_value="/usr/bin/tool"),
                patch.object(verifier, "require_dialog_responder"),
                patch.object(verifier.build_mod, "build_and_optionally_deploy", side_effect=busy),
                patch.object(verifier.smoke_verify, "start_virtual_display") as display,
                contextlib.redirect_stderr(err),
                self.assertRaises(SystemExit) as ctx,
            ):
                verifier.main([f"--playtest-prefix={root}", f"--proton={root / 'proton'}", f"--out-dir={root / 'out'}"])
            self.assertEqual(ctx.exception.code, 1)
            self.assertIn("ERROR: Another build is running; pid=7", err.getvalue())
            display.assert_not_called()


class TestVisualCapture(unittest.TestCase):
    def test_tails_complete_phase_lines_once_and_captures_from_the_requested_display(self) -> None:
        first = "BZ_EVENT|VISUAL_TOUR_PHASE|phase=prototype_arsenal_prompt;t=2500"
        second = "BZ_EVENT|VISUAL_TOUR_PHASE|phase=prototype_pap_prompt;t=4000"

        def fake_import(cmd, *, env, **_):
            self.assertEqual(env["DISPLAY"], ":121")
            self.assertEqual(cmd[:3], ["import", "-window", "root"])
            Path(cmd[-1]).write_bytes(Path(cmd[-1]).stem.encode("ascii"))

        with TemporaryDirectory() as directory, patch.object(
            verifier.subprocess, "run", side_effect=fake_import,
        ) as run:
            capture = verifier.VisualCapture("prototype", Path(directory), 121)
            capture(first)
            self.assertEqual(run.call_count, 0)
            capture(f"{first}\n")
            self.assertEqual(run.call_count, 1)
            capture(f"{first}\n{first}\n{second}\n")
            self.assertEqual(run.call_count, 2)
            self.assertEqual(
                [(frame.phase, frame.game_t_ms) for frame in capture.frames],
                [("prototype_arsenal_prompt", 2500), ("prototype_pap_prompt", 4000)],
            )
            self.assertEqual(capture.errors, [])


class TestLiveHookGates(unittest.TestCase):
    HOOKS = {
        "bz_test_selftest": "bz_run_p1_selftest",
        "bz_test_p2_selftest": "bz_run_p2_selftest",
        "bz_test_coop_selftest": "bz_run_coop_selftest",
        "bz_test_visual_tour": "bz_run_visual_tour",
        "bz_test_gauntlet_seed": "bz_run_gauntlet_seed",
    }

    def test_init_threads_only_the_explicitly_enabled_scenario(self) -> None:
        for dvar, expected_thread in self.HOOKS.items():
            for bz_enabled, value in (("0", "1"), ("1", ""), ("1", "2"), ("1", "1")):
                with self.subTest(dvar=dvar, enabled=bz_enabled, value=value):
                    dvars = FakeDvarStore()
                    dvars.set("bz_enabled", bz_enabled)
                    # Classic Mode has gauntlet_enabled=0 and bz_enabled=0; unified Gauntlet
                    # (gauntlet_enabled=1) always enables Enhanced Mode (ADR-0006).
                    dvars.set("gauntlet_enabled", "1" if (dvar == "bz_test_gauntlet_seed" and bz_enabled == "1") else "0")
                    dvars.set(dvar, value)
                    runtime = BzGscRuntime(REPO_ROOT / "mod", dvars)
                    runtime.level.set_field("script", "nazi_zombie_prototype")
                    runtime.call(BZ_HOOKS_MOD, "bz_init")
                    launched = [name for _, name, _ in runtime._threads if name in self.HOOKS.values()]
                    self.assertEqual(launched, [expected_thread] if (bz_enabled, value) == ("1", "1") else [])

    def test_selftest_dispatcher_is_a_noop_in_classic_mode(self) -> None:
        dvars = FakeDvarStore()
        dvars.set("gauntlet_enabled", "0")
        dvars.set("bz_enabled", "0")
        for dvar in self.HOOKS:
            dvars.set(dvar, "1")
        runtime = BzGscRuntime(REPO_ROOT / "mod", dvars)
        runtime.level.set_field("script", "nazi_zombie_prototype")
        runtime.call(BZ_SELFTEST_MOD, "bz_selftest_start_enabled")
        self.assertEqual(runtime._threads, [])

    def test_seed_requires_enhanced_gauntlet_on_nacht(self) -> None:
        for slug, gauntlet in (("prototype", "0"), ("factory", "0"), ("asylum", "1"), ("sumpf", "1")):
            with self.subTest(map=slug, gauntlet=gauntlet):
                dvars = FakeDvarStore()
                dvars.set("bz_enabled", "1")
                dvars.set("gauntlet_enabled", gauntlet)
                dvars.set("bz_test_gauntlet_seed", "1")
                runtime = BzGscRuntime(REPO_ROOT / "mod", dvars)
                runtime.level.set_field("script", f"nazi_zombie_{slug}")
                runtime.call(BZ_HOOKS_MOD, "bz_init")
                self.assertNotIn("bz_run_gauntlet_seed", [name for _, name, _ in runtime._threads])

        dvars = FakeDvarStore()
        dvars.set("bz_enabled", "1")
        dvars.set("gauntlet_enabled", "1")
        dvars.set("bz_test_gauntlet_seed", "1")
        runtime = BzGscRuntime(REPO_ROOT / "mod", dvars)
        runtime.level.set_field("script", "nazi_zombie_factory")
        runtime.call(BZ_HOOKS_MOD, "bz_init")
        self.assertIn("bz_run_gauntlet_seed", [name for _, name, _ in runtime._threads])

    def test_seed_loadout_populates_real_bridge_records(self) -> None:
        dvars = FakeDvarStore()
        for name in ("bz_enabled", "bz_test_gauntlet_seed", "gauntlet_enabled",
                     "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled", "bz_elements_enabled"):
            dvars.set(name, "1")
        runtime = BzGscRuntime(REPO_ROOT / "mod", dvars)
        runtime.level.set_field("script", "nazi_zombie_prototype")
        host = FakeEntity("Host", ent_num=0)
        host.set_field("gauntlet_points_applied", True)
        runtime.players.append(host)
        runtime.call(BZ_HOOKS_MOD, "bz_init")
        runtime.call(BZ_HOOKS_MOD, "bz_on_player_spawned", host)
        dvars.set("gauntlet_cycle", "1")
        runtime.call(BZ_SELFTEST_MOD, "bz_run_gauntlet_seed")

        bridge = r"maps\_bz_gauntlet_bridge"
        self.assertEqual(runtime.call(bridge, "encode_perm_record", host), "titan|wc|war_club")
        self.assertEqual(runtime.call(bridge, "encode_perks_record", host), "su,mk|-|-")
        self.assertEqual(runtime.call(bridge, "encode_weapons_record", host), "ac:2,cr:0")
        self.assertTrue(runtime.call(r"maps\_bz_state", "bz_state_owns_war_club", host))
        self.assertTrue({"bz_acid_sprayer_pap2", "bz_cryo_cannon"}.issubset(host.weapons))
        self.assertTrue(runtime.call(r"maps\_bz_state", "bz_state_is_weapon_double_pap", host, "bz_acid_sprayer_pap2"))
        self.assertIn("BZ_EVENT|GAUNTLET_BZ_SEEDED|map=nazi_zombie_prototype;class=titan;weapons=2",
                      runtime.emitted_events)

    def test_wrapped_nacht_wipes_after_normal_restore_without_reseeding(self) -> None:
        dvars = FakeDvarStore()
        for name in ("bz_enabled", "bz_test_gauntlet_seed", "gauntlet_enabled",
                     "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled", "bz_elements_enabled"):
            dvars.set(name, "1")
        dvars.set("gauntlet_cycle", "2")
        runtime = BzGscRuntime(REPO_ROOT / "mod", dvars)
        runtime.level.set_field("script", "nazi_zombie_prototype")
        host = FakeEntity("Host", ent_num=0)
        runtime.players.append(host)
        runtime.call(BZ_HOOKS_MOD, "bz_init")
        runtime.call(BZ_HOOKS_MOD, "bz_on_player_spawned", host)
        host.set_field("gauntlet_points_applied", True)
        host.set_field("score", 1234)

        runtime.call(BZ_SELFTEST_MOD, "bz_run_gauntlet_seed")
        self.assertFalse(any(name == "bz_run_gauntlet_wipe" for _, name, _ in runtime._threads))
        self.assertFalse(any("GAUNTLET_BZ_SEEDED" in event for event in runtime.emitted_events))

        host.set_field("gauntlet_bz_restored", True)
        runtime.call(BZ_SELFTEST_MOD, "bz_run_gauntlet_seed")
        self.assertIn((host, "bz_run_gauntlet_wipe", []), runtime._threads)
        self.assertEqual(host.get_field("score"), 1234)
        self.assertFalse(any("GAUNTLET_BZ_SEEDED" in event for event in runtime.emitted_events))

    def test_stock_spawn_dependency_is_gated_and_factory_only(self) -> None:
        source = b'main()\n{\n\tmaps\\_zombiemode::main("spawners");\n}\n'
        for slug in ("factory", "sumpf"):
            patched = verifier.build_mod.inject_map_hooks(
                source, f"nazi_zombie_{slug}", rewire_dogs_module=f"_zombiemode_dogs_bz_{slug}",
            ).decode("ascii")
            with self.subTest(map=slug):
                if slug == "factory":
                    self.assertIn(
                        'if ( maps\\_bz_hooks::bz_enabled() && maps\\_bz_test_seam::bz_test_coop_selftest() ) '
                        '{ level.bz_test_coop_spawn_dog = maps\\_zombiemode_dogs_bz_factory::special_dog_spawn; }',
                        patched,
                    )
                else:
                    self.assertNotIn("bz_test_coop_spawn_dog", patched)

    def test_waw17_selftests_keep_waits_in_child_threads_and_teleport_only_players(self) -> None:
        mod_root = REPO_ROOT / "mod"
        path = mod_root / "maps" / "_bz_selftest.gsc"
        source = path.read_text(encoding="ascii")
        runtime = BzGscRuntime(mod_root)
        runtime.load_module(BZ_SELFTEST_MOD)
        code = re.sub(r"//[^\n]*", "", source)
        self.assertNotRegex(code, r"\b(?:foreach|NotifyOnCommand)\b")
        self.assertEqual(set(re.findall(r"\b(\w+)\s+SetOrigin\s*\(", code)), {"p"})

        for match in re.finditer(r"^(bz_(?:test_\w+|run_\w+))\([^\n]*\)\n\{(.*?)^\}", code, re.M | re.S):
            name, body = match.groups()
            if name in self.HOOKS.values():
                self.assertRegex(code, rf"level thread {name}\(\);")
                # P1 and P2 invoke end-game cleanup before emitting their final results.
                if name in ("bz_run_coop_selftest", "bz_run_visual_tour", "bz_run_gauntlet_seed"):
                    self.assertIn('level endon( "end_game" );', body)
            elif name.startswith("bz_test_"):
                self.assertNotRegex(body, r"\b(?:wait|waittill|endon)\(")

    def test_enhanced_gauntlet_uses_map_launch_and_bz_scenarios_use_devmap(self) -> None:
        source = (REPO_ROOT / "scripts" / "verify_bz_coop_and_visuals.py").read_text(encoding="utf-8")
        self.assertIn('launch_cmd="+map" if gauntlet else "+devmap"', source)
        p1_source = (REPO_ROOT / "scripts" / "verify_base_zombies_p1.py").read_text(encoding="utf-8")
        self.assertIn('launch_cmd: str = "+devmap"', p1_source)
        self.assertIn("launch_cmd=launch_cmd", p1_source)
        from waw_harness import session as harness_session

        cmd = harness_session.launch_command(
            proton=Path("/p/proton"), steam_game=Path("/g"), map_name="nazi_zombie_factory",
            dvars=[("bz_enabled", "1")], launch_cmd="+devmap",
        )
        self.assertEqual(cmd[-2:], ["+devmap", "nazi_zombie_factory"])
        self.assertEqual(cmd[cmd.index("bz_enabled") - 1 : cmd.index("bz_enabled") + 2], ["+set", "bz_enabled", "1"])

    def test_visual_tour_analyzer_enforces_station_audit_and_inspect_extra_frames(self) -> None:
        with TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            phases = verifier.expected_visual_phases("prototype")
            extra_phases = verifier.expected_inspect_extra_phases("prototype")
            frames = []
            lines = []
            for idx, phase in enumerate((*phases, *extra_phases)):
                t_ms = 1000 + idx * 500
                p = out_dir / f"{phase}.png"
                raw = f"unique-frame-payload-{idx}-{phase}".encode("ascii")
                p.write_bytes(raw)
                frames.append(verifier.CapturedFrame(phase, p, hashlib.sha256(raw).hexdigest(), t_ms))
                lines.append(f"BZ_EVENT|VISUAL_TOUR_PHASE|phase={phase};t={t_ms}")
            audit_lines = [
                "BZ_EVENT|STATION_AUDIT|station=prototype_perks;x=-188;y=330;z=1;back_dist=13;floor_delta=0;skirt_gap=0;misses=0",
                "BZ_EVENT|STATION_AUDIT|station=prototype_class;x=-192;y=92;z=1;back_dist=15;floor_delta=0;skirt_gap=0;misses=0",
                "BZ_EVENT|STATION_AUDIT|station=prototype_arsenal;x=66;y=562;z=1;back_dist=16;floor_delta=1;skirt_gap=1;misses=0",
                "BZ_EVENT|STATION_AUDIT|station=prototype_pap;x=-144;y=561;z=1;back_dist=17;floor_delta=0;skirt_gap=0;misses=0",
            ]
            done_line = f"BZ_EVENT|VISUAL_TOUR_DONE|map=nazi_zombie_prototype;phases={len(phases)}"
            ok_log = "\n".join(("Loading fastfile mod", *audit_lines, *lines, done_line))
            _, ok_errs = verifier.analyze_visual_tour_result(ok_log, frames, inspect_extra=True)
            self.assertEqual(ok_errs, [])

            # Missing extra oblique frames must FAIL when inspect_extra=True (A15/S4/F5)
            _, missing_extra_errs = verifier.analyze_visual_tour_result(
                ok_log, frames[: len(phases)], inspect_extra=True
            )
            self.assertTrue(any("Missing captured frame for prototype_perks_oblique" in e for e in missing_extra_errs))

            # Excessive floor_delta (>2u) must FAIL (O22/F22/S4)
            bad_floor_log = ok_log.replace("floor_delta=0;skirt_gap=0;misses=0", "floor_delta=6;skirt_gap=6;misses=0", 1)
            _, bad_floor_errs = verifier.analyze_visual_tour_result(bad_floor_log, frames, inspect_extra=True)
            self.assertTrue(any("floor_delta=6 exceeds 2u cap" in e for e in bad_floor_errs))

            # Stripping skirt_gap or misses must FAIL rather than defaulting to zero (S4)
            stripped_log = ok_log.replace(";skirt_gap=0;misses=0", "")
            _, stripped_errs = verifier.analyze_visual_tour_result(stripped_log, frames, inspect_extra=True)
            self.assertTrue(any("Missing required STATION_AUDIT field(s) skirt_gap, misses" in e for e in stripped_errs), stripped_errs)

            # Failing WAR_CLUB_MELEE_CYCLE must FAIL factory analyzer (A12/S12)
            f_phases = verifier.expected_visual_phases("factory")
            f_extra = verifier.expected_inspect_extra_phases("factory")
            f_frames, f_lines = [], []
            for idx, phase in enumerate((*f_phases, *f_extra)):
                t_ms = 2000 + idx * 500
                p = out_dir / f"f_{phase}.png"
                raw = f"factory-payload-{idx}-{phase}".encode("ascii")
                p.write_bytes(raw)
                f_frames.append(verifier.CapturedFrame(phase, p, hashlib.sha256(raw).hexdigest(), t_ms))
                f_lines.append(f"BZ_EVENT|VISUAL_TOUR_PHASE|phase={phase};t={t_ms}")
            f_audits = [
                "BZ_EVENT|STATION_AUDIT|station=factory_perks;x=-293;y=-140;z=-2;back_dist=13;floor_delta=0;skirt_gap=0;misses=0",
                "BZ_EVENT|STATION_AUDIT|station=factory_class;x=365;y=455;z=61;back_dist=14;floor_delta=2;skirt_gap=1;misses=0",
                "BZ_EVENT|STATION_AUDIT|station=factory_arsenal;x=-1100;y=-625;z=67;back_dist=15;floor_delta=0;skirt_gap=0;misses=0",
            ]
            f_done = f"BZ_EVENT|VISUAL_TOUR_DONE|map=nazi_zombie_factory;phases={len(f_phases)}"
            f_ok = "\n".join(("Loading fastfile mod", *f_audits, "BZ_EVENT|WAR_CLUB_MELEE_CYCLE|raised=1;smash_ok=1;restored=1", *f_lines, f_done))
            _, f_ok_errs = verifier.analyze_visual_tour_result(f_ok, f_frames, inspect_extra=True)
            self.assertEqual(f_ok_errs, [])

            f_bad_wc = f_ok.replace("raised=1;smash_ok=1;restored=1", "raised=0;smash_ok=0;restored=0")
            _, f_bad_errs = verifier.analyze_visual_tour_result(f_bad_wc, f_frames, inspect_extra=True)
            self.assertTrue(any("WAR_CLUB_MELEE_CYCLE failed check raised=0" in e for e in f_bad_errs), f_bad_errs)
            self.assertTrue(any("WAR_CLUB_MELEE_CYCLE failed check restored=0" in e for e in f_bad_errs), f_bad_errs)

            # Solid-black 16x16 PNG & duplicate station frames on sumpf/prototype must FAIL (F32/A/O/S)
            import struct
            import zlib

            def _make_solid_png(w: int, h: int, rgb: tuple[int, int, int]) -> bytes:
                def _ch(kind: bytes, data: bytes) -> bytes:
                    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
                ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
                raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
                return b"\x89PNG\r\n\x1a\n" + _ch(b"IHDR", ihdr) + _ch(b"IDAT", zlib.compress(raw)) + _ch(b"IEND", b"")

            black_png = _make_solid_png(16, 16, (0, 0, 0))
            blank_path = out_dir / "blank_perks.png"
            blank_path.write_bytes(black_png)
            bad_frames = list(frames)
            bad_frames[0] = verifier.CapturedFrame(
                frames[0].phase, blank_path, hashlib.sha256(black_png).hexdigest(), frames[0].game_t_ms
            )
            _, blank_errs = verifier.analyze_visual_tour_result(ok_log, bad_frames, inspect_extra=True)
            self.assertTrue(any("is blank/uniform" in e for e in blank_errs), blank_errs)

            # ImageMagick 1-bit bilevel all-black PNG (color_type=0, bit_depth=1) must ALSO fail blank check!
            bilevel_ihdr = struct.pack(">IIBBBBB", 16, 16, 1, 0, 0, 0, 0)
            bilevel_raw = b"".join(b"\x00\x00\x00" for _ in range(16))
            def _ch2(kind: bytes, data: bytes) -> bytes:
                return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
            bilevel_black = b"\x89PNG\r\n\x1a\n" + _ch2(b"IHDR", bilevel_ihdr) + _ch2(b"IDAT", zlib.compress(bilevel_raw)) + _ch2(b"IEND", b"")
            bilevel_path = out_dir / "bilevel_blank.png"
            bilevel_path.write_bytes(bilevel_black)
            bad_bilevel = list(frames)
            bad_bilevel[0] = verifier.CapturedFrame(
                frames[0].phase, bilevel_path, hashlib.sha256(bilevel_black).hexdigest(), frames[0].game_t_ms
            )
            _, bilevel_errs = verifier.analyze_visual_tour_result(ok_log, bad_bilevel, inspect_extra=True)
            self.assertTrue(any("is blank/uniform" in e for e in bilevel_errs), bilevel_errs)

            # Full-height (>128 rows!) near-black fade-in (max channel 5/255) & uniform (4,4,4) PNGs must ALSO fail (S16/A)!
            dim_ihdr = struct.pack(">IIBBBBB", 16, 200, 8, 2, 0, 0, 0)
            dim_raw = b"".join(
                b"\x00" + bytes((y % 6, (y + 2) % 6, (y + 4) % 6)) * 16 for y in range(200)
            )
            dim_png = b"\x89PNG\r\n\x1a\n" + _ch2(b"IHDR", dim_ihdr) + _ch2(b"IDAT", zlib.compress(dim_raw)) + _ch2(b"IEND", b"")
            dim_path = out_dir / "dim_fade_200.png"
            dim_path.write_bytes(dim_png)
            bad_dim = list(frames)
            bad_dim[0] = verifier.CapturedFrame(
                frames[0].phase, dim_path, hashlib.sha256(dim_png).hexdigest(), frames[0].game_t_ms
            )
            _, dim_errs = verifier.analyze_visual_tour_result(ok_log, bad_dim, inspect_extra=True)
            self.assertTrue(any("is blank/uniform" in e for e in dim_errs), dim_errs)

            # Uniform RGB(4,4,4) 200-row Sub-filtered PNG must ALSO fail!
            uni_raw = b"".join(b"\x01\x04\x04\x04" + b"\x00" * (15 * 3) for _ in range(200))
            uni_png = b"\x89PNG\r\n\x1a\n" + _ch2(b"IHDR", dim_ihdr) + _ch2(b"IDAT", zlib.compress(uni_raw)) + _ch2(b"IEND", b"")
            uni_path = out_dir / "uniform_4_200.png"
            uni_path.write_bytes(uni_png)
            bad_uni = list(frames)
            bad_uni[0] = verifier.CapturedFrame(
                frames[0].phase, uni_path, hashlib.sha256(uni_png).hexdigest(), frames[0].game_t_ms
            )
            _, uni_errs = verifier.analyze_visual_tour_result(ok_log, bad_uni, inspect_extra=True)
            self.assertTrue(any("is blank/uniform" in e for e in uni_errs), uni_errs)

            # Bright content on non-strided columns (e.g. black every 20th col, white between) must NOT false-fail!
            stripe_ihdr = struct.pack(">IIBBBBB", 1280, 16, 8, 2, 0, 0, 0)
            stripe_row = b"\x00" + b"".join(
                (b"\x00\x00\x00" if (x % 20 == 0) else b"\xff\xff\xff") for x in range(1280)
            )
            stripe_raw = b"".join(b"\x00" + b"\x00\x00\x00" * 1280 for _ in range(8)) + stripe_row * 8
            stripe_png = b"\x89PNG\r\n\x1a\n" + _ch2(b"IHDR", stripe_ihdr) + _ch2(b"IDAT", zlib.compress(stripe_raw)) + _ch2(b"IEND", b"")
            self.assertFalse(verifier._is_blank_or_uniform_png(stripe_png))

            # Grayscale+alpha (color_type=4) black/dim frames must ignore alpha variation & alpha brightness!
            ga_ihdr = struct.pack(">IIBBBBB", 16, 16, 8, 4, 0, 0, 0)
            ga_black_var_alpha = b"".join(
                b"\x00" + b"".join(bytes((0, (x * 17 + y) & 0xFF)) for x in range(16)) for y in range(16)
            )
            ga_black_png = b"\x89PNG\r\n\x1a\n" + _ch2(b"IHDR", ga_ihdr) + _ch2(b"IDAT", zlib.compress(ga_black_var_alpha)) + _ch2(b"IEND", b"")
            self.assertTrue(verifier._is_blank_or_uniform_png(ga_black_png))
            ga_dim_opaque = b"".join(
                b"\x00" + b"".join(bytes((x % 6, 255)) for x in range(16)) for y in range(16)
            )
            ga_dim_png = b"\x89PNG\r\n\x1a\n" + _ch2(b"IHDR", ga_ihdr) + _ch2(b"IDAT", zlib.compress(ga_dim_opaque)) + _ch2(b"IEND", b"")
            self.assertTrue(verifier._is_blank_or_uniform_png(ga_dim_png))

            dup_frames = list(frames)
            dup_frames[1] = verifier.CapturedFrame(
                frames[1].phase, frames[0].path, frames[0].sha256, frames[1].game_t_ms
            )
            _, dup_errs = verifier.analyze_visual_tour_result(ok_log, dup_frames, inspect_extra=True)
            self.assertTrue(any("duplicate prototype station frames" in e for e in dup_errs), dup_errs)
