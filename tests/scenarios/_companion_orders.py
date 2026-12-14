"""Real Use orders and staged combat on Der Riese and Nacht."""

from __future__ import annotations

import math
import time

import _common as common
import _grenadier as gren
import _matrix
from _companion_tiers import _buy
from _companion_visuals import parse_companions
from art_capture import wait_until_ms
from waw_harness import oracles
from waw_harness.scenarios import Scenario


TARGET_HEALTH = 100000
LANES = {
    "factory": (common.FACTORY_OPEN_FLOOR, 270, (20, -85, 1), (-100, -95, 1)),
    # Keep Nacht's pinned walker clear of the nearby geometry.
    "prototype": ((-40, 205, 1), 270, (-64, 325, 1), (-125, 215, 1)),
}
# Stock spawn areas beyond the Companion's 1100u range from the order lane.
CRAWLER_PARK = {"factory": (-165, 1079, -65), "prototype": (-1215, 966, 0)}


def scenario(short: str) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"companion_orders_{short}",
        title=f"Real Use cycles Companion squad fire orders on {plan.map_name}",
        map_name=plan.map_name,
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS + (("bz_test_companion_fire_log", "1"),),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=240,
    )


def _look_at_companion(ctx) -> None:
    eye = oracles.parse_vec(ctx.probe("players")["eye"])
    (comp,) = parse_companions(ctx.probe("companions"))
    dx, dy, dz = (b - a for a, b in zip(eye, comp.origin))
    yaw = round(math.degrees(math.atan2(dy, dx)))
    pitch = round(math.degrees(math.atan2(52 + dz, math.hypot(dx, dy))))
    ctx.send(f"face {yaw} {-pitch}")


def _order_events(ctx, cursor: int):
    ctx.tail.poll()
    return [e for e in ctx.tail.events_since(cursor, "BZ_EVENT") if e.event_type == "COMPANION_ORDER"]


def _await_prompt(ctx):
    # A face ACK can arrive before the order worker's next 50ms game tick.
    for _ in range(12):
        probe = ctx.probe("companions")
        if probe.get("prompt"):
            return probe
        time.sleep(0.15)
    ctx.fail(f"No order prompt while looking at Companion: {probe}")


def _cycle(ctx, expected: str, owner: str, extra_hold_s: float = 0):
    # At low frame rates the game clock can run slower than the input driver's clock.
    _await_prompt(ctx)
    cursor = ctx.tail.cursor()
    with ctx.input.hold("f"):
        started = _game_time(ctx)
        held_ms = 0
        for _ in range(12):
            time.sleep(0.2)
            held_ms = _game_time(ctx) - started
            if held_ms >= 650:
                break
        ctx.require("full_hold", held_ms >= 650, f"{held_ms} game ms")
        if extra_hold_s:
            time.sleep(extra_hold_s)
        ctx.require("order_waits_for_release", not _order_events(ctx, cursor), "Use still held")
    event = ctx.wait_event("BZ_EVENT", "COMPANION_ORDER", since=cursor, timeout_s=5,
                           owner=owner, order=expected, source="use")
    events = _order_events(ctx, cursor)
    ctx.require("one_order_per_hold", events == [event], str([e.raw for e in events]))
    probe = ctx.probe("companions")
    ctx.require("owner_order", probe.get("order") == expected, str(probe))
    return probe


def _place(ctx, target, locomotion: str, health: int = TARGET_HEALTH) -> int:
    reply = ctx.send("spawn_zombie_at {} {} {} {} {}".format(*target, locomotion, health))
    return int(reply.ack.fields["t"])


def _zombie(ctx, locomotion: str, target) -> int:
    probe = ctx.probe("ai")
    raw = probe.get(locomotion, "-")
    ctx.require(f"{locomotion}_alive", raw != "-", str(probe))
    pos, health, crawler = raw.split("/")
    ctx.require(f"{locomotion}_in_lane", math.dist(oracles.parse_vec(pos), target) <= 8, raw)
    ctx.require(f"{locomotion}_stance", crawler == str(int(locomotion == "crawler")), raw)
    return int(health)


def _counts(probe):
    return int(probe["shots0"]), int(probe["hits0"])


def _game_time(ctx):
    return int(ctx.send("ping").ack.fields["t"])


def _check_wall_buy(ctx):
    samples = []
    # Approach the Nacht starting room's Kar98k from the middle of the room.
    for x in (-116, -132, -148, -164, -180, -196):
        common.stand_at(ctx, (x, 242, 1), 180)
        before = ctx.probe("wall_use")
        ctx.require("facing_kar98k_wall_buy", before.get("wall") == "kar98k", str(before))
        ctx.input.press("f", duration_s=0.25)
        after = ctx.probe("wall_use")
        activated = after.get("last_stock_use") != before.get("last_stock_use")
        samples.append({"x": x, "touching": before["touching"] == "1", "activated": activated})
        if activated:
            break
    common.record(ctx, "wall_buy_use_from_room", samples)
    ctx.require("wall_buy_activates_outside_brush",
                any(sample["activated"] and not sample["touching"] for sample in samples), str(samples))
    inventory = ctx.probe("weapons")["weapons"].split(",")
    ctx.require("stock_wall_buy_grants_kar98k", "kar98k" in inventory, str(inventory))


def _only_logged_misses(before: tuple[int, int], after: tuple[int, int], events: list[dict[str, str]]) -> bool:
    """Spare Crawlers permits deliberate misses (#396). Account for every shot between the probes."""
    shots, hits = before
    final, final_hits = after
    return final_hits == hits and final - shots == len(events) and all(
        event.get("shot") == str(number) and event.get("miss") == "1" and event.get("dmg") == "0"
        for number, event in enumerate(events, start=shots + 1)
    )


def _check_blocked_lane(ctx, walker):
    (comp,) = parse_companions(ctx.probe("companions"))
    point = tuple(round(v) for v in comp.origin)
    ctx.send("stage_companion 0 {} {} {} fire".format(*point))
    # Der Riese keeps the raised crawler at this spot on the bullet's path.
    x, y, z = (round(a + 0.7 * (b - a)) for a, b in zip(point, walker))
    in_lane = x, y, z + 16
    _place(ctx, in_lane, "move_crawler", health=1)
    walker_before = _zombie(ctx, "walker", walker)
    first = ctx.send("probe companions")
    start = int(first.ack.fields["t"])
    for _ in range(20):
        time.sleep(0.25)
        elapsed = _game_time(ctx) - start
        if elapsed >= 1300:
            break
    ctx.require("blocked_lane_duration", elapsed >= 1300, f"{elapsed} game ms")
    ctx.require("blocked_lane_crawler_unhurt", _zombie(ctx, "crawler", in_lane) == 1, str(in_lane))
    ctx.require("blocked_lane_walker_unhurt", _zombie(ctx, "walker", walker) == walker_before, str(walker_before))
    last = ctx.send("probe companions")
    ctx.require("blocked_lane_counters_present", bool(first.probes and last.probes), "Companion probes")
    first, last = first.probes[0], last.probes[0]
    # One log poll can contain events beyond an ACK. Bound the window by the actual probe lines.
    events = [e.fields for e in ctx.tail.events_since(first.offset, "BZ_EVENT", "COMPANION_FIRE", id=comp.ident)
              if e.offset < last.offset]
    before, after = _counts(first.fields), _counts(last.fields)
    common.record(ctx, "blocked_lane", {"before": before, "after": after, "shots": events})
    ctx.require("blocked_lane_only_misses", _only_logged_misses(before, after, events),
                f"shots/hits={before}->{after}, events={events}")


def run(ctx, short: str) -> None:
    camera, yaw, walker, crawler = LANES[short]
    spots = _matrix.PLANS[short].stations

    with ctx.step("hire_and_face_owned_companion"):
        common.arrange_solo(ctx, points=10000)
        _buy(ctx, "hire", 5000, spots)
        if short == "prototype":
            _check_wall_buy(ctx)
        owner = ctx.probe("players")["player"]
        common.stand_at(ctx, camera, yaw)
        time.sleep(0.3)
        ctx.input.press("f", duration_s=1.5)
        ctx.require("no_prompt_facing_away", not ctx.probe("companions").get("prompt"), "looking away")
        _look_at_companion(ctx)
        probe = _await_prompt(ctx)
        ctx.require("initial_order_and_prompt", (probe.get("order"), probe.get("prompt")) ==
                    ("fire_at_will", "Hold USE to order: SPARE CRAWLERS"), str(probe))

    with ctx.step("short_press_then_hold_to_spare_crawlers"):
        cursor = ctx.tail.cursor()
        ctx.input.press("f", duration_s=0.2)
        time.sleep(0.2)
        ctx.require("short_press_does_nothing", not _order_events(ctx, cursor), "200 ms Use")
        probe = _cycle(ctx, "spare_crawlers", owner, extra_hold_s=1.25)
        ctx.require("spare_hud_and_prompt", (probe.get("squad"), probe.get("order_hud"), probe.get("prompt")) ==
                    ("SQUAD 1: RIFLE", "SPARE CRAWLERS", "Hold USE to order: HOLD FIRE"), str(probe))
        time.sleep(0.6)
        ctx.capture("spare_crawlers_and_next_order")

    with ctx.step("walker_shot_while_crawler_survives"):
        _place(ctx, crawler, "crawler")
        before = _counts(ctx.probe("companions"))
        # At low frame rates 1.8 wall seconds can be only 1.1 game seconds.
        # Read the counters first so an acknowledged hit is reflected in the
        # subsequent health probes, even if it lands between two samples.
        start = _place(ctx, walker, "walker")
        wait_until_ms(ctx, start + 1800)
        after = _counts(ctx.probe("companions"))
        walker_health = _zombie(ctx, "walker", walker)
        crawler_health = _zombie(ctx, "crawler", crawler)
        ctx.require("walker_shot", walker_health < TARGET_HEALTH and after[1] > before[1],
                    f"walker health={walker_health}, shots/hits={before}->{after}")
        ctx.require("crawler_unhurt", crawler_health == TARGET_HEALTH, str(crawler_health))

    if short == "factory":
        with ctx.step("low_health_crawler_blocks_the_shot_lane"):
            _check_blocked_lane(ctx, walker)

    with ctx.step("hold_fire_stops_shots_and_hits"):
        hold = _cycle(ctx, "hold_fire", owner)
        ctx.require("hold_fire_hud", (hold.get("squad"), hold.get("order_hud")) == ("SQUAD 1: RIFLE", "HOLD FIRE"), str(hold))
        # Keep the walker in the lane that already demonstrated hits. Move the
        # saved crawler out of range so resuming fire has one known target.
        _place(ctx, CRAWLER_PARK[short], "move_crawler", health=1)
        before = _counts(hold)
        cursor = ctx.tail.cursor()
        start = _place(ctx, walker, "move_walker")
        for _ in range(30):
            time.sleep(0.35)
            held_ms = _game_time(ctx) - start
            if held_ms >= 3000:
                break
        ctx.require("hold_fire_duration", held_ms >= 3000, f"{held_ms} game ms")
        ctx.require("hold_fire_walker_unhurt", _zombie(ctx, "walker", walker) == TARGET_HEALTH, "walker within range")
        after = _counts(ctx.probe("companions"))
        ctx.require("hold_fire_no_shots_or_hits", after == before, f"shots/hits={before}->{after}")
        events = [e.raw for e in ctx.tail.events_since(cursor, "BZ_EVENT")
                  if e.event_type in ("COMPANION_FIRE", "COMPANION_HIT")]
        ctx.require("hold_fire_no_combat_events", not events, str(events))

    with ctx.step("fire_at_will_resumes"):
        probe = _cycle(ctx, "fire_at_will", owner)
        ctx.require("default_squad_hud", (probe.get("squad"), probe.get("order_hud")) == ("SQUAD 1: RIFLE", "FIRE AT WILL"), str(probe))
        for _ in range(12):
            time.sleep(0.25)
            after = _counts(ctx.probe("companions"))
            if after[1] > before[1]:
                break
        ctx.require("fire_at_will_shots_and_hits", after[0] > before[0] and after[1] > before[1],
                    f"shots/hits={before}->{after}")
        ctx.require("fire_at_will_walker_hurt", _zombie(ctx, "walker", walker) < TARGET_HEALTH, str(walker))

    with ctx.step("lethal_frag_resets_order"):
        _cycle(ctx, "spare_crawlers", owner)
        _cycle(ctx, "hold_fire", owner)
        # A real frag goes through the stock player damage and solo down path
        # without depending on a frozen actor's path through a window.
        gren.wait_spawn_frags(ctx)
        ctx.send("health 1")
        ctx.send("invuln 0")
        cursor = ctx.tail.cursor()
        gren.throw_at_feet(ctx, camera, wait_blast=False)
        reset = ctx.wait_event("BZ_EVENT", "COMPANION_ORDER", since=cursor, timeout_s=30,
                               owner=owner, order="fire_at_will", source="safety", reason="owner_downed")
        ctx.require("safety_reset", bool(reset), reset.raw)
        ctx.require("stock_down_counted", ctx.tail.dvar_history("player0downs", cursor)[-1:] == ["1"],
                    "player0downs")
