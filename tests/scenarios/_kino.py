"""Check the optional Kino playtest logs without requiring that map in stock CI."""
import argparse
from pathlib import Path
import re


def events(log, name):
    for raw in re.findall(r"(?:BZ|GAUNTLET)_EVENT\|" + name + r"\|([^\r\n]+)", log):
        yield dict(field.split("=", 1) for field in raw.split(";") if "=" in field)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inspect(log, map_name="kinodertoten"):
    require(not re.search(r"script compile error|Exceeded limit of|file 'maps/(?:_bz_|_gauntlet_|createfx/kinodertoten)", log),
            "Engine limit, compile error or add-on runtime error")
    require(any(all(row.get(key) == "1" for key in ("perks", "classes", "elements", "pap", "companions"))
                and row.get("map") == map_name for row in events(log, "BZ_INIT")), "Missing features on " + map_name)
    require(any(row.get("match") == "1" for row in events(log, "BUILD_PARITY_ACK")), "Build mismatch or no ACK")
    require(any(events(log, "ROUND_START")), "No playable round")


def check_route(logs, roguelite=False):
    """Check each leg of the shortened Der Riese → Kino → Nacht test."""
    route = ("nazi_zombie_factory", "kinodertoten", "nazi_zombie_prototype")
    require(len(logs) == len(route), "Supply three ordered stage logs")
    run_ids, builds = set(), set()
    saved = None
    last_perks = []
    for index, (log, name) in enumerate(zip(logs, route)):
        inspect(log, name)
        for ack in events(log, "BUILD_PARITY_ACK"):
            require(ack.get("match") == "1" and ack["client_build"] == ack["host_build"], "Mismatched build")
            builds.add(ack["host_build"])
        stages = list(events(log, "STAGE_INIT"))
        require(len(stages) == 1, "Expected one stage per log")
        stage = stages[0]
        run_ids.add(stage["run_id"])
        require(stage["map"] == name and int(stage["stage"]) == index + 1, "Wrong stage or map")
        require(int(stage["start_round"]) == index + 1, "Round count changed")
        applied = next(events(log, "POINTS_APPLIED"), None)
        require(applied and applied["map"] == name, "Missing points")
        if saved:
            require(applied["player"] == saved["player"] and applied["carried"] == saved["points"],
                    "Lost points across a transition")
        if index + 1 < len(route):
            require(stage["next_map"] == route[index + 1], "Unexpected destination")
            require("GAUNTLET_EVENT|KINO_SWITCH|" + stage["next_map"] in log, "No handoff")
            saved = next(events(log, "POINTS_SAVED"), None)
            require(saved and saved["map"] == name, "Missing saved points")
        rolls = list(events(log, "ROGUELITE_PERKS"))
        require(len(rolls) == int(roguelite), "Wrong mode or missing perk roll")
        for roll in rolls:
            for field in ("perks", "spots"):
                values = roll[field].split(",")
                require(len(set(values)) == len(values) == 3 and all(values), "Invalid perk roll")
            perks = roll["perks"].split(",")
            require(set(last_perks).isdisjoint(perks), "Repeat perk")
            last_perks = perks
    require(len(run_ids) == 1 and len(builds) == 1, "Run or build changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs="+")
    parser.add_argument("--route", choices=("gauntlet", "roguelite"), help="Check the shortened three-stage run")
    parser.add_argument("--shops", action="store_true", help="Require all four UI purchases across logs")
    args = parser.parse_args()
    if args.route:
        check_route([p.read_text(encoding="latin1") for p in args.logs], args.route == "roguelite")
        print(args.route, "passed the solo route check")
        return
    purchases = set()
    for path in args.logs:
        log = path.read_text(encoding="latin1")
        inspect(log)
        for purchase in events(log, "STATION_PURCHASE"):
            if purchase.get("source") == "ui" and purchase.get("status") == "ok":
                purchases.add(purchase["item"])
        print(f"{path.name} passed local checks")
    if args.shops:
        require({"medic", "hire", "speed_cola", "single_pap"} <= purchases, "Missing station purchase")
    print("Two-player co-op requires separate verification.")


if __name__ == "__main__":
    main()
