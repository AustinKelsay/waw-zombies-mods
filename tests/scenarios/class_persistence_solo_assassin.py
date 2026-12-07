"""assassin keeps every Class ability through a Solo Quick Revive save from a real lethal claw (ADR-0010)."""

import _class_persistence as cp

SCENARIO = cp.solo_scenario("assassin")


def run(ctx) -> None:
    cp.run_solo(ctx, "assassin")
