"""Opt-in visual pilot. Send only two isolated solo Station frames to Finite via Pi."""
import json
import subprocess

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="finite_perk_station", title="Finite Mistral 5 Nano shops for Juggernog from live frames",
    map_name="nazi_zombie_factory", tiers=(), explicit_only=True, fresh_boot=True,
    dvars=common.ENHANCED_DVARS, launch_cmd="+map", timeout_s=260,
)
MODEL = "finite/mistral-5-nano"


def choose(path):
    response = subprocess.run([
        "pi", "--no-session", "--no-tools", "--no-extensions", "--no-mcp", "--no-skills",
        "--no-context-files", "--no-prompt-templates", "--no-approve", "--model", MODEL,
        "--thinking", "off", "--system-prompt", "You are a game UI tester. Answer in JSON only.",
        "-p", "@" + str(path.resolve()),
        'Inspect the Juggernog row. Buy the next unowned tier, starting with the base before II. '
        'Read OWNED and GET TIER I carefully. Return {"button":"tier1"} for base, '
        '{"button":"tier2"} for the upgrade if base is owned, or {"button":"none"} if unclear.',
    ], capture_output=True, text=True, timeout=45, check=True)
    return json.loads(response.stdout)["button"]


def buy_tier(ctx, expected, price, score):
    common.open_station(ctx, "perks")
    choice = choose(ctx.capture(expected + "_menu").path)
    common.record(ctx, "pilot", dict(model=MODEL, choice=choice))
    ctx.require("valid_next_purchase", choice == expected, str(choice))
    button = {"tier1": "btn_perk_juggernog", "tier2": "btn_t2_juggernog"}[choice]
    ctx.refocus()
    event = common.click_item(ctx, "perks", button, "juggernog")
    common.close_station(ctx)
    score = common.expect_purchase(ctx, event, status="ok", cost=price, score_before=score)
    perks = ctx.probe("perks")
    ctx.require("tier_applied", "juggernog" in perks["t" + expected[-1]].split(","), str(perks))
    ctx.capture(expected + "_result")
    return score


def run(ctx):
    common.arrange_solo(ctx, points=10000)
    score = 10000
    for expected, price in (("tier1", 2500), ("tier2", 5000)):
        with ctx.step(expected):
            score = buy_tier(ctx, expected, price, score)
