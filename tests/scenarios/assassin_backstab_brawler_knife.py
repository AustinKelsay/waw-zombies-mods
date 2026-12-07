"""Real melee Backstab with brawler_knife."""
from _assassin_melee import spec, run_variant

SCENARIO = spec("brawler_knife")


def run(ctx):
    run_variant(ctx, "brawler_knife")
