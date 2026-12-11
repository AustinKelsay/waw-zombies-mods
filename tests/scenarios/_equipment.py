"""Shared equipment carryover steps."""

from __future__ import annotations

import math
import time

import _common as common
import _world_state as ws
from waw_harness import bridge, oracles
from waw_harness.scenarios import Scenario

OWNER = "n_wavetest"  # the rig profile's player key
ATTACK_KEY = "j"  # the rig profile binds it to +attack
BETTY, MONKEY, FRAG = "mine_bouncing_betty", "zombie_cymbal_monkey", "stielhandgranate"
MOLOTOV, CLUSTER = "molotov", "bz_pap_cluster_grenade"
THROW_KEYS = {MONKEY: bridge.TACTICAL_KEY, MOLOTOV: bridge.TACTICAL_KEY, CLUSTER: "g"}
THROW_SPOT = {"factory": common.FACTORY_OPEN_FLOOR, "prototype": (40, 400, 1)}
MINE_STAND = {"factory": common.FACTORY_OPEN_FLOOR, "sumpf": (10448, 740, -527), "asylum": (1010, 300, 65)}
ZOMBIE_HEALTH = 200000
MAX_MINE_DAMAGE = 200 * ws.START_ROUND  # stock: round * randomintrange( 100, 200 )


def clips(ctx) -> dict[str, int]:
    raw = ctx.probe("weapons").get("clips", "-")
    return {} if raw == "-" else {k.lower(): int(v) for k, v in (item.rsplit(":", 1) for item in raw.split(","))}


def plant_and_trigger(ctx, short: str) -> None:
    x, y, z = MINE_STAND[short]
    ctx.send("freeze_ai 1")
    ctx.send(f"teleport {x} {y} {z} 90 0")
    before = clips(ctx)
    ctx.send(f"give_weapon {BETTY}")  # already held: this only switches to it
    time.sleep(1.5)
    ctx.require(f"{short}_betty_in_hand", ctx.probe("weapons")["current"] == BETTY, str(before))
    after = before
    for attempt in range(5):  # Shi No Numa may still be loading behind a black screen, with input ignored
        ctx.refocus()
        ctx.input.press(ATTACK_KEY, 0.6)  # a tap is too short for a mine
        time.sleep(3.0)  # planted, then 2 s to arm
        after = clips(ctx)
        ctx.capture(f"{short}_plant_{attempt}")
        if after.get(BETTY, 0) < before.get(BETTY, 0):
            break
    common.record(ctx, f"{short}_plant", {"before": before, "after": after})
    ctx.require(f"{short}_betty_planted", after.get(BETTY, 0) < before.get(BETTY, 0), f"{before} -> {after}")
    # A kill in Prep hits stock's unset drop counter (no zombies exist there in play), so it must survive.
    ctx.send(f"teleport {x} {y - 250} {z} 90 0")
    ctx.send(f"spawn_zombie_at {x} {y - 180} {z}")
    ctx.send(f"zombie_health {ZOMBIE_HEALTH}")
    ctx.send(f"spawn_zombie_at {x} {y} {z}")
    hurt: list = []
    deadline = time.monotonic() + 8.0
    while not hurt and time.monotonic() < deadline:
        zombies = oracles.parse_ai(ctx.probe("ai"))
        hurt = [s for s in zombies if 0 < s.health < ZOMBIE_HEALTH and ZOMBIE_HEALTH - s.health <= MAX_MINE_DAMAGE]
        time.sleep(0.4)
    common.record(ctx, f"{short}_zombies", [s.__dict__ for s in zombies])
    ctx.capture(f"{short}_after_betty")
    ctx.require(f"{short}_betty_hurt_the_zombie", bool(hurt), str(zombies))


def mine_scenario(short: str) -> Scenario:
    order = [short, *ws.other_maps(short)]
    return Scenario(
        id=f"equipment_gauntlet_mine_{short}",
        title=f"A carried Bouncing Betty goes off on nazi_zombie_{short}",
        map_name=f"nazi_zombie_{short}",
        tiers=("nightly",),
        dvars=ws.run_dvars(
            1, 1, order, ("gauntlet_test_prep_duration", "200"), ("gauntlet_bz_gear", f"{OWNER}=bt:2"),
        ),
        launch_cmd="+map",
        fresh_boot=True,  # the tough zombie must not reach another scenario
        timeout_s=240.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def run_mine(ctx, short: str) -> None:
    with ctx.step("arrive"):
        event = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=0, timeout_s=90.0)
        ctx.require("bettys_restored", "bt:2" in event.fields.get("gear", "").split(","), event.raw)
        ws.ready(ctx)
    with ctx.step("plant_and_trigger"):
        plant_and_trigger(ctx, short)


def throw_scenario(name: str, short: str, title: str, *extra: tuple[str, str]) -> Scenario:
    return Scenario(
        id=f"equipment_gauntlet_{name}",
        title=title,
        map_name=f"nazi_zombie_{short}",
        tiers=("nightly",),
        dvars=ws.run_dvars(1, 1, [short, *ws.other_maps(short)], ("gauntlet_test_prep_duration", "200"), *extra),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=240.0,
    )


def arrive(ctx, *expected: str) -> None:
    event = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=0, timeout_s=90.0)
    gear = event.fields.get("gear", "").split(",")
    ctx.require("restored", set(expected) <= set(gear), event.raw)
    ws.ready(ctx)
    time.sleep(9.0)  # spawn-in, and the carried-gear notices


def throw(ctx, short: str, weapon: str, *, hurts: bool) -> int:
    """One real throw at the feet; the frozen tough zombie beside it must lose health."""
    x, y, z = THROW_SPOT[short]
    # #356: a Molotov burns out in a few seconds, so its target must stay put: a firing target is
    # pinned to its spot and kept clear of the stock stuck-zombie cleanup that recycles it on Nacht.
    spawn = f"spawn_zombie_at {x} {y + 60} {z}" + (" firing_target" if weapon == MOLOTOV else "")
    ctx.send("freeze_ai 1")
    ctx.send(f"teleport {x} {y} {z} 90 70")
    ctx.send(spawn)
    ctx.send(f"zombie_health {ZOMBIE_HEALTH}")
    before = clips(ctx).get(weapon, 0)
    cursor = ctx.tail.cursor()
    ctx.refocus()
    ctx.input.press(THROW_KEYS[weapon], 0.3)
    after, deadline = before, time.monotonic() + 8.0
    while after == before and time.monotonic() < deadline:
        time.sleep(0.3)
        after = clips(ctx).get(weapon, 0)
    ctx.require(f"{weapon}_thrown", after == before - 1, f"{before} -> {after}")
    hurt: list = []
    if weapon == MOLOTOV:  # probe while the fire is still burning, before the first one-second wait
        hurt = [s for s in oracles.parse_ai(ctx.probe("ai")) if 0 < s.health < ZOMBIE_HEALTH]
    for i in range(0 if hurt else 6 if weapon == MONKEY else 14):
        time.sleep(1.0)
        if i in (0, 2, 5):
            ctx.capture(f"{weapon}_{i}s")
        zombies = oracles.parse_ai(ctx.probe("ai"))
        hurt = [s for s in zombies if 0 < s.health < ZOMBIE_HEALTH]
        if hurt:
            break
        if not zombies:  # on Nacht a spawned test zombie dies by itself within about 4 s
            ctx.send(spawn)
            ctx.send(f"zombie_health {ZOMBIE_HEALTH}")
    if hurt and weapon == MOLOTOV:
        ctx.capture(f"{weapon}_burning")
    if weapon == MONKEY and not hurt:
        # Stock resets the monkey's 8s fuse after it lands. Under load even
        # 14 wall-clock polls covered only 6.7 engine seconds. After the visual
        # captures, allow the full fuse in server time without a second bomb.
        for _ in range(2):
            ctx.wait_trace(ctx.start_trace("origin", 80))
            zombies = oracles.parse_ai(ctx.probe("ai"))
            hurt = [s for s in zombies if 0 < s.health < ZOMBIE_HEALTH]
            if hurt:
                break
    common.record(ctx, f"{weapon}_hurt", [s.__dict__ for s in hurt])
    if hurts:
        ctx.require(f"{weapon}_hurt_the_zombie", bool(hurt), str(ctx.probe("ai")))
    errors = ctx.tail.fatal_errors(0)
    ctx.require(f"{weapon}_no_script_errors", not errors, "; ".join(errors[:3]))
    return cursor


def grenade_total(ctx, pool: str, weapon: str) -> int:
    raw = ctx.probe("weapons").get("grenade_reserve", "-")
    reserve = {} if raw == "-" else {k: int(v) for k, v in (item.rsplit(":", 1) for item in raw.split(","))}
    return clips(ctx).get(weapon, 0) + reserve.get(pool, 0)


# #398: Monkey Bombs on every map. Where the throw happens on each map (open floor near the start).
LURE_SPOT = {"prototype": THROW_SPOT["prototype"], "asylum": MINE_STAND["asylum"], "sumpf": MINE_STAND["sumpf"],
             "factory": THROW_SPOT["factory"]}
LURE_PREP_S = 10  # a short Prep, so the round's own zombies come in through the windows to find_flesh()
LURE_WAIT_S = 180.0
LURE_NEAR_U = 250  # at the player: through its window and on find_flesh() (barriers are ~700+ u out on Nacht)


def lure_scenario(short: str) -> Scenario:
    return Scenario(
        id=f"equipment_gauntlet_monkey_lure_{short}",
        title=f"#398: a carried Monkey Bomb is thrown on nazi_zombie_{short} and lures the round's zombies",
        map_name=f"nazi_zombie_{short}",
        tiers=("nightly",),
        dvars=ws.run_dvars(
            1, 1, [short, *ws.other_maps(short)],
            ("gauntlet_test_prep_duration", str(LURE_PREP_S)), ("gauntlet_bz_gear", f"{OWNER}=mk:3"),
        ),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=420.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def run_lure(ctx, short: str) -> None:
    """Real round zombies in play, one real throw at the feet: the monkey lands, plays its song, and the
    point-of-interest code claims spots for zombies (``MONKEY_LURE attracted``) that walk to it."""
    with ctx.step("arrive"):
        arrive(ctx, "mk:3")
        ctx.require("three_held", clips(ctx).get(MONKEY) == 3, str(clips(ctx)))
        ctx.send("invuln 1")
        x, y, z = LURE_SPOT[short]
        ctx.send(f"teleport {x} {y} {z} 90 70")
    with ctx.step("zombies_in_play"):
        # The monkey draws within 1,536 u, and only zombies already through their window (on find_flesh()):
        # wait for one chasing the invulnerable player, well inside that radius.
        zombies: list = []
        close: list = []
        deadline = time.monotonic() + LURE_WAIT_S
        while not close and time.monotonic() < deadline:
            time.sleep(2.0)
            zombies = oracles.parse_ai(ctx.probe("ai"))
            close = [s for s in zombies if math.hypot(s.x - x, s.y - y) < LURE_NEAR_U]
        common.record(ctx, "zombies_before", [s.__dict__ for s in zombies])
        ctx.require("zombie_in_range", bool(close), f"no zombie within {LURE_NEAR_U} u of the player: {zombies}")
    with ctx.step("throw_and_lure"):
        cursor = ctx.tail.cursor()
        before = clips(ctx).get(MONKEY, 0)
        ctx.refocus()
        ctx.input.press(THROW_KEYS[MONKEY], 0.3)
        landed = ctx.wait_event("BZ_EVENT", "MONKEY_LANDED", since=cursor, timeout_s=20.0)
        common.record(ctx, "landed", landed.fields)
        ctx.require("one_thrown", clips(ctx).get(MONKEY, 0) == before - 1, f"{before} -> {clips(ctx)}")
        mx, my, _mz = (int(v) for v in landed.fields["origin"].split(","))
        near: list = []
        for i in range(6):
            time.sleep(1.0)
            if i in (1, 4):
                ctx.capture(f"lure_{i}s")
            zombies = oracles.parse_ai(ctx.probe("ai"))
            near = [s for s in zombies if math.hypot(s.x - mx, s.y - my) < 300]
        common.record(ctx, "zombies_at_monkey", [s.__dict__ for s in near])
        lure = ctx.wait_event("BZ_EVENT", "MONKEY_LURE", since=landed.offset, timeout_s=30.0)
        common.record(ctx, "lure", lure.fields)
        ctx.require("zombies_lured", int(lure.fields.get("attracted", "0")) >= 1, lure.raw)
        ctx.require("zombies_walk_to_it", bool(near), "no zombie within 300 u of the monkey")
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
