#!/usr/bin/env python3
"""Refresh stock repair-trigger footprints and missing interaction-trigger points from a read-only fastfile copy.

Each exterior_goal targets a script_struct used by stock blocker_trigger_think
to spawn its repair trigger at groundpos(origin), using radius/height (defaults 96).
The exterior_goal itself is an AI approach point outside the opening, not that trigger.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import zlib

FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/stock_map_entities.json"


# Explicitly selected purchase/interaction triggers, not audio, AI or playable-area volumes.
INTERACTABLE_TARGETS = {
    "treasure_chest_use", "weapon_upgrade", "weapon_cabinet_use",
    "warehouse_electric_trap", "wuen_electric_trap", "bridge_electric_trap",
    "elec_trap_trig", "pendulum_buy_trigger", "zipline_buy_trigger",
    "betty_purchase", "gas_access", "use_power_switch", "use_master_switch",
    "zombie_vending", "zombie_door", "zombie_debris", "zombie_double_door",
}


def read_entities(ff: Path) -> list[dict]:
    payload = zlib.decompress(ff.read_bytes()[12:])
    return [
        {k.decode("latin1"): v.decode("latin1")
         for k, v in re.findall(rb'^"([^"\n]+)" "([^"\n]*)"$', block, re.M)}
        for block in re.findall(rb'(?m)^\{\n(?:"[^\n]+"\n)+\}', payload)
    ]


def extract_footprints(entities: list[dict], map_name: str) -> list[dict]:
    records = []
    for goal in (e for e in entities if e.get("targetname") == "exterior_goal"):
        targets = [e for e in entities
                   if e.get("classname") == "script_struct" and e.get("targetname") == goal["target"]]
        if len(targets) != 1:
            raise ValueError(f"{map_name}: {goal['target']}: expected one repair-trigger struct")
        e = targets[0]
        records.append({
            "classname": e["classname"],
            "targetname": e["targetname"],
            "script_noteworthy": e.get("script_noteworthy", ""),
            "zombie_weapon_upgrade": "",
            "origin": [float(v) for v in e["origin"].split()],
            "barricade_footprint": {
                "radius": float(e.get("radius", "96")),
                "height": float(e.get("height", "96")),
                "yaw": float(e["angles"].split()[1]),
                "exterior_goal": [float(v) for v in goal["origin"].split()],
            },
        })
    return records


def missing_interactables(entities: list[dict], retained: list[dict]) -> list[dict]:
    """Add actual brush-trigger origins missing from the old curated point inventory."""
    records = []
    for e in entities:
        if e.get("targetname") not in INTERACTABLE_TARGETS or not e.get("classname", "").startswith("trigger"):
            continue
        if "origin" not in e:
            continue
        origin = [float(v) for v in e["origin"].split()]
        if any(row["targetname"] == e["targetname"] and math.dist(row["origin"], origin) < 1
               for row in retained + records):
            continue
        records.append({
            "classname": e["classname"],
            "targetname": e["targetname"],
            "script_noteworthy": e.get("script_noteworthy", ""),
            "zombie_weapon_upgrade": e.get("zombie_weapon_upgrade", ""),
            "origin": origin,
            "placement_trigger": True,
        })
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zone-dir", required=True, type=Path, help="Read-only copy of zone/english")
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--check", action="store_true", help="Check fixture without writing")
    args = parser.parse_args()
    original = args.fixture.read_text(encoding="utf-8")
    fixture = json.loads(original)
    for map_name, records in fixture.items():
        entities = read_entities(args.zone_dir / f"{map_name}.ff")
        footprints = extract_footprints(entities, map_name)
        retained = [e for e in records if "barricade_footprint" not in e and not e.get("placement_trigger")]
        interactables = missing_interactables(entities, retained)
        fixture[map_name] = retained + interactables + footprints
        print(f"{map_name}: {len(footprints)} repair triggers, {len(interactables)} supplemental interaction triggers")
    result = json.dumps(fixture, indent=2) + "\n"
    if args.check:
        return int(result != original)
    args.fixture.write_text(result, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
