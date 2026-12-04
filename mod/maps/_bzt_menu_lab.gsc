// Test-profile visual fixtures. The capture tool opens the real Station popup and
// lets its normal UI sync compute every dvar. It does not test kiosk interaction.
bzt_menu_lab_open( player, preset )
{
	if ( !IsDefined( player.bz_initialized ) || !player.bz_initialized || player.bz_station_open )
	{
		return "station_unavailable";
	}

	if ( preset == "perks_fresh" || preset == "perks_mixed" )
	{
		station = "perks";
		player.bz_perks = [];
		player.bz_perks_t2 = [];
		player.bz_apex_perks = [];
		if ( preset == "perks_mixed" )
		{
			player.bz_perks["staminup"] = true;
			player.bz_perks["juggernog"] = true;
			player.bz_perks_t2["juggernog"] = true;
			player.bz_apex_perks["double_ammo"] = true;
		}
	}
	else if ( preset == "class_none" || preset == "class_selected" )
	{
		station = "class";
		player.bz_class = "";
		if ( preset == "class_selected" )
		{
			player.bz_class = "titan";
		}
	}
	else if ( preset == "arsenal_fresh" || preset == "arsenal_mixed" )
	{
		station = "arsenal";
		if ( maps\_bz_companions::bz_companions_count_for_owner( player ) != 0 )
		{
			return "expected_empty_squad";
		}
		if ( preset == "arsenal_mixed" )
		{
			player GiveWeapon( "bz_blade_boomerang" );
			player.bz_owns_war_club = true;
			player.bz_owns_portal_grenade = true;
			player.bz_portal_charges = 2;
			rifle = maps\_bz_companions::bz_companions_spawn( player, 0, 1 );
			lmg = maps\_bz_companions::bz_companions_spawn( player, 2, 2 );
			if ( !IsDefined( rifle ) || !IsDefined( lmg ) )
			{
				return "companion_spawn_failed";
			}
			maps\_bz_companions::bz_companions_sync_status_all();
		}
	}
	else if ( preset == "pap_no_primary" )
	{
		station = "pap";
		player TakeAllWeapons();
	}
	else if ( preset == "pap_plain_gun" || preset == "pap_tier1_gun" || preset == "pap_double" )
	{
		station = "pap";
		weapon = "bz_acid_sprayer";
		if ( preset == "pap_tier1_gun" )
		{
			weapon = "bz_acid_sprayer_pap1";
		}
		else if ( preset == "pap_double" )
		{
			weapon = "bz_acid_sprayer_pap2";
		}
		player.bz_double_pap_weapons = [];
		if ( preset == "pap_double" )
		{
			maps\_bz_state::bz_state_mark_weapon_double_pap( player, weapon );
		}
		player GiveWeapon( weapon );
		player SwitchToWeapon( weapon );
		for ( tick = 0; tick < 40 && player GetCurrentWeapon() != weapon; tick++ )
		{
			wait 0.05;
		}
		if ( player GetCurrentWeapon() != weapon )
		{
			return "weapon_switch_failed";
		}
	}
	else
	{
		return "unknown_menu_preset";
	}

	// Use the same view for each variant. Der Riese has no physical PaP kiosk,
	// so its PaP popup fixtures keep the preceding courtyard view.
	if ( IsDefined( level.bz_stations[station] ) )
	{
		kiosk = level.bz_stations[station];
		yaw = kiosk.angles[1];
		offset = AnglesToForward( ( 0, yaw, 0 ) ) * 54;
		player SetOrigin( kiosk.origin + offset + ( 0, 0, 4 ) );
		player SetPlayerAngles( ( 0, yaw + 180, 0 ) );
	}
	if ( !maps\_bz_stations::bz_stations_open_for_player( player, station, "capture" ) )
	{
		return "station_open_failed";
	}
	return "";
}

// Read the values the real opener sent. SetClientDvar only logs changed values,
// and dvars queued during spawn can already have their final value at capture time.
bzt_menu_lab_dvars( player )
{
	keys = [];
	keys[0] = "ui_bz_score";
	station = player.bz_active_station_id;
	if ( station == "perks" )
	{
		keys[1] = "ui_bz_perk_juggernog";
		keys[2] = "ui_bz_t2_juggernog";
		keys[3] = "ui_bz_apex_double_ammo";
		keys[4] = "ui_bz_perk_staminup";
		keys[5] = "ui_bz_perk_speed_cola";
	}
	else if ( station == "class" )
	{
		keys[1] = "ui_bz_class_titan";
		keys[2] = "ui_bz_class_assassin";
	}
	else if ( station == "arsenal" )
	{
		keys[1] = "ui_bz_gear_war_club";
		keys[2] = "ui_bz_portal";
		keys[3] = "ui_bz_elem_blade_boomerang";
	}
	else if ( station == "pap" )
	{
		keys[1] = "ui_bz_pap_weapon";
		keys[2] = "ui_bz_pap_single_pap";
		keys[3] = "ui_bz_pap_double_pap";
		keys[4] = "ui_bz_pap_tier";
	}
	detail = "";
	for ( i = 0; i < keys.size; i++ )
	{
		key = keys[i];
		if ( IsDefined( player.bz_ui_dvar_cache[key] ) )
		{
			detail = detail + key + "=" + player.bz_ui_dvar_cache[key] + ";";
		}
	}
	if ( station == "arsenal" && IsDefined( player.bz_companion_dvars ) )
	{
		for ( row = 1; row <= 2; row++ )
		{
			key = "ui_bz_companion_up" + row;
			if ( IsDefined( player.bz_companion_dvars[key] ) )
			{
				detail = detail + key + "=" + player.bz_companion_dvars[key] + ";";
			}
		}
	}
	return detail;
}
