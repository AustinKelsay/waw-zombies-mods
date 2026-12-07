"""Real melee Backstab with brawler_bowie."""
from _assassin_melee import spec, run_variant

SCENARIO = spec("brawler_bowie")


def run(ctx):
    run_variant(ctx, "brawler_bowie")
