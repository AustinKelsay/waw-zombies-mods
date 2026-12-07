"""Portable route archives for the leased game client, never the host desktop."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import struct
from pathlib import Path

from waw_harness.playerbot import KEY_ACTIONS
from waw_harness.playerbot_calibration import CalibrationError, load_latest
from waw_harness.playerbot_evidence import _complete_png
from waw_harness.playerbot_shop import validate_visual_labels

SCHEMA = 1
ARTIFACT_ROOT = Path.home() / "Games/waw-zombies-dev/playerbot-recordings"
KEYS = frozenset(key for key, _ in KEY_ACTIONS.values())
BUTTONS = frozenset(range(1, 6))
LANDMARKS = ("menu", "spawn", "window", "repair_prompt", "score", "help_lettering",
             "price_prompt", "doorway", "station", "panel", "negative", "diagnostic", "station_prompt", "shop")
HUMAN_LANDMARKS = frozenset(LANDMARKS[:10])


class RecordingError(RuntimeError):
    pass


def client_point(point, client_size, view_size, origin):
    """Map a point in the game-only view to its leased X11 client rectangle."""
    x, y = point
    w, h = view_size
    if not (w > 0 and h > 0 and 0 <= x < w and 0 <= y < h):
        raise RecordingError("Input outside game view")
    cw, ch = client_size
    return origin[0] + x * cw // w, origin[1] + y * ch // h


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(path.suffix + ".new")
    staging.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")
    staging.replace(path)


def read_json(path):
    return json.loads(Path(path).read_text())


def verify_inputs(records, duration_ms=None):
    if not isinstance(records, list) or not records:
        raise RecordingError("Missing physical input stream")
    held = set()
    motion = False
    edges = 0
    last = -1
    for index, event in enumerate(records):
        t, operation, control = event["t_ms"], event["operation"], event["control"]
        if (type(t) not in (int, float) or not math.isfinite(t) or t < 0 or t < last
                or event["seq"] != index or (duration_ms is not None and t > duration_ms)):
            raise RecordingError("Discontinuous input stream or clock")
        last = t
        if operation in ("move_relative", "move_absolute"):
            if not (isinstance(control, list) and len(control) == 2
                    and all(type(n) is int for n in control)):
                raise RecordingError("Malformed motion")
            motion |= operation == "move_relative" and any(control)
            continue
        kind, _, edge = operation.partition("_")
        if not ((kind == "key" and control in KEYS) or (kind == "button" and control in BUTTONS)):
            raise RecordingError("Not a game-view control")
        pair = (kind, control)
        if edge == "down" and pair not in held:
            held.add(pair)
        elif edge == "up" and pair in held:
            held.remove(pair)
            edges += 1
        else:
            raise RecordingError("Dropped or duplicate input edge")
    if held:
        raise RecordingError("Missing physical release")
    if not motion or not edges:
        raise RecordingError("Missing relative motion or complete input edges")


def game_button(button):
    """Map SDL's X1/X2 to X11 button numbers; 4/5 are X11 wheel events."""
    return {4: 8, 5: 9}.get(button, button)


def verify_dispatch(records, dispatch_records, *, cleanup=None):
    """Match the local game owner's actual dispatches to the pre-dispatch journal."""
    expected = []
    matched_events = []
    for event in records:
        operation, control = event["operation"], event["control"]
        if "effective_control" in event:
            if not ((event.get("source") in {"agent_reference", "engine_guided"} and operation == "move_relative")
                    or (event.get("source") == "agent_reference" and operation == "key_down"
                        and control in {"w", "a", "s", "d"})):
                raise RecordingError("Unexpected filtered control")
            control = event["effective_control"]
            if control is None:
                continue
            if operation == "move_relative":
                requested = event["control"]
                if (not isinstance(control, list) or len(control) != 2 or
                        any(type(n) is not int or abs(n) > abs(r) or n*r < 0
                            for n, r in zip(control, requested))):
                    raise RecordingError("Invalid filtered relative look")
            elif control != event["control"]:
                raise RecordingError("Unexpected filtered movement key")
        if operation == "move_absolute" or (operation.startswith("button_") and event["mode"] == "absolute"):
            point = event.get("mapped_client_point")
            if not isinstance(point, list) or len(point) != 2 or not all(type(n) is int for n in point):
                raise RecordingError("Missing absolute game-client transform")
            expected.append(("move", ",".join(map(str, point))))
            matched_events.append(event)
            if operation == "move_absolute":
                continue
        if operation == "move_relative":
            expected.append((operation, ",".join(map(str, control))))
        elif operation.startswith("button_"):
            expected.append((operation, str(game_button(control))))
        else:
            expected.append((operation, control))
        matched_events.append(event)
    actual_records = [e for e in dispatch_records
                      if not (e["operation"] in ("key_down", "key_up") and e["control"] == "F11")]
    actual = [(e["operation"], e["control"]) for e in actual_records]
    if actual != expected:
        if cleanup is None or actual[:len(expected)] != expected:
            raise RecordingError("Physical journal disagrees with game's dispatch stream")
        # A failed take can release held controls in finally without a
        # corresponding viewer event. Accept only matching release edges at
        # the tail, never unjournaled movement, presses, or other gameplay.
        held = set()
        for operation, control in expected:
            kind, _, edge = operation.partition("_")
            if kind in {"key", "button"}:
                if edge == "down":
                    held.add((kind, control))
                elif edge == "up":
                    held.discard((kind, control))
        last = actual_records[len(expected)-1]["t_ms"] if expected else -1
        for record in actual_records[len(expected):]:
            kind, _, edge = record["operation"].partition("_")
            pair = (kind, record["control"])
            t = record["t_ms"]
            if (edge != "up" or pair not in held or type(t) not in (int, float)
                    or not math.isfinite(t) or t < last):
                raise RecordingError("Invalid unjournaled cleanup dispatch")
            held.remove(pair)
            last = t
            cleanup.append(record)
    confirmed = {}
    last = -1
    for index, (actual_event, expected_event) in enumerate(zip(actual_records, matched_events)):
        t = actual_event["t_ms"]
        if (type(t) not in (float, int) or not math.isfinite(t) or t < last
                or not expected_event["t_ms"]-2 <= t <= expected_event["dispatch_ms"]+2):
            raise RecordingError("Physical journal disagrees with dispatch clock")
        last = t
        confirmed[expected_event["seq"]] = t
    return confirmed


class InputJournal:
    """Event journal at the dedicated viewer boundary, before game dispatch."""

    def __init__(self, started):
        self.started = started
        self.records = []

    def observe(self, timestamp, operation, control):
        record = {"seq": len(self.records), "t_ms": round((timestamp - self.started) * 1000, 3),
                  "operation": operation, "control": control}
        self.records.append(record)
        return record

    def validate(self):
        verify_inputs(self.records)


def _safe_path(root, relative):
    path = root / relative
    if (Path(relative).is_absolute() or not path.resolve().is_relative_to(root.resolve())
            or not path.is_file()):
        raise RecordingError(f"Missing or invalid artifact: {relative}")
    return path


def _seal(directory, members):
    return {name: digest(_safe_path(directory, name)) for name in sorted(set(members))}


def manifest_digest(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def save_calibration(directory, source, settings):
    """Copy the validated measured diagnostic and its evidence into the archive."""
    source = Path(source)
    target = Path(directory) / "calibration" / source.parent.name
    target.mkdir(parents=True, exist_ok=False)
    record = read_json(source)
    for relative in [source.name, *record["evidence"]]:
        src = _safe_path(source.parent, relative)
        dst = target / relative
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    path, _ = load_latest(target.parent, settings)
    return str(path.relative_to(directory))


def seal_recording(directory, *, provenance, settings, calibration, frames, inputs,
                   duration_ms, errors, observer, audit, dispatch, pilot=None, guidance=None, combat_track=None):
    directory = Path(directory)
    save_json(directory / "inputs.json", inputs)
    save_json(directory / "frames.json", frames)
    save_json(directory / "dispatch.json", dispatch)
    files = ["inputs.json", "frames.json", "dispatch.json", observer, "observer/attempt.json"]
    files.extend(name for name in ("motion_exceptions.json", "motion.json")
                 if (directory / name).is_file())
    files.extend(frame["path"] for frame in frames)
    if calibration:
        record = read_json(directory / calibration)
        base = Path(calibration).parent
        files.extend(str(base / name) for name in record["evidence"])
        files.append(calibration)
    if guidance is not None:
        save_json(directory / "combat-private.json", combat_track)
        files.append("combat-private.json")
    if pilot is not None:
        save_json(directory / "pilot.json", pilot)
        files.append("pilot.json")
    document = {"schema_version": SCHEMA, "provenance": provenance, "settings": settings,
                "calibration": calibration, "duration_ms": duration_ms, "errors": errors,
                "observer": observer, "audit": audit, "files": _seal(directory, files)}
    if guidance is not None:
        document["guidance"] = guidance
    save_json(directory / "route.json", {**document, "digest": manifest_digest(document)})
    write_review(directory, frames)
    return document


def checked_manifest(directory, *, diagnostic=False, agent_reference=False, require_landmarks=True):
    """Fail closed on provenance, absent streams, digests and calibration drift."""
    directory = Path(directory)
    try:
        document = read_json(directory / "route.json")
        archive_digest = document.pop("digest")
        if document["schema_version"] != SCHEMA or manifest_digest(document) != archive_digest:
            raise RecordingError("Invalid route manifest digest or schema")
        if diagnostic and agent_reference:
            raise RecordingError("Select exactly one provenance mode")
        expected = "agent_reference" if agent_reference else "scripted_diagnostic" if diagnostic else "human"
        if document["provenance"] != expected:
            raise RecordingError(f"Expected {expected} provenance")
        if agent_reference != ("pilot.json" in document["files"]):
            raise RecordingError("Missing or contradictory pilot evidence")
        if document["errors"]:
            raise RecordingError("Recording marked incomplete: " + "; ".join(document["errors"]))
        if _seal(directory, document["files"]) != document["files"]:
            raise RecordingError("Artifact digest mismatch")
        settings, duration = document["settings"], document["duration_ms"]
        guided = document.get("guidance")
        if guided is not None:
            from waw_harness.playerbot_combat import AimSettings
            try:
                expected_guidance = AimSettings(guided["reaction_delay_ms"], guided["aim_error_sd_deg"],
                                                guided["seed"]).provenance(
                    document["files"][document["calibration"]],
                    controller_version=guided["combat_controller_version"],
                    probe_version=guided["combat_probe_version"])
            except (KeyError, TypeError, ValueError) as exc:
                raise RecordingError("Missing guided combat provenance") from exc
            if guided != expected_guidance or "combat-private.json" not in document["files"] or not agent_reference:
                raise RecordingError("Invalid guided combat provenance")
        calibration = _safe_path(directory, document["calibration"])
        path, calibration_record = load_latest(calibration.parent.parent, settings)
        if path != calibration or document["calibration"] not in document["files"]:
            raise RecordingError("Calibration mismatch or missing fingerprint")
        if not diagnostic and document["audit"].get("eligibility") != "eligible":
            raise RecordingError("Reference recording is unauditable")
        for name in ("inputs.json", "frames.json", "dispatch.json", document["observer"]):
            if name not in document["files"]:
                raise RecordingError("Missing sealed stream")
        records = read_json(directory / "inputs.json")
        verify_inputs(records, duration)
        if any(type(e.get("dispatch_ms")) not in (int, float)
               or not e["t_ms"] <= e["dispatch_ms"] <= duration for e in records):
            raise RecordingError("Missing confirmed game dispatch")
        verify_dispatch(records, read_json(directory / "dispatch.json"))
        guided_inputs = [e for e in records if e.get("source") == "engine_guided"]
        if guided_inputs and guided is None:
            raise RecordingError("Missing guided input provenance")
        if guided is not None:
            track = read_json(directory / "combat-private.json")
            if not isinstance(track, dict) or not isinstance(track.get("samples"), list):
                raise RecordingError("Missing private combat replay track")
            seen = []
            from waw_harness.playerbot_combat import AimSettings, replay_decisions
            replay_decisions(track["samples"], AimSettings(guided["reaction_delay_ms"], guided["aim_error_sd_deg"], guided["seed"]),
                             calibration_record["measurements"]["axes"],
                             controller_version=guided["combat_controller_version"])
            for entry in track["samples"]:
                if entry.get("reset") is True:
                    continue
                begin, end = entry.get("input_first_seq"), entry.get("input_end_seq")
                if (type(begin) is not int or type(end) is not int or not 0 <= begin <= end <= len(records)
                        or any(e.get("source") != "engine_guided" for e in records[begin:end])):
                    raise RecordingError("Combat replay track disagrees with actual input owner")
                action = entry["decision"]["action"]
                look = entry["decision"]["look"]
                if action == "look":
                    expected_edges = [("move_relative", look)]
                elif action in {"fire", "reload", "knife"}:
                    kind, control = {"fire": ("button", 1), "reload": ("key", "r"), "knife": ("key", "v")}[action]
                    expected_edges = [(kind+"_down", control), (kind+"_up", control)]
                elif action == "wait":
                    expected_edges = []
                else:
                    raise RecordingError("Unknown private combat action")
                actual = [(e["operation"], e["control"]) for e in records[begin:end]]
                dispatched = entry.get("dispatched")
                if type(dispatched) is not bool or (dispatched and (not expected_edges or actual != expected_edges)):
                    raise RecordingError("Combat decision disagrees with dispatched edges")
                if not dispatched and actual and not (action in {"knife", "reload", "fire"} and actual == expected_edges):
                    raise RecordingError("Aborted combat acquisition did not release")
                seen.extend(records[begin:end])
            if seen != guided_inputs:
                raise RecordingError("Unattributed guided input")
        if agent_reference and any(e.get("source") not in {"agent_reference", "engine_guided"} for e in records):
            raise RecordingError("Unattributed agent input")
        frames = read_json(directory / "frames.json")
        if len(frames) < 2:
            raise RecordingError("Missing client frame stream")
        previous = -1
        previous_end = 0
        for index, frame in enumerate(frames):
            t = frame["t_ms"]
            png = _safe_path(directory, frame["path"]).read_bytes()
            if (frame["index"] != index or frame["path"] not in document["files"]
                    or not previous < t <= duration
                    or not 0 <= frame["start_ms"] <= t <= frame["end_ms"] <= duration
                    or frame["start_ms"] - previous_end > 2000
                    or not _complete_png(png, frame["sha256"])
                    or list(struct.unpack_from(">II", png, 16)) != settings["client_size"]):
                raise RecordingError("Invalid client frame stream")
            previous = t
            previous_end = frame["end_ms"]
        if duration - previous_end > 2000:
            raise RecordingError("Incomplete client frame coverage")
        with (directory / document["observer"]).open() as stream:
            events = [json.loads(line) for line in stream if line.strip()]
        owners = [e["fields"] for e in events if e["kind"] == "view"]
        if owners and (len(owners) != 1 or owners[0].get("source") != expected):
            raise RecordingError("Input owner contradicts route provenance")
        allowed_sources = {expected, "engine_guided"} if guided is not None else {expected}
        if any(e.get("source", expected) not in allowed_sources for e in records):
            raise RecordingError("Mixed input sources")
        if agent_reference:
            pilot = read_json(directory / "pilot.json")
            verify_pilot(pilot, owners, records, frames, duration)
            document["pilot_model"] = pilot["model"]
            verify_agent_audit(document["audit"], events)
        if not any(e["kind"] == "raw_probe" for e in events):
            raise RecordingError("Missing independent probe stream")
        if not diagnostic:
            if not any(e["kind"] == "start" and e["fields"].get("phase") == "spawn"
                       and e["fields"].get("map") == "nazi_zombie_prototype"
                       and e["fields"].get("mode") == "enhanced" for e in events):
                raise RecordingError("Missing fresh Enhanced Nacht spawn observation")
            if not any(e["kind"] == "audit" and e["fields"].get("phase") == "end"
                       and e["fields"].get("status") == "normal" for e in events):
                raise RecordingError("Independent observer did not witness a normal integrity audit")
        if require_landmarks:
            annotations = annotations_for(directory, frames)
            kinds = {a["kind"] for a in annotations}
            if diagnostic and not {"diagnostic", "window", "score"} <= kinds:
                raise RecordingError("Missing diagnostic annotations")
            if not diagnostic and not HUMAN_LANDMARKS <= kinds:
                raise RecordingError("Missing route landmarks: " + ", ".join(sorted(HUMAN_LANDMARKS - kinds)))
            if agent_reference and (not {"negative", "station_prompt"} <= kinds or "diagnostic" in kinds
                                    or any(a.get("author") != document["pilot_model"]
                                           or a.get("source") != expected
                                           or a.get("annotator_session") != pilot["session_id"] for a in annotations)):
                raise RecordingError("Missing agent-authored route annotations")
            if not diagnostic and len({a["value"] for a in annotations if a["kind"] == "score"}) < 2:
                raise RecordingError("Label at least two distinct visible HUD score values")
            if agent_reference:
                scores = sorted((a for a in annotations if a["kind"] == "score"), key=lambda a: a["frame"])
                if max(a["value"] for a in scores) - scores[0]["value"] < 1000:
                    raise RecordingError("Visible score labels do not witness +1000")
                panels = sorted({a["frame"] for a in annotations if a["kind"] == "panel"})
                uninterrupted = 0
                for i, index in enumerate(panels):
                    if i and index == panels[i-1]+1:
                        uninterrupted += frames[index]["t_ms"]-frames[panels[i-1]]["t_ms"]
                    else:
                        uninterrupted = 0
                    if uninterrupted >= 2000:
                        break
                if uninterrupted < 2000:
                    raise RecordingError("Missing two seconds of consecutive labelled panel frames")
        return {**document, "digest": archive_digest}
    except (OSError, ValueError, KeyError, TypeError, CalibrationError, struct.error) as exc:
        raise RecordingError(f"Invalid or missing recording evidence: {exc}") from exc


def annotations_for(directory, frames):
    path = Path(directory) / "annotations.json"
    annotations = read_json(path) if path.is_file() else []
    for entry in annotations:
        i = entry["frame"]
        if (type(i) is not int or not 0 <= i < len(frames) or entry["kind"] not in LANDMARKS
                or entry["sha256"] != frames[i]["sha256"] or entry["t_ms"] != frames[i]["t_ms"]
                or not entry["text"].strip()
                or entry.get("observer_fields") != annotation_fields(entry["kind"], entry.get("view"))
                or (entry["kind"] == "score" and (type(entry.get("value")) is not int or entry["value"] < 0))):
            raise RecordingError("Invalid or stale landmark annotation")
    return annotations


def annotation_fields(kind, view=None):
    """User-selected visual facts for later replay through #223's HumanLabel."""
    if kind == "shop":
        try:
            return validate_visual_labels(view)
        except ValueError as exc:
            raise RecordingError(str(exc)) from exc
    if view is not None:
        raise RecordingError("Only shop annotations accept visible shopping labels")
    return {"menu": {"selection": "ENHANCED: NACHT"},
            "price_prompt": {"help_prompt": "1000", "panel": "none"},
            "station_prompt": {"station_prompt": "arsenal", "panel": "none"},
            "panel": {"panel": "bz_station_arsenal"}}.get(kind, {})


def annotate(directory, index, kind, text, *, value=None, view=None):
    directory = Path(directory)
    frames = read_json(directory / "frames.json")
    if not 0 <= index < len(frames) or kind not in LANDMARKS or not text.strip():
        raise RecordingError("Invalid frame, landmark kind or label")
    if kind == "score" and (type(value) is not int or value < 0):
        raise RecordingError("Score annotation needs a non-negative visible HUD value")
    if kind != "score" and value is not None:
        raise RecordingError("Only a score annotation accepts a numeric value")
    annotations = annotations_for(directory, frames)
    frame = frames[index]
    if digest(_safe_path(directory, frame["path"])) != frame["sha256"]:
        raise RecordingError("Frame changed since capture")
    manifest = read_json(directory / "route.json")
    authorship = {}
    if manifest["provenance"] == "agent_reference":
        pilot = read_json(directory / "pilot.json")
        annotator_session = os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID")
        if not annotator_session or annotator_session != pilot["session_id"]:
            raise RecordingError("Agent annotations must come from the recorded pilot session")
        authorship = {"source": "agent_reference", "author": pilot["model"],
                      "annotator_session": annotator_session}
    annotations.append({**authorship, "frame": index, "t_ms": frame["t_ms"], "sha256": frame["sha256"],
                        "kind": kind, "text": text.strip(), "value": value,
                        **({"view": view} if kind == "shop" else {}),
                        "observer_fields": annotation_fields(kind, view)})
    save_json(directory / "annotations.json", annotations)


def export(directory, destination, *, diagnostic=False, agent_reference=False):
    """Create a bounded visible-only subset with full archive identity and inputs."""
    directory, destination = Path(directory), Path(destination)
    manifest = checked_manifest(directory, diagnostic=diagnostic, agent_reference=agent_reference)
    if agent_reference:
        from waw_harness.playerbot_review import assemble_review
        from waw_harness.playerbot_grader import grade_attempt
        reviewed = assemble_review(directory, manifest)
        verdict = grade_attempt(reviewed)
        if verdict.outcome != "pass" or not verdict.eligibility.eligible:
            raise RecordingError(f"Agent reference cannot export: Grader {verdict.outcome}/{verdict.reason}")
    frames = read_json(directory / "frames.json")
    labels = annotations_for(directory, frames)
    selected = sorted({entry["frame"] for entry in labels})
    if len(selected) > 32:
        raise RecordingError("Compact fixture supports at most 32 distinct labelled frames")
    if agent_reference and not any(frames[b]["t_ms"]-frames[a]["t_ms"] > 1000
                                       for a, b in zip(selected, selected[1:])):
        raise RecordingError("Agent fixture needs distinct train and held-out sequences")
    destination.mkdir(parents=True, exist_ok=False)
    subset = []
    for index in selected:
        frame = frames[index]
        relative = f"frames/{index:06d}.png"
        target = destination / relative
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(directory / frame["path"], target)
        subset.append({**frame, "path": relative})
    shutil.copyfile(directory / "inputs.json", destination / "inputs.json")
    fixture = {
        "schema_version": SCHEMA, "source_digest": manifest["digest"],
        "source_directory": str(directory.resolve()), "provenance": manifest["provenance"],
        "settings": manifest["settings"], "calibration_sha256": manifest["files"][manifest["calibration"]],
        "annotations": labels, "frames": subset, "input_sha256": digest(destination / "inputs.json"),
    }
    if "guidance" in manifest:
        fixture["guidance"] = manifest["guidance"]
    if agent_reference:
        groups = []
        for index in selected:
            if not groups or frames[index]["t_ms"] - frames[groups[-1][-1]]["t_ms"] > 1000:
                groups.append([])
            groups[-1].append(index)
        if len(groups) < 2:
            raise RecordingError("Agent fixture needs distinct train and held-out sequences")
        sequences = [{"frames": group, "split": "held_out" if len(groups) > 1 and i == len(groups)-1 else "train"}
                     for i, group in enumerate(groups)]
        fixture.update(pilot_model=manifest["pilot_model"], sequences=sequences,
                       annotations_sha256=digest(directory / "annotations.json"),
                       graded_attempt_sha256=digest(reviewed))
    save_json(destination / "fixture.json", {**fixture, "digest": manifest_digest(fixture)})
    return destination


def write_review(directory, frames):
    # Only recorder-generated relative paths and numerical values enter the HTML.
    payload = json.dumps([{"i": f["index"], "t": f["t_ms"], "src": f["path"]} for f in frames])
    (Path(directory) / "review.html").write_text("""<!doctype html>
<meta charset="utf-8"><title>Player Bot route review</title>
<style>body{background:#181818;color:#eee;font:16px system-ui}img{display:block;max-width:100%;max-height:80vh}
input{width:65%}</style><h1>Recorded game client</h1>
<p>Seek to a frame, then use the annotate command with its frame number.</p>
<button id="prev">Previous</button><input id="seek" type="range" min="0" value="0">
<button id="next">Next</button><output id="label"></output><img id="frame" alt="Game frame">
<script>const frames = """ + payload + """;
const seek=document.getElementById('seek'), label=document.getElementById('label');
seek.max=Math.max(0,frames.length-1);
function show(){const f=frames[+seek.value];if(!f)return;
document.getElementById('frame').src=f.src;label.textContent='Frame '+f.i+' · '+(f.t/1000).toFixed(3)+' s';}
seek.oninput=show;document.getElementById('prev').onclick=()=>{seek.stepDown();show()};
document.getElementById('next').onclick=()=>{seek.stepUp();show()};show();</script>""", encoding="utf-8")


def verify_pilot(pilot, owners, records, frames, duration):
    """Check the sealed decision journal against the actual input owner and stream."""
    from waw_harness.playerbot_pilot import INTERFACE, ROUTE_BRIEF, TOKEN_SECONDS, action_plan
    model = pilot.get("model")
    identity = pilot.get("identity") or {}
    if (identity.get("model") != model or identity.get("session_id") != pilot.get("session_id")
            or identity.get("provider") != "openai"):
        raise RecordingError("Missing or contradictory actual pilot model metadata")
    if (not model or not pilot.get("session_id") or pilot.get("interface") != INTERFACE or pilot.get("route_brief") != ROUTE_BRIEF
            or len(owners) != 1 or owners[0].get("pilot_model") != model
            or owners[0].get("backend") != INTERFACE):
        raise RecordingError("Missing or contradictory pilot identity")
    pilot_records = [event for event in records if event.get("source") == "agent_reference"]
    cursor = 0
    stopped = False
    for decision in pilot["decisions"]:
        if stopped:
            raise RecordingError("Pilot decisions after stop")
        if decision["status"] == "rejected":
            continue
        if decision["status"] != "dispatched":
            raise RecordingError("Incomplete pilot dispatch")
        index = decision["frame"]
        if type(index) is not int or not 0 <= index < len(frames):
            raise RecordingError("Missing pilot frame")
        frame = frames[index]
        if (decision["sha256"] != frame["sha256"]
                or not frame["end_ms"] <= decision["requested_ms"] <= min(duration, frame["end_ms"]+TOKEN_SECONDS*1000+1000)):
            raise RecordingError("Stale pilot frame")
        if not isinstance(decision.get("action"), dict):
            raise RecordingError("Malformed pilot action journal")
        plan = action_plan(decision["action"])
        if not plan:
            if decision.get("first_seq") is not None or decision.get("last_seq") is not None:
                raise RecordingError("Zero-edge pilot action cannot dispatch input")
            if decision["action"]["kind"] == "stop":
                stopped = True
            elif decision["action"]["kind"] not in {"shop_note", "combat", "stop_combat"}:
                raise RecordingError("Unexpected zero-edge pilot action")
            continue
        if (cursor+len(plan) > len(pilot_records)
                or decision["first_seq"] != pilot_records[cursor]["seq"]
                or decision["last_seq"] != pilot_records[cursor+len(plan)-1]["seq"]):
            raise RecordingError("Missing or mixed pilot input edges")
        for offset, op, control in plan:
            if cursor >= len(pilot_records):
                raise RecordingError("Missing pilot input edges")
            event = pilot_records[cursor]
            if (event["operation"] != op or event["control"] != control
                    or event.get("source") != "agent_reference"
                    or not decision["requested_ms"]+offset-2 <= event["dispatch_ms"] <= decision["requested_ms"]+offset+400):
                raise RecordingError("Pilot decision disagrees with dispatch")
            if decision["action"]["kind"] == "click" and event.get("point") != [
                    decision["action"]["x"], decision["action"]["y"]]:
                raise RecordingError("Pilot menu point disagrees with dispatch")
            cursor += 1
    if cursor != len(pilot_records) or not stopped:
        raise RecordingError("Incomplete pilot journal or missing stop")
    phases = []
    for decision in pilot["decisions"]:
        if decision["status"] != "dispatched":
            continue
        at = decision["requested_ms"]
        if phases:
            phases[-1][1] = min(phases[-1][1], at)
        if decision["action"]["kind"] == "combat":
            phases.append([at, at + decision["action"]["ms"]])
    for event in records:
        if event.get("source") == "engine_guided":
            if event["mode"] != "relative" or not any(
                    start <= event["t_ms"] <= event["dispatch_ms"] <= end + (100 if event["operation"].endswith("_up") else 0)
                    for start, end in phases):
                raise RecordingError("Guided input escaped its bounded combat phase")


def verify_agent_audit(audit, events):
    """Do not accept a provenance label or eligibility summary as audit evidence."""
    from waw_harness.playerbot import REQUIRED_EFFECTIVE
    from waw_harness.playerbot_observer import COVERAGE
    records = audit.get("records")
    ends = [e["fields"] for e in events if e["kind"] == "audit" and e["fields"].get("phase") == "end"]
    begins = [e["fields"] for e in events if e["kind"] == "audit" and e["fields"].get("phase") == "begin"]
    if (not isinstance(records, list) or not records or len(ends) != 1 or len(begins) != 1
            or ends[0].get("records") != records or ends[0].get("status") != "normal"
            or any(not set(COVERAGE) <= set(e.get("coverage", [])) or e.get("status") != "normal"
                   for e in begins + ends)
            or any(r.get("kind") in {"rejected", "missing"} for r in records)):
        raise RecordingError("Incomplete independent agent audit")
    def witnessed(kind, predicate):
        return any(r.get("kind") == kind and predicate(r) for r in records)
    def effective(record):
        return (record.get("frontend_ready") is True and record.get("generation") is not None
                and all(str(record.get("values", {}).get(k)).strip('"') == v for k, v in REQUIRED_EFFECTIVE.items()))
    if not (witnessed("launch_executed", lambda r: bool(r.get("argv")))
            and witnessed("effective_dvars", effective)
            and witnessed("config", lambda r: bool(r.get("text")) and bool(r.get("source")))
            and witnessed("bridge_binds", lambda r: bool(r.get("text")))):
        raise RecordingError("Incomplete independent agent audit records")
