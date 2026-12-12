---
status: accepted (2026-12-11); Directives tracer (Headhunter) shipped by #426, the rest follows in #427–#431
---

# Directives, Bounties and Requisitions

_Builds on Gauntlet [ADR-0001](0001-shuffled-cycles-and-continuous-randomized-stage-bands.md) (Stages, Prep Phase) and [ADR-0004](0004-gauntlet-roguelite-per-map-perk-machines.md) (Gauntlet Roguelite), system-wide [ADR-0001](../../../../adr/0001-vanilla-lobby-assisted-coop-transitions.md) (host Run dvars through the co-op lobby), and Base Zombies [ADR-0015](../../../base-zombies/docs/adr/0015-elites-promoted-ordinary-round-variants.md) (Elites)._

**Operator decision, 2026-12-11 (#107):** the spec is approved with its four recommended defaults:

1. Headhunter, Blitz, Bargain Bin and Marked ship first; Blackout ships only on maps where its fog spike passes.
2. Directives are always on in Zombie Gauntlet and Gauntlet Roguelite from Stage 2. `gauntlet_directives 0` stays an operator and test dvar, not a menu option.
3. A Bounty pays flat points to every player (500 + 1,000 × Cycle, at most 4,500) plus one Max Ammo. Requisitions are where to spend points.
4. No new HUD line. #407 lands first (Elites on one line).

Every Stage used to play by the same rules, only tougher, and late-Run points piled up with nothing to buy. Three Gauntlet-only systems answer that. Classic Mode and Enhanced Mode are unchanged: neither has Stages, and nothing registers unless `gauntlet_enabled` is 1.

## Decision

### Directives

- **What.** A rule twist the host rolls when a Stage loads. It is announced in the Prep Phase and lasts the whole Stage.
- **Count.** Stage 1: none (it starts at round 1 with no Prep Phase). Stages 2–8 (Cycles 1–2): one. Stage 9+ (Cycle 3+): two different Directives.
- **Pool.** Headhunter, Blitz, Bargain Bin, Marked and Blackout. Names are at most 11 characters, because they ride on the badge. Blackout joins a map's pool only where its fog spike passes (#429).
- **Roll.**
  - The host rolls in `on_stage_init`, after `stage_info` is built and before the badge and the Prep Phase. The result is stored in `level.gauntlet_directives`.
  - Equal weight over the eligible pool.
  - No repeats: the previous Stage's Directive(s) are skipped while at least two others remain.
  - The previous ids live in the Run dvar `gauntlet_directive_last`. It is written at Stage Clear and cleared by a new Run, a Run Reset and a Team Wipe (`clear_run_state` and the menus' `GAUNTLET_CLEAR_RUN_STATE_EXEC`), as `gauntlet_roguelite_last` is. It survives the co-op lobby handoff like every other host Run dvar.
  - Blitz never stacks with Blackout. Marked with Blitz is allowed.
- **Effects** (starting numbers):

  | Directive | Effect |
  |---|---|
  | **Headhunter** | Bullet hits (`MOD_PISTOL_BULLET`, `MOD_RIFLE_BULLET`) on stock zombies and Elites (animname `zombie`) deal **2x** to the head, helmet or neck and **0.7x** anywhere else. Hit location `none`, every other means of death, Wonder Weapons, Hellhounds and the Pack Leader stay 1x. Through `actor_damage`'s `ctx.damage_mult`, so a Brute's body shot is 0.5 × 0.7 = 0.35x and Assassin's 5x headshots reach 10x. Insta-Kill is unaffected. |
  | **Blitz** | Stock zombies move at playback rate 1.15 (also their `bz_base_moveplaybackrate`); the spawn delay is x0.75 once at Stage start; stock hit and kill points are x1.25. |
  | **Bargain Bin** | Mystery Box 475 (no stacking with Broker); Station items, Perk Machine buys, stock-machine Perk Tier 2 and Requisitions x0.75; the Prep Phase is 30 s. **Amends ADR-0001:** a Directive may shorten the Prep Phase (`level.gauntlet_directive_prep_s`, read by `resolve_prep_phase_duration`). |
  | **Marked** | Elites from round 8 instead of 12, one more planned Elite per ordinary round up to the existing cap, Elite bounty 400. **Amends Base Zombies ADR-0015:** Marked can move the first Elite to round 8 within a Stage. |
  | **Blackout** | `SetExpFog( 128, 512, 0.03, 0.03, 0.04, 2.0 )` from Prep Phase start, a forced Max Ammo at the start of the Stage's 2nd, 4th, 6th and 8th rounds, Power-up cap 5. |

- **Announcement: zero new HUD elements.**
  - The Prep banner (the existing single element) reads `PREP PHASE: 45s - Round 13 - HEADHUNTER` instead of `... - Gear up for Round 13`. Still one string per second.
  - `IPrintLnBold` to every player at Prep Phase start (`level notify( "gauntlet_prep_phase_start" )`) and again on the Stage's first round start, for example `DIRECTIVE: HEADHUNTER - headshots 2x, body shots 0.7x`. A late-joining guest gets it once on spawn (`player_spawned` hook).
  - The badge (the existing level element) reads `GAUNTLET - C1 S2 HEADHUNTER | Next: Shi No Numa`; two stacked read `C3 S9 BLITZ+MARKED`. `format_gauntlet_badge_text` takes the suffix. The longest Gauntlet string stays within 48 characters.
  - No sound.
- **Co-op.** Every effect is server-side and the badge is a level element, so the host and guest play the same Directive.

### Bounties (#430)

One optional squad challenge per Stage from Stage 2, rolled with the Directive, never the previous Stage's (`gauntlet_bounty_last`): Sharpshooter (headshot kills), Close Quarters (melee kills), Untouchable (one round with no player hurt by a zombie or Hellhound) and Elite Hunter (Elites killed by players; Stage start round ≥ 12, or ≥ 8 under Marked). Targets scale by Cycle and by players connected at Prep Phase start. Completing it pays every connected player 500 + 1,000 × Cycle points (at most 4,500), flat, plus one Max Ammo at the completing player's feet; failing costs nothing. Progress is a token on the existing STATUS line (`BOUNTY 24/60 HEADSHOTS`, at most 11 strings per Bounty per Stage).

### Requisitions (#431)

Three Cycle 2+ rows on the Squad (Arsenal) Station: Supply Drop (4,000; a Max Ammo, once per round for the squad), Adrenaline (7,500; +25% damage until Stage Clear, once per player per Stage) and Apex Insurance (5,000; the buyer's next down this Stage keeps every Apex Perk). Before Cycle 2 the rows read `Cycle 2+` and refuse at no charge. Bargain Bin's x0.75 applies.

### Budgets

- **Zero new assets:** no FX, loaded sounds, xmodels, weapons or AI.
- **Zero net script references.** `maps\_gauntlet_directives` has no `#include` and no `path::func`: it registers hooks through `level.bz_register_hook_fn` (a local pointer `_bz_hooks` publishes), writes its telemetry with a local emit, and reads the test knob from `level.gauntlet_test_directive` (published by the test seam's `bz_test_publish_client_stage`; the release seam publishes nothing). Its one call site in `_gauntlet_mode` replaced the call to `maps\_gauntlet_hud::on_pre_zombiemode_init`, whose body only returned: `_gauntlet_*` stays at 335 and `_bz_*` at 496 (`tests/test_gauntlet_directives.py`).
- **The engine's real limit** is the per-root `MAX_PRECACHE_ENTRIES` load stack (1,024). Every build simulates it on all four maps and both profiles and fails above 896, or when a staged script compiled under a stock root references a `_bz_*` or `_gauntlet_*` module (`scripts/precache_stack.py`, `build_audit.audit_precache_entries`). The old 499 `_bz_*` total is a soft warning only.
- **HUD:** 0 new elements in the measured peak (badge, Prep banner, `IPrintLnBold`, STATUS tokens and menu rows).

### Tracer (#426)

- Headhunter only, from a one-entry pool, on Der Riese in Zombie Gauntlet, from Stage 2. Gauntlet Roguelite and the other maps roll from an empty pool until #427 widens it.
- Module `mod/maps/_gauntlet_directives.gsc`. One entry point, `gauntlet_directives_stage_init( state, stage_info )`. The first call registers the `actor_damage`, `round_start` and `player_spawned` hooks; every call rolls and sets `level.gauntlet_directives`, `level.gauntlet_directive_badge` and `level.gauntlet_directive_prep_text`. Pure rules for the tests: `directive_count`, `directive_pool`, `directive_roll`, `directive_blocked`, `directive_forced_ids`, `headhunter_mult`, `badge_suffix`.
- **Telemetry:**
  - `GAUNTLET_EVENT|DIRECTIVE|stage=;cycle=;ids=;previous=;pool=;forced=;map=` (every Gauntlet Stage; `ids=none` when there is none);
  - `GAUNTLET_EVENT|DIRECTIVE_EFFECT|id=;event=apply;stage=;badge=`;
  - `GAUNTLET_EVENT|DIRECTIVE_EFFECT|id=;event=announce;when=prep|round|spawn;players=;text=`;
  - `GAUNTLET_EVENT|DIRECTIVE_EFFECT|id=headhunter;event=hit;mult=2|0.7;loc=;mod=;damage=;total_mult=;health=` (at most one line per 100 ms);
  - `RUN_SUMMARY` gains `directives=`.
- **Knobs:** `gauntlet_directives 0` (operator/test: no roll) and the test-profile dvar `gauntlet_test_directive <id[,id]|none>` (forces the roll; forced ids win).
- **Probe:** `probe directive` returns `ids`, `badge`, `suffix`, `prep`, `last`, and the Headhunter `hits`, `head` and `body` counters.

## Considered Options

- **A new HUD line for the Directive.** Rejected: the heaviest Roguelite case is already at 31 of 31 elements (#384, #406).
- **Boons (v0.19.0).** The host credits each connected player at the end of a Cycle. Each player can take one Boon per Prep, starting on the next map. This keeps the lobby handoff independent of player input. The host stores the last credited Cycle, unspent picks, owned Boons and outstanding draw in the Run ledger keyed by player. Only a slot from the current open offer can be claimed. Escape and timeout retain that draw. Wipes and new Runs clear the ledger.
- **Directives in Enhanced Mode.** Out of scope: Enhanced has no Stages.

## Consequences

- Late Stages differ by rule as well as by health. Players see the Directive on the badge all Stage.
- Headhunter rewards aim: body-shot builds get 30% weaker on that Stage, and Assassin headshots get very strong (watch in playtests).
- Shared files touched by the tracer: `_gauntlet_mode.gsc` (the call, the Prep banner, the prep-length read and the announcement notify), `_gauntlet_hud.gsc` (badge suffix), `_gauntlet_state.gsc` and the menus (the Run dvar), `_gauntlet_wipe.gsc` (`RUN_SUMMARY`), `_bz_hooks.gsc` (the register pointer), the test seam and the harness agent.
