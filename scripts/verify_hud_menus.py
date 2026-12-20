#!/usr/bin/env python3
"""Menu patchers, offline UI contract validators, and in-engine HUD verifier for Ticket #8.

Provides:
  1. Pure build-time stock menu patchers (`patch_main_menu`, `patch_levels_menu`,
     `patch_xboxlive_lobby_menu`, `patch_systemlink_lobby_menu`, `stage_patched_menus`)
     so `scripts/build_mod.py` can inject Zombie Gauntlet entries into installed
     stock WaW 1.7 `tools_root/raw/ui/*.menu` files cleanly without duplicating
     large stock menus into git.
  2. Pure offline UI contract & syntax validators (`validate_menu_braces`,
     `validate_ui_contracts`) verifying balanced braces, Solo Gauntlet & Classic
     Mode dvar actions, Co-op `gauntlet_enabled` toggle, Nacht der Untoten fresh
     Run map-lock, and `gauntlet_lobby_status` readout.
  3. Pure in-engine HUD log analyzer (`analyze_hud_log`) and headless Xvfb/Proton
     CLI runner matching `scripts/verify_cycle1.py` and `scripts/verify_cycle2.py`.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path
import re
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_mod  # noqa: E402
import smoke_verify  # noqa: E402
from waw_harness import session as harness  # noqa: E402
import verify_cycle1  # noqa: E402

GauntletEvent = verify_cycle1.GauntletEvent
REPO_ROOT = SCRIPT_DIR.parent
DEFAULT_MOD_UI_DIR = REPO_ROOT / "mod" / "ui"


# ---------------------------------------------------------------------------
# Pure WaW 1.7 Menu Syntax & Contract Validators
# ---------------------------------------------------------------------------


MAP_DISPLAYS = {
    "nazi_zombie_prototype": "Nacht der Untoten",
    "nazi_zombie_asylum": "Verruckt",
    "nazi_zombie_sumpf": "Shi No Numa",
    "nazi_zombie_factory": "Der Riese",
}
DIRECTIVE_NAMES = {
    "headhunter": "HEADHUNTER", "blitz": "BLITZ", "bargain_bin": "BARGAIN BIN",
    "marked": "MARKED", "blackout": "BLACKOUT",
}


def format_expected_badge(
    cycle: int, stage: int, target_round: int | None = None, *, next_display: str = "", directives: str = "",
) -> str:
    """Mirror the 48-character Gauntlet badge in _gauntlet_hud.gsc. The target round stays hidden."""
    text = f"C{cycle} S{stage}"
    if directives:
        text += " " + directives
    if next_display:
        if len(f"{text} | Next: {next_display}") > 48 and next_display == "Nacht der Untoten":
            next_display = "Nacht"
        full = f"{text} | Next: {next_display}"
        text = full if len(full) <= 48 else f"{text} > {next_display}"
    labelled = "GAUNTLET - " + text
    return text if directives and len(labelled) > 48 else labelled


def stage_badge_error(events: list[GauntletEvent], *, require_directive: bool) -> str | None:
    """Check one Stage's badge against its own preceding map and directive announcements."""
    init = events[0].fields
    stage = init.get("stage", "")
    cycle = init.get("cycle", "")
    display = MAP_DISPLAYS.get(init.get("next_map", ""))
    if not display or not all(re.fullmatch(r"[1-9][0-9]{0,9}", n) for n in (stage, cycle)):
        return "STAGE_INIT missing valid next_map, stage or cycle"
    badge_events = [e for e in events if e.event_type in ("DIRECTIVE", "HUD_INIT")]
    # Older logs have no DIRECTIVE telemetry. Never infer an active roll from the HUD text.
    expected = ["DIRECTIVE", "HUD_INIT"] if require_directive else ["HUD_INIT"]
    if [e.event_type for e in badge_events] != expected:
        return f"Expected {' then '.join(expected)} for C{cycle} S{stage}"
    names = ""
    if require_directive:
        roll = badge_events[0].fields
        if any(roll.get(k) != init.get(k) for k in ("cycle", "stage", "map")):
            return f"DIRECTIVE does not match STAGE_INIT for C{cycle} S{stage}"
        if roll.get("ids") != "none":
            ids = roll.get("ids", "").split(",")
            if len(set(ids)) != len(ids) or any(key not in DIRECTIVE_NAMES for key in ids):
                return f"Invalid DIRECTIVE ids for C{cycle} S{stage}"
            names = "+".join(DIRECTIVE_NAMES[key] for key in ids)
    text = format_expected_badge(int(cycle), int(stage), next_display=display, directives=names)
    hud = badge_events[-1].fields
    if (hud.get("cycle"), hud.get("stage"), hud.get("text")) != (cycle, stage, text):
        return f"Expected HUD_INIT for C{cycle} S{stage} with text {text!r}, got {hud.get('text')!r}"
    return None


def _strip_c_comments_and_strings(text: str) -> str:
    """Replace // comments, /* ... */ blocks, and quoted strings with spaces."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        # Line comment
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        # Block comment
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
            continue
        # String literal
        if ch == '"':
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            i += 1
            out.append(" ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def validate_menu_braces(text: str, filename: str = "<menu>") -> list[str]:
    """Verify every `{` and `}` is balanced outside comments and string literals."""
    errors: list[str] = []
    cleaned = _strip_c_comments_and_strings(text)
    depth = 0
    line_num = 1
    for ch in cleaned:
        if ch == "\n":
            line_num += 1
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                errors.append(
                    f"{filename}:{line_num}: Unbalanced closing brace '}}' (depth went negative)"
                )
                depth = 0
    if depth != 0:
        errors.append(f"{filename}: Unbalanced opening brace '{{' ({depth} unclosed at EOF)")
    return errors


def validate_ui_contracts(ui_dir: Path = DEFAULT_MOD_UI_DIR) -> list[str]:
    """Validate mod/ui/ menu files, brace balance, and Solo / Co-op dvar contracts."""
    errors: list[str] = []

    required_files = ("patch_menus.txt", "gauntlet_menus.inc", "pc_gamesetup_coop.menu")
    texts: dict[str, str] = {}
    for rel in required_files:
        path = ui_dir / rel
        if not path.is_file():
            errors.append(f"Missing required UI file: {path}")
            continue
        content = path.read_text(encoding="latin1")
        texts[rel] = content
        errors.extend(validate_menu_braces(content, filename=rel))

    # Validate patch_menus.txt loads all overridden menus
    patch_txt = texts.get("patch_menus.txt", "")
    if patch_txt:
        for menu_path in (
            "ui/main.menu",
            "ui/levels.menu",
            "ui/pc_gamesetup_coop.menu",
            "ui/xboxlive_lobby.menu",
            "ui/systemlink_lobby.menu",
        ):
            if f'"{menu_path}"' not in patch_txt:
                errors.append(f"patch_menus.txt missing loadMenu entry for {menu_path!r}")

    # Validate shared macros in gauntlet_menus.inc
    inc = texts.get("gauntlet_menus.inc", "")
    if inc:
        solo_macro_checks = (
            ("GAUNTLET_SOLO_START_ACTION", "Solo start action macro"),
            ("set gauntlet_enabled 1", "Solo Gauntlet mode enable"),
            ("set bz_enabled 1", "Unified Gauntlet Enhanced Mode enable"),
            ('setdvar gauntlet_active "0"', "Solo stale active reset"),
            ('setdvar gauntlet_pending_transition "0"', "Solo stale transition reset"),
            ('setdvar gauntlet_cycle "1"', "Solo cycle reset"),
            ('setdvar gauntlet_stage "1"', "Solo stage reset"),
            ('setdvar gauntlet_current_map ""', "Solo current map reset"),
            ('setdvar gauntlet_announced_map ""', "Solo Next Map reset"),
            ('setdvar gauntlet_start_round ""', "Solo start round reset"),
            ('setdvar gauntlet_target_round ""', "Solo target round reset"),
            ('setdvar gauntlet_total_rounds "0"', "Solo total_rounds reset"),
            ('setdvar gauntlet_player_points ""', "Solo player points ledger reset"),
            ('setdvar gauntlet_player_perks ""', "Solo player perks ledger reset"),
            ('setdvar gauntlet_next_map ""', "Solo next map handoff reset"),
            ('setdvar gauntlet_next_display ""', "Solo next display handoff reset"),
            ('setdvar gauntlet_lobby_status ""', "Solo lobby status reset"),
            ('setdvar gauntlet_bz_companions ""', "Companion ledger reset"),
            ('setdvar gauntlet_world_state ""', "Map World State ledger reset"),
            ("BZ_LAUNCH_NAZI_ZOMBIE_PROTOTYPE", "Solo launch Nacht der Untoten"),
            ("GAUNTLET_CLASSIC_MODE_ACTION", "Classic Mode disable macro"),
            ("set gauntlet_enabled 0", "Classic Mode explicit disable"),
            ("GAUNTLET_COOP_SETUP_CHOICES", "Co-op Host Setup 3-mode selector macro"),
            ("waw_game_mode", "Co-op 3-mode selector dvar binding"),
            ("Classic Mode", "Co-op selector Classic Mode label"),
            ("Enhanced Mode", "Co-op selector Enhanced Mode label"),
            ("Zombie Gauntlet", "Co-op selector Zombie Gauntlet label"),
            ("Gauntlet Roguelite", "Co-op selector Gauntlet Roguelite label"),
            ("GAUNTLET_ROGUELITE_SOLO_START_ACTION", "Solo Gauntlet Roguelite start action macro"),
            ("set gauntlet_roguelite 1", "Gauntlet Roguelite mode enable"),
            ("set gauntlet_roguelite 0", "Gauntlet Roguelite reset on every other mode"),
            ('setdvar gauntlet_roguelite_last ""', "Gauntlet Roguelite previous-roll ledger reset"),
            ('setdvar gauntlet_directive_last ""', "Gauntlet Directive previous-roll ledger reset"),
            ("GAUNTLET_COOP_FRESH_LOCK_ACTION", "Co-op fresh Run Start Map macro"),
            ("set ui_mapname nazi_zombie_prototype", "Co-op default Start Map"),
            ("GAUNTLET_COOP_QUEUED_START_ACTION", "Co-op queued Stage launch macro"),
            ("GAUNTLET_COOP_LOBBY_STATUS_PANEL", "Co-op lobby status panel macro"),
            ("gauntlet_lobby_status", "Co-op queued next-Stage status dvar binding"),
            ("dvarInt( gauntlet_pending_transition ) == 1", "Co-op queued Stage visibility condition"),
        )
        for needle, label in solo_macro_checks:
            if needle not in inc:
                errors.append(f"gauntlet_menus.inc missing {label} ({needle!r})")
        for forbidden in ("GAUNTLET_ENHANCED_SOLO_START_ACTION", "ENHANCED GAUNTLET", "Classic Gauntlet"):
            if forbidden in inc:
                errors.append(f"gauntlet_menus.inc still contains retired split token {forbidden!r}")
        if '\\"' in inc:
            errors.append('gauntlet_menus.inc contains escaped quotes (\\") inside menu strings (stripped by linker_pc.exe)')

    # Validate pc_gamesetup_coop.menu structure and contracts
    coop = texts.get("pc_gamesetup_coop.menu", "")
    if coop:
        coop_checks = (
            ('#include "ui/gauntlet_menus.inc"', "gauntlet_menus.inc include"),
            ("menuDef", "menuDef block"),
            ('"pc_gamesetup_coop"', "pc_gamesetup_coop menu name"),
            ("GAUNTLET_COOP_SETUP_CHOICES", "co-op mode choice rows"),
            ("GAUNTLET_COOP_SETUP_LOCKED_MAP_BOX", "locked map / queued status panel"),
            ("FEEDER_ALLMAPS", "stock Classic Mode maplist feeder"),
            ("dvarInt( gauntlet_enabled ) == 0", "Classic Mode unmodified maplist visibility"),
            ("GAUNTLET_COOP_FRESH_LOCK_ACTION", "fresh Run Start Map on OK"),
            ("GAUNTLET_CLASSIC_MODE_ACTION", "Classic Mode action on OK"),
            ("dvarInt( gauntlet_pending_transition ) == 1", "mid-Run queued OK branch"),
        )
        for needle, label in coop_checks:
            if needle not in coop:
                errors.append(f"pc_gamesetup_coop.menu missing {label} ({needle!r})")

    return errors


# ---------------------------------------------------------------------------
# Pure Build-Time Stock Menu Patchers (for tools_root/raw/ui/*.menu)
# ---------------------------------------------------------------------------

GAUNTLET_INCLUDE_LINE = '#include "ui/gauntlet_menus.inc"'


def _ensure_include_gauntlet_menus(source: str) -> str:
    if GAUNTLET_INCLUDE_LINE in source:
        return source
    newline = "\r\n" if "\r\n" in source else "\n"
    anchor = '#include "ui/choices_setup_common.menu"'
    idx = source.find(anchor)
    if idx == -1:
        raise ValueError(f"Could not find {anchor!r} anchor to inject {GAUNTLET_INCLUDE_LINE}")
    insert_pos = idx + len(anchor)
    return source[:insert_pos] + f"{newline}{GAUNTLET_INCLUDE_LINE}" + source[insert_pos:]


def patch_main_menu(source: str) -> str:
    """Patch stock ui/main.menu to add Solo 'ZOMBIE GAUNTLET' entry and Classic reset."""
    newline = "\r\n" if "\r\n" in source else "\n"
    text = _ensure_include_gauntlet_menus(source)

    # The local controller signs in asynchronously. Wait for focus to
    # return from the profile dialog before starting the LAN party.
    if "BZ_KINO_LAN_BOOT" not in text:
        text = re.sub(r'(name\s+main_text\b[\s\S]*?\bonOpen\s*\{)',
                      lambda m: m[1] + newline + "\t\t\tBZ_KINO_LAN_BOOT", text, count=1)

    # 1. Ensure LOCAL_ZOMBIE_RESET also resets gauntlet_enabled to 0 for Classic Mode entries
    zombie_reset_re = re.compile(r'(exec\s+"set zombiemode 0)";')
    if 'set gauntlet_enabled 0' not in text:
        new_text, count = zombie_reset_re.subn(
            r'\1; set gauntlet_enabled 0";', text, count=1
        )
        if count != 1:
            raise ValueError("Could not locate LOCAL_ZOMBIE_RESET in ui/main.menu")
        text = new_text

    # 2. Inject dedicated Solo "ZOMBIE GAUNTLET" button into PC main_solo slot 4
    mission_select_re = re.compile(
        r'^(?P<indent>[ \t]*)CHOICE_BUTTON_VIS\(\s*3,\s*"@MENU_MISSION_SELECT"[^\n]*$',
        re.MULTILINE,
    )
    if "GAUNTLET_SOLO_START_PICKER" not in text:
        match = mission_select_re.search(text)
        if match is None:
            raise ValueError("Could not locate PC main_solo Mission Select button in ui/main.menu")
        indent = match.group("indent")
        gauntlet_btn = (
            f'{indent}CHOICE_BUTTON_VIS( 4, "ZOMBIE GAUNTLET", '
            f'GAUNTLET_SOLO_START_PICKER, when( !localvarBool( ui_hideBack ) ); ){newline}'
            f'{indent}WAW_SOLO_SUMMARY( 4, "Choose a Start Map. Random Next Maps, continuous rounds." )'
        )
        text = text[: match.end()] + f"{newline}{gauntlet_btn}" + text[match.end() :]

    # 3. Preserve active Co-op Zombies mode gates across exitLevel() lobby hand-back (#130).
    # When exitLevel(false) returns a party from a match to menu_xboxlive_lobby, the engine
    # rebuilds the menu stack through main_online, firing main_online's onOpen. Removing
    # LOCAL_ZOMBIE_RESET from main_online's onOpen (while keeping it on main_text's COOPERATIVE
    # button, main_online's BACK_OPEN, fresh lobby creation macros, and lobby leave) prevents
    # match-to-lobby hand-back from wiping gauntlet_enabled / bz_*_enabled back to 0.
    main_online_open_re = re.compile(
        r'(name[ \t]+main_online\b[\s\S]*?onOpen[ \t]*\r?\n[ \t]*\{[\s\S]*?)'
        r'^([ \t]*)LOCAL_ZOMBIE_RESET[ \t]*$',
        re.MULTILINE,
    )
    m_online = main_online_open_re.search(text)
    if m_online is not None:
        # Ensure the match didn't cross out of main_online's onOpen block
        on_open_body = m_online.group(1).split("onOpen", 1)[1]
        if "}" not in on_open_body:
            indent = m_online.group(2)
            comment = (
                f"{indent}// LOCAL_ZOMBIE_RESET deferred to fresh Co-op entry / leave "
                f"so exitLevel() lobby hand-back preserves active Zombies mode (#130)"
            )
            text = text[: m_online.start()] + m_online.group(1) + comment + text[m_online.end() :]

    for macro_name in ("SETUP_ACTION_HOSTONLINE", "SETUP_ACTION_GAMEBROWSER", "SETUP_ACTION_HOSTLAN"):
        macro_re = re.compile(
            rf'^([ \t]*#define[ \t]+{macro_name}[ \t]*\\\r?\n)',
            re.MULTILINE,
        )
        m_macro = macro_re.search(text)
        if m_macro is not None:
            macro_tail = text[m_macro.end() : m_macro.end() + 400]
            if "LOCAL_ZOMBIE_RESET" not in macro_tail.split("\n\n", 1)[0]:
                text = (
                    text[: m_macro.end()]
                    + f"\t\t\tLOCAL_ZOMBIE_RESET \\{newline}"
                    + text[m_macro.end() :]
                )

    if 'GAUNTLET_START_MAP_MENU( gauntlet_start_map' not in text:
        closing = text.rfind("}")
        text = (
            text[:closing]
            + '    GAUNTLET_START_MAP_MENU( enhanced_start_map, "Enhanced Mode - Choose Map", BZ_SOLO_SETUP_ACTION, "Play one map with perks, classes, gear and Companions.", 0 )' + newline
            + '    GAUNTLET_START_MAP_MENU( gauntlet_start_map, "Zombie Gauntlet - Start Map", GAUNTLET_SOLO_START_ACTION, GAUNTLET_START_HINT, 1 )' + newline
            + '    GAUNTLET_START_MAP_MENU( roguelite_start_map, "Gauntlet Roguelite - Start Map", GAUNTLET_ROGUELITE_SOLO_START_ACTION, GAUNTLET_START_HINT, 1 )' + newline
            + text[closing:]
        )
    return text


def patch_levels_menu(source: str) -> str:
    """Patch stock ui/levels.menu (levels_unlock) with Solo Gauntlet + Classic Mode guard."""
    newline = "\r\n" if "\r\n" in source else "\n"
    text = _ensure_include_gauntlet_menus(source)

    # 1. Define missing NOT_CHEAT_CONDITION present in stock WaW 1.4 Mod Tools levels.menu
    if "#define NOT_CHEAT_CONDITION" not in text:
        cheat_not_re = re.compile(r"^(#define[ \t]+CHEAT_CONDITION_NOT[^\n]*)$", re.MULTILINE)
        match = cheat_not_re.search(text)
        if match is None:
            raise ValueError("Could not locate CHEAT_CONDITION_NOT in ui/levels.menu")
        text = (
            text[: match.end()]
            + f"{newline}#define NOT_CHEAT_CONDITION\t\t( 1 )"
            + text[match.end() :]
        )

    # 2. Ensure all Classic Mode Solo Nazi Zombies entries explicitly set gauntlet_enabled 0
    if 'setdvar gauntlet_enabled "0"' not in text:
        nodiff_re = re.compile(
            r'(#define[ \t]+LOCAL_MAP_ACTION_NODIFFICULTY[^\n]*\\\r?\n)',
            re.MULTILINE,
        )
        new_text, count = nodiff_re.subn(
            rf'\1\tsetdvar gauntlet_enabled "0"; \\{newline}', text, count=1
        )
        if count != 1:
            raise ValueError("Could not locate LOCAL_MAP_ACTION_NODIFFICULTY in ui/levels.menu")
        text = new_text

    # 3. Add dedicated "ZOMBIE GAUNTLET" button at slot 1 of levels_unlock above the 4 Classic maps
    if "GAUNTLET_SOLO_START_PICKER" not in text:
        proto_re = re.compile(
            r'^(?P<indent>[ \t]*)LOCAL_NONGERMAN_MAP_SELECTION_NODIFFICULTY2\(\s*2,\s*"@MENU_LEVEL_ZOMBIE_PROTOTYPE"',
            re.MULTILINE,
        )
        match = proto_re.search(text)
        if match is None:
            raise ValueError("Could not locate levels_unlock Nacht der Untoten entry in ui/levels.menu")
        indent = match.group("indent")
        gauntlet_entry = (
            f'{indent}BZ_ZOMBIE_CHOICE_BUTTON( 1, "ZOMBIE GAUNTLET", GAUNTLET_SOLO_START_PICKER, '
            f'"gauntlet_prototype", "nazi_zombie_prototype", "Choose a Start Map. Play Enhanced Mode across random maps with continuous rounds.", '
            f'15, exec "set ui_load_index 15" ){newline}'
        )
        text = text[: match.start()] + gauntlet_entry + text[match.start() :]

    return text


def patch_xboxlive_lobby_menu(source: str) -> str:
    """Patch stock ui/xboxlive_lobby.menu with Co-op status readout, fresh-Run lock, and disband reset."""
    newline = "\r\n" if "\r\n" in source else "\n"
    text = _ensure_include_gauntlet_menus(source)

    # 1. Guard host Start Match so a fresh Gauntlet Run launches the selected Start Map
    if "GAUNTLET_COOP_FRESH_LOCK_ACTION" not in text:
        start_btn_re = re.compile(
            r'^(?P<indent>[ \t]*)CHOICE_BUTTON_FOCUS_VIS_EX\(\s*1,\s*"@MPUI_START_MATCH",\s*SETUP_ACTION_STARTMATCH,'
            r'(?P<rest>[^\n]*)when\(\s*IS_PARTY_HOST\s*\),(?P<tail>[^\n]*)$',
            re.MULTILINE,
        )
        match = start_btn_re.search(text)
        if match is None:
            raise ValueError("Could not locate PC Start Match button in ui/xboxlive_lobby.menu")
        indent = match.group("indent")
        rest = match.group("rest")
        tail = match.group("tail")
        replacement = (
            f'{indent}CHOICE_BUTTON_FOCUS_VIS_EX( 1, "@MPUI_START_MATCH", SETUP_ACTION_STARTMATCH,{rest}'
            f'when( IS_PARTY_HOST && dvarInt( gauntlet_enabled ) == 0 ),{tail}{newline}'
            f'{indent}CHOICE_BUTTON_FOCUS_VIS_EX( 1, "CONTINUE RUN", GAUNTLET_COOP_QUEUED_START_ACTION SETUP_ACTION_STARTMATCH,{rest}'
            f'when( IS_PARTY_HOST && dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_pending_transition ) == 1 ),{tail}{newline}'
            f'{indent}CHOICE_BUTTON_FOCUS_VIS_EX( 1, "START FRESH RUN", GAUNTLET_COOP_FRESH_LOCK_ACTION SETUP_ACTION_STARTMATCH,{rest}'
            f'when( IS_PARTY_HOST && dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_pending_transition ) == 0 ),{tail}'
        )
        text = text[: match.start()] + replacement + text[match.end() :]

    # 2. Inject Co-op lobby Gauntlet status readout panel (bound to gauntlet_lobby_status)
    if "GAUNTLET_COOP_LOBBY_STATUS_PANEL" not in text:
        safearea_re = re.compile(r'^(?P<indent>[ \t]*)#include\s+"ui/safearea\.menu"', re.MULTILINE)
        match = safearea_re.search(text)
        if match is None:
            raise ValueError('Could not locate #include "ui/safearea.menu" in ui/xboxlive_lobby.menu')
        indent = match.group("indent")
        panel = (
            f"{indent}GAUNTLET_COOP_LOBBY_STATUS_PANEL( 52, 204, 345 ){newline}"
        )
        text = text[: match.start()] + panel + text[match.start() :]

    # 3. Restore active Zombies mode & queued Stage map on Co-op lobby arrival (#130)
    if "GAUNTLET_COOP_LOBBY_RESTORE_ACTION" not in text:
        restore_anchor_re = re.compile(
            r'^(?P<indent>[ \t]*)uiScript[ \t]+openMenuOnDvar[ \t]+"ui_lobbypopup"[ \t]+summary[ \t]+"popup_unlock";[ \t]*$',
            re.MULTILINE,
        )
        match = restore_anchor_re.search(text)
        if match is not None:
            indent = match.group("indent")
            text = (
                text[: match.end()]
                + f"{newline}{indent}GAUNTLET_COOP_LOBBY_RESTORE_ACTION"
                + text[match.end() :]
            )

    # 4. Clear persisted Run state and mode gates if the host/player leaves the Co-op lobby
    if "GAUNTLET_CLEAR_RUN_STATE_EXEC" not in text:
        leave_re = re.compile(
            r'(#define[ \t]+LOCAL_ACCEPT_LEAVELOBBY_PC[ \t]*\\\r?\n)',
            re.MULTILINE,
        )
        new_text, count = leave_re.subn(
            rf"\1\t\t\t\tGAUNTLET_CLEAR_RUN_STATE_EXEC \\{newline}\t\t\t\tGAUNTLET_CLASSIC_MODE_ACTION \\{newline}",
            text,
            count=1,
        )
        if count != 1:
            raise ValueError("Could not locate LOCAL_ACCEPT_LEAVELOBBY_PC in ui/xboxlive_lobby.menu")
        text = new_text

    return text


def patch_systemlink_lobby_menu(source: str) -> str:
    """Patch stock ui/systemlink_lobby.menu with Start Match fresh-Run lock, status readout, and disband reset."""
    newline = "\r\n" if "\r\n" in source else "\n"
    text = _ensure_include_gauntlet_menus(source)

    if "GAUNTLET_COOP_FRESH_LOCK_ACTION" not in text:
        start_btn_re = re.compile(
            r'^(?P<indent>[ \t]*)CHOICE_BUTTON_VIS\(\s*1,\s*"@MPUI_START_MATCH",\s*SETUP_ACTION_STARTMATCH,\s*'
            r'when\(\s*dvarbool\(\s*systemlinkpartyandhost\s*\)\s*\)\s*\)(?P<tail>[^\n]*)$',
            re.MULTILINE | re.IGNORECASE,
        )
        match = start_btn_re.search(text)
        if match is None:
            raise ValueError("Could not locate Start Match button in ui/systemlink_lobby.menu")
        indent = match.group("indent")
        tail = match.group("tail")
        replacement = (
            f'{indent}CHOICE_BUTTON_VIS( 1, "@MPUI_START_MATCH", SETUP_ACTION_STARTMATCH, '
            f'when( dvarbool( systemlinkpartyandhost ) && dvarInt( gauntlet_enabled ) == 0 ) ){tail}{newline}'
            f'{indent}CHOICE_BUTTON_VIS( 1, "CONTINUE RUN", GAUNTLET_COOP_QUEUED_START_ACTION SETUP_ACTION_STARTMATCH, '
            f'when( dvarbool( systemlinkpartyandhost ) && dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_pending_transition ) == 1 ) ){tail}{newline}'
            f'{indent}CHOICE_BUTTON_VIS( 1, "START FRESH RUN", GAUNTLET_COOP_FRESH_LOCK_ACTION SETUP_ACTION_STARTMATCH, '
            f'when( dvarbool( systemlinkpartyandhost ) && dvarInt( gauntlet_enabled ) == 1 && dvarInt( gauntlet_pending_transition ) == 0 ) ){tail}'
        )
        text = text[: match.start()] + replacement + text[match.end() :]

    if "GAUNTLET_COOP_LOBBY_STATUS_PANEL" not in text:
        safearea_re = re.compile(r'^(?P<indent>[ \t]*)#include\s+"ui/safearea\.menu"', re.MULTILINE)
        match = safearea_re.search(text)
        if match is None:
            raise ValueError('Could not locate #include "ui/safearea.menu" in ui/systemlink_lobby.menu')
        indent = match.group("indent")
        panel = (
            f"{indent}GAUNTLET_COOP_LOBBY_STATUS_PANEL( 52, 204, 345 ){newline}"
        )
        text = text[: match.start()] + panel + text[match.start() :]

    if "GAUNTLET_COOP_LOBBY_RESTORE_ACTION" not in text:
        restore_anchor_re = re.compile(
            r'^(?P<indent>[ \t]*)exec[ \t]+"exec dvar_defaults\.cfg";[ \t]*$',
            re.MULTILINE,
        )
        match = restore_anchor_re.search(text)
        if match is not None:
            indent = match.group("indent")
            text = (
                text[: match.end()]
                + f"{newline}{indent}GAUNTLET_COOP_LOBBY_RESTORE_ACTION"
                + text[match.end() :]
            )

    if "GAUNTLET_CLEAR_RUN_STATE_EXEC" not in text:
        leave_re = re.compile(
            r'(#define[ \t]+LOCAL_ACCEPT_LEAVE[ \t]*\\\r?\n)',
            re.MULTILINE,
        )
        new_text, count = leave_re.subn(
            rf"\1\t\t\t\tGAUNTLET_CLEAR_RUN_STATE_EXEC \\{newline}\t\t\t\tGAUNTLET_CLASSIC_MODE_ACTION \\{newline}",
            text,
            count=1,
        )
        if count != 1:
            raise ValueError("Could not locate LOCAL_ACCEPT_LEAVE in ui/systemlink_lobby.menu")
        text = new_text

    return text


def stage_patched_menus(tools_root: Path, stage_dir: Path) -> list[Path]:
    """Patch installed stock WaW 1.7 menus from tools_root/raw/ui/ into stage_dir/ui/."""
    raw_ui = tools_root / "raw" / "ui"
    out_ui = stage_dir / "ui"
    out_ui.mkdir(parents=True, exist_ok=True)

    patchers = (
        ("main.menu", patch_main_menu),
        ("levels.menu", patch_levels_menu),
        ("xboxlive_lobby.menu", patch_xboxlive_lobby_menu),
        ("systemlink_lobby.menu", patch_systemlink_lobby_menu),
    )

    written: list[Path] = []
    for filename, patch_fn in patchers:
        src_path = raw_ui / filename
        if not src_path.is_file():
            raise FileNotFoundError(f"Stock WaW menu file missing: {src_path}")
        stock_text = src_path.read_text(encoding="latin1")
        patched_text = patch_fn(stock_text)
        brace_errors = validate_menu_braces(patched_text, filename=filename)
        if brace_errors:
            raise ValueError(f"Patched menu {filename} failed brace validation: {brace_errors}")
        dst_path = out_ui / filename
        dst_path.write_text(patched_text, encoding="latin1")
        written.append(dst_path)

    return written


# ---------------------------------------------------------------------------
# Pure In-Engine HUD Telemetry Log Analyzer
# ---------------------------------------------------------------------------


def analyze_hud_log(
    log_text: str,
    gauntlet_enabled: int = 1,
    expected_badges: list[tuple[int, int, int]] | None = None,
    expected_destroy_reasons: list[str] | None = None,
) -> tuple[list[GauntletEvent], list[str]]:
    """Validate HUD_INIT / HUD_DESTROYED telemetry and Classic Mode isolation in console.log."""
    events = verify_cycle1.parse_gauntlet_events(log_text)
    errors: list[str] = []

    for label, pattern in smoke_verify.FATAL_LOG_PATTERNS:
        for line in log_text.splitlines():
            if pattern.search(line):
                errors.append(f"{label}: {line.strip()}")
                break

    hud_inits = [e for e in events if e.event_type == "HUD_INIT"]
    hud_destroys = [e for e in events if e.event_type == "HUD_DESTROYED"]

    if gauntlet_enabled == 0:
        if hud_inits:
            errors.append(
                f"Classic Mode (gauntlet_enabled=0) must emit ZERO HUD_INIT events, found {len(hud_inits)}"
            )
        if hud_destroys:
            errors.append(
                f"Classic Mode (gauntlet_enabled=0) must emit ZERO HUD_DESTROYED events, found {len(hud_destroys)}"
            )
        return events, errors

    if expected_badges is not None:
        if len(hud_inits) < len(expected_badges):
            errors.append(
                f"Expected at least {len(expected_badges)} HUD_INIT events, found {len(hud_inits)}"
            )
        else:
            starts = [i for i, event in enumerate(events) if event.event_type == "STAGE_INIT"]
            has_directives = any(event.event_type == "DIRECTIVE" for event in events)
            for idx, (exp_c, exp_s, exp_t) in enumerate(expected_badges):
                ev = hud_inits[idx]
                if idx >= len(starts):
                    errors.append(f"Missing STAGE_INIT #{idx + 1}")
                else:
                    end = starts[idx + 1] if idx + 1 < len(starts) else len(events)
                    error = stage_badge_error(events[starts[idx]:end], require_directive=has_directives)
                    if error:
                        errors.append(error)
                checks = (
                    ("cycle", str(exp_c)),
                    ("stage", str(exp_s)),
                    ("target_round", str(exp_t)),
                )
                for key, exp_val in checks:
                    actual_val = ev.fields.get(key)
                    if actual_val != exp_val:
                        errors.append(
                            f"HUD_INIT #{idx + 1} field {key}={actual_val!r}, "
                            f"expected {exp_val!r} ({ev.raw})"
                        )

    if expected_destroy_reasons is not None:
        if len(hud_destroys) < len(expected_destroy_reasons):
            errors.append(
                f"Expected at least {len(expected_destroy_reasons)} HUD_DESTROYED events, "
                f"found {len(hud_destroys)}"
            )
        else:
            for idx, exp_reason in enumerate(expected_destroy_reasons):
                ev = hud_destroys[idx]
                actual_reason = ev.fields.get("reason")
                if actual_reason != exp_reason:
                    errors.append(
                        f"HUD_DESTROYED #{idx + 1} reason={actual_reason!r}, "
                        f"expected {exp_reason!r} ({ev.raw})"
                    )

    return events, errors


# ---------------------------------------------------------------------------
# CLI Runner (Offline UI Check + Optional Headless In-Engine Verification)
# ---------------------------------------------------------------------------


@dataclass
class HudVerifySummary:
    ui_errors: list[str] = field(default_factory=list)
    scenario_results: list[tuple[str, bool, list[str]]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.ui_errors and all(ok for _, ok, _ in self.scenario_results)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--offline-only",
        action="store_true",
        help="Validate mod/ui/ menu syntax and contracts offline without launching CoDWaW.exe.",
    )
    parser.add_argument("--skip-build", action="store_true", help="Skip building mod.ff before launching.")
    parser.add_argument("--timeout", type=float, default=140.0, help="Per-scenario timeout in seconds.")
    parser.add_argument("--target-round", type=int, default=1, help="gauntlet_test_target_round override.")
    parser.add_argument("--banner-delay", type=float, default=1.0, help="gauntlet_test_banner_delay override.")
    parser.add_argument("--prep-duration", type=int, default=3, help="gauntlet_test_prep_duration override.")
    parser.add_argument("--tools-root", type=Path, default=build_mod.DEFAULT_TOOLS_ROOT)
    parser.add_argument("--steam-root", type=Path, default=build_mod.DEFAULT_STEAM_ROOT)
    parser.add_argument("--dev-root", type=Path, default=build_mod.DEFAULT_DEV_ROOT)
    parser.add_argument("--steam-game", type=Path, default=build_mod.DEFAULT_STEAM_GAME)
    parser.add_argument("--steam-appdata", type=Path, default=build_mod.DEFAULT_STEAM_APPDATA)
    build_mod.add_deploy_steam_argument(parser)
    parser.add_argument("--playtest-prefix", type=Path, default=smoke_verify.DEFAULT_PLAYTEST_PREFIX)
    parser.add_argument("--proton", type=Path, default=smoke_verify.DEFAULT_PROTON)
    args = parser.parse_args(argv)

    print("=== Validating mod/ui/ Solo & Co-op menu contracts ===")
    ui_errors = validate_ui_contracts(DEFAULT_MOD_UI_DIR)
    if ui_errors:
        for err in ui_errors:
            print(f"  ERROR: {err}", file=sys.stderr)
        return 1
    print("  [PASS] mod/ui/ syntax and dvar-action contracts verified")

    if args.offline_only:
        return 0

    import verify_cycle2

    playtest_appdata = harness.appdata_for(args.playtest_prefix)
    if not playtest_appdata.is_dir():
        print(f"ERROR: Playtest AppData folder missing: {playtest_appdata}", file=sys.stderr)
        return 1
    if not args.proton.is_file():
        print(f"ERROR: Proton launcher not found: {args.proton}", file=sys.stderr)
        return 1

    try:
        build_mod.verifier_build_and_deploy(args, playtest_appdata)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print("\n=== Starting headless Xvfb display for HUD & Menu in-engine verification ===")
    display_num, xvfb, xfwm, xdg_tmp = smoke_verify.start_virtual_display()
    summary = HudVerifySummary()
    try:
        # Scenario 1: Gauntlet Stage 1 -> Stage 2 HUD_INIT + HUD_DESTROYED + HUD_INIT update
        print("\n--> Scenario 1: Gauntlet HUD badge lifecycle across Stage 1 -> Stage 2")
        stage_span = max(1, int(args.target_round))
        res1 = verify_cycle2.run_waw_scenario(
            name="Gauntlet HUD lifecycle (Stage 1 -> Stage 2)",
            log_filename="hud_s1_stage_lifecycle.console.log",
            start_map="nazi_zombie_prototype",
            extra_dvars=[
                ("gauntlet_active", "0"),
                ("gauntlet_test_cycle_order", "nazi_zombie_prototype,nazi_zombie_asylum,nazi_zombie_sumpf,nazi_zombie_factory"),
                ("gauntlet_test_stage_span", str(stage_span)),
                ("gauntlet_test_target_round", "0"),
                ("gauntlet_test_banner_delay", str(args.banner_delay)),
                ("gauntlet_test_prep_duration", str(args.prep_duration)),
                ("gauntlet_test_autoclear", "1"),
            ],
            stop_predicate=lambda evs: sum(1 for e in evs if e.event_type == "HUD_INIT") >= 2,
            analyzer=lambda txt: analyze_hud_log(
                txt,
                gauntlet_enabled=1,
                expected_badges=[(1, 1, stage_span), (1, 2, stage_span * 2)],
                expected_destroy_reasons=["gauntlet_stage_clear"],
            ),
            display_num=display_num,
            xdg_config_home=xdg_tmp.name,
            proton=args.proton,
            steam_root=args.steam_root,
            steam_game=args.steam_game,
            playtest_prefix=args.playtest_prefix,
            timeout_s=args.timeout,
        )
        summary.scenario_results.append((res1.name, res1.passed, res1.errors))

        # Scenario 2: Classic Mode (gauntlet_enabled=0) emits ZERO HUD_INIT events
        print("\n--> Scenario 2: Classic Mode zero Gauntlet HUD regression check")
        classic_res = smoke_verify.smoke_map(
            map_name="nazi_zombie_prototype",
            gauntlet_enabled=0,
            display_num=display_num,
            xdg_config_home=xdg_tmp.name,
            proton=args.proton,
            steam_root=args.steam_root,
            steam_game=args.steam_game,
            playtest_prefix=args.playtest_prefix,
            timeout_s=args.timeout,
            settle_s=2.5,
        )
        classic_log = (
            classic_res.saved_log.read_text(encoding="utf-8", errors="replace")
            if classic_res.saved_log and classic_res.saved_log.is_file()
            else ""
        )
        _, classic_hud_errors = analyze_hud_log(classic_log, gauntlet_enabled=0)
        combined_classic_errors = list(classic_res.errors) + classic_hud_errors
        summary.scenario_results.append(
            ("Classic Mode zero HUD_INIT", len(combined_classic_errors) == 0, combined_classic_errors)
        )
    finally:
        smoke_verify.stop_virtual_display(xvfb, xfwm, xdg_tmp)

    print("\n=== HUD & Menu Verification Summary ===")
    for name, ok, errs in summary.scenario_results:
        tag = "PASS" if ok else "FAIL"
        print(f"  [{tag}] {name}")
        for err in errs:
            print(f"        ERROR: {err}", file=sys.stderr)
    return 0 if summary.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
