---
status: accepted
---

# Assassin replaces Daredevil; the jump moves to a new Lightweight perk

After the next co-op playtest, the owner reshaped the Class that ADR-0008 built. The roster stays four Classes at 7,000 points: **Field Medic, Titan, Assassin, Broker**. This ADR supersedes the Daredevil parts of ADR-0008. Its Sapper retirement and the 7,000-point price stand.

- **Daredevil is renamed Assassin.** The Class id is `assassin`, its Altar button is `btn_class_assassin`, and its HUD shield is `bz_icon_class_assassin` (the old Assassin shield glyph and crimson).
- **Assassin keeps three things:** 5x headshot and critical damage, slip-through of contact zombies (Ghost Slip-Through), and a new **Backstab**.
- **Backstab.** When an Assassin melees (knife, Bowie or War Club), every zombie right behind the player is also hit, so something at your back can be knifed without turning. The damage is exactly what the forward swing of the same melee deals (PaP Knife, PaP Bowie and War Club tables included). A zombie the player's own forward swing already hurt (knife, Bowie, or the War Club smash, a landing smash included) is skipped, so a swing never strikes it twice; other players' damage does not cancel it. The War Club resolves its Backstab inside the same smash (immediately, or at touchdown for an air swing). An Assassin's grounded smash adds the mirror of the ordinary front cleave cone at the same radius: 112u for the club and 168u for PaP, with the normal 75%/85% integer cleave damage (minimum 300), wall-safe knockback, and stagger. The original 80u horizontal, 120-degree direct-hit rear zone still takes full smash damage, including close targets inside the smash's 48u all-round reach (#185). The PaP front cone already includes the perpendicular sides; the rear addition only classifies the rear hemisphere, and overlapping areas receive one hit, not two. Landing smashes are already 360 degrees at 1.25x radius; they retain the same direct-hit rear zone without a second smash. `ASSASSIN_BACKSTAB` counts the rear hits from that single damage pass, including rear cleave hits. Knife and Bowie backstabs go through the scripted melee path, so Cryo Shatter thaws the zombie once and a held weapon that zeroes scripted damage still gets the kill.
- **Removed from the Class:** the 4x jump, the mid-air ground pound, the drop slam, the slam burst and speed burst, and the immunity to fall and slam damage. No Class grants self-damage immunity now.
- **New Standard Perk Lightweight (2,500; Tier II 5,000 by the usual 2x rule).** Tier I: longer sprint and no fall damage. Tier II adds the 3x jump (117u apex, #387; was 4x, 156u), with the launch logic and tuning the Daredevil jump had. It is lost on down and carried through the Gauntlet like every other Standard Perk (Gauntlet code `lw`).

## Backstab numbers

All are tunable getters in `_bz_rules.gsc`:

| Getter | Value |
|---|---|
| `bz_get_backstab_cone_degrees` | 120 (a zombie within 60 degrees of straight back) |
| `bz_get_backstab_reach` | 64u knife and Bowie (the measured knife reach), 80u War Club direct-hit zone, horizontal from the player's origin; club cleave uses the ordinary smash radius |
| `bz_get_backstab_height_reach` | 48u up or down |
| `bz_get_backstab_cooldown_ms` | 500 knife and Bowie (the War Club swing has its own 750 ms limit) |
| `bz_get_backstab_delay_ms` | 250 knife and Bowie: the rear check runs after the forward hit has landed (the War Club needs no delay) |
| `bz_get_backstab_base_damage` | 150 knife, 1000 Bowie |

The engine gives no melee direction or swing event. For knife and Bowie (including their PaP variants), the Assassin loop detects the rising edge of `IsMeleeing()` on the individual player. A recent `MeleeButtonPressed()` sample (within `bz_get_backstab_swing_wait_ms`, 200 ms) timestamps the native swing for deduplication, but is not required to recognize it; a delayed or unsampled press cannot discard an actual swing. A press the game ignores still starts no Backstab (#183). The cooldown and native swing edge prevent two Backstabs from one swing. The real-input `assassin_backstab*` scenarios cover all six melee variants, including the club's mirrored cleave and the PaP Bowie instant kill.

## Lightweight numbers

Sprint time is 6 s with Lightweight in solo only (stock 4, Stamin-Up 8, Stamin-Up II 12; the larger one wins). It sets the same engine perk as Stamin-Up (`specialty_longersprint`) in every mode, and in solo also `player_sprintTime` (6). `player_sprintTime` is a server-wide dvar, so Co-op never writes it (ADR-0005): there Lightweight gives only the stock longer-sprint perk, whose length is the engine's and is not measured. The engine perk does not multiply the dvar: solo runs on the rig measured 12-14 half-second sprint slices with Lightweight against 7-10 stock, which is 6 s plus the key-down lead-in. It gives no sprint speed or move speed bonus. The Tier II jump is `bz_get_lightweight_jump_mult` (3.0, so 117u over the 39u stock jump; #387 moved it from 4.0 and 156u).

## Considered Options

- **Keep the jump on the Class.** Rejected by the owner: movement is the perk's job, and the Class is now about melee and headshots.
- **Put the jump on Stamin-Up II.** Rejected: Stamin-Up is already the speed perk, and a ninth Standard Perk gives the jump its own price.
- **Detect which way the knife swings.** Not possible in WaW 1.7 GSC. Backstab hits what is behind the player whenever a swing starts.

## Consequences

- **Carried-over Class state migrates.** `bz_migrate_class_id` loads `daredevil` as `assassin`. An old `assassin` id is already the current id. `sapper` still loads as no Class.
- **The Class module loses its air logic.** `_bz_classes.gsc` keeps only slip-through, headshots and Backstab for the Assassin. The jump engine lives in `_bz_perks.gsc` as `bz_lightweight_*` and runs from the perks gate, not the classes gate.
- **Fewer assets.** The slam burst no longer loads `misc/fx_exp_raygun_impact` (one less FX load).
- **HUD budget.** A ninth Standard Perk adds one icon slot to the shared `player.perk_hud` row (up to 15 perk icons with six Apex Perks; Lucky became an Apex Perk later). #384 measured the per-client HUD element count in-engine at 31/31 steady (35 at stage start) in Gauntlet Roguelite; #407 brought both the 1-Elite and 3-Elite steady cases down to 29/31 (2 spare; 34 for about 10 s at stage start) by combining the Squad/order lines, sharing one Elite line, and hiding the Roguelite machine list after Prep, while Enhanced Mode peaks at 28. See NORTHSTAR_EXPANSION_SPEC.md 2.6. Two materials are added: `bz_icon_perk_lightweight` and `bz_icon_perk_lightweight_t2`, following the Sheet 11 contract (Beveled Steel Square, gold-bezel II for Tier II).
- **The Station menu reflows.** Nine rows no longer fit at the old 39u pitch above the footer, so Standard and Tier II rows now sit at a 34u pitch with 30u buttons.
- **Live scenarios.** `daredevil_jump_slam` and `daredevil_pound_prototype` are retired. The Lightweight and Assassin scenarios replace them.
