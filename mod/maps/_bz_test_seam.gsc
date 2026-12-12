// Test seam (test profile): the only module that reads test dvars.
//
// Every deterministic verification knob (gauntlet_test_* and bz_test_*) is
// read here. scripts/build_mod.py --profile release replaces this file with
// mod/profiles/release/maps/_bz_test_seam.gsc, whose functions return the
// production defaults and read no dvars. Keep both files' function lists in
// lockstep (enforced offline by tests/test_build_profiles.py).
//
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach).

bz_test_seam_profile()
{
	return "test";
}

// --- Zombie Gauntlet knobs ---

gauntlet_test_force_coop()
{
	return GetDvarInt( "gauntlet_test_force_coop" ) == 1;
}

gauntlet_test_target_round()
{
	return GetDvarInt( "gauntlet_test_target_round" );
}

gauntlet_test_banner_delay()
{
	return GetDvarFloat( "gauntlet_test_banner_delay" );
}

gauntlet_test_prep_duration()
{
	return GetDvarInt( "gauntlet_test_prep_duration" );
}

gauntlet_test_autoclear()
{
	return GetDvarInt( "gauntlet_test_autoclear" ) == 1;
}

gauntlet_test_stage_span()
{
	return GetDvarInt( "gauntlet_test_stage_span" );
}

gauntlet_test_cycle_order()
{
	order = GetDvar( "gauntlet_test_cycle_order" );
	if ( order == "" )
	{
		order = GetDvar( "gauntlet_cycle_order" );
	}
	return order;
}

gauntlet_test_next_cycle_order()
{
	return GetDvar( "gauntlet_test_next_cycle_order" );
}

// Returns the requested perk list once, then clears it so later spawns see "".
gauntlet_test_take_grant_perks()
{
	raw = GetDvar( "gauntlet_test_grant_perks" );
	if ( raw != "" )
	{
		SetDvar( "gauntlet_test_grant_perks", "" );
	}
	return raw;
}

gauntlet_test_summary_delay()
{
	return GetDvarFloat( "gauntlet_test_summary_delay" );
}

gauntlet_test_force_wipe()
{
	return GetDvarInt( "gauntlet_test_force_wipe" ) == 1;
}

gauntlet_test_wipe_round()
{
	return GetDvarInt( "gauntlet_test_wipe_round" );
}

// --- Gauntlet Roguelite knobs ---

// Comma-separated perk ids that replace the random Perk Machine roll ("" = random).
gauntlet_test_roguelite_perks()
{
	return GetDvar( "gauntlet_test_roguelite_perks" );
}

// Comma-separated candidate spot ids to use instead of a random pick, or "all" to spawn a
// machine on every candidate spot of the map for placement surveys ("" = random).
gauntlet_test_roguelite_spots()
{
	return GetDvar( "gauntlet_test_roguelite_spots" );
}

// --- Base Zombies live self-test switches ---

bz_test_p2_selftest()
{
	return GetDvarInt( "bz_test_p2_selftest" ) == 1;
}

bz_test_p3_selftest()
{
	return GetDvarInt( "bz_test_p3_selftest" ) == 1;
}

bz_test_coop_selftest()
{
	return GetDvarInt( "bz_test_coop_selftest" ) == 1;
}

bz_test_companion_staged( comp )
{
	return IsDefined( comp.bzt_staged ) && comp.bzt_staged;
}

bz_test_companion_silent( comp )
{
	return bz_test_companion_staged( comp ) && ( !IsDefined( comp.bzt_fire_in_place ) || !comp.bzt_fire_in_place );
}

bz_test_companion_fire_log()
{
	return GetDvarInt( "bz_test_companion_fire_log" ) == 1;
}

// The weapon every Mystery Box pull lands on in Enhanced Mode, or "" for a normal draw (Base Zombies ADR-0012).
// maps\_bz_box reads it through level.bz_test_box_force_fn (set below) so the box adds no cross-file
// reference; the release seam never sets the pointer.
bz_test_box_forced_weapon()
{
	return GetDvar( "bz_test_box_force" );
}

// Starts whichever live self-tests are switched on (bz_init() calls this last),
// plus the harness Arrange/Probe agent when bzt_agent=1 (TH-T3, #140).
bz_test_start_selftests()
{
	level.bz_test_box_force_fn = ::bz_test_box_forced_weapon;
	maps\_bz_selftest::bz_selftest_start_enabled();
	maps\_bzt_agent::bzt_agent_start_enabled();
}

// Starts only the harness agent (bzt_agent=1). _gauntlet_bootstrap calls this on every map,
// Classic Mode included, so Classic control scenarios can probe without bz_init (TH-T4, #141).
// The agent is read-only until a scenario sends it a command.
bz_test_start_agent()
{
	maps\_bzt_agent::bzt_agent_start_enabled();
}

// Retail SetDvar telemetry lives on the server. Mirror the same stage event to
// each real client's console and keep the guest's frontend handoff readable.
bz_test_publish_client_stage( payload )
{
	// Directive knob (Gauntlet ADR-0005): gauntlet_test_directive <id[,id]|none> forces this Stage's roll.
	// The release seam publishes nothing.
	level.gauntlet_test_bounty = GetDvar( "gauntlet_test_bounty" );
	if ( level.gauntlet_test_bounty != "" && level.gauntlet_test_bounty != "none" )
	{
		SetDvar( "gauntlet_test_bounty", "" );
	}
	level.gauntlet_test_directive = GetDvar( "gauntlet_test_directive" );
	// A forced roll belongs to this Stage. Let the next map exercise normal selection.
	// "none" keeps baseline scenarios free of modifiers for their whole Run.
	if ( level.gauntlet_test_directive != "" && level.gauntlet_test_directive != "none" )
	{
		SetDvar( "gauntlet_test_directive", "" );
	}
	if ( GetDvarInt( "bzt_agent" ) != 1 )
	{
		return;
	}
	level.bzt_client_stage_payload = "GAUNTLET_EVENT|STAGE_INIT|" + payload;
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		bz_test_sync_client_stage( players[i] );
	}
}

bz_test_sync_client_stage( player )
{
	if ( IsDefined( level.bzt_client_stage_payload ) )
	{
		player SetClientDvar( "bzt_stage_init", level.bzt_client_stage_payload );
	}
}

// Observe accepted stock purchases only. No draw, grant, debit or RNG here.
// The test-profile world probe returns the serial with the independent score.
bz_test_observe_shop( player, target, cost )
{
	if ( !IsDefined( player ) || GetDvarInt( "bz_enabled" ) != 1 || GetDvarInt( "gauntlet_enabled" ) == 1 )
	{
		return;
	}
	if ( !IsDefined( player.bz_shop_serial ) )
	{
		player.bz_shop_serial = 0;
	}
	player.bz_shop_serial++;
	player.bz_shop_target = target;
	player.bz_shop_cost = cost;
}
