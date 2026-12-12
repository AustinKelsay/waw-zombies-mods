"""#426. Headhunter on Der Riese in Zombie Gauntlet, Stage 2 (Gauntlet ADR-0005, #107).

Boots Der Riese as Cycle 1 Stage 2 of a Run in progress from round 7, with the ordinary 45 s Prep Phase. Asserts:
  - the Stage's forced roll is Headhunter (DIRECTIVE, then event=apply);
  - Prep Phase start announces it in bold, and the badge and Prep banner carry it (frame-captured, and
    probe directive reads both);
  - real pistol shots at a pinned 5,000-health zombie: a body shot logs 0.7x and the zombie loses 0.7 of the
    hit; a headshot logs 2x and it loses twice the hit;
  - the first round repeats the announcement;
  - the Stage clears on its first round (test knobs), and the next map's roll logs previous=headhunter.
"""

import _common as common
import _directive as dv

START_ROUND = 7

SCENARIO = dv.scenario(
    "directive_headhunter_factory",
    "Headhunter on Der Riese Stage 2, announced, on the badge and Prep banner, 2x head and "
    "0.7x body, and previous=headhunter on the next Stage (#426)",
    dv.gauntlet_dvars("factory", cycle=1, stage=2, start_round=START_ROUND, target_round=START_ROUND,
                      extra=(("gauntlet_test_autoclear", "1"), ("gauntlet_test_directive", "headhunter"))),
    timeout_s=1200.0,
)


def run(ctx) -> None:
    with ctx.step("roll_and_prep_announcement"):
        roll = dv.require_roll(ctx, stage=2, forced=True)
        dv.require_prep_announcement(ctx, roll)
        prep = ctx.wait_event("GAUNTLET_EVENT", "PREP_PHASE_START", since=roll.offset, timeout_s=10)
        ctx.require("ordinary_prep", prep.fields["duration"] == "45", prep.raw)

    with ctx.step("body_shot_0_7x"):
        dv.arrange_target(ctx)
        hit, before, after = dv.shot_until(ctx, dv.BODY_PITCHES, want_head=False, ads=False)
        ctx.require("body_hit_logged", hit is not None, str(ctx.probe("ai")))
        common.record(ctx, "body_hit", {"event": hit.raw, "before": before, "after": after})
        ctx.require("body_mult", abs(float(hit.fields.get("mult", "0")) - 0.7) < 1e-3, hit.raw)
        dealt = int(hit.fields["damage"])
        ctx.require("body_lost_0_7_of_the_hit", abs((before - after) - int(dealt * 0.7)) <= 1, f"{before}->{after}, hit {dealt}")

    with ctx.step("headshot_2x"):
        hit, before, after = dv.shot_until(ctx, dv.HEAD_PITCHES, want_head=True, ads=True)
        ctx.require("head_hit_logged", hit is not None, str(ctx.probe("ai")))
        common.record(ctx, "head_hit", {"event": hit.raw, "before": before, "after": after})
        ctx.require("head_mult", abs(float(hit.fields.get("mult", "0")) - 2.0) < 1e-3, hit.raw)
        dealt = int(hit.fields["damage"])
        ctx.require("head_lost_twice_the_hit", abs((before - after) - 2 * dealt) <= 1, f"{before}->{after}, hit {dealt}")
        probe = ctx.probe("directive")
        common.record(ctx, "probe_after_shots", probe)
        ctx.require("probe_counters", int(probe.get("head", "0")) >= 1 and int(probe.get("body", "0")) >= 1, str(probe))
        ctx.send("freeze_ai 0")

    with ctx.step("first_round_announcement"):
        announce = ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE_EFFECT", since=roll.offset, timeout_s=180.0,
                                  event="announce", when="round")
        common.record(ctx, "announce_round", announce.raw)
        ctx.capture("first_round_announcement")

    with ctx.step("next_stage_previous"):
        clear = ctx.wait_event("GAUNTLET_EVENT", "STAGE_CLEAR", since=roll.offset, timeout_s=300.0)
        common.record(ctx, "stage_clear", clear.raw)
        nxt = ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE", since=clear.offset, timeout_s=240.0, stage="3")
        common.record(ctx, "next_directive", nxt.raw)
        ctx.require("previous_headhunter", nxt.fields.get("previous") == "headhunter", nxt.raw)
        ctx.require("natural_no_repeat", nxt.fields["forced"] == "0" and
                    nxt.fields["ids"] in nxt.fields["pool"].split(",") and nxt.fields["ids"] != "headhunter", nxt.raw)
        ctx.require("next_map_not_der_riese", nxt.fields.get("map") != "nazi_zombie_factory", nxt.raw)
        ctx.require("next_map_has_pool", "blitz" in nxt.fields["pool"].split(","), nxt.raw)
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
