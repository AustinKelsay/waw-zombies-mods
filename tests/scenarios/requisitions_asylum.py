"""Gauntlet Squad Station on asylum."""
import _requisitions as req

SCENARIO = req.scenario("asylum", "bargain_bin", "close_quarters", rogue=True, locked=False)


def run(ctx):
    req.check(ctx, "asylum", "bargain_bin", "close_quarters", locked=False)
