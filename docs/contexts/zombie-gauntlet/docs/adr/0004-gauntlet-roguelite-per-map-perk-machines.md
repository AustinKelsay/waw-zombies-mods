---
status: accepted
---

# Gauntlet Roguelite: per-map Perk Machines replace the Perk Station

_Builds on system-wide [ADR-0004](../../../../adr/0004-perk-carryover-across-stages.md) (perks carry over), [ADR-0005](../../../../adr/0005-modular-feature-gates-in-unified-package.md) and [ADR-0006](../../../../adr/0006-three-mode-architecture-and-unified-gauntlet.md) (dvar-gated modes), and Base Zombies [ADR-0001](../../../base-zombies/docs/adr/0001-in-world-stations-with-popup-menus.md) (Stations) and [ADR-0007](../../../base-zombies/docs/adr/0007-northstar-art-direction-and-visual-asset-contracts.md) (art contracts)._

The operator's 2026-12-06 co-op playtest asked for a mode where the unified Perk Station is gone. Each map keeps its stock perk machines and adds 3 random perks from the ones this mod added, each on its own reskinned machine somewhere on the map, so the squad has to move through the maps to collect perks.

**Gauntlet Roguelite** is Zombie Gauntlet with that one difference. Stages, Cycles, carryover, Classes, Pack-a-Punch, Squad and the Mystery Box are unchanged.

## Decision

- **Mode gate.** `gauntlet_roguelite 1` rides on `gauntlet_enabled 1`; the mode is on only when both are 1 (`maps\_gauntlet_roguelite::roguelite_enabled`). Every Roguelite menu entry sets both, and every other mode entry (Classic, Enhanced, Zombie Gauntlet, the stock map list) writes `gauntlet_roguelite 0`, so a stale flag can never change another mode. Co-op setup shows it as `waw_game_mode 3` (opening setup first clears a stale flag that has no `gauntlet_enabled 1` under it); the lobby return after a Stage Transition and the fresh-Run lock keep it. The flag is not a Run dvar: a new Run of the same mode keeps it.
- **No Perk Station.** `bz_stations_is_station_enabled( "perks" )` is false in Roguelite, so nothing spawns there. The Class Altar, Pack-a-Punch and Squad (Arsenal) Stations stay. The check reads the two dvars inline, adding no cross-file call to `_bz_stations.gsc`. The Station menu handler refuses perk, Perk Tier 2 and Apex rows while the Perk Station is off (`status=station_closed`), so a forged response from the Class, Squad or Pack-a-Punch menu buys nothing.
- **Pool from the catalog.** `bz_get_roguelite_perk_pool()` in `_bz_rules.gsc` is every Standard Perk in `bz_get_standard_perk_ids()` except the four stock perks, then every Apex Perk. A new perk joins with its catalog entry alone. Brawler (from the melee rework) already has its own reskin; any later perk without one in `scripts/bz_vending_reskin.py` uses the plain `bz_vending_generic` machine, and the prompt still names it.
- **Apex Perks are in the pool, at most one per map.** The cap is relaxed only when the pool could not fill 3 machines otherwise. _Operator to confirm._
- **No repeats on consecutive Stages.** The previous Stage's 3 perks are skipped while enough others remain (the pool has 10, 11 with Brawler). The roll is saved in the Run dvar `gauntlet_roguelite_last` at Stage Clear; a new Run or a Team Wipe clears it. A perk can return two Stages later.
- **The host rolls at map load.** The roll and spot pick run in server script before `_load`, and only the rolled machines' models are precached. Machines are server `script_model`s, so every co-op client sees the host's machines. Telemetry, in order:
  - `GAUNTLET_EVENT|ROGUELITE_PERKS|map=;perks=a,b,c;spots=x,y,z;previous=;pool=<pool size>`
  - one `GAUNTLET_EVENT|ROGUELITE_MACHINE|map=;perk=;spot=;zone=;x=;y=;z=;yaw=;wall=;model=` per machine
  - `GAUNTLET_EVENT|ROGUELITE_BUY|player=;perk=;category=;status=;cost=;score=;machine=` per Use
- **Buying at a Perk Machine.** Face the machine within 64 units and press Use. The prompt (`Press [Use] to buy Lucky [2500]`) names the perk and price. A press buys: the first buys Tier 1 at the catalog price, the next buys Perk Tier 2 (2x), and an Apex machine has one tier. A buy needs a fresh press (holding Use buys nothing more) and at least 0.75 s since the last attempt, so a double tap never buys both tiers. Nothing sells to a player who is down, in last stand, reviving (revive bar up, or standing in a downed teammate's revive trigger, as the stock machines refuse), in a Station menu, or after Stage Clear. Purchases go through the Station's own `bz_try_buy_*` and `bz_on_item_purchased`, so prices, HUD icons, loss on a down and Stage carryover (ADR-0004) are exactly the Perk Station's. The mod has no perk limit, so a machine has none.
- **Stock machines.** They work as stock. Once a player owns the stock perk and the machine has power, the same machine offers that perk's Perk Tier 2 through the Roguelite prompt.
- **Feedback.** A buy plays `cha_ching` (refusal `no_cha_ching`) and a short blur. No bottle animation or jingle: Nacht loads no perk bottles or jingles, and adding either costs fastfile weapon or loaded-sound slots that Der Riese and Verrückt do not have.
- **Placement.** Each map lists 5 to 7 spots along its door progression (`roguelite_get_map_spots`), grouped in zones; a map picks 3 spots in distinct zones, so its machines never share an area. Nacht has 3 zones (the start room with 2 spots, the HELP room, the room upstairs over HELP with 2 spots); Verrückt has 5 zones, Shi No Numa 6, Der Riese 7. Each spot is the final origin and facing an in-engine survey measured and photographed (`roguelite_spot_survey_*` scenarios, `ROGUELITE_MACHINE x/y/z/yaw`), and a machine stands exactly there: only its height snaps to the floor, and the trace behind it only reports the wall distance. A few spots stand free in an open room. A spot with no floor is skipped and logged (`ROGUELITE_SPOT_REJECTED`). An offline test keeps every final origin at least 80 units from stock doors, debris, barricade goals, wall buys, stock machines, Mystery Box spots, traps and the melee rework's new wall buys, 55 from spawns, 128 from the remaining Stations and 300 from the other spots. The test knob `gauntlet_test_roguelite_spots` takes `all` or new `id:x:y:z:yaw` spots; only those survey spots search for a wall (sliding back onto one within 96 units).
- **Machine models.** Each machine is `bz_vending_<perk>`: a byte copy of the stock compiled `zombie_vending_sleight_on` xmodel with its material list renamed. The stock mesh, LODs and surfaces ship unchanged, which is how Nacht, with no machines of its own, gets them. Each perk has its own paint colour, its name lettered on the front panel, and its HUD icon in the top badge. The textures come from the stock Speed Cola textures in the game's `iw_*.iwd`, and the build refuses to ship without them. They add zero FX and zero loaded sounds. They build in their own converter GDT (`bz_vending.gdt`) and manifest, apart from the custom weapons; the manifest digest covers the reskin module, the generator it borrows, the stock xmodel and the stock `.iwi` images. The script names the models at run time, which the asset-closure audit cannot see, so the build fails when `_gauntlet_roguelite.gsc` is staged without every `bz_vending_*` xmodel in `mod.csv`.
- **HUD.** The Gauntlet badge reads `ROGUELITE - C<cycle> S<stage>/4`, and under it a `PERK MACHINES` header lists this map's machines, one per line. The badge, the list and every player's buy prompt are destroyed at Stage Clear, Team Wipe and end of game.

## Considered Options

- **A Perk Station that sells only 3 perks per map.** It is simpler, but it misses the point of the request: no walking the map for perks, and no machines.
- **Stock machine models with their stock lights.** The stock machines' glow is FX. Any FX in `mod.ff` takes one of the map's 400 slots, and Der Riese has fewer than 14 to spare (base-zombies ADR-0012).
- **A `trigger_use` per machine.** WaW script cannot spawn a `trigger_use`, so the hint is a HUD prompt, like the Stations'.
- **New machine meshes.** Reskinning the stock machine reads as a perk machine at once and adds no mesh work.

## Consequences

- Nacht has no stock machines. In Roguelite a Nacht Stage offers only its 3 rolled machines: no Juggernog, Speed Cola, Double Tap or Quick Revive there. Stock perks bought on a later map still carry back to Nacht. _Operator to confirm._
- Shi No Numa's stock machines are in its random huts and power on when the hut opens; their Perk Tier 2 is offered there after that.
- Machines are not solid, so they never block zombie paths. They stand against walls, out of the way.
- `gauntlet_roguelite_last` joins the Run dvars cleared by every mode entry and by a new Run.
- Shared files touched: `_bz_rules.gsc` (pool), `_bz_stations.gsc` (Perk Station gate), `_gauntlet_hud.gsc`, `_gauntlet_mode.gsc` (one pre-init call), the menus and `build_mod.py`. The mode's own logic is in `_gauntlet_roguelite.gsc` and `scripts/bz_vending_reskin.py`.
