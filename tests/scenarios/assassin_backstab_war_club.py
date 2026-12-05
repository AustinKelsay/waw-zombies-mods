"""Real melee Backstab with war_club."""
from _assassin_melee import spec, run_variant

SCENARIO = spec("war_club")


def run(ctx):
    run_variant(ctx, "war_club")
