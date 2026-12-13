"""Per-scenario evidence bundles under ``.smoke_logs/scenarios/<id>/<run>/``.

Layout::

    report.json          status, timings, steps, checks, frames, errors
    console.log          log slice covering the scenario
    dvars.json           last logged value of every dvar (``dvar set`` history)
    frames/<label>.png   captured frames (repeat takes add __02, __03, etc.)
    steps/<nn>_<name>.log  per-step log slices
    contact_sheet.html   optional thumbnails of every frame
    playerbot/attempt.json  optional Player Bot manifest, timeline and timed clip links
"""

from __future__ import annotations

import html
import json
import os
import re
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from waw_harness.capture import Frame, unused_frame_path
from waw_harness.playerbot_evidence import PlayerBotEvidence

REPORT_SCHEMA = 1
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _safe(name: str) -> str:
    return SAFE_NAME_RE.sub("_", name).strip("_") or "step"


def _jsonable(value):
    """Evidence data comes from scenarios: stringify non-JSON keys rather than lose the report."""
    if isinstance(value, dict):
        return {k if isinstance(k, (str, int, float, bool)) or k is None else str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def default_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + f"-{os.getpid()}-{uuid.uuid4().hex[:12]}"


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

    _playerbot: PlayerBotEvidence | None = field(default=None, init=False, repr=False)
    _playerbot_links: dict | None = field(default=None, init=False, repr=False)

    def start_playerbot_attempt(self, **metadata) -> PlayerBotEvidence:
        """Attach one harness-only writer; legacy bundles remain unchanged."""
        if self._playerbot is not None:
            raise RuntimeError("scenario already has a Player Bot attempt")
        self._playerbot = PlayerBotEvidence(
            self.dir / "playerbot", attempt_id=self.run_id, started_mono=self.started_mono, **metadata,
        )
        return self._playerbot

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
        return unused_frame_path(self.frames_dir / f"{_safe(label)}.png")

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

    def known_issue(self, label: str, ok: bool, issue: str, detail: str = "", *, strict: bool = False) -> bool:
        """A check that is expected to stay red until ``issue`` lands.

        Non-strict: a red result is recorded as ``known_red`` (the oracle caught the bug) and
        does not fail the scenario; a green result is recorded as ``known_resolved`` so the
        report flags that the expectation can become a plain check. Strict (the issue's fix
        is in the build under test): the check fails like any other.
        """
        state = "pass" if ok else ("fail" if strict else "known_red")
        if ok and not strict:
            state = "known_resolved"
        self.checks.append({"label": label, "ok": bool(ok), "detail": detail, "known_issue": issue, "state": state})
        if not ok and strict:
            self.errors.append(f"{label} [{issue}, strict]: {detail}" if detail else f"{label} [{issue}, strict]")
        return bool(ok)

    @property
    def known_issues(self) -> list[dict]:
        return [c for c in self.checks if "known_issue" in c]

    def add_frame(self, frame: Frame) -> Frame:
        self.frames.append(frame)
        return frame

    def write_text(self, name: str, text: str) -> Path:
        self.ensure()
        path = self.dir / name
        path.write_text(text, encoding="utf-8", errors="replace")
        return path

    def write_json(self, name: str, data) -> Path:
        return self.write_text(name, json.dumps(_jsonable(data), indent=2, sort_keys=True, default=str) + "\n")

    @property
    def passed(self) -> bool:
        return not self.blocked_reason and not self.errors and all(s.status == "passed" for s in self.steps)

    @property
    def status(self) -> str:
        return "blocked" if self.blocked_reason else "passed" if self.passed else "failed"

    def report(self) -> dict:
        return {
            "schema_version": REPORT_SCHEMA,
            "scenario": self.scenario_id,
            "run_id": self.run_id,
            "status": self.status,
            "started_at": self.started_at,
            "duration_s": round(time.monotonic() - self.started_mono, 3),
            "meta": self.meta,
            "steps": [s.to_dict() for s in self.steps],
            "checks": list(self.checks),
            "frames": [
                dict(f.to_dict(), path=os.path.relpath(f.path, self.dir)) for f in self.frames
            ],
            "errors": list(self.errors),
            "known_issues": self.known_issues,
            **({"playerbot": dict(self._playerbot_links)} if self._playerbot_links is not None else {}),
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
        rows = []
        for c in self.checks:
            state = c.get("state", "pass" if c["ok"] else "fail")
            issue = f" ({html.escape(c['known_issue'])})" if "known_issue" in c else ""
            rows.append(
                f'<tr class="{state}"><td>{html.escape(state)}</td><td>{html.escape(c["label"])}{issue}</td>'
                f"<td>{html.escape(str(c.get('detail', '')))[:400]}</td></tr>"
            )
        table = f"<table>{''.join(rows)}</table>" if rows else ""
        return (
            "<!doctype html><meta charset=utf-8><title>"
            + html.escape(f"{self.scenario_id} {self.run_id}")
            + "</title><style>body{font:14px sans-serif;background:#111;color:#ddd}"
            "figure{display:inline-block;margin:8px}img{width:320px;border:1px solid #444}"
            "table{border-collapse:collapse;margin:8px 0}td{border:1px solid #333;padding:2px 6px;vertical-align:top}"
            ".fail td:first-child{color:#f66}.known_red td:first-child{color:#fb3}.known_resolved td:first-child{color:#6cf}"
            ".pass td:first-child{color:#6d6}</style>"
            f"<h1>{html.escape(self.scenario_id)} &mdash; {status}</h1>" + table + "".join(cells)
        )

    def finalize(self, *, log_text: str | None = None, dvars: dict | None = None, contact_sheet: bool = True,
                 playerbot_ended_mono: float | None = None) -> Path:
        # Sample the end before report I/O; synthetic attempts may provide their own clock.
        if playerbot_ended_mono is None and self._playerbot is not None:
            playerbot_ended_mono = time.monotonic()
        self.ensure()
        if log_text is not None:
            self.write_text("console.log", log_text)
        if dvars is not None:
            self.write_json("dvars.json", dvars)
        if contact_sheet and self.frames:
            self.write_text("contact_sheet.html", self.contact_sheet())
        if self._playerbot is not None:
            self._playerbot_links = self._playerbot.finalize(
                status=self.status,
                errors=self.errors, blocked_reason=self.blocked_reason, ended_mono=playerbot_ended_mono,
            )
        return self.write_json("report.json", self.report())
