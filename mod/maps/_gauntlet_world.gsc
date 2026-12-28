// Map World State carryover for Gauntlet Runs (#128, Gauntlet ADR-0002).
//
// What players bought open on a Stock Map stays open when a later Cycle revisits it: purchased
// doors, purchased debris, and the power switch. Per map, for the whole Run.
//
// Ledger dvar "gauntlet_world_state" (host only, next to the other Run dvars):
//   <slug>:<power>:<key>,<key>;<slug>:<power>:<key>
//   slug  prototype | asylum | sumpf | factory      power  0 | 1
//   key   "<x>/<y>" of the bought trigger's origin, rounded. Unique per map in the stock entity
//         data (tests/fixtures/stock_map_entities.json). Never an entity number.
//   Keys keep purchase order, because stock zone threads care about it (Shi No Numa).
// The WaW dvar cap is 1024 characters. All 49 stock triggers on all four maps fit in under 512.
//
// Opening is always the stock routine. scripts/build_mod.py inject_world_state_hooks() patches each
// map's stock blocker scripts so a trigger flagged gauntlet_world_replay skips the use-button,
// revive, player and cost checks, the charge, and the purchase sound. Everything else (movement,
// paths, spawners, flags, zones, trigger removal) is the untouched stock code.
//
// Outside a Gauntlet Run nothing here starts: no thread, no level field, no dvar write.

world_slugs()
{
	slugs = [];
	slugs[0] = "prototype";
	slugs[1] = "asylum";
	slugs[2] = "sumpf";
	slugs[3] = "factory";
	return slugs;
}

world_slug( map_name )
{
	slugs = world_slugs();
	for ( i = 0; i < slugs.size; i++ )
	{
		if ( map_name == "nazi_zombie_" + slugs[i] )
		{
			return slugs[i];
		}
	}
	return "";
}

world_round( value )
{
	if ( value < 0 )
	{
		return 0 - Int( 0.5 - value );
	}
	return Int( value + 0.5 );
}

// Stock trigger_off() only lowers z, so x/y stay stable for the whole Stage.
world_key( trig )
{
	return "" + world_round( trig.origin[0] ) + "/" + world_round( trig.origin[1] );
}

world_is_int_token( token )
{
	digits = "0123456789";
	start = 0;
	if ( token.size > 0 && GetSubStr( token, 0, 1 ) == "-" )
	{
		start = 1;
	}
	if ( token.size <= start || token.size > start + 6 )
	{
		return false;
	}
	for ( i = start; i < token.size; i++ )
	{
		if ( !IsSubStr( digits, GetSubStr( token, i, i + 1 ) ) )
		{
			return false;
		}
	}
	return true;
}

world_is_key( token )
{
	parts = StrTok( token, "/" );
	if ( parts.size != 2 )
	{
		return false;
	}
	if ( parts[0] + "/" + parts[1] != token )
	{
		return false;
	}
	return world_is_int_token( parts[0] ) && world_is_int_token( parts[1] );
}

world_has_key( keys, key )
{
	for ( i = 0; i < keys.size; i++ )
	{
		if ( keys[i] == key )
		{
			return true;
		}
	}
	return false;
}

// Saved state of one map. Unset or malformed parts read as the stock closed sandbox.
world_load( map_name )
{
	entry = SpawnStruct();
	entry.power = false;
	entry.keys = [];

	slug = world_slug( map_name );
	if ( slug == "" )
	{
		return entry;
	}

	maps_saved = StrTok( GetDvar( "gauntlet_world_state" ), ";" );
	for ( i = 0; i < maps_saved.size; i++ )
	{
		parts = StrTok( maps_saved[i], ":" );
		if ( parts.size < 2 || parts[0] != slug )
		{
			continue;
		}
		entry.power = ( parts[1] == "1" );
		if ( parts.size < 3 )
		{
			return entry;
		}
		tokens = StrTok( parts[2], "," );
		keys = [];
		for ( k = 0; k < tokens.size; k++ )
		{
			if ( world_is_key( tokens[k] ) && !world_has_key( keys, tokens[k] ) )
			{
				keys[keys.size] = tokens[k];
			}
		}
		entry.keys = keys;
		return entry;
	}
	return entry;
}

world_encode_entry( slug, entry )
{
	if ( !entry.power && entry.keys.size == 0 )
	{
		return "";
	}
	text = slug + ":0:";
	if ( entry.power )
	{
		text = slug + ":1:";
	}
	for ( i = 0; i < entry.keys.size; i++ )
	{
		if ( i > 0 )
		{
			text = text + ",";
		}
		text = text + entry.keys[i];
	}
	return text;
}

// Rewrites the ledger with this map's entry. Refuses a value the engine would cut short.
world_save( map_name, entry )
{
	// Stage Clear already saved the squad's points. Stock triggers still run
	// during the banner, so a later purchase would carry over for free.
	if ( GetDvarInt( "gauntlet_pending_transition" ) == 1 )
	{
		return false;
	}

	slugs = world_slugs();
	slug = world_slug( map_name );
	text = "";
	for ( i = 0; i < slugs.size; i++ )
	{
		part_entry = entry;
		if ( slugs[i] != slug )
		{
			part_entry = world_load( "nazi_zombie_" + slugs[i] );
		}
		part = world_encode_entry( slugs[i], part_entry );
		if ( part == "" )
		{
			continue;
		}
		if ( text != "" )
		{
			text = text + ";";
		}
		text = text + part;
	}

	if ( text.size > 1000 )
	{
		world_emit( "WORLD_STATE_SKIPPED", "map=" + map_name + ";reason=ledger_full" );
		return false;
	}
	SetDvar( "gauntlet_world_state", text );
	return true;
}

world_add_key( map_name, key )
{
	if ( world_slug( map_name ) == "" )
	{
		return false;
	}
	entry = world_load( map_name );
	keys = entry.keys;
	if ( world_has_key( keys, key ) )
	{
		return false;
	}
	keys[keys.size] = key;
	entry.keys = keys;
	return world_save( map_name, entry );
}

world_set_power( map_name )
{
	if ( world_slug( map_name ) == "" )
	{
		return false;
	}
	entry = world_load( map_name );
	if ( entry.power )
	{
		return false;
	}
	entry.power = true;
	return world_save( map_name, entry );
}

// The module's one cross-file reference.
world_emit( event_type, payload )
{
	maps\_gauntlet_log::emit( event_type, payload );
}

// ---- Capture ----------------------------------------------------------------------------------

// level.gauntlet_world_open_func, called by the hooked stock routine when a player opens a blocker.
// Der Riese stock opens a door for an invalid player too, unpaid: that opening is recorded as well.
world_record_open( trig )
{
	// A Team Wipe or Run Reset ends the Run before the Stage ends: nothing may re-seed the ledger.
	if ( GetDvarInt( "gauntlet_active" ) != 1 || !IsDefined( level.gauntlet_world_map ) )
	{
		return;
	}
	key = world_key( trig );
	if ( world_add_key( level.gauntlet_world_map, key ) )
	{
		world_emit( "WORLD_STATE_CAPTURE", "map=" + level.gauntlet_world_map + ";kind=" + trig.targetname + ";key=" + key );
	}
}

world_record_power( map_name )
{
	if ( GetDvarInt( "gauntlet_active" ) != 1 )
	{
		return;
	}
	if ( world_set_power( map_name ) )
	{
		world_emit( "WORLD_STATE_CAPTURE", "map=" + map_name + ";kind=power;key=power" );
	}
}

// Stock level flag set by the map's power switch. Nacht and Shi No Numa have no switch.
world_power_flag( map_name )
{
	if ( map_name == "nazi_zombie_asylum" )
	{
		return "electric_switch_used";
	}
	if ( map_name == "nazi_zombie_factory" )
	{
		return "electricity_on";
	}
	return "";
}

world_flag_exists( name )
{
	return IsDefined( level.flag ) && IsDefined( level.flag[name] );
}

world_watch_power( map_name )
{
	level endon( "end_game" );

	name = world_power_flag( map_name );
	if ( name == "" )
	{
		return;
	}
	for ( waited = 0; waited < 600 && !world_flag_exists( name ); waited++ )
	{
		wait( 0.05 );
	}
	if ( !world_flag_exists( name ) )
	{
		return;
	}
	while ( !level.flag[name] )
	{
		level waittill( name );
	}
	world_record_power( map_name );
}

// ---- Replay -----------------------------------------------------------------------------------

// Once per Stage from on_stage_init(), after the Run is known to be valid on this map.
world_stage_init( map_name )
{
	level.gauntlet_world_map = map_name;
	level.gauntlet_world_open_func = ::world_record_open;
	level.gauntlet_world_replaying = false;

	entry = world_load( map_name );
	if ( entry.power || entry.keys.size > 0 )
	{
		// on_stage_ready() holds the Prep Phase and round_think() until this clears.
		level.gauntlet_world_replaying = true;
		level thread world_run_replay( map_name );
	}
	level thread world_watch_power( map_name );
}

// The stock map main() keeps initializing (power switch, zones, door monitors) after
// _zombiemode::main() returns, so replay waits until the state it drives exists.
world_map_ready( map_name )
{
	if ( map_name == "nazi_zombie_asylum" )
	{
		return world_flag_exists( "electric_switch_used" );
	}
	if ( map_name == "nazi_zombie_sumpf" )
	{
		return IsDefined( level.open_chest_location );
	}
	if ( map_name == "nazi_zombie_factory" )
	{
		return IsDefined( level.zones ) && world_flag_exists( "electricity_on" );
	}
	return true;
}

world_run_replay( map_name )
{
	level endon( "end_game" );

	for ( waited = 0; waited < 200 && !world_map_ready( map_name ); waited++ )
	{
		wait( 0.05 );
	}
	if ( !world_map_ready( map_name ) )
	{
		world_emit( "WORLD_STATE_SKIPPED", "map=" + map_name + ";reason=map_not_ready" );
		level.gauntlet_world_replaying = false;
		return;
	}

	// Shi No Numa area threads start listening 3 s into the Stage. Der Riese bridge_init() raises the
	// bridge for 1 s, and power lowering it sooner would leave it at a wrong angle. Elsewhere let
	// main() finish.
	settle = 0.5;
	if ( map_name == "nazi_zombie_factory" )
	{
		settle = 1.5;
	}
	if ( map_name == "nazi_zombie_sumpf" )
	{
		settle = 3.5;
	}
	wait( settle );

	world_replay_saved( map_name );
	level.gauntlet_world_replaying = false;
}

world_replay_saved( map_name )
{
	entry = world_load( map_name );
	found = [];
	targets = [];
	groups = [];
	missing = 0;
	unhooked = 0;
	opened = 0;

	// Resolve every trigger first: opening one side of a door removes the far-side trigger too.
	for ( i = 0; i < entry.keys.size; i++ )
	{
		trig = world_find_blocker( entry.keys[i] );
		if ( !IsDefined( trig ) )
		{
			missing++;
		}
		else if ( !IsDefined( trig.gauntlet_world_hooked ) )
		{
			unhooked++;
		}
		else
		{
			found[found.size] = trig;
			targets[targets.size] = trig.target;
		}
	}

	for ( i = 0; i < found.size; i++ )
	{
		if ( world_has_key( groups, targets[i] ) )
		{
			continue;
		}
		groups[groups.size] = targets[i];
		if ( !IsDefined( found[i] ) || IsDefined( found[i].gauntlet_world_replay ) )
		{
			continue;
		}
		found[i].gauntlet_world_replay = true;
		found[i] notify( "trigger" );
		opened++;
		// One group at a time: stock door counters and zone threads run between openings.
		wait( 0.25 );
	}

	power = 0;
	if ( entry.power )
	{
		power = world_replay_power( map_name );
	}

	if ( unhooked > 0 )
	{
		world_emit( "WORLD_STATE_SKIPPED", "map=" + map_name + ";reason=blockers_unhooked" );
	}
	world_emit( "WORLD_STATE_REPLAY", "map=" + map_name + ";saved=" + entry.keys.size + ";opened=" + opened + ";missing=" + missing + ";power=" + power );
}

world_blocker_names()
{
	names = [];
	names[0] = "zombie_door";
	names[1] = "zombie_debris";
	names[2] = "zombie_double_door";
	return names;
}

// Electric doors are never replayed as purchases: the power flag opens them.
world_find_blocker( key )
{
	names = world_blocker_names();
	for ( n = 0; n < names.size; n++ )
	{
		trigs = GetEntArray( names[n], "targetname" );
		for ( i = 0; i < trigs.size; i++ )
		{
			if ( IsDefined( trigs[i].script_noteworthy ) && trigs[i].script_noteworthy == "electric_door" )
			{
				continue;
			}
			if ( IsDefined( trigs[i].target ) && world_key( trigs[i] ) == key )
			{
				return trigs[i];
			}
		}
	}
	return undefined;
}

// Flips the stock switch so the stock power thread runs end to end.
world_replay_power( map_name )
{
	name = world_power_flag( map_name );
	if ( name == "" || !world_flag_exists( name ) || level.flag[name] )
	{
		return 0;
	}
	switch_name = "use_power_switch";
	if ( map_name == "nazi_zombie_asylum" )
	{
		switch_name = "use_master_switch";
	}
	switch_trig = GetEnt( switch_name, "targetname" );
	if ( !IsDefined( switch_trig ) )
	{
		return 0;
	}

	// Der Riese electric doors share door_think's opening branch and its purchase sound.
	doors = GetEntArray( "zombie_door", "targetname" );
	for ( i = 0; i < doors.size; i++ )
	{
		if ( IsDefined( doors[i].script_noteworthy ) && doors[i].script_noteworthy == "electric_door" )
		{
			doors[i].gauntlet_world_replay = true;
		}
	}
	switch_trig notify( "trigger" );

	// Der Riese sets electricity_on first, then waits for network frames
	// between perk and Pack-a-Punch notifications before deleting the trigger.
	// Bound the wait in case the stock thread or a client stops responding.
	for ( waited = 0; waited < 100 && IsDefined( switch_trig ); waited++ )
	{
		wait( 0.05 );
	}
	if ( !level.flag[name] )
	{
		return 0;
	}
	if ( map_name == "nazi_zombie_asylum" )
	{
		// Verruckt deletes the trigger first. Perks activate after the 0.3 s rotation.
		wait( 0.35 );
	}
	return 1;
}
