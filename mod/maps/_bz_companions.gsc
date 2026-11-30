// Base Zombies Phase 3 Scripted Squad Companions (Call of Duty: WaW 1.7).
// Implements Base Zombies ADR-0002 under Feature Gate "companions" (Enhanced Mode only):
//   - Hire a Companion at the Arsenal & Squad Station (buy_companion:hire).
//   - Non-solid script_model built from per-map precached stock character models
//     (Ultimis Heroes on Der Riese / Shi No Numa, US Marine player bodies on Nacht / Verrueckt):
//     SetModel() and Attach() first, then SetContents( 0 ) + NotSolid().
//   - Follows its owner along the owner's breadcrumb trail, warping behind the owner
//     after teleports (Der Riese teleporters, Portal Grenade) or when stranded.
//   - Fires a stock weapon of the current map at the nearest visible zombie via 4-argument
//     MagicBullet( weapon, muzzle, target, owner ) so the engine credits the owner. Bullet-class weapons
//     only: the engine refuses projectile classes, so the Wonder tier holds the Ray Gun, fires the LMG's
//     weapon and adds scripted owner-credited impact damage to zombies (players are never touched).
//   - Squad cap: active players + active Companions <= 4.
//   - Zero entities left behind on owner disconnect or end_game.
//   - Stock player-body xanims on the script_model (#114) through the mod.ff "bz_companion" animtree:
//     idle when stationary, run while following, ADS pose plus torso shot when shooting.
//   - Weapon tiers SMG -> Rifle -> LMG -> Wonder (#115), bought per Companion (buy_companion:upgrade_1..3),
//     kept on the Companion for the match, priced and resolved per Stock Map in _bz_rules.
//   - Squad HUD (#115): one ASCII client element per owner, tracked for zero leaks.
//   - Deferred to later Phase 3 tickets: damage / down / round respawn and co-op cap reconciliation (#116),
//     Enhanced Mode menu defaults and the ADR-0007 bz_companion_rig attachment (#117).
//
// Strictly WaW 1.7 GSC compliant:
//   - Indexed for-loops only (zero foreach).
//   - Zero endon() inside synchronous hooks or tick helpers; waits live in child threads.
//   - Zero LoadFX() calls and zero custom models.
//   - Cross-file references kept minimal (forwarding helpers at the bottom of the file).

#using_animtree( "bz_companion" );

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

	bz_register_hook( "init", ::bz_companions_on_init, "companions" );
	bz_register_hook( "player_connect", ::bz_companions_on_player_connect, "companions" );
	bz_register_hook( "end_game", ::bz_companions_on_end_game, "companions" );
}

// ---------------------------------------------------------------------------
// Tunables
// ---------------------------------------------------------------------------

bz_companions_get_hire_price()
{
	return 2000;
}

bz_companions_get_squad_cap()
{
	return 4;
}

// Companions an owner can field (solo: cap minus the player), and the Arsenal upgrade rows.
bz_companions_get_max_rows()
{
	return 3;
}

// The current map's weapon tier; undefined past the last tier.
bz_companions_get_tier( tier )
{
	return maps\_bz_rules::bz_get_companion_tier( tier, bz_get_map_name() );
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

// Shots in a row without a confirmed hit before COMPANION_NO_HIT is logged.
bz_companions_get_miss_streak()
{
	return 10;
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
		level.bz_companion_seq = 0;
	}
}

bz_companions_on_init()
{
	bz_companions_ensure_level_tables();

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
	bz_companions_sync_status_all();
	player thread bz_companions_watch_owner_disconnect();
}

bz_companions_watch_owner_disconnect()
{
	self waittill( "disconnect" );
	bz_companions_on_owner_disconnect( self );
}

bz_companions_on_owner_disconnect( player )
{
	bz_companions_release_owner( player, "disconnect" );
	bz_companions_destroy_hud( player );
	// The squad count changed even when this player owned no Companions.
	bz_companions_sync_status_all();
}

bz_companions_on_end_game()
{
	bz_companions_ensure_level_tables();
	removed = bz_companions_release_all( "end_game" );
	bz_companions_destroy_all_huds();
	fields = [];
	fields[0] = bz_log_kv( "removed", removed );
	bz_log_emit( "COMPANION_CLEANUP", bz_log_join( fields ) );
}

// ---------------------------------------------------------------------------
// Squad Cap
// ---------------------------------------------------------------------------

bz_companions_count_active_players()
{
	count = 0;
	players = GetPlayers();
	if ( !IsDefined( players ) )
	{
		return 0;
	}
	for ( i = 0; i < players.size; i++ )
	{
		if ( IsDefined( players[i] ) )
		{
			count++;
		}
	}
	return count;
}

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

// The owner's Companion shown on Arsenal upgrade row 1..3 (hire order), or undefined.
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

// ---------------------------------------------------------------------------
// Hiring (Arsenal & Squad Station)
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

// Arsenal dispatch: buy_companion:hire and buy_companion:upgrade_1..3 (one tier per purchase).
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

	comp = bz_companions_spawn( player );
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
	comp.bz_fire_interval_ms = spec.fire_interval_ms;
	comp.bz_impact_damage = spec.impact_damage;
	comp.bz_splash_damage = spec.splash_damage;
	comp.bz_splash_radius = spec.splash_radius;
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
	}
	// Order matters: contents must be cleared after SetModel() and every Attach().
	comp SetContents( 0 );
	comp NotSolid();
	comp.bz_contents_cleared = true;
}

// ---------------------------------------------------------------------------
// Per-Map Stock Character Models (0 custom models)
// ---------------------------------------------------------------------------

bz_companions_uses_ultimis( map_name )
{
	return map_name == "nazi_zombie_factory" || map_name == "nazi_zombie_sumpf";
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
		ch.attach[2] = "char_usa_raider_gear2";
	}
	else if ( idx == 1 )
	{
		ch.body = "char_usa_marine_player_body2_1";
		ch.attach[0] = "char_usa_marine_head2_2";
		ch.attach[1] = "char_usa_raider_helm2";
		ch.attach[2] = "char_usa_raider_gear3";
	}
	else if ( idx == 2 )
	{
		ch.body = "char_usa_marine_player_body1_1";
		ch.attach[0] = "char_usa_marine_head3_3";
		ch.attach[1] = "char_usa_raider_helm2";
		ch.attach[2] = "char_usa_raider_gear2";
	}
	else
	{
		ch.body = "char_usa_marine_player_body2_1";
		ch.attach[0] = "char_usa_marine_head4_4";
		ch.attach[1] = "char_usa_raider_helm1";
		ch.attach[2] = "char_usa_raider_gear3";
	}
	ch.display_name = "Marine " + ( idx + 1 );
	return ch;
}

// ---------------------------------------------------------------------------
// Spawn / Release
// ---------------------------------------------------------------------------

bz_companions_spawn( owner )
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
	comp UseAnimTree( #animtree );
	comp SetAnim( %bz_companion_legs, 1.0, 0, 1.0 );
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
	// Last attachment: the SMG tier's world model in the right hand, then contents are cleared.
	bz_companions_set_tier( comp, 0 );
	bz_companions_swap_weapon_model( comp );

	level.bz_companion_seq++;
	comp.bz_companion_id = level.bz_companion_seq;
	comp.bz_owner = owner;
	comp.bz_slot = slot;
	comp.bz_display_name = ch.display_name;
	comp.bz_next_fire_ms = 0;
	comp.bz_shots = 0;
	comp.bz_bullet_hits = 0;
	comp.bz_crumb_gen = bz_companions_get_crumb_gen( owner );
	comp.bz_next_crumb_seq = bz_companions_get_latest_crumb_seq( owner );
	comp.bz_warps = 0;
	bz_companions_set_anim_state( comp, "idle", false, false );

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
	return comp;
}

bz_companions_remove_at( idx, reason )
{
	comp = level.bz_companions[idx];
	if ( IsDefined( comp ) )
	{
		fields = [];
		fields[0] = bz_log_kv( "id", comp.bz_companion_id );
		fields[1] = bz_log_kv( "reason", reason );
		bz_log_emit( "COMPANION_REMOVE", bz_log_join( fields ) );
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
	return base;
}

bz_companions_warp( comp, reason )
{
	owner = comp.bz_owner;
	pos = bz_companions_get_warp_pos( owner, comp.bz_slot );
	comp.origin = pos;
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
	if ( !IsDefined( owner ) || !IsDefined( owner.origin ) )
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
		dest = ground["position"];
	}

	bz_companions_face( comp, dest );
	comp MoveTo( dest, dt );
	return "move";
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

// Chest-height muzzle shared by the visibility trace and the shot, so the ray never starts
// past nearby cover (the non-solid model can't block its own MagicBullet).
bz_companions_get_muzzle( comp )
{
	return comp.origin + ( 0, 0, 52 );
}

bz_companions_get_aim_point( target )
{
	// Hellhounds and crawlers (legs gibbed off) are low: a chest-height shot passes over them.
	if ( bz_is_dog_entity( target ) || ( IsDefined( target.has_legs ) && !target.has_legs ) )
	{
		return target.origin + ( 0, 0, 20 );
	}
	return target.origin + ( 0, 0, 44 );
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
			if ( d <= bz_companions_get_engage_range() && bz_companions_line_clear( bz_companions_get_muzzle( c ), bz_companions_get_aim_point( z ), c ) )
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

bz_companions_find_target( comp )
{
	zombies = GetAiSpeciesArray( "axis", "all" );
	if ( !IsDefined( zombies ) )
	{
		return undefined;
	}
	best = undefined;
	best_dist = bz_companions_get_engage_range();
	muzzle = bz_companions_get_muzzle( comp );
	for ( i = 0; i < zombies.size; i++ )
	{
		z = zombies[i];
		// Hellhounds still spawning are hidden and cannot be hurt.
		if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) || bz_is_spawning_dog( z ) )
		{
			continue;
		}
		d = Distance( comp.origin, z.origin );
		if ( d > best_dist )
		{
			continue;
		}
		if ( !bz_companions_line_clear( muzzle, bz_companions_get_aim_point( z ), comp ) )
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
bz_companions_note_bullet( comp, target, health_before )
{
	health_after = bz_companions_get_health( target );
	if ( health_after < health_before )
	{
		comp.bz_bullet_hits++;
		comp.bz_miss_streak = 0;
		bz_companions_log_hit( comp, "bullet", health_before - health_after, 1, bz_bool_int( health_after <= 0 ) );
		return;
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
		zombie DoDamage( damage, point, owner, undefined, "riflebullet" );
		after = bz_companions_get_health( zombie );
	}
	return before - after;
}

// Resolves the Wonder shot of an earlier tick: the target, then up to six visible zombies around the
// impact. A tick after the bullet, so the engine's hit callback for the bullet has already run.
bz_companions_tick_impact( comp, now_ms )
{
	if ( !IsDefined( comp.bz_impact_ms ) || now_ms <= comp.bz_impact_ms )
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

	zombies = GetAiSpeciesArray( "axis", "all" );
	dealt = 0;
	hurt = 0;
	killed = 0;
	splashed = 0;
	for ( i = 0; IsDefined( zombies ) && i < zombies.size; i++ )
	{
		z = zombies[i];
		if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) || bz_is_spawning_dog( z ) )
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
		if ( lost > 0 )
		{
			dealt = dealt + lost;
			hurt++;
			if ( bz_companions_get_health( z ) <= 0 )
			{
				killed++;
			}
		}
	}
	if ( hurt > 0 )
	{
		bz_companions_log_hit( comp, "impact", dealt, hurt, killed );
	}
}

// One combat step at time now_ms. Returns the target fired at, or undefined.
bz_companions_tick_combat( comp, now_ms )
{
	bz_companions_tick_impact( comp, now_ms );
	if ( !IsDefined( comp.bz_owner ) || now_ms < comp.bz_next_fire_ms )
	{
		return undefined;
	}
	target = bz_companions_find_target( comp );
	if ( !IsDefined( target ) )
	{
		return undefined;
	}

	muzzle = bz_companions_get_muzzle( comp );
	aim = bz_companions_get_aim_point( target );
	bz_companions_face( comp, target.origin );
	dist = Int( Distance( comp.origin, target.origin ) );
	if ( comp.bz_impact_damage > 0 )
	{
		comp.bz_impact_ms = now_ms;
		comp.bz_impact_target = target;
		comp.bz_impact_point = aim;
		comp.bz_impact_origin = target.origin;
	}
	health_before = bz_companions_get_health( target );
	MagicBullet( comp.bz_fire_weapon, muzzle, aim, comp.bz_owner );
	comp.bz_next_fire_ms = now_ms + comp.bz_fire_interval_ms;
	comp.bz_shots++;
	comp.bz_last_shot_ms = now_ms;
	comp.bz_fire_anim_until = now_ms + bz_companions_get_fire_pose_ms();
	comp.bz_aim_until = now_ms + bz_companions_get_aim_hold_ms();
	comp.bz_fire_restart = true;

	// The weapon call was made, not that it hit anything: COMPANION_HIT reports that. Keyed by the
	// weapon in hand because the LMG and Wonder tiers call the same one.
	if ( !IsDefined( comp.bz_fired_weapons ) )
	{
		comp.bz_fired_weapons = [];
	}
	if ( !IsDefined( comp.bz_fired_weapons[comp.bz_weapon] ) )
	{
		comp.bz_fired_weapons[comp.bz_weapon] = true;
		fields = [];
		fields[0] = bz_log_kv( "id", comp.bz_companion_id );
		fields[1] = bz_log_kv( "owner", bz_get_player_label( comp.bz_owner ) );
		fields[2] = bz_log_kv( "weapon", comp.bz_fire_weapon );
		fields[3] = bz_log_kv( "held", comp.bz_weapon );
		fields[4] = bz_log_kv( "dist", dist );
		bz_log_emit( "COMPANION_FIRE", bz_log_join( fields ) );
	}
	bz_companions_note_bullet( comp, target, health_before );
	return target;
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

bz_companions_get_anim( state )
{
	if ( state == "run" )
	{
		return %pb_combatrun_forward_loop_rifles;
	}
	if ( state == "aim" || state == "fire" )
	{
		return %pb_stand_ads;
	}
	return %pb_stand_alert;
}

// Legs-branch pose name (aim and fire share the ADS legs; fire adds the torso shot).
bz_companions_get_legs_name( state )
{
	if ( state == "run" )
	{
		return "pb_combatrun_forward_loop_rifles";
	}
	if ( state == "aim" || state == "fire" )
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
	return bz_companions_get_legs_name( state );
}

// Companion bodies are player-character models, so they take the stock player-body
// (multiplayer.atr) split: a full-body pb_ pose on the legs branch (SetAnimKnob fades its
// siblings, 0.2s) plus the pt_ torso shot layered per bone for 600ms after each shot (over the
// run loop too), knob-restarted for each new shot. AI generic_human xanims bend the player skeleton, so they are not used.
bz_companions_set_anim_state( comp, state, shot, torso_on )
{
	prev = comp.bz_anim_state;
	torso_was_on = IsDefined( comp.bz_torso_on ) && comp.bz_torso_on;
	if ( IsDefined( prev ) && prev == state && !shot && torso_on == torso_was_on )
	{
		return;
	}
	if ( !IsDefined( prev ) || bz_companions_get_legs_name( prev ) != bz_companions_get_legs_name( state ) )
	{
		comp SetAnimKnob( bz_companions_get_anim( state ), 1.0, 0.2, 1.0 );
	}
	if ( shot || ( torso_on && !torso_was_on ) )
	{
		comp SetAnim( %bz_companion_torso, 1.0, 0.05, 1.0 );
		comp SetAnimKnobRestart( %pt_stand_shoot_ads, 1.0, 0.05, 1.0 );
	}
	else if ( !torso_on && torso_was_on )
	{
		comp ClearAnim( %bz_companion_torso, 0.2 );
	}
	comp.bz_torso_on = torso_on || shot;
	comp.bz_anim_state = state;

	if ( !IsDefined( level.bz_companion_anim_seen ) )
	{
		level.bz_companion_anim_seen = [];
	}
	if ( !IsDefined( level.bz_companion_anim_seen[state] ) )
	{
		level.bz_companion_anim_seen[state] = true;
		fields = [];
		fields[0] = bz_log_kv( "id", comp.bz_companion_id );
		fields[1] = bz_log_kv( "state", state );
		fields[2] = bz_log_kv( "anim", bz_companions_get_anim_name( state ) );
		bz_log_emit( "COMPANION_ANIM", bz_log_join( fields ) );
	}
}

// Picks the pose for this tick: run while following, else the fire pose just after a shot,
// else an aim hold while a target was recently engaged, else idle.
bz_companions_tick_anim( comp, follow_result, now_ms )
{
	state = "idle";
	if ( follow_result == "move" )
	{
		state = "run";
	}
	else if ( IsDefined( comp.bz_fire_anim_until ) && now_ms < comp.bz_fire_anim_until )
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
	torso_on = IsDefined( comp.bz_fire_anim_until ) && now_ms < comp.bz_fire_anim_until;
	bz_companions_set_anim_state( comp, state, shot, torso_on );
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
		// Every Companion samples (idempotent within a frame) so losing one never stalls the trail.
		bz_companions_sample_owner( self.bz_owner );
		follow_result = bz_companions_tick_follow( self, dt );
		now_ms = GetTime();
		bz_companions_tick_combat( self, now_ms );
		bz_companions_tick_anim( self, follow_result, now_ms );
		wait( dt );
	}
}

// ---------------------------------------------------------------------------
// Station UI Status
// ---------------------------------------------------------------------------

bz_companions_get_status_text( player )
{
	text = "Squad " + bz_companions_count_squad() + "/" + bz_companions_get_squad_cap() + " - Your Companions: " + bz_companions_count_for_owner( player );
	if ( bz_companions_get_open_slots() <= 0 )
	{
		return text + " - Squad full";
	}
	return text + " - Hire for " + bz_companions_get_hire_price() + " pts";
}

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
			players[i] SetClientDvar( "ui_bz_companion_status", bz_companions_get_status_text( players[i] ) );
			for ( row = 1; row <= bz_companions_get_max_rows(); row++ )
			{
				bz_companions_set_client_dvar( players[i], "ui_bz_companion_up" + row, bz_companions_get_upgrade_text( players[i], row ) );
			}
			bz_companions_update_hud( players[i] );
		}
	}
}

// Arsenal upgrade row text: the Companion's current tier, the next tier and its price.
bz_companions_get_upgrade_text( player, row )
{
	comp = bz_companions_get_owned( player, row );
	if ( !IsDefined( comp ) )
	{
		return "No Companion";
	}
	next = bz_companions_get_tier( comp.bz_tier + 1 );
	if ( !IsDefined( next ) )
	{
		return comp.bz_display_name + ": " + comp.bz_tier_label + " (MAX)";
	}
	return comp.bz_display_name + ": " + comp.bz_tier_label + " to " + next.label + " (" + next.price + ")";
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
// Squad HUD (one ASCII client element per owner)
// ---------------------------------------------------------------------------

// "SQUAD 2: SMG LMG" in hire order, or "" without Companions.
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
		text = text + " " + comp.bz_tier_label;
	}
	return text;
}

// Right-hand lane below the Double-PaP badge (28 high at 68).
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
		hud = NewClientHudElem( player );
		hud.alignX = "right";
		hud.alignY = "top";
		hud.horzAlign = "right";
		hud.vertAlign = "top";
		hud.x = -12;
		hud.y = bz_get_hud_lane_y( 100 );
		hud.foreground = true;
		hud.sort = 6;
		hud.hidewheninmenu = true;
		hud.fontScale = 1.15;
		hud.color = ( 1.0, 0.78, 0.35 );
		hud.alpha = 0.92;
		player.bz_companion_hud = hud;
		player.bz_companion_hud_text = "";
		if ( !IsDefined( level.bz_companion_hud_elems ) )
		{
			level.bz_companion_hud_elems = [];
		}
		level.bz_companion_hud_elems[level.bz_companion_hud_elems.size] = hud;
	}
	if ( player.bz_companion_hud_text != text )
	{
		player.bz_companion_hud SetText( text );
		player.bz_companion_hud_text = text;
	}
}

bz_companions_destroy_hud( player )
{
	if ( !IsDefined( player ) || !IsDefined( player.bz_companion_hud ) )
	{
		return;
	}
	hud = player.bz_companion_hud;
	player.bz_companion_hud = undefined;
	player.bz_companion_hud_text = undefined;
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

// Squad HUD elements still tracked; the list only exists once an owner got one.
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

	// 2. Hire through the real Arsenal & Squad Station menu response path.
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

	// 2b. Weapon tiers (#115): the Arsenal charges for one tier, swaps the weapon and updates the squad HUD.
	rifle = bz_companions_get_tier( 1 );
	p.score = rifle.price - 1;
	poor_up = bz_companions_try_buy( p, "upgrade_1" );
	upgrade_refused = poor_up.status == "insufficient_points" && IsDefined( comp ) && comp.bz_tier == 0;
	bz_companions_selftest_check( st, upgrade_refused, "upgrade_insufficient_refused" );
	p.score = 50000;
	bz_stations_on_menu_response( p, "bz_station_arsenal", "buy_companion:upgrade_1" );
	upgrade_ok = IsDefined( comp ) && comp.bz_tier == 1 && comp.bz_weapon == rifle.weapon && Int( p.score ) == 50000 - rifle.price;
	bz_companions_selftest_check( st, upgrade_ok, "upgrade_via_arsenal_charges_points" );
	hud_ok = IsDefined( p.bz_companion_hud ) && p.bz_companion_hud_text == "SQUAD 1: RIFLE";
	bz_companions_selftest_check( st, hud_ok, "squad_hud_count_and_tier" );

	// 3. Squad cap: solo fields exactly 3 Companions; the 4th hire is refused.
	r2 = bz_companions_try_hire( p, "hire" );
	r3 = bz_companions_try_hire( p, "hire" );
	r4 = bz_companions_try_hire( p, "hire" );
	cap_ok = r2.ok && r3.ok && r4.status == "squad_full" && bz_companions_count_active() == 3;
	bz_companions_selftest_check( st, cap_ok, "squad_cap_players_plus_companions_4" );
	// Arm the whole squad with the Rifle tier so whichever Companion engages proves the upgrade fires.
	bz_companions_try_buy( p, "upgrade_2" );
	bz_companions_try_buy( p, "upgrade_3" );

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

	// 5. Combat: Companions shoot live zombies with owner-attributed MagicBullet points.
	p.score = 10000;
	score_before = Int( p.score );
	shots_before = 0;
	for ( ci = 0; ci < level.bz_companions.size; ci++ )
	{
		shots_before = shots_before + level.bz_companions[ci].bz_shots;
	}
	fired = false;
	scored = false;
	waited = 0.0;
	staged = false;
	while ( waited < 45.0 && !( fired && scored ) )
	{
		total_shots = 0;
		for ( ci = 0; ci < level.bz_companions.size; ci++ )
		{
			total_shots = total_shots + level.bz_companions[ci].bz_shots;
		}
		fired = total_shots > shots_before;
		scored = Int( p.score ) > score_before;
		if ( !fired && !staged && waited >= 15.0 && IsDefined( walk_dir ) )
		{
			// Round-1 pathing can keep every zombie behind walls (Nacht): stage one live zombie
			// on the walk-checked open lane so the Companions' own targeting takes over.
			staged = bz_companions_selftest_stage_zombie( start_org + ( walk_dir[0] * 200, walk_dir[1] * 200, 0 ), start_org );
		}
		if ( !( fired && scored ) )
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
		if ( IsDefined( c.bz_fired_weapons ) && IsDefined( c.bz_fired_weapons[rifle.weapon] ) )
		{
			upgraded_fired = true;
		}
	}
	bz_companions_selftest_check( st, upgraded_fired, "upgraded_weapon_fired" );
	bz_companions_selftest_check( st, scored, "owner_credited_points" );
	points_gained = Int( p.score ) - score_before;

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
		fields[8] = bz_log_kv( "upgrade", rifle.weapon );
		bz_log_emit( "BZ_P3_SELFTEST_PASS", bz_log_join( fields ) );
	}
	else
	{
		ffields = [];
		ffields[0] = bz_log_kv( "map", map_name );
		ffields[1] = bz_log_kv( "passed", st.passed );
		ffields[2] = bz_log_kv( "failed", st.failed );
		ffields[3] = bz_log_kv( "reasons", st.fail_list );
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
