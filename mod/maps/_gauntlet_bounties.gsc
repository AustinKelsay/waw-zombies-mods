// One shared objective per Gauntlet Stage. Only the previous id crosses maps.
// Roll just before Prep, after the host roster and the Directive are known.
bounty_pool( start_round, marked, previous )
{
	ids = [];
	ids[0] = "sharpshooter";
	ids[1] = "close_quarters";
	ids[2] = "untouchable";
	if ( start_round >= 12 || ( marked && start_round >= 8 ) )
	{
		ids[3] = "elite_hunter";
	}
	pool = [];
	for ( i = 0; i < ids.size; i++ )
	{
		if ( ids[i] != previous )
		{
			pool[pool.size] = ids[i];
		}
	}
	return pool;
}

bounty_target( id, cycle, count )
{
	extra = count - 1;
	if ( extra < 0 )
	{
		extra = 0;
	}
	if ( id == "sharpshooter" )
	{
		if ( cycle == 1 )
		{
			return 40 + 20 * extra;
		}
		return 60 + 30 * extra;
	}
	if ( id == "close_quarters" )
	{
		if ( cycle == 1 )
		{
			return 15 + 8 * extra;
		}
		return 20 + 10 * extra;
	}
	if ( id == "elite_hunter" )
	{
		if ( cycle == 1 )
		{
			return 3;
		}
		return 6;
	}
	return 1;
}

bounty_reward( cycle )
{
	if ( cycle >= 4 )
	{
		return 4500;
	}
	return 500 + 1000 * cycle;
}

bounty_label( id )
{
	if ( id == "sharpshooter" )
	{
		return "HEADSHOTS";
	}
	if ( id == "close_quarters" )
	{
		return "MELEE KILLS";
	}
	if ( id == "elite_hunter" )
	{
		return "ELITES";
	}
	return "HITLESS ROUND";
}

bounty_kill( id, source, mod, loc )
{
	// The additional Elite points also use death, but have no stock kill context.
	if ( source != "death" || !IsDefined( mod ) || mod == "" )
	{
		return false;
	}
	if ( id == "close_quarters" )
	{
		return mod == "MOD_MELEE";
	}
	return id == "sharpshooter" && IsDefined( loc ) && ( loc == "head" || loc == "helmet" || loc == "neck" );
}

bounty_log( event, payload )
{
	maps\_gauntlet_log::emit( event, payload );
}

bounty_start( stage, cycle, start_round )
{
	if ( stage < 2 || GetDvarInt( "gauntlet_enabled" ) != 1 || IsDefined( level.gauntlet_bounty ) ||
		!IsDefined( level.bz_register_hook_fn ) )
	{
		return;
	}
	level.gauntlet_economy_log_fn = ::bounty_log;
	if ( GetDvarInt( "gauntlet_roguelite" ) != 1 || ( IsDefined( level.gauntlet_test_bounty ) && level.gauntlet_test_bounty == "none" ) )
	{
		return;
	}
	previous = GetDvar( "gauntlet_bounty_last" );
	marked = IsDefined( level.bz_elite_directive ) && level.bz_elite_directive == "marked";
	pool = bounty_pool( start_round, marked, previous );
	b = SpawnStruct();
	b.id = pool[RandomInt( pool.size )];
	if ( IsDefined( level.gauntlet_test_bounty ) )
	{
		for ( i = 0; i < pool.size; i++ )
		{
			if ( level.gauntlet_test_bounty == pool[i] )
			{
				b.id = pool[i];
			}
		}
	}
	players = GetPlayers();
	b.players = players.size;
	b.stage = stage;
	b.target = bounty_target( b.id, cycle, players.size );
	b.reward = bounty_reward( cycle );
	b.progress = 0;
	b.step = Int( ( b.target + 9 ) / 10 );
	b.done = false;
	b.hurt = false;
	level.gauntlet_bounty = b;
	level.gauntlet_bounty_end_fn = ::bounty_round_end;
	level.gauntlet_bounty_close_fn = ::bounty_close;
	level.gauntlet_bounty_elite_fn = ::bounty_elite;
	[[ level.bz_register_hook_fn ]]( "points_modify", ::bounty_points, "core" );
	[[ level.bz_register_hook_fn ]]( "player_damage", ::bounty_hurt, "core" );
	[[ level.bz_register_hook_fn ]]( "round_start", ::bounty_round_start, "core" );
	bounty_update( b );
	bounty_event( b, "roll" );
	level thread bounty_announce( b );
}

bounty_event( b, action )
{
	bounty_log( "BOUNTY", "id=" + b.id + ";stage=" + b.stage + ";players=" + b.players + ";target=" + b.target +
		";reward=" + b.reward + ";event=" + action + ";progress=" + b.progress + ";previous=" + GetDvar( "gauntlet_bounty_last" ) );
}

bounty_close()
{
	b = level.gauntlet_bounty;
	if ( !b.done )
	{
		bounty_event( b, "expired" );
	}
	SetDvar( "gauntlet_bounty_last", b.id );
}

bounty_announce( b )
{
	level endon( "end_game" );
	level endon( "gauntlet_stage_clear" );
	wait( 3 );
	if ( !b.done )
	{
		IPrintLnBold( "BOUNTY: " + b.target + " " + bounty_label( b.id ) + " FOR +" + b.reward + " EACH" );
	}
}

bounty_update( b )
{
	if ( b.done )
	{
		level.gauntlet_bounty_token = "BOUNTY DONE +" + b.reward;
	}
	else if ( b.hurt )
	{
		level.gauntlet_bounty_token = "BOUNTY HIT - RETRY NEXT ROUND";
	}
	else
	{
		level.gauntlet_bounty_token = "BOUNTY " + b.progress + "/" + b.target + " " + bounty_label( b.id );
	}
	bounty_refresh();
}

bounty_refresh()
{
	if ( !IsDefined( level.bz_status_refresh_fn ) )
	{
		return;
	}
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		[[ level.bz_status_refresh_fn ]]( players[i] );
	}
}

bounty_round_start( round_num )
{
	b = level.gauntlet_bounty;
	if ( b.done && level.gauntlet_bounty_token != "" )
	{
		level.gauntlet_bounty_token = "";
		bounty_refresh();
	}
	if ( b.hurt )
	{
		b.hurt = false;
		bounty_update( b );
	}
	b.started = round_num;
}

bounty_hurt( player, ctx )
{
	b = level.gauntlet_bounty;
	if ( b.id != "untouchable" || b.done || b.hurt || ctx.damage <= 0 )
	{
		return;
	}
	// A Volatile's death burst marks the victim during DoDamage and passes no attacker.
	a = ctx.attacker;
	burst = IsDefined( player.bz_variants_burst_dmg );
	zombie = IsDefined( a ) && IsDefined( a.animname ) && a.animname == "zombie";
	if ( burst || zombie || [[ level.bz_is_dog_fn ]]( a ) )
	{
		b.hurt = true;
		bounty_update( b );
	}
}

// Called *before* the point ledger is saved, including the last round of a Stage.
bounty_round_end( round_num )
{
	b = level.gauntlet_bounty;
	if ( b.id == "untouchable" && !b.done && !b.hurt && IsDefined( b.started ) && b.started == round_num )
	{
		players = GetPlayers();
		for ( i = 0; i < players.size; i++ )
		{
			// A spectator camera can still pass IsAlive. Pay the whole squad,
			// but put Max Ammo at a player's feet.
			p = players[i];
			if ( IsAlive( p ) && ( !IsDefined( p.sessionstate ) || p.sessionstate == "playing" ) &&
				( !IsDefined( p.is_zombie ) || !p.is_zombie ) )
			{
				bounty_advance( b, p );
				return;
			}
		}
	}
}

bounty_points( player, ctx )
{
	b = level.gauntlet_bounty;
	if ( !b.done && bounty_kill( b.id, ctx.source, ctx.mod, ctx.hit_loc ) )
	{
		bounty_advance( b, player );
	}
}

bounty_elite( player )
{
	b = level.gauntlet_bounty;
	if ( b.id == "elite_hunter" && !b.done )
	{
		bounty_advance( b, player );
	}
}

bounty_advance( b, player )
{
	if ( b.done || ( IsDefined( level.gauntlet_stage_cleared ) && level.gauntlet_stage_cleared ) ||
		( IsDefined( level.intermission ) && level.intermission ) )
	{
		return;
	}
	b.progress++;
	if ( b.progress < b.target )
	{
		// Reserve the last of ten progress strings for the final kill.
		if ( b.progress == b.target - 1 || ( b.progress % b.step == 0 && b.progress < 9 * b.step ) )
		{
			bounty_update( b );
			bounty_event( b, "progress" );
		}
		return;
	}

	b.done = true;
	players = GetPlayers();
	dropped = [[ level.bz_reward_ammo_fn ]]( player.origin );
	message = "BOUNTY COMPLETE: +" + b.reward + " EACH";
	if ( dropped )
	{
		message = message + " + MAX AMMO";
	}
	for ( i = 0; i < players.size; i++ )
	{
		p = players[i];
		if ( IsDefined( p.gauntlet_join_credit_fn ) )
		{
			balance = [[ p.gauntlet_join_credit_fn ]]( p, b.reward );
		}
		else
		{
			p.score += b.reward;
			balance = p.score;
			if ( IsDefined( p.score_total ) )
			{
				p.score_total += b.reward;
			}
			if ( IsDefined( level.bz_powerup_score_hud_fn ) )
			{
				p [[ level.bz_powerup_score_hud_fn ]]();
			}
		}
		p IPrintLnBold( message );
		p PlayLocalSound( "cha_ching" );
		bounty_log( "BOUNTY_PAID", "slot=" + i + ";amount=" + b.reward + ";score=" + balance );
	}
	bounty_update( b );
	bounty_event( b, "complete" );
	bounty_log( "BOUNTY_COMPLETE", "id=" + b.id + ";players=" + players.size + ";amount=" + b.reward + ";ammo=" + dropped );
}
