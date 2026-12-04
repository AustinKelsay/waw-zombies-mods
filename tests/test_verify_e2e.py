"""Offline unit tests for scripts/verify_e2e.py quality gate orchestrator."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stderr
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import verify_e2e  # noqa: E402


DEFAULT_STAGE_IDS = [
    "offline-tests",
    "build-deploy",
    "classic-gauntlet-smoke",
    "solo-cycle1",
    "solo-cycle2",
    "coop-transition",
    "team-wipe",
    "hud-menus",
    "perk-carryover",
    "base-zombies-p1",
    "base-zombies-p2",
    "base-zombies-p3",
    "bz-coop",
    "enhanced-gauntlet",
]
ALL_STAGE_IDS = [*DEFAULT_STAGE_IDS, "bz-visual-tour"]
LISTED_STAGE_IDS = [*ALL_STAGE_IDS, "scenarios"]


def _make_fake_repo(tmp_dir: Path, existing_scripts: list[str] | None = None) -> Path:
    """Create a minimal fake repository layout with selected scripts present on disk."""
    scripts_to_create = (
        existing_scripts
        if existing_scripts is not None
        else [
            "scripts/build_mod.py",
            "scripts/smoke_verify.py",
            "scripts/verify_cycle1.py",
            "scripts/verify_cycle2.py",
            "scripts/verify_coop.py",
            "scripts/verify_wipe.py",
            "scripts/verify_hud_menus.py",
            "scripts/verify_perks.py",
            "scripts/verify_base_zombies_p1.py",
            "scripts/verify_base_zombies_p2.py",
            "scripts/verify_base_zombies_p3.py",
            "scripts/verify_bz_coop_and_visuals.py",
            "scripts/run_scenarios.py",
        ]
    )
    for rel in scripts_to_create:
        path = tmp_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    return tmp_dir


class TestStagePlanning(unittest.TestCase):
    def test_explicit_retry_budget_is_forwarded_only_to_scenarios(self) -> None:
        stages = verify_e2e.plan_stages(verify_e2e.GateConfig(tier="pr", scenario_retries=2))
        for stage in stages:
            if stage.stage_id == "scenarios":
                index = stage.args.index("--retries")
                self.assertEqual(stage.args[index + 1], "2")
            else:
                self.assertNotIn("--retries", stage.args)

    def test_playtest_prefix_is_forwarded_only_to_live_commands(self) -> None:
        prefix = Path("/test/isolated playtest")
        stages = verify_e2e.plan_stages(verify_e2e.GateConfig(tier="nightly", playtest_prefix=prefix))
        for stage in stages:
            with self.subTest(stage=stage.stage_id):
                if stage.category == "engine":
                    index = stage.args.index("--playtest-prefix")
                    self.assertEqual(stage.args[index + 1], str(prefix))
                else:
                    self.assertNotIn("--playtest-prefix", stage.args)

    def test_default_stage_order_and_exact_commands(self) -> None:
        config = verify_e2e.GateConfig(python_executable="python3")
        planned = verify_e2e.plan_stages(config)
        self.assertEqual([s.stage_id for s in planned], DEFAULT_STAGE_IDS)

        cmds = {s.stage_id: s.build_command("python3") for s in planned}
        self.assertEqual(
            cmds["offline-tests"],
            ["python3", "-m", "unittest", "discover", "-s", "tests", "-v"],
        )
        self.assertEqual(
            cmds["build-deploy"],
            ["python3", "scripts/build_mod.py", "--profile", "test"],  # test build only; Steam deploy is opt-in
        )
        self.assertEqual(
            cmds["classic-gauntlet-smoke"],
            ["python3", "scripts/smoke_verify.py", "--skip-build", "--modes", "0", "1"],
        )
        self.assertEqual(
            cmds["solo-cycle1"],
            ["python3", "scripts/verify_cycle1.py", "--skip-build"],
        )
        self.assertEqual(
            cmds["solo-cycle2"],
            ["python3", "scripts/verify_cycle2.py", "--skip-build"],
        )
        self.assertEqual(
            cmds["coop-transition"],
            ["python3", "scripts/verify_coop.py", "--skip-build"],
        )
        self.assertEqual(
            cmds["team-wipe"],
            ["python3", "scripts/verify_wipe.py", "--skip-build"],
        )
        self.assertEqual(
            cmds["hud-menus"],
            ["python3", "scripts/verify_hud_menus.py", "--skip-build"],
        )
        self.assertEqual(
            cmds["base-zombies-p1"],
            ["python3", "scripts/verify_base_zombies_p1.py", "--skip-build"],
        )
        self.assertEqual(
            cmds["base-zombies-p2"],
            ["python3", "scripts/verify_base_zombies_p2.py", "--skip-build"],
        )
        self.assertEqual(
            cmds["base-zombies-p3"],
            ["python3", "scripts/verify_base_zombies_p3.py", "--skip-build"],
        )
        for stage_id, mode in (("bz-coop", "coop"), ("enhanced-gauntlet", "enhanced-gauntlet")):
            self.assertEqual(
                cmds[stage_id],
                ["python3", "scripts/verify_bz_coop_and_visuals.py", "--skip-build", "--mode", mode],
            )

    def test_offline_only_selects_only_offline_tests(self) -> None:
        planned = verify_e2e.plan_stages(verify_e2e.GateConfig(offline_only=True))
        self.assertEqual([s.stage_id for s in planned], ["offline-tests"])

    def test_playtest_prefix_is_forwarded_to_every_engine_stage(self) -> None:
        prefix = Path("/tmp/private playtest")
        args = verify_e2e.build_parser().parse_args(["--playtest-prefix", str(prefix)])
        self.assertEqual(args.playtest_prefix, prefix)
        planned = verify_e2e.plan_stages(
            verify_e2e.GateConfig(tier="nightly", include_visual_tour=True, playtest_prefix=prefix)
        )
        for stage in planned:
            with self.subTest(stage=stage.stage_id):
                if stage.category == "engine":
                    index = stage.args.index("--playtest-prefix")
                    self.assertEqual(stage.args[index + 1], str(prefix))
                else:
                    self.assertNotIn("--playtest-prefix", stage.args)

    def test_deploy_steam_is_the_only_way_the_gate_writes_the_steam_prefix(self) -> None:
        def build_cmd(config):
            planned = {s.stage_id: s for s in verify_e2e.plan_stages(config)}
            return planned["build-deploy"].build_command("python3")

        self.assertNotIn("--deploy", build_cmd(verify_e2e.GateConfig()))
        self.assertEqual(
            build_cmd(verify_e2e.GateConfig(deploy_steam=True)),
            ["python3", "scripts/build_mod.py", "--profile", "all", "--deploy"],
        )
        self.assertEqual(
            build_cmd(verify_e2e.GateConfig()), ["python3", "scripts/build_mod.py", "--profile", "test"]
        )
        self.assertTrue(verify_e2e.build_parser().parse_args(["--deploy-steam"]).deploy_steam)
        for config in (
            verify_e2e.GateConfig(deploy_steam=True, skip_build=True),
            verify_e2e.GateConfig(deploy_steam=True, only=("hud-menus",)),
        ):
            with self.assertRaisesRegex(ValueError, "--deploy-steam needs the build-deploy stage"):
                verify_e2e.plan_stages(config)

    def test_skip_build_omits_build_deploy_and_keeps_others(self) -> None:
        planned = verify_e2e.plan_stages(verify_e2e.GateConfig(skip_build=True))
        self.assertEqual(
            [s.stage_id for s in planned],
            [sid for sid in DEFAULT_STAGE_IDS if sid != "build-deploy"],
        )

    def test_only_filters_and_preserves_canonical_order(self) -> None:
        planned = verify_e2e.plan_stages(
            verify_e2e.GateConfig(only=("hud-menus", "solo-cycle1", "build-deploy", "solo-cycle1"))
        )
        self.assertEqual(
            [s.stage_id for s in planned],
            ["build-deploy", "solo-cycle1", "hud-menus"],
        )

    def test_only_rejects_unknown_stage_id(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            verify_e2e.plan_stages(verify_e2e.GateConfig(only=("solo-cycle1", "bogus-stage")))
        self.assertIn("bogus-stage", str(ctx.exception))

    def test_conflicting_filters_producing_empty_plan_raises(self) -> None:
        with self.assertRaises(ValueError):
            verify_e2e.plan_stages(
                verify_e2e.GateConfig(offline_only=True, only=("solo-cycle1",))
            )


class TestMissingScriptsHandling(unittest.TestCase):
    def test_strict_mode_fails_cleanly_when_script_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = _make_fake_repo(
                Path(tmp),
                existing_scripts=[
                    "scripts/build_mod.py",
                    "scripts/smoke_verify.py",
                    "scripts/verify_cycle1.py",
                    "scripts/verify_cycle2.py",
                    # coop, wipe, hud missing
                ],
            )
            executed: list[str] = []

            def fake_runner(stage: verify_e2e.StageSpec, cwd: Path) -> verify_e2e.CommandResult:
                executed.append(stage.stage_id)
                return verify_e2e.CommandResult(exit_code=0, output=f"ok {stage.stage_id}\n")

            buf = io.StringIO()
            report = verify_e2e.run_gate(
                verify_e2e.GateConfig(allow_missing_scripts=False),
                repo_root=fake_repo,
                runner=fake_runner,
                stream=buf,
            )

            self.assertEqual(report.status, "FAILED")
            self.assertEqual(report.exit_code, 1)
            # Ran through solo-cycle2, then failed fast on missing coop-transition
            self.assertEqual(
                executed,
                [
                    "offline-tests",
                    "build-deploy",
                    "classic-gauntlet-smoke",
                    "solo-cycle1",
                    "solo-cycle2",
                ],
            )
            by_id = {r.stage_id: r for r in report.results}
            self.assertEqual(by_id["coop-transition"].status, "FAILED")
            self.assertIn("verify_coop.py", by_id["coop-transition"].failure_reason or "")
            self.assertEqual(by_id["team-wipe"].status, "NOT_RUN")
            self.assertEqual(by_id["hud-menus"].status, "NOT_RUN")
            self.assertTrue(
                any("--allow-missing-scripts" in h for h in by_id["coop-transition"].hints)
            )

    def test_allow_missing_scripts_skips_missing_and_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = _make_fake_repo(
                Path(tmp),
                existing_scripts=[
                    "scripts/build_mod.py",
                    "scripts/smoke_verify.py",
                    "scripts/verify_cycle1.py",
                    "scripts/verify_cycle2.py",
                ],
            )
            executed: list[str] = []

            def fake_runner(stage: verify_e2e.StageSpec, cwd: Path) -> verify_e2e.CommandResult:
                executed.append(stage.stage_id)
                return verify_e2e.CommandResult(exit_code=0, output="PASS\n")

            report = verify_e2e.run_gate(
                verify_e2e.GateConfig(allow_missing_scripts=True),
                repo_root=fake_repo,
                runner=fake_runner,
                stream=io.StringIO(),
            )

            self.assertEqual(report.status, "PASSED")
            self.assertEqual(report.exit_code, 0)
            self.assertEqual(
                executed,
                [
                    "offline-tests",
                    "build-deploy",
                    "classic-gauntlet-smoke",
                    "solo-cycle1",
                    "solo-cycle2",
                ],
            )
            by_id = {r.stage_id: r for r in report.results}
            for missing_id in (
                "coop-transition",
                "team-wipe",
                "hud-menus",
                "perk-carryover",
                "base-zombies-p1",
                "base-zombies-p2",
                "base-zombies-p3",
                "bz-coop",
                "enhanced-gauntlet",
            ):
                self.assertEqual(by_id[missing_id].status, "SKIPPED")
                self.assertIn("Missing script", by_id[missing_id].skip_reason or "")
            self.assertEqual(
                report.summary_counts(),
                {"total": 14, "passed": 5, "failed": 0, "skipped": 9, "not_run": 0},
            )


class TestExecutionModes(unittest.TestCase):
    def test_fail_fast_stops_immediately_on_first_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = _make_fake_repo(Path(tmp))
            executed: list[str] = []

            def fake_runner(stage: verify_e2e.StageSpec, cwd: Path) -> verify_e2e.CommandResult:
                executed.append(stage.stage_id)
                if stage.stage_id == "classic-gauntlet-smoke":
                    return verify_e2e.CommandResult(
                        exit_code=1,
                        output="ERROR: Exceeded limit of 400 'fx' assets\n",
                    )
                return verify_e2e.CommandResult(exit_code=0, output="ok\n")

            report = verify_e2e.run_gate(
                verify_e2e.GateConfig(continue_on_error=False),
                repo_root=fake_repo,
                runner=fake_runner,
                stream=io.StringIO(),
            )

            self.assertEqual(report.status, "FAILED")
            self.assertEqual(report.exit_code, 1)
            self.assertEqual(
                executed,
                ["offline-tests", "build-deploy", "classic-gauntlet-smoke"],
            )
            by_id = {r.stage_id: r for r in report.results}
            self.assertEqual(by_id["offline-tests"].status, "PASSED")
            self.assertEqual(by_id["build-deploy"].status, "PASSED")
            self.assertEqual(by_id["classic-gauntlet-smoke"].status, "FAILED")
            self.assertEqual(by_id["solo-cycle1"].status, "NOT_RUN")
            self.assertEqual(by_id["hud-menus"].status, "NOT_RUN")
            self.assertEqual(by_id["perk-carryover"].status, "NOT_RUN")
            self.assertEqual(by_id["base-zombies-p1"].status, "NOT_RUN")
            self.assertEqual(by_id["base-zombies-p2"].status, "NOT_RUN")
            self.assertEqual(
                report.summary_counts(),
                {"total": 14, "passed": 2, "failed": 1, "skipped": 0, "not_run": 11},
            )

    def test_continue_on_error_runs_all_remaining_stages_and_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = _make_fake_repo(Path(tmp))
            executed: list[str] = []

            def fake_runner(stage: verify_e2e.StageSpec, cwd: Path) -> verify_e2e.CommandResult:
                executed.append(stage.stage_id)
                if stage.stage_id in ("solo-cycle1", "team-wipe"):
                    return verify_e2e.CommandResult(
                        exit_code=2,
                        output="******* script compile error *******\n",
                    )
                return verify_e2e.CommandResult(exit_code=0, output="ok\n")

            report = verify_e2e.run_gate(
                verify_e2e.GateConfig(continue_on_error=True),
                repo_root=fake_repo,
                runner=fake_runner,
                stream=io.StringIO(),
            )

            self.assertEqual(report.status, "FAILED")
            self.assertEqual(report.exit_code, 1)
            self.assertEqual(executed, DEFAULT_STAGE_IDS)
            self.assertEqual(
                report.summary_counts(),
                {"total": 14, "passed": 12, "failed": 2, "skipped": 0, "not_run": 0},
            )


class TestReportingAndCLI(unittest.TestCase):
    def test_json_report_schema_and_summary_table_formatting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = _make_fake_repo(Path(tmp))
            report_path = Path(tmp) / "reports" / "e2e_report.json"

            ticks = iter([100.0, 100.0, 101.25, 101.25, 104.75, 104.75])

            def fake_clock() -> float:
                return next(ticks)

            def fake_runner(stage: verify_e2e.StageSpec, cwd: Path) -> verify_e2e.CommandResult:
                if stage.stage_id == "solo-cycle1":
                    return verify_e2e.CommandResult(
                        exit_code=1,
                        output="FileNotFoundError: [Errno 2] No such file or directory: 'Xvfb'\n",
                    )
                return verify_e2e.CommandResult(exit_code=0, output="Ran 42 tests\nOK\n")

            buf = io.StringIO()
            rc = verify_e2e.main(
                [
                    "--only",
                    "offline-tests",
                    "solo-cycle1",
                    "--json-report",
                    str(report_path),
                ],
                repo_root=fake_repo,
                runner=fake_runner,
                stream=buf,
                clock=fake_clock,
            )

            self.assertEqual(rc, 1)
            self.assertTrue(report_path.is_file())

            payload = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema_version"], 2)
            # Every v1 field survives with its meaning; v2 only adds.
            for key in ("status", "exit_code", "started_at", "finished_at", "total_duration_s", "options", "summary", "stages"):
                self.assertIn(key, payload)
            self.assertEqual((payload["tier"], payload["scenarios"], payload["blocked_count"]), (None, [], 0))
            self.assertIsNone(payload["scenario_summary"])
            self.assertEqual(payload["flake_quarantine"]["extra_attempts"], 0)
            self.assertEqual(payload["status"], "FAILED")
            self.assertEqual(payload["exit_code"], 1)
            self.assertIn("started_at", payload)
            self.assertIn("finished_at", payload)
            self.assertIsInstance(payload["total_duration_s"], (int, float))
            self.assertEqual(
                payload["summary"],
                {"total": 2, "passed": 1, "failed": 1, "skipped": 0, "not_run": 0},
            )
            self.assertEqual(len(payload["stages"]), 2)
            self.assertEqual(payload["stages"][0]["stage_id"], "offline-tests")
            self.assertEqual(payload["stages"][0]["status"], "PASSED")
            self.assertAlmostEqual(payload["stages"][0]["duration_s"], 1.25, places=2)
            self.assertEqual(payload["stages"][1]["stage_id"], "solo-cycle1")
            self.assertEqual(payload["stages"][1]["status"], "FAILED")
            self.assertEqual(payload["stages"][1]["exit_code"], 1)
            self.assertAlmostEqual(payload["stages"][1]["duration_s"], 3.5, places=2)
            self.assertTrue(any("Xvfb" in h for h in payload["stages"][1]["hints"]))
            self.assertIn("Xvfb", payload["stages"][1]["output_tail"])

            rendered = buf.getvalue()
            self.assertIn("Zombie Gauntlet E2E Verification Summary", rendered)
            self.assertIn("offline-tests", rendered)
            self.assertIn("PASSED", rendered)
            self.assertIn("solo-cycle1", rendered)
            self.assertIn("FAILED", rendered)
            self.assertIn("Troubleshooting Hints", rendered)
            self.assertIn("Xvfb", rendered)

    def test_list_stages_prints_all_stages_and_exits_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = _make_fake_repo(
                Path(tmp),
                existing_scripts=["scripts/build_mod.py", "scripts/smoke_verify.py"],
            )
            buf = io.StringIO()
            rc = verify_e2e.main(
                ["--list-stages"],
                repo_root=fake_repo,
                stream=buf,
            )
            self.assertEqual(rc, 0)
            output = buf.getvalue()
            stage_lines = [line for line in output.splitlines() if line.split(".", 1)[0].strip().isdigit()]
            self.assertEqual([line.split()[1] for line in stage_lines], LISTED_STAGE_IDS)
            self.assertEqual([line.split()[1] for line in stage_lines if "[optional]" in line], ["bz-visual-tour"])
            self.assertIn("--mode visual-tour --capture-visuals .smoke_logs/bz_coop_and_visuals", stage_lines[-2])
            self.assertIn("scripts/run_scenarios.py --skip-build", stage_lines[-1])
            self.assertIn("--modes 0 1", output)
            self.assertIn("missing", output.lower())

    def test_cli_offline_only_and_skip_build_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = _make_fake_repo(Path(tmp))
            seen: list[str] = []

            def fake_runner(stage: verify_e2e.StageSpec, cwd: Path) -> verify_e2e.CommandResult:
                seen.append(stage.stage_id)
                return verify_e2e.CommandResult(exit_code=0, output="ok\n")

            rc_offline = verify_e2e.main(
                ["--offline-only"],
                repo_root=fake_repo,
                runner=fake_runner,
                stream=io.StringIO(),
            )
            self.assertEqual(rc_offline, 0)
            self.assertEqual(seen, ["offline-tests"])

            seen.clear()
            rc_skip = verify_e2e.main(
                ["--skip-build"],
                repo_root=fake_repo,
                runner=fake_runner,
                stream=io.StringIO(),
            )
            self.assertEqual(rc_skip, 0)
            self.assertEqual(seen, [sid for sid in DEFAULT_STAGE_IDS if sid != "build-deploy"])

    def test_cli_include_visual_tour_and_capture_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = _make_fake_repo(Path(tmp))
            capture_dir = fake_repo / "visual captures"
            seen: dict[str, tuple[str, ...]] = {}

            def fake_runner(stage: verify_e2e.StageSpec, cwd: Path) -> verify_e2e.CommandResult:
                seen[stage.stage_id] = stage.args
                return verify_e2e.CommandResult(exit_code=0)

            for extra_flags in ([], ["--skip-build"]):
                with self.subTest(extra_flags=extra_flags):
                    seen.clear()
                    rc = verify_e2e.main(
                        ["--include-visual-tour", "--visual-out-dir", str(capture_dir), *extra_flags],
                        repo_root=fake_repo,
                        runner=fake_runner,
                        stream=io.StringIO(),
                    )
                    self.assertEqual(rc, 0)
                    expected = [sid for sid in ALL_STAGE_IDS if not extra_flags or sid != "build-deploy"]
                    self.assertEqual(list(seen), expected)
                    self.assertEqual(
                        seen["bz-visual-tour"],
                        (
                            "scripts/verify_bz_coop_and_visuals.py",
                            "--skip-build", "--mode", "visual-tour",
                            "--capture-visuals", str(capture_dir),
                        ),
                    )
                    self.assertNotIn("--capture-visuals", seen["bz-coop"])
                    self.assertNotIn("--capture-visuals", seen["enhanced-gauntlet"])

    def test_cli_only_selects_new_stages_in_canonical_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = _make_fake_repo(Path(tmp))
            seen: dict[str, tuple[str, ...]] = {}

            def fake_runner(stage: verify_e2e.StageSpec, cwd: Path) -> verify_e2e.CommandResult:
                seen[stage.stage_id] = stage.args
                return verify_e2e.CommandResult(exit_code=0)

            rc = verify_e2e.main(
                ["--only", "bz-visual-tour", "enhanced-gauntlet", "bz-coop"],
                repo_root=fake_repo,
                runner=fake_runner,
                stream=io.StringIO(),
            )
            self.assertEqual(rc, 0)
            self.assertEqual(list(seen), ["bz-coop", "enhanced-gauntlet", "bz-visual-tour"])
            self.assertEqual(
                seen["bz-visual-tour"][4:6],
                ("--capture-visuals", ".smoke_logs/bz_coop_and_visuals"),
            )

    def test_cli_rejects_offline_only_with_include_visual_tour(self) -> None:
        err = io.StringIO()
        with redirect_stderr(err):
            rc = verify_e2e.main(["--offline-only", "--include-visual-tour"], stream=io.StringIO())
        self.assertEqual(rc, 2)
        self.assertIn("--offline-only cannot be combined with --include-visual-tour", err.getvalue())


class TestReportSchemaV2(unittest.TestCase):
    SUMMARY = {
        "schema_version": 1, "tier": "nightly",
        "counts": {"total": 4, "passed": 1, "flaky": 1, "failed": 0, "blocked": 2},
        "blocked": [{"id": "coop_a", "reason": "no peer"}, {"id": "coop_b", "reason": "no peer"}],
        "flake_quarantine": {"max_retries": 1, "retried": ["flappy"], "flaky": ["flappy"], "hard_failed": [], "extra_attempts": 1},
        "scenarios": [{"id": "solid", "status": "PASS", "steps": [{"name": "arrange", "status": "passed"}],
                       "artifacts": {"report": "/x/report.json"}}],
    }

    def _run(self, output_tail: str, *, summary: dict | None = None, exit_code: int = 0):
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = _make_fake_repo(Path(tmp))
            report_path, summary_path = Path(tmp) / "r.json", Path(tmp) / "run.json"
            if summary is not None:
                summary_path.write_text(json.dumps(summary), encoding="utf-8")
                output_tail += f"SCENARIOS_SUMMARY {summary_path}\n"

            def fake_runner(stage, cwd):
                if stage.stage_id == "scenarios":
                    return verify_e2e.CommandResult(exit_code=exit_code, output=output_tail)
                return verify_e2e.CommandResult(
                    exit_code=0,
                    output="    [WARN] Transient Wine early startup stall detected; relaunching...\n" * 2
                    if stage.stage_id == "classic-gauntlet-smoke" else "ok\n",
                )

            buf = io.StringIO()
            with unittest.mock.patch.object(verify_e2e, "resolve_scenarios", return_value=["solid"]):
                rc = verify_e2e.main(
                    ["--skip-build", "--tier", "pr", "--json-report", str(report_path)],
                    repo_root=fake_repo, runner=fake_runner, stream=buf,
                )
            return rc, json.loads(report_path.read_text(encoding="utf-8")), buf.getvalue()

    def test_scenarios_steps_artifacts_and_flake_accounting_reach_the_report(self) -> None:
        rc, payload, rendered = self._run("Total: ...\n", summary=self.SUMMARY)
        self.assertEqual(rc, 0)
        self.assertEqual((payload["schema_version"], payload["tier"], payload["status"]), (2, "pr", "PASSED"))
        self.assertEqual(payload["scenario_summary"]["blocked"], 2)
        self.assertEqual(payload["scenarios"][0]["steps"][0]["name"], "arrange")
        self.assertEqual(payload["scenarios"][0]["artifacts"], {"report": "/x/report.json"})
        flakes = payload["flake_quarantine"]
        self.assertEqual((flakes["flaky"], flakes["extra_attempts"], flakes["max_retries"]), (["flappy"], 1, 1))
        self.assertEqual(flakes["startup_stall_retries"], {"classic-gauntlet-smoke": 2})
        self.assertEqual(flakes["startup_stall_total"], 2)
        self.assertIn("FLAKY: flappy", rendered)

    def test_a_passed_stage_never_hides_blocked_scenarios(self) -> None:
        rc, payload, rendered = self._run("", summary=self.SUMMARY)
        stage = next(s for s in payload["stages"] if s["stage_id"] == "scenarios")
        self.assertEqual((rc, stage["status"], stage["blocked_count"], payload["blocked_count"]), (0, "PASSED", 2, 2))
        self.assertIn("2 BLOCKED (no LAN peer): coop_a, coop_b", stage["note"])
        self.assertIn("blocked_scenarios=2", rendered)
        self.assertIn("[PASSED] scenarios (2 BLOCKED", rendered)

    def test_all_blocked_is_still_skipped(self) -> None:
        summary = dict(self.SUMMARY, counts={"total": 2, "passed": 0, "flaky": 0, "failed": 0, "blocked": 2})
        _, payload, _ = self._run("SCENARIOS_BLOCKED no peer\n", summary=summary)
        stage = next(s for s in payload["stages"] if s["stage_id"] == "scenarios")
        self.assertEqual((stage["status"], stage["skip_reason"], stage["blocked_count"]), ("SKIPPED", "no peer", 2))

    def test_failed_stage_keeps_its_scenario_detail(self) -> None:
        rc, payload, _ = self._run("boom\n", summary=self.SUMMARY, exit_code=1)
        self.assertEqual((rc, payload["status"], payload["blocked_count"]), (1, "FAILED", 2))
        self.assertEqual(len(payload["scenarios"]), 1)

    def test_missing_or_corrupt_summary_degrades_to_empty(self) -> None:
        _, payload, _ = self._run("SCENARIOS_SUMMARY /nonexistent/run.json\n")
        self.assertEqual((payload["scenarios"], payload["blocked_count"], payload["scenario_summary"]), ([], 0, None))

    def test_selftest_stages_are_labelled_api_selftest(self) -> None:
        """Legacy in-engine self-tests call GSC directly: no report may read them as UI coverage."""
        stages = {s.stage_id: s for s in verify_e2e.GATE_STAGES}
        for stage_id in ("base-zombies-p1", "base-zombies-p2", "base-zombies-p3", "bz-coop", "enhanced-gauntlet"):
            self.assertTrue(stages[stage_id].description.startswith("API selftest"), stage_id)
        for stage_id in ("base-zombies-p1", "base-zombies-p2", "base-zombies-p3", "bz-coop"):
            self.assertIn("API selftest", stages[stage_id].name)


class TestFailureDiagnosis(unittest.TestCase):
    def test_diagnose_missing_startup_dialog_responder(self) -> None:
        hints = verify_e2e.diagnose_failure(
            "bz-coop", "ERROR: Missing X11 startup-dialog responder: install python-xlib or xdotool",
        )
        self.assertTrue(any("python-xlib" in h and "xdotool" in h for h in hints))

    def test_diagnose_missing_visual_capture_tool_alongside_xvfb(self) -> None:
        hints = verify_e2e.diagnose_failure(
            "bz-visual-tour", "ERROR: Missing live verification tools: Xvfb, import",
        )
        self.assertTrue(any("ImageMagick" in h and "'import'" in h for h in hints))
        self.assertTrue(any("Xvfb" in h for h in hints))

    def test_diagnose_missing_xvfb(self) -> None:
        hints = verify_e2e.diagnose_failure(
            "classic-gauntlet-smoke",
            "FileNotFoundError: [Errno 2] No such file or directory: 'Xvfb'",
        )
        self.assertTrue(any("Xvfb" in h and "xfwm4" in h for h in hints))

    def test_diagnose_codwaw_mod_ff_lock(self) -> None:
        hints = verify_e2e.diagnose_failure(
            "build-deploy",
            "PermissionError: [Errno 13] Permission denied: '.../mods/waw_gauntlet/mod.ff'",
        )
        self.assertTrue(any("CoDWaW.exe" in h and "wineserver" in h for h in hints))

    def test_diagnose_400_fx_limit_exceeded(self) -> None:
        hints = verify_e2e.diagnose_failure(
            "classic-gauntlet-smoke",
            "ERROR: 400-FX asset limit exceeded: Exceeded limit of 400 'fx' assets",
        )
        self.assertTrue(any("400-FX" in h and "mod.csv" in h for h in hints))

    def test_diagnose_gsc_compile_and_foreach_error(self) -> None:
        hints = verify_e2e.diagnose_failure(
            "solo-cycle1",
            "******* script compile error *******\nbad syntax near foreach\n",
        )
        self.assertTrue(any("GSC" in h and "foreach" in h for h in hints))

    def test_diagnose_missing_playtest_prefix(self) -> None:
        hints = verify_e2e.diagnose_failure(
            "solo-cycle2",
            "ERROR: Playtest AppData folder missing: /home/plebdev/Games/waw-zombies-dev/playtest/pfx/...",
        )
        self.assertTrue(any("playtest" in h.lower() and "--offline-only" in h for h in hints))

    def test_diagnose_missing_script(self) -> None:
        hints = verify_e2e.diagnose_failure(
            "coop-transition",
            "Required verification script not found: scripts/verify_coop.py",
        )
        self.assertTrue(any("--allow-missing-scripts" in h for h in hints))


if __name__ == "__main__":
    unittest.main()
