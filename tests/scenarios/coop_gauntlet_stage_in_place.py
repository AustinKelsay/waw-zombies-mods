"""#130: the default map handoff on a genuine two-player LAN party.

Unlike gauntlet_coop_stage_in_place (one forced-co-op host), this must start
through a System Link lobby and observe the same Stage on both clients.
"""

from __future__ import annotations

from coop_gauntlet_transitions import NACHT, DISPLAY, wait_stage, verify_control
from waw_harness.coop import arrange, start_map, wait_parity
from waw_harness.scenarios import Scenario, ScenarioFailure

ASYLUM = "nazi_zombie_asylum"
ORDER = (NACHT, ASYLUM, "nazi_zombie_sumpf", "nazi_zombie_factory")
FUNDS = 60000  # above the points floor, so carried points must match exactly

SCENARIO = Scenario(
    id="coop_gauntlet_stage_in_place",
    title="Real System Link: default in-place Nacht to Verruckt handoff",
    map_name=NACHT,
    tiers=("nightly",),
    requires_peer=True,
    timeout_s=600,
)


def run(pair):
    with pair.match((
        ("gauntlet_coop_transition", "map"),
        ("gauntlet_test_cycle_order", ",".join(ORDER)),
        ("gauntlet_test_target_round", "4"),
        ("gauntlet_test_prep_duration", "25"),
        ("gauntlet_test_autoclear", "1"),
    ), variant="map"):
        pair.setup_lobby("gauntlet", NACHT)
        boot = start_map(pair, NACHT)
        first = pair.wait_host(boot["host"], "GAUNTLET_EVENT", "STAGE_INIT", stage=1, map=NACHT, target_round=4)
        run_id = first.fields["run_id"]
        pair.wait_host(boot["host"], "GAUNTLET_EVENT", "SESSION_MODE", coop=1, systemlink=1, map=NACHT)
        wait_stage(pair, boot, NACHT, 1, run_id, 1)
        wait_parity(pair, boot["host"])
        verify_control(pair)
        for name in pair.players():
            arrange(pair, name, f"points {FUNDS}")
        pair.frames("stage_1")
        cursors = pair.cursors()
        clear = pair.wait_host(cursors["host"], "GAUNTLET_EVENT", "STAGE_CLEAR", timeout=210,
                               next_map=ASYLUM, next_stage=2)
        pair.wait_host(cursors["host"], "GAUNTLET_EVENT", "TRANSITION_PATH", path="stage_clear",
                       branch="coop_changelevel", latched=1, systemlink=1, players=2, next_map=ASYLUM)
        saved = {e.fields["player"]: int(e.fields["points"]) for e in
                 pair.host.tail.events_since(cursors["host"], "GAUNTLET_EVENT", "POINTS_SAVED")}
        if len(saved) != 2 or min(saved.values()) < FUNDS:
            raise ScenarioFailure(f"Missing seeded points at the Stage Clear: {saved}")
        start_round = int(clear.fields["completed_round"]) + 1
        wait_stage(pair, cursors, ASYLUM, 2, run_id, start_round)
        pair.wait_host(cursors["host"], "BZT", "READY", timeout=90, map=ASYLUM)
        for name, points in saved.items():
            pair.wait_host(cursors["host"], "GAUNTLET_EVENT", "POINTS_APPLIED", timeout=25,
                           player=name, points=points, map=ASYLUM)
        wait_parity(pair, cursors["host"])
        verify_control(pair)
        pair.frames("stage_2")
