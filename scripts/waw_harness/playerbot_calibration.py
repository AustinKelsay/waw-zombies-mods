"""Pure game-rig calibration measurement, validation and exact-setup record discovery.

The module never dispatches input or receives engine/session handles. Failed
diagnostics stay inspectable but are not candidates for recorder reuse.
"""

from __future__ import annotations

import json
import math
from collections import Counter
import os
import re
import statistics
import tempfile
from datetime import datetime, timezone
from dataclasses import dataclass
from pathlib import Path


SCHEMA_VERSION = 2
RECORD_NAME = "calibration.json"
MAX_CLOCK_BRACKET_S = 0.5
LOOK_MAGNITUDES = (16, 64, 256, 512)


class CalibrationError(RuntimeError):
    """A diagnostic record is missing, invalid or incompatible with this rig."""


def _validate_settings(settings: dict) -> None:
    required_dvars = {"cg_fov", "sensitivity", "m_yaw", "m_pitch", "m_filter", "m_invert"}
    if not isinstance(settings, dict):
        raise CalibrationError("Game rig settings missing")
    for name in ("build_id", "capture_backend", "input_backend"):
        if not isinstance(settings.get(name), str) or not settings[name].strip():
            raise CalibrationError(f"Game rig settings missing {name}")
    size = settings.get("client_size")
    if (not isinstance(size, list) or len(size) != 2
            or any(type(n) is not int or n <= 0 for n in size)):
        raise CalibrationError("Invalid game client size")
    dvars = settings.get("dvars")
    if not isinstance(dvars, dict) or not required_dvars <= dvars.keys():
        raise CalibrationError("Required game dvars missing")
    if any(not isinstance(key, str) or not isinstance(value, str) or not value.strip()
           for key, value in dvars.items()):
        raise CalibrationError("Invalid game dvar value")


def _validate_evidence(directory: Path, evidence: list[str]) -> None:
    if not isinstance(evidence, list):
        raise CalibrationError("Evidence must be a list of relative file paths")
    for entry in evidence:
        if not isinstance(entry, str) or not entry:
            raise CalibrationError("Invalid evidence path")
        path = Path(entry)
        candidate = (directory / path).resolve()
        if (path.is_absolute() or not candidate.is_relative_to(directory.resolve())
                or not candidate.is_file() or candidate.stat().st_size == 0):
            raise CalibrationError(f"Missing or invalid evidence file: {entry}")


REQUIRED_CHECKS = ("axis_response", "pitch_clamp", "latency", "overlap", "release", "landmarks")
REQUIRED_MEASUREMENTS = ("axes", "pitch_clamp", "pose_trials", "latency", "release", "landmarks")


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _validate_measurements(measurements: dict, settings: dict) -> None:
    if not isinstance(measurements, dict) or any(not measurements.get(key) for key in REQUIRED_MEASUREMENTS):
        raise CalibrationError("Missing measured calibration results")
    checks = measurements.get("checks")
    if not isinstance(checks, dict):
        raise CalibrationError("Missing measured calibration checks")
    for key in REQUIRED_CHECKS:
        if checks.get(key) is not True:
            raise CalibrationError(f"Required measured check did not pass: {key}")
    try:
        axes = measurements["axes"]
        for name in ("yaw", "pitch"):
            axis = axes[name]
            lo, hi = axis["min_deg_per_count"], axis["max_deg_per_count"]
            if not (_number(lo) and _number(hi) and lo <= hi and lo * hi > 0
                    and axis["max_count_supported"] in (64, 256, 512)):
                raise CalibrationError(f"Invalid measured axis bounds: {name}")
        trials = measurements["pose_trials"]
        expected = Counter({(0, 0): 4})
        for n in LOOK_MAGNITUDES:
            for sign in (-1, 1):
                expected[(sign * n, 0)] = expected[(0, sign * n)] = 2
        if (Counter(tuple(t["counts"]) for t in trials) != expected
                or any(not (t["at_rest"] is True and t["settled"] is True
                            and len(t["samples"]) >= 3 and t["before"]
                            and len(t["delta"]) == 2 and _number(t["capture_to_dispatch_ms"]))
                       for t in trials)):
            raise CalibrationError("Incomplete pose trial evidence")
        latency = measurements["latency"]
        if (latency["count"] != 32 or latency["missed_supported_trials"]
                or latency["supported_trials"] < 16 or latency["misses"] != len(latency["missed_trials"])):
            raise CalibrationError("Incomplete measured latency evidence")
        for key in ("capture_to_dispatch_ms", "lower_ms", "upper_ms"):
            metric = latency[key]
            if not (metric["count"] > 0 and _number(metric["median"]) and _number(metric["p95"])
                    and 0 <= metric["median"] <= metric["p95"]):
                raise CalibrationError(f"Invalid latency distribution: {key}")
        clamp = measurements["pitch_clamp"]
        if (len(clamp) != 2 or {x["direction"] for x in clamp} != {-1, 1}
                or not all(x["clamped"] is True and _number(x["limit_deg"]) for x in clamp)
                or abs(clamp[0]["limit_deg"] - clamp[1]["limit_deg"]) < 120):
            raise CalibrationError("Incomplete pitch clamp evidence")
        release = measurements["release"]
        expected_controls = {"strafe_turn", "move_reload", "stop", "stale", "focus_loss",
                             "delayed_probe", "delayed_planner"}
        if (len(release["trials"]) != len(expected_controls)
                or {t["kind"] for t in release["trials"]} != expected_controls
                or release["full_magazine"] is not True
                or not (_number(release["budget_ms"]) and _number(release["worst_ms"])
                        and 0 <= release["worst_ms"] <= release["budget_ms"])
                or any(not (t["balanced"] is True and t["neutral"] is True
                            and t["late_rejected"] is True and _number(t["lateness_ms"])
                            and 0 <= t["lateness_ms"] <= release["budget_ms"])
                       for t in release["trials"])):
            raise CalibrationError("Incomplete or failed release evidence")
        landmarks = measurements["landmarks"]
        if (landmarks["reference"]["recognized"] is not True or len(landmarks["trials"]) != 10
                or any(sum(t["moving"] is moving for t in landmarks["trials"]) != 5
                       or sum(t["moving"] is moving and t["passed"] is True for t in landmarks["trials"]) < 4
                       for moving in (False, True))):
            raise CalibrationError("Incomplete landmark evidence")
        if measurements["settings_after"] != settings:
            raise CalibrationError("Effective settings changed during calibration")
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise CalibrationError(f"Malformed measured calibration results: {exc}") from exc


def _validate_measured_artifacts(directory, evidence, measurements, settings):
    required = {"measurements.json", "input_log.json", "effective_settings.json",
                "frames/landmark_reference.png"}
    for trial in measurements["landmarks"]["trials"]:
        required.update(f"frames/{trial['label']}_{view}.png" for view in ("initial", "lost", "return"))
    if not required <= set(evidence):
        raise CalibrationError("Missing measured evidence artifacts")
    try:
        recorded = json.loads((directory / "measurements.json").read_text())
        inputs = json.loads((directory / "input_log.json").read_text())
        effective = json.loads((directory / "effective_settings.json").read_text())
    except (OSError, ValueError) as exc:
        raise CalibrationError("Missing or invalid measured evidence") from exc
    if (recorded != json.loads(json.dumps(measurements)) or effective != settings
            or not isinstance(inputs, list) or not inputs):
        raise CalibrationError("Blank or mismatched measured evidence")


def save_record(directory: Path, *, settings: dict, evidence: list[str],
                diagnostic: str | None = None, measurements: dict | None = None) -> Path:
    """Write one atomic, portable record alongside a game diagnostic's artifacts."""
    directory = Path(directory)
    _validate_settings(settings)
    _validate_evidence(directory, evidence)
    if diagnostic is not None and (not isinstance(diagnostic, str) or not diagnostic.strip()):
        raise CalibrationError("Failed diagnostic requires a reason")
    if diagnostic is None and not evidence:
        raise CalibrationError("Blank diagnostic cannot be marked successful")
    if diagnostic is None:
        _validate_measurements(measurements, settings)
        _validate_measured_artifacts(directory, evidence, measurements, settings)
    record = {
        "schema_version": SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "settings": settings,
        "status": "failed" if diagnostic else "passed",
        "diagnostic": diagnostic,
        "evidence": evidence,
        "measurements": measurements,
    }
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / RECORD_NAME
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                     delete=False) as temporary:
        staging = Path(temporary.name)
        try:
            json.dump(record, temporary, indent=2, sort_keys=True, allow_nan=False)
            temporary.write("\n")
            temporary.flush()
            os.replace(staging, path)
        finally:
            staging.unlink(missing_ok=True)
    return path


def load_latest(root: Path, settings: dict) -> tuple[Path, dict]:
    """Find the newest matching game diagnostic and require it to have passed."""
    _validate_settings(settings)
    matches = []
    failures = []
    for path in sorted(Path(root).glob(f"*/{RECORD_NAME}")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(record, dict) or "schema_version" not in record:
                raise CalibrationError("Unsupported record schema")
            _validate_settings(record.get("settings"))
            if record["settings"] != settings:
                continue
            created = datetime.fromisoformat(record["created_at"])
            if created.tzinfo is None:
                raise CalibrationError("Record creation time missing timezone")
            matches.append((created, path, record))
        except (CalibrationError, OSError, ValueError, TypeError, KeyError) as exc:
            failures.append(f"{path.name} in {path.parent.name}: {exc}")
    if not matches:
        detail = "; ".join(failures) if failures else "no matching game settings/build"
        raise CalibrationError(f"Recalibration required: {detail}")
    _, path, record = max(matches, key=lambda match: (match[0], str(match[1])))
    try:
        if record.get("schema_version") != SCHEMA_VERSION:
            raise CalibrationError("Unsupported record schema")
        if record.get("status") != "passed" or record.get("diagnostic") is not None:
            raise CalibrationError(str(record.get("diagnostic") or "Diagnostic did not pass"))
        _validate_evidence(path.parent, record.get("evidence"))
        if not record["evidence"]:
            raise CalibrationError("Blank diagnostic evidence")
        _validate_measurements(record.get("measurements"), settings)
        _validate_measured_artifacts(path.parent, record["evidence"], record["measurements"], settings)
    except (CalibrationError, OSError) as exc:
        raise CalibrationError(f"Recalibration required: {path}: {exc}") from exc
    return path, record


@dataclass(frozen=True)
class Pose:
    seq: int
    engine_ms: int
    pitch: float
    yaw: float
    origin: tuple[int, int, int]
    request_s: float
    reply_s: float

    @property
    def clock_offset_ms(self) -> tuple[float, float]:
        """Local host-minus-engine offset bracket, not a global clock fit."""
        return (self.request_s * 1000 - self.engine_ms,
                self.reply_s * 1000 - self.engine_ms)


def pose_delta(before: Pose, after: Pose) -> tuple[float, float]:
    """Signed horizontal/vertical camera delta; yaw crosses the circular seam."""
    return (round((after.yaw - before.yaw + 180) % 360 - 180, 4),
            round(after.pitch - before.pitch, 4))


def transition_bounds(before: Pose, samples: list[Pose], dispatch_s: float) -> tuple[float, float] | None:
    """Bound the first observed pose change using sample request/reply brackets.

    An unchanged sample only strengthens the lower bound if its request began
    after dispatch. Do not infer an earlier change from an ACK, or interpolate
    between different clocks. Non-increasing engine times are unresolved.
    """
    last = before
    if before.reply_s > dispatch_s or not 0 <= before.reply_s - before.request_s <= MAX_CLOCK_BRACKET_S:
        return None
    for sample in samples:
        if (sample.seq <= last.seq or sample.engine_ms <= last.engine_ms
                or sample.request_s < max(last.reply_s, dispatch_s)
                or not 0 <= sample.reply_s - sample.request_s <= MAX_CLOCK_BRACKET_S):
            return None
        if pose_delta(before, sample) != (0.0, 0.0):
            return (round(max(0, last.request_s - dispatch_s) * 1000, 3),
                    round((sample.reply_s - dispatch_s) * 1000, 3))
        last = sample
    return None


# Static green-lit Station facade in the Nacht start room. The search region
# excludes the HUD and the held gun; the bounds are static scenery only.
STATION_REGION = (.07, .35, .42, .85)
STATION_TOLERANCE = {"green_min": 75, "green_minus_red": 25, "green_minus_blue": 10,
                     "aspect": [.25, .70], "height_fraction": [.08, .32], "fill": [.12, .55],
                     "vertical_bar_min_fraction": .25, "vertical_bars": 3}
# The wide navigation cue (#344) searches a wider band. Apparent facade height is about
# 29 / distance (fraction of frame height, #289 labelled set), so the calibrated 0.08 floor
# drops the facade beyond ~360 units and the 0.32 ceiling drops it inside ~90 units. The wide
# cue relaxes only those height bounds and the fill floor; colour, aspect and the three-bar test
# stay calibrated. The calibrated narrow predicate above is unchanged.
WIDE_REGION = (.04, .16, .96, .85)
WIDE_TOLERANCE = {**STATION_TOLERANCE, "height_fraction": [.05, .50], "fill": [.10, .55]}


def station_shape_recognized(metrics, tolerance=STATION_TOLERANCE) -> bool:
    """The three-bar shape predicate on a reading's own metrics, shared by live and recorded readings."""
    return metrics["vertical_bars"] == tolerance["vertical_bars"] and all(
        lo <= metrics[key] <= hi for key, (lo, hi) in (
            ("aspect", tolerance["aspect"]),
            ("relative_height", tolerance["height_fraction"]),
            ("fill", tolerance["fill"])))


def recognize_station_landmark(image, *, client_height=None, region=None, tolerance=None) -> dict:
    """Recognize the narrow sparse green-lit facade, not arbitrary green scenery."""
    tolerance = tolerance or STATION_TOLERANCE
    x0, y0, x1, y1 = region or (STATION_REGION if client_height is None else (0, 0, 1, 1))
    lit = set()
    lo, hi = int(image.width * x0), int(image.width * x1)
    c = image.channels
    if c >= 3:
        green_min = tolerance["green_min"]
        green_minus_red = tolerance["green_minus_red"]
        green_minus_blue = tolerance["green_minus_blue"]
        # Strided byte slices avoid a Python method call, tuple allocation,
        # and dictionary lookups per pixel on the time-critical scenery path.
        for y in range(int(image.height * y0), int(image.height * y1)):
            row = image.rows[y]
            channels = (row[lo*c+i:hi*c:c] for i in range(3))
            for x, (r, g, b) in enumerate(zip(*channels), start=lo):
                if g >= green_min and g-r >= green_minus_red and g-b >= green_minus_blue:
                    lit.add((x, y))
    # One isolated glint beside the cabinet can stretch the box enough
    # to reject all three tubes. Keep even single-pixel-wide strokes if
    # they touch another lit pixel, including diagonally along the arch.
    neighbours = ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1))
    points = [(x, y) for x, y in lit if any((x + dx, y + dy) in lit for dx, dy in neighbours)]
    if not points:
        return {"recognized": False, "lit_pixels": 0}
    xs, ys = zip(*points)
    width, height = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
    aspect, fill = width / height, len(points) / (width * height)
    relative_height = height / (client_height or image.height)
    columns = Counter(xs)
    strip_columns = {x for x, count in columns.items()
                     if count >= height * tolerance["vertical_bar_min_fraction"]}
    bars = sum(x - 1 not in strip_columns for x in strip_columns)
    recognized = station_shape_recognized(
        {"vertical_bars": bars, "aspect": aspect, "relative_height": relative_height, "fill": fill}, tolerance)
    return {"recognized": recognized, "lit_pixels": len(points),
            "aspect": aspect, "fill": fill, "relative_height": relative_height, "vertical_bars": bars,
            "facade_bounds": [min(xs), min(ys), max(xs), max(ys)]}


def edge_verdict(edges, controls, look, deadline, sample_start, sample_end) -> dict:
    """Require one successfully confirmed down/up per control and a real overlap."""
    downs = [edge for edge in edges if edge["edge"] == "down"]
    ups = [edge for edge in edges if edge["edge"] == "up"]
    balanced = (sorted(edge["key"] for edge in downs) == sorted(controls)
                == sorted(edge["key"] for edge in ups))
    if balanced:
        balanced = all(next(d["confirmed_s"] for d in downs if d["key"] == u["key"]) <= u["start_s"]
                       for u in ups)
    if not balanced or not controls:
        return {"balanced": False, "overlap": False, "lateness_ms": None}
    held_start = max(e["confirmed_s"] for e in downs)
    held_end = min(e["start_s"] for e in ups)
    overlap = held_start <= sample_start <= sample_end <= held_end
    if look != (0, 0):
        overlap &= any(held_start <= e["start_s"] <= e["confirmed_s"] <= sample_start
                       for e in edges if e["edge"] == "look")
    return {"balanced": True, "overlap": overlap,
            "lateness_ms": max(0, max((e["confirmed_s"] - deadline) * 1000 for e in ups))}


def percentile(values, p):
    return sorted(values)[math.ceil(p * len(values)) - 1]


def distribution(values):
    if not values:
        return {"count": 0}
    return {"count": len(values), "median": statistics.median(values),
            "p95": percentile(values, .95), "max": max(values)}


def summarize_pose_trials(trials):
    """Pure signed-range, repeatability, stress-limit and latency verdict."""
    axes = {}
    axis_ok = True
    supported = {}
    for axis, name in enumerate(("yaw", "pitch")):
        selected = [t for t in trials if t["counts"][axis]]
        rates = [t["delta"][axis] / t["counts"][axis] for t in selected]
        groups = {}
        for t, rate in zip(selected, rates):
            groups.setdefault(t["counts"][axis], []).append(rate)
        by_count = {str(key): {"values": values, "spread": max(values) - min(values)}
                    for key, values in groups.items()}
        # Stress every magnitude, but certify only a contiguous repeatable range.
        # A missed stress transition is retained as unresolved, never extrapolated.
        small = [v for key, values in groups.items() if abs(key) <= 64 for v in values]
        failures = [t["label"] for t in selected if abs(t["delta"][axis]) < .01]
        same_sign = all(v > 0 for v in small) or all(v < 0 for v in small)
        supported_max = 0
        for magnitude in LOOK_MAGNITUDES:
            pair = [groups[magnitude], groups[-magnitude]]
            if not all(all(v * statistics.median(small) > 0 for v in values)
                       and max(values) - min(values) <= max(.02, abs(statistics.median(values)) * .25)
                       and all(abs(v) >= .75 * abs(statistics.median(small)) for v in values)
                       for values in pair):
                break
            supported_max = magnitude
        supported[axis] = supported_max
        repeatable = supported_max >= 64
        certified_rates = [r for t, r in zip(selected, rates)
                           if abs(t["counts"][axis]) <= supported_max]
        axes[name] = {"min_deg_per_count": min(certified_rates) if certified_rates else None,
                      "max_deg_per_count": max(certified_rates) if certified_rates else None,
                      "by_signed_count": by_count, "max_count_tested": max(LOOK_MAGNITUDES), "max_count_supported": supported_max,
                      "small_step_median": statistics.median(small),
                      "failures": failures, "repeatable": repeatable,
                      "saturation_ratio": abs(statistics.median(groups[512]) / statistics.median(small))
                      if statistics.median(small) else None}
        axis_ok &= same_sign and repeatable
    zero_ok = all(tuple(t["delta"]) == (0, 0) for t in trials if not any(t["counts"]))
    rest_ok = all(t["at_rest"] and t["settled"] for t in trials)
    axis_ok = axis_ok and zero_ok and rest_ok
    active = [t for t in trials if any(t["counts"])]
    resolved = [t["transition_ms"] for t in active if t["transition_ms"] is not None]
    required = [t for t in active if all(abs(count) <= supported[axis]
                                         for axis, count in enumerate(t["counts"]))]
    unresolved_required = [t["label"] for t in required if t["transition_ms"] is None]
    latency = {"max_clock_bracket_s": MAX_CLOCK_BRACKET_S, "supported_trials": len(required),
               "missed_supported_trials": unresolved_required, "capture_to_dispatch_ms": distribution([t["capture_to_dispatch_ms"] for t in active]),
               "lower_ms": distribution([b[0] for b in resolved]),
               "upper_ms": distribution([b[1] for b in resolved]),
               "count": len(active), "misses": len(active) - len(resolved),
               "missed_trials": [t["label"] for t in active if t["transition_ms"] is None]}
    return axes, latency, axis_ok, bool(required) and not unresolved_required


def latest_for_test_build(root, manifest):
    """Select a passing candidate for the artifact; exact live settings are checked later."""
    if manifest.get("profile") != "test":
        raise CalibrationError("Guided diagnostic requires the test build")
    matches = []
    for candidate in Path(root).glob("*/calibration.json"):
        try:
            settings = json.loads(candidate.read_text(encoding="utf-8"))["settings"]
            if settings["build_id"] == manifest["build_id"]:
                path, record = load_latest(root, settings)
                matches.append((datetime.fromisoformat(record["created_at"]), str(path), path))
        except (OSError, KeyError, ValueError, TypeError, CalibrationError):
            continue
    if not matches:
        raise CalibrationError("No passing calibration for this exact test artifact")
    return max(matches)[2]


def effective_settings(ctx):
    """The exact calibration fingerprint from the leased game and test manifest."""
    from waw_harness import capture

    ctx.tail.poll()
    manifest = json.loads((ctx.menu_rects_path.parent / "manifest.json").read_text())
    if manifest["profile"] != "test":
        raise CalibrationError("Recorder/calibration requires the test build")
    effective = {key.lower(): value for key, value in re.findall(
        r'^\s*([A-Za-z0-9_]+) "([^"]*)"[ \t\r]*$', ctx.tail.text, re.MULTILINE)}
    effective.update({k.lower(): v.strip('"') for k, v in ctx.tail.dvar_snapshot().items()})
    keys = ("cg_fov", "sensitivity", "m_yaw", "m_pitch", "m_filter")
    settings = {"build_id": manifest["build_id"], "capture_backend": capture.available_backend(),
                "input_backend": ctx.input.backend, "client_size": list(ctx.window.client_size),
                "dvars": {key: effective[key] for key in keys if key in effective}}
    if "m_pitch" in settings["dvars"]:
        settings["dvars"]["m_invert"] = str(int(float(settings["dvars"]["m_pitch"]) < 0))
    return settings
