"""#282. Repeat the guest's sustained Der Riese stream and check both clients."""

from __future__ import annotations

import time

import _acid_puddle_fx as acid
from art_capture import game_ms
from waw_harness.client_log import fx_limit_lines
from waw_harness.coop import arrange, start_map, wait_parity
from waw_harness.scenarios import Scenario, ScenarioFailure

FACTORY = "nazi_zombie_factory"
SCENARIO = Scenario(
    id="coop_puddle_round",
    title="A guest holds the puddle cap through round 12 on Der Riese while the host watches",
    map_name=FACTORY,
    tiers=("nightly",),
    requires_peer=True,
    timeout_s=1800,
)


def _pressure(pair, report: dict) -> None:
    guest = pair.config["guest_name"]
    host = pair.config["host_name"]
    x, y, z = acid.STANDS["factory"].origin
    pair.send(f"set_round {acid.ROUND - 1}")
    for name in (host, guest):
        arrange(pair, name, "invuln 1")
    # The observer looks diagonally across the guest's landing spot. Both
    # players are inside the puddle radius so the approaching wave reaches it.
    watcher = f"teleport {x - 64} {y} {z} 28 37"
    sprayer = f"teleport {x} {y} {z} 90 {acid.SPRAY_PITCH}"
    arrange(pair, host, watcher)
    arrange(pair, guest, sprayer)
    arrange(pair, guest, f"give_weapon {acid.WEAPON}")
    time.sleep(2.5)

    cursors = pair.cursors()
    epochs = {r: (e.tail.generation, e.tail.epoch) for r, e in pair.endpoints.items()}
    tail = pair.host.tail
    start_ms = game_ms(pair)
    next_photo = 0
    while True:
        # Never interleave a screenshot or a log request with the blocking
        # mouse hold on the guest's single request channel.
        now = pair.cursors()
        for role, endpoint in pair.endpoints.items():
            if (endpoint.tail.generation, endpoint.tail.epoch) != epochs[role] or endpoint.tail.fatal:
                raise ScenarioFailure(f"{role} console reset, map reload or fatal error")
        begin = tail.first_since(cursors["host"], "BZ_EVENT", "ROUND_START", round=str(acid.ROUND))
        if tail.first_since(cursors["host"], "BZ_EVENT", "ROUND_START", round=str(acid.ROUND + 1)):
            break
        # Leave extra time for a two-player wave. The wall deadline also
        # covers a stopped game clock or a guest that cannot fire.
        tick = game_ms(pair)
        if (tick - start_ms > (acid.WARMUP_MAX_S + 2 * acid.ROUND_MAX_S) * 1000
                or time.monotonic() + acid.REFILL_S >= pair.deadline):
            raise ScenarioFailure(f"Guest stream did not clear round {acid.ROUND} in time")
        if begin and tick >= next_photo:
            pair.frames(f"round_{acid.ROUND}_{tick}")
            next_photo = tick + int(acid.FRAME_EVERY_S * 1000)
        roster = pair.players()
        pair.send(f"p{roster[host]['index']} {watcher}")
        index = roster[guest]["index"]
        pair.send(f"p{index} {sprayer}")
        refill = pair.send(f"p{index} refill_ammo")
        if refill.ack.fields.get("weapon") != acid.WEAPON:
            raise ScenarioFailure("Guest lost the Acid Sprayer")
        pair.endpoints["guest"].press("mouse1", acid.REFILL_S)

    stats, checks = acid.round_pressure(tail, cursors["host"], shooter=guest)
    report.update(stats, checks=checks, limits={})
    for role, endpoint in pair.endpoints.items():
        report["limits"][role] = len(fx_limit_lines(endpoint.tail.slice(cursors[role])))
        checks[role + "_log_advanced"] = now[role] > cursors[role]
        checks[role + "_no_drops"] = report["limits"][role] == 0
    failures = [label for label, passed in checks.items() if not passed]
    if failures:
        raise ScenarioFailure(", ".join(failures))


def run(pair) -> None:
    report = {"round": acid.ROUND}
    try:
        with pair.match((), variant="factory", shared_dvars=(("developer", "1"),)):
            pair.setup_lobby("enhanced", FACTORY)
            boot = start_map(pair, FACTORY)
            wait_parity(pair, boot["host"])
            pair.wait_host(boot["host"], "BZ_EVENT", "ROUND_START", round="1", timeout=120)
            _pressure(pair, report)
    finally:
        for bundle in pair.bundles.values():
            bundle.meta["puddle_round"] = report
