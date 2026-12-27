// Modular Base Zombies Enhancement Framework, Feature Gates, and Shared Hooks
// for Call of Duty: World at War 1.7 (unified waw_gauntlet Mod Package, ADR-0005).
//
// Strict Classic Mode isolation:
//   When bz_enabled != 1, every hook in this module is a fast-path noop with
//   zero gameplay, HUD, entity, or telemetry side effects.
//
// Strictly WaW 1.7 GSC compliant:
//   - Indexed for-loops only (zero foreach).
//   - Never attach endon() inside functions called synchronously from engine
//     or parent threads; all waits/endons live inside dedicated child threads.
//   - ASCII-only telemetry via maps\_bz_log.

// ---------------------------------------------------------------------------
// Local Forwarding Helpers (keeps cross-file GSC compiler precache entries
// well under WaW 1.7's 1,024 MAX_PRECACHE_ENTRIES limit across all 4 maps)
// ---------------------------------------------------------------------------

bz_log_kv( k, v )
{
	return maps\_bz_log::kv( k, v );
}

bz_log_emit( event_type, payload )
{
	maps\_bz_log::emit( event_type, payload );
}

bz_log_join( fields )
{
	return maps\_bz_log::join_fields( fields );
}

bz_get_class_safe( player )
{
	return maps\_bz_state::bz_state_get_class( player );
}

bz_is_double_pap_safe( player, weapon_name )
{
	return maps\_bz_state::bz_state_is_weapon_double_pap( player, weapon_name );
}

bz_has_perk_safe( player, perk_id )
{
	return maps\_bz_state::bz_state_has_perk( player, perk_id );
}

bz_has_apex_safe( player, apex_id )
{
	return maps\_bz_state::bz_state_has_apex( player, apex_id );
}

bz_get_weapon_safe( player )
{
	return maps\_bz_stations::bz_stations_get_player_weapon_safe( player );
}

bz_build_id_safe()
{
	return maps\_bz_version::bz_get_build_id();
}

bz_parity_build_id_safe()
{
	return maps\_bz_version::bz_get_parity_build_id();
}

bz_acid_slow_scale_safe()
{
	return maps\_bz_rules::bz_get_acid_slow_scale();
}

// ---------------------------------------------------------------------------
// Feature Gates (defaulting to 0 / disabled when unset; ADR-0006 couples
// Zombie Gauntlet onto Enhanced Mode so gauntlet_enabled=1 always enables
// all shipped Base Zombies subsystems while Classic Mode stays untouched)
// ---------------------------------------------------------------------------

ensure_gauntlet_enhancements_coupled()
{
	if ( GetDvarInt( "gauntlet_enabled" ) != 1 )
	{
		return false;
	}

	if ( GetDvarInt( "bz_enabled" ) != 1 )
	{
		SetDvar( "bz_enabled", "1" );
	}
	if ( GetDvarInt( "bz_perks_enabled" ) != 1 )
	{
		SetDvar( "bz_perks_enabled", "1" );
	}
	if ( GetDvarInt( "bz_classes_enabled" ) != 1 )
	{
		SetDvar( "bz_classes_enabled", "1" );
	}
	if ( GetDvarInt( "bz_pap_enabled" ) != 1 )
	{
		SetDvar( "bz_pap_enabled", "1" );
	}
	if ( GetDvarInt( "bz_elements_enabled" ) != 1 )
	{
		SetDvar( "bz_elements_enabled", "1" );
	}
	if ( GetDvarInt( "bz_companions_enabled" ) != 1 )
	{
		SetDvar( "bz_companions_enabled", "1" );
	}
	return true;
}

ensure_bz_dvars()
{
	if ( ensure_gauntlet_enhancements_coupled() )
	{
		return;
	}

	if ( GetDvar( "bz_enabled" ) == "" )
	{
		SetDvar( "bz_enabled", "0" );
	}
	if ( GetDvar( "bz_perks_enabled" ) == "" )
	{
		SetDvar( "bz_perks_enabled", "0" );
	}
	if ( GetDvar( "bz_classes_enabled" ) == "" )
	{
		SetDvar( "bz_classes_enabled", "0" );
	}
	if ( GetDvar( "bz_pap_enabled" ) == "" )
	{
		SetDvar( "bz_pap_enabled", "0" );
	}
	if ( GetDvar( "bz_elements_enabled" ) == "" )
	{
		SetDvar( "bz_elements_enabled", "0" );
	}
	if ( GetDvar( "bz_companions_enabled" ) == "" )
	{
		SetDvar( "bz_companions_enabled", "0" );
	}
}

bz_enabled()
{
	if ( GetDvarInt( "gauntlet_enabled" ) == 1 )
	{
		return true;
	}
	return GetDvarInt( "bz_enabled" ) == 1;
}

bz_perks_enabled()
{
	if ( GetDvarInt( "gauntlet_enabled" ) == 1 )
	{
		return true;
	}
	if ( !bz_enabled() )
	{
		return false;
	}
	return GetDvarInt( "bz_perks_enabled" ) == 1;
}

bz_classes_enabled()
{
	if ( GetDvarInt( "gauntlet_enabled" ) == 1 )
	{
		return true;
	}
	if ( !bz_enabled() )
	{
		return false;
	}
	return GetDvarInt( "bz_classes_enabled" ) == 1;
}

bz_pap_enabled()
{
	if ( GetDvarInt( "gauntlet_enabled" ) == 1 )
	{
		return true;
	}
	if ( !bz_enabled() )
	{
		return false;
	}
	return GetDvarInt( "bz_pap_enabled" ) == 1;
}

bz_elements_enabled()
{
	if ( GetDvarInt( "gauntlet_enabled" ) == 1 )
	{
		return true;
	}
	if ( !bz_enabled() )
	{
		return false;
	}
	return GetDvarInt( "bz_elements_enabled" ) == 1;
}

bz_companions_enabled()
{
	if ( GetDvarInt( "gauntlet_enabled" ) == 1 )
	{
		return true;
	}
	if ( !bz_enabled() )
	{
		return false;
	}
	return GetDvarInt( "bz_companions_enabled" ) == 1;
}

bz_is_gate_open( gate )
{
	if ( !bz_enabled() )
	{
		return false;
	}
	if ( !IsDefined( gate ) || gate == "" || gate == "core" )
	{
		return true;
	}

	g = tolower( "" + gate );
	if ( g == "perks" )
	{
		return bz_perks_enabled();
	}
	if ( g == "classes" )
	{
		return bz_classes_enabled();
	}
	if ( g == "pap" )
	{
		return bz_pap_enabled();
	}
	if ( g == "elements" )
	{
		return bz_elements_enabled();
	}
	if ( g == "companions" )
	{
		return bz_companions_enabled();
	}
	return false;
}

bz_bool_int( flag )
{
	if ( IsDefined( flag ) && flag )
	{
		return 1;
	}
	return 0;
}

bz_get_map_name()
{
	if ( IsDefined( level.script ) && level.script != "" )
	{
		return tolower( level.script );
	}
	return tolower( GetDvar( "mapname" ) );
}

bz_get_player_label( player )
{
	if ( !IsDefined( player ) )
	{
		return "unknown";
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

// ---------------------------------------------------------------------------
// Hook Registry
// ---------------------------------------------------------------------------

ensure_hook_registry()
{
	if ( !IsDefined( level.bz_hooks ) )
	{
		level.bz_hooks = [];
	}
}

// first: run before every hook already registered (a Gauntlet Directive registers at Stage init, after the
// Elite armour, which must still see the Directive's scaling; Gauntlet ADR-0005).
bz_register_hook( hook_name, fn, gate, first )
{
	if ( !IsDefined( hook_name ) || !IsDefined( fn ) )
	{
		return false;
	}

	ensure_hook_registry();
	key = tolower( "" + hook_name );
	if ( !IsDefined( level.bz_hooks[key] ) )
	{
		level.bz_hooks[key] = [];
	}

	entry = SpawnStruct();
	entry.fn = fn;
	entry.gate = gate;

	idx = level.bz_hooks[key].size;
	if ( IsDefined( first ) && first )
	{
		for ( ; idx > 0; idx-- )
		{
			level.bz_hooks[key][idx] = level.bz_hooks[key][idx - 1];
		}
	}
	level.bz_hooks[key][idx] = entry;
	return true;
}

get_hook_entries( hook_name )
{
	if ( !IsDefined( level.bz_hooks ) )
	{
		return undefined;
	}
	key = tolower( "" + hook_name );
	return level.bz_hooks[key];
}

// ---------------------------------------------------------------------------
// Lifecycle Seams
// ---------------------------------------------------------------------------

// Idempotent registration of built-in Base Zombies modules.
// Downstream Phase 1 modules (T4/T5/T6) follow this exact same registration seam.
bz_ensure_default_modules_registered()
{
	if ( IsDefined( level.bz_default_modules_registered ) && level.bz_default_modules_registered )
	{
		return;
	}
	level.bz_default_modules_registered = true;
	// Gauntlet modules (maps\_gauntlet_directives) register hooks through this local pointer, so they
	// add no cross-file reference to _bz_hooks (WaW 1.7 MAX_PRECACHE_ENTRIES; Gauntlet ADR-0005).
	level.bz_register_hook_fn = ::bz_register_hook;
	level.bz_is_dog_fn = ::bz_is_dog_entity;
	level.bz_recompute_rate_fn = ::bz_recompute_zombie_move_rate;

	// Zombie Variants first, so a variant's hit multiplier applies before Class and Perk damage saves.
	maps\_bz_variants::bz_variants_register( bz_variants_api() );
	maps\_bz_stations::bz_stations_register();
	// Register classes BEFORE perks so Class hooks run before consumable lethal-hit perk
	// saves (Second Chance / QR II).
	maps\_bz_classes::bz_classes_register();
	maps\_bz_perks::bz_perks_register();
	maps\_bz_pap::bz_pap_register();
	maps\_bz_elem_stock::bz_elem_stock_register();
	maps\_bz_elem_new::bz_elem_new_register();
	maps\_bz_special_weapons::bz_special_weapons_register();
	maps\_bz_companions::bz_companions_register();
	maps\_bz_box::bz_box_register( bz_box_api() );
	maps\_bz_powerups::bz_powerups_register( bz_box_api() );
}

// The maps\_bz_hooks functions maps\_bz_box and maps\_bz_powerups call back through, as pointers, so the
// Mystery Box union and the extra Power-ups add no cross-file references (WaW 1.7 MAX_PRECACHE_ENTRIES;
// Base Zombies ADR-0012, ADR-0014).
bz_box_api()
{
	api = SpawnStruct();
	api.register_hook = ::bz_register_hook;
	api.enabled = ::bz_enabled;
	api.elements_enabled = ::bz_elements_enabled;
	api.pap_enabled = ::bz_pap_enabled;
	api.map_name = ::bz_get_map_name;
	api.player_label = ::bz_get_player_label;
	api.kv = ::bz_log_kv;
	api.join = ::bz_log_join;
	api.emit = ::bz_log_emit;
	return api;
}

// The maps\_bz_hooks functions maps\_bz_variants calls back through (Base Zombies ADR-0013), as pointers
// for the same MAX_PRECACHE_ENTRIES reason as bz_box_api.
bz_variants_api()
{
	api = SpawnStruct();
	api.register_hook = ::bz_register_hook;
	api.enabled = ::bz_enabled;
	api.map_name = ::bz_get_map_name;
	api.player_label = ::bz_get_player_label;
	api.kv = ::bz_log_kv;
	api.join = ::bz_log_join;
	api.emit = ::bz_log_emit;
	api.points_modify = ::bz_points_modify;
	api.hud_lane_y = ::bz_get_hud_lane_y;
	api.gauntlet_enabled = ::bz_gauntlet_dvar_enabled;
	return api;
}

// Zombie Gauntlet or Gauntlet Roguelite is running (gauntlet_enabled), for modules that hold a feature back
// from it (Elites, Base Zombies ADR-0015).
bz_gauntlet_dvar_enabled()
{
	return GetDvarInt( "gauntlet_enabled" ) == 1;
}

// Canonical Phase 2 zero-FX cloned primary weapon names (ADR-0003).
bz_get_element_primary_weapons()
{
	ids = maps\_bz_rules::bz_get_element_weapon_ids();
	weaps = [];
	for ( i = 0; i < ids.size; i++ )
	{
		weaps[i] = maps\_bz_rules::bz_get_element_weapon_name( ids[i] );
	}
	return weaps;
}

// Precaches the 4 zero-FX cloned Phase 2 primaries during pre_init when bz_elements_enabled == 1.
bz_precache_element_weapons()
{
	if ( !bz_elements_enabled() )
	{
		return;
	}
	if ( IsDefined( level.bz_element_weapons_precached ) && level.bz_element_weapons_precached )
	{
		return;
	}
	level.bz_element_weapons_precached = true;

	weaps = bz_get_element_primary_weapons();
	pap_on = bz_pap_enabled();
	for ( i = 0; i < weaps.size; i++ )
	{
		PrecacheItem( weaps[i] );
		if ( pap_on )
		{
			PrecacheItem( weaps[i] + "_pap1" );
			PrecacheItem( weaps[i] + "_pap2" );
		}
	}
}

// Mystery Box weight for the special primaries: they are Wonder Weapons (Base Zombies ADR-0012).
bz_default_box_weight()
{
	return 1;
}

// Registers the special primaries (Acid Sprayer, Cryo Cannon, Multi-Crossbow) in level.zombie_weapons
// with is_in_box = true whenever bz_elements_enabled == 1. The Blade Boomerang is a melee wall buy,
// never a box gun. maps\_bz_box weighs them as Wonder Weapons. Idempotent.
bz_register_box_weapons()
{
	if ( !bz_elements_enabled() )
	{
		return false;
	}
	if ( IsDefined( level.bz_box_weapons_registered ) && level.bz_box_weapons_registered )
	{
		return true;
	}
	level.bz_box_weapons_registered = true;

	if ( !IsDefined( level.zombie_weapons ) )
	{
		level.zombie_weapons = [];
	}
	if ( !IsDefined( level.weapon_weighting_funcs ) )
	{
		level.weapon_weighting_funcs = [];
	}

	weaps = maps\_bz_box::bz_box_special_primaries();
	weap_csv = "";
	for ( i = 0; i < weaps.size; i++ )
	{
		weap = weaps[i];
		entry = SpawnStruct();
		entry.weapon_name = weap;
		entry.weapon_classname = "weapon_" + weap;
		entry.hint = "Press &&1 for " + maps\_bz_stations::bz_stations_get_weapon_display_name( weap );
		entry.cost = 950;
		entry.ammo_cost = 480;
		entry.sound = "";
		entry.variation_count = 0;
		entry.vox = "";
		entry.is_in_box = true;
		// Leave entry.upgrade_name undefined so stock Der Riese can_upgrade_weapon()
		// never mistakes "" for a valid native upgrade asset and eats the weapon.
		entry.is_upgraded = false;
		level.zombie_weapons[weap] = entry;
		level.weapon_weighting_funcs[weap] = ::bz_default_box_weight;

		if ( IsDefined( level.zombie_include_weapons ) )
		{
			level.zombie_include_weapons[weap] = true;
		}

		if ( weap_csv == "" )
		{
			weap_csv = weap;
		}
		else
		{
			weap_csv = weap_csv + "," + weap;
		}
	}

	fields = [];
	fields[0] = bz_log_kv( "count", weaps.size );
	fields[1] = bz_log_kv( "weapons", weap_csv );
	bz_log_emit( "ELEMENTS_BOX_REGISTER", bz_log_join( fields ) );
	return true;
}

// The patched stock _laststand.gsc calls Base Zombies only through level.bz_laststand_fn.
// _laststand compiles before _load and most animscripts, so naming maps\_bz_* there would
// compile this graph out of stock order and break co-op guests' Hellhound animations (#123).
bz_laststand_event( event, a, b )
{
	if ( event == "weapon_handoff" )
	{
		return maps\_bz_special_weapons::bz_special_weapon_handoff( a, b );
	}
	if ( event == "revive_time" )
	{
		return bz_get_revive_time( a, b );
	}
	if ( event == "max_health" )
	{
		return bz_recompute_player_max_health( a );
	}
	if ( event == "try_solo_revive" )
	{
		if ( maps\_bz_perks::bz_perks_try_consume_solo_revive( a ) )
		{
			maps\_bz_special_weapons::bz_special_weapon_handoff( a, a GetCurrentWeapon() );
			return true;
		}
		return false;
	}
	if ( event == "revive_completed" )
	{
		maps\_bz_perks::bz_perks_apply_revive_completed( a, b );
		// Reviver and revived are the same player only on the patched Solo Quick Revive save, which
		// returns from PlayerLastStand() right after reviveplayer() and never reaches "revived".
		if ( IsDefined( a ) && IsDefined( b ) && a == b )
		{
			bz_on_player_revive_settled( b );
		}
		return undefined;
	}
	if ( event == "revived" )
	{
		maps\_bz_perks::bz_perks_on_player_revived( a, b );
		bz_on_player_revive_settled( a );
		return undefined;
	}
	return undefined;
}

// Synchronous pre-zombiemode init seam (for precaching in downstream modules).
// Complete noop when bz_enabled != 1.
bz_pre_init()
{
	if ( !bz_enabled() )
	{
		return;
	}

	ensure_bz_dvars();
	ensure_hook_registry();
	level.bz_laststand_fn = ::bz_laststand_event;
	bz_ensure_default_modules_registered();
	PrecacheMenu( "bz_parity" );
	if ( GetDvarInt( "gauntlet_enabled" ) == 1 )
	{
		PrecacheMenu( "gauntlet_boons" );
	}
	bz_precache_element_weapons();

	entries = get_hook_entries( "pre_init" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]();
			}
		}
	}
}

// Main level init seam called from map hook / round_start.
// Idempotent; complete noop when bz_enabled != 1.
bz_init()
{
	if ( !bz_enabled() )
	{
		return;
	}

	if ( IsDefined( level.bz_initialized ) && level.bz_initialized )
	{
		return;
	}
	level.bz_initialized = true;
	level.bz_end_game_notified = false;
	// This is a campaign-only warning. Stock _load::map_is_early_in_the_game()
	// returns undefined for zombie maps, before _gameskill checks whether we are in co-op.
	level.enable_cover_warning = false;
	SetDvar( "bz_build_id", bz_build_id_safe() );
	// Ensure Bowie Knife deals canonical 1000 base damage across all 4 Stock Maps (not only Der Riese).
	SetDvar( "perk_altMeleeDamage", 1000 );

	ensure_bz_dvars();
	ensure_hook_registry();
	bz_ensure_default_modules_registered();

	// Chain level.overridePlayerDamage without clobbering stock/Gauntlet logic.
	if ( !IsDefined( level.bz_player_damage_hooked ) || !level.bz_player_damage_hooked )
	{
		if ( IsDefined( level.overridePlayerDamage ) && level.overridePlayerDamage != ::bz_player_damage_override )
		{
			level.bz_prev_player_damage_cb = level.overridePlayerDamage;
		}
		level.overridePlayerDamage = ::bz_player_damage_override;
		level.bz_player_damage_hooked = true;
	}

	// Chain stock zombie actor damage callbacks (level.global_damage_func & _ads)
	// across all 4 stock maps without missing stock symbols.
	bz_install_actor_damage_hooks();
	bz_register_box_weapons();

	// Patched stock powerup_drop() calls these pointers; Classic Mode never sets them.
	level.bz_powerup_drop_plan_fn = ::bz_powerup_drop_plan;
	level.bz_powerup_dropped_fn = ::bz_powerup_dropped;
	bz_zero_stock_point_penalties();

	fields = [];
	fields[0] = bz_log_kv( "map", bz_get_map_name() );
	fields[1] = bz_log_kv( "perks", bz_bool_int( bz_perks_enabled() ) );
	fields[2] = bz_log_kv( "classes", bz_bool_int( bz_classes_enabled() ) );
	fields[3] = bz_log_kv( "pap", bz_bool_int( bz_pap_enabled() ) );
	fields[4] = bz_log_kv( "elements", bz_bool_int( bz_elements_enabled() ) );
	fields[5] = bz_log_kv( "companions", bz_bool_int( bz_companions_enabled() ) );
	bz_log_emit( "BZ_INIT", bz_log_join( fields ) );

	entries = get_hook_entries( "init" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]();
			}
		}
	}

	// Attach to already-connected players and watch for late joiners.
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		if ( IsDefined( players[i] ) )
		{
			bz_on_player_connect( players[i] );
		}
	}
	level thread bz_watch_connecting_players();
	if ( !IsDefined( level.bz_powerups_hooked ) || !level.bz_powerups_hooked )
	{
		level thread bz_watch_max_ammo_powerups();
	}

	maps\_bz_test_seam::bz_test_start_selftests();
}

// Players keep their points through a down, a revive and a bleed-out (system-wide ADR-0002, #385).
// Stock player_reduce_points() takes penalty_downed_percent (5%) from a downed player and, when a
// player bleeds out, penalty_no_revive_percent (10%) from every other living player. Stock
// init_levelvars() sets both in _zombiemode main() before round_start() calls bz_init(). Der Riese's
// reviver bonus is the downed player's loss (capped at 300), so it becomes 0 too. Only bz_init()
// calls this, and Classic Mode never runs it, so Classic keeps the stock penalties.
bz_zero_stock_point_penalties()
{
	if ( !IsDefined( level.zombie_vars ) )
	{
		return;
	}
	level.zombie_vars["penalty_downed_percent"] = 0;
	level.zombie_vars["penalty_no_revive_percent"] = 0;
}

bz_watch_connecting_players()
{
	level endon( "end_game" );

	for ( ;; )
	{
		level waittill( "connecting", player );
		if ( IsDefined( player ) )
		{
			bz_on_player_connect( player );
		}
	}
}

bz_install_player_damage_hook( player )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}

	if ( IsDefined( player.overridePlayerDamage ) && player.overridePlayerDamage != ::bz_player_damage_override )
	{
		player.bz_prev_player_damage_cb = player.overridePlayerDamage;
	}
	player.overridePlayerDamage = ::bz_player_damage_override;
}

bz_on_player_connect( player )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}

	if ( IsDefined( player.bz_connected_hooked ) && player.bz_connected_hooked )
	{
		return;
	}
	player.bz_connected_hooked = true;

	ensure_player_modifier_tables( player );
	bz_install_player_damage_hook( player );

	entries = get_hook_entries( "player_connect" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( player );
			}
		}
	}

	player thread bz_watch_player_spawned();
	player thread bz_watch_player_downed();
	player thread bz_watch_player_revived();
	player thread bz_watch_player_max_health();
	player thread bz_watch_player_menu_response();
	player thread bz_slide_loop();
	player thread bz_recovery_loop();
	if ( bz_elements_enabled() )
	{
		player thread bz_watch_player_weapon_fired();
	}
}

bz_watch_player_weapon_fired()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "weapon_fired" );
		weap = self GetCurrentWeapon();
		if ( IsDefined( weap ) && weap != "" && weap != "none" )
		{
			bz_on_weapon_fired( self, weap );
		}
	}
}

bz_on_weapon_fired( player, weapon_name )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}

	entries = get_hook_entries( "weapon_fired" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( player, weapon_name );
			}
		}
	}
}

bz_watch_player_spawned()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "spawned_player" );
		bz_on_player_spawned( self );
	}
}

bz_watch_player_downed()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "player_downed" );
		bz_on_player_downed( self );
	}
}

bz_watch_player_revived()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "player_revived", reviver );
		bz_on_player_revived( self, reviver );
	}
}

// Playtest 3: a Titan was down to stock health after a revive. Any health write (revive, respawn,
// stock map scripts) drops player.maxhealth to the written value, and not every such write has a
// hook after it. This watchdog puts the composed max health (Titan 2x, Juggernog I/II) back
// whenever it drifts while the player is up and playing.
bz_watch_player_max_health()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.5 );
		bz_enforce_player_max_health( self );
	}
}

bz_enforce_player_max_health( player )
{
	if ( !bz_enabled() || !IsDefined( player ) || !IsAlive( player ) )
	{
		return false;
	}
	if ( IsDefined( player.sessionstate ) && player.sessionstate != "playing" )
	{
		return false;
	}
	if ( IsDefined( player.revivetrigger ) || ( IsDefined( player.is_zombie ) && player.is_zombie ) )
	{
		return false;
	}
	if ( IsDefined( level.intermission ) && level.intermission )
	{
		return false;
	}

	// Test-only pin (set by the test agent's health verb): leave a harness-arranged pool alone until
	// something else rewrites maxhealth (a revive, a Class buy). Never set in a release build.
	if ( IsDefined( player.bzt_health_pinned ) && IsDefined( player.maxhealth ) && Int( player.maxhealth ) == player.bzt_health_pinned )
	{
		return false;
	}
	want = bz_compute_player_max_health( player );
	if ( IsDefined( player.maxhealth ) && Int( player.maxhealth ) == want )
	{
		return false;
	}
	bz_recompute_player_max_health( player );
	return true;
}

bz_notify_all_players_max_ammo()
{
	if ( !bz_enabled() )
	{
		return;
	}

	players = GetPlayers();
	if ( IsDefined( players ) )
	{
		for ( i = 0; i < players.size; i++ )
		{
			if ( IsDefined( players[i] ) )
			{
				players[i] notify( "zmb_max_ammo" );
			}
		}
	}
}

// Primary Max Ammo delivery is injected into stock _zombiemode_powerups::full_ammo_powerup()
// (with per-map _zombiemode_spawner_bz_* -> _zombiemode_powerups_bz_* rewiring).
// Keep a 1-frame (50ms) fallback drop watcher strictly for unpatched/unit-test environments
// where level.bz_powerups_hooked is not set.
bz_watch_max_ammo_powerups()
{
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.05 );
		if ( !bz_enabled() )
		{
			continue;
		}
		models = GetEntArray( "script_model", "classname" );
		if ( !IsDefined( models ) )
		{
			continue;
		}
		for ( i = 0; i < models.size; i++ )
		{
			ent = models[i];
			if ( IsDefined( ent ) && IsDefined( ent.powerup_name ) && ent.powerup_name == "full_ammo" )
			{
				if ( !IsDefined( ent.bz_max_ammo_watched ) || !ent.bz_max_ammo_watched )
				{
					ent.bz_max_ammo_watched = true;
					ent thread bz_watch_single_max_ammo_drop();
				}
			}
		}
	}
}

bz_watch_single_max_ammo_drop()
{
	self endon( "powerup_timedout" );
	level endon( "end_game" );

	was_grabbed = false;
	while ( IsDefined( self ) )
	{
		players = GetPlayers();
		if ( IsDefined( players ) && IsDefined( self.origin ) )
		{
			for ( i = 0; i < players.size; i++ )
			{
				p = players[i];
				if ( IsDefined( p ) && IsDefined( p.origin ) && Distance( p.origin, self.origin ) < 64 )
				{
					was_grabbed = true;
					break;
				}
			}
		}
		wait( 0.05 );
	}

	if ( !was_grabbed )
	{
		return;
	}

	wait( 0.05 );
	bz_notify_all_players_max_ammo();
}

bz_watch_player_menu_response()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "menuresponse", menu, response );
		bz_on_menu_response_from_ui( self, menu, response );
	}
}

// Real engine menuresponse: tags the dispatch source=ui so Stations require the menu the server
// opened for this player (bz_station_open + matching menu + in range) before any purchase (#141).
bz_on_menu_response_from_ui( player, menu, response )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	player.bz_menu_source = "ui";
	handled = bz_on_menu_response( player, menu, response );
	player.bz_menu_source = undefined;
	return handled;
}

// Keep display names and map names inside the ASCII telemetry field format.
bz_build_parity_label( label )
{
	allowed = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _-.[]()!@#$%&*+,/:<>?^`~{}'";
	safe = "";
	for ( i = 0; i < label.size; i++ )
	{
		ch = label[i];
		if ( !IsSubStr( allowed, ch ) )
		{
			ch = "_";
		}
		safe = safe + ch;
	}
	return safe;
}

// Wait until the client has finished loading before opening its read-back menu.
bz_watch_build_parity()
{
	self endon( "disconnect" );
	level endon( "end_game" );
	wait( 2.0 );
	// openMenu replaces whatever menu is up: never displace a Station opened in the first 2 s (#149).
	while ( IsDefined( level.coop_held ) || ( IsDefined( self.coop_menu ) && self.coop_menu ) || ( IsDefined( self.bz_station_open ) && self.bz_station_open ) || IsDefined( self.gauntlet_boon_open ) )
	{
		wait( 0.25 );
	}
	bz_begin_build_parity( self );
	wait( 5.0 );
	bz_expire_build_parity( self );
}

bz_begin_build_parity( player )
{
	player.bz_build_parity_pending = true;
	player openMenu( "bz_parity" );
}

bz_expire_build_parity( player )
{
	if ( IsDefined( player.bz_build_parity_pending ) && player.bz_build_parity_pending )
	{
		bz_finish_build_parity( player, "none", "timeout" );
	}
}

bz_finish_build_parity( player, client_build, reason )
{
	player.bz_build_parity_pending = false;
	host_build = bz_parity_build_id_safe();
	fields = [];
	fields[0] = bz_log_kv( "player", bz_build_parity_label( bz_get_player_label( player ) ) );
	fields[1] = bz_log_kv( "client_build", client_build );
	fields[2] = bz_log_kv( "host_build", host_build );
	fields[3] = bz_log_kv( "match", bz_bool_int( reason == "" ) );
	if ( reason != "timeout" )
	{
		bz_log_emit( "BUILD_PARITY_ACK", bz_log_join( fields ) );
	}
	if ( reason != "" )
	{
		fields[4] = bz_log_kv( "reason", reason );
		bz_log_emit( "BUILD_PARITY_MISMATCH", bz_log_join( fields ) );
		players = GetPlayers();
		for ( i = 0; i < players.size; i++ )
		{
			players[i] IPrintLn( "BUILD MISMATCH: " + bz_get_player_label( player ) + " - install the host's mod.ff and waw_gauntlet.iwd" );
		}
	}
}

bz_handle_build_parity_response( player, response )
{
	if ( !IsDefined( player.bz_build_parity_pending ) || !player.bz_build_parity_pending )
	{
		return;
	}
	host_build = bz_parity_build_id_safe();
	if ( response == "build:" + host_build )
	{
		bz_finish_build_parity( player, host_build, "" );
	}
	else if ( IsDefined( response ) && response.size > 6 && GetSubStr( response, 0, 6 ) == "build:" )
	{
		end = response.size;
		if ( end > 70 )
		{
			end = 70;
		}
		bz_finish_build_parity( player, bz_build_parity_label( GetSubStr( response, 6, end ) ), "different_build" );
	}
	else
	{
		bz_finish_build_parity( player, "invalid", "invalid_response" );
	}
}

// #289 match identity: one epoch per level load. Every ROUND_START of the match
// carries it, and the first player spawn of the match reports the same value.
bz_match_epoch()
{
	if ( !IsDefined( level.bz_match_epoch ) )
	{
		level.bz_match_epoch = "" + GetTime() + "-" + RandomInt( 1000000000 );
	}
	return level.bz_match_epoch;
}

bz_on_player_spawned( player )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}

	// Kino checks Killshot on the first hit, before UGX creates the player's timer table.
	if ( bz_get_map_name() == "kinodertoten" && !IsDefined( player.ugxm_powerup_time ) )
	{
		player.ugxm_powerup_time = [];
	}
	maps\_bz_test_seam::bz_test_sync_client_stage( player );

	if ( !IsDefined( level.bz_spawn_identity_announced ) )
	{
		level.bz_spawn_identity_announced = true;
		fields = [];
		fields[0] = bz_log_kv( "t", GetTime() );
		fields[1] = bz_log_kv( "epoch", bz_match_epoch() );
		bz_log_emit( "PLAYER_SPAWN", bz_log_join( fields ) );
	}

	if ( !IsDefined( player.bz_build_parity_announced ) )
	{
		player.bz_build_parity_announced = true;
		version = maps\_bz_version::bz_get_build_version();
		commit = maps\_bz_version::bz_get_build_commit();
		build_id = bz_build_id_safe();
		player SetClientDvar( "bz_build_id", build_id );
		player SetClientDvar( "bz_host_build_id", build_id );
		fields = [];
		fields[0] = bz_log_kv( "version", version );
		fields[1] = bz_log_kv( "commit", commit );
		fields[2] = bz_log_kv( "build_id", build_id );
		fields[3] = bz_log_kv( "player", bz_build_parity_label( bz_get_player_label( player ) ) );
		fields[4] = bz_log_kv( "map", bz_build_parity_label( bz_get_map_name() ) );
		bz_log_emit( "BUILD_PARITY", bz_log_join( fields ) );
		// The Stage and Next Map badge shares this line during Gauntlet prep.
		if ( bz_gauntlet_dvar_enabled() )
		{
			player IPrintLn( "Build " + build_id );
		}
		else
		{
			player IPrintLn( "Base Zombies v" + version + " (" + commit + ") - Co-op: all players must share mod.ff + waw_gauntlet.iwd" );
		}
		player thread bz_watch_build_parity();
	}

	ensure_player_modifier_tables( player );
	bz_install_player_damage_hook( player );

	// A bled-out player loses parked Gauntlet equipment too. A restore in this same frame has just parked it.
	// Before the spawn hooks, so the STATUS line they refresh drops it as well (#388).
	if ( IsDefined( player.gauntlet_parked_time ) && player.gauntlet_parked_time != GetTime() )
	{
		player.gauntlet_parked_gear = undefined;
	}

	entries = get_hook_entries( "player_spawned" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( player );
			}
		}
	}

	bz_recompute_player_speed( player );
	bz_recompute_player_max_health( player );
	player thread bz_apply_player_fov();

	if ( IsDefined( player.gauntlet_bz_restore_pending ) && player.gauntlet_bz_restore_pending && IsDefined( player.bz_deferred_restore_fn ) )
	{
		[[ player.bz_deferred_restore_fn ]]( player, player.bz_deferred_restore_map );
	}
}

bz_on_player_downed( player )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	// A later probe can miss the blade returning during Last Stand.
	fields[1] = bz_log_kv( "boomerang_out", bz_bool_int( player.bz_boomerang_in_flight ) );
	bz_log_emit( "PLAYER_DOWNED", bz_log_join( fields ) );

	entries = get_hook_entries( "player_downed" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( player );
			}
		}
	}

	bz_recompute_player_speed( player );
	bz_recompute_player_max_health( player );
}

bz_on_player_revived( player, reviver )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}

	entries = get_hook_entries( "player_revived" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( player, reviver );
			}
		}
	}

	bz_recompute_player_speed( player );
	bz_recompute_player_max_health( player );
	player thread bz_apply_player_fov();
}

// Patched stock revive_success() after reviveplayer(), the weapon giveback and the revive
// trigger's deletion. Stock notifies player_revived BEFORE reviveplayer(), so player_revived
// hooks run before the engine resets the player; this is the first point after that reset.
bz_on_player_revive_settled( player )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}

	entries = get_hook_entries( "player_revive_settled" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( player );
			}
		}
	}
}

// Enhanced + Gauntlet: stock _zombiemode writes cg_fov at connect and spawn (65 in Co-op).
// Re-apply a wider FOV just after stock does; a revive re-applies it as a safety net.
// Override with `set bz_fov <65-120>` on the host; Classic Mode never runs this.
bz_get_player_fov()
{
	fov = GetDvarInt( "bz_fov" );
	if ( fov < 65 || fov > 120 )
	{
		fov = 90;
	}
	return fov;
}

bz_apply_player_fov()
{
	self endon( "disconnect" );
	self notify( "bz_apply_player_fov" );
	self endon( "bz_apply_player_fov" );
	level endon( "end_game" );

	// Re-apply for ~2 s so it lands after stock spawn/revive resets in any order.
	for ( i = 0; i < 8; i++ )
	{
		wait( 0.25 );
		if ( !IsDefined( self ) || !bz_enabled() )
		{
			return;
		}
		if ( IsDefined( self.revivetrigger ) )
		{
			// Still downed / mid-revive: wait until the player is back up.
			continue;
		}
		self SetClientDvar( "cg_fov", "" + bz_get_player_fov() );
	}
}

bz_on_round_start( round_num )
{
	if ( !bz_enabled() )
	{
		return;
	}

	r = 1;
	if ( IsDefined( round_num ) )
	{
		r = Int( round_num );
	}
	level.bz_current_round = r;

	fields = [];
	fields[0] = bz_log_kv( "round", r );
	// #289 round identity: engine clock and the match epoch shared with PLAYER_SPAWN.
	fields[1] = bz_log_kv( "t", GetTime() );
	fields[2] = bz_log_kv( "epoch", bz_match_epoch() );
	fields[3] = bz_log_kv( "players", GetPlayers().size );
	bz_log_emit( "ROUND_START", bz_log_join( fields ) );

	entries = get_hook_entries( "round_start" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( r );
			}
		}
	}
}

bz_on_end_game()
{
	if ( !bz_enabled() )
	{
		return;
	}

	if ( IsDefined( level.bz_end_game_notified ) && level.bz_end_game_notified )
	{
		return;
	}
	level.bz_end_game_notified = true;

	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		player = players[i];
		if ( IsDefined( player ) )
		{
			player.bz_build_parity_announced = undefined;
			player.bz_build_parity_pending = undefined;
			player SetClientDvar( "bz_host_build_id", "" );
		}
	}

	fields = [];
	fields[0] = bz_log_kv( "map", bz_get_map_name() );
	bz_log_emit( "END_GAME", bz_log_join( fields ) );

	entries = get_hook_entries( "end_game" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]();
			}
		}
	}

	// Emit level notify("end_game") AFTER cleanup and telemetry so Nacht,
	// Verruckt, and Shi No Numa terminate all `level endon("end_game")` child
	// threads cleanly without aborting cleanup early.
	level notify( "end_game" );
}

// ---------------------------------------------------------------------------
// Primary Weapon Slot Cap Seam (Mule Kick I = 3, Mule Kick II = 4)
// ---------------------------------------------------------------------------

bz_get_max_primary_weapons( player )
{
	if ( !bz_enabled() || !bz_perks_enabled() )
	{
		return 2;
	}

	cap = 2;
	if ( IsDefined( player ) && IsDefined( player.bz_max_primary_weapons ) && Int( player.bz_max_primary_weapons ) > cap )
	{
		cap = Int( player.bz_max_primary_weapons );
	}

	entries = get_hook_entries( "max_primary_weapons" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				res = [[ entry.fn ]]( player, cap );
				if ( IsDefined( res ) && Int( res ) > cap )
				{
					cap = Int( res );
				}
			}
		}
	}

	if ( cap < 2 )
	{
		cap = 2;
	}
	return cap;
}

// ---------------------------------------------------------------------------
// Unified Reserve Ammo Cap & Strict 1x Classic Mode Clamp (ADR-0005)
// ---------------------------------------------------------------------------

// Returns the exact effective reserve cap for weapon_name:
//   - Classic Mode (bz_enabled == 0): strictly 1x canonical stock reserve
//   - Base Zombies: 1x base, 1.5x Double PaP, 2.0x Double Ammo, 3.0x both. Scavenger multiplies each by 1.2.
bz_get_effective_max_stock( player, weapon_name )
{
	if ( !IsDefined( weapon_name ) || weapon_name == "" || weapon_name == "none" )
	{
		return 0;
	}
	engine_max = Int( WeaponMaxAmmo( weapon_name ) );
	base_max = maps\_bz_rules::bz_get_canonical_base_reserve( weapon_name, engine_max );
	if ( base_max <= 0 )
	{
		return 0;
	}
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return base_max;
	}

	has_double_ammo = bz_perks_enabled() && bz_has_apex_safe( player, "double_ammo" );
	is_double_pap = bz_pap_enabled() && bz_is_double_pap_safe( player, weapon_name );
	mult = maps\_bz_rules::bz_calc_reserve_ammo_mult( has_double_ammo, is_double_pap, player );
	return Int( base_max * mult );
}

// Normalizes reserve stock right after GiveMaxAmmo() / weapon pickup / Max Ammo.
// In Classic Mode, silently clamps 3x-staged stock weapons strictly to 1x with zero BZ side effects.
bz_normalize_weapon_stock( player, weapon_name )
{
	if ( !IsDefined( player ) || !IsDefined( weapon_name ) || weapon_name == "" || weapon_name == "none" )
	{
		return 0;
	}
	if ( !player HasWeapon( weapon_name ) )
	{
		return 0;
	}

	eff_max = bz_get_effective_max_stock( player, weapon_name );
	cur_stock = Int( player GetWeaponAmmoStock( weapon_name ) );

	if ( !bz_enabled() )
	{
		if ( eff_max >= 0 && cur_stock > eff_max )
		{
			player SetWeaponAmmoStock( weapon_name, eff_max );
			return eff_max;
		}
		return cur_stock;
	}

	player SetWeaponAmmoStock( weapon_name, eff_max );
	return eff_max;
}

// Normalizes all primary weapons for all players (called unconditionally at end of full_ammo_powerup
// so Classic Mode Max Ammo always enforces exact 1x stock reserve across all 72 staged stock weapons).
bz_normalize_all_player_stocks()
{
	players = GetPlayers();
	if ( !IsDefined( players ) )
	{
		return 0;
	}
	updated = 0;
	for ( i = 0; i < players.size; i++ )
	{
		p = players[i];
		if ( !IsDefined( p ) )
		{
			continue;
		}
		primaries = p GetWeaponsListPrimaries();
		if ( !IsDefined( primaries ) )
		{
			continue;
		}
		for ( j = 0; j < primaries.size; j++ )
		{
			bz_normalize_weapon_stock( p, primaries[j] );
			updated++;
		}
	}
	return updated;
}

// ---------------------------------------------------------------------------
// Chainable Player Damage Override Seam (Second Chance, Blast Shield, Lightweight)
// ---------------------------------------------------------------------------

bz_player_damage_override( eInflictor, eAttacker, iDamage, iDFlags, sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, modelIndex, psOffsetTime )
{
	prev_cb = undefined;
	if ( IsDefined( self ) && IsDefined( self.bz_prev_player_damage_cb ) )
	{
		prev_cb = self.bz_prev_player_damage_cb;
	}
	else if ( IsDefined( level.bz_prev_player_damage_cb ) )
	{
		prev_cb = level.bz_prev_player_damage_cb;
	}

	if ( !bz_enabled() )
	{
		if ( IsDefined( prev_cb ) )
		{
			return self [[ prev_cb ]]( eInflictor, eAttacker, iDamage, iDFlags, sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, modelIndex, psOffsetTime );
		}
		return iDamage;
	}

	// Run Base Zombies damage interception hooks (invulnerability, Blast Shield,
	// Lightweight fall immunity, Second Chance) BEFORE forwarding to stock
	// player_damage_override (prev_cb). In WaW 1.7, stock player_damage_override
	// immediately applies finishPlayerDamageWrapper / PlayerLastStand / end_game
	// on lethal hits, so cancelled damage must short-circuit before prev_cb runs.
	ctx = SpawnStruct();
	ctx.player = self;
	ctx.inflictor = eInflictor;
	ctx.attacker = eAttacker;
	ctx.base_damage = iDamage;
	ctx.damage = iDamage;
	ctx.flags = iDFlags;
	ctx.mod = sMeansOfDeath;
	ctx.weapon = sWeapon;
	ctx.point = vPoint;
	ctx.dir = vDir;
	ctx.hit_loc = sHitLoc;
	ctx.model_index = modelIndex;
	ctx.ps_offset_time = psOffsetTime;
	ctx.cancelled = false;

	entries = get_hook_entries( "player_damage" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( self, ctx );
				if ( IsDefined( ctx.cancelled ) && ctx.cancelled )
				{
					return 0;
				}
			}
		}
	}

	out_dmg = Int( ctx.damage );
	if ( out_dmg <= 0 )
	{
		return 0;
	}

	if ( IsDefined( prev_cb ) )
	{
		prev_res = self [[ prev_cb ]]( eInflictor, eAttacker, out_dmg, iDFlags, sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, modelIndex, psOffsetTime );
		if ( IsDefined( prev_res ) )
		{
			out_dmg = Int( prev_res );
			if ( out_dmg < 0 )
			{
				out_dmg = 0;
			}
		}
	}

	return out_dmg;
}

// ---------------------------------------------------------------------------
// Zombie Actor Damage Dispatch Seam (AP, DT II, Titan, Assassin, Double PaP, Melee)
// ---------------------------------------------------------------------------

bz_install_actor_damage_hooks()
{
	if ( !bz_enabled() )
	{
		return;
	}

	if ( !IsDefined( level.bz_actor_damage_hooked ) || !level.bz_actor_damage_hooked )
	{
		if ( IsDefined( level.global_damage_func ) && level.global_damage_func != ::bz_global_damage_wrapper )
		{
			level.bz_prev_global_damage_func = level.global_damage_func;
		}
		level.global_damage_func = ::bz_global_damage_wrapper;

		if ( IsDefined( level.global_damage_func_ads ) && level.global_damage_func_ads != ::bz_global_damage_ads_wrapper )
		{
			level.bz_prev_global_damage_func_ads = level.global_damage_func_ads;
		}
		level.global_damage_func_ads = ::bz_global_damage_ads_wrapper;

		level.bz_actor_damage_hooked = true;
	}
}

bz_global_damage_wrapper( mod, hit_location, hit_origin, player, is_dog )
{
	self bz_handle_global_actor_damage( level.bz_prev_global_damage_func, mod, hit_location, hit_origin, player, is_dog );
}

bz_global_damage_ads_wrapper( mod, hit_location, hit_origin, player )
{
	self bz_handle_global_actor_damage( level.bz_prev_global_damage_func_ads, mod, hit_location, hit_origin, player, undefined );
}

bz_handle_global_actor_damage( prev_cb, mod, hit_location, hit_origin, player, is_dog )
{
	// Guard against re-entrant DoDamage triggered by our own scripted/bonus damage.
	// Always clear the flag on entry; only swallow fresh MOD_UNKNOWN echoes so rapid real
	// weapon hits within 100ms (MG42/PPSh/Thompson/etc.) never lose hit points or bonuses,
	// and apply stock Insta-Kill eligibility before returning on scripted hits (F1 / S7).
	if ( IsDefined( self ) && IsDefined( self.bz_in_damage_dispatch ) && self.bz_in_damage_dispatch )
	{
		is_fresh = !IsDefined( self.bz_damage_dispatch_time ) || ( GetTime() - self.bz_damage_dispatch_time ) <= 100;
		norm_re_mod = "";
		if ( IsDefined( mod ) )
		{
			norm_re_mod = tolower( "" + mod );
		}
		// The riflebullet fallback's echo arrives in the frame it was dealt; a later rifle bullet is a real
		// hit even if the flag is still set (#187).
		is_fallback_echo = IsDefined( self.bz_in_damage_dispatch_fallback ) && self.bz_in_damage_dispatch_fallback && norm_re_mod == "mod_rifle_bullet" &&
			IsDefined( self.bz_damage_dispatch_time ) && GetTime() == self.bz_damage_dispatch_time &&
			IsDefined( player ) && IsDefined( self.bz_damage_dispatch_attacker ) && player == self.bz_damage_dispatch_attacker;
		is_scripted_mod = ( norm_re_mod == "" || norm_re_mod == "mod_unknown" || is_fallback_echo );
		self.bz_in_damage_dispatch = false;
		self.bz_in_damage_dispatch_fallback = false;
		if ( is_fresh && is_scripted_mod )
		{
			// S7: Match stock _zombiemode_powerups::check_for_instakill using zombie_insta_kill
			// alone (never zombie_powerup_insta_kill_on, which is the separate HUD timer).
			insta_on = IsDefined( level.zombie_vars ) &&
				IsDefined( level.zombie_vars["zombie_insta_kill"] ) &&
				level.zombie_vars["zombie_insta_kill"];
			is_shielded = IsDefined( self.magic_bullet_shield ) && self.magic_bullet_shield;
			is_boss = IsDefined( self.animname ) && self.animname == "boss_zombie";
			if ( insta_on && !is_shielded && !is_boss && IsAlive( self ) && IsDefined( player ) && IsPlayer( player ) && IsAlive( player ) )
			{
				ik_org = hit_origin;
				if ( !IsDefined( ik_org ) && IsDefined( self.origin ) )
				{
					ik_org = self.origin;
				}
				if ( !IsDefined( ik_org ) )
				{
					ik_org = ( 0, 0, 0 );
				}
				// F8: Notify before lethal DoDamage so a caller holding endon("death") never drops it.
				player notify( "zombie_killed" );
				self DoDamage( self.health + 666, ik_org, player );
			}
			return;
		}
	}

	// What stock takes from this hit: the engine damage (already applied) plus the DoDamage its own
	// callback adds. damagetaken alone can read either one after the callback (#133).
	stock_dealt = 0;
	stock_hp = 0;
	if ( IsDefined( self.damagetaken ) )
	{
		stock_dealt = Int( self.damagetaken );
	}
	if ( IsDefined( self.health ) )
	{
		stock_hp = Int( self.health );
	}

	if ( IsDefined( prev_cb ) )
	{
		if ( IsDefined( is_dog ) )
		{
			self [[ prev_cb ]]( mod, hit_location, hit_origin, player, is_dog );
		}
		else
		{
			self [[ prev_cb ]]( mod, hit_location, hit_origin, player );
		}
	}

	if ( !bz_enabled() || !IsDefined( self ) || !IsDefined( player ) || !IsPlayer( player ) )
	{
		return;
	}

	if ( IsDefined( self.health ) && Int( self.health ) < stock_hp )
	{
		stock_dealt += stock_hp - Int( self.health );
	}
	self.bz_stock_dealt = stock_dealt;

	if ( IsDefined( mod ) && tolower( "" + mod ) == "mod_melee" )
	{
		bz_mark_swing_hit( self, player );
	}

	is_alive_target = IsAlive( self );
	is_war_club_melee = IsDefined( mod ) && tolower( "" + mod ) == "mod_melee" &&
		bz_elements_enabled() &&
		maps\_bz_state::bz_state_get_melee_slot( player ) == "war_club";

	if ( !is_alive_target && !is_war_club_melee )
	{
		return;
	}

	base_dmg = 0;
	if ( IsDefined( self.damagetaken ) && Int( self.damagetaken ) > 0 )
	{
		base_dmg = Int( self.damagetaken );
	}
	else if ( IsDefined( mod ) && tolower( "" + mod ) == "mod_melee" )
	{
		base_dmg = 150;
	}
	else
	{
		base_dmg = 50;
	}

	weap = "";
	if ( IsDefined( self.damageweapon ) && self.damageweapon != "" )
	{
		weap = self.damageweapon;
	}
	else
	{
		weap = player GetCurrentWeapon();
	}

	origin = hit_origin;
	if ( !IsDefined( origin ) && IsDefined( self.origin ) )
	{
		origin = self.origin;
	}
	if ( !IsDefined( origin ) )
	{
		origin = ( 0, 0, 0 );
	}

	if ( IsDefined( mod ) && tolower( "" + mod ) == "mod_melee" )
	{
		if ( player HasPerk( "specialty_altmelee" ) || ( IsDefined( player.has_altmelee ) && player.has_altmelee ) )
		{
			maps\_bz_state::bz_state_sync_bowie_ownership( player, true );
		}
	}

	pre_dispatch_hp = 0;
	if ( IsDefined( self.health ) && Int( self.health ) > 0 )
	{
		pre_dispatch_hp = Int( self.health );
	}

	self.bz_in_post_hit_dispatch = true;
	final_dmg = bz_actor_damage_dispatch( self, player, player, base_dmg, 0, mod, weap, origin, ( 0, 0, 0 ), hit_location, 0 );
	self.bz_in_post_hit_dispatch = false;
	extra = Int( final_dmg ) - Int( base_dmg );
	if ( extra < 0 && IsDefined( self ) && IsAlive( self ) )
	{
		// A hook scaled the hit down (Headhunter's 0.7x body shots, Gauntlet ADR-0005). The engine and stock
		// have already dealt it in full, so give the difference back. No other hook scales a hit below 1x.
		refund = 0 - extra;
		if ( refund > stock_dealt )
		{
			refund = stock_dealt;
		}
		hp = Int( self.health ) + refund;
		if ( IsDefined( self.maxhealth ) && hp > Int( self.maxhealth ) )
		{
			hp = Int( self.maxhealth );
		}
		self.health = hp;
	}
	if ( extra > 0 && IsDefined( self ) && IsAlive( self ) )
	{
		// An Assassin's forward melee bonus re-deals like the Backstab, so both directions match (ADR-0009).
		assassin_melee = bz_classes_enabled() && IsDefined( mod ) && tolower( "" + mod ) == "mod_melee" && bz_get_class_safe( player ) == "assassin";
		bz_scripted_melee_damage( self, player, extra, origin, pre_dispatch_hp, assassin_melee );
	}
}

// Scripted damage after a hit (the forward hit's bonus, an Assassin Backstab): one guarded DoDamage, then
// WaW's stock riflebullet bypass when a held weapon's locNone multiplier (Flamethrower, Wunderwaffe)
// scaled the blow down: a lethal blow still kills. With redeal_zeroed (the Backstab, an Assassin's forward
// melee bonus) a blow that dealt nothing is dealt again in full, as bz_companions_impact_damage does; the
// forward bonus otherwise keeps the lethal bypass only (it runs for every means of death, the
// Flamethrower's own burn bonus included).
// hp_before is the zombie's health before the hit.
bz_scripted_melee_damage( zombie, attacker, dmg, origin, hp_before, redeal_zeroed )
{
	zombie.bz_in_damage_dispatch = true;
	zombie.bz_in_damage_dispatch_fallback = false;
	zombie.bz_damage_dispatch_time = GetTime();
	zombie DoDamage( dmg, origin, attacker );

	if ( hp_before <= 0 || !IsDefined( zombie ) || !IsAlive( zombie ) )
	{
		return;
	}
	fallback_dmg = 0;
	if ( dmg >= hp_before )
	{
		fallback_dmg = Int( zombie.health ) + 1000;
	}
	else if ( redeal_zeroed && Int( zombie.health ) >= hp_before )
	{
		fallback_dmg = dmg;
	}
	if ( fallback_dmg > 0 )
	{
		zombie.bz_in_damage_dispatch = true;
		zombie.bz_in_damage_dispatch_fallback = true;
		zombie.bz_damage_dispatch_time = GetTime();
		zombie.bz_damage_dispatch_attacker = attacker;
		zombie DoDamage( fallback_dmg, origin, attacker, undefined, "riflebullet" );
	}
}

// Which zombies a player's own swing struck: the forward melee hit and the War Club smash stamp the
// zombie, so the Assassin Backstab skips exactly those and nobody else's damage cancels it.
// One stamp per player, so a teammate's hit on the same zombie does not erase this player's stamp.
bz_mark_swing_hit( zombie, attacker )
{
	if ( !IsDefined( zombie.bz_swing_hit_ms ) )
	{
		zombie.bz_swing_hit_ms = [];
	}
	zombie.bz_swing_hit_ms[ attacker GetEntityNumber() ] = GetTime();
}

bz_was_hit_by_swing( zombie, attacker, since_ms )
{
	if ( !IsDefined( zombie.bz_swing_hit_ms ) )
	{
		return false;
	}
	hit_ms = zombie.bz_swing_hit_ms[ attacker GetEntityNumber() ];
	return IsDefined( hit_ms ) && hit_ms >= since_ms;
}

bz_actor_damage_dispatch( zombie, eInflictor, eAttacker, iDamage, iDFlags, sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, psOffsetTime )
{
	if ( !bz_enabled() )
	{
		return iDamage;
	}

	ctx = SpawnStruct();
	ctx.zombie = zombie;
	ctx.inflictor = eInflictor;
	ctx.attacker = eAttacker;
	ctx.base_damage = iDamage;
	ctx.damage = iDamage;
	ctx.damage_mult = 1.0;
	ctx.bonus_damage = 0;
	ctx.instant_kill = false;
	ctx.flags = iDFlags;
	ctx.mod = sMeansOfDeath;
	ctx.weapon = sWeapon;
	ctx.point = vPoint;
	ctx.dir = vDir;
	ctx.hit_loc = sHitLoc;
	ctx.ps_offset_time = psOffsetTime;

	// Apply before the Elite armour hook. Instant kills bypass multipliers below.
	if ( IsDefined( eAttacker ) && IsDefined( eAttacker.gauntlet_adrenaline ) && eAttacker.gauntlet_adrenaline &&
		( !IsDefined( eAttacker.bz_companion_blow ) || !eAttacker.bz_companion_blow ) )
	{
		ctx.damage_mult = 1.25;
	}

	if ( IsDefined( eAttacker ) && IsDefined( eAttacker.gauntlet_boons ) && IsSubStr( eAttacker.gauntlet_boons, "D" ) &&
		( !IsDefined( eAttacker.bz_companion_blow ) || !eAttacker.bz_companion_blow ) &&
		( sHitLoc == "head" || sHitLoc == "helmet" || sHitLoc == "neck" ) )
	{
		ctx.damage_mult = ctx.damage_mult * 1.10;
	}

	entries = get_hook_entries( "actor_damage" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( zombie, ctx );
			}
		}
	}

	if ( IsDefined( ctx.instant_kill ) && ctx.instant_kill )
	{
		base_floor = 0;
		if ( IsDefined( iDamage ) && Int( iDamage ) > 0 )
		{
			base_floor = Int( iDamage );
		}
		if ( IsDefined( zombie ) && IsDefined( zombie.health ) && Int( zombie.health ) > 0 )
		{
			return base_floor + Int( zombie.health ) + 1000;
		}
		if ( IsDefined( zombie ) && IsDefined( zombie.maxhealth ) && Int( zombie.maxhealth ) > 0 )
		{
			return base_floor + Int( zombie.maxhealth ) + 1000;
		}
		return base_floor + 999999;
	}

	final_dmg = Int( ( ctx.damage * ctx.damage_mult ) + ctx.bonus_damage );
	if ( final_dmg < 0 )
	{
		final_dmg = 0;
	}
	// Grenadier (#133): the zombie takes stock_dealt plus what the hooks add past iDamage. Adding that
	// whole sum again deals exactly twice what the same hit deals without the perk.
	if ( IsDefined( ctx.double_stock_dealt ) )
	{
		final_dmg += ctx.double_stock_dealt + final_dmg - iDamage;
	}
	return final_dmg;
}

// ---------------------------------------------------------------------------
// Economy & Station Popup Seams (Broker Points/Box Discount, Menu Responses)
// ---------------------------------------------------------------------------

bz_points_modify( player, amount, source, mod, hit_loc )
{
	if ( !IsDefined( amount ) )
	{
		return 0;
	}
	if ( !bz_enabled() || amount <= 0 )
	{
		return amount;
	}
	if ( bz_points_companion_muted( player, source ) )
	{
		return 0;
	}

	ctx = SpawnStruct();
	ctx.player = player;
	ctx.base_amount = amount;
	ctx.amount = amount;
	ctx.multiplier = 1.0;
	ctx.source = source;
	ctx.mod = mod;
	ctx.hit_loc = hit_loc;

	if ( IsDefined( player ) && IsDefined( player.gauntlet_boons ) && IsSubStr( player.gauntlet_boons, "T" ) )
	{
		ctx.multiplier = 1.10;
	}

	entries = get_hook_entries( "points_modify" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( player, ctx );
			}
		}
	}

	final_amount = Int( ctx.amount * ctx.multiplier );
	if ( final_amount < 0 )
	{
		final_amount = 0;
	}
	return final_amount;
}

// Companions pay no points (#397, Base Zombies ADR-0002): a stock hit ("damage", "damage_ads") or kill ("death")
// award to a Companion's owner is muted while _bz_companions has a blow open on the owner (bz_companion_blow,
// counted in bz_companion_blow_hits / _kills), or when it pays off the oldest matching blow within its
// 250 ms window. Any other award (repairs, Power-ups, Bonus Points) is paid.
bz_points_companion_muted( player, source )
{
	if ( !IsDefined( player ) || !IsDefined( source ) )
	{
		return false;
	}
	is_kill = source == "death";
	if ( !is_kill && source != "damage" && source != "damage_ads" )
	{
		return false;
	}
	if ( IsDefined( player.bz_companion_blow ) && player.bz_companion_blow )
	{
		if ( is_kill )
		{
			player.bz_companion_blow_kills++;
		}
		else
		{
			player.bz_companion_blow_hits++;
		}
		return true;
	}
	if ( !IsDefined( player.bz_companion_debts ) )
	{
		return false;
	}
	now = GetTime();
	for ( i = 0; i < player.bz_companion_debts.size; i++ )
	{
		debt = player.bz_companion_debts[i];
		if ( now > debt.expires )
		{
			continue;
		}
		if ( is_kill && debt.kills > 0 )
		{
			debt.kills--;
			return true;
		}
		if ( !is_kill && debt.hits > 0 )
		{
			debt.hits--;
			return true;
		}
	}
	return false;
}

// One plan per stock powerup_drop() call. Stock decides a drop like this (all four Stock Maps):
//   1. rand_drop = RandomInt( 100 ).
//   2. No drop once level.powerup_drop_count reaches zombie_powerup_drop_max_per_round (4). The count
//      resets each round and at the end of a dog round.
//   3. rand_drop 0-2 drops (3%). Anything else drops only when zombie_drop_item is set, which
//      watch_for_drop() does when the team's score_total passes a threshold that grows by
//      zombie_powerup_drop_increment (2000, then x1.14 each time).
//   4. The spot must touch a playable_area. A drop raises the count and clears zombie_drop_item.
// Modules may lower rand_drop to force a drop or raise the cap for this one kill.
bz_powerup_drop_plan( rand_drop, killer )
{
	plan = SpawnStruct();
	plan.killer = killer;
	plan.rand_drop = rand_drop;
	plan.base_cap = level.zombie_vars["zombie_powerup_drop_max_per_round"];
	plan.cap = plan.base_cap;
	plan.is_bonus = false;
	bz_dispatch_powerup_plan( "powerup_drop_plan", plan );
	return plan;
}

bz_powerup_dropped( plan )
{
	bz_dispatch_powerup_plan( "powerup_dropped", plan );
}

bz_dispatch_powerup_plan( hook_name, plan )
{
	entries = get_hook_entries( hook_name );
	if ( !IsDefined( entries ) )
	{
		return;
	}
	for ( i = 0; i < entries.size; i++ )
	{
		entry = entries[i];
		if ( bz_is_gate_open( entry.gate ) )
		{
			[[ entry.fn ]]( plan );
		}
	}
}

bz_box_cost_modify( player, base_cost )
{
	if ( !IsDefined( base_cost ) )
	{
		return 950;
	}
	if ( !bz_enabled() )
	{
		return base_cost;
	}

	ctx = SpawnStruct();
	ctx.player = player;
	ctx.base_cost = base_cost;
	ctx.cost = base_cost;
	ctx.multiplier = 1.0;

	entries = get_hook_entries( "box_cost_modify" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( player, ctx );
			}
		}
	}

	final_cost = Int( ctx.cost * ctx.multiplier );
	if ( final_cost < 0 )
	{
		final_cost = 0;
	}
	return final_cost;
}

bz_on_menu_response( player, menu, response )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return false;
	}

	norm_menu = "";
	if ( IsDefined( menu ) )
	{
		norm_menu = ToLower( "" + menu );
	}
	is_parity_menu = ( norm_menu == "bz_parity" || IsSubStr( norm_menu, "bz_parity" ) );
	if ( !is_parity_menu && ( norm_menu == "" || norm_menu == "-1" ) &&
		IsDefined( player.bz_build_parity_pending ) && player.bz_build_parity_pending &&
		IsDefined( response ) && response.size >= 6 && GetSubStr( response, 0, 6 ) == "build:" )
	{
		is_parity_menu = true;
	}
	if ( IsDefined( level.gauntlet_boon_response_fn ) && IsDefined( player.gauntlet_boon_open ) &&
		( norm_menu == "gauntlet_boons" || norm_menu == "ui/scriptmenus/gauntlet_boons.menu" ||
		  norm_menu == "-1" || norm_menu == "" ) && IsDefined( response ) && response.size >= 6 &&
		GetSubStr( response, 0, 5 ) == "boon_" )
	{
		return [[ level.gauntlet_boon_response_fn ]]( player, response );
	}
	if ( is_parity_menu )
	{
		bz_handle_build_parity_response( player, response );
		return true;
	}

	entries = get_hook_entries( "menu_response" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				handled = [[ entry.fn ]]( player, menu, response );
				if ( IsDefined( handled ) && handled )
				{
					return true;
				}
			}
		}
	}
	return false;
}

// Dispatches validated Station purchases to Chunk 3 feature modules (_bz_perks,
// _bz_classes, _bz_pap) without coupling _bz_stations to downstream internals.
bz_on_item_purchased( player, category, item_id, result, weapon_name )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}

	ctx = SpawnStruct();
	ctx.player = player;
	ctx.category = category;
	ctx.item_id = item_id;
	ctx.result = result;
	ctx.weapon_name = weapon_name;

	entries = get_hook_entries( "item_purchased" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( ctx );
			}
		}
	}
}

// Dispatches real wall-buy weapon and ammo purchases from _zombiemode_weapons.gsc
// to Double Ammo (2x wall ammo refill).
bz_on_wall_buy( player, weapon_name, origin, is_ammo )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}

	ammo_flag = ( IsDefined( is_ammo ) && is_ammo );
	// The existing stock hook runs only for an actual gun grant or a
	// successful ammo_give. The observer independently checks the debit.
	shop_target = weapon_name + ":gun";
	if ( ammo_flag )
	{
		shop_target = weapon_name + ":ammo";
	}
	maps\_bz_test_seam::bz_test_observe_shop( player, shop_target, -1 );
	entries = get_hook_entries( "wall_buy" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( player, weapon_name, origin, ammo_flag );
			}
		}
	}
}

// Unified revive time query (Quick Revive I/II + Field Medic instant/2x) used
// by patched _laststand.gsc as well as _bz_perks and _bz_classes.
bz_get_revive_time( reviver, base_time )
{
	t_base = 3.0;
	if ( IsDefined( base_time ) && base_time > 0.0 )
	{
		t_base = base_time;
	}
	if ( !bz_enabled() || !IsDefined( reviver ) )
	{
		return t_base;
	}

	has_qr = false;
	has_qr2 = false;
	if ( bz_perks_enabled() )
	{
		has_qr = bz_has_perk_safe( reviver, "quick_revive" ) || reviver HasPerk( "specialty_quickrevive" );
		has_qr2 = maps\_bz_state::bz_state_has_perk_t2( reviver, "quick_revive" );
	}
	else if ( reviver HasPerk( "specialty_quickrevive" ) )
	{
		has_qr = true;
	}

	class_id = "";
	if ( bz_classes_enabled() )
	{
		class_id = bz_get_class_safe( reviver );
	}

	res = maps\_bz_rules::bz_calc_revive_time( t_base, has_qr, has_qr2, class_id );
	if ( res <= 0.0 )
	{
		return 0.05;
	}
	return res;
}

// ---------------------------------------------------------------------------
// Unified Shared Composition Helpers (Speed & Max Health)
// Prevents Perks + Classes from overwriting each other's speed or maxhealth.
// ---------------------------------------------------------------------------

ensure_player_modifier_tables( player )
{
	if ( !IsDefined( player.bz_speed_mod_keys ) )
	{
		player.bz_speed_mod_keys = [];
	}
	if ( !IsDefined( player.bz_speed_mods ) )
	{
		player.bz_speed_mods = [];
	}
	if ( !IsDefined( player.bz_base_hp_keys ) )
	{
		player.bz_base_hp_keys = [];
	}
	if ( !IsDefined( player.bz_base_hp_mods ) )
	{
		player.bz_base_hp_mods = [];
	}
	if ( !IsDefined( player.bz_hp_mult_keys ) )
	{
		player.bz_hp_mult_keys = [];
	}
	if ( !IsDefined( player.bz_hp_mult_mods ) )
	{
		player.bz_hp_mult_mods = [];
	}
}

add_unique_key( keys, key )
{
	for ( i = 0; i < keys.size; i++ )
	{
		if ( keys[i] == key )
		{
			return keys;
		}
	}
	idx = keys.size;
	keys[idx] = key;
	return keys;
}

bz_set_speed_modifier( player, mod_key, multiplier )
{
	if ( !IsDefined( player ) || !IsDefined( mod_key ) )
	{
		return;
	}
	ensure_player_modifier_tables( player );
	key = tolower( "" + mod_key );
	player.bz_speed_mod_keys = add_unique_key( player.bz_speed_mod_keys, key );
	player.bz_speed_mods[key] = multiplier;
}

bz_clear_speed_modifier( player, mod_key )
{
	if ( !IsDefined( player ) || !IsDefined( mod_key ) || !IsDefined( player.bz_speed_mods ) )
	{
		return;
	}
	key = tolower( "" + mod_key );
	player.bz_speed_mods[key] = undefined;
}

bz_recompute_player_speed( player )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return 1.0;
	}

	ensure_player_modifier_tables( player );
	scale = 1.0;
	if ( IsDefined( player.gauntlet_boons ) && IsSubStr( player.gauntlet_boons, "S" ) )
	{
		scale = 1.10;
	}
	for ( i = 0; i < player.bz_speed_mod_keys.size; i++ )
	{
		key = player.bz_speed_mod_keys[i];
		val = player.bz_speed_mods[key];
		if ( IsDefined( val ) && val > 0 )
		{
			scale = scale * val;
		}
	}

	ctx = SpawnStruct();
	ctx.player = player;
	ctx.scale = scale;

	entries = get_hook_entries( "speed_scale" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( player, ctx );
			}
		}
	}

	final_scale = ctx.scale;
	if ( final_scale < 0.5 )
	{
		final_scale = 0.5;
	}
	if ( final_scale > 2.0 )
	{
		final_scale = 2.0;
	}

	player.bz_move_speed_scale = final_scale;
	applied = final_scale;
	if ( IsDefined( player.bz_slide_mult ) && player.bz_slide_mult > 1.0 )
	{
		// A slide (#169) rides on top of the composed scale and its own ceiling, never into
		// bz_move_speed_scale, so the sprint test keeps reading the player's ordinary speed.
		applied = final_scale * player.bz_slide_mult;
		cap = maps\_bz_rules::bz_get_slide_scale_cap();
		if ( applied > cap )
		{
			applied = cap;
		}
	}
	player SetMoveSpeedScale( applied );
	return final_scale;
}

bz_set_base_max_health( player, mod_key, base_hp )
{
	if ( !IsDefined( player ) || !IsDefined( mod_key ) )
	{
		return;
	}
	ensure_player_modifier_tables( player );
	key = tolower( "" + mod_key );
	player.bz_base_hp_keys = add_unique_key( player.bz_base_hp_keys, key );
	player.bz_base_hp_mods[key] = Int( base_hp );
}

bz_clear_base_max_health( player, mod_key )
{
	if ( !IsDefined( player ) || !IsDefined( mod_key ) || !IsDefined( player.bz_base_hp_mods ) )
	{
		return;
	}
	key = tolower( "" + mod_key );
	player.bz_base_hp_mods[key] = undefined;
}

bz_set_max_health_mult( player, mod_key, mult )
{
	if ( !IsDefined( player ) || !IsDefined( mod_key ) )
	{
		return;
	}
	ensure_player_modifier_tables( player );
	key = tolower( "" + mod_key );
	player.bz_hp_mult_keys = add_unique_key( player.bz_hp_mult_keys, key );
	player.bz_hp_mult_mods[key] = mult;
}

bz_clear_max_health_mult( player, mod_key )
{
	if ( !IsDefined( player ) || !IsDefined( mod_key ) || !IsDefined( player.bz_hp_mult_mods ) )
	{
		return;
	}
	key = tolower( "" + mod_key );
	player.bz_hp_mult_mods[key] = undefined;
}

// The composed max health (Juggernog, Titan, hooks) with no write to the player.
bz_compute_player_max_health( player )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return 100;
	}

	ensure_player_modifier_tables( player );

	base_hp = 100;
	if ( player HasPerk( "specialty_armorvest" ) )
	{
		base_hp = 160;
	}

	for ( i = 0; i < player.bz_base_hp_keys.size; i++ )
	{
		key = player.bz_base_hp_keys[i];
		val = player.bz_base_hp_mods[key];
		if ( IsDefined( val ) && Int( val ) > base_hp )
		{
			base_hp = Int( val );
		}
	}

	mult = 1.0;
	if ( IsDefined( player.gauntlet_boons ) && IsSubStr( player.gauntlet_boons, "H" ) )
	{
		mult = 1.10;
	}
	for ( i = 0; i < player.bz_hp_mult_keys.size; i++ )
	{
		key = player.bz_hp_mult_keys[i];
		mval = player.bz_hp_mult_mods[key];
		if ( IsDefined( mval ) && mval > 0 )
		{
			mult = mult * mval;
		}
	}

	ctx = SpawnStruct();
	ctx.player = player;
	ctx.base_hp = base_hp;
	ctx.mult = mult;
	ctx.flat_bonus = 0;

	entries = get_hook_entries( "max_health" );
	if ( IsDefined( entries ) )
	{
		for ( i = 0; i < entries.size; i++ )
		{
			entry = entries[i];
			if ( bz_is_gate_open( entry.gate ) )
			{
				[[ entry.fn ]]( player, ctx );
			}
		}
	}

	max_hp = Int( ( ctx.base_hp * ctx.mult ) + ctx.flat_bonus );
	if ( max_hp < 100 )
	{
		max_hp = 100;
	}
	return max_hp;
}

bz_recompute_player_max_health( player )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return 100;
	}

	max_hp = bz_compute_player_max_health( player );

	old_max = 100;
	if ( IsDefined( player.maxhealth ) && Int( player.maxhealth ) > 0 )
	{
		old_max = Int( player.maxhealth );
	}

	player.maxhealth = max_hp;
	if ( IsDefined( player.health ) && Int( player.health ) > 0 )
	{
		if ( max_hp > old_max )
		{
			player.health = Int( player.health ) + ( max_hp - old_max );
		}
		if ( Int( player.health ) > max_hp )
		{
			player.health = max_hp;
		}
		// WaW 1.7 resets player.maxhealth back to 100 whenever player.health is written.
		player.maxhealth = max_hp;
	}
	return max_hp;
}

// Stock Verruckt and Shi No Numa run check_for_jugg_perk(): every 0.5 s a Juggernog owner gains health
// and is clamped to a hard 160. A health write also drops player.maxhealth to the written value, so the
// stock loop wiped Titan 2x and Juggernog II (440 became 160 half a second after every Stage start).
// build_mod.py puts this call in place of that clamp: the stock heal stays, but tops out at the
// composed max and puts the composed max back.
bz_jugg_heal_clamp( player )
{
	if ( !IsDefined( player ) || !bz_enabled() )
	{
		return;
	}

	max_hp = bz_compute_player_max_health( player );
	hp = Int( player.health );
	if ( hp > max_hp )
	{
		hp = max_hp;
	}
	player.health = hp;
	player.maxhealth = max_hp;
}

// ---------------------------------------------------------------------------
// Unified Hellhound Detection & Protection Helpers
// GetAiSpeciesArray("axis", "all") includes Hellhounds; these guards prevent
// script CC loops from freezing dog animations or breaking dog_spawn_fx().
// ---------------------------------------------------------------------------

bz_is_dog_entity( ent )
{
	if ( !IsDefined( ent ) )
	{
		return false;
	}
	if ( IsDefined( ent.animname ) && tolower( "" + ent.animname ) == "zombie_dog" )
	{
		return true;
	}
	if ( IsDefined( ent.targetname ) && tolower( "" + ent.targetname ) == "zombie_dog" )
	{
		return true;
	}
	if ( IsDefined( ent.species ) && tolower( "" + ent.species ) == "dog" )
	{
		return true;
	}
	if ( IsDefined( ent.is_dog ) && ent.is_dog )
	{
		return true;
	}
	return false;
}

bz_is_spawning_dog( ent )
{
	if ( !bz_is_dog_entity( ent ) )
	{
		return false;
	}
	if ( IsDefined( ent.bz_spawning_dog ) && ent.bz_spawning_dog )
	{
		return true;
	}
	if ( IsDefined( ent.ignoreall ) && ent.ignoreall && ( !IsDefined( ent.bz_stunned ) || !ent.bz_stunned ) )
	{
		ent.bz_dog_spawn_grace_until = GetTime() + 250;
		return true;
	}
	if ( IsDefined( ent.magic_bullet_shield ) && ent.magic_bullet_shield )
	{
		ent.bz_dog_spawn_grace_until = GetTime() + 250;
		return true;
	}
	if ( IsDefined( ent.bz_dog_spawn_grace_until ) && GetTime() < Int( ent.bz_dog_spawn_grace_until ) )
	{
		return true;
	}
	return false;
}

// ---------------------------------------------------------------------------
// Unified Zombie Move-Rate & Stun/Freeze/Slow Composition
// Priority: Frozen/Stunned (0.01 + ignoreall) > Crossbow Pin (0.30) > Variant Cryo (0.50) > Acid Slow (0.60) > Flame (0.80) > Base.
// Prevents Flamethrower 0.80 from overwriting Cryo/Acid and keeps overlapping stuns intact.
// Hellhounds are protected: spawning dogs are skipped untouched; active dogs
// never clamp below 0.55 moveplaybackrate and never have ignoreall flipped.
// ---------------------------------------------------------------------------

bz_save_zombie_base_move_rate( zombie )
{
	if ( !IsDefined( zombie ) )
	{
		return 1.0;
	}
	if ( !IsDefined( zombie.bz_base_moveplaybackrate ) )
	{
		base_rate = 1.0;
		if ( IsDefined( zombie.moveplaybackrate ) && zombie.moveplaybackrate > 0.0 )
		{
			base_rate = zombie.moveplaybackrate;
		}
		zombie.bz_base_moveplaybackrate = base_rate;
	}
	return zombie.bz_base_moveplaybackrate;
}

bz_recompute_zombie_move_rate( zombie )
{
	if ( !IsDefined( zombie ) )
	{
		return 1.0;
	}

	if ( bz_is_spawning_dog( zombie ) )
	{
		if ( IsDefined( zombie.moveplaybackrate ) && zombie.moveplaybackrate > 0.0 )
		{
			return zombie.moveplaybackrate;
		}
		return 1.0;
	}

	is_dog = bz_is_dog_entity( zombie );
	base_rate = bz_save_zombie_base_move_rate( zombie );
	now = GetTime();

	frozen = IsDefined( zombie.bz_is_frozen ) && zombie.bz_is_frozen &&
		IsDefined( zombie.bz_cryo_frozen_until ) && now < Int( zombie.bz_cryo_frozen_until );
	if ( !frozen && IsDefined( zombie.bz_is_frozen ) && zombie.bz_is_frozen )
	{
		zombie.bz_is_frozen = false;
	}

	tesla_stunned = IsDefined( zombie.bz_tesla_stun_until ) && now < Int( zombie.bz_tesla_stun_until );
	if ( !tesla_stunned && IsDefined( zombie.bz_tesla_stunned ) && zombie.bz_tesla_stunned )
	{
		zombie.bz_tesla_stunned = false;
	}

	war_club_staggered = IsDefined( zombie.bz_war_club_stagger_until ) && now < Int( zombie.bz_war_club_stagger_until );
	if ( !war_club_staggered && IsDefined( zombie.bz_war_club_staggered ) && zombie.bz_war_club_staggered )
	{
		zombie.bz_war_club_staggered = false;
	}

	second_chance_stunned = IsDefined( zombie.bz_second_chance_stun_until ) && now < Int( zombie.bz_second_chance_stun_until );

	is_stunned = tesla_stunned || war_club_staggered || second_chance_stunned;
	zombie.bz_stunned = is_stunned;

	if ( is_dog )
	{
		dog_floor = 0.55;
		target_rate = base_rate;
		if ( frozen || is_stunned )
		{
			target_rate = dog_floor;
		}
		else if ( IsDefined( zombie.bz_crossbow_pin_until ) && now < Int( zombie.bz_crossbow_pin_until ) )
		{
			target_rate = dog_floor;
		}
		else if ( IsDefined( zombie.bz_acid_slow_until ) && now < Int( zombie.bz_acid_slow_until ) )
		{
			target_rate = base_rate * bz_acid_slow_scale_safe();
		}
		else if ( IsDefined( zombie.bz_flame_dot_active ) && zombie.bz_flame_dot_active )
		{
			target_rate = base_rate * 0.8;
		}

		if ( target_rate < dog_floor )
		{
			target_rate = dog_floor;
		}
		zombie.moveplaybackrate = target_rate;
		return target_rate;
	}

	// A Zombie Variant (the Pack Leader, Base Zombies ADR-0013) is never frozen solid: the Cryo Cannon
	// slows it instead (below), and it keeps hunting. The Cryo state stays, so chains and Shatter still work.
	variant_cryo = frozen && IsDefined( zombie.bz_variant_id );
	if ( variant_cryo )
	{
		frozen = false;
	}

	if ( frozen || is_stunned )
	{
		if ( !IsDefined( zombie.bz_cc_forced_ignoreall ) || !zombie.bz_cc_forced_ignoreall )
		{
			zombie.bz_cc_prev_ignoreall = ( IsDefined( zombie.ignoreall ) && zombie.ignoreall );
			zombie.bz_cc_forced_ignoreall = true;
		}
		else if ( !IsDefined( zombie.ignoreall ) || !zombie.ignoreall )
		{
			// S11/F6: Stock zombie_setup_attack_properties() cleared ignoreall while stunned;
			// update the saved prior state so expiry restores false instead of stale true.
			zombie.bz_cc_prev_ignoreall = false;
		}
		zombie.moveplaybackrate = 0.01;
		zombie.ignoreall = true;
		return 0.01;
	}

	// O1/F2: Only clear ignoreall if BZ itself forced it during freeze/stun, preserving
	// stock zombie_spawn_init pre-entry ignoreall=true for zombies outside barriers.
	if ( IsDefined( zombie.bz_cc_forced_ignoreall ) && zombie.bz_cc_forced_ignoreall )
	{
		if ( !IsDefined( zombie.bz_cc_prev_ignoreall ) || !zombie.bz_cc_prev_ignoreall )
		{
			zombie.ignoreall = false;
		}
		zombie.bz_cc_forced_ignoreall = false;
	}

	pin_slowed = IsDefined( zombie.bz_crossbow_pin_until ) && now < Int( zombie.bz_crossbow_pin_until );
	if ( pin_slowed )
	{
		pin_rate = base_rate * 0.30;
		zombie.moveplaybackrate = pin_rate;
		return pin_rate;
	}

	if ( variant_cryo )
	{
		cryo_rate = base_rate * 0.5;
		zombie.moveplaybackrate = cryo_rate;
		return cryo_rate;
	}

	acid_slowed = IsDefined( zombie.bz_acid_slow_until ) && now < Int( zombie.bz_acid_slow_until );
	if ( acid_slowed )
	{
		slow_rate = base_rate * bz_acid_slow_scale_safe();
		zombie.moveplaybackrate = slow_rate;
		return slow_rate;
	}

	flame_burning = IsDefined( zombie.bz_flame_dot_active ) && zombie.bz_flame_dot_active;
	if ( flame_burning )
	{
		burn_rate = base_rate * 0.8;
		zombie.moveplaybackrate = burn_rate;
		return burn_rate;
	}

	zombie.moveplaybackrate = base_rate;
	return base_rate;
}

// ---------------------------------------------------------------------------
// Top-Right HUD Lane Offset (Prevents Overlap When Gauntlet HUD Is Active)
// ---------------------------------------------------------------------------

bz_get_hud_lane_y( base_y )
{
	y = base_y;
	if ( GetDvarInt( "gauntlet_enabled" ) == 1 )
	{
		y = y + 18;
	}
	return y;
}

// Local function pointers used by the gated live selftests.
bz_hooks_get_selftest_api()
{
	api = SpawnStruct();
	api.bz_actor_damage_dispatch = ::bz_actor_damage_dispatch;
	api.bz_bool_int = ::bz_bool_int;
	api.bz_box_cost_modify = ::bz_box_cost_modify;
	api.bz_elements_enabled = ::bz_elements_enabled;
	api.bz_get_class_safe = ::bz_get_class_safe;
	api.bz_get_element_primary_weapons = ::bz_get_element_primary_weapons;
	api.bz_get_max_primary_weapons = ::bz_get_max_primary_weapons;
	api.bz_get_revive_time = ::bz_get_revive_time;
	api.bz_get_weapon_safe = ::bz_get_weapon_safe;
	api.bz_global_damage_ads_wrapper = ::bz_global_damage_ads_wrapper;
	api.bz_global_damage_wrapper = ::bz_global_damage_wrapper;
	api.bz_has_apex_safe = ::bz_has_apex_safe;
	api.bz_has_perk_safe = ::bz_has_perk_safe;
	api.bz_is_dog_entity = ::bz_is_dog_entity;
	api.bz_is_double_pap_safe = ::bz_is_double_pap_safe;
	api.bz_is_spawning_dog = ::bz_is_spawning_dog;
	api.bz_on_end_game = ::bz_on_end_game;
	api.bz_on_item_purchased = ::bz_on_item_purchased;
	api.bz_on_menu_response = ::bz_on_menu_response;
	api.bz_on_player_downed = ::bz_on_player_downed;
	api.bz_on_round_start = ::bz_on_round_start;
	api.bz_on_weapon_fired = ::bz_on_weapon_fired;
	api.bz_player_damage_override = ::bz_player_damage_override;
	api.bz_points_modify = ::bz_points_modify;
	api.bz_recompute_zombie_move_rate = ::bz_recompute_zombie_move_rate;
	api.bz_save_zombie_base_move_rate = ::bz_save_zombie_base_move_rate;
	return api;
}

// Run as a thread on the player. Text printed while a Stage starts is gone before the player can see the screen.
bz_tell_after_spawn_in( text )
{
	self endon( "disconnect" );
	level endon( "end_game" );
	wait( 8 );
	self IPrintLn( text );
}

// Run as a thread on the player. The stock spawn draws the issued pistol after the restore when the player
// keeps it, so the carried gun is asked for again while the Stage fades in. Only the pistol is put away, and
// only until it is: a gun picked up or Pack-a-Punched in the meantime stays in hand.
bz_draw_after_spawn_in( carried, weapon )
{
	self endon( "disconnect" );
	level endon( "end_game" );
	asked = false;
	for ( i = 0; i < 6; i++ )
	{
		wait( 0.5 );
		if ( !IsAlive( self ) || IsDefined( self.revivetrigger ) || !self HasWeapon( weapon ) )
		{
			return;
		}
		current = self GetCurrentWeapon();
		if ( ( current == "zombie_colt" || current == "colt" || current == "m9" ) && !IsDefined( carried[current] ) )
		{
			asked = true;
			self SwitchToWeapon( weapon );
		}
		else if ( asked && current != "none" )
		{
			return;
		}
	}
}

// ---------------------------------------------------------------------------
// Sprint-to-crouch Slide (#169)
//
// Every player in Enhanced Mode and Zombie Gauntlet: crouching from a grounded sprint starts one
// slide. The engine keeps doing the moving (and so the collision): the first slide tick writes the
// sprint's velocity back once, then a crouched move-speed multiplier decays to 1.0 over the slide.
// One jump press mid-slide jumps out of it with the slide's speed (#391).
// Off in Classic Mode (bz_enabled 0) and when bz_slide_enabled is "0".
// ---------------------------------------------------------------------------

bz_slide_enabled()
{
	if ( !bz_enabled() )
	{
		return false;
	}
	return GetDvar( "bz_slide_enabled" ) != "0";
}

// A spectator can still be alive after the revive trigger is removed.
bz_movement_player_unavailable( player )
{
	return !IsAlive( player ) || !IsDefined( player.origin ) ||
		( IsDefined( player.sessionstate ) && player.sessionstate != "playing" ) ||
		( IsDefined( player.is_zombie ) && player.is_zombie ) ||
		IsDefined( player.revivetrigger ) ||
		( IsDefined( player.is_in_laststand ) && player.is_in_laststand ) ||
		( IsDefined( player.in_last_stand ) && player.in_last_stand ) ||
		( IsDefined( player.bz_is_downed ) && player.bz_is_downed );
}

// A forced stance change or a held Use during a menu or revive is not a movement gesture.
bz_movement_input_locked( player )
{
	return IsDefined( level.coop_held ) || ( IsDefined( player.coop_menu ) && player.coop_menu ) ||
		( IsDefined( level.intermission ) && level.intermission ) ||
		( IsDefined( level.gauntlet_stage_cleared ) && level.gauntlet_stage_cleared ) ||
		( IsDefined( level.gauntlet_stage_clearing ) && level.gauntlet_stage_clearing ) ||
		IsDefined( player.reviveProgressBar ) || IsDefined( player.gauntlet_boon_open ) ||
		( IsDefined( player.bz_station_open ) && player.bz_station_open );
}

bz_slide_reset_fields( player )
{
	player.bz_slide_active = false;
	player.bz_slide_mult = undefined;
	player.bz_slide_prev_stance = "stand";
	player.bz_slide_prev_hspeed = 0.0;
	player.bz_slide_prev_vx = 0.0;
	player.bz_slide_prev_vy = 0.0;
	bz_slide_keep_velocity( player, 0.0, 0.0, 0.0 );
	if ( !IsDefined( player.bz_slide_ready_ms ) )
	{
		player.bz_slide_ready_ms = 0;
	}
	if ( !IsDefined( player.bz_slide_count ) )
	{
		player.bz_slide_count = 0;
	}
}

// Keep the last few distinct standing positions. Never guess a spawn or send
// a player through a door, across a teleporter, or back into another player.
bz_recovery_clear( p, dest )
{
	d = Distance( p.origin, dest );
	if ( d < 56 || d > 220 || Abs( p.origin[2] - dest[2] ) > 48 )
	{
		return false;
	}
	chest = dest + ( 0, 0, 32 );
	if ( !BulletTracePassed( p.origin + ( 0, 0, 32 ), chest, false, p ) )
	{
		return false;
	}
	floor = BulletTrace( dest + ( 0, 0, 8 ), dest - ( 0, 0, 8 ), false, p );
	if ( floor["fraction"] >= 1 || floor["normal"][2] < 0.7 )
	{
		return false;
	}
	for ( x = -14; x <= 14; x += 14 )
	{
		for ( y = -14; y <= 14; y += 14 )
		{
			if ( !BulletTracePassed( dest + ( x, y, 8 ), dest + ( x, y, 70 ), true, p ) )
			{
				return false;
			}
		}
	}
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		if ( players[i] != p && IsDefined( players[i].origin ) && Distance( players[i].origin, dest ) < 44 )
		{
			return false;
		}
	}
	return true;
}

bz_recovery_loop()
{
	self endon( "disconnect" );
	level endon( "end_game" );
	path = [];
	anchor = undefined;
	started = 0;
	ready = 0;
	for ( ;; )
	{
		wait 0.15;
		if ( !bz_enabled() || bz_movement_player_unavailable( self ) || IsDefined( self.teleport_origin ) )
		{
			path = [];
			anchor = undefined;
			continue;
		}
		pos = self.origin;
		if ( path.size && Distance( path[0], pos ) > 320 )
		{
			path = [];
		}
		if ( bz_movement_input_locked( self ) || IsDefined( self.bz_drink ) )
		{
			anchor = undefined;
			continue;
		}
		if ( self IsOnGround() && self GetStance() == "stand" && ( !path.size || Distance( pos, path[0] ) >= 32 ) )
		{
			last = path.size;
			if ( last > 7 )
			{
				last = 7;
			}
			for ( i = last; i > 0; i-- )
			{
				path[i] = path[i - 1];
			}
			path[0] = pos;
		}
		now = GetTime();
		angles = self GetPlayerAngles();
		if ( now < ready || angles[0] > -65 || !self UseButtonPressed() )
		{
			anchor = undefined;
			continue;
		}
		if ( !IsDefined( anchor ) || Distance( anchor, pos ) > 12 )
		{
			anchor = pos;
			started = now;
			self IPrintLn( "Unstuck: keep looking up and hold Use for 3 seconds" );
			continue;
		}
		if ( now - started < 3000 )
		{
			continue;
		}
		anchor = undefined;
		recovered = false;
		for ( i = 0; i < path.size; i++ )
		{
			if ( bz_recovery_clear( self, path[i] ) )
			{
				self SetOrigin( path[i] + ( 0, 0, 1 ) );
				self SetVelocity( ( 0, 0, 0 ) );
				self IPrintLn( "Unstuck - ready again in 60 seconds" );
				bz_log_emit( "UNSTUCK", "player=" + bz_get_player_label( self ) + ";distance=" + Int( Distance( pos, path[i] ) ) );
				path = [];
				recovered = true;
				ready = now + 60000;
				break;
			}
		}
		if ( !recovered )
		{
			self IPrintLn( "No clear return spot nearby" );
			ready = now + 5000;
		}
	}
}

bz_slide_loop()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.05 );
		bz_slide_tick( self );
	}
}

// One 0.05 s step of the slide for "player". Returns "start", "slide", an end reason, or undefined.
bz_slide_tick( player )
{
	if ( !IsDefined( player ) )
	{
		return undefined;
	}
	if ( !IsDefined( player.bz_slide_active ) )
	{
		bz_slide_reset_fields( player );
	}

	reason = undefined;
	if ( !bz_slide_enabled() )
	{
		reason = "gate";
	}
	else if ( bz_movement_player_unavailable( player ) )
	{
		reason = "downed";
	}
	else if ( IsDefined( player.teleport_origin ) || bz_movement_input_locked( player ) )
	{
		reason = "locked";
	}
	if ( IsDefined( reason ) )
	{
		player.bz_slide_prev_stance = "none";
		player.bz_slide_prev_hspeed = 0.0;
		if ( player.bz_slide_active )
		{
			bz_slide_end( player, reason );
			return reason;
		}
		return undefined;
	}

	stance = player GetStance();
	on_ground = player IsOnGround();
	vel = player GetVelocity();
	vx = 0.0;
	vy = 0.0;
	vz = 0.0;
	if ( IsDefined( vel ) )
	{
		vx = vel[0];
		vy = vel[1];
		vz = vel[2];
	}
	hspeed = maps\_bz_rules::bz_calc_sqrt( vx * vx + vy * vy );
	now = GetTime();
	result = undefined;

	if ( player.bz_slide_active )
	{
		elapsed = now - player.bz_slide_start_ms;
		reason = maps\_bz_rules::bz_slide_end_reason( on_ground, stance, elapsed, hspeed );
		if ( IsDefined( reason ) && reason == "jump" )
		{
			bz_slide_jump( player, elapsed );
			result = reason;
		}
		else if ( IsDefined( reason ) )
		{
			bz_slide_end( player, reason );
			result = reason;
		}
		else
		{
			player.bz_slide_mult = maps\_bz_rules::bz_calc_slide_mult( elapsed );
			bz_recompute_player_speed( player );
			bz_slide_keep_velocity( player, vx, vy, hspeed );
			result = "slide";
		}
	}
	else if ( on_ground && stance == "crouch" && player.bz_slide_prev_stance == "stand" && now >= player.bz_slide_ready_ms )
	{
		base_scale = 1.0;
		if ( IsDefined( player.bz_move_speed_scale ) )
		{
			base_scale = player.bz_move_speed_scale;
		}
		if ( maps\_bz_rules::bz_slide_is_sprint_speed( player.bz_slide_prev_hspeed, base_scale ) )
		{
			bz_slide_start( player, vz, now );
			result = "start";
		}
	}

	player.bz_slide_prev_stance = stance;
	player.bz_slide_prev_hspeed = hspeed;
	// Landing crouched must not turn the previous air speed into a sprint kick.
	if ( !on_ground )
	{
		player.bz_slide_prev_hspeed = 0.0;
	}
	player.bz_slide_prev_vx = vx;
	player.bz_slide_prev_vy = vy;
	return result;
}

bz_slide_start( player, vz, now )
{
	sprint_speed = player.bz_slide_prev_hspeed;
	player.bz_slide_active = true;
	player.bz_slide_start_ms = now;
	player.bz_slide_start_origin = player.origin;
	player.bz_slide_count = player.bz_slide_count + 1;
	player.bz_slide_mult = maps\_bz_rules::bz_calc_slide_mult( 0 );

	// Keep the sprint's direction and speed through the crouch (the engine has already started
	// slowing the player to crouch speed by the time this tick sees the stance).
	if ( sprint_speed > 0 )
	{
		k = maps\_bz_rules::bz_get_slide_kick_mult();
		bz_slide_keep_velocity( player, player.bz_slide_prev_vx * k, player.bz_slide_prev_vy * k, sprint_speed * k );
		player SetVelocity( ( player.bz_slide_vx, player.bz_slide_vy, vz ) );
	}
	else
	{
		bz_slide_keep_velocity( player, 0.0, 0.0, 0.0 );
	}
	bz_recompute_player_speed( player );

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "speed", Int( sprint_speed ) );
	fields[2] = bz_log_kv( "mult", player.bz_slide_mult );
	fields[3] = bz_log_kv( "count", player.bz_slide_count );
	fields[4] = bz_log_kv( "map", bz_get_map_name() );
	bz_log_emit( "SLIDE_START", bz_log_join( fields ) );
}

// The slide's own flat velocity, as of its latest tick: what a jump out of the slide keeps.
bz_slide_keep_velocity( player, vx, vy, hspeed )
{
	player.bz_slide_vx = vx;
	player.bz_slide_vy = vy;
	player.bz_slide_hspeed = hspeed;
}

// One jump press mid-slide (#391): WaW has already stood the player up instead of jumping, so launch
// the stock jump here with the slide's flat velocity (the stand-up tick's own velocity is not the
// slide's). The engine leaves the ground on the next move; Lightweight II's loop boosts it like any jump.
bz_slide_jump( player, elapsed )
{
	vz = maps\_bz_rules::bz_calc_slide_jump_vz( GetDvarInt( "g_gravity" ) );
	player SetVelocity( ( player.bz_slide_vx, player.bz_slide_vy, vz ) );
	bz_slide_end( player, "jump" );

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "vz", Int( vz ) );
	fields[2] = bz_log_kv( "speed", Int( player.bz_slide_hspeed ) );
	fields[3] = bz_log_kv( "ms", elapsed );
	fields[4] = bz_log_kv( "map", bz_get_map_name() );
	bz_log_emit( "SLIDE_JUMP", bz_log_join( fields ) );
}

bz_slide_end( player, reason )
{
	elapsed = 0;
	if ( IsDefined( player.bz_slide_start_ms ) )
	{
		elapsed = GetTime() - player.bz_slide_start_ms;
	}
	dist = 0;
	if ( IsDefined( player.bz_slide_start_origin ) && IsDefined( player.origin ) )
	{
		dx = player.origin[0] - player.bz_slide_start_origin[0];
		dy = player.origin[1] - player.bz_slide_start_origin[1];
		dist = Int( maps\_bz_rules::bz_calc_sqrt( dx * dx + dy * dy ) );
	}

	player.bz_slide_active = false;
	player.bz_slide_mult = undefined;
	player.bz_slide_ready_ms = GetTime() + maps\_bz_rules::bz_get_slide_cooldown_ms();
	bz_recompute_player_speed( player );

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "reason", reason );
	fields[2] = bz_log_kv( "ms", elapsed );
	fields[3] = bz_log_kv( "dist", dist );
	fields[4] = bz_log_kv( "map", bz_get_map_name() );
	bz_log_emit( "SLIDE_END", bz_log_join( fields ) );
}
