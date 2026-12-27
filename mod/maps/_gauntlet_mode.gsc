// Core Zombie Gauntlet runtime orchestrator for Call of Duty: WaW 1.7.
//
// Hooks into per-map maps/_zombiemode_gauntlet_<map>.gsc behind is_gauntlet_enabled()
// so Classic Mode (gauntlet_enabled=0) runs 100% unmodified.
//
// Extension seams exposed for downstream tickets:
//   - on_pre_zombiemode_init()                         (#8 precaching)
//   - on_stage_init() -> on_stage_ready(state, info)   (high-round start & Prep Phase for start_round > 1, #8 HUD)
//   - on_round_started(round_num)                      (#8 HUD updates, test autoclear)
//   - on_round_completed(completed_round)              (#4 Stage Clear + transition)
//   - execute_coop_stage_transition(state, info)       (#6 Co-op lobby-assisted transition)
//   - on_end_game()                                    (#7 Run Summary & wipe reset)
//
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach).

ensure_mode_dvar()
{
	if ( GetDvar( "gauntlet_enabled" ) == "" )
	{
		SetDvar( "gauntlet_enabled", "0" );
	}
}

is_gauntlet_enabled()
{
	ensure_mode_dvar();
	return GetDvarInt( "gauntlet_enabled" ) == 1;
}

is_coop_session()
{
	if ( maps\_bz_test_seam::gauntlet_test_force_coop() )
	{
		return true;
	}
	return maps\_utility::coopGame();
}

ensure_handoff_dvars_registered()
{
	if ( GetDvar( "gauntlet_next_map" ) == "" )
	{
		SetDvar( "gauntlet_next_map", "" );
	}
	if ( GetDvar( "gauntlet_next_display" ) == "" )
	{
		SetDvar( "gauntlet_next_display", "" );
	}
	if ( GetDvar( "gauntlet_lobby_status" ) == "" )
	{
		SetDvar( "gauntlet_lobby_status", "" );
	}
	if ( GetDvar( "gauntlet_fresh_run" ) == "" )
	{
		SetDvar( "gauntlet_fresh_run", "0" );
	}
	if ( GetDvar( "gauntlet_disconnected_players" ) == "" )
	{
		SetDvar( "gauntlet_disconnected_players", "" );
	}
	if ( GetDvar( "gauntlet_spectators" ) == "" )
	{
		SetDvar( "gauntlet_spectators", "" );
	}
	if ( GetDvar( "gauntlet_current_map" ) == "" )
	{
		SetDvar( "gauntlet_current_map", "" );
	}
	if ( GetDvar( "gauntlet_start_round" ) == "" )
	{
		SetDvar( "gauntlet_start_round", "" );
	}
	if ( GetDvar( "gauntlet_target_round" ) == "" )
	{
		SetDvar( "gauntlet_target_round", "" );
	}
}

get_current_map_name()
{
	if ( IsDefined( level.script ) && level.script != "" )
	{
		return tolower( level.script );
	}
	return tolower( GetDvar( "mapname" ) );
}

generate_run_id()
{
	return "run_" + getTime();
}

resolve_effective_target_round( stage_info )
{
	override_target = maps\_bz_test_seam::gauntlet_test_target_round();
	if ( override_target > 0 )
	{
		return override_target;
	}
	return stage_info.target_round;
}

resolve_banner_delay()
{
	override_delay = maps\_bz_test_seam::gauntlet_test_banner_delay();
	if ( override_delay > 0 )
	{
		return override_delay;
	}
	return 5.0;
}

resolve_prep_phase_duration( stage_info )
{
	if ( !IsDefined( stage_info ) || !IsDefined( stage_info.prep_duration ) )
	{
		return 0;
	}

	base_duration = Int( stage_info.prep_duration );
	if ( base_duration <= 0 )
	{
		// Opening Stage (start_round <= 1) skips Prep Phase regardless of test dvar overrides.
		return 0;
	}

	override_prep = maps\_bz_test_seam::gauntlet_test_prep_duration();
	if ( override_prep > 0 )
	{
		return override_prep;
	}

	// A Directive may set its own Prep Phase length (Gauntlet ADR-0005).
	if ( IsDefined( level.gauntlet_directive_prep_s ) && Int( level.gauntlet_directive_prep_s ) > 0 )
	{
		return Int( level.gauntlet_directive_prep_s );
	}

	return base_duration;
}

compute_rounds_cleared_in_stage( start_round, completed_round )
{
	cleared = ( Int( completed_round ) - Int( start_round ) ) + 1;
	if ( cleared < 1 )
	{
		return 1;
	}
	return cleared;
}

get_player_guid( player )
{
	if ( !IsDefined( player ) )
	{
		return 0;
	}
	if ( IsDefined( player.guid ) )
	{
		return player.guid;
	}
	if ( IsDefined( player.xuid ) )
	{
		return player.xuid;
	}
	return 0;
}

get_player_name( player )
{
	if ( !IsDefined( player ) )
	{
		return "";
	}
	if ( IsDefined( player.playername ) && player.playername != "" )
	{
		return player.playername;
	}
	if ( IsDefined( player.name ) && player.name != "" )
	{
		return player.name;
	}
	return "player_" + player GetEntityNumber();
}

get_player_score_safe( player )
{
	if ( !IsDefined( player ) || !IsDefined( player.score ) )
	{
		return 0;
	}
	pts = Int( player.score );
	if ( pts < 0 )
	{
		return 0;
	}
	return pts;
}

save_player_points( guid, name, points )
{
	maps\_gauntlet_state::record_player_points( guid, name, points );
}

// A late joiner's temporary score is overwritten by stock spawn setup. Credit
// the host ledger so even a Stage Clear during the wait carries the reward.
credit_joining_player( player, amount )
{
	guid = get_player_guid( player );
	name = get_player_name( player );
	start_round = level.gauntlet_stage_info.start_round;
	points = maps\_gauntlet_state::resolve_player_starting_points( guid, name, start_round ) + amount;
	save_player_points( guid, name, points );
	return points;
}

is_player_spectating( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	if ( IsDefined( player.sessionstate ) && player.sessionstate == "spectator" )
	{
		return true;
	}
	return false;
}

// Seam called synchronously before maps\_zombiemode_gauntlet_<map>::main(...)
// Shared stock machine registration; Gauntlet-only precaching remains gated.
on_pre_zombiemode_init()
{
	// The machine hooks also handle stock Tier 2 in Enhanced and plain Gauntlet.
	maps\_gauntlet_roguelite::roguelite_pre_init();
	if ( !is_gauntlet_enabled() )
	{
		return;
	}

	maps\_bz_hooks::ensure_bz_dvars();
	if ( GetDvarInt( "bz_kino_managed" ) == 1 )
	{
		PrecacheMenu( "bz_kino_switch" );
	}
	maps\_gauntlet_perks::precache_perk_shaders();
}

// Seam called inside round_start() immediately before level thread round_think().
on_stage_init()
{
	if ( !is_gauntlet_enabled() || IsDefined( level.gauntlet_stage_info ) )
	{
		return;
	}

	current_map = get_current_map_name();
	if ( !maps\_gauntlet_rules::is_valid_stage_map( current_map ) )
	{
		return;
	}

	maps\_bz_hooks::ensure_bz_dvars();
	ensure_handoff_dvars_registered();
	maps\_gauntlet_transition::latch_session_mode();

	state = maps\_gauntlet_state::load_run_state();
	force_fresh_run = ( GetDvarInt( "gauntlet_fresh_run" ) == 1 );
	reset_reason = maps\_gauntlet_state::get_stale_run_reset_reason( state, current_map, force_fresh_run );

	if ( reset_reason != "" )
	{
		reset_fields = [];
		reset_fields[0] = maps\_gauntlet_log::kv( "reason", reset_reason );
		reset_fields[1] = maps\_gauntlet_log::kv( "prev_cycle", state.cycle );
		reset_fields[2] = maps\_gauntlet_log::kv( "prev_stage", state.stage );
		reset_fields[3] = maps\_gauntlet_log::kv( "prev_run_id", state.run_id );
		reset_fields[4] = maps\_gauntlet_log::kv( "map", current_map );
		maps\_gauntlet_log::emit( "RUN_RESET", maps\_gauntlet_log::join_fields( reset_fields ) );
	}
	if ( reset_reason != "" || !state.active )
	{
		state = maps\_gauntlet_state::init_fresh_run( generate_run_id(), current_map );
	}
	else if ( state.pending_transition )
	{
		state.pending_transition = false;
		state.next_map = maps\_gauntlet_state::roll_stage_next_map( state );
		maps\_gauntlet_state::clear_lobby_handoff_dvars();
	}

	state.current_map = current_map;
	state = maps\_gauntlet_state::save_run_state( state );
	stage_info = maps\_gauntlet_rules::get_stage_info( state.stage, current_map, state.start_round, state.target_round );
	stage_info.next_display = maps\_gauntlet_rules::get_display_name_for_map( state.next_map );
	effective_target_round = resolve_effective_target_round( stage_info );

	level.gauntlet_state = state;
	level.gauntlet_stage_info = stage_info;
	level.gauntlet_effective_target_round = effective_target_round;
	level.gauntlet_stage_cleared = false;
	level.gauntlet_zombie_sampled = false;

	init_fields = [];
	init_fields[0] = "cycle=" + state.cycle;
	init_fields[1] = "stage=" + state.stage;
	init_fields[2] = maps\_gauntlet_log::kv( "map", current_map );
	init_fields[3] = maps\_gauntlet_log::kv( "start_round", stage_info.start_round );
	init_fields[4] = maps\_gauntlet_log::kv( "target_round", effective_target_round );
	init_fields[5] = maps\_gauntlet_log::kv( "run_id", state.run_id );
	init_fields[6] = maps\_gauntlet_log::kv( "next_map", state.next_map );
	init_fields[7] = "roguelite=" + GetDvarInt( "gauntlet_roguelite" );
	init_payload = maps\_gauntlet_log::join_fields( init_fields );
	maps\_gauntlet_log::emit( "STAGE_INIT", init_payload );
	maps\_bz_test_seam::bz_test_publish_client_stage( init_payload );

	// Directives (Gauntlet ADR-0005): the host rolls this Stage's rule twist before the badge and the Prep
	// Phase read it. This call replaced the no-op _gauntlet_hud pre-init call: 0 net script references.
	maps\_gauntlet_directives::gauntlet_directives_stage_init( state, stage_info );

	// Map World State (#128): replay this map's saved doors, debris and power on a revisit. Runs
	// beside the players' point restore, and on_stage_ready() waits for it.
	maps\_gauntlet_world::world_stage_init( current_map );

	// Start late-join listener BEFORE the synchronous initial pass (which may wait up to
	// 5s per player for stock initialization) so a co-op teammate connecting during that
	// window cannot slip between the initial GetPlayers() snapshot and the listener.
	level thread watch_late_joining_players( stage_info.start_round, current_map );

	// Apply carried-over / floored starting points to all already-connected players
	// synchronously once stock onPlayerSpawned finishes score initialization, so no
	// round combat can race with score restoration.
	apply_connected_players_starting_points( stage_info.start_round, current_map );

	// Downstream extension seam (high-round setup & Prep Phase for start_round > 1, persistent HUD).
	on_stage_ready( state, stage_info );
}

// Stock-accurate high-round initialization and Prep Phase for any Stage with start_round > 1.
// Runs inside round_start() immediately before stock round_think() spawns zombies,
// while players, doors, Mystery Box, power, and perks are already fully active.
on_stage_ready( state, stage_info )
{
	if ( !IsDefined( stage_info ) )
	{
		return;
	}

	// Saved Map World State opens before the Prep Phase and the first zombie (bounded wait).
	for ( waited = 0; waited < 600 && IsDefined( level.gauntlet_world_replaying ) && level.gauntlet_world_replaying; waited++ )
	{
		wait( 0.05 );
	}

	if ( stage_info.start_round > 1 )
	{
		apply_high_round_start( state, stage_info );
	}

	maps\_gauntlet_hud::init_gauntlet_hud( state, stage_info, level.gauntlet_effective_target_round );

	maps\_gauntlet_bounties::bounty_start( state.stage, state.cycle, stage_info.start_round );
	prep_duration = resolve_prep_phase_duration( stage_info );
	if ( prep_duration > 0 )
	{
		run_prep_phase( state, stage_info, prep_duration );
	}
}

init_high_round_chalk_hud( start_round )
{
	if ( start_round > 10 )
	{
		if ( IsDefined( level.chalk_hud2 ) )
		{
			level.chalk_hud2 Destroy();
			level.chalk_hud2 = undefined;
		}

		if ( IsDefined( level.chalk_hud1 ) )
		{
			level.chalk_hud1.alignX = "left";
			level.chalk_hud1.alignY = "bottom";
			level.chalk_hud1.horzAlign = "left";
			level.chalk_hud1.vertAlign = "bottom";
			level.chalk_hud1.x = 0;
			level.chalk_hud1.y = 0;
			level.chalk_hud1.fontscale = 32;
			level.chalk_hud1.color = ( 0.423, 0.004, 0 );
			level.chalk_hud1 SetValue( start_round );
			level.chalk_hud1.alpha = 1;
		}
		return;
	}

	if ( start_round > 5 )
	{
		if ( IsDefined( level.chalk_hud1 ) )
		{
			level.chalk_hud1.alignX = "left";
			level.chalk_hud1.alignY = "bottom";
			level.chalk_hud1.horzAlign = "left";
			level.chalk_hud1.vertAlign = "bottom";
			level.chalk_hud1.x = 0;
			level.chalk_hud1.y = 0;
			level.chalk_hud1.color = ( 0.423, 0.004, 0 );
			level.chalk_hud1 SetShader( "hud_chalk_5", 64, 64 );
			level.chalk_hud1.alpha = 1;
		}

		if ( IsDefined( level.chalk_hud2 ) )
		{
			level.chalk_hud2.alignX = "left";
			level.chalk_hud2.alignY = "bottom";
			level.chalk_hud2.horzAlign = "left";
			level.chalk_hud2.vertAlign = "bottom";
			level.chalk_hud2.x = 64;
			level.chalk_hud2.y = 0;
			level.chalk_hud2.color = ( 0.423, 0.004, 0 );
			level.chalk_hud2 SetShader( "hud_chalk_" + ( start_round - 5 ), 64, 64 );
			level.chalk_hud2.alpha = 1;
		}
		return;
	}

	if ( start_round > 1 )
	{
		if ( IsDefined( level.chalk_hud1 ) )
		{
			level.chalk_hud1.alignX = "left";
			level.chalk_hud1.alignY = "bottom";
			level.chalk_hud1.horzAlign = "left";
			level.chalk_hud1.vertAlign = "bottom";
			level.chalk_hud1.x = 0;
			level.chalk_hud1.y = 0;
			level.chalk_hud1.color = ( 0.423, 0.004, 0 );
			level.chalk_hud1 SetShader( "hud_chalk_" + start_round, 64, 64 );
			level.chalk_hud1.alpha = 1;
		}
	}
}

apply_high_round_start( state, stage_info )
{
	current_map = get_current_map_name();
	start_round = Int( stage_info.start_round );

	// Set round number and clear first_round so stock round_spawning() uses full
	// high-round zombie counts (not 0.2x) and chalk_one_up() skips Round 1 intro.
	level.round_number = start_round;
	level.first_round = false;

	// Pre-seed level.zombie_health to round (start_round - 1) so stock
	// ai_calculate_health() (called once on the opening round in round_think on
	// prototype/asylum and in round_spawning on sumpf/factory) steps to the exact
	// stock zombie health for start_round without double-applying +10%.
	target_health = maps\_gauntlet_rules::calculate_zombie_health( start_round );
	level.zombie_health = maps\_gauntlet_rules::calculate_pre_round_zombie_health( start_round );

	move_speed = maps\_gauntlet_rules::calculate_zombie_move_speed( start_round );
	level.zombie_move_speed = move_speed;

	base_delay = 2.0;
	if ( IsDefined( level.zombie_vars ) && IsDefined( level.zombie_vars["zombie_spawn_delay"] ) )
	{
		base_delay = level.zombie_vars["zombie_spawn_delay"];
	}
	spawn_delay = maps\_gauntlet_rules::calculate_zombie_spawn_delay( start_round, base_delay );
	if ( IsDefined( level.gauntlet_spawn_delay_mult ) )
	{
		spawn_delay = spawn_delay * level.gauntlet_spawn_delay_mult;
	}
	level.zombie_vars["zombie_spawn_delay"] = spawn_delay;

	init_high_round_chalk_hud( start_round );

	// Reschedule Hellhound rounds relative to start_round on Shi No Numa and Der Riese
	// so stock's Round 5..7 initial schedule is never silently skipped.
	next_dog_label = "none";
	if ( maps\_gauntlet_rules::map_has_hellhounds( current_map ) )
	{
		dog_offset = RandomIntRange( 2, 5 );
		next_dog = maps\_gauntlet_rules::compute_next_dog_round( start_round, stage_info.target_round, dog_offset );
		level.next_dog_round = next_dog;
		next_dog_label = "" + next_dog;
	}

	fields = [];
	fields[0] = "cycle=" + state.cycle;
	fields[1] = "stage=" + state.stage;
	fields[2] = maps\_gauntlet_log::kv( "map", current_map );
	fields[3] = maps\_gauntlet_log::kv( "start_round", start_round );
	fields[4] = maps\_gauntlet_log::kv( "zombie_health", target_health );
	fields[5] = maps\_gauntlet_log::kv( "zombie_move_speed", move_speed );
	fields[6] = maps\_gauntlet_log::kv( "spawn_delay", spawn_delay );
	fields[7] = maps\_gauntlet_log::kv( "next_dog_round", next_dog_label );
	maps\_gauntlet_log::emit( "HIGH_ROUND_APPLIED", maps\_gauntlet_log::join_fields( fields ) );
}

create_prep_hud_line( y_offset, font_scale, color )
{
	hud = NewHudElem();
	hud.alignX = "center";
	hud.alignY = "top";
	hud.horzAlign = "center";
	hud.vertAlign = "top";
	hud.x = 0;
	hud.y = y_offset;
	hud.foreground = true;
	hud.sort = 9;
	hud.hidewheninmenu = true;
	hud.fontScale = font_scale;
	hud.color = color;
	hud.alpha = 1;
	return hud;
}

destroy_prep_huds_on_end_game( title_hud )
{
	level endon( "gauntlet_prep_phase_done" );
	level waittill( "end_game" );

	if ( IsDefined( title_hud ) )
	{
		title_hud Destroy();
	}
}

run_prep_phase( state, stage_info, duration )
{
	current_map = get_current_map_name();

	start_fields = [];
	start_fields[0] = "cycle=" + state.cycle;
	start_fields[1] = "stage=" + state.stage;
	start_fields[2] = maps\_gauntlet_log::kv( "map", current_map );
	start_fields[3] = maps\_gauntlet_log::kv( "duration", duration );
	maps\_gauntlet_log::emit( "PREP_PHASE_START", maps\_gauntlet_log::join_fields( start_fields ) );
	// maps\_gauntlet_directives announces the Stage's Directive on this notify.
	level notify( "gauntlet_prep_phase_start" );

	// #384: one HUD element for the countdown and the round, not two. Every all-client element counts
	// against each client's 31-element cap, and the Prep Phase is when a carried full kit arrives.
	title_hud = create_prep_hud_line( 24, 1.6, ( 1.0, 0.85, 0.25 ) );
	gear_up = " - Gear up for Round " + stage_info.start_round;
	// A Directive replaces the tail: "PREP PHASE: 30s - Round 13 - BARGAIN BIN" (still one string a second).
	if ( IsDefined( level.gauntlet_directive_prep_text ) && level.gauntlet_directive_prep_text != "" )
	{
		gear_up = " - Round " + stage_info.start_round + " - " + level.gauntlet_directive_prep_text;
	}

	level thread destroy_prep_huds_on_end_game( title_hud );

	maps\_gauntlet_boons::boon_prep( true );
	for ( remaining = duration; remaining > 0; remaining-- )
	{
		if ( IsDefined( level.intermission ) && level.intermission )
		{
			break;
		}
		if ( IsDefined( title_hud ) )
		{
			title_hud SetText( "PREP PHASE: " + remaining + "s" + gear_up );
		}
		wait( 1.0 );
		while ( IsDefined( level.coop_held ) )
		{
			wait( 0.05 );
		}
	}

	maps\_gauntlet_boons::boon_prep( false );
	level notify( "gauntlet_prep_phase_done" );

	if ( IsDefined( title_hud ) )
	{
		title_hud Destroy();
	}

	if ( IsDefined( level.intermission ) && level.intermission )
	{
		return;
	}

	end_fields = [];
	end_fields[0] = "cycle=" + state.cycle;
	end_fields[1] = "stage=" + state.stage;
	end_fields[2] = maps\_gauntlet_log::kv( "map", current_map );
	end_fields[3] = maps\_gauntlet_log::kv( "duration", duration );
	maps\_gauntlet_log::emit( "PREP_PHASE_END", maps\_gauntlet_log::join_fields( end_fields ) );
}

register_player_tracking( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	if ( IsDefined( player.gauntlet_tracked ) && player.gauntlet_tracked )
	{
		return;
	}
	player.gauntlet_tracked = true;
	player thread watch_player_disconnect();
}

// The player's Companions as the bridge's ledger stores them, through the pointer the Companions module
// installs (zero cross-file refs).
get_companions_record( player )
{
	if ( !IsDefined( level.bz_companions_encode_fn ) )
	{
		return "";
	}
	return [[ level.bz_companions_encode_fn ]]( player );
}

monitor_player_score_cache( cache )
{
	self endon( "disconnect" );
	level endon( "end_game" );
	level endon( "gauntlet_stage_clear" );

	for ( ;; )
	{
		if ( IsDefined( self ) )
		{
			cache.guid = get_player_guid( self );
			cache.name = get_player_name( self );
			if ( IsDefined( self.gauntlet_points_applied ) && self.gauntlet_points_applied )
			{
				cache.score = get_player_score_safe( self );
				cache.points_sampled = true;
			}
			if ( IsDefined( self.gauntlet_perks_applied ) && self.gauntlet_perks_applied )
			{
				cache.perks = maps\_gauntlet_perks::collect_player_active_perks( self );
				cache.perks_sampled = true;
			}
			if ( maps\_bz_hooks::bz_enabled() && IsDefined( self.gauntlet_bz_restored ) && self.gauntlet_bz_restored )
			{
				cache.bz_perm = maps\_bz_gauntlet_bridge::encode_perm_record( self );
				cache.bz_perks = maps\_bz_gauntlet_bridge::encode_perks_record( self );
				cache.bz_weapons = maps\_bz_gauntlet_bridge::encode_weapons_record( self );
				cache.bz_companions = get_companions_record( self );
				cache.bz_gear = maps\_bz_gauntlet_bridge::encode_gear_record( self );
				cache.bz_sampled = true;
			}
		}
		wait( 0.5 );
	}
}

watch_player_disconnect()
{
	level endon( "end_game" );
	level endon( "gauntlet_stage_clear" );

	// Store identity/score/perks in an independent struct so entity teardown on
	// disconnect cannot wipe cached values before checkpointing.
	cache = SpawnStruct();
	cache.guid = get_player_guid( self );
	cache.name = get_player_name( self );
	cache.score = 0;
	cache.points_sampled = false;
	if ( IsDefined( self.gauntlet_points_applied ) && self.gauntlet_points_applied )
	{
		cache.score = get_player_score_safe( self );
		cache.points_sampled = true;
	}
	cache.perks = [];
	cache.perks_sampled = false;
	if ( IsDefined( self.gauntlet_perks_applied ) && self.gauntlet_perks_applied )
	{
		cache.perks = maps\_gauntlet_perks::collect_player_active_perks( self );
		cache.perks_sampled = true;
	}
	cache.bz_perm = "";
	cache.bz_perks = "";
	cache.bz_weapons = "";
	cache.bz_companions = "";
	cache.bz_gear = "";
	cache.bz_sampled = false;
	if ( maps\_bz_hooks::bz_enabled() && IsDefined( self.gauntlet_bz_restored ) && self.gauntlet_bz_restored )
	{
		cache.bz_perm = maps\_bz_gauntlet_bridge::encode_perm_record( self );
		cache.bz_perks = maps\_bz_gauntlet_bridge::encode_perks_record( self );
		cache.bz_weapons = maps\_bz_gauntlet_bridge::encode_weapons_record( self );
		cache.bz_companions = get_companions_record( self );
		cache.bz_gear = maps\_bz_gauntlet_bridge::encode_gear_record( self );
		cache.bz_sampled = true;
	}

	self thread monitor_player_score_cache( cache );

	self waittill( "disconnect" );

	if ( IsDefined( self ) && IsDefined( self.gauntlet_points_applied ) && self.gauntlet_points_applied && IsDefined( self.score ) )
	{
		live_score = Int( self.score );
		if ( live_score >= 0 )
		{
			cache.score = live_score;
			cache.points_sampled = true;
		}
	}

	player_key = maps\_gauntlet_state::make_player_key( cache.guid, cache.name );
	if ( player_key != "" )
	{
		if ( IsDefined( cache.points_sampled ) && cache.points_sampled )
		{
			save_player_points( cache.guid, cache.name, cache.score );
		}
		maps\_gauntlet_state::mark_player_disconnected( cache.guid, cache.name );
		if ( IsDefined( cache.perks_sampled ) && cache.perks_sampled )
		{
			maps\_gauntlet_perks::record_player_perks( cache.guid, cache.name, cache.perks );
		}
		if ( maps\_bz_hooks::bz_enabled() && IsDefined( cache.bz_sampled ) && cache.bz_sampled )
		{
			maps\_bz_gauntlet_bridge::record_player_bz_state( cache.guid, cache.name, cache.bz_perm, cache.bz_perks, cache.bz_weapons, cache.bz_companions, cache.bz_gear );
		}

		fields = [];
		fields[0] = maps\_gauntlet_log::kv( "player", player_key );
		fields[1] = maps\_gauntlet_log::kv( "points", cache.score );
		fields[2] = maps\_gauntlet_log::kv( "map", get_current_map_name() );
		maps\_gauntlet_log::emit( "PLAYER_DISCONNECTED", maps\_gauntlet_log::join_fields( fields ) );
	}
}

apply_connected_players_starting_points( start_round, current_map )
{
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		player = players[i];
		if ( !IsDefined( player ) )
		{
			continue;
		}
		apply_player_starting_points( player, start_round, current_map, false );
	}
}

watch_late_joining_players( start_round, current_map )
{
	level endon( "end_game" );
	level endon( "gauntlet_stage_clear" );

	for ( ;; )
	{
		level waittill( "connecting", player );
		if ( IsDefined( player ) )
		{
			if ( maps\_bz_hooks::bz_enabled() && ( !IsDefined( player.gauntlet_bz_restored ) || !player.gauntlet_bz_restored ) )
			{
				player.gauntlet_bz_restore_pending = true;
			}
			level thread apply_player_starting_points_threaded( player, start_round, current_map, true );
		}
	}
}

apply_player_starting_points_threaded( player, start_round, current_map, is_late_join )
{
	player endon( "disconnect" );
	apply_player_starting_points( player, start_round, current_map, is_late_join );
}

// Synchronous-safe helper (MUST NOT call `player endon("disconnect")` directly,
// because WaW 1.7 attaches endon to the calling thread — which is round_start()
// during initial spawn and would soft-lock Prep Phase / round_think() on a drop).
apply_player_starting_points( player, start_round, current_map, is_late_join )
{
	if ( !IsDefined( player ) )
	{
		return;
	}

	if ( maps\_bz_hooks::bz_enabled() && ( !IsDefined( player.gauntlet_bz_restored ) || !player.gauntlet_bz_restored ) )
	{
		player.gauntlet_bz_restore_pending = true;
	}

	register_player_tracking( player );

	if ( IsDefined( player.gauntlet_points_applied ) && player.gauntlet_points_applied )
	{
		return;
	}
	if ( IsDefined( player.gauntlet_points_initializing ) && player.gauntlet_points_initializing )
	{
		return;
	}
	player.gauntlet_points_initializing = true;
	player.gauntlet_join_credit_fn = ::credit_joining_player;
	// A1/S2: Mark stock perks as deferred before the initialization wait so a round-end
	// checkpoint firing mid-wait never overwrites saved stock perks with [].
	if ( !IsDefined( player.gauntlet_perks_applied ) || !player.gauntlet_perks_applied )
	{
		player.gauntlet_perks_deferred = true;
	}

	// Wait until stock onPlayerSpawned sets player.initialized = true so stock
	// zombie_score_start initialization cannot overwrite carried-over points.
	waited = 0;
	while ( IsDefined( player ) && ( !IsDefined( player.initialized ) || !player.initialized ) && waited < 100 )
	{
		wait( 0.05 );
		waited++;
	}

	if ( !IsDefined( player ) )
	{
		return;
	}

	guid = get_player_guid( player );
	name = get_player_name( player );
	was_spectator = is_player_spectating( player );
	roster_entry = maps\_gauntlet_state::resolve_player_roster_entry( guid, name, start_round, was_spectator, is_late_join );

	// Clear one-shot recovery flags now that this player has entered the Stage.
	maps\_gauntlet_state::clear_player_disconnected( guid, name );
	maps\_gauntlet_state::clear_player_spectator( guid, name );

	carried_label = "none";
	if ( IsDefined( roster_entry.carried ) )
	{
		carried_label = "" + roster_entry.carried;
	}

	player.score = roster_entry.points;
	player.score_total = roster_entry.points;
	player.old_score = roster_entry.points;
	player.gauntlet_points_applied = true;
	player.gauntlet_join_credit_fn = undefined;

	roster_fields = [];
	roster_fields[0] = maps\_gauntlet_log::kv( "player", roster_entry.player_key );
	roster_fields[1] = maps\_gauntlet_log::kv( "role", roster_entry.role );
	roster_fields[2] = maps\_gauntlet_log::kv( "points", roster_entry.points );
	roster_fields[3] = maps\_gauntlet_log::kv( "carried", carried_label );
	roster_fields[4] = maps\_gauntlet_log::kv( "floor", roster_entry.floor );
	roster_fields[5] = maps\_gauntlet_log::kv( "map", current_map );
	maps\_gauntlet_log::emit( "PLAYER_ROSTER_RESOLVED", maps\_gauntlet_log::join_fields( roster_fields ) );

	fields = [];
	fields[0] = maps\_gauntlet_log::kv( "player", roster_entry.player_key );
	fields[1] = maps\_gauntlet_log::kv( "points", roster_entry.points );
	fields[2] = maps\_gauntlet_log::kv( "start_round", start_round );
	fields[3] = maps\_gauntlet_log::kv( "map", current_map );
	fields[4] = maps\_gauntlet_log::kv( "carried", carried_label );
	fields[5] = maps\_gauntlet_log::kv( "floor", roster_entry.floor );
	maps\_gauntlet_log::emit( "POINTS_APPLIED", maps\_gauntlet_log::join_fields( fields ) );

	maps\_gauntlet_boons::boon_restore( player, roster_entry.player_key );
	maps\_gauntlet_perks::restore_player_perks( player, current_map );

	if ( maps\_bz_hooks::bz_enabled() )
	{
		maps\_bz_gauntlet_bridge::restore_player_bz_state( player, current_map );
		if ( IsDefined( player.gauntlet_bz_restore_pending ) && player.gauntlet_bz_restore_pending )
		{
			player.bz_deferred_restore_fn = maps\_bz_gauntlet_bridge::restore_player_bz_state;
			player.bz_deferred_restore_map = current_map;
			if ( !IsDefined( player.gauntlet_bz_deferred ) || !player.gauntlet_bz_deferred )
			{
				player.gauntlet_bz_deferred = true;
				level thread restore_player_bz_when_alive( player, current_map );
			}
		}
	}
}

restore_player_bz_when_alive( player, current_map )
{
	player endon( "disconnect" );
	level endon( "end_game" );
	level endon( "gauntlet_stage_clear" );

	while ( IsDefined( player ) && ( !IsAlive( player ) || is_player_spectating( player ) ) )
	{
		player waittill( "spawned_player" );
	}

	if ( IsDefined( player ) )
	{
		player.gauntlet_bz_deferred = false;
		if ( IsDefined( player.gauntlet_bz_restore_pending ) && player.gauntlet_bz_restore_pending )
		{
			maps\_bz_gauntlet_bridge::restore_player_bz_state( player, current_map );
		}
	}
}

// Seam threaded right before round_wait() in round_think() when Gauntlet is enabled.
on_round_started( round_num )
{
	if ( !is_gauntlet_enabled() )
	{
		return;
	}

	if ( !IsDefined( level.gauntlet_zombie_sampled ) || !level.gauntlet_zombie_sampled )
	{
		level thread sample_first_spawned_zombie( round_num );
	}

	if ( maps\_gauntlet_wipe::should_trigger_test_wipe( round_num ) )
	{
		level thread maps\_gauntlet_wipe::maybe_run_test_force_wipe( round_num );
	}
	else if ( maps\_bz_test_seam::gauntlet_test_autoclear() )
	{
		level thread run_test_autoclear( round_num );
	}
}

// Emits ZOMBIE_SPAWNED_SAMPLE once per Stage on the first spawned zombie so
// automated verification inspects real in-engine zombie health and move speed.
sample_first_spawned_zombie( round_num )
{
	level endon( "end_game" );
	level endon( "gauntlet_stage_clear" );

	for ( tries = 0; tries < 600; tries++ )
	{
		if ( IsDefined( level.gauntlet_zombie_sampled ) && level.gauntlet_zombie_sampled )
		{
			return;
		}

		enemies = GetAiSpeciesArray( "axis", "all" );
		for ( i = 0; i < enemies.size; i++ )
		{
			ai = enemies[i];
			if ( !IsDefined( ai ) || !IsAlive( ai ) )
			{
				continue;
			}
			if ( !IsDefined( ai.maxhealth ) || ai.maxhealth <= 0 )
			{
				continue;
			}
			if ( !IsDefined( ai.zombie_move_speed ) )
			{
				continue;
			}

			level.gauntlet_zombie_sampled = true;
			sample_health = ai.health;
			if ( !IsDefined( sample_health ) || sample_health <= 0 )
			{
				sample_health = ai.maxhealth;
			}

			fields = [];
			fields[0] = maps\_gauntlet_log::kv( "round", round_num );
			fields[1] = maps\_gauntlet_log::kv( "health", sample_health );
			fields[2] = maps\_gauntlet_log::kv( "move_speed", ai.zombie_move_speed );
			maps\_gauntlet_log::emit( "ZOMBIE_SPAWNED_SAMPLE", maps\_gauntlet_log::join_fields( fields ) );
			return;
		}

		wait( 0.05 );
	}
}

// Deterministic test-only helper (disabled by default: gauntlet_test_autoclear=0).
// Lets stock round_spawning() spawn at least one enemy, kills active enemies with
// players[0] as attacker (awarding authentic stock kill points), and clears
// level.zombie_total so stock round_wait() completes naturally.
run_test_autoclear( round_num )
{
	level endon( "end_game" );
	level endon( "gauntlet_stage_clear" );

	// Wait for round_spawning() to set level.zombie_total for this round.
	waited = 0;
	while ( ( !IsDefined( level.zombie_total ) || level.zombie_total <= 0 ) && waited < 60 )
	{
		wait( 0.25 );
		waited++;
	}

	// Wait for at least one enemy to spawn so real kill points are earned.
	waited = 0;
	while ( GetAiSpeciesArray( "axis", "all" ).size == 0 && waited < 80 )
	{
		wait( 0.25 );
		waited++;
	}

	// Allow sample_first_spawned_zombie() to record untouched spawned AI health first.
	sample_wait = 0;
	while ( ( !IsDefined( level.gauntlet_zombie_sampled ) || !level.gauntlet_zombie_sampled ) && sample_wait < 20 )
	{
		wait( 0.05 );
		sample_wait++;
	}

	wait( 0.25 );

	level.zombie_total = 0;

	attempts = 0;
	empty_ticks = 0;
	while ( attempts < 120 )
	{
		if ( IsDefined( level.round_number ) && Int( level.round_number ) != Int( round_num ) )
		{
			break;
		}

		enemies = GetAiSpeciesArray( "axis", "all" );
		if ( enemies.size == 0 )
		{
			empty_ticks++;
			if ( empty_ticks >= 16 )
			{
				break;
			}
			level.zombie_total = 0;
			wait( 0.25 );
			attempts++;
			continue;
		}
		empty_ticks = 0;

		attacker = undefined;
		players = GetPlayers();
		if ( players.size > 0 && IsDefined( players[0] ) )
		{
			attacker = players[0];
		}

		for ( i = 0; i < enemies.size; i++ )
		{
			enemy = enemies[i];
			if ( IsDefined( enemy ) && IsAlive( enemy ) )
			{
				// The test-only autoclear must not delete a hidden Hellhound
				// while stock dog_spawn_fx still holds its entity reference.
				if ( IsDefined( enemy.bz_spawning_dog ) && enemy.bz_spawning_dog )
				{
					continue;
				}
				enemy.allowdeath = true;
				if ( IsDefined( attacker ) )
				{
					enemy DoDamage( enemy.health + 666, enemy.origin, attacker );
				}
				else
				{
					enemy DoDamage( enemy.health + 666, enemy.origin );
				}
			}
		}

		level.zombie_total = 0;
		wait( 0.25 );
		attempts++;
	}
}

// Seam called inside round_think() immediately after round_wait() completes and
// BEFORE level.round_number++ / next round spawning.
// Returns true when Stage Clear triggers (halting round_think), false otherwise.
on_round_completed( completed_round )
{
	if ( !is_gauntlet_enabled() )
	{
		return false;
	}

	if ( IsDefined( level.intermission ) && level.intermission )
	{
		return true;
	}

	if ( IsDefined( level.gauntlet_stage_cleared ) && level.gauntlet_stage_cleared )
	{
		return true;
	}

	if ( !IsDefined( level.gauntlet_effective_target_round ) )
	{
		return false;
	}

	if ( IsDefined( level.gauntlet_bounty_end_fn ) )
	{
		[[ level.gauntlet_bounty_end_fn ]]( completed_round );
	}

	if ( !maps\_gauntlet_rules::is_target_round_reached( completed_round, level.gauntlet_effective_target_round ) )
	{
		// Mid-Stage round-end checkpoint so any player who disconnects before
		// Stage Clear still has an up-to-date point balance in the host ledger.
		checkpoint_all_players_points();
		return false;
	}

	if ( IsDefined( level.gauntlet_bounty_close_fn ) )
	{
		[[ level.gauntlet_bounty_close_fn ]]();
	}
	level.gauntlet_stage_cleared = true;
	level notify( "gauntlet_stage_clear" );

	handle_stage_clear( completed_round );
	return true;
}

checkpoint_all_players_points()
{
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		player = players[i];
		if ( !IsDefined( player ) )
		{
			continue;
		}
		register_player_tracking( player );
		guid = get_player_guid( player );
		name = get_player_name( player );
		// A1/S2/A6: Preserve carried points and perks if this player is still mid-init
		// (or reconnecting before apply_player_starting_points has completed).
		points_pending = ( !IsDefined( player.gauntlet_points_applied ) || !player.gauntlet_points_applied ) &&
			( ( IsDefined( player.gauntlet_points_initializing ) && player.gauntlet_points_initializing ) ||
			  maps\_gauntlet_state::is_player_marked_disconnected( guid, name ) );
		if ( points_pending )
		{
			if ( !IsDefined( player.gauntlet_perks_applied ) || !player.gauntlet_perks_applied )
			{
				player.gauntlet_perks_deferred = true;
			}
		}
		else
		{
			pts = get_player_score_safe( player );
			save_player_points( guid, name, pts );
		}
		maps\_gauntlet_perks::snapshot_player_perks( player, get_current_map_name() );
		if ( maps\_bz_hooks::bz_enabled() )
		{
			if ( ( !IsDefined( player.gauntlet_bz_restored ) || !player.gauntlet_bz_restored ) &&
				maps\_gauntlet_state::is_player_marked_disconnected( guid, name ) )
			{
				player.gauntlet_bz_restore_pending = true;
			}
			maps\_bz_gauntlet_bridge::snapshot_player_bz_state( player, get_current_map_name() );
		}
	}
}

protect_players_for_stage_clear()
{
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		player = players[i];
		if ( !IsDefined( player ) )
		{
			continue;
		}

		if ( is_player_spectating( player ) )
		{
			continue;
		}

		if ( IsAlive( player ) && player maps\_laststand::player_is_in_laststand() )
		{
			// Delete revivetrigger cleanly so stock _laststand::revive_do_revive() unwinds
			// naturally (restoring any active reviver's weapons/offhands/cycling) and
			// revive_trigger_think() exits via our injected !IsDefined(self.revivetrigger) guard.
			player.beingrevived = false;
			if ( IsDefined( player.revivetrigger ) )
			{
				player.revivetrigger.beingRevived = 0;
				player.revivetrigger Delete();
				player.revivetrigger = undefined;
			}
			player reviveplayer();
			maps\_utility::setClientSysState( "lsm", "0", player );
			// Give back stock Last Stand saved weapons BEFORE player_revived and the Stage Clear
			// snapshot so Elemental Weapons and Mule Kick revive-strip ordering both see the
			// restored loadout rather than the temporary Last Stand pistol.
			if ( IsDefined( player.weaponInventory ) )
			{
				player maps\_laststand::laststand_giveback_player_weapons();
			}
			// Run the idempotent BZ revive strip synchronously before snapshot_all_players_points()
			// so excess Mule Kick weapons cannot survive into the next Stage ledger if WaW defers
			// the notified watcher thread until the next frame.
			if ( maps\_bz_hooks::bz_enabled() )
			{
				maps\_bz_perks::bz_perks_on_player_revived( player, player );
			}
			player notify( "player_revived" );
			player.ignoreme = false;
		}

		if ( IsAlive( player ) )
		{
			player EnableInvulnerability();
		}
	}
}

snapshot_all_players_points( current_map )
{
	// Reset previous Stage's spectator list so only players currently dead or
	// spectating at THIS Stage Clear are tagged for the upcoming Stage.
	maps\_gauntlet_state::clear_spectator_players();

	// GetPlayers() returns all connected players including downed and spectating players.
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		player = players[i];
		if ( !IsDefined( player ) )
		{
			continue;
		}

		guid = get_player_guid( player );
		name = get_player_name( player );
		player_key = maps\_gauntlet_state::make_player_key( guid, name );
		points_pending = ( !IsDefined( player.gauntlet_points_applied ) || !player.gauntlet_points_applied ) &&
			( ( IsDefined( player.gauntlet_points_initializing ) && player.gauntlet_points_initializing ) ||
			  maps\_gauntlet_state::is_player_marked_disconnected( guid, name ) );
		if ( points_pending )
		{
			if ( !IsDefined( player.gauntlet_perks_applied ) || !player.gauntlet_perks_applied )
			{
				player.gauntlet_perks_deferred = true;
			}
		}
		else
		{
			maps\_gauntlet_boons::boon_earn( player_key );
			pts = get_player_score_safe( player );
			save_player_points( guid, name, pts );

			fields = [];
			fields[0] = maps\_gauntlet_log::kv( "player", player_key );
			fields[1] = maps\_gauntlet_log::kv( "points", pts );
			fields[2] = maps\_gauntlet_log::kv( "map", current_map );
			maps\_gauntlet_log::emit( "POINTS_SAVED", maps\_gauntlet_log::join_fields( fields ) );
		}

		if ( is_player_spectating( player ) )
		{
			maps\_gauntlet_state::mark_player_spectator( guid, name );
		}

		maps\_gauntlet_perks::snapshot_player_perks( player, current_map );
		if ( maps\_bz_hooks::bz_enabled() &&
			( !IsDefined( player.gauntlet_bz_restored ) || !player.gauntlet_bz_restored ) &&
			maps\_gauntlet_state::is_player_marked_disconnected( guid, name ) )
		{
			player.gauntlet_bz_restore_pending = true;
		}
	}
	maps\_bz_gauntlet_bridge::save_all_players_bz_state( current_map );
}

handle_stage_clear( completed_round )
{
	level.gauntlet_stage_clearing = true;
	current_map = get_current_map_name();
	prev_state = level.gauntlet_state;
	prev_info = level.gauntlet_stage_info;

	// Protect squad during Stage Clear banner (revive downed players + invulnerability)
	// so nobody can bleed out or wipe during the 5s celebration.
	protect_players_for_stage_clear();

	if ( maps\_bz_hooks::bz_enabled() )
	{
		maps\_bz_gauntlet_bridge::close_all_bz_station_menus();
	}

	snapshot_all_players_points( current_map );

	rounds_cleared = compute_rounds_cleared_in_stage( prev_info.start_round, completed_round );
	next_state = maps\_gauntlet_state::advance_run_state( prev_state, rounds_cleared, completed_round );
	next_info = maps\_gauntlet_rules::get_stage_info( next_state.stage, next_state.current_map, next_state.start_round, next_state.target_round );

	// Populate Co-op lobby handoff dvars for Ticket #8 UI and post-transition checks.
	maps\_gauntlet_state::set_lobby_handoff_dvars( next_info );
	maps\_gauntlet_transition::push_client_handoff();

	level.gauntlet_state = next_state;

	clear_fields = [];
	clear_fields[0] = "cycle=" + prev_state.cycle;
	clear_fields[1] = "stage=" + prev_state.stage;
	clear_fields[2] = maps\_gauntlet_log::kv( "map", current_map );
	clear_fields[3] = maps\_gauntlet_log::kv( "completed_round", completed_round );
	clear_fields[4] = maps\_gauntlet_log::kv( "next_cycle", next_state.cycle );
	clear_fields[5] = maps\_gauntlet_log::kv( "next_stage", next_state.stage );
	clear_fields[6] = maps\_gauntlet_log::kv( "next_map", next_info.map_name );
	maps\_gauntlet_log::emit( "STAGE_CLEAR", maps\_gauntlet_log::join_fields( clear_fields ) );

	banner_delay = resolve_banner_delay();
	show_stage_clear_banner( prev_state, prev_info, next_state, next_info, banner_delay );

	execute_stage_transition( next_state, next_info );
}

create_banner_line( y_offset, font_scale, color )
{
	hud = NewHudElem();
	hud.alignX = "center";
	hud.alignY = "middle";
	hud.horzAlign = "center";
	hud.vertAlign = "middle";
	hud.x = 0;
	hud.y = y_offset;
	hud.foreground = true;
	hud.sort = 10;
	hud.hidewheninmenu = false;
	hud.fontScale = font_scale;
	hud.color = color;
	hud.alpha = 0;
	return hud;
}

show_stage_clear_banner( prev_state, prev_info, next_state, next_info, duration )
{
	title = create_banner_line( -36, 3.0, ( 1.0, 0.85, 0.25 ) );
	title SetText( "STAGE CLEAR" );

	completed_line = create_banner_line( 0, 1.8, ( 1.0, 1.0, 1.0 ) );
	completed_line SetText( "Cycle " + prev_state.cycle + " - Stage " + prev_state.stage + " (" + prev_info.display_name + ") Complete" );

	next_line = create_banner_line( 26, 1.6, ( 0.85, 0.95, 1.0 ) );
	next_line SetText( "Next: " + next_info.display_name + " - C" + next_state.cycle + " S" + next_state.stage );

	fade_in = 0.4;
	if ( duration < 1.0 )
	{
		fade_in = duration * 0.25;
	}

	title FadeOverTime( fade_in );
	title.alpha = 1;
	completed_line FadeOverTime( fade_in );
	completed_line.alpha = 1;
	next_line FadeOverTime( fade_in );
	next_line.alpha = 1;

	hold_time = duration - fade_in;
	if ( hold_time > 0.25 )
	{
		wait( hold_time - 0.25 );
	}
	else if ( hold_time > 0 )
	{
		wait( hold_time );
	}

	title FadeOverTime( 0.25 );
	title.alpha = 0;
	completed_line FadeOverTime( 0.25 );
	completed_line.alpha = 0;
	next_line FadeOverTime( 0.25 );
	next_line.alpha = 0;

	wait( 0.25 );

	title Destroy();
	completed_line Destroy();
	next_line Destroy();
}

execute_stage_transition( next_state, next_info )
{
	if ( !maps\_gauntlet_transition::use_coop_path() )
	{
		maps\_gauntlet_transition::log_path( "stage_clear", "solo_changelevel", next_info.map_name );

		trans_fields = [];
		trans_fields[0] = maps\_gauntlet_log::kv( "mode", "solo" );
		trans_fields[1] = maps\_gauntlet_log::kv( "next_map", next_info.map_name );
		trans_fields[2] = maps\_gauntlet_log::kv( "next_cycle", next_state.cycle );
		trans_fields[3] = maps\_gauntlet_log::kv( "next_stage", next_state.stage );
		maps\_gauntlet_log::emit( "STAGE_TRANSITION", maps\_gauntlet_log::join_fields( trans_fields ) );

		if ( !maps\_gauntlet_transition::switch_map_package( next_info.map_name ) )
		{
			ChangeLevel( next_info.map_name, false );
		}
	}
	else
	{
		execute_coop_stage_transition( next_state, next_info );
	}
}

// Co-op Stage Transition (#130): default real parties to the lobby hand-back,
// retain the explicit host override and advance in place without a real party.
execute_coop_stage_transition( next_state, next_info )
{
	players = GetPlayers();
	player_count = players.size;

	trans_fields = [];
	trans_fields[0] = maps\_gauntlet_log::kv( "mode", "coop" );
	trans_fields[1] = maps\_gauntlet_log::kv( "next_map", next_info.map_name );
	trans_fields[2] = maps\_gauntlet_log::kv( "next_cycle", next_state.cycle );
	trans_fields[3] = maps\_gauntlet_log::kv( "next_stage", next_state.stage );
	trans_fields[4] = maps\_gauntlet_log::kv( "player_count", player_count );
	maps\_gauntlet_log::emit( "STAGE_TRANSITION", maps\_gauntlet_log::join_fields( trans_fields ) );

	maps\_gauntlet_transition::stage_handoff( next_info.map_name );
}

// Seam called inside end_game() immediately after level.intermission = true when
// Gauntlet is enabled. Ticket #7 extends this to render the Run Summary overlay
// and return true to replace the stock game-over flow.
on_end_game()
{
	if ( !is_gauntlet_enabled() )
	{
		return false;
	}

	maps\_gauntlet_hud::destroy_gauntlet_hud( "gauntlet_run_wipe" );
	return maps\_gauntlet_wipe::handle_team_wipe();
}
