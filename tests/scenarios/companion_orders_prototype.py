"""Squad orders on Nacht der Untoten."""

import _companion_orders

SCENARIO = _companion_orders.scenario("prototype")


def run(ctx) -> None:
    _companion_orders.run(ctx, "prototype")
