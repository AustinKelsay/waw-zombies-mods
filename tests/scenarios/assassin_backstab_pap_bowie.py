"""Real melee Backstab with pap_bowie."""
from _assassin_melee import spec, run_variant

SCENARIO = spec("pap_bowie")


def run(ctx):
    run_variant(ctx, "pap_bowie")
