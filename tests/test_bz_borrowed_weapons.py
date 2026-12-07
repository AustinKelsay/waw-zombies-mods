"""#237: real patched stock grant/snapshot seams with the Melee Slot's temporary item held."""

from __future__ import annotations

import unittest

from tests.test_bz_special_weapons import (
    BZ_HOOKS_MOD, BZ_SPECIAL_MOD, SpecialFakeEntity, _setup_special_env, _wall_buy,
)

import build_mod

# Compact stock-shaped scripts: the engine classifies the temporary models as items, not
# primaries. Keep the grant/snapshot logic independent of Base Zombies' implementation.
GRANTS = """
weapon_give( weapon )
{
    primaryWeapons = self GetWeaponsListPrimaries();
    current_weapon = undefined;
    if( primaryWeapons.size >= 2 )
    {
        current_weapon = self GetCurrentWeapon();
        if( IsDefined( current_weapon ) )
            self TakeWeapon( current_weapon );
    }
    self GiveWeapon( weapon );
    self SwitchToWeapon( weapon );
}
treasure_chest_give_weapon( weapon_string )
{
    primaryWeapons = self GetWeaponsListPrimaries();
    current_weapon = undefined;
    if( primaryWeapons.size >= 2 )
    {
        current_weapon = self GetCurrentWeapon();
        if( IsDefined( current_weapon ) )
            self TakeWeapon( current_weapon );
    }
    self GiveWeapon( weapon_string );
    self SwitchToWeapon( weapon_string );
}
"""

LASTSTAND = """
PlayerLastStand()
{
    if( player_all_players_in_laststand() )
        return;
}
revive_trigger_think()
{
    self.revivetrigger setHintString( "" );
    gun = reviver GetCurrentWeapon();
}
revive_do_revive( playerBeingRevived, reviverGun )
{
    reviveTime = 3;
    if ( !revived )
        return false;
}
revive_success( reviver )
{
    self reviveplayer();
    self laststand_giveback_player_weapons();
}
laststand_take_player_weapons()
{
    self.weaponInventory = self GetWeaponsList();
    self.lastActiveWeapon = self GetCurrentWeapon();
    self TakeAllWeapons();
}
laststand_giveback_player_weapons()
{
    for ( i = 0; i < self.weaponInventory.size; i++ )
        self GiveWeapon( self.weaponInventory[i] );
    self SwitchToWeapon( self.lastActiveWeapon );
}
"""

ITEMS = (
    ("war_club", "bz_war_club", "bz_special_trigger_war_club_swing"),
    ("blade_boomerang", "bz_blade_boomerang", "bz_special_trigger_boomerang_throw"),
)
PRIMARIES = ("thompson", "zombie_colt", "kar98k", "mp40")


class BorrowedWeaponTests(unittest.TestCase):
    def arrange(self, item, model, trigger, cap=2, count=None):
        _, gsc, player = _setup_special_env()
        player.set_field("bz_max_primary_weapons", cap)
        owned = set(PRIMARIES[:cap if count is None else count])
        for weapon in owned:
            player.give_weapon(weapon)
        player.current_weapon = "thompson"
        self.assertTrue(_wall_buy(gsc, player, item))
        gsc.call(BZ_SPECIAL_MOD, trigger, player)
        self.assertEqual(player.current_weapon, model)
        return gsc, player, owned

    def test_stock_grants_replace_the_borrowed_from_primary_at_cap(self):
        for item, model, trigger in ITEMS:
            for cap in (2, 3, 4):
                for grant in ("weapon_give", "treasure_chest_give_weapon"):
                    with self.subTest(item=item, cap=cap, grant=grant):
                        gsc, player, owned = self.arrange(item, model, trigger, cap)
                        gsc.load_source_module("stock_grants", build_mod.inject_zombiemode_weapons_hooks(
                            GRANTS.encode("latin1")).decode("latin1"))
                        gsc.call_on(player, "stock_grants", grant, "zombie_bar")
                        self.assertEqual(player.weapons, (owned - {"thompson"}) | {"zombie_bar"})
                        self.assertEqual(player.current_weapon, "zombie_bar")

    def test_below_cap_never_replaces_and_preserves_owned_equipment(self):
        for item, model, trigger in ITEMS:
            with self.subTest(item=item):
                gsc, player, owned = self.arrange(item, model, trigger, cap=4, count=2)
                player.give_weapon("bz_portal_grenade")
                gsc.load_source_module("stock_grants", build_mod.inject_zombiemode_weapons_hooks(
                    GRANTS.encode("latin1")).decode("latin1"))
                gsc.call_on(player, "stock_grants", "weapon_give", "bz_multi_crossbow")
                self.assertEqual(player.weapons, owned | {"bz_portal_grenade", "bz_multi_crossbow"})
                self.assertEqual(player.current_weapon, "bz_multi_crossbow")
                self.assertFalse(player.get_field("viewmodel_hidden"))
                self.assertIn((player, "bz_borrowed_weapon_handoff"), gsc.notifies)

    def test_pending_and_stale_switches_retain_correct_primary(self):
        for item, model, trigger in ITEMS:
            for phase in ("pending", "stale", "cycled", "old_gun_gone"):
                with self.subTest(item=item, phase=phase):
                    gsc, player, _ = self.arrange(item, model, trigger)
                    expected = "thompson"
                    if phase == "pending":
                        player.current_weapon = "thompson"  # GiveWeapon already happened
                    elif phase == "stale":
                        player.weapons.remove(model)        # engine current lags TakeWeapon
                    elif phase == "cycled":
                        player.current_weapon = "zombie_colt"
                        expected = "zombie_colt"
                    else:
                        player.weapons.remove("thompson")
                        expected = "zombie_colt"
                    result = gsc.call(BZ_SPECIAL_MOD, "bz_special_weapon_handoff", player, player.current_weapon)
                    self.assertEqual(result, expected)
                    self.assertEqual(player.current_weapon, expected)
                    self.assertNotIn(model, player.weapons)

    def test_stock_animation_capture_and_reviver_are_player_local(self):
        for item, model, trigger in ITEMS:
            with self.subTest(item=item):
                gsc, guest, owned = self.arrange(item, model, trigger)
                # Arrange a second, independently loaned player and hand off only the guest.
                guest._ent_num = 1
                host = SpecialFakeEntity("Host", ent_num=0)
                host.set_field("score", 50000)
                host.give_weapon("kar98k", make_current=True)
                gsc.players.insert(0, host)
                self.assertTrue(_wall_buy(gsc, host, item))
                gsc.call(BZ_SPECIAL_MOD, trigger, host)
                self.assertEqual(host.current_weapon, model)
                self.assertEqual(
                    gsc.call(BZ_HOOKS_MOD, "bz_laststand_event", "weapon_handoff", guest, model),
                    "thompson")
                self.assertEqual(guest.weapons, owned)
                self.assertEqual(host.weapons, {"kar98k", model})
                self.assertEqual(host.current_weapon, model)
                self.assertNotIn((host, "bz_borrowed_weapon_handoff"), gsc.notifies)

                # Bottle and Bowie stock capture share the literal self GetCurrentWeapon site.
                source = """
do_bowie_flourish_begin()
{
    gun = self GetCurrentWeapon();
    self GiveWeapon( "zombie_bowie_flourish" );
    self SwitchToWeapon( "zombie_bowie_flourish" );
    return gun;
}
"""
                gsc.load_source_module("stock_bowie", build_mod.inject_zombiemode_bowie_hooks(
                    source.encode("latin1")).decode("latin1"))
                self.assertEqual(gsc.call_on(host, "stock_bowie", "do_bowie_flourish_begin"), "kar98k")
                self.assertEqual(host.weapons, {"kar98k", "zombie_bowie_flourish"})
                self.assertEqual(host.current_weapon, "zombie_bowie_flourish")

    def test_perk_bottle_capture_and_native_pap_refuse_temporary_model(self):
        # Stock-shaped perk script: bottle begin/end use the saved gun, while PaP
        # must refuse the loan BEFORE entering either native or scripted upgrade.
        perks = r"""
perk_give_bottle_begin( perk )
{
    gun = self GetCurrentWeapon();
    self GiveWeapon( perk );
    self SwitchToWeapon( perk );
    return gun;
}
vending_upgrade()
{
    while ( true )
    {
        current_weapon = player GetCurrentWeapon();
        if( !IsDefined( level.zombie_include_weapons[current_weapon] ) || !IsDefined( level.zombie_include_weapons[current_weapon + "_upgraded"] ) )
        {
            continue;
        }
    }
}
wait_for_player_to_take( player, weapon, packa_timer )
{
    primaries = player GetWeaponsListPrimaries();
    if( IsDefined( primaries ) && primaries.size >= 2 )
    {
        player maps\_zombiemode_weapons::weapon_give( weapon+"_upgraded" );
    }
    else
    {
        player GiveWeapon( weapon+"_upgraded" );
        player GiveMaxAmmo( weapon+"_upgraded" );
    }
}
"""
        patched = build_mod.inject_zombiemode_perks_hooks(perks.encode("latin1")).decode("latin1")
        self.assertLess(patched.index("bz_special_has_borrowed_weapon"),
                        patched.index("bz_pap_try_native_console_upgrade"))
        self.assertLess(patched.index("bz_special_weapon_handoff( player, player GetCurrentWeapon() )"),
                        patched.index('player GiveWeapon( weapon+"_upgraded" );'))
        for item, model, trigger in ITEMS:
            with self.subTest(item=item):
                gsc, player, owned = self.arrange(item, model, trigger)
                self.assertTrue(gsc.call(BZ_SPECIAL_MOD, "bz_special_has_borrowed_weapon", player))
                gsc.load_source_module("stock_perks", patched)
                gun = gsc.call_on(player, "stock_perks", "perk_give_bottle_begin", "zombie_perk_bottle_jugg")
                self.assertEqual(gun, "thompson")
                self.assertEqual(player.current_weapon, "zombie_perk_bottle_jugg")
                self.assertEqual(player.weapons, owned | {"zombie_perk_bottle_jugg"})
                self.assertFalse(gsc.call(BZ_SPECIAL_MOD, "bz_special_has_borrowed_weapon", player))
                self.assertTrue(gsc.call(BZ_SPECIAL_MOD, "bz_special_melee_swap_blocked", player))
                gsc.sim_time_ms += 1000
                gsc.call(BZ_SPECIAL_MOD, trigger, player)
                self.assertEqual(player.current_weapon, "zombie_perk_bottle_jugg")
                self.assertNotIn(model, player.weapons)

    def test_classic_and_elements_off_do_not_change_stock_weapon_hand(self):
        for bz_enabled, elements_enabled in ((False, True), (True, False)):
            with self.subTest(bz_enabled=bz_enabled, elements_enabled=elements_enabled):
                _, gsc, player = _setup_special_env(bz_enabled=bz_enabled, elements_enabled=elements_enabled)
                player.give_weapon("bz_multi_crossbow", make_current=True)
                self.assertEqual(gsc.call(BZ_SPECIAL_MOD, "bz_special_weapon_handoff", player,
                                          "bz_multi_crossbow"), "bz_multi_crossbow")
                self.assertEqual(player.weapons, {"thompson", "bz_multi_crossbow"})
                self.assertNotIn((player, "bz_borrowed_weapon_handoff"), gsc.notifies)

    def test_stock_laststand_snapshot_and_giveback_exclude_borrowed_model(self):
        for item, model, trigger in ITEMS:
            with self.subTest(item=item):
                gsc, player, owned = self.arrange(item, model, trigger)
                gsc.load_source_module("stock_laststand", build_mod.inject_laststand_hooks(
                    LASTSTAND.encode("latin1")).decode("latin1"))
                gsc.call_on(player, "stock_laststand", "laststand_take_player_weapons")
                saved = player.get_field("weaponInventory")
                self.assertEqual({saved[i] for i in range(saved.size)}, owned)
                self.assertEqual(player.get_field("lastActiveWeapon"), "thompson")
                gsc.call_on(player, "stock_laststand", "laststand_giveback_player_weapons")
                self.assertEqual(player.weapons, owned)
                self.assertEqual(player.current_weapon, "thompson")


if __name__ == "__main__":
    unittest.main()
