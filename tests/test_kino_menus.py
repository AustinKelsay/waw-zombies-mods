"""Exercise the optional map through the staged frontend, without game files."""
from itertools import product

from tests.test_bz_companions_enhanced import CLASSIC, ENHANCED, GAUNTLET, START_MAPS, MenuSession

KINO = "kinodertoten"
MODES = {ENHANCED: "ENHANCED MODE", GAUNTLET: "ZOMBIE GAUNTLET", 3: "GAUNTLET ROGUELITE"}


class TestKinoMenus(MenuSession):
    def test_solo_pickers_launch_with_the_selected_rules(self):
        for mode, name in product(MODES, (*START_MAPS, KINO)):
            with self.subTest(mode=mode, map=name):
                menus = self.session(bz_kino_installed="1", gauntlet_next_map="stale")
                menus.button("main.menu", MODES[mode])
                self.assertEqual(menus.maps, [])
                menus.choose_start_map(name)
                if name == KINO:
                    self.assertEqual(menus.maps, [])
                    self.assertEqual(menus.dvars.get("bz_kino_request"), "solo")
                else:
                    self.assertEqual(menus.maps, [name])
                self.assert_mode(menus, min(mode, GAUNTLET))
                self.assertEqual(menus.dvars.get("gauntlet_roguelite"), str(int(mode == 3)))
                self.assertEqual(menus.dvars.get("gauntlet_next_map"), "")

    def test_levels_enhanced_kino(self):
        menus = self.session(bz_kino_installed="1", gauntlet_roguelite="1")
        menus.button("levels.menu", "ENHANCED: KINO")
        self.assertEqual(menus.dvars.get("bz_kino_request"), "solo")
        self.assert_mode(menus, ENHANCED)
        self.assertEqual(menus.dvars.get("gauntlet_roguelite"), "0")

    def test_host_can_apply_all_five_maps_and_change_selection(self):
        for mode, name in product(MODES, (*START_MAPS, KINO)):
            with self.subTest(mode=mode, map=name):
                menus = self.session(bz_kino_installed="1")
                menus.open_coop_setup()
                menus.select_mode(mode)
                menus.choose_coop_start_map(KINO)
                menus.choose_coop_start_map(name)
                # Stock acceptServerSettings may put the feeder's map back.
                menus.dvars.set("ui_mapname", "mak")
                menus.accept_coop_setup()
                self.assertEqual(menus.dvars.get("ui_mapname"), name)
                self.assert_mode(menus, min(mode, GAUNTLET))
                self.assertEqual(menus.dvars.get("gauntlet_roguelite"), str(int(mode == 3)))
                if mode != ENHANCED:
                    for action in ("GAUNTLET_COOP_LOBBY_RESTORE_ACTION", "GAUNTLET_COOP_FRESH_LOCK_ACTION"):
                        menus.dvars.set("ui_mapname", "mak")
                        menus.run(action)
                        self.assertEqual(menus.dvars.get("ui_mapname"), name)

    def test_queued_map_overrides_start_map_in_both_directions(self):
        for start, target in ((START_MAPS[1], KINO), (KINO, START_MAPS[1])):
            menus = self.session(bz_kino_installed="1", gauntlet_enabled="1", gauntlet_start_map=start,
                                 gauntlet_next_map=target, gauntlet_pending_transition="1")
            for action in ("GAUNTLET_COOP_LOBBY_RESTORE_ACTION", "GAUNTLET_COOP_QUEUED_START_ACTION"):
                menus.dvars.set("ui_mapname", "mak")
                menus.run(action)
                self.assertEqual(menus.dvars.get("ui_mapname"), target)
                self.assertEqual(menus.dvars.get("gauntlet_start_map"), start)
                self.assertEqual(menus.dvars.get("gauntlet_pending_transition"), "1")
            with self.assertRaises(AssertionError):
                menus.choose_coop_start_map(KINO)

    def test_flag_is_required_even_with_stale_selection(self):
        for flag in ("", "0", "2"):
            menus = self.session(bz_kino_installed=flag, gauntlet_start_map=KINO, gauntlet_next_map=KINO,
                                 bz_kino_target=KINO)
            menus.button("main.menu", "ENHANCED MODE")
            self.assertEqual(menus.maps, [START_MAPS[-1]])
            with self.assertRaises(AssertionError):
                menus.button("levels.menu", "ENHANCED: KINO")
            menus.button("main.menu", "ZOMBIE GAUNTLET")
            with self.assertRaises(AssertionError):
                menus.choose_start_map(KINO)
            menus.dvars.set("gauntlet_enabled", "1")
            for action in ("GAUNTLET_COOP_LOBBY_RESTORE_ACTION", "GAUNTLET_COOP_QUEUED_START_ACTION",
                           "GAUNTLET_COOP_FRESH_LOCK_ACTION"):
                menus.dvars.set("gauntlet_next_map", KINO)
                menus.run(action)
                self.assertNotEqual(menus.dvars.get("ui_mapname"), KINO)
            for mode in MODES:
                menus.select_mode(mode)
                with self.assertRaises(AssertionError):
                    menus.choose_coop_start_map(KINO)

    def test_host_picker_and_stock_list_are_mutually_exclusive(self):
        for flag, mode in product(("", "0", "1", "2"), (CLASSIC, *MODES)):
            with self.subTest(flag=flag, mode=mode):
                menus = self.session(bz_kino_installed=flag)
                menus.open_coop_setup()
                menus.select_mode(mode)
                stock = mode == CLASSIC or (mode == ENHANCED and flag != "1")
                self.assertEqual(menus.visible("BZ_COOP_STOCK_PICKER"), stock)
                self.assertEqual(menus.visible("BZ_COOP_PICK_VISIBLE"), not stock)
                self.assertEqual(menus.visible("BZ_COOP_KINO_VISIBLE"), flag == "1" and mode != CLASSIC)
                self.assertEqual(menus.texts["pc_gamesetup_coop.menu"].count("BZ_COOP_STOCK_PICKER"), 2)

    def test_reopen_enhanced_then_switch_to_classic(self):
        menus = self.session(bz_kino_installed="1", bz_enabled="1", ui_mapname=KINO)
        menus.open_coop_setup()
        self.assertEqual(menus.dvars.get("bz_coop_map"), KINO)
        menus.accept_coop_setup()
        self.assertEqual(menus.dvars.get("ui_mapname"), KINO)
        menus.open_coop_setup()
        menus.select_mode(CLASSIC)
        with self.assertRaises(AssertionError):
            menus.choose_coop_start_map(KINO)
        menus.accept_coop_setup()
        self.assert_mode(menus, CLASSIC)
        self.assertNotEqual(menus.dvars.get("ui_mapname"), KINO)

    def test_four_map_enhanced_keeps_the_stock_selection(self):
        menus = self.session(bz_coop_map=KINO)
        menus.open_coop_setup()
        menus.select_mode(ENHANCED)
        menus.dvars.set("ui_mapname", START_MAPS[2])
        menus.accept_coop_setup()
        self.assertEqual(menus.dvars.get("ui_mapname"), START_MAPS[2])
