"""Per-scenario evidence bundles under ``.smoke_logs/scenarios/<id>/<run>/``.

Layout::

    report.json          status, timings, steps, checks, frames, errors
    console.log          log slice covering the scenario
    dvars.json           last logged value of every dvar (``dvar set`` history)
    frames/<label>.png   captured frames (real monotonic capture timestamps)
    steps/<nn>_<name>.log  per-step log slices
    contact_sheet.html   optional thumbnails of every frame
"""

from __future__ import annotations

import html
import json
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from waw_harness.capture import Frame

REPORT_SCHEMA = 1
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _safe(name: str) -> str:
    return SAFE_NAME_RE.sub("_", name).strip("_") or "step"


def default_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + f"-{os.getpid()}"


@dataclass
class Step:
    index: int
    name: str
    started_mono: float
    finished_mono: float | None = None
    status: str = "running"  # running | passed | failed
    notes: list[str] = field(default_factory=list)
    data: dict = field(default_factory=dict)
    log_file: str | None = None

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "name": self.name,
            "status": self.status,
            "duration_s": None if self.finished_mono is None else round(self.finished_mono - self.started_mono, 3),
            "notes": list(self.notes),
            "data": self.data,
            "log_file": self.log_file,
        }


@dataclass
class EvidenceBundle:
    scenario_id: str
    root: Path
    run_id: str = field(default_factory=default_run_id)
    meta: dict = field(default_factory=dict)
    steps: list[Step] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    frames: list[Frame] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    blocked_reason: str = ""
    started_mono: float = field(default_factory=time.monotonic)
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

    @property
    def dir(self) -> Path:
        return Path(self.root) / _safe(self.scenario_id) / _safe(self.run_id)

    @property
    def frames_dir(self) -> Path:
        return self.dir / "frames"

    def ensure(self) -> Path:
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        return self.dir

    def frame_path(self, label: str) -> Path:
        self.ensure()
        return self.frames_dir / f"{_safe(label)}.png"

    @contextmanager
    def step(self, name: str, log_slice=None) -> Iterator[Step]:
        """Record one step. ``log_slice`` is a callable returning the log text since the step began."""
        step = Step(len(self.steps) + 1, name, time.monotonic())
        self.steps.append(step)
        try:
            yield step
        except BaseException as exc:
            step.status = "failed"
            step.notes.append(f"{type(exc).__name__}: {exc}")
            raise
        else:
            step.status = "passed"
        finally:
            step.finished_mono = time.monotonic()
            if log_slice is not None:
                text = log_slice()
                if text:
                    rel = Path("steps") / f"{step.index:02d}_{_safe(name)}.log"
                    (self.dir / rel).parent.mkdir(parents=True, exist_ok=True)
                    (self.dir / rel).write_text(text, encoding="utf-8", errors="replace")
                    step.log_file = rel.as_posix()

    def check(self, label: str, ok: bool, detail: str = "") -> bool:
        self.checks.append({"label": label, "ok": bool(ok), "detail": detail})
        if not ok:
            self.errors.append(f"{label}: {detail}" if detail else label)
        return bool(ok)

    def add_frame(self, frame: Frame) -> Frame:
        self.frames.append(frame)
        return frame

    def write_text(self, name: str, text: str) -> Path:
        self.ensure()
        path = self.dir / name
        path.write_text(text, encoding="utf-8", errors="replace")
        return path

    def write_json(self, name: str, data) -> Path:
        return self.write_text(name, json.dumps(data, indent=2, sort_keys=True) + "\n")

    @property
    def passed(self) -> bool:
        return not self.blocked_reason and not self.errors and all(s.status == "passed" for s in self.steps)

    def report(self) -> dict:
        return {
            "schema_version": REPORT_SCHEMA,
            "scenario": self.scenario_id,
            "run_id": self.run_id,
            "status": "blocked" if self.blocked_reason else "passed" if self.passed else "failed",
            "started_at": self.started_at,
            "duration_s": round(time.monotonic() - self.started_mono, 3),
            "meta": self.meta,
            "steps": [s.to_dict() for s in self.steps],
            "checks": list(self.checks),
            "frames": [
                dict(f.to_dict(), path=os.path.relpath(f.path, self.dir)) for f in self.frames
            ],
            "errors": list(self.errors),
        }

    def contact_sheet(self) -> str:
        cells = []
        for frame in self.frames:
            rel = html.escape(os.path.relpath(frame.path, self.dir))
            cells.append(
                f'<figure><a href="{rel}"><img src="{rel}" alt="{html.escape(frame.label)}"></a>'
                f"<figcaption>{html.escape(frame.label)} &middot; t={frame.t_mono:.3f}s "
                f"({html.escape(frame.wall_time)})</figcaption></figure>"
            )
        status = "passed" if self.passed else "failed"
        return (
            "<!doctype html><meta charset=utf-8><title>"
            + html.escape(f"{self.scenario_id} {self.run_id}")
            + "</title><style>body{font:14px sans-serif;background:#111;color:#ddd}"
            "figure{display:inline-block;margin:8px}img{width:320px;border:1px solid #444}</style>"
            f"<h1>{html.escape(self.scenario_id)} &mdash; {status}</h1>" + "".join(cells)
        )

    def finalize(self, *, log_text: str | None = None, dvars: dict | None = None, contact_sheet: bool = True) -> Path:
        self.ensure()
        if log_text is not None:
            self.write_text("console.log", log_text)
        if dvars is not None:
            self.write_json("dvars.json", dvars)
        if contact_sheet and self.frames:
            self.write_text("contact_sheet.html", self.contact_sheet())
        return self.write_json("report.json", self.report())
