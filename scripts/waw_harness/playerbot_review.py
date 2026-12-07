"""Replay the sealed raw reference through the independent observer after visual review."""
from __future__ import annotations

import json
from pathlib import Path

from waw_harness.playerbot_grader import NORMAL_SETTINGS
from waw_harness.playerbot_observer import NachtObserver, PixelRecognizer, ProbeSample
from waw_harness.playerbot_recorder import (SCHEMA, RecordingError, annotations_for, digest,
                                           manifest_digest, read_json, save_json, verify_dispatch,
                                           _safe_path, _seal)


class ReplayWriter:
    """Reproduce observer events on the original host monotonic timeline."""

    started_mono = 0

    def __init__(self):
        self.events = []

    def record_event(self, timestamp, kind, fields, source):
        self.events.append({"t_ms": round(timestamp*1000, 6), "kind": kind, "fields": fields,
                            "source": source})


def review_failed_recording(directory, destination):
    """Replay a sealed failed take without validating it as a reference or editing it."""
    directory, destination = Path(directory).resolve(), Path(destination).resolve()
    if destination.is_relative_to(directory):
        raise RecordingError("Failed review destination must be outside the raw recording")
    manifest = read_json(directory / "route.json")
    body = {k: v for k, v in manifest.items() if k != "digest"}
    if (manifest["schema_version"] != SCHEMA or manifest_digest(body) != manifest["digest"]
            or not manifest["errors"] or _seal(directory, manifest["files"]) != manifest["files"]):
        raise RecordingError("Expected a sealed incomplete recording with intact artifacts")
    required = {"inputs.json", "frames.json", "dispatch.json", "observer/attempt.json", manifest["observer"]}
    required.update(frame["path"] for frame in read_json(directory / "frames.json"))
    if manifest["provenance"] == "agent_reference":
        required.add("pilot.json")
    if not required <= manifest["files"].keys():
        raise RecordingError("Missing sealed replay evidence")
    manifest["pilot_model"] = (read_json(directory / "pilot.json")["model"]
                               if manifest["provenance"] == "agent_reference" else None)
    return assemble_review(directory, manifest, destination=destination)


def assemble_review(directory, manifest, *, destination=None):
    """Materialize a separate attempt; unknown visual fields stay unknown."""
    directory = Path(directory)
    raw = [json.loads(line) for line in (directory / manifest["observer"]).read_text().splitlines()]
    frames = read_json(directory / "frames.json")
    annotations = annotations_for(directory, frames)
    inputs = read_json(directory / "inputs.json")
    cleanup = []
    confirmed = verify_dispatch(inputs, read_json(directory / "dispatch.json"),
                                cleanup=cleanup if manifest.get("errors") else None)
    metadata = read_json(directory / "observer/attempt.json")
    writer = ReplayWriter()
    observer = NachtObserver(writer, PixelRecognizer())
    labels = {}
    for label in annotations:
        fields = labels.setdefault(label["frame"], {})
        visual = dict(label["observer_fields"])
        if label["kind"] == "score":
            visual["visible_score"] = label["value"]
        for key, value in visual.items():
            if key in fields and fields[key] != value:
                raise RecordingError("Contradictory visual labels")
            fields[key] = value
    by_path = {f["path"].removeprefix("observer/"): f for f in frames}
    # The original metadata records absolute monotonic time rounded to 0.1ms;
    # reconstruct the origin from a frame bracket, not from wall clock.
    first = next((e for e in raw if e["kind"] == "frame"), None)
    if first is not None:
        origin = first["fields"]["capture"]["t_mono"] - first["t_ms"]/1000
    else:
        # Failed recordings may lose every capture. A probe bracket supplies
        # the same clock anchor; with neither, log timing remains uncertain.
        first_probe = next((e for e in raw if e["kind"] == "raw_probe"), None)
        origin = (max(p["ended"] for p in first_probe["fields"]["samples"])
                  - first_probe["t_ms"]/1000 if first_probe else 0)
    timeline = []
    for event in raw:
        t = event["t_ms"]/1000
        kind = event["kind"]
        if kind == "frame":
            frame = by_path.get(event["source"])
            if frame is None:
                raise RecordingError("Observer frame missing in sealed capture stream")
            timeline.append((frame["end_ms"]/1000, "frame", event, frame))
        elif kind in {"start", "audit", "rig", "script_error", "raw_probe", "raw_log"}:
            timeline.append((t, kind, event, None))
    for entry in inputs:
        if entry["seq"] in confirmed:
            timeline.append((confirmed[entry["seq"]]/1000, "dispatch",
                             {**entry, "control": entry.get("effective_control", entry["control"])}, None))
    for entry in cleanup:
        timeline.append((entry["t_ms"]/1000, "cleanup", entry, None))
    timeline.sort(key=lambda row: row[0])
    dispatched = []
    for t, kind, event, frame in timeline:
        if kind == "frame":
            fields = dict(event["fields"])
            approved = labels.get(frame["index"], {})
            fields.update(approved)
            if observer.station_event_at is not None and frame["start_ms"]/1000 < observer.station_event_at <= frame["end_ms"]/1000:
                fields["panel"] = None
            if approved:
                fields["agent_label"] = {"model": manifest["pilot_model"], "sha256": frame["sha256"],
                                         "frame": frame["index"], "t_ms": frame["t_ms"]}
            source = frame["path"]
            writer.record_event(event["t_ms"]/1000, kind, fields, source)
            observer.last_frame = (frame["t_ms"]/1000, fields, frame["start_ms"]/1000, frame["end_ms"]/1000)
            if not observer.death_seen:
                cap = event["fields"]["capture"]
                # Labels never constitute the death witness. The exact sealed
                # image must independently match the rendered terminal title.
                if (cap.get("sha256") == frame["sha256"]
                        and cap.get("image_missing_reason") is None
                        and abs(event["t_ms"] - frame["t_ms"]) <= .001
                        and manifest["files"].get(source) == frame["sha256"]):
                    observer.terminal_frame(frame["start_ms"]/1000, t, frame["sha256"],
                        lambda source=source: _safe_path(directory, source).read_bytes(), source,
                        healthy=event["fields"].get("healthy"))
        elif kind == "start":
            fields = event["fields"]
            if fields.get("phase") == "spawn" and fields.get("fresh") is True:
                observer.spawn(t, fields.get("map"), fields.get("mode"), event["source"])
            else:
                writer.events.append(event)
        elif kind == "dispatch":
            # input_log translates the actual confirmed journal, not the objectives.
            dispatched.append((t, event["operation"], event["control"]))
            observer.input_log(dispatched, dispatch_ok=True)
        elif kind == "cleanup":
            writer.record_event(t, "cleanup", dict(event), "dispatch.json:cleanup")
        elif kind == "raw_probe":
            samples = event["fields"]["samples"]
            world = ProbeSample.from_line(samples[0]["started"]-origin, samples[0]["ended"]-origin, samples[0]["raw"])
            if all("solo_"+key in world.fields for key in ("origin", "yaw", "score", "alive", "player")):
                player = ProbeSample(world.started, world.ended,
                                     {**{key: world.fields["solo_"+key] for key in ("origin", "yaw", "score", "alive", "player")},
                                      "kind": "players", "index": "0"}, world.raw)
            else:
                player = ProbeSample.from_line(samples[1]["started"]-origin, samples[1]["ended"]-origin, samples[1]["raw"])
            # Anchor the sample's observed endpoint on the original event clock.
            # The raw monotonic bracket is kept in the sealed source.
            observer.snapshot(world, player)
        elif kind == "raw_log":
            previous_witness = observer.end_game
            observer.log_line(t, event["fields"]["line"], source=event["source"],
                              observed_since=event["fields"]["observed_since"]-origin)
            if observer.end_game is not None and observer.end_game is not previous_witness:
                observer.check_recent_terminal()
        elif kind in {"audit", "rig", "script_error"}:
            # A raw script fault may also have been reconstructed from its
            # console line; preserve standalone faults without doubling them.
            if kind != "script_error" or event not in writer.events:
                writer.events.append(event)
    # The sealed pilot's opportunity/skip/decline notes are useful provenance,
    # never a source of proof for an actual debit or grant.
    if manifest.get("provenance") == "agent_reference" and (directory / "pilot.json").is_file():
        pilot = read_json(directory / "pilot.json")
        for index, decision in enumerate(pilot["decisions"]):
            if decision.get("status") == "dispatched" and decision["action"].get("kind") == "shop_note":
                writer.record_event(decision["requested_ms"]/1000, "shop_note",
                                    {"reason": decision["action"]["reason"], "view": decision["action"]["view"],
                                     "frame": decision["frame"], "sha256": decision["sha256"]},
                                    f"pilot.json:decision:{index}")
    # The independent observer's audit must have witnessed a normal attempt;
    # do not infer normal settings from the written goal or labels.
    normal = any(e["kind"] == "audit" and e["fields"].get("phase") == "end"
                 and e["fields"].get("status") == "normal"
                 and e["fields"].get("records") == manifest["audit"].get("records")
                 and e["fields"].get("records") for e in raw)
    settings = dict(metadata["settings"])
    if normal:
        settings.update(NORMAL_SETTINGS)
    reviewed = Path(destination) if destination is not None else directory / "graded"
    reviewed.mkdir(exist_ok=True)
    with (reviewed / "events.jsonl").open("w") as stream:
        for event in sorted(writer.events, key=lambda e: e["t_ms"]):
            stream.write(json.dumps(event, sort_keys=True, allow_nan=False)+"\n")
    path = reviewed / "attempt.json"
    save_json(path, {**metadata, "settings": settings, "events": "events.jsonl",
                     "clip": None, "clip_missing_reason": "See sealed observer capture",
                     "provenance": manifest["provenance"], "pilot_model": manifest["pilot_model"],
                     "source_digest": manifest["digest"],
                     "annotations_sha256": (digest(directory / "annotations.json")
                                            if (directory / "annotations.json").is_file() else None),
                     "events_sha256": digest(reviewed / "events.jsonl")})
    return path
