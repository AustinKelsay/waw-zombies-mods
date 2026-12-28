// Base Zombies Perks Expansion Runtime (Call of Duty: WaW 1.7).
// Implements P1-T4 (#15), part of Parent Spec #11:
//   - New Standard Perks (lost on down): Stamin-Up, Mule Kick, Armor Piercing (AP), Lightweight, Brawler
//   - All 9 Perk Tier 2 upgrades (2x price, lost on down): Juggernog II, Speed Cola II,
//     Double Tap II, Quick Revive II, Stamin-Up II, Mule Kick II (4th slot), AP II
//   - All 6 Apex Perks (10k each, lost on down): Double Ammo, Lightweight Heavy,
//     Second Chance, Blast Shield, Lucky, Grenadier (grenade runtime in _bz_pap.gsc)
//   - Stock perk machine sync -> _bz_state & Specialty Perk Station UI
//   - Down reset (Mule Kick 3rd/4th weapon stripping, modifier clear, Class/PaP preservation)
//   - Compact ASCII right-lane HUD (zero leaks on disconnect / end_game)
//
// Strictly WaW 1.7 GSC compliant:
//   - Indexed for-loops only (zero foreach).
//   - Never attach endon() inside functions called synchronously from engine or parent
//     lifecycle threads; all waits/endons live inside dedicated child threads.
//   - ASCII-only HUD strings and structured BZ_EVENT telemetry via maps\_bz_log.

// ---------------------------------------------------------------------------
// Idempotent Hook Registration (Gate: "perks")
// ---------------------------------------------------------------------------

bz_perks_register()
{
	if ( IsDefined( level.bz_perks_registered ) && level.bz_perks_registered )
	{
		return;
	}
	level.bz_perks_registered = true;

	bz_register_hook( "pre_init", ::bz_perks_pre_init, "perks" );
	bz_register_hook( "init", ::bz_perks_init, "perks" );
	bz_register_hook( "player_connect", ::bz_perks_on_player_connect, "perks" );
	bz_register_hook( "player_spawned", ::bz_perks_on_player_spawned, "perks" );
	bz_register_hook( "player_downed", ::bz_perks_on_player_downed, "perks" );
	bz_register_hook( "player_revived", ::bz_perks_on_player_revived, "perks" );
	bz_register_hook( "round_start", ::bz_perks_on_round_start, "perks" );
	bz_register_hook( "end_game", ::bz_perks_on_end_game, "perks" );
	bz_register_hook( "max_primary_weapons", ::bz_perks_on_max_primary_weapons, "perks" );
	bz_register_hook( "player_damage", ::bz_perks_on_player_damage, "perks" );
	bz_register_hook( "actor_damage", ::bz_perks_on_actor_damage, "perks" );
	bz_register_hook( "item_purchased", ::bz_perks_on_item_purchased, "perks" );
	bz_register_hook( "speed_scale", ::bz_perks_on_speed_scale, "perks" );
	bz_register_hook( "max_health", ::bz_perks_on_max_health, "perks" );
	bz_register_hook( "wall_buy", ::bz_perks_on_wall_buy, "perks" );
	bz_register_hook( "powerup_drop_plan", ::bz_perks_on_powerup_drop_plan, "perks" );
	bz_register_hook( "powerup_dropped", ::bz_perks_on_powerup_dropped, "perks" );
}

// ---------------------------------------------------------------------------
// Pure Classification & Math Helpers
// ---------------------------------------------------------------------------

bz_perks_is_bullet_mod( mod )
{
	m = bz_normalize_id( mod );
	if ( m == "mod_pistol_bullet" || m == "mod_rifle_bullet" || m == "mod_head_shot" )
	{
		return true;
	}
	return false;
}

bz_perks_map_mod_to_self_damage_type( mod )
{
	m = bz_normalize_id( mod );
	if ( m == "mod_grenade_splash" || m == "mod_projectile_splash" || m == "mod_projectile" )
	{
		return "splash";
	}
	if ( m == "mod_explosive" || m == "mod_grenade" )
	{
		return "explosive";
	}
	if ( m == "mod_burned" )
	{
		return "fire";
	}
	if ( m == "mod_falling" )
	{
		return "fall";
	}
	return "";
}

bz_perks_array_contains( arr, target )
{
	if ( !IsDefined( arr ) || !IsDefined( target ) )
	{
		return false;
	}
	for ( i = 0; i < arr.size; i++ )
	{
		if ( arr[i] == target )
		{
			return true;
		}
	}
	return false;
}

bz_perks_join_csv( arr )
{
	if ( !IsDefined( arr ) || arr.size == 0 )
	{
		return "none";
	}
	out = "" + arr[0];
	for ( i = 1; i < arr.size; i++ )
	{
		out = out + "," + arr[i];
	}
	return out;
}

// Canonical WaW 1.7 weapon movement speed scales (supports base & _upgraded/_zm variants).
bz_perks_get_weapon_move_scale( weapon_name )
{
	w = maps\_bz_rules::bz_strip_pap_suffix( weapon_name );
	if ( w == "" || w == "none" )
	{
		return 1.0;
	}

	// UGX 1.0.4 moveSpeedScale values. The upgraded M60 loses the base gun's penalty.
	if ( IsDefined( level.script ) && tolower( level.script ) == "kinodertoten" )
	{
		if ( w == "thunderg" || w == "thunderg_upgraded" )
		{
			return 0.75;
		}
		if ( IsSubStr( ",ak47,ak47_upgraded,m249saw,m249saw_upgraded,m4a1,m4a1_upgraded,m60,pp19,pp19_upgraded,rpd,rpd_upgraded,", "," + w + "," ) )
		{
			return 0.9;
		}
	}

	// Launchers & flamethrower (heaviest)
	if ( IsSubStr( w, "panzerschrek" ) || IsSubStr( w, "panzershreck" ) ||
		IsSubStr( w, "bazooka" ) || IsSubStr( w, "flamethrower" ) ||
		w == "bz_acid_sprayer" )
	{
		return 0.75;
	}

	// Heavy LMGs & anti-tank rifle
	if ( IsSubStr( w, "mg42" ) || IsSubStr( w, "30cal" ) || IsSubStr( w, "browning" ) ||
		IsSubStr( w, "ptrs41" ) || IsSubStr( w, "dp28" ) || IsSubStr( w, "type99" ) )
	{
		return 0.78;
	}

	// Medium LMGs & heavy wonder weapons
	if ( IsSubStr( w, "fg42" ) || IsSubStr( w, "tesla_gun" ) || w == "bz_cryo_cannon" ||
		w == "bar" || IsSubStr( w, "zombie_bar" ) || IsSubStr( w, "bar_bipod" ) )
	{
		return 0.82;
	}

	// Scoped sniper rifles
	if ( IsSubStr( w, "scoped" ) || IsSubStr( w, "springfield" ) )
	{
		return 0.85;
	}

	// Rifles & shotguns
	if ( IsSubStr( w, "stg44" ) || IsSubStr( w, "m1garand" ) || IsSubStr( w, "gewehr43" ) ||
		IsSubStr( w, "svt40" ) || IsSubStr( w, "kar98k" ) || IsSubStr( w, "doublebarrel" ) ||
		IsSubStr( w, "shotgun" ) || IsSubStr( w, "m1897" ) || IsSubStr( w, "m1carbine" ) ||
		IsSubStr( w, "m1a1" ) || IsSubStr( w, "mosin" ) || w == "bz_multi_crossbow" )
	{
		return 0.9;
	}

	// Pistols, SMGs, Ray Gun
	return 1.0;
}

bz_perks_grant_invuln( player, duration_sec )
{
	if ( !IsDefined( player ) || !IsDefined( duration_sec ) || duration_sec <= 0.0 )
	{
		return 0;
	}

	until = GetTime() + Int( duration_sec * 1000 );
	if ( !IsDefined( player.bz_invuln_until ) || until > player.bz_invuln_until )
	{
		player.bz_invuln_until = until;
	}
	return player.bz_invuln_until;
}

bz_perks_is_invulnerable( player )
{
	if ( !IsDefined( player ) || !IsDefined( player.bz_invuln_until ) )
	{
		return false;
	}
	return GetTime() < player.bz_invuln_until;
}

// ---------------------------------------------------------------------------
// Lifecycle Seams
// ---------------------------------------------------------------------------

bz_perks_init()
{
	if ( !bz_perks_enabled() )
	{
		return;
	}

	if ( IsDefined( level.bz_perks_initialized ) && level.bz_perks_initialized )
	{
		return;
	}
	level.bz_perks_initialized = true;
	level.bz_status_refresh_fn = ::bz_perks_update_hud;
	level.bz_perks_hud_elems = [];
	// #384: stock _zombiemode_perks and _gauntlet_perks lay out the shared perk row through this pointer.
	level.bz_perk_row_layout_fn = ::bz_perks_layout_perk_row;
}

bz_perks_on_player_connect( player )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return;
	}

	bz_state_ensure_init( player );
	if ( !IsDefined( player.bz_primary_weapon_order ) )
	{
		player.bz_primary_weapon_order = [];
	}
	if ( !IsDefined( player.bz_weapon_max_reserve ) )
	{
		player.bz_weapon_max_reserve = [];
	}
	if ( !IsDefined( player.bz_extra_solo_revives ) )
	{
		player.bz_extra_solo_revives = 0;
	}
	player.bz_max_primary_weapons = bz_state_get_max_primary_weapons( player );

	bz_perks_sync_stock_perks( player );
	bz_perks_sync_weapon_order( player );
	bz_perks_update_hud( player );

	// If a 2nd player joins a session where solo perk dvars were applied on the host,
	// reset those shared host dvars back to stock defaults immediately.
	if ( !bz_perks_is_solo() )
	{
		all_players = GetPlayers();
		if ( IsDefined( all_players ) )
		{
			for ( pi = 0; pi < all_players.size; pi++ )
			{
				p_other = all_players[pi];
				if ( IsDefined( p_other ) && IsDefined( p_other.bz_applied_solo_dvars ) && p_other.bz_applied_solo_dvars )
				{
					bz_perks_reset_shared_dvars( p_other );
				}
			}
		}
	}

	if ( !IsDefined( player.bz_perks_watchers_started ) || !player.bz_perks_watchers_started )
	{
		player.bz_perks_watchers_started = true;
		player thread bz_perks_player_monitor();
		player thread bz_perks_watch_weapon_change();
		player thread bz_perks_watch_coop_speed_cola2();
		player thread bz_perks_watch_disconnect();
		player thread bz_perks_watch_max_ammo();
		player thread bz_perks_watch_revived();
		player thread bz_lightweight_movement_loop();
	}
}

bz_perks_on_player_spawned( player )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return;
	}

	bz_state_ensure_init( player );
	bz_perks_sync_stock_perks( player );
	bz_perks_sync_weapon_order( player );
	bz_perks_update_lightweight_heavy( player );
	bz_perks_update_hud( player );
}

bz_perks_is_solo()
{
	players = GetPlayers();
	return !IsDefined( players ) || players.size <= 1;
}

bz_perks_reset_shared_dvars( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	player SetClientDvar( "player_sprintTime", "4" );
	player SetClientDvar( "player_sprintSpeedScale", "1.5" );
	player SetClientDvar( "player_adsStrafeSpeedScale", "1.0" );
	player SetClientDvar( "perk_weapReloadMultiplier", "0.5" );
	player SetClientDvar( "perk_weapSwitchMultiplier", "1.0" );
	player.bz_applied_solo_dvars = false;
	player.bz_reload_mult = 0.5;
	player.bz_swap_mult = 1.0;
}

bz_perks_sync_solo_dvars_for_player( player )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return;
	}
	if ( !bz_perks_is_solo() )
	{
		if ( IsDefined( player.bz_applied_solo_dvars ) && player.bz_applied_solo_dvars )
		{
			bz_perks_reset_shared_dvars( player );
		}
		return;
	}

	if ( bz_state_has_perk( player, "staminup" ) )
	{
		if ( bz_state_has_perk_t2( player, "staminup" ) )
		{
			player SetClientDvar( "player_sprintTime", "12" );
			player SetClientDvar( "player_sprintSpeedScale", "1.75" );
			player SetClientDvar( "player_adsStrafeSpeedScale", "1.25" );
		}
		else
		{
			player SetClientDvar( "player_sprintTime", "8" );
			player SetClientDvar( "player_sprintSpeedScale", "1.65" );
		}
		player.bz_applied_solo_dvars = true;
	}
	if ( bz_state_has_perk_t2( player, "speed_cola" ) )
	{
		player.bz_reload_mult = 0.35;
		player.bz_swap_mult = 0.5;
		player SetClientDvar( "perk_weapReloadMultiplier", "0.35" );
		player SetClientDvar( "perk_weapSwitchMultiplier", "0.5" );
		player.bz_applied_solo_dvars = true;
	}
}

bz_perks_on_player_disconnect( player )
{
	bz_perks_destroy_hud( player );
	if ( !bz_perks_enabled() )
	{
		return;
	}

	// If a teammate's disconnect returns the session to 1 solo player, re-apply
	// that player's owned solo perk dvars (Stamin-Up I/II, Speed Cola II).
	all_players = GetPlayers();
	if ( !IsDefined( all_players ) )
	{
		return;
	}
	remaining = [];
	for ( i = 0; i < all_players.size; i++ )
	{
		p = all_players[i];
		if ( IsDefined( p ) && p != player )
		{
			remaining[remaining.size] = p;
		}
	}
	if ( remaining.size == 1 )
	{
		survivor = remaining[0];
		if ( bz_state_has_perk( survivor, "staminup" ) )
		{
			if ( bz_state_has_perk_t2( survivor, "staminup" ) )
			{
				survivor SetClientDvar( "player_sprintTime", "12" );
				survivor SetClientDvar( "player_sprintSpeedScale", "1.75" );
				survivor SetClientDvar( "player_adsStrafeSpeedScale", "1.25" );
			}
			else
			{
				survivor SetClientDvar( "player_sprintTime", "8" );
				survivor SetClientDvar( "player_sprintSpeedScale", "1.65" );
			}
			survivor.bz_applied_solo_dvars = true;
		}
		else if ( bz_state_has_perk( survivor, "lightweight" ) )
		{
			survivor SetClientDvar( "player_sprintTime", "" + maps\_bz_rules::bz_get_lightweight_sprint_time() );
			survivor.bz_applied_solo_dvars = true;
		}
		if ( bz_state_has_perk_t2( survivor, "speed_cola" ) )
		{
			survivor.bz_reload_mult = 0.35;
			survivor.bz_swap_mult = 0.5;
			survivor SetClientDvar( "perk_weapReloadMultiplier", "0.35" );
			survivor SetClientDvar( "perk_weapSwitchMultiplier", "0.5" );
			survivor.bz_applied_solo_dvars = true;
		}
	}
}

bz_perks_player_is_downed( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	if ( IsDefined( player.revivetrigger ) )
	{
		return true;
	}
	if ( IsDefined( player.is_in_laststand ) && player.is_in_laststand )
	{
		return true;
	}
	if ( IsDefined( player.in_last_stand ) && player.in_last_stand )
	{
		return true;
	}
	return false;
}

bz_perks_on_player_downed( player )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return;
	}

	bz_state_ensure_init( player );
	prev_order = [];
	if ( IsDefined( player.bz_primary_weapon_order ) )
	{
		for ( pi = 0; pi < player.bz_primary_weapon_order.size; pi++ )
		{
			prev_order[pi] = player.bz_primary_weapon_order[pi];
		}
	}
	held = bz_perks_sync_weapon_order( player );
	summary = maps\_bz_state::bz_state_on_player_downed( player, held.size );
	player.bz_pending_reserve_clamp = bz_perks_array_contains( summary.cleared_apex, "double_ammo" );
	stripped = bz_perks_strip_excess_mule_weapons( player, 2 );
	if ( stripped.size == 0 && prev_order.size > 2 )
	{
		// Stock Last Stand snapshots & removes primaries BEFORE firing player_downed,
		// so preserve acquisition order to strip excess Mule Kick weapons on revive.
		player.bz_pending_mule_strip_order = prev_order;
	}
	else
	{
		player.bz_pending_mule_strip_order = undefined;
	}

	// Clear perk speed and base health modifiers (preserves Class modifiers such as Titan 2x)
	maps\_bz_hooks::bz_clear_speed_modifier( player, "bz_staminup" );
	maps\_bz_hooks::bz_clear_speed_modifier( player, "bz_lightweight_heavy" );
	maps\_bz_hooks::bz_clear_base_max_health( player, "bz_jugg_t2" );

	// Clear ALL perk-owned engine specialties (including station-bought stock perks
	// which do not have a stock vending machine perk_think thread).
	if ( player HasPerk( "specialty_armorvest" ) )
	{
		player UnsetPerk( "specialty_armorvest" );
	}
	if ( player HasPerk( "specialty_fastreload" ) )
	{
		player UnsetPerk( "specialty_fastreload" );
	}
	if ( player HasPerk( "specialty_rof" ) )
	{
		player UnsetPerk( "specialty_rof" );
	}
	if ( player HasPerk( "specialty_quickrevive" ) )
	{
		player UnsetPerk( "specialty_quickrevive" );
	}
	if ( player HasPerk( "specialty_longersprint" ) )
	{
		player UnsetPerk( "specialty_longersprint" );
	}
	if ( bz_perks_is_solo() || ( IsDefined( player.bz_applied_solo_dvars ) && player.bz_applied_solo_dvars ) )
	{
		bz_perks_reset_shared_dvars( player );
	}

	player.bz_fast_swap_active = false;
	player.bz_reload_mult = 0.5;
	player.bz_swap_mult = 1.0;
	player.bz_qr_t1_solo_granted = false;
	player.bz_qr_t2_solo_granted = false;
	player.bz_staminup_sprint_scale = 1.5;
	player.bz_ads_strafe_mult = 1.0;
	player.bz_ap_active = false;
	player.bz_ap_t2_active = false;
	player.bz_dt2_active = false;
	player.bz_extra_solo_revives = 0;
	player.bz_max_primary_weapons = 2;
	insured_caps = player.bz_weapon_max_reserve;
	player.bz_weapon_max_reserve = [];
	// Lose Double Ammo (2x) overflow on down, but clamp rather than erase surviving
	// Double PaP (+50%) overflow because Double PaP persists across downs.
	if ( summary.insured && bz_state_has_apex( player, "double_ammo" ) )
	{
		// Keep the existing reserve without granting a refill.
		player.bz_weapon_max_reserve = insured_caps;
	}
	else if ( IsDefined( player.bz_overflow_reserve ) )
	{
		ov_keys = GetArrayKeys( player.bz_overflow_reserve );
		new_ov = [];
		for ( oi = 0; oi < ov_keys.size; oi++ )
		{
			ok = ov_keys[oi];
			if ( maps\_bz_state::bz_state_is_weapon_double_pap( player, ok ) ||
				( IsDefined( player.gauntlet_boons ) && IsSubStr( player.gauntlet_boons, "A" ) ) )
			{
				cur_ov = Int( player.bz_overflow_reserve[ok] );
				dpap_cap = bz_perks_calc_weapon_max_reserve( player, ok ) - Int( WeaponMaxAmmo( ok ) );
				if ( dpap_cap > 0 && cur_ov > 0 )
				{
					if ( cur_ov > dpap_cap )
					{
						cur_ov = dpap_cap;
					}
					new_ov[ok] = cur_ov;
				}
			}
		}
		player.bz_overflow_reserve = new_ov;
	}
	else
	{
		player.bz_overflow_reserve = [];
	}
	player.bz_invuln_until = 0;
	if ( !summary.insured )
	{
		player.bz_lucky_bonus = 0;
	}
	bz_lightweight_reset_air_state( player );

	bz_perks_update_revive_state( player );
	bz_recompute_player_speed( player );
	bz_recompute_player_max_health( player );
	bz_perks_update_hud( player );
	maps\_bz_stations::bz_stations_sync_player_ui( player );

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "cleared_perks", summary.cleared_perks.size );
	fields[2] = bz_log_kv( "cleared_t2", summary.cleared_perks_t2.size );
	fields[3] = bz_log_kv( "cleared_apex", summary.cleared_apex.size );
	fields[4] = bz_log_kv( "stripped_weapons", bz_perks_join_csv( stripped ) );
	fields[5] = bz_log_kv( "max_weapons", summary.new_max_weapons );
	fields[6] = bz_log_kv( "insured", summary.insured );
	bz_log_emit( "PERK_DOWN_RESET", bz_log_join( fields ) );
}

bz_perks_on_player_revived( player, reviver )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return;
	}
	// Stock revive_success() fires "player_revived" BEFORE deleting revivetrigger
	// and BEFORE calling laststand_giveback_player_weapons(). Wait until the
	// post-giveback call (when revivetrigger is gone) so bz_pending_mule_strip_order
	// is never consumed prematurely while only the Last Stand pistol is held.
	if ( bz_perks_player_is_downed( player ) )
	{
		return;
	}

	bz_state_ensure_init( player );
	if ( bz_state_has_apex( player, "lightweight_heavy" ) )
	{
		bz_perks_update_lightweight_heavy( player );
	}
	max_weapons = bz_state_get_max_primary_weapons( player );
	player.bz_max_primary_weapons = max_weapons;

	if ( IsDefined( player.bz_pending_mule_strip_order ) && player.bz_pending_mule_strip_order.size > 0 )
	{
		player.bz_primary_weapon_order = player.bz_pending_mule_strip_order;
		player.bz_pending_mule_strip_order = undefined;
	}
	bz_perks_sync_weapon_order( player );
	stripped = bz_perks_strip_excess_mule_weapons( player, max_weapons );
	// Last Stand restores the pre-down native ammo counts after player_revived.
	// Only remove excess from lost Double Ammo. Smaller reserves stay untouched.
	if ( IsDefined( player.bz_pending_reserve_clamp ) && player.bz_pending_reserve_clamp )
	{
		player.bz_pending_reserve_clamp = false;
		for ( i = 0; i < player.bz_primary_weapon_order.size; i++ )
		{
			weapon = player.bz_primary_weapon_order[i];
			cap = bz_perks_calc_weapon_max_reserve( player, weapon );
			if ( cap > 0 && player GetWeaponAmmoStock( weapon ) > cap )
			{
				player SetWeaponAmmoStock( weapon, cap );
			}
		}
	}
	if ( stripped.size > 0 )
	{
		fields = [];
		fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
		fields[1] = bz_log_kv( "stripped_weapons", bz_perks_join_csv( stripped ) );
		fields[2] = bz_log_kv( "max_weapons", max_weapons );
		bz_log_emit( "PERK_MULE_REVIVE_STRIP", bz_log_join( fields ) );
		maps\_bz_stations::bz_stations_sync_player_ui( player );
	}
}

bz_perks_on_round_start( round_num )
{
	if ( !bz_perks_enabled() )
	{
		return;
	}

	r = 1;
	if ( IsDefined( round_num ) )
	{
		r = Int( round_num );
	}

	players = GetPlayers();
	if ( !IsDefined( players ) )
	{
		return;
	}

	for ( i = 0; i < players.size; i++ )
	{
		p = players[i];
		if ( !IsDefined( p ) )
		{
			continue;
		}
		had_sc = bz_state_has_apex( p, "second_chance" );
		was_ready = ( IsDefined( p.bz_second_chance_ready ) && p.bz_second_chance_ready );
		summary = maps\_bz_state::bz_state_on_round_start( p );
		if ( had_sc && summary.second_chance_recharged )
		{
			fields = [];
			fields[0] = bz_log_kv( "player", bz_get_player_label( p ) );
			fields[1] = bz_log_kv( "round", r );
			fields[2] = bz_log_kv( "was_ready", maps\_bz_hooks::bz_bool_int( was_ready ) );
			bz_log_emit( "PERK_SECOND_CHANCE_RECHARGE", bz_log_join( fields ) );
			bz_perks_update_hud( p );
		}
	}
}

bz_perks_on_end_game()
{
	players = GetPlayers();
	if ( IsDefined( players ) )
	{
		for ( i = 0; i < players.size; i++ )
		{
			if ( IsDefined( players[i] ) )
			{
				bz_perks_destroy_hud( players[i] );
			}
		}
	}

	if ( IsDefined( level.bz_perks_hud_elems ) )
	{
		for ( i = 0; i < level.bz_perks_hud_elems.size; i++ )
		{
			elem = level.bz_perks_hud_elems[i];
			if ( IsDefined( elem ) )
			{
				elem Destroy();
			}
		}
		level.bz_perks_hud_elems = [];
	}

	level.bz_perks_initialized = false;
}

bz_perks_on_max_primary_weapons( player, current_cap )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return current_cap;
	}

	cap = bz_state_get_max_primary_weapons( player );
	if ( cap > current_cap )
	{
		return cap;
	}
	return current_cap;
}

bz_perks_on_player_damage( player, ctx )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) || !IsDefined( ctx ) )
	{
		return;
	}

	// 1. Active post-revive (QR II) or Second Chance invulnerability window
	if ( bz_perks_is_invulnerable( player ) )
	{
		ctx.cancelled = true;
		return;
	}

	// 2. Blast Shield self-damage immunity (checked BEFORE Second Chance so self-damage never wastes it)
	if ( bz_state_has_apex( player, "blast_shield" ) )
	{
		norm_mod = bz_normalize_id( ctx.mod );
		dmg_type = bz_perks_map_mod_to_self_damage_type( norm_mod );
		is_self = ( norm_mod == "mod_falling" ) ||
			( IsDefined( ctx.attacker ) && ctx.attacker == player ) ||
			( IsDefined( ctx.inflictor ) && ctx.inflictor == player ) ||
			( norm_mod == "mod_burned" && ( !IsDefined( ctx.attacker ) || !IsPlayer( ctx.attacker ) ) );

		if ( is_self && dmg_type != "" && maps\_bz_rules::bz_is_self_damage_immune( true, "", dmg_type ) )
		{
			ctx.cancelled = true;
			bfields = [];
			bfields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
			bfields[1] = bz_log_kv( "mod", norm_mod );
			bfields[2] = bz_log_kv( "blocked", Int( ctx.damage ) );
			bz_log_emit( "PERK_BLAST_SHIELD", bz_log_join( bfields ) );
			return;
		}
	}

	// 3. Lightweight (Tier I and II): no fall damage, so a fall never burns Second Chance either.
	norm_mod = bz_normalize_id( ctx.mod );
	if ( norm_mod == "mod_falling" &&
		maps\_bz_rules::bz_is_fall_damage_immune( bz_state_has_perk( player, "lightweight" ) ) )
	{
		ctx.damage = 0;
		ctx.cancelled = true;
		return;
	}

	// 4. Second Chance lethal hit interception (1x per round)
	// Skip hits that stock player_damage_override ignores (repeat ignoreAttacker).
	if ( IsDefined( player.ignoreAttacker ) && IsDefined( ctx.attacker ) && player.ignoreAttacker == ctx.attacker )
	{
		return;
	}

	cur_hp = 0;
	if ( IsDefined( player.health ) )
	{
		cur_hp = Int( player.health );
	}
	inc_dmg = 0;
	if ( IsDefined( ctx.damage ) )
	{
		inc_dmg = Int( ctx.damage );
	}

	// Kino can amplify or ignore a hit inside the damage callback. Predict
	// lethality only. UGX still receives the original damage for its own math.
	kino = IsDefined( level.kino_hit_damage );
	if ( kino )
	{
		inc_dmg = [[ level.kino_hit_damage ]]( player, ctx, inc_dmg );
	}

	// Der Riese and UGX cap projectile damage at 75 above 75 HP.
	is_proj_mod = ( norm_mod == "mod_projectile" || norm_mod == "mod_projectile_splash" ||
		norm_mod == "mod_grenade" || norm_mod == "mod_grenade_splash" );
	if ( is_proj_mod && cur_hp > 75 && inc_dmg > 75 &&
		( kino || ( IsDefined( level.script ) && bz_normalize_id( level.script ) == "nazi_zombie_factory" ) ) )
	{
		inc_dmg = 75;
	}

	if ( cur_hp > 0 && inc_dmg >= cur_hp && maps\_bz_state::bz_state_try_consume_second_chance( player ) )
	{
		ctx.cancelled = true;

		// A script health write drops maxhealth to the written value, so read the composed max
		// (Titan 2x, Juggernog) instead of trusting whatever maxhealth holds right now.
		max_hp = bz_recompute_player_max_health( player );
		player.maxhealth = max_hp;
		player.health = max_hp;
		player.maxhealth = max_hp;

		invuln_sec = maps\_bz_rules::bz_get_second_chance_invuln_duration();
		stun_sec = maps\_bz_rules::bz_get_second_chance_stun_duration();
		bz_perks_grant_invuln( player, invuln_sec );
		stunned_count = bz_perks_second_chance_push_and_stun( player, 256, stun_sec );
		bz_perks_play_save_feedback( player, "second_chance" );

		sfields = [];
		sfields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
		sfields[1] = bz_log_kv( "radius", 256 );
		sfields[2] = bz_log_kv( "stunned", stunned_count );
		sfields[3] = bz_log_kv( "stun_sec", Int( stun_sec ) );
		sfields[4] = bz_log_kv( "invuln_sec", Int( invuln_sec ) );
		sfields[5] = bz_log_kv( "health", max_hp );
		bz_log_emit( "PERK_SECOND_CHANCE", bz_log_join( sfields ) );

		bz_perks_update_hud( player );
		return;
	}

	// 4. Quick Revive I / II Solo revive charge (intercepts Solo game-over hit with full HP & feedback)
	if ( cur_hp > 0 && inc_dmg >= cur_hp )
	{
		solo_players = GetPlayers();
		solo = IsDefined( solo_players ) && solo_players.size == 1;
		if ( solo && bz_perks_try_consume_solo_revive( player ) )
		{
			ctx.cancelled = true;
			bz_recompute_player_max_health( player );
			max_hp = 100;
			if ( IsDefined( player.maxhealth ) && Int( player.maxhealth ) > 0 )
			{
				max_hp = Int( player.maxhealth );
			}
			player.maxhealth = max_hp;
			player.health = max_hp;
			player.maxhealth = max_hp;
			bz_perks_apply_revive_completed( player, player );
			return;
		}
		// UGX also tests the engine perk on lethal damage. Prevent its
		// separate self-revive from awarding an additional save on Kino.
		if ( solo && kino && player HasPerk( "specialty_quickrevive" ) )
		{
			player UnsetPerk( "specialty_quickrevive" );
		}
	}
}

bz_perks_on_actor_damage( zombie, ctx )
{
	if ( !bz_perks_enabled() || !IsDefined( ctx ) )
	{
		return;
	}

	attacker = ctx.attacker;
	if ( !IsDefined( attacker ) || !IsPlayer( attacker ) )
	{
		return;
	}

	// Brawler (ADR-0011) multiplies every knife and Bowie hit. The War Club scales its own smash
	// (Special Weapons), so its forward hit is left to that hook and never counted twice.
	if ( IsDefined( ctx.mod ) && bz_normalize_id( ctx.mod ) == "mod_melee" )
	{
		if ( maps\_bz_state::bz_state_get_melee_slot( attacker ) != "war_club" )
		{
			melee_mult = maps\_bz_state::bz_state_get_melee_damage_mult( attacker );
			if ( melee_mult != 1.0 )
			{
				ctx.damage_mult = ctx.damage_mult * melee_mult;
			}
		}
		return;
	}

	if ( !bz_perks_is_bullet_mod( ctx.mod ) )
	{
		return;
	}

	has_ap = bz_state_has_perk( attacker, "ap" );
	has_ap_t2 = bz_state_has_perk_t2( attacker, "ap" );
	has_dt2 = bz_state_has_perk( attacker, "double_tap" ) &&
		bz_state_has_perk_t2( attacker, "double_tap" );

	bullet_mult = maps\_bz_rules::bz_calc_bullet_damage_mult(
		has_ap,
		has_ap_t2,
		has_dt2,
		false,
		"",
		false,
		false
	);

	limb_mult = maps\_bz_rules::bz_calc_limb_damage_mult( has_ap, has_ap_t2, ctx.hit_loc );
	total_mult = bullet_mult * limb_mult;
	if ( total_mult != 1.0 )
	{
		ctx.damage_mult = ctx.damage_mult * total_mult;
	}
}

// ---------------------------------------------------------------------------
// Lucky (#306): every powerup dropped by the owner's kill has a 33% chance to
// earn one bonus drop, paid out by a later kill of theirs that would have dropped nothing. That
// allows one extra drop above the stock round cap and leaves the
// odds of everyone else's kills untouched.
// ---------------------------------------------------------------------------

bz_perks_lucky_cap_bonus( player )
{
	if ( !IsDefined( player ) || !IsPlayer( player ) )
	{
		return 0;
	}
	if ( bz_state_has_apex( player, "lucky" ) )
	{
		return 1;
	}
	return 0;
}

bz_perks_on_powerup_drop_plan( plan )
{
	// Stock resets the count each round and after dog rounds. A drop still waiting for its spawn
	// slot can land after that, so a count that went down is a new round even if it is not 0.
	if ( !IsDefined( level.bz_lucky_bonus_drops ) || level.powerup_drop_count == 0 || level.powerup_drop_count < level.bz_lucky_last_count )
	{
		level.bz_lucky_bonus_drops = 0;
	}
	level.bz_lucky_last_count = level.powerup_drop_count;
	// Bonus drops never use up the stock drops other players can still earn this round.
	plan.cap = plan.base_cap + level.bz_lucky_bonus_drops;

	tier = bz_perks_lucky_cap_bonus( plan.killer );
	if ( tier == 0 )
	{
		return;
	}

	killer = plan.killer;
	lucky_cap = plan.base_cap + tier;
	if ( plan.cap < lucky_cap )
	{
		plan.cap = lucky_cap;
	}
	stock_drops = plan.rand_drop <= 2 || level.zombie_vars["zombie_drop_item"];
	has_bonus = IsDefined( killer.bz_lucky_bonus ) && killer.bz_lucky_bonus > 0;
	if ( stock_drops || !has_bonus || level.powerup_drop_count >= lucky_cap || level.bz_lucky_bonus_drops >= tier )
	{
		return;
	}

	// The drop can wait a few frames for a spawn slot, or fail outside the playable area, so
	// hold the bonus for a moment instead of spending it here.
	if ( IsDefined( killer.bz_lucky_spend_until ) && GetTime() < killer.bz_lucky_spend_until )
	{
		return;
	}
	killer.bz_lucky_spend_until = GetTime() + 500;
	plan.is_bonus = true;
	plan.rand_drop = 0;
}

bz_perks_on_powerup_dropped( plan )
{
	killer = plan.killer;
	tier = bz_perks_lucky_cap_bonus( killer );
	event = "";
	if ( plan.is_bonus )
	{
		level.bz_lucky_bonus_drops++;
		if ( IsDefined( killer ) )
		{
			killer.bz_lucky_spend_until = 0;
			if ( killer.bz_lucky_bonus > 0 )
			{
				killer.bz_lucky_bonus--;
			}
		}
		event = "LUCKY_BONUS_DROP";
	}
	else if ( tier > 0 )
	{
		if ( RandomInt( 100 ) >= maps\_bz_rules::bz_get_lucky_bonus_pct() )
		{
			return;
		}
		if ( !IsDefined( killer.bz_lucky_bonus ) )
		{
			killer.bz_lucky_bonus = 0;
		}
		killer.bz_lucky_bonus++;
		event = "LUCKY_BONUS_EARNED";
	}
	if ( event == "" )
	{
		return;
	}

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( killer ) );
	fields[1] = bz_log_kv( "tier", tier );
	fields[2] = bz_log_kv( "round_drops", level.powerup_drop_count );
	fields[3] = bz_log_kv( "cap", plan.cap );
	bz_log_emit( event, bz_log_join( fields ) );
}

bz_perks_on_speed_scale( player, ctx )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) || !IsDefined( ctx ) )
	{
		return;
	}

	if ( bz_state_has_perk( player, "staminup" ) &&
		bz_state_has_perk_t2( player, "staminup" ) )
	{
		if ( player PlayerADS() > 0.2 )
		{
			ctx.scale = ctx.scale * maps\_bz_rules::bz_get_staminup_t2_ads_strafe_mult();
		}
	}
}

bz_perks_on_max_health( player, ctx )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) || !IsDefined( ctx ) )
	{
		return;
	}

	if ( bz_state_has_perk( player, "juggernog" ) )
	{
		if ( bz_state_has_perk_t2( player, "juggernog" ) )
		{
			if ( ctx.base_hp < 220 )
			{
				ctx.base_hp = 220;
			}
		}
		else if ( ctx.base_hp < 160 )
		{
			ctx.base_hp = 160;
		}
	}
}

// ---------------------------------------------------------------------------
// Item Purchase Dispatch (Standard Perks, Perk Tier 2, Apex Perks)
// ---------------------------------------------------------------------------

bz_perks_on_item_purchased( ctx )
{
	if ( !bz_perks_enabled() || !IsDefined( ctx ) || !IsDefined( ctx.player ) )
	{
		return;
	}

	cat = bz_normalize_id( ctx.category );
	item_id = bz_normalize_id( ctx.item_id );
	player = ctx.player;

	if ( cat == "perk" )
	{
		bz_perks_apply_standard_perk( player, item_id );
	}
	else if ( cat == "perk_t2" )
	{
		bz_perks_apply_perk_t2( player, item_id );
	}
	else if ( cat == "apex" )
	{
		bz_perks_apply_apex_perk( player, item_id );
	}
	else if ( cat == "requisition" )
	{
		bz_perks_update_hud( player );
	}
}

bz_perks_apply_standard_perk( player, perk_id )
{
	if ( !IsDefined( player ) )
	{
		return;
	}

	id = bz_normalize_id( perk_id );
	// Only perks granted here draw a Tier 1 icon. Stock vending machines draw their own, and they
	// do it 0.1 s after SetPerk, so drawing from HasPerk alone would leave a duplicate.
	if ( !IsDefined( player.bz_station_perk_icons ) )
	{
		player.bz_station_perk_icons = [];
	}
	player.bz_station_perk_icons[id] = true;

	if ( id == "juggernog" )
	{
		if ( !player HasPerk( "specialty_armorvest" ) )
		{
			player SetPerk( "specialty_armorvest" );
		}
		bz_recompute_player_max_health( player );
	}
	else if ( id == "speed_cola" )
	{
		if ( !player HasPerk( "specialty_fastreload" ) )
		{
			player SetPerk( "specialty_fastreload" );
		}
	}
	else if ( id == "double_tap" )
	{
		if ( !player HasPerk( "specialty_rof" ) )
		{
			player SetPerk( "specialty_rof" );
		}
	}
	else if ( id == "quick_revive" )
	{
		if ( !player HasPerk( "specialty_quickrevive" ) )
		{
			player SetPerk( "specialty_quickrevive" );
		}
		bz_perks_update_revive_state( player );
		bz_perks_grant_first_solo_save( player );
	}
	else if ( id == "staminup" )
	{
		player SetPerk( "specialty_longersprint" );
		if ( bz_perks_is_solo() )
		{
			player SetClientDvar( "player_sprintTime", "8" );
			player SetClientDvar( "player_sprintSpeedScale", "1.65" );
			player.bz_applied_solo_dvars = true;
		}
		player.bz_staminup_sprint_scale = 1.65;
		maps\_bz_hooks::bz_set_speed_modifier( player, "bz_staminup", 1.15 );
		bz_recompute_player_speed( player );
	}
	else if ( id == "mule_kick" )
	{
		player.bz_max_primary_weapons = bz_state_get_max_primary_weapons( player );
		bz_perks_sync_weapon_order( player );
	}
	else if ( id == "ap" )
	{
		player.bz_ap_active = true;
	}
	else if ( id == "lightweight" )
	{
		// Longer sprint through the same engine perk Stamin-Up sets; no sprint speed or move speed bonus.
		player SetPerk( "specialty_longersprint" );
		if ( bz_perks_is_solo() && !bz_state_has_perk( player, "staminup" ) )
		{
			player SetClientDvar( "player_sprintTime", "" + maps\_bz_rules::bz_get_lightweight_sprint_time() );
			player.bz_applied_solo_dvars = true;
		}
	}

	bz_perks_update_hud( player );

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "tier", "1" );
	fields[2] = bz_log_kv( "perk", id );
	bz_log_emit( "PERK_APPLIED", bz_log_join( fields ) );
}

bz_perks_apply_perk_t2( player, perk_id )
{
	if ( !IsDefined( player ) )
	{
		return;
	}

	id = bz_normalize_id( perk_id );
	if ( id == "juggernog" )
	{
		if ( !player HasPerk( "specialty_armorvest" ) )
		{
			player SetPerk( "specialty_armorvest" );
		}
		maps\_bz_hooks::bz_set_base_max_health( player, "bz_jugg_t2", 220 );
		bz_recompute_player_max_health( player );
	}
	else if ( id == "speed_cola" )
	{
		if ( !player HasPerk( "specialty_fastreload" ) )
		{
			player SetPerk( "specialty_fastreload" );
		}
		player.bz_fast_swap_active = true;
		if ( bz_perks_is_solo() )
		{
			player.bz_reload_mult = 0.35;
			player.bz_swap_mult = 0.5;
			player SetClientDvar( "perk_weapReloadMultiplier", "0.35" );
			player SetClientDvar( "perk_weapSwitchMultiplier", "0.5" );
			player.bz_applied_solo_dvars = true;
		}
		else
		{
			player.bz_reload_mult = 0.5;
			player.bz_swap_mult = 1.0;
		}
		player SetClientDvar( "cg_weaponCycleDelay", "0" );
	}
	else if ( id == "double_tap" )
	{
		if ( !player HasPerk( "specialty_rof" ) )
		{
			player SetPerk( "specialty_rof" );
		}
		player.bz_dt2_active = true;
	}
	else if ( id == "quick_revive" )
	{
		if ( !player HasPerk( "specialty_quickrevive" ) )
		{
			player SetPerk( "specialty_quickrevive" );
		}
		bz_perks_update_revive_state( player );
		if ( !IsDefined( player.bz_qr_t2_solo_granted ) || !player.bz_qr_t2_solo_granted )
		{
			// A native bottle may still be waiting for its first poll. Grant Tier I
			// once, then add only the upgrade's share so a spent save stays spent.
			tier_one = bz_perks_grant_first_solo_save( player );
			tier_two = maps\_bz_rules::bz_get_extra_solo_revives( true, true );
			player.bz_extra_solo_revives = player.bz_extra_solo_revives + ( tier_two - tier_one );
			player.bz_qr_t2_solo_granted = true;
			if ( IsDefined( player.lives ) )
			{
				player.lives = Int( player.lives ) + player.bz_extra_solo_revives;
			}
		}
	}
	else if ( id == "staminup" )
	{
		player SetPerk( "specialty_longersprint" );
		if ( bz_perks_is_solo() )
		{
			player SetClientDvar( "player_sprintTime", "12" );
			player SetClientDvar( "player_sprintSpeedScale", "1.75" );
			player SetClientDvar( "player_adsStrafeSpeedScale", "1.25" );
			player.bz_applied_solo_dvars = true;
		}
		player.bz_staminup_sprint_scale = 1.75;
		player.bz_ads_strafe_mult = maps\_bz_rules::bz_get_staminup_t2_ads_strafe_mult();
		maps\_bz_hooks::bz_set_speed_modifier( player, "bz_staminup", 1.25 );
		bz_recompute_player_speed( player );
	}
	else if ( id == "mule_kick" )
	{
		player.bz_max_primary_weapons = bz_state_get_max_primary_weapons( player );
		bz_perks_sync_weapon_order( player );
	}
	else if ( id == "ap" )
	{
		player.bz_ap_active = true;
		player.bz_ap_t2_active = true;
	}
	// Lightweight II adds the jump: bz_lightweight_movement_loop reads the Tier II flag every tick.

	bz_perks_update_hud( player );

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "tier", "2" );
	fields[2] = bz_log_kv( "perk", id );
	bz_log_emit( "PERK_APPLIED", bz_log_join( fields ) );
}

bz_perks_apply_apex_perk( player, apex_id )
{
	if ( !IsDefined( player ) )
	{
		return;
	}

	id = bz_normalize_id( apex_id );
	if ( id == "double_ammo" )
	{
		bz_perks_apply_double_ammo_to_player( player );
	}
	else if ( id == "lightweight_heavy" )
	{
		bz_perks_update_lightweight_heavy( player );
	}
	else if ( id == "second_chance" )
	{
		player.bz_second_chance_ready = true;
	}
	else if ( id == "blast_shield" )
	{
		player.bz_blast_shield_active = true;
	}
	else if ( id == "grenadier" )
	{
		maps\_bz_pap::bz_grenadier_apply( player );
	}

	bz_perks_update_hud( player );

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "tier", "apex" );
	fields[2] = bz_log_kv( "perk", id );
	bz_log_emit( "PERK_APPLIED", bz_log_join( fields ) );
}

// ---------------------------------------------------------------------------
// Mule Kick Primary Weapon Order Tracking & Down Stripping
// ---------------------------------------------------------------------------

bz_perks_sync_weapon_order( player )
{
	if ( !IsDefined( player ) )
	{
		return [];
	}

	primaries = player GetWeaponsListPrimaries();
	if ( !IsDefined( primaries ) )
	{
		primaries = [];
	}

	if ( !IsDefined( player.bz_primary_weapon_order ) )
	{
		player.bz_primary_weapon_order = [];
	}

	// Keep existing weapons still held in original acquisition order
	kept = [];
	for ( i = 0; i < player.bz_primary_weapon_order.size; i++ )
	{
		w = player.bz_primary_weapon_order[i];
		if ( bz_perks_array_contains( primaries, w ) && !bz_perks_array_contains( kept, w ) )
		{
			kept[kept.size] = w;
		}
	}

	// Append newly acquired primary weapons in list order
	for ( i = 0; i < primaries.size; i++ )
	{
		w = primaries[i];
		if ( IsDefined( w ) && w != "" && w != "none" && !bz_perks_array_contains( kept, w ) )
		{
			kept[kept.size] = w;
		}
	}

	player.bz_primary_weapon_order = kept;
	return kept;
}

bz_perks_strip_excess_mule_weapons( player, target_cap )
{
	stripped = [];
	if ( !IsDefined( player ) )
	{
		return stripped;
	}

	cap = 2;
	if ( IsDefined( target_cap ) && Int( target_cap ) >= 1 )
	{
		cap = Int( target_cap );
	}

	order = bz_perks_sync_weapon_order( player );
	if ( order.size <= cap )
	{
		return stripped;
	}

	cur_weap = bz_normalize_id( player GetCurrentWeapon() );
	cur_was_stripped = false;

	// Strip excess weapons starting from the most recently acquired slot (3rd, 4th)
	surviving = [];
	for ( i = 0; i < order.size; i++ )
	{
		w = order[i];
		if ( i < cap )
		{
			surviving[surviving.size] = w;
		}
		else
		{
			if ( bz_normalize_id( w ) == cur_weap )
			{
				cur_was_stripped = true;
			}
			player TakeWeapon( w );
			norm_stripped = bz_normalize_id( w );
			if ( norm_stripped != "" )
			{
				// Elemental upgrades track both the held variant and its base.
				base = maps\_bz_rules::bz_strip_pap_suffix( norm_stripped );
				if ( IsDefined( player.bz_pap_weapons ) )
				{
					player.bz_pap_weapons[norm_stripped] = false;
					player.bz_pap_weapons[base] = false;
				}
				if ( IsDefined( player.bz_single_pap_weapons ) )
				{
					player.bz_single_pap_weapons[norm_stripped] = false;
					player.bz_single_pap_weapons[base] = false;
				}
				maps\_bz_state::bz_state_unmark_weapon_double_pap( player, norm_stripped );
				if ( IsDefined( player.bz_overflow_reserve ) )
				{
					player.bz_overflow_reserve[norm_stripped] = 0;
				}
			}
			stripped[stripped.size] = w;
		}
	}

	player.bz_primary_weapon_order = surviving;
	if ( cur_was_stripped && surviving.size > 0 )
	{
		player SwitchToWeapon( surviving[0] );
	}

	return stripped;
}

// ---------------------------------------------------------------------------
// Apex Perks: Double Ammo, Lightweight Heavy & Second Chance Helpers
// ---------------------------------------------------------------------------

bz_perks_calc_weapon_max_reserve( player, weapon_name )
{
	w = bz_normalize_id( weapon_name );
	if ( w == "" || w == "none" )
	{
		return 0;
	}

	base_max = maps\_bz_rules::bz_get_canonical_base_reserve( w, WeaponMaxAmmo( w ) );
	if ( !IsDefined( base_max ) || Int( base_max ) <= 0 )
	{
		return 0;
	}

	has_double_ammo = bz_state_has_apex( player, "double_ammo" );
	is_double_pap = maps\_bz_state::bz_state_is_weapon_double_pap( player, w );
	mult = maps\_bz_rules::bz_calc_reserve_ammo_mult( has_double_ammo, is_double_pap, player );
	return Int( base_max * mult );
}

bz_perks_set_weapon_stock_with_overflow( player, w, target_max )
{
	if ( !IsDefined( player ) || !IsDefined( w ) || w == "" || !IsDefined( target_max ) || Int( target_max ) <= 0 )
	{
		return 0;
	}

	if ( !IsDefined( player.bz_weapon_max_reserve ) )
	{
		player.bz_weapon_max_reserve = [];
	}
	if ( !IsDefined( player.bz_overflow_reserve ) )
	{
		player.bz_overflow_reserve = [];
	}

	norm_w = bz_normalize_id( w );
	player.bz_weapon_max_reserve[w] = target_max;
	player SetWeaponAmmoStock( w, target_max );

	engine_max = Int( WeaponMaxAmmo( w ) );
	overflow = 0;
	if ( engine_max > 0 && target_max > engine_max )
	{
		overflow = target_max - engine_max;
	}
	player.bz_overflow_reserve[norm_w] = overflow;
	return overflow;
}

bz_perks_drain_overflow_reserve( player )
{
	if ( !IsDefined( player ) || !IsDefined( player.bz_overflow_reserve ) )
	{
		return 0;
	}
	if ( !IsAlive( player ) || bz_perks_player_is_downed( player ) )
	{
		return 0;
	}

	primaries = player GetWeaponsListPrimaries();
	if ( !IsDefined( primaries ) || primaries.size == 0 )
	{
		return 0;
	}

	held = [];
	transferred = 0;
	for ( i = 0; i < primaries.size; i++ )
	{
		w = primaries[i];
		norm_w = bz_normalize_id( w );
		if ( norm_w == "" )
		{
			continue;
		}
		held[norm_w] = true;

		if ( !IsDefined( player.bz_overflow_reserve[norm_w] ) )
		{
			continue;
		}
		overflow = Int( player.bz_overflow_reserve[norm_w] );
		if ( overflow <= 0 )
		{
			continue;
		}

		engine_max = Int( WeaponMaxAmmo( w ) );
		if ( engine_max <= 0 )
		{
			continue;
		}
		cur_stock = Int( player GetWeaponAmmoStock( w ) );
		missing = engine_max - cur_stock;
		if ( missing > 0 )
		{
			grant = missing;
			if ( grant > overflow )
			{
				grant = overflow;
			}
			player SetWeaponAmmoStock( w, cur_stock + grant );
			player.bz_overflow_reserve[norm_w] = overflow - grant;
			transferred = transferred + grant;
		}
	}

	keys = GetArrayKeys( player.bz_overflow_reserve );
	if ( IsDefined( keys ) )
	{
		for ( k = 0; k < keys.size; k++ )
		{
			key = keys[k];
			if ( !IsDefined( held[key] ) )
			{
				player.bz_overflow_reserve[key] = 0;
			}
		}
	}

	return transferred;
}

bz_perks_apply_double_ammo_to_player( player )
{
	if ( !IsDefined( player ) )
	{
		return 0;
	}

	if ( !IsDefined( player.bz_weapon_max_reserve ) )
	{
		player.bz_weapon_max_reserve = [];
	}

	primaries = player GetWeaponsListPrimaries();
	if ( !IsDefined( primaries ) )
	{
		return 0;
	}

	updated = 0;
	for ( i = 0; i < primaries.size; i++ )
	{
		w = primaries[i];
		target_max = bz_perks_calc_weapon_max_reserve( player, w );
		if ( target_max > 0 )
		{
			bz_perks_set_weapon_stock_with_overflow( player, w, target_max );
			updated++;
		}
	}
	return updated;
}

// Refills reserve ammo with Double Ammo (2x) + Double PaP (1.5x) composition.
// Pass weapon_name="" or undefined for Max Ammo (all primaries), or a specific weapon for wall-buy refills.
bz_perks_refill_ammo_for_player( player, weapon_name )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return 0;
	}

	if ( !IsDefined( player.bz_weapon_max_reserve ) )
	{
		player.bz_weapon_max_reserve = [];
	}

	norm_w = bz_normalize_id( weapon_name );
	updated = 0;
	mode = "max_ammo";

	if ( norm_w != "" && norm_w != "none" )
	{
		mode = "wall";
		target_max = bz_perks_calc_weapon_max_reserve( player, norm_w );
		if ( target_max > 0 )
		{
			bz_perks_set_weapon_stock_with_overflow( player, norm_w, target_max );
			updated = 1;
		}
	}
	else
	{
		updated = bz_perks_apply_double_ammo_to_player( player );
	}

	if ( updated > 0 )
	{
		fields = [];
		fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
		fields[1] = bz_log_kv( "mode", mode );
		fields[2] = bz_log_kv( "weapons", updated );
		bz_log_emit( "PERK_DOUBLE_AMMO_REFILL", bz_log_join( fields ) );
	}

	return updated;
}

// Both bonuses need the overflow ledger when the engine clamps stock ammo.
bz_perks_has_reserve_bonus( player )
{
	return bz_state_has_apex( player, "double_ammo" ) ||
		( IsDefined( player.gauntlet_boons ) && IsSubStr( player.gauntlet_boons, "A" ) );
}

bz_perks_on_wall_buy( player, weapon_name, origin, is_ammo )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return;
	}
	if ( !bz_perks_has_reserve_bonus( player ) )
	{
		return;
	}

	norm = bz_normalize_id( weapon_name );
	if ( norm == "" || norm == "none" )
	{
		return;
	}

	// Never call HasWeapon( norm + "_upgraded" ) directly because WaW 1.7 throws
	// a script runtime error for unprecached weapon strings (e.g. *_upgraded on
	// Nacht/Verruckt/Shi No Numa). Match against actually held primaries instead.
	upg = norm + "_upgraded";
	primaries = player GetWeaponsListPrimaries();
	if ( !IsDefined( primaries ) )
	{
		return;
	}
	for ( i = 0; i < primaries.size; i++ )
	{
		held = bz_normalize_id( primaries[i] );
		if ( held == norm || held == upg )
		{
			bz_perks_refill_ammo_for_player( player, primaries[i] );
		}
	}
}

bz_perks_update_lightweight_heavy( player )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return 1.0;
	}

	if ( bz_state_has_apex( player, "lightweight_heavy" ) )
	{
		weap = player GetCurrentWeapon();
		wms = bz_perks_get_weapon_move_scale( weap );
		if ( wms > 0.0 && wms < 1.0 )
		{
			if ( wms < 0.5 )
			{
				wms = 0.5;
			}
			comp = 1.0 / wms;
			maps\_bz_hooks::bz_set_speed_modifier( player, "bz_lightweight_heavy", comp );
		}
		else
		{
			maps\_bz_hooks::bz_clear_speed_modifier( player, "bz_lightweight_heavy" );
		}
	}
	else
	{
		maps\_bz_hooks::bz_clear_speed_modifier( player, "bz_lightweight_heavy" );
	}

	return bz_recompute_player_speed( player );
}

bz_perks_play_save_feedback( player, kind )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	player PlayLocalSound( "powerup_grabbed" );
	if ( !IsDefined( player.origin ) )
	{
		return;
	}
	if ( kind == "second_chance" )
	{
		PlaySoundAtPosition( "couch_slam", player.origin );
		Earthquake( 0.30, 0.26, player.origin, 220 );
	}
	else
	{
		Earthquake( 0.22, 0.22, player.origin, 160 );
	}
	if ( IsDefined( level._effect ) )
	{
		if ( IsDefined( level._effect["powerup_grabbed_wave"] ) )
		{
			PlayFX( level._effect["powerup_grabbed_wave"], player.origin );
		}
		else if ( IsDefined( level._effect["powerup_on"] ) )
		{
			PlayFX( level._effect["powerup_on"], player.origin );
		}
	}
}

bz_perks_second_chance_push_and_stun( player, radius, stun_sec )
{
	if ( !IsDefined( player ) || !IsDefined( player.origin ) )
	{
		return 0;
	}

	zombies = GetAiSpeciesArray( "axis", "all" );
	if ( !IsDefined( zombies ) || zombies.size == 0 )
	{
		return 0;
	}

	stun_until = GetTime() + Int( stun_sec * 1000 );
	p_org = player.origin;
	count = 0;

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
		// A Zombie Variant (the Pack Leader) is neither pushed nor stunned (Base Zombies ADR-0013).
		if ( IsDefined( z.bz_variant_id ) )
		{
			continue;
		}

		dist = Distance( p_org, z.origin );
		if ( dist <= radius )
		{
			z.bz_second_chance_stun_until = stun_until;
			maps\_bz_hooks::bz_recompute_zombie_move_rate( z );

			if ( !maps\_bz_hooks::bz_is_dog_entity( z ) )
			{
				z0_x = z.origin[0];
				z0_y = z.origin[1];
				z0_z = z.origin[2];
				dx = z0_x - p_org[0];
				dy = z0_y - p_org[1];
				nx = 1.0;
				ny = 0.0;
				if ( dist > 1.0 )
				{
					nx = dx / dist;
					ny = dy / dist;
				}

				push_x = z0_x + ( nx * 96 );
				push_y = z0_y + ( ny * 96 );
				trace_start = ( z0_x, z0_y, z0_z + 24 );
				trace_end = ( push_x, push_y, z0_z + 24 );
				tr = BulletTrace( trace_start, trace_end, false, z );
				if ( IsDefined( tr ) && IsDefined( tr["fraction"] ) && tr["fraction"] < 1.0 )
				{
					safe_frac = tr["fraction"] - 0.15;
					if ( safe_frac < 0.0 )
					{
						safe_frac = 0.0;
					}
					push_x = z0_x + ( nx * 96 * safe_frac );
					push_y = z0_y + ( ny * 96 * safe_frac );
				}
				push_z = z0_z;
				ftr = BulletTrace( ( push_x, push_y, z0_z + 24.0 ), ( push_x, push_y, z0_z - 128.0 ), false, z );
				if ( IsDefined( ftr ) && IsDefined( ftr["fraction"] ) && ftr["fraction"] > 0.02 && ftr["fraction"] < 1.0 && IsDefined( ftr["position"] ) )
				{
					snapped_z = ftr["position"][2];
					if ( snapped_z <= z0_z + 36.0 && snapped_z >= z0_z - 128.0 )
					{
						push_z = snapped_z;
					}
				}
				push_org = ( push_x, push_y, push_z );
				z_ang = ( 0, 0, 0 );
				if ( IsDefined( z.angles ) )
				{
					z_ang = z.angles;
				}
				z ForceTeleport( push_org, z_ang );
			}
			z thread bz_perks_second_chance_stun_zombie( stun_sec, stun_until );
			count++;
		}
	}

	return count;
}

bz_perks_second_chance_stun_zombie( stun_sec, expected_until )
{
	self endon( "death" );
	level endon( "end_game" );

	wait( stun_sec );
	if ( IsDefined( self ) )
	{
		if ( IsDefined( expected_until ) && IsDefined( self.bz_second_chance_stun_until ) && self.bz_second_chance_stun_until > expected_until )
		{
			return;
		}
		self.bz_second_chance_stun_until = 0;
		maps\_bz_hooks::bz_recompute_zombie_move_rate( self );
	}
}

// ---------------------------------------------------------------------------
// Quick Revive II Timing, Post-Revive Invulnerability & Extra Solo Revive
// ---------------------------------------------------------------------------

bz_perks_get_revive_time( player, base_time )
{
	return maps\_bz_hooks::bz_get_revive_time( player, base_time );
}

bz_perks_update_revive_state( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}

	rev_time = bz_perks_get_revive_time( player, 3.0 );
	player.bz_revive_time = rev_time;
	player SetClientDvar( "revive_time_taken", "" + rev_time );
}

bz_perks_grant_first_solo_save( player )
{
	qr1_extra = maps\_bz_rules::bz_get_extra_solo_revives( true, false );
	if ( !IsDefined( player.bz_qr_t1_solo_granted ) || !player.bz_qr_t1_solo_granted )
	{
		player.bz_qr_t1_solo_granted = true;
		if ( !IsDefined( player.bz_extra_solo_revives ) || Int( player.bz_extra_solo_revives ) < qr1_extra )
		{
			player.bz_extra_solo_revives = qr1_extra;
		}
	}
	return qr1_extra;
}

bz_perks_try_consume_solo_revive( player )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return false;
	}

	// Both the damage override and stock PlayerLastStand can run between
	// the native bottle grant and the first perk poll.
	if ( player HasPerk( "specialty_quickrevive" ) && !bz_state_has_perk_t2( player, "quick_revive" ) )
	{
		bz_perks_grant_first_solo_save( player );
	}

	if ( !IsDefined( player.bz_extra_solo_revives ) || Int( player.bz_extra_solo_revives ) <= 0 )
	{
		return false;
	}

	player.bz_extra_solo_revives = Int( player.bz_extra_solo_revives ) - 1;
	return true;
}

bz_perks_apply_revive_completed( reviver, revived )
{
	if ( !bz_perks_enabled() || !IsDefined( reviver ) )
	{
		return false;
	}

	has_qr = bz_state_has_perk( reviver, "quick_revive" );
	has_qr2 = bz_state_has_perk_t2( reviver, "quick_revive" );
	dur = maps\_bz_rules::bz_get_post_revive_invuln_duration( has_qr, has_qr2 );
	solo_save = IsDefined( revived ) && revived == reviver;
	if ( solo_save && !has_qr2 && IsDefined( reviver.bz_qr_t1_solo_granted ) && reviver.bz_qr_t1_solo_granted )
	{
		dur = 1.5;
	}
	if ( dur <= 0.0 )
	{
		return false;
	}

	now = GetTime();
	dedupe_target = reviver;
	if ( IsDefined( revived ) )
	{
		dedupe_target = revived;
	}
	if ( IsDefined( dedupe_target.bz_last_qr_revive_ms ) && dedupe_target.bz_last_qr_revive_ms == now )
	{
		return true;
	}
	dedupe_target.bz_last_qr_revive_ms = now;

	bz_perks_grant_invuln( reviver, dur );
	// Stock's solo branch returns immediately after this callback. Finish
	// the charge display and feedback here for both ways to spend a save.
	if ( solo_save )
	{
		bz_perks_play_save_feedback( reviver, "quick_revive" );
		bz_perks_update_hud( reviver );
		if ( !has_qr2 )
		{
			return true;
		}
	}
	else
	{
		reviver PlayLocalSound( "powerup_grabbed" );
		if ( IsDefined( revived ) )
		{
			bz_perks_grant_invuln( revived, dur );
			revived PlayLocalSound( "powerup_grabbed" );
		}
	}

	fields = [];
	fields[0] = bz_log_kv( "reviver", bz_get_player_label( reviver ) );
	if ( IsDefined( revived ) )
	{
		fields[1] = bz_log_kv( "revived", bz_get_player_label( revived ) );
	}
	else
	{
		fields[1] = bz_log_kv( "revived", "self" );
	}
	fields[2] = bz_log_kv( "invuln_sec", Int( dur ) );
	bz_log_emit( "PERK_QR2_REVIVE", bz_log_join( fields ) );
	return true;
}

// ---------------------------------------------------------------------------
// Stock Perk Sync (Stock Perk Machines -> _bz_state + Station UI)
// ---------------------------------------------------------------------------

bz_perks_sync_stock_perks( player )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return false;
	}
	// A dead spectator can mirror the viewed teammate's engine specialties.
	// Never turn those temporary flags into persistent personal ownership.
	if ( !IsAlive( player ) || bz_perks_player_is_downed( player ) ||
		( IsDefined( player.sessionstate ) && player.sessionstate != "playing" ) )
	{
		return false;
	}

	bz_state_ensure_init( player );
	changed = false;

	if ( player HasPerk( "specialty_armorvest" ) && !bz_state_has_perk( player, "juggernog" ) )
	{
		player.bz_perks["juggernog"] = true;
		changed = true;
	}
	if ( player HasPerk( "specialty_fastreload" ) && !bz_state_has_perk( player, "speed_cola" ) )
	{
		player.bz_perks["speed_cola"] = true;
		changed = true;
	}
	if ( player HasPerk( "specialty_rof" ) && !bz_state_has_perk( player, "double_tap" ) )
	{
		player.bz_perks["double_tap"] = true;
		changed = true;
	}
	// Station and machine prompts can import ownership before this monitor.
	// The one-time grant flag tracks the charge independently of that row.
	if ( player HasPerk( "specialty_quickrevive" ) &&
		( !bz_state_has_perk( player, "quick_revive" ) || !IsDefined( player.bz_qr_t1_solo_granted ) || !player.bz_qr_t1_solo_granted ) )
	{
		player.bz_perks["quick_revive"] = true;
		bz_perks_grant_first_solo_save( player );
		bz_perks_update_revive_state( player );
		changed = true;
	}

	if ( changed )
	{
		bz_recompute_player_max_health( player );
		bz_perks_update_hud( player );
		maps\_bz_stations::bz_stations_sync_player_ui( player );
	}

	return changed;
}

// ---------------------------------------------------------------------------
// Pre-Wait Shader Precache (Wave 4 / Sheet 11 -- 14 Perk/T2/Apex 2D HUD Icons)
// ---------------------------------------------------------------------------

bz_perks_pre_init()
{
	if ( !bz_perks_enabled() )
	{
		return;
	}
	if ( IsDefined( level.bz_perks_precached ) && level.bz_perks_precached )
	{
		return;
	}
	level.bz_perks_precached = true;
	// Tier 1 stock icons: Nacht has no vending machines, so stock does not precache them there.
	PrecacheShader( "specialty_juggernaut_zombies" );
	PrecacheShader( "specialty_fastreload_zombies" );
	PrecacheShader( "specialty_doubletap_zombies" );
	PrecacheShader( "specialty_quickrevive_zombies" );
	PrecacheShader( "bz_icon_perk_staminup" );
	PrecacheShader( "bz_icon_perk_mulekick" );
	PrecacheShader( "bz_icon_perk_armorpiercing" );
	PrecacheShader( "bz_icon_perk_lucky" );
	PrecacheShader( "bz_icon_perk_lightweight" );
	PrecacheShader( "bz_icon_perk_brawler" );
	PrecacheShader( "bz_icon_perk_brawler_t2" );
	PrecacheShader( "bz_icon_perk_jugg_t2" );
	PrecacheShader( "bz_icon_perk_speed_t2" );
	PrecacheShader( "bz_icon_perk_dtap_t2" );
	PrecacheShader( "bz_icon_perk_revive_t2" );
	PrecacheShader( "bz_icon_perk_staminup_t2" );
	PrecacheShader( "bz_icon_perk_mulekick_t2" );
	PrecacheShader( "bz_icon_perk_armorpiercing_t2" );
	PrecacheShader( "bz_icon_perk_lightweight_t2" );
	PrecacheShader( "bz_icon_apex_dblammo" );
	PrecacheShader( "bz_icon_apex_lightheavy" );
	PrecacheShader( "bz_icon_apex_secondchance" );
	PrecacheShader( "bz_icon_apex_blastshield" );
	PrecacheShader( "bz_icon_apex_grenadier" );
}

// ---------------------------------------------------------------------------
// Bottom-Left Perk/Tier-2/Apex Icons (shared player.perk_hud) + STATUS Lane y(50)
// ---------------------------------------------------------------------------

bz_perks_get_stock_perk_key( perk_id )
{
	if ( perk_id == "juggernog" ) { return "specialty_armorvest"; }
	if ( perk_id == "speed_cola" ) { return "specialty_fastreload"; }
	if ( perk_id == "double_tap" ) { return "specialty_rof"; }
	if ( perk_id == "quick_revive" ) { return "specialty_quickrevive"; }
	return "";
}

bz_perks_get_icon_shader( perk_id, is_t2 )
{
	if ( perk_id == "juggernog" )
	{
		if ( is_t2 ) { return "bz_icon_perk_jugg_t2"; }
		return "specialty_juggernaut_zombies";
	}
	if ( perk_id == "speed_cola" )
	{
		if ( is_t2 ) { return "bz_icon_perk_speed_t2"; }
		return "specialty_fastreload_zombies";
	}
	if ( perk_id == "double_tap" )
	{
		if ( is_t2 ) { return "bz_icon_perk_dtap_t2"; }
		return "specialty_doubletap_zombies";
	}
	if ( perk_id == "quick_revive" )
	{
		if ( is_t2 ) { return "bz_icon_perk_revive_t2"; }
		return "specialty_quickrevive_zombies";
	}
	if ( perk_id == "staminup" )
	{
		if ( is_t2 ) { return "bz_icon_perk_staminup_t2"; }
		return "bz_icon_perk_staminup";
	}
	if ( perk_id == "mule_kick" )
	{
		if ( is_t2 ) { return "bz_icon_perk_mulekick_t2"; }
		return "bz_icon_perk_mulekick";
	}
	if ( perk_id == "ap" )
	{
		if ( is_t2 ) { return "bz_icon_perk_armorpiercing_t2"; }
		return "bz_icon_perk_armorpiercing";
	}
	if ( perk_id == "lightweight" )
	{
		if ( is_t2 ) { return "bz_icon_perk_lightweight_t2"; }
		return "bz_icon_perk_lightweight";
	}
	if ( perk_id == "brawler" )
	{
		if ( is_t2 ) { return "bz_icon_perk_brawler_t2"; }
		return "bz_icon_perk_brawler";
	}
	return "";
}

bz_perks_get_apex_icon_shader( apex_id )
{
	if ( apex_id == "double_ammo" ) { return "bz_icon_apex_dblammo"; }
	if ( apex_id == "lightweight_heavy" ) { return "bz_icon_apex_lightheavy"; }
	if ( apex_id == "second_chance" ) { return "bz_icon_apex_secondchance"; }
	if ( apex_id == "blast_shield" ) { return "bz_icon_apex_blastshield"; }
	if ( apex_id == "grenadier" ) { return "bz_icon_apex_grenadier"; }
	if ( apex_id == "lucky" ) { return "bz_icon_perk_lucky"; }
	return "";
}

bz_perks_track_hud_elem( hud )
{
	if ( !IsDefined( hud ) )
	{
		return;
	}
	if ( !IsDefined( level.bz_perks_hud_elems ) )
	{
		level.bz_perks_hud_elems = [];
	}
	level.bz_perks_hud_elems[level.bz_perks_hud_elems.size] = hud;
}

bz_perks_untrack_hud_elem( hud )
{
	if ( !IsDefined( hud ) || !IsDefined( level.bz_perks_hud_elems ) )
	{
		return;
	}
	for ( i = 0; i < level.bz_perks_hud_elems.size; i++ )
	{
		if ( IsDefined( level.bz_perks_hud_elems[i] ) && level.bz_perks_hud_elems[i] == hud )
		{
			level.bz_perks_hud_elems[i] = undefined;
		}
	}
}

// #384: the perk row's fixed order, as player.perk_hud keys: the 4 stock perks by machine order, then the
// other Standard Perks in catalog order, then the Apex Perks. Built once per map; the Standard and Apex id
// lists are kept beside it for bz_perks_sync_perk_icons.
bz_perks_get_perk_row_order()
{
	if ( IsDefined( level.bz_perk_row_order ) )
	{
		return level.bz_perk_row_order;
	}
	order = [];
	stock_ids = [];
	stock_ids[0] = "juggernog";
	stock_ids[1] = "speed_cola";
	stock_ids[2] = "double_tap";
	stock_ids[3] = "quick_revive";
	for ( i = 0; i < stock_ids.size; i++ )
	{
		order[order.size] = bz_perks_get_stock_perk_key( stock_ids[i] );
	}
	std_ids = maps\_bz_rules::bz_get_standard_perk_ids();
	for ( i = 0; i < std_ids.size; i++ )
	{
		if ( bz_perks_get_stock_perk_key( std_ids[i] ) == "" )
		{
			order[order.size] = "bz_perk_" + std_ids[i];
		}
	}
	apex_ids = maps\_bz_rules::bz_get_apex_perk_ids();
	for ( i = 0; i < apex_ids.size; i++ )
	{
		order[order.size] = "bz_apex_" + apex_ids[i];
	}
	level.bz_perk_row_stock_ids = stock_ids;
	level.bz_perk_row_standard_ids = std_ids;
	level.bz_perk_row_apex_ids = apex_ids;
	level.bz_perk_row_order = order;
	return order;
}

// #384: the one layout pass for the shared bottom-left row. Stock machines, Gauntlet carryover and Base
// Zombies each add and remove player.perk_hud icons. After any add or remove, every live icon is placed
// again: fixed order, 30u apart from x = 0, so a gap never puts a new icon on top of an old one. A key
// outside the order (none today) goes after it. Stock _zombiemode_perks and _gauntlet_perks call this
// through level.bz_perk_row_layout_fn, so neither adds a cross-file reference. Returns the icon count.
bz_perks_layout_perk_row( player )
{
	if ( !IsDefined( player ) || !IsDefined( player.perk_hud ) )
	{
		return 0;
	}
	order = bz_perks_get_perk_row_order();
	placed = [];
	slot = 0;
	for ( i = 0; i < order.size; i++ )
	{
		hud = player.perk_hud[order[i]];
		if ( IsDefined( hud ) )
		{
			bz_perks_place_perk_row_icon( hud, slot );
			placed[order[i]] = true;
			slot++;
		}
	}
	keys = GetArrayKeys( player.perk_hud );
	for ( i = 0; i < keys.size; i++ )
	{
		hud = player.perk_hud[keys[i]];
		if ( IsDefined( hud ) && !IsDefined( placed[keys[i]] ) )
		{
			bz_perks_place_perk_row_icon( hud, slot );
			slot++;
		}
	}
	return slot;
}

bz_perks_place_perk_row_icon( hud, slot )
{
	x = slot * 30;
	if ( !IsDefined( hud.x ) || hud.x != x )
	{
		hud.x = x;
	}
}

bz_perks_ensure_perk_icon_slot( player, slot_key, shader )
{
	if ( !IsDefined( player ) || !IsDefined( slot_key ) || slot_key == "" || !IsDefined( shader ) || shader == "" )
	{
		return undefined;
	}
	if ( !IsDefined( player.perk_hud ) )
	{
		player.perk_hud = [];
	}
	if ( !IsDefined( player.bz_perk_icon_keys ) )
	{
		player.bz_perk_icon_keys = [];
	}

	if ( IsDefined( player.perk_hud[slot_key] ) )
	{
		existing = player.perk_hud[slot_key];
		if ( !IsDefined( existing.bz_shader ) || existing.bz_shader != shader )
		{
			existing SetShader( shader, 24, 24 );
			existing.bz_shader = shader;
		}
		return existing;
	}

	hud = NewClientHudElem( player );
	hud.foreground = true;
	hud.sort = 1;
	hud.hidewheninmenu = false;
	hud.alignX = "left";
	hud.alignY = "bottom";
	hud.horzAlign = "left";
	hud.vertAlign = "bottom";
	hud.x = 0;
	hud.y = -70;
	hud.alpha = 1;
	hud SetShader( shader, 24, 24 );
	hud.bz_shader = shader;

	player.perk_hud[slot_key] = hud;
	player.bz_perk_icon_keys[slot_key] = true;
	bz_perks_track_hud_elem( hud );
	bz_perks_layout_perk_row( player );
	return hud;
}

bz_perks_remove_owned_perk_icon( player, slot_key )
{
	if ( !IsDefined( player ) || !IsDefined( player.bz_perk_icon_keys ) )
	{
		return false;
	}
	if ( !IsDefined( player.bz_perk_icon_keys[slot_key] ) || !player.bz_perk_icon_keys[slot_key] )
	{
		return false;
	}
	player.bz_perk_icon_keys[slot_key] = false;
	if ( IsDefined( player.perk_hud ) && IsDefined( player.perk_hud[slot_key] ) )
	{
		elem = player.perk_hud[slot_key];
		player.perk_hud[slot_key] = undefined;
		bz_perks_untrack_hud_elem( elem );
		elem Destroy();
		bz_perks_layout_perk_row( player );
		return true;
	}
	return false;
}

bz_perks_sync_perk_icons( player )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return;
	}

	// The row order also caches the catalog's id lists (#384).
	bz_perks_get_perk_row_order();

	// 1. Stock perks: Station Tier 1 draws the stock icon; Tier 2 upgrades player.perk_hud[stock_key]
	// in-place (0 extra elems!)
	stock_ids = level.bz_perk_row_stock_ids;
	for ( i = 0; i < stock_ids.size; i++ )
	{
		pid = stock_ids[i];
		skey = bz_perks_get_stock_perk_key( pid );
		has_p = bz_state_has_perk( player, pid );
		has_t2 = has_p && bz_state_has_perk_t2( player, pid );
		if ( has_t2 )
		{
			bz_perks_ensure_perk_icon_slot( player, skey, bz_perks_get_icon_shader( pid, true ) );
		}
		else if ( has_p )
		{
			if ( IsDefined( player.bz_station_perk_icons ) && IsDefined( player.bz_station_perk_icons[pid] ) )
			{
				bz_perks_ensure_perk_icon_slot( player, skey, bz_perks_get_icon_shader( pid, false ) );
			}
		}
		else
		{
			if ( IsDefined( player.bz_station_perk_icons ) )
			{
				player.bz_station_perk_icons[pid] = undefined;
			}
			bz_perks_remove_owned_perk_icon( player, skey );
		}
	}

	// 2. Mod Standard Perks (Beveled Steel Square -> Baked Gold T2 Square in-place): every catalog perk
	// that is not one of the four stock perks, in catalog order.
	new_ids = level.bz_perk_row_standard_ids;
	for ( i = 0; i < new_ids.size; i++ )
	{
		pid = new_ids[i];
		if ( bz_perks_get_stock_perk_key( pid ) != "" )
		{
			continue;
		}
		skey = "bz_perk_" + pid;
		if ( bz_state_has_perk( player, pid ) )
		{
			is_t2 = bz_state_has_perk_t2( player, pid );
			bz_perks_ensure_perk_icon_slot( player, skey, bz_perks_get_icon_shader( pid, is_t2 ) );
		}
		else
		{
			bz_perks_remove_owned_perk_icon( player, skey );
		}
	}

	// 3. Apex Perks (Circular Antique-Bronze Medallions)
	apex_ids = level.bz_perk_row_apex_ids;
	for ( i = 0; i < apex_ids.size; i++ )
	{
		aid = apex_ids[i];
		skey = "bz_apex_" + aid;
		if ( bz_state_has_apex( player, aid ) )
		{
			bz_perks_ensure_perk_icon_slot( player, skey, bz_perks_get_apex_icon_shader( aid ) );
		}
		else
		{
			bz_perks_remove_owned_perk_icon( player, skey );
		}
	}
}

bz_perks_collect_hud_tokens( player )
{
	tokens = [];
	if ( !IsDefined( player ) )
	{
		return tokens;
	}

	// Consolidated live dynamic gameplay readouts ONLY (static perk/class badges moved to 2D icons):
	// 1-3. Live Class combat readouts (2X DMG)
	if ( GetDvarInt( "bz_classes_enabled" ) == 1 )
	{
		active_class = maps\_bz_state::bz_state_get_class( player );
		if ( active_class == "titan" && IsDefined( player.bz_titan_dmg_mult ) && player.bz_titan_dmg_mult > 1.0 )
		{
			tokens[tokens.size] = "2X DMG";
		}
	}

	// 4. Live Second Chance state (RDY/USED)
	if ( bz_state_has_apex( player, "second_chance" ) )
	{
		if ( IsDefined( player.bz_second_chance_ready ) && player.bz_second_chance_ready )
		{
			tokens[tokens.size] = "2ND CH[RDY]";
		}
		else
		{
			tokens[tokens.size] = "2ND CH[USED]";
		}
	}

	// 5-6. Live Solo QR charge count & active post-revive invulnerability
	if ( bz_perks_is_solo() && IsDefined( player.bz_extra_solo_revives ) && Int( player.bz_extra_solo_revives ) > 0 )
	{
		tokens[tokens.size] = "QRx" + Int( player.bz_extra_solo_revives );
	}
	if ( bz_perks_is_invulnerable( player ) )
	{
		tokens[tokens.size] = "INVULN";
	}

	if ( IsDefined( level.gauntlet_bounty_token ) && level.gauntlet_bounty_token != "" )
	{
		tokens[tokens.size] = level.gauntlet_bounty_token;
	}
	if ( IsDefined( player.gauntlet_adrenaline ) && player.gauntlet_adrenaline )
	{
		tokens[tokens.size] = "ADRENALINE";
	}
	if ( IsDefined( player.gauntlet_insured ) && player.gauntlet_insured )
	{
		tokens[tokens.size] = "INSURED";
	}

	// 7. Zombie Gauntlet Parked Equipment with its count and where it comes back (#388), through the
	//    bridge's pointer (zero cross-file refs).
	if ( IsDefined( player.gauntlet_parked_gear ) && IsDefined( level.bz_gauntlet_parked_labels_fn ) )
	{
		parked = [[ level.bz_gauntlet_parked_labels_fn ]]( player );
		for ( i = 0; i < parked.size; i++ )
		{
			tokens[tokens.size] = parked[i];
		}
	}

	return tokens;
}

bz_perks_format_hud_range( tokens, start_idx, end_idx, prefix )
{
	if ( !IsDefined( tokens ) || start_idx >= end_idx || start_idx >= tokens.size )
	{
		return "";
	}
	lim = end_idx;
	if ( lim > tokens.size )
	{
		lim = tokens.size;
	}
	out = prefix + tokens[start_idx];
	for ( i = start_idx + 1; i < lim; i++ )
	{
		out = out + " | " + tokens[i];
	}
	return out;
}

bz_perks_format_hud_text( player )
{
	tokens = bz_perks_collect_hud_tokens( player );
	if ( tokens.size == 0 )
	{
		return "";
	}
	return bz_perks_format_hud_range( tokens, 0, tokens.size, "STATUS: " );
}

bz_perks_format_hud_row2_text( player )
{
	return "";
}

// A teammate can join or leave without a perk change on this player.
// Poll the settled roster since disconnect can still include the departing player.
bz_perks_sync_save_hud( player )
{
	if ( IsDefined( player.bz_extra_solo_revives ) && Int( player.bz_extra_solo_revives ) > 0 )
	{
		qr_shown = IsDefined( player.bz_perks_hud_text ) && IsSubStr( player.bz_perks_hud_text, "QRx" );
		if ( qr_shown != bz_perks_is_solo() )
		{
			return bz_perks_update_hud( player );
		}
	}

	// A co-op revive can start the timer on either HUD, and it can expire while idle.
	if ( !IsDefined( player.bz_invuln_until ) )
	{
		return false;
	}
	shown = IsDefined( player.bz_perks_hud_text ) && IsSubStr( player.bz_perks_hud_text, "INVULN" );
	if ( shown == bz_perks_is_invulnerable( player ) )
	{
		return false;
	}
	return bz_perks_update_hud( player );
}

bz_perks_update_hud( player )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return false;
	}

	bz_perks_sync_perk_icons( player );

	text = bz_perks_format_hud_text( player );
	if ( text == "" )
	{
		if ( IsDefined( player.bz_perks_hud ) )
		{
			player.bz_perks_hud.alpha = 0;
			player.bz_perks_hud_text = "";
		}
		return true;
	}

	if ( !IsDefined( player.bz_perks_hud ) )
	{
		hud = NewClientHudElem( player );
		hud.alignX = "right";
		hud.alignY = "top";
		hud.horzAlign = "right";
		hud.vertAlign = "top";
		hud.x = -12;
		hud.y = maps\_bz_hooks::bz_get_hud_lane_y( 50 );
		hud.foreground = true;
		hud.sort = 5;
		hud.hidewheninmenu = true;
		hud.fontScale = 1.05;
		hud.color = ( 0.65, 0.92, 1.0 );
		hud.alpha = 0.92;
		player.bz_perks_hud = hud;
		bz_perks_track_hud_elem( hud );
	}

	player.bz_perks_hud.alpha = 0.92;
	if ( !IsDefined( player.bz_perks_hud_text ) || player.bz_perks_hud_text != text )
	{
		player.bz_perks_hud SetText( text );
		player.bz_perks_hud_text = text;
	}
	return true;
}

bz_perks_destroy_hud( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}

	destroyed = false;
	if ( IsDefined( player.bz_perk_icon_keys ) )
	{
		icon_keys = GetArrayKeys( player.bz_perk_icon_keys );
		for ( i = 0; i < icon_keys.size; i++ )
		{
			if ( bz_perks_remove_owned_perk_icon( player, icon_keys[i] ) )
			{
				destroyed = true;
			}
		}
		player.bz_perk_icon_keys = undefined;
	}

	if ( IsDefined( player.bz_perks_hud_row2 ) )
	{
		hud2 = player.bz_perks_hud_row2;
		hud2 Destroy();
		bz_perks_untrack_hud_elem( hud2 );
		player.bz_perks_hud_row2 = undefined;
		player.bz_perks_hud_row2_text = undefined;
		destroyed = true;
	}

	if ( IsDefined( player.bz_perks_hud ) )
	{
		hud = player.bz_perks_hud;
		hud Destroy();
		bz_perks_untrack_hud_elem( hud );
		player.bz_perks_hud = undefined;
		player.bz_perks_hud_text = undefined;
		destroyed = true;
	}

	player.bz_perks_hud_text = undefined;
	player.bz_perks_hud_row2_text = undefined;
	return destroyed;
}

// ---------------------------------------------------------------------------
// Dedicated Child Watcher Threads (endon() isolated strictly to child threads)
// ---------------------------------------------------------------------------

bz_perks_player_monitor()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	last_weapon = "";
	last_ads = false;

	for ( ;; )
	{
		wait( 0.15 );
		if ( !bz_perks_enabled() )
		{
			continue;
		}

		bz_perks_sync_stock_perks( self );
		bz_perks_sync_save_hud( self );

		prev_order = self.bz_primary_weapon_order;
		new_order = bz_perks_sync_weapon_order( self );
		if ( bz_perks_has_reserve_bonus( self ) && IsDefined( prev_order ) && prev_order.size > 0 )
		{
			for ( wi = 0; wi < new_order.size; wi++ )
			{
				nw = new_order[wi];
				if ( !bz_perks_array_contains( prev_order, nw ) )
				{
					bz_perks_refill_ammo_for_player( self, nw );
				}
			}
		}
		bz_perks_drain_overflow_reserve( self );

		cur_weap = bz_normalize_id( self GetCurrentWeapon() );
		if ( cur_weap != last_weapon )
		{
			last_weapon = cur_weap;
			if ( bz_state_has_apex( self, "lightweight_heavy" ) )
			{
				bz_perks_update_lightweight_heavy( self );
			}
		}

		if ( bz_state_has_perk( self, "staminup" ) &&
			bz_state_has_perk_t2( self, "staminup" ) )
		{
			is_ads = ( self PlayerADS() > 0.2 );
			if ( is_ads != last_ads )
			{
				last_ads = is_ads;
				bz_recompute_player_speed( self );
			}
		}
		else if ( last_ads )
		{
			last_ads = false;
			bz_recompute_player_speed( self );
		}
	}
}

bz_perks_try_coop_speed_cola2_assist( player, weap )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) || !IsAlive( player ) || bz_perks_player_is_downed( player ) )
	{
		return 0;
	}
	if ( bz_perks_is_solo() || !bz_state_has_perk_t2( player, "speed_cola" ) )
	{
		return 0;
	}
	if ( !IsDefined( weap ) || weap == "" || weap == "none" || !player HasWeapon( weap ) )
	{
		return 0;
	}
	clip_size = Int( WeaponClipSize( weap ) );
	if ( clip_size <= 0 )
	{
		return 0;
	}
	cur_clip = Int( player GetWeaponAmmoClip( weap ) );
	cur_stock = Int( player GetWeaponAmmoStock( weap ) );
	need = clip_size - cur_clip;
	if ( need <= 0 || cur_stock <= 0 )
	{
		return 0;
	}
	take = need;
	if ( take > cur_stock )
	{
		take = cur_stock;
	}
	player SetWeaponAmmoClip( weap, cur_clip + take );
	player SetWeaponAmmoStock( weap, cur_stock - take );
	return take;
}

bz_perks_watch_weapon_change()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "weapon_change" );
		if ( bz_perks_enabled() && bz_state_has_apex( self, "lightweight_heavy" ) )
		{
			bz_perks_update_lightweight_heavy( self );
		}
	}
}

bz_perks_watch_coop_speed_cola2()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "reload_start" );
		if ( !bz_perks_enabled() || bz_perks_is_solo() || !bz_state_has_perk_t2( self, "speed_cola" ) )
		{
			continue;
		}
		reloading_weap = self GetCurrentWeapon();
		wait( 0.45 );
		if ( !IsDefined( self ) || !IsAlive( self ) || bz_perks_player_is_downed( self ) )
		{
			continue;
		}
		if ( self GetCurrentWeapon() == reloading_weap )
		{
			bz_perks_try_coop_speed_cola2_assist( self, reloading_weap );
		}
	}
}

bz_perks_watch_disconnect()
{
	level endon( "end_game" );
	self waittill( "disconnect" );
	bz_perks_on_player_disconnect( self );
}

bz_perks_watch_max_ammo()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "zmb_max_ammo" );
		if ( bz_perks_enabled() && bz_perks_has_reserve_bonus( self ) )
		{
			bz_perks_refill_ammo_for_player( self, "" );
		}
	}
}

bz_perks_watch_revived()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "player_revived", reviver );
		if ( bz_perks_enabled() && IsDefined( reviver ) )
		{
			bz_perks_apply_revive_completed( reviver, self );
		}
	}
}

// ---------------------------------------------------------------------------
// Lightweight: Tier I longer sprint + no fall damage, Tier II adds the 3x jump (ADR-0009)
// ---------------------------------------------------------------------------

// Every way out of the air (landing, down, perk loss, respawn) goes through here.
bz_lightweight_reset_air_state( player )
{
	player.bz_lw_in_air = false;
	player.bz_lw_boosted = false;
	player.bz_lw_ground_z = undefined;
}

bz_lightweight_has_jump( player )
{
	if ( !bz_perks_enabled() || !IsDefined( player ) )
	{
		return false;
	}
	return bz_state_has_perk( player, "lightweight" ) && bz_state_has_perk_t2( player, "lightweight" );
}

bz_lightweight_movement_tick( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}

	if ( !bz_lightweight_has_jump( player ) || !IsAlive( player ) || bz_perks_player_is_downed( player ) )
	{
		if ( IsDefined( player.bz_lw_in_air ) && player.bz_lw_in_air )
		{
			bz_lightweight_reset_air_state( player );
		}
		return;
	}

	if ( !IsDefined( player.bz_lw_in_air ) )
	{
		bz_lightweight_reset_air_state( player );
	}

	vel = player GetVelocity();
	if ( !IsDefined( vel ) )
	{
		vel = ( 0, 0, 0 );
	}
	origin = player.origin;
	if ( !IsDefined( origin ) )
	{
		origin = ( 0, 0, 0 );
	}
	z = origin[2];

	if ( player.bz_lw_in_air && bz_lightweight_warped( player, origin, vel ) )
	{
		bz_lightweight_on_warp( player, z );
	}

	on_head = false;
	if ( player IsOnGround() )
	{
		on_head = bz_lightweight_on_head( player, origin );
		if ( !on_head )
		{
			if ( player.bz_lw_in_air )
			{
				bz_lightweight_impact( player );
				player.bz_lw_in_air = false;
			}
			player.bz_lw_ground_z = z;
			return;
		}
	}

	if ( !player.bz_lw_in_air )
	{
		bz_lightweight_begin_air( player, z );
	}
	player.bz_lw_last_origin = origin;
	player.bz_lw_last_vz = vel[2];
	player.bz_lw_air_ticks = player.bz_lw_air_ticks + 1;
	if ( z > player.bz_lw_peak_z )
	{
		player.bz_lw_peak_z = z;
	}

	if ( on_head )
	{
		// A head stops the fall but is not a floor: the take-off floor is kept.
		bz_lightweight_impact( player );
		return;
	}

	rise = z - player.bz_lw_launch_z;
	bz_lightweight_boost_tick( player, vel, rise );
}

// True when one tick cannot explain the move since the last airborne sample: a SetOrigin (Portal
// Grenade, teleporter). A remote client's moves may arrive bunched, so up to 0.15 s of flight in
// the direction of travel is allowed on top of the slack.
bz_lightweight_warped( player, origin, vel )
{
	last = player.bz_lw_last_origin;
	lo = 0.0;
	hi = 0.0;
	if ( player.bz_lw_last_vz < lo )
	{
		lo = player.bz_lw_last_vz;
	}
	if ( vel[2] < lo )
	{
		lo = vel[2];
	}
	if ( player.bz_lw_last_vz > hi )
	{
		hi = player.bz_lw_last_vz;
	}
	if ( vel[2] > hi )
	{
		hi = vel[2];
	}
	dz = origin[2] - last[2];
	if ( dz < ( lo * 0.15 ) - 40.0 || dz > ( hi * 0.15 ) + 40.0 )
	{
		return true;
	}
	return Distance( ( origin[0], origin[1], 0 ), ( last[0], last[1], 0 ) ) > 128.0;
}

// The take-off floor means nothing any more: measure from here, and until a floor is touched
// do not boost the jump.
bz_lightweight_on_warp( player, z )
{
	player.bz_lw_launch_z = z;
	player.bz_lw_peak_z = z;
	player.bz_lw_boosted = false;
	player.bz_lw_boost_spent = true;
}

// Standing on a live zombie, dog or teammate with no world floor underfoot.
bz_lightweight_on_head( player, origin )
{
	found = false;
	zombies = GetAiSpeciesArray( "axis", "all" );
	if ( !IsDefined( zombies ) )
	{
		zombies = [];
	}
	for ( i = 0; i < zombies.size; i++ )
	{
		if ( bz_lightweight_is_underfoot( origin, zombies[i] ) )
		{
			found = true;
			break;
		}
	}
	players = GetPlayers();
	for ( i = 0; i < players.size && !found; i++ )
	{
		if ( IsDefined( players[i] ) && players[i] != player && bz_lightweight_is_underfoot( origin, players[i] ) )
		{
			found = true;
		}
	}
	if ( !found )
	{
		return false;
	}
	// The hull (15u half-width) stays grounded with its centre past an edge, so any corner
	// with world floor under it makes this a floor. Characters are not traced.
	if ( bz_lightweight_floor_below( player, origin, 0, 0 ) )
	{
		return false;
	}
	if ( bz_lightweight_floor_below( player, origin, 14, 14 ) || bz_lightweight_floor_below( player, origin, 14, -14 ) )
	{
		return false;
	}
	return !bz_lightweight_floor_below( player, origin, -14, 14 ) && !bz_lightweight_floor_below( player, origin, -14, -14 );
}

bz_lightweight_is_underfoot( origin, ent )
{
	if ( !IsDefined( ent ) || !IsAlive( ent ) || !IsDefined( ent.origin ) )
	{
		return false;
	}
	above = origin[2] - ent.origin[2];
	if ( above < 16.0 || above > 96.0 )
	{
		return false;
	}
	// 15u half-width boxes touch at up to 42u corner to corner.
	return Distance( ( origin[0], origin[1], 0 ), ( ent.origin[0], ent.origin[1], 0 ) ) <= 48.0;
}

bz_lightweight_floor_below( player, origin, dx, dy )
{
	x = origin[0] + dx;
	y = origin[1] + dy;
	tr = BulletTrace( ( x, y, origin[2] + 8 ), ( x, y, origin[2] - 16 ), false, player );
	return IsDefined( tr ) && IsDefined( tr["fraction"] ) && tr["fraction"] < 1.0;
}

bz_lightweight_begin_air( player, z )
{
	player.bz_lw_in_air = true;
	player.bz_lw_boosted = false;
	player.bz_lw_boost_spent = false;
	player.bz_lw_air_ticks = 0;
	player.bz_lw_fixes = 0;
	player.bz_lw_boost_vz1 = undefined;
	player.bz_lw_launch_z = z;
	// Take-off is the last floor stood on: the first airborne sample can be a tick (or more) late.
	// A bigger gap than one tick of movement is a teleport, not a take-off.
	if ( IsDefined( player.bz_lw_ground_z ) )
	{
		gap = z - player.bz_lw_ground_z;
		if ( gap < 64.0 && gap > -64.0 )
		{
			player.bz_lw_launch_z = player.bz_lw_ground_z;
		}
	}
	player.bz_lw_peak_z = player.bz_lw_launch_z;
	if ( z > player.bz_lw_peak_z )
	{
		player.bz_lw_peak_z = z;
	}
}

bz_lightweight_set_vz( player, vel, vz )
{
	player.bz_lw_last_vz = vz;
	player SetVelocity( ( vel[0], vel[1], vz ) );
}

// Per-player jump boost through SetVelocity only: no global jump dvar is ever written, so Co-op
// teammates keep stock physics. The launch speed comes from the height still missing, so a late
// tick does not shorten the jump. The engine cuts upward speed to about 300 u/s on the next move
// (measured), so one write gains only about 56u: while the player still rises, the boost is
// re-applied whenever it is over 20 u/s short of the same apex. At most 12 times, never below the
// take-off floor, and never once the climb has ended (apex or ceiling).
bz_lightweight_boost_tick( player, vel, rise )
{
	if ( player.bz_lw_boost_spent )
	{
		return;
	}
	vz = vel[2];
	gravity = GetDvarInt( "g_gravity" );
	if ( gravity <= 0 )
	{
		gravity = 800;
	}
	want = maps\_bz_rules::bz_calc_lightweight_launch_vz( rise, gravity );

	if ( !player.bz_lw_boosted )
	{
		// A jump, not a bump or a ledge walk-off: at least half a stock jump of height and speed.
		energy = rise + ( ( vz * vz ) / ( 2.0 * gravity ) );
		if ( player.bz_lw_air_ticks > 6 || vz <= 40.0 || energy < 20.0 || want <= vz )
		{
			return;
		}
		player.bz_lw_boosted = true;
		player.bz_lw_boost_rise0 = rise;
		player.bz_lw_boost_vz0 = vz;
		player.bz_lw_boost_vz = want;
		player.bz_lw_boost_tick_num = player.bz_lw_air_ticks;
		bz_lightweight_set_vz( player, vel, want );
		return;
	}

	if ( !IsDefined( player.bz_lw_boost_vz1 ) )
	{
		player.bz_lw_boost_vz1 = vz;
	}
	if ( vz <= 0.0 )
	{
		player.bz_lw_boost_spent = true;
		return;
	}
	if ( rise > -16.0 && vz > 40.0 && want - vz > 20.0 && player.bz_lw_fixes < 12 )
	{
		player.bz_lw_fixes = player.bz_lw_fixes + 1;
		bz_lightweight_set_vz( player, vel, want );
	}
}

// Ends the jump on a floor or a head. Only a floor ends the airtime (the caller clears in_air).
bz_lightweight_impact( player )
{
	if ( player.bz_lw_boosted )
	{
		bz_lightweight_emit_jump( player );
	}
	player.bz_lw_boosted = false;
	player.bz_lw_boost_spent = true;
}

// One line per boosted jump: live evidence for the #121 height measurement.
bz_lightweight_emit_jump( player )
{
	vz1 = 0;
	if ( IsDefined( player.bz_lw_boost_vz1 ) )
	{
		vz1 = player.bz_lw_boost_vz1;
	}
	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "apex", Int( player.bz_lw_peak_z - player.bz_lw_launch_z ) );
	fields[2] = bz_log_kv( "target", Int( maps\_bz_rules::bz_get_lightweight_jump_rise() ) );
	fields[3] = bz_log_kv( "rise0", Int( player.bz_lw_boost_rise0 ) );
	fields[4] = bz_log_kv( "vz0", Int( player.bz_lw_boost_vz0 ) );
	fields[5] = bz_log_kv( "boost", Int( player.bz_lw_boost_vz ) );
	fields[6] = bz_log_kv( "vz1", Int( vz1 ) );
	fields[7] = bz_log_kv( "fixes", player.bz_lw_fixes );
	fields[8] = bz_log_kv( "air_tick", player.bz_lw_boost_tick_num );
	fields[9] = bz_log_kv( "gravity", GetDvarInt( "g_gravity" ) );
	bz_log_emit( "LIGHTWEIGHT_JUMP", bz_log_join( fields ) );
}

bz_lightweight_movement_loop()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.05 );
		bz_lightweight_movement_tick( self );
	}
}

// ---------------------------------------------------------------------------
// Local Forwarding Helpers (Reduce WaW 1.7 Compiler Precache Entries)
// ---------------------------------------------------------------------------

bz_get_player_label( player )
{
	return maps\_bz_hooks::bz_get_player_label( player );
}

bz_perks_enabled()
{
	return maps\_bz_hooks::bz_perks_enabled();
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

bz_normalize_id( raw_id )
{
	return maps\_bz_rules::bz_normalize_id( raw_id );
}

bz_state_has_apex( player, apex_id )
{
	return maps\_bz_state::bz_state_has_apex( player, apex_id );
}

bz_state_has_perk( player, perk_id )
{
	return maps\_bz_state::bz_state_has_perk( player, perk_id );
}

bz_state_has_perk_t2( player, perk_id )
{
	return maps\_bz_state::bz_state_has_perk_t2( player, perk_id );
}

bz_state_ensure_init( player )
{
	maps\_bz_state::bz_state_ensure_init( player );
}

bz_state_get_max_primary_weapons( player )
{
	return maps\_bz_state::bz_state_get_max_primary_weapons( player );
}

bz_recompute_player_speed( player )
{
	return maps\_bz_hooks::bz_recompute_player_speed( player );
}

bz_recompute_player_max_health( player )
{
	return maps\_bz_hooks::bz_recompute_player_max_health( player );
}
