"""Gauntlet Squad Station on factory."""
import _requisitions as req

SCENARIO = req.scenario("factory", "headhunter", "sharpshooter", rogue=False, locked=False)


def run(ctx):
    req.check(ctx, "factory", "headhunter", "sharpshooter", locked=False)
