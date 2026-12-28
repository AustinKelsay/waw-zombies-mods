// Base Zombies Power-ups added to the stock drop table (Base Zombies ADR-0014, #266).
//
// Bonus Points: every player, downed included, gets clamp( 50 x round, 500, 2500 ) points. The payout
// is a flat score add that no multiplier sees (Double Points, Broker), and it shows
// "BONUS POINTS +<amount>" in the stock Power-up text slot (where Max Ammo prints).
//
// How it joins the stock pool on all four Stock Maps:
//   - A pre_init hook (Enhanced Mode, Zombie Gauntlet and Roguelite; never Classic, where bz_pre_init
//     returns before any hook) lists the extra Power-ups in level.bz_extra_powerups and sets
//     level.bz_powerup_grab_fn.
//   - scripts/build_mod.py patches each map's stock _zombiemode_powerups: init_powerups() calls its
//     own bz_register_extra_powerups(), which registers each entry through the stock
//     add_zombie_powerup() (equal weight, stock per-round cap, stock powerup_on glow, so Lucky's bonus
//     drops can roll it), and powerup_grab() hands a "bonus_points" grab to level.bz_powerup_grab_fn.
//     The patched module also publishes level.bz_powerup_force_drop_fn (a drop outside the cap) and
//     level.bz_powerup_score_hud_fn (stock set_player_score_hud, for the "+N" score popup).
//
// bz_drop_bonus_points( origin ) forces one Bonus Points drop outside the per-round cap (the Pack
// Leader's guaranteed drop, ADR-0013). Callers in other files use level.bz_drop_bonus_points_fn.
//
// Cross-file references: none. maps\_bz_hooks hands bz_powerups_register() its function pointers
// (bz_box_api), so this module adds no entries to WaW 1.7's MAX_PRECACHE_ENTRIES table.
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach; endon only in child threads).

bz_powerups_register( api )
{
	if ( IsDefined( level.bz_powerups_registered ) && level.bz_powerups_registered )
	{
		return;
	}
	level.bz_powerups_registered = true;
	level.bz_powerups_api = api;
	[[ api.register_hook ]]( "pre_init", ::bz_powerups_pre_init, "core" );
	[[ api.register_hook ]]( "init", ::bz_powerups_init, "core" );
}

bz_powerups_init()
{
	level thread bz_powerups_watch_end( "gauntlet_stage_clear" );
	level thread bz_powerups_watch_end( "gauntlet_run_wipe" );
	level thread bz_powerups_watch_end( "end_game" );
}

// Stage Clear snapshots the squad's balances before the banner. A lingering
// drop must not advertise a payout the next map cannot carry.
bz_powerups_watch_end( note )
{
	level waittill( note );
	level.bz_powerups_closed = true;
	bz_bonus_points_clear_text();
}

bz_powerups_pre_init()
{
	level.bz_extra_powerups = [];
	level.bz_extra_powerups[0] = bz_powerups_spec( "bonus_points", "bz_powerup_bonus_points" );
	level.bz_powerup_grab_fn = ::bz_powerups_on_grab;
	level.bz_drop_bonus_points_fn = ::bz_drop_bonus_points;
}

bz_powerups_spec( name, model )
{
	spec = SpawnStruct();
	spec.name = name;
	spec.model = model;
	return spec;
}

// ---------------------------------------------------------------------------
// Rules
// ---------------------------------------------------------------------------

// ADR-0014: 50 points per round, never under 500 or over 2,500.
bz_calc_bonus_points( round_number )
{
	if ( !IsDefined( round_number ) || round_number < 1 )
	{
		round_number = 1;
	}
	amount = 50 * Int( round_number );
	if ( amount < 500 )
	{
		return 500;
	}
	if ( amount > 2500 )
	{
		return 2500;
	}
	return amount;
}

bz_powerups_round()
{
	if ( IsDefined( level.round_number ) )
	{
		return level.round_number;
	}
	return 1;
}

// ---------------------------------------------------------------------------
// Grab (called by the patched stock powerup_grab())
// ---------------------------------------------------------------------------

bz_powerups_on_grab( powerup_name, origin, grabber )
{
	if ( powerup_name == "bonus_points" )
	{
		bz_bonus_points_pay();
	}
}

// Pays every player the same flat amount and returns it. A direct score add, as the stock Nuke and
// Carpenter pay their 400 / 200: no points hook runs, so no multiplier changes it.
bz_bonus_points_pay()
{
	if ( IsDefined( level.bz_powerups_closed ) && level.bz_powerups_closed )
	{
		return 0;
	}
	round_number = bz_powerups_round();
	amount = bz_calc_bonus_points( round_number );
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		p = players[i];
		if ( !IsDefined( p ) )
		{
			continue;
		}
		// Stock spawn setup will replace the temporary score of a joining player.
		if ( IsDefined( p.gauntlet_join_credit_fn ) )
		{
			[[ p.gauntlet_join_credit_fn ]]( p, amount );
			continue;
		}
		p.score += amount;
		if ( IsDefined( p.score_total ) )
		{
			p.score_total += amount;
		}
		// Shi No Numa and Der Riese tally this at game over, even if nobody
		// scores another hit. Count just the drop, excluding starting points.
		if ( IsDefined( p.stats ) && IsDefined( p.stats["score"] ) )
		{
			p.stats["score"] += amount;
		}
		if ( IsDefined( level.bz_powerup_score_hud_fn ) )
		{
			p [[ level.bz_powerup_score_hud_fn ]]();
		}
	}
	level thread bz_bonus_points_show_text( amount );

	api = level.bz_powerups_api;
	fields = [];
	fields[0] = [[ api.kv ]]( "id", "bonus_points" );
	fields[1] = [[ api.kv ]]( "amount", amount );
	fields[2] = [[ api.kv ]]( "round", round_number );
	fields[3] = [[ api.kv ]]( "players", players.size );
	[[ api.emit ]]( "POWERUP", [[ api.join ]]( fields ) );
	return amount;
}

bz_bonus_points_clear_text()
{
	if ( IsDefined( level.bz_bonus_points_hud ) )
	{
		level.bz_bonus_points_hud Destroy();
		level.bz_bonus_points_hud = undefined;
	}
}

// The stock Power-up text slot: stock full_ammo_on_hud() draws its label in the "objective" font at
// scale 2, centred at the top, zombie_timer_offset - 2 x zombie_timer_offset_interval (290) down,
// fades it in, then after 0.5 s fades it out while sliding it to y 270 over 1.5 s.
bz_bonus_points_show_text( amount )
{
	bz_bonus_points_clear_text();
	hud = NewHudElem();
	level.bz_bonus_points_hud = hud;
	hud.font = "objective";
	hud.fontScale = 2;
	hud.alignX = "center";
	// A last Pack Leader drops both rewards together. Stock Max Ammo draws
	// below this moving anchor, so keep Bonus Points on the line above it.
	hud.alignY = "bottom";
	hud.horzAlign = "center";
	hud.vertAlign = "top";
	hud.x = 0;
	hud.y = bz_bonus_points_text_y();
	hud.sort = 0.5;
	hud.alpha = 0;
	hud SetText( "BONUS POINTS +" + amount );
	hud FadeOverTime( 0.5 );
	hud.alpha = 1;

	wait( 0.5 );
	if ( !IsDefined( level.bz_bonus_points_hud ) || level.bz_bonus_points_hud != hud )
	{
		return;
	}
	hud FadeOverTime( 1.5 );
	hud MoveOverTime( 1.5 );
	hud.y = 270;
	hud.alpha = 0;
	wait( 1.5 );
	if ( IsDefined( level.bz_bonus_points_hud ) && level.bz_bonus_points_hud == hud )
	{
		bz_bonus_points_clear_text();
	}
}

bz_bonus_points_text_y()
{
	if ( IsDefined( level.zombie_vars ) && IsDefined( level.zombie_vars["zombie_timer_offset"] ) && IsDefined( level.zombie_vars["zombie_timer_offset_interval"] ) )
	{
		return level.zombie_vars["zombie_timer_offset"] - ( level.zombie_vars["zombie_timer_offset_interval"] * 2 );
	}
	return 290;
}

// ---------------------------------------------------------------------------
// Forced drop (the Pack Leader's guaranteed Bonus Points, ADR-0013)
// ---------------------------------------------------------------------------

// Drops one Bonus Points at origin whatever the round's drop count: it neither checks nor uses the
// per-round cap, and skips the stock playable-area test so a guaranteed drop is never lost. The
// stock powerup threads (timeout, wobble with the powerup_on glow, grab) run on it. Returns the
// powerup entity, or undefined where Bonus Points is not registered (Classic Mode).
bz_drop_bonus_points( origin )
{
	if ( !IsDefined( origin ) || !IsDefined( level.bz_powerup_force_drop_fn ) )
	{
		return undefined;
	}
	drop = [[ level.bz_powerup_force_drop_fn ]]( origin, "bonus_points" );
	if ( !IsDefined( drop ) )
	{
		return undefined;
	}

	api = level.bz_powerups_api;
	fields = [];
	fields[0] = [[ api.kv ]]( "id", "bonus_points" );
	fields[1] = [[ api.kv ]]( "forced", 1 );
	fields[2] = [[ api.kv ]]( "round", bz_powerups_round() );
	fields[3] = [[ api.kv ]]( "round_drops", bz_powerups_round_drops() );
	fields[4] = [[ api.kv ]]( "cap", bz_powerups_round_cap() );
	[[ api.emit ]]( "POWERUP_DROP", [[ api.join ]]( fields ) );
	return drop;
}

bz_powerups_round_drops()
{
	if ( IsDefined( level.powerup_drop_count ) )
	{
		return level.powerup_drop_count;
	}
	return 0;
}

bz_powerups_round_cap()
{
	if ( IsDefined( level.zombie_vars ) && IsDefined( level.zombie_vars["zombie_powerup_drop_max_per_round"] ) )
	{
		return level.zombie_vars["zombie_powerup_drop_max_per_round"];
	}
	return 0;
}
