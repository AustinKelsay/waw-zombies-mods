# Zombie Gauntlet

Endless multi-map Nazi Zombies progression mode built on Enhanced Mode, in which a squad plays through shuffled passes of all four Stock Maps with continuously climbing rounds until team wipe.

## Language

### Game Mode

**Zombie Gauntlet** (short: **Gauntlet**):
The unified endless Nazi Zombies progression mode combining Enhanced Mode with shuffled four-map Stage transitions and continuously escalating rounds until team wipe.
_Avoid_: Classic Gauntlet, Enhanced Gauntlet, Roguelike mode, Campaign mode, World Tour, Circuit

**Gauntlet Roguelite** (short: **Roguelite**):
Zombie Gauntlet without the Specialty Perk Station: each Stage's map keeps its stock perk machines and adds 3 Perk Machines rolled at random from the perks this mod added, so the squad collects perks by moving through the maps (Gauntlet ADR-0004). On when `gauntlet_roguelite 1` rides on `gauntlet_enabled 1`.
_Avoid_: Roguelike mode, Perk hunt, Random perks mode

**Perk Machine**:
A reskinned stock perk vending machine that Gauntlet Roguelite spawns for one rolled perk at one of the map's candidate spots. Use buys that perk's Tier 1, then its Perk Tier 2 (an Apex Perk has one tier), at the Perk Station's prices.
_Avoid_: Vending machine (for the mod's machines), Perk kiosk, Perk vendor

### Progression Structure

**Run**:
One complete Zombie Gauntlet attempt from Cycle 1, Stage 1 until all players are downed and eliminated or the host disbands the lobby.
_Avoid_: Match, Session, Game

**Cycle**:
A group of four consecutive Stages, regardless of which Stock Maps appear. Cycle = floor((Stage − 1)/4) + 1; Stage 5 begins Cycle 2.
_Avoid_: Lap, Loop, Tier, Rotation

**Stage**:
A single map visit, numbered consecutively from the beginning of the Run, defined by its Stock Map, continuous starting round, and randomized Stage Span.
_Avoid_: Leg, Map run, Level, Round set

**Start Map**:
The Stock Map selected when a new Run begins. Any of the four Stock Maps can be Stage 1, in both Zombie Gauntlet and Gauntlet Roguelite.

**Next Map**:
The Stock Map the host randomly chooses from the three other maps when a Stage loads. The HUD announces it for the whole Stage, and it is the destination of the next Stage Transition. A map can return after a gap.

**Stage Span**:
The randomized number of rounds a Stage lasts before triggering a Stage Transition (5–8 rounds, averaging 6.5), kept hidden on the HUD for suspense.
_Avoid_: Stage length, Round band, Stage duration

**Target Round**:
The hidden round number (derived from the Stage's starting round and Stage Span) that a squad must complete to clear the current Stage and trigger a Stage Transition.
_Avoid_: Goal round, Cap round, End round

### Stage Lifecycle & Economy

**Prep Phase**:
A 45-second grace window at the start of any Stage that begins after Round 1 (every Stage except a Run's very first) during which zombies do not spawn, allowing players to open doors, acquire weapons, and buy perks before high-round combat begins.
_Avoid_: Grace period, Warmup, Intermission

**Points Floor**:
The minimum points balance guaranteed to each player at the start of a Stage, scaled to that Stage's starting round, applied whenever their carried-over points fall below it.
_Avoid_: Stipend, Starting cash, Bonus points

**Stage Clear**:
The moment the final enemy of a Stage's Target Round is eliminated, locking in player points, active perks and held guns and initiating a Stage Transition.
_Avoid_: Map win, Level clear, Round cap hit

**Stage Transition**:
The handoff from a cleared Stage to the next Stage in the Run, persisting Run state across maps (automatic level load in Solo, or lobby-assisted handoff with the next map pre-selected in Co-op).
_Avoid_: Map swap, Level change, Map switch

**Map World State**:
The doors and debris a squad has opened on one Stock Map, plus whether its power is on. It is remembered for the rest of the Run and restored when a later Stage revisits that map (Gauntlet ADR-0002).
_Avoid_: Map save, Door memory, Level state

**Weapon Carryover**:
A living player's guns, their Pack-a-Punch, equipment and grenades arriving on the next Stage as that Stock Map's own copies (Gauntlet ADR-0003).
_Avoid_: Loadout save, Inventory transfer

**Stand-in**:
The gun a player holds in place of a carried gun the current Stock Map cannot register. The carried gun returns on the next map that has it. Since the Mystery Box Union registers every gun family on every map, this is only a fallback (Base Zombies ADR-0012).
_Avoid_: Replacement, Substitute, Fallback gun

**Parked Equipment**:
Carried Bouncing Betties or Monkey Bombs on a Stock Map that does not have them. They are kept, unusable, until the next map that has them.
_Avoid_: Stored, Banked, Stashed

**Run Summary**:
The end-of-Run overlay displayed on team wipe reporting the final Cycle, Stage and map reached, final round, and total rounds cleared across the Run.
_Avoid_: Game over screen, Scoreboard, End card
