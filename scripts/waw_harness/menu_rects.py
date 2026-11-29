"""``.menu`` itemDef rects and the verified 640x480 -> screen pillarbox transform (S2, #137).

``build_mod.py --profile test`` writes ``dist/test/menu_rects.json`` from the staged menus,
so scenarios click real button geometry instead of hard-coded pixels.

WaW draws a ``fullscreen 0`` script menu in a 640x480 virtual space, scaled uniformly to the
client height and centred horizontally (4:3 pillarbox). At a 1280x720 client that is
``screen = client_origin + (160 + 1.5*x, 1.5*y)``; S2 clicked ``btn_perk_juggernog``
(rect 26 94 184 38 -> x 203-478, y 200-256 with the client at (3, 58)) 20/20 times with
0/4 false hits outside. Only default-aligned rects (no HORIZONTAL_/VERTICAL_ALIGN tokens)
are mapped; other alignments are recorded but refused until calibrated.
"""

from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

VIRTUAL_W, VIRTUAL_H = 640, 480
SCHEMA_VERSION = 1
NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
RESPONSE_RE = re.compile(r'scriptMenuResponse\s+"([^"]*)"', re.IGNORECASE)


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


def _blocks(text: str, keyword: str) -> list[str]:
    """Bodies of every ``keyword { ... }`` block (brace-balanced)."""
    out: list[str] = []
    for match in re.finditer(rf"\b{keyword}\b\s*\{{", text):
        depth = 0
        start = match.end() - 1
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    out.append(text[start + 1 : i])
                    break
    return out


def _own_lines(body: str) -> list[str]:
    """Top-level lines of a block (nested ``{}`` bodies removed)."""
    flat: list[str] = []
    depth = 0
    for ch in body:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif depth == 0:
            flat.append(ch)
    return "".join(flat).splitlines()


def _directive(lines: list[str], name: str) -> list[str] | None:
    for line in lines:
        parts = line.split()
        if parts and parts[0].lower() == name:
            return parts[1:]
    return None


def _rect(tokens: list[str] | None) -> tuple[list[float] | None, str | None, str | None]:
    if not tokens or len(tokens) < 4 or not all(NUM_RE.match(t) for t in tokens[:4]):
        return None, None, None
    rect = [float(t) if "." in t else int(t) for t in tokens[:4]]
    halign = tokens[4] if len(tokens) > 4 else None
    valign = tokens[5] if len(tokens) > 5 else None
    return rect, halign, valign


def parse_menu_source(text: str) -> dict[str, dict]:
    """``{menu_name: {"rect", "fullscreen", "items": {item: {...}}}}`` for one .menu file."""
    menus: dict[str, dict] = {}
    for menu_body in _blocks(_strip_comments(text), "menuDef"):
        own = _own_lines(menu_body)
        name_tok = _directive(own, "name")
        if not name_tok:
            continue
        menu_name = name_tok[0].strip('"')
        rect, _, _ = _rect(_directive(own, "rect"))
        fullscreen = _directive(own, "fullscreen")
        items: dict[str, dict] = {}
        for item_body in _blocks(menu_body, "itemDef"):
            item_lines = _own_lines(item_body)
            item_name = _directive(item_lines, "name")
            item_rect, halign, valign = _rect(_directive(item_lines, "rect"))
            if not item_name or item_rect is None:
                continue
            type_tok = _directive(item_lines, "type")
            items[item_name[0].strip('"')] = {
                "rect": item_rect,
                "halign": halign,
                "valign": valign,
                "type": type_tok[0] if type_tok else None,
                "responses": RESPONSE_RE.findall(item_body),
            }
        menus[menu_name] = {
            "rect": rect,
            "fullscreen": int(fullscreen[0]) if fullscreen and fullscreen[0].isdigit() else None,
            "items": dict(sorted(items.items())),
        }
    return menus


def build_menu_rects(sources: Iterable[tuple[str, str]]) -> dict:
    """Deterministic ``menu_rects.json`` document from ``(relpath, text)`` pairs."""
    menus: dict[str, dict] = {}
    for relpath, text in sorted(sources):
        for name, menu in parse_menu_source(text).items():
            menu["source"] = relpath
            menus[name] = menu
    return {"schema_version": SCHEMA_VERSION, "virtual": [VIRTUAL_W, VIRTUAL_H], "menus": dict(sorted(menus.items()))}


def build_from_stage(stage_dir: Path, relpaths: Iterable[str]) -> dict:
    sources = []
    for rel in sorted(set(relpaths)):
        if rel.startswith("ui/") and rel.endswith(".menu") and "/scriptmenus/" not in f"/{rel}":
            path = Path(stage_dir) / rel
            if path.is_file():
                sources.append((rel, path.read_text(encoding="latin1")))
    return build_menu_rects(sources)


def write_menu_rects(doc: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="ascii")
    return path


def load_menu_rects(path: Path) -> dict:
    doc = json.loads(Path(path).read_text(encoding="ascii"))
    if doc.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"Unsupported menu_rects schema in {path}: {doc.get('schema_version')!r}")
    return doc


@dataclass(frozen=True)
class ScreenRect:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def center(self) -> tuple[int, int]:
        return round((self.x0 + self.x1) / 2), round((self.y0 + self.y1) / 2)

    def contains(self, x: float, y: float) -> bool:
        return self.x0 <= x < self.x1 and self.y0 <= y < self.y1

    def jittered(self, rng: random.Random, margin: float = 0.2) -> tuple[int, int]:
        """A point inside the rect, keeping ``margin`` (fraction) away from each edge."""
        w, h = self.x1 - self.x0, self.y1 - self.y0
        return (
            round(self.x0 + w * (margin + (1 - 2 * margin) * rng.random())),
            round(self.y0 + h * (margin + (1 - 2 * margin) * rng.random())),
        )


def pillarbox(client_w: int, client_h: int) -> tuple[float, float, float]:
    """(scale, x_offset, y_offset) for the 640x480 virtual space inside a client area."""
    scale = min(client_w / VIRTUAL_W, client_h / VIRTUAL_H)
    return scale, (client_w - VIRTUAL_W * scale) / 2, (client_h - VIRTUAL_H * scale) / 2


def virtual_to_screen(
    x: float, y: float, client_origin: tuple[int, int] = (0, 0), client_size: tuple[int, int] = (1280, 720)
) -> tuple[float, float]:
    scale, ox, oy = pillarbox(*client_size)
    return client_origin[0] + ox + scale * x, client_origin[1] + oy + scale * y


def item_screen_rect(
    doc: dict,
    menu: str,
    item: str,
    client_origin: tuple[int, int] = (0, 0),
    client_size: tuple[int, int] = (1280, 720),
) -> ScreenRect:
    try:
        entry = doc["menus"][menu]["items"][item]
    except KeyError as exc:
        raise KeyError(f"menu_rects has no {menu}/{item}") from exc
    if entry.get("halign") or entry.get("valign"):
        raise ValueError(f"{menu}/{item} uses {entry.get('halign')}/{entry.get('valign')}; only default alignment is calibrated")
    x, y, w, h = entry["rect"]
    x0, y0 = virtual_to_screen(x, y, client_origin, client_size)
    x1, y1 = virtual_to_screen(x + w, y + h, client_origin, client_size)
    return ScreenRect(x0, y0, x1, y1)


def find_item_by_response(doc: dict, menu: str, response: str) -> str:
    for name, entry in doc["menus"][menu]["items"].items():
        if response in entry.get("responses", []):
            return name
    raise KeyError(f"No item in {menu} sends scriptMenuResponse {response!r}")
