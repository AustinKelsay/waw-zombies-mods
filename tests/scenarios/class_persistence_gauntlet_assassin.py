"""assassin keeps the Class and every ability through a Zombie Gauntlet Stage Transition (ADR-0010)."""

import _class_persistence as cp

SCENARIO = cp.gauntlet_scenario("assassin")


def run(ctx) -> None:
    cp.run_gauntlet(ctx, "assassin")
