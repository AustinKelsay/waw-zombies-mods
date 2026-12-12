"""Gauntlet Squad Station on sumpf."""
import _requisitions as req

SCENARIO = req.scenario("sumpf", "marked", "elite_hunter", rogue=True, locked=True)


def run(ctx):
    req.check(ctx, "sumpf", "marked", "elite_hunter", locked=True)
