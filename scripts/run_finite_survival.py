#!/usr/bin/env python3
"""Solo play with a local fixed order or model decisions based on isolated game frames."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
import tempfile
from pathlib import Path
import signal
import subprocess
import time

from record_playerbot import clean_playtest_profile
from waw_harness import bridge, capture, frontend, session, finite_catalog, finite_reflex, finite_recording, finite_replay
from waw_harness.input import XInput
from waw_harness.playerbot_kite_engine import NACHT
from waw_harness.scenarios import ScenarioFailure, wait_rendered

ROOT = Path(__file__).resolve().parents[1]
MODEL = "finite/mistral-5-nano"
OPENCODE_MODEL = "tailnet-spark/mistral-5-nano"
ROWS = {"solo": (119, 152), "gauntlet": (164, 274), "nacht": (235, 232)}
ALL_MENU_ROWS = {
    "solo": (119, 152),
    **finite_catalog.SOLO_MODE_ROWS,
    **finite_catalog.SOLO_MAP_ROWS,
}
MOVES = {"still": None, "forward": "w", "back": "s", "left": "a", "right": "d"}
MENU = """Start a SOLO Zombie Gauntlet run on Nacht der Untoten. Pick ONLY the next
visible button on this screen. Stay offline. On the Yes/No notice "Do you want to
create online profile now?" choose No with {"select":"no"}. On a Create or Select
Online Profile dialog with a Cancel button reply {"select":"cancel"}. Otherwise
answer {"select":"solo"} for SOLO, {"select":"gauntlet"}
for ZOMBIE GAUNTLET (regular), {"select":"nacht"} for Nacht der Untoten, or
{"select":"wait"} if none are visible."""
PLAY = """Survive solo WaW Zombies. Back into a corner facing into the room.
Turn away from walls or windows to find zombies. Aim at chest height. Knife kills
in one hit up close in round one. Reply only with a compact JSON object:
seen (3 words on a visible target or landmark), turn (integer degrees -90 left
to 90 right), pitch (-12 up to 12 down), move (forward/back/left/right/still
for 0.85s), action (knife/fire/use/reload/idle). Aim is center screen. A knife
choice keeps swinging for up to 9s until next decision. Fire shoots five rounds.
Your recent moves: """


def resize(frame):
    view = frame.with_suffix(".jpg")
    subprocess.run(["magick", str(frame), "-resize", "768x432", "-quality", "84", str(view)],
                   check=True, capture_output=True, timeout=3)
    return view


def ask(frame, prompt, timeout=25):
    result = subprocess.run([
        "pi", "--no-session", "--no-tools", "--no-extensions", "--no-mcp", "--no-skills",
        "--no-context-files", "--no-prompt-templates", "--no-approve", "--model", MODEL,
        "--thinking", "off", "--system-prompt", "Play the game. Reply in JSON only.",
        "-p", "@" + str(frame.resolve()), prompt,
    ], text=True, capture_output=True, check=True, timeout=timeout)
    return result.stdout.strip()


def ask_opencode(frame, prompt, timeout=25):
    """Use the installed OpenCode provider and its own authentication, with tools denied."""
    config = Path.home() / ".config/opencode/opencode.json"
    settings = json.loads(config.read_text())
    limits = {"permission": {"*": "deny"}, "share": "disabled", "enabled_providers": ["tailnet-spark"],
              "small_model": OPENCODE_MODEL, "mcp": {key: {"enabled": False} for key in settings.get("mcp", {})}}
    env = dict(os.environ, OPENCODE_CONFIG_CONTENT=json.dumps(limits), OPENCODE_DISABLE_DEFAULT_PLUGINS="1",
               OPENCODE_DISABLE_SKILLS="1", OPENCODE_DISABLE_CLAUDE_CODE="1")
    with tempfile.TemporaryDirectory() as workdir:
        result = subprocess.run([
            "opencode", "run", "--model", OPENCODE_MODEL, "--archived", "--title", "WaW solo playtest",
            "--format", "json", "--file", str(frame.resolve()), "--",
            "Play the game. Use only the attached image and these instructions. Reply in JSON only. " + prompt,
        ], env=env, cwd=workdir, text=True, capture_output=True, check=True, timeout=timeout)
    parts = []
    for line in result.stdout.splitlines():
        event = json.loads(line)
        if event["type"] == "text":
            parts.append(event["part"]["text"])
        elif event["type"] in ("error", "tool_use"):
            raise subprocess.SubprocessError("OpenCode request failed")
    if not parts:
        raise subprocess.SubprocessError("OpenCode returned no decision")
    return "".join(parts).strip()


def parse_choice(raw, expected=None):
    data = json.loads(raw.removeprefix("```json").removeprefix("```").removesuffix("```"))
    if not isinstance(data, dict):
        raise ValueError("expected object")
    if expected:
        if expected == "solo" and data in ({"select": "cancel"}, {"select": "no"}):
            return data
        if expected not in ALL_MENU_ROWS or data != {"select": expected}:
            raise ValueError("no valid visible menu choice")
    elif (set(data) != {"seen", "turn", "pitch", "move", "action"}
          or not isinstance(data["seen"], str) or not 1 <= len(data["seen"]) <= 160
          or type(data["turn"]) is not int or abs(data["turn"]) > 90
          or type(data["pitch"]) is not int or abs(data["pitch"]) > 12
          or data["move"] not in tuple(MOVES)
          or data["action"] not in ("knife", "fire", "use", "reload", "idle")):
        raise ValueError("invalid action")
    return data


class Wipe(Exception):
    """Terminal event observed. Stop input even if Pi is still thinking."""


class StageClear(Exception):
    """Discard any outstanding action from the previous map."""


class Player:
    def __init__(self, engine, controls, out, limit, seconds):
        self.engine, self.x, self.out = engine, controls, out
        self.start = time.monotonic()
        self.limit, self.seconds = limit, seconds
        self.calls = 0
        self.history = []
        self.run_id = None
        self.stage_cursor = 0
        self.stage_start = 0
        self.stages = []
        self.clear = None
        self.checked_events = 0
        self.enhanced_round = None
        self.knife_until = self.next_hit = 0
        self.play_start = None
        self.win = controls.find_game_window()
        if not self.win:
            raise RuntimeError("game window missing")
        controls.focus(self.win)
        self.reflex = None
        self.ask = ask
        self.model = MODEL
        self.mode = "gauntlet"
        self.start_map_key = "nacht"
        self.test_everything = False
        self.focus = ""
        self.fixed_order = None

    def elapsed(self):
        return round(time.monotonic() - self.start, 3)

    def check(self):
        tail = self.engine.tail
        tail.poll()
        # Thousands of combat probes accumulate. Only inspect new events on each input.
        for event in tail.events[self.checked_events:]:
            self.checked_events += 1
            if self.mode == "enhanced" and event.matches("BZ_EVENT", "END_GAME"):
                raise Wipe()
            if event.family != "GAUNTLET_EVENT":
                continue
            if event.event_type == "RUN_WIPE":
                raise Wipe()
            if self.run_id and event.event_type == "STAGE_CLEAR":
                self.clear = event
                raise StageClear()
        if self.elapsed() >= self.seconds:
            raise RuntimeError("time limit")
        if not self.engine.alive() or tail.has_fatal():
            raise RuntimeError("engine exit or fatal error")
        if not self.x.is_focused(self.win):
            raise RuntimeError("lost game focus")

    def snap(self, name):
        win = self.x.find_game_window()
        if win != self.win or win.client_size != (1280, 720) or not self.x.is_focused(win):
            raise RuntimeError(f"unexpected game window {self.win} -> {win}")
        path = self.out / (name + ".png")
        capture.capture_frame(self.engine.display_name, path, label=name,
                              region=(*win.client_origin, *win.client_size), fast_png=True)
        return path

    def tick(self):
        self.check()
        now = time.monotonic()
        if self.next_hit <= now < self.knife_until:
            self.x.press("v", .08)
            self.next_hit = now + .6
        time.sleep(.05)

    def menu_sequence(self):
        if self.fixed_order is not None:
            return ()  # Local benchmark launches directly into the requested map.
        if self.mode == "enhanced":
            return ("solo", "enhanced")
        return ("solo", self.mode, self.start_map_key)

    def menu_prompt(self):
        if self.mode == "gauntlet" and self.start_map_key == "nacht":
            return MENU
        mode_label = {"gauntlet": "ZOMBIE GAUNTLET", "roguelite": "GAUNTLET ROGUELITE",
                      "enhanced": "ENHANCED MODE"}[self.mode]
        map_label = {"nacht": "Nacht der Untoten", "verruckt": "Verruckt",
                     "sumpf": "Shi No Numa", "factory": "Der Riese"}[self.start_map_key]
        return (f"Start a SOLO {mode_label} run on {map_label}. Pick ONLY the next visible button on this screen. "
                'Stay offline. On "Do you want to create online profile now?" reply {"select":"no"}. '
                'On a Create/Select Online Profile dialog reply {"select":"cancel"}. Otherwise answer '
                f'{{"select":"solo"}} for SOLO, {{"select":"{self.mode}"}} for {mode_label}, '
                f'{{"select":"{self.start_map_key}"}} for {map_label}, or {{"select":"wait"}} if none are visible.')

    def choose(self, pool, expected=None):
        prompt = self.menu_prompt() if expected else PLAY + json.dumps(self.history[self.stage_start:][-2:])
        for _ in range(3):
            self.check()
            if self.calls >= self.limit:
                raise RuntimeError("decision limit")
            frame = self.snap(f"{self.calls + 1:03d}")
            if not expected:
                # Archive lossless evidence, send a smaller view for live decisions.
                frame = resize(frame)
            self.check()
            self.calls += 1
            t = self.elapsed()
            record = dict(at=t, frame=frame.name)
            slow_menu = bool(expected and self.reflex)
            future = pool.submit(self.ask, frame, prompt, 90 if slow_menu else 25)
            try:
                while not future.done():
                    self.tick()
                self.check()
                try:
                    raw = future.result()
                except subprocess.SubprocessError as exc:
                    record["discarded"] = type(exc).__name__
                    continue
                if self.elapsed() - t > 15:
                    if not slow_menu or self.snap(f"recheck-{self.calls}").read_bytes() != frame.read_bytes():
                        record["discarded"] = "stale response"
                        continue
                    record["unchanged_menu"] = True
                try:
                    choice = parse_choice(raw, expected)
                except ValueError:
                    record["rejected"] = raw[:200]
                    continue
                record["choice"] = choice
                return choice
            finally:
                if not future.done():
                    record["discarded"] = "interrupted"
                record["elapsed"] = round(self.elapsed() - t, 3)
                print(record, flush=True)
                with (self.out / "decisions.jsonl").open("a") as f:
                    print(json.dumps(record), file=f)
        raise RuntimeError("three consecutive unsuccessful requests")

    def act(self, choice):
        self.check()
        self.knife_until = 0
        dx, dy = (round(choice[k] / .11) for k in ("turn", "pitch"))
        steps = max(1, (max(abs(dx), abs(dy)) + 59) // 60)
        for i in range(steps):
            if dx or dy:
                self.check()
                self.x.move_relative(*(n * (i + 1) // steps - n * i // steps for n in (dx, dy)))
                time.sleep(.045)
        key = MOVES[choice["move"]]
        action = choice["action"]
        self.check()
        try:
            if key:
                self.x.key_down(key)
            end = time.monotonic() + .85
            if action == "knife":
                self.knife_until = time.monotonic() + 9
            elif action == "fire":
                for _ in range(5):
                    self.check()
                    with self.x.hold_button(1):
                        time.sleep(.07)
                    time.sleep(.12)
            elif action == "use":
                self.x.key_down("f")
            elif action == "reload":
                self.x.press("r")
            while time.monotonic() < end:
                self.tick()
        finally:
            self.x.release_all()

    def request_strategy(self, pool, previous, *, prep=False):
        self.check()
        if self.calls >= self.limit:
            raise RuntimeError("decision limit")
        view = resize(self.snap(f"{self.calls + 1:03d}"))
        self.check()
        self.calls += 1
        record = dict(at=self.elapsed(), frame=view.name)
        if prep:
            record["phase"] = "prep"
        prompt = finite_reflex.STRATEGY_ALL if self.test_everything else finite_reflex.STRATEGY
        if self.focus:
            prompt = f"Test focus: {self.focus}\n" + prompt
        # A request during prep must never describe gear from the old map.
        if not prep and isinstance(self.reflex.loadout, dict):
            record["loadout"] = self.reflex.loadout
            prompt = "Equipped now: " + json.dumps(record["loadout"]) + "\n" + prompt
        if not prep and hasattr(self.reflex, "feasible_summary"):
            summary = self.reflex.feasible_summary()
            if isinstance(summary, dict):
                record["world"] = summary
                prompt = "Map options: " + json.dumps(summary) + "\n" + prompt
        # With no active strategy a stalled model leaves the player idle.
        # Retry with a fresh frame while there is still time to act.
        timeout = 75 if previous else (30 if prep else (35 if self.test_everything else 18))
        return record, pool.submit(self.ask, view, prompt + json.dumps(previous), timeout)

    def play_assisted(self, pool, opening=None):
        self.reflex.reset()
        if self.fixed_order is not None:
            order = dict(self.fixed_order)
            self.reflex.set_order(order)
            self.history.append(order)
            with (self.out / "decisions.jsonl").open("a") as f:
                print(json.dumps(dict(at=self.elapsed(), fixed=True, choice=order)), file=f)
            while True:
                self.reflex.tick()
        due = 0
        failures = 0
        while True:
            while self.elapsed() < due:
                self.reflex.tick()
            if opening is not None:
                record, future = opening
                opening = None
            else:
                record, future = self.request_strategy(pool, self.reflex.order)
            start = record["at"]
            try:
                while not future.done():
                    self.reflex.tick()
                self.check()
                try:
                    order = finite_reflex.parse_order(future.result())
                except (ValueError, subprocess.SubprocessError) as exc:
                    failures += 1
                    record["discarded"] = type(exc).__name__
                    due = self.elapsed() + 1
                else:
                    failures = 0
                    self.reflex.set_order(order)
                    self.history.append(order)
                    record["choice"] = order
                    due = self.elapsed() + 16
            finally:
                if "choice" not in record and "discarded" not in record:
                    future.cancel()
                    record["discarded"] = "interrupted"
                record["elapsed"] = round(self.elapsed() - start, 3)
                with (self.out / "decisions.jsonl").open("a") as f:
                    print(json.dumps(record), file=f)
            if failures >= 3:
                raise RuntimeError("three consecutive unsuccessful strategy requests")

    def play(self, pool):
        time.sleep(.6)
        for expected in self.menu_sequence():
            for _ in range(7):
                row = self.choose(pool, expected)["select"]
                if row == expected:
                    break
                self.check()
                if row == "no":
                    self.x.click(self.win.client_origin[0] + 170, self.win.client_origin[1] + 434)
                else:
                    self.x.press("Escape")
                time.sleep(1)
            else:
                raise RuntimeError("offline profile prompt did not close")
            self.check()
            self.x.click(*(a + b for a, b in zip(self.win.client_origin, ALL_MENU_ROWS[row])))
            time.sleep(.9)
        while True:
            try:
                opening = self.wait_for_stage(pool)
                if self.reflex:
                    self.play_assisted(pool, opening)
                while True:
                    choice = self.choose(pool)
                    self.act(choice)
                    self.history.append(choice)
            except StageClear:
                self.x.release_all()
                self.knife_until = 0
                self.stage_cursor = self.clear.offset + 1
                self.stage_start = len(self.history)

    def expected_transition(self, stage):
        expected_rl = "1" if self.mode == "roguelite" else "0"
        return (self.clear and self.stages
                and self.clear.matches(stage=self.stages[-1]["stage"], map=self.stages[-1]["map"])
                and stage.matches(stage=self.clear.fields.get("next_stage"), map=self.clear.fields.get("next_map"),
                                  run_id=self.run_id, roguelite=expected_rl)
                # A single included map repeats. Verify advancement by stage and server epoch.
                and stage.fields["stage"] != self.stages[-1]["stage"]
                and stage.epoch > self.clear.epoch and stage.epoch == self.engine.tail.epoch
                and stage.map_name == stage.fields["map"])

    def wait_for_stage(self, pool=None):
        opening = None
        boon_picked = False
        try:
            tail = self.engine.tail
            deadline = self.elapsed() + 120
            while True:
                self.check()
                stage = tail.first_since(self.stage_cursor, "GAUNTLET_EVENT", "STAGE_INIT")
                first = tail.first_since(self.stage_cursor, "BZ_EVENT", "ROUND_START")
                if self.mode == "enhanced" and first:
                    break
                if stage and first:
                    break
                # In Roguelite Prep, pick an offered Boon automatically when present.
                if (self.reflex and not boon_picked and stage and self.mode == "roguelite"):
                    offered = tail.first_since(stage.offset, "GAUNTLET_EVENT", "BOON", event="offer")
                    if (offered and offered.epoch == stage.epoch and self.expected_transition(stage)
                            and not tail.first_since(offered.offset, "GAUNTLET_EVENT", "PREP_PHASE_END")):
                        self.reflex.station_shopper.pick_boon(1)
                        boon_picked = True
                # Use the new map's prep time for inference only. The controls
                # stay released until the matching solo ROUND_START and render.
                if (pool and self.reflex and self.fixed_order is None and opening is None
                        and stage and self.expected_transition(stage)):
                    prep = tail.first_since(stage.offset, "GAUNTLET_EVENT", "PREP_PHASE_START",
                                            stage=stage.fields["stage"], map=stage.fields["map"])
                    if prep and prep.epoch == stage.epoch:
                        wait_rendered(self.engine.display_name, self.win, self.out / "prep-probe.png",
                                      min(20, self.seconds - self.elapsed()), 20)
                        self.check()
                        if self.expected_transition(stage):
                            opening = self.request_strategy(pool, None, prep=True)
                if self.elapsed() > deadline:
                    self.snap("load-failure")
                    raise RuntimeError("no live Gauntlet round")
                time.sleep(.2)
            self.confirm_stage(stage, first)
            return opening
        except BaseException:
            if opening is not None:
                record, future = opening
                future.cancel()
                record.update(discarded="unverified stage", elapsed=round(self.elapsed() - record["at"], 3))
                with (self.out / "decisions.jsonl").open("a") as f:
                    print(json.dumps(record), file=f)
            raise

    def confirm_stage(self, stage, first):
        if self.mode == "enhanced":
            if stage or not first.matches(players="1", round="1") or not first.map_name:
                raise RuntimeError("unexpected mode")
            if self.fixed_order is not None and first.map_name != finite_catalog.MAP_NAME_BY_KEY[self.start_map_key]:
                raise RuntimeError("unexpected starting map")
            self.enhanced_round = first
            self.run_id = "enhanced"
            self.play_start = self.play_start or self.elapsed()
            wait_rendered(self.engine.display_name, self.win, self.out / "probe.png",
                          min(120, self.seconds - self.elapsed()), 20)
            self.stages.append(dict(mode="enhanced", map=self.engine.tail.current_map,
                                    first_round=first.fields["round"], at=self.elapsed()))
            return
        expected_rl = "1" if self.mode == "roguelite" else "0"
        expected_map = finite_catalog.MAP_NAME_BY_KEY[self.start_map_key]
        if not (stage.matches(roguelite=expected_rl) and first.matches(players="1") and stage.fields.get("run_id")):
            raise RuntimeError("unexpected mode")
        if self.run_id is None:
            if not (stage.matches(stage="1", map=expected_map, start_round="1")
                    and first.matches(round="1")):
                raise RuntimeError("unexpected starting conditions")
            self.run_id = stage.fields["run_id"]
            self.play_start = self.elapsed()
        elif not stage.matches(run_id=self.run_id):
            raise RuntimeError("run changed")
        elif (not self.expected_transition(stage) or first.epoch != stage.epoch
              or not first.matches(round=stage.fields.get("start_round"))):
            raise RuntimeError("unverified map transition")
        print("Live", stage.fields, flush=True)
        wait_rendered(self.engine.display_name, self.win, self.out / "probe.png",
                      min(120, self.seconds - self.elapsed()), 20)
        self.stages.append(dict(stage.fields, first_round=first.fields["round"], at=self.elapsed()))
        if len(self.stages) > 1:
            self.snap(f"arrival-{len(self.stages)}")

    def run(self):
        result = dict(model=self.model if self.fixed_order is None else None, outcome="incomplete")
        if self.fixed_order is not None:
            result["fixed_order"] = self.fixed_order
        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                self.play(pool)
            except Wipe:
                self.x.release_all()
                time.sleep(1.5)
                self.engine.tail.poll()
                self.snap("end")
                if self.mode == "enhanced":
                    first = self.enhanced_round
                    wipe = first and self.engine.tail.first_since(first.offset + 1, "BZ_EVENT", "END_GAME")
                    matched = (wipe and wipe.epoch == first.epoch and wipe.map_name == first.map_name
                               and wipe.matches(map=first.map_name))
                else:
                    wipe = self.engine.tail.first_since(0, "GAUNTLET_EVENT", "RUN_WIPE")
                    matched = wipe and self.run_id and wipe.matches(run_id=self.run_id)
                if self.reflex:
                    played = self.history and self.reflex.acted()
                else:
                    played = any(c["action"] != "idle" or c["move"] != "still" or c["turn"] or c["pitch"]
                                 for c in self.history)
                if matched and played:
                    result.update(outcome="wipe", wipe=wipe.fields)
                    summary = self.engine.tail.first_since(wipe.offset, "GAUNTLET_EVENT", "RUN_SUMMARY")
                    if summary:
                        result["summary"] = summary.fields
                else:
                    result["reason"] = "unmatched wipe or no gameplay"
            except (subprocess.SubprocessError, RuntimeError, OSError, ScenarioFailure) as exc:
                result["reason"] = type(exc).__name__ if isinstance(exc, subprocess.SubprocessError) else str(exc)
            finally:
                self.x.release_all()
                result.update(seconds=self.elapsed(), calls=self.calls, decisions=len(self.history),
                              round_started_at=self.play_start,
                              run_id=self.run_id, inputs=len(self.x.log), stages=self.stages)
                if self.reflex:
                    trace_path = self.out / "trace.jsonl"
                    trace_metrics = (
                        finite_replay.summarize_trace(finite_replay.load_trace(trace_path), tail=self.engine.tail)
                        if trace_path.is_file() else None
                    )
                    result.update(assisted=True, perk_purchases=self.reflex.purchases,
                                  aim_source="engine_guided", actions=dict(self.reflex.counts),
                                  coverage=self.reflex.coverage.summary(),
                                  **({"trace_metrics": trace_metrics} if trace_metrics is not None else {}),
                                  **finite_reflex.evidence(self.engine.tail))
                    (self.out / "combat.log").write_text("\n".join(
                        e.raw for e in self.engine.tail.events if e.family == "BZT" and
                        e.event_type in ("COMBAT_SCORE", "COMBAT_SHOT", "COMBAT_SHOT_TARGET",
                                         "END_SCORE", "COMBAT_RELOAD_START", "COMBAT_VITALS")))
                events = [e.raw for e in self.engine.tail.events if e.family in ("GAUNTLET_EVENT", "BZ_EVENT")]
                (self.out / "events.log").write_text("\n".join(events) + "\n")
                (self.out / "inputs.json").write_text(json.dumps(
                    [(round(t - self.start, 3), k, v) for t, k, v in self.x.log], indent=2))
                (self.out / "report.json").write_text(json.dumps(result, indent=2) + "\n")
                print(result, flush=True)
        return result["outcome"] == "wipe"


def handle_stop(signum, _frame):
    raise SystemExit(128 + signum)


def benchmark_dvars(mode, map_name):
    """Fresh solo game with the same starting resources as the menu route."""
    if mode == "enhanced":
        return (("gauntlet_enabled", "0"), ("gauntlet_roguelite", "0"), ("bz_enabled", "1"),
                ("bz_perks_enabled", "1"), ("bz_classes_enabled", "1"), ("bz_pap_enabled", "1"),
                ("bz_elements_enabled", "1"), ("bz_companions_enabled", "1"))
    return (("gauntlet_enabled", "1"), ("gauntlet_roguelite", str(int(mode == "roguelite"))),
            ("gauntlet_start_map", map_name), ("gauntlet_active", "0"), ("gauntlet_pending_transition", "0"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="record the private game client to gameplay.mp4")
    parser.add_argument("--opencode", action="store_true", help="use OpenCode " + OPENCODE_MODEL + " instead of Pi")
    parser.add_argument("--reflex", action="store_true", help="Mistral strategy with local engine-guided combat")
    parser.add_argument("--mode", choices=("gauntlet", "roguelite", "enhanced"), default="gauntlet",
                        help="solo mode to launch")
    parser.add_argument("--start-map", choices=tuple(finite_catalog.SOLO_MAP_ROWS), default="nacht",
                        help="starting stock map for Gauntlet, Roguelite or any fixed order")
    parser.add_argument("--test-everything", action="store_true",
                        help="expose all weapons, perks, stations, styles and tactics to Mistral")
    parser.add_argument("--focus", default="", help="optional test focus guidance appended to the strategy prompt")
    parser.add_argument("--fixed-order",
                        help="fixed JSON order for local combat, skipping menus and model requests (implies --reflex)")
    parser.add_argument("--max-decisions", type=int, default=60)
    parser.add_argument("--max-seconds", type=int, default=900)
    args = parser.parse_args()
    fixed_order = None
    if args.fixed_order is not None:
        try:
            fixed_order = finite_reflex.parse_order(args.fixed_order)
        except ValueError as exc:
            parser.error(str(exc))
        args.reflex = True
    out = ROOT / ".smoke_logs/finite-survival" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    out.mkdir(parents=True)
    print(out, flush=True)
    # WineD3D can render the menus but leave Nacht black with 4x MSAA.
    with session.EngineSession(profile_managed_externally=True) as engine, ExitStack() as cleanup:
        if args.reflex:
            cleanup.callback(bridge.remove_bridge_files, engine.appdata)
        cleanup.enter_context(clean_playtest_profile(engine, out / "recovery"))
        dvars = (("r_aaSamples", "1"),)
        if args.reflex:
            binds = bridge.install_binds(engine.appdata)
            with binds.open("a", encoding="ascii") as f:
                f.write('bind MOUSE2 "+speed_throw"\n')
                f.write('bind G "+frag"\n')
            dvars += bridge.BRIDGE_BOOT_DVARS
        if args.record:
            monitor = cleanup.enter_context(finite_recording.game_audio())
        expected_dist = ROOT / "dist/test/waw_gauntlet"
        if fixed_order is not None:
            map_name = finite_catalog.MAP_NAME_BY_KEY[args.start_map]
            engine.launch(map_name, dvars=dvars + benchmark_dvars(args.mode, map_name),
                          extra_args=bridge.launch_args(), launch_cmd="+map",
                          ready=lambda t: t.first_since(0, "BZT", "READY"), expected_dist=expected_dist)
        else:
            engine.launch("", dvars=dvars, extra_args=bridge.launch_args() if args.reflex else (), launch_cmd="",
                          ready=lambda t: frontend.parse_menu_beacons(t.text),
                          expected_dist=expected_dist, timeout_s=40)
            time.sleep(5)
        with XInput(engine.display_name) as controls:
            player = Player(engine, controls, out, args.max_decisions, args.max_seconds)
            player.mode = args.mode
            player.start_map_key = args.start_map
            player.test_everything = args.test_everything
            player.focus = args.focus
            player.fixed_order = fixed_order
            if args.opencode:
                player.ask = ask_opencode
                player.model = OPENCODE_MODEL
            if args.reflex:
                player.reflex = finite_reflex.Reflex(player)
            with ExitStack() as media:
                if args.record:
                    media.enter_context(finite_recording.record(engine.display_name, player.win, out, monitor))
                    player.start = time.monotonic()
                return 0 if player.run() else 1


if __name__ == "__main__":
    # Unwind the game and profile contexts on a supervisor stop.
    signal.signal(signal.SIGTERM, handle_stop)
    raise SystemExit(main())
