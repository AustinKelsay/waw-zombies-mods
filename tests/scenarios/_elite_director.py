"""The Elite director on every Stock Map and mode (Base Zombies ADR-0015, #106, #361).

Builds on ``_pack_leader`` and ``_elite``. The host is invulnerable and every zombie stays pinned (``freeze_ai 1``).
A round is cleared by knifing its own zombies: each is given 1 health (``zombie_health 1``; Zombie Variants keep
theirs), moved into knife range and knifed, never extra spawns. ``set_round n`` makes the next round n + 1 (stock
round_think() raises level.round_number when a round ends); it is sent only once the round's Elites are promoted,
because the director stops planning a round whose number has changed.

Each promoted Elite is held where it stands (``move_variant elite_<kind> <its origin> 0 hold``, refreshed every few
seconds): stock round_spawn_failsafe() reads the pin as stuck and would kill it with no attacker. An Elite is moved
only once it is past its window (``hunting=1``, let in with ``freeze_ai 0``): on Nacht der Untoten, one teleported
inside while still seeking its entrance gets a bad path, and stock zombie_assure_node() kills it with no attacker
(seen live, #361). Elites are killed by real knife kills at 1 health.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

import _common as common
import _pack_leader as pl
import _world_state as ws
from waw_harness.scenarios import Scenario

FUNDS = 20000
BRUTE = "elite_brute"
PREP_S = 8
HUD_Y = (132,)  # #407: every live Elite on one line at lane y 132; +18 in Zombie Gauntlet (under its badge)
GAUNTLET_HUD_SHIFT = 18


@dataclass(frozen=True)
class Floor:
    """Where the host stands, knifes and parks the Elites on a map: open floor along ``yaw``."""

    map_name: str
    spot: tuple[int, int, int]
    yaw: int
    max_run_cycle: int  # the stock "runN" cycles the map's table defines (Nacht der Untoten: 3)

    def ahead(self, units: int) -> tuple[int, int, int]:
        x, y, z = self.spot
        a = math.radians(self.yaw)
        return (round(x + units * math.cos(a)), round(y + units * math.sin(a)), z)

    @property
    def knife_target(self) -> tuple[int, int, int]:
        return self.ahead(48)

    @property
    def park(self) -> tuple[int, int, int]:
        return self.ahead(160)


# Nacht der Untoten's starting room: the line of the stock player start structs (x 0-72, y 240-496), floor z 1.
NACHT = Floor("nazi_zombie_prototype", (36, 300, 1), 90, 3)
# Verruckt's north start room: the stock north_spawn structs (x 1076-1137, y 121-394), floor z 65, short of the
# perk kiosk (its stand is at 1100, 418).
VERRUCKT = Floor("nazi_zombie_asylum", (1100, 160, 65), 90, 5)
DER_RIESE = Floor("nazi_zombie_factory", common.FACTORY_OPEN_FLOOR, 90, 5)


def enhanced_scenario(sid: str, title: str, floor: Floor, *, timeout_s: float) -> Scenario:
    return Scenario(
        id=sid, title=title, map_name=floor.map_name, tiers=("nightly",), dvars=common.ENHANCED_DVARS,
        launch_cmd="+map", fresh_boot=True, timeout_s=timeout_s,
    )


def gauntlet_scenario(sid: str, title: str, floor: Floor, *, cycle: int, stage: int, start_round: int,
                      target_round: int, roguelite: bool, timeout_s: float) -> Scenario:
    """Boots the map as a Stage of a Run in progress, from ``start_round``, with a short Prep Phase."""
    short = floor.map_name.removeprefix("nazi_zombie_")
    others = [m for m in ("prototype", "asylum", "sumpf", "factory") if m != short]
    extra = [("gauntlet_test_directive", "none"), ("gauntlet_test_target_round", str(target_round)), ("gauntlet_test_prep_duration", str(PREP_S))]
    if roguelite:
        extra.append(("gauntlet_roguelite", "1"))
    # One value per name: WaW's startup command buffer is bounded (see _hellhound_round).
    # The Run only resumes when the booted map sits at its Stage's place in the Cycle order.
    order = [*others[: stage - 1], short, *others[stage - 1 :]]
    dvars = dict(ws.run_dvars(cycle, stage, order, *extra))
    dvars.update(gauntlet_start_round=str(start_round), gauntlet_total_rounds=str(start_round - 1),
                 gauntlet_target_round=str(target_round))
    return Scenario(
        id=sid, title=title, map_name=floor.map_name, tiers=("nightly",), dvars=tuple(dvars.items()),
        launch_cmd="+map", fresh_boot=True, timeout_s=timeout_s,
    )


def hud_y(gauntlet: bool) -> int:
    return HUD_Y[0] + (GAUNTLET_HUD_SHIFT if gauntlet else 0)


def elite_line(kinds) -> str:
    """The one Elite line's text without colour codes: the kinds in shipped order, a repeat as "<KIND> xN"."""
    names = []
    for kind in ("BRUTE", "CHARGER", "VOLATILE"):
        n = sum(1 for k in kinds if k == kind)
        if n:
            names.append(kind if n == 1 else f"{kind} x{n}")
    return " / ".join(names) or "-"


def arrange(ctx, floor: Floor, *, set_round: int | None = None) -> int:
    """Invulnerable host on the open floor, AI pinned, every scheduled Elite a Brute (``pin_elite brute``: the
    round draws among the shipped kinds); optionally ``set_round`` during the first round."""
    common.arrange_solo(ctx, points=FUNDS)
    ctx.send("pin_elite brute")
    ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=120.0)
    if set_round is not None:
        ctx.send(f"set_round {set_round}")
    pl.stand(ctx, floor.spot, floor.yaw)
    return ctx.tail.cursor()


def knife_one(ctx, floor: Floor) -> None:
    """One pinned zombie moved into knife range at 1 health and knifed."""
    ctx.send("zombie_health 1")
    ctx.send("spawn_zombie_at {} {} {} firing_target".format(*floor.knife_target))
    ctx.send("freeze_ai 1")
    pl.stand(ctx, floor.spot, floor.yaw)
    ctx.refocus()
    ctx.input.press("v", 0.15)


def clear_until(ctx, floor: Floor, since: int, round_num: int, *, timeout_s: float = 420.0, tick=None) -> None:
    """Knife the round's own zombies until ``round_num`` starts. ``tick()`` runs each pass (e.g. to hold Elites)."""
    started = None
    deadline = time.monotonic() + timeout_s
    while started is None and time.monotonic() < deadline:
        if tick is not None:
            tick()
        if int(pl.variant(ctx).get("zombies", "0")) > 0:
            knife_one(ctx, floor)
        time.sleep(0.8)
        ctx.tail.poll()
        started = ctx.tail.first_since(since, "BZ_EVENT", "ROUND_START", round=str(round_num))
    ctx.require(f"round_{round_num}_started", started is not None, f"round {round_num} did not start in time")


def live_elites(ctx) -> list[tuple[str, int]]:
    """(id, health) of every live Elite."""
    out = []
    for item in pl.variant(ctx).get("variants", "-").split("|"):
        vid, _, rest = item.partition("/")
        if vid.startswith("elite_"):
            out.append((vid, int(rest.split("/")[0])))
    return out


def elite_events(ctx, since: int, event: str, round_num: int | None = None) -> list:
    found = pl.variant_events(ctx, since, event)
    if round_num is not None:
        found = [e for e in found if e.fields.get("round") == str(round_num)]
    return found


def wait_plan(ctx, since: int, round_num: int, timeout_s: float = 30.0):
    plan = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=timeout_s, event="plan", round=str(round_num))
    common.record(ctx, f"plan_round_{round_num}", plan.raw)
    return plan


def check_plan(ctx, plan, *, count: int, mode: str) -> None:
    f = plan.fields
    total = int(f["total"])
    want = ",".join(str(-(-i * total // (count + 1))) for i in range(1, count + 1))
    ctx.require(f"plan_{f['round']}_count_{count}", f.get("count") == str(count), plan.raw)
    ctx.require(f"plan_{f['round']}_mode_{mode}", f.get("mode") == mode, plan.raw)
    ctx.require(f"plan_{f['round']}_thresholds_spread", f.get("thresholds") == want and total > 0, f"{plan.raw} want {want}")


def first_elite_origin(ctx) -> tuple[int, int, int] | None:
    for item in pl.variant(ctx).get("variants", "-").split("|"):
        parts = item.split("/")
        if parts[0].startswith("elite_") and len(parts) >= 3:
            x, y, z = (int(float(v)) for v in parts[2].split(","))
            return (x, y, z)
    return None


def hold_in_place(ctx) -> None:
    """Refresh the first live Elite's hold where it stands (the stock failsafe skips it for 5 s after)."""
    spot = first_elite_origin(ctx)
    if spot is not None:
        ctx.send("move_variant {} {} {} {} 0 hold".format(BRUTE, *spot))


def wait_promotions(ctx, floor: Floor, since: int, round_num: int, n: int, *, timeout_s: float = 420.0) -> list:
    """Knife the round's other zombies (keeping the spawns coming) until its n Elites are promoted, holding the
    first live one in place meanwhile (only the first can be addressed by id; the last is checked at once)."""
    promotes: list = []
    last_hold = 0.0
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        promotes = elite_events(ctx, since, "promote", round_num)
        if len(promotes) >= n:
            break
        if promotes and time.monotonic() - last_hold >= 3.0:
            hold_in_place(ctx)
            last_hold = time.monotonic()
        state = pl.variant(ctx)
        if int(state.get("zombies", "0")) > 0:
            knife_one(ctx, floor)
        time.sleep(0.8)
    ctx.require(f"round_{round_num}_promoted_{n}", len(promotes) >= n, f"{len(promotes)} of {n}: {pl.variant(ctx)}")
    common.record(ctx, f"promote_round_{round_num}", [e.raw for e in promotes])
    return promotes


def check_promotions(ctx, promotes, *, health: int, plan) -> None:
    thresholds = [int(t) for t in plan.fields["thresholds"].split(",")]
    for i, p in enumerate(promotes):
        f = p.fields
        ctx.require(f"promote_{f['round']}_{i}_health", f.get("health") == str(health), p.raw)
        ctx.require(f"promote_{f['round']}_{i}_runs", f.get("move") == "run", p.raw)
        ctx.require(f"promote_{f['round']}_{i}_not_forced", f.get("forced") == "0", p.raw)
        ctx.require(f"promote_{f['round']}_{i}_at_its_threshold", int(f.get("spawned", "-1")) >= thresholds[i], p.raw)
    ctx.require("no_spawned_variant", pl.variant_events(ctx, plan.offset, "spawn") == [], "")


def check_readable(ctx, since: int, floor: Floor, n: int, *, gauntlet: bool) -> dict[str, str]:
    """The pulse is loaded on this map, every Elite is on the one HUD line (#407), none sprints, and its run cycle is
    one the map defines."""
    fx = [e for e in pl.variant_events(ctx, since, "fx") if e.fields.get("id") == BRUTE]
    ctx.require("pulse_logged", len(fx) >= n, str([e.raw for e in fx]))
    ctx.require("pulse_loaded_on_this_map", all(e.fields.get("loaded") == "1" for e in fx), str([e.raw for e in fx]))
    shows = [e for e in pl.variant_events(ctx, since, "hud") if e.fields.get("state") == "show"]
    ys = sorted(int(e.fields["y"]) for e in shows)
    want_ys = [hud_y(gauntlet)] * n
    ctx.require("hud_one_line", ys[:n] == want_ys, f"{ys} want {want_ys}")
    state = pl.variant(ctx)
    want_hud = "|".join(f"{i}:BRUTE" for i in range(n))
    ctx.require("hud_lists_every_elite", state.get("elite_hud") == want_hud, str(state))
    ctx.require("hud_line_text", state.get("elite_line") == elite_line(["BRUTE"] * n), str(state))
    ctx.require("elites_alive", len(live_elites(ctx)) == n, str(state))
    ctx.require("never_sprints", state.get("move") == "run" and state.get("sprint_anim") == "0", str(state))
    run = state.get("run", "-")
    ctx.require("run_cycle_on_this_map", run.startswith("run") and 1 <= int(run[3:]) <= floor.max_run_cycle, str(state))
    common.record(ctx, "readable_state", state)
    return state


def let_in(ctx, timeout_s: float = 150.0) -> dict[str, str]:
    """AI free until the (first) Elite is past its window and hunting the invulnerable host, then pinned again."""
    ctx.send("freeze_ai 0")
    state = pl.variant(ctx)
    deadline = time.monotonic() + timeout_s
    try:
        while time.monotonic() < deadline and state.get("hunting") != "1":
            time.sleep(1.0)
            state = pl.variant(ctx)
            ctx.require("elite_alive_while_let_in", bool(live_elites(ctx)), str(state))
    finally:
        ctx.send("freeze_ai 1")
    ctx.require("elite_past_its_window", state.get("hunting") == "1", str(state))
    common.record(ctx, "let_in", state)
    return state


def capture_elite(ctx, floor: Floor, label: str) -> None:
    """The held (hunting) Elite parked 160 units ahead, facing the host, for its pulse and HUD line."""
    ctx.send("move_variant {} {} {} {} 0 {} hold".format(BRUTE, *floor.park, (floor.yaw + 180) % 360))
    pl.stand(ctx, floor.spot, floor.yaw)
    ctx.send(f"face {floor.yaw} 5")
    time.sleep(1.0)
    ctx.capture_burst(label, 8, 0.2)


def knife_elite(ctx, floor: Floor) -> None:
    """One live Elite moved into knife range at 1 health and knifed (a real melee kill: full damage)."""
    ctx.send("move_variant {} {} {} {} 1 {} hold".format(BRUTE, *floor.knife_target, (floor.yaw + 180) % 360))
    ctx.send("freeze_ai 1")
    pl.stand(ctx, floor.spot, floor.yaw)
    ctx.refocus()
    ctx.input.press("v", 0.15)


def kill_elites(ctx, floor: Floor, since: int, *, timeout_s: float = 120.0) -> list:
    """Knife every live Elite; returns their reward events."""
    deadline = time.monotonic() + timeout_s
    while live_elites(ctx) and time.monotonic() < deadline:
        knife_elite(ctx, floor)
        time.sleep(1.0)
    ctx.require("elites_knifed", not live_elites(ctx), str(pl.variant(ctx)))
    rewards = [e for e in pl.variant_events(ctx, since, "reward") if e.fields.get("id") == BRUTE]
    common.record(ctx, "rewards", [e.raw for e in rewards])
    return rewards


def check_no_elite_round(ctx, since: int, round_num: int) -> None:
    ctx.require(f"no_plan_round_{round_num}", elite_events(ctx, since, "plan", round_num) == [], "")
    ctx.require(f"no_promote_round_{round_num}", elite_events(ctx, since, "promote", round_num) == [], "")
