"""Offline contracts for #386: a co-op guest's Melee Slot weapon survives a down, a teammate revive, a
bleed-out and the round-end respawn (ADR-0010, ADR-0011).

The playtest 6 host's War Club survived three downs and a bleed-out; no log covered a guest's Melee Slot
through either. Every case below drives the guest (the joining client, entity 1) while the host stands
by, through the stock event order:

- down: stock ``PlayerLastStand`` raises the revive trigger, then notifies ``player_downed``;
- teammate revive: ``revive_success`` notifies ``player_revived`` (the trigger is still up), calls
  ``reviveplayer()``, the patched ``revive_completed``, deletes the trigger, gives the weapons back, and
  the patched ``revived`` event runs;
- bleed-out: ``spawnSpectator`` deletes the revive trigger and spawns the player as a spectator;
- round-end respawn: ``spectator_respawn`` calls ``Spawn()`` (which resets the player's engine perks),
  ``RevivePlayer()``, notifies ``spawned_player``; Der Riese then re-sets ``specialty_altmelee`` when
  ``has_altmelee`` is set (``_zombiemode.gsc`` round respawn loop).

The 0.05 s War Club/Boomerang watcher is a thread, so the simulator runs its first statement, the lock
sync, by hand where the engine would tick it.
"""

from __future__ import annotations

import unittest

from tests.test_bz_special_weapons import BZ_SPECIAL_MOD, BZ_STATE_MOD, _setup_special_env, _wall_buy
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD
from tests.gsc_runtime import UNDEFINED
from tests.waw_sim import BuiltinRegistry
from tests.waw_sim.domains.special_weapons import SpecialFakeEntity

# Worked examples (independent literals): the HUD lane text per Melee Slot weapon (ADR-0011).
HUD = {
    "war_club": "MELEE: WAR CLUB",
    "boomerang": "MELEE: BOOMERANG",
    "bowie": "",
}
BOOMERANG_OUT = "MELEE: BOOMERANG (OUT)"
WALL_ITEM = {"war_club": "war_club", "boomerang": "blade_boomerang", "bowie": "equip_bowie"}


class GuestMeleeSlotCase(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars, self.gsc, self.host = _setup_special_env(map_name="nazi_zombie_factory")
        self.guest = SpecialFakeEntity("PlayerTwo", ent_num=1, is_player=True)
        self.guest.set_field("score", 50000)
        self.guest.set_pos(120.0, 0.0, 0.0)
        self.guest.give_weapon("zombie_colt", make_current=True)
        for p in (self.host, self.guest):
            p.set_field("sessionstate", "playing")
            p.set_field("health", 100)
            p.set_field("maxhealth", 100)
        self.gsc.players.append(self.guest)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", self.guest)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", self.guest)
        self.gsc.sim_time_ms = 10000

    # ---- stock event order ----

    def tick(self, player) -> None:
        """One pass of the 0.05 s melee watcher: re-assert (or release) the melee-input lock."""
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_sync_war_club_melee_lock", player)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_ensure_boomerang_recovered", player, False)

    def down(self, player) -> None:
        player.set_field("health", 1)
        player.set_field("revivetrigger", SpecialFakeEntity("revive_trigger", ent_num=90, is_player=False))
        self.gsc.call(BZ_HOOKS_MOD, "bz_laststand_event", "weapon_handoff", player, player.current_weapon)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_downed", player)
        self.tick(player)

    def teammate_revive(self, player, reviver) -> None:
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_revived", player, reviver)
        player.set_field("health", 100)
        self.gsc.call(BZ_HOOKS_MOD, "bz_laststand_event", "revive_completed", reviver, player)
        player.set_field("revivetrigger", UNDEFINED)
        player.clear_perks()  # The engine may have stripped specialty_altmelee.
        self.gsc.call(BZ_HOOKS_MOD, "bz_laststand_event", "revived", player, reviver)
        # Check the synchronous restore before the next melee watcher tick.

    def bleed_out(self, player) -> None:
        player.set_field("revivetrigger", UNDEFINED)
        player.set_field("sessionstate", "spectator")
        player.set_field("is_zombie", True)
        player.set_field("health", 100)  # spawnSpectator leaves IsAlive true.
        player.clear_perks()
        self.tick(player)

    def respawn(self, player, map_name: str = "nazi_zombie_factory") -> None:
        player.clear_perks()  # Spawn() starts the player with no engine perks
        player.set_field("sessionstate", "playing")
        player.set_field("is_zombie", False)
        player.set_field("health", 100)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", player)
        if map_name == "nazi_zombie_factory" and player.get_field("has_altmelee") is True:
            player.give_perk("specialty_altmelee")
        self.tick(player)

    # ---- what the player sees and can do ----

    def slot(self, player) -> str:
        return self.gsc.call(BZ_STATE_MOD, "bz_state_get_melee_slot", player)

    def hud(self, player) -> str:
        hud = player.get_field("bz_special_hud")
        if hud is UNDEFINED or float(hud.get_field("alpha")) <= 0:
            return ""
        return hud.current_text

    def assert_ready(self, player, slot: str, label: str) -> None:
        with self.subTest(label=label):
            self.assertEqual(self.slot(player), slot)
            self.assertEqual(self.hud(player), HUD[slot])
            if slot == "bowie":
                self.assertTrue(player.has_perk("specialty_altmelee"), "the Bowie is the engine's alt melee")
                self.assertIn(player.get_field("allow_melee"), (True, UNDEFINED), "the Bowie uses the native knife")
            else:
                self.assertFalse(player.has_perk("specialty_altmelee"))
                self.assertIs(player.get_field("allow_melee"), False, "Melee swings/throws the Slot weapon")
                self.assertIs(player.get_field("bz_war_club_melee_suppressed"), True)

    def melee_press(self, player, slot: str) -> None:
        """The watcher's melee press: the War Club swings, the Boomerang throws."""
        self.gsc.sim_time_ms += 2000
        if slot == "war_club":
            self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", player, True)
            self.assertIs(player.get_field("bz_war_club_swinging"), True)
            self.assertIn("bz_war_club", player.weapons)
        elif slot == "boomerang":
            self.assertTrue(self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_boomerang_throw", player))
            self.assertIn("bz_blade_boomerang", player.weapons)
        # Settle the borrowed viewmodel the way its restore thread does.
        for item in ("bz_war_club", "bz_blade_boomerang"):
            player.weapons.discard(item)
        player.set_field("bz_war_club_swinging", False)
        player.set_field("bz_boomerang_throwing", False)

    def buy(self, player, slot: str) -> None:
        self.assertTrue(_wall_buy(self.gsc, player, WALL_ITEM[slot]))
        self.tick(player)
        self.assert_ready(player, slot, f"bought_{slot}")


class TestGuestMeleeSlotThroughDeathLikeEvents(GuestMeleeSlotCase):
    def test_each_melee_slot_weapon_survives_a_teammate_revive(self) -> None:
        for slot in ("war_club", "boomerang", "bowie"):
            with self.subTest(slot=slot):
                self.buy(self.guest, slot)
                self.down(self.guest)
                self.assertEqual(self.slot(self.guest), slot, "a down keeps the Melee Slot")
                if slot != "bowie":
                    self.assertIs(self.guest.get_field("allow_melee"), True, "downed: the lock is released")
                self.teammate_revive(self.guest, self.host)
                self.assert_ready(self.guest, slot, f"{slot}_revived")
                self.melee_press(self.guest, slot)

    def test_each_melee_slot_weapon_survives_a_bleed_out_and_the_round_end_respawn(self) -> None:
        for map_name in ("nazi_zombie_factory", "nazi_zombie_sumpf"):
            for slot in ("war_club", "boomerang", "bowie"):
                with self.subTest(map=map_name, slot=slot):
                    self.gsc.level.set_field("script", map_name)
                    self.buy(self.guest, slot)
                    self.down(self.guest)
                    self.bleed_out(self.guest)
                    self.assertEqual(self.slot(self.guest), slot, "a spectator keeps the Melee Slot")
                    self.assertIsNot(self.guest.get_field("allow_melee"), False)
                    if slot == "war_club":
                        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", self.guest, True)
                        self.assertNotIn("bz_war_club", self.guest.weapons)
                    elif slot == "boomerang":
                        self.assertFalse(self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_boomerang_throw", self.guest))
                    self.respawn(self.guest, map_name)
                    self.assert_ready(self.guest, slot, f"{map_name}_{slot}_respawned")
                    self.melee_press(self.guest, slot)

    def test_roster_distinguishes_a_live_spectator_from_a_return_to_play(self) -> None:
        def roster():
            return self.gsc.call("maps/_bzt_agent", "bzt_agent_probe_player", self.guest)

        self.down(self.guest)
        self.assertIn("downed=1;playing=1;spectator=0", roster())
        self.bleed_out(self.guest)
        self.assertIn("alive=1;downed=0;playing=0;spectator=1", roster())
        self.guest.set_field("sessionstate", "playing")  # Before stock clears is_zombie.
        self.assertIn("playing=0;spectator=0", roster())
        self.respawn(self.guest)
        self.assertIn("alive=1;downed=0;playing=1;spectator=0", roster())

    def test_fresh_connection_reusing_the_guest_index_does_not_inherit_equipment(self) -> None:
        self.buy(self.guest, "boomerang")
        self.assertTrue(_wall_buy(self.gsc, self.guest, "portal_grenade"))
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_fire_blade_boomerang", self.guest, "bz_blade_boomerang")
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_destroy_player_entities", self.guest)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_destroy_player_hud", self.guest)
        replacement = SpecialFakeEntity("Replacement", ent_num=1, is_player=True)
        self.gsc.players[1] = replacement
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", replacement)
        self.respawn(replacement)
        self.assertEqual(self.slot(replacement), "knife")
        self.assertNotIn("bz_portal_grenade", replacement.weapons)
        self.assertIs(replacement.action_slots, UNDEFINED)
        self.assertEqual(self.hud(replacement), "")
        self.assertEqual(sum(t[0] is replacement and t[1] == "bz_special_watch_war_club_melee"
                             for t in self.gsc._threads), 1)

    def test_either_spectator_flag_blocks_the_lock_until_play_resumes(self) -> None:
        self.buy(self.guest, "war_club")
        for state, zombie, allowed in (("spectator", False, True), ("playing", True, True),
                                       (UNDEFINED, False, False), ("playing", False, False)):
            self.guest.set_field("sessionstate", state)
            self.guest.set_field("is_zombie", zombie)
            self.tick(self.guest)
            self.assertIs(self.guest.get_field("allow_melee"), allowed)

    def test_held_melee_releases_the_lock_even_before_the_button_comes_up(self) -> None:
        def held(runtime, receiver, method, args, line):
            return (True, True) if method == "meleebuttonpressed" else (False, None)

        def tick(receiver, name, args):
            if name == "wait":
                if receiver.get_field("sessionstate") == "spectator":
                    raise StopIteration
                receiver.set_field("sessionstate", "spectator")

        self.gsc.registries = (BuiltinRegistry(methods=held), *self.gsc.registries)
        self.gsc.async_driver = tick
        for player, slot in ((self.host, "war_club"), (self.guest, "boomerang")):
            with self.subTest(slot=slot):
                self.buy(player, slot)
                with self.assertRaises(StopIteration):
                    self.gsc.call_on(player, BZ_SPECIAL_MOD, "bz_special_watch_war_club_melee")
                self.assertIs(player.get_field("allow_melee"), True)

    def test_spectator_air_time_and_held_input_do_not_trigger_a_respawn_smash(self) -> None:
        p = self.guest
        self.buy(p, "war_club")
        p.on_ground = False
        p.set_field("sessionstate", "spectator")

        def tick(receiver, name, args):
            if name != "wait":
                return
            self.gsc.sim_time_ms += 50
            if self.gsc.sim_time_ms == 11000:
                p.on_ground = True
                p.set_field("sessionstate", "playing")
            if self.gsc.sim_time_ms == 11100:
                raise StopIteration

        def held(runtime, receiver, method, args, line):
            return (True, True) if method == "meleebuttonpressed" else (False, None)

        self.gsc.registries = (BuiltinRegistry(methods=held), *self.gsc.registries)
        self.gsc.async_driver = tick
        with self.assertRaises(StopIteration):
            self.gsc.call_on(p, BZ_SPECIAL_MOD, "bz_special_watch_war_club_melee")
        self.assertNotIn("bz_war_club", p.weapons)
        self.assertEqual(self.gsc.call(BZ_SPECIAL_MOD, "bz_special_war_club_landing_mode", p), "none")
        self.assert_ready(p, "war_club", "respawned")

    def test_portal_rebinds_after_respawn_even_if_stock_deleted_the_hud(self) -> None:
        p = self.guest
        self.buy(p, "war_club")
        self.assertTrue(_wall_buy(self.gsc, p, "portal_grenade"))
        self.down(p)
        self.bleed_out(p)
        p.weapons.discard("bz_portal_grenade")
        p.action_slots.clear()
        p.weapon_clips.clear()
        p.set_field("bz_special_hud", UNDEFINED)
        self.assertFalse(self.gsc.call(BZ_SPECIAL_MOD, "bz_special_sync_portal_actionslot", p))
        self.assertNotIn(2, p.action_slots)
        self.respawn(p)
        self.assertEqual(p.action_slots[2], ("weapon", "bz_portal_grenade"))
        self.assertEqual(p.weapon_clips["bz_portal_grenade"], 2)
        self.assertEqual(self.hud(p), "MELEE: WAR CLUB | PORTAL: 2")

    def test_boomerang_return_while_spectating_cannot_catch_or_relock(self) -> None:
        p = self.guest
        self.buy(p, "boomerang")
        throw = self.gsc.call(BZ_SPECIAL_MOD, "bz_special_fire_blade_boomerang", p, "bz_blade_boomerang")
        self.down(p)
        self.assertTrue(any("PLAYER_DOWNED|" in e and "boomerang_out=1" in e for e in self.gsc.emitted_events))
        self.bleed_out(p)
        result = self.gsc.call(BZ_SPECIAL_MOD, "bz_special_run_boomerang_flight", p,
                               throw.blade, throw.start_pos, throw.apex, throw.damage, throw.max_pierce)
        self.assertFalse(result.caught)
        self.assertFalse(throw.blade.move_calls, "never home in on a spectator camera")
        self.assertTrue(result.deleted)
        self.assertFalse(p.bz_boomerang_in_flight)
        self.assertTrue(p.get_field("allow_melee"))
        self.respawn(p)
        self.assert_ready(p, "boomerang", "returned")

    def test_boomerang_in_flight_at_the_down_comes_back_after_a_revive_and_after_a_respawn(self) -> None:
        self.buy(self.guest, "boomerang")
        for ending in ("revive", "respawn"):
            with self.subTest(ending=ending):
                self.gsc.call(BZ_SPECIAL_MOD, "bz_special_fire_blade_boomerang", self.guest, "bz_blade_boomerang")
                self.assertIs(self.guest.get_field("bz_boomerang_in_flight"), True)
                self.assertEqual(self.hud(self.guest), BOOMERANG_OUT)
                self.down(self.guest)
                if ending == "revive":
                    self.teammate_revive(self.guest, self.host)
                    self.assertTrue(self.guest.bz_boomerang_in_flight)
                    self.assertEqual(self.hud(self.guest), BOOMERANG_OUT)
                    self.assertTrue(self.guest.get_field("allow_melee"))
                    # The flight thread died with the down: the 2.5 s failsafe hands the blade back.
                    self.gsc.sim_time_ms += 2600
                    self.tick(self.guest)
                else:
                    self.bleed_out(self.guest)
                    self.respawn(self.guest)
                self.assertIs(self.guest.get_field("bz_boomerang_in_flight"), False)
                self.assert_ready(self.guest, "boomerang", f"boomerang_out_{ending}")
                self.melee_press(self.guest, "boomerang")

    def test_der_riese_stock_bowie_over_the_knife_is_in_the_slot_at_once_and_survives_both(self) -> None:
        """The stock wall Bowie only sets specialty_altmelee and has_altmelee (_zombiemode_bowie.gsc). Before
        #386 a Bowie bought over the knife reached the Melee Slot only at its first hit or the next Station
        UI sync, so the slot (and the wall-buy prompt's "replaces ...") still read the knife."""
        self.assertEqual(self.slot(self.guest), "knife")
        self.guest.give_perk("specialty_altmelee")
        self.guest.set_field("has_altmelee", True)
        self.tick(self.guest)
        self.assert_ready(self.guest, "bowie", "stock_bowie_bought")
        self.down(self.guest)
        self.teammate_revive(self.guest, self.host)
        self.assert_ready(self.guest, "bowie", "stock_bowie_revived")
        self.down(self.guest)
        self.bleed_out(self.guest)
        self.respawn(self.guest)
        self.assert_ready(self.guest, "bowie", "stock_bowie_respawned")

    def test_the_host_keeps_its_own_slot_while_the_guest_goes_through_it(self) -> None:
        self.buy(self.host, "war_club")
        self.buy(self.guest, "boomerang")
        self.down(self.guest)
        self.bleed_out(self.guest)
        self.respawn(self.guest)
        self.assert_ready(self.host, "war_club", "host_untouched")
        self.assert_ready(self.guest, "boomerang", "guest_respawned")


if __name__ == "__main__":
    unittest.main()
