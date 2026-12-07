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
import json
import os
import sys
from datetime import datetime, timezone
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
    parser.add_argument(
        "--retries", type=int, default=None, metavar="N",
        help="Re-run failed scenarios up to N times; a later pass is FLAKY (default: 1 for --tier nightly, else 0).",
    )
    parser.add_argument(
        "--json-summary", type=Path, default=None, metavar="PATH",
        help="Run summary path (default: <log-root>/_runs/<timestamp>-<pid>.json).",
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
    # Rebuilding can change the actual fastfile/.iwd fingerprint even with
    # identical source. An explicit recorder diagnostic therefore measures
    # calibration on this exact deployed test build in its own fresh boot.
    if any(item.spec.id == "playerbot_recorder_check" for item in selected):
        prerequisite = registry.get("playerbot_look_calibration")
        if prerequisite is None:
            print("ERROR: recorder diagnostic requires playerbot_look_calibration", file=sys.stderr)
            return 2
        selected = [prerequisite, *(item for item in selected if item.spec.id != prerequisite.spec.id)]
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
    retries = scenarios.RETRIES_BY_TIER.get(args.tier, 0) if args.retries is None else max(0, args.retries)

    def out(msg: str) -> None:
        print(msg, flush=True)

    outcomes = scenarios.run_with_retries(
        selected,
        lambda batch: scenarios.run_selected(batch, config, coop_settings=coop_settings, out=out),
        retries=retries, out=out,
    )
    summary = scenarios.run_summary(outcomes, registry, tier=args.tier, retries=retries)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    summary_path = args.json_summary or args.log_root / "_runs" / f"{stamp}-{os.getpid()}.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    counts = summary["counts"]
    print("\n=== Scenario Summary ===")
    for o in outcomes:
        print(f"  [{o.status}] {o.scenario_id:<28s} {o.duration_s:6.1f}s  {o.bundle_dir}")
        for attempt in o.earlier:
            print(f"           earlier attempt failed: {'; '.join(attempt.errors) or 'no error recorded'}")
    blocked = counts["blocked"]
    flaky = f", {counts['flaky']} flaky (passed on retry)" if counts["flaky"] else ""
    print(f"Total: {counts['passed']} passed{flaky}, {blocked} blocked, {counts['failed']} failed")
    print(f"SCENARIOS_SUMMARY {summary_path.resolve()}")
    if blocked and blocked == counts["total"]:
        print(f"SCENARIOS_BLOCKED {coop.UNAVAILABLE}")
    elif blocked:
        ids = ", ".join(b["id"] for b in summary["blocked"])
        print(f"SCENARIOS_PARTIALLY_BLOCKED {blocked} scenario(s) did NOT run ({ids}): {coop.UNAVAILABLE}")
    return 0 if counts["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
