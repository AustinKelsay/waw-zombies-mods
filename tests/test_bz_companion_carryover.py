"""Offline contract suite for Zombie Gauntlet Companion carryover across Stage Transitions.

Runs the real `_bz_companions.gsc`, `_bz_gauntlet_bridge.gsc`, `_gauntlet_mode.gsc` and
`_gauntlet_state.gsc` over one dvar store: what a Stage saves, the next Stock Map redeploys.
  - Owner, count and weapon tier persist; health, weapons and bodies are the new map's.
  - Downed Companions and bled-out owners keep the squad; a pending restore keeps the ledger.
  - The squad cap holds on the new map. A malformed record deploys nothing it should not.
  - Team Wipe, Run Reset and a fresh Run clear the ledger; a disconnect checkpoints it.
  - A rejected model ends only the redeploy's own thread.
"""

from __future__ import annotations

import unittest

from tests.gsc_runtime import FakeDvarStore, GscRuntimeError, UNDEFINED
from tests.test_bz_companion_tiers import TIER_WEAPONS, _squad_huds, _upgrade
from tests.test_bz_companions import BZ_COMPANIONS_MOD, MOD_ROOT, _companions, _hire, _script_models
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD
from tests.test_bz_special_weapons import SpecialFakeEntity, SpecialWeaponsGscRuntime
from tests.test_gauntlet_bz_integration import BRIDGE_MOD, GAUNTLET_MODE_MOD, GAUNTLET_STATE_MOD

LEDGER = "gauntlet_bz_companions"
NACHT, VERRUCKT, SUMPF, FACTORY = MAPS = ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory")


class Runtime(SpecialWeaponsGscRuntime):
    """Adds the engine calls the Gauntlet ledger needs; `waittill("disconnect")` runs ``on_wait`` and returns."""

    on_wait = None

    def _exec_method(self, receiver, method, args, line):
        name = method.lower()
        if name == "getguid":
            return receiver.get_field("guid") or ""
        if name == "waittill" and args == ["disconnect"]:
            if self.on_wait:
                self.on_wait()
            self._current_self = UNDEFINED
            return UNDEFINED
        return super()._exec_method(receiver, method, args, line)


def _dvars() -> FakeDvarStore:
    dvars = FakeDvarStore()
    dvars.set("gauntlet_enabled", "1")
    return dvars


def _stage(dvars: FakeDvarStore, map_name: str) -> Runtime:
    gsc = Runtime(MOD_ROOT, dvars)
    gsc.level.set_field("script", map_name)
    gsc.level.set_field("round_number", 1)
    gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
    gsc.call(BZ_HOOKS_MOD, "bz_init")
    return gsc


def _player(gsc: Runtime, guid: str, *, x: float = 0.0, listed: bool = True) -> SpecialFakeEntity:
    p = SpecialFakeEntity(f"P{guid}", ent_num=int(guid), is_player=True)
    for field, value in (("guid", guid), ("sessionstate", "playing"), ("initialized", True), ("score", 50000)):
        p.set_field(field, value)
    p.set_pos(x, 0.0, 0.0)
    p.set_angles(0.0, 0.0, 0.0)
    if listed:
        gsc.players.append(p)
    gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", p)
    return p


def _run_redeploys(gsc: Runtime) -> int:
    """Runs the recorded redeploy threads; returns how many there were."""
    todo = [t for t in gsc.thread_intents if "bz_companions_restore" in t[1]]
    for entry in todo:
        gsc.thread_intents.remove(entry)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_restore", *entry[2])
    return len(todo)


def _threads(gsc: Runtime) -> list[tuple]:
    return [(who, name, tuple(args)) for who, name, args in gsc.thread_intents]


def _restore(gsc: Runtime, player, map_name: str) -> int:
    gsc.call(BRIDGE_MOD, "restore_player_bz_state", player, map_name)
    return _run_redeploys(gsc)


def _save(gsc: Runtime, map_name: str) -> None:
    gsc.call(GAUNTLET_MODE_MOD, "snapshot_all_players_points", map_name)


def _tiers(gsc: Runtime, owner=None) -> list[int]:
    return [c.get_field("bz_tier") for c in _companions(gsc) if owner is None or c.get_field("bz_owner") is owner]


def _carryovers(gsc: Runtime) -> list[dict[str, str]]:
    rows = [e.split("|", 2)[2] for e in gsc.emitted_events if e.startswith("BZ_EVENT|COMPANION_CARRYOVER|")]
    return [dict(kv.split("=", 1) for kv in row.split(";")) for row in rows]


class TestRoundTrip(unittest.TestCase):
    def test_squad_survives_every_map_to_map_transition_with_its_tiers(self) -> None:
        for source_map in MAPS:
            for dest_map in MAPS:
                with self.subTest(source=source_map, dest=dest_map):
                    dvars = _dvars()
                    gsc = _stage(dvars, source_map)
                    player = _player(gsc, "7")
                    for _ in range(3):
                        _hire(gsc, player)
                    player.set_field("score", 50000)
                    for row, buys in ((1, 3), (3, 1)):
                        for _ in range(buys):
                            self.assertEqual(_upgrade(gsc, player, row), "ok")
                    for comp in _companions(gsc):
                        comp.set_field("bz_health", 40)
                    _save(gsc, source_map)
                    self.assertEqual(dvars.get(LEDGER), "g_7=3:1,0:2,1:3")

                    gsc = _stage(dvars, dest_map)
                    player = _player(gsc, "7", x=900.0)
                    player.set_field("score", 1234)
                    self.assertEqual(_restore(gsc, player, dest_map), 1)
                    comps = _companions(gsc)
                    self.assertEqual(_tiers(gsc, player), [3, 0, 1])
                    weapons = [TIER_WEAPONS[dest_map][t] for t in (3, 0, 1)]
                    self.assertEqual([c.get_field("bz_weapon") for c in comps], weapons)
                    for comp, weapon in zip(comps, weapons):
                        self.assertEqual(comp.get_field("bz_health"), 400)
                        self.assertFalse(comp.get_field("bz_down"))
                        self.assertLess(abs(float(comp.get_pos()[0]) - 900.0), 120.0)
                        self.assertEqual([m for m, tag in comp.attachments if tag == "tag_weapon_right"], [f"weapon_{weapon}"])
                        self.assertEqual((comp.contents, comp.not_solid), (0, True))
                    self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 3: WONDER RIFLE SMG - FIRE AT WILL"])
                    self.assertIn("Squad 4/4", player.client_dvars["ui_bz_companion_status"])
                    self.assertEqual(player.get_field("score"), 1234)  # nobody is hired twice
                    self.assertEqual(_carryovers(gsc), [{"player": "P7", "map": dest_map, "saved": "3:1,0:2,1:3", "restored": "WONDER,RIFLE,SMG", "dropped": "0"}])
                    # And the next Stage Clear saves the same squad again.
                    _save(gsc, dest_map)
                    self.assertEqual(dvars.get(LEDGER), "g_7=3:1,0:2,1:3")

    def test_restored_companions_follow_fight_and_upgrade(self) -> None:
        dvars = _dvars()
        dvars.set(LEDGER, "g_7=1:1")
        gsc = _stage(dvars, FACTORY)
        player = _player(gsc, "7")
        _restore(gsc, player, FACTORY)
        (comp,) = _companions(gsc)
        self.assertTrue(any(t[0] is comp and "bz_companions_think" in t[1] for t in gsc.thread_intents))
        self.assertTrue(any("bz_companions_threat_loop" in t[1] for t in gsc.thread_intents))
        zombie = SpecialFakeEntity("Z", ent_num=50, is_player=False)
        x, y, _ = comp.get_pos()
        zombie.set_pos(float(x) + 300.0, float(y), 0.0)
        zombie.set_field("health", 500)
        gsc.ai_enemies.append(zombie)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 4700)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 5000)
        self.assertEqual([(b["weapon"], b["owner"]) for b in gsc.magic_bullets], [("zombie_thompson", player)])
        self.assertEqual(_upgrade(gsc, player), "ok")
        self.assertEqual(_tiers(gsc), [2])

    def test_each_owner_gets_their_own_companions_back(self) -> None:
        dvars = _dvars()
        gsc = _stage(dvars, NACHT)
        p1, p2 = _player(gsc, "1"), _player(gsc, "2", x=500.0)
        _hire(gsc, p1)
        _hire(gsc, p2)
        _upgrade(gsc, p2)
        _save(gsc, NACHT)
        self.assertEqual(dvars.get(LEDGER), "g_1=0:1;g_2=1:2")
        gsc = _stage(dvars, SUMPF)
        p2, p1 = _player(gsc, "2"), _player(gsc, "1", x=500.0)  # the new lobby's order differs
        for p in (p2, p1):
            _restore(gsc, p, SUMPF)
        self.assertEqual((_tiers(gsc, p1), _tiers(gsc, p2)), ([0], [1]))
        self.assertEqual(sorted(h.current_text for h in _squad_huds(gsc)), ["SQUAD 1: RIFLE - FIRE AT WILL", "SQUAD 1: SMG - FIRE AT WILL"])

    def test_redeploys_once_per_stage(self) -> None:
        dvars = _dvars()
        dvars.set(LEDGER, "g_7=0:1")
        gsc = _stage(dvars, VERRUCKT)
        player = _player(gsc, "7")
        self.assertEqual([_restore(gsc, player, VERRUCKT) for _ in range(3)], [1, 0, 0])
        self.assertEqual(len(_companions(gsc)), 1)

    def test_no_companions_leaves_no_entry_and_no_event(self) -> None:
        dvars = _dvars()
        dvars.set(LEDGER, "g_7=2:1,2:2")
        gsc = _stage(dvars, NACHT)
        player = _player(gsc, "7")
        player.set_field("gauntlet_bz_restored", True)  # this Stage's squad is gone
        _save(gsc, NACHT)
        self.assertEqual(dvars.get(LEDGER), "")
        gsc = _stage(dvars, SUMPF)
        self.assertEqual(_restore(gsc, _player(gsc, "7"), SUMPF), 0)
        self.assertEqual(_carryovers(gsc), [])

    def test_four_owner_ledger_is_far_below_the_dvar_limit(self) -> None:
        dvars = _dvars()
        gsc = _stage(dvars, NACHT)
        for i in range(4):
            gsc.call(BRIDGE_MOD, "record_player_bz_state", f"7656119826385510{i}", f"P{i}", "", "", "", "3:101,3:102,3:103")
        self.assertLess(len(dvars.get(LEDGER)), 250)


class TestOwnersAndDowns(unittest.TestCase):
    def test_downed_companions_come_back_standing(self) -> None:
        dvars = _dvars()
        gsc = _stage(dvars, NACHT)
        player = _player(gsc, "7")
        _hire(gsc, player)
        _upgrade(gsc, player)
        (comp,) = _companions(gsc)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_damage", comp, 400, "test")
        self.assertTrue(comp.get_field("bz_down"))
        _save(gsc, NACHT)
        gsc = _stage(dvars, SUMPF)
        _restore(gsc, _player(gsc, "7"), SUMPF)
        (comp,) = _companions(gsc)
        self.assertEqual((comp.get_field("bz_tier"), comp.get_field("bz_down"), comp.get_field("bz_health")), (1, False, 400))

    def test_bled_out_owner_keeps_the_squad_but_not_the_perks(self) -> None:
        dvars = _dvars()
        gsc = _stage(dvars, NACHT)
        player = _player(gsc, "7")
        _hire(gsc, player)
        player.set_field("sessionstate", "spectator")
        dvars.set("gauntlet_bz_perks", "g_7=su|-|-")
        _save(gsc, NACHT)
        self.assertEqual(dvars.get(LEDGER), "g_7=0:1")
        self.assertEqual(dvars.get("gauntlet_bz_perks"), "")

    def test_spectating_owner_waits_for_spawn_and_a_checkpoint_keeps_the_entry(self) -> None:
        dvars = _dvars()
        dvars.set(LEDGER, "g_7=2:1,0:2")
        gsc = _stage(dvars, SUMPF)
        player = _player(gsc, "7")
        player.set_field("sessionstate", "spectator")
        self.assertEqual(_restore(gsc, player, SUMPF), 0)
        self.assertEqual(_script_models(gsc), [])
        gsc.call(GAUNTLET_MODE_MOD, "checkpoint_all_players_points")
        self.assertEqual(dvars.get(LEDGER), "g_7=2:1,0:2")
        player.set_field("sessionstate", "playing")
        self.assertEqual(_restore(gsc, player, SUMPF), 1)
        self.assertEqual(_tiers(gsc, player), [2, 0])

    def test_disconnect_before_restore_keeps_the_entry_and_after_it_checkpoints(self) -> None:
        dvars = _dvars()
        dvars.set(LEDGER, "g_7=2:1,0:2")
        gsc = _stage(dvars, SUMPF)
        player = _player(gsc, "7")
        gsc.call_on(player, GAUNTLET_MODE_MOD, "watch_player_disconnect")
        self.assertEqual(dvars.get(LEDGER), "g_7=2:1,0:2")
        _restore(gsc, player, SUMPF)
        _upgrade(gsc, player, 2)
        gsc.call_on(player, GAUNTLET_MODE_MOD, "watch_player_disconnect")
        self.assertEqual(dvars.get(LEDGER), "g_7=2:1,1:2")

    def test_disconnect_checkpoints_what_the_monitor_saw_after_the_restore(self) -> None:
        """Production order: the watcher starts before the restore, so only the 0.5 s monitor sees the squad."""
        dvars = _dvars()
        dvars.set(LEDGER, "g_7=2:1")
        gsc = _stage(dvars, SUMPF)
        player = _player(gsc, "7")

        class StopLoop(Exception):
            pass

        def play_then_drop():
            (_, _, (cache,)), = [t for t in gsc.thread_intents if "monitor_player_score_cache" in t[1]]
            _restore(gsc, player, SUMPF)
            _hire(gsc, player)

            def stop(receiver, name, args):
                if name == "wait":
                    raise StopLoop

            gsc.async_driver = stop
            with self.assertRaises(StopLoop):
                gsc.call_on(player, GAUNTLET_MODE_MOD, "monitor_player_score_cache", cache)
            gsc.async_driver = None
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_on_owner_disconnect", player)  # squad already released

        gsc.on_wait = play_then_drop
        gsc.call_on(player, GAUNTLET_MODE_MOD, "watch_player_disconnect")
        self.assertEqual(dvars.get(LEDGER), "g_7=2:1,0:2")

    def test_rejoining_owner_gets_the_squad_back_in_the_same_stage(self) -> None:
        dvars = _dvars()
        gsc = _stage(dvars, SUMPF)
        host, guest = _player(gsc, "1"), _player(gsc, "2", x=500.0)
        guest.set_field("gauntlet_bz_restored", True)
        _hire(gsc, guest)
        gsc.call_on(guest, GAUNTLET_MODE_MOD, "watch_player_disconnect")
        gsc.players.remove(guest)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_on_owner_disconnect", guest)
        self.assertEqual(_companions(gsc), [])
        _save(gsc, SUMPF)  # the host's save leaves the absent player's entry alone
        back = _player(gsc, "2", x=500.0)
        _restore(gsc, back, SUMPF)
        self.assertEqual(_tiers(gsc, back), [0])
        self.assertEqual(_tiers(gsc, host), [])


class TestCapAndBadRecords(unittest.TestCase):
    def test_restore_respects_the_squad_cap_and_tells_the_owner(self) -> None:
        for others, kept in ((1, 2), (2, 1), (3, 0)):
            with self.subTest(other_players=others):
                dvars = _dvars()
                dvars.set(LEDGER, "g_1=3:1,2:2,1:3")
                gsc = _stage(dvars, FACTORY)
                owner = _player(gsc, "1")
                for i in range(others):
                    _player(gsc, str(i + 2), x=300.0 * (i + 1))
                _restore(gsc, owner, FACTORY)
                self.assertEqual(_tiers(gsc, owner), [3, 2, 1][:kept])  # newest dropped first
                (event,) = _carryovers(gsc)
                self.assertEqual(event["dropped"], str(3 - kept))
                self.assertEqual(event["restored"], ",".join(("WONDER", "LMG", "SMG")[:kept]) or "none")
                notice = {1: "1 Companion was left behind", 2: "2 Companions were left behind", 3: "3 Companions were left behind"}
                # Later, when the owner can see it: the Stage is still starting.
                self.assertIn((owner, r"maps\_bz_hooks::bz_tell_after_spawn_in", (notice[3 - kept],)), _threads(gsc))
                # Dropped for good: the next save stores what is there.
                _save(gsc, FACTORY)
                self.assertEqual(dvars.get(LEDGER), "g_1=" + ",".join(("3:1", "2:2", "1:3")[:kept]) if kept else "")

    def test_a_joiner_after_the_restore_dismisses_the_newest(self) -> None:
        dvars = _dvars()
        dvars.set(LEDGER, "g_1=3:1,2:2,1:3")
        gsc = _stage(dvars, FACTORY)
        owner = _player(gsc, "1")
        _restore(gsc, owner, FACTORY)
        _player(gsc, "2", listed=False)
        self.assertEqual(_tiers(gsc, owner), [3, 2])

    def test_newest_hire_leaves_first_whoever_owns_it_and_whoever_spawns_first(self) -> None:
        """P2 hired a Wonder before P1 hired a Rifle: the Rifle is the newest in every order of events."""
        for order in ((0, 1), (1, 0)):
            for join in ("lobby", "after"):
                with self.subTest(spawn_order=order, third_player=join):
                    dvars = _dvars()
                    dvars.set(LEDGER, "g_1=0:2;g_2=3:1")
                    gsc = _stage(dvars, FACTORY)
                    owners = [_player(gsc, "1"), _player(gsc, "2", x=500.0)]
                    if join == "lobby":
                        _player(gsc, "3", x=900.0)
                    for i in order:
                        _restore(gsc, owners[i], FACTORY)
                    if join == "after":
                        _player(gsc, "3", x=900.0)
                    self.assertEqual((_tiers(gsc, owners[0]), _tiers(gsc, owners[1])), ([], [3]))

    def test_hires_on_the_new_stage_are_newer_than_every_carried_companion(self) -> None:
        dvars = _dvars()
        dvars.set(LEDGER, "g_2=3:7;g_1=0:4")
        gsc = _stage(dvars, FACTORY)
        p1, p2 = _player(gsc, "1"), _player(gsc, "2", x=500.0)
        _restore(gsc, p1, FACTORY)
        _hire(gsc, p1)  # takes the slot of P2's Companion before P2 spawned
        self.assertEqual([c.get_field("bz_companion_id") for c in _companions(gsc)], [4, 8])
        _restore(gsc, p2, FACTORY)
        self.assertEqual((_tiers(gsc, p1), _tiers(gsc, p2)), ([0], [3]))
        self.assertTrue(any(who is p1 and "left the squad" in text for who, text in gsc.player_prints))

    def test_rejoining_owner_displaces_hires_made_while_away(self) -> None:
        dvars = _dvars()
        dvars.set(LEDGER, "g_2=3:1")
        gsc = _stage(dvars, SUMPF)
        p1 = _player(gsc, "1")
        for _ in range(3):
            _hire(gsc, p1)
        p2 = _player(gsc, "2", x=500.0)
        _restore(gsc, p2, SUMPF)
        self.assertEqual((_tiers(gsc, p1), _tiers(gsc, p2)), ([0], [3]))

    def test_enhanced_mode_numbers_hires_from_one_whatever_the_ledger_says(self) -> None:
        dvars = FakeDvarStore()
        for gate in ("bz_enabled", "bz_companions_enabled"):
            dvars.set(gate, "1")
        dvars.set(LEDGER, "g_2=3:7")
        gsc = _stage(dvars, NACHT)
        _hire(gsc, _player(gsc, "1"))
        self.assertEqual([c.get_field("bz_companion_id") for c in _companions(gsc)], [1])

    def test_malformed_tokens_are_skipped(self) -> None:
        for raw, tiers in (
            ("4:1", []), ("-1:1", []), ("x:1", []), ("01:1", []), ("1.5:1", []), (",,", []), ("wonder", []), ("1", []),
            ("1:", []), ("1:0", []), ("1:-2", []), ("1:x", []), ("1::2", []), ("1:2:3", []), (":1", []),
            ("9:1,1:2,zz,2:3", [1, 2]), ("3:1,3:2,3:3,3:4,3:5", [3, 3, 3]),
        ):
            with self.subTest(raw=raw):
                dvars = _dvars()
                dvars.set(LEDGER, f"g_7={raw}")
                gsc = _stage(dvars, FACTORY)
                _restore(gsc, _player(gsc, "7"), FACTORY)
                self.assertEqual(_tiers(gsc), tiers)

    def test_rejected_model_ends_only_its_own_thread(self) -> None:
        dvars = _dvars()
        dvars.set(LEDGER, "g_7=0:1")
        gsc = _stage(dvars, FACTORY)
        player = _player(gsc, "7")
        real = gsc._exec_method

        def reject(receiver, method, args, line):
            if method.lower() == "attach":
                raise GscRuntimeError("Attach rejected")
            return real(receiver, method, args, line)

        gsc._exec_method = reject
        # round_start() waits on this call: it must return, and have restored everything else.
        self.assertTrue(gsc.call(BRIDGE_MOD, "restore_player_bz_state", player, FACTORY))
        self.assertTrue(player.get_field("gauntlet_bz_restored"))
        with self.assertRaisesRegex(GscRuntimeError, "Attach rejected"):
            _run_redeploys(gsc)
        self.assertEqual(_companions(gsc), [])


class TestLedgerIsCleared(unittest.TestCase):
    def test_wipe_reset_and_fresh_run_clear_the_ledger(self) -> None:
        for mod, fn, args in (
            ("maps\\_gauntlet_wipe", "clear_all_run_dvars", ()),
            (GAUNTLET_STATE_MOD, "clear_run_state", ()),
            (GAUNTLET_STATE_MOD, "init_fresh_run", ("run_2",)),
            (BRIDGE_MOD, "clear_bz_gauntlet_dvars", ()),
        ):
            with self.subTest(fn=fn):
                dvars = _dvars()
                dvars.set(LEDGER, "g_7=3:1")
                gsc = _stage(dvars, NACHT)
                gsc.call(mod, fn, *args)
                self.assertEqual(dvars.get(LEDGER), "")
                self.assertEqual(_restore(gsc, _player(gsc, "7"), NACHT), 0)
                self.assertEqual(_script_models(gsc), [])

    def test_end_game_removes_every_companion_and_hud_in_the_gauntlet(self) -> None:
        dvars = _dvars()
        dvars.set(LEDGER, "g_7=3:1,0:2")
        gsc = _stage(dvars, NACHT)
        _restore(gsc, _player(gsc, "7"), NACHT)
        gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertEqual((_companions(gsc), _script_models(gsc), _squad_huds(gsc)), ([], [], []))
        self.assertTrue(any("COMPANION_CLEANUP|removed=2" in e for e in gsc.emitted_events))

    def test_enhanced_mode_never_writes_the_ledger(self) -> None:
        dvars = FakeDvarStore()
        for gate in ("bz_enabled", "bz_companions_enabled"):
            dvars.set(gate, "1")
        gsc = _stage(dvars, NACHT)
        _hire(gsc, _player(gsc, "7"))
        gsc.call(BZ_HOOKS_MOD, "bz_on_round_start", 2)
        gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertEqual(dvars.get(LEDGER), "")


if __name__ == "__main__":
    unittest.main()
