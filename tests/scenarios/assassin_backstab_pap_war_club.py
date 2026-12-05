"""Real melee Backstab with pap_war_club."""
from _assassin_melee import spec, run_variant

SCENARIO = spec("pap_war_club")


def run(ctx):
    run_variant(ctx, "pap_war_club")
