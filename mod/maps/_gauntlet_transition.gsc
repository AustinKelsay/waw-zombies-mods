// Co-op session latch and lobby handoff for Zombie Gauntlet Stage Transitions (#130, ADR-0001).
//
// Every Gauntlet level exit (Stage Clear, Team Wipe, fresh-Run redirect) decides its branch
// and queues the next map here, and logs TRANSITION_PATH first so a console.log proves which
// branch ran. Stock coopGame() reads only the host's systemlink / onlinegame dvars (and
// splitscreen), never the player count.
//
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach).

// Called once at Stage start. Session dvars that change later cannot turn a co-op Stage solo.
latch_session_mode()
{
	// Stock _cooplogic::init() only initializes an undefined game["state"].
	// A restart/continuation must not inherit the previous map's postgame guard.
	if ( IsDefined( game["state"] ) && game["state"] == "postgame" )
	{
		game["state"] = "playing";
	}
	SetDvar( "gauntlet_lobby_arrival", "idle" );
	level.gauntlet_coop_latched = maps\_gauntlet_mode::is_coop_session();
	maps\_gauntlet_log::emit( "SESSION_MODE", "coop=" + flag_str( level.gauntlet_coop_latched ) + ";" + session_fields() + ";map=" + maps\_gauntlet_mode::get_current_map_name() );

	// Register the readout dvars empty on each client, so the value pushed at the handoff
	// is a logged change in that client's console.log and never a previous Stage's text.
	sync_client_handoff( "", "", "" );
}

is_latched_coop()
{
	return IsDefined( level.gauntlet_coop_latched ) && level.gauntlet_coop_latched;
}

use_coop_path()
{
	return is_latched_coop() || maps\_gauntlet_mode::is_coop_session();
}

flag_str( value )
{
	if ( value )
	{
		return "1";
	}
	return "0";
}

session_fields()
{
	players = GetPlayers();
	return "systemlink=" + GetDvar( "systemlink" ) + ";onlinegame=" + GetDvar( "onlinegame" ) + ";players=" + players.size;
}

log_path( path, branch, next_map )
{
	maps\_gauntlet_log::emit( "TRANSITION_PATH", "path=" + path + ";branch=" + branch + ";latched=" + flag_str( is_latched_coop() ) + ";live=" + flag_str( maps\_gauntlet_mode::is_coop_session() ) + ";" + session_fields() + ";next_map=" + next_map );
}

// Copies the host's lobby readout to every client. Host SetDvar() values are not replicated.
// Call it before the Stage Clear banner / Run Summary wait: client commands need server
// frames to arrive. Deliberately excludes gauntlet_enabled / gauntlet_pending_transition and
// Run state, so nothing a client later hosts or joins inherits a mode gate.
push_client_handoff()
{
	sync_client_handoff( GetDvar( "gauntlet_next_map" ), GetDvar( "gauntlet_next_display" ), GetDvar( "gauntlet_lobby_status" ) );
}

sync_client_handoff( next_map, next_display, status )
{
	if ( !use_coop_path() )
	{
		return;
	}

	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		if ( !IsDefined( players[i] ) )
		{
			continue;
		}
		// The host's own client shares the server's dvars, which set_lobby_handoff_dvars() owns.
		if ( players[i] GetEntityNumber() == 0 )
		{
			continue;
		}
		players[i] SetClientDvar( "gauntlet_next_map", next_map );
		players[i] SetClientDvar( "gauntlet_next_display", next_display );
		players[i] SetClientDvar( "gauntlet_lobby_status", status );
	}
}

// Real parties default to the stock lobby hand-back (#130). Retain the
// explicit host map override for diagnosing engines that cannot return to
// their lobby. A partyless session cannot hand back at all: exitLevel()
// forces map_restart instead of advancing.
stage_handoff( next_map )
{
	if ( switch_map_package( next_map ) )
	{
		return;
	}

	method = ToLower( GetDvar( "gauntlet_coop_transition" ) );
	if ( method == "" )
	{
		method = "unset";
	}
	else if ( method != "map" && method != "lobby" )
	{
		method = "unknown";
	}
	chosen = "lobby";
	reason = "real_party_default";
	if ( GetDvarInt( "systemlink" ) == 0 && GetDvarInt( "onlinegame" ) == 0 )
	{
		chosen = "map";
		reason = "partyless";
	}
	else if ( method == "map" )
	{
		chosen = "map";
		reason = "explicit_override";
	}

	branch = "coop_lobby";
	if ( chosen == "map" )
	{
		branch = "coop_changelevel";
	}
	log_path( "stage_clear", branch, next_map );
	maps\_gauntlet_log::emit( "TRANSITION_POLICY", "requested=" + method + ";chosen=" + chosen + ";reason=" + reason );

	if ( chosen == "map" )
	{
		SetDvar( "gauntlet_lobby_arrival", "idle" );
		ChangeLevel( next_map, false );
		return;
	}
	prepare_stage_lobby_handoff( next_map );
	exit_level_and_queue( "stage_clear", next_map );
}

// Follow the safe subset of stock _cooplogic::endGame(): mark postgame, close
// menus and freeze every player, settle reliable commands, then intermission.
// Do not call the campaign score/bonus wait or notify stock end_game again:
// Gauntlet has already captured its ledger and destroyed its Stage Clear banner.
prepare_stage_lobby_handoff( next_map )
{
	game["state"] = "postgame";
	level.gameEndTime = GetTime();
	level.gameEnded = true;
	level.inGracePeriod = false;

	maps\_gauntlet_log::emit( "LOBBY_HANDOFF", "path=stage_clear;step=closing_menus;next_map=" + next_map );
	stations_closed = maps\_bz_gauntlet_bridge::close_all_bz_station_menus();
	maps\_gauntlet_hud::destroy_gauntlet_hud( "coop_handoff" );

	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		if ( IsDefined( players[i] ) )
		{
			players[i] CloseMenu();
			players[i] CloseInGameMenu();
			players[i] FreezeControls( true );
		}
	}
	maps\_gauntlet_log::emit( "LOBBY_HANDOFF", "path=stage_clear;step=players_frozen;players=" + players.size + ";stations_closed=" + stations_closed + ";next_map=" + next_map );
	// A guest who reconnected during the banner missed the first push.
	// Refresh the current roster while reliable commands still have time to arrive.
	push_client_handoff();
	wait( 1.0 );
	level.intermission = true;

	// As stock endGame does, regain the roster after the wait.
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		if ( IsDefined( players[i] ) )
		{
			players[i] CloseMenu();
			players[i] CloseInGameMenu();
		}
	}
	SetDvar( "gauntlet_lobby_arrival", "awaiting" );
	maps\_gauntlet_log::emit( "LOBBY_HANDOFF", "path=stage_clear;step=settled;players=" + players.size + ";next_map=" + next_map );
}

// Returns the party to the Co-op lobby with next_map queued. Never calls ChangeLevel() (ADR-0001)
// and never SetDvar( "ui_mapname" ) (WaW 1.7 forbids it from GSC).
exit_to_lobby( path, next_map )
{
	log_path( path, "coop_lobby", next_map );
	exit_level_and_queue( path, next_map );
}

exit_level_and_queue( path, next_map )
{
	maps\_gauntlet_log::emit( "LOBBY_HANDOFF", "path=" + path + ";step=exit_level;next_map=" + next_map );
	exitLevel( false );
	maps\_gauntlet_log::emit( "LOBBY_HANDOFF", "path=" + path + ";step=exit_returned;next_map=" + next_map );
	// Stock _endmission.gsc queues the map exactly once, after exitLevel().
	SetUINextLevel( next_map );
	maps\_gauntlet_log::emit( "LOBBY_HANDOFF", "path=" + path + ";step=next_level_queued;next_map=" + next_map );
}

exit_solo( path )
{
	log_path( path, "solo_exit", "" );
	exitLevel( false );
}

emit_package_field( event_type, key, value )
{
	maps\_gauntlet_log::emit( event_type, key + "=" + value );
}

// UGX overrides stock scripts and fills the sound pool. The local launcher
// changes the mounted files on the boundary, then restores only the Run.
switch_map_package( next_map )
{
	if ( GetDvarInt( "bz_kino_managed" ) != 1 || GetDvarInt( "bz_kino_installed" ) != 1 )
	{
		return false;
	}
	current_map = maps\_gauntlet_mode::get_current_map_name();
	if ( ( current_map == "kinodertoten" ) == ( next_map == "kinodertoten" ) )
	{
		return false;
	}
	players = GetPlayers();
	if ( GetDvarInt( "bz_kino_coop_coord" ) != 1 &&
		( players.size != 1 || GetDvarInt( "onlinegame" ) || GetDvarInt( "systemlink" ) || is_latched_coop() ) )
	{
		return false;
	}
	// GetPlayers order can change after disconnects. Only quit the local client.
	host = undefined;
	for ( i = 0; i < players.size; i++ )
	{
		if ( players[i] GetEntityNumber() == 0 )
		{
			host = players[i];
		}
	}
	if ( !IsDefined( host ) )
	{
		return false;
	}
	keys = StrTok( "active,run_id,cycle,stage,current_map,announced_map,start_round,target_round,total_rounds,pending_transition,player_points,player_perks,bz_perm,bz_perks,bz_weapons,bz_gear,bz_companions,disconnected_players,spectators,world_state,roguelite_last,directive_last,boons,bounty_last,roguelite,excl_prototype,excl_asylum,excl_sumpf,excl_factory,excl_kino", "," );
	maps\_gauntlet_log::emit( "KINO_SAVE", "begin" );
	for ( i = 0; i < keys.size; i++ )
	{
		value = GetDvar( "gauntlet_" + keys[i] );
		// Leave room for the event and console prefixes on long ledgers.
		if ( value.size > 900 )
		{
			emit_package_field( "KINO_PART", keys[i], GetSubStr( value, 0, 900 ) );
			value = GetSubStr( value, 900 );
		}
		emit_package_field( "KINO_FIELD", keys[i], value );
	}
	maps\_gauntlet_log::emit( "KINO_SWITCH", next_map );
	host openMenu( "bz_kino_switch" );
	return true;
}
