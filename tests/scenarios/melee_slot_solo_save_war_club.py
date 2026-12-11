"""#386: the war club stays in the Melee Slot through a Solo Quick Revive save (see _melee_slot_revive)."""
import _melee_slot_revive as melee

SCENARIO = melee.scenario("war_club")


def run(ctx):
    melee.run_case(ctx, "war_club")
