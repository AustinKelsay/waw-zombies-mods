// Zombie Variants for Base Zombies (Base Zombies ADR-0013).
//
// A Zombie Variant is a stock zombie actor that this module respawns with its own health, rules and
// telemetry, keyed by a variant id. It adds no AI type, xanim, FX, sound, weapon or xmodel. The first
// variant is the Pack Leader: one Boss zombie per Hellhound Round at round 10 or later.
//
//   - Spawn: one stock zombie from an active zombie spawner (level.enemy_spawns), once the stock 7 s
//     Hellhound intro ends. The stock spawn function sets it up as an ordinary zombie; this module then
//     gives it the stock "boss_zombie" animname, which Der Riese's stock scripts already treat as a
//     boss (Nuke skips it, Insta-Kill cannot one-shot it, each Wunderwaffe arc deals 1,000). Animation
//     tables are keyed by animname, so every stock "zombie" table is aliased to "boss_zombie".
//   - Round hold: stock get_enemy_count() leaves "boss_zombie" out, and a Hellhound Round ends when
//     the last hound fires "last_dog_down" (get_enemy_count() == 0 and level.zombie_total == 0). The
//     Pack Leader therefore counts as one enemy still to come (level.zombie_total + 1) while it lives.
//     If it outlives the hounds, its death fires the stock "last_dog_down" itself, so the stock Max Ammo
//     drops at the same playable spot as Bonus Points and the stock round end follows.
//   - Movement and hits: the stock run cycle, never sprint; its hits deal regular zombie damage (hit_mult 1,
//     operator decision 2026-12-08). The hook stays so each hit still logs its reach.
//   - Anti-stall: no progress for 20 s moves it to the active spawn point nearest the players (inside the
//     barriers once it is past a window: see bz_variants_spawn_points).
//   - Kill: 500 points to the killer, through the same points multipliers as any kill, and one guaranteed
//     Bonus Points drop outside the per-round cap (level.bz_drop_bonus_points_fn, maps\_bz_powerups). A
//     death outside the playable area moves the drop to the nearest point inside it (bz_variants_reward_spot).
//   - Readable (#269): the stock Hellhound eye glow (J_Eyeball_LE) and fire trail (tag_origin) on linked
//     tag_origin models, and the stock Hellhound spawn lightning where it spawns. Every effect is one the
//     map's stock _zombiemode_dogs already loads (level._effect); a map without them shows none. A
//     "PACK LEADER" callout and a health bar sit in the North Star top-right HUD lane below the SQUAD lines
//     while it lives, and clear on its death, at round end and at end of game.
//   - Telemetry: BZ_EVENT|VARIANT|id=pack_leader;event=spawn|fx|hud|bar|hit|death|reward|unstuck|skip|
//     spawn_failed|removed;...
//
// The mod's kit rules (#270) build on the variant table (bz_variants_get) and the bz_variant_id field.
//
// Shi No Numa (#268): its 2008 scripts have no "boss_zombie" branch, so scripts/build_mod.py gives its staged
// powerups and dogs scripts Der Riese's (Nuke and Insta-Kill skip a boss, the Hellhound Round's enemy count
// leaves it out, the schedule lives in level.next_dog_round). The Wunderwaffe already runs Der Riese's
// _zombiemode_tesla.gsc on both maps. Zombie Gauntlet and Gauntlet Roguelite reschedule Hellhound Rounds
// through level.next_dog_round on both maps; a Stage Clear, a team wipe or end_game removes any live
// variant, so none outlives its Stage (bz_variants_watch_end).
//
// Elites (Base Zombies ADR-0015, #106, tracer #360, director #361) are ordinary-round Zombie Variants: from round 12
// the round promotes some of its own fresh stock zombies (no extra AI, no spawn, no level.zombie_total change)
// into Elites with one readable rule each, on all four Stock Maps, in Enhanced Mode, Zombie Gauntlet and Gauntlet
// Roguelite alike (keyed on the round number, no Stage rule):
//   - Count: min( cap, 1 + floor( ( round - 12 ) / 6 ) ), the cap 3 for 1-2 players and 4 for 3-4; each Elite's
//     health is +25% per player past the first. The i-th of n is promoted once ceil( i x total / ( n + 1 ) ) of
//     the round's zombies have spawned, so they spread through the round.
//   - Brute: 4x round health (+25% per player past the first, at least 2,000), the stock run cycle (never
//     sprint), 1.5x hits, and armour: a bullet hit anywhere but the head or neck deals 50%. Explosives,
//     melee and headshots deal full damage.
//   - Readable: electrical short sparks pulsed on J_SpineUpper every 1.5 s (an all-4-map stock effect that
//     _bz_elem_new also loads) and "BRUTE" on the Elite line in the North Star top-right lane (one line for
//     every live Elite, up to four, each name in its kind's colour, #407). No health bar.
//   - Charger (#362): 2x round health (+25% per player past the first, at least 1,000), the stock sprint cycle
//     at a 1.25x playback rate, 1x hits. 1.25 is its bz_base_moveplaybackrate, so every mod slow
//     (maps\_bz_hooks bz_recompute_zombie_move_rate: Crossbow pin 0.30, Variant Cryo 0.50, Acid, Flame 0.80)
//     scales from the faster base: Cryo brings it to 0.625. Blood mist pulsed on J_Head every 1.0 s (the
//     all-4-map misc/fx_zombie_bloodsplat, also loaded by _bz_elem_new) and "CHARGER" on the Elite line.
//   - Round: it keeps the stock "zombie" animname, so stock get_enemy_count() counts it and the ordinary
//     round stays open while it lives; Insta-Kill, the Nuke and the Wunderwaffe treat it as a zombie.
//   - Kill: a 200-point bounty to a player killer and one random Power-up from the live pool, inside the
//     stock per-round drop cap (event=reward;drop=capped once the round reached it). A kill with no
//     attacker (the stock Nuke, the stock stuck-zombie failsafe) pays nothing and drops nothing. A Companion's
//     kill (killer_kind=companion) drops the Power-up but pays no bounty (#397).
//   - Volatile (#363): 3x round health (at least 1,500), stock movement, 1x hits. Fire and acid deal 25%
//     (the Flamethrower and its DoT, the Acid Sprayer stream, splash and puddles; their slows still apply). 0.75 s
//     after it dies it bursts within 160 units: players take a flat 40, zombies 1x round health credited to its
//     killer. A Cryo-chilled kill or a kill with no attacker (the Nuke) defuses it. A green pulse
//     (misc/fx_exp_raygun_impact) on J_SpineUpper every 2.5 s, the same effect five times for the burst, the
//     stock grenade explosion sound, and "VOLATILE" on the Elite line.
//   - Telemetry: BZ_EVENT|VARIANT|id=elite|elite_<kind>;event=plan|promote|fx|hud|hit|armour|resist|burst|death|
//     reward|unstuck|removed|skip;...
// Never in a Hellhound Round (the Pack Leader keeps those), never in Classic Mode. A Stage Clear, a team wipe or
// end_game removes any live Elite with its HUD line (bz_variants_watch_end): no points, no drop.
//
// Classic Mode never reaches this module: the hooks are registered through maps\_bz_hooks, which only
// runs them while bz_enabled() is true.
//
// Cross-file references: none. maps\_bz_hooks hands bz_variants_register() a struct of its own function
// pointers (bz_variants_api), and the Bonus Points drop goes through level.bz_drop_bonus_points_fn, so this
// module adds no entries to WaW 1.7's MAX_PRECACHE_ENTRIES table. It loads and precaches nothing.
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach; endon only in child threads).

// api: SpawnStruct with register_hook, enabled, map_name, player_label, kv, join, emit, points_modify and
// hud_lane_y (maps\_bz_hooks function pointers). Idempotent.
bz_variants_register( api )
{
	if ( IsDefined( level.bz_variants_registered ) && level.bz_variants_registered )
	{
		return;
	}
	level.bz_variants_registered = true;
	level.bz_variants_api = api;
	level.bz_reward_ammo_fn = ::bz_reward_ammo;

	[[ api.register_hook ]]( "pre_init", ::bz_variants_on_pre_init, "core" );
	[[ api.register_hook ]]( "init", ::bz_variants_init, "core" );
	[[ api.register_hook ]]( "player_damage", ::bz_variants_on_player_damage, "core" );
	[[ api.register_hook ]]( "round_start", ::bz_variants_on_round_start, "core" );
}

// The Elite pulse effects, loaded before the first wait as LoadFX requires. Each path is a verified all-4-map
// stock effect that maps\_bz_elem_new also loads (VERIFIED_ALL_4_MAP_FX in scripts/build_mod.py), so this adds
// no FX slot on any map. The key and path match each row's fx_name and fx_path (tests/test_bz_variants_elites.py).
bz_variants_on_pre_init()
{
	if ( !IsDefined( level._effect ) )
	{
		level._effect = [];
	}
	if ( !IsDefined( level._effect["bz_elite_brute"] ) )
	{
		level._effect["bz_elite_brute"] = LoadFX( "env/electrical/fx_elec_short_oneshot" );
	}
	if ( !IsDefined( level._effect["bz_elite_charger"] ) )
	{
		level._effect["bz_elite_charger"] = LoadFX( "misc/fx_zombie_bloodsplat" );
	}
	if ( !IsDefined( level._effect["bz_elite_volatile"] ) )
	{
		level._effect["bz_elite_volatile"] = LoadFX( "misc/fx_exp_raygun_impact" );
	}
}

bz_variants_init()
{
	if ( IsDefined( level.bz_variants_started ) && level.bz_variants_started )
	{
		return;
	}
	level.bz_variants_started = true;
	level.bz_variants_live = [];
	level.bz_variants_elite_hud = [];
	// Registered here, after every module's pre_init registration, so the Elite armour sees the hit's final
	// damage once every other actor_damage hook has scaled it.
	if ( IsDefined( level.bz_variants_api ) )
	{
		[[ level.bz_variants_api.register_hook ]]( "actor_damage", ::bz_variants_on_actor_damage, "core" );
	}
	// The test agent's force_elite verb (test profile only) promotes through this pointer.
	level.bz_variants_force_elite_fn = ::bz_variants_force_elite;
	level thread bz_variants_watch_hellhound_rounds();
	level thread bz_variants_watch_end( "gauntlet_stage_clear" );
	level thread bz_variants_watch_end( "gauntlet_run_wipe" );
	level thread bz_variants_watch_end( "end_game" );
}

// A Stage Clear (Stage Transition and its lobby handoff), a team wipe or the end of the game removes every
// live variant and stops new ones, so no Pack Leader lingers into a transition or the next map. Stock only
// lets a Stage clear once the Hellhound Round is over, so this is a backstop, not the usual path.
bz_variants_watch_end( note )
{
	level waittill( note );
	bz_variants_remove_all( note );
}

// Deletes every live variant without a kill (no points, no drop, no round hold), with its tag FX and HUD.
// Returns how many it removed.
bz_variants_remove_all( reason )
{
	level.bz_variants_closed = true;
	if ( !IsDefined( level.bz_variants_live ) )
	{
		return 0;
	}
	live = level.bz_variants_live;
	level.bz_variants_live = [];
	removed = 0;
	for ( i = 0; i < live.size; i++ )
	{
		rec = live[i];
		if ( rec.released )
		{
			continue;
		}
		rec.released = true;
		bz_variants_fx_clear( rec );
		bz_variants_hud_clear( rec, reason );
		if ( IsDefined( rec.ai ) )
		{
			rec.ai Delete();
		}
		removed++;
		fields = [];
		fields[0] = bz_variants_kv( "id", rec.v.id );
		fields[1] = bz_variants_kv( "event", "removed" );
		fields[2] = bz_variants_kv( "round", rec.round );
		fields[3] = bz_variants_kv( "reason", reason );
		bz_variants_emit( fields );
	}
	return removed;
}

bz_variants_closed()
{
	return IsDefined( level.bz_variants_closed ) && level.bz_variants_closed;
}

// ---------------------------------------------------------------------------
// Variant table and rules (pure; tests/test_bz_variants.py)
// ---------------------------------------------------------------------------

// The variant's tuning row, or undefined for an unknown id. Starting values from ADR-0013, expected to
// change after playtests.
bz_variants_get( id )
{
	if ( !IsDefined( id ) )
	{
		return undefined;
	}
	if ( id == "elite_brute" )
	{
		return bz_variants_get_brute();
	}
	if ( id == "elite_charger" )
	{
		return bz_variants_get_charger();
	}
	if ( id == "elite_volatile" )
	{
		return bz_variants_get_volatile();
	}
	if ( id != "pack_leader" )
	{
		return undefined;
	}
	v = SpawnStruct();
	v.id = "pack_leader";
	v.tier = "boss";
	v.animname = "boss_zombie";
	v.min_round = 10;
	v.health_mult = 8;
	v.extra_player_pct = 50;
	v.min_health = 4000;
	v.hit_mult = 1;
	v.kill_points = 500;
	v.stall_ms = 20000;
	v.callout = "PACK LEADER";
	v.reward = "bonus_points";
	return v;
}

// The Brute (ADR-0015; starting tuning from #106, expected to change after playtests).
bz_variants_get_brute()
{
	v = SpawnStruct();
	v.id = "elite_brute";
	v.tier = "elite";
	v.kind = "brute";
	v.animname = "zombie";
	v.min_round = bz_variants_elite_min_round();
	v.count_step = 6;
	v.health_mult = 4;
	v.extra_player_pct = 25;
	v.min_health = 2000;
	v.hit_mult = 1.5;
	v.armour_body_pct = 50;
	v.rate_mult = 1;
	v.burst_radius = 0;
	v.burst_player_dmg = 0;
	v.resist_fire_acid_pct = 100;
	v.bounty = bz_variants_elite_bounty();
	v.kill_points = v.bounty;
	v.stall_ms = 20000;
	v.callout = "BRUTE";
	v.hud_color = ( 0.55, 0.78, 1.0 );
	v.hud_code = "^5";
	v.reward = "random_in_cap";
	v.fx_name = "bz_elite_brute";
	v.fx_path = "env/electrical/fx_elec_short_oneshot";
	v.fx_tag = "J_SpineUpper";
	v.fx_period_ms = 1500;
	return v;
}

// The Charger (ADR-0015, #362; starting tuning from #106, expected to change after playtests): fragile and very
// fast. The stock sprint cycle, with rate_mult as its base playback rate, so the mod's slows scale from it.
bz_variants_get_charger()
{
	v = SpawnStruct();
	v.id = "elite_charger";
	v.tier = "elite";
	v.kind = "charger";
	v.animname = "zombie";
	v.move = "sprint";
	v.min_round = bz_variants_elite_min_round();
	v.count_step = 6;
	v.health_mult = 2;
	v.extra_player_pct = 25;
	v.min_health = 1000;
	v.hit_mult = 1;
	v.armour_body_pct = 100;
	v.rate_mult = 1.25;
	v.burst_radius = 0;
	v.burst_player_dmg = 0;
	v.resist_fire_acid_pct = 100;
	v.bounty = bz_variants_elite_bounty();
	v.kill_points = v.bounty;
	v.stall_ms = 20000;
	v.callout = "CHARGER";
	v.hud_color = ( 1.0, 0.42, 0.32 );
	v.hud_code = "^1";
	v.reward = "random_in_cap";
	v.fx_name = "bz_elite_charger";
	v.fx_path = "misc/fx_zombie_bloodsplat";
	v.fx_tag = "J_Head";
	v.fx_period_ms = 1000;
	return v;
}


// The Volatile (ADR-0015, #363; starting tuning from #106, expected to change after playtests). Stock movement
// (move "stock": no run cycle forced), fire and acid at 25%, and the death burst.
bz_variants_get_volatile()
{
	v = SpawnStruct();
	v.id = "elite_volatile";
	v.tier = "elite";
	v.kind = "volatile";
	v.animname = "zombie";
	v.move = "stock";
	v.min_round = bz_variants_elite_min_round();
	v.count_step = 6;
	v.health_mult = 3;
	v.extra_player_pct = 25;
	v.min_health = 1500;
	v.hit_mult = 1;
	v.armour_body_pct = 100;
	v.rate_mult = 1;
	v.burst_radius = 160;
	v.burst_player_dmg = 40;
	v.burst_zombie_mult = 1;
	v.burst_delay_ms = 750;
	v.resist_fire_acid_pct = 25;
	v.bounty = bz_variants_elite_bounty();
	v.kill_points = v.bounty;
	v.stall_ms = 20000;
	v.callout = "VOLATILE";
	v.hud_color = ( 0.55, 1.0, 0.35 );
	v.hud_code = "^2";
	v.reward = "random_in_cap";
	v.fx_name = "bz_elite_volatile";
	v.fx_path = "misc/fx_exp_raygun_impact";
	v.fx_tag = "J_SpineUpper";
	v.fx_period_ms = 2500;
	return v;
}

// Every Elite row this build ships.
bz_variants_elite_ids()
{
	ids = [];
	ids[0] = "elite_brute";
	ids[1] = "elite_charger";
	ids[2] = "elite_volatile";
	return ids;
}

// A row that keeps whatever movement stock gave the zombie (the Volatile) rather than the run cycle.
bz_variants_keeps_stock_move( v )
{
	return IsDefined( v ) && IsDefined( v.move ) && v.move == "stock";
}

bz_variants_is_elite( v )
{
	return IsDefined( v ) && IsDefined( v.tier ) && v.tier == "elite";
}

// Stock WaW 1.7 zombie health for a round: 150, +100 a round to round 9, then +10% a round
// (_zombiemode.gsc ai_calculate_health). A Hellhound Round skips that call, so level.zombie_health
// still holds the previous round's value there; the formula uses the round itself.
bz_variants_round_zombie_health( round_num )
{
	r = 1;
	if ( IsDefined( round_num ) && Int( round_num ) > 1 )
	{
		r = Int( round_num );
	}

	hp = 150;
	for ( i = 2; i <= r; i++ )
	{
		if ( i >= 10 )
		{
			hp += Int( hp * 0.1 );
		}
		else
		{
			hp = Int( hp + 100 );
		}
		// Far past any reachable round; stock itself overflows near round 160.
		if ( hp > 50000000 )
		{
			return 50000000;
		}
	}
	return hp;
}

// mult x round zombie health x (1 + pct% per player past the first), at least min_health.
bz_variants_calc_health( v, round_num, player_count )
{
	n = 1;
	if ( IsDefined( player_count ) && Int( player_count ) > 1 )
	{
		n = Int( player_count );
	}
	// Float math, then one Int(): the product passes 2^31 long before the round health does.
	hp = bz_variants_round_zombie_health( round_num ) * 1.0 * v.health_mult * ( 100 + v.extra_player_pct * ( n - 1 ) ) / 100;
	if ( hp > 2000000000 )
	{
		return 2000000000;
	}
	if ( hp < v.min_health )
	{
		return v.min_health;
	}
	return Int( hp );
}

// The two maps with Hellhound Rounds. Shi No Numa's "boss_zombie" exemptions are build-time backports of
// Der Riese's (#268). Nacht der Untoten and Verruckt have no Hellhound Rounds, so no Pack Leader.
bz_variants_pack_leader_map( map_name )
{
	return IsDefined( map_name ) && ( map_name == "nazi_zombie_factory" || map_name == "nazi_zombie_sumpf" );
}

// One Pack Leader per Hellhound Round at round 10 or later, outside Classic Mode, on its maps.
// Returns "" when one is due, else the reason it is not.
bz_variants_pack_leader_skip_reason( enabled, round_num, map_name )
{
	if ( !IsDefined( enabled ) || !enabled )
	{
		return "classic";
	}
	if ( !bz_variants_pack_leader_map( map_name ) )
	{
		return "map";
	}
	v = bz_variants_get( "pack_leader" );
	if ( !IsDefined( round_num ) || Int( round_num ) < v.min_round )
	{
		return "round";
	}
	return "";
}

// Stock _zombiemode_score round_up_to_ten().
bz_variants_round_up_to_ten( score )
{
	new_score = score - score % 10;
	if ( new_score < score )
	{
		new_score += 10;
	}
	return new_score;
}

// ---------------------------------------------------------------------------
// api forwarding (maps\_bz_hooks function pointers)
// ---------------------------------------------------------------------------

bz_variants_enabled()
{
	if ( !IsDefined( level.bz_variants_api ) )
	{
		return false;
	}
	return [[ level.bz_variants_api.enabled ]]();
}

bz_variants_map_name()
{
	if ( !IsDefined( level.bz_variants_api ) )
	{
		return "";
	}
	return [[ level.bz_variants_api.map_name ]]();
}

bz_variants_gauntlet()
{
	if ( !IsDefined( level.bz_variants_api ) || !IsDefined( level.bz_variants_api.gauntlet_enabled ) )
	{
		return false;
	}
	return [[ level.bz_variants_api.gauntlet_enabled ]]();
}

bz_variants_kv( key, value )
{
	return [[ level.bz_variants_api.kv ]]( key, value );
}

bz_variants_emit( fields )
{
	[[ level.bz_variants_api.emit ]]( "VARIANT", [[ level.bz_variants_api.join ]]( fields ) );
}

bz_variants_vec( v )
{
	return Int( v[0] ) + "," + Int( v[1] ) + "," + Int( v[2] );
}

// ---------------------------------------------------------------------------
// Hellhound Round integration
// ---------------------------------------------------------------------------

// Stock dog_round_start() notifies "dog_round_starting" after round_think() has raised
// level.round_number, so level.round_number is the Hellhound Round's own number here.
bz_variants_watch_hellhound_rounds()
{
	level endon( "end_game" );

	for ( ;; )
	{
		level waittill( "dog_round_starting" );
		bz_variants_on_hellhound_round( level.round_number );
	}
}

bz_variants_on_hellhound_round( round_num )
{
	reason = bz_variants_pack_leader_skip_reason( bz_variants_enabled(), round_num, bz_variants_map_name() );
	if ( reason == "classic" )
	{
		return false;
	}
	if ( reason == "" && bz_variants_closed() )
	{
		reason = "closed";
	}
	if ( reason != "" )
	{
		fields = [];
		fields[0] = bz_variants_kv( "id", "pack_leader" );
		fields[1] = bz_variants_kv( "event", "skip" );
		fields[2] = bz_variants_kv( "round", Int( round_num ) );
		fields[3] = bz_variants_kv( "reason", reason );
		bz_variants_emit( fields );
		return false;
	}
	level thread bz_variants_pack_leader_round( Int( round_num ) );
	return true;
}

bz_variants_pack_leader_round( round_num )
{
	level endon( "end_game" );
	level endon( "intermission" );

	// Stock dog_round_spawning() sets level.zombie_total to the round's hound count once its 7 s
	// intro ends, and counts it down per spawn. Spawning while it is above 0 keeps the round open.
	for ( i = 0; i < 400; i++ )
	{
		if ( bz_variants_closed() || !IsDefined( level.round_number ) || Int( level.round_number ) != round_num )
		{
			return;
		}
		if ( IsDefined( level.zombie_total ) && level.zombie_total > 0 )
		{
			break;
		}
		wait( 0.05 );
	}
	if ( !IsDefined( level.zombie_total ) || level.zombie_total <= 0 )
	{
		bz_variants_emit_fail( "pack_leader", round_num, "no_hounds" );
		return;
	}
	bz_variants_spawn( "pack_leader", round_num );
}

// ---------------------------------------------------------------------------
// Spawning
// ---------------------------------------------------------------------------

// A live spawner from level.enemy_spawns (the zone manager keeps only open zones' spawners there).
bz_variants_pick_spawner( spawners )
{
	if ( !IsDefined( spawners ) )
	{
		return undefined;
	}
	live = [];
	for ( i = 0; i < spawners.size; i++ )
	{
		if ( IsDefined( spawners[i] ) && ( !IsDefined( spawners[i].locked_spawner ) || !spawners[i].locked_spawner ) )
		{
			live[live.size] = spawners[i];
		}
	}
	if ( live.size == 0 )
	{
		return undefined;
	}
	return live[RandomInt( live.size )];
}

// The hound intro, spawn retries and stock actor setup all yield. Never borrow
// another round's zombie_total for the Pack Leader's round hold.
bz_variants_can_spawn_leader( round_num )
{
	return !bz_variants_closed() && IsDefined( level.round_number ) && Int( level.round_number ) == round_num && bz_variants_dog_round_active();
}

bz_variants_spawn( id, round_num )
{
	v = bz_variants_get( id );
	ai = undefined;
	// A spawner can refuse (one already used this frame, the AI cap): try open spawners for about 5 s.
	for ( attempt = 0; attempt < 20; attempt++ )
	{
		if ( !bz_variants_can_spawn_leader( round_num ) )
		{
			bz_variants_emit_fail( id, round_num, "closed" );
			return undefined;
		}
		spawner = bz_variants_pick_spawner( level.enemy_spawns );
		if ( !IsDefined( spawner ) )
		{
			bz_variants_emit_fail( id, round_num, "no_spawner" );
			return undefined;
		}
		// As stock spawn_zombie(), but forced: a Boss must not be refused because a player can see the spot.
		spawner.script_moveoverride = true;
		ai = spawner StalingradSpawn();
		spawner.count = 666;
		if ( IsDefined( ai ) && IsAlive( ai ) )
		{
			break;
		}
		ai = undefined;
		wait( 0.25 );
	}
	if ( !IsDefined( ai ) )
	{
		bz_variants_emit_fail( id, round_num, "spawn_failed" );
		return undefined;
	}

	// The stock zombie_spawn_init() spawn function runs in its own thread and ends by picking a run
	// cycle (zombie_move_speed). Apply the variant after it, so it cannot overwrite the animname or health.
	for ( i = 0; i < 40; i++ )
	{
		if ( !IsDefined( ai ) || !IsAlive( ai ) || IsDefined( ai.zombie_move_speed ) )
		{
			break;
		}
		wait( 0.05 );
	}
	if ( !IsDefined( ai ) || !IsAlive( ai ) || !IsDefined( ai.zombie_move_speed ) )
	{
		// An unpromoted stock zombie would count against the last hound's enemy check.
		if ( IsDefined( ai ) && IsAlive( ai ) )
		{
			ai Delete();
		}
		bz_variants_emit_fail( id, round_num, "init_timeout" );
		return undefined;
	}
	// The Stage cleared or the game ended while it was being set up.
	if ( !bz_variants_can_spawn_leader( round_num ) )
	{
		ai Delete();
		bz_variants_emit_fail( id, round_num, "closed" );
		return undefined;
	}

	rec = bz_variants_apply( ai, v, round_num, GetPlayers().size );
	ai thread bz_variants_watch_death( rec );
	ai thread bz_variants_think( rec );
	level thread bz_variants_watch_removed( rec );
	level thread bz_variants_spawn_lightning( rec, ai.origin );
	level thread bz_variants_fx_think( rec );
	if ( bz_variants_hud_show( rec ) )
	{
		level thread bz_variants_hud_think( rec );
	}
	return ai;
}

// Turns a freshly initialised stock zombie into the variant. A Boss (the Pack Leader) holds its Hellhound Round
// open; an Elite is one of its ordinary round's own zombies, which stock get_enemy_count() already counts.
// Returns the variant record the watchers share.
bz_variants_apply( ai, v, round_num, player_count )
{
	bz_variants_alias_anims( v.animname );

	hp = bz_variants_calc_health( v, round_num, player_count );
	ai.bz_variant_id = v.id;
	ai.animname = v.animname;
	ai.maxhealth = hp;
	ai.health = hp;
	// Draw only from the cycles the map defines: Nacht der Untoten has run1-3 and sprint1-2 (#361).
	if ( bz_variants_sprints( v ) )
	{
		ai.zombie_move_speed = "sprint";
		bz_variants_set_sprint_anim( ai, RandomIntRange( 1, bz_variants_anim_count( v.animname, "sprint", 3 ) + 1 ) );
	}
	else if ( !bz_variants_keeps_stock_move( v ) )
	{
		ai.zombie_move_speed = "run";
		bz_variants_set_run_anim( ai, RandomIntRange( 1, bz_variants_anim_count( v.animname, "run", 5 ) + 1 ) );
	}
	base_rate = bz_variants_apply_rate( ai, v );

	rec = SpawnStruct();
	rec.v = v;
	rec.ai = ai;
	rec.round = Int( round_num );
	rec.health = hp;
	rec.released = false;
	rec.anchor = ai.origin;
	rec.progress_ms = GetTime();
	rec.fx_ents = [];
	rec.pulses = 0;
	rec.base_rate = base_rate;

	// Stock round_wait() and dog_death() read level.zombie_total: the Pack Leader is one enemy still to come.
	rec.holds_round = !bz_variants_is_elite( v ) && IsDefined( level.zombie_total );
	if ( rec.holds_round )
	{
		level.zombie_total++;
	}

	if ( !IsDefined( level.bz_variants_live ) )
	{
		level.bz_variants_live = [];
	}
	level.bz_variants_live[level.bz_variants_live.size] = rec;

	event = "spawn";
	if ( bz_variants_is_elite( v ) )
	{
		event = "promote";
	}
	fields = [];
	fields[0] = bz_variants_kv( "id", v.id );
	fields[1] = bz_variants_kv( "event", event );
	fields[2] = bz_variants_kv( "health", hp );
	fields[3] = bz_variants_kv( "round", rec.round );
	fields[4] = bz_variants_kv( "players", player_count );
	fields[5] = bz_variants_kv( "origin", bz_variants_vec( ai.origin ) );
	fields[6] = bz_variants_kv( "move", ai.zombie_move_speed );
	if ( bz_variants_is_elite( v ) )
	{
		spawned = -1;
		if ( IsDefined( ai.bz_elite_spawned ) )
		{
			spawned = ai.bz_elite_spawned;
		}
		fields[7] = bz_variants_kv( "kind", v.kind );
		fields[8] = bz_variants_kv( "spawned", spawned );
		fields[9] = bz_variants_kv( "forced", Int( IsDefined( ai.bz_elite_forced ) && ai.bz_elite_forced ) );
		if ( IsDefined( base_rate ) )
		{
			fields[10] = bz_variants_kv( "rate", base_rate );
		}
	}
	bz_variants_emit( fields );
	return rec;
}

// Every stock animation table keyed by animname (Der Riese _zombiemode, _zombiemode_spawner,
// _zombiemode_tesla and the zombie melee animscript) gets the "zombie" set under the variant's name.
bz_variants_alias_anims( name )
{
	if ( !IsDefined( name ) || name == "zombie" )
	{
		return;
	}
	if ( IsDefined( level.scr_anim ) && IsDefined( level.scr_anim["zombie"] ) && !IsDefined( level.scr_anim[name] ) )
	{
		level.scr_anim[name] = level.scr_anim["zombie"];
	}
	if ( IsDefined( level._zombie_deaths ) && IsDefined( level._zombie_deaths["zombie"] ) && !IsDefined( level._zombie_deaths[name] ) )
	{
		level._zombie_deaths[name] = level._zombie_deaths["zombie"];
	}
	if ( IsDefined( level._zombie_rise_anims ) && IsDefined( level._zombie_rise_anims["zombie"] ) && !IsDefined( level._zombie_rise_anims[name] ) )
	{
		level._zombie_rise_anims[name] = level._zombie_rise_anims["zombie"];
	}
	if ( IsDefined( level._zombie_rise_death_anims ) && IsDefined( level._zombie_rise_death_anims["zombie"] ) && !IsDefined( level._zombie_rise_death_anims[name] ) )
	{
		level._zombie_rise_death_anims[name] = level._zombie_rise_death_anims["zombie"];
	}
	if ( IsDefined( level._zombie_tesla_death ) && IsDefined( level._zombie_tesla_death["zombie"] ) && !IsDefined( level._zombie_tesla_death[name] ) )
	{
		level._zombie_tesla_death[name] = level._zombie_tesla_death["zombie"];
	}
	if ( IsDefined( level._zombie_tesla_crawl_death ) && IsDefined( level._zombie_tesla_crawl_death["zombie"] ) && !IsDefined( level._zombie_tesla_crawl_death[name] ) )
	{
		level._zombie_tesla_crawl_death[name] = level._zombie_tesla_crawl_death["zombie"];
	}
	if ( IsDefined( level._zombie_board_taunt ) && IsDefined( level._zombie_board_taunt["zombie"] ) && !IsDefined( level._zombie_board_taunt[name] ) )
	{
		level._zombie_board_taunt[name] = level._zombie_board_taunt["zombie"];
	}
	if ( IsDefined( level._zombie_taunt ) && IsDefined( level._zombie_taunt["zombie"] ) && !IsDefined( level._zombie_taunt[name] ) )
	{
		level._zombie_taunt[name] = level._zombie_taunt["zombie"];
	}
	if ( IsDefined( level._zombie_run_taunt ) && IsDefined( level._zombie_run_taunt["zombie"] ) && !IsDefined( level._zombie_run_taunt[name] ) )
	{
		level._zombie_run_taunt[name] = level._zombie_run_taunt["zombie"];
	}
	if ( IsDefined( level._zombie_melee ) && IsDefined( level._zombie_melee["zombie"] ) && !IsDefined( level._zombie_melee[name] ) )
	{
		level._zombie_melee[name] = level._zombie_melee["zombie"];
	}
	if ( IsDefined( level._zombie_run_melee ) && IsDefined( level._zombie_run_melee["zombie"] ) && !IsDefined( level._zombie_run_melee[name] ) )
	{
		level._zombie_run_melee[name] = level._zombie_run_melee["zombie"];
	}
	if ( IsDefined( level._zombie_walk_melee ) && IsDefined( level._zombie_walk_melee["zombie"] ) && !IsDefined( level._zombie_walk_melee[name] ) )
	{
		level._zombie_walk_melee[name] = level._zombie_walk_melee["zombie"];
	}
	if ( IsDefined( level._zombie_stumpy_melee ) && IsDefined( level._zombie_stumpy_melee["zombie"] ) && !IsDefined( level._zombie_stumpy_melee[name] ) )
	{
		level._zombie_stumpy_melee[name] = level._zombie_stumpy_melee["zombie"];
	}
	if ( IsDefined( level._zombie_melee_crawl ) && IsDefined( level._zombie_melee_crawl["zombie"] ) && !IsDefined( level._zombie_melee_crawl[name] ) )
	{
		level._zombie_melee_crawl[name] = level._zombie_melee_crawl["zombie"];
	}
}

// How many stock cycles prefix1, prefix2, ... ("run", "sprint") the animname's table has, up to most, at least 1.
// Nacht der Untoten has 3 runs and 2 sprints; the other maps 5 or more runs and 3 or more sprints (#361).
bz_variants_anim_count( name, prefix, most )
{
	if ( !IsDefined( name ) || !IsDefined( level.scr_anim ) || !IsDefined( level.scr_anim[name] ) )
	{
		return 1;
	}
	n = 0;
	for ( i = 1; i <= most; i++ )
	{
		if ( !IsDefined( level.scr_anim[name][prefix + i] ) )
		{
			break;
		}
		n = i;
	}
	if ( n < 1 )
	{
		return 1;
	}
	return n;
}

// Stock maps\_utility::set_run_anim( "run" + n ), plus the zombie's run_combatanim.
bz_variants_set_run_anim( ai, n )
{
	if ( !bz_variants_set_move_anim( ai, "run" + n ) )
	{
		return false;
	}
	ai.bz_variant_run_n = n;
	return true;
}

// Stock zombie_spawn_init()'s "sprint" case: set_run_anim( "sprint" + n ), n in 1-3 (#362, the Charger).
bz_variants_set_sprint_anim( ai, n )
{
	return bz_variants_set_move_anim( ai, "sprint" + n );
}

bz_variants_set_move_anim( ai, name )
{
	if ( !IsDefined( level.scr_anim ) || !IsDefined( level.scr_anim[ai.animname] ) )
	{
		return false;
	}
	run = level.scr_anim[ai.animname][name];
	if ( !IsDefined( run ) )
	{
		return false;
	}
	ai.alwaysRunForward = true;
	if ( IsDefined( ai.a ) )
	{
		ai.a.combatrunanim = run;
	}
	ai.run_noncombatanim = run;
	ai.walk_combatanim = run;
	ai.walk_noncombatanim = run;
	ai.preCombatRunEnabled = false;
	ai.run_combatanim = run;
	return true;
}

// A variant that moves on the stock sprint cycle (the Charger); every other keeps the run cycle.
bz_variants_sprints( v )
{
	return IsDefined( v ) && IsDefined( v.move ) && v.move == "sprint";
}

// The base playback rate a variant moves at: rate_mult over the stock 1 (stock zombie_spawn_init() never sets a
// rate), 1 without one. Never read from the zombie's live moveplaybackrate: a slow, a stun or the test agent's pin
// can hold that at 0.01 when it is promoted (live, #362: 1.25 x a pinned 0.01). Pure.
bz_variants_base_rate( v )
{
	if ( IsDefined( v ) && IsDefined( v.rate_mult ) && v.rate_mult > 0 )
	{
		return v.rate_mult;
	}
	return 1.0;
}

// Set the new base and immediately apply active slows and stuns to it. A full-health candidate can already
// be stunned by a nearby arc. A 1x variant keeps its stock speed unless promotion removes a Blitz boost.
bz_variants_apply_rate( ai, v )
{
	if ( !IsDefined( v ) || !IsDefined( v.rate_mult ) || ( v.rate_mult == 1 && !IsDefined( ai.gauntlet_blitz ) ) )
	{
		return undefined;
	}
	rate = bz_variants_base_rate( v );
	ai.bz_base_moveplaybackrate = rate;
	[[ level.bz_recompute_rate_fn ]]( ai );
	return rate;
}

// The anti-stall tick's guard: a base rate something else reset is put back. A slow in force keeps its own
// moveplaybackrate (the composer's next pass scales it from the restored base).
bz_variants_keep_rate( ai, rec )
{
	if ( !IsDefined( rec.base_rate ) )
	{
		return false;
	}
	if ( IsDefined( ai.bz_base_moveplaybackrate ) && ai.bz_base_moveplaybackrate == rec.base_rate )
	{
		return false;
	}
	ai.bz_base_moveplaybackrate = rec.base_rate;
	return true;
}

// Stock code can switch a zombie to a sprint later (the last zombie of a round sprints). The Pack
// Leader stays on its run cycle; a crawler (has_legs false) keeps its crawl.
bz_variants_keep_run( ai )
{
	if ( IsDefined( ai.has_legs ) && !ai.has_legs )
	{
		return false;
	}
	sprinting = IsDefined( ai.zombie_move_speed ) && ai.zombie_move_speed == "sprint";
	if ( !sprinting && IsDefined( ai.run_combatanim ) && IsDefined( level.scr_anim ) && IsDefined( level.scr_anim[ai.animname] ) )
	{
		// Verruckt and Der Riese define sprint4.
		for ( i = 1; i <= 4; i++ )
		{
			sprint = level.scr_anim[ai.animname]["sprint" + i];
			if ( IsDefined( sprint ) && ai.run_combatanim == sprint )
			{
				sprinting = true;
			}
		}
	}
	if ( !sprinting )
	{
		return false;
	}
	n = 1;
	if ( IsDefined( ai.bz_variant_run_n ) )
	{
		n = ai.bz_variant_run_n;
	}
	ai.zombie_move_speed = "run";
	return bz_variants_set_run_anim( ai, n );
}

bz_variants_emit_fail( id, round_num, reason )
{
	fields = [];
	fields[0] = bz_variants_kv( "id", id );
	fields[1] = bz_variants_kv( "event", "spawn_failed" );
	fields[2] = bz_variants_kv( "round", Int( round_num ) );
	fields[3] = bz_variants_kv( "reason", reason );
	bz_variants_emit( fields );
}

// ---------------------------------------------------------------------------
// Hits, death and the round hold
// ---------------------------------------------------------------------------

// player_damage hook (maps\_bz_hooks::bz_player_damage_override): every hit a variant lands is scaled by
// its hit_mult (1 for the Pack Leader) before Class and Perk saves see it, and logged with its reach.
bz_variants_on_player_damage( player, ctx )
{
	// A Volatile's burst (bz_variants_elite_burst) marks the player for the length of its DoDamage: the engine has
	// already scaled that hit by stock _gameskill's player_damageMultiplier (40 arrived as 12 on Der Riese, #363), so
	// the hit is set back to its flat damage here, before Class and Perk saves see it.
	if ( IsDefined( ctx ) && IsDefined( player ) && IsDefined( player.bz_variants_burst_dmg ) )
	{
		ctx.damage = player.bz_variants_burst_dmg;
		return;
	}
	if ( !IsDefined( ctx ) || !IsDefined( ctx.attacker ) || !IsDefined( ctx.attacker.bz_variant_id ) )
	{
		return;
	}
	v = bz_variants_get( ctx.attacker.bz_variant_id );
	if ( !IsDefined( v ) )
	{
		return;
	}
	base = Int( ctx.damage );
	ctx.damage = Int( ctx.damage * v.hit_mult );

	// Each landed hit, with its reach: dog_round_start() raises ai_meleeRange to 100 for the hounds.
	dist = -1;
	if ( IsDefined( player ) && IsDefined( player.origin ) && IsDefined( ctx.attacker.origin ) )
	{
		dist = Int( Distance( ( player.origin[0], player.origin[1], 0 ), ( ctx.attacker.origin[0], ctx.attacker.origin[1], 0 ) ) );
	}
	fields = [];
	fields[0] = bz_variants_kv( "id", v.id );
	fields[1] = bz_variants_kv( "event", "hit" );
	fields[2] = bz_variants_kv( "base", base );
	fields[3] = bz_variants_kv( "damage", ctx.damage );
	fields[4] = bz_variants_kv( "dist", dist );
	bz_variants_emit( fields );
}

bz_variants_watch_death( rec )
{
	self waittill( "death", attacker );
	// An Elite's killer is only the attacker the death names: the stock Nuke and the stock stuck-zombie
	// failsafe kill with none, and must not be credited to whoever last hit it (ADR-0015).
	if ( !IsDefined( attacker ) && !bz_variants_is_elite( rec.v ) && IsDefined( self ) && IsDefined( self.attacker ) )
	{
		attacker = self.attacker;
	}
	bz_variants_on_death( rec, attacker );
}

// A deleted actor never sends "death": release the round hold anyway, so a removed Pack Leader cannot
// hold the Hellhound Round open.
bz_variants_watch_removed( rec )
{
	level endon( "end_game" );

	while ( IsDefined( rec.ai ) && !rec.released )
	{
		wait( 0.25 );
	}
	if ( rec.released )
	{
		return;
	}
	bz_variants_release_round_hold( rec, rec.anchor );
	bz_variants_fx_clear( rec );
	bz_variants_hud_clear( rec, "removed" );
	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "removed" );
	fields[2] = bz_variants_kv( "round", rec.round );
	bz_variants_emit( fields );
}

bz_variants_on_death( rec, attacker )
{
	origin = rec.anchor;
	if ( IsDefined( rec.ai ) && IsDefined( rec.ai.origin ) )
	{
		origin = rec.ai.origin;
	}
	if ( bz_variants_is_elite( rec.v ) )
	{
		bz_variants_elite_on_death( rec, attacker, origin );
		return;
	}
	// A Companion's kill pays no kill points (#397); its drop still comes.
	points = 0;
	if ( !bz_variants_companion_kill( rec.ai, attacker ) )
	{
		points = bz_variants_award_kill( rec.v, attacker );
	}
	last = bz_variants_release_round_hold( rec, origin );
	bz_variants_fx_clear( rec );
	bz_variants_hud_clear( rec, "death" );

	killer = "none";
	if ( IsDefined( attacker ) && IsPlayer( attacker ) )
	{
		killer = [[ level.bz_variants_api.player_label ]]( attacker );
	}
	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "death" );
	fields[2] = bz_variants_kv( "round", rec.round );
	fields[3] = bz_variants_kv( "killer", killer );
	fields[4] = bz_variants_kv( "points", points );
	fields[5] = bz_variants_kv( "last", Int( last ) );
	fields[6] = bz_variants_kv( "origin", bz_variants_vec( origin ) );
	bz_variants_emit( fields );

	bz_variants_drop_reward( rec, origin );
}

// The killer's kill points, scaled like a stock kill (_zombiemode_score player_add_points "death"):
// the Base Zombies points hooks, rounded up to ten, times Double Points. Returns the points added.
bz_variants_award_kill( v, attacker )
{
	if ( !IsDefined( attacker ) || !IsPlayer( attacker ) || !IsAlive( attacker ) )
	{
		return 0;
	}
	if ( IsDefined( level.intermission ) && level.intermission )
	{
		return 0;
	}
	points = [[ level.bz_variants_api.points_modify ]]( attacker, v.kill_points, "death" );
	points = bz_variants_round_up_to_ten( Int( points ) );
	if ( IsDefined( level.zombie_vars ) && IsDefined( level.zombie_vars["zombie_point_scalar"] ) )
	{
		points = points * level.zombie_vars["zombie_point_scalar"];
	}
	if ( points <= 0 )
	{
		return 0;
	}
	attacker.score += points;
	if ( IsDefined( attacker.score_total ) )
	{
		attacker.score_total += points;
	}
	return points;
}

// Stock get_enemy_count(): live axis AI other than "boss_zombie".
bz_variants_enemy_count( enemies )
{
	count = 0;
	for ( i = 0; i < enemies.size; i++ )
	{
		if ( IsDefined( enemies[i] ) && IsAlive( enemies[i] ) && ( !IsDefined( enemies[i].animname ) || enemies[i].animname != "boss_zombie" ) )
		{
			count++;
		}
	}
	return count;
}

// Gives back the enemy the Pack Leader added to level.zombie_total. When it was the last enemy of its
// Hellhound Round, fires the stock "last_dog_down" so dog_round_aftermath() drops Max Ammo and ends
// the round as it would after the last hound. Returns true then.
bz_variants_release_round_hold( rec, origin )
{
	if ( rec.released )
	{
		return false;
	}
	rec.released = true;
	bz_variants_forget( rec );

	if ( !rec.holds_round )
	{
		return false;
	}
	// Only the Hellhound Round it holds: never touch a later round's count.
	if ( !IsDefined( level.round_number ) || Int( level.round_number ) != rec.round || !bz_variants_dog_round_active() )
	{
		return false;
	}
	if ( !IsDefined( level.zombie_total ) || level.zombie_total <= 0 )
	{
		return false;
	}
	level.zombie_total--;
	if ( level.zombie_total > 0 || bz_variants_enemy_count( GetAiSpeciesArray( "axis", "all" ) ) > 0 )
	{
		return false;
	}
	// Stock deletes Max Ammo outside playable_area. A window kill or a removed leader's last
	// anchor can be outside, so share the playable drop spot with Bonus Points.
	rec.spot = bz_variants_reward_spot( origin );
	level.last_dog_origin = rec.spot.origin;
	level notify( "last_dog_down" );
	return true;
}

bz_variants_dog_round_active()
{
	return IsDefined( level.flag ) && IsDefined( level.flag["dog_round"] ) && level.flag["dog_round"];
}

bz_variants_forget( rec )
{
	if ( !IsDefined( level.bz_variants_live ) )
	{
		return;
	}
	kept = [];
	for ( i = 0; i < level.bz_variants_live.size; i++ )
	{
		if ( level.bz_variants_live[i] != rec )
		{
			kept[kept.size] = level.bz_variants_live[i];
		}
	}
	level.bz_variants_live = kept;
}

// ---------------------------------------------------------------------------
// Anti-stall
// ---------------------------------------------------------------------------

bz_variants_think( rec )
{
	self endon( "death" );

	for ( ;; )
	{
		wait( 1 );
		bz_variants_think_tick( self, rec );
	}
}

// One anti-stall tick: a run-cycle variant drops any sprint stock gave it, a sprinting one (the Charger) keeps its
// own, a reset base rate comes back, then the stall check.
bz_variants_think_tick( ai, rec )
{
	if ( !bz_variants_sprints( rec.v ) && !bz_variants_keeps_stock_move( rec.v ) )
	{
		bz_variants_keep_run( ai );
	}
	bz_variants_keep_rate( ai, rec );
	bz_variants_stall_tick( rec, GetTime(), GetPlayers(), bz_variants_spawn_points( ai ) );
}

// Shi No Numa's open hound spawners are the floor positions. Der Riese
// keeps its positions separate from the spawners.
bz_variants_hound_points()
{
	if ( IsDefined( level.enemy_dog_locations ) )
	{
		return level.enemy_dog_locations;
	}
	if ( bz_variants_map_name() == "nazi_zombie_sumpf" )
	{
		return level.enemy_dog_spawns;
	}
	return undefined;
}

// Where a stalled variant goes back into play. One that is past a window (hunting: stock cleared
// ignoreall) goes to an active Hellhound spawn point, else an open zone's rise spot: a window spawner is
// outside the barriers, and a hunting zombie cannot path back in from there. The Hellhound spawn points are
// Der Riese's zone-managed level.enemy_dog_locations, or on Shi No Numa (which has none) its
// level.enemy_dog_spawns, the hound spawners stock adds as each area opens. Nacht der Untoten and Verruckt have
// neither (nor rise spots), so a hunting Elite there goes to the players' start spots (the stock
// "initial_spawn_points" structs), which are inside (#361). One still outside goes to an open zone's window spawner.
bz_variants_spawn_points( ai )
{
	hunting = IsDefined( ai ) && IsDefined( ai.ignoreall ) && !ai.ignoreall;
	points = [];
	if ( hunting )
	{
		if ( !bz_variants_pack_leader_map( bz_variants_map_name() ) )
		{
			points = bz_variants_add_points( points, bz_variants_start_spots() );
		}
		else
		{
			points = bz_variants_add_points( points, bz_variants_hound_points() );
		}
		points = bz_variants_add_points( points, level.zombie_rise_spawners );
		if ( points.size > 0 )
		{
			return points;
		}
	}
	return bz_variants_add_points( points, level.enemy_spawns );
}

// The stock player start structs (common_scripts\utility getstructarray( "initial_spawn_points", "targetname" ),
// read straight from level.struct_class_names so this adds no cross-file reference).
bz_variants_start_spots()
{
	if ( !IsDefined( level.struct_class_names ) || !IsDefined( level.struct_class_names["targetname"] ) )
	{
		return undefined;
	}
	return level.struct_class_names["targetname"]["initial_spawn_points"];
}

bz_variants_add_points( points, list )
{
	if ( !IsDefined( list ) )
	{
		return points;
	}
	for ( i = 0; i < list.size; i++ )
	{
		if ( IsDefined( list[i] ) && IsDefined( list[i].origin ) )
		{
			points[points.size] = list[i];
		}
	}
	return points;
}

// Stock Last Stand keeps a player alive and playing. Zombification removes
// the revive trigger but does not make the player a survivor again.
bz_variants_player_standing( p )
{
	if ( !IsDefined( p ) || !IsAlive( p ) || !IsDefined( p.origin ) || IsDefined( p.revivetrigger ) )
	{
		return false;
	}
	return ( !IsDefined( p.sessionstate ) || p.sessionstate == "playing" ) &&
		( !IsDefined( p.is_zombie ) || !p.is_zombie );
}

// Progress means moving 64 units from where it last made progress, fighting within 128 units of a
// player, or tearing a board in the last 5 s. After rec.v.stall_ms without any, it is moved to the
// spawn point (bz_variants_spawn_points) nearest the closest player. Returns true when it moved it.
bz_variants_stall_tick( rec, now, players, spawn_points )
{
	ai = rec.ai;
	if ( !IsDefined( ai ) || !IsAlive( ai ) )
	{
		return false;
	}

	progress = Distance( ai.origin, rec.anchor ) >= 64;
	if ( IsDefined( ai.lastchunk_destroy_time ) && now - ai.lastchunk_destroy_time < 5000 )
	{
		progress = true;
	}
	target = undefined;
	best = 0;
	for ( i = 0; i < players.size; i++ )
	{
		if ( !bz_variants_player_standing( players[i] ) )
		{
			continue;
		}
		d = Distance( ai.origin, players[i].origin );
		if ( d <= 128 )
		{
			progress = true;
		}
		if ( !IsDefined( target ) || d < best )
		{
			target = players[i];
			best = d;
		}
	}
	ai.bz_variant_ticks = now;
	if ( progress || !IsDefined( target ) )
	{
		rec.anchor = ai.origin;
		rec.progress_ms = now;
		ai.bz_variant_progress_ms = now;
		return false;
	}
	if ( now - rec.progress_ms < rec.v.stall_ms )
	{
		return false;
	}

	spot = undefined;
	best = 0;
	for ( i = 0; i < spawn_points.size; i++ )
	{
		d = Distance( spawn_points[i].origin, target.origin );
		if ( !IsDefined( spot ) || d < best )
		{
			spot = spawn_points[i];
			best = d;
		}
	}
	stalled_ms = now - rec.progress_ms;
	rec.progress_ms = now;
	ai.bz_variant_progress_ms = now;
	if ( !IsDefined( spot ) )
	{
		return false;
	}

	from = ai.origin;
	ai ForceTeleport( spot.origin, ai.angles );
	rec.anchor = spot.origin;

	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "unstuck" );
	fields[2] = bz_variants_kv( "round", rec.round );
	fields[3] = bz_variants_kv( "from", bz_variants_vec( from ) );
	fields[4] = bz_variants_kv( "to", bz_variants_vec( spot.origin ) );
	fields[5] = bz_variants_kv( "stall_ms", stalled_ms );
	bz_variants_emit( fields );
	return true;
}

// ---------------------------------------------------------------------------
// Readability: Hellhound tag FX, spawn lightning, HUD callout and health bar (#269)
// ---------------------------------------------------------------------------

// The stock Hellhound effect a map's _zombiemode_dogs loaded under this name, or undefined (Nacht der
// Untoten and Verruckt load none). Reading level._effect loads nothing, so these add 0 FX.
bz_variants_stock_fx( name )
{
	if ( !IsDefined( level._effect ) )
	{
		return undefined;
	}
	return level._effect[name];
}

// Stock dog_spawn_fx(): the lightning build-up where it arrives, then the bolt and a short quake. The
// sound aliases are the stock Hellhound ones, so a map without the lightning effect plays none of it.
bz_variants_spawn_lightning( rec, origin )
{
	fx = bz_variants_stock_fx( "lightning_dog_spawn" );
	if ( !IsDefined( fx ) || !IsDefined( origin ) )
	{
		return false;
	}
	PlayFx( fx, origin );
	playsoundatposition( "pre_spawn", origin );
	wait( 1.5 );
	playsoundatposition( "bolt", origin );
	Earthquake( 0.5, 0.75, origin, 1000 );
	playsoundatposition( "spawn", origin );
	return true;
}

// A tag_origin model linked to the actor's tag, as stock dog_fx_eye_glow() / dog_fx_trail() make them.
bz_variants_fx_anchor( ai, tag )
{
	ent = Spawn( "script_model", ai GetTagOrigin( tag ) );
	ent.angles = ai GetTagAngles( tag );
	ent SetModel( "tag_origin" );
	ent LinkTo( ai, tag );
	return ent;
}

// The stock Hellhound eye glow on the left eye and the stock fire trail on tag_origin, with the fire
// trail's stock loop sound. The anchors go out a frame before the effects start on them, as the stock
// hounds' do (zombie_dog_spawn_init(), then dog_run_think()), so clients have the entities when the
// effects arrive. Emits event=fx with what it attached.
bz_variants_fx_think( rec )
{
	ai = rec.ai;
	eye_fx = bz_variants_stock_fx( "dog_eye_glow" );
	trail_fx = bz_variants_stock_fx( "dog_trail_fire" );
	if ( !IsDefined( ai ) || !IsAlive( ai ) || ( !IsDefined( eye_fx ) && !IsDefined( trail_fx ) ) )
	{
		bz_variants_emit_fx( rec, false, false );
		return false;
	}
	eye = undefined;
	trail = undefined;
	if ( IsDefined( eye_fx ) )
	{
		eye = bz_variants_fx_anchor( ai, "J_Eyeball_LE" );
		rec.fx_ents[rec.fx_ents.size] = eye;
	}
	if ( IsDefined( trail_fx ) )
	{
		trail = bz_variants_fx_anchor( ai, "tag_origin" );
		rec.fx_ents[rec.fx_ents.size] = trail;
	}

	wait( 0.1 );
	if ( rec.released || !IsDefined( rec.ai ) || !IsAlive( rec.ai ) )
	{
		bz_variants_fx_clear( rec );
		return false;
	}
	if ( IsDefined( eye ) )
	{
		PlayFxOnTag( eye_fx, eye, "tag_origin" );
	}
	if ( IsDefined( trail ) )
	{
		PlayFxOnTag( trail_fx, trail, "tag_origin" );
		trail PlayLoopSound( "dog_trail_fire" );
	}
	bz_variants_emit_fx( rec, IsDefined( eye ), IsDefined( trail ) );
	return true;
}

bz_variants_emit_fx( rec, eye, trail )
{
	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "fx" );
	fields[2] = bz_variants_kv( "round", rec.round );
	fields[3] = bz_variants_kv( "eye", Int( eye ) );
	fields[4] = bz_variants_kv( "trail", Int( trail ) );
	fields[5] = bz_variants_kv( "lightning", Int( IsDefined( bz_variants_stock_fx( "lightning_dog_spawn" ) ) ) );
	bz_variants_emit( fields );
}

// Deleting the anchors ends their effects and the loop sound, as stock dog_death() does.
bz_variants_fx_clear( rec )
{
	if ( !IsDefined( rec.fx_ents ) )
	{
		return;
	}
	for ( i = 0; i < rec.fx_ents.size; i++ )
	{
		if ( IsDefined( rec.fx_ents[i] ) )
		{
			rec.fx_ents[i] StopLoopSound();
			rec.fx_ents[i] Delete();
		}
	}
	rec.fx_ents = [];
}

// The North Star top-right lane (ADR-0007), below the Companion SQUAD line at lane y 100 (+18 in
// Zombie Gauntlet, under its badge): the callout at lane y 132 and a 120 x 6 bar at lane y 150. The
// Power-up timers sit at the bottom centre and the Bonus Points / Max Ammo text at the top centre, so
// none of them share space. Three level HUD elements, one set at a time: the first live variant owns it.
bz_variants_hud_y( base_y )
{
	if ( IsDefined( level.bz_variants_api ) && IsDefined( level.bz_variants_api.hud_lane_y ) )
	{
		return [[ level.bz_variants_api.hud_lane_y ]]( base_y );
	}
	return base_y;
}

bz_variants_hud_bar_w()
{
	return 120;
}

// Fill width for health of full: rounded down, at least 1 while it lives, 0 when dead.
bz_variants_hud_fill_width( health, full, bar_w )
{
	if ( !IsDefined( health ) || !IsDefined( full ) || full <= 0 || health <= 0 )
	{
		return 0;
	}
	if ( health >= full )
	{
		return bar_w;
	}
	w = Int( bar_w * 1.0 * health / full );
	if ( w < 1 )
	{
		return 1;
	}
	return w;
}

// "" while the HUD should stay, else why it clears.
bz_variants_hud_clear_reason( alive, released, round_now, rec_round, dog_round, intermission )
{
	if ( released || !alive )
	{
		return "death";
	}
	if ( intermission )
	{
		return "end_game";
	}
	if ( !dog_round || !IsDefined( round_now ) || Int( round_now ) != rec_round )
	{
		return "round_end";
	}
	return "";
}

bz_variants_hud_elem( y, sort )
{
	hud = NewHudElem();
	hud.alignX = "right";
	hud.alignY = "top";
	hud.horzAlign = "right";
	hud.vertAlign = "top";
	hud.x = -12;
	hud.y = y;
	hud.foreground = true;
	hud.sort = sort;
	hud.hidewheninmenu = true;
	return hud;
}

// Shows the callout and a full bar for rec. Returns false when another variant already owns the HUD.
bz_variants_hud_show( rec )
{
	if ( IsDefined( level.bz_variants_hud ) )
	{
		return false;
	}
	bar_w = bz_variants_hud_bar_w();
	hud = SpawnStruct();
	hud.rec = rec;

	hud.label = bz_variants_hud_elem( bz_variants_hud_y( 132 ), 6 );
	hud.label.fontScale = 1.35;
	hud.label.color = ( 1.0, 0.55, 0.2 );
	hud.label.alpha = 1;
	hud.label SetText( rec.v.callout );

	hud.track = bz_variants_hud_elem( bz_variants_hud_y( 150 ), 5 );
	hud.track.color = ( 0.08, 0.06, 0.05 );
	hud.track.alpha = 0.75;
	hud.track SetShader( "white", bar_w, 6 );

	hud.fill = bz_variants_hud_elem( bz_variants_hud_y( 150 ), 6 );
	hud.fill.alignX = "left";
	hud.fill.x = -12 - bar_w;
	hud.fill.color = ( 0.85, 0.22, 0.06 );
	hud.fill.alpha = 0.95;
	hud.fill SetShader( "white", bar_w, 6 );

	hud.w = bar_w;
	hud.quarter = 4;
	level.bz_variants_hud = hud;

	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "hud" );
	fields[2] = bz_variants_kv( "state", "show" );
	fields[3] = bz_variants_kv( "round", rec.round );
	fields[4] = bz_variants_kv( "y", hud.label.y );
	bz_variants_emit( fields );
	return true;
}

// Every 0.1 s: clear when bz_variants_hud_clear_reason() says so, else follow its health.
bz_variants_hud_think( rec )
{
	for ( ;; )
	{
		if ( !IsDefined( level.bz_variants_hud ) || level.bz_variants_hud.rec != rec )
		{
			return;
		}
		alive = IsDefined( rec.ai ) && IsAlive( rec.ai );
		intermission = IsDefined( level.intermission ) && level.intermission;
		reason = bz_variants_hud_clear_reason( alive, rec.released, level.round_number, rec.round, bz_variants_dog_round_active(), intermission );
		if ( reason != "" )
		{
			bz_variants_hud_clear( rec, reason );
			return;
		}
		bz_variants_hud_update( rec, rec.ai.health );
		wait( 0.1 );
	}
}

// Resizes the fill to health and logs event=bar each time it falls into a lower quarter of the bar.
bz_variants_hud_update( rec, health )
{
	hud = level.bz_variants_hud;
	if ( !IsDefined( hud ) || hud.rec != rec )
	{
		return;
	}
	bar_w = bz_variants_hud_bar_w();
	w = bz_variants_hud_fill_width( health, rec.health, bar_w );
	if ( w != hud.w )
	{
		hud.w = w;
		if ( w > 0 )
		{
			hud.fill SetShader( "white", w, 6 );
			hud.fill.alpha = 0.95;
		}
		else
		{
			hud.fill.alpha = 0;
		}
	}
	quarter = Int( ( w * 4 + bar_w - 1 ) / bar_w );
	if ( quarter < hud.quarter )
	{
		hud.quarter = quarter;
		fields = [];
		fields[0] = bz_variants_kv( "id", rec.v.id );
		fields[1] = bz_variants_kv( "event", "bar" );
		fields[2] = bz_variants_kv( "health", Int( health ) );
		fields[3] = bz_variants_kv( "width", w );
		fields[4] = bz_variants_kv( "of", bar_w );
		bz_variants_emit( fields );
	}
}

bz_variants_hud_clear( rec, reason )
{
	if ( bz_variants_is_elite( rec.v ) )
	{
		return bz_variants_elite_hud_clear( rec, reason );
	}
	hud = level.bz_variants_hud;
	if ( !IsDefined( hud ) || hud.rec != rec )
	{
		return false;
	}
	level.bz_variants_hud = undefined;
	hud.label Destroy();
	hud.track Destroy();
	hud.fill Destroy();

	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "hud" );
	fields[2] = bz_variants_kv( "state", "clear" );
	fields[3] = bz_variants_kv( "round", rec.round );
	fields[4] = bz_variants_kv( "reason", reason );
	bz_variants_emit( fields );
	return true;
}

// ---------------------------------------------------------------------------
// Kill reward: one guaranteed Bonus Points drop (ADR-0013 decision 6, ADR-0014 decision 4)
// ---------------------------------------------------------------------------

// Drops rec.v.reward through maps\_bz_powerups (level.bz_drop_bonus_points_fn), outside the per-round
// cap, at bz_variants_reward_spot( origin ). Returns the drop, or undefined.
bz_variants_drop_reward( rec, origin )
{
	if ( !IsDefined( rec.v.reward ) || !IsDefined( origin ) )
	{
		return undefined;
	}
	drop = undefined;
	spot = rec.spot;
	if ( !IsDefined( spot ) )
	{
		spot = bz_variants_reward_spot( origin );
	}
	if ( IsDefined( level.bz_drop_bonus_points_fn ) )
	{
		drop = [[ level.bz_drop_bonus_points_fn ]]( spot.origin );
	}
	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "reward" );
	fields[2] = bz_variants_kv( "round", rec.round );
	fields[3] = bz_variants_kv( "powerup", rec.v.reward );
	fields[4] = bz_variants_kv( "dropped", Int( IsDefined( drop ) ) );
	fields[5] = bz_variants_kv( "moved", Int( spot.moved ) );
	fields[6] = bz_variants_kv( "origin", bz_variants_vec( spot.origin ) );
	fields[7] = bz_variants_kv( "death", bz_variants_vec( origin ) );
	bz_variants_emit( fields );
	return drop;
}

// Where the guaranteed drop lands. The forced drop skips the stock playable-area test (so it is never
// lost), so this module applies it: inside a playable_area trigger, the death spot itself; outside one
// (killed past a window), the nearest point inside one among the open zones' Hellhound and rise spots
// and the standing players, all of which stand on the map's floor. A map without playable_area triggers
// takes the death spot. Returns a struct: origin, moved.
bz_variants_reward_spot( origin )
{
	spot = SpawnStruct();
	spot.origin = origin;
	spot.moved = false;
	areas = GetEntArray( "playable_area", "targetname" );
	if ( areas.size == 0 || bz_variants_in_playable_area( origin, areas ) )
	{
		return spot;
	}
	candidates = [];
	candidates = bz_variants_add_points( candidates, bz_variants_hound_points() );
	candidates = bz_variants_add_points( candidates, level.zombie_rise_spawners );
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		if ( bz_variants_player_standing( players[i] ) )
		{
			candidates[candidates.size] = players[i];
		}
	}
	best = 0;
	for ( i = 0; i < candidates.size; i++ )
	{
		d = Distance( candidates[i].origin, origin );
		if ( ( !spot.moved || d < best ) && bz_variants_in_playable_area( candidates[i].origin, areas ) )
		{
			spot.origin = candidates[i].origin;
			spot.moved = true;
			best = d;
		}
	}
	return spot;
}

// The stock powerup_drop() test: a script_model where the drop would float (40 up) touches a
// playable_area trigger.
bz_variants_in_playable_area( origin, areas )
{
	probe = Spawn( "script_model", origin + ( 0, 0, 40 ) );
	inside = false;
	for ( i = 0; i < areas.size; i++ )
	{
		if ( probe IsTouching( areas[i] ) )
		{
			inside = true;
			break;
		}
	}
	probe Delete();
	return inside;
}

// ---------------------------------------------------------------------------
// Elites: ordinary-round Zombie Variants (Base Zombies ADR-0015, #106, tracer #360)
// ---------------------------------------------------------------------------

// All five maps use the stock "zombie" animname for eligible actors.
bz_variants_elite_map( map_name )
{
	if ( !IsDefined( map_name ) )
	{
		return false;
	}
	return map_name == "nazi_zombie_prototype" || map_name == "nazi_zombie_asylum" || map_name == "nazi_zombie_sumpf" ||
		map_name == "nazi_zombie_factory" || map_name == "kinodertoten";
}

// Why a round has no Elites ("" when it may have them). Enhanced Mode, Zombie Gauntlet and Gauntlet Roguelite share
// one rule, keyed on the round number: there is no Stage rule (#106, operator decision 2). A Hellhound Round
// belongs to the Pack Leader.
bz_variants_elite_skip_reason( enabled, round_num, map_name, dog_round )
{
	if ( !IsDefined( enabled ) || !enabled )
	{
		return "classic";
	}
	if ( !bz_variants_elite_map( map_name ) )
	{
		return "map";
	}
	if ( !IsDefined( round_num ) || Int( round_num ) < bz_variants_elite_min_round() )
	{
		return "round";
	}
	if ( IsDefined( dog_round ) && dog_round )
	{
		return "dog_round";
	}
	return "";
}

bz_variants_marked()
{
	return IsDefined( level.bz_elite_directive ) && level.bz_elite_directive == "marked";
}

bz_variants_elite_bounty()
{
	if ( bz_variants_marked() )
	{
		return 400;
	}
	return 200;
}

bz_variants_elite_min_round()
{
	if ( bz_variants_marked() )
	{
		return 8;
	}
	return 12;
}

// Elites in an ordinary round (#106): min( cap, 1 + floor( ( round - 12 ) / 6 ) ) from round 12, where the
// cap is 3 for 1-2 players and 4 for 3-4. None in a Hellhound Round or outside Base Zombies.
bz_variants_elite_count( round_num, players, dog_round, enabled )
{
	if ( !IsDefined( enabled ) || !enabled || ( IsDefined( dog_round ) && dog_round ) || !IsDefined( round_num ) )
	{
		return 0;
	}
	r = Int( round_num );
	if ( r < bz_variants_elite_min_round() )
	{
		return 0;
	}
	// Marked adds one to the ordinary schedule. Its early Elite does not move the 12/18/24 breakpoints.
	n = 0;
	if ( r >= 12 )
	{
		n = 1 + Int( ( r - 12 ) / 6 );
	}
	if ( bz_variants_marked() )
	{
		n++;
	}
	cap = 3;
	if ( IsDefined( players ) && Int( players ) >= 3 )
	{
		cap = 4;
	}
	if ( n > cap )
	{
		return cap;
	}
	return n;
}

// n Elite ids, different kinds while the shipped kinds last (only a kind past the last repeats one), in an
// order drawn from seed. Pure: the same seed gives the same kinds.
bz_variants_elite_kinds( n, seed )
{
	ids = bz_variants_elite_ids();
	out = [];
	pool = [];
	s = 0;
	if ( IsDefined( seed ) && Int( seed ) > 0 )
	{
		s = Int( seed ) % 65537;
	}
	for ( i = 0; i < n; i++ )
	{
		if ( pool.size == 0 )
		{
			for ( k = 0; k < ids.size; k++ )
			{
				pool[k] = ids[k];
			}
		}
		s = ( s * 75 + 74 ) % 65537;
		pick = s % pool.size;
		out[out.size] = pool[pick];
		rest = [];
		for ( k = 0; k < pool.size; k++ )
		{
			if ( k != pick )
			{
				rest[rest.size] = pool[k];
			}
		}
		pool = rest;
	}
	return out;
}

// The round's kinds, or every one the pinned id when pin names a shipped Elite. Only the test agent's pin_elite
// verb sets level.bz_variants_elite_pin, so a scenario can count on the kind it checks; a release never does.
bz_variants_elite_pin_kinds( kinds, pin )
{
	if ( !IsDefined( pin ) || !bz_variants_is_elite( bz_variants_get( pin ) ) )
	{
		return kinds;
	}
	out = [];
	for ( i = 0; i < kinds.size; i++ )
	{
		out[i] = pin;
	}
	return out;
}

// How many of the round's zombies have spawned when the i-th of n Elites is promoted: ceil( i x total / ( n + 1 ) ),
// at least 1. One Elite comes mid-round; three at about 25%, 50% and 75%.
bz_variants_elite_thresholds( total, n )
{
	out = [];
	for ( i = 1; i <= n; i++ )
	{
		t = Int( ( i * total + n ) / ( n + 1 ) );
		if ( t < 1 )
		{
			t = 1;
		}
		out[out.size] = t;
	}
	return out;
}

// The share (percent) of a hit an Elite takes. The Volatile's resistance: fire and acid (bz_variants_is_fire_acid)
// deal resist_fire_acid_pct. The Brute's armour: a bullet anywhere but the head or neck deals armour_body_pct.
// Explosives, melee, headshots and everything else deal full damage.
bz_variants_elite_damage_mult( v, mod, hit_loc, weapon )
{
	if ( !IsDefined( v ) )
	{
		return 100;
	}
	if ( IsDefined( v.resist_fire_acid_pct ) && v.resist_fire_acid_pct < 100 && bz_variants_is_fire_acid( mod, weapon ) )
	{
		return v.resist_fire_acid_pct;
	}
	if ( !IsDefined( v.armour_body_pct ) || !IsDefined( mod ) )
	{
		return 100;
	}
	m = ToLower( "" + mod );
	if ( m != "mod_pistol_bullet" && m != "mod_rifle_bullet" )
	{
		return 100;
	}
	if ( IsDefined( hit_loc ) )
	{
		loc = ToLower( "" + hit_loc );
		if ( loc == "head" || loc == "helmet" || loc == "neck" )
		{
			return 100;
		}
	}
	return v.armour_body_pct;
}

// Fire or acid: any burn (MOD_BURNED: the Flamethrower, its DoT, the Acid Sprayer stream), or a hit other than a
// melee from a Flamethrower or Acid Sprayer, plain or Pack-a-Punched. Its scripted ticks (the Flame DoT, the Acid
// Sprayer splash and puddles) never reach the actor_damage dispatch; they read the zombie's bz_fire_acid_pct
// (maps\_bz_elem_new) instead.
bz_variants_is_fire_acid( mod, weapon )
{
	m = "";
	if ( IsDefined( mod ) )
	{
		m = ToLower( "" + mod );
	}
	if ( m == "mod_melee" )
	{
		return false;
	}
	if ( m == "mod_burned" )
	{
		return true;
	}
	if ( !IsDefined( weapon ) )
	{
		return false;
	}
	w = ToLower( "" + weapon );
	return bz_variants_starts_with( w, "m2_flamethrower" ) || bz_variants_starts_with( w, "bz_acid_sprayer" );
}

bz_variants_starts_with( str, prefix )
{
	return str.size >= prefix.size && GetSubStr( str, 0, prefix.size ) == prefix;
}

// Applies an armour share to a hit that the engine and stock have already dealt (stock) and that the
// actor_damage dispatch will top up by final - base. Returns a struct: dealt (the unarmoured hit), taken
// (the armoured hit), bonus_delta (added to ctx.bonus_damage so the top-up deals the rest) and refund (health
// given back when the armoured hit is less than what already landed).
bz_variants_elite_armour_plan( pct, base, stock, final_dmg )
{
	plan = SpawnStruct();
	// A hit scaled below 1x (Headhunter's 0.7x body shots, Gauntlet ADR-0005) arms on the scaled hit, so a
	// Brute body shot takes 0.5 x 0.7 = 0.35x.
	extra = final_dmg - base;
	plan.dealt = stock + extra;
	if ( plan.dealt < 0 )
	{
		plan.dealt = 0;
	}
	plan.taken = Int( plan.dealt * pct / 100 );
	if ( plan.taken >= stock )
	{
		plan.bonus_delta = base + plan.taken - stock - final_dmg;
		plan.refund = 0;
	}
	else
	{
		plan.bonus_delta = base - final_dmg;
		plan.refund = stock - plan.taken;
	}
	return plan;
}

// Why a dying Volatile does not burst ("" when it bursts): "cryo" when Cryo had chilled it (Cryo defuses it), or
// "no_attacker" for a kill with no player or Companion behind it (bz_variants_elite_killer_kind "none": the stock
// Nuke, the stock stuck-zombie failsafe). The stock Nuke's DoDamage passes no attacker, yet its "death" notify
// names a non-player one, so a defined attacker is not enough (live, #363: a Nuke kill burst).
bz_variants_elite_burst_skips( frozen, attacker )
{
	if ( IsDefined( frozen ) && frozen )
	{
		return "cryo";
	}
	if ( bz_variants_elite_killer_kind( attacker ) == "none" )
	{
		return "no_attacker";
	}
	return "";
}

// Cryo-chilled: frozen now, or chilled in the last 250 ms. maps\_bz_elem_new stamps bz_cryo_chill_ms when a Cryo
// blast hits it and when its freeze ends, since a Shatter hit thaws it in the same frame as the blow that kills it.
bz_variants_elite_chilled( ai, now )
{
	if ( !IsDefined( ai ) )
	{
		return false;
	}
	if ( IsDefined( ai.bz_is_frozen ) && ai.bz_is_frozen && IsDefined( ai.bz_cryo_frozen_until ) && now < Int( ai.bz_cryo_frozen_until ) )
	{
		return true;
	}
	return IsDefined( ai.bz_cryo_chill_ms ) && now - Int( ai.bz_cryo_chill_ms ) <= 250;
}

// Who killed it: "player", "companion" (a Companion actor itself, or a Companion's blow, which credits its owner:
// bz_variants_companion_kill) or "none" (no attacker: the stock Nuke and stuck-zombie failsafe). ai is the dying
// zombie, when known.
bz_variants_elite_killer_kind( attacker, ai )
{
	if ( !IsDefined( attacker ) )
	{
		return "none";
	}
	if ( IsPlayer( attacker ) )
	{
		if ( bz_variants_companion_kill( ai, attacker ) )
		{
			return "companion";
		}
		return "player";
	}
	if ( IsDefined( attacker.bz_companion_id ) )
	{
		return "companion";
	}
	return "none";
}

// A kill a Companion made for its owner (#397): its MagicBullet and impact DoDamage name the owner, so the attacker
// is a player. _bz_companions holds bz_companion_blow on the owner while the blow is dealt (a death it reports at
// once) and stamps the zombie it killed with bz_companion_kill_ms (a death reported later in that frame).
bz_variants_companion_kill( ai, attacker )
{
	if ( !IsDefined( attacker ) || !IsPlayer( attacker ) )
	{
		return false;
	}
	if ( IsDefined( attacker.bz_companion_blow ) && attacker.bz_companion_blow )
	{
		return true;
	}
	return IsDefined( ai ) && IsDefined( ai.bz_companion_kill_ms ) && ai.bz_companion_kill_ms == GetTime();
}

// The kill reward: a bounty for a player killer; one Power-up for a player or Companion kill while the round's
// drops are under the stock cap ("capped" at it); nothing for a kill with no attacker. Returns a struct:
// bounty (bool) and drop ("drop", "capped" or "none").
bz_variants_elite_reward_plan( drops, cap, killer_kind )
{
	plan = SpawnStruct();
	plan.bounty = IsDefined( killer_kind ) && killer_kind == "player";
	plan.drop = "none";
	if ( IsDefined( killer_kind ) && ( killer_kind == "player" || killer_kind == "companion" ) )
	{
		plan.drop = "drop";
		if ( IsDefined( cap ) && IsDefined( drops ) && Int( drops ) >= Int( cap ) )
		{
			plan.drop = "capped";
		}
	}
	return plan;
}

// A zombie the director may promote: a live stock "zombie" (not a Hellhound or a Zombie Variant) that stock
// zombie_spawn_init() has finished (it picked a move speed), with its legs and its full health.
bz_variants_elite_candidate( ai )
{
	if ( !IsDefined( ai ) || !IsAlive( ai ) || IsDefined( ai.bz_variant_id ) )
	{
		return false;
	}
	if ( !IsDefined( ai.animname ) || ai.animname != "zombie" || !IsDefined( ai.zombie_move_speed ) )
	{
		return false;
	}
	if ( IsDefined( ai.has_legs ) && !ai.has_legs )
	{
		return false;
	}
	if ( IsDefined( ai.maxhealth ) && IsDefined( ai.health ) && ai.health < ai.maxhealth )
	{
		return false;
	}
	return true;
}

// The first candidate the director has not seen before this round's threshold, or (any_ok, once the round has
// spawned all its zombies) the first candidate at all.
bz_variants_elite_pick( ai, round_num, any_ok )
{
	fallback = undefined;
	for ( i = 0; i < ai.size; i++ )
	{
		if ( !bz_variants_elite_candidate( ai[i] ) )
		{
			continue;
		}
		if ( !IsDefined( ai[i].bz_elite_seen_round ) || ai[i].bz_elite_seen_round != round_num )
		{
			return ai[i];
		}
		if ( !IsDefined( fallback ) )
		{
			fallback = ai[i];
		}
	}
	if ( any_ok )
	{
		return fallback;
	}
	return undefined;
}

// Live stock zombies (Hellhounds and Zombie Variants left out).
bz_variants_stock_zombie_count( ai )
{
	count = 0;
	for ( i = 0; i < ai.size; i++ )
	{
		if ( IsDefined( ai[i] ) && IsAlive( ai[i] ) && !IsDefined( ai[i].bz_variant_id ) &&
			( !IsDefined( ai[i].animname ) || ai[i].animname != "zombie_dog" ) )
		{
			count++;
		}
	}
	return count;
}

// round_start hook (maps\_bz_hooks bz_on_round_start, threaded just before stock round_wait()). Stock
// round_think() threads round_spawning() first, which sets level.zombie_total to the round's count before
// its first wait, so the total is readable here, in the same frame. Its first zombie is already up, but
// stock lowers level.zombie_total only after spawn_failed() has waited a frame, so level.zombie_total is
// still the whole count (measured live on Der Riese, #360: 36 at solo round 12, with 1 zombie up).
bz_variants_on_round_start( round_num )
{
	reason = bz_variants_elite_skip_reason( bz_variants_enabled(), round_num, bz_variants_map_name(), bz_variants_dog_round_active() );
	if ( reason == "" && bz_variants_closed() )
	{
		reason = "closed";
	}
	if ( reason != "" )
	{
		// Only a round that would otherwise have Elites logs why it has none.
		if ( reason == "dog_round" || reason == "closed" )
		{
			fields = [];
			fields[0] = bz_variants_kv( "id", "elite" );
			fields[1] = bz_variants_kv( "event", "skip" );
			fields[2] = bz_variants_kv( "round", Int( round_num ) );
			fields[3] = bz_variants_kv( "reason", reason );
			bz_variants_emit( fields );
		}
		return false;
	}
	n = bz_variants_elite_count( round_num, GetPlayers().size, false, true );
	if ( n <= 0 )
	{
		return false;
	}
	level thread bz_variants_elite_round( Int( round_num ), n );
	return true;
}

// "gauntlet" in Zombie Gauntlet and Gauntlet Roguelite, else "enhanced" (telemetry only: the rule is the same).
bz_variants_mode_label()
{
	if ( bz_variants_gauntlet() )
	{
		return "gauntlet";
	}
	return "enhanced";
}

// Plans the round's Elites and promotes each at its threshold. Ends with the round.
bz_variants_elite_round( round_num, n )
{
	level endon( "end_game" );
	level endon( "intermission" );

	zombie_total = 0;
	if ( IsDefined( level.kino_adapter ) )
	{
		// Kino reserves one zombie during Prep and can decrement the real
		// quota before this listener runs. Read UGX's initial count once.
		level endon( "round_over" );
		while ( !IsDefined( level.kino_wave_round ) || level.kino_wave_round != round_num )
		{
			wait( 0.05 );
		}
		zombie_total = level.kino_wave_total;
	}
	else if ( IsDefined( level.zombie_total ) )
	{
		zombie_total = level.zombie_total;
	}
	alive = bz_variants_stock_zombie_count( GetAiSpeciesArray( "axis", "all" ) );
	total = zombie_total;
	kinds = bz_variants_elite_pin_kinds( bz_variants_elite_kinds( n, RandomInt( 65537 ) ), level.bz_variants_elite_pin );
	thresholds = bz_variants_elite_thresholds( total, n );

	kinds_csv = "";
	thresholds_csv = "";
	for ( i = 0; i < kinds.size; i++ )
	{
		if ( i > 0 )
		{
			kinds_csv = kinds_csv + ",";
			thresholds_csv = thresholds_csv + ",";
		}
		kinds_csv = kinds_csv + kinds[i];
		thresholds_csv = thresholds_csv + thresholds[i];
	}
	fields = [];
	fields[0] = bz_variants_kv( "id", "elite" );
	fields[1] = bz_variants_kv( "event", "plan" );
	fields[2] = bz_variants_kv( "round", round_num );
	fields[3] = bz_variants_kv( "count", n );
	fields[4] = bz_variants_kv( "kinds", kinds_csv );
	fields[5] = bz_variants_kv( "thresholds", thresholds_csv );
	fields[6] = bz_variants_kv( "total", total );
	fields[7] = bz_variants_kv( "zombie_total", zombie_total );
	fields[8] = bz_variants_kv( "alive", alive );
	fields[9] = bz_variants_kv( "players", GetPlayers().size );
	fields[10] = bz_variants_kv( "mode", bz_variants_mode_label() );
	bz_variants_emit( fields );

	next_i = 0;
	while ( next_i < kinds.size )
	{
		if ( bz_variants_closed() || !IsDefined( level.round_number ) || Int( level.round_number ) != round_num )
		{
			fields = [];
			fields[0] = bz_variants_kv( "id", kinds[next_i] );
			fields[1] = bz_variants_kv( "event", "skip" );
			fields[2] = bz_variants_kv( "round", round_num );
			fields[3] = bz_variants_kv( "reason", "no_candidate" );
			bz_variants_emit( fields );
			return;
		}
		left = 0;
		if ( IsDefined( level.zombie_total ) )
		{
			left = level.zombie_total;
		}
		spawned = total - left;
		ai = GetAiSpeciesArray( "axis", "all" );
		if ( spawned < thresholds[next_i] )
		{
			// Everyone up before the threshold is not "the next_i zombie" after it.
			for ( i = 0; i < ai.size; i++ )
			{
				if ( IsDefined( ai[i] ) && IsAlive( ai[i] ) )
				{
					ai[i].bz_elite_seen_round = round_num;
				}
			}
		}
		else
		{
			z = bz_variants_elite_pick( ai, round_num, left <= 0 );
			if ( IsDefined( z ) )
			{
				z.bz_elite_spawned = spawned;
				bz_variants_promote( z, kinds[next_i], round_num );
				next_i++;
				continue;
			}
		}
		wait( 0.25 );
	}
}

// Turns a live stock zombie into the Elite id and starts its watchers. Returns the record.
bz_variants_promote( ai, id, round_num )
{
	v = bz_variants_get( id );
	rec = bz_variants_apply( ai, v, round_num, GetPlayers().size );
	ai thread bz_variants_watch_death( rec );
	// Once all its zombies are up, stock round_spawning() switches the round's last zombie to a sprint every 0.5 s
	// (rounds 4+), and a run-cycle Elite (the Brute) is often that zombie (it holds the round). Stock tests that zombie with
	// "has_legs == true", while every other has_legs test (stock and mod) is a truth test, so 2 keeps the legs and
	// the run cycle. Losing its legs (stock sets false) still makes it a crawler. Live, #360.
	if ( !bz_variants_keeps_stock_move( v ) )
	{
		ai.has_legs = 2;
	}
	// The Volatile: the scripted fire and acid ticks in maps\_bz_elem_new scale by this share (a field, no reference).
	if ( IsDefined( v.resist_fire_acid_pct ) && v.resist_fire_acid_pct < 100 )
	{
		ai.bz_fire_acid_pct = v.resist_fire_acid_pct;
	}
	ai thread bz_variants_think( rec );
	level thread bz_variants_watch_removed( rec );
	ai thread bz_variants_elite_pulse( rec );
	if ( bz_variants_elite_hud_show( rec ) )
	{
		level thread bz_variants_elite_hud_think( rec );
	}
	return rec;
}

// The test agent's force_elite verb: promotes the first fresh stock zombie up now into elite_<kind>, outside
// the round's schedule. Returns it, or undefined when the kind is unknown or no fresh zombie is up.
bz_variants_force_elite( kind )
{
	if ( !IsDefined( kind ) || bz_variants_closed() )
	{
		return undefined;
	}
	v = bz_variants_get( "elite_" + kind );
	if ( !bz_variants_is_elite( v ) )
	{
		return undefined;
	}
	z = bz_variants_elite_pick( GetAiSpeciesArray( "axis", "all" ), -1, true );
	if ( !IsDefined( z ) )
	{
		return undefined;
	}
	z.bz_elite_forced = true;
	round_num = 0;
	if ( IsDefined( level.round_number ) )
	{
		round_num = Int( level.round_number );
	}
	bz_variants_promote( z, v.id, round_num );
	return z;
}

// The kind's one-shot stock effect at its tag every fx_period_ms while it lives; the first plays at once as the
// promotion cue. One-shot PlayFx at the tag origin: no linked model. Emits event=fx once.
bz_variants_elite_pulse( rec )
{
	self endon( "death" );

	fx = undefined;
	if ( IsDefined( level._effect ) )
	{
		fx = level._effect[rec.v.fx_name];
	}
	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "fx" );
	fields[2] = bz_variants_kv( "round", rec.round );
	fields[3] = bz_variants_kv( "fx", rec.v.fx_path );
	fields[4] = bz_variants_kv( "tag", rec.v.fx_tag );
	fields[5] = bz_variants_kv( "period_ms", rec.v.fx_period_ms );
	fields[6] = bz_variants_kv( "loaded", Int( IsDefined( fx ) ) );
	bz_variants_emit( fields );
	if ( !IsDefined( fx ) )
	{
		return;
	}
	period = rec.v.fx_period_ms * 0.001;
	while ( !rec.released )
	{
		PlayFx( fx, self GetTagOrigin( rec.v.fx_tag ) );
		rec.pulses++;
		wait( period );
	}
}

// All live Elites share one line in the North Star top-right lane at lane y 132 (+18 in Zombie Gauntlet), #407:
// every all-client HUD element counts against each client's 31-element cap, so one element serves any number
// of Elites. Up to four Elites are listed (four slots, the most the director plans). A Pack Leader never shares
// a round with an Elite, so never its lane.
bz_variants_elite_hud_y( slot )
{
	return bz_variants_hud_y( 132 );
}

// The line's text for the listed records, in the shipped kinds' order: "BRUTE / CHARGER / VOLATILE", a repeated
// kind as "BRUTE x2". With more than one kind, each name carries its kind's colour code (^5, ^1, ^2: the stock
// colour table's nearest to the kind's colour) and the separators are white. Returns a struct: text (as drawn),
// plain (without codes), kinds (how many kinds), color (the element's colour). "" with none listed.
bz_variants_elite_line( recs )
{
	ids = bz_variants_elite_ids();
	line = SpawnStruct();
	line.text = "";
	line.plain = "";
	line.kinds = 0;
	line.color = ( 1, 1, 1 );
	names = [];
	codes = [];
	for ( k = 0; k < ids.size; k++ )
	{
		n = 0;
		v = undefined;
		for ( i = 0; i < recs.size; i++ )
		{
			if ( IsDefined( recs[i] ) && recs[i].v.id == ids[k] )
			{
				n++;
				v = recs[i].v;
			}
		}
		if ( n == 0 )
		{
			continue;
		}
		name = v.callout;
		if ( n > 1 )
		{
			name = name + " x" + n;
		}
		names[names.size] = name;
		codes[codes.size] = v.hud_code;
		line.color = v.hud_color;
	}
	line.kinds = names.size;
	for ( i = 0; i < names.size; i++ )
	{
		if ( i > 0 )
		{
			line.plain = line.plain + " / ";
			line.text = line.text + "^7 / ";
		}
		line.plain = line.plain + names[i];
		if ( names.size > 1 )
		{
			line.text = line.text + codes[i];
		}
		line.text = line.text + names[i];
	}
	if ( names.size > 1 )
	{
		line.color = ( 1, 1, 1 );
	}
	return line;
}

// Redraws the shared line from the listed Elites: made with the first, destroyed with the last.
bz_variants_elite_line_refresh()
{
	recs = [];
	for ( i = 0; i < 4; i++ )
	{
		if ( IsDefined( level.bz_variants_elite_hud[i] ) )
		{
			recs[recs.size] = level.bz_variants_elite_hud[i];
		}
	}
	line = bz_variants_elite_line( recs );
	if ( line.kinds == 0 )
	{
		if ( IsDefined( level.bz_variants_elite_line_hud ) )
		{
			level.bz_variants_elite_line_hud Destroy();
		}
		level.bz_variants_elite_line_hud = undefined;
		level.bz_variants_elite_line_text = undefined;
		return undefined;
	}
	if ( !IsDefined( level.bz_variants_elite_line_hud ) )
	{
		hud = bz_variants_hud_elem( bz_variants_elite_hud_y( 0 ), 6 );
		hud.fontScale = 1.35;
		hud.alpha = 1;
		level.bz_variants_elite_line_hud = hud;
		level.bz_variants_elite_line_text = undefined;
	}
	hud = level.bz_variants_elite_line_hud;
	hud.color = line.color;
	// Only a changed line is sent (each new string is a config string).
	if ( !IsDefined( level.bz_variants_elite_line_text ) || level.bz_variants_elite_line_text != line.text )
	{
		hud SetText( line.text );
		level.bz_variants_elite_line_text = line.text;
	}
	level.bz_variants_elite_line_plain = line.plain;
	return hud;
}

bz_variants_elite_hud_show( rec )
{
	if ( !IsDefined( level.bz_variants_elite_hud ) )
	{
		level.bz_variants_elite_hud = [];
	}
	slot = -1;
	for ( i = 0; i < 4; i++ )
	{
		if ( !IsDefined( level.bz_variants_elite_hud[i] ) )
		{
			slot = i;
			break;
		}
	}
	if ( slot < 0 )
	{
		return false;
	}
	level.bz_variants_elite_hud[slot] = rec;
	rec.hud_slot = slot;
	rec.hud = bz_variants_elite_line_refresh();

	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "hud" );
	fields[2] = bz_variants_kv( "state", "show" );
	fields[3] = bz_variants_kv( "round", rec.round );
	fields[4] = bz_variants_kv( "y", rec.hud.y );
	fields[5] = bz_variants_kv( "slot", slot );
	fields[6] = bz_variants_kv( "text", rec.v.callout );
	bz_variants_emit( fields );
	return true;
}

// Every 0.25 s: the Elite leaves the line once it is gone or the game ends.
bz_variants_elite_hud_think( rec )
{
	for ( ;; )
	{
		if ( !IsDefined( rec.hud ) )
		{
			return;
		}
		if ( rec.released || !IsDefined( rec.ai ) || !IsAlive( rec.ai ) )
		{
			bz_variants_elite_hud_clear( rec, "death" );
			return;
		}
		if ( IsDefined( level.intermission ) && level.intermission )
		{
			bz_variants_elite_hud_clear( rec, "end_game" );
			return;
		}
		wait( 0.25 );
	}
}

bz_variants_elite_hud_clear( rec, reason )
{
	if ( !IsDefined( rec.hud ) )
	{
		return false;
	}
	rec.hud = undefined;
	if ( IsDefined( level.bz_variants_elite_hud ) && IsDefined( rec.hud_slot ) )
	{
		level.bz_variants_elite_hud[rec.hud_slot] = undefined;
	}
	bz_variants_elite_line_refresh();

	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "hud" );
	fields[2] = bz_variants_kv( "state", "clear" );
	fields[3] = bz_variants_kv( "round", rec.round );
	fields[4] = bz_variants_kv( "reason", reason );
	bz_variants_emit( fields );
	return true;
}

// actor_damage hook (maps\_bz_hooks bz_actor_damage_dispatch), registered after every other module's so it sees
// the hit's final damage. The dispatch runs after the engine and stock have dealt the hit and can only top it
// up, so the armour sets the top-up to the armoured share and gives back any health already taken past it.
// A body shot that kills outright never reaches the dispatch. Logs event=armour for each hit it sees on the Brute,
// and event=resist for each fire or acid hit on the Volatile (its other hits are untouched and unlogged).
bz_variants_on_actor_damage( zombie, ctx )
{
	if ( !IsDefined( zombie ) || !IsDefined( zombie.bz_variant_id ) || !IsAlive( zombie ) )
	{
		return;
	}
	v = bz_variants_get( zombie.bz_variant_id );
	// Neither armour (the Brute) nor fire and acid resistance (the Volatile): the Charger takes every hit as dealt.
	if ( !bz_variants_is_elite( v ) || !IsDefined( v.armour_body_pct ) ||
		( v.armour_body_pct >= 100 && ( !IsDefined( v.resist_fire_acid_pct ) || v.resist_fire_acid_pct >= 100 ) ) )
	{
		return;
	}
	if ( IsDefined( ctx.instant_kill ) && ctx.instant_kill )
	{
		return;
	}
	pct = bz_variants_elite_damage_mult( v, ctx.mod, ctx.hit_loc, ctx.weapon );
	armoured = v.armour_body_pct < 100;
	if ( pct >= 100 && !armoured )
	{
		return;
	}
	base = Int( ctx.base_damage );
	final_dmg = Int( ( ctx.damage * ctx.damage_mult ) + ctx.bonus_damage );
	stock = base;
	if ( IsDefined( zombie.bz_stock_dealt ) && Int( zombie.bz_stock_dealt ) > 0 )
	{
		stock = Int( zombie.bz_stock_dealt );
	}
	plan = bz_variants_elite_armour_plan( pct, base, stock, final_dmg );
	ctx.bonus_damage = ctx.bonus_damage + plan.bonus_delta;
	if ( plan.refund > 0 )
	{
		hp = zombie.health + plan.refund;
		if ( IsDefined( zombie.maxhealth ) && hp > zombie.maxhealth )
		{
			hp = zombie.maxhealth;
		}
		zombie.health = hp;
	}

	loc = "none";
	if ( IsDefined( ctx.hit_loc ) )
	{
		loc = ctx.hit_loc;
	}
	mod = "none";
	if ( IsDefined( ctx.mod ) )
	{
		mod = ctx.mod;
	}
	event = "armour";
	if ( !armoured )
	{
		event = "resist";
	}
	fields = [];
	fields[0] = bz_variants_kv( "id", v.id );
	fields[1] = bz_variants_kv( "event", event );
	fields[2] = bz_variants_kv( "pct", pct );
	fields[3] = bz_variants_kv( "loc", loc );
	fields[4] = bz_variants_kv( "mod", mod );
	fields[5] = bz_variants_kv( "dealt", plan.dealt );
	fields[6] = bz_variants_kv( "taken", plan.taken );
	fields[7] = bz_variants_kv( "refund", plan.refund );
	fields[8] = bz_variants_kv( "health", Int( zombie.health ) );
	if ( !armoured )
	{
		weapon = "none";
		if ( IsDefined( ctx.weapon ) )
		{
			weapon = ctx.weapon;
		}
		fields[9] = bz_variants_kv( "weapon", weapon );
	}
	bz_variants_emit( fields );
}

// An Elite's death: the bounty and the in-cap drop (bz_variants_elite_reward_plan), then event=death and
// event=reward, then a Volatile's burst (or event=burst;state=defused).
bz_variants_elite_on_death( rec, attacker, origin )
{
	// Read in the death frame, before the corpse thaws.
	chilled = bz_variants_elite_chilled( rec.ai, GetTime() );
	killer_kind = bz_variants_elite_killer_kind( attacker, rec.ai );
	if ( IsDefined( level.intermission ) && level.intermission )
	{
		killer_kind = "none";
	}
	drops = 0;
	if ( IsDefined( level.powerup_drop_count ) )
	{
		drops = level.powerup_drop_count;
	}
	cap = undefined;
	if ( IsDefined( level.zombie_vars ) )
	{
		cap = level.zombie_vars["zombie_powerup_drop_max_per_round"];
	}
	plan = bz_variants_elite_reward_plan( drops, cap, killer_kind );
	points = 0;
	if ( plan.bounty )
	{
		points = bz_variants_award_kill( rec.v, attacker );
		if ( IsDefined( level.gauntlet_bounty_elite_fn ) )
		{
			[[ level.gauntlet_bounty_elite_fn ]]( attacker );
		}
	}
	bz_variants_release_round_hold( rec, origin );
	bz_variants_fx_clear( rec );
	bz_variants_hud_clear( rec, "death" );

	killer = "none";
	if ( IsDefined( attacker ) && IsPlayer( attacker ) )
	{
		killer = [[ level.bz_variants_api.player_label ]]( attacker );
	}
	mod = "none";
	if ( IsDefined( rec.ai ) && IsDefined( rec.ai.damagemod ) )
	{
		mod = rec.ai.damagemod;
	}
	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "death" );
	fields[2] = bz_variants_kv( "round", rec.round );
	fields[3] = bz_variants_kv( "killer", killer );
	fields[4] = bz_variants_kv( "killer_kind", killer_kind );
	fields[5] = bz_variants_kv( "points", points );
	fields[6] = bz_variants_kv( "mod", mod );
	fields[7] = bz_variants_kv( "pulses", rec.pulses );
	fields[8] = bz_variants_kv( "origin", bz_variants_vec( origin ) );
	bz_variants_emit( fields );

	drop = plan.drop;
	spot = undefined;
	if ( plan.drop == "drop" )
	{
		res = bz_variants_elite_drop( origin );
		drop = res.name;
		spot = res.spot;
	}
	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "reward" );
	fields[2] = bz_variants_kv( "round", rec.round );
	fields[3] = bz_variants_kv( "points", points );
	fields[4] = bz_variants_kv( "drop", drop );
	fields[5] = bz_variants_kv( "killer_kind", killer_kind );
	fields[6] = bz_variants_kv( "drops", drops );
	fields[7] = bz_variants_kv( "cap", bz_variants_int_or( cap, -1 ) );
	if ( IsDefined( spot ) )
	{
		fields[8] = bz_variants_kv( "moved", Int( spot.moved ) );
		fields[9] = bz_variants_kv( "origin", bz_variants_vec( spot.origin ) );
	}
	bz_variants_emit( fields );

	if ( IsDefined( rec.v.burst_radius ) && rec.v.burst_radius > 0 )
	{
		skip = bz_variants_elite_burst_skips( chilled, attacker );
		if ( skip == "" && IsDefined( level.intermission ) && level.intermission )
		{
			skip = "end_game";
		}
		if ( skip != "" )
		{
			fields = [];
			fields[0] = bz_variants_kv( "id", rec.v.id );
			fields[1] = bz_variants_kv( "event", "burst" );
			fields[2] = bz_variants_kv( "state", "defused" );
			fields[3] = bz_variants_kv( "round", rec.round );
			fields[4] = bz_variants_kv( "reason", skip );
			fields[5] = bz_variants_kv( "origin", bz_variants_vec( origin ) );
			bz_variants_emit( fields );
		}
		else
		{
			// Credited to the player or Companion that killed it.
			level thread bz_variants_elite_burst( rec, attacker, killer_kind, origin, GetTime() );
		}
	}
}

// The Volatile's burst, burst_delay_ms after its death at origin: the pulse effect five times over (no new effect)
// and the stock grenade explosion sound, then within burst_radius every live, standing player takes a flat
// burst_player_dmg and every live zombie burst_zombie_mult x the round's zombie health, dealt by its killer
// (credit) so that killer earns those kills. Emits event=burst;state=burst with after_ms, the game time since its
// death (died_ms). Returns the zombies it hit.
bz_variants_elite_burst( rec, credit, killer_kind, origin, died_ms )
{
	level endon( "end_game" );

	wait( rec.v.burst_delay_ms * 0.001 );
	if ( bz_variants_closed() || ( IsDefined( level.intermission ) && level.intermission ) )
	{
		return 0;
	}
	radius = rec.v.burst_radius;
	center = origin + ( 0, 0, 36 );
	fx = undefined;
	if ( IsDefined( level._effect ) )
	{
		fx = level._effect[rec.v.fx_name];
	}
	if ( IsDefined( fx ) )
	{
		PlayFx( fx, center );
		ring = radius * 0.4;
		PlayFx( fx, center + ( ring, 0, 0 ) );
		PlayFx( fx, center + ( 0 - ring, 0, 0 ) );
		PlayFx( fx, center + ( 0, ring, 0 ) );
		PlayFx( fx, center + ( 0, 0 - ring, 0 ) );
	}
	PlaySoundAtPosition( "grenade_explode_default", center );

	players = GetPlayers();
	hit_players = "";
	player_hits = 0;
	for ( i = 0; i < players.size; i++ )
	{
		p = players[i];
		if ( !bz_variants_player_standing( p ) )
		{
			continue;
		}
		if ( Distance( p.origin, origin ) > radius )
		{
			continue;
		}
		// Flat: bz_variants_on_player_damage undoes the engine's difficulty scaling for this one hit.
		p.bz_variants_burst_dmg = rec.v.burst_player_dmg;
		p DoDamage( rec.v.burst_player_dmg, center );
		p.bz_variants_burst_dmg = undefined;
		if ( player_hits > 0 )
		{
			hit_players = hit_players + ",";
		}
		hit_players = hit_players + [[ level.bz_variants_api.player_label ]]( p );
		player_hits++;
	}

	zombie_dmg = Int( bz_variants_round_zombie_health( rec.round ) * rec.v.burst_zombie_mult );
	ai = GetAiSpeciesArray( "axis", "all" );
	zombie_hits = 0;
	killed = 0;
	// After a Companion kill the burst is that Companion's blow too, and pays its owner nothing (#397).
	blow = killer_kind == "companion" && IsDefined( credit ) && IsPlayer( credit ) && IsDefined( level.bz_companions_blow_begin_fn );
	if ( blow )
	{
		[[ level.bz_companions_blow_begin_fn ]]( credit );
	}
	for ( i = 0; i < ai.size; i++ )
	{
		z = ai[i];
		if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) || ( IsDefined( rec.ai ) && z == rec.ai ) )
		{
			continue;
		}
		if ( Distance( z.origin, origin ) > radius )
		{
			continue;
		}
		// The mod's own scripted damage: the actor_damage dispatch leaves it as dealt (maps\_bz_hooks).
		z.bz_in_damage_dispatch = true;
		z.bz_damage_dispatch_time = GetTime();
		if ( IsDefined( credit ) )
		{
			z DoDamage( zombie_dmg, center, credit );
		}
		else
		{
			z DoDamage( zombie_dmg, center );
		}
		zombie_hits++;
		if ( !IsDefined( z ) || !IsAlive( z ) )
		{
			killed++;
			if ( blow && IsDefined( z ) )
			{
				z.bz_companion_kill_ms = GetTime();
			}
		}
	}
	if ( blow )
	{
		[[ level.bz_companions_blow_end_fn ]]( credit, 0, killed );
	}
	if ( player_hits == 0 )
	{
		hit_players = "none";
	}

	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "burst" );
	fields[2] = bz_variants_kv( "state", "burst" );
	fields[3] = bz_variants_kv( "round", rec.round );
	fields[4] = bz_variants_kv( "radius", radius );
	fields[5] = bz_variants_kv( "delay_ms", rec.v.burst_delay_ms );
	fields[6] = bz_variants_kv( "players", player_hits );
	fields[7] = bz_variants_kv( "player_dmg", rec.v.burst_player_dmg );
	fields[8] = bz_variants_kv( "hit_players", hit_players );
	fields[9] = bz_variants_kv( "zombies", zombie_hits );
	fields[10] = bz_variants_kv( "killed", killed );
	fields[11] = bz_variants_kv( "zombie_dmg", zombie_dmg );
	fields[12] = bz_variants_kv( "killer_kind", killer_kind );
	fields[13] = bz_variants_kv( "origin", bz_variants_vec( origin ) );
	fields[14] = bz_variants_kv( "after_ms", GetTime() - died_ms );
	bz_variants_emit( fields );
	return zombie_hits;
}

bz_variants_int_or( value, fallback )
{
	if ( !IsDefined( value ) )
	{
		return fallback;
	}
	return Int( value );
}

// Bounties and Supply Drop use the shared playable-area rule, outside the random drop cap.
bz_reward_ammo( origin )
{
	if ( !IsDefined( origin ) || !IsDefined( level.bz_powerup_force_drop_fn ) )
	{
		return false;
	}
	spot = bz_variants_reward_spot( origin );
	drop = [[ level.bz_powerup_force_drop_fn ]]( spot.origin, "full_ammo" );
	return IsDefined( drop );
}

// One Power-up drawn at equal weight from the map's live pool (level.zombie_powerup_array), dropped through the
// patched stock powerups module (level.bz_powerup_force_drop_fn) at bz_variants_reward_spot( origin ), and
// counted in the round's stock drop count. Returns a struct: name (the Power-up, or "none") and spot.
bz_variants_elite_drop( origin )
{
	res = SpawnStruct();
	res.name = "none";
	res.spot = undefined;
	if ( !IsDefined( origin ) || !IsDefined( level.bz_powerup_force_drop_fn ) || !IsDefined( level.zombie_powerup_array ) ||
		level.zombie_powerup_array.size == 0 )
	{
		return res;
	}
	name = level.zombie_powerup_array[RandomInt( level.zombie_powerup_array.size )];
	res.spot = bz_variants_reward_spot( origin );
	drop = [[ level.bz_powerup_force_drop_fn ]]( res.spot.origin, name );
	if ( !IsDefined( drop ) )
	{
		return res;
	}
	if ( !IsDefined( level.powerup_drop_count ) )
	{
		level.powerup_drop_count = 0;
	}
	level.powerup_drop_count++;
	res.name = name;
	return res;
}
