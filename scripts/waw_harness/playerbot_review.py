"""Replay the sealed raw reference through the independent observer after visual review."""
from __future__ import annotations

import json
from pathlib import Path

from waw_harness.playerbot_grader import NORMAL_SETTINGS
from waw_harness.playerbot_observer import NachtObserver, PixelRecognizer, ProbeSample
from waw_harness.playerbot_recorder import RecordingError, annotations_for, digest, read_json, save_json, verify_dispatch


class ReplayWriter:
    """Reproduce observer events on the original host monotonic timeline."""

    started_mono = 0

    def __init__(self):
        self.events = []

    def record_event(self, timestamp, kind, fields, source):
        self.events.append({"t_ms": round(timestamp*1000, 6), "kind": kind, "fields": fields,
                            "source": source})


def assemble_review(directory, manifest):
    """Materialize a separate attempt; unknown visual fields stay unknown."""
    directory = Path(directory)
    raw = [json.loads(line) for line in (directory / manifest["observer"]).read_text().splitlines()]
    frames = read_json(directory / "frames.json")
    annotations = annotations_for(directory, frames)
    inputs = read_json(directory / "inputs.json")
    confirmed = verify_dispatch(inputs, read_json(directory / "dispatch.json"))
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
    first = next(e for e in raw if e["kind"] == "frame")
    origin = first["fields"]["capture"]["t_mono"] - first["t_ms"]/1000
    timeline = []
    for event in raw:
        t = event["t_ms"]/1000
        kind = event["kind"]
        if kind == "frame":
            frame = by_path.get(event["source"])
            if frame is None:
                raise RecordingError("Observer frame missing in sealed capture stream")
            timeline.append((frame["end_ms"]/1000, "frame", event, frame))
        elif kind in {"start", "audit", "rig", "raw_probe", "raw_log"}:
            timeline.append((t, kind, event, None))
    for entry in inputs:
        timeline.append((confirmed[entry["seq"]]/1000, "dispatch", entry, None))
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
        elif kind == "start":
            if event["fields"].get("phase") == "spawn":
                observer.spawned = True
            writer.events.append(event)
        elif kind == "dispatch":
            # input_log translates the actual confirmed journal, not the objectives.
            dispatched.append((t, event["operation"], event["control"]))
            observer.input_log(dispatched, dispatch_ok=True)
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
            observer.log_line(t, event["fields"]["line"], source=event["source"],
                              observed_since=event["fields"]["observed_since"]-origin)
        elif kind in {"audit", "rig"}:
            writer.events.append(event)
    # The independent observer's audit must have witnessed a normal attempt;
    # do not infer normal settings from the written goal or labels.
    normal = any(e["kind"] == "audit" and e["fields"].get("phase") == "end"
                 and e["fields"].get("status") == "normal"
                 and e["fields"].get("records") == manifest["audit"].get("records")
                 and e["fields"].get("records") for e in raw)
    settings = dict(metadata["settings"])
    if normal:
        settings.update(NORMAL_SETTINGS)
    reviewed = directory / "graded"
    reviewed.mkdir(exist_ok=True)
    with (reviewed / "events.jsonl").open("w") as stream:
        for event in sorted(writer.events, key=lambda e: e["t_ms"]):
            stream.write(json.dumps(event, sort_keys=True, allow_nan=False)+"\n")
    path = reviewed / "attempt.json"
    save_json(path, {**metadata, "settings": settings, "events": "events.jsonl",
                     "clip": None, "clip_missing_reason": "See sealed observer capture",
                     "provenance": manifest["provenance"], "pilot_model": manifest["pilot_model"],
                     "source_digest": manifest["digest"], "annotations_sha256": digest(directory / "annotations.json"),
                     "events_sha256": digest(reviewed / "events.jsonl")})
    return path
