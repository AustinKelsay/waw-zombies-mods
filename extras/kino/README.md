# WaW Zombies 0.25.0 · Kino playtest

The optional launcher adds A-Grand’s Kino der Toten to the four original maps in Enhanced, Zombie Gauntlet and Gauntlet Roguelite. Use an unmodified WaW 1.7 installation. No T4M is needed. Classic Mode in the WaW menu keeps the original four maps.

## Play solo

Open **WaW Zombies**. If WaW asks for an online profile, choose **Cancel**, then **No** to play offline. Choose **Solo → Enhanced Mode → Kino der Toten** for a single map, or choose a Gauntlet mode for a longer run.

Kino starts with the mode you picked. The launcher handles the UGX vote automatically. On Wayland, a dedicated fullscreen Xwayland window stays open across map changes and shows the destination and Stage. WaW reloads in the background because the two sets of scripts and sounds conflict. An original map can still ask you to click to start the mission. WaW waits for input in its pregame screen before gameplay scripts take over. The launcher leaves this and the online profile choice to you. On Linux it restores your named offline profile between launches if WaW temporarily switches to `$$$`.

Hold Use (F) at the counter for perks and classes. Look by the stairs for Squad and Pack-a-Punch. Roguelite replaces the perk shop with three machines drawn from the lobby, lower hall, dressing room, backstage and alley. Turn on power at the stage to use them. Return to a powered stock machine for Tier II once you own its perk. The teleporter takes you to UGX’s Pack-a-Punch in the projection room. Use the lobby Station for elemental weapons and Double Pack-a-Punch. Kino uses UGX weapons. When the next map lacks a gun, the mod selects a counterpart in the same weapon family.

At 2560×1440, use your desktop screenshot tool. WaW’s built-in `screenshotJPEG` command (F12 on the test profile) can exceed the engine’s memory limit and end the game.

## Play together

Both players need the **same 0.25.0 playtest** and **kinodertoten_updated** from A-Grand (UGX 1.0.4). The 0.24.0 add-on is incompatible. A Windows helper archive by itself contains neither dependency.

1. Open **Kino Co-op** on both PCs before forming a party. On Windows use **Play Kino Co-op.cmd**. The helper requires Python 3.11 or newer and both folders under `%LOCALAPPDATA%\Activision\CoDWaW\mods`. For a custom Steam library, drag CoDWaW.exe onto the helper.
2. Connect the usual way. On a LAN choose **Cooperative → Host LAN** on one PC and **Find Game → Source → LAN** on the other. Wait until both names appear.
3. Start Kino once both players are ready. Check that both players can move, open a station, finish a round and revive each other.

A party cannot follow a process restart. Start together on Kino to play Kino stages, or stay together on the original four maps. The two-player session and Windows path still need testing. Session logs are saved under `sessions` next to the launcher. Keep them private.

## Local installation

Use Python 3.11 or newer. With WaW closed, point the installer at both existing dependencies and the destination profile’s mods directory.

```sh
python3 build.py --kino /path/to/kinodertoten_updated --release /path/to/waw_gauntlet --mods /path/to/CoDWaW/mods
```

The installer checks both builds against the playtest hashes. It adds a nested `kino` folder to a matching installation or creates a fresh `waw_gauntlet` in an empty destination. It refuses to replace existing files. Keep the sources in place. Linux uses symbolic links. Windows requires hard links on the same volume. The launcher never loads UGX’s scripts on original maps.

On Linux, keep `window.py` next to `play.py`. The continuous window requires Wayland, Xwayland, GTK 3, PyGObject and pycairo. Other desktops and Windows use separate game windows. Use a dedicated Proton playtest directory with the stock game in `game` and the initialized private prefix in `test/pfx`. Use its own CoDWaW mods directory above. The private directory must have a `.kino-private` marker. Only use a disposable dedicated prefix because the launcher can stop its Wine server after WaW finishes shutting down. Leave Steam’s normal prefix alone.

```sh
python3 play.py --root /path/to/private-directory
python3 play.py --root /path/to/private-directory --map kinodertoten --mode enhanced
python3 play.py --root /path/to/private-directory --coop
```

On Linux the launcher uses the focused Hyprland monitor, then tries Wayland (`wlr-randr`) and X11 (`xrandr`). If those fail, it uses 1280×720. Pass `--resolution 1920x1080` to choose a mode explicitly. Windows keeps WaW’s configured resolution unless you pass the override.

The private launcher clears WaW’s stale crash marker before each start. WaW may also detect a change in CPU speed or graphics hardware. With Python Xlib and XTEST, the private Xwayland window automatically selects **No** on WaW’s English **Set Optimal Settings?** dialog during startup. If you see it elsewhere, choose **No** to keep your settings.

For solo Windows play use `py -3 play.py --game "C:\path\to\Call of Duty World at War"` after installation. Windows co-op setup uses the same installer.
