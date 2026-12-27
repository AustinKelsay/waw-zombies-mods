// Zombie Gauntlet Directives (Zombie Gauntlet ADR-0005, spec #107): a rule twist the host rolls when a
// Stage loads, announced in the Prep Phase and kept for the whole Stage.
//
// Entry point: gauntlet_directives_stage_init( state, stage_info ), called once from
// maps\_gauntlet_mode::on_stage_init() after stage_info is built and before the Prep Phase.
//
// Zero cross-file references (WaW 1.7 MAX_PRECACHE_ENTRIES, scripts/precache_stack.py): hooks register
// through level.bz_register_hook_fn (published by _bz_hooks), telemetry uses the local emit below, and
// the test knob arrives as level.gauntlet_test_directive (published by the test seam; never in release).
//
// Zero assets: no FX, sounds, xmodels or HUD elements. The Directive rides on the existing Gauntlet
// badge, the existing Prep banner and IPrintLnBold.
//
// Level state set here:
//   level.gauntlet_directives          array of active Directive ids this Stage (empty when none)
//   level.gauntlet_directive_badge     badge suffix (" HEADHUNTER"), "" when none
//   level.gauntlet_directive_prep_text Prep banner tail ("HEADHUNTER"), "" when none
//   level.gauntlet_directive_prep_s    Prep Phase length override
// Run dvar: gauntlet_directive_last (this Stage's ids, saved at Stage Clear; cleared with the Run).
// Operator/test dvar: gauntlet_directives 0 turns the roll off (default on).
//
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach).

// ---------------------------------------------------------------------------
// Pure rules (offline contracts in tests/test_gauntlet_directives.py)
// ---------------------------------------------------------------------------

// Every Directive this build knows.
directive_known_ids()
{
	ids = [];
	ids[ids.size] = "headhunter";
	ids[ids.size] = "blitz";
	ids[ids.size] = "bargain_bin";
	ids[ids.size] = "marked";
	ids[ids.size] = "blackout";
	return ids;
}

directive_is_known( id )
{
	known = directive_known_ids();
	for ( i = 0; i < known.size; i++ )
	{
		if ( known[i] == id )
		{
			return true;
		}
	}
	return false;
}

// Badge and banner name (at most 11 characters).
directive_display_name( id )
{
	if ( id == "headhunter" )
	{
		return "HEADHUNTER";
	}
	if ( id == "blackout" )
	{
		return "BLACKOUT";
	}
	if ( id == "marked" )
	{
		return "MARKED";
	}
	if ( id == "bargain_bin" )
	{
		return "BARGAIN BIN";
	}
	if ( id == "blitz" )
	{
		return "BLITZ";
	}
	return id;
}

// The announcement's short effect line.
directive_effect_text( id )
{
	if ( id == "headhunter" )
	{
		return "headshots 2x, body shots 0.7x";
	}
	if ( id == "blackout" )
	{
		return "heavy fog, Max Ammo every other round";
	}
	if ( id == "marked" )
	{
		return "more Elites from round 8, 400 points each";
	}
	if ( id == "bargain_bin" )
	{
		return "Box 475, 25% off Stations, 30s Prep";
	}
	if ( id == "blitz" )
	{
		return "faster horde, +25% hit and kill points";
	}
	return "";
}

// Stage 1: none. Stages 2-8 (Cycles 1-2): one. Cycle 3+ (Stage 9+): two.
directive_count( stage, cycle )
{
	if ( !IsDefined( stage ) || Int( stage ) < 2 )
	{
		return 0;
	}
	if ( IsDefined( cycle ) && Int( cycle ) >= 3 )
	{
		return 2;
	}
	return 1;
}

// Only admit Blackout where the fog has been checked in the engine (#429).
directive_pool( map_name, start_round )
{
	pool = [];
	if ( !IsDefined( map_name ) )
	{
		return pool;
	}
	m = ToLower( "" + map_name );
	if ( m != "nazi_zombie_prototype" && m != "nazi_zombie_asylum" && m != "nazi_zombie_sumpf" &&
		m != "nazi_zombie_factory" && m != "kinodertoten" )
	{
		return pool;
	}
	return directive_known_ids();
}

// Pairs that never stack: Blitz with Blackout (fast sprinters in fog are unreadable).
directive_blocked( a, b )
{
	return ( a == "blitz" && b == "blackout" ) || ( a == "blackout" && b == "blitz" );
}

directive_array_contains( arr, value )
{
	if ( !IsDefined( arr ) )
	{
		return false;
	}
	for ( i = 0; i < arr.size; i++ )
	{
		if ( arr[i] == value )
		{
			return true;
		}
	}
	return false;
}

// Deterministic step for a seeded roll (an LCG modulo the prime 65521; stays well inside 32-bit ints, and
// its multiplier shares no factor with a pool size, so seed % size cycles every index).
directive_next_seed( seed )
{
	return ( ( Int( seed ) % 65521 ) * 1103 + 12345 ) % 65521;
}

// Picks count different ids from pool with equal weight. The previous Stage's ids are skipped while at
// least two others remain; a blocked pair never stacks. seed undefined: RandomInt.
directive_roll( pool, previous, count, seed )
{
	picked = [];
	if ( !IsDefined( pool ) || !IsDefined( count ) || count <= 0 )
	{
		return picked;
	}

	fresh = [];
	for ( i = 0; i < pool.size; i++ )
	{
		if ( !directive_array_contains( previous, pool[i] ) )
		{
			fresh[fresh.size] = pool[i];
		}
	}
	candidates = pool;
	if ( fresh.size >= 2 )
	{
		candidates = fresh;
	}

	for ( k = 0; k < count; k++ )
	{
		open = [];
		for ( i = 0; i < candidates.size; i++ )
		{
			c = candidates[i];
			if ( directive_array_contains( picked, c ) )
			{
				continue;
			}
			ok = true;
			for ( j = 0; j < picked.size; j++ )
			{
				if ( directive_blocked( picked[j], c ) )
				{
					ok = false;
					break;
				}
			}
			if ( ok )
			{
				open[open.size] = c;
			}
		}
		if ( open.size == 0 )
		{
			break;
		}
		if ( IsDefined( seed ) )
		{
			seed = directive_next_seed( seed );
			idx = seed % open.size;
		}
		else
		{
			idx = RandomInt( open.size );
		}
		picked[picked.size] = open[idx];
	}
	return picked;
}

// "a,b" -> ["a", "b"] (lower case, blanks dropped).
directive_parse_ids( csv )
{
	ids = [];
	if ( !IsDefined( csv ) || csv == "" )
	{
		return ids;
	}
	toks = StrTok( ToLower( "" + csv ), "," );
	for ( i = 0; i < toks.size; i++ )
	{
		if ( toks[i] != "" && !directive_array_contains( ids, toks[i] ) )
		{
			ids[ids.size] = toks[i];
		}
	}
	return ids;
}

directive_join_ids( ids, sep )
{
	out = "";
	if ( !IsDefined( ids ) )
	{
		return out;
	}
	for ( i = 0; i < ids.size; i++ )
	{
		if ( i > 0 )
		{
			out += sep;
		}
		out += ids[i];
	}
	return out;
}

// Test knob gauntlet_test_directive: undefined when unset, an empty array for "none", else the known ids.
directive_forced_ids( knob )
{
	if ( !IsDefined( knob ) || knob == "" )
	{
		return undefined;
	}
	forced = [];
	if ( ToLower( "" + knob ) == "none" )
	{
		return forced;
	}
	ids = directive_parse_ids( knob );
	for ( i = 0; i < ids.size; i++ )
	{
		if ( directive_is_known( ids[i] ) )
		{
			forced[forced.size] = ids[i];
		}
	}
	return forced;
}

// Wonder Weapons stay 1x under Headhunter (Ray Gun, Wunderwaffe DG-2, Acid Sprayer, Cryo Cannon,
// Multi-Crossbow and their upgrades).
headhunter_is_wonder_weapon( weapon )
{
	if ( !IsDefined( weapon ) )
	{
		return false;
	}
	w = ToLower( "" + weapon );
	bases = [];
	bases[0] = "ray_gun";
	bases[1] = "tesla_gun";
	bases[2] = "bz_acid_sprayer";
	bases[3] = "bz_cryo_cannon";
	bases[4] = "bz_multi_crossbow";
	for ( i = 0; i < bases.size; i++ )
	{
		if ( w.size >= bases[i].size && GetSubStr( w, 0, bases[i].size ) == bases[i] )
		{
			return true;
		}
	}
	return false;
}

// Headhunter damage multiplier. Bullet hits (MOD_PISTOL_BULLET, MOD_RIFLE_BULLET) on a stock zombie or
// Elite (animname "zombie") deal 2x to the head, helmet or neck and 0.7x anywhere else. Hit location
// none, every other means of death, Wonder Weapons, Hellhounds and the Pack Leader stay 1x.
headhunter_mult( mod, hit_loc, animname, weapon )
{
	if ( !IsDefined( animname ) || animname != "zombie" )
	{
		return 1.0;
	}
	if ( !IsDefined( mod ) )
	{
		return 1.0;
	}
	m = ToLower( "" + mod );
	if ( m != "mod_pistol_bullet" && m != "mod_rifle_bullet" )
	{
		return 1.0;
	}
	if ( !IsDefined( hit_loc ) )
	{
		return 1.0;
	}
	loc = ToLower( "" + hit_loc );
	if ( loc == "" || loc == "none" )
	{
		return 1.0;
	}
	if ( headhunter_is_wonder_weapon( weapon ) )
	{
		return 1.0;
	}
	if ( loc == "head" || loc == "helmet" || loc == "neck" )
	{
		return 2.0;
	}
	return 0.7;
}

// Badge suffix: " HEADHUNTER", two stacked " BLITZ+MARKED", none "".
badge_suffix( ids )
{
	if ( !IsDefined( ids ) || ids.size == 0 )
	{
		return "";
	}
	return " " + directive_names( ids );
}

directive_names( ids )
{
	out = "";
	for ( i = 0; i < ids.size; i++ )
	{
		if ( i > 0 )
		{
			out += "+";
		}
		out += directive_display_name( ids[i] );
	}
	return out;
}

// "DIRECTIVE: HEADHUNTER - headshots 2x, body shots 0.7x"
directive_announce_text( ids )
{
	if ( !IsDefined( ids ) || ids.size == 0 )
	{
		return "";
	}
	text = "DIRECTIVE: " + directive_names( ids );
	if ( ids.size == 1 && directive_effect_text( ids[0] ) != "" )
	{
		text += " - " + directive_effect_text( ids[0] );
	}
	return text;
}

// ---------------------------------------------------------------------------
// Telemetry (local; same line shape and dvar transport as maps\_gauntlet_log)
// ---------------------------------------------------------------------------

directive_emit( event_type, fields )
{
	payload = "";
	for ( i = 0; i < fields.size; i++ )
	{
		if ( i > 0 )
		{
			payload += ";";
		}
		payload += fields[i];
	}
	line = "GAUNTLET_EVENT|" + event_type + "|" + payload;
	if ( GetDvar( "gauntlet_event" ) == "" )
	{
		SetDvar( "gauntlet_event", "INIT" );
	}
	if ( GetDvar( "gauntlet_event" ) == line )
	{
		SetDvar( "gauntlet_event", "RESET" );
	}
	SetDvar( "gauntlet_event", line );
	println( line );
}

directive_kv( key, value )
{
	return key + "=" + value;
}

directive_csv_or_none( ids )
{
	if ( !IsDefined( ids ) || ids.size == 0 )
	{
		return "none";
	}
	return directive_join_ids( ids, "," );
}

// ---------------------------------------------------------------------------
// Runtime
// ---------------------------------------------------------------------------

directives_enabled()
{
	return GetDvarInt( "gauntlet_enabled" ) == 1 && GetDvar( "gauntlet_directives" ) != "0";
}

directive_active( id )
{
	return IsDefined( level.gauntlet_directives ) && directive_array_contains( level.gauntlet_directives, id );
}

// The one entry point (from maps\_gauntlet_mode::on_stage_init). Classic and Enhanced never reach it.
gauntlet_directives_stage_init( state, stage_info )
{
	level.gauntlet_directives = [];
	level.gauntlet_directive_badge = "";
	level.gauntlet_directive_prep_text = "";
	level.gauntlet_directive_prep_s = undefined;
	level.gauntlet_spawn_delay_mult = undefined;
	level.bz_price_pct = undefined;
	level.bz_elite_directive = undefined;
	level.gauntlet_blackout_last = undefined;
	level.gauntlet_directive_round_announced = false;
	level.gauntlet_directive_hits = 0;
	level.gauntlet_directive_hits_head = 0;
	level.gauntlet_directive_hits_body = 0;
	if ( GetDvarInt( "gauntlet_enabled" ) != 1 || !IsDefined( state ) || !IsDefined( stage_info ) )
	{
		return;
	}

	directive_register_hooks();

	stage = Int( state.stage );
	cycle = Int( state.cycle );
	map_name = "" + stage_info.map_name;
	previous = directive_parse_ids( GetDvar( "gauntlet_directive_last" ) );

	pool = [];
	if ( GetDvarInt( "gauntlet_roguelite" ) == 1 && directives_enabled() )
	{
		pool = directive_pool( map_name, stage_info.start_round );
	}

	forced = undefined;
	if ( GetDvarInt( "gauntlet_roguelite" ) == 1 )
	{
		forced = directive_forced_ids( level.gauntlet_test_directive );
	}
	if ( IsDefined( forced ) )
	{
		ids = forced;
	}
	else
	{
		ids = directive_roll( pool, previous, directive_count( stage, cycle ), undefined );
	}

	level.gauntlet_directives = ids;
	if ( directive_active( "bargain_bin" ) )
	{
		level.bz_price_pct = 75;
		level.gauntlet_directive_prep_s = 30;
		// Repaint already initialized UGX triggers before anyone shops in Prep.
		if ( IsDefined( level.kino_refresh_chests ) && IsDefined( level.zombie_treasure_chest_cost ) )
		{
			[[ level.kino_refresh_chests ]]( level.zombie_treasure_chest_cost );
		}
	}
	if ( directive_active( "marked" ) )
	{
		level.bz_elite_directive = "marked";
	}
	if ( directive_active( "blitz" ) )
	{
		level.gauntlet_spawn_delay_mult = 0.75;
		level thread blitz_watch_spawns();
	}
	level.gauntlet_directive_badge = badge_suffix( ids );
	if ( ids.size > 0 )
	{
		level.gauntlet_directive_prep_text = directive_names( ids );
	}

	fields = [];
	fields[0] = directive_kv( "stage", stage );
	fields[1] = directive_kv( "cycle", cycle );
	fields[2] = directive_kv( "ids", directive_csv_or_none( ids ) );
	fields[3] = directive_kv( "previous", directive_csv_or_none( previous ) );
	fields[4] = directive_kv( "pool", directive_csv_or_none( pool ) );
	fields[5] = directive_kv( "forced", IsDefined( forced ) );
	fields[6] = directive_kv( "map", map_name );
	directive_emit( "DIRECTIVE", fields );

	for ( i = 0; i < ids.size; i++ )
	{
		effect = [];
		effect[0] = directive_kv( "id", ids[i] );
		effect[1] = directive_kv( "event", "apply" );
		effect[2] = directive_kv( "stage", stage );
		effect[3] = directive_kv( "badge", level.gauntlet_directive_badge );
		directive_emit( "DIRECTIVE_EFFECT", effect );
	}

	level thread directive_save_on_stage_clear( directive_join_ids( ids, "," ) );
	if ( ids.size > 0 )
	{
		level thread directive_announce_on_prep();
	}
}

// First call only: the hooks stay registered for the map and read the level state each call.
directive_register_hooks()
{
	if ( IsDefined( level.gauntlet_directive_hooks ) && level.gauntlet_directive_hooks )
	{
		return;
	}
	if ( !IsDefined( level.bz_register_hook_fn ) )
	{
		return;
	}
	level.gauntlet_directive_hooks = true;
	// First, so the Elite armour (registered at start-up, and meant to see every other scaling) arms on it.
	[[ level.bz_register_hook_fn ]]( "actor_damage", ::directive_on_actor_damage, "core", true );
	[[ level.bz_register_hook_fn ]]( "round_start", ::directive_on_round_start, "core" );
	[[ level.bz_register_hook_fn ]]( "player_spawned", ::directive_on_player_spawned, "core" );
	[[ level.bz_register_hook_fn ]]( "points_modify", ::directive_on_points, "core" );
	[[ level.bz_register_hook_fn ]]( "box_cost_modify", ::directive_on_box, "core" );
}

// Next Stage skips this Stage's ids; written at Stage Clear, as gauntlet_roguelite_last is, so a Run
// reset during this map's start-up cannot leave a stale entry.
directive_save_on_stage_clear( csv )
{
	level endon( "end_game" );
	level waittill( "gauntlet_stage_clear" );
	SetDvar( "gauntlet_directive_last", csv );
}

directive_announce_on_prep()
{
	level endon( "end_game" );
	level waittill( "gauntlet_prep_phase_start" );
	if ( directive_active( "blackout" ) )
	{
		// Raise the shared base once, before Lucky and the Elite drop planner read it.
		level.zombie_vars["zombie_powerup_drop_max_per_round"] = 5;
		SetExpFog( 128, 512, 0.03, 0.03, 0.04, 2.0 );
	}
	directive_announce_all( "prep" );
}

directive_announce_all( when )
{
	text = directive_announce_text( level.gauntlet_directives );
	if ( text == "" )
	{
		return;
	}
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		players[i] IPrintLnBold( text );
		players[i].gauntlet_directive_seen = level.gauntlet_directive_badge;
	}
	directive_log_announce( when, players.size );
}

directive_log_announce( when, count )
{
	for ( i = 0; i < level.gauntlet_directives.size; i++ )
	{
		fields = [];
		fields[0] = directive_kv( "id", level.gauntlet_directives[i] );
		fields[1] = directive_kv( "event", "announce" );
		fields[2] = directive_kv( "when", when );
		fields[3] = directive_kv( "players", count );
		fields[4] = directive_kv( "text", directive_announce_text( level.gauntlet_directives ) );
		directive_emit( "DIRECTIVE_EFFECT", fields );
	}
}

// round_start hook: the Stage's first round repeats the announcement once.
directive_on_round_start( round_num )
{
	if ( !IsDefined( level.gauntlet_directives ) || level.gauntlet_directives.size == 0 )
	{
		return;
	}
	if ( directive_active( "blackout" ) && IsDefined( level.gauntlet_stage_info ) )
	{
		blackout_drop( round_num - level.gauntlet_stage_info.start_round + 1 );
	}
	if ( IsDefined( level.gauntlet_directive_round_announced ) && level.gauntlet_directive_round_announced )
	{
		return;
	}
	level.gauntlet_directive_round_announced = true;
	directive_announce_all( "round" );
}

// player_spawned hook: a late-joining guest who missed the announcement gets it once.
directive_on_player_spawned( player )
{
	if ( !IsDefined( player ) || !IsDefined( level.gauntlet_directives ) || level.gauntlet_directives.size == 0 )
	{
		return;
	}
	if ( IsDefined( player.gauntlet_directive_seen ) && player.gauntlet_directive_seen == level.gauntlet_directive_badge )
	{
		return;
	}
	player.gauntlet_directive_seen = level.gauntlet_directive_badge;
	player IPrintLnBold( directive_announce_text( level.gauntlet_directives ) );
	directive_log_announce( "spawn", 1 );
}

// actor_damage hook: Headhunter scales the hit through ctx.damage_mult. The dispatch tops a 2x hit up and gives
// a 0.7x hit's difference back as health (the engine has already dealt it); a Brute's 0.5x body armour arms on
// the scaled hit (0.35x). Insta-Kill bypasses it, and a body shot that kills outright at 1x still kills.
directive_on_actor_damage( zombie, ctx )
{
	if ( !directive_active( "headhunter" ) || !IsDefined( zombie ) || !IsDefined( ctx ) )
	{
		return;
	}
	mult = headhunter_mult( ctx.mod, ctx.hit_loc, zombie.animname, ctx.weapon );
	if ( mult == 1.0 )
	{
		return;
	}
	ctx.damage_mult = ctx.damage_mult * mult;
	level.gauntlet_directive_hits++;
	if ( mult > 1.0 )
	{
		level.gauntlet_directive_hits_head++;
	}
	else
	{
		level.gauntlet_directive_hits_body++;
	}

	// One line per 100 ms: a shotgun volley logs once.
	now = GetTime();
	if ( IsDefined( level.gauntlet_directive_hit_log_ms ) && now - level.gauntlet_directive_hit_log_ms < 100 )
	{
		return;
	}
	level.gauntlet_directive_hit_log_ms = now;
	fields = [];
	fields[0] = directive_kv( "id", "headhunter" );
	fields[1] = directive_kv( "event", "hit" );
	fields[2] = directive_kv( "mult", mult );
	fields[3] = directive_kv( "loc", ctx.hit_loc );
	fields[4] = directive_kv( "mod", ctx.mod );
	fields[5] = directive_kv( "damage", ctx.damage );
	fields[6] = directive_kv( "total_mult", ctx.damage_mult );
	fields[7] = directive_kv( "health", zombie.health );
	directive_emit( "DIRECTIVE_EFFECT", fields );
}

// The Broker hook runs first. Cap the final cost instead of discounting it twice.
directive_on_box( player, ctx )
{
	if ( directive_active( "bargain_bin" ) && ctx.cost > 475 )
	{
		ctx.cost = 475;
	}
}

directive_on_points( player, ctx )
{
	if ( directive_active( "blitz" ) && ( ctx.source == "damage" || ctx.source == "damage_ads" || ctx.source == "death" ) )
	{
		ctx.multiplier = ctx.multiplier * 1.25;
	}
}

// Set the base once per ordinary zombie. Recompose existing slows, and let a later Elite
// promotion replace this base, including Brutes and Volatiles with a normal 1x rate.
blitz_apply( z )
{
	if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.animname ) || z.animname != "zombie" ||
		IsDefined( z.bz_variant_id ) || IsDefined( z.gauntlet_blitz ) )
	{
		return;
	}
	z.gauntlet_blitz = true;
	z.bz_base_moveplaybackrate = 1.15;
	[[ level.bz_recompute_rate_fn ]]( z );
}

blitz_watch_spawns()
{
	level endon( "end_game" );
	level endon( "gauntlet_stage_clear" );
	level endon( "gauntlet_run_wipe" );
	while ( directive_active( "blitz" ) )
	{
		ai = GetAiSpeciesArray( "axis", "all" );
		for ( i = 0; i < ai.size; i++ )
		{
			blitz_apply( ai[i] );
		}
		wait( 0.25 );
	}
}

blackout_drop_round( ordinal )
{
	return ordinal == 2 || ordinal == 4 || ordinal == 6 || ordinal == 8;
}

blackout_drop( ordinal )
{
	if ( !blackout_drop_round( ordinal ) || !IsDefined( level.bz_powerup_force_drop_fn ) ||
		( IsDefined( level.gauntlet_blackout_last ) && level.gauntlet_blackout_last == ordinal ) )
	{
		return;
	}
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		p = players[i];
		if ( !IsAlive( p ) || ( IsDefined( p.sessionstate ) && p.sessionstate != "playing" ) ||
			( IsDefined( p.is_zombie ) && p.is_zombie ) )
		{
			continue;
		}
		drop = [[ level.bz_powerup_force_drop_fn ]]( p.origin, "full_ammo" );
		if ( IsDefined( drop ) )
		{
			level.gauntlet_blackout_last = ordinal;
			fields = [];
			fields[0] = "id=blackout";
			fields[1] = "event=full_ammo";
			fields[2] = directive_kv( "ordinal", ordinal );
			fields[3] = directive_kv( "cap", level.zombie_vars["zombie_powerup_drop_max_per_round"] );
			directive_emit( "DIRECTIVE_EFFECT", fields );
			return;
		}
	}
}
