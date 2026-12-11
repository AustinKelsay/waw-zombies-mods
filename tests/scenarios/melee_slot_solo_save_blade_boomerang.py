"""#386: the blade boomerang stays in the Melee Slot through a Solo Quick Revive save (see _melee_slot_revive)."""
import _melee_slot_revive as melee

SCENARIO = melee.scenario("blade_boomerang")


def run(ctx):
    melee.run_case(ctx, "blade_boomerang")
