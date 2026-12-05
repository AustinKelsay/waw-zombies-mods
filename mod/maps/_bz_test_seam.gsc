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

// Host-only native-party diagnostic. Mode 1 records Stage Init state; mode 2
// additionally exercises the real Stage Clear before the first round. Mode 3
// also omits the lobby settle, to observe the native exit/queue calls. Never
// forces session flags or the native connected/expected player counts.
gauntlet_test_early_party_clear()
{
	probe = GetDvarInt( "gauntlet_test_party_probe" );
	if ( probe == 0 || ( GetDvarInt( "systemlink" ) == 0 && GetDvarInt( "onlinegame" ) == 0 ) )
	{
		return false;
	}
	players = GetPlayers();
	if ( players.size != 1 )
	{
		return false;
	}
	SetDvar( "bzt_event", "BZT|PARTY_STAGE_PROBE|t=" + GetTime() + ";connected=" + GetNumConnectedPlayers() + ";expected=" + GetNumExpectedPlayers() + ";all_connected=" + GetDvar( "all_players_are_connected" ) + ";party_minplayers=" + GetDvar( "party_minplayers" ) + ";sp_minplayers=" + GetDvar( "sp_minplayers" ) + ";probe=" + probe );
	level.gauntlet_diag_skip_lobby_settle = ( probe == 3 );
	return probe == 2 || probe == 3;
}

gauntlet_test_stage_span()
{
	return GetDvarInt( "gauntlet_test_stage_span" );
}

gauntlet_test_cycle_order()
{
	return GetDvar( "gauntlet_test_cycle_order" );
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

// Starts whichever live self-tests are switched on (bz_init() calls this last),
// plus the harness Arrange/Probe agent when bzt_agent=1 (TH-T3, #140).
bz_test_start_selftests()
{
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
	if ( GetDvarInt( "bzt_agent" ) != 1 )
	{
		return false;
	}
	level.bzt_client_stage_payload = "GAUNTLET_EVENT|STAGE_INIT|" + payload;
	players = GetPlayers();
	for ( i = 0; i < players.size; i++ )
	{
		bz_test_sync_client_stage( players[i] );
	}
	return gauntlet_test_early_party_clear();
}

bz_test_sync_client_stage( player )
{
	if ( IsDefined( level.bzt_client_stage_payload ) )
	{
		player SetClientDvar( "bzt_stage_init", level.bzt_client_stage_payload );
	}
}
