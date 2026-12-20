// A-Grand UGX 1.0.4 exposes an empty createFX callback. This optional
// add-on uses it before precaching closes. Keep UGX in Classic mode.
main()
{
	if ( GetDvarInt( "bz_kino_installed" ) != 1 || IsDefined( level.kino_adapter ) )
	{
		return;
	}
	if ( !maps\_bz_hooks::bz_enabled() )
	{
		level thread kino_classic_pause();
		return;
	}
	level.kino_adapter = true;
	// UGX owns its score and chest scripts. Publish these only for Enhanced runs.
	level.kino_points = maps\_bz_hooks::bz_points_modify;
	level.kino_box_cost = maps\_bz_hooks::bz_box_cost_modify;
	kino_register_laststand();
	kino_prepare_entities();
	maps\_gauntlet_bootstrap::pre_zombiemode_init();
	maps\_bz_hooks::bz_pre_init();
	level thread kino_quick_revive_power();
	level thread kino_accept_mode();
	level thread kino_session();
}

// The standard Kino session uses post_zombiemode_init. Leave native UGX
// setup alone when the adapter is mounted without Enhanced Mode.
kino_classic_pause()
{
	level endon( "end_game" );
	while ( !IsDefined( level.round_number ) || level.round_number < 1 )
	{
		wait( 0.1 );
	}
	level thread maps\_coop_pause::init();
}

kino_prepare_entities()
{
	// The map omits the attraction point used while everyone is in the projection
	// room. Give the native teleporter its own point at the pad before it starts.
	pad = GetEnt( "kino_teleporter_fxspot", "targetname" );
	if ( IsDefined( pad ) && !IsDefined( GetEnt( "kino_teleporter_zombiegoto", "targetname" ) ) )
	{
		point = Spawn( "script_origin", pad.origin );
		point.targetname = "kino_teleporter_zombiegoto";
	}
	// UGX sets the first price before any chest has opened.
	chests = GetEntArray( "treasure_chest_use", "targetname" );
	for ( i = 0; i < chests.size; i++ )
	{
		if ( !IsDefined( chests[i].grab_weapon_hint ) )
		{
			chests[i].grab_weapon_hint = false;
		}
	}
}

kino_prepare_round()
{
	// UGX initializes these only for moving machines, but the light, rollers
	// and pickup counter also read them for Kino's one stationary machine.
	if ( IsDefined( level.vending_upgrade_trigger ) && level.vending_upgrade_trigger.size == 1 &&
		!IsDefined( level.ugx_current_pap_trig ) )
	{
		level.ugx_current_pap_trig = 0;
		level.ugx_pap_uses = 0;
		// No mover listens on Kino. Leave its threshold out of reach.
		level.ugx_pap_uses_before_move = 2147483647;
	}
	// UGX round_wait still queries this flag when the dog tracker didn't run.
	if ( IsDefined( level.flag ) && !IsDefined( level.flag["dog_round"] ) )
	{
		level.flag["dog_round"] = false;
	}
}

// UGX starts every vote in Classic. The host has already selected the
// rules in WaW, so finish the built-in vote as soon as its listeners exist.
// Use the normal menu response so UGX unfreezes players and runs setup.
kino_accept_mode()
{
	level endon( "end_game" );
	level waittill( "ugxm_vote_menu_before_show" );
	// Classic is the underlying UGX ruleset. Its "no changes" tutorial
	// contradicts the chosen mode. Leave other tips and player stats alone.
	if ( IsDefined( level.ugxm_tips ) && IsDefined( level.ugxm_tips["tips"] ) )
	{
		level.ugxm_tips["tips"]["gamemode_classic"] = undefined;
	}
	// The host watcher yields for one server frame before listening.
	wait( 0.1 );
	players = GetPlayers();
	if ( players.size > 0 && IsDefined( players[0].ugxm_vote_results ) )
	{
		players[0] notify( "menuresponse", "ugxm_vote_host", "start" );
	}
}

// Solo UGX powers Quick Revive at vote completion, before BZ scans vending triggers.
kino_quick_revive_power()
{
	level endon( "end_game" );
	level waittill( "specialty_quickrevive_power_on" );
	level.kino_revive_powered = true;
}

kino_session()
{
	level endon( "end_game" );
	while ( !IsDefined( level.round_number ) || level.round_number < 1 )
	{
		wait( 0.1 );
	}
	// UGX installs its callback before the opening chalk animation yields.
	if ( maps\_gauntlet_mode::is_gauntlet_enabled() )
	{
		level.kino_ready = false;
		level.kino_native_spawn = level.round_spawn_func;
		level.round_spawn_func = ::kino_opening_spawn;
	}
	kino_prepare_round();
	level.bz_powerup_force_drop_fn = ::kino_reward_drop;
	level.bz_powerup_score_hud_fn = maps\_zombiemode_score::set_player_score_hud;
	level thread maps\_gauntlet_bootstrap::post_zombiemode_init();
	maps\_bz_hooks::bz_init();
	level thread kino_end();
	// Kino spawns the first players before it begins round one. The BZ
	// spawn watcher handles subsequent spawns and late joiners normally.
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		p = players[i];
		if ( IsAlive( p ) && !IsDefined( p.bz_build_parity_announced ) )
		{
			level thread maps\_bz_hooks::bz_on_player_spawned( p );
		}
	}
	if ( maps\_gauntlet_mode::is_gauntlet_enabled() )
	{
		maps\_gauntlet_mode::on_stage_init();
	}
	// A child runs through its first waittill before the parent resumes.
	level thread kino_rounds();
	level.kino_ready = true;
}

// UGX registers the stock pickup handlers but does not publish the stock
// build's forced-drop hook. Use its registered model and pickup logic without
// consuming the next random drop or resetting the round cap.
kino_reward_drop( origin, name )
{
	if ( !IsDefined( origin ) || !IsDefined( level.zombie_powerups ) || !IsDefined( level.zombie_powerups[name] ) )
	{
		return undefined;
	}
	spec = level.zombie_powerups[name];
	drop = Spawn( "script_model", origin + ( 0, 0, 40 ) );
	drop SetModel( spec.model_name );
	drop.powerup_name = name;
	drop.hint = spec.hint;
	if ( IsDefined( spec.fx ) )
	{
		drop.fx = spec.fx;
	}
	PlaySoundAtPosition( "spawn_powerup", drop.origin );
	drop PlayLoopSound( "spawn_powerup_loop" );
	drop thread maps\_zombiemode_powerups::powerup_timeout();
	drop thread maps\_zombiemode_powerups::powerup_wobble();
	drop thread maps\_zombiemode_powerups::powerup_grab();
	return drop;
}

kino_opening_spawn()
{
	level endon( "end_game" );
	// UGX round_wait polls zombie_total even while its spawn thread is
	// blocked. Reserve one until the native callback sets the real quota.
	level.zombie_total = 1;
	while ( !level.kino_ready )
	{
		wait( 0.05 );
	}
	level.round_spawn_func = level.kino_native_spawn;
	level.round_start_time = GetTime();
	[[level.round_spawn_func]]();
}

kino_rounds()
{
	level endon( "end_game" );
	while ( true )
	{
		round = level.round_number;
		level thread maps\_bz_hooks::bz_on_round_start( round );
		level thread maps\_gauntlet_mode::on_round_started( round );
		level waittill( "round_over" );
		if ( maps\_gauntlet_mode::on_round_completed( round ) )
		{
			return;
		}
		while ( level.round_number == round )
		{
			wait( 0.1 );
		}
	}
}

kino_end()
{
	level waittill( "end_game" );
	maps\_bz_hooks::bz_on_end_game();
	if ( maps\_gauntlet_mode::is_gauntlet_enabled() && ( !IsDefined( level.gauntlet_stage_cleared ) || !level.gauntlet_stage_cleared ) )
	{
		maps\_gauntlet_mode::on_end_game();
		// UGX calls MissionFailed after the scoreboard in Solo. That reloads
		// the checkpoint, including the Stage and gear we just cleared.
		if ( !maps\_gauntlet_transition::use_coop_path() )
		{
			wait( 8 );
			maps\_gauntlet_transition::exit_solo( "team_wipe" );
		}
	}
}

kino_register_laststand()
{
	level.kino_hit_damage = ::kino_hit_damage;
	maps\_bz_hooks::bz_register_hook( "player_downed", ::kino_clean_snapshot, "elements" );
	maps\_bz_hooks::bz_register_hook( "player_downed", ::kino_watch_trigger, "core" );
	maps\_bz_hooks::bz_register_hook( "player_revived", ::kino_revived, "core" );
}

kino_hit_damage( player, ctx, damage )
{
	if ( IsDefined( player.revivetrigger ) || ctx.weapon == "30cal_bipod_stand" ||
		( IsDefined( level.ugxm_arab_grenade_attacker ) && ctx.attacker == level.ugxm_arab_grenade_attacker ) )
	{
		return 0;
	}
	if ( IsDefined( level.ugxm_powerup_settings ) && IsDefined( level.ugxm_powerup_settings["powerup_zombies_extra_damage"] ) &&
		level.ugxm_powerup_settings["powerup_zombies_extra_damage"] &&
		( kino_carries_drop( ctx.inflictor ) || kino_carries_drop( ctx.attacker ) ) )
	{
		damage *= 1.75;
	}
	if ( IsDefined( ctx.attacker ) && IsDefined( ctx.attacker.damage_mult ) )
	{
		damage *= ctx.attacker.damage_mult;
	}
	return damage;
}

kino_carries_drop( actor )
{
	return IsDefined( actor ) && IsDefined( actor.drop_powerup ) && actor.drop_powerup != "none";
}

// UGX has already taken the guns and equipped its pistol by player_downed.
// Repair only the saved inventory. Never take the pistol or cancel a blade
// already in flight. UGX selects the first primary when lastActiveWeapon is none.
kino_clean_snapshot( player )
{
	if ( !IsDefined( player.weaponInventory ) )
	{
		return;
	}
	guns = [];
	restore = "none";
	for ( i = 0; i < player.weaponInventory.size; i++ )
	{
		gun = player.weaponInventory[i];
		if ( gun == "bz_war_club" || gun == "bz_blade_boomerang" )
		{
			continue;
		}
		guns[guns.size] = gun;
		if ( IsDefined( player.bz_borrowed_from_weapon ) && gun == player.bz_borrowed_from_weapon )
		{
			restore = gun;
		}
	}
	if ( player.lastActiveWeapon == "bz_war_club" || player.lastActiveWeapon == "bz_blade_boomerang" )
	{
		player.lastActiveWeapon = restore;
	}
	else if ( guns.size == player.weaponInventory.size )
	{
		return;
	}
	player.weaponInventory = guns;
	player ShowViewModel();
	maps\_bz_special_weapons::bz_special_end_loan( player );
}

kino_revived( player, reviver )
{
	player thread kino_after_revive( reviver );
}

kino_after_revive( reviver )
{
	self endon( "disconnect" );
	self endon( "player_downed" );
	self endon( "spawned_player" );
	self endon( "zombified" );
	level endon( "end_game" );

	// UGX notifies before reviveplayer, trigger removal and weapon giveback.
	// The perk watcher already grants Quick Revive II protection on that notify.
	wait( 0.05 );
	if ( !IsAlive( self ) || maps\_bz_special_weapons::bz_special_player_is_downed( self ) )
	{
		return;
	}
	hp = maps\_bz_hooks::bz_recompute_player_max_health( self );
	self.health = hp;
	self.maxhealth = hp;
	maps\_bz_hooks::bz_laststand_event( "revived", self, reviver );
}

// UGX keeps its timer local and assumes the trigger survives every wait.
// Its trigger loop is the sole UGX listener for zombified. Retire that loop
// before its first poll. Keep UGX's trigger, eligibility, bleed-out and success.
kino_watch_trigger( player )
{
	if ( !IsDefined( player.revivetrigger ) )
	{
		return;
	}
	player notify( "zombified" );
	level thread kino_poll_revive( player, player.revivetrigger );
}

kino_revive_seconds( helper, helmet )
{
	seconds = maps\_bz_hooks::bz_get_revive_time( helper, 3.0 );
	if ( helmet )
	{
		if ( helper HasPerk( "specialty_quickrevive" ) && seconds > 1.0 )
		{
			return 1.0;
		}
		if ( seconds > 1.5 )
		{
			return 1.5;
		}
	}
	return seconds;
}

kino_poll_revive( player, trigger )
{
	// Allow an active hold to release its HUD and controls on game end.
	while ( !level.bz_end_game_notified && IsDefined( player ) && IsDefined( trigger ) && player.revivetrigger == trigger )
	{
		trigger SetHintString( "" );
		players = GetPlayers();
		for ( i = 0; i < players.size; i++ )
		{
			helper = players[i];
			if ( helper == player || IsDefined( helper.reviveProgressBar ) ||
				!helper maps\_laststand::can_revive( player ) )
			{
				continue;
			}
			trigger SetHintString( &"GAME_BUTTON_TO_REVIVE_PLAYER" );
			if ( helper UseButtonPressed() )
			{
				if ( kino_hold_revive( player, trigger, helper ) )
				{
					player maps\_laststand::revive_force_revive( helper );
					return;
				}
				break;
			}
		}
		wait( 0.05 );
	}
	if ( !IsDefined( player ) && IsDefined( trigger ) )
	{
		trigger Delete();
	}
}

// Run on level so a disconnect on either side still releases the other.
// Stage Clear can remove the trigger during any frame of the hold.
kino_hold_revive( player, trigger, helper )
{
	gun = maps\_bz_special_weapons::bz_special_weapon_handoff( helper, helper GetCurrentWeapon() );
	seconds = kino_revive_seconds( helper, helper maps\ugxm_rewards::HasEffect( "MEDICHELM_EFFECT" ) );
	trigger.beingRevived = 1;
	trigger SetHintString( "" );
	helper GiveWeapon( "syrette" );
	helper SetWeaponAmmoStock( "syrette", 1 );
	helper SwitchToWeapon( "syrette" );
	helper DisableWeaponCycling();
	helper DisableOffhandWeapons();
	player StartRevive( helper );
	if ( IsDefined( player.revive_hud ) )
	{
		player.revive_hud SetText( &"GAME_PLAYER_IS_REVIVING_YOU", helper );
		player maps\_laststand::revive_hud_show_n_fade( seconds );
	}
	bar = helper maps\_hud_util::createPrimaryProgressBar();
	helper.reviveProgressBar = bar;
	bar maps\_hud_util::updateBar( 0.01, 1.0 / seconds );
	finish = GetTime() + Int( seconds * 1000 + 0.5 );
	success = false;
	while ( !level.bz_end_game_notified && IsDefined( player ) && IsDefined( trigger ) && IsDefined( helper ) &&
		!IsDefined( helper.revivetrigger ) &&
		player.revivetrigger == trigger && helper maps\_laststand::is_reviving( player ) )
	{
		if ( GetTime() >= finish )
		{
			success = true;
			break;
		}
		wait( 0.05 );
	}
	if ( IsDefined( bar ) )
	{
		bar maps\_hud_util::destroyElem();
	}
	if ( IsDefined( helper ) )
	{
		helper.reviveProgressBar = undefined;
		if ( !success && IsDefined( player ) && IsDefined( trigger ) && player.revivetrigger == trigger )
		{
			player StopRevive( helper );
		}
		if ( !IsDefined( gun ) || gun == "none" || !helper HasWeapon( gun ) )
		{
			gun = "none";
		}
		helper maps\_laststand::revive_give_back_weapons( gun );
	}
	if ( IsDefined( trigger ) )
	{
		trigger.beingRevived = 0;
	}
	return success;
}
