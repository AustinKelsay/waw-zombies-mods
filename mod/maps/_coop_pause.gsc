// WaW resets com_timescale in ordinary +map games. Slowing the server also
// delays menu responses. Keep networking at normal speed and hold combat.
humans()
{
	all = GetPlayers();
	out = [];
	for ( i = 0; i < all.size; i++ )
	{
		p = all[i];
		if ( human( p ) )
		{
			out[out.size] = p;
		}
	}
	return out;
}

human( p )
{
	return IsDefined( p ) && IsPlayer( p ) && !IsDefined( p.bz_owner ) &&
		!( IsDefined( p.isbot ) && p.isbot ) && !( IsDefined( p.playerbot ) && p.playerbot ) &&
		!( IsDefined( p.coop_left ) && p.coop_left );
}

// Stock co-op completes the roster before the post-init hook. No Solo worker.
init()
{
	players = humans();
	if ( players.size < 2 || IsDefined( level.coop_started ) )
	{
		return;
	}
	level.coop_started = true;
	level thread watch_end( "end_game" );
	level thread watch_end( "gauntlet_stage_clear" );
	level endon( "coop_pause_done" );
	for ( ;; )
	{
		if ( ( IsDefined( level.intermission ) && level.intermission ) ||
			( IsDefined( level.gameEnded ) && level.gameEnded ) )
		{
			stop( "intermission" );
			return;
		}
		players = humans();
		for ( i = 0; i < players.size; i++ )
		{
			p = players[i];
			if ( !IsDefined( p.coop_listening ) )
			{
				p.coop_listening = true;
				p thread watch_menu();
				p thread watch_release();
				level thread watch_leave( p );
			}
		}
		if ( IsDefined( level.coop_held ) )
		{
			refresh( GetTime() );
			if ( IsDefined( level.coop_held ) )
			{
				hold_enemies( true );
			}
		}
		wait( 0.05 );
	}
}

watch_end( reason )
{
	level endon( "coop_pause_done" );
	level waittill( reason );
	stop( reason );
}

watch_leave( p )
{
	level endon( "coop_pause_done" );
	p waittill( "disconnect" );
	leave( p );
}

leave( p )
{
	if ( IsDefined( p ) )
	{
		p.coop_left = true;
		clear_player( p );
	}
	refresh( GetTime() );
}

watch_menu()
{
	level endon( "end_game" );
	self endon( "disconnect" );
	level endon( "coop_pause_done" );
	for ( ;; )
	{
		self waittill( "menuresponse", menu, value );
		response( self, menu, value );
	}
}

// Options and Quit can queue both events in one server frame. A plain
// waittill sees only the first. Match the close independently and apply it
// last, even when the engine wakes this listener before watch_menu.
watch_release()
{
	level endon( "end_game" );
	self endon( "disconnect" );
	level endon( "coop_pause_done" );
	for ( ;; )
	{
		self waittillmatch( "menuresponse", "-1", "bz_pause_off" );
		waittillframeend;
		if ( IsDefined( self.coop_menu ) && self.coop_menu )
		{
			response( self, "-1", "bz_pause_off" );
		}
	}
}

response( p, menu, value )
{
	if ( !IsDefined( value ) || ( value != "bz_pause_on" && value != "bz_pause_off" ) ||
		!IsDefined( menu ) || ( "" + menu != "-1" && menu != "pausedmenu" ) ||
		!human( p ) || ( IsDefined( level.coop_stopped ) && level.coop_stopped ) )
	{
		return;
	}
	players = humans();
	if ( players.size < 2 )
	{
		return;
	}
	p.coop_menu = value == "bz_pause_on";
	refresh( GetTime() );
}

refresh( now )
{
	players = humans();
	n = players.size;
	count = 0;
	for ( i = 0; i < n; i++ )
	{
		if ( IsDefined( players[i].coop_menu ) && players[i].coop_menu )
		{
			count++;
		}
	}
	if ( n < 2 )
	{
		release_hold( "disconnect", players );
		return;
	}
	if ( count == 0 )
	{
		if ( !IsDefined( level.coop_held ) )
		{
			release_hold( "cancelled", players );
			return;
		}
		if ( !IsDefined( level.coop_resume ) )
		{
			level.coop_resume = now + 1500;
		}
		if ( now >= level.coop_resume )
		{
			release_hold( "resumed", players );
			return;
		}
		state = "countdown";
	}
	else
	{
		level.coop_resume = undefined;
		state = "request";
		if ( count == n )
		{
			state = "paused";
			if ( !IsDefined( level.coop_held ) )
			{
				level.coop_held = true;
				// Intercept damage before Last Stand without changing engine god mode.
				level.coop_damage = level.overridePlayerDamage;
				level.overridePlayerDamage = ::block_damage;
				hold_enemies( true );
			}
		}
		else if ( IsDefined( level.coop_held ) )
		{
			state = "waiting";
		}
	}
	// A teleport or revive may have finished while the vote count stayed fixed.
	if ( IsDefined( level.coop_held ) )
	{
		for ( i = 0; i < n; i++ )
		{
			p = players[i];
			// Kino can start a return trip while paused. UGX takes over the
			// freeze and releases it at arrival, so acquire it again then.
			if ( IsDefined( p.teleport_origin ) )
			{
				p.coop_frozen = undefined;
			}
			else if ( !IsDefined( p.coop_frozen ) && can_freeze( p ) )
			{
				p FreezeControls( true );
				p.coop_frozen = true;
			}
		}
	}
	key = state + ":" + count + "/" + n;
	if ( IsDefined( level.coop_status ) && level.coop_status == key )
	{
		return;
	}
	level.coop_status = key;
	maps\_bz_log::emit( "COOP_PAUSE", "state=" + state + ";paused=" + count + ";humans=" + n );
	for ( i = 0; i < n; i++ )
	{
		show_status( players[i], state, count, n );
	}
}

block_damage( inflictor, attacker, damage, flags, mod, weapon, point, dir, hit, model, offset )
{
	return 0;
}

hold_enemies( hold )
{
	enemies = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; i < enemies.size; i++ )
	{
		z = enemies[i];
		if ( !IsDefined( z ) || !IsAlive( z ) )
		{
			continue;
		}
		if ( !hold )
		{
			if ( IsDefined( z.coop_anchor ) )
			{
				z.moveplaybackrate = z.coop_rate;
				z.coop_anchor = undefined;
				z.coop_rate = undefined;
			}
			continue;
		}
		if ( !IsDefined( z.coop_anchor ) )
		{
			z.coop_anchor = z.origin;
			z.coop_rate = 1;
			if ( IsDefined( z.moveplaybackrate ) )
			{
				z.coop_rate = z.moveplaybackrate;
			}
		}
		z.moveplaybackrate = 0.01;
		z.lastchunk_destroy_time = GetTime();
		if ( Distance( z.origin, z.coop_anchor ) > 4 )
		{
			z ForceTeleport( z.coop_anchor, z.angles );
		}
	}
}

can_freeze( p )
{
	return IsAlive( p ) && !IsDefined( p.teleport_origin ) && !IsDefined( p.revivetrigger ) &&
		!IsDefined( p.reviveProgressBar ) && !IsDefined( p.gauntlet_boon_open ) &&
		!( IsDefined( p.bz_station_open ) && p.bz_station_open );
}

show_status( p, state, count, n )
{
	if ( !IsDefined( p.coop_hud ) )
	{
		h = NewClientHudElem( p );
		h.horzAlign = "center";
		h.vertAlign = "top";
		h.alignX = "center";
		h.alignY = "top";
		h.alpha = 1;
		h.y = 65;
		h.fontScale = 1.45;
		h.sort = 100;
		h.foreground = true;
		h.hideWhenInMenu = false;
		h.color = ( 1, 0.85, 0.35 );
		p.coop_hud = h;
	}
	ratio = "(" + count + "/" + n + ")";
	msg = "PAUSE REQUESTED " + ratio + " - Press ESC to pause";
	if ( state == "paused" )
	{
		msg = "GAME PAUSED " + ratio + " - Close pause menu to resume";
	}
	else if ( state == "waiting" )
	{
		msg = "GAME PAUSED - Waiting for teammates (" + ( n - count ) + "/" + n + " ready)";
	}
	else if ( state == "countdown" )
	{
		msg = "RESUMING IN 1.5 SECONDS";
	}
	else if ( IsDefined( p.coop_menu ) && p.coop_menu )
	{
		msg = "WAITING FOR TEAMMATES TO PAUSE " + ratio;
	}
	p.coop_hud SetText( msg );
}

clear_player( p )
{
	if ( IsDefined( p.coop_hud ) )
	{
		p.coop_hud Destroy();
		p.coop_hud = undefined;
	}
	if ( IsDefined( p.coop_frozen ) && can_freeze( p ) )
	{
		p FreezeControls( false );
	}
	p.coop_frozen = undefined;
	p.coop_menu = undefined;
}

release_hold( reason, players )
{
	if ( !IsDefined( level.coop_status ) )
	{
		return;
	}
	if ( IsDefined( level.coop_held ) )
	{
		if ( IsDefined( level.overridePlayerDamage ) && level.overridePlayerDamage == ::block_damage )
		{
			level.overridePlayerDamage = level.coop_damage;
		}
		level.coop_damage = undefined;
		hold_enemies( false );
	}
	for ( i = 0; i < players.size; i++ )
	{
		clear_player( players[i] );
	}
	level.coop_status = undefined;
	level.coop_held = undefined;
	level.coop_resume = undefined;
	maps\_bz_log::emit( "COOP_PAUSE", "state=" + reason + ";paused=0;humans=" + players.size );
}

stop( reason )
{
	release_hold( reason, humans() );
	level.coop_stopped = true;
	level notify( "coop_pause_done" );
}
