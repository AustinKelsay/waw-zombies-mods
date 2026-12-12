"""Use the real Squad menu and verify the host's response, score, status and round cap."""
from dataclasses import replace

import _common as common
import _directive as dv
import _matrix


def scenario(short, directive, bounty, *, rogue=False, locked=False):
    base = dv.stage_scenario("requisitions", short, directive, rogue=rogue, start=21, prep=110,
                             stage=4 if locked else 5, cycle=1 if locked else 2,
                             extra=(("gauntlet_test_bounty", bounty),))
    return replace(base, id=f"requisitions_{short}", title=f"Squad Requisitions and {bounty} on {short}")


def check(ctx, short, directive, bounty, *, locked=False):
    spots = _matrix.PLANS[short].stations
    with ctx.step("bounty_and_status"):
        dv.check_stage(ctx, directive)
        roll = ctx.wait_event("GAUNTLET_EVENT", "BOUNTY", since=0, timeout_s=10)
        common.record(ctx, "challenge", roll.raw)
        ctx.require("challenge", roll.fields["id"] == bounty, roll.raw)
        probe = ctx.probe("bounty")
        ctx.require("unchanged_target", probe["id"] == bounty and probe["target"] == roll.fields["target"], str(probe))
        hud = common.arrange_solo(ctx, points=30000)
        ctx.require("target_on_status", "BOUNTY 0/" + roll.fields["target"] in hud["status"], str(hud))
        ctx.send("fill_powerup_cap")
        before = ctx.probe("powerups")["drops"]
        common.open_station(ctx, "arsenal", spots=spots)
        ctx.capture("requisition_rows")
    prices = (3000, 5625, 3750) if directive == "bargain_bin" else (4000, 7500, 5000)
    score = 30000
    for item, cost in zip(("supply_drop", "adrenaline", "apex_insurance"), prices):
        with ctx.step(item):
            # WaW consumes F11 while the Station is open. Check each debit against the
            # host's UI event here, then read the score from the HUD after closing.
            limit = "round_limit" if item == "supply_drop" else "stage_limit"
            for status in (("cycle_locked",) if locked else ("ok", limit)):
                cursor = ctx.tail.cursor()
                event = common.click_item(ctx, "arsenal", "btn_req_" + item, item, spots=spots)
                charge = cost if status == "ok" else 0
                score -= charge
                log = ctx.wait_event("GAUNTLET_EVENT", "REQUISITION", since=cursor, timeout_s=5, item=item)
                ctx.require("requisition_category", event.fields["category"] == "requisition", event.raw)
                for row in (event, log):
                    ctx.require(f"{item}_{status}_{row.fields['item']}", row.fields["status"] == status and
                                int(row.fields["cost"]) == charge and int(row.fields["score"]) == score, row.raw)
    with ctx.step("status_and_cap"):
        common.close_station(ctx)
        hud = ctx.probe("hud")
        common.record(ctx, "hud", hud)
        ctx.require("score_after_shop", int(hud["score"]) == score, str(hud))
        for token in ("INSURED", "ADRENALINE"):
            ctx.require("token_" + token, (token in hud["status"]) == (not locked), str(hud))
        ctx.require("unchanged_drop_count", ctx.probe("powerups")["drops"] == before, str(before))
        ctx.capture("status_after_shop")
    if short == "factory":
        with ctx.step("adrenaline_stacks_with_headhunter"):
            dv.arrange_target(ctx)
            hit, before, after = dv.shot_until(ctx, dv.BODY_PITCHES, want_head=False, ads=False)
            ctx.require("body_hit", hit is not None, str(ctx.probe("ai")))
            expected = int(int(hit.fields["damage"]) * 0.875)
            common.record(ctx, "hit", hit.raw)
            ctx.require("health_reduced_by_scaled_hit", abs(before - after - expected) <= 1,
                        f"{before} -> {after}, expected {expected}, {hit.raw}")
