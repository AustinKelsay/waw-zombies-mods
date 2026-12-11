"""#426: Headhunter with a Brute (Gauntlet ADR-0005, Base Zombies ADR-0015). Der Riese, Zombie Gauntlet Stage 3.

Boots Der Riese as Cycle 1 Stage 3 from round 13 with the test knob gauntlet_test_directive headhunter (the
forced roll). Round 13 is ordinary and plans one Brute (pinned). Real body shots at it log event=armour with
the hit scaled to 0.7 before the Brute's 50% (0.35x in all), and a headshot keeps 2x.
"""

import _common as common
import _directive as dv
import _elite as el
import _elite_director as ed

SCENARIO = dv.scenario(
    "directive_headhunter_brute_factory",
    "Headhunter on Der Riese Stage 3: a forced roll, and a Brute's body shots take 0.35x (#426)",
    dv.gauntlet_dvars("factory", cycle=1, stage=3, start_round=13, target_round=18, prep_s=15,
                      extra=(("gauntlet_test_directive", "headhunter"),)),
    timeout_s=1500.0,
)


def run(ctx) -> None:
    with ctx.step("forced_roll"):
        roll = dv.require_roll(ctx, stage=3, forced=True)
        dv.require_prep_announcement(ctx, roll)

    with ctx.step("brute_promoted"):
        ed.arrange(ctx, ed.DER_RIESE)
        ctx.send("fill_powerup_cap")
        promote = ctx.wait_event("BZ_EVENT", "VARIANT", since=roll.offset, timeout_s=600.0, event="promote")
        common.record(ctx, "promote", promote.raw)
        ctx.require("brute", promote.fields.get("id") == el.BRUTE, promote.raw)

    with ctx.step("body_shot_0_35x"):
        cursor = ctx.tail.cursor()

        def armoured(_state) -> bool:
            ctx.tail.poll()
            return any(e.fields.get("loc") not in dv.HEAD_LOCS
                       for e in ctx.tail.events_since(cursor, "BZ_EVENT", "VARIANT", event="armour"))

        el.shoot_brute(ctx, dv.BODY_PITCHES, stop=armoured)
        body = [e for e in ctx.tail.events_since(cursor, "BZ_EVENT", "VARIANT", event="armour")
                if e.fields.get("loc") not in dv.HEAD_LOCS]
        ctx.require("body_armour_logged", bool(body), "no armour event")
        hits = dv.effects(ctx, cursor, "hit")
        common.record(ctx, "armour", body[0].raw)
        common.record(ctx, "headhunter_hits", [h.raw for h in hits])
        ctx.require("headhunter_0_7_first", any(abs(float(h.fields.get("mult", "0")) - 0.7) < 1e-3 for h in hits), str([h.raw for h in hits]))
        f = body[0].fields
        dealt, taken = int(f["dealt"]), int(f["taken"])
        ctx.require("armour_on_the_scaled_hit", f.get("pct") == "50" and taken == dealt // 2, body[0].raw)
        hit = next(h for h in hits if abs(float(h.fields.get("mult", "0")) - 0.7) < 1e-3)
        base = int(hit.fields["damage"])
        ctx.require("brute_takes_0_35x", abs(taken - int(base * 0.35)) <= 1, f"base {base}, taken {taken}")
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
