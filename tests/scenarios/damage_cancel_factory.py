"""Damage cancels and plain hits on factory; see _damage_cancel."""

import _damage_cancel

SCENARIO = _damage_cancel.scenario("factory")


def run(ctx) -> None:
    _damage_cancel.run(ctx, "factory")
