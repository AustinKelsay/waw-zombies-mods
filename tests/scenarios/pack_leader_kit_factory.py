"""#270: how the mod's own kit treats the Pack Leader, live in a forced round-10 Hellhound Round on Der Riese.

Base Zombies ADR-0013 decision 6. Arrange as ``pack_leader_factory`` (see ``_pack_leader``): invulnerable host,
AI pinned, Hellhound Round 10 after round 1, and the Assassin Class bought at the Class Altar with a real click.
Once the hounds are shot, with the Pack Leader alone:
  - Cryo Cannon: one real shot slows it to half speed (``rate=0.5``) without freezing it; it keeps moving and
    its stock ``ignoreall`` is unchanged while the Cryo state lasts;
  - Portal Grenade: a real throw at it opens the portal on top of it; the host steps in and is warped, and the
    portal warps nobody else;
  - War Club: a real swing (V) damages it and knocks back only the regular zombie beside it
    (``SPECIAL_WAR_CLUB_SMASH;knockbacks=1``);
  - Assassin: a real run (W) slips through a pinned regular zombie (``probe players`` ``ghost=1``) but never
    starts a slip-through on the Pack Leader (``ghost=0`` throughout, the host reaching its body);
then a real shot kill ends the round as in ``pack_leader_factory``.

The test agent pins frozen AI back onto their spot, so moves are judged from events and from probes taken with
the AI free or along the host's own path, never from a pinned actor's origin alone.
"""

from __future__ import annotations

import time

import _common as common
import _pack_leader as pl

SCENARIO = pl.scenario(
    "pack_leader_kit_factory",
    "Pack Leader vs the mod's kit in a forced round-10 Hellhound Round on Der Riese: Cryo slows without "
    "freezing, the Portal Grenade leaves it, the War Club does not knock it back, Ghost Slip-Through stops at it (#270)",
    timeout_s=1800.0,
)

FUNDS = 40000
FLOOR = pl.FLOOR
CRYO = "bz_cryo_cannon"
PORTAL = "bz_portal_grenade"
PISTOL = "zombie_colt"
PORTAL_THROW = 220  # bz_special_try_activate_portal throws 220u ahead of the eye
CLUB_REACH = 48
# A second lane 120u north of the floor spot (the hounds' target spot): open courtyard floor.
LANE = (FLOOR[0], FLOOR[1] + 120, FLOOR[2])
SLIP_AHEAD = 60
RUN_S = 4.0  # wall seconds of W: about 1.3 game seconds on the rig's slow clock


def at(base, dx: int, dy: int = 0) -> tuple[int, int, int]:
    return int(base[0] + dx), int(base[1] + dy), int(base[2])


def fire_until(ctx, event: str, cursor: int, face: str, tries: int = 3):
    """A real held trigger (no pointer motion: a click's pointer move turns the mouse-look view) until the
    weapon's own BZ_EVENT shows; a short tap can be lost on the rig's slow game clock."""
    for _ in range(tries):
        ctx.send(face)
        ctx.refocus()
        with ctx.input.hold_button(1):
            time.sleep(0.3)
        found = ctx.tail.wait_until(lambda t: t.first_since(cursor, "BZ_EVENT", event), 6.0,
                                    alive=ctx.session.alive)
        if found:
            return found
    return ctx.wait_event("BZ_EVENT", event, since=cursor, timeout_s=3.0)


def run_into(ctx, start) -> list[tuple[float, float, int]]:
    """A real run (held W) east from start, sampling the host's position and Ghost Slip-Through state."""
    pl.stand(ctx, start, 0)
    samples = []
    with ctx.input.hold("w"):
        deadline = time.monotonic() + RUN_S
        while time.monotonic() < deadline:
            probe = ctx.probe("players")
            x, y, _ = pl.vec(probe["origin"])
            samples.append((x, y, int(probe.get("ghost", "0"))))
    return samples


def hold_weapon(ctx, weapon: str) -> None:
    ctx.send(f"give_weapon {weapon}")  # already held: only switches to it
    deadline = time.monotonic() + 20.0
    while ctx.probe("weapons").get("current") != weapon and time.monotonic() < deadline:
        time.sleep(0.5)
    ctx.require(f"holding_{weapon}", ctx.probe("weapons").get("current") == weapon, str(ctx.probe("weapons")))
    pl.wait_game_ms(ctx, 1200)  # raise time


def run(ctx) -> None:
    with ctx.step("arrange"):
        since = pl.arrange_hellhound_round(ctx, 10)
        ctx.send(f"points {FUNDS}")
        common.open_station(ctx, "class")
        event = common.click_item(ctx, "class", "btn_class_assassin", "assassin")
        common.close_station(ctx)
        common.expect_purchase(ctx, event, status="ok", cost=common.CLASS_COST, score_before=FUNDS)
        ctx.require("class_assassin", ctx.probe("perks").get("class") == "assassin", str(ctx.probe("perks")))
        pl.stand(ctx, FLOOR, 90)

    with ctx.step("act_clear_round_one"):
        pl.clear_round_one(ctx, 10, since)

    with ctx.step("assert_pack_leader"):
        spawn = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=45.0, event="spawn")
        common.record(ctx, "spawn", spawn.raw)
        pl.knife_dogs_until_only_the_pack_leader(ctx)
        state = pl.variant(ctx)
        ctx.require("pack_leader_alone", state.get("count") == "1" and state.get("dogs") == "0", str(state))

    with ctx.step("arrange_kit"):
        for item in ("war_club", "portal_grenade"):
            event = common.buy_from_wall(ctx, item)
            common.record(ctx, f"bought_{item}", event.raw)
        ctx.send(f"give_weapon {CRYO}")
        # Free, it tears in through a window and hunts the (invulnerable) host, so once moved in front of the
        # host it walks straight down the aim line.
        pl.stand(ctx, FLOOR, 0)
        ctx.send("freeze_ai 0")
        try:
            hunting = ctx.tail.wait_until(lambda t: pl.variant(ctx).get("hunting") == "1", 150,
                                          alive=ctx.session.alive)
        finally:
            ctx.send("freeze_ai 1")
        ctx.require("pack_leader_hunting", bool(hunting), str(pl.variant(ctx)))

    with ctx.step("act_cryo_slows_without_freezing"):
        hold_weapon(ctx, CRYO)
        # Facing the host (yaw 180), pl.SHOT_RANGE units ahead of it.
        ctx.send("move_variant {} {} {} 0 180".format(*at(FLOOR, pl.SHOT_RANGE)))
        pl.stand(ctx, FLOOR, 0)
        ctx.send("face 0 7")
        before = pl.variant(ctx)
        cursor = ctx.tail.cursor()
        ctx.send("freeze_ai 0")  # the agent's pin sets moveplaybackrate itself: let the Cryo state alone set it
        try:
            free = pl.variant(ctx)
            shot = fire_until(ctx, "ELEM_CRYO_FREEZE", cursor, "face 0 7")
            slowed = pl.variant(ctx)
            ctx.capture("pack_leader_cryo_slowed")
            later = pl.wait_game_ms(ctx, 1500)
        finally:
            ctx.send("freeze_ai 1")
        common.record(ctx, "cryo", {"shot": shot.raw, "free": free, "slowed": slowed, "later": later})
        moved = sum((a - b) ** 2 for a, b in zip(pl.vec(later["origin"]), pl.vec(slowed["origin"]))) ** 0.5
        common.record(ctx, "cryo_moved_units_in_1500_game_ms", round(moved))
        ctx.require("cryo_hit_it", int(slowed.get("health", "0")) < int(before["health"]), f"{before} -> {slowed}")
        ctx.require("cryo_state_on", slowed.get("cryo") == "1" and later.get("cryo") == "1", f"{slowed} / {later}")
        half = float(free["rate"]) * 0.5
        ctx.require("half_speed_not_frozen", abs(float(slowed.get("rate", "0")) - half) < 0.01 and
                    abs(float(later.get("rate", "0")) - half) < 0.01, f"{free} / {slowed} / {later}")
        ctx.require("ignoreall_untouched", slowed.get("hunting") == before.get("hunting"), f"{before} -> {slowed}")
        ctx.require("still_moving", moved >= 8, f"moved {moved:.0f}u")
        thawed = ctx.tail.wait_until(lambda t: pl.variant(ctx).get("cryo") == "0", 60, alive=ctx.session.alive)
        ctx.require("thaws", bool(thawed), str(pl.variant(ctx)))

    with ctx.step("act_portal_leaves_it"):
        target = at(FLOOR, PORTAL_THROW)
        ctx.send("move_variant {} {} {}".format(*target))
        pl.stand(ctx, FLOOR, 0)
        ctx.send("face 0 10")
        hold_weapon(ctx, PORTAL)
        cursor = ctx.tail.cursor()
        opened = fire_until(ctx, "SPECIAL_PORTAL_OPEN", cursor, "face 0 10", tries=1)
        portal = (int(opened.fields["x"]), int(opened.fields["y"]), int(opened.fields["z"]))
        leader = pl.vec(pl.variant(ctx)["origin"])
        gap = ((leader[0] - portal[0]) ** 2 + (leader[1] - portal[1]) ** 2) ** 0.5
        ctx.require("pack_leader_inside_portal", gap <= 96, f"portal {portal} leader {leader} gap {gap:.0f}u")
        ctx.capture("pack_leader_on_portal")
        # The host steps in beside it and is warped; the portal stays open its full 8 s on the Pack Leader.
        # A raw teleport: the portal can warp the host before a stand()'s own origin probe answers.
        ctx.send("teleport {} {} {} 0 0".format(portal[0] - 30, portal[1], portal[2] + 1))
        warp = ctx.wait_event("BZ_EVENT", "SPECIAL_PORTAL_TELEPORT", since=cursor, timeout_s=10.0)
        pl.wait_game_ms(ctx, 9000)
        warps = [e.raw for e in ctx.tail.events_since(cursor, "BZ_EVENT", "SPECIAL_PORTAL_TELEPORT")]
        after = pl.variant(ctx)
        common.record(ctx, "portal", {"open": opened.raw, "warps": warps, "after": after})
        ctx.require("host_warped", warp.fields.get("target") == warp.fields.get("owner"), warp.raw)
        ctx.require("nobody_else_warped", len(warps) == 1, str(warps))
        moved = sum((a - b) ** 2 for a, b in zip(pl.vec(after["origin"]), leader)) ** 0.5
        ctx.require("pack_leader_in_place", moved <= 4 and after.get("count") == "1", f"{leader} -> {after}")
        hold_weapon(ctx, PISTOL)

    with ctx.step("act_war_club_no_knockback"):
        # A regular zombie beside it takes the same swing: it alone is knocked back.
        ctx.send("spawn_zombie_at {} {} {} target0 5000".format(*at(FLOOR, 44, 28)))  # a fresh zombie
        ctx.send("move_variant {} {} {}".format(*at(FLOOR, CLUB_REACH, -12)))
        ctx.send("freeze_ai 1")
        pl.stand(ctx, FLOOR, 0)
        hp = int(pl.variant(ctx)["health"])
        cursor = ctx.tail.cursor()
        ctx.refocus()
        ctx.input.press("v", 0.1)
        smash = ctx.wait_event("BZ_EVENT", "SPECIAL_WAR_CLUB_SMASH", since=cursor, timeout_s=10.0)
        after = pl.variant(ctx)
        common.record(ctx, "war_club", {"smash": smash.raw, "before": hp, "after": after.get("health")})
        ctx.require("club_damaged_it", int(after["health"]) < hp, f"{hp} -> {after.get('health')}")
        ctx.require("both_in_the_smash", int(smash.fields.get("cleave_hits", "0")) + 1 >= 2, smash.raw)
        ctx.require("only_the_regular_zombie_knocked_back", smash.fields.get("knockbacks") == "1", smash.raw)

    with ctx.step("act_assassin_cannot_slip_through"):
        # Control: a pinned regular zombie in the host's path is slipped through (ghost=1 while in contact).
        ctx.send("spawn_zombie_at {} {} {} target1 5000".format(*at(LANE, SLIP_AHEAD)))
        lane = at(LANE, 0, -240)
        ctx.send("move_variant {} {} {}".format(*at(lane, SLIP_AHEAD)))  # out of the control lane
        control = run_into(ctx, LANE)
        common.record(ctx, "slip_control", control)
        ctx.require("slips_through_a_regular_zombie", any(g for _, _, g in control), str(control))
        # The same run into the Pack Leader never starts a slip-through.
        leader = pl.vec(pl.variant(ctx)["origin"])
        ctx.require("pack_leader_pinned", abs(leader[0] - (lane[0] + SLIP_AHEAD)) <= 8, str(leader))
        blocked = run_into(ctx, lane)
        closest = min(((x - leader[0]) ** 2 + (y - leader[1]) ** 2) ** 0.5 for x, y, _ in blocked)
        common.record(ctx, "slip_pack_leader", {"samples": blocked, "leader": leader, "closest": round(closest)})
        ctx.capture("assassin_stopped_at_pack_leader")
        ctx.require("reached_the_pack_leader", closest <= 48, f"closest {closest:.0f}u: {blocked}")
        ctx.require("never_slips_through_the_pack_leader", not any(g for _, _, g in blocked), str(blocked))

    with ctx.step("act_kill_pack_leader"):
        ctx.send("zombie_health 1")  # the two regular zombies; the Pack Leader keeps its health
        cursor = ctx.tail.cursor()
        pl.shoot_pack_leader(ctx, 1, health=1)
        death = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="death")
        common.record(ctx, "death", death.raw)
        pl.no_missing_assets(ctx)
