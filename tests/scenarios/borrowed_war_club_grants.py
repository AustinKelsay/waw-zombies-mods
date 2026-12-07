"""#237: at the two-primary cap, stock grants replace the gun under the War Club."""
import _borrowed_weapons as borrowed

SCENARIO = borrowed.scenario("war_club", 2)


def run(ctx):
    borrowed.run_case(ctx, "war_club", 2)
