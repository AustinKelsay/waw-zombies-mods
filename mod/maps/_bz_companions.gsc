// Base Zombies Phase 3 Scripted Squad Companions (Call of Duty: WaW 1.7).
// Implements Base Zombies ADR-0002 under Feature Gate "companions" (Enhanced Mode and Zombie Gauntlet):
//   - Hire a Companion at the Squad Station (buy_companion:hire).
//   - Non-solid script_model built from per-map precached stock character models
//     (Ultimis Heroes on Der Riese / Shi No Numa, US Marine player bodies on Nacht / Verrueckt):
//     SetModel() and Attach() first, then SetContents( 0 ) + NotSolid().
//   - Follows its owner along the owner's breadcrumb trail, warping behind the owner
//     after teleports (Der Riese teleporters, Portal Grenade) or when stranded.
//   - Fires a bullet weapon of the current map at a visible zombie via 4-argument
//     MagicBullet( weapon, muzzle, target, owner ) so the engine credits the owner with the kill (drops,
//     Insta-Kill, the Elite burst), yet the owner earns no points from it (#397). Bullet-class weapons
//     only: the engine refuses projectile classes, so the Wonder tier holds the Ray Gun, fires the LMG's
//     weapon and adds scripted owner-credited impact damage to zombies (players are never touched).
//     It looks and sounds like the Ray Gun (#390): the stock ray_gun's flash, fire sound, impact FX and
//     impact sound in place of the bullet tracer, at the Ray Gun's cadence, clip and reload.
//   - Squad cap: active players + active Companions <= 4.
//   - Zero entities left behind on owner disconnect or end_game.
//   - Stock player-body xanims on the script_model (#114) through the mod.ff "bz_companion" animtree:
//     idle when stationary, run while following, ADS pose plus torso shot when shooting. The %anims
//     live in _bz_companion_anims.gsc, reached only through level.bz_companion_anim_fn (#123).
//   - Weapon tiers Rifle -> SMG -> LMG -> Wonder (#115), bought per Companion (buy_companion:upgrade_1..3),
//     kept on the Companion for the match, priced and resolved per Stock Map in _bz_rules.
//   - Imperfect aim (#396): each tier misses a share of its shots (miss_pct), aimed clear of every zombie so a
//     miss deals nothing, and spreads the ones that hit (spread). COMPANION_FIRE logs miss=0|1.
//   - Squad and order HUDs: ASCII client elements tracked for zero leaks.
//   - One fire order per owner, changed by looking at their Companion and holding Use.
//   - Damage, down and respawn (#116): zombies target a Companion through a short goal lease, swing at it
//     when in reach, and at zero health it hides until the next round start.
//   - Cap reconciliation (#116): newest Companions leave first when a human joins.
//   - On in Enhanced Mode from the menus (#117) and in Zombie Gauntlet; off in Classic Mode.
//   - Zombie Gauntlet: an owner's Companions and tiers carry over to the next Stage through
//     _bz_gauntlet_bridge, which reaches this module by level function pointers.
//   - Each Companion wears the ADR-0007 bz_companion_rig pack on j_spine4 (Marine raider gear is left off for it).
//
// Strictly WaW 1.7 GSC compliant:
//   - Indexed for-loops only (zero foreach).
//   - Zero endon() inside synchronous hooks or tick helpers; waits live in child threads.
//   - Zero custom models. LoadFX() only for the Wonder tier's two Ray Gun effects, which every Stock Map's
//     own zone already loads for the stock ray_gun (0 FX slots, Base Zombies ADR-0002).
//   - Cross-file references kept minimal (forwarding helpers at the bottom of the file).

// ---------------------------------------------------------------------------
// Idempotent Hook Registration (Gate: "companions")
// ---------------------------------------------------------------------------

bz_companions_register()
{
	if ( IsDefined( level.bz_companions_registered ) && level.bz_companions_registered )
	{
		return;
	}
	level.bz_companions_registered = true;

	// Stations dispatch buy_companion:* through this pointer (no cross-file reference).
	level.bz_companions_try_buy_fn = ::bz_companions_try_buy;
	level.bz_companions_sync_arsenal_ui_fn = ::bz_companions_sync_arsenal_ui;
	// The Gauntlet carryover (_bz_gauntlet_bridge, _gauntlet_mode) saves and restores through these.
	level.bz_companions_encode_fn = ::bz_companions_encode;
	level.bz_companions_restore_fn = ::bz_companions_restore;

	bz_register_hook( "pre_init", ::bz_companions_on_pre_init, "companions" );
	bz_register_hook( "init", ::bz_companions_on_init, "companions" );
	bz_register_hook( "player_connect", ::bz_companions_on_player_connect, "companions" );
	// Even a nearby respawn starts a new trail. Never follow the owner back to the bleed-out spot.
	bz_register_hook( "player_spawned", ::bz_companions_reset_crumbs, "companions" );
	bz_register_hook( "player_downed", ::bz_companions_on_player_downed, "companions" );
	bz_register_hook( "round_start", ::bz_companions_on_round_start, "companions" );
	bz_register_hook( "end_game", ::bz_companions_on_end_game, "companions" );
}

// ---------------------------------------------------------------------------
// Tunables
// ---------------------------------------------------------------------------

bz_companions_get_hire_price()
{
	return maps\_bz_rules::bz_station_price( 5000 );
}

bz_companions_get_squad_cap()
{
	return 4;
}

// Companions an owner can field (solo: cap minus the player), and the Squad Station upgrade rows.
bz_companions_get_max_rows()
{
	return 3;
}

// The current map's weapon tier; undefined past the last tier.
bz_companions_get_tier( tier )
{
	map_name = bz_get_map_name();
	spec = maps\_bz_rules::bz_get_companion_tier( tier, map_name );
	if ( map_name == "kinodertoten" && IsDefined( spec ) )
	{
		// UGX bullet weapons for MagicBullet. Wonder still shows the Ray Gun and fires the LMG.
		if ( tier == 0 )
		{
			spec.weapon = "m14";
			// 120 damage per shot. Eight rounds with a 1.1s reload yield about 209/s before misses.
			spec.shot_ms = 500;
		}
		else if ( tier == 1 )
		{
			spec.weapon = "mp5";
		}
		else if ( tier == 2 )
		{
			spec.weapon = "m249saw";
		}
		spec.fire_weapon = spec.weapon;
		if ( tier == 3 )
		{
			spec.fire_weapon = "m249saw";
		}
	}
	return spec;
}

// Distances are world units; speeds are world units per second.
bz_companions_get_engage_range()
{
	return 1100;
}

bz_companions_get_follow_spacing()
{
	// Breadcrumbs kept between consecutive squad slots (crumbs are >= 40u apart).
	return 2;
}

bz_companions_get_crumb_step()
{
	return 40;
}

bz_companions_get_crumb_max()
{
	return 32;
}

bz_companions_get_teleport_jump()
{
	// Owner moved further than this horizontally between two consecutive 0.1s samples: a teleport
	// (Der Riese pads, Portal Grenade). Walking or sprinting covers ~30u per sample.
	return 120;
}

bz_companions_get_strand_distance()
{
	return 900;
}

// Zombies one Wonder impact can splash besides its target.
bz_companions_get_splash_max()
{
	return 6;
}

// An impact not resolved by now (the Companion stopped fighting) is dropped.
bz_companions_get_impact_expiry_ms()
{
	return 500;
}

// Shots in a row without a confirmed hit before COMPANION_NO_HIT is logged. Rolled misses (#396) do not count.
bz_companions_get_miss_streak()
{
	return 10;
}

// A missed shot (#396) passes this far beside the target's aim point, or this far above its head (72u).
bz_companions_get_miss_offset()
{
	return 36;
}

// A miss lane must pass at least this far from every zombie, this far past the aim point too.
bz_companions_get_miss_clearance()
{
	return 22;
}

bz_companions_get_miss_overrun()
{
	return 128;
}

// How long a miss waits for a lane clear of every zombie before it is spent without a round (#399).
bz_companions_get_miss_hold_ms()
{
	return 500;
}

// How long a hit or kill stock reports after a Companion's blow returns is still taken as the Companion's (#397).
bz_companions_get_debt_ms()
{
	return 250;
}

bz_companions_get_move_speed()
{
	return 200;
}

bz_companions_get_catchup_speed()
{
	return 290;
}

bz_companions_get_tick_s()
{
	return 0.1;
}

bz_companions_get_max_health()
{
	return 400;
}

// Stock zombie melee numbers: 45 damage, meleeAttackDist 64. The reach is between origins, height
// included, and is checked on the threat tick only.
bz_companions_get_swing_damage()
{
	return 45;
}

bz_companions_get_swing_range()
{
	return 64;
}

// These three are only looked at on the 0.25s threat tick, so each lands on the first tick at or after it:
// wind-up 0.5s, 1.25s between one zombie's hits, 0.5s between any two hits on a Companion. From full
// health a lone zombie takes 10.5s to down a Companion and a mob 4.5s.
bz_companions_get_swing_windup_ms()
{
	return 500;
}

bz_companions_get_swing_interval_ms()
{
	return 1200;
}

// A Companion cannot dodge, so a mob lands at most one hit per window.
bz_companions_get_hurt_window_ms()
{
	return 300;
}

// Upper bound on one stock melee anim: a swing anim older than this is already over.
bz_companions_get_swing_anim_ms()
{
	return 2000;
}

// Zombies further than this from a Companion never turn from the players (Titan's taunt radius).
bz_companions_get_lure_range()
{
	return 512;
}

// How long stock find_flesh() sleeps per threat tick: longer than one tick, short enough that a
// zombie is back on stock pathing at once if this script ever stops.
bz_companions_get_lure_lease_ms()
{
	return 750;
}

// Longest stretch before find_flesh() gets a pass of its own (Monkey Bombs, downed players).
bz_companions_get_lure_max_ms()
{
	return 3000;
}

// A lured zombie out of reach that gets no closer for this long cannot get there (a Companion on a
// balcony) or is boxed in: it goes back to the players.
bz_companions_get_stall_ms()
{
	return 1000;
}

// Smallest approach that counts as getting closer, small enough for a slow walker inside the stall time.
bz_companions_get_stall_step()
{
	return 16;
}

// How long a zombie then ignores Companions: 4s, 8s, then 16s until it next gets in reach of one.
bz_companions_get_stall_rest_ms( stalls )
{
	if ( stalls <= 1 )
	{
		return 4000;
	}
	if ( stalls == 2 )
	{
		return 8000;
	}
	return 16000;
}

bz_companions_get_threat_tick_s()
{
	return 0.25;
}

// ---------------------------------------------------------------------------
// Level State
// ---------------------------------------------------------------------------

bz_companions_ensure_level_tables()
{
	if ( !IsDefined( level.bz_companions ) )
	{
		level.bz_companions = [];
	}
	if ( !IsDefined( level.bz_companion_seq ) )
	{
		level.bz_companion_seq = bz_companions_get_saved_seq();
	}
	if ( !IsDefined( level.bz_companion_joiners ) )
	{
		level.bz_companion_joiners = [];
	}
}

bz_companions_on_pre_init()
{
	if ( bz_get_map_name() == "kinodertoten" )
	{
		for ( tier = 0; tier < 4; tier++ )
		{
			spec = bz_companions_get_tier( tier );
			PrecacheItem( spec.weapon );
		}
	}
	for ( i = 0; i < 3; i++ )
	{
		PrecacheModel( bz_companions_rig_model( i ) );
	}
	// The Wonder tier's Ray Gun effects (#390), keyed by the tier spec's flash_fx and impact_fx paths. The
	// stock ray_gun weapon file names both, so every Stock Map's own zone loads them and these take no FX slot.
	level.bz_companion_fx = [];
	level.bz_companion_fx["weapon/muzzleflashes/fx_raygun_world"] = LoadFX( "weapon/muzzleflashes/fx_raygun_world" );
	level.bz_companion_fx["misc/fx_exp_raygun_impact"] = LoadFX( "misc/fx_exp_raygun_impact" );
}

// Plays a Wonder tier effect loaded at pre_init. Nothing plays for a path that was never loaded.
bz_companions_play_fx( path, origin, forward )
{
	if ( IsDefined( path ) && IsDefined( level.bz_companion_fx ) && IsDefined( level.bz_companion_fx[path] ) )
	{
		PlayFX( level.bz_companion_fx[path], origin, forward );
	}
}

// The Sheet 10 field-relay pack every Companion wears on j_spine4 (ADR-0007).
bz_companions_rig_model( slot )
{
	if ( slot == 1 )
	{
		return "bz_companion_rig_cell";
	}
	if ( slot == 2 )
	{
		return "bz_companion_rig_reel";
	}
	return "bz_companion_rig";
}

bz_companions_on_init()
{
	bz_companions_ensure_level_tables();
	level.bz_companion_use_enabled = true;
	level.bz_companion_fire_log = maps\_bz_test_seam::bz_test_companion_fire_log();
	// A Volatile's burst after a Companion kill is the Companion's too (#397): _bz_variants reaches these by pointer.
	level.bz_companions_blow_begin_fn = ::bz_companions_blow_begin;
	level.bz_companions_blow_end_fn = ::bz_companions_blow_end;

	fields = [];
	fields[0] = bz_log_kv( "map", bz_get_map_name() );
	fields[1] = bz_log_kv( "cap", bz_companions_get_squad_cap() );
	fields[2] = bz_log_kv( "price", bz_companions_get_hire_price() );
	base = bz_companions_get_tier( 0 );
	fields[3] = bz_log_kv( "weapon", base.weapon );
	bz_log_emit( "COMPANION_INIT", bz_log_join( fields ) );

	if ( maps\_bz_test_seam::bz_test_p3_selftest() )
	{
		level thread bz_companions_run_selftest();
	}
}

bz_companions_on_player_connect( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	bz_companions_ensure_level_tables();
	bz_companions_reset_crumbs( player );
	if ( !bz_companions_is_listed_player( player ) )
	{
		level.bz_companion_joiners[level.bz_companion_joiners.size] = player;
	}
	bz_companions_reconcile_cap();
	bz_companions_sync_status_all();
	player thread bz_companions_watch_owner_disconnect();
	player thread bz_companions_watch_orders();
}

bz_companions_watch_owner_disconnect()
{
	self waittill( "disconnect" );
	bz_companions_on_owner_disconnect( self );
}

bz_companions_on_owner_disconnect( player )
{
	bz_companions_forget_joiner( player );
	bz_companions_release_owner( player, "disconnect" );
	bz_companions_destroy_hud( player );
	// The squad count changed even when this player owned no Companions.
	bz_companions_sync_status_all();
}

// Runs on every round, dog rounds included: downed Companions return beside their owner with the
// tier they own, standing ones heal.
bz_companions_on_round_start( round_num )
{
	bz_companions_ensure_level_tables();
	bz_companions_reconcile_cap();
	for ( i = 0; i < level.bz_companions.size; i++ )
	{
		comp = level.bz_companions[i];
		if ( !IsDefined( comp ) )
		{
			continue;
		}
		if ( comp.bz_down )
		{
			comp.bz_respawn_due = true;
			bz_companions_try_respawn( comp );
		}
		else
		{
			comp.bz_health = bz_companions_get_max_health();
		}
	}
}

bz_companions_on_end_game()
{
	bz_companions_ensure_level_tables();
	level.bz_companion_ending = true;
	// Stock ends the match without player_downed when the last standing player falls.
	players = GetPlayers();
	for ( i = 0; IsDefined( players ) && i < players.size; i++ )
	{
		player = players[i];
		if ( IsDefined( player ) && IsDefined( player.intermission ) && player.intermission )
		{
			bz_companions_on_player_downed( player );
		}
	}
	removed = bz_companions_release_all( "end_game" );
	level.bz_companion_threat_running = false;
	bz_companions_destroy_all_huds();
	fields = [];
	fields[0] = bz_log_kv( "removed", removed );
	bz_log_emit( "COMPANION_CLEANUP", bz_log_join( fields ) );
}

// ---------------------------------------------------------------------------
// Squad Cap
// ---------------------------------------------------------------------------

// Human players, including joiners the engine does not list yet.
bz_companions_count_active_players()
{
	bz_companions_ensure_level_tables();
	count = 0;
	players = GetPlayers();
	for ( i = 0; IsDefined( players ) && i < players.size; i++ )
	{
		if ( IsDefined( players[i] ) )
		{
			count++;
		}
	}
	for ( i = 0; i < level.bz_companion_joiners.size; i++ )
	{
		joiner = level.bz_companion_joiners[i];
		if ( IsDefined( joiner ) && !bz_companions_is_listed_player( joiner ) )
		{
			count++;
		}
	}
	return count;
}

// Drops a player from the joiner list, with every joiner that is listed or gone.
bz_companions_forget_joiner( player )
{
	bz_companions_ensure_level_tables();
	kept = [];
	for ( i = 0; i < level.bz_companion_joiners.size; i++ )
	{
		joiner = level.bz_companion_joiners[i];
		if ( IsDefined( joiner ) && ( !IsDefined( player ) || joiner != player ) && !bz_companions_is_listed_player( joiner ) )
		{
			kept[kept.size] = joiner;
		}
	}
	level.bz_companion_joiners = kept;
}

// Hired Companions, downed ones included: they come back, so they keep their squad slot.
bz_companions_count_active()
{
	bz_companions_ensure_level_tables();
	count = 0;
	for ( i = 0; i < level.bz_companions.size; i++ )
	{
		if ( IsDefined( level.bz_companions[i] ) )
		{
			count++;
		}
	}
	return count;
}

bz_companions_count_for_owner( owner )
{
	bz_companions_ensure_level_tables();
	count = 0;
	for ( i = 0; i < level.bz_companions.size; i++ )
	{
		comp = level.bz_companions[i];
		if ( IsDefined( comp ) && IsDefined( comp.bz_owner ) && comp.bz_owner == owner )
		{
			count++;
		}
	}
	return count;
}

// The owner's Companion shown on Squad Station upgrade row 1..3 (hire order), or undefined.
bz_companions_get_owned( owner, row )
{
	bz_companions_ensure_level_tables();
	seen = 0;
	for ( i = 0; i < level.bz_companions.size; i++ )
	{
		comp = level.bz_companions[i];
		if ( IsDefined( comp ) && IsDefined( comp.bz_owner ) && comp.bz_owner == owner )
		{
			seen++;
			if ( seen == row )
			{
				return comp;
			}
		}
	}
	return undefined;
}

// Squad size = human players + active Companions (capped at 4).
bz_companions_count_squad()
{
	return bz_companions_count_active_players() + bz_companions_count_active();
}

bz_companions_get_open_slots()
{
	open = bz_companions_get_squad_cap() - bz_companions_count_squad();
	if ( open < 0 )
	{
		open = 0;
	}
	return open;
}

// Releases the newest Companions (hire order, any owner) until Players + Companions <= cap. No refund, as
// for every other release.
bz_companions_reconcile_cap()
{
	bz_companions_ensure_level_tables();
	released = 0;
	while ( bz_companions_count_active() > 0 && bz_companions_count_squad() > bz_companions_get_squad_cap() )
	{
		bz_companions_dismiss_at( bz_companions_get_newest() );
		released++;
	}
	if ( released > 0 )
	{
		bz_companions_sync_status_all();
	}
	return released;
}

// Index of the latest hire, whoever owns it; -1 without Companions.
bz_companions_get_newest()
{
	newest = -1;
	for ( i = 0; i < level.bz_companions.size; i++ )
	{
		comp = level.bz_companions[i];
		if ( IsDefined( comp ) && ( newest < 0 || comp.bz_companion_id > level.bz_companions[newest].bz_companion_id ) )
		{
			newest = i;
		}
	}
	return newest;
}

// Squad cap release of one Companion, telling its owner.
bz_companions_dismiss_at( idx )
{
	comp = level.bz_companions[idx];
	if ( IsDefined( comp.bz_owner ) )
	{
		comp.bz_owner IPrintLn( comp.bz_display_name + " left the squad: no slot for the newest hire" );
	}
	bz_companions_remove_at( idx, "squad_cap" );
}

bz_companions_is_listed_player( player )
{
	players = GetPlayers();
	for ( i = 0; IsDefined( players ) && i < players.size; i++ )
	{
		if ( IsDefined( players[i] ) && players[i] == player )
		{
			return true;
		}
	}
	return false;
}

// ---------------------------------------------------------------------------
// Hiring (Squad Station)
// ---------------------------------------------------------------------------

bz_companions_make_result( status, cost, remaining_score, feedback )
{
	res = SpawnStruct();
	res.status = status;
	res.ok = ( status == "ok" );
	res.cost = cost;
	res.remaining_score = remaining_score;
	res.feedback = feedback;
	return res;
}

// Squad Station dispatch: buy_companion:hire and buy_companion:upgrade_1..3 (one tier per purchase).
bz_companions_try_buy( player, item_id )
{
	if ( IsDefined( item_id ) )
	{
		for ( row = 1; row <= bz_companions_get_max_rows(); row++ )
		{
			if ( item_id == "upgrade_" + row )
			{
				return bz_companions_try_upgrade( player, row );
			}
		}
	}
	return bz_companions_try_hire( player, item_id );
}

bz_companions_try_hire( player, item_id )
{
	price = bz_companions_get_hire_price();
	score = 0;
	if ( IsDefined( player ) && IsDefined( player.score ) )
	{
		score = Int( player.score );
	}

	if ( !IsDefined( player ) || !bz_companions_enabled() )
	{
		return bz_companions_make_result( "unavailable", price, score, "Companions unavailable." );
	}
	if ( !IsDefined( item_id ) || item_id != "hire" )
	{
		return bz_companions_make_result( "invalid_item", price, score, "Invalid item: " + item_id );
	}
	if ( bz_companions_get_open_slots() <= 0 )
	{
		return bz_companions_make_result( "squad_full", price, score, "Squad full (" + bz_companions_get_squad_cap() + "/" + bz_companions_get_squad_cap() + ")" );
	}
	if ( score < price )
	{
		return bz_companions_make_result( "insufficient_points", price, score, "Need " + price + " pts for Companion" );
	}

	comp = bz_companions_spawn( player, 0, level.bz_companion_seq + 1 );
	if ( !IsDefined( comp ) )
	{
		return bz_companions_make_result( "unavailable", price, score, "Companion could not deploy." );
	}

	player.score = score - price;
	bz_companions_sync_status_all();
	return bz_companions_make_result( "ok", price, player.score, "Hired " + comp.bz_display_name + " (-" + price + " pts)" );
}

// Buys the next weapon tier for the owner's Companion on this row. Tiers are only ever bought
// one step at a time, so none can be skipped.
bz_companions_try_upgrade( player, row )
{
	score = 0;
	if ( IsDefined( player ) && IsDefined( player.score ) )
	{
		score = Int( player.score );
	}
	if ( !IsDefined( player ) || !bz_companions_enabled() )
	{
		return bz_companions_make_result( "unavailable", 0, score, "Companions unavailable." );
	}
	comp = bz_companions_get_owned( player, row );
	if ( !IsDefined( comp ) )
	{
		return bz_companions_make_result( "no_companion", 0, score, "No Companion to upgrade - hire one first." );
	}
	next = bz_companions_get_tier( comp.bz_tier + 1 );
	if ( !IsDefined( next ) )
	{
		return bz_companions_make_result( "max_tier", 0, score, comp.bz_display_name + " is already at max tier" );
	}
	if ( score < next.price )
	{
		return bz_companions_make_result( "insufficient_points", next.price, score, "Need " + next.price + " pts for " + next.label );
	}

	// Pay and raise the tier together, and swap the hand model last: a rejected Attach ends this thread.
	player.score = score - next.price;
	bz_companions_set_tier( comp, comp.bz_tier + 1 );

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "id", comp.bz_companion_id );
	fields[2] = bz_log_kv( "tier", comp.bz_tier_label );
	fields[3] = bz_log_kv( "weapon", comp.bz_weapon );
	fields[4] = bz_log_kv( "cost", next.price );
	bz_log_emit( "COMPANION_UPGRADE", bz_log_join( fields ) );

	bz_companions_sync_status_all();
	bz_companions_swap_weapon_model( comp );
	return bz_companions_make_result( "ok", next.price, player.score, comp.bz_display_name + " upgraded to " + next.label + " (-" + next.price + " pts)" );
}

// Gives the Companion a tier's weapon. The tier lives on the Companion entity, so it lasts for rounds
// and the owner's downs until the Companion is released.
bz_companions_set_tier( comp, tier )
{
	spec = bz_companions_get_tier( tier );
	comp.bz_tier = tier;
	comp.bz_tier_label = spec.label;
	comp.bz_weapon = spec.weapon;
	comp.bz_fire_weapon = spec.fire_weapon;
	comp.bz_fire_profile = spec;
	bz_companions_reset_combat( comp );
	comp.bz_impact_damage = spec.impact_damage;
	comp.bz_splash_damage = spec.splash_damage;
	comp.bz_splash_radius = spec.splash_radius;
	comp.bz_miss_pct = spec.miss_pct;
	comp.bz_spread = spec.spread;
	comp.bz_miss_streak = 0;
}

// Puts the current tier's world model in the Companion's right hand.
bz_companions_swap_weapon_model( comp )
{
	if ( IsDefined( comp.bz_weapon_model ) )
	{
		old_model = comp.bz_weapon_model;
		comp.bz_weapon_model = undefined;
		comp Detach( old_model, "tag_weapon_right" );
	}
	weapon_model = GetWeaponModel( comp.bz_weapon );
	if ( IsDefined( weapon_model ) && weapon_model != "" )
	{
		comp Attach( weapon_model, "tag_weapon_right" );
		comp.bz_weapon_model = weapon_model;
		comp.bz_weapon_has_muzzle = bz_companions_model_has_muzzle( weapon_model );
	}
	// Order matters: contents must be cleared after SetModel() and every Attach().
	comp SetContents( 0 );
	comp NotSolid();
	comp.bz_contents_cleared = true;
}

bz_companions_model_has_muzzle( model )
{
	count = GetNumParts( model );
	for ( i = 0; i < count; i++ )
	{
		if ( GetPartName( model, i ) == "tag_flash" )
		{
			return true;
		}
	}
	return false;
}

// ---------------------------------------------------------------------------
// Per-Map Stock Character Models (plus the custom bz_companion_rig pack)
// ---------------------------------------------------------------------------

bz_companions_uses_ultimis( map_name )
{
	return map_name == "nazi_zombie_factory" || map_name == "nazi_zombie_sumpf" || map_name == "kinodertoten";
}

// Returns a struct with body, attach[], display_name for character slot 0..3.
bz_companions_get_character( map_name, char_index )
{
	idx = Int( char_index ) % 4;
	if ( idx < 0 )
	{
		idx = idx + 4;
	}

	ch = SpawnStruct();
	ch.attach = [];

	if ( bz_companions_uses_ultimis( map_name ) )
	{
		if ( idx == 0 )
		{
			ch.body = "char_usa_marine_polonsky_zomb";
			ch.display_name = "Dempsey";
		}
		else if ( idx == 1 )
		{
			ch.body = "char_rus_guard_chernova_zomb";
			ch.display_name = "Nikolai";
		}
		else if ( idx == 2 )
		{
			ch.body = "char_jap_impinf_officer_body_zomb";
			ch.attach[0] = "char_jap_impinf_officer_head";
			ch.attach[1] = "char_jap_impinf_officer_hat_zomb";
			ch.display_name = "Takeo";
		}
		else
		{
			ch.body = "char_ger_ansel_body_zomb";
			ch.attach[0] = "char_ger_ansel_head_zomb";
			ch.attach[1] = "char_ger_waffen_officercap1_zomb";
			ch.display_name = "Richtofen";
		}
		return ch;
	}

	if ( idx == 0 )
	{
		ch.body = "char_usa_marine_player_body1_1";
		ch.attach[0] = "char_usa_marine_head1_1";
		ch.attach[1] = "char_usa_raider_helm1";
	}
	else if ( idx == 1 )
	{
		ch.body = "char_usa_marine_player_body2_1";
		ch.attach[0] = "char_usa_marine_head2_2";
		ch.attach[1] = "char_usa_raider_helm2";
	}
	else if ( idx == 2 )
	{
		ch.body = "char_usa_marine_player_body1_1";
		ch.attach[0] = "char_usa_marine_head3_3";
		ch.attach[1] = "char_usa_raider_helm2";
	}
	else
	{
		ch.body = "char_usa_marine_player_body2_1";
		ch.attach[0] = "char_usa_marine_head4_4";
		ch.attach[1] = "char_usa_raider_helm1";
	}
	ch.display_name = "Marine " + ( idx + 1 );
	return ch;
}

// ---------------------------------------------------------------------------
// Spawn / Release
// ---------------------------------------------------------------------------

// Deploys one Companion beside its owner. id is its place in the hire order.
bz_companions_spawn( owner, tier, id )
{
	bz_companions_ensure_level_tables();
	map_name = bz_get_map_name();

	// Pick characters after the human players so Companions never mirror a player.
	char_index = bz_companions_count_squad();
	ch = bz_companions_get_character( map_name, char_index );

	slot = bz_companions_count_for_owner( owner );
	pos = bz_companions_get_warp_pos( owner, slot );

	comp = Spawn( "script_model", pos );
	if ( !IsDefined( comp ) )
	{
		return undefined;
	}
	yaw = 0;
	if ( IsDefined( owner.angles ) )
	{
		yaw = owner.angles[1];
	}
	comp.angles = ( 0, yaw, 0 );
	comp SetModel( ch.body );
	bz_companions_anim( "spawn", comp, undefined );
	for ( i = 0; i < ch.attach.size; i++ )
	{
		if ( i == 0 && ch.attach.size > 0 && IsSubStr( ch.attach[0], "head" ) )
		{
			comp Attach( ch.attach[i], "", true );
		}
		else
		{
			comp Attach( ch.attach[i] );
		}
	}
	// The field-relay pack sits where the Marine webbing pack would (that gear is left off), before the hand
	// weapon, which clears contents last.
	comp Attach( bz_companions_rig_model( slot ), "j_spine4" );
	// Last attachment: the tier's world model in the right hand, then contents are cleared.
	bz_companions_set_tier( comp, tier );
	bz_companions_swap_weapon_model( comp );

	if ( id > level.bz_companion_seq )
	{
		level.bz_companion_seq = id;
	}
	comp.bz_companion_id = id;
	comp.bz_owner = owner;
	comp.bz_slot = slot;
	comp.bz_display_name = ch.display_name;
	comp.bz_fire_phase_ms = 50 * RandomInt( 3 );
	comp.bz_shots = 0;
	comp.bz_bullet_hits = 0;
	comp.bz_misses = 0;
	comp.bz_kills = 0;
	comp.bz_crumb_gen = bz_companions_get_crumb_gen( owner );
	comp.bz_next_crumb_seq = bz_companions_get_latest_crumb_seq( owner );
	comp.bz_warps = 0;
	comp.bz_health = bz_companions_get_max_health();
	comp.bz_down = false;
	comp.bz_respawn_due = false;
	comp.bz_hurt_ok_ms = 0;
	bz_companions_set_anim_state( comp, "idle", false, "" );

	level.bz_companions[level.bz_companions.size] = comp;

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( owner ) );
	fields[1] = bz_log_kv( "id", comp.bz_companion_id );
	fields[2] = bz_log_kv( "character", ch.display_name );
	fields[3] = bz_log_kv( "model", ch.body );
	fields[4] = bz_log_kv( "attach", ch.attach.size );
	fields[5] = bz_log_kv( "squad", bz_companions_count_squad() );
	fields[6] = bz_log_kv( "weapon", comp.bz_weapon );
	bz_log_emit( "COMPANION_SPAWN", bz_log_join( fields ) );

	comp thread bz_companions_think();
	comp thread bz_companions_fire_loop();
	if ( !IsDefined( level.bz_companion_threat_running ) || !level.bz_companion_threat_running )
	{
		level.bz_companion_threat_running = true;
		level thread bz_companions_threat_loop();
	}
	return comp;
}

// ---------------------------------------------------------------------------
// Zombie Gauntlet Carryover
// ---------------------------------------------------------------------------

// The owner's Companions as <tier>:<id> in hire order ("0:1,3:4"), downed ones included; "" without any.
// The id orders hires across all owners, so the newest one still leaves first on the next Stage.
bz_companions_encode( owner )
{
	out = "";
	for ( row = 1; row <= bz_companions_get_max_rows(); row++ )
	{
		comp = bz_companions_get_owned( owner, row );
		if ( !IsDefined( comp ) )
		{
			break;
		}
		if ( out != "" )
		{
			out = out + ",";
		}
		out = out + comp.bz_tier + ":" + comp.bz_companion_id;
	}
	return out;
}

// One saved Companion (tier, id), or undefined for anything bz_companions_encode() cannot have written.
bz_companions_parse_saved( token )
{
	pair = StrTok( token, ":" );
	if ( pair.size != 2 )
	{
		return undefined;
	}
	rec = SpawnStruct();
	rec.tier = Int( pair[0] );
	rec.id = Int( pair[1] );
	if ( token != rec.tier + ":" + rec.id || rec.id < 1 || !IsDefined( bz_companions_get_tier( rec.tier ) ) )
	{
		return undefined;
	}
	return rec;
}

// Highest id any player's carried Companion holds: hires on this Stage number on from there.
bz_companions_get_saved_seq()
{
	seq = 0;
	if ( GetDvarInt( "gauntlet_enabled" ) != 1 )
	{
		return seq;
	}
	entries = StrTok( GetDvar( "gauntlet_bz_companions" ), ";" );
	for ( i = 0; i < entries.size; i++ )
	{
		pair = StrTok( entries[i], "=" );
		if ( pair.size != 2 )
		{
			continue;
		}
		toks = StrTok( pair[1], "," );
		for ( j = 0; j < toks.size; j++ )
		{
			rec = bz_companions_parse_saved( toks[j] );
			if ( IsDefined( rec ) && rec.id > seq )
			{
				seq = rec.id;
			}
		}
	}
	return seq;
}

// Redeploys the Companions a previous Stage saved, free, at full health and with their tiers. The squad cap
// still holds: when the squad has grown in between, the newest hires leave without a refund, whoever owns them.
// Run in a thread of its own: a rejected Attach ends it.
bz_companions_restore( owner, raw )
{
	if ( !IsDefined( owner ) || !IsDefined( raw ) || raw == "" || !bz_companions_enabled() )
	{
		return;
	}
	bz_companions_ensure_level_tables();
	restored = "";
	dropped = 0;
	toks = StrTok( raw, "," );
	for ( i = 0; i < toks.size; i++ )
	{
		rec = bz_companions_parse_saved( toks[i] );
		if ( !IsDefined( rec ) )
		{
			continue;
		}
		if ( bz_companions_get_open_slots() <= 0 )
		{
			newest = bz_companions_get_newest();
			if ( newest < 0 || level.bz_companions[newest].bz_companion_id < rec.id )
			{
				dropped++;
				continue;
			}
			bz_companions_dismiss_at( newest );
			// Before the spawn: a rejected model would end this thread with the other owner's HUD stale.
			bz_companions_sync_status_all();
		}
		// Players alone can fill the squad.
		if ( bz_companions_get_open_slots() <= 0 )
		{
			dropped++;
			continue;
		}
		comp = bz_companions_spawn( owner, rec.tier, rec.id );
		if ( !IsDefined( comp ) )
		{
			dropped++;
			continue;
		}
		if ( restored != "" )
		{
			restored = restored + ",";
		}
		restored = restored + comp.bz_tier_label;
	}
	bz_companions_sync_status_all();
	if ( dropped > 0 )
	{
		message = dropped + " Companions were left behind";
		if ( dropped == 1 )
		{
			message = "1 Companion was left behind";
		}
		owner thread maps\_bz_hooks::bz_tell_after_spawn_in( message );
	}
	if ( restored == "" )
	{
		restored = "none";
	}

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( owner ) );
	fields[1] = bz_log_kv( "map", bz_get_map_name() );
	fields[2] = bz_log_kv( "saved", raw );
	fields[3] = bz_log_kv( "restored", restored );
	fields[4] = bz_log_kv( "dropped", dropped );
	bz_log_emit( "COMPANION_CARRYOVER", bz_log_join( fields ) );
}

bz_companions_remove_at( idx, reason )
{
	comp = level.bz_companions[idx];
	owner = undefined;
	if ( IsDefined( comp ) )
	{
		owner = comp.bz_owner;
		fields = [];
		fields[0] = bz_log_kv( "id", comp.bz_companion_id );
		fields[1] = bz_log_kv( "reason", reason );
		bz_log_emit( "COMPANION_REMOVE", bz_log_join( fields ) );
		bz_companions_free_zombies( comp );
		comp notify( "bz_companion_removed" );
		comp Delete();
	}
	kept = [];
	for ( i = 0; i < level.bz_companions.size; i++ )
	{
		if ( i != idx && IsDefined( level.bz_companions[i] ) )
		{
			kept[kept.size] = level.bz_companions[i];
		}
	}
	level.bz_companions = kept;
	if ( IsDefined( owner ) && bz_companions_count_for_owner( owner ) == 0 )
	{
		bz_companions_set_order( owner, "fire_at_will", "safety", reason );
	}
}

bz_companions_release_owner( owner, reason )
{
	bz_companions_ensure_level_tables();
	removed = 0;
	i = 0;
	while ( i < level.bz_companions.size )
	{
		comp = level.bz_companions[i];
		if ( IsDefined( comp ) && ( !IsDefined( comp.bz_owner ) || comp.bz_owner == owner ) )
		{
			bz_companions_remove_at( i, reason );
			removed++;
		}
		else
		{
			i++;
		}
	}
	if ( removed > 0 )
	{
		bz_companions_sync_status_all();
	}
	return removed;
}

bz_companions_release_all( reason )
{
	bz_companions_ensure_level_tables();
	removed = 0;
	while ( level.bz_companions.size > 0 )
	{
		bz_companions_remove_at( 0, reason );
		removed++;
	}
	return removed;
}

// ---------------------------------------------------------------------------
// Owner Breadcrumb Trail
// ---------------------------------------------------------------------------

// Owner trail state: bz_crumbs (struct pos + seq), bz_crumb_seq (last issued sequence
// number), bz_crumb_gen (bumped on every teleport so Companions know to warp), and
// bz_last_sample (owner origin at the previous sample, for teleport detection).
// Each Companion keeps bz_crumb_gen and bz_next_crumb_seq (the crumb it walks to next).
bz_companions_reset_crumbs( owner )
{
	if ( !IsDefined( owner.bz_crumb_gen ) )
	{
		owner.bz_crumb_gen = 0;
	}
	if ( !IsDefined( owner.bz_crumb_seq ) )
	{
		owner.bz_crumb_seq = 0;
	}
	owner.bz_crumb_gen++;
	owner.bz_crumbs = [];
	if ( IsDefined( owner.origin ) )
	{
		owner.bz_last_sample = owner.origin;
		bz_companions_push_crumb( owner, owner.origin );
	}
}

bz_companions_push_crumb( owner, pos )
{
	owner.bz_crumb_seq++;
	crumb = SpawnStruct();
	crumb.pos = pos;
	crumb.seq = owner.bz_crumb_seq;
	owner.bz_crumbs[owner.bz_crumbs.size] = crumb;

	max_crumbs = bz_companions_get_crumb_max();
	if ( owner.bz_crumbs.size > max_crumbs )
	{
		trimmed = [];
		start = owner.bz_crumbs.size - max_crumbs;
		for ( i = start; i < owner.bz_crumbs.size; i++ )
		{
			trimmed[trimmed.size] = owner.bz_crumbs[i];
		}
		owner.bz_crumbs = trimmed;
	}
}

bz_companions_get_crumb_gen( owner )
{
	if ( !IsDefined( owner ) || !IsDefined( owner.bz_crumb_gen ) )
	{
		return 0;
	}
	return owner.bz_crumb_gen;
}

bz_companions_get_latest_crumb_seq( owner )
{
	if ( !IsDefined( owner ) || !IsDefined( owner.bz_crumbs ) || owner.bz_crumbs.size == 0 )
	{
		return 0;
	}
	return owner.bz_crumbs[owner.bz_crumbs.size - 1].seq;
}

bz_companions_find_crumb( owner, seq )
{
	if ( !IsDefined( owner.bz_crumbs ) )
	{
		return undefined;
	}
	for ( i = 0; i < owner.bz_crumbs.size; i++ )
	{
		if ( owner.bz_crumbs[i].seq == seq )
		{
			return owner.bz_crumbs[i];
		}
	}
	return undefined;
}

// Samples the owner's position: appends a crumb every crumb_step units on the ground,
// and starts a new trail generation when the owner jumps further than a walk (teleport).
bz_companions_sample_owner( owner )
{
	if ( !IsDefined( owner ) || !IsDefined( owner.origin ) )
	{
		return;
	}
	if ( !IsDefined( owner.bz_crumbs ) || owner.bz_crumbs.size == 0 )
	{
		bz_companions_reset_crumbs( owner );
		return;
	}
	// Teleports are detected as a horizontal jump between consecutive samples, so long
	// falls (vertical) or jumps (which only skip crumbs while airborne) never count.
	if ( !IsDefined( owner.bz_last_sample ) )
	{
		owner.bz_last_sample = owner.origin;
	}
	last_sample = owner.bz_last_sample;
	jump = Distance( ( last_sample[0], last_sample[1], 0 ), ( owner.origin[0], owner.origin[1], 0 ) );
	owner.bz_last_sample = owner.origin;
	// Always consume the portal marker so one warp never resets the trail twice.
	portal_hop = bz_companions_consume_portal_hop( owner );
	if ( jump > bz_companions_get_teleport_jump() || portal_hop )
	{
		bz_companions_reset_crumbs( owner );
		return;
	}
	last = owner.bz_crumbs[owner.bz_crumbs.size - 1].pos;
	if ( Distance( last, owner.origin ) >= bz_companions_get_crumb_step() && owner IsOnGround() )
	{
		bz_companions_push_crumb( owner, owner.origin );
	}
}

// True once per successful Portal Grenade warp of the owner, whatever its distance. The portal
// sets a 1500ms re-warp lock on a warp (and only a 750ms one for a point-blank throw).
bz_companions_consume_portal_hop( owner )
{
	if ( !IsDefined( owner.bz_portal_warp_lock_until ) )
	{
		return false;
	}
	lock_until = owner.bz_portal_warp_lock_until;
	if ( IsDefined( owner.bz_companion_portal_seen ) && owner.bz_companion_portal_seen == lock_until )
	{
		return false;
	}
	owner.bz_companion_portal_seen = lock_until;
	return ( lock_until - GetTime() ) > 1000;
}

// ---------------------------------------------------------------------------
// Follow
// ---------------------------------------------------------------------------

// Floor-snapped spot near the owner that the owner can see, or undefined.
bz_companions_try_spot( owner, cand )
{
	eye = owner.origin + ( 0, 0, 48 );
	if ( !BulletTracePassed( eye, cand + ( 0, 0, 48 ), false, owner ) )
	{
		return undefined;
	}
	trace = BulletTrace( cand + ( 0, 0, 48 ), cand - ( 0, 0, 96 ), false, owner );
	if ( !IsDefined( trace ) || !IsDefined( trace["fraction"] ) || trace["fraction"] >= 1.0 )
	{
		return undefined;
	}
	pos = trace["position"];
	// Never pick a ledge drop or a shelf well above the owner.
	dz = pos[2] - owner.origin[2];
	if ( dz > 40 || dz < -40 )
	{
		return undefined;
	}
	return pos;
}

// Tries behind, beside, then in front of the owner (slot-staggered) before falling back
// to the owner's own position, so a Companion never warps into a wall or into the camera.
bz_companions_get_warp_pos( owner, slot )
{
	base = owner.origin;
	yaw = 0;
	if ( IsDefined( owner.angles ) )
	{
		yaw = owner.angles[1];
	}
	fwd = AnglesToForward( ( 0, yaw, 0 ) );
	right = AnglesToRight( ( 0, yaw, 0 ) );
	side = 36;
	if ( slot % 2 == 1 )
	{
		side = -36;
	}
	back = 56 + ( Int( slot / 2 ) * 40 );

	offsets = [];
	offsets[0] = ( 0 - back, side, 0 );
	offsets[1] = ( 0 - back, 0 - side, 0 );
	offsets[2] = ( 0, side * 2, 0 );
	offsets[3] = ( 0, 0 - ( side * 2 ), 0 );
	offsets[4] = ( back, side, 0 );
	offsets[5] = ( back, 0 - side, 0 );
	for ( i = 0; i < offsets.size; i++ )
	{
		o = offsets[i];
		cand = base + ( fwd[0] * o[0], fwd[1] * o[0], 0 ) + ( right[0] * o[1], right[1] * o[1], 0 );
		pos = bz_companions_try_spot( owner, cand );
		if ( IsDefined( pos ) )
		{
			return pos;
		}
	}
	// No open spot: the owner's own position, on the floor below an airborne owner.
	ground = BulletTrace( base + ( 0, 0, 48 ), base - ( 0, 0, 512 ), false, owner );
	if ( IsDefined( ground ) && IsDefined( ground["fraction"] ) && ground["fraction"] < 1.0 && IsDefined( ground["position"] ) )
	{
		return ground["position"];
	}
	return base;
}

bz_companions_warp( comp, reason )
{
	owner = comp.bz_owner;
	pos = bz_companions_get_warp_pos( owner, comp.bz_slot );
	comp.origin = pos;
	comp.bz_target = undefined;
	comp.bz_react_ms = undefined;
	comp.bz_crumb_gen = bz_companions_get_crumb_gen( owner );
	comp.bz_next_crumb_seq = bz_companions_get_latest_crumb_seq( owner );
	comp.bz_warps++;

	fields = [];
	fields[0] = bz_log_kv( "id", comp.bz_companion_id );
	fields[1] = bz_log_kv( "reason", reason );
	fields[2] = bz_log_kv( "dist", Int( Distance( pos, owner.origin ) ) );
	bz_log_emit( "COMPANION_WARP", bz_log_join( fields ) );
}

// One follow step (dt seconds). Returns "warp", "move", or "hold".
bz_companions_tick_follow( comp, dt )
{
	owner = comp.bz_owner;
	if ( comp.bz_down || !IsDefined( owner ) || !IsDefined( owner.origin ) )
	{
		return "hold";
	}

	if ( comp.bz_crumb_gen != bz_companions_get_crumb_gen( owner ) )
	{
		bz_companions_warp( comp, "teleport" );
		return "warp";
	}
	if ( Distance( comp.origin, owner.origin ) > bz_companions_get_strand_distance() )
	{
		bz_companions_warp( comp, "stranded" );
		return "warp";
	}

	latest = bz_companions_get_latest_crumb_seq( owner );
	goal_seq = latest - ( ( comp.bz_slot + 1 ) * bz_companions_get_follow_spacing() );
	if ( comp.bz_next_crumb_seq > goal_seq )
	{
		return "hold";
	}

	crumb = bz_companions_find_crumb( owner, comp.bz_next_crumb_seq );
	if ( !IsDefined( crumb ) )
	{
		// Fell behind the trimmed trail: resume from the oldest remembered crumb.
		if ( !IsDefined( owner.bz_crumbs ) || owner.bz_crumbs.size == 0 )
		{
			return "hold";
		}
		crumb = owner.bz_crumbs[0];
		comp.bz_next_crumb_seq = crumb.seq;
	}

	speed = bz_companions_get_move_speed();
	if ( goal_seq - comp.bz_next_crumb_seq > 4 )
	{
		speed = bz_companions_get_catchup_speed();
	}
	step = speed * dt;
	dist = Distance( comp.origin, crumb.pos );
	dest = crumb.pos;
	if ( dist > step && dist > 0 )
	{
		frac = step / dist;
		dest = comp.origin + ( ( crumb.pos - comp.origin ) * frac );
	}
	else
	{
		comp.bz_next_crumb_seq++;
	}

	ground = BulletTrace( dest + ( 0, 0, 48 ), dest - ( 0, 0, 96 ), false, comp );
	if ( IsDefined( ground ) && IsDefined( ground["fraction"] ) && ground["fraction"] < 1.0 && IsDefined( ground["position"] ) )
	{
		// Follow a stair tread, but reject an overhead landing or a drop
		// through the gap between steps. The trail already carries height.
		floor_pos = ground["position"];
		if ( Abs( floor_pos[2] - dest[2] ) <= 18 )
		{
			dest = floor_pos;
		}
	}

	if ( IsDefined( comp.bz_aim_until ) && GetTime() < comp.bz_aim_until && bz_companions_target_is_eligible( comp.bz_target ) &&
		bz_companions_order_allows( bz_companions_get_order( owner ), comp.bz_target ) )
	{
		bz_companions_face( comp, comp.bz_target.origin );
	}
	else
	{
		bz_companions_turn_follow( comp, dest, dt );
	}
	// Match the final planted step to the actual ground covered. Mid-trail
	// crumbs often truncate a tick too, but changing pace there restarts the legs.
	landing = comp.bz_next_crumb_seq > goal_seq;
	if ( landing && dist < step * 0.85 )
	{
		speed = dist / dt;
		if ( speed < 100 )
		{
			speed = 100;
		}
	}
	bz_companions_stride( comp, dest, speed );
	// Ease only the ends of a run. Braking at every breadcrumb causes
	// a visible hitch even on straight ground.
	accel = 0;
	brake = 0;
	// Ease onto a higher tread and take weight on a descending step.
	// Each ramp is at most half a tick, including one-step starts and stops.
	rise = dest[2] - comp.origin[2];
	if ( comp.bz_anim_state != "run" || rise > 3 )
	{
		accel = dt * 0.5;
	}
	if ( landing || rise < -3 )
	{
		brake = dt * 0.5;
	}
	comp MoveTo( dest, dt, accel, brake );
	return "move";
}

// Turn into a corner along the shortest arc. Only following uses this
// limit. Facing an active target stays independent of the travel direction.
bz_companions_turn_follow( comp, dest, dt )
{
	delta = dest - comp.origin;
	if ( delta[0] * delta[0] + delta[1] * delta[1] < 1 )
	{
		return;
	}
	heading = VectorToAngles( ( delta[0], delta[1], 0 ) );
	yaw = comp.angles[1];
	change = heading[1] - yaw;
	if ( change > 180 )
	{
		change -= 360;
	}
	else if ( change < -180 )
	{
		change += 360;
	}
	// Slow the last part of a corner without chasing tiny heading errors.
	limit = 360 * dt;
	if ( Abs( change ) < 60 && Abs( change ) > 24 )
	{
		limit = Abs( change ) * 6 * dt;
	}
	if ( Abs( change ) <= limit )
	{
		yaw = heading[1];
	}
	else if ( change > 0 )
	{
		yaw += limit;
	}
	else
	{
		yaw -= limit;
	}
	comp.angles = ( 0, yaw, 0 );
}

// Resolve motion in the body's horizontal frame. Give the current axis a
// small advantage near diagonals so successive crumbs don't alternate legs.
bz_companions_stride( comp, dest, speed )
{
	delta = dest - comp.origin;
	fwd = AnglesToForward( comp.angles );
	along = fwd[0] * delta[0] + fwd[1] * delta[1];
	left = fwd[0] * delta[1] - fwd[1] * delta[0];
	bias = 1.0;
	if ( IsDefined( comp.bz_stride ) )
	{
		bias = 1.20;
		if ( comp.bz_stride == "run_left" || comp.bz_stride == "run_right" )
		{
			bias = 0.83;
		}
	}

	// Root displacement per loop at 30 fps: left 263/43, right 295/47,
	// back 343/56, forward 114.5/19. The last step can use a reduced rate.
	if ( Abs( left ) > Abs( along ) * bias )
	{
		comp.bz_stride = "run_right";
		comp.bz_run_rate = speed / 188.0;
		if ( left > 0 )
		{
			comp.bz_stride = "run_left";
			comp.bz_run_rate = speed / 184.0;
		}
	}
	else if ( along < 0 )
	{
		comp.bz_stride = "run_back";
		comp.bz_run_rate = speed / 184.0;
	}
	else
	{
		comp.bz_stride = "run";
		comp.bz_run_rate = speed / 181.0;
	}
}

bz_companions_face( comp, target_pos )
{
	delta = target_pos - comp.origin;
	if ( ( delta[0] * delta[0] ) + ( delta[1] * delta[1] ) < 1 )
	{
		return;
	}
	ang = VectorToAngles( ( delta[0], delta[1], 0 ) );
	comp.angles = ( 0, ang[1], 0 );
}

// ---------------------------------------------------------------------------
// Combat
// ---------------------------------------------------------------------------

bz_companions_get_chest( comp )
{
	return comp.origin + ( 0, 0, 52 );
}

// Only use a gun point that can be reached from the body without crossing cover and can
// see the aim point. Check back toward the chest too: a trace can leave a solid it starts in.
bz_companions_muzzle_clear( comp, chest, muzzle, aim )
{
	// The stock MG42 reaches 53u from chest height during its firing animation.
	limit = 48;
	if ( comp.bz_tier == 2 )
	{
		limit = 56;
	}
	dist = Distance( muzzle, chest );
	return dist <= limit && dist < Distance( aim, chest ) && VectorDot( muzzle - chest, aim - chest ) > 0 &&
		bz_companions_line_clear( chest, muzzle, comp ) && bz_companions_line_clear( muzzle, chest, comp ) &&
		bz_companions_line_clear( muzzle, aim, comp );
}

// The weapon is attached to the right hand. Prefer its world-model muzzle tag;
// the hand and a short extension along the aim line also work for tagless guns.
bz_companions_get_muzzle( comp, chest, aim )
{
	shot = SpawnStruct();
	shot.origin = chest;
	shot.source = "chest";
	if ( !IsDefined( comp.bz_weapon_model ) )
	{
		return shot;
	}
	if ( comp.bz_weapon_has_muzzle )
	{
		muzzle = comp GetTagOrigin( "tag_flash" );
		if ( !bz_companions_muzzle_clear( comp, chest, muzzle, aim ) )
		{
			return undefined;
		}
		shot.origin = muzzle;
		shot.source = "tag_flash";
		return shot;
	}
	hand = comp GetTagOrigin( "tag_weapon_right" );
	if ( IsDefined( hand ) )
	{
		muzzle = hand + VectorNormalize( aim - hand ) * 18;
		if ( bz_companions_muzzle_clear( comp, chest, muzzle, aim ) )
		{
			shot.origin = muzzle;
			shot.source = "tag_weapon_right";
		}
	}
	return shot;
}

// All current Companion bullets have medium or large penetration. Include the lane just
// beyond the aimed-at zombie. The crawler's low body is covered by two overlapping spheres.
bz_companions_crawler_in_shot_path( muzzle, aim )
{
	direction = VectorNormalize( aim - muzzle );
	length = Distance( muzzle, aim ) + 64;
	zombies = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; IsDefined( zombies ) && i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( !bz_companions_target_is_eligible( z ) || bz_companions_order_allows( "spare_crawlers", z ) )
		{
			continue;
		}
		for ( height = 8; height <= 28; height += 20 )
		{
			centre = z.origin + ( 0, 0, height );
			along = VectorDot( centre - muzzle, direction );
			if ( along < 0 )
			{
				along = 0;
			}
			else if ( along > length )
			{
				along = length;
			}
			if ( Distance( centre, muzzle + direction * along ) <= 20 )
			{
				return true;
			}
		}
	}
	return false;
}

bz_companions_get_aim_point( target )
{
	// Hellhounds and crawlers (legs gibbed off) are low: a chest-height shot passes over them.
	if ( bz_is_dog_entity( target ) || ( IsDefined( target.has_legs ) && !target.has_legs ) )
	{
		return target.origin + ( 0, 0, 20 );
	}
	// A standing zombie's animated lower spine (#399): origin + 44 leaves the body of a zombie that sways,
	// flinches or lunges, and live a Rifle round aimed there hit nothing or an arm held across the chest.
	spine = target GetTagOrigin( "J_SpineLower" );
	if ( IsDefined( spine ) )
	{
		return spine;
	}
	return target.origin + ( 0, 0, 44 );
}

// A shot that hits (#396) lands up to `spread` units above or below the aim point, and a third of that across the
// shot: live on Verruckt (#396), a full `spread` across put Rifle rounds into the zombie's raised arms for part damage.
// On a standing zombie the rise follows its spine and stays on the torso (#399): at most half way up to J_SpineUpper
// or down to J_MainRoot, so a shot that is not a miss never passes over, under or beside the body.
bz_companions_get_spread_aim( chest, centre, spread, target )
{
	if ( spread <= 0 )
	{
		return centre;
	}
	across = Int( spread / 3 );
	side = bz_companions_get_side( chest, centre );
	return centre + side * RandomIntRange( 0 - across, across + 1 ) + bz_companions_get_spread_rise( target, centre, RandomIntRange( 0 - spread, spread + 1 ) );
}

// `rise` units up (or down, when negative) from the aim point `centre` on `target`: straight up, or along its spine.
bz_companions_get_spread_rise( target, centre, rise )
{
	if ( rise == 0 || !IsDefined( target ) || bz_is_dog_entity( target ) || ( IsDefined( target.has_legs ) && !target.has_legs ) )
	{
		return ( 0, 0, rise );
	}
	tag = "J_SpineUpper";
	if ( rise < 0 )
	{
		tag = "J_MainRoot";
	}
	joint = target GetTagOrigin( tag );
	if ( !IsDefined( joint ) || Distance( joint, centre ) < 1 )
	{
		return ( 0, 0, rise );
	}
	reach = Distance( joint, centre ) / 2;
	if ( Abs( rise ) < reach )
	{
		reach = Abs( rise );
	}
	return VectorNormalize( joint - centre ) * reach;
}

// The level unit vector across a shot from `from` to `to` (+x for a shot straight down).
bz_companions_get_side( from, to )
{
	if ( Distance( ( from[0], from[1], 0 ), ( to[0], to[1], 0 ) ) < 1 )
	{
		return ( 1, 0, 0 );
	}
	flat = VectorNormalize( ( to[0] - from[0], to[1] - from[1], 0 ) );
	return ( 0 - flat[1], flat[0], 0 );
}

// Where a missed shot (#396) is aimed: beside the target (a random side first, then the other) or over its head,
// on the first lane that is clear of walls and passes clear of every zombie, the target included. Undefined
// when none is: the shot is held, so a miss never hurts anything and credits nothing. A `dud` (fired without a
// round, #399) needs only a lane clear of walls.
bz_companions_get_miss_aim( comp, chest, centre, target, dud )
{
	offset = bz_companions_get_miss_offset();
	side = bz_companions_get_side( chest, centre );
	if ( RandomInt( 2 ) == 0 )
	{
		side = ( 0, 0, 0 ) - side;
	}
	cands = [];
	cands[0] = centre + side * offset;
	cands[1] = centre - side * offset;
	cands[2] = ( centre[0], centre[1], target.origin[2] + 72 + offset );
	for ( i = 0; i < cands.size; i++ )
	{
		if ( ( dud || bz_companions_miss_lane_clear( chest, cands[i] ) ) && bz_companions_line_clear( chest, cands[i], comp ) )
		{
			return cands[i];
		}
	}
	return undefined;
}

// True when a bullet from `from` through `to`, and bz_companions_get_miss_overrun() past it, passes no live
// zombie or Hellhound within bz_companions_get_miss_clearance(): each is a column sampled from 12u to 72u.
bz_companions_miss_lane_clear( from, to )
{
	direction = VectorNormalize( to - from );
	length = Distance( from, to ) + bz_companions_get_miss_overrun();
	clearance = bz_companions_get_miss_clearance();
	zombies = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; IsDefined( zombies ) && i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) )
		{
			continue;
		}
		for ( height = 12; height <= 72; height += 20 )
		{
			point = z.origin + ( 0, 0, height );
			along = VectorDot( point - from, direction );
			if ( along < 0 )
			{
				along = 0;
			}
			else if ( along > length )
			{
				along = length;
			}
			if ( Distance( point, from + direction * along ) < clearance )
			{
				return false;
			}
		}
	}
	return true;
}

// A missed Wonder bolt (#396) bursts where its line first strikes the world, as the Ray Gun's own would.
bz_companions_play_miss_impact( comp, muzzle, aim )
{
	profile = comp.bz_fire_profile;
	if ( !IsDefined( profile.impact_fx ) )
	{
		return;
	}
	far = muzzle + VectorNormalize( aim - muzzle ) * 2048;
	trace = BulletTrace( muzzle, far, false, comp );
	if ( !IsDefined( trace ) || !IsDefined( trace["position"] ) || !IsDefined( trace["fraction"] ) || trace["fraction"] >= 1 )
	{
		return;
	}
	bz_companions_play_fx( profile.impact_fx, trace["position"], ( 0, 0, 1 ) );
	PlaySoundAtPosition( profile.impact_sound, trace["position"] );
}

// Companions pay no points (#397, Base Zombies ADR-0002 and ADR-0015). A Companion's MagicBullet and impact
// DoDamage keep its owner as the attacker, so kill credit, Power-up drops, Insta-Kill and an Elite's burst still
// work, and stock awards that owner the hit and kill points. Each blow is bracketed instead: while
// owner.bz_companion_blow is set, maps\_bz_hooks::bz_points_modify pays the owner nothing for a hit or a kill and
// counts what it muted. A hit or kill the blow dealt that stock reports only after it returns (a death animscript
// runs on the zombie's own think) is left as a debt, which the owner's next award of that kind within
// bz_companions_get_debt_ms() pays off instead. Field reads only: no cross-file reference.
bz_companions_blow_begin( owner )
{
	if ( !IsDefined( owner ) )
	{
		return;
	}
	owner.bz_companion_blow = true;
	owner.bz_companion_blow_hits = 0;
	owner.bz_companion_blow_kills = 0;
}

// Ends the blow that dealt `hits` stock hit awards and `kills` kills. Returns the awards left as a debt.
bz_companions_blow_end( owner, hits, kills )
{
	if ( !IsDefined( owner ) )
	{
		return 0;
	}
	owner.bz_companion_blow = false;
	debt_hits = hits - owner.bz_companion_blow_hits;
	debt_kills = kills - owner.bz_companion_blow_kills;
	if ( debt_hits < 0 )
	{
		debt_hits = 0;
	}
	if ( debt_kills < 0 )
	{
		debt_kills = 0;
	}
	if ( debt_hits + debt_kills > 0 )
	{
		// Preserve each blow's deadline. Rapid fire must not keep old awards muted.
		now = GetTime();
		pending = [];
		for ( i = 0; IsDefined( owner.bz_companion_debts ) && i < owner.bz_companion_debts.size; i++ )
		{
			prev = owner.bz_companion_debts[i];
			if ( now <= prev.expires && ( prev.hits > 0 || prev.kills > 0 ) )
			{
				pending[pending.size] = prev;
			}
		}
		debt = SpawnStruct();
		debt.hits = debt_hits;
		debt.kills = debt_kills;
		debt.expires = now + bz_companions_get_debt_ms();
		pending[pending.size] = debt;
		owner.bz_companion_debts = pending;
	}
	return debt_hits + debt_kills;
}

// Every live zombie's health before a Companion's bullet. The round can stop in a zombie in front of the target
// or pass through it into one behind, and stock pays the owner for those hits and kills too (#397, #399).
bz_companions_health_snapshot()
{
	snapshot = SpawnStruct();
	snapshot.zombies = GetAiSpeciesArray( "axis", "all" );
	snapshot.health = [];
	for ( i = 0; IsDefined( snapshot.zombies ) && i < snapshot.zombies.size; i++ )
	{
		snapshot.health[i] = bz_companions_get_health( snapshot.zombies[i] );
	}
	return snapshot;
}

// The stock hit and kill awards a bullet dealt since `snapshot`: one hit for each zombie that lost health, and a
// kill (stamped for the Elite bounty rule) for each that died.
bz_companions_blow_tally( snapshot )
{
	tally = SpawnStruct();
	tally.hits = 0;
	tally.kills = 0;
	for ( i = 0; IsDefined( snapshot.zombies ) && i < snapshot.zombies.size; i++ )
	{
		before = snapshot.health[i];
		if ( before <= 0 )
		{
			continue;
		}
		z = snapshot.zombies[i];
		after = bz_companions_get_health( z );
		if ( after < before )
		{
			tally.hits++;
			if ( after <= 0 )
			{
				tally.kills++;
				bz_companions_stamp_kill( z );
			}
		}
	}
	return tally;
}

// Marks a zombie a Companion killed, for the Elite bounty rule (_bz_variants reads it in the death frame).
bz_companions_stamp_kill( z )
{
	if ( IsDefined( z ) )
	{
		z.bz_companion_kill_ms = GetTime();
	}
}

// True when bullets get from `from` to `to`. BulletTracePassed() also stops at things they pass: a dropped
// power-up, which lies about 41u up where a zombie stands, and a fresh corpse (measured live, #115).
// Both ways, because a trace that starts inside a wall, board or door leaves it unhindered (also measured live).
// Sight too: the walk's steps can jump a thin board with a corpse against each side, and sight passes corpses.
bz_companions_line_clear( from, to, ignore )
{
	if ( BulletTracePassed( from, to, false, ignore ) )
	{
		return true;
	}
	if ( !SightTracePassed( from, to, false, ignore ) )
	{
		return false;
	}
	return bz_companions_walk_line( from, to, ignore ) && bz_companions_walk_line( to, from, ignore );
}

// Follows the line past everything bullets pass. A trace ignores one entity, so each step starts 8u beyond the
// last hit: from the hit itself, two corpses that overlap would stop it in turn for ever.
bz_companions_walk_line( from, to, ignore )
{
	start = from;
	skip = ignore;
	for ( i = 0; i < 8; i++ )
	{
		tr = BulletTrace( start, to, false, skip );
		if ( !IsDefined( tr ) || !IsDefined( tr["fraction"] ) )
		{
			return false;
		}
		if ( tr["fraction"] >= 1.0 )
		{
			return true;
		}
		if ( !bz_companions_is_bullet_transparent( tr["entity"] ) || !IsDefined( tr["position"] ) )
		{
			return false;
		}
		// The next step would start past the end and trace back into whatever is behind it.
		if ( Distance( tr["position"], to ) <= 8 )
		{
			return true;
		}
		step = VectorNormalize( to - from );
		start = tr["position"] + ( step[0] * 8, step[1] * 8, step[2] * 8 );
		skip = tr["entity"];
	}
	return false;
}

bz_companions_is_bullet_transparent( ent )
{
	if ( !IsDefined( ent ) )
	{
		return false;
	}
	if ( IsDefined( ent.powerup_name ) )
	{
		return true;
	}
	return IsDefined( ent.classname ) && IsSubStr( ent.classname, "actor" ) && !IsAlive( ent );
}

// Self-test: the kills stock has credited `p` with (_zombiemode_score counts them before it pays the points).
bz_companions_selftest_kill_count( p )
{
	if ( !IsDefined( p.kill_tracker ) )
	{
		return 0;
	}
	return Int( p.kill_tracker );
}

// Self-test staging: ForceTeleports the first live zombie to pos, facing look_at. Returns true if one moved.
bz_companions_selftest_stage_zombie( pos, look_at )
{
	zombies = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; IsDefined( zombies ) && i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( IsDefined( z ) && IsAlive( z ) )
		{
			ang = VectorToAngles( look_at - pos );
			z ForceTeleport( pos, ( 0, ang[1], 0 ) );
			bz_log_emit( "COMPANION_SELFTEST_STAGE", "x=" + Int( pos[0] ) + ";y=" + Int( pos[1] ) + ";z=" + Int( pos[2] ) );
			return true;
		}
	}
	return false;
}

// Self-test diagnostic when no Companion fired: zombie count, nearest zombie to a Companion,
// and how many were in range with a clear trace.
bz_companions_selftest_combat_diag( p, waited )
{
	zombies = GetAiSpeciesArray( "axis", "all" );
	alive = 0;
	nearest = -1;
	clear = 0;
	for ( i = 0; IsDefined( zombies ) && i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( !IsDefined( z ) || !IsAlive( z ) )
		{
			continue;
		}
		alive++;
		for ( ci = 0; ci < level.bz_companions.size; ci++ )
		{
			c = level.bz_companions[ci];
			d = Int( Distance( c.origin, z.origin ) );
			if ( nearest < 0 || d < nearest )
			{
				nearest = d;
			}
			if ( d <= bz_companions_get_engage_range() && bz_companions_line_clear( bz_companions_get_chest( c ), bz_companions_get_aim_point( z ), c ) )
			{
				clear++;
			}
		}
	}
	fields = [];
	fields[0] = bz_log_kv( "waited", Int( waited ) );
	fields[1] = bz_log_kv( "zombies", alive );
	fields[2] = bz_log_kv( "nearest", nearest );
	fields[3] = bz_log_kv( "clear", clear );
	fields[4] = bz_log_kv( "player", Int( p.origin[0] ) + " " + Int( p.origin[1] ) + " " + Int( p.origin[2] ) );
	bz_log_emit( "COMPANION_COMBAT_DIAG", bz_log_join( fields ) );
}

// Candidate eligibility applies to both newly scanned zombies and the retained target.
bz_companions_target_is_eligible( z )
{
	// Hellhounds still spawning are hidden and cannot be hurt.
	return IsDefined( z ) && IsAlive( z ) && IsDefined( z.origin ) && !bz_is_spawning_dog( z );
}

bz_companions_find_target( comp )
{
	zombies = GetAiSpeciesArray( "axis", "all" );
	best = undefined;
	best_dist = bz_companions_get_engage_range();
	chest = bz_companions_get_chest( comp );
	order = bz_companions_get_order( comp.bz_owner );
	current = comp.bz_target;
	if ( bz_companions_target_is_eligible( current ) && bz_companions_order_allows( order, current ) )
	{
		d = Distance( comp.origin, current.origin );
		if ( d <= best_dist && bz_companions_line_clear( chest, bz_companions_get_aim_point( current ), comp ) )
		{
			best = current;
			best_dist = 0.65 * d;
		}
	}
	for ( i = 0; IsDefined( zombies ) && i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( !bz_companions_target_is_eligible( z ) )
		{
			continue;
		}
		if ( !bz_companions_order_allows( order, z ) )
		{
			continue;
		}
		d = Distance( comp.origin, z.origin );
		if ( d > best_dist || !bz_companions_line_clear( chest, bz_companions_get_aim_point( z ), comp ) )
		{
			continue;
		}
		best = z;
		best_dist = d;
	}
	return best;
}

// Remaining health that counts as alive: 0 once dead or gone.
bz_companions_get_health( target )
{
	if ( !IsDefined( target ) || !IsAlive( target ) || !IsDefined( target.health ) )
	{
		return 0;
	}
	return Int( target.health );
}

// Logs the first confirmed damage of each held weapon and source ("bullet" or "impact"). Only called
// with health a zombie really lost.
bz_companions_log_hit( comp, src, dealt, zombies, killed )
{
	if ( !IsDefined( comp.bz_hit_logged ) )
	{
		comp.bz_hit_logged = [];
	}
	key = comp.bz_weapon + ":" + src;
	if ( IsDefined( comp.bz_hit_logged[key] ) )
	{
		return;
	}
	comp.bz_hit_logged[key] = true;
	fields = [];
	fields[0] = bz_log_kv( "id", comp.bz_companion_id );
	fields[1] = bz_log_kv( "owner", bz_get_player_label( comp.bz_owner ) );
	fields[2] = bz_log_kv( "src", src );
	fields[3] = bz_log_kv( "weapon", comp.bz_fire_weapon );
	fields[4] = bz_log_kv( "held", comp.bz_weapon );
	fields[5] = bz_log_kv( "dmg", dealt );
	fields[6] = bz_log_kv( "zombies", zombies );
	fields[7] = bz_log_kv( "killed", killed );
	bz_log_emit( "COMPANION_HIT", bz_log_join( fields ) );
}

// Compares the target's health around a bullet, which the engine applies at once. A long run of shots
// that hurt nothing is logged, so a weapon that stops working shows up.
bz_companions_note_bullet( comp, target, health_before, health_after )
{
	if ( health_after < health_before )
	{
		comp.bz_bullet_hits++;
		comp.bz_miss_streak = 0;
		bz_companions_log_hit( comp, "bullet", health_before - health_after, 1, bz_bool_int( health_after <= 0 ) );
		return health_before - health_after;
	}
	comp.bz_miss_streak++;
	if ( comp.bz_miss_streak == bz_companions_get_miss_streak() )
	{
		fields = [];
		fields[0] = bz_log_kv( "id", comp.bz_companion_id );
		fields[1] = bz_log_kv( "weapon", comp.bz_fire_weapon );
		fields[2] = bz_log_kv( "held", comp.bz_weapon );
		fields[3] = bz_log_kv( "shots", comp.bz_miss_streak );
		bz_log_emit( "COMPANION_NO_HIT", bz_log_join( fields ) );
	}
	return 0;
}

// Scripted owner-credited damage, marked as scripted like every other Base Zombies source so the owner's
// hit points and damage bonuses are not applied to it. Returns the health the zombie really lost.
bz_companions_impact_damage( zombie, damage, point, owner )
{
	before = bz_companions_get_health( zombie );
	zombie.bz_in_damage_dispatch = true;
	zombie.bz_in_damage_dispatch_fallback = false;
	zombie.bz_damage_dispatch_time = GetTime();
	zombie DoDamage( damage, point, owner );
	after = bz_companions_get_health( zombie );
	if ( after == before )
	{
		// The weapon the owner holds can scale DoDamage to zero (Flamethrower, Wunderwaffe).
		zombie.bz_in_damage_dispatch = true;
		zombie.bz_in_damage_dispatch_fallback = true;
		zombie.bz_damage_dispatch_time = GetTime();
		zombie.bz_damage_dispatch_attacker = owner;
		zombie DoDamage( damage, point, owner, undefined, "riflebullet" );
		after = bz_companions_get_health( zombie );
	}
	return before - after;
}

// Resolves the Wonder shot of an earlier tick: the target, then up to six visible zombies around the
// impact. Wait the original 100ms so the engine has run the bullet hit callback first.
bz_companions_tick_impact( comp, now_ms )
{
	if ( !IsDefined( comp.bz_impact_ms ) || now_ms - comp.bz_impact_ms < 100 )
	{
		return;
	}
	age = now_ms - comp.bz_impact_ms;
	target = comp.bz_impact_target;
	point = comp.bz_impact_point;
	owner = comp.bz_owner;
	comp.bz_impact_ms = undefined;
	comp.bz_impact_target = undefined;
	if ( !IsDefined( owner ) || age > bz_companions_get_impact_expiry_ms() )
	{
		return;
	}
	profile = comp.bz_fire_profile;
	if ( IsDefined( profile.impact_fx ) )
	{
		// The Ray Gun's own impact burst and sound where the scripted damage lands (#390).
		bz_companions_play_fx( profile.impact_fx, point, ( 0, 0, 1 ) );
		PlaySoundAtPosition( profile.impact_sound, point );
	}

	zombies = GetAiSpeciesArray( "axis", "all" );
	order = bz_companions_get_order( owner );
	dealt = 0;
	hurt = 0;
	killed = 0;
	splashed = 0;
	direct_damage = 0;
	// Scripted damage pays no hit points already; its kills pay nothing either (#397).
	bz_companions_blow_begin( owner );
	for ( i = 0; IsDefined( zombies ) && i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) || bz_is_spawning_dog( z ) )
		{
			continue;
		}
		if ( !bz_companions_order_allows( order, z ) )
		{
			continue;
		}
		damage = comp.bz_impact_damage;
		if ( !IsDefined( target ) || z != target )
		{
			if ( splashed >= bz_companions_get_splash_max() || Distance( z.origin, comp.bz_impact_origin ) > comp.bz_splash_radius )
			{
				continue;
			}
			if ( !bz_companions_line_clear( point, bz_companions_get_aim_point( z ), comp ) )
			{
				continue;
			}
			splashed++;
			damage = comp.bz_splash_damage;
		}
		lost = bz_companions_impact_damage( z, damage, point, owner );
		if ( IsDefined( target ) && z == target )
		{
			direct_damage = lost;
		}
		if ( lost > 0 )
		{
			dealt = dealt + lost;
			hurt++;
			if ( bz_companions_get_health( z ) <= 0 )
			{
				killed++;
				comp.bz_kills++;
				bz_companions_stamp_kill( z );
			}
		}
	}
	debt = bz_companions_blow_end( owner, 0, killed );
	if ( hurt > 0 )
	{
		bz_companions_log_hit( comp, "impact", dealt, hurt, killed );
	}
	if ( level.bz_companion_fire_log )
	{
		bz_log_emit( "COMPANION_IMPACT", "id=" + comp.bz_companion_id + ";ms=" + ( now_ms - age ) + ";direct_dmg=" + direct_damage + ";killed=" + killed + ";debt=" + debt );
	}
}

// An upgrade or redeploy starts with a full weapon and a fresh target reaction.
bz_companions_reset_combat( comp )
{
	comp.bz_target = undefined;
	comp.bz_react_ms = undefined;
	comp.bz_scan_ms = 0;
	comp.bz_next_fire_ms = 0;
	comp.bz_burst_left = 0;
	comp.bz_bursts_until_rest = RandomInt( 4 );
	comp.bz_reload_until = 0;
	comp.bz_impact_ms = undefined;
	comp.bz_impact_target = undefined;
	comp.bz_shot_miss = undefined;
	comp.bz_miss_held_ms = undefined;
}

// Cadence rounds to the engine's 50ms server frame. Burst lengths and gap jitter are
// sampled independently per Companion. Only time spent firing consumes the clip/burst.
bz_companions_advance_fire( comp, now_ms )
{
	profile = comp.bz_fire_profile;
	if ( comp.bz_burst_left == 0 )
	{
		comp.bz_burst_left = RandomIntRange( profile.burst_min, profile.burst_max + 1 );
		comp.bz_burst_pause_ms = profile.pause_ms + ( comp.bz_burst_left - profile.burst_min ) * profile.pause_per_round_ms;
	}
	comp.bz_burst_left--;
	if ( comp.bz_burst_left > 0 )
	{
		gap = profile.shot_ms;
		jitter = profile.shot_jitter_ticks;
	}
	else
	{
		gap = comp.bz_burst_pause_ms;
		jitter = profile.pause_jitter_ticks;
		if ( profile.long_pause_ms > 0 )
		{
			if ( comp.bz_bursts_until_rest == 0 )
			{
				gap = gap + profile.long_pause_ms;
				comp.bz_bursts_until_rest = 4;
			}
			comp.bz_bursts_until_rest--;
		}
	}
	comp.bz_next_fire_ms = now_ms + gap + 50 * RandomIntRange( 0 - jitter, jitter + 1 );
}

// All firing runs through this synchronous step, including every round of a burst.
// Owner firing orders can gate the step here and candidate eligibility above.
bz_companions_tick_combat( comp, now_ms )
{
	order = bz_companions_get_order( comp.bz_owner );
	if ( order == "hold_fire" )
	{
		// Hold Fire drops the target and any pending Wonder impact, so nothing lands after the order.
		comp.bz_target = undefined;
		comp.bz_react_ms = undefined;
		comp.bz_aim_until = 0;
		comp.bz_impact_ms = undefined;
		comp.bz_impact_target = undefined;
		return undefined;
	}
	if ( comp.bz_down || bz_companions_owner_is_out( comp.bz_owner ) || maps\_bz_test_seam::bz_test_companion_silent( comp ) )
	{
		comp.bz_target = undefined;
		comp.bz_react_ms = undefined;
		return undefined;
	}
	bz_companions_tick_impact( comp, now_ms );
	current = comp.bz_target;
	due = now_ms >= comp.bz_next_fire_ms;
	if ( !due && bz_companions_target_is_eligible( current ) && bz_companions_order_allows( order, current ) )
	{
		bz_companions_face( comp, current.origin );
		return undefined;
	}
	if ( now_ms < comp.bz_scan_ms )
	{
		return undefined;
	}
	target = bz_companions_find_target( comp );
	comp.bz_target = target;
	if ( !IsDefined( target ) )
	{
		comp.bz_react_ms = undefined;
		comp.bz_scan_ms = now_ms + 100;
		return undefined;
	}

	centre = bz_companions_get_aim_point( target );
	bz_companions_face( comp, centre );
	// Once engaged, visible replacements use the current firing schedule. Only losing
	// contact long enough to scan an empty lane starts a fresh reaction delay.
	if ( !IsDefined( comp.bz_react_ms ) )
	{
		comp.bz_react_ms = now_ms + 50 * RandomIntRange( 2, 5 ) + comp.bz_fire_phase_ms;
		comp.bz_aim_until = now_ms + bz_companions_get_aim_hold_ms();
		return undefined;
	}
	if ( !due || now_ms < comp.bz_react_ms )
	{
		return undefined;
	}

	chest = bz_companions_get_chest( comp );
	// Each shot rolls its miss once (#396) and keeps the roll until it is fired.
	if ( !IsDefined( comp.bz_shot_miss ) )
	{
		comp.bz_shot_miss = comp.bz_miss_pct > 0 && RandomInt( 100 ) < comp.bz_miss_pct;
	}
	miss = comp.bz_shot_miss;
	dud = false;
	if ( miss )
	{
		aim = bz_companions_get_miss_aim( comp, chest, centre, target, false );
		if ( !IsDefined( aim ) )
		{
			// No lane clear of every zombie: hold the miss for a later tick. A crowd can close every lane for
			// as long as it stands there (#399: 29 s of a Ray Gun clip on Verruckt), so after a short hold the
			// miss is spent as a dud instead: its tracer or Ray Gun flash and burst, with no round fired.
			if ( !IsDefined( comp.bz_miss_held_ms ) )
			{
				comp.bz_miss_held_ms = now_ms;
			}
			if ( now_ms - comp.bz_miss_held_ms < bz_companions_get_miss_hold_ms() )
			{
				return undefined;
			}
			aim = bz_companions_get_miss_aim( comp, chest, centre, target, true );
			if ( !IsDefined( aim ) )
			{
				return undefined;
			}
			dud = true;
		}
	}
	else
	{
		aim = bz_companions_get_spread_aim( chest, centre, comp.bz_spread, target );
		if ( !bz_companions_line_clear( chest, aim, comp ) )
		{
			aim = centre;
		}
	}
	muzzle = bz_companions_get_muzzle( comp, chest, aim );
	if ( !IsDefined( muzzle ) || ( !miss && order == "spare_crawlers" && bz_companions_crawler_in_shot_path( muzzle.origin, aim ) ) )
	{
		return undefined;
	}
	comp.bz_shot_miss = undefined;
	comp.bz_miss_held_ms = undefined;
	if ( comp.bz_impact_damage > 0 && !miss )
	{
		comp.bz_impact_ms = now_ms;
		comp.bz_impact_target = target;
		comp.bz_impact_point = centre;
		comp.bz_impact_origin = target.origin;
	}
	health_before = bz_companions_get_health( target );
	snapshot = bz_companions_health_snapshot();
	// The owner stays the attacker (kill credit, drops, Insta-Kill), but the shot pays no points (#397).
	bz_companions_blow_begin( comp.bz_owner );
	if ( !dud )
	{
		MagicBullet( comp.bz_fire_weapon, muzzle.origin, aim, comp.bz_owner );
	}
	health_after = bz_companions_get_health( target );
	tally = bz_companions_blow_tally( snapshot );
	comp.bz_kills += tally.kills;
	debt = bz_companions_blow_end( comp.bz_owner, tally.hits, tally.kills );
	profile = comp.bz_fire_profile;
	if ( IsDefined( profile.fire_sound ) )
	{
		// The Wonder tier shows the Ray Gun's flash and plays its fire sound instead of the bullet's tracer (#390).
		bz_companions_play_fx( profile.flash_fx, muzzle.origin, VectorNormalize( aim - muzzle.origin ) );
		PlaySoundAtPosition( profile.fire_sound, muzzle.origin );
		if ( miss )
		{
			// A missed bolt bursts harmlessly where it strikes the world, with no impact damage or splash.
			bz_companions_play_miss_impact( comp, muzzle.origin, aim );
		}
	}
	else
	{
		// Broadcast one tracer event with explicit endpoints for each scripted shot.
		// MagicBullet supplies the hit and owner credit without a player fire event.
		BulletTracer( muzzle.origin, aim, true );
	}
	bz_companions_advance_fire( comp, now_ms );
	if ( comp.bz_burst_left == 0 && ( comp.bz_tier == 0 || IsDefined( profile.reload_sound ) ) )
	{
		comp.bz_reload_until = comp.bz_next_fire_ms;
		// The world's Garand clip alias is shipped by all four stock Zombie maps; the Wonder tier names its own.
		reload_sound = "weap_m1garand_clip";
		if ( IsDefined( profile.reload_sound ) )
		{
			reload_sound = profile.reload_sound;
		}
		if ( comp.bz_tier != 0 || bz_get_map_name() != "kinodertoten" )
		{
			PlaySoundAtPosition( reload_sound, muzzle.origin );
		}
	}
	comp.bz_shots++;
	comp.bz_last_shot_ms = now_ms;
	comp.bz_fire_anim_until = now_ms + bz_companions_get_fire_pose_ms();
	comp.bz_aim_until = now_ms + bz_companions_get_aim_hold_ms();
	if ( comp.bz_next_fire_ms > comp.bz_aim_until )
	{
		comp.bz_aim_until = comp.bz_next_fire_ms;
	}
	comp.bz_fire_restart = true;
	damage = 0;
	if ( miss )
	{
		comp.bz_misses++;
	}
	else
	{
		damage = bz_companions_note_bullet( comp, target, health_before, health_after );
	}

	// Release keeps one event per held weapon. The test profile logs each shot for timing,
	// damage and muzzle evidence. Wonder and LMG share the same MagicBullet weapon.
	if ( !IsDefined( comp.bz_fired_weapons ) )
	{
		comp.bz_fired_weapons = [];
	}
	if ( !IsDefined( comp.bz_fired_weapons[comp.bz_weapon] ) || level.bz_companion_fire_log )
	{
		comp.bz_fired_weapons[comp.bz_weapon] = true;
		fields = [];
		fields[0] = bz_log_kv( "id", comp.bz_companion_id );
		fields[1] = bz_log_kv( "owner", bz_get_player_label( comp.bz_owner ) );
		fields[2] = bz_log_kv( "weapon", comp.bz_fire_weapon );
		fields[3] = bz_log_kv( "held", comp.bz_weapon );
		fields[4] = bz_log_kv( "dist", Int( Distance( comp.origin, target.origin ) ) );
		fields[5] = bz_log_kv( "ms", now_ms );
		fields[6] = bz_log_kv( "shot", comp.bz_shots );
		fields[7] = bz_log_kv( "dmg", damage );
		fields[8] = bz_log_kv( "muzzle", muzzle.source );
		fields[9] = bz_log_kv( "muzzle_dist", Int( Distance( chest, muzzle.origin ) ) );
		fields[10] = bz_log_kv( "muzzle_pos", muzzle.origin );
		fields[11] = bz_log_kv( "chest_pos", chest );
		fields[12] = bz_log_kv( "burst_left", comp.bz_burst_left );
		fields[13] = bz_log_kv( "aim_pos", aim );
		fields[14] = bz_log_kv( "miss", bz_bool_int( miss ) );
		fields[15] = bz_log_kv( "misses", comp.bz_misses );
		fields[16] = bz_log_kv( "debt", debt );
		bz_log_emit( "COMPANION_FIRE", bz_log_join( fields ) );
	}
	return target;
}

// Faster than movement/animation so a 50ms MG42 burst never has to batch bullets.
// A down ends this worker, and the round respawn starts exactly one new worker.
bz_companions_fire_loop()
{
	self endon( "death" );
	self endon( "bz_companion_removed" );
	self endon( "bz_companion_down" );
	self.bz_owner endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.05 );
		if ( !IsDefined( level.coop_held ) )
		{
			bz_companions_tick_combat( self, GetTime() );
		}
	}
}

// ---------------------------------------------------------------------------
// Animation (stock soldier xanims, "bz_companion" animtree in mod.ff, 0 FX)
// ---------------------------------------------------------------------------

bz_companions_get_fire_pose_ms()
{
	return 600;
}

bz_companions_get_aim_hold_ms()
{
	return 2000;
}

// No %anim here: the companion animtree belongs to _bz_companion_anims.gsc, which the level script
// registers through level.bz_companion_anim_fn after every stock script compiles (#123).
bz_companions_anim( event, comp, arg )
{
	if ( IsDefined( level.bz_companion_anim_fn ) )
	{
		[[ level.bz_companion_anim_fn ]]( event, comp, arg );
	}
}

// Legs-branch pose name (aim and fire share the ADS legs; fire adds the torso shot).
bz_companions_get_legs_name( state )
{
	if ( state == "run_back" )
	{
		return "pb_combatrun_back_loop";
	}
	if ( state == "run_right" )
	{
		return "pb_combatrun_right_loop";
	}
	if ( state == "run_left" )
	{
		return "pb_combatrun_left_loop";
	}
	if ( state == "run" )
	{
		return "pb_combatrun_forward_loop_rifles";
	}
	if ( state == "aim" || state == "fire" || state == "reload" )
	{
		return "pb_stand_ads";
	}
	return "pb_stand_alert";
}

bz_companions_get_anim_name( state )
{
	if ( state == "fire" )
	{
		return bz_companions_get_legs_name( state ) + "+pt_stand_shoot_ads";
	}
	if ( state == "reload" )
	{
		return bz_companions_get_legs_name( state ) + "+pt_reload_stand_rifle";
	}
	return bz_companions_get_legs_name( state );
}

// Companion bodies are player-character models, so they take the stock player-body
// (multiplayer.atr) split: a full-body pb_ pose on the legs branch (SetAnimKnob fades its
// siblings over the transition) plus a pt_ shot or reload layered over the legs, including the run loop.
bz_companions_set_anim_state( comp, state, shot, torso )
{
	prev = comp.bz_anim_state;
	prev_torso = comp.bz_torso_anim;
	legs = state;
	if ( state == "run" && IsDefined( comp.bz_stride ) )
	{
		legs = comp.bz_stride;
	}
	else
	{
		comp.bz_stride = undefined;
	}
	leg_name = bz_companions_get_legs_name( legs );
	legs_changed = !IsDefined( comp.bz_leg_name ) || comp.bz_leg_name != leg_name;
	pace_changed = state == "run" && IsDefined( comp.bz_run_rate ) &&
		( !IsDefined( comp.bz_anim_run_rate ) || comp.bz_anim_run_rate != comp.bz_run_rate );
	if ( IsDefined( prev ) && prev == state && !shot && torso == prev_torso && !pace_changed && !legs_changed )
	{
		return;
	}
	if ( pace_changed || legs_changed )
	{
		comp.bz_leg_name = leg_name;
		comp.bz_legs_moving = state == "run";
		comp.bz_anim_run_rate = comp.bz_run_rate;
		bz_companions_anim( "legs", comp, legs );
	}
	if ( torso != "" && ( torso != prev_torso || shot ) )
	{
		bz_companions_anim( "torso", comp, torso );
	}
	else if ( torso == "" && IsDefined( prev_torso ) && prev_torso != "" )
	{
		bz_companions_anim( "clear_torso", comp, undefined );
	}
	comp.bz_torso_anim = torso;
	comp.bz_anim_state = state;

	if ( !IsDefined( level.bz_companion_anim_seen ) )
	{
		level.bz_companion_anim_seen = [];
	}
	if ( !IsDefined( level.bz_companion_anim_seen["clip_" + legs] ) )
	{
		level.bz_companion_anim_seen["clip_" + legs] = true;
		level.bz_companion_anim_seen[state] = true;
		fields = [];
		fields[0] = bz_log_kv( "id", comp.bz_companion_id );
		fields[1] = bz_log_kv( "state", state );
		fields[2] = bz_log_kv( "anim", bz_companions_get_anim_name( legs ) );
		bz_log_emit( "COMPANION_ANIM", bz_log_join( fields ) );
	}
}

// Only the additive spine, neck and head layer turns. Measure from the planted stance.
bz_companions_set_glance( comp, owner, limit )
{
	comp.bz_glance_yaw = 0;
	delta = owner.origin - comp.origin;
	if ( delta[0] * delta[0] + delta[1] * delta[1] < 1 )
	{
		return;
	}
	heading = VectorToAngles( ( delta[0], delta[1], 0 ) );
	turn = heading[1] - comp.bz_watch_home;
	if ( turn > 180 )
	{
		turn -= 360;
	}
	else if ( turn < -180 )
	{
		turn += 360;
	}
	if ( turn > limit )
	{
		turn = limit;
	}
	else if ( turn < 0 - limit )
	{
		turn = 0 - limit;
	}
	comp.bz_glance_yaw = turn;
}

// The engine samples between thinking ticks. Start each clip once and avoid jumping into
// a stale cue after a hitch or applying a blend every frame.
bz_companions_start_look( comp, cue, stamp, now_ms )
{
	if ( now_ms < stamp || now_ms - stamp > 250 )
	{
		return;
	}
	if ( IsDefined( comp.bz_look_at ) && comp.bz_look_at == stamp && comp.bz_look_kind == cue )
	{
		return;
	}
	comp.bz_look_at = stamp;
	comp.bz_look_kind = cue;
	bz_companions_anim( "look", comp, cue );
}

bz_companions_clear_look( comp )
{
	if ( IsDefined( comp.bz_look_kind ) )
	{
		bz_companions_anim( "clear_look", comp, undefined );
		comp.bz_look_kind = undefined;
		comp.bz_look_at = undefined;
	}
}

// A spoken order takes precedence over a passing glance. Keep the
// movement reference current during an order so the same step isn't
// noticed again when the acknowledgement ends.
bz_companions_notice_owner( comp, now_ms )
{
	owner = comp.bz_owner;
	if ( !IsDefined( owner ) || !IsDefined( owner.origin ) )
	{
		return false;
	}
	down = bz_companions_is_player_downed( owner );
	// Check earshot once. Crossing the boundary mid-turn must neither cut
	// the return short nor start a missed call halfway through its arc.
	if ( IsDefined( owner.bz_order_at ) && owner.bz_order_at >= comp.bz_watch_start &&
		( !IsDefined( comp.bz_order_seen ) || comp.bz_order_seen != owner.bz_order_at ) )
	{
		comp.bz_order_seen = owner.bz_order_at;
		if ( Distance( owner.origin, comp.origin ) <= 240 )
		{
			comp.bz_notice_at = undefined;
			comp.bz_ack_at = owner.bz_order_at;
			comp.bz_watch_start = owner.bz_order_at;
			bz_companions_set_glance( comp, owner, 30 );
		}
	}
	if ( IsDefined( comp.bz_ack_at ) )
	{
		age = now_ms - comp.bz_ack_at - comp.bz_slot * 100;
		if ( age < 1400 )
		{
			comp.bz_notice_owner_pos = owner.origin;
			// Finish acknowledging the order first. Preserve a new fall for
			// the next glance, unless the owner is already back on their feet.
			if ( !down )
			{
				comp.bz_notice_down = false;
			}
			bz_companions_start_look( comp, "order", comp.bz_ack_at + comp.bz_slot * 100, now_ms );
			return true;
		}
		comp.bz_ack_at = undefined;
		bz_companions_clear_look( comp );
	}
	if ( !IsDefined( comp.bz_notice_owner_pos ) )
	{
		comp.bz_notice_owner_pos = owner.origin;
		comp.bz_notice_down = down;
	}
	// At 48 units the owner has passed one crumb but is still short
	// of the first soldier's two-crumb follow distance.
	fell = down && !comp.bz_notice_down;
	comp.bz_notice_down = down;
	if ( fell || Distance( owner.origin, comp.bz_notice_owner_pos ) >= 48 )
	{
		comp.bz_notice_owner_pos = owner.origin;
		if ( Distance( owner.origin, comp.origin ) <= 240 &&
			( fell || !IsDefined( comp.bz_notice_next ) || now_ms >= comp.bz_notice_next ) )
		{
			comp.bz_notice_at = now_ms + comp.bz_slot * 150;
			comp.bz_notice_next = now_ms + 5000;
			comp.bz_notice_kind = "step";
			limit = 20 + comp.bz_slot * 5;
			if ( fell )
			{
				comp.bz_notice_kind = "fall";
				limit = 35;
			}
			bz_companions_set_glance( comp, owner, limit );
		}
	}
	if ( !IsDefined( comp.bz_notice_at ) )
	{
		return false;
	}
	age = now_ms - comp.bz_notice_at;
	if ( age < 1800 )
	{
		bz_companions_start_look( comp, comp.bz_notice_kind, comp.bz_notice_at, now_ms );
		return true;
	}
	comp.bz_notice_at = undefined;
	comp.bz_watch_start = now_ms;
	bz_companions_clear_look( comp );
	return false;
}

// Keep the stock full-body breathing and weight shift playing continuously.
// A short eased glance alternates shoulders, followed by a longer still
// interval. Give up the heading immediately when something else turns us.
bz_companions_idle_watch( comp, now_ms )
{
	// Engine headings can wrap when a glance crosses north.
	changed = !IsDefined( comp.bz_watch_start );
	if ( !changed )
	{
		difference = Abs( comp.angles[1] - comp.bz_watch_home );
		changed = difference > 0.5 && Abs( difference - 360 ) > 0.5;
	}
	if ( changed )
	{
		bz_companions_clear_look( comp );
		comp.bz_watch_start = now_ms;
		comp.bz_ack_at = undefined;
		comp.bz_notice_at = undefined;
		comp.bz_notice_owner_pos = undefined;
		comp.bz_notice_down = false;
		if ( IsDefined( comp.bz_owner ) && IsDefined( comp.bz_owner.origin ) )
		{
			comp.bz_notice_owner_pos = comp.bz_owner.origin;
			comp.bz_notice_down = bz_companions_is_player_downed( comp.bz_owner );
		}
		comp.bz_watch_home = comp.angles[1];
		return;
	}
	if ( bz_companions_notice_owner( comp, now_ms ) )
	{
		return;
	}
	elapsed = now_ms - comp.bz_watch_start - 2400 - comp.bz_slot * 550;
	if ( elapsed < 0 )
	{
		return;
	}
	period = 6300 + comp.bz_slot * 850;
	t = elapsed % period;
	if ( t >= 3200 )
	{
		bz_companions_clear_look( comp );
		return;
	}
	if ( t <= 250 )
	{
		comp.bz_glance_yaw = 1;
		if ( comp.bz_slot == 1 )
		{
			comp.bz_glance_yaw = -1;
		}
		if ( Int( elapsed / period ) % 2 == 1 )
		{
			comp.bz_glance_yaw = 0 - comp.bz_glance_yaw;
		}
		bz_companions_start_look( comp, "scan", now_ms - t, now_ms );
	}
}

// Picks the pose for this tick: run while following, else the fire pose just after a shot,
// else an aim hold while a target was recently engaged, else idle.
bz_companions_tick_anim( comp, follow_result, now_ms )
{
	torso = "";
	reload = IsDefined( comp.bz_last_shot_ms ) && now_ms >= comp.bz_last_shot_ms + 150 && now_ms < comp.bz_reload_until;
	if ( reload )
	{
		// Fit the 90-frame, 30 fps torso clip to this actual pause, including
		// shot recovery and jitter. Keep its rate when the legs change pose.
		if ( comp.bz_torso_anim != "reload" )
		{
			comp.bz_reload_rate = 3000.0 / ( comp.bz_reload_until - now_ms );
		}
		torso = "reload";
	}
	else if ( IsDefined( comp.bz_fire_anim_until ) && now_ms < comp.bz_fire_anim_until )
	{
		torso = "shot";
	}
	state = "idle";
	if ( follow_result == "move" )
	{
		state = "run";
	}
	else if ( reload )
	{
		state = "reload";
	}
	else if ( torso == "shot" )
	{
		state = "fire";
	}
	else if ( IsDefined( comp.bz_aim_until ) && now_ms < comp.bz_aim_until )
	{
		state = "aim";
	}
	// The torso shot layers over whatever the legs play (run included), as stock players shoot on the move.
	shot = IsDefined( comp.bz_fire_restart ) && comp.bz_fire_restart;
	comp.bz_fire_restart = false;
	if ( state == "idle" && follow_result == "hold" && !IsDefined( comp.bz_target ) && !comp.bz_down )
	{
		bz_companions_idle_watch( comp, now_ms );
	}
	else
	{
		bz_companions_clear_look( comp );
		comp.bz_watch_start = undefined;
	}
	bz_companions_set_anim_state( comp, state, shot, torso );
	return state;
}

// ---------------------------------------------------------------------------
// Companion Thread
// ---------------------------------------------------------------------------

bz_companions_think()
{
	self endon( "death" );
	self endon( "bz_companion_removed" );
	level endon( "end_game" );

	dt = bz_companions_get_tick_s();
	while ( IsDefined( self ) && IsDefined( self.bz_owner ) )
	{
		if ( !IsDefined( level.coop_held ) )
		{
			bz_companions_think_step( self, dt );
		}
		wait( dt );
	}
}

// One Companion step. Returns the follow result, or "down" while it is off the field.
bz_companions_think_step( comp, dt )
{
	owner = comp.bz_owner;
	if ( bz_companions_owner_is_out( owner ) )
	{
		// A bled-out owner is a free spectator camera: never follow it or sample its trail.
		if ( !comp.bz_down )
		{
			bz_companions_go_down( comp, "owner_out" );
		}
		return "down";
	}
	if ( maps\_bz_test_seam::bz_test_companion_staged( comp ) )
	{
		bz_companions_tick_anim( comp, "staged", GetTime() );
		return "hold";
	}
	// Every Companion samples (idempotent within a frame) so losing one never stalls the trail.
	bz_companions_sample_owner( owner );
	if ( comp.bz_down && !bz_companions_try_respawn( comp ) )
	{
		return "down";
	}
	follow_result = bz_companions_tick_follow( comp, dt );
	now_ms = GetTime();
	bz_companions_tick_anim( comp, follow_result, now_ms );
	return follow_result;
}

// ---------------------------------------------------------------------------
// Damage, Down & Respawn
// ---------------------------------------------------------------------------

// Last stand still counts as on the field; bleeding out (spectator) does not.
bz_companions_owner_is_out( owner )
{
	if ( !IsDefined( owner ) || !IsAlive( owner ) )
	{
		return true;
	}
	return IsDefined( owner.sessionstate ) && owner.sessionstate == "spectator";
}

// Returns true when this damage put the Companion down.
bz_companions_damage( comp, amount, reason )
{
	if ( !IsDefined( comp ) || comp.bz_down )
	{
		return false;
	}
	comp.bz_health = comp.bz_health - amount;
	if ( comp.bz_health > 0 )
	{
		return false;
	}
	bz_companions_go_down( comp, reason );
	return true;
}

// Off the field until the next round start: hidden, not firing, no zombie left chasing it.
bz_companions_go_down( comp, reason )
{
	comp.bz_health = 0;
	comp.bz_down = true;
	bz_companions_clear_look( comp );
	comp.bz_watch_start = undefined;
	comp.bz_respawn_due = false;
	bz_companions_reset_combat( comp );
	comp.bz_fire_anim_until = 0;
	comp.bz_aim_until = 0;
	comp.bz_fire_restart = false;
	bz_companions_set_anim_state( comp, "idle", false, "" );
	comp Hide();
	bz_companions_free_zombies( comp );

	fields = [];
	fields[0] = bz_log_kv( "id", comp.bz_companion_id );
	fields[1] = bz_log_kv( "tier", comp.bz_tier_label );
	fields[2] = bz_log_kv( "reason", reason );
	bz_log_emit( "COMPANION_DOWN", bz_log_join( fields ) );
	bz_companions_sync_status_all();
	comp notify( "bz_companion_down" );
}

// Brings a due Companion back beside its owner. While the owner is out, the think step retries.
bz_companions_try_respawn( comp )
{
	owner = comp.bz_owner;
	if ( !comp.bz_respawn_due || bz_companions_owner_is_out( owner ) )
	{
		return false;
	}
	comp.bz_respawn_due = false;
	comp.bz_down = false;
	comp.bz_health = bz_companions_get_max_health();
	comp.bz_hurt_ok_ms = 0;
	bz_companions_reset_combat( comp );

	comp.origin = bz_companions_get_warp_pos( owner, comp.bz_slot );
	comp.bz_crumb_gen = bz_companions_get_crumb_gen( owner );
	comp.bz_next_crumb_seq = bz_companions_get_latest_crumb_seq( owner );
	comp Show();
	comp SetContents( 0 );
	comp NotSolid();

	fields = [];
	fields[0] = bz_log_kv( "id", comp.bz_companion_id );
	fields[1] = bz_log_kv( "tier", comp.bz_tier_label );
	fields[2] = bz_log_kv( "weapon", comp.bz_weapon );
	fields[3] = bz_log_kv( "dist", Int( Distance( comp.origin, owner.origin ) ) );
	bz_log_emit( "COMPANION_RESPAWN", bz_log_join( fields ) );
	comp thread bz_companions_fire_loop();
	bz_companions_sync_status_all();
	return true;
}

// ---------------------------------------------------------------------------
// Zombie Threat (targeting and swings)
// ---------------------------------------------------------------------------
// A script_model can never be an engine enemy, so favoriteenemy (stock and Titan) is never written.
// Stock find_flesh() sleeps on zombie_path_timer between targets: each tick renews a short lease on
// that timer and points the zombie's goal at the Companion. Expiring the timer is the whole cleanup.

bz_companions_threat_loop()
{
	level endon( "end_game" );

	while ( bz_companions_count_active() > 0 )
	{
		if ( !IsDefined( level.coop_held ) )
		{
			bz_companions_tick_threat( GetTime() );
		}
		wait( bz_companions_get_threat_tick_s() );
	}
	level.bz_companion_threat_running = false;
}

bz_companions_tick_threat( now_ms )
{
	bz_companions_reconcile_cap();
	zombies = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; IsDefined( zombies ) && i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( IsDefined( z ) && IsAlive( z ) && IsDefined( z.origin ) )
		{
			comp = bz_companions_pick_threat( z );
			bz_companions_tick_lure( z, comp, now_ms );
			bz_companions_tick_swing( z, comp, now_ms );
			z.bz_companion_last_pos = z.origin;
		}
	}
}

bz_companions_is_valid_prey( player )
{
	if ( bz_companions_owner_is_out( player ) || !IsDefined( player.origin ) )
	{
		return false;
	}
	if ( IsDefined( player.revivetrigger ) || ( IsDefined( player.ignoreme ) && player.ignoreme ) )
	{
		return false;
	}
	return !IsDefined( player.is_in_laststand ) || !player.is_in_laststand;
}

bz_companions_get_aggro_weight( player )
{
	if ( IsDefined( player.bz_aggro_weight ) && player.bz_aggro_weight > 0 )
	{
		return player.bz_aggro_weight;
	}
	return 1.0;
}

// The standing Companion this zombie goes for, or undefined when stock targeting keeps it.
bz_companions_pick_threat( z )
{
	if ( bz_is_spawning_dog( z ) )
	{
		return undefined;
	}
	if ( ( IsDefined( z.bz_stunned ) && z.bz_stunned ) || ( IsDefined( z.bz_is_frozen ) && z.bz_is_frozen ) )
	{
		return undefined;
	}
	range = bz_companions_get_lure_range();
	if ( bz_is_dog_entity( z ) )
	{
		// Hellhounds need an engine enemy to chase, so they only bite a Companion they pass.
		range = bz_companions_get_swing_range();
	}
	else if ( ( IsDefined( z.ignoreall ) && z.ignoreall ) || !IsDefined( z.favoriteenemy ) || IsDefined( z.enemyoverride ) )
	{
		// Still breaking in, or drawn to a Monkey Bomb.
		return undefined;
	}

	best = undefined;
	best_dist = range;
	for ( i = 0; i < level.bz_companions.size; i++ )
	{
		comp = level.bz_companions[i];
		if ( !IsDefined( comp ) || comp.bz_down )
		{
			continue;
		}
		d = Distance( z.origin, comp.origin );
		if ( d <= best_dist )
		{
			best = comp;
			best_dist = d;
		}
	}
	if ( !IsDefined( best ) )
	{
		return undefined;
	}
	// A Titan's weight halves its distance here too. Its bias marks every zombie within 512u all the time, so
	// the mark itself must not shield a Companion that a zombie stands next to.
	players = GetPlayers();
	for ( i = 0; IsDefined( players ) && i < players.size; i++ )
	{
		if ( bz_companions_is_valid_prey( players[i] ) && Distance( z.origin, players[i].origin ) / bz_companions_get_aggro_weight( players[i] ) <= best_dist )
		{
			return undefined;
		}
	}
	if ( bz_companions_line_clear( z.origin + ( 0, 0, 40 ), best.origin + ( 0, 0, 40 ), z ) )
	{
		return best;
	}
	return undefined;
}

// Steers z to comp under the lease. Maps whose find_flesh() has no path timer are never steered.
bz_companions_tick_lure( z, comp, now_ms )
{
	if ( !IsDefined( comp ) || !IsDefined( z.zombie_path_timer ) || bz_is_dog_entity( z ) )
	{
		bz_companions_end_lure( z, now_ms, 0 );
		return;
	}
	dist = Distance( z.origin, comp.origin );
	in_reach = dist <= bz_companions_get_swing_range();
	if ( in_reach )
	{
		// Only a give-up rest ends early: the brief stock pass after a long lure is kept.
		if ( IsDefined( z.bz_companion_stalls ) && z.bz_companion_stalls > 0 )
		{
			z.bz_companion_rest_until = now_ms;
		}
		z.bz_companion_stalls = 0;
	}
	if ( bz_companions_is_resting( z, now_ms ) )
	{
		return;
	}
	if ( !IsDefined( z.bz_companion_lure_ms ) )
	{
		z.bz_companion_lure_ms = now_ms;
		z.bz_companion_mark_ms = now_ms;
	}
	// The stall clock runs on across a change of target: two unreachable Companions must not take turns
	// restarting it.
	if ( !IsDefined( z.bz_companion_target ) || z.bz_companion_target != comp )
	{
		z.bz_companion_target = comp;
		z.bz_companion_mark_dist = dist;
		z.bz_companion_mark_origin = comp.origin;
	}
	// A Companion on the move is being chased, not out of reach: only one that holds still can be.
	if ( Distance( comp.origin, z.bz_companion_mark_origin ) > bz_companions_get_stall_step() )
	{
		z.bz_companion_mark_dist = dist;
		z.bz_companion_mark_ms = now_ms;
		z.bz_companion_mark_origin = comp.origin;
	}
	if ( in_reach || dist <= z.bz_companion_mark_dist - bz_companions_get_stall_step() )
	{
		z.bz_companion_mark_dist = dist;
		z.bz_companion_mark_ms = now_ms;
		z.bz_companion_mark_origin = comp.origin;
	}
	else if ( now_ms - z.bz_companion_mark_ms >= bz_companions_get_stall_ms() )
	{
		if ( !IsDefined( z.bz_companion_stalls ) )
		{
			z.bz_companion_stalls = 0;
		}
		z.bz_companion_stalls++;
		bz_companions_end_lure( z, now_ms, bz_companions_get_stall_rest_ms( z.bz_companion_stalls ) );
		return;
	}
	if ( now_ms - z.bz_companion_lure_ms >= bz_companions_get_lure_max_ms() )
	{
		bz_companions_end_lure( z, now_ms, 500 );
		return;
	}
	z.zombie_path_timer = now_ms + bz_companions_get_lure_lease_ms();
	z SetGoalPos( comp.origin );
	// Ends only the stock follow threads for the old target; find_flesh() restarts them.
	z notify( "zombie_acquire_enemy" );
}

// Handed back to stock for now: not steered, and no swing anim covers its find_flesh() pass.
bz_companions_is_resting( z, now_ms )
{
	return IsDefined( z.bz_companion_rest_until ) && now_ms < z.bz_companion_rest_until;
}

// Hands z back to find_flesh(), which re-picks a target on its next poll.
bz_companions_end_lure( z, now_ms, rest_ms )
{
	if ( !IsDefined( z.bz_companion_lure_ms ) )
	{
		return;
	}
	z.bz_companion_lure_ms = undefined;
	z.bz_companion_target = undefined;
	z.bz_companion_rest_until = now_ms + rest_ms;
	z.zombie_path_timer = now_ms;
	bz_companions_stop_swing_anim( z, now_ms );
}

bz_companions_free_zombies( comp )
{
	zombies = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; IsDefined( zombies ) && i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( IsDefined( z ) && IsDefined( z.bz_companion_target ) && z.bz_companion_target == comp )
		{
			bz_companions_end_lure( z, GetTime(), 0 );
		}
		if ( IsDefined( z ) && IsDefined( z.bz_companion_swing_at ) && z.bz_companion_swing_at == comp )
		{
			bz_companions_end_swing( z, GetTime() );
		}
	}
}

// The model is non-solid, so a hit is scripted: wind up in reach, then swing on a cadence. The anim starts
// once per swing, inside the wind-up before the hit.
bz_companions_tick_swing( z, comp, now_ms )
{
	if ( z.health <= 1 )
	{
		// The engine holds health at 1 during AnimScripted: let it die, as stock zombie_rise_death() does.
		bz_companions_stop_swing_anim( z, now_ms );
	}
	if ( !IsDefined( comp ) || comp.bz_down || Distance( z.origin, comp.origin ) > bz_companions_get_swing_range() )
	{
		bz_companions_end_swing( z, now_ms );
		return;
	}
	if ( !IsDefined( z.bz_companion_swing_at ) || z.bz_companion_swing_at != comp )
	{
		// A new target needs its own wind-up, even if the old swing was due.
		bz_companions_stop_swing_anim( z, now_ms );
		z.bz_companion_swing_at = comp;
		z.bz_companion_swing_ms = now_ms + bz_companions_get_swing_windup_ms();
		// Downing the old target clears its swing, but the attacker is still recovering.
		if ( IsDefined( z.bz_companion_recover_until ) && z.bz_companion_recover_until > z.bz_companion_swing_ms )
		{
			z.bz_companion_swing_ms = z.bz_companion_recover_until;
		}
		z.bz_companion_swing_played = false;
	}
	if ( now_ms >= z.bz_companion_swing_ms && now_ms >= comp.bz_hurt_ok_ms )
	{
		z.bz_companion_swing_ms = now_ms + bz_companions_get_swing_interval_ms();
		z.bz_companion_recover_until = z.bz_companion_swing_ms;
		z.bz_companion_swing_played = false;
		comp.bz_hurt_ok_ms = now_ms + bz_companions_get_hurt_window_ms();
		bz_companions_damage( comp, bz_companions_get_swing_damage(), "zombie" );
		return;
	}
	if ( !z.bz_companion_swing_played && now_ms >= z.bz_companion_swing_ms - bz_companions_get_swing_windup_ms() )
	{
		bz_companions_play_swing( z, comp, now_ms );
	}
}

bz_companions_end_swing( z, now_ms )
{
	z.bz_companion_swing_ms = undefined;
	z.bz_companion_swing_at = undefined;
	bz_companions_stop_swing_anim( z, now_ms );
}

// Only ever stops an anim this script started, so the stock ones are never cut short.
bz_companions_stop_swing_anim( z, now_ms )
{
	if ( !IsDefined( z.bz_companion_anim_ms ) )
	{
		return;
	}
	playing = now_ms - z.bz_companion_anim_ms < bz_companions_get_swing_anim_ms();
	z.bz_companion_anim_ms = undefined;
	if ( playing && IsAlive( z ) )
	{
		z StopAnimScripted();
	}
}

// Standing on a floor: a zombie holding still in a window or on a ledge mid-traverse is not.
bz_companions_is_grounded( z )
{
	tr = BulletTrace( z.origin + ( 0, 0, 64 ), z.origin - ( 0, 0, 64 ), false, z );
	// Not the floor but an entity, such as a power-up the zombie stands in (about 41u up): look from under it.
	if ( IsDefined( tr ) && IsDefined( tr["entity"] ) )
	{
		tr = BulletTrace( z.origin + ( 0, 0, 24 ), z.origin - ( 0, 0, 64 ), false, z );
	}
	if ( !IsDefined( tr ) || !IsDefined( tr["fraction"] ) || tr["fraction"] >= 1.0 || !IsDefined( tr["position"] ) )
	{
		return false;
	}
	dz = z.origin[2] - tr["position"][2];
	return dz < 8 && dz > -8;
}

// One of the map's stock melee anims, or undefined. Der Riese keys level._zombie_melee by animname
// (level._zombie_melee["zombie"][0..n]); Nacht and Verruckt list it flat (level._zombie_melee[0..n]).
bz_companions_get_swing_anim( z )
{
	anims = level._zombie_melee;
	if ( !IsDefined( anims ) )
	{
		return undefined;
	}
	if ( IsDefined( z.animname ) && IsDefined( anims[z.animname] ) && IsDefined( anims[z.animname][0] ) )
	{
		anims = anims[z.animname];
	}
	if ( !IsDefined( anims[0] ) )
	{
		return undefined;
	}
	pick = anims[RandomInt( anims.size )];
	if ( !IsDefined( pick ) )
	{
		// A gap in the list.
		pick = anims[0];
	}
	return pick;
}

// Cosmetic stock melee anim, only for a legged zombie standing in place (never mid-traverse) with no
// player in reach of its real attack. Maps without a usable stock anim just skip it.
bz_companions_play_swing( z, comp, now_ms )
{
	if ( bz_is_dog_entity( z ) || !IsDefined( z.has_legs ) || !z.has_legs )
	{
		return;
	}
	swing = bz_companions_get_swing_anim( z );
	if ( !IsDefined( swing ) )
	{
		return;
	}
	if ( z.health <= 1 || bz_companions_is_resting( z, now_ms ) )
	{
		return;
	}
	if ( !IsDefined( z.bz_companion_last_pos ) || Distance( z.bz_companion_last_pos, z.origin ) > 8 || !bz_companions_is_grounded( z ) )
	{
		return;
	}
	players = GetPlayers();
	for ( i = 0; IsDefined( players ) && i < players.size; i++ )
	{
		if ( IsDefined( players[i] ) && IsDefined( players[i].origin ) && Distance( players[i].origin, z.origin ) < 96 )
		{
			return;
		}
	}
	to_comp = VectorToAngles( comp.origin - z.origin );
	z.bz_companion_swing_played = true;
	z.bz_companion_anim_ms = now_ms;
	z AnimScripted( "bz_companion_swing", z.origin, ( 0, to_comp[1], 0 ), swing );
}

// ---------------------------------------------------------------------------
// Squad Orders
// ---------------------------------------------------------------------------

bz_companions_get_order( owner )
{
	if ( !IsDefined( owner ) || !IsDefined( owner.bz_companion_order ) )
	{
		return "fire_at_will";
	}
	return owner.bz_companion_order;
}

bz_companions_next_order( order )
{
	if ( order == "fire_at_will" )
	{
		return "spare_crawlers";
	}
	if ( order == "spare_crawlers" )
	{
		return "hold_fire";
	}
	return "fire_at_will";
}

bz_companions_order_label( order )
{
	if ( order == "spare_crawlers" )
	{
		return "SPARE CRAWLERS";
	}
	if ( order == "hold_fire" )
	{
		return "HOLD FIRE";
	}
	return "FIRE AT WILL";
}

bz_companions_order_allows( order, zombie )
{
	return order != "hold_fire" && ( order != "spare_crawlers" ||
		!IsDefined( zombie.has_legs ) || zombie.has_legs || bz_is_dog_entity( zombie ) );
}

bz_companions_set_order( owner, order, source, reason )
{
	if ( bz_companions_get_order( owner ) == order )
	{
		return;
	}
	owner.bz_companion_order = order;
	if ( source == "use" )
	{
		owner.bz_order_at = GetTime();
	}
	if ( !IsDefined( level.bz_companion_ending ) && bz_companions_count_for_owner( owner ) > 0 )
	{
		owner IPrintLn( "Squad order: " + bz_companions_order_label( order ) );
		bz_companions_update_hud( owner );
	}

	fields = [];
	fields[0] = bz_log_kv( "owner", bz_get_player_label( owner ) );
	fields[1] = bz_log_kv( "order", order );
	fields[2] = bz_log_kv( "source", source );
	if ( IsDefined( reason ) )
	{
		fields[3] = bz_log_kv( "reason", reason );
	}
	bz_log_emit( "COMPANION_ORDER", bz_log_join( fields ) );
}

bz_companions_on_player_downed( player )
{
	bz_companions_set_order( player, "fire_at_will", "safety", "owner_downed" );
	bz_companions_update_order_prompt( player, undefined );
}

// Any overlap with the stock revive trigger gives Use to revive, even if the
// owner turns their crosshair from the teammate to a Companion mid-hold.
bz_companions_in_revive_reach( owner )
{
	players = GetPlayers();
	for ( i = 0; IsDefined( players ) && i < players.size; i++ )
	{
		teammate = players[i];
		if ( IsDefined( teammate ) && teammate != owner && IsDefined( teammate.revivetrigger ) && owner IsTouching( teammate.revivetrigger ) )
		{
			return true;
		}
	}
	return false;
}

// Local copies of the _bz_stations checks: each cross-file call costs a precache entry (budget 499).
bz_companions_is_player_downed( player )
{
	return IsDefined( player ) && ( IsDefined( player.revivetrigger ) ||
		( IsDefined( player.is_in_laststand ) && player.is_in_laststand ) ||
		( IsDefined( player.in_last_stand ) && player.in_last_stand ) );
}

bz_companions_is_match_locked()
{
	return ( IsDefined( level.intermission ) && level.intermission ) ||
		( IsDefined( level.gauntlet_stage_cleared ) && level.gauntlet_stage_cleared ) ||
		( IsDefined( level.gauntlet_stage_clearing ) && level.gauntlet_stage_clearing );
}

bz_companions_get_order_target( owner )
{
	if ( !IsDefined( level.bz_companions ) || level.bz_companions.size == 0 || bz_companions_owner_is_out( owner ) ||
		!bz_companions_enabled() || bz_companions_is_player_downed( owner ) ||
		bz_companions_is_match_locked() ||
		( IsDefined( owner.intermission ) && owner.intermission ) ||
		( IsDefined( owner.bz_station_open ) && owner.bz_station_open ) ||
		( IsDefined( owner.bz_station_prompt_id ) && owner.bz_station_prompt_id != "" ) ||
		bz_companions_in_revive_reach( owner ) )
	{
		return undefined;
	}

	eye = owner GetEye();
	fwd = AnglesToForward( owner GetPlayerAngles() );
	best = undefined;
	best_dot = 0.98;
	for ( i = 0; i < level.bz_companions.size; i++ )
	{
		comp = level.bz_companions[i];
		if ( !IsDefined( comp ) || !IsDefined( comp.bz_owner ) || comp.bz_owner != owner || comp.bz_down )
		{
			continue;
		}
		chest = comp.origin + ( 0, 0, 52 );
		dir = chest - eye;
		dist = Distance( eye, chest );
		if ( dist <= 0 || dist > 150 )
		{
			continue;
		}
		dot = ( fwd[0] * dir[0] + fwd[1] * dir[1] + fwd[2] * dir[2] ) / dist;
		if ( dot >= best_dot && BulletTracePassed( eye, chest, false, owner ) )
		{
			best = comp;
			best_dot = dot;
		}
	}
	// Checked only once a Companion is in the cone, so the trigger scan never runs while the owner looks elsewhere.
	if ( IsDefined( best ) && bz_companions_on_stock_use_trigger( owner ) )
	{
		return undefined;
	}
	return best;
}

// Barricades create a repair radius only while boards need replacing. The stock patch
// exposes that exact trigger, so intact windows and unrelated radius triggers stay clear.
bz_companions_on_stock_use_trigger( owner )
{
	for ( i = 0; IsDefined( level.exterior_goals ) && i < level.exterior_goals.size; i++ )
	{
		goal = level.exterior_goals[i];
		if ( IsDefined( goal ) && IsDefined( goal.bz_companion_repair_trigger ) && owner IsTouching( goal.bz_companion_repair_trigger ) )
		{
			return true;
		}
	}
	// Wall buys arbitrate through the engine's actual trigger event (see tick_order).
	classes = [];
	classes[0] = "trigger_use";
	classes[1] = "trigger_use_touch";
	for ( c = 0; c < classes.size; c++ )
	{
		triggers = GetEntArray( classes[c], "classname" );
		for ( i = 0; IsDefined( triggers ) && i < triggers.size; i++ )
		{
			trigger = triggers[i];
			if ( !IsDefined( trigger ) || ( IsDefined( trigger.targetname ) && trigger.targetname == "weapon_upgrade" ) )
			{
				continue;
			}
			if ( owner IsTouching( trigger ) )
			{
				return true;
			}
		}
	}
	return false;
}

bz_companions_watch_orders()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	hold = SpawnStruct();
	hold.down = true;
	for ( ;; )
	{
		bz_companions_tick_order( self, hold, self UseButtonPressed(), GetTime() );
		wait( 0.05 );
	}
}

bz_companions_tick_order( owner, hold, use_down, now_ms )
{
	target = bz_companions_get_order_target( owner );
	// The stock trigger can arrive before or after this worker in the same server frame.
	// Resolve a completed hold one tick after release so stock retains the entire press.
	if ( IsDefined( hold.released ) )
	{
		if ( IsDefined( target ) && target == hold.released &&
			( !IsDefined( owner.bz_companion_stock_use_ms ) || owner.bz_companion_stock_use_ms < hold.started_ms ) )
		{
			next = bz_companions_next_order( bz_companions_get_order( owner ) );
			bz_companions_set_order( owner, next, "use" );
		}
		hold.released = undefined;
	}
	if ( !use_down )
	{
		if ( hold.down && IsDefined( target ) && IsDefined( hold.target ) && target == hold.target && now_ms - hold.started_ms >= 600 )
		{
			hold.released = target;
		}
		hold.target = undefined;
	}
	else if ( !hold.down )
	{
		hold.target = target;
		hold.started_ms = now_ms;
	}
	else if ( !IsDefined( target ) || !IsDefined( hold.target ) || hold.target != target )
	{
		hold.target = undefined;
	}
	hold.down = use_down;
	bz_companions_update_order_prompt( owner, target );
}

bz_companions_update_order_prompt( owner, target )
{
	hud = owner.bz_companion_prompt;
	if ( !IsDefined( target ) )
	{
		if ( IsDefined( hud ) )
		{
			hud.alpha = 0;
		}
		return;
	}
	if ( !IsDefined( hud ) )
	{
		hud = NewClientHudElem( owner );
		hud.alignX = "center";
		hud.alignY = "bottom";
		hud.horzAlign = "center";
		hud.vertAlign = "bottom";
		hud.x = 0;
		hud.y = -132;
		hud.fontScale = 1.45;
		hud.color = ( 1.0, 0.78, 0.35 );
		hud.sort = 10;
		hud.hidewheninmenu = true;
		hud.archived = false;
		owner.bz_companion_prompt = hud;
		bz_companions_track_hud( hud );
	}
	next = bz_companions_next_order( bz_companions_get_order( owner ) );
	text = "Hold USE to order: " + bz_companions_order_label( next );
	if ( !IsDefined( owner.bz_companion_prompt_text ) || owner.bz_companion_prompt_text != text )
	{
		hud SetText( text );
		owner.bz_companion_prompt_text = text;
	}
	hud.alpha = 1;
}

// ---------------------------------------------------------------------------
// Station UI Status
// ---------------------------------------------------------------------------

bz_companions_sync_status_all()
{
	players = GetPlayers();
	if ( !IsDefined( players ) )
	{
		return;
	}
	for ( i = 0; i < players.size; i++ )
	{
		if ( IsDefined( players[i] ) )
		{
			bz_companions_sync_arsenal_ui( players[i] );
			bz_companions_update_hud( players[i] );
		}
	}
}

bz_companions_sync_arsenal_ui( player )
{
	score = 0;
	if ( IsDefined( player.score ) )
	{
		score = Int( player.score );
	}

	squad_count = bz_companions_count_squad();
	cap = bz_companions_get_squad_cap();
	owned_count = bz_companions_count_for_owner( player );
	price = bz_companions_get_hire_price();
	count = "Squad " + squad_count + "/" + cap;
	// Only send the split menu fields when the client has the Squad Station open. Spawn and
	// Gauntlet restore already use most of the reliable server command queue.
	arsenal_open = IsDefined( player.bz_active_station_id ) && player.bz_active_station_id == "arsenal";
	legacy = count + " - Your Companions: " + owned_count;
	if ( squad_count >= cap )
	{
		bz_companions_set_client_dvar( player, "ui_bz_companion_status", legacy + " - Squad full" );
	}
	else
	{
		bz_companions_set_client_dvar( player, "ui_bz_companion_status", legacy + " - Hire for " + price + " pts" );
	}
	if ( arsenal_open )
	{
		bz_companions_set_client_dvar( player, "ui_bz_companion_capacity", count + " (players + Companions)  |  Yours: " + owned_count );
		if ( squad_count >= cap )
		{
			bz_companions_set_arsenal_action( player, "ui_bz_companion_hire", "SQUAD FULL", 0 );
		}
		else
		{
			bz_companions_set_arsenal_price( player, "ui_bz_companion_hire", score, "HIRE ", price );
		}
	}

	for ( row = 1; row <= bz_companions_get_max_rows(); row++ )
	{
		bz_companions_sync_arsenal_row( player, row, score, arsenal_open );
	}
}

// Use the same owner and hire-order lookup as the purchase handler.
bz_companions_sync_arsenal_row( player, row, score, arsenal_open )
{
	key = "ui_bz_companion_up" + row;
	comp = bz_companions_get_owned( player, row );
	if ( !IsDefined( comp ) )
	{
		bz_companions_set_client_dvar( player, key, "No Companion" );
		if ( arsenal_open )
		{
			bz_companions_set_client_dvar( player, key + "_title", "Empty slot" );
			bz_companions_set_client_dvar( player, key + "_next", "Hire below" );
			bz_companions_set_arsenal_action( player, key + "_action", "", 0 );
		}
		return;
	}

	current = comp.bz_display_name + ": " + comp.bz_tier_label;
	next = bz_companions_get_tier( comp.bz_tier + 1 );
	if ( !IsDefined( next ) )
	{
		bz_companions_set_client_dvar( player, key, current + " (MAX)" );
	}
	else
	{
		bz_companions_set_client_dvar( player, key, current + " to " + next.label + " (" + next.price + ")" );
	}

	if ( arsenal_open )
	{
		bz_companions_set_client_dvar( player, key + "_title", current );
		if ( !IsDefined( next ) )
		{
			bz_companions_set_client_dvar( player, key + "_next", "" );
			bz_companions_set_arsenal_action( player, key + "_action", "MAXED", 5 );
		}
		else
		{
			bz_companions_set_client_dvar( player, key + "_next", "Next: " + next.label );
			bz_companions_set_arsenal_price( player, key + "_action", score, "UPGRADE ", next.price );
		}
	}
}

bz_companions_set_arsenal_price( player, key, score, action, price )
{
	if ( score < price )
	{
		bz_companions_set_arsenal_action( player, key, "NEED " + price, 2 );
	}
	else
	{
		bz_companions_set_arsenal_action( player, key, action + price, 1 );
	}
}

// Match the Station kit's locked, available, short and maxed states.
bz_companions_set_arsenal_action( player, key, label, state )
{
	bz_companions_set_client_dvar( player, key, label );
	bz_companions_set_client_dvar( player, key + "_state", state );
}

// Only sends changed values (each SetClientDvar is a reliable command).
bz_companions_set_client_dvar( player, key, val )
{
	if ( !IsDefined( player.bz_companion_dvars ) )
	{
		player.bz_companion_dvars = [];
	}
	if ( IsDefined( player.bz_companion_dvars[key] ) && player.bz_companion_dvars[key] == val )
	{
		return;
	}
	player.bz_companion_dvars[key] = val;
	player SetClientDvar( key, val );
}

// ---------------------------------------------------------------------------
// Squad HUD and shared tracking for Companion HUD elements
// ---------------------------------------------------------------------------

// "SQUAD 2: RIFLE LMG" in hire order (DOWN for one waiting for the next round), or "" without Companions.
bz_companions_get_hud_text( player )
{
	count = bz_companions_count_for_owner( player );
	if ( count <= 0 )
	{
		return "";
	}
	text = "SQUAD " + count + ":";
	for ( row = 1; row <= count; row++ )
	{
		comp = bz_companions_get_owned( player, row );
		label = comp.bz_tier_label;
		if ( comp.bz_down )
		{
			label = "DOWN";
		}
		text = text + " " + label;
	}
	return text;
}

// Right-hand lane below the Double-PaP badge (28 high at 68): the squad and its order on one line,
// "SQUAD 2: RIFLE LMG - FIRE AT WILL" (#407: one client HUD element, not two, under the 31-element cap).
bz_companions_squad_line( text, order_label )
{
	return text + " - " + order_label;
}

bz_companions_update_hud( player )
{
	text = bz_companions_get_hud_text( player );
	if ( text == "" )
	{
		bz_companions_destroy_hud( player );
		return;
	}
	if ( !IsDefined( player.bz_companion_hud ) )
	{
		player.bz_companion_hud = bz_companions_new_squad_hud( player, bz_get_hud_lane_y( 100 ) );
	}
	order_label = bz_companions_order_label( bz_companions_get_order( player ) );
	if ( !IsDefined( player.bz_companion_hud_text ) || player.bz_companion_hud_text != text ||
		!IsDefined( player.bz_companion_order_text ) || player.bz_companion_order_text != order_label )
	{
		player.bz_companion_hud SetText( bz_companions_squad_line( text, order_label ) );
		player.bz_companion_hud_text = text;
		player.bz_companion_order_text = order_label;
	}
}

bz_companions_new_squad_hud( player, y )
{
	hud = NewClientHudElem( player );
	hud.alignX = "right";
	hud.alignY = "top";
	hud.horzAlign = "right";
	hud.vertAlign = "top";
	hud.x = -12;
	hud.y = y;
	hud.foreground = true;
	hud.sort = 6;
	hud.hidewheninmenu = true;
	hud.fontScale = 1.15;
	hud.color = ( 1.0, 0.78, 0.35 );
	hud.alpha = 0.92;
	bz_companions_track_hud( hud );
	return hud;
}

bz_companions_destroy_hud( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	bz_companions_untrack_hud( player.bz_companion_hud );
	bz_companions_untrack_hud( player.bz_companion_prompt );
	player.bz_companion_hud = undefined;
	player.bz_companion_hud_text = undefined;
	player.bz_companion_order_text = undefined;
	player.bz_companion_prompt = undefined;
	player.bz_companion_prompt_text = undefined;
}

bz_companions_track_hud( hud )
{
	if ( !IsDefined( level.bz_companion_hud_elems ) )
	{
		level.bz_companion_hud_elems = [];
	}
	level.bz_companion_hud_elems[level.bz_companion_hud_elems.size] = hud;
}

bz_companions_untrack_hud( hud )
{
	if ( !IsDefined( hud ) )
	{
		return;
	}
	kept = [];
	for ( i = 0; IsDefined( level.bz_companion_hud_elems ) && i < level.bz_companion_hud_elems.size; i++ )
	{
		elem = level.bz_companion_hud_elems[i];
		if ( IsDefined( elem ) && elem != hud )
		{
			kept[kept.size] = elem;
		}
	}
	level.bz_companion_hud_elems = kept;
	hud Destroy();
}

// Companion HUD elements still tracked; the list only exists once an owner got one.
bz_companions_count_huds()
{
	if ( !IsDefined( level.bz_companion_hud_elems ) )
	{
		return 0;
	}
	return level.bz_companion_hud_elems.size;
}

// Live owners first, then any tracked element whose owner already left.
bz_companions_destroy_all_huds()
{
	players = GetPlayers();
	for ( i = 0; IsDefined( players ) && i < players.size; i++ )
	{
		bz_companions_destroy_hud( players[i] );
	}
	for ( i = 0; IsDefined( level.bz_companion_hud_elems ) && i < level.bz_companion_hud_elems.size; i++ )
	{
		if ( IsDefined( level.bz_companion_hud_elems[i] ) )
		{
			level.bz_companion_hud_elems[i] Destroy();
		}
	}
	level.bz_companion_hud_elems = [];
}

// ---------------------------------------------------------------------------
// Gated Live Phase 3 Self-Test (Only Runs When bz_test_p3_selftest == 1)
// ---------------------------------------------------------------------------

bz_companions_selftest_check( st, ok, label )
{
	if ( IsDefined( ok ) && ok )
	{
		st.passed = st.passed + 1;
		return true;
	}
	st.failed = st.failed + 1;
	if ( st.fail_list == "" )
	{
		st.fail_list = label;
	}
	else
	{
		st.fail_list = st.fail_list + "," + label;
	}
	return false;
}

// First of 8 yaw directions with a clear knee- and chest-height lane of len units over flat floor.
bz_companions_selftest_find_walk_dir( p, len )
{
	for ( k = 0; k < 8; k++ )
	{
		dir = AnglesToForward( ( 0, k * 45, 0 ) );
		end = p.origin + ( dir[0] * len, dir[1] * len, 0 );
		if ( !BulletTracePassed( p.origin + ( 0, 0, 16 ), end + ( 0, 0, 16 ), false, p ) )
		{
			continue;
		}
		if ( !BulletTracePassed( p.origin + ( 0, 0, 56 ), end + ( 0, 0, 56 ), false, p ) )
		{
			continue;
		}
		flat = true;
		for ( j = 1; j <= 4 && flat; j++ )
		{
			probe = p.origin + ( dir[0] * len * j / 4, dir[1] * len * j / 4, 0 );
			tr = BulletTrace( probe + ( 0, 0, 24 ), probe - ( 0, 0, 24 ), false, p );
			if ( !IsDefined( tr ) || !IsDefined( tr["fraction"] ) || tr["fraction"] >= 1.0 )
			{
				flat = false;
			}
			else if ( tr["position"][2] > p.origin[2] + 4 || tr["position"][2] < p.origin[2] - 4 )
			{
				flat = false;
			}
		}
		if ( flat )
		{
			return dir;
		}
	}
	return undefined;
}

// Every Companion standing with a health pool live zombies cannot empty. The real pool only matters for the
// forced down; a natural round start heals back to it, so pin again before each step that relies on this.
bz_companions_selftest_pin_health()
{
	for ( ci = 0; ci < level.bz_companions.size; ci++ )
	{
		c = level.bz_companions[ci];
		if ( c.bz_down )
		{
			c.bz_respawn_due = true;
			bz_companions_try_respawn( c );
		}
		c.bz_health = 100000;
	}
}

// Forces comp down and checks it one second later. A natural round start inside that second brings it back,
// which is not a failure: up to three tries.
bz_companions_selftest_force_down( p, comp )
{
	for ( attempt = 0; attempt < 3; attempt++ )
	{
		bz_companions_selftest_pin_health();
		bz_companions_damage( comp, comp.bz_health, "selftest" );
		shots_at_down = comp.bz_shots;
		wait( 1.0 );
		if ( !comp.bz_down )
		{
			continue;
		}
		chasing = 0;
		zombies = GetAiSpeciesArray( "axis", "all" );
		for ( zi = 0; IsDefined( zombies ) && zi < zombies.size; zi++ )
		{
			if ( IsDefined( zombies[zi].bz_companion_target ) && zombies[zi].bz_companion_target == comp )
			{
				chasing++;
			}
		}
		return comp.bz_health == 0 && comp.bz_shots == shots_at_down && chasing == 0 && p.bz_companion_hud_text == "SQUAD 3: DOWN SMG SMG";
	}
	return false;
}

bz_companions_run_selftest()
{
	level endon( "end_game" );

	p = undefined;
	elapsed = 0.0;
	while ( !IsDefined( p ) && elapsed < 20.0 )
	{
		players = GetPlayers();
		for ( i = 0; IsDefined( players ) && i < players.size; i++ )
		{
			if ( IsDefined( players[i] ) && IsAlive( players[i] ) )
			{
				p = players[i];
				break;
			}
		}
		if ( !IsDefined( p ) )
		{
			wait( 0.25 );
			elapsed = elapsed + 0.25;
		}
	}
	if ( !IsDefined( p ) )
	{
		bz_log_emit( "BZ_P3_SELFTEST_FAIL", "reasons=no_player" );
		return;
	}
	wait( 1.5 );

	st = SpawnStruct();
	st.passed = 0;
	st.failed = 0;
	st.fail_list = "";
	map_name = bz_get_map_name();
	p EnableInvulnerability();

	// 1. Insufficient points are refused without spawning.
	p.score = 500;
	poor = bz_companions_try_hire( p, "hire" );
	bz_companions_selftest_check( st, poor.status == "insufficient_points" && bz_companions_count_active() == 0, "hire_insufficient_refused" );

	// 2. Hire through the real Squad Station menu response path.
	p.score = 50000;
	bz_stations_on_menu_response( p, "bz_station_arsenal", "buy_companion:hire" );
	comp = level.bz_companions[0];
	hire_ok = bz_companions_count_active() == 1 && Int( p.score ) == 50000 - bz_companions_get_hire_price();
	bz_companions_selftest_check( st, hire_ok, "hire_via_arsenal_charges_points" );

	expected = bz_companions_get_character( map_name, 1 );
	model_ok = IsDefined( comp ) && comp.model == expected.body && comp.bz_contents_cleared;
	bz_companions_selftest_check( st, model_ok, "per_map_model" );

	// Shoot-through: an engine bullet trace across the Companion's chest must not hit it.
	shoot_through_ok = false;
	if ( IsDefined( comp ) )
	{
		chest = comp.origin + ( 0, 0, 48 );
		tr = BulletTrace( chest + ( 0, -40, 0 ), chest + ( 0, 40, 0 ), true, p );
		shoot_through_ok = !IsDefined( tr["entity"] ) || tr["entity"] != comp;
	}
	bz_companions_selftest_check( st, shoot_through_ok, "shoot_through_non_solid" );

	// 2b. Weapon tiers (#115): the Squad Station charges for one tier, swaps the weapon and updates the squad HUD.
	smg = bz_companions_get_tier( 1 );
	p.score = smg.price - 1;
	poor_up = bz_companions_try_buy( p, "upgrade_1" );
	upgrade_refused = poor_up.status == "insufficient_points" && IsDefined( comp ) && comp.bz_tier == 0;
	bz_companions_selftest_check( st, upgrade_refused, "upgrade_insufficient_refused" );
	p.score = 50000;
	bz_stations_on_menu_response( p, "bz_station_arsenal", "buy_companion:upgrade_1" );
	upgrade_ok = IsDefined( comp ) && comp.bz_tier == 1 && comp.bz_weapon == smg.weapon && Int( p.score ) == 50000 - smg.price;
	bz_companions_selftest_check( st, upgrade_ok, "upgrade_via_arsenal_charges_points" );
	hud_ok = IsDefined( p.bz_companion_hud ) && p.bz_companion_hud_text == "SQUAD 1: SMG";
	bz_companions_selftest_check( st, hud_ok, "squad_hud_count_and_tier" );

	// 3. Squad cap: solo fields exactly 3 Companions; the 4th hire is refused.
	r2 = bz_companions_try_hire( p, "hire" );
	r3 = bz_companions_try_hire( p, "hire" );
	r4 = bz_companions_try_hire( p, "hire" );
	cap_ok = r2.ok && r3.ok && r4.status == "squad_full" && bz_companions_count_active() == 3;
	bz_companions_selftest_check( st, cap_ok, "squad_cap_players_plus_companions_4" );
	// Arm the whole squad with the SMG tier so whichever Companion engages proves the upgrade fires.
	bz_companions_try_buy( p, "upgrade_2" );
	bz_companions_try_buy( p, "upgrade_3" );
	bz_companions_selftest_pin_health();

	// 3b. Visual capture hold: face the squad so the harness can screenshot it.
	if ( IsDefined( comp ) )
	{
		to_comp = VectorToAngles( comp.origin - p.origin );
		p SetPlayerAngles( ( 10, to_comp[1], 0 ) );
		wait( 0.75 );
		bz_log_emit( "COMPANION_VISUAL", "phase=squad_lineup;map=" + map_name );
		wait( 1.5 );
	}

	// 3c. Normal follow: walk the owner along a clear, flat lane in grounded 30u steps (below the
	// teleport jump) and expect the Companion to move along the trail without warping.
	walk_ok = false;
	walk_dir = undefined;
	if ( IsDefined( comp ) )
	{
		walk_dir = bz_companions_selftest_find_walk_dir( p, 260 );
		if ( IsDefined( walk_dir ) )
		{
			walk_start = p.origin;
			comp_start = comp.origin;
			warps_before_walk = comp.bz_warps;
			for ( wi = 1; wi <= 8; wi++ )
			{
				p SetOrigin( walk_start + ( walk_dir[0] * 30 * wi, walk_dir[1] * 30 * wi, 0 ) );
				wait( 0.2 );
			}
			wait( 2.0 );
			// The Companion must travel the trail past the owner's starting point, not just reach the first crumb.
			along = ( ( comp.origin[0] - walk_start[0] ) * walk_dir[0] ) + ( ( comp.origin[1] - walk_start[1] ) * walk_dir[1] );
			walk_ok = comp.bz_warps == warps_before_walk && Distance( comp.origin, comp_start ) > 40 && along > 60;
			p SetOrigin( walk_start );
			wait( 0.5 );
		}
	}
	bz_companions_selftest_check( st, walk_ok, "breadcrumb_walk_follow" );

	// 4. Follow + teleport catch-up: jump the owner to the farthest station and expect a warp.
	wait( 1.0 );
	start_org = p.origin;
	far_pos = undefined;
	far_dist = 0;
	if ( IsDefined( level.bz_station_list ) )
	{
		for ( si = 0; si < level.bz_station_list.size; si++ )
		{
			station = level.bz_station_list[si];
			fwd = AnglesToForward( station.angles );
			cand = station.origin + ( fwd[0] * 40, fwd[1] * 40, 4 );
			d = Distance( cand, start_org );
			if ( d > far_dist )
			{
				far_dist = d;
				far_pos = cand;
			}
		}
	}
	warp_ok = false;
	follow_dist = -1;
	if ( IsDefined( far_pos ) && far_dist > bz_companions_get_teleport_jump() )
	{
		warps_before = comp.bz_warps;
		p SetOrigin( far_pos );
		wait( 1.0 );
		follow_dist = Int( Distance( comp.origin, p.origin ) );
		warp_ok = comp.bz_warps > warps_before && follow_dist < 200;
		p SetOrigin( start_org );
		wait( 1.0 );
	}
	bz_companions_selftest_check( st, warp_ok, "teleport_catch_up" );

	// 5. Combat: Companions shoot live zombies with owner-credited MagicBullets. The owner is credited with a
	// Companion's kill (stock's kill count, so drops and Insta-Kill still work) but paid no points for it (#397).
	p.score = 10000;
	score_before = Int( p.score );
	kills_before = bz_companions_selftest_kill_count( p );
	shots_before = 0;
	hits_before = 0;
	comp_kills_before = 0;
	for ( ci = 0; ci < level.bz_companions.size; ci++ )
	{
		shots_before = shots_before + level.bz_companions[ci].bz_shots;
		hits_before = hits_before + level.bz_companions[ci].bz_bullet_hits;
		comp_kills_before = comp_kills_before + level.bz_companions[ci].bz_kills;
	}
	fired = false;
	hit = false;
	killed = false;
	waited = 0.0;
	staged = false;
	while ( waited < 45.0 && !( fired && hit && killed ) )
	{
		total_shots = 0;
		total_hits = 0;
		total_kills = 0;
		for ( ci = 0; ci < level.bz_companions.size; ci++ )
		{
			total_shots = total_shots + level.bz_companions[ci].bz_shots;
			total_hits = total_hits + level.bz_companions[ci].bz_bullet_hits;
			total_kills = total_kills + level.bz_companions[ci].bz_kills;
		}
		fired = total_shots > shots_before;
		hit = total_hits > hits_before;
		killed = total_kills > comp_kills_before;
		if ( !fired && !staged && waited >= 15.0 && IsDefined( walk_dir ) )
		{
			// Round-1 pathing can keep every zombie behind walls (Nacht): stage one live zombie
			// on the walk-checked open lane so the Companions' own targeting takes over.
			staged = bz_companions_selftest_stage_zombie( start_org + ( walk_dir[0] * 200, walk_dir[1] * 200, 0 ), start_org );
		}
		if ( !( fired && hit && killed ) )
		{
			wait( 0.5 );
			waited = waited + 0.5;
		}
	}
	if ( !fired )
	{
		bz_companions_selftest_combat_diag( p, waited );
	}
	bz_companions_selftest_check( st, fired, "companion_fired_magicbullet" );
	upgraded_fired = false;
	for ( ci = 0; ci < level.bz_companions.size; ci++ )
	{
		c = level.bz_companions[ci];
		if ( IsDefined( c.bz_fired_weapons ) && IsDefined( c.bz_fired_weapons[smg.weapon] ) )
		{
			upgraded_fired = true;
		}
	}
	bz_companions_selftest_check( st, upgraded_fired, "upgraded_weapon_fired" );
	// Stock reports a kill on the zombie's own think, after the blow: let it land before reading the score.
	wait( 0.5 );
	kills_credited = bz_companions_selftest_kill_count( p ) - kills_before;
	points_gained = Int( p.score ) - score_before;
	bz_companions_selftest_check( st, killed && kills_credited > 0, "owner_credited_companion_kill" );
	bz_companions_selftest_check( st, hit && points_gained == 0, "owner_paid_no_points" );

	// 5b. Visual capture of the most recent shooter holding its stand-fire pose.
	shooter = undefined;
	for ( ci = 0; ci < level.bz_companions.size; ci++ )
	{
		c = level.bz_companions[ci];
		if ( IsDefined( c.bz_last_shot_ms ) && ( !IsDefined( shooter ) || c.bz_last_shot_ms > shooter.bz_last_shot_ms ) )
		{
			shooter = c;
		}
	}
	if ( IsDefined( shooter ) )
	{
		to_shooter = VectorToAngles( shooter.origin - p.origin );
		p SetPlayerAngles( ( 10, to_shooter[1], 0 ) );
		shooter.bz_fire_anim_until = GetTime() + 3000;
		wait( 0.5 );
		bz_log_emit( "COMPANION_VISUAL", "phase=firing;map=" + map_name );
		wait( 1.5 );
		// Then its post-shot aim hold.
		shooter.bz_fire_anim_until = 0;
		shooter.bz_aim_until = GetTime() + 3000;
		wait( 0.5 );
		bz_log_emit( "COMPANION_VISUAL", "phase=aiming;map=" + map_name );
		wait( 0.5 );
	}

	// 5c. Every pose was driven: idle (spawn), run (walk-follow), fire (combat).
	anims_ok = IsDefined( level.bz_companion_anim_seen ) && IsDefined( level.bz_companion_anim_seen["idle"] ) && IsDefined( level.bz_companion_anim_seen["run"] ) && IsDefined( level.bz_companion_anim_seen["fire"] );
	bz_companions_selftest_check( st, anims_ok, "anim_states_idle_run_fire" );

	// 5d. Forced down (#116): hidden, silent, no zombie left chasing it, HUD shows it.
	down_ok = false;
	respawn_ok = false;
	if ( IsDefined( comp ) )
	{
		down_ok = bz_companions_selftest_force_down( p, comp );
		bz_companions_selftest_check( st, down_ok, "forced_down_hidden_not_firing" );

		// 5e. Round-start respawn: beside the owner, same tier and weapon, full health.
		bz_companions_on_round_start( level.round_number );
		wait( 0.3 );
		respawn_ok = !comp.bz_down && comp.bz_tier == 1 && comp.bz_weapon == smg.weapon && Distance( comp.origin, p.origin ) < 200 && p.bz_companion_hud_text == "SQUAD 3: SMG SMG SMG";
	}
	else
	{
		bz_companions_selftest_check( st, false, "forced_down_hidden_not_firing" );
	}
	bz_companions_selftest_check( st, respawn_ok, "round_start_respawn_keeps_tier" );
	if ( respawn_ok )
	{
		bz_log_emit( "COMPANION_VISUAL", "phase=respawned;map=" + map_name );
		wait( 1.0 );
	}

	// 6. Cleanup: releasing the owner leaves zero Companion entities.
	removed = bz_companions_release_owner( p, "selftest" );
	cleanup_ok = removed == 3 && bz_companions_count_active() == 0 && !IsDefined( comp ) && !IsDefined( p.bz_companion_hud ) && bz_companions_count_huds() == 0;
	bz_companions_selftest_check( st, cleanup_ok, "release_cleanup" );

	p DisableInvulnerability();

	if ( st.failed == 0 )
	{
		fields = [];
		fields[0] = bz_log_kv( "map", map_name );
		fields[1] = bz_log_kv( "checks", st.passed );
		fields[2] = bz_log_kv( "model", expected.body );
		fields[3] = bz_log_kv( "cap", 3 );
		fields[4] = bz_log_kv( "follow_dist", follow_dist );
		fields[5] = bz_log_kv( "points", points_gained );
		fields[6] = bz_log_kv( "cleanup", bz_bool_int( cleanup_ok ) );
		fields[7] = bz_log_kv( "staged", bz_bool_int( staged ) );
		fields[8] = bz_log_kv( "upgrade", smg.weapon );
		fields[9] = bz_log_kv( "down", bz_bool_int( down_ok ) );
		fields[10] = bz_log_kv( "respawn", bz_bool_int( respawn_ok ) );
		fields[11] = bz_log_kv( "kills", kills_credited );
		bz_log_emit( "BZ_P3_SELFTEST_PASS", bz_log_join( fields ) );
	}
	else
	{
		ffields = [];
		ffields[0] = bz_log_kv( "map", map_name );
		ffields[1] = bz_log_kv( "passed", st.passed );
		ffields[2] = bz_log_kv( "failed", st.failed );
		ffields[3] = bz_log_kv( "reasons", st.fail_list );
		ffields[4] = bz_log_kv( "points", points_gained );
		ffields[5] = bz_log_kv( "kills", kills_credited );
		bz_log_emit( "BZ_P3_SELFTEST_FAIL", bz_log_join( ffields ) );
	}
}

// ---------------------------------------------------------------------------
// Local Forwarding Helpers (Reduce WaW 1.7 Compiler Precache Entries)
// ---------------------------------------------------------------------------

bz_companions_enabled()
{
	return maps\_bz_hooks::bz_companions_enabled();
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

bz_get_player_label( player )
{
	return maps\_bz_hooks::bz_get_player_label( player );
}

bz_bool_int( flag )
{
	return maps\_bz_hooks::bz_bool_int( flag );
}

bz_get_map_name()
{
	return maps\_bz_hooks::bz_get_map_name();
}

bz_get_hud_lane_y( base_y )
{
	return maps\_bz_hooks::bz_get_hud_lane_y( base_y );
}

bz_is_spawning_dog( ent )
{
	return maps\_bz_hooks::bz_is_spawning_dog( ent );
}

bz_is_dog_entity( ent )
{
	return maps\_bz_hooks::bz_is_dog_entity( ent );
}

bz_stations_on_menu_response( player, menu, response )
{
	return maps\_bz_stations::bz_stations_on_menu_response( player, menu, response );
}
