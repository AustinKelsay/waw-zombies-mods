"""Restricted frontend attempt ports and integrity audit.

The Player is trusted Python code, not a sandbox for untrusted code. Its supported
interface has no harness handles. The observer and gameplay sink share one input
owner; the observer can only request enumerated probes.
"""
from __future__ import annotations

import math
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from typing import TYPE_CHECKING, Callable, Mapping

if TYPE_CHECKING:
    from waw_harness.playerbot_observer import ProbeSample

from waw_harness import bridge, frontend


class IntegrityError(RuntimeError):
    pass


# The longest single gameplay action act() accepts. Every longer back/forward hold must be split into pieces
# before it reaches the port (playerbot_retrace does this for the inverse of a walk; #289 take 4 crashed here).
ACTION_MAX_S = 0.5


def action_duration_ok(duration_s) -> bool:
    """True for a finite duration in (0, ACTION_MAX_S]; the only test act() applies to a duration."""
    return isinstance(duration_s, (int, float)) and math.isfinite(duration_s) and 0 < duration_s <= ACTION_MAX_S


# Ordinary bindings, not console, scripting, or menu shortcuts.
NORMAL_BINDINGS = frozenset({
    "+scores", "togglemenu", "+gostand", "+moveleft", "+moveright",
    "+forward", "+back", "gocrouch", "goprone", "+leanleft", "+leanright",
    "+activate", "+frag", "+smoke", "+speed_throw", "+attack", "+reload",
    "+melee", "+breath_sprint", "+talk", "chatmodepublic", "chatmodeteam",
    "weapnext", "weapprev", "+actionslot 1", "+actionslot 2", "+actionslot 3",
    "+actionslot 4", "pause", "screenshotjpeg", "toggleads", "+toggleads",
    "+stance", "+speed", "toggleconsole", "acceptinvitation",
})
# The console binding itself is not a state mutation, but the Player never
# receives its key. Any binding reachable through the Player's keys must
# match the intended control (checked below).
KEY_ACTIONS = {
    "forward": ("w", "+forward"), "back": ("s", "+back"),
    "left": ("a", "+moveleft"), "right": ("d", "+moveright"),
    "use": ("f", "+activate"), "reload": ("r", "+reload"),
    "switch": ("1", "weapnext"),
    "melee": ("v", "+melee"), "sprint": ("Shift_L", "+breath_sprint"),
    "jump": ("space", "+gostand"), "crouch": ("c", "gocrouch"),
    "menu_accept": ("Return", None), "menu_back": ("Escape", "togglemenu"),
    "menu_up": ("Up", None), "menu_down": ("Down", None),
    "menu_left": ("Left", None), "menu_right": ("Right", None),
}
ROUTE_PHASES = frozenset({"menu", "navigation", "recovery", "price", "crossing", "station", "paused"})
FRESH_FRAME_S = .5
# A held wall purchase (#253) is bounded here; the observed debit ends it earlier.
HOLD_USE_MAX_S = 2.5
KEY_BINDINGS = {key.lower(): value for key, value in KEY_ACTIONS.values()}
KEY_BINDINGS.update({"shift": "+breath_sprint", "escape": "togglemenu",
                     "mouse1": "+attack"})
TEST_PREFIXES = ("bz_test_", "gauntlet_test_", "bzt_")
PRIVILEGED_DEFAULTS = {
    "sv_cheats": "0", "developer": "0", "developer_script": "0",
    "timescale": "1", "g_speed": "190", "g_gravity": "800",
    "ai_disable": "0", "notarget": "0", "god": "0",
    "zombie_health": "0", "weak_zombies": "0",
    "player_sustainammo": "0", "g_infiniteammo": "0", "ai_zombie_health": "0",
    "cheat_points": "0", "cheat_items_set1": "0", "cheat_items_set2": "0",
    "cg_thirdperson": "0", "r_fullbright": "0", "com_timescale": "1",
}
BOOT_DVARS = dict((*bridge.BRIDGE_BOOT_DVARS, *frontend.FRONTEND_DVARS))


# The release seam returns these defaults when no test override is supplied.
# Explicitly register them on the test launch so the effective values appear in
# console.log. A missing value cannot be mistaken for proof of its default.
TEST_DEFAULTS = dict.fromkeys((
    "gauntlet_test_force_coop", "gauntlet_test_target_round", "gauntlet_test_banner_delay",
    "gauntlet_test_prep_duration", "gauntlet_test_autoclear", "gauntlet_test_stage_span",
    "gauntlet_test_summary_delay", "gauntlet_test_force_wipe", "gauntlet_test_wipe_round",
    "bz_test_selftest", "bz_test_p2_selftest", "bz_test_p3_selftest", "bz_test_coop_selftest",
    "bz_test_companion_fire_log", "bz_test_gauntlet_seed", "bz_test_visual_tour",
    "bz_test_visual_inspect", "bzt_menu_lab",
), "0")
TEST_DEFAULTS.update(dict.fromkeys((
    "gauntlet_test_cycle_order", "gauntlet_test_next_cycle_order", "gauntlet_test_grant_perks",
), ""))
EFFECTIVE_DEFAULTS = {
    **TEST_DEFAULTS,
    **{key: PRIVILEGED_DEFAULTS[key] for key in
       ("sv_cheats", "developer", "developer_script", "timescale",
        "cheat_points", "cheat_items_set1", "cheat_items_set2")},
}
REQUIRED_EFFECTIVE = {"bzt_agent": "1", **EFFECTIVE_DEFAULTS}
# Recognized archived stock server/UI preferences. Other privileged-looking
# archived dvars need an explicit policy before an attempt can be eligible.
STOCK_PREFERENCES = frozenset("""
ai_badpathspam ai_corpsecount g_allowvote g_antilag g_banips g_cloneplayermaxvelocity
g_deadchat g_deathdelay g_dropforwardspeed g_drophorzspeedrand g_dropupspeedbase
g_dropupspeedrand g_log g_logsync g_oldvoting g_playercollisionejectspeed g_redcrosshairs
g_usegear g_useholdspawndelay g_voicechattalkingduration g_voteabstainweight
sv_allowdownload sv_floodprotect sv_hostbandwidthminimumperplayer sv_hostname
sv_lastsavecommitedtodevice sv_lastsavegame sv_maxclients sv_maxping sv_maxrate sv_minping
sv_netcull_animcmdsize_threshold sv_netcull_msgsize_threshold sv_reconnectlimit
sv_useanimacks sv_useanimculling sv_voice
""".split())
PRIVILEGED_PREFIXES = ("cheat_", "player_", "zombie_", "jump_", "ai_", "g_", "sv_", "scr_")


# WaW 1.7 serializes this exact stock console-channel line when it writes
# config.cfg on shutdown. It is not a gameplay command. Do not accept
# arbitrary channel changes or any other compound command.
STOCK_CONSOLE_SERIALIZATION = (
    "con_hidechannel *; con_showchannel dontfilter error gamenotify boldgame subtitle obituary "
    "logfile_only console_only gfx sound files devgui profile ui client server system playerweap "
    "ai anim physics fx leaderboards parserscript script coopinfo"
)


def same_value(value: str, default: str) -> bool:
    if value == default:
        return True
    try:
        return float(value) == float(default)
    except ValueError:
        return False


def frontend_defaults_text():
    """Exact safe boot defaults for WaW's bounded native command line."""
    # The first set can register a mod-owned external dvar silently; the
    # repeated identical set must leave its actual value in console.log.
    return "".join(f'set {name} "{value}"\n' * 2 for name, value in EFFECTIVE_DEFAULTS.items())


def frontend_launch_args():
    return (*bridge.launch_args(), "+exec", bridge.FRONTEND_DEFAULTS_CFG_NAME)


@dataclass
class AttemptAudit:
    started: float = field(default_factory=time.monotonic)
    records: list[dict] = field(default_factory=list)
    contaminated: bool = False
    incomplete: bool = False
    active_profile: str | None = None
    defaults_cfg: bool = False
    # Test-profile invulnerability aid (#252). Declared from the pre-boot launch record only.
    aid: dict | None = None

    def record(self, kind: str, **fields) -> None:
        self.records.append({"t_ms": round((time.monotonic() - self.started) * 1000),
                             "kind": kind, **fields})

    def missing(self, source: str, reason: str, **fields):
        self.incomplete = True
        self.record("missing", source=source, reason=reason, **fields)

    def reject(self, source: str, requested, reason: str, *, missing: bool = False):
        self.record("rejected", source=source, requested=requested, reason=reason)
        if missing:
            self.incomplete = True
        else:
            self.contaminated = True
        raise IntegrityError(f"{source}: {reason}: {requested!r}")

    def declare_aid(self, *, launch: dict, launch_sha256: str) -> None:
        """Declare the test-profile aid from the launch record written before the game boots.

        Only a launch record with ``invulnerability: true`` and ``aim_source: engine_guided`` qualifies,
        and only before any bridge traffic, so the aid is never a mid-take edit.
        """
        if self.aid is not None:
            raise IntegrityError("aid already declared")
        if any(r["kind"].startswith("bridge_") for r in self.records):
            self.reject("aid", bridge.AID_COMMAND, "aid must be declared before bridge traffic")
        if (not isinstance(launch, dict) or launch.get("invulnerability") is not True
                or launch.get("aim_source") != "engine_guided"):
            self.reject("aid", bridge.AID_COMMAND, "launch record does not declare the invulnerability aid")
        self.aid = {"command": bridge.AID_COMMAND, "launch_sha256": launch_sha256}
        self.record("aid_declared", command=bridge.AID_COMMAND, invulnerability=True,
                    aim_source="engine_guided", launch_sha256=launch_sha256)

    def report(self) -> dict:
        if self.contaminated:
            eligibility = "contaminated"
        elif self.incomplete:
            eligibility = "unauditable"
        elif self.aid is not None and not any(r["kind"] == "bridge_reply" and r.get("owner") == bridge.AID_OWNER
                                              for r in self.records):
            # Declared but the engine never confirmed the aid: nothing proves the take was aided.
            eligibility = "unauditable"
        elif self.aid is not None:
            # A declared, test-profile-only aid: a diagnostic that can never earn ordinary credit.
            eligibility = "aided"
        else:
            eligibility = "eligible"
        return {"eligibility": eligibility, "records": self.records}

    def check_dvar(self, name: str, value: str, source: str, *, boot: bool = False):
        key, value = name.lower(), value.strip('"').lower()
        if key in BOOT_DVARS:
            if (boot or key == "bzt_agent") and value != BOOT_DVARS[key]:
                self.reject(source, [name, value], "reserved boot dvar")
        elif key in TEST_DEFAULTS:
            if not same_value(value, TEST_DEFAULTS[key]):
                self.reject(source, [name, value], "non-default test override")
        elif key.startswith(TEST_PREFIXES):
            self.reject(source, [name, value], "unknown test dvar")
        elif key in PRIVILEGED_DEFAULTS:
            if not same_value(value, PRIVILEGED_DEFAULTS[key]):
                self.reject(source, [name, value], "non-default privileged setting")

    def boot(self, spec, dvars, extra_args):
        self.record("boot_requested", map=spec.map_name, launch_cmd=spec.launch_cmd,
                    dvars=list(dvars), extra_args=list(extra_args))
        if spec.launch_cmd or spec.requires_peer:
            self.reject("launch", spec.launch_cmd, "restricted Solo frontend only")
        if extra_args != (frontend_launch_args() if self.defaults_cfg else bridge.launch_args()):
            self.reject("launch", extra_args, "unexpected launch arguments")
        for name, value in spec.dvars:
            if name.lower() not in EFFECTIVE_DEFAULTS:
                self.reject("launch", [name, value], "settings must be selected in the frontend")
            self.check_dvar(name, value, "launch", boot=True)
        for name, value in dvars:
            self.check_dvar(name, value, "launch", boot=True)

    def argv(self, argv: list[str], *, attempt: int) -> None:
        """Validate the actual engine command immediately before every process launch."""
        from build_mod import MOD_NAME

        self.record("launch_argv_requested", argv=argv, attempt=attempt)
        from waw_harness.session import FS_HOMEPATH

        base = {"fs_homepath", "fs_game", "logfile", "r_fullscreen", "r_mode",
                "com_introPlayed", "vid_xpos", "vid_ypos"}
        settings = {}
        execs = []
        args = iter(argv[3:])
        for argument in args:
            if argument == "+set":
                name, value = next(args, None), next(args, None)
                if name is None or value is None:
                    self.reject("argv", argv, "incomplete set")
                if name not in base and name not in BOOT_DVARS and name not in EFFECTIVE_DEFAULTS:
                    self.reject("argv", [name, value], "unexpected launch dvar")
                if name in settings:
                    self.reject("argv", [name, value], "duplicate launch dvar")
                settings[name] = value
                self.check_dvar(name, value, "argv", boot=True)
            elif argument == "+exec":
                execs.append(next(args, None))
            else:
                self.reject("argv", argv, "unexpected launch command")
        expected_execs = [bridge.BINDS_CFG_NAME]
        if self.defaults_cfg:
            expected_execs.append(bridge.FRONTEND_DEFAULTS_CFG_NAME)
        if (settings.get("fs_game") != f"mods/{MOD_NAME}" or settings.get("logfile") != "2"
                or settings.get("fs_homepath") != FS_HOMEPATH or execs != expected_execs):
            self.reject("argv", argv, "expected test mod with logging")
        required = BOOT_DVARS if self.defaults_cfg else {**BOOT_DVARS, **EFFECTIVE_DEFAULTS}
        if any(name not in settings or not same_value(settings[name], value)
               for name, value in required.items()):
            self.reject("argv", argv, "required frontend dvars missing")
        self.record("launch_executed", argv=argv, attempt=attempt)

    def inspect_config(self, path: Path, *, final: bool = False) -> dict[str, str]:
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            self.reject(str(path), str(exc), "config unavailable", missing=True)
        return self.inspect_config_text(raw, str(path), final=final)

    def inspect_config_text(self, raw: str, source: str, *, final: bool = False) -> dict[str, str]:
        """Use the same policy for a temporary clean playtest config and its audit."""
        self.record("config", source=source, text=raw)
        bindings = {}
        for line in raw.splitlines():
            if not line.strip() or line.lstrip().startswith("//"):
                continue
            if final and line.strip() == STOCK_CONSOLE_SERIALIZATION:
                continue
            try:
                parts = shlex.split(line, comments=False, posix=True)
            except ValueError:
                self.reject(source, line, "unparseable config")
            command = parts[0].lower()
            if command in {"set", "seta", "setu", "sets"} and len(parts) == 3:
                if any(c in parts[1] + parts[2] for c in ";\n\r"):
                    self.reject(source, line, "compound config command")
                self.check_dvar(parts[1], parts[2], source, boot=not final or parts[1].lower() in {"bzt_cmd", "bzt_nonce", "bzt_seq"})
                key, value = parts[1].lower(), parts[2].lower()
                if key.startswith(("ai_debug", "ai_show")) and not same_value(value, "0"):
                    self.reject(source, line, "non-default debug setting")
                elif (key.startswith(PRIVILEGED_PREFIXES) and key not in PRIVILEGED_DEFAULTS
                      and key not in STOCK_PREFERENCES and not key.startswith(("ai_debug", "ai_show"))):
                    self.reject(source, line, "unknown privileged setting")
            elif command == "bind" and len(parts) == 3:
                key, action = parts[1].lower(), parts[2].lower()
                bindings[key] = action
                if key == "f11" and action == "exec bzt_next.cfg":
                    continue
                if action not in NORMAL_BINDINGS or (key in KEY_BINDINGS and action != KEY_BINDINGS[key]):
                    self.reject(source, line, "non-gameplay or mismatched binding")
            elif command == "unbindall" and len(parts) == 1:
                bindings.clear()
            elif command != "unbindallaxis" or len(parts) != 1:
                self.reject(source, line, "unknown config command")
        return bindings

    def config(self, appdata: Path, binds_src: Path, *, final: bool = False) -> None:
        profiles = appdata / "players" / "profiles"
        try:
            active = (profiles / "active.txt").read_text().strip()
        except OSError as exc:
            self.reject("active profile", str(exc), "active profile unavailable", missing=True)
        if not active or active in {".", ".."} or Path(active).name != active:
            self.reject("active profile", active, "invalid active profile", missing=True)
        if final and active != self.active_profile:
            self.reject("active profile", active, "profile changed during attempt")
        self.active_profile = active
        profile = profiles / active
        paths = [profile / "config.cfg"]
        # Audit any other automatically loaded cfg, not arbitrary unused custom scripts.
        from build_mod import MOD_NAME
        for root in (profile, appdata / "main", appdata / "mods" / MOD_NAME):
            for name in ("config.cfg", "config_mp.cfg", "autoexec.cfg"):
                path = root / name
                if path.is_file() and path not in paths:
                    paths.append(path)
        for path in paths:
            bindings = self.inspect_config(path, final=final)
            if path == profile / "config.cfg":
                required = {key: value for key, value in KEY_BINDINGS.items()
                            if value is not None and key != "shift_l"}
                missing = [key for key, value in required.items()
                           if bindings.get(key) != value]
                if missing:
                    self.reject(str(path), missing, "canonical gameplay bindings not witnessed", missing=True)
        try:
            text = binds_src.read_text(encoding="ascii") if final or binds_src.is_file() else bridge.binds_cfg_text()
        except (OSError, UnicodeError) as exc:
            self.reject("bridge binds", str(exc), "unreadable binds", missing=True)
        if text != bridge.binds_cfg_text():
            self.reject("bridge binds", text, "unexpected bridge bind contents")
        self.record("bridge_binds", text=text)
        if self.defaults_cfg:
            setup = appdata / "main" / bridge.FRONTEND_DEFAULTS_CFG_NAME
            try:
                text = setup.read_text(encoding="ascii")
            except (OSError, UnicodeError) as exc:
                self.reject(str(setup), str(exc), "frontend defaults unavailable", missing=True)
            if text != frontend_defaults_text():
                self.reject(str(setup), text, "unexpected frontend defaults")
            self.record("frontend_defaults", source=str(setup), text=text)

    def check_command(self, requested: str, *, owner: str = "observer") -> str:
        self.record("bridge_requested", requested=requested, owner=owner)
        try:
            cmd = bridge.validate_command(requested, owner=owner)
        except bridge.BridgeError as exc:
            self.reject(owner, requested, str(exc))
        if owner == "combat":
            return cmd
        if owner == bridge.AID_OWNER:
            if self.aid is None:
                self.reject("aid", requested, "aid was not declared before boot")
            return cmd
        action = bridge.command_action(cmd)
        if cmd.startswith("p1 ") or action.split()[0].lower() != "probe":
            self.reject("observer", requested, "only Solo read-only probes are allowed")
        return cmd

    def inspect_log(self, tail):
        dispatched = [r for r in self.records if r["kind"] == "bridge_dispatch"]
        known_commands = {r["cmd"].lower() for r in dispatched} | {"none"}
        known_seqs = {str(r["seq"]) for r in dispatched} | {"0"}
        known_nonces = {r["nonce"].lower() for r in dispatched} | {"boot"}
        for change in tail.dvars:
            source = f"console.log:{change.offset}"
            value = change.value.strip('"').lower()
            try:
                known = {"bzt_cmd": known_commands, "bzt_seq": known_seqs,
                         "bzt_nonce": known_nonces}.get(change.name.lower())
                if known is not None and value not in known:
                    self.reject(source, [change.name, change.value], "unrequested bridge mutation")
                self.check_dvar(change.name, change.value, f"console.log:{change.offset}")
            except IntegrityError:
                # Retain every offending change, even when later restored.
                continue
        sent_nonces = {(str(r["seq"]), r["nonce"]) for r in dispatched}
        for event in tail.events:
            if event.family == "BZT" and event.event_type == "ACK":
                identity = (event.fields.get("seq"), event.fields.get("nonce"))
                if identity not in sent_nonces:
                    try:
                        self.reject(f"console.log:{event.offset}", event.raw, "unrequested bridge ACK")
                    except IntegrityError:
                        continue

    def effective(self, tail, *, frontend_ready: bool, generation: int | None):
        if not frontend_ready:
            self.missing("frontend", "no frontend readiness evidence")
        if frontend_ready and (generation != tail.generation or not frontend.parse_menu_beacons(tail.text)):
            self.missing("console.log", "frontend audit log lost or reset")
        if frontend_ready and not any(r["kind"] == "launch_executed" for r in self.records):
            self.missing("launch", "actual launch arguments missing")
        dispatched = {r["seq"] for r in self.records if r["kind"] == "bridge_dispatch"}
        replied = {r["seq"] for r in self.records if r["kind"] == "bridge_reply"}
        if dispatched - replied:
            self.missing("bridge", "unacknowledged dispatch", seqs=sorted(dispatched - replied))
        self.inspect_log(tail)
        snapshot = {key.lower(): value.strip('"').lower() for key, value in tail.dvar_snapshot().items()}
        if frontend_ready:
            from build_mod import MOD_NAME

            required = {**REQUIRED_EFFECTIVE, "fs_game": f"mods/{MOD_NAME}", "logfile": "2"}
            absent = [key for key in required if key not in snapshot]
            if absent:
                self.missing("console.log", "effective settings absent", dvars=absent)
            for key, expected in required.items():
                if key in snapshot and not same_value(snapshot[key], expected):
                    try:
                        self.reject("effective settings", [key, snapshot[key]], "non-default effective setting")
                    except IntegrityError:
                        pass
            log = tail.text.replace("\\", "/").lower()
            if not self.active_profile or f"execing profiles/{self.active_profile.lower()}/config.cfg " not in log:
                self.missing("console.log", "active profile load not witnessed")
            if f"execing {bridge.BINDS_CFG_NAME} " not in log:
                self.missing("console.log", "observer binds load not witnessed")
            if self.defaults_cfg and f"execing {bridge.FRONTEND_DEFAULTS_CFG_NAME} " not in log:
                self.missing("console.log", "frontend defaults load not witnessed")
        self.record("effective_dvars", values=tail.dvar_snapshot(),
                    frontend_ready=frontend_ready, generation=generation)

    def startup_retry(self, tail, attempt: int, reason: str):
        self.record("startup_retry", attempt=attempt, reason=reason, dvars=tail.dvar_snapshot())
        self.inspect_log(tail)


@dataclass(frozen=True)
class VisibleFrame:
    t_mono: float
    width: int
    height: int
    pixels: bytes
    channels: int
    hud: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class GameplayAction:
    name: str
    duration_s: float = 0.08
    point: tuple[int, int] | None = None


@dataclass(frozen=True)
class PlayerPort:
    frame: Callable[[], VisibleFrame]
    recent_actions: Callable[[], tuple[tuple[float, GameplayAction], ...]]
    act: Callable[[GameplayAction], None]
    set_phase: Callable[[str], None]
    combat_tick: Callable[[], None]
    maneuver_tick: Callable[[str], None]
    # Held Use for a wall purchase: holds until ``confirmed()`` or ``max_s``; returns the seconds held if confirmed, else None.
    hold_use: Callable[..., float | None] | None = None
    # One bounded look packet for the declared retrace (#252); the shared owner's envelope applies.
    look: Callable[[tuple[int, int]], tuple[int, int]] | None = None
    # Deliberate end of the named arc before an intentional no-look action (#319): a boundary, not a gap.
    end_maneuver: Callable[[str], None] | None = None


@dataclass(frozen=True)
class ObserverPort:
    # Private telemetry remains on the harness side, not the Player port.
    request: Callable[[str], Mapping[str, str]]
    # Bounded one-probe measurement, called only by the sole harness input
    # owner between dispatches. None means busy, unfocused or unobserved.
    measure: Callable[[str], ProbeSample | None] | None = None


def ports(ctx, audit: AttemptAudit, hud_reader=lambda frame: (), *, combat=None, frame_source=None,
          hold_pump=None) -> tuple[PlayerPort, ObserverPort, Callable[[], None]]:
    """Adapt the one attached input owner without exposing it to the Player."""
    from waw_harness import capture

    lock = RLock()
    recent = []
    frames = 0
    active = True
    phase = "menu"
    last_visible = None
    maneuver_cursor = None
    maneuver_name = None

    def ensure_active():
        if not active:
            raise IntegrityError("frontend attempt has ended")

    def revoke():
        nonlocal active
        with lock:
            active = False
            if combat is not None:
                combat.reset()
                ctx.input.release_all()

    def set_phase(next_phase: str):
        # A navigation/interaction phase is declared by the trusted visual
        # route reader. Never infer it from target samples or private probes.
        nonlocal phase, last_visible, maneuver_cursor
        with lock:
            ensure_active()
            if next_phase not in ROUTE_PHASES:
                audit.reject("gameplay", next_phase, "unknown route phase")
            if next_phase != phase or next_phase == "paused":
                if combat is not None:
                    combat.reset()
                ctx.input.release_all()
                audit.record("route_phase", previous=phase, phase=next_phase)
                phase = next_phase
                maneuver_cursor = None
                last_visible = None

    def end_maneuver(reason: str):
        """End the active named arc before an intentional no-look action (settle hold, step, Use)."""
        nonlocal maneuver_cursor
        with lock:
            ensure_active()
            if maneuver_cursor is not None:
                audit.record("route_idle", owner="navigation", reason=reason)
            maneuver_cursor = None

    def frame():
        nonlocal frames, last_visible
        from waw_harness.playerbot_motion import look_clock_pace

        with lock:
            ensure_active()
            last_visible = None
            frames += 1
            # The arc's look clock paces the loop, not the camera: a frame that arrives
            # late would push the next look packet a whole frame period late (#252 gaps).
            pace = look_clock_pace(maneuver_cursor, time.monotonic())
            if pace > 0:
                time.sleep(pace)
            if frame_source is None:
                grabbed = ctx.capture(f"player_pixels_{frames:06d}")
                image = capture.read_png(grabbed.path)
                visible = VisibleFrame(grabbed.t_mono, image.width, image.height, b"".join(image.rows), image.channels)
            else:
                visible = frame_source()
            last_visible = VisibleFrame(visible.t_mono, visible.width, visible.height, visible.pixels,
                                       visible.channels, tuple(hud_reader(visible)))
            return last_visible

    def fresh_and_focused(visible):
        return (active and visible is not None
                and 0 <= time.monotonic() - visible.t_mono < FRESH_FRAME_S
                and visible.channels in (3, 4) and visible.width > 0 and visible.height > 0
                and len(visible.pixels) == visible.width * visible.height * visible.channels
                and ctx.session.owns_prefix
                and ctx.input.is_focused(ctx.window))

    def navigation_allowed(visible, *, recovery=False):
        labels = dict(visible.hud) if visible else {}
        return ((phase == "navigation" or (recovery and phase == "recovery")) and fresh_and_focused(visible)
                and labels.get("menu_open") != "true"
                and labels.get("shop_prompt", "none") == "none")

    def combat_tick():
        """One bounded private gameplay QA tick; no state or target data returned."""
        nonlocal last_visible, maneuver_cursor
        with lock:
            ensure_active()
            visible = last_visible
            last_visible = None
            maneuver_cursor = None
            if combat is None:
                return
            def allowed():
                return navigation_allowed(visible)

            from waw_harness.playerbot_survival_mode import combat_arbitration_blocks
            owned = combat.survival.hold.key if combat is not None and combat.survival is not None else None
            if combat_arbitration_blocks(allowed=allowed(), held=ctx.input.held, held_buttons=ctx.input.held_buttons,
                                         owned_key=owned):
                if phase != "navigation":
                    audit.record("combat_arbitration", owner="engine_guided", phase=phase, blocked=True, at=time.monotonic())
                combat.reset()
                ctx.input.release_all()
                return
            combat.tick(allowed)

    def maneuver_tick(name):
        """Named visual-route movement through the same shared camera owner."""
        from waw_harness.playerbot_motion import MANEUVERS, ManeuverCursor, paced_look

        nonlocal last_visible, maneuver_cursor, maneuver_name
        with lock:
            ensure_active()
            if name not in MANEUVERS:
                audit.reject("gameplay", name, "unknown named maneuver")
            if phase == "recovery" and name not in {"reacquire", "reacquire_right"}:
                audit.reject("gameplay", name, "recovery permits stationary search only")
            visible, last_visible = last_visible, None
            if navigation_allowed(visible, recovery=True) and ctx.input.motion is None and combat is not None:
                combat.prepare()
            if not navigation_allowed(visible, recovery=True) or ctx.input.motion is None:
                maneuver_cursor = None
                ctx.input.release_all()
                if combat is not None:
                    combat.reset()
                return
            now = time.monotonic()
            if maneuver_cursor is None or maneuver_name != name:
                if combat is not None:
                    combat.reset()
                maneuver_name = name
                maneuver_cursor = ManeuverCursor(name, started=now)
            delay = maneuver_cursor.next_look_delay(now)
            if delay is not None and 0 < delay <= .075:
                time.sleep(delay)
                now = time.monotonic()
                if not navigation_allowed(visible, recovery=True):
                    maneuver_cursor.tick(now, safe=False)
                    maneuver_cursor = None
                    ctx.input.release_all()
                    return
            missed_before = len(maneuver_cursor.missed_look_slots)
            chord = maneuver_cursor.tick(now)
            missed = maneuver_cursor.missed_look_slots[missed_before:]
            if missed:
                audit.record("maneuver_missed_slots", owner="navigation", maneuver=name, slots_ms=missed)
            if maneuver_cursor.cancelled:
                # This is a new explicit fresh-frame request for the same
                # named arc, not credit carried over from the old one.
                maneuver_cursor = ManeuverCursor(name, started=now)
                chord = maneuver_cursor.tick(now)
            first_edge = len(ctx.input.log)
            audit.record("maneuver_requested", owner="navigation", maneuver=name, look=chord.look, controls=chord.controls)
            if chord.look != (0, 0):
                effective = paced_look(ctx.input, chord.look,
                                        allowed=lambda: navigation_allowed(visible, recovery=True))
                packet_times = [edge[0] for edge in ctx.input.log[first_edge:]
                                if edge[1] == "move_relative"]
                audit.record("maneuver_look", owner="navigation", maneuver=name,
                             episode=maneuver_cursor.started, effective=effective,
                             packet_at=packet_times[-1] if packet_times else None)
            if chord.controls:
                duration = min(.08 if name == "reload_walk" else .035, chord.hold_s)
                ctx.input.press_chord(chord.controls, duration,
                                     allowed=lambda: navigation_allowed(visible, recovery=True))
            audit.record("maneuver_dispatched", owner="navigation", maneuver=name, input=ctx.input.log[first_edge:])
            recent.append((time.monotonic(), GameplayAction(name, min(.035, chord.hold_s))))

    def act(action: GameplayAction):
        nonlocal last_visible, maneuver_cursor
        audit.record("gameplay_requested", action=action.name, duration=action.duration_s,
                     point=action.point)
        if not action_duration_ok(action.duration_s):
            audit.reject("gameplay", action.name, "invalid action duration")
        with lock:
            ensure_active()
            # The public visual route must not send attack edges directly.
            # In particular a client-relative menu click is not a gameplay
            # click: it is permitted only in the declared rendered-menu phase.
            if action.name in {"fire", "melee"}:
                audit.reject("gameplay", action.name, "direct combat is outside the visual route port")
            if phase == "paused" and not action.name.startswith("menu_"):
                audit.reject("gameplay", action.name, "gameplay input while paused")
            if combat is not None:
                if not fresh_and_focused(last_visible):
                    combat.reset()
                    ctx.input.release_all()
                    last_visible = None
                    audit.reject("gameplay", action.name, "guided route lacks fresh focused frame")
                if (action.name == "sprint" or phase == "recovery"
                        or (action.name.startswith("menu_") and phase not in {"menu", "paused"})
                        or (not action.name.startswith("menu_") and phase == "menu")):
                    audit.reject("gameplay", action.name, "guided route action outside declared phase")
            menu_frame = last_visible

            def check_menu_frame():
                if (menu_frame is None or not 0 <= time.monotonic()-menu_frame.t_mono < FRESH_FRAME_S
                        or dict(menu_frame.hud).get("menu_open") != "true"
                        or not ctx.input.is_focused(ctx.window)):
                    audit.reject("gameplay", action.name, "menu click lacks fresh focused rendered menu confirmation")

            if action.name == "menu_click":
                if phase != "menu":
                    audit.reject("gameplay", action.name, "menu click outside declared menu phase")
                check_menu_frame()
            # Consume the frame before any input, which may change the UI.
            last_visible = None
            maneuver_cursor = None
            if combat is not None and (action.name.startswith("menu_") or action.name in {"use", "reload", "switch"}):
                combat.reset()
            if action.name != "menu_click" and combat is None:
                ctx.input.focus(ctx.window)
            if action.name in KEY_ACTIONS and action.point is None:
                # ``hold_pump`` keeps frames and scene readings flowing for the whole held piece (#289 take 14).
                if hold_pump is None:
                    ctx.input.press(KEY_ACTIONS[action.name][0], action.duration_s)
                else:
                    ctx.input.press(KEY_ACTIONS[action.name][0], action.duration_s, pump=hold_pump)
            elif action.name == "menu_click" and action.point is not None:
                x, y = action.point
                ox, oy = ctx.window.client_origin
                w, h = ctx.window.client_size
                if not (0 <= x < w and 0 <= y < h):
                    audit.reject("gameplay", action.point, "click outside client")
                ctx.input.click(ox + x, oy + y, before_press=check_menu_frame)
            else:
                audit.reject("gameplay", action.name, "unknown gameplay action")
            recent.append((time.monotonic(), action))
            audit.record("gameplay_executed", action=action.name, duration=action.duration_s, point=action.point)

    def look(counts):
        """Replay one look packet of the route's own retrace through the shared camera owner."""
        from waw_harness.playerbot_motion import paced_look

        nonlocal last_visible, maneuver_cursor
        with lock:
            ensure_active()
            if phase not in {"navigation", "recovery"}:
                audit.reject("gameplay", "look", "retrace look outside a navigation phase")
            visible, last_visible = last_visible, None
            maneuver_cursor = None
            if ctx.input.motion is None or not navigation_allowed(visible, recovery=True):
                ctx.input.release_all()
                return (0, 0)
            if combat is not None:
                combat.reset()
            effective = paced_look(ctx.input, counts, allowed=lambda: navigation_allowed(visible, recovery=True))
            audit.record("retrace_look", owner="navigation", requested=list(counts), effective=list(effective))
            return effective

    def hold_use(max_s, confirmed, vetoed=None):
        """Hold Use until the caller's rendered confirmation or a bounded time (#253).

        The hold is the only action that may exceed the one-tap cap, and only here:
        it is bounded by ``HOLD_USE_MAX_S`` and released on every exit. ``confirmed``
        must read fresh rendered evidence (the HUD debit); it is polled between frames.
        ``vetoed()`` returns a reason (a Station prompt or open panel, #289 take 10) or None;
        a veto ends the hold on the same poll, so Use is never held into an open panel.
        """
        nonlocal maneuver_cursor, last_visible
        with lock:
            ensure_active()
            if not math.isfinite(max_s) or not 0 < max_s <= HOLD_USE_MAX_S:
                audit.reject("gameplay", "use", "hold outside its bound")
            if phase != "navigation":
                audit.reject("gameplay", "use", "held use outside the navigation phase")
            if combat is not None:
                combat.reset()
            maneuver_cursor = None
            last_visible = None
            ctx.input.focus(ctx.window)
            started = time.monotonic()
            audit.record("gameplay_requested", action="use_hold", duration=max_s, point=None)
            veto_reasons = []

            def done():
                reason = vetoed() if vetoed is not None else None
                if reason:
                    veto_reasons.append(reason)
                    return True
                return confirmed()

            value = ctx.input.hold_until(KEY_ACTIONS["use"][0], done, max_s)
            held = time.monotonic() - started
            vetoed_by = veto_reasons[0] if veto_reasons else None
            audit.record("gameplay_executed", action="use_hold", duration=round(held, 3), point=None,
                         confirmed=bool(value) and vetoed_by is None, **({"vetoed": vetoed_by} if vetoed_by else {}))
            recent.append((started, GameplayAction("use", min(.5, held))))
            return held if (value and vetoed_by is None) else None

    def request(command: str):
        with lock:
            ensure_active()
            fields = ctx.send(command).probe_fields()
            if not fields:
                audit.reject("observer", command, "probe returned no evidence", missing=True)
            return fields

    def measure(kind: str):
        from waw_harness.playerbot_observer import ProbeSample

        if kind not in {"world", "players", "hud"}:
            audit.reject("observer", kind, "unsupported measurement")
        if not lock.acquire(blocking=False):
            return None
        try:
            ensure_active()
            if not ctx.input.is_focused(ctx.window):
                return None
            started = time.monotonic()
            generation, epoch, cursor = ctx.tail.generation, ctx.tail.epoch, ctx.tail.cursor()
            try:
                reply = ctx.bridge.send(f"probe {kind}", timeout_s=0.26, max_presses=1,
                                        press_key=ctx.input.press)
            except bridge.BridgeError:
                return None
            ended = time.monotonic()
            if (not ctx.input.is_focused(ctx.window) or ctx.tail.generation != generation
                    or ctx.tail.epoch != epoch or not reply.ok):
                return None
            probes = [p for p in reply.probes if p.offset >= cursor and p.epoch == epoch
                      and p.fields.get("kind") == kind]
            if len(probes) != 1:
                return None
            return ProbeSample(started, ended, probes[0].fields, probes[0].raw)
        finally:
            lock.release()

    return PlayerPort(frame, lambda: tuple(recent[-32:]), act, set_phase, combat_tick, maneuver_tick,
                      hold_use, look=look, end_maneuver=end_maneuver), ObserverPort(request, measure), revoke
