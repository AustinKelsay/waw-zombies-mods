#!/usr/bin/env python3
"""Diagnostic: actual LAN lobby start with one player, optionally probe loopback connect.

This is deliberately separate from the two-player nightly acceptance scenarios.
The test build permits the host to run the stock xpartygo action on a solo
party; neither systemlink nor onlinegame is forced by a test dvar.
"""

from __future__ import annotations

import argparse
import re
import time
from pathlib import Path

import build_mod
from waw_harness import coop, evidence, scenarios, session

ORDER = build_mod.STOCK_MAPS
NACHT = ORDER[0]
FUNDS = 60000


def assert_configured_host_port(log: str, port: int) -> None:
    """Never direct a guest probe to a port the host failed to bind."""
    attempts = list(re.finditer(r"^Opening IP socket: [^\r\n]*:(\d+)\s*$", log, re.MULTILINE))
    if not attempts or int(attempts[-1].group(1)) != port:
        raise scenarios.ScenarioFailure(f"Host did not open configured port {port}")
    if "WARNING: UDP_OpenSocket: bind:" in log[attempts[-1].end():]:
        raise scenarios.ScenarioFailure(f"Host reported a bind failure on configured port {port}")


def probe_connect(pair: coop.CoopSession, label: str) -> None:
    guest = pair.endpoints["guest"]
    guest.poll()
    cursor = guest.tail.cursor()
    port = int(pair.config["host_port"])
    pair.host.poll()
    assert_configured_host_port(pair.host.tail.text, port)
    guest.connect_loopback(port)
    time.sleep(0.5)
    guest.poll()
    command = f"connect 127.0.0.1:{port}"
    log = guest.tail.slice(cursor)
    result = {
        "command": command,
        "echoed": f"]{command}" in log,
        "unknown_command": 'Unknown command "connect"' in log,
        "log": log,
    }
    pair.bundles["guest"].meta.setdefault("direct_connect", {})[label] = result
    print(f"Loopback {label}: echoed={result['echoed']} unknown_command={result['unknown_command']}", flush=True)
    pair.capture(f"connect_{label}", "guest")


def parse_cmdlist(log: str) -> dict | None:
    """Require a complete engine command listing, not a substring such as dwconnect."""
    match = re.search(r"(?m)^\]cmdlist\r?\n([\s\S]*?)^(\d+) commands\r?$", log)
    if match is None:
        return None
    commands = set(match[1].splitlines())
    return {"count": int(match[2]), "connect": "connect" in commands, "dwconnect": "dwconnect" in commands}


def real_join_observed(host_log: str, guest_log: str, player_count: str | None) -> bool:
    return (player_count == "2" and "Added player to party" in host_log
            and any(b.menu in coop.LOBBIES for b in coop.parse_menu_beacons(guest_log)))


def run_connect_contexts(pair: coop.CoopSession) -> bool:
    """Probe the stock console in calibrated frontend contexts, without starting a match."""
    contexts = pair.config.get("guest_connect_contexts")
    if not isinstance(contexts, list) or not contexts:
        raise ValueError("Configure nonempty guest_connect_contexts in WAW_COOP_CONFIG")
    names = [c.get("name") for c in contexts if isinstance(c, dict)]
    if len(names) != len(contexts) or len(set(names)) != len(names) or any(
        not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", name) for name in names
    ):
        raise ValueError("guest_connect_contexts requires unique safe context names")
    port = int(pair.config["host_port"])
    guest = pair.endpoints["guest"]
    with pair.match((), variant="connect_contexts", shared_dvars=(("developer", "1"), ("monkeytoy", "0"))):
        pair.create_host_lobby()
        pair._ui_actions("host", pair.config["setup"]["gauntlet"][NACHT])
        pair.capture("host_gauntlet_lan_lobby", "host")
        pair.host.poll()
        assert_configured_host_port(pair.host.tail.text, port)
        guest.poll()
        assert_configured_host_port(guest.tail.text, int(pair.config["guest_port"]))
        host_dvars = pair.host.tail.dvar_snapshot()
        if host_dvars.get("party_playerCount") != "1" or host_dvars.get("systemlinkpartyandhost") != "1":
            raise scenarios.ScenarioFailure("Expected the host's one-player waiting lobby")
        pair._ui_actions("guest", pair.config.get("guest_frontend", []))
        for context in contexts:
            name = context["name"]
            pair._ui_actions("guest", context.get("actions", []))
            expected_menu = context["menu"]
            menus = coop.LOBBIES if expected_menu == "lobby" else {expected_menu}
            pair.poll(lambda: bool(pair.beacons("guest", 0)) and pair.beacons("guest", 0)[-1].menu in menus
                      and ("source" not in context or
                           guest.tail.dvar_snapshot().get("ui_netSource") == str(context["source"])),
                      20, f"guest context {name}")
            pair.capture(f"{name}_before", "guest")
            cursors = pair.cursors()
            guest.console_cmdlist()
            listing = pair.poll(lambda: parse_cmdlist(guest.tail.slice(cursors["guest"])), 10, f"{name} cmdlist")
            result = {"name": name, "menu": expected_menu, "source": context.get("source"),
                      "cmdlist": listing, "attempts": []}
            pair.bundles["guest"].meta.setdefault("contexts", []).append(result)
            joined = False
            for slash in (False, True):
                attempt = pair.cursors()
                command = f"{'/' if slash else ''}connect 127.0.0.1:{port}"
                guest.connect_loopback(port, slash=slash)
                # Unknown commands return immediately. A recognized command needs
                # time for the *native* join handshake and the guest lobby beacon.
                deadline = time.monotonic() + 20
                while True:
                    pair.endpoints["host"].poll()
                    guest.poll()
                    g_log = guest.tail.slice(attempt["guest"])
                    h_log = pair.host.tail.slice(attempt["host"])
                    count = pair.host.tail.dvar_snapshot().get("party_playerCount")
                    joined = real_join_observed(h_log, g_log, count)
                    if joined or 'Unknown command "connect"' in g_log or time.monotonic() >= deadline:
                        break
                    time.sleep(0.2)
                echoed = any(line == f"]{command}" for line in g_log.splitlines())
                unknown = 'Unknown command "connect"' in g_log
                result["attempts"].append({"command": command, "echoed": echoed, "unknown_command": unknown,
                                           "party_playerCount": count, "joined": joined})
                if not echoed:
                    raise scenarios.ScenarioFailure(f"{name}: console did not echo {command!r}")
                print(f"{name}: cmdlist={listing} command={command!r} unknown={unknown} party_count={count}",
                      flush=True)
                if joined:
                    break
            for role, endpoint in pair.endpoints.items():
                pair.bundles[role].write_text(f"{name}.console.log", endpoint.tail.slice(cursors[role]))
                pair.capture(f"{name}_after", role)
            if joined:
                return True
        return False


def wait_host_stage(pair, since, map_name, cycle, stage, run_id=None, start_round=None):
    fields = dict(map=map_name, cycle=cycle, stage=stage)
    if run_id is not None:
        fields.update(run_id=run_id, start_round=start_round)
    init = pair.wait_host(since, "GAUNTLET_EVENT", "STAGE_INIT", timeout=120, **fields)
    pair.wait_host(since, "GAUNTLET_EVENT", "SESSION_MODE", timeout=30,
                   coop=1, systemlink=1, onlinegame=1, players=1, map=map_name)
    pair.wait_host(since, "BZT", "READY", timeout=30, map=map_name)
    return init


def wait_host_lobby(pair, since, next_map):
    def check():
        beacons = pair.beacons("host", since)
        if any(b.menu.startswith("main") for b in beacons):
            raise scenarios.ScenarioFailure(f"Host left the party: {[b.menu for b in beacons]}")
        if not beacons or not coop.HANDOFF_KEYS <= beacons[-1].dvars.keys():
            return False
        beacon = beacons[-1]
        if beacon.menu not in coop.LOBBIES or beacon.dvars["gauntlet_next_map"] != next_map:
            raise scenarios.ScenarioFailure(f"Wrong queued lobby: {beacon}")
        if beacon.dvars["ui_mapname"] != next_map or beacon.dvars["party_playerCount"] != "1":
            raise scenarios.ScenarioFailure(f"Wrong lobby map or roster: {beacon}")
        if not beacon.dvars["gauntlet_lobby_status"]:
            raise scenarios.ScenarioFailure("Missing queued Stage readout")
        return beacon
    return pair.poll(check, 45, "one-player party lobby with next map queued")


def run(pair: coop.CoopSession, method: str, handoffs: int, connect_probe: bool) -> None:
    dvars = (
        ("bzt_party_one", "1"), ("party_minplayers", "1"),
        ("gauntlet_coop_transition", method),
        ("gauntlet_test_cycle_order", ",".join(ORDER)),
        ("gauntlet_test_next_cycle_order", ",".join(ORDER)),
        ("gauntlet_test_target_round", "1"),
        ("gauntlet_test_autoclear", "1"),
        ("gauntlet_test_prep_duration", "16"),
    )
    with pair.match(dvars, variant=method, shared_dvars=(("developer", "1"), ("monkeytoy", "0"))):
        pair.create_host_lobby()
        pair._ui_actions("host", pair.config["setup"]["gauntlet"][NACHT])
        pair.capture("configured_lan_lobby", "host")
        if connect_probe:
            pair._ui_actions("guest", pair.config.get("guest_frontend", []))
            probe_connect(pair, "lobby")
        cursor = pair.cursors()["host"]
        pair.start()
        if connect_probe:
            # Probe as soon as the server begins initializing, before the native
            # one-player check may tear it down.
            pair.poll(lambda: f"Server: {NACHT}" in pair.host.tail.slice(cursor),
                      90, "host server initialization")
            probe_connect(pair, "server_initializing")
        init = wait_host_stage(pair, cursor, NACHT, 1, 1)
        run_id = init.fields["run_id"]
        pair.wait_host(cursor, "GAUNTLET_EVENT", "POINTS_APPLIED", timeout=30, map=NACHT)
        pair.send(f"points {FUNDS}")
        for i in range(handoffs):
            next_map = ORDER[(i + 1) % 4]
            cycle = 2 if i == 3 else 1
            stage = (i + 1) % 4 + 1
            clear = pair.wait_host(cursor, "GAUNTLET_EVENT", "STAGE_CLEAR", timeout=210,
                                   next_cycle=cycle, next_stage=stage, next_map=next_map)
            path = pair.wait_host(cursor, "GAUNTLET_EVENT", "TRANSITION_PATH",
                                  path="stage_clear", latched=1, systemlink=1,
                                  onlinegame=1, players=1, next_map=next_map)
            saved = pair.host.tail.events_since(init.offset, "GAUNTLET_EVENT", "POINTS_SAVED")
            if len(saved) != 1 or int(saved[0].fields["points"]) < FUNDS:
                raise scenarios.ScenarioFailure(f"Missing carried host points: {saved}")
            branch = path.fields["branch"]
            cursor = path.offset
            if branch == "coop_lobby":
                wait_host_lobby(pair, cursor, next_map)
                pair.capture(f"lobby_c{cycle}_s{stage}", "host")
                cursor = pair.cursors()["host"]
                pair.start()
            elif branch != "coop_changelevel":
                raise scenarios.ScenarioFailure(f"Unexpected transition path: {path.raw}")
            init = wait_host_stage(pair, cursor, next_map, cycle, stage, run_id,
                                   int(clear.fields["completed_round"]) + 1)
            pair.wait_host(cursor, "GAUNTLET_EVENT", "POINTS_APPLIED", timeout=30,
                           player=saved[0].fields["player"], points=saved[0].fields["points"], map=next_map)
            pair.bundles["host"].meta.setdefault("handoffs", []).append(
                {"path": path.raw, "arrived": init.raw, "points": saved[0].fields["points"]})
            print(f"PASS handoff to C{cycle} S{stage}: {next_map}", flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--playtest-prefix", type=Path, required=True)
    parser.add_argument("--method", choices=("map", "lobby"), default="map")
    parser.add_argument("--handoffs", type=int, choices=range(1, 5), default=1)
    probes = parser.add_mutually_exclusive_group()
    probes.add_argument("--connect-probe", action="store_true", help="Also open a private guest and try the stock loopback connect command.")
    probes.add_argument("--connect-contexts", action="store_true",
                        help="Probe cmdlist and both connect spellings in calibrated frontend contexts; never start a match.")
    parser.add_argument("--proton", type=Path, default=session.DEFAULT_PROTON)
    parser.add_argument("--steam-root", type=Path, default=build_mod.DEFAULT_STEAM_ROOT)
    parser.add_argument("--steam-game", type=Path, default=build_mod.DEFAULT_STEAM_GAME)
    parser.add_argument("--log-root", type=Path, default=scenarios.SCENARIO_LOG_ROOT)
    args = parser.parse_args(argv)
    try:
        settings = coop.load_config()
        if settings is None or settings.get("transport") != "local":
            raise ValueError("Set WAW_COOP_CONFIG to a local transport configuration")
        prefix = coop.validate_private_prefix(args.playtest_prefix, args.steam_root)
        config = scenarios.RunnerConfig(prefix, args.proton, args.steam_root, args.steam_game,
                                        build_mod.DIST_DIR.parent / build_mod.PROFILE_TEST, args.log_root)
        if args.connect_probe or args.connect_contexts:
            host, guest = coop.make_pair(config, settings)
        else:
            host = coop.LocalEndpoint(session.EngineSession(
                prefix=prefix, proton=args.proton, steam_root=args.steam_root, steam_game=args.steam_game,
                game_launcher=coop.local_game_launcher(settings),
            ), config)
            guest = None
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    root = evidence.EvidenceBundle("party_connect_contexts" if args.connect_contexts else "party_host_" + args.method,
                                   args.log_root)
    roles = ("host", "guest") if guest is not None else ("host",)
    bundles = {role: evidence.EvidenceBundle(role, root.ensure()) for role in roles}
    root.meta.update(method=args.method, connect_probe=args.connect_probe, requested_handoffs=args.handoffs,
                     coverage="one-player LAN party diagnostic; not two-player acceptance")
    try:
        pair = coop.CoopSession(host, guest, settings, bundles)
        pair.deadline = time.monotonic() + 180 + 270 * args.handoffs
        if args.connect_contexts:
            root.meta["coverage"] = "frontend console registration and actual native party join only"
            if not run_connect_contexts(pair):
                root.blocked_reason = "No guest joined the LAN party in any calibrated context"
                root.meta["blocked_reason"] = root.blocked_reason
        else:
            run(pair, args.method, args.handoffs, args.connect_probe)
    except Exception as exc:
        root.errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        for role, bundle in bundles.items():
            bundle.meta["role"] = role
            bundle.errors.extend(root.errors)
            bundle.blocked_reason = root.blocked_reason
            bundle.finalize()
        root.meta["roles"] = {role: str(bundle.dir.relative_to(root.dir)) for role, bundle in bundles.items()}
        root.finalize()
    print(f"{'BLOCKED' if root.blocked_reason else 'PASS' if root.passed else 'FAIL'} {root.dir}", flush=True)
    if root.blocked_reason:
        print(root.blocked_reason, flush=True)
    for error in root.errors:
        print(error, flush=True)
    return 0 if root.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
