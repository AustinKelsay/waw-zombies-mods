"""WaW 1.7 MAX_PRECACHE_ENTRIES simulator and the per-root precache-stack build audit (#426, #107).

The model in ``scripts/precache_stack.py`` reproduces all ten 2026-11-24 diagnosis boots (Der Riese
overflowed at ``maps/_vehicle`` = 1038, Shi No Numa at 1037). These tests pin its rules on synthetic graphs;
the staged-build test runs where the stock zones are installed (``plebdev-ultra``).
"""

from __future__ import annotations

import shutil
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_audit  # noqa: E402
import build_mod  # noqa: E402
import precache_stack as ps  # noqa: E402

SCRATCH = REPO_ROOT / ".test-scratch" / "precache_stack"


def refs(target: str, n: int, func: str = "f") -> str:
    """``n`` calls to ``target::func`` inside one function body."""
    path = target.replace("/", "\\")
    return "main()\n{\n" + "".join(f"\t{path}::{func}();\n" for _ in range(n)) + "}\n"


def run(files: dict[str, str], roots=("maps/root",), limit: int = ps.LIMIT) -> ps.SimResult:
    return ps.Simulator(files, limit).run(roots)


class ParseRules(unittest.TestCase):
    def test_every_occurrence_counts_and_duplicates_are_not_merged(self) -> None:
        self.assertEqual(ps.parse(refs("maps/_a", 5)).cost, 5)
        self.assertEqual(ps.parse(refs("maps/_a", 2) + refs("maps/_b", 3)).cost, 5)

    def test_includes_count(self) -> None:
        p = ps.parse("#include maps\\_utility;\n#include common_scripts\\utility;\n" + refs("maps/_a", 1))
        self.assertEqual(p.includes, ("maps/_utility", "common_scripts/utility"))
        self.assertEqual(p.cost, 3)

    def test_comments_strings_and_local_pointers_cost_nothing(self) -> None:
        src = (
            "// maps\\_a::f();\n/* maps\\_a::f(); #include maps\\_b; */\n"
            "main()\n{\n\tx = \"maps\\\\_a::f\";\n\tlevel.fn = ::local_fn;\n\tthread [[ level.fn ]]();\n}\n"
        )
        self.assertEqual(ps.parse(src).cost, 0)

    def test_dev_block_refs_are_charged_but_not_loaded(self) -> None:
        p = ps.parse("main()\n{\n\t/#\n\tmaps\\_dev::f();\n\t#/\n\tmaps\\_live::f();\n}\n")
        self.assertEqual(p.cost, 2)
        self.assertEqual(p.loads, ["maps/_live"])
        r = run({"maps/root": "main()\n{\n/# maps\\_dev::f(); #/\n}\n", "maps/_dev": refs("maps/_x", 4), "maps/_x": ""})
        self.assertEqual(r.peak, 1)
        self.assertNotIn("maps/_dev", r.loaded_under)

    def test_load_order_is_includes_then_refs_in_source_order(self) -> None:
        p = ps.parse("#include maps\\_inc;\nmain()\n{\n\tmaps\\_b::f();\n\tmaps\\_a::f();\n\tmaps\\_b::g();\n}\n")
        self.assertEqual(p.loads, ["maps/_inc", "maps/_b", "maps/_a", "maps/_b"])


class SimulatorRules(unittest.TestCase):
    def test_charge_is_the_load_stack_depth_not_a_total(self) -> None:
        files = {
            "maps/root": refs("maps/_a", 1) + refs("maps/_b", 1),  # 2
            "maps/_a": refs("maps/_leaf", 300),  # 2 + 300
            "maps/_b": refs("maps/_leaf2", 400),  # 2 + 400 (sibling of _a, not on its stack)
            "maps/_leaf": "",
            "maps/_leaf2": "",
        }
        r = run(files)
        self.assertEqual(r.peak, 402)
        self.assertEqual(r.peak_chain, (("maps/root", 2), ("maps/_b", 400)))

    def test_an_already_loaded_file_costs_zero(self) -> None:
        files = {
            "maps/root": refs("maps/_a", 1) + refs("maps/_b", 1),
            "maps/_a": refs("maps/_shared", 1),
            "maps/_b": refs("maps/_shared", 1),
            "maps/_shared": refs("maps/_leaf", 500),
            "maps/_leaf": "",
        }
        r = run(files)
        # _shared is charged once, under _a (2 + 1 + 500); under _b it is already loaded.
        self.assertEqual(r.peak, 503)
        self.assertEqual([n for n, _ in r.peak_chain], ["maps/root", "maps/_a", "maps/_shared"])

    def test_the_stack_resets_per_root_and_loaded_files_stay_loaded(self) -> None:
        files = {
            "maps/root1": refs("maps/_heavy", 600),
            "maps/root2": refs("maps/_heavy", 600),
            "maps/_heavy": refs("maps/_leaf", 600),
            "maps/_leaf": "",
        }
        r = run(files, roots=("maps/root1", "maps/root2"))
        self.assertEqual(r.peak, 1200)  # root1 > _heavy
        self.assertEqual(r.peak_root, "maps/root1")
        self.assertEqual(r.root_peaks["maps/root2"][0], 600)  # _heavy already loaded: root2 pays only itself
        self.assertEqual(r.loaded_under["maps/_heavy"], "maps/root1")

        alone = run({"maps/r1": refs("maps/_a", 600), "maps/r2": refs("maps/_b", 600), "maps/_a": "", "maps/_b": ""},
                    roots=("maps/r1", "maps/r2"))
        self.assertEqual(alone.peak, 600)  # 600 + 600 across two roots never stacks

    def test_1024_passes_and_1025_fails(self) -> None:
        def graph(total: int) -> dict[str, str]:
            return {"maps/root": refs("maps/_a", 24), "maps/_a": refs("maps/_leaf", total - 24), "maps/_leaf": ""}

        ok = run(graph(1024))
        self.assertEqual(ok.peak, 1024)
        self.assertIsNone(ok.first_fail)
        bad = run(graph(1025))
        self.assertEqual(bad.first_fail[:2], ("maps/_a", 1025))
        self.assertIn("maps/root(24) > maps/_a(1001)", ps.format_chain(bad.first_fail[2]))

    def test_missing_files_are_charged_by_their_loader_only(self) -> None:
        r = run({"maps/root": refs("maps/_absent", 3)})
        self.assertEqual(r.peak, 3)
        self.assertEqual(r.missing, {"maps/_absent"})


class AuditRules(unittest.TestCase):
    MAP = "nazi_zombie_test"

    def stock(self, laststand: str = "") -> dict[str, str]:
        return {
            "maps/_callbacksetup": refs("maps/_load", 1),
            "maps/_load": refs("maps/_laststand", 1),
            "maps/_laststand": laststand,
            f"maps/{self.MAP}": refs("maps/_zombiemode", 1),
            "maps/_zombiemode": "",
        }

    def test_a_staged_stock_root_script_must_not_reference_mod_modules(self) -> None:
        staged = {
            "maps/_laststand": "f()\n{\n\tif ( IsDefined( level.bz_laststand_fn ) ) [[ level.bz_laststand_fn ]]();\n}\n",
            "maps/_zombiemode": refs("maps/_bz_hooks", 1) + refs("maps/_gauntlet_mode", 1),
            "maps/_bz_hooks": "",
            "maps/_gauntlet_mode": "",
        }
        audit = ps.audit_file_sets(staged, {self.MAP: self.stock()})
        self.assertEqual(audit["status"], "pass", audit["findings"])
        self.assertEqual(audit["maps"][self.MAP]["stock_root_staged"], ["maps/_laststand"])

        for target in ("maps/_bz_hooks", "maps/_gauntlet_state", "maps/_bzt_agent"):
            with self.subTest(target=target):
                leaky = dict(staged, **{"maps/_laststand": refs(target, 1)})
                audit = ps.audit_file_sets(leaky, {self.MAP: self.stock()})
                self.assertEqual(audit["status"], "fail")
                self.assertIn(f"staged maps/_laststand loads under stock root maps/_callbacksetup and references {target}",
                              audit["findings"][0])
        # A dev-block reference or an #include counts as a reference too.
        for src in ("main()\n{\n/# maps\\_bz_log::emit(); #/\n}\n", "#include maps\\_gauntlet_log;\n"):
            leaky = dict(staged, **{"maps/_laststand": src})
            self.assertEqual(ps.audit_file_sets(leaky, {self.MAP: self.stock()})["status"], "fail", src)

    def test_a_map_over_896_fails_with_map_root_and_chain(self) -> None:
        staged = {"maps/_zombiemode": refs("maps/_bz_hooks", 1), "maps/_bz_hooks": refs("maps/_leaf", 895),
                  "maps/_leaf": ""}
        audit = ps.audit_file_sets(staged, {self.MAP: self.stock()})
        self.assertEqual(audit["status"], "fail")
        self.assertEqual(audit["maps"][self.MAP]["peak"], 897)
        self.assertEqual(
            audit["findings"],
            [f"{self.MAP}: precache stack peak 897 > 896 (engine limit 1024) under root maps/{self.MAP}: "
             f"maps/{self.MAP}(1) > maps/_zombiemode(1) > maps/_bz_hooks(895)"],
        )
        staged["maps/_bz_hooks"] = refs("maps/_leaf", 894)
        self.assertEqual(ps.audit_file_sets(staged, {self.MAP: self.stock()})["status"], "pass")

    def test_the_build_records_the_audit_and_fails_on_it(self) -> None:
        self.assertEqual(ps.AUDIT_PEAK_MAX, 896)
        self.assertEqual(ps.roots_for("nazi_zombie_factory")[:3],
                         ["codescripts/delete", "codescripts/struct", "maps/_callbacksetup"])
        self.assertEqual(ps.roots_for("nazi_zombie_factory")[-1], "maps/nazi_zombie_factory")
        missing = build_audit.audit_precache_entries(SCRATCH / "none", SCRATCH / "no_game", SCRATCH / "no_tools")
        self.assertEqual(missing["status"], "not_applicable")
        summary = build_audit.audit_failure_summary({
            "forbidden_symbols": {"findings": []}, "zero_fx": {"fx_entries": [], "weapon_fx_outside_stock_set": []},
            "asset_closure": {"missing": []}, "precache_entries": {"findings": ["nazi_zombie_factory: peak 900 ..."]},
        })
        self.assertIn("precache stack: nazi_zombie_factory: peak 900", summary)
        source = (SCRIPTS_DIR / "build_mod.py").read_text(encoding="utf-8")
        locked = source[source.index("def _build_profile_locked("):source.index("out_dir = profile_dist_dir(profile)")]
        self.assertIn('audits["precache_entries"] = build_audit.audit_precache_entries(stage_dir, steam_game, tools_root)', locked)
        self.assertIn('if audits["precache_entries"]["status"] == "fail":', locked)


STEAM_ZONE_DIRS = ps.zone_dirs(build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT)


@unittest.skipUnless(ps.zones_available(STEAM_ZONE_DIRS), "stock map zones not installed")
class StagedBuildAudit(unittest.TestCase):
    """Both profiles staged from the installed zones, on all four maps (#426 acceptance)."""

    @classmethod
    def setUpClass(cls) -> None:
        shutil.rmtree(SCRATCH, ignore_errors=True)
        cls.audits = {
            profile: ps.audit_stage(
                ps.stage_scripts_for_audit(profile, SCRATCH, build_mod.DEFAULT_STEAM_GAME),
                build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT,
            )
            for profile in ("release", "test")
        }

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(SCRATCH, ignore_errors=True)

    def test_every_map_and_profile_peaks_at_or_under_896(self) -> None:
        for profile, audit in self.audits.items():
            self.assertEqual(sorted(audit["maps"]), sorted(ps.STOCK_MAPS))
            for map_name, r in audit["maps"].items():
                with self.subTest(profile=profile, map=map_name):
                    self.assertLessEqual(r["peak"], ps.AUDIT_PEAK_MAX, r["chain"])
                    self.assertLessEqual(r["level_root_peak"], ps.AUDIT_PEAK_MAX, r["level_root_chain"])
            self.assertEqual(audit["status"], "pass", audit["findings"])

    def test_no_staged_script_under_a_stock_root_references_a_mod_module(self) -> None:
        for profile, audit in self.audits.items():
            for map_name, r in audit["maps"].items():
                with self.subTest(profile=profile, map=map_name):
                    self.assertEqual(r["stock_root_leaks"], [])
                    # _laststand (via _collectibles), _callbackglobal and _gameskill compile before maps/<map>.
                    self.assertTrue({"maps/_laststand", "maps/_callbackglobal", "maps/_gameskill"}
                                    <= set(r["stock_root_staged"]), r["stock_root_staged"])
                    self.assertFalse([n for n in r["stock_root_staged"] if ps.MOD_MODULE_RE.search(n)])


if __name__ == "__main__":
    unittest.main()
