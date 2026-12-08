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
5. **Readable with zero added FX.**
   - It carries the Hellhound eye-glow and fire-trail FX on its tags. Shi No Numa and Der Riese already precache those, and they are the only maps it appears on.
   - It arrives with the stock Hellhound spawn lightning.
   - A `PACK LEADER` callout and a health bar appear in the North Star HUD lane while it lives (ADR-0007 HUD contract).
   - _Placed by #269:_ the callout and a 120 x 6 bar sit in the top-right lane below the Companion `SQUAD` lines, at lane y 132 and 150 (+18 in Zombie Gauntlet, below its badge). They are three level HUD elements, removed on its death, at round end and at end of game. The effects ride linked `tag_origin` models on `J_Eyeball_LE` and `tag_origin`, as the stock hounds' do. A map whose stock scripts load no Hellhound effects shows the HUD without the effects.
   - Its model is one of the map's stock zombie models; the FX and HUD carry its identity.
6. **Starting tuning, expected to change after playtests:**
   - **Health:** 8x that round's zombie health, times 1 + 0.5 for each player past the first, with a minimum of 4,000. Solo at round 10 that is 8,360; four players at round 15 get 33,580.
   - **Movement:** the stock run cycle, never sprint, so players can kite it while the hounds bring the speed.
   - **Hits:** it hits for 2x a regular zombie.
   - **Pushback:** War Club knockback, the Portal Grenade's teleport and the Cryo Cannon's full freeze do not move or stop it. Cryo slows it instead.
   - **Assassin:** Ghost Slip-Through never passes through it.
   - **Kill reward:** a guaranteed Bonus Points Power-up (ADR-0014) where it dies, plus 500 kill points to the killer.
7. **Anti-stall.** If it makes no progress toward any player for 20 s, it is moved to the nearest active zombie spawn point. A stuck Pack Leader therefore cannot hold the round open forever.
   - _Refined by the #267 tracer:_ "nearest" means nearest the closest player. Once the Pack Leader is past a window it goes to the nearest active Hellhound spawn point instead (Der Riese's zone-managed hound spots, inside the open zones). A window spawner is outside the barriers, and a zombie already hunting cannot path back in from there. A Pack Leader still outside goes to a window spawner.
8. **The Zombie Variant seam.** Spawning, the animname alias, the health formula, the tag FX and the HUD callout live in one Zombie Variant module keyed by variant id (`pack_leader` first). #106's Elites become more variants on that module, not a second system.

## Considered and rejected

- **A Boss on Nacht and Verruckt too, using a "Boss round" in place of dogs.** The operator ruled it out for now. Those maps have no hound assets or FX, and pulling the Hellhound FX into `mod.ff` costs FX slots (ADR-0012 measured Der Riese at under 14 to spare).
- **A script flag instead of the `boss_zombie` animname.** Each stock exemption (Nuke, Insta-Kill, Wunderwaffe) would then need its own build-time patch, and later stock-derived code would not know about the flag. The animname alias is the smaller, stock-shaped change. It is the fallback if the live tracer finds an animname consumer the alias misses.
- **Bosses in ordinary rounds.** Without the Hellhound Round's pacing they would compete with #106's Elites for the same slot. The operator chose to keep them in Hellhound Rounds.

## Consequences

- **Shi No Numa (found by the #267 tracer):** Shi No Numa's 2008 scripts have no `boss_zombie` branch. Its `get_enemy_count()`, Nuke, Insta-Kill and Wunderwaffe treat the Pack Leader as an ordinary zombie, so decision 3's exemptions hold only on Der Riese. The tracer ships on Der Riese alone; #268 adds Shi No Numa with its own exemptions (the variant flag `bz_variant_id`, as under "Considered").

- **Melee reach:** `dog_round_start()` sets the global `ai_meleeRange 100` for the hounds, so the Pack Leader's swing reaches further than a regular zombie's. The tracer measures it; if it feels unfair, the Pack Leader's hit damage comes down rather than the dvar.
- **Co-op:** the spawn and health are host-authoritative. Clients see the model, tag FX and HUD through normal replication. A real guest must confirm it (two-player check).
- **Budgets:** zero new FX, sounds, weapons or xmodels. The Pack Leader counts against the stock 32-AI cap with the hounds.
- **Gauntlet:** Hellhound Rounds are rescheduled for high start rounds (`compute_next_dog_round`). Gauntlet starts deep, so nearly every Gauntlet Hellhound Round brings a Pack Leader, and Gauntlet players will see it far more often than Enhanced players.
