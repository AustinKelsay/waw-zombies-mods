"""Offline tests for scripts/waw_harness and verify_e2e tier/scenario dispatch (TH-T3, #140)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import random
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_mod  # noqa: E402
import verify_e2e  # noqa: E402
from waw_harness import bridge, capture, evidence, lease, logtail, menu_rects, scenarios, session  # noqa: E402

SERVER_INIT = "------ Server Initialization ------\n"


def _dvar(name: str, value: str) -> str:
    return f"      dvar set {name} {value}\n"


@contextmanager
def _child(code: str, *args):
    env = {**os.environ, "WAW_PREFIX_LEASE_WAIT_S": "5"}
    with subprocess.Popen(
        [sys.executable, "-u", "-c", f"import sys; sys.path.insert(0, {str(REPO_ROOT / 'scripts')!r})\n" + code,
         *map(str, args)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env,
    ) as child:
        try:
            yield child
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)


def _line(child) -> str:
    if not select.select([child.stdout], [], [], 5)[0]:
        raise AssertionError("Timed out waiting for the lease test process")
    return child.stdout.readline().strip()


_HOLD_PREFIX = """
from pathlib import Path
from waw_harness import lease
with lease.prefix_lease(Path(sys.argv[1]), timeout_s=5, wait_message='waiting'):
    print('acquired')
    sys.stdin.readline()
"""


def _fixture_profile(appdata: Path) -> tuple[Path, Path]:
    profiles = appdata / "players" / "profiles"
    config = profiles / "WaveTest" / "config.cfg"
    config.parent.mkdir(parents=True)
    active = profiles / "active.txt"
    active.write_bytes(b"WaveTest")
    config.write_bytes(b'seta r_aaSamples "1"\r\n')
    return active, config


def _fixture_build(prefix: Path, dist: Path) -> Path:
    _fixture_profile(session.appdata_for(prefix))
    installed = session.appdata_for(prefix) / "mods" / build_mod.MOD_NAME
    installed.mkdir(parents=True)
    dist.mkdir(parents=True)
    for name in ("mod.ff", f"{build_mod.MOD_NAME}.iwd"):
        (dist / name).write_text(f"expected {name}")
        (installed / name).write_text(f"other {name}")
    return installed


class TestLogTail(unittest.TestCase):
    def test_parses_all_three_families_with_offsets_and_dvar_history(self) -> None:
        tail = logtail.LogTail(None)
        tail.feed(
            "Loading fastfile 'nazi_zombie_factory_load'\n"
            + SERVER_INIT
            + _dvar("gauntlet_event", "GAUNTLET_EVENT|MOD_LOADED|map=nazi_zombie_factory;gauntlet_enabled=0")
            + _dvar("bz_event", "BZ_EVENT|STATION_OPEN|player=WaveTest;station=perks;menu=bz_station_perks;score=60000")
            + _dvar("bzt_event", "BZT|ACK|seq=3;cmd=points;nonce=r1n3;t=29200;ok=1;score=60000")
            + _dvar("bzt_cmd", "teleport -245 -140 1 180")
        )
        self.assertEqual([e.family for e in tail.events], ["GAUNTLET_EVENT", "BZ_EVENT", "BZT"])
        ack = tail.events[2]
        self.assertEqual((ack.event_type, ack.fields["seq"], ack.fields["score"]), ("ACK", "3", "60000"))
        self.assertEqual(ack.map_name, "nazi_zombie_factory")
        self.assertEqual(tail.events[1].fields["menu"], "bz_station_perks")
        self.assertEqual(tail.dvar_history("bzt_cmd"), ["teleport -245 -140 1 180"])
        self.assertEqual(tail.dvar_snapshot()["bz_event"].split("|")[1], "STATION_OPEN")
        self.assertLess(tail.events[0].offset, tail.events[1].offset)

    def test_fresh_cursors_survive_a_change_level(self) -> None:
        tail = logtail.LogTail(None)
        stage1 = _dvar("gauntlet_event", "GAUNTLET_EVENT|STAGE_INIT|map=nazi_zombie_prototype;stage=1")
        tail.feed("Loading fastfile 'nazi_zombie_prototype_load'\n" + SERVER_INIT + stage1)
        cursor = tail.cursor()
        self.assertEqual(tail.events_since(cursor, "GAUNTLET_EVENT", "STAGE_INIT"), [])
        tail.feed("Loading fastfile 'nazi_zombie_asylum_load'\n" + SERVER_INIT
                  + _dvar("gauntlet_event", "GAUNTLET_EVENT|STAGE_INIT|map=nazi_zombie_asylum;stage=2"))
        fresh = tail.events_since(cursor, "GAUNTLET_EVENT", "STAGE_INIT")
        self.assertEqual([e.fields["stage"] for e in fresh], ["2"])
        self.assertEqual((tail.epoch, tail.current_map, fresh[0].epoch), (2, "nazi_zombie_asylum", 2))
        self.assertEqual(len(tail.events_since(tail.map_cursor(), "GAUNTLET_EVENT")), 1)

    def test_poll_reads_only_complete_lines_and_resets_on_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "console.log"
            log.write_bytes(b"      dvar set bzt_event BZT|READY|map=x;t=1\n      dvar set bzt_event BZT|ACK|se")
            tail = logtail.LogTail(log)
            tail.poll()
            self.assertEqual([e.event_type for e in tail.events], ["READY"])
            with log.open("ab") as handle:
                handle.write(b"q=1;nonce=a;ok=1\n")
            tail.poll()
            self.assertEqual(tail.events[-1].fields, {"seq": "1", "nonce": "a", "ok": "1"})
            generation = tail.generation
            log.write_bytes(b"fresh\n")
            tail.poll()
            self.assertEqual((tail.events, tail.generation), ([], generation + 1))

    def test_fatal_lines_are_tracked_incrementally(self) -> None:
        tail = logtail.LogTail(None)
        tail.feed("ok line\n")
        self.assertFalse(tail.has_fatal())
        tail.feed("******* script compile error *******\n")
        self.assertTrue(tail.has_fatal())
        self.assertIn("Script compile error", tail.fatal[0][1])
        overflow = "dvar set com_errorMessage exceeded maximum number of script strings"
        tail = logtail.LogTail(None)
        tail.feed("dvar set test_note exceeded maximum number of script strings\n")
        self.assertFalse(tail.has_fatal())
        tail.feed("      " + overflow + "\r\n")
        self.assertTrue(tail.has_fatal())
        with self.assertRaisesRegex(scenarios.ScenarioFailure, "Script string limit exceeded"):
            scenarios.ScenarioContext.wait_event(Mock(tail=tail), "GAUNTLET_EVENT", "STAGE_INIT", since=0)
        self.assertTrue(logtail.has_fatal(overflow))
        self.assertEqual(logtail.fatal_errors(overflow), ["Script string limit exceeded: " + overflow])
        self.assertEqual(logtail.fatal_errors("Exceeded limit of 400 'fx' assets\n")[0].split(":")[0], "400-FX asset limit exceeded")

    def test_wait_until_stops_on_predicate_or_timeout(self) -> None:
        tail = logtail.LogTail(None)
        now = [0.0]
        tail.feed(_dvar("bzt_event", "BZT|READY|map=m"))
        hit = tail.wait_until(lambda t: t.first_since(0, "BZT", "READY"), 1.0, clock=lambda: now[0], sleep=lambda s: None)
        self.assertEqual(hit.event_type, "READY")

        def tick(_s: float) -> None:
            now[0] += 0.5

        self.assertIsNone(tail.wait_until(lambda t: t.first_since(0, "BZT", "ACK"), 1.0, clock=lambda: now[0], sleep=tick))


class TestBridge(unittest.TestCase):
    def test_cfg_format_and_validation(self) -> None:
        self.assertEqual(
            bridge.format_next_cfg("teleport -245 -140 1 180", 7, "r1n7"),
            'set bzt_cmd "teleport -245 -140 1 180"\nset bzt_seq 7\nset bzt_nonce "r1n7"\n',
        )
        self.assertEqual(bridge.binds_cfg_text(), 'bind F11 "exec bzt_next.cfg"\nbind F3 "+smoke"\n')
        for bad in ('points 5; quit', 'say "hi"', "rcon x", "probe everything", "x" * 300):
            with self.subTest(bad=bad), self.assertRaises(bridge.BridgeError):
                bridge.validate_command(bad)
        with self.assertRaises(bridge.BridgeError):
            bridge.format_next_cfg("ping", 0, "n")

    def _fake_engine(self, appdata: Path, tail: logtail.LogTail, *, swallow_first: bool = False):
        """Simulates the agent: F11 execs bzt_next.cfg, ACKs a fresh nonce with a higher seq."""
        state = {"nonce": "boot", "seq": 0, "presses": 0}

        def press(key: str) -> None:
            self.assertEqual(key, "F11")
            state["presses"] += 1
            if swallow_first and state["presses"] == 1:
                return  # a script menu had focus
            text = (appdata / "main" / "bzt_next.cfg").read_text(encoding="ascii")
            values = dict(line.split(" ", 2)[1:] for line in text.splitlines())
            cmd, seq, nonce = values["bzt_cmd"].strip('"'), int(values["bzt_seq"]), values["bzt_nonce"].strip('"')
            if nonce == state["nonce"]:
                return
            state["nonce"] = nonce
            if seq <= state["seq"]:
                tail.feed(_dvar("bzt_event", f"BZT|DUP|seq={seq};last={state['seq']};nonce={nonce}"))
                return
            state["seq"] = seq
            if cmd.startswith("probe"):
                tail.feed(_dvar("bzt_event", f"BZT|PROBE|seq={seq};kind=hud;score=60000"))
            tail.feed(_dvar("bzt_event", f"BZT|ACK|seq={seq};cmd={cmd.split()[0]};nonce={nonce};t=1;ok=1"))

        return press, state

    def test_send_round_trip_retry_and_replay_protection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            appdata = Path(tmp)
            tail = logtail.LogTail(None)
            press, state = self._fake_engine(appdata, tail, swallow_first=True)
            now = [0.0]

            def sleep(s: float) -> None:
                now[0] += s

            b = bridge.Bridge(appdata, tail, press, run_tag="rT", ack_timeout_s=0.2, clock=lambda: now[0], sleep=sleep)
            bridge.install_binds(appdata)
            self.assertEqual((appdata / "main" / "bzt_binds.cfg").read_text(), 'bind F11 "exec bzt_next.cfg"\nbind F3 "+smoke"\n')
            first = b.send("ping")
            self.assertEqual((first.seq, first.nonce, first.presses), (1, "rTn1", 2))  # swallowed press retried
            reply = b.send("probe hud")
            self.assertEqual(reply.seq, 2)
            self.assertEqual(reply.probe_fields()["score"], "60000")
            self.assertEqual([e.event_type for e in reply.events], ["PROBE", "ACK"])
            nonce = b.replay_stale(2)
            press("F11")
            dup = tail.first_since(0, "BZT", "DUP")
            self.assertEqual((dup.fields["seq"], dup.fields["nonce"]), ("2", nonce))
            self.assertEqual(state["seq"], 2)
            self.assertEqual(b.send("ping").seq, 3)

    def test_send_fails_cleanly_when_no_ack_arrives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tail = logtail.LogTail(None)
            now = [0.0]
            presses = []

            def sleep(s: float) -> None:
                now[0] += s

            b = bridge.Bridge(Path(tmp), tail, presses.append, ack_timeout_s=0.1, max_presses=2, clock=lambda: now[0], sleep=sleep)
            with self.assertRaisesRegex(bridge.BridgeError, "No BZT\\|ACK for seq=1"):
                b.send("ping")
            self.assertEqual(presses, ["F11", "F11"])


class TestMenuRects(unittest.TestCase):
    SAMPLE = """
#include "ui/menudef.h"
{
	menuDef
	{
		name			"bz_station_perks"
		fullscreen		0
		rect			0 0 640 480
		onEsc { scriptMenuResponse "close"; close self; }
		itemDef
		{
			name			"btn_perk_juggernog"
			type			ITEM_TYPE_BUTTON
			rect			26 94 184 38
			action { play "mouse_click"; scriptMenuResponse "buy_perk:juggernog"; }
		}
		itemDef
		{
			name			"hud_corner"
			rect			-260 210 200 195 HORIZONTAL_ALIGN_RIGHT VERTICAL_ALIGN_TOP
		}
		// itemDef { name "commented_out" rect 0 0 1 1 }
	}
}
"""

    def test_parses_items_rects_and_responses(self) -> None:
        doc = menu_rects.build_menu_rects([("ui/bz_station_perks.menu", self.SAMPLE)])
        menu = doc["menus"]["bz_station_perks"]
        self.assertEqual(menu["rect"], [0, 0, 640, 480])
        self.assertEqual(sorted(menu["items"]), ["btn_perk_juggernog", "hud_corner"])
        self.assertEqual(menu["items"]["btn_perk_juggernog"]["responses"], ["buy_perk:juggernog"])
        self.assertEqual(menu_rects.find_item_by_response(doc, "bz_station_perks", "buy_perk:juggernog"), "btn_perk_juggernog")

    def test_s2_pillarbox_worked_example(self) -> None:
        # S2 (#137): client at (3, 58) in a 1600x900 Xvfb; Juggernog maps to x 203-478, y 200-256.
        doc = menu_rects.build_menu_rects([("ui/bz_station_perks.menu", self.SAMPLE)])
        rect = menu_rects.item_screen_rect(doc, "bz_station_perks", "btn_perk_juggernog", (3, 58), (1280, 720))
        self.assertEqual((rect.x0, rect.y0, rect.x1, rect.y1), (202.0, 199.0, 478.0, 256.0))
        self.assertEqual(menu_rects.pillarbox(1280, 720), (1.5, 160.0, 0.0))
        self.assertEqual(menu_rects.pillarbox(1280, 960), (2.0, 0.0, 0.0))
        rng = random.Random(4)
        for _ in range(20):
            self.assertTrue(rect.contains(*rect.jittered(rng)))
        with self.assertRaisesRegex(ValueError, "only default alignment"):
            menu_rects.item_screen_rect(doc, "bz_station_perks", "hud_corner")

    def test_real_station_menus_have_clickable_buy_buttons(self) -> None:
        owned = build_mod.owned_mod_relpaths(build_mod.PROFILE_TEST)
        doc = menu_rects.build_from_stage(REPO_ROOT / "mod", owned)
        self.assertEqual(
            doc["menus"]["bz_station_perks"]["items"]["btn_perk_juggernog"]["rect"], [30, 91, 218, 31]
        )
        for menu in ("bz_station_perks", "bz_station_class", "bz_station_arsenal"):
            self.assertIn(menu, doc["menus"])
        # Deterministic serialisation (no timestamps).
        with tempfile.TemporaryDirectory() as tmp:
            a = menu_rects.write_menu_rects(doc, Path(tmp) / "a.json").read_bytes()
            b = menu_rects.write_menu_rects(menu_rects.build_from_stage(REPO_ROOT / "mod", owned), Path(tmp) / "b.json").read_bytes()
            self.assertEqual(a, b)
            self.assertEqual(menu_rects.load_menu_rects(Path(tmp) / "a.json")["schema_version"], 1)


class TestBuildSideFiles(unittest.TestCase):
    def test_test_profile_side_files_and_release_leak_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            written = build_mod.write_test_side_files(REPO_ROOT / "mod", root / "test", build_mod.owned_mod_relpaths("test"))
            self.assertEqual(sorted(p.name for p in written), ["bzt_binds.cfg", "bzt_hud_census.json", "menu_rects.json"])
            self.assertEqual((root / "test" / "bzt_binds.cfg").read_text(), 'bind F11 "exec bzt_next.cfg"\nbind F3 "+smoke"\n')
            release = root / "release"
            (release / build_mod.MOD_NAME).mkdir(parents=True)
            (release / build_mod.MOD_NAME / "mod.ff").write_bytes(b"x")
            (release / "manifest.json").write_text("{}")
            self.assertEqual(build_mod.release_side_file_leaks(release), [])
            (release / "menu_rects.json").write_text("{}")
            (release / build_mod.MOD_NAME / "bzt_binds.cfg").write_text("")
            self.assertEqual(
                build_mod.release_side_file_leaks(release), ["menu_rects.json", f"{build_mod.MOD_NAME}/bzt_binds.cfg"]
            )


class TestCapture(unittest.TestCase):
    def _gradient(self) -> capture.Image:
        rows = [bytes(v for x in range(16) for v in (x * 16, y * 16, 128)) for y in range(8)]
        return capture.Image(16, 8, 3, rows)

    def test_png_round_trip_crop_mean_variance_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img = self._gradient()
            path = capture.write_png(img, Path(tmp) / "g.png")
            back = capture.read_png(path)
            self.assertEqual((back.width, back.height, back.rows), (16, 8, img.rows))
            self.assertEqual(capture.crop(back, (2, 1, 3, 2)).rows[0], bytes([32, 16, 128, 48, 16, 128, 64, 16, 128]))
            self.assertEqual(capture.region_mean(back, (0, 0, 2, 1)), (8.0, 0.0, 128.0))
            flat = capture.solid(16, 8, (10, 20, 30))
            self.assertEqual(capture.region_variance(flat), 0.0)
            self.assertGreater(capture.region_variance(back), 100.0)
            same = capture.region_diff(back, back)
            self.assertEqual((same.mean_abs, same.changed_fraction), (0.0, 0.0))
            other = capture.Image(16, 8, 3, list(img.rows))
            other.rows[0] = bytes([255]) * 48
            d = capture.region_diff(back, other, (0, 0, 16, 1))
            self.assertEqual(d.changed_fraction, 1.0)
            with self.assertRaises(capture.CaptureError):
                capture.region_diff(back, capture.solid(4, 4, (0, 0, 0)))

    def test_decodes_filtered_palette_and_gray_pngs(self) -> None:
        import struct
        import zlib

        def chunk(kind: bytes, body: bytes) -> bytes:
            return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

        # 2x2 palette PNG, 1-bit depth, Sub filter on the second row.
        ihdr = struct.pack(">IIBBBBB", 2, 2, 1, 3, 0, 0, 0)
        raw = b"\x00\x40" + b"\x01\x80"  # row0: [0,1]  row1 (Sub, bpp=1): 0x80 -> [1,0]
        png = capture.PNG_SIGNATURE + chunk(b"IHDR", ihdr) + chunk(b"PLTE", b"\x00\x00\x00\xff\x00\x00") + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
        img = capture.decode_png(png)
        self.assertEqual((img.channels, img.pixel(0, 0), img.pixel(1, 0), img.pixel(0, 1)), (3, (0, 0, 0), (255, 0, 0), (255, 0, 0)))
        # 8-bit gray with Up + Paeth filters.
        ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 0, 0, 0, 0)
        raw = b"\x00\x0a\x14" + b"\x02\x01\x01"
        png = capture.PNG_SIGNATURE + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
        self.assertEqual(capture.decode_png(png).rows, [bytes([10, 20]), bytes([11, 21])])

    def test_fast_scenario_capture_preserves_region_and_frame_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spec = scenarios.Scenario(id="camera", title="Camera", map_name="m")
            bundle = evidence.EvidenceBundle("camera", Path(tmp))
            window = Mock(client_origin=(3, 58), client_size=(1280, 720))
            ctx = scenarios.ScenarioContext(spec, Mock(display_name=":131"), None, None, window,
                                            bundle, Path(tmp) / "r.json")
            png = capture.encode_png(capture.solid(4, 4, (1, 2, 3)))

            def save(cmd, **kwargs):
                Path(cmd[-1]).write_bytes(png)

            with (
                patch.object(capture, "available_backend", return_value="import"),
                patch.object(capture.subprocess, "run", side_effect=save) as grab,
            ):
                normal = ctx.capture("default")
                fast = ctx.capture("input", fast_png=True)
                crop = ctx.capture("scenery", (11, 15, 26, 41), fast_png=True)
            self.assertEqual(bundle.frames, [normal, fast, crop])
            self.assertEqual(normal.region, (3, 58, 1280, 720))
            self.assertEqual(fast.region, normal.region)
            self.assertEqual(crop.region, (11, 15, 26, 41))
            self.assertEqual(fast.sha256, hashlib.sha256(png).hexdigest())
            standard, full, part = [call.args[0] for call in grab.call_args_list]
            self.assertNotIn("png:compression-level=1", standard)
            self.assertIn("png:compression-level=1", full)
            self.assertIn("png:compression-level=1", part)

    def test_capture_records_real_monotonic_time_not_event_time(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            def fake_run(cmd, *, env, **_kw):
                calls.append((cmd, env["DISPLAY"]))
                Path(cmd[-1]).write_bytes(capture.encode_png(capture.solid(4, 4, (1, 2, 3))))

            ticks = iter([100.0, 100.25])
            with patch.object(capture.subprocess, "run", side_effect=fake_run), patch.object(
                capture.time, "monotonic", side_effect=lambda: next(ticks)
            ):
                frame = capture.capture_frame(":131", Path(tmp) / "f.png", region=(3, 58, 1280, 720), backend="import")
            self.assertEqual(calls[0][0][:6], ["import", "-window", "root", "-crop", "1280x720+3+58", "+repage"])
            self.assertEqual(calls[0][1], ":131")
            self.assertEqual((frame.t_mono_start, frame.t_mono_end, frame.t_mono), (100.0, 100.25, 100.125))
            self.assertEqual(frame.to_dict()["region"], [3, 58, 1280, 720])
            ff = capture.capture_command("ffmpeg", ":131", Path("o.png"), (3, 58, 1280, 720))
            self.assertIn(":131+3,58", ff)
            self.assertIn("1280x720", ff)


class TestLease(unittest.TestCase):
    def test_reentrant_in_process_and_exclusive_across_processes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp)
            with lease.prefix_lease(prefix, label="outer"):
                with lease.prefix_lease(prefix, label="inner"):
                    self.assertTrue(lease.is_held(prefix / lease.PREFIX_LEASE_NAME))
                code = (
                    "import sys; sys.path.insert(0, %r)\n"
                    "from waw_harness import lease\n"
                    "from pathlib import Path\n"
                    "try:\n"
                    "    with lease.prefix_lease(Path(%r)): print('acquired')\n"
                    "except lease.LeaseBusy as e: print('busy', e)\n"
                ) % (str(REPO_ROOT / "scripts"), str(prefix))
                out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
                self.assertTrue(out.startswith("busy"), out)
                self.assertIn("label=outer", out)
            self.assertFalse(lease.is_held(prefix / lease.PREFIX_LEASE_NAME))
            out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
            self.assertEqual(out.strip(), "acquired")


    def test_prefix_wait_default_and_override(self) -> None:
        self.assertEqual(lease.prefix_wait_s({}), 1800.0)
        self.assertEqual(lease.prefix_wait_s({"WAW_PREFIX_LEASE_WAIT_S": "5"}), 5.0)
        self.assertEqual(lease.prefix_wait_s({"WAW_PREFIX_LEASE_WAIT_S": "-1"}), 0.0)
        self.assertEqual(lease.prefix_wait_s({"WAW_PREFIX_LEASE_WAIT_S": "soon"}), 1800.0)

    def test_queued_waiters_precede_immediate_reacquisition(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as children:
            prefix = Path(tmp)
            with lease.prefix_lease(prefix, label="holder"):
                first = children.enter_context(_child(_HOLD_PREFIX, prefix))
                self.assertEqual(_line(first), "waiting")
                second = children.enter_context(_child(_HOLD_PREFIX, prefix))
                self.assertEqual(_line(second), "waiting")
            with self.assertRaises(lease.LeaseBusy), lease.prefix_lease(prefix):
                self.fail("The previous holder jumped the queue")
            self.assertEqual(_line(first), "acquired")
            self.assertFalse(select.select([second.stdout], [], [], 0)[0])
            first.communicate("\n", timeout=5)
            self.assertEqual(second.communicate("\n", timeout=5)[0].strip(), "acquired")
            self.assertEqual((first.returncode, second.returncode), (0, 0))

    def test_killed_waiter_does_not_block_the_next_ticket(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as children:
            prefix = Path(tmp)
            holder = children.enter_context(_child(_HOLD_PREFIX, prefix))
            self.assertEqual(_line(holder), "acquired")
            dead = children.enter_context(_child(_HOLD_PREFIX, prefix))
            self.assertEqual(_line(dead), "waiting")
            next_waiter = children.enter_context(_child(_HOLD_PREFIX, prefix))
            self.assertEqual(_line(next_waiter), "waiting")
            dead.kill()
            dead.wait(timeout=5)
            holder.communicate("\n", timeout=5)
            self.assertEqual(next_waiter.communicate("\n", timeout=5)[0].strip(), "acquired")
            self.assertEqual(next_waiter.returncode, 0)


class TestSessionHelpers(unittest.TestCase):
    def test_legacy_solo_and_coop_boots_wait_then_repair_artifacts(self) -> None:
        code = """
from pathlib import Path
from unittest.mock import Mock, patch
from waw_harness import coop, lease, scenarios, session

prefix, dist, proton = map(Path, sys.argv[1:4])
mode = sys.argv[4]
sys.stdin.readline()
appdata = session.appdata_for(prefix)
engine = session.EngineSession(prefix=prefix, proton=proton, display=Mock(
    number=131, xdg_config_home=str(prefix / 'xdg')))
installed = appdata / 'mods' / session.build_mod.MOD_NAME

def boot(*args, **kwargs):
    assert lease.is_held(prefix / lease.PREFIX_LEASE_NAME)
    for artifact in dist.iterdir():
        assert (installed / artifact.name).read_bytes() == artifact.read_bytes(), artifact.name
    engine.tail.feed('dvar set bzt_event BZT|READY|map=nazi_zombie_factory\\n')
    print('booted')
    return Mock()

with (patch.object(session, 'popen_game', side_effect=boot),
      patch.object(session, 'terminate_process_group'),
      patch.object(session, 'kill_prefix_wineserver'),
      patch.object(session, 'largest_free_block_mb', return_value=None),
      patch.object(session, 'require_dialog_responder', side_effect=RuntimeError),
      patch.object(coop, 'parse_menu_beacons', return_value=[object()]),
      patch.object(scenarios, '_attach', return_value=(Mock(), Mock(), Mock()))):
    if mode == 'legacy':
        result = session.run_engine([], env={}, steam_game=prefix, appdata=appdata,
                                    proton=proton, prefix=prefix, timeout_s=1,
                                    done=lambda _: True, expected_dist=dist)
        assert result.completed
    else:
        config = scenarios.RunnerConfig(prefix, proton, prefix, prefix, dist.parent)
        if mode == 'solo':
            spec = scenarios.Scenario('boot', 'Boot', 'nazi_zombie_factory')
            with engine:
                scenarios._boot(engine, spec, config)
        else:
            endpoint = coop.LocalEndpoint(engine, config)
            try:
                endpoint.open(())
            finally:
                endpoint.close()
assert not lease.is_held(prefix / lease.PREFIX_LEASE_NAME)
"""
        for mode in ("legacy", "solo", "coop"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                prefix, dist, proton = root / "prefix", root / "dist" / build_mod.MOD_NAME, root / "proton"
                installed = _fixture_build(prefix, dist)
                proton.touch()
                with _child(code, prefix, dist, proton, mode) as child:
                    with lease.prefix_lease(prefix, label="other worktree"):
                        child.stdin.write("\n")
                        child.stdin.flush()
                        self.assertIn("Waiting for playtest prefix lease", _line(child))
                        self.assertEqual((installed / "mod.ff").read_text(), "other mod.ff")
                    out, _ = child.communicate(timeout=5)
                    self.assertEqual(child.returncode, 0, out)
                    self.assertIn("booted", out)

    def test_scenario_start_repairs_mismatched_build_and_skips_matching_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prefix, dist = Path(tmp) / "prefix", Path(tmp) / "dist"
            deployed = _fixture_build(prefix, dist)
            appdata = session.appdata_for(prefix)
            with self.assertRaisesRegex(RuntimeError, "requires the playtest prefix lease"):
                session.ensure_expected_build(dist, appdata, prefix)
            with lease.prefix_lease(prefix), redirect_stdout(io.StringIO()) as messages:
                repaired = session.ensure_expected_build(dist, appdata, prefix)
                self.assertIsNotNone(repaired)
                for name in repaired["artifacts"]:
                    self.assertEqual((deployed / name).read_bytes(), (dist / name).read_bytes())
                self.assertIsNone(session.ensure_expected_build(dist, appdata, prefix))
            self.assertEqual(len(messages.getvalue().splitlines()), 1)
            self.assertIn("Redeployed expected build", messages.getvalue())

    def test_windowed_launch_command_and_sanitized_env(self) -> None:
        cmd = session.launch_command(
            proton=Path("/p/proton"), steam_game=Path("/g"), map_name="nazi_zombie_factory",
            dvars=[("bzt_agent", "1")], launch_cmd="+devmap", fullscreen=False, extra_args=bridge.launch_args(),
        )
        self.assertEqual(cmd[:3], ["/p/proton", "waitforexitandrun", "/g/CoDWaW.exe"])
        joined = " ".join(cmd)
        self.assertIn("+set r_fullscreen 0 +set r_mode 1280x720 +set com_introPlayed 1 +set vid_xpos 0 +set vid_ypos 0", joined)
        self.assertIn("+set logfile 2", joined)
        self.assertTrue(joined.endswith("+set bzt_agent 1 +exec bzt_binds.cfg +devmap nazi_zombie_factory"))
        self.assertIn("r_fullscreen 1", " ".join(session.launch_command(proton=Path("p"), steam_game=Path("g"), map_name="m")))
        base = {"WAYLAND_DISPLAY": "w", "__GLX_VENDOR_LIBRARY_NAME": "nvidia", "HOME": "/h"}
        env = session.launch_env(steam_root=Path("/s"), prefix=Path("/x"), steam_game=Path("/g"), display_num=131, xdg_config_home="/c", base=base)
        self.assertNotIn("__GLX_VENDOR_LIBRARY_NAME", env)
        self.assertNotIn("WAYLAND_DISPLAY", env)
        self.assertEqual((env["DISPLAY"], env["STEAM_COMPAT_DATA_PATH"], env["HOME"]), (":131", "/x", "/h"))
        w, h = session.WINDOWED_GEOMETRY.split("x")[:2]
        self.assertGreaterEqual((int(w), int(h)), (1600, 900))

    def test_stall_watch_init_seen_window(self) -> None:
        log = "Waiting for $init to finish.\n"
        watch = session.StartupStallWatch(0.0, init_seen_s=10.0)
        self.assertFalse(watch.stalled(log, 1.0))
        self.assertFalse(watch.stalled(log + "x\n", 6.0))  # still growing
        self.assertTrue(watch.stalled(log + "x\ny\n", 11.5))  # visible >= 10 s even while growing
        self.assertFalse(session.StartupStallWatch(0.0, init_seen_s=10.0).stalled(log + "Loading fastfile 'common'\n", 50.0))

    def test_smoke_verify_reexports_the_harness(self) -> None:
        import smoke_verify

        self.assertIs(smoke_verify.StartupStallWatch, session.StartupStallWatch)
        self.assertIs(smoke_verify.kill_prefix_wineserver, session.kill_prefix_wineserver)
        self.assertIs(smoke_verify.FATAL_LOG_PATTERNS, logtail.FATAL_LOG_PATTERNS)


class TestPlaytestProfileGuard(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prefix = self.root / "prefix"
        self.appdata = session.appdata_for(self.prefix)
        self.active, self.config = _fixture_profile(self.appdata)
        self.original_config = self.config.read_bytes()
        self.proton = self.root / "proton"
        self.proton.touch()
        self.dist = self.root / "dist"
        self.proc = Mock(returncode=0)
        self.proc.poll.return_value = None

        mocks = ExitStack()
        self.addCleanup(mocks.close)
        self.popen = mocks.enter_context(patch.object(session, "popen_game", return_value=self.proc))
        self.terminate = mocks.enter_context(patch.object(session, "terminate_process_group"))
        self.wineserver = mocks.enter_context(patch.object(session, "kill_prefix_wineserver"))
        mocks.enter_context(patch.object(session, "ensure_expected_build"))
        mocks.enter_context(patch.object(session, "largest_free_block_mb", return_value=None))
        mocks.enter_context(patch.object(session, "require_dialog_responder", side_effect=RuntimeError))
        mocks.enter_context(patch.object(session.time, "sleep"))
        self.messages = mocks.enter_context(redirect_stderr(io.StringIO()))

    def legacy(self, *, done=lambda _: False, timeout_s=0):
        return session.run_engine(
            [], env={}, steam_game=self.root, appdata=self.appdata, proton=self.proton,
            prefix=self.prefix, timeout_s=timeout_s, done=done, expected_dist=self.dist,
        )

    def engine(self):
        return session.EngineSession(prefix=self.prefix, proton=self.proton,
                                     display=Mock(number=131, xdg_config_home=str(self.root)),
                                     max_attempts=1, steam_game=self.root, steam_root=self.root)

    def boot(self, engine, *, ready=lambda _: True, timeout_s=0):
        return engine.launch("test_map", ready=ready, expected_dist=self.dist, timeout_s=timeout_s)

    def rewrite(self, *args, **kwargs):
        self.assertEqual(self.active.read_bytes(), b"WaveTest")
        self.active.write_bytes(b"$$$")
        self.config.write_bytes(b'seta r_aaSamples "4"\n')
        return self.proc

    def assert_restored(self):
        self.assertEqual(self.active.read_bytes(), b"WaveTest")
        self.assertEqual(self.config.read_bytes(), self.original_config)
        self.assertIn(str(self.active), self.messages.getvalue())
        self.assertIn(str(self.config), self.messages.getvalue())
        self.assertFalse(lease.is_held(self.prefix / lease.PREFIX_LEASE_NAME))

    def test_wrong_active_profile_refuses_both_launch_paths(self):
        self.active.write_bytes(b"$$$")
        with self.assertRaisesRegex(RuntimeError, r"Refusing playtest launch: .*expected 'WaveTest'"):
            self.legacy()
        with self.engine() as engine:
            with self.assertRaisesRegex(RuntimeError, r"Refusing playtest launch: .*expected 'WaveTest'"):
                self.boot(engine)
        self.popen.assert_not_called()
        self.assertEqual(self.active.read_bytes(), b"$$$")
        self.assertEqual(self.config.read_bytes(), self.original_config)

    def test_missing_wave_test_directory_refuses(self):
        self.config.unlink()
        self.config.parent.rmdir()
        with self.assertRaisesRegex(RuntimeError, "missing initialized profile"):
            self.legacy()
        self.popen.assert_not_called()

    def test_legacy_restores_after_normal_exit_timeout_and_killed_game(self):
        for exit_code in (0, None, -signal.SIGKILL):
            with self.subTest(exit_code=exit_code):
                self.popen.side_effect = self.rewrite
                self.proc.poll.return_value = exit_code
                self.proc.returncode = exit_code
                run = self.legacy()
                self.assertEqual(run.timed_out, exit_code is None)
                self.assertEqual(run.exited, exit_code is not None)
                self.assertEqual(run.exit_code, exit_code)
                self.assert_restored()

    def test_legacy_restores_after_exception_and_keyboard_interrupt(self):
        self.popen.side_effect = self.rewrite
        for exc in (RuntimeError, KeyboardInterrupt):
            with self.subTest(exc=exc), self.assertRaises(exc):
                def fail(_):
                    raise exc("simulated interruption")
                self.legacy(done=fail)
            self.assert_restored()

    def test_windowed_session_restores_after_shutdown_timeout_and_exception(self):
        self.popen.side_effect = self.rewrite
        with self.engine() as engine:
            self.boot(engine)
            self.assertEqual(self.active.read_bytes(), b"$$$")
        self.assert_restored()
        with self.assertRaisesRegex(session.SessionError, "Timed out"), self.engine() as engine:
            self.boot(engine, ready=lambda _: False)
        self.assert_restored()
        with self.assertRaises(KeyboardInterrupt), self.engine() as engine:
            self.boot(engine)
            raise KeyboardInterrupt()
        self.assert_restored()
        self.proc.poll.return_value = -signal.SIGKILL
        with self.assertRaisesRegex(session.SessionError, "exited during boot"), self.engine() as engine:
            self.boot(engine, ready=lambda _: False)
        self.assert_restored()

    def test_sigterm_unwinds_both_launch_paths(self):
        if signal.getsignal(signal.SIGTERM) != signal.SIG_DFL:
            self.skipTest("requires the normal CLI SIGTERM handler")
        self.popen.side_effect = self.rewrite

        def interrupt(_):
            signal.raise_signal(signal.SIGTERM)
            self.fail("SIGTERM must raise SystemExit to unwind cleanup")

        with self.assertRaises(SystemExit) as caught:
            self.legacy(done=interrupt)
        self.assertEqual(caught.exception.code, 128 + signal.SIGTERM)
        self.assert_restored()
        self.assertEqual(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)
        with self.assertRaises(SystemExit) as caught, self.engine() as engine:
            self.boot(engine, ready=interrupt)
        self.assertEqual(caught.exception.code, 128 + signal.SIGTERM)
        self.assert_restored()
        self.assertEqual(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)

    def test_gate_sigterm_reaches_its_stage_and_waits_for_profile_restore(self):
        # A separate process models verify_e2e; its stage runs only a fake game
        # lifetime against the temporary profile. Signal only the gate PID.
        stage_code = """
import sys
from pathlib import Path
from build_mod import _sigterm_as_exit
from waw_harness.session import guard_playtest_profile

appdata = Path(sys.argv[1])
with _sigterm_as_exit(), guard_playtest_profile(appdata):
    (appdata / "players/profiles/active.txt").write_bytes(b"$$$")
    (appdata / "players/profiles/WaveTest/config.cfg").write_bytes(b"changed")
    print("fake game booted", flush=True)
    import signal
    signal.pause()
"""
        gate_code = """
import sys
from pathlib import Path
import verify_e2e

stage = verify_e2e.StageSpec("fake", "fake", "engine",
    ("-u", "-c", sys.argv[1], sys.argv[2]), None, "fake")
verify_e2e.run_subprocess_stage(stage, Path(sys.argv[3]))
"""
        # Ensure the stage interpreter inherits our scripts path.
        with patch.dict(os.environ, {"PYTHONPATH": str(REPO_ROOT / "scripts")}), \
                _child(gate_code, stage_code, self.appdata, self.root) as child:
            self.assertEqual(_line(child), "fake game booted")
            child.terminate()
            output, _ = child.communicate(timeout=20)
            self.assertEqual(child.returncode, 128 + signal.SIGTERM, output)
        self.assertEqual(self.active.read_bytes(), b"WaveTest")
        self.assertEqual(self.config.read_bytes(), self.original_config)

    def test_restores_writes_during_wineserver_shutdown(self):
        self.wineserver.side_effect = self.rewrite
        self.legacy()
        self.assert_restored()

    def test_windowed_retry_restores_before_next_launch(self):
        self.popen.side_effect = self.rewrite
        self.proc.poll.side_effect = [-signal.SIGKILL, None]
        with self.engine() as engine:
            engine.max_attempts = 2
            self.boot(engine, ready=lambda _: engine.launch_count == 2)
            self.assertEqual(engine.launch_count, 2)
        self.assert_restored()
        self.assertEqual(self.popen.call_count, 2)

    def test_recorder_owns_its_explicit_offline_profile_restoration(self):
        self.active.write_bytes(b"$$$")
        with self.engine() as engine:
            engine.profile_managed_externally = True
            self.boot(engine)
        # The recorder's outer recovery context owns these bytes, not the guard.
        self.popen.assert_called_once()
        self.assertEqual(self.active.read_bytes(), b"$$$")
        self.assertEqual(self.messages.getvalue(), "")

    def test_separate_lan_guest_keeps_its_own_named_profile(self):
        guest_config = self.config.parent.with_name("Guest") / "config.cfg"
        guest_config.parent.mkdir()
        guest_config.write_bytes(b"guest settings")
        self.active.write_bytes(b"Guest")
        with self.engine() as engine:
            engine.role = "guest"
            self.boot(engine)
            self.active.write_bytes(b"$$$")
            guest_config.write_bytes(b"changed")
        self.assertEqual(self.active.read_bytes(), b"Guest")
        self.assertEqual(guest_config.read_bytes(), b"guest settings")
        self.assertEqual(self.config.read_bytes(), self.original_config)

    def test_noop_keeps_original_bytes_and_does_not_rewrite_files(self):
        self.active.write_bytes(b"WaveTest\r\n")
        before = [(p.stat().st_ino, p.stat().st_mtime_ns) for p in (self.active, self.config)]
        self.legacy()
        with self.engine() as engine:
            self.boot(engine)
        self.assertEqual(self.active.read_bytes(), b"WaveTest\r\n")
        self.assertEqual(self.config.read_bytes(), self.original_config)
        self.assertEqual([(p.stat().st_ino, p.stat().st_mtime_ns) for p in (self.active, self.config)], before)
        self.assertEqual(self.messages.getvalue(), "")


class TestAddressSpace(unittest.TestCase):
    """#147: CoDWaW.exe is 32-bit, so a long run dies when no large free block is left."""

    MAPS = (
        "00010000-00400000 rw-p 00000000 00:00 0 \n"
        "00400000-00a00000 r-xp 00000000 00:00 0 /g/CoDWaW.exe\n"
        "10000000-e0000000 rw-p 00000000 00:00 0 \n"
        "e0800000-ffff0000 rw-p 00000000 00:00 0 /usr/lib32/libLLVM.so\n"
        "7f0000000000-7f0000100000 rw-p 00000000 00:00 0 \n"
    )

    def test_free_space_counts_only_gaps_below_4_gib(self) -> None:
        free, largest = session.parse_free_address_space(self.MAPS)
        # Gaps: 0xa00000-0x10000000, 0xe0000000-0xe0800000 and the last 64 KiB.
        self.assertEqual(largest, 0x10000000 - 0xA00000)
        self.assertEqual(free, (0x10000000 - 0xA00000) + 0x800000 + 0x10000)

    def test_software_rendered_rig_never_loads_host_vulkan_drivers(self) -> None:
        env = session.launch_env(
            steam_root=Path("/s"), prefix=Path("/x"), steam_game=Path("/g"), display_num=3, xdg_config_home="/c",
            base={"VK_ICD_FILENAMES": "/usr/share/vulkan/icd.d/nvidia_icd.json"},
        )
        self.assertEqual(env["VK_LOADER_DRIVERS_DISABLE"], "*")
        self.assertEqual(env["PROTON_USE_WINED3D"], "1")

    def test_exit_diagnosis_names_the_map_load_and_the_exhaustion(self) -> None:
        log = "".join(f"Loading fastfile 'nazi_zombie_{m}_load'\n{SERVER_INIT}" for m in ("factory", "asylum"))
        run = session.EngineRun(log_text=log, completed=False, timed_out=False, fatal=False, exited=True, attempts=1,
                                stall_retries=0, duration_s=80.0, exit_code=5, min_free_block_mb=3)
        text = session.describe_engine_exit(run)
        self.assertIn("exited with code 5", text)
        self.assertIn("nazi_zombie_asylum", text)
        self.assertIn("map load 2", text)
        self.assertIn("3 MB", text)
        self.assertIn("address space", text)

    def test_exit_diagnosis_does_not_blame_memory_without_evidence(self) -> None:
        run = session.EngineRun(log_text="", completed=False, timed_out=False, fatal=False, exited=True, attempts=1,
                                stall_retries=0, duration_s=1.0, exit_code=1, min_free_block_mb=120)
        self.assertNotIn("exhaust", session.describe_engine_exit(run))
        run.min_free_block_mb = None
        self.assertNotIn("exhaust", session.describe_engine_exit(run))
        self.assertEqual(session.describe_engine_exit(session.EngineRun(
            log_text="", completed=True, timed_out=False, fatal=False, exited=False, attempts=1, stall_retries=0,
            duration_s=1.0)), "")

    def test_cycle1_fails_with_the_exit_diagnosis(self) -> None:
        import verify_cycle1

        run = session.EngineRun(log_text="", completed=False, timed_out=False, fatal=False, exited=True, attempts=1,
                                stall_retries=0, duration_s=80.0, exit_code=5, min_free_block_mb=2)
        with patch.object(verify_cycle1.harness, "run_engine", return_value=run), \
                patch.object(verify_cycle1.harness, "save_log", return_value=None):
            res = verify_cycle1.run_cycle1_verification(
                display_num=1, xdg_config_home="/c", proton=Path("/p"), steam_root=Path("/s"), steam_game=Path("/g"),
                playtest_prefix=Path("/x"), timeout_s=1.0, target_round=1, banner_delay=1.0)
        self.assertFalse(res.passed)
        self.assertIn("exited with code 5", res.errors[0])
        self.assertTrue(any("found 0" in e for e in res.errors))

    def test_cycle1_fails_below_the_memory_floor_and_passes_at_it(self) -> None:
        import verify_cycle1

        for block, low in ((63, True), (64, False), (120, False), (None, False)):
            with self.subTest(block=block):
                run = session.EngineRun(log_text="", completed=True, timed_out=False, fatal=False, exited=False,
                                        attempts=1, stall_retries=0, duration_s=80.0, min_free_block_mb=block)
                with patch.object(verify_cycle1.harness, "run_engine", return_value=run), \
                        patch.object(verify_cycle1.harness, "save_log", return_value=None), \
                        patch.object(verify_cycle1, "analyze_cycle1_log", return_value=([], [])):
                    res = verify_cycle1.run_cycle1_verification(
                        display_num=1, xdg_config_home="/c", proton=Path("/p"), steam_root=Path("/s"),
                        steam_game=Path("/g"), playtest_prefix=Path("/x"), timeout_s=1.0, target_round=1,
                        banner_delay=1.0)
                self.assertEqual(res.passed, not low)
                self.assertEqual(any("memory regression" in e for e in res.errors), low)
                self.assertEqual(res.min_free_block_mb, block)

    def test_largest_free_block_is_the_largest_gap_not_the_total(self) -> None:
        maps = "00010000-10000000 r-xp 0 0 0\n20000000-30000000 r-xp 0 0 0\n30000000-f0000000 r-xp 0 0 0\n"
        total, largest = session.parse_free_address_space(maps)
        self.assertEqual(largest, 0x10000000)
        self.assertEqual(total, 0x20000000)


class TestEvidence(unittest.TestCase):
    def test_repeated_captures_keep_each_image_in_the_report_and_contact_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = evidence.EvidenceBundle("views", Path(tmp), run_id="run1")
            for i, label in enumerate(("view check", "view_check", "view_check")):
                path = bundle.frame_path(label)
                picture = capture.encode_png(capture.solid(2, 2, (i, 0, 0)))
                path.write_bytes(picture)
                bundle.add_frame(capture.Frame(label, path, hashlib.sha256(picture).hexdigest(), i, i, "", "import"))

            report = json.loads(bundle.finalize().read_text())
            sheet = (bundle.dir / "contact_sheet.html").read_text()
            self.assertEqual(report["frames"][0]["path"], "frames/view_check.png")
            self.assertEqual(len({f["path"] for f in report["frames"]}), 3)
            for frame in report["frames"]:
                saved = (bundle.dir / frame["path"]).read_bytes()
                self.assertEqual(hashlib.sha256(saved).hexdigest(), frame["sha256"])
                self.assertIn(f'src="{frame["path"]}"', sheet)

    def test_two_drink_bursts_keep_their_original_labels_and_pixels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            colors = iter(range(4))

            def grab(cmd, **kwargs):
                capture.write_png(capture.solid(2, 2, (next(colors), 0, 0)), Path(cmd[-1]))

            with patch.object(capture.subprocess, "run", side_effect=grab):
                bursts = [capture.capture_burst(":131", Path(tmp), "drink", 2, 0, backend="import") for _ in range(2)]
            for burst in bursts:
                self.assertEqual([f.label for f in burst], ["drink_00", "drink_01"])
            self.assertEqual([f.path.name for f in bursts[0]], ["drink_00.png", "drink_01.png"])
            pixels = [capture.read_png(f.path).pixel(0, 0)[0] for burst in bursts for f in burst]
            self.assertEqual(pixels, [0, 1, 2, 3])

    def test_bundle_layout_report_and_contact_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = evidence.EvidenceBundle("smoke_x", Path(tmp), run_id="run1")
            with bundle.step("arrange", log_slice=lambda: "line\n") as step:
                step.data["k"] = 1
            png = bundle.frame_path("open")
            png.write_bytes(capture.encode_png(capture.solid(2, 2, (0, 0, 0))))
            bundle.add_frame(capture.Frame("open", png, "abc", 1.0, 1.5, "2026-11-29T00:00:00Z", "import"))
            bundle.check("ok_check", True)
            with self.assertRaises(RuntimeError):
                with bundle.step("act"):
                    raise RuntimeError("boom")
            report_path = bundle.finalize(log_text="log\n", dvars={"bz_event": "x"})
            report = json.loads(report_path.read_text())
            self.assertEqual(report_path, Path(tmp) / "smoke_x" / "run1" / "report.json")
            self.assertEqual(report["status"], "failed")
            self.assertEqual([s["status"] for s in report["steps"]], ["passed", "failed"])
            self.assertEqual(report["steps"][0]["log_file"], "steps/01_arrange.log")
            self.assertEqual(report["frames"][0]["path"], "frames/open.png")
            self.assertEqual(report["frames"][0]["t_mono"], 1.25)
            for name in ("console.log", "dvars.json", "contact_sheet.html", "steps/01_arrange.log"):
                self.assertTrue((bundle.dir / name).is_file(), name)
            self.assertIn('src="frames/open.png"', (bundle.dir / "contact_sheet.html").read_text())


SCENARIO_TEMPLATE = '''
from waw_harness.scenarios import Scenario
SCENARIO = Scenario(id={sid!r}, title="t", map_name={map!r}, tiers={tiers!r})
def run(ctx):
    pass
'''


class TestScenarioRegistry(unittest.TestCase):
    def _registry(self, tmp: Path) -> Path:
        for sid, map_name, tiers in (
            ("smoke_station_open", "nazi_zombie_factory", ("pr", "nightly")),
            ("smoke_box", "nazi_zombie_factory", ("nightly",)),
            ("deep_wipe", "nazi_zombie_asylum", ("nightly",)),
        ):
            (tmp / f"{sid}.py").write_text(SCENARIO_TEMPLATE.format(sid=sid, map=map_name, tiers=tiers))
        (tmp / "_helpers.py").write_text("raise SystemExit('must not be loaded')\n")
        return tmp

    def test_select_by_glob_and_tier_and_group_by_boot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            reg = scenarios.discover(self._registry(Path(tmp)))
            self.assertEqual(sorted(reg), ["deep_wipe", "smoke_box", "smoke_station_open"])
            ids = lambda sel: [s.spec.id for s in sel]  # noqa: E731
            self.assertEqual(ids(scenarios.select(reg, ["smoke_*"])), ["smoke_box", "smoke_station_open"])
            self.assertEqual(ids(scenarios.select(reg, [], "pr")), ["smoke_station_open"])
            self.assertEqual(ids(scenarios.select(reg, [], "nightly")), ["deep_wipe", "smoke_box", "smoke_station_open"])
            self.assertEqual(scenarios.select(reg, [], "offline"), [])
            with self.assertRaisesRegex(ValueError, "No scenario matches 'nope'"):
                scenarios.select(reg, ["nope"])
            groups = scenarios.group_by_boot(scenarios.select(reg, []))
            self.assertEqual([[s.spec.id for s in g] for g in groups], [["deep_wipe"], ["smoke_box", "smoke_station_open"]])

    def test_scenario_id_must_match_file_and_tiers_are_known(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.py").write_text(SCENARIO_TEMPLATE.format(sid="b", map="m", tiers=("pr",)))
            with self.assertRaisesRegex(ValueError, "must match the file name"):
                scenarios.discover(Path(tmp))
            (Path(tmp) / "a.py").write_text(SCENARIO_TEMPLATE.format(sid="a", map="m", tiers=("weekly",)))
            with self.assertRaisesRegex(ValueError, "unknown tier"):
                scenarios.discover(Path(tmp))

    def test_repo_scenarios_load_and_the_smoke_is_a_pr_scenario(self) -> None:
        reg = scenarios.discover()
        self.assertIn("smoke_station_open", reg)
        spec = reg["smoke_station_open"].spec
        self.assertEqual((spec.map_name, spec.launch_cmd), ("nazi_zombie_factory", "+devmap"))
        self.assertIn("pr", spec.tiers)
        self.assertIn(("bz_enabled", "1"), spec.dvars)

    def test_scenarios_leave_space_for_map_and_keep_staged_fights_opt_in(self) -> None:
        reg = scenarios.discover()
        # WaW drops command 32. The standard test launch uses 15 including +map.
        for sid, scenario in reg.items():
            self.assertLessEqual(len(scenario.spec.dvars), 16, sid)
        for sid in ("finite_perk_station", "finite_save_return_factory", "finite_courtyard_perk",
                    "finite_courtyard_pressure", "finite_crowd_factory", "finite_reload_factory",
                    "finite_platform_factory", "finite_approach_factory", "pack_leader_window_sumpf",
                    "portal_spawn_factory", "finite_refill_factory"):
            pilot = reg[sid]
            self.assertNotIn(pilot, scenarios.select(reg, ["*"]))
            self.assertNotIn(pilot, scenarios.select(reg, [], "nightly"))
            self.assertEqual(scenarios.select(reg, [sid]), [pilot])

    def test_runner_reboots_after_a_failed_scenario_and_reuses_boot_otherwise(self) -> None:
        events = []

        class FakeSession:
            def __init__(self):
                self.tail = logtail.LogTail(None)
                self.appdata = Path(tmpdir) / "appdata"
                self.launch_count = 0
                self.display_name = ":150"
                self._alive = False
                self.build_redeploy = None
                self.owns_prefix = False

            def open(self):
                self.owns_prefix = True
                events.append("open")

            def alive(self):
                return self._alive

            def launch(self, map_name, dvars, *, ready, launch_cmd, extra_args, timeout_s, before_launch, expected_dist):
                before_launch()
                self.launch_count += 1
                self._alive = True
                events.append(f"launch:{map_name}")
                self.tail.feed(_dvar("bzt_event", "BZT|READY|map=" + map_name))
                assert ready(self.tail)
                assert ("bzt_agent", "1") in dvars and extra_args == ("+exec", "bzt_binds.cfg")

            def stop_game(self):
                self._alive = False
                events.append("stop")

            def close(self):
                self.owns_prefix = False
                events.append("close")

        class FakeInput:
            def close(self):
                pass

        def run_ok(ctx):
            events.append(f"run:{ctx.spec.id}")

        def run_fail(ctx):
            events.append(f"run:{ctx.spec.id}")
            raise scenarios.ScenarioFailure("nope")

        spec = lambda sid: scenarios.Scenario(id=sid, title=sid, map_name="nazi_zombie_factory", tiers=("pr",))  # noqa: E731
        selected = [
            scenarios.LoadedScenario(spec("a"), run_fail, Path("/x/a.py")),
            scenarios.LoadedScenario(spec("b"), run_ok, Path("/x/b.py")),
            scenarios.LoadedScenario(spec("c"), run_ok, Path("/x/c.py")),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            config = scenarios.RunnerConfig(
                prefix=Path(tmpdir), proton=Path("p"), steam_root=Path("s"), steam_game=Path("g"),
                dist_test_dir=Path(tmpdir) / "dist", log_root=Path(tmpdir) / "logs", render_timeout_s=0,
            )
            (Path(tmpdir) / "appdata" / "main").mkdir(parents=True)
            (Path(tmpdir) / "dist" / build_mod.MOD_NAME).mkdir(parents=True)
            deployed = Path(tmpdir) / "appdata" / "mods" / build_mod.MOD_NAME
            deployed.mkdir(parents=True)
            for name in ("mod.ff", f"{build_mod.MOD_NAME}.iwd"):
                (Path(tmpdir) / "dist" / build_mod.MOD_NAME / name).write_bytes(b"same build")
                (deployed / name).write_bytes(b"same build")
            with patch.object(scenarios, "_attach", lambda s, c: (FakeInput(), session_window(), object())):
                outcomes = scenarios.run_selected(selected, config, session_factory=FakeSession, out=lambda m: None)
            self.assertEqual([o.passed for o in outcomes], [False, True, True])
            self.assertEqual(
                events,
                ["open", "launch:nazi_zombie_factory", "run:a", "stop",
                 "launch:nazi_zombie_factory", "run:b", "run:c", "close"],
            )
            report = json.loads((outcomes[0].bundle_dir / "report.json").read_text())
            self.assertEqual(report["status"], "failed")
            self.assertIn("ScenarioFailure: nope", report["errors"][0])
            self.assertTrue(json.loads((outcomes[2].bundle_dir / "report.json").read_text())["meta"]["reused_boot"])
            self.assertFalse((Path(tmpdir) / "appdata" / "main" / "bzt_binds.cfg").exists())


class TestSessionOpenFailure(unittest.TestCase):
    def test_busy_prefix_keeps_the_holders_bridge_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix, proton = root / "prefix", root / "proton"
            main = session.appdata_for(prefix) / "main"
            main.mkdir(parents=True)
            proton.touch()
            files = [main / name for name in (bridge.BINDS_CFG_NAME, bridge.NEXT_CFG_NAME)]
            config = scenarios.RunnerConfig(prefix, proton, root, root, root, log_root=root / "logs")
            selected = [scenarios.LoadedScenario(
                scenarios.Scenario("contender", "Contender", "nazi_zombie_factory"),
                lambda ctx: self.fail("contended session ran"), root / "contender.py",
            )]
            with _child(_HOLD_PREFIX, prefix) as holder:
                self.assertEqual(_line(holder), "acquired")
                for path in files:
                    path.write_text(path.name)
                with patch.dict(os.environ, {"WAW_PREFIX_LEASE_WAIT_S": "0"}), redirect_stdout(io.StringIO()):
                    outcome, = scenarios.run_selected(selected, config, out=lambda _: None)
                self.assertEqual(outcome.status, "FAIL")
                self.assertIn("LeaseBusy", outcome.errors[0])
                self.assertEqual([path.read_text() for path in files], [path.name for path in files])
                self.assertIsNone(holder.poll())

    def test_a_group_that_cannot_open_fails_without_losing_the_rest(self) -> None:
        """One Xvfb failure (full /tmp quota) must not abort a whole nightly run."""
        with tempfile.TemporaryDirectory() as tmp:
            class BrokenSession:
                appdata = Path(tmp) / "appdata"
                owns_prefix = False

                def open(self):
                    raise RuntimeError("Xvfb exited unexpectedly with code 1")

                def close(self):
                    pass

            (BrokenSession.appdata / "main").mkdir(parents=True)
            selected = [
                scenarios.LoadedScenario(scenarios.Scenario(id=s, title=s, map_name=m), lambda ctx: None, Path(f"/x/{s}.py"))
                for s, m in (("a", "nazi_zombie_factory"), ("b", "nazi_zombie_asylum"))
            ]
            config = scenarios.RunnerConfig(
                prefix=Path(tmp), proton=Path("p"), steam_root=Path("s"), steam_game=Path("g"),
                dist_test_dir=Path(tmp), log_root=Path(tmp) / "logs",
            )
            outcomes = scenarios.run_selected(selected, config, session_factory=BrokenSession, out=lambda m: None)
            self.assertEqual([(o.scenario_id, o.status) for o in outcomes], [("a", "FAIL"), ("b", "FAIL")])
            self.assertIn("Xvfb exited unexpectedly", outcomes[0].errors[0])
            self.assertEqual(json.loads((outcomes[1].bundle_dir / "report.json").read_text())["status"], "failed")


class TestRetriesAndRunSummary(unittest.TestCase):
    def _loaded(self, sid: str, **kw) -> scenarios.LoadedScenario:
        return scenarios.LoadedScenario(
            scenarios.Scenario(id=sid, title=sid, map_name="nazi_zombie_factory", **kw), lambda ctx: None, Path(f"/x/{sid}.py"))

    def _fake_result(self, sid: str, root: Path, passed: bool, *, blocked: str = "", tag: str = "a"):
        bundle = root / sid / tag
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "report.json").write_text(json.dumps({
            "steps": [{"index": 1, "name": "arrange", "status": "passed", "duration_s": 1.5, "notes": ["x"]}],
            "checks": [{"label": "ok", "ok": True}, {"label": "bad", "ok": passed}], "frames": [{}, {}],
            "known_issues": [{"label": "icon", "known_issue": "#129", "state": "known_red", "ok": False}],
        }))
        (bundle / "contact_sheet.html").write_text("<p>")
        return scenarios.ScenarioOutcome(sid, passed, 2.0, bundle, [] if passed else ["boom"], blocked)

    def test_only_failures_are_retried_and_a_later_pass_is_flaky(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, calls = Path(tmp), []
            selected = [self._loaded(s) for s in ("solid", "flappy", "broken")] + [self._loaded("coop_x", requires_peer=True)]

            def run(batch):
                calls.append([b.spec.id for b in batch])
                n = len(calls)
                return [
                    self._fake_result(b.spec.id, root, False, blocked="no peer") if b.spec.requires_peer
                    else self._fake_result(b.spec.id, root, b.spec.id == "solid" or (b.spec.id == "flappy" and n > 1), tag=str(n))
                    for b in batch
                ]

            outcomes = scenarios.run_with_retries(selected, run, retries=1, out=lambda m: None)
            self.assertEqual(calls, [["solid", "flappy", "broken", "coop_x"], ["flappy", "broken"]])
            self.assertEqual([o.status for o in outcomes], ["PASS", "FLAKY", "FAIL", "BLOCKED"])
            summary = scenarios.run_summary(outcomes, {s.spec.id: s for s in selected}, tier="nightly", retries=1)
            self.assertEqual(summary["counts"], {"total": 4, "passed": 1, "flaky": 1, "failed": 1, "blocked": 1})
            self.assertEqual(summary["flake_quarantine"], {
                "max_retries": 1, "retried": ["flappy", "broken"], "flaky": ["flappy"], "hard_failed": ["broken"], "extra_attempts": 2})
            self.assertEqual(summary["blocked"], [{"id": "coop_x", "reason": "no peer"}])
            flappy = summary["scenarios"][1]
            self.assertEqual((flappy["attempts"], flappy["earlier_attempts"][0]["errors"]), (2, ["boom"]))
            self.assertEqual(flappy["steps"], [{"index": 1, "name": "arrange", "status": "passed", "duration_s": 1.5}])
            self.assertEqual((flappy["checks"], flappy["frames"]), ({"total": 2, "failed": 0}, 2))
            self.assertEqual(flappy["known_issues"], [{"label": "icon", "known_issue": "#129", "state": "known_red"}])
            self.assertEqual(set(flappy["artifacts"]), {"report", "contact_sheet"})

    def test_no_retries_by_default_outside_nightly(self) -> None:
        self.assertEqual(scenarios.RETRIES_BY_TIER, {"nightly": 1})
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            def run(batch):
                calls.append(1)
                return [self._fake_result(b.spec.id, Path(tmp), False) for b in batch]

            outcomes = scenarios.run_with_retries([self._loaded("a")], run, out=lambda m: None)
            self.assertEqual((len(calls), outcomes[0].status), (1, "FAIL"))

    def _main(self, outcomes, *argv: str) -> tuple[int, str, dict]:
        import run_scenarios
        from contextlib import redirect_stdout

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(run_scenarios.scenarios, "discover", return_value={o.scenario_id: self._loaded(o.scenario_id, requires_peer=True) for o in outcomes}), \
                patch.object(run_scenarios.coop, "load_config", return_value=None), \
                patch.object(run_scenarios.scenarios, "run_selected", return_value=outcomes):
            buf, path = io.StringIO(), Path(tmp) / "s" / "run.json"
            with redirect_stdout(buf):
                rc = run_scenarios.main(["--skip-build", "--json-summary", str(path), "--log-root", tmp, *argv])
            return rc, buf.getvalue(), json.loads(path.read_text())

    def test_mixed_run_names_the_blocked_scenarios(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outcomes = [self._fake_result("solid", Path(tmp), True), self._fake_result("coop_x", Path(tmp), False, blocked="no peer")]
            rc, out, summary = self._main(outcomes)
            self.assertEqual(rc, 0)
            self.assertIn("Total: 1 passed, 1 blocked, 0 failed", out)
            self.assertIn("SCENARIOS_PARTIALLY_BLOCKED 1 scenario(s) did NOT run (coop_x)", out)
            self.assertNotIn("SCENARIOS_BLOCKED ", out)
            self.assertIn("SCENARIOS_SUMMARY ", out)
            self.assertEqual(summary["counts"]["blocked"], 1)

    def test_fully_blocked_run_is_reported_as_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, _ = self._main([self._fake_result("coop_x", Path(tmp), False, blocked="no peer")])
            self.assertEqual(rc, 0)
            self.assertIn("SCENARIOS_BLOCKED ", out)
            self.assertNotIn("PARTIALLY", out)


def session_window():
    from waw_harness.input import GameWindow

    return GameWindow(1, "Call of Duty", (3, 58), (1280, 720))


class TestTieredGate(unittest.TestCase):
    def _ids(self, **kw) -> list[str]:
        return [s.stage_id for s in verify_e2e.plan_stages(verify_e2e.GateConfig(**kw))]

    def test_tiers(self) -> None:
        self.assertEqual(self._ids(tier="offline"), ["offline-tests"])
        self.assertEqual(self._ids(tier="pr"), ["offline-tests", "build-deploy", "classic-gauntlet-smoke", "scenarios"])
        nightly = self._ids(tier="nightly")
        self.assertEqual(nightly[-1], "scenarios")
        self.assertIn("solo-cycle1", nightly)
        self.assertNotIn("bz-visual-tour", nightly)
        self.assertIn("bz-visual-tour", self._ids(tier="nightly", include_visual_tour=True))
        self.assertNotIn("scenarios", self._ids())  # the no-flag full gate is unchanged
        pr = verify_e2e.plan_stages(verify_e2e.GateConfig(tier="pr", skip_build=True))
        self.assertEqual(pr[-1].args, ("scripts/run_scenarios.py", "--skip-build", "--tier", "pr"))

    def test_scenario_selection(self) -> None:
        planned = verify_e2e.plan_stages(verify_e2e.GateConfig(skip_build=True, scenarios=("smoke_station_open",)))
        self.assertEqual([s.stage_id for s in planned], ["scenarios"])
        self.assertEqual(planned[0].args, ("scripts/run_scenarios.py", "--skip-build", "--scenario", "smoke_station_open"))
        self.assertEqual(self._ids(scenarios=("smoke_*",)), ["build-deploy", "scenarios"])
        self.assertEqual(self._ids(scenarios=("smoke_*",), only=("classic-gauntlet-smoke",)), ["classic-gauntlet-smoke", "scenarios"])
        with self.assertRaisesRegex(ValueError, "No scenario matches"):
            verify_e2e.plan_stages(verify_e2e.GateConfig(scenarios=("does_not_exist",)))
        with self.assertRaisesRegex(ValueError, "cannot be combined"):
            verify_e2e.plan_stages(verify_e2e.GateConfig(tier="offline", scenarios=("smoke_*",)))

    def test_cli_flags_reach_the_runner(self) -> None:
        seen = {}

        def runner(stage, cwd):
            seen[stage.stage_id] = stage.args
            return verify_e2e.CommandResult(exit_code=0)

        buf = io.StringIO()
        rc = verify_e2e.main(["--skip-build", "--scenario", "smoke_station_open", "--json-report", os.devnull],
                             runner=runner, stream=buf)
        self.assertEqual(rc, 0)
        self.assertEqual(list(seen), ["scenarios"])
        rc = verify_e2e.main(["--tier", "offline"], runner=runner, stream=io.StringIO())
        self.assertEqual(rc, 0)
        from contextlib import redirect_stderr

        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            verify_e2e.main(["--tier", "weekly"], runner=runner, stream=io.StringIO())


if __name__ == "__main__":
    unittest.main()
