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
from pathlib import Path


SCHEMA_VERSION = 1
RECORD_NAME = "calibration.json"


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


def save_record(directory: Path, *, settings: dict, evidence: list[str],
                diagnostic: str | None = None) -> Path:
    """Write one atomic, portable record alongside a game diagnostic's artifacts."""
    directory = Path(directory)
    _validate_settings(settings)
    _validate_evidence(directory, evidence)
    if diagnostic is not None and (not isinstance(diagnostic, str) or not diagnostic.strip()):
        raise CalibrationError("Failed diagnostic requires a reason")
    if diagnostic is None and not evidence:
        raise CalibrationError("Blank diagnostic cannot be marked successful")
    record = {
        "schema_version": SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "settings": settings,
        "status": "failed" if diagnostic else "passed",
        "diagnostic": diagnostic,
        "evidence": evidence,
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
            if not isinstance(record, dict) or record.get("schema_version") != SCHEMA_VERSION:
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
        if record.get("status") != "passed" or record.get("diagnostic") is not None:
            raise CalibrationError(str(record.get("diagnostic") or "Diagnostic did not pass"))
        _validate_evidence(path.parent, record.get("evidence"))
        if not record["evidence"]:
            raise CalibrationError("Blank diagnostic evidence")
    except (CalibrationError, OSError) as exc:
        raise CalibrationError(f"Recalibration required: {path}: {exc}") from exc
    return path, record
