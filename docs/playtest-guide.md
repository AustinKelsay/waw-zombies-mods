# Playtest Guide · v0.30.0

Bring a friend to check perk ownership after a death and compare the two Gauntlet modes. For a plain-language tour of every feature, see the official player guide ([docs/guide/](guide/README.md)). Prices are in the [README economy tables](../README.md#enhanced-mode-economy). Terms follow the [glossaries](../GLOSSARY-MAP.md).

## Before you start

- Host: add `+set logfile 2` to the game's Steam launch options so the session keeps a console log to attach to feedback.
- Every co-op player needs identical mod files. Check yours against the build's `SHA256SUMS.txt`, then restart the game fully before joining.
- Enhanced Mode and Zombie Gauntlet set everyone to 90 FOV, as in the last playtest. The host can change it with `set bz_fov <65-120>` in the console before starting the map; any other value falls back to 90, and a later change shows at each player's next spawn or revive. Classic Mode keeps the stock FOV.

## What to try

### Survival and recovery in v0.30.0

- Start regular Gauntlet. Look for the full Perk Station. After Stage 1, check that play continues without Directives, Bounties or a Boon menu. Try Requisitions from Stage 5.
- Have both players buy Juggernog. As the guest, bleed out, watch the host, then respawn. Check that Tier I costs 2,500 again and Tier II stays locked until you buy it. Check that the host keeps their perk.
- If you get stuck on scenery, stop moving, look straight up and hold **Use** for three seconds. You return to a nearby clear spot you stood on recently. If the path is blocked you stay put. A successful recovery has a 60-second cooldown.
- Fire the Acid Sprayer twice at the same spot. Overlapping pools from one player share one damage tick per target every quarter second. A second player contributes their own damage.
- Try Roguelite on the same maps. Pick a Boon in the next Prep after a clear. Check for a Directive and a Bounty from Stage 2. Compare your two runs in **History**.

### Co-op recovery and effects in v0.24.0

- As the guest, buy a melee weapon and Portal Grenades. Use one throw, go down and have your partner revive you. Check the melee icon, swing once and try the remaining throw. You should keep your weapon and unused throws.
- Repeat with a Boomerang in flight. This time, bleed out and spectate. On returning to play, check that you can throw and catch the blade again and the HUD shows the right weapon.
- On Der Riese or Shi No Numa, fire two Acid Sprayers at the same patch. Check that both players see the glow after firing stops. Freeze a crowd with Cryo and look for a visible freeze on each zombie. Extra flashes are limited when many effects overlap. Save both logs if either view loses effects.

### Station and equipment visuals

- For a quick Solo check, open Mission Select, then Nazi Zombies and choose **ENHANCED: NACHT**. The Perk Station is free to reach in the first room, just left of the barred window. The Enhanced Mode shortcut on the Solo menu starts Der Riese.
- On Nacht, buy a perk and close the menu. Watch the tap turn and the green stream reach the grate. On maps where you drink from a bottle, the pour waits for the drink to finish. A refused purchase should leave the tap shut.
- Check the brass ring at the Class Altar, the centre drawer under the Squad Station's guard and the wheel below the Pack-a-Punch rollers. The ring should stay on the ruler. The drawer should slide shut. The wheel's white mark should return to its starting point. Listen for a single click when the moving parts settle.
- At the Specialty Perk Station, read the exact balance at the top. Try a perk you cannot afford. The message at the bottom should tell you the shortfall and you should keep every point. If the team gets Bonus Points while the menu is open, check that the new total and the Buy buttons agree. Close the menu with Use held down. It should stay closed until you release the key and press it again.
- Wait by the Perk Station for 20 seconds. Look left on Nacht and right on the other three maps. The flap below the Nacht fan should close while the blades are still turning. On Verrückt, compare the red windows above the ward lamp with the white ones after power. Watch the wires light up in sequence in Gauntlet. On Shi No Numa, look for a small splash under each drip. On Der Riese, watch the striped band and the red cap rise as the gauge drops. Listen for the hiss and look for a short puff in solo.
- In Gauntlet Roguelite, look for the same wall fitting, even when all three Perk Machines appear elsewhere. The fitting should move and make a sound without offering a purchase. Check the nearby Perk Machine for a clear view and a working prompt if one appears there.
- In Roguelite, check the round sign against the machine’s name. On Verrückt and Der Riese, look for three yellow bolts in the right window before power. After the switch, all three machines should show bottles. Buy both tiers at a Standard Perk machine. Only that rack should advance. Listen for one glass clink when each tray lands. The bottles should settle without jumping back up. On Nacht it moves immediately. On the other maps it waits for the drink to finish. A refused or refunded purchase should leave it still.
- Hire three Companions. Count the amber marks under the chevrons and look for a loop aerial, two spare cells and a reel. Let them rest for ten seconds. Look for a tilt, a double take and a glance down. Step about a metre and a half to one side. Check that they glance your way at slightly different times, then face forward. Give an order midway through a glance. Watch for three nods in quick succession. Start walking again and check that nobody waits to finish the nod.
- After a Second Chance save, stand still. Check that INVULN disappears after two seconds and the remaining status text moves into the gap. Try opening a Station again.
- At the start of a Gauntlet Stage, check that the short build notice leaves the Stage and Next Map badge readable.
- In co-op, compare both players’ views when one player goes down near an idle squad. The reaction should never delay movement or interrupt an order.

From v0.22.0

- Hire a Companion at the Squad Station and close the menu. Watch the brass gear turn with the vise handle, ease back one tooth and return to rest.
- Look for the brass pipes along the Perk Station, the cables behind the Class Altar and the raised pipe on the Pack-a-Punch press. Watch for a short puff at the Perk Station and a spark at the Altar after a purchase.
- Walk past an idle Companion. Watch them glance toward you and turn back. Lead them around a corner and down stairs, then stop and check their last step.

Also worth checking from v0.21.0

- Stop moving with the squad nearby. After a few seconds each Companion should glance to one side and ease back without sliding. Change direction and watch for a smooth start and stop. On stairs, check that they stay on the right floor.
- Try to buy a perk with 500 points. The lamp should go dark briefly. Buy it with enough points and the lamp should flicker, then shine through the stroke. Watch for two groups of dust stirring by the glass.
- Wait near a quiet Station for 20 seconds. Listen for a draft on Nacht, a relay on Verrückt, dripping water on Shi No Numa or a turbine on Der Riese. The sound should fade as you walk away.
- Stand still at each Station for eight seconds. A small strip of colored glass should brighten and dim silently. Listen for a hiss at the Perk Station, ticking rails at the Class Altar, a creak at the vise and a motor winding down at the press. Each paid cycle ends with one latch click. Declined purchases should make no mechanical sound.
- With a Companion behind you, double back past them. Watch for a backward step, a sidestep into the turn and a forward run. Check that they settle smoothly when you stop.
- Watch the two pressure gauges for a few seconds. Each hand should tick occasionally. On Nacht, buy a perk and close the menu to see the three brass slides drop. On the other maps, the lamp lights while you drink. The striped covers and brass slides should move once the bottle is down. Buy a Class and close the menu to see the ruler cross the blue map and return.
- Hire a Companion. The vise handle should turn, pause and unwind when the menu closes. Opening the menu or being short on points should leave the vise still.
- On Nacht, Verrückt or Shi No Numa, buy a Pack-a-Punch upgrade. Leave the menu open for a few seconds, then close it. The two rollers should turn in opposite directions for three seconds while the band rises and falls on the violet tube. A declined purchase should leave them still. Der Riese keeps its original machine.
- In a dark room, compare the one-bar and two-bar markings on the three custom primaries after each upgrade.
- Watch the portal crystal rise, hover, then spin faster and sink before the portal closes. Check a Companion’s side lights from an angle in Verrückt’s courtyard, especially when dust blows through.

### Boons

New in v0.19.0

- Clear Stage 1 in Roguelite. Pick one of three Boons in the next Prep. In co-op, make different picks. Verify both players keep their own benefits after a down and another map change.
- Press Esc or let Prep expire. The same choices should return next Prep. Each completed Stage earns one pick. You can spend one per Prep. Once you have four Boons, you’ll see two choices, then the final one. A team wipe clears them all.
- Check Deadeye (+10% headshot damage), Sprinter (+10% movement speed), Scavenger (+20% reserve capacity on refills), Survivor (+10% maximum health), Engineer (25% less cooldown on traps you start) and Tycoon (+10% points earned). Check that the Bounty still pays its fixed amount.
- Try two Acid Sprayers on a crowd. Check the puddle glow and watch for missing effects. Interrupt a War Club swing before it comes up and check for a late hit.

### Gauntlet polish

New in v0.18.0

- Bring a full perk row and three Companions into a later Stage on Der Riese or Verrückt. Check that the Prep timer, machine list in Roguelite and STATUS all stay visible.
- Leave one kill on a Bounty, then have your teammate finish it. Check the last kill count and the points on both screens. For Untouchable, have one player take a hit and look for RETRY on both screens until the next round.
- Try ground and landing swings with the War Club. Check that your previous weapon returns and that you can still see the edge of each hit.
- On Shi No Numa, compare a round with the War Club alone to one with both players using effects at once. If any effect disappears, save both console logs and note the round and whether anyone was down.

From v0.17.0

- Check the [Bounty](#bounties-and-requisitions) on STATUS with a teammate. Take turns adding kills, compare the reward on both screens, and try a late join.
- At Stage 5, buy each Requisition and try buying it twice. Check the shared Supply Drop limit and the personal limits after a revive and at Stage Clear.

From v0.16.0

- Check the [Directives](#stage-directives) on arrival in Roguelite. Compare the badge with your teammate’s, including after a map change.
- Reach Stage 9 with a full squad and check that you can see both rules, the next map and the Elite names.
- Check your balance after shopping under Bargain Bin and on the next map when prices return to normal.

From v0.15.0

- Follow a Companion through a turn and watch it catch up. Check that its stride changes with speed and the reload ends as it resumes firing.
- Follow the violet crystal from the throw to the open portal. Look for a single crystal all the way to the light.
- Compare the Station colours, Roguelite signs and upgrade finishes with the player guide. Check the two amber chevrons in fog.
- Check the new one-line squad and Elite displays with a full loadout.

Earlier playtest checks

- Fight a **Pack Leader**: reach round 10 on Shi No Numa or Der Riese and wait for a Hellhound Round, or play a Zombie Gauntlet Run there.
- Grab **Bonus Points** drops on any map, and judge whether the payout feels right.
- Play the **Broker** after its retune, next to another Class, and say whether it still feels worth 7,000.
- Carry a full kit (many perks, Pack-a-Punched guns, Companions) into the next Gauntlet Stage. v0.11.1 fixes the arrival that dropped the host to the main menu with a server command overflow (#294).
- Own lots of perks, go down, and buy some back: every perk icon should show bottom-left, always in the same order (stock perks, then the other perks, then Apex Perks), with no gaps or overlaps (#384). The Roguelite machine list is now one line, and the Prep Phase banner shows the round and the current Directives.
- Play a late Gauntlet Roguelite Stage with a full kit, a squad and several Elites up, and check the top right (#407). Your squad and its order are one line, `SQUAD 3: SMG LMG WONDER - FIRE AT WILL`. Every live Elite shares one line, `BRUTE / CHARGER / VOLATILE`, each name in its kind's colour. The `PERK MACHINES` list shows only during the Prep Phase; on a Stage with no Prep Phase (the first), it shows for the first 45 seconds. Say whether anything on screen goes missing, and whether you miss the list later in the Stage.
- On Verrückt, Shi No Numa and Der Riese, buy a perk at a Roguelite Perk Machine, at the Specialty Perk Station and as a Tier 2 at a stock machine: each plays the perk-bottle drink first (a stock bottle; see the table below), then the perk works and you are back on the gun you held (#394). Try it holding a Wonder Weapon, mid War Club swing, and with Mule Kick's third gun. Go down mid-drink: the points come back. Nacht still has the cha-ching and blur.
- Use the **Flamethrower** and **Acid Sprayer** after their 30% damage cut ([Weapon balance](#weapon-balance)), and say whether they now sit with the other Wonder Weapons.

1. Start a Zombie Gauntlet Run and buy guns. They come with you to the next Stage.
2. Pack-a-Punch a gun and check it is still upgraded on the next Stage.
3. Carry frags, Bouncing Betties and Monkey Bombs. Check the counts after each Stage Transition, and use them.
4. Hire Companions and buy them weapon tiers. They follow you with the same gear.
5. Judge the difficulty around round 13, and again around round 22. The long automated run could not (see [Known issues](#known-issues)).
6. With a second player: go down, get revived, bleed out, drop and rejoin, with guns and equipment held.

If you lose something, note the map, the round, and what you were holding.

## Points through downs (v0.13.1, new)

- In Enhanced Mode and the Gauntlet, going down, being revived, bleeding out and respawning no longer cost anyone points. The original game took 5% from a downed player, and 10% from every teammate when someone bled out.
- On Der Riese a reviver used to get the downed player's lost points back (up to 300). Nothing is lost now, so a revive pays nothing.
- A player who bleeds out still respawns with at least 1,500 points after round 6, as in the original game.
- Classic Mode keeps the original penalties.
- Try it in co-op: note both players' points before and after a down, a revive, and a bleed-out with respawn.

## Elites batch (v0.13.0, new)

Everything here is in Enhanced Mode, Zombie Gauntlet and Gauntlet Roguelite. Classic Mode has none of it. Spec: #106.

- **What they are:** from round 12, some of the round's own zombies are promoted to **Elites**. Each Elite has a pulse effect on its body and its name in the top-right HUD. Since #407 every live Elite shares one line (`BRUTE / CHARGER / VOLATILE`, each name in its kind's colour; a repeated kind reads `BRUTE x2`).
- **How many:** 1 a round at round 12, 2 at round 18 and 3 at round 24. That caps at 3, or 4 with 3–4 players. Elite health goes up 25% for each extra player. There are no Elites in Hellhound Rounds (the Pack Leader's), and a Stage Clear removes any still alive.
- **Brute:** 4x a regular zombie's health. Body shots do half damage, headshots full. It never sprints, and it hits 1.5x as hard. Electrical sparks. Counter: aim for the head.
- **Charger:** 2x health and runs 25% faster. Slows stack with that (the Cryo Cannon halves it). Blood mist. Counter: slow it down or crowd-control it.
- **Volatile:** 3x health and takes only 25% from fire and acid. When it dies it bursts 0.75 s later: 40 damage to players and heavy damage to zombies within about 4 metres. A kill while it's chilled by the Cryo Cannon, or a Nuke kill, stops the burst. Green pulse. Counter: kill it at range, or chill it first.
- **Rewards:** 200 points to the killer plus one random Power-up, inside the normal limit of 4 drops a round. Insta-Kill, the Nuke and the Wunderwaffe all work on Elites, but a Nuke kill gives no reward. A Companion's kill pays its owner.
- **What to try:** reach round 12 on any map in Enhanced or a Gauntlet Run. Say whether each kind is readable, whether its counter feels fair, and whether the reward feels worth it.

## Playtest 4 batch (new)

Everything here is in Enhanced Mode, Zombie Gauntlet and Gauntlet Roguelite. Classic Mode has none of it.

### Pack Leader (Shi No Numa and Der Riese)

- **When:** one in every Hellhound Round from round 10 on. That includes Zombie Gauntlet and Roguelite, where Hellhound Rounds are rescheduled for each Stage. Nacht der Untoten and Verrückt have no Hellhound Rounds, so no Pack Leader.
- **What it is:** a zombie that runs with the hounds, with the Hellhound eye glow and fire trail and the hound spawn lightning. A `PACK LEADER` callout and health bar sit at the top right while it lives.
- **Health:** 8x a regular zombie's health that round, plus 50% for each extra player, and never under 4,000. Solo at round 10 that is 8,360.
- **Fighting it:** it runs but never sprints, and its hits do the same damage as a regular zombie's. The Nuke and Insta-Kill don't kill it, and the round doesn't end while it lives. If it makes no progress for 20 s, it is moved back into play near you.
- **Reward:** 500 points to its killer (Double Points and the Broker apply, as for any kill), and it always drops Bonus Points where it falls, even past the round's drop limit. If it outlives the hounds, the stock Max Ammo drops where it dies.
- **Your kit against it:**

| Kit | Against the Pack Leader |
|---|---|
| Cryo Cannon | Slows it to half speed and never freezes it. Chains still pass through it. |
| Acid Sprayer, Enhanced Flamethrower | Normal damage |
| Wunderwaffe | 1,000 per arc, like the stock boss rule |
| War Club, landing smash, Blade Boomerang | Damage with Brawler, but no knockback or stagger. A War Club hit can no longer one-shot it. |
| Portal Grenade | Never teleports it |
| Assassin | 5x headshots work, but you can't walk through it |
| Second Chance stun | Doesn't stun or push it |
| Titan, Companions | Normal: it goes for a Titan first, and Companions shoot it |

### Bonus Points (all four maps)

- A new Power-up, a strapped stack of money with the usual Power-up glow. It joins the stock drop pool at the same odds as the others, counts toward the round's drop limit, and Lucky's bonus drops can be Bonus Points.
- Every player, downed ones included, gets 50 x the round number in points, never less than 500 or more than 2,500 (round 20: 1,000; round 50 and later: 2,500). `BONUS POINTS +<amount>` shows where the Max Ammo text does.
- Nothing multiplies it: Double Points and the Broker leave it alone.

### Broker retune

The Broker now earns **1.5x** points (was 2x), and teammates within 384 units earn **1.25x** (was 1.5x). Two Brokers near each other each stay at 1.5x. Mystery Box spins are still half price (475).

### Fixes

- **Wunderwaffe sounds:** its firing, reload and impact sounds now play on every map. Before, the game refused most of them with `Invalid file (incorrect length)`, in Classic Mode on Shi No Numa and Der Riese too.
- **Wunderwaffe ammo counter on Nacht and Verrückt:** the counter now shows its lit pips instead of three dark placeholders.
- **Hellhound Rounds in Gauntlet on Shi No Numa:** a Shi No Numa Stage starting past round 7 used to get no Hellhound Round at all. High-round Gauntlet and Roguelite Stages there have them again.

## Station locations

Hold Use while facing a Station in Enhanced Mode or Zombie Gauntlet. These door and debris costs assume a fresh map and exclude the Station purchases themselves.

### Nacht der Untoten

| Station | Where to find it | Door and debris cost |
|---|---|---:|
| Specialty Perk Station | West wall of spawn, north of the Kar98k | 0 |
| Class Altar | Upstairs, against the north wall in the alcove near the HELP-room entrance | 1,000 via the spawn stairs |
| Squad Station | Far wall of the HELP room, before the Thompson | 1,000 through the HELP door |
| Pack-a-Punch Station | Upstairs over the HELP room, against the south wall | 1,000 via the spawn stairs, or 2,000 via the HELP door and HELP stairs |

### Verrückt

| Station | Where to find it | Door and debris cost |
|---|---|---:|
| Specialty Perk Station | North spawn wing, near the north door | 0 from north spawn |
| Class Altar | South spawn wing, on the west wall north of the Kar98k | 0 from south spawn |
| Squad Station | Ground-floor north corridor, on the courtyard side past the first door | 750 from north spawn |
| Pack-a-Punch Station | South wall inside the upstairs power room | 2,500 from south spawn or 4,250 through the north wing |

### Shi No Numa

| Station | Where to find it | Door and debris cost |
|---|---|---:|
| Specialty Perk Station | Upstairs in the starting hut, against the northwest wall | 0 |
| Class Altar | Against the east wall past the upstairs attic door, south of the balcony opening | 1,000 |
| Squad Station | At the sheltered end of the porch outside the Storage route exit | 2,000 (stair debris and outer door) |
| Pack-a-Punch Station | Inside the Comm Room, against the diagonal plank wall | 2,750 (stair debris, outer door, and hut door) |

### Der Riese

| Station | Where to find it | Door and debris cost |
|---|---|---:|
| Specialty Perk Station | At the west wall of the starting courtyard | 0 |
| Class Altar | Against the parapet outside the east courtyard gate | 750 |
| Squad Station | Inside the garage on the Furnace side, against the west steel wall | 1,500 (west courtyard gate and garage door) |
| Stock Pack-a-Punch | Starting courtyard, behind the mainframe door | Varies by route to the three teleporters |

Der Riese uses the stock machine for Tier 1 and Double Pack-a-Punch. Every upgraded gun has a visible muzzle spark and its name with (PaP I) or (PaP II) in the HUD, including after a Stage change. Check that switching to a gun without an upgrade removes the mark. Link all three teleporters to open it. On Verrückt, the power switch opens the divider between the starting wings.

The Squad Station hires and upgrades Companions. In both Gauntlet modes it also offers Requisitions, even with Companions off. The PaP Cluster Grenade moved to the Pack-a-Punch Station; on Der Riese it is a wall buy on the mainframe's west base wall that sells once Pack-a-Punch is linked.

## Wall buys

Hold Use at the wall, like a stock wall buy. The prompt names the item, its price, and the melee weapon it replaces. Each Stock Map has one of each, in separate areas; positions were checked in-engine with screenshots (`wallbuy_buy_<map>` scenarios).

| Map | Bowie Knife (3,000) | War Club (5,000) | Blade Boomerang (5,000) | Portal Grenade (5,000) |
|---|---|---|---|---|
| Nacht der Untoten | Spawn room west wall, between the Kar98k and the M1 Carbine | South-west nook of the HELP room | Upstairs, on the landing by the Mystery Box | HELP room north wall, west of the timber bracing |
| Verrückt | South spawn room, east wall above the radiator | North ground-floor hallway by the Mystery Box | North upstairs wing, past the sawed-off shotgun | South upstairs corridor by the washroom |
| Shi No Numa | Starting hut, ground floor | Northwest (Juggernog) hut | Northeast (Quick Revive) hut | Southeast (Speed Cola) hut |
| Der Riese | Stock wall buy (unchanged) | Animal-testing lab, east of the Shotgun | Warehouse upper floor | Alley beside the power room |

Der Riese also has the PaP Cluster Grenade wall buy (5,000) in the spawn courtyard below the Pack-a-Punch room.

The earliest possible Stage 2 starts at Round 6. The Points Floor is a small top-up (100 x the Stage's first round, between 500 and 2,000), so on an early Stage you mostly spend the points you carried in. Door and debris purchases carry over when a later Cycle revisits the map.

## Melee rework (ADR-0011)

- **Melee weapons come from walls.** The Bowie Knife, War Club and Blade Boomerang are wall buys on every Stock Map, and so is the Portal Grenade. You carry one melee weapon (the Melee Slot); buying another replaces it. It never takes a gun slot and stays through downs and Gauntlet Stages.
- **Blade Boomerang:** press melee to throw it. It pierces up to six zombies, comes back, and never runs out. While it is in the air, melee is the plain knife. The HUD shows `MELEE: BOOMERANG (OUT)` while it flies.
- **Brawler** (Standard Perk, 2,500; Brawler II, 5,000): 1.5x damage on every melee hit, 2.5x with Brawler II, which also makes the War Club swing the heavy smash (wider cone, 168-unit radius, harder knockback). Measured live: a knife hit goes 150 -> 225 -> 375. Lost on a down and carried across Stages like the other perks.
- **Retired:** the PaP Knife, PaP Bowie and PaP War Club. A Gauntlet save that still has them loads without them. The special primaries (Acid Sprayer, Cryo Cannon, Multi-Crossbow) are no longer sold at a Station, and their half-price Station ammo refill is gone: Max Ammo refills them.
- **Please judge:** whether Brawler II's 2.5x feels like a fair replacement for the PaP Bowie's one-hit kill (a Brawler II Bowie hit is 2,500, which one-hits a regular zombie through round 19), and whether the wall-buy spots are easy to find.

## New prices

In Enhanced, Gauntlet and Roguelite, powered stock perk machines sell Tier 2 once you own Tier 1. Look for the Tier 2 price prompt and press Use again. The Specialty Perk Station still sells Tier 2 when present; Classic is unchanged.

| Item | Now | Before |
|---|---|---|
| Any Class | 7,000 | 5,000 |
| Any Apex Perk | 10,000 | 8,000 |
| Any Perk Tier 2 | 2x its Standard Perk's price | 5,000 |

## Classes

Four Classes. Each costs 7,000 points, swapping costs 7,000 again, and a down never removes it.

Every ability of your Class stays with you through going down, being revived by a teammate, a Solo Quick Revive save, bleeding out and respawning at the next round, every Stage Transition, and dropping and rejoining. You buy a Class once per game in Enhanced Mode and once per Run in the Gauntlet. Your perks are still lost on a down, as before, and a Titan gets 2x weapon damage as soon as they are up and crouched or prone.

| Class | What it does |
|---|---|
| Field Medic | Instant revives with Quick Revive (half the revive time without). Every 23 s adds one reserve magazine (was 15 s) and gives nearby allies a smaller ammo trickle. |
| Titan | 2x max health (440 with Juggernog II), 2x weapon damage while crouched or prone, even while moving, and draws zombies within 512 units first. |
| Assassin | 5x headshot damage, you walk through zombies that touch you, and Backstab (below). No high jump, ground pound, slam or speed burst: the jump is now the Lightweight II perk. |
| Broker | 1.5x points, 1.25x points for allies within 384 units, and half-price Mystery Box spins (475). Double Points still doubles these. |

Sapper is retired and Daredevil was renamed Assassin. A carried-over Daredevil (or old Assassin) loads as Assassin; a carried-over Sapper loads as no Class, with no refund.

### Assassin Backstab

- Press **melee** with the knife, Bowie or War Club: zombies behind you are hit too, with no need to turn.
- Reach: 64 units behind you (knife and Bowie), 80 (War Club), in a 120 degree cone straight back, and within 48 units up or down.
- Damage is exactly what the forward swing deals (Brawler and the War Club included). A zombie your forward swing already hit is not hit again. A Blade Boomerang throw is not a swing, so it never backstabs.
- The rear hit lands about a quarter second after the press; there is a 0.5 s gap between knife and Bowie backstabs (the War Club's own 0.75 s swing limit covers it, and its backstab lands with the smash).
- Falls and drops hurt you again unless you own Lightweight.

## New perks

- **Lightweight** (Standard Perk, 2,500): a longer sprint and no fall damage. Solo: 6 s against 4 s stock (Stamin-Up still wins when you own both), measured at 6-7 s with the key-down lead-in. Co-op: the 6 s is not applied (it rides on a shared server setting that Co-op leaves alone), so Lightweight gives only the stock longer-sprint perk, the same one Stamin-Up gives, and its length is the game's own and has not been measured. It gives no extra sprint speed.
- **Lightweight II** (5,000): adds the 3x jump, a 117 u apex against the 39 u stock jump (the old Daredevil jump was 4x; this one has no ground pound, slam or burst). Lost on down like every perk, and carried through the Gauntlet like the others.
- **Lucky** (Apex Perk, 10,000): each powerup dropped by your kills has a 33% chance to earn one bonus drop, paid out by a later kill of yours. It adds at most one bonus drop per round for the squad. No Tier 2; lost on a down.
- **Grenadier** (Apex Perk, 10,000):
  - Doubles capacity: 8 frags, 8 Cluster Grenades, 8 Molotovs, 6 Monkey Bombs, 4 Portal Grenade charges.
  - The counter shows up to 4 frags; the rest refill it. A frag wall-buy only works below 4.
  - Refills half of that capacity at each round start.
  - Doubles grenade damage and blast radius. Cluster Grenades get the same; your own blast against you does not grow.

## Slide (Enhanced Mode and Zombie Gauntlet)

- Sprint, then press crouch (C) while still holding forward: you slide about 5 metres, fast at first and slowing into an ordinary crouch. Every player and Class has it; no purchase.
- Crouching from a walk or a standstill, or in the air, is an ordinary crouch. A wall or a kiosk stops the slide; stand up to sprint again.
- Off with `set bz_slide_enabled 0`. Classic Mode never slides.

## Companions (Enhanced Mode and Zombie Gauntlet)

Hire Companions at the Squad Station for 5,000 each; players and Companions together never exceed four. They are off in Classic Mode.

- **Weapons:** each Companion starts with a Rifle. Buy SMG (3,000), LMG (5,000) and Wonder (10,000) in order, per Companion (23,000 in all). Each tier out-damages the one before it on every map. Wonder holds a Ray Gun but fires the MG42 plus impact damage.
- **Points:** their kills pay their owner.
- **Aggro and downs:** a zombie goes for a Companion in sight within 512 units when it is nearer than every player (a Titan counts at half distance). Hellhounds only bite a Companion they pass. A Companion has 400 health and loses 45 per hit. At zero, or when its owner bleeds out, it is down for the round and returns at the next round start, beside its owner, with its tier and full health. Standing Companions heal fully at each round start.
- **Squad line:** the top right shows your squad and its order on one line, such as `SQUAD 2: RIFLE SMG - HOLD FIRE`; a down Companion reads `DOWN` (#407).
- **Line of fire:** they shoot past dropped powerups and fresh bodies, not through walls or boarded windows.
- **Joining:** when a player joins a full squad, the newest Companion leaves with no refund.
- **Gauntlet:** your Companions and their tiers come with you to the next Stage, beside you and at full health, even if they or you were down. If the squad has grown past four players and Companions, the newest hires stay behind, whoever owns them; that also applies when a player drops and rejoins, or spawns late, with older Companions. A Team Wipe or a new Run clears them.

## Mystery Box (Enhanced Mode and Zombie Gauntlet)

Every Stock Map's Mystery Box now offers every gun from all four maps' boxes and walls, one copy of each, plus the Acid Sprayer, Cryo Cannon and Multi-Crossbow. With the Station rework in this batch the box is the only place to get those three. Classic Mode keeps each map's stock box.

- **On every map:** .357 Magnum, Kar98k, Springfield, Arisaka, Scoped Kar98k, M1 Carbine, M1 Garand, M1 Garand with launcher, Gewehr 43, STG-44, Thompson, MP40, Type 100, PPSh-41, PTRS-41, Flamethrower, Double-Barrel, Sawed-Off, Trench Gun, FG42, MG42, .30 cal, BAR, Deployable BAR, Panzerschreck, and the Wonder Weapons: Ray Gun, Wunderwaffe DG-2, Acid Sprayer, Cryo Cannon, Multi-Crossbow. Molotovs stay where the map's stock box had them, and Monkey Bombs come out of Der Riese's box only (they carry over to every map, #398).
- **New on each map:**

| Map | Guns its stock box and walls lacked |
|---|---|
| Nacht der Untoten | Arisaka, Type 100, PPSh-41, Deployable BAR, Wunderwaffe DG-2 |
| Verrückt | Arisaka, Type 100, Scoped Kar98k, Wunderwaffe DG-2 |
| Shi No Numa | Kar98k, Springfield, Scoped Kar98k, Deployable BAR |
| Der Riese | Springfield, Scoped Kar98k, Arisaka, Sawed-Off, Deployable BAR |

- **Odds:** the box weights guns by group, and the weights are a starting tuning that will change after playtests. SMGs, assault rifles, LMGs, shotguns and pistols are the most common: with nothing held, each is about 4.8% per spin (Der Riese: 4.7%). Carbines, bolt-actions and snipers are about 2.4% each (Der Riese: 2.4%). The M1 Garand (with and without launcher), Gewehr 43, Panzerschreck, Flamethrower and Monkey Bombs also weigh as those, at 2.4% each. The Acid Sprayer and Multi-Crossbow are about 1.6% each, and the Ray Gun, Wunderwaffe and Cryo Cannon about 0.8% each. Any Wonder Weapon together is about 5.6% (Der Riese: 5.5%). Guns you already hold, at any Pack-a-Punch tier, are skipped.
- **Limits:** one Wunderwaffe and one Flamethrower per squad at a time, counting downed players' guns and a gun inside Der Riese's Pack-a-Punch machine. The starting pistol and the Blade Boomerang never come from the box. Shi No Numa's and Der Riese's stock rule that kept the Gewehr 43, M1 Garand and Arisaka out of the box is lifted.
- **Pack-a-Punch:** every new gun can be upgraded at the Pack-a-Punch Station. On Der Riese the stock machine gives the real upgraded Scoped Kar98k, Arisaka and Sawed-Off.
- **What looks different:** regular guns new to a map may lack their muzzle flash or shell ejects there. On Nacht and Verrückt the Wunderwaffe now has its real blue bolt, muzzle flash and zombie shock effects; hits can still show an orange tank-style surface flash, its kills use the ordinary death animation, and it cannot shock you. Its sounds are streamed from disk; tell us if it is silent or late.

## Weapon Carryover (Zombie Gauntlet)

Your guns, their Pack-a-Punch, equipment and grenades come with you at every Stage Transition. Before this batch your stock guns and equipment did not. Classic Mode and Enhanced Mode are unchanged, and a Team Wipe or a new Run clears it.

- **Guns:** each one becomes the new Stock Map's own copy, with a full reserve and its Pack-a-Punch or Double Pack-a-Punch. Mule Kick's third gun and the order you got your guns in travel too. A plain starting pistol is not carried; a Pack-a-Punched one is.
- **Every gun exists on every map now** (Mystery Box, above), so your gun arrives as that map's copy of itself, Wunderwaffe and PPSh included, with its Pack-a-Punch. On Der Riese a Pack-a-Punched gun becomes the real upgraded gun where one exists.
- **Stand-in:** only a fallback now, if a map cannot register your gun: you hold a similar one and a message says so. The real gun returns on the next map that has it.
- **Equipment and grenades:** frags, Cluster Grenades, Molotovs, Bouncing Betties and Monkey Bombs arrive with the count you held. Grenadier fills its grenade types to the doubled cap.
- **Monkey Bombs on every map (#398):** carried Monkey Bombs arrive on Nacht, Verruckt and Shi No Numa too, and work as on Der Riese: the zombies walk to the monkey while it claps and sings, then it blows up. Check that zombies are drawn to it on each map and that you hear the song. Off Der Riese it does not glow: Der Riese's 400-FX pool has no slot for the glow.
- **Parked Equipment:** Nacht has no Betties. Yours are kept, unusable, until a map that has them. A message at spawn-in and the STATUS line under the Gauntlet badge show the count ("2 Bouncing Betties kept for the next map").
- **Who keeps what:** you keep everything if you are alive, or down but not bled out, when the Stage clears. If you bled out, you start the next Stage with a pistol and lose your guns, equipment and grenades. A player who drops in the middle of a Stage keeps their record.
- **Pack-a-Punch machine:** take your gun out of Der Riese's machine before the Stage clears. A gun still inside is lost.

## Weapon balance

In v0.11.1 (#299), Flamethrower and Acid Sprayer damage is cut by another 30%. Both still scale with the round's zombie health.

| Weapon | Now | Before |
|---|---|---|
| Flamethrower burn, beyond 192 units | 15.4% of zombie health a tick (at least 84) | 22% (120) |
| Flamethrower burn, within 192 units | 28% (at least 175) | 40% (250) |
| Flamethrower upgraded | 1.5x either | 1.5x |
| Acid Sprayer direct hit (base / PaP / Double PaP) | 12.25 / 19.6 / 29.4% of zombie health | 17.5 / 28 / 42% |
| Acid Sprayer puddle tick (base / PaP / Double PaP) | 3.92 / 6.37 / 9.8% | 5.6 / 9.1 / 14% |
| Acid Sprayer damage (v0.9.1, #127) | About 30% lower, direct hits and puddle ticks | |
| Acid Sprayer brittle | 1.25x damage taken | 1.5x |
| Cryo Cannon blast | 40% higher | |
| Cryo Cannon freeze | 5 s | 4 s |
| Cryo Cannon max chain (base / PaP / Double PaP) | 9 / 12 / 16 | 7 / 10 / 14 |
| Ray Gun hits, base and upgraded (#307) | 1.25x | 1x |

The Ray Gun's 1.25x multiplies with the other damage bonuses (Armor Piercing, Double Tap II, Titan and Double Pack-a-Punch) rather than replacing them.

## Zombie Gauntlet

- **Start Map / Next Map:** select any of the four maps in Solo or Host Setup. At the start of each Stage, the top-right HUD shows the randomly chosen Next Map. Stage Clear takes you there. Maps can return after a gap but never twice in a row. Stage keeps counting (Stage 5 begins Cycle 2); each Cycle is four Stages.

- **Map World State:** bought doors and debris, and the power switch, are remembered per Stock Map for the rest of the Run. When a later Stage revisits a map, they are already open and on before the Prep Phase. Restoring them costs nothing. The first visit to each map starts closed. A Team Wipe or a new Run clears it. Nacht der Untoten and Shi No Numa have no power switch.
- **Points Floor:** you start each Stage with at least 100 points x its first round, never less than 500 or more than 2,000 (round 7: 700; round 13: 1,300; round 20 and up: 2,000). If you have more, you keep it.
- **Portal Grenade:** if you own it, you hold it with full charges from the start of the Prep Phase instead of getting it back at the next round start.

## Bounties and Requisitions

Roguelite rolls one optional squad Bounty from Stage 2, skipping the previous one. STATUS updates in steps. The squad size at Prep sets the target for that Stage. Only player kills count. Hellhounds count for the first two challenges.

| Bounty | Cycle 1 | Cycle 2 onward |
|---|---|---|
| Sharpshooter | 40 headshot kills plus 20 per extra player | 60 plus 30 per extra player |
| Close Quarters | 15 melee kills plus 8 per extra player | 20 plus 10 per extra player |
| Untouchable | One full round without a zombie or Hellhound hurting any player | Same |
| Elite Hunter | 3 Elite kills | 6 Elite kills |

Elite Hunter requires a Stage starting at round 12 or higher, or 8 with Marked. Complete the challenge before leaving the map for one Max Ammo and a flat 1,500 points each, even if downed. The payout rises by 1,000 per Cycle to a maximum of 4,500. Missing it costs nothing.

The Squad Station unlocks three Requisitions at Cycle 2 (Stage 5). Bargain Bin discounts each by 25%.

- Supply Drop costs 4,000. The squad can call one Max Ammo per round, even at the normal drop limit.
- Adrenaline costs 7,500. Deal 25% more damage through the end of the Stage, even after a down. Companions get no boost.
- Apex Insurance costs 5,000. Keep every Apex Perk on your next down this Stage. Standard perks and upgrades still go away. A Second Chance save leaves the insurance intact. After a payout, renew for 12,000 points before the next down.

Each player can buy Adrenaline once per Stage and hold one active insurance policy at a time. Neither carries to the next map.

## Stage Directives

In Roguelite the host rolls the same rules for everyone on all five maps. Stage 1 has none. Stages 2–8 have one each. From Stage 9, two apply together. The badge and Prep Phase countdown name them. Each Stage skips the previous Stage’s rules.

- **Headhunter** doubles bullet damage to the head, helmet or neck and cuts body hits to 70% on zombies and Elites. Wonder Weapons, explosives, melee and Hellhounds are unchanged.
- **Blitz** makes ordinary zombies move 15% faster and cuts the delay between spawns by 25%. Hits and kills pay 25% more. Check that Elites keep their own speeds.
- **Bargain Bin** gives everyone the 475-point Mystery Box price, including the Broker. The stock Box prompt can still show 950. Stations, Roguelite machines and Tier II at stock machines cost 25% less. Stock Tier I, wall buys, doors and debris stay at full price. Prep lasts 30 seconds instead of 45.
- **Marked** adds one Elite per ordinary round from round 8, up to the usual limit. Each pays 400 points before bonuses.
- **Blackout** brings heavy fog and raises the normal Power-up limit to five. A free Max Ammo drops by a player on rounds 2, 4, 6 and 8 of the Stage. It never pairs with Blitz. Report any map or room where you can’t see an approaching zombie in time.

## Gauntlet Roguelite

Zombie Gauntlet with no Specialty Perk Station ([Gauntlet ADR-0004](contexts/zombie-gauntlet/docs/adr/0004-gauntlet-roguelite-per-map-perk-machines.md)). Start it from **GAUNTLET ROGUELITE** in the Solo menu or the Solo map list, or pick **Gauntlet Roguelite** in Co-op setup. Everything else is Zombie Gauntlet: Stages, carryover, Classes, Pack-a-Punch, the Squad Station and the Mystery Box.

- **Perk Machines:** each map rolls 3 perks from the ones this mod added (Stamin-Up, Mule Kick, Armor Piercing, Lightweight, Brawler and the six Apex Perks, including Lucky) when it loads. Each has its own machine: a stock perk machine repainted in the perk's colour, with its name on the front and its icon on top. The badge at the top right reads `ROGUELITE - C1 S2 | Next: Der Riese`, and the list under it names this map's machines during the Prep Phase (the first Stage, which has none, shows it for 45 seconds), #407.
- **Buying:** face a machine and press Use (a fresh press each time; a double tap buys only once). The first press buys the perk at its normal price (Stamin-Up 2,000; Armor Piercing 3,000; Mule Kick 4,000; Lightweight and Brawler 2,500; an Apex Perk 10,000) and the second its Perk Tier 2 (2x). An Apex Perk has one tier. Perks work, are lost on a down and carry over exactly as from the Perk Station. Pressing Use to revive a teammate next to a machine never buys from it.
- **Power (v0.14.0, #392):** on Verrückt and Der Riese the Perk Machines need the power on, like the stock machines. Before the switch is thrown the prompt reads `You must turn on the power first`, Use buys nothing and costs nothing, and the list reads `PERK MACHINES (no power): ...` until the power comes on (while the list is up). Nacht has no power and Shi No Numa no switch, so their machines always work. Try a machine before and after the switch on both maps.
- **Stock machines** still work. Once you own a stock perk and its machine has power, the same machine sells its Perk Tier 2.
- **Perk-bottle drink (v0.14.0, #394):** on Verrückt, Shi No Numa and Der Riese every perk, Perk Tier 2 and Apex Perk buy (Perk Machine, stock machine Tier 2 and Specialty Perk Station) plays the stock drink. The perk works only once the bottle is finished, and you go back to the exact gun you held. No other perk sells while you drink, and the Station menu closes. A down mid-drink loses the bottle, gives nothing and refunds the points. Nacht has no bottles, so a buy there plays `cha_ching` and a blur as before. Stock perks and their Tier 2 drink their own bottle; the mod's perks drink the stock bottle nearest their machine's colour:

  | Bottle | Perks |
  | --- | --- |
  | Juggernog (red) | Second Chance |
  | Speed Cola (green) | Mule Kick |
  | Double Tap (amber) | Stamin-Up, Brawler, Grenadier, Lucky |
  | Quick Revive (blue) | Armor Piercing, Lightweight, Double Ammo, Lightweight Heavy, Blast Shield |

- **The roll:** at most one Apex Perk per map, and none of the previous Stage's 3 perks.
- **Nacht has no stock machines**, so a Nacht Stage only has its 3 Perk Machines.

### Where the machines can be

Each map picks 3 of these wall-side spots, in different areas. A spot without a floor or a flush wall is skipped. If a machine crowds a barricade, door or wall buy, note its location and map.

#### Nacht der Untoten (one machine in each of the three areas)

| Area | Spots | Door and debris cost |
|---|---|---:|
| Start room | West wall north of the Kar98k (the old Perk Station spot), or the west wall farther south, away from the sandbagged window | 0 |
| HELP room | South wall inside the HELP room | 1,000 through the HELP door |
| Room upstairs over HELP | South wall east of the Pack-a-Punch Station, or the north wall | 1,000 via the spawn stairs |

#### Verrückt

The north corridor bay was removed because it crowded a repairable opening. Four candidate areas remain.

| Spot | Where | Door and debris cost |
|---|---|---:|
| North spawn | North wall by the north door (the old Perk Station spot) | 0 from north spawn |
| Upstairs north | West wall of the room at the top of the north stairs | 1,750 from north spawn |
| Upstairs south | A solid wall in the upstairs south wing, off the rubble | Depends on the route |
| West corridor | The upstairs corridor on the west side, past the 1,000 west hall door | 3,500 from north spawn |

#### Shi No Numa

The tall Perk Machines no longer use the thatched upstairs beam or the cluttered attic bay.

| Spot | Where | Door and debris cost |
|---|---|---:|
| Starting hut | Ground floor, against an interior wall | 1,000 via the stair debris |
| Storage porch | The porch outside the Storage route exit, north of the Squad Station | 2,000 |
| Doctor's Quarters, Fishing Hut, Storage Hut | Wall-side bays inside or alongside the outer huts (Storage uses the exterior deck), clear of their random stock perk machines | Depends on the route |

#### Der Riese

| Spot | Where |
|---|---|
| Courtyard | West wall of the starting courtyard (the old Perk Station spot), free |
| Garage | Furnace-side garage, west wall, next to the Squad Station (1,500) |
| Thompson room | A solid interior wall in the room with the Thompson wall buy |
| Upstairs west | Upstairs by Double Tap, past the 1,000 debris |
| East hall | Farther into the east hall past the 1,000 debris, against a solid wall |
| East lab | The east building, against an interior wall pier away from the shotgun |

The north-upstairs bay was removed because the wall projection obstructed the machine. Der Riese door costs depend on the route; the spots were checked by photo, not walked from spawn.

## Known issues

- **Acid Sprayer stream flares orange (#288):** on a wall hit or a near-vertical hit, the stream can show the stock orange flamethrower fire for 2–3 s. The game engine starts its own fire effect on every flame hit and nothing in the weapon controls it, so it is parked for now.
- **Effects in co-op (#282).** Compare the same crowded round from the host and guest on Der Riese and Shi No Numa. Check that each Acid puddle retains its ground glow even where the initial splash overlaps, and that each frozen zombie has a visible cue. Keep both console logs from the same match and note the map and round of any missing effects. The [FX report](fx-pressure.md) groups warnings from both logs.

- **War Club landing smash (new, not yet playtested):** swing the War Club as you land a jump (or press it in the air and land) and it hits in a full circle at 1.25x radius (140 units, 210 with Brawler II) instead of only in front. A swing within 250 ms after landing counts. A normal swing on the ground is unchanged. Please check that the timing feels right: in the air the swing waits up to 2 s for touchdown.
- **War Club swing (#122):** the impact effect is fixed. The swing still swaps guns, hidden from view, and takes about 400 ms to recover (the aim is 200 ms).
- **Difficulty is unmeasured:** the longest automated Run could not die, fought weak zombies, and started with 60,000 points. It cleared six Stages to round 31, kept its guns and Companions at every Stage Transition, and showed no script errors.

## Not verified live yet

Treat these as the things most worth trying, and report what you see:

- The Pack Leader, Bonus Points and the Broker retune with a second player (#272): a guest should see the same Pack Leader, its glow, callout and health bar, get the same Bonus Points payout, and earn 1.25x next to a Broker.
- Cryo and Acid effects on a joining player's screen (#131).
- Gauntlet Roguelite in co-op: a guest should see the host's machines and buy at them. Roll parity is by design (the host spawns the machines), but no second machine has checked it.

- Anything a joining client sees or does. No co-op or client view of this batch has been checked on a real second machine.
- Class abilities after a teammate revive, after bleeding out and respawning, and after dropping and rejoining (the Class itself and its state are checked offline; Solo Quick Revive saves and Stage Transitions are proven live for all four Classes). Check that a revived or respawned Titan has 2x health and gets the 2x damage immediately on crouching or going prone (the 2X DMG readout clears on standing), that a Field Medic still revives at double speed and refills ammo, that an Assassin still walks through zombies and backstabs, and that a Broker still earns 1.5x.
- Weapon Carryover in co-op: a guest's guns and equipment, being revived, bleeding out, and dropping and rejoining in the middle of a Stage.
- Companions with a guest: the guest's hire, squad line and tier menus, a join while the squad is full, and the Gauntlet carryover through the co-op lobby (solo is proven).
- Grenadier's doubled damage and blast radius with Molotovs, Monkey Bombs and Cluster Grenades (frags are proven; so is the doubled count of each after a Stage Transition), and its refill of them each round.
- The `bz_fov` override, and that it stays after a revive (the default 90 is proven).
- Assassin 5x headshots from real gunfire.
- Backstab with the Bowie and the War Club (the knife is the one proven by a real melee press), and a backstab in co-op.
- A Lightweight II jump while climbing a ledge, or through a ladder.
- A second Lightweight II jump pressed exactly as you land: it can, rarely, be a normal-height jump.
- The full four Portal Grenade charges with Grenadier (the weapon shows at most two).
- The Slide on a joining client, and how it feels with ping (solo is proven), on stairs and slopes, and with Stamin-Up.
