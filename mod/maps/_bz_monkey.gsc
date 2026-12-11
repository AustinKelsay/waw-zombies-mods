// Monkey Bombs on Nacht der Untoten, Verruckt and Shi No Numa (#398, Base Zombies ADR-0012).
//
// A port of Der Riese's stock maps\_zombiemode_cymbal_monkey (the throw watcher: the clapping model, the
// song and the explosion vox) and of the point-of-interest code it drives in Der Riese's
// maps\_zombiemode_utility (create_zombie_point_of_interest, the attractor positions, and the lookup the
// spawner's find_flesh() makes). Each port map's staged _zombiemode_spawner gets Der Riese's matching
// find_flesh(), zombie_pathing() and zombie_follow_enemy() edits (build_mod.inject_monkey_poi_spawner_hooks),
// which reach this file only through level.bz_monkey_poi_fn and level.bz_monkey_invalidate_fn.
//
// The weapon, its models, the animtree and the sounds come from mod.ff (box_weapons.MONKEY_*). The glow FX does
// not: Der Riese's 400-FX pool has no slot for it (#398), so the landed monkey does not glow on these maps.
// maps\_bz_box precaches the weapon and registers it as equipment in Enhanced Mode and Zombie Gauntlet.
// Gauntlet carryover hands Monkey Bombs out through level.gauntlet_give_monkeys_fn, as on Der Riese.
// Der Riese never loads this file: it keeps its own stock scripts.
//
// Only the level script names this file, from the function build_mod.py defines at its very end, behind
// the bz_enabled() gate: the zombie_cymbal_monkey animtree is mod-only on these maps and must register
// after every stock animtree (#123; scripts/animtree_order.py audits the order). Classic never calls it.
//
// Cross-file references: none (no #include either: the few stock helpers are local copies). Telemetry goes
// through maps\_bz_box's api pointers when they are set.
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach; endon only in child threads).

#using_animtree( "zombie_cymbal_monkey" );

// Called from the level script's late init, in the precache window. Idempotent.
bz_monkey_init()
{
	if ( IsDefined( level.bz_monkey_ready ) && level.bz_monkey_ready )
	{
		return;
	}
	level.bz_monkey_ready = true;
	PrecacheModel( "weapon_zombie_monkey_bomb" );
	// Stock maps\_zombiemode_cymbal_monkey::init() loads level._effect["monkey_glow"]. These maps do not load
	// that FX and mod.ff cannot carry it (Der Riese's 400-FX pool is full), so the landed monkey has no glow.
	level.gauntlet_give_monkeys_fn = ::bz_monkey_give;
	level.bz_monkey_poi_fn = ::bz_monkey_get_poi;
	level.bz_monkey_invalidate_fn = ::bz_monkey_invalidate_attractor_pos;
}

// Stock player_give_cymbal_monkey().
bz_monkey_give()
{
	self GiveWeapon( "zombie_cymbal_monkey" );
	self thread bz_monkey_watch();
}

// ---------------------------------------------------------------------------
// The throw (stock player_handle_cymbal_monkey and its helpers)
// ---------------------------------------------------------------------------

bz_monkey_watch()
{
	self bz_monkey_end_watch();
	self endon( "disconnect" );
	self endon( "starting_monkey_watch" );

	attract_dist_diff = 45;
	if ( IsDefined( level.monkey_attract_dist_diff ) )
	{
		attract_dist_diff = level.monkey_attract_dist_diff;
	}
	num_attractors = 96;
	if ( IsDefined( level.num_monkey_attractors ) )
	{
		num_attractors = level.num_monkey_attractors;
	}
	max_attract_dist = 1536;
	if ( IsDefined( level.monkey_attract_dist ) )
	{
		max_attract_dist = level.monkey_attract_dist;
	}

	while ( true )
	{
		grenade = self bz_monkey_get_thrown();
		if ( IsDefined( grenade ) )
		{
			if ( IsDefined( self.revivetrigger ) )
			{
				// Stock: a downed player's throw is taken back.
				grenade Delete();
				continue;
			}
			grenade Hide();
			model = Spawn( "script_model", grenade.origin );
			model SetModel( "weapon_zombie_monkey_bomb" );
			model UseAnimTree( #animtree );
			model LinkTo( grenade );
			model.angles = grenade.angles;
			grenade thread bz_monkey_monitor_groans();
			velocity_sq = 10000 * 10000;
			old_pos = grenade.origin;
			grenade bz_monkey_create_poi( max_attract_dist, num_attractors, 10000 );
			grenade.attract_to_origin = true;

			while ( velocity_sq != 0 && IsDefined( grenade ) )
			{
				wait( 0.05 );
				if ( !IsDefined( grenade ) )
				{
					break;
				}
				velocity_sq = DistanceSquared( grenade.origin, old_pos );
				old_pos = grenade.origin;
			}
			if ( !IsDefined( grenade ) )
			{
				model Delete();
				continue;
			}

			model SetAnim( %o_monkey_bomb );
			model thread bz_monkey_cleanup( grenade );
			model Unlink();
			model.origin = grenade.origin;
			model.angles = grenade.angles;
			grenade ResetMissileDetonationTime();
			if ( IsDefined( level._effect ) && IsDefined( level._effect["monkey_glow"] ) )
			{
				PlayFxOnTag( level._effect["monkey_glow"], model, "origin_animate_jnt" );
			}

			valid_poi = bz_monkey_point_in_active_zone( grenade.origin );
			if ( !valid_poi )
			{
				valid_poi = bz_monkey_point_in_playable_area( grenade.origin );
			}
			if ( valid_poi )
			{
				grenade thread bz_monkey_create_attractor_positions( 4, attract_dist_diff );
				grenade thread bz_monkey_wait_for_attractor_positions();
			}
			bz_monkey_emit_landed( self, grenade, valid_poi );
			grenade thread bz_monkey_do_sound( model, self );
		}
		wait( 0.05 );
	}
}

// Ends this player's previous throw watcher (a re-give restarts it, as stock does).
bz_monkey_end_watch()
{
	self notify( "starting_monkey_watch" );
}

bz_monkey_get_thrown()
{
	level endon( "end_game" );
	self endon( "disconnect" );
	self endon( "starting_monkey_watch" );

	while ( true )
	{
		self waittill( "grenade_fire", grenade, weap_name );
		if ( weap_name == "zombie_cymbal_monkey" )
		{
			return grenade;
		}
		wait( 0.05 );
	}
}

bz_monkey_wait_for_attractor_positions()
{
	self endon( "death" );
	self waittill( "attractor_positions_generated" );
	self.attract_to_origin = false;
}

bz_monkey_cleanup( parent )
{
	while ( true )
	{
		if ( !IsDefined( parent ) )
		{
			if ( IsDefined( self ) )
			{
				self Delete();
			}
			return;
		}
		wait( 0.05 );
	}
}

// Stock do_monkey_sound() without Der Riese's furnace Easter egg (level.monk_scream_trig, level.eggs).
bz_monkey_do_sound( model, player )
{
	self endon( "death" );
	self PlaySound( "monkey_song" );
	wait( 6.4 );
	if ( IsDefined( model ) )
	{
		model ClearAnim( %o_monkey_bomb, 0.2 );
	}
	if ( !IsDefined( self ) )
	{
		return;
	}
	bz_monkey_emit_lure( self );
	if ( IsDefined( self.sound_attractors ) )
	{
		for ( i = 0; i < self.sound_attractors.size; i++ )
		{
			if ( IsDefined( self.sound_attractors[i] ) )
			{
				self.sound_attractors[i] bz_monkey_stop_groans();
			}
		}
	}
	self PlaySound( "monkey_explo_vox" );
}

// Stock monitor_zombie_groans(), guarded: the stock copy errors on Der Riese when an attractor dies
// mid-scan (Playtest 6, _zombiemode_cymbal_monkey.gsc:217).
bz_monkey_monitor_groans()
{
	self endon( "death" );
	self endon( "monkey_blown_up" );
	self.sound_attractors = [];
	self.bz_monkey_most_attracted = 0;

	while ( true )
	{
		if ( !IsDefined( self ) )
		{
			return;
		}
		if ( !IsDefined( self.attractor_array ) )
		{
			wait( 0.05 );
			continue;
		}
		if ( self.attractor_array.size > self.bz_monkey_most_attracted )
		{
			self.bz_monkey_most_attracted = self.attractor_array.size;
		}
		for ( i = 0; i < self.attractor_array.size; i++ )
		{
			zombie = self.attractor_array[i];
			if ( !IsDefined( zombie ) || !bz_monkey_array_lacks( self.sound_attractors, zombie ) )
			{
				continue;
			}
			if ( DistanceSquared( self.origin, zombie.origin ) < 500 * 500 )
			{
				self.sound_attractors[self.sound_attractors.size] = zombie;
				zombie thread bz_monkey_play_zombie_groans();
			}
		}
		wait( 0.05 );
	}
}

bz_monkey_stop_groans()
{
	self notify( "monkey_blown_up" );
}

bz_monkey_play_zombie_groans()
{
	self endon( "death" );
	self endon( "monkey_blown_up" );

	while ( true )
	{
		if ( !IsDefined( self ) )
		{
			return;
		}
		self PlaySound( "zombie_groan_monkey" );
		wait( RandomFloatRange( 2, 3 ) );
	}
}

// Stock check_point_in_active_zone(): true on a map without Der Riese's zone manager (no level.zones).
bz_monkey_point_in_active_zone( origin )
{
	player_zones = GetEntArray( "player_zone", "script_noteworthy" );
	if ( !IsDefined( level.zones ) || !IsDefined( player_zones ) )
	{
		return true;
	}
	scr_org = Spawn( "script_origin", origin + ( 0, 0, 40 ) );
	one_valid_zone = false;
	for ( i = 0; i < player_zones.size; i++ )
	{
		if ( scr_org IsTouching( player_zones[i] ) && IsDefined( level.zones[player_zones[i].targetname] ) &&
			IsDefined( level.zones[player_zones[i].targetname].is_enabled ) )
		{
			one_valid_zone = true;
		}
	}
	scr_org Delete();
	return one_valid_zone;
}

// Stock check_point_in_playable_area().
bz_monkey_point_in_playable_area( origin )
{
	playable_area = GetEntArray( "playable_area", "targetname" );
	check_model = Spawn( "script_model", origin + ( 0, 0, 40 ) );
	valid_point = false;
	for ( i = 0; i < playable_area.size; i++ )
	{
		if ( check_model IsTouching( playable_area[i] ) )
		{
			valid_point = true;
		}
	}
	check_model Delete();
	return valid_point;
}

// ---------------------------------------------------------------------------
// Point of interest (Der Riese's _zombiemode_utility)
// ---------------------------------------------------------------------------

bz_monkey_create_poi( attract_dist, num_attractors, added_poi_value )
{
	self.added_poi_value = added_poi_value;
	self.script_noteworthy = "zombie_poi";
	self.poi_active = true;
	self.poi_radius = attract_dist * attract_dist;
	self.num_poi_attracts = num_attractors;
	self.attract_to_origin = true;
}

bz_monkey_create_attractor_positions( num_attract_dists, diff_per_dist )
{
	self endon( "death" );
	forward = ( 0, 1, 0 );
	attractor_width = 45;

	if ( !IsDefined( self.num_poi_attracts ) || self.script_noteworthy != "zombie_poi" )
	{
		return;
	}

	self.attract_to_origin = false;
	self.num_attract_dists = num_attract_dists;
	// The last index in the attractor position array for each of the distances.
	self.last_index = [];
	for ( i = 0; i < num_attract_dists; i++ )
	{
		self.last_index[i] = -1;
	}
	self.attract_dists = [];
	for ( i = 0; i < self.num_attract_dists; i++ )
	{
		self.attract_dists[i] = diff_per_dist * ( i + 1 );
	}
	// Max positions per distance (0 = close ... 3 = very far).
	max_positions = [];
	for ( i = 0; i < self.num_attract_dists; i++ )
	{
		max_positions[i] = Int( 3.14 * 2 * self.attract_dists[i] / attractor_width );
	}
	num_attracts_per_dist = self.num_poi_attracts / self.num_attract_dists;
	self.max_attractor_dist = self.attract_dists[self.attract_dists.size - 1] * 1.1;

	// What each distance can hold once the overflow from closer distances is added.
	diff = 0;
	actual_num_positions = [];
	for ( i = 0; i < self.num_attract_dists; i++ )
	{
		if ( num_attracts_per_dist > ( max_positions[i] + diff ) )
		{
			actual_num_positions[i] = max_positions[i];
			diff += num_attracts_per_dist - max_positions[i];
		}
		else
		{
			actual_num_positions[i] = num_attracts_per_dist + diff;
			diff = 0;
		}
	}

	self.attractor_positions = [];
	failed = 0;
	angle_offset = 0; // keeps the rings from lining up radially
	prev_last_index = -1;
	for ( j = 0; j < 4; j++ )
	{
		if ( ( actual_num_positions[j] + failed ) < max_positions[j] )
		{
			actual_num_positions[j] += failed;
			failed = 0;
		}
		else if ( actual_num_positions[j] < max_positions[j] )
		{
			actual_num_positions[j] = max_positions[j];
			failed = max_positions[j] - actual_num_positions[j];
		}
		failed += self bz_monkey_radius_attract_positions( forward, angle_offset, actual_num_positions[j], self.attract_dists[j] );
		angle_offset += 15;
		self.last_index[j] = Int( actual_num_positions[j] - failed + prev_last_index );
		prev_last_index = self.last_index[j];
	}

	self notify( "attractor_positions_generated" );
}

// Stock generated_radius_attract_positions(). Der Riese throttles the ground traces to 10 a frame
// (_zombiemode_server_throttle); this waits a frame every 10.
bz_monkey_radius_attract_positions( forward, offset, num_positions, attract_radius )
{
	failed = 0;
	degs_per_pos = 360 / num_positions;
	traces = 0;
	for ( i = offset; i < 360 + offset; i += degs_per_pos )
	{
		altforward = forward * attract_radius;
		rotated_forward = ( ( Cos( i ) * altforward[0] - Sin( i ) * altforward[1] ), ( Sin( i ) * altforward[0] + Cos( i ) * altforward[1] ), altforward[2] );
		if ( traces >= 10 )
		{
			wait( 0.05 );
			traces = 0;
		}
		traces++;
		pos = bz_monkey_groundpos( self.origin + rotated_forward + ( 0, 0, 100 ), self );
		if ( Abs( pos[2] - self.origin[2] ) < 60 )
		{
			pos_array = [];
			pos_array[0] = pos;
			pos_array[1] = self;
			self.attractor_positions[self.attractor_positions.size] = pos_array;
		}
		else
		{
			failed++;
		}
	}
	return failed;
}

// Stock maps\_utility::groundpos().
bz_monkey_groundpos( origin, ignore )
{
	return BulletTrace( origin, origin + ( 0, 0, -100000 ), false, ignore )["position"];
}

// level.bz_monkey_poi_fn, from the spawner's find_flesh() (stock get_zombie_point_of_interest()): the
// [ goal, poi ] this zombie (self) should walk to, or undefined when no Monkey Bomb draws it.
bz_monkey_get_poi( origin )
{
	curr_radius = undefined;
	ent_array = GetEntArray( "zombie_poi", "script_noteworthy" );
	// Telemetry (MONKEY_LURE calls / pois): find_flesh() passes, and the monkeys the last one saw.
	if ( !IsDefined( level.bz_monkey_poi_calls ) )
	{
		level.bz_monkey_poi_calls = 0;
	}
	level.bz_monkey_poi_calls++;
	level.bz_monkey_poi_seen = ent_array.size;
	best_poi = undefined;
	position = undefined;
	best_dist = 10000 * 10000;

	for ( i = 0; i < ent_array.size; i++ )
	{
		if ( !IsDefined( ent_array[i].poi_active ) || !ent_array[i].poi_active )
		{
			continue;
		}
		// Telemetry: how many find_flesh() passes looked at this monkey (MONKEY_LURE asked).
		if ( !IsDefined( ent_array[i].bz_monkey_asked ) )
		{
			ent_array[i].bz_monkey_asked = 0;
		}
		ent_array[i].bz_monkey_asked++;
		dist = DistanceSquared( origin, ent_array[i].origin );
		dist -= ent_array[i].added_poi_value;
		if ( IsDefined( ent_array[i].poi_radius ) )
		{
			curr_radius = ent_array[i].poi_radius;
		}
		// As stock, the last qualifying monkey wins (best_dist is never lowered).
		if ( ( !IsDefined( curr_radius ) || dist < curr_radius ) && dist < best_dist && ent_array[i] bz_monkey_can_attract( self ) )
		{
			best_poi = ent_array[i];
		}
	}

	if ( IsDefined( best_poi ) )
	{
		// Still in the air: walk under it.
		if ( IsDefined( best_poi.attract_to_origin ) && best_poi.attract_to_origin )
		{
			position = [];
			position[0] = bz_monkey_groundpos( best_poi.origin + ( 0, 0, 100 ), self );
			position[1] = self;
		}
		else
		{
			position = self bz_monkey_add_poi_attractor( best_poi );
		}
	}
	return position;
}

bz_monkey_remove_poi_attractor( zombie_poi )
{
	if ( !IsDefined( zombie_poi ) || !IsDefined( zombie_poi.attractor_array ) )
	{
		return;
	}
	for ( i = 0; i < zombie_poi.attractor_array.size; i++ )
	{
		if ( zombie_poi.attractor_array[i] == self )
		{
			self bz_monkey_end_poi_watch();
			zombie_poi.attractor_array = bz_monkey_array_remove( zombie_poi.attractor_array, zombie_poi.attractor_array[i] );
			zombie_poi.claimed_attractor_positions = bz_monkey_array_remove( zombie_poi.claimed_attractor_positions, zombie_poi.claimed_attractor_positions[i] );
		}
	}
}

bz_monkey_add_poi_attractor( zombie_poi )
{
	if ( !IsDefined( zombie_poi ) )
	{
		return undefined;
	}
	if ( !IsDefined( zombie_poi.attractor_array ) )
	{
		zombie_poi.attractor_array = [];
	}

	// Not yet drawn to this monkey: claim a free position and start walking to it.
	if ( bz_monkey_array_lacks( zombie_poi.attractor_array, self ) )
	{
		if ( !IsDefined( zombie_poi.claimed_attractor_positions ) )
		{
			zombie_poi.claimed_attractor_positions = [];
		}
		if ( !IsDefined( zombie_poi.attractor_positions ) || zombie_poi.attractor_positions.size <= 0 )
		{
			return undefined;
		}

		start = -1;
		end = -1;
		last_index = -1;
		for ( i = 0; i < 4; i++ )
		{
			if ( zombie_poi.claimed_attractor_positions.size < zombie_poi.last_index[i] )
			{
				start = last_index + 1;
				end = zombie_poi.last_index[i];
				break;
			}
			last_index = zombie_poi.last_index[i];
		}

		best_dist = 10000 * 10000;
		best_pos = undefined;
		if ( start < 0 )
		{
			start = 0;
		}
		if ( end < 0 )
		{
			return undefined;
		}
		for ( i = Int( start ); i <= Int( end ); i++ )
		{
			if ( !IsDefined( zombie_poi.attractor_positions[i] ) )
			{
				continue;
			}
			if ( bz_monkey_array_lacks( zombie_poi.claimed_attractor_positions, zombie_poi.attractor_positions[i] ) )
			{
				dist = DistanceSquared( zombie_poi.attractor_positions[i][0], self.origin );
				if ( dist < best_dist || !IsDefined( best_pos ) )
				{
					best_dist = dist;
					best_pos = zombie_poi.attractor_positions[i];
				}
			}
		}
		if ( !IsDefined( best_pos ) )
		{
			return undefined;
		}

		zombie_poi.attractor_array[zombie_poi.attractor_array.size] = self;
		self thread bz_monkey_update_poi_on_death( zombie_poi );
		zombie_poi.claimed_attractor_positions[zombie_poi.claimed_attractor_positions.size] = best_pos;
		return best_pos;
	}

	for ( i = 0; i < zombie_poi.attractor_array.size; i++ )
	{
		if ( zombie_poi.attractor_array[i] == self )
		{
			if ( IsDefined( zombie_poi.claimed_attractor_positions ) && IsDefined( zombie_poi.claimed_attractor_positions[i] ) )
			{
				return zombie_poi.claimed_attractor_positions[i];
			}
		}
	}
	return undefined;
}

bz_monkey_can_attract( attractor )
{
	if ( !IsDefined( self.attractor_array ) )
	{
		self.attractor_array = [];
	}
	if ( !bz_monkey_array_lacks( self.attractor_array, attractor ) )
	{
		return true;
	}
	if ( IsDefined( self.num_poi_attracts ) && self.attractor_array.size >= self.num_poi_attracts )
	{
		return false;
	}
	return true;
}

bz_monkey_end_poi_watch()
{
	self notify( "kill_poi" );
}

bz_monkey_update_poi_on_death( zombie_poi )
{
	self endon( "kill_poi" );
	self waittill( "death" );
	self bz_monkey_remove_poi_attractor( zombie_poi );
}

// level.bz_monkey_invalidate_fn, from the spawner's zombie_pathing() (stock invalidate_attractor_pos()):
// self (the monkey, or the zombie itself while the monkey is in the air) drops a goal the zombie cannot
// reach, and the zombie gets its next one.
bz_monkey_invalidate_attractor_pos( attractor_pos, zombie )
{
	if ( !IsDefined( self ) || !IsDefined( attractor_pos ) )
	{
		wait( 0.1 );
		return undefined;
	}

	if ( IsDefined( self.attractor_positions ) && !bz_monkey_array_lacks( self.attractor_positions, attractor_pos ) )
	{
		index = 0;
		for ( i = 0; i < self.attractor_positions.size; i++ )
		{
			if ( self.attractor_positions[i] == attractor_pos )
			{
				index = i;
			}
		}
		for ( i = 0; i < self.last_index.size; i++ )
		{
			if ( index <= self.last_index[i] )
			{
				self.last_index[i]--;
			}
		}
		self.attractor_array = bz_monkey_array_remove( self.attractor_array, zombie );
		self.attractor_positions = bz_monkey_array_remove( self.attractor_positions, attractor_pos );
		if ( IsDefined( self.claimed_attractor_positions ) )
		{
			kept = [];
			for ( i = 0; i < self.claimed_attractor_positions.size; i++ )
			{
				if ( self.claimed_attractor_positions[i][0] != attractor_pos[0] )
				{
					kept[kept.size] = self.claimed_attractor_positions[i];
				}
			}
			self.claimed_attractor_positions = kept;
		}
	}
	else
	{
		wait( 0.1 );
	}

	if ( !IsDefined( zombie ) )
	{
		return undefined;
	}
	return zombie bz_monkey_get_poi( zombie.origin );
}

// ---------------------------------------------------------------------------
// Local copies of the stock array helpers (maps\_utility, common_scripts\utility)
// ---------------------------------------------------------------------------

// Stock array_check_for_dupes(): true when item is not in arr.
bz_monkey_array_lacks( arr, item )
{
	for ( i = 0; i < arr.size; i++ )
	{
		if ( arr[i] == item )
		{
			return false;
		}
	}
	return true;
}

bz_monkey_array_remove( arr, item )
{
	out = [];
	if ( !IsDefined( arr ) )
	{
		return out;
	}
	for ( i = 0; i < arr.size; i++ )
	{
		if ( arr[i] != item )
		{
			out[out.size] = arr[i];
		}
	}
	return out;
}

// ---------------------------------------------------------------------------
// Telemetry (BZ_EVENT lines through maps\_bz_box's api pointers; nothing when they are unset)
// ---------------------------------------------------------------------------

bz_monkey_emit_landed( player, grenade, valid_poi )
{
	if ( !IsDefined( level.bz_box_api ) )
	{
		return;
	}
	api = level.bz_box_api;
	fields = [];
	fields[0] = [[ api.kv ]]( "player", [[ api.player_label ]]( player ) );
	fields[1] = [[ api.kv ]]( "map", [[ api.map_name ]]() );
	fields[2] = [[ api.kv ]]( "origin", Int( grenade.origin[0] ) + "," + Int( grenade.origin[1] ) + "," + Int( grenade.origin[2] ) );
	valid = 0;
	if ( valid_poi )
	{
		valid = 1;
	}
	fields[3] = [[ api.kv ]]( "valid_poi", valid );
	[[ api.emit ]]( "MONKEY_LANDED", [[ api.join ]]( fields ) );
}

// When the song ends: how many zombies the monkey drew at once, how many attractor positions it had, how
// many find_flesh() passes looked at it, and how many positions are claimed now.
bz_monkey_emit_lure( grenade )
{
	if ( !IsDefined( level.bz_box_api ) )
	{
		return;
	}
	api = level.bz_box_api;
	attracted = 0;
	if ( IsDefined( grenade.bz_monkey_most_attracted ) )
	{
		attracted = grenade.bz_monkey_most_attracted;
	}
	positions = 0;
	if ( IsDefined( grenade.attractor_positions ) )
	{
		positions = grenade.attractor_positions.size;
	}
	fields = [];
	fields[0] = [[ api.kv ]]( "map", [[ api.map_name ]]() );
	fields[1] = [[ api.kv ]]( "origin", Int( grenade.origin[0] ) + "," + Int( grenade.origin[1] ) + "," + Int( grenade.origin[2] ) );
	fields[2] = [[ api.kv ]]( "attracted", attracted );
	fields[3] = [[ api.kv ]]( "positions", positions );
	asked = 0;
	if ( IsDefined( grenade.bz_monkey_asked ) )
	{
		asked = grenade.bz_monkey_asked;
	}
	fields[4] = [[ api.kv ]]( "asked", asked );
	claimed = 0;
	if ( IsDefined( grenade.claimed_attractor_positions ) )
	{
		claimed = grenade.claimed_attractor_positions.size;
	}
	fields[5] = [[ api.kv ]]( "claimed", claimed );
	calls = 0;
	seen = 0;
	if ( IsDefined( level.bz_monkey_poi_calls ) )
	{
		calls = level.bz_monkey_poi_calls;
		seen = level.bz_monkey_poi_seen;
	}
	fields[6] = [[ api.kv ]]( "calls", calls );
	fields[7] = [[ api.kv ]]( "pois", seen );
	[[ api.emit ]]( "MONKEY_LURE", [[ api.join ]]( fields ) );
}
