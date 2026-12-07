"""Versioned game-rig diagnostic metadata and exact-setup record discovery.

This is a storage boundary only: it neither dispatches input nor evaluates
gameplay. A successful diagnostic must supply its evidence; failed diagnostics
remain inspectable but are never candidates for reuse.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from dataclasses import dataclass
from pathlib import Path


SCHEMA_VERSION = 2
RECORD_NAME = "calibration.json"
MAX_CLOCK_BRACKET_S = 0.5


class CalibrationError(RuntimeError):
    """A diagnostic record is missing, invalid or incompatible with this rig."""


def _validate_settings(settings: dict) -> None:
    required_dvars = {"cg_fov", "sensitivity", "m_yaw", "m_pitch", "m_filter"}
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


def _validate_measurements(measurements: dict) -> None:
    if not isinstance(measurements, dict) or any(not measurements.get(key) for key in REQUIRED_MEASUREMENTS):
        raise CalibrationError("Missing measured calibration results")
    checks = measurements.get("checks")
    if not isinstance(checks, dict):
        raise CalibrationError("Missing measured calibration checks")
    for key in REQUIRED_CHECKS:
        if checks.get(key) is not True:
            raise CalibrationError(f"Required measured check did not pass: {key}")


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
        _validate_measurements(measurements)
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
        _validate_measurements(record.get("measurements"))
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
                or sample.request_s < last.reply_s
                or not 0 <= sample.reply_s - sample.request_s <= MAX_CLOCK_BRACKET_S):
            return None
        if pose_delta(before, sample) != (0.0, 0.0):
            return (round(max(0, last.request_s - dispatch_s) * 1000, 3),
                    round((sample.reply_s - dispatch_s) * 1000, 3))
        last = sample
    return None


# Static green-lit Station facade in the Nacht start room. The search region
# excludes the HUD and the held gun; the classifier returns no pixel position.
STATION_REGION = (.07, .35, .42, .85)


def recognize_station_landmark(image) -> dict:
    """Recognize the narrow sparse green-lit facade, not arbitrary green scenery."""
    x0, y0, x1, y1 = STATION_REGION
    points = []
    for y in range(int(image.height * y0), int(image.height * y1)):
        for x in range(int(image.width * x0), int(image.width * x1)):
            pixel = image.pixel(x, y)
            if len(pixel) >= 3:
                r, g, b = pixel[:3]
                if g >= 75 and g - r >= 25 and g - b >= 10:
                    points.append((x, y))
    if not points:
        return {"recognized": False, "lit_pixels": 0}
    xs, ys = zip(*points)
    width, height = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
    aspect, fill = width / height, len(points) / (width * height)
    relative_height = height / image.height
    recognized = (.25 <= aspect <= .70 and .08 <= relative_height <= .32
                  and .12 <= fill <= .55)
    return {"recognized": recognized, "lit_pixels": len(points),
            "aspect": aspect, "fill": fill, "relative_height": relative_height}
