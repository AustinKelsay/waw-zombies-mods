# Base Zombies

Modular gameplay enhancements layered onto the vanilla four-map Nazi Zombies experience, designed to stand on their own. Zombie Gauntlet always runs with Enhanced Mode on, so every enhancement also plays inside the Gauntlet.

## Language

### Structure

**Base Experience**:
The core single-map Nazi Zombies survival loop across the four Stock Maps before layering on standalone progression modes such as Zombie Gauntlet.
_Avoid_: Vanilla loop, Standard game, Regular zombies

**Enhancement**:
A scoped, modular gameplay improvement added to the Base Experience that can be reasoned about, tested, and toggled independently before composing with other mods.
_Avoid_: Tweak, Mini-mod, Addon, Patch

**Station**:
A physical in-world interactive terminal or kiosk spawned at curated coordinates on a Stock Map where players purchase perks, Classes, upgrades, or Companions: the Specialty Perk Station, the Class Altar, the Pack-a-Punch Station and the Squad Station.
_Avoid_: Vendor, Menu shop, Console command

**Squad Station**:
The Station that hires and upgrades Companions, and nothing else. It is not spawned when Companions are off. It replaced the Arsenal & Squad Station (ADR-0011).
_Avoid_: Arsenal, Arsenal & Squad Station

### Perks & Classes

**Standard Perk**:
A core perk purchased during a match and lost when downed (the four stock perks plus Stamin-Up, Mule Kick, Armor Piercing, Lightweight, and Brawler). The mod's perk catalog (`bz_get_standard_perk_ids`) lists them; a perk added there joins every list built from it.
_Avoid_: Normal perk, Basic perk

**Perk Tier 2**:
A second-level upgrade applied to an already-owned Standard Perk, enhancing its effect until the player goes down. It costs twice that Standard Perk's price.
_Avoid_: Super perk, Pro perk, Upgraded perk

**Apex Perk**:
A high-cost (10,000-point) late-game perk granting a powerful passive or survivability effect (Double Ammo, Lightweight Heavy, Second Chance, Blast Shield, Grenadier, Lucky). No Perk Tier 2; lost on a down.
_Avoid_: Expensive perk, Mega perk, Ultra perk

**Class**:
A 7,000-point permanent-until-swapped player archetype (one active per player, never lost on down, swappable at a Station): Field Medic, Titan, Assassin, or Broker. Sapper was retired (ADR-0008); Daredevil was renamed Assassin and lost its jump kit (ADR-0009). Bought once per game in Enhanced Mode (a player who drops and rejoins gets it back) and once per Run in Zombie Gauntlet.
_Avoid_: Class perk, Role, Loadout

**Class Persistence**:
A Class keeps every one of its abilities through each death-like event: a down, a teammate revive, a Solo Quick Revive save, a bleed-out and respawn, a Stage Transition, and a drop and rejoin (ADR-0010). The abilities are re-applied at each engine reset point, and a 0.5 s watchdog puts back only what is missing, so nothing stacks.
_Avoid_: Class carryover (that is the Gauntlet ledger's part only), Class respawn

**Lucky**:
A 10,000-point Apex Perk: a Power-up dropped by the owner's kill has a flat 33% chance to earn one bonus drop on a later kill of theirs, with one extra drop allowed per round for the squad. No Perk Tier 2; lost on a down.
_Avoid_: Luck perk, Drop perk

**Lightweight**:
A Standard Perk (2,500) giving a longer sprint and no fall damage; Perk Tier 2 adds a 3x jump (117 u apex, from the 39 u stock jump).
_Avoid_: Jump perk, Feather perk

**Brawler**:
A Standard Perk (2,500) for melee: every melee hit (knife, Bowie, War Club smash and cleave, landing smash, Assassin Backstab, Blade Boomerang) deals 1.5x damage, and 2.5x at Perk Tier 2 (Brawler II, 5,000), which also turns the War Club swing into the heavy smash. It replaced the PaP Knife, PaP Bowie and PaP War Club (ADR-0011).
_Avoid_: Melee perk, PaP melee, Knife upgrade

**Slide**:
A Base Zombies Enhancement for every player in Enhanced Mode and Zombie Gauntlet: crouching during a grounded sprint carries the sprint's speed into a short crouched slide that slows to an ordinary crouch. One jump press during a Slide jumps out of it with the Slide's speed (a Slide Jump; Lightweight II makes it its own higher jump). WaW gives script no Co-op jump-button read, so any grounded stand-up during a Slide, the crouch key included, is the jump. The `bz_slide_enabled 0` Feature Gate turns it off.
_Avoid_: Dive, Dolphin dive, Knee slide

**Assassin**:
The Class with 5x headshot damage, Ghost Slip-Through past zombies, and Backstab.
_Avoid_: Daredevil (the old name; a carried-over `daredevil` loads as Assassin)

**Backstab**:
The Assassin passive: a melee swing (knife, Bowie, War Club) also hits zombies right behind the player, for the same damage as the forward swing (Brawler included), and never a zombie the forward swing already hit. A Blade Boomerang throw is not a swing.
_Avoid_: Rear attack, Back hit

**Broker**:
The economy Class: 1.5x points for the Broker, 1.25x for teammates within 384 units, and Mystery Box spins at half price (475). Retuned from 2x and 1.5x after Playtest 4. Double Points still multiplies these; Bonus Points ignores them.
_Avoid_: Banker, Points Class

**Grenadier**:
An Apex Perk that doubles grenade and special-grenade capacity, refills 50% of that capacity at each round start, and doubles grenade damage and blast radius.
_Avoid_: Demolitions perk, Bomb perk

### Weapons, Upgrades & Squad

**Double Pack-a-Punch**:
A second tier of Pack-a-Punch applied to an already Pack-a-Punched weapon for an additional stat and ammo upgrade (separate from Elemental Weapons).
_Avoid_: Overclock, AAT, Elemental PaP

**Elemental Weapon**:
A wonder-tier weapon embodying one of the four elements—Fire (Enhanced Flamethrower), Electricity (Wunderwaffe DG-2), Acid (Acid Sprayer), or Frost (Cryo Cannon).
_Avoid_: Element attachment, Elemental ammo

**Special Weapon**:
A non-elemental bespoke weapon or tactical gear item expanding combat roles beyond standard firearms (War Club, Multi-Crossbow, Blade Boomerang, Portal Grenade). The Acid Sprayer, Cryo Cannon and Multi-Crossbow are the special primaries; no Station sells them, and the Mystery Box offers them (ADR-0012).
_Avoid_: Gadget, Bonus gun

**Mystery Box Union**:
In Enhanced Mode and Zombie Gauntlet, every Stock Map's Mystery Box offers one copy of every gun from all four maps' boxes and walls, plus the Acid Sprayer, Cryo Cannon and Multi-Crossbow. A gun the map lacks is an **Import**. Classic Mode keeps the map's stock box (ADR-0012).
_Avoid_: All-weapons box, Global box, Shared loot pool

**Wonder Weapon**:
A Mystery Box gun drawn at a third of the odds of any other: the Ray Gun, Wunderwaffe DG-2, Acid Sprayer, Cryo Cannon and Multi-Crossbow (ADR-0012).
_Avoid_: Rare gun, Legendary, Super weapon

**Melee Slot**:
The one melee weapon a player carries, beside the primary weapons and never using a primary weapon slot: the Combat Knife (the default), the Bowie Knife, the War Club, or the Blade Boomerang. Buying another melee weapon replaces the one in the slot; it is kept through downs and Gauntlet Stages (ADR-0006, ADR-0011). The melee input throws a Blade Boomerang, and while it is in flight the melee is the Combat Knife.
_Avoid_: Knife perk, Secondary melee, Melee weapon slot

**Wall Buy**:
A weapon or item bought from a wall: its model hangs on the wall, a hint shows its name and price, and holding Use buys it. Besides the stock wall weapons, the mod adds wall buys for the Bowie Knife (except on Der Riese, which already has one), the War Club, the Blade Boomerang and the Portal Grenade on every Stock Map, plus the PaP Cluster Grenade in Der Riese's spawn courtyard below its Pack-a-Punch room, sold once Pack-a-Punch is linked (ADR-0011).
_Avoid_: Chalk buy, Wall weapon station

**Companion**:
A hireable AI squad ally, available in Enhanced Mode and Zombie Gauntlet (never in Classic Mode), that follows its owner, keeps purchased weapons permanently, misses some of its shots, earns its owner no points (its kills still count as the owner's for drops and Insta-Kill), respawns each round if killed, and never blocks player movement or gunfire (capped at 4 total squad members including human players).
_Avoid_: Bot, Mercenary, Turret

**Companion Weapon Tier**:
One step of a Companion's weapon progression (Rifle, SMG, LMG, Wonder), bought in order per Companion at the Squad Station and kept across rounds. Each tier fires a stock bullet weapon of the current Stock Map; the Wonder tier holds the Ray Gun, fires the LMG weapon, and adds scripted impact damage to zombies, with the Ray Gun's own flash, sounds, impact and cadence. Each tier has its own miss chance and spread (Rifle 20%/3u, SMG 25%/5u, LMG 30%/6u, Wonder 20%/3u).
_Avoid_: Companion level, Loadout, Companion gun

**Squad Order**:
A command shared by one player's Companions: Fire at Will, Spare Crawlers, or Hold Fire. The owner cycles orders by looking at their own Companion and holding then releasing Use; orders reset when the owner is downed or has no Companions, and at the start of every Gauntlet Stage (back to Fire at Will).
_Avoid_: Companion command, Bot order

**Companion Down**:
A Companion at zero health, or one whose owner bled out. It is hidden, does not fire, and draws no zombies until the next round start, when it returns beside its owner with its Companion Weapon Tier and full health. It keeps its squad slot.
_Avoid_: Dead Companion, Companion death

**Squad Cap Reconciliation**:
Releasing the newest Companions, whoever owns them, when a joining player would push the squad past four members. A joining player counts from the moment they connect. The released Companion and its tiers are not refunded.
_Avoid_: Kick, Despawn

**Companion Carryover**:
Redeploying each owner's Companions, with their Companion Weapon Tiers and full health, on the next Stage of a Zombie Gauntlet Run, or in the same Stage when their owner drops and rejoins. Cleared by a Team Wipe or Run Reset; never applies in Enhanced Mode. When the squad no longer fits, the newest hires are left behind without a refund.
_Avoid_: Companion save, Squad transfer

### Enemies & Power-ups

**Hellhound Round**:
The stock special round on Shi No Numa and Der Riese where Hellhounds replace zombies and the last hound drops a Max Ammo. Nacht der Untoten and Verruckt have none. Zombie Gauntlet reschedules them for high start rounds.
_Avoid_: Dog round (fine in speech, not in docs), Special round

**Zombie Variant**:
A stock zombie actor that the mod respawns or promotes with its own health, readable FX, HUD callout and rules, keyed by a variant id. It uses no new AI, animations or FX. The Pack Leader is the first; Elites are more (ADR-0013, ADR-0015).
_Avoid_: Custom zombie, New enemy type, Special zombie

**Pack Leader**:
The Boss Zombie Variant: one per Hellhound Round at round 10 or later, on Shi No Numa and Der Riese, outside Classic Mode. It is a very tough zombie that hits like a regular one, with Hellhound eye glow and fire trail. It uses the stock `boss_zombie` path, so Nuke and Insta-Kill don't kill it. It holds the round open until killed and always drops Bonus Points (ADR-0013).
_Avoid_: Boss dog, Mini-boss, Elite (an Elite is #106's ordinary-round variant)

**Elite**:
An ordinary-round Zombie Variant: a promoted stock zombie with one readable rule. From round 12, outside Classic Mode and never in a Hellhound Round, the round promotes some of its own fresh zombies into Elites, so no AI is added and the round ends as stock does. Each pulses a stock effect and has a line in the top-right HUD lane. Killing one pays a 200-point bounty and one random Power-up inside the stock per-round drop cap (ADR-0015). They run on all four Stock Maps, in Enhanced Mode, Zombie Gauntlet and Gauntlet Roguelite alike, keyed on the round number: `min( cap, 1 + floor( ( round - 12 ) / 6 ) )` a round, the cap 3 for 1–2 players and 4 for 3–4, each with +25% health per player past the first.
_Avoid_: Mini-boss, Special zombie, Boss (a Boss is the Pack Leader)

**Brute**:
The armoured Elite: 4x the round's zombie health, the stock run cycle (never a sprint) and 1.5x hits. Bullets anywhere but the head or neck deal half damage; headshots, explosives and melee deal full. Electrical sparks pulse on its back and a `BRUTE` line shows in the HUD (ADR-0015).
_Avoid_: Tank, Heavy, Juggernaut (Juggernog is a Perk)

**Charger**:
The fast Elite: 2x the round's zombie health, the stock sprint cycle at 1.25x playback and regular hits. The 1.25x is its base speed, so every slow scales from it (Cryo brings it to 0.625). Answered by slows and distance. Blood mist pulses on its head and a `CHARGER` line shows in the HUD (ADR-0015).
_Avoid_: Runner, Sprinter

**Volatile**:
The bursting Elite: 3x the round's zombie health and stock movement. Fire and acid deal a quarter of their damage. 0.75 s after it dies it bursts within 160 units: players take a flat 40, and zombies take the round's zombie health, credited to its killer. A Cryo-chilled or Nuked one does not burst. A green pulse marks it and a `VOLATILE` line shows in the HUD (ADR-0015).
_Avoid_: Exploder, Bomber

**Power-up**:
A glowing drop from a killed zombie that the first player to touch it grabs for the squad: the stock Max Ammo, Insta-Kill, Double Points, Nuke and Carpenter, plus the mod's Bonus Points.
_Avoid_: Powerup (in prose), Drop item, Pickup

**Bonus Points**:
The mod's Power-up: every player gets 50 x the current round in points (500 to 2,500), and no multiplier changes that amount. It joins the stock drop pool at equal weight on all four Stock Maps outside Classic Mode, and every Pack Leader drops one (ADR-0014).
_Avoid_: Cash drop, Points bonus, Free points
