# WaW Zombies Mods

Call of Duty: World at War (vanilla Steam 1.7) Nazi Zombies modding workspace, build tooling, modular Base Experience enhancements, and custom game modes.

## Agent skills

### Issue tracker

GitHub Issues in `AustinKelsay/waw-zombies-mods` via the `gh` CLI (native sub-issues, native `blocked_by` dependencies, and `/wayfinder` map/ticket labels). See `docs/agents/issue-tracker.md`.

### Triage labels

Five canonical triage roles (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`) plus `/wayfinder` labels (`wayfinder:map`, `wayfinder:research`, `wayfinder:prototype`, `wayfinder:grilling`, `wayfinder:task`). See `docs/agents/triage-labels.md`.

### Domain docs & Art Direction

Multi-context layout anchored by `GLOSSARY-MAP.md` (`Shared Platform` root `GLOSSARY.md`, `Base Zombies` under `docs/contexts/base-zombies/`, `Zombie Gauntlet` under `docs/contexts/zombie-gauntlet/`, and system-wide ADRs under `docs/adr/`). See `docs/agents/domain.md`.

Canonical visual targets, mesh/material budgets, and WaW 1.7 rendering/HUD contracts live in `docs/art/` (`README.md`, `NORTHSTAR_SPEC.md`, `NORTHSTAR_EXPANSION_SPEC.md`, Sheets `01`–`11`) and are governed by `docs/contexts/base-zombies/docs/adr/0007-northstar-art-direction-and-visual-asset-contracts.md`. Read them before authoring or updating any custom 3D model, texture, PaP finish, trap prop, companion rig, or 2D HUD icon.

### Player guide

The official player-facing guide is `docs/guide/guide.html`. Build it into `WaW_Zombies_v<version>_Guide.pdf` with `python3 scripts/build_guide.py` and attach it to every GitHub release. Any PR that changes something players would notice (modes, perks, prices, weapons, Stations, Companions, maps) updates the guide in the same PR. A version bump must also bump the guide's `<meta name="guide-version">`; `tests/test_guide.py` enforces this. Follow the writing rules and release checklist in `docs/guide/README.md`: plain language, numbers checked against the code, every image labelled "In game" or "Concept art".

### Coding standards & verification

- Coding standards for WaW 1.7 GSC, `.menu` UI, and Python tooling: `CODING_STANDARDS.md`.
- End-to-end build, deploy, and live `CoDWaW.exe` verification runbook (`plebdev-ultra`, `/home/plebdev/Work/waw-zombies-mods`): `docs/verification.md`.
- Offline check (any machine): `python3 scripts/verify_e2e.py --offline-only` (same as `--tier offline`)
- Full live gate (`plebdev-ultra`): `python3 scripts/verify_e2e.py`
- Build profiles: `python3 scripts/build_mod.py --profile release` (players; zero test symbols, audited) or `--profile test` (live verification). Agents never deploy to the Steam prefix (`--deploy-steam` is operator-only).
- Tiers (`plebdev-ultra`): `python3 scripts/verify_e2e.py --tier pr` and `--tier nightly` (4-map x Classic/Enhanced/Gauntlet matrix, visual oracles, co-op; add `--json-report <path>` for report schema v2 with per-scenario steps, artifacts, and flake accounting).
- One live scenario: `python3 scripts/verify_e2e.py --skip-build --scenario <id-or-glob>` (scenarios live in `tests/scenarios/`, harness in `scripts/waw_harness/`). Known-red checks become hard with `run_scenarios.py --strict-known-issue <issue>`.
- Co-op parity and client evidence: `scripts/preflight_fingerprint.{py,ps1}` (install hashes, `--paste`, `--diff`) and `scripts/run_coop_peer_win.py` (native Windows LAN peer, or `--collect-bundle <dir>` for a human playtester). Co-op scenarios report `BLOCKED`, never green, without a configured peer.
- Stages labelled "API selftest" call GSC directly and are not UI coverage. `mod/maps/_bz_selftest.gsc` only shrinks; new live checks go in `tests/scenarios/`.
