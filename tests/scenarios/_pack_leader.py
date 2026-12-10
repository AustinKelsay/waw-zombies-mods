"""Pack Leader in a forced Hellhound Round, Enhanced Mode (Base Zombies ADR-0013, #267, #268).

Extends the stock Hellhound Round check in ``_hellhound_round`` / ``hellhound_round_factory``. That one
waits for Zombie Gauntlet's high-round schedule and lets the test autoclear kill everything; this one
forces the Hellhound Round number in Enhanced Mode and keeps every kill a real knife or shot.

Arrange: ``dog_round <n>`` makes the round after round 1 Hellhound Round n (round_number n-1, the stock
level.next_dog_round n; Shi No Numa's staged copy keeps it there too since #268). Round 1 then ends through real knife kills of its own zombies, as in
``grenadier_capacity``. Hellhounds are given 1 health with ``zombie_health 1`` (Zombie Variants keep
theirs), parked and shot; the Pack Leader is moved with ``move_variant``; Power-ups are dropped by name
through the patched stock ``powerup_drop()`` and grabbed by standing in them.
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass

import _common as common
from waw_harness import oracles
from waw_harness.scenarios import Scenario

FUNDS = 20000
FLOOR = common.FACTORY_OPEN_FLOOR  # open courtyard floor, away from every kiosk trigger
SHOT_RANGE = 160
DOG_PITCH = 18  # eye 60 above the floor, a hound's body about 20: atan(40 / 120)
ROUND_ONE_TIMEOUT_S = 240.0


@dataclass(frozen=True)
class Layout:
    """Where a map's Pack Leader check stands, parks hounds, shoots the Pack Leader and drops Power-ups."""

    map_name: str
    floor: tuple[int, int, int]
    yaw: int  # the host faces the knife target and the parked hound along this yaw
    shot_stand: tuple[int, int, int]
    shot_yaw: int  # the Pack Leader is moved shot_range units along it
    shot_range: int
    melee_range_dvar: bool  # Der Riese's dog_round_start() sets ai_meleeRange 100; Shi No Numa's does not

    def ahead(self, units: int, spot=None, yaw=None) -> tuple[int, int, int]:
        x, y, z = spot if spot is not None else self.floor
        a = math.radians(self.yaw if yaw is None else yaw)
        return (round(x + units * math.cos(a)), round(y + units * math.sin(a)), z)

    @property
    def knife_target(self) -> tuple[int, int, int]:
        return self.ahead(48)

    @property
    def dog_target(self) -> tuple[int, int, int]:
        return self.ahead(120)

    @property
    def drop_spot(self) -> tuple[int, int, int]:
        return self.ahead(-120)

    @property
    def shot_target(self) -> tuple[int, int, int]:
        return self.ahead(self.shot_range, self.shot_stand, self.shot_yaw)


DER_RIESE = Layout("nazi_zombie_factory", FLOOR, 90, FLOOR, 0, SHOT_RANGE, True)
# Shi No Numa's starting hut: the hound lane of coop_client_visuals (open floor y=430..600 at x=10500), where
# the hounds are shot and the Pack Leader is shot too, 120u down it at (10500, 480). Live, shots 120u the
# other way (+y) did not reach it, and the end of _companion_tiers' 115u lane (x=10714) is outside the stock
# playable_area, where stock powerup_drop() discards the Max Ammo.
SHI_NO_NUMA = Layout("nazi_zombie_sumpf", (10500, 600, -527), 270, (10500, 600, -527), 270, 120, False)


def scenario(sid: str, title: str, *, timeout_s: float, map_name: str = "nazi_zombie_factory") -> Scenario:
    return Scenario(
        id=sid,
        title=title,
        map_name=map_name,
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=timeout_s,
    )


def variant_events(ctx, since: int, event: str) -> list:
    ctx.tail.poll()
    return [e for e in ctx.tail.events_since(since, "BZ_EVENT", "VARIANT") if e.fields.get("event") == event]


def arrange_hellhound_round(ctx, dog_round: int, layout: Layout = DER_RIESE) -> int:
    """Invulnerable host on the open floor, AI pinned; the round after round 1 is Hellhound Round n."""
    common.arrange_solo(ctx, points=FUNDS)
    ctx.send(f"dog_round {dog_round}")
    stand(ctx, layout.floor, layout.yaw)
    return ctx.tail.cursor()


def clear_round_one(ctx, dog_round: int, since: int, layout: Layout = DER_RIESE) -> None:
    """Knife round 1's own zombies (moved into knife range, never extra spawns) until round n starts."""
    started = None
    deadline = time.monotonic() + ROUND_ONE_TIMEOUT_S
    while started is None and time.monotonic() < deadline:
        if oracles.parse_ai(ctx.probe("ai")):
            ctx.send("spawn_zombie_at {} {} {} firing_target".format(*layout.knife_target))
            ctx.send("freeze_ai 1")
            ctx.refocus()
            ctx.input.press("v", 0.15)
        time.sleep(0.8)
        ctx.tail.poll()
        started = ctx.tail.first_since(since, "BZ_EVENT", "ROUND_START", round=str(dog_round))
    ctx.require(f"round_{dog_round}_started", started is not None, "round 1 did not end in time")
    if not layout.melee_range_dvar:
        state = variant(ctx)
        ctx.require("stock_dog_round_started", state.get("dog_round") == "1", str(state))
        return
    melee = ctx.tail.wait_until(lambda t: t.dvar_snapshot().get("ai_meleeRange") == "100", 30, alive=ctx.session.alive)
    ctx.require("stock_dog_round_started", bool(melee), "dog_round_start() never set ai_meleeRange 100")


def stand(ctx, spot, yaw: int) -> None:
    """Teleport the host; a nearby zombie may push it a few units, so accept 16u."""
    x, y, z = (int(v) for v in spot)
    ctx.send(f"teleport {x} {y} {z} {yaw} 0")
    got = ctx.probe("players").get("origin", "")
    px, py = (float(v) for v in got.split(",")[:2])
    ctx.require("arranged_origin", abs(px - x) <= 16 and abs(py - y) <= 16, got)


def variant(ctx) -> dict[str, str]:
    return ctx.probe("variant")


def wait_game_ms(ctx, ms: int, wall_timeout_s: float = 180.0) -> dict[str, str]:
    """Let ms of game time pass (the rig's game clock can run well behind the wall clock)."""
    start = int(variant(ctx)["t"])
    deadline = time.monotonic() + wall_timeout_s
    state = variant(ctx)
    while int(state["t"]) - start < ms and time.monotonic() < deadline:
        time.sleep(1.0)
        state = variant(ctx)
    ctx.require(f"game_time_{ms}ms_passed", int(state["t"]) - start >= ms, f"{start} -> {state['t']}")
    return state


def vec(raw: str) -> tuple[float, float, float]:
    x, y, z = (float(v) for v in raw.split(","))
    return x, y, z


def knife_dogs_until_only_the_pack_leader(ctx, timeout_s: float = 180.0, layout: Layout = DER_RIESE) -> dict[str, str]:
    """Every Hellhound of the round dead and none left to come, with the Pack Leader alive."""
    stand(ctx, layout.floor, layout.yaw)
    reload(ctx)
    shots = 0
    deadline = time.monotonic() + timeout_s
    settled = 0
    state = variant(ctx)
    while time.monotonic() < deadline:
        state = variant(ctx)
        if state.get("dogs") == "0" and state.get("zombie_total") == "1":
            settled += 1
            if settled >= 3:
                return state
            time.sleep(1.0)
            continue
        settled = 0
        if int(state.get("dogs_ready", "0")) > 0:
            ctx.send("zombie_health 1")
            # Parked with a goal on its own spot (ignoreall) and shot, never knifed: a melee press near a
            # hound mid-attack takes the stock neck-snap save, whose delete races stock
            # stop_dog_sound_on_death() into a script runtime error.
            ctx.send("spawn_dog_at {0} {1} {2} {3} {0} {1} {2}".format(*layout.dog_target, (layout.yaw + 180) % 360))
            ctx.send("freeze_ai 1")
            ctx.send("face {} {}".format(layout.yaw, DOG_PITCH))
            ctx.refocus()
            with ctx.input.hold_button(1):
                time.sleep(0.08)
            shots += 1
            if shots % 6 == 0:
                reload(ctx)
        time.sleep(0.6)
    ctx.require("hounds_cleared", False, str(state))
    return state


def wait_drops(ctx, name: str, present: bool, timeout_s: float = 30.0) -> bool:
    return bool(ctx.tail.wait_until(lambda t: (name in variant(ctx).get("drops", "").split(",")) == present,
                                    timeout_s, alive=ctx.session.alive))


def grab_powerup(ctx, name: str, layout: Layout = DER_RIESE) -> None:
    """A stock Power-up dropped beside the host, seen on the ground, then grabbed by stepping onto it."""
    spot = layout.drop_spot
    ctx.send("drop_powerup {} {} {} {}".format(name, *spot))
    ctx.require(f"{name}_dropped", wait_drops(ctx, name, True), str(variant(ctx)))
    stand(ctx, spot, layout.yaw)
    ctx.require(f"{name}_grabbed", wait_drops(ctx, name, False), str(variant(ctx)))
    stand(ctx, layout.floor, layout.yaw)


def reload(ctx) -> None:
    """A real reload (R), so the hounds' and earlier shots never leave the pistol clip empty."""
    ctx.refocus()
    ctx.input.press("r", 0.1)
    wait_game_ms(ctx, 3000)


def shoot_pack_leader(ctx, hp_before: int, health: int | None = None, layout: Layout = DER_RIESE) -> dict[str, str]:
    """Real body shots (up to six aims) at the pinned Pack Leader layout.shot_range units ahead of the
    host, stopping at the first that lands."""
    target = layout.shot_target
    extra = f" {health}" if health is not None else ""
    ctx.send("move_variant {} {} {}{}".format(*target, extra))
    ctx.send("freeze_ai 1")
    reload(ctx)
    state = variant(ctx)
    # Eye height 60, torso about 40 up: aim slightly down.
    for pitch in (round(math.degrees(math.atan2(20, layout.shot_range))), 4, 11, 7, 2, 14):
        stand(ctx, layout.shot_stand, layout.shot_yaw)
        ctx.send(f"face {layout.shot_yaw} {pitch}")
        # #356: an 80 ms click could be dropped under load and miss the aim; hold 0.3 s (one round from
        # the semi-auto pistol) and pull again if the clip did not drop.
        for pull in range(2):
            before = held_clip(ctx)
            ctx.refocus()
            with ctx.input.hold_button(1):
                time.sleep(0.3)
            time.sleep(0.6)
            after = held_clip(ctx)
            if before is None or after is None or after < before:
                break
            common.record(ctx, f"shot_not_fired_pitch_{pitch}_{pull}", {"clip_before": before, "clip_after": after})
        state = variant(ctx)
        if state.get("count") != "1" or int(state.get("health", hp_before)) < hp_before:
            return state
    return state


def held_clip(ctx) -> int | None:
    """The held weapon's clip from the weapons probe, or None when it is not listed."""
    weapons = ctx.probe("weapons")
    current = weapons.get("current", "").lower()
    for item in weapons.get("clips", "-").split(","):
        name, _, count = item.rpartition(":")
        if name.lower() == current and count.lstrip("-").isdigit():
            return int(count)
    return None


# Retail Shi No Numa logs this zombie traverse xanim as missing on every boot, Classic Mode included
# (matrix_classic_sumpf, companion_tiers_sumpf): not something a Pack Leader or Hellhound uses.
RETAIL_MISSING_XANIMS = {"ai_zombie_traverse_v3"}


def no_missing_assets(ctx) -> None:
    ctx.require("no_script_or_asset_errors", not ctx.tail.fatal_errors(), str(ctx.tail.fatal_errors()))
    # Retail logs campaign xanims as missing on every boot; only the zombie and Hellhound sets matter here.
    missing = re.findall(r'Could not load xanim "((?:ai_)?zombie_[^"]+)"', ctx.tail.text, re.IGNORECASE)
    missing = [name for name in missing if name.lower() not in RETAIL_MISSING_XANIMS]
    ctx.require("no_missing_xanims", not missing, str(missing))
