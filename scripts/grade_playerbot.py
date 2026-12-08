#!/usr/bin/env python3
"""Replay an Enhanced Nacht Player Bot attempt offline."""

import argparse
from dataclasses import asdict
import json

from waw_harness.playerbot_grader import grade_attempt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", help="path to the copied attempt.json")
    parser.add_argument("--expect", choices=(
        "pass", "player_died", "controller_stuck", "game_assertion_failed", "rig_failed",
    ), help="expected labelled control outcome")
    parser.add_argument("--reason", help="expected reason code for a labelled control")
    args = parser.parse_args(argv)
    if args.reason is not None and args.expect is None:
        parser.error("--reason requires --expect")
    verdict = grade_attempt(args.manifest)
    print(json.dumps({**asdict(verdict), "label": verdict.label}, sort_keys=True))
    if args.expect is None:
        return 0 if verdict.outcome == "pass" and verdict.eligibility.eligible else 1
    return 0 if (verdict.outcome == args.expect
                 and (args.reason is None or verdict.reason == args.reason)
                 and (args.expect != "pass" or verdict.eligibility.eligible)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
