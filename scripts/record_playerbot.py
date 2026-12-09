#!/usr/bin/env python3
"""Record and inspect one explicitly local, leased Player Bot game route."""

from __future__ import annotations

import argparse
import json
from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import shlex
import sys
import uuid

import build_mod
from waw_harness import bridge, playerbot, scenarios, session
from waw_harness.evidence import EvidenceBundle
from waw_harness.playerbot_record_session import MAP, run_recording
from waw_harness.playerbot_combat import AimSettings
from waw_harness.playerbot_calibration import load_latest, CalibrationError
from waw_harness.playerbot_recorder import (ARTIFACT_ROOT, LANDMARKS, RecordingError, annotate,
                                           checked_manifest, export, read_json)


def clean_config(raw):
    """Preserve vetted setting lines, replace gameplay bindings with known controls."""
    lines = ["// Temporary Player Bot playtest configuration", "unbindall"]
    controls = {key: action for key, action in playerbot.KEY_BINDINGS.items()
                if action and key != "shift_l"}
    controls["mouse4"] = "+melee"
    for key, action in sorted(controls.items()):
        lines.append(f'bind {key.upper()} "{action}"')
    lines.append("unbindallaxis")
    for line in raw.splitlines():
        try:
            parts = shlex.split(line, comments=False, posix=True)
            if not parts or parts[0].lower() not in {"set", "seta", "setu", "sets"}:
                continue
            if len(parts) == 3 and parts[1].lower() == "r_aasamples":
                continue
            playerbot.AttemptAudit().inspect_config_text(line, "temporary-config")
        except (ValueError, playerbot.IntegrityError):
            continue
        lines.append(line)
    # WineD3D on the leased Xvfb renders the frontend with MSAA but the
    # same session's Nacht client remains black at 4 samples. This affects
    # rendering only; preserve the calibrated input settings above.
    lines.append('seta r_aaSamples "1"')
    return "\n".join(lines) + "\n"


@contextmanager
def clean_playtest_profile(engine, recovery):
    """Stage the existing offline profile and restore the leased playtest files."""
    if not engine.owns_prefix or engine.prefix.resolve() != session.DEFAULT_PLAYTEST_PREFIX.resolve():
        raise RecordingError("Recorder can only clean the leased dedicated playtest prefix")
    profiles = engine.appdata / "players" / "profiles"
    active_path = profiles / "active.txt"
    if active_path.is_symlink():
        raise RecordingError("Unsafe active playtest profile path")
    original_active = active_path.read_bytes()
    active = original_active.decode().strip()
    if active != "WaveTest":
        raise RecordingError(f"Refusing playtest recording: {active_path} selects {active!r}, expected 'WaveTest'")
    # Cancelling the online profile dialog switches WaW to its special
    # offline profile ($$$), recreating the client and loading its own cfg.
    # Select it before the fresh frontend so the audited profile, client
    # window and calibrated settings remain the same through launch.
    source = profiles / active / "config.cfg"
    path = profiles / "$$$" / "config.cfg"
    for candidate in (source, path):
        if candidate.is_symlink() or not candidate.resolve().is_relative_to(engine.appdata.resolve()):
            raise RecordingError("Unsafe playtest profile path")
    if not path.is_file():
        raise RecordingError("Offline playtest profile $$$ is missing; initialize it once through the native frontend")
    source_original = source.read_bytes()
    original = path.read_bytes()
    recovery.mkdir(mode=0o700, parents=True, exist_ok=False)
    backup = recovery / "config.cfg.original"
    backup.write_bytes(original)
    (recovery / "active.txt.original").write_bytes(original_active)
    (recovery / "restore-path.txt").write_text(str(path) + "\n")
    if source != path:
        (recovery / "source-config.cfg.original").write_bytes(source_original)
        (recovery / "source-restore-path.txt").write_text(str(source) + "\n")
    print(f"Playtest profile backup (restored automatically): {backup}", flush=True)
    stage = path.with_suffix(".recorder-new")
    active_stage = active_path.with_suffix(".recorder-new")
    try:
        stage.write_text(clean_config(source_original.decode("utf-8")), encoding="utf-8")
        stage.replace(path)
        if active != "$$$":
            active_stage.write_text("$$$", encoding="utf-8")
            active_stage.replace(active_path)
        yield
    finally:
        try:
            engine.stop_game()
        finally:
            stage.write_bytes(original)
            stage.replace(path)
            if source != path and (not source.is_file() or source.read_bytes() != source_original):
                source_stage = source.with_suffix(".recorder-new")
                source_stage.write_bytes(source_original)
                source_stage.replace(source)
            if not active_path.is_file() or active_path.read_bytes() != original_active:
                active_stage.write_bytes(original_active)
                active_stage.replace(active_path)


def record(args):
    dist = build_mod.DIST_DIR.parent / build_mod.PROFILE_TEST
    manifest = read_json(dist / "manifest.json")
    if manifest.get("profile") != "test":
        raise RecordingError("Build the test profile first; no Steam deploy is supported")
    if args.agent_reference != bool(args.pilot_model):
        raise RecordingError("--agent-reference and --pilot-model must be supplied together")
    if not args.agent_reference and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise RecordingError("Run from a terminal on the plebdev-ultra desktop (not a headless SSH session)")
    directory = args.out or ARTIFACT_ROOT / (
        ("agent-reference-" if args.agent_reference else "human-") + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    directory = directory.expanduser().resolve()
    if directory.exists():
        raise RecordingError("Recording directory already exists")
    if not directory.is_relative_to(ARTIFACT_ROOT.resolve()):
        raise RecordingError(f"Use stable rig storage under {ARTIFACT_ROOT}")
    calibration_root = args.calibration_root.expanduser().resolve()
    if not calibration_root.is_dir():
        raise RecordingError("Missing measured calibration root; see docs/verification.md")
    spec = scenarios.Scenario("playerbot_human_reference", "Human reference", MAP,
                              frontend_boot=True, fresh_boot=True, explicit_only=True, tiers=())
    config = scenarios.RunnerConfig(session.DEFAULT_PLAYTEST_PREFIX, session.DEFAULT_PROTON,
                                    build_mod.DEFAULT_STEAM_ROOT, build_mod.DEFAULT_STEAM_GAME, dist)
    audit = playerbot.AttemptAudit()
    aim_settings = AimSettings(args.reaction_delay_ms, args.aim_error_sd_deg, args.aim_seed) if args.agent_reference else None
    expected_calibration_digest = None
    if aim_settings:
        # Select the latest measured candidate for this exact test build before
        # launching. The in-game fingerprint must still match every setting.
        from waw_harness.playerbot_recorder import save_json, digest
        directory.parent.mkdir(parents=True, exist_ok=True)
        launch_record = directory.with_name(directory.name + ".launch.json")
        try:
            build_id = read_json(dist / "manifest.json")["build_id"]
            candidates = []
            for candidate in calibration_root.glob("*/calibration.json"):
                try:
                    settings = read_json(candidate)["settings"]
                    if settings["build_id"] == build_id:
                        path, record = load_latest(calibration_root, settings)
                        candidates.append((record["created_at"], str(path), path))
                except (OSError, ValueError, KeyError, TypeError, CalibrationError):
                    continue
            if not candidates:
                raise RecordingError("No passing #222 calibration for this exact test build")
            expected_calibration_digest = digest(max(candidates)[2])
        except (OSError, ValueError, KeyError, RecordingError) as exc:
            save_json(launch_record, {**aim_settings.provenance(None), "error": str(exc)})
            raise
        guidance = aim_settings.provenance(expected_calibration_digest)
        save_json(launch_record, guidance)
        audit.record("guided_launch", **guidance)
    print(f"Recording to {directory}\nWaiting for the exclusive playtest prefix (never Steam)...", flush=True)
    with session.EngineSession(role="playerbot-human", prefix=config.prefix, profile_managed_externally=True) as engine:
        try:
            with clean_playtest_profile(engine, directory.with_name(directory.name + ".recovery")):
                scenarios._boot(engine, spec, config, audit)
                xin, window, game_bridge = scenarios._attach(engine, config)
                with xin:
                    game_bridge.audit = audit
                    ctx = scenarios.ScenarioContext(spec, engine, game_bridge, xin, window,
                                                    EvidenceBundle(spec.id, directory.parent),
                                                    dist / "menu_rects.json")
                    document, _ = run_recording(ctx, directory, calibration_root, audit=audit,
                                                max_seconds=args.max_seconds, pilot_model=args.pilot_model, aim_settings=aim_settings,
                                                expected_calibration_digest=expected_calibration_digest)
        finally:
            if engine.owns_prefix:
                bridge.remove_bridge_files(engine.appdata)
    print(f"Recording: {directory}\nReview: {directory / 'review.html'}", flush=True)
    if document["errors"]:
        raise RecordingError("; ".join(document["errors"]))
    checked_manifest(directory, require_landmarks=False, agent_reference=args.agent_reference)
    print("Raw recording verified. Annotate the reference landmarks, then validate and export.")


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    recording = commands.add_parser("record", help="Start a fresh leased local or headless agent game view")
    recording.add_argument("--out", type=Path, help=f"New directory under {ARTIFACT_ROOT}")
    recording.add_argument("--calibration-root", type=Path, default=ARTIFACT_ROOT / "calibration",
                           help="Root of matching measured #222 diagnostic run directories")
    recording.add_argument("--max-seconds", type=int, default=1800)
    recording.add_argument("--agent-reference", action="store_true")
    recording.add_argument("--pilot-model")
    recording.add_argument("--reaction-delay-ms", type=int, default=250)
    recording.add_argument("--aim-error-sd-deg", type=float, default=1.25)
    recording.add_argument("--aim-seed", type=int, default=0)
    annotation = commands.add_parser("annotate", help="Bind a label to one exact recorded frame; no game inputs")
    annotation.add_argument("recording", type=Path)
    annotation.add_argument("--frame", type=int, required=True)
    annotation.add_argument("--kind", choices=LANDMARKS, required=True)
    annotation.add_argument("--text", required=True)
    annotation.add_argument("--value", type=int, help="Exact visible HUD balance (required for kind=score)")
    annotation.add_argument("--view", type=json.loads, help="Visible shopping fields JSON (kind=shop)")
    validation = commands.add_parser("validate", help="Verify selected provenance, calibration, streams and labels (default human)")
    validation.add_argument("recording", type=Path)
    modes = validation.add_mutually_exclusive_group()
    modes.add_argument("--diagnostic", action="store_true", help="Validate a labelled scripted diagnostic only")
    modes.add_argument("--agent-reference", action="store_true")
    failed = commands.add_parser("review-failure", help="Replay sealed incomplete evidence offline; never validate/export it")
    failed.add_argument("recording", type=Path)
    failed.add_argument("destination", type=Path, help="Separate review directory outside the recording")
    fixture = commands.add_parser("export", help="Export a visible-only versioned subset plus raw inputs and digest")
    fixture.add_argument("recording", type=Path)
    fixture.add_argument("destination", type=Path)
    modes = fixture.add_mutually_exclusive_group()
    modes.add_argument("--diagnostic", action="store_true")
    modes.add_argument("--agent-reference", action="store_true")
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "record":
            if not 1 <= args.max_seconds <= 3600:
                raise RecordingError("Recording limit must be between 1 and 3600 seconds")
            record(args)
        elif args.command == "annotate":
            annotate(args.recording, args.frame, args.kind, args.text, value=args.value, view=args.view)
            print(f"Annotated frame {args.frame} ({args.kind})")
        elif args.command == "validate":
            document = checked_manifest(args.recording, diagnostic=args.diagnostic, agent_reference=args.agent_reference)
            if args.agent_reference:
                from waw_harness.playerbot_review import assemble_review
                print(f"Reviewed replay: {assemble_review(args.recording, document)}")
            print(f"VALID {document['provenance']} sha256:{document['digest']}")
        elif args.command == "review-failure":
            from waw_harness.playerbot_review import review_failed_recording
            print(f"Reviewed replay: {review_failed_recording(args.recording, args.destination)}")
        else:
            print(f"Exported {export(args.recording, args.destination, diagnostic=args.diagnostic, agent_reference=args.agent_reference)}")
        return 0
    except (RecordingError, playerbot.IntegrityError, OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
