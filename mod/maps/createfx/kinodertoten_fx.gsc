// A-Grand UGX 1.0.4 exposes an empty createFX callback. This optional
// add-on uses it before precaching closes. Keep UGX in Classic mode.
main()
{
	if ( GetDvarInt( "bz_kino_installed" ) != 1 || IsDefined( level.kino_adapter ) || !maps\_bz_hooks::bz_enabled() )
	{
		return;
	}
	level.kino_adapter = true;
	kino_prepare_entities();
	maps\_gauntlet_bootstrap::pre_zombiemode_init();
	maps\_bz_hooks::bz_pre_init();
	level thread kino_accept_mode();
	level thread kino_session();
}

kino_prepare_entities()
{
	// The map omits the attraction point used while everyone is in the projection
	// room. Give the native teleporter its own point at the pad before it starts.
	pad = GetEnt( "kino_teleporter_fxspot", "targetname" );
	if ( IsDefined( pad ) && !IsDefined( GetEnt( "kino_teleporter_zombiegoto", "targetname" ) ) )
	{
		point = Spawn( "script_origin", pad.origin );
		point.targetname = "kino_teleporter_zombiegoto";
	}
	// UGX sets the first price before any chest has opened.
	chests = GetEntArray( "treasure_chest_use", "targetname" );
	for ( i = 0; i < chests.size; i++ )
	{
		if ( !IsDefined( chests[i].grab_weapon_hint ) )
		{
			chests[i].grab_weapon_hint = false;
		}
	}
}

kino_prepare_round()
{
	// UGX initializes these only for moving machines, but the light, rollers
	// and pickup counter also read them for Kino's one stationary machine.
	if ( IsDefined( level.vending_upgrade_trigger ) && level.vending_upgrade_trigger.size == 1 &&
		!IsDefined( level.ugx_current_pap_trig ) )
	{
		level.ugx_current_pap_trig = 0;
		level.ugx_pap_uses = 0;
		// No mover listens on Kino. Leave its threshold out of reach.
		level.ugx_pap_uses_before_move = 2147483647;
	}
	// UGX round_wait still queries this flag when the dog tracker didn't run.
	if ( IsDefined( level.flag ) && !IsDefined( level.flag["dog_round"] ) )
	{
		level.flag["dog_round"] = false;
	}
}

// UGX starts every vote in Classic. The host has already selected the
// rules in WaW, so finish the built-in vote as soon as its listeners exist.
// Use the normal menu response so UGX unfreezes players and runs setup.
kino_accept_mode()
{
	level endon( "end_game" );
	level waittill( "ugxm_vote_menu_before_show" );
	// Classic is the underlying UGX ruleset. Its "no changes" tutorial
	// contradicts the chosen mode. Leave other tips and player stats alone.
	if ( IsDefined( level.ugxm_tips ) && IsDefined( level.ugxm_tips["tips"] ) )
	{
		level.ugxm_tips["tips"]["gamemode_classic"] = undefined;
	}
	wait( 0.1 );
	players = GetPlayers();
	if ( players.size > 0 && IsDefined( players[0].ugxm_vote_results ) )
	{
		players[0] notify( "menuresponse", "ugxm_vote_host", "start" );
	}
}

kino_session()
{
	level endon( "end_game" );
	while ( !IsDefined( level.round_number ) || level.round_number < 1 )
	{
		wait( 0.1 );
	}
	kino_prepare_round();
	level thread maps\_gauntlet_bootstrap::post_zombiemode_init();
	maps\_bz_hooks::bz_init();
	level thread kino_end();
	// Kino spawns the first players before it begins round one. The BZ
	// spawn watcher handles subsequent spawns and late joiners normally.
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		p = players[i];
		if ( IsAlive( p ) && !IsDefined( p.bz_build_parity_announced ) )
		{
			level thread maps\_bz_hooks::bz_on_player_spawned( p );
		}
	}
	if ( maps\_gauntlet_mode::is_gauntlet_enabled() )
	{
		maps\_gauntlet_mode::on_stage_init();
	}
	while ( true )
	{
		round = level.round_number;
		level thread maps\_bz_hooks::bz_on_round_start( round );
		level thread maps\_gauntlet_mode::on_round_started( round );
		level waittill( "round_over" );
		if ( maps\_gauntlet_mode::on_round_completed( round ) )
		{
			return;
		}
		while ( level.round_number == round )
		{
			wait( 0.1 );
		}
	}
}

kino_end()
{
	level waittill( "end_game" );
	maps\_bz_hooks::bz_on_end_game();
	if ( maps\_gauntlet_mode::is_gauntlet_enabled() && ( !IsDefined( level.gauntlet_stage_cleared ) || !level.gauntlet_stage_cleared ) )
	{
		maps\_gauntlet_mode::on_end_game();
	}
}
