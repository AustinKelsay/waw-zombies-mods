"""#237: at Mule Kick II's four-primary cap, stock grants replace the gun under the Boomerang."""
import _borrowed_weapons as borrowed

SCENARIO = borrowed.scenario("blade_boomerang", 4)


def run(ctx):
    borrowed.run_case(ctx, "blade_boomerang", 4)
