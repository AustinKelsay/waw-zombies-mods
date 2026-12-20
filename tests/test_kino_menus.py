"""Exercise the optional map through the staged frontend, without game files."""
from itertools import product

from tests.test_bz_companions_enhanced import CLASSIC, ENHANCED, GAUNTLET, START_MAPS, MenuSession

KINO = "kinodertoten"
MODES = {ENHANCED: "ENHANCED MODE", GAUNTLET: "ZOMBIE GAUNTLET", 3: "GAUNTLET ROGUELITE"}


class TestKinoMenus(MenuSession):
    def test_private_profile_and_briefing_patches_are_guarded_and_idempotent(self):
        import build_mod
        profile = build_mod.patch_player_profile("{ menuDef { onOpen { uiScript openPopupmenuProfileCreateCallback; } } }")
        self.assertIn("execNowOnDvarIntValue dw_numaccounts 0", profile)
        self.assertIn("setfromdvar bz_offline_once bz_kino_offline", profile)
        self.assertIn("uiScript loadDefaultOfflinePlayerProfile;", profile)
        self.assertEqual(build_mod.patch_player_profile(profile), profile)
        briefing = build_mod.patch_kino_briefing("{ menuDef { itemDef { ownerdraw UI_CINEMATIC } } }")
        self.assertIn('dvarString( mapname ) == "kinodertoten"', briefing)
        self.assertIn('background "loadscreen_kinodertoten"', briefing)
        self.assertEqual(build_mod.patch_kino_briefing(briefing), briefing)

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

    def test_start_map_rejoins_pool_without_changing_other_exclusions(self):
        keys = ("prototype", "asylum", "sumpf", "factory", "kino")
        for coop, mode, name in product((False, True), (GAUNTLET, 3), (*START_MAPS, KINO)):
            with self.subTest(coop=coop, mode=mode, map=name):
                menus = self.session(bz_kino_installed="1")
                if coop:
                    menus.open_coop_setup()
                    menus.select_mode(mode)
                else:
                    menus.button("main.menu", MODES[mode])
                for key in keys:
                    menus.dvars.set("gauntlet_excl_" + key, "1")
                if coop:
                    menus.choose_coop_start_map(name)
                else:
                    menus.choose_start_map(name)
                for key in keys:
                    selected = name == (KINO if key == "kino" else "nazi_zombie_" + key)
                    self.assertEqual(menus.dvars.get("gauntlet_excl_" + key), "0" if selected else "1")

    def test_enhanced_selection_preserves_gauntlet_exclusions(self):
        keys = ("prototype", "asylum", "sumpf", "factory", "kino")
        for coop, name in product((False, True), (*START_MAPS, KINO)):
            with self.subTest(coop=coop, map=name):
                menus = self.session(bz_kino_installed="1")
                if coop:
                    menus.open_coop_setup()
                    menus.select_mode(ENHANCED)
                else:
                    menus.button("main.menu", MODES[ENHANCED])
                for key in keys:
                    menus.dvars.set("gauntlet_excl_" + key, "1")
                if coop:
                    menus.choose_coop_start_map(name)
                else:
                    menus.choose_start_map(name)
                for key in keys:
                    self.assertEqual(menus.dvars.get("gauntlet_excl_" + key), "1")

    def test_pool_controls_only_on_fresh_gauntlet_pickers(self):
        menus = self.session(bz_kino_installed="1", gauntlet_enabled="1")
        inc = menus.texts["gauntlet_menus.inc"]
        self.assertIn('setdvar key "0"; setdvar key nextValue;', inc)
        for key in ("prototype", "asylum", "sumpf", "factory", "kino"):
            lines = [line for line in inc.splitlines() if "GAUNTLET_POOL_TOGGLE( gauntlet_excl_" + key + "," in line]
            self.assertEqual(len(lines), 2)
            self.assertIn("showPool", lines[0])
            self.assertIn("GAUNTLET_FRESH", lines[1])
            if key == "kino":
                self.assertTrue(all("bz_kino_installed" in line for line in lines))
        for name in ("gauntlet", "roguelite", "enhanced"):
            line, = (row for row in menus.texts["main.menu"].splitlines()
                     if "GAUNTLET_START_MAP_MENU( " + name + "_start_map" in row)
            self.assertTrue(line.endswith(", 0 )" if name == "enhanced" else ", 1 )"))
        self.assertTrue(menus.visible("GAUNTLET_FRESH"))
        menus.dvars.set("gauntlet_pending_transition", "1")
        self.assertFalse(menus.visible("GAUNTLET_FRESH"))

    def test_levels_enhanced_kino(self):
        menus = self.session(bz_kino_installed="1", gauntlet_roguelite="1")
        menus.button("levels.menu", "ENHANCED: KINO")
        self.assertEqual(menus.dvars.get("bz_kino_request"), "solo")
        self.assert_mode(menus, ENHANCED)
        self.assertEqual(menus.dvars.get("gauntlet_roguelite"), "0")

    def test_only_manual_parties_can_see_or_edit_the_lobby_password(self):
        setup = self.session().texts["pc_gamesetup_coop.menu"]
        password, = (line for line in setup.splitlines() if '"g_password"' in line)
        self.assertIn("dvarInt( bz_kino_hide_password ) != 1", password)
        self.assertIn('"Private invite password", when( dvarInt( bz_kino_hide_password ) == 1 )', setup)

    def test_main_menu_host_lan_uses_the_launcher_only_with_kino_installed(self):
        import build_mod
        source = self.session().texts["main.menu"] + (
            '\nCHOICE_BUTTON_FOCUS_VIS_NOHI_EX( 3, "@MENU_HOST_LAN_CAP", SETUP_ACTION_HOSTLAN, '
            'CLEARUIHINT;, ;, when( !localVarBool( ui_hideBack ) ), name hostlan )'
        )
        patched = build_mod.patch_main_menu_bz(source)
        self.assertEqual(build_mod.patch_main_menu_bz(patched), patched)
        stock, kino = patched.splitlines()[-2:]
        self.assertIn("SETUP_ACTION_HOSTLAN", stock)
        self.assertIn("dvarInt( bz_kino_installed ) != 1", stock)
        self.assertIn("BZ_KINO_MANUAL_HOST", kino)
        self.assertIn("dvarInt( bz_kino_installed ) == 1", kino)
        action = self.session().texts["gauntlet_menus.inc"].split("#define BZ_KINO_MANUAL_HOST")[1].split("\n\n")[0]
        self.assertIn('bz_kino_mounted 0 "set bz_kino_request coop; quit"', action)
        self.assertIn('bz_kino_mounted 1 "set bz_kino_boot host;', action)
        self.assertIn("BZ_KINO_LAN_BOOT", action)

    def test_launcher_host_skips_stock_campaign_reset_once_and_publishes_final_map(self):
        import build_mod
        source = """{
            menuDef { onOpen { uiScript resetServerSettings; } }
            GAUNTLET_COOP_LOBBY_STATUS_PANEL( 52, 204, 345 )
        }"""
        patched = build_mod.patch_xboxlive_lobby_menu_bz(source)
        self.assertEqual(build_mod.patch_xboxlive_lobby_menu_bz(patched), patched)
        self.assertEqual(patched.count("uiScript resetServerSettings;"), 1)
        self.assertIn("execNowOnDvarIntValue bz_kino_host_boot 1", patched)
        self.assertIn('setdvar bz_kino_host_boot "0"', patched)
        self.assertIn("openMenuOnDvar bz_reset_server 1 bz_stock_server_settings", patched)
        menus = self.session()
        inc = menus.texts["gauntlet_menus.inc"]
        self.assertIn("set bz_kino_host_boot 1; openmenu menu_xboxlive_lobby", inc)
        self.assertIn("set logfile 0; setfromdvar password g_password; set logfile 2; openmenu pc_join_unranked", inc)
        restore = inc.split("#define GAUNTLET_COOP_LOBBY_RESTORE_ACTION", 1)[1].split("\n\n", 1)[0]
        self.assertEqual(restore.count("xupdatepartystate"), 1)
        self.assertGreater(restore.index("xupdatepartystate"), restore.rindex("ui_mapname"))

    def test_five_map_apply_bypasses_the_hidden_campaign_feeder(self):
        setup = self.session().texts["pc_gamesetup_coop.menu"]
        for name in ("accept_bz_enhancements", "accept_gauntlet_fresh"):
            action = setup.split(name, 1)[1].split("action", 1)[1].split("}", 1)[0]
            self.assertNotIn("uiScript acceptServerSettings;", action)
            self.assertIn("openMenuOnDvarNot bz_kino_installed 1 bz_accept_stock_settings", action)
            self.assertIn('bz_kino_installed 1 "set g_gametype zom"', action)
        self.assertIn("onOpen { close self; uiScript acceptServerSettings; }", setup)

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

    def test_package_boundaries(self):
        import re
        for mounted, mode, name in product((0, 1), (CLASSIC, *MODES), (*START_MAPS, KINO)):
            if mode == CLASSIC and name == KINO:
                continue
            for lobby in (False, True):
                with self.subTest(mounted=mounted, mode=mode, name=name, lobby=lobby):
                    menus = self.session(bz_kino_installed="1", bz_kino_mounted=str(mounted))
                    if lobby:
                        menus.open_coop_setup()
                        menus.select_mode(mode)
                        if mode == CLASSIC:
                            menus.dvars.set("ui_mapname", name)
                        else:
                            menus.choose_coop_start_map(name)
                        menus.accept_coop_setup()
                    elif mode == CLASSIC:
                        macro = re.search(r"#define LOCAL_MAP_ACTION_NODIFFICULTY[^\n]*\n((?:[^\n]*\\\n)*[^\n]*)",
                                          menus.texts["levels.menu"])[1]
                        menus.run(macro.replace("p_mapname", f'"{name}"'))
                    else:
                        menus.button("main.menu", MODES[mode])
                        menus.choose_start_map(name)
                    switch = bool(mounted) != (name == KINO)
                    action = "coop" if lobby else "solo"
                    expected = action if name == KINO else f"{action}:{name}"
                    self.assertEqual(menus.dvars.get("bz_kino_request"), expected if switch else "")
                    self.assertEqual(menus.maps, [] if switch or lobby else [name])
                    self.assert_mode(menus, min(mode, GAUNTLET))

    def test_direct_enhanced_entries_and_reopened_host_lobby(self):
        from extras.kino import play
        for name, label in zip((*START_MAPS, KINO), ("NACHT", "VERRUCKT", "SHI NO NUMA", "DER RIESE", "KINO")):
            menus = self.session(bz_kino_installed="1", bz_kino_mounted="1")
            menus.button("levels.menu", "ENHANCED: " + label)
            self.assertEqual(menus.maps, [name] if name == KINO else [])
            self.assertEqual(menus.dvars.get("bz_kino_request"), "" if name == KINO else "solo:" + name)
            for mode in ("classic", "enhanced", "gauntlet", "roguelite"):
                if mode == "classic" and name == KINO:
                    continue
                start = play.Start(name, mode, lobby=True)
                args = play.arguments(start, "resume.cfg")
                self.assertIn("host", args)
                self.assertEqual(args[-2:], ["+exec", "resume.cfg"])
                lobby = self.session(ui_mapname="mak")
                lobby.console(play.lan_config(start, coordinated=False).replace("\n", ";"))
                lobby.run("GAUNTLET_COOP_LOBBY_RESTORE_ACTION")
                self.assertEqual(lobby.dvars.get("ui_mapname"), name)
                self.assertEqual(lobby.dvars.get("bz_enabled"), str(int(mode != "classic")))
