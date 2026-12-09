"""Damage cancels and plain hits on prototype; see _damage_cancel."""

import _damage_cancel

SCENARIO = _damage_cancel.scenario("prototype")


def run(ctx) -> None:
    _damage_cancel.run(ctx, "prototype")
