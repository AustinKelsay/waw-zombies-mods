"""Squad orders on Der Riese."""

import _companion_orders

SCENARIO = _companion_orders.scenario("factory")


def run(ctx) -> None:
    _companion_orders.run(ctx, "factory")
