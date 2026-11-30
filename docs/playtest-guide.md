# Playtest Guide: Playtest 2 Batch

What changed since `v0.9.1-playtest.2`, and what to try. Prices are in the [README economy tables](../README.md#enhanced-mode-economy). Terms follow the [glossaries](../GLOSSARY-MAP.md).

## Before you start

- Every co-op player needs identical mod files. Check yours against the build's `SHA256SUMS.txt`, then restart the game fully before joining.
- Enhanced Mode and Zombie Gauntlet set everyone to 90 FOV. The host can change it with `set bz_fov <65-120>` in the console; any other value falls back to 90. Classic Mode keeps the stock FOV.

## Classes

Four Classes. Each costs 7,000 points, swapping costs 7,000 again, and a down never removes it.

| Class | What it does |
|---|---|
| Field Medic | Instant revives with Quick Revive (half the revive time without). Every 23 s adds one reserve magazine (was 15 s) and gives nearby allies a smaller ammo trickle. |
| Titan | 2x max health (440 with Juggernog II), 2x weapon damage while standing still, and draws zombies first. |
| Daredevil | High jump, ground pound, 2.5 s speed burst after a slam, 5x headshot damage, slip-through, and no damage from falls or its own slams. |
| Broker | 2x points, 1.5x points for nearby allies, and half-price Mystery Box spins (475). |

Assassin merged into Daredevil and Sapper is retired. A carried-over Assassin loads as Daredevil; a carried-over Sapper loads as no Class, with no refund.

### Daredevil movement

- **Jump:** aims for 4x the stock jump height.
- **Ground pound:** press **crouch or melee in mid-air**. Prone does nothing. A pound always slams, with a 1.2 s cooldown after impact.
- **Drop slam:** dropping at least 64 units off a ledge also slams, with no input. A jump on flat ground does not.

## New perks

- **Lucky** (Standard Perk, 2,500): each powerup dropped by your kills has a 25% chance to earn one bonus drop, paid out by a later kill of yours. It adds at most one bonus drop per round for the squad.
- **Lucky II** (5,000): 50% chance, at most two bonus drops per round.
- **Grenadier** (Apex Perk, 10,000):
  - Doubles capacity: 8 frags, 8 Cluster Grenades, 8 Molotovs, 6 Monkey Bombs, 4 Portal Grenade charges.
  - Refills half of that capacity at each round start.
  - Doubles grenade damage and blast radius. Cluster Grenades get the same; your own blast against you does not grow.

## Companions (Enhanced Mode only)

Hire Companions at the Arsenal & Squad Station for 2,000 each; players and Companions together never exceed four. They are off in Classic Mode and Zombie Gauntlet.

- **Weapons:** each Companion starts with an SMG. Buy Rifle (3,000), LMG (5,000) and Wonder (10,000) in order, per Companion. Wonder holds a Ray Gun but fires the MG42 plus impact damage.
- **Points:** their kills pay their owner.
- **Aggro and downs:** zombies go for a Companion that is nearer than every player. A Companion has 400 health and loses 45 per hit. At zero it is down for the round and returns at the next round start, beside its owner, with its tier and full health.
- **Line of fire:** they shoot past dropped power-ups and fresh bodies, not through walls or boarded windows.
- **Joining:** when a player joins a full squad, the newest Companion leaves with no refund.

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
- Companions with a guest: the guest's hire, squad line and tier menus, and a join while the squad is full.
- Daredevil 5x headshots from real gunfire.
- A Daredevil jump while climbing a ledge, or through a ladder.
- A second Daredevil jump pressed exactly as you land: it can, rarely, be a normal-height jump.
- The full four Portal Grenade charges with Grenadier (the weapon shows at most two).
