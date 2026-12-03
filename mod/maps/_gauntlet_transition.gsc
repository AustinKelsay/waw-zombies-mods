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

// How a co-op Stage Clear reaches the next Stage (#130). "map" (default): the host changes the map in
// place, so every connected player follows the server to the next map, including a friend who joined
// with /connect over the internet. "lobby": the stock co-op hand-back to the System Link lobby with the
// next map queued, which drops a /connect player to the main menu. The host can switch it from the
// console: set gauntlet_coop_transition lobby
get_coop_transition_method()
{
	method = ToLower( GetDvar( "gauntlet_coop_transition" ) );
	if ( method == "lobby" )
	{
		return "lobby";
	}
	return "map";
}

// Co-op Stage Clear with the "map" method: the server loads next_map with every connected player.
change_map_in_place( path, next_map )
{
	log_path( path, "coop_changelevel", next_map );
	ChangeLevel( next_map, false );
}

// Returns the party to the Co-op lobby with next_map queued. Never calls ChangeLevel() (ADR-0001)
// and never SetDvar( "ui_mapname" ) (WaW 1.7 forbids it from GSC).
exit_to_lobby( path, next_map )
{
	log_path( path, "coop_lobby", next_map );
	SetUINextLevel( next_map );
	exitLevel( false );
	// Stock _endmission.gsc queues the map after exitLevel(), so repeat it in that order.
	SetUINextLevel( next_map );
}

exit_solo( path )
{
	log_path( path, "solo_exit", "" );
	exitLevel( false );
}
