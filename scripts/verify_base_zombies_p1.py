#!/usr/bin/env python3
"""Automated in-engine API selftest for Base Zombies Phase 1 on Der Riese (Issue #18 / P1-T7).

Verifies real Steam/Proton CoD:WaW 1.7 execution across two live runs:
  1. Run A (Der Riese Base Zombies Phase 1):
     +set fs_game mods/waw_gauntlet +set bz_enabled 1 +set bz_perks_enabled 1
     +set bz_classes_enabled 1 +set bz_pap_enabled 1 +set gauntlet_enabled 0
     +set bz_test_selftest 1 +devmap nazi_zombie_factory
     Asserts mod.ff loaded, zero fatal script/asset/400-FX errors, BZ_INIT, every
     expected STATION_SPAWN, and BZ_SELFTEST_PASS. The self-test calls GSC directly
     (API selftest, not UI coverage): actor damage hook, Titan 440 HP,
     Assassin headshot + ghosting, Broker 1.5x & 475, native Double PaP, PaP Bowie + Cluster, HUD
     creation/cleanup. Stations, perks, Medic, the Lightweight jump, and the down reset live in
     tests/test_bz_*.py and tests/scenarios/ (TH-T6, #143).
  2. Run B (Classic Mode Untouched):
     +set fs_game mods/waw_gauntlet +set bz_enabled 0 +set gauntlet_enabled 0
     +devmap nazi_zombie_factory
     Asserts clean Der Riese boot with zero BZ_EVENT emissions, zero stations
     spawned, and zero fatal script/asset/400-FX errors.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_mod  # noqa: E402
import smoke_verify  # noqa: E402
from waw_harness import session as harness  # noqa: E402

REPO_ROOT = build_mod.REPO_ROOT
DEFAULT_LOG_DIR = REPO_ROOT / ".smoke_logs"
# The P1 run keeps Companions off, so the Squad Station (the "arsenal" id) is not spawned (ADR-0011).
REQUIRED_STATIONS: tuple[str, ...] = ("perks", "class")
NON_FACTORY_REQUIRED_STATIONS: tuple[str, ...] = ("perks", "class", "pap")

BZ_EVENT_RE = re.compile(r"BZ_EVENT\|([A-Z0-9_]+)\|(.*)")
FX_COUNT_RE = re.compile(r"(\d+)\s+of\s+400\s+'?fx'?\s+assets", re.IGNORECASE)


@dataclass(frozen=True)
class BzEvent:
    event_type: str
    fields: dict[str, str]
    raw: str


@dataclass
class BzScenarioResult:
    name: str
    passed: bool
    duration_s: float
    events: list[BzEvent] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    saved_log: Path | None = None
    fx_count: int | None = None


def parse_bz_events(log_text: str) -> list[BzEvent]:
    """Parse structured BZ_EVENT|<TYPE>|<k=v;...> lines from console.log."""
    events: list[BzEvent] = []
    for line in log_text.splitlines():
        match = BZ_EVENT_RE.search(line)
        if not match:
            continue
        event_type = match.group(1)
        payload = match.group(2).strip()
        fields: dict[str, str] = {}
        if payload:
            for part in payload.split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    fields[k.strip()] = v.strip()
        events.append(
            BzEvent(
                event_type=event_type,
                fields=fields,
                raw=f"BZ_EVENT|{event_type}|{payload}",
            )
        )
    return events


def extract_fx_count(log_text: str) -> int | None:
    """Return the reported FX asset count if logged by WaW, else None."""
    match = FX_COUNT_RE.search(log_text)
    if match:
        return int(match.group(1))
    return None


def _check_fatal_patterns(log_text: str, errors: list[str]) -> None:
    for label, pattern in smoke_verify.FATAL_LOG_PATTERNS:
        for line in log_text.splitlines():
            if pattern.search(line):
                errors.append(f"{label}: {line.strip()}")
                break
    missing_bz_menu = re.compile(r'Could not load menufile\s+"[^"]*bz_station_', re.IGNORECASE)
    for line in log_text.splitlines():
        if missing_bz_menu.search(line):
            errors.append(f"Missing Base Zombies station menufile: {line.strip()}")
            break
    missing_compat_xmodel = re.compile(
        r'Could not load xmodel\s+"(?:viewmodel_mp_ptrs41|weapon_mp_ptrs41|viewmodel_usa_flamethrower|weapon_usa_flamethrower)"',
        re.IGNORECASE,
    )
    for line in log_text.splitlines():
        if missing_compat_xmodel.search(line):
            errors.append(f"Missing Der Riese weapon xmodel: {line.strip()}")
            break


def analyze_bz_p1_log(
    log_text: str,
    map_name: str = "nazi_zombie_factory",
) -> tuple[list[BzEvent], list[str]]:
    """Validate Run A: Der Riese Base Zombies Phase 1 self-test console.log."""
    events = parse_bz_events(log_text)
    errors: list[str] = []
    _check_fatal_patterns(log_text, errors)

    if not re.search(r"Loading fastfile '?mod'?", log_text, re.IGNORECASE):
        errors.append("mod.ff was not reported as loaded in console.log")

    init_events = [e for e in events if e.event_type == "BZ_INIT" and e.fields.get("map") == map_name]
    if not init_events:
        errors.append(f"Missing BZ_INIT event for map={map_name!r}")
    else:
        ev = init_events[0]
        for gate in ("perks", "classes", "pap"):
            if ev.fields.get(gate) != "1":
                errors.append(f"BZ_INIT gate {gate}={ev.fields.get(gate)!r}, expected '1' ({ev.raw})")

    spawned_stations = {
        e.fields.get("station", "")
        for e in events
        if e.event_type == "STATION_SPAWN" and e.fields.get("map") == map_name
    }
    expected_stations = REQUIRED_STATIONS if map_name == "nazi_zombie_factory" else NON_FACTORY_REQUIRED_STATIONS
    for station_id in expected_stations:
        if station_id not in spawned_stations:
            errors.append(f"Missing STATION_SPAWN for station={station_id!r} on {map_name!r}")
    if map_name == "nazi_zombie_factory":
        if "pap" in spawned_stations:
            errors.append(
                "Unexpected duplicate standalone STATION_SPAWN for station='pap' on 'nazi_zombie_factory' "
                "(Double PaP must run inside Der Riese's native Pack-a-Punch console)"
            )
        native_dpap = [
            e
            for e in events
            if e.event_type == "PAP_DOUBLE_UPGRADE"
            and e.fields.get("map") == map_name
            and e.fields.get("console") == "native"
        ]
        if not native_dpap:
            errors.append(
                "Missing PAP_DOUBLE_UPGRADE event with console=native on 'nazi_zombie_factory'"
            )

    fail_events = [e for e in events if e.event_type == "BZ_SELFTEST_FAIL"]
    for fev in fail_events:
        errors.append(f"Self-test reported failure: {fev.raw}")

    pass_events = [e for e in events if e.event_type == "BZ_SELFTEST_PASS"]
    if not pass_events:
        errors.append("Missing BZ_EVENT|BZ_SELFTEST_PASS|... telemetry")
    else:
        pev = pass_events[-1]
        expected_fields = (
            ("map", map_name),
            ("stations", str(len(expected_stations))),
            ("titan_hp", "440"),
            ("broker_pts", "150"),
            ("broker_box", "475"),
            ("assassin_ghost", "1"),
        )
        for key, exp in expected_fields:
            actual = pev.fields.get(key)
            if actual != exp:
                errors.append(
                    f"BZ_SELFTEST_PASS {key}={actual!r}, expected {exp!r} ({pev.raw})"
                )
        if not pev.fields.get("dpap_weapon"):
            errors.append(f"BZ_SELFTEST_PASS missing dpap_weapon ({pev.raw})")

    return events, errors


def analyze_classic_bz_isolation_log(
    log_text: str,
    map_name: str = "nazi_zombie_factory",
) -> tuple[list[BzEvent], list[str]]:
    """Validate Run B: Classic Mode (bz_enabled=0, gauntlet_enabled=0) emits zero BZ_EVENT lines."""
    events = parse_bz_events(log_text)
    errors: list[str] = []
    _check_fatal_patterns(log_text, errors)

    if not re.search(r"Loading fastfile '?mod'?", log_text, re.IGNORECASE):
        errors.append("mod.ff was not reported as loaded in console.log")

    expected_mod_loaded = f"GAUNTLET_EVENT|MOD_LOADED|map={map_name};gauntlet_enabled=0"
    if expected_mod_loaded not in log_text:
        errors.append(f"Missing expected Classic Mode event: {expected_mod_loaded}")

    if events:
        errors.append(
            f"Classic Mode leaked {len(events)} BZ_EVENT(s); first: {events[0].raw}"
        )

    return events, errors


def run_bz_scenario(
    *,
    name: str,
    log_filename: str,
    map_name: str,
    dvars: list[tuple[str, str]],
    stop_predicate: Callable[[str], bool],
    analyzer: Callable[[str], tuple[list[BzEvent], list[str]]],
    display_num: int,
    xdg_config_home: str,
    proton: Path,
    steam_root: Path,
    steam_game: Path,
    playtest_prefix: Path,
    timeout_s: float,
    settle_s: float = 2.0,
    log_dir: Path = DEFAULT_LOG_DIR,
    observe_log: Callable[[str], None] | None = None,
    launch_cmd: str = "+devmap",
) -> BzScenarioResult:
    """Launch CoDWaW.exe via Proton + Xvfb, collect console.log, tear down wineserver cleanly."""
    appdata = harness.appdata_for(playtest_prefix)
    env = harness.launch_env(
        steam_root=steam_root, prefix=playtest_prefix, steam_game=steam_game,
        display_num=display_num, xdg_config_home=xdg_config_home,
    )
    cmd = harness.launch_command(
        proton=proton, steam_game=steam_game, map_name=map_name, dvars=dvars, launch_cmd=launch_cmd,
    )
    run = harness.run_engine(
        cmd, env=env, steam_game=steam_game, appdata=appdata, proton=proton, prefix=playtest_prefix,
        expected_dist=build_mod.DIST_DIR,
        timeout_s=timeout_s, done=stop_predicate, settle_s=settle_s,
        on_log=(lambda text, _elapsed: observe_log(text)) if observe_log is not None else None,
        max_attempts=2, poll_s=0.05 if observe_log is not None else 0.4,
    )
    log_text = run.log_text
    timed_out = run.timed_out
    duration_s = run.duration_s
    saved_log = harness.save_log(log_dir, log_filename, log_text)

    events, errors = analyzer(log_text)
    if timed_out and not stop_predicate(log_text):
        errors.insert(0, f"Timed out after {timeout_s:.1f}s waiting for {name} completion")

    return BzScenarioResult(
        name=name,
        passed=len(errors) == 0,
        duration_s=duration_s,
        events=events,
        errors=errors,
        saved_log=saved_log,
        fx_count=extract_fx_count(log_text),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--tools-root", type=Path, default=build_mod.DEFAULT_TOOLS_ROOT)
    parser.add_argument("--steam-root", type=Path, default=build_mod.DEFAULT_STEAM_ROOT)
    parser.add_argument("--dev-root", type=Path, default=build_mod.DEFAULT_DEV_ROOT)
    parser.add_argument("--steam-game", type=Path, default=build_mod.DEFAULT_STEAM_GAME)
    parser.add_argument("--steam-appdata", type=Path, default=build_mod.DEFAULT_STEAM_APPDATA)
    build_mod.add_deploy_steam_argument(parser)
    parser.add_argument("--playtest-prefix", type=Path, default=smoke_verify.DEFAULT_PLAYTEST_PREFIX)
    parser.add_argument("--proton", type=Path, default=smoke_verify.DEFAULT_PROTON)
    args = parser.parse_args(argv)

    playtest_appdata = harness.appdata_for(args.playtest_prefix)
    if not playtest_appdata.is_dir():
        print(f"ERROR: Playtest AppData folder missing: {playtest_appdata}", file=sys.stderr)
        return 1
    if not args.proton.is_file():
        print(f"ERROR: Proton launcher not found: {args.proton}", file=sys.stderr)
        return 1
    if shutil.which("Xvfb") is None or shutil.which("xfwm4") is None:
        print("ERROR: Xvfb and xfwm4 must be installed for in-engine verification.", file=sys.stderr)
        return 1

    try:
        build_mod.verifier_build_and_deploy(args, playtest_appdata)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print("\n=== Starting headless Xvfb display for Base Zombies Phase 1 verification ===")
    display_num, xvfb, xfwm, xdg_tmp = smoke_verify.start_virtual_display()
    all_errors: list[str] = []
    try:
        # Run A: Der Riese Base Zombies Phase 1 full live self-test
        print("\n--> Run A: Der Riese Base Zombies Phase 1 (bz_enabled=1, perks+classes+pap, selftest=1)")
        res_a = run_bz_scenario(
            name="Der Riese Base Zombies Phase 1",
            log_filename="bz_p1_factory_selftest.console.log",
            map_name="nazi_zombie_factory",
            dvars=[
                ("gauntlet_enabled", "0"),
                ("bz_enabled", "1"),
                ("bz_perks_enabled", "1"),
                ("bz_classes_enabled", "1"),
                ("bz_pap_enabled", "1"),
                ("bz_elements_enabled", "0"),
                ("bz_companions_enabled", "0"),
                ("bz_test_selftest", "1"),
            ],
            stop_predicate=lambda text: (
                "BZ_EVENT|BZ_SELFTEST_PASS|" in text or "BZ_EVENT|BZ_SELFTEST_FAIL|" in text
            ),
            analyzer=lambda text: analyze_bz_p1_log(text, map_name="nazi_zombie_factory"),
            display_num=display_num,
            xdg_config_home=xdg_tmp.name,
            proton=args.proton,
            steam_root=args.steam_root,
            steam_game=args.steam_game,
            playtest_prefix=args.playtest_prefix,
            timeout_s=args.timeout,
            settle_s=1.5,
        )
        fx_note = f" | fx={res_a.fx_count}/400" if res_a.fx_count is not None else ""
        if res_a.passed:
            pass_ev = next((e for e in res_a.events if e.event_type == "BZ_SELFTEST_PASS"), None)
            print(
                f"  [PASS] Run A ({res_a.duration_s:.1f}s{fx_note}) — {res_a.saved_log}"
            )
            if pass_ev:
                print(f"         {pass_ev.raw}")
        else:
            print(f"  [FAIL] Run A ({res_a.duration_s:.1f}s{fx_note}) — {res_a.saved_log}")
            for err in res_a.errors:
                print(f"         ERROR: {err}", file=sys.stderr)
            all_errors.extend(res_a.errors)

        # Run B: Classic Mode untouched on Der Riese
        print("\n--> Run B: Der Riese Classic Mode Untouched (bz_enabled=0, gauntlet_enabled=0)")
        res_b = run_bz_scenario(
            name="Der Riese Classic Mode isolation",
            log_filename="bz_p1_factory_classic.console.log",
            map_name="nazi_zombie_factory",
            dvars=[
                ("gauntlet_enabled", "0"),
                ("bz_enabled", "0"),
                ("bz_perks_enabled", "0"),
                ("bz_classes_enabled", "0"),
                ("bz_pap_enabled", "0"),
                ("bz_test_selftest", "0"),
            ],
            stop_predicate=lambda text: (
                "GAUNTLET_EVENT|MOD_LOADED|map=nazi_zombie_factory;gauntlet_enabled=0" in text
            ),
            analyzer=lambda text: analyze_classic_bz_isolation_log(
                text, map_name="nazi_zombie_factory"
            ),
            display_num=display_num,
            xdg_config_home=xdg_tmp.name,
            proton=args.proton,
            steam_root=args.steam_root,
            steam_game=args.steam_game,
            playtest_prefix=args.playtest_prefix,
            timeout_s=min(args.timeout, 90.0),
            settle_s=2.5,
        )
        if res_b.passed:
            print(
                f"  [PASS] Run B (Classic Mode untouched, 0 BZ_EVENTs) ({res_b.duration_s:.1f}s) "
                f"— {res_b.saved_log}"
            )
        else:
            print(f"  [FAIL] Run B (Classic Mode untouched) ({res_b.duration_s:.1f}s) — {res_b.saved_log}")
            for err in res_b.errors:
                print(f"         ERROR: {err}", file=sys.stderr)
            all_errors.extend(res_b.errors)
    finally:
        smoke_verify.stop_virtual_display(xvfb, xfwm, xdg_tmp)

    return 1 if all_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
