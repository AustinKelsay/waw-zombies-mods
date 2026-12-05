"""Real melee Backstab with bowie."""
from _assassin_melee import spec, run_variant

SCENARIO = spec("bowie")


def run(ctx):
    run_variant(ctx, "bowie")
