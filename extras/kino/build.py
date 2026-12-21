"""Link A-Grand Kino to the matching local WaW Zombies playtest build."""
import argparse
import hashlib
import json
import os
import re
import shutil
import zlib
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
RELEASE = HERE.parent.parent / 'dist/release/waw_gauntlet'
CALLBACK = 'maps/createfx/kinodertoten_fx.gsc'


# Match the tested A-Grand update, including the unused createFX entry.
KINO_HASHES = {
    "kinodertoten.ff": "bea829c45d6994442ab8ba4755b09cc8e8ba47b12d1999cd1d87e579a7dd794a",
    "kinodertoten.iwd": "901f5b29b7d6f292948a44bf9b1a2d152c49eb9fa7b5114cc97e0b3e7bf00b5b",
    "kinodertoten_patch.ff": "940f1175b9e08e64797fe2cf45655881f909d384ee3a352000fcd1713c20f3d7",
    "localized_common.ff": "53cfc29698c22541bc14d779157c8def13157b3ae5372b77178d4a9c5ef47c39",
    "mod.arena": "8e2bf7ca2876e6af95349642067dc206a336f990739d2931fe52033da9326b13",
    "mod.ff": "b272b895bc8e9feb90a992ec526de4a5b70c3f2295254cea6aec52ac3d2f3f1c",
    "ugx_mod.iwd": "53951ac63709f26f02ab3f7487eb858c4066a12d03ad20632a6275db5771ce64",
    "ugxm_guns.iwd": "5a7199de9f25e8bd8b1710423dfc9e2b4d7ea1663227da89bab8da2d9a84436a",
}
RELEASE_FILES = ("mod.ff", "waw_gauntlet.iwd")
IDENTITY = "release-hashes.json"
VERSION = "0.30.0"


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value):
        raise ValueError("Expected X.Y.Z")
    return tuple(map(int, value.split(".")))


def supported_version(identity):
    version = identity["version"]
    if version_tuple(version) < version_tuple(VERSION):
        raise ValueError("Unsupported standalone release")
    return version


def release_identity(manifest):
    """Reduce the audited build manifest to the identity shipped to players."""
    try:
        if (manifest["profile"] != "release" or manifest["mod"] != "waw_gauntlet"
                or manifest["audits"]["status"] != "pass"):
            raise ValueError("Expected an audited waw_gauntlet release")
        identity = {"version": manifest["version"].split("-", 1)[0], "build": manifest["version"],
                    "sha256": {n: manifest["artifacts"][n]["sha256"] for n in RELEASE_FILES}}
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Incomplete release manifest") from exc
    return identity


def read_identity(release):
    bundled = release.parent / IDENTITY
    if bundled.is_file():
        identity = json.loads(bundled.read_bytes())
        if not isinstance(identity, dict):
            raise ValueError("Invalid release identity")
        return identity
    return release_identity(json.loads((release.parent / "manifest.json").read_bytes()))


def verify_release(release, identity, *, version=VERSION):
    try:
        actual, build_id, hashes = identity["version"], identity["build"], identity["sha256"]
        if (actual != version or not re.fullmatch(re.escape(version) + r"-[0-9a-f]{7,40}(?:-dirty)?", build_id)
                or not isinstance(hashes, dict) or set(hashes) != set(RELEASE_FILES)
                or not all(re.fullmatch("[0-9a-f]{64}", v) for v in hashes.values())):
            raise ValueError("Invalid release identity")
    except (KeyError, TypeError) as exc:
        raise ValueError("Invalid release identity") from exc
    verify(release, hashes)
    with ZipFile(release / "waw_gauntlet.iwd") as package:
        try:
            package.getinfo(CALLBACK)
            stamp = package.read("maps/_bz_version.gsc")
        except KeyError as exc:
            raise ValueError("Missing integrated Kino callback or version") from exc
        if any(f'return "{part}";'.encode() not in stamp for part in build_id.split("-", 1)):
            raise ValueError("Release stamp does not match the manifest")


def verify(folder, hashes):
    for name, expected in hashes.items():
        with (folder / name).open("rb") as infile:
            if hashlib.file_digest(infile, "sha256").hexdigest() != expected:
                raise ValueError(f"Unsupported build: {folder / name}")


def link(source, dest):
    if os.name == "nt":
        try:
            os.link(source, dest)
        except OSError as exc:
            if exc.winerror != 17:  # ERROR_NOT_SAME_DEVICE (kit extracted on another drive)
                raise
            shutil.copyfile(source, dest)
    else:
        dest.symlink_to(source)


FONT = "images/gamefonts_pc.iwi"
LAN_FONT = "zz_kino_lan.iwd"


def stock_font(game):
    # UGX supplies an incompatible atlas for the stock lobby. Read the
    # matching font from the player's own installation, never from the kit.
    with ZipFile(game / "main/localized_english_iw00.iwd") as archive:
        try:
            return archive.read(FONT)
        except KeyError as exc:
            raise ValueError("Missing English WaW lobby font") from exc


def patch_sites(source, old, new, count=1):
    """Fail closed if a verified source no longer has the expected patch sites."""
    if source.count(old) != count:
        raise ValueError(f"Unexpected Kino script layout at {old!r}")
    return source.replace(old, new)


def zone_scripts(zone, *names):
    """Extract only the requested null-terminated scripts from a pinned WaW zone."""
    payload = zlib.decompress(zone.read_bytes()[12:])
    for name in names:
        key = name.encode("ascii") + b"\0"
        start = payload.index(key) + len(key)
        yield payload[start:payload.index(b"\0", start)]


def kino_map_scripts(profile):
    """Keep A-Grand's map fixes local to the verified add-on."""
    door = "maps/dlc3_teleporter.gsc"
    trap = "clientscripts/dlc3_code.csc"
    teleporter, client = zone_scripts(profile / "kinodertoten.ff", door, trap)
    # UGX's legacy pad routine also runs on Kino. Its optional PaP shutter
    # doesn't exist here. Keep all the initialization around it intact.
    teleporter = patch_sites(teleporter, b"thread init_pack_door();",
                             b'if (IsDefined(GetEnt("pack_door", "targetname"))) thread init_pack_door();')
    # The server's custom electric trap uses the local effect from this map.
    client = patch_sites(client, b'"misc/fx_zombie_electric_trap"', b'"fx_zombie_electric_trap_loc"')
    entry = "clientscripts/kinodertoten.csc"
    with ZipFile(profile / "kinodertoten.iwd") as archive:
        main = archive.read(entry)
    # No snow or Tesla tube/rail FX in the map. Keep the Tesla audio listener.
    main = patch_sites(main, b'level._effect["snow_thick"]\t= LoadFx( "env/weather/fx_snow_blizzard_intense" );', b'')
    main = patch_sites(main, br'clientscripts\_zombiemode_tesla::init();',
                       br'level thread clientscripts\_zombiemode_tesla::tesla_happy();')
    traps = "maps/dlc3_code.gsc"
    with ZipFile(profile / "kinodertoten.iwd") as archive:
        server = archive.read(traps)
    # Each purchase starts a listener on the shared damage trigger. Retire it
    # when this trap turns off, even if another trap is active at the same time.
    server = patch_sites(server, b'elec_barrier_damage()\r\n{',
                         b'elec_barrier_damage()\r\n{ self endon("kino_trap_off");')
    server = patch_sites(server, b"self.zombie_dmg_trig trigger_off();",
                         b'self.zombie_dmg_trig notify("kino_trap_off"); self.zombie_dmg_trig trigger_off();')
    # The zone switches have a target but no script_string. Match the legacy
    # client's fallback "bridge" start when turning those arcs off.
    server = patch_sites(server, b'clientnotify(self.script_string +"off");',
                         b'if (IsDefined(self.script_string)) clientnotify(self.script_string +"off"); '
                         b'else clientnotify("bridgeoff");')
    return {door: teleporter, trap: client, entry: main, traps: server}


def kino_scripts(profile):
    """Derive Kino-only overrides from the two verified packages."""
    spawner = "maps/_zombiemode_spawner.gsc"
    weapons = "maps/_zombiemode_weapons.gsc"
    scoring = "maps/_zombiemode_score.gsc"
    rounds = "maps/_zombiemode.gsc"
    laststand = "maps/_laststand.gsc"
    utility = "maps/_utility.gsc"
    perks = "maps/_zombiemode_perks.gsc"
    loader = "maps/_load.gsc"
    vote = "maps/ugxm_init.gsc"
    freezegun = "maps/ugx_freezegun.gsc"
    callbacks = "clientscripts/_callbacks.csc"
    with ZipFile(profile / "ugx_mod.iwd") as ugx:
        spawn = ugx.read(spawner)
        wall = ugx.read(weapons)
        score = ugx.read(scoring)
        wave = ugx.read(rounds)
        revive = ugx.read(laststand)
        util = ugx.read(utility)
        vending = ugx.read(perks)
        load = ugx.read(loader)
        init = ugx.read(vote)
    with ZipFile(profile / "ugxm_guns.iwd") as guns:
        freeze = guns.read(freezegun)
    with ZipFile(profile / "waw_gauntlet.iwd") as release:
        client = release.read(callbacks)

    # The power switch calls a zero-argument light animation on the single PaP.
    vending = patch_sites(vending, b"thread pap_light_flickeron(true);", b"thread pap_light_flickeron();")

    # Publish the actual quota before UGX spawns its first zombie. The
    # opening barrier's placeholder would schedule every Elite at once.
    quota = b"level.zombie_total = max;"
    wave = patch_sites(wave, quota, quota + b" level.kino_wave_total = max; level.kino_wave_round = level.round_number;")

    # UGX's scripts supersede the stock pause patches on this map.
    hold = b"while (IsDefined(level.coop_held)) { wait(0.05); }"
    for site, count in ((b"ai = spawn_zombie( spawn_point );", 2), (b"level.round_number++;", 1)):
        wave = patch_sites(wave, site, hold + b" " + site, count)
    wave = patch_sites(wave, b"round_wait();", b"round_wait(); " + hold)
    tick = b"self.bleedout_time -= 1;\r\n\t\twait( 1 );"
    revive = patch_sites(revive, tick, tick + b" " + hold, 2)
    # The native pickup workers also own Blackout and Bounty rewards.
    pickups = "maps/_zombiemode_powerups.gsc"
    drops, = zone_scripts(profile / "localized_kinodertoten.ff", pickups)
    start = drops.index(b"\npowerup_timeout()")
    end = drops.index(b"\n}", start)
    timeout = patch_sites(drops[start:end], b"wait 15;",
                          b"for (second = 0; second < 15; second++) { wait 1; " + hold + b" }")
    for delay in (b"wait 0.5;", b"wait 0.25;", b"wait 0.1;"):
        timeout = patch_sites(timeout, delay, delay + b" " + hold)
    drops = drops[:start] + timeout + drops[end:]
    # The createFX callback can leave the optional client exploder table absent.
    util = patch_sites(util, b"if(!isdefined(level._exploder_ids[num]))",
                       b"if(!isdefined(level._exploder_ids) || !isdefined(level._exploder_ids[num]))", 2)

    # The adapter submits UGX's normal Classic response. Keep its vote listeners
    # and rewards, but never draw a second picker or announce a conflicting mode.
    init = patch_sites(init, b"self openMenu(menu);",
                       b"if (!IsDefined(level.kino_adapter)) self openMenu(menu);")
    init = patch_sites(init, b"self update_menu_notify_text();",
                       b"if (!IsDefined(level.kino_adapter)) self update_menu_notify_text();", 2)

    # UGX leaves the original damage feedback active but comments out its precaches.
    for call in (b'PrecacheShader( "overlay_low_health" );', b'PrecacheShellShock( "pain" );'):
        load = patch_sites(load, b"//" + call, call)

    # Both the damage listener and UGX's freeze gun read this before the first freeze.
    spawn = patch_sites(spawn, b"self.gibbed = false;", b"self.gibbed = false; self.frozen = false;")
    spawn = patch_sites(spawn, b'&& rise_struct_string == "riser_door"',
                       b'&& IsDefined(rise_struct_string) && rise_struct_string == "riser_door"')
    # Intermission kills the remaining zombies without a named attacker.
    spawn = patch_sites(spawn, b'&& player.targetname == "zombie_to_human"',
                       b'&& IsDefined(player.targetname) && player.targetname == "zombie_to_human"')
    # ADS and hip fire share the same Insta-Kill exceptions.
    spawn = patch_sites(spawn,
                       b'if(!self.damagweapon == "freezegun_sp" && !self.damagweapon == "freezegun_sp_upgraded" '
                       b'&& !self.damageweapon == "thunderg")',
                       b'if(!IsDefined(self.damageweapon) || (self.damageweapon != "freezegun_sp" '
                       b'&& self.damageweapon != "freezegun_sp_upgraded" && self.damageweapon != "thunderg"))', 2)

    # The Freeze Gun's projectile listener runs on the player with zero damage.
    # Its per-victim thread already freezes each actor on its own generic_human tree.
    freeze = patch_sites(freeze, b"self thread freezegun_slowdown(player, amount);", b"")
    freeze = patch_sites(freeze, b"self useanimtree(#animtree);", b"")
    # Shatter deletes the actor. Credit a location-independent kill and skip the
    # ordinary death listener once that entity no longer has a sound origin.
    freeze = patch_sites(
        freeze,
        b'if(isDefined(level.ugxm_powerup_settings["using_custom_powerups"]) '
        b'&& level.ugxm_powerup_settings["using_custom_powerups"])',
        b'if(isDefined(level.ugxm_powerup_settings["using_custom_powerups"]) '
        b'&& level.ugxm_powerup_settings["using_custom_powerups"] && isDefined(player))',
    )
    for challenge in (
        b'player maps\\ugxm_challenges::WeaponChallenge(self, "freezegun_sp", "MOD_FREEZEGUN_NORMAL");',
        b'player maps\\ugxm_challenges::WeaponChallenge(self, "freezegun_sp", "MOD_FREEZEGUN_SHOOT");',
    ):
        freeze = patch_sites(freeze, challenge, b"if(isDefined(player)) " + challenge)
    freeze = patch_sites(
        freeze,
        b'self waittill("death");\r\n\tplayer maps\\_zombiemode_score::player_add_points( "death", type, point , false);',
        b'self waittill("death");\r\n\tif(!isDefined(player)) return;\r\n\tplayer maps\\_zombiemode_score::player_add_points( "death", type, "none", false);',
    )
    death = b'zombie waittill( "death" );'
    spawn = patch_sites(spawn, death, death + b" if(!IsDefined(zombie) || !IsDefined(zombie.origin)) return;")

    # UGX computes its own kill bonuses and multiplier. Dispatch exactly once
    # before crediting both totals. Purchases and refunds never count as kills.
    credit = b"self.score += points;"
    score = patch_sites(score, credit, b"""if (IsDefined(level.kino_points))
        points = [[ level.kino_points ]](self, points, event, mod, hit_location);
    """ + credit)

    # UGX has one hint for the squad, but the Broker discount is personal.
    # Keep the raw cost for Fire Sale and quote the buyer once for the
    # affordability check, debit, teddy refund and UGX challenge counter.
    cost = b"level.zombie_treasure_chest_cost"
    setter = cost + b" = cost;"
    wall = patch_sites(wall, setter, setter + b"""
    if (IsDefined(level.kino_box_cost))
    {
        level.kino_refresh_chests = ::set_treasure_chest_cost;
        cost = [[ level.kino_box_cost ]](undefined, cost);
    }""")
    hint = b'self setHintString("Press &&1 to buy a Random Weapon [Cost: " + ' + cost + b' + "]");'
    wall = patch_sites(wall, hint, b"""hint_cost = level.zombie_treasure_chest_cost;
    if (IsDefined(level.kino_box_cost))
        hint_cost = [[ level.kino_box_cost ]](undefined, hint_cost);
    """ + hint.replace(cost, b"hint_cost"))
    wall = patch_sites(wall, b"current_cost = level.zombie_treasure_chest_cost;", b"")
    check = b"if( is_player_valid( user ) && user.score >= " + cost + b" )"
    wall = patch_sites(wall, check, b"""current_cost = level.zombie_treasure_chest_cost;
        if (IsDefined(level.kino_box_cost))
            current_cost = [[ level.kino_box_cost ]](user, current_cost);
        """ + check.replace(cost, b"current_cost"))
    for site in (b"user.score < " + cost, b"minus_to_player_score( " + cost + b" );"):
        wall = patch_sites(wall, site, site.replace(cost, b"current_cost"))

    # Kino's wall triggers can lack a display model. Keep the purchase and ammo paths.
    for trigger, action, count in ((b"weapon_spawns[i]", b"model hide();", 1),
                                   (b"self", b"model thread weapon_show( player );", 2)):
        lookup = b'model = getent( ' + trigger + b'.target, "targetname" );'
        wall = patch_sites(wall, lookup, b"model = undefined; if(IsDefined(" + trigger + b".target)) " + lookup, count)
        wall = patch_sites(wall, action, b"if(IsDefined(model)) " + action, count)

    # Keep the release's PaP state, dog sounds and three-argument Cryo notetracks.
    pap = b'if ( system == "bzPapVisual" )'
    client = patch_sites(client, pap, b"""if ( system == "ugx_powerup_vox" )
    {
        PlaySound(clientNum, newState, GetLocalPlayers()[clientNum].origin);
        return;
    }
    """ + pap)
    effects = b'level notify("effects_init_"+clientNum);'
    client = patch_sites(client, effects, effects + br"""
    level thread clientscripts\ugx_mod_vision::main(clientNum);
    level thread clientscripts\ugx_mod_sounds::firesale_music(clientNum);""")
    return {vote: init, loader: load, spawner: spawn, weapons: wall, scoring: score, rounds: wave,
            laststand: revive, pickups: drops, utility: util, perks: vending, freezegun: freeze, callbacks: client,
            **kino_map_scripts(profile)}


def install(kino, release, mods, game=None, identity=None, *, version=VERSION, copy_release=False,
            link_map=link):
    kino, release, mods = (p.resolve(strict=True) for p in (kino, release, mods))
    base = mods / "waw_gauntlet"
    # A player may already have this exact build installed. Add only the
    # nested profile in that case. Never patch or replace an older build.
    existing = base == release
    target = base / "kino" if existing else base
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    verify(kino, KINO_HASHES)
    if identity is None:
        identity = read_identity(release)
    verify_release(release, identity, version=version)
    deploy = shutil.copyfile if copy_release else link
    with TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / target.name
        staged.mkdir()
        profile = staged
        if not existing:
            for name in RELEASE_FILES:
                deploy(release / name, staged / name)
            profile = staged / "kino"
            profile.mkdir()
        # The frontend reads mod.ff before loading the map. For LAN, mount
        # our menus first and load UGX's fastfile only on entry to Kino.
        for name in KINO_HASHES:
            dest = "localized_kinodertoten.ff" if game and name == "mod.ff" else name
            link_map(kino / name, profile / dest)
        deploy(release / "mod.ff", profile / ("mod.ff" if game else "localized_kinodertoten.ff"))
        deploy(release / "waw_gauntlet.iwd", profile / "waw_gauntlet.iwd")
        if game:
            with ZipFile(profile / LAN_FONT, "x") as archive:
                archive.writestr(ZipInfo(FONT), stock_font(game))
                for name, data in kino_scripts(profile).items():
                    archive.writestr(ZipInfo(name), data)
        (profile / IDENTITY).write_text(json.dumps(identity, sort_keys=True), encoding="ascii")
        staged.rename(target)
    return base


def library_paths(text):
    # Only LibraryFolders -> numeric record -> path. The nested apps
    # records also have numeric keys, with byte counts as their values.
    stack = []
    key = None
    paths = []
    for token in re.findall(r'"[^"\r\n]*"|[{}]|//[^\r\n]*', text):
        if token.startswith("//"):
            continue
        if token == "{":
            stack.append(key or "")
            key = None
        elif token == "}":
            if not stack:
                break
            stack.pop()
            key = None
        elif key is None:
            key = token[1:-1].lower()
        else:
            if len(stack) == 2 and stack[0] == "libraryfolders" and stack[1].isdigit() and key == "path":
                path = token[1:-1].replace("\\\\", "\\")
                if Path(path).is_absolute() or PureWindowsPath(path).is_absolute():
                    paths.append(Path(path))
            key = None
    return paths


def steam_roots():
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                yield Path(winreg.QueryValueEx(key, "SteamPath")[0])
        except OSError:
            pass
    for key in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(key):
            yield Path(os.environ[key]) / "Steam"


def find_game(roots=None):
    for root in steam_roots() if roots is None else roots:
        libraries = [root]
        try:
            libraries += library_paths((root / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError):
            pass
        for library in libraries:
            game = library / "steamapps/common/Call of Duty World at War"
            if (game / "CoDWaW.exe").is_file():
                return game
    return None


def setup(mods, kit, game):
    kino = mods / "kinodertoten_updated"
    base = mods / "waw_gauntlet"
    if not (kino / "kinodertoten.ff").is_file():
        raise FileNotFoundError(f"Install A-Grand's kinodertoten_updated (UGX 1.0.4) first. "
                                f"Place kinodertoten.ff directly inside {kino}, then run Setup Kino.cmd again.")
    release = base if base.exists() else kit / "waw_gauntlet"
    if not release.is_dir():
        raise FileNotFoundError(f"Use the kit with the {VERSION} release or install it at {base}.")
    if (base / "kino").exists():
        verify_lan(base, game, kit)
        return base
    identity = read_identity(kit / "waw_gauntlet") if (kit / IDENTITY).exists() else read_identity(release)
    return install(kino, release, mods, game, identity)


def verify_lan(base, game, kit=None, *, expected=None):
    profile = base / "kino"
    if not (profile / LAN_FONT).is_file():
        raise ValueError(f"Older solo layout at {profile}. Close WaW, move that folder outside mods "
                         "and repeat setup with this kit.")
    identity = json.loads((profile / IDENTITY).read_bytes())
    version = VERSION
    if expected is not None:
        version = supported_version(expected)
    elif kit and (kit / IDENTITY).is_file():
        expected = read_identity(kit / "waw_gauntlet")
        if os.name != "nt":
            # Standalone updates keep the local launcher.
            version = supported_version(expected)
    if expected is not None and identity != expected:
        raise ValueError("Installed release differs from the selected release")
    verify_release(base, identity, version=version)
    verify(profile, {**KINO_HASHES, **identity["sha256"], "localized_kinodertoten.ff": KINO_HASHES["mod.ff"]})
    with ZipFile(profile / LAN_FONT) as archive:
        expected = {FONT: stock_font(game), **kino_scripts(profile)}
        if archive.namelist() != list(expected) or any(archive.read(n) != data for n, data in expected.items()):
            raise ValueError("Kino overrides differ from the installed game or release. Repeat setup in a fresh folder.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kino", type=Path, required=True)
    parser.add_argument("--release", type=Path, default=RELEASE)
    parser.add_argument("--mods", type=Path, required=True)
    parser.add_argument("--game", type=Path, help="English WaW directory, required for the LAN layout")
    args = parser.parse_args()
    print("Installed:", install(args.kino, args.release, args.mods, args.game))


if __name__ == "__main__":
    main()
