"""Mystery Box union live checks (Base Zombies ADR-0012). RUN ON THE RIG.

``box_union_<map>`` boots one Stock Map with the union on (Enhanced Mode; Shi No Numa as a Gauntlet
Stage held in Prep, as ``companion_pack_gates_sumpf`` does) and:

- reads the live box list (``probe box``) and 120 draws from the live union chooser (``probe box_draw``):
  every import is in the box, the draws reach the imports, and Wonder Weapons stay rare;
- gives each gun this map imports through the test agent, fires it with a real left click at a pinned
  zombie and requires damage (the zombie loses health or dies), with a capture of the viewmodel;
- on Nacht and Verruckt fires the Wunderwaffe into three zombies and requires the ported chain
  (``BOX_TESLA_CHAIN``, two or more hit, all three dead), and burns a zombie with the Flamethrower;
- Pack-a-Punches one import at the Pack-a-Punch Station (Der Riese, which has none, fires its registered
  ``_upgraded`` imports instead);
- fails on any fatal console line or missing-asset line naming a box gun's asset.
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass

import _common as common
import _matrix
import box_weapons
from build_mod import STOCK_3X_AMMO_WEAPONS as STOCK_MAX
from waw_harness import oracles
from waw_harness.scenarios import Scenario

FUNDS = 60000
TARGET_HEALTH = 100000
TARGET_DISTANCE = 80
SHOTS = 6
TESLA_CLIP = 3
PLACE_TOLERANCE = 12
# "Could not load material" too: the engine names the Wunderwaffe's ammo counter itself (#286).
MISSING_RE = re.compile(r"(?i)(couldn't find|can't find|could not find|could not load|missing asset|unable to load|default ?model)")


@dataclass(frozen=True)
class Lane:
    stand: tuple[int, int, int]
    yaw: int


# Open lanes checked live for the Companion pack captures (``_companion_pack_gates``).
LANES = {
    "prototype": Lane((-40, 205, 1), 90),
    "asylum": Lane((-100, 120, 72), 180),
    "sumpf": Lane((11050, 390, -670), 90),
    "factory": Lane((-40, -260, 1), 90),
}
# One import per map Pack-a-Punched at the Pack-a-Punch Station (scripted Pack-a-Punch).
PAP = {
    "prototype": ("tesla_gun", "tesla_gun"),
    "asylum": ("kar98k_scoped_zombie", "kar98k_scoped_zombie"),
    "sumpf": ("springfield", "springfield"),
}
# Der Riese has no Pack-a-Punch Station: its stock machine needs power and every teleporter linked. Its fire
# loop instead gives and fires the three registered *_upgraded imports the machine hands back.
CHAIN_MAPS = ("prototype", "asylum")


def scenario(short: str) -> Scenario:
    dvars = common.ENHANCED_DVARS
    if short == "sumpf":
        # The exterior lane leaves every spawn volume: hold the Stage in Prep so the stock round
        # spawner never selects from an empty list. Gauntlet turns the same union on.
        dvars = _matrix.gauntlet_dvars(short) + (("gauntlet_test_prep_duration", "600"),)
    return Scenario(
        id=f"box_union_{short}",
        title=f"Mystery Box union on {_matrix.PLANS[short].map_name}: every import fires, chains, burns and upgrades",
        map_name=_matrix.PLANS[short].map_name,
        tiers=("nightly",),
        dvars=dvars,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=900.0 if short == "sumpf" else 600.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def ahead(lane: Lane, forward: int, side: int = 0) -> tuple[int, int, int]:
    angle = math.radians(lane.yaw)
    dx, dy = math.cos(angle), math.sin(angle)
    x, y, z = lane.stand
    return round(x + dx * forward - dy * side), round(y + dy * forward + dx * side), z


def target_health(ctx, name: str) -> int | None:
    """A named target's health from ``probe ai`` (``targetN=x,y,z/health/...``), or None once it is dead."""
    raw = ctx.probe("ai").get(name, "-")
    if raw in ("", "-"):
        return None
    return int(raw.split("/")[1])


def place(ctx, name: str, pos, health: int | None) -> None:
    for _attempt in range(3):
        ctx.send("spawn_zombie_at {} {} {} {}".format(*pos, name) + (f" {health}" if health else ""))
        ctx.send("freeze_ai 1")
        time.sleep(1.0)
        if target_health(ctx, name) is not None:
            return
    ctx.require(f"{name}_placed", False, str(ctx.probe("ai")))


def hold_weapon(ctx, weapon: str) -> None:
    ctx.send(f"give_weapon {weapon}")
    deadline = time.time() + 6.0
    current = ""
    while time.time() < deadline:
        current = ctx.probe("weapons").get("current", "")
        if current == weapon:
            break
        time.sleep(0.3)
    ctx.require(f"{weapon}_in_hand", current == weapon, current)
    common.settle(ctx, strict=False)


def fire(ctx, lane: Lane, seconds: float) -> None:
    ctx.send(f"face {lane.yaw} 4")
    ctx.refocus()
    with ctx.input.hold_button(1):
        time.sleep(seconds)


def fire_and_require_damage(ctx, short: str, lane: Lane, weapon: str, seconds: float = 0.25) -> None:
    pos = ahead(lane, TARGET_DISTANCE)
    common.stand_at(ctx, lane.stand, lane.yaw)
    place(ctx, "target0", pos, TARGET_HEALTH)
    hold_weapon(ctx, weapon)
    ctx.capture(f"{short}_{weapon}_viewmodel")
    # Review B1: whichever copy runs, a gun with an ADR-0005 file keeps its 3x maxAmmo.
    if weapon in STOCK_MAX:
        max_ammo = int(ctx.probe("weapons").get("max", "-1"))
        common.record(ctx, f"{short}_{weapon}_max_ammo", max_ammo)
        ctx.require(f"{short}_{weapon}_3x_max_ammo", max_ammo == 3 * STOCK_MAX[weapon], f"maxAmmo {max_ammo}")
    health = TARGET_HEALTH
    for shot in range(SHOTS):
        fire(ctx, lane, seconds)
        time.sleep(1.2)  # bolt rechamber / projectile flight
        health = target_health(ctx, "target0")
        if health is None or health < TARGET_HEALTH:
            common.record(ctx, f"{short}_{weapon}_hit", {"shots": shot + 1, "health": health if health is not None else "dead"})
            return
    ctx.require(f"{short}_{weapon}_damages", False, f"target still at {health} after {SHOTS} shots")


def require_box_list(ctx, short: str) -> None:
    box = ctx.probe("box")
    common.record(ctx, f"{short}_box", box)
    ctx.require("union_live", box.get("union") == "1", str(box))
    in_box = set(box.get("in_box", "").split(","))
    imports = {w for w, _code, _up in box_weapons.BOX_IMPORTS[_matrix.PLANS[short].map_name]}
    ctx.require("imports_in_box", imports <= in_box, f"missing {sorted(imports - in_box)}")
    ctx.require("specials_in_box", set(box_weapons.BOX_SPECIAL_PRIMARIES) <= in_box, str(sorted(in_box)))
    # The stock table may list the starting pistol (Shi No Numa, Der Riese); the chooser excludes it (draws below).
    ctx.require("no_boomerang", "bz_blade_boomerang" not in in_box, str(sorted(in_box)))
    draw = ctx.probe("box_draw")
    common.record(ctx, f"{short}_box_draw", draw)
    drawn = set(draw.get("drawn", "").split(","))
    ctx.require("draws_reach_imports", bool(imports & drawn), f"drawn {sorted(drawn)}")
    ctx.require("draws_never_the_pistol_or_boomerang", not ({"zombie_colt", "bz_blade_boomerang"} & drawn), str(sorted(drawn)))
    # 5 Wonder Weapons at weight 1 or 2 against 3 to 6 for the other guns (#308 groups): about 6% of draws.
    ctx.require("wonder_weapons_rare", int(draw.get("wonder", "0")) <= int(draw.get("draws", "0")) // 4, str(draw))


def held_clip(ctx) -> int:
    weapons = ctx.probe("weapons")
    clips = dict(item.rsplit(":", 1) for item in weapons.get("clips", "-").split(",") if ":" in item)
    return int(clips.get(weapons.get("current", ""), "-1"))


def reload_tesla_clip(ctx) -> int:
    """Reload with a real R; returns the clip once it refills (or after reloadTime and a margin)."""
    ctx.refocus()
    ctx.input.press("r", 0.1)
    deadline = time.monotonic() + 10.0  # reloadTime 6 s
    clip = held_clip(ctx)
    while time.monotonic() < deadline and (clip := held_clip(ctx)) != TESLA_CLIP:
        time.sleep(0.4)
    time.sleep(1.0)  # the last notetrack (back to idle)
    return clip


def wunderwaffe_chain(ctx, short: str, lane: Lane) -> None:
    common.stand_at(ctx, lane.stand, lane.yaw)
    # The preceding viewmodel check has already spent part of this clip.
    # Finish the stock reload animation before staging the three live targets.
    hold_weapon(ctx, "tesla_gun")
    if held_clip(ctx) != TESLA_CLIP:
        count = reload_tesla_clip(ctx)
        ctx.require("chain_reload_complete", count == TESLA_CLIP, f"clip {count}")
        ctx.capture(f"{short}_tesla_reloaded")
    names = ("target1", "target2", "target3")
    for name, side in zip(names, (0, -40, 40)):
        place(ctx, name, ahead(lane, 130, side), None)
    chain = None
    for _shot in range(TESLA_CLIP):  # a clip of 3; a projectile can pass between the pinned targets
        cursor = ctx.tail.cursor()
        fire(ctx, lane, 0.2)
        try:
            chain = ctx.wait_event("BZ_EVENT", "BOX_TESLA_CHAIN", since=cursor, timeout_s=6.0, map=_matrix.PLANS[short].map_name)
            break
        except Exception:  # noqa: BLE001 - ScenarioFailure: fire again
            time.sleep(1.0)
    ctx.require("chain_event", chain is not None, "no BOX_TESLA_CHAIN after 3 shots")
    common.record(ctx, f"{short}_tesla_chain", chain.fields)
    ctx.capture(f"{short}_tesla_chain")
    ctx.require("chain_hit_two_or_more", int(chain.fields.get("hit", "0")) >= 2, chain.raw)
    # Stock arc timing: each arc's kill waits 0.2-0.6 s x arc number plus 0.5 s of bolt travel.
    time.sleep(3.5)
    alive = [name for name in names if target_health(ctx, name) is not None]
    ctx.require("chain_killed_all_three", not alive, f"alive: {alive}")


def flamethrower_burn(ctx, short: str, lane: Lane) -> None:
    cursor = ctx.tail.cursor()
    fire_and_require_damage(ctx, short, lane, "m2_flamethrower_zombie", seconds=1.5)
    burns = ctx.tail.events_since(cursor, "BZ_EVENT", "ELEM_FLAME_DOT")
    common.record(ctx, f"{short}_flame_dot", [e.fields for e in burns[:3]])


def pack_a_punch(ctx, short: str) -> None:
    plan = _matrix.PLANS[short]
    gun, upgraded = PAP[short]
    hold_weapon(ctx, gun)
    common.open_station(ctx, "pap", spots=plan.stations)
    event = common.click_item(ctx, "pap", "btn_pap_single", "single_pap", spots=plan.stations)
    ctx.require(f"{gun}_pap_bought", event.fields.get("status") == "ok", event.raw)
    common.close_station(ctx)
    weapons = ctx.probe("weapons")
    common.record(ctx, f"{short}_after_pap", weapons)
    ctx.require(f"{gun}_pap_result_held", upgraded in weapons.get("weapons", "").split(","), str(weapons))


def require_clean_console(ctx) -> None:
    ctx.tail.poll()
    errors = ctx.tail.fatal_errors(0)
    ctx.require("no_fatal_console_lines", not errors, "; ".join(errors[:3]))
    assets = {name.lower() for name in (*box_weapons.BOX_XMODELS, *box_weapons.BOX_XANIMS, *box_weapons.BOX_MATERIALS,
                                        *box_weapons.BOX_STOCK_FX, *box_weapons.all_import_weapons())}
    bad = [line.strip() for line in ctx.tail.text.splitlines()
           if MISSING_RE.search(line) and any(name in line.lower() for name in assets)]
    ctx.require("no_missing_box_assets", not bad, "; ".join(bad[:3]))


def runner(short: str):
    lane = LANES[short]
    map_name = _matrix.PLANS[short].map_name

    def run(ctx) -> None:
        with ctx.step("arrange"):
            registered = ctx.wait_event("BZ_EVENT", "BOX_UNION_REGISTER", since=0, timeout_s=60.0, map=map_name)
            common.record(ctx, "box_union_register", registered.fields)
            common.arrange_solo(ctx, points=FUNDS)
            require_box_list(ctx, short)

        for weapon in box_weapons.import_weapons(map_name):
            with ctx.step(f"fire_{weapon}"):
                fire_and_require_damage(ctx, short, lane, weapon)

        if short in CHAIN_MAPS:
            with ctx.step("wunderwaffe_chain"):
                wunderwaffe_chain(ctx, short, lane)
            with ctx.step("flamethrower_burn"):
                flamethrower_burn(ctx, short, lane)

        if short in PAP:
            with ctx.step("pack_a_punch_import"):
                pack_a_punch(ctx, short)

        with ctx.step("assert_clean_console"):
            require_clean_console(ctx)

    return run
