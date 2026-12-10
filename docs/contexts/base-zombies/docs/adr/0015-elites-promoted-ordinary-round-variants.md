---
status: accepted
date: 2026-12-10
---

# Elites: ordinary-round Zombie Variants promoted from the round's own zombies

_Implements the Elites half of #106 (spec approved by the operator on 2026-12-10). The Pack Leader (ADR-0013) keeps Hellhound Rounds; Elites are more rows on the same Zombie Variant module._

Late rounds escalated only through zombie health, and no ordinary round had a focal target. Elites are tougher stock zombies with one readable rule each, so players have targets to call and a reason to carry more than one kind of damage.

## Decision

1. **Promoted, not added.** From round 12 the round turns some of its own zombies into Elites: the next stock zombie to finish `zombie_spawn_init()` after a threshold. Crawlers, Hellhounds, other Zombie Variants and zombies that have already taken damage are skipped. Nothing is spawned and `level.zombie_total` is untouched, so the AI count, the 32-AI cap, stock spawn pacing and the stock round end are unchanged.
2. **The stock `"zombie"` animname.** An Elite is not a Boss. Stock `get_enemy_count()` counts it, so the ordinary round stays open while it lives with no round-hold code, and Nacht der Untoten and Verruckt need no backports. Insta-Kill, the Nuke and the Wunderwaffe treat it as a zombie, so they are counters (operator decision 3).
3. **Schedule (starting numbers):** `min( cap, 1 + floor( ( round - 12 ) / 6 ) )` Elites a round, with a cap of 3 for 1–2 players and 4 for 3–4. The i-th of n is promoted once the round has spawned `ceil( i x total / ( n + 1 ) )` of its zombies. A round's Elites are different kinds while the kinds last. Never in a Hellhound Round, never in Classic Mode.
4. **Health:** a multiple of the stock round zombie health, +25% per player past the first, with a floor. The kit rules that key on `bz_variant_id` (#270) apply to Elites as they do to the Pack Leader: Cryo slows instead of freezing, the War Club deals full damage with no knockback, Second Chance and Ghost Slip-Through skip them.
5. **The Brute** (first kind): 4x round health (at least 2,000), the stock run cycle and never a sprint, 1.5x hits (about 90: never one-hit downs a full-health player). Armour: a bullet hit anywhere but the head or neck deals 50%; explosives, melee and headshots deal full damage.
6. **Readable with zero new assets.** Each kind pulses a one-shot stock effect at a tag (the Brute: `env/electrical/fx_elec_short_oneshot` on `J_SpineUpper` every 1.5 s), loaded in the module's `pre_init` hook from the verified all-4-map set that `_bz_elem_new` already loads, so no map gains an FX slot. The first pulse plays at promotion as its cue; there is no new sound. Each live Elite has one line in the North Star top-right lane at lane y 132, 146, 160 and 174 (+18 in Zombie Gauntlet), coloured by kind, and no health bar.
7. **Reward:** 200 points to a player killer, through the same scaling as the Pack Leader's kill points, and one Power-up drawn at equal weight from the map's live pool, dropped at the death spot (moved inside the playable area when needed) and counted in the round's stock drop count. When the round has already reached the map's stock cap (`zombie_powerup_drop_max_per_round`, 4; the #360 tracer read 4 live on Der Riese), there is no drop (`event=reward;drop=capped`). A kill with no attacker (the stock Nuke, the stock stuck-zombie failsafe) and a removal pay nothing. Bonus Points is never guaranteed; that stays the Pack Leader's.
8. **Zero cross-file references.** All logic lives in `_bz_variants.gsc` behind `bz_variants_api` and level function pointers. The armour runs as the last `actor_damage` hook.
9. **Telemetry:** `BZ_EVENT|VARIANT|id=elite|elite_<kind>;event=plan|promote|fx|hud|hit|armour|death|reward|unstuck|removed|skip;...`.

## Considered and rejected

- **Spawning extra AI for Elites.** It would push rounds past their stock count and the 32-AI cap, and need round-hold code. Promotion needs neither.
- **The `boss_zombie` animname.** Nuke and Insta-Kill immunity would make Elites Bosses, and Nacht der Untoten and Verruckt would need the Shi No Numa backports. The operator chose the counters instead.
- **Armour as a lower damage multiplier.** The mod's damage dispatch runs after the engine and stock have dealt the hit and can only add to it. The armour instead shrinks the dispatch's top-up to the armoured share and gives back health already taken past it.
- **A guaranteed Bonus Points drop.** That is the Pack Leader's signature (ADR-0013, ADR-0014).

## Consequences

- **Tracer scope (#360):** the Brute alone, on Der Riese, in Enhanced Mode, one a round. #362 and #363 add the Charger and the Volatile.
- **The director (#361):** the full count table on all four Stock Maps, in Enhanced Mode, Zombie Gauntlet and Gauntlet Roguelite alike, keyed on the round number with no Stage rule (operator decision 2). With the default Stage bands (span 5–8), Stage 1 never has Elites, Stage 2 can reach round 12, Stage 3 onward has them every ordinary round, and Cycle 2 (round 25 or later) already runs at 3 a round solo. The plan event logs `players` and `mode` (`enhanced` or `gauntlet`). A Stage Clear, a team wipe or `end_game` removes every live Elite with its HUD line, with no points and no drop (`event=removed`), and no Elite is planned after it.
- **Nacht der Untoten's run cycles (#361):** its stock table has only `run1`–`run3` (the others have 5 or more), so a promoted Elite draws its run cycle from the cycles the map defines. A missing `run4` would leave it on the stock sprint it was promoted with. The never-sprint check also covers `sprint4`, which Verruckt and Der Riese define.
- **Anti-stall on Nacht der Untoten and Verruckt (#361):** neither map has Hellhound or rise spots, and a window spawner is outside the barriers, where a hunting zombie cannot path back in. A stalled Elite that is already inside goes to the nearest of the players' start spots (the stock `initial_spawn_points` structs, read from `level.struct_class_names`, so no cross-file reference). Shi No Numa and Der Riese keep the Pack Leader's spots.
- **HUD:** at most 4 Elites are planned a round, one line each; a line freed by a death is reused. Elites never share a round, or the lane, with the Pack Leader.
- **When the round total is readable (settled by #360):** stock `round_think()` threads `round_spawning()`, which sets `level.zombie_total` before its first wait, and then the patched round start threads `bz_on_round_start()` in the same frame. The total is therefore readable in the `round_start` hook. Live on Der Riese, the round's first zombie is already up there, but stock lowers `level.zombie_total` only after `spawn_failed()` has waited a frame, so `level.zombie_total` is still the whole count (36 at solo round 12). The plan logs both the total and the zombies up.
- **What a Companion kill reports (settled by #360):** a Companion's bullets are `MagicBullet( weapon, muzzle, target, owner )` and its impact damage is `DoDamage( damage, point, owner )`, so its kill reports its owner as the attacker. A Companion kill pays its owner the bounty and drops a Power-up, like the owner's own kill. A kill credited to a Companion actor itself would drop a Power-up without a bounty.
- **Lethal body shots:** a body shot that kills outright is not reduced (the dispatch never runs on a dead zombie). The armour shows on every hit short of the last.
- **Last zombie (found by the #360 tracer):** an Elite is often the round's last zombie, and stock `round_spawning()` then re-applies a sprint to it every 0.5 s. A per-frame revert still left it on a sprint animation for a frame at a time. Stock picks that zombie with `has_legs == true`, while every other `has_legs` test (stock and mod) is a truth test, so a promoted Elite carries `has_legs = 2`. It keeps its legs, never sprints, and still becomes a crawler when stock sets `has_legs` false.
- **Nuke kills (seen live in #360):** a stock Nuke, grabbed while the round was being knifed, killed the Brute with no attacker. The game logged `killer_kind=none;points=0;drop=none`, as decision 7 intends.
- **Stock failsafe:** stock `round_spawn_failsafe()` still runs on a promoted zombie and kills one that moves less than 24 units in 30 s. The anti-stall (20 s) moves a stalled Elite first; one that is killed by the failsafe pays nothing.
- **Budgets:** script references stay 497 of 499; no FX, sound, xmodel, weapon or AI is added on any map.
