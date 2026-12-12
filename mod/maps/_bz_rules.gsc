// Pure-logic Base Zombies Rules & Economy Engine (Call of Duty: WaW 1.7).
//
// Single source of truth for Phase 1 canonical IDs, pricing, prerequisites,
// ASCII display names, and deterministic combat/economy stacking math across:
//   - 9 Standard Perks (juggernog, speed_cola, double_tap, quick_revive, staminup, mule_kick, ap,
//     lightweight, brawler)
//   - Perk Tier 2 upgrades (2x the Standard Perk price, requires matching Standard Perk)
//   - 6 Apex Perks (10,000 pts each)
//   - 4 Classes (7,000 pts each, permanent until swapped, never lost on down)
//   - Pack-a-Punch Expansion (5,000 pts each for double_pap and pap_cluster)
//   - Melee Slot wall buys (Bowie Knife, War Club, Blade Boomerang) and the Portal Grenade (ADR-0011)
//
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach; no endon;
// zero level or player runtime state side effects).

bz_normalize_id( raw_id )
{
	if ( !IsDefined( raw_id ) )
	{
		return "";
	}

	str = "" + raw_id;
	if ( str == "" )
	{
		return "";
	}

	return tolower( str );
}

bz_array_contains_id( arr, target_id )
{
	norm = bz_normalize_id( target_id );
	if ( norm == "" )
	{
		return false;
	}

	for ( i = 0; i < arr.size; i++ )
	{
		if ( arr[i] == norm )
		{
			return true;
		}
	}

	return false;
}

// ---------------------------------------------------------------------------
// Canonical Catalog IDs
// ---------------------------------------------------------------------------

bz_get_standard_perk_ids()
{
	ids = [];
	ids[0] = "juggernog";
	ids[1] = "speed_cola";
	ids[2] = "double_tap";
	ids[3] = "quick_revive";
	ids[4] = "staminup";
	ids[5] = "mule_kick";
	ids[6] = "ap";
	ids[7] = "lightweight";
	ids[8] = "brawler";
	return ids;
}

bz_get_perk_t2_ids()
{
	return bz_get_standard_perk_ids();
}

bz_get_apex_perk_ids()
{
	ids = [];
	ids[0] = "double_ammo";
	ids[1] = "lightweight_heavy";
	ids[2] = "second_chance";
	ids[3] = "blast_shield";
	ids[4] = "grenadier";
	ids[5] = "lucky";
	return ids;
}

bz_get_class_ids()
{
	ids = [];
	ids[0] = "medic";
	ids[1] = "titan";
	ids[2] = "assassin";
	ids[3] = "broker";
	return ids;
}

bz_get_pap_upgrade_ids()
{
	ids = [];
	ids[0] = "double_pap";
	ids[1] = "pap_cluster";
	return ids;
}

bz_get_element_weapon_ids()
{
	ids = [];
	ids[0] = "acid_sprayer";
	ids[1] = "cryo_cannon";
	ids[2] = "multi_crossbow";
	return ids;
}

// Melee Slot weapons and the Portal Grenade, all sold from wall buys (ADR-0011).
bz_get_special_gear_ids()
{
	ids = [];
	ids[0] = "equip_bowie";
	ids[1] = "war_club";
	ids[2] = "blade_boomerang";
	ids[3] = "portal_grenade";
	return ids;
}

// The Melee Slot holds one weapon at a time: knife (default), bowie, war_club or boomerang.
// Each gear id that fills the slot maps to the slot it fills ("" for gear outside the slot).
bz_get_melee_slot_for_gear( item_id )
{
	id = bz_normalize_id( item_id );
	if ( id == "equip_bowie" )
	{
		return "bowie";
	}
	if ( id == "war_club" )
	{
		return "war_club";
	}
	if ( id == "blade_boomerang" )
	{
		return "boomerang";
	}
	return "";
}

// The four engine-native stock perks (stock machines on Verruckt, Shi No Numa and Der Riese).
// Every other Standard Perk in the catalog was added by this mod.
bz_is_stock_perk( perk_id )
{
	id = bz_normalize_id( perk_id );
	return id == "juggernog" || id == "speed_cola" || id == "double_tap" || id == "quick_revive";
}

// Gauntlet Roguelite Perk Machine pool: every mod-added Standard Perk, then every Apex Perk.
// Built from the catalog lists above, so a new perk joins the pool with its catalog entry alone.
bz_get_roguelite_perk_pool()
{
	pool = [];
	std_ids = bz_get_standard_perk_ids();
	for ( i = 0; i < std_ids.size; i++ )
	{
		if ( !bz_is_stock_perk( std_ids[i] ) )
		{
			pool[pool.size] = std_ids[i];
		}
	}
	apex_ids = bz_get_apex_perk_ids();
	for ( i = 0; i < apex_ids.size; i++ )
	{
		pool[pool.size] = apex_ids[i];
	}
	return pool;
}

// #394: the stock perk bottle a perk, Perk Tier 2 or Apex buy drinks (Zombie Gauntlet ADR-0004).
// Only Verruckt, Shi No Numa and Der Riese load the four stock bottles; every other map (Nacht has
// none) gets "" and keeps cha_ching and the blur. A stock perk drinks its own bottle. A mod perk
// drinks the stock bottle whose machine hue is nearest its own machine's paint
// (scripts/bz_vending_reskin.py; operator decision 2026-12-11):
//   perk               paint               bottle
//   staminup           orange              doubletap (amber)
//   mule_kick          green               sleight (Speed Cola green)
//   ap                 blue                revive (Quick Revive blue)
//   lightweight        cyan                revive
//   brawler            olive               doubletap
//   double_ammo        purple              revive
//   lightweight_heavy  navy                revive
//   second_chance      pink                jugg (Juggernog red)
//   blast_shield       steel blue-grey     revive
//   grenadier          brown               doubletap
//   lucky              yellow              doubletap
bz_get_perk_bottle( perk_id, map_name )
{
	m = tolower( "" + map_name );
	if ( !( m == "nazi_zombie_asylum" || m == "nazi_zombie_sumpf" || m == "nazi_zombie_factory" ) )
	{
		return "";
	}
	id = bz_normalize_id( perk_id );
	if ( id == "juggernog" || id == "second_chance" )
	{
		return "zombie_perk_bottle_jugg";
	}
	if ( id == "speed_cola" || id == "mule_kick" )
	{
		return "zombie_perk_bottle_sleight";
	}
	if ( id == "double_tap" || id == "staminup" || id == "brawler" || id == "grenadier" || id == "lucky" )
	{
		return "zombie_perk_bottle_doubletap";
	}
	if ( id == "quick_revive" || id == "ap" || id == "lightweight" || id == "double_ammo" ||
		id == "lightweight_heavy" || id == "blast_shield" )
	{
		return "zombie_perk_bottle_revive";
	}
	return "";
}

// ---------------------------------------------------------------------------
// Catalog Validation
// ---------------------------------------------------------------------------

bz_is_valid_standard_perk( perk_id )
{
	return bz_array_contains_id( bz_get_standard_perk_ids(), perk_id );
}

bz_is_valid_perk_t2( perk_id )
{
	return bz_array_contains_id( bz_get_perk_t2_ids(), perk_id );
}

bz_is_valid_apex_perk( apex_id )
{
	return bz_array_contains_id( bz_get_apex_perk_ids(), apex_id );
}

bz_is_valid_class( class_id )
{
	return bz_array_contains_id( bz_get_class_ids(), class_id );
}

// Carried-over Class IDs from older builds (ADR-0008, ADR-0009): Daredevil was renamed Assassin;
// any other retired or unknown Class loads as no Class.
bz_migrate_class_id( class_id )
{
	id = bz_normalize_id( class_id );
	if ( id == "daredevil" )
	{
		return "assassin";
	}
	if ( !bz_is_valid_class( id ) )
	{
		return "";
	}

	return id;
}

bz_is_valid_pap_upgrade( upgrade_id )
{
	return bz_array_contains_id( bz_get_pap_upgrade_ids(), upgrade_id );
}

bz_is_valid_element_weapon( item_id )
{
	return bz_array_contains_id( bz_get_element_weapon_ids(), item_id );
}

bz_is_valid_special_gear( item_id )
{
	return bz_array_contains_id( bz_get_special_gear_ids(), item_id );
}

// ---------------------------------------------------------------------------
// Pricing & Prerequisites
// ---------------------------------------------------------------------------

// Both the prompt and the debit use the same quote. Tier 2 doubles the already quoted Tier 1.
bz_station_price( base )
{
	if ( IsDefined( level.bz_price_pct ) && IsDefined( base ) )
	{
		return Int( base * level.bz_price_pct / 100 );
	}
	return base;
}

bz_get_standard_perk_price( perk_id )
{
	return bz_station_price( bz_base_perk_price( perk_id ) );
}

bz_base_perk_price( perk_id )
{
	id = bz_normalize_id( perk_id );
	if ( id == "juggernog" )
	{
		return 2500;
	}
	if ( id == "speed_cola" )
	{
		return 3000;
	}
	if ( id == "double_tap" )
	{
		return 2000;
	}
	if ( id == "quick_revive" )
	{
		return 1500;
	}
	if ( id == "staminup" )
	{
		return 2000;
	}
	if ( id == "mule_kick" )
	{
		return 4000;
	}
	if ( id == "ap" )
	{
		return 3000;
	}
	if ( id == "lightweight" )
	{
		return 2500;
	}
	if ( id == "brawler" )
	{
		return 2500;
	}

	return undefined;
}

bz_get_perk_t2_price( perk_id )
{
	if ( !bz_is_valid_perk_t2( perk_id ) )
	{
		return undefined;
	}

	return 2 * bz_get_standard_perk_price( perk_id );
}

bz_get_perk_t2_prereq( perk_id )
{
	if ( !bz_is_valid_perk_t2( perk_id ) )
	{
		return undefined;
	}

	return bz_normalize_id( perk_id );
}

bz_get_apex_perk_price( apex_id )
{
	if ( !bz_is_valid_apex_perk( apex_id ) )
	{
		return undefined;
	}

	return bz_station_price( 10000 );
}

bz_get_class_price( class_id )
{
	if ( !bz_is_valid_class( class_id ) )
	{
		return undefined;
	}

	return bz_station_price( 7000 );
}

bz_get_pap_upgrade_price( upgrade_id, wall_buy )
{
	id = bz_normalize_id( upgrade_id );
	if ( id == "double_pap" || id == "pap_cluster" )
	{
		if ( IsDefined( wall_buy ) && wall_buy )
		{
			return 5000;
		}
		return bz_station_price( 5000 );
	}

	return undefined;
}

bz_get_element_weapon_name( item_id )
{
	id = bz_normalize_id( item_id );
	if ( id == "acid_sprayer" )
	{
		return "bz_acid_sprayer";
	}
	if ( id == "cryo_cannon" )
	{
		return "bz_cryo_cannon";
	}
	if ( id == "multi_crossbow" )
	{
		return "bz_multi_crossbow";
	}

	return undefined;
}

bz_strip_pap_suffix( weapon_name )
{
	weap = bz_normalize_id( weapon_name );
	if ( weap.size > 5 )
	{
		tail = GetSubStr( weap, weap.size - 5, weap.size );
		if ( tail == "_pap1" || tail == "_pap2" )
		{
			return GetSubStr( weap, 0, weap.size - 5 );
		}
	}
	return weap;
}

bz_get_custom_pap_tier_from_weapon( weapon_name )
{
	weap = bz_normalize_id( weapon_name );
	if ( weap.size > 5 )
	{
		tail = GetSubStr( weap, weap.size - 5, weap.size );
		if ( tail == "_pap1" )
		{
			return 1;
		}
		if ( tail == "_pap2" )
		{
			return 2;
		}
	}
	return 0;
}

bz_get_custom_pap_variant( weapon_name, tier )
{
	base = bz_strip_pap_suffix( weapon_name );
	if ( base != "bz_acid_sprayer" && base != "bz_cryo_cannon" && base != "bz_multi_crossbow" )
	{
		return "";
	}
	if ( IsDefined( tier ) && Int( tier ) == 1 )
	{
		return base + "_pap1";
	}
	if ( IsDefined( tier ) && Int( tier ) == 2 )
	{
		return base + "_pap2";
	}
	return "";
}

bz_get_element_weapon_id_from_weapon( weapon_name )
{
	weap = bz_strip_pap_suffix( weapon_name );
	if ( weap == "bz_acid_sprayer" )
	{
		return "acid_sprayer";
	}
	if ( weap == "bz_cryo_cannon" )
	{
		return "cryo_cannon";
	}
	if ( weap == "bz_multi_crossbow" )
	{
		return "multi_crossbow";
	}

	return "";
}

bz_get_element_weapon_price( item_id )
{
	return bz_get_element_weapon_cost( item_id );
}

bz_get_element_weapon_cost( item_id )
{
	id = bz_normalize_id( item_id );
	// Elemental Weapons use the tuned 5,000-point cap.
	if ( id == "acid_sprayer" )
	{
		return 5000;
	}
	if ( id == "cryo_cannon" )
	{
		return 5000;
	}
	if ( id == "multi_crossbow" )
	{
		return 5000;
	}

	return undefined;
}

// Item-slot weapons that never hold reserve ammo: the Melee Slot swing/throw viewmodels and the
// Portal Grenade.
bz_is_infinite_single_item_weapon( weapon_name )
{
	weap = bz_strip_pap_suffix( weapon_name );
	return weap == "bz_blade_boomerang" || weap == "bz_portal_grenade" || weap == "bz_war_club";
}

bz_get_element_ammo_cost( item_id )
{
	id = bz_strip_pap_suffix( item_id );
	cost = bz_get_element_weapon_cost( id );
	if ( !IsDefined( cost ) )
	{
		return 0;
	}
	return Int( cost / 2 );
}

// Canonical 1x base reserve stock for the 3 cloned special primaries.
// Their weaponfiles set maxAmmo = 3 * base (360/288/108) so WaW 1.7's
// SetWeaponAmmoStock clamp allows full Double PaP (1.5x) + Double Ammo (2.0x) = 3.0x.
bz_get_element_base_reserve( weapon_name )
{
	weap = bz_strip_pap_suffix( weapon_name );
	if ( weap == "bz_acid_sprayer" )
	{
		return 120;
	}
	if ( weap == "bz_cryo_cannon" )
	{
		return 96;
	}
	if ( weap == "bz_multi_crossbow" )
	{
		return 36;
	}
	return 0;
}

// Canonical 1x base reserve stock for all 72 build-staged 3x maxAmmo stock primary weapons
// across Nacht, Verruckt, Shi No Numa, and Der Riese (ADR-0005).
bz_get_staged_stock_base_reserve( weapon_name )
{
	w = bz_normalize_id( weapon_name );
	if ( w == "zombie_thompson" || w == "thompson" || w == "ray_gun_upgraded" )
	{
		return 200;
	}
	if ( w == "zombie_thompson_upgraded" )
	{
		return 250;
	}
	if ( w == "zombie_mp40" || w == "zombie_mp40_upgraded" || w == "mp40" || w == "zombie_fg42" || w == "fg42_bipod" )
	{
		return 192;
	}
	if ( w == "zombie_fg42_upgraded" )
	{
		return 400;
	}
	if ( w == "zombie_stg44" || w == "stg44" || w == "zombie_bar_upgraded" )
	{
		return 180;
	}
	if ( w == "zombie_stg44_upgraded" || w == "m2_flamethrower_zombie" || w == "m2_flamethrower_zombie_upgraded" )
	{
		return 300;
	}
	if ( w == "zombie_colt" || w == "colt" || w == "walther" || w == "zombie_sw_357" || w == "zombie_sw_357_upgraded" || w == "sw_357" )
	{
		return 80;
	}
	if ( w == "zombie_colt_upgraded" )
	{
		return 40;
	}
	if ( w == "zombie_ppsh" || w == "ppsh" )
	{
		return 355;
	}
	if ( w == "zombie_ppsh_upgraded" )
	{
		return 700;
	}
	if ( w == "zombie_30cal" || w == "30cal_bipod" || w == "zombie_mg42" || w == "mg42_bipod" )
	{
		return 500;
	}
	if ( w == "zombie_30cal_upgraded" || w == "zombie_mg42_upgraded" )
	{
		return 750;
	}
	if ( w == "zombie_bar" || w == "bar" || w == "bar_bipod" )
	{
		return 140;
	}
	if ( w == "zombie_gewehr43" || w == "gewehr43" || w == "zombie_m1carbine" || w == "m1carbine" )
	{
		return 120;
	}
	if ( w == "zombie_gewehr43_upgraded" )
	{
		return 170;
	}
	if ( w == "zombie_m1carbine_upgraded" || w == "zombie_m1garand_upgraded" || w == "m1garand_gl_zombie_upgraded" )
	{
		return 150;
	}
	if ( w == "zombie_m1garand" || w == "m1garand" || w == "m1garand_gl" || w == "m1garand_gl_zombie" )
	{
		return 128;
	}
	if ( w == "zombie_kar98k" || w == "kar98k" || w == "kar98k_scoped_zombie" || w == "springfield" || w == "zombie_type99_rifle" || w == "type99_rifle_scoped_zombie" )
	{
		return 50;
	}
	if ( w == "zombie_kar98k_upgraded" || w == "zombie_type99_rifle_upgraded" || w == "zombie_shotgun" || w == "zombie_shotgun_upgraded" || w == "shotgun" || w == "zombie_doublebarrel" || w == "zombie_doublebarrel_upgraded" || w == "zombie_doublebarrel_sawed" || w == "doublebarrel" || w == "doublebarrel_sawed_grip" || w == "ptrs41_zombie" || w == "ptrs41_zombie_upgraded" )
	{
		return 60;
	}
	if ( w == "zombie_type100_smg" || w == "ray_gun" )
	{
		return 160;
	}
	if ( w == "zombie_type100_smg_upgraded" )
	{
		return 220;
	}
	if ( w == "tesla_gun" )
	{
		return 15;
	}
	if ( w == "tesla_gun_upgraded" || w == "panzerschrek_zombie_upgraded" )
	{
		return 30;
	}
	if ( w == "panzerschrek_zombie" )
	{
		return 20;
	}
	if ( w == "panzerschrek" )
	{
		return 4;
	}
	return 0;
}

// Resolves canonical 1x reserve stock cleanly for both 3x-staged mod.ff weapons
// (where engine_max == 3 * base_1x) and un-staged 1x weapons / offline test mocks.
bz_get_canonical_base_reserve( weapon_name, engine_max )
{
	w = bz_normalize_id( weapon_name );
	if ( w == "" || w == "none" || bz_is_infinite_single_item_weapon( w ) )
	{
		return 0;
	}

	elem_base = bz_get_element_base_reserve( w );
	if ( elem_base > 0 )
	{
		return elem_base;
	}

	emax = 0;
	if ( IsDefined( engine_max ) && Int( engine_max ) > 0 )
	{
		emax = Int( engine_max );
	}

	staged_base = bz_get_staged_stock_base_reserve( w );
	if ( staged_base > 0 )
	{
		if ( emax <= 0 || emax >= ( staged_base * 3 ) )
		{
			return staged_base;
		}
		return emax;
	}

	return emax;
}

bz_get_bowie_knife_price()
{
	return 3000;
}

bz_get_special_gear_price( item_id )
{
	id = bz_normalize_id( item_id );
	if ( id == "war_club" )
	{
		return 5000;
	}
	if ( id == "blade_boomerang" )
	{
		return 5000;
	}
	if ( id == "portal_grenade" )
	{
		// Portal Grenade uses the tuned 5,000-point cap.
		return 5000;
	}
	if ( id == "equip_bowie" )
	{
		return bz_get_bowie_knife_price();
	}

	return undefined;
}

bz_get_special_gear_prereq( item_id )
{
	id = bz_normalize_id( item_id );
	if ( id == "war_club" || id == "blade_boomerang" || id == "portal_grenade" || id == "equip_bowie" )
	{
		return "";
	}

	return undefined;
}

// ---------------------------------------------------------------------------
// ASCII Display Names & Structured Catalog Metadata
// ---------------------------------------------------------------------------

bz_get_item_display_name( category, item_id )
{
	cat = bz_normalize_id( category );
	id = bz_normalize_id( item_id );

	if ( cat == "perk" )
	{
		if ( id == "juggernog" )
		{
			return "Juggernog";
		}
		if ( id == "speed_cola" )
		{
			return "Speed Cola";
		}
		if ( id == "double_tap" )
		{
			return "Double Tap";
		}
		if ( id == "quick_revive" )
		{
			return "Quick Revive";
		}
		if ( id == "staminup" )
		{
			return "Stamin-Up";
		}
		if ( id == "mule_kick" )
		{
			return "Mule Kick";
		}
		if ( id == "ap" )
		{
			return "Armor Piercing";
		}
		if ( id == "lightweight" )
		{
			return "Lightweight";
		}
		if ( id == "brawler" )
		{
			return "Brawler";
		}
		return undefined;
	}

	if ( cat == "perk_t2" )
	{
		base_name = bz_get_item_display_name( "perk", id );
		if ( !IsDefined( base_name ) )
		{
			return undefined;
		}
		return base_name + " II";
	}

	if ( cat == "apex" )
	{
		if ( id == "double_ammo" )
		{
			return "Double Ammo";
		}
		if ( id == "lightweight_heavy" )
		{
			return "Lightweight Heavy";
		}
		if ( id == "second_chance" )
		{
			return "Second Chance";
		}
		if ( id == "blast_shield" )
		{
			return "Blast Shield";
		}
		if ( id == "grenadier" )
		{
			return "Grenadier";
		}
		if ( id == "lucky" )
		{
			return "Lucky";
		}
		return undefined;
	}

	if ( cat == "class" )
	{
		if ( id == "medic" )
		{
			return "Field Medic";
		}
		if ( id == "titan" )
		{
			return "Titan";
		}
		if ( id == "assassin" )
		{
			return "Assassin";
		}
		if ( id == "broker" )
		{
			return "Broker";
		}
		return undefined;
	}

	if ( cat == "pap" )
	{
		if ( id == "double_pap" )
		{
			return "Double Pack-a-Punch";
		}
		if ( id == "pap_cluster" )
		{
			return "PaP Cluster Grenade";
		}
		return undefined;
	}

	if ( cat == "element_weapon" || cat == "element_ammo" )
	{
		if ( id == "acid_sprayer" )
		{
			return "Acid Sprayer";
		}
		if ( id == "cryo_cannon" )
		{
			return "Cryo Cannon";
		}
		if ( id == "multi_crossbow" )
		{
			return "Multi-Crossbow";
		}
		return undefined;
	}

	if ( cat == "special_gear" )
	{
		if ( id == "war_club" )
		{
			return "War Club";
		}
		if ( id == "blade_boomerang" )
		{
			return "Blade Boomerang";
		}
		if ( id == "portal_grenade" )
		{
			return "Portal Grenade";
		}
		if ( id == "equip_bowie" )
		{
			return "Bowie Knife";
		}
		return undefined;
	}

	return undefined;
}

bz_get_item_info( category, item_id )
{
	cat = bz_normalize_id( category );
	id = bz_normalize_id( item_id );
	price = undefined;
	prereq = "";
	weap_name = "";

	if ( cat == "perk" )
	{
		price = bz_get_standard_perk_price( id );
	}
	else if ( cat == "perk_t2" )
	{
		price = bz_get_perk_t2_price( id );
		if ( IsDefined( price ) )
		{
			prereq = bz_get_perk_t2_prereq( id );
		}
	}
	else if ( cat == "apex" )
	{
		price = bz_get_apex_perk_price( id );
	}
	else if ( cat == "class" )
	{
		price = bz_get_class_price( id );
	}
	else if ( cat == "pap" )
	{
		price = bz_get_pap_upgrade_price( id );
		if ( id == "double_pap" )
		{
			prereq = "pap_weapon";
		}
	}
	else if ( cat == "element_weapon" )
	{
		price = bz_get_element_weapon_price( id );
		if ( IsDefined( price ) )
		{
			weap_name = bz_get_element_weapon_name( id );
		}
	}
	else if ( cat == "special_gear" )
	{
		price = bz_get_special_gear_price( id );
		if ( IsDefined( price ) )
		{
			prereq = bz_get_special_gear_prereq( id );
		}
	}

	if ( !IsDefined( price ) )
	{
		return undefined;
	}

	info = SpawnStruct();
	info.category = cat;
	info.id = id;
	info.display_name = bz_get_item_display_name( cat, id );
	info.price = price;
	info.prereq = prereq;
	info.weapon_name = weap_name;
	return info;
}

// ---------------------------------------------------------------------------
// Pure Gameplay Constants
// ---------------------------------------------------------------------------

// Lightweight II jump height as a multiple of the stock jump. THE tuning knob (#121): 5x is 5.0 here.
bz_get_lightweight_jump_mult()
{
	return 3.0;
}

// Stock WaW jump apex in units (stock dvar default; never read or written per map).
bz_get_stock_jump_rise()
{
	return 39.0;
}

bz_get_lightweight_jump_rise()
{
	return bz_get_stock_jump_rise() * bz_get_lightweight_jump_mult();
}

// ---------------------------------------------------------------------------
// Sprint-to-crouch Slide (#169): every player in Enhanced Mode and Zombie Gauntlet
// ---------------------------------------------------------------------------

// Flat speed (u/s, at move-speed scale 1.0) that counts as a sprint on the tick before the crouch.
// Measured on the rig (2026-12-02): walking 170-195 u/s, sprinting about 250-265 u/s.
bz_get_slide_sprint_speed()
{
	return 210.0;
}

// How long one slide lasts before ordinary crouch movement takes over.
bz_get_slide_duration_ms()
{
	return 900;
}

// Crouched move-speed multiplier at the start of the slide. Measured on the rig (2026-12-03): a stock
// crouch out of a sprint moves at about 95-105 u/s and a sprint at about 285 u/s, so 3.0x starts the
// slide at about sprint speed.
bz_get_slide_start_mult()
{
	return 3.0;
}

// One velocity write on the first slide tick keeps the sprint's direction and speed (x this).
bz_get_slide_kick_mult()
{
	return 1.1;
}

// Below this flat speed (after the grace window) the slide has hit something and ends.
bz_get_slide_min_speed()
{
	return 60.0;
}

bz_get_slide_grace_ms()
{
	return 200;
}

// A new slide can start this long after the previous one ended.
bz_get_slide_cooldown_ms()
{
	return 400;
}

// Hard ceiling on the move-speed scale while sliding (the composed scale times the slide multiplier).
bz_get_slide_scale_cap()
{
	return 3.6;
}

// Slide multiplier "elapsed_ms" into a slide: linear from the start multiplier down to 1.0.
bz_calc_slide_mult( elapsed_ms )
{
	start = bz_get_slide_start_mult();
	duration = bz_get_slide_duration_ms();
	if ( !IsDefined( elapsed_ms ) || elapsed_ms <= 0 )
	{
		return start;
	}
	if ( elapsed_ms >= duration )
	{
		return 1.0;
	}
	return start - ( start - 1.0 ) * ( elapsed_ms / duration );
}

// Why an active slide ends on this tick, or undefined while it goes on. WaW stands a crouched player
// up on Jump instead of jumping, and gives script no jump-button read it allows in Co-op (#391), so a
// grounded crouch -> stand change is the jump. Prone is an ordinary stance exit.
bz_slide_end_reason( on_ground, stance, elapsed_ms, hspeed )
{
	if ( !on_ground )
	{
		return "airborne";
	}
	if ( stance == "stand" )
	{
		return "jump";
	}
	if ( stance != "crouch" )
	{
		return "stance";
	}
	if ( elapsed_ms >= bz_get_slide_duration_ms() )
	{
		return "done";
	}
	if ( elapsed_ms >= bz_get_slide_grace_ms() && hspeed < bz_get_slide_min_speed() )
	{
		return "blocked";
	}
	return undefined;
}

// Upward speed of a jump out of a slide: the stock jump's, sqrt( 2 x gravity x 39 ) = 249.8 u/s at the
// stock gravity 800. Lightweight II's own loop lifts it to its apex like any other jump.
bz_calc_slide_jump_vz( gravity )
{
	g = 800.0;
	if ( IsDefined( gravity ) && gravity > 0 )
	{
		g = gravity;
	}
	return bz_calc_sqrt( 2.0 * g * bz_get_stock_jump_rise() );
}

// True when "hspeed" is a sprint for a player whose composed move-speed scale is "base_scale".
bz_slide_is_sprint_speed( hspeed, base_scale )
{
	if ( !IsDefined( hspeed ) )
	{
		return false;
	}
	scale = 1.0;
	if ( IsDefined( base_scale ) && base_scale > 1.0 )
	{
		scale = base_scale;
	}
	return hspeed >= bz_get_slide_sprint_speed() * scale;
}

// Hard ceiling on the launch speed (3x needs 433 u/s, 5x needs 559 u/s).
bz_get_lightweight_launch_vz_cap()
{
	return 650.0;
}

// Sprint time in seconds while Lightweight is owned (stock 4, Stamin-Up 8, Stamin-Up II 12).
bz_get_lightweight_sprint_time()
{
	return 6;
}

// Backstab (ADR-0009): an Assassin melee swing also hits zombies right behind the player.
// Rear cone: a zombie is "behind" when the angle between its direction and the player's facing is
// at least 180 minus half this many degrees (120 = within 60 degrees of straight back).
bz_get_backstab_cone_degrees()
{
	return 120;
}

// Horizontal reach in units from the player's origin: the knife reach the live scenarios measure
// (64u), and the 80u the War Club swing uses for its own direct hit.
bz_get_backstab_reach( melee_kind )
{
	if ( bz_normalize_id( melee_kind ) == "war_club" )
	{
		return 80.0;
	}
	return 64.0;
}

// Highest vertical gap between the player and a zombie that still counts as in reach.
bz_get_backstab_height_reach()
{
	return 48.0;
}

// The stock hit the forward swing starts from: the 150 knife hit, or the Bowie's 1000 (hooks set
// perk_altMeleeDamage to 1000). The War Club swing computes its own damage from the 150 base.
bz_get_backstab_base_damage( melee_kind )
{
	if ( bz_normalize_id( melee_kind ) == "bowie" )
	{
		return 1000;
	}
	return 150;
}

// Gap before the next knife or Bowie swing can backstab: a swing takes about half a second, so a held
// or mashed melee key cannot beat it. The War Club swing is rate-limited to 750 ms by its own code.
bz_get_backstab_cooldown_ms( melee_kind )
{
	return 500;
}

// Pre-swing delay before the rear check, so a forward hit that the same swing lands is on the
// zombie's health first and is never struck twice.
bz_get_backstab_delay_ms()
{
	return 250;
}

// A recent melee press timestamps the native swing for same-swing damage deduplication.
// IsMeleeing itself confirms the swing; a missed or stale press cannot suppress a real swing (#183).
bz_get_backstab_swing_wait_ms()
{
	return 200;
}

bz_get_staminup_t2_ads_strafe_mult()
{
	return 1.25;
}

bz_get_second_chance_stun_duration()
{
	return 3.0;
}

bz_get_second_chance_invuln_duration()
{
	return 2.0;
}

bz_get_titan_dmg_mult()
{
	return 2.0;
}

bz_get_medic_ammo_regen_interval()
{
	return 23.0;
}

// ---------------------------------------------------------------------------
// Deterministic Stacking & Combat Math Helpers
// ---------------------------------------------------------------------------

bz_is_true( flag )
{
	return IsDefined( flag ) && flag;
}

bz_calc_max_primary_weapons( has_mule_kick, has_mule_kick_t2 )
{
	if ( !bz_is_true( has_mule_kick ) )
	{
		return 2;
	}

	if ( bz_is_true( has_mule_kick_t2 ) )
	{
		return 4;
	}

	return 3;
}

bz_calc_max_health( has_jugg, has_jugg_t2, class_id )
{
	base_hp = 100;
	if ( bz_is_true( has_jugg ) )
	{
		if ( bz_is_true( has_jugg_t2 ) )
		{
			base_hp = 220;
		}
		else
		{
			base_hp = 160;
		}
	}

	if ( bz_normalize_id( class_id ) == "titan" )
	{
		return base_hp * 2;
	}

	return base_hp;
}

bz_calc_move_speed_scale( has_staminup, has_staminup_t2, has_lightweight_heavy, weapon_move_scale )
{
	scale = 1.0;

	if ( bz_is_true( has_staminup ) )
	{
		if ( bz_is_true( has_staminup_t2 ) )
		{
			scale = scale * 1.25;
		}
		else
		{
			scale = scale * 1.15;
		}
	}

	if ( bz_is_true( has_lightweight_heavy ) && IsDefined( weapon_move_scale ) )
	{
		if ( weapon_move_scale > 0.0 && weapon_move_scale < 1.0 )
		{
			wms = weapon_move_scale;
			if ( wms < 0.5 )
			{
				wms = 0.5;
			}
			scale = scale * ( 1.0 / wms );
		}
	}

	return scale;
}

bz_calc_bullet_damage_mult( has_ap, has_ap_t2, has_dt2, is_double_pap, class_id, is_low_stance, is_headshot )
{
	mult = 1.0;

	if ( bz_is_true( has_ap ) )
	{
		if ( bz_is_true( has_ap_t2 ) )
		{
			mult = mult * 1.6;
		}
		else
		{
			mult = mult * 1.35;
		}
	}

	if ( bz_is_true( has_dt2 ) )
	{
		mult = mult * 1.25;
	}

	if ( bz_is_true( is_double_pap ) )
	{
		mult = mult * 1.75;
	}

	norm_class = bz_normalize_id( class_id );
	if ( norm_class == "titan" && bz_is_true( is_low_stance ) )
	{
		mult = mult * bz_get_titan_dmg_mult();
	}

	if ( norm_class == "assassin" && bz_is_true( is_headshot ) )
	{
		mult = mult * 5.0;
	}

	return mult;
}

// Ray Gun (#307): a flat scripted multiplier on every Ray Gun hit, base and upgraded. It multiplies
// with Armor Piercing, Double Tap II, Titan and Double PaP and changes nothing for any other weapon.
bz_get_ray_gun_dmg_mult()
{
	return 1.25;
}

// Weapon damage multiplier used by the Pack-a-Punch hook: Double PaP (+75%) and the Ray Gun factor.
// Any other weapon that is not Double Pack-a-Punched gets exactly 1.0.
bz_calc_weapon_damage_mult( weapon_name, is_double_pap )
{
	mult = bz_calc_bullet_damage_mult( false, false, false, is_double_pap, "", false, false );

	w = bz_normalize_id( weapon_name );
	if ( w == "ray_gun" || w == "ray_gun_upgraded" )
	{
		mult = mult * bz_get_ray_gun_dmg_mult();
	}

	return mult;
}

bz_calc_limb_damage_mult( has_ap, has_ap_t2, hitloc )
{
	if ( !bz_is_true( has_ap ) || !bz_is_true( has_ap_t2 ) )
	{
		return 1.0;
	}

	loc = bz_normalize_id( hitloc );
	if ( loc == "torso_lower" || loc == "armor" ||
		loc == "right_arm_upper" || loc == "right_arm_lower" ||
		loc == "left_arm_upper" || loc == "left_arm_lower" ||
		loc == "right_hand" || loc == "left_hand" ||
		loc == "right_leg_upper" || loc == "right_leg_lower" ||
		loc == "left_leg_upper" || loc == "left_leg_lower" ||
		loc == "right_foot" || loc == "left_foot" )
	{
		return 1.25;
	}

	return 1.0;
}

// Brawler (ADR-0011): the Standard Perk for melee. Tier 0 = no Brawler, 1 = Brawler, 2 = Brawler II.
bz_calc_brawler_tier( has_brawler, has_brawler_t2 )
{
	if ( !bz_is_true( has_brawler ) )
	{
		return 0;
	}
	if ( bz_is_true( has_brawler_t2 ) )
	{
		return 2;
	}
	return 1;
}

// Every melee hit (knife, Bowie, War Club smash and cleave, Assassin Backstab, Blade Boomerang)
// is multiplied by this. Brawler 1.5x, Brawler II 2.5x. Brawler II also gives the War Club the
// heavy smash (wider cone and radius, harder knockback) the retired PaP War Club had.
bz_get_brawler_melee_mult( tier )
{
	if ( IsDefined( tier ) && Int( tier ) >= 2 )
	{
		return 2.5;
	}
	if ( IsDefined( tier ) && Int( tier ) == 1 )
	{
		return 1.5;
	}
	return 1.0;
}

// One melee hit: the stock (or computed) damage times the Brawler multiplier, rounded down.
bz_calc_melee_damage( base_dmg, melee_mult )
{
	dmg = 150;
	if ( IsDefined( base_dmg ) )
	{
		dmg = Int( base_dmg );
		if ( dmg < 0 )
		{
			dmg = 0;
		}
	}
	mult = 1.0;
	if ( IsDefined( melee_mult ) && melee_mult > 0 )
	{
		mult = melee_mult;
	}
	return Int( dmg * mult );
}

// Broker: 1.5x personal points, 1.25x for allies within the 384 u aura (Playtest 4 retune, #265).
// A Broker near another Broker keeps 1.5x; the two never stack.
bz_calc_points_mult( class_id, near_broker_ally )
{
	if ( bz_normalize_id( class_id ) == "broker" )
	{
		return 1.5;
	}

	if ( bz_is_true( near_broker_ally ) )
	{
		return 1.25;
	}

	return 1.0;
}

bz_calc_box_cost( base_cost, class_id )
{
	cost = 950;
	if ( IsDefined( base_cost ) )
	{
		cost = Int( base_cost );
		if ( cost < 0 )
		{
			cost = 0;
		}
	}

	if ( bz_normalize_id( class_id ) == "broker" )
	{
		return Int( cost / 2 );
	}

	return cost;
}

bz_get_max_grenades( has_grenadier )
{
	if ( bz_is_true( has_grenadier ) )
	{
		return 8;
	}
	return 4;
}

// ---------------------------------------------------------------------------
// Grenadier (#133): doubled grenade capacity, 50% round refill, 2x damage and blast radius
// ---------------------------------------------------------------------------

// Thrown grenades only (a placed mine or a launcher is not one). Values mirror the stock weapon
// files: clip size, explosion radius and damage at the edge of that radius.
bz_get_grenade_spec( weapon )
{
	id = bz_normalize_id( weapon );
	spec = SpawnStruct();
	if ( id == "stielhandgranate" || id == "bz_pap_cluster_grenade" )
	{
		// A Cluster owner can hold 4 of each, so each is its own pool.
		spec.pool = "frag";
		if ( id == "bz_pap_cluster_grenade" )
		{
			spec.pool = "cluster";
		}
		spec.clip = 4;
		spec.radius = 256;
		spec.edge_damage = 50;
	}
	else if ( id == "zombie_cymbal_monkey" )
	{
		spec.pool = "monkey";
		spec.clip = 3;
		spec.radius = 100;
		spec.edge_damage = 450;
	}
	else if ( id == "molotov" )
	{
		spec.pool = "molotov";
		spec.clip = 4;
		spec.radius = 200;
		spec.edge_damage = 40;
	}
	else
	{
		return undefined;
	}
	spec.cap = spec.clip * 2;
	spec.ring_radius = spec.radius * 2;
	return spec;
}

bz_calc_grenade_refill( total, cap )
{
	refilled = total + Int( cap / 2 );
	if ( refilled > cap )
	{
		return cap;
	}
	return refilled;
}

// The outer ring hit doubles the weakest stock hit: edge damage plus stock's script bonus (the part
// Class and status multipliers scale, as on a direct hit).
bz_calc_grenadier_ring_damage( edge_damage, stock_bonus )
{
	return 2 * ( edge_damage + stock_bonus );
}

// Local stock WaW 1.7 zombie health fallback so _bz_rules.gsc stays self-contained.
bz_estimate_round_zombie_health( round_num )
{
	r = 1;
	if ( IsDefined( round_num ) && Int( round_num ) > 1 )
	{
		r = Int( round_num );
	}

	hp = 150;
	for ( i = 2; i <= r; i++ )
	{
		if ( i >= 10 )
		{
			hp += Int( hp * 0.1 );
		}
		else
		{
			hp = Int( hp + 100 );
		}
	}

	return hp;
}

bz_calc_cluster_grenade_damage( round_num, zombie_health, has_grenadier )
{
	zhp = 0;
	if ( IsDefined( zombie_health ) && Int( zombie_health ) > 0 )
	{
		zhp = Int( zombie_health );
	}
	else
	{
		zhp = bz_estimate_round_zombie_health( round_num );
	}

	primary = Int( zhp * 1.25 );
	if ( primary < 1500 )
	{
		primary = 1500;
	}

	mini = Int( zhp * 0.65 );
	if ( mini < 750 )
	{
		mini = 750;
	}

	res = SpawnStruct();
	res.primary_damage = primary;
	res.mini_damage = mini;
	res.mini_count = 4;
	res.primary_radius = 256;
	res.mini_radius = 160;
	// The thrower's own blast never grows (#133).
	res.primary_self_radius = res.primary_radius;
	res.mini_self_radius = res.mini_radius;
	if ( bz_is_true( has_grenadier ) )
	{
		res.primary_damage = primary * 2;
		res.mini_damage = mini * 2;
		res.primary_radius = res.primary_radius * 2;
		res.mini_radius = res.mini_radius * 2;
	}
	return res;
}

// Newton's method: no engine sqrt dependency.
bz_calc_sqrt( value )
{
	if ( !IsDefined( value ) || value <= 0 )
	{
		return 0.0;
	}

	root = 1.0 + ( value * 0.5 );
	for ( i = 0; i < 24; i++ )
	{
		root = ( root + ( value / root ) ) * 0.5;
	}
	return root;
}

// Upward speed that still reaches the Lightweight II apex from "rise" units above the take-off floor.
bz_calc_lightweight_launch_vz( rise, gravity )
{
	r = 0.0;
	if ( IsDefined( rise ) && rise > 0 )
	{
		r = rise;
	}
	g = 800.0;
	if ( IsDefined( gravity ) && gravity > 0 )
	{
		g = gravity;
	}

	vz = bz_calc_sqrt( 2.0 * g * ( bz_get_lightweight_jump_rise() - r ) );
	cap = bz_get_lightweight_launch_vz_cap();
	if ( vz > cap )
	{
		return cap;
	}
	return vz;
}

// Damage a knife or Bowie backstab deals to one zombie: exactly what the forward swing of the same melee
// deals, the stock hit (150 knife, 1000 Bowie) times the Brawler multiplier. The War Club backstab deals
// the smash's own direct-hit damage.
bz_calc_backstab_damage( melee_kind, base_dmg, melee_mult )
{
	return bz_calc_melee_damage( base_dmg, melee_mult );
}

// True when the zombie is inside the rear cone and the reach. Distances are horizontal, from the
// player's origin; fwd_x/fwd_y is the player's facing, dx/dy/dz the offset to the zombie.
bz_calc_backstab_in_range( melee_kind, fwd_x, fwd_y, dx, dy, dz )
{
	hdist = bz_calc_sqrt( ( dx * dx ) + ( dy * dy ) );
	if ( hdist < 1.0 || hdist > bz_get_backstab_reach( melee_kind ) )
	{
		return false;
	}
	if ( dz > bz_get_backstab_height_reach() || dz < 0.0 - bz_get_backstab_height_reach() )
	{
		return false;
	}
	fl = bz_calc_sqrt( ( fwd_x * fwd_x ) + ( fwd_y * fwd_y ) );
	if ( fl < 0.001 )
	{
		return false;
	}
	dot = ( ( ( dx / hdist ) * ( fwd_x / fl ) ) + ( ( dy / hdist ) * ( fwd_y / fl ) ) );
	half = bz_get_backstab_cone_degrees() * 0.5;
	// The angle to the facing is at least 180 - half, so its cosine is at most 0 - cos( half ).
	return dot <= 0.0 - bz_calc_cos_degrees( half );
}

// cos() of 0..90 degrees by Taylor series: pure math, so the offline runtime runs it unchanged.
bz_calc_cos_degrees( degrees )
{
	r = degrees * 0.017453292519943295;
	r2 = r * r;
	out = 1.0;
	term = 1.0;
	for ( i = 1; i < 10; i++ )
	{
		term = 0.0 - ( term * r2 ) / ( ( 2.0 * i - 1.0 ) * ( 2.0 * i ) );
		out = out + term;
	}
	return out;
}

bz_calc_reserve_ammo_mult( has_double_ammo, is_double_pap, player )
{
	mult = 1.0;

	if ( bz_is_true( has_double_ammo ) )
	{
		mult = mult * 2.0;
	}

	if ( bz_is_true( is_double_pap ) )
	{
		mult = mult * 1.5;
	}
	if ( IsDefined( player ) && IsDefined( player.gauntlet_boons ) && IsSubStr( player.gauntlet_boons, "A" ) )
	{
		// Scale before dividing to avoid truncating 3 * 1.2 * 200 to 719.
		mult = ( mult * 6 ) / 5.0;
	}

	return mult;
}

bz_calc_revive_time( base_time, has_quick_revive, has_quick_revive_t2, class_id )
{
	t = 3.0;
	if ( IsDefined( base_time ) && base_time > 0.0 )
	{
		t = base_time;
	}

	has_qr = bz_is_true( has_quick_revive );
	has_qr2 = has_qr && bz_is_true( has_quick_revive_t2 );
	is_medic = ( bz_normalize_id( class_id ) == "medic" );

	if ( is_medic )
	{
		if ( has_qr )
		{
			return 0.0;
		}
		return t * 0.5;
	}

	if ( has_qr2 )
	{
		return t * 0.3;
	}

	if ( has_qr )
	{
		return t * 0.5;
	}

	return t;
}

bz_get_post_revive_invuln_duration( has_quick_revive, has_quick_revive_t2 )
{
	if ( bz_is_true( has_quick_revive ) && bz_is_true( has_quick_revive_t2 ) )
	{
		return 2.0;
	}

	return 0.0;
}

bz_get_extra_solo_revives( has_quick_revive, has_quick_revive_t2 )
{
	if ( bz_is_true( has_quick_revive ) && bz_is_true( has_quick_revive_t2 ) )
	{
		return 2;
	}
	if ( bz_is_true( has_quick_revive ) )
	{
		return 1;
	}

	return 0;
}

bz_is_self_damage_immune( has_blast_shield, class_id, damage_type )
{
	dtype = bz_normalize_id( damage_type );
	if ( bz_is_true( has_blast_shield ) )
	{
		if ( dtype == "explosive" || dtype == "splash" || dtype == "fire" || dtype == "fall" )
		{
			return true;
		}
	}

	// class_id is kept for the callers: no Class grants self-damage immunity (ADR-0009).
	return false;
}

// Lightweight (Tier I and II): no fall damage.
bz_is_fall_damage_immune( has_lightweight )
{
	return bz_is_true( has_lightweight );
}

// ---------------------------------------------------------------------------
// Lucky (#132): chance that a drop from the owner's kill earns one bonus drop, and
// how far the owner's kills may go past the stock per-round drop cap
// ---------------------------------------------------------------------------

bz_get_lucky_bonus_pct()
{
	return 33;
}

// ---------------------------------------------------------------------------
// Phase 2 Elemental Arsenal & Special Weapons Pure Math Helpers
// ---------------------------------------------------------------------------

bz_get_acid_puddle_duration()
{
	return 6.0;
}

bz_get_acid_slow_scale()
{
	return 0.60;
}

bz_get_acid_brittle_mult()
{
	return 1.25;
}

bz_get_cryo_freeze_duration()
{
	return 5.0;
}

bz_get_cryo_shatter_mult()
{
	return 2.50;
}

bz_get_cryo_max_chain( is_pap, is_dpap )
{
	if ( bz_is_true( is_dpap ) )
	{
		return 16;
	}
	if ( bz_is_true( is_pap ) )
	{
		return 12;
	}
	return 9;
}

bz_get_cryo_chain_radius_start( is_pap, is_dpap )
{
	if ( bz_is_true( is_dpap ) )
	{
		return 340;
	}
	if ( bz_is_true( is_pap ) )
	{
		return 300;
	}
	return 260;
}

bz_get_cryo_chain_radius_decay()
{
	return 16;
}

bz_get_cryo_shatter_splash_radius( is_pap, is_dpap )
{
	if ( bz_is_true( is_dpap ) )
	{
		return 160;
	}
	if ( bz_is_true( is_pap ) )
	{
		return 128;
	}
	return 96;
}

bz_get_cryo_chain_config( is_pap, is_dpap )
{
	cfg = SpawnStruct();
	cfg.max_chain = bz_get_cryo_max_chain( is_pap, is_dpap );
	cfg.chain_radius = bz_get_cryo_chain_radius_start( is_pap, is_dpap );
	cfg.chain_decay = bz_get_cryo_chain_radius_decay();
	cfg.splash_radius = bz_get_cryo_shatter_splash_radius( is_pap, is_dpap );
	cfg.duration = bz_get_cryo_freeze_duration();
	return cfg;
}

// Acid Sprayer damage: #127 values cut to 0.7x in #299 (2026-12-08); floors rounded to the nearest whole number.
bz_calc_acid_direct_damage( round_num, zombie_health, is_pap, is_dpap )
{
	zhp = bz_resolve_zombie_health( round_num, zombie_health );
	pct = 0.1225;
	floor_dmg = 69;
	if ( bz_is_true( is_dpap ) )
	{
		pct = 0.294;
		floor_dmg = 221;
	}
	else if ( bz_is_true( is_pap ) )
	{
		pct = 0.196;
		floor_dmg = 137;
	}

	dmg = Int( zhp * pct );
	if ( dmg < floor_dmg )
	{
		dmg = floor_dmg;
	}
	return dmg;
}

bz_calc_acid_tick_damage( round_num, zombie_health, is_pap, is_dpap )
{
	zhp = bz_resolve_zombie_health( round_num, zombie_health );
	pct = 0.0392;
	floor_dmg = 22;
	if ( bz_is_true( is_dpap ) )
	{
		pct = 0.098;
		floor_dmg = 69;
	}
	else if ( bz_is_true( is_pap ) )
	{
		pct = 0.0637;
		floor_dmg = 42;
	}

	dmg = Int( zhp * pct );
	if ( dmg < floor_dmg )
	{
		dmg = floor_dmg;
	}
	return dmg;
}

bz_calc_cryo_blast_damage( round_num, zombie_health, is_pap, is_dpap )
{
	zhp = bz_resolve_zombie_health( round_num, zombie_health );
	pct = 0.63;
	floor_dmg = 490;
	if ( bz_is_true( is_dpap ) )
	{
		pct = 1.26;
		floor_dmg = 1680;
	}
	else if ( bz_is_true( is_pap ) )
	{
		pct = 0.91;
		floor_dmg = 980;
	}

	dmg = Int( zhp * pct );
	if ( dmg < floor_dmg )
	{
		dmg = floor_dmg;
	}
	return dmg;
}

bz_calc_crossbow_impact_damage( round_num, zombie_health, is_double_pap, is_pap )
{
	zhp = bz_resolve_zombie_health( round_num, zombie_health );
	dmg = Int( zhp * 0.55 );
	if ( dmg < 500 )
	{
		dmg = 500;
	}
	if ( bz_is_true( is_pap ) )
	{
		dmg = Int( dmg * 1.50 );
	}
	if ( bz_is_true( is_double_pap ) )
	{
		dmg = Int( dmg * 1.75 );
	}
	return dmg;
}

bz_get_wunderwaffe_stun_duration()
{
	return 3.5;
}

bz_resolve_zombie_health( round_num, zombie_health )
{
	if ( IsDefined( zombie_health ) && Int( zombie_health ) > 0 )
	{
		return Int( zombie_health );
	}
	return bz_estimate_round_zombie_health( round_num );
}

// Enhanced Flamethrower burn: original values cut to 0.7x in #299 (2026-12-08); upgraded stays 1.5x.
bz_calc_flame_dot_damage( round_num, zombie_health, is_close_range, is_upgraded )
{
	zhp = bz_resolve_zombie_health( round_num, zombie_health );
	close = bz_is_true( is_close_range );
	upgraded = bz_is_true( is_upgraded );

	pct = 0.154;
	floor_dmg = 84;
	if ( close )
	{
		pct = 0.28;
		floor_dmg = 175;
	}
	if ( upgraded )
	{
		pct = pct * 1.5;
		floor_dmg = Int( floor_dmg * 1.5 );
	}

	dmg = Int( zhp * pct );
	if ( dmg < floor_dmg )
	{
		dmg = floor_dmg;
	}
	return dmg;
}

// The War Club's direct hit before Brawler: 4x the stock hit, at least 600, or half the zombie's health.
bz_calc_war_club_damage( base_dmg, zombie_health )
{
	dmg = 150;
	if ( IsDefined( base_dmg ) )
	{
		dmg = Int( base_dmg );
		if ( dmg < 0 )
		{
			dmg = 0;
		}
	}

	zhp = 0;
	if ( IsDefined( zombie_health ) )
	{
		zhp = Int( zombie_health );
		if ( zhp < 0 )
		{
			zhp = 0;
		}
	}

	out = dmg * 4;
	if ( out < 600 )
	{
		out = 600;
	}
	scaled = Int( zhp * 0.5 );
	if ( scaled > out )
	{
		out = scaled;
	}
	return out;
}

// is_heavy: the Brawler II heavy smash.
bz_get_war_club_aoe_radius( is_heavy )
{
	if ( bz_is_true( is_heavy ) )
	{
		return 168;
	}
	return 112;
}

// The ordinary smash's cone and cleave damage are shared with the Assassin's rear smash.
bz_get_war_club_min_dot( is_heavy )
{
	if ( bz_is_true( is_heavy ) )
	{
		return -0.35;
	}
	return 0.25;
}

bz_calc_war_club_cleave_damage( smash_damage, is_heavy )
{
	mult = 0.75;
	if ( bz_is_true( is_heavy ) )
	{
		mult = 0.85;
	}
	dmg = Int( smash_damage * mult );
	if ( dmg < 300 )
	{
		return 300;
	}
	return dmg;
}

// Resolve the shared smash values together to stay below WaW's cross-file reference ceiling.
bz_calc_war_club_smash_profile( is_heavy, full_circle, smash_damage )
{
	profile = SpawnStruct();
	profile.landing = bz_is_true( full_circle );
	profile.radius = bz_get_war_club_aoe_radius( is_heavy );
	if ( profile.landing )
	{
		profile.radius = bz_get_war_club_landing_radius( is_heavy );
	}
	profile.min_dot = bz_get_war_club_min_dot( is_heavy );
	profile.cleave_damage = bz_calc_war_club_cleave_damage( smash_damage, is_heavy );
	return profile;
}

// Assassin rear zone within the SAME three-dimensional smash radius. Preserve the 80u/120-degree
// direct-hit Backstab (#185); beyond it, mirror the normal cleave cone. Only classify zombies in
// the part of the rear hemisphere outside the normal cone: the wider heavy-smash front
// cone already covers dot >= -0.35, so those hits must not count as Backstabs.
bz_calc_war_club_rear_zone( is_heavy, landing, fwd_x, fwd_y, dx, dy, dz )
{
	radius = bz_get_war_club_aoe_radius( is_heavy );
	if ( bz_is_true( landing ) )
	{
		radius = bz_get_war_club_landing_radius( is_heavy );
	}
	if ( ( dx * dx + dy * dy + dz * dz ) > radius * radius )
	{
		return "";
	}
	hdist = bz_calc_sqrt( dx * dx + dy * dy );
	fl = bz_calc_sqrt( fwd_x * fwd_x + fwd_y * fwd_y );
	if ( hdist < 1.0 || fl < 0.001 )
	{
		return "";
	}
	dot = ( dx * fwd_x + dy * fwd_y ) / ( hdist * fl );
	min_dot = bz_get_war_club_min_dot( is_heavy );
	if ( dot >= 0.0 || dot >= min_dot )
	{
		return "";
	}
	if ( bz_calc_backstab_in_range( "war_club", fwd_x, fwd_y, dx, dy, dz ) )
	{
		return "direct";
	}
	if ( bz_is_true( landing ) || dot <= 0.0 - min_dot )
	{
		return "cleave";
	}
	return "";
}

// Landing smash: a War Club swing as the player lands a jump hits all around at a wider radius.
bz_get_war_club_landing_radius_scale()
{
	return 1.25;
}

bz_get_war_club_landing_radius( is_heavy )
{
	return Int( bz_get_war_club_aoe_radius( is_heavy ) * bz_get_war_club_landing_radius_scale() );
}

// A swing pressed this long after touchdown (ms) still counts as the landing swing.
bz_get_war_club_landing_window_ms()
{
	return 250;
}

// Time off the ground (ms) before a touchdown counts as a landing. Filters stair and slope flicker.
bz_get_war_club_landing_min_air_ms()
{
	return 100;
}

// A swing pressed in the air waits this long (ms) for touchdown before falling back to the frontal hit.
// Long enough for any jump (the 3x Lightweight jump included), so only a long fall gets the frontal hit (#184).
bz_get_war_club_landing_air_wait_ms()
{
	return 2000;
}

// "landed": swing within the window after a real landing. "airborne": swing pressed off the ground; it
// waits for touchdown, where bz_calc_war_club_touchdown_is_landing decides (so a press early in a jump
// still smashes, #184). "none": the normal frontal swing.
// air_ms is the time off the ground so far (0 on the ground); since_land_ms is -1 with no recent landing.
bz_calc_war_club_landing_mode( on_ground, air_ms, since_land_ms )
{
	if ( !bz_is_true( on_ground ) )
	{
		return "airborne";
	}
	if ( IsDefined( since_land_ms ) && Int( since_land_ms ) >= 0 && Int( since_land_ms ) <= bz_get_war_club_landing_window_ms() )
	{
		return "landed";
	}
	return "none";
}

// At touchdown: a real jump or drop (off the ground at least the minimum air time) is a landing smash;
// a stair or slope flicker is the normal frontal swing.
bz_calc_war_club_touchdown_is_landing( air_ms )
{
	return IsDefined( air_ms ) && Int( air_ms ) >= bz_get_war_club_landing_min_air_ms();
}

bz_get_crossbow_bolt_count()
{
	return 3;
}

bz_get_crossbow_blast_radius( is_pap, is_double_pap )
{
	if ( bz_is_true( is_double_pap ) )
	{
		return 176;
	}
	if ( bz_is_true( is_pap ) )
	{
		return 144;
	}
	return 112;
}

bz_calc_crossbow_bolt_damage( round_num, zombie_health, is_double_pap, is_pap )
{
	zhp = bz_resolve_zombie_health( round_num, zombie_health );
	dmg = Int( zhp * 0.80 );
	if ( dmg < 900 )
	{
		dmg = 900;
	}
	if ( bz_is_true( is_pap ) )
	{
		dmg = Int( dmg * 1.50 );
	}
	if ( bz_is_true( is_double_pap ) )
	{
		dmg = Int( dmg * 1.75 );
	}
	return dmg;
}

// The Blade Boomerang lives in the Melee Slot (ADR-0011): it cannot be Pack-a-Punched, and Brawler
// scales its hits instead.
bz_get_boomerang_max_pierce()
{
	return 6;
}

// One Blade Boomerang hit before Brawler: three quarters of the round's zombie health, at least 800.
bz_calc_boomerang_damage( round_num, zombie_health )
{
	zhp = bz_resolve_zombie_health( round_num, zombie_health );
	dmg = Int( zhp * 0.75 );
	if ( dmg < 800 )
	{
		dmg = 800;
	}
	return dmg;
}

bz_get_portal_duration()
{
	return 8.0;
}

bz_get_portal_cooldown()
{
	return 25.0;
}

bz_get_portal_max_charges( has_grenadier )
{
	if ( bz_is_true( has_grenadier ) )
	{
		return 4;
	}
	return 2;
}

// ---------------------------------------------------------------------------
// Companion Weapon Tiers (Rifle -> SMG -> LMG -> Wonder)
// ---------------------------------------------------------------------------

// Tier 0 is the weapon every hired Companion starts with; each later tier is one Squad Station purchase.
// Weapon names come from each Stock Map's own zone inventory; bullet damage is whatever the stock weapon file says.
// Nacht and Verruckt ship no zombie_* variants. weapon is the one in hand, fire_weapon the one given to
// MagicBullet(), which refuses projectile-class weapons (Ray Gun). impact_damage (the target) and
// splash_damage (zombies within splash_radius of it) are scripted on top of the bullet; 0 = none.
// fire_sound, flash_fx, impact_fx, impact_sound and reload_sound (Wonder only) replace the bullet tracer.
// Accuracy (#396): miss_pct is each shot's chance to miss, aimed clear of every zombie so it deals nothing;
// spread is how far (units, each way, up or down, and a third of that across the shot) a shot that hits may land
// from the aim point. A miss still spends the shot, so the sustained rates below fall by miss_pct.
// Undefined outside tiers 0..3.
bz_get_companion_tier( tier, map_name )
{
	spec = SpawnStruct();
	spec.impact_damage = 0;
	spec.splash_damage = 0;
	spec.splash_radius = 0;
	spec.pause_per_round_ms = 0;
	spec.long_pause_ms = 0;
	spec.miss_pct = 0;
	spec.spread = 0;
	has_zombie_variants = map_name == "nazi_zombie_sumpf" || map_name == "nazi_zombie_factory";
	// Rates describe sustained direct damage with a clear lane after initial acquisition.
	// An uninterrupted supply of visible targets uses the same schedule as a durable target.

	if ( tier == 0 )
	{
		spec.label = "RIFLE";
		spec.price = 0;
		spec.weapon = "m1garand";
		// Seven follow-ups plus an empty-clip reload. Nacht/Verruckt: 85 * 8 / (7 * .3 + 1.1) = 212.5/s.
		// Shi No Numa/Der Riese: 131 * 8 / (7 * .5 + 1.3) = 218.3/s. Both match the old fixed cadence.
		spec.burst_min = 8;
		spec.burst_max = 8;
		spec.shot_ms = 300;
		spec.shot_jitter_ticks = 2;
		spec.pause_ms = 1100;
		spec.pause_jitter_ticks = 2;
		if ( has_zombie_variants )
		{
			spec.weapon = "zombie_m1garand";
			spec.shot_ms = 500;
			spec.pause_ms = 1300;
		}
		// Aimed semi-auto: the steadiest gun. 20% misses: about 170/s (175/s on Shi No Numa and Der Riese).
		spec.miss_pct = 20;
		spec.spread = 3;
		spec.fire_weapon = spec.weapon;
		return spec;
	}
	if ( tier == 1 )
	{
		spec.label = "SMG";
		spec.price = bz_station_price( 3000 );
		spec.weapon = "thompson";
		// Allow .3s more recovery for each round above three. At the mean burst of 4.5 rounds,
		// 120 * 4.5 / (3.5 * .1 + 1.45) = 300/s on all maps (270/s at 1100u, 108 per shot).
		spec.burst_min = 3;
		spec.burst_max = 6;
		spec.shot_ms = 100;
		spec.shot_jitter_ticks = 0;
		spec.pause_ms = 1000;
		spec.pause_per_round_ms = 300;
		spec.pause_jitter_ticks = 4;
		if ( has_zombie_variants )
		{
			spec.weapon = "zombie_thompson";
		}
		// Bursts climb off the aim point. 25% misses: about 225/s.
		spec.miss_pct = 25;
		spec.spread = 5;
		spec.fire_weapon = spec.weapon;
		return spec;
	}
	if ( tier == 2 )
	{
		spec.label = "LMG";
		spec.price = bz_station_price( 5000 );
		spec.weapon = "mg42_bipod";
		// Allow .25s more recovery per round above seven, plus a longer rest every fourth burst.
		// 130 * 9 / (8 * .05 + 2.1 + .8 / 4) = 433.3/s on all maps (426.7/s at 1100u).
		spec.burst_min = 7;
		spec.burst_max = 11;
		spec.shot_ms = 50;
		spec.shot_jitter_ticks = 0;
		spec.pause_ms = 1600;
		spec.pause_per_round_ms = 250;
		spec.pause_jitter_ticks = 4;
		spec.long_pause_ms = 800;
		if ( has_zombie_variants )
		{
			spec.weapon = "zombie_mg42";
		}
		// Long bursts from the hip spray the most. 30% misses: about 303/s.
		spec.miss_pct = 30;
		spec.spread = 6;
		spec.fire_weapon = spec.weapon;
		return spec;
	}
	if ( tier == 3 )
	{
		spec.label = "WONDER";
		spec.price = bz_station_price( 10000 );
		spec.weapon = "ray_gun";
		lmg = bz_get_companion_tier( 2, map_name );
		spec.fire_weapon = lmg.weapon;
		// The Ray Gun's own cadence (#390): fireTime .33 on the 50ms frame, a 20-round clip, then its 3s reload.
		// (130 + 420) * 20 / (19 * .35 + 3) = 1140/s on all maps, about the old 1130/s. Splash per zombie:
		// 240 * 20 / 9.65 = 497/s, about the old 500/s.
		spec.burst_min = 20;
		spec.burst_max = 20;
		spec.shot_ms = 350;
		spec.shot_jitter_ticks = 0;
		spec.pause_ms = 3000;
		spec.pause_jitter_ticks = 2;
		spec.impact_damage = 420;
		spec.splash_damage = 240;
		spec.splash_radius = 128;
		// A slow aimed bolt. 20% misses, and a miss has no impact or splash: about 912/s direct, 398/s splash.
		spec.miss_pct = 20;
		spec.spread = 3;
		// It looks and sounds like the Ray Gun (#390), from the stock ray_gun weapon file every map links:
		// no new FX or sounds. The FX are loaded by _bz_companions at pre_init, keyed by these paths.
		spec.fire_sound = "weap_rgun_fire";
		spec.flash_fx = "weapon/muzzleflashes/fx_raygun_world";
		spec.impact_fx = "misc/fx_exp_raygun_impact";
		spec.impact_sound = "weap_rgun_exp";
		spec.reload_sound = "gr_raygun_reload";
		return spec;
	}
	return undefined;
}

// Grouped local function pointers used by _bz_stations.gsc to stay within WaW 1.7 precache budgets.
bz_rules_get_stations_api()
{
	api = SpawnStruct();
	api.bz_calc_reserve_ammo_mult = ::bz_calc_reserve_ammo_mult;
	api.bz_get_apex_perk_ids = ::bz_get_apex_perk_ids;
	api.bz_get_apex_perk_price = ::bz_get_apex_perk_price;
	api.bz_get_class_ids = ::bz_get_class_ids;
	api.bz_get_class_price = ::bz_get_class_price;
	api.bz_get_element_ammo_cost = ::bz_get_element_ammo_cost;
	api.bz_get_element_base_reserve = ::bz_get_element_base_reserve;
	api.bz_get_element_weapon_ids = ::bz_get_element_weapon_ids;
	api.bz_get_element_weapon_name = ::bz_get_element_weapon_name;
	api.bz_get_element_weapon_price = ::bz_get_element_weapon_price;
	api.bz_get_item_display_name = ::bz_get_item_display_name;
	api.bz_station_price = ::bz_station_price;
	api.bz_get_pap_upgrade_price = ::bz_get_pap_upgrade_price;
	api.bz_get_perk_t2_price = ::bz_get_perk_t2_price;
	api.bz_get_special_gear_price = ::bz_get_special_gear_price;
	api.bz_get_standard_perk_ids = ::bz_get_standard_perk_ids;
	api.bz_get_standard_perk_price = ::bz_get_standard_perk_price;
	api.bz_is_infinite_single_item_weapon = ::bz_is_infinite_single_item_weapon;
	api.bz_normalize_id = ::bz_normalize_id;
	api.bz_strip_pap_suffix = ::bz_strip_pap_suffix;
	api.bz_get_custom_pap_tier_from_weapon = ::bz_get_custom_pap_tier_from_weapon;
	api.bz_is_valid_apex_perk = ::bz_is_valid_apex_perk;
	api.bz_get_roguelite_perk_pool = ::bz_get_roguelite_perk_pool;
	api.bz_get_perk_bottle = ::bz_get_perk_bottle;
	return api;
}
