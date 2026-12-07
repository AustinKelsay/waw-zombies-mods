---
status: accepted
---

# Class abilities persist through every death-like event

The 2026-12-06 co-op playtest asked that "class abilities carry over after death". v0.9.13 had already put back Titan 2x and Juggernog max health with a 0.5 s watchdog after a revived Titan died in two hits. This ADR covers the rest: every Class keeps all of its abilities through a down, a teammate revive, a Solo Quick Revive save, a bleed-out and respawn, a Stage Transition, a mid-Run join, and a disconnect and rejoin, as host and as client.

## Where the abilities live

A Class is `player.bz_class`. Only a purchase at the Class Altar changes it, and no down, bleed-out or spawn path clears it. Its abilities come in two kinds:

- **Read from the Class when used.** These persist by construction, because nothing caches them: Field Medic revive speed, Titan and Assassin damage multipliers, Assassin Backstab and Ghost Slip-Through gating, Broker points (personal and aura) and Box price.
- **Held as player state.** An engine reset can lose these: Titan's keyed 2x max-health multiplier, `threatbias` and aggro weight, the per-Class loop threads (Medic regen and revive sync, Titan stationary and aggro, Assassin ghost and Backstab), the Class's downed flag, and the HUD badge.

## Decision

1. **Re-apply at each engine reset point.** The spawn hook (`spawned_player`, which stock `spectator_respawn()` sends after `RevivePlayer()`) and the revive hook (`player_revived`) already re-apply the Class. Stock `revive_success()` sends `player_revived` before `reviveplayer()`, so that hook runs before the engine resets the player. The patched `_laststand.gsc` already calls `level.bz_laststand_fn( "revived" )` after `reviveplayer()`, the weapon giveback and the deletion of the revive trigger. That call now also runs `bz_classes_on_revive_settled()`, which clears the downed flag and reasserts the Class. The patched Solo Quick Revive save returns from `PlayerLastStand()` right after its own `reviveplayer()` and never reaches that call, so its `revive_completed( self, self )` call (reviver and revived are the same player only there) runs the same settle.
2. **Reassert only what is missing.** `bz_class_reassert()` re-applies the whole Class only when it is not applied or one of its loops has stopped. Otherwise it puts back only Titan's keyed multiplier, aggro weight and threat bias. Stock `_gameskill` (`coop_player_threat_bias_adjuster()`) rewrites every player's threat bias every 5 s, so on v0.9.13 a Titan's 500 lasted at most 5 s after a purchase or spawn. The watchdog now pins it again within 0.5 s and does not log it, because the rewrite is routine. The multiplier is keyed, so health is 2x and never 4x, and a healthy check restarts no loop. A Field Medic's 23 s regen timer is not reset by it.
3. **Loop heartbeats.** Each Class loop stamps `bz_class_beats[<loop>]` on every pass, at least every 0.5 s. The Medic regen loop now waits in 0.5 s slices and still ticks once every 23 s. A WaW 1.7 script runtime error ends only the thread it happens in, so a loop silent for `bz_class_loop_stale_ms()` (3 s) after the 3 s grace from apply counts as gone, and the Class is re-applied once.
4. **A narrow watchdog where no hook can reach.** `bz_class_watchdog_loop()` runs every 0.5 s, like the v0.9.13 max-health watchdog, and only while the player is up and playing. It never runs while downed, spectating or in intermission. It clears a downed flag left behind when the player is clearly up, and calls `bz_class_reassert()`. Every repair is logged as `BZ_EVENT|CLASS_REASSERTED|player=..;class=..;reason=<not_applied|loop_<name>|titan_health|titan_aggro|stale_downed>`.
5. **Enhanced Mode rejoin.** A Class is bought once per game in Enhanced Mode. `level.bz_class_ledger` maps each player's ledger key (the Gauntlet bridge's GUID-or-name key) to the Class they last bought. A player who drops and rejoins the same game gets it back at connect, without paying (`BZ_EVENT|CLASS_RESTORED|...;source=rejoin`), and it is applied when they spawn. Points are not restored, which is stock behaviour. A new game is a new level, so the ledger starts empty. Zombie Gauntlet keeps using its per-Run `gauntlet_bz_perm` ledger, so this ledger is off there.
6. **Unchanged:** the perk-loss-on-down rule, the Titan stationary timer restarting after a down (standing still must start again once you are up), and a Team Wipe ending the Run and its Classes.

## Considered Options

- **A watchdog only.** Rejected. Hooks at the reset points repair the Class in the same frame, and the watchdog covers only what no hook reaches.
- **Re-apply the whole Class every 0.5 s.** Rejected. It would restart the 23 s Medic regen timer forever and churn the loop threads.
- **Patch stock `revive_success()` to send `player_revived` after `reviveplayer()`.** Rejected. It changes stock ordering that `player_revive_monitor()` (revive points) and other watchers rely on. The existing post-giveback seam already sits at the right point.
- **Persist the Enhanced ledger in a dvar.** Rejected. Dvars outlive the game, so the next game would have to clear them. The level dies with the game on its own.

## Consequences

- Classic Mode is untouched. Every new path is behind `bz_classes_enabled()`, and `level.bz_laststand_fn` is only set when Base Zombies is on.
- The test-profile agent gains `probe class`: the Class, applied Class, downed flag, Titan multiplier, threat bias, aggro weight, aggro-biased zombie count, stationary state, ghosting flag, revive time, health and each loop's heartbeat age.
- Live coverage: `class_persistence_solo_<class>` (a Solo Quick Revive save from a real lethal claw) and `class_persistence_gauntlet_<class>` (one Stage Transition), each with real knife damage, points and health readings against a known target. The teammate revive, bleed-out and rejoin events need a second player. Offline contracts (`tests/test_bz_class_persistence.py`) cover them until a LAN peer runs the co-op scenarios.
