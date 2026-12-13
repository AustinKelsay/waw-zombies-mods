"""Offline tests for the Windows client kit, peer protocol, and client log scraper (TH-T6, #143).

Runs on every OS: only ``Win32`` itself needs Windows, so a fake stands in for it.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from waw_harness import capture, peer_protocol, win_client  # noqa: E402
from waw_harness.client_log import pair_asset_errors, scan_client_asset_errors  # noqa: E402
from waw_harness.logtail import LogTail  # noqa: E402


def bgrx(width: int, height: int, pixel) -> bytes:
    out = bytearray()
    for y in range(height):
        for x in range(width):
            r, g, b = pixel(x, y)
            out += bytes((b, g, r, 0))
    return bytes(out)


class TestDibConversion(unittest.TestCase):
    # 3x2 worked example, distinct in every channel and cell.
    PIXELS = {(0, 0): (255, 0, 0), (1, 0): (0, 255, 0), (2, 0): (0, 0, 255),
              (0, 1): (10, 20, 30), (1, 1): (200, 150, 100), (2, 1): (1, 2, 3)}

    def test_top_down_32bit_dib_round_trips_through_png(self) -> None:
        bits = bgrx(3, 2, lambda x, y: self.PIXELS[(x, y)])
        image = capture.decode_png(win_client.dib_to_png(bits, 3, 2))
        self.assertEqual((image.width, image.height, image.channels), (3, 2, 3))
        for (x, y), rgb in self.PIXELS.items():
            self.assertEqual(image.pixel(x, y), rgb, (x, y))

    def test_bottom_up_24bit_dib_drops_dword_padding(self) -> None:
        rows = []
        for y in (1, 0):  # bottom row first
            row = b"".join(bytes(reversed(self.PIXELS[(x, y)])) for x in range(3))
            rows.append(row + b"\xee" * 3)  # 9 bytes padded to 12
        image = win_client.dib_to_image(b"".join(rows), 3, 2, 24, top_down=False)
        for (x, y), rgb in self.PIXELS.items():
            self.assertEqual(image.pixel(x, y), rgb, (x, y))

    def test_short_or_unsupported_buffers_are_rejected(self) -> None:
        with self.assertRaisesRegex(win_client.WinClientError, "expected 24"):
            win_client.dib_to_image(b"\0" * 23, 3, 2)
        with self.assertRaisesRegex(win_client.WinClientError, "depth 16"):
            win_client.dib_to_image(b"\0" * 64, 3, 2, 16)


class TestPureHelpers(unittest.TestCase):
    def test_key_map_covers_the_x11_names_the_host_sends(self) -> None:
        for key, vk in (("Escape", 0x1B), ("Return", 0x0D), ("space", 0x20), ("F11", 0x7A), ("w", 0x57), ("F", 0x46), ("3", 0x33)):
            self.assertEqual(win_client.vk_for_key(key), vk, key)
        with self.assertRaises(win_client.WinClientError):
            win_client.vk_for_key("Hyper_R")

    def test_absolute_coords_span_the_virtual_desktop(self) -> None:
        self.assertEqual(win_client.absolute_coords(0, 0, (0, 0, 1920, 1080)), (0, 0))
        self.assertEqual(win_client.absolute_coords(1919, 1079, (0, 0, 1920, 1080)), (65535, 65535))
        # A monitor left of the primary gives the desktop a negative origin.
        self.assertEqual(win_client.absolute_coords(-1920, 0, (-1920, 0, 3840, 1080)), (0, 0))

    def test_launch_line_logs_everything_and_stays_windowed(self) -> None:
        cmd = win_client.launch_command(Path("/g"), Path("/a"), (("net_port", "28961"),), ("+exec", "bzt_binds.cfg"))
        joined = " ".join(cmd)
        self.assertTrue(cmd[0].endswith("CoDWaW.exe"))
        for part in ("+set logfile 2", "+set developer 1", "+set fs_game mods/waw_gauntlet", "+set r_fullscreen 0", "+set net_port 28961"):
            self.assertIn(part, joined)
        self.assertTrue(joined.endswith("+exec bzt_binds.cfg"))
        self.assertEqual(win_client.launch_env({})["SteamAppId"], "10090")

    def test_input_structs_match_the_win32_layout(self) -> None:
        self.assertEqual(ctypes.sizeof(win_client.INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
        self.assertEqual(ctypes.sizeof(win_client.BITMAPINFOHEADER), 40)
        up = win_client.key_input(0x25, 0x4B, up=True)  # Left arrow: extended scan code
        self.assertEqual((up.type, up.ki.wVk, up.ki.wScan), (win_client.INPUT_KEYBOARD, 0, 0x4B))
        self.assertEqual(up.ki.dwFlags, 0x8 | 0x2 | 0x1)
        down = win_client.key_input(0x46, 0x21, up=False)
        self.assertEqual(down.ki.dwFlags, 0x8)

    def test_kit_imports_without_the_posix_only_harness(self) -> None:
        code = ("import sys; sys.modules['fcntl'] = None; sys.path.insert(0, sys.argv[1]); "
                "import run_coop_peer_win; from waw_harness import win_client, peer_protocol; "
                "assert 'waw_harness.session' not in sys.modules and 'build_mod' not in sys.modules")
        subprocess.run([sys.executable, "-c", code, str(REPO_ROOT / "scripts")], check=True, timeout=60)

    @unittest.skipIf(sys.platform == "win32", "non-Windows guard")
    def test_win32_refuses_other_platforms(self) -> None:
        with self.assertRaisesRegex(win_client.WinClientError, "Windows desktop"):
            win_client.Win32()


class FakeEndpoint:
    def __init__(self):
        self.tail = LogTail(None)
        self.calls = []

    def open(self, dvars):
        print("engine chatter that must not reach the protocol stream")
        self.calls.append(("open", dvars))

    def poll(self):
        self.calls.append(("poll",))

    def click(self, x, y):
        self.calls.append(("click", x, y))

    def press(self, key, seconds):
        if key == "bad":
            raise ValueError("no such key")
        self.calls.append(("press", key, seconds))

    def frame(self, path):
        capture.write_png(capture.solid(4, 4, (9, 8, 7)), path)


class TestPeerProtocol(unittest.TestCase):
    def _serve(self, endpoint, *requests) -> list[dict]:
        out = io.StringIO()
        lines = [r if isinstance(r, str) else json.dumps(r) for r in requests]
        with patch("sys.stderr", io.StringIO()):
            peer_protocol.serve(endpoint, lines=[line + "\n" for line in lines], output=out)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_every_action_is_one_framed_json_reply(self) -> None:
        endpoint = FakeEndpoint()
        endpoint.tail.feed("first line\nsecond line\n")
        replies = self._serve(
            endpoint,
            {"action": "open", "dvars": [["net_port", "28961"]]},
            {"action": "poll", "generation": endpoint.tail.generation, "cursor": len("first line\n")},
            {"action": "click", "x": 320, "y": 240},
            {"action": "press", "key": "f", "seconds": 0.7},
            {"action": "frame"},
        )
        self.assertEqual(len(replies), 5)
        self.assertEqual(replies[0], {"result": None})
        self.assertEqual(replies[1], {"result": {"generation": 0, "log": "second line\n"}})
        self.assertEqual(endpoint.calls[0], ("open", (("net_port", "28961"),)))
        self.assertEqual(endpoint.calls[2:], [("click", 320, 240), ("press", "f", 0.7)])
        png = base64.b64decode(replies[4]["result"], validate=True)
        self.assertEqual(capture.decode_png(png).pixel(0, 0), (9, 8, 7))

    def test_generation_change_resends_the_whole_log(self) -> None:
        endpoint = FakeEndpoint()
        endpoint.tail.reset()
        endpoint.tail.feed("new boot\n")
        replies = self._serve(endpoint, {"action": "poll", "generation": None, "cursor": 999})
        self.assertEqual(replies[0]["result"], {"generation": 1, "log": "new boot\n"})

    def test_errors_are_replies_and_do_not_end_the_session(self) -> None:
        replies = self._serve(
            FakeEndpoint(), "{not json", {"action": "reboot"}, {"action": "press", "key": "bad", "seconds": 0.1},
            {"action": "click", "x": 1, "y": 2},
        )
        self.assertIn("JSONDecodeError", replies[0]["error"])
        self.assertIn("Unknown action 'reboot'", replies[1]["error"])
        self.assertEqual(replies[2], {"error": "ValueError: no such key"})
        self.assertEqual(replies[3], {"result": None})

    def test_the_linux_adapter_serves_the_same_protocol(self) -> None:
        import run_coop_peer

        self.assertIs(run_coop_peer.serve, peer_protocol.serve)
        self.assertEqual(peer_protocol.ACTIONS, ("open", "poll", "click", "press", "frame"))


class FakeWin32:
    def __init__(self, hwnd=77):
        self.hwnd, self.events, self.down = hwnd, [], set()
        self.rect = (100, 50, 1280, 720)

    def find_window(self):
        return self.hwnd

    def client_rect(self, hwnd):
        return self.rect

    def focus(self, hwnd):
        self.events.append(("focus", hwnd))

    def key(self, vk, *, up):
        self.events.append(("up" if up else "down", vk))

    def move(self, x, y):
        self.events.append(("move", x, y))

    def button(self, *, up):
        self.events.append(("button_up" if up else "button_down",))

    def grab(self, rect):
        self.events.append(("grab", rect))
        return capture.encode_png(capture.solid(8, 8, (1, 2, 3)))

    def pressed(self, vk):
        return vk in self.down


class FakeProc:
    def __init__(self):
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 0

    def wait(self, timeout=None):
        return 0


class TestWinEndpoint(unittest.TestCase):
    def _endpoint(self, tmp: str, log: str = "dvar set bzt_menu main\n"):
        root = Path(tmp)
        game, appdata = root / "game", root / "appdata"
        game.mkdir()
        (game / "CoDWaW.exe").write_bytes(b"x")
        (appdata / "mods" / "waw_gauntlet").mkdir(parents=True)
        (appdata / "__CoDWaW").write_text("crash sentinel")
        launched = []

        def popen(cmd, **kwargs):
            launched.append((cmd, kwargs))
            (appdata / "mods" / "waw_gauntlet" / "console.log").write_text(log)
            return FakeProc()

        clock = iter(range(0, 10_000, 5))
        api = FakeWin32()
        endpoint = win_client.WinEndpoint(game, appdata, api=api, popen=popen, sleep=lambda s: None,
                                          clock=lambda: next(clock), open_timeout_s=60)
        return endpoint, api, launched, appdata

    def test_mouse_hold_never_moves_the_view_and_releases_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            endpoint, api, _, _ = self._endpoint(tmp)
            endpoint.open(())
            self.addCleanup(endpoint.close)
            api.events.clear()
            endpoint.press("mouse1", 4.5)
            self.assertEqual(api.events[1:], [("button_down",), ("button_up",)])
            with self.assertRaises(win_client.WinClientError):
                endpoint.press("mouse1", win_client.MAX_HOLD_S + 1)
            api.events.clear()

            def interrupted(seconds):
                raise RuntimeError("interrupted")

            endpoint.sleep = interrupted
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                endpoint.press("mouse1", 4.5)
            self.assertEqual(api.events[1:], [("button_down",), ("button_up",)])

    def test_open_click_press_frame_close(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            endpoint, api, launched, appdata = self._endpoint(tmp)
            endpoint.open((("net_port", "28961"),))
            cmd = " ".join(launched[0][0])
            for part in ("+set developer 1", "+set logfile 2", "+set bzt_agent 1", "+set net_port 28961", "+exec bzt_binds.cfg"):
                self.assertIn(part, cmd)
            self.assertFalse((appdata / "__CoDWaW").exists())
            self.assertTrue((appdata / "main" / "bzt_binds.cfg").is_file())
            endpoint.poll()
            api.events.clear()
            endpoint.click(320, 240)  # the 4:3 menu centre is the client centre
            self.assertEqual([e for e in api.events if e[0] == "move"], [("move", 744, 414), ("move", 740, 410)])
            self.assertEqual(api.events[-2:], [("button_down",), ("button_up",)])
            api.events.clear()
            endpoint.press("F11", 0.1)
            self.assertEqual(api.events[1:], [("down", 0x7A), ("up", 0x7A)])
            shot = Path(tmp) / "f.png"
            endpoint.frame(shot)
            self.assertEqual(capture.read_png(shot).pixel(0, 0), (1, 2, 3))
            self.assertIn(("grab", (100, 50, 1280, 720)), api.events)
            endpoint.close()
            self.assertFalse((appdata / "main" / "bzt_binds.cfg").exists())
            with self.assertRaisesRegex(win_client.WinClientError, "exited"):
                endpoint.poll()

    def test_key_is_released_when_the_hold_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            endpoint, api, _, _ = self._endpoint(tmp)
            endpoint.open(())

            def boom(_seconds):
                raise RuntimeError("interrupted")

            endpoint.sleep = boom
            with self.assertRaises(RuntimeError):
                endpoint.press("w", 1.0)
            self.assertEqual(api.events[-1], ("up", 0x57))
            self.assertEqual(endpoint.held, [])
            with self.assertRaisesRegex(win_client.WinClientError, "press duration"):
                endpoint.press("w", 60)

    def test_open_reports_a_dead_or_silent_game(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            endpoint, _, _, _ = self._endpoint(tmp, log="nothing yet\n")
            with self.assertRaisesRegex(win_client.WinClientError, "No frontend menu beacon"):
                endpoint.open(())
        with tempfile.TemporaryDirectory() as tmp:
            endpoint, _, _, _ = self._endpoint(tmp, log="Sys_Error: boom\n")
            with self.assertRaisesRegex(win_client.WinClientError, "Fatal engine error"):
                endpoint.open(())


class TestOperatorBundle(unittest.TestCase):
    def test_bursts_respect_the_gait_spacing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            now = [0.0]

            def grab():
                now[0] += 0.05  # a grab takes time
                return b"png"

            def sleep(seconds):
                now[0] += seconds

            frames = win_client.grab_burst(grab, Path(tmp), "hellhound_01", clock=lambda: now[0], sleep=sleep)
            self.assertEqual(len(frames), 4)
            gaps = [b.t_s - a.t_s for a, b in zip(frames, frames[1:])]
            self.assertTrue(all(0.2 <= gap <= 0.3 for gap in gaps), gaps)

    def test_hotkeys_capture_until_finish(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            api, now = FakeWin32(), [0.0]

            def sleep(seconds):
                now[0] += seconds
                if now[0] > 2.0:
                    api.down = {win_client.vk_for_key("F9")}
                elif now[0] > 0.2:
                    api.down = set()

            api.down = {win_client.vk_for_key("F6")}
            frames = win_client.capture_until_done(api, Path(tmp), out=lambda m: None, clock=lambda: now[0], sleep=sleep)
            self.assertEqual([f.label for f in frames], [f"hellhound_01_{i:02d}" for i in range(4)])
            self.assertTrue(all(f.path.is_file() for f in frames))

    def _appdata(self, root: Path, log: str | None) -> Path:
        appdata = root / "appdata"
        (appdata / "mods" / "waw_gauntlet").mkdir(parents=True)
        (appdata / "main").mkdir()
        if log is not None:
            (appdata / "mods" / "waw_gauntlet" / "console.log").write_text(log)
        return appdata

    def test_bundle_holds_logs_scan_fingerprint_frames_and_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            appdata = self._appdata(root, 'Error: Could not load xanim "zombie_dog_run".\n')
            host_log = root / "host.log"
            host_log.write_text("clean host\n")
            out_dir = root / "bundle"
            (out_dir / "frames").mkdir(parents=True)
            shot = out_dir / "frames" / "hellhound_01_00.png"
            shot.write_bytes(b"png")

            def run(cmd, **kwargs):
                Path(cmd[cmd.index("--out") + 1] if "--out" in cmd else cmd[cmd.index("-Out") + 1]).write_text('{"digest": "d"}')
                return SimpleNamespace(returncode=0, stderr="", stdout="")

            zip_path = win_client.collect_bundle(
                out_dir, game_dir=root / "game", appdata=appdata, host_log=host_log, run=run, out=lambda m: None,
                frames=[win_client.BundleFrame("hellhound_01_00", shot, 1.0)],
            )
            with zipfile.ZipFile(zip_path) as archive:
                self.assertEqual(set(archive.namelist()), {
                    "logs/mod.console.log", "asset_errors.json", "fingerprint.json", "frames/hellhound_01_00.png", "manifest.json",
                })
                manifest = json.loads(archive.read("manifest.json"))
                errors = json.loads(archive.read("asset_errors.json"))
            self.assertEqual(manifest["problems"], [])
            self.assertEqual(manifest["asset_error_count"], 1)
            self.assertEqual(manifest["files"]["frames/hellhound_01_00.png"], hashlib.sha256(b"png").hexdigest())
            self.assertEqual(errors["paired"]["blocking"], ["xanim:zombie_dog_run"])

    def test_a_failed_step_is_recorded_not_fatal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def run(cmd, **kwargs):
                raise FileNotFoundError("powershell")

            zip_path = win_client.collect_bundle(
                root / "b", game_dir=root, appdata=self._appdata(root, None), run=run, out=lambda m: None)
            with zipfile.ZipFile(zip_path) as archive:
                problems = json.loads(archive.read("manifest.json"))["problems"]
            self.assertEqual(len(problems), 2)
            self.assertIn("no console.log", problems[0])
            self.assertIn("fingerprint failed", problems[1])

    def test_cli_collects_a_bundle_without_a_windows_desktop(self) -> None:
        import run_coop_peer_win

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            appdata = self._appdata(root, "log\n")
            (root / "zone").mkdir()  # enough to count as a game folder
            with patch("sys.stdout", io.StringIO()) as out:
                rc = run_coop_peer_win.main([
                    "--collect-bundle", str(root / "b"), "--no-frames", "--game-dir", str(root), "--appdata", str(appdata)])
            self.assertEqual(rc, 0)
            self.assertIn("Bundle ready:", out.getvalue())
            self.assertTrue((root / "b.zip").is_file())
            # The real preflight fingerprint ran (Python twin off Windows).
            self.assertIn("digest", json.loads((root / "b" / "fingerprint.json").read_text()))

    def test_fingerprint_uses_the_platform_script(self) -> None:
        kwargs = dict(game_dir=Path("g"), appdata=Path("a"), label="client")
        with patch.object(win_client.sys, "platform", "win32"):
            cmd = win_client.fingerprint_command(Path("o.json"), **kwargs)
            self.assertEqual(cmd[0], "powershell")
            self.assertIn("-GameDir", cmd)
        with patch.object(win_client.sys, "platform", "darwin"):
            cmd = win_client.fingerprint_command(Path("o.json"), **kwargs)
            self.assertTrue(cmd[1].endswith("preflight_fingerprint.py"))
        self.assertTrue(win_client.FINGERPRINT_PS1.is_file())


CLIENT_LOG = r"""
Error: Could not load xanim "zombie_dog_run".
Error: Could not load xanim "Zombie_Dog_Run".
Error: Could not load fx "maps/zombie/fx_zombie_tesla_shock_secondary".
animscripts/traverse/wall_hopError: Waited 510 msec for missing asset "ai_flamethrower_crouch_pain".
animscripts/x Error: Could not load material "zombie_electric_shock_overlay".
missing anim zombie_dog_idle
Could not find script 'maps/_zombiemode_dogs_bz_factory'
Could not load weapon file 'weapons/sp/bz_acid_sprayer'
WARNING: Could not find zone 'C:\Games\WaW\zone\english\nazi_zombie_factory_patch.ff'
Error: couldn't open 'shock/zombie_death.shock'.
      dvar set r_showMissingLightGrid 0
      dvar set bz_event BZ_EVENT|X|note=Could not load fx "fake"
"snd_errorOnMissing" is: "0^7"
Error: attempted to play spatialized alias 'air_raid_b' while there is no active listener.
"""


class TestClientLogScraper(unittest.TestCase):
    def test_kinds_names_and_noise(self) -> None:
        keys = [e.key for e in scan_client_asset_errors(CLIENT_LOG)]
        self.assertEqual(keys, [
            ("xanim", "zombie_dog_run"),
            ("fx", "maps/zombie/fx_zombie_tesla_shock_secondary"),
            ("material", "zombie_electric_shock_overlay"),
            ("xanim", "zombie_dog_idle"),
            ("script", "maps/_zombiemode_dogs_bz_factory"),
            ("weapon", "weapons/sp/bz_acid_sprayer"),
            ("zone", "nazi_zombie_factory_patch.ff"),
            ("rawfile", "shock/zombie_death.shock"),
        ])
        self.assertEqual(scan_client_asset_errors(CLIENT_LOG)[0].line_no, 2)
        self.assertIs(win_client.scan_client_asset_errors, scan_client_asset_errors)

    def test_clean_log_has_no_errors(self) -> None:
        self.assertEqual(scan_client_asset_errors("Loading fastfile 'mod'\ndvar set x missing\n"), [])

    # Pairing fixture: the benign part (a missing server script is always fatal).
    BENIGN = "\n".join(line for line in CLIENT_LOG.splitlines() if "script" not in line or "animscripts" in line)

    def test_pairing_ignores_benign_errors_both_machines_print(self) -> None:
        paired = pair_asset_errors(self.BENIGN, self.BENIGN.replace(r"C:\Games\WaW\zone\english", "Z:/steam/zone/english"))
        self.assertTrue(paired.ok)
        self.assertEqual(paired.client_only, ())
        self.assertEqual(len(paired.shared), 7)

    def test_client_only_assets_fail_and_host_only_do_not(self) -> None:
        host = "\n".join(line for line in self.BENIGN.splitlines() if "dog_run" not in line.lower()) + '\nError: Could not load fx "host_only_fx".\n'
        paired = pair_asset_errors(self.BENIGN, host)
        self.assertFalse(paired.ok)
        self.assertEqual([e.key for e in paired.blocking], [("xanim", "zombie_dog_run")])
        self.assertEqual([e.key for e in paired.host_only], [("fx", "host_only_fx")])
        self.assertEqual(paired.summary(), "xanim:zombie_dog_run")

    def test_install_layout_differences_are_reported_but_not_graded(self) -> None:
        paired = pair_asset_errors("WARNING: Could not find zone 'D:\\w\\zone\\german\\localized_common.ff'\n", "")
        self.assertEqual([e.key for e in paired.client_only], [("zone", "localized_common.ff")])
        self.assertTrue(paired.ok)

    def test_client_fatal_lines_always_fail(self) -> None:
        paired = pair_asset_errors("Exceeded limit of 400 'fx' assets\n", "Exceeded limit of 400 'fx' assets\n")
        self.assertFalse(paired.ok)
        self.assertIn("400-FX", paired.summary())


if __name__ == "__main__":
    unittest.main()
