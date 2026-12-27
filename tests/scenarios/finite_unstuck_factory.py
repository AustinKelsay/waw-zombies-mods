"""Drive into the courtyard wall, then let the solo controller recover by real mouse and Use."""

import time

import _common as common
import _slide as slide
from run_finite_survival import Player
from waw_harness import finite_arbiter, finite_reflex, playerbot_combat
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="finite_unstuck_factory",
    title="Playtester backs out of a sustained wall stall and restores its view",
    map_name="nazi_zombie_factory",
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    tiers=(),
    explicit_only=True,
    fresh_boot=True,
    timeout_s=180,
)


def run(ctx):
    with ctx.step("walk_into_wall"):
        common.arrange_solo(ctx, points=500)
        common.stand_at(ctx, slide.SPOT, slide.FACE_YAW, pitch=15)
        ctx.refocus()
        player = Player(ctx.session, ctx.input, ctx.evidence.ensure(), limit=0, seconds=120)
        player.mode = "enhanced"
        bot = finite_reflex.Reflex(player)
        bot.ctx.bridge = ctx.bridge
        bot.set_order({"goal": "hold", "style": "careful", "tactics": ["unstuck"]})
        # Keep pushing east against the wall so steering cannot dodge around the obstruction.
        deadline = time.monotonic() + 65
        try:
            bot._apply_movement(finite_arbiter.MovementProposal(keys="w"), None)
            while True:
                player.check()
                sample = playerbot_combat.sample_game(bot.ctx)
                if sample and bot.tactics_ctrl.recovery_due(sample, moving=bool(bot._held_keys)):
                    break
                if time.monotonic() > deadline:
                    ctx.fail("No sustained stall on the east wall")
                time.sleep(0.15)
            ctx.require("reached_wall", sample.eye[0] > 160, str(sample.eye))
            cursor = ctx.tail.cursor()
            bot.tick()
        finally:
            ctx.input.release_all()
    with ctx.step("verify_recovery"):
        ctx.require("verified_recovery", bot.coverage.tactics["unstuck"] == 1, str(bot.coverage.tactics))
        event = ctx.wait_event("BZ_EVENT", "UNSTUCK", since=cursor, timeout_s=2)
        after = ctx.probe("players")
        common.record(ctx, "rescue", dict(before=sample.eye, after=after, event=event.fields))
        ctx.require("moved_back", float(after["origin"].split(",")[0]) <= sample.eye[0] - 50, str(after))
        ctx.require("pitch_restored", abs(float(after["pitch"]) - sample.pitch) <= 5, str(after))
