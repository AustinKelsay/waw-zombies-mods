"""Offline menu and Feature Gate contract for P3C-T5 (#117): Companions ship in Enhanced Mode and Zombie Gauntlet.

Runs the real menu actions (macro expansion, setdvar, exec, execOnDvar*) of the tracked mod menus and
the build-patched stock menus against one dvar store, the way one player's session does, then asks the
real `_bz_hooks.gsc` gate whether a Companion can be hired:
  - Solo Enhanced and Gauntlet entries and the Co-op GAME MODE selector turn Companions on.
  - Classic Mode keeps them off, whatever an earlier session left behind.
  - The host's gate decides for every player; a guest's own dvars never do.
  - The release and test profiles ship the same gates.
"""

from __future__ import annotations

from itertools import product
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from tests import test_build_profiles as profiles  # puts scripts/ on the path
from tests import test_gauntlet_hud_menus as stock_menus
from tests.gsc_runtime import FakeDvarStore, GscRuntime
from tests.test_bz_companions import _hire, _purchase_status, _script_models
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD
from tests.test_bz_special_weapons import SpecialFakeEntity, SpecialWeaponsGscRuntime

import build_mod  # noqa: E402
import verify_hud_menus  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
GATES = ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled", "bz_elements_enabled", "bz_companions_enabled")
CLASSIC, ENHANCED, GAUNTLET = 0, 1, 2
START_MAPS = tuple(f"nazi_zombie_{m}" for m in ("prototype", "asylum", "sumpf", "factory"))
MODE_GATES = {
    CLASSIC: dict.fromkeys(GATES, "0") | {"gauntlet_enabled": "0"},
    ENHANCED: dict.fromkeys(GATES, "1") | {"gauntlet_enabled": "0"},
    GAUNTLET: dict.fromkeys(GATES, "1") | {"gauntlet_enabled": "1"},
}
# What an earlier session can leave behind: nothing, a full mode, or an older build's Enhanced Mode.
LEAKS = {
    "fresh install": {},
    "after Classic": MODE_GATES[CLASSIC],
    "after Enhanced": MODE_GATES[ENHANCED],
    "after Gauntlet": MODE_GATES[GAUNTLET],
    "after pre-#117 Enhanced": MODE_GATES[ENHANCED] | {"bz_companions_enabled": "0"},
    "after a Gauntlet without Companions": MODE_GATES[GAUNTLET] | {"bz_companions_enabled": "0"},
    "companions left on alone": {"bz_companions_enabled": "1"},
}

_DEFINE = re.compile(r"^[ \t]*#define[ \t]+(\w+)(\([^)\n]*\))?((?:[^\n]*\\\n)*[^\n]*)", re.M)
_ACTION = re.compile(
    r'setdvar\s+(?P<sd>\w+)\s+"(?P<sv>[^"]*)"'
    r'|exec(?:Now)?OnDvarIntValue\s+(?P<iv>\w+)\s+(?P<in>\d+)\s+"(?P<ic>[^"]*)"'
    r'|exec(?:Now)?OnDvarStringValue\s+"?(?P<tv>\w+)"?\s+(?P<tn>\w+)\s+"(?P<tc>[^"]*)"'
    r'|exec\s+"(?P<ec>[^"]*)"'
)


class Menus:
    """One player's frontend: expands menu macros and applies their actions to ``dvars``."""

    def __init__(self, stage: Path, dvars: FakeDvarStore) -> None:
        ui = stage / "ui"
        self.dvars = dvars
        self.maps: list[str] = []
        self.opened = ""
        self.texts = {p.name: p.read_text(encoding="latin1").replace("\r\n", "\n") for p in ui.iterdir() if p.is_file()}
        self.macros: dict[str, str] = {}
        for name in ("bz_menus.inc", "gauntlet_menus.inc", "main.menu", "levels.menu"):
            for m in _DEFINE.finditer(self.texts[name]):
                if not m.group(2):
                    self.macros[m.group(1)] = m.group(3).replace("\\\n", "\n")

    def expand(self, body: str) -> str:
        return re.sub(r"\b[A-Z][A-Z0-9_]{3,}\b", lambda m: self.expand(self.macros.get(m.group(), m.group()))
                      if m.group() in self.macros else m.group(), body)

    def console(self, command: str) -> None:
        for part in filter(None, (p.strip() for p in command.split(";"))):
            words = part.split()
            if words[0] == "set":
                self.dvars.set(words[1], " ".join(words[2:]))
            elif words[0] == "setfromdvar":
                self.dvars.set(words[1], self.dvars.get(words[2]))
            elif words[0] in ("map", "devmap"):
                self.maps.append(words[1])

    def run(self, body: str) -> None:
        body = re.sub(r'BZ_KINO_COOP_REQUEST\( ("\w+") \)', lambda m: next(
            d[3] for d in _DEFINE.finditer(self.texts["gauntlet_menus.inc"])
            if d[1] == "BZ_KINO_COOP_REQUEST").replace("selected", m[1]), body)
        text = re.sub(r"//[^\n]*", "", self.expand(body)).replace('"devmap ""', '"devmap ')
        opened = re.search(r"\bopen (gauntlet_start_map|roguelite_start_map|enhanced_start_map);", text)
        if opened:
            self.opened = opened.group(1)
        for m in _ACTION.finditer(text):
            if m["sd"]:
                self.dvars.set(m["sd"], m["sv"])
            elif m["iv"]:
                if self.dvars.get_int(m["iv"]) == int(m["in"]):
                    self.console(m["ic"])
            elif m["tv"]:
                if self.dvars.get(m["tv"]) == m["tn"]:
                    self.console(m["tc"])
            else:
                self.console(m["ec"])

    def visible(self, condition: str) -> bool:
        """Evaluate the pickers' integer comparisons and nested AND/OR groups."""
        expr = self.expand(condition).strip().removeprefix("when").rstrip(";")
        expr = re.sub(r"dvarInt\( (\w+) \) (!=|==) (\d+)", lambda m: str(int(
            (self.dvars.get_int(m[1]) == int(m[3])) == (m[2] == "==")
        )), expr)
        expr = "".join(expr.split())
        while "(" in expr:
            group = re.search(r"\(([01&|]+)\)", expr)
            if not group:
                raise AssertionError(f"Unsupported visibility condition: {condition}")
            value = any(all(term == "1" for term in part.split("&&")) for part in group[1].split("||"))
            expr = expr[:group.start()] + str(int(value)) + expr[group.end():]
        return expr == "1"

    def button(self, menu: str, label: str) -> None:
        """Click the visible choice with this label on a non-German profile."""
        choices = []
        for line in self.texts[menu].splitlines():
            if f'"{label}"' not in line or "CHOICE_BUTTON" not in line:
                continue
            condition = re.search(r"dvarInt\( bz_kino_installed \) [!=]= 1", self.expand(line))
            if not condition or self.visible(condition.group()):
                choices.append(line)
        if len(choices) != 1:
            raise AssertionError(f"Expected one visible {label} button, found {len(choices)}")
        self.run(choices[0].split(f'"{label}",', 1)[1].split(",", 1)[0])

    def choose_start_map(self, map_name: str) -> None:
        """Click the selected map in the actual mode-specific picker menu."""
        menu = re.search(rf'GAUNTLET_START_MAP_MENU\( {self.opened}, "[^"]+", (\w+),',
                         self.texts["main.menu"])
        if not menu:
            raise AssertionError("Start Map picker is not open")
        inc = self.texts["gauntlet_menus.inc"]
        launch = "BZ_LAUNCH_" + map_name.upper()
        match = re.search(rf'GAUNTLET_START_MAP_BUTTON\( \w+, \d+, "[^"]+", setup, ({launch}), (gauntlet_excl_\w+), (.+) \)', inc)
        if not match or not self.visible(match[3]):
            raise AssertionError(f"No visible launch button for {map_name}")
        macro = next(m for m in _DEFINE.finditer(inc) if m.group(1) == "GAUNTLET_START_MAP_BUTTON")
        action = re.search(r"action \{(.*?)\}", macro.group(3)).group(1)
        self.run(action.replace("setup", menu.group(1)).replace("launch", match.group(1)).replace("exclusion", match[2]))
        self.opened = ""

    def choose_coop_start_map(self, map_name: str) -> None:
        inc = self.texts["gauntlet_menus.inc"]
        match = re.search(rf'GAUNTLET_COOP_START_MAP_BUTTON\( \w+, \d+, "[^"]+", "{map_name}", (gauntlet_excl_\w+), (\w+) \)', inc)
        if not match or not self.visible(match[2]):
            raise AssertionError(f"No visible Co-op Start Map button for {map_name}")
        macro = next(m for m in _DEFINE.finditer(inc) if m.group(1) == "GAUNTLET_COOP_START_MAP_BUTTON")
        action = re.search(r"action \{(.*?)\}", macro.group(3)).group(1)
        self.run(action.replace("mapName", f'"{map_name}"').replace("exclusion", match[1]))

    def open_coop_setup(self) -> None:
        self.run(re.search(r"onOpen\s*\{(.*?)\n\t\t\}", self.texts["pc_gamesetup_coop.menu"], re.S).group(1))

    def select_mode(self, mode: int) -> None:
        self.dvars.set("waw_game_mode", str(mode))
        self.run("GAUNTLET_COOP_MODE_ACTION")

    def accept_coop_setup(self) -> str:
        """Press the one visible OK button; returns its itemDef name."""
        items = re.findall(r"itemDef\s*\{\s*name\s+(accept_\w+)(.*?)\n\t\t\}", self.texts["pc_gamesetup_coop.menu"], re.S)
        shown = []
        for name, body in items:
            terms = re.findall(r"dvarInt\( (\w+) \) == (\d)", re.search(r"visible\s+when\((.*?)\);", body).group(1))
            if all(self.dvars.get_int(dvar) == int(value) for dvar, value in terms):
                shown.append((name, body.split("action\n", 1)[1]))
        if len(shown) != 1:
            raise AssertionError(f"expected one visible OK button, got {[n for n, _ in shown]}")
        self.run(shown[0][1])
        return shown[0][0]

    def accept_item(self, name: str) -> str:
        return re.search(rf"name\s+{name}\b.*?action\n(.*?)\n\t\t\}}", self.texts["pc_gamesetup_coop.menu"], re.S).group(1)


def boot(dvars: FakeDvarStore, players: int = 1, map_name: str = "nazi_zombie_factory", client_dvars: dict[str, str] | None = None):
    """Load a map with the session's dvars; a map load keeps dvars and drops everything else."""
    gsc = SpecialWeaponsGscRuntime(MOD_ROOT, dvars)
    gsc.level.set_field("script", map_name)
    gsc.level.set_field("round_number", 1)
    for i in range(players):
        p = SpecialFakeEntity(f"Player{i + 1}", ent_num=i, is_player=True)
        p.set_field("score", 50000)
        p.set_pos(100.0 * i, 0.0, 0.0)
        p.set_angles(0.0, 0.0, 0.0)
        p.client_dvars.update(client_dvars or {})  # what each client brings from its last server
        gsc.players.append(p)
    gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
    gsc.call(BZ_HOOKS_MOD, "bz_init")
    return gsc


class MenuSession(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        raw_ui = root / "tools" / "raw" / "ui"
        raw_ui.mkdir(parents=True)
        for name, text in (
            ("main.menu", stock_menus.SYNTHETIC_STOCK_MAIN_MENU),
            ("levels.menu", stock_menus.SYNTHETIC_STOCK_LEVELS_MENU),
            ("xboxlive_lobby.menu", stock_menus.SYNTHETIC_STOCK_XBOXLIVE_LOBBY_MENU),
            ("systemlink_lobby.menu", stock_menus.SYNTHETIC_STOCK_SYSTEMLINK_LOBBY_MENU),
        ):
            (raw_ui / name).write_text(text, encoding="latin1")
        cls.stage = root / "stage"
        (cls.stage / "ui").mkdir(parents=True)
        for path in (MOD_ROOT / "ui").iterdir():
            if path.is_file():
                (cls.stage / "ui" / path.name).write_bytes(path.read_bytes())
        verify_hud_menus.stage_patched_menus(root / "tools", cls.stage)
        build_mod.apply_bz_menu_patches(cls.stage)

    def session(self, **dvars: str) -> Menus:
        store = FakeDvarStore()
        for name, value in dvars.items():
            store.set(name, value)
        return Menus(self.stage, store)

    def assert_mode(self, menus: Menus, mode: int) -> None:
        expected = MODE_GATES[mode]
        self.assertEqual({g: menus.dvars.get(g) for g in expected}, expected)


class TestSoloEntries(MenuSession):
    ENHANCED_BUTTONS = (
        ("main.menu", "ENHANCED MODE", "nazi_zombie_factory"),
        ("levels.menu", "ENHANCED: DER RIESE", "nazi_zombie_factory"),
        ("levels.menu", "ENHANCED: NACHT", "nazi_zombie_prototype"),
        ("levels.menu", "ENHANCED: VERRUCKT", "nazi_zombie_asylum"),
        ("levels.menu", "ENHANCED: SHI NO NUMA", "nazi_zombie_sumpf"),
    )

    def test_every_enhanced_button_turns_companions_on(self) -> None:
        for (menu, label, map_name), (leak, dvars) in product(self.ENHANCED_BUTTONS, LEAKS.items()):
            with self.subTest(button=label, leak=leak):
                menus = self.session(**dvars)
                menus.button(menu, label)
                self.assert_mode(menus, ENHANCED)
                self.assertEqual(menus.maps, [map_name])

    def test_every_gauntlet_button_turns_companions_on(self) -> None:
        for menu, (leak, dvars), start in product(("main.menu", "levels.menu"), LEAKS.items(), START_MAPS):
            with self.subTest(menu=menu, leak=leak, start=start):
                menus = self.session(**dvars)
                menus.button(menu, "ZOMBIE GAUNTLET")
                self.assertEqual(menus.maps, [])
                menus.choose_start_map(start)
                self.assert_mode(menus, GAUNTLET)
                self.assertEqual(menus.maps, [start])

    def test_classic_solo_entries_turn_companions_off(self) -> None:
        for entry, (leak, dvars) in product(("LOCAL_ZOMBIE_RESET", "LOCAL_MAP_ACTION_NODIFFICULTY"), LEAKS.items()):
            with self.subTest(entry=entry, leak=leak):
                menus = self.session(**dvars)
                body = menus.macros.get(entry)
                if body is None:  # a macro with arguments
                    body = re.search(rf"#define[ \t]+{entry}\([^\n]*\\\n((?:[^\n]*\\\n)*[^\n]*)", menus.texts["levels.menu"]).group(1)
                menus.run(body.replace("p_mapname", '"nazi_zombie_factory"'))
                self.assert_mode(menus, CLASSIC)


class TestCoopSelector(MenuSession):
    ACCEPT = {CLASSIC: "accept_classic", ENHANCED: "accept_bz_enhancements", GAUNTLET: "accept_gauntlet_fresh"}

    def test_switching_modes_back_and_forth_never_keeps_the_previous_mode_gate(self) -> None:
        for leak, dvars in LEAKS.items():
            for picks in product((CLASSIC, ENHANCED, GAUNTLET), repeat=3):
                with self.subTest(leak=leak, picks=picks):
                    menus = self.session(**dvars)
                    menus.open_coop_setup()
                    for mode in picks:
                        menus.select_mode(mode)
                        self.assert_mode(menus, mode)
                    self.assertEqual(menus.accept_coop_setup(), self.ACCEPT[picks[-1]])
                    self.assert_mode(menus, picks[-1])

    def test_ok_without_touching_the_selector_repairs_the_shown_mode(self) -> None:
        for mode in (CLASSIC, ENHANCED, GAUNTLET):
            for companions in ("0", "1", ""):
                with self.subTest(mode=mode, stale_companions=companions):
                    menus = self.session(**(MODE_GATES[mode] | {"bz_companions_enabled": companions}))
                    menus.open_coop_setup()
                    self.assertEqual(menus.dvars.get("waw_game_mode"), str(mode))
                    self.assertEqual(menus.accept_coop_setup(), self.ACCEPT[mode])
                    self.assert_mode(menus, mode)

    def test_coop_start_map_picker_preserves_every_selection_through_accept_and_lobby(self) -> None:
        for mode, start in product((2, 3), START_MAPS):
            with self.subTest(mode=mode, start=start):
                menus = self.session()
                menus.open_coop_setup()
                menus.select_mode(mode)
                menus.choose_coop_start_map(start)
                self.assertEqual(menus.dvars.get("gauntlet_start_map"), start)
                self.assertEqual(menus.accept_coop_setup(), "accept_gauntlet_fresh")
                self.assertEqual(menus.dvars.get("ui_mapname"), start)
                menus.run("GAUNTLET_COOP_LOBBY_RESTORE_ACTION")
                self.assertEqual(menus.dvars.get("ui_mapname"), start)
                menus.run("GAUNTLET_COOP_FRESH_LOCK_ACTION")
                self.assertEqual(menus.dvars.get("ui_mapname"), start)
                # A queued Stage takes precedence over the selected Start Map.
                destination = next(m for m in START_MAPS if m != start)
                menus.dvars.set("gauntlet_next_map", destination)
                menus.dvars.set("gauntlet_pending_transition", "1")
                menus.run("GAUNTLET_COOP_LOBBY_RESTORE_ACTION")
                self.assertEqual(menus.dvars.get("ui_mapname"), destination)
                menus.run("GAUNTLET_COOP_QUEUED_START_ACTION")
                self.assertEqual(menus.dvars.get("ui_mapname"), destination)

    def test_queued_stage_accept_is_opened_by_the_runtime(self) -> None:
        menus = self.session(**(MODE_GATES[GAUNTLET] | {"gauntlet_pending_transition": "1", "bz_companions_enabled": "0"}))
        menus.open_coop_setup()
        self.assertEqual(menus.accept_coop_setup(), "accept_gauntlet_queued")
        gsc = boot(menus.dvars)
        self.assertEqual(menus.dvars.get("bz_companions_enabled"), "1")
        self.assertEqual(_purchase_status(_hire(gsc, gsc.players[0])), "ok")


class TestNoActionForgetsTheGate(MenuSession):
    def test_every_gate_string_sets_all_six_gates_alike(self) -> None:
        strings = []
        for name in ("bz_menus.inc", "gauntlet_menus.inc", "pc_gamesetup_coop.menu", "main.menu"):
            strings += re.findall(r'"([^"\n]*set bz_enabled [^"\n]*)"', (self.stage / "ui" / name).read_text(encoding="latin1"))
        # 3 in bz_menus.inc (Classic, shared Solo setup, Co-op accept), 8 in gauntlet_menus.inc (Gauntlet
        # Roguelite adds its Solo entry and Co-op mode 3), 1 LOCAL_ZOMBIE_RESET.
        self.assertEqual(len(strings), 12)
        for text in strings:
            with self.subTest(text=text):
                values = dict(re.findall(r"set (\w+) (\w+)", text))
                self.assertEqual({g for g in GATES if g in values}, set(GATES))
                self.assertEqual(len({values[g] for g in GATES}), 1, values)
                self.assertLess(len(text), 700)  # WaW menu exec tokens stop at 1024 bytes


class TestSessionsReachTheRuntimeGate(MenuSession):
    """One dvar store across menu visits and map loads: what the player can really hire."""

    def hire_status(self, menus: Menus, **kwargs) -> str:
        gsc = boot(menus.dvars, **kwargs)
        player = gsc.players[0]
        status = _purchase_status(_hire(gsc, player))
        hired = status == "ok"
        self.assertEqual(len(_script_models(gsc)), int(hired))
        self.assertEqual(player.get_field("score"), 45000 if hired else 50000)
        self.assertEqual(any("COMPANION_" in ev for ev in gsc.emitted_events), hired)
        return status

    def test_one_player_goes_through_every_mode_twice(self) -> None:
        menus = self.session()
        for _ in range(2):
            menus.button("levels.menu", "ENHANCED: NACHT")
            self.assertEqual(self.hire_status(menus, map_name="nazi_zombie_prototype"), "ok")
            menus.run("LOCAL_ZOMBIE_RESET")
            self.assertEqual(self.hire_status(menus), "")
            menus.button("main.menu", "ZOMBIE GAUNTLET")
            menus.choose_start_map("nazi_zombie_prototype")
            self.assertEqual(self.hire_status(menus, map_name="nazi_zombie_prototype"), "ok")
            menus.button("main.menu", "ENHANCED MODE")
            self.assertEqual(self.hire_status(menus), "ok")
            menus.button("main.menu", "ZOMBIE GAUNTLET")
            menus.choose_start_map("nazi_zombie_prototype")
            menus.run("LOCAL_ZOMBIE_RESET")  # straight from the Gauntlet to Classic
            self.assertEqual(self.hire_status(menus), "")

    def test_enhanced_and_gauntlet_hire_on_all_four_maps(self) -> None:
        maps = ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory")
        for mode, map_name in product((ENHANCED, GAUNTLET), maps):
            with self.subTest(mode=mode, map=map_name):
                menus = self.session()
                menus.select_mode(mode)
                menus.accept_coop_setup()
                self.assertEqual(self.hire_status(menus, map_name=map_name), "ok")

    def test_companions_left_on_alone_open_nothing(self) -> None:
        for dvars in ({"bz_companions_enabled": "1"}, {"bz_companions_enabled": "1", "bz_enabled": "0"}):
            with self.subTest(**dvars):
                menus = self.session(**dvars)
                self.assertEqual(self.hire_status(menus), "")

    def test_gauntlet_opens_a_closed_gate_on_every_map_load(self) -> None:
        menus = self.session(gauntlet_enabled="1")
        for _ in range(2):
            menus.dvars.set("bz_companions_enabled", "0")
            self.assertEqual(self.hire_status(menus), "ok")
            self.assertEqual(menus.dvars.get("bz_companions_enabled"), "1")

    def test_the_companion_module_refuses_by_itself_in_classic(self) -> None:
        """The Station gate is in front of it today; a later caller must not get past the module's own."""
        for item in ("hire", "upgrade_1"):
            with self.subTest(item=item):
                menus = self.session()
                menus.select_mode(ENHANCED)
                menus.accept_coop_setup()
                gsc = boot(menus.dvars)
                menus.select_mode(CLASSIC)
                menus.dvars.set("bz_companions_enabled", "1")  # leaked
                player = gsc.players[0]
                result = gsc.call(r"maps\_bz_companions", "bz_companions_try_buy", player, item)
                self.assertEqual(result.get_field("status"), "unavailable")
                # Nor does a leftover Gauntlet ledger deploy anyone.
                gsc.call(r"maps\_bz_companions", "bz_companions_restore", player, "0,3")
                self.assertEqual(_script_models(gsc), [])


class TestHostDecidesForEveryPlayer(MenuSession):
    def guest_view(self, host_mode: int, stale: str) -> tuple[str, str]:
        host = self.session()
        host.select_mode(host_mode)
        host.accept_coop_setup()
        gsc = boot(host.dvars, players=2, client_dvars={"ui_bz_companions_enabled": stale})
        guest = gsc.players[1]
        status = _purchase_status(_hire(gsc, guest))
        return status, guest.client_dvars["ui_bz_companions_enabled"]

    def test_guest_follows_the_host(self) -> None:
        for stale in ("0", "1"):
            with self.subTest(stale=stale):
                self.assertEqual(self.guest_view(ENHANCED, stale), ("ok", "1"))
                self.assertEqual(self.guest_view(GAUNTLET, stale), ("ok", "1"))
                # Classic runs no Base Zombies code, so no Station can show the stale panel.
                self.assertEqual(self.guest_view(CLASSIC, stale), ("", stale))

    def test_arsenal_panel_reads_only_the_mirrored_client_dvar(self) -> None:
        arsenal = (MOD_ROOT / "ui" / "bz_station_arsenal.menu").read_text(encoding="ascii")
        self.assertNotRegex(arsenal, r'dvarInt\(\s*"?bz_companions_enabled')
        self.assertIn('dvarInt( "ui_bz_companions_enabled" ) == 1', arsenal)


class TestLiveScenariosMatchTheMenus(unittest.TestCase):
    """The rig must boot the gates players get, Classic Mode with a leaked one, the Gauntlet with a closed one."""

    def test_scenario_modes(self) -> None:
        from waw_harness import scenarios

        registry = scenarios.discover()
        import _common
        import _matrix

        self.assertEqual(dict(_common.ENHANCED_DVARS), MODE_GATES[ENHANCED])
        for short in _matrix.PLANS:
            with self.subTest(map=short):
                boot_dvars = {mode: dict(registry[f"matrix_{mode}_{short}"].spec.dvars) for mode in ("classic", "enhanced", "gauntlet")}
                self.assertEqual(boot_dvars["enhanced"], MODE_GATES[ENHANCED])
                # Classic boots what an Enhanced session left behind; the Gauntlet opens the gate by itself.
                self.assertEqual(boot_dvars["classic"]["bz_companions_enabled"], "1")
                self.assertEqual(boot_dvars["gauntlet"]["bz_companions_enabled"], "0")
                self.assertEqual((boot_dvars["classic"]["bz_enabled"], boot_dvars["gauntlet"]["gauntlet_enabled"]), ("0", "1"))
                self.assertEqual(dict(registry[f"companion_visuals_{short}"].spec.dvars), MODE_GATES[ENHANCED])
                tier_dvars = MODE_GATES[ENHANCED] | {"bz_test_companion_fire_log": "1"}
                self.assertEqual(dict(registry[f"companion_tiers_{short}"].spec.dvars), tier_dvars)


class TestProfilesShipTheSameGates(unittest.TestCase):
    def test_release_and_test_stage_identical_companion_menus_and_gates(self) -> None:
        with TemporaryDirectory() as tmp:
            staging = profiles.TestReleaseStaging()
            release = staging._stage(Path(tmp), build_mod.PROFILE_RELEASE)
            test = staging._stage(Path(tmp), build_mod.PROFILE_TEST)
            for rel in ("ui/bz_menus.inc", "ui/gauntlet_menus.inc", "ui/bz_station_arsenal.menu",
                        "maps/_bz_hooks.gsc", "maps/_bz_companions.gsc", "maps/_bz_stations.gsc", "maps/_bz_rules.gsc",
                        "animtrees/bz_companion.atr"):
                with self.subTest(file=rel):
                    tested = (test / rel).read_bytes()
                    if rel.endswith(".gsc"):
                        # The test build's HUD census (#384) is additive and test-only.
                        tested = build_mod.strip_hud_census(tested.decode("latin1")).encode("latin1")
                    self.assertEqual((release / rel).read_bytes(), tested)
            for stage in (release, test):
                with self.subTest(stage=stage.name):
                    for mode, expected in ((CLASSIC, False), (ENHANCED, True), (GAUNTLET, True)):
                        dvars = FakeDvarStore()
                        for name, value in MODE_GATES[mode].items():
                            dvars.set(name, value)
                        # Test knobs never open or close the gate in a build players get.
                        for knob in ("bz_test_p3_selftest", "bzt_agent"):
                            dvars.set(knob, "1")
                        gsc = GscRuntime(stage, dvars)
                        gsc.call(BZ_HOOKS_MOD, "ensure_bz_dvars")
                        self.assertEqual(bool(gsc.call(BZ_HOOKS_MOD, "bz_companions_enabled")), expected)
                        self.assertEqual(dvars.get("bz_companions_enabled"), MODE_GATES[mode]["bz_companions_enabled"])
            seam = GscRuntime(release, FakeDvarStore())
            seam.dvars.set("bz_test_p3_selftest", "1")
            self.assertFalse(seam.call("maps\\_bz_test_seam", "bz_test_p3_selftest"))


if __name__ == "__main__":
    unittest.main()
