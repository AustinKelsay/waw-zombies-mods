"""Exercise the staged pause menu and the server's real GSC state transitions."""
import unittest

from tests.test_bz_hooks_and_build import BzGscRuntime, FakeEntity, MOD_ROOT, UNDEFINED
import build_mod
import verify_hud_menus


class PauseMenu(unittest.TestCase):
    MENU = '''{ menuDef { name "other" onOpen { } }
        menuDef { name "pausedmenu" // onClose { }
            onOpen { showMenu "objectiveinfo" }
            onClose { hideMenu "objectiveinfo" }
            onEsc { close pausedmenu; }
            itemDef { action { close self; open "options_new_pc"; } }
            itemDef { action { open "popup_coop_host_quit"; } }
        } }'''

    def test_stock_waits_gate_expiry_spawn_and_both_round_boundaries(self):
        guard = "while ( IsDefined( level.coop_held ) ) { wait( 0.05 ); }"
        script = "\tai = spawn_zombie( point );\r\n\tround_wait();\r\n\tlevel.round_number++;\r\n"
        result = build_mod.patch_round_pause(script)
        self.assertIn(guard + "\r\n\tai = spawn_zombie", result)
        self.assertIn("round_wait();\r\n\t" + guard, result)
        self.assertIn(guard + "\r\n\tlevel.round_number++;", result)
        other = b"other()\n{\n\twait 15;\n}\n"
        stock = b"powerup_timeout()\n{\n\twait 15;\n\twait 0.25;\n}\n"
        result = build_mod.patch_powerup_pause(other + stock)
        self.assertTrue(result.startswith(other))
        self.assertEqual(result.count(guard.encode()), 2)

    def test_handlers(self):
        patch = build_mod.patch_pause_menu
        result = patch(self.MENU)
        self.assertEqual(patch(result), result)
        self.assertFalse(verify_hud_menus.validate_menu_braces(result, filename="objective_info.menu"))
        for event, action in (("onOpen", "on"), ("onClose", "off")):
            command = f'scriptMenuResponse "bz_pause_{action}";'
            self.assertEqual(result.count(command), 1)
            self.assertIn(event + ' {\n\t\t\t' + command, result)
        self.assertIn('name "other" onOpen { }', result)
        self.assertIn('close self; open "options_new_pc";', result)
        self.assertIn('open "popup_coop_host_quit";', result)
        for broken in (self.MENU[:-1], self.MENU.replace("onClose", "onFocus"), self.MENU * 2):
            with self.assertRaises(ValueError):
                patch(broken)


class PauseRuntime(BzGscRuntime):
    def _exec_method(self, receiver, method, args, line):
        if method == "freezecontrols":
            receiver.set_field("frozen", args[0])
            return
        return super()._exec_method(receiver, method, args, line)


class MutualPause(unittest.TestCase):
    def setUp(self):
        self.rt = PauseRuntime(MOD_ROOT)
        self.a, self.b = FakeEntity("Host"), FakeEntity("Guest", 1)
        self.bot = FakeEntity("Bot", 2)
        self.bot.set_field("isbot", True)
        self.rt.players.extend([self.a, self.b, self.bot, FakeEntity("Companion", 3, False)])

    def call(self, name, *args):
        return self.rt.call("maps/_coop_pause", name, *args)

    def vote(self, player, action="on"):
        self.call("response", player, "-1", "bz_pause_" + action)

    def test_solo_and_unrelated_menus(self):
        self.call("response", self.a, "bz_station_class", "bz_pause_on")
        self.vote(self.bot)
        self.rt.players.remove(self.b)
        self.vote(self.a)
        self.assertFalse(self.rt.emitted_events)
        self.assertFalse(self.rt.hud_elems)

    def test_all_modes_and_maps(self):
        for mode in range(4):
            for name in ("prototype", "asylum", "sumpf", "factory", "kinodertoten"):
                with self.subTest(mode=mode, name=name):
                    self.rt.dvars.set("mapname", name if name == "kinodertoten" else "nazi_zombie_" + name)
                    for key, on in (("bz_enabled", mode > 0), ("gauntlet_enabled", mode >= 2),
                                    ("gauntlet_roguelite", mode == 3)):
                        self.rt.dvars.set(key, str(int(on)))
                    self.vote(self.a)
                    self.assertFalse(self.rt.level.coop_held)
                    self.assertIn("state=request;paused=1;humans=2", self.rt.emitted_events[-1])
                    self.vote(self.b)
                    self.assertTrue(self.a.frozen)
                    self.assertTrue(self.b.frozen)
                    self.assertFalse(self.bot.frozen)
                    self.assertIn("state=paused;paused=2", self.rt.emitted_events[-1])
                    self.vote(self.a, "off")
                    self.assertTrue(self.rt.level.coop_held)
                    self.assertIn("state=waiting;paused=1", self.rt.emitted_events[-1])
                    self.vote(self.b, "off")
                    self.assertTrue(self.rt.level.coop_held)
                    self.call("refresh", self.rt.sim_time_ms + 1500)
                    self.assertFalse(self.a.frozen)
                    self.assertFalse(self.b.frozen)
                    self.assertIn("state=resumed;paused=0", self.rt.emitted_events[-1])
                    self.assertTrue(all(h.destroyed for h in self.rt.hud_elems))

    def test_disconnect_and_end_cleanup_preserve_other_owners(self):
        self.b.set_field("teleport_origin", True)
        self.b.set_field("frozen", True)
        for reason in ("disconnect", "end_game", "stage_clear", "intermission"):
            self.rt.level.set_field("coop_stopped", False)
            self.vote(self.a)
            self.vote(self.b)
            self.assertTrue(self.rt.level.coop_held)
            if reason == "disconnect":
                self.call("leave", self.b)
                self.b.set_field("coop_left", False)
            else:
                self.call("stop", reason)
            self.assertFalse(self.rt.level.coop_held)
            self.assertFalse(self.a.frozen)
            self.assertTrue(self.b.frozen)
            self.assertTrue(all(h.destroyed for h in self.rt.hud_elems))

    def test_same_frame_popup_close_has_an_independent_listener(self):
        source = (MOD_ROOT / "maps/_coop_pause.gsc").read_text()
        self.assertIn('p thread watch_release();', source)
        self.assertIn('self waittillmatch( "menuresponse", "-1", "bz_pause_off" );', source)
        self.assertIn("waittillframeend;", source)
        self.vote(self.a)
        self.vote(self.a, "off")
        self.vote(self.a, "off")
        self.assertFalse(self.a.coop_menu)
        self.assertFalse(self.rt.live_hud_elems)
        self.assertEqual(len(self.rt.emitted_events), 2)

    def test_request_cancel_and_reopen_during_resume(self):
        self.vote(self.a)
        self.assertIn("WAITING FOR TEAMMATES", self.a.coop_hud.current_text)
        self.assertIn("Press ESC", self.b.coop_hud.current_text)
        self.vote(self.a, "off")
        self.assertIn("state=cancelled", self.rt.emitted_events[-1])
        self.assertFalse(self.rt.live_hud_elems)
        self.vote(self.a)
        self.vote(self.b)
        self.vote(self.b, "off")
        self.vote(self.a, "off")
        self.call("refresh", self.rt.sim_time_ms + 1499)
        self.assertTrue(self.a.frozen)
        self.vote(self.b)
        self.call("refresh", self.rt.sim_time_ms + 3000)
        self.assertTrue(self.a.frozen)
        self.assertIn("1/2 ready", self.a.coop_hud.current_text)
        self.call("stop", "gauntlet_stage_clear")
        self.vote(self.a)
        self.assertFalse(self.rt.live_hud_elems)

    def test_control_handback_during_pause(self):
        self.b.set_field("teleport_origin", (0, 0, 0))
        self.vote(self.a)
        self.vote(self.b)
        self.assertFalse(self.b.coop_frozen)
        self.b.set_field("teleport_origin", UNDEFINED)
        self.call("refresh", self.rt.sim_time_ms + 50)
        self.assertTrue(self.b.frozen)
        self.call("stop", "end_game")
        self.assertFalse(self.b.frozen)

    def test_kino_return_trip_takes_then_releases_freeze_during_hold(self):
        self.vote(self.a)
        self.vote(self.b)
        self.b.set_field("teleport_origin", (0, 0, 0))
        self.call("refresh", 50)
        self.assertFalse(self.b.coop_frozen)
        self.assertTrue(self.b.frozen)
        self.b.set_field("teleport_origin", UNDEFINED)
        self.b.set_field("frozen", False)  # UGX unfreezes at the mainframe.
        self.call("refresh", 2050)
        self.assertTrue(self.b.frozen)
        self.call("stop", "end_game")
        self.assertFalse(self.b.frozen)

    def test_last_voter_disconnect_with_three_players(self):
        third = FakeEntity("Third", 4)
        self.rt.players.append(third)
        self.rt.level.set_field("overridePlayerDamage", "prior")
        for p in (self.a, self.b, third):
            self.vote(p)
        self.assertNotEqual(self.rt.level.overridePlayerDamage, "prior")
        self.assertEqual(self.call("block_damage"), 0)
        for p in (self.a, self.b):
            self.vote(p, "off")
        self.call("leave", third)
        self.assertTrue(third.coop_left)
        self.assertFalse(third.frozen)
        self.call("refresh", self.rt.sim_time_ms + 1500)
        self.assertEqual(self.rt.level.overridePlayerDamage, "prior")
        self.assertFalse(self.rt.live_hud_elems)

    def test_enemy_rate_is_saved_once_and_restored(self):
        from tests.gsc_runtime import GscArray
        from unittest.mock import patch
        actors = [FakeEntity("zombie", 9, False), FakeEntity("dog", 10, False)]
        for actor, rate in zip(actors, (0.4, 1.25)):
            actor.set_field("origin", (10, 20, 30))
            actor.set_field("moveplaybackrate", rate)
        builtin = self.rt._call_builtin

        def with_actors(name, args, line):
            if name == "getaispeciesarray":
                return True, GscArray(actors)
            return builtin(name, args, line)

        with patch.object(self.rt, "_call_builtin", side_effect=with_actors):
            self.vote(self.a)
            self.vote(self.b)
            self.call("hold_enemies", True)
            self.assertEqual([z.moveplaybackrate for z in actors], [0.01, 0.01])
            self.call("stop", "end_game")
            self.assertEqual([z.moveplaybackrate for z in actors], [0.4, 1.25])

    def test_stock_and_kino_boot_before_mode_return(self):
        bootstrap = (MOD_ROOT / "maps/_gauntlet_bootstrap.gsc").read_text()
        self.assertLess(bootstrap.index(r"maps\_coop_pause::init()"), bootstrap.index("if ( !enabled )"))
        kino = (MOD_ROOT / "maps/createfx/kinodertoten_fx.gsc").read_text()
        self.assertIn(r"maps\_gauntlet_bootstrap::post_zombiemode_init()", kino)
        self.assertIn(r"maps\_coop_pause::init()", kino)
        self.assertIn("rawfile,maps/_coop_pause.gsc", (MOD_ROOT / "mod.csv").read_text())
