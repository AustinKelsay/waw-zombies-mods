// Base Zombies Squad Companion animation (#114) on the mod.ff "bz_companion" animtree.
//
// Every animation reference to the companion tree lives in this file, and only the level script
// names it, from a function defined at the very end of that script (build_mod.py). The GSC
// compiler numbers animations in the order it first meets them, and joining co-op players
// animate actors by those numbers, so the mod must register its own animations after every
// stock one: a mod animation compiled mid-way shifts the stock ones behind it and freezes, for
// example, guests' Hellhounds in bind pose (#123). _bz_companions reaches this file only
// through level.bz_companion_anim_fn. scripts/animtree_order.py audits the order.
//
// Strictly WaW 1.7 GSC compliant: no foreach, no LoadFX, no waits.

#using_animtree( "bz_companion" );

bz_companion_anims_init()
{
	level.bz_companion_anim_fn = ::bz_companion_anim_event;
}

// event: "spawn" (UseAnimTree + legs branch), "legs" (arg = state), "torso" (arg = "fire" | "reload"),
// "clear_torso".
bz_companion_anim_event( event, comp, arg )
{
	if ( event == "spawn" )
	{
		comp UseAnimTree( #animtree );
		comp SetAnim( %bz_companion_legs, 1.0, 0, 1.0 );
		return;
	}
	if ( event == "legs" )
	{
		rate = 1.0;
		if ( comp.bz_legs_moving && IsDefined( comp.bz_anim_run_rate ) )
		{
			rate = comp.bz_anim_run_rate;
		}
		blend = 0.20;
		if ( comp.bz_legs_moving )
		{
			blend = 0.10;
		}
		else if ( arg == "idle" )
		{
			blend = 0.30;
			// Different breathing tempos keep a squad from shifting in unison.
			rate = 0.92;
			if ( comp.bz_slot == 1 )
			{
				rate = 1.05;
			}
			else if ( comp.bz_slot == 2 )
			{
				rate = 0.84;
			}
		}
		comp SetAnimKnob( bz_companion_legs_anim( arg ), 1.0, blend, rate );
		return;
	}
	if ( event == "torso" )
	{
		comp SetAnim( %bz_companion_torso, 1.0, 0.05, 1.0 );
		if ( arg == "reload" )
		{
			comp SetAnimKnobRestart( %pt_reload_stand_rifle, 1.0, 0.1, comp.bz_reload_rate );
		}
		else
		{
			comp SetAnimKnobRestart( %pt_stand_shoot_ads, 1.0, 0.05, 1.0 );
		}
		return;
	}
	if ( event == "clear_torso" )
	{
		comp ClearAnim( %bz_companion_torso, 0.2 );
	}
}

bz_companion_legs_anim( state )
{
	if ( state == "run_back" )
	{
		return %pb_combatrun_back_loop;
	}
	if ( state == "run_right" )
	{
		return %pb_combatrun_right_loop;
	}
	if ( state == "run_left" )
	{
		return %pb_combatrun_left_loop;
	}
	if ( state == "run" )
	{
		return %pb_combatrun_forward_loop_rifles;
	}
	if ( state == "aim" || state == "fire" || state == "reload" )
	{
		return %pb_stand_ads;
	}
	return %pb_stand_alert;
}
