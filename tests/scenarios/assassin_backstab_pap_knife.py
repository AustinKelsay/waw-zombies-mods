"""Real melee Backstab with pap_knife."""
from _assassin_melee import spec, run_variant

SCENARIO = spec("pap_knife")


def run(ctx):
    run_variant(ctx, "pap_knife")
