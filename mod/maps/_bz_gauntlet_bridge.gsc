// Cross-Stage Base Zombies Persistence & Lifecycle Bridge for Zombie Gauntlet
// (Call of Duty: WaW 1.7).
//
// Persists Base Zombies player progression across Gauntlet Stage & Cycle map
// transitions using compact, Co-op-safe host dvars (keyed identically to
// maps\_gauntlet_state::make_player_key):
//   - gauntlet_bz_perm  : Permanent-per-Run gear (survives downs & stage clears):
//                         Class, PaP Cluster, the Melee Slot weapon (Bowie, War Club or
//                         Blade Boomerang), Portal Grenade. Legacy PaP Knife/Bowie/War Club
//                         flags (pk, pb, pwc) from older builds are read and ignored (ADR-0011).
//   - gauntlet_bz_perks : Alive-only perks (carried across Stage clears when alive;
//                         cleared on death/spectator just like _gauntlet_perks):
//                         Standard Perks (stock + custom), Perk Tier 2, Apex Perks.
//   - gauntlet_bz_weapons : Alive-only primaries (stock guns and Elemental Weapons) and their PaP
//                         tiers. Stock guns are stored by family, not by weapon name.
//   - gauntlet_bz_gear  : Alive-only equipment and grenades (Bouncing Betties, Monkey Bombs, Molotovs,
//                         frags, Cluster Grenades) and how many of each.
//   - gauntlet_bz_companions : Squad Companions (weapon tiers and hire order), kept through the
//                         owner's downs and bleed-outs.
//
// The ledgers are cleared on Run Reset, Team Wipe, and Lobby Disband.
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach; no endon).

clear_bz_gauntlet_dvars()
{
	SetDvar( "gauntlet_bz_perm", "" );
	SetDvar( "gauntlet_bz_perks", "" );
	SetDvar( "gauntlet_bz_weapons", "" );
	SetDvar( "gauntlet_bz_gear", "" );
	SetDvar( "gauntlet_bz_companions", "" );
}

// ---------------------------------------------------------------------------
// Compact Code Tables (keeps 4-player Co-op dvars well under 1024-byte cap)
// ---------------------------------------------------------------------------

bz_gauntlet_perk_to_code( perk_id )
{
	id = bz_normalize_id( perk_id );
	if ( id == "juggernog" )
	{
		return "jg";
	}
	if ( id == "speed_cola" )
	{
		return "sc";
	}
	if ( id == "double_tap" )
	{
		return "dt";
	}
	if ( id == "quick_revive" )
	{
		return "qr";
	}
	if ( id == "staminup" )
	{
		return "su";
	}
	if ( id == "mule_kick" )
	{
		return "mk";
	}
	if ( id == "ap" )
	{
		return "ap";
	}
	if ( id == "lightweight" )
	{
		return "lw";
	}
	if ( id == "brawler" )
	{
		return "br";
	}
	return "";
}

bz_gauntlet_code_to_perk( code )
{
	c = bz_normalize_id( code );
	if ( c == "jg" )
	{
		return "juggernog";
	}
	if ( c == "sc" )
	{
		return "speed_cola";
	}
	if ( c == "dt" )
	{
		return "double_tap";
	}
	if ( c == "qr" )
	{
		return "quick_revive";
	}
	if ( c == "su" )
	{
		return "staminup";
	}
	if ( c == "mk" )
	{
		return "mule_kick";
	}
	if ( c == "ap" )
	{
		return "ap";
	}
	if ( c == "lw" )
	{
		return "lightweight";
	}
	if ( c == "br" )
	{
		return "brawler";
	}
	return "";
}

bz_gauntlet_apex_to_code( apex_id )
{
	id = bz_normalize_id( apex_id );
	if ( id == "double_ammo" )
	{
		return "da";
	}
	if ( id == "lightweight_heavy" )
	{
		return "lh";
	}
	if ( id == "second_chance" )
	{
		return "sc";
	}
	if ( id == "blast_shield" )
	{
		return "bs";
	}
	if ( id == "grenadier" )
	{
		return "gr";
	}
	if ( id == "lucky" )
	{
		return "lk";
	}
	return "";
}

bz_gauntlet_code_to_apex( code )
{
	c = bz_normalize_id( code );
	if ( c == "da" )
	{
		return "double_ammo";
	}
	if ( c == "lh" )
	{
		return "lightweight_heavy";
	}
	if ( c == "sc" )
	{
		return "second_chance";
	}
	if ( c == "bs" )
	{
		return "blast_shield";
	}
	if ( c == "gr" )
	{
		return "grenadier";
	}
	if ( c == "lk" )
	{
		return "lucky";
	}
	return "";
}

bz_gauntlet_weapon_to_code( weapon )
{
	base = maps\_bz_rules::bz_strip_pap_suffix( weapon );
	if ( base == "bz_acid_sprayer" )
	{
		return "ac";
	}
	if ( base == "bz_cryo_cannon" )
	{
		return "cr";
	}
	if ( base == "bz_multi_crossbow" )
	{
		return "xb";
	}
	return "";
}

bz_gauntlet_code_to_weapon( code )
{
	if ( code == "ac" )
	{
		return "bz_acid_sprayer";
	}
	if ( code == "cr" )
	{
		return "bz_cryo_cannon";
	}
	if ( code == "xb" )
	{
		return "bz_multi_crossbow";
	}
	// "bm" (the Blade Boomerang as a primary, before ADR-0011) is no longer a weapon: it is skipped.
	return "";
}

// ---------------------------------------------------------------------------
// Stock Gun Families
//
// The Stock Maps name one gun differently (thompson on Nacht, zombie_thompson on Shi No Numa) and no
// map may load another map's copy, so the ledger stores a family code. Each row is
// "<code>|<weapon names>|<stand-in codes>". A family the map does not have (the Wunderwaffe on Nacht)
// is played with its first free stand-in, and the ledger keeps the real family, so the gun itself
// returns on the next map that has it.
// ---------------------------------------------------------------------------

bz_gauntlet_stock_family_rows( kino )
{
	if ( IsDefined( kino ) && kino )
	{
		// Translate the same ledger slots to UGX primaries. Even the pistol must pass the
		// map registry check below. Never fall back to the stock-only zombie_colt exception.
		return StrTok( "pc|m9;sw|silver_deagle;k9|r700;sp|m40a3;t9|m16;ks|dragunov;mc|m4a1;mg|m14;gl|g3;gw|xm8;" +
			"st|ak47;th|mp5;mp|ump45;t1|uzi;pp|p90;pt|barrett;fl|freezegun_sp;db|usas12;ds|winchester;sh|m1014;" +
			"fg|aug;m4|m249saw;3c|m60;br|stoner;bb|rpd;pz|crossbow_exp;rg|ray_gun;tg|thunderg", ";" );
	}

	rows = [];
	rows[rows.size] = "pc|zombie_colt";
	rows[rows.size] = "sw|sw_357,zombie_sw_357";
	rows[rows.size] = "k9|kar98k,zombie_kar98k|t9,sp,mc,mg,gw";
	rows[rows.size] = "sp|springfield|k9,t9,mc,mg,gw";
	rows[rows.size] = "t9|zombie_type99_rifle|k9,sp,mc,mg,gw";
	rows[rows.size] = "ks|kar98k_scoped_zombie|k9,t9,sp,mc,mg,gw";
	rows[rows.size] = "mc|m1carbine,zombie_m1carbine";
	rows[rows.size] = "mg|m1garand,zombie_m1garand";
	rows[rows.size] = "gl|m1garand_gl,m1garand_gl_zombie";
	rows[rows.size] = "gw|gewehr43,zombie_gewehr43";
	rows[rows.size] = "st|stg44,zombie_stg44";
	rows[rows.size] = "th|thompson,zombie_thompson";
	rows[rows.size] = "mp|mp40,zombie_mp40";
	rows[rows.size] = "t1|zombie_type100_smg|mp,th,st,gw";
	rows[rows.size] = "pp|ppsh,zombie_ppsh|th,mp,st,gw";
	rows[rows.size] = "pt|ptrs41_zombie";
	rows[rows.size] = "fl|m2_flamethrower_zombie";
	rows[rows.size] = "db|doublebarrel,zombie_doublebarrel";
	rows[rows.size] = "ds|doublebarrel_sawed_grip,zombie_doublebarrel_sawed|db,sh,br,th";
	rows[rows.size] = "sh|shotgun,zombie_shotgun";
	rows[rows.size] = "fg|fg42_bipod,zombie_fg42";
	rows[rows.size] = "m4|mg42_bipod,zombie_mg42";
	rows[rows.size] = "3c|30cal_bipod,zombie_30cal";
	rows[rows.size] = "br|bar,zombie_bar";
	rows[rows.size] = "bb|bar_bipod|br,fg,3c,m4";
	rows[rows.size] = "pz|panzerschrek,panzerschrek_zombie";
	rows[rows.size] = "rg|ray_gun";
	rows[rows.size] = "tg|tesla_gun|rg,pz,m4,3c";
	return rows;
}

bz_gauntlet_ensure_stock_families()
{
	if ( IsDefined( level.gauntlet_stock_codes ) )
	{
		return;
	}

	codes = [];
	names = [];
	stand_ins = [];
	map_name = level.script;
	if ( !IsDefined( map_name ) || map_name == "" )
	{
		map_name = GetDvar( "mapname" );
	}
	kino = tolower( map_name ) == "kinodertoten";
	rows = bz_gauntlet_stock_family_rows( kino );
	if ( kino || GetDvarInt( "bz_kino_installed" ) == 1 )
	{
		// Five more UGX guns than stock families. Distinct codes preserve pairs carried together.
		// On stock maps each uses the existing temporary stand-in and returns on the next Kino stage.
		// Four choices each so a full Mule Kick II loadout always leaves a free family.
		extra = StrTok( "ka|ak74u|st,th,mp,gw;kb|commando|mc,st,gw,mg;kc|g36c|st,gw,mc,mg;kd|pp19|pp,th,mp,st;ke|skorpion|mp,th,pp,st", ";" );
		for ( i = 0; i < extra.size; i++ )
		{
			rows[rows.size] = extra[i];
		}
	}
	for ( i = 0; i < rows.size; i++ )
	{
		parts = StrTok( rows[i], "|" );
		code = parts[0];
		names[code] = StrTok( parts[1], "," );
		for ( j = 0; j < names[code].size; j++ )
		{
			codes[names[code][j]] = code;
		}
		stand_ins[code] = [];
		if ( parts.size > 2 )
		{
			stand_ins[code] = StrTok( parts[2], "," );
		}
	}
	level.gauntlet_stock_names = names;
	level.gauntlet_stock_stand_ins = stand_ins;
	level.gauntlet_stock_codes = codes;
}

bz_gauntlet_strip_upgraded( weapon )
{
	norm = bz_normalize_id( weapon );
	if ( norm.size > 9 && GetSubStr( norm, norm.size - 9, norm.size ) == "_upgraded" )
	{
		return GetSubStr( norm, 0, norm.size - 9 );
	}
	return norm;
}

// The family of a held stock gun. A stand-in answers with the family it stands in for.
bz_gauntlet_stock_weapon_to_code( player, weapon )
{
	bz_gauntlet_ensure_stock_families();
	base = bz_gauntlet_strip_upgraded( weapon );
	if ( IsDefined( player.gauntlet_stand_ins ) && IsDefined( player.gauntlet_stand_ins[base] ) )
	{
		return player.gauntlet_stand_ins[base];
	}
	if ( IsDefined( level.gauntlet_stock_codes[base] ) )
	{
		return level.gauntlet_stock_codes[base];
	}
	return "";
}

// Der Riese's Pack-a-Punch machine takes the gun away while it works.
bz_gauntlet_is_in_pap_machine( weapon )
{
	machines = GetEntArray( "zombie_vending_upgrade", "targetname" );
	for ( i = 0; i < machines.size; i++ )
	{
		if ( IsDefined( machines[i].current_weapon ) && bz_normalize_id( machines[i].current_weapon ) == weapon )
		{
			return true;
		}
	}
	return false;
}

// A traded stand-in is forgotten, so buying that gun later records the gun itself.
bz_gauntlet_prune_stand_ins( player, primaries )
{
	if ( !IsDefined( player.gauntlet_stand_ins ) )
	{
		return;
	}
	kept = [];
	carried = GetArrayKeys( player.gauntlet_stand_ins );
	for ( i = 0; i < carried.size; i++ )
	{
		if ( bz_gauntlet_is_in_pap_machine( carried[i] ) )
		{
			kept[carried[i]] = player.gauntlet_stand_ins[carried[i]];
		}
	}
	for ( i = 0; i < primaries.size; i++ )
	{
		base = bz_gauntlet_strip_upgraded( primaries[i] );
		if ( IsDefined( player.gauntlet_stand_ins[base] ) )
		{
			kept[base] = player.gauntlet_stand_ins[base];
		}
	}
	player.gauntlet_stand_ins = kept;
}

// The engine lists primaries by weapon index. Mule Kick strips the last one acquired, so that order
// has to travel.
bz_gauntlet_in_acquisition_order( player, primaries )
{
	if ( !IsDefined( player.bz_primary_weapon_order ) )
	{
		return primaries;
	}
	ordered = [];
	for ( i = 0; i < player.bz_primary_weapon_order.size; i++ )
	{
		if ( bz_gauntlet_array_contains( primaries, player.bz_primary_weapon_order[i] ) )
		{
			ordered[ordered.size] = player.bz_primary_weapon_order[i];
		}
	}
	for ( i = 0; i < primaries.size; i++ )
	{
		if ( !bz_gauntlet_array_contains( ordered, primaries[i] ) )
		{
			ordered[ordered.size] = primaries[i];
		}
	}
	return ordered;
}

// This map's own weapon for a family, or "" when the map has none or another carried gun claimed it.
// level.zombie_weapons holds only guns the map precached, so giving one is always safe.
bz_gauntlet_find_stock_weapon( code, claimed )
{
	if ( !IsDefined( level.gauntlet_stock_names[code] ) )
	{
		return "";
	}
	names = level.gauntlet_stock_names[code];
	for ( i = 0; i < names.size; i++ )
	{
		if ( IsDefined( claimed[names[i]] ) )
		{
			continue;
		}
		if ( names[i] == "zombie_colt" || ( IsDefined( level.zombie_weapons ) && IsDefined( level.zombie_weapons[names[i]] ) ) )
		{
			return names[i];
		}
	}
	return "";
}

// Fills base_weapon (and stand_in_for) on every record. Exact guns first, so a stand-in never takes
// the gun another record really is.
bz_gauntlet_resolve_weapon_records( records )
{
	bz_gauntlet_ensure_stock_families();
	elements_on = bz_elements_enabled();
	claimed = [];
	for ( i = 0; i < records.size; i++ )
	{
		rec = records[i];
		rec.base_weapon = "";
		rec.stand_in_for = "";
		rec.is_stock = ( rec.weapon_name == "" );
		if ( rec.is_stock )
		{
			rec.base_weapon = bz_gauntlet_find_stock_weapon( rec.code, claimed );
		}
		else if ( elements_on )
		{
			rec.base_weapon = rec.weapon_name;
		}
		if ( rec.base_weapon != "" )
		{
			claimed[rec.base_weapon] = true;
		}
	}

	for ( i = 0; i < records.size; i++ )
	{
		rec = records[i];
		if ( rec.base_weapon != "" || !rec.is_stock )
		{
			continue;
		}
		options = level.gauntlet_stock_stand_ins[rec.code];
		for ( j = 0; j < options.size && rec.base_weapon == ""; j++ )
		{
			rec.base_weapon = bz_gauntlet_find_stock_weapon( options[j], claimed );
		}
		if ( rec.base_weapon != "" )
		{
			rec.stand_in_for = rec.code;
			claimed[rec.base_weapon] = true;
		}
	}
}

bz_gauntlet_join_csv( items )
{
	if ( !IsDefined( items ) || items.size == 0 )
	{
		return "-";
	}
	out = "" + items[0];
	for ( i = 1; i < items.size; i++ )
	{
		out = out + "," + items[i];
	}
	return out;
}

bz_gauntlet_array_contains( arr, target )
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

bz_gauntlet_player_is_alive_non_spectator( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	if ( IsDefined( player.sessionstate ) && player.sessionstate == "spectator" )
	{
		return false;
	}
	if ( !IsAlive( player ) )
	{
		return false;
	}
	return true;
}

// ---------------------------------------------------------------------------
// Serialization & Deserialization (Pure, Offline-Testable)
// ---------------------------------------------------------------------------

// Encodes permanent-per-Run BZ progression as "<class>|<flags_csv>|<melee_slot>".
// Returns "" if the player has no permanent BZ progression to carry over.
encode_perm_record( player )
{
	if ( !IsDefined( player ) )
	{
		return "";
	}

	maps\_bz_state::bz_state_ensure_init( player );
	if ( maps\_bz_stations::bz_stations_player_has_bowie( player ) )
	{
		maps\_bz_state::bz_state_sync_bowie_ownership( player, true );
	}

	cls = maps\_bz_state::bz_state_get_class( player );
	cls_tok = "-";
	if ( cls != "" )
	{
		cls_tok = cls;
	}

	// The Melee Slot holds one weapon (ADR-0011), so its slot names the one melee weapon carried.
	melee_slot = maps\_bz_state::bz_state_get_melee_slot( player );
	if ( melee_slot != "bowie" && melee_slot != "war_club" && melee_slot != "boomerang" )
	{
		melee_slot = "knife";
	}

	flags = [];
	if ( maps\_bz_state::bz_state_has_pap_upgrade( player, "pap_cluster", "" ) )
	{
		flags[flags.size] = "pc";
	}
	if ( melee_slot == "war_club" )
	{
		flags[flags.size] = "wc";
	}
	if ( melee_slot == "bowie" )
	{
		flags[flags.size] = "bw";
	}
	if ( melee_slot == "boomerang" )
	{
		flags[flags.size] = "bm";
	}
	if ( maps\_bz_state::bz_state_owns_portal_grenade( player ) )
	{
		flags[flags.size] = "pg";
	}

	if ( cls_tok == "-" && flags.size == 0 && melee_slot == "knife" )
	{
		return "";
	}

	return cls_tok + "|" + bz_gauntlet_join_csv( flags ) + "|" + melee_slot;
}

parse_perm_record( raw )
{
	rec = SpawnStruct();
	rec.class_id = "";
	rec.pap_cluster = false;
	rec.owns_war_club = false;
	rec.owns_boomerang = false;
	rec.owns_bowie = false;
	rec.owns_portal_grenade = false;
	rec.melee_slot = "knife";

	if ( !IsDefined( raw ) || raw == "" )
	{
		return rec;
	}

	parts = StrTok( "" + raw, "|" );
	if ( parts.size < 3 )
	{
		return rec;
	}

	rec.class_id = maps\_bz_rules::bz_migrate_class_id( parts[0] );

	if ( parts[1] != "-" && parts[1] != "" )
	{
		ftoks = StrTok( parts[1], "," );
		for ( i = 0; i < ftoks.size; i++ )
		{
			tok = bz_normalize_id( ftoks[i] );
			// Legacy pk / pb / pwc (retired PaP Knife, PaP Bowie, PaP War Club) fall through unread.
			if ( tok == "pc" )
			{
				rec.pap_cluster = true;
			}
			else if ( tok == "wc" )
			{
				rec.owns_war_club = true;
			}
			else if ( tok == "bm" )
			{
				rec.owns_boomerang = true;
			}
			else if ( tok == "bw" )
			{
				rec.owns_bowie = true;
			}
			else if ( tok == "pg" )
			{
				rec.owns_portal_grenade = true;
			}
		}
	}

	slot = bz_normalize_id( parts[2] );
	if ( slot == "bowie" || slot == "war_club" || slot == "boomerang" || slot == "knife" )
	{
		rec.melee_slot = slot;
	}

	return rec;
}

// Encodes alive-only BZ perks as "<t1_csv>|<t2_csv>|<apex_csv>".
// Returns "" if player is dead/spectating or owns no perks.
encode_perks_record( player )
{
	if ( !bz_gauntlet_player_is_alive_non_spectator( player ) )
	{
		return "";
	}

	maps\_bz_state::bz_state_ensure_init( player );
	maps\_bz_stations::bz_stations_sync_stock_perks( player );

	std_ids = maps\_bz_rules::bz_get_standard_perk_ids();
	t1_codes = [];
	t2_codes = [];
	for ( i = 0; i < std_ids.size; i++ )
	{
		pid = std_ids[i];
		code = bz_gauntlet_perk_to_code( pid );
		if ( code == "" )
		{
			continue;
		}
		if ( maps\_bz_state::bz_state_has_perk( player, pid ) )
		{
			t1_codes[t1_codes.size] = code;
			if ( maps\_bz_state::bz_state_has_perk_t2( player, pid ) )
			{
				t2_codes[t2_codes.size] = code;
			}
		}
	}

	apex_ids = maps\_bz_rules::bz_get_apex_perk_ids();
	apex_codes = [];
	for ( i = 0; i < apex_ids.size; i++ )
	{
		aid = apex_ids[i];
		acode = bz_gauntlet_apex_to_code( aid );
		if ( acode == "" )
		{
			continue;
		}
		if ( maps\_bz_state::bz_state_has_apex( player, aid ) )
		{
			apex_codes[apex_codes.size] = acode;
		}
	}

	if ( t1_codes.size == 0 && t2_codes.size == 0 && apex_codes.size == 0 )
	{
		return "";
	}

	return bz_gauntlet_join_csv( t1_codes ) + "|" + bz_gauntlet_join_csv( t2_codes ) + "|" + bz_gauntlet_join_csv( apex_codes );
}

parse_perks_record( raw )
{
	rec = SpawnStruct();
	rec.t1 = [];
	rec.t2 = [];
	rec.apex = [];

	if ( !IsDefined( raw ) || raw == "" )
	{
		return rec;
	}

	parts = StrTok( "" + raw, "|" );
	if ( parts.size < 3 )
	{
		return rec;
	}

	if ( parts[0] != "-" && parts[0] != "" )
	{
		toks = StrTok( parts[0], "," );
		for ( i = 0; i < toks.size; i++ )
		{
			// #306: old Standard Lucky owners keep one Apex Lucky, never Lucky II.
			if ( bz_normalize_id( toks[i] ) == "lk" )
			{
				if ( !bz_gauntlet_array_contains( rec.apex, "lucky" ) )
				{
					rec.apex[rec.apex.size] = "lucky";
				}
				continue;
			}
			pid = bz_gauntlet_code_to_perk( toks[i] );
			if ( pid != "" && !bz_gauntlet_array_contains( rec.t1, pid ) )
			{
				rec.t1[rec.t1.size] = pid;
			}
		}
	}

	if ( parts[1] != "-" && parts[1] != "" )
	{
		toks = StrTok( parts[1], "," );
		for ( i = 0; i < toks.size; i++ )
		{
			pid = bz_gauntlet_code_to_perk( toks[i] );
			if ( pid != "" && !bz_gauntlet_array_contains( rec.t2, pid ) )
			{
				rec.t2[rec.t2.size] = pid;
			}
		}
	}

	if ( parts[2] != "-" && parts[2] != "" )
	{
		toks = StrTok( parts[2], "," );
		for ( i = 0; i < toks.size; i++ )
		{
			aid = bz_gauntlet_code_to_apex( toks[i] );
			if ( aid != "" && !bz_gauntlet_array_contains( rec.apex, aid ) )
			{
				rec.apex[rec.apex.size] = aid;
			}
		}
	}

	return rec;
}

// Encodes held primaries as comma-separated "<code>:<tier>" pairs. The plain starting pistol is left
// out (every Stage issues one); a Pack-a-Punched pistol is carried.
encode_weapons_record( player )
{
	if ( !bz_gauntlet_player_is_alive_non_spectator( player ) )
	{
		return "";
	}

	is_downed = bz_gauntlet_player_is_downed( player );
	primaries = player GetWeaponsListPrimaries();
	if ( is_downed && IsDefined( player.weaponInventory ) && player.weaponInventory.size > 0 )
	{
		primaries = player.weaponInventory;
	}
	if ( !IsDefined( primaries ) )
	{
		return "";
	}

	if ( !is_downed )
	{
		bz_gauntlet_prune_stand_ins( player, primaries );
	}
	primaries = bz_gauntlet_in_acquisition_order( player, primaries );
	elements_on = bz_elements_enabled();
	tokens = [];
	for ( i = 0; i < primaries.size; i++ )
	{
		weapon = primaries[i];
		code = bz_gauntlet_weapon_to_code( weapon );
		if ( code != "" && !elements_on )
		{
			continue;
		}
		if ( code == "" )
		{
			code = bz_gauntlet_stock_weapon_to_code( player, weapon );
		}
		if ( code == "" )
		{
			continue;
		}

		tier = maps\_bz_rules::bz_get_custom_pap_tier_from_weapon( weapon );
		if ( bz_is_weapon_double_pap( player, weapon ) )
		{
			tier = 2;
		}
		else if ( tier < 1 && ( maps\_bz_pap::bz_pap_is_scripted_single_pap( player, weapon ) ||
			maps\_bz_stations::bz_stations_is_weapon_pap( player, weapon ) ) )
		{
			tier = 1;
		}
		if ( code == "pc" && tier < 1 )
		{
			continue;
		}
		tokens[tokens.size] = code + ":" + tier;
	}

	if ( tokens.size == 0 )
	{
		return "";
	}
	return bz_gauntlet_join_csv( tokens );
}

parse_weapons_record( raw )
{
	records = [];
	if ( !IsDefined( raw ) || raw == "" )
	{
		return records;
	}

	bz_gauntlet_ensure_stock_families();
	seen = [];
	tokens = StrTok( raw, "," );
	for ( i = 0; i < tokens.size; i++ )
	{
		pair = StrTok( tokens[i], ":" );
		// StrTok skips empty fields, so compare the complete token as well.
		if ( pair.size != 2 || tokens[i] != pair[0] + ":" + pair[1] )
		{
			continue;
		}
		code = pair[0];
		weapon = bz_gauntlet_code_to_weapon( code );
		tier = pair[1];
		if ( weapon == "" && !IsDefined( level.gauntlet_stock_names[code] ) )
		{
			continue;
		}
		if ( IsDefined( seen[code] ) || ( tier != "0" && tier != "1" && tier != "2" ) )
		{
			continue;
		}

		seen[code] = true;
		rec = SpawnStruct();
		rec.code = code;
		// "" for a stock gun: which weapon that is depends on the map it is restored on.
		rec.weapon_name = weapon;
		rec.pap_tier = Int( tier );
		records[records.size] = rec;
	}
	return records;
}

// ---------------------------------------------------------------------------
// Equipment and Grenades
//
// "<code>:<count>" per item (all of them are clip-only weapons). Bouncing Betties and Monkey Bombs need the arriving map's own scripts,
// which the build installs as level function pointers on the maps that have them: Der Riese's stock Monkey
// Bomb script, and maps\_bz_monkey's port of it on the other three maps (#398). Elsewhere (Betties on Nacht,
// or a level the port never set up) the item is parked: kept in the ledger untouched, and handed back on the
// next map that has it.
// ---------------------------------------------------------------------------

bz_gauntlet_gear_to_code( weapon )
{
	norm = bz_normalize_id( weapon );
	if ( norm == "stielhandgranate" )
	{
		return "fr";
	}
	if ( norm == "bz_pap_cluster_grenade" )
	{
		return "cl";
	}
	if ( norm == "molotov" )
	{
		return "mo";
	}
	if ( norm == "zombie_cymbal_monkey" )
	{
		return "mk";
	}
	if ( norm == "mine_bouncing_betty" )
	{
		return "bt";
	}
	return "";
}

bz_gauntlet_code_to_gear( code )
{
	if ( code == "fr" )
	{
		return "stielhandgranate";
	}
	if ( code == "cl" )
	{
		return "bz_pap_cluster_grenade";
	}
	if ( code == "mo" )
	{
		return "molotov";
	}
	if ( code == "mk" )
	{
		return "zombie_cymbal_monkey";
	}
	if ( code == "bt" )
	{
		return "mine_bouncing_betty";
	}
	return "";
}

// GiveWeapon() and HasWeapon() throw for a weapon the map never precached, so this is checked first.
bz_gauntlet_gear_on_this_map( code )
{
	if ( code == "cl" )
	{
		return true; // precached by the mod on every map
	}
	if ( code == "bt" && !IsDefined( level.gauntlet_betty_setup_fn ) )
	{
		return false;
	}
	if ( code == "mk" && !IsDefined( level.gauntlet_give_monkeys_fn ) )
	{
		return false;
	}
	return IsDefined( level.zombie_weapons ) && IsDefined( level.zombie_weapons[bz_gauntlet_code_to_gear( code )] );
}

// By code: the engine lists the frag as "Stielhandgranate" and GSC compares strings by case.
bz_gauntlet_holds_gear( player, code )
{
	weapons = player GetWeaponsList();
	for ( i = 0; i < weapons.size; i++ )
	{
		if ( bz_gauntlet_gear_to_code( weapons[i] ) == code )
		{
			return true;
		}
	}
	return false;
}

bz_gauntlet_player_is_downed( player )
{
	return IsDefined( player.revivetrigger ) ||
		( IsDefined( player.is_in_laststand ) && player.is_in_laststand ) ||
		( IsDefined( player.in_last_stand ) && player.in_last_stand );
}

encode_gear_record( player )
{
	if ( !bz_gauntlet_player_is_alive_non_spectator( player ) )
	{
		return "";
	}

	// Last stand takes every weapon away and keeps the counts in weaponAmmo.
	stored = bz_gauntlet_player_is_downed( player ) && IsDefined( player.weaponInventory ) &&
		player.weaponInventory.size > 0 && IsDefined( player.weaponAmmo );
	weapons = player GetWeaponsList();
	if ( stored )
	{
		weapons = player.weaponInventory;
	}

	seen = [];
	tokens = [];
	for ( i = 0; i < weapons.size; i++ )
	{
		weapon = weapons[i];
		code = bz_gauntlet_gear_to_code( weapon );
		if ( code == "" || IsDefined( seen[code] ) )
		{
			continue;
		}
		clip = 0;
		if ( !stored )
		{
			clip = player GetWeaponAmmoClip( weapon );
		}
		else if ( IsDefined( player.weaponAmmo[weapon] ) )
		{
			clip = player.weaponAmmo[weapon]["clip"];
		}
		seen[code] = true;
		tokens[tokens.size] = code + ":" + clip;
	}

	// Used up but owned: stock hands out more each round.
	if ( IsDefined( player.has_betties ) && !IsDefined( seen["bt"] ) )
	{
		seen["bt"] = true;
		tokens[tokens.size] = "bt:0";
	}

	if ( IsDefined( player.gauntlet_parked_gear ) )
	{
		keys = GetArrayKeys( player.gauntlet_parked_gear );
		for ( i = 0; i < keys.size; i++ )
		{
			code = keys[i];
			// Retire the old count as soon as the inventory cache sees a replacement.
			// An emptied grenade can leave GetWeaponsList() before Stage Clear.
			if ( IsDefined( seen[code] ) || ( code == "mk" && IsDefined( seen["mo"] ) ) )
			{
				player.gauntlet_parked_gear[code] = undefined;
				continue;
			}
			if ( !IsDefined( player.gauntlet_parked_gear[code] ) )
			{
				continue;
			}
			tokens[tokens.size] = player.gauntlet_parked_gear[code];
		}
	}

	if ( tokens.size == 0 )
	{
		return "";
	}
	return bz_gauntlet_join_csv( tokens );
}

parse_gear_record( raw )
{
	records = [];
	if ( !IsDefined( raw ) || raw == "" )
	{
		return records;
	}

	seen = [];
	tokens = StrTok( raw, "," );
	for ( i = 0; i < tokens.size; i++ )
	{
		parts = StrTok( tokens[i], ":" );
		if ( parts.size != 2 || bz_gauntlet_code_to_gear( parts[0] ) == "" || IsDefined( seen[parts[0]] ) )
		{
			continue;
		}
		rec = SpawnStruct();
		rec.code = parts[0];
		rec.clip = Int( parts[1] );
		// Rejects anything that is not exactly "<code>:<count>".
		if ( rec.clip < 0 || tokens[i] != rec.code + ":" + rec.clip )
		{
			continue;
		}
		seen[rec.code] = true;
		rec.weapon = bz_gauntlet_code_to_gear( rec.code );
		records[records.size] = rec;
	}
	return records;
}

restore_gear_record( player, raw )
{
	if ( !bz_gauntlet_player_is_alive_non_spectator( player ) )
	{
		return;
	}

	records = parse_gear_record( raw );
	player.gauntlet_parked_gear = [];
	player.gauntlet_parked_time = GetTime();
	// The STATUS line reads Parked Equipment through this pointer (zero cross-file refs).
	level.bz_gauntlet_parked_labels_fn = ::bz_gauntlet_parked_labels;
	carries_frags = false;
	for ( i = 0; i < records.size; i++ )
	{
		if ( records[i].code == "fr" )
		{
			carries_frags = true;
		}
	}

	for ( i = 0; i < records.size; i++ )
	{
		rec = records[i];
		if ( !bz_gauntlet_gear_on_this_map( rec.code ) )
		{
			player.gauntlet_parked_gear[rec.code] = rec.code + ":" + rec.clip;
			bz_gauntlet_tell_parked( player, rec.code, rec.clip );
			continue;
		}
		bz_gauntlet_give_gear( player, rec, carries_frags );
	}

	if ( maps\_bz_pap::bz_grenadier_has( player ) )
	{
		// Grenadier fills a grenade type it has just been given to its doubled cap.
		maps\_bz_pap::bz_grenadier_tick( player, "carryover" );
	}
}

bz_gauntlet_give_gear( player, rec, carries_frags )
{
	if ( rec.code == "cl" )
	{
		if ( !bz_pap_enabled() || !IsDefined( player.bz_pap_cluster ) || !player.bz_pap_cluster )
		{
			return;
		}
		if ( !carries_frags && bz_gauntlet_holds_gear( player, "fr" ) )
		{
			// The upgrade swaps the issued frags out; stock hands new ones out next round.
			player TakeWeapon( "stielhandgranate" );
			maps\_bz_pap::bz_grenadier_forget_pool( player, "frag" );
		}
	}

	if ( rec.code == "bt" )
	{
		if ( !IsDefined( player.has_betties ) )
		{
			player.has_betties = 1;
			player thread [[ level.gauntlet_betty_setup_fn ]]();
			trigs = GetEntArray( "betty_purchase", "targetname" );
			for ( i = 0; i < trigs.size; i++ )
			{
				trigs[i] SetInvisibleToPlayer( player );
			}
		}
	}
	else if ( !bz_gauntlet_holds_gear( player, rec.code ) )
	{
		if ( rec.code == "mk" )
		{
			player [[ level.gauntlet_give_monkeys_fn ]]();
		}
		else
		{
			player GiveWeapon( rec.weapon );
		}
	}

	if ( rec.code != "bt" && maps\_bz_pap::bz_grenadier_has( player ) )
	{
		return; // Grenadier owns the counts
	}
	player SetWeaponAmmoClip( rec.weapon, rec.clip );
}

// "2 Monkey Bombs kept for the next map": what is parked, how many, and that it comes back (#388).
// Every map has Monkey Bombs since #398, so they park only on a level the port never set up. Betties are
// parked only on Nacht, and every other map has them.
bz_gauntlet_parked_label( code, count )
{
	if ( code == "mk" )
	{
		name = "Monkey Bombs";
		if ( count == 1 )
		{
			name = "Monkey Bomb";
		}
		return count + " " + name + " kept for the next map";
	}
	if ( code == "bt" )
	{
		name = "Bouncing Betties";
		if ( count == 1 )
		{
			name = "Bouncing Betty";
		}
		return count + " " + name + " kept for the next map";
	}
	return "";
}

// The player's Parked Equipment labels, Monkey Bombs first, for the STATUS line.
bz_gauntlet_parked_labels( player )
{
	labels = [];
	if ( !IsDefined( player ) || !IsDefined( player.gauntlet_parked_gear ) )
	{
		return labels;
	}
	codes = [];
	codes[0] = "mk";
	codes[1] = "bt";
	for ( i = 0; i < codes.size; i++ )
	{
		if ( !IsDefined( player.gauntlet_parked_gear[codes[i]] ) )
		{
			continue;
		}
		if ( codes[i] == "mk" && bz_gauntlet_holds_gear( player, "mo" ) )
		{
			continue; // traded away for Molotovs, as encode_gear_record does
		}
		parts = StrTok( player.gauntlet_parked_gear[codes[i]], ":" );
		if ( parts.size != 2 )
		{
			continue;
		}
		label = bz_gauntlet_parked_label( codes[i], Int( parts[1] ) );
		if ( label != "" )
		{
			labels[labels.size] = label;
		}
	}
	return labels;
}

bz_gauntlet_tell_parked( player, code, count )
{
	label = bz_gauntlet_parked_label( code, count );
	if ( label == "" )
	{
		return;
	}
	player thread maps\_bz_hooks::bz_tell_after_spawn_in( "Not on this map: " + label );
}

// Squad Companions as <tier>:<hire id> ("0:1,3:4"). The Companions module installs the pointer at
// registration (zero cross-file refs); a bled-out owner keeps the squad, so this is not alive-only.
encode_companions_record( player )
{
	if ( !IsDefined( level.bz_companions_encode_fn ) )
	{
		return "";
	}
	return [[ level.bz_companions_encode_fn ]]( player );
}

// ---------------------------------------------------------------------------
// Host Dvar Ledger Helpers (Keyed by maps\_gauntlet_state::make_player_key)
// ---------------------------------------------------------------------------

upsert_dvar_entry( dvar_name, player_key, value_str )
{
	if ( !IsDefined( player_key ) || player_key == "" )
	{
		return false;
	}

	val = "";
	if ( IsDefined( value_str ) )
	{
		val = "" + value_str;
	}

	raw_ledger = GetDvar( dvar_name );
	keys = [];
	vals = [];
	found = false;

	if ( raw_ledger != "" )
	{
		entries = StrTok( raw_ledger, ";" );
		for ( i = 0; i < entries.size; i++ )
		{
			pair = StrTok( entries[i], "=" );
			if ( pair.size != 2 )
			{
				continue;
			}
			ekey = pair[0];
			eval = pair[1];
			if ( ekey == player_key )
			{
				found = true;
				if ( val != "" )
				{
					idx = keys.size;
					keys[idx] = ekey;
					vals[idx] = val;
				}
			}
			else if ( ekey != "" && eval != "" )
			{
				idx = keys.size;
				keys[idx] = ekey;
				vals[idx] = eval;
			}
		}
	}

	if ( !found && val != "" )
	{
		idx = keys.size;
		keys[idx] = player_key;
		vals[idx] = val;
	}

	serialized = "";
	for ( i = 0; i < keys.size; i++ )
	{
		chunk = keys[i] + "=" + vals[i];
		if ( serialized == "" )
		{
			serialized = chunk;
		}
		else
		{
			serialized = serialized + ";" + chunk;
		}
	}

	SetDvar( dvar_name, serialized );
	return true;
}

get_dvar_entry( dvar_name, player_key )
{
	if ( !IsDefined( player_key ) || player_key == "" )
	{
		return "";
	}

	raw_ledger = GetDvar( dvar_name );
	if ( raw_ledger == "" )
	{
		return "";
	}

	entries = StrTok( raw_ledger, ";" );
	for ( i = 0; i < entries.size; i++ )
	{
		pair = StrTok( entries[i], "=" );
		if ( pair.size == 2 && pair[0] == player_key )
		{
			return pair[1];
		}
	}
	return "";
}

get_player_ledger_identity( player )
{
	identity = SpawnStruct();
	identity.guid = maps\_gauntlet_mode::get_player_guid( player );
	identity.name = maps\_gauntlet_mode::get_player_name( player );
	identity.key = maps\_gauntlet_state::make_player_key( identity.guid, identity.name );
	return identity;
}

// A GUID joiner may share a display name with a still-connected LAN player.
claim_player_progress( name_key, guid_key )
{
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		identity = get_player_ledger_identity( players[i] );
		if ( identity.key == name_key )
		{
			return false;
		}
	}

	// A join reward can claim the points before spawn. Move the other
	// records at the same time so the bridge and Boons see the new key.
	ledgers = StrTok( "gauntlet_bz_perm;gauntlet_bz_perks;gauntlet_bz_weapons;" +
		"gauntlet_bz_gear;gauntlet_bz_companions;gauntlet_boons", ";" );
	for ( i = 0; i < ledgers.size; i++ )
	{
		ledger = ledgers[i];
		value = get_dvar_entry( ledger, name_key );
		if ( value == "" )
		{
			continue;
		}
		upsert_dvar_entry( ledger, name_key, "" );
		// Prefer a newer GUID record, but always retire the claimed name.
		if ( get_dvar_entry( ledger, guid_key ) == "" )
		{
			upsert_dvar_entry( ledger, guid_key, value );
		}

		// Changing keys during Prep must not grant another pick.
		if ( ledger == "gauntlet_boons" && IsDefined( level.gauntlet_boon_spent ) &&
			IsDefined( level.gauntlet_boon_spent[name_key] ) )
		{
			level.gauntlet_boon_spent[guid_key] = true;
			level.gauntlet_boon_spent[name_key] = undefined;
		}
	}
	return true;
}

record_player_bz_state( player_guid, player_name, perm_str, perks_str, weapons_str, companions_str, gear_str )
{
	key = maps\_gauntlet_state::make_player_key( player_guid, player_name );
	if ( key == "" )
	{
		return false;
	}

	upsert_dvar_entry( "gauntlet_bz_perm", key, perm_str );
	upsert_dvar_entry( "gauntlet_bz_perks", key, perks_str );
	upsert_dvar_entry( "gauntlet_bz_weapons", key, weapons_str );
	upsert_dvar_entry( "gauntlet_bz_companions", key, companions_str );
	upsert_dvar_entry( "gauntlet_bz_gear", key, gear_str );
	return true;
}

// ---------------------------------------------------------------------------
// Stage Snapshot, Restore & Transition Cleanup Seams
// ---------------------------------------------------------------------------

snapshot_player_bz_state( player, current_map )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return false;
	}

	identity = get_player_ledger_identity( player );
	player_key = identity.key;
	if ( player_key == "" )
	{
		return false;
	}

	perm_str = encode_perm_record( player );
	if ( IsDefined( player.gauntlet_bz_restore_pending ) && player.gauntlet_bz_restore_pending )
	{
		if ( perm_str == "" )
		{
			perm_str = get_dvar_entry( "gauntlet_bz_perm", player_key );
		}
		perks_str = get_dvar_entry( "gauntlet_bz_perks", player_key );
		weapons_str = get_dvar_entry( "gauntlet_bz_weapons", player_key );
		companions_str = get_dvar_entry( "gauntlet_bz_companions", player_key );
		gear_str = get_dvar_entry( "gauntlet_bz_gear", player_key );
	}
	else
	{
		perks_str = encode_perks_record( player );
		weapons_str = encode_weapons_record( player );
		companions_str = encode_companions_record( player );
		gear_str = encode_gear_record( player );
	}
	record_player_bz_state( identity.guid, identity.name, perm_str, perks_str, weapons_str, companions_str, gear_str );

	map_label = "";
	if ( IsDefined( current_map ) )
	{
		map_label = "" + current_map;
	}

	perm_log = "none";
	if ( perm_str != "" )
	{
		perm_log = perm_str;
	}
	perks_log = "none";
	if ( perks_str != "" )
	{
		perks_log = perks_str;
	}
	companions_log = "none";
	if ( companions_str != "" )
	{
		companions_log = companions_str;
	}
	gear_log = "none";
	if ( gear_str != "" )
	{
		gear_log = gear_str;
	}
	weapons_log = "none";
	saved_weapons = 0;
	saved_dpap = 0;
	if ( weapons_str != "" )
	{
		weapons_log = weapons_str;
		saved_records = parse_weapons_record( weapons_str );
		saved_weapons = saved_records.size;
		for ( i = 0; i < saved_records.size; i++ )
		{
			if ( saved_records[i].pap_tier >= 2 )
			{
				saved_dpap++;
			}
		}
	}

	fields = [];
	fields[0] = bz_log_kv( "player", player_key );
	fields[1] = bz_log_kv( "map", map_label );
	fields[2] = bz_log_kv( "perm", perm_log );
	fields[3] = bz_log_kv( "perks", perks_log );
	fields[4] = bz_log_kv( "companions", companions_log );
	fields[5] = bz_log_kv( "gear", gear_log );
	fields[6] = bz_log_kv( "weapons", weapons_log );
	fields[7] = bz_log_kv( "bz_weapons", saved_weapons );
	fields[8] = bz_log_kv( "bz_dpap", saved_dpap );
	bz_log_emit( "GAUNTLET_BZ_SAVED", bz_log_join( fields ) );
	return true;
}

save_all_players_bz_state( current_map )
{
	if ( !bz_enabled() )
	{
		return;
	}

	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		snapshot_player_bz_state( players[i], current_map );
	}
}

// Preserve Elemental Weapons already held and every weapon in `carried`. Prefer replacing the spawn
// pistol when a carried primary needs a slot.
bz_gauntlet_make_primary_room( player, max_primaries, carried )
{
	primaries = player GetWeaponsListPrimaries();
	if ( !IsDefined( primaries ) || primaries.size < max_primaries )
	{
		return true;
	}
	if ( primaries.size > max_primaries )
	{
		return false;
	}

	replace = "";
	for ( i = 0; i < primaries.size; i++ )
	{
		weapon = primaries[i];
		if ( IsDefined( carried[weapon] ) )
		{
			continue;
		}
		if ( weapon == "colt" || weapon == "zombie_colt" || weapon == "m9" )
		{
			replace = weapon;
			break;
		}
		if ( replace == "" && !IsSubStr( weapon, "bz_" ) )
		{
			replace = weapon;
		}
	}
	if ( replace == "" )
	{
		return false;
	}

	player TakeWeapon( replace );
	return !player HasWeapon( replace );
}

restore_weapons_record( player, raw )
{
	applied = SpawnStruct();
	applied.weapons = 0;
	applied.dpap = 0;
	if ( !bz_gauntlet_player_is_alive_non_spectator( player ) )
	{
		return applied;
	}

	records = parse_weapons_record( raw );
	if ( records.size == 0 )
	{
		return applied;
	}
	bz_gauntlet_resolve_weapon_records( records );

	max_primaries = maps\_bz_hooks::bz_get_max_primary_weapons( player );
	pap_enabled = bz_pap_enabled();
	if ( pap_enabled )
	{
		maps\_bz_pap::bz_pap_ensure_player_tables( player );
	}

	player.gauntlet_stand_ins = [];
	carried = [];
	order = [];
	for ( i = 0; i < records.size; i++ )
	{
		rec = records[i];
		base_weapon = rec.base_weapon;
		if ( base_weapon == "" )
		{
			continue;
		}

		weapon = base_weapon;
		if ( pap_enabled && rec.pap_tier >= 1 )
		{
			variant = "";
			if ( !rec.is_stock )
			{
				variant = maps\_bz_rules::bz_get_custom_pap_variant( base_weapon, rec.pap_tier );
			}
			else if ( IsDefined( level.zombie_weapons ) && IsDefined( level.zombie_weapons[base_weapon + "_upgraded"] ) )
			{
				// Der Riese and Kino can register native variants. Otherwise use scripted PaP.
				variant = base_weapon + "_upgraded";
			}
			if ( variant != "" )
			{
				weapon = variant;
			}
		}

		// Replace any lower/different variant of the same base weapon if already held
		if ( weapon != base_weapon && player HasWeapon( base_weapon ) )
		{
			player TakeWeapon( base_weapon );
		}
		if ( !player HasWeapon( weapon ) )
		{
			if ( !bz_gauntlet_make_primary_room( player, max_primaries, carried ) )
			{
				continue;
			}
			player GiveWeapon( weapon );
			if ( !player HasWeapon( weapon ) && weapon != base_weapon )
			{
				weapon = base_weapon;
				player GiveWeapon( weapon );
			}
			if ( !player HasWeapon( weapon ) )
			{
				continue;
			}
			player GiveMaxAmmo( weapon );
		}

		carried[weapon] = true;
		order[order.size] = weapon;
		if ( rec.stand_in_for != "" )
		{
			player.gauntlet_stand_ins[base_weapon] = rec.stand_in_for;
			bz_gauntlet_tell_stand_in( player, rec, base_weapon );
		}

		applied.weapons++;
		if ( pap_enabled )
		{
			// A native *_upgraded gun is its own Pack-a-Punch state; the others are flagged.
			is_native = rec.is_stock && weapon != base_weapon;
			if ( rec.pap_tier >= 1 && !is_native )
			{
				player.bz_single_pap_weapons[base_weapon] = true;
				player.bz_pap_weapons[base_weapon] = true;
				player.bz_single_pap_weapons[weapon] = true;
				player.bz_pap_weapons[weapon] = true;
			}
			if ( rec.pap_tier >= 2 )
			{
				double_pap_weapon = base_weapon;
				if ( is_native )
				{
					double_pap_weapon = weapon;
				}
				maps\_bz_state::bz_state_mark_weapon_double_pap( player, double_pap_weapon );
			}
			if ( bz_is_weapon_double_pap( player, weapon ) )
			{
				applied.dpap++;
			}
		}
		// Normalize the reserve to exact 1x/1.5x/2x/3x (GiveMaxAmmo fills to 3x maxAmmo).
		maps\_bz_pap::bz_pap_apply_reserve_ammo( player, weapon );
	}

	if ( order.size > 0 )
	{
		player.bz_primary_weapon_order = order;
		// Start the Stage with a carried gun in hand, not the pistol every Stage issues.
		if ( !IsDefined( carried[player GetCurrentWeapon()] ) )
		{
			player SwitchToWeapon( order[0] );
		}
		player thread maps\_bz_hooks::bz_draw_after_spawn_in( carried, order[0] );
	}

	bz_pap_update_hud( player );
	return applied;
}

bz_gauntlet_tell_stand_in( player, rec, stand_in )
{
	names = level.gauntlet_stock_names[rec.stand_in_for];
	missing_label = maps\_bz_stations::bz_stations_get_weapon_display_name( names[0] );
	stand_in_label = maps\_bz_stations::bz_stations_get_weapon_display_name( stand_in );
	player thread maps\_bz_hooks::bz_tell_after_spawn_in( missing_label + " is not on this map: " + stand_in_label + " until it is" );
}

restore_player_bz_state( player, current_map )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return false;
	}

	if ( IsDefined( player.gauntlet_bz_restored ) && player.gauntlet_bz_restored )
	{
		return false;
	}

	maps\_bz_hooks::bz_on_player_connect( player );
	maps\_bz_state::bz_state_ensure_init( player );

	identity = get_player_ledger_identity( player );
	player_key = identity.key;

	perm_raw = get_dvar_entry( "gauntlet_bz_perm", player_key );
	perks_raw = get_dvar_entry( "gauntlet_bz_perks", player_key );
	weapons_raw = get_dvar_entry( "gauntlet_bz_weapons", player_key );
	gear_raw = get_dvar_entry( "gauntlet_bz_gear", player_key );

	perm = parse_perm_record( perm_raw );
	perks = parse_perks_record( perks_raw );

	// 1. Restore permanent-per-Run BZ progression (Class, PaP melee/cluster, Special gear) once.
	if ( !IsDefined( player.gauntlet_bz_perm_restored ) || !player.gauntlet_bz_perm_restored )
	{
		if ( perm.class_id != "" && maps\_bz_hooks::bz_classes_enabled() )
		{
			player.bz_class = perm.class_id;
			maps\_bz_classes::bz_class_apply( player, perm.class_id );
			maps\_bz_classes::bz_class_update_hud( player );
		}

		if ( bz_pap_enabled() && perm.pap_cluster )
		{
			player.bz_pap_cluster = true;
			maps\_bz_pap::bz_pap_ensure_player_watchers( player );
			bz_pap_update_hud( player );
		}

		// The carried Melee Slot weapon (ADR-0011). An older record may own several melee weapons:
		// only the one in the slot comes back, and the slot empties to the knife if it is not owned.
		melee = "knife";
		if ( perm.melee_slot == "bowie" && perm.owns_bowie )
		{
			melee = "bowie";
		}
		else if ( bz_elements_enabled() && perm.melee_slot == "war_club" && perm.owns_war_club )
		{
			melee = "war_club";
		}
		else if ( bz_elements_enabled() && perm.melee_slot == "boomerang" && perm.owns_boomerang )
		{
			melee = "boomerang";
		}
		maps\_bz_state::bz_state_set_melee_weapon( player, melee );

		if ( bz_elements_enabled() )
		{
			if ( perm.owns_portal_grenade )
			{
				player.bz_owns_portal_grenade = true;
				maps\_bz_state::bz_state_fill_portal_charges( player );
			}
			maps\_bz_special_weapons::bz_special_sync_melee_slot_perk( player );
			maps\_bz_special_weapons::bz_special_ensure_player_watchers( player );
			maps\_bz_special_weapons::bz_special_update_hud( player );
		}
		else if ( melee == "bowie" )
		{
			player SetPerk( "specialty_altmelee" );
			player.has_altmelee = true;
		}

		player.gauntlet_bz_perm_restored = true;
	}

	// Defer alive-only BZ perks & Elemental Weapons until the player actually spawns
	// alive so mid-Stage reconnecting spectators never lose carried perks or weapons.
	if ( !bz_gauntlet_player_is_alive_non_spectator( player ) )
	{
		player.gauntlet_bz_restore_pending = true;
		maps\_bz_stations::bz_stations_sync_player_ui( player, undefined, true );
		return false;
	}

	// 2. Restore alive-only BZ perks (Standard + Tier 2 + Apex).
	t1_restored = 0;
	t2_restored = 0;
	apex_restored = 0;

	if ( maps\_bz_hooks::bz_perks_enabled() )
	{
		maps\_bz_perks::bz_perks_sync_stock_perks( player );

		for ( i = 0; i < perks.t1.size; i++ )
		{
			pid = perks.t1[i];
			player.bz_perks[pid] = true;
			maps\_bz_perks::bz_perks_apply_standard_perk( player, pid );
			t1_restored++;
		}

		for ( i = 0; i < perks.t2.size; i++ )
		{
			pid = perks.t2[i];
			if ( maps\_bz_state::bz_state_has_perk( player, pid ) )
			{
				player.bz_perks_t2[pid] = true;
				maps\_bz_perks::bz_perks_apply_perk_t2( player, pid );
				t2_restored++;
			}
		}

		for ( i = 0; i < perks.apex.size; i++ )
		{
			aid = perks.apex[i];
			player.bz_apex_perks[aid] = true;
			maps\_bz_perks::bz_perks_apply_apex_perk( player, aid );
			apex_restored++;
		}
	}

	// 3. Restore primaries after Mule Kick sets the slot cap and Double Ammo is active.
	applied_loadout = restore_weapons_record( player, weapons_raw );
	restore_gear_record( player, gear_raw );
	// After the gear: the STATUS line shows what was parked (#388). A no-op with perks off.
	maps\_bz_perks::bz_perks_update_hud( player );

	// The spawn sync ran before ownership was restored. Without this the Portal Grenade is
	// missing until the next round start, so not held in the Prep Phase.
	maps\_bz_special_weapons::bz_special_sync_portal_actionslot( player );

	// 4. Recompute composed runtime modifiers (Titan + Jugg I/II, Stamin-Up, Lightweight Heavy)
	//    and sync per-player station menu dvars with carried-over/floored Gauntlet points.
	maps\_bz_hooks::bz_recompute_player_speed( player );
	maps\_bz_hooks::bz_recompute_player_max_health( player );
	if ( IsDefined( player.maxhealth ) && Int( player.maxhealth ) > 0 )
	{
		restored_max = Int( player.maxhealth );
		player.health = restored_max;
		player.maxhealth = restored_max;
	}
	// The one Station UI sync of this spawn: the connect and spawn syncs were held for it (#294).
	player.bz_ui_sync_hold_until = undefined;
	maps\_bz_stations::bz_stations_sync_player_ui( player, undefined, true );
	player.gauntlet_bz_restore_pending = false;
	player.bz_deferred_restore_fn = undefined;
	player.gauntlet_bz_restored = true;

	map_label = "";
	if ( IsDefined( current_map ) )
	{
		map_label = "" + current_map;
	}
	applied_cls = maps\_bz_state::bz_state_get_class( player );
	cls_label = "none";
	if ( IsDefined( applied_cls ) && applied_cls != "" )
	{
		cls_label = applied_cls;
	}
	applied_wc = maps\_bz_state::bz_state_owns_war_club( player );
	applied_melee = maps\_bz_state::bz_state_get_melee_slot( player );
	if ( !IsDefined( applied_melee ) || applied_melee == "" )
	{
		applied_melee = "knife";
	}
	applied_weapons_log = "none";
	applied_weapons_str = encode_weapons_record( player );
	if ( applied_weapons_str != "" )
	{
		applied_weapons_log = applied_weapons_str;
	}

	fields = [];
	fields[0] = bz_log_kv( "player", player_key );
	fields[1] = bz_log_kv( "label", maps\_bz_hooks::bz_get_player_label( player ) );
	fields[2] = bz_log_kv( "map", map_label );
	fields[3] = bz_log_kv( "class", cls_label );
	fields[4] = bz_log_kv( "t1", t1_restored );
	fields[5] = bz_log_kv( "t2", t2_restored );
	fields[6] = bz_log_kv( "apex", apex_restored );
	fields[7] = bz_log_kv( "war_club", maps\_bz_hooks::bz_bool_int( applied_wc ) );
	fields[8] = bz_log_kv( "brawler", maps\_bz_state::bz_state_get_brawler_tier( player ) );
	fields[9] = bz_log_kv( "melee_slot", applied_melee );
	applied_gear_log = "none";
	applied_gear_str = encode_gear_record( player );
	if ( applied_gear_str != "" )
	{
		applied_gear_log = applied_gear_str;
	}
	fields[10] = bz_log_kv( "gear", applied_gear_log );
	fields[11] = bz_log_kv( "weapons", applied_weapons_log );
	fields[12] = bz_log_kv( "bz_weapons", applied_loadout.weapons );
	fields[13] = bz_log_kv( "bz_dpap", applied_loadout.dpap );
	bz_log_emit( "GAUNTLET_BZ_RESTORED", bz_log_join( fields ) );

	// Last, and in a thread of its own: a Companion model the engine rejects must not end this one,
	// which runs inside round_start().
	companions_raw = get_dvar_entry( "gauntlet_bz_companions", player_key );
	if ( companions_raw != "" && IsDefined( level.bz_companions_restore_fn ) )
	{
		level thread [[ level.bz_companions_restore_fn ]]( player, companions_raw );
	}
	return true;
}

// Closes any open Base Zombies station menu on all players at Stage Clear
// so nobody stays trapped inside a station popup during the celebration/transition.
close_all_bz_station_menus()
{
	if ( !bz_enabled() )
	{
		return 0;
	}

	closed = 0;
	players = GetPlayers();
	if ( IsDefined( players ) )
	{
		for ( i = 0; i < players.size; i++ )
		{
			p = players[i];
			if ( IsDefined( p ) && IsDefined( p.bz_station_open ) && p.bz_station_open )
			{
				p.bz_station_open = false;
				p.bz_active_station_id = "";
				p.bz_active_station_menu = "";
				p closeMenu();
				closed++;
			}
		}
	}
	return closed;
}

// ---------------------------------------------------------------------------
// Local Forwarding Helpers (Reduce WaW 1.7 Compiler Precache Entries)
// ---------------------------------------------------------------------------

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

bz_enabled()
{
	return maps\_bz_hooks::bz_enabled();
}

bz_elements_enabled()
{
	return maps\_bz_hooks::bz_elements_enabled();
}

bz_pap_enabled()
{
	return maps\_bz_hooks::bz_pap_enabled();
}

bz_is_weapon_double_pap( player, weapon )
{
	return maps\_bz_state::bz_state_is_weapon_double_pap( player, weapon );
}

bz_pap_update_hud( player )
{
	maps\_bz_pap::bz_pap_update_hud( player );
}
