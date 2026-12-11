"""#386: the bowie stays in the Melee Slot through a Solo Quick Revive save (see _melee_slot_revive)."""
import _melee_slot_revive as melee

SCENARIO = melee.scenario("bowie")


def run(ctx):
    melee.run_case(ctx, "bowie")
