"""Companion visual capture on one stock map (#117): a full squad hired by real click, then looked at.

Frames are for a human: each Companion's body and hand weapon up close, the squad together, the SQUAD
HUD line and the Squad Station panel. The checks only prove that the frames show what they are named after.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import _common as common
import _matrix
import _visuals
from waw_harness.scenarios import Scenario, ScenarioFailure, wait_rendered

FUNDS = 50000
HIRE_PRICE = 5000
SQUAD = 3  # solo: squad cap 4 minus the player
ULTIMIS = ("char_rus_guard_chernova_zomb", "char_jap_impinf_officer_body_zomb", "char_ger_ansel_body_zomb")
MARINES = ("char_usa_marine_player_body2_1", "char_usa_marine_player_body1_1", "char_usa_marine_player_body2_1")
MODELS = {"prototype": MARINES, "asylum": MARINES, "sumpf": ULTIMIS, "factory": ULTIMIS}
VIEW_HALF_ANGLE = 40  # inside cg_fov 90
VIEW_RANGE = (24, 260)
MAX_HEIGHT_GAP = 64
PICTURE_WAIT_S = 240.0
MIN_VARIANCE = 20.0


@dataclass(frozen=True)
class Companion:
    ident: str
    origin: tuple[int, int, int]
    model: str
    down: bool


def parse_companions(fields: dict[str, str]) -> list[Companion]:
    """``probe companions`` rows, in hire order."""
    out = []
    for i in range(int(fields.get("count", "0"))):
        ident, origin, _yaw, model, down, _health = fields[f"c{i}"].split("/")
        x, y, z = (int(v) for v in origin.split(","))
        out.append(Companion(ident, (x, y, z), model, down == "1"))
    return out


def head_direction(probe: dict[str, str], slot: int) -> tuple[int, int]:
    """Signed look (left, down), in degrees relative to the standing model.

    j_head has an oblique bind pose. Project the neutral facing vector measured over
    the stock alert loop through its actual pitch/yaw/roll. A subtraction of Euler
    yaws alone sees a sideways tilt as a glance near vertical pitch.
    """
    pitch, yaw, roll = (math.radians(float(a)) for a in probe[f"head{slot}"].split(","))
    yaw -= math.radians(float(probe[f"c{slot}"].split("/")[2]))
    front, left, up = 0.38, 0.88, 0.21
    y = left * math.cos(roll) - up * math.sin(roll)
    z = left * math.sin(roll) + up * math.cos(roll)
    x, z = front * math.cos(pitch) + z * math.sin(pitch), z * math.cos(pitch) - front * math.sin(pitch)
    angle = math.degrees(yaw + math.atan2(y, x))
    return round((angle + 180) % 360 - 180), round(math.degrees(math.atan2(-z, math.hypot(x, y))))


def in_view(camera: tuple[int, int, int], yaw: float, target: tuple[int, int, int]) -> bool:
    dx, dy = target[0] - camera[0], target[1] - camera[1]
    off = (math.degrees(math.atan2(dy, dx)) - yaw + 180) % 360 - 180
    near, far = VIEW_RANGE
    return abs(off) <= VIEW_HALF_ANGLE and near <= math.hypot(dx, dy) <= far and abs(target[2] - camera[2]) <= MAX_HEIGHT_GAP


def scenario(short: str) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"companion_visuals_{short}",
        title=f"Companion squad capture on {plan.map_name}",
        map_name=plan.map_name,
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=480.0 if short == "sumpf" else 240.0,
        # Shi No Numa waits in run() instead, once the player cannot die behind the black screen.
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def _position(ctx) -> tuple[int, int, int]:
    x, y, z = (int(v) for v in ctx.probe("players")["origin"].split(","))
    return x, y, z


def _squad(ctx) -> list[Companion]:
    squad = parse_companions(ctx.probe("companions"))
    common.record(ctx, "squad", [vars(c) for c in squad])
    ctx.require("squad_size", len(squad) == SQUAD, str(squad))
    ctx.require("nobody_down", not any(c.down for c in squad), str(squad))
    return squad


def wait_for_picture(ctx, timeout_s: float = PICTURE_WAIT_S) -> None:
    """Shi No Numa stays black on the rig for 8 s to over 5 min after spawn, in Classic Mode too, with the game
    running underneath. Past the wait, record it and go on: only the frames are lost, the checks need no picture."""
    try:
        lit = wait_rendered(ctx.display, ctx.window, ctx.evidence.ensure() / ".render_probe.png", timeout_s, MIN_VARIANCE)
        common.record(ctx, "render_variance", round(lit, 1))
    except ScenarioFailure as exc:
        common.record(ctx, "frames_skipped", str(exc))


def look_at(ctx, label: str, targets: list[Companion]) -> None:
    """Face the targets' centre and capture it. A lone target must be in the frame; a tight spawn can
    spread the squad around its owner, so a group shot only records who is in it."""
    camera = _position(ctx)
    centre = tuple(sum(c.origin[i] for c in targets) // len(targets) for i in range(3))
    yaw = _visuals.yaw_to(camera, centre)
    ctx.send(f"face {yaw} 8")
    common.settle(ctx)
    shown = [c.ident for c in targets if in_view(camera, yaw, c.origin)]
    common.record(ctx, f"{label}_in_view", shown)
    if len(targets) == 1:
        ctx.require(f"{label}_in_view", bool(shown), f"camera {camera} yaw {yaw} target {targets[0].origin}")
    ctx.capture(label)


def run(ctx, short: str) -> None:
    plan = _matrix.PLANS[short]
    spots = plan.stations

    with ctx.step("arrange"):
        _matrix.require_parity(ctx)
        _matrix.require_companions_gate(ctx, plan, "1")
        common.arrange_solo(ctx, points=FUNDS)
        if short == "sumpf":
            wait_for_picture(ctx)

    with ctx.step("act_hire_squad"):
        cursor = ctx.tail.cursor()
        common.open_station(ctx, "arsenal", spots=spots)
        ctx.capture("arsenal_empty_squad")
        for _ in range(SQUAD):
            # No exact debit: a Companion already hired may score hits for its owner in the meantime.
            event = common.click_item(ctx, "arsenal", "btn_companion_hire", "hire", spots=spots)
            ctx.require("hired", (event.fields.get("status"), event.fields.get("cost")) == ("ok", str(HIRE_PRICE)), event.raw)
        common.settle(ctx)
        ctx.capture("arsenal_full_squad")
        event = common.click_item(ctx, "arsenal", "btn_companion_hire", "hire", spots=spots)
        ctx.require("fourth_hire_refused", event.fields.get("status") == "squad_full", event.raw)
        common.close_station(ctx)
        spawned = [e.fields.get("model") for e in ctx.tail.events_since(cursor, "BZ_EVENT", "COMPANION_SPAWN")]
        ctx.require("map_bodies", tuple(spawned) == MODELS[short], str(spawned))

    with ctx.step("capture_squad"):
        squad = _squad(ctx)
        look_at(ctx, f"{short}_squad", squad)
        for c in squad:
            look_at(ctx, f"{short}_{c.ident}_{c.model}", [c])

    with ctx.step("capture_after_warp"):
        # A teleport is a jump the squad must follow by warping behind its owner.
        cursor = ctx.tail.cursor()
        common.stand_at(ctx, spots["perks"])
        for c in squad:
            ctx.wait_event("BZ_EVENT", "COMPANION_WARP", since=cursor, timeout_s=10.0, id=c.ident)
        look_at(ctx, f"{short}_squad_after_warp", _squad(ctx))

    with ctx.step("record_rig_mount"):
        # Evidence for the deferred ADR-0007 bz_companion_rig, not a gate: the tag's axes are unknown offline.
        trace = ctx.start_trace("spine", 1)  # a refused command is a failure
        try:
            common.record(ctx, "j_spine4", ctx.wait_trace(trace))
        except ScenarioFailure as exc:
            ctx.require("game_alive_after_rig_trace", ctx.session.alive(), str(exc))
            common.record(ctx, "j_spine4", f"no tag data: {exc}")
