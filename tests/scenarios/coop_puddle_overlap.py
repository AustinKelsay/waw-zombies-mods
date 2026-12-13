"""#282. Compare two clients looking at separate patches and at the same puddle.

Keep the room quiet so a change on the floor is visible from both cameras.
The round-12 solo workload and a crowded LAN playtest still matter separately.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import _acid_puddle_fx as acid
from art_capture import game_ms
from waw_harness.capture import read_png
from waw_harness.client_log import fx_limit_lines
from waw_harness.coop import arrange, start_map, wait_parity
from waw_harness.scenarios import Scenario, ScenarioFailure

ROLES = ("host", "guest")
SCENARIO = Scenario(
    id="coop_puddle_overlap",
    title="Shared and separate floor flashes with two simultaneous streams",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    requires_peer=True,
    timeout_s=1050,
)


def view(short: str, role: str, shared: bool) -> tuple[int, int, int, int, int]:
    """Stand 72 units apart. Turning in by 20 degrees brings the marks together."""
    stand = acid.STANDS[short]
    x, y, z = stand.origin
    side = 1 if role == "host" else -1
    if stand.yaw == 90:
        x -= side * 36
    else:
        y += side * 36
    yaw = stand.yaw - (side * 20 if shared else 0)
    return x, y, z, yaw, acid.VIEW_PITCH


def measure(events: list[dict], names: dict, shared: bool) -> dict:
    """The second player's first puddle cannot be sharing that player's own flash."""
    by_role = {r: [i for i, row in enumerate(events) if row.get("player") == names[r]] for r in ROLES}
    counts = {r: len(rows) for r, rows in by_role.items()}
    flash = [row.get("floor_flash") for row in events]
    first = sorted(rows[0] for rows in by_role.values() if rows)
    pool = {str(i): i for i in range(1, 2 * acid.PUDDLE_CAP + 1)}
    active = [pool.get(row.get("active"), 0) for row in events]
    checks = {
        "both_players": min(counts.values()) >= 2 and sum(counts.values()) == len(events),
        "overlap": len(first) == 2 and first[-1] < min(rows[-1] for rows in by_role.values()),
        "all_glows": all(row.get("glow") == "1" for row in events),
        "fresh_floor": active[:1] == [1],
        "bounded": all(active) and max(active, default=0) >= 4,
        "telemetry": all(value in ("0", "1") for value in flash),
        "first_flashes": [flash[i] for i in first] == (["1", "0"] if shared else ["1", "1"]),
    }
    return {"requests": counts, "flashes": flash.count("1"), "peak_active": max(active, default=0), "checks": checks}


def wait_clock(pair, target):
    pair.poll(lambda: game_ms(pair) >= target, 150, f"game time {target}")


def compare(pair, short, shared, results, failures):
    label = short + ("_shared" if shared else "_separate")
    names = {r: pair.config[f"{r}_name"] for r in ROLES}
    for role in ROLES:
        pose = " ".join(map(str, view(short, role, shared)))
        arrange(pair, names[role], "teleport " + pose)
        arrange(pair, names[role], "give_weapon " + acid.WEAPON)
    wait_clock(pair, game_ms(pair) + acid.FX_CLEAR_MS)
    base = {r: pair.capture(f"{label}_baseline", r) for r in ROLES}
    cursor = pair.cursors()["host"]
    # One operation per endpoint. No polling or screenshots on the peer's
    # request channel until both holds have released their own mouse button.
    with ThreadPoolExecutor(max_workers=1) as pool:
        guest = pool.submit(pair.endpoints["guest"].press, "mouse1", 4.5)
        pair.host.press("mouse1", 4.5)
        guest.result()
    release = game_ms(pair)
    times = {r: [] for r in ROLES}
    shots = {r: [] for r in ROLES}
    for i, offset in enumerate(acid.GLOW_AFTER_MS):
        wait_clock(pair, release + offset)
        for role in ROLES:
            shots[role].append(pair.capture(f"{label}_glow_{i}", role))
            times[role].append(game_ms(pair) - release)
    wait_clock(pair, release + acid.FX_CLEAR_MS)
    cleared = {r: pair.capture(f"{label}_cleared", r) for r in ROLES}

    pair.cursors()
    events = pair.host.tail.events_since(cursor, "BZ_EVENT", "ELEM_ACID_PUDDLE")
    report = measure([event.fields for event in events], names, shared)
    results[label] = report
    for role in ROLES:
        # Decode only after both cameras have finished their timed samples.
        baseline = read_png(base[role])
        first, second = (read_png(path) for path in shots[role])
        stable = acid.stable_glow_gain(baseline, first, second, read_png(cleared[role]),
                                       require_green=short == "factory")
        report[role] = {
            "capture_ms": times[role],
            "glow_gains": [round(acid.glow_gain(baseline, im), 4) for im in (first, second)],
            "stable_glow_gain": round(stable, 4),
        }
        report["checks"][role + "_visible"] = times[role][-1] < 5500 and stable >= acid.GLOW_MIN_GAIN
    failures.extend(f"{label} {key}" for key, ok in report["checks"].items() if not ok)


def run(pair) -> None:
    results = {}
    failures = []
    try:
        for short in ("factory", "sumpf"):
            name = "nazi_zombie_" + short
            if short == "sumpf" and name not in pair.config["setup"].get("enhanced", {}):
                results[short] = "skipped (no Shi No Numa lobby path)"
                continue
            with pair.match((), variant=short, shared_dvars=(("developer", "1"),)):
                pair.setup_lobby("enhanced", name)
                boot = start_map(pair, name)
                wait_parity(pair, boot["host"])
                for role in ROLES:
                    arrange(pair, pair.config[f"{role}_name"], "invuln 1")
                pair.wait_host(boot["host"], "BZ_EVENT", "ROUND_START", timeout=120)
                # Avoid freezing the long fade on Shi No Numa.
                wait_clock(pair, game_ms(pair) + (35000 if short == "sumpf" else 14000))
                pair.send("freeze_ai 1")
                # A lobby or loading screen alone cannot prove the guest logged
                # anything while the effects were on screen.
                active = pair.cursors()
                epochs = {r: (e.tail.generation, e.tail.epoch) for r, e in pair.endpoints.items()}
                for shared in (False, True):
                    compare(pair, short, shared, results, failures)
                finished = pair.cursors()
                for role in ROLES:
                    tail = pair.endpoints[role].tail
                    limits = fx_limit_lines(tail.slice(boot[role]))
                    results[f"{short}_{role}_limits"] = len(limits)
                    checks = {
                        "same_map_and_log": epochs[role] == (tail.generation, tail.epoch),
                        "log_advanced": finished[role] > active[role],
                        "no_fatal_error": not tail.fatal,
                    }
                    results[f"{short}_{role}_console"] = checks
                    failures.extend(f"{short} {role} {key}" for key, ok in checks.items() if not ok)
                    if limits:
                        failures.append(f"{short} {role} hit {len(limits)} FX limits")
    finally:
        for bundle in pair.bundles.values():
            bundle.meta["puddle_overlap"] = results
    if failures:
        raise ScenarioFailure("; ".join(failures))
