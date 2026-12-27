// Mystery Box weapon union for Base Zombies (Base Zombies ADR-0012).
//
// In Enhanced Mode and Zombie Gauntlet (bz_enabled), every Stock Map's Mystery Box offers every gun
// family from all four maps' boxes and walls, plus the special primaries (Acid Sprayer, Cryo Cannon,
// Multi-Crossbow) when the Elements gate is open:
//   - A pre_init hook precaches this map's imports (bz_box_import_rows) and, on Nacht and Verruckt, the
//     stock electrical FX the chain port plays (no FX added to mod.ff).
//   - An init hook registers the imports in level.zombie_weapons / level.zombie_include_weapons, so
//     wall, box, Pack-a-Punch and Gauntlet carryover code all see them, and sets the level pointers
//     the build-patched stock treasure_chest_ChooseRandomWeapon(), ChooseWeightedRandomWeapon() and
//     treasure_chest_give_weapon() call (level.bz_box_choose_fn, level.bz_box_on_give_fn).
//   - On Nacht and Verruckt, whose scripts have no Wunderwaffe, a port of the stock chain runs from the
//     shared actor-damage hook.
//   - #398: on Nacht, Verruckt and Shi No Numa the same hooks precache and register Der Riese's Monkey Bomb
//     (bz_box_equipment_rows) as equipment, never a box gun, so Gauntlet carryover hands it out there.
//     maps\_bz_monkey runs its throw and lure.
// Classic Mode never reaches any of this: the hooks are gated, the pointers stay undefined, and the
// stock list, limits and odds stay.
//
// Cross-file references: none. maps\_bz_hooks hands bz_box_register() a struct of its own function
// pointers (bz_box_api), and the test seam publishes level.bz_test_box_force_fn, so the box adds no
// entries to WaW 1.7's MAX_PRECACHE_ENTRIES table.
//
// scripts/box_weapons.py holds the same import table; tests/test_bz_box.py keeps them in step.
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach; endon only in child threads).

// api: SpawnStruct with register_hook, enabled, elements_enabled, pap_enabled, map_name, player_label,
// kv, join, emit (maps\_bz_hooks function pointers). Idempotent.
bz_box_register( api )
{
	if ( IsDefined( level.bz_box_registered ) && level.bz_box_registered )
	{
		return;
	}
	level.bz_box_registered = true;
	level.bz_box_api = api;

	hooks = [];
	fns = [];
	hooks[0] = "pre_init";
	fns[0] = ::bz_box_precache;
	hooks[1] = "init";
	fns[1] = ::bz_box_register_imports;
	hooks[2] = "actor_damage";
	fns[2] = ::bz_box_on_actor_damage;
	for ( i = 0; i < hooks.size; i++ )
	{
		[[ api.register_hook ]]( hooks[i], fns[i], "core" );
	}
}

bz_box_enabled()
{
	if ( !IsDefined( level.bz_box_api ) )
	{
		return false;
	}
	return [[ level.bz_box_api.enabled ]]();
}

bz_box_elements_enabled()
{
	if ( !IsDefined( level.bz_box_api ) )
	{
		return false;
	}
	return [[ level.bz_box_api.elements_enabled ]]();
}

// The special primaries' _pap1 / _pap2 tiers are precached only with both the Elements and the
// Pack-a-Punch gates open (maps\_bz_hooks::bz_precache_element_weapons).
bz_box_custom_pap_precached()
{
	if ( !IsDefined( level.bz_box_api ) || !bz_box_elements_enabled() )
	{
		return false;
	}
	return [[ level.bz_box_api.pap_enabled ]]();
}

bz_box_map_name()
{
	if ( !IsDefined( level.bz_box_api ) )
	{
		return tolower( GetDvar( "mapname" ) );
	}
	return [[ level.bz_box_api.map_name ]]();
}

bz_box_kv( key, value )
{
	return [[ level.bz_box_api.kv ]]( key, value );
}

bz_box_player_label( player )
{
	return [[ level.bz_box_api.player_label ]]( player );
}

bz_box_emit( event_type, fields )
{
	[[ level.bz_box_api.emit ]]( event_type, [[ level.bz_box_api.join ]]( fields ) );
}

bz_box_bool_int( flag )
{
	if ( IsDefined( flag ) && flag )
	{
		return 1;
	}
	return 0;
}

// ---------------------------------------------------------------------------
// Tables (mirrored in scripts/box_weapons.py)
// ---------------------------------------------------------------------------

// "<weapon>|<Gauntlet family code>|<stock _upgraded weapon registered with it, or ->"
bz_box_import_rows( map_name )
{
	rows = [];
	if ( map_name == "nazi_zombie_prototype" )
	{
		rows[rows.size] = "zombie_type99_rifle|t9|-";
		rows[rows.size] = "zombie_type100_smg|t1|-";
		rows[rows.size] = "zombie_ppsh|pp|-";
		rows[rows.size] = "bar_bipod|bb|-";
		rows[rows.size] = "tesla_gun|tg|-";
	}
	else if ( map_name == "nazi_zombie_asylum" )
	{
		rows[rows.size] = "zombie_type99_rifle|t9|-";
		rows[rows.size] = "zombie_type100_smg|t1|-";
		rows[rows.size] = "kar98k_scoped_zombie|ks|-";
		rows[rows.size] = "tesla_gun|tg|-";
	}
	else if ( map_name == "nazi_zombie_sumpf" )
	{
		rows[rows.size] = "kar98k|k9|-";
		rows[rows.size] = "springfield|sp|-";
		rows[rows.size] = "kar98k_scoped_zombie|ks|-";
		rows[rows.size] = "bar_bipod|bb|-";
	}
	else if ( map_name == "nazi_zombie_factory" )
	{
		rows[rows.size] = "springfield|sp|-";
		rows[rows.size] = "kar98k_scoped_zombie|ks|kar98k_scoped_zombie_upgraded";
		rows[rows.size] = "zombie_type99_rifle|t9|zombie_type99_rifle_upgraded";
		rows[rows.size] = "zombie_doublebarrel_sawed|ds|zombie_doublebarrel_sawed_upgraded";
		rows[rows.size] = "bar_bipod|bb|-";
	}
	return rows;
}

// #398: equipment a map imports (mirrors box_weapons.equipment_imports): precached and registered, never
// offered by the box. Der Riese registers its own Monkey Bomb.
bz_box_equipment_rows( map_name )
{
	rows = [];
	if ( map_name == "nazi_zombie_prototype" || map_name == "nazi_zombie_asylum" || map_name == "nazi_zombie_sumpf" )
	{
		rows[rows.size] = "zombie_cymbal_monkey";
	}
	return rows;
}

bz_box_special_primaries()
{
	weaps = [];
	weaps[0] = "bz_acid_sprayer";
	weaps[1] = "bz_cryo_cannon";
	weaps[2] = "bz_multi_crossbow";
	return weaps;
}

// Weight groups (Base Zombies ADR-0012 decision 4, amended by #308; starting tuning). A gun weighs its group's weight.
// Each name a Stock Map gives a gun is in one group. The carbine, bolt-action and sniper group weighs 3, the fallback
// below, so it is not listed. Mirrored in scripts/box_weapons.py (WEIGHT_GROUPS); tests/test_bz_box.py pins both.
bz_box_group_automatic()
{
	// Weight 6: SMGs, assault rifles, LMGs, shotguns, pistols.
	weaps = [];
	weaps[weaps.size] = "sw_357";
	weaps[weaps.size] = "zombie_sw_357";
	weaps[weaps.size] = "thompson";
	weaps[weaps.size] = "zombie_thompson";
	weaps[weaps.size] = "mp40";
	weaps[weaps.size] = "zombie_mp40";
	weaps[weaps.size] = "ppsh";
	weaps[weaps.size] = "zombie_ppsh";
	weaps[weaps.size] = "zombie_type100_smg";
	weaps[weaps.size] = "stg44";
	weaps[weaps.size] = "zombie_stg44";
	weaps[weaps.size] = "fg42_bipod";
	weaps[weaps.size] = "zombie_fg42";
	weaps[weaps.size] = "bar";
	weaps[weaps.size] = "zombie_bar";
	weaps[weaps.size] = "bar_bipod";
	weaps[weaps.size] = "mg42_bipod";
	weaps[weaps.size] = "zombie_mg42";
	weaps[weaps.size] = "30cal_bipod";
	weaps[weaps.size] = "zombie_30cal";
	weaps[weaps.size] = "shotgun";
	weaps[weaps.size] = "zombie_shotgun";
	weaps[weaps.size] = "doublebarrel";
	weaps[weaps.size] = "zombie_doublebarrel";
	weaps[weaps.size] = "doublebarrel_sawed_grip";
	weaps[weaps.size] = "zombie_doublebarrel_sawed";
	return weaps;
}

bz_box_group_special()
{
	// Weight 2: the Wonder Weapons that are also the mod's special primaries.
	weaps = [];
	weaps[weaps.size] = "bz_acid_sprayer";
	weaps[weaps.size] = "bz_multi_crossbow";
	return weaps;
}

bz_box_group_wonder()
{
	// Weight 1: Ray Gun, Wunderwaffe, Cryo Cannon.
	weaps = [];
	weaps[weaps.size] = "ray_gun";
	weaps[weaps.size] = "tesla_gun";
	weaps[weaps.size] = "bz_cryo_cannon";
	return weaps;
}

// The weight of a box gun by its group. A gun in no group weighs 3, as the marksman group does.
bz_box_weight( weapon )
{
	if ( bz_box_array_contains( bz_box_group_automatic(), weapon ) )
	{
		return 6;
	}
	if ( bz_box_array_contains( bz_box_group_special(), weapon ) )
	{
		return 2;
	}
	if ( bz_box_array_contains( bz_box_group_wonder(), weapon ) )
	{
		return 1;
	}
	return 3;
}

// Squad-wide holders allowed at once; -1 = no limit, 0 = never from the box.
bz_box_limit( weapon )
{
	if ( weapon == "tesla_gun" || weapon == "m2_flamethrower_zombie" )
	{
		return 1;
	}
	if ( weapon == "zombie_colt" )
	{
		return 0;
	}
	return -1;
}

// Never a box gun in Enhanced Mode: the starting pistol, wall equipment, the Boomerang (a melee wall
// buy), PaP guns and variants, and the item-slot Special Weapons.
bz_box_is_excluded( weapon )
{
	if ( !IsDefined( weapon ) || weapon == "" || weapon == "none" )
	{
		return true;
	}
	if ( weapon == "zombie_colt" || weapon == "mine_bouncing_betty" || weapon == "bz_blade_boomerang" )
	{
		return true;
	}
	if ( IsSubStr( weapon, "_upgraded" ) || IsSubStr( weapon, "_pap1" ) || IsSubStr( weapon, "_pap2" ) )
	{
		return true;
	}
	if ( weapon == "bz_portal_grenade" || weapon == "bz_war_club" || weapon == "bz_war_club_pap" ||
		weapon == "bz_pap_knife" || weapon == "bz_pap_bowie" || weapon == "bz_pap_cluster_grenade" )
	{
		return true;
	}
	return false;
}

// ---------------------------------------------------------------------------
// Precache and registration
// ---------------------------------------------------------------------------

bz_box_split_row( row )
{
	parts = StrTok( row, "|" );
	rec = SpawnStruct();
	rec.weapon = parts[0];
	rec.code = parts[1];
	rec.upgraded = "";
	if ( parts.size > 2 && parts[2] != "-" )
	{
		rec.upgraded = parts[2];
	}
	return rec;
}

bz_box_needs_tesla_port( map_name )
{
	return map_name == "nazi_zombie_prototype" || map_name == "nazi_zombie_asylum";
}

// pre_init hook (bz_pre_init, still inside the precache window). Noop in Classic.
bz_box_precache()
{
	if ( !bz_box_enabled() )
	{
		return;
	}
	if ( IsDefined( level.bz_box_precached ) && level.bz_box_precached )
	{
		return;
	}
	level.bz_box_precached = true;

	map_name = bz_box_map_name();
	rows = bz_box_import_rows( map_name );
	for ( i = 0; i < rows.size; i++ )
	{
		rec = bz_box_split_row( rows[i] );
		PrecacheItem( rec.weapon );
		if ( rec.upgraded != "" )
		{
			PrecacheItem( rec.upgraded );
		}
	}
	equipment = bz_box_equipment_rows( map_name );
	for ( i = 0; i < equipment.size; i++ )
	{
		PrecacheItem( equipment[i] );
	}

	if ( bz_box_needs_tesla_port( map_name ) )
	{
		PrecacheModel( "tag_origin" );
		if ( !IsDefined( level._effect ) )
		{
			level._effect = [];
		}
		// #310 (Base Zombies ADR-0012): use the native chain FX from the approved mod.ff list.
		level._effect["bz_box_tesla_bolt"] = LoadFX( "maps/zombie/fx_zombie_tesla_bolt_secondary" );
		level._effect["bz_box_tesla_shock"] = LoadFX( "maps/zombie/fx_zombie_tesla_shock" );
		level._effect["bz_box_tesla_shock_secondary"] = LoadFX( "maps/zombie/fx_zombie_tesla_shock_secondary" );
	}
}

bz_box_make_entry( weapon, in_box )
{
	entry = SpawnStruct();
	entry.weapon_name = weapon;
	entry.weapon_classname = "weapon_" + weapon;
	entry.hint = "";
	entry.cost = 950;
	entry.ammo_cost = 480;
	// No vox: the stock weapon VO tables only know the map's own guns.
	entry.sound = "";
	entry.variation_count = 0;
	entry.vox = "";
	entry.is_in_box = in_box;
	entry.is_upgraded = IsSubStr( weapon, "_upgraded" );
	entry.bz_box_import = true;
	return entry;
}

// init hook (bz_init, after the map's _zombiemode_weapons::init()). Idempotent; noop in Classic.
bz_box_register_imports()
{
	if ( !bz_box_enabled() )
	{
		return false;
	}
	if ( IsDefined( level.bz_box_imports_registered ) && level.bz_box_imports_registered )
	{
		return true;
	}
	// No stock box on this level (its _zombiemode_weapons never ran): nothing to extend.
	if ( !IsDefined( level.zombie_weapons ) )
	{
		return false;
	}
	level.bz_box_imports_registered = true;
	// The build-patched stock box calls these; Classic never sets them, so it runs the stock code.
	level.bz_box_choose_fn = ::bz_box_choose_weapon;
	level.bz_box_on_give_fn = ::bz_box_on_give;

	// Only fill tables the map's stock scripts built (every map's include_weapon() builds
	// zombie_include_weapons; only Der Riese has weapon_weighting_funcs). Creating one the stock code
	// never did would flip its IsDefined() branches (the Pack-a-Punch console checks them).
	has_include = IsDefined( level.zombie_include_weapons );
	has_weighting = IsDefined( level.weapon_weighting_funcs );

	map_name = bz_box_map_name();
	rows = bz_box_import_rows( map_name );
	added = "";
	for ( i = 0; i < rows.size; i++ )
	{
		rec = bz_box_split_row( rows[i] );
		if ( !IsDefined( level.zombie_weapons[rec.weapon] ) )
		{
			level.zombie_weapons[rec.weapon] = bz_box_make_entry( rec.weapon, true );
			added = bz_box_csv_add( added, rec.weapon );
		}
		if ( has_include )
		{
			level.zombie_include_weapons[rec.weapon] = true;
		}
		if ( has_weighting )
		{
			level.weapon_weighting_funcs[rec.weapon] = ::bz_box_stock_weighting;
		}
		if ( rec.upgraded != "" )
		{
			if ( !IsDefined( level.zombie_weapons[rec.upgraded] ) )
			{
				level.zombie_weapons[rec.upgraded] = bz_box_make_entry( rec.upgraded, false );
				added = bz_box_csv_add( added, rec.upgraded );
			}
			// in_box false, as Der Riese's own include_weapon( "<gun>_upgraded", false ).
			if ( has_include )
			{
				level.zombie_include_weapons[rec.upgraded] = false;
			}
		}
	}

	// Equipment: in level.zombie_weapons (Gauntlet carryover checks it) but out of the box and its tables.
	equipment = bz_box_equipment_rows( map_name );
	for ( i = 0; i < equipment.size; i++ )
	{
		if ( !IsDefined( level.zombie_weapons[equipment[i]] ) )
		{
			level.zombie_weapons[equipment[i]] = bz_box_make_entry( equipment[i], false );
			added = bz_box_csv_add( added, equipment[i] );
		}
	}

	fields = [];
	fields[0] = bz_box_kv( "map", map_name );
	fields[1] = bz_box_kv( "count", rows.size );
	fields[2] = bz_box_kv( "added", bz_box_csv_or_dash( added ) );
	fields[3] = bz_box_kv( "tesla_port", bz_box_bool_int( bz_box_needs_tesla_port( map_name ) ) );
	bz_box_emit( "BOX_UNION_REGISTER", fields );
	return true;
}

// The stock weighted chooser calls this for an import if ever reached; bz_box_choose_weapon answers first.
bz_box_stock_weighting()
{
	return 1;
}

bz_box_csv_add( csv, item )
{
	if ( csv == "" )
	{
		return item;
	}
	return csv + "," + item;
}

bz_box_csv_or_dash( csv )
{
	if ( csv == "" )
	{
		return "-";
	}
	return csv;
}

// ---------------------------------------------------------------------------
// Chooser
// ---------------------------------------------------------------------------

// Whether this level.zombie_weapons entry belongs in the Enhanced Mode box.
bz_box_is_candidate( weapon )
{
	if ( bz_box_is_excluded( weapon ) )
	{
		return false;
	}
	if ( GetSubStr( weapon, 0, 3 ) == "bz_" )
	{
		return bz_box_elements_enabled() && bz_box_array_contains( bz_box_special_primaries(), weapon );
	}
	entry = level.zombie_weapons[weapon];
	if ( !IsDefined( entry ) )
	{
		return false;
	}
	// Nacht's entries carry no is_in_box: its stock box offers every registered weapon.
	if ( IsDefined( entry.is_in_box ) && !entry.is_in_box )
	{
		return false;
	}
	return true;
}

bz_box_array_contains( arr, item )
{
	for ( i = 0; i < arr.size; i++ )
	{
		if ( arr[i] == item )
		{
			return true;
		}
	}
	return false;
}

// True when weapons (a held list) has weapon at any Pack-a-Punch tier.
bz_box_list_has( weapons, weapon )
{
	if ( !IsDefined( weapons ) )
	{
		return false;
	}
	for ( i = 0; i < weapons.size; i++ )
	{
		w = weapons[i];
		if ( !IsDefined( w ) )
		{
			continue;
		}
		if ( w == weapon || w == weapon + "_upgraded" || w == weapon + "_pap1" || w == weapon + "_pap2" )
		{
			return true;
		}
	}
	return false;
}

bz_box_player_has( player, weapon )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	// HasWeapon() on a weapon the map never precached is a script runtime error in WaW 1.7: only ask
	// about variants that exist here (a registered *_upgraded gun, or the custom PaP tiers when precached).
	if ( player HasWeapon( weapon ) )
	{
		return true;
	}
	upgraded = weapon + "_upgraded";
	if ( IsDefined( level.zombie_weapons ) && IsDefined( level.zombie_weapons[upgraded] ) && player HasWeapon( upgraded ) )
	{
		return true;
	}
	if ( GetSubStr( weapon, 0, 3 ) == "bz_" && bz_box_custom_pap_precached() )
	{
		if ( player HasWeapon( weapon + "_pap1" ) || player HasWeapon( weapon + "_pap2" ) )
		{
			return true;
		}
	}
	// A downed player's guns are taken and kept in weaponInventory until revive.
	if ( !IsDefined( player.revivetrigger ) || !IsDefined( player.weaponInventory ) )
	{
		return false;
	}
	return bz_box_list_has( player.weaponInventory, weapon );
}

// Players holding weapon at any tier, plus a gun inside Der Riese's Pack-a-Punch machine.
bz_box_count_holders( weapon )
{
	count = 0;
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		if ( bz_box_player_has( players[i], weapon ) )
		{
			count++;
		}
	}
	machines = GetEntArray( "zombie_vending_upgrade", "targetname" );
	for ( k = 0; k < machines.size; k++ )
	{
		cur = machines[k].current_weapon;
		if ( IsDefined( cur ) && ( cur == weapon || cur == weapon + "_upgraded" ) )
		{
			count++;
		}
	}
	return count;
}

// The guns this player may draw now: box guns minus what they hold and minus guns at their limit.
bz_box_candidates( player )
{
	out = [];
	if ( !IsDefined( level.zombie_weapons ) )
	{
		return out;
	}
	keys = GetArrayKeys( level.zombie_weapons );
	for ( i = 0; i < keys.size; i++ )
	{
		w = keys[i];
		if ( !bz_box_is_candidate( w ) )
		{
			continue;
		}
		if ( bz_box_player_has( player, w ) )
		{
			continue;
		}
		limit = bz_box_limit( w );
		if ( limit == 0 || ( limit > 0 && bz_box_count_holders( w ) >= limit ) )
		{
			continue;
		}
		out[out.size] = w;
	}
	return out;
}

// Picks from candidates by weight. roll is in [0, total weight).
bz_box_pick_weighted( candidates, roll )
{
	for ( i = 0; i < candidates.size; i++ )
	{
		roll -= bz_box_weight( candidates[i] );
		if ( roll < 0 )
		{
			return candidates[i];
		}
	}
	return candidates[candidates.size - 1];
}

bz_box_total_weight( candidates )
{
	total = 0;
	for ( i = 0; i < candidates.size; i++ )
	{
		total += bz_box_weight( candidates[i] );
	}
	return total;
}

// The patched stock choosers (through level.bz_box_choose_fn) return this when it is defined. undefined (Classic, or nothing left to
// draw) falls through to the stock code.
bz_box_choose_weapon( player, weighted )
{
	if ( !bz_box_enabled() )
	{
		return undefined;
	}
	// Test profile only: maps\_bz_test_seam sets the pointer (dvar bz_test_box_force); release never does.
	forced = "";
	if ( IsDefined( level.bz_test_box_force_fn ) )
	{
		forced = [[ level.bz_test_box_force_fn ]]();
	}
	if ( forced != "" && IsDefined( level.zombie_weapons ) && IsDefined( level.zombie_weapons[forced] ) )
	{
		return forced;
	}
	candidates = bz_box_candidates( player );
	if ( candidates.size == 0 )
	{
		return undefined;
	}
	if ( IsDefined( weighted ) && !weighted )
	{
		return candidates[RandomInt( candidates.size )];
	}
	return bz_box_pick_weighted( candidates, RandomInt( bz_box_total_weight( candidates ) ) );
}

// Called from the patched treasure_chest_give_weapon() through level.bz_box_on_give_fn.
bz_box_on_give( player, weapon )
{
	if ( !bz_box_enabled() || !IsDefined( player ) || !IsDefined( weapon ) )
	{
		return;
	}
	fields = [];
	fields[0] = bz_box_kv( "player", bz_box_player_label( player ) );
	fields[1] = bz_box_kv( "map", bz_box_map_name() );
	fields[2] = bz_box_kv( "weapon", weapon );
	is_import = 0;
	if ( IsDefined( level.zombie_weapons ) && IsDefined( level.zombie_weapons[weapon] ) && IsDefined( level.zombie_weapons[weapon].bz_box_import ) )
	{
		is_import = 1;
	}
	fields[3] = bz_box_kv( "import", is_import );
	bz_box_emit( "BOX_GIVE", fields );
}

// ---------------------------------------------------------------------------
// Wunderwaffe chain on Nacht and Verruckt (port of the stock _zombiemode_tesla chain)
// ---------------------------------------------------------------------------

bz_box_tesla_max_arcs()
{
	return 5;
}

bz_box_tesla_max_enemies()
{
	return 20;
}

bz_box_tesla_radius_start()
{
	return 300;
}

bz_box_tesla_radius_decay()
{
	return 20;
}

bz_box_tesla_arc_travel_time()
{
	return 0.5;
}

bz_box_tesla_min_fx_distance()
{
	return 128;
}

bz_box_tesla_death_choke()
{
	return 4;
}

bz_box_is_tesla_hit( weapon, mod )
{
	if ( !IsDefined( weapon ) || !IsDefined( mod ) )
	{
		return false;
	}
	if ( weapon != "tesla_gun" && weapon != "tesla_gun_upgraded" )
	{
		return false;
	}
	m = tolower( "" + mod );
	return m == "mod_projectile" || m == "mod_projectile_splash";
}

// True when the chain ends before arc arc_num (stock tesla_end_arc_damage()).
bz_box_tesla_chain_ends( arc_num, enemies_hit )
{
	if ( arc_num >= bz_box_tesla_max_arcs() )
	{
		return true;
	}
	if ( enemies_hit >= bz_box_tesla_max_enemies() )
	{
		return true;
	}
	return bz_box_tesla_radius_start() - bz_box_tesla_radius_decay() * arc_num <= 0;
}

bz_box_on_actor_damage( zombie, ctx )
{
	if ( !IsDefined( zombie ) || !IsDefined( ctx ) || !bz_box_needs_tesla_port( bz_box_map_name() ) )
	{
		return;
	}
	if ( !bz_box_is_tesla_hit( ctx.weapon, ctx.mod ) )
	{
		return;
	}
	player = ctx.attacker;
	if ( !IsDefined( player ) || !IsPlayer( player ) )
	{
		return;
	}
	if ( IsDefined( player.bz_tesla_enemies_hit ) && player.bz_tesla_enemies_hit > 0 )
	{
		return;
	}
	if ( IsDefined( zombie.bz_tesla_hit ) && zombie.bz_tesla_hit )
	{
		return;
	}
	player.bz_tesla_enemies_hit = 1;
	player.bz_tesla_enemies = undefined;
	player.bz_tesla_arc_count = 0;
	level thread bz_box_tesla_chain_start( zombie, player );
}

bz_box_tesla_chain_start( zombie, player )
{
	player endon( "disconnect" );
	zombie bz_box_tesla_arc( zombie, player, 1 );
	fields = [];
	fields[0] = bz_box_kv( "player", bz_box_player_label( player ) );
	fields[1] = bz_box_kv( "map", bz_box_map_name() );
	fields[2] = bz_box_kv( "hit", player.bz_tesla_enemies_hit );
	bz_box_emit( "BOX_TESLA_CHAIN", fields );
	player.bz_tesla_enemies_hit = 0;
}

// self = the enemy this arc hits (stock tesla_arc_damage()).
bz_box_tesla_arc( source_enemy, player, arc_num )
{
	player endon( "disconnect" );
	self.bz_tesla_hit = true;
	wait( 0.05 );
	self thread bz_box_tesla_do_damage( source_enemy, arc_num, player );

	if ( !IsDefined( self ) )
	{
		return;
	}
	radius = bz_box_tesla_radius_start() - bz_box_tesla_radius_decay() * arc_num;
	enemies = bz_box_tesla_enemies_in_area( self GetTagOrigin( "j_head" ), radius, player );
	for ( i = 0; i < enemies.size; i++ )
	{
		enemies[i].bz_tesla_hit = true;
	}
	for ( i = 0; i < enemies.size; i++ )
	{
		if ( !IsDefined( enemies[i] ) || enemies[i] == self )
		{
			continue;
		}
		if ( bz_box_tesla_chain_ends( arc_num + 1, player.bz_tesla_enemies_hit ) )
		{
			enemies[i].bz_tesla_hit = false;
			continue;
		}
		player.bz_tesla_enemies_hit++;
		enemies[i] bz_box_tesla_arc( self, player, arc_num + 1 );
	}
}

bz_box_tesla_enemies_in_area( origin, distance, player )
{
	enemies = [];
	if ( !IsDefined( player.bz_tesla_enemies ) )
	{
		player.bz_tesla_enemies = GetAiSpeciesArray( "axis", "all" );
	}
	zombies = player.bz_tesla_enemies;
	dist_sq = distance * distance;
	for ( i = 0; i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( !IsDefined( z ) || !IsAlive( z ) )
		{
			continue;
		}
		if ( IsDefined( z.bz_tesla_hit ) && z.bz_tesla_hit )
		{
			continue;
		}
		if ( IsDefined( z.magic_bullet_shield ) && z.magic_bullet_shield )
		{
			continue;
		}
		test_origin = z GetTagOrigin( "j_head" );
		if ( DistanceSquared( origin, test_origin ) > dist_sq )
		{
			continue;
		}
		if ( !BulletTracePassed( origin, test_origin, false, undefined ) )
		{
			continue;
		}
		enemies[enemies.size] = z;
	}
	return enemies;
}

// self = the enemy (stock tesla_do_damage(), with the ordinary death animation).
bz_box_tesla_do_damage( source_enemy, arc_num, player )
{
	player endon( "disconnect" );
	if ( arc_num > 1 )
	{
		wait( RandomFloatRange( 0.2, 0.6 ) * arc_num );
	}
	if ( !IsDefined( self ) || !IsAlive( self ) )
	{
		return;
	}
	if ( IsDefined( source_enemy ) && source_enemy != self )
	{
		if ( player.bz_tesla_arc_count > 3 )
		{
			wait( 0.05 );
			player.bz_tesla_arc_count = 0;
		}
		player.bz_tesla_arc_count++;
		source_enemy bz_box_tesla_arc_fx( self );
	}
	// Delayed arcs can outlive chain selection and overlap the next shot. Count
	// deaths on the frame they land, even after the selection thread has exited.
	for ( ;; )
	{
		now = GetTime();
		if ( !IsDefined( player.bz_tesla_death_frame ) || player.bz_tesla_death_frame != now )
		{
			player.bz_tesla_death_frame = now;
			player.bz_tesla_death_choke = 0;
		}
		if ( player.bz_tesla_death_choke <= bz_box_tesla_death_choke() )
		{
			break;
		}
		wait( 0.05 );
	}
	if ( !IsDefined( self ) || !IsAlive( self ) )
	{
		return;
	}
	player.bz_tesla_death_choke++;

	fx = "bz_box_tesla_shock";
	if ( arc_num > 1 )
	{
		fx = "bz_box_tesla_shock_secondary";
	}
	if ( IsDefined( level._effect[fx] ) )
	{
		PlayFxOnTag( level._effect[fx], self, "J_SpineUpper" );
	}

	origin = player.origin;
	if ( IsDefined( source_enemy ) && source_enemy != self && IsDefined( source_enemy.origin ) )
	{
		origin = source_enemy.origin;
	}
	self.bz_tesla_death = true;
	self DoDamage( self.health + 666, origin, player );
}

// self = the enemy the bolt leaves from (stock tesla_play_arc_fx()).
bz_box_tesla_arc_fx( target )
{
	if ( !IsDefined( self ) || !IsDefined( target ) || !IsDefined( level._effect["bz_box_tesla_bolt"] ) )
	{
		wait( bz_box_tesla_arc_travel_time() );
		return;
	}
	origin = self GetTagOrigin( "J_SpineUpper" );
	target_origin = target GetTagOrigin( "J_SpineUpper" );
	min_dist = bz_box_tesla_min_fx_distance();
	if ( DistanceSquared( origin, target_origin ) < min_dist * min_dist )
	{
		return;
	}
	fx_org = Spawn( "script_model", origin );
	fx_org SetModel( "tag_origin" );
	PlayFxOnTag( level._effect["bz_box_tesla_bolt"], fx_org, "tag_origin" );
	fx_org MoveTo( target_origin, bz_box_tesla_arc_travel_time() );
	fx_org waittill( "movedone" );
	fx_org Delete();
}
