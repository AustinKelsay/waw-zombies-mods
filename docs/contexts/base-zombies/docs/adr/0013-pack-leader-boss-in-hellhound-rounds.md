---
status: accepted
date: 2026-12-07
---

# Pack Leader: a Boss zombie that runs with the Hellhounds, built on the stock `boss_zombie` path

_Narrows #106 (Phase 3 Elite Zombies & Mini-Boss): the Mini-Boss half becomes the Pack Leader below and appears only in Hellhound Rounds. Elites in ordinary rounds stay with #106 and reuse the Zombie Variant seam this ADR introduces._

From a Playtest 4 player: "Boss zombies [should] be included in variant work. Could add them to dog rounds to add variety." The operator decided (2026-12-07): Bosses appear **only during Hellhound Rounds**, so for now only on Shi No Numa and Der Riese. Nacht der Untoten and Verruckt have no Hellhounds, so they get no Boss.

## Decision

1. **One Pack Leader per Hellhound Round at round 10 or later**, in Enhanced Mode, Zombie Gauntlet and Gauntlet Roguelite, on Shi No Numa and Der Riese. Classic Mode stays stock.
   - The rule depends on the round number, not on how many Hellhound Rounds have happened. Each Gauntlet Stage is a fresh map load that resets the stock `level.dog_round_count`. The stock second Hellhound Round lands on rounds 9 to 13, so the first, teaching Hellhound Round of an Enhanced game stays stock.
2. **It is an ordinary zombie actor, not new AI.**
   - It is spawned from the map's own zombie spawner at an active zombie spawn point once the stock 7-second Hellhound intro ends.
   - It uses the map's stock zombie models, animations and pathing.
   - The mod adds no AI type, xanim, weapon or sound.
3. **It uses the stock `boss_zombie` animname.** The stock 1.7 scripts already treat that name as a boss, so the Pack Leader is:
   - skipped by Nuke (`_zombiemode_powerups.gsc:1044`);
   - immune to the Insta-Kill one-shot (`:1175`, and the mod's own `_bz_hooks.gsc:1576` already honours it);
   - hit for a fixed 1,000 by each Wunderwaffe arc (`_zombiemode_tesla.gsc:290`), instead of being chain-killed.

   Animation lookups are keyed by animname, so the spawn aliases `level.scr_anim["boss_zombie"]` to the map's zombie set. On Der Riese it also aliases `level._zombie_melee["boss_zombie"]`, which the Companions code already reads by animname. The stock scripts never compare against `animname == "zombie"` (0 hits in `raw/maps`), so the alias hides nothing.
4. **The round waits for it.** Stock still gives the Max Ammo on the last hound; that is unchanged.
   - _Amended by the #267 tracer:_ the stock path alone does not hold the round. Der Riese's `get_enemy_count()` (`_zombiemode_utility.gsc:18`) leaves `boss_zombie` out, and a Hellhound Round ends 8 s after the last hound fires `last_dog_down` (`dog_death()`: `get_enemy_count() == 0 && level.zombie_total == 0`; `round_wait()` then waits only on `level.dog_intermission`).
   - So the Pack Leader counts as one enemy still to come (`level.zombie_total` + 1) while it lives. If it outlives the hounds, its death fires the stock `last_dog_down` at its death spot. Stock `dog_round_aftermath()` then drops the Max Ammo there and ends the round as usual. If it dies first, the last hound ends the round as stock does. Neither `dog_round_spawning()` nor `round_wait()` is patched.
   - Because `get_enemy_count()` leaves it out, the Pack Leader also never takes one of the hounds' concurrent spawn slots.
   - _Amended by #268:_ in Zombie Gauntlet and Gauntlet Roguelite, Hellhound Rounds come from `compute_next_dog_round` through `level.next_dog_round` on both maps (Shi No Numa needed a backport for this, see Consequences). A Stage clears only once its last round, the Hellhound Round included, is over, so the Pack Leader is always dead by then. As a backstop, a Stage Clear, a team wipe or `end_game` deletes any live variant (`event=removed;reason=<notify>`, no points, no drop) and spawns no more on that map. A Stage Transition and its lobby handoff are a fresh map load, so nothing else carries over.
5. **Readable with zero added FX.**
   - It carries the Hellhound eye-glow and fire-trail FX on its tags. Shi No Numa and Der Riese already precache those, and they are the only maps it appears on.
   - It arrives with the stock Hellhound spawn lightning.
   - A `PACK LEADER` callout and a health bar appear in the North Star HUD lane while it lives (ADR-0007 HUD contract).
   - _Placed by #269:_ the callout and a 120 x 6 bar sit in the top-right lane below the Companion `SQUAD` lines, at lane y 132 and 150 (+18 in Zombie Gauntlet, below its badge). They are three level HUD elements, removed on its death, at round end and at end of game. The effects ride linked `tag_origin` models on `J_Eyeball_LE` and `tag_origin`, as the stock hounds' do. A map whose stock scripts load no Hellhound effects shows the HUD without the effects.
   - Its model is one of the map's stock zombie models; the FX and HUD carry its identity.
6. **Starting tuning, expected to change after playtests:**
   - **Health:** 8x that round's zombie health, times 1 + 0.5 for each player past the first, with a minimum of 4,000. Solo at round 10 that is 8,360; four players at round 15 get 33,580.
   - **Movement:** the stock run cycle, never sprint, so players can kite it while the hounds bring the speed.
   - **Hits:** it hits exactly like a regular zombie (about 60). _Amended 2026-12-08 by operator decision:_ the original 2x (120 to 122 measured) downed a player without Juggernog in one hit. Its threat comes from its health, the round hold and the hounds around it, not from extra damage.
   - **Pushback:** War Club knockback, the Portal Grenade's teleport and the Cryo Cannon's full freeze do not move or stop it. Cryo slows it instead.
   - **Assassin:** Ghost Slip-Through never passes through it.
   - _Settled by #270_ (the mod's kit). Each rule keys on the Zombie Variant flag (`bz_variant_id`), not on the map, so it holds on Shi No Numa too:
     - **Cryo Cannon:** it slows the Pack Leader to half speed for the Cryo duration, and it keeps hunting (`ignoreall` untouched). Its Cryo state is kept, so chains pass through it and Shatter applies as on any zombie. A Crossbow pin (0.30) still slows it more; Acid (0.60) and fire (0.80) slow it less.
     - **War Club, swing and landing smash:** it takes the damage, Brawler included, but no knockback and no stagger.
       - _Amended:_ the club's direct hit is "4x the stock hit, at least 600, or half the zombie's health". Against the Pack Leader that last term uses a regular zombie's round health, as the swing smash already does. Half its own health (4,180 at round 10, x2.5 with Brawler II = 10,450) would have killed it in one hit.
     - **Blade Boomerang:** it deals round-scaled damage with Brawler and never moved a zombie, so no change was needed.
     - **Portal Grenade:** it only ever warps players, so it never teleports the Pack Leader.
     - **Second Chance:** its push and stun skip the Pack Leader.
     - **Assassin:** 5x headshots apply. Ghost Slip-Through turns the Assassin's own collision off, which would let them pass every body at once, so contact with the Pack Leader ends a slip-through already under way.
     - **Acid Sprayer, Enhanced Flamethrower, Titan aggro and Companions:** these work as on any zombie, with no change needed. Their damage scales on the round's zombie health, never on the Pack Leader's own.
     - **Not in the #270 table:** the Enhanced Wunderwaffe's stun still stops it briefly. Each arc deals a fixed 1,000 (decision 3).
   - **Kill reward:** a guaranteed Bonus Points Power-up (ADR-0014) where it dies, plus 500 kill points to the killer.
7. **Anti-stall.** If it makes no progress toward any player for 20 s, it is moved to the nearest active zombie spawn point. A stuck Pack Leader therefore cannot hold the round open forever.
   - _Refined by the #267 tracer:_ "nearest" means nearest the closest player. Once the Pack Leader is past a window it goes to the nearest active Hellhound spawn point instead (Der Riese's zone-managed hound spots, inside the open zones). A window spawner is outside the barriers, and a zombie already hunting cannot path back in from there. A Pack Leader still outside goes to a window spawner.
8. **The Zombie Variant seam.** Spawning, the animname alias, the health formula, the tag FX and the HUD callout live in one Zombie Variant module keyed by variant id (`pack_leader` first). #106's Elites become more variants on that module, not a second system. They are recorded in [ADR-0015](0015-elites-promoted-ordinary-round-variants.md).

## Considered and rejected

- **A Boss on Nacht and Verruckt too, using a "Boss round" in place of dogs.** The operator ruled it out for now. Those maps have no hound assets or FX, and pulling the Hellhound FX into `mod.ff` costs FX slots (ADR-0012 measured Der Riese at under 14 to spare).
- **A script flag instead of the `boss_zombie` animname.** Each stock exemption (Nuke, Insta-Kill, Wunderwaffe) would then need its own build-time patch, and later stock-derived code would not know about the flag. The animname alias is the smaller, stock-shaped change. It is the fallback if the live tracer finds an animname consumer the alias misses.
- **Bosses in ordinary rounds.** Without the Hellhound Round's pacing they would compete with #106's Elites for the same slot. The operator chose to keep them in Hellhound Rounds.

## Consequences

- **Shi No Numa (found by the #267 tracer):** Shi No Numa's 2008 scripts have no `boss_zombie` branch. Its `get_enemy_count()`, Nuke, Insta-Kill and Wunderwaffe treat the Pack Leader as an ordinary zombie, so decision 3's exemptions hold only on Der Riese. The tracer ships on Der Riese alone; #268 adds Shi No Numa with its own exemptions (the variant flag `bz_variant_id`, as under "Considered").
  - _Resolved by #268:_ the exemptions stay keyed on the `boss_zombie` animname, not on `bz_variant_id`, because two of the four already are on Shi No Numa:
    - **Wunderwaffe:** the mod already ships one `_zombiemode_tesla.gsc`, Der Riese's (build-patched for Shi No Numa's flat death-animation tables), on both maps. Its 1,000-per-arc `boss_zombie` branch therefore already runs on Shi No Numa.
    - **Insta-Kill:** the mod's own scripted Insta-Kill (`_bz_hooks`) already checks the animname.
    - **Nuke, stock Insta-Kill and the enemy count:** `scripts/build_mod.py` backports Der Riese's branches into Shi No Numa's per-map staged copies (`_zombiemode_powerups_bz_sumpf`, `_zombiemode_dogs_bz_sumpf`): `nuke_powerup()` and `check_for_instakill()` skip a `boss_zombie`, and both stock `get_enemy_count()` calls in the dogs script use a copy of Der Riese's, which leaves it out. That copy is the only change inside `dog_round_spawning()`. It keeps decision 4 true on Shi No Numa: the Pack Leader takes no hound spawn slot, and a live Pack Leader does not stop the last hound's `last_dog_down` check.
    - Shi No Numa's zombie scripts never key a table by animname (its `scr_anim` lookups use `"zombie"` and its melee and death tables are flat), so the alias is harmless there.
    - One field serves both maps, and #270's kit checks read either the field or the animname. The backports are guarded by count and add no cross-file reference. Classic never sees a `boss_zombie`, so Classic play is unchanged.
  - **Gauntlet schedule (found by #268):** Shi No Numa's stock `dog_round_tracker()` kept its schedule in a local variable, so Zombie Gauntlet's `level.next_dog_round` had never taken effect there. Any Shi No Numa Stage starting past round 7 had no Hellhound Round at all. The same backport moves it to `level.next_dog_round`, as Der Riese has it. The first 5–7 roll applies only if nothing has set it, and Classic never sets it. Gauntlet and Roguelite Stages on Shi No Numa now get their rescheduled Hellhound Rounds, and with them the Pack Leader.
  - **Anti-stall spots:** Shi No Numa has no `level.enemy_dog_locations`. A hunting Pack Leader goes to `level.enemy_dog_spawns` there, the hound spawners stock adds as each area opens, or to an open zone's rise spot.

- **Melee reach:** `dog_round_start()` sets the global `ai_meleeRange 100` for the hounds, so the Pack Leader's swing reaches further than a regular zombie's. The tracer measures it; measured 22 to 56 units across seven runs, well inside 100. Its hits deal regular zombie damage, so the dvar is left alone.
- **Co-op:** the spawn and health are host-authoritative. Clients see the model, tag FX and HUD through normal replication. A real guest must confirm it (two-player check).
- **Budgets:** zero new FX, sounds, weapons or xmodels. The Pack Leader counts against the stock 32-AI cap with the hounds.
- **Gauntlet:** Hellhound Rounds are rescheduled for high start rounds (`compute_next_dog_round`). Gauntlet starts deep, so nearly every Gauntlet Hellhound Round brings a Pack Leader, and Gauntlet players will see it far more often than Enhanced players.
