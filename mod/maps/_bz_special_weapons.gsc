// Base Zombies Phase 2 Special Weapons Runtime (Call of Duty: WaW 1.7).
// Implements under Feature Gate "elements" per Base Zombies ADR-0003:
//   - Melee Slot (ADR-0006, ADR-0011): one melee weapon at a time, bought from wall buys.
//   - War Club: Melee Slot swing viewmodel, cleave and knockback smash with BulletTrace wall
//     safety; Brawler II turns it into the heavy smash (wider cone and radius, harder knockback).
//   - Multi-Crossbow (bz_multi_crossbow): 3-bolt sticky explosive spread.
//   - Blade Boomerang (bz_blade_boomerang): Melee Slot throwable. The melee input throws it; while
//     it is in flight melee falls back to the basic knife.
//   - Portal Grenade: Coop-safe ActionSlot 2 weapon (ADR-0006) squad warp.
//   - Top-right ASCII HUD badge on lane y = bz_get_hud_lane_y(68) with zero leaks.
//
// Strictly WaW 1.7 GSC compliant:
//   - Indexed for-loops only (zero foreach).
//   - Zero endon() inside synchronous hooks or testable helpers; all endon()/waittill()
//     live strictly inside dedicated child watcher threads.
//   - Zero LoadFX() calls (strictly reuses already-loaded stock level._effect keys).
//   - ASCII-only HUD strings and BZ_EVENT telemetry.

// ---------------------------------------------------------------------------
// Idempotent Hook Registration (Gate: "elements")
// ---------------------------------------------------------------------------

bz_special_weapons_register()
{
	if ( IsDefined( level.bz_special_weapons_registered ) && level.bz_special_weapons_registered )
	{
		return;
	}
	level.bz_special_weapons_registered = true;

	bz_register_hook( "pre_init", ::bz_special_on_pre_init, "elements" );
	bz_register_hook( "init", ::bz_special_on_init, "elements" );
	bz_register_hook( "player_connect", ::bz_special_on_player_connect, "elements" );
	bz_register_hook( "player_spawned", ::bz_special_on_player_spawned, "elements" );
	bz_register_hook( "player_revive_settled", ::bz_special_on_player_revive_settled, "elements" );
	bz_register_hook( "round_start", ::bz_special_on_round_start, "elements" );
	bz_register_hook( "item_purchased", ::bz_special_on_item_purchased, "elements" );
	bz_register_hook( "weapon_fired", ::bz_special_on_weapon_fired, "elements" );
	bz_register_hook( "actor_damage", ::bz_special_on_actor_damage, "elements" );
	bz_register_hook( "player_downed", ::bz_special_update_hud, "elements" );
	bz_register_hook( "end_game", ::bz_special_on_end_game, "elements" );
}

// ---------------------------------------------------------------------------
// Shared Tables, Entity Tracking, Round/FX Helpers
// ---------------------------------------------------------------------------

bz_special_ensure_level_tables()
{
	if ( !IsDefined( level.bz_special_entities ) )
	{
		level.bz_special_entities = [];
	}
	if ( !IsDefined( level.bz_special_hud_elems ) )
	{
		level.bz_special_hud_elems = [];
	}
	if ( !IsDefined( level.bz_special_portals ) )
	{
		level.bz_special_portals = [];
	}
}

bz_special_track_entity( ent )
{
	if ( !IsDefined( ent ) )
	{
		return;
	}
	bz_special_ensure_level_tables();
	level.bz_special_entities[level.bz_special_entities.size] = ent;
}

bz_special_untrack_and_delete_entity( ent )
{
	if ( !IsDefined( ent ) )
	{
		return false;
	}
	if ( IsDefined( ent.bz_special_deleted ) && ent.bz_special_deleted )
	{
		return false;
	}
	ent.bz_special_deleted = true;

	if ( IsDefined( level.bz_special_entities ) )
	{
		kept = [];
		for ( i = 0; i < level.bz_special_entities.size; i++ )
		{
			cur = level.bz_special_entities[i];
			if ( IsDefined( cur ) && cur != ent )
			{
				kept[kept.size] = cur;
			}
		}
		level.bz_special_entities = kept;
	}

	// Disconnect and end_game also delete portals without going through close_portal.
	if ( IsDefined( ent.bz_special_kind ) && ent.bz_special_kind == "portal" && IsDefined( level.bz_special_portals ) )
	{
		ent.bz_active = false;
		kept_portals = [];
		for ( i = 0; i < level.bz_special_portals.size; i++ )
		{
			cur_p = level.bz_special_portals[i];
			if ( IsDefined( cur_p ) && cur_p != ent )
			{
				kept_portals[kept_portals.size] = cur_p;
			}
		}
		level.bz_special_portals = kept_portals;
	}
	ent Delete();
	return true;
}

bz_special_destroy_player_entities( player )
{
	if ( !IsDefined( player ) || !IsDefined( level.bz_special_entities ) )
	{
		return 0;
	}

	removed = 0;
	snapshot = level.bz_special_entities;
	for ( i = 0; i < snapshot.size; i++ )
	{
		ent = snapshot[i];
		if ( IsDefined( ent ) && IsDefined( ent.bz_owner ) && ent.bz_owner == player )
		{
			if ( bz_special_untrack_and_delete_entity( ent ) )
			{
				removed++;
			}
		}
	}
	return removed;
}

bz_special_cleanup_all_entities()
{
	if ( IsDefined( level.bz_special_entities ) )
	{
		snapshot = level.bz_special_entities;
		for ( i = 0; i < snapshot.size; i++ )
		{
			ent = snapshot[i];
			if ( IsDefined( ent ) )
			{
				bz_special_untrack_and_delete_entity( ent );
			}
		}
		level.bz_special_entities = [];
	}
	level.bz_special_portals = [];
}

bz_special_get_current_round()
{
	if ( IsDefined( level.round_number ) && Int( level.round_number ) > 0 )
	{
		return Int( level.round_number );
	}
	if ( IsDefined( level.bz_special_round ) && Int( level.bz_special_round ) > 0 )
	{
		return Int( level.bz_special_round );
	}
	if ( IsDefined( level.bz_current_round ) && Int( level.bz_current_round ) > 0 )
	{
		return Int( level.bz_current_round );
	}
	return 1;
}

bz_special_get_round_zombie_health( round_num )
{
	if ( IsDefined( level.zombie_health ) && Int( level.zombie_health ) > 0 )
	{
		return Int( level.zombie_health );
	}
	return maps\_bz_rules::bz_estimate_round_zombie_health( round_num );
}

bz_special_is_hidden_spawning_dog( ent )
{
	return maps\_bz_hooks::bz_is_spawning_dog( ent );
}

bz_special_resolve_stock_fx( kind )
{
	if ( kind == "war_club" )
	{
		// Small debris chips every stock map already loads. Never the zombie-riser or ceiling dirt
		// bursts: they fill the screen right after a smash (#122).
		if ( IsDefined( level._effect ) && IsDefined( level._effect["wood_chunk_destory"] ) )
		{
			return level._effect["wood_chunk_destory"];
		}
		return undefined;
	}

	if ( kind == "crossbow" )
	{
		if ( IsDefined( level._effect ) && IsDefined( level._effect["betty_explode"] ) )
		{
			return level._effect["betty_explode"];
		}
		if ( IsDefined( level._effect ) && IsDefined( level._effect["molotov_exp"] ) )
		{
			return level._effect["molotov_exp"];
		}
		ray_fx = bz_elem_new_get_cached_fx( "misc/fx_exp_raygun_impact" );
		if ( IsDefined( ray_fx ) )
		{
			return ray_fx;
		}
		if ( IsDefined( level._effect ) && IsDefined( level._effect["rise_burst"] ) )
		{
			return level._effect["rise_burst"];
		}
		return undefined;
	}

	if ( kind == "crossbow_trail" )
	{
		return bz_elem_new_get_cached_fx( "env/electrical/fx_elec_short_oneshot" );
	}

	// Blade Boomerang hit: blood only. The Raygun impact and the powerup grab that backed the old
	// chain are green, and a thrown blade must never flash green. The blade has no flight trail FX
	// for the same reason (its spin and the whoosh carry the throw).
	if ( kind == "boomerang" )
	{
		blood_fx = bz_elem_new_get_cached_fx( "misc/fx_zombie_bloodsplat" );
		if ( IsDefined( blood_fx ) )
		{
			return blood_fx;
		}
		if ( IsDefined( level._effect ) && IsDefined( level._effect["flesh_hit"] ) )
		{
			return level._effect["flesh_hit"];
		}
		return undefined;
	}

	// Multi-Crossbow bolt impact keeps the stock chain it always had.
	if ( kind == "boomerang_hit" )
	{
		blood_fx = bz_elem_new_get_cached_fx( "misc/fx_zombie_bloodsplat" );
		if ( IsDefined( blood_fx ) )
		{
			return blood_fx;
		}
		if ( IsDefined( level._effect ) && IsDefined( level._effect["flesh_hit"] ) )
		{
			return level._effect["flesh_hit"];
		}
		if ( IsDefined( level._effect ) && IsDefined( level._effect["wire_sparks_oneshot"] ) )
		{
			return level._effect["wire_sparks_oneshot"];
		}
		if ( IsDefined( level._effect ) && IsDefined( level._effect["powerup_grabbed"] ) )
		{
			return level._effect["powerup_grabbed"];
		}
		return bz_elem_new_get_cached_fx( "misc/fx_exp_raygun_impact" );
	}

	if ( kind == "portal" )
	{
		if ( IsDefined( level._effect ) && IsDefined( level._effect["transporter_ambient"] ) )
		{
			return level._effect["transporter_ambient"];
		}
		if ( IsDefined( level._effect ) && IsDefined( level._effect["powerup_on"] ) )
		{
			return level._effect["powerup_on"];
		}
		if ( IsDefined( level._effect ) && IsDefined( level._effect["transporter_beam"] ) )
		{
			return level._effect["transporter_beam"];
		}
		if ( IsDefined( level._effect ) && IsDefined( level._effect["powerup_grabbed_wave"] ) )
		{
			return level._effect["powerup_grabbed_wave"];
		}
		return undefined;
	}

	return undefined;
}

bz_special_play_stock_fx( kind, pos )
{
	if ( !IsDefined( pos ) )
	{
		return false;
	}
	fx = bz_special_resolve_stock_fx( kind );
	if ( !IsDefined( fx ) )
	{
		return false;
	}
	PlayFX( fx, pos );
	return true;
}

// ---------------------------------------------------------------------------
// 1. War Club (Per-Player Melee Slot Swap, Cleave & Brawler II Heavy Knockback Smash)
// ---------------------------------------------------------------------------

bz_special_sync_war_club_melee_lock( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	slot = bz_state_get_melee_slot( player );
	// Der Riese's stock wall Bowie bought while the club or Boomerang fills the slot: the Bowie replaces
	// it here, since the suppressed native melee can no longer reach the MOD_MELEE handoff. Bought over
	// the knife, it is recorded here too, not at its first hit (#386).
	// A transient native perk during Last Stand or spectator setup is not a wall purchase.
	if ( bz_elements_enabled() && slot != "bowie" && IsAlive( player ) &&
		!bz_special_player_is_downed( player ) && player HasPerk( "specialty_altmelee" ) )
	{
		bz_special_take_stock_bowie( player );
		slot = "bowie";
	}
	// A Boomerang in flight leaves the basic knife on the melee input (ADR-0011).
	boomerang_ready = ( slot == "boomerang" ) && ( !IsDefined( player.bz_boomerang_in_flight ) || !player.bz_boomerang_in_flight );
	should_suppress = bz_elements_enabled() &&
		IsAlive( player ) &&
		!bz_special_player_is_downed( player ) &&
		( slot == "war_club" || boomerang_ready );
	if ( should_suppress )
	{
		// Suppress the stock knife slash so pressing Melee swings the War Club or throws the Boomerang.
		player AllowMelee( false );
		player.bz_war_club_melee_suppressed = true;
	}
	else if ( IsDefined( player.bz_war_club_melee_suppressed ) && player.bz_war_club_melee_suppressed )
	{
		player AllowMelee( true );
		player.bz_war_club_melee_suppressed = false;
	}
}

// The stock wall Bowie (Der Riese) set specialty_altmelee while another melee weapon filled the slot.
bz_special_take_stock_bowie( player )
{
	maps\_bz_state::bz_state_sync_bowie_ownership( player, true );
	player.has_altmelee = true;
	player.bz_boomerang_in_flight = false;
	bz_special_update_hud( player );
}

bz_special_sync_melee_slot_perk( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	slot = bz_state_get_melee_slot( player );
	if ( slot == "war_club" || slot == "boomerang" )
	{
		player UnsetPerk( "specialty_altmelee" );
		player.has_altmelee = false;
	}
	else if ( slot == "bowie" )
	{
		player SetPerk( "specialty_altmelee" );
		player.has_altmelee = true;
	}
	bz_special_sync_war_club_melee_lock( player );
}

bz_special_war_club_stagger_timer( stagger_sec, expected_until )
{
	self endon( "death" );
	level endon( "end_game" );

	wait( stagger_sec );
	if ( IsDefined( self ) )
	{
		if ( IsDefined( expected_until ) && IsDefined( self.bz_war_club_stagger_until ) && self.bz_war_club_stagger_until > expected_until )
		{
			return;
		}
		self.bz_war_club_stagger_until = 0;
		self.bz_war_club_staggered = false;
		maps\_bz_hooks::bz_recompute_zombie_move_rate( self );
	}
}

bz_special_snap_push_z( px, py, ref_z, zombie )
{
	push_z = ref_z;
	floor_start = ( px, py, ref_z + 24.0 );
	floor_end = ( px, py, ref_z - 128.0 );
	ftr = BulletTrace( floor_start, floor_end, false, zombie );
	if ( IsDefined( ftr ) && IsDefined( ftr["fraction"] ) && ftr["fraction"] > 0.02 && ftr["fraction"] < 1.0 && IsDefined( ftr["position"] ) )
	{
		snapped_z = ftr["position"][2];
		if ( snapped_z <= ref_z + 36.0 && snapped_z >= ref_z - 128.0 )
		{
			push_z = snapped_z;
		}
	}
	return push_z;
}

bz_special_slide_zombie_knockback( start_x, start_y, start_z, dx_total, dy_total, z_ang, seq )
{
	self endon( "death" );
	level endon( "end_game" );

	// Decelerating kinetic slide over 4 frames (0.20s) after frame-0 impact burst so knockback glides smoothly instead of blinking.
	fracs = [];
	fracs[0] = 0.60;
	fracs[1] = 0.78;
	fracs[2] = 0.91;
	fracs[3] = 1.00;
	cur_z = start_z;
	for ( i = 0; i < fracs.size; i++ )
	{
		wait( 0.05 );
		if ( !IsDefined( self ) || !IsAlive( self ) )
		{
			return;
		}
		if ( !IsDefined( self.bz_knockback_seq ) || self.bz_knockback_seq != seq )
		{
			return;
		}
		f = fracs[i];
		px = start_x + ( dx_total * f );
		py = start_y + ( dy_total * f );
		cur_z = bz_special_snap_push_z( px, py, cur_z, self );
		self ForceTeleport( ( px, py, cur_z ), z_ang );
	}
}

// Never a Hellhound, and never a Zombie Variant (the Pack Leader is not knocked back; Base Zombies ADR-0013).
bz_special_push_zombie_safely( zombie, attacker_org, fallback_fwd, push_dist )
{
	if ( !IsDefined( zombie ) || !IsAlive( zombie ) || !IsDefined( zombie.origin ) || IsDefined( zombie.bz_variant_id ) || maps\_bz_hooks::bz_is_dog_entity( zombie ) )
	{
		return false;
	}

	z0_x = zombie.origin[0];
	z0_y = zombie.origin[1];
	z0_z = zombie.origin[2];

	dx = z0_x - attacker_org[0];
	dy = z0_y - attacker_org[1];
	horiz_dist = Distance( ( attacker_org[0], attacker_org[1], 0 ), ( z0_x, z0_y, 0 ) );
	nx = fallback_fwd[0];
	ny = fallback_fwd[1];
	if ( horiz_dist > 1.0 )
	{
		nx = dx / horiz_dist;
		ny = dy / horiz_dist;
	}

	raw_x = z0_x + ( nx * push_dist );
	raw_y = z0_y + ( ny * push_dist );
	safe_frac = 1.0;

	// Trace both waist (+24u) and chest (+48u) so low cover, railings, and walls cleanly cap pushback without clipping.
	tr_lo = BulletTrace( ( z0_x, z0_y, z0_z + 24 ), ( raw_x, raw_y, z0_z + 24 ), false, zombie );
	if ( IsDefined( tr_lo ) && IsDefined( tr_lo["fraction"] ) && tr_lo["fraction"] < safe_frac )
	{
		safe_frac = tr_lo["fraction"];
	}
	tr_hi = BulletTrace( ( z0_x, z0_y, z0_z + 48 ), ( raw_x, raw_y, z0_z + 48 ), false, zombie );
	if ( IsDefined( tr_hi ) && IsDefined( tr_hi["fraction"] ) && tr_hi["fraction"] < safe_frac )
	{
		safe_frac = tr_hi["fraction"];
	}

	if ( safe_frac < 1.0 )
	{
		safe_frac = safe_frac - 0.18;
		if ( safe_frac < 0.0 )
		{
			safe_frac = 0.0;
		}
	}

	total_dist = push_dist * safe_frac;
	if ( total_dist < 4.0 )
	{
		return false;
	}

	dx_total = nx * total_dist;
	dy_total = ny * total_dist;
	z_ang = ( 0, 0, 0 );
	if ( IsDefined( zombie.angles ) )
	{
		z_ang = zombie.angles;
	}

	seq = 1;
	if ( IsDefined( zombie.bz_knockback_seq ) )
	{
		seq = Int( zombie.bz_knockback_seq ) + 1;
	}
	zombie.bz_knockback_seq = seq;

	// Immediate 34% impact impulse on frame 0 + smooth 4-frame decelerating slide for the remaining 66%.
	step0_x = z0_x + ( dx_total * 0.34 );
	step0_y = z0_y + ( dy_total * 0.34 );
	step0_z = bz_special_snap_push_z( step0_x, step0_y, z0_z, zombie );
	zombie ForceTeleport( ( step0_x, step0_y, step0_z ), z_ang );
	zombie thread bz_special_slide_zombie_knockback( z0_x, z0_y, step0_z, dx_total, dy_total, z_ang, seq );
	return true;
}

bz_special_war_club_smash( attacker, primary_zombie, hit_origin, is_heavy, smash_damage, full_circle )
{
	if ( !bz_elements_enabled() || !IsDefined( attacker ) || !IsDefined( attacker.origin ) )
	{
		return undefined;
	}

	// A landing swing is a full 360 degree hit with a wider radius; a grounded Assassin adds the rear cone.
	profile = maps\_bz_rules::bz_calc_war_club_smash_profile( is_heavy, full_circle, smash_damage );
	landing = profile.landing;
	radius = profile.radius;
	p_org = attacker.origin;
	smash_pos = hit_origin;
	if ( !IsDefined( smash_pos ) )
	{
		smash_pos = p_org;
	}

	angles = attacker GetPlayerAngles();
	fwd = AnglesToForward( angles );
	fwd_len = Distance( ( 0, 0, 0 ), ( fwd[0], fwd[1], 0 ) );
	fx = 1.0;
	fy = 0.0;
	if ( fwd_len > 0.001 )
	{
		fx = fwd[0] / fwd_len;
		fy = fwd[1] / fwd_len;
	}
	fallback_fwd = ( fx, fy, 0 );

	// Distance-scaled wall-safe kinetic knockback + stagger: point-blank hits hurl zombies firmly back,
	// tapering smoothly toward the outer cone edge so enemies slide naturally instead of blinking across the room.
	max_push_dist = 84.0;
	min_push_dist = 36.0;
	stagger_sec = 1.4;
	min_dot = profile.min_dot;
	cleave_dmg = profile.cleave_damage;
	eq_scale = 0.14;
	eq_dur = 0.20;
	eq_rad = 112;
	if ( is_heavy )
	{
		max_push_dist = 118.0;
		min_push_dist = 54.0;
		stagger_sec = 2.1;
		eq_scale = 0.34;
		eq_dur = 0.30;
		eq_rad = 160;
	}
	cleave_hits = 0;
	knockbacks = 0;
	rear_hits = 0;
	rear_damage = 0;
	now = GetTime();
	attacker.bz_war_club_last_smash_ms = now;
	stagger_until = now + Int( stagger_sec * 1000 );
	enemies = GetAiSpeciesArray( "axis", "all" );
	attacker.bz_war_club_cleaving = true;

	// When triggered directly by MeleeButtonPressed (stock knife suppressed via AllowMelee(false)),
	// select the closest forward zombie within reach (<=80u, dot>=0.45) to receive 100% primary War Club damage.
	direct_primary = undefined;
	if ( !IsDefined( primary_zombie ) && IsDefined( enemies ) )
	{
		best_pdist = 80.0;
		for ( pi = 0; pi < enemies.size; pi++ )
		{
			cand = enemies[pi];
			if ( !IsDefined( cand ) || !IsAlive( cand ) || !IsDefined( cand.origin ) || bz_special_is_hidden_spawning_dog( cand ) )
			{
				continue;
			}
			cdist = Distance( p_org, cand.origin );
			if ( cdist > best_pdist )
			{
				continue;
			}
			chdist = Distance( ( p_org[0], p_org[1], 0 ), ( cand.origin[0], cand.origin[1], 0 ) );
			cdot = 1.0;
			if ( chdist > 1.0 )
			{
				cdot = ( ( ( cand.origin[0] - p_org[0] ) / chdist ) * fx ) + ( ( ( cand.origin[1] - p_org[1] ) / chdist ) * fy );
			}
			if ( cdot >= 0.45 || landing )
			{
				best_pdist = cdist;
				direct_primary = cand;
			}
		}
	}

	if ( IsDefined( enemies ) )
	{
		for ( i = 0; i < enemies.size; i++ )
		{
			z = enemies[i];
			if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) || bz_special_is_hidden_spawning_dog( z ) )
			{
				continue;
			}

			dist = Distance( p_org, z.origin );
			if ( dist > radius )
			{
				continue;
			}

			is_stock_primary = ( IsDefined( primary_zombie ) && z == primary_zombie );
			is_direct_primary = ( IsDefined( direct_primary ) && z == direct_primary );
			rear_zone = maps\_bz_classes::bz_assassin_club_rear_zone( attacker, z, fwd, is_heavy, landing );
			if ( !landing && !is_stock_primary && !is_direct_primary && rear_zone == "" && dist > 48.0 )
			{
				hdist = Distance( ( p_org[0], p_org[1], 0 ), ( z.origin[0], z.origin[1], 0 ) );
				if ( hdist > 1.0 )
				{
					dot = ( ( ( z.origin[0] - p_org[0] ) / hdist ) * fx ) + ( ( ( z.origin[1] - p_org[1] ) / hdist ) * fy );
					if ( dot < min_dot )
					{
						continue;
					}
				}
			}

			maps\_bz_hooks::bz_mark_swing_hit( z, attacker );
			if ( !is_stock_primary )
			{
				base_hit_dmg = cleave_dmg;
				if ( is_direct_primary || rear_zone == "direct" )
				{
					base_hit_dmg = smash_damage;
				}
				final_cleave_dmg = maps\_bz_elem_new::bz_elem_new_apply_status_damage_mult( z, base_hit_dmg, "MOD_MELEE", "war_club", attacker, smash_pos );
				// Both cones use the same damage path, including the held-weapon zero-damage fallback.
				maps\_bz_hooks::bz_scripted_melee_damage( z, attacker, final_cleave_dmg, smash_pos, Int( z.health ), true );
				if ( rear_zone != "" && final_cleave_dmg > 0 )
				{
					rear_hits++;
					rear_damage += final_cleave_dmg;
				}
				cleave_hits++;
			}

			// A Zombie Variant (the Pack Leader) takes the damage but neither the knockback nor the stagger.
			if ( IsAlive( z ) && !IsDefined( z.bz_variant_id ) )
			{
				falloff = 0.0;
				if ( radius > 1.0 )
				{
					falloff = dist / radius;
					if ( falloff > 1.0 )
					{
						falloff = 1.0;
					}
				}
				scaled_push = max_push_dist - ( ( max_push_dist - min_push_dist ) * falloff );
				if ( bz_special_push_zombie_safely( z, p_org, fallback_fwd, scaled_push ) )
				{
					knockbacks++;
				}
				z.bz_war_club_stagger_until = stagger_until;
				z.bz_war_club_staggered = true;
				maps\_bz_hooks::bz_recompute_zombie_move_rate( z );
				z thread bz_special_war_club_stagger_timer( stagger_sec, stagger_until );
			}
		}
	}

	attacker.bz_war_club_cleaving = false;

	bz_special_play_stock_fx( "war_club", ( smash_pos[0], smash_pos[1], p_org[2] + 20.0 ) );
	marked = bz_special_war_club_mark_range( attacker, p_org, is_heavy, landing, radius );
	PlaySoundAtPosition( "couch_slam", smash_pos );
	Earthquake( eq_scale, eq_dur, p_org, eq_rad );

	fields = [];
	fields[0] = bz_log_kv( "player", maps\_bz_hooks::bz_get_player_label( attacker ) );
	fields[1] = bz_log_kv( "heavy", maps\_bz_hooks::bz_bool_int( is_heavy ) );
	fields[2] = bz_log_kv( "damage", smash_damage );
	fields[3] = bz_log_kv( "radius", radius );
	fields[4] = bz_log_kv( "cleave_hits", cleave_hits );
	fields[5] = bz_log_kv( "knockbacks", knockbacks );
	fields[6] = bz_log_kv( "landing", maps\_bz_hooks::bz_bool_int( landing ) );
	fields[7] = bz_log_kv( "range_marks", marked );
	bz_log_emit( "SPECIAL_WAR_CLUB_SMASH", bz_log_join( fields ) );
	maps\_bz_classes::bz_assassin_backstab_log( attacker, "war_club", rear_hits, rear_damage );

	res = SpawnStruct();
	res.heavy = is_heavy;
	res.damage = smash_damage;
	res.radius = radius;
	res.cleave_hits = cleave_hits;
	res.knockbacks = knockbacks;
	res.landing = landing;
	return res;
}

// Records when the player leaves and regains the ground. Only a landing after a real jump or drop
// (airborne at least bz_get_war_club_landing_min_air_ms) counts; stair and slope ground flicker does not.
// Generic: does not depend on any class or perk.
bz_special_track_player_air( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}
	now = GetTime();
	if ( player IsOnGround() )
	{
		if ( IsDefined( player.bz_air_start_ms ) && Int( player.bz_air_start_ms ) >= 0 )
		{
			air_ms = now - Int( player.bz_air_start_ms );
			if ( air_ms >= maps\_bz_rules::bz_get_war_club_landing_min_air_ms() )
			{
				player.bz_landed_ms = now;
			}
		}
		player.bz_air_start_ms = -1;
	}
	else if ( !IsDefined( player.bz_air_start_ms ) || Int( player.bz_air_start_ms ) < 0 )
	{
		player.bz_air_start_ms = now;
	}
}

bz_special_war_club_landing_mode( player )
{
	now = GetTime();
	on_ground = player IsOnGround();
	air_ms = 0;
	if ( !on_ground && IsDefined( player.bz_air_start_ms ) && Int( player.bz_air_start_ms ) >= 0 )
	{
		air_ms = now - Int( player.bz_air_start_ms );
	}
	since_land_ms = -1;
	if ( IsDefined( player.bz_landed_ms ) && Int( player.bz_landed_ms ) >= 0 )
	{
		since_land_ms = now - Int( player.bz_landed_ms );
	}
	return maps\_bz_rules::bz_calc_war_club_landing_mode( on_ground, air_ms, since_land_ms );
}

// One smash from a swing press (or its deferred landing): damage and knockback are the same either way.
bz_special_war_club_swing_smash( player, full_circle )
{
	// A wall buy can replace the club during the raise or before touchdown.
	if ( bz_state_get_melee_slot( player ) != "war_club" )
	{
		return undefined;
	}
	tier = bz_special_brawler_tier( player );
	is_heavy = ( tier >= 2 );
	zhp = 150;
	if ( IsDefined( level.zombie_health ) && Int( level.zombie_health ) > 0 )
	{
		zhp = Int( level.zombie_health );
	}
	target_dmg = bz_special_brawler_damage( maps\_bz_rules::bz_calc_war_club_damage( 150, zhp ), tier );
	smash_pos = ( player.origin[0], player.origin[1], player.origin[2] + 36.0 );
	if ( !maps\_bz_rules::bz_is_true( full_circle ) )
	{
		angles = player GetPlayerAngles();
		fwd = AnglesToForward( angles );
		smash_pos = (
			player.origin[0] + ( fwd[0] * 56.0 ),
			player.origin[1] + ( fwd[1] * 56.0 ),
			player.origin[2] + 36.0
		);
	}
	return bz_special_war_club_smash( player, undefined, smash_pos, is_heavy, target_dmg, full_circle );
}

// Swing pressed in the air: the swing resolves on touchdown as a 360 hit. If the player has not landed
// within bz_get_war_club_landing_air_wait_ms (2 s: any jump lands first), the swing resolves as the normal
// frontal hit instead.
bz_special_war_club_landing_resolve()
{
	self endon( "disconnect" );
	self endon( "bz_borrowed_weapon_handoff" );
	level endon( "end_game" );

	full_circle = false;
	air_start = GetTime();
	if ( IsDefined( self.bz_air_start_ms ) && Int( self.bz_air_start_ms ) >= 0 && Int( self.bz_air_start_ms ) < air_start )
	{
		air_start = Int( self.bz_air_start_ms );
	}
	max_ticks = Int( maps\_bz_rules::bz_get_war_club_landing_air_wait_ms() / 50 );
	for ( tick = 0; tick <= max_ticks; tick++ )
	{
		if ( !IsDefined( self ) || !IsAlive( self ) || bz_special_player_is_downed( self ) )
		{
			break;
		}
		if ( self IsOnGround() )
		{
			full_circle = maps\_bz_rules::bz_calc_war_club_touchdown_is_landing( GetTime() - air_start );
			break;
		}
		wait( 0.05 );
	}
	self.bz_war_club_landing_pending = false;
	if ( !IsDefined( self ) || !IsAlive( self ) || bz_special_player_is_downed( self ) )
	{
		return;
	}
	if ( full_circle )
	{
		// This touchdown is spent: the held-melee tracker must not turn it into a second landing.
		self.bz_landed_ms = -1;
		self.bz_air_start_ms = -1;
	}
	bz_special_war_club_swing_smash( self, full_circle );
}

// The War Club weapon a swing shows: the Pack-a-Punched copy (Sheet 13) once the player owns that upgrade.
// Half-angle (degrees) of the smash cone, matching bz_get_war_club_min_dot (acos 0.25 ~ 75.5,
// acos -0.35 ~ 110.5). Kept local: _bz_special_weapons is at the cross-file reference budget.
bz_special_war_club_arc_half_deg( is_heavy )
{
	if ( IsDefined( is_heavy ) && is_heavy )
	{
		return 110.0;
	}
	return 75.0;
}

// Seconds from the club's swing starting on screen to its impact frame (#122).
bz_special_war_club_impact_delay_sec()
{
	return 0.10;
}

// Debris along the edge of what the swing covered, so the player can read its reach: the front cone,
// plus the mirrored rear cone for an Assassin, or the whole ring for a landing smash.
bz_special_war_club_mark_range( attacker, p_org, is_heavy, landing, radius )
{
	if ( !IsDefined( attacker ) || !IsDefined( p_org ) )
	{
		return 0;
	}
	view = attacker GetPlayerAngles();
	base_yaw = view[1];
	half = bz_special_war_club_arc_half_deg( is_heavy );
	// Keep both edges and the center while limiting overlapping debris bursts.
	marks = 5;
	marked = 0;
	if ( landing )
	{
		half = 180.0;
		marks = 9; // Eight evenly spaced points, skipping the repeated endpoint below.
	}
	arcs = 1;
	if ( !landing && maps\_bz_state::bz_state_get_class( attacker ) == "assassin" )
	{
		arcs = 2;
	}
	for ( a = 0; a < arcs; a++ )
	{
		center = base_yaw + ( a * 180.0 );
		for ( i = 0; i < marks; i++ )
		{
			if ( landing && i == marks - 1 )
			{
				break;
			}
			yaw = center - half;
			if ( marks > 1 )
			{
				yaw = center - half + ( ( 2.0 * half ) * i / ( marks - 1 ) );
			}
			dir = AnglesToForward( ( 0, yaw, 0 ) );
			if ( bz_special_play_stock_fx( "war_club", ( p_org[0] + dir[0] * radius, p_org[1] + dir[1] * radius, p_org[2] + 6.0 ) ) )
			{
				marked++;
			}
		}
	}
	return marked;
}

bz_special_war_club_weapon( player )
{
	return "bz_war_club";
}

bz_special_is_war_club_weapon( weap )
{
	return IsDefined( weap ) && weap == "bz_war_club";
}

// Melee Slot swing/throw viewmodels are borrowed for a moment and never a weapon to switch back to.
bz_special_is_melee_slot_viewmodel( weap )
{
	return IsDefined( weap ) && ( weap == "bz_war_club" || weap == "bz_blade_boomerang" || weap == "bz_portal_grenade" );
}

// #237: A Melee Slot item is only a viewmodel loan, not the equipped inventory gun.
// Portal Grenade is NOT a loan: it is owned equipment in its action slot.
bz_special_has_borrowed_weapon( player )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) )
	{
		return false;
	}
	// GetCurrentWeapon can briefly lag TakeWeapon as well as GiveWeapon/SwitchToWeapon.
	cur = player GetCurrentWeapon();
	return ( IsDefined( cur ) && ( cur == "bz_war_club" || cur == "bz_blade_boomerang" ) ) ||
		player HasWeapon( "bz_war_club" ) || player HasWeapon( "bz_blade_boomerang" );
}

// Synchronous handoff when stock is about to replace/save the gun or take control of
// the player's hands. SwitchToWeapon is asynchronous, so return the logical gun to
// the caller rather than asking it to read GetCurrentWeapon again.
bz_special_weapon_handoff( player, cur )
{
	if ( !bz_special_has_borrowed_weapon( player ) )
	{
		return cur;
	}

	primaries = player GetWeaponsListPrimaries();
	gun = "none";
	if ( IsDefined( primaries ) )
	{
		for ( i = 0; i < primaries.size; i++ )
		{
			w = primaries[i];
			if ( bz_special_is_melee_slot_viewmodel( w ) || !player HasWeapon( w ) )
			{
				continue;
			}
			if ( gun == "none" || ( IsDefined( player.bz_borrowed_from_weapon ) && w == player.bz_borrowed_from_weapon ) )
			{
				gun = w;
			}
			// A player who already cycled to another primary gets that gun, not the old one.
			if ( IsDefined( cur ) && w == cur )
			{
				gun = w;
				break;
			}
		}
	}

	// Stop the delayed release/restore before it can overwrite the stock switch or
	// fire a second viewmodel transaction after Last Stand. Finish cleanup first.
	item = "bz_war_club";
	if ( ( IsDefined( cur ) && cur == "bz_blade_boomerang" ) || player HasWeapon( "bz_blade_boomerang" ) )
	{
		item = "bz_blade_boomerang";
		if ( player HasWeapon( item ) )
		{
			player TakeWeapon( item );
		}
	}
	if ( player HasWeapon( "bz_war_club" ) )
	{
		player TakeWeapon( "bz_war_club" );
	}
	player ShowViewModel();
	if ( gun != "none" )
	{
		player SwitchToWeapon( gun );
	}

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "item", item );
	fields[2] = bz_log_kv( "current", cur );
	fields[3] = bz_log_kv( "primary", gun );
	bz_log_emit( "SPECIAL_BORROWED_HANDOFF", bz_log_join( fields ) );
	bz_special_end_loan( player );
	return gun;
}

bz_special_end_loan( player )
{
	player.bz_borrowed_from_weapon = undefined;
	player.bz_war_club_swinging = false;
	player.bz_boomerang_throwing = false;
	player.bz_war_club_landing_pending = false;
	player notify( "bz_borrowed_weapon_handoff" );
}

// Brawler tier (0, 1, 2) and the damage it gives a melee hit (ADR-0011).
bz_special_brawler_tier( player )
{
	return maps\_bz_state::bz_state_get_brawler_tier( player );
}

bz_special_brawler_damage( dmg, tier )
{
	return maps\_bz_rules::bz_calc_melee_damage( dmg, maps\_bz_rules::bz_get_brawler_melee_mult( tier ) );
}

// One worker owns both contact and the return switch. Two independent waits
// for the same impact frame could put the primary back before the hit check.
// Air swings resolve at touchdown and direct calls already hit, so those
// pass undefined and only need the viewmodel returned.
bz_special_war_club_deferred_smash( full_circle )
{
	self endon( "disconnect" );
	self endon( "bz_borrowed_weapon_handoff" );
	level endon( "end_game" );

	prev_weap = self.bz_borrowed_from_weapon;
	club = bz_special_war_club_weapon( self );
	for ( raise_t = 0; raise_t < 16 && IsDefined( self ) && self HasWeapon( club ) && ( self GetCurrentWeapon() ) != club; raise_t++ )
	{
		wait( 0.05 );
	}
	if ( !IsDefined( self ) )
	{
		return;
	}
	ready = self HasWeapon( club ) && ( self GetCurrentWeapon() ) == club;
	self ShowViewModel();
	wait( bz_special_war_club_impact_delay_sec() );
	if ( !IsDefined( self ) )
	{
		return;
	}
	if ( self HasWeapon( club ) )
	{
		cur = self GetCurrentWeapon();
		if ( IsDefined( full_circle ) && ready && cur == club && IsAlive( self ) && !bz_special_player_is_downed( self ) )
		{
			bz_special_war_club_swing_smash( self, full_circle );
		}
		if ( IsDefined( prev_weap ) && prev_weap != "" && prev_weap != "none" && !bz_special_is_melee_slot_viewmodel( prev_weap ) && self HasWeapon( prev_weap ) )
		{
			if ( !IsDefined( cur ) || cur == club )
			{
				self SwitchToWeapon( prev_weap );
				// Give the switch a frame before taking the held item, so the engine
				// can go straight to the primary instead of exposing an empty slot.
				if ( ( self GetCurrentWeapon() ) == club )
				{
					wait( 0.05 );
				}
			}
		}
		else if ( !IsDefined( cur ) || cur == club )
		{
			bz_special_switch_back_to_primary( self );
		}
		if ( self HasWeapon( club ) )
		{
			self TakeWeapon( club );
		}
	}
	self.bz_war_club_swinging = false;
}

bz_special_trigger_war_club_swing( player, defer_to_swing )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) || !IsAlive( player ) || bz_special_player_is_downed( player ) )
	{
		return undefined;
	}
	if ( bz_state_get_melee_slot( player ) != "war_club" || bz_special_melee_swap_blocked( player ) || player HasWeapon( "bz_blade_boomerang" ) )
	{
		return undefined;
	}

	// A slow raise can outlast the 750 ms gate. Ignore another live press
	// until the hands are free without spending the next swing's cooldown.
	active = IsDefined( player.bz_war_club_swinging ) && player.bz_war_club_swinging;
	if ( ( active && IsDefined( defer_to_swing ) && defer_to_swing ) ||
		( IsDefined( player.bz_war_club_landing_pending ) && player.bz_war_club_landing_pending ) )
	{
		return undefined;
	}
	now = GetTime();
	if ( IsDefined( player.bz_war_club_last_swing_ms ) && ( now - Int( player.bz_war_club_last_swing_ms ) ) < 750 )
	{
		return undefined;
	}
	player.bz_war_club_last_swing_ms = now;
	landing_mode = bz_special_war_club_landing_mode( player );
	blocked = IsDefined( player.bz_war_club_last_smash_ms ) && ( now - Int( player.bz_war_club_last_smash_ms ) ) < 250;
	full_circle = ( landing_mode == "landed" );
	impact = undefined;
	if ( !blocked && landing_mode != "airborne" && IsDefined( defer_to_swing ) && defer_to_swing )
	{
		impact = full_circle;
	}

	// Briefly swap in the custom 3D War Club viewmodel for the melee swing without consuming primary slots.
	if ( !active )
	{
		player.bz_borrowed_from_weapon = player GetCurrentWeapon();
		player.bz_war_club_swinging = true;
		club = bz_special_war_club_weapon( player );
		if ( !player HasWeapon( club ) )
		{
			player GiveWeapon( club );
		}
		player SetWeaponAmmoClip( club, 1 );
		player SetWeaponAmmoStock( club, 0 );
		// Hide the previous weapon's drop animation: the next thing on screen is the club's swing (#122).
		player HideViewModel();
		player SwitchToWeapon( club );
		player thread bz_special_war_club_deferred_smash( impact );
	}

	// Execute crowd knockback smash even on air swings (deduplicated against bz_special_on_actor_damage).
	if ( blocked )
	{
		return undefined;
	}

	// A swing as the player lands a jump is a full 360 degree hit. Pressed in the air, it resolves on touchdown.
	if ( landing_mode == "airborne" )
	{
		player.bz_war_club_landing_pending = true;
		player thread bz_special_war_club_landing_resolve();
		return undefined;
	}
	if ( full_circle )
	{
		player.bz_landed_ms = -1;
	}
	if ( IsDefined( impact ) )
	{
		player.bz_war_club_last_smash_ms = now;
		return undefined;
	}
	return bz_special_war_club_swing_smash( player, full_circle );
}

// ---------------------------------------------------------------------------
// 2. Multi-Crossbow (bz_multi_crossbow: 3-Bolt Sticky Explosive Spread)
// ---------------------------------------------------------------------------

bz_special_fire_multi_crossbow( player, weapon_name )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) )
	{
		return undefined;
	}

	bz_special_ensure_level_tables();
	bolt_count = maps\_bz_rules::bz_get_crossbow_bolt_count();
	if ( bolt_count < 1 )
	{
		bolt_count = 3;
	}

	eye = player GetEye();
	base_angles = player GetPlayerAngles();
	// The weapon-change watcher prunes the replaced base gun. Read the actual
	// variant and keep its upgrade on each bolt through impact and detonation.
	is_pap = bz_special_is_weapon_single_pap( player, weapon_name );
	is_dpap = bz_state_is_weapon_double_pap( player, weapon_name );
	round_num = bz_special_get_current_round();
	max_range = 1600;

	// Hip-fire sweeps a 3-bolt crowd fan (-6, 0, +6 deg); scoped ADS tightens to a
	// precision 3-bolt skewer cluster (-2.5, 0, +2.5 deg).
	spread_step = 6.0;
	is_ads = false;
	if ( player AdsButtonPressed() )
	{
		spread_step = 2.5;
		is_ads = true;
	}

	PlaySoundAtPosition( "attack_whoosh", eye );

	bolts = [];
	stuck_zombies = 0;
	stuck_world = 0;

	for ( i = 0; i < bolt_count; i++ )
	{
		yaw_offset = ( i - ( ( bolt_count - 1 ) * 0.5 ) ) * spread_step;
		bolt_angles = ( base_angles[0], base_angles[1] + yaw_offset, base_angles[2] );
		dir = AnglesToForward( bolt_angles );
		trace_end = (
			eye[0] + ( dir[0] * max_range ),
			eye[1] + ( dir[1] * max_range ),
			eye[2] + ( dir[2] * max_range )
		);

		tr = BulletTrace( eye, trace_end, true, player );
		has_hit_ent = ( IsDefined( tr ) && IsDefined( tr["entity"] ) );
		hit_frac = 1.0;
		if ( IsDefined( tr ) && IsDefined( tr["fraction"] ) )
		{
			hit_frac = tr["fraction"];
		}
		// Skip sky misses so bolts never hover and explode in empty air at 1600u.
		if ( hit_frac >= 0.99 && !has_hit_ent )
		{
			continue;
		}

		impact_pos = trace_end;
		if ( IsDefined( tr ) && IsDefined( tr["position"] ) )
		{
			impact_pos = tr["position"];
		}

		impact_dist = Distance( eye, impact_pos );
		spawn_pos = eye;
		if ( impact_dist > 28.0 )
		{
			spawn_pos = (
				eye[0] + ( dir[0] * 24.0 ),
				eye[1] + ( dir[1] * 24.0 ),
				eye[2] + ( dir[2] * 24.0 )
			);
		}

		travel_dist = Distance( spawn_pos, impact_pos );
		travel_time = travel_dist / 2600.0;
		if ( travel_time < 0.05 )
		{
			travel_time = 0.05;
		}
		if ( travel_time > 0.20 )
		{
			travel_time = 0.20;
		}

		// Snappy staggered tactical explosive-tip fuse: 0.65s, 0.77s, 0.89s.
		fuse_sec = 0.65 + ( bolts.size * 0.12 );

		bolt = Spawn( "script_model", spawn_pos );
		bolt.angles = bolt_angles;
		bolt SetModel( "bz_crossbow_bolt" );
		bolt SetContents( 0 );
		bolt NotSolid();
		bolt.bz_special_kind = "crossbow_bolt";
		bolt.bz_owner = player;
		bolt.bz_yaw_offset = yaw_offset;
		bolt.bz_impact_pos = impact_pos;
		bolt.bz_travel_time = travel_time;
		bolt.bz_fuse_time = fuse_sec;
		bolt.bz_round_num = round_num;
		bolt.bz_arrived = false;
		bolt.bz_detonated = false;
		bolt.bz_impact_applied = false;
		bolt.bz_is_pap = is_pap;
		bolt.bz_is_double_pap = is_dpap;
		bolt.bz_stuck_entity = undefined;
		bolt.bz_stuck_z_offset = 0.0;
		bolt.bz_stuck_type = "world";

		if ( has_hit_ent )
		{
			hit_ent = tr["entity"];
			if ( IsDefined( hit_ent ) && !IsPlayer( hit_ent ) && IsAlive( hit_ent ) && !bz_special_is_hidden_spawning_dog( hit_ent ) )
			{
				bolt.bz_stuck_entity = hit_ent;
				bolt.bz_stuck_type = "zombie";
				z_off = 40.0;
				if ( IsDefined( hit_ent.origin ) )
				{
					z_off = impact_pos[2] - hit_ent.origin[2];
					if ( z_off < 24.0 )
					{
						z_off = 24.0;
					}
					if ( z_off > 56.0 )
					{
						z_off = 56.0;
					}
				}
				bolt.bz_stuck_z_offset = z_off;
				stuck_zombies++;
			}
			else
			{
				stuck_world++;
			}
		}
		else
		{
			stuck_world++;
		}

		if ( travel_dist >= 96.0 )
		{
			trail_pos = (
				spawn_pos[0] + ( dir[0] * 72.0 ),
				spawn_pos[1] + ( dir[1] * 72.0 ),
				spawn_pos[2] + ( dir[2] * 72.0 )
			);
			bz_special_play_stock_fx( "crossbow_trail", trail_pos );
		}
		bz_special_track_entity( bolt );
		bolts[bolts.size] = bolt;
		player thread bz_special_crossbow_bolt_fuse( bolt, is_dpap, round_num );
	}

	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "bolts", bolts.size );
	fields[2] = bz_log_kv( "stuck_zombies", stuck_zombies );
	fields[3] = bz_log_kv( "stuck_world", stuck_world );
	fields[4] = bz_log_kv( "ads", bz_bool_int( is_ads ) );
	fields[5] = bz_log_kv( "pap", bz_bool_int( is_pap ) );
	fields[6] = bz_log_kv( "double_pap", bz_bool_int( is_dpap ) );
	bz_log_emit( "SPECIAL_CROSSBOW_FIRE", bz_log_join( fields ) );

	res = SpawnStruct();
	res.bolts = bolts;
	res.stuck_zombies = stuck_zombies;
	res.stuck_world = stuck_world;
	res.ads = is_ads;
	res.pap = is_pap;
	res.double_pap = is_dpap;
	return res;
}

bz_special_crossbow_pin_timer( pin_sec, expected_until )
{
	self endon( "death" );
	level endon( "end_game" );

	wait( pin_sec );
	if ( IsDefined( self ) )
	{
		if ( IsDefined( expected_until ) && IsDefined( self.bz_crossbow_pin_until ) && self.bz_crossbow_pin_until > expected_until )
		{
			return;
		}
		self.bz_crossbow_pin_until = 0;
		if ( IsAlive( self ) )
		{
			bz_recompute_zombie_move_rate( self );
		}
	}
}

// Synchronous/testable bolt flight, piercing impact & stick helper (zero endon() inside; called from child thread).
bz_special_crossbow_bolt_fly_and_stick( bolt )
{
	if ( !IsDefined( bolt ) || ( IsDefined( bolt.bz_special_deleted ) && bolt.bz_special_deleted ) )
	{
		return 0.0;
	}

	travel_time = 0.05;
	if ( IsDefined( bolt.bz_travel_time ) && bolt.bz_travel_time > 0.0 )
	{
		travel_time = bolt.bz_travel_time;
	}

	dest = bolt.bz_impact_pos;
	if ( IsDefined( bolt.bz_stuck_entity ) && IsAlive( bolt.bz_stuck_entity ) && IsDefined( bolt.bz_stuck_entity.origin ) )
	{
		z_off = 40.0;
		if ( IsDefined( bolt.bz_stuck_z_offset ) && bolt.bz_stuck_z_offset > 0.0 )
		{
			z_off = bolt.bz_stuck_z_offset;
		}
		dest = (
			bolt.bz_stuck_entity.origin[0],
			bolt.bz_stuck_entity.origin[1],
			bolt.bz_stuck_entity.origin[2] + z_off
		);
	}

	if ( IsDefined( dest ) )
	{
		bolt MoveTo( dest, travel_time );
		wait( travel_time );
	}

	if ( !IsDefined( bolt ) || ( IsDefined( bolt.bz_special_deleted ) && bolt.bz_special_deleted ) )
	{
		return travel_time;
	}

	bolt.bz_arrived = true;
	if ( IsDefined( bolt.bz_stuck_entity ) && IsAlive( bolt.bz_stuck_entity ) && IsDefined( bolt.bz_stuck_entity.origin ) )
	{
		stuck_z = bolt.bz_stuck_entity;
		z_off = 40.0;
		if ( IsDefined( bolt.bz_stuck_z_offset ) && bolt.bz_stuck_z_offset > 0.0 )
		{
			z_off = bolt.bz_stuck_z_offset;
		}
		hit_pos = (
			stuck_z.origin[0],
			stuck_z.origin[1],
			stuck_z.origin[2] + z_off
		);
		bolt.origin = hit_pos;
		bolt.bz_impact_pos = hit_pos;

		if ( !IsDefined( bolt.bz_impact_applied ) || !bolt.bz_impact_applied )
		{
			bolt.bz_impact_applied = true;
			r = bz_special_get_current_round();
			if ( IsDefined( bolt.bz_round_num ) && Int( bolt.bz_round_num ) > 0 )
			{
				r = Int( bolt.bz_round_num );
			}
			is_pap = IsDefined( bolt.bz_is_pap ) && bolt.bz_is_pap;
			dpap = IsDefined( bolt.bz_is_double_pap ) && bolt.bz_is_double_pap;
			zhp = bz_special_get_round_zombie_health( r );
			raw_impact = maps\_bz_rules::bz_calc_crossbow_impact_damage( r, zhp, dpap, is_pap );
			final_impact = bz_elem_new_apply_status_damage_mult( stuck_z, raw_impact, "MOD_PROJECTILE", "bz_multi_crossbow", bolt.bz_owner, hit_pos );

			stuck_z.bz_in_damage_dispatch = true;
			stuck_z.bz_damage_dispatch_time = GetTime();
			stuck_z DoDamage( final_impact, hit_pos, bolt.bz_owner );
			bolt.bz_impact_damage = final_impact;

			bz_special_play_stock_fx( "boomerang_hit", hit_pos );
			PlaySoundAtPosition( "impact_wood_flesh", hit_pos );

			if ( IsAlive( stuck_z ) && !bz_special_is_hidden_spawning_dog( stuck_z ) )
			{
				bolt LinkTo( stuck_z );
				bz_save_zombie_base_move_rate( stuck_z );
				pin_until = GetTime() + 350;
				if ( !IsDefined( stuck_z.bz_crossbow_pin_until ) || stuck_z.bz_crossbow_pin_until < pin_until )
				{
					stuck_z.bz_crossbow_pin_until = pin_until;
				}
				bz_recompute_zombie_move_rate( stuck_z );
				stuck_z thread bz_special_crossbow_pin_timer( 0.35, stuck_z.bz_crossbow_pin_until );
			}
			else
			{
				// Lethal skewer: keep bolt pinned at hit_pos instead of linked to a dying corpse.
				bolt.bz_stuck_entity = undefined;
				bolt.origin = hit_pos;
			}
		}
		else if ( IsAlive( stuck_z ) )
		{
			bolt LinkTo( stuck_z );
		}
	}
	else if ( IsDefined( dest ) )
	{
		PlaySoundAtPosition( "impact_wood_hard", dest );
	}

	return travel_time;
}

bz_special_crossbow_bolt_fuse( bolt, is_double_pap, round_num )
{
	level endon( "end_game" );
	if ( !IsDefined( bolt ) )
	{
		return;
	}
	bolt endon( "death" );

	travel_time = bz_special_crossbow_bolt_fly_and_stick( bolt );

	fuse = 0.65;
	if ( IsDefined( bolt.bz_fuse_time ) && bolt.bz_fuse_time > 0.0 )
	{
		fuse = bolt.bz_fuse_time;
	}
	remaining_fuse = fuse - travel_time;
	if ( remaining_fuse < 0.25 )
	{
		remaining_fuse = 0.25;
	}
	half_fuse = remaining_fuse * 0.5;
	wait( half_fuse );

	// Subtle audio + spark fuse tick cue on stuck bolt before detonation (0 added FX slots).
	if ( IsDefined( bolt ) && ( !IsDefined( bolt.bz_detonated ) || !bolt.bz_detonated ) )
	{
		tick_pos = bolt.origin;
		if ( IsDefined( bolt.bz_stuck_entity ) && IsAlive( bolt.bz_stuck_entity ) && IsDefined( bolt.bz_stuck_entity.origin ) )
		{
			z_off = 40.0;
			if ( IsDefined( bolt.bz_stuck_z_offset ) && bolt.bz_stuck_z_offset > 0.0 )
			{
				z_off = bolt.bz_stuck_z_offset;
			}
			tick_pos = ( bolt.bz_stuck_entity.origin[0], bolt.bz_stuck_entity.origin[1], bolt.bz_stuck_entity.origin[2] + z_off );
		}
		if ( IsDefined( tick_pos ) )
		{
			bz_special_play_stock_fx( "crossbow_trail", tick_pos );
			PlaySoundAtPosition( "bullet_small_glass", tick_pos );
		}
		wait( remaining_fuse - half_fuse );
	}

	if ( IsDefined( bolt ) && ( !IsDefined( bolt.bz_detonated ) || !bolt.bz_detonated ) )
	{
		bz_special_detonate_crossbow_bolt( self, bolt, is_double_pap, round_num );
	}
}

bz_special_detonate_crossbow_bolt( player, bolt, is_double_pap, round_num )
{
	if ( !bz_elements_enabled() || !IsDefined( bolt ) )
	{
		return undefined;
	}
	if ( IsDefined( bolt.bz_detonated ) && bolt.bz_detonated )
	{
		return undefined;
	}
	bolt.bz_detonated = true;

	center = bolt.origin;
	if ( IsDefined( bolt.bz_stuck_entity ) && IsAlive( bolt.bz_stuck_entity ) && IsDefined( bolt.bz_stuck_entity.origin ) )
	{
		z_off = 40.0;
		if ( IsDefined( bolt.bz_stuck_z_offset ) && bolt.bz_stuck_z_offset > 0.0 )
		{
			z_off = bolt.bz_stuck_z_offset;
		}
		center = (
			bolt.bz_stuck_entity.origin[0],
			bolt.bz_stuck_entity.origin[1],
			bolt.bz_stuck_entity.origin[2] + z_off
		);
	}
	else if ( IsDefined( bolt.bz_impact_pos ) && ( !IsDefined( bolt.bz_arrived ) || !bolt.bz_arrived ) )
	{
		center = bolt.bz_impact_pos;
	}
	if ( !IsDefined( center ) )
	{
		center = ( 0, 0, 0 );
	}

	r = round_num;
	if ( !IsDefined( r ) || Int( r ) <= 0 )
	{
		r = bz_special_get_current_round();
	}
	is_pap = false;
	if ( IsDefined( bolt.bz_is_pap ) )
	{
		is_pap = bolt.bz_is_pap;
	}
	else if ( IsDefined( player ) && bz_special_is_weapon_single_pap( player, "bz_multi_crossbow" ) )
	{
		is_pap = true;
	}
	dpap = false;
	if ( IsDefined( is_double_pap ) && is_double_pap )
	{
		dpap = true;
	}

	zombie_hp = bz_special_get_round_zombie_health( r );
	bolt_dmg = maps\_bz_rules::bz_calc_crossbow_bolt_damage( r, zombie_hp, dpap, is_pap );
	radius = maps\_bz_rules::bz_get_crossbow_blast_radius( is_pap, dpap );

	hits = 0;
	enemies = GetAiSpeciesArray( "axis", "all" );
	if ( IsDefined( enemies ) )
	{
		for ( i = 0; i < enemies.size; i++ )
		{
			z = enemies[i];
			if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) || bz_special_is_hidden_spawning_dog( z ) )
			{
				continue;
			}
			if ( Distance( z.origin, center ) <= radius )
			{
				final_bolt_dmg = bz_elem_new_apply_status_damage_mult( z, bolt_dmg, "MOD_EXPLOSIVE", "bz_multi_crossbow", player, center );
				z.bz_in_damage_dispatch = true;
				z.bz_damage_dispatch_time = GetTime();
				z DoDamage( final_bolt_dmg, center, player );
				hits++;
			}
		}
	}

	has_blast_shield = false;
	active_class = "";
	if ( IsDefined( player ) )
	{
		has_blast_shield = maps\_bz_state::bz_state_has_apex( player, "blast_shield" );
		active_class = maps\_bz_state::bz_state_get_class( player );
	}
	self_immune = maps\_bz_rules::bz_is_self_damage_immune( has_blast_shield, active_class, "explosive" );

	if ( !self_immune && IsDefined( player ) && IsAlive( player ) && IsDefined( player.origin ) )
	{
		pdist = Distance( player.origin, center );
		if ( pdist <= radius )
		{
			falloff = 1.0 - ( pdist / ( radius + 1.0 ) );
			if ( falloff < 0.25 )
			{
				falloff = 0.25;
			}
			self_dmg = Int( 35 * falloff );
			if ( self_dmg > 0 )
			{
				player DoDamage( self_dmg, center, player );
			}
		}
	}

	bz_special_play_stock_fx( "crossbow", center );
	PlaySoundAtPosition( "grenade_explode_default", center );
	Earthquake( 0.22, 0.22, center, 160 );

	// Emit telemetry BEFORE deleting bolt so bolt Delete() firing notify("death")
	// inside bz_special_crossbow_bolt_fuse() cannot abort telemetry emission.
	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "round", r );
	fields[2] = bz_log_kv( "damage", bolt_dmg );
	fields[3] = bz_log_kv( "radius", radius );
	fields[4] = bz_log_kv( "hits", hits );
	fields[5] = bz_log_kv( "double_pap", bz_bool_int( dpap ) );
	fields[6] = bz_log_kv( "self_immune", bz_bool_int( self_immune ) );
	bz_log_emit( "SPECIAL_CROSSBOW_DETONATE", bz_log_join( fields ) );

	if ( IsDefined( bolt.bz_stuck_entity ) )
	{
		bolt Unlink();
	}
	bz_special_untrack_and_delete_entity( bolt );

	res = SpawnStruct();
	res.damage = bolt_dmg;
	res.radius = radius;
	res.hits = hits;
	res.double_pap = dpap;
	res.self_immune = self_immune;
	res.center = center;
	return res;
}

// ---------------------------------------------------------------------------
// 3. Blade Boomerang (Melee Slot Piercing Blade, ADR-0011)
//
// Owning the Boomerang fills the Melee Slot (no primary weapon slot). The melee input throws it:
// the bz_blade_boomerang item viewmodel is borrowed for its throw (its raise animation is the throw,
// the ADR-0006 swap the War Club uses), the scripted blade flies out, pierces up to six zombies and
// comes back. While it is in flight the stock knife is the melee. It never runs out.
// ---------------------------------------------------------------------------

bz_special_get_boomerang_model()
{
	return "bz_boomerang_blade_air";
}

bz_special_array_contains_entity( arr, target )
{
	if ( !IsDefined( arr ) || !IsDefined( target ) )
	{
		return false;
	}
	for ( i = 0; i < arr.size; i++ )
	{
		if ( IsDefined( arr[i] ) && arr[i] == target )
		{
			return true;
		}
	}
	return false;
}

bz_special_boomerang_pierce_at( player, pos, dmg, max_pierce, pierced_list, blade )
{
	hits = 0;
	use_entity_list = IsDefined( blade );
	if ( use_entity_list )
	{
		if ( !IsDefined( blade.bz_pierced ) )
		{
			blade.bz_pierced = [];
		}
		if ( blade.bz_pierced.size >= max_pierce )
		{
			return 0;
		}
	}
	else if ( !IsDefined( pierced_list ) || pierced_list.size >= max_pierce )
	{
		return 0;
	}

	enemies = GetAiSpeciesArray( "axis", "all" );
	if ( !IsDefined( enemies ) )
	{
		return 0;
	}

	for ( i = 0; i < enemies.size; i++ )
	{
		if ( use_entity_list )
		{
			if ( blade.bz_pierced.size >= max_pierce )
			{
				break;
			}
		}
		else if ( pierced_list.size >= max_pierce )
		{
			break;
		}
		z = enemies[i];
		if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.origin ) || bz_special_is_hidden_spawning_dog( z ) )
		{
			continue;
		}
		if ( use_entity_list )
		{
			if ( bz_special_array_contains_entity( blade.bz_pierced, z ) )
			{
				continue;
			}
		}
		else if ( bz_special_array_contains_entity( pierced_list, z ) )
		{
			continue;
		}

		hdist = Distance( ( pos[0], pos[1], 0 ), ( z.origin[0], z.origin[1], 0 ) );
		dz = pos[2] - z.origin[2];
		if ( dz < 0 )
		{
			dz = 0 - dz;
		}

		if ( hdist <= 64.0 && dz <= 72.0 )
		{
			target_pos = ( z.origin[0], z.origin[1], z.origin[2] + 44.0 );
			los = BulletTrace( pos, target_pos, false, player );
			if ( IsDefined( los ) && IsDefined( los["fraction"] ) && los["fraction"] < 0.99 )
			{
				continue;
			}

			if ( use_entity_list )
			{
				blade.bz_pierced[blade.bz_pierced.size] = z;
			}
			else
			{
				pierced_list[pierced_list.size] = z;
			}
			final_blade_dmg = bz_elem_new_apply_status_damage_mult( z, dmg, "MOD_PROJECTILE", "bz_blade_boomerang", player, target_pos );
			z.bz_in_damage_dispatch = true;
			z.bz_damage_dispatch_time = GetTime();
			z DoDamage( final_blade_dmg, target_pos, player );
			bz_special_play_stock_fx( "boomerang", target_pos );
			PlaySoundAtPosition( "melee_knife_hit_body", target_pos );
			hits++;
		}
	}

	return hits;
}

bz_special_fire_blade_boomerang( player, weapon_name )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) )
	{
		return undefined;
	}

	bz_special_ensure_level_tables();

	eye = player GetEye();
	angles = player GetPlayerAngles();
	fwd = AnglesToForward( angles );
	right_launch = AnglesToRight( angles );
	// Launch slightly right & below eye line (matching the throwing hand) so release never clips the camera (F11/A2).
	raw_start = (
		eye[0] + ( fwd[0] * 24.0 ) + ( right_launch[0] * 4.0 ),
		eye[1] + ( fwd[1] * 24.0 ) + ( right_launch[1] * 4.0 ),
		eye[2] + ( fwd[2] * 24.0 ) - 4.0
	);

	// A5/S5: Trace from eye to the 24-unit launch point first so thin cover at point-blank
	// keeps both launch position and apex on the player's side of the wall.
	start_pos = raw_start;
	blocked_at_start = false;
	tr_start = BulletTrace( eye, raw_start, false, player );
	if ( IsDefined( tr_start ) && IsDefined( tr_start["fraction"] ) && tr_start["fraction"] < 1.0 )
	{
		blocked_at_start = true;
		safe_start_frac = tr_start["fraction"] - 0.15;
		if ( safe_start_frac < 0.0 )
		{
			safe_start_frac = 0.0;
		}
		// Interpolate along the exact checked (eye -> raw_start) segment so angled cover never places the blade behind walls (A12/S14).
		start_pos = (
			eye[0] + ( ( raw_start[0] - eye[0] ) * safe_start_frac ),
			eye[1] + ( ( raw_start[1] - eye[1] ) * safe_start_frac ),
			eye[2] + ( ( raw_start[2] - eye[2] ) * safe_start_frac )
		);
	}

	max_range = 520.0;
	raw_end = (
		start_pos[0] + ( fwd[0] * max_range ),
		start_pos[1] + ( fwd[1] * max_range ),
		start_pos[2] + ( fwd[2] * max_range )
	);

	apex = start_pos;
	if ( !blocked_at_start )
	{
		apex = raw_end;
		tr = BulletTrace( start_pos, raw_end, false, player );
		if ( IsDefined( tr ) && IsDefined( tr["fraction"] ) && tr["fraction"] < 1.0 )
		{
			safe_frac = tr["fraction"] - 0.05;
			if ( safe_frac < 0.0 )
			{
				safe_frac = 0.0;
			}
			apex = (
				start_pos[0] + ( ( raw_end[0] - start_pos[0] ) * safe_frac ),
				start_pos[1] + ( ( raw_end[1] - start_pos[1] ) * safe_frac ),
				start_pos[2] + ( ( raw_end[2] - start_pos[2] ) * safe_frac )
			);
		}
	}

	model_name = bz_special_get_boomerang_model();
	round_num = bz_special_get_current_round();
	zombie_hp = bz_special_get_round_zombie_health( round_num );
	tier = bz_special_brawler_tier( player );
	dmg = bz_special_brawler_damage( maps\_bz_rules::bz_calc_boomerang_damage( round_num, zombie_hp ), tier );
	max_pierce = maps\_bz_rules::bz_get_boomerang_max_pierce();

	// Track the blade in flight: the melee input falls back to the knife until it is caught, and the
	// recovery watcher hands it back if the flight is cut short.
	player.bz_boomerang_in_flight = true;
	player.bz_boomerang_throw_time = GetTime();
	bz_special_sync_war_club_melee_lock( player );

	// YZ-plane 3-wing boomerang (axis along +X) tilted -20 deg relative to throw pitch and spun via RotateRoll
	// around its own spin axis so the 3-wing star stays face-on (~0.94 facing) across level & angled throws (O18/F19/A18/O21/F24).
	blade = Spawn( "script_model", start_pos );
	blade.angles = ( angles[0] - 20.0, angles[1], 0.0 );
	if ( Distance( start_pos, apex ) >= 16.0 )
	{
		blade SetModel( model_name );
	}
	blade SetContents( 0 );
	blade NotSolid();
	blade.bz_special_kind = "blade_boomerang";
	blade.bz_owner = player;
	bz_special_track_entity( blade );

	PlaySoundAtPosition( "attack_whoosh", start_pos );

	actual_range = Int( Distance( start_pos, apex ) );
	fields = [];
	fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "model", model_name );
	fields[2] = bz_log_kv( "range", actual_range );
	fields[3] = bz_log_kv( "max_pierce", max_pierce );
	fields[4] = bz_log_kv( "damage", dmg );
	fields[5] = bz_log_kv( "brawler", tier );
	bz_log_emit( "SPECIAL_BOOMERANG_THROW", bz_log_join( fields ) );
	bz_special_update_hud( player );

	player thread bz_special_boomerang_flight_thread( blade, start_pos, apex, dmg, max_pierce );

	res = SpawnStruct();
	res.blade = blade;
	res.model = model_name;
	res.start_pos = start_pos;
	res.apex = apex;
	res.damage = dmg;
	res.max_pierce = max_pierce;
	res.brawler = tier;
	return res;
}

bz_special_boomerang_flight_thread( blade, start_pos, apex, dmg, max_pierce )
{
	self endon( "disconnect" );
	level endon( "end_game" );
	if ( !IsDefined( blade ) )
	{
		return;
	}
	blade endon( "death" );

	bz_special_run_boomerang_flight( self, blade, start_pos, apex, dmg, max_pierce );
}

// Synchronous/testable elliptical boomerang simulation (zero endon() inside; called from child thread).
bz_special_run_boomerang_flight( player, blade, start_pos, apex, dmg, max_pierce )
{
	if ( !IsDefined( blade ) )
	{
		return undefined;
	}

	steps = 11;
	step_dt = 0.05;
	// Store pierced list on blade entity so WaW 1.7 GSC mutates it by reference
	// across steps (GSC passes plain arrays by value).
	blade.bz_pierced = [];
	outbound_hits = 0;
	return_hits = 0;

	right = ( 0, -1, 0 );
	if ( IsDefined( player ) )
	{
		right = AnglesToRight( player GetPlayerAngles() );
	}

	throw_dist = Distance( start_pos, apex );
	is_short_throw = ( throw_dist < 48.0 );
	if ( is_short_throw )
	{
		// Point-blank / wall-blocked throw: run a brief 0.30s slash-bounce without trail FX flashing the camera (F11/A2).
		steps = 3;
	}
	out_arc = throw_dist * 0.11;
	if ( out_arc > 44.0 )
	{
		out_arc = 44.0;
	}
	if ( throw_dist < 40.0 )
	{
		out_arc = 0.0;
	}
	ret_arc = throw_dist * 0.22;
	if ( ret_arc > 88.0 )
	{
		ret_arc = 88.0;
	}
	if ( throw_dist >= 80.0 && ret_arc < 56.0 )
	{
		ret_arc = 56.0;
	}
	if ( throw_dist < 40.0 )
	{
		ret_arc = 0.0;
	}

	// Outbound leg: curves smoothly outward along the left edge of the oval while sweeping to apex.
	prev_pos = start_pos;
	for ( s = 1; s <= steps; s++ )
	{
		if ( !IsDefined( blade ) || ( IsDefined( blade.bz_special_deleted ) && blade.bz_special_deleted ) ||
			bz_special_player_is_spectating( player ) )
		{
			break;
		}
		t = ( s * 1.0 ) / ( steps * 1.0 );
		// Three identical wings repeat every 120 degrees. Stay below a
		// half-wing per snapshot, easing off through the turn.
		spin_deg = 56.0 - 9.0 * t;
		bow = 4.0 * t * ( 1.0 - t );
		out_curve = bow * out_arc;
		out_lift = bow * 10.0;
		direct_pos = (
			start_pos[0] + ( ( apex[0] - start_pos[0] ) * t ),
			start_pos[1] + ( ( apex[1] - start_pos[1] ) * t ),
			start_pos[2] + ( ( apex[2] - start_pos[2] ) * t )
		);
		pos = (
			direct_pos[0] - ( right[0] * out_curve ),
			direct_pos[1] - ( right[1] * out_curve ),
			direct_pos[2] + out_lift
		);
		step_tr = BulletTrace( prev_pos, pos, false, player );
		if ( IsDefined( step_tr ) && IsDefined( step_tr["fraction"] ) && step_tr["fraction"] < 1.0 )
		{
			// If the curved arc clips a side wall, fall back to the unobstructed direct line first.
			direct_tr = BulletTrace( prev_pos, direct_pos, false, player );
			if ( IsDefined( direct_tr ) && IsDefined( direct_tr["fraction"] ) && direct_tr["fraction"] < 1.0 )
			{
				safe_f = direct_tr["fraction"] - 0.05;
				if ( safe_f < 0.0 )
				{
					safe_f = 0.0;
				}
				pos = (
					prev_pos[0] + ( ( direct_pos[0] - prev_pos[0] ) * safe_f ),
					prev_pos[1] + ( ( direct_pos[1] - prev_pos[1] ) * safe_f ),
					prev_pos[2] + ( ( direct_pos[2] - prev_pos[2] ) * safe_f )
				);
				blade MoveTo( pos, step_dt );
				blade RotateRoll( spin_deg, step_dt );
				outbound_hits = outbound_hits + bz_special_boomerang_pierce_at( player, pos, dmg, max_pierce, undefined, blade );
				prev_pos = pos;
				apex = pos;
				wait( step_dt );
				break;
			}
			pos = direct_pos;
		}
		blade MoveTo( pos, step_dt );
		blade RotateRoll( spin_deg, step_dt );
		if ( s == 4 || s == 8 )
		{
			PlaySoundAtPosition( "attack_whoosh", pos );
		}
		outbound_hits = outbound_hits + bz_special_boomerang_pierce_at( player, pos, dmg, max_pierce, undefined, blade );
		prev_pos = pos;
		wait( step_dt );
	}

	// Return leg: completes the opposite side of the oval and dynamically homes into the player's hand.
	prev_pos = apex;
	last_catch_pos = start_pos;
	for ( s = 1; s <= steps; s++ )
	{
		if ( !IsDefined( blade ) || ( IsDefined( blade.bz_special_deleted ) && blade.bz_special_deleted ) ||
			bz_special_player_is_spectating( player ) )
		{
			break;
		}
		catch_pos = start_pos;
		if ( IsDefined( player ) && IsDefined( player.origin ) )
		{
			catch_pos = (
				player.origin[0] + ( right[0] * 6.0 ),
				player.origin[1] + ( right[1] * 6.0 ),
				player.origin[2] + 44.0
			);
		}
		last_catch_pos = catch_pos;
		t = ( s * 1.0 ) / ( steps * 1.0 );
		// Continue the same roll, slowing as the blade reaches the hand.
		spin_deg = 47.0 - 15.0 * t * t;
		bow = 4.0 * t * ( 1.0 - t );
		curve = bow * ret_arc;
		ret_lift = bow * 8.0;
		direct_pos = (
			apex[0] + ( ( catch_pos[0] - apex[0] ) * t ),
			apex[1] + ( ( catch_pos[1] - apex[1] ) * t ),
			apex[2] + ( ( catch_pos[2] - apex[2] ) * t )
		);
		pos = (
			direct_pos[0] + ( right[0] * curve ),
			direct_pos[1] + ( right[1] * curve ),
			direct_pos[2] + ret_lift
		);
		// On the final 2 return steps, allow direct hand-homing even if the player ducked around
		// a pillar/corner so the infinite single-item boomerang is never stranded out of reach.
		if ( s < ( steps - 1 ) )
		{
			step_tr = BulletTrace( prev_pos, pos, false, player );
			if ( IsDefined( step_tr ) && IsDefined( step_tr["fraction"] ) && step_tr["fraction"] < 1.0 )
			{
				// Slide along the unobstructed direct path toward player instead of clipping through a side wall.
				direct_tr = BulletTrace( prev_pos, direct_pos, false, player );
				if ( IsDefined( direct_tr ) && IsDefined( direct_tr["fraction"] ) && direct_tr["fraction"] < 1.0 )
				{
					safe_f = direct_tr["fraction"] - 0.05;
					if ( safe_f < 0.0 )
					{
						safe_f = 0.0;
					}
					pos = (
						prev_pos[0] + ( ( direct_pos[0] - prev_pos[0] ) * safe_f ),
						prev_pos[1] + ( ( direct_pos[1] - prev_pos[1] ) * safe_f ),
						prev_pos[2] + ( ( direct_pos[2] - prev_pos[2] ) * safe_f )
					);
				}
				else
				{
					pos = direct_pos;
				}
			}
		}
		else
		{
			pos = direct_pos;
		}
		blade MoveTo( pos, step_dt );
		blade RotateRoll( spin_deg, step_dt );
		if ( s == 3 || s == 7 )
		{
			PlaySoundAtPosition( "attack_whoosh", pos );
		}
		return_hits = return_hits + bz_special_boomerang_pierce_at( player, pos, dmg, max_pierce, undefined, blade );
		prev_pos = pos;
		wait( step_dt );
	}

	pierce_total = 0;
	if ( IsDefined( blade ) && IsDefined( blade.bz_pierced ) )
	{
		pierce_total = blade.bz_pierced.size;
	}
	still_live = IsDefined( blade ) && ( !IsDefined( blade.bz_special_deleted ) || !blade.bz_special_deleted );

	// The catch: clear the in-flight flag (the melee input throws again) BEFORE deleting the blade, so the
	// blade's Delete() firing notify("death") cannot abort the catch or its telemetry in WaW 1.7.
	if ( IsDefined( player ) )
	{
		player.bz_boomerang_in_flight = false;
	}
	caught_ok = still_live && IsDefined( player ) && IsAlive( player ) && !bz_special_player_is_downed( player ) && bz_special_owns_boomerang( player );
	refilled_clip = false;
	if ( caught_ok )
	{
		player PlayLocalSound( "knife_pull_plr" );
		refilled_clip = true;
	}
	if ( IsDefined( player ) )
	{
		bz_special_sync_war_club_melee_lock( player );
		bz_special_update_hud( player );
	}

	ret_fields = [];
	ret_fields[0] = bz_log_kv( "player", bz_get_player_label( player ) );
	ret_fields[1] = bz_log_kv( "model", bz_special_get_boomerang_model() );
	ret_fields[2] = bz_log_kv( "pierce", pierce_total );
	ret_fields[3] = bz_log_kv( "outbound_hits", outbound_hits );
	ret_fields[4] = bz_log_kv( "return_hits", return_hits );
	ret_fields[5] = bz_log_kv( "caught", bz_bool_int( caught_ok ) );
	ret_fields[6] = bz_log_kv( "refilled", bz_bool_int( refilled_clip ) );
	bz_log_emit( "SPECIAL_BOOMERANG_RETURN", bz_log_join( ret_fields ) );

	deleted = bz_special_untrack_and_delete_entity( blade );

	res = SpawnStruct();
	res.pierce_count = pierce_total;
	res.outbound_hits = outbound_hits;
	res.return_hits = return_hits;
	res.damage = dmg;
	res.caught = caught_ok;
	res.refilled_clip = refilled_clip;
	res.deleted = deleted;
	return res;
}

// ---------------------------------------------------------------------------
// 4. Portal Grenade (Coop-Safe ActionSlot 2 Weapon, Squad Spawn Warp)
// ---------------------------------------------------------------------------

bz_special_resolve_portal_fx_name()
{
	if ( IsDefined( level._effect ) )
	{
		if ( IsDefined( level._effect["transporter_ambient"] ) )
		{
			return "transporter_ambient";
		}
		if ( IsDefined( level._effect["transporter_beam"] ) )
		{
			return "transporter_beam";
		}
	}
	return "misc/fx_zombie_powerup_wave";
}

bz_special_snap_to_floor( origin, ignore_ent )
{
	if ( !IsDefined( origin ) )
	{
		return ( 0, 0, 0 );
	}
	start = ( origin[0], origin[1], origin[2] + 48.0 );
	end = ( origin[0], origin[1], origin[2] - 256.0 );
	tr = BulletTrace( start, end, false, ignore_ent );
	if ( IsDefined( tr ) && IsDefined( tr["fraction"] ) && tr["fraction"] < 1.0 && IsDefined( tr["position"] ) )
	{
		hit = tr["position"];
		return ( origin[0], origin[1], hit[2] + 2.0 );
	}
	return origin;
}

// spawnSpectator deletes the revive trigger but can leave IsAlive true.
bz_special_player_is_spectating( player )
{
	return !IsDefined( player ) ||
		( IsDefined( player.sessionstate ) && player.sessionstate != "playing" ) ||
		( IsDefined( player.is_zombie ) && player.is_zombie );
}

bz_special_player_is_downed( player )
{
	if ( bz_special_player_is_spectating( player ) )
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

bz_special_get_spawn_points()
{
	// S1: Stock WaW 1.7 maps store initial_spawn_points as script structs (via common_scripts\utility::getstructarray).
	spawns = common_scripts\utility::getstructarray( "initial_spawn_points", "targetname" );
	if ( IsDefined( spawns ) && spawns.size > 0 )
	{
		return spawns;
	}
	if ( IsDefined( level.initial_spawn_points ) && level.initial_spawn_points.size > 0 )
	{
		return level.initial_spawn_points;
	}
	spawns = GetEntArray( "initial_spawn_points", "targetname" );
	if ( IsDefined( spawns ) && spawns.size > 0 )
	{
		return spawns;
	}
	spawns = GetEntArray( "info_player_start", "classname" );
	if ( IsDefined( spawns ) && spawns.size > 0 )
	{
		return spawns;
	}
	return [];
}

bz_special_resolve_spawn_destination( player, slot_index )
{
	spawns = bz_special_get_spawn_points();
	base_org = undefined;
	base_ang = undefined;

	if ( spawns.size > 0 )
	{
		chosen = undefined;
		map_name = maps\_bz_hooks::bz_get_map_name();
		// S1/O4/F7: On Verruckt (nazi_zombie_asylum), honor the player's stock-assigned spawn wing
		// (player.respawn_point -> player.spawn_side -> closest to bz_initial_spawn_origin) so Portal
		// Grenade never warps a player across the locked power door to the opposite wing.
		if ( map_name == "nazi_zombie_asylum" && IsDefined( player ) )
		{
			if ( IsDefined( player.respawn_point ) && IsDefined( player.respawn_point.origin ) )
			{
				chosen = player.respawn_point;
			}
			else if ( IsDefined( player.spawn_side ) && player.spawn_side != "" )
			{
				side_spawns = [];
				for ( si = 0; si < spawns.size; si++ )
				{
					cand = spawns[si];
					if ( IsDefined( cand ) && IsDefined( cand.origin ) &&
						IsDefined( cand.script_noteworthy ) && cand.script_noteworthy == player.spawn_side )
					{
						side_spawns[side_spawns.size] = cand;
					}
				}
				if ( side_spawns.size > 0 )
				{
					sidx = Int( slot_index ) % side_spawns.size;
					if ( sidx < 0 )
					{
						sidx = 0;
					}
					chosen = side_spawns[sidx];
				}
			}
			if ( !IsDefined( chosen ) && IsDefined( player.bz_initial_spawn_origin ) )
			{
				best_dist = 9999999.0;
				for ( si = 0; si < spawns.size; si++ )
				{
					cand = spawns[si];
					if ( !IsDefined( cand ) || !IsDefined( cand.origin ) )
					{
						continue;
					}
					d = Distance( player.bz_initial_spawn_origin, cand.origin );
					if ( d < best_dist )
					{
						best_dist = d;
						chosen = cand;
					}
				}
			}
		}
		if ( !IsDefined( chosen ) )
		{
			idx = Int( slot_index ) % spawns.size;
			if ( idx < 0 )
			{
				idx = 0;
			}
			chosen = spawns[idx];
		}
		if ( IsDefined( chosen ) && IsDefined( chosen.origin ) )
		{
			base_org = chosen.origin;
		}
		if ( IsDefined( chosen ) && IsDefined( chosen.angles ) )
		{
			base_ang = chosen.angles;
		}
	}
	else if ( IsDefined( player ) && IsDefined( player.respawn_point ) && IsDefined( player.respawn_point.origin ) )
	{
		base_org = player.respawn_point.origin;
		if ( IsDefined( player.respawn_point.angles ) )
		{
			base_ang = player.respawn_point.angles;
		}
	}
	else if ( IsDefined( player ) && IsDefined( player.bz_initial_spawn_origin ) )
	{
		base_org = player.bz_initial_spawn_origin;
		base_ang = player.bz_initial_spawn_angles;
	}

	if ( !IsDefined( base_org ) )
	{
		return undefined;
	}

	// Anti-stack ring offset so Co-op teammates never clip inside each other at spawn
	ring = Int( slot_index ) % 4;
	if ( ring < 0 )
	{
		ring = 0;
	}
	ox = 36.0;
	oy = 0.0;
	if ( ring == 1 )
	{
		ox = -36.0;
		oy = 0.0;
	}
	else if ( ring == 2 )
	{
		ox = 0.0;
		oy = 36.0;
	}
	else if ( ring == 3 )
	{
		ox = 0.0;
		oy = -36.0;
	}

	raw_dest = ( base_org[0] + ox, base_org[1] + oy, base_org[2] );
	h_start = ( base_org[0], base_org[1], base_org[2] + 24.0 );
	h_end = ( raw_dest[0], raw_dest[1], base_org[2] + 24.0 );
	tr = BulletTrace( h_start, h_end, false, player );
	dest = raw_dest;
	if ( IsDefined( tr ) && IsDefined( tr["fraction"] ) && tr["fraction"] < 1.0 )
	{
		safe_frac = tr["fraction"] - 0.15;
		if ( safe_frac < 0.0 )
		{
			safe_frac = 0.0;
		}
		dest = ( base_org[0] + ( ox * safe_frac ), base_org[1] + ( oy * safe_frac ), base_org[2] );
	}

	dest = bz_special_snap_to_floor( dest, player );

	res = SpawnStruct();
	res.origin = dest;
	res.angles = base_ang;
	return res;
}

bz_special_sync_portal_actionslot( player )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) || !IsAlive( player ) || bz_special_player_is_downed( player ) )
	{
		return false;
	}
	if ( !maps\_bz_state::bz_state_owns_portal_grenade( player ) )
	{
		return false;
	}

	if ( !player HasWeapon( "bz_portal_grenade" ) )
	{
		player GiveWeapon( "bz_portal_grenade" );
	}
	player SetActionSlot( 2, "weapon", "bz_portal_grenade" );

	charges = maps\_bz_state::bz_state_get_portal_charges( player );
	if ( charges < 0 )
	{
		charges = 0;
	}
	player SetWeaponAmmoClip( "bz_portal_grenade", charges );
	player SetWeaponAmmoStock( "bz_portal_grenade", 0 );
	return true;
}

bz_special_switch_back_to_primary( player )
{
	if ( !IsDefined( player ) || !IsAlive( player ) )
	{
		return;
	}
	primaries = player GetWeaponsListPrimaries();
	if ( !IsDefined( primaries ) || primaries.size <= 0 )
	{
		return;
	}
	for ( i = 0; i < primaries.size; i++ )
	{
		w = primaries[i];
		if ( IsDefined( w ) && w != "" && w != "none" && !bz_special_is_melee_slot_viewmodel( w ) && player HasWeapon( w ) )
		{
			player SwitchToWeapon( w );
			return;
		}
	}
}

// Animate the tracked anchor itself. The portal logic and stock FX start at
// the original time, and closing a portal also cancels its visual in flight.
bz_special_portal_orb_arc( orb, start_pos, land_pos )
{
	level endon( "end_game" );
	if ( !IsDefined( orb ) || !orb.bz_in_flight )
	{
		return;
	}

	dist = Distance( start_pos, land_pos );
	steps = 6;
	step_dt = 0.05;
	arc_lift = dist * 0.22;
	if ( arc_lift > 64.0 )
	{
		arc_lift = 64.0;
	}
	if ( arc_lift < 16.0 )
	{
		arc_lift = 16.0;
	}

	for ( s = 1; s <= steps; s++ )
	{
		if ( !IsDefined( orb ) || ( IsDefined( orb.bz_special_deleted ) && orb.bz_special_deleted ) )
		{
			return;
		}
		t = ( s * 1.0 ) / ( steps * 1.0 );
		lift = 4.0 * t * ( 1.0 - t ) * arc_lift;
		pt = (
			start_pos[0] + ( ( land_pos[0] - start_pos[0] ) * t ),
			start_pos[1] + ( ( land_pos[1] - start_pos[1] ) * t ),
			start_pos[2] + ( ( land_pos[2] - start_pos[2] ) * t ) + lift
		);
		orb MoveTo( pt, step_dt );
		// Brake on approach before the slower hover takes over.
		orb RotateYaw( 12.0 + ( steps - s ) * 9.0, step_dt );
		wait( step_dt );
	}

	if ( IsDefined( orb ) && ( !IsDefined( orb.bz_special_deleted ) || !orb.bz_special_deleted ) )
	{
		orb.bz_in_flight = false;
	}
}

bz_special_try_activate_portal( player )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) || !IsAlive( player ) || bz_special_player_is_downed( player ) )
	{
		return undefined;
	}

	if ( !maps\_bz_state::bz_state_owns_portal_grenade( player ) )
	{
		return undefined;
	}

	cooldown_sec = maps\_bz_rules::bz_get_portal_cooldown();
	now = GetTime();
	if ( IsDefined( player.bz_portal_next_ready_time ) && now < player.bz_portal_next_ready_time )
	{
		bz_special_sync_portal_actionslot( player );
		bz_special_update_hud( player );
		return undefined;
	}

	if ( !maps\_bz_state::bz_state_try_consume_portal_charge( player ) )
	{
		bz_special_sync_portal_actionslot( player );
		bz_special_update_hud( player );
		return undefined;
	}

	player.bz_portal_next_ready_time = now + Int( cooldown_sec * 1000 );
	bz_special_sync_portal_actionslot( player );
	bz_special_update_hud( player );

	bz_special_ensure_level_tables();

	eye = player GetEye();
	angles = player GetPlayerAngles();
	fwd = AnglesToForward( angles );
	throw_dist = 220.0;
	raw_target = (
		eye[0] + ( fwd[0] * throw_dist ),
		eye[1] + ( fwd[1] * throw_dist ),
		eye[2] + ( fwd[2] * throw_dist )
	);

	land_pos = raw_target;
	tr = BulletTrace( eye, raw_target, false, player );
	if ( IsDefined( tr ) && IsDefined( tr["fraction"] ) && tr["fraction"] < 1.0 )
	{
		safe_frac = tr["fraction"] - 0.10;
		if ( safe_frac < 0.0 )
		{
			safe_frac = 0.0;
		}
		land_pos = (
			eye[0] + ( ( raw_target[0] - eye[0] ) * safe_frac ),
			eye[1] + ( ( raw_target[1] - eye[1] ) * safe_frac ),
			eye[2] + ( ( raw_target[2] - eye[2] ) * safe_frac )
		);
	}
	land_pos = bz_special_snap_to_floor( land_pos, player );

	duration = maps\_bz_rules::bz_get_portal_duration();
	fx_name = bz_special_resolve_portal_fx_name();

	portal = Spawn( "script_origin", land_pos );
	portal.bz_special_kind = "portal";
	portal.bz_owner = player;
	portal.bz_active = true;
	portal.bz_radius = 96.0;
	portal.bz_duration = duration;
	portal.bz_fx_name = fx_name;
	portal.bz_teleport_count = 0;
	portal.bz_arrivals = [];

	// Cover the entire trigger on a close throw. A recent warp through
	// a teammate's portal can already have a longer lock.
	if ( IsDefined( player.origin ) && Distance( player.origin, land_pos ) <= portal.bz_radius &&
		( !IsDefined( player.bz_portal_warp_lock_until ) || player.bz_portal_warp_lock_until < now + 750 ) )
	{
		player.bz_portal_warp_lock_until = now + 750;
	}

	bz_special_track_entity( portal );
	level.bz_special_portals[level.bz_special_portals.size] = portal;

	// Distinct glowing 3D violet-blue Portal Orb anchor hovering above the portal center
	// so portals look unmistakable across all 4 Stock Maps (never confused with Acid Puddles or Power-Ups).
	anchor_pos = ( land_pos[0], land_pos[1], land_pos[2] + 44.0 );
	// Start clear of the camera. A point-blank throw simply appears at rest.
	launch_pos = anchor_pos;
	if ( Distance( eye, anchor_pos ) > 52.0 )
	{
		launch_pos = eye + ( VectorNormalize( anchor_pos - eye ) * 28.0 );
	}
	anchor_orb = Spawn( "script_model", launch_pos );
	anchor_orb.bz_in_flight = Distance( launch_pos, anchor_pos ) > 0;
	anchor_orb SetModel( "bz_portal_orb_air" );
	anchor_orb SetContents( 0 );
	anchor_orb NotSolid();
	anchor_orb.bz_special_kind = "portal_anchor";
	anchor_orb.bz_owner = player;
	bz_special_track_entity( anchor_orb );
	portal.bz_anchor_model = anchor_orb;

	// Use deletable SpawnFx + TriggerFx for looping portal FX so closing or end_game stops it cleanly.
	portal_fx = bz_special_resolve_stock_fx( "portal" );
	fx_ent = undefined;
	if ( IsDefined( portal_fx ) )
	{
		fx_ent = SpawnFx( portal_fx, land_pos );
		if ( IsDefined( fx_ent ) )
		{
			fx_ent.bz_special_kind = "portal_fx";
			fx_ent.bz_owner = player;
			TriggerFx( fx_ent );
			bz_special_track_entity( fx_ent );
		}
	}
	portal.bz_fx_ent = fx_ent;
	PlaySoundAtPosition( "spawn_powerup", land_pos );

	level thread bz_special_portal_orb_arc( anchor_orb, launch_pos, anchor_pos );

	charges_left = maps\_bz_state::bz_state_get_portal_charges( player );
	fields = [];
	fields[0] = bz_log_kv( "player", maps\_bz_hooks::bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "map", maps\_bz_hooks::bz_get_map_name() );
	fields[2] = bz_log_kv( "x", Int( land_pos[0] ) );
	fields[3] = bz_log_kv( "y", Int( land_pos[1] ) );
	fields[4] = bz_log_kv( "z", Int( land_pos[2] ) );
	fields[5] = bz_log_kv( "duration", Int( duration ) );
	fields[6] = bz_log_kv( "charges_left", charges_left );
	fields[7] = bz_log_kv( "fx", fx_name );
	bz_log_emit( "SPECIAL_PORTAL_OPEN", bz_log_join( fields ) );

	level thread bz_special_portal_think( portal, player );
	return portal;
}

// Synchronous/testable portal tick: strictly iterates GetPlayers() so zombies are NEVER teleported.
bz_special_portal_tick( portal, owner )
{
	if ( !bz_elements_enabled() || !IsDefined( portal ) || !IsDefined( portal.bz_active ) || !portal.bz_active )
	{
		return 0;
	}
	if ( !IsDefined( portal.origin ) )
	{
		return 0;
	}

	radius = 96.0;
	if ( IsDefined( portal.bz_radius ) && portal.bz_radius > 0.0 )
	{
		radius = portal.bz_radius;
	}

	now = GetTime();
	warped = 0;
	players = GetPlayers();
	if ( !IsDefined( players ) )
	{
		return 0;
	}

	for ( i = 0; i < players.size; i++ )
	{
		p = players[i];
		if ( !IsDefined( p ) || !IsPlayer( p ) || !IsAlive( p ) || bz_special_player_is_downed( p ) || !IsDefined( p.origin ) )
		{
			continue;
		}
		// A portal over spawn must not restart the warp every 1.5 seconds.
		// Check exits even during the lock so a real re-entry still works.
		slot = p GetEntityNumber();
		dist = Distance( p.origin, portal.origin );
		if ( IsDefined( portal.bz_arrivals[slot] ) && portal.bz_arrivals[slot] == p )
		{
			if ( dist > radius )
			{
				portal.bz_arrivals[slot] = undefined;
			}
			continue;
		}
		if ( IsDefined( p.bz_portal_warp_lock_until ) && now < p.bz_portal_warp_lock_until )
		{
			continue;
		}

		if ( dist <= radius )
		{
			dest = bz_special_resolve_spawn_destination( p, slot );
			if ( !IsDefined( dest ) || !IsDefined( dest.origin ) )
			{
				continue;
			}
			p SetOrigin( dest.origin );
			if ( Distance( dest.origin, portal.origin ) <= radius )
			{
				portal.bz_arrivals[slot] = p;
			}
			if ( IsDefined( dest.angles ) )
			{
				p SetPlayerAngles( dest.angles );
			}
			p SetTransported( 1.5 );
			p PlayLocalSound( "powerup_grabbed" );
			p.bz_portal_warp_lock_until = now + 1500;
			portal.bz_teleport_count = portal.bz_teleport_count + 1;
			warped++;

			fields = [];
			fields[0] = bz_log_kv( "owner", maps\_bz_hooks::bz_get_player_label( owner ) );
			fields[1] = bz_log_kv( "target", maps\_bz_hooks::bz_get_player_label( p ) );
			fields[2] = bz_log_kv( "x", Int( dest.origin[0] ) );
			fields[3] = bz_log_kv( "y", Int( dest.origin[1] ) );
			fields[4] = bz_log_kv( "z", Int( dest.origin[2] ) );
			bz_log_emit( "SPECIAL_PORTAL_TELEPORT", bz_log_join( fields ) );
		}
	}

	return warped;
}

bz_special_close_portal( portal )
{
	if ( !IsDefined( portal ) )
	{
		return false;
	}
	portal.bz_active = false;
	if ( IsDefined( portal.bz_anchor_model ) )
	{
		anchor_orb = portal.bz_anchor_model;
		portal.bz_anchor_model = undefined;
		bz_special_untrack_and_delete_entity( anchor_orb );
	}
	if ( IsDefined( portal.bz_fx_ent ) )
	{
		fx_ent = portal.bz_fx_ent;
		portal.bz_fx_ent = undefined;
		bz_special_untrack_and_delete_entity( fx_ent );
	}
	return bz_special_untrack_and_delete_entity( portal );
}

bz_special_portal_think( portal, owner )
{
	level endon( "end_game" );
	if ( !IsDefined( portal ) )
	{
		return;
	}
	portal endon( "death" );

	duration = maps\_bz_rules::bz_get_portal_duration();
	if ( IsDefined( portal.bz_duration ) && portal.bz_duration > 0.0 )
	{
		duration = portal.bz_duration;
	}

	// Start at mid-height, rising. The trigger and floor effect stay fixed.
	phase = 4;
	elapsed = 0.0;
	while ( elapsed < duration && IsDefined( portal ) && IsDefined( portal.bz_active ) && portal.bz_active )
	{
		bz_special_portal_tick( portal, owner );
		if ( IsDefined( portal.bz_anchor_model ) && !portal.bz_anchor_model.bz_in_flight &&
			( !IsDefined( portal.bz_anchor_model.bz_special_deleted ) || !portal.bz_anchor_model.bz_special_deleted ) )
		{
			// Ease through the top and bottom of a 1.6 s hover without
			// accumulating drift or issuing a second move during the throw.
			t = phase / 8.0;
			if ( t > 1.0 )
			{
				t = 2.0 - t;
			}
			lift = 4.0 * t * t * ( 3.0 - 2.0 * t ) - 2.0;
			phase = ( phase + 1 ) % 16;

			// In the final 1.5 s the cage winds up and drops toward the portal.
			closing = 0.0;
			if ( duration - elapsed < 1.5 )
			{
				closing = 1.0 - ( duration - elapsed ) / 1.5;
			}
			height = 44.0 + lift * ( 1.0 - closing ) - 13.0 * closing * closing;
			portal.bz_anchor_model MoveTo( portal.origin + ( 0, 0, height ), 0.1 );
			portal.bz_anchor_model RotateYaw( 12.0 + 23.0 * closing, 0.1 );
		}
		wait( 0.1 );
		elapsed = elapsed + 0.1;
	}

	bz_special_close_portal( portal );
}

// ---------------------------------------------------------------------------
// 5. Special Weapons Top-Right ASCII HUD Lane (y = bz_get_hud_lane_y(68))
// ---------------------------------------------------------------------------

bz_special_format_hud_text( player )
{
	if ( !IsDefined( player ) )
	{
		return "";
	}

	parts = [];
	melee_slot = bz_state_get_melee_slot( player );
	if ( melee_slot == "war_club" )
	{
		parts[parts.size] = "MELEE: WAR CLUB";
	}
	else if ( melee_slot == "boomerang" )
	{
		if ( IsDefined( player.bz_boomerang_in_flight ) && player.bz_boomerang_in_flight )
		{
			parts[parts.size] = "MELEE: BOOMERANG (OUT)";
		}
		else
		{
			parts[parts.size] = "MELEE: BOOMERANG";
		}
	}

	if ( maps\_bz_state::bz_state_owns_portal_grenade( player ) )
	{
		charges = maps\_bz_state::bz_state_get_portal_charges( player );
		portal_lbl = "PORTAL: " + charges;
		if ( IsDefined( player.bz_portal_next_ready_time ) && GetTime() < Int( player.bz_portal_next_ready_time ) )
		{
			cd_rem = Int( ( Int( player.bz_portal_next_ready_time ) - GetTime() + 999 ) / 1000 );
			if ( cd_rem > 0 )
			{
				portal_lbl = portal_lbl + " (CD " + cd_rem + "s)";
			}
		}
		parts[parts.size] = portal_lbl;
	}

	if ( parts.size == 0 )
	{
		return "";
	}

	out = parts[0];
	for ( i = 1; i < parts.size; i++ )
	{
		out = out + " | " + parts[i];
	}
	return out;
}

bz_special_track_hud_elem( hud )
{
	if ( !IsDefined( hud ) )
	{
		return;
	}
	bz_special_ensure_level_tables();
	level.bz_special_hud_elems[level.bz_special_hud_elems.size] = hud;
}

bz_special_update_hud( player )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) )
	{
		return;
	}

	text = bz_special_format_hud_text( player );
	if ( text == "" )
	{
		if ( IsDefined( player.bz_special_hud ) )
		{
			player.bz_special_hud.alpha = 0;
			player.bz_special_hud_text = "";
		}
		return;
	}

	if ( !IsDefined( player.bz_special_hud ) )
	{
		hud = NewClientHudElem( player );
		hud.alignX = "right";
		hud.alignY = "top";
		hud.horzAlign = "right";
		hud.vertAlign = "top";
		hud.x = -12;
		hud.y = maps\_bz_hooks::bz_get_hud_lane_y( 32 );
		hud.foreground = true;
		hud.sort = 6;
		hud.hidewheninmenu = true;
		hud.fontScale = 1.25;
		hud.color = ( 0.72, 0.90, 1.0 );
		hud.alpha = 0.9;
		player.bz_special_hud = hud;
		player.bz_special_hud_text = undefined;
		bz_special_track_hud_elem( hud );
	}

	player.bz_special_hud.alpha = 0.9;
	if ( !IsDefined( player.bz_special_hud_text ) || player.bz_special_hud_text != text )
	{
		player.bz_special_hud SetText( text );
		player.bz_special_hud_text = text;
	}
}

bz_special_destroy_player_hud( player )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}

	destroyed = false;
	if ( IsDefined( player.bz_special_hud ) )
	{
		hud = player.bz_special_hud;
		player.bz_special_hud = undefined;

		if ( IsDefined( level.bz_special_hud_elems ) )
		{
			kept = [];
			for ( i = 0; i < level.bz_special_hud_elems.size; i++ )
			{
				cur = level.bz_special_hud_elems[i];
				if ( IsDefined( cur ) && cur != hud )
				{
					kept[kept.size] = cur;
				}
			}
			level.bz_special_hud_elems = kept;
		}

		hud Destroy();
		destroyed = true;
	}
	player.bz_special_hud_text = undefined;
	return destroyed;
}

bz_special_destroy_all_huds()
{
	players = GetPlayers();
	if ( IsDefined( players ) )
	{
		for ( i = 0; i < players.size; i++ )
		{
			if ( IsDefined( players[i] ) )
			{
				bz_special_destroy_player_hud( players[i] );
			}
		}
	}

	if ( IsDefined( level.bz_special_hud_elems ) )
	{
		for ( i = 0; i < level.bz_special_hud_elems.size; i++ )
		{
			elem = level.bz_special_hud_elems[i];
			if ( IsDefined( elem ) )
			{
				elem Destroy();
			}
		}
		level.bz_special_hud_elems = [];
	}
}

// ---------------------------------------------------------------------------
// Dedicated Child Watcher Threads (All endon/waittill Isolated Here)
// ---------------------------------------------------------------------------

bz_special_ensure_player_watchers( player )
{
	if ( !IsDefined( player ) )
	{
		return;
	}

	if ( IsDefined( player.bz_special_watchers_started ) && player.bz_special_watchers_started )
	{
		return;
	}
	player.bz_special_watchers_started = true;

	player thread bz_special_watch_portal_command();
	player thread bz_special_watch_portal_notify();
	player thread bz_special_watch_boomerang_recovery();
	player thread bz_special_watch_war_club_melee();
	player thread bz_special_watch_player_disconnect();

	if ( !IsDefined( player.bz_special_max_ammo_watch_started ) || !player.bz_special_max_ammo_watch_started )
	{
		player.bz_special_max_ammo_watch_started = true;
		player thread bz_special_watch_max_ammo();
	}
}

// Live Portal cooldown HUD refresh thread (replaces legacy USE+MELEE chord polling;
// Portal Grenade is now deployed via Co-op-safe ActionSlot 2 weapon bz_portal_grenade - ADR-0006).
bz_special_watch_portal_command()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.5 );
		if ( !bz_elements_enabled() || !IsDefined( self ) || !IsAlive( self ) )
		{
			continue;
		}
		if ( !maps\_bz_state::bz_state_owns_portal_grenade( self ) )
		{
			continue;
		}
		if ( IsDefined( self.bz_portal_next_ready_time ) && Int( self.bz_portal_next_ready_time ) > 0 )
		{
			bz_special_update_hud( self );
			if ( GetTime() >= Int( self.bz_portal_next_ready_time ) )
			{
				self.bz_portal_next_ready_time = 0;
				bz_special_update_hud( self );
			}
		}
	}
}

bz_special_watch_portal_notify()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "bz_portal_throw" );
		if ( bz_elements_enabled() )
		{
			bz_special_try_activate_portal( self );
		}
	}
}

bz_special_owns_boomerang( player )
{
	if ( !IsDefined( player ) || !bz_elements_enabled() )
	{
		return false;
	}
	return bz_state_get_melee_slot( player ) == "boomerang";
}

// Failsafe: a flight that never finished (its thread ended with the blade, a teleport, a down) hands
// the Boomerang back after 2.5 s, longer than any full flight (22 steps of 0.05 s plus the throw).
bz_special_ensure_boomerang_recovered( player, force_restore )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) )
	{
		return false;
	}
	in_flight = IsDefined( player.bz_boomerang_in_flight ) && player.bz_boomerang_in_flight;
	if ( !in_flight )
	{
		return false;
	}
	elapsed_ms = 99999;
	if ( IsDefined( player.bz_boomerang_throw_time ) )
	{
		elapsed_ms = GetTime() - Int( player.bz_boomerang_throw_time );
	}
	if ( ( IsDefined( force_restore ) && force_restore ) || !bz_special_owns_boomerang( player ) || elapsed_ms >= 2500 )
	{
		player.bz_boomerang_in_flight = false;
		bz_special_sync_war_club_melee_lock( player );
		bz_special_update_hud( player );
		return true;
	}
	return false;
}

// Weapons a melee viewmodel swap must never interrupt: a perk bottle, the Bowie flourish, a syrette,
// the knuckle crack, or any other moment stock scripts own the player's hands.
bz_special_melee_swap_blocked( player )
{
	if ( IsDefined( player.is_drinking ) || IsDefined( player.teleport_origin ) ||
		IsDefined( player.reviveProgressBar ) || IsDefined( player.coop_frozen ) )
	{
		return true;
	}
	// The engine's current weapon lags the switch into a stock animation.
	weapons = player GetWeaponsList();
	for ( i = 0; IsDefined( weapons ) && i < weapons.size; i++ )
	{
		w = weapons[i];
		if ( IsSubStr( w, "perk_bottle" ) || w == "zombie_bowie_flourish" || w == "zombie_knuckle_crack" || w == "syrette" )
		{
			return true;
		}
	}
	cur = player GetCurrentWeapon();
	if ( !IsDefined( cur ) )
	{
		return false;
	}
	return IsSubStr( cur, "perk_bottle" ) || cur == "zombie_bowie_flourish" || cur == "zombie_knuckle_crack" || cur == "syrette";
}

// Melee press with the Boomerang in the Melee Slot and in hand: borrow its viewmodel for the throw.
bz_special_trigger_boomerang_throw( player )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) || !IsAlive( player ) || bz_special_player_is_downed( player ) )
	{
		return false;
	}
	if ( !bz_special_owns_boomerang( player ) || player HasWeapon( "bz_war_club" ) )
	{
		return false;
	}
	if ( ( IsDefined( player.bz_boomerang_in_flight ) && player.bz_boomerang_in_flight ) ||
		( IsDefined( player.bz_boomerang_throwing ) && player.bz_boomerang_throwing ) )
	{
		return false;
	}
	now = GetTime();
	if ( IsDefined( player.bz_boomerang_last_throw_ms ) && ( now - Int( player.bz_boomerang_last_throw_ms ) ) < 600 )
	{
		return false;
	}
	if ( bz_special_melee_swap_blocked( player ) )
	{
		return false;
	}
	player.bz_boomerang_last_throw_ms = now;
	player.bz_boomerang_throwing = true;
	prev_weap = player GetCurrentWeapon();
	player.bz_borrowed_from_weapon = prev_weap;
	if ( !player HasWeapon( "bz_blade_boomerang" ) )
	{
		player GiveWeapon( "bz_blade_boomerang" );
	}
	// An empty clip: the borrowed viewmodel can only show the throw, never fire a second blade.
	player SetWeaponAmmoClip( "bz_blade_boomerang", 0 );
	player SetWeaponAmmoStock( "bz_blade_boomerang", 0 );
	player HideViewModel();
	player SwitchToWeapon( "bz_blade_boomerang" );
	player thread bz_special_boomerang_throw_release( prev_weap );
	return true;
}

// Seconds from the throw animation starting on screen to the blade leaving the hand.
bz_special_boomerang_release_delay_sec()
{
	return 0.20;
}

bz_special_boomerang_throw_release( prev_weap )
{
	self endon( "disconnect" );
	self endon( "bz_borrowed_weapon_handoff" );
	level endon( "end_game" );

	boom = "bz_blade_boomerang";
	for ( t = 0; t < 12 && IsDefined( self ) && self HasWeapon( boom ) && ( self GetCurrentWeapon() ) != boom; t++ )
	{
		wait( 0.05 );
	}
	if ( !IsDefined( self ) )
	{
		return;
	}
	self ShowViewModel();
	// A timed-out raise or a switch during the windup cancels the blade, but still returns the loan.
	if ( self HasWeapon( boom ) && ( self GetCurrentWeapon() ) == boom )
	{
		wait( bz_special_boomerang_release_delay_sec() );
		if ( !IsDefined( self ) )
		{
			return;
		}
		if ( IsAlive( self ) && !bz_special_player_is_downed( self ) && bz_special_owns_boomerang( self ) &&
			self HasWeapon( boom ) && ( self GetCurrentWeapon() ) == boom )
		{
			bz_special_fire_blade_boomerang( self, boom );
		}
	}
	if ( self HasWeapon( boom ) )
	{
		cur = self GetCurrentWeapon();
		if ( IsDefined( prev_weap ) && prev_weap != "" && prev_weap != "none" && !bz_special_is_melee_slot_viewmodel( prev_weap ) && self HasWeapon( prev_weap ) )
		{
			if ( !IsDefined( cur ) || cur == boom )
			{
				self SwitchToWeapon( prev_weap );
			}
		}
		else if ( !IsDefined( cur ) || cur == boom )
		{
			bz_special_switch_back_to_primary( self );
		}
		self TakeWeapon( boom );
	}
	self.bz_boomerang_throwing = false;
}

bz_special_watch_boomerang_recovery()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		wait( 0.25 );
		if ( bz_elements_enabled() && IsDefined( self ) && IsAlive( self ) )
		{
			bz_special_ensure_boomerang_recovered( self, false );
		}
	}
}

bz_special_watch_war_club_melee()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	// Sample every tick, including through Last Stand. A button held across
	// a down or a catch must come up before it can start a new swing.
	held = false;
	for ( ;; )
	{
		bz_special_sync_war_club_melee_lock( self );
		alive = IsAlive( self );
		pressed = !alive || self MeleeButtonPressed();
		if ( !alive || bz_special_player_is_downed( self ) )
		{
			// Spectator flight is not a jump into a landing smash.
			self.bz_air_start_ms = -1;
			self.bz_landed_ms = -1;
		}
		else
		{
			bz_special_track_player_air( self );
			if ( pressed && !held && bz_elements_enabled() &&
				( !IsDefined( self.bz_station_open ) || !self.bz_station_open ) )
			{
				slot = bz_state_get_melee_slot( self );
				if ( slot == "war_club" )
				{
					bz_special_trigger_war_club_swing( self, true );
				}
				else if ( slot == "boomerang" )
				{
					bz_special_trigger_boomerang_throw( self );
				}
			}
		}
		held = pressed;
		wait( 0.05 );
	}
}

bz_special_watch_player_disconnect()
{
	level endon( "end_game" );
	self waittill( "disconnect" );
	bz_special_destroy_player_entities( self );
	bz_special_destroy_player_hud( self );
}

bz_special_watch_max_ammo()
{
	self endon( "disconnect" );
	level endon( "end_game" );

	for ( ;; )
	{
		self waittill( "zmb_max_ammo" );
		bz_special_on_max_ammo( self );
	}
}

// ---------------------------------------------------------------------------
// Lifecycle & Damage Hooks (Synchronous - Zero endon() Allowed Here)
// ---------------------------------------------------------------------------

bz_special_on_pre_init()
{
	if ( !bz_elements_enabled() )
	{
		return;
	}
	PrecacheItem( "bz_portal_grenade" );
	PrecacheItem( "bz_war_club" );
	PrecacheItem( "bz_blade_boomerang" );
	PrecacheModel( "bz_crossbow_bolt" );
	PrecacheModel( bz_special_get_boomerang_model() );
	PrecacheModel( "bz_portal_orb_air" );
}

bz_special_on_init()
{
	if ( !bz_elements_enabled() )
	{
		return;
	}
	bz_special_ensure_level_tables();
}

bz_special_on_player_connect( player )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) )
	{
		return;
	}
	maps\_bz_state::bz_state_ensure_init( player );
	bz_special_sync_melee_slot_perk( player );
	bz_special_sync_portal_actionslot( player );
	bz_special_ensure_boomerang_recovered( player, true );
	bz_special_ensure_player_watchers( player );
	bz_special_update_hud( player );
}

bz_special_on_player_spawned( player )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) )
	{
		return;
	}
	if ( !IsDefined( player.bz_initial_spawn_origin ) &&
		IsAlive( player ) &&
		!bz_special_player_is_downed( player ) &&
		IsDefined( player.origin ) )
	{
		player.bz_initial_spawn_origin = player.origin;
		if ( IsDefined( player.angles ) )
		{
			player.bz_initial_spawn_angles = player.angles;
		}
	}
	bz_special_on_player_connect( player );
}

// Stock has restored the weapons. Keep the current charges and any blade still in flight.
bz_special_on_player_revive_settled( player )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) )
	{
		return;
	}
	bz_special_sync_melee_slot_perk( player );
	bz_special_sync_portal_actionslot( player );
	bz_special_update_hud( player );
}

bz_special_on_round_start( round_num )
{
	if ( !bz_elements_enabled() )
	{
		return;
	}
	if ( IsDefined( round_num ) && Int( round_num ) > 0 )
	{
		level.bz_special_round = Int( round_num );
	}

	players = GetPlayers();
	if ( IsDefined( players ) )
	{
		for ( i = 0; i < players.size; i++ )
		{
			p = players[i];
			if ( IsDefined( p ) )
			{
				if ( ( !IsDefined( round_num ) || Int( round_num ) <= 1 ) &&
					!IsDefined( p.bz_initial_spawn_origin ) &&
					IsAlive( p ) &&
					!bz_special_player_is_downed( p ) &&
					IsDefined( p.origin ) )
				{
					p.bz_initial_spawn_origin = p.origin;
					if ( IsDefined( p.angles ) )
					{
						p.bz_initial_spawn_angles = p.angles;
					}
				}
				if ( maps\_bz_state::bz_state_owns_portal_grenade( p ) )
				{
					maps\_bz_state::bz_state_on_round_start( p );
					bz_special_sync_portal_actionslot( p );
					bz_special_update_hud( p );
				}
			}
		}
	}
}

bz_special_on_max_ammo( player )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) )
	{
		return false;
	}

	// Ownership checks lazily initialize state. Skip players without Base Zombies state.
	if ( !IsDefined( player.bz_initialized ) || !player.bz_initialized ||
		!maps\_bz_state::bz_state_owns_portal_grenade( player ) )
	{
		return false;
	}

	maps\_bz_state::bz_state_fill_portal_charges( player );
	charges = player.bz_portal_charges;
	bz_special_sync_portal_actionslot( player );
	bz_special_update_hud( player );

	fields = [];
	fields[0] = bz_log_kv( "player", maps\_bz_hooks::bz_get_player_label( player ) );
	fields[1] = bz_log_kv( "reason", "max_ammo" );
	fields[2] = bz_log_kv( "charges", charges );
	bz_log_emit( "SPECIAL_PORTAL_REFILL", bz_log_join( fields ) );
	return true;
}

bz_special_on_item_purchased( ctx )
{
	if ( !bz_elements_enabled() || !IsDefined( ctx ) || !IsDefined( ctx.player ) )
	{
		return;
	}

	cat = bz_normalize_id( ctx.category );
	if ( cat == "special_gear" )
	{
		bz_special_sync_melee_slot_perk( ctx.player );
		bz_special_sync_portal_actionslot( ctx.player );
		bz_special_update_hud( ctx.player );
	}
	else if ( cat == "apex" && bz_normalize_id( ctx.item_id ) == "grenadier" )
	{
		bz_special_sync_portal_actionslot( ctx.player );
		bz_special_update_hud( ctx.player );
	}
}

bz_special_on_weapon_fired( player, weapon_name )
{
	if ( !bz_elements_enabled() || !IsDefined( player ) )
	{
		return;
	}

	weap = bz_normalize_id( weapon_name );
	base_weap = maps\_bz_rules::bz_strip_pap_suffix( weap );
	if ( base_weap == "bz_multi_crossbow" )
	{
		bz_special_fire_multi_crossbow( player, weap );
		return;
	}
	if ( weap == "bz_portal_grenade" )
	{
		if ( bz_special_player_is_downed( player ) )
		{
			return;
		}
		portal = bz_special_try_activate_portal( player );
		if ( !IsDefined( portal ) )
		{
			player PlayLocalSound( "no_purchase" );
		}
		bz_special_switch_back_to_primary( player );
		return;
	}
	if ( bz_special_is_war_club_weapon( weap ) )
	{
		bz_special_switch_back_to_primary( player );
		return;
	}
}

bz_special_on_actor_damage( zombie, ctx )
{
	if ( !bz_elements_enabled() || !IsDefined( ctx ) )
	{
		return;
	}

	attacker = ctx.attacker;
	if ( !IsDefined( attacker ) || !IsPlayer( attacker ) )
	{
		return;
	}

	mod = bz_normalize_id( ctx.mod );
	if ( mod != "mod_melee" )
	{
		return;
	}

	// Der Riese's stock wall Bowie replaces the War Club or Boomerang, so two melee weapons never stack.
	if ( attacker HasPerk( "specialty_altmelee" ) || ( IsDefined( attacker.has_altmelee ) && attacker.has_altmelee ) )
	{
		bz_special_take_stock_bowie( attacker );
	}

	if ( bz_state_get_melee_slot( attacker ) != "war_club" )
	{
		return;
	}

	if ( IsDefined( attacker.bz_war_club_cleaving ) && attacker.bz_war_club_cleaving )
	{
		return;
	}

	base_dmg = 150;
	if ( IsDefined( ctx.base_damage ) && Int( ctx.base_damage ) > 0 )
	{
		base_dmg = Int( ctx.base_damage );
	}

	zhp = 0;
	if ( IsDefined( zombie ) && IsDefined( zombie.health ) && Int( zombie.health ) > 0 )
	{
		zhp = Int( zombie.health );
	}
	else if ( IsDefined( zombie ) && IsDefined( zombie.maxhealth ) && Int( zombie.maxhealth ) > 0 )
	{
		zhp = Int( zombie.maxhealth );
	}

	tier = bz_special_brawler_tier( attacker );
	is_heavy = ( tier >= 2 );
	effective_zhp = zhp;
	if ( IsDefined( zombie ) && IsDefined( zombie.bz_in_post_hit_dispatch ) && zombie.bz_in_post_hit_dispatch && zhp > 0 )
	{
		effective_zhp = zhp + base_dmg;
	}
	// The club's "half the zombie's health" scales on a regular zombie for a Zombie Variant, as the swing
	// smash does: half the Pack Leader's own health (x2.5 with Brawler II) would one-shot it (ADR-0013).
	if ( IsDefined( zombie ) && IsDefined( zombie.bz_variant_id ) )
	{
		effective_zhp = bz_special_get_round_zombie_health( bz_special_get_current_round() );
	}
	target_dmg = bz_special_brawler_damage( maps\_bz_rules::bz_calc_war_club_damage( base_dmg, effective_zhp ), tier );
	bonus = target_dmg - base_dmg;
	if ( bonus > 0 )
	{
		ctx.bonus_damage = ctx.bonus_damage + bonus;
	}

	hit_origin = ctx.point;
	if ( !IsDefined( hit_origin ) && IsDefined( zombie ) && IsDefined( zombie.origin ) )
	{
		hit_origin = zombie.origin;
	}
	now_wc = GetTime();
	if ( IsDefined( attacker.bz_war_club_landing_pending ) && attacker.bz_war_club_landing_pending )
	{
		return;
	}
	if ( !IsDefined( attacker.bz_war_club_last_smash_ms ) || ( now_wc - Int( attacker.bz_war_club_last_smash_ms ) ) >= 250 )
	{
		bz_special_war_club_smash( attacker, zombie, hit_origin, is_heavy, target_dmg, false );
	}
}

bz_special_on_end_game()
{
	if ( !bz_elements_enabled() )
	{
		return;
	}
	bz_special_cleanup_all_entities();
	bz_special_destroy_all_huds();

	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		player = players[i];
		if ( IsDefined( player ) )
		{
			if ( IsDefined( player.bz_war_club_melee_suppressed ) && player.bz_war_club_melee_suppressed )
			{
				player AllowMelee( true );
				player.bz_war_club_melee_suppressed = false;
			}
			if ( ( IsDefined( player.bz_war_club_swinging ) && player.bz_war_club_swinging ) ||
				( IsDefined( player.bz_boomerang_throwing ) && player.bz_boomerang_throwing ) )
			{
				if ( bz_special_has_borrowed_weapon( player ) )
				{
					bz_special_weapon_handoff( player, player GetCurrentWeapon() );
				}
				else
				{
					player ShowViewModel();
					bz_special_end_loan( player );
				}
			}
			player.bz_war_club_landing_pending = false;
			player.bz_boomerang_in_flight = false;
			player.bz_special_watchers_started = undefined;
			player.bz_special_max_ammo_watch_started = undefined;
		}
	}
}

// ---------------------------------------------------------------------------
// Local Forwarding Helpers (Reduce WaW 1.7 Compiler Precache Entries)
// ---------------------------------------------------------------------------

bz_elements_enabled()
{
	return maps\_bz_hooks::bz_elements_enabled();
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

bz_normalize_id( raw_id )
{
	return maps\_bz_rules::bz_normalize_id( raw_id );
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

bz_recompute_zombie_move_rate( zombie )
{
	return maps\_bz_hooks::bz_recompute_zombie_move_rate( zombie );
}

bz_save_zombie_base_move_rate( zombie )
{
	return maps\_bz_hooks::bz_save_zombie_base_move_rate( zombie );
}

bz_special_is_weapon_single_pap( player, weapon_name )
{
	if ( !IsDefined( player ) )
	{
		return false;
	}
	return maps\_bz_pap::bz_pap_is_weapon_papped( player, weapon_name );
}

bz_state_get_melee_slot( player )
{
	return maps\_bz_state::bz_state_get_melee_slot( player );
}

bz_state_is_weapon_double_pap( player, weapon_name )
{
	return maps\_bz_state::bz_state_is_weapon_double_pap( player, weapon_name );
}

bz_elem_new_get_cached_fx( fx_path )
{
	return maps\_bz_elem_new::bz_elem_new_get_cached_fx( fx_path );
}

bz_elem_new_apply_status_damage_mult( zombie, dmg, mod, weapon, attacker, point )
{
	return maps\_bz_elem_new::bz_elem_new_apply_status_damage_mult( zombie, dmg, mod, weapon, attacker, point );
}

// Local function pointers used by the gated live selftests.
bz_special_weapons_get_selftest_api()
{
	api = SpawnStruct();
	api.bz_special_close_portal = ::bz_special_close_portal;
	api.bz_special_fire_blade_boomerang = ::bz_special_fire_blade_boomerang;
	api.bz_special_fire_multi_crossbow = ::bz_special_fire_multi_crossbow;
	api.bz_special_portal_tick = ::bz_special_portal_tick;
	api.bz_special_push_zombie_safely = ::bz_special_push_zombie_safely;
	api.bz_special_trigger_war_club_swing = ::bz_special_trigger_war_club_swing;
	api.bz_special_try_activate_portal = ::bz_special_try_activate_portal;
	api.bz_special_war_club_smash = ::bz_special_war_club_smash;
	return api;
}
