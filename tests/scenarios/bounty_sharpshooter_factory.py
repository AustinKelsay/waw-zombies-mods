"""Only a lethal headshot advances Sharpshooter. Read the stock kill through the Bounty probe."""
from dataclasses import replace

import _directive as dv
import _elite as el
import _pack_leader as pl
from waw_harness.playerbot_combat import sample_game

SCENARIO = replace(dv.stage_scenario("sharpshooter", "factory", "headhunter", prep=10,
                                    extra=(("gauntlet_test_bounty", "sharpshooter"),)),
                   id="bounty_sharpshooter_factory")


def run(ctx):
    with ctx.step("nonlethal_hit"):
        prep = dv.check_stage(ctx, "headhunter")
        # Natural drops are initialized only when the first round starts.
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=prep.offset, timeout_s=120)
        dv.arrange_target(ctx)
        hit, _, after = dv.shot_until(ctx, dv.HEAD_PITCHES, want_head=True, ads=True)
        ctx.require("headshot", hit is not None and after > 0, str(hit))
        probe = ctx.probe("bounty")
        ctx.require("no_hit_credit", probe["progress"] == "0", str(probe))
    with ctx.step("lethal_hit"):
        # Lethal stock hits can skip the actor damage callback. Use the separate
        # stock death award to distinguish head/helmet (100) or neck (70) from body.
        sample_game(ctx)
        for pitch in dv.HEAD_PITCHES * 3:
            if pl.held_clip(ctx) == 0:
                pl.reload(ctx)
            ctx.send("spawn_zombie_at {} {} {} target0 1".format(*dv.TARGET))
            ctx.send("freeze_ai 1")
            pl.stand(ctx, dv.FLOOR, dv.SHOT_YAW)
            ctx.send(f"face {dv.SHOT_YAW} {pitch}")
            cursor = ctx.tail.cursor()
            el.fire(ctx, True)
            probe = ctx.probe("bounty")
            kills = [e for e in ctx.tail.events_since(cursor, "BZT", "COMBAT_SCORE")
                     if e.fields.get("event") == "death"]
            head = [e for e in kills if e.fields["points"] in ("100", "70")]
            if head:
                ctx.require("headshot_credited", probe["progress"] == "1", str(probe))
                break
            ctx.require("no_body_credit", probe["progress"] == "0", str(probe))
        ctx.require("lethal_headshot", bool(head), str(probe))
