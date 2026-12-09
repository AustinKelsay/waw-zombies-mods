#!/usr/bin/env python3
"""Explicit guided test-game diagnostic with preboot provenance and profile restoration."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path

import build_mod
import run_scenarios
from waw_harness import session
from waw_harness.playerbot_calibration import latest_for_test_build
from waw_harness.playerbot_combat import AimSettings
from waw_harness import playerbot_survival_mode as survival_mode
from waw_harness.playerbot_recorder import ARTIFACT_ROOT, digest, read_json, save_json

SCENARIO = "playerbot_guided_integration"
# Test-profile-only aid (#252 finish line). Declared in the launch record before boot.
AIDS = ("none", "invulnerability")


matching_calibration = latest_for_test_build


def run(root, calibration_root, scenario=SCENARIO, aid="none", mode="standard"):
    root, calibration_root = root.resolve(), calibration_root.resolve()
    if mode not in survival_mode.MODES:
        raise ValueError(f"mode must be one of {survival_mode.MODES}")
    if mode == "survival" and aid != "none":
        raise ValueError("Survival mode refuses any invulnerability aid")
    if mode == "survival" and scenario != SCENARIO:
        raise ValueError("Survival mode is only declared for the guided integration take")
    if not root.is_relative_to(ARTIFACT_ROOT.resolve()):
        raise ValueError(f"Use stable rig evidence storage under {ARTIFACT_ROOT}")
    if aid not in AIDS:
        raise ValueError(f"aid must be one of {AIDS}")
    if aid != "none" and scenario != SCENARIO:
        raise ValueError("The invulnerability aid is only declared for the guided integration take")
    root.mkdir(parents=True, exist_ok=True)
    identifier = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + f"-{os.getpid()}"
    launch_path = root / f"guided-launch-{identifier}.json"
    settings = AimSettings()
    guidance = settings.provenance(None)
    launch = {**guidance, **survival_mode.launch_fields(mode), "invulnerability": aid == "invulnerability"}
    try:
        manifest = read_json(build_mod.DIST_DIR.parent / build_mod.PROFILE_TEST / "manifest.json")
        calibration = matching_calibration(calibration_root, manifest)
        guidance = settings.provenance(digest(calibration))
        launch = {**guidance, **survival_mode.launch_fields(mode), "invulnerability": aid == "invulnerability"}
        save_json(launch_path, launch)
        os.environ["WAW_COMBAT_CALIBRATION_ROOT"] = str(calibration_root)
        os.environ["WAW_GUIDED_CALIBRATION_DIGEST"] = guidance["calibration_digest"]
        os.environ["WAW_GUIDED_AID"] = aid
        os.environ["WAW_GUIDED_MODE"] = mode
        os.environ["WAW_GUIDED_LAUNCH"] = str(launch_path)
        prefix = session.DEFAULT_PLAYTEST_PREFIX
        profiles = session.appdata_for(prefix) / "players" / "profiles"
        with session.playtest_lease(prefix, scenario):
            paths = [profiles / "active.txt", *profiles.glob("*/config.cfg")]
            if any(p.is_symlink() or not p.resolve().is_relative_to(profiles.resolve()) for p in paths):
                raise ValueError("Unsafe playtest profile paths")
            originals = {p: p.read_bytes() for p in paths}
            backup = root / f"profile-recovery-{identifier}"
            backup.mkdir(mode=0o700)
            for index, data in enumerate(originals.values()):
                (backup / f"{index}.original").write_bytes(data)
            save_json(backup / "paths.json", [str(p) for p in originals])
            try:
                result = run_scenarios.main(["--skip-build", "--scenario", scenario,
                                             "--retries", "0", "--log-root", str(root)])
            finally:
                for path, original in originals.items():
                    if path.is_file() and path.read_bytes() == original:
                        continue  # The shared launch guard already restored these bytes.
                    scratch = path.with_suffix(path.suffix + f".restore-{identifier}")
                    scratch.write_bytes(original)
                    scratch.replace(path)
                verification = {str(p): {"original_sha256": hashlib.sha256(data).hexdigest(),
                                         "restored_sha256": digest(p), "equal": p.read_bytes() == data}
                                for p, data in originals.items()}
                save_json(root / f"profile-restore-{identifier}.json", verification)
                if not all(detail["equal"] for detail in verification.values()):
                    raise RuntimeError("Playtest profile restoration verification failed")
                print("Verified original playtest profile bytes restored under lease", flush=True)
        print("Playtest lease released", flush=True)
        return result
    except Exception as exc:
        save_json(launch_path, {**launch, "error": str(exc)})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log-root", type=Path, required=True)
    parser.add_argument("--calibration-root", type=Path, required=True)
    parser.add_argument("--scenario", default=SCENARIO, choices=(SCENARIO, "playerbot_wall_capture"))
    parser.add_argument("--mode", default="standard", choices=survival_mode.MODES,
                        help="survival: kiting, resupply, repair and the v5 close knife, with no aid (#289)")
    parser.add_argument("--aid", default="none", choices=AIDS,
                        help="invulnerability: declare the test-profile aided movement diagnostic before boot")
    args = parser.parse_args()
    raise SystemExit(run(args.log_root, args.calibration_root, args.scenario, aid=args.aid, mode=args.mode))
