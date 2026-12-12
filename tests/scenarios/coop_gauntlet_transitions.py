"""#130: keep a real two-player party across Stage Clear and Team Wipe."""

from __future__ import annotations

import random
import secrets
import time

from waw_harness.coop import arrange, assert_bounty_settled, assert_stage_entry, start_map, wait_parity
from waw_harness.scenarios import Scenario, ScenarioFailure

NACHT = "nazi_zombie_prototype"
DISPLAY = {
    "nazi_zombie_asylum": "Verruckt",
    "nazi_zombie_sumpf": "Shi No Numa",
    "nazi_zombie_factory": "Der Riese",
}
SCENARIO = Scenario(
    id="coop_gauntlet_transitions",
    title="System Link party reaches two queued Stages and returns after Team Wipe",
    map_name=NACHT,
    tiers=("nightly",),
    requires_peer=True,
    timeout_s=780,
)


def wait_stage(pair, cursors, map_name, stage, run_id, start_round):
    def arrived():
        for role, endpoint in pair.endpoints.items():
            try:
                assert_stage_entry(endpoint.tail.slice(cursors[role]), map_name, stage, run_id, start_round)
            except ScenarioFailure:
                return False
        return True

    pair.poll(arrived, 45, f"both endpoints entering Stage {stage} on {map_name}")


def verify_control(pair):
    for role, endpoint in pair.endpoints.items():
        name = pair.config[f"{role}_name"]
        before = pair.players()[name]
        if before["alive"] != "1" or before["downed"] == "1":
            raise ScenarioFailure(f"{role} did not spawn as a playable party member: {before}")
        for key in ("w", "s", "a", "d"):
            endpoint.press(key, 0.45)
            if pair.players()[name]["origin"] != before["origin"]:
                break
        else:
            raise ScenarioFailure(f"{role} did not move in response to input")


def run(pair):
    seed = int(pair.config.get("seed", secrets.randbits(32)))
    rest = list(DISPLAY)
    random.Random(seed).shuffle(rest)
    order = [NACHT, *rest]
    for bundle in pair.bundles.values():
        bundle.meta.update(seed=seed, cycle_order=order)
    common = (
        ("gauntlet_test_cycle_order", ",".join(order)),
        ("gauntlet_test_target_round", "4"),
        ("gauntlet_test_prep_duration", "16"),
    )

    # This scenario proves the default party-safe lobby hand-back (#130).
    with pair.match((*common, ("gauntlet_test_autoclear", "1"))):
        pair.setup_lobby("gauntlet", NACHT)
        boot = start_map(pair, NACHT)
        first = pair.wait_host(boot["host"], "GAUNTLET_EVENT", "STAGE_INIT", stage=1, map=NACHT, target_round=4)
        run_id = first.fields["run_id"]
        pair.wait_host(boot["host"], "GAUNTLET_EVENT", "SESSION_MODE", coop=1, systemlink=1, map=NACHT)
        wait_stage(pair, boot, NACHT, 1, run_id, 1)
        wait_parity(pair, boot["host"])
        verify_control(pair)
        for name in pair.players():
            arrange(pair, name, "points 6200")
        pair.frames("stage_1")
        previous_bounty = ""
        for stage, next_map in enumerate(order[1:3], start=2):
            cursors = pair.cursors()
            clear = pair.wait_host(cursors["host"], "GAUNTLET_EVENT", "STAGE_CLEAR", timeout=210,
                                   next_map=next_map, next_stage=stage)
            if previous_bounty:
                assert_bounty_settled(pair.host.tail.slice(boot["host"]), previous_bounty, 1500)
            pair.wait_host(cursors["host"], "GAUNTLET_EVENT", "STAGE_TRANSITION",
                           mode="coop", next_map=next_map, player_count=2)
            pair.wait_host(cursors["host"], "GAUNTLET_EVENT", "TRANSITION_PATH", path="stage_clear",
                           branch="coop_lobby", latched=1, players=2, next_map=next_map)
            pair.wait_host(cursors["host"], "GAUNTLET_EVENT", "TRANSITION_POLICY",
                           chosen="lobby", reason="real_party_default")
            pair.wait_host(cursors["host"], "GAUNTLET_EVENT", "LOBBY_HANDOFF", path="stage_clear",
                           step="next_level_queued", next_map=next_map)
            handoff_steps = pair.host.tail.events_since(cursors["host"], "GAUNTLET_EVENT", "LOBBY_HANDOFF")
            expected = ["closing_menus", "players_frozen", "settled", "exit_level", "exit_returned", "next_level_queued"]
            if [e.fields["step"] for e in handoff_steps] != expected:
                raise ScenarioFailure(f"Unexpected hand-back order: {handoff_steps}")
            start_round = int(clear.fields["completed_round"]) + 1
            status = f"NEXT STAGE: C1 S{stage} - {DISPLAY[next_map]} (Starting R{start_round})"
            saved = pair.host.tail.events_since(cursors["host"], "GAUNTLET_EVENT", "POINTS_SAVED")
            pair.handoff(cursors, next_map, status)
            pair.frames(f"lobby_for_stage_{stage}")
            boot = start_map(pair, next_map)
            wait_stage(pair, boot, next_map, stage, run_id, start_round)

            roll = pair.wait_host(boot["host"], "GAUNTLET_EVENT", "BOUNTY", stage=stage, players=2, event="roll")
            targets = {"sharpshooter": "60", "close_quarters": "23", "untouchable": "1", "elite_hunter": "3"}
            current = roll.fields["id"]
            if (current == previous_bounty or roll.fields.get("previous", "") != previous_bounty
                    or current not in targets or roll.fields["target"] != targets[current]
                    or roll.fields["progress"] != "0" or roll.fields["reward"] != "1500"):
                raise ScenarioFailure(f"Unexpected two-player bounty after {previous_bounty!r}: {roll.raw}")
            previous_bounty = current

            def carried():
                applied = pair.host.tail.events_since(boot["host"], "GAUNTLET_EVENT", "POINTS_APPLIED")
                saved_points = {e.fields["player"]: int(e.fields["points"]) for e in saved}
                return len(saved_points) == 2 and all(
                    any(e.fields["player"] == name and int(e.fields["points"]) >= points for e in applied)
                    for name, points in saved_points.items()
                )

            pair.poll(carried, 15, f"both players' carried points into Stage {stage}")
            wait_parity(pair, boot["host"])
            verify_control(pair)
            pair.frames(f"stage_{stage}")

    with pair.match((*common, ("gauntlet_test_force_wipe", "1"),
                     ("gauntlet_test_wipe_round", "1"), ("gauntlet_test_summary_delay", "10")), variant="wipe"):
        pair.setup_lobby("gauntlet", NACHT)
        boot = start_map(pair, NACHT)
        pair.wait_host(boot["host"], "GAUNTLET_EVENT", "RUN_RESET", handoff_cleared=1, progression_cleared=1)
        pair.wait_host(boot["host"], "GAUNTLET_EVENT", "RUN_SUMMARY")
        time.sleep(0.6)  # summary fade-in before sampling the two framebuffers
        pair.frames("run_summary")
        pair.wait_host(boot["host"], "GAUNTLET_EVENT", "TRANSITION_PATH", path="team_wipe",
                       branch="coop_lobby", latched=1, players=2, next_map=NACHT)
        pair.handoff(boot, "", "")
        pair.frames("lobby_after_wipe")
