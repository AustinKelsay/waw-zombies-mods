# WaW Zombies v0.30.0 · Kino playtest

The optional launcher adds A-Grand’s Kino der Toten to the four original maps in Enhanced, Zombie Gauntlet and Gauntlet Roguelite. Use an unmodified WaW 1.7 installation. No T4M is needed. Classic Mode in the WaW menu keeps the original four maps.

In Solo, click a **map name** to start immediately. In Host Setup, select a map and apply the settings. **In Rotation** controls later Stages. Click **Included** to exclude a map or **Excluded** to add it back. Choosing an excluded Start Map adds it back automatically. The host’s choices carry across map switches.

## Open the launcher

On Windows, extract the entire Friend Kit and double-click **WaW-Zombies.cmd**. On Linux, keep the launcher files and the `ui` folder together in your prepared private Kino directory and open the executable **gui.py**. You can also use `python3 gui.py --root /path/to/private-directory`. Keep the launcher running through map changes. **Stop** ends your current session. **Close** shuts down the local launcher.

- **Play Solo** opens the main menu or starts a specific mode and map. For a Gauntlet Run, expand **Exclude maps from rotation** to skip maps after the first Stage.
- **Co-op → Private Co-op** lets the host choose a mode and map. Select **Start Hosting**, then **Copy Private Invite**. Send it privately to one friend. Use **New Invite** for the next player. **Cancel Unused** invalidates the pending invite. **Revoke All** ends coordinator access. Restart hosting to change the lobby password. The count shows guests in contact within the last 30 seconds.
- **Join Session** uses the masked invite. Check the displayed address with the host first. Select the host in **Find Game → LAN** after each restart.
- **History** reads launcher sessions and Steam console logs locally. Open the launcher before starting the next Steam game to save the previous scorecard. Filter by mode or party. Map records show the highest round reached on that map.
- **Setup & Updates** includes **Setup Kino** on Windows. Follow the Windows prerequisites below. To update, close WaW, select **Check for Updates**, then **Install Update**. Close and reopen the launcher afterward. Update everyone before your next game.

One click on **Install Update** checks the release ZIP against the SHA-256 list published with it on GitHub. Windows replaces the launcher and mod, keeping the embedded Python runtime. Extract a fresh kit for runtime changes. Linux updates the mod in an existing private installation and keeps the local launcher scripts. Updates require a compatible five-map installation or an unconfigured Windows kit. Keep the original A-Grand folder in place.

The previous kit files stay in a new `rollback-*` directory beside the launcher. The previous installed mod stays in a separate `rollback-*` directory under that profile’s `CoDWaW` folder. If interrupted, close WaW and the launcher, move the incomplete files aside and restore both matching backups. Move `ui-index.html` back to `ui/index.html`. Leave players, sessions and the original map alone.

## Steam Online Friends

Choose **Co-op → Steam Online Friends** to use your signed-in WaW profile and in-game friends list. The readiness check reads the Steam installation. **Open Steam WaW** asks Steam to start the game. It never installs files. For automatic five-map switching, use **Private Co-op** with Tailscale or LAN instead.

1. Match the release on both PCs. On Windows, **Setup Kino** already uses Steam’s `%LOCALAPPDATA%\Activision\CoDWaW\mods`. On Linux the private launcher and Steam have separate profiles. Sync Steam separately after updating the private copy.
2. Choose the same mod on both PCs. For the original four maps select `waw_gauntlet` under **Mods** or use `+set fs_game mods/waw_gauntlet`. For `waw_gauntlet/kino`, select **Copy Kino option** and paste `+set fs_game mods/waw_gauntlet/kino +set bz_kino_installed 1 +set bz_kino_mounted 1` into Steam’s **Properties → Launch Options** before starting WaW. The last two settings enable the Kino menus and tell WaW the map is loaded. Remove the launch option to return to normal startup.
3. Sign in to the online profile, host an online co-op lobby and invite from WaW’s friends list. A successful invite can still lead to a missing `kinodertoten.ff` if either PC has an older mod or lacks the map. Recheck both installations. Steam play across two PCs still needs a full match test.

### Operator-only Steam sync on Linux

From the repository root with Python 3.11+, inspect first. Close WaW before applying. Supply your own A-Grand folder and the audited release with its adjacent manifest.

```sh
python3 extras/kino/steam_sync.py --check
python3 extras/kino/steam_sync.py --apply --release dist/release/waw_gauntlet --kino /path/to/kinodertoten_updated
python3 extras/kino/steam_sync.py --check
```

The default destination is `~/.local/share/Steam/steamapps/compatdata/10090/pfx/drive_c/users/steamuser/AppData/Local/Activision/CoDWaW/mods`. Override it with `--steam-mods` for another library. Use `--game` for the English WaW folder. Without `--kino`, sync checks the map already in that mods folder. An existing map must pass its hashes. Move an unsupported copy outside mods yourself before retrying. Leave the verified map there while playing.

Only **--apply** installs files. A verified backup of any previous mod goes in the printed timestamped folder under `CoDWaW/backups` or your `--backup-root` outside mods. To revert, close WaW, move the new `waw_gauntlet` outside mods and copy the backup back as `mods/waw_gauntlet`. Preserve its links. The Linux launcher updater never syncs Steam.

## Play solo

On Windows, follow the setup steps below, then open **Play WaW Zombies (Solo).cmd**. On Linux, open **WaW Zombies**. With a named local profile and no online accounts, the private Linux launcher chooses offline play automatically. Host and Join use the same shortcut on Windows. You can still use **Select Online Profile** from the main menu. If WaW asks for an online profile, choose **Cancel**, then **No** to play offline. Choose **Solo → Enhanced Mode → Kino der Toten** for a single map, or choose a Gauntlet mode for a longer run.

Kino starts with the mode you picked. The launcher handles the UGX vote automatically. On Wayland, a dedicated fullscreen Xwayland window stays open across map changes and shows the destination and Stage. WaW reloads in the background because the two sets of scripts and sounds conflict. Solo restarts continue through the mission briefing automatically. On Linux it restores your named offline profile between launches if WaW temporarily switches to `$$$`.

Hold Use (F) at the counter for perks and classes. Look by the stairs for Squad and Pack-a-Punch. Roguelite replaces the perk shop with three machines drawn from the lobby, lower hall, dressing room, backstage and alley. Turn on power at the stage to use them. Return to a powered stock machine for Tier II once you own its perk. The teleporter takes you to UGX’s Pack-a-Punch in the projection room. Use the lobby Station for elemental weapons and Double Pack-a-Punch. Kino uses UGX weapons. If the next map lacks your gun, you get a substitute until your gun is available again. Buy melee weapons on the original maps and bring them to Kino in the Gauntlet.

**Roguelite** — Only Roguelite rolls Directives and Bounties on Kino from Stage 2. Check the Stage badge for the rule and STATUS for the squad challenge. Finish before the map changes for points and Max Ammo.

On the four original maps, doors you opened stay open and power stays on when you return. Kino resets its doors and power on every visit.

On a stock installation, WaW still looks for a Kino loading movie under the game’s `main/video` and `raw/video` folders and tries `default.bik` when it finds none. The theatre artwork covers the movie in the Solo briefing. The launcher leaves the game files alone. Loading time varies by PC.

At 2560×1440, use your desktop screenshot tool. WaW’s built-in `screenshotJPEG` command (F12 on the test profile) can exceed the engine’s memory limit and end the game.

## Windows setup

1. Install English Steam World at War 1.7 and start it once. Exit the game. Each player needs their own copy and the same playtest build.
2. Install A-Grand’s **kinodertoten_updated** (UGX 1.0.4) separately. Paste `%LOCALAPPDATA%\Activision\CoDWaW\mods\kinodertoten_updated` into Explorer. You should see `kinodertoten.ff` directly inside that folder.
3. Extract **all** of the Windows kit to a writable folder. Keep the files together. The **Windows Friend Kit** includes the mod, launcher and Python. If you downloaded the smaller helper instead, install the matching 0.30.0 release under `mods` first. Use the same build on every machine. Earlier kits are incompatible.
4. Open **WaW-Zombies.cmd** and choose **Setup & Updates → Setup Kino**, or double-click **Setup Kino.cmd**. It finds Steam libraries, checks both builds and links the files. If Steam detection fails, drag `CoDWaW.exe` onto Setup and onto the launcher you use to play. If an older build blocks setup, move the old `waw_gauntlet` folder outside `mods` with WaW closed and rerun Setup with the release kit.
5. Double-click **Play WaW Zombies (Solo).cmd** for the main menu, or use Host and Join below. If prompted to create an online profile, choose **Cancel**, then **No**. Repeat after a restart.

## Host and join with one invite

Use **Tailscale for remote friends** or a **private LAN at home**. For remote play, sign in on both PCs and make sure the devices can reach each other. Everyone needs the same launcher and game build. Keep the launcher windows open across all five maps.

1. **Host** opens **Host Kino Co-op.cmd**. Send the entire `WAW1-` invite privately to one friend. Host tries to copy it to the clipboard. Game Setup hides the generated lobby password. The invite works once for five minutes. The default is Zombie Gauntlet on Kino.
2. **Friend** opens **Join Kino Co-op.cmd**, pastes the invite once and presses Enter. The paste stays hidden. Check the host address and network shown. Join opens **Find Game** with **Source** set to **LAN**. Check the mode and map, then select the host. Refresh if needed.
3. **Host** waits until everyone appears before choosing **Start Fresh Run**. For each additional friend, return to the Host window after the previous friend joins and type **I** then Enter. That replaces any unused invite. **X** cancels an unused invite. **R** revokes all coordinator access. Restart Host for a fresh lobby password.
4. When the Run crosses between Kino and an original map, the launchers restart WaW with the right files. The host restores the Run locally. Guests pick the host again in the LAN list. Wait for everyone before **Continue Run**. Switching between original maps or changing modes keeps WaW open. If the host picks Solo and switches between Kino and an original map, the private session ends.

**If joining fails**, check both PCs' clocks and the address printed by Host. Host prefers a verified Tailscale adapter, then a private LAN address. If you see **shared address space**, check the adapter yourself. The address alone cannot confirm Tailscale. At home, use the same LAN segment. If Host chose another adapter, use `--bind` with your home IPv4. Allow the launcher on TCP 28961 and WaW on UDP 28960 only for your friends on that network. Never forward router ports. A successful invite proves that the launchers can talk. WaW's LAN discovery may still fail across a routed network such as Tailscale. Try the same home LAN if the lobby never appears.

Join waits up to three minutes for a ready lobby. During play, a missing or unverified coordinator response leaves WaW running. Join retries automatically. If Host exits entirely, finish or leave your current game yourself and get a fresh invite for the next session.

**Keep the invite and clipboard private.** Anyone who obtains an unused invite can claim it. Only share it with a trusted friend. The launcher authenticates both sides and each update, and masks the lobby password. Map and mode are visible on the LAN. WaW can echo the password in its live `console.log` when changing profiles. The launcher filters credentials from archived logs in `sessions`. It clears the temporary config once the lobby or LAN browser opens and cleans up abandoned configs on the next start. Keep raw game files and logs private, especially after a crash.

**Manual parties** can use `play.cmd`, `--coop` or **Cooperative → Host LAN** from the five-map launcher to open Enhanced on Kino without private invites. An unmanaged party stays on its current map package.

### Playtest limits

The launcher uses WaW's LAN browser after profile selection. Steam WaW 1.7 under Proton rejected `+connect` as an unknown command. A ready host has the expected socket, party host flags and map in the game log. One-PC testing confirmed host lobby startup, guest LAN scanning and the generated `g_password` on both sides. WaW clears the separate guest `password` field during profile selection. Join now copies the lobby password back into that field when opening the LAN browser. Whether WaW enforces the password, discovers a remote lobby, admits a second player and restores both inventories across restarts still needs two licensed PCs. Restrict network access even with the lobby password set.

## Local installation

Use Python 3.11 or newer. With WaW closed, point the installer at both existing dependencies and the destination profile’s mods directory.

```sh
python3 build.py --kino /path/to/kinodertoten_updated --release /path/to/waw_gauntlet --mods /path/to/CoDWaW/mods --game /path/to/english-WaW
```

Keep the release’s `manifest.json` beside the `waw_gauntlet` folder. The Friend Kit includes the matching `release-hashes.json`. Setup checks the release against that manifest and verifies A-Grand’s files against their pinned hashes. It adds a nested `kino` folder to a matching installation or creates a fresh `waw_gauntlet` in an empty destination. It refuses to replace existing files. Keep the sources in place. Linux uses symbolic links. Windows uses hard links or copies across drives. Both Solo and LAN use the LAN layout, which loads the Gauntlet menus first.

Setup creates `kino/zz_kino_lan.iwd` locally from the English lobby font and the verified scripts. It restores Kino’s damage feedback, zombie and wall-buy checks, power-up sounds and vision callbacks. The launcher checks these files on every start. If you have an older font-only archive, close WaW, move the nested `kino` folder outside `mods` and repeat setup with the matching kit. Leave A-Grand’s files in place.

On Linux, the private launcher disables WaW’s skin cache on all five maps to prevent WineD3D from dropping zombie heads and body parts. Native Windows keeps its renderer settings.

On Linux, keep `window.py` next to `play.py`. The continuous window requires Wayland, Xwayland, GTK 3, PyGObject and pycairo. Other desktops and Windows use separate game windows. Use a dedicated Proton playtest directory with the stock game in `game` and the initialized private prefix in `test/pfx`. Use its own CoDWaW mods directory above. The private directory must have a `.kino-private` marker. Only use a disposable dedicated prefix because the launcher can stop its Wine server after WaW finishes shutting down. Leave Steam’s normal prefix alone.

```sh
python3 play.py --root /path/to/private-directory
python3 play.py --root /path/to/private-directory --map kinodertoten --mode enhanced
python3 play.py --root /path/to/private-directory --coop-host
python3 play.py --root /path/to/private-directory --coop-host --map nazi_zombie_factory --mode roguelite
python3 play.py --root /path/to/private-directory --coop-join
```

On Linux the launcher uses the focused Hyprland monitor, then tries Wayland (`wlr-randr`) and X11 (`xrandr`). If those fail, it uses 1280×720. Pass `--resolution 1920x1080` to choose a mode explicitly. Windows keeps WaW’s configured resolution unless you pass the override.

The private launcher clears WaW’s stale crash marker before each start. WaW may also detect a change in CPU speed or graphics hardware. With Python Xlib and XTEST, the private Xwayland window automatically selects **No** on WaW’s English **Set Optimal Settings?** and **Improper Quit Detected** dialogs during startup. If you see it elsewhere, choose **No** to keep your settings.

A Linux desktop launch of Host copies the invite and tries to show a generic notification. Paste it into a private chat. If copying fails, launch Host in a terminal. Use a terminal for more than one invite. On Wayland the backdrop names the destination and shows when Join is waiting for the host.

Host accepts `--bind`, `--game-port` and `--coord-port`. For example, use `--coop-host --bind 192.168.1.20` if that is your home adapter. Public and wildcard binds are refused. Join reads the invite at its prompt or from standard input. Never put it on a command line. On Windows substitute `runtime\python.exe` for `python3` and omit `--root`.

## Build the Windows kit

From the repository root, use the [official Python 3.11.9 x64 embedded ZIP](https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip). The packager verifies its SHA-256 and both release files. Build from a clean checkout. Use `--allow-dirty` only for local tests. Omit `--include-release` for a helper-only kit. Neither version includes A-Grand files or WaW assets.

```sh
python3 extras/kino/package_windows.py --python-zip /path/to/python-3.11.9-embed-amd64.zip --include-release dist/release/waw_gauntlet --out /path/to/WaW-Zombies-0.30.0-Kino-Windows-Kit.zip
```
