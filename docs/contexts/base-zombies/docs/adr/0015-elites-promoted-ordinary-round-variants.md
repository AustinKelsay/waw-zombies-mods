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
5a. **The Volatile** (#363): 3x round health (at least 1,500), stock movement (no run cycle forced; a round-12 stock zombie sprints), and regular hits.
   - **Resistant:** fire and acid deal 25%, and their slows still apply. Engine hits (the Flamethrower and Acid Sprayer streams, any `MOD_BURNED`) go through the same last-hook seam as the Brute's armour and log `event=resist`. The mod's scripted ticks (the Flame DoT, the Acid Sprayer splash and puddles) never reach that hook, so promotion sets `bz_fire_acid_pct` on the zombie and `_bz_elem_new` scales those ticks by it: a field read, not a reference.
   - **Death burst:** 0.75 s after it dies, within 160 units of where it died, every standing player takes a flat 40 (no attacker, so no zombie hit scaling) and every live zombie takes 1x round health, dealt by its killer so that player (or Companion) earns those kills. It is the mod's own scripted damage, so the `actor_damage` dispatch leaves it as dealt. A Volatile the burst kills bursts in turn.
   - **Defused:** a Cryo-chilled kill and a kill with no attacker (the Nuke, the stock failsafe) do not burst (`event=burst;state=defused;reason=cryo|no_attacker`). "Chilled" means frozen at death or within the last 250 ms: a Shatter hit thaws the zombie in the same frame as the blow that kills it, and a Cryo blast that kills never freezes it, so `_bz_elem_new` stamps `bz_cryo_chill_ms` on each Cryo hit and when a freeze ends.
   - **Readable:** the stock `misc/fx_exp_raygun_impact` on `J_SpineUpper` every 2.5 s, the same effect five times over (centre and a ring of four) for the burst with the stock `grenade_explode_default` sound, which the mod already plays on all four maps, and a green `VOLATILE` line.
6. **Readable with zero new assets.** Each kind pulses a one-shot stock effect at a tag (the Brute: `env/electrical/fx_elec_short_oneshot` on `J_SpineUpper` every 1.5 s), loaded in the module's `pre_init` hook from the verified all-4-map set that `_bz_elem_new` already loads, so no map gains an FX slot. The first pulse plays at promotion as its cue; there is no new sound. Each live Elite has one line in the North Star top-right lane at lane y 132, 146, 160 and 174 (+18 in Zombie Gauntlet), coloured by kind, and no health bar.
7. **Reward:** 200 points to a player killer, through the same scaling as the Pack Leader's kill points, and one Power-up drawn at equal weight from the map's live pool, dropped at the death spot (moved inside the playable area when needed) and counted in the round's stock drop count. When the round has already reached the map's stock cap (`zombie_powerup_drop_max_per_round`, 4; the #360 tracer read 4 live on Der Riese), there is no drop (`event=reward;drop=capped`). A kill with no attacker (the stock Nuke, the stock stuck-zombie failsafe) and a removal pay nothing. Bonus Points is never guaranteed; that stays the Pack Leader's.
8. **Zero cross-file references.** All logic lives in `_bz_variants.gsc` behind `bz_variants_api` and level function pointers. The armour runs as the last `actor_damage` hook.
9. **Telemetry:** `BZ_EVENT|VARIANT|id=elite|elite_<kind>;event=plan|promote|fx|hud|hit|armour|resist|burst|death|reward|unstuck|removed|skip;...`. The burst carries `state=burst|defused`, `players`, `zombies`, `killed` and `after_ms` (game time since the death).

## Considered and rejected

- **Spawning extra AI for Elites.** It would push rounds past their stock count and the 32-AI cap, and need round-hold code. Promotion needs neither.
- **The `boss_zombie` animname.** Nuke and Insta-Kill immunity would make Elites Bosses, and Nacht der Untoten and Verruckt would need the Shi No Numa backports. The operator chose the counters instead.
- **Armour as a lower damage multiplier.** The mod's damage dispatch runs after the engine and stock have dealt the hit and can only add to it. The armour instead shrinks the dispatch's top-up to the armoured share and gives back health already taken past it.
- **A guaranteed Bonus Points drop.** That is the Pack Leader's signature (ADR-0013, ADR-0014).

## Consequences

- **Tracer scope (#360):** the Brute alone, on Der Riese, in Enhanced Mode, one a round. #361 adds the count table, the other maps, Zombie Gauntlet and Gauntlet Roguelite; #362 and #363 add the Charger and the Volatile.
- **When the round total is readable (settled by #360):** stock `round_think()` threads `round_spawning()`, which sets `level.zombie_total` before its first wait, and then the patched round start threads `bz_on_round_start()` in the same frame. The total is therefore readable in the `round_start` hook. Live on Der Riese, the round's first zombie is already up there, but stock lowers `level.zombie_total` only after `spawn_failed()` has waited a frame, so `level.zombie_total` is still the whole count (36 at solo round 12). The plan logs both the total and the zombies up.
- **What a Companion kill reports (settled by #360):** a Companion's bullets are `MagicBullet( weapon, muzzle, target, owner )` and its impact damage is `DoDamage( damage, point, owner )`, so its kill reports its owner as the attacker. A Companion kill pays its owner the bounty and drops a Power-up, like the owner's own kill. A kill credited to a Companion actor itself would drop a Power-up without a bounty.
- **Lethal body shots:** a body shot that kills outright is not reduced (the dispatch never runs on a dead zombie). The armour shows on every hit short of the last.
- **Last zombie (found by the #360 tracer):** an Elite is often the round's last zombie, and stock `round_spawning()` then re-applies a sprint to it every 0.5 s. A per-frame revert still left it on a sprint animation for a frame at a time. Stock picks that zombie with `has_legs == true`, while every other `has_legs` test (stock and mod) is a truth test, so a promoted Elite carries `has_legs = 2`. It keeps its legs, never sprints, and still becomes a crawler when stock sets `has_legs` false.
- **Nuke kills (seen live in #360):** a stock Nuke, grabbed while the round was being knifed, killed the Brute with no attacker. The game logged `killer_kind=none;points=0;drop=none`, as decision 7 intends.
- **Stock failsafe:** stock `round_spawn_failsafe()` still runs on a promoted zombie and kills one that moves less than 24 units in 30 s. The anti-stall (20 s) moves a stalled Elite first; one that is killed by the failsafe pays nothing.
- **Kinds are drawn at random** once more than one ships (#363), so a live check that needs a particular kind pins the round schedule with the test agent's `force_elite <kind> plan` (`level.bz_variants_elite_plan_kind`, set only by the test profile's agent).
- **Budgets:** script references stay 497 of 499; no FX, sound, xmodel, weapon or AI is added on any map.
