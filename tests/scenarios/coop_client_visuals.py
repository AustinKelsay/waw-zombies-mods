"""#123 / #131: what the remote client actually draws, compared with the host.

Two licensed clients on a real System Link match (Enhanced Mode), both with ``developer 1``:

1. Hellhound gait on Der Riese: each role films the same arranged run from a static camera and
   both must show an animating dog (``oracles.hellhound_gait_check``).
2. Acid / Cryo FX: host shoots while the client watches, then the roles swap. Both screens must
   show the element's own colours and agree (``oracles.elemental_fx_check``).
3. Shi No Numa: paired Hellhound and Acid / Cryo frames for review (its dark spawn hut is not calibrated for an
   automatic verdict) plus the same log scan.
4. The client's log may not miss an xanim, FX, material, model, script, or weapon the host loaded.

Reports BLOCKED without a configured second peer.
"""

from __future__ import annotations

import time

import _visuals as visuals
from waw_harness import capture
from waw_harness.client_log import fx_limit_lines, pair_asset_errors
from waw_harness.coop import arrange, start_map, wait_parity
from waw_harness.scenarios import Scenario, ScenarioFailure

FACTORY = "nazi_zombie_factory"
SUMPF = "nazi_zombie_sumpf"
ROLES = ("host", "guest")
SCENARIO = Scenario(
    id="coop_client_visuals",
    title="Host vs client: Hellhound gait, Acid/Cryo FX with roles swapped, client developer 1 asset log",
    map_name=FACTORY,
    tiers=("nightly",),
    requires_peer=True,
    timeout_s=1200,
)
DEVELOPER = (("developer", "1"),)
SUMPF_CAMERAS = {"host": (10500, 600, -520, 270, 6), "guest": (10560, 620, -520, 270, 6)}
SUMPF_TARGET = (10530, 430, -527)  # floor in the dog lane, roughly 180 units from both cameras
SUMPF_DOG = "spawn_dog_at 10605 430 -527 180 10300 430 -527"
OBSERVER_OFFSET = (-80, 0, 0)
SHOOTER_IDLE_WEAPON = "zombie_colt"


def name_of(pair, role: str) -> str:
    return pair.config[f"{role}_name"]


def image(pair, role: str, label: str) -> capture.Image:
    return capture.read_png(pair.capture(label, role))


def film(pair, role: str, label: str, command: str) -> list[tuple[float, capture.Image]]:
    """One arranged run filmed by ``role``; frame times are grab starts, so spacing is real."""
    pair.send(command)
    shots = []
    for i in range(visuals.GAIT_FRAMES):
        started = time.monotonic()
        shots.append((started, pair.capture(f"{label}_{i:02d}", role)))
        time.sleep(max(0.0, started + visuals.GAIT_INTERVAL_S - time.monotonic()))
    return [(t, capture.read_png(path)) for t, path in shots]


def place(pair, role: str, spot) -> None:
    arrange(pair, name_of(pair, role), "teleport {} {} {} {} {}".format(*spot))


def settle_players(pair) -> None:
    for role in ROLES:
        arrange(pair, name_of(pair, role), "invuln 1")
    time.sleep(visuals.INTRO_S)


def check_gait(pair, results: dict, failures: list[str]) -> None:
    lane = visuals.FACTORY_LANE
    place(pair, "host", lane.camera)
    place(pair, "guest", lane.observer_camera)
    time.sleep(1.5)
    backgrounds = {role: image(pair, role, "gait_background") for role in ROLES}
    for role in ROLES:
        check = visuals.grade_gait(film(pair, role, "gait", lane.spawn_command()), backgrounds[role])
        results[f"gait_{role}"] = check.as_dict()
        if not check.ok:
            failures.append(f"#123 {role}: {check.reason}")
    pair.send("freeze_ai 1")  # nothing else may wander through the FX views
    pair.send("spawn_dog_at -200 -900 1 0")


def shoot_and_watch(pair, element: str, shooter: str, *, sumpf: bool = False) -> tuple[dict, dict]:
    """Capture the baseline and the full burst of real clicks on both screens."""
    observer = "guest" if shooter == "host" else "host"
    if sumpf:
        for role in ROLES:
            spot = SUMPF_CAMERAS[role][:3]
            place(pair, role, (*spot, visuals.yaw_to(spot, SUMPF_TARGET), 20))
    else:
        stand = visuals.FX_STAND
        watch = tuple(a + b for a, b in zip(stand, OBSERVER_OFFSET))
        place(pair, shooter, (*stand, visuals.yaw_to(stand, visuals.FX_TARGET), 0))
        place(pair, observer, (*watch, visuals.yaw_to(watch, visuals.FX_TARGET), 0))
    arrange(pair, name_of(pair, shooter), f"give_weapon {visuals.ELEMENTS[element]}")
    arrange(pair, name_of(pair, observer), f"give_weapon {SHOOTER_IDLE_WEAPON}")
    time.sleep(2.5)
    label = ("sumpf_review_" if sumpf else "") + f"{element}_{shooter}_shoots"
    baseline = {role: image(pair, role, f"{label}_baseline") for role in ROLES}
    frames: dict = {role: [] for role in ROLES}
    since = pair.cursors()["host"]
    for shot in range(visuals.FX_SHOTS + 1):
        pair.endpoints[shooter].click(320, 240)  # screen centre: the view does not turn
        for i in range(visuals.FX_FRAMES_PER_SHOT - 1):
            for role in (observer, shooter):
                frames[role].append(image(pair, role, f"{label}_{shot}_{i}"))
    pair.wait_host(since, "BZ_EVENT", visuals.ELEMENT_EVENT[element], timeout=5, player=name_of(pair, shooter))
    time.sleep(visuals.FX_CLEAR_S)
    return baseline, frames


def check_fx(pair, results: dict, failures: list[str], *, sumpf: bool = False) -> None:
    for shooter in ROLES:
        for element in visuals.ELEMENTS:
            baseline, frames = shoot_and_watch(pair, element, shooter, sumpf=sumpf)
            if sumpf:
                # Preserve both complete bursts. The Factory crop and thresholds are lane-specific.
                results[f"sumpf_review_{element}_{shooter}_shoots"] = {role: len(frames[role]) for role in ROLES}
                continue
            best = {role: visuals.peak_fx_frame(element, baseline[role], frames[role]) for role in ROLES}

            check = visuals.grade_fx(element, (baseline["host"], best["host"]), (baseline["guest"], best["guest"]))
            results[f"fx_{element}_{shooter}_shoots"] = check.as_dict()
            if not check.ok:
                failures.append(f"#131 {element}, {shooter} shooting: {check.reason}")


def check_logs(pair, map_name: str, results: dict, failures: list[str]) -> None:
    pair.cursors()
    for role in ROLES:
        limits = fx_limit_lines(pair.endpoints[role].tail.text)
        results[f"fx_limits_{role}_{map_name}"] = len(limits)
        if limits:
            failures.append(f"#282 {role} on {map_name} hit {len(limits)} FX limits, first was {limits[0]}")
    paired = pair_asset_errors(pair.endpoints["guest"].tail.text, pair.endpoints["host"].tail.text)
    results[f"client_log_{map_name}"] = {"ok": paired.ok, "blocking": paired.summary(), "shared": len(paired.shared)}
    pair.bundles["guest"].write_json(f"asset_errors_{map_name}.json", paired.as_dict())
    if not paired.ok:
        failures.append(f"client-only missing assets on {map_name}: {paired.summary()}")


def run(pair) -> None:
    results: dict = {}
    failures: list[str] = []
    try:
        with pair.match((), variant="factory", shared_dvars=DEVELOPER):
            pair.setup_lobby("enhanced", FACTORY)
            boot = start_map(pair, FACTORY)
            wait_parity(pair, boot["host"])
            settle_players(pair)
            check_gait(pair, results, failures)
            check_fx(pair, results, failures)
            check_logs(pair, FACTORY, results, failures)
        if SUMPF in pair.config["setup"].get("enhanced", {}):
            with pair.match((), variant="sumpf", shared_dvars=DEVELOPER):
                pair.setup_lobby("enhanced", SUMPF)
                boot = start_map(pair, SUMPF)
                wait_parity(pair, boot["host"])
                settle_players(pair)
                for role in ROLES:
                    place(pair, role, SUMPF_CAMERAS[role])
                time.sleep(45)  # its intro fade starts late and variably; black frames are possible here
                for role in ROLES:
                    film(pair, role, "sumpf_gait_review", SUMPF_DOG)
                pair.send("freeze_ai 1")
                check_fx(pair, results, failures, sumpf=True)
                check_logs(pair, SUMPF, results, failures)
        else:
            results["sumpf"] = "skipped: no enhanced/nazi_zombie_sumpf setup path in WAW_COOP_CONFIG"
    finally:
        for bundle in pair.bundles.values():
            bundle.meta["visual_checks"] = results
    if failures:
        raise ScenarioFailure("; ".join(failures))
