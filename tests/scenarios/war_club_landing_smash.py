"""War Club landing smash: a swing as the player lands a jump is a full 360 hit at 1.25x radius.

Keep the test zombie on one playable, pinned floor point, then move the player
to the required offset, give every zombie 100000 health so none dies, make
one real swing, then read ``SPECIAL_WAR_CLUB_SMASH`` and the zombie's health.

Arrange: invulnerable host, AI pinned, 20000 points, War Club bought from its wall buy with real F.
Grounded control (real melee press): the zombie in front is hit, the one 60u directly behind is not,
and the smash logs ``landing=0`` at the normal 112u radius.
Landing (real Space, then a real melee press while still in the air; the swing resolves on
touchdown): ``landing=1`` at 140u, and zombies 130u behind and beside are hit while those at 165u
are not.
Brawler II (bought by real click; its heavy smash replaced the PaP War Club, ADR-0011): the same at
210u, with zombies 200u away hit and 230u away not.
Stock jump only: no class is involved.
"""

import math
import time

import _common as common
from waw_harness import oracles
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="war_club_landing_smash",
    title="War Club: landing swing is a 360 degree hit at 1.25x radius; grounded swing stays frontal",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,  # no class or purchases from earlier scenarios on the same boot (a Daredevil pound slam hit the spared zombie)
    timeout_s=420.0,
)

FUNDS = 20000
TARGET = common.FACTORY_OPEN_FLOOR
FACE_YAW = 90  # +y is "front"; the player's right is +x
FULL_HEALTH = 100000
JUMP_TO_SWING_S = 0.35  # swing pressed in the air; the stock jump lands about 0.55 s after take-off
SWING_MAX_DAMAGE = 10000  # far above any single War Club hit
TARGET_DRIFT = 160  # knockback moves a hit zombie at most ~120u
SWING_GAP_S = 1.3  # past the 750 ms swing gate and the club's restore
PLACE_ATTEMPTS = 3


def stand_for(side: str, distance: int, yaw: int) -> tuple[int, int, int]:
    # The stock engine rejects some AI placements even after ForceTeleport ACKs
    # their requested origin. Keep the zombie on the known-good open floor and
    # move the player instead, preserving exactly the same relative geometry.
    x, y, z = TARGET
    dx, dy = {"front": (0, 1), "behind": (0, -1), "right": (1, 0)}[side]
    if yaw == 180:  # rotate the relative geometry 90 degrees
        dx, dy = -dy, dx
    return x - dx * distance, y - dy * distance, z


def swing_once(ctx, name: str, stand, target, *, jump: bool, yaw: int):
    """Place the zombie, make one real swing and return (smash event, hit, zombies after)."""
    common.stand_at(ctx, stand, yaw)
    common.settle(ctx)
    # A teleport can start a fall. Require the last seven 50 ms ticks to be grounded so the
    # teleport's landing has aged past the club's 250 ms window before any melee input.
    trace = ctx.wait_trace(ctx.start_trace("origin", 12), timeout_s=15.0)
    ctx.require(f"{name}_grounded_after_teleport", int(trace["air_last"]) < 5, str(trace))
    # Place the target immediately before input and opt out of the stock stuck-zombie timer.
    # Without this, an intentionally frozen zombie can be relocated by round cleanup (#195).
    for attempt in range(1, PLACE_ATTEMPTS + 1):
        ctx.send("spawn_zombie_at {} {} {} firing_target {}".format(*target, FULL_HEALTH))
        ctx.send(f"zombie_health {FULL_HEALTH}")
        ctx.send("freeze_ai 1")
        # ForceTeleport can briefly report the previous position while the actor's
        # animation catches up. Probe after the freeze loop has re-pinned it.
        time.sleep(0.4)
        zombies = oracles.parse_ai(ctx.probe("ai"))
        placed = [z for z in zombies if abs(z.x - target[0]) <= 8 and abs(z.y - target[1]) <= 8]
        if placed and placed[0].health == FULL_HEALTH:
            break
    ctx.require(f"{name}_placed", bool(placed) and placed[0].health == FULL_HEALTH, str(zombies))
    common.record(ctx, f"{name}_placement", {"attempt": attempt, "target": target})
    cursor = ctx.tail.cursor()
    ctx.refocus()
    if jump:
        ctx.input.press("space", 0.1)
        time.sleep(JUMP_TO_SWING_S)
    ctx.input.press("v", 0.1)
    smash = ctx.wait_event("BZ_EVENT", "SPECIAL_WAR_CLUB_SMASH", since=cursor, timeout_s=4.0)
    time.sleep(0.4)
    # A hit needs both the smash's own count and lost health. The game can cull a pinned, unpathable
    # zombie between the smash and the probe (#186); then the count alone decides. Knockback moves a hit
    # zombie at most ~120u, so the health check only looks at zombies within TARGET_DRIFT of the spot.
    after = oracles.parse_ai(ctx.probe("ai"))
    near = [z for z in after if math.hypot(z.x - target[0], z.y - target[1]) <= TARGET_DRIFT]
    counted = int(smash.fields.get("cleave_hits", "0")) >= 1
    # Only a zombie that started this trial at FULL_HEALTH can be the target: one swing takes at most a
    # few thousand, while a zombie the game spawns later has stock health.
    lost = any(FULL_HEALTH - SWING_MAX_DAMAGE <= z.health < FULL_HEALTH for z in near)
    # A pinned target the smash missed stays on its spot (the placement tolerance); a hit one is knocked away.
    untouched = any(z.health == FULL_HEALTH and abs(z.x - target[0]) <= 8 and abs(z.y - target[1]) <= 8 for z in near)
    # hit: counted, and the target is not left untouched on its spot. spared: no count and no lost health.
    hit = counted and (lost or not untouched)
    touched = counted or lost
    return smash, hit, touched, after


def trial(ctx, name: str, side: str, distance: int, *, jump: bool, expect_hit: bool, radius: int, landing: bool, yaw: int = FACE_YAW) -> None:
    with ctx.step(name):
        target = TARGET
        stand = stand_for(side, distance, yaw)
        smash, hit, touched, after = swing_once(ctx, name, stand, target, jump=jump, yaw=yaw)
        if jump and smash.fields.get("landing") != "1":
            # The Space press reached the game late, so the swing came before take-off (#186). That is
            # input timing, not the smash: record it and jump again once.
            common.record(ctx, f"{name}_retry", {"smash": smash.fields, "stand": stand, "target": target})
            time.sleep(SWING_GAP_S)
            smash, hit, touched, after = swing_once(ctx, name, stand, target, jump=jump, yaw=yaw)
        common.record(ctx, name, {"smash": smash.fields, "stand": stand, "target": target, "hit": hit, "touched": touched, "after": [z.__dict__ for z in after]})
        ctx.require(f"{name}_landing_flag", smash.fields.get("landing") == ("1" if landing else "0"), smash.raw)
        ctx.require(f"{name}_range_marks", smash.fields.get("range_marks") == ("8" if landing else "5"), smash.raw)
        ctx.require(f"{name}_radius", smash.fields.get("radius") == str(radius), smash.raw)
        ok = hit if expect_hit else not touched
        ctx.require(f"{name}_{'hit' if expect_hit else 'spared'}", ok, f"hit={hit} touched={touched} after={after} {smash.raw}")
        time.sleep(SWING_GAP_S)


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
    with ctx.step("act_buy_war_club"):
        event = common.buy_from_wall(ctx, "war_club")
        ctx.require("war_club_cost", int(event.fields["cost"]) == common.WAR_CLUB_COST, event.raw)

    # Normal grounded swing: frontal only, normal radius.
    trial(ctx, "plain_grounded_front", "front", 50, jump=False, expect_hit=True, radius=112, landing=False)
    trial(ctx, "plain_grounded_behind", "behind", 60, jump=False, expect_hit=False, radius=112, landing=False)
    # Landing swing: 360 degrees out to 140u.
    trial(ctx, "plain_landing_behind_130", "behind", 130, jump=True, expect_hit=True, radius=140, landing=True)
    trial(ctx, "plain_landing_right_130", "right", 130, jump=True, expect_hit=True, radius=140, landing=True)
    trial(ctx, "plain_landing_behind_165", "behind", 165, jump=True, expect_hit=False, radius=140, landing=True)
    trial(ctx, "plain_landing_right_165", "right", 165, jump=True, expect_hit=False, radius=140, landing=True)

    with ctx.step("act_buy_brawler_ii"):
        common.buy_from_station(ctx, "perks", "btn_perk_brawler", "brawler", cost=common.BRAWLER_COST)
        common.buy_from_station(ctx, "perks", "btn_t2_brawler", "brawler", cost=common.BRAWLER_T2_COST)
    time.sleep(SWING_GAP_S)
    trial(ctx, "pap_grounded_behind", "behind", 60, jump=False, expect_hit=False, radius=168, landing=False)
    trial(ctx, "pap_landing_behind_200", "behind", 200, jump=True, expect_hit=True, radius=210, landing=True)
    trial(ctx, "pap_landing_right_200", "right", 200, jump=True, expect_hit=True, radius=210, landing=True)
    # At y=-30 the player stands in a solid lip and IsOnGround stays false.
    # Rotate this rear-boundary check onto the clear cross-courtyard axis.
    trial(ctx, "pap_landing_behind_230", "behind", 230, jump=True, expect_hit=False, radius=210, landing=True, yaw=180)
