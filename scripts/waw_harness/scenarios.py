"""Scenario registry (``tests/scenarios/*.py``) and the grouped live runner.

A scenario is a plain Python file that defines ``SCENARIO = Scenario(...)`` and
``run(ctx)``. Adding one needs no ``mod.ff`` rebuild: Arrange and Probe go through the
test-profile ``_bzt_agent`` over the F11 bridge, Act goes through real XTest input.

The runner groups selected scenarios by boot key (map, launch command, dvars) so one
Proton boot serves every scenario of a group. A failed scenario stops the game, and the
next scenario in the group boots a fresh engine.
"""

from __future__ import annotations

import fnmatch
import importlib.util
import os
import sys
import time
import traceback
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Callable, Sequence

if TYPE_CHECKING:
    from waw_harness.playerbot_combat import GuidedCombatConfig

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIO_DIR = REPO_ROOT / "tests" / "scenarios"
SCENARIO_LOG_ROOT = REPO_ROOT / ".smoke_logs" / "scenarios"
TIERS = ("offline", "pr", "nightly")


class ScenarioFailure(AssertionError):
    """A scenario expectation did not hold."""


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    map_name: str
    tiers: tuple[str, ...] = ("nightly",)
    dvars: tuple[tuple[str, str], ...] = ()
    launch_cmd: str | None = None
    boot_timeout_s: float = 150.0
    timeout_s: float = 120.0
    description: str = ""
    # True: never share a boot (fresh spawn with no earlier purchases, or the scenario ends the
    # game, e.g. a Solo down -> END_GAME). The engine is stopped after the scenario.
    fresh_boot: bool = False
    # Issues whose fix the scenario's ctx.known_issue(...) checks are waiting for.
    known_issues: tuple[str, ...] = ()
    requires_peer: bool = False
    # Override RunnerConfig.render_timeout_s; 0 skips the "client area is not blank" wait (Shi No
    # Numa's intro fade starts anywhere from 12 s to over 2 min after spawn on the rig).
    render_timeout_s: float | None = None
    # Restricted Solo frontend attempts never share an arranged map boot.
    frontend_boot: bool = False
    explicit_only: bool = False
    # Standalone diagnostic requiring exact-build launch provenance.
    guided_diagnostic: bool = False

    def __post_init__(self) -> None:
        if self.launch_cmd is None:
            object.__setattr__(self, "launch_cmd", "" if self.frontend_boot else "+devmap")

    @property
    def boot_key(self) -> tuple:
        key = (self.map_name, self.launch_cmd, tuple(sorted(self.dvars)))
        return key + (("fresh", self.id),) if self.fresh_boot or self.frontend_boot else key


@dataclass(frozen=True)
class LoadedScenario:
    spec: Scenario
    run: Callable
    path: Path


def load_scenario_file(path: Path) -> LoadedScenario:
    # Scenarios share helpers through ``tests/scenarios/_common.py`` (``import _common``).
    scenario_dir = str(Path(path).resolve().parent)
    if scenario_dir not in sys.path:
        sys.path.insert(0, scenario_dir)
    module_name = f"waw_scenario_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"Cannot load scenario {path}")
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    scenario = getattr(module, "SCENARIO", None)
    run = getattr(module, "run", None)
    if not isinstance(scenario, Scenario) or not callable(run):
        raise ValueError(f"{path} must define SCENARIO = Scenario(...) and run(ctx)")
    if scenario.id != path.stem:
        raise ValueError(f"{path}: SCENARIO.id {scenario.id!r} must match the file name")
    bad = [t for t in scenario.tiers if t not in TIERS]
    if bad:
        raise ValueError(f"{path}: unknown tier(s) {bad}; expected {TIERS}")
    return LoadedScenario(scenario, run, path)


def discover(scenario_dir: Path = SCENARIO_DIR) -> dict[str, LoadedScenario]:
    registry: dict[str, LoadedScenario] = {}
    if not Path(scenario_dir).is_dir():
        return registry
    for path in sorted(Path(scenario_dir).glob("*.py")):
        if path.name.startswith("_"):
            continue
        loaded = load_scenario_file(path)
        registry[loaded.spec.id] = loaded
    return registry


def select(
    registry: dict[str, LoadedScenario],
    patterns: Sequence[str] = (),
    tier: str | None = None,
) -> list[LoadedScenario]:
    """Scenarios matching any id/glob in ``patterns`` (all when empty), filtered by ``tier``.

    Tiers are cumulative: ``nightly`` runs every live scenario, ``pr`` only those tagged
    ``pr``, ``offline`` none (live scenarios never run offline). Unmatched patterns raise.
    """
    if tier is not None and tier not in TIERS:
        raise ValueError(f"Unknown tier {tier!r}; expected one of {', '.join(TIERS)}")
    ids = sorted(registry)
    if patterns:
        chosen: list[str] = []
        for pattern in patterns:
            hits = [sid for sid in ids if fnmatch.fnmatchcase(sid, pattern)
                    and (not registry[sid].spec.explicit_only or sid == pattern)]
            if not hits:
                raise ValueError(f"No scenario matches {pattern!r}. Known scenarios: {', '.join(ids) or '(none)'}")
            chosen.extend(h for h in hits if h not in chosen)
    else:
        chosen = [sid for sid in ids if not registry[sid].spec.explicit_only]
    if tier == "offline":
        return []
    if tier == "pr":
        chosen = [sid for sid in chosen if "pr" in registry[sid].spec.tiers]
    return [registry[sid] for sid in chosen]


def group_by_boot(selected: Sequence[LoadedScenario]) -> list[list[LoadedScenario]]:
    groups: dict[tuple, list[LoadedScenario]] = {}
    for loaded in selected:
        groups.setdefault(loaded.spec.boot_key, []).append(loaded)
    return list(groups.values())


# --------------------------------------------------------------------------------------
# Live context
# --------------------------------------------------------------------------------------


@dataclass
class ScenarioContext:
    spec: Scenario
    session: object  # EngineSession
    bridge: object  # Bridge
    input: object  # XInput
    window: object  # GameWindow
    evidence: object  # EvidenceBundle
    menu_rects_path: Path
    start_cursor: int = 0
    replies: list = field(default_factory=list)
    strict_known_issues: frozenset = frozenset()
    _menu_rects: dict | None = None

    @property
    def tail(self):
        return self.session.tail

    @property
    def display(self) -> str:
        return self.session.display_name

    @property
    def menu_rects(self) -> dict:
        if self._menu_rects is None:
            from waw_harness import menu_rects

            if not self.menu_rects_path.is_file():
                raise ScenarioFailure(f"{self.menu_rects_path} missing: run build_mod.py --profile test")
            self._menu_rects = menu_rects.load_menu_rects(self.menu_rects_path)
        return self._menu_rects

    def fail(self, message: str) -> None:
        raise ScenarioFailure(message)

    def check(self, label: str, ok: bool, detail: str = "") -> bool:
        return self.evidence.check(label, ok, detail)

    def require(self, label: str, ok: bool, detail: str = "") -> None:
        if not self.check(label, ok, detail):
            raise ScenarioFailure(f"{label}: {detail}" if detail else label)

    def is_strict(self, issue: str) -> bool:
        return "all" in self.strict_known_issues or issue in self.strict_known_issues

    def known_issue(self, label: str, ok: bool, issue: str, detail: str = "") -> bool:
        """Expected-red check for an unfixed ``issue`` (see ``EvidenceBundle.known_issue``).

        ``run_scenarios.py --strict-known-issue <issue>`` (or ``WAW_STRICT_KNOWN_ISSUES``)
        turns it into a hard check once the fix is in the build.
        """
        if issue not in self.spec.known_issues:
            raise ScenarioFailure(f"{label}: {issue} is not declared in SCENARIO.known_issues")
        return self.evidence.known_issue(label, ok, issue, detail, strict=self.is_strict(issue))

    def start_trace(self, kind: str, ticks: int):
        """Start the agent's per-tick sampler; returns the ACK reply (pass it to ``wait_trace``)."""
        return self.send(f"trace {kind} {ticks}")

    def wait_trace(self, reply, *, timeout_s: float | None = None) -> dict[str, str]:
        ticks = int(reply.ack.fields.get("ticks", "40"))
        # The sampler uses 50 ms server ticks. A headless boot can advance the
        # server clock much more slowly than the harness clock.
        limit = timeout_s if timeout_s is not None else ticks * 0.20 + 4.0
        event = self.wait_event("BZT", "TRACE", since=reply.ack.offset, timeout_s=limit, seq=str(reply.seq))
        if self.evidence.steps:
            self.evidence.steps[-1].data.setdefault("traces", []).append(dict(event.fields))
        return dict(event.fields)

    def step(self, name: str):
        cursor = self.tail.cursor()
        return self.evidence.step(name, log_slice=lambda: (self.tail.poll(), self.tail.slice(cursor))[1])

    def send(self, cmd: str):
        reply = self.bridge.send(cmd)
        self.replies.append(reply)
        if self.evidence.steps:
            self.evidence.steps[-1].data.setdefault("bridge", []).append(
                {"seq": reply.seq, "cmd": cmd, "ack": reply.ack.raw, "latency_s": round(reply.latency_s, 3), "presses": reply.presses}
            )
        if not reply.ok:
            raise ScenarioFailure(f"Agent rejected {cmd!r}: {reply.ack.raw}")
        return reply

    def probe(self, kind: str) -> dict[str, str]:
        reply = self.send(f"probe {kind}")
        if not reply.probes:
            raise ScenarioFailure(f"probe {kind} returned no BZT|PROBE line")
        fields = reply.probe_fields()
        if self.evidence.steps:
            self.evidence.steps[-1].data.setdefault("probes", {})[kind] = fields
        return fields

    def wait_event(self, family: str, event_type: str, *, since: int, timeout_s: float = 10.0, **expected: str):
        event = self.tail.wait_until(
            lambda t: t.first_since(since, family, event_type, **expected), timeout_s, alive=self.session.alive
        )
        if event is None:
            if self.tail.fatal:
                raise ScenarioFailure(self.tail.fatal[-1][1])
            want = ";".join(f"{k}={v}" for k, v in expected.items())
            raise ScenarioFailure(f"No {family}|{event_type}|{want} within {timeout_s:.1f}s")
        return event

    def wait_build_parity(self, timeout_s: float = 15.0) -> None:
        """Wait out the connect-time parity menu (#148). It opens ~2 s after connect and replaces
        any Station menu opened before it, so a click would land on nothing. Enhanced Mode only."""
        self.wait_event("BZ_EVENT", "BUILD_PARITY_ACK", since=self.tail.map_cursor(), timeout_s=timeout_s)

    def refocus(self) -> None:
        self.input.focus(self.window)

    def client_region(self) -> tuple[int, int, int, int]:
        (x, y), (w, h) = self.window.client_origin, self.window.client_size
        return x, y, w, h

    def wait_region_change(
        self,
        region: tuple[int, int, int, int],
        baseline,
        *,
        timeout_s: float = 3.0,
        min_changed: float = 0.3,
    ):
        """Poll a screen region until it differs from ``baseline`` (an Image); returns the Diff.

        Use it to prove something was actually drawn (a menu, a HUD element) rather than
        trusting the telemetry event that requested it.
        """
        from waw_harness import capture

        probe = self.evidence.ensure() / ".region_probe.png"
        deadline = time.monotonic() + timeout_s
        diff = None
        try:
            while True:
                frame = capture.capture_frame(self.display, probe, label="region_probe", region=region)
                diff = capture.region_diff(baseline, capture.read_png(frame.path))
                if diff.changed_fraction >= min_changed:
                    return diff
                if time.monotonic() >= deadline:
                    raise ScenarioFailure(
                        f"Region {region} did not change within {timeout_s:.1f}s "
                        f"(changed {diff.changed_fraction:.2f}, mean |d| {diff.mean_abs:.1f})"
                    )
                time.sleep(0.1)
        finally:
            probe.unlink(missing_ok=True)

    def wait_region_stable(
        self,
        region: tuple[int, int, int, int],
        *,
        timeout_s: float = 4.0,
        max_changed: float = 0.02,
    ):
        """Poll a region until two consecutive grabs match (the frame pipeline lags input by a
        few hundred ms, e.g. after a teleport); returns the settled Image as a baseline."""
        from waw_harness import capture

        probe = self.evidence.ensure() / ".region_probe.png"
        deadline = time.monotonic() + timeout_s
        previous = None
        try:
            while True:
                image = capture.read_png(capture.capture_frame(self.display, probe, label="region_probe", region=region).path)
                if previous is not None and capture.region_diff(previous, image).changed_fraction <= max_changed:
                    return image
                if time.monotonic() >= deadline:
                    raise ScenarioFailure(f"Region {region} never settled within {timeout_s:.1f}s")
                previous = image
                time.sleep(0.15)
        finally:
            probe.unlink(missing_ok=True)

    def capture_burst(self, label: str, count: int, interval_s: float, region: tuple[int, int, int, int] | None = None):
        """``count`` real-timestamped frames ``interval_s`` apart, all added to the bundle."""
        from waw_harness import capture

        frames = capture.capture_burst(
            self.display, self.evidence.frames_dir, label, count, interval_s, region=region or self.client_region()
        )
        for frame in frames:
            self.evidence.add_frame(frame)
        if self.evidence.steps:
            self.evidence.steps[-1].data.setdefault("frames", []).extend(f.label for f in frames)
        return frames

    def capture(self, label: str, region: tuple[int, int, int, int] | None = None, *, fast_png: bool = False):
        from waw_harness import capture

        frame = capture.capture_frame(
            self.display, self.evidence.frame_path(label), label=label, region=region or self.client_region(),
            fast_png=fast_png,
        )
        self.evidence.add_frame(frame)
        if self.evidence.steps:
            self.evidence.steps[-1].data.setdefault("frames", []).append(frame.label)
        return frame


@dataclass
class ScenarioOutcome:
    scenario_id: str
    passed: bool
    duration_s: float
    bundle_dir: Path
    errors: list[str]
    blocked_reason: str = ""
    # Earlier failed attempts of the same scenario (flake retries), oldest first.
    earlier: tuple["ScenarioOutcome", ...] = ()

    @property
    def flaky(self) -> bool:
        return self.passed and bool(self.earlier)

    @property
    def status(self) -> str:
        if self.blocked_reason:
            return "BLOCKED"
        if not self.passed:
            return "FAIL"
        return "FLAKY" if self.flaky else "PASS"


@dataclass
class RunnerConfig:
    prefix: Path
    proton: Path
    steam_root: Path
    steam_game: Path
    dist_test_dir: Path
    log_root: Path = SCENARIO_LOG_ROOT
    window_timeout_s: float = 20.0
    render_timeout_s: float = 60.0  # stock intro fades can advance slowly on a shared headless rig
    render_min_variance: float = 20.0
    strict_known_issues: frozenset = frozenset()
    # The HUD reader consumes only a VisibleFrame; default is no HUD recognition.
    player_hud_reader: Callable = lambda frame: ()
    # Trusted explicit opt-in, never a route-provided setting or probe.
    player_guidance: GuidedCombatConfig | None = None

    @property
    def test_artifacts(self) -> Path:
        import build_mod

        return self.dist_test_dir / build_mod.MOD_NAME


def strict_known_issues_from(values=(), env: dict | None = None) -> frozenset:
    """Merge ``--strict-known-issue`` values with ``WAW_STRICT_KNOWN_ISSUES`` (comma separated)."""
    env = os.environ if env is None else env
    raw = list(values) + [v for v in env.get("WAW_STRICT_KNOWN_ISSUES", "").split(",")]
    out = set()
    for value in raw:
        value = value.strip()
        if not value:
            continue
        out.add(value if value == "all" or value.startswith("#") else f"#{value}")
    return frozenset(out)


def wait_rendered(display: str, window, probe_path: Path, timeout_s: float, min_variance: float) -> float:
    """Block until the client centre shows real pixels (maps fade in from black after spawn).

    Grabs a 320x180 centre crop (cheap to decode) until its luma variance exceeds
    ``min_variance``; returns the last variance. Raises ScenarioFailure on timeout.
    """
    from waw_harness import capture

    (x, y), (w, h) = window.client_origin, window.client_size
    region = (x + w // 2 - 160, y + h // 2 - 90, 320, 180)
    deadline = time.monotonic() + timeout_s
    variance = 0.0
    try:
        while True:
            frame = capture.capture_frame(display, probe_path, label="render_probe", region=region)
            variance = capture.region_variance(capture.read_png(frame.path))
            if variance >= min_variance:
                return variance
            if time.monotonic() >= deadline:
                raise ScenarioFailure(f"Client area still blank after {timeout_s:.0f}s (luma variance {variance:.1f})")
            time.sleep(0.5)
    finally:
        probe_path.unlink(missing_ok=True)


def _boot(session, spec: Scenario, config: RunnerConfig, audit=None):
    from waw_harness import bridge as bridge_mod
    from waw_harness import frontend, playerbot

    appdata = session.appdata
    dvars = (*bridge_mod.BRIDGE_BOOT_DVARS, *spec.dvars)
    extra_args = bridge_mod.launch_args()
    if spec.frontend_boot:
        # WaW 1.7 truncates long native command lines. Put only the exact
        # audited safe defaults in a separately verified boot cfg.
        audit.defaults_cfg = True
        dvars = (*bridge_mod.BRIDGE_BOOT_DVARS, *frontend.FRONTEND_DVARS)
        extra_args = playerbot.frontend_launch_args()
        audit.boot(spec, dvars, extra_args)

    def install() -> None:
        binds_src = config.dist_test_dir / bridge_mod.BINDS_CFG_NAME
        if audit is not None:
            bridge_mod.install_binds(appdata, binds_src, frontend_defaults=playerbot.frontend_defaults_text())
            audit.config(appdata, binds_src)
            audit.record("launch_preflight", expected_dist=str(config.test_artifacts))
        else:
            bridge_mod.install_binds(appdata, binds_src)

    session.launch(
        "" if spec.frontend_boot else spec.map_name,
        dvars,
        ready=(lambda tail: bool(frontend.parse_menu_beacons(tail.text))) if spec.frontend_boot
        else (lambda tail: tail.first_since(0, "BZT", "READY")),
        launch_cmd=spec.launch_cmd,
        extra_args=extra_args,
        timeout_s=spec.boot_timeout_s,
        before_launch=install,
        expected_dist=config.test_artifacts,
        **({"launch_audit": audit} if audit is not None else {}),
    )


def _attach(session, config: RunnerConfig):
    from waw_harness import bridge as bridge_mod
    from waw_harness import input as input_mod

    xin = input_mod.XInput(session.display_name)
    deadline = time.monotonic() + config.window_timeout_s
    window = None
    while window is None and time.monotonic() < deadline:
        window = xin.find_game_window()
        if window is None:
            time.sleep(0.25)
    if window is None:
        xin.close()
        raise ScenarioFailure("CoDWaW window not found on the scenario display")

    def press(key: str) -> None:
        xin.focus(window)
        xin.press(key)

    return xin, window, bridge_mod.Bridge(session.appdata, session.tail, press)


def _attempt_bundle(spec: Scenario, config: RunnerConfig):
    from waw_harness import evidence

    if spec.frontend_boot:
        # A setup failure and its retry can occur in the same wall-clock second.
        run_id = f"{evidence.default_run_id()}-{uuid.uuid4().hex[:12]}"
        return evidence.EvidenceBundle(spec.id, config.log_root, run_id=run_id)
    return evidence.EvidenceBundle(spec.id, config.log_root)


def _guided_launch(bundle, config, audit, *, diagnostic=False):
    from waw_harness.playerbot_combat import AimSettings, GuidedCombatConfig
    from waw_harness.playerbot_recorder import save_json

    configuration = config.player_guidance if not diagnostic else None
    if configuration is None and not diagnostic:
        return None
    settings = AimSettings() if diagnostic else configuration.settings
    guidance = settings.provenance(None)
    try:
        if diagnostic:
            configuration = GuidedCombatConfig(Path(os.environ["WAW_COMBAT_CALIBRATION_ROOT"]), settings)
        guidance = configuration.provenance(config.dist_test_dir)
    finally:
        bundle.meta["guidance"] = guidance
        save_json(bundle.ensure() / "guided-launch.json", guidance)
        if audit is not None:
            audit.record("guided_launch", **guidance)
    return guidance


def _infrastructure_failure(loaded: LoadedScenario, config: RunnerConfig, exc: Exception, out) -> ScenarioOutcome:
    bundle = _attempt_bundle(loaded.spec, config)
    if loaded.spec.frontend_boot:
        from waw_harness.playerbot import AttemptAudit

        audit = AttemptAudit(incomplete=True)
        try:
            _guided_launch(bundle, config, audit)
        except Exception as guidance_error:
            bundle.errors.append(f"Guided calibration: {guidance_error}")
        audit.record("missing", source="session", reason=str(exc))
        bundle.meta["integrity"] = audit.report()
    elif loaded.spec.guided_diagnostic:
        try:
            _guided_launch(bundle, config, None, diagnostic=True)
        except Exception as guidance_error:
            bundle.errors.append(f"Guided calibration: {guidance_error}")
    bundle.errors.append(f"session could not open: {type(exc).__name__}: {exc}")
    bundle.finalize()
    out(f"    [FAIL] {loaded.spec.id}: {bundle.errors[0]}")
    return ScenarioOutcome(loaded.spec.id, False, 0.0, bundle.dir, list(bundle.errors))


def run_selected(
    selected: Sequence[LoadedScenario],
    config: RunnerConfig,
    *,
    session_factory: Callable | None = None,
    out=print,
    coop_settings: dict | None = None,
) -> list[ScenarioOutcome]:
    from waw_harness import session as session_mod
    from waw_harness import bridge as bridge_mod
    from waw_harness import playerbot

    make_session = session_factory or (
        lambda: session_mod.EngineSession(
            role="host", prefix=config.prefix, proton=config.proton,
            steam_root=config.steam_root, steam_game=config.steam_game,
        )
    )
    outcomes: list[ScenarioOutcome] = []
    for group in group_by_boot([loaded for loaded in selected if not loaded.spec.requires_peer or loaded.spec.frontend_boot]):
        session = make_session()
        attached = None
        try:
            try:
                session.open()
            except Exception as exc:  # noqa: BLE001 - no display or prefix: this group fails, the rest still runs
                outcomes.extend(_infrastructure_failure(loaded, config, exc, out) for loaded in group)
                continue
            for loaded in group:
                spec = loaded.spec
                bundle = _attempt_bundle(spec, config)
                bundle.meta = {
                    "title": spec.title, "map": spec.map_name, "tiers": list(spec.tiers),
                    "dvars": [list(d) for d in spec.dvars], "source": str(loaded.path.relative_to(REPO_ROOT))
                    if loaded.path.is_relative_to(REPO_ROOT) else str(loaded.path),
                }
                out(f"--> Scenario {spec.id} on {spec.map_name}")
                t0 = time.monotonic()
                audit = playerbot.AttemptAudit() if spec.frontend_boot else None
                frontend_ready = False
                audit_generation = None
                revoke_ports = None
                guided = None
                guidance = None
                start_cursor = 0
                try:
                    if audit is not None:
                        guidance = _guided_launch(bundle, config, audit)
                    elif spec.guided_diagnostic:
                        guidance = _guided_launch(bundle, config, None, diagnostic=True)
                    session.tail.poll()
                    start_cursor = session.tail.cursor()
                    if audit is not None and (attached is not None or session.alive()):
                        audit.reject("launch", spec.id, "attempt would reuse an existing engine")
                    if attached is None or not session.alive():
                        start_cursor = 0  # retain the fresh log even if window setup or rendering fails
                        with bundle.step("boot") as boot_step:
                            if audit is None:
                                _boot(session, spec, config)
                            else:
                                _boot(session, spec, config, audit)
                                audit_generation = session.tail.generation
                            attached = _attach(session, config)
                            render_timeout_s = config.render_timeout_s if spec.render_timeout_s is None else spec.render_timeout_s
                            if config.render_timeout_s > 0 and render_timeout_s > 0:
                                boot_step.data["render_variance"] = round(wait_rendered(
                                    session.display_name, attached[1], bundle.ensure() / ".render_probe.png",
                                    render_timeout_s, config.render_min_variance,
                                ), 1)
                            if audit is not None:
                                frontend_ready = True
                        bundle.meta["launch_count"] = session.launch_count
                    else:
                        bundle.meta["reused_boot"] = True
                    xin, window, bridge = attached
                    bundle.meta["window"] = {"origin": list(window.client_origin), "size": list(window.client_size)}
                    ctx = ScenarioContext(
                        spec, session, bridge, xin, window, bundle,
                        config.dist_test_dir / "menu_rects.json", start_cursor=start_cursor,
                        strict_known_issues=config.strict_known_issues,
                    )
                    if audit is None:
                        loaded.run(ctx)
                    else:
                        bridge.audit = audit
                        if guidance is not None:
                            from waw_harness.playerbot_combat import GuidedGameCombat
                            guided = GuidedGameCombat.deferred(ctx, config.player_guidance, guidance)
                        player, observer, revoke_ports = playerbot.ports(ctx, audit, config.player_hud_reader,
                                                                        combat=guided)
                        loaded.run(player, observer)
                    session.tail.poll()
                    fatal = session.tail.fatal_errors(start_cursor)
                    bundle.check("no_fatal_engine_errors", not fatal, "; ".join(fatal))
                    elapsed_s = time.monotonic() - t0
                    bundle.check(
                        "within_scenario_timeout",
                        elapsed_s <= spec.timeout_s,
                        f"elapsed={elapsed_s:.1f}s timeout={spec.timeout_s:.1f}s",
                    )
                except Exception as exc:  # noqa: BLE001 - record and reboot
                    bundle.errors.append(f"{type(exc).__name__}: {exc}")
                    bundle.meta["traceback"] = traceback.format_exc()
                if audit is not None:
                    try:
                        try:
                            if revoke_ports is not None:
                                revoke_ports()
                            if attached is not None:
                                input_owner, attached = attached[0], None
                                input_owner.close()
                        finally:
                            session.stop_game()
                    except Exception as exc:
                        audit.missing("teardown", str(exc))
                        bundle.errors.append(f"Restricted attempt teardown: {exc}")
                if session.build_redeploy is not None:
                    bundle.meta["test_build_redeploy"] = session.build_redeploy
                session.tail.poll()
                if guided is not None:
                    from waw_harness.playerbot_combat import COMBAT_EVIDENCE_EVENTS, summarize_combat
                    from waw_harness.playerbot_recorder import save_json

                    events = [dict(e.fields, event_type=e.event_type, source_offset=e.offset, epoch=e.epoch)
                              for e in session.tail.events_since(start_cursor, family="BZT")
                              if e.event_type in COMBAT_EVIDENCE_EVENTS]
                    try:
                        report = summarize_combat(guided.track, events, console_text=session.tail.text)
                    except (ValueError, TypeError, KeyError) as exc:
                        report = {"error": str(exc)}
                        audit.missing("combat metrics", str(exc))
                        bundle.errors.append(f"Guided combat evidence: {exc}")
                    bundle.meta["combat_report"] = report
                    save_json(bundle.ensure() / "combat-private.json",
                              {"samples": guided.track, "events": events, "report": report})
                if audit is not None:
                    if frontend_ready:
                        try:
                            audit.config(session.appdata, session.appdata / "main" / bridge_mod.BINDS_CFG_NAME, final=True)
                        except playerbot.IntegrityError:
                            pass
                    audit.effective(session.tail, frontend_ready=frontend_ready, generation=audit_generation)
                    integrity = audit.report()
                    bundle.meta["integrity"] = integrity
                    if integrity["eligibility"] != "eligible":
                        bundle.errors.append("Restricted attempt integrity: " + integrity["eligibility"])
                passed = bundle.passed
                bundle.finalize(log_text=session.tail.slice(start_cursor), dvars=session.tail.dvar_snapshot())
                outcomes.append(ScenarioOutcome(spec.id, passed, time.monotonic() - t0, bundle.dir, list(bundle.errors)))
                out(f"    [{'PASS' if passed else 'FAIL'}] {spec.id} in {time.monotonic() - t0:.1f}s -> {bundle.dir}")
                for err in bundle.errors:
                    out(f"      {err}")
                for known in bundle.known_issues:
                    out(f"      [{known['state'].upper()}] {known['label']} ({known['known_issue']}): {known['detail']}")
                if audit is None and (not passed or spec.fresh_boot):
                    if attached is not None:
                        attached[0].close()
                        attached = None
                    session.stop_game()
        finally:
            try:
                if attached is not None:
                    attached[0].close()
            finally:
                try:
                    if session.owns_prefix:
                        bridge_mod.remove_bridge_files(session.appdata)
                finally:
                    session.close()
    from waw_harness import coop

    for loaded in selected:
        if loaded.spec.requires_peer and not loaded.spec.frontend_boot:
            outcome = coop.run_scenario(loaded, config, coop_settings)
            outcomes.append(outcome)
            out(f"    [{outcome.status}] {outcome.scenario_id} -> {outcome.bundle_dir}")
            for detail in outcome.errors or ([outcome.blocked_reason] if outcome.blocked_reason else []):
                out(f"      {detail}")
    return outcomes


# --------------------------------------------------------------------------------------
# Retries and the run summary (report schema v2 building blocks)
# --------------------------------------------------------------------------------------

RUN_SUMMARY_SCHEMA = 1
RETRIES_BY_TIER = {"nightly": 1}  # PR and single-scenario runs never hide a first failure


def run_with_retries(
    selected: Sequence[LoadedScenario], run: Callable[[Sequence[LoadedScenario]], list[ScenarioOutcome]],
    *, retries: int = 0, out=print,
) -> list[ScenarioOutcome]:
    """Run ``selected``, then re-run only the failures up to ``retries`` times on fresh boots.

    A scenario that fails and then passes is ``FLAKY``: it does not fail the run, but every
    attempt stays in the outcome (``earlier``) and in the report's flake accounting.
    """
    by_id = {o.scenario_id: o for o in run(selected)}
    for attempt in range(1, retries + 1):
        failed = [s for s in selected if by_id[s.spec.id].status == "FAIL"]
        if not failed:
            break
        out(f"--> Flake retry {attempt}/{retries}: {', '.join(s.spec.id for s in failed)}")
        for outcome in run(failed):
            previous = by_id[outcome.scenario_id]
            by_id[outcome.scenario_id] = replace(outcome, earlier=(*previous.earlier, replace(previous, earlier=())))
    return [by_id[s.spec.id] for s in selected]


def _bundle_report(bundle_dir: Path) -> dict:
    import json

    try:
        return json.loads((Path(bundle_dir) / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def outcome_summary(outcome: ScenarioOutcome, spec: Scenario) -> dict:
    """One scenario's steps, checks, and artifact paths for the gate's JSON report."""
    report = _bundle_report(outcome.bundle_dir)
    bundle = Path(outcome.bundle_dir)
    artifacts = {
        name: str(bundle / filename)
        for name, filename in (("report", "report.json"), ("console_log", "console.log"),
                               ("dvars", "dvars.json"), ("contact_sheet", "contact_sheet.html"))
        if (bundle / filename).is_file()
    }
    for role, rel in report.get("meta", {}).get("roles", {}).items():
        artifacts[f"{role}_bundle"] = str(bundle / rel)
    checks = report.get("checks", [])
    return {
        "id": outcome.scenario_id,
        "title": spec.title,
        "map": spec.map_name,
        "tiers": list(spec.tiers),
        "requires_peer": spec.requires_peer,
        "status": outcome.status,
        "attempts": len(outcome.earlier) + 1,
        "duration_s": round(outcome.duration_s, 3),
        "blocked_reason": outcome.blocked_reason or None,
        "errors": list(outcome.errors),
        "steps": [{k: step.get(k) for k in ("index", "name", "status", "duration_s")} for step in report.get("steps", [])],
        "checks": {"total": len(checks), "failed": sum(1 for c in checks if not c.get("ok"))},
        "known_issues": [
            {k: c.get(k) for k in ("label", "known_issue", "state")} for c in report.get("known_issues", [])
        ],
        "frames": len(report.get("frames", [])),
        "artifacts": artifacts,
        "bundle_dir": str(bundle),
        "earlier_attempts": [
            {"errors": list(o.errors), "duration_s": round(o.duration_s, 3), "bundle_dir": str(o.bundle_dir)}
            for o in outcome.earlier
        ],
    }


def run_summary(
    outcomes: Sequence[ScenarioOutcome], registry: dict[str, LoadedScenario], *, tier: str | None, retries: int,
) -> dict:
    """The document ``run_scenarios.py`` writes and ``verify_e2e.py`` folds into report schema v2."""
    by_status = lambda status: [o.scenario_id for o in outcomes if o.status == status]  # noqa: E731
    return {
        "schema_version": RUN_SUMMARY_SCHEMA,
        "tier": tier,
        "counts": {
            "total": len(outcomes), "passed": len(by_status("PASS")), "flaky": len(by_status("FLAKY")),
            "failed": len(by_status("FAIL")), "blocked": len(by_status("BLOCKED")),
        },
        "blocked": [{"id": o.scenario_id, "reason": o.blocked_reason} for o in outcomes if o.blocked_reason],
        "flake_quarantine": {
            "max_retries": retries,
            "retried": [o.scenario_id for o in outcomes if o.earlier],
            "flaky": by_status("FLAKY"),
            "hard_failed": by_status("FAIL"),
            "extra_attempts": sum(len(o.earlier) for o in outcomes),
        },
        "scenarios": [outcome_summary(o, registry[o.scenario_id].spec) for o in outcomes],
    }
