// Pure-logic Gauntlet Rules Engine for Zombie Gauntlet (Call of Duty: WaW 1.7).
//
// Encapsulates per-Stage Next Map rolls, continuous randomized Stage Span
// math (5-8 rounds per Stage, avg 6.5), Points Floor rules, Prep Phase durations,
// and stock-accurate vanilla WaW 1.7 zombie health/speed/spawn-delay scaling.
//
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach; no level
// or player runtime state dependencies).

// The installed map pool can grow. Cycles and their Boon awards stay four Stages long.
get_stage_count()
{
	maps = get_stage_maps();
	return maps.size;
}

get_min_stage_span()
{
	return 5;
}

get_max_stage_span()
{
	return 8;
}

get_default_stage_span()
{
	return 6;
}

// Rolls a randomized Stage Span in [5, 8] (average 6.5 rounds).
roll_stage_span()
{
	return RandomIntRange( get_min_stage_span(), get_max_stage_span() + 1 );
}

compute_stage_target_round( start_round, stage_span )
{
	sr = 1;
	if ( IsDefined( start_round ) && Int( start_round ) >= 1 )
	{
		sr = Int( start_round );
	}

	span = get_default_stage_span();
	if ( IsDefined( stage_span ) && Int( stage_span ) >= 1 )
	{
		span = Int( stage_span );
	}

	return ( sr + span ) - 1;
}

get_stage_maps()
{
	maps = [];
	maps[0] = "nazi_zombie_prototype";
	maps[1] = "nazi_zombie_asylum";
	maps[2] = "nazi_zombie_sumpf";
	maps[3] = "nazi_zombie_factory";
	if ( GetDvarInt( "bz_kino_installed" ) == 1 )
	{
		maps[4] = "kinodertoten";
	}
	return maps;
}

is_valid_stage_map( map_name )
{
	return stage_index_for_map( map_name ) >= 1;
}

// A deterministic test route is one Cycle of four distinct installed maps.
parse_cycle_order( raw_csv )
{
	if ( !IsDefined( raw_csv ) )
	{
		return undefined;
	}

	str = "" + raw_csv;
	if ( str == "" )
	{
		return undefined;
	}

	tokens = StrTok( str, "," );
	if ( tokens.size != 4 )
	{
		return undefined;
	}

	order = [];
	for ( i = 0; i < 4; i++ )
	{
		m = tolower( "" + tokens[i] );
		if ( !is_valid_stage_map( m ) )
		{
			return undefined;
		}
		for ( j = 0; j < order.size; j++ )
		{
			if ( order[j] == m )
			{
				return undefined;
			}
		}
		order[order.size] = m;
	}

	return order;
}

format_cycle_order( order )
{
	if ( !IsDefined( order ) || order.size != 4 )
	{
		order = get_stage_maps();
	}

	return order[0] + "," + order[1] + "," + order[2] + "," + order[3];
}

// Every Stage independently rolls one of the other installed maps.
// Keep the installed table stable for saves and the four-Stage Cycle.
exclusion_key( map_name )
{
	if ( map_name == "kinodertoten" )
	{
		return "gauntlet_excl_kino";
	}
	return "gauntlet_excl_" + GetSubStr( map_name, 12 );
}

roll_next_map( current_map )
{
	maps = get_stage_maps();
	current_map = tolower( "" + current_map );
	// Only a coordinated host can restart the party in another package.
	party = GetDvarInt( "bz_kino_installed" ) == 1 &&
		( GetDvarInt( "bz_kino_managed" ) != 1 || GetDvarInt( "bz_kino_coop_coord" ) != 1 ) &&
		( GetDvarInt( "systemlink" ) == 1 || GetDvarInt( "onlinegame" ) == 1 );
	if ( party && current_map == "kinodertoten" )
	{
		return current_map;
	}
	candidates = [];
	for ( i = 0; i < maps.size; i++ )
	{
		if ( maps[i] != current_map && GetDvarInt( exclusion_key( maps[i] ) ) != 1 && ( !party || maps[i] != "kinodertoten" ) )
		{
			candidates[candidates.size] = maps[i];
		}
	}
	if ( candidates.size == 0 )
	{
		return current_map;
	}
	return candidates[RandomIntRange( 0, candidates.size )];
}

get_cycle_for_stage( stage )
{
	if ( !IsDefined( stage ) || Int( stage ) < 1 )
	{
		return 1;
	}
	return Int( ( Int( stage ) - 1 ) / 4 ) + 1;
}

get_map_for_stage( stage )
{
	if ( !IsDefined( stage ) )
	{
		return undefined;
	}

	idx = Int( stage );
	maps = get_stage_maps();
	if ( idx >= 1 && idx <= maps.size )
	{
		return maps[idx - 1];
	}

	return undefined;
}

get_display_name_for_stage( stage )
{
	if ( !IsDefined( stage ) )
	{
		return undefined;
	}

	idx = Int( stage );
	if ( idx == 1 )
	{
		return "Nacht der Untoten";
	}
	if ( idx == 2 )
	{
		return "Verruckt";
	}
	if ( idx == 3 )
	{
		return "Shi No Numa";
	}
	if ( idx == 4 )
	{
		return "Der Riese";
	}
	if ( idx == 5 && get_stage_count() >= 5 )
	{
		return "Kino der Toten";
	}

	return undefined;
}

stage_index_for_map( map_name )
{
	if ( !IsDefined( map_name ) )
	{
		return 0;
	}

	normalized = tolower( "" + map_name );
	if ( normalized == "" )
	{
		return 0;
	}

	maps = get_stage_maps();
	for ( i = 0; i < maps.size; i++ )
	{
		if ( maps[i] == normalized )
		{
			return i + 1;
		}
	}

	return 0;
}

get_display_name_for_map( map_name )
{
	stage = stage_index_for_map( map_name );
	if ( stage < 1 )
	{
		return undefined;
	}
	return get_display_name_for_stage( stage );
}

// Default continuous starting round based on the absolute Stage counter.
get_default_stage_start_round( stage )
{
	if ( !IsDefined( stage ) || Int( stage ) < 1 )
	{
		stage = 1;
	}
	return 1 + ( Int( stage ) - 1 ) * get_default_stage_span();
}

get_cycle_start_round( cycle )
{
	return get_default_stage_start_round( ( cycle - 1 ) * 4 + 1 );
}

get_cycle_target_round( cycle )
{
	return compute_stage_target_round( get_cycle_start_round( cycle ), get_default_stage_span() );
}

is_target_round_reached( current_round, target_round )
{
	if ( !IsDefined( current_round ) || !IsDefined( target_round ) )
	{
		return false;
	}

	return Int( current_round ) >= Int( target_round );
}

// Prep Phase runs on every Stage starting after Round 1 (start_round > 1),
// including Cycle 1 Stages 2-4 and all Cycle 2+ Stages.
get_prep_phase_duration( start_round )
{
	if ( !IsDefined( start_round ) || Int( start_round ) <= 1 )
	{
		return 0;
	}

	return 45;
}

// Stage Points Floor: a player who reaches a Stage below this is topped up to it. It was
// start_round * 500 (9,000 at round 18), which handed out far too many points between Stages;
// now 100 per start round, between 500 and 2,000 (1,000 at round 10, 2,000 from round 20).
get_points_floor( starting_round )
{
	if ( !IsDefined( starting_round ) || Int( starting_round ) <= 1 )
	{
		return 500;
	}

	floor_points = Int( starting_round ) * 100;
	if ( floor_points < 500 )
	{
		floor_points = 500;
	}
	if ( floor_points > 2000 )
	{
		floor_points = 2000;
	}
	return floor_points;
}

apply_points_floor( carried_points, starting_round )
{
	floor_points = get_points_floor( starting_round );
	if ( !IsDefined( carried_points ) )
	{
		return floor_points;
	}

	points = Int( carried_points );
	if ( points < floor_points )
	{
		return floor_points;
	}

	return points;
}

get_stage_info( stage, map_name, start_round, target_round )
{
	if ( !IsDefined( stage ) || Int( stage ) < 1 )
	{
		stage = 1;
	}
	stage = Int( stage );

	resolved_start = get_default_stage_start_round( stage );
	if ( IsDefined( start_round ) && Int( start_round ) >= 1 )
	{
		resolved_start = Int( start_round );
	}

	resolved_target = compute_stage_target_round( resolved_start, get_default_stage_span() );
	if ( IsDefined( target_round ) && Int( target_round ) >= resolved_start )
	{
		resolved_target = Int( target_round );
	}

	info = SpawnStruct();
	info.cycle = get_cycle_for_stage( stage );
	info.stage = stage;
	info.map_name = map_name;
	info.display_name = get_display_name_for_map( map_name );
	info.start_round = resolved_start;
	info.target_round = resolved_target;
	info.prep_duration = get_prep_phase_duration( info.start_round );
	info.points_floor = get_points_floor( info.start_round );
	return info;
}

get_next_stage_state( stage, next_map, completed_round, next_stage_span )
{
	next_stage = Int( stage ) + 1;
	next_start = get_default_stage_start_round( next_stage );
	if ( IsDefined( completed_round ) && Int( completed_round ) >= 1 )
	{
		next_start = Int( completed_round ) + 1;
	}

	span = next_stage_span;
	if ( !IsDefined( span ) || Int( span ) < 1 )
	{
		span = roll_stage_span();
	}

	next_target = compute_stage_target_round( next_start, span );
	return get_stage_info( next_stage, next_map, next_start, next_target );
}

// Matches vanilla WaW 1.7 maps/_zombiemode.gsc::ai_calculate_health()
// iteratively to the exact integer:
// - Round 1: 150
// - Rounds 2..9: health = Int( health + 100 )
// - Rounds 10+: health += Int( health * 0.1 )
calculate_zombie_health( round_num )
{
	if ( !IsDefined( round_num ) || Int( round_num ) < 1 )
	{
		round_num = 1;
	}
	else
	{
		round_num = Int( round_num );
	}

	health = 150;
	for ( r = 2; r <= round_num; r++ )
	{
		if ( r >= 10 )
		{
			health += Int( health * 0.1 );
		}
		else
		{
			health = Int( health + 100 );
		}
	}

	return health;
}

// Matches vanilla WaW 1.7 maps/_zombiemode.gsc round_think() speed scaling:
// round * 8.
calculate_zombie_move_speed( round_num )
{
	if ( !IsDefined( round_num ) || Int( round_num ) < 1 )
	{
		round_num = 1;
	}
	else
	{
		round_num = Int( round_num );
	}

	return round_num * 8;
}

// Matches vanilla WaW 1.7 maps/_zombiemode.gsc spawn-delay decay:
// base_delay * 0.95^(round - 1), floored at 0.08.
// Optional base_delay defaults to 2.0 (stock raw/maps/_zombiemode.gsc).
calculate_zombie_spawn_delay( round_num, base_delay )
{
	if ( !IsDefined( round_num ) || Int( round_num ) < 1 )
	{
		round_num = 1;
	}
	else
	{
		round_num = Int( round_num );
	}

	if ( !IsDefined( base_delay ) )
	{
		base_delay = 2.0;
	}

	delay = base_delay;
	for ( r = 2; r <= round_num; r++ )
	{
		delay = delay * 0.95;
		if ( delay < 0.08 )
		{
			delay = 0.08;
		}
	}

	if ( delay < 0.08 )
	{
		delay = 0.08;
	}

	return delay;
}

// Returns the exact pre-round level.zombie_health seed so that when stock
// _zombiemode.gsc::ai_calculate_health() executes once on round_num,
// level.zombie_health lands on exact calculate_zombie_health( round_num )
// with zero double-scaling across all four stock maps.
calculate_pre_round_zombie_health( round_num )
{
	if ( !IsDefined( round_num ) || Int( round_num ) <= 1 )
	{
		return 150;
	}

	return calculate_zombie_health( Int( round_num ) - 1 );
}

map_has_hellhounds( map_name )
{
	if ( !IsDefined( map_name ) )
	{
		return false;
	}

	normalized = tolower( "" + map_name );
	if ( normalized == "nazi_zombie_sumpf" || normalized == "nazi_zombie_factory" )
	{
		return true;
	}

	return false;
}

// Schedules the next Hellhound round relative to any high-round Stage's start_round
// (start_round > 1) so dog rounds are never permanently skipped when start_round > stock's 5..7.
// Guarantees result >= start_round + 1 and clamps <= target_round when
// target_round > start_round.
compute_next_dog_round( start_round, target_round, offset )
{
	if ( !IsDefined( start_round ) || Int( start_round ) < 1 )
	{
		sr = 1;
	}
	else
	{
		sr = Int( start_round );
	}

	if ( !IsDefined( offset ) || Int( offset ) < 1 )
	{
		off = 1;
	}
	else
	{
		off = Int( offset );
	}

	candidate = sr + off;

	if ( IsDefined( target_round ) && Int( target_round ) > sr )
	{
		tr = Int( target_round );
		if ( candidate > tr )
		{
			candidate = tr;
		}
	}

	return candidate;
}
