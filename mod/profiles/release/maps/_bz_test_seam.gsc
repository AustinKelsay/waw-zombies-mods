// Test seam (release profile): production defaults, no dvar reads.
//
// scripts/build_mod.py --profile release stages this file as
// maps/_bz_test_seam.gsc in place of mod/maps/_bz_test_seam.gsc, so a shipped
// mod.ff reads no test dvars and links no live self-test code. Each function
// returns what the test variant returns when its dvar is unset. Keep both
// files' function lists in lockstep (enforced offline by
// tests/test_build_profiles.py).
//
// Strictly WaW 1.7 GSC compliant (indexed for-loops only; no foreach).

bz_test_seam_profile()
{
	return "release";
}

// --- Zombie Gauntlet knobs ---

gauntlet_test_force_coop()
{
	return false;
}

gauntlet_test_target_round()
{
	return 0;
}

gauntlet_test_banner_delay()
{
	return 0;
}

gauntlet_test_prep_duration()
{
	return 0;
}

gauntlet_test_autoclear()
{
	return false;
}

gauntlet_test_stage_span()
{
	return 0;
}

gauntlet_test_cycle_order()
{
	return "";
}

gauntlet_test_next_cycle_order()
{
	return "";
}

gauntlet_test_take_grant_perks()
{
	return "";
}

gauntlet_test_summary_delay()
{
	return 0;
}

gauntlet_test_force_wipe()
{
	return false;
}

gauntlet_test_wipe_round()
{
	return 0;
}

// --- Gauntlet Roguelite knobs ---

gauntlet_test_roguelite_perks()
{
	return "";
}

gauntlet_test_roguelite_spots()
{
	return "";
}

// --- Base Zombies live self-test switches ---

bz_test_p2_selftest()
{
	return false;
}

bz_test_p3_selftest()
{
	return false;
}

bz_test_coop_selftest()
{
	return false;
}

bz_test_companion_staged( comp )
{
	return false;
}

bz_test_companion_silent( comp )
{
	return false;
}

bz_test_companion_fire_log()
{
	return false;
}

// The weapon every Mystery Box pull lands on in Enhanced Mode, or "" for a normal draw (Base Zombies ADR-0012).
bz_test_box_forced_weapon()
{
	return "";
}

bz_test_start_selftests()
{
}

bz_test_start_agent()
{
}

bz_test_publish_client_stage( payload )
{
}

bz_test_sync_client_stage( player )
{
}

// Shipping builds never collect private playtester transaction state.
bz_test_observe_shop( player, target, cost )
{
	return;
}
