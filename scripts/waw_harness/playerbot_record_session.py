"""Connect the explicit local game view to the existing leased harness."""
from __future__ import annotations

import math
import os
from contextlib import contextmanager
from dataclasses import asdict
import threading
import time
from pathlib import Path

from waw_harness import capture, bridge, frontend, logtail, session
from waw_harness.input import XInput
from waw_harness.playerbot_calibration import CalibrationError, effective_settings, load_latest
from waw_harness.playerbot_evidence import PlayerBotEvidence
from waw_harness.playerbot_observer import NachtObserver, PixelRecognizer, ProbeSample
from waw_harness.playerbot_recorder import (InputJournal, RecordingError, client_point, digest, game_button,
                                           save_calibration, seal_recording)
from waw_harness.playerbot_view import GameView
from waw_harness.playerbot_pilot import PilotView
from waw_harness.playerbot_combat import COMBAT_EVIDENCE_EVENTS, FRESH_S, CombatPolicy, dispatch_combat, sample_game, summarize_combat
from waw_harness.playerbot_motion import MotionEnvelope, maneuver_plan, measure_motion

FRAME_INTERVAL_S = .20
MAX_INPUT_AGE_MS = 500
PROBE_INTERVAL_S = 1.0
MAP = "nazi_zombie_prototype"


def relative_ms(t, started):
    return round((t-started)*1000, 3)


class FrameStream:
    """Capture the entire dedicated game client independently of the input loop."""

    def __init__(self, ctx, directory, observer):
        self.ctx, self.directory, self.observer = ctx, directory, observer
        self.writer = observer.writer
        self.frames, self.errors = [], []
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._capture, name="playerbot-record-frames")
        self.cutoff = math.inf

    def start(self):
        self.thread.start()

    def stop_at(self, cutoff):
        self.cutoff = cutoff
        self.stop.set()

    def close(self, cutoff):
        self.stop_at(cutoff)
        self.thread.join(timeout=8)
        if self.thread.is_alive():
            raise RecordingError("Capture worker did not stop")

    def _capture(self):
        scratch = self.directory / ".recording.png"
        started = self.writer.started_mono
        try:
            # Separate game-display connection; no input is dispatched here.
            with XInput(self.ctx.display) as monitor:
                while not self.stop.is_set():
                    tick = time.monotonic()
                    if not monitor.is_focused(self.ctx.window):
                        raise RecordingError("Game client lost focus during capture")
                    frame = capture.capture_frame(self.ctx.display, scratch,
                                                  label=f"reference_{len(self.frames):06d}",
                                                  region=self.ctx.client_region(), timeout_s=3, fast_png=True)
                    if frame.t_mono_end > self.cutoff:
                        break
                    if not monitor.is_focused(self.ctx.window):
                        raise RecordingError("Game client lost focus during capture")
                    png = scratch.read_bytes()
                    path = self.observer.reference_frame(frame, png, focused=True)
                    if path is None:
                        raise RecordingError("Game frame archive failed")
                    self.frames.append({"index": len(self.frames), "path": f"observer/{path}",
                                        "t_ms": relative_ms(frame.t_mono, started),
                                        "start_ms": relative_ms(frame.t_mono_start, started),
                                        "end_ms": relative_ms(frame.t_mono_end, started),
                                        "sha256": frame.sha256})
                    self.stop.wait(max(0, FRAME_INTERVAL_S-(time.monotonic()-tick)))
        except Exception as exc:
            self.errors.append(str(exc))
            self.stop.set()
        finally:
            scratch.unlink(missing_ok=True)


def consume_menu_evidence(ctx, view):
    ctx.tail.poll()
    view.menu_input_cursor = ctx.tail.cursor()
    view.menu_input_generation = ctx.tail.generation


def confirm_menu(ctx, view, reference):
    """Require an unchanged rendered menu and a new frontend opening witness.

    A pilot click is a visual menu confirmation bound to its one-use frame.
    Re-read the actual client at the edge, not the asynchronous frame stream.
    Unknown/changed pixels (including hover or animation) fail closed; the
    frontend also supports arrows/Return without a firearm button.
    """
    started = time.monotonic()
    if (reference is None or (reference.width, reference.height) != ctx.window.client_size
            or reference.channels not in (3, 4)):
        raise RecordingError("Menu click lacks a rendered menu image")
    # The Xlib client view is BGRx, while the archived PNG is RGB(A).
    pixels = ctx.input.client_pixels(ctx.window)
    rgb = b"".join(reference.rows)
    if (pixels[2::4], pixels[1::4], pixels[0::4]) != tuple(
            rgb[channel::reference.channels] for channel in range(3)):
        raise RecordingError("Rendered menu changed before click; use arrows/Return")
    ctx.tail.poll()
    menus = frontend.parse_menu_beacons(ctx.tail.text)
    if (view.menu_frame_path() is None or not menus or ctx.tail.epoch
            or view.menu_input_generation not in (None, ctx.tail.generation)
            or menus[-1].offset < view.menu_input_cursor
            or logtail.MAP_LOAD_RE.search(ctx.tail.text[menus[-1].offset:])
            or not ctx.session.owns_prefix or not ctx.input.is_focused(ctx.window)
            or not 0 <= time.monotonic()-started <= MAX_INPUT_AGE_MS/1000):
        raise RecordingError("Menu click lacks fresh focused rendered menu confirmation; use arrows/Return")


def dispatch(ctx, view, event):
    """One input owner. Never target any window except ctx's leased game."""
    operation, control = event.operation, event.control
    if operation == "move_absolute":
        point = client_point(control, ctx.window.client_size, view.size, ctx.window.client_origin)
        ctx.input.move(*point)
        return list(point)
    elif operation == "move_relative":
        ctx.input.move_relative(*control)
    elif operation in {"key_down", "key_up"}:
        if isinstance(view, PilotView) and not view.relative:
            consume_menu_evidence(ctx, view)
        getattr(ctx.input, operation)(control)
    elif operation in {"button_down", "button_up"}:
        if view.relative and control == 1:
            raise RecordingError("Reference route uses menu clicks and ordinary melee/Use, not firearm inputs")
        point = None
        if not view.relative:
            point = client_point(event.point, ctx.window.client_size, view.size, ctx.window.client_origin)
            if isinstance(view, PilotView) and operation == "button_down":
                try:
                    path = view.menu_frame_path()
                    reference = capture.read_png(path) if path is not None else None
                    confirm_menu(ctx, view, reference)
                    ctx.input.move(*point)
                    confirm_menu(ctx, view, reference)
                    # The actual press consumes this proof before any other
                    # edge can use it, even if the next render/log is delayed.
                    view.menu_input_cursor = ctx.tail.cursor()
                    view.menu_input_generation = ctx.tail.generation
                except Exception:
                    ctx.input.release_all()
                    raise
            else:
                ctx.input.move(*point)
                if isinstance(view, PilotView):
                    consume_menu_evidence(ctx, view)
        # SDL X1/X2 are X11 buttons 8/9, not scroll-wheel buttons 4/5.
        getattr(ctx.input, operation)(game_button(control))
        return list(point) if point is not None else None
    else:
        raise RecordingError(f"Unsupported viewer event: {operation}")



class CombatJournalOwner:
    """Attribute the local controller's requested and confirmed edges separately."""

    def __init__(self, ctx, journal, physical, observer, started):
        self.ctx, self.journal, self.physical, self.observer, self.started = ctx, journal, physical, observer, started

    @property
    def motion(self):
        return self.ctx.input.motion

    def send(self, operation, control):
        now = time.monotonic()
        record = self.journal.observe(now, operation, control)
        record.update(mode="relative", queue_age_ms=0, source="engine_guided")
        if operation == "move_relative":
            before_dispatch = len(self.ctx.input.log)
            self.ctx.input.move_relative(*control)
            if self.ctx.input.motion is not None:
                actual = self.ctx.input.log[before_dispatch:]
                record["effective_control"] = (list(map(int, actual[-1][2].split(",")))
                                               if actual else None)
        else:
            getattr(self.ctx.input, operation)(control)
        record["dispatch_ms"] = relative_ms(time.monotonic(), self.started)
        effective = record.get("effective_control", control)
        if effective is not None:
            self.physical.append((now, operation, effective))
        self.observer.input_log(self.physical, dispatch_ok=True)
        return effective

    def move_relative(self, dx, dy):
        return self.send("move_relative", [dx, dy]) or (0, 0)

    def key_down(self, control):
        self.send("key_down", control)

    def key_up(self, control):
        self.send("key_up", control)

    def button_down(self, control):
        self.send("button_down", control)

    def button_up(self, control):
        self.send("button_up", control)

def probe_world(ctx, observer):
    started = time.monotonic()
    reply = ctx.bridge.send("probe world", timeout_s=.30, max_presses=1,
                            press_key=lambda key: ctx.input.press(key, .04),
                            on_poll=lambda: observer.logs(time.monotonic(), ctx.tail, reference=True))
    ended = time.monotonic()
    probes = [p for p in reply.probes if p.fields.get("kind") == "world"]
    if not reply.ok or len(probes) != 1:
        raise RecordingError("Missing independent world observation")
    sample = ProbeSample(started, ended, probes[0].fields, probes[0].raw)
    fields = sample.fields
    if not all("solo_" + key in fields for key in ("origin", "yaw", "score", "alive", "player")):
        raise RecordingError("World probe lacks atomic Solo observation")
    player_fields = {key: fields["solo_" + key] for key in ("origin", "yaw", "score", "alive", "player")}
    player = ProbeSample(started, ended, {**player_fields, "kind": "players", "index": "0"}, sample.raw)
    observer.snapshot(sample, player)
    return dict(fields)


@contextmanager
def recording_view(ctx, *, scripted):
    if not scripted:
        with GameView(ctx.window.client_size) as view:
            yield view
        return
    # The diagnostic uses the same game view/event queue on a second isolated
    # X server so an unattended run never steals desktop focus or receives
    # someone else's keys. The game remains on its original leased display.
    with session.VirtualDisplay(session.WINDOWED_GEOMETRY) as display:
        saved = {key: os.environ.get(key) for key in ("DISPLAY", "SDL_VIDEODRIVER")}
        try:
            os.environ.update(DISPLAY=display.name, SDL_VIDEODRIVER="x11")
            with GameView(ctx.window.client_size, scripted=True) as view:
                yield view
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def run_recording(ctx, directory: Path, calibration_root: Path, *, audit=None,
                  scripted_plan=(), max_seconds=1800, pilot_model=None, aim_settings=None,
                  expected_calibration_digest=None):
    """Record until F10, close, time limit or fault; return complete archive and probes.

    The scripted plan is accepted only from the explicit diagnostic, not CLI
    arguments. It enters through the same SDL window event queue as the human.
    """
    scripted = bool(scripted_plan)
    if aim_settings is not None and not pilot_model:
        raise RecordingError("Guided combat is private to agent reference recordings")
    if scripted and pilot_model:
        raise RecordingError("Cannot mix scripted and agent input")
    provenance = "agent_reference" if pilot_model else "scripted_diagnostic" if scripted else "human"
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    errors, probes, physical = [], [], []
    started = time.monotonic()
    journal = InputJournal(started)
    writer = PlayerBotEvidence(directory / "observer", attempt_id=directory.name, started_mono=started,
                               build_id=None, build_digest=None, settings=None, route_version="1",
                               controller_version="reference-socket-v1" if pilot_model else "local-view-v1", calibration_id=None)
    observer = NachtObserver(writer, PixelRecognizer())
    frame_stream = FrameStream(ctx, directory, observer)
    calibration = None
    combat = None
    combat_track = []
    combat_was_active = False
    guidance = aim_settings.provenance(expected_calibration_digest) if aim_settings else None
    if guidance is not None:
        writer.metadata["guidance"] = guidance
    motion_started = None
    settings = None
    capture_started = False
    ctx.refocus()
    ctx.tail.poll()
    audit_generation = ctx.tail.generation
    combat_cursor = ctx.tail.cursor()
    dispatch_index = len(ctx.input.log)
    cutoff = started
    bridge_fault = None
    pilot = PilotView(directory, frame_stream, pilot_model, ctx.window.client_size, guided=aim_settings is not None) if pilot_model else None
    try:
        with (pilot if pilot else recording_view(ctx, scripted=scripted)) as view:
            if not pilot:
                print(f"Game view on {'isolated diagnostic display' if scripted else 'local desktop'} ({view.backend}); F8 toggles menu/look, F10 stops.",
                      flush=True)
            # No input recording until the operator's game-only window has focus.
            deadline = time.monotonic()+30
            if scripted:
                view.show(ctx.input.client_pixels(ctx.window))
                time.sleep(.3)
                view.request_script_focus()
            while not view.focused:
                if time.monotonic() >= deadline:
                    raise RecordingError("Local game view never received focus")
                view.show(ctx.input.client_pixels(ctx.window))
                if any(e.operation == "stop" for e in view.poll()):
                    raise RecordingError("Game view closed before recording began")
                time.sleep(.03)
            # Remove startup/window-placement input events before the active interval.
            list(view.poll())
            started = time.monotonic()
            if pilot:
                pilot.started = started
            writer.started_mono = started
            journal.started = started
            if scripted:
                writer.record_event(started, "start", {"phase": "diagnostic_map", "fresh": True},
                                    "leased-game-view:start")
            else:
                observer.begin(started, "leased-game-view:start")
            observer.logs(started, ctx.tail, reference=not scripted, diagnostic_map=scripted)
            writer.record_event(started, "view", {"backend": view.backend, "size": list(view.size),
                                                  "client_size": list(ctx.window.client_size),
                                                  "client_origin": list(ctx.window.client_origin),
                                                  "source": provenance,
                                                  **({"pilot_model": pilot_model} if pilot else {})},
                                "reference-socket-v1" if pilot else "SDL2:window")
            frame_stream.start()
            capture_started = True
            next_probe = started
            probe_pause_until = started
            next_log = started
            next_combat = started
            calibration_deadline = None
            next_render = started
            script_index = 0
            stopped = False
            while not stopped:
                now = time.monotonic()
                if now-started >= max_seconds:
                    raise RecordingError("Recording time limit reached before explicit stop")
                if not ctx.session.alive():
                    raise RecordingError("Game exited during active recording")
                if frame_stream.errors:
                    raise RecordingError(frame_stream.errors[0])
                last_frame_ms = frame_stream.frames[-1]["end_ms"] if frame_stream.frames else 0
                capture_timeout = 500 if pilot and pilot.spawned else 2000
                if relative_ms(now, started) - last_frame_ms > capture_timeout:
                    raise RecordingError("Game capture stalled; releasing controls")
                if not view.focused or not ctx.input.is_focused(ctx.window):
                    raise RecordingError("Game view or leased client lost focus")
                if scripted and script_index < len(scripted_plan):
                    due, operation, control = scripted_plan[script_index]
                    if now-started >= due:
                        view.push(operation, control)
                        script_index += 1
                for event in view.poll():
                    if event.operation == "stop":
                        stopped = True
                        break
                    if event.operation == "focus_lost":
                        raise RecordingError("Local game view lost focus")
                    if not view.focused:
                        raise RecordingError("Input arrived after focus loss")
                    if event.operation == "toggle":
                        if ctx.input.held or ctx.input.held_buttons:
                            raise RecordingError("Release gameplay controls before changing mouse mode")
                        view.set_relative(not view.relative)
                        writer.record_event(time.monotonic(), "view_mode",
                                            {"relative": view.relative}, "SDL2:F8")
                        continue
                    if event.queue_age_ms > MAX_INPUT_AGE_MS:
                        raise RecordingError("Stale or dropped viewer input")
                    received = time.monotonic()
                    timestamp = max(started, received-event.queue_age_ms/1000)
                    if journal.records:
                        last = started+journal.records[-1]["t_ms"]/1000
                        if timestamp < last-.005:
                            raise RecordingError("Viewer event clock moved backwards")
                        timestamp = max(timestamp, last)
                    record = journal.observe(timestamp, event.operation, event.control)
                    record["mode"] = "relative" if view.relative else "absolute"
                    record["queue_age_ms"] = event.queue_age_ms
                    if event.point is not None:
                        record["point"] = list(event.point)
                    if observer.spawned and event.operation.startswith("button_") and event.control == 1:
                        raise RecordingError("No firearm button during the reference match")
                    before_dispatch = len(ctx.input.log)
                    mapped = dispatch(ctx, view, event)
                    if pilot and ctx.input.motion is not None and (
                            event.operation == "move_relative" or
                            event.operation == "key_down" and event.control in {"w", "a", "s", "d"}):
                        actual = ctx.input.log[before_dispatch:]
                        if not actual:
                            record["effective_control"] = None
                        elif event.operation == "move_relative":
                            record["effective_control"] = list(map(int, actual[-1][2].split(",")))
                        else:
                            record["effective_control"] = actual[-1][2]
                    if mapped is not None:
                        record["mapped_client_point"] = mapped
                        record["view_size"] = list(view.size)
                    record["dispatch_ms"] = relative_ms(time.monotonic(), started)
                    record["source"] = provenance
                    if pilot:
                        pilot.confirm(record["seq"])
                    if event.operation.startswith("key_") and event.control in {"f", "Escape", "Return"}:
                        probe_pause_until = time.monotonic()+(0 if pilot and event.control == "f" else .6)
                    effective = record.get("effective_control", event.control)
                    if effective is not None:
                        physical.append((timestamp, event.operation, effective))
                    observer.input_log(physical, dispatch_ok=True)
                if stopped:
                    observer.logs(time.monotonic(), ctx.tail, reference=not scripted)
                    break
                view.check_held(ctx.input.held, ctx.input.held_buttons)
                if now >= next_log:
                    observer.logs(time.monotonic(), ctx.tail, reference=not scripted)
                    if observer.spawned and calibration is None:
                        if pilot and calibration_deadline is None:
                            calibration_deadline = time.monotonic()+3
                            # Spawn score must be sampled before the delayed
                            # stock-to-Enhanced FOV transition settles.
                            if not observer.menu_pending:
                                probes.append(probe_world(ctx, observer))
                                next_probe = time.monotonic()+.05
                        settings = effective_settings(ctx)
                        try:
                            path, measured = load_latest(calibration_root, settings)
                        except CalibrationError:
                            if not pilot or time.monotonic() >= calibration_deadline:
                                raise
                            path = None
                        if path is not None:
                            calibration = save_calibration(directory, path, settings)
                            if aim_settings:
                                combat, matched = CombatPolicy.calibrated(aim_settings, calibration_root, settings)
                                if matched["calibration_digest"] != expected_calibration_digest:
                                    raise RecordingError("In-game calibration differs from launch selection")
                                guidance = matched
                                writer.metadata["guidance"] = guidance
                            if pilot:
                                ctx.input.motion = MotionEnvelope.from_calibration(measured)
                                motion_started = time.monotonic()
                                pilot.spawned = True
                                pilot.relative = True
                            print("Measured game calibration matched." if pilot else
                                  "Measured game calibration matched; F8 for LOOK when the HUD appears.", flush=True)
                            writer.metadata.update(build_id=settings["build_id"], build_digest=settings["build_id"], settings=settings,
                                                   calibration_id=digest(directory / calibration))
                    next_log = now + .1
                if (now >= max(next_probe, probe_pause_until) and observer.spawned and calibration and view.relative
                        and not observer.menu_pending and not ctx.input.held_buttons
                        and (pilot.begin_probe(now) if pilot else not ctx.input.held)):
                    try:
                        world = probe_world(ctx, observer)
                    finally:
                        if pilot:
                            pilot.end_probe()
                    probes.append(world)
                    if world["solo_alive"] != "1":
                        raise RecordingError("Independent observer witnessed the end of the live player")
                    # Dense samples during forward movement and near Use;
                    # do not flood the idle game with observation traffic.
                    interval = .05 if {"w", "f"} & set(ctx.input.held) else .25
                    next_probe = time.monotonic()+(interval if pilot else PROBE_INTERVAL_S)
                if combat is not None:
                    def phase_allowed(current):
                        return (pilot.combat_active(current) and observer.spawned
                                and not observer.menu_pending and pilot.relative
                                and ctx.session.owns_prefix and ctx.input.is_focused(ctx.window)
                                and bool(frame_stream.frames)
                                and 0 <= relative_ms(current, started)-frame_stream.frames[-1]["end_ms"] <= FRESH_S*1000)

                    def allowed():
                        return (phase_allowed(time.monotonic())
                                and not ctx.input.held and not ctx.input.held_buttons)
                    # The sole recorder input owner serializes every observation
                    # with pilot and observer traffic. No combat acquisitions
                    # survive a request, phase boundary or subsequent poll.
                    if not allowed():
                        if combat_was_active:
                            combat_track.append({"reset": True, "t_ms": relative_ms(time.monotonic(), started)})
                        combat_was_active = False
                        combat.reset()
                    elif now >= next_combat:
                        combat_was_active = True
                        sample = sample_game(ctx)
                        enabled = allowed()
                        decision_at = time.monotonic()
                        decision = combat.decide(sample, now=decision_at, enabled=enabled)
                        entry = {"sample": asdict(sample) if sample else None,
                                 "decision": asdict(decision), "t_ms": relative_ms(decision_at, started),
                                 "decision_at": decision_at, "enabled": enabled,
                                 "owner": "engine_guided", "input_first_seq": len(journal.records)}
                        combat_track.append(entry)
                        owner = CombatJournalOwner(ctx, journal, physical, observer, started)
                        # Once the bounded attack key is down, the same gate
                        # must not mistake that one acquisition for route input.
                        def combat_gate():
                            current = time.monotonic()
                            return (phase_allowed(current) and sample is not None
                                    and sample.ended <= current <= sample.started + FRESH_S)
                        first_edge = len(ctx.input.log)
                        motion_first = len(ctx.input.motion.events)
                        try:
                            entry["dispatched"] = dispatch_combat(owner, decision, allowed=combat_gate, pace_look=True)
                        finally:
                            entry["input"] = ctx.input.log[first_edge:]
                            entry["motion_events"] = ctx.input.motion.events[motion_first:]
                            entry["input_end_seq"] = len(journal.records)
                        next_combat = time.monotonic()+.02
                if not pilot and now >= next_render:
                    view.show(ctx.input.client_pixels(ctx.window))
                    next_render = now + 1/15
                time.sleep(.004)
            cutoff = time.monotonic()
    except (Exception, KeyboardInterrupt) as exc:
        cutoff = time.monotonic()
        errors.append(f"{type(exc).__name__}: {exc}")
        if isinstance(exc, bridge.BridgeError):
            bridge_fault = (cutoff, str(exc))
    finally:
        if capture_started:
            frame_stream.stop_at(cutoff)
        if ctx.input.held or ctx.input.held_buttons:
            errors.append("Recording ended with held gameplay controls")
        # Revoke held controls immediately; never delay a release on capture
        # subprocess teardown, calibration I/O or audit publication.
        try:
            ctx.input.release_all()
        except Exception as exc:
            errors.append(f"Input cleanup: {exc}")
        if bridge_fault is not None:
            # Keep the causal ACK failure at observation time, separately
            # from rig:end after cleanup. Release controls before journal I/O.
            writer.record_event(bridge_fault[0], "rig", {"state": "failed",
                                "reason": "bridge_failure", "message": bridge_fault[1]},
                                "recorder:bridge")
        if errors:
            cutoff = time.monotonic()
        if capture_started:
            try:
                frame_stream.close(cutoff)
            except Exception as exc:
                errors.append(f"Capture cleanup: {exc}")
        errors.extend(frame_stream.errors)
        if calibration is not None:
            try:
                if effective_settings(ctx) != settings:
                    errors.append("Effective game settings changed during recording")
            except Exception as exc:
                errors.append(str(exc))
        else:
            errors.append("No matching measured calibration for fresh match")
        try:
            journal.validate()
        except RecordingError as exc:
            errors.append(str(exc))
        if len(frame_stream.frames) < 2:
            errors.append("Incomplete game frame stream")
        if not probes:
            errors.append("Missing independent world probes")
        if audit is not None:
            # Audit the actual config after engine writes it on shutdown.
            ctx.session.stop_game()
            try:
                audit.config(ctx.session.appdata, ctx.session.appdata / "main" / bridge.BINDS_CFG_NAME, final=True)
            except Exception as exc:
                errors.append(str(exc))
            ctx.tail.poll()
            audit.effective(ctx.tail, frontend_ready=True, generation=audit_generation)
            integrity = audit.report()
            if integrity["eligibility"] != "eligible":
                errors.append("Reference recording integrity is " + integrity["eligibility"])
        else:
            integrity = {"eligibility": "scripted_diagnostic", "records": []}
        if guidance is not None:
            ctx.tail.poll()
            observations = [e for e in ctx.tail.events_since(combat_cursor, family="BZT")
                            if e.event_type in COMBAT_EVIDENCE_EVENTS]
            events = [dict(e.fields, event_type=e.event_type, source_offset=e.offset, epoch=e.epoch)
                      for e in observations]
            report = summarize_combat(combat_track, events, console_text=ctx.tail.text)
            writer.metadata["combat_report"] = report
            combat_track = {"samples": combat_track, "events": events, "report": report}
        if ctx.input.motion is not None:
            # Human and legacy diagnostic recordings remain unfiltered.
            from waw_harness.playerbot_recorder import save_json
            save_json(directory / "motion_exceptions.json", [
                {"t_ms": relative_ms(t, started), "kind": kind, "detail": detail}
                for t, kind, detail in ctx.input.motion.events])
            if motion_started is not None and cutoff > motion_started:
                metrics = measure_motion(ctx.input.log, ctx.input.motion.scales,
                                         start=motion_started, end=cutoff, expect_look=False)
                segments = []
                for decision in pilot.decisions:
                    if decision["status"] != "dispatched" or decision["action"].get("kind") != "maneuver":
                        continue
                    name = decision["action"]["name"]
                    expected = sum(op == "move_relative" for _, op, _ in maneuver_plan(name))
                    first = journal.records[decision["first_seq"]]
                    last = journal.records[decision["last_seq"]]
                    begin = started + first["t_ms"] / 1000
                    finish = started + (last["dispatch_ms"] + .001) / 1000
                    segment = measure_motion(ctx.input.log, ctx.input.motion.scales,
                                             start=begin, end=finish, expect_look=bool(expected),
                                             expected_look_samples=expected)
                    segments.append({"name": name, **segment})
                metrics["maneuvers"] = segments
                metrics["passed"] = metrics["passed"] and all(s["passed"] for s in segments)
                if not metrics["passed"]:
                    errors.append("Player Bot motion limits or supported maneuver continuity not met")
                metrics["exceptions"] = ctx.input.motion.events
                metrics["calibration_digest"] = digest(directory / calibration)
                save_json(directory / "motion.json", metrics)
            ctx.input.motion = None
        observer.finish(cutoff, integrity, complete=not errors)
        writer.finalize(status="FAIL" if errors else "PASS", errors=errors, blocked_reason="",
                        ended_mono=cutoff)
        dispatch_records = [{"t_ms": relative_ms(t, started), "operation": op, "control": val}
                            for t, op, val in ctx.input.log[dispatch_index:] if started <= t <= cutoff]
        document = seal_recording(directory, provenance=provenance,
                                  settings=settings, calibration=calibration, frames=frame_stream.frames,
                                  inputs=journal.records, duration_ms=relative_ms(cutoff, started),
                                  errors=errors, observer="observer/events.jsonl", audit=integrity,
                                  dispatch=dispatch_records, pilot=pilot.metadata() if pilot else None,
                                  guidance=guidance, combat_track=combat_track if guidance is not None else None)
    return document, probes
