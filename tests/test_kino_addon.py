"""Offline coverage for the optional add-on. No WaW installation required."""
import hashlib
import json
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from extras.kino import build, play


def write_release(folder, commit="abcdef1", version="0.30.0"):
    (folder / "mod.ff").write_bytes(b"release")
    with ZipFile(folder / "waw_gauntlet.iwd", "w") as package:
        package.writestr(build.CALLBACK, "main() {}")
        package.writestr("clientscripts/_callbacks.csc", """
statechange(clientNum, system, newState)
{
    if ( system == "bzPapVisual" ) return;
}
level notify("effects_init_"+clientNum);
level_notify(notify_name, param1, param2) {}
""")
        package.writestr("maps/_bz_version.gsc", f'return "{version}"; return "{commit}";')
    artifacts = {name: {"sha256": hashlib.sha256((folder / name).read_bytes()).hexdigest()}
                 for name in build.RELEASE_FILES}
    manifest = dict(profile="release", mod="waw_gauntlet", version=version + "-" + commit,
                    artifacts=artifacts, audits={"status": "pass"})
    (folder.parent / "manifest.json").write_text(json.dumps(manifest))
    return manifest


class KinoAddon(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.kino = self.root / "map"
        self.release = self.root / "release"
        self.kino.mkdir()
        self.release.mkdir()
        for name in build.KINO_HASHES:
            (self.kino / name).write_text("map dependency " + name)
        pickup = (b'maps/_zombiemode_powerups.gsc\0\npowerup_timeout()\n{\n'
                  b'wait 15; wait 0.5; wait 0.25; wait 0.1;\n}\0')
        (self.kino / "mod.ff").write_bytes(bytes(12) + zlib.compress(pickup))
        map_scripts = (b'maps/dlc3_teleporter.gsc\0thread init_pack_door();\0'
                       b'clientscripts/dlc3_code.csc\0"misc/fx_zombie_electric_trap"\0')
        (self.kino / "kinodertoten.ff").write_bytes(bytes(12) + zlib.compress(map_scripts))
        with ZipFile(self.kino / "kinodertoten.iwd", "w") as archive:
            archive.writestr("maps/dlc3_code.gsc",
                             b'elec_barrier_damage()\r\n{ } self.zombie_dmg_trig trigger_off();'
                             b'clientnotify(self.script_string +"off");')
            archive.writestr("clientscripts/kinodertoten.csc",
                             b'level._effect["snow_thick"]\t= LoadFx( "env/weather/fx_snow_blizzard_intense" );'
                             br'clientscripts\_zombiemode_tesla::init();')
        gate = ('if(!self.damagweapon == "freezegun_sp" && !self.damagweapon == "freezegun_sp_upgraded" '
                '&& !self.damageweapon == "thunderg")')
        with ZipFile(self.kino / "ugx_mod.iwd", "w") as ugx:
            ugx.writestr("maps/ugxm_init.gsc", 'self openMenu(menu);' + 'self update_menu_notify_text();' * 2)
            ugx.writestr("maps/_load.gsc", '//PrecacheShader( "overlay_low_health" );\n//PrecacheShellShock( "pain" );')
            ugx.writestr("maps/_zombiemode_spawner.gsc", '\n'.join([
                'self.gibbed = false;', 'if (ok && player.targetname == "zombie_to_human")', 'if( ok && rise_struct_string == "riser_door")',
                'zombie waittill( "death" );', gate, 'check_for_instakill();', gate, 'check_for_instakill();']))
            ugx.writestr("maps/_zombiemode.gsc", "level.zombie_total = max;" + "ai = spawn_zombie( spawn_point );" * 2 +
                         "round_wait(); level.round_number++;")
            ugx.writestr("maps/_laststand.gsc", "self.bleedout_time -= 1;\r\n\t\twait( 1 );" * 2)
            ugx.writestr("maps/_zombiemode_perks.gsc", "thread pap_light_flickeron(true);")
            ugx.writestr("maps/_utility.gsc", "if(!isdefined(level._exploder_ids[num]))" * 2)
            ugx.writestr("maps/_zombiemode_score.gsc", "self.score += points; self.score_total += points;")
            ugx.writestr("maps/_zombiemode_weapons.gsc",
                         'level.zombie_treasure_chest_cost = cost;'
                         'self setHintString("Press &&1 to buy a Random Weapon [Cost: " + level.zombie_treasure_chest_cost + "]");'
                         'if( is_player_valid( user ) && user.score >= level.zombie_treasure_chest_cost )'
                         'minus_to_player_score( level.zombie_treasure_chest_cost );'
                         'else if ( user.score < level.zombie_treasure_chest_cost )'
                         'current_cost = level.zombie_treasure_chest_cost;'
                         'model = getent( weapon_spawns[i].target, "targetname" );\nmodel hide();\n'
                         + 'model = getent( self.target, "targetname" );\nmodel thread weapon_show( player );\n' * 2)
        with ZipFile(self.kino / "ugxm_guns.iwd", "w") as guns:
            guns.writestr(
                "maps/ugx_freezegun.gsc",
                'self thread freezegun_slowdown(player, amount);\r\nself useanimtree(#animtree);\r\n'
                'self animscripted("test_anim",self.origin,self.angles, animname);\r\n'
                'if(isDefined(level.ugxm_powerup_settings["using_custom_powerups"]) '
                '&& level.ugxm_powerup_settings["using_custom_powerups"])\r\n'
                '\tplayer maps\\ugxm_challenges::WeaponChallenge(self, "freezegun_sp", "MOD_FREEZEGUN_NORMAL");\r\n'
                '\tplayer maps\\ugxm_challenges::WeaponChallenge(self, "freezegun_sp", "MOD_FREEZEGUN_SHOOT");\r\n'
                '\tself waittill("death");\r\n'
                '\tplayer maps\\_zombiemode_score::player_add_points( "death", type, point , false);\r\n',
            )
        write_release(self.release)
        (self.root / "main").mkdir()
        with ZipFile(self.root / "main/localized_english_iw00.iwd", "w") as archive:
            archive.writestr(build.FONT, b"stock")
        pins = {name: hashlib.sha256((self.kino / name).read_bytes()).hexdigest() for name in build.KINO_HASHES}
        self.enterContext(patch.dict(build.KINO_HASHES, pins))

    def test_two_profiles_share_the_release_and_leave_map_in_place(self):
        base = build.install(self.kino, self.release, self.root)
        self.assertEqual(base, self.root / "waw_gauntlet")
        for name in build.RELEASE_FILES:
            self.assertTrue((base / name).samefile(self.release / name))
        target = base / "kino"
        for name in build.KINO_HASHES:
            self.assertTrue((target / name).samefile(self.kino / name))
        self.assertTrue((target / "localized_kinodertoten.ff").samefile(base / "mod.ff"))
        self.assertTrue((target / "waw_gauntlet.iwd").samefile(base / "waw_gauntlet.iwd"))
        self.assertFalse((target / "zz_kino.iwd").exists())

    def test_kino_overrides_are_local_and_verified_against_both_inputs(self):
        base = build.install(self.kino, self.release, self.root, self.root)
        overlay = base / "kino" / build.LAN_FONT
        with ZipFile(overlay) as archive:
            self.assertEqual(archive.read("maps/_load.gsc"),
                             b'PrecacheShader( "overlay_low_health" );\nPrecacheShellShock( "pain" );')
            vote = archive.read("maps/ugxm_init.gsc")
            self.assertEqual(vote.count(b"if (!IsDefined(level.kino_adapter))"), 3)
            spawner = archive.read("maps/_zombiemode_spawner.gsc")
            self.assertIn(b"IsDefined(player.targetname)", spawner)
            self.assertNotIn(b"damagweapon", spawner)
            self.assertIn(b"self.frozen = false;", spawner)
            self.assertIn(b"IsDefined(rise_struct_string)", spawner)
            for weapon in (b"freezegun_sp", b"freezegun_sp_upgraded", b"thunderg"):
                self.assertEqual(spawner.count(b'self.damageweapon != "' + weapon + b'"'), 2)
            self.assertEqual(spawner.count(b"check_for_instakill();"), 2)
            self.assertIn(b"IsDefined(zombie.origin)", spawner)
            freeze = archive.read("maps/ugx_freezegun.gsc")
            self.assertNotIn(b"self thread freezegun_slowdown", freeze)
            self.assertNotIn(b"useanimtree(", freeze)
            self.assertIn(b"self animscripted(", freeze)
            self.assertIn(b"&& isDefined(player))", freeze)
            self.assertEqual(freeze.count(b"if(isDefined(player)) player maps\\ugxm_challenges::WeaponChallenge"), 2)
            self.assertIn(b"if(!isDefined(player)) return;", freeze)
            self.assertIn(b'player_add_points( "death", type, "none", false)', freeze)
            callbacks = archive.read("clientscripts/_callbacks.csc")
            for hook in (b"bzPapVisual", b"param1, param2", b"ugx_powerup_vox", b"ugx_mod_vision", b"firesale_music"):
                self.assertIn(hook, callbacks)
            self.assertIn(b'IsDefined(GetEnt("pack_door"', archive.read("maps/dlc3_teleporter.gsc"))
            self.assertIn(b'fx_zombie_electric_trap_loc', archive.read("clientscripts/dlc3_code.csc"))
            self.assertIn(b"tesla_happy()", archive.read("clientscripts/kinodertoten.csc"))
            self.assertEqual(archive.read("maps/_laststand.gsc").count(b"level.coop_held"), 2)
            wave = archive.read("maps/_zombiemode.gsc")
            self.assertEqual(wave.count(b"level.coop_held"), 4)
            self.assertLess(wave.index(b"level.kino_wave_total = max;"), wave.index(b"ai = spawn_zombie"))
            self.assertEqual(archive.read("maps/_zombiemode_powerups.gsc").count(b"level.coop_held"), 4)
            self.assertIn(b"thread pap_light_flickeron();", archive.read("maps/_zombiemode_perks.gsc"))
            traps = archive.read("maps/dlc3_code.gsc")
            self.assertIn(b'self endon("kino_trap_off")', traps)
            self.assertIn(b'self.zombie_dmg_trig notify("kino_trap_off")', traps)
            self.assertIn(b'else clientnotify("bridgeoff")', traps)
            score = archive.read("maps/_zombiemode_score.gsc")
            self.assertEqual(score.count(b"[[ level.kino_points ]](self, points, event, mod, hit_location)"), 1)
            self.assertLess(score.index(b"level.kino_points"), score.index(b"self.score += points;"))
            wall = archive.read("maps/_zombiemode_weapons.gsc")
            self.assertEqual(wall.count(b"IsDefined(model)"), 3)
            self.assertEqual(wall.count(b"current_cost = level.zombie_treasure_chest_cost;"), 1)
            self.assertIn(b"user.score >= current_cost", wall)
            self.assertIn(b"user.score < current_cost", wall)
            self.assertIn(b"minus_to_player_score( current_cost )", wall)
            self.assertIn(b"[[ level.kino_box_cost ]](user, current_cost)", wall)
            self.assertIn(b"level.kino_refresh_chests = ::set_treasure_chest_cost", wall)
            files = {name: archive.read(name) for name in archive.namelist()}
        build.verify_lan(base, self.root)
        build.verify(self.kino, build.KINO_HASHES)
        self.assertFalse((base / build.LAN_FONT).exists())
        files["maps/_zombiemode_spawner.gsc"] += b"// changed"
        with ZipFile(overlay, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        with self.assertRaises(ValueError):
            build.verify_lan(base, self.root)

    def test_unexpected_patch_site_count_aborts_before_publish(self):
        path = self.kino / "ugx_mod.iwd"
        with ZipFile(path) as source:
            entries = {name: source.read(name) for name in source.namelist()}
        with ZipFile(path, "w") as package:
            for name, data in entries.items():
                package.writestr(name, data.replace(b"damagweapon", b"damageweapon", 1))
        # Simulate a future pin update without an accompanying patch update.
        build.KINO_HASHES[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "Unexpected Kino script layout"):
            build.install(self.kino, self.release, self.root, self.root)
        self.assertFalse((self.root / "waw_gauntlet").exists())

    def test_native_kino_keeps_renderer_settings(self):
        mods = self.root / "mods"
        mods.mkdir()
        build.install(self.kino, self.release, mods, self.root)
        with patch.object(play, "launch", return_value=1) as launch:
            play.run(play.Start(play.KINO, "enhanced"), self.root, ["WaW"], self.root, self.root / "logs")
        self.assertNotIn("r_skinCache", launch.call_args.args[0])

    def test_add_to_matching_install_once(self):
        base = self.release.rename(self.root / "waw_gauntlet")
        build.install(self.kino, base, self.root)
        self.assertTrue((base / "kino/mod.ff").samefile(self.kino / "mod.ff"))
        with self.assertRaises(FileExistsError):
            build.install(self.kino, base, self.root)

    def test_rejects_other_versions_and_preserves_existing_install(self):
        (self.kino / "mod.ff").write_bytes(b"another map")
        with self.assertRaisesRegex(ValueError, "Unsupported build"):
            build.install(self.kino, self.release, self.root)
        existing = self.root / "waw_gauntlet"
        self.assertFalse(existing.exists())
        existing.mkdir()
        (existing / "mod.ff").write_bytes(b"mine")
        with self.assertRaises(FileExistsError):
            build.install(self.kino, self.release, self.root)
        self.assertEqual((existing / "mod.ff").read_bytes(), b"mine")

    def test_rejects_different_base_build(self):
        (self.release / "mod.ff").write_bytes(b"other version")
        with self.assertRaisesRegex(ValueError, "Unsupported build"):
            build.install(self.kino, self.release, self.root)
        self.assertFalse((self.root / "waw_gauntlet").exists())

    def test_menu_handoff_starts_nested_profile_and_preserves_offline_player(self):
        mods = self.root / "mods"
        mods.mkdir()
        base = build.install(self.kino, self.release, mods, self.root)
        active = self.root / "players/profiles/active.txt"
        active.parent.mkdir(parents=True)
        active.write_bytes(b"Player")
        marker = self.root / "__CoDWaW"
        marker.touch()
        calls = []
        loads = []

        def fake_game(command, game, logfile, prefix, show):
            self.assertEqual(active.read_bytes(), b"Player")
            self.assertFalse(marker.exists())
            marker.touch()
            calls.append(command)
            if logfile.parent == base:
                active.write_bytes(b"$$$")
                logfile.write_text("      dvar set bz_kino_request solo\n")
            else:
                self.assertEqual(logfile.parent, base / "kino")
                logfile.write_text("quitting...\n")
            return 0

        with patch.object(play, "launch", fake_game):
            result = play.run(play.Start(), self.root, ["game"], self.root, self.root / "logs", self.root, loads.append)
        self.assertEqual(loads, [play.Start(), play.Start(play.KINO, "enhanced")])
        self.assertEqual(result, 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][calls[0].index("r_skinCache") + 1], "0")
        self.assertEqual(calls[1][calls[1].index("r_skinCache") + 1], "0")
        self.assertIn("mods/waw_gauntlet", calls[0])
        self.assertIn("mods/waw_gauntlet/kino", calls[1])
        self.assertEqual(calls[1][-2:], ["+map", "kinodertoten"])
        self.assertEqual(len(list((self.root / "logs").glob("*/*.log"))), 2)
        self.assertEqual(active.read_bytes(), b"Player")

    def test_explicit_solo_closes_host_before_next_launch(self):
        from extras.kino import coop
        import socket
        mods = self.root / "mods"
        mods.mkdir()
        base = build.install(self.kino, self.release, mods, self.root)
        start = play.Start(play.KINO, "gauntlet", lobby=True)
        host = coop.Host(start, 28960)
        self.enterContext(host.serve("127.0.0.1", 0))
        coop.Guest(host.issue_invite())
        host.issue_invite()
        launches = []

        def game(command, folder, logfile, prefix, show, **options):
            launches.append(command)
            if logfile.parent == base / "kino":
                self.assertIs(options["coordinator"], host)
                logfile.write_text("      dvar set bz_kino_request solo:nazi_zombie_factory\n")
            else:
                self.assertNotIn("coordinator", options)
                self.assertEqual(command[-2:], ["+map", "nazi_zombie_factory"])
                self.assertNotIn("+exec", command)
                self.assertIsNone(host.pending)
                self.assertIsNone(host.password)
                self.assertFalse(host.guests)
                with self.assertRaises(OSError), socket.create_connection(host.address, timeout=1):
                    self.fail("coordinator still accepting guests")
                logfile.write_text("done\n")
            return 0

        with patch.object(play, "launch", game):
            result = play.run(start, self.root, ["game"], self.root, self.root / "logs", coordinator=host)
        self.assertEqual(result, 0)
        self.assertEqual(len(launches), 2)

    def test_startup_removes_only_abandoned_launcher_configs_in_both_packages(self):
        from unittest.mock import MagicMock
        mods = self.root / "mods"
        mods.mkdir()
        base = build.install(self.kino, self.release, mods, self.root)
        stale = [base / "kino-resume-abcdefgh", base / "kino/tmp12345678"]
        for tmp in stale:
            tmp.mkdir()
            (tmp / "resume.cfg").write_text('set logfile 0\nset g_password "old-password"\nset logfile 2\n')
        unrelated = base / "tmpabcdefgh"
        unrelated.mkdir()
        (unrelated / "resume.cfg").write_text("user config")
        (base / "kino-resume-symlink1").symlink_to(unrelated, target_is_directory=True)
        empty = base / "kino-resume-00000000"
        empty.mkdir()
        lock = MagicMock(LK_NBLCK=2, LK_UNLCK=0)
        with patch.dict("sys.modules", msvcrt=lock):
            lock.locking.side_effect = OSError()
            with self.assertRaises(RuntimeError), play.windows_session(self.root):
                self.fail("cleanup without the session lock")
            for tmp in stale:
                self.assertTrue((tmp / "resume.cfg").is_file())
            lock.locking.side_effect = None
            with play.windows_session(self.root):
                for tmp in [*stale, empty]:
                    self.assertFalse(tmp.exists())
                self.assertEqual((unrelated / "resume.cfg").read_text(), "user config")

    def test_uncoordinated_lan_opens_host_lobby_after_offline_profile(self):
        mods = self.root / "mods"
        mods.mkdir()
        build.install(self.kino, self.release, mods, self.root)
        profile = self.root / "players/profiles/active.txt"
        profile.parent.mkdir(parents=True)
        profile.write_bytes(b"Player")

        def game(command, folder, logfile, prefix, show):
            self.assertEqual(command[command.index("bz_kino_boot") + 1], "host")
            self.assertEqual(command[command.index("bz_kino_offline") + 1], "1")
            config = (logfile.parent / command[-1]).read_text()
            self.assertIn("set bz_kino_coop_coord 0", config)
            self.assertIn("set ui_mapname kinodertoten", config)
            self.assertNotIn("password", config)
            logfile.write_text("quitting...\n")
            return 0

        with patch.object(play, "launch", game):
            start = play.Start(play.KINO, "enhanced", lobby=True)
            self.assertEqual(play.run(start, self.root, ["game"], self.root, self.root / "logs", self.root), 0)

    def test_incomplete_map_never_offers_the_fifth_option(self):
        mods = self.root / "mods"
        mods.mkdir()
        base = build.install(self.kino, self.release, mods, self.root)
        (base / "kino/ugxm_guns.iwd").unlink()
        with patch.object(play, "launch") as launch, self.assertRaises(FileNotFoundError):
            play.run(play.Start(), self.root, ["game"], self.root, self.root / "logs")
        launch.assert_not_called()

    def test_solo_blocks_altered_release_map_or_font_before_launch(self):
        mods = self.root / "mods"
        mods.mkdir()
        base = build.install(self.kino, self.release, mods, self.root)
        for name in ("mod.ff", "kino/ugx_mod.iwd", "kino/" + build.LAN_FONT):
            path = base / name
            before = path.read_bytes()
            with self.subTest(name=name), patch.object(play, "launch") as launch:
                if path.name == build.LAN_FONT:
                    with ZipFile(path, "w") as package:
                        package.writestr(build.FONT, b"altered")
                else:
                    path.write_bytes(b"altered")
                with self.assertRaises(ValueError):
                    play.run(play.Start(), self.root, ["game"], self.root, self.root / "logs")
                launch.assert_not_called()
                path.write_bytes(before)
