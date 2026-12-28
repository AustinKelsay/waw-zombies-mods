// Run-long, per-player upgrades. The host owns the draw, credit count and
// selected cards. A leading 0 keeps empty lists intact through StrTok.
boon_load( key )
{
	b = SpawnStruct();
	b.key = key;
	b.last_stage = 0;
	b.pending = 0;
	b.owned = "0";
	b.offer = "0";
	raw = maps\_bz_gauntlet_bridge::get_dvar_entry( "gauntlet_boons", key );
	if ( raw == "" )
	{
		return b;
	}
	parts = StrTok( raw, "|" );
	if ( parts.size != 4 || parts[2].size > 7 || parts[3].size > 4 ||
		parts[2][0] != "0" || parts[3][0] != "0" )
	{
		return b;
	}
	cards = parts[2] + parts[3];
	seen = "";
	for ( i = 0; i < cards.size; i++ )
	{
		if ( i == 0 || i == parts[2].size )
		{
			continue;
		}
		if ( !IsSubStr( "DSAHET", cards[i] ) || IsSubStr( seen, cards[i] ) )
		{
			return b;
		}
		seen = seen + cards[i];
	}
	if ( Int( parts[1] ) < 0 || Int( parts[1] ) + parts[2].size > 7 ||
		Int( parts[0] ) < Int( parts[1] ) + parts[2].size - 1 || ( Int( parts[1] ) == 0 && parts[3] != "0" ) )
	{
		return b;
	}
	b.last_stage = Int( parts[0] );
	b.pending = Int( parts[1] );
	b.owned = parts[2];
	b.offer = parts[3];
	return b;
}

boon_save( b, action )
{
	value = "" + b.last_stage + "|" + b.pending + "|" + b.owned + "|" + b.offer;
	if ( !maps\_bz_gauntlet_bridge::upsert_dvar_entry( "gauntlet_boons", b.key, value ) )
	{
		return false;
	}
	maps\_gauntlet_log::emit( "BOON", "player=" + b.key + ";event=" + action + ";stage=" + b.last_stage +
		";pending=" + b.pending + ";owned=" + b.owned + ";offer=" + b.offer );
	return true;
}

boon_earn( key )
{
	if ( !IsDefined( level.gauntlet_state ) || GetDvarInt( "gauntlet_roguelite" ) != 1 )
	{
		return;
	}
	b = boon_load( key );
	if ( b.last_stage >= level.gauntlet_state.stage || b.pending + b.owned.size >= 7 )
	{
		return;
	}
	b.last_stage = level.gauntlet_state.stage;
	b.pending++;
	boon_save( b, "earned" );
}

boon_draw( b )
{
	deck = "DSAHET";
	pool = [];
	for ( i = 0; i < deck.size; i++ )
	{
		if ( !IsSubStr( b.owned, deck[i] ) )
		{
			pool[pool.size] = deck[i];
		}
	}
	for ( n = pool.size; n > 0 && b.offer.size < 4; n-- )
	{
		index = RandomInt( n );
		b.offer = b.offer + pool[index];
		pool[index] = pool[n - 1];
	}
}

boon_label( card )
{
	if ( card == "D" )
		return "Deadeye     10 percent more headshot damage";
	if ( card == "S" )
		return "Sprinter     Move 10 percent faster";
	if ( card == "A" )
		return "Scavenger     Carry 20 percent more reserve ammo";
	if ( card == "H" )
		return "Survivor     10 percent more maximum health";
	if ( card == "E" )
		return "Engineer     Your traps cool down in 25 percent less time";
	return "Tycoon     Earn 10 percent more points";
}

boon_apply( player, b )
{
	player.gauntlet_boons = b.owned;
	if ( IsSubStr( b.owned, "S" ) )
	{
		maps\_bz_hooks::bz_recompute_player_speed( player );
	}
	if ( IsSubStr( b.owned, "H" ) )
	{
		maps\_bz_hooks::bz_recompute_player_max_health( player );
	}
}

boon_restore( player, key )
{
	if ( GetDvarInt( "gauntlet_roguelite" ) != 1 )
	{
		return;
	}
	player.gauntlet_boon_key = key;
	b = boon_load( key );
	boon_apply( player, b );
	if ( IsDefined( level.gauntlet_boon_prep ) && level.gauntlet_boon_prep )
	{
		boon_queue( player );
	}
}

boon_queue( player )
{
	if ( !IsDefined( player.gauntlet_boon_key ) || IsDefined( player.gauntlet_boon_queued ) ||
		IsDefined( level.gauntlet_boon_spent[player.gauntlet_boon_key] ) )
	{
		return;
	}
	b = boon_load( player.gauntlet_boon_key );
	if ( b.pending > 0 )
	{
		player.gauntlet_boon_queued = true;
		player thread boon_show();
	}
}

// Spectators and players in Last Stand can still have positive health.
boon_player_unavailable( player )
{
	return !IsAlive( player ) ||
		( IsDefined( player.sessionstate ) && player.sessionstate != "playing" ) ||
		( IsDefined( player.is_zombie ) && player.is_zombie ) ||
		IsDefined( player.revivetrigger ) || IsDefined( player.reviveProgressBar ) ||
		( IsDefined( player.is_in_laststand ) && player.is_in_laststand ) ||
		( IsDefined( player.in_last_stand ) && player.in_last_stand ) ||
		( IsDefined( player.bz_is_downed ) && player.bz_is_downed );
}

boon_wait_for_menu( player )
{
	while ( IsDefined( level.coop_held ) || ( IsDefined( player.coop_menu ) && player.coop_menu ) ||
		boon_player_unavailable( player ) || ( IsDefined( player.bz_station_open ) && player.bz_station_open ) ||
		IsDefined( player.bz_drink ) || ( IsDefined( player.bz_build_parity_pending ) && player.bz_build_parity_pending ) )
	{
		wait( 0.25 );
	}
}

boon_show()
{
	self endon( "disconnect" );
	level endon( "end_game" );
	level endon( "gauntlet_prep_phase_done" );

	// Let the build handshake finish and never replace an open Station.
	wait( 2.5 );
	boon_wait_for_menu( self );
	b = boon_load( self.gauntlet_boon_key );
	if ( b.pending < 1 )
	{
		return;
	}
	if ( b.offer == "0" )
	{
		boon_draw( b );
	}
	if ( !boon_save( b, "offer" ) )
	{
		return;
	}
	for ( i = 1; i < b.offer.size; i++ )
	{
		self SetClientDvar( "ui_gb_" + i, boon_label( b.offer[i] ) );
	}
	self SetClientDvar( "ui_gb_count", b.offer.size - 1 );
	wait( 0.1 );
	// A Station can open while the labels reach the client. This is the only
	// queued offer this Prep, so wait for the purchase to finish or Prep to end.
	boon_wait_for_menu( self );
	self.gauntlet_boon_open = b.offer;
	self openMenu( "gauntlet_boons" );
}

boon_response( player, response )
{
	if ( !IsDefined( level.gauntlet_boon_prep ) || !level.gauntlet_boon_prep || !IsDefined( player.gauntlet_boon_open ) )
	{
		return false;
	}
	if ( response == "boon_later" )
	{
		player.gauntlet_boon_open = undefined;
		return true;
	}
	b = boon_load( player.gauntlet_boon_key );
	if ( b.pending <= 0 || b.offer != player.gauntlet_boon_open || IsDefined( level.gauntlet_boon_spent[b.key] ) )
	{
		return false;
	}
	for ( i = 1; i < b.offer.size; i++ )
	{
		if ( response == "boon_" + i )
		{
			// The click closes the client menu. If the player went down in
			// transit, keep the same draw and retry while Prep is still active.
			if ( boon_player_unavailable( player ) )
			{
				player.gauntlet_boon_open = undefined;
				player thread boon_show();
				return false;
			}
			b.owned = b.owned + b.offer[i];
			b.pending--;
			b.offer = "0";
			if ( !boon_save( b, "picked" ) )
			{
				return false;
			}
			level.gauntlet_boon_spent[b.key] = true;
			player.gauntlet_boon_open = undefined;
			boon_apply( player, b );
			return true;
		}
	}
	return false;
}

boon_prep( active )
{
	if ( GetDvarInt( "gauntlet_roguelite" ) != 1 )
	{
		return;
	}
	// Reconnecting replaces the player entity. Keep the one-pick limit on the host
	// by roster key until the next Prep, even when there are banked credits.
	if ( active && ( !IsDefined( level.gauntlet_boon_prep ) || !level.gauntlet_boon_prep ) )
	{
		level.gauntlet_boon_spent = [];
	}
	level.gauntlet_boon_prep = active;
	level.gauntlet_boon_response_fn = ::boon_response;
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		p = players[i];
		if ( active )
		{
			boon_queue( p );
		}
		else
		{
			p.gauntlet_boon_queued = undefined;
			if ( IsDefined( p.gauntlet_boon_open ) )
			{
				p.gauntlet_boon_open = undefined;
				p closeMenu();
			}
		}
	}
}
