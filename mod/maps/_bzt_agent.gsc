// Test-profile in-engine Arrange/Probe agent (TH-T3, #140). Never ships:
// build_mod.py --profile release drops every _bzt_* file and the release test
// seam never references this module.
//
// Transport (S1, #137): the harness writes <AppData>/CoDWaW/main/bzt_next.cfg
//   set bzt_cmd "<verb> <args>"; set bzt_seq <n>; set bzt_nonce "<nonce>"
// and presses F11 (bind F11 "exec bzt_next.cfg"). This agent polls every 0.05 s
// and runs a command only when the nonce changed AND seq is above the last one
// it ran; a nonce change with a stale seq answers BZT|DUP and does nothing.
// Replies go through SetDvar( "bzt_event", ... ) because println is silent in
// retail CoDWaW.exe:
//   BZT|READY|map=...;player=...;t=...
//   BZT|PROBE|seq=<n>;kind=<kind>;...      (probe commands, before the ACK)
//   BZT|ACK|seq=<n>;cmd=<verb>;nonce=<nonce>;t=<ms>;ok=1|0[;err=...][;...]
//
// Closed Arrange vocabulary (host player): ping, teleport x y z [yaw [pitch]], invuln 0|1|2 (2: the mod's own
// post-revive shield instead of engine god mode, so damage hooks still see each hit),
// Prefix with p0 or p1 to target a specific LAN player by probe index.
// face yaw [pitch], points n, health n, invuln 0|1, give_weapon name,
// spawn_zombie_at x y z [new|chaser|walker|crawler|move_walker|move_crawler|firing_target|target0..target4] [health],
// freeze_ai 0|1, set_round n, damage_from_zombie n,
// override_hit n (n damage straight into level.overridePlayerDamage with no attacker, exactly as the
// patched Shi No Numa solo pendulum trap sends it),
// spawn_dog_at x y z [yaw [goal_x goal_y goal_z]] (TH-T6, #143: a live Hellhound that hunts the
// targeted player, or ignores everyone and runs to the goal when one is given),
// glide_dog_model x y z yaw goal_x goal_y goal_z ms (negative control: the Hellhound xmodel as a
// plain script_model, so it has no animation and slides in bind pose; ms 0 removes it),
// drop_bonus_points dist [capped|on_open] (#266: one forced Bonus Points dist units ahead through the production
// bz_drop_bonus_points(); capped fills the round's drop count, on_open waits for a Station menu),
// roll_drops n x y z (#132: n pairs of kills through the patched stock powerup_drop(), then one
// BZT|TRACE|kind=drops with the drop counts),
// zombie_health n (#115: health and maxhealth of every live zombie and Hellhound; Zombie Variants keep theirs),
// round_health n (#127: level.zombie_health, the round health the Base Zombies damage formulas read; set_round
// moves only the round number),
// dog_round n (#267: the next round is Hellhound Round n; round_number becomes n-1 and Der Riese's stock
// level.next_dog_round n), drop_powerup name x y z (#267: one stock Power-up by name through the patched
// stock powerup_drop(), as the stock last hound drops its Max Ammo),
// move_variant [id] x y z [health [yaw]] (#267: moves the live Pack Leader, optionally setting its health and
// maxhealth; #269: health 0 keeps both, and yaw turns it to face that heading for a capture; #360: a leading
// variant id such as elite_brute picks that variant when several are up, and a trailing hold keeps a pinned
// promoted Elite from stock round_spawn_failsafe(), which reads freeze_ai's pin as stuck; it also reads as
// progress to the anti-stall, so an anti-stall check moves it without hold),
// force_elite kind (#360: promotes the first fresh stock zombie up now into that Elite through the production
// promote path, outside the round's schedule; brute, charger or volatile),
// pin_elite kind|any (#362: every Elite the round's schedule promotes is that kind; any restores the random draw),
// fill_powerup_cap [n] (#269: fills the round's Power-up drop count to the stock cap, so a later drop that
// still lands is one outside the cap; #360: n sets the count instead, so a scenario can hold stock drops off
// while it knifes a round and give them back after),
// show_model name x y z yaw [pitch roll] (a mod bz_ model already precached by the map, as a plain
// script_model for art captures; show_model clear removes every one),
// face_companions yaw (turns every idle Companion to that heading, so a capture can see their backs;
// they turn again the next time they move or shoot),
// stage_companion slot x y z [fire] (holds one hired Companion in place; fire allows combat).
// show_tracers (slows and brightens engine tracers for a firing capture).
// play_sound alias (#281: one Wunderwaffe alias, tesla_* or wpn_tesla_* only, played at the player's
// position, so a solo scenario can stream the npc aliases a co-op guest's shots would).
// refill_ammo (#282: max reserve and a full clip for the held weapon, so a real held trigger can fire for a
// whole round).
// Read-only Probe vocabulary: probe hud|perks|weapons|world|players|ai|companions|class|station_motion|wall_use|powerups|variant|stock_jugg|directive|bounty|interactables.
// probe directive (#426): this Stage's Directive ids, the badge and Prep texts, the saved last roll and the
// Headhunter hit counters. The roll knob is the dvar gauntlet_test_directive <id[,id]|none> (set at boot).
// Read-only sampler (TH-T4, #141): trace weapon|origin|spine|melee|titan|vend ticks (1-80) ACKs at once,
// samples the host every 0.05 s on its own thread, then emits one
//   BZT|TRACE|seq=<n>;kind=<kind>;ticks=<n>;...
// so a scenario can drive real input while the agent records per-frame state.
//
// Arrange never calls production purchase, menu, down, or revive entry points
// (enforced offline by tests/test_bzt_agent.py); real player input (XTest) is
// what exercises those paths. Keep players alive with EnableInvulnerability();
// never zero level.zombie_total or kill every AI (S1: hangs round 2).
//
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach; Int(),
// never Float(); ASCII-only strings; zero FX).

bzt_agent_start_enabled()
{
	if ( GetDvarInt( "bzt_agent" ) != 1 )
	{
		return;
	}
	if ( IsDefined( level.bzt_agent_started ) && level.bzt_agent_started )
	{
		return;
	}
	level.bzt_agent_started = true;
	// A ChangeLevel keeps the last command's dvars: never replay it on the new map.
	level.bzt_last_nonce = GetDvar( "bzt_nonce" );
	level.bzt_last_seq = GetDvarInt( "bzt_seq" );
	level.bzt_ai_frozen = false;
	level thread bzt_agent_poll_loop();
	level thread bzt_agent_hud_census_loop();
	level thread bzt_agent_report_end_scores();
}

// Read-only (#385): every player's points once the game ends. The command loop ends on "end_game",
// so the score after a stock down that ends a solo game can be read only here.
bzt_agent_report_end_scores()
{
	level waittill( "end_game" );
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		bzt_agent_emit( "END_SCORE", "index=" + i + ";player=" + bzt_agent_label( players[i] ) + ";score=" + players[i].score + ";t=" + GetTime() );
	}
}

bzt_agent_poll_loop()
{
	level endon( "end_game" );

	ready = false;
	for ( ;; )
	{
		if ( !ready )
		{
			ready = bzt_agent_emit_ready();
		}
		else
		{
			bzt_agent_poll_once();
		}
		if ( level.bzt_ai_frozen )
		{
			bzt_agent_apply_freeze();
		}
		wait( 0.05 );
	}
}

bzt_agent_emit_ready()
{
	p = bzt_agent_host();
	if ( !IsDefined( p ) || !IsAlive( p ) )
	{
		return false;
	}
	bzt_agent_emit( "READY", "map=" + bzt_agent_map_name() + ";player=" + bzt_agent_label( p ) + ";seq=" + level.bzt_last_seq + ";t=" + GetTime() );
	return true;
}

// One poll: returns true when a command ran.
bzt_agent_poll_once()
{
	nonce = GetDvar( "bzt_nonce" );
	if ( nonce == "" || nonce == level.bzt_last_nonce )
	{
		return false;
	}
	seq = GetDvarInt( "bzt_seq" );
	cmd = GetDvar( "bzt_cmd" );
	level.bzt_last_nonce = nonce;
	if ( seq <= level.bzt_last_seq )
	{
		bzt_agent_emit( "DUP", "seq=" + seq + ";last=" + level.bzt_last_seq + ";nonce=" + nonce );
		return false;
	}
	level.bzt_last_seq = seq;

	toks = StrTok( cmd, " " );
	verb = "";
	if ( toks.size > 0 )
	{
		verb = ToLower( toks[0] );
	}
	r = bzt_agent_dispatch( seq, verb, toks );

	line = "seq=" + seq + ";cmd=" + verb + ";nonce=" + nonce + ";t=" + GetTime() + ";ok=" + bzt_agent_bool( r.ok );
	if ( r.err != "" )
	{
		line = line + ";err=" + r.err;
	}
	if ( r.detail != "" )
	{
		line = line + ";" + r.detail;
	}
	bzt_agent_emit( "ACK", line );
	return true;
}

bzt_agent_result( ok, err, detail )
{
	r = SpawnStruct();
	r.ok = ok;
	r.err = err;
	r.detail = detail;
	return r;
}

bzt_agent_dispatch( seq, verb, toks )
{
	players = GetPlayers();
	index = 0;
	if ( verb == "p0" || verb == "p1" )
	{
		if ( verb == "p1" )
		{
			index = 1;
		}
		args = [];
		for ( i = 1; i < toks.size; i++ )
		{
			args[args.size] = toks[i];
		}
		if ( args.size == 0 )
		{
			return bzt_agent_result( false, "no_player_command", "" );
		}
		toks = args;
		verb = ToLower( toks[0] );
	}
	p = undefined;
	if ( index < players.size )
	{
		p = players[index];
	}
	if ( verb == "hud_peak_reset" )
	{
		level.bzt_hud_peak = [];
		level.bzt_hud_peak_mix = [];
		level.bzt_hud_peak_ms = [];
		return bzt_agent_result( true, "", "" );
	}
	if ( verb == "hud_fill" )
	{
		return bzt_agent_hud_fill( toks );
	}
	if ( verb == "ping" )
	{
		return bzt_agent_result( true, "", "pong=1" );
	}
	if ( verb == "probe" )
	{
		return bzt_agent_probe( seq, toks, p );
	}
	if ( verb == "trace" )
	{
		return bzt_agent_trace( seq, toks, p );
	}
	if ( verb == "wallscan" )
	{
		return bzt_agent_wallscan( seq, toks, p );
	}

	if ( !IsDefined( p ) )
	{
		return bzt_agent_result( false, "no_player", "" );
	}

	if ( verb == "teleport" )
	{
		return bzt_agent_teleport( p, toks );
	}
	if ( verb == "face" )
	{
		return bzt_agent_face( p, toks );
	}
	if ( verb == "points" )
	{
		return bzt_agent_points( p, toks );
	}
	if ( verb == "health" )
	{
		return bzt_agent_health( p, toks );
	}
	if ( verb == "invuln" )
	{
		return bzt_agent_invuln( p, toks );
	}
	if ( verb == "give_weapon" )
	{
		return bzt_agent_give_weapon( p, toks );
	}
	if ( verb == "refill_ammo" )
	{
		return bzt_agent_refill_ammo( p );
	}
	if ( verb == "drain_reserve" )
	{
		return bzt_agent_drain_reserve( p );
	}
	if ( verb == "set_class" )
	{
		return bzt_agent_set_class( p, toks );
	}
	if ( verb == "spawn_zombie_at" )
	{
		return bzt_agent_spawn_zombie_at( toks );
	}
	if ( verb == "spawn_dog_at" )
	{
		return bzt_agent_spawn_dog_at( p, toks );
	}
	if ( verb == "glide_dog_model" )
	{
		return bzt_agent_glide_dog_model( toks );
	}
	if ( verb == "freeze_ai" )
	{
		return bzt_agent_freeze_ai( toks );
	}
	if ( verb == "set_round" )
	{
		return bzt_agent_set_round( toks );
	}
	if ( verb == "damage_from_zombie" )
	{
		return bzt_agent_damage_from_zombie( p, toks );
	}
	if ( verb == "override_hit" )
	{
		return bzt_agent_override_hit( p, toks );
	}
	if ( verb == "roll_drops" )
	{
		return bzt_agent_roll_drops( p, seq, toks );
	}
	if ( verb == "drop_bonus_points" )
	{
		return bzt_agent_drop_bonus_points( p, toks );
	}
	if ( verb == "zombie_health" )
	{
		return bzt_agent_zombie_health( toks );
	}
	if ( verb == "round_health" )
	{
		return bzt_agent_round_health( toks );
	}
	if ( verb == "dog_round" )
	{
		return bzt_agent_dog_round( toks );
	}
	if ( verb == "drop_powerup" )
	{
		return bzt_agent_drop_powerup( p, toks );
	}
	if ( verb == "move_variant" )
	{
		return bzt_agent_move_variant( toks );
	}
	if ( verb == "fill_powerup_cap" )
	{
		return bzt_agent_fill_powerup_cap( toks );
	}
	if ( verb == "force_elite" )
	{
		return bzt_agent_force_elite( toks );
	}
	if ( verb == "pin_elite" )
	{
		return bzt_agent_pin_elite( toks );
	}
	if ( verb == "show_model" )
	{
		return bzt_agent_show_model( toks );
	}
	if ( verb == "face_companions" )
	{
		return bzt_agent_face_companions( toks );
	}
	if ( verb == "stage_companion" )
	{
		return bzt_agent_stage_companion( toks );
	}
	if ( verb == "menu_lab" )
	{
		if ( toks.size != 2 )
		{
			return bzt_agent_result( false, "usage_menu_lab_preset", "" );
		}
		err = maps\_bzt_menu_lab::bzt_menu_lab_open( p, toks[1] );
		if ( err != "" )
		{
			return bzt_agent_result( false, err, "preset=" + toks[1] );
		}
		return bzt_agent_result( true, "", maps\_bzt_menu_lab::bzt_menu_lab_dvars( p ) );
	}
	if ( verb == "play_sound" )
	{
		return bzt_agent_play_sound( p, toks );
	}
	if ( verb == "show_tracers" )
	{
		p SetClientDvar( "cg_tracerchance", "1" );
		p SetClientDvar( "cg_tracerSpeed", "350" );
		p SetClientDvar( "cg_tracerlength", "70" );
		p SetClientDvar( "cg_tracerwidth", "2" );
		return bzt_agent_result( true, "", "" );
	}
	return bzt_agent_result( false, "unknown_verb", "" );
}

// #281: plays one Wunderwaffe sound alias at the player (the npc fire aliases only play for another
// player's shots). Closed to the Wunderwaffe's aliases; any engine sound error shows in the console.
bzt_agent_play_sound( p, toks )
{
	if ( toks.size != 2 )
	{
		return bzt_agent_result( false, "usage_play_sound_alias", "" );
	}
	alias = toks[1];
	if ( GetSubStr( alias, 0, 6 ) != "tesla_" && GetSubStr( alias, 0, 10 ) != "wpn_tesla_" )
	{
		return bzt_agent_result( false, "sound_not_wunderwaffe", "alias=" + alias );
	}
	PlaySoundAtPosition( alias, p.origin );
	return bzt_agent_result( true, "", "alias=" + alias );
}

// ---------------------------------------------------------------------------
// Arrange
// ---------------------------------------------------------------------------

bzt_agent_teleport( p, toks )
{
	if ( toks.size < 4 )
	{
		return bzt_agent_result( false, "usage_teleport_x_y_z_yaw_pitch", "" );
	}
	x = Int( toks[1] );
	y = Int( toks[2] );
	z = Int( toks[3] );
	p SetOrigin( ( x, y, z ) );
	detail = "origin=" + x + "," + y + "," + z;
	if ( toks.size >= 5 )
	{
		yaw = Int( toks[4] );
		pitch = 0;
		if ( toks.size >= 6 )
		{
			pitch = Int( toks[5] );
		}
		p SetPlayerAngles( ( pitch, yaw, 0 ) );
		detail = detail + ";yaw=" + yaw + ";pitch=" + pitch;
	}
	return bzt_agent_result( true, "", detail );
}

bzt_agent_face( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_face_yaw_pitch", "" );
	}
	yaw = Int( toks[1] );
	pitch = 0;
	if ( toks.size >= 3 )
	{
		pitch = Int( toks[2] );
	}
	p SetPlayerAngles( ( pitch, yaw, 0 ) );
	return bzt_agent_result( true, "", "yaw=" + yaw + ";pitch=" + pitch );
}

bzt_agent_points( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_points_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 0 )
	{
		return bzt_agent_result( false, "negative_points", "" );
	}
	p.score = n;
	p maps\_zombiemode_score::set_player_score_hud();
	return bzt_agent_result( true, "", "score=" + p.score );
}

bzt_agent_health( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_health_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 1 )
	{
		return bzt_agent_result( false, "health_below_1", "" );
	}
	p.maxhealth = n;
	p.health = n;
	p.maxhealth = n;
	// The max-health watchdog (_bz_hooks) skips a player whose maxhealth still equals this pin.
	p.bzt_health_pinned = n;
	return bzt_agent_result( true, "", "health=" + p.health + ";maxhealth=" + p.maxhealth );
}

bzt_agent_invuln( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_invuln_0_1", "" );
	}
	mode = Int( toks[1] );
	on = mode == 1;
	if ( on )
	{
		p EnableInvulnerability();
	}
	else
	{
		p DisableInvulnerability();
	}
	// 2: hits still reach the damage callbacks (logged by their hooks), then the Perks hook cancels
	// them through the same post-revive shield Second Chance grants (bz_invuln_until, 10 minutes).
	p.bz_invuln_until = 0;
	if ( mode == 2 )
	{
		p.bz_invuln_until = GetTime() + 600000;
	}
	level.bzt_invuln = on;
	return bzt_agent_result( true, "", "invuln=" + mode );
}

bzt_agent_give_weapon( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_give_weapon_name", "" );
	}
	name = ToLower( toks[1] );
	// Only weapons the map already precached: stock zombie weapons, the mod's bz_* clones, or the
	// starting pistol (every map gives zombie_colt, but Nacht does not list it in zombie_weapons).
	known = name == "zombie_colt" || ( IsDefined( level.zombie_weapons ) && IsDefined( level.zombie_weapons[name] ) );
	if ( !known && GetSubStr( name, 0, 3 ) != "bz_" )
	{
		return bzt_agent_result( false, "weapon_not_precached", "weapon=" + name );
	}
	p GiveWeapon( name );
	p SwitchToWeapon( name );
	return bzt_agent_result( true, "", "weapon=" + name );
}

// Test-only (this file never ships in the release build): empty the held gun's reserve, and any overflow
// the Medic regen parked for it, so the next regen tick has room to add a magazine.
bzt_agent_drain_reserve( p )
{
	if ( !IsDefined( p ) )
	{
		return bzt_agent_result( false, "no_player", "" );
	}
	weapon = p GetCurrentWeapon();
	if ( !IsDefined( weapon ) || weapon == "none" || weapon == "" )
	{
		return bzt_agent_result( false, "no_weapon", "" );
	}
	p SetWeaponAmmoStock( weapon, 0 );
	if ( IsDefined( p.bz_overflow_reserve ) )
	{
		norm_w = maps\_bz_rules::bz_normalize_id( weapon );
		p.bz_overflow_reserve[norm_w] = 0;
	}
	return bzt_agent_result( true, "", "weapon=" + weapon + ";stock=" + Int( p GetWeaponAmmoStock( weapon ) ) );
}

// Test-only Class grant with no Station and no points. It sets the Class and applies its loops, as a
// purchase does, but skips the purchase hook (no teardown, ledger or CLASS_EQUIPPED). Only a player
// with no Class yet can be granted one, so no swap path is bypassed.
bzt_agent_set_class( p, toks )
{
	if ( !IsDefined( p ) )
	{
		return bzt_agent_result( false, "no_player", "" );
	}
	if ( toks.size != 2 )
	{
		return bzt_agent_result( false, "usage_set_class_id", "" );
	}
	id = maps\_bz_rules::bz_normalize_id( ToLower( toks[1] ) );
	if ( !maps\_bz_rules::bz_is_valid_class( id ) )
	{
		return bzt_agent_result( false, "invalid_class", "class=" + toks[1] );
	}
	if ( IsDefined( p.bz_class ) && p.bz_class != "" )
	{
		return bzt_agent_result( false, "class_already_set", "class=" + p.bz_class );
	}
	p.bz_class = id;
	if ( !maps\_bz_classes::bz_class_apply( p, id ) )
	{
		p.bz_class = "";
		return bzt_agent_result( false, "class_apply_refused", "class=" + id );
	}
	return bzt_agent_result( true, "", "class=" + id + ";applied=" + id );
}

bzt_agent_refill_ammo( p )
{
	weapon = p GetCurrentWeapon();
	if ( !IsDefined( weapon ) || weapon == "none" || weapon == "" )
	{
		return bzt_agent_result( false, "no_weapon", "" );
	}
	p GiveMaxAmmo( weapon );
	p SetWeaponAmmoClip( weapon, WeaponClipSize( weapon ) );
	return bzt_agent_result( true, "", "weapon=" + weapon + ";clip=" + p GetWeaponAmmoClip( weapon ) );
}

// Moves a live zombie to the spot (spawning one from a stock spawner when none is up).
bzt_agent_spawn_zombie_at( toks )
{
	if ( toks.size < 4 )
	{
		return bzt_agent_result( false, "usage_spawn_zombie_at_x_y_z", "" );
	}
	pos = ( Int( toks[1] ), Int( toks[2] ), Int( toks[3] ) );
	mode = "";
	if ( toks.size >= 5 )
	{
		mode = toks[4];
	}
	health = 0;
	if ( toks.size >= 6 )
	{
		health = Int( toks[5] );
		if ( health < 1 )
		{
			return bzt_agent_result( false, "health_below_1", "" );
		}
	}

	// Named targets leave an identifiable actor for the probe and can be moved later.
	z = undefined;
	if ( mode == "move_walker" || mode == "move_crawler" )
	{
		mode = GetSubStr( mode, 5 );
		if ( !IsDefined( level.bzt_arranged_zombies ) || !IsDefined( level.bzt_arranged_zombies[mode] ) ||
			!IsAlive( level.bzt_arranged_zombies[mode] ) )
		{
			return bzt_agent_result( false, "no_arranged_zombie", "" );
		}
		z = level.bzt_arranged_zombies[mode];
	}
	named_target = mode == "target0" || mode == "target1" || mode == "target2" || mode == "target3" || mode == "target4";
	if ( mode == "walker" || mode == "crawler" || named_target )
	{
		if ( !IsDefined( level.bzt_arranged_zombies ) )
		{
			level.bzt_arranged_zombies = [];
		}
		if ( named_target && IsDefined( level.bzt_arranged_zombies[mode] ) && IsAlive( level.bzt_arranged_zombies[mode] ) )
		{
			z = level.bzt_arranged_zombies[mode];
		}
	}
	else if ( mode == "chaser" )
	{
		if ( bzt_agent_map_name() != "nazi_zombie_factory" )
		{
			return bzt_agent_result( false, "chaser_requires_factory", "" );
		}
	}
	else if ( mode != "new" )
	{
		z = bzt_agent_first_live_zombie();
	}
	src = "existing";
	if ( !IsDefined( z ) && IsDefined( level.enemy_spawns ) && level.enemy_spawns.size > 0 )
	{
		spawner = level.enemy_spawns[RandomInt( level.enemy_spawns.size )];
		if ( IsDefined( spawner ) )
		{
			if ( mode == "chaser" )
			{
				level.bzt_combat_spawning = true;
			}
			z = spawner StalingradSpawn();
			if ( mode == "chaser" )
			{
				level.bzt_combat_spawning = undefined;
				if ( IsDefined( z ) )
				{
					z.bzt_combat_chaser = "spawned";
				}
			}
			src = "spawned";
			wait( 0.5 );
		}
	}
	if ( !IsDefined( z ) || !IsAlive( z ) )
	{
		return bzt_agent_result( false, "no_zombie", "" );
	}
	if ( mode == "crawler" )
	{
		// Same stance and locomotion fields used by the stock spawner after leg loss.
		z.has_legs = false;
		z AllowedStances( "crouch" );
		if ( IsDefined( z.animname ) && IsDefined( level.scr_anim[z.animname]["crawl1"] ) )
		{
			crawl = level.scr_anim[z.animname]["crawl1"];
			z.run_combatanim = crawl;
			z.crouchRunAnim = crawl;
			z.crouchrun_combatanim = crawl;
		}
	}
	if ( mode == "walker" || mode == "crawler" || named_target )
	{
		level.bzt_arranged_zombies[mode] = z;
	}
	if ( health > 0 )
	{
		z.health = health;
		if ( named_target )
		{
			z.maxhealth = health;
		}
	}
	z ForceTeleport( pos, ( 0, 0, 0 ) );
	if ( IsDefined( z.bzt_frozen_origin ) )
	{
		z.bzt_frozen_origin = pos;
	}
	if ( mode == "chaser" )
	{
		if ( !IsDefined( z.bzt_combat_chaser ) || z.bzt_combat_chaser != "ready" )
		{
			return bzt_agent_result( false, "chaser_not_ready", "" );
		}
		z.bzt_combat_chaser = "placed";
	}
	if ( mode == "firing_target" || mode == "walker" || named_target )
	{
		// Named walkers must survive the full Hold Fire sample even on Nacht.
		z.bzt_firing_target = true;
		z.ignoreall = true;
		z ClearEnemy();
		z.goalradius = 32;
		z SetGoalPos( pos );
	}
	return bzt_agent_result( true, "", "src=" + src + ";origin=" + bzt_agent_vec( z.origin ) );
}

// Moves a live Hellhound to the spot, spawning one from the stock dog spawner when none is up
// (maps without Hellhounds answer no_dog_spawner). It hunts p and keeps its spawn-time magic
// bullet shield, so nothing kills it mid-capture. freeze_ai pins it like any other AI.
bzt_agent_spawn_dog_at( p, toks )
{
	if ( toks.size < 4 )
	{
		return bzt_agent_result( false, "usage_spawn_dog_at_x_y_z_yaw", "" );
	}
	pos = ( Int( toks[1] ), Int( toks[2] ), Int( toks[3] ) );
	yaw = 0;
	if ( toks.size >= 5 )
	{
		yaw = Int( toks[4] );
	}
	dog = bzt_agent_first_live_dog();
	src = "existing";
	if ( !IsDefined( dog ) )
	{
		if ( !IsDefined( level.enemy_dog_spawns ) || level.enemy_dog_spawns.size < 1 )
		{
			return bzt_agent_result( false, "no_dog_spawner", "" );
		}
		spawner = level.enemy_dog_spawns[0];
		spawner.script_moveoverride = true;
		// Stock dog_init() picks a fire or an ash trail at random; the fire's flame and light swamp a
		// silhouette, so arranged dogs always take the ash trail.
		fire_percent = level.zombie_vars["dog_fire_trail_percent"];
		level.zombie_vars["dog_fire_trail_percent"] = -1;
		dog = spawner StalingradSpawn();
		spawner.count = 666;
		src = "spawned";
		wait( 0.5 );
		level.zombie_vars["dog_fire_trail_percent"] = fire_percent;
	}
	if ( !IsDefined( dog ) || !IsAlive( dog ) )
	{
		return bzt_agent_result( false, "no_dog", "" );
	}
	dog ForceTeleport( pos, ( 0, yaw, 0 ) );
	if ( toks.size >= 8 )
	{
		dog.ignoreall = true;
		dog ClearEnemy();
		dog.goalradius = 32;
		dog SetGoalPos( ( Int( toks[5] ), Int( toks[6] ), Int( toks[7] ) ) );
	}
	else
	{
		dog.ignoreall = false;
		dog.favoriteenemy = p;
	}
	if ( src == "spawned" )
	{
		dog.pathEnemyFightDist = 64;
		dog.meleeAttackDist = 64;
		dog.disableArrivals = true;
		dog.disableExits = true;
		dog.bz_spawning_dog = false;
		dog Show();
	}
	if ( IsDefined( dog.bzt_frozen_origin ) )
	{
		dog.bzt_frozen_origin = pos;
	}
	return bzt_agent_result( true, "", "src=" + src + ";origin=" + bzt_agent_vec( dog.origin ) );
}

// The #123 failure on purpose: the live dog's own xmodel with no xanim, sliding to the goal.
bzt_agent_glide_dog_model( toks )
{
	if ( toks.size < 9 )
	{
		return bzt_agent_result( false, "usage_glide_dog_model_x_y_z_yaw_goal_ms", "" );
	}
	if ( IsDefined( level.bzt_dog_model ) )
	{
		level.bzt_dog_model Delete();
		level.bzt_dog_model = undefined;
	}
	ms = Int( toks[8] );
	if ( ms <= 0 )
	{
		return bzt_agent_result( true, "", "removed=1" );
	}
	dog = bzt_agent_first_live_dog();
	if ( !IsDefined( dog ) )
	{
		return bzt_agent_result( false, "no_dog", "" );
	}
	m = Spawn( "script_model", ( Int( toks[1] ), Int( toks[2] ), Int( toks[3] ) ) );
	m.angles = ( 0, Int( toks[4] ), 0 );
	m SetModel( dog.model );
	m MoveTo( ( Int( toks[5] ), Int( toks[6] ), Int( toks[7] ) ), ms * 0.001 );
	level.bzt_dog_model = m;
	return bzt_agent_result( true, "", "model=" + dog.model + ";ms=" + ms );
}

// Places one already-precached mod model in the world for an art capture (world models, the companion pack).
bzt_agent_show_model( toks )
{
	if ( !IsDefined( level.bzt_shown_models ) )
	{
		level.bzt_shown_models = [];
	}
	if ( toks.size == 2 && toks[1] == "clear" )
	{
		removed = level.bzt_shown_models.size;
		for ( i = 0; i < level.bzt_shown_models.size; i++ )
		{
			if ( IsDefined( level.bzt_shown_models[i] ) )
			{
				level.bzt_shown_models[i] Delete();
			}
		}
		level.bzt_shown_models = [];
		return bzt_agent_result( true, "", "removed=" + removed );
	}
	if ( toks.size < 6 )
	{
		return bzt_agent_result( false, "usage_show_model_name_x_y_z_yaw", "" );
	}
	name = ToLower( toks[1] );
	if ( GetSubStr( name, 0, 3 ) != "bz_" && GetSubStr( name, 0, 9 ) != "world_bz_" )
	{
		return bzt_agent_result( false, "model_not_mod", "model=" + name );
	}
	pitch = 0;
	roll = 0;
	if ( toks.size >= 8 )
	{
		pitch = Int( toks[6] );
		roll = Int( toks[7] );
	}
	m = Spawn( "script_model", ( Int( toks[2] ), Int( toks[3] ), Int( toks[4] ) ) );
	m.angles = ( pitch, Int( toks[5] ), roll );
	m SetModel( name );
	level.bzt_shown_models[level.bzt_shown_models.size] = m;
	// Fit the same moving parts as a live cabinet for art captures.
	if ( IsDefined( level.bz_station_list ) )
	{
		for ( i = 0; i < level.bz_station_list.size; i++ )
		{
			if ( level.bz_station_list[i].model_name != name )
			{
				continue;
			}
			copy = SpawnStruct();
			copy.id = level.bz_station_list[i].id;
			copy.origin = m.origin;
			copy.angles = m.angles;
			maps\_bz_stations::bz_stations_fit_parts( copy );
			for ( j = 0; j < copy.parts.size; j++ )
			{
				level.bzt_shown_models[level.bzt_shown_models.size] = copy.parts[j];
			}
			break;
		}
	}
	return bzt_agent_result( true, "", "model=" + name + ";count=" + level.bzt_shown_models.size );
}

bzt_agent_face_companions( toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_face_companions_yaw", "" );
	}
	yaw = Int( toks[1] );
	count = 0;
	if ( IsDefined( level.bz_companions ) )
	{
		for ( i = 0; i < level.bz_companions.size; i++ )
		{
			c = level.bz_companions[i];
			if ( IsDefined( c ) )
			{
				c.angles = ( 0, yaw, 0 );
				count++;
			}
		}
	}
	return bzt_agent_result( true, "", "yaw=" + yaw + ";companions=" + count );
}

bzt_agent_stage_companion( toks )
{
	if ( toks.size != 5 && ( toks.size != 6 || toks[5] != "fire" ) )
	{
		return bzt_agent_result( false, "usage_stage_companion_slot_x_y_z_optional_fire", "" );
	}
	slot = Int( toks[1] );
	if ( !IsDefined( level.bz_companions ) || slot < 0 || slot >= level.bz_companions.size )
	{
		return bzt_agent_result( false, "no_companion", "" );
	}
	comp = level.bz_companions[slot];
	if ( !IsDefined( comp ) || comp.bz_down )
	{
		return bzt_agent_result( false, "no_standing_companion", "" );
	}
	comp.bzt_staged = true;
	comp.bzt_fire_in_place = toks.size == 6;
	comp.origin = ( Int( toks[2] ), Int( toks[3] ), Int( toks[4] ) );
	return bzt_agent_result( true, "", "id=" + comp.bz_companion_id + ";origin=" + bzt_agent_vec( comp.origin ) );
}

bzt_agent_freeze_ai( toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_freeze_ai_0_1", "" );
	}
	on = Int( toks[1] ) == 1;
	level.bzt_ai_frozen = on;
	count = 0;
	ai = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; i < ai.size; i++ )
	{
		z = ai[i];
		if ( !IsDefined( z ) || !IsAlive( z ) )
		{
			continue;
		}
		if ( on )
		{
			bzt_agent_freeze_one( z );
		}
		else if ( IsDefined( z.bzt_saved_rate ) )
		{
			z.moveplaybackrate = z.bzt_saved_rate;
			// #362: a variant promoted while pinned (the Charger's 1.25) moves at its own base rate.
			if ( IsDefined( z.bz_variant_id ) && IsDefined( z.bz_base_moveplaybackrate ) )
			{
				z.moveplaybackrate = z.bz_base_moveplaybackrate;
			}
			z.bzt_saved_rate = undefined;
			z.bzt_frozen_origin = undefined;
		}
		count++;
	}
	return bzt_agent_result( true, "", "frozen=" + bzt_agent_bool( on ) + ";ai=" + count );
}

bzt_agent_freeze_one( z )
{
	if ( !IsDefined( z.bzt_saved_rate ) )
	{
		rate = 1;
		if ( IsDefined( z.moveplaybackrate ) )
		{
			rate = z.moveplaybackrate;
		}
		z.bzt_saved_rate = rate;
		z.bzt_frozen_origin = z.origin;
	}
	// Same mechanism as the Cryo Cannon freeze (moveplaybackrate 0.01).
	z.moveplaybackrate = 0.01;
}

// Re-pins frozen zombies (and freezes newly spawned ones) every poll tick.
bzt_agent_apply_freeze()
{
	ai = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; i < ai.size; i++ )
	{
		z = ai[i];
		if ( !IsDefined( z ) || !IsAlive( z ) )
		{
			continue;
		}
		bzt_agent_freeze_one( z );
		if ( ( IsDefined( z.bzt_firing_target ) && z.bzt_firing_target ) || ( IsDefined( z.bzt_hold ) && z.bzt_hold ) )
		{
			// Keep the round spawner's stuck-zombie timer from despawning the stationary target.
			z.lastchunk_destroy_time = GetTime();
		}
		if ( IsDefined( z.bzt_frozen_origin ) && Distance( z.origin, z.bzt_frozen_origin ) > 4 )
		{
			z ForceTeleport( z.bzt_frozen_origin, z.angles );
		}
	}
}

// Every live zombie and Hellhound, so a health drop measures damage without killing the target.
bzt_agent_zombie_health( toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_zombie_health_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 1 )
	{
		return bzt_agent_result( false, "health_below_1", "" );
	}
	ai = GetAiSpeciesArray( "axis", "all" );
	count = 0;
	for ( i = 0; i < ai.size; i++ )
	{
		if ( IsDefined( ai[i] ) && IsAlive( ai[i] ) && !IsDefined( ai[i].bz_variant_id ) )
		{
			ai[i].maxhealth = n;
			ai[i].health = n;
			count++;
		}
	}
	return bzt_agent_result( true, "", "zombies=" + count );
}

// The round's zombie health: level.zombie_health, which the Base Zombies damage formulas read first (#127).
// set_round moves only round_number, and the stock round_think resets this when a round begins, so a
// fixed-round damage check sets both after the first round has started.
bzt_agent_round_health( toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_round_health_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 1 )
	{
		return bzt_agent_result( false, "health_below_1", "" );
	}
	level.zombie_health = n;
	return bzt_agent_result( true, "", "zombie_health=" + level.zombie_health );
}

// Applies from the next round start (stock reads round_number when a round begins).
bzt_agent_set_round( toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_set_round_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 1 )
	{
		return bzt_agent_result( false, "round_below_1", "" );
	}
	level.round_number = n;
	return bzt_agent_result( true, "", "round=" + level.round_number );
}

// The round after this one is Hellhound Round n (the stock dog_round_tracker reads level.next_dog_round
// at "between_round_over", after round_think() raises round_number; Shi No Numa's staged copy too, #268).
bzt_agent_dog_round( toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_dog_round_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 2 )
	{
		return bzt_agent_result( false, "round_below_2", "" );
	}
	if ( !IsDefined( level.next_dog_round ) )
	{
		return bzt_agent_result( false, "no_dog_round_tracker", "" );
	}
	level.round_number = n - 1;
	level.next_dog_round = n;
	// Ash-trail hounds only, as spawn_dog_at arranges its own: a fire-trail hound's stock dog_death()
	// deletes it while stock stop_dog_sound_on_death() still wakes on the same "death" (a stock script
	// runtime error on knifed fire hounds).
	if ( IsDefined( level.zombie_vars ) )
	{
		level.zombie_vars["dog_fire_trail_percent"] = -1;
	}
	return bzt_agent_result( true, "", "round=" + level.round_number + ";next_dog_round=" + level.next_dog_round );
}

// One stock Power-up by name, dropped the way stock dog_round_aftermath() drops its Max Ammo: the drop
// index set to that Power-up, the drop flag set, the per-round count cleared. The player grabs it by
// walking into it.
bzt_agent_drop_powerup( p, toks )
{
	if ( toks.size < 5 )
	{
		return bzt_agent_result( false, "usage_drop_powerup_name_x_y_z", "" );
	}
	if ( !IsDefined( level.bz_powerup_drop_fn ) || !IsDefined( level.zombie_powerup_array ) )
	{
		return bzt_agent_result( false, "no_drop_fn", "" );
	}
	name = ToLower( toks[1] );
	index = -1;
	for ( i = 0; i < level.zombie_powerup_array.size; i++ )
	{
		if ( level.zombie_powerup_array[i] == name )
		{
			index = i;
		}
	}
	if ( index < 0 )
	{
		return bzt_agent_result( false, "unknown_powerup", "name=" + name );
	}
	spot = ( Int( toks[2] ), Int( toks[3] ), Int( toks[4] ) );
	level.zombie_powerup_index = index;
	level.zombie_vars["zombie_drop_item"] = 1;
	level.powerup_drop_count = 0;
	level thread [[ level.bz_powerup_drop_fn ]]( spot, p );
	return bzt_agent_result( true, "", "name=" + name + ";origin=" + bzt_agent_vec( spot ) );
}

// The first live Zombie Variant, or the first with that variant id when one is given.
bzt_agent_live_variant( id )
{
	ai = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; i < ai.size; i++ )
	{
		if ( IsDefined( ai[i] ) && IsAlive( ai[i] ) && IsDefined( ai[i].bz_variant_id ) && ( !IsDefined( id ) || ai[i].bz_variant_id == id ) )
		{
			return ai[i];
		}
	}
	return undefined;
}

// Moves the live Pack Leader (freeze_ai pins it there like any AI); a health also sets maxhealth. A leading
// variant id (#360) picks that variant.
bzt_agent_move_variant( toks )
{
	hold = false;
	if ( toks.size >= 2 && toks[toks.size - 1] == "hold" )
	{
		hold = true;
		kept = [];
		for ( i = 0; i < toks.size - 1; i++ )
		{
			kept[kept.size] = toks[i];
		}
		toks = kept;
	}
	id = undefined;
	if ( toks.size >= 2 && bzt_agent_is_variant_id( toks[1] ) )
	{
		id = toks[1];
		rest = [];
		rest[0] = toks[0];
		for ( i = 2; i < toks.size; i++ )
		{
			rest[rest.size] = toks[i];
		}
		toks = rest;
	}
	if ( toks.size < 4 )
	{
		return bzt_agent_result( false, "usage_move_variant_x_y_z_health", "" );
	}
	z = bzt_agent_live_variant( id );
	if ( !IsDefined( z ) )
	{
		return bzt_agent_result( false, "no_variant", "" );
	}
	if ( toks.size >= 5 && Int( toks[4] ) != 0 )
	{
		health = Int( toks[4] );
		if ( health < 1 )
		{
			return bzt_agent_result( false, "health_below_1", "" );
		}
		z.maxhealth = health;
		z.health = health;
	}
	angles = z.angles;
	if ( toks.size >= 6 )
	{
		angles = ( 0, Int( toks[5] ), 0 );
	}
	pos = ( Int( toks[1] ), Int( toks[2] ), Int( toks[3] ) );
	z ForceTeleport( pos, angles );
	if ( IsDefined( z.bzt_frozen_origin ) )
	{
		z.bzt_frozen_origin = pos;
	}
	z.bzt_hold = hold;
	if ( hold )
	{
		z.lastchunk_destroy_time = GetTime();
	}
	return bzt_agent_result( true, "", "origin=" + bzt_agent_vec( z.origin ) + ";health=" + z.health );
}

bzt_agent_is_variant_id( tok )
{
	return tok == "pack_leader" || GetSubStr( tok, 0, 6 ) == "elite_";
}

// #360: one Elite promoted now through the production path (level.bz_variants_force_elite_fn).
bzt_agent_force_elite( toks )
{
	if ( toks.size != 2 )
	{
		return bzt_agent_result( false, "usage_force_elite_kind", "" );
	}
	if ( !IsDefined( level.bz_variants_force_elite_fn ) )
	{
		return bzt_agent_result( false, "no_elites", "" );
	}
	z = [[ level.bz_variants_force_elite_fn ]]( ToLower( toks[1] ) );
	if ( !IsDefined( z ) )
	{
		return bzt_agent_result( false, "no_fresh_zombie", "kind=" + toks[1] );
	}
	return bzt_agent_result( true, "", "id=" + z.bz_variant_id + ";health=" + z.health + ";origin=" + bzt_agent_vec( z.origin ) );
}

// #362: the round's scheduled Elites are all elite_<kind> (level.bz_variants_elite_pin, read by the director);
// "any" clears the pin.
bzt_agent_pin_elite( toks )
{
	if ( toks.size != 2 )
	{
		return bzt_agent_result( false, "usage_pin_elite_kind", "" );
	}
	pin = ToLower( toks[1] );
	if ( pin == "any" )
	{
		level.bz_variants_elite_pin = undefined;
		return bzt_agent_result( true, "", "pin=any" );
	}
	level.bz_variants_elite_pin = "elite_" + pin;
	return bzt_agent_result( true, "", "pin=" + level.bz_variants_elite_pin );
}

// The round's Power-up drop count at the stock per-round cap: stock powerup_drop() drops nothing more.
bzt_agent_fill_powerup_cap( toks )
{
	if ( !IsDefined( level.zombie_vars ) || !IsDefined( level.zombie_vars["zombie_powerup_drop_max_per_round"] ) )
	{
		return bzt_agent_result( false, "no_cap", "" );
	}
	level.powerup_drop_count = level.zombie_vars["zombie_powerup_drop_max_per_round"];
	if ( toks.size >= 2 )
	{
		level.powerup_drop_count = Int( toks[1] );
	}
	return bzt_agent_result( true, "", "round_drops=" + level.powerup_drop_count );
}

// Real engine damage with a live zombie as the attacker (exercises damage callbacks).
bzt_agent_damage_from_zombie( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_damage_from_zombie_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 1 )
	{
		return bzt_agent_result( false, "damage_below_1", "" );
	}
	z = bzt_agent_nearest_live_zombie( p.origin );
	if ( !IsDefined( z ) )
	{
		return bzt_agent_result( false, "no_zombie", "" );
	}
	before = p.health;
	p DoDamage( n, z.origin, z );
	return bzt_agent_result( true, "", "damage=" + n + ";health_before=" + before + ";health_after=" + p.health );
}

bzt_agent_override_hit( p, toks )
{
	if ( toks.size < 2 || Int( toks[1] ) < 1 )
	{
		return bzt_agent_result( false, "usage_override_hit_n", "" );
	}
	n = Int( toks[1] );
	before = p.health;
	p thread [[ level.overridePlayerDamage ]]( undefined, undefined, n, 0, "MOD_MELEE", "none", p.origin, p.origin, "none", 0, 0 );
	return bzt_agent_result( true, "", "damage=" + n + ";health_before=" + before + ";health_after=" + p.health );
}

// Runs the live patched stock powerup_drop() for n pairs of kills credited to the player: one with
// the score-threshold flag set (stock always drops) and one plain kill (3% stock). The per-round
// count is cleared before each, so only the drop rate is measured. Drops expire on their own.
bzt_agent_roll_drops( p, seq, toks )
{
	if ( toks.size < 5 )
	{
		return bzt_agent_result( false, "usage_roll_drops_n_x_y_z", "" );
	}
	n = Int( toks[1] );
	if ( n < 1 || n > 40 )
	{
		return bzt_agent_result( false, "roll_drops_1_40", "" );
	}
	if ( !IsDefined( level.bz_powerup_drop_fn ) )
	{
		return bzt_agent_result( false, "no_drop_fn", "" );
	}
	spot = ( Int( toks[2] ), Int( toks[3] ), Int( toks[4] ) );
	level thread bzt_agent_roll_drops_run( p, seq, n, spot );
	return bzt_agent_result( true, "", "trace=drops;ticks=" + ( n * 12 ) );
}

bzt_agent_roll_drops_run( p, seq, n, spot )
{
	level endon( "end_game" );
	flagged = 0;
	plain = 0;
	for ( i = 0; i < n; i++ )
	{
		flagged += bzt_agent_roll_drop( p, spot, 1 );
		plain += bzt_agent_roll_drop( p, spot, 0 );
	}
	bzt_agent_emit( "TRACE", "seq=" + seq + ";kind=drops;ticks=" + ( n * 12 ) + ";kills=" + ( n * 2 ) +
		";flagged=" + flagged + ";plain=" + plain );
}

bzt_agent_roll_drop( p, spot, flag )
{
	level.powerup_drop_count = 0;
	level.zombie_vars["zombie_drop_item"] = flag;
	level thread [[ level.bz_powerup_drop_fn ]]( spot, p );
	wait( 0.3 );
	if ( level.powerup_drop_count > 0 )
	{
		return 1;
	}
	return 0;
}

// #266: one Bonus Points through the production bz_drop_bonus_points() (the Pack Leader's drop),
// dist units ahead of the player on the floor. "capped" first fills the round's drop count to the
// stock cap, to show the forced drop ignores it.
bzt_agent_drop_bonus_points( p, toks )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_drop_bonus_points_dist_capped", "" );
	}
	dist = Int( toks[1] );
	if ( dist < 0 || dist > 400 )
	{
		return bzt_agent_result( false, "dist_0_400", "" );
	}
	if ( !IsDefined( level.bz_drop_bonus_points_fn ) )
	{
		return bzt_agent_result( false, "no_bonus_points", "" );
	}
	if ( toks.size > 2 && toks[2] == "on_open" )
	{
		p thread bzt_agent_drop_on_open( dist );
		return bzt_agent_result( true, "", "on_open=1" );
	}
	if ( toks.size > 2 && toks[2] == "capped" )
	{
		level.powerup_drop_count = level.zombie_vars["zombie_powerup_drop_max_per_round"];
	}
	drop = bzt_agent_bonus_drop_ahead( p, dist );
	if ( !IsDefined( drop ) )
	{
		return bzt_agent_result( false, "not_dropped", "" );
	}
	return bzt_agent_result( true, "", "origin=" + Int( drop.origin[0] ) + "," + Int( drop.origin[1] ) + "," + Int( drop.origin[2] ) +
		";round_drops=" + level.powerup_drop_count + ";cap=" + level.zombie_vars["zombie_powerup_drop_max_per_round"] );
}

bzt_agent_bonus_drop_ahead( p, dist )
{
	angles = p GetPlayerAngles();
	fwd = AnglesToForward( ( 0, angles[1], 0 ) );
	spot = p.origin + ( fwd[0] * dist, fwd[1] * dist, 0 );
	return [[ level.bz_drop_bonus_points_fn ]]( spot );
}

// The live menu consumes F11. Arm this before Use, then let the stock grab
// and payout run while the Station is already on screen.
bzt_agent_drop_on_open( dist )
{
	self endon( "disconnect" );
	level endon( "end_game" );
	deadline = GetTime() + 15000;
	while ( !IsDefined( self.bz_active_station_id ) || self.bz_active_station_id == "" )
	{
		if ( GetTime() >= deadline )
		{
			return;
		}
		wait( 0.05 );
	}
	wait( 2 );
	if ( IsDefined( self.bz_active_station_id ) && self.bz_active_station_id != "" )
	{
		bzt_agent_bonus_drop_ahead( self, dist );
	}
}

// ---------------------------------------------------------------------------
// Probe (read-only)
// ---------------------------------------------------------------------------

bzt_agent_probe( seq, toks, p )
{
	if ( toks.size < 2 )
	{
		return bzt_agent_result( false, "usage_probe_kind", "" );
	}
	kind = ToLower( toks[1] );
	head = "seq=" + seq + ";kind=" + kind + ";";
	if ( kind == "world" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_world() );
		return bzt_agent_result( true, "", "kind=world" );
	}
	if ( kind == "interactables" )
	{
		return bzt_agent_probe_interactables( seq, p );
	}
	if ( kind == "variant" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_variant() );
		return bzt_agent_result( true, "", "kind=variant" );
	}
	if ( kind == "bounty" )
	{
		data = "id=none";
		if ( IsDefined( level.gauntlet_bounty ) )
		{
			b = level.gauntlet_bounty;
			data = "id=" + b.id + ";target=" + b.target + ";progress=" + b.progress +
				";token=" + bzt_agent_dash( level.gauntlet_bounty_token );
		}
		bzt_agent_emit( "PROBE", head + data );
		return bzt_agent_result( true, "", "kind=bounty" );
	}
	if ( kind == "directive" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_directive() );
		return bzt_agent_result( true, "", "kind=directive" );
	}
	if ( kind == "ai" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_ai() );
		return bzt_agent_result( true, "", "kind=ai" );
	}
	if ( kind == "companions" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_companions( p ) );
		return bzt_agent_result( true, "", "kind=companions" );
	}
	if ( kind == "players" )
	{
		players = GetPlayers();
		for ( i = 0; i < players.size; i++ )
		{
			bzt_agent_emit( "PROBE", head + "index=" + i + ";" + bzt_agent_probe_player( players[i] ) );
		}
		return bzt_agent_result( true, "", "kind=players;count=" + players.size );
	}
	if ( !IsDefined( p ) )
	{
		return bzt_agent_result( false, "no_player", "kind=" + kind );
	}
	if ( kind == "combat_sample" )
	{
		players = GetPlayers();
		if ( GetDvar( "bzt_cmd" ) != "probe combat_sample" || players.size != 1 )
		{
			return bzt_agent_result( false, "combat_solo_only", "" );
		}
		return bzt_agent_combat_sample( seq, p );
	}
	if ( kind == "hud" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_hud( p ) );
		return bzt_agent_result( true, "", "kind=hud" );
	}
	if ( kind == "perk_row" )
	{
		// The icon list alone, with the HUD census: a full 15-icon row overruns "probe hud" (#384).
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_perk_icons( p ) );
		return bzt_agent_result( true, "", "kind=perk_row" );
	}
	if ( kind == "hud_census" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_hud_census( p ) );
		return bzt_agent_result( true, "", "kind=hud_census" );
	}
	if ( kind == "hud_now" )
	{
		bzt_agent_emit( "PROBE", head + "elems=" + bzt_agent_hud_count( p ) + ";mix=" + bzt_agent_hud_mix( p ) );
		return bzt_agent_result( true, "", "kind=hud_now" );
	}
	if ( kind == "stock_jugg" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_stock_jugg( p ) );
		return bzt_agent_result( true, "", "kind=stock_jugg" );
	}
	if ( kind == "perks" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_perks( p ) );
		return bzt_agent_result( true, "", "kind=perks" );
	}
	if ( kind == "perks_owned" )
	{
		// The perk sets alone: a full kit's icon slots push "probe perks" past the console line.
		bzt_agent_emit( "PROBE", head + "t1=" + bzt_agent_true_keys( p.bz_perks ) + ";t2=" + bzt_agent_true_keys( p.bz_perks_t2 ) +
			";apex=" + bzt_agent_true_keys( p.bz_apex_perks ) + ";health=" + p.health + ";maxhealth=" + p.maxhealth );
		return bzt_agent_result( true, "", "kind=perks_owned" );
	}
	if ( kind == "weapons" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_weapons( p ) );
		return bzt_agent_result( true, "", "kind=weapons" );
	}
	if ( kind == "walls" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_walls( p.origin, p ) );
		return bzt_agent_result( true, "", "kind=walls" );
	}
	if ( kind == "melee_slot" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_melee_slot( p ) );
		return bzt_agent_result( true, "", "kind=melee_slot" );
	}
	if ( kind == "station_motion" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_station_motion( p ) );
		return bzt_agent_result( true, "", "kind=station_motion" );
	}
	if ( kind == "wallbuys" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_wallbuys( p ) );
		return bzt_agent_result( true, "", "kind=wallbuys" );
	}
	if ( kind == "wall_use" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_wall_use( p ) );
		return bzt_agent_result( true, "", "kind=wall_use" );
	}
	if ( kind == "class" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_class( p ) );
		return bzt_agent_result( true, "", "kind=class" );
	}
	if ( kind == "box" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_box() );
		return bzt_agent_result( true, "", "kind=box" );
	}
	if ( kind == "powerups" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_powerups() );
		return bzt_agent_result( true, "", "kind=powerups" );
	}
	if ( kind == "box_draw" )
	{
		bzt_agent_emit( "PROBE", head + bzt_agent_probe_box_draw( p ) );
		return bzt_agent_result( true, "", "kind=box_draw" );
	}
	return bzt_agent_result( false, "unknown_probe", "kind=" + kind );
}

// ADR-0010: the Class and every piece of ability state an engine reset could take away.
// beats lists each Class loop's heartbeat age in ms (a live loop stays under 600).
bzt_agent_probe_directive()
{
	ids = "";
	if ( IsDefined( level.gauntlet_directives ) )
	{
		for ( i = 0; i < level.gauntlet_directives.size; i++ )
		{
			ids = bzt_agent_csv_add( ids, level.gauntlet_directives[i] );
		}
	}
	badge = "";
	if ( IsDefined( level.gauntlet_hud_text ) )
	{
		badge = level.gauntlet_hud_text;
	}
	suffix = "";
	if ( IsDefined( level.gauntlet_directive_badge ) )
	{
		suffix = level.gauntlet_directive_badge;
	}
	prep = "";
	if ( IsDefined( level.gauntlet_directive_prep_text ) )
	{
		prep = level.gauntlet_directive_prep_text;
	}
	return "ids=" + bzt_agent_dash( ids ) + ";badge=" + bzt_agent_dash( badge ) + ";suffix=" + bzt_agent_dash( suffix ) +
		";prep=" + bzt_agent_dash( prep ) + ";last=" + bzt_agent_dash( GetDvar( "gauntlet_directive_last" ) ) +
		";hits=" + bzt_agent_int_field( level.gauntlet_directive_hits ) +
		";head=" + bzt_agent_int_field( level.gauntlet_directive_hits_head ) + ";body=" + bzt_agent_int_field( level.gauntlet_directive_hits_body );
}

bzt_agent_probe_class( p )
{
	cls = "none";
	if ( IsDefined( p.bz_class ) && p.bz_class != "" )
	{
		cls = p.bz_class;
	}
	applied = "none";
	if ( IsDefined( p.bz_active_class_applied ) && p.bz_active_class_applied != "" )
	{
		applied = p.bz_active_class_applied;
	}
	mult = "-";
	if ( IsDefined( p.bz_hp_mult_mods ) && IsDefined( p.bz_hp_mult_mods["bz_class_titan"] ) )
	{
		mult = "" + Int( p.bz_hp_mult_mods["bz_class_titan"] * 100 );
	}
	now = GetTime();
	beats = "";
	if ( IsDefined( p.bz_class_beats ) )
	{
		keys = GetArrayKeys( p.bz_class_beats );
		for ( i = 0; i < keys.size; i++ )
		{
			beats = bzt_agent_csv_add( beats, keys[i] + ":" + ( now - p.bz_class_beats[keys[i]] ) );
		}
	}
	biased = 0;
	ai = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; i < ai.size; i++ )
	{
		if ( IsDefined( ai[i] ) && IsDefined( ai[i].bz_aggro_biased_by ) && ai[i].bz_aggro_biased_by == p )
		{
			biased++;
		}
	}
	aggro = 100;
	if ( IsDefined( p.bz_aggro_weight ) )
	{
		aggro = Int( p.bz_aggro_weight * 100 );
	}
	return "class=" + cls + ";applied=" + applied + ";downed_flag=" + bzt_agent_bool( p.bz_is_downed ) +
		";titan_mult_pct=" + mult + ";threatbias=" + bzt_agent_int_field( p.threatbias ) + ";aggro_pct=" + aggro +
		";aggro_biased=" + biased + ";titan_dmg_pct=" + bzt_agent_titan_dmg_pct( p ) + ";titan_hud=" + bzt_agent_titan_hud( p ) +
		";ghosting=" + bzt_agent_bool( p.bz_assassin_ghosting ) + ";revive_time_ms=" + Int( maps\_bz_hooks::bz_get_revive_time( p, 3.0 ) * 1000 ) +
		";health=" + p.health + ";maxhealth=" + p.maxhealth + ";beats=" + bzt_agent_dash( beats );
}

// The level's Mystery Box list (Base Zombies ADR-0012): every level.zombie_weapons entry whose stock
// box could offer it (no is_in_box, as on Nacht, or is_in_box true), and whether the union chooser
// is live (maps\_bz_box sets level.bz_box_choose_fn only in Enhanced Mode and Gauntlet).
// #266: the live random Power-up pool, the round's drop count and cap, and the points scalar.
bzt_agent_probe_powerups()
{
	pool = "";
	size = 0;
	if ( IsDefined( level.zombie_powerup_array ) )
	{
		size = level.zombie_powerup_array.size;
		for ( i = 0; i < size; i++ )
		{
			pool = bzt_agent_csv_add( pool, level.zombie_powerup_array[i] );
		}
	}
	drops = 0;
	if ( IsDefined( level.powerup_drop_count ) )
	{
		drops = level.powerup_drop_count;
	}
	return "pool=" + pool + ";size=" + size + ";drops=" + drops + ";cap=" + level.zombie_vars["zombie_powerup_drop_max_per_round"] +
		";scalar=" + level.zombie_vars["zombie_point_scalar"] + ";forced=" + bzt_agent_bool( IsDefined( level.bz_drop_bonus_points_fn ) );
}

bzt_agent_probe_box()
{
	names = "";
	count = 0;
	total = 0;
	if ( IsDefined( level.zombie_weapons ) )
	{
		keys = GetArrayKeys( level.zombie_weapons );
		total = keys.size;
		for ( i = 0; i < keys.size; i++ )
		{
			entry = level.zombie_weapons[keys[i]];
			if ( IsDefined( entry ) && IsDefined( entry.is_in_box ) && !entry.is_in_box )
			{
				continue;
			}
			names = bzt_agent_csv_add( names, keys[i] );
			count++;
		}
	}
	ready = false;
	chests = GetEntArray( "treasure_chest_use", "targetname" );
	for ( i = 0; IsDefined( chests ) && i < chests.size; i++ )
	{
		if ( IsDefined( chests[i].grab_weapon_hint ) && chests[i].grab_weapon_hint )
		{
			ready = true;
		}
	}
	return "union=" + bzt_agent_bool( IsDefined( level.bz_box_choose_fn ) ) + ";registered=" + total + ";count=" + count +
		";in_box=" + bzt_agent_dash( names ) + ";ready=" + bzt_agent_bool( ready );
}

// 120 draws from the live union chooser for p (read-only: it only picks names), the distinct guns
// drawn and how many were Wonder Weapons.
bzt_agent_probe_box_draw( p )
{
	if ( !IsDefined( level.bz_box_choose_fn ) )
	{
		return "union=0;draws=0;wonder=0;distinct=0;drawn=-";
	}
	seen = [];
	names = "";
	distinct = 0;
	wonder = 0;
	draws = 120;
	for ( i = 0; i < draws; i++ )
	{
		w = [[ level.bz_box_choose_fn ]]( p, true );
		if ( !IsDefined( w ) )
		{
			continue;
		}
		if ( w == "ray_gun" || w == "tesla_gun" || w == "bz_acid_sprayer" || w == "bz_cryo_cannon" || w == "bz_multi_crossbow" )
		{
			wonder++;
		}
		if ( !IsDefined( seen[w] ) )
		{
			seen[w] = true;
			names = bzt_agent_csv_add( names, w );
			distinct++;
		}
	}
	return "union=1;draws=" + draws + ";wonder=" + wonder + ";distinct=" + distinct + ";drawn=" + bzt_agent_dash( names );
}

bzt_agent_probe_wall_use( p )
{
	walls = GetEntArray( "weapon_upgrade", "targetname" );
	closest = undefined;
	range = 200;
	eye = p GetEye();
	for ( i = 0; i < walls.size; i++ )
	{
		dist = Distance( eye, walls[i].origin );
		if ( dist < range )
		{
			closest = walls[i];
			range = dist;
		}
	}
	if ( !IsDefined( closest ) )
	{
		return "wall=none";
	}
	return "wall=" + closest.zombie_weapon_upgrade + ";touching=" + bzt_agent_bool( p IsTouching( closest ) ) +
		";last_stock_use=" + bzt_agent_int_field( p.bz_companion_stock_use_ms );
}

bzt_agent_probe_hud( p )
{
	prompt = "none";
	if ( IsDefined( p.bz_station_prompt_id ) && p.bz_station_prompt_id != "" )
	{
		prompt = p.bz_station_prompt_id;
	}
	open = IsDefined( p.bz_station_open ) && p.bz_station_open;
	station = "none";
	if ( IsDefined( p.bz_active_station_id ) && p.bz_active_station_id != "" )
	{
		station = p.bz_active_station_id;
	}
	menu = "none";
	if ( IsDefined( p.bz_active_station_menu ) && p.bz_active_station_menu != "" )
	{
		menu = p.bz_active_station_menu;
	}
	prompt_hud = IsDefined( p.bz_station_prompt_hud );
	// The STATUS line under the badge, as drawn (#388: Parked Equipment shows there).
	status = "";
	if ( IsDefined( p.bz_perks_hud ) && p.bz_perks_hud.alpha > 0 && IsDefined( p.bz_perks_hud_text ) )
	{
		status = p.bz_perks_hud_text;
	}
	// Later maps maintain a separate earned score for the match tally.
	earned = "";
	if ( IsDefined( p.stats ) && IsDefined( p.stats["score"] ) )
	{
		earned = ";earned=" + Int( p.stats["score"] );
	}
	return "score=" + bzt_agent_int_field( p.score ) + earned + ";round=" + bzt_agent_int_field( level.round_number ) +
		";prompt=" + prompt + ";prompt_hud=" + bzt_agent_bool( prompt_hud ) +
		";station_open=" + bzt_agent_bool( open ) + ";station=" + station + ";menu=" + menu +
		";status=" + bzt_agent_dash( status ) + bzt_agent_probe_perk_icons( p );
}

// Bottom-left perk icon slots (shared stock/BZ player.perk_hud): ";icons=<n>;icon_list=key:shader:x:y,..."
// Stock-created icons carry no bz_shader, so their shader reads "stock".
bzt_agent_probe_perk_icons( p )
{
	count = 0;
	list = "";
	if ( IsDefined( p.perk_hud ) )
	{
		keys = GetArrayKeys( p.perk_hud );
		for ( i = 0; i < keys.size; i++ )
		{
			hud = p.perk_hud[keys[i]];
			if ( !IsDefined( hud ) )
			{
				continue;
			}
			shader = "stock";
			if ( IsDefined( hud.bz_shader ) )
			{
				shader = hud.bz_shader;
			}
			list = bzt_agent_csv_add( list, keys[i] + ":" + shader + ":" + bzt_agent_int_field( hud.x ) + ":" + bzt_agent_int_field( hud.y ) );
			count++;
		}
	}
	return ";icons=" + count + ";icon_list=" + bzt_agent_dash( list ) + ";hud_elems=" + bzt_agent_hud_count( p ) +
		";hud_peak=" + bzt_agent_hud_peak( p );
}

// ---------------------------------------------------------------------------
// HUD census (#384)
// ---------------------------------------------------------------------------

// A test build records every HUD element a staged script makes in level.bzt_hud_elem/_owner/_site
// (build_mod.inject_hud_census): owner is the client for a client element, level for an element every
// client gets. Each client is sent its own live elements plus every live all-client element, and WaW
// sends at most 31. Destroyed elements read as undefined.
bzt_agent_hud_sent_to( i, p )
{
	if ( !IsDefined( level.bzt_hud_elem[i] ) || !IsDefined( level.bzt_hud_owner[i] ) )
	{
		return false;
	}
	owner = level.bzt_hud_owner[i];
	return owner == level || owner == p;
}

bzt_agent_hud_count( p )
{
	if ( !IsDefined( p ) )
	{
		return 0;
	}
	n = bzt_agent_hud_stock_notify( p );
	if ( !IsDefined( level.bzt_hud_n ) )
	{
		return n;
	}
	for ( i = 0; i < level.bzt_hud_n; i++ )
	{
		if ( bzt_agent_hud_sent_to( i, p ) )
		{
			n++;
		}
	}
	return n;
}

// Stock _load runs _hud_message::init, which gives every player 5 notify-message elements (challenge
// popups) from a script the build does not stage. They are always allocated; the on-screen fill check
// (hud_cap_calibration_factory) showed the census 5 short without them.
bzt_agent_hud_stock_notify( p )
{
	n = 0;
	if ( IsDefined( p.notifyTitle ) )
	{
		n++;
	}
	if ( IsDefined( p.notifyText ) )
	{
		n++;
	}
	if ( IsDefined( p.notifyText2 ) )
	{
		n++;
	}
	if ( IsDefined( p.notifyIcon ) )
	{
		n++;
	}
	if ( IsDefined( p.notifyText3 ) )
	{
		n++;
	}
	if ( IsDefined( p.lowerMessage ) )
	{
		n++;
	}
	if ( IsDefined( p.lowerTimer ) )
	{
		n++;
	}
	return n;
}

// The live elements p is sent, as site:count ("<script>@<line>" in the staged script, "b" for a bar's fill).
bzt_agent_hud_mix( p )
{
	if ( !IsDefined( level.bzt_hud_n ) || !IsDefined( p ) )
	{
		return "-";
	}
	counts = [];
	for ( i = 0; i < level.bzt_hud_n; i++ )
	{
		if ( !bzt_agent_hud_sent_to( i, p ) )
		{
			continue;
		}
		site = level.bzt_hud_site[i];
		if ( !IsDefined( counts[site] ) )
		{
			counts[site] = 0;
		}
		counts[site]++;
	}
	out = "";
	stock = bzt_agent_hud_stock_notify( p );
	if ( stock > 0 )
	{
		out = "hud_message:" + stock;
	}
	keys = GetArrayKeys( counts );
	for ( i = 0; i < keys.size; i++ )
	{
		out = bzt_agent_csv_add( out, keys[i] + ":" + counts[keys[i]] );
	}
	return bzt_agent_dash( out );
}

bzt_agent_hud_peak( p )
{
	if ( !IsDefined( p ) || !IsDefined( level.bzt_hud_peak ) )
	{
		return 0;
	}
	key = p GetEntityNumber();
	if ( !IsDefined( level.bzt_hud_peak[key] ) )
	{
		return 0;
	}
	return level.bzt_hud_peak[key];
}

bzt_agent_probe_hud_census( p )
{
	key = p GetEntityNumber();
	mix = "-";
	ms = -1;
	if ( IsDefined( level.bzt_hud_peak_mix ) && IsDefined( level.bzt_hud_peak_mix[key] ) )
	{
		mix = level.bzt_hud_peak_mix[key];
		ms = level.bzt_hud_peak_ms[key];
	}
	return "elems=" + bzt_agent_hud_count( p ) + ";peak=" + bzt_agent_hud_peak( p ) + ";peak_ms=" + ms + ";peak_mix=" + mix;
}

// #384 cap check: n all-client archived number elements in a grid at the screen centre ("hud_fill 0" removes
// them). Filling the archived array past 31 shows on screen which elements a client is still sent.
bzt_agent_hud_fill( toks )
{
	if ( toks.size != 2 )
	{
		return bzt_agent_result( false, "usage_hud_fill_n", "" );
	}
	n = Int( toks[1] );
	if ( n < 0 || n > 40 )
	{
		return bzt_agent_result( false, "n_0_40", "" );
	}
	if ( IsDefined( level.bzt_hud_fill ) )
	{
		for ( i = 0; i < level.bzt_hud_fill.size; i++ )
		{
			if ( IsDefined( level.bzt_hud_fill[i] ) )
			{
				level.bzt_hud_fill[i] Destroy();
			}
		}
	}
	level.bzt_hud_fill = [];
	if ( !IsDefined( level.bzt_hud_n ) )
	{
		level.bzt_hud_n = 0;
		level.bzt_hud_elem = [];
		level.bzt_hud_owner = [];
		level.bzt_hud_site = [];
	}
	for ( i = 0; i < n; i++ )
	{
		hud = NewHudElem();
		hud.alignX = "center";
		hud.alignY = "middle";
		hud.horzAlign = "center";
		hud.vertAlign = "middle";
		hud.x = -180 + ( i % 10 ) * 40;
		hud.y = -150 + Int( i / 10 ) * 30;
		hud.foreground = true;
		hud.sort = 20;
		hud.fontScale = 1.6;
		hud.color = ( 1, 0.2, 1 );
		hud.alpha = 1;
		hud SetValue( 10 + i );
		level.bzt_hud_fill[i] = hud;
		// Counted like any other element (the build census only instruments staged scripts).
		k = level.bzt_hud_n;
		level.bzt_hud_elem[k] = hud;
		level.bzt_hud_owner[k] = level;
		level.bzt_hud_site[k] = "bzt_fill";
		level.bzt_hud_n = k + 1;
	}
	return bzt_agent_result( true, "", "filled=" + n );
}

// Drop destroyed elements so the census stays short.
bzt_agent_hud_compact()
{
	elems = [];
	owners = [];
	sites = [];
	for ( i = 0; i < level.bzt_hud_n; i++ )
	{
		if ( IsDefined( level.bzt_hud_elem[i] ) && IsDefined( level.bzt_hud_owner[i] ) )
		{
			k = elems.size;
			elems[k] = level.bzt_hud_elem[i];
			owners[k] = level.bzt_hud_owner[i];
			sites[k] = level.bzt_hud_site[i];
		}
	}
	level.bzt_hud_elem = elems;
	level.bzt_hud_owner = owners;
	level.bzt_hud_site = sites;
	level.bzt_hud_n = elems.size;
}

// Each server frame: every client's live count, and its peak with the mix at that peak. A HUD element
// made and destroyed inside one frame is never sent, so one sample a frame sees every sent peak.
bzt_agent_hud_census_loop()
{
	level endon( "end_game" );
	level.bzt_hud_peak = [];
	level.bzt_hud_peak_mix = [];
	level.bzt_hud_peak_ms = [];
	for ( ;; )
	{
		if ( IsDefined( level.bzt_hud_n ) )
		{
			if ( level.bzt_hud_n > 160 )
			{
				bzt_agent_hud_compact();
			}
			players = GetPlayers();
			for ( i = 0; i < players.size; i++ )
			{
				p = players[i];
				key = p GetEntityNumber();
				n = bzt_agent_hud_count( p );
				if ( !IsDefined( level.bzt_hud_peak[key] ) || n > level.bzt_hud_peak[key] )
				{
					level.bzt_hud_peak[key] = n;
					level.bzt_hud_peak_mix[key] = bzt_agent_hud_mix( p );
					level.bzt_hud_peak_ms[key] = GetTime();
				}
			}
		}
		wait( 0.05 );
	}
}


// Read-only stock Juggernog geometry, power and custom prompt (no purchase calls).
bzt_agent_probe_stock_jugg( p )
{
	triggers = GetEntArray( "zombie_vending", "targetname" );
	for ( i = 0; i < triggers.size; i++ )
	{
		trig = triggers[i];
		if ( !IsDefined( trig.script_noteworthy ) || trig.script_noteworthy != "specialty_armorvest" )
		{
			continue;
		}
		powered = -1;
		if ( IsDefined( level.gauntlet_rl_stock ) )
		{
			for ( j = 0; j < level.gauntlet_rl_stock.size; j++ )
			{
				stock = level.gauntlet_rl_stock[j];
				if ( stock.trigger == trig )
				{
					powered = bzt_agent_bool( stock.powered );
				}
			}
		}
		prompt = "-";
		if ( IsDefined( p.gauntlet_rl_prompt ) && p.gauntlet_rl_prompt.alpha == 1 )
		{
			prompt = p.gauntlet_rl_prompt_text;
		}
		pos = trig.origin;
		eye = p.origin + ( 0, 0, 44 );
		mid = pos;
		trace = BulletTrace( eye, mid, false, p );
		return "origin=" + bzt_agent_vec( pos ) + ";player=" + bzt_agent_vec( p.origin ) +
			";yaw=" + Int( p.angles[1] ) + ";powered=" + powered + ";trace_permille=" + Int( trace["fraction"] * 1000 ) +
			";trace_hit=" + bzt_agent_vec( trace["position"] ) + ";prompt=" + prompt;
	}
	return "origin=-";
}

bzt_agent_probe_perks( p )
{
	cls = "none";
	if ( IsDefined( p.bz_class ) && p.bz_class != "" )
	{
		cls = p.bz_class;
	}
	stock = "";
	stock_ids = [];
	stock_ids[0] = "specialty_armorvest";
	stock_ids[1] = "specialty_quickrevive";
	stock_ids[2] = "specialty_fastreload";
	stock_ids[3] = "specialty_rof";
	for ( i = 0; i < stock_ids.size; i++ )
	{
		if ( p HasPerk( stock_ids[i] ) )
		{
			stock = bzt_agent_csv_add( stock, stock_ids[i] );
		}
	}
	slots = "";
	if ( IsDefined( p.perk_hud ) )
	{
		keys = GetArrayKeys( p.perk_hud );
		for ( i = 0; i < keys.size; i++ )
		{
			icon = p.perk_hud[keys[i]];
			if ( IsDefined( icon ) )
			{
				shader = "stock";
				if ( IsDefined( icon.bz_shader ) )
				{
					shader = icon.bz_shader;
				}
				slots = bzt_agent_csv_add( slots, keys[i] + ":" + shader + ":" + Int( icon.x ) );
			}
		}
	}
	return "class=" + cls + ";t1=" + bzt_agent_true_keys( p.bz_perks ) + ";t2=" + bzt_agent_true_keys( p.bz_perks_t2 ) +
		";apex=" + bzt_agent_true_keys( p.bz_apex_perks ) + ";stock=" + bzt_agent_dash( stock ) +
		";health=" + p.health + ";maxhealth=" + p.maxhealth + ";slots=" + bzt_agent_dash( slots ) +
		";revive_time=" + maps\_bz_hooks::bz_get_revive_time( p, 3.0 ) + ";solo_charges=" + bzt_agent_int_field( p.bz_extra_solo_revives );
}

bzt_agent_probe_weapons( p )
{
	list = p GetWeaponsList();
	names = "";
	clips = "";
	for ( i = 0; i < list.size; i++ )
	{
		names = bzt_agent_csv_add( names, list[i] );
		clip = p GetWeaponAmmoClip( list[i] );
		clips = bzt_agent_csv_add( clips, list[i] + ":" + clip );
	}
	// Grenadier's script-held grenades behind the engine clip (#133), per pool.
	reserve = "";
	if ( IsDefined( p.bz_grenade_reserve ) )
	{
		keys = GetArrayKeys( p.bz_grenade_reserve );
		for ( i = 0; i < keys.size; i++ )
		{
			reserve = bzt_agent_csv_add( reserve, keys[i] + ":" + p.bz_grenade_reserve[keys[i]] );
		}
	}
	current = p GetCurrentWeapon();
	primaries = p GetWeaponsListPrimaries();
	melee = "knife";
	if ( IsDefined( p.bz_melee_slot ) && p.bz_melee_slot != "" )
	{
		melee = p.bz_melee_slot;
	}
	// The held gun's maxAmmo as the engine loaded it: tells which copy of a weapon file a map runs
	// (zone 1x vs .iwd / mod.ff 3x; Base Zombies ADR-0012 live check).
	max_ammo = -1;
	if ( IsDefined( current ) && current != "" && current != "none" )
	{
		max_ammo = WeaponMaxAmmo( current );
	}
	// Each primary's reserve, the reserve Pack-a-Punch / Double Ammo set for it ("-1" when none was
	// set) and the part of it held past the engine cap: <weapon>:<stock>:<target>:<overflow>.
	reserves = "";
	for ( i = 0; i < primaries.size; i++ )
	{
		w = primaries[i];
		target = -1;
		if ( IsDefined( p.bz_pap_target_stock ) && IsDefined( p.bz_pap_target_stock[w] ) )
		{
			target = p.bz_pap_target_stock[w];
		}
		overflow = 0;
		if ( IsDefined( p.bz_overflow_reserve ) && IsDefined( p.bz_overflow_reserve[w] ) )
		{
			overflow = p.bz_overflow_reserve[w];
		}
		reserves = bzt_agent_csv_add( reserves, w + ":" + p GetWeaponAmmoStock( w ) + ":" + target + ":" + overflow );
	}
	return "current=" + current + ";weapons=" + bzt_agent_dash( names ) + ";count=" + list.size + ";reserves=" + bzt_agent_dash( reserves ) +
		";clips=" + bzt_agent_dash( clips ) + ";grenade_reserve=" + bzt_agent_dash( reserve ) +
		";primaries=" + primaries.size + ";melee=" + melee + ";boomerang_out=" + bzt_agent_bool( p.bz_boomerang_in_flight ) +
		";altmelee=" + bzt_agent_bool( p HasPerk( "specialty_altmelee" ) ) + ";max=" + max_ammo;
}

// Wall finder for wall-buy placement (read-only): the floor under the player and the distance to the
// first solid hit at chest height (z+50) in 16 directions, 0 = east, counter-clockwise, capped at 400.
bzt_agent_probe_walls( org, p )
{
	down = BulletTrace( org + ( 0, 0, 16 ), org - ( 0, 0, 256 ), false, p );
	floor_z = Int( org[2] );
	if ( IsDefined( down ) && IsDefined( down["position"] ) )
	{
		pos = down["position"];
		floor_z = Int( pos[2] );
	}
	eye = ( org[0], org[1], floor_z + 50 );
	dists = "";
	drops = "";
	for ( i = 0; i < 16; i++ )
	{
		dir = AnglesToForward( ( 0, i * 22.5, 0 ) );
		tr = BulletTrace( eye, eye + ( dir[0] * 400, dir[1] * 400, 0 ), false, p );
		d = 400;
		if ( IsDefined( tr ) && IsDefined( tr["fraction"] ) )
		{
			d = Int( tr["fraction"] * 400 );
		}
		dists = bzt_agent_csv_add( dists, "" + d );

		// Chest rays can see over railings. Also sample the floor 128u
		// along clear rays so a lower shop can be approached from a drop.
		d = 0;
		if ( IsDefined( tr ) && IsDefined( tr["fraction"] ) && tr["fraction"] >= 0.32 )
		{
			pos = eye + ( dir[0] * 128, dir[1] * 128, 0 );
			down = BulletTrace( pos, pos - ( 0, 0, 256 ), false, p );
			if ( IsDefined( down ) && IsDefined( down["position"] ) )
			{
				pos = down["position"];
				d = floor_z - Int( pos[2] );
			}
		}
		drops = bzt_agent_csv_add( drops, "" + d );
	}
	return "x=" + Int( org[0] ) + ";y=" + Int( org[1] ) + ";floor=" + floor_z + ";walls=" + dists + ";drops=" + drops;
}

// The wall finder at any point, without moving the player: wallscan x y z (read-only).
bzt_agent_wallscan( seq, toks, p )
{
	if ( toks.size < 4 )
	{
		return bzt_agent_result( false, "usage_wallscan_x_y_z", "" );
	}
	org = ( Int( toks[1] ), Int( toks[2] ), Int( toks[3] ) );
	bzt_agent_emit( "PROBE", "seq=" + seq + ";kind=walls;" + bzt_agent_probe_walls( org, p ) );
	return bzt_agent_result( true, "", "kind=walls" );
}

// ADR-0011 wall buys (read-only): each spawned wall buy's floor spot, the wall point its model hangs
// on, the model, and the prompt this player sees. list=<id>/<x,y,z>/<wall x,y,z>/<model>,...
// #386: the Melee Slot as the player sees it. hud is the Special Weapons lane text (spaces as "_",
// "-" when hidden), locked is the War Club/Boomerang melee-input lock, out a Boomerang in flight.
bzt_agent_probe_melee_slot( p )
{
	slot = "knife";
	if ( IsDefined( p.bz_melee_slot ) && p.bz_melee_slot != "" )
	{
		slot = p.bz_melee_slot;
	}
	hud = "-";
	if ( IsDefined( p.bz_special_hud ) && p.bz_special_hud.alpha > 0 && IsDefined( p.bz_special_hud_text ) && p.bz_special_hud_text != "" )
	{
		words = StrTok( p.bz_special_hud_text, " " );
		hud = words[0];
		for ( i = 1; i < words.size; i++ )
		{
			hud = hud + "_" + words[i];
		}
	}
	return "slot=" + slot + ";hud=" + hud + ";locked=" + bzt_agent_bool( p.bz_war_club_melee_suppressed ) +
		";out=" + bzt_agent_bool( p.bz_boomerang_in_flight ) + ";altmelee=" + bzt_agent_bool( p HasPerk( "specialty_altmelee" ) ) +
		";has_altmelee=" + bzt_agent_bool( p.has_altmelee ) + ";downed=" + bzt_agent_bool( IsDefined( p.revivetrigger ) ) +
		";alive=" + bzt_agent_bool( IsAlive( p ) ) + ";current=" + p GetCurrentWeapon();
}

bzt_agent_probe_station_motion( p )
{
	fields = "time=" + GetTime();
	fields += ";drinking=" + bzt_agent_bool( IsDefined( p.bz_drink ) );
	if ( IsDefined( p.bz_station_prompt_hud ) )
	{
		fields += ";hint_alpha=" + Int( p.bz_station_prompt_hud.alpha * 100 + 0.5 );
	}
	for ( i = 0; i < level.bz_station_fixtures.size; i++ )
	{
		st = level.bz_station_fixtures[i];
		if ( IsDefined( st.pilot ) )
		{
			fields += ";" + st.id + "_lamp=" + Int( st.pilot.angles[2] );
		}
		if ( IsDefined( st.dust ) )
		{
			fields += ";dust=" + Distance( st.dust.origin, st.dust.bz_home );
			fields += ";far_dust=" + Distance( st.dust_far.origin, st.dust_far.bz_home );
			fields += ";dust_roll=" + Int( st.dust.angles[2] );
			fields += ";far_dust_roll=" + Int( st.dust_far.angles[2] );
		}
		if ( IsDefined( st.slide ) )
		{
			fields += ";" + st.id + "_travel=" + Distance( st.slide.origin, st.slide.bz_home );
		}
		if ( IsDefined( st.room_drive ) )
		{
			fields += ";fixture=" + st.room_drive.model + ";beat=" + st.room_drive.bz_room_beat;
			fields += ";bracket=" + bzt_agent_vec( st.room_body.origin );
			fields += ";fixture_roll=" + Int( st.room_drive.angles[2] );
			fields += ";mains=" + bzt_agent_bool( st.room_on );
			fields += ";indicator=" + st.indicator.model;
			fields += ";vane=" + Int( st.indicator.angles[2] );
			fields += ";lift=" + Int( 10 * Distance( st.indicator.origin, st.indicator.bz_home ) );
			if ( IsDefined( st.room_hand ) )
			{
				fields += ";relief_roll=" + Int( st.room_hand.angles[2] );
			}
			if ( IsDefined( st.room_cap ) )
			{
				fields += ";cap=" + Int( 10 * Distance( st.room_cap.origin, st.room_cap.bz_home ) );
			}
			fields += ";fall=" + Int( 10 * Distance( st.room_drive.origin, st.room_drive.bz_home ) );
		}
		if ( IsDefined( st.sleeves ) )
		{
			fields += ";sleeves=" + Int( Distance( st.sleeves.origin, st.sleeves.bz_home ) * 10 );
			fields += ";tap=" + Int( st.tap.angles[1] - st.angles[1] );
			fields += ";flow=" + bzt_agent_bool( st.stream.bz_pouring );
			fields += ";pour=" + Int( Distance( st.stream.origin, st.stream.bz_home ) * 10 );
		}
		if ( IsDefined( st.seal ) )
		{
			fields += ";seal=" + Int( st.seal.angles[2] );
			fields += ";reader=" + Int( Distance( st.reader.origin, st.reader.bz_home ) * 10 );
		}
		if ( IsDefined( st.screen ) )
		{
			fields += ";screen=" + Int( Distance( st.screen.origin, st.screen.bz_home ) * 10 );
			fields += ";till=" + Int( Distance( st.till.origin, st.till.bz_home ) * 10 );
		}
		if ( IsDefined( st.jaw_left ) )
		{
			fields += ";jaw_gap=" + Int( Distance( st.jaw_left.origin, st.jaw_right.origin ) * 10 );
			fields += ";upper=" + Int( st.upper_roller.angles[2] ) + ";lower=" + Int( st.lower_roller.angles[2] );
			fields += ";wheel=" + Int( st.flywheel.angles[2] );
		}
		if ( IsDefined( st.needle ) )
		{
			fields += ";" + st.id + "_roll=" + st.needle.angles[2];
		}
		if ( IsDefined( st.crank ) )
		{
			fields += ";arsenal_roll=" + st.crank.angles[2];
		}
	}
	return fields;
}

bzt_agent_probe_wallbuys( p )
{
	list = "";
	count = 0;
	if ( IsDefined( level.bz_station_list ) )
	{
		for ( i = 0; i < level.bz_station_list.size; i++ )
		{
			st = level.bz_station_list[i];
			if ( !IsDefined( st ) || !IsDefined( st.wall_item ) )
			{
				continue;
			}
			count++;
			list = bzt_agent_csv_add( list, st.id + "/" + Int( st.origin[0] ) + " " + Int( st.origin[1] ) + " " + Int( st.origin[2] ) +
				"/" + Int( st.face_origin[0] ) + " " + Int( st.face_origin[1] ) + " " + Int( st.face_origin[2] ) + "/" + st.model_name );
		}
	}
	prompt = "none";
	if ( IsDefined( p.bz_station_prompt_id ) && p.bz_station_prompt_id != "" )
	{
		prompt = p.bz_station_prompt_id;
	}
	text = "none";
	if ( IsDefined( p.bz_station_prompt_text ) && p.bz_station_prompt_text != "" )
	{
		text = p.bz_station_prompt_text;
	}
	return "count=" + count + ";list=" + bzt_agent_dash( list ) + ";prompt=" + prompt + ";prompt_text=" + text;
}

// Read-only live world interactables, emitted in bounded chunks (<= 8 items per dvar write)
// so every BZT|PROBE line stays well below WaW's dvar string limit.
bzt_agent_emit_interactable_group( seq, group, items )
{
	if ( items.size == 0 )
	{
		bzt_agent_emit( "PROBE", "seq=" + seq + ";kind=interactables;group=" + group + ";list=" + bzt_agent_dash( "" ) );
		return;
	}
	chunk = "";
	chunk_n = 0;
	for ( i = 0; i < items.size; i++ )
	{
		if ( chunk != "" )
		{
			chunk = chunk + "|";
		}
		chunk = chunk + items[i];
		chunk_n++;
		if ( chunk_n >= 8 )
		{
			bzt_agent_emit( "PROBE", "seq=" + seq + ";kind=interactables;group=" + group + ";list=" + chunk );
			chunk = "";
			chunk_n = 0;
		}
	}
	if ( chunk_n > 0 )
	{
		bzt_agent_emit( "PROBE", "seq=" + seq + ";kind=interactables;group=" + group + ";list=" + chunk );
	}
}

// Power gates have a stock cost field but cannot be purchased.
bzt_agent_is_buyable_barrier( trigger )
{
	return IsDefined( trigger ) && IsDefined( trigger.origin ) &&
		( !IsDefined( trigger.script_noteworthy ) || trigger.script_noteworthy != "electric_door" );
}

bzt_agent_probe_interactables( seq, p )
{
	stations = [];
	wallbuys = [];
	if ( IsDefined( level.bz_station_list ) )
	{
		for ( i = 0; i < level.bz_station_list.size; i++ )
		{
			st = level.bz_station_list[i];
			if ( !IsDefined( st ) || !IsDefined( st.origin ) )
			{
				continue;
			}
			if ( IsDefined( st.wall_item ) )
			{
				wallbuys[wallbuys.size] = st.wall_item + "/" + bzt_agent_vec( st.origin );
			}
			else if ( IsDefined( st.id ) )
			{
				stations[stations.size] = st.id + "/" + bzt_agent_vec( st.origin );
			}
		}
	}
	bzt_agent_emit_interactable_group( seq, "stations", stations );
	bzt_agent_emit_interactable_group( seq, "wallbuys", wallbuys );

	stock_walls = [];
	walls = GetEntArray( "weapon_upgrade", "targetname" );
	for ( i = 0; IsDefined( walls ) && i < walls.size; i++ )
	{
		w = walls[i];
		if ( !IsDefined( w ) || !IsDefined( w.zombie_weapon_upgrade ) || !IsDefined( w.origin ) )
		{
			continue;
		}
		stock_walls[stock_walls.size] = w.zombie_weapon_upgrade + "/" + bzt_agent_vec( w.origin );
	}
	bzt_agent_emit_interactable_group( seq, "stock_walls", stock_walls );

	boxes = [];
	chests = GetEntArray( "treasure_chest_use", "targetname" );
	for ( i = 0; IsDefined( chests ) && i < chests.size; i++ )
	{
		c = chests[i];
		if ( !IsDefined( c ) || !IsDefined( c.origin ) || c.origin[2] < -5000 )
		{
			continue;
		}
		boxes[boxes.size] = bzt_agent_vec( c.origin );
	}
	bzt_agent_emit_interactable_group( seq, "box", boxes );

	barriers = [];
	doors = GetEntArray( "zombie_door", "targetname" );
	for ( i = 0; IsDefined( doors ) && i < doors.size; i++ )
	{
		d = doors[i];
		if ( !bzt_agent_is_buyable_barrier( d ) )
		{
			continue;
		}
		pos = d.origin;
		is_open = IsDefined( d.trigger_off ) && d.trigger_off;
		if ( IsDefined( d.realOrigin ) )
		{
			pos = d.realOrigin;
		}
		cost = -1;
		if ( IsDefined( d.zombie_cost ) )
		{
			cost = d.zombie_cost;
		}
		barriers[barriers.size] = "door/" + Int( pos[0] ) + "/" + Int( pos[1] ) + "/" + bzt_agent_vec( pos ) +
			"/" + bzt_agent_bool( is_open ) + "/" + bzt_agent_int_field( cost );
	}
	ddoors = GetEntArray( "zombie_double_door", "targetname" );
	for ( i = 0; IsDefined( ddoors ) && i < ddoors.size; i++ )
	{
		dd = ddoors[i];
		if ( !bzt_agent_is_buyable_barrier( dd ) )
		{
			continue;
		}
		pos = dd.origin;
		cost = -1;
		if ( IsDefined( dd.zombie_cost ) )
		{
			cost = dd.zombie_cost;
		}
		barriers[barriers.size] = "door/" + Int( pos[0] ) + "/" + Int( pos[1] ) + "/" + bzt_agent_vec( pos ) +
			"/0/" + bzt_agent_int_field( cost );
	}
	debris = GetEntArray( "zombie_debris", "targetname" );
	for ( i = 0; IsDefined( debris ) && i < debris.size; i++ )
	{
		deb = debris[i];
		if ( !bzt_agent_is_buyable_barrier( deb ) )
		{
			continue;
		}
		pos = deb.origin;
		cost = -1;
		if ( IsDefined( deb.zombie_cost ) )
		{
			cost = deb.zombie_cost;
		}
		barriers[barriers.size] = "debris/" + Int( pos[0] ) + "/" + Int( pos[1] ) + "/" + bzt_agent_vec( pos ) +
			"/0/" + bzt_agent_int_field( cost );
	}
	bzt_agent_emit_interactable_group( seq, "barriers", barriers );
	return bzt_agent_result( true, "", "kind=interactables" );
}

bzt_agent_probe_world()
{
	ai = GetAiSpeciesArray( "axis", "all" );
	players = GetPlayers();
	total = -1;
	if ( IsDefined( level.zombie_total ) )
	{
		total = level.zombie_total;
	}
	spawns = -1;
	if ( IsDefined( level.enemy_spawns ) )
	{
		spawns = level.enemy_spawns.size;
	}
	return "map=" + bzt_agent_map_name() + ";round=" + bzt_agent_int_field( level.round_number ) + ";ai=" + ai.size +
		";zombie_total=" + total + ";enemy_spawns=" + spawns + ";players=" + players.size + ";frozen=" + bzt_agent_bool( level.bzt_ai_frozen ) +
		";t=" + GetTime() + bzt_agent_probe_blockers() + bzt_agent_probe_help_corridor( players ) + bzt_agent_probe_nacht_solo( players );
}

// Test-only independent obstruction witness for the stock Nacht HELP opening.
// The two opposing trigger origins (178,574,51) and (176,607,51) are in
// tests/fixtures/stock_map_entities.json. The verified floor/stand is z=1.
// Rays deliberately exclude characters; a hit outside the doorway slab or
// disagreement between rays is ambiguous. A clear ray is NOT a crossing.
bzt_agent_probe_help_corridor( players )
{
	if ( bzt_agent_map_name() != "nazi_zombie_prototype" || players.size != 1 )
	{
		return "";
	}
	solid = 0;
	clear = 0;
	for ( i = -1; i <= 1; i++ )
	{
		x = 177 + i * 16;
		tr = BulletTrace( ( x, 540, 45 ), ( x, 650, 45 ), false, players[0] );
		if ( !IsDefined( tr ) || !IsDefined( tr["fraction"] ) )
		{
			continue;
		}
		if ( tr["fraction"] == 1 )
		{
			clear++;
		}
		else if ( IsDefined( tr["position"] ) && tr["position"][1] >= 566 && tr["position"][1] <= 615 )
		{
			solid++;
		}
	}
	if ( solid == 3 )
	{
		return ";help_trace=solid";
	}
	if ( clear == 3 )
	{
		return ";help_trace=clear";
	}
	return ";help_trace=unknown";
}

// One server-tick sample for the observer. Reuse player/HUD fields here
// so separate F11 round trips cannot misalign the doorway and score.
bzt_agent_probe_nacht_solo( players )
{
	if ( bzt_agent_map_name() != "nazi_zombie_prototype" || players.size != 1 )
	{
		return "";
	}
	p = players[0];
	return ";solo_origin=" + bzt_agent_vec( p.origin ) + ";solo_yaw=" + Int( p.angles[1] ) +
		";solo_score=" + bzt_agent_int_field( p.score ) + ";solo_alive=" + bzt_agent_bool( IsAlive( p ) ) +
		";solo_player=" + bzt_agent_label( p ) + bzt_agent_probe_shop( p );
}

// Private transaction witnesses; never passed to the visual route policy.
bzt_agent_probe_shop( p )
{
	serial = 0;
	target = "-";
	cost = -1;
	if ( IsDefined( p.bz_shop_serial ) )
	{
		serial = p.bz_shop_serial;
		target = p.bz_shop_target;
		cost = p.bz_shop_cost;
	}
	list = p GetWeaponsList();
	names = "";
	ammo = "";
	for ( i = 0; i < list.size; i++ )
	{
		names = bzt_agent_csv_add( names, list[i] );
		total_ammo = p GetWeaponAmmoClip( list[i] ) + p GetWeaponAmmoStock( list[i] );
		ammo = bzt_agent_csv_add( ammo, list[i] + ":" + total_ammo );
	}
	primaries = p GetWeaponsListPrimaries();
	primary_names = "";
	for ( i = 0; i < primaries.size; i++ )
	{
		primary_names = bzt_agent_csv_add( primary_names, primaries[i] );
	}
	return ";solo_shop_serial=" + serial + ";solo_shop_target=" + target + ";solo_shop_cost=" + cost +
		";solo_weapons=" + bzt_agent_dash( names ) + ";solo_primaries=" + bzt_agent_dash( primary_names ) +
		";solo_equipped=" + p GetCurrentWeapon() + ";solo_ammo=" + bzt_agent_dash( ammo );
}

// Stock blocker + power state (read-only). A bought zombie_door is trigger_off'd (trigger_off = true,
// origin dropped 10000u, realOrigin kept); a bought zombie_debris trigger is deleted, so only the
// unbought ones remain. Power is the stock electricity_on level flag (Nacht has none: power=-1).
bzt_agent_probe_blockers()
{
	doors = GetEntArray( "zombie_door", "targetname" );
	open = 0;
	list = "";
	for ( i = 0; i < doors.size; i++ )
	{
		d = doors[i];
		pos = d.origin;
		is_open = IsDefined( d.trigger_off ) && d.trigger_off;
		if ( IsDefined( d.realOrigin ) )
		{
			pos = d.realOrigin;
		}
		if ( is_open )
		{
			open++;
		}
		cost = -1;
		if ( IsDefined( d.zombie_cost ) )
		{
			cost = d.zombie_cost;
		}
		kind = "door";
		if ( IsDefined( d.script_noteworthy ) && d.script_noteworthy == "electric_door" )
		{
			kind = "elec";
		}
		list = bzt_agent_csv_add( list, Int( pos[0] ) + "/" + Int( pos[1] ) + "/" + kind + "/" + bzt_agent_bool( is_open ) + "/" + bzt_agent_int_field( cost ) );
	}
	debris = GetEntArray( "zombie_debris", "targetname" );
	dlist = "";
	for ( i = 0; i < debris.size; i++ )
	{
		cost = -1;
		if ( IsDefined( debris[i].zombie_cost ) )
		{
			cost = debris[i].zombie_cost;
		}
		dlist = bzt_agent_csv_add( dlist, Int( debris[i].origin[0] ) + "/" + Int( debris[i].origin[1] ) + "/" + bzt_agent_int_field( cost ) );
	}
	power = -1;
	if ( IsDefined( level.flag ) && IsDefined( level.flag["electricity_on"] ) )
	{
		power = 0;
		if ( level.flag["electricity_on"] )
		{
			power = 1;
		}
	}
	switch_at = "-";
	sw = GetEnt( "use_power_switch", "targetname" );
	if ( IsDefined( sw ) )
	{
		switch_at = bzt_agent_vec( sw.origin );
	}
	return ";doors=" + doors.size + ";doors_open=" + open + ";door_list=" + bzt_agent_dash( list ) +
		";debris_left=" + debris.size + ";debris_list=" + bzt_agent_dash( dlist ) + ";power=" + power + ";power_switch=" + switch_at +
		bzt_agent_probe_map_blockers();
}

// Per-map extras (#128): Shi No Numa double doors still closed (a bought one deletes its trigger)
// and the Verruckt switch flag (-1 = this map has no such switch).
bzt_agent_probe_map_blockers()
{
	doors = GetEntArray( "zombie_double_door", "targetname" );
	list = "";
	for ( i = 0; i < doors.size; i++ )
	{
		cost = -1;
		if ( IsDefined( doors[i].zombie_cost ) )
		{
			cost = doors[i].zombie_cost;
		}
		list = bzt_agent_csv_add( list, Int( doors[i].origin[0] ) + "/" + Int( doors[i].origin[1] ) + "/" + bzt_agent_int_field( cost ) );
	}
	used = -1;
	if ( IsDefined( level.flag ) && IsDefined( level.flag["electric_switch_used"] ) )
	{
		used = 0;
		if ( level.flag["electric_switch_used"] )
		{
			used = 1;
		}
	}
	return ";ddoors_left=" + doors.size + ";ddoor_list=" + bzt_agent_dash( list ) + ";switch_used=" + used;
}

// ---------------------------------------------------------------------------
// Trace (read-only per-tick sampler)
// ---------------------------------------------------------------------------

bzt_agent_trace( seq, toks, p )
{
	if ( toks.size < 3 )
	{
		return bzt_agent_result( false, "usage_trace_kind_ticks", "" );
	}
	trace_kind = ToLower( toks[1] );
	ticks = Int( toks[2] );
	if ( ticks < 1 || ticks > 80 )
	{
		return bzt_agent_result( false, "trace_ticks_1_80", "" );
	}
	if ( !IsDefined( p ) )
	{
		return bzt_agent_result( false, "no_player", "" );
	}
	if ( trace_kind == "weapon" )
	{
		level thread bzt_agent_trace_weapon( p, seq, ticks );
		return bzt_agent_result( true, "", "trace=weapon;ticks=" + ticks );
	}
	if ( trace_kind == "melee" )
	{
		level thread bzt_agent_trace_melee( p, seq, ticks );
		return bzt_agent_result( true, "", "trace=melee;ticks=" + ticks );
	}
	if ( trace_kind == "origin" )
	{
		level thread bzt_agent_trace_origin( p, seq, ticks );
		return bzt_agent_result( true, "", "trace=origin;ticks=" + ticks );
	}
	if ( trace_kind == "titan" )
	{
		level thread bzt_agent_trace_titan( p, seq, ticks );
		return bzt_agent_result( true, "", "trace=titan;ticks=" + ticks );
	}
	if ( trace_kind == "vend" )
	{
		level thread bzt_agent_trace_vend( seq, ticks );
		return bzt_agent_result( true, "", "trace=vend;ticks=" + ticks );
	}
	if ( trace_kind == "spine" )
	{
		level thread bzt_agent_trace_spine( seq );
		return bzt_agent_result( true, "", "trace=spine;ticks=" + ticks );
	}
	return bzt_agent_result( false, "unknown_trace", "kind=" + trace_kind );
}

// Record actual poses over the switch / purchase, even while the host is capturing the drink.
// Distance between unit facing vectors runs from 0 (bottles) to 2 (power plate), across yaw wrap.
bzt_agent_trace_vend( seq, ticks )
{
	level endon( "end_game" );
	rows = [];
	if ( IsDefined( level.gauntlet_rl_machines ) )
	{
		for ( i = 0; i < level.gauntlet_rl_machines.size; i++ )
		{
			machine = level.gauntlet_rl_machines[i];
			row = SpawnStruct();
			row.rack = machine.rack;
			row.spot = machine.spot_id;
			row.front = AnglesToForward( ( 0, machine.yaw, 0 ) );
			row.turns = 0;
			row.peak = 0;
			row.moving = 0;
			rows[rows.size] = row;
		}
	}
	for ( t = 0; t < ticks; t++ )
	{
		wait( 0.05 );
		for ( i = 0; i < rows.size; i++ )
		{
			row = rows[i];
			if ( !IsDefined( row.rack ) )
			{
				continue;
			}
			row.facing = Int( 100 * Distance( AnglesToForward( row.rack.angles ), row.front ) + 0.5 );
			if ( t == 0 )
			{
				row.start = row.facing;
			}
			if ( row.facing > 20 && row.facing < 190 )
			{
				row.turns++;
			}
			row.travel = Int( 10 * Distance( row.rack.origin, row.rack.bz_home ) + 0.5 );
			if ( row.travel > row.peak )
			{
				row.peak = row.travel;
			}
			if ( row.travel > 10 )
			{
				row.moving++;
			}
		}
	}
	out = "seq=" + seq + ";kind=vend;ticks=" + ticks;
	for ( i = 0; i < rows.size; i++ )
	{
		row = rows[i];
		if ( IsDefined( row.rack ) )
		{
			out += ";" + row.spot + "=" + row.start + "," + row.facing + "," + row.turns + "," + row.peak + "," + row.moving + "," + row.travel;
		}
	}
	bzt_agent_emit( "TRACE", out );
}

// Read the applied multiplier and the actual visible status label (either HUD lane).
bzt_agent_titan_dmg_pct( p )
{
	if ( IsDefined( p.bz_titan_dmg_mult ) )
	{
		return Int( p.bz_titan_dmg_mult * 100 );
	}
	return 100;
}

bzt_agent_titan_hud( p )
{
	if ( IsDefined( p.bz_class_hud ) && p.bz_class_hud.alpha > 0 && IsDefined( p.bz_class_hud_text ) && IsSubStr( p.bz_class_hud_text, "2X DMG" ) )
	{
		return 1;
	}
	if ( IsDefined( p.bz_perks_hud ) && p.bz_perks_hud.alpha > 0 && IsDefined( p.bz_perks_hud_text ) && IsSubStr( p.bz_perks_hud_text, "2X DMG" ) )
	{
		return 1;
	}
	return 0;
}

// Sample once each server tick. Compare the actual engine stance to the combat and HUD state.
bzt_agent_trace_titan( p, seq, ticks )
{
	level endon( "end_game" );
	samples = "";
	for ( i = 0; i < ticks; i++ )
	{
		if ( !IsDefined( p ) )
		{
			break;
		}
		stance = p GetStance();
		sample = stance + ":" + bzt_agent_titan_dmg_pct( p ) + ":" + bzt_agent_titan_hud( p );
		samples = bzt_agent_csv_add( samples, sample );
		wait( 0.05 );
	}
	bzt_agent_emit( "TRACE", "seq=" + seq + ";kind=titan;ticks=" + ticks + ";samples=" + samples );
}

// Count native melee and scripted swing ticks during real input. Read-only, no trigger calls.
bzt_agent_trace_melee( p, seq, ticks )
{
	level endon( "end_game" );
	pressed = 0;
	native = 0;
	boom = 0;
	club = 0;
	for ( i = 0; i < ticks; i++ )
	{
		if ( !IsDefined( p ) )
		{
			break;
		}
		if ( p MeleeButtonPressed() )
		{
			pressed++;
		}
		if ( p IsMeleeing() )
		{
			native++;
		}
		if ( IsDefined( p.bz_boomerang_throwing ) && p.bz_boomerang_throwing )
		{
			boom++;
		}
		if ( IsDefined( p.bz_war_club_swinging ) && p.bz_war_club_swinging )
		{
			club++;
		}
		wait( 0.05 );
	}
	bzt_agent_emit( "TRACE", "seq=" + seq + ";kind=melee;ticks=" + ticks + ";pressed=" + pressed +
		";native=" + native + ";boom=" + boom + ";club=" + club );
}

// Run-length weapon timeline: runs=<weapon>@<first tick>+<ticks>,...; swaps = run count - 1.
bzt_agent_trace_weapon( p, seq, ticks )
{
	level endon( "end_game" );
	runs = "";
	run_weap = "";
	run_start = 0;
	run_count = 0;
	swing_ticks = 0;
	t0 = GetTime();
	for ( i = 0; i < ticks; i++ )
	{
		if ( !IsDefined( p ) )
		{
			break;
		}
		w = p GetCurrentWeapon();
		if ( !IsDefined( w ) || w == "" )
		{
			w = "none";
		}
		if ( IsDefined( p.bz_war_club_swinging ) && p.bz_war_club_swinging )
		{
			swing_ticks++;
		}
		if ( run_count == 0 || w != run_weap )
		{
			if ( run_count > 0 )
			{
				runs = bzt_agent_csv_add( runs, run_weap + "@" + run_start + "+" + ( i - run_start ) );
			}
			// Read-only transition beacon: lets real input land inside short weapon windows
			// instead of guessing from wall-clock sleeps on a busy headless rig (#237).
			bzt_agent_emit( "WEAPON_CHANGE", "seq=" + seq + ";weapon=" + w + ";tick=" + i );
			run_weap = w;
			run_start = i;
			run_count++;
		}
		wait( 0.05 );
	}
	if ( run_count > 0 )
	{
		runs = bzt_agent_csv_add( runs, run_weap + "@" + run_start + "+" + ( ticks - run_start ) );
	}
	bzt_agent_emit( "TRACE", "seq=" + seq + ";kind=weapon;ticks=" + ticks + ";t0=" + t0 + ";t1=" + GetTime() +
		";swaps=" + ( run_count - 1 ) + ";swing_ticks=" + swing_ticks + ";runs=" + bzt_agent_dash( runs ) );
}

// Where j_spine4 sits on each Companion (#117, what the ADR-0007 rig model must be authored against):
// s<i>=<model>/<entity yaw>/<tag offset from the entity>/<tag pitch,yaw,roll>. Runs on its own thread
// because a body without the tag is a script error, which must not end the agent's poll loop.
bzt_agent_trace_spine( seq )
{
	// The reader looks for TRACE after the ACK, which goes out when this thread first waits.
	wait( 0.05 );
	out = "seq=" + seq + ";kind=spine";
	if ( IsDefined( level.bz_companions ) )
	{
		for ( i = 0; i < level.bz_companions.size && i < 4; i++ )
		{
			c = level.bz_companions[i];
			out = out + ";s" + i + "=" + c.model + "/" + Int( c.angles[1] ) + "/" +
				bzt_agent_vec( c GetTagOrigin( "j_spine4" ) - c.origin ) + "/" + bzt_agent_vec( c GetTagAngles( "j_spine4" ) );
		}
	}
	bzt_agent_emit( "TRACE", out );
}

// Vertical profile: z0 (first tick), zmax/zmax_tick, zmin, airborne ticks, first/last airborne tick.
bzt_agent_trace_origin( p, seq, ticks )
{
	level endon( "end_game" );
	z0 = 0;
	zmax = 0;
	zmax_tick = 0;
	zmin = 0;
	air = 0;
	air_first = -1;
	air_last = -1;
	xy = "-";
	fast = 0;
	prev = undefined;
	prof = "";
	acc = 0.0;
	cnt = 0;
	air_acc = 0.0;
	air_cnt = 0;
	air_landed = false;
	air_prof = "";
	stand_up = -1;
	prev_stance = undefined;
	t0 = GetTime();
	for ( i = 0; i < ticks; i++ )
	{
		if ( !IsDefined( p ) )
		{
			break;
		}
		step = -1.0;
		// Sprint ticks: flat speed over 240 u/s (walk 190, sprint 285). A teleport tick (over 800 u/s) is not one.
		flat = ( p.origin[0], p.origin[1], 0 );
		if ( IsDefined( prev ) )
		{
			step = Distance( prev, flat );
			if ( step >= 12.0 && step < 40.0 )
			{
				fast++;
			}
			if ( step < 40.0 )
			{
				acc = acc + step;
				cnt++;
			}
		}
		prev = flat;
		// Speed profile: mean flat speed (u/s) of each 10-tick slice, teleport ticks left out.
		if ( ( i % 10 ) == 9 )
		{
			slice = 0;
			if ( cnt > 0 )
			{
				slice = Int( ( acc / cnt ) * 20.0 );
			}
			if ( prof != "" )
			{
				prof = prof + ",";
			}
			prof = prof + slice;
			acc = 0.0;
			cnt = 0;
		}
		z = Int( p.origin[2] );
		if ( i == 0 )
		{
			z0 = z;
			zmax = z;
			zmin = z;
			xy = Int( p.origin[0] ) + "," + Int( p.origin[1] );
		}
		if ( z > zmax )
		{
			zmax = z;
			zmax_tick = i;
			xy = Int( p.origin[0] ) + "," + Int( p.origin[1] );
		}
		if ( z < zmin )
		{
			zmin = z;
		}
		if ( !( p IsOnGround() ) )
		{
			air++;
			if ( air_first < 0 )
			{
				air_first = i;
			}
			air_last = i;
			// Flat speed in the first flight (#391): the move into each of its airborne samples, teleport
			// ticks left out. Later airborne ticks (a ledge, a wall scrape) do not count.
			if ( !air_landed && step >= 0.0 && step < 40.0 )
			{
				air_acc = air_acc + step;
				air_cnt++;
				if ( air_prof != "" )
				{
					air_prof = air_prof + ",";
				}
				air_prof = air_prof + Int( step * 20.0 );
			}
		}
		else if ( air_first >= 0 )
		{
			air_landed = true;
		}
		// First crouch -> stand sample (#391): when the engine stood a crouched player up (on Jump).
		stance = p GetStance();
		if ( stand_up < 0 && IsDefined( prev_stance ) && prev_stance != "stand" && stance == "stand" )
		{
			stand_up = i;
		}
		prev_stance = stance;
		wait( 0.05 );
	}
	air_speed = 0;
	if ( air_cnt > 0 )
	{
		air_speed = Int( ( air_acc / air_cnt ) * 20.0 );
	}
	bzt_agent_emit( "TRACE", "seq=" + seq + ";kind=origin;ticks=" + ticks + ";t0=" + t0 + ";t1=" + GetTime() +
		";z0=" + z0 + ";zmax=" + zmax + ";zmax_tick=" + zmax_tick + ";zmin=" + zmin + ";apex_xy=" + xy +
		";air_ticks=" + air + ";air_first=" + air_first + ";air_last=" + air_last + ";fast_ticks=" + fast + ";speed_prof=" + prof + ";air_speed=" + air_speed + ";stand_up=" + stand_up + ";air_prof=" + air_prof );
}

bzt_agent_probe_player( p )
{
	if ( !IsDefined( p ) )
	{
		return "defined=0";
	}
	downed = IsDefined( p.revivetrigger ) || ( IsDefined( p.is_in_laststand ) && p.is_in_laststand );
	view = p GetPlayerAngles();
	return "player=" + bzt_agent_label( p ) + ";origin=" + bzt_agent_vec( p.origin ) + ";yaw=" + Int( p.angles[1] ) +
		";eye=" + bzt_agent_vec( p GetEye() ) + ";pitch=" + Int( view[0] ) +
		";pose_t_ms=" + GetTime() + ";view_pitch_cdeg=" + Int( view[0] * 100 ) + ";view_yaw_cdeg=" + Int( view[1] * 100 ) +
		";health=" + p.health + ";maxhealth=" + p.maxhealth + ";score=" + bzt_agent_int_field( p.score ) +
		";alive=" + bzt_agent_bool( IsAlive( p ) ) + ";downed=" + bzt_agent_bool( downed ) +
		";playing=" + bzt_agent_bool( IsDefined( p.sessionstate ) && p.sessionstate == "playing" && !( IsDefined( p.is_zombie ) && p.is_zombie ) ) +
		";spectator=" + bzt_agent_bool( IsDefined( p.sessionstate ) && p.sessionstate == "spectator" ) +
		";revivetrigger=" + bzt_agent_bool( IsDefined( p.revivetrigger ) ) +
		";ghost=" + bzt_agent_bool( IsDefined( p.bz_assassin_ghosting ) && p.bz_assassin_ghosting );
}

bzt_agent_probe_ai()
{
	ai = GetAiSpeciesArray( "axis", "all" );
	dogs = GetAiSpeciesArray( "axis", "dog" );
	out = "count=" + ai.size + ";dogs=" + dogs.size + ";frozen=" + bzt_agent_bool( level.bzt_ai_frozen );
	dog = bzt_agent_first_live_dog();
	if ( IsDefined( dog ) )
	{
		out = out + ";dog=" + bzt_agent_vec( dog.origin ) + "/" + Int( dog.angles[1] );
	}
	listed = 0;
	for ( i = 0; i < ai.size && listed < 4; i++ )
	{
		z = ai[i];
		if ( IsDefined( z ) && IsAlive( z ) )
		{
			out = out + ";z" + listed + "=" + bzt_agent_vec( z.origin ) + "/" + z.health;
			if ( listed == 0 )
			{
				out += ";rate=" + bzt_agent_move_rate( z ) + ";base_rate=" + bzt_agent_base_rate( z );
			}
			listed++;
		}
	}
	if ( IsDefined( level.bzt_arranged_zombies ) )
	{
		out = out + bzt_agent_probe_arranged_zombie( "walker" ) + bzt_agent_probe_arranged_zombie( "crawler" );
		for ( i = 0; i < 5; i++ )
		{
			slot = "target" + i;
			z = level.bzt_arranged_zombies[slot];
			if ( IsDefined( z ) && IsAlive( z ) )
			{
				out = out + ";" + slot + "=" + bzt_agent_vec( z.origin ) + "/" + Int( z.health ) + "/" + bzt_agent_int_field( z.bz_knockback_seq );
			}
			else
			{
				out = out + ";" + slot + "=-";
			}
		}
	}
	return out;
}

// count=<live Zombie Variants>;id;animname;health;maxhealth;move;run;legs;hunting (inside, past the
// stock entrance: ignoreall cleared);origin, plus the round state the
// Pack Leader holds (round, zombie_total, dog_round, dogs, ai_meleeRange), live Power-up drops and its
// HUD (hud shown, bar_w fill width). #360 adds every live variant (variants=id/health/origin|...), the Elite
// HUD lines (elite_hud=slot:text|...), the live stock zombies and the round's Power-up drop count.
bzt_agent_probe_variant()
{
	ai = GetAiSpeciesArray( "axis", "all" );
	count = 0;
	z = undefined;
	for ( i = 0; i < ai.size; i++ )
	{
		if ( IsDefined( ai[i] ) && IsAlive( ai[i] ) && IsDefined( ai[i].bz_variant_id ) )
		{
			count++;
			if ( !IsDefined( z ) )
			{
				z = ai[i];
			}
		}
	}
	total = -1;
	if ( IsDefined( level.zombie_total ) )
	{
		total = level.zombie_total;
	}
	dog_round = IsDefined( level.flag ) && IsDefined( level.flag["dog_round"] ) && level.flag["dog_round"];
	out = "count=" + count + ";round=" + bzt_agent_int_field( level.round_number ) + ";zombie_total=" + total +
		";dog_round=" + bzt_agent_bool( dog_round ) + ";dogs=" + GetAiSpeciesArray( "axis", "dog" ).size +
		";dogs_ready=" + bzt_agent_ready_dogs() +
		";melee_range=" + GetDvar( "ai_meleeRange" ) + ";drops=" + bzt_agent_probe_powerup_drops() + ";t=" + GetTime() +
		";hud=" + bzt_agent_bool( IsDefined( level.bz_variants_hud ) ) + ";bar_w=" + bzt_agent_variant_bar_w() +
		";variants=" + bzt_agent_variant_list( ai ) + ";elite_hud=" + bzt_agent_elite_hud() +
		";elite_line=" + bzt_agent_elite_line() + ";zombies=" + bzt_agent_stock_zombies( ai ) + ";round_drops=" + bzt_agent_int_field( level.powerup_drop_count );
	if ( !IsDefined( z ) )
	{
		return out;
	}
	run = "-";
	if ( IsDefined( z.bz_variant_run_n ) )
	{
		run = "run" + z.bz_variant_run_n;
	}
	move = "-";
	if ( IsDefined( z.zombie_move_speed ) )
	{
		move = z.zombie_move_speed;
	}
	return out + ";id=" + z.bz_variant_id + ";animname=" + z.animname + ";health=" + z.health + ";maxhealth=" + z.maxhealth +
		";move=" + move + ";run=" + run + ";legs=" + bzt_agent_bool( !IsDefined( z.has_legs ) || z.has_legs ) +
		";hunting=" + bzt_agent_bool( IsDefined( z.ignoreall ) && !z.ignoreall ) +
		";stall_ms=" + bzt_agent_age_ms( z.bz_variant_progress_ms ) + ";tick_ms=" + bzt_agent_age_ms( z.bz_variant_ticks ) +
		";origin=" + bzt_agent_vec( z.origin ) + ";rate=" + bzt_agent_move_rate( z ) + ";base_rate=" + bzt_agent_base_rate( z ) +
		";cryo=" + bzt_agent_bool( IsDefined( z.bz_is_frozen ) && z.bz_is_frozen && IsDefined( z.bz_cryo_frozen_until ) && GetTime() < z.bz_cryo_frozen_until ) +
		";sprint_anim=" + bzt_agent_bool( bzt_agent_has_sprint_anim( z ) );
}

// #360: the actor's run animation is one of its stock sprints (stock sets a sprint without zombie_move_speed).
// Verruckt and Der Riese define sprint4 (#361).
bzt_agent_has_sprint_anim( z )
{
	if ( !IsDefined( z.run_combatanim ) || !IsDefined( z.animname ) || !IsDefined( level.scr_anim ) || !IsDefined( level.scr_anim[z.animname] ) )
	{
		return false;
	}
	for ( i = 1; i <= 4; i++ )
	{
		sprint = level.scr_anim[z.animname]["sprint" + i];
		if ( IsDefined( sprint ) && z.run_combatanim == sprint )
		{
			return true;
		}
	}
	return false;
}

// #360: every live Zombie Variant as id/health/x,y,z, "|"-separated ("-" for none).
bzt_agent_variant_list( ai )
{
	out = "";
	for ( i = 0; i < ai.size; i++ )
	{
		z = ai[i];
		if ( !IsDefined( z ) || !IsAlive( z ) || !IsDefined( z.bz_variant_id ) )
		{
			continue;
		}
		if ( out != "" )
		{
			out = out + "|";
		}
		out = out + z.bz_variant_id + "/" + z.health + "/" + bzt_agent_vec( z.origin );
	}
	if ( out == "" )
	{
		return "-";
	}
	return out;
}

// #360: the Elites on the HUD line, as slot:text, "|"-separated ("-" for none).
bzt_agent_elite_hud()
{
	out = "";
	if ( IsDefined( level.bz_variants_elite_hud ) )
	{
		for ( i = 0; i < 4; i++ )
		{
			rec = level.bz_variants_elite_hud[i];
			if ( !IsDefined( rec ) || !IsDefined( rec.hud ) )
			{
				continue;
			}
			if ( out != "" )
			{
				out = out + "|";
			}
			out = out + i + ":" + rec.v.callout;
		}
	}
	if ( out == "" )
	{
		return "-";
	}
	return out;
}

// #407: the one Elite line as drawn, without its colour codes ("-" for none).
bzt_agent_elite_line()
{
	if ( !IsDefined( level.bz_variants_elite_line_hud ) || !IsDefined( level.bz_variants_elite_line_plain ) )
	{
		return "-";
	}
	return level.bz_variants_elite_line_plain;
}

// Live stock zombies other than Zombie Variants and Hellhounds.
bzt_agent_stock_zombies( ai )
{
	count = 0;
	for ( i = 0; i < ai.size; i++ )
	{
		if ( IsDefined( ai[i] ) && IsAlive( ai[i] ) && !IsDefined( ai[i].bz_variant_id ) &&
			( !IsDefined( ai[i].animname ) || ai[i].animname != "zombie_dog" ) )
		{
			count++;
		}
	}
	return count;
}

// The actor's moveplaybackrate (#270: the Cryo Cannon slows a Zombie Variant instead of freezing it).
bzt_agent_move_rate( z )
{
	if ( !IsDefined( z.moveplaybackrate ) )
	{
		return "-";
	}
	return z.moveplaybackrate;
}

// #362: the mod's composed base rate (bz_base_moveplaybackrate) every slow scales from, "-" when unset.
bzt_agent_base_rate( z )
{
	if ( !IsDefined( z.bz_base_moveplaybackrate ) )
	{
		return "-";
	}
	return z.bz_base_moveplaybackrate;
}

// The Pack Leader health bar's fill width (#269), or -1 with no variant HUD.
bzt_agent_variant_bar_w()
{
	if ( !IsDefined( level.bz_variants_hud ) || !IsDefined( level.bz_variants_hud.w ) )
	{
		return -1;
	}
	return level.bz_variants_hud.w;
}

// Comma list of live stock Power-up drops by name ("-" for none).
bzt_agent_age_ms( t )
{
	if ( !IsDefined( t ) )
	{
		return -1;
	}
	return GetTime() - t;
}

bzt_agent_probe_powerup_drops()
{
	ents = GetEntArray( "script_model", "classname" );
	out = "";
	for ( i = 0; i < ents.size; i++ )
	{
		if ( IsDefined( ents[i] ) && IsDefined( ents[i].powerup_name ) )
		{
			if ( out != "" )
			{
				out = out + ",";
			}
			out = out + ents[i].powerup_name;
		}
	}
	if ( out == "" )
	{
		return "-";
	}
	return out;
}

bzt_agent_probe_arranged_zombie( slot )
{
	z = level.bzt_arranged_zombies[slot];
	if ( !IsDefined( z ) || !IsAlive( z ) )
	{
		return ";" + slot + "=-";
	}
	return ";" + slot + "=" + bzt_agent_vec( z.origin ) + "/" + z.health + "/" + bzt_agent_bool( IsDefined( z.has_legs ) && !z.has_legs );
}

// count=<n>;c<i>=<id>/<origin>/<yaw>/<model>/<down>/<health>, in hire order.
bzt_agent_probe_companions( player )
{
	if ( !IsDefined( level.bz_companions ) )
	{
		return "count=0";
	}
	out = "count=" + level.bz_companions.size;
	for ( i = 0; i < level.bz_companions.size && i < 4; i++ )
	{
		c = level.bz_companions[i];
		out = out + ";c" + i + "=" + c.bz_companion_id + "/" + bzt_agent_vec( c.origin ) + "/" + Int( c.angles[1] ) + "/" +
			c.model + "/" + bzt_agent_bool( c.bz_down ) + "/" + bzt_agent_int_field( c.bz_health );
		if ( IsDefined( c.bz_leg_name ) )
		{
			out += ";legs" + i + "=" + c.bz_leg_name;
			if ( !c.bz_down )
			{
				out += ";head" + i + "=" + bzt_agent_vec( c GetTagAngles( "j_head" ) );
				out += ";spine" + i + "=" + bzt_agent_vec( c GetTagAngles( "j_spine4" ) );
			}
			if ( IsDefined( c.bz_look_kind ) )
			{
				out += ";look" + i + "=" + c.bz_look_kind;
			}
		}
		if ( IsDefined( player ) )
		{
			out = out + ";shots" + i + "=" + bzt_agent_int_field( c.bz_shots ) + ";hits" + i + "=" + bzt_agent_int_field( c.bz_bullet_hits );
		}
	}
	if ( IsDefined( player ) )
	{
		order = "fire_at_will";
		if ( IsDefined( player.bz_companion_order ) )
		{
			order = player.bz_companion_order;
		}
		prompt = "";
		if ( IsDefined( player.bz_companion_prompt ) && player.bz_companion_prompt.alpha > 0 )
		{
			prompt = player.bz_companion_prompt_text;
		}
		out = out + ";order=" + order + ";prompt=" + prompt;
		if ( IsDefined( player.bz_companion_hud_text ) )
		{
			out = out + ";squad=" + player.bz_companion_hud_text;
		}
		if ( IsDefined( player.bz_companion_order_text ) )
		{
			out = out + ";order_hud=" + player.bz_companion_order_text;
		}
	}
	return out;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

bzt_agent_emit( kind, payload )
{
	line = "BZT|" + kind + "|" + payload;
	if ( GetDvar( "bzt_event" ) == "" )
	{
		SetDvar( "bzt_event", "INIT" );
	}
	if ( GetDvar( "bzt_event" ) == line )
	{
		SetDvar( "bzt_event", "RESET" );
	}
	SetDvar( "bzt_event", line );
}

bzt_agent_host()
{
	players = GetPlayers();
	if ( !IsDefined( players ) || players.size < 1 )
	{
		return undefined;
	}
	return players[0];
}

bzt_agent_map_name()
{
	if ( IsDefined( level.script ) )
	{
		return level.script;
	}
	return GetDvar( "mapname" );
}

bzt_agent_label( p )
{
	if ( IsDefined( p.playername ) )
	{
		return p.playername;
	}
	return "p0";
}

bzt_agent_bool( v )
{
	if ( IsDefined( v ) && v )
	{
		return "1";
	}
	return "0";
}

bzt_agent_int_field( v )
{
	if ( !IsDefined( v ) )
	{
		return "-1";
	}
	return "" + Int( v );
}

bzt_agent_vec( v )
{
	return Int( v[0] ) + "," + Int( v[1] ) + "," + Int( v[2] );
}

bzt_agent_csv_add( csv, item )
{
	if ( csv == "" )
	{
		return item;
	}
	return csv + "," + item;
}

bzt_agent_dash( csv )
{
	if ( csv == "" )
	{
		return "-";
	}
	return csv;
}

bzt_agent_true_keys( arr )
{
	if ( !IsDefined( arr ) )
	{
		return "-";
	}
	keys = GetArrayKeys( arr );
	out = "";
	for ( i = 0; i < keys.size; i++ )
	{
		if ( IsDefined( arr[keys[i]] ) && arr[keys[i]] )
		{
			out = bzt_agent_csv_add( out, keys[i] );
		}
	}
	return bzt_agent_dash( out );
}

// Never a Zombie Variant (#270): re-using the Pack Leader as an arranged zombie would move it and reset its health.
bzt_agent_first_live_zombie()
{
	ai = GetAiSpeciesArray( "axis", "all" );
	for ( i = 0; i < ai.size; i++ )
	{
		if ( IsDefined( ai[i] ) && IsAlive( ai[i] ) && !IsDefined( ai[i].bz_variant_id ) )
		{
			return ai[i];
		}
	}
	return undefined;
}

// Prefers a Hellhound past its stock spawn: stock dog_spawn_fx() keeps running after the dog dies and
// sets up a removed corpse (a stock script runtime error) if one is killed inside that window.
bzt_agent_first_live_dog()
{
	dogs = GetAiSpeciesArray( "axis", "dog" );
	first = undefined;
	for ( i = 0; i < dogs.size; i++ )
	{
		if ( IsDefined( dogs[i] ) && IsAlive( dogs[i] ) )
		{
			if ( !bzt_agent_dog_spawning( dogs[i] ) )
			{
				return dogs[i];
			}
			if ( !IsDefined( first ) )
			{
				first = dogs[i];
			}
		}
	}
	return first;
}

bzt_agent_dog_spawning( dog )
{
	return IsDefined( dog.bz_spawning_dog ) && dog.bz_spawning_dog;
}

bzt_agent_ready_dogs()
{
	dogs = GetAiSpeciesArray( "axis", "dog" );
	count = 0;
	for ( i = 0; i < dogs.size; i++ )
	{
		if ( IsDefined( dogs[i] ) && IsAlive( dogs[i] ) && !bzt_agent_dog_spawning( dogs[i] ) )
		{
			count++;
		}
	}
	return count;
}

bzt_agent_nearest_live_zombie( origin )
{
	ai = GetAiSpeciesArray( "axis", "all" );
	best = undefined;
	best_d = 0;
	for ( i = 0; i < ai.size; i++ )
	{
		z = ai[i];
		if ( !IsDefined( z ) || !IsAlive( z ) )
		{
			continue;
		}
		d = Distance( origin, z.origin );
		if ( !IsDefined( best ) || d < best_d )
		{
			best = z;
			best_d = d;
		}
	}
	return best;
}


// #250: private read-only Solo QA observation. No mutation of gameplay state.
bzt_agent_combat_sample( seq, p )
{
	if ( !IsAlive( p ) || IsDefined( p.revivetrigger ) || ( IsDefined( p.is_in_laststand ) && p.is_in_laststand ) )
	{
		return bzt_agent_result( false, "combat_player_unavailable", "" );
	}
	if ( !IsDefined( p.bzt_combat_watch ) )
	{
		p.bzt_combat_watch = true;
		p.bzt_combat_shot_number = 0;
		p thread bzt_agent_combat_shots();
		p thread bzt_agent_combat_reloads();
	}
	weapon = p GetCurrentWeapon();
	clip = -1;
	stock = -1;
	primaries = p GetWeaponsListPrimaries();
	for ( i = 0; i < primaries.size; i++ )
	{
		if ( primaries[i] == weapon )
		{
			clip = p GetWeaponAmmoClip( weapon );
			stock = p GetWeaponAmmoStock( weapon );
		}
	}
	t = GetTime();
	eye = p GetEye();
	view = p GetPlayerAngles();
	// Keep health and revive history out of the controller's targeting data.
	// Emit only changes, including saves that restore health between probes.
	vitals = ";health=" + bzt_agent_int_field( p.health ) +
		";solo_charges=" + bzt_agent_int_field( p.bz_extra_solo_revives ) +
		";last_qr_ms=" + bzt_agent_int_field( p.bz_last_qr_revive_ms );
	if ( !IsDefined( p.bzt_combat_vitals ) || p.bzt_combat_vitals != vitals )
	{
		bzt_agent_emit( "COMBAT_VITALS", "t=" + t + vitals );
		p.bzt_combat_vitals = vitals;
	}
	ai = GetAiSpeciesArray( "axis", "all" );
	best_z = [];
	best_pos = [];
	best_d2 = [];
	count = 0;
	if ( IsDefined( p.bzt_combat_last_targets ) )
	{
		p.bzt_combat_prior_targets = p.bzt_combat_last_targets;
		p.bzt_combat_prior_t = p.bzt_combat_last_t;
	}
	p.bzt_combat_last_targets = [];
	p.bzt_combat_last_t = t;
	for ( i = 0; i < ai.size; i++ )
	{
		z = ai[i];
		if ( !IsDefined( z ) || !IsAlive( z ) )
		{
			continue;
		}
		target = z GetTagOrigin( "j_spine4" );
		if ( !SightTracePassed( eye, target, false, p ) )
		{
			continue;
		}
		d2 = DistanceSquared( eye, target );
		if ( count == 8 && d2 >= best_d2[7] )
		{
			continue;
		}
		pos = count;
		if ( count < 8 )
		{
			count++;
		}
		else
		{
			pos = 7;
		}
		while ( pos > 0 && d2 < best_d2[pos - 1] )
		{
			best_z[pos] = best_z[pos - 1];
			best_pos[pos] = best_pos[pos - 1];
			best_d2[pos] = best_d2[pos - 1];
			pos--;
		}
		best_z[pos] = z;
		best_pos[pos] = target;
		best_d2[pos] = d2;
	}
	for ( i = 0; i < count; i++ )
	{
		bzt_agent_emit( "PROBE", "seq=" + seq + ";kind=combat_target;t=" + t +
			";id=" + ( best_z[i] GetEntityNumber() ) + ";target=" + bzt_agent_vec( best_pos[i] ) + ";visible=1" );
		p.bzt_combat_last_targets[i] = best_z[i];
	}
	bzt_agent_emit( "PROBE", "seq=" + seq + ";kind=combat_sample;version=3;t=" + t +
		";solo=1;alive=1;eye=" + bzt_agent_vec( eye ) + ";yaw_cdeg=" + Int( view[1] * 100 ) +
		";pitch_cdeg=" + Int( view[0] * 100 ) + ";weapon=" + weapon + ";clip=" + clip +
		";stock=" + stock + ";count=" + count + ";combat_busy=" + Int( p IsSwitchingWeapons() || p IsMeleeing() || p IsFiring() ) );
	return bzt_agent_result( true, "", "kind=combat_sample" );
}

bzt_agent_combat_shots()
{
	self endon( "disconnect" );
	level endon( "end_game" );
	for ( ;; )
	{
		self waittill( "weapon_fired" );
		// Capture the native notification tick, never the earlier polling
		// sample. Quantize positions to hundredths of a game unit.
		t = GetTime();
		self.bzt_combat_shot_number++;
		shot = self.bzt_combat_shot_number;
		eye = self GetEye();
		view = self GetPlayerAngles();
		bzt_agent_emit( "COMBAT_SHOT", "t=" + t + ";shot=" + shot +
			";weapon=" + ( self GetCurrentWeapon() ) + ";eye_cu=" + bzt_agent_combat_vec_cu( eye ) +
			";yaw_cdeg=" + Int( view[1] * 100 ) + ";pitch_cdeg=" + Int( view[0] * 100 ) );
		// At most the entities from the most recent accepted sample.
		// This is private post-hoc evidence and never a combat input.
		// A notification can follow an intervening poll. Preserve the last
		// two bounded, recent lists only for this offline evidence hook.
		seen = [];
		if ( IsDefined( self.bzt_combat_last_targets ) && t - self.bzt_combat_last_t <= 150 )
		{
			seen = self bzt_agent_combat_shot_targets( self.bzt_combat_last_targets, seen, shot, t );
		}
		if ( IsDefined( self.bzt_combat_prior_targets ) && t - self.bzt_combat_prior_t <= 150 )
		{
			self bzt_agent_combat_shot_targets( self.bzt_combat_prior_targets, seen, shot, t );
		}
	}
}

bzt_agent_combat_shot_targets( targets, seen, shot, t )
{
	for ( i = 0; i < targets.size && i < 8; i++ )
	{
		z = targets[i];
		if ( !IsDefined( z ) )
		{
			continue;
		}
		id = z GetEntityNumber();
		duplicate = false;
		for ( j = 0; j < seen.size; j++ )
		{
			if ( seen[j] == id )
			{
				duplicate = true;
			}
		}
		if ( duplicate )
		{
			continue;
		}
		seen[seen.size] = id;
		target = z GetTagOrigin( "j_spine4" );
		bzt_agent_emit( "COMBAT_SHOT_TARGET", "t=" + t + ";shot=" + shot +
			";id=" + id + ";target_cu=" + bzt_agent_combat_vec_cu( target ) + ";alive=" + Int( IsAlive( z ) ) );
	}
	return seen;
}

bzt_agent_combat_vec_cu( value )
{
	return Int( value[0] * 100 ) + "," + Int( value[1] * 100 ) + "," + Int( value[2] * 100 );
}

// The retail engine exposes reload_start, not a reload-complete/ready
// query. Do not label an ammo transfer as the end of the animation.
bzt_agent_combat_reloads()
{
	self endon( "disconnect" );
	level endon( "end_game" );
	for ( ;; )
	{
		self waittill( "reload_start" );
		bzt_agent_emit( "COMBAT_RELOAD_START", "t=" + GetTime() + ";weapon=" + ( self GetCurrentWeapon() ) );
	}
}

// Test-profile staged stock scoring calls this only after the ordinary award.
bzt_agent_combat_score( player, event, mod, points )
{
	if ( IsDefined( player.bzt_combat_watch ) )
	{
		bzt_agent_emit( "COMBAT_SCORE", "t=" + GetTime() + ";event=" + event + ";mod=" + mod +
			";points=" + points + ";score=" + player.score );
	}
}
