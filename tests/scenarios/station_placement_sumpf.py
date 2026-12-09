"""Placement survey, #311."""
import _station_placement as placement

SCENARIO = placement.scenario("sumpf")


def run(ctx):
    placement.run_survey(ctx, "sumpf")
