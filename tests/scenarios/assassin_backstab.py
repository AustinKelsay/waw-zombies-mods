"""Real melee Backstab with knife."""
from _assassin_melee import spec, run_variant

SCENARIO = spec("knife")


def run(ctx):
    run_variant(ctx, "knife")
