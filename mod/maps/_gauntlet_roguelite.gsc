// Gauntlet Roguelite (Zombie Gauntlet ADR-0004) for Call of Duty: WaW 1.7.
//
// Zombie Gauntlet with no unified Specialty Perk Station. Each map load the host rolls
// 3 perks from the mod-added catalog pool (maps\_bz_rules::bz_get_roguelite_perk_pool) and
// spawns one Perk Machine for each at a distinct candidate spot in a distinct zone of the map.
// A machine sells Tier 1 on the first press of Use and Perk Tier 2 on the next (Apex Perks: one
// tier), at the Perk Station catalog prices; presses need a release between them and 0.75 s apart. Stock perk machines keep working; owning their perk turns
// the stock machine into a Perk Tier 2 upgrade for that perk in every tiered mode.
//
// Gate: gauntlet_enabled 1 AND gauntlet_roguelite 1. Every Roguelite menu entry sets both; a
// stale gauntlet_roguelite 1 alone never changes Classic, Enhanced or plain Zombie Gauntlet.
// Stock-machine Tier 2 uses the Base Zombies perk feature gate instead.
//
// Power (#392): on Verruckt and Der Riese a Roguelite machine sells only once the map's stock
// power switch is thrown (the same flag the stock machines wait on); before that its prompt reads
// the stock "You must turn on the power first" and Use refuses with status=no_power at no charge.
// Nacht has no power and Shi No Numa has no switch (operator decision 2026-12-11), so their
// machines are always on.
//
// Machines are server script_models, so every co-op client sees the host's roll. Telemetry:
//   GAUNTLET_EVENT|ROGUELITE_PERKS|map=;perks=;spots=;previous=;pool=
//   GAUNTLET_EVENT|ROGUELITE_MACHINE|map=;perk=;spot=;zone=;x=;y=;z=;yaw=;wall=;model=
//   GAUNTLET_EVENT|ROGUELITE_BUY|player=;perk=;category=;status=;cost=;score=;machine=
//
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach). Every per-player wait
// runs in its own child thread. Cross-file calls are kept to a handful (precache table budget).

// ---------------------------------------------------------------------------
// Gate, constants and small local helpers
// ---------------------------------------------------------------------------

roguelite_enabled()
{
	return GetDvarInt( "gauntlet_enabled" ) == 1 && GetDvarInt( "gauntlet_roguelite" ) == 1;
}

// Mirrors bz_perks_enabled without another cross-file script reference.
stock_tiers_enabled()
{
	return GetDvarInt( "gauntlet_enabled" ) == 1 ||
		( GetDvarInt( "bz_enabled" ) == 1 && GetDvarInt( "bz_perks_enabled" ) == 1 );
}

roguelite_ensure_dvars()
{
	if ( GetDvar( "gauntlet_roguelite" ) == "" )
	{
		SetDvar( "gauntlet_roguelite", "0" );
	}
	if ( GetDvar( "gauntlet_roguelite_last" ) == "" )
	{
		SetDvar( "gauntlet_roguelite_last", "" );
	}
}

roguelite_machine_count()
{
	return 3;
}

roguelite_max_apex_per_map()
{
	return 1;
}

// Reskinned stock Speed Cola machine: its front is the model's local -Y axis.
roguelite_model_yaw_offset()
{
	return 90;
}

// Distance from the model origin to its back panel, plus a 1-unit gap to the wall.
roguelite_model_back_depth()
{
	return 14;
}

roguelite_use_range()
{
	return 64;
}

kv( key, value )
{
	return key + "=" + value;
}

join_fields( fields )
{
	if ( !IsDefined( fields ) || fields.size == 0 )
	{
		return "";
	}
	out = "" + fields[0];
	for ( i = 1; i < fields.size; i++ )
	{
		out = out + ";" + fields[i];
	}
	return out;
}

join_csv( arr )
{
	if ( !IsDefined( arr ) || arr.size == 0 )
	{
		return "";
	}
	out = "" + arr[0];
	for ( i = 1; i < arr.size; i++ )
	{
		out = out + "," + arr[i];
	}
	return out;
}

emit( event_type, fields )
{
	maps\_gauntlet_log::emit( event_type, join_fields( fields ) );
}

array_has( arr, value )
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

csv_to_ids( csv )
{
	out = [];
	if ( !IsDefined( csv ) || csv == "" )
	{
		return out;
	}
	parts = StrTok( tolower( csv ), "," );
	for ( i = 0; i < parts.size; i++ )
	{
		if ( parts[i] != "" && !array_has( out, parts[i] ) )
		{
			out[out.size] = parts[i];
		}
	}
	return out;
}

player_label( player )
{
	if ( IsDefined( player.playername ) && player.playername != "" )
	{
		return player.playername;
	}
	return "player_" + player GetEntityNumber();
}

rules_api()
{
	if ( !IsDefined( level.gauntlet_rl_rules ) )
	{
		level.gauntlet_rl_rules = maps\_bz_rules::bz_rules_get_stations_api();
	}
	return level.gauntlet_rl_rules;
}

state_api()
{
	if ( !IsDefined( level.gauntlet_rl_state ) )
	{
		level.gauntlet_rl_state = maps\_bz_state::bz_state_get_stations_api();
	}
	return level.gauntlet_rl_state;
}

roguelite_is_apex( perk_id )
{
	rules = rules_api();
	return [[ rules.bz_is_valid_apex_perk ]]( perk_id );
}

roguelite_display_name( perk_id )
{
	rules = rules_api();
	category = "perk";
	if ( roguelite_is_apex( perk_id ) )
	{
		category = "apex";
	}
	name = [[ rules.bz_get_item_display_name ]]( category, perk_id );
	if ( !IsDefined( name ) )
	{
		return perk_id;
	}
	return name;
}

// ---------------------------------------------------------------------------
// Machine models: the stock Speed Cola machine reskinned per perk. Keep in step with
// VENDING_MACHINE_SPECS in scripts/bz_vending_reskin.py; an offline test ties the two and the
// staged mod.csv together.
// ---------------------------------------------------------------------------

roguelite_model_perk_ids()
{
	ids = [];
	ids[0] = "staminup";
	ids[1] = "mule_kick";
	ids[2] = "ap";
	ids[3] = "lucky";
	ids[4] = "lightweight";
	ids[5] = "double_ammo";
	ids[6] = "lightweight_heavy";
	ids[7] = "second_chance";
	ids[8] = "blast_shield";
	ids[9] = "grenadier";
	ids[10] = "brawler";
	return ids;
}

// A perk added to the catalog without its own reskin uses the generic machine; the
// on-screen prompt still names it.
roguelite_machine_model( perk_id )
{
	if ( array_has( roguelite_model_perk_ids(), perk_id ) )
	{
		return "bz_vending_" + perk_id;
	}
	return "bz_vending_generic";
}

// ---------------------------------------------------------------------------
// Candidate spots: id, zone (one machine per zone), machine origin on the floor, facing yaw
// (into the room). Shipped spots are the final origins the in-engine surveys measured, so a
// machine stands exactly where it was photographed and checked (only its height snaps to the
// floor). Survey spots given through the test seam search for a wall instead.
// ---------------------------------------------------------------------------

make_spot( id, zone, origin, yaw )
{
	spot = SpawnStruct();
	spot.id = id;
	spot.zone = zone;
	spot.origin = origin;
	spot.yaw = yaw;
	spot.fixed = true;
	return spot;
}

make_survey_spot( id, origin, yaw )
{
	spot = make_spot( id, id, origin, yaw );
	spot.fixed = false;
	return spot;
}

roguelite_get_map_spots( map_name )
{
	spots = [];
	m = tolower( map_name );

	// A-Grand's zone names follow the door flags. Lobby, lower hall, dressing room,
	// backstage and alley give both routes to the switch a chance at a machine.
	if ( m == "kinodertoten" )
	{
		spots[spots.size] = make_spot( "k_lobby", "start_zone", ( 370, 0, 4096 ), 180 );
		spots[spots.size] = make_spot( "k_hall", "zone2", ( 1584, 1238, 3912 ), 90 );
		spots[spots.size] = make_spot( "k_dressing", "zone3", ( 1220, 1886, 3912 ), 90 );
		spots[spots.size] = make_spot( "k_stage", "zone4", ( -60, 2666, 3944 ), 270 );
		spots[spots.size] = make_spot( "k_alley", "zone6", ( -854, 1464, 4016 ), 180 );
		return spots;
	}

	// Final origins from roguelite_spot_survey_<map> (ROGUELITE_MACHINE x/y/z/yaw), each one
	// photographed. A zone holds one machine at most; a zone with two spots varies its spot.
	// The offline guard keeps these clear of stock triggers, barricades, Stations and each other.
	if ( m == "nazi_zombie_prototype" )
	{
		// Nacht: the start room's west wall (both ends), the HELP room's south wall, and the south
		// and north walls of the room upstairs over HELP.
		spots[spots.size] = make_spot( "n_spawn_west", "spawn", ( -187, 330, 1 ), 0 );
		spots[spots.size] = make_spot( "n_spawn_south", "spawn", ( -192, -360, 1 ), 0 );
		spots[spots.size] = make_spot( "n_help_west", "help", ( 500, 642, 1 ), 90 );
		spots[spots.size] = make_spot( "n_upstairs_south", "upstairs", ( 843, 641, 144 ), 90 );
		spots[spots.size] = make_spot( "n_upstairs_north", "upstairs", ( 343, 987, 144 ), 270 );
		return spots;
	}

	if ( m == "nazi_zombie_asylum" )
	{
		// Verruckt: the north spawn wing, the upstairs north room, the upstairs south hall and
		// the west upstairs hall. The old north-corridor bay crowded a repair trigger (#311);
		// keep it out of the pool rather than use an off-wall or obstructed alternative.
		spots[spots.size] = make_spot( "a_north_spawn", "north_spawn", ( 1098, 465, 64 ), 270 );
		spots[spots.size] = make_spot( "a_upstairs_north", "upstairs_north", ( -247, 760, 226 ), 0 );
		spots[spots.size] = make_spot( "a_upstairs_south", "upstairs_south", ( 1190, -642, 226 ), 270 );
		spots[spots.size] = make_spot( "a_west_hall", "west_hall", ( -608, 430, 226 ), 0 );
		return spots;
	}

	if ( m == "nazi_zombie_sumpf" )
	{
		// Shi No Numa: the main hut ground floor, Storage porch, Doctor and Fishing huts,
		// and the Storage route exterior. The attic bay was retired because crates blocked access (#311).
		spots[spots.size] = make_spot( "s_hut_ground", "hut", ( 10135, 807, -660 ), 183 );
		spots[spots.size] = make_spot( "s_porch", "porch", ( 10760, 600, -665 ), 0 );
		spots[spots.size] = make_spot( "s_doctor_hut", "doctor", ( 12866, -1210, -646 ), 35 );
		spots[spots.size] = make_spot( "s_fishing_hut", "fishing", ( 11464, 3170, -655 ), 43 );
		spots[spots.size] = make_spot( "s_storage_hut", "storage", ( 8393, 2925, -709 ), 226 );
		return spots;
	}

	if ( m == "nazi_zombie_factory" )
	{
		// Der Riese: the starting courtyard, the Furnace-side garage, the Thompson room, upstairs
		// by Double Tap, the east hall past the debris and the east lab. The old north-upstairs bay
		// was removed because the wall projection/rail obstructed the cabinet (#311).
		spots[spots.size] = make_spot( "f_courtyard", "courtyard", ( -292, -140, -2 ), 0 );
		spots[spots.size] = make_spot( "f_garage", "garage", ( -1101, -470, 67 ), 0 );
		spots[spots.size] = make_spot( "f_thompson_room", "thompson", ( -855, -1048, 67 ), 270 );
		spots[spots.size] = make_spot( "f_upstairs_west", "upstairs_west", ( -520, -1081, 199 ), 270 );
		spots[spots.size] = make_spot( "f_east_hall", "east_hall", ( 1504, -1250, 134 ), 0 );
		spots[spots.size] = make_spot( "f_east_lab", "lab", ( 908, -266, 64 ), 0 );
		return spots;
	}

	return spots;
}

// ---------------------------------------------------------------------------
// Pure roll and spot picking (RandomInt only; offline-tested)
// ---------------------------------------------------------------------------

shuffle( arr )
{
	out = [];
	for ( i = 0; i < arr.size; i++ )
	{
		out[i] = arr[i];
	}
	for ( i = out.size - 1; i > 0; i-- )
	{
		j = RandomInt( i + 1 );
		tmp = out[i];
		out[i] = out[j];
		out[j] = tmp;
	}
	return out;
}

// Picks `count` distinct perks from `pool` with at most `max_apex` Apex Perks. Perks rolled on the
// previous Stage (`previous`) are skipped while enough others remain, so consecutive Stages offer
// different machines; the apex cap is relaxed last, only when the pool cannot fill otherwise.
roguelite_roll_perks( pool, apex_ids, previous, count, max_apex )
{
	picked = [];
	apex_taken = 0;
	order = shuffle( pool );

	for ( pass = 0; pass < 3 && picked.size < count; pass++ )
	{
		for ( i = 0; i < order.size && picked.size < count; i++ )
		{
			id = order[i];
			if ( array_has( picked, id ) )
			{
				continue;
			}
			if ( pass == 0 && array_has( previous, id ) )
			{
				continue;
			}
			is_apex = array_has( apex_ids, id );
			if ( pass < 2 && is_apex && apex_taken >= max_apex )
			{
				continue;
			}
			picked[picked.size] = id;
			if ( is_apex )
			{
				apex_taken++;
			}
		}
	}
	return picked;
}

// Picks `count` spots in distinct zones where the map has enough zones, else any distinct spots.
roguelite_pick_spots( spots, count )
{
	picked = [];
	zones = [];
	order = shuffle( spots );
	for ( pass = 0; pass < 2 && picked.size < count; pass++ )
	{
		for ( i = 0; i < order.size && picked.size < count; i++ )
		{
			spot = order[i];
			if ( array_has( picked, spot ) )
			{
				continue;
			}
			if ( pass == 0 && array_has( zones, spot.zone ) )
			{
				continue;
			}
			picked[picked.size] = spot;
			zones[zones.size] = spot.zone;
		}
	}
	return picked;
}

// Test knob: named spots in the order given, or every spot for a placement survey.
// "fixed:id:x:y:z:yaw" injects an exact candidate into the normal fallback order.
roguelite_forced_spots( spots, forced_csv )
{
	if ( forced_csv == "all" )
	{
		return spots;
	}
	want = csv_to_ids( forced_csv );
	out = [];
	for ( w = 0; w < want.size; w++ )
	{
		// "id:x:y:z:yaw" surveys a new candidate spot (its own zone) without a code change.
		parts = StrTok( want[w], ":" );
		if ( parts.size == 6 && parts[0] == "fixed" )
		{
			out[out.size] = make_spot( parts[1], parts[1], ( Int( parts[2] ), Int( parts[3] ), Int( parts[4] ) ), Int( parts[5] ) );
			continue;
		}
		if ( parts.size == 5 )
		{
			out[out.size] = make_survey_spot( parts[0], ( Int( parts[1] ), Int( parts[2] ), Int( parts[3] ) ), Int( parts[4] ) );
			continue;
		}
		for ( i = 0; i < spots.size; i++ )
		{
			if ( spots[i].id == want[w] )
			{
				out[out.size] = spots[i];
			}
		}
	}
	return out;
}

// "map=<map>;perks=a,b,c" -> [a, b, c]
roguelite_parse_last_perks( ledger )
{
	out = [];
	if ( !IsDefined( ledger ) || ledger == "" )
	{
		return out;
	}
	fields = StrTok( ledger, ";" );
	for ( i = 0; i < fields.size; i++ )
	{
		pair = StrTok( fields[i], "=" );
		if ( pair.size == 2 && pair[0] == "perks" )
		{
			return csv_to_ids( pair[1] );
		}
	}
	return out;
}

// ---------------------------------------------------------------------------
// Registration and lifecycle (BZ hook registry; gate "perks" is open in every Gauntlet)
// ---------------------------------------------------------------------------

// Called from _gauntlet_mode::on_pre_zombiemode_init() before bz_pre_init() runs the hooks.
roguelite_pre_init()
{
	if ( !stock_tiers_enabled() )
	{
		return;
	}
	if ( IsDefined( level.gauntlet_rl_registered ) && level.gauntlet_rl_registered )
	{
		return;
	}
	roguelite_ensure_dvars();
	level.gauntlet_rl_registered = true;
	maps\_bz_hooks::bz_register_hook( "pre_init", ::roguelite_on_pre_init, "perks" );
	maps\_bz_hooks::bz_register_hook( "init", ::roguelite_on_init, "perks" );
	maps\_bz_hooks::bz_register_hook( "player_spawned", ::roguelite_on_player_spawned, "perks" );
	maps\_bz_hooks::bz_register_hook( "player_downed", ::roguelite_on_player_downed, "perks" );
	maps\_bz_hooks::bz_register_hook( "end_game", ::roguelite_cleanup, "perks" );
	// The Specialty Perk Station starts its drink here, through a level pointer (no cross-file reference).
	level.bz_perk_drink_fn = ::roguelite_drink_start;
}

// Rolls this map's perks and precaches only their machine models (runs before _load).
roguelite_on_pre_init()
{
	if ( !roguelite_enabled() )
	{
		return;
	}
	rules = rules_api();
	pool = [[ rules.bz_get_roguelite_perk_pool ]]();
	apex_ids = [[ rules.bz_get_apex_perk_ids ]]();
	previous = roguelite_parse_last_perks( GetDvar( "gauntlet_roguelite_last" ) );

	forced = csv_to_ids( maps\_bz_test_seam::gauntlet_test_roguelite_perks() );
	if ( forced.size > 0 )
	{
		roll = forced;
	}
	else
	{
		roll = roguelite_roll_perks( pool, apex_ids, previous, roguelite_machine_count(), roguelite_max_apex_per_map() );
	}

	level.gauntlet_rl_pool = pool;
	level.gauntlet_rl_previous = previous;
	level.gauntlet_rl_roll = roll;
	// A survey spawns every valid candidate spot, cycling through the pool. The fixed: syntax
	// injects exact candidates into the ordinary roll/fallback path instead.
	forced_spots = maps\_bz_test_seam::gauntlet_test_roguelite_spots();
	level.gauntlet_rl_survey = ( forced_spots == "all" || ( IsSubStr( forced_spots, ":" ) && !IsSubStr( forced_spots, "fixed:" ) ) );

	models = roll;
	if ( level.gauntlet_rl_survey )
	{
		models = pool;
	}
	PrecacheModel( "bz_vend_case" );
	PrecacheModel( "bz_vend_carrier" );
	for ( i = 0; i < models.size; i++ )
	{
		PrecacheModel( roguelite_machine_model( models[i] ) );
	}
}

roguelite_on_init()
{
	if ( !stock_tiers_enabled() )
	{
		return;
	}
	if ( IsDefined( level.gauntlet_rl_initialized ) && level.gauntlet_rl_initialized )
	{
		return;
	}
	level.gauntlet_rl_initialized = true;
	level.gauntlet_rl_machines = [];
	level.gauntlet_rl_entities = [];
	level.gauntlet_rl_huds = [];
	roguelite_init_stock_machines();
	if ( roguelite_enabled() && IsDefined( level.gauntlet_rl_roll ) )
	{
		roguelite_spawn_rolled_machines();
		if ( !roguelite_machines_powered() )
		{
			level thread roguelite_power_racks();
		}
	}
	if ( GetDvarInt( "gauntlet_enabled" ) == 1 )
	{
		level thread roguelite_watch_hud_cleanup( "gauntlet_stage_clear" );
		level thread roguelite_watch_hud_cleanup( "gauntlet_run_wipe" );
	}
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		roguelite_on_player_spawned( players[i] );
	}
}

roguelite_spawn_rolled_machines()
{
	map_name = tolower( level.script );
	spots = roguelite_get_map_spots( map_name );
	forced_spots = maps\_bz_test_seam::gauntlet_test_roguelite_spots();
	if ( forced_spots != "" )
	{
		chosen = roguelite_forced_spots( spots, forced_spots );
	}
	else
	{
		chosen = roguelite_pick_spots( spots, spots.size );
	}

	roll = level.gauntlet_rl_roll;
	spawned_perks = [];
	spawned_spots = [];
	if ( level.gauntlet_rl_survey )
	{
		for ( i = 0; i < chosen.size; i++ )
		{
			perk_id = level.gauntlet_rl_pool[i % level.gauntlet_rl_pool.size];
			if ( IsDefined( roguelite_spawn_machine( map_name, perk_id, chosen[i] ) ) )
			{
				spawned_perks[spawned_perks.size] = perk_id;
				spawned_spots[spawned_spots.size] = chosen[i].id;
			}
		}
	}
	else
	{
		// Failed floor/wall checks consume a candidate, not a perk or a zone.
		// Prefer unused zones across the entire fallback order before relaxing that rule.
		tried = [];
		used_zones = [];
		for ( pass = 0; pass < 2 && spawned_perks.size < roll.size; pass++ )
		{
			for ( i = 0; i < chosen.size && spawned_perks.size < roll.size; i++ )
			{
				spot = chosen[i];
				if ( array_has( tried, spot.id ) || ( pass == 0 && array_has( used_zones, spot.zone ) ) )
				{
					continue;
				}
				tried[tried.size] = spot.id;
				perk_id = roll[spawned_perks.size];
				if ( IsDefined( roguelite_spawn_machine( map_name, perk_id, spot ) ) )
				{
					spawned_perks[spawned_perks.size] = perk_id;
					spawned_spots[spawned_spots.size] = spot.id;
					used_zones[used_zones.size] = spot.zone;
				}
			}
		}
	}

	level.gauntlet_rl_spawned_perks = spawned_perks;

	fields = [];
	fields[0] = kv( "map", map_name );
	fields[1] = kv( "perks", join_csv( spawned_perks ) );
	fields[2] = kv( "spots", join_csv( spawned_spots ) );
	fields[3] = kv( "previous", join_csv( level.gauntlet_rl_previous ) );
	fields[4] = kv( "pool", level.gauntlet_rl_pool.size );
	emit( "ROGUELITE_PERKS", fields );

	roguelite_create_list_hud( spawned_perks );
	level thread roguelite_save_roll_on_stage_clear( map_name, spawned_perks );
}

// The next Stage avoids this Stage's perks; written at Stage Clear so a Run reset during this
// map's start-up (which clears the Run dvars) cannot leave a stale entry behind.
roguelite_save_roll_on_stage_clear( map_name, perks )
{
	level endon( "end_game" );
	level waittill( "gauntlet_stage_clear" );
	SetDvar( "gauntlet_roguelite_last", "map=" + map_name + ";perks=" + join_csv( perks ) );
}

// ---------------------------------------------------------------------------
// Spawning
// ---------------------------------------------------------------------------

roguelite_snap_to_floor( origin )
{
	start = ( origin[0], origin[1], origin[2] + 48 );
	end = ( origin[0], origin[1], origin[2] - 128 );
	trace = BulletTrace( start, end, false, undefined );
	if ( IsDefined( trace ) && IsDefined( trace["fraction"] ) && trace["fraction"] < 1.0 && IsDefined( trace["position"] ) )
	{
		hit = trace["position"];
		return ( origin[0], origin[1], hit[2] );
	}
	return undefined;
}

// A shipped spot keeps its surveyed XY origin and facing; the trace must confirm its wall.
// A survey spot (test seam) slides back until its back panel sits 1 unit off a wall within
// 96 units, trying its facing, a quarter turn either way and the reverse.
// Returns undefined on rejection so the caller can try another candidate.
roguelite_place_on_spot( spot, map_name )
{
	floor = roguelite_snap_to_floor( spot.origin );
	if ( !IsDefined( floor ) )
	{
		roguelite_reject_spot( map_name, spot, "no_floor" );
		return undefined;
	}
	place = SpawnStruct();
	place.origin = floor;
	place.yaw = spot.yaw;

	turns = [];
	turns[0] = 0;
	if ( !spot.fixed )
	{
		turns[1] = 90;
		turns[2] = -90;
		turns[3] = 180;
	}
	reach = 96;
	start = ( floor[0], floor[1], floor[2] + 48 );
	for ( t = 0; t < turns.size; t++ )
	{
		yaw = roguelite_norm_yaw( spot.yaw + turns[t] );
		fwd = AnglesToForward( ( 0, yaw, 0 ) );
		end = ( start[0] - fwd[0] * reach, start[1] - fwd[1] * reach, start[2] );
		trace = BulletTrace( start, end, false, undefined );
		if ( IsDefined( trace ) && IsDefined( trace["fraction"] ) && trace["fraction"] < 1.0 )
		{
			dist = reach * trace["fraction"];
			// A fixed spot must be within a small tolerance of the surveyed 14u wall distance.
			// A trace starting inside solid or a wall far behind the cabinet is not a valid bay.
			if ( spot.fixed && ( dist < roguelite_model_back_depth() - 1 || dist > roguelite_model_back_depth() + 3 ) )
			{
				roguelite_reject_spot( map_name, spot, "not_flush" );
				return undefined;
			}
			if ( dist <= 0 )
			{
				continue;
			}
			place.wall = Int( dist );
			if ( !spot.fixed )
			{
				shift = dist - roguelite_model_back_depth();
				place.origin = ( floor[0] - fwd[0] * shift, floor[1] - fwd[1] * shift, floor[2] );
				place.yaw = yaw;
			}
			return place;
		}
	}
	roguelite_reject_spot( map_name, spot, "no_wall" );
	return undefined;
}

roguelite_reject_spot( map_name, spot, reason )
{
	if ( !IsDefined( map_name ) )
	{
		return;
	}
	fields = [];
	fields[0] = kv( "map", map_name );
	fields[1] = kv( "spot", spot.id );
	fields[2] = kv( "reason", reason );
	emit( "ROGUELITE_SPOT_REJECTED", fields );
}

roguelite_norm_yaw( yaw )
{
	while ( yaw < 0 )
	{
		yaw += 360;
	}
	while ( yaw >= 360 )
	{
		yaw -= 360;
	}
	return yaw;
}

roguelite_machine_part( model_name, origin, yaw )
{
	part = Spawn( "script_model", origin );
	part.angles = ( 0, yaw, 0 );
	part SetModel( model_name );
	part SetContents( 0 );
	part NotSolid();
	level.gauntlet_rl_entities[level.gauntlet_rl_entities.size] = part;
	return part;
}

// The right-hand glass is offset in the machine's facing frame, before the donor's yaw correction.
roguelite_add_rack( place )
{
	fwd = AnglesToForward( ( 0, place.yaw, 0 ) );
	across = ( 0 - fwd[1], fwd[0], 0 );
	home = place.origin + fwd * 15.45 + across * 12.6 + ( 0, 0, 48.1 );
	roguelite_machine_part( "bz_vend_case", home, place.yaw );
	rack = roguelite_machine_part( "bz_vend_carrier", home, place.yaw );
	rack.bz_rack_rest = roguelite_machine_part( "bz_vend_carrier", home, place.yaw );
	rack.bz_rack_rest Hide();
	rack.bz_home = home;
	rack.bz_rack_yaw = place.yaw;
	rack.bz_rack_pending = 0;
	rack.bz_rack_busy = !roguelite_machines_powered();
	if ( rack.bz_rack_busy )
	{
		rack.angles = ( 0, place.yaw + 180, 0 );
	}
	return rack;
}

// The switch can be thrown well after the Prep list and its HUD watcher have gone away.
roguelite_power_racks()
{
	level endon( "end_game" );
	level endon( "gauntlet_rl_racks_off" );
	while ( !roguelite_machines_powered() )
	{
		wait( 0.25 );
	}
	for ( i = 0; i < level.gauntlet_rl_machines.size; i++ )
	{
		rack = level.gauntlet_rl_machines[i].rack;
		if ( IsDefined( rack ) )
		{
			rack thread roguelite_feed_rack( true );
		}
	}
}

roguelite_vend( rack )
{
	if ( !IsDefined( rack ) )
	{
		return;
	}
	// A second customer can pay while the first tray is moving, or while power is coming up.
	rack.bz_rack_pending++;
	if ( !rack.bz_rack_busy )
	{
		rack.bz_rack_busy = true;
		rack thread roguelite_feed_rack( false );
	}
}

roguelite_feed_rack( opening )
{
	level endon( "end_game" );
	level endon( "gauntlet_rl_racks_off" );
	if ( opening )
	{
		yaw = self.bz_rack_yaw;
		self RotateTo( ( 0, yaw + 45, 0 ), 0.70, 0.30, 0 );
		self waittill( "rotatedone" );
		self RotateTo( ( 0, yaw - 8, 0 ), 0.35, 0, 0.25 );
		self waittill( "rotatedone" );
		self RotateTo( ( 0, yaw, 0 ), 0.20, 0.05, 0.10 );
		self waittill( "rotatedone" );
	}
	while ( self.bz_rack_pending > 0 )
	{
		// Lift off the catch, fall, then settle one pitch down. The hoods cover both ends
		// of the exchange. The three trays behind the glass are identical in either pose.
		self MoveTo( self.bz_home + ( 0, 0, 0.30 ), 0.15, 0.05, 0.05 );
		self waittill( "movedone" );
		self MoveTo( self.bz_home - ( 0, 0, 7.80 ), 0.65, 0.30, 0.10 );
		self waittill( "movedone" );
		PlaySoundAtPosition( "bz_station_clink", self.origin );
		self MoveTo( self.bz_home - ( 0, 0, 7.60 ), 0.15, 0.05, 0.05 );
		self waittill( "movedone" );
		// WaW interpolates even a direct origin change. Hold the identical tray at
		// rest for three server ticks so clients never see the drive running back.
		self Hide();
		self.bz_rack_rest Show();
		self.origin = self.bz_home;
		wait( 0.15 );
		self.bz_rack_rest Hide();
		self Show();
		self.bz_rack_pending--;
	}
	self.bz_rack_busy = false;
}

roguelite_spawn_machine( map_name, perk_id, spot )
{
	place = roguelite_place_on_spot( spot, map_name );
	if ( !IsDefined( place ) )
	{
		return undefined;
	}

	model_name = roguelite_machine_model( perk_id );
	model = roguelite_machine_part( model_name, place.origin, place.yaw + roguelite_model_yaw_offset() );

	machine = SpawnStruct();
	machine.perk_id = perk_id;
	machine.is_apex = roguelite_is_apex( perk_id );
	machine.display_name = roguelite_display_name( perk_id );
	machine.spot_id = spot.id;
	machine.origin = place.origin;
	machine.yaw = place.yaw;
	machine.model = model;
	machine.rack = roguelite_add_rack( place );
	level.gauntlet_rl_machines[level.gauntlet_rl_machines.size] = machine;

	fields = [];
	fields[0] = kv( "map", map_name );
	fields[1] = kv( "perk", perk_id );
	fields[2] = kv( "spot", spot.id );
	fields[3] = kv( "zone", spot.zone );
	fields[4] = kv( "x", Int( place.origin[0] ) );
	fields[5] = kv( "y", Int( place.origin[1] ) );
	fields[6] = kv( "z", Int( place.origin[2] ) );
	fields[7] = kv( "yaw", place.yaw );
	fields[8] = kv( "wall", place.wall );
	fields[9] = kv( "model", model_name );
	emit( "ROGUELITE_MACHINE", fields );
	return machine;
}

// Stock machines (trigger_use zombie_vending): owning the perk makes the stock trigger invisible
// to that player, so the machine offers its Perk Tier 2 here once its power is on.
roguelite_stock_perk_id( specialty )
{
	if ( specialty == "specialty_armorvest" )
	{
		return "juggernog";
	}
	if ( specialty == "specialty_fastreload" )
	{
		return "speed_cola";
	}
	if ( specialty == "specialty_rof" )
	{
		return "double_tap";
	}
	if ( specialty == "specialty_quickrevive" )
	{
		return "quick_revive";
	}
	return "";
}

roguelite_init_stock_machines()
{
	level.gauntlet_rl_stock = [];
	triggers = GetEntArray( "zombie_vending", "targetname" );
	if ( !IsDefined( triggers ) )
	{
		return;
	}
	for ( i = 0; i < triggers.size; i++ )
	{
		trig = triggers[i];
		if ( !IsDefined( trig.script_noteworthy ) )
		{
			continue;
		}
		perk_id = roguelite_stock_perk_id( trig.script_noteworthy );
		if ( perk_id == "" )
		{
			continue;
		}
		stock = SpawnStruct();
		stock.perk_id = perk_id;
		stock.specialty = trig.script_noteworthy;
		stock.trigger = trig;
		stock.powered = ( stock.specialty == "specialty_quickrevive" && IsDefined( level.kino_revive_powered ) );
		level.gauntlet_rl_stock[level.gauntlet_rl_stock.size] = stock;
		level thread roguelite_watch_stock_power( stock );
	}
}

roguelite_watch_stock_power( stock )
{
	level endon( "end_game" );
	level waittill( stock.specialty + "_power_on" );
	stock.powered = true;
}

// Stock level flag thrown by the map's power switch; "" when the map's Roguelite machines are
// always on (Nacht has no power; Shi No Numa has no switch, operator decision 2026-12-11).
roguelite_power_flag( map_name )
{
	if ( map_name == "nazi_zombie_asylum" )
	{
		return "electric_switch_used";
	}
	if ( map_name == "nazi_zombie_factory" || map_name == "kinodertoten" )
	{
		return "electricity_on";
	}
	return "";
}

// Read level.flag directly rather than through common_scripts\utility::flag(), which would add a
// cross-file script reference. A flag the map has not initialized yet reads as no power.
roguelite_machines_powered()
{
	if ( !IsDefined( level.script ) )
	{
		return true;
	}
	name = roguelite_power_flag( tolower( level.script ) );
	if ( name == "" )
	{
		return true;
	}
	return IsDefined( level.flag ) && IsDefined( level.flag[name] ) && level.flag[name];
}

roguelite_no_power_text()
{
	return "You must turn on the power first";
}

// ---------------------------------------------------------------------------
// Player prompt and Use
// ---------------------------------------------------------------------------

roguelite_on_player_spawned( player )
{
	if ( !stock_tiers_enabled() || !IsDefined( player ) || !IsDefined( level.gauntlet_rl_machines ) ||
		( level.gauntlet_rl_machines.size == 0 && level.gauntlet_rl_stock.size == 0 ) )
	{
		return;
	}
	if ( IsDefined( player.gauntlet_rl_watching ) && player.gauntlet_rl_watching )
	{
		return;
	}
	player.gauntlet_rl_watching = true;
	player thread roguelite_player_watch();
	player thread roguelite_watch_disconnect();
}

roguelite_on_player_downed( player )
{
	if ( IsDefined( player ) )
	{
		// An instant revive or Stage Clear can beat the bottle's next 50 ms poll.
		if ( IsDefined( player.bz_drink ) )
		{
			player.bz_drink.interrupted = true;
		}
		roguelite_hide_prompt( player );
	}
}

roguelite_is_player_downed( player )
{
	if ( ( IsDefined( player.sessionstate ) && player.sessionstate != "playing" ) ||
		( IsDefined( player.is_zombie ) && player.is_zombie ) )
	{
		return true;
	}
	if ( IsDefined( player.revivetrigger ) )
	{
		return true;
	}
	if ( IsDefined( player.in_last_stand ) && player.in_last_stand )
	{
		return true;
	}
	return IsDefined( player.is_in_laststand ) && player.is_in_laststand;
}

// A Use meant for a revive never buys: the revive bar is up, or the player stands in a downed
// teammate's revive trigger (stock machines refuse in_revive_trigger() the same way).
roguelite_is_player_reviving( player )
{
	if ( IsDefined( player.reviveProgressBar ) )
	{
		return true;
	}
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		other = players[i];
		if ( !IsDefined( other ) || other == player || !IsDefined( other.revivetrigger ) )
		{
			continue;
		}
		if ( player IsTouching( other.revivetrigger ) )
		{
			return true;
		}
	}
	return false;
}

// Gap after any buy attempt, so a double tap cannot buy Tier 1 and Tier 2 together.
roguelite_use_cooldown_ms()
{
	return 750;
}

roguelite_can_shop( player )
{
	if ( !IsAlive( player ) || roguelite_is_player_downed( player ) || roguelite_is_player_reviving( player ) ||
		IsDefined( player.gauntlet_boon_open ) )
	{
		return false;
	}
	if ( IsDefined( player.bz_drink ) )
	{
		// Mid-drink (#394): the prompt hides until the bottle is put away.
		return false;
	}
	if ( roguelite_is_match_locked() )
	{
		return false;
	}
	return !IsDefined( player.bz_station_open ) || !player.bz_station_open;
}

roguelite_is_match_locked()
{
	if ( IsDefined( level.intermission ) && level.intermission )
	{
		return true;
	}
	if ( IsDefined( level.gauntlet_stage_cleared ) && level.gauntlet_stage_cleared )
	{
		return true;
	}
	return IsDefined( level.gauntlet_stage_clearing ) && level.gauntlet_stage_clearing;
}

roguelite_is_drinking( player )
{
	if ( IsDefined( player.bz_drink ) )
	{
		return true;
	}
	weapons = player GetWeaponsList();
	for ( i = 0; IsDefined( weapons ) && i < weapons.size; i++ )
	{
		if ( IsSubStr( weapons[i], "zombie_perk_bottle_" ) )
		{
			return true;
		}
	}
	return false;
}

// Common reach/facing/trace test for a target at interaction height. Custom models
// use floor origin + 44; stock brush triggers already have an elevated center.
// Return planar distance for nearest-target selection (3D distance rejected valid stock use).
roguelite_use_distance( player, mid, min_dz )
{
	if ( !IsDefined( player.origin ) )
	{
		return undefined;
	}
	eye = player.origin + ( 0, 0, 44 );
	dz = eye[2] - mid[2];
	if ( dz < min_dz || dz > 72 )
	{
		return undefined;
	}
	dist = Distance( ( player.origin[0], player.origin[1], 0 ), ( mid[0], mid[1], 0 ) );
	if ( dist > roguelite_use_range() )
	{
		return undefined;
	}
	if ( dist > 24 )
	{
		ang = player GetPlayerAngles();
		fwd = AnglesToForward( ( 0, ang[1], 0 ) );
		dot = ( fwd[0] * ( mid[0] - player.origin[0] ) + fwd[1] * ( mid[1] - player.origin[1] ) ) / dist;
		if ( dot < 0.40 )
		{
			return undefined;
		}
	}
	trace = BulletTrace( eye, mid, false, player );
	if ( IsDefined( trace ) && IsDefined( trace["fraction"] ) && trace["fraction"] < 0.90 )
	{
		if ( !IsDefined( trace["position"] ) || Distance( trace["position"], mid ) > 24 )
		{
			return undefined;
		}
	}
	return dist;
}

roguelite_sync_stock_perks( player )
{
	state = state_api();
	[[ state.bz_state_ensure_init ]]( player );
	if ( player HasPerk( "specialty_armorvest" ) )
	{
		player.bz_perks["juggernog"] = true;
	}
	if ( player HasPerk( "specialty_fastreload" ) )
	{
		player.bz_perks["speed_cola"] = true;
	}
	if ( player HasPerk( "specialty_rof" ) )
	{
		player.bz_perks["double_tap"] = true;
	}
	if ( player HasPerk( "specialty_quickrevive" ) )
	{
		player.bz_perks["quick_revive"] = true;
	}
}

// What a Use would buy at this machine: "perk" (Tier 1), "perk_t2", "apex", or "" when owned.
roguelite_next_purchase( player, perk_id, is_apex )
{
	state = state_api();
	if ( is_apex )
	{
		if ( [[ state.bz_state_has_apex ]]( player, perk_id ) )
		{
			return "";
		}
		return "apex";
	}
	has_t1 = [[ state.bz_state_has_perk ]]( player, perk_id );
	if ( !has_t1 )
	{
		return "perk";
	}
	has_t2 = [[ state.bz_state_has_perk_t2 ]]( player, perk_id );
	if ( !has_t2 )
	{
		return "perk_t2";
	}
	return "";
}

roguelite_price( category, perk_id )
{
	rules = rules_api();
	if ( category == "apex" )
	{
		return [[ rules.bz_get_apex_perk_price ]]( perk_id );
	}
	if ( category == "perk_t2" )
	{
		return [[ rules.bz_get_perk_t2_price ]]( perk_id );
	}
	return [[ rules.bz_get_standard_perk_price ]]( perk_id );
}

roguelite_prompt_text( category, display_name, perk_id )
{
	if ( category == "" )
	{
		return display_name + " owned";
	}
	if ( category == "perk_t2" )
	{
		return "Press [{+activate}] for " + display_name + " II [" + roguelite_price( category, perk_id ) + "]";
	}
	return "Press [{+activate}] to buy " + display_name + " [" + roguelite_price( category, perk_id ) + "]";
}

roguelite_target_for_machine( machine )
{
	target = SpawnStruct();
	target.perk_id = machine.perk_id;
	target.is_apex = machine.is_apex;
	target.display_name = machine.display_name;
	target.machine_id = machine.spot_id;
	target.stock_only_t2 = false;
	target.rack = machine.rack;
	return target;
}

// Nearest usable target: a Roguelite machine, or a powered stock machine whose perk the player
// owns without its Tier 2. Returns undefined when nothing is in reach.
roguelite_find_target( player )
{
	best = undefined;
	best_dist = roguelite_use_range() + 1;
	for ( i = 0; i < level.gauntlet_rl_machines.size; i++ )
	{
		machine = level.gauntlet_rl_machines[i];
		dist = roguelite_use_distance( player, machine.origin + ( 0, 0, 44 ), -32 );
		if ( IsDefined( dist ) && dist < best_dist )
		{
			best_dist = dist;
			best = roguelite_target_for_machine( machine );
		}
	}
	if ( IsDefined( level.gauntlet_rl_stock ) )
	{
		for ( i = 0; i < level.gauntlet_rl_stock.size; i++ )
		{
			stock = level.gauntlet_rl_stock[i];
			if ( !stock.powered || !IsDefined( stock.trigger ) || !( player HasPerk( stock.specialty ) ) )
			{
				continue;
			}
			state = state_api();
			if ( [[ state.bz_state_has_perk_t2 ]]( player, stock.perk_id ) )
			{
				continue;
			}
			// Trigger origin is its brush center, not the floor beneath the model.
			dist = roguelite_use_distance( player, stock.trigger.origin, -72 );
			if ( IsDefined( dist ) && dist < best_dist )
			{
				best_dist = dist;
				best = SpawnStruct();
				best.perk_id = stock.perk_id;
				best.is_apex = false;
				best.display_name = roguelite_display_name( stock.perk_id );
				best.machine_id = "stock";
				best.stock_only_t2 = true;
			}
		}
	}
	return best;
}

roguelite_ensure_prompt( player )
{
	if ( IsDefined( player.gauntlet_rl_prompt ) )
	{
		return player.gauntlet_rl_prompt;
	}
	hud = NewClientHudElem( player );
	hud.alignX = "center";
	hud.alignY = "middle";
	hud.horzAlign = "center";
	hud.vertAlign = "middle";
	hud.x = 0;
	hud.y = 70;
	hud.fontScale = 1.2;
	hud.color = ( 1, 1, 1 );
	hud.alpha = 0;
	hud.sort = 10;
	hud.hidewheninmenu = true;
	hud.archived = false;
	player.gauntlet_rl_prompt = hud;
	player.gauntlet_rl_prompt_text = "";
	level.gauntlet_rl_huds[level.gauntlet_rl_huds.size] = hud;
	return hud;
}

roguelite_hide_prompt( player )
{
	if ( IsDefined( player.gauntlet_rl_prompt ) )
	{
		player.gauntlet_rl_prompt.alpha = 0;
	}
}

roguelite_show_prompt( player, text )
{
	hud = roguelite_ensure_prompt( player );
	if ( player.gauntlet_rl_prompt_text != text )
	{
		hud SetText( text );
		player.gauntlet_rl_prompt_text = text;
	}
	hud.alpha = 1;
}

roguelite_player_watch()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	self.gauntlet_rl_was_pressed = false;
	for ( ;; )
	{
		wait( 0.05 );
		roguelite_watch_tick( self );
	}
}

// One 50 ms step of a player's machine prompt. A buy needs a fresh press (release, then press)
// and no other buy attempt in the last roguelite_use_cooldown_ms(). Returns "none" (no machine in
// reach, prompt hidden), "idle", "cooldown", "bought" or "refused".
roguelite_watch_tick( player )
{
	target = undefined;
	if ( stock_tiers_enabled() && roguelite_can_shop( player ) )
	{
		roguelite_sync_stock_perks( player );
		target = roguelite_find_target( player );
	}
	category = "";
	if ( IsDefined( target ) )
	{
		category = roguelite_next_purchase( player, target.perk_id, target.is_apex );
		if ( target.stock_only_t2 && category != "perk_t2" )
		{
			target = undefined;
		}
	}
	pressed = player UseButtonPressed();
	was_pressed = IsDefined( player.gauntlet_rl_was_pressed ) && player.gauntlet_rl_was_pressed;
	player.gauntlet_rl_was_pressed = pressed;
	if ( !IsDefined( target ) )
	{
		roguelite_hide_prompt( player );
		return "none";
	}
	text = roguelite_prompt_text( category, target.display_name, target.perk_id );
	if ( !target.stock_only_t2 && !roguelite_machines_powered() )
	{
		text = roguelite_no_power_text();
	}
	roguelite_show_prompt( player, text );
	if ( !pressed || was_pressed || category == "" )
	{
		return "idle";
	}
	if ( IsDefined( player.gauntlet_rl_next_use ) && GetTime() < player.gauntlet_rl_next_use )
	{
		return "cooldown";
	}
	player.gauntlet_rl_next_use = GetTime() + roguelite_use_cooldown_ms();
	if ( roguelite_try_buy( player, target, category ) )
	{
		return "bought";
	}
	return "refused";
}

roguelite_watch_disconnect()
{
	level endon( "end_game" );
	self waittill( "disconnect" );
	if ( !IsDefined( self.gauntlet_rl_prompt ) )
	{
		return;
	}
	hud = self.gauntlet_rl_prompt;
	self.gauntlet_rl_prompt = undefined;
	kept = [];
	for ( i = 0; i < level.gauntlet_rl_huds.size; i++ )
	{
		if ( IsDefined( level.gauntlet_rl_huds[i] ) && level.gauntlet_rl_huds[i] != hud )
		{
			kept[kept.size] = level.gauntlet_rl_huds[i];
		}
	}
	level.gauntlet_rl_huds = kept;
	hud Destroy();
}

roguelite_try_buy( player, target, category )
{
	state = state_api();
	if ( !target.stock_only_t2 && !roguelite_machines_powered() )
	{
		// Before the map's power: refuse at no charge (stock machines gate on their own notify).
		res = [[ state.bz_make_purchase_result ]]( "no_power", target.perk_id, 0, [[ state.bz_state_get_score_safe ]]( player ) );
	}
	else if ( roguelite_is_drinking( player ) )
	{
		// A stock machine has charged the player but not set the perk yet.
		res = [[ state.bz_make_purchase_result ]]( "unavailable", target.perk_id, 0, [[ state.bz_state_get_score_safe ]]( player ) );
	}
	else if ( category == "apex" )
	{
		res = [[ state.bz_try_buy_apex ]]( player, target.perk_id );
	}
	else if ( category == "perk_t2" )
	{
		res = [[ state.bz_try_buy_perk_t2 ]]( player, target.perk_id );
	}
	else
	{
		res = [[ state.bz_try_buy_perk ]]( player, target.perk_id );
	}

	fields = [];
	fields[0] = kv( "player", player_label( player ) );
	fields[1] = kv( "perk", target.perk_id );
	fields[2] = kv( "category", category );
	fields[3] = kv( "status", res.status );
	fields[4] = kv( "cost", res.cost );
	fields[5] = kv( "score", res.remaining_score );
	fields[6] = kv( "machine", target.machine_id );
	emit( "ROGUELITE_BUY", fields );

	if ( res.status != "ok" )
	{
		player PlayLocalSound( "no_cha_ching" );
		return false;
	}
	player PlayLocalSound( "cha_ching" );
	roguelite_refresh_score_hud( player );
	weapon = player GetCurrentWeapon();
	if ( roguelite_drink_start( player, category, target.perk_id, res, weapon, target.rack ) )
	{
		// The perk applies when the bottle is finished (#394).
		return true;
	}
	roguelite_apply_purchase( player, category, target.perk_id, res, weapon );
	roguelite_vend( target.rack );
	return true;
}

roguelite_refresh_score_hud( player )
{
	if ( IsDefined( player.old_score ) )
	{
		player maps\_zombiemode_score::set_player_score_hud();
	}
}

// Applies a paid perk, Perk Tier 2 or Apex buy exactly as the Perk Station does, then the blur.
roguelite_apply_purchase( player, category, perk_id, res, weapon )
{
	maps\_bz_hooks::bz_on_item_purchased( player, category, perk_id, res, weapon );
	player SetBlur( 4, 0.1 );
	player thread roguelite_clear_blur();
}

roguelite_clear_blur()
{
	self endon( "disconnect" );
	wait( 0.1 );
	self SetBlur( 0, 0.1 );
}

// ---------------------------------------------------------------------------
// Perk-bottle drink (#394)
// ---------------------------------------------------------------------------
// Verruckt, Shi No Numa and Der Riese load the four stock perk bottles, so a paid perk, Perk Tier 2 or
// Apex buy there (Perk Machine, stock-machine Tier 2 or the Specialty Perk Station) plays the stock
// drink: the stock perk_give_bottle_begin / perk_give_bottle_end flow, inlined with builtins only.
// The bottle is the perk's own (stock perks) or the stock bottle nearest its machine's colour
// (maps\_bz_rules::bz_get_perk_bottle); Nacht has none and keeps cha_ching and the blur.
// The purchase is paid at once but held (owned flag unset) until the drink ends, then applied. A down
// or death mid-drink takes the bottle, applies nothing and refunds the cost. A Stage Clear mid-drink
// applies it at once, before the Stage's perks are saved. Telemetry:
//   GAUNTLET_EVENT|PERK_DRINK|player=;perk=;category=;bottle=;result=applied|refunded|stage_clear;cost=;score=

// The bottle a buy of perk_id drinks on this map, or "" where there is none.
roguelite_drink_bottle( perk_id )
{
	if ( !IsDefined( level.script ) )
	{
		return "";
	}
	rules = rules_api();
	return [[ rules.bz_get_perk_bottle ]]( perk_id, tolower( level.script ) );
}

// Starts the drink for a paid buy (res.status "ok"). Returns false where there is no bottle, so the
// caller applies the purchase at once as before. Also level.bz_perk_drink_fn for the Perk Station.
roguelite_drink_start( player, category, perk_id, res, weapon, rack )
{
	if ( !IsDefined( player ) || !IsDefined( res ) || ( category != "perk" && category != "perk_t2" && category != "apex" ) )
	{
		return false;
	}
	id = perk_id;
	if ( IsDefined( res.item_id ) && res.item_id != "" )
	{
		id = res.item_id;
	}
	bottle = roguelite_drink_bottle( id );
	if ( bottle == "" )
	{
		return false;
	}
	drink = SpawnStruct();
	drink.category = category;
	drink.perk_id = id;
	drink.res = res;
	drink.weapon = weapon;
	drink.bottle = bottle;
	drink.rack = rack;
	roguelite_drink_hold( player, category, id );
	player.bz_drink = drink;
	player thread roguelite_drink_think( drink );
	if ( GetDvarInt( "gauntlet_enabled" ) == 1 )
	{
		player thread roguelite_drink_watch_stage_clear( drink );
	}
	return true;
}

// The buy set its owned flag; unset it until the drink ends so nothing of the perk works yet.
roguelite_drink_hold( player, category, id )
{
	if ( category == "apex" )
	{
		player.bz_apex_perks[id] = undefined;
		if ( id == "second_chance" )
		{
			player.bz_second_chance_ready = false;
		}
	}
	else if ( category == "perk_t2" )
	{
		player.bz_perks_t2[id] = undefined;
	}
	else
	{
		player.bz_perks[id] = undefined;
	}
}

roguelite_drink_grant( player, drink )
{
	id = drink.perk_id;
	if ( drink.category == "apex" )
	{
		player.bz_apex_perks[id] = true;
		if ( id == "second_chance" )
		{
			player.bz_second_chance_ready = true;
		}
	}
	else if ( drink.category == "perk_t2" )
	{
		player.bz_perks_t2[id] = true;
	}
	else
	{
		player.bz_perks[id] = true;
	}
}

roguelite_drink_think( drink )
{
	self endon( "disconnect" );
	gun = roguelite_drink_begin( self, drink.bottle );
	drank = roguelite_drink_wait( self );
	self.bz_drink_raised = undefined;
	self.is_drinking = undefined;
	roguelite_drink_end( self, gun, drink.bottle );
	if ( !drank && IsDefined( gun ) && IsDefined( self.weaponInventory ) && array_has( self.weaponInventory, gun ) )
	{
		// Stock Last Stand forgets the gun of a player downed mid-drink; a revive returns that gun.
		self.lastActiveWeapon = gun;
	}
	applied = roguelite_drink_settle( self, drink, drank );
	// End the raise and Stage Clear watchers. A Station can now show
	// its stroke without the bottle covering the mechanism.
	self notify( "bz_drink_over", applied );
}

// Stock perk_give_bottle_begin: lock the hands, give the bottle and raise it. Returns the gun to go back
// to; a Melee Slot loan (War Club, Boomerang) is handed back first, as the patched stock bottle does.
roguelite_drink_begin( player, bottle )
{
	player DisableOffhandWeapons();
	player DisableWeaponCycling();
	player AllowLean( false );
	player AllowAds( false );
	player AllowSprint( false );
	player AllowProne( false );
	player AllowMelee( false );
	wait( 0.05 );
	if ( player GetStance() == "prone" )
	{
		player SetStance( "crouch" );
	}
	gun = player GetCurrentWeapon();
	if ( roguelite_drink_interrupted( player ) )
	{
		// Downed in the first frame: Last Stand has the hands, so no bottle.
		return gun;
	}
	if ( IsDefined( level.bz_laststand_fn ) )
	{
		gun = [[ level.bz_laststand_fn ]]( "weapon_handoff", player, gun );
	}
	player.is_drinking = 1;
	player.bz_drink_raised = undefined;
	player thread roguelite_drink_watch_raise( bottle );
	player GiveWeapon( bottle );
	player SwitchToWeapon( bottle );
	return gun;
}

// The stock drink ends on the bottle's weapon_change_complete: its raise is the drink animation.
roguelite_drink_watch_raise( bottle )
{
	self endon( "disconnect" );
	self endon( "bz_drink_over" );
	level endon( "end_game" );
	for ( ;; )
	{
		self waittill( "weapon_change_complete" );
		if ( self GetCurrentWeapon() == bottle )
		{
			self.bz_drink_raised = true;
			return;
		}
	}
}

roguelite_drink_interrupted( player )
{
	return !IsAlive( player ) || roguelite_is_player_downed( player ) ||
		( IsDefined( player.bz_drink ) && IsDefined( player.bz_drink.interrupted ) );
}

// True once the bottle is drunk; false on a down or death first. A raise that never completes
// (6 s; the first raise takes 2.8 s after the gun's drop) counts as drunk: the player has paid.
roguelite_drink_wait( player )
{
	for ( i = 0; i < 120; i++ )
	{
		wait( 0.05 );
		if ( roguelite_drink_interrupted( player ) )
		{
			return false;
		}
		if ( IsDefined( player.bz_drink_raised ) && player.bz_drink_raised )
		{
			return true;
		}
	}
	return true;
}

// Stock perk_give_bottle_end: unlock the hands, go back to the gun and take the bottle. A downed
// player is in Last Stand with its pistol, so only the bottle is taken.
roguelite_drink_end( player, gun, bottle )
{
	player EnableOffhandWeapons();
	player EnableWeaponCycling();
	player AllowLean( true );
	player AllowAds( true );
	player AllowSprint( true );
	player AllowProne( true );
	player AllowMelee( true );
	if ( !roguelite_is_player_downed( player ) )
	{
		back = roguelite_drink_return_weapon( player, gun );
		if ( back != "none" )
		{
			player SwitchToWeapon( back );
		}
	}
	player TakeWeapon( bottle );
}

// The exact gun the player held (a Wonder Weapon or Mule Kick's third gun included), or the first
// primary when that was no gun (none, Bouncing Betty, a stock animation item) or is gone.
roguelite_drink_return_weapon( player, gun )
{
	if ( IsDefined( gun ) && gun != "" && gun != "none" && gun != "mine_bouncing_betty" && gun != "syrette" &&
		gun != "zombie_knuckle_crack" && gun != "zombie_bowie_flourish" && !IsSubStr( gun, "zombie_perk_bottle_" ) &&
		player HasWeapon( gun ) )
	{
		return gun;
	}
	primaries = player GetWeaponsListPrimaries();
	if ( IsDefined( primaries ) && primaries.size > 0 )
	{
		return primaries[0];
	}
	return "none";
}

// The Stage's perks are saved synchronously after this notify, so apply a drink still in progress now.
roguelite_drink_watch_stage_clear( drink )
{
	self endon( "disconnect" );
	self endon( "bz_drink_over" );
	level waittill( "gauntlet_stage_clear" );
	roguelite_drink_settle( self, drink, !roguelite_drink_interrupted( self ), "stage_clear" );
}

// Applies (drank) or refunds a held drink purchase, once.
roguelite_drink_settle( player, drink, drank, result )
{
	if ( !IsDefined( player.bz_drink ) || player.bz_drink != drink )
	{
		return false;
	}
	player.bz_drink = undefined;
	cost = 0;
	if ( IsDefined( drink.res.cost ) )
	{
		cost = Int( drink.res.cost );
	}
	if ( drank )
	{
		roguelite_drink_grant( player, drink );
		roguelite_apply_purchase( player, drink.category, drink.perk_id, drink.res, drink.weapon );
		if ( !IsDefined( result ) )
		{
			result = "applied";
			roguelite_vend( drink.rack );
		}
	}
	else
	{
		player.score = player.score + cost;
		roguelite_refresh_score_hud( player );
		result = "refunded";
	}
	fields = [];
	fields[0] = kv( "player", player_label( player ) );
	fields[1] = kv( "perk", drink.perk_id );
	fields[2] = kv( "category", drink.category );
	fields[3] = kv( "bottle", drink.bottle );
	fields[4] = kv( "result", result );
	fields[5] = kv( "cost", cost );
	fields[6] = kv( "score", player.score );
	emit( "PERK_DRINK", fields );
	return result == "applied";
}

// ---------------------------------------------------------------------------
// HUD: this map's machines under the Gauntlet badge
// ---------------------------------------------------------------------------

// This map's machines as one line under the Gauntlet badge: "PERK MACHINES: Stamin-Up, Mule Kick, Lucky",
// below the Prep Phase banner. #384: one HUD element, not one per line. Every all-client element counts against each client's
// 31-element cap, and a full kit already fills most of it. Before the map's power (#392) the
// header reads "PERK MACHINES (no power):" and turns back to "PERK MACHINES:" once it is on.
// #407: the list shows only during the Prep Phase (roguelite_list_prep_window), so it is gone before the
// round's own HUD (an Elite, Power-ups, score popups) arrives.
roguelite_list_text( perks, powered )
{
	header = "PERK MACHINES: ";
	if ( !powered )
	{
		header = "PERK MACHINES (no power): ";
	}
	if ( perks.size == 0 )
	{
		return header + "none";
	}
	text = header + roguelite_display_name( perks[0] );
	for ( i = 1; i < perks.size; i++ )
	{
		text = text + ", " + roguelite_display_name( perks[i] );
	}
	return text;
}

roguelite_create_list_hud( perks )
{
	level.gauntlet_rl_list_huds = [];
	hud = NewHudElem();
	hud.alignX = "right";
	hud.alignY = "top";
	hud.horzAlign = "right";
	hud.vertAlign = "top";
	hud.x = -12;
	hud.y = 44;
	hud.foreground = true;
	hud.sort = 5;
	hud.hidewheninmenu = true;
	hud.fontScale = 1.0;
	hud.color = ( 0.95, 0.85, 0.45 );
	hud.alpha = 0.85;
	powered = roguelite_machines_powered();
	hud SetText( roguelite_list_text( perks, powered ) );
	level.gauntlet_rl_list_huds[0] = hud;
	level.gauntlet_rl_list_hud = hud;
	if ( !powered )
	{
		level thread roguelite_watch_list_power( perks );
	}
	level thread roguelite_list_prep_window();
}

// How long the list stays on a Stage with no Prep Phase (the opening Stage starts at round 1): as long as a
// Prep Phase lasts (maps\_gauntlet_rules get_prep_phase_duration).
roguelite_list_no_prep_s()
{
	return 45;
}

// True when this Stage runs a Prep Phase: maps\_gauntlet_mode sets level.gauntlet_stage_info (a field read, no
// cross-file reference) before round 1, with prep_duration 0 on the opening Stage. Undefined (not yet set, or
// no Gauntlet) counts as none.
roguelite_stage_has_prep()
{
	info = level.gauntlet_stage_info;
	return IsDefined( info ) && IsDefined( info.prep_duration ) && Int( info.prep_duration ) > 0;
}

// #407: the list comes down when the Prep Phase ends ("gauntlet_prep_phase_done", maps\_gauntlet_mode), or
// after roguelite_list_no_prep_s() on a Stage without one. Stage Clear, Team Wipe and end_game still take
// it down first (roguelite_watch_hud_cleanup).
roguelite_list_prep_window()
{
	level endon( "end_game" );
	level endon( "gauntlet_rl_list_destroyed" );
	// The Stage's info is set during the map's start-up; wait for it (bounded) before choosing.
	for ( waited = 0; waited < 1200 && !IsDefined( level.gauntlet_stage_info ); waited++ )
	{
		wait( 0.05 );
	}
	reason = "prep_done";
	if ( roguelite_stage_has_prep() )
	{
		level waittill( "gauntlet_prep_phase_done" );
	}
	else
	{
		reason = "no_prep";
		wait( roguelite_list_no_prep_s() );
	}
	if ( !IsDefined( level.gauntlet_rl_list_hud ) )
	{
		return;
	}
	fields = [];
	fields[0] = kv( "event", "list_hidden" );
	fields[1] = kv( "reason", reason );
	emit( "ROGUELITE_LIST", fields );
	// Last: its notify ends this thread.
	roguelite_destroy_list_hud();
}

// Relabels the list once the map's power is on; ends with the list (Stage Clear, Team Wipe).
roguelite_watch_list_power( perks )
{
	level endon( "end_game" );
	level endon( "gauntlet_rl_list_destroyed" );
	while ( !roguelite_machines_powered() )
	{
		wait( 0.25 );
	}
	if ( IsDefined( level.gauntlet_rl_list_hud ) )
	{
		level.gauntlet_rl_list_hud SetText( roguelite_list_text( perks, true ) );
	}
}

roguelite_watch_hud_cleanup( event_name )
{
	level endon( "end_game" );
	// Players can still get buy prompts after the Prep list disappears.
	level waittill( event_name );
	roguelite_destroy_prompts();
	roguelite_destroy_list_hud();
}

// Every player's buy prompt (Stage Clear, Team Wipe, end of game). A later tick only hides an
// undefined prompt, and the match lock keeps it from being made again.
roguelite_destroy_prompts()
{
	if ( IsDefined( level.gauntlet_rl_huds ) )
	{
		for ( i = 0; i < level.gauntlet_rl_huds.size; i++ )
		{
			if ( IsDefined( level.gauntlet_rl_huds[i] ) )
			{
				level.gauntlet_rl_huds[i] Destroy();
			}
		}
	}
	level.gauntlet_rl_huds = [];
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		if ( IsDefined( players[i] ) )
		{
			players[i].gauntlet_rl_prompt = undefined;
			players[i].gauntlet_rl_prompt_text = "";
		}
	}
}

roguelite_destroy_list_hud()
{
	if ( IsDefined( level.gauntlet_rl_list_hud ) )
	{
		for ( i = 0; i < level.gauntlet_rl_list_huds.size; i++ )
		{
			if ( IsDefined( level.gauntlet_rl_list_huds[i] ) )
			{
				level.gauntlet_rl_list_huds[i] Destroy();
			}
		}
		level.gauntlet_rl_list_huds = [];
		level.gauntlet_rl_list_hud = undefined;
		// Notify last: the list window and power watcher end on it.
		level notify( "gauntlet_rl_list_destroyed" );
	}
}

// ---------------------------------------------------------------------------
// Cleanup (end_game, Team Wipe, Stage Transition)
// ---------------------------------------------------------------------------

roguelite_cleanup()
{
	if ( IsDefined( level.gauntlet_rl_entities ) )
	{
		for ( i = 0; i < level.gauntlet_rl_entities.size; i++ )
		{
			if ( IsDefined( level.gauntlet_rl_entities[i] ) )
			{
				level.gauntlet_rl_entities[i] Delete();
			}
		}
	}
	roguelite_destroy_prompts();
	roguelite_destroy_list_hud();
	level.gauntlet_rl_entities = [];
	level.gauntlet_rl_machines = [];
	level.gauntlet_rl_stock = [];
	level.gauntlet_rl_initialized = false;
	level notify( "gauntlet_rl_racks_off" );
}
