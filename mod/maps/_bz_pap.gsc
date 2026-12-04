// Pack-a-Punch Expansion for Base Zombies Phase 1 (Call of Duty: WaW 1.7).
//
// Delivers across all four Stock Maps under Feature Gate "pap":
//   - 4-Map Pack-a-Punch: native *_upgraded swap on Der Riese where present,
//     graceful scripted Tier 1 PaP (+100% bullet damage + full ammo) on Nacht,
//     Verruckt, Shi No Numa, or any weapon lacking a native *_upgraded asset.
//   - Double Pack-a-Punch (5,000 pts): +75% bullet damage, +50% reserve ammo
//     (composing with Double Ammo to 3.0x), strictly independent of Elemental
//     Weapons.
//   - PaP Knife (5,000 pts, 3x melee) & PaP Bowie Knife (5,000 pts, 1-hit kill
//     regular zombies on any round, 3x on boss/special).
//   - PaP Cluster Grenade (5,000 pts): round-scaled lethal primary blast +
//     4 staggered secondary mini-clusters, with Blast Shield
//     self-damage immunity.
//   - Compact top-right ASCII PaP HUD badge with zero leaks on disconnect /
//     end_game.
//
// Strictly WaW 1.7 GSC compliant:
//   - Indexed for-loops only (zero foreach).
//   - Never attach endon() inside functions called synchronously from parent /
//     engine hooks; all waits/endons live strictly in dedicated child threads.
//   - ASCII-only HUD strings and structured BZ_EVENT telemetry.

// ---------------------------------------------------------------------------
// Idempotent Hook Registration
// ---------------------------------------------------------------------------

bz_pap_register()
{
	if ( IsDefined( level.bz_pap_registered ) && level.bz_pap_registered )
	{
		return;
	}
	level.bz_pap_registered = true;

	bz_register_hook( "pre_init", ::bz_pap_on_pre_init, "pap" );
	bz_register_hook( "init", ::bz_pap_on_init, "pap" );
	bz_register_hook( "player_connect", ::bz_pap_on_player_connect, "pap" );
	bz_register_hook( "player_spawned", ::bz_pap_on_player_spawned, "pap" );
	bz_register_hook( "player_downed", ::bz_pap_on_player_downed, "pap" );
	bz_register_hook( "round_start", ::bz_pap_on_round_start, "pap" );
	bz_register_hook( "end_game", ::bz_pap_on_end_game, "pap" );
	bz_register_hook( "item_purchased", ::bz_pap_on_item_purchased, "pap" );
	bz_register_hook( "actor_damage", ::bz_pap_on_actor_damage, "pap" );

	bz_register_hook( "actor_damage", ::bz_grenadier_on_actor_damage, "perks" );
	bz_register_hook( "round_start", ::bz_grenadier_on_round_start, "perks" );
	bz_register_hook( "wall_buy", ::bz_grenadier_on_wall_buy, "perks" );
	bz_register_hook( "player_downed", ::bz_grenadier_on_player_downed, "perks" );
}

// ---------------------------------------------------------------------------
// State & Weapon Classification Helpers
// ---------------------------------------------------------------------------

bz_pap_on_pre_init()
{
	if ( !bz_pap_enabled() )
	{
		return;
	}
	if ( IsDefined( level.bz_pap_precached ) && level.bz_pap_precached )
	{
		return;
	}
	level.bz_pap_precached = true;
	PrecacheItem( "bz_pap_cluster_grenade" );
	PrecacheItem( "bz_pap_knife" );
	PrecacheItem( "bz_pap_bowie" );
	PrecacheModel( "bz_pap_cluster_sub" );
	PrecacheShader( "bz_icon_pap2_badge" );
}

bz_pap_ensure_player_tables( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}

	maps\_bz_state::bz_state_ensure_init( player );

	if ( !IsDefined( player.bz_single_pap_weapons ) )
	{
		player.bz_single_pap_weapons = [];
	}
	if ( !IsDefined( player.bz_pap_weapons ) )
	{
		player.bz_pap_weapons = [];
	}
	if ( !IsDefined( player.bz_pap_target_stock ) )
	{
		player.bz_pap_target_stock = [];
	}
	return true;
}

bz_pap_get_weapon_safe( player, weapon_name )
{
	norm = bz_normalize_id( weapon_name );
	if ( norm == "bz_portal_grenade" || norm == "bz_war_club" || norm == "bz_war_club_pap" || norm == "bz_pap_knife" || norm == "bz_pap_bowie" )
	{
		return "";
	}
	if ( norm != "" && norm != "none" )
	{
		return norm;
	}
	if ( IsDefined( player ) )
	{
		cur = bz_normalize_id( player GetCurrentWeapon() );
		if ( cur != "" && cur != "none" && cur != "bz_portal_grenade" && cur != "bz_war_club" && cur != "bz_war_club_pap" && cur != "bz_pap_knife" && cur != "bz_pap_bowie" )
		{
			return cur;
		}
	}
	return "";
}

bz_pap_is_native_upgraded_name( weapon_name )
{
	norm = bz_normalize_id( weapon_name );
	if ( norm == "" || norm == "none" )
	{
		return false;
	}
	return IsSubStr( norm, "_upgraded" );
}

bz_pap_is_scripted_single_pap( player, weapon_name )
{
	norm = bz_normalize_id( weapon_name );
	if ( norm == "" || norm == "none" || bz_pap_is_native_upgraded_name( norm ) )
	{
		return false;
	}
	if ( maps\_bz_rules::bz_get_custom_pap_tier_from_weapon( norm ) >= 1 )
	{
		return true;
	}
	if ( !IsDefined( player ) )
	{
		return false;
	}
	base = bz_strip_pap_suffix( norm );
	if ( IsDefined( player.bz_single_pap_weapons ) )
	{
		if ( ( IsDefined( player.bz_single_pap_weapons[norm] ) && player.bz_single_pap_weapons[norm] ) ||
			( base != "" && IsDefined( player.bz_single_pap_weapons[base] ) && player.bz_single_pap_weapons[base] ) )
		{
			return true;
		}
	}
	if ( IsDefined( player.bz_pap_weapons ) )
	{
		if ( ( IsDefined( player.bz_pap_weapons[norm] ) && player.bz_pap_weapons[norm] ) ||
			( base != "" && IsDefined( player.bz_pap_weapons[base] ) && player.bz_pap_weapons[base] ) )
		{
			return true;
		}
	}
	return false;
}

// Public helper: recognizes both native *_upgraded weapons and scripted Tier 1 PaP weapons.
bz_pap_is_weapon_papped( player, weapon_name )
{
	norm = bz_normalize_id( weapon_name );
	if ( norm == "" || norm == "none" )
	{
		return false;
	}
	if ( bz_pap_is_native_upgraded_name( norm ) )
	{
		return true;
	}
	return bz_pap_is_scripted_single_pap( player, norm );
}

// Returns native *_upgraded weapon name ONLY on Der Riese (nazi_zombie_factory)
// when level.zombie_weapons defines a valid upgrade asset; otherwise "" for
// safe scripted Tier 1 PaP fallback on Nacht, Verruckt, Shi No Numa, or custom guns.
bz_pap_resolve_native_upgrade( weapon_name )
{
	norm = bz_normalize_id( weapon_name );
	if ( norm == "" || norm == "none" || bz_pap_is_native_upgraded_name( norm ) )
	{
		return "";
	}

	map_name = bz_get_map_name();
	if ( map_name != "nazi_zombie_factory" )
	{
		return "";
	}

	if ( !IsDefined( level.zombie_weapons ) )
	{
		return "";
	}

	entry = level.zombie_weapons[norm];
	if ( IsDefined( entry ) && IsDefined( entry.upgrade_name ) && entry.upgrade_name != "" )
	{
		return bz_normalize_id( entry.upgrade_name );
	}

	candidate = norm + "_upgraded";
	if ( IsDefined( level.zombie_weapons[candidate] ) )
	{
		return candidate;
	}

	return "";
}

// ---------------------------------------------------------------------------
// Reserve Ammo Composition (Double PaP 1.5x + Double Ammo 2.0x = 3.0x)
// ---------------------------------------------------------------------------

bz_pap_apply_reserve_ammo( player, weapon_name )
{
	if ( !bz_pap_ensure_player_tables( player ) )
	{
		return 0;
	}

	weap = bz_pap_get_weapon_safe( player, weapon_name );
	if ( weap == "" )
	{
		return 0;
	}
	if ( bz_is_infinite_single_item_weapon( weap ) )
	{
		player SetWeaponAmmoStock( weap, 0 );
		if ( !IsDefined( player.bz_boomerang_in_flight ) || !player.bz_boomerang_in_flight )
		{
			player SetWeaponAmmoClip( weap, 1 );
		}
		player.bz_pap_target_stock[weap] = 0;
		return 0;
	}

	has_double_ammo = bz_state_has_apex( player, "double_ammo" );
	is_dpap = bz_state_is_weapon_double_pap( player, weap );
	ammo_mult = bz_calc_reserve_ammo_mult( has_double_ammo, is_dpap );

	base_max = maps\_bz_rules::bz_get_canonical_base_reserve( weap, WeaponMaxAmmo( weap ) );
	if ( !IsDefined( base_max ) || Int( base_max ) <= 0 )
	{
		base_max = player GetWeaponAmmoStock( weap );
	}
	if ( !IsDefined( base_max ) || Int( base_max ) <= 0 )
	{
		base_max = 120;
	}

	target_stock = Int( Int( base_max ) * ammo_mult );
	player SetWeaponAmmoStock( weap, target_stock );
	player.bz_pap_target_stock[weap] = target_stock;
	engine_max = Int( WeaponMaxAmmo( weap ) );
	overflow = 0;
	if ( engine_max > 0 && target_stock > engine_max )
	{
		overflow = target_stock - engine_max;
	}
	if ( !IsDefined( player.bz_overflow_reserve ) )
	{
		player.bz_overflow_reserve = [];
	}
	player.bz_overflow_reserve[weap] = overflow;
	return target_stock;
}

bz_pap_refresh_double_pap_ammo( player )
{
	if ( !bz_pap_enabled() || !bz_pap_ensure_player_tables( player ) )
	{
		return;
	}

	primaries = player GetWeaponsListPrimaries();
	if ( IsDefined( primaries ) )
	{
		for ( i = 0; i < primaries.size; i++ )
		{
			w = bz_normalize_id( primaries[i] );
			if ( w != "" && bz_state_is_weapon_double_pap( player, w ) )
			{
				bz_pap_apply_reserve_ammo( player, w );
			}
		}
	}
}

// ---------------------------------------------------------------------------
// 4-Map Single PaP & Double PaP Application
// ---------------------------------------------------------------------------

bz_pap_swap_custom_variant_preserve_slot( player, old_weap, new_weap )
{
	if ( !IsDefined( player ) || !IsDefined( old_weap ) || !IsDefined( new_weap ) || old_weap == "" || new_weap == "" || old_weap == new_weap )
	{
		return false;
	}
	if ( !player HasWeapon( old_weap ) )
	{
		return false;
	}

	was_current = ( bz_normalize_id( player GetCurrentWeapon() ) == bz_normalize_id( old_weap ) );
	prev_clip = Int( player GetWeaponAmmoClip( old_weap ) );
	prev_stock = Int( player GetWeaponAmmoStock( old_weap ) );

	player TakeWeapon( old_weap );
	player GiveWeapon( new_weap );
	if ( !player HasWeapon( new_weap ) )
	{
		// Safe rollback if variant weapon isn't loaded in a minimal runtime
		player GiveWeapon( old_weap );
		player SetWeaponAmmoClip( old_weap, prev_clip );
		player SetWeaponAmmoStock( old_weap, prev_stock );
		if ( was_current )
		{
			player SwitchToWeapon( old_weap );
		}
		return false;
	}

	if ( bz_is_infinite_single_item_weapon( new_weap ) )
	{
		player SetWeaponAmmoClip( new_weap, 1 );
		player SetWeaponAmmoStock( new_weap, 0 );
	}
	else
	{
		clip_max = WeaponClipSize( new_weap );
		if ( IsDefined( clip_max ) && Int( clip_max ) > 0 )
		{
			player SetWeaponAmmoClip( new_weap, Int( clip_max ) );
		}
		else if ( prev_clip > 0 )
		{
			player SetWeaponAmmoClip( new_weap, prev_clip );
		}
		player GiveMaxAmmo( new_weap );
	}

	if ( was_current )
	{
		player SwitchToWeapon( new_weap );
	}

	// Preserve Mule Kick acquisition slot order in-place.
	if ( IsDefined( player.bz_primary_weapon_order ) )
	{
		old_norm = bz_normalize_id( old_weap );
		for ( oi = 0; oi < player.bz_primary_weapon_order.size; oi++ )
		{
			if ( IsDefined( player.bz_primary_weapon_order[oi] ) && bz_normalize_id( player.bz_primary_weapon_order[oi] ) == old_norm )
			{
				player.bz_primary_weapon_order[oi] = new_weap;
			}
		}
	}
	return true;
}

bz_pap_apply_single_pap( player, weapon_name )
{
	return bz_pap_apply_single_pap_with_source( player, weapon_name, "" );
}

bz_pap_apply_single_pap_with_source( player, weapon_name, console_source )
{
	if ( !bz_pap_enabled() || !bz_pap_ensure_player_tables( player ) )
	{
		return "";
	}

	weap = bz_pap_get_weapon_safe( player, weapon_name );
	if ( weap == "" )
	{
		return "";
	}

	map_name = bz_get_map_name();
	base_weap = bz_strip_pap_suffix( weap );
	native_weap = bz_pap_resolve_native_upgrade( weap );
	custom_pap1 = bz_get_custom_pap_variant( base_weap, 1 );
	final_weap = weap;
	mode = "scripted";

	if ( native_weap != "" )
	{
		mode = "native";
		final_weap = native_weap;

		// Clear any station-set base flag so base weapon is not treated as scripted PaP.
		player.bz_pap_weapons[weap] = false;
		player.bz_single_pap_weapons[weap] = false;

		if ( player HasWeapon( weap ) )
		{
			player TakeWeapon( weap );
		}
		player GiveWeapon( native_weap );
		player GiveMaxAmmo( native_weap );
		player SwitchToWeapon( native_weap );
		// S6: Preserve Mule Kick acquisition slot by replacing base weapon in-place.
		if ( IsDefined( player.bz_primary_weapon_order ) )
		{
			for ( oi = 0; oi < player.bz_primary_weapon_order.size; oi++ )
			{
				if ( IsDefined( player.bz_primary_weapon_order[oi] ) && bz_normalize_id( player.bz_primary_weapon_order[oi] ) == weap )
				{
					player.bz_primary_weapon_order[oi] = native_weap;
				}
			}
		}
		bz_pap_apply_reserve_ammo( player, native_weap );
	}
	else if ( custom_pap1 != "" )
	{
		player.bz_single_pap_weapons[base_weap] = true;
		player.bz_pap_weapons[base_weap] = true;
		player.bz_single_pap_weapons[custom_pap1] = true;
		player.bz_pap_weapons[custom_pap1] = true;
		if ( weap != custom_pap1 && bz_pap_swap_custom_variant_preserve_slot( player, weap, custom_pap1 ) )
		{
			final_weap = custom_pap1;
		}
		else
		{
			player GiveMaxAmmo( final_weap );
		}
		bz_pap_apply_reserve_ammo( player, final_weap );
	}
	else
	{
		player.bz_single_pap_weapons[weap] = true;
		player.bz_pap_weapons[weap] = true;
		player GiveMaxAmmo( weap );
		bz_pap_apply_reserve_ammo( player, weap );
	}

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "map", map_name );
	fields[2] = bz_log_kv( "weapon", weap );
	fields[3] = bz_log_kv( "upgraded", final_weap );
	fields[4] = bz_log_kv( "mode", mode );
	if ( IsDefined( console_source ) && console_source != "" )
	{
		fields[fields.size] = bz_log_kv( "console", console_source );
	}
	bz_log_emit( "PAP_SINGLE_UPGRADE", bz_log_join( fields ) );

	bz_pap_update_hud( player );
	return final_weap;
}

bz_pap_apply_double_pap( player, weapon_name )
{
	return bz_pap_apply_double_pap_effect( player, weapon_name, "" );
}

bz_pap_apply_double_pap_effect( player, weapon_name, console_source )
{
	if ( !bz_pap_enabled() || !bz_pap_ensure_player_tables( player ) )
	{
		return false;
	}

	weap = bz_pap_get_weapon_safe( player, weapon_name );
	if ( weap == "" || !bz_pap_is_weapon_papped( player, weap ) )
	{
		return false;
	}

	base_weap = bz_strip_pap_suffix( weap );
	maps\_bz_state::bz_state_mark_weapon_double_pap( player, base_weap );

	custom_pap2 = bz_get_custom_pap_variant( base_weap, 2 );
	if ( custom_pap2 != "" )
	{
		player.bz_single_pap_weapons[base_weap] = true;
		player.bz_pap_weapons[base_weap] = true;
		player.bz_single_pap_weapons[custom_pap2] = true;
		player.bz_pap_weapons[custom_pap2] = true;
		swap_from = weap;
		if ( !player HasWeapon( swap_from ) && player HasWeapon( base_weap + "_pap1" ) )
		{
			swap_from = base_weap + "_pap1";
		}
		if ( swap_from != custom_pap2 && bz_pap_swap_custom_variant_preserve_slot( player, swap_from, custom_pap2 ) )
		{
			weap = custom_pap2;
		}
	}

	has_double_ammo = bz_state_has_apex( player, "double_ammo" );
	ammo_mult = bz_calc_reserve_ammo_mult( has_double_ammo, true );
	target_stock = bz_pap_apply_reserve_ammo( player, weap );

	dmg_mult = bz_pap_double_damage_mult();

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "map", bz_get_map_name() );
	fields[2] = bz_log_kv( "weapon", weap );
	fields[3] = bz_log_kv( "dmg_mult", dmg_mult );
	fields[4] = bz_log_kv( "ammo_mult", ammo_mult );
	fields[5] = bz_log_kv( "stock", target_stock );
	if ( IsDefined( console_source ) && console_source != "" )
	{
		fields[fields.size] = bz_log_kv( "console", console_source );
	}
	bz_log_emit( "PAP_DOUBLE_UPGRADE", bz_log_join( fields ) );

	bz_pap_update_hud( player );
	return true;
}

// ---------------------------------------------------------------------------
// Native Der Riese Pack-a-Punch Console Integration (POL-T4 #40)
// Handles Double PaP (Level 2) and scripted Tier 1 PaP for bz_* / custom
// primaries directly inside stock vending_upgrade(), leaving base stock
// weapons 100% untouched on stock Der Riese intake/rollers/pickup.
// ---------------------------------------------------------------------------

bz_pap_get_single_pap_price()
{
	price = bz_get_pap_upgrade_price( "single_pap" );
	if ( IsDefined( price ) && Int( price ) > 0 )
	{
		return Int( price );
	}
	return 5000;
}

bz_pap_has_native_upgrade_entry( weapon_name )
{
	norm = bz_normalize_id( weapon_name );
	if ( norm == "" || norm == "none" || bz_pap_is_native_upgraded_name( norm ) )
	{
		return false;
	}
	if ( IsDefined( level.zombie_include_weapons ) )
	{
		return IsDefined( level.zombie_include_weapons[norm] ) &&
			IsDefined( level.zombie_include_weapons[norm + "_upgraded"] );
	}
	return bz_pap_resolve_native_upgrade( norm ) != "";
}

bz_pap_is_held_primary( player, weapon_name )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}

	norm = bz_normalize_id( weapon_name );
	if ( norm == "" || norm == "none" )
	{
		return false;
	}
	if ( IsSubStr( norm, "perk_bottle" ) ||
		norm == "zombie_knuckle_crack" ||
		norm == "mine_bouncing_betty" ||
		norm == "stielhandgranate" ||
		norm == "fraggrenade" ||
		norm == "zombie_cymbal_monkey" ||
		norm == "molotov" ||
		norm == "syrette" ||
		norm == "knife" ||
		norm == "bowie_knife" )
	{
		return false;
	}

	primaries = player GetWeaponsListPrimaries();
	if ( IsDefined( primaries ) )
	{
		for ( i = 0; i < primaries.size; i++ )
		{
			if ( bz_normalize_id( primaries[i] ) == norm )
			{
				return true;
			}
		}
	}
	return false;
}

bz_pap_play_console_deny( trigger )
{
	if ( IsDefined( trigger ) )
	{
		trigger PlaySound( "deny" );
	}
}

bz_pap_play_console_upgrade_fx( trigger, perk_machine, packa_rollers )
{
	sound_org = undefined;
	if ( IsDefined( trigger ) && IsDefined( trigger.origin ) )
	{
		sound_org = trigger.origin;
	}
	else if ( IsDefined( perk_machine ) && IsDefined( perk_machine.origin ) )
	{
		sound_org = perk_machine.origin;
	}

	if ( IsDefined( sound_org ) )
	{
		PlaySoundAtPosition( "bottle_dispense3d", sound_org );
	}

	if ( IsDefined( packa_rollers ) )
	{
		packa_rollers PlaySound( "packa_weap_ready" );
	}
	else if ( IsDefined( trigger ) )
	{
		trigger PlaySound( "packa_weap_ready" );
	}

	if ( IsDefined( level._effect ) && IsDefined( level._effect["packapunch_fx"] ) )
	{
		fx_org = sound_org;
		if ( IsDefined( perk_machine ) && IsDefined( perk_machine.origin ) )
		{
			fx_org = perk_machine.origin;
		}
		if ( IsDefined( fx_org ) )
		{
			PlayFX( level._effect["packapunch_fx"], fx_org );
		}
	}
}

bz_pap_is_match_locked()
{
	if ( IsDefined( level.intermission ) && level.intermission )
	{
		return true;
	}
	if ( IsDefined( level.gauntlet_stage_cleared ) && level.gauntlet_stage_cleared )
	{
		return true;
	}
	if ( IsDefined( level.gauntlet_stage_clearing ) && level.gauntlet_stage_clearing )
	{
		return true;
	}
	return false;
}

// Synchronous hook called from stock Der Riese vending_upgrade() right BEFORE
// the stock zombie_include_weapons[*_upgraded] check.
// Returns true when this console interaction was consumed (Double PaP, scripted
// Tier 1 bz_* PaP, deny, or debounce), or false to fall through to stock PaP.
bz_pap_try_native_console_upgrade( trigger, player, current_weapon, perk_machine, packa_rollers )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) || !IsPlayer( player ) )
	{
		return false;
	}
	if ( bz_pap_is_match_locked() || !IsAlive( player ) || bz_pap_player_is_downed( player ) )
	{
		return true;
	}

	if ( IsDefined( trigger ) )
	{
		level.bz_native_pap_trigger = trigger;
	}

	bz_pap_ensure_player_tables( player );

	weap = bz_pap_get_weapon_safe( player, current_weapon );
	if ( weap == "" )
	{
		return false;
	}

	// Per-player debounce prevents holding Use from double-triggering Tier 1 -> Tier 2 or deny spam.
	now = GetTime();
	if ( IsDefined( player.bz_pap_console_next_ms ) && now < Int( player.bz_pap_console_next_ms ) )
	{
		return true;
	}

	has_native_upgrade = bz_pap_has_native_upgrade_entry( weap );
	is_papped = bz_pap_is_weapon_papped( player, weap );

	// Case A: Base stock native-upgradable weapon -> fall straight through to 100% stock Der Riese PaP.
	if ( has_native_upgrade && !is_papped )
	{
		// A8/S12: Capture base weapon and its Mule Kick slot index before stock takes the gun
		// so bz_pap_on_native_weapon_taken() reinserts the upgraded weapon at its original slot
		// without overwriting intervening weapon swaps/acquisitions made while in the rollers.
		player.bz_native_pap_pending_base = weap;
		player.bz_native_pap_pending_upgrade = bz_pap_resolve_native_upgrade( weap );
		player.bz_native_pap_pending_index = -1;
		if ( IsDefined( player.bz_primary_weapon_order ) )
		{
			for ( si = 0; si < player.bz_primary_weapon_order.size; si++ )
			{
				if ( IsDefined( player.bz_primary_weapon_order[si] ) && bz_normalize_id( player.bz_primary_weapon_order[si] ) == weap )
				{
					player.bz_native_pap_pending_index = si;
					break;
				}
			}
		}
		return false;
	}

	// Case D: Already Double Pack-a-Punched weapon -> play deny sound and consume cleanly.
	if ( bz_state_is_weapon_double_pap( player, weap ) )
	{
		player.bz_pap_console_next_ms = now + 750;
		bz_pap_play_console_deny( trigger );
		bz_pap_update_native_prompt_hud( player );
		return true;
	}

	// Case B: Already PaP'd weapon (native *_upgraded OR scripted Tier 1) -> Double Pack-a-Punch.
	if ( is_papped )
	{
		player.bz_pap_console_next_ms = now + 750;
		dpap_cost = bz_get_pap_upgrade_price( "double_pap" );
		res = maps\_bz_state::bz_try_buy_pap_upgrade( player, "double_pap", weap, true );
		if ( !IsDefined( res ) || !res.ok )
		{
			bz_pap_play_console_deny( trigger );
			return true;
		}

		if ( IsDefined( res.cost ) && Int( res.cost ) > 0 && IsDefined( player.old_score ) )
		{
			bz_pap_set_score_hud( player );
		}

		bz_pap_play_console_upgrade_fx( trigger, perk_machine, packa_rollers );
		bz_pap_apply_double_pap_effect( player, weap, "native" );
		bz_stations_sync_player_ui(
			player,
			"Purchased Double Pack-a-Punch (-" + dpap_cost + " pts)"
		);
		bz_pap_update_native_prompt_hud( player );
		return true;
	}

	// Case C: Un-upgraded scripted-PaP primary weapon (e.g. bz_* cloned primaries or any held
	// primary lacking a native *_upgraded asset) -> scripted Tier 1 PaP inside native console.
	if ( bz_pap_is_held_primary( player, weap ) )
	{
		player.bz_pap_console_next_ms = now + 750;
		spap_cost = bz_pap_get_single_pap_price();
		score = maps\_bz_state::bz_state_get_score_safe( player );
		if ( score < spap_cost )
		{
			bz_pap_play_console_deny( trigger );
			return true;
		}

		player.score = score - spap_cost;
		if ( IsDefined( player.old_score ) )
		{
			bz_pap_set_score_hud( player );
		}

		bz_pap_play_console_upgrade_fx( trigger, perk_machine, packa_rollers );
		bz_pap_apply_single_pap_with_source( player, weap, "native" );
		bz_stations_sync_player_ui(
			player,
			"Purchased Pack-a-Punch (-" + spap_cost + " pts)"
		);
		bz_pap_update_native_prompt_hud( player );
		return true;
	}

	// Non-primary / utility weapon (perk bottle, grenade, etc.): let stock continue cleanly.
	return false;
}

// Synchronous post-pickup hook called from stock Der Riese wait_for_player_to_take()
// right after GiveMaxAmmo / GiveWeapon so reserve ammo & HUD refresh immediately.
bz_pap_on_native_weapon_taken( player, weapon_name )
{
	if ( !bz_pap_enabled() || !bz_pap_ensure_player_tables( player ) )
	{
		return;
	}

	weap = bz_pap_get_weapon_safe( player, weapon_name );
	if ( weap == "" )
	{
		return;
	}

	// A8/S12: Restore Mule Kick acquisition slot in-place when stock Der Riese console returns
	// the upgraded weapon while preserving any intervening swaps/acquisitions to other guns.
	if ( IsDefined( player.bz_native_pap_pending_base ) && player.bz_native_pap_pending_base != "" )
	{
		pending_base = player.bz_native_pap_pending_base;
		pending_upg = "";
		if ( IsDefined( player.bz_native_pap_pending_upgrade ) )
		{
			pending_upg = player.bz_native_pap_pending_upgrade;
		}
		pending_idx = -1;
		if ( IsDefined( player.bz_native_pap_pending_index ) )
		{
			pending_idx = Int( player.bz_native_pap_pending_index );
		}
		if ( ( pending_upg == "" || pending_upg == weap ) && IsDefined( player.bz_primary_weapon_order ) )
		{
			cur_order = player.bz_primary_weapon_order;
			// Replace pending_base in-place if still present; otherwise remove any duplicate of
			// weap and insert weap at pending_idx within the current acquisition order.
			replaced = false;
			cleaned = [];
			for ( oi = 0; oi < cur_order.size; oi++ )
			{
				entry_w = cur_order[oi];
				if ( !IsDefined( entry_w ) )
				{
					continue;
				}
				norm_e = bz_normalize_id( entry_w );
				if ( norm_e == pending_base )
				{
					cleaned[cleaned.size] = weap;
					replaced = true;
				}
				else if ( norm_e != weap )
				{
					cleaned[cleaned.size] = entry_w;
				}
			}
			if ( replaced )
			{
				player.bz_primary_weapon_order = cleaned;
			}
			else if ( pending_idx >= 0 )
			{
				insert_at = pending_idx;
				if ( insert_at > cleaned.size )
				{
					insert_at = cleaned.size;
				}
				new_order = [];
				for ( ni = 0; ni < insert_at; ni++ )
				{
					new_order[new_order.size] = cleaned[ni];
				}
				new_order[new_order.size] = weap;
				for ( ni = insert_at; ni < cleaned.size; ni++ )
				{
					new_order[new_order.size] = cleaned[ni];
				}
				player.bz_primary_weapon_order = new_order;
			}
		}
		player.bz_native_pap_pending_base = undefined;
		player.bz_native_pap_pending_upgrade = undefined;
		player.bz_native_pap_pending_index = undefined;
	}

	bz_pap_apply_reserve_ammo( player, weap );
	bz_pap_update_hud( player );
	bz_pap_update_native_prompt_hud( player );
	bz_stations_sync_player_ui( player, undefined );
}

// ---------------------------------------------------------------------------
// PaP Melee Helpers (PaP Knife 3x & PaP Bowie Knife 1-Hit Kill Regular)
// ---------------------------------------------------------------------------

bz_pap_is_regular_zombie( zombie )
{
	if ( !IsDefined( zombie ) )
	{
		return false;
	}
	if ( IsDefined( zombie.isdog ) && zombie.isdog )
	{
		return false;
	}
	if ( IsDefined( zombie.is_boss ) && zombie.is_boss )
	{
		return false;
	}
	if ( IsDefined( zombie.bz_is_boss ) && zombie.bz_is_boss )
	{
		return false;
	}
	if ( IsDefined( zombie.bz_is_special ) && zombie.bz_is_special )
	{
		return false;
	}
	if ( IsDefined( zombie.animname ) )
	{
		an = bz_normalize_id( zombie.animname );
		if ( an == "zombie_dog" || an == "dog" || IsSubStr( an, "boss" ) || IsSubStr( an, "dog" ) )
		{
			return false;
		}
	}
	if ( IsDefined( zombie.classname ) )
	{
		cn = bz_normalize_id( zombie.classname );
		if ( IsSubStr( cn, "boss" ) || IsSubStr( cn, "dog" ) )
		{
			return false;
		}
	}
	return true;
}

bz_pap_is_bowie_melee( player, weapon_name )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	weap = bz_normalize_id( weapon_name );
	if ( weap != "" && IsSubStr( weap, "bowie" ) )
	{
		return true;
	}
	if ( maps\_bz_stations::bz_stations_player_has_bowie( player ) )
	{
		return true;
	}
	if ( bz_state_has_pap_upgrade( player, "pap_bowie", "" ) )
	{
		return true;
	}
	return false;
}

bz_pap_apply_melee_upgrade( player, upgrade_id )
{
	if ( !bz_pap_enabled() || !bz_pap_ensure_player_tables( player ) )
	{
		return false;
	}

	id = bz_normalize_id( upgrade_id );
	effect = "";
	if ( id == "pap_knife" )
	{
		player.bz_pap_knife = true;
		effect = "3x_melee";
	}
	else if ( id == "pap_bowie" )
	{
		player.bz_pap_bowie = true;
		player.bz_owns_bowie = true;
		player.bz_has_bowie = true;
		SetDvar( "perk_altMeleeDamage", 1000 );
		if ( bz_state_get_melee_slot( player ) != "war_club" )
		{
			player.bz_melee_slot = "bowie";
			player SetPerk( "specialty_altmelee" );
			player.has_altmelee = true;
		}
		effect = "bowie_instant_kill";
	}
	else
	{
		return false;
	}

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "upgrade", id );
	fields[2] = bz_log_kv( "effect", effect );
	bz_log_emit( "PAP_MELEE_UPGRADE", bz_log_join( fields ) );

	bz_pap_update_hud( player );
	return true;
}

// ---------------------------------------------------------------------------
// PaP Cluster Grenade (Round-Scaled Primary + 4 Staggered Mini-Clusters)
// ---------------------------------------------------------------------------

bz_pap_is_frag_grenade( weapon_name )
{
	norm = bz_normalize_id( weapon_name );
	if ( norm == "" )
	{
		return true;
	}
	if ( IsSubStr( norm, "monkey" ) || IsSubStr( norm, "molotov" ) || IsSubStr( norm, "betty" ) )
	{
		return false;
	}
	if ( norm == "stielhandgranate" || norm == "fraggrenade" || norm == "frag_grenade" || norm == "bz_pap_cluster_grenade" )
	{
		return true;
	}
	if ( IsSubStr( norm, "frag" ) || IsSubStr( norm, "stielhandgranate" ) || IsSubStr( norm, "pap_cluster" ) )
	{
		return true;
	}
	return false;
}

bz_pap_get_current_round()
{
	if ( IsDefined( level.round_number ) && Int( level.round_number ) > 0 )
	{
		return Int( level.round_number );
	}
	if ( IsDefined( level.bz_pap_round ) && Int( level.bz_pap_round ) > 0 )
	{
		return Int( level.bz_pap_round );
	}
	if ( IsDefined( level.bz_current_round ) && Int( level.bz_current_round ) > 0 )
	{
		return Int( level.bz_current_round );
	}
	return 1;
}

bz_pap_get_round_zombie_health( round_num )
{
	if ( IsDefined( level.zombie_health ) && Int( level.zombie_health ) > 0 )
	{
		return Int( level.zombie_health );
	}
	return maps\_bz_rules::bz_estimate_round_zombie_health( round_num );
}

bz_pap_apply_cluster_upgrade( player )
{
	if ( !bz_pap_enabled() || !bz_pap_ensure_player_tables( player ) )
	{
		return false;
	}

	player.bz_pap_cluster = true;
	// Swap stock offhand frag to custom 3D PaP Cluster Grenade when held (preserving clip count)
	if ( player HasWeapon( "stielhandgranate" ) && !player HasWeapon( "bz_pap_cluster_grenade" ) )
	{
		prev_clip = Int( player GetWeaponAmmoClip( "stielhandgranate" ) );
		if ( prev_clip < 1 )
		{
			prev_clip = 4;
		}
		player TakeWeapon( "stielhandgranate" );
		bz_grenadier_forget_pool( player, "frag" );
		player GiveWeapon( "bz_pap_cluster_grenade" );
		player SetWeaponAmmoClip( "bz_pap_cluster_grenade", prev_clip );
	}
	bz_pap_ensure_player_watchers( player );

	max_nades = maps\_bz_state::bz_state_get_max_grenades( player );
	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "max_grenades", max_nades );
	bz_log_emit( "PAP_CLUSTER_UPGRADE", bz_log_join( fields ) );

	bz_pap_update_hud( player );
	return true;
}

bz_pap_resolve_cluster_fx()
{
	if ( IsDefined( level._effect ) )
	{
		if ( IsDefined( level._effect["betty_explode"] ) )
		{
			return level._effect["betty_explode"];
		}
		if ( IsDefined( level._effect["molotov_exp"] ) )
		{
			return level._effect["molotov_exp"];
		}
		if ( IsDefined( level._effect["powerup_grabbed_wave"] ) )
		{
			return level._effect["powerup_grabbed_wave"];
		}
	}
	if ( IsDefined( level.bz_elem_new_fx ) && IsDefined( level.bz_elem_new_fx["misc/fx_exp_raygun_impact"] ) )
	{
		return level.bz_elem_new_fx["misc/fx_exp_raygun_impact"];
	}
	return undefined;
}

// self_radius: how far the thrower's own capped damage reaches. ring (Grenadier, a grenade spec):
// damage is the stock bonus, and everything this grenade's stock blast covers or hit is left out.
bz_pap_apply_radial_blast( player, center, radius, damage, self_cap_damage, self_immune, self_radius, ring )
{
	hits = 0;
	trace_origin = ( center[0], center[1], center[2] + 16 );
	enemies = GetAiSpeciesArray( "axis", "all" );
	if ( IsDefined( enemies ) )
	{
		for ( i = 0; i < enemies.size; i++ )
		{
			enemy = enemies[i];
			if ( !IsDefined( enemy ) || !IsAlive( enemy ) || !IsDefined( enemy.origin ) )
			{
				continue;
			}
			if ( maps\_bz_hooks::bz_is_spawning_dog( enemy ) )
			{
				continue;
			}
			dist = Distance( enemy.origin, center );
			if ( dist <= radius )
			{
				if ( dist > 24.0 )
				{
					target_pt = ( enemy.origin[0], enemy.origin[1], enemy.origin[2] + 36 );
					tr = BulletTrace( trace_origin, target_pt, false, enemy );
					if ( IsDefined( tr ) && IsDefined( tr["fraction"] ) && tr["fraction"] < 0.95 )
					{
						continue;
					}
				}
				// The engine measures to the body, so a stock blast can hit a little past its radius.
				if ( IsDefined( ring ) && dist <= ring.radius + 128 &&
					( bz_grenadier_spend_hit( enemy, player, ring.pool ) || dist <= ring.radius ) )
				{
					continue;
				}
				final_dmg = maps\_bz_elem_new::bz_elem_new_apply_status_damage_mult( enemy, damage, "MOD_GRENADE_SPLASH", "stielhandgranate", player, center );
				if ( IsDefined( ring ) )
				{
					final_dmg = bz_calc_grenadier_ring_damage( ring.edge_damage, final_dmg );
				}
				enemy.bz_in_damage_dispatch = true;
				enemy.bz_damage_dispatch_time = GetTime();
				enemy DoDamage( final_dmg, center, player );
				hits++;
			}
		}
	}

	// Self-damage check: Blast Shield immunity respected; non-immune self-damage is capped.
	if ( !self_immune && IsDefined( player ) && IsAlive( player ) && IsDefined( player.origin ) && self_cap_damage > 0 )
	{
		pdist = Distance( player.origin, center );
		if ( pdist <= self_radius )
		{
			falloff = 1.0 - ( pdist / ( self_radius + 1.0 ) );
			if ( falloff < 0.25 )
			{
				falloff = 0.25;
			}
			self_dmg = Int( self_cap_damage * falloff );
			if ( self_dmg > 0 )
			{
				player DoDamage( self_dmg, center, player );
			}
		}
	}

	return hits;
}

// Synchronous/testable detonation seam (zero endon() inside; called from child grenade tracker).
bz_pap_detonate_cluster( player, origin, weapon_name )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) || !IsDefined( origin ) )
	{
		return undefined;
	}

	bz_pap_ensure_player_tables( player );

	round_num = bz_pap_get_current_round();
	zombie_hp = bz_pap_get_round_zombie_health( round_num );
	spec = maps\_bz_rules::bz_calc_cluster_grenade_damage( round_num, zombie_hp, bz_grenadier_has( player ) );

	active_class = maps\_bz_state::bz_state_get_class( player );
	primary_radius = spec.primary_radius;
	mini_radius = spec.mini_radius;

	has_blast_shield = bz_state_has_apex( player, "blast_shield" );
	self_immune = maps\_bz_rules::bz_is_self_damage_immune( has_blast_shield, active_class, "explosive" );

	total_hits = bz_pap_apply_radial_blast( player, origin, primary_radius, spec.primary_damage, 40, self_immune, spec.primary_self_radius );

	// 4 staggered secondary mini-clusters around detonation origin (zero extra FX assets)
	ox = origin[0];
	oy = origin[1];
	oz = origin[2];
	spread = 72;

	offsets = [];
	offsets[0] = ( ox + spread, oy + spread, oz + 8 );
	offsets[1] = ( ox - spread, oy + spread, oz + 8 );
	offsets[2] = ( ox - spread, oy - spread, oz + 8 );
	offsets[3] = ( ox + spread, oy - spread, oz + 8 );

	count = spec.mini_count;
	if ( count > offsets.size )
	{
		count = offsets.size;
	}

	cluster_fx = bz_pap_resolve_cluster_fx();
	orig_trace = ( ox, oy, oz + 16 );
	for ( i = 0; i < count; i++ )
	{
		m_pos = offsets[i];
		mtr = BulletTrace( orig_trace, m_pos, false, player );
		if ( IsDefined( mtr ) && IsDefined( mtr["fraction"] ) && mtr["fraction"] < 1.0 )
		{
			sfrac = mtr["fraction"] - 0.12;
			if ( sfrac < 0.0 )
			{
				sfrac = 0.0;
			}
			m_pos = (
				orig_trace[0] + ( ( m_pos[0] - orig_trace[0] ) * sfrac ),
				orig_trace[1] + ( ( m_pos[1] - orig_trace[1] ) * sfrac ),
				orig_trace[2] + ( ( m_pos[2] - orig_trace[2] ) * sfrac )
			);
		}
		// Spawn non-solid 3D submunition canister arcing outward to m_pos, deleting cleanly on blast (0 FX!)
		sub_ent = Spawn( "script_model", orig_trace );
		if ( IsDefined( sub_ent ) )
		{
			sub_ent SetModel( "bz_pap_cluster_sub" );
			sub_ent SetContents( 0 );
			sub_ent NotSolid();
			sub_ent MoveTo( m_pos, 0.12 );
		}
		wait( 0.12 );
		if ( IsDefined( sub_ent ) )
		{
			sub_ent Delete();
		}
		if ( !IsDefined( player ) )
		{
			break;
		}
		if ( IsDefined( cluster_fx ) )
		{
			PlayFX( cluster_fx, m_pos );
		}
		PlaySoundAtPosition( "grenade_explode_default", m_pos );
		Earthquake( 0.20, 0.20, m_pos, 160 );
		total_hits = total_hits + bz_pap_apply_radial_blast( player, m_pos, mini_radius, spec.mini_damage, 12, self_immune, spec.mini_self_radius );
	}

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "round", round_num );
	fields[2] = bz_log_kv( "primary_dmg", spec.primary_damage );
	fields[3] = bz_log_kv( "mini_dmg", spec.mini_damage );
	fields[4] = bz_log_kv( "mini_count", count );
	fields[5] = bz_log_kv( "primary_radius", primary_radius );
	fields[6] = bz_log_kv( "mini_radius", mini_radius );
	fields[7] = bz_log_kv( "hits", total_hits );
	fields[8] = bz_log_kv( "self_immune", maps\_bz_hooks::bz_bool_int( self_immune ) );
	bz_log_emit( "PAP_CLUSTER_DETONATE", bz_log_join( fields ) );

	res = SpawnStruct();
	res.round = round_num;
	res.primary_damage = spec.primary_damage;
	res.mini_damage = spec.mini_damage;
	res.mini_count = count;
	res.primary_radius = primary_radius;
	res.mini_radius = mini_radius;
	res.hits = total_hits;
	res.self_immune = self_immune;
	return res;
}

// ---------------------------------------------------------------------------
// Grenadier Apex Perk (#133)
// Weapon files clamp a grenade clip to its stock size and the blast radius is a weapon-file value,
// so the doubled capacity is a script-held reserve that feeds the clip, and the second radius is a
// scripted ring from r to 2r. Registered under the "perks" gate; lives here for the cluster grenade.
// ---------------------------------------------------------------------------

bz_grenade_spec( weapon )
{
	return maps\_bz_rules::bz_get_grenade_spec( weapon );
}

bz_grenadier_has( player )
{
	return IsDefined( player ) && IsPlayer( player ) && bz_state_has_apex( player, "grenadier" );
}

bz_grenadier_can_hold( player )
{
	return bz_grenadier_has( player ) && IsDefined( player.bz_grenade_totals ) && IsAlive( player ) &&
		!bz_pap_player_is_downed( player );
}

// Purchase and Gauntlet restore.
bz_grenadier_apply( player )
{
	if ( !IsDefined( player.bz_grenadier_watchers_started ) )
	{
		player.bz_grenadier_watchers_started = true;
		player thread bz_grenadier_monitor();
		player thread bz_grenadier_watch_throws();
		player thread bz_grenadier_watch_max_ammo();
	}
	bz_grenadier_fill( player, "apply" );
	maps\_bz_state::bz_state_fill_portal_charges( player );
}

bz_grenadier_fill( player, reason )
{
	bz_grenadier_reset( player );
	bz_grenadier_tick( player, reason );
}

bz_grenadier_reset( player )
{
	player.bz_grenade_totals = [];
	player.bz_grenade_reserve = [];
	player.bz_grenade_held = [];
}

bz_grenadier_forget_pool( player, pool_name )
{
	if ( IsDefined( player.bz_grenade_totals ) )
	{
		player.bz_grenade_totals[pool_name] = undefined;
		player.bz_grenade_reserve[pool_name] = undefined;
	}
}

// Held grenade pools keyed by name. GetWeaponsList() is used because HasWeapon() throws for
// weapons a map never precached.
bz_grenadier_pools( player )
{
	pools = [];
	list = player GetWeaponsList();
	for ( i = 0; i < list.size; i++ )
	{
		spec = bz_grenade_spec( list[i] );
		if ( !IsDefined( spec ) )
		{
			continue;
		}
		if ( !IsDefined( pools[spec.pool] ) )
		{
			pool = SpawnStruct();
			pool.name = spec.pool;
			pool.clip = spec.clip;
			pool.cap = spec.cap;
			pool.total = 0;
			if ( IsDefined( player.bz_grenade_reserve[spec.pool] ) )
			{
				pool.total = player.bz_grenade_reserve[spec.pool];
			}
			pool.weapons = [];
			pools[spec.pool] = pool;
		}
		pool = pools[spec.pool];
		pool.weapons[pool.weapons.size] = list[i];
		pool.total += player GetWeaponAmmoClip( list[i] );
	}
	return pools;
}

bz_grenadier_set_total( player, pool, total )
{
	left = total;
	for ( i = 0; i < pool.weapons.size; i++ )
	{
		give = left;
		if ( give > pool.clip )
		{
			give = pool.clip;
		}
		if ( player GetWeaponAmmoClip( pool.weapons[i] ) != give )
		{
			player SetWeaponAmmoClip( pool.weapons[i], give );
		}
		left -= player GetWeaponAmmoClip( pool.weapons[i] );
	}
	player.bz_grenade_reserve[pool.name] = left;
	player.bz_grenade_totals[pool.name] = total;
}

// Feeds clips from the reserve. A pool with no known total was just gained or reset: fill it. One
// that left GetWeaponsList() (an emptied grenade may) keeps its total, and only counts as gained again
// when it comes back with more than it left with.
bz_grenadier_tick( player, reason )
{
	if ( !bz_grenadier_can_hold( player ) )
	{
		return;
	}
	pools = bz_grenadier_pools( player );
	was_held = player.bz_grenade_held;
	player.bz_grenade_held = [];
	keys = GetArrayKeys( pools );
	for ( i = 0; i < keys.size; i++ )
	{
		pool = pools[keys[i]];
		player.bz_grenade_held[pool.name] = true;
		known = player.bz_grenade_totals[pool.name];
		if ( IsDefined( known ) && ( IsDefined( was_held[pool.name] ) || pool.total <= known ) )
		{
			total = pool.total;
			if ( total > pool.cap )
			{
				total = pool.cap;
			}
			bz_grenadier_set_total( player, pool, total );
		}
		else
		{
			bz_grenadier_set_total( player, pool, pool.cap );
			bz_grenadier_log_refill( player, pool, reason );
		}
	}
}

bz_grenadier_log_refill( player, pool, reason )
{
	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "pool", pool.name );
	fields[2] = bz_log_kv( "total", player.bz_grenade_totals[pool.name] );
	fields[3] = bz_log_kv( "cap", pool.cap );
	fields[4] = bz_log_kv( "reason", reason );
	bz_log_emit( "GRENADIER_REFILL", bz_log_join( fields ) );
}

// Stock award_grenades_for_survivors() has already reset the frag clip this frame, so the refill
// counts from the last monitored total (0 for frags stock just handed out): exactly half the doubled
// capacity.
bz_grenadier_on_round_start( round_num )
{
	players = GetPlayers();
	for ( p = 0; p < players.size; p++ )
	{
		player = players[p];
		if ( !bz_grenadier_can_hold( player ) )
		{
			continue;
		}
		pools = bz_grenadier_pools( player );
		keys = GetArrayKeys( pools );
		for ( i = 0; i < keys.size; i++ )
		{
			pool = pools[keys[i]];
			known = 0;
			if ( IsDefined( player.bz_grenade_totals[pool.name] ) )
			{
				known = player.bz_grenade_totals[pool.name];
			}
			bz_grenadier_set_total( player, pool, maps\_bz_rules::bz_calc_grenade_refill( known, pool.cap ) );
			bz_grenadier_log_refill( player, pool, "round" );
		}
	}
}

bz_grenadier_on_wall_buy( player, weapon_name, origin, is_ammo )
{
	spec = bz_grenade_spec( weapon_name );
	if ( !IsDefined( spec ) || !bz_grenadier_can_hold( player ) )
	{
		return;
	}
	bz_grenadier_forget_pool( player, spec.pool );
	bz_grenadier_tick( player, "wall_buy" );
}

bz_grenadier_on_player_downed( player )
{
	if ( IsDefined( player.bz_grenade_totals ) )
	{
		bz_grenadier_reset( player );
	}
}

bz_grenadier_monitor()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.1 );
		bz_grenadier_tick( self, "pickup" );
	}
}

bz_grenadier_watch_max_ammo()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "zmb_max_ammo" );
		wait( 0.05 );
		bz_grenadier_fill( self, "max_ammo" );
	}
}

bz_grenadier_watch_throws()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "grenade_fire", grenade, weapon_name );
		bz_grenadier_on_throw( self, grenade, weapon_name );
	}
}

bz_grenadier_on_throw( player, grenade, weapon_name )
{
	spec = bz_grenade_spec( weapon_name );
	if ( IsDefined( grenade ) && IsDefined( spec ) && bz_grenadier_has( player ) )
	{
		player thread bz_grenadier_track_grenade( grenade, weapon_name, spec );
	}
}

bz_grenadier_track_grenade( grenade, weapon_name, spec )
{
	self endon( "disconnect" );
	level endon( "end_game" );

	last_origin = self.origin;
	while ( IsDefined( grenade ) )
	{
		last_origin = grenade.origin;
		wait( 0.05 );
	}
	bz_grenadier_detonate( self, last_origin, weapon_name, spec );
}

// Outer ring, r to 2r. The stock blast (doubled in bz_grenadier_on_actor_damage) owns everything
// inside r and any zombie it hit past r.
bz_grenadier_detonate( player, origin, weapon_name, spec )
{
	if ( !bz_grenadier_has( player ) )
	{
		return 0;
	}
	// Der Riese's bonus is randomintrange( 100, 500 ). The other maps call randomint( 100, 500 ),
	// which only reads the 100.
	roll = RandomInt( 100 );
	if ( bz_get_map_name() == "nazi_zombie_factory" )
	{
		roll = RandomIntRange( 100, 500 );
	}
	bonus = bz_pap_get_current_round() + roll;
	hits = bz_pap_apply_radial_blast( player, origin, spec.ring_radius, bonus, 0, true, 0, spec );

	direct_hits = 0;
	direct_bonus = 0;
	if ( IsDefined( player.bz_grenadier_direct_hits ) )
	{
		direct_hits = player.bz_grenadier_direct_hits;
		direct_bonus = player.bz_grenadier_direct_bonus;
	}
	player.bz_grenadier_direct_hits = 0;
	player.bz_grenadier_direct_bonus = 0;

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "weapon", weapon_name );
	fields[2] = bz_log_kv( "radius", spec.radius );
	fields[3] = bz_log_kv( "ring_radius", spec.ring_radius );
	fields[4] = bz_log_kv( "ring_hits", hits );
	fields[5] = bz_log_kv( "ring_damage", bz_calc_grenadier_ring_damage( spec.edge_damage, bonus ) );
	fields[6] = bz_log_kv( "direct_hits", direct_hits );
	fields[7] = bz_log_kv( "direct_bonus", direct_bonus );
	bz_log_emit( "GRENADIER_BLAST", bz_log_join( fields ) );
	return hits;
}

// Doubles the whole hit on a zombie that survived it (Class and status multipliers included).
bz_grenadier_on_actor_damage( zombie, ctx )
{
	mod = bz_normalize_id( ctx.mod );
	if ( mod != "mod_grenade" && mod != "mod_grenade_splash" )
	{
		return;
	}
	spec = bz_grenade_spec( ctx.weapon );
	if ( !IsDefined( zombie ) || !IsDefined( zombie.bz_stock_dealt ) || !IsDefined( spec ) )
	{
		return;
	}
	player = ctx.attacker;
	if ( !bz_grenadier_has( player ) )
	{
		return;
	}
	ctx.double_stock_dealt = zombie.bz_stock_dealt;

	if ( !IsDefined( zombie.bz_grenadier_hits ) )
	{
		zombie.bz_grenadier_hits = [];
	}
	key = bz_grenadier_hit_key( player, spec.pool );
	hits = bz_grenadier_fresh_hits( zombie, key, 0 );
	hits[hits.size] = GetTime();
	zombie.bz_grenadier_hits[key] = hits;

	if ( !IsDefined( player.bz_grenadier_direct_hits ) )
	{
		player.bz_grenadier_direct_hits = 0;
		player.bz_grenadier_direct_bonus = 0;
	}
	player.bz_grenadier_direct_hits++;
	player.bz_grenadier_direct_bonus += zombie.bz_stock_dealt;
}

// The damage callback does not name the grenade, so each stock hit is one entry per owner and pool,
// and the ring of one grenade spends one entry. The next grenade's ring then pays as normal.
bz_grenadier_hit_key( player, pool_name )
{
	num = player GetEntityNumber();
	return pool_name + "_" + num;
}

// Hits from the last 250 ms, oldest first, without the first `skip`.
bz_grenadier_fresh_hits( zombie, key, skip )
{
	fresh = [];
	hits = zombie.bz_grenadier_hits[key];
	if ( !IsDefined( hits ) )
	{
		return fresh;
	}
	for ( i = 0; i < hits.size; i++ )
	{
		if ( GetTime() - hits[i] > 250 )
		{
			continue;
		}
		if ( skip > 0 )
		{
			skip--;
			continue;
		}
		fresh[fresh.size] = hits[i];
	}
	return fresh;
}

bz_grenadier_spend_hit( zombie, player, pool_name )
{
	if ( !IsDefined( zombie.bz_grenadier_hits ) )
	{
		return false;
	}
	key = bz_grenadier_hit_key( player, pool_name );
	hits = bz_grenadier_fresh_hits( zombie, key, 0 );
	if ( hits.size == 0 )
	{
		return false;
	}
	zombie.bz_grenadier_hits[key] = bz_grenadier_fresh_hits( zombie, key, 1 );
	return true;
}

// ---------------------------------------------------------------------------
// Top-Right ASCII PaP HUD Badge (Zero Leaks on Disconnect / End Game)
// ---------------------------------------------------------------------------

bz_pap_format_hud_text( player, weapon_name )
{
	if ( !IsDefined( player ) )
	{
		return "";
	}

	weap = bz_pap_get_weapon_safe( player, weapon_name );
	parts = [];

	// Mutually exclusive with Double-PaP "II" diamond badge (y=68): emit "PAP I" text only for single PaP.
	if ( weap != "" )
	{
		if ( !bz_state_is_weapon_double_pap( player, weap ) && bz_pap_is_scripted_single_pap( player, weap ) )
		{
			parts[parts.size] = "PAP I";
		}
	}

	if ( bz_state_has_pap_upgrade( player, "pap_knife", "" ) )
	{
		parts[parts.size] = "KNIFE+";
	}
	if ( bz_state_has_pap_upgrade( player, "pap_bowie", "" ) )
	{
		parts[parts.size] = "BOWIE+";
	}
	if ( bz_state_has_pap_upgrade( player, "pap_cluster", "" ) )
	{
		parts[parts.size] = "CLUSTER";
	}

	if ( parts.size == 0 )
	{
		return "";
	}

	out = parts[0];
	for ( i = 1; i < parts.size; i++ )
	{
		out = out + " | " + parts[i];
	}
	return out;
}

bz_pap_track_hud_elem( hud )
{
	if ( !IsDefined( hud ) )
	{
		return;
	}
	if ( !IsDefined( level.bz_pap_hud_elems ) )
	{
		level.bz_pap_hud_elems = [];
	}
	level.bz_pap_hud_elems[level.bz_pap_hud_elems.size] = hud;
}

bz_pap_update_hud( player )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) )
	{
		return;
	}

	// 1. Brushed-steel #ffdc82 Double-PaP "II" Diamond icon at x=-12, y=bz_get_hud_lane_y(68)
	cur_weap = bz_pap_get_weapon_safe( player, "" );
	is_dpap = cur_weap != "" && bz_state_is_weapon_double_pap( player, cur_weap );
	if ( is_dpap )
	{
		if ( !IsDefined( player.bz_pap2_icon_hud ) )
		{
			icon = NewClientHudElem( player );
			icon.alignX = "right";
			icon.alignY = "top";
			icon.horzAlign = "right";
			icon.vertAlign = "top";
			icon.x = -12;
			icon.y = bz_get_hud_lane_y( 68 );
			icon.foreground = true;
			icon.sort = 6;
			icon.hidewheninmenu = true;
			icon.alpha = 0.95;
			icon SetShader( "bz_icon_pap2_badge", 28, 28 );
			player.bz_pap2_icon_hud = icon;
			bz_pap_track_hud_elem( icon );
		}
		player.bz_pap2_icon_hud.alpha = 0.95;
		player.bz_pap2_badge_visible = true;
	}
	else
	{
		if ( IsDefined( player.bz_pap2_icon_hud ) )
		{
			player.bz_pap2_icon_hud.alpha = 0;
		}
		player.bz_pap2_badge_visible = false;
	}

	// 2. UPGRADES lane at y=bz_get_hud_lane_y(14) (PAP I / KNIFE+ / BOWIE+ / CLUSTER)
	text = bz_pap_format_hud_text( player, "" );
	if ( text == "" )
	{
		if ( IsDefined( player.bz_pap_hud ) )
		{
			player.bz_pap_hud.alpha = 0;
			player.bz_pap_hud_text = "";
		}
		return;
	}

	if ( !IsDefined( player.bz_pap_hud ) )
	{
		hud = NewClientHudElem( player );
		hud.alignX = "right";
		hud.alignY = "top";
		hud.horzAlign = "right";
		hud.vertAlign = "top";
		hud.x = -12;
		hud.y = bz_get_hud_lane_y( 14 );
		hud.foreground = true;
		hud.sort = 6;
		hud.hidewheninmenu = true;
		hud.fontScale = 1.25;
		hud.color = ( 0.95, 0.80, 0.35 );
		hud.alpha = 0.9;
		player.bz_pap_hud = hud;
		bz_pap_track_hud_elem( hud );
	}

	player.bz_pap_hud.alpha = 0.9;
	if ( !IsDefined( player.bz_pap_hud_text ) || player.bz_pap_hud_text != text )
	{
		player.bz_pap_hud SetText( text );
		player.bz_pap_hud_text = text;
	}
}

bz_pap_untrack_hud_elem( hud )
{
	if ( !IsDefined( hud ) || !IsDefined( level.bz_pap_hud_elems ) )
	{
		return;
	}
	for ( i = 0; i < level.bz_pap_hud_elems.size; i++ )
	{
		if ( IsDefined( level.bz_pap_hud_elems[i] ) && level.bz_pap_hud_elems[i] == hud )
		{
			level.bz_pap_hud_elems[i] = undefined;
		}
	}
}

// ---------------------------------------------------------------------------
// Co-op-Safe Per-Player Native Der Riese PaP Proximity Prompt HUD
// Never mutates the shared trigger hint string for teammates.
// ---------------------------------------------------------------------------

bz_pap_is_native_console_unlocked()
{
	if ( IsDefined( level.bz_native_pap_unlocked ) && level.bz_native_pap_unlocked )
	{
		return true;
	}
	if ( IsDefined( level.flag ) && IsDefined( level.flag["Pack_A_Punch_on"] ) && level.flag["Pack_A_Punch_on"] )
	{
		level.bz_native_pap_unlocked = true;
		return true;
	}
	return false;
}

bz_pap_get_native_console_origin()
{
	if ( IsDefined( level.bz_native_pap_trigger ) && IsDefined( level.bz_native_pap_trigger.origin ) )
	{
		return level.bz_native_pap_trigger.origin;
	}

	trigs = GetEntArray( "zombie_vending_upgrade", "targetname" );
	if ( IsDefined( trigs ) && trigs.size > 0 && IsDefined( trigs[0] ) && IsDefined( trigs[0].origin ) )
	{
		level.bz_native_pap_trigger = trigs[0];
		return trigs[0].origin;
	}

	return ( -61, 577, 153 );
}

bz_pap_format_native_prompt_text( player, weapon_name )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) )
	{
		return "";
	}
	if ( bz_get_map_name() != "nazi_zombie_factory" )
	{
		return "";
	}
	if ( !bz_pap_is_native_console_unlocked() )
	{
		return "";
	}

	weap = bz_pap_get_weapon_safe( player, weapon_name );
	if ( weap == "" )
	{
		return "";
	}

	if ( bz_state_is_weapon_double_pap( player, weap ) )
	{
		return "Weapon Already Double Pack-a-Punched (PAP II)";
	}

	if ( bz_pap_is_weapon_papped( player, weap ) )
	{
		dpap_cost = bz_get_pap_upgrade_price( "double_pap" );
		return "Press [{+activate}] for Double Pack-a-Punch [Cost: " + dpap_cost + "]";
	}

	if ( bz_pap_has_native_upgrade_entry( weap ) )
	{
		return "";
	}

	if ( bz_pap_is_held_primary( player, weap ) )
	{
		spap_cost = bz_pap_get_single_pap_price();
		return "Press [{+activate}] for Pack-a-Punch [Cost: " + spap_cost + "]";
	}

	return "";
}

bz_pap_player_is_downed( player )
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

bz_pap_is_native_console_busy()
{
	trig = level.bz_native_pap_trigger;
	if ( !IsDefined( trig ) )
	{
		trigs = GetEntArray( "zombie_vending_upgrade", "targetname" );
		if ( IsDefined( trigs ) && trigs.size > 0 && IsDefined( trigs[0] ) )
		{
			level.bz_native_pap_trigger = trigs[0];
			trig = trigs[0];
		}
	}
	if ( !IsDefined( trig ) )
	{
		return false;
	}
	if ( IsDefined( trig.bz_pap_stock_busy ) && trig.bz_pap_stock_busy )
	{
		return true;
	}
	if ( IsDefined( trig.bz_pap_busy ) && trig.bz_pap_busy )
	{
		return true;
	}
	if ( IsDefined( trig.pack_player ) )
	{
		return true;
	}
	return false;
}

bz_pap_hide_native_prompt_hud( player )
{
	if ( !IsDefined( player ) || !IsDefined( player.bz_pap_prompt_hud ) )
	{
		return;
	}
	player.bz_pap_prompt_hud.alpha = 0;
	player.bz_pap_prompt_text = "";
}

bz_pap_update_native_prompt_hud( player )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) )
	{
		bz_pap_hide_native_prompt_hud( player );
		return;
	}
	if ( bz_get_map_name() != "nazi_zombie_factory" )
	{
		bz_pap_hide_native_prompt_hud( player );
		return;
	}
	if ( !IsAlive( player ) || bz_pap_player_is_downed( player ) || bz_pap_is_match_locked() || !IsDefined( player.origin ) || !bz_pap_is_native_console_unlocked() || bz_pap_is_native_console_busy() )
	{
		bz_pap_hide_native_prompt_hud( player );
		return;
	}

	console_org = bz_pap_get_native_console_origin();
	dz = player.origin[2] - console_org[2];
	if ( dz < 0 )
	{
		dz = 0 - dz;
	}
	dist = Distance( player.origin, console_org );
	if ( dz > 96 || dist > 110.0 )
	{
		bz_pap_hide_native_prompt_hud( player );
		return;
	}

	text = bz_pap_format_native_prompt_text( player, "" );
	if ( text == "" )
	{
		bz_pap_hide_native_prompt_hud( player );
		return;
	}

	if ( !IsDefined( player.bz_pap_prompt_hud ) )
	{
		hud = NewClientHudElem( player );
		hud.alignX = "center";
		hud.alignY = "bottom";
		hud.horzAlign = "center";
		hud.vertAlign = "bottom";
		hud.x = 0;
		hud.y = -112;
		hud.fontScale = 1.45;
		hud.color = ( 1.0, 0.86, 0.35 );
		hud.alpha = 0;
		hud.sort = 11;
		hud.hidewheninmenu = true;
		hud.archived = false;
		player.bz_pap_prompt_hud = hud;
		player.bz_pap_prompt_text = "";
		bz_pap_track_hud_elem( hud );
	}

	if ( !IsDefined( player.bz_pap_prompt_text ) || player.bz_pap_prompt_text != text )
	{
		player.bz_pap_prompt_hud SetText( text );
		player.bz_pap_prompt_text = text;
	}
	player.bz_pap_prompt_hud.alpha = 1;
}

bz_pap_destroy_player_hud( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}

	destroyed = false;
	if ( IsDefined( player.bz_pap2_icon_hud ) )
	{
		icon = player.bz_pap2_icon_hud;
		player.bz_pap2_icon_hud = undefined;
		bz_pap_untrack_hud_elem( icon );
		icon Destroy();
		destroyed = true;
	}
	player.bz_pap2_badge_visible = false;

	if ( IsDefined( player.bz_pap_hud ) )
	{
		hud = player.bz_pap_hud;
		player.bz_pap_hud = undefined;
		bz_pap_untrack_hud_elem( hud );
		hud Destroy();
		destroyed = true;
	}
	player.bz_pap_hud_text = undefined;

	if ( IsDefined( player.bz_pap_prompt_hud ) )
	{
		phud = player.bz_pap_prompt_hud;
		player.bz_pap_prompt_hud = undefined;
		bz_pap_untrack_hud_elem( phud );
		phud Destroy();
		destroyed = true;
	}
	player.bz_pap_prompt_text = undefined;
	return destroyed;
}

bz_pap_destroy_all_huds()
{
	players = GetPlayers();
	if ( IsDefined( players ) )
	{
		for ( i = 0; i < players.size; i++ )
		{
			if ( IsDefined( players[i] ) )
			{
				bz_pap_destroy_player_hud( players[i] );
			}
		}
	}

	if ( IsDefined( level.bz_pap_hud_elems ) )
	{
		for ( i = 0; i < level.bz_pap_hud_elems.size; i++ )
		{
			elem = level.bz_pap_hud_elems[i];
			if ( IsDefined( elem ) )
			{
				elem Destroy();
			}
		}
		level.bz_pap_hud_elems = [];
	}
}

// ---------------------------------------------------------------------------
// Dedicated Child Watcher Threads (All endon/waittill Isolated Here)
// ---------------------------------------------------------------------------

bz_pap_ensure_player_watchers( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	if ( IsDefined( player.bz_pap_watchers_started ) && player.bz_pap_watchers_started )
	{
		return;
	}
	player.bz_pap_watchers_started = true;

	player thread bz_pap_watch_grenade_throws();
	player thread bz_pap_watch_melee_visuals();
	player thread bz_pap_watch_weapon_switch();
	player thread bz_pap_watch_max_ammo();
	player thread bz_pap_watch_overflow_reserve();
	player thread bz_pap_watch_player_disconnect();
	if ( bz_get_map_name() == "nazi_zombie_factory" )
	{
		player thread bz_pap_watch_native_console_prompt();
	}
}

bz_pap_drain_overflow_reserve( player )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) || !IsDefined( player.bz_overflow_reserve ) )
	{
		return 0;
	}
	if ( !IsAlive( player ) || bz_pap_player_is_downed( player ) )
	{
		return 0;
	}

	primaries = player GetWeaponsListPrimaries();
	if ( !IsDefined( primaries ) || primaries.size == 0 )
	{
		return 0;
	}

	transferred = 0;
	for ( i = 0; i < primaries.size; i++ )
	{
		w = primaries[i];
		norm_w = bz_normalize_id( w );
		if ( norm_w == "" || !IsDefined( player.bz_overflow_reserve[norm_w] ) )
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
	return transferred;
}

bz_pap_watch_overflow_reserve()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.15 );
		if ( bz_pap_enabled() && GetDvarInt( "bz_perks_enabled" ) != 1 )
		{
			bz_pap_drain_overflow_reserve( self );
		}
	}
}

bz_pap_watch_native_unlock()
{
	level endon( "end_game" );

	if ( bz_pap_is_native_console_unlocked() )
	{
		return;
	}

	level waittill( "Pack_A_Punch_on" );
	level.bz_native_pap_unlocked = true;
}

bz_pap_watch_native_console_prompt()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.15 );
		if ( !bz_pap_enabled() )
		{
			bz_pap_hide_native_prompt_hud( self );
			continue;
		}
		bz_pap_update_native_prompt_hud( self );
	}
}

bz_pap_resolve_melee_viewmodel( player )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) )
	{
		return "";
	}
	slot = bz_state_get_melee_slot( player );
	if ( slot == "war_club" )
	{
		return "";
	}
	if ( ( slot == "bowie" || player HasPerk( "specialty_altmelee" ) ) && bz_state_has_pap_upgrade( player, "pap_bowie", "" ) )
	{
		return "bz_pap_bowie";
	}
	if ( slot != "bowie" && !player HasPerk( "specialty_altmelee" ) && bz_state_has_pap_upgrade( player, "pap_knife", "" ) )
	{
		return "bz_pap_knife";
	}
	return "";
}

bz_pap_restore_melee_viewmodel( swap_weap, prev_weap )
{
	self endon( "disconnect" );
	level endon( "end_game" );

	wait( 0.38 );
	if ( !IsDefined( self ) )
	{
		return;
	}
	if ( self HasWeapon( swap_weap ) )
	{
		cur = self GetCurrentWeapon();
		if ( IsDefined( prev_weap ) && prev_weap != "" && prev_weap != "none" && prev_weap != swap_weap && prev_weap != "bz_war_club" && prev_weap != "bz_war_club_pap" && prev_weap != "bz_portal_grenade" && self HasWeapon( prev_weap ) )
		{
			if ( !IsDefined( cur ) || cur == swap_weap )
			{
				self SwitchToWeapon( prev_weap );
			}
		}
		self TakeWeapon( swap_weap );
	}
	self.bz_pap_melee_swinging = false;
}

bz_pap_trigger_melee_viewmodel( player )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) || !IsAlive( player ) || bz_pap_player_is_downed( player ) )
	{
		return "";
	}
	swap_weap = bz_pap_resolve_melee_viewmodel( player );
	if ( swap_weap == "" )
	{
		return "";
	}
	now = GetTime();
	if ( IsDefined( player.bz_pap_melee_last_ms ) && ( now - Int( player.bz_pap_melee_last_ms ) ) < 600 )
	{
		return "";
	}
	if ( IsDefined( player.bz_pap_melee_swinging ) && player.bz_pap_melee_swinging )
	{
		return "";
	}
	player.bz_pap_melee_last_ms = now;
	player.bz_pap_melee_swinging = true;
	prev_weap = player GetCurrentWeapon();
	if ( !player HasWeapon( swap_weap ) )
	{
		player GiveWeapon( swap_weap );
	}
	player SetWeaponAmmoClip( swap_weap, 1 );
	player SetWeaponAmmoStock( swap_weap, 0 );
	player SwitchToWeapon( swap_weap );
	player thread bz_pap_restore_melee_viewmodel( swap_weap, prev_weap );
	return swap_weap;
}

bz_pap_watch_melee_visuals()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	was_pressed = false;
	for ( ;; )
	{
		wait( 0.05 );
		if ( !bz_pap_enabled() || !IsAlive( self ) || bz_pap_player_is_downed( self ) )
		{
			was_pressed = false;
			continue;
		}
		pressed = self MeleeButtonPressed();
		if ( pressed && !was_pressed )
		{
			bz_pap_trigger_melee_viewmodel( self );
		}
		was_pressed = pressed;
	}
}

bz_pap_watch_grenade_throws()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "grenade_fire", grenade, weapon_name );
		if ( !bz_pap_enabled() )
		{
			continue;
		}
		if ( !bz_state_has_pap_upgrade( self, "pap_cluster", "" ) )
		{
			continue;
		}
		if ( !bz_pap_is_frag_grenade( weapon_name ) )
		{
			continue;
		}
		if ( IsDefined( grenade ) )
		{
			self thread bz_pap_track_cluster_grenade( grenade, weapon_name );
		}
	}
}

bz_pap_track_cluster_grenade( grenade, weapon_name )
{
	self endon( "disconnect" );
	level endon( "end_game" );

	last_origin = self.origin;
	if ( IsDefined( grenade ) && IsDefined( grenade.origin ) )
	{
		last_origin = grenade.origin;
	}

	while ( IsDefined( grenade ) )
	{
		if ( IsDefined( grenade.origin ) )
		{
			last_origin = grenade.origin;
		}
		wait( 0.05 );
	}

	bz_pap_detonate_cluster( self, last_origin, weapon_name );
}

bz_pap_prune_unheld_weapons( player )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) || !IsAlive( player ) || bz_pap_player_is_downed( player ) )
	{
		return 0;
	}
	if ( IsDefined( player.sessionstate ) && player.sessionstate == "spectator" )
	{
		return 0;
	}
	if ( bz_pap_is_native_console_busy() )
	{
		return 0;
	}

	primaries = player GetWeaponsListPrimaries();
	if ( !IsDefined( primaries ) || primaries.size == 0 )
	{
		return 0;
	}

	held = [];
	for ( i = 0; i < primaries.size; i++ )
	{
		w = bz_normalize_id( primaries[i] );
		if ( w != "" && w != "none" )
		{
			held[w] = true;
		}
	}

	pruned = 0;
	if ( IsDefined( player.bz_pap_weapons ) )
	{
		keys = GetArrayKeys( player.bz_pap_weapons );
		for ( i = 0; i < keys.size; i++ )
		{
			k = keys[i];
			if ( IsDefined( player.bz_pap_weapons[k] ) && player.bz_pap_weapons[k] && !IsDefined( held[k] ) )
			{
				player.bz_pap_weapons[k] = false;
				pruned++;
			}
		}
	}
	if ( IsDefined( player.bz_single_pap_weapons ) )
	{
		keys = GetArrayKeys( player.bz_single_pap_weapons );
		for ( i = 0; i < keys.size; i++ )
		{
			k = keys[i];
			if ( IsDefined( player.bz_single_pap_weapons[k] ) && player.bz_single_pap_weapons[k] && !IsDefined( held[k] ) )
			{
				player.bz_single_pap_weapons[k] = false;
				pruned++;
			}
		}
	}
	if ( IsDefined( player.bz_double_pap_weapons ) )
	{
		keys = GetArrayKeys( player.bz_double_pap_weapons );
		for ( i = 0; i < keys.size; i++ )
		{
			k = keys[i];
			// The Double PaP table is keyed by base name. A held Tier II variant still owns that upgrade.
			if ( IsDefined( player.bz_double_pap_weapons[k] ) && player.bz_double_pap_weapons[k] &&
				!IsDefined( held[k] ) && !IsDefined( held[k + "_pap2"] ) )
			{
				player.bz_double_pap_weapons[k] = false;
				pruned++;
			}
		}
	}
	if ( IsDefined( player.bz_pap_target_stock ) )
	{
		keys = GetArrayKeys( player.bz_pap_target_stock );
		for ( i = 0; i < keys.size; i++ )
		{
			k = keys[i];
			if ( !IsDefined( held[k] ) )
			{
				player.bz_pap_target_stock[k] = undefined;
			}
		}
	}
	if ( IsDefined( player.bz_overflow_reserve ) )
	{
		keys = GetArrayKeys( player.bz_overflow_reserve );
		for ( i = 0; i < keys.size; i++ )
		{
			k = keys[i];
			if ( !IsDefined( held[k] ) )
			{
				player.bz_overflow_reserve[k] = 0;
			}
		}
	}
	return pruned;
}

bz_pap_watch_weapon_switch()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "weapon_change" );
		if ( bz_pap_enabled() )
		{
			bz_pap_prune_unheld_weapons( self );
			bz_pap_update_hud( self );
			if ( bz_get_map_name() == "nazi_zombie_factory" )
			{
				bz_pap_update_native_prompt_hud( self );
			}
		}
	}
}

bz_pap_watch_max_ammo()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "zmb_max_ammo" );
		wait( 0.05 );
		if ( bz_pap_enabled() )
		{
			bz_pap_refresh_double_pap_ammo( self );
		}
	}
}

bz_pap_watch_player_disconnect()
{
	level endon( "end_game" );
	self waittill( "disconnect" );
	bz_pap_destroy_player_hud( self );
}

// ---------------------------------------------------------------------------
// Lifecycle & Damage Hooks (Synchronous - Zero endon() Allowed Here)
// ---------------------------------------------------------------------------

bz_pap_on_init()
{
	if ( !bz_pap_enabled() )
	{
		return;
	}
	if ( !IsDefined( level.bz_pap_hud_elems ) )
	{
		level.bz_pap_hud_elems = [];
	}
	if ( bz_get_map_name() == "nazi_zombie_factory" )
	{
		if ( !IsDefined( level.bz_pap_unlock_watcher_started ) || !level.bz_pap_unlock_watcher_started )
		{
			level.bz_pap_unlock_watcher_started = true;
			level thread bz_pap_watch_native_unlock();
		}
	}
}

bz_pap_on_player_connect( player )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) )
	{
		return;
	}
	bz_pap_ensure_player_tables( player );
	bz_pap_ensure_player_watchers( player );
	bz_pap_update_hud( player );
}

bz_pap_on_player_spawned( player )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) )
	{
		return;
	}
	bz_pap_ensure_player_tables( player );
	bz_pap_ensure_player_watchers( player );
	bz_pap_update_hud( player );
}

bz_pap_on_player_downed( player )
{
	if ( !bz_pap_enabled() || !IsDefined( player ) )
	{
		return;
	}
	// Strictly preserve Tier 1 PaP, Double PaP, PaP Knife, PaP Bowie, and PaP Cluster across downs.
	bz_pap_ensure_player_tables( player );
	bz_pap_hide_native_prompt_hud( player );
	bz_pap_update_hud( player );
}

bz_pap_on_round_start( round_num )
{
	if ( !bz_pap_enabled() )
	{
		return;
	}
	if ( IsDefined( round_num ) && Int( round_num ) > 0 )
	{
		level.bz_pap_round = Int( round_num );
	}
}

bz_pap_on_end_game()
{
	if ( !bz_pap_enabled() )
	{
		return;
	}
	bz_pap_destroy_all_huds();
}

bz_pap_on_item_purchased( ctx )
{
	if ( !bz_pap_enabled() || !IsDefined( ctx ) || !IsDefined( ctx.player ) )
	{
		return;
	}

	cat = bz_normalize_id( ctx.category );
	item_id = bz_normalize_id( ctx.item_id );
	player = ctx.player;
	weap = bz_pap_get_weapon_safe( player, ctx.weapon_name );

	if ( cat == "pap" )
	{
		if ( item_id == "single_pap" )
		{
			bz_pap_apply_single_pap( player, weap );
			return;
		}
		if ( item_id == "double_pap" )
		{
			bz_pap_apply_double_pap( player, weap );
			return;
		}
		if ( item_id == "pap_knife" || item_id == "pap_bowie" )
		{
			bz_pap_apply_melee_upgrade( player, item_id );
			return;
		}
		if ( item_id == "pap_cluster" )
		{
			bz_pap_apply_cluster_upgrade( player );
			return;
		}
	}
	else if ( cat == "apex" && item_id == "double_ammo" )
	{
		// Keep Double PaP reserve ammo composed to 3.0x when Double Ammo is purchased afterward.
		bz_pap_refresh_double_pap_ammo( player );
	}
}

bz_pap_on_actor_damage( zombie, ctx )
{
	if ( !bz_pap_enabled() || !IsDefined( ctx ) )
	{
		return;
	}

	attacker = ctx.attacker;
	if ( !IsDefined( attacker ) || !IsPlayer( attacker ) )
	{
		return;
	}

	mod = bz_normalize_id( ctx.mod );

	// Melee path: PaP Knife (3x) and PaP Bowie Knife (1-hit kill regular zombies any round, 3x boss/dogs)
	// Defers cleanly when the player currently has the Phase 2 War Club equipped in their melee slot.
	if ( mod == "mod_melee" )
	{
		if ( attacker HasPerk( "specialty_altmelee" ) || ( IsDefined( attacker.has_altmelee ) && attacker.has_altmelee ) )
		{
			maps\_bz_state::bz_state_sync_bowie_ownership( attacker, true );
			if ( bz_state_get_melee_slot( attacker ) == "war_club" )
			{
				attacker.bz_melee_slot = "bowie";
			}
		}

		if ( bz_state_get_melee_slot( attacker ) == "war_club" )
		{
			return;
		}

		has_pap_knife = bz_state_has_pap_upgrade( attacker, "pap_knife", "" );
		has_pap_bowie = bz_state_has_pap_upgrade( attacker, "pap_bowie", "" );
		if ( !has_pap_knife && !has_pap_bowie )
		{
			return;
		}

		is_bowie = bz_pap_is_bowie_melee( attacker, ctx.weapon );
		is_regular = bz_pap_is_regular_zombie( zombie );

		zhp = 0;
		if ( IsDefined( zombie ) && IsDefined( zombie.health ) && Int( zombie.health ) > 0 )
		{
			zhp = Int( zombie.health );
		}

		if ( is_bowie && has_pap_bowie )
		{
			if ( is_regular )
			{
				ctx.instant_kill = true;
				if ( zhp > 0 )
				{
					ctx.bonus_damage = ctx.bonus_damage + zhp;
				}
				return;
			}
			// Boss or special (e.g. Hellhound): 3x melee damage via rules engine
			calc_boss = bz_calc_melee_damage( ctx.base_damage, zhp, has_pap_knife, has_pap_bowie, true, false );
			if ( IsDefined( ctx.base_damage ) && Int( ctx.base_damage ) > 0 )
			{
				ctx.damage_mult = ctx.damage_mult * ( ( calc_boss * 1.0 ) / Int( ctx.base_damage ) );
			}
			else
			{
				ctx.damage_mult = ctx.damage_mult * 3.0;
			}
			return;
		}

		// Standard knife with PaP Knife (3x melee damage; Bowie without pap_bowie stays unupgraded)
		if ( !is_bowie && has_pap_knife )
		{
			calc_knife = bz_calc_melee_damage( ctx.base_damage, zhp, true, false, false, is_regular );
			if ( IsDefined( ctx.base_damage ) && Int( ctx.base_damage ) > 0 )
			{
				ctx.damage_mult = ctx.damage_mult * ( ( calc_knife * 1.0 ) / Int( ctx.base_damage ) );
			}
			else
			{
				ctx.damage_mult = ctx.damage_mult * 3.0;
			}
		}
		return;
	}

	if ( mod == "mod_unknown" || mod == "mod_grenade" || mod == "mod_grenade_splash" || mod == "mod_falling" || mod == "mod_trigger_hurt" )
	{
		return;
	}

	weap = bz_pap_get_weapon_safe( attacker, ctx.weapon );
	if ( weap == "" )
	{
		return;
	}

	// Scripted Tier 1 PaP grants +100% bullet damage on maps/weapons lacking native *_upgraded assets.
	if ( bz_pap_is_scripted_single_pap( attacker, weap ) )
	{
		ctx.damage_mult = ctx.damage_mult * 2.0;
	}

	// Double Pack-a-Punch grants +75% bullet damage (strictly independent of Elemental Weapons).
	if ( bz_state_is_weapon_double_pap( attacker, weap ) )
	{
		dpap_mult = bz_pap_double_damage_mult();
		ctx.damage_mult = ctx.damage_mult * dpap_mult;
	}
}

// ---------------------------------------------------------------------------
// Local Forwarding Helpers (Reduce WaW 1.7 Compiler Precache Entries)
// ---------------------------------------------------------------------------

bz_get_map_name()
{
	return maps\_bz_hooks::bz_get_map_name();
}

bz_pap_enabled()
{
	return maps\_bz_hooks::bz_pap_enabled();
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

bz_strip_pap_suffix( weapon_name )
{
	return maps\_bz_rules::bz_strip_pap_suffix( weapon_name );
}

bz_state_has_pap_upgrade( player, upgrade_id, weapon_name )
{
	return maps\_bz_state::bz_state_has_pap_upgrade( player, upgrade_id, weapon_name );
}

bz_state_is_weapon_double_pap( player, weapon_name )
{
	return maps\_bz_state::bz_state_is_weapon_double_pap( player, weapon_name );
}

bz_state_has_apex( player, apex_id )
{
	return maps\_bz_state::bz_state_has_apex( player, apex_id );
}

bz_get_player_label( player )
{
	return maps\_bz_hooks::bz_get_player_label( player );
}

bz_state_get_melee_slot( player )
{
	return maps\_bz_state::bz_state_get_melee_slot( player );
}

bz_stations_sync_player_ui( player, feedback )
{
	maps\_bz_stations::bz_stations_sync_player_ui( player, feedback );
}

bz_get_pap_upgrade_price( upgrade_id )
{
	return maps\_bz_rules::bz_get_pap_upgrade_price( upgrade_id );
}

bz_calc_grenadier_ring_damage( edge_damage, stock_bonus )
{
	return maps\_bz_rules::bz_calc_grenadier_ring_damage( edge_damage, stock_bonus );
}

bz_is_infinite_single_item_weapon( weapon_name )
{
	return maps\_bz_rules::bz_is_infinite_single_item_weapon( weapon_name );
}

bz_calc_reserve_ammo_mult( has_double_ammo, is_double_pap )
{
	return maps\_bz_rules::bz_calc_reserve_ammo_mult( has_double_ammo, is_double_pap );
}

bz_get_custom_pap_variant( weapon_name, tier )
{
	return maps\_bz_rules::bz_get_custom_pap_variant( weapon_name, tier );
}

bz_get_hud_lane_y( base_y )
{
	return maps\_bz_hooks::bz_get_hud_lane_y( base_y );
}

bz_calc_melee_damage( base_damage, zombie_health, has_pap_knife, has_pap_bowie, is_bowie, is_regular )
{
	return maps\_bz_rules::bz_calc_melee_damage( base_damage, zombie_health, has_pap_knife, has_pap_bowie, is_bowie, is_regular );
}

bz_pap_double_damage_mult()
{
	return maps\_bz_rules::bz_calc_bullet_damage_mult( false, false, false, true, "", false, false );
}

bz_pap_set_score_hud( player )
{
	player maps\_zombiemode_score::set_player_score_hud();
}

// Local function pointers used by the gated live selftests.
bz_pap_get_selftest_api()
{
	api = SpawnStruct();
	api.bz_pap_detonate_cluster = ::bz_pap_detonate_cluster;
	api.bz_pap_has_native_upgrade_entry = ::bz_pap_has_native_upgrade_entry;
	api.bz_pap_is_weapon_papped = ::bz_pap_is_weapon_papped;
	api.bz_pap_on_native_weapon_taken = ::bz_pap_on_native_weapon_taken;
	api.bz_pap_try_native_console_upgrade = ::bz_pap_try_native_console_upgrade;
	api.bz_pap_update_native_prompt_hud = ::bz_pap_update_native_prompt_hud;
	return api;
}
