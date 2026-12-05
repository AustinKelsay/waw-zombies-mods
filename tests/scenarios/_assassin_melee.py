"""Real-input Backstab regression for every equipped melee.

Targets have stable test-agent slots (even if knocked back or killed). Their
large health reserves distinguish one strike from two, except for the PaP
Bowie's intentional instant kill. A no-class swing is the control for each
weapon. Both the melee gear and the Assassin Class are bought via real UI.
"""
import time

import _common as common
from waw_harness.scenarios import Scenario, ScenarioFailure

FUNDS = 40000
STAND = (-40, -200, 1)
FACE_YAW = 90
HP = 10000
HIT_SPREAD = 15

PURCHASES = {
    "knife": (),
    "pap_knife": (("btn_pap_knife", "pap_knife", 5000),),
    "bowie": (("btn_gear_equip_bowie", "equip_bowie", 3000),),
    "pap_bowie": (("btn_gear_equip_bowie", "equip_bowie", 3000), ("btn_pap_bowie", "pap_bowie", 5000)),
    "war_club": (("btn_gear_war_club", "war_club", 5000),),
    "pap_war_club": (("btn_gear_war_club", "war_club", 5000), ("btn_gear_pap_war_club", "pap_war_club", 5000)),
}


def spec(variant):
    suffix = "" if variant == "knife" else "_" + variant
    return Scenario(
        id="assassin_backstab" + suffix,
        title=f"Assassin Backstab: real {variant} swing, front/rear damage and no double hit",
        map_name="nazi_zombie_factory",
        tiers=("pr", "nightly"),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        render_timeout_s=0.0,
        timeout_s=300.0,
    )


def spots(variant):
    x, y, z = STAND
    offsets = {"ahead": (0, 50), "behind": (0, -50), "side": (60, 0)}
    if variant == "war_club":
        offsets.update(rear_far=(0, -100), rear_wide=(-85, -40))
    elif variant == "pap_war_club":
        # PaP's existing frontal cone includes the perpendicular side. Test
        # a side target outside its radius, and two rear targets outside the
        # 80u direct-hit cone (both should receive the ordinary cleave).
        offsets.update(side=(180, 0), rear_far=(0, -140), rear_wide=(-120, -70))
    return {name: (x + dx, y + dy, z) for name, (dx, dy) in offsets.items()}


def arrange_target(ctx, spot, slot):
    # The stock spawner can refuse a randomly selected occupied spawn. Retry
    # only that Arrange failure; never retry or quietly accept a failed swing.
    for attempt in range(4):
        try:
            ctx.send("spawn_zombie_at {} {} {} target{} {}".format(*spot, slot, HP))
            return
        except ScenarioFailure as exc:
            if attempt == 3 or "err=no_zombie" not in str(exc):
                raise


def samples(ctx, locations):
    ai = ctx.probe("ai")
    result = {}
    for slot, name in enumerate(locations):
        raw = ai[f"target{slot}"]
        if raw == "-":
            result[name] = {"health": 0, "push": 0, "pos": None}
        else:
            pos, hp, push = raw.split("/")
            result[name] = {"health": int(hp), "push": max(0, int(push)), "pos": tuple(map(int, pos.split(",")))}
    return result


def swing(ctx, locations):
    common.stand_at(ctx, STAND, FACE_YAW)
    for slot, spot in enumerate(locations.values()):
        arrange_target(ctx, spot, slot)
    common.settle(ctx)
    time.sleep(1.5)  # beyond the club's landing window and every melee cooldown
    before = samples(ctx, locations)
    for name, spot in locations.items():
        b = before[name]
        ctx.require(f"{name}_placed", b["health"] == HP and b["pos"] is not None
                    and all(abs(a - c) <= 8 for a, c in zip(b["pos"], spot)), str(before))
    cursor = ctx.tail.cursor()
    trace = ctx.start_trace("melee", 40)
    ctx.refocus()
    ctx.input.press("v", 0.1)
    timing = ctx.wait_trace(trace)
    after = samples(ctx, locations)
    ctx.tail.poll()
    events = ctx.tail.events_since(cursor, "BZ_EVENT", "ASSASSIN_BACKSTAB")
    smashes = ctx.tail.events_since(cursor, "BZ_EVENT", "SPECIAL_WAR_CLUB_SMASH")
    damage = {name: before[name]["health"] - after[name]["health"] for name in locations}
    pushes = {name: after[name]["push"] - before[name]["push"] for name in locations}
    common.record(ctx, "swing", {"damage": damage, "pushes": pushes, "trace": timing,
                                 "backstabs": [e.raw for e in events], "smashes": [e.raw for e in smashes]})
    return damage, pushes, events, smashes


def buy_assassin(ctx):
    # The class UI can lag its STATION_OPEN event by more than the common
    # helper's 0.6s paint delay on a loaded live-test machine.
    score = int(ctx.probe("hud")["score"])
    common.open_station(ctx, "class")
    common.settle(ctx)
    time.sleep(0.5)
    event = common.click_item(ctx, "class", "btn_class_assassin", "assassin", timeout_s=8.0)
    common.close_station(ctx)
    common.expect_purchase(ctx, event, status="ok", cost=common.CLASS_COST, score_before=score)
    ctx.require("class_assassin", ctx.probe("perks").get("class") == "assassin")


def run_variant(ctx, variant):
    locations = spots(variant)
    club = "war_club" in variant
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        for button, item, cost in PURCHASES[variant]:
            common.buy_from_station(ctx, "arsenal", button, item, cost=cost)

    with ctx.step("control_without_class"):
        control, _, events, smashes = swing(ctx, locations)
        # Continue to the Assassin trial even if the underlying stock/PaP
        # swing is broken; the report must distinguish a bad forward swing.
        ctx.check("control_hits_ahead", control["ahead"] > 0, str(control))
        ctx.check("control_rear_spared", all(control[name] == 0 for name in locations if name != "ahead"), str(control))
        ctx.check("control_no_backstab_event", not events, str([e.raw for e in events]))
        if club:
            ctx.check("control_grounded_smash", len(smashes) == 1 and smashes[0].fields.get("landing") == "0")

    with ctx.step("act_buy_assassin"):
        buy_assassin(ctx)

    with ctx.step("act_assassin_swing"):
        lost, pushes, events, smashes = swing(ctx, locations)
        ctx.capture("after_backstab")

    with ctx.step("assert_backstab"):
        ctx.check("forward_hit_is_one_hit", lost["ahead"] > 0 and abs(lost["ahead"] - control["ahead"]) <= HIT_SPREAD, f"control {control} assassin {lost}")
        expected_direct = {"knife": 150, "pap_knife": 450, "bowie": 1000, "pap_bowie": HP,
                           "war_club": 600, "pap_war_club": 1500}[variant]
        ctx.check("correct_variant_damage", abs(lost["ahead"] - expected_direct) <= HIT_SPREAD,
                  f"expected {expected_direct}, got {lost}")
        ctx.check("rear_damage_equals_forward", lost["behind"] > 0 and abs(lost["behind"] - lost["ahead"]) <= HIT_SPREAD, str(lost))
        ctx.check("side_zombie_untouched", lost["side"] == 0 and pushes["side"] == 0, str(lost))
        if club:
            ctx.check("one_grounded_smash", len(smashes) == 1 and smashes[0].fields.get("landing") == "0")
            cleave = max(300, int(lost["ahead"] * (0.85 if variant == "pap_war_club" else 0.75)))
            for name in ("rear_far", "rear_wide"):
                ctx.check(f"{name}_cleave", abs(lost[name] - cleave) <= HIT_SPREAD, f"expected {cleave}, got {lost}")
            for name in ("behind", "rear_far", "rear_wide"):
                ctx.check(f"{name}_knockback_once", pushes[name] == 1, str(pushes))
        expected_hits = 3 if club else 1
        kind = "war_club" if club else variant.removeprefix("pap_")
        rear_damage = lost["behind"] + lost.get("rear_far", 0) + lost.get("rear_wide", 0)
        ctx.check("one_backstab_event", len(events) == 1 and events[0].fields.get("hits") == str(expected_hits)
                  and events[0].fields.get("melee") == kind
                  and abs(int(events[0].fields["damage"]) - rear_damage) <= HIT_SPREAD,
                  str([e.raw for e in events]))
