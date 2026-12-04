#!/usr/bin/env python3
"""Capture WaW menu references at 720p or 1080p in one isolated game session."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import build_mod
from waw_harness import bridge, capture, frontend, input as xinput, menu_rects, scenarios, session

MAPS = ("prototype", "asylum", "sumpf", "factory")
ENHANCED_GATES = ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled",
                  "bz_elements_enabled", "bz_companions_enabled")
RENDER_SETTLE = 0.65
STOCK_FRONTEND_READY = "Save Message First Frame Shown:"


@dataclass(frozen=True)
class StationFrame:
    name: str
    station: str
    points: int
    text: tuple[tuple[str, str], ...]
    preset: str = ""


STATION_FRAMES = (
    StationFrame("perks_fresh", "perks", 40000, (
        ("perk_juggernog", "BUY 2500"), ("t2_juggernog", "REQ TIER 1"), ("apex_double_ammo", "BUY 10000"),
    )),
    StationFrame("perks_mixed", "perks", 1100, (
        ("perk_juggernog", "OWNED"), ("perk_staminup", "OWNED"), ("t2_juggernog", "OWNED"),
        ("apex_double_ammo", "OWNED"), ("perk_speed_cola", "NEED 3000"),
    )),
    StationFrame("class_none", "class", 40000, (("class_titan", "SELECT 7000"),)),
    StationFrame("class_selected", "class", 40000, (("class_titan", "ACTIVE"), ("class_assassin", "SWAP 7000"))),
    StationFrame("class_short", "class", 6999, (
        ("class_titan", "ACTIVE"), ("class_assassin", "NEED 7000"),
    ), preset="class_selected"),
    StationFrame("arsenal_fresh", "arsenal", 40000, (("companion_up1", "No Companion"), ("gear_war_club", "BUY 5000"))),
    StationFrame("arsenal_mixed", "arsenal", 3200, (
        ("companion_up1", ": RIFLE to "), ("companion_up2", ": LMG to "),
        ("gear_war_club", "EQUIP FREE"), ("portal", "READY (2)"),
    )),
    StationFrame("pap_plain_gun", "pap", 40000, (
        ("pap_weapon", "Acid Sprayer"), ("pap_tier", "UNUPGRADED"),
        ("pap_single_pap", "UPGRADE 5000"), ("pap_double_pap", "PACK-A-PUNCH FIRST"),
    )),
    StationFrame("pap_tier1_gun", "pap", 40000, (
        ("pap_weapon", "Acid Sprayer"), ("pap_tier", "PACK-A-PUNCH I"),
        ("pap_single_pap", "UPGRADED"), ("pap_double_pap", "UPGRADE 5000"),
    )),
    StationFrame("pap_double", "pap", 40000, (
        ("pap_weapon", "Acid Sprayer"), ("pap_tier", "PACK-A-PUNCH II"),
        ("pap_single_pap", "UPGRADED"), ("pap_double_pap", "MAXED (II)"),
    )),
    StationFrame("pap_short", "pap", 4999, (
        ("pap_single_pap", "UPGRADED"), ("pap_double_pap", "NEED 5000"),
    ), preset="pap_tier1_gun"),
    StationFrame("pap_no_primary", "pap", 40000, (
        ("pap_weapon", "NONE"), ("pap_tier", "NO PRIMARY"), ("pap_single_pap", "HOLD A PRIMARY"),
        ("pap_double_pap", "HOLD A PRIMARY"),
    )),
)


def map_arg(value: str) -> str:
    short = value.removeprefix("nazi_zombie_")
    if short not in MAPS:
        raise argparse.ArgumentTypeError(f"choose from {', '.join(MAPS)}, or use the full nazi_zombie_* name")
    return f"nazi_zombie_{short}"


@contextmanager
def private_prefix(requested: Path | None):
    if requested is not None:
        prefix = requested.expanduser().resolve()
        appdata = session.appdata_for(prefix).resolve()
        if (prefix == session.DEFAULT_PLAYTEST_PREFIX.resolve()
                or not appdata.is_relative_to(prefix)
                or not (appdata / "mods" / build_mod.MOD_NAME).resolve().is_relative_to(prefix)
                or not (appdata / "main").resolve().is_relative_to(prefix)
                or prefix.is_relative_to(build_mod.DEFAULT_STEAM_ROOT.resolve())):
            raise ValueError("--playtest-prefix must be a private copy of the playtest prefix")
        yield prefix
        return

    with tempfile.TemporaryDirectory(prefix="menulab-", dir=build_mod.DEFAULT_DEV_ROOT) as directory:
        prefix = Path(directory)
        subprocess.run(["cp", "-a", "--reflink=always", f"{session.DEFAULT_PLAYTEST_PREFIX}/.", str(prefix)],
                       check=True)
        yield prefix


def contact_sheet(directory: Path, labels: list[str]) -> Path:
    output = directory / "contact_sheet.png"
    command = ["montage", "-font", "DejaVu-Sans", "-pointsize", "17",
               "-background", "#16181c", "-fill", "white"]
    for label in labels:
        command.extend(["-label", label, str(directory / f"{label}.png")])
    subprocess.run([*command, "-tile", "3x", "-geometry", "384x216+8+8", str(output)], check=True, timeout=30)
    return output


def point_in_client(window: xinput.GameWindow, x: int, y: int) -> tuple[int, int]:
    """Map a calibrated fullscreen frontend point from the 1280x720 reference."""
    left, top = window.client_origin
    width, height = window.client_size
    return left + round(x * width / 1280), top + round(y * height / 720)


def frontend_mode(mode: int, *, queued: bool = False) -> list[str]:
    dvars = {
        "waw_game_mode": str(mode),
        "gauntlet_enabled": str(int(mode == 2)),
        "bz_enabled": str(int(mode != 0)),
        "gauntlet_pending_transition": str(int(queued)),
        "gauntlet_next_map": "nazi_zombie_factory" if queued else "",
        "gauntlet_lobby_status": "NEXT STAGE: CYCLE 1 - STAGE 3/4 - DER RIESE" if queued else "",
    }
    if mode:
        dvars.update(ui_gametype="zom", ui_netGametypeName="zom", ui_netGametype="1")
        # The stock map preview reads the arena index independently of ui_mapname.
        dvars["ui_currentNetMap"] = "16" if queued else "13"
        dvars["ui_mapname"] = "nazi_zombie_factory" if queued else "nazi_zombie_prototype"
    return [f'set {name} "{value}"' for name, value in dvars.items()]


class MenuCapture:
    def __init__(self, engine: session.EngineSession, directory: Path):
        self.engine = engine
        self.directory = directory
        self.tail = engine.tail
        self.frames = []
        self.unavailable = {}

    def wait(self, predicate, description: str, *, seconds: float = 12):
        result = self.tail.wait_until(predicate, seconds, alive=self.engine.alive)
        if not result:
            detail = next((msg for _, msg in self.tail.fatal), "")
            raise RuntimeError(f"Waiting for {description} failed" + (f": {detail}" if detail else ""))
        return result

    def find_window(self) -> None:
        self.window = self.wait(lambda _: self.input.find_game_window(), "game window")
        self.input.focus(self.window)
        width, height = self.window.client_size
        actual_size = f"{width}x{height}"
        if actual_size != self.engine.r_mode:
            raise RuntimeError(f"Expected {self.engine.r_mode}, got {actual_size}")

    def press(self, key: str) -> None:
        self.input.press(key)

    def click(self, x: int, y: int) -> None:
        self.input.click(*point_in_client(self.window, x, y))

    def grab(self, label: str, *, park_cursor: bool = True, **details) -> None:
        if park_cursor:
            # WaW may discard the first motion during a change of key catcher.
            self.input.move(*point_in_client(self.window, 14, 14))
            time.sleep(0.12)
            self.input.move(*point_in_client(self.window, 7, 8))
        time.sleep(RENDER_SETTLE)
        frame = capture.capture_frame(self.engine.display_name, self.directory / f"{label}.png",
                                      region=(*self.window.client_origin, *self.window.client_size))
        self.frames.append({**frame.to_dict(), "path": frame.path.name, **details})
        print(f"  {frame.path.name}", flush=True)

    def console(self, command: str) -> None:
        self.press("grave")
        for key in command:
            self.input.press("space" if key == " " else key, duration_s=0.045)
        self.press("Return")
        self.press("grave")

    def set_mode(self, mode: int, *, queued: bool = False) -> None:
        cfg = build_mod.MENU_LAB_FRONTEND_CFG
        path = self.engine.appdata / "main" / cfg
        path.write_text("\n".join(frontend_mode(mode, queued=queued)) + "\n", encoding="ascii")
        try:
            cursor = self.tail.cursor()
            self.press("m")
            self.wait(lambda tail: f"execing {cfg}" in tail.slice(cursor)
                      and tail.dvar_history("waw_game_mode")[-1:] == [str(mode)], f"mode {mode} config")
        finally:
            path.unlink(missing_ok=True)

    def wait_menu(self, since: int, names: set[str], *, seconds: float = 12) -> str:
        return self.wait(lambda tail: menu_seen(tail.slice(since), names), " or ".join(sorted(names)),
                         seconds=seconds)

    def open_frontend_menu(self, x: int, y: int, names: set[str]) -> str:
        cursor = self.tail.cursor()
        for _ in range(3):
            self.click(x, y)
            opened = self.tail.wait_until(lambda tail: menu_seen(tail.slice(cursor), names), 3.0, alive=self.engine.alive)
            if opened:
                return opened
        raise RuntimeError(f"Could not open {' or '.join(sorted(names))}")

    def station_frames(self, transport: bridge.Bridge) -> None:
        send_checked(transport, "invuln 1")
        send_checked(transport, "freeze_ai 1")
        # Let the stock intro captions clear even when the engine is rendering slowly.
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if int(send_checked(transport, "ping").ack.fields["t"]) >= 16000:
                break
            time.sleep(0.45)
        else:
            raise RuntimeError("The game clock did not reach 16 seconds before the Station captures")
        for spec in STATION_FRAMES:
            send_checked(transport, f"points {spec.points}")
            cursor = self.tail.cursor()
            reply = send_checked(transport, f"menu_lab {spec.preset or spec.name}")
            menu = f"bz_station_{spec.station}"
            self.wait(lambda tail: tail.first_since(cursor, "BZ_EVENT", "STATION_OPEN", menu=menu, score=str(spec.points)),
                      f"{spec.name} to open")
            expected = {f"ui_bz_{key}": value for key, value in spec.text}
            expected["ui_bz_score"] = f"POINTS: {spec.points}"
            state = checked_state(reply.ack.fields, expected)
            if not state:
                raise RuntimeError(f"Unexpected {spec.name} state. Expected {expected}, got {reply.ack.raw}")
            self.grab(spec.name, menu=menu, dvars=state)
            cursor = self.tail.cursor()
            self.press("Escape")
            self.wait(lambda tail: tail.first_since(cursor, "BZ_EVENT", "STATION_CLOSE", menu=menu),
                      f"{spec.name} to close")

    def frontend_frames(self) -> None:
        cursor = self.tail.cursor()
        self.console("disconnect")
        self.wait_menu(cursor, {"main", "main_text"})
        self.finish_profile_prompt(cursor)
        time.sleep(0.8)
        self.open_frontend_menu(100, 150, {"main_solo"})
        self.grab("solo_menu", menu="main_solo")
        self.press("Escape")
        time.sleep(0.4)

        self.open_frontend_menu(100, 186, {"main_online"})
        lobby = self.open_frontend_menu(120, 239, frontend.LOBBIES)
        self.open_frontend_menu(120, 172, {"pc_gamesetup_coop"})
        time.sleep(0.6)
        for mode, label in enumerate(("classic", "enhanced", "gauntlet")):
            self.set_mode(mode)
            self.grab(f"game_setup_{label}", menu="pc_gamesetup_coop")
        self.set_mode(2, queued=True)
        self.grab("game_setup_gauntlet_queued", menu="pc_gamesetup_coop")
        self.press("Escape")
        time.sleep(0.5)
        self.set_mode(1)
        self.grab("lobby_enhanced", menu=lobby)
        self.set_mode(2)
        self.grab("lobby_gauntlet", menu=lobby)
        self.set_mode(2, queued=True)
        self.grab("lobby_gauntlet_queued", menu=lobby)

    def finish_profile_prompt(self, since: int) -> None:
        # Returning from a direct map boot runs the retail frontend's profile lookup.
        self.wait(lambda tail: tail.dvar_history("dw_popup", since)[-1:] == [""], "frontend profile lookup")
        state = self.tail.dvar_snapshot()
        if state.get("dw_numaccounts") != "0" or state.get("ui_showOnlineOfflineButton") != "0":
            return
        time.sleep(0.45)
        self.click(170, 432)  # Cancel Create Online Profile
        time.sleep(0.5)
        cursor = self.tail.cursor()
        self.click(170, 432)  # No on the Notice, load the retail offline profile
        # The retail offline profile reloads the renderer and the frontend fastfiles.
        self.wait_menu(cursor, {"main_text"}, seconds=45)
        time.sleep(2.0)
        self.find_window()  # Loading the offline profile recreates the client window.

    def stock_frames(self, map_name: str) -> None:
        # The stock boot can show the opening cinematics or land directly at the main menu.
        for _ in range(4):
            if self.tail.wait_until(lambda tail: STOCK_FRONTEND_READY in tail.text, 2, alive=self.engine.alive):
                break
            self.press("Escape")
        self.wait(lambda tail: STOCK_FRONTEND_READY in tail.text, "stock main menu")
        time.sleep(0.8)
        self.grab("stock_main")
        self.click(100, 346)  # Options & Controls
        self.grab("stock_options")
        self.press("Escape")
        time.sleep(0.5)

        map_index = MAPS.index(map_name.removeprefix("nazi_zombie_"))
        for point in ((100, 150), (125, 222), (130, 585)):  # Solo, Mission Select, Nazi Zombies
            self.click(*point)
            time.sleep(0.65)
        cursor = self.tail.cursor()
        self.click(130, 164 + 30 * map_index)
        self.stock_spawn(map_name, cursor)
        with self.input.hold("Tab"):
            self.grab("stock_solo_objectives", park_cursor=False)
        time.sleep(0.4)
        cursor = self.tail.cursor()
        self.press("Escape")
        self.wait(lambda tail: "1" in tail.dvar_history("cl_paused", cursor), "stock pause menu")
        self.grab("stock_zombies_pause")
        self.click(1145, 223)  # Quit, then confirm
        time.sleep(0.6)
        cursor = self.tail.cursor()
        self.click(175, 432)
        self.wait(lambda tail: "0" in tail.dvar_history("cl_ingame", cursor), "return from stock Solo")
        time.sleep(1.5)
        self.find_window()

        for point in ((100, 186), (120, 239), (120, 172)):  # Cooperative, Host LAN, Game Setup
            self.click(*point)
            time.sleep(0.65)
        self.click(380, 135)  # Cycle the Game Type from Campaign Co-op to Nazi Zombies.
        self.wait(lambda tail: tail.dvar_history("ui_netGametypeName")[-1:] == ["zom"], "stock Co-op Zombies setup")
        self.click(1020, 336 + 33 * map_index)
        self.grab("stock_game_setup")
        self.click(982, 695)  # Ok
        self.grab("stock_lan_lobby")
        cursor = self.tail.cursor()
        self.click(110, 133)  # Start Match
        if self.tail.dvar_snapshot().get("party_playerCount", "1") == "1":
            self.grab("stock_scoreboard_blocked")
            self.unavailable["stock_scoreboard"] = "Retail Start Match requires two players. Solo Tab shows Mission Objectives."
            return
        self.stock_spawn(map_name, cursor)
        with self.input.hold("Tab"):
            self.grab("stock_scoreboard", park_cursor=False)

    def stock_spawn(self, map_name: str, since: int) -> None:
        def load_state(tail):
            if not tail.map_loads or tail.map_cursor() < since or tail.current_map != map_name:
                return None
            if "1" in tail.dvar_history("cl_ingame", since):
                return "spawned"
            if "1" in tail.dvar_history("sv_paused", tail.map_cursor()):
                return "click_start"
            return None

        if self.wait(load_state, f"stock {map_name} to load", seconds=45) == "click_start":
            time.sleep(0.6)
            self.click(640, 570)  # Click to Start the Mission
            self.wait(lambda tail: "1" in tail.dvar_history("cl_ingame", since), "stock Zombies spawn", seconds=45)
        self.find_window()
        scenarios.wait_rendered(self.engine.display_name, self.window, self.directory / ".render.png", 15, 5)
        time.sleep(2.0)


def menu_seen(log: str, names: set[str]) -> str | None:
    return next((beacon.menu for beacon in frontend.parse_menu_beacons(log) if beacon.menu in names), None)


def send_checked(transport: bridge.Bridge, command: str) -> bridge.BridgeReply:
    reply = transport.send(command)
    if not reply.ok:
        raise RuntimeError(f"{command}: {reply.ack.raw}")
    return reply


def checked_state(actual: dict[str, str], expected: dict[str, str]) -> dict[str, str]:
    state = {key: actual.get(key, "") for key in expected}
    matches = all(value in state[key] if value.startswith(":") else value == state[key]
                  for key, value in expected.items())
    return state if matches else {}


def run(engine: session.EngineSession, directory: Path, map_name: str, *, stock: bool,
        stations_only: bool = False) -> MenuCapture:
    dist = None if stock else build_mod.profile_dist_dir(build_mod.PROFILE_TEST)
    dvars = (("con_enable", "1"), ("cg_drawFPS", "0"), ("r_aaSamples", "1"), ("net_ip", "127.0.0.1"))
    # Keep concurrent playtest clients on different ports, with LAN traffic local.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1", 0))
        dvars += (("net_port", str(udp.getsockname()[1])),)
    if not stock:
        dvars += (*bridge.BRIDGE_BOOT_DVARS, ("bzt_menu", "boot"), ("bzt_menu_lab", "1"), ("gauntlet_enabled", "0"))
        dvars += tuple((gate, "1") for gate in ENHANCED_GATES)
    rig = MenuCapture(engine, directory)
    try:
        engine.launch(
            "" if stock else map_name, dvars,
            ready=(lambda tail: "Controller #0 signed in locally" in tail.text) if stock else
                  (lambda tail: tail.first_since(0, "BZT", "READY", map=map_name)),
            expected_dist=dist, launch_cmd="" if stock else "+devmap",
            extra_args=bridge.launch_args() if dist else (),
            before_launch=(lambda: bridge.install_binds(engine.appdata, dist.parent / bridge.BINDS_CFG_NAME)) if dist else None,
        )
        with xinput.XInput(engine.display_name) as rig.input:
            rig.find_window()
            if stock:
                rig.stock_frames(map_name)
            else:
                rig.station_frames(bridge.Bridge(engine.appdata, engine.tail, rig.press))
                if not stations_only:
                    rig.frontend_frames()
    finally:
        engine.stop_game()
        if dist:
            bridge.remove_bridge_files(engine.appdata)
    return rig


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map", type=map_arg, default="factory")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--station-resolution", choices=("1280x720", "1920x1080"),
                        help="Capture only the Station menus at the selected client size.")
    parser.add_argument("--playtest-prefix", type=Path, help="Private reflink copy. Defaults to a temporary copy.")
    parser.add_argument("--skip-build", action="store_true", help="Reuse the current worktree's test build.")
    parser.add_argument("--stock", action="store_true", help="Capture the original game using an empty fs_game.")
    args = parser.parse_args(argv)
    if args.stock and args.station_resolution:
        parser.error("--station-resolution requires the mod's Station menus")
    resolution = args.station_resolution or session.DEFAULT_R_MODE
    started = time.monotonic()
    out = args.out.expanduser().resolve()
    try:
        if not shutil.which("montage"):
            raise RuntimeError("Install ImageMagick's montage command to write the contact sheet")
        with private_prefix(args.playtest_prefix) as prefix:
            if not args.stock and not args.skip_build:
                build_mod.build_and_optionally_deploy(profile=build_mod.PROFILE_TEST)
            build_id = None
            if not args.stock:
                manifest = build_mod.profile_dist_dir(build_mod.PROFILE_TEST).parent / "manifest.json"
                build_id = json.loads(manifest.read_text(encoding="utf-8"))["build_id"]
            geometry = session.WINDOWED_GEOMETRY if resolution == session.DEFAULT_R_MODE else "2000x1200x24"
            with session.EngineSession(role="menu capture", prefix=prefix, geometry=geometry,
                                       r_mode=resolution) as engine:
                out.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(prefix=".capture-", dir=out) as pending:
                    directory = Path(pending)
                    try:
                        rig = run(engine, directory, args.map, stock=args.stock,
                                  stations_only=args.station_resolution is not None)
                    finally:
                        (out / "console.log").write_text(engine.tail.text, encoding="latin1")
                    contact_sheet(directory, [frame["label"] for frame in rig.frames])
                    duration = round(time.monotonic() - started, 2)
                    size = rig.window.client_size
                    scale, x, y = menu_rects.pillarbox(*size)
                    report = {
                        "map": args.map, "profile": "stock" if args.stock else "test", "build_id": build_id,
                        "duration_s": duration, "launch_attempts": engine.launch_count, "client_size": size,
                        "station_virtual": {"size": [640, 480], "scale": scale, "offset_in_client": [x, y]},
                        "frames": rig.frames, "unavailable": rig.unavailable,
                    }
                    for path in directory.iterdir():
                        path.replace(out / path.name)
                    (out / "manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="ascii")
        print(f"Captured {len(rig.frames)} frames in {duration:.1f}s — {out / 'contact_sheet.png'}", flush=True)
        for screen, reason in rig.unavailable.items():
            print(f"Unavailable {screen} — {reason}", flush=True)
        return 0
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, scenarios.ScenarioFailure) as exc:
        print(f"ERROR: {exc}. See {out / 'console.log'} for engine output.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
