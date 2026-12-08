"""Damage cancels and plain hits on asylum; see _damage_cancel."""

import _damage_cancel

SCENARIO = _damage_cancel.scenario("asylum")


def run(ctx) -> None:
    _damage_cancel.run(ctx, "asylum")
