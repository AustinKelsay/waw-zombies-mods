# Playtest Guide: Playtest 2 Batch

What changed since `v0.9.1-playtest.2`, and what to try. Prices are in the [README economy tables](../README.md#enhanced-mode-economy). Terms follow the [glossaries](../GLOSSARY-MAP.md).

## Before you start

- Every co-op player needs identical mod files. Check yours against the build's `SHA256SUMS.txt`, then restart the game fully before joining.
- Enhanced Mode and Zombie Gauntlet set everyone to 90 FOV, as in the last playtest. The host can change it with `set bz_fov <65-120>` in the console before starting the map; any other value falls back to 90, and a later change shows at each player's next spawn or revive. Classic Mode keeps the stock FOV.

## New prices

| Item | Now | Before |
|---|---|---|
| Any Class | 7,000 | 5,000 |
| Any Apex Perk | 10,000 | 8,000 |
| Any Perk Tier 2 | 2x its Standard Perk's price | 5,000 |

## Classes

Four Classes. Each costs 7,000 points, swapping costs 7,000 again, and a down never removes it.

| Class | What it does |
|---|---|
| Field Medic | Instant revives with Quick Revive (half the revive time without). Every 23 s adds one reserve magazine (was 15 s) and gives nearby allies a smaller ammo trickle. |
| Titan | 2x max health (440 with Juggernog II), 2x weapon damage while standing still, and draws zombies within 512 units first. |
| Daredevil | High jump, ground pound, 2.5 s speed burst after a slam, 5x headshot damage, you walk through zombies that touch you, and no damage from falls or its own slams. |
| Broker | 2x points, 1.5x points for nearby allies, and half-price Mystery Box spins (475). |

Assassin merged into Daredevil and Sapper is retired. A carried-over Assassin loads as Daredevil; a carried-over Sapper loads as no Class, with no refund.

### Daredevil movement

- **Jump:** aims for 4x the stock jump height.
- **Ground pound:** press **crouch or melee in mid-air**. Prone does nothing. You need 24 units of height; a press below that waits for it. Once the dive starts it slams when it lands, unless a teleport cancels it. Cooldown after impact: 1.2 s.
- **Drop slam:** dropping at least 64 units off a ledge also slams, with no input. A jump on flat ground does not.

## New perks

- **Lucky** (Standard Perk, 2,500): each powerup dropped by your kills has a 25% chance to earn one bonus drop, paid out by a later kill of yours. It adds at most one bonus drop per round for the squad.
- **Lucky II** (5,000): 50% chance, at most two bonus drops per round.
- **Grenadier** (Apex Perk, 10,000):
  - Doubles capacity: 8 frags, 8 Cluster Grenades, 8 Molotovs, 6 Monkey Bombs, 4 Portal Grenade charges.
  - The counter shows up to 4 frags; the rest refill it. A frag wall-buy only works below 4.
  - Refills half of that capacity at each round start.
  - Doubles grenade damage and blast radius. Cluster Grenades get the same; your own blast against you does not grow.

## Companions (Enhanced Mode and Zombie Gauntlet)

Hire Companions at the Arsenal & Squad Station for 5,000 each; players and Companions together never exceed four. They are off in Classic Mode.

- **Weapons:** each Companion starts with a Rifle. Buy SMG (3,000), LMG (5,000) and Wonder (10,000) in order, per Companion (23,000 in all). Each tier out-damages the one before it on every map. Wonder holds a Ray Gun but fires the MG42 plus impact damage.
- **Points:** their kills pay their owner.
- **Aggro and downs:** a zombie goes for a Companion in sight within 512 units when it is nearer than every player (a Titan counts at half distance). Hellhounds only bite a Companion they pass. A Companion has 400 health and loses 45 per hit. At zero, or when its owner bleeds out, it is down for the round and returns at the next round start, beside its owner, with its tier and full health. Standing Companions heal fully at each round start.
- **Line of fire:** they shoot past dropped powerups and fresh bodies, not through walls or boarded windows.
- **Joining:** when a player joins a full squad, the newest Companion leaves with no refund.
- **Gauntlet:** your Companions and their tiers come with you to the next Stage, beside you and at full health, even if they or you were down. If the squad has grown past four players and Companions, the newest hires stay behind, whoever owns them; that also applies when a player drops and rejoins, or spawns late, with older Companions. A Team Wipe or a new Run clears them.

## Weapon balance

| Weapon | Now | Before |
|---|---|---|
| Acid Sprayer damage | About 30% lower, direct hits and puddle ticks | |
| Acid Sprayer brittle | 1.25x damage taken | 1.5x |
| Cryo Cannon blast | 40% higher | |
| Cryo Cannon freeze | 5 s | 4 s |
| Cryo Cannon max chain (base / PaP / Double PaP) | 9 / 12 / 16 | 7 / 10 / 14 |

## Zombie Gauntlet

- **Map World State:** bought doors and debris, and the power switch, are remembered per Stock Map for the rest of the Run. When a later Cycle revisits a map, they are already open and on before the Prep Phase. Restoring them costs nothing. The first visit to each map starts closed. A Team Wipe or a new Run clears it. Nacht der Untoten and Shi No Numa have no power switch.
- **Portal Grenade:** if you own it, you hold it with full charges from the start of the 45 s Prep Phase instead of getting it back at the next round start.

## Not verified live yet

Treat these as the things most worth trying, and report what you see:

- Anything a joining client sees or does. No co-op or client view of this batch has been checked on a real second machine.
- Companions with a guest: the guest's hire, squad line and tier menus, a join while the squad is full, and the Gauntlet carryover through the co-op lobby (solo is proven).
- Grenadier with Molotovs, Monkey Bombs and Cluster Grenades (frags are proven).
- The `bz_fov` override, and that it stays after a revive (the default 90 is proven).
- Daredevil 5x headshots from real gunfire.
- A Daredevil jump while climbing a ledge, or through a ladder.
- A second Daredevil jump pressed exactly as you land: it can, rarely, be a normal-height jump.
- The full four Portal Grenade charges with Grenadier (the weapon shows at most two).
