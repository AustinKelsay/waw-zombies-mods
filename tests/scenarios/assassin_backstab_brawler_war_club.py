"""Real melee Backstab with brawler_war_club."""
from _assassin_melee import spec, run_variant

SCENARIO = spec("brawler_war_club")


def run(ctx):
    run_variant(ctx, "brawler_war_club")
