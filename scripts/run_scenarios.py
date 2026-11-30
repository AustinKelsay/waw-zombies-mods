#!/usr/bin/env python3
"""Run live harness scenarios from tests/scenarios/ (TH-T3, #140).

Each scenario boots (or reuses) a windowed CoDWaW.exe on its own Xvfb display, arranges
state through the test-only ``_bzt_agent`` over the F11 bridge, acts with real XTest
input, probes and captures, and writes an evidence bundle under
``.smoke_logs/scenarios/<id>/<run>/``. Scenarios on the same map and dvars share one boot.

The playtest prefix receives the test build (``dist/waw_gauntlet``); this runner never
deploys to the Steam prefix.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_mod  # noqa: E402
from waw_harness import coop, scenarios, session  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", nargs="+", default=[], metavar="ID_OR_GLOB", help="Scenario id(s) or glob(s).")
    parser.add_argument("--tier", choices=scenarios.TIERS, default=None, help="Keep only scenarios tagged for this tier.")
    parser.add_argument("--list", action="store_true", help="List registered scenarios and exit.")
    parser.add_argument(
        "--strict-known-issue", action="append", default=[], metavar="ISSUE",
        help="Turn ctx.known_issue checks for ISSUE (e.g. 129 or #129; 'all' for every issue) into hard checks. "
        "Also read from WAW_STRICT_KNOWN_ISSUES.",
    )
    parser.add_argument("--skip-build", action="store_true", help="Reuse dist/waw_gauntlet (test profile).")
    parser.add_argument("--scenario-dir", type=Path, default=scenarios.SCENARIO_DIR)
    parser.add_argument("--log-root", type=Path, default=scenarios.SCENARIO_LOG_ROOT)
    parser.add_argument("--tools-root", type=Path, default=build_mod.DEFAULT_TOOLS_ROOT)
    parser.add_argument("--steam-root", type=Path, default=build_mod.DEFAULT_STEAM_ROOT)
    parser.add_argument("--dev-root", type=Path, default=build_mod.DEFAULT_DEV_ROOT)
    parser.add_argument("--steam-game", type=Path, default=build_mod.DEFAULT_STEAM_GAME)
    parser.add_argument("--playtest-prefix", type=Path, default=session.DEFAULT_PLAYTEST_PREFIX)
    parser.add_argument("--proton", type=Path, default=session.DEFAULT_PROTON)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        registry = scenarios.discover(args.scenario_dir)
        selected = scenarios.select(registry, args.scenario, args.tier)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if args.list:
        for sid, loaded in registry.items():
            spec = loaded.spec
            known = f" known={','.join(spec.known_issues)}" if spec.known_issues else ""
            print(f"  {sid:<28s} map={spec.map_name:<24s} {spec.launch_cmd:<8s} tiers={','.join(spec.tiers):<12s} {spec.title}{known}")
        return 0
    if not selected:
        print("No live scenarios selected (nothing to run).")
        return 0

    try:
        coop_settings = coop.load_config() if any(s.spec.requires_peer for s in selected) else None
    except (OSError, ValueError) as exc:
        print(f"ERROR: Co-op configuration: {exc}", file=sys.stderr)
        return 2
    runnable = coop_settings is not None or any(not s.spec.requires_peer for s in selected)
    if runnable:
        appdata = session.appdata_for(args.playtest_prefix)
        if not appdata.is_dir():
            print(f"ERROR: Playtest AppData folder missing: {appdata}", file=sys.stderr)
            return 1
        if not args.proton.is_file():
            print(f"ERROR: Proton launcher not found: {args.proton}", file=sys.stderr)
            return 1
        # The playtest prefix only ever gets the test build here; Steam is never written.
        args.deploy_steam = False
        args.steam_appdata = build_mod.DEFAULT_STEAM_APPDATA
        try:
            build_mod.verifier_build_and_deploy(args, appdata)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    config = scenarios.RunnerConfig(
        prefix=args.playtest_prefix,
        proton=args.proton,
        steam_root=args.steam_root,
        steam_game=args.steam_game,
        dist_test_dir=build_mod.DIST_DIR.parent / build_mod.PROFILE_TEST,
        log_root=args.log_root,
        strict_known_issues=scenarios.strict_known_issues_from(args.strict_known_issue),
    )
    print(f"=== Running {len(selected)} scenario(s): {', '.join(s.spec.id for s in selected)} ===", flush=True)
    outcomes = scenarios.run_selected(
        selected, config, coop_settings=coop_settings, out=lambda msg: print(msg, flush=True)
    )
    passed = sum(1 for o in outcomes if o.passed)
    blocked = sum(1 for o in outcomes if o.blocked_reason)
    print("\n=== Scenario Summary ===")
    for o in outcomes:
        print(f"  [{o.status}] {o.scenario_id:<28s} {o.duration_s:6.1f}s  {o.bundle_dir}")
    print(f"Total: {passed} passed, {blocked} blocked, {len(outcomes) - passed - blocked} failed")
    if blocked == len(outcomes):
        print(f"SCENARIOS_BLOCKED {coop.UNAVAILABLE}")
    return 0 if passed + blocked == len(outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
