# WaW Zombies 0.27.0 · Kino playtest

The optional launcher adds A-Grand’s Kino der Toten to the four original maps in Enhanced, Zombie Gauntlet and Gauntlet Roguelite. Use an unmodified WaW 1.7 installation. No T4M is needed. Classic Mode in the WaW menu keeps the original four maps.

In Solo, click a **map name** to start immediately. In Host Setup, select a map and apply the settings. **In Rotation** controls later Stages. Click **Included** to exclude a map or **Excluded** to add it back. Choosing an excluded Start Map adds it back automatically. The host’s choices carry across map switches.

## Play solo

On Windows, follow the setup steps below, then open **Play WaW Zombies (Solo).cmd**. On Linux, open **WaW Zombies**. The private Solo launcher automatically chooses offline play when WaW finds no online accounts. You can still use **Select Online Profile** from the main menu. If WaW asks for an online profile, choose **Cancel**, then **No** to play offline. Choose **Solo → Enhanced Mode → Kino der Toten** for a single map, or choose a Gauntlet mode for a longer run.

Kino starts with the mode you picked. The launcher handles the UGX vote automatically. On Wayland, a dedicated fullscreen Xwayland window stays open across map changes and shows the destination and Stage. WaW reloads in the background because the two sets of scripts and sounds conflict. Solo restarts continue through the mission briefing automatically. On Linux it restores your named offline profile between launches if WaW temporarily switches to `$$$`.

Hold Use (F) at the counter for perks and classes. Look by the stairs for Squad and Pack-a-Punch. Roguelite replaces the perk shop with three machines drawn from the lobby, lower hall, dressing room, backstage and alley. Turn on power at the stage to use them. Return to a powered stock machine for Tier II once you own its perk. The teleporter takes you to UGX’s Pack-a-Punch in the projection room. Use the lobby Station for elemental weapons and Double Pack-a-Punch. Kino uses UGX weapons. If the next map lacks your gun, you get a substitute until your gun is available again. Buy melee weapons on the original maps and bring them to Kino in the Gauntlet.

On the four original maps, doors you opened stay open and power stays on when you return. Kino resets its doors and power on every visit.

At 2560×1440, use your desktop screenshot tool. WaW’s built-in `screenshotJPEG` command (F12 on the test profile) can exceed the engine’s memory limit and end the game.

## Windows setup

1. Install English Steam World at War 1.7 and start it once. Exit the game. Each player needs their own copy and the same playtest build.
2. Install A-Grand’s **kinodertoten_updated** (UGX 1.0.4) separately. Paste `%LOCALAPPDATA%\Activision\CoDWaW\mods\kinodertoten_updated` into Explorer. You should see `kinodertoten.ff` directly inside that folder.
3. Extract **all** of the Windows kit to a writable folder. Keep the files together. The **Windows Friend Kit** includes the mod, launcher and Python. If you downloaded the smaller helper instead, install the matching 0.27.0 release under `mods` first. Use the same build on every machine. Earlier kits are incompatible.
4. Double-click **Setup Kino.cmd**. It finds Steam libraries, checks both builds and links the files. If Steam detection fails, drag `CoDWaW.exe` onto Setup and onto the launcher you use to play. If an older build blocks setup, move the old `waw_gauntlet` folder outside `mods` with WaW closed and rerun Setup with the release kit.
5. Double-click **Play WaW Zombies (Solo).cmd** for the main menu, or use Host and Join below. If prompted to create an online profile, choose **Cancel**, then **No**. Repeat after a restart.

## Host and join on a trusted LAN

The launchers coordinate WaW restarts across all five maps. **Guests still select the host in WaW after each restart.** Keep the launcher windows open. Everyone must use Host or Join, including players starting on the original maps.

1. **Host** runs **Host Kino Co-op.cmd**. Share your LAN IPv4 address and the printed pairing code privately. On Windows, `ipconfig` shows your IPv4 address. The default is Zombie Gauntlet on Kino. Leave the starting map as selected.
2. **Guests** run **Join Kino Co-op.cmd**, enter the host IP and pairing code, and wait for the host lobby. Select the host from the LAN list. If necessary, open **Cooperative → Find Game → Source → LAN** and refresh.
3. **Host** waits until everyone appears in the lobby before choosing **Start Fresh Run**.
4. Crossing between Kino and any original map closes WaW and starts the right mod on each PC. The host loads the saved Run locally. Guests select the host again, then the host waits for everyone and chooses **Continue Run**. Between original maps, use the usual lobby flow.

Use the same LAN segment for WaW discovery. Allow WaW and the launcher on your private network. Defaults are UDP 28960 for WaW and TCP 28961 for coordination. The code authenticates HTTP requests but travels in clear text. It does not authenticate the in-game lobby. Do not expose these ports on the internet. Guests give up after 15 seconds of lost contact or 180 seconds waiting for a lobby. Session logs in `sessions` are private.

**Manual parties** can use `play.cmd` or `--coop` to open Kino without the coordinator. An unmanaged party stays on its current map package.

### Playtest limits

Steam WaW 1.7 under Proton reported `Unknown command "connect"` for `+connect 127.0.0.1:29870`. Direct `+map` and `+spdevmap` with system link bound UDP but rejected the local client as a join in progress. The launcher uses WaW’s LAN lobby after profile selection. Ready means the requested socket, party host flags and destination lobby map appeared in the current log. It does not guarantee discovery or gameplay. Single-machine checks cover the lobby, guest LAN scan and forced co-op handoffs. Starting with a second licensed PC, reconnecting and restoring each player's inventory still need a LAN playtest. Starting alone did not progress in the test lobby.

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
python3 play.py --root /path/to/private-directory --coop-join 192.168.1.20:28961
```

On Linux the launcher uses the focused Hyprland monitor, then tries Wayland (`wlr-randr`) and X11 (`xrandr`). If those fail, it uses 1280×720. Pass `--resolution 1920x1080` to choose a mode explicitly. Windows keeps WaW’s configured resolution unless you pass the override.

The private launcher clears WaW’s stale crash marker before each start. WaW may also detect a change in CPU speed or graphics hardware. With Python Xlib and XTEST, the private Xwayland window automatically selects **No** on WaW’s English **Set Optimal Settings?** and **Improper Quit Detected** dialogs during startup. If you see it elsewhere, choose **No** to keep your settings.

The host accepts `--bind`, `--game-port`, `--coord-port` and `--token`. The default bind address is `0.0.0.0`. Guests can use `--token` or enter the code when prompted. On Windows substitute `runtime\python.exe` for `python3` and omit `--root`.

## Build the Windows kit

From the repository root, use the [official Python 3.11.9 x64 embedded ZIP](https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip). The packager verifies its SHA-256 and both release files. Build from a clean checkout. Use `--allow-dirty` only for local tests. Omit `--include-release` for a helper-only kit. Neither version includes A-Grand files or WaW assets.

```sh
python3 extras/kino/package_windows.py --python-zip /path/to/python-3.11.9-embed-amd64.zip --include-release dist/release/waw_gauntlet --out /path/to/WaW-Zombies-0.27.0-Kino-Windows-Kit.zip
```
