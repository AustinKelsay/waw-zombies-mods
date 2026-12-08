// Base Zombies 4-Class System (Call of Duty: WaW 1.7, ADR-0008).
// Implements Field Medic, Titan, Assassin, and Broker:
//   - 7,000 pts at the Class Altar, 1 active at a time, swappable
//   - Permanent per match (never lost on player down or bleedout), kept through
//     every death-like event by hooks at each engine reset point plus a narrow
//     0.5 s watchdog (ADR-0010)
//   - Clean teardown of prior Class modifiers and child threads on swap
//   - Compact ASCII Class HUD badge on the top-right lane with zero leaks
//
// Strictly WaW 1.7 GSC compliant:
//   - Indexed for-loops only (zero foreach).
//   - Never attach endon() inside functions called synchronously from parent
//     or engine loops; all endon()/waittill() loops live in child threads.
//   - Complete state cleanup and telemetry before firing terminating notifies.
//   - ASCII-only HUD strings and BZ_EVENT telemetry.

// ---------------------------------------------------------------------------
// Module Registration (Idempotent, Gate: "classes")
// ---------------------------------------------------------------------------

bz_classes_register()
{
	if ( IsDefined( level.bz_classes_registered ) && level.bz_classes_registered )
	{
		return;
	}
	level.bz_classes_registered = true;

	bz_register_hook( "pre_init", ::bz_classes_pre_init, "classes" );
	bz_register_hook( "init", ::bz_classes_init, "classes" );
	bz_register_hook( "player_connect", ::bz_classes_on_player_connect, "classes" );
	bz_register_hook( "player_spawned", ::bz_classes_on_player_spawned, "classes" );
	bz_register_hook( "player_downed", ::bz_classes_on_player_downed, "classes" );
	bz_register_hook( "player_revived", ::bz_classes_on_player_revived, "classes" );
	bz_register_hook( "player_revive_settled", ::bz_classes_on_revive_settled, "classes" );
	bz_register_hook( "end_game", ::bz_classes_on_end_game, "classes" );
	bz_register_hook( "item_purchased", ::bz_classes_on_item_purchased, "classes" );
	bz_register_hook( "actor_damage", ::bz_classes_on_actor_damage, "classes" );
	bz_register_hook( "points_modify", ::bz_classes_on_points_modify, "classes" );
	bz_register_hook( "box_cost_modify", ::bz_classes_on_box_cost_modify, "classes" );
}

// ---------------------------------------------------------------------------
// Shared Helpers
// ---------------------------------------------------------------------------

bz_class_player_is_downed( player )
{
	if ( !IsDefined( player ) )
	{
		return true;
	}
	if ( IsDefined( player.bz_is_downed ) && player.bz_is_downed )
	{
		return true;
	}
	if ( IsDefined( player.revivetrigger ) )
	{
		return true;
	}
	if ( IsDefined( player.laststand ) && player.laststand )
	{
		return true;
	}
	return false;
}

bz_class_ensure_player_fields( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}

	maps\_bz_state::bz_state_ensure_init( player );

	if ( !IsDefined( player.bz_active_class_applied ) )
	{
		player.bz_active_class_applied = "";
	}
	if ( !IsDefined( player.bz_aggro_weight ) )
	{
		player.bz_aggro_weight = 1.0;
	}
	if ( !IsDefined( player.bz_titan_stationary_time ) )
	{
		player.bz_titan_stationary_time = 0.0;
	}
	if ( !IsDefined( player.bz_titan_is_stationary ) )
	{
		player.bz_titan_is_stationary = false;
	}
	if ( !IsDefined( player.bz_assassin_last_backstab_ms ) )
	{
		player.bz_assassin_last_backstab_ms = 0;
	}
	if ( !IsDefined( player.bz_ghost_zombies ) )
	{
		player.bz_ghost_zombies = [];
	}
	if ( !IsDefined( player.bz_class_hud_text ) )
	{
		player.bz_class_hud_text = "";
	}
	if ( !IsDefined( player.bz_instant_revive ) )
	{
		player.bz_instant_revive = false;
	}
	if ( !IsDefined( player.bz_is_downed ) )
	{
		player.bz_is_downed = false;
	}
	if ( !IsDefined( player.bz_class_beats ) )
	{
		player.bz_class_beats = [];
	}
	if ( !IsDefined( player.bz_class_applied_ms ) )
	{
		player.bz_class_applied_ms = 0;
	}
	return true;
}

bz_class_get_zombies_safe()
{
	zombies = GetAiSpeciesArray( "axis", "all" );
	if ( !IsDefined( zombies ) )
	{
		return [];
	}
	return zombies;
}

bz_classes_pre_init()
{
	if ( !bz_classes_enabled() )
	{
		return;
	}
	if ( IsDefined( level.bz_classes_precached ) && level.bz_classes_precached )
	{
		return;
	}
	level.bz_classes_precached = true;
	PrecacheShader( "bz_icon_class_medic" );
	PrecacheShader( "bz_icon_class_titan" );
	PrecacheShader( "bz_icon_class_assassin" );
	PrecacheShader( "bz_icon_class_broker" );
}

bz_class_format_hud_text( class_id )
{
	id = bz_normalize_id( class_id );
	if ( id == "medic" )
	{
		return "CLASS: FIELD MEDIC";
	}
	if ( id == "titan" )
	{
		return "CLASS: TITAN";
	}
	if ( id == "assassin" )
	{
		return "CLASS: ASSASSIN";
	}
	if ( id == "broker" )
	{
		return "CLASS: BROKER";
	}
	return "";
}

// ---------------------------------------------------------------------------
// Per-Player Class Shield Icon (Bottom-Left) + Dynamic Status Relay (Zero Leaks)
// ---------------------------------------------------------------------------

bz_class_get_icon_shader( class_id )
{
	id = bz_normalize_id( class_id );
	if ( id == "medic" || id == "titan" || id == "assassin" || id == "broker" )
	{
		return "bz_icon_class_" + id;
	}
	return "";
}

bz_class_format_dynamic_status( player )
{
	if ( !IsDefined( player ) )
	{
		return "";
	}
	active_class = bz_state_get_class( player );
	if ( active_class == "titan" && IsDefined( player.bz_titan_is_stationary ) && player.bz_titan_is_stationary )
	{
		return "2X DMG";
	}
	return "";
}

bz_class_update_hud( player )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) )
	{
		return undefined;
	}

	bz_class_ensure_player_fields( player );
	active_class = bz_state_get_class( player );
	if ( active_class == "" )
	{
		bz_class_destroy_hud( player );
		if ( IsDefined( level.bz_perks_registered ) && level.bz_perks_registered && GetDvarInt( "bz_perks_enabled" ) == 1 )
		{
			bz_class_sync_perks_hud( player );
		}
		return undefined;
	}

	shader = bz_class_get_icon_shader( active_class );
	if ( shader == "" )
	{
		bz_class_destroy_hud( player );
		return undefined;
	}

	// Bottom-left Class Heraldic Shield (28x28u at x=12, y=-118 above perk icon row)
	if ( !IsDefined( player.bz_class_icon_hud ) )
	{
		icon = NewClientHudElem( player );
		icon.alignX = "left";
		icon.alignY = "bottom";
		icon.horzAlign = "left";
		icon.vertAlign = "bottom";
		icon.x = 12;
		icon.y = -118;
		icon.foreground = true;
		icon.sort = 4;
		icon.hidewheninmenu = true;
		icon.alpha = 0.95;
		player.bz_class_icon_hud = icon;
		player.bz_class_icon_shader = "";
		if ( !IsDefined( level.bz_class_hud_elems ) )
		{
			level.bz_class_hud_elems = [];
		}
		level.bz_class_hud_elems[level.bz_class_hud_elems.size] = icon;
	}

	player.bz_class_icon_hud.alpha = 0.95;
	if ( !IsDefined( player.bz_class_icon_shader ) || player.bz_class_icon_shader != shader )
	{
		player.bz_class_icon_hud SetShader( shader, 28, 28 );
		player.bz_class_icon_shader = shader;
	}

	// Dynamic class status readouts (2X DMG) feed the consolidated
	// STATUS lane at y(50): delegated to _bz_perks when registered & enabled, or rendered directly otherwise.
	if ( IsDefined( level.bz_perks_registered ) && level.bz_perks_registered && GetDvarInt( "bz_perks_enabled" ) == 1 )
	{
		if ( IsDefined( player.bz_class_hud ) )
		{
			player.bz_class_hud.alpha = 0;
			player.bz_class_hud_text = "";
		}
		bz_class_sync_perks_hud( player );
		return player.bz_class_icon_hud;
	}

	dyn = bz_class_format_dynamic_status( player );
	if ( dyn == "" )
	{
		if ( IsDefined( player.bz_class_hud ) )
		{
			player.bz_class_hud.alpha = 0;
			player.bz_class_hud_text = "";
		}
		return player.bz_class_icon_hud;
	}

	status_text = "STATUS: " + dyn;
	if ( !IsDefined( player.bz_class_hud ) )
	{
		hud = NewClientHudElem( player );
		hud.alignX = "right";
		hud.alignY = "top";
		hud.horzAlign = "right";
		hud.vertAlign = "top";
		hud.x = -12;
		hud.y = maps\_bz_hooks::bz_get_hud_lane_y( 50 );
		hud.foreground = true;
		hud.sort = 6;
		hud.hidewheninmenu = true;
		hud.fontScale = 1.15;
		hud.color = ( 0.90, 0.92, 0.98 );
		hud.alpha = 0.92;
		player.bz_class_hud = hud;
		player.bz_class_hud_text = "";
		if ( !IsDefined( level.bz_class_hud_elems ) )
		{
			level.bz_class_hud_elems = [];
		}
		level.bz_class_hud_elems[level.bz_class_hud_elems.size] = hud;
	}

	player.bz_class_hud.alpha = 0.92;
	if ( !IsDefined( player.bz_class_hud_text ) || player.bz_class_hud_text != status_text )
	{
		player.bz_class_hud SetText( status_text );
		player.bz_class_hud_text = status_text;
	}

	return player.bz_class_icon_hud;
}

bz_class_destroy_hud( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}

	destroyed = false;
	if ( IsDefined( player.bz_class_icon_hud ) )
	{
		icon = player.bz_class_icon_hud;
		player.bz_class_icon_hud = undefined;
		if ( IsDefined( level.bz_class_hud_elems ) )
		{
			for ( i = 0; i < level.bz_class_hud_elems.size; i++ )
			{
				if ( IsDefined( level.bz_class_hud_elems[i] ) && level.bz_class_hud_elems[i] == icon )
				{
					level.bz_class_hud_elems[i] = undefined;
				}
			}
		}
		icon Destroy();
		destroyed = true;
	}
	player.bz_class_icon_shader = "";

	if ( IsDefined( player.bz_class_hud ) )
	{
		hud = player.bz_class_hud;
		player.bz_class_hud = undefined;
		if ( IsDefined( level.bz_class_hud_elems ) )
		{
			for ( i = 0; i < level.bz_class_hud_elems.size; i++ )
			{
				if ( IsDefined( level.bz_class_hud_elems[i] ) && level.bz_class_hud_elems[i] == hud )
				{
					level.bz_class_hud_elems[i] = undefined;
				}
			}
		}
		hud Destroy();
		destroyed = true;
	}
	player.bz_class_hud_text = "";
	return destroyed;
}

// ---------------------------------------------------------------------------
// Lifecycle Hooks
// ---------------------------------------------------------------------------

bz_classes_init()
{
	if ( !bz_classes_enabled() )
	{
		return;
	}

	if ( IsDefined( level.bz_classes_initialized ) && level.bz_classes_initialized )
	{
		return;
	}
	level.bz_classes_initialized = true;

	level.bz_class_hud_elems = [];
}

bz_classes_on_player_connect( player )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) )
	{
		return;
	}

	bz_class_ensure_player_fields( player );
	if ( !IsDefined( player.bz_class_disconnect_watched ) || !player.bz_class_disconnect_watched )
	{
		player.bz_class_disconnect_watched = true;
		player thread bz_class_watch_disconnect();
	}
	if ( !IsDefined( player.bz_class_watchdog_started ) || !player.bz_class_watchdog_started )
	{
		player.bz_class_watchdog_started = true;
		player thread bz_class_watchdog_loop();
	}
	bz_class_ledger_restore( player );
}

bz_class_watch_disconnect()
{
	level endon( "end_game" );
	self waittill( "disconnect" );
	bz_class_on_disconnect( self );
}

bz_class_on_disconnect( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}

	prev_class = "";
	if ( IsDefined( player.bz_active_class_applied ) )
	{
		prev_class = player.bz_active_class_applied;
	}
	if ( prev_class != "" )
	{
		bz_class_teardown( player, prev_class );
	}
	bz_class_destroy_hud( player );
	bz_class_ledger_mark_away( player );
	player.bz_class_disconnect_watched = false;
}

bz_classes_on_player_spawned( player )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) )
	{
		return;
	}

	bz_class_ensure_player_fields( player );
	player.bz_is_downed = false;

	// NEVER clear active Class on spawn/revive; re-apply passives cleanly.
	active_class = bz_state_get_class( player );
	if ( active_class != "" )
	{
		bz_class_apply( player, active_class );
		bz_class_update_hud( player );
	}
}

bz_classes_on_player_downed( player )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) )
	{
		return;
	}

	bz_class_ensure_player_fields( player );
	player.bz_is_downed = true;

	// NEVER clear player.bz_class on down/bleedout.
	// Only suspend transient combat states cleanly.
	player.bz_titan_stationary_time = 0.0;
	player.bz_titan_is_stationary = false;
	bz_titan_clear_aggro_bias( player );
	bz_assassin_restore_contents( player );
	if ( bz_state_get_class( player ) != "" )
	{
		bz_class_update_hud( player );
	}
}

bz_classes_on_player_revived( player, reviver )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) )
	{
		return;
	}

	bz_class_ensure_player_fields( player );
	player.bz_is_downed = false;

	active_class = bz_state_get_class( player );
	if ( active_class != "" )
	{
		bz_class_apply( player, active_class );
		bz_class_update_hud( player );
	}
}

bz_classes_on_end_game()
{
	players = GetPlayers();
	if ( IsDefined( players ) )
	{
		for ( i = 0; i < players.size; i++ )
		{
			p = players[i];
			if ( IsDefined( p ) )
			{
				prev = "";
				if ( IsDefined( p.bz_active_class_applied ) )
				{
					prev = p.bz_active_class_applied;
				}
				if ( prev != "" )
				{
					bz_class_teardown( p, prev );
				}
				bz_class_destroy_hud( p );
			}
		}
	}

	if ( IsDefined( level.bz_class_hud_elems ) )
	{
		for ( i = 0; i < level.bz_class_hud_elems.size; i++ )
		{
			elem = level.bz_class_hud_elems[i];
			if ( IsDefined( elem ) )
			{
				elem Destroy();
			}
		}
		level.bz_class_hud_elems = [];
	}

	level.bz_classes_initialized = false;
}

// ---------------------------------------------------------------------------
// Class Equip / Swap Teardown & Apply
// ---------------------------------------------------------------------------

bz_classes_on_item_purchased( ctx )
{
	if ( !bz_classes_enabled() || !IsDefined( ctx ) || !IsDefined( ctx.player ) )
	{
		return;
	}

	cat = bz_normalize_id( ctx.category );
	if ( cat != "class" )
	{
		return;
	}

	player = ctx.player;
	bz_class_ensure_player_fields( player );

	new_class = bz_normalize_id( ctx.item_id );
	if ( !bz_is_valid_class( new_class ) )
	{
		return;
	}

	previous_class = "";
	if ( IsDefined( ctx.result ) && IsDefined( ctx.result.previous_class ) )
	{
		previous_class = bz_normalize_id( ctx.result.previous_class );
	}
	if ( previous_class == "" && IsDefined( player.bz_active_class_applied ) && player.bz_active_class_applied != new_class )
	{
		previous_class = player.bz_active_class_applied;
	}

	if ( previous_class != "" )
	{
		bz_class_teardown( player, previous_class );
	}

	bz_class_apply( player, new_class );
	bz_class_update_hud( player );
	bz_class_ledger_record( player, new_class );

	swapped = ( previous_class != "" );
	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "class", new_class );
	fields[2] = bz_log_kv( "previous", previous_class );
	fields[3] = bz_log_kv( "swapped", maps\_bz_hooks::bz_bool_int( swapped ) );
	bz_log_emit( "CLASS_EQUIPPED", bz_log_join( fields ) );
}

bz_class_teardown( player, previous_class )
{
	if ( !IsDefined( player ) )
	{
		return;
	}

	bz_class_ensure_player_fields( player );
	prev = bz_normalize_id( previous_class );

	// Clean up all modifiers BEFORE notifying child threads to stop.
	if ( prev == "medic" )
	{
		player.bz_revive_time = undefined;
		player.bz_instant_revive = false;
	}
	else if ( prev == "titan" )
	{
		maps\_bz_hooks::bz_clear_max_health_mult( player, "bz_class_titan" );
		player.bz_aggro_weight = 1.0;
		player.threatbias = 0;
		player.bz_titan_stationary_time = 0.0;
		player.bz_titan_is_stationary = false;
		bz_titan_clear_aggro_bias( player );
		bz_class_recompute_max_health( player );
	}
	else if ( prev == "assassin" )
	{
		bz_assassin_restore_contents( player );
	}

	player.bz_active_class_applied = "";
	player notify( "bz_class_changed" );
}

bz_class_apply( player, class_id )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) )
	{
		return false;
	}

	bz_class_ensure_player_fields( player );
	id = bz_normalize_id( class_id );
	if ( !bz_is_valid_class( id ) )
	{
		return false;
	}

	// Terminate any prior loop threads from same-class respawn re-application
	player notify( "bz_class_changed" );
	player.bz_active_class_applied = id;
	player.bz_class_beats = [];
	player.bz_class_applied_ms = GetTime();

	if ( id == "medic" )
	{
		bz_medic_sync_revive_state( player );
		player thread bz_medic_ammo_regen_loop();
		player thread bz_medic_revive_watch();
	}
	else if ( id == "titan" )
	{
		player.bz_aggro_weight = 2.0;
		player.threatbias = 500;
		player.bz_titan_stationary_time = 0.0;
		player.bz_titan_is_stationary = false;
		bz_titan_apply_max_health( player );
		player thread bz_titan_stationary_loop();
		player thread bz_titan_aggro_loop();
	}
	else if ( id == "assassin" )
	{
		// Re-application on respawn/revive must not orphan a saved slip-through contents mask.
		bz_assassin_restore_contents( player );
		player.bz_assassin_last_backstab_ms = 0;
		player thread bz_assassin_ghost_loop();
		player thread bz_assassin_backstab_loop();
	}

	return true;
}

// ---------------------------------------------------------------------------
// Persistence Through Death-Like Events (ADR-0010)
// ---------------------------------------------------------------------------
// The Class itself lives in player.bz_class and nothing but a purchase changes it. Its abilities
// are either read from the Class at use time (revive speed, damage multipliers, Broker points and
// Box price, Backstab and Ghost gating) or held as player state that an engine reset can lose
// (Titan 2x max health and threat bias, the per-Class loop threads, the downed flag, the HUD
// badge). The spawn and revive hooks re-apply that state; bz_class_reassert() puts back only what
// is missing, so running it again never stacks a multiplier or restarts a timer.

// Each Class loop stamps its name every pass. A loop that a script runtime error ended (WaW ends
// only that thread) stops stamping, so the watchdog can tell it from one that is just waiting.
// Titan 2x max health is a keyed multiplier in the shared composition, so applying it again is 2x, never 4x.
bz_titan_apply_max_health( player )
{
	maps\_bz_hooks::bz_set_max_health_mult( player, "bz_class_titan", 2.0 );
	bz_class_recompute_max_health( player );
}

// The one call into the shared max-health composition (WaW 1.7's cross-file reference table is
// nearly full, so Class code routes through this instead of naming it at each call site).
bz_class_recompute_max_health( player )
{
	return maps\_bz_hooks::bz_recompute_player_max_health( player );
}

// A Class loop that dies again right after every restart (a script error on each pass) would make
// the watchdog re-apply the whole Class every few seconds, resetting the Titan stand-still timer
// and the Medic regen counter each time. Each loop gets this many restarts per window.
bz_class_loop_restart_limit()
{
	return 3;
}

bz_class_loop_restart_window_ms()
{
	return 60000;
}

bz_class_loop_budget_init( player )
{
	if ( !IsDefined( player.bz_class_loop_restarts ) )
	{
		player.bz_class_loop_restarts = [];
	}
	if ( !IsDefined( player.bz_class_loop_window_ms ) )
	{
		player.bz_class_loop_window_ms = [];
	}
	if ( !IsDefined( player.bz_class_loop_gaveup ) )
	{
		player.bz_class_loop_gaveup = [];
	}
}

// True while this loop has used up its restarts in the current window.
bz_class_loop_given_up( player, loop_name, now )
{
	bz_class_loop_budget_init( player );
	start = player.bz_class_loop_window_ms[loop_name];
	if ( !IsDefined( start ) || now - start > bz_class_loop_restart_window_ms() )
	{
		return false;
	}
	gave_up = player.bz_class_loop_gaveup[loop_name];
	return IsDefined( gave_up ) && gave_up;
}

// Spends one restart for this loop. Returns false (and logs CLASS_LOOP_GIVEUP once per window)
// once the loop has used its restarts in the current window.
bz_class_loop_take_restart( player, loop_name, now )
{
	bz_class_loop_budget_init( player );
	start = player.bz_class_loop_window_ms[loop_name];
	if ( !IsDefined( start ) || now - start > bz_class_loop_restart_window_ms() )
	{
		player.bz_class_loop_window_ms[loop_name] = now;
		player.bz_class_loop_restarts[loop_name] = 0;
		player.bz_class_loop_gaveup[loop_name] = false;
	}
	count = player.bz_class_loop_restarts[loop_name];
	if ( count >= bz_class_loop_restart_limit() )
	{
		if ( !player.bz_class_loop_gaveup[loop_name] )
		{
			player.bz_class_loop_gaveup[loop_name] = true;
			fields = [];
			fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
			fields[1] = bz_log_kv( "class", bz_state_get_class( player ) );
			fields[2] = bz_log_kv( "loop", loop_name );
			fields[3] = bz_log_kv( "restarts", count );
			bz_log_emit( "CLASS_LOOP_GIVEUP", bz_log_join( fields ) );
		}
		return false;
	}
	player.bz_class_loop_restarts[loop_name] = count + 1;
	return true;
}

// A Class loop with no heartbeat for this long is gone. Every loop beats at least every 0.5 s.
bz_class_loop_stale_ms()
{
	return 3000;
}

bz_class_beat( player, loop_name )
{
	if ( !IsDefined( player.bz_class_beats ) )
	{
		player.bz_class_beats = [];
	}
	player.bz_class_beats[loop_name] = GetTime();
}

bz_class_loop_names( class_id )
{
	names = [];
	id = bz_normalize_id( class_id );
	if ( id == "medic" )
	{
		names[0] = "medic_regen";
		names[1] = "medic_revive";
	}
	else if ( id == "titan" )
	{
		names[0] = "titan_stationary";
		names[1] = "titan_aggro";
	}
	else if ( id == "assassin" )
	{
		names[0] = "assassin_ghost";
		names[1] = "assassin_backstab";
	}
	return names;
}

// The first of the Class's loops with no heartbeat for bz_class_loop_stale_ms(), else "".
// A loop gets the same grace after bz_class_apply() before a missing first beat counts.
bz_class_find_stale_loop( player, class_id, now )
{
	stale_ms = bz_class_loop_stale_ms();
	names = bz_class_loop_names( class_id );
	for ( i = 0; i < names.size; i++ )
	{
		if ( bz_class_loop_given_up( player, names[i], now ) )
		{
			continue;
		}
		last = undefined;
		if ( IsDefined( player.bz_class_beats ) )
		{
			last = player.bz_class_beats[names[i]];
		}
		if ( !IsDefined( last ) )
		{
			last = 0;
			if ( IsDefined( player.bz_class_applied_ms ) )
			{
				last = player.bz_class_applied_ms;
			}
		}
		if ( now - last > stale_ms )
		{
			return names[i];
		}
	}
	return "";
}

// Up and playing: not downed, not a spectator, not between games. Ignores bz_is_downed on purpose,
// so a stale downed flag can be seen and cleared.
bz_class_player_is_up( player )
{
	if ( !IsDefined( player ) || !IsAlive( player ) )
	{
		return false;
	}
	if ( IsDefined( player.sessionstate ) && player.sessionstate != "playing" )
	{
		return false;
	}
	if ( IsDefined( player.revivetrigger ) || ( IsDefined( player.laststand ) && player.laststand ) )
	{
		return false;
	}
	if ( IsDefined( player.is_zombie ) && player.is_zombie )
	{
		return false;
	}
	if ( IsDefined( level.intermission ) && level.intermission )
	{
		return false;
	}
	return true;
}

// Puts back any part of the owned Class that is missing and returns why ("" when all of it was
// there). Idempotent: Titan health is a keyed multiplier (2x, never 4x), and loops restart only
// when they are gone, so a Field Medic's 23 s regen timer is not reset by a healthy check.
// Titan's threat bias is pinned silently: stock rewrites it every 5 s.
bz_class_reassert( player )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) )
	{
		return "";
	}
	bz_class_ensure_player_fields( player );
	cls = bz_state_get_class( player );
	if ( cls == "" )
	{
		return "";
	}

	reason = "";
	if ( player.bz_active_class_applied != cls )
	{
		reason = "not_applied";
	}
	else
	{
		now = GetTime();
		stale = bz_class_find_stale_loop( player, cls, now );
		if ( stale != "" && bz_class_loop_take_restart( player, stale, now ) )
		{
			reason = "loop_" + stale;
		}
	}

	if ( reason != "" )
	{
		prev = player.bz_active_class_applied;
		if ( prev != "" && prev != cls )
		{
			bz_class_teardown( player, prev );
		}
		bz_class_apply( player, cls );
		bz_class_update_hud( player );
	}
	else if ( cls == "titan" )
	{
		mult = undefined;
		if ( IsDefined( player.bz_hp_mult_mods ) )
		{
			mult = player.bz_hp_mult_mods["bz_class_titan"];
		}
		if ( !IsDefined( mult ) || mult != 2.0 )
		{
			bz_titan_apply_max_health( player );
			reason = "titan_health";
		}
		else if ( maps\_bz_hooks::bz_enforce_player_max_health( player ) )
		{
			// An engine reset (reviveplayer(), any health write) drops maxhealth without touching
			// the multiplier table, so check the live value against the composed one too.
			reason = "titan_health";
		}
		if ( !IsDefined( player.bz_aggro_weight ) || player.bz_aggro_weight != 2.0 )
		{
			player.bz_aggro_weight = 2.0;
			reason = "titan_aggro";
		}
		if ( !IsDefined( player.threatbias ) || player.threatbias != 500 )
		{
			// Stock _gameskill (coop_player_threat_bias_adjuster) rewrites every player's threat
			// bias every 5 s, so this is routine, not drift: pin it again without a log line.
			player.threatbias = 500;
		}
	}

	if ( reason != "" )
	{
		fields = [];
		fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
		fields[1] = bz_log_kv( "class", cls );
		fields[2] = bz_log_kv( "reason", reason );
		bz_log_emit( "CLASS_REASSERTED", bz_log_join( fields ) );
	}
	return reason;
}

// Patched stock revive_success(), after reviveplayer(), the weapon giveback and the revive
// trigger's deletion: the player is really up again, so nothing below can be undone by stock.
bz_classes_on_revive_settled( player )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) )
	{
		return "";
	}
	bz_class_ensure_player_fields( player );
	player.bz_is_downed = false;
	return bz_class_reassert( player );
}

bz_class_watchdog_loop()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.5 );
		bz_class_watchdog_tick( self );
	}
}

// One watchdog pass (0.5 s, like the v0.9.13 max-health watchdog): only while the player is up.
bz_class_watchdog_tick( player )
{
	if ( !bz_classes_enabled() || !bz_class_player_is_up( player ) )
	{
		return "";
	}
	bz_class_ensure_player_fields( player );
	if ( bz_state_get_class( player ) == "" )
	{
		return "";
	}

	// Every way out of Last Stand clears this through a revive or spawn hook; if one is ever
	// skipped, a stale flag would switch off every Class passive that skips downed players.
	unstuck = false;
	if ( player.bz_is_downed )
	{
		player.bz_is_downed = false;
		unstuck = true;
	}
	reason = bz_class_reassert( player );
	if ( unstuck && reason == "" )
	{
		reason = "stale_downed";
		fields = [];
		fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
		fields[1] = bz_log_kv( "class", bz_state_get_class( player ) );
		fields[2] = bz_log_kv( "reason", reason );
		bz_log_emit( "CLASS_REASSERTED", bz_log_join( fields ) );
	}
	return reason;
}

// Enhanced Mode: a Class is bought once per game. A player who drops and rejoins the same game
// gets it back from this level ledger (the level outlives the player's entity, and a new game is
// a new level). Zombie Gauntlet carries Classes in its own per-Run ledger instead.
bz_class_ledger_active()
{
	return bz_classes_enabled() && GetDvarInt( "gauntlet_enabled" ) != 1;
}

// Same rules as the Gauntlet ledger key (_gauntlet_mode::get_player_guid, then
// _gauntlet_state::make_player_key), kept local because the cross-file reference table is nearly
// full: guid, else xuid; a guid of "", "0" or "-1" is not an identity, so fall back to the name.
bz_class_ledger_key( player )
{
	raw_guid = undefined;
	if ( IsDefined( player.guid ) )
	{
		raw_guid = player.guid;
	}
	else if ( IsDefined( player.xuid ) )
	{
		raw_guid = player.xuid;
	}
	guid = bz_class_ledger_token( raw_guid );
	if ( guid != "" && guid != "0" && guid != "-1" )
	{
		return "g_" + guid;
	}

	name = "";
	if ( IsDefined( player.playername ) && player.playername != "" )
	{
		name = bz_class_ledger_token( player.playername );
	}
	else if ( IsDefined( player.name ) )
	{
		name = bz_class_ledger_token( player.name );
	}
	if ( name != "" )
	{
		return "n_" + name;
	}
	return "";
}

// _gauntlet_state::sanitize_token: drop separators, join the pieces with "_", lower case.
bz_class_ledger_token( raw )
{
	if ( !IsDefined( raw ) )
	{
		return "";
	}
	str = "" + raw;
	if ( str == "" )
	{
		return "";
	}
	parts = StrTok( str, ";=|: \t\r\n" );
	if ( parts.size == 0 )
	{
		return "";
	}
	clean = parts[0];
	for ( i = 1; i < parts.size; i++ )
	{
		clean = clean + "_" + parts[i];
	}
	return tolower( clean );
}

// The owner of this ledger key left the game (set on disconnect, cleared by the restore).
bz_class_ledger_mark_away( player )
{
	if ( !bz_class_ledger_active() || !IsDefined( player ) || !IsDefined( level.bz_class_ledger ) )
	{
		return false;
	}
	key = bz_class_ledger_key( player );
	if ( key == "" || !IsDefined( level.bz_class_ledger[key] ) )
	{
		return false;
	}
	if ( !IsDefined( level.bz_class_ledger_away ) )
	{
		level.bz_class_ledger_away = [];
	}
	level.bz_class_ledger_away[key] = true;
	return true;
}

// True when another connected player shares this ledger key (two clients with one name, or a
// shared bad guid): then neither can prove they are the one who left.
bz_class_ledger_key_shared( player, key )
{
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		other = players[i];
		if ( !IsDefined( other ) || other == player )
		{
			continue;
		}
		if ( bz_class_ledger_key( other ) == key )
		{
			return true;
		}
	}
	return false;
}

bz_class_ledger_record( player, class_id )
{
	if ( !bz_class_ledger_active() || !IsDefined( player ) )
	{
		return false;
	}
	key = bz_class_ledger_key( player );
	if ( key == "" )
	{
		return false;
	}
	if ( !IsDefined( level.bz_class_ledger ) )
	{
		level.bz_class_ledger = [];
	}
	level.bz_class_ledger[key] = bz_normalize_id( class_id );
	return true;
}

bz_class_ledger_restore( player )
{
	if ( !bz_class_ledger_active() || !IsDefined( player ) || !IsDefined( level.bz_class_ledger ) )
	{
		return "";
	}
	if ( bz_state_get_class( player ) != "" )
	{
		return "";
	}
	key = bz_class_ledger_key( player );
	if ( key == "" || !IsDefined( level.bz_class_ledger[key] ) )
	{
		return "";
	}
	// Only the owner coming back: the key's owner must have disconnected, and nobody still in the
	// game may share the key.
	if ( !IsDefined( level.bz_class_ledger_away ) || !IsDefined( level.bz_class_ledger_away[key] )
		|| !level.bz_class_ledger_away[key] )
	{
		return "";
	}
	if ( bz_class_ledger_key_shared( player, key ) )
	{
		return "";
	}
	cls = level.bz_class_ledger[key];
	if ( !bz_is_valid_class( cls ) )
	{
		return "";
	}
	level.bz_class_ledger_away[key] = false;

	// The spawn hook (or the watchdog) applies it once the player is in.
	player.bz_class = cls;
	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "class", cls );
	fields[2] = bz_log_kv( "source", "rejoin" );
	bz_log_emit( "CLASS_RESTORED", bz_log_join( fields ) );
	return cls;
}

// ---------------------------------------------------------------------------
// Combat & Economy Hooks (Populated in Slices 2-4)
// ---------------------------------------------------------------------------

bz_classes_on_actor_damage( zombie, ctx )
{
	if ( !bz_classes_enabled() || !IsDefined( ctx ) )
	{
		return;
	}

	attacker = ctx.attacker;
	if ( !IsDefined( attacker ) || !IsPlayer( attacker ) )
	{
		return;
	}

	class_id = bz_state_get_class( attacker );
	if ( class_id == "titan" )
	{
		if ( IsDefined( attacker.bz_titan_is_stationary ) && attacker.bz_titan_is_stationary && bz_class_is_weapon_damage_mod( ctx.mod ) )
		{
			ctx.damage_mult = ctx.damage_mult * 2.0;
		}
	}
	else if ( class_id == "assassin" )
	{
		if ( bz_assassin_is_headshot_hit( ctx.hit_loc, ctx.mod ) )
		{
			ctx.damage_mult = ctx.damage_mult * 5.0;
		}
	}
}

bz_class_is_weapon_damage_mod( mod_str )
{
	m = bz_normalize_id( mod_str );
	if ( m == "" || m == "mod_falling" || m == "mod_suicide" || m == "mod_trigger_hurt" || m == "mod_unknown" )
	{
		return false;
	}
	return true;
}

// ---------------------------------------------------------------------------
// Class 1: Field Medic (Instant/2x Revive + Passive Reserve Ammo Regen & Ally Trickle)
// ---------------------------------------------------------------------------

bz_medic_player_has_quick_revive( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	if ( maps\_bz_state::bz_state_has_perk( player, "quick_revive" ) )
	{
		return true;
	}
	if ( player HasPerk( "specialty_quickrevive" ) )
	{
		return true;
	}
	return false;
}

bz_medic_is_instant_revive( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	if ( bz_state_get_class( player ) != "medic" )
	{
		return false;
	}
	return bz_medic_player_has_quick_revive( player );
}

bz_medic_get_revive_time( player, base_time )
{
	return maps\_bz_hooks::bz_get_revive_time( player, base_time );
}

bz_medic_sync_revive_state( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	player.bz_revive_time = maps\_bz_hooks::bz_get_revive_time( player, 3.0 );
	player.bz_instant_revive = bz_medic_is_instant_revive( player );
}

bz_medic_is_primary_ammo_weapon( weapon_name )
{
	w = maps\_bz_rules::bz_strip_pap_suffix( weapon_name );
	if ( w == "" || w == "none" || w == "fraggrenade" || w == "stielhandgranate" ||
		w == "zombie_knuckles" || w == "knife" || w == "bowie_knife" || w == "syrette" ||
		w == "bz_blade_boomerang" || w == "bz_portal_grenade" || w == "bz_war_club" ||
		w == "mine_bouncing_betty" || w == "zombie_bowie_flourish" ||
		w == "molotov" || w == "monkey_bomb" || w == "zombie_cymbal_monkey" ||
		IsSubStr( w, "perk_bottle" ) )
	{
		return false;
	}
	return true;
}

bz_medic_try_grant_weapon_ammo( target_player, weap, mag_fraction )
{
	if ( !bz_medic_is_primary_ammo_weapon( weap ) )
	{
		return 0;
	}

	clip_size = Int( WeaponClipSize( weap ) );
	if ( clip_size <= 0 )
	{
		return 0;
	}

	max_stock = maps\_bz_rules::bz_get_canonical_base_reserve( weap, WeaponMaxAmmo( weap ) );
	if ( !IsDefined( max_stock ) || Int( max_stock ) <= 0 )
	{
		return 0;
	}

	has_double_ammo = maps\_bz_state::bz_state_has_apex( target_player, "double_ammo" );
	is_double_pap = maps\_bz_state::bz_state_is_weapon_double_pap( target_player, weap );
	ammo_mult = maps\_bz_rules::bz_calc_reserve_ammo_mult( has_double_ammo, is_double_pap );
	eff_max = Int( max_stock * ammo_mult );

	grant = Int( clip_size * mag_fraction );
	if ( mag_fraction > 0.0 && grant < 1 )
	{
		grant = 1;
	}

	cur_stock = Int( target_player GetWeaponAmmoStock( weap ) );
	engine_max = Int( WeaponMaxAmmo( weap ) );
	norm_w = bz_normalize_id( weap );
	cur_overflow = 0;
	if ( ( engine_max <= 0 || cur_stock <= engine_max ) &&
		IsDefined( target_player.bz_overflow_reserve ) &&
		IsDefined( target_player.bz_overflow_reserve[norm_w] ) )
	{
		cur_overflow = Int( target_player.bz_overflow_reserve[norm_w] );
		if ( cur_overflow < 0 )
		{
			cur_overflow = 0;
		}
	}

	total_cur = cur_stock + cur_overflow;
	if ( total_cur >= eff_max )
	{
		return 0;
	}

	room = eff_max - total_cur;
	added = grant;
	if ( added > room )
	{
		added = room;
	}
	if ( added <= 0 )
	{
		return 0;
	}

	desired_stock = cur_stock + added;
	target_player SetWeaponAmmoStock( weap, desired_stock );
	after_stock = Int( target_player GetWeaponAmmoStock( weap ) );
	stock_gained = after_stock - cur_stock;
	if ( stock_gained < 0 )
	{
		stock_gained = 0;
	}

	to_overflow = added - stock_gained;
	if ( to_overflow > 0 )
	{
		if ( !IsDefined( target_player.bz_overflow_reserve ) )
		{
			target_player.bz_overflow_reserve = [];
		}
		target_player.bz_overflow_reserve[norm_w] = cur_overflow + to_overflow;
	}
	return added;
}

bz_medic_grant_reserve_ammo( target_player, mag_fraction )
{
	if ( !IsDefined( target_player ) || !IsAlive( target_player ) || bz_class_player_is_downed( target_player ) )
	{
		return 0;
	}

	cur_weap = target_player GetCurrentWeapon();
	added = bz_medic_try_grant_weapon_ammo( target_player, cur_weap, mag_fraction );
	if ( added > 0 )
	{
		return added;
	}

	// Held weapon is full or non-primary (e.g. Boomerang/item) -> spill regen into first non-full stowed primary.
	primaries = target_player GetWeaponsListPrimaries();
	if ( !IsDefined( primaries ) )
	{
		return 0;
	}
	cur_norm = bz_normalize_id( cur_weap );
	for ( i = 0; i < primaries.size; i++ )
	{
		pw = primaries[i];
		if ( !IsDefined( pw ) || bz_normalize_id( pw ) == cur_norm )
		{
			continue;
		}
		spilled = bz_medic_try_grant_weapon_ammo( target_player, pw, mag_fraction );
		if ( spilled > 0 )
		{
			return spilled;
		}
	}
	return 0;
}

bz_medic_ammo_regen_tick( medic )
{
	summary = SpawnStruct();
	summary.self_added = 0;
	summary.allies_helped = 0;
	summary.ally_total_added = 0;

	if ( !bz_classes_enabled() || !IsDefined( medic ) )
	{
		return summary;
	}
	if ( !IsAlive( medic ) || bz_class_player_is_downed( medic ) )
	{
		return summary;
	}
	if ( bz_state_get_class( medic ) != "medic" )
	{
		return summary;
	}

	summary.self_added = bz_medic_grant_reserve_ammo( medic, 1.0 );

	aura_radius = 280;
	players = GetPlayers();
	if ( IsDefined( players ) && IsDefined( medic.origin ) )
	{
		for ( i = 0; i < players.size; i++ )
		{
			ally = players[i];
			if ( !IsDefined( ally ) || ally == medic )
			{
				continue;
			}
			if ( !IsAlive( ally ) || bz_class_player_is_downed( ally ) || !IsDefined( ally.origin ) )
			{
				continue;
			}
			if ( Distance( medic.origin, ally.origin ) <= aura_radius )
			{
				ally_added = bz_medic_grant_reserve_ammo( ally, 0.25 );
				if ( ally_added > 0 )
				{
					summary.allies_helped = summary.allies_helped + 1;
					summary.ally_total_added = summary.ally_total_added + ally_added;
				}
			}
		}
	}

	if ( summary.self_added > 0 || summary.allies_helped > 0 )
	{
		fields = [];
		fields[0] = bz_log_kv( "player", bz_get_player_label( medic ) );
		fields[1] = bz_log_kv( "added", summary.self_added );
		fields[2] = bz_log_kv( "allies", summary.allies_helped );
		bz_log_emit( "MEDIC_AMMO_REGEN", bz_log_join( fields ) );
	}

	return summary;
}

bz_medic_ammo_regen_loop()
{
	self endon( "disconnect" );
	self endon( "bz_class_changed" );
	level endon( "end_game" );

	// Half-second slices (one tick every interval, as before) keep the watchdog heartbeat fresh.
	interval = maps\_bz_rules::bz_get_medic_ammo_regen_interval();
	elapsed = 0.0;
	for ( ;; )
	{
		bz_class_beat( self, "medic_regen" );
		wait( 0.5 );
		if ( bz_state_get_class( self ) != "medic" )
		{
			return;
		}
		elapsed = elapsed + 0.5;
		if ( elapsed >= interval )
		{
			elapsed = 0.0;
			bz_medic_ammo_regen_tick( self );
		}
	}
}

bz_medic_revive_watch()
{
	self endon( "disconnect" );
	self endon( "bz_class_changed" );
	level endon( "end_game" );

	for ( ;; )
	{
		bz_class_beat( self, "medic_revive" );
		wait( 0.1 );
		if ( bz_state_get_class( self ) != "medic" )
		{
			return;
		}
		bz_medic_sync_revive_state( self );
	}
}

// ---------------------------------------------------------------------------
// Class 2: Titan (2x HP + 2x Zombie Aggro Priority + 2x Stationary Weapon Damage)
// ---------------------------------------------------------------------------

bz_titan_update_stationary_state( player, dt )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	bz_class_ensure_player_fields( player );

	if ( bz_state_get_class( player ) != "titan" || !IsAlive( player ) || bz_class_player_is_downed( player ) )
	{
		was_lit = ( IsDefined( player.bz_titan_is_stationary ) && player.bz_titan_is_stationary );
		player.bz_titan_stationary_time = 0.0;
		player.bz_titan_is_stationary = false;
		if ( was_lit )
		{
			// Do not leave the 2X DMG readout lit on a downed or dead Titan.
			bz_class_update_hud( player );
		}
		return false;
	}

	step = 0.05;
	if ( IsDefined( dt ) && dt > 0.0 )
	{
		step = dt;
	}

	vel = player GetVelocity();
	vx = 0.0;
	vy = 0.0;
	if ( IsDefined( vel ) )
	{
		vx = vel[0];
		vy = vel[1];
	}
	hspeed_sq = ( vx * vx ) + ( vy * vy );

	// Standing still threshold: horizontal speed < 15 u/s while grounded
	was_stat = ( IsDefined( player.bz_titan_is_stationary ) && player.bz_titan_is_stationary );
	if ( player IsOnGround() && hspeed_sq < 225.0 )
	{
		player.bz_titan_stationary_time = player.bz_titan_stationary_time + step;
		threshold = maps\_bz_rules::bz_get_titan_stationary_threshold();
		if ( player.bz_titan_stationary_time >= threshold )
		{
			player.bz_titan_is_stationary = true;
		}
	}
	else
	{
		player.bz_titan_stationary_time = 0.0;
		player.bz_titan_is_stationary = false;
	}

	if ( player.bz_titan_is_stationary != was_stat )
	{
		bz_class_update_hud( player );
	}
	return player.bz_titan_is_stationary;
}

bz_titan_apply_aggro_bias( titan )
{
	if ( !bz_classes_enabled() || !IsDefined( titan ) )
	{
		return 0;
	}
	if ( !IsAlive( titan ) || bz_class_player_is_downed( titan ) || !IsDefined( titan.origin ) )
	{
		return 0;
	}
	if ( bz_state_get_class( titan ) != "titan" )
	{
		return 0;
	}

	aggro_radius = 512;
	titan_weight = 2.0;
	if ( IsDefined( titan.bz_aggro_weight ) && titan.bz_aggro_weight > 0.0 )
	{
		titan_weight = titan.bz_aggro_weight;
	}

	players = GetPlayers();
	zombies = bz_class_get_zombies_safe();
	biased_count = 0;

	for ( i = 0; i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) )
		{
			continue;
		}
		if ( maps\_bz_hooks::bz_is_spawning_dog( z ) )
		{
			continue;
		}

		dist_titan = Distance( z.origin, titan.origin );
		if ( dist_titan > aggro_radius )
		{
			if ( IsDefined( z.bz_aggro_biased_by ) && z.bz_aggro_biased_by == titan )
			{
				if ( IsDefined( z.favoriteenemy ) && z.favoriteenemy == titan )
				{
					z.favoriteenemy = undefined;
				}
				z.bz_aggro_biased_by = undefined;
			}
			continue;
		}

		titan_eff = dist_titan / titan_weight;
		titan_wins = true;

		if ( IsDefined( players ) )
		{
			for ( j = 0; j < players.size; j++ )
			{
				other = players[j];
				if ( !IsDefined( other ) || other == titan )
				{
					continue;
				}
				if ( !IsAlive( other ) || bz_class_player_is_downed( other ) || !IsDefined( other.origin ) )
				{
					continue;
				}

				other_weight = 1.0;
				if ( IsDefined( other.bz_aggro_weight ) && other.bz_aggro_weight > 0.0 )
				{
					other_weight = other.bz_aggro_weight;
				}
				other_eff = Distance( z.origin, other.origin ) / other_weight;
				if ( other_eff < titan_eff )
				{
					titan_wins = false;
					break;
				}
			}
		}

		if ( titan_wins )
		{
			z.favoriteenemy = titan;
			z.bz_aggro_biased_by = titan;
			biased_count = biased_count + 1;
		}
		else if ( IsDefined( z.bz_aggro_biased_by ) && z.bz_aggro_biased_by == titan )
		{
			if ( IsDefined( z.favoriteenemy ) && z.favoriteenemy == titan )
			{
				z.favoriteenemy = undefined;
			}
			z.bz_aggro_biased_by = undefined;
		}
	}

	return biased_count;
}

bz_titan_clear_aggro_bias( titan )
{
	if ( !IsDefined( titan ) )
	{
		return;
	}
	zombies = bz_class_get_zombies_safe();
	for ( i = 0; i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( IsDefined( z ) && IsDefined( z.favoriteenemy ) && z.favoriteenemy == titan )
		{
			z.favoriteenemy = undefined;
			z.bz_aggro_biased_by = undefined;
		}
	}
}

bz_titan_stationary_loop()
{
	self endon( "disconnect" );
	self endon( "bz_class_changed" );
	level endon( "end_game" );

	for ( ;; )
	{
		bz_class_beat( self, "titan_stationary" );
		wait( 0.05 );
		if ( bz_state_get_class( self ) != "titan" )
		{
			return;
		}
		bz_titan_update_stationary_state( self, 0.05 );
	}
}

bz_titan_aggro_loop()
{
	self endon( "disconnect" );
	self endon( "bz_class_changed" );
	level endon( "end_game" );

	for ( ;; )
	{
		bz_class_beat( self, "titan_aggro" );
		wait( 0.5 );
		if ( bz_state_get_class( self ) != "titan" )
		{
			return;
		}
		bz_titan_apply_aggro_bias( self );
	}
}

bz_classes_on_points_modify( player, ctx )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) || !IsDefined( ctx ) )
	{
		return;
	}

	class_id = bz_state_get_class( player );
	near_broker = bz_broker_is_near_ally( player );
	mult = maps\_bz_rules::bz_calc_points_mult( class_id, near_broker );
	ctx.multiplier = ctx.multiplier * mult;
}

bz_classes_on_box_cost_modify( player, ctx )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) || !IsDefined( ctx ) )
	{
		return;
	}

	class_id = bz_state_get_class( player );
	if ( class_id == "broker" )
	{
		ctx.cost = maps\_bz_rules::bz_calc_box_cost( ctx.cost, class_id );
	}
}

// ---------------------------------------------------------------------------
// Class 3: Assassin Backstab (ADR-0009): a melee swing also hits what is right behind the player
// ---------------------------------------------------------------------------

// "knife", "bowie" or "war_club": the melee the player swings, which sets reach, base damage and cooldown.
// A Boomerang in the Melee Slot is thrown, not swung; while it is out the swing is the knife's.
bz_assassin_melee_kind( player )
{
	slot = maps\_bz_state::bz_state_get_melee_slot( player );
	if ( slot == "war_club" || slot == "bowie" )
	{
		return slot;
	}
	if ( player HasPerk( "specialty_altmelee" ) || ( IsDefined( player.has_altmelee ) && player.has_altmelee ) )
	{
		return "bowie";
	}
	return "knife";
}

bz_assassin_backstab_loop()
{
	self endon( "disconnect" );
	self endon( "bz_class_changed" );
	level endon( "end_game" );

	was_down = false;
	press_ms = -1;
	was_meleeing = self IsMeleeing();
	for ( ;; )
	{
		bz_class_beat( self, "assassin_backstab" );
		wait( 0.05 );
		if ( bz_state_get_class( self ) != "assassin" )
		{
			return;
		}
		now = GetTime();
		pressed = self MeleeButtonPressed();
		if ( pressed && !was_down )
		{
			press_ms = now;
		}
		was_down = pressed;
		if ( press_ms >= 0 && ( now - press_ms ) >= maps\_bz_rules::bz_get_backstab_swing_wait_ms() )
		{
			press_ms = -1;
		}

		// The native swing edge, not a sampled button edge, confirms a real swing (#183).
		// In particular, a delayed swing after another weapon animation or a short/missed
		// button sample must not lose a valid Backstab. A press with no swing still does nothing.
		meleeing = self IsMeleeing();
		if ( meleeing && !was_meleeing )
		{
			// Use the observed press to catch an early native hit. If none was sampled,
			// cover the previous 50 ms poll interval as the earliest possible swing start.
			swing_ms = now - 50;
			if ( press_ms >= 0 )
			{
				swing_ms = press_ms;
			}
			bz_assassin_backstab_begin( self, swing_ms );
			press_ms = -1;
		}
		was_meleeing = meleeing;
	}
}

// A fresh knife or Bowie swing: remember who stands behind now and the swing's earliest observed
// time, then resolve after the forward hit. A War Club swing
// never comes through here: its own smash handles both the front and rear zones in one pass.
bz_assassin_backstab_begin( player, press_ms )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) || !IsAlive( player ) || bz_class_player_is_downed( player ) )
	{
		return undefined;
	}
	if ( IsDefined( player.bz_station_open ) && player.bz_station_open )
	{
		return undefined;
	}

	kind = bz_assassin_melee_kind( player );
	if ( kind == "war_club" )
	{
		return undefined;
	}
	now = GetTime();
	if ( IsDefined( press_ms ) && press_ms >= 0 && press_ms <= now )
	{
		now = press_ms;
	}
	if ( ( now - player.bz_assassin_last_backstab_ms ) < maps\_bz_rules::bz_get_backstab_cooldown_ms( kind ) )
	{
		return undefined;
	}
	player.bz_assassin_last_backstab_ms = now;

	fwd = AnglesToForward( player GetPlayerAngles() );
	victims = [];
	zombies = bz_class_get_zombies_safe();
	for ( i = 0; i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( bz_assassin_backstab_in_range( player, z, kind, fwd ) )
		{
			victims[victims.size] = z;
		}
	}
	if ( victims.size == 0 )
	{
		return undefined;
	}
	player thread bz_assassin_backstab_resolve( kind, fwd, victims, now );
	return victims.size;
}

// A War Club's rear hit joins the smash itself, including status effects, stagger and knockback.
bz_assassin_club_rear_zone( player, z, fwd, is_heavy, landing )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) || bz_state_get_class( player ) != "assassin" || bz_class_player_is_downed( player ) )
	{
		return "";
	}
	return maps\_bz_rules::bz_calc_war_club_rear_zone( is_heavy, landing, fwd[0], fwd[1],
		z.origin[0] - player.origin[0], z.origin[1] - player.origin[1], z.origin[2] - player.origin[2] );
}

bz_assassin_backstab_in_range( player, z, kind, fwd )
{
	if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) || maps\_bz_hooks::bz_is_spawning_dog( z ) )
	{
		return false;
	}
	return maps\_bz_rules::bz_calc_backstab_in_range( kind, fwd[0], fwd[1],
		z.origin[0] - player.origin[0], z.origin[1] - player.origin[1], z.origin[2] - player.origin[2] );
}

// After the forward hit has landed: a zombie this player's own swing already struck is skipped, so one
// swing never strikes it twice. Anyone else's damage (a teammate's bullet) does not cancel the Backstab.
// The rest take the forward swing's damage, through the scripted melee path the forward hit's bonus uses.
bz_assassin_backstab_resolve( kind, fwd, victims, press_ms )
{
	self endon( "disconnect" );
	self endon( "bz_class_changed" );
	level endon( "end_game" );

	wait( maps\_bz_rules::bz_get_backstab_delay_ms() / 1000.0 );
	if ( !IsAlive( self ) || bz_class_player_is_downed( self ) )
	{
		return;
	}

	melee_mult = maps\_bz_state::bz_state_get_melee_damage_mult( self );
	base = maps\_bz_rules::bz_get_backstab_base_damage( kind );
	weapon = "knife";
	if ( kind == "bowie" )
	{
		weapon = "bowie_knife";
	}

	hits = 0;
	total = 0;
	for ( i = 0; i < victims.size; i++ )
	{
		z = victims[i];
		if ( !IsDefined( z ) || !IsAlive( z ) || maps\_bz_hooks::bz_was_hit_by_swing( z, self, press_ms ) )
		{
			continue;
		}
		if ( !bz_assassin_backstab_in_range( self, z, kind, fwd ) )
		{
			continue;
		}
		dmg = maps\_bz_rules::bz_calc_backstab_damage( kind, base, melee_mult );
		dealt = bz_assassin_backstab_strike( self, z, dmg, weapon );
		if ( dealt > 0 )
		{
			hits = hits + 1;
			total = total + dealt;
		}
	}
	bz_assassin_backstab_log( self, kind, hits, total );
}

// One Backstab hit. The status multipliers (Acid Brittle, Cryo Shatter, which thaws the zombie) are the
// scripted melee helper's, the same ones the War Club smash applies; the damage goes out through the
// forward hit's scripted melee path, lethal fallback included. Returns the damage dealt (0 for none).
bz_assassin_backstab_strike( player, z, dmg, weapon )
{
	pos = ( z.origin[0], z.origin[1], z.origin[2] + 36 );
	dmg = maps\_bz_elem_new::bz_elem_new_apply_status_damage_mult( z, dmg, "MOD_MELEE", weapon, player, pos );
	if ( dmg <= 0 )
	{
		return 0;
	}
	PlaySoundAtPosition( "melee_knife_hit_body", pos );
	maps\_bz_hooks::bz_scripted_melee_damage( z, player, dmg, pos, Int( z.health ), true );
	return dmg;
}

bz_assassin_backstab_log( player, kind, hits, total )
{
	if ( hits <= 0 )
	{
		return;
	}
	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "melee", kind );
	fields[2] = bz_log_kv( "hits", hits );
	fields[3] = bz_log_kv( "damage", total );
	bz_log_emit( "ASSASSIN_BACKSTAB", bz_log_join( fields ) );
}

// ---------------------------------------------------------------------------
// Class 3: Assassin (5x Headshot/Critical, Ghost Slip-Through, Backstab; ADR-0008, ADR-0009)
// ---------------------------------------------------------------------------

bz_assassin_is_headshot_hit( hit_loc, mod_str )
{
	loc = bz_normalize_id( hit_loc );
	if ( loc == "head" || loc == "helmet" || loc == "neck" )
	{
		return true;
	}
	m = bz_normalize_id( mod_str );
	if ( m == "mod_head_shot" )
	{
		return true;
	}
	return false;
}

bz_assassin_has_ghosted_zombie( player, zombie )
{
	if ( !IsDefined( player.bz_ghost_zombies ) )
	{
		return false;
	}
	for ( i = 0; i < player.bz_ghost_zombies.size; i++ )
	{
		if ( player.bz_ghost_zombies[i] == zombie )
		{
			return true;
		}
	}
	return false;
}

bz_assassin_acquire_ghost_on_zombie( player, zombie )
{
	if ( !IsDefined( player ) || !IsDefined( zombie ) || !IsAlive( zombie ) )
	{
		return;
	}
	if ( maps\_bz_hooks::bz_is_dog_entity( zombie ) )
	{
		return;
	}
	if ( bz_assassin_has_ghosted_zombie( player, zombie ) )
	{
		return;
	}

	// Never strip zombie contents (doing so makes zombies bulletproof in Solo & Co-op).
	// Apply player-side slip-through contents on the Assassin only while slipping past contact zombies.
	if ( !IsDefined( player.bz_assassin_ghosting ) || !player.bz_assassin_ghosting )
	{
		old_p_contents = player SetContents( 0 );
		player.bz_orig_player_contents = old_p_contents;
		player.bz_assassin_ghosting = true;
	}

	idx = player.bz_ghost_zombies.size;
	player.bz_ghost_zombies[idx] = zombie;
}

// Horizontal distance to a zombie level with the player (within its 72u body height), else undefined.
bz_assassin_get_contact_dist( player, zombie )
{
	dz = player.origin[2] - zombie.origin[2];
	if ( dz > 72.0 || dz < -72.0 )
	{
		return undefined;
	}
	return Distance( ( player.origin[0], player.origin[1], 0 ), ( zombie.origin[0], zombie.origin[1], 0 ) );
}

// The alive non-dog zombie whose standing body (30u around, 72u tall) the player is inside, if any.
bz_assassin_get_overlapping_zombie( player )
{
	zombies = bz_class_get_zombies_safe();
	for ( i = 0; i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) || maps\_bz_hooks::bz_is_dog_entity( z ) )
		{
			continue;
		}
		dist = bz_assassin_get_contact_dist( player, z );
		if ( IsDefined( dist ) && dist < 30.0 )
		{
			return z;
		}
	}
	return undefined;
}

bz_assassin_unwedge_player_if_overlapping( player )
{
	// Never move an airborne player: a nudge would cut a boosted jump short.
	if ( !IsDefined( player ) || !IsAlive( player ) || !IsDefined( player.origin ) || !( player IsOnGround() ) )
	{
		return;
	}
	z = bz_assassin_get_overlapping_zombie( player );
	if ( !IsDefined( z ) )
	{
		return;
	}
	hdist = Distance( ( player.origin[0], player.origin[1], 0 ), ( z.origin[0], z.origin[1], 0 ) );
	nx = 1.0;
	ny = 0.0;
	if ( hdist > 0.5 )
	{
		nx = ( player.origin[0] - z.origin[0] ) / hdist;
		ny = ( player.origin[1] - z.origin[1] ) / hdist;
	}
	push = 36.0 - hdist;
	target = ( player.origin[0] + ( nx * push ), player.origin[1] + ( ny * push ), player.origin[2] );
	tr = BulletTrace( ( player.origin[0], player.origin[1], player.origin[2] + 24 ), ( target[0], target[1], target[2] + 24 ), false, player );
	if ( !IsDefined( tr ) || !IsDefined( tr["fraction"] ) || tr["fraction"] >= 0.95 )
	{
		player SetOrigin( target );
	}
}

// Ends slip-through, except in mid-air inside a zombie's body: contents stay off until the
// player clears the zombie or lands, so restoring them cannot wedge the player in mid-jump.
bz_assassin_release_ghost( player )
{
	if ( IsDefined( player.bz_assassin_ghosting ) && player.bz_assassin_ghosting && IsDefined( player.origin ) && !( player IsOnGround() ) )
	{
		z = bz_assassin_get_overlapping_zombie( player );
		if ( IsDefined( z ) )
		{
			return;
		}
	}
	bz_assassin_restore_contents( player );
}

bz_assassin_restore_contents( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	if ( IsDefined( player.bz_assassin_ghosting ) && player.bz_assassin_ghosting )
	{
		bz_assassin_unwedge_player_if_overlapping( player );
		if ( IsDefined( player.bz_orig_player_contents ) )
		{
			player SetContents( player.bz_orig_player_contents );
			player.bz_orig_player_contents = undefined;
		}
		player.bz_assassin_ghosting = false;
	}
	player.bz_ghost_zombies = [];
}

bz_assassin_ghost_tick( player )
{
	if ( !bz_classes_enabled() || !IsDefined( player ) )
	{
		return 0;
	}
	bz_class_ensure_player_fields( player );

	if ( bz_state_get_class( player ) != "assassin" || !IsAlive( player ) || bz_class_player_is_downed( player ) )
	{
		bz_assassin_restore_contents( player );
		return 0;
	}

	vel = player GetVelocity();
	vx = 0.0;
	vy = 0.0;
	if ( IsDefined( vel ) )
	{
		vx = vel[0];
		vy = vel[1];
	}
	hspeed_sq = ( vx * vx ) + ( vy * vy );

	// Active only while moving purposefully into contact (horizontal speed >= 40 u/s)
	if ( hspeed_sq < 1600.0 || !IsDefined( player.origin ) )
	{
		bz_assassin_release_ghost( player );
		return 0;
	}

	ghost_radius = 42;
	release_radius = 42;

	// First restore any previously ghosted zombies that died, exited contact radius (> 42u),
	// or that the Assassin is no longer moving toward outside tight body overlap (> 16u)
	kept = [];
	for ( i = 0; i < player.bz_ghost_zombies.size; i++ )
	{
		z = player.bz_ghost_zombies[i];
		keep_z = false;
		if ( IsDefined( z ) && IsAlive( z ) && IsDefined( z.origin ) )
		{
			z_dist = bz_assassin_get_contact_dist( player, z );
			if ( IsDefined( z_dist ) && z_dist <= release_radius )
			{
				z_dx = z.origin[0] - player.origin[0];
				z_dy = z.origin[1] - player.origin[1];
				if ( ( ( vx * z_dx ) + ( vy * z_dy ) ) > 0.0 || z_dist <= 16.0 )
				{
					keep_z = true;
				}
			}
		}
		if ( keep_z )
		{
			kept[kept.size] = z;
		}
	}
	player.bz_ghost_zombies = kept;

	// Ghost contact-range alive zombies only when moving toward them (skipping Hellhounds). A Zombie
	// Variant (the Pack Leader, Base Zombies ADR-0013) is never slipped through: contact with one ends the
	// slip-through, since the player-side contents would pass every body at once.
	blocked = false;
	zombies = bz_class_get_zombies_safe();
	for ( i = 0; i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) )
		{
			continue;
		}
		if ( maps\_bz_hooks::bz_is_dog_entity( z ) )
		{
			continue;
		}
		dist = bz_assassin_get_contact_dist( player, z );
		if ( IsDefined( dist ) && dist <= ghost_radius )
		{
			dx = z.origin[0] - player.origin[0];
			dy = z.origin[1] - player.origin[1];
			toward_dot = ( vx * dx ) + ( vy * dy );
			if ( toward_dot > 0.0 || dist <= 16.0 )
			{
				if ( IsDefined( z.bz_variant_id ) )
				{
					blocked = true;
				}
				else
				{
					bz_assassin_acquire_ghost_on_zombie( player, z );
				}
			}
		}
	}

	if ( blocked )
	{
		bz_assassin_restore_contents( player );
		return 0;
	}

	if ( player.bz_ghost_zombies.size == 0 )
	{
		bz_assassin_release_ghost( player );
	}
	return player.bz_ghost_zombies.size;
}

bz_assassin_ghost_loop()
{
	self endon( "disconnect" );
	self endon( "bz_class_changed" );
	level endon( "end_game" );

	for ( ;; )
	{
		bz_class_beat( self, "assassin_ghost" );
		wait( 0.05 );
		if ( bz_state_get_class( self ) != "assassin" )
		{
			bz_assassin_restore_contents( self );
			return;
		}
		bz_assassin_ghost_tick( self );
	}
}

// ---------------------------------------------------------------------------
// Class 4: Broker (1.5x Personal Points + 1.25x Team Aura + 50% Mystery Box)
// ---------------------------------------------------------------------------

bz_broker_is_near_ally( player )
{
	if ( !IsDefined( player ) || !IsDefined( player.origin ) )
	{
		return false;
	}

	aura_radius = 384;
	players = GetPlayers();
	if ( !IsDefined( players ) )
	{
		return false;
	}

	for ( i = 0; i < players.size; i++ )
	{
		other = players[i];
		if ( !IsDefined( other ) || other == player )
		{
			continue;
		}
		if ( !IsAlive( other ) || bz_class_player_is_downed( other ) || !IsDefined( other.origin ) )
		{
			continue;
		}
		if ( bz_state_get_class( other ) != "broker" )
		{
			continue;
		}
		if ( Distance( player.origin, other.origin ) <= aura_radius )
		{
			return true;
		}
	}

	return false;
}

// ---------------------------------------------------------------------------
// Local Forwarding Helpers (Reduce WaW 1.7 Compiler Precache Entries)
// ---------------------------------------------------------------------------

bz_classes_enabled()
{
	return maps\_bz_hooks::bz_classes_enabled();
}

bz_register_hook( hook_name, fn, gate )
{
	maps\_bz_hooks::bz_register_hook( hook_name, fn, gate );
}

bz_log_emit( event_type, payload )
{
	maps\_bz_log::emit( event_type, payload );
}

bz_log_join( fields )
{
	return maps\_bz_log::join_fields( fields );
}

bz_log_kv( key, value )
{
	return maps\_bz_log::kv( key, value );
}

bz_get_player_label( player )
{
	return maps\_bz_hooks::bz_get_player_label( player );
}

bz_is_valid_class( class_id )
{
	return maps\_bz_rules::bz_is_valid_class( class_id );
}

bz_normalize_id( raw_id )
{
	return maps\_bz_rules::bz_normalize_id( raw_id );
}

bz_state_get_class( player )
{
	return maps\_bz_state::bz_state_get_class( player );
}

bz_class_sync_perks_hud( player )
{
	maps\_bz_perks::bz_perks_update_hud( player );
}

// Local function pointers used by the gated live selftests.
bz_classes_get_selftest_api()
{
	api = SpawnStruct();
	api.bz_assassin_acquire_ghost_on_zombie = ::bz_assassin_acquire_ghost_on_zombie;
	api.bz_assassin_restore_contents = ::bz_assassin_restore_contents;
	return api;
}
