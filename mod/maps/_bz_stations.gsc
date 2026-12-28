// Physical In-World Stations & Clickable Shop Popup Runtime (Call of Duty: WaW 1.7).
// Implements Base Zombies ADR-0001 across all four Stock Maps:
//   - Specialty Perk Station (`perks` -> `bz_station_perks`)
//   - Class Altar (`class` -> `bz_station_class`)
//   - Squad Station (`arsenal` -> `bz_station_arsenal`; the id, menu and kiosk keep their old names,
//     ADR-0011): Companions and Gauntlet Requisitions.
//   - Wall buys (`wb_<item>`, ADR-0011): Melee Slot weapons, the Portal Grenade and, on Der Riese,
//     the PaP Cluster Grenade. They share the Stations' prompt, range, facing and lifecycle.
//   - Pack-a-Punch Station (`pap` -> `bz_station_pap` on Nacht, Verruckt, and Shi No Numa;
//     Der Riese integrates Double PaP + scripted bz_* Tier 1 directly into native PaP)
//
// Zero extra FX required (stays safely within Der Riese's 400-FX cap).
// Strictly WaW 1.7 GSC compliant:
//   - Indexed for-loops only (zero foreach).
//   - Never attach endon() inside functions called synchronously from parent/engine loops.
//   - ASCII-only hints, feedback, and structured BZ_EVENT telemetry.

// ---------------------------------------------------------------------------
// Menu & Station Metadata Helpers
// ---------------------------------------------------------------------------

bz_stations_get_menu_names()
{
	menus = [];
	menus[0] = "bz_station_perks";
	menus[1] = "bz_station_class";
	menus[2] = "bz_station_arsenal";
	menus[3] = "bz_station_pap";
	return menus;
}

// The purchase categories each station menu sells (ADR-0011: the Squad Station sells Companions only).
bz_stations_menu_sells_category( norm_menu, category )
{
	if ( norm_menu == "bz_station_perks" )
	{
		return category == "perk" || category == "perk_t2" || category == "apex";
	}
	if ( norm_menu == "bz_station_class" )
	{
		return category == "class";
	}
	if ( norm_menu == "bz_station_pap" )
	{
		return category == "pap";
	}
	if ( norm_menu == "bz_station_arsenal" )
	{
		return category == "companion" || category == "requisition";
	}
	return false;
}

bz_stations_is_station_menu( menu_name )
{
	norm = bz_normalize_id( menu_name );
	if ( norm == "" )
	{
		return false;
	}

	menus = bz_stations_get_menu_names();
	for ( i = 0; i < menus.size; i++ )
	{
		if ( menus[i] == norm )
		{
			return true;
		}
	}
	return false;
}

bz_stations_get_menu_for_station( station_id )
{
	sid = bz_normalize_id( station_id );
	if ( sid == "perks" )
	{
		return "bz_station_perks";
	}
	if ( sid == "class" )
	{
		return "bz_station_class";
	}
	if ( sid == "arsenal" )
	{
		return "bz_station_arsenal";
	}
	if ( sid == "pap" )
	{
		return "bz_station_pap";
	}
	return "";
}

// Mirror roguelite_enabled here so the base mode needs no Gauntlet script call.
bz_stations_random_perk_machines()
{
	return GetDvarInt( "gauntlet_enabled" ) == 1 && GetDvarInt( "gauntlet_roguelite" ) == 1;
}

bz_stations_is_station_enabled( station_id )
{
	if ( !bz_enabled() )
	{
		return false;
	}

	sid = bz_normalize_id( station_id );
	if ( sid == "perks" )
	{
		if ( bz_stations_random_perk_machines() )
		{
			return false;
		}
		return maps\_bz_hooks::bz_perks_enabled();
	}
	if ( sid == "class" )
	{
		return maps\_bz_hooks::bz_classes_enabled();
	}
	if ( sid == "arsenal" )
	{
		return GetDvarInt( "gauntlet_enabled" ) == 1 || maps\_bz_hooks::bz_companions_enabled();
	}
	if ( sid == "pap" )
	{
		return bz_pap_enabled();
	}
	if ( bz_wallbuy_is_id( sid ) )
	{
		return bz_wallbuy_is_item_enabled( GetSubStr( sid, 3, sid.size ) );
	}
	return false;
}

// ---------------------------------------------------------------------------
// Curated Coordinate Registry & Floor-Snap Helper
// ---------------------------------------------------------------------------

bz_make_station_spec( id, display_name, hint_string, origin, angles, paired_with_native_pap, is_fallback )
{
	spec = SpawnStruct();
	spec.id = id;
	spec.menu_name = bz_stations_get_menu_for_station( id );
	spec.display_name = display_name;
	spec.hint_string = hint_string;
	spec.origin = origin;
	spec.angles = angles;
	spec.paired_with_native_pap = paired_with_native_pap;
	spec.is_fallback = is_fallback;
	return spec;
}

bz_stations_get_fallback_anchor()
{
	spawns = GetEntArray( "info_player_start", "classname" );
	if ( IsDefined( spawns ) && spawns.size > 0 && IsDefined( spawns[0].origin ) )
	{
		return spawns[0].origin;
	}

	players = GetPlayers();
	if ( IsDefined( players ) && players.size > 0 && IsDefined( players[0].origin ) )
	{
		return players[0].origin;
	}

	return ( 0, 0, 64 );
}

bz_stations_get_map_specs( map_name )
{
	norm = bz_normalize_id( map_name );
	specs = [];

	if ( norm == "kinodertoten" )
	{
		// Lobby counter and stairs. UGX keeps its own machine in the projection room.
		specs[0] = bz_make_station_spec( "perks", "Specialty Perk Station", "Press &&1 to open Specialty Perk Station",
			( 110, 320, 4096 ), ( 0, 180, 0 ), false, false );
		specs[1] = bz_make_station_spec( "class", "Class Altar", "Press &&1 to open Class Altar",
			( -110, 320, 4096 ), ( 0, 0, 0 ), false, false );
		specs[2] = bz_make_station_spec( "arsenal", "Squad Station", "Press &&1 to open Squad Station",
			( 160, 22, 4096 ), ( 0, 270, 0 ), false, false );
		specs[3] = bz_make_station_spec( "pap", "Pack-a-Punch Station", "Press &&1 to open Pack-a-Punch Station",
			( -160, 22, 4096 ), ( 0, 270, 0 ), false, false );
		return specs;
	}

	if ( norm == "nazi_zombie_factory" )
	{
		// Der Riese: Perks stay at the courtyard west wall (x=-306, floor z=-2).
		// Class is on the outer face of the east parapet (x=350, floor z=61), through the 750-point
		// courtyard gate, before the trap and side door, away from the mainframe and the Carbine.
		// Squad Station is in the Furnace-side garage's west steel bay (x=-1116, floor z=67), past
		// two 750-point doors. It clears the trap, garage barricades, stairs and teleporter route.
		// Double PaP and scripted bz_* Tier 1 still use the native machine (vending_pack_a_punch).
		specs[0] = bz_make_station_spec(
			"perks",
			"Specialty Perk Station",
			"Press &&1 to open Specialty Perk Station",
			( -293, -140, 20 ),
			( 0, 0, 0 ),
			false,
			false
		);
		specs[1] = bz_make_station_spec(
			"class",
			"Class Altar",
			"Press &&1 to open Class Altar",
			( 365, 455, 70 ),
			( 0, 0, 0 ),
			false,
			false
		);
		specs[2] = bz_make_station_spec(
			"arsenal",
			"Squad Station",
			"Press &&1 to open Squad Station",
			( -1100, -625, 75 ),
			( 0, 0, 0 ),
			false,
			false
		);
		return specs;
	}

	if ( norm == "nazi_zombie_prototype" )
	{
		// Nacht: floor z=1, west pilaster x=-201. Clears Kar98k (-206,242), barricades and spawn points.
		specs[0] = bz_make_station_spec(
			"perks",
			"Specialty Perk Station",
			"Press &&1 to open Specialty Perk Station",
			( -188, 330, 24 ),
			( 0, 0, 0 ),
			false,
			false
		);
		// Upstairs alcove by the HELP-room entrance: floor z=145, north wall y=609. Clear of the
		// rubble, crates, sawed-off and repairable openings.
		specs[1] = bz_make_station_spec(
			"class",
			"Class Altar",
			"Press &&1 to open Class Altar",
			( 148, 594, 153 ),
			( 0, 270, 0 ),
			false,
			false
		);
		// HELP room: floor z=1, north wall y=1009. Clear of the Thompson (943,1008), box and climb-in bays.
		specs[2] = bz_make_station_spec(
			"arsenal",
			"Squad Station",
			"Press &&1 to open Squad Station",
			( 860, 993, 9 ),
			( 0, 270, 0 ),
			false,
			false
		);
		// Upstairs over HELP: floor z=144, south wall y=626. Tucked into the wall bay, away from the cabinet and stairs.
		specs[3] = bz_make_station_spec(
			"pap",
			"Pack-a-Punch Station",
			"Press &&1 to open Pack-a-Punch Station",
			( 478, 643, 152 ),
			( 0, 90, 0 ),
			false,
			false
		);
		return specs;
	}

	if ( norm == "nazi_zombie_asylum" )
	{
		// Verruckt north spawn: floor z=64, north wall y=479. Clears Quick Revive, the north door and the spawns.
		specs[0] = bz_make_station_spec(
			"perks",
			"Specialty Perk Station",
			"Press &&1 to open Specialty Perk Station",
			( 1100, 466, 72 ),
			( 0, 270, 0 ),
			false,
			false
		);
		// South spawn: floor z=64, west wall x=864. Between the boarded bay and the Kar98k (868,-235).
		specs[1] = bz_make_station_spec(
			"class",
			"Class Altar",
			"Press &&1 to open Class Altar",
			( 879, -142, 72 ),
			( 0, 0, 0 ),
			false,
			false
		);
		// North ground-floor corridor past the 750-point door: floor z=64, south wall y=496. Clear of breach and Box.
		specs[2] = bz_make_station_spec(
			"arsenal",
			"Squad Station",
			"Press &&1 to open Squad Station",
			( 681, 512, 72 ),
			( 0, 90, 0 ),
			false,
			false
		);
		// Power room: floor z=226, south wall y=-407. Clear of the switch, both doorways, the Box and the Trench Gun.
		specs[3] = bz_make_station_spec(
			"pap",
			"Pack-a-Punch Station",
			"Press &&1 to open Pack-a-Punch Station",
			( -353, -390, 234 ),
			( 0, 90, 0 ),
			false,
			false
		);
		return specs;
	}

	if ( norm == "nazi_zombie_sumpf" )
	{
		// Shi No Numa: BSP-checked wall bays on four separate parts of the map.
		// Perks stay upstairs at the NW plank (y=768, floor z=-529), clear of the spawn points and Gewehr.
		// Class sits along the attic's east wall (x=10660, floor z=-528), beyond the 1000-point attic door
		// and south of the balcony opening. It clears the attic Box, the zipline, and the nearest window route.
		// Squad Station uses the sheltered side of the Storage exit porch (x=10740, floor z=-661).
		// It takes 1000 for the stair debris and 1000 for the outer door. The boardwalk stays clear.
		// PaP sits against the diagonal Comm Room wall (floor z=-680), past the 1000-point stair
		// debris, 1000-point outer door and 750-point hut door, clear of the trap, random perk and Box.
		specs[0] = bz_make_station_spec(
			"perks",
			"Specialty Perk Station",
			"Press &&1 to open Specialty Perk Station",
			( 9924, 754, -520 ),
			( 0, 270, 0 ),
			false,
			false
		);
		specs[1] = bz_make_station_spec(
			"class",
			"Class Altar",
			"Press &&1 to open Class Altar",
			( 10645, 884, -520 ),
			( 0, 180, 0 ),
			false,
			false
		);
		specs[2] = bz_make_station_spec(
			"arsenal",
			"Squad Station",
			"Press &&1 to open Squad Station",
			( 10756, 407, -653 ),
			( 0, 0, 0 ),
			false,
			false
		);
		specs[3] = bz_make_station_spec(
			"pap",
			"Pack-a-Punch Station",
			"Press &&1 to open Pack-a-Punch Station",
			( 7927, -1478, -672 ),
			( 0, 135, 0 ),
			false,
			false
		);
		return specs;
	}

	// Safe spawn-relative fallback for any unrecognized / custom map
	base = bz_stations_get_fallback_anchor();
	bx = base[0];
	by = base[1];
	bz = base[2];

	specs[0] = bz_make_station_spec(
		"perks",
		"Specialty Perk Station",
		"Press &&1 to open Specialty Perk Station",
		( bx + 120, by + 120, bz ),
		( 0, 225, 0 ),
		false,
		true
	);
	specs[1] = bz_make_station_spec(
		"class",
		"Class Altar",
		"Press &&1 to open Class Altar",
		( bx - 120, by + 120, bz ),
		( 0, 315, 0 ),
		false,
		true
	);
	specs[2] = bz_make_station_spec(
		"arsenal",
		"Squad Station",
		"Press &&1 to open Squad Station",
		( bx + 120, by - 120, bz ),
		( 0, 135, 0 ),
		false,
		true
	);
	specs[3] = bz_make_station_spec(
		"pap",
		"Pack-a-Punch Station",
		"Press &&1 to open Pack-a-Punch Station",
		( bx - 120, by - 120, bz ),
		( 0, 45, 0 ),
		false,
		true
	);
	return specs;
}

bz_stations_snap_to_floor( origin )
{
	if ( !IsDefined( origin ) )
	{
		return ( 0, 0, 0 );
	}

	start = ( origin[0], origin[1], origin[2] + 64 );
	end = ( origin[0], origin[1], origin[2] - 256 );
	trace = BulletTrace( start, end, false, undefined );
	if ( IsDefined( trace ) && IsDefined( trace["fraction"] ) && trace["fraction"] < 1.0 && IsDefined( trace["position"] ) )
	{
		hit = trace["position"];
		return ( origin[0], origin[1], hit[2] );
	}
	return origin;
}

// ---------------------------------------------------------------------------
// Lifecycle Registration, Spawning & Cleanup
// ---------------------------------------------------------------------------

bz_stations_register()
{
	if ( IsDefined( level.bz_stations_registered ) && level.bz_stations_registered )
	{
		return;
	}
	level.bz_stations_registered = true;
	level.bz_pap_weapon_label = ::bz_stations_get_weapon_display_name;

	bz_register_hook( "pre_init", ::bz_stations_pre_init, "core" );
	bz_register_hook( "init", ::bz_stations_init, "core" );
	bz_register_hook( "player_connect", ::bz_stations_on_player_connect, "core" );
	bz_register_hook( "player_spawned", ::bz_stations_on_player_spawned, "core" );
	bz_register_hook( "player_downed", ::bz_stations_on_player_downed, "core" );
	bz_register_hook( "menu_response", ::bz_stations_on_menu_response, "core" );
	bz_register_hook( "end_game", ::bz_stations_cleanup, "core" );
}

bz_stations_pre_init()
{
	if ( !bz_enabled() )
	{
		return;
	}

	menus = bz_stations_get_menu_names();
	for ( i = 0; i < menus.size; i++ )
	{
		PrecacheMenu( menus[i] );
	}
	PrecacheModel( "bz_station_perks_kiosk" );
	PrecacheModel( "bz_station_class_kiosk" );
	PrecacheModel( "bz_station_arsenal_kiosk" );
	PrecacheModel( "bz_station_pap_kiosk" );
	PrecacheModel( "bz_station_pap_roller" );
	PrecacheModel( "bz_station_needle" );
	PrecacheModel( "bz_station_doser" );
	PrecacheModel( "bz_station_plotter" );
	PrecacheModel( "bz_station_crank" );
	PrecacheModel( "bz_station_float" );
	PrecacheModel( "bz_station_perks_pilot" );
	PrecacheModel( "bz_station_motes" );
	PrecacheModel( "bz_station_sill" );
	PrecacheModel( "bz_station_sleeves" );
	PrecacheModel( "bz_station_seal" );
	PrecacheModel( "bz_station_screen" );
	PrecacheModel( "bz_station_jaw" );
	PrecacheModel( "bz_station_tap" );
	PrecacheModel( "bz_station_stream" );
	PrecacheModel( "bz_station_reader" );
	PrecacheModel( "bz_station_till" );
	PrecacheModel( "bz_station_flywheel" );
	PrecacheModel( "bz_room_vent" );
	PrecacheModel( "bz_room_fan" );
	PrecacheModel( "bz_room_relay" );
	PrecacheModel( "bz_room_tube" );
	PrecacheModel( "bz_room_collector" );
	PrecacheModel( "bz_room_drops" );
	PrecacheModel( "bz_room_valve" );
	PrecacheModel( "bz_room_wheel" );
	PrecacheModel( "bz_room_relief" );
	PrecacheModel( "bz_room_vane" );
	PrecacheModel( "bz_room_contact" );
	PrecacheModel( "bz_room_crown" );
	PrecacheModel( "bz_room_band" );
	// These short emitters are already resident on all four stock maps.
	level.bz_station_spark = LoadFX( "env/electrical/fx_elec_short_oneshot" );
	level.bz_station_vapour = LoadFX( "system_elements/fx_smoke_trail_small_light_emit" );
	level.bz_station_spray = LoadFX( "bio/player/fx_footstep_water" );
	PrecacheModel( "bz_station_class_pilot" );
	PrecacheModel( "bz_station_arsenal_pilot" );
	PrecacheModel( "bz_station_pap_pilot" );
	bz_wallbuy_pre_init();
}

bz_stations_init()
{
	if ( !bz_enabled() )
	{
		return;
	}

	if ( IsDefined( level.bz_stations_initialized ) && level.bz_stations_initialized )
	{
		return;
	}
	level.bz_stations_initialized = true;

	level.bz_stations = [];
	level.bz_station_list = [];
	level.bz_station_fixtures = [];
	level.bz_station_entities = [];
	level.bz_station_prompt_huds = [];

	map_name = maps\_bz_hooks::bz_get_map_name();
	specs = bz_stations_get_map_specs( map_name );
	for ( i = 0; i < specs.size; i++ )
	{
		spec = specs[i];
		if ( bz_stations_is_station_enabled( spec.id ) )
		{
			bz_stations_spawn_one( map_name, spec );
		}
		else if ( spec.id == "perks" && !spec.is_fallback && bz_stations_random_perk_machines() )
		{
			// The wall belongs to the room even when the three random Perk
			// Machines land elsewhere. Never register this mount as a shop.
			mount = SpawnStruct();
			mount.origin = bz_stations_snap_to_floor( spec.origin );
			mount.angles = spec.angles;
			mount.tone = bz_stations_room_tone( map_name );
			mount.parts = [];
			bz_stations_fit_room( mount, map_name );
			bz_stations_track_fixture( mount );
		}
	}
	if ( level.bz_station_fixtures.size > 0 )
	{
		level thread bz_stations_ambience( map_name );
	}
	bz_wallbuy_spawn_all( map_name );

	// A press spent on a stock Use trigger must not also open an overlapping Station (#371).
	// Cleanup keeps the stock triggers, so they are watched once per map.
	if ( !IsDefined( level.bz_stock_use_watched ) )
	{
		level.bz_stock_use_watched = true;
		stock_uses = GetEntArray( "trigger_use", "classname" );
		for ( i = 0; i < stock_uses.size; i++ )
		{
			watch = SpawnStruct();
			watch.trigger = stock_uses[i];
			watch thread bz_stations_watch_stock_use();
		}
	}
}

bz_stations_get_model_for_station( map_name, station_id )
{
	sid = bz_normalize_id( station_id );

	// Custom color-coded 3D Station Kiosk XMODELs shared across all 4 Stock Maps (0 added FX slots).
	if ( sid == "perks" )
	{
		return "bz_station_perks_kiosk";
	}
	if ( sid == "class" )
	{
		return "bz_station_class_kiosk";
	}
	if ( sid == "arsenal" )
	{
		return "bz_station_arsenal_kiosk";
	}
	if ( sid == "pap" )
	{
		return "bz_station_pap_kiosk";
	}
	return "";
}

// All fittings use cabinet coordinates (+X out of the front, +Y across).
// Keep the pivot on the mover so repeated strokes always use the same home.
bz_stations_fit_part( station, model, offset, yaw_offset, roll )
{
	yaw = station.angles[1];
	fwd = AnglesToForward( ( 0, yaw, 0 ) );
	pos = station.origin;
	pivot = ( pos[0] + fwd[0] * offset[0] - fwd[1] * offset[1],
	          pos[1] + fwd[1] * offset[0] + fwd[0] * offset[1], pos[2] + offset[2] );
	part = Spawn( "script_model", pivot );
	part.angles = ( 0, yaw + yaw_offset, roll );
	part SetModel( model );
	part SetContents( 0 );
	part NotSolid();
	part.bz_home = pivot;
	station.parts[station.parts.size] = part;
	return part;
}

bz_stations_fit_parts( station )
{
	station.parts = [];
	if ( station.id == "perks" )
	{
		station.needle = bz_stations_fit_part( station, "bz_station_needle", ( 7.77, 0, 60.45 ), 0, 48 );
		station.slide = bz_stations_fit_part( station, "bz_station_doser", ( 9.92, 0, 50.8 ), 0, 0 );
		station.pilot = bz_stations_fit_part( station, "bz_station_perks_pilot", ( 9.8, 0, 23.97 ), 90, -22 );
		station.pilot_time = 1.25;
		front = 11;
		station.dust = bz_stations_fit_part( station, "bz_station_motes", ( 12, -4, 43 ), 0, 0 );
		station.dust_far = bz_stations_fit_part( station, "bz_station_motes", ( 14, 4, 37 ), 0, 147 );
		station.sleeves = bz_stations_fit_part( station, "bz_station_sleeves", ( 10.1, 0, 35 ), 0, 0 );
		station.tap = bz_stations_fit_part( station, "bz_station_tap", ( 11.05, 0, 21.4 ), 0, 0 );
		station.stream = bz_stations_fit_part( station, "bz_station_stream", ( 11.4, 0, 21.25 ), 0, 0 );
		station.stream Hide();
		station.stream.bz_pouring = false;
	}
	else if ( station.id == "class" )
	{
		station.needle = bz_stations_fit_part( station, "bz_station_needle", ( 7.79, 0, 24 ), 0, 62 );
		// 0.6 above the pitched glass, parked on the left edge.
		station.slide = bz_stations_fit_part( station, "bz_station_plotter", ( 1.805, -8.6, 39.914 ), 0, 0 );
		station.pilot = bz_stations_fit_part( station, "bz_station_class_pilot", ( 7.2, 0, 18.92 ), 90, -22 );
		station.seal = bz_stations_fit_part( station, "bz_station_seal", ( -7.8, 0, 52.7 ), 90, 0 );
		station.reader = bz_stations_fit_part( station, "bz_station_reader", ( 5.376, -8.6, 38.614 ), 0, 0 );
		station.pilot_time = 1.70;
		front = 13;
	}
	else if ( station.id == "arsenal" )
	{
		station.crank = bz_stations_fit_part( station, "bz_station_crank", ( 16.6, -17.2, 36.8 ), 0, -16 );
		station.pilot = bz_stations_fit_part( station, "bz_station_arsenal_pilot", ( 3.4, 0, 59.7 ), 90, -22 );
		station.screen = bz_stations_fit_part( station, "bz_station_screen", ( -2.5, 0, 32.8 ), 0, 0 );
		station.till = bz_stations_fit_part( station, "bz_station_till", ( 11.6, 0, 17.5 ), 0, 0 );
		station.pilot_time = 2.05;
		front = 14;
	}
	else if ( station.id == "pap" )
	{
		station.lower_roller = bz_stations_fit_part( station, "bz_station_pap_roller", ( 8.6, 0, 26.2 ), 90, 0 );
		station.upper_roller = bz_stations_fit_part( station, "bz_station_pap_roller", ( 8.6, 0, 38.4 ), 90, 0 );
		station.slide = bz_stations_fit_part( station, "bz_station_float", ( 10.2, 18.8, 40.3 ), 0, 0 );
		station.pilot = bz_stations_fit_part( station, "bz_station_pap_pilot", ( 13.6, 0, 42.6 ), 90, -22 );
		station.jaw_left = bz_stations_fit_part( station, "bz_station_jaw", ( 14.6, -14.2, 32.2 ), 0, 0 );
		station.jaw_right = bz_stations_fit_part( station, "bz_station_jaw", ( 14.6, 14.2, 32.2 ), 0, 180 );
		station.flywheel = bz_stations_fit_part( station, "bz_station_flywheel", ( 14.7, 0, 13.2 ), 0, 0 );
		station.pilot_time = 1.50;
		front = 15;
	}
	else
	{
		return;
	}

	// Select the weathered side that faces out of the base.
	turn = 0;
	if ( IsDefined( station.tone ) && station.tone == "relay" )
	{
		turn = 90;
	}
	else if ( IsDefined( station.tone ) && station.tone == "drip" )
	{
		turn = 180;
	}
	else if ( IsDefined( station.tone ) && station.tone == "turbine" )
	{
		turn = 270;
	}
	station.sill = bz_stations_fit_part( station, "bz_station_sill", ( front - 5.92, 0, 2.05 ), turn, 0 );
}

// Keep moving parts out of the Use and prompt searches. A Roguelite room
// has only the wall hardware, with no cabinet, pilot lamp or menu.
bz_stations_track_fixture( fixture )
{
	level.bz_station_fixtures[level.bz_station_fixtures.size] = fixture;
	for ( i = 0; i < fixture.parts.size; i++ )
	{
		level.bz_station_entities[level.bz_station_entities.size] = fixture.parts[i];
	}
}

// One wall fitting at each known Perk Station site. It shares the Station
// cleanup list and has no trigger, collision, or job on a custom map.
bz_stations_fit_room( station, map_name )
{
	yaw = 0;
	if ( map_name == "nazi_zombie_prototype" )
	{
		// Above the chalk and clear of the barred window.
		offset = ( -13, -33, 78 );
		housing = "bz_room_vent";
		moving = "bz_room_fan";
		pivot = ( 4.1, 0, 0 );
	}
	else if ( map_name == "nazi_zombie_asylum" )
	{
		// Between the ward sign and the high ventilation grille.
		offset = ( -13, 31, 84 );
		housing = "bz_room_relay";
		moving = "bz_room_tube";
		pivot = ( 5.6, 0, 0 );
		yaw = 90;
	}
	else if ( map_name == "nazi_zombie_sumpf" )
	{
		offset = ( -14, 33, 57 );
		housing = "bz_room_collector";
		moving = "bz_room_drops";
		pivot = ( 6, 3, 9.8 );
	}
	else if ( map_name == "nazi_zombie_factory" )
	{
		// The whole pipe is below the lip of the courtyard parapet.
		offset = ( -13, 37, 33 );
		housing = "bz_room_valve";
		moving = "bz_room_wheel";
		pivot = ( 13, 0, 0 );
	}
	else
	{
		return;
	}

	// A random Perk Machine can occupy this bay on three maps. Clear its
	// wide shoulders even when this run rolls a different set of spots.
	if ( bz_stations_random_perk_machines() )
	{
		if ( map_name == "nazi_zombie_prototype" )
		{
			offset += ( 0, -14, 0 );
		}
		else if ( map_name == "nazi_zombie_asylum" || map_name == "nazi_zombie_factory" )
		{
			offset += ( 0, 14, 0 );
		}
	}

	// The wall can step back or slope above the cabinet. Sample that wall
	// once at the bracket, without using an actor or the cabinet as a stop.
	fwd = AnglesToForward( station.angles );
	across = ( 0 - fwd[1], fwd[0], 0 );
	point = station.origin + fwd * offset[0] + across * offset[1] + ( 0, 0, offset[2] );
	tr = BulletTrace( point + fwd * 18, point - fwd * 18, false, undefined );
	if ( IsDefined( tr ) && IsDefined( tr["fraction"] ) && tr["fraction"] > 0 && tr["fraction"] < 1 )
	{
		offset = ( offset[0] + 18 - 36 * tr["fraction"], offset[1], offset[2] );
	}

	station.room_body = bz_stations_fit_part( station, housing, offset, 0, 0 );
	station.room_drive = bz_stations_fit_part( station, moving, offset + pivot, yaw, 0 );
	station.room_drive.bz_room_beat = 0;
	station.room_on = false;
	if ( moving == "bz_room_fan" )
	{
		station.indicator = bz_stations_fit_part( station, "bz_room_vane", offset + ( 5.32, 0, -12.7 ), 90, 0 );
	}
	else if ( moving == "bz_room_tube" )
	{
		station.indicator = bz_stations_fit_part( station, "bz_room_contact", offset + ( 10.22, 0, 8.10 ), 0, 0 );
		station.indicator thread bz_stations_supply( station, "electric_switch_used", 2.18 );
	}
	else if ( moving == "bz_room_drops" )
	{
		station.room_drive Hide();
		station.indicator = bz_stations_fit_part( station, "bz_room_crown", offset + ( 6, 3, -10.24 ), 0, 0 );
		station.indicator Hide();
	}
	else if ( moving == "bz_room_wheel" )
	{
		station.room_hand = bz_stations_fit_part( station, "bz_station_needle", offset + ( 8.65, -12, 17.4 ), 0, -44 );
		station.room_cap = bz_stations_fit_part( station, "bz_room_relief", offset + ( 6.5, 13, 16 ), 0, 0 );
		station.indicator = bz_stations_fit_part( station, "bz_room_band", offset + ( 5.4, 0, -19 ), 0, 0 );
		station.indicator thread bz_stations_supply( station, "electricity_on", 1.15 );
	}
}

// Observe the stock switch once. A cabinet assembled after the switch
// starts in the powered pose without replaying the sound or waking the room.
bz_stations_supply( station, flag_name, rise )
{
	level endon( "end_game" );
	level endon( "bz_stations_off" );
	self endon( "death" );
	pending = false;
	while ( !IsDefined( level.flag ) || !IsDefined( level.flag[flag_name] ) || !level.flag[flag_name] )
	{
		pending = true;
		wait 0.25;
	}
	station.room_on = true;
	self notify( "bz_mains" );
	ready = self.bz_home + ( 0, 0, rise );
	if ( !pending )
	{
		self.origin = ready;
		return;
	}
	self.bz_engaging = true;
	self MoveTo( ready, 0.25, 0.05, 0.10 );
	self waittill( "movedone" );
	self.bz_engaging = undefined;
	PlaySoundAtPosition( "bz_station_latch", self.origin );
	// A shared flash of the cabinet lamps. Never cancel the buyer's signal.
	for ( i = 0; i < level.bz_station_fixtures.size; i++ )
	{
		st = level.bz_station_fixtures[i];
		if ( IsDefined( st.pilot ) && !bz_stations_is_match_locked() )
		{
			bz_stations_offer( st );
		}
	}
}

// The fan takes up the weight of the flap, then the hinge settles.
bz_stations_damper()
{
	level endon( "end_game" );
	level endon( "bz_stations_off" );
	self endon( "death" );
	wait 0.30;
	self bz_stations_roll_and_wait( -68, 0.65, 0.25, 0.20 );
	self bz_stations_roll_and_wait( 16, 0.35, 0.10, 0.15 );
	self bz_stations_roll_and_wait( -10, 0.45, 0.20, 0.15 );
	self bz_stations_roll_and_wait( 62, 1.15, 0.45, 0.25 );
}

// The mechanical contact follows the ward lamp. Before power it falls
// back to the red row. After power the white windows stay exposed.
bz_stations_contact( powered )
{
	level endon( "end_game" );
	level endon( "bz_stations_off" );
	self endon( "death" );
	self endon( "bz_mains" );
	upper = self.bz_home + ( 0, 0, 2.18 );
	if ( !powered )
	{
		self MoveTo( upper, 0.30, 0.10, 0.10 );
	}
	wait 0.40;
	self MoveTo( self.bz_home, 0.10, 0.05, 0 );
	wait 0.15;
	self MoveTo( upper, 0.10, 0, 0.05 );
	wait 0.20;
	self MoveTo( self.bz_home, 0.20, 0.05, 0.10 );
	wait 1.55;
	self MoveTo( upper, 0.20, 0.10, 0.05 );
	if ( !powered )
	{
		wait 0.50;
		self MoveTo( self.bz_home, 0.35, 0.05, 0.20 );
	}
}

bz_stations_pressure_band( powered )
{
	level endon( "end_game" );
	level endon( "bz_stations_off" );
	self endon( "death" );
	self endon( "bz_mains" );
	// A second player can start the valve while the switch is still
	// seating the band. Let that stroke finish before taking the mover.
	if ( IsDefined( self.bz_engaging ) )
	{
		self waittill( "movedone" );
	}
	self MoveTo( self.bz_home + ( 0, 0, 3 ), 0.95, 0.35, 0.15 );
	self waittill( "movedone" );
	wait 0.20;
	self MoveTo( self.bz_home, 0.40, 0.10, 0.15 );
	self waittill( "movedone" );
	if ( powered )
	{
		self MoveTo( self.bz_home + ( 0, 0, 1.15 ), 0.75, 0.15, 0.35 );
	}
}

bz_stations_splash()
{
	level endon( "end_game" );
	level endon( "bz_stations_off" );
	self endon( "death" );
	wait 0.30;
	self Show();
	self MoveTo( self.bz_home + ( 0, 0, 2.95 ), 0.10, 0, 0.05 );
	self waittill( "movedone" );
	self MoveTo( self.bz_home, 0.25, 0.20, 0 );
	self waittill( "movedone" );
	self Hide();
}

// Climb into the red, drop when the outlet opens, then build pressure
// again as the wheel shuts. The last stroke restores the original bearing.
bz_stations_relief_gauge()
{
	level endon( "end_game" );
	level endon( "bz_stations_off" );
	self endon( "death" );
	self bz_stations_roll_and_wait( -60, 0.95, 0.35, 0.15 );
	wait 0.20;
	self bz_stations_roll_and_wait( 158, 0.40, 0.10, 0.15 );
	self bz_stations_roll_and_wait( -16, 0.20, 0.05, 0.10 );
	self bz_stations_roll_and_wait( -82, 1.20, 0.35, 0.50 );
}

// Lift with the pressure drop, then let the spring bounce once on its seat.
// Co-op gets the same visible release with no particle cost.
bz_stations_pop_relief()
{
	level endon( "end_game" );
	level endon( "bz_stations_off" );
	self endon( "death" );
	self MoveTo( self.bz_home + ( 0, 0, 4.2 ), 0.20, 0.05, 0.10 );
	self waittill( "movedone" );
	wait 0.35;
	self MoveTo( self.bz_home, 0.35, 0.10, 0.10 );
	self waittill( "movedone" );
	self MoveTo( self.bz_home + ( 0, 0, 0.7 ), 0.10, 0, 0.05 );
	self waittill( "movedone" );
	self MoveTo( self.bz_home, 0.15, 0.05, 0.05 );
	self waittill( "movedone" );
}

// Hide at the funnel before resetting the origin. Otherwise clients
// interpolate an upward streak. The next fall starts on the same sound cue.
bz_stations_rain_drop( crown )
{
	crown thread bz_stations_splash();
	self Show();
	self MoveTo( self.bz_home - ( 0, 0, 22.5 ), 0.35, 0.30, 0 );
	self waittill( "movedone" );
	self Hide();
	self.origin = self.bz_home;
}

bz_stations_room_motion( station )
{
	level endon( "end_game" );
	level endon( "bz_stations_off" );
	self endon( "death" );
	self.bz_room_beat = GetTime();
	if ( station.tone == "draft" )
	{
		// The gust spins the fan up, then the vanes coast between gusts.
		station.indicator thread bz_stations_damper();
		self bz_stations_roll_and_wait( 720, 3, 0.80, 1.4 );
		self bz_stations_roll_and_wait( 360, 14, 0, 11 );
	}
	else if ( station.tone == "relay" )
	{
		// One contact bounce and a long brownout before the relay catches.
		station.indicator thread bz_stations_contact( station.room_on );
		wait 0.40;
		self bz_stations_roll_and_wait( 145, 0.10, 0, 0.05 );
		self bz_stations_roll_and_wait( -92, 0.15, 0.05, 0.05 );
		self bz_stations_roll_and_wait( 77, 0.30, 0.05, 0.15 );
		wait 1.30;
		self bz_stations_roll_and_wait( -130, 0.25, 0.10, 0.10 );
	}
	else if ( station.tone == "drip" )
	{
		wait 0.10;
		self bz_stations_rain_drop( station.indicator );
		wait 0.50;
		self bz_stations_rain_drop( station.indicator );
		wait 0.65;
		self bz_stations_rain_drop( station.indicator );
	}
	else if ( station.tone == "turbine" )
	{
		station.room_hand thread bz_stations_relief_gauge();
		station.indicator thread bz_stations_pressure_band( station.room_on );
		self bz_stations_roll_and_wait( 128, 1.15, 0.20, 0.35 );
		station.room_cap thread bz_stations_pop_relief();
		// Wait for the slots to open before the optional solo puff (#282).
		wait 0.15;
		players = GetPlayers();
		if ( players.size == 1 && IsDefined( level.bz_station_vapour ) )
		{
			fwd = AnglesToForward( station.angles );
			port = station.room_cap.bz_home + fwd * 3.9 + ( 0, 0, 0.8 );
			PlayFX( level.bz_station_vapour, port, ( 0, 0, 1 ) );
		}
		wait 0.25;
		self bz_stations_roll_and_wait( -137, 1.10, 0.35, 0.45 );
		self bz_stations_roll_and_wait( 9, 0.30, 0.10, 0.15 );
	}
}

// Only called from child threads guarded by end_game and mover death.
// Let the engine finish braking before starting a return stroke.
bz_stations_roll_and_wait( degrees, seconds, accel, brake )
{
	self RotateRoll( degrees, seconds, accel, brake );
	self waittill( "rotatedone" );
}

// A single spatial one-shot per interval, even when several players are
// shopping. No looping sound to leak across a Gauntlet map change.
bz_stations_room_tone( map_name )
{
	if ( map_name == "nazi_zombie_asylum" )
	{
		return "relay";
	}
	if ( map_name == "nazi_zombie_sumpf" )
	{
		return "drip";
	}
	if ( map_name == "nazi_zombie_factory" )
	{
		return "turbine";
	}
	return "draft";
}

bz_stations_ambience( map_name )
{
	level endon( "end_game" );
	level endon( "bz_stations_off" );
	tone = bz_stations_room_tone( map_name );
	wait 9;
	while ( IsDefined( level.bz_station_fixtures ) )
	{
		// Do not spend a complete interval on an empty room. Check for
		// arrivals once per second until someone can hear the next cue.
		if ( bz_stations_play_nearby( tone ) )
		{
			wait 17.5;
		}
		else
		{
			wait 1;
		}
	}
}

bz_stations_play_nearby( tone )
{
	if ( bz_stations_is_match_locked() )
	{
		return false;
	}
	players = GetPlayers();
	closest = undefined;
	fitting = undefined;
	range = 240;
	for ( i = 0; i < level.bz_station_fixtures.size; i++ )
	{
		st = level.bz_station_fixtures[i];
		if ( IsDefined( st.cycle_end ) && GetTime() < st.cycle_end )
		{
			continue;
		}
		for ( j = 0; j < players.size; j++ )
		{
			if ( !IsDefined( players[j].origin ) || !IsAlive( players[j] ) )
			{
				continue;
			}
			dist = Distance( st.origin, players[j].origin );
			// If a squad splits up, keep the single spatial sound with
			// the moving fitting while anyone is close enough to see it.
			if ( IsDefined( st.room_drive ) && dist < 240 )
			{
				fitting = st;
			}
			if ( dist < range )
			{
				range = dist;
				closest = st;
			}
		}
	}
	if ( IsDefined( fitting ) )
	{
		closest = fitting;
	}
	if ( IsDefined( closest ) )
	{
		pos = closest.origin + ( 0, 0, 46 );
		if ( IsDefined( closest.room_drive ) )
		{
			pos = closest.room_drive.bz_home;
			closest.room_drive thread bz_stations_room_motion( closest );
		}
		PlaySoundAtPosition( "bz_station_" + tone, pos );
		return true;
	}
	return false;
}

// The two groups of dust have different pivots, depths and periods.
// Always return to the original point after a vent pulse.
bz_stations_drift( vent )
{
	level endon( "end_game" );
	self endon( "death" );
	// Cancel only the previous mover, before installing our own endon.
	self notify( "bz_vent" );
	self endon( "bz_vent" );
	if ( vent )
	{
		// A sale can interrupt either half of the idle roll. Retarget the
		// engine's rotation as well as its translation before resuming.
		self RotateTo( self.bz_rest_angles, 0.45, 0.05, 0.25 );
		self MoveTo( self.bz_home + self.bz_lift * 1.8, 0.45, 0.05, 0.25 );
		self waittill( "movedone" );
		self MoveTo( self.bz_home, 1.55, 0.40, 0.75 );
		self waittill( "movedone" );
	}
	while ( IsDefined( self ) )
	{
		self RotateRoll( self.bz_swirl, self.bz_drift_time, 0.60, 0.85 );
		self MoveTo( self.bz_home + self.bz_lift, self.bz_drift_time, 0.60, 0.85 );
		self waittill( "movedone" );
		self RotateRoll( 0 - self.bz_swirl, self.bz_drift_time + 0.75, 0.95, 1.10 );
		self MoveTo( self.bz_home, self.bz_drift_time + 0.75, 0.95, 1.10 );
		self waittill( "movedone" );
	}
}

bz_stations_start_dust( station, map_name )
{
	// Crosswind in the bunker, rising warm air in the factory,
	// a weak updraft at the asylum and heavy settling mist in the swamp.
	lift = ( 0, 3.8, 3.5 );
	seconds = 3.15;
	if ( map_name == "nazi_zombie_asylum" )
	{
		lift = ( 0, 1.8, 5 );
		seconds = 4.25;
	}
	else if ( map_name == "nazi_zombie_sumpf" )
	{
		lift = ( 0, 2.5, -4 );
		seconds = 5.10;
	}
	else if ( map_name == "nazi_zombie_factory" )
	{
		lift = ( 0, 1.2, 6 );
		seconds = 2.70;
	}
	fwd = AnglesToForward( station.angles );
	station.dust.bz_lift = ( 0 - fwd[1] * lift[1], fwd[0] * lift[1], lift[2] );
	station.dust_far.bz_lift = ( fwd[1] * lift[1], 0 - fwd[0] * lift[1], lift[2] * 0.7 );
	station.dust.bz_swirl = 46;
	station.dust_far.bz_swirl = -64;
	station.dust.bz_rest_angles = station.dust.angles;
	station.dust_far.bz_rest_angles = station.dust_far.angles;
	station.dust.bz_drift_time = seconds;
	station.dust_far.bz_drift_time = seconds + 1.15;
	station.dust thread bz_stations_drift( false );
	station.dust_far thread bz_stations_drift( false );
}

// A glance from either player wakes the cabinet once. Looking away briefly
// or crossing another player's sightline must not keep restarting the lamp.
bz_stations_offer( station )
{
	now = GetTime();
	arriving = !IsDefined( station.last_seen ) || now - station.last_seen >= 2500;
	station.last_seen = now;
	if ( !arriving || ( IsDefined( station.pilot.bz_busy ) && station.pilot.bz_busy ) )
	{
		return;
	}
	station.pilot notify( "bz_signal" );
	station.pilot thread bz_stations_welcome( station.pilot_time );
	if ( IsDefined( station.needle ) )
	{
		station.needle thread bz_stations_tick_gauge( 34 );
	}
}

bz_stations_welcome( duration )
{
	level endon( "end_game" );
	self endon( "death" );
	self endon( "bz_signal" );
	yaw = self.angles[1];
	self RotateTo( ( 0, yaw, 90 ), 0.35, 0.10, 0.15 );
	self waittill( "rotatedone" );
	wait 0.85;
	self RotateTo( ( 0, yaw, -22 ), 0.80, 0.20, 0.40 );
	self waittill( "rotatedone" );
	self thread bz_stations_idle_pilot( duration );
}

// Cancel the previous lamp driver before retargeting its moving shutter.
// Absolute endpoints keep interrupted idle rolls from accumulating drift.
bz_stations_signal( station, paid, priming )
{
	if ( !IsDefined( station ) || !IsDefined( station.pilot ) )
	{
		return;
	}
	if ( ( !paid || ( IsDefined( priming ) && priming ) ) &&
		IsDefined( station.cycle_end ) && GetTime() < station.cycle_end )
	{
		return;
	}
	station.pilot notify( "bz_signal" );
	station.pilot.bz_busy = true;
	station.pilot thread bz_stations_response( station, paid, priming );
}

bz_stations_response( station, paid, priming )
{
	level endon( "end_game" );
	self endon( "death" );
	self endon( "bz_signal" );
	yaw = self.angles[1];
	if ( IsDefined( priming ) && priming )
	{
		// Raise the lamp as the bottle comes up. The actual stroke interrupts
		// this hold. If the buyer leaves or falls, the lamp can still go idle.
		self RotateTo( ( 0, yaw, 90 ), 0.45, 0.10, 0.20 );
		self waittill( "rotatedone" );
		wait 2.8;
	}
	else if ( paid )
	{
		// A brief dip in the supply, then full glass throughout the stroke.
		self RotateTo( ( 0, yaw, 90 ), 0.15, 0.05, 0.05 );
		self waittill( "rotatedone" );
		self bz_stations_roll_and_wait( -60, 0.10, 0, 0.05 );
		self bz_stations_roll_and_wait( 60, 0.15, 0.05, 0.05 );
		remaining = ( station.cycle_end - GetTime() ) / 1000.0;
		if ( remaining > 0 )
		{
			wait remaining;
		}
	}
	else
	{
		self RotateTo( ( 0, yaw, -48 ), 0.20, 0.05, 0.10 );
		self waittill( "rotatedone" );
		wait 0.85;
	}
	self RotateTo( ( 0, yaw, -22 ), 0.60, 0.15, 0.30 );
	self waittill( "rotatedone" );
	self.bz_busy = false;
	self thread bz_stations_idle_pilot( station.pilot_time );
}

// A quarter of the drum carries the lamp glass. Vary the dwell by cabinet
// so the highlights drift apart without using the gameplay random stream.
bz_stations_idle_pilot( duration )
{
	self endon( "bz_signal" );
	level endon( "end_game" );
	self endon( "death" );
	while ( IsDefined( self ) )
	{
		self bz_stations_roll_and_wait( 112, duration, 0.45, 0.55 );
		wait 0.65;
		if ( !IsDefined( self ) )
		{
			return;
		}
		self bz_stations_roll_and_wait( -112, duration + 0.50, 0.60, 0.65 );
		wait duration;
	}
}

// Brief pressure ticks, staggered so the two gauges don't move in lockstep.
// A sale during a tick queues the full stroke without interrupting RotateRoll.
bz_stations_idle_gauge( interval )
{
	level endon( "end_game" );
	self endon( "death" );
	for ( ;; )
	{
		wait interval;
		if ( !IsDefined( self ) )
		{
			return;
		}
		self bz_stations_tick_gauge( 13 );
	}
}

bz_stations_tick_gauge( degrees )
{
	level endon( "end_game" );
	self endon( "death" );
	if ( ( IsDefined( self.bz_sweeping ) && self.bz_sweeping ) ||
		( IsDefined( self.bz_ticking ) && self.bz_ticking ) )
	{
		return;
	}
	self.bz_ticking = true;
	self bz_stations_roll_and_wait( 0 - degrees, 0.15, 0.05, 0.05 );
	self bz_stations_roll_and_wait( degrees, 0.35, 0.10, 0.20 );
	self.bz_ticking = false;
	self notify( "bz_tick_done" );
}

bz_stations_sweep_gauge()
{
	level endon( "end_game" );
	self endon( "death" );
	self.bz_sweeping = true;
	if ( IsDefined( self.bz_ticking ) && self.bz_ticking )
	{
		self waittill( "bz_tick_done" );
	}
	self bz_stations_roll_and_wait( -148, 0.45, 0.10, 0.20 );
	self bz_stations_roll_and_wait( 24, 0.20, 0.05, 0.10 );
	self bz_stations_roll_and_wait( 124, 1.20, 0.30, 0.65 );
	self.bz_sweeping = false;
}

bz_stations_slide( travel, stroke, hold, reset, latch )
{
	level endon( "end_game" );
	self endon( "death" );
	self MoveTo( self.bz_home + travel, stroke, 0.15, 0.20 );
	self waittill( "movedone" );
	wait hold;
	if ( IsDefined( self ) )
	{
		self MoveTo( self.bz_home, reset, 0.20, 0.30 );
		if ( latch )
		{
			self waittill( "movedone" );
			PlaySoundAtPosition( "bz_station_latch", self.origin );
		}
	}
}

// The tally turns over as the ruler leaves its stop. The detent catches
// the compass face, then the counterweight restores the enamel shield.
bz_stations_flip_seal()
{
	level endon( "end_game" );
	self endon( "death" );
	self bz_stations_roll_and_wait( 192, 0.55, 0.15, 0.20 );
	self bz_stations_roll_and_wait( -12, 0.15, 0.05, 0.05 );
	wait 0.65;
	if ( IsDefined( self ) )
	{
		self bz_stations_roll_and_wait( -180, 0.70, 0.20, 0.35 );
	}
}

bz_stations_turn_crank()
{
	level endon( "end_game" );
	self endon( "death" );
	// Run up against the stop and let the spindle settle back one tooth.
	self bz_stations_roll_and_wait( 177, 0.65, 0.20, 0.20 );
	self bz_stations_roll_and_wait( -45, 0.25, 0.05, 0.15 );
	wait 0.25;
	if ( IsDefined( self ) )
	{
		self bz_stations_roll_and_wait( -132, 0.95, 0.20, 0.45 );
		PlaySoundAtPosition( "bz_station_latch", self.origin );
	}
}

// A single short discharge at a fixed cabinet port, timed to the working stroke.
// The model owns the delay so dismantling the Station cancels a pending release.
bz_stations_discharge( station )
{
	level endon( "end_game" );
	self endon( "death" );
	fwd = AnglesToForward( station.angles );
	across = ( 0 - fwd[1], fwd[0], 0 );
	if ( station.id == "class" )
	{
		wait 0.15;
		PlayFX( level.bz_station_spark, self.origin - fwd * 6.3 + across * 6.8 + ( 0, 0, 52.7 ), fwd );
		return;
	}
	if ( station.id == "pap" )
	{
		wait 1.35;
		port = self.origin - fwd * 2.2 + across * 20.1 + ( 0, 0, 68 );
	}
	else
	{
		wait 0.60;
		port = self.origin + fwd * 10 + across * 8.6 + ( 0, 0, 57 );
		if ( station.tone == "drip" )
		{
			PlayFX( level.bz_station_spray, port, ( 0, 0, 1 ) );
			return;
		}
	}
	// Two separated puffs read as the same rising jet without stacking
	// four emissions inside a single 150 ms discharge (#282).
	PlayFX( level.bz_station_vapour, port, ( 0, 0, 1 ) );
	wait 0.15;
	PlayFX( level.bz_station_vapour, port + ( 0, 0, 3.75 ), ( 0, 0, 1 ) );
}

bz_stations_press_latch()
{
	level endon( "end_game" );
	self endon( "death" );
	self waittill( "rotatedone" );
	PlaySoundAtPosition( "bz_station_latch", self.origin );
}

// The last inch of the dose drops as the spindle reaches its stop. Hide
// before resetting the stream so the return stroke never siphons it back.
bz_stations_dispense( stream, yaw )
{
	level endon( "end_game" );
	self endon( "death" );
	stream endon( "death" );
	wait 0.20;
	self RotateTo( ( 0, yaw + 22, 0 ), 0.25, 0.05, 0.10 );
	self waittill( "rotatedone" );
	stream.bz_pouring = true;
	stream Show();
	stream MoveTo( stream.bz_home - ( 0, 0, 3.45 ), 0.15, 0.10, 0 );
	stream waittill( "movedone" );
	wait 0.45;
	self RotateTo( ( 0, yaw, 0 ), 0.30, 0.05, 0.15 );
	wait 0.20;
	stream Hide();
	stream.bz_pouring = false;
	stream.origin = stream.bz_home;
}

bz_stations_cycle( sid )
{
	if ( !IsDefined( level.bz_stations ) || !IsDefined( level.bz_stations[sid] ) )
	{
		return;
	}
	station = level.bz_stations[sid];
	now = GetTime();
	// A burst of purchases shares one stroke. The sound and motion share the same gate.
	if ( !IsDefined( station.model ) || ( IsDefined( station.cycle_end ) && now < station.cycle_end ) )
	{
		return;
	}
	station.cycle_end = now + 2600;
	if ( sid != "arsenal" )
	{
		station.model thread bz_stations_discharge( station );
	}
	PlaySoundAtPosition( "bz_station_" + sid, station.origin + ( 0, 0, 38 ) );
	if ( IsDefined( station.needle ) )
	{
		station.needle thread bz_stations_sweep_gauge();
	}
	if ( sid == "perks" )
	{
		station.sleeves thread bz_stations_slide( ( 0, 0, 12 ), 0.55, 0.55, 0.95, false );
		station.tap thread bz_stations_dispense( station.stream, station.angles[1] );
		station.dust thread bz_stations_drift( true );
		station.dust_far thread bz_stations_drift( true );
		station.slide thread bz_stations_slide( ( 0, 0, -20.8 ), 0.60, 0.25, 1.25, true );
	}
	else if ( sid == "class" )
	{
		fwd = AnglesToForward( station.angles );
		station.seal thread bz_stations_flip_seal();
		across = ( 0 - fwd[1], fwd[0], 0 );
		// Trace 7.6 units up the 20-degree glass as the ruler crosses it.
		station.slide thread bz_stations_slide( across * 17.2, 1.05, 0.25, 0.75, true );
		station.reader thread bz_stations_slide( across * 17.2 - fwd * 7.142 + ( 0, 0, 2.60 ), 1.05, 0.25, 0.75, false );
	}
	else if ( sid == "arsenal" )
	{
		station.screen thread bz_stations_slide( ( 0, 0, 22.5 ), 0.65, 0.55, 0.85, false );
		fwd = AnglesToForward( station.angles );
		station.till thread bz_stations_slide( fwd * 3.8, 0.65, 0.50, 0.95, false );
		station.crank thread bz_stations_turn_crank();
	}
	else if ( sid == "pap" )
	{
		station.cycle_end = now + 3000;
		// Close along the cabinet axis, including on the angled Comm Room wall.
		fwd = AnglesToForward( station.angles );
		across = ( 0 - fwd[1], fwd[0], 0 );
		station.jaw_left thread bz_stations_slide( across * 10.8, 0.85, 0.75, 1.05, false );
		station.jaw_right thread bz_stations_slide( across * -10.8, 0.85, 0.75, 1.05, false );
		station.lower_roller thread bz_stations_press_latch();
		station.lower_roller RotateRoll( -720, 3, 0.35, 0.75 );
		station.upper_roller RotateRoll( 720, 3, 0.35, 0.75 );
		station.flywheel RotateRoll( -1080, 3, 0.35, 0.75 );
		station.slide thread bz_stations_slide( ( 0, 0, 10 ), 0.70, 0.65, 1.45, false );
	}
	bz_stations_signal( station, true );
}

bz_stations_spawn_one( map_name, spec )
{
	pos = bz_stations_snap_to_floor( spec.origin );

	anchor = Spawn( "script_origin", pos );
	anchor.angles = spec.angles;
	anchor.bz_station_id = spec.id;
	anchor.bz_menu_name = spec.menu_name;
	anchor.bz_display_name = spec.display_name;

	trig = Spawn( "trigger_radius", pos, 0, 64, 72 );
	trig SetCursorHint( "HINT_NOICON" );
	// Omit engine SetHintString so only the facing+LOS-gated custom HUD prompt renders (no doubled ungated prompt! F26/O23).
	trig.bz_station_id = spec.id;

	model_name = bz_stations_get_model_for_station( map_name, spec.id );
	vis = undefined;
	if ( model_name != "" )
	{
		vis = Spawn( "script_model", pos );
		vis.angles = spec.angles;
		vis SetModel( model_name );
		vis SetContents( 0 );
		vis NotSolid();
		vis.bz_station_id = spec.id;
	}

	station = SpawnStruct();
	station.id = spec.id;
	station.menu_name = spec.menu_name;
	station.display_name = spec.display_name;
	station.hint_string = spec.hint_string;
	station.origin = pos;
	station.angles = spec.angles;
	station.paired_with_native_pap = spec.paired_with_native_pap;
	station.anchor = anchor;
	station.trigger = trig;
	station.model = vis;
	station.model_name = model_name;

	if ( !IsDefined( level.bz_stations[spec.id] ) )
	{
		level.bz_stations[spec.id] = station;
	}
	level.bz_station_list[level.bz_station_list.size] = station;
	level.bz_station_entities[level.bz_station_entities.size] = anchor;
	level.bz_station_entities[level.bz_station_entities.size] = trig;
	if ( IsDefined( vis ) )
	{
		level.bz_station_entities[level.bz_station_entities.size] = vis;
		station.tone = bz_stations_room_tone( map_name );
		bz_stations_fit_parts( station );
		station.pilot thread bz_stations_idle_pilot( station.pilot_time );
		if ( IsDefined( station.dust ) )
		{
			bz_stations_fit_room( station, map_name );
			bz_stations_start_dust( station, map_name );
		}
		bz_stations_track_fixture( station );
		if ( station.id == "perks" )
		{
			station.needle thread bz_stations_idle_gauge( 4.25 );
		}
		else if ( station.id == "class" )
		{
			station.needle thread bz_stations_idle_gauge( 5.85 );
		}
	}

	model_label = model_name;
	if ( model_label == "" )
	{
		model_label = "none";
	}

	fields = [];
	fields[0] = bz_log_kv( "map", map_name );
	fields[1] = bz_log_kv( "station", spec.id );
	fields[2] = bz_log_kv( "menu", spec.menu_name );
	fields[3] = bz_log_kv( "x", Int( pos[0] ) );
	fields[4] = bz_log_kv( "y", Int( pos[1] ) );
	fields[5] = bz_log_kv( "z", Int( pos[2] ) );
	fields[6] = bz_log_kv( "paired_native", maps\_bz_hooks::bz_bool_int( spec.paired_with_native_pap ) );
	fields[7] = bz_log_kv( "model", model_label );
	fields[8] = bz_log_kv( "yaw", spec.angles[1] );
	bz_log_emit( "STATION_SPAWN", bz_log_join( fields ) );

	station thread bz_station_trigger_think();
	return station;
}

// The engine can still report a live entity after a guest loses control of their loadout.
bz_stations_player_unavailable( player )
{
	if ( !IsDefined( player ) || !IsAlive( player ) ||
		( IsDefined( player.sessionstate ) && player.sessionstate != "playing" ) ||
		( IsDefined( player.is_zombie ) && player.is_zombie ) )
	{
		return true;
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

// True while player is reviving a teammate: stock gives the reviver a progress bar for the revive,
// and a held Use inside a downed teammate's revive trigger is (about to be) a revive.
bz_stations_is_player_reviving( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	if ( IsDefined( player.reviveProgressBar ) )
	{
		return true;
	}
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		other = players[i];
		if ( !IsDefined( other ) || other == player || !IsDefined( other.revivetrigger ) )
		{
			continue;
		}
		if ( player IsTouching( other.revivetrigger ) )
		{
			return true;
		}
	}
	return false;
}

bz_stations_is_match_locked()
{
	if ( IsDefined( level.coop_held ) )
	{
		return true;
	}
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

bz_stations_is_held_primary( player, weapon_name )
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

bz_stations_set_client_dvar_cached( player, key, val )
{
	if ( !IsDefined( player ) || !IsDefined( key ) || key == "" )
	{
		return;
	}
	str_val = "" + val;
	if ( !IsDefined( player.bz_ui_dvar_cache ) )
	{
		player.bz_ui_dvar_cache = [];
	}
	if ( IsDefined( player.bz_ui_dvar_cache[key] ) && player.bz_ui_dvar_cache[key] == str_val )
	{
		return;
	}
	player.bz_ui_dvar_cache[key] = str_val;
	player SetClientDvar( key, str_val );
}

// Mirror the host's companions gate per client so co-op guests see the Squad Station hire panel.
bz_stations_sync_companions_gate( player )
{
	companions_ui = 0;
	if ( maps\_bz_hooks::bz_is_gate_open( "companions" ) )
	{
		companions_ui = 1;
	}
	bz_stations_set_client_dvar_cached( player, "ui_bz_companions_enabled", companions_ui );
	return companions_ui;
}

bz_stations_player_facing_station( player, station )
{
	if ( !IsDefined( player ) || !IsDefined( station ) || !IsDefined( player.origin ) || !IsDefined( station.origin ) )
	{
		return true;
	}
	// A wall buy is faced at its model on the wall, not at the floor spot in front of it.
	target = station.origin;
	if ( IsDefined( station.face_origin ) )
	{
		target = station.face_origin;
	}
	dx = target[0] - player.origin[0];
	dy = target[1] - player.origin[1];
	dist_xy = Distance( ( player.origin[0], player.origin[1], 0 ), ( target[0], target[1], 0 ) );
	// Touching the kiosk face directly always interacts cleanly.
	if ( dist_xy <= 24 )
	{
		return true;
	}
	ang = player GetPlayerAngles();
	if ( !IsDefined( ang ) )
	{
		ang = player.angles;
	}
	if ( !IsDefined( ang ) )
	{
		return true;
	}
	fwd = AnglesToForward( ( 0, ang[1], 0 ) );
	dot = ( fwd[0] * ( dx / dist_xy ) ) + ( fwd[1] * ( dy / dist_xy ) );
	return dot >= 0.40;
}

bz_stations_has_line_of_sight( player, station )
{
	if ( !IsDefined( player ) || !IsDefined( station ) || !IsDefined( player.origin ) || !IsDefined( station.origin ) )
	{
		return true;
	}
	// Verify no solid room divider wall (e.g. Verruckt N/S electric wall) separates player from station (F23).
	p_eye = ( player.origin[0], player.origin[1], player.origin[2] + 44 );
	s_mid = ( station.origin[0], station.origin[1], station.origin[2] + 36 );
	if ( Distance( p_eye, s_mid ) <= 20 )
	{
		return true;
	}
	tr = BulletTrace( p_eye, s_mid, false, player );
	if ( !IsDefined( tr ) || !IsDefined( tr["fraction"] ) || tr["fraction"] >= 0.90 )
	{
		return true;
	}
	if ( IsDefined( tr["position"] ) && Distance( tr["position"], s_mid ) <= 18 )
	{
		return true;
	}
	return false;
}

// Last Stand uses a trigger_radius outside the stock trigger_use watcher.
// Spend the revive press even if the player only turns to the wall afterwards.
bz_stations_consume_revive_use( player )
{
	if ( !bz_stations_is_player_reviving( player ) )
	{
		return false;
	}
	if ( !IsDefined( player.bz_station_use_held ) )
	{
		player thread bz_stations_consume_held_use();
	}
	return true;
}

bz_station_trigger_think()
{
	level endon( "end_game" );
	self.trigger endon( "death" );

	for ( ;; )
	{
		self.trigger waittill( "trigger", player );
		if ( !IsDefined( player ) || !IsPlayer( player ) || bz_stations_player_unavailable( player ) || bz_stations_is_match_locked() )
		{
			continue;
		}
		if ( !bz_stations_is_station_enabled( self.id ) )
		{
			continue;
		}
		// The radius trigger keeps firing while Use is held. Reopening the
		// panel can reset focus and clears any pending paid stroke.
		if ( ( IsDefined( player.bz_station_open ) && player.bz_station_open ) || !player UseButtonPressed() )
		{
			continue;
		}
		if ( bz_stations_consume_revive_use( player ) )
		{
			continue;
		}

		// Resolve the exact eligible station (range + LOS + facing) and sync HUD immediately if prompt went stale between ticks (A14/S14/O23/F26).
		target_id = bz_stations_resolve_use_target( player, "" );
		if ( !IsDefined( target_id ) || target_id == "" )
		{
			bz_stations_update_prompt_hud( player );
			continue;
		}
		if ( !IsDefined( player.bz_station_prompt_id ) || player.bz_station_prompt_id != target_id )
		{
			bz_stations_update_prompt_hud( player );
		}

		now = GetTime();
		if ( IsDefined( player.bz_station_next_use_time ) && now < player.bz_station_next_use_time )
		{
			continue;
		}
		is_wallbuy = bz_wallbuy_is_id( target_id );
		if ( !is_wallbuy )
		{
			// A stock Use trigger can take this same press, as the Nacht spawn Kar98k does (#371).
			// Give its notify a frame to land, then refuse a press that already bought something.
			// Use must still be down: the spent press's timer clears on its release, which can land in
			// this very frame, so a released press would otherwise open the menu (#399).
			wait( 0.05 );
			if ( !IsDefined( player ) || !player UseButtonPressed() || bz_stations_consume_revive_use( player ) )
			{
				continue;
			}
		}
		if ( IsDefined( player.bz_station_use_consumed ) )
		{
			continue;
		}
		// A shove or turn during the stock trigger wait can invalidate the original prompt.
		if ( !is_wallbuy && bz_stations_resolve_use_target( player, "" ) != target_id )
		{
			continue;
		}
		player.bz_station_next_use_time = GetTime() + 450;

		// A held +activate on the kiosk trigger is real player input (#141).
		opened = bz_stations_open_for_player( player, target_id, "ui" );
		// A drink can close the menu before the player lifts the key.
		if ( IsDefined( opened ) && opened )
		{
			player thread bz_stations_consume_held_use();
		}
	}
}

// Every stock trigger_use (wall buys, perk machines, the Box, doors) spends the press that fires it.
bz_stations_watch_stock_use()
{
	level endon( "end_game" );
	self.trigger endon( "death" );

	for ( ;; )
	{
		self.trigger waittill( "trigger", player );
		if ( IsDefined( player ) && IsPlayer( player ) )
		{
			player thread bz_stations_consume_held_use();
		}
	}
}

// A spent press opens no Station menu for 0.5 s, nor until Use is released (#371).
// A later press restamps the field, so only the newest timer clears it.
bz_stations_consume_held_use()
{
	self endon( "disconnect" );

	stamp = GetTime();
	self.bz_station_use_consumed = stamp;
	// A new revive can start during the cooldown of a press already released.
	self.bz_station_use_held = true;
	// Observe release from the first frame. Otherwise a new hold begun during
	// the cooldown looks like the original press and stays blocked indefinitely.
	while ( IsDefined( self ) && self UseButtonPressed() )
	{
		wait( 0.05 );
	}
	self.bz_station_use_held = undefined;
	remaining_ms = 500 - ( GetTime() - stamp );
	if ( remaining_ms > 0 )
	{
		wait( remaining_ms / 1000.0 );
	}
	if ( IsDefined( self.bz_station_use_consumed ) && self.bz_station_use_consumed == stamp )
	{
		self.bz_station_use_consumed = undefined;
	}
}

// Preserve the test API signature used by the visual tour.
bz_stations_format_prompt_text( station_id, display_name )
{
	return "Hold [{+activate}] to open the " + display_name;
}

bz_stations_ensure_prompt_hud( player )
{
	if ( !bz_enabled() || !IsDefined( player ) || !IsDefined( level.bz_station_prompt_huds ) )
	{
		return undefined;
	}
	if ( IsDefined( player.bz_station_prompt_hud ) )
	{
		return player.bz_station_prompt_hud;
	}

	hud = NewClientHudElem( player );
	hud.alignX = "center";
	hud.alignY = "middle";
	hud.horzAlign = "center";
	hud.vertAlign = "middle";
	hud.x = 0;
	// Match the stock Cursorhints lane below the crosshair.
	hud.y = 70;
	hud.fontScale = 1.2;
	hud.color = ( 1, 1, 1 );
	hud.alpha = 0;
	hud.sort = 10;
	hud.hidewheninmenu = true;
	hud.archived = false;
	player.bz_station_prompt_hud = hud;
	level.bz_station_prompt_huds[level.bz_station_prompt_huds.size] = hud;
	player.bz_station_prompt_text = "";
	return hud;
}

bz_stations_hide_prompt_hud( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	player.bz_station_prompt_id = "";
	player.bz_station_prompt_text = "";
	player.bz_viewing_cycle = undefined;
	if ( IsDefined( player.bz_station_prompt_hud ) )
	{
		player.bz_station_prompt_hud.alpha = 0;
	}
}

bz_stations_watch_prompt_disconnect()
{
	level endon( "end_game" );
	self waittill( "disconnect" );

	if ( !IsDefined( self.bz_station_prompt_hud ) )
	{
		return;
	}

	hud = self.bz_station_prompt_hud;
	self.bz_station_prompt_hud = undefined;
	self.bz_station_prompt_id = "";
	self.bz_station_prompt_text = "";
	// Keep the level's HUD list dense so end-game cleanup visits every handle.
	kept = [];
	for ( i = 0; i < level.bz_station_prompt_huds.size; i++ )
	{
		elem = level.bz_station_prompt_huds[i];
		if ( IsDefined( elem ) && elem != hud )
		{
			kept[kept.size] = elem;
		}
	}
	level.bz_station_prompt_huds = kept;
	hud Destroy();
}

bz_stations_is_player_in_station_range( player, st )
{
	if ( !IsDefined( player ) || !IsDefined( player.origin ) || !IsDefined( st ) || !IsDefined( st.origin ) )
	{
		return false;
	}
	if ( !bz_stations_is_station_enabled( st.id ) )
	{
		return false;
	}
	dz = player.origin[2] - st.origin[2];
	if ( dz < -32.0 || dz > 72.0 )
	{
		return false;
	}
	dist = Distance( ( player.origin[0], player.origin[1], 0 ), ( st.origin[0], st.origin[1], 0 ) );
	if ( dist > 64.0 )
	{
		return false;
	}
	if ( !bz_stations_player_facing_station( player, st ) )
	{
		return false;
	}
	if ( !bz_stations_has_line_of_sight( player, st ) )
	{
		return false;
	}
	return true;
}

bz_stations_get_instances()
{
	if ( IsDefined( level.bz_station_list ) && level.bz_station_list.size > 0 )
	{
		return level.bz_station_list;
	}

	// Fixture and legacy callers can populate only the primary registry.
	stations = [];
	if ( IsDefined( level.bz_stations ) )
	{
		ids = [];
		ids[0] = "perks";
		ids[1] = "class";
		ids[2] = "arsenal";
		ids[3] = "pap";
		for ( i = 0; i < ids.size; i++ )
		{
			st = level.bz_stations[ids[i]];
			if ( IsDefined( st ) )
			{
				stations[stations.size] = st;
			}
		}
	}
	return stations;
}

// Shared station selection for both the proximity prompt HUD and trigger interaction.
// Uses the exact trigger_radius(origin, 64, 72) cylinder so overlapping triggers always
// open the same station shown on the player's HUD.
bz_stations_find_nearest_in_range( player )
{
	if ( !IsDefined( player ) || !IsDefined( player.origin ) )
	{
		return undefined;
	}

	best = undefined;
	best_dist = 64.0;
	stations = bz_stations_get_instances();
	for ( i = 0; i < stations.size; i++ )
	{
		st = stations[i];
		if ( !bz_stations_is_player_in_station_range( player, st ) )
		{
			continue;
		}
		dist = Distance( ( player.origin[0], player.origin[1], 0 ), ( st.origin[0], st.origin[1], 0 ) );
		if ( dist <= best_dist )
		{
			best_dist = dist;
			best = st;
		}
	}
	return best;
}

// Prefer the currently displayed station while it remains eligible so pressing Use
// between HUD ticks cannot open a different overlapping station.
bz_stations_resolve_use_target( player, fallback_id )
{
	if ( IsDefined( player ) && IsDefined( player.bz_station_prompt_id ) && player.bz_station_prompt_id != "" )
	{
		stations = bz_stations_get_instances();
		for ( i = 0; i < stations.size; i++ )
		{
			st = stations[i];
			if ( IsDefined( st ) && st.id == player.bz_station_prompt_id && bz_stations_is_player_in_station_range( player, st ) )
			{
				return st.id;
			}
		}
	}
	nearest = bz_stations_find_nearest_in_range( player );
	if ( IsDefined( nearest ) )
	{
		return nearest.id;
	}
	return fallback_id;
}

bz_stations_update_prompt_hud( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	if ( !bz_enabled() || bz_stations_player_unavailable( player ) || !IsDefined( player.origin ) ||
		!IsDefined( level.bz_stations ) ||
		( IsDefined( level.intermission ) && level.intermission ) ||
		( IsDefined( player.bz_station_open ) && player.bz_station_open ) )
	{
		bz_stations_hide_prompt_hud( player );
		return;
	}

	best = bz_stations_find_nearest_in_range( player );

	if ( !IsDefined( best ) || bz_stations_is_player_reviving( player ) )
	{
		bz_stations_hide_prompt_hud( player );
		return;
	}
	hud = bz_stations_ensure_prompt_hud( player );
	if ( !IsDefined( hud ) )
	{
		return;
	}

	label = bz_stations_format_prompt_text( best.id, best.display_name );
	if ( IsDefined( best.wall_item ) )
	{
		label = bz_wallbuy_prompt_text( player, best );
	}
	player.bz_station_prompt_id = best.id;
	if ( bz_stations_is_match_locked() )
	{
		label = "Stations are closed until the next Stage";
		player.bz_station_prompt_id = "";
	}
	else if ( IsDefined( best.pilot ) )
	{
		bz_stations_offer( best );
	}
	if ( player.bz_station_prompt_text != label )
	{
		hud SetText( label );
		player.bz_station_prompt_text = label;
	}
	// The buyer just used this prompt. Leave the moving parts visible
	// behind it, then restore full contrast as the machine comes to rest.
	// Use stays live throughout and the other players keep their prompts.
	if ( IsDefined( player.bz_drink ) && IsDefined( player.bz_viewing_cycle ) &&
		player.bz_viewing_cycle == "perks" && player.bz_station_prompt_id == "perks" )
	{
		hud.alpha = 0.35;
		return;
	}
	if ( IsDefined( player.bz_viewing_cycle ) && player.bz_viewing_cycle == player.bz_station_prompt_id &&
		IsDefined( best.cycle_end ) )
	{
		remaining = best.cycle_end - GetTime();
		if ( remaining > 0 )
		{
			opacity = 0.35;
			if ( remaining < 500 )
			{
				opacity = 1 - 0.65 * remaining / 500.0;
			}
			hud.alpha = opacity;
			return;
		}
	}
	player.bz_viewing_cycle = undefined;
	hud.alpha = 1;
}

// Custom facing+LOS-gated HUD prompt (engine trigger SetHintString is intentionally omitted so prompts never double or leak through walls).
bz_stations_watch_player_prompt()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.05 );
		bz_stations_update_prompt_hud( self );
		bz_stations_refresh_open_balance( self );
		// A teammate can call a drop while this player has the Squad menu open.
		if ( IsDefined( self.bz_active_station_id ) && self.bz_active_station_id == "arsenal" &&
			IsDefined( self.gauntlet_supply_used ) && self.gauntlet_supply_used != bz_stations_supply_used() )
		{
			bz_stations_sync_requisitions( self, bz_state_get_score_safe( self ) );
		}
		if ( IsDefined( self.bz_active_station_id ) && self.bz_active_station_id == "pap" )
		{
			// The engine can finish a PaP variant switch after the purchase sync runs.
			weapon = bz_stations_get_player_weapon_safe( self );
			if ( weapon != self.bz_pap_ui_weapon )
			{
				bz_stations_sync_pap_ui( self, weapon, bz_state_get_score_safe( self ) );
			}
		}
	}
}

// A squad payout can cross a price boundary while the menu stays open.
// Use the same cached labels as a purchase, and leave closed clients alone.
bz_stations_refresh_open_balance( player )
{
	if ( !IsDefined( player.bz_station_open ) || !player.bz_station_open )
	{
		return;
	}
	if ( IsDefined( player.bz_station_ui_score ) && player.bz_station_ui_score == bz_state_get_score_safe( player ) )
	{
		return;
	}
	bz_stations_sync_player_ui( player, undefined, true );
}

bz_stations_cleanup()
{
	if ( IsDefined( level.bz_station_entities ) )
	{
		for ( i = 0; i < level.bz_station_entities.size; i++ )
		{
			ent = level.bz_station_entities[i];
			if ( IsDefined( ent ) )
			{
				ent Delete();
			}
		}
	}

	level.bz_station_entities = [];
	level.bz_stations = [];
	level.bz_station_list = [];
	level.bz_station_fixtures = [];
	level.bz_stations_initialized = false;

	if ( IsDefined( level.bz_station_prompt_huds ) )
	{
		for ( i = 0; i < level.bz_station_prompt_huds.size; i++ )
		{
			hud = level.bz_station_prompt_huds[i];
			if ( IsDefined( hud ) )
			{
				hud Destroy();
			}
		}
		level.bz_station_prompt_huds = [];
	}

	players = GetPlayers();
	if ( IsDefined( players ) )
	{
		for ( i = 0; i < players.size; i++ )
		{
			p = players[i];
			if ( IsDefined( p ) )
			{
				p.bz_station_prompt_hud = undefined;
				p.bz_station_prompt_id = "";
				p.bz_station_prompt_text = "";
				bz_stations_close_for_player( p );
			}
		}
	}
	level notify( "bz_stations_off" );
}

// ---------------------------------------------------------------------------
// Player Stock State Helpers & Per-Player Client UI Dvar Sync
// ---------------------------------------------------------------------------

bz_stations_sync_stock_perks( player )
{
	// The down hook clears ownership before stock Last Stand finishes teardown.
	// A UI refresh must not copy the outgoing specialties back into that empty row.
	if ( bz_stations_player_unavailable( player ) )
	{
		return;
	}
	bz_state_ensure_init( player );

	if ( player HasPerk( "specialty_armorvest" ) )
	{
		player.bz_perks["juggernog"] = true;
	}
	if ( player HasPerk( "specialty_fastreload" ) )
	{
		player.bz_perks["speed_cola"] = true;
	}
	if ( player HasPerk( "specialty_rof" ) )
	{
		player.bz_perks["double_tap"] = true;
	}
	if ( player HasPerk( "specialty_quickrevive" ) )
	{
		player.bz_perks["quick_revive"] = true;
	}
}

bz_stations_is_drinking_perk( player )
{
	if ( IsDefined( player.bz_drink ) )
	{
		// A mod drink (#394) is paid but held until the bottle is finished.
		return true;
	}
	// Searched as a list: the current weapon lags the switch, and HasWeapon() needs a precached name.
	weapons = player GetWeaponsList();
	for ( i = 0; IsDefined( weapons ) && i < weapons.size; i++ )
	{
		if ( IsSubStr( weapons[i], "zombie_perk_bottle_" ) )
		{
			return true;
		}
	}
	return false;
}

bz_stations_get_player_weapon_safe( player )
{
	if ( !IsDefined( player ) )
	{
		return "";
	}
	weap = bz_normalize_id( player GetCurrentWeapon() );
	if ( weap == "" || weap == "none" )
	{
		return "";
	}
	return weap;
}

bz_stations_is_weapon_pap( player, weapon_name )
{
	norm = bz_normalize_id( weapon_name );
	if ( norm == "" || norm == "none" )
	{
		return false;
	}
	if ( IsSubStr( norm, "_upgraded" ) )
	{
		return true;
	}
	if ( bz_get_custom_pap_tier_from_weapon( norm ) >= 1 )
	{
		return true;
	}
	base = bz_strip_pap_suffix( norm );
	if ( IsDefined( player ) && IsDefined( player.bz_pap_weapons ) )
	{
		if ( ( IsDefined( player.bz_pap_weapons[norm] ) && player.bz_pap_weapons[norm] ) ||
			( base != "" && IsDefined( player.bz_pap_weapons[base] ) && player.bz_pap_weapons[base] ) )
		{
			return true;
		}
	}
	return false;
}

bz_stations_player_has_bowie( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	if ( player HasPerk( "specialty_altmelee" ) )
	{
		return true;
	}
	if ( IsDefined( player.has_altmelee ) && player.has_altmelee )
	{
		return true;
	}
	if ( IsDefined( player.bz_has_bowie ) && player.bz_has_bowie )
	{
		return true;
	}
	if ( IsDefined( player.bz_owns_bowie ) && player.bz_owns_bowie )
	{
		return true;
	}
	return false;
}

bz_stations_is_infinite_item( weap_name )
{
	rules = bz_stations_get_rules_api();
	return [[ rules.bz_is_infinite_single_item_weapon ]]( weap_name );
}

bz_stations_get_element_target_stock( player, weap_name )
{
	if ( bz_stations_is_infinite_item( weap_name ) )
	{
		return 0;
	}
	rules = bz_stations_get_rules_api();
	has_double_ammo = bz_state_has_apex( player, "double_ammo" );
	is_dpap = bz_state_has_pap_upgrade( player, "double_pap", weap_name );
	ammo_mult = [[ rules.bz_calc_reserve_ammo_mult ]]( has_double_ammo, is_dpap, player );

	base_max = [[ rules.bz_get_element_base_reserve ]]( weap_name );
	if ( !IsDefined( base_max ) || Int( base_max ) <= 0 )
	{
		base_max = WeaponMaxAmmo( weap_name );
	}
	if ( !IsDefined( base_max ) || Int( base_max ) <= 0 )
	{
		base_max = 120;
	}
	return Int( Int( base_max ) * ammo_mult );
}

bz_stations_get_weapon_display_name( weapon_name, omit_pap_suffix )
{
	w = bz_normalize_id( weapon_name );
	if ( w == "" || w == "none" )
	{
		return "NONE";
	}
	pap_tier = bz_get_custom_pap_tier_from_weapon( w );
	base_custom = bz_strip_pap_suffix( w );
	pap_suffix = "";
	include_tier = !IsDefined( omit_pap_suffix ) || !omit_pap_suffix;
	if ( include_tier && pap_tier == 1 )
	{
		pap_suffix = " (PaP)";
	}
	else if ( include_tier && pap_tier == 2 )
	{
		pap_suffix = " (PaP II)";
	}
	if ( base_custom == "bz_acid_sprayer" )
	{
		return "Acid Sprayer" + pap_suffix;
	}
	if ( base_custom == "bz_cryo_cannon" )
	{
		return "Cryo Cannon" + pap_suffix;
	}
	if ( base_custom == "bz_multi_crossbow" )
	{
		return "Multi-Crossbow" + pap_suffix;
	}

	is_upg = IsSubStr( w, "_upgraded" );
	base = w;
	if ( is_upg )
	{
		base = GetSubStr( w, 0, w.size - 9 );
	}
	if ( IsSubStr( base, "zombie_" ) && GetSubStr( base, 0, 7 ) == "zombie_" )
	{
		base = GetSubStr( base, 7, base.size );
	}

	label = base;
	if ( base == "colt" ) { label = "M1911"; }
	else if ( base == "thompson" ) { label = "Thompson"; }
	else if ( base == "mp40" ) { label = "MP40"; }
	else if ( base == "stg44" ) { label = "STG-44"; }
	else if ( base == "bar" || base == "bar_bipod" ) { label = "BAR"; }
	else if ( base == "30cal" || base == "30cal_bipod" ) { label = "Browning M1919"; }
	else if ( base == "fg42" || base == "fg42_bipod" ) { label = "FG42"; }
	else if ( base == "mg42" || base == "mg42_bipod" ) { label = "MG42"; }
	else if ( base == "ppsh" ) { label = "PPSh-41"; }
	else if ( base == "shotgun" ) { label = "M1897 Trench Gun"; }
	else if ( base == "doublebarrel" ) { label = "Double-Barreled Shotgun"; }
	else if ( base == "doublebarrel_sawed_grip" || base == "doublebarrel_sawed" ) { label = "Sawed-Off Shotgun"; }
	else if ( base == "gewehr43" ) { label = "Gewehr 43"; }
	else if ( base == "m1carbine" ) { label = "M1A1 Carbine"; }
	else if ( base == "m1garand" ) { label = "M1 Garand"; }
	else if ( base == "m1garand_gl" || base == "m1garand_gl_zombie" ) { label = "M1 Garand w/ Launcher"; }
	else if ( base == "kar98k" ) { label = "Kar98k"; }
	else if ( base == "kar98k_scoped" || base == "kar98k_scoped_zombie" ) { label = "Scoped Kar98k"; }
	else if ( base == "springfield" ) { label = "Springfield"; }
	else if ( base == "sw_357" ) { label = ".357 Magnum"; }
	else if ( base == "walther" ) { label = "Walther P38"; }
	else if ( base == "type100_smg" ) { label = "Type 100"; }
	else if ( base == "type99_lmg" || base == "type99_rifle" ) { label = "Type 99"; }
	else if ( base == "type99_rifle_scoped_zombie" ) { label = "Scoped Type 99"; }
	else if ( base == "arisaka" ) { label = "Arisaka"; }
	else if ( base == "ray_gun" ) { label = "Ray Gun"; }
	else if ( base == "tesla_gun" ) { label = "Wunderwaffe DG-2"; }
	else if ( base == "ptrs41_zombie" || base == "ptrs41" ) { label = "PTRS-41"; }
	else if ( base == "m2_flamethrower_zombie" || base == "m2_flamethrower" ) { label = "M2 Flamethrower"; }
	else if ( base == "panzerschrek" || base == "panzerschrek_zombie" ) { label = "Panzerschreck"; }
	else if ( base == "colt_dirty_harry" ) { label = "M1911"; }

	if ( include_tier && is_upg )
	{
		return label + " (PaP)";
	}
	return label;
}

// Public UI sync seam for Chunk 3 modules (T4/T5/T6) and Station menu refreshes.
// Uses per-player SetClientDvar exclusively so Co-op teammates are never affected.
bz_stations_sync_player_ui( player, feedback, defer_arsenal )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}
	// Held while a Gauntlet Stage restore is still ahead (#294): see bz_stations_on_player_connect.
	// Only the Companions gate mirror goes out, so a guest knows the host's gate from connect.
	if ( IsDefined( player.bz_ui_sync_hold_until ) && GetTime() < player.bz_ui_sync_hold_until )
	{
		bz_stations_sync_companions_gate( player );
		return;
	}

	rules = bz_stations_get_rules_api();
	state = bz_stations_get_state_api();

	bz_state_ensure_init( player );
	bz_stations_sync_stock_perks( player );
	if ( bz_stations_player_has_bowie( player ) )
	{
		[[ state.bz_state_sync_bowie_ownership ]]( player, true );
	}

	score = bz_state_get_score_safe( player );
	active_class = [[ state.bz_state_get_class ]]( player );
	weapon_name = bz_stations_get_player_weapon_safe( player );

	if ( !IsDefined( feedback ) && IsDefined( player.bz_station_shortfall ) && player.bz_station_shortfall != score )
	{
		feedback = "Your balance changed.";
	}
	player.bz_station_ui_score = score;
	bz_stations_set_client_dvar_cached( player, "ui_bz_score", "POINTS: " + score );
	companions_ui = bz_stations_sync_companions_gate( player );
	if ( active_class == "" )
	{
		bz_stations_set_client_dvar_cached( player, "ui_bz_class", "CLASS: NONE" );
	}
	else
	{
		cls_name = bz_get_item_display_name( "class", active_class );
		if ( !IsDefined( cls_name ) )
		{
			cls_name = active_class;
		}
		bz_stations_set_client_dvar_cached( player, "ui_bz_class", "CLASS: " + cls_name );
	}

	// Standard Perks & Perk Tier 2 status dvars
	std_ids = [[ rules.bz_get_standard_perk_ids ]]();
	for ( i = 0; i < std_ids.size; i++ )
	{
		pid = std_ids[i];
		has_t1 = [[ state.bz_state_has_perk ]]( player, pid );
		p_cost = [[ rules.bz_get_standard_perk_price ]]( pid );
		if ( has_t1 )
		{
			bz_stations_set_row_ui( player, "ui_bz_perk_" + pid, "OWNED", 3 );
		}
		else if ( score >= p_cost )
		{
			bz_stations_set_row_ui( player, "ui_bz_perk_" + pid, "BUY " + p_cost, 1 );
		}
		else
		{
			bz_stations_set_row_ui( player, "ui_bz_perk_" + pid, "NEED " + p_cost, 2 );
		}

		t2_cost = [[ rules.bz_get_perk_t2_price ]]( pid );
		if ( [[ state.bz_state_has_perk_t2 ]]( player, pid ) )
		{
			bz_stations_set_row_ui( player, "ui_bz_t2_" + pid, "OWNED", 3 );
		}
		else if ( !has_t1 )
		{
			bz_stations_set_row_ui( player, "ui_bz_t2_" + pid, "REQ TIER 1", 0 );
		}
		else if ( score >= t2_cost )
		{
			bz_stations_set_row_ui( player, "ui_bz_t2_" + pid, "UPGRADE " + t2_cost, 1 );
		}
		else
		{
			bz_stations_set_row_ui( player, "ui_bz_t2_" + pid, "NEED " + t2_cost, 2 );
		}
	}

	// Apex Perks status dvars
	apex_ids = [[ rules.bz_get_apex_perk_ids ]]();
	for ( i = 0; i < apex_ids.size; i++ )
	{
		aid = apex_ids[i];
		a_cost = [[ rules.bz_get_apex_perk_price ]]( aid );
		if ( bz_state_has_apex( player, aid ) )
		{
			bz_stations_set_row_ui( player, "ui_bz_apex_" + aid, "OWNED", 3 );
		}
		else if ( score >= a_cost )
		{
			bz_stations_set_row_ui( player, "ui_bz_apex_" + aid, "BUY " + a_cost, 1 );
		}
		else
		{
			bz_stations_set_row_ui( player, "ui_bz_apex_" + aid, "NEED " + a_cost, 2 );
		}
	}

	// Class rows are only needed while the Altar is open. Leave room in WaW's
	// reliable-command queue for stock map setup and Gauntlet Stage restores.
	if ( IsDefined( player.bz_active_station_id ) && player.bz_active_station_id == "class" )
	{
		bz_stations_sync_class_rows( player, rules, score, active_class );
	}

	bz_stations_sync_pap_ui( player, weapon_name, score );

	arsenal_open = IsDefined( player.bz_active_station_id ) && player.bz_active_station_id == "arsenal";
	if ( arsenal_open )
	{
		bz_stations_sync_requisitions( player, score );
	}
	if ( companions_ui && arsenal_open && IsDefined( level.bz_companions_sync_arsenal_ui_fn ) )
	{
		[[ level.bz_companions_sync_arsenal_ui_fn ]]( player );
	}
	// Connect, spawn and Gauntlet restore can share a single reliable-command burst.
	// The Squad Station opener can populate its rows when the client needs them.
	if ( arsenal_open || !IsDefined( defer_arsenal ) || !defer_arsenal )
	{
		bz_stations_sync_arsenal_ui( player, score, weapon_name, rules, state );
	}

	if ( IsDefined( feedback ) )
	{
		player.bz_station_shortfall = undefined;
		bz_stations_set_client_dvar_cached( player, "ui_bz_feedback", "" + feedback );
	}
}

// One quote for both the client labels and the authoritative, no-wait transaction.
bz_stations_supply_used()
{
	return IsDefined( level.gauntlet_supply_round ) && level.gauntlet_supply_round == level.round_number;
}

bz_stations_requisition_quote( player, id, score )
{
	q = bz_make_purchase_result( "unavailable", id, 0, score );
	q.label = "UNAVAILABLE";
	q.row_state = 0;
	if ( GetDvarInt( "gauntlet_enabled" ) != 1 || !IsDefined( level.gauntlet_state ) )
	{
		return q;
	}
	if ( id == "supply_drop" )
	{
		base = 4000;
		q.title = "Supply Drop";
	}
	else if ( id == "adrenaline" )
	{
		base = 7500;
		q.title = "Adrenaline";
	}
	else if ( id == "apex_insurance" )
	{
		base = 5000;
		q.title = "Apex Insurance";
		if ( IsDefined( player.gauntlet_insurance_bought ) && player.gauntlet_insurance_bought )
		{
			base = 12000;
			q.title = "Insurance renewal";
		}
	}
	else
	{
		q.status = "invalid_item";
		return q;
	}
	if ( level.gauntlet_state.cycle < 2 )
	{
		q.status = "cycle_locked";
		q.label = "Cycle 2+";
		q.feedback = "Requisitions unlock in Cycle 2.";
		return q;
	}
	if ( id == "supply_drop" && bz_stations_supply_used() )
	{
		q.status = "round_limit";
		q.label = "NEXT ROUND";
		q.feedback = "The squad already called a drop this round.";
		return q;
	}
	if ( ( id == "adrenaline" && IsDefined( player.gauntlet_adrenaline ) && player.gauntlet_adrenaline ) ||
		( id == "apex_insurance" && IsDefined( player.gauntlet_insured ) && player.gauntlet_insured ) )
	{
		q.status = "stage_limit";
		q.label = "NEXT STAGE";
		q.feedback = "Already purchased this Stage.";
		if ( id == "apex_insurance" )
		{
			q.label = "INSURED";
			q.feedback = "Already insured. Renew after a down.";
		}
		return q;
	}

	rules = bz_stations_get_rules_api();
	q.cost = [[ rules.bz_station_price ]]( base );
	if ( score < q.cost )
	{
		q.status = "insufficient_points";
		q.label = "NEED " + q.cost;
		q.row_state = 2;
		q.feedback = "Need " + q.cost + " pts for " + q.title;
		return q;
	}
	q.ok = true;
	q.status = "ok";
	q.label = "" + q.cost + " PTS";
	q.row_state = 1;
	return q;
}

bz_stations_buy_requisition( player, id )
{
	q = bz_stations_requisition_quote( player, id, bz_state_get_score_safe( player ) );
	if ( q.status != "ok" )
	{
		return q;
	}
	if ( id == "supply_drop" )
	{
		dropped = false;
		if ( IsDefined( level.bz_reward_ammo_fn ) )
		{
			dropped = [[ level.bz_reward_ammo_fn ]]( player.origin );
		}
		if ( !dropped )
		{
			q.ok = false;
			q.status = "unavailable";
			q.feedback = "Drop unavailable. No charge.";
			q.cost = 0;
			return q;
		}
		level.gauntlet_supply_round = level.round_number;
	}
	else if ( id == "adrenaline" )
	{
		player.gauntlet_adrenaline = true;
	}
	else
	{
		player.gauntlet_insurance_bought = true;
		player.gauntlet_insured = true;
	}
	player.score -= q.cost;
	q.remaining_score = player.score;
	q.feedback = "Purchased " + q.title + " (-" + q.cost + " pts)";
	return q;
}

bz_stations_sync_requisitions( player, score )
{
	enabled = GetDvarInt( "gauntlet_enabled" ) == 1;
	bz_stations_set_client_dvar_cached( player, "ui_bz_requisitions", Int( enabled ) );
	if ( !enabled )
	{
		return;
	}
	player.gauntlet_supply_used = bz_stations_supply_used();
	ids = [];
	ids[0] = "supply_drop";
	ids[1] = "adrenaline";
	ids[2] = "apex_insurance";
	for ( i = 0; i < ids.size; i++ )
	{
		q = bz_stations_requisition_quote( player, ids[i], score );
		bz_stations_set_row_ui( player, "ui_bz_req_" + ids[i], q.label, q.row_state );
	}
}

// Keep the Melee Slot readout in the Squad header current.
bz_stations_sync_arsenal_ui( player, score, weapon_name, rules, state )
{
	melee_slot = [[ state.bz_state_get_melee_slot ]]( player );
	label = "MELEE: KNIFE";
	if ( melee_slot == "war_club" )
	{
		label = "MELEE: WAR CLUB";
	}
	else if ( melee_slot == "bowie" )
	{
		label = "MELEE: BOWIE";
	}
	else if ( melee_slot == "boomerang" )
	{
		label = "MELEE: BOOMERANG";
	}
	bz_stations_set_client_dvar_cached( player, "ui_bz_melee_slot", label );
}

bz_stations_sync_class_rows( player, rules, score, active_class )
{
	class_ids = [[ rules.bz_get_class_ids ]]();
	for ( i = 0; i < class_ids.size; i++ )
	{
		cid = class_ids[i];
		cost = [[ rules.bz_get_class_price ]]( cid );
		dvar_name = "ui_bz_class_" + cid;
		if ( active_class == cid )
		{
			bz_stations_set_row_ui( player, dvar_name, "ACTIVE", 4 );
		}
		else if ( score < cost )
		{
			bz_stations_set_row_ui( player, dvar_name, "NEED " + cost, 2 );
		}
		else if ( active_class != "" )
		{
			bz_stations_set_row_ui( player, dvar_name, "SWAP " + cost, 1 );
		}
		else
		{
			bz_stations_set_row_ui( player, dvar_name, "SELECT " + cost, 1 );
		}
	}
}

bz_stations_sync_pap_ui( player, weapon_name, score )
{
	player.bz_pap_ui_weapon = weapon_name;

	// PaP Cluster Grenade (moved here from the old Arsenal, ADR-0011): not tied to the held weapon.
	cluster = "ui_bz_pap_pap_cluster";
	if ( !bz_pap_enabled() )
	{
		bz_stations_set_row_ui( player, cluster, "DISABLED", 0 );
	}
	else if ( bz_state_has_pap_upgrade( player, "pap_cluster", weapon_name ) )
	{
		bz_stations_set_row_ui( player, cluster, "OWNED", 3 );
	}
	else
	{
		bz_stations_set_pap_action_ui( player, cluster, bz_get_pap_upgrade_price( "pap_cluster" ), score );
	}

	valid_primary = bz_stations_is_held_primary( player, weapon_name );
	is_pap = valid_primary && bz_stations_is_weapon_pap( player, weapon_name );
	is_dpap = valid_primary && bz_state_has_pap_upgrade( player, "double_pap", weapon_name );

	weapon_label = "NONE";
	if ( valid_primary || ( weapon_name != "" && player HasWeapon( weapon_name ) ) )
	{
		weapon_label = bz_stations_get_weapon_display_name( weapon_name, true );
	}
	tier_label = "UNUPGRADED";
	if ( !valid_primary )
	{
		tier_label = "NO PRIMARY";
	}
	else if ( is_dpap )
	{
		tier_label = "PACK-A-PUNCH II";
	}
	else if ( is_pap )
	{
		tier_label = "PACK-A-PUNCH I";
	}
	bz_stations_set_client_dvar_cached( player, "ui_bz_pap_weapon", weapon_label );
	bz_stations_set_client_dvar_cached( player, "ui_bz_pap_tier", tier_label );

	single = "ui_bz_pap_single_pap";
	double_dvar = "ui_bz_pap_double_pap";
	if ( !valid_primary )
	{
		bz_stations_set_row_ui( player, single, "HOLD A PRIMARY", 0 );
		bz_stations_set_row_ui( player, double_dvar, "HOLD A PRIMARY", 0 );
		return;
	}

	if ( is_pap )
	{
		bz_stations_set_row_ui( player, single, "UPGRADED", 3 );
	}
	else
	{
		bz_stations_set_pap_action_ui( player, single, bz_stations_get_single_pap_price(), score );
	}

	if ( is_dpap )
	{
		bz_stations_set_row_ui( player, double_dvar, "MAXED (II)", 5 );
	}
	else if ( !is_pap )
	{
		bz_stations_set_row_ui( player, double_dvar, "PACK-A-PUNCH FIRST", 0 );
	}
	else
	{
		bz_stations_set_pap_action_ui( player, double_dvar, bz_get_pap_upgrade_price( "double_pap" ), score );
	}
}

bz_stations_set_pap_action_ui( player, dvar_name, cost, score )
{
	if ( score >= cost )
	{
		bz_stations_set_row_ui( player, dvar_name, "UPGRADE " + cost, 1 );
	}
	else
	{
		bz_stations_set_row_ui( player, dvar_name, "NEED " + cost, 2 );
	}
}

// Match bz_station_theme.inc: locked 0, available 1, short 2, owned 3, equipped 4, maxed 5.
bz_stations_set_row_ui( player, dvar_name, label, state, state_station )
{
	bz_stations_set_client_dvar_cached( player, dvar_name, label );
	// The Squad Station keeps its labels current but sends presentation state only on open.
	if ( !IsDefined( state_station ) || ( IsDefined( player.bz_active_station_id ) &&
	     player.bz_active_station_id == state_station ) )
	{
		bz_stations_set_client_dvar_cached( player, dvar_name + "_state", state );
	}
}

// ---------------------------------------------------------------------------
// Player Lifecycle & Station Menu Open / Server-Side Purchase Routing
// ---------------------------------------------------------------------------

bz_stations_on_player_connect( player )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}
	bz_state_ensure_init( player );
	player.bz_ui_dvar_cache = [];
	player.bz_station_open = false;
	player.bz_active_station_id = "";
	player.bz_active_station_menu = "";
	// A Gauntlet Stage restores the carried kit right after spawn, and that restore ends with a full
	// sync. Syncing the empty kit first sends every Station row twice while the client is still
	// loading, and with a full kit that overflows its reliable command queue: the player is dropped
	// to the main menu (#294). Hold the sync until the restore (the bridge releases it), at most 20 s.
	if ( GetDvarInt( "gauntlet_enabled" ) == 1 && ( !IsDefined( player.gauntlet_bz_restored ) || !player.gauntlet_bz_restored ) )
	{
		player.bz_ui_sync_hold_until = GetTime() + 20000;
	}
	bz_stations_sync_player_ui( player, "Select an item to purchase.", true );
}

bz_stations_on_player_spawned( player )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}
	bz_state_ensure_init( player );
	bz_stations_sync_player_ui( player, "Select an item to purchase.", true );
	if ( !IsDefined( player.bz_station_prompt_watching ) || !player.bz_station_prompt_watching )
	{
		player.bz_station_prompt_watching = true;
		player thread bz_stations_watch_player_prompt();
		player thread bz_stations_watch_prompt_disconnect();
		player thread bz_stations_watch_max_ammo();
	}
}

bz_stations_watch_max_ammo()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "zmb_max_ammo" );
		if ( !bz_enabled() || !bz_elements_enabled() )
		{
			continue;
		}
		rules = bz_stations_get_rules_api();
		primaries = self GetWeaponsListPrimaries();
		if ( !IsDefined( primaries ) )
		{
			continue;
		}
		for ( i = 0; i < primaries.size; i++ )
		{
			weap = primaries[i];
			if ( [[ rules.bz_get_element_base_reserve ]]( weap ) > 0 )
			{
				bz_stations_refill_element_ammo( self, weap );
			}
		}
	}
}

bz_stations_on_player_downed( player )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return;
	}
	bz_stations_hide_prompt_hud( player );
	bz_stations_close_for_player( player );
	bz_stations_sync_player_ui( player, "" );
}

bz_stations_play_sound( player, alias )
{
	if ( bz_enabled() && IsDefined( player ) && IsDefined( alias ) && alias != "" )
	{
		player PlayLocalSound( alias );
	}
}

// Only the buyer waits for their bottle. Other customers can use the
// cabinet in the meantime. Simultaneous finishes share the usual stroke.
bz_stations_after_drink()
{
	self endon( "disconnect" );
	level endon( "end_game" );
	level endon( "bz_stations_off" );
	self waittill( "bz_drink_over", applied );
	if ( applied && !bz_stations_is_match_locked() )
	{
		bz_stations_cycle( "perks" );
	}
}

bz_stations_close_for_player( player )
{
	if ( !IsDefined( player ) || !IsDefined( player.bz_station_open ) || !player.bz_station_open )
	{
		return false;
	}

	player.bz_station_open = false;
	player.bz_active_station_id = "";
	player.bz_active_station_menu = "";
	player closeMenu();
	player.bz_viewing_cycle = undefined;
	if ( IsDefined( player.bz_station_cycle_pending ) && player.bz_station_cycle_pending != "" )
	{
		player.bz_viewing_cycle = player.bz_station_cycle_pending;
		if ( player.bz_station_cycle_pending == "perks" && IsDefined( player.bz_drink ) )
		{
			bz_stations_signal( level.bz_stations["perks"], true, true );
			player thread bz_stations_after_drink();
		}
		else
		{
			bz_stations_cycle( player.bz_station_cycle_pending );
		}
		player.bz_station_cycle_pending = "";
	}
	bz_stations_play_sound( player, "lid_close" );
	return true;
}

bz_stations_open_for_player( player, station_id, source )
{
	if ( !bz_enabled() || bz_stations_player_unavailable( player ) || IsDefined( player.gauntlet_boon_open ) || bz_stations_is_match_locked() )
	{
		return false;
	}

	sid = bz_normalize_id( station_id );
	if ( !bz_stations_is_station_enabled( sid ) )
	{
		return false;
	}
	// Let a held Use reopen the shop after settlement, never during the paid bottle.
	if ( sid == "perks" && IsDefined( player.bz_drink ) )
	{
		return false;
	}
	// A player at a Station needs its rows now, restore or not (#294).
	player.bz_ui_sync_hold_until = undefined;
	if ( bz_wallbuy_is_id( sid ) )
	{
		// A wall buy has no menu: a held Use buys straight from the wall. Its trigger is not part of
		// the engine's Use arbitration, so a held Use meant for a revive must not buy from it.
		if ( bz_stations_is_player_reviving( player ) )
		{
			return false;
		}
		return bz_wallbuy_try_buy( player, sid, source );
	}

	menu_name = bz_stations_get_menu_for_station( sid );
	if ( menu_name == "" )
	{
		return false;
	}

	help = "Select an item to purchase.";
	if ( sid == "perks" )
	{
		help = "Buy Tier I before Tier II. Perks are lost when you go down.";
	}
	else if ( sid == "class" )
	{
		help = "A new class replaces your current class.";
	}
	else if ( sid == "arsenal" )
	{
		help = "Hire Companions and upgrade their weapons.";
		if ( GetDvarInt( "gauntlet_enabled" ) == 1 )
		{
			help = "Manage Companions or buy Requisitions from Cycle 2.";
		}
	}
	else if ( sid == "pap" )
	{
		help = "The press upgrades the weapon in your hands.";
	}
	player.bz_station_cycle_pending = "";
	player.bz_station_open = true;
	player.bz_active_station_id = sid;
	player.bz_active_station_menu = menu_name;
	bz_stations_sync_player_ui( player, help );
	bz_stations_hide_prompt_hud( player );
	player openMenu( menu_name );
	bz_stations_play_sound( player, "lid_open" );

	score = bz_state_get_score_safe( player );
	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "station", sid );
	fields[2] = bz_log_kv( "menu", menu_name );
	fields[3] = bz_log_kv( "score", score );
	if ( IsDefined( source ) && source == "ui" )
	{
		fields[4] = bz_log_kv( "source", source );
	}
	bz_log_emit( "STATION_OPEN", bz_log_join( fields ) );
	return true;
}

bz_stations_get_single_pap_price()
{
	rules = bz_stations_get_rules_api();
	return [[ rules.bz_station_price ]]( 5000 );
}

bz_stations_try_buy_single_pap( player, weapon_name )
{
	bz_state_ensure_init( player );
	score = bz_state_get_score_safe( player );
	cost = bz_stations_get_single_pap_price();
	norm = bz_normalize_id( weapon_name );

	if ( norm == "" || norm == "none" || !bz_stations_is_held_primary( player, norm ) )
	{
		return bz_make_purchase_result( "missing_prereq", "single_pap", cost, score );
	}
	if ( bz_stations_is_weapon_pap( player, norm ) )
	{
		return bz_make_purchase_result( "already_owned", "single_pap", cost, score );
	}
	if ( score < cost )
	{
		return bz_make_purchase_result( "insufficient_points", "single_pap", cost, score );
	}

	player.score = score - cost;
	if ( !IsDefined( player.bz_pap_weapons ) )
	{
		player.bz_pap_weapons = [];
	}
	player.bz_pap_weapons[norm] = true;
	base_norm = bz_strip_pap_suffix( norm );
	if ( base_norm != "" )
	{
		player.bz_pap_weapons[base_norm] = true;
	}
	return bz_make_purchase_result( "ok", "single_pap", cost, player.score );
}

bz_stations_refill_element_ammo( player, weap_name )
{
	clip_size = WeaponClipSize( weap_name );
	if ( IsDefined( clip_size ) && clip_size > 0 )
	{
		player SetWeaponAmmoClip( weap_name, clip_size );
	}

	target_stock = bz_stations_get_element_target_stock( player, weap_name );
	player SetWeaponAmmoStock( weap_name, target_stock );
	if ( !IsDefined( player.bz_pap_target_stock ) )
	{
		player.bz_pap_target_stock = [];
	}
	player.bz_pap_target_stock[weap_name] = target_stock;
}

bz_stations_normalize_box_element_ammo( player, weap_name )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) || !IsDefined( weap_name ) )
	{
		return;
	}
	if ( bz_stations_is_infinite_item( weap_name ) )
	{
		player SetWeaponAmmoClip( weap_name, 1 );
		player SetWeaponAmmoStock( weap_name, 0 );
		return;
	}
	rules = bz_stations_get_rules_api();
	if ( [[ rules.bz_get_element_base_reserve ]]( weap_name ) > 0 )
	{
		bz_stations_refill_element_ammo( player, weap_name );
	}
}

bz_stations_format_feedback( category, item_id, res )
{
	// The stock HUD rounds 2495 up to 2500 after a Broker repair. The
	// Station shows the exact balance and price. Explain the gap only
	// when the rounded display would make this purchase look affordable.
	if ( res.status == "insufficient_points" && IsDefined( res.remaining_score ) && IsDefined( res.cost ) )
	{
		gap = res.cost - res.remaining_score;
		if ( gap > 0 && Int( ( res.remaining_score + 9 ) / 10 ) * 10 >= res.cost )
		{
			if ( gap == 1 )
			{
				return "1 point short. The HUD rounds up.";
			}
			return gap + " points short. The HUD rounds up.";
		}
	}
	if ( IsDefined( res.feedback ) )
	{
		return res.feedback;
	}
	disp = bz_get_item_display_name( category, item_id );
	if ( !IsDefined( disp ) )
	{
		if ( category == "pap" && item_id == "single_pap" )
		{
			disp = "Pack-a-Punch";
		}
		else
		{
			disp = item_id;
		}
	}

	if ( res.status == "ok" )
	{
		if ( category == "class" && IsDefined( res.swapped ) && res.swapped )
		{
			return "Swapped to " + disp + " (-" + res.cost + " pts)";
		}
		return "Purchased " + disp + " (-" + res.cost + " pts)";
	}
	if ( res.status == "insufficient_points" )
	{
		if ( category == "element_ammo" )
		{
			return "Need " + res.cost + " pts for " + disp + " Ammo";
		}
		return "Need " + res.cost + " pts for " + disp;
	}
	if ( res.status == "already_full" )
	{
		return disp + " ammo already full";
	}
	if ( res.status == "already_owned" )
	{
		if ( category == "class" )
		{
			return disp + " already active";
		}
		if ( category == "perk" )
		{
			return disp + " owned. Check Tier II.";
		}
		return disp + " already owned";
	}
	if ( res.status == "missing_prereq" )
	{
		return bz_stations_prereq_feedback( category, item_id, disp );
	}
	if ( res.status == "unavailable" && ( category == "perk" || category == "perk_t2" ) )
	{
		return "Finish your perk drink first";
	}
	return "Invalid item: " + item_id;
}

bz_stations_prereq_feedback( category, item_id, disp )
{
	id = bz_normalize_id( item_id );
	if ( category == "perk_t2" )
	{
		base = bz_get_item_display_name( "perk", id );
		if ( IsDefined( base ) )
		{
			return "Buy " + base + " first";
		}
	}
	if ( id == "single_pap" )
	{
		return "Hold a gun to Pack-a-Punch it";
	}
	if ( id == "double_pap" )
	{
		return "Hold a Pack-a-Punched gun for " + disp;
	}
	return "Missing prerequisite for " + disp;
}

bz_stations_emit_purchase_event( player, menu, category, item_id, status, cost, score, source )
{
	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "menu", menu );
	fields[2] = bz_log_kv( "category", category );
	fields[3] = bz_log_kv( "item", item_id );
	fields[4] = bz_log_kv( "status", status );
	fields[5] = bz_log_kv( "cost", cost );
	fields[6] = bz_log_kv( "score", score );
	// Real UI menuresponse purchases are tagged source=ui; direct API callers keep the legacy payload.
	if ( IsDefined( source ) && source == "ui" )
	{
		fields[7] = bz_log_kv( "source", source );
	}
	bz_log_emit( "STATION_PURCHASE", bz_log_join( fields ) );
}

// "ui" while bz_watch_player_menu_response is dispatching a real engine menuresponse,
// "api" for every direct script caller (offline contracts, frozen self-test, companions).
bz_stations_menu_source( player )
{
	if ( IsDefined( player ) && IsDefined( player.bz_menu_source ) && player.bz_menu_source == "ui" )
	{
		return "ui";
	}
	return "api";
}

// Loose "still standing at the kiosk" check for an open menu: the player cannot walk while a
// script menu has focus, but a zombie shove or a teleport can move them (#141).
bz_stations_player_near_station_id( player, station_id )
{
	if ( !IsDefined( player ) || !IsDefined( player.origin ) || !IsDefined( station_id ) || station_id == "" )
	{
		return false;
	}
	stations = bz_stations_get_instances();
	for ( i = 0; i < stations.size; i++ )
	{
		st = stations[i];
		if ( !IsDefined( st ) || !IsDefined( st.id ) || st.id != station_id || !IsDefined( st.origin ) )
		{
			continue;
		}
		dz = player.origin[2] - st.origin[2];
		if ( dz < -48.0 || dz > 96.0 )
		{
			continue;
		}
		if ( Distance( ( player.origin[0], player.origin[1], 0 ), ( st.origin[0], st.origin[1], 0 ) ) <= 96.0 )
		{
			return true;
		}
	}
	return false;
}

// Open gate for real UI purchases (#141): the menuresponse must come from the station menu the
// server opened for this player, and the player must still be at that station. Returns "" when
// allowed, otherwise the rejection status.
bz_stations_ui_gate_status( player, norm_menu )
{
	if ( !IsDefined( player.bz_station_open ) || !player.bz_station_open )
	{
		return "station_closed";
	}
	if ( !IsDefined( player.bz_active_station_menu ) || bz_normalize_id( player.bz_active_station_menu ) != norm_menu )
	{
		return "menu_mismatch";
	}
	if ( !IsDefined( player.bz_active_station_id ) || !bz_stations_player_near_station_id( player, player.bz_active_station_id ) )
	{
		return "out_of_range";
	}
	return "";
}

bz_stations_on_menu_response( player, menu, response )
{
	if ( !bz_enabled() || !IsDefined( player ) )
	{
		return false;
	}

	norm_menu = bz_normalize_id( menu );
	if ( !bz_stations_is_station_menu( norm_menu ) )
	{
		// WaW 1.7 may deliver a scriptmenu path (ui/scriptmenus/bz_station_*.menu) or "-1"
		// when opened via openMenu(); match against known station menu names or active menu.
		menus = bz_stations_get_menu_names();
		for ( mi = 0; mi < menus.size; mi++ )
		{
			if ( IsSubStr( norm_menu, menus[mi] ) )
			{
				norm_menu = menus[mi];
				break;
			}
		}
	}
	if ( !bz_stations_is_station_menu( norm_menu ) &&
		( norm_menu == "" || norm_menu == "-1" ) &&
		IsDefined( player.bz_station_open ) && player.bz_station_open &&
		IsDefined( player.bz_active_station_menu ) &&
		bz_stations_is_station_menu( player.bz_active_station_menu ) )
	{
		norm_menu = bz_normalize_id( player.bz_active_station_menu );
	}
	if ( !bz_stations_is_station_menu( norm_menu ) )
	{
		return false;
	}

	resp = bz_normalize_id( response );
	source = bz_stations_menu_source( player );
	if ( resp == "close" || resp == "back" )
	{
		if ( !bz_stations_close_for_player( player ) )
		{
			return true;
		}

		cfields = [];
		cfields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
		cfields[1] = bz_log_kv( "menu", norm_menu );
		bz_log_emit( "STATION_CLOSE", bz_log_join( cfields ) );
		return true;
	}

	if ( source == "ui" )
	{
		gate_status = bz_stations_ui_gate_status( player, norm_menu );
		if ( gate_status != "" )
		{
			// A forged, stale, or out-of-range UI response never reaches a purchase (#141).
			if ( gate_status == "out_of_range" )
			{
				bz_stations_close_for_player( player );
			}
			score_now = bz_state_get_score_safe( player );
			bz_stations_emit_purchase_event( player, norm_menu, "blocked", resp, gate_status, 0, score_now, source );
			bz_stations_play_sound( player, "no_cha_ching" );
			return true;
		}
	}

	if ( bz_stations_player_unavailable( player ) || bz_stations_is_match_locked() )
	{
		bz_stations_close_for_player( player );
		score_now = bz_state_get_score_safe( player );
		bz_stations_emit_purchase_event( player, norm_menu, "blocked", resp, "unavailable", 0, score_now, source );
		if ( !bz_stations_is_match_locked() )
		{
			bz_stations_play_sound( player, "no_cha_ching" );
		}
		return true;
	}

	parts = StrTok( resp, ":" );
	if ( !IsDefined( parts ) || parts.size != 2 )
	{
		bz_stations_play_sound( player, "no_cha_ching" );
		bz_stations_sync_player_ui( player, "Invalid station request." );
		return true;
	}

	action = parts[0];
	item_id = parts[1];
	category = "";
	gate = "";

	if ( action == "buy_perk" )
	{
		category = "perk";
		gate = "perks";
	}
	else if ( action == "buy_t2" )
	{
		category = "perk_t2";
		gate = "perks";
	}
	else if ( action == "buy_apex" )
	{
		category = "apex";
		gate = "perks";
	}
	else if ( action == "buy_class" )
	{
		category = "class";
		gate = "classes";
	}
	else if ( action == "buy_pap" )
	{
		category = "pap";
		gate = "pap";
	}
	else if ( action == "buy_requisition" )
	{
		category = "requisition";
		gate = "core";
	}
	else if ( action == "buy_companion" )
	{
		category = "companion";
		gate = "companions";
	}
	else
	{
		score_now = bz_state_get_score_safe( player );
		bz_stations_emit_purchase_event( player, norm_menu, "unknown", item_id, "invalid_action", 0, score_now, source );
		bz_stations_play_sound( player, "no_cha_ching" );
		bz_stations_sync_player_ui( player, "Unknown station command." );
		return true;
	}

	if ( !bz_stations_menu_sells_category( norm_menu, category ) )
	{
		// Each station sells only its own rows: a forged buy_pap from the Squad Station must not
		// reach Pack-a-Punch (the Arsenal used to sell PaP rows; the Squad Station does not).
		score_now = bz_state_get_score_safe( player );
		bz_stations_emit_purchase_event( player, norm_menu, category, item_id, "menu_mismatch", 0, score_now, source );
		bz_stations_play_sound( player, "no_cha_ching" );
		bz_stations_sync_player_ui( player, "Not sold at this station." );
		return true;
	}

	if ( !maps\_bz_hooks::bz_is_gate_open( gate ) )
	{
		score_now = bz_state_get_score_safe( player );
		bz_stations_emit_purchase_event( player, norm_menu, category, item_id, "gate_disabled", 0, score_now, source );
		bz_stations_play_sound( player, "no_cha_ching" );
		bz_stations_sync_player_ui( player, "Feature disabled in this match." );
		return true;
	}

	// No Perk Station (Gauntlet Roguelite): perks sell only at Perk Machines, so a forged perk
	// row from another Station's menu is refused.
	if ( ( category == "perk" || category == "perk_t2" || category == "apex" ) && !bz_stations_is_station_enabled( "perks" ) )
	{
		score_now = bz_state_get_score_safe( player );
		bz_stations_emit_purchase_event( player, norm_menu, category, item_id, "station_closed", 0, score_now, source );
		bz_stations_play_sound( player, "no_cha_ching" );
		return true;
	}

	state = bz_stations_get_state_api();
	weapon_name = bz_stations_get_player_weapon_safe( player );
	res = undefined;

	if ( ( category == "perk" || category == "perk_t2" || category == "apex" ) && bz_stations_is_drinking_perk( player ) )
	{
		// A stock machine is mid-purchase: it has charged the player but not set the perk or
		// drawn its icon yet, so buying now would charge twice and orphan an icon.
		res = bz_make_purchase_result( "unavailable", item_id, 0, bz_state_get_score_safe( player ) );
	}
	else if ( category == "perk" )
	{
		bz_stations_sync_stock_perks( player );
		res = [[ state.bz_try_buy_perk ]]( player, item_id );
	}
	else if ( category == "perk_t2" )
	{
		bz_stations_sync_stock_perks( player );
		res = [[ state.bz_try_buy_perk_t2 ]]( player, item_id );
	}
	else if ( category == "apex" )
	{
		res = [[ state.bz_try_buy_apex ]]( player, item_id );
	}
	else if ( category == "class" )
	{
		res = [[ state.bz_try_buy_class ]]( player, item_id );
	}
	else if ( category == "pap" )
	{
		// A switch can finish between the press's HUD poll and the click. Refresh the
		// offer before charging for a different gun. The Cluster Grenade is independent.
		if ( source == "ui" && ( item_id == "single_pap" || item_id == "double_pap" ) &&
			weapon_name != player.bz_pap_ui_weapon )
		{
			res = bz_make_purchase_result( "weapon_changed", item_id, 0, bz_state_get_score_safe( player ) );
			res.feedback = "Weapon changed. Check the new offer.";
		}
		else if ( item_id == "single_pap" )
		{
			res = bz_stations_try_buy_single_pap( player, weapon_name );
		}
		else
		{
			has_prereq = true;
			if ( item_id == "double_pap" )
			{
				has_prereq = bz_stations_is_held_primary( player, weapon_name ) && bz_stations_is_weapon_pap( player, weapon_name );
			}
			res = [[ state.bz_try_buy_pap_upgrade ]]( player, item_id, weapon_name, has_prereq );
		}
	}
	else if ( category == "requisition" )
	{
		res = bz_stations_buy_requisition( player, item_id );
		if ( IsDefined( level.gauntlet_economy_log_fn ) )
		{
			[[ level.gauntlet_economy_log_fn ]]( "REQUISITION", "player=" + bz_get_player_label( player ) + ";item=" + item_id +
				";cost=" + res.cost + ";score=" + res.remaining_score + ";status=" + res.status );
		}
	}
	else if ( category == "companion" )
	{
		// The same row can immediately sell another hire or the next, more expensive
		// tier. Ignore a second delivery in the same server frame, keeping the receipt.
		if ( source == "ui" && IsDefined( player.bz_companion_paid_ms ) &&
			IsDefined( player.bz_companion_paid_ms[item_id] ) && player.bz_companion_paid_ms[item_id] == GetTime() )
		{
			bz_stations_emit_purchase_event( player, norm_menu, category, item_id, "duplicate", 0, bz_state_get_score_safe( player ), source );
			return true;
		}
		// Companions module installs this pointer at registration (zero cross-file refs).
		if ( IsDefined( level.bz_companions_try_buy_fn ) )
		{
			res = [[ level.bz_companions_try_buy_fn ]]( player, item_id );
			if ( source == "ui" && res.status == "ok" )
			{
				if ( !IsDefined( player.bz_companion_paid_ms ) )
				{
					player.bz_companion_paid_ms = [];
				}
				player.bz_companion_paid_ms[item_id] = GetTime();
			}
		}
		else
		{
			res = bz_make_purchase_result( "unavailable", item_id, 0, bz_state_get_score_safe( player ) );
		}
	}

	feedback = bz_stations_format_feedback( category, item_id, res );
	bz_stations_emit_purchase_event( player, norm_menu, category, item_id, res.status, res.cost, res.remaining_score, source );

	if ( res.status == "ok" )
	{
		if ( IsDefined( res.cost ) && res.cost > 0 )
		{
			// Menu/category validation above guarantees a bz_station_<id> menu.
			prefix = "bz_station_";
			sid = GetSubStr( norm_menu, prefix.size, norm_menu.size );
			if ( source == "ui" )
			{
				player.bz_station_cycle_pending = sid;
			}
			else
			{
				bz_stations_cycle( sid );
			}
		}
		bz_stations_play_sound( player, "cha_ching" );
		if ( IsDefined( res.cost ) && Int( res.cost ) > 0 && IsDefined( player.old_score ) )
		{
			player maps\_zombiemode_score::set_player_score_hud();
		}
		if ( source == "ui" && bz_stations_start_perk_drink( player, category, item_id, res, weapon_name ) )
		{
			// The perk applies when the bottle is finished; close the menu so the drink is seen.
			if ( bz_stations_close_for_player( player ) )
			{
				cfields = [];
				cfields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
				cfields[1] = bz_log_kv( "menu", norm_menu );
				cfields[2] = bz_log_kv( "reason", "drink" );
				bz_log_emit( "STATION_CLOSE", bz_log_join( cfields ) );
			}
			return true;
		}
		maps\_bz_hooks::bz_on_item_purchased( player, category, item_id, res, weapon_name );
	}
	else
	{
		if ( source == "ui" && IsDefined( player.bz_active_station_id ) && IsDefined( level.bz_stations ) )
		{
			bz_stations_signal( level.bz_stations[player.bz_active_station_id], false );
		}
		bz_stations_play_sound( player, "no_cha_ching" );
	}

	bz_stations_sync_player_ui( player, feedback );
	if ( res.status == "insufficient_points" )
	{
		player.bz_station_shortfall = res.remaining_score;
	}
	return true;
}

// #394: on a map with the stock perk bottles a player's perk, Perk Tier 2 or Apex buy from the menu
// (source=ui) drinks first. The Roguelite module owns the drink and applies the purchase when it ends
// (level pointer, no cross-file reference). Scripted buys (source=api: the selftest and harness
// arrangements) apply at once, as before.
bz_stations_start_perk_drink( player, category, item_id, res, weapon_name )
{
	if ( ( category != "perk" && category != "perk_t2" && category != "apex" ) || !IsDefined( level.bz_perk_drink_fn ) )
	{
		return false;
	}
	return [[ level.bz_perk_drink_fn ]]( player, category, item_id, res, weapon_name );
}

// ---------------------------------------------------------------------------
// Wall Buys (ADR-0011): Melee Slot weapons, the Portal Grenade, and Der Riese's PaP Cluster Grenade
// ---------------------------------------------------------------------------
// Each wall buy is a Station without a menu: the same trigger_radius(64, 72), facing + line of sight
// gated custom prompt and end_game teardown, so a Gauntlet Stage (a fresh map load) rebuilds them all
// at init. The item's world model hangs on the wall the spec faces; a held Use buys it.

bz_wallbuy_is_id( station_id )
{
	return IsDefined( station_id ) && station_id.size > 3 && GetSubStr( station_id, 0, 3 ) == "wb_";
}

bz_wallbuy_item_category( item )
{
	if ( item == "pap_cluster" )
	{
		return "pap";
	}
	return "special_gear";
}

// Feature Gates: the Bowie wall sells with either Pack-a-Punch or Special Weapons on (as the old
// Arsenal row did), the PaP Cluster Grenade with Pack-a-Punch, the rest with Special Weapons.
bz_wallbuy_is_item_enabled( item )
{
	if ( !bz_enabled() )
	{
		return false;
	}
	if ( item == "pap_cluster" )
	{
		return bz_pap_enabled();
	}
	if ( item == "equip_bowie" )
	{
		return bz_pap_enabled() || bz_elements_enabled();
	}
	if ( item == "war_club" || item == "blade_boomerang" || item == "portal_grenade" )
	{
		return bz_elements_enabled();
	}
	return false;
}

bz_wallbuy_get_model( item )
{
	if ( item == "equip_bowie" )
	{
		return "world_bz_bowie_knife";
	}
	if ( item == "war_club" )
	{
		return "world_bz_war_club";
	}
	if ( item == "blade_boomerang" )
	{
		return "world_bz_blade_boomerang";
	}
	if ( item == "portal_grenade" )
	{
		return "world_bz_portal_grenade";
	}
	if ( item == "pap_cluster" )
	{
		return "world_bz_pap_cluster";
	}
	return "";
}

bz_wallbuy_pre_init()
{
	items = [];
	items[0] = "equip_bowie";
	items[1] = "war_club";
	items[2] = "blade_boomerang";
	items[3] = "portal_grenade";
	items[4] = "pap_cluster";
	for ( i = 0; i < items.size; i++ )
	{
		if ( bz_wallbuy_is_item_enabled( items[i] ) )
		{
			PrecacheModel( bz_wallbuy_get_model( items[i] ) );
		}
	}
}

// origin: the floor spot a player stands on to buy; yaw: the direction from that spot to the wall.
bz_make_wallbuy_spec( item, origin, yaw )
{
	spec = SpawnStruct();
	spec.id = "wb_" + item;
	spec.item = item;
	spec.origin = origin;
	spec.yaw = yaw;
	return spec;
}

// Curated wall-buy spots, one of each item per Stock Map, in separate areas along each map's door
// progression, away from the Stations, stock wall buys, doors, debris and perk machines. Der Riese
// keeps its stock Bowie wall buy (no duplicate) and adds the PaP Cluster Grenade beside its native
// Pack-a-Punch machine. Every spot was checked in-engine (WALLBUY_SPAWN wall=1, screenshots).
bz_wallbuy_get_map_specs( map_name )
{
	norm = bz_normalize_id( map_name );
	specs = [];
	if ( norm == "nazi_zombie_prototype" )
	{
		// Start room west wall (between the Kar98k and the M1 Carbine), the Help room's south-west nook
		// past the 1000-point door, the upstairs box landing past the debris, and the Help room's north
		// wall west of the timber bracing (the Squad Station sits at its east end).
		specs[0] = bz_make_wallbuy_spec( "equip_bowie", ( -171, -20, 8 ), 180 );
		specs[1] = bz_make_wallbuy_spec( "war_club", ( 300, 452, 9 ), 0 );
		specs[2] = bz_make_wallbuy_spec( "blade_boomerang", ( -189, 828, 152 ), 180 );
		specs[3] = bz_make_wallbuy_spec( "portal_grenade", ( 520, 974, 9 ), 90 );
		return specs;
	}
	if ( norm == "nazi_zombie_asylum" )
	{
		// The south spawn room's east wall (above the radiator), the north ground-floor box hallway, the
		// north upstairs wing past the sawed-off, and the south upstairs washroom corridor.
		specs[0] = bz_make_wallbuy_spec( "equip_bowie", ( 813, -451, 72 ), 0 );
		specs[1] = bz_make_wallbuy_spec( "war_club", ( 798, 935, 76 ), 270 );
		specs[2] = bz_make_wallbuy_spec( "blade_boomerang", ( -646, 1203, 234 ), 0 );
		specs[3] = bz_make_wallbuy_spec( "portal_grenade", ( -439, -965, 234 ), 90 );
		return specs;
	}
	if ( norm == "nazi_zombie_sumpf" )
	{
		// The centre hut's ground floor, then one hut each: north-west (Juggernog), north-east
		// (Quick Revive) and south-east (Speed Cola). The south-west hut holds the Pack-a-Punch Station.
		specs[0] = bz_make_wallbuy_spec( "equip_bowie", ( 9981, 1080, -652 ), 0 );
		specs[1] = bz_make_wallbuy_spec( "war_club", ( 8887, 3228, -699 ), 135 );
		specs[2] = bz_make_wallbuy_spec( "blade_boomerang", ( 11048, 3302, -661 ), 45 );
		specs[3] = bz_make_wallbuy_spec( "portal_grenade", ( 12270, -1575, -638 ), 202.5 );
		return specs;
	}
	if ( norm == "nazi_zombie_factory" )
	{
		// The stock Bowie wall buy stays (no duplicate). The animal-testing lab east of the Shotgun, the
		// warehouse upper floor, the alley by the power room, and the mainframe's west base wall in the
		// spawn courtyard (below the Pack-a-Punch room) for the PaP Cluster Grenade.
		specs[0] = bz_make_wallbuy_spec( "war_club", ( 1211, -424, 72 ), 0 );
		specs[1] = bz_make_wallbuy_spec( "blade_boomerang", ( -1239, -59, 207 ), 90 );
		specs[2] = bz_make_wallbuy_spec( "portal_grenade", ( 597, -2032, 96 ), 0 );
		specs[3] = bz_make_wallbuy_spec( "pap_cluster", ( -209, 504, 6 ), 0 );
		return specs;
	}
	// Custom or unknown maps get no wall buys: there is no curated wall to hang them on.
	return specs;
}

bz_wallbuy_spawn_all( map_name )
{
	specs = bz_wallbuy_get_map_specs( map_name );
	for ( i = 0; i < specs.size; i++ )
	{
		if ( bz_wallbuy_is_item_enabled( specs[i].item ) )
		{
			bz_wallbuy_spawn_one( map_name, specs[i] );
		}
	}
}

// The model lies flat against the wall like a stock chalk weapon: its length runs along the wall and
// its side faces the room.
bz_wallbuy_model_angles( item, yaw )
{
	if ( item == "portal_grenade" || item == "pap_cluster" )
	{
		return ( 0, yaw + 180, 0 );
	}
	return ( 0, yaw + 90, 0 );
}

bz_wallbuy_spawn_one( map_name, spec )
{
	pos = bz_stations_snap_to_floor( spec.origin );
	dir = AnglesToForward( ( 0, spec.yaw, 0 ) );
	// Hang the model at chest height on the wall the spot faces (a stock wall buy's height).
	eye = ( pos[0], pos[1], pos[2] + 50 );
	far = ( eye[0] + dir[0] * 96, eye[1] + dir[1] * 96, eye[2] );
	wall_found = false;
	wall_pos = ( eye[0] + dir[0] * 28, eye[1] + dir[1] * 28, eye[2] );
	trace = BulletTrace( eye, far, false, undefined );
	if ( IsDefined( trace ) && IsDefined( trace["fraction"] ) && trace["fraction"] < 1.0 && IsDefined( trace["position"] ) )
	{
		hit = trace["position"];
		wall_pos = ( hit[0] - dir[0] * 1.5, hit[1] - dir[1] * 1.5, hit[2] );
		wall_found = true;
	}
	gap = Int( Distance( ( pos[0], pos[1], 0 ), ( wall_pos[0], wall_pos[1], 0 ) ) );

	trig = Spawn( "trigger_radius", pos, 0, 64, 72 );
	trig SetCursorHint( "HINT_NOICON" );
	trig.bz_station_id = spec.id;

	model_name = bz_wallbuy_get_model( spec.item );
	vis = Spawn( "script_model", wall_pos );
	vis.angles = bz_wallbuy_model_angles( spec.item, spec.yaw );
	vis SetModel( model_name );
	vis SetContents( 0 );
	vis NotSolid();
	vis.bz_station_id = spec.id;

	station = SpawnStruct();
	station.id = spec.id;
	station.menu_name = "";
	station.wall_item = spec.item;
	station.wall_category = bz_wallbuy_item_category( spec.item );
	station.display_name = bz_wallbuy_display_name( spec.item );
	station.hint_string = "";
	station.origin = pos;
	station.face_origin = wall_pos;
	station.angles = ( 0, spec.yaw, 0 );
	station.paired_with_native_pap = false;
	station.anchor = trig;
	station.trigger = trig;
	station.model = vis;
	station.model_name = model_name;

	if ( !IsDefined( level.bz_stations[spec.id] ) )
	{
		level.bz_stations[spec.id] = station;
	}
	level.bz_station_list[level.bz_station_list.size] = station;
	level.bz_station_entities[level.bz_station_entities.size] = trig;
	level.bz_station_entities[level.bz_station_entities.size] = vis;

	fields = [];
	fields[0] = bz_log_kv( "map", map_name );
	fields[1] = bz_log_kv( "item", spec.item );
	fields[2] = bz_log_kv( "x", Int( pos[0] ) );
	fields[3] = bz_log_kv( "y", Int( pos[1] ) );
	fields[4] = bz_log_kv( "z", Int( pos[2] ) );
	fields[5] = bz_log_kv( "yaw", Int( spec.yaw ) );
	fields[6] = bz_log_kv( "wall", maps\_bz_hooks::bz_bool_int( wall_found ) );
	fields[7] = bz_log_kv( "gap", gap );
	fields[8] = bz_log_kv( "model", model_name );
	bz_log_emit( "WALLBUY_SPAWN", bz_log_join( fields ) );

	station thread bz_station_trigger_think();
	return station;
}

bz_wallbuy_display_name( item )
{
	disp = bz_get_item_display_name( bz_wallbuy_item_category( item ), item );
	if ( !IsDefined( disp ) )
	{
		return item;
	}
	return disp;
}

// Der Riese sells the PaP Cluster Grenade only once its Pack-a-Punch machine is linked, like the
// machine itself. The other maps have no such wall buy.
bz_wallbuy_native_pap_ready()
{
	if ( IsDefined( level.bz_native_pap_unlocked ) && level.bz_native_pap_unlocked )
	{
		return true;
	}
	return IsDefined( level.flag ) && IsDefined( level.flag["Pack_A_Punch_on"] ) && level.flag["Pack_A_Punch_on"];
}

bz_wallbuy_owns_item( player, item )
{
	state = bz_stations_get_state_api();
	if ( item == "pap_cluster" )
	{
		return bz_state_has_pap_upgrade( player, "pap_cluster", "" );
	}
	if ( item == "portal_grenade" )
	{
		return [[ state.bz_state_owns_portal_grenade ]]( player );
	}
	slot = [[ state.bz_state_get_melee_slot ]]( player );
	if ( item == "equip_bowie" )
	{
		return slot == "bowie" || bz_stations_player_has_bowie_perk( player );
	}
	if ( item == "war_club" )
	{
		return slot == "war_club";
	}
	if ( item == "blade_boomerang" )
	{
		return slot == "boomerang";
	}
	return false;
}

bz_stations_player_has_bowie_perk( player )
{
	return player HasPerk( "specialty_altmelee" ) || ( IsDefined( player.has_altmelee ) && player.has_altmelee );
}

bz_wallbuy_melee_slot_name( slot )
{
	if ( slot == "bowie" )
	{
		return "Bowie Knife";
	}
	if ( slot == "war_club" )
	{
		return "War Club";
	}
	if ( slot == "boomerang" )
	{
		return "Blade Boomerang";
	}
	return "";
}

// Stock wall-buy wording: "Hold [Use] to buy <item> [Cost: <price>]", with the melee weapon it replaces.
bz_wallbuy_prompt_text( player, st )
{
	item = st.wall_item;
	if ( item == "pap_cluster" && !bz_wallbuy_native_pap_ready() )
	{
		return "Link Pack-a-Punch to buy the " + st.display_name;
	}
	if ( bz_wallbuy_owns_item( player, item ) )
	{
		return st.display_name + " owned";
	}
	cost = bz_wallbuy_price( item );
	label = "Hold [{+activate}] to buy " + st.display_name + " [Cost: " + cost + "]";
	if ( st.wall_category == "special_gear" && item != "portal_grenade" )
	{
		state = bz_stations_get_state_api();
		held = bz_wallbuy_melee_slot_name( [[ state.bz_state_get_melee_slot ]]( player ) );
		if ( held != "" )
		{
			label = label + " - replaces " + held;
		}
	}
	return label;
}

bz_wallbuy_price( item )
{
	if ( item == "pap_cluster" )
	{
		rules = bz_stations_get_rules_api();
		return [[ rules.bz_get_pap_upgrade_price ]]( "pap_cluster", true );
	}
	return bz_get_special_gear_price( item );
}

bz_wallbuy_find( station_id )
{
	stations = bz_stations_get_instances();
	for ( i = 0; i < stations.size; i++ )
	{
		if ( IsDefined( stations[i] ) && stations[i].id == station_id && IsDefined( stations[i].wall_item ) )
		{
			return stations[i];
		}
	}
	return undefined;
}

// A held Use at a wall buy. Returns true when the purchase went through.
bz_wallbuy_try_buy( player, station_id, source )
{
	st = bz_wallbuy_find( station_id );
	if ( !IsDefined( st ) )
	{
		return false;
	}
	return bz_wallbuy_purchase( player, st.wall_item, source );
}

// One wall-buy purchase of item for player (the wall it hangs on only names the item).
bz_wallbuy_purchase( player, item, source )
{
	if ( !IsDefined( player ) || !bz_wallbuy_is_item_enabled( item ) )
	{
		return false;
	}
	category = bz_wallbuy_item_category( item );
	if ( bz_wallbuy_owns_item( player, item ) )
	{
		// Owned: the prompt already says so, and a held Use must not buzz every 450 ms.
		return false;
	}
	state = bz_stations_get_state_api();
	weapon_name = bz_stations_get_player_weapon_safe( player );

	if ( item == "pap_cluster" && !bz_wallbuy_native_pap_ready() )
	{
		res = bz_make_purchase_result( "unavailable", item, bz_wallbuy_price( item ), bz_state_get_score_safe( player ) );
	}
	else if ( category == "pap" )
	{
		res = [[ state.bz_try_buy_pap_upgrade ]]( player, item, weapon_name, true, true );
	}
	else
	{
		res = [[ state.bz_try_buy_special_gear ]]( player, item, false );
		if ( res.ok )
		{
			bz_wallbuy_apply_melee_perk( player, item );
		}
	}

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "wallbuy", "wb_" + item );
	fields[2] = bz_log_kv( "category", category );
	fields[3] = bz_log_kv( "item", item );
	fields[4] = bz_log_kv( "status", res.status );
	fields[5] = bz_log_kv( "cost", res.cost );
	fields[6] = bz_log_kv( "score", res.remaining_score );
	if ( IsDefined( source ) && source == "ui" )
	{
		fields[7] = bz_log_kv( "source", source );
	}
	bz_log_emit( "WALLBUY_PURCHASE", bz_log_join( fields ) );

	if ( !res.ok )
	{
		bz_stations_play_sound( player, "no_purchase" );
		return false;
	}
	bz_stations_play_sound( player, "cha_ching" );
	if ( IsDefined( res.cost ) && Int( res.cost ) > 0 && IsDefined( player.old_score ) )
	{
		player maps\_zombiemode_score::set_player_score_hud();
	}
	maps\_bz_hooks::bz_on_item_purchased( player, category, item, res, weapon_name );
	bz_stations_sync_player_ui( player, bz_stations_format_feedback( category, item, res ) );
	return true;
}

// The Bowie is the engine's alt melee (specialty_altmelee, 1000 damage); the War Club and Boomerang
// take the melee input over themselves, so they drop it. Special Weapons re-syncs the same on purchase.
bz_wallbuy_apply_melee_perk( player, item )
{
	if ( item == "equip_bowie" )
	{
		SetDvar( "perk_altMeleeDamage", 1000 );
		player SetPerk( "specialty_altmelee" );
		player.has_altmelee = true;
		player.bz_boomerang_in_flight = false;
	}
	else if ( item == "war_club" || item == "blade_boomerang" )
	{
		player UnsetPerk( "specialty_altmelee" );
		player.has_altmelee = false;
		if ( item == "war_club" )
		{
			player.bz_boomerang_in_flight = false;
		}
	}
}

// ---------------------------------------------------------------------------
// Local Forwarding Helpers (Reduce WaW 1.7 Compiler Precache Entries)
// ---------------------------------------------------------------------------

bz_enabled()
{
	return maps\_bz_hooks::bz_enabled();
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

bz_stations_get_rules_api()
{
	if ( !IsDefined( level.bz_stations_rules_api ) )
	{
		level.bz_stations_rules_api = maps\_bz_rules::bz_rules_get_stations_api();
	}
	return level.bz_stations_rules_api;
}

bz_stations_get_state_api()
{
	if ( !IsDefined( level.bz_stations_state_api ) )
	{
		level.bz_stations_state_api = maps\_bz_state::bz_state_get_stations_api();
	}
	return level.bz_stations_state_api;
}

bz_normalize_id( raw_id )
{
	api = bz_stations_get_rules_api();
	return [[ api.bz_normalize_id ]]( raw_id );
}

bz_strip_pap_suffix( weapon_name )
{
	api = bz_stations_get_rules_api();
	return [[ api.bz_strip_pap_suffix ]]( weapon_name );
}

bz_get_custom_pap_tier_from_weapon( weapon_name )
{
	api = bz_stations_get_rules_api();
	return [[ api.bz_get_custom_pap_tier_from_weapon ]]( weapon_name );
}

bz_pap_enabled()
{
	return maps\_bz_hooks::bz_pap_enabled();
}

bz_elements_enabled()
{
	return maps\_bz_hooks::bz_elements_enabled();
}

bz_state_ensure_init( player )
{
	api = bz_stations_get_state_api();
	[[ api.bz_state_ensure_init ]]( player );
}

bz_state_get_score_safe( player )
{
	api = bz_stations_get_state_api();
	return [[ api.bz_state_get_score_safe ]]( player );
}

bz_get_item_display_name( category, item_id )
{
	api = bz_stations_get_rules_api();
	return [[ api.bz_get_item_display_name ]]( category, item_id );
}

bz_get_pap_upgrade_price( upgrade_id )
{
	api = bz_stations_get_rules_api();
	return [[ api.bz_get_pap_upgrade_price ]]( upgrade_id );
}

bz_state_has_pap_upgrade( player, upgrade_id, weapon_name )
{
	api = bz_stations_get_state_api();
	return [[ api.bz_state_has_pap_upgrade ]]( player, upgrade_id, weapon_name );
}

bz_state_has_apex( player, perk_id )
{
	api = bz_stations_get_state_api();
	return [[ api.bz_state_has_apex ]]( player, perk_id );
}

bz_get_special_gear_price( item_id )
{
	api = bz_stations_get_rules_api();
	return [[ api.bz_get_special_gear_price ]]( item_id );
}

bz_get_player_label( player )
{
	return maps\_bz_hooks::bz_get_player_label( player );
}

bz_make_purchase_result( status, item_id, cost, remaining_score )
{
	api = bz_stations_get_state_api();
	return [[ api.bz_make_purchase_result ]]( status, item_id, cost, remaining_score );
}

// Local function pointers used by the gated live selftests.
bz_stations_get_selftest_api()
{
	api = SpawnStruct();
	api.bz_stations_format_prompt_text = ::bz_stations_format_prompt_text;
	api.bz_stations_is_weapon_pap = ::bz_stations_is_weapon_pap;
	api.bz_stations_open_for_player = ::bz_stations_open_for_player;
	api.bz_stations_sync_player_ui = ::bz_stations_sync_player_ui;
	api.bz_stations_try_buy_single_pap = ::bz_stations_try_buy_single_pap;
	return api;
}
