// Test-profile in-engine Arrange/Probe agent (TH-T3, #140). Never ships:
// build_mod.py --profile release drops every _bzt_* file and the release test
// seam never references this module.
//
// Transport (S1, #137): the harness writes <AppData>/CoDWaW/main/bzt_next.cfg
//   set bzt_cmd "<verb> <args>"; set bzt_seq <n>; set bzt_nonce "<nonce>"
// and presses F11 (bind F11 "exec bzt_next.cfg"). This agent polls every 0.05 s
// and runs a command only when the nonce changed AND seq is above the last one
// it ran; a nonce change with a stale seq answers BZT|DUP and does nothing.
// Replies go through SetDvar( "bzt_event", ... ) because println is silent in
// retail CoDWaW.exe:
//   BZT|READY|map=...;player=...;t=...
//   BZT|PROBE|seq=<n>;kind=<kind>;...      (probe commands, before the ACK)
//   BZT|ACK|seq=<n>;cmd=<verb>;nonce=<nonce>;t=<ms>;ok=1|0[;err=...][;...]
//
// Closed Arrange vocabulary (host player): ping, teleport x y z [yaw [pitch]],
// Prefix with p0 or p1 to target a specific LAN player by probe index.
// face yaw [pitch], points n, health n, invuln 0|1, give_weapon name,
// spawn_zombie_at x y z, freeze_ai 0|1, set_round n, damage_from_zombie n.
// Read-only Probe vocabulary: probe hud|perks|weapons|world|players|ai.
//
// Arrange never calls production purchase, menu, down, or revive entry points
// (enforced offline by tests/test_bzt_agent.py); real player input (XTest) is
// what exercises those paths. Keep players alive with EnableInvulnerability();
// never zero level.zombie_total or kill every AI (S1: hangs round 2).
//
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach; Int(),
// never Float(); ASCII-only strings; zero FX).

bzt_agent_start_enabled()
{
	if ( GetDvarInt( "bzt_agent" ) != 1 )
	{
		return;
	}
	if ( IsDefined( level.bzt_agent_started ) && level.bzt_agent_started )
	{
		return;
	}
	level.bzt_agent_started = true;
	// A ChangeLevel keeps the last command's dvars: never replay it on the new map.
	level.bzt_last_nonce = GetDvar( "bzt_nonce" );
	level.bzt_last_seq = GetDvarInt( "bzt_seq" );
	level.bzt_ai_frozen = false;
	level thread bzt_agent_poll_loop();
}

bzt_agent_poll_loop()
{
	level endon( "end_game" );

	ready = false;
	for ( ;; )
	{
		if ( !ready )
		{
			ready = bzt_agent_emit_ready();
		}
		else
		{
			bzt_agent_poll_once();
		}
		if ( level.bzt_ai_frozen )
		{
			bzt_agent_apply_freeze();
		}
		wait( 0.05 );
	}
}

bzt_agent_emit_ready()
{
	p = bzt_agent_host();
	if ( !IsDefined( p ) || !IsAlive( p ) )
	{
		return false;
	}
	bzt_agent_emit( "READY", "map=" + bzt_agent_map_name() + ";player=" + bzt_agent_label( p ) + ";seq=" + level.bzt_last_seq + ";t=" + GetTime() );
	return true;
}

// One poll: returns true when a command ran.
bzt_agent_poll_once()
{
	nonce = GetDvar( "bzt_nonce" );
	if ( nonce == "" || nonce == level.bzt_last_nonce )
	{
		return false;
	}
	seq = GetDvarInt( "bzt_seq" );
	cmd = GetDvar( "bzt_cmd" );
	level.bzt_last_nonce = nonce;
	if ( seq <= level.bzt_last_seq )
	{
		bzt_agent_emit( "DUP", "seq=" + seq + ";last=" + level.bzt_last_seq + ";nonce=" + nonce );
		return false;
	}
	level.bzt_last_seq = seq;

	toks = StrTok( cmd, " " );
	verb = "";
	if ( toks.size > 0 )
	{
		verb = ToLower( toks[0] );
	}
	r = bzt_agent_dispatch( seq, verb, toks );

	line = "seq=" + seq + ";cmd=" + verb + ";nonce=" + nonce + ";t=" + GetTime() + ";ok=" + bzt_agent_bool( r.ok );
	if ( r.err != "" )
	{
		line = line + ";err=" + r.err;
	}
	if ( r.detail != "" )
	{
		line = line + ";" + r.detail;
	}
	bzt_agent_emit( "ACK", line );
	return true;
}

bzt_agent_result( ok, err, detail )
{
	r = SpawnStruct();
	r.ok = ok;
	r.err = err;
	r.detail = detail;
	return r;
}

bzt_agent_dispatch( seq, verb, toks )
{
	players = GetPlayers();
	index = 0;
	if ( verb == "p0" || verb == "p1" )
	{
		if ( verb == "p1" )
		{
			index = 1;
		}
		args = [];
		for ( i = 1; i < toks.size; i++ )
		{
			args[args.size] = toks[i];
		}
		if ( args.size == 0 )
		{
			return bzt_agent_result( false, "no_player_command", "" );
		}
		toks = args;
		verb = ToLower( toks[0] );
	}
	p = undefined;
	if ( index < players.size )
	{
		p = players[index];
	}
	if ( verb == "ping" )
	{
		return bzt_agent_result( true, "", "pong=1" );
	}
	if ( verb == "probe" )
	{
		return bzt_agent_probe( seq, toks, p );
	}

	if ( !IsDefined( p ) )
	{
		return bzt_agent_result( false, "no_player", "" );
	}

	if ( verb == "teleport" )
	{
		return bzt_agent_teleport( p, toks );
	}
	if ( verb == "face" )
	{
		return bzt_agent_face( p, toks );
	}
	if ( verb == "points" )
	{
		return bzt_agent_points( p, toks );
	}
	if ( verb == "health" )
	{
		return bzt_agent_health( p, toks );
	}
	if ( verb == "invuln" )
	{
		return bzt_agent_invuln( p, toks );
	}
	if ( verb == "give_weapon" )
	{
		return bzt_agent_give_weapon( p, toks );
	}
	if ( verb == "spawn_zombie_at" )
	{
		return bzt_agent_spawn_zombie_at( toks );
	}
	if ( verb == "freeze_ai" )
	{
		return bzt_agent_freeze_ai( toks );
	}
	if ( verb == "set_round" )
	{
		return bzt_agent_set_round( toks );
	}
	if ( verb == "damage_from_zombie" )
	{
		return bzt_agent_damage_from_zombie( p, toks );
	}
	return bzt_agent_result( false, "unknown_verb", "" );
}

// ---------------------------------------------------------------------------
// Arrange
// ---------------------------------------------------------------------------

bzt_agent_teleport( p, toks )
{
	if ( toks.size < 4 )
	{
		return bzt_agent_result( false, "usage_teleport_x_y_z_yaw_pitch", "" );
	}
	x = Int( toks[1] );
	y = Int( toks[2] );
	z = Int( toks[3] );
	p SetOrigin( ( x, y, z ) );
	detail = "origin=" + x + "," + y + "," + z;
	if ( toks.size >= 5 )
	{
		yaw = Int( toks[4] );
		pitch = 0;
		if ( toks.size >= 6 )
		{
			pitch = Int( toks[5] );
		}
		p SetPlayerAngles( ( pitch, yaw, 0 ) );
		detail = detail + ";yaw=" + yaw + ";pitch=" + pitch;
	}
	return bzt_agent_result( true, "", detail );
}

bzt_agent_face( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_face_yaw_pitch", "" );
	}
	yaw = Int( toks[1] );
	pitch = 0;
	if ( toks.size >= 3 )
	{
		pitch = Int( toks[2] );
	}
	p SetPlayerAngles( ( pitch, yaw, 0 ) );
	return bzt_agent_result( true, "", "yaw=" + yaw + ";pitch=" + pitch );
}

bzt_agent_points( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_points_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 0 )
	{
		return bzt_agent_result( false, "negative_points", "" );
	}
	p.score = n;
	p maps\_zombiemode_score::set_player_score_hud();
	return bzt_agent_result( true, "", "score=" + p.score );
}

bzt_agent_health( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_health_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 1 )
	{
		return bzt_agent_result( false, "health_below_1", "" );
	}
	p.maxhealth = n;
	p.health = n;
	return bzt_agent_result( true, "", "health=" + p.health + ";maxhealth=" + p.maxhealth );
}

bzt_agent_invuln( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_invuln_0_1", "" );
	}
	on = Int( toks[1] ) == 1;
	if ( on )
	{
		p EnableInvulnerability();
	}
	else
	{
		p DisableInvulnerability();
	}
	level.bzt_invuln = on;
	return bzt_agent_result( true, "", "invuln=" + bzt_agent_bool( on ) );
}

bzt_agent_give_weapon( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_give_weapon_name", "" );
	}
	name = ToLower( toks[1] );
	// Only weapons the map already precached: stock zombie weapons or the mod's bz_* clones.
	known = IsDefined( level.zombie_weapons ) && IsDefined( level.zombie_weapons[name] );
	if ( !known && GetSubStr( name, 0, 3 ) != "bz_" )
	{
		return bzt_agent_result( false, "weapon_not_precached", "weapon=" + name );
	}
	p GiveWeapon( name );
	p SwitchToWeapon( name );
	return bzt_agent_result( true, "", "weapon=" + name );
}

// Moves a live zombie to the spot (spawning one from a stock spawner when none is up).
bzt_agent_spawn_zombie_at( toks )
{
	if ( toks.size < 4 )
	{
		return bzt_agent_result( false, "usage_spawn_zombie_at_x_y_z", "" );
	}
	pos = ( Int( toks[1] ), Int( toks[2] ), Int( toks[3] ) );
	z = bzt_agent_first_live_zombie();
	src = "existing";
	if ( !IsDefined( z ) && IsDefined( level.enemy_spawns ) && level.enemy_spawns.size > 0 )
	{
		spawner = level.enemy_spawns[RandomInt( level.enemy_spawns.size )];
		if ( IsDefined( spawner ) )
		{
			z = spawner StalingradSpawn();
			src = "spawned";
			wait( 0.5 );
		}
	}
	if ( !IsDefined( z ) || !IsAlive( z ) )
	{
		return bzt_agent_result( false, "no_zombie", "" );
	}
	z ForceTeleport( pos, ( 0, 0, 0 ) );
	if ( IsDefined( z.bzt_frozen_origin ) )
	{
		z.bzt_frozen_origin = pos;
	}
	return bzt_agent_result( true, "", "src=" + src + ";origin=" + bzt_agent_vec( z.origin ) );
}

bzt_agent_freeze_ai( toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_freeze_ai_0_1", "" );
	}
	on = Int( toks[1] ) == 1;
	level.bzt_ai_frozen = on;
	count = 0;
	ai = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; i < ai.size; i++ )
	{
		z = ai[i];
		if ( !IsDefined( z ) || !IsAlive( z ) )
		{
			continue;
		}
		if ( on )
		{
			bzt_agent_freeze_one( z );
		}
		else if ( IsDefined( z.bzt_saved_rate ) )
		{
			z.moveplaybackrate = z.bzt_saved_rate;
			z.bzt_saved_rate = undefined;
			z.bzt_frozen_origin = undefined;
		}
		count++;
	}
	return bzt_agent_result( true, "", "frozen=" + bzt_agent_bool( on ) + ";ai=" + count );
}

bzt_agent_freeze_one( z )
{
	if ( !IsDefined( z.bzt_saved_rate ) )
	{
		rate = 1;
		if ( IsDefined( z.moveplaybackrate ) )
		{
			rate = z.moveplaybackrate;
		}
		z.bzt_saved_rate = rate;
		z.bzt_frozen_origin = z.origin;
	}
	// Same mechanism as the Cryo Cannon freeze (moveplaybackrate 0.01).
	z.moveplaybackrate = 0.01;
}

// Re-pins frozen zombies (and freezes newly spawned ones) every poll tick.
bzt_agent_apply_freeze()
{
	ai = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; i < ai.size; i++ )
	{
		z = ai[i];
		if ( !IsDefined( z ) || !IsAlive( z ) )
		{
			continue;
		}
		bzt_agent_freeze_one( z );
		if ( IsDefined( z.bzt_frozen_origin ) && Distance( z.origin, z.bzt_frozen_origin ) > 4 )
		{
			z ForceTeleport( z.bzt_frozen_origin, z.angles );
		}
	}
}

// Applies from the next round start (stock reads round_number when a round begins).
bzt_agent_set_round( toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_set_round_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 1 )
	{
		return bzt_agent_result( false, "round_below_1", "" );
	}
	level.round_number = n;
	return bzt_agent_result( true, "", "round=" + level.round_number );
}

// Real engine damage with a live zombie as the attacker (exercises damage callbacks).
bzt_agent_damage_from_zombie( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_damage_from_zombie_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 1 )
	{
		return bzt_agent_result( false, "damage_below_1", "" );
	}
	z = bzt_agent_nearest_live_zombie( p.origin );
	if ( !IsDefined( z ) )
	{
		return bzt_agent_result( false, "no_zombie", "" );
	}
	before = p.health;
	p DoDamage( n, z.origin, z );
	return bzt_agent_result( true, "", "damage=" + n + ";health_before=" + before + ";health_after=" + p.health );
}

// ---------------------------------------------------------------------------
// Probe (read-only)
// ---------------------------------------------------------------------------

bzt_agent_probe( seq, toks, p )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_probe_kind", "" );
	}
	kind = ToLower( toks[1] );
	head = "seq=" + seq + ";kind=" + kind + ";";
	if ( kind == "world" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_world() );
		return bzt_agent_result( true, "", "kind=world" );
	}
	if ( kind == "ai" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_ai() );
		return bzt_agent_result( true, "", "kind=ai" );
	}
	if ( kind == "players" )
	{
		players = GetPlayers();
		for ( i = 0; i < players.size; i++ )
		{
			bzt_agent_emit( "PROBE", head + "index=" + i + ";" + bzt_agent_probe_player( players[i] ) );
		}
		return bzt_agent_result( true, "", "kind=players;count=" + players.size );
	}
	if ( !IsDefined( p ) )
	{
		return bzt_agent_result( false, "no_player", "kind=" + kind );
	}
	if ( kind == "hud" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_hud( p ) );
		return bzt_agent_result( true, "", "kind=hud" );
	}
	if ( kind == "perks" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_perks( p ) );
		return bzt_agent_result( true, "", "kind=perks" );
	}
	if ( kind == "weapons" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_weapons( p ) );
		return bzt_agent_result( true, "", "kind=weapons" );
	}
	return bzt_agent_result( false, "unknown_probe", "kind=" + kind );
}

bzt_agent_probe_hud( p )
{
	prompt = "none";
	if ( IsDefined( p.bz_station_prompt_id ) && p.bz_station_prompt_id != "" )
	{
		prompt = p.bz_station_prompt_id;
	}
	open = IsDefined( p.bz_station_open ) && p.bz_station_open;
	station = "none";
	if ( IsDefined( p.bz_active_station_id ) && p.bz_active_station_id != "" )
	{
		station = p.bz_active_station_id;
	}
	menu = "none";
	if ( IsDefined( p.bz_active_station_menu ) && p.bz_active_station_menu != "" )
	{
		menu = p.bz_active_station_menu;
	}
	prompt_hud = IsDefined( p.bz_station_prompt_hud );
	return "score=" + bzt_agent_int_field( p.score ) + ";round=" + bzt_agent_int_field( level.round_number ) +
		";prompt=" + prompt + ";prompt_hud=" + bzt_agent_bool( prompt_hud ) +
		";station_open=" + bzt_agent_bool( open ) + ";station=" + station + ";menu=" + menu;
}

bzt_agent_probe_perks( p )
{
	cls = "none";
	if ( IsDefined( p.bz_class ) && p.bz_class != "" )
	{
		cls = p.bz_class;
	}
	stock = "";
	stock_ids = [];
	stock_ids[0] = "specialty_armorvest";
	stock_ids[1] = "specialty_quickrevive";
	stock_ids[2] = "specialty_fastreload";
	stock_ids[3] = "specialty_rof";
	for ( i = 0; i < stock_ids.size; i++ )
	{
		if ( p HasPerk( stock_ids[i] ) )
		{
			stock = bzt_agent_csv_add( stock, stock_ids[i] );
		}
	}
	slots = "";
	if ( IsDefined( p.perk_hud ) )
	{
		keys = GetArrayKeys( p.perk_hud );
		for ( i = 0; i < keys.size; i++ )
		{
			icon = p.perk_hud[keys[i]];
			if ( IsDefined( icon ) )
			{
				shader = "stock";
				if ( IsDefined( icon.bz_shader ) )
				{
					shader = icon.bz_shader;
				}
				slots = bzt_agent_csv_add( slots, keys[i] + ":" + shader + ":" + Int( icon.x ) );
			}
		}
	}
	return "class=" + cls + ";t1=" + bzt_agent_true_keys( p.bz_perks ) + ";t2=" + bzt_agent_true_keys( p.bz_perks_t2 ) +
		";apex=" + bzt_agent_true_keys( p.bz_apex_perks ) + ";stock=" + bzt_agent_dash( stock ) +
		";health=" + p.health + ";maxhealth=" + p.maxhealth + ";slots=" + bzt_agent_dash( slots ) +
		";revive_time=" + maps\_bz_hooks::bz_get_revive_time( p, 3.0 );
}

bzt_agent_probe_weapons( p )
{
	list = p GetWeaponsList();
	names = "";
	for ( i = 0; i < list.size; i++ )
	{
		names = bzt_agent_csv_add( names, list[i] );
	}
	current = p GetCurrentWeapon();
	return "current=" + current + ";weapons=" + bzt_agent_dash( names ) + ";count=" + list.size;
}

bzt_agent_probe_world()
{
	ai = GetAiSpeciesArray( "axis", "all" );
	players = GetPlayers();
	total = -1;
	if ( IsDefined( level.zombie_total ) )
	{
		total = level.zombie_total;
	}
	return "map=" + bzt_agent_map_name() + ";round=" + bzt_agent_int_field( level.round_number ) + ";ai=" + ai.size +
		";zombie_total=" + total + ";players=" + players.size + ";frozen=" + bzt_agent_bool( level.bzt_ai_frozen ) +
		";t=" + GetTime();
}

bzt_agent_probe_player( p )
{
	if ( !IsDefined( p ) )
	{
		return "defined=0";
	}
	downed = IsDefined( p.revivetrigger ) || ( IsDefined( p.is_in_laststand ) && p.is_in_laststand );
	return "player=" + bzt_agent_label( p ) + ";origin=" + bzt_agent_vec( p.origin ) + ";yaw=" + Int( p.angles[1] ) +
		";health=" + p.health + ";maxhealth=" + p.maxhealth + ";score=" + bzt_agent_int_field( p.score ) +
		";alive=" + bzt_agent_bool( IsAlive( p ) ) + ";downed=" + bzt_agent_bool( downed ) +
		";revivetrigger=" + bzt_agent_bool( IsDefined( p.revivetrigger ) );
}

bzt_agent_probe_ai()
{
	ai = GetAiSpeciesArray( "axis", "all" );
	out = "count=" + ai.size + ";frozen=" + bzt_agent_bool( level.bzt_ai_frozen );
	listed = 0;
	for ( i = 0; i < ai.size && listed < 4; i++ )
	{
		z = ai[i];
		if ( IsDefined( z ) && IsAlive( z ) )
		{
			out = out + ";z" + listed + "=" + bzt_agent_vec( z.origin ) + "/" + z.health;
			listed++;
		}
	}
	return out;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

bzt_agent_emit( kind, payload )
{
	line = "BZT|" + kind + "|" + payload;
	if ( GetDvar( "bzt_event" ) == "" )
	{
		SetDvar( "bzt_event", "INIT" );
	}
	if ( GetDvar( "bzt_event" ) == line )
	{
		SetDvar( "bzt_event", "RESET" );
	}
	SetDvar( "bzt_event", line );
}

bzt_agent_host()
{
	players = GetPlayers();
	if ( !IsDefined( players ) || players.size < 1 )
	{
		return undefined;
	}
	return players[0];
}

bzt_agent_map_name()
{
	if ( IsDefined( level.script ) )
	{
		return level.script;
	}
	return GetDvar( "mapname" );
}

bzt_agent_label( p )
{
	if ( IsDefined( p.playername ) )
	{
		return p.playername;
	}
	return "p0";
}

bzt_agent_bool( v )
{
	if ( IsDefined( v ) && v )
	{
		return "1";
	}
	return "0";
}

bzt_agent_int_field( v )
{
	if ( !IsDefined( v ) )
	{
		return "-1";
	}
	return "" + Int( v );
}

bzt_agent_vec( v )
{
	return Int( v[0] ) + "," + Int( v[1] ) + "," + Int( v[2] );
}

bzt_agent_csv_add( csv, item )
{
	if ( csv == "" )
	{
		return item;
	}
	return csv + "," + item;
}

bzt_agent_dash( csv )
{
	if ( csv == "" )
	{
		return "-";
	}
	return csv;
}

bzt_agent_true_keys( arr )
{
	if ( !IsDefined( arr ) )
	{
		return "-";
	}
	keys = GetArrayKeys( arr );
	out = "";
	for ( i = 0; i < keys.size; i++ )
	{
		if ( IsDefined( arr[keys[i]] ) && arr[keys[i]] )
		{
			out = bzt_agent_csv_add( out, keys[i] );
		}
	}
	return bzt_agent_dash( out );
}

bzt_agent_first_live_zombie()
{
	ai = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; i < ai.size; i++ )
	{
		if ( IsDefined( ai[i] ) && IsAlive( ai[i] ) )
		{
			return ai[i];
		}
	}
	return undefined;
}

bzt_agent_nearest_live_zombie( origin )
{
	ai = GetAiSpeciesArray( "axis", "all" );
	best = undefined;
	best_d = 0;
	for ( i = 0; i < ai.size; i++ )
	{
		z = ai[i];
		if ( !IsDefined( z ) || !IsAlive( z ) )
		{
			continue;
		}
		d = Distance( origin, z.origin );
		if ( !IsDefined( best ) || d < best_d )
		{
			best = z;
			best_d = d;
		}
	}
	return best;
}
