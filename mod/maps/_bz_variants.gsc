// Zombie Variants for Base Zombies (Base Zombies ADR-0013).
//
// A Zombie Variant is a stock zombie actor that this module respawns with its own health, rules and
// telemetry, keyed by a variant id. It adds no AI type, xanim, FX, sound, weapon or xmodel. The first
// variant is the Pack Leader: one Boss zombie per Hellhound Round at round 10 or later.
//
//   - Spawn: one stock zombie from an active zombie spawner (level.enemy_spawns), once the stock 7 s
//     Hellhound intro ends. The stock spawn function sets it up as an ordinary zombie; this module then
//     gives it the stock "boss_zombie" animname, which Der Riese's stock scripts already treat as a
//     boss (Nuke skips it, Insta-Kill cannot one-shot it, each Wunderwaffe arc deals 1,000). Animation
//     tables are keyed by animname, so every stock "zombie" table is aliased to "boss_zombie".
//   - Round hold: stock get_enemy_count() leaves "boss_zombie" out, and a Hellhound Round ends when
//     the last hound fires "last_dog_down" (get_enemy_count() == 0 and level.zombie_total == 0). The
//     Pack Leader therefore counts as one enemy still to come (level.zombie_total + 1) while it lives.
//     If it outlives the hounds, its death fires the stock "last_dog_down" itself, so the stock Max Ammo
//     drops where it died and the stock round end follows. dog_round_spawning() is not patched.
//   - Movement and hits: the stock run cycle, never sprint; 2x damage on every hit it lands.
//   - Anti-stall: no progress for 20 s moves it to the active spawn point nearest the players (inside the
//     barriers once it is past a window: see bz_variants_spawn_points).
//   - Kill: 500 points to the killer, through the same points multipliers as any kill.
//   - Telemetry: BZ_EVENT|VARIANT|id=pack_leader;event=spawn|hit|death|unstuck|skip|spawn_failed|removed;...
//
// The tag FX, HUD callout and Bonus Points drop (#269), Shi No Numa and Zombie Gauntlet checks (#268) and
// the mod's kit rules (#270) build on the variant table (bz_variants_get) and the bz_variant_id field.
//
// Classic Mode never reaches this module: the hooks are registered through maps\_bz_hooks, which only
// runs them while bz_enabled() is true.
//
// Cross-file references: none. maps\_bz_hooks hands bz_variants_register() a struct of its own function
// pointers (bz_variants_api), so this module adds no entries to WaW 1.7's MAX_PRECACHE_ENTRIES table.
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach; endon only in child threads).

// api: SpawnStruct with register_hook, enabled, map_name, player_label, kv, join, emit and
// points_modify (maps\_bz_hooks function pointers). Idempotent.
bz_variants_register( api )
{
	if ( IsDefined( level.bz_variants_registered ) && level.bz_variants_registered )
	{
		return;
	}
	level.bz_variants_registered = true;
	level.bz_variants_api = api;

	[[ api.register_hook ]]( "init", ::bz_variants_init, "core" );
	[[ api.register_hook ]]( "player_damage", ::bz_variants_on_player_damage, "core" );
}

bz_variants_init()
{
	if ( IsDefined( level.bz_variants_started ) && level.bz_variants_started )
	{
		return;
	}
	level.bz_variants_started = true;
	level.bz_variants_live = [];
	level thread bz_variants_watch_hellhound_rounds();
}

// ---------------------------------------------------------------------------
// Variant table and rules (pure; tests/test_bz_variants.py)
// ---------------------------------------------------------------------------

// The variant's tuning row, or undefined for an unknown id. Starting values from ADR-0013, expected to
// change after playtests.
bz_variants_get( id )
{
	if ( !IsDefined( id ) || id != "pack_leader" )
	{
		return undefined;
	}
	v = SpawnStruct();
	v.id = "pack_leader";
	v.animname = "boss_zombie";
	v.min_round = 10;
	v.health_mult = 8;
	v.extra_player_pct = 50;
	v.min_health = 4000;
	v.hit_mult = 2;
	v.kill_points = 500;
	v.stall_ms = 20000;
	return v;
}

// Stock WaW 1.7 zombie health for a round: 150, +100 a round to round 9, then +10% a round
// (_zombiemode.gsc ai_calculate_health). A Hellhound Round skips that call, so level.zombie_health
// still holds the previous round's value there; the formula uses the round itself.
bz_variants_round_zombie_health( round_num )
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
		// Far past any reachable round; stock itself overflows near round 160.
		if ( hp > 50000000 )
		{
			return 50000000;
		}
	}
	return hp;
}

// mult x round zombie health x (1 + pct% per player past the first), at least min_health.
bz_variants_calc_health( v, round_num, player_count )
{
	n = 1;
	if ( IsDefined( player_count ) && Int( player_count ) > 1 )
	{
		n = Int( player_count );
	}
	// Float math, then one Int(): the product passes 2^31 long before the round health does.
	hp = bz_variants_round_zombie_health( round_num ) * 1.0 * v.health_mult * ( 100 + v.extra_player_pct * ( n - 1 ) ) / 100;
	if ( hp > 2000000000 )
	{
		return 2000000000;
	}
	if ( hp < v.min_health )
	{
		return v.min_health;
	}
	return Int( hp );
}

// Only Der Riese for now. Shi No Numa has Hellhounds too, but its 2008 scripts have no "boss_zombie"
// branch at all (get_enemy_count, Nuke, Insta-Kill and the Wunderwaffe treat it as any zombie), so it
// joins in #268 with its own exemptions. Nacht der Untoten and Verruckt have no Hellhound Rounds.
bz_variants_pack_leader_map( map_name )
{
	return IsDefined( map_name ) && map_name == "nazi_zombie_factory";
}

// One Pack Leader per Hellhound Round at round 10 or later, outside Classic Mode, on its maps.
// Returns "" when one is due, else the reason it is not.
bz_variants_pack_leader_skip_reason( enabled, round_num, map_name )
{
	if ( !IsDefined( enabled ) || !enabled )
	{
		return "classic";
	}
	if ( !bz_variants_pack_leader_map( map_name ) )
	{
		return "map";
	}
	v = bz_variants_get( "pack_leader" );
	if ( !IsDefined( round_num ) || Int( round_num ) < v.min_round )
	{
		return "round";
	}
	return "";
}

// Stock _zombiemode_score round_up_to_ten().
bz_variants_round_up_to_ten( score )
{
	new_score = score - score % 10;
	if ( new_score < score )
	{
		new_score += 10;
	}
	return new_score;
}

// ---------------------------------------------------------------------------
// api forwarding (maps\_bz_hooks function pointers)
// ---------------------------------------------------------------------------

bz_variants_enabled()
{
	if ( !IsDefined( level.bz_variants_api ) )
	{
		return false;
	}
	return [[ level.bz_variants_api.enabled ]]();
}

bz_variants_map_name()
{
	if ( !IsDefined( level.bz_variants_api ) )
	{
		return "";
	}
	return [[ level.bz_variants_api.map_name ]]();
}

bz_variants_kv( key, value )
{
	return [[ level.bz_variants_api.kv ]]( key, value );
}

bz_variants_emit( fields )
{
	[[ level.bz_variants_api.emit ]]( "VARIANT", [[ level.bz_variants_api.join ]]( fields ) );
}

bz_variants_vec( v )
{
	return Int( v[0] ) + "," + Int( v[1] ) + "," + Int( v[2] );
}

// ---------------------------------------------------------------------------
// Hellhound Round integration
// ---------------------------------------------------------------------------

// Stock dog_round_start() notifies "dog_round_starting" after round_think() has raised
// level.round_number, so level.round_number is the Hellhound Round's own number here.
bz_variants_watch_hellhound_rounds()
{
	level endon( "end_game" );

	for ( ;; )
	{
		level waittill( "dog_round_starting" );
		bz_variants_on_hellhound_round( level.round_number );
	}
}

bz_variants_on_hellhound_round( round_num )
{
	reason = bz_variants_pack_leader_skip_reason( bz_variants_enabled(), round_num, bz_variants_map_name() );
	if ( reason == "classic" )
	{
		return false;
	}
	if ( reason != "" )
	{
		fields = [];
		fields[0] = bz_variants_kv( "id", "pack_leader" );
		fields[1] = bz_variants_kv( "event", "skip" );
		fields[2] = bz_variants_kv( "round", Int( round_num ) );
		fields[3] = bz_variants_kv( "reason", reason );
		bz_variants_emit( fields );
		return false;
	}
	level thread bz_variants_pack_leader_round( Int( round_num ) );
	return true;
}

bz_variants_pack_leader_round( round_num )
{
	level endon( "end_game" );
	level endon( "intermission" );

	// Stock dog_round_spawning() sets level.zombie_total to the round's hound count once its 7 s
	// intro ends, and counts it down per spawn. Spawning while it is above 0 keeps the round open.
	for ( i = 0; i < 400; i++ )
	{
		if ( IsDefined( level.zombie_total ) && level.zombie_total > 0 )
		{
			break;
		}
		wait( 0.05 );
	}
	if ( !IsDefined( level.zombie_total ) || level.zombie_total <= 0 )
	{
		bz_variants_emit_fail( "pack_leader", round_num, "no_hounds" );
		return;
	}
	bz_variants_spawn( "pack_leader", round_num );
}

// ---------------------------------------------------------------------------
// Spawning
// ---------------------------------------------------------------------------

// A live spawner from level.enemy_spawns (the zone manager keeps only open zones' spawners there).
bz_variants_pick_spawner( spawners )
{
	if ( !IsDefined( spawners ) )
	{
		return undefined;
	}
	live = [];
	for ( i = 0; i < spawners.size; i++ )
	{
		if ( IsDefined( spawners[i] ) && ( !IsDefined( spawners[i].locked_spawner ) || !spawners[i].locked_spawner ) )
		{
			live[live.size] = spawners[i];
		}
	}
	if ( live.size == 0 )
	{
		return undefined;
	}
	return live[RandomInt( live.size )];
}

bz_variants_spawn( id, round_num )
{
	v = bz_variants_get( id );
	ai = undefined;
	// A spawner can refuse (one already used this frame, the AI cap): try open spawners for about 5 s.
	for ( attempt = 0; attempt < 20; attempt++ )
	{
		spawner = bz_variants_pick_spawner( level.enemy_spawns );
		if ( !IsDefined( spawner ) )
		{
			bz_variants_emit_fail( id, round_num, "no_spawner" );
			return undefined;
		}
		// As stock spawn_zombie(), but forced: a Boss must not be refused because a player can see the spot.
		spawner.script_moveoverride = true;
		ai = spawner StalingradSpawn();
		spawner.count = 666;
		if ( IsDefined( ai ) && IsAlive( ai ) )
		{
			break;
		}
		ai = undefined;
		wait( 0.25 );
	}
	if ( !IsDefined( ai ) )
	{
		bz_variants_emit_fail( id, round_num, "spawn_failed" );
		return undefined;
	}

	// The stock zombie_spawn_init() spawn function runs in its own thread and ends by picking a run
	// cycle (zombie_move_speed). Apply the variant after it, so it cannot overwrite the animname or health.
	for ( i = 0; i < 40; i++ )
	{
		if ( !IsDefined( ai ) || !IsAlive( ai ) || IsDefined( ai.zombie_move_speed ) )
		{
			break;
		}
		wait( 0.05 );
	}
	if ( !IsDefined( ai ) || !IsAlive( ai ) || !IsDefined( ai.zombie_move_speed ) )
	{
		bz_variants_emit_fail( id, round_num, "init_timeout" );
		return undefined;
	}

	rec = bz_variants_apply( ai, v, round_num, GetPlayers().size );
	ai thread bz_variants_watch_death( rec );
	ai thread bz_variants_think( rec );
	level thread bz_variants_watch_removed( rec );
	return ai;
}

// Turns a freshly initialised stock zombie into the variant and holds the Hellhound Round open.
// Returns the variant record the watchers share.
bz_variants_apply( ai, v, round_num, player_count )
{
	bz_variants_alias_anims( v.animname );

	hp = bz_variants_calc_health( v, round_num, player_count );
	ai.bz_variant_id = v.id;
	ai.animname = v.animname;
	ai.maxhealth = hp;
	ai.health = hp;
	ai.zombie_move_speed = "run";
	bz_variants_set_run_anim( ai, RandomIntRange( 1, 6 ) );

	rec = SpawnStruct();
	rec.v = v;
	rec.ai = ai;
	rec.round = Int( round_num );
	rec.health = hp;
	rec.released = false;
	rec.anchor = ai.origin;
	rec.progress_ms = GetTime();

	// Stock round_wait() and dog_death() read level.zombie_total: the Pack Leader is one enemy still to come.
	rec.holds_round = IsDefined( level.zombie_total );
	if ( rec.holds_round )
	{
		level.zombie_total++;
	}

	if ( !IsDefined( level.bz_variants_live ) )
	{
		level.bz_variants_live = [];
	}
	level.bz_variants_live[level.bz_variants_live.size] = rec;

	fields = [];
	fields[0] = bz_variants_kv( "id", v.id );
	fields[1] = bz_variants_kv( "event", "spawn" );
	fields[2] = bz_variants_kv( "health", hp );
	fields[3] = bz_variants_kv( "round", rec.round );
	fields[4] = bz_variants_kv( "players", player_count );
	fields[5] = bz_variants_kv( "origin", bz_variants_vec( ai.origin ) );
	fields[6] = bz_variants_kv( "move", ai.zombie_move_speed );
	bz_variants_emit( fields );
	return rec;
}

// Every stock animation table keyed by animname (Der Riese _zombiemode, _zombiemode_spawner,
// _zombiemode_tesla and the zombie melee animscript) gets the "zombie" set under the variant's name.
bz_variants_alias_anims( name )
{
	if ( !IsDefined( name ) || name == "zombie" )
	{
		return;
	}
	if ( IsDefined( level.scr_anim ) && IsDefined( level.scr_anim["zombie"] ) && !IsDefined( level.scr_anim[name] ) )
	{
		level.scr_anim[name] = level.scr_anim["zombie"];
	}
	if ( IsDefined( level._zombie_deaths ) && IsDefined( level._zombie_deaths["zombie"] ) && !IsDefined( level._zombie_deaths[name] ) )
	{
		level._zombie_deaths[name] = level._zombie_deaths["zombie"];
	}
	if ( IsDefined( level._zombie_rise_anims ) && IsDefined( level._zombie_rise_anims["zombie"] ) && !IsDefined( level._zombie_rise_anims[name] ) )
	{
		level._zombie_rise_anims[name] = level._zombie_rise_anims["zombie"];
	}
	if ( IsDefined( level._zombie_rise_death_anims ) && IsDefined( level._zombie_rise_death_anims["zombie"] ) && !IsDefined( level._zombie_rise_death_anims[name] ) )
	{
		level._zombie_rise_death_anims[name] = level._zombie_rise_death_anims["zombie"];
	}
	if ( IsDefined( level._zombie_tesla_death ) && IsDefined( level._zombie_tesla_death["zombie"] ) && !IsDefined( level._zombie_tesla_death[name] ) )
	{
		level._zombie_tesla_death[name] = level._zombie_tesla_death["zombie"];
	}
	if ( IsDefined( level._zombie_tesla_crawl_death ) && IsDefined( level._zombie_tesla_crawl_death["zombie"] ) && !IsDefined( level._zombie_tesla_crawl_death[name] ) )
	{
		level._zombie_tesla_crawl_death[name] = level._zombie_tesla_crawl_death["zombie"];
	}
	if ( IsDefined( level._zombie_board_taunt ) && IsDefined( level._zombie_board_taunt["zombie"] ) && !IsDefined( level._zombie_board_taunt[name] ) )
	{
		level._zombie_board_taunt[name] = level._zombie_board_taunt["zombie"];
	}
	if ( IsDefined( level._zombie_taunt ) && IsDefined( level._zombie_taunt["zombie"] ) && !IsDefined( level._zombie_taunt[name] ) )
	{
		level._zombie_taunt[name] = level._zombie_taunt["zombie"];
	}
	if ( IsDefined( level._zombie_run_taunt ) && IsDefined( level._zombie_run_taunt["zombie"] ) && !IsDefined( level._zombie_run_taunt[name] ) )
	{
		level._zombie_run_taunt[name] = level._zombie_run_taunt["zombie"];
	}
	if ( IsDefined( level._zombie_melee ) && IsDefined( level._zombie_melee["zombie"] ) && !IsDefined( level._zombie_melee[name] ) )
	{
		level._zombie_melee[name] = level._zombie_melee["zombie"];
	}
	if ( IsDefined( level._zombie_run_melee ) && IsDefined( level._zombie_run_melee["zombie"] ) && !IsDefined( level._zombie_run_melee[name] ) )
	{
		level._zombie_run_melee[name] = level._zombie_run_melee["zombie"];
	}
	if ( IsDefined( level._zombie_walk_melee ) && IsDefined( level._zombie_walk_melee["zombie"] ) && !IsDefined( level._zombie_walk_melee[name] ) )
	{
		level._zombie_walk_melee[name] = level._zombie_walk_melee["zombie"];
	}
	if ( IsDefined( level._zombie_stumpy_melee ) && IsDefined( level._zombie_stumpy_melee["zombie"] ) && !IsDefined( level._zombie_stumpy_melee[name] ) )
	{
		level._zombie_stumpy_melee[name] = level._zombie_stumpy_melee["zombie"];
	}
	if ( IsDefined( level._zombie_melee_crawl ) && IsDefined( level._zombie_melee_crawl["zombie"] ) && !IsDefined( level._zombie_melee_crawl[name] ) )
	{
		level._zombie_melee_crawl[name] = level._zombie_melee_crawl["zombie"];
	}
}

// Stock maps\_utility::set_run_anim( "run" + n ), plus the zombie's run_combatanim.
bz_variants_set_run_anim( ai, n )
{
	if ( !IsDefined( level.scr_anim ) || !IsDefined( level.scr_anim[ai.animname] ) )
	{
		return false;
	}
	run = level.scr_anim[ai.animname]["run" + n];
	if ( !IsDefined( run ) )
	{
		return false;
	}
	ai.alwaysRunForward = true;
	if ( IsDefined( ai.a ) )
	{
		ai.a.combatrunanim = run;
	}
	ai.run_noncombatanim = run;
	ai.walk_combatanim = run;
	ai.walk_noncombatanim = run;
	ai.preCombatRunEnabled = false;
	ai.run_combatanim = run;
	ai.bz_variant_run_n = n;
	return true;
}

// Stock code can switch a zombie to a sprint later (the last zombie of a round sprints). The Pack
// Leader stays on its run cycle; a crawler (has_legs false) keeps its crawl.
bz_variants_keep_run( ai )
{
	if ( IsDefined( ai.has_legs ) && !ai.has_legs )
	{
		return false;
	}
	sprinting = IsDefined( ai.zombie_move_speed ) && ai.zombie_move_speed == "sprint";
	if ( !sprinting && IsDefined( ai.run_combatanim ) && IsDefined( level.scr_anim ) && IsDefined( level.scr_anim[ai.animname] ) )
	{
		for ( i = 1; i <= 3; i++ )
		{
			sprint = level.scr_anim[ai.animname]["sprint" + i];
			if ( IsDefined( sprint ) && ai.run_combatanim == sprint )
			{
				sprinting = true;
			}
		}
	}
	if ( !sprinting )
	{
		return false;
	}
	n = 1;
	if ( IsDefined( ai.bz_variant_run_n ) )
	{
		n = ai.bz_variant_run_n;
	}
	ai.zombie_move_speed = "run";
	return bz_variants_set_run_anim( ai, n );
}

bz_variants_emit_fail( id, round_num, reason )
{
	fields = [];
	fields[0] = bz_variants_kv( "id", id );
	fields[1] = bz_variants_kv( "event", "spawn_failed" );
	fields[2] = bz_variants_kv( "round", Int( round_num ) );
	fields[3] = bz_variants_kv( "reason", reason );
	bz_variants_emit( fields );
}

// ---------------------------------------------------------------------------
// Hits, death and the round hold
// ---------------------------------------------------------------------------

// player_damage hook (maps\_bz_hooks::bz_player_damage_override): every hit a variant lands is scaled
// before Class and Perk saves see it.
bz_variants_on_player_damage( player, ctx )
{
	if ( !IsDefined( ctx ) || !IsDefined( ctx.attacker ) || !IsDefined( ctx.attacker.bz_variant_id ) )
	{
		return;
	}
	v = bz_variants_get( ctx.attacker.bz_variant_id );
	if ( !IsDefined( v ) )
	{
		return;
	}
	base = Int( ctx.damage );
	ctx.damage = Int( ctx.damage * v.hit_mult );

	// Each landed hit, with its reach: dog_round_start() raises ai_meleeRange to 100 for the hounds.
	dist = -1;
	if ( IsDefined( player ) && IsDefined( player.origin ) && IsDefined( ctx.attacker.origin ) )
	{
		dist = Int( Distance( ( player.origin[0], player.origin[1], 0 ), ( ctx.attacker.origin[0], ctx.attacker.origin[1], 0 ) ) );
	}
	fields = [];
	fields[0] = bz_variants_kv( "id", v.id );
	fields[1] = bz_variants_kv( "event", "hit" );
	fields[2] = bz_variants_kv( "base", base );
	fields[3] = bz_variants_kv( "damage", ctx.damage );
	fields[4] = bz_variants_kv( "dist", dist );
	bz_variants_emit( fields );
}

bz_variants_watch_death( rec )
{
	self waittill( "death", attacker );
	if ( !IsDefined( attacker ) && IsDefined( self ) && IsDefined( self.attacker ) )
	{
		attacker = self.attacker;
	}
	bz_variants_on_death( rec, attacker );
}

// A deleted actor never sends "death": release the round hold anyway, so a removed Pack Leader cannot
// hold the Hellhound Round open.
bz_variants_watch_removed( rec )
{
	level endon( "end_game" );

	while ( IsDefined( rec.ai ) && !rec.released )
	{
		wait( 0.25 );
	}
	if ( rec.released )
	{
		return;
	}
	bz_variants_release_round_hold( rec, rec.anchor );
	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "removed" );
	fields[2] = bz_variants_kv( "round", rec.round );
	bz_variants_emit( fields );
}

bz_variants_on_death( rec, attacker )
{
	origin = rec.anchor;
	if ( IsDefined( rec.ai ) && IsDefined( rec.ai.origin ) )
	{
		origin = rec.ai.origin;
	}
	points = bz_variants_award_kill( rec.v, attacker );
	last = bz_variants_release_round_hold( rec, origin );

	killer = "none";
	if ( IsDefined( attacker ) && IsPlayer( attacker ) )
	{
		killer = [[ level.bz_variants_api.player_label ]]( attacker );
	}
	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "death" );
	fields[2] = bz_variants_kv( "round", rec.round );
	fields[3] = bz_variants_kv( "killer", killer );
	fields[4] = bz_variants_kv( "points", points );
	fields[5] = bz_variants_kv( "last", Int( last ) );
	fields[6] = bz_variants_kv( "origin", bz_variants_vec( origin ) );
	bz_variants_emit( fields );
}

// The killer's kill points, scaled like a stock kill (_zombiemode_score player_add_points "death"):
// the Base Zombies points hooks, rounded up to ten, times Double Points. Returns the points added.
bz_variants_award_kill( v, attacker )
{
	if ( !IsDefined( attacker ) || !IsPlayer( attacker ) || !IsAlive( attacker ) )
	{
		return 0;
	}
	if ( IsDefined( level.intermission ) && level.intermission )
	{
		return 0;
	}
	points = [[ level.bz_variants_api.points_modify ]]( attacker, v.kill_points, "death" );
	points = bz_variants_round_up_to_ten( Int( points ) );
	if ( IsDefined( level.zombie_vars ) && IsDefined( level.zombie_vars["zombie_point_scalar"] ) )
	{
		points = points * level.zombie_vars["zombie_point_scalar"];
	}
	if ( points <= 0 )
	{
		return 0;
	}
	attacker.score += points;
	if ( IsDefined( attacker.score_total ) )
	{
		attacker.score_total += points;
	}
	return points;
}

// Stock get_enemy_count(): live axis AI other than "boss_zombie".
bz_variants_enemy_count( enemies )
{
	count = 0;
	for ( i = 0; i < enemies.size; i++ )
	{
		if ( IsDefined( enemies[i] ) && IsAlive( enemies[i] ) && ( !IsDefined( enemies[i].animname ) || enemies[i].animname != "boss_zombie" ) )
		{
			count++;
		}
	}
	return count;
}

// Gives back the enemy the Pack Leader added to level.zombie_total. When it was the last enemy of its
// Hellhound Round, fires the stock "last_dog_down" at its death spot: stock dog_round_aftermath() then
// drops the Max Ammo there and ends the round as it would after the last hound. Returns true then.
bz_variants_release_round_hold( rec, origin )
{
	if ( rec.released )
	{
		return false;
	}
	rec.released = true;
	bz_variants_forget( rec );

	if ( !rec.holds_round )
	{
		return false;
	}
	// Only the Hellhound Round it holds: never touch a later round's count.
	if ( !IsDefined( level.round_number ) || Int( level.round_number ) != rec.round || !bz_variants_dog_round_active() )
	{
		return false;
	}
	if ( !IsDefined( level.zombie_total ) || level.zombie_total <= 0 )
	{
		return false;
	}
	level.zombie_total--;
	if ( level.zombie_total > 0 || bz_variants_enemy_count( GetAiSpeciesArray( "axis", "all" ) ) > 0 )
	{
		return false;
	}
	level.last_dog_origin = origin;
	level notify( "last_dog_down" );
	return true;
}

bz_variants_dog_round_active()
{
	return IsDefined( level.flag ) && IsDefined( level.flag["dog_round"] ) && level.flag["dog_round"];
}

bz_variants_forget( rec )
{
	if ( !IsDefined( level.bz_variants_live ) )
	{
		return;
	}
	kept = [];
	for ( i = 0; i < level.bz_variants_live.size; i++ )
	{
		if ( level.bz_variants_live[i] != rec )
		{
			kept[kept.size] = level.bz_variants_live[i];
		}
	}
	level.bz_variants_live = kept;
}

// ---------------------------------------------------------------------------
// Anti-stall
// ---------------------------------------------------------------------------

bz_variants_think( rec )
{
	self endon( "death" );

	for ( ;; )
	{
		wait( 1 );
		bz_variants_keep_run( self );
		bz_variants_stall_tick( rec, GetTime(), GetPlayers(), bz_variants_spawn_points( self ) );
	}
}

// Where a stalled variant goes back into play. One that is past a window (hunting: stock cleared
// ignoreall) goes to an active Hellhound spawn point (Der Riese's zone-managed level.enemy_dog_locations,
// inside the open zones where stock hounds arrive), else an open zone's rise spot: a window spawner is
// outside the barriers, and a hunting zombie cannot path back in from there. One still outside goes to
// an open zone's window spawner.
bz_variants_spawn_points( ai )
{
	hunting = IsDefined( ai ) && IsDefined( ai.ignoreall ) && !ai.ignoreall;
	points = [];
	if ( hunting )
	{
		points = bz_variants_add_points( points, level.enemy_dog_locations );
		points = bz_variants_add_points( points, level.zombie_rise_spawners );
		if ( points.size > 0 )
		{
			return points;
		}
	}
	return bz_variants_add_points( points, level.enemy_spawns );
}

bz_variants_add_points( points, list )
{
	if ( !IsDefined( list ) )
	{
		return points;
	}
	for ( i = 0; i < list.size; i++ )
	{
		if ( IsDefined( list[i] ) && IsDefined( list[i].origin ) )
		{
			points[points.size] = list[i];
		}
	}
	return points;
}

bz_variants_player_alive( p )
{
	if ( !IsDefined( p ) || !IsAlive( p ) )
	{
		return false;
	}
	return !IsDefined( p.sessionstate ) || p.sessionstate == "playing";
}

// Progress means moving 64 units from where it last made progress, fighting within 128 units of a
// player, or tearing a board in the last 5 s. After rec.v.stall_ms without any, it is moved to the
// spawn point (bz_variants_spawn_points) nearest the closest player. Returns true when it moved it.
bz_variants_stall_tick( rec, now, players, spawn_points )
{
	ai = rec.ai;
	if ( !IsDefined( ai ) || !IsAlive( ai ) )
	{
		return false;
	}

	progress = Distance( ai.origin, rec.anchor ) >= 64;
	if ( IsDefined( ai.lastchunk_destroy_time ) && now - ai.lastchunk_destroy_time < 5000 )
	{
		progress = true;
	}
	target = undefined;
	best = 0;
	for ( i = 0; i < players.size; i++ )
	{
		if ( !bz_variants_player_alive( players[i] ) )
		{
			continue;
		}
		d = Distance( ai.origin, players[i].origin );
		if ( d <= 128 )
		{
			progress = true;
		}
		if ( !IsDefined( target ) || d < best )
		{
			target = players[i];
			best = d;
		}
	}
	ai.bz_variant_ticks = now;
	if ( progress || !IsDefined( target ) )
	{
		rec.anchor = ai.origin;
		rec.progress_ms = now;
		ai.bz_variant_progress_ms = now;
		return false;
	}
	if ( now - rec.progress_ms < rec.v.stall_ms )
	{
		return false;
	}

	spot = undefined;
	best = 0;
	for ( i = 0; i < spawn_points.size; i++ )
	{
		d = Distance( spawn_points[i].origin, target.origin );
		if ( !IsDefined( spot ) || d < best )
		{
			spot = spawn_points[i];
			best = d;
		}
	}
	stalled_ms = now - rec.progress_ms;
	rec.progress_ms = now;
	ai.bz_variant_progress_ms = now;
	if ( !IsDefined( spot ) )
	{
		return false;
	}

	from = ai.origin;
	ai ForceTeleport( spot.origin, ai.angles );
	rec.anchor = spot.origin;

	fields = [];
	fields[0] = bz_variants_kv( "id", rec.v.id );
	fields[1] = bz_variants_kv( "event", "unstuck" );
	fields[2] = bz_variants_kv( "round", rec.round );
	fields[3] = bz_variants_kv( "from", bz_variants_vec( from ) );
	fields[4] = bz_variants_kv( "to", bz_variants_vec( spot.origin ) );
	fields[5] = bz_variants_kv( "stall_ms", stalled_ms );
	bz_variants_emit( fields );
	return true;
}
