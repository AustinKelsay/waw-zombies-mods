"""Map-agnostic spatial memory, runtime interactable discovery, and unified world state.

Pure Python (stdlib + ``finite_catalog`` only). Zero hardcoded wall segments,
posts, or map rectangles: wall geometry comes from live ``probe walls`` scans
(16-direction chest-height traces), interactables come from live probes/events
with optional catalog fallback, and progression/balance synchronize from the
engine event stream.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import math
import re
from typing import Any, Mapping, Sequence

from waw_harness import finite_catalog as catalog

# ---------------------------------------------------------------------------
# Constants & Canonical Normalization Helpers
# ---------------------------------------------------------------------------

MAX_RAY_DIST = 400.0
NUM_WALL_RAYS = 16
RAY_STEP_DEG = 360.0 / NUM_WALL_RAYS  # 22.5 deg CCW from east (0 deg)
SECTOR_OFFSETS_RAD: tuple[float, ...] = tuple(
    math.radians(deg) for deg in (-45.0, -22.5, 0.0, 22.5, 45.0)
)

_NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_BARRIER_TAIL_SLASH_RE = re.compile(r"^-?\d+(?:\.\d+)?/[01]/-?\d+$")
_BARRIER_TAIL_COLON_RE = re.compile(r"^-?\d+(?:\.\d+)?:[01]:-?\d+$")

# Matches mod/maps/_bz_gauntlet_bridge.gsc weapon family codes (stock + custom + UGX).
_GAUNTLET_WEAPON_CODE_TO_BASE: dict[str, str] = {
    # Custom Base Zombies elemental primaries
    "ac": "bz_acid_sprayer",
    "cr": "bz_cryo_cannon",
    "xb": "bz_multi_crossbow",
    # Stock WaW families
    "pc": "colt",
    "sw": "sw_357",
    "k9": "kar98k",
    "sp": "springfield",
    "t9": "type99_rifle",
    "ks": "kar98k_scoped",
    "mc": "m1carbine",
    "mg": "m1garand",
    "gl": "m1garand_gl",
    "gw": "gewehr43",
    "st": "stg44",
    "th": "thompson",
    "mp": "mp40",
    "t1": "type100_smg",
    "pp": "ppsh",
    "pt": "ptrs41",
    "fl": "m2_flamethrower",
    "db": "doublebarrel",
    "ds": "doublebarrel_sawed_grip",
    "sh": "shotgun",
    "fg": "fg42",
    "m4": "mg42",
    "3c": "30cal",
    "br": "bar",
    "bb": "bar_bipod",
    "pz": "panzerschrek",
    "rg": "ray_gun",
    "tg": "tesla_gun",
    # Extra Kino UGX families
    "ka": "ak74u",
    "kb": "commando",
    "kc": "g36c",
    "kd": "pp19",
    "ke": "skorpion",
}

_SOURCE_PRIORITY: dict[str, int] = {
    "catalog": 0,
    "event": 1,
    "probe": 2,
}


def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else (hi if value > hi else value)


def _safe_int(value: Any) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or not re.fullmatch(r"-?\d+", text):
        return None
    return int(text)


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        num = float(str(value).strip())
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def _parse_xyz(raw: str) -> tuple[float, float, float] | None:
    text = (raw or "").strip()
    if not text:
        return None
    parts = [p for p in re.split(r"[,\s]+", text) if p]
    if len(parts) != 3:
        return None
    vals = [_safe_float(p) for p in parts]
    if any(v is None for v in vals):
        return None
    return (vals[0], vals[1], vals[2])  # type: ignore[return-value]


def _normalize_station_id(raw: str) -> str:
    norm = (raw or "").strip().lower()
    if norm.startswith("station_"):
        norm = norm[len("station_"):]
    return norm


def _normalize_wallbuy_id(raw: str) -> str:
    norm = (raw or "").strip().lower()
    if norm.startswith("wb_"):
        norm = norm[len("wb_"):]
    return norm


def _normalize_barrier_kind(raw: str) -> str:
    norm = (raw or "").strip().lower()
    if norm in ("zombie_door", "zombie_double_door", "door"):
        return "door"
    if norm in ("zombie_debris", "debris"):
        return "debris"
    return norm


def _normalize_barrier_item(kind: str, key: str) -> str:
    return f"{_normalize_barrier_kind(kind)}:{(key or '').strip()}"


def _normalize_item_for_kind(kind: str, item: str) -> str:
    low = (item or "").strip().lower()
    if kind == "station":
        return _normalize_station_id(low)
    if kind == "wallbuy":
        return _normalize_wallbuy_id(low)
    if kind == "stock_wall":
        return catalog.normalize_weapon_base(low)
    if kind == "box":
        return "mystery_box"
    if kind == "barrier":
        if ":" in item:
            bkind, _, bkey = item.partition(":")
            return _normalize_barrier_item(bkind, bkey)
        return low
    return low


def _resolve_map_name(map_name: str) -> str:
    low = (map_name or "").strip().lower()
    return catalog.MAP_NAME_BY_KEY.get(low, low)


# ---------------------------------------------------------------------------
# Interactable & Registry
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Interactable:
    kind: str  # "station" | "wallbuy" | "stock_wall" | "box" | "barrier" | "roguelite"
    item: str
    x: float
    y: float
    z: float
    cost: int | None = None
    is_open: bool = False
    source: str = "probe"  # "probe" | "event" | "catalog"

    @property
    def xy(self) -> tuple[float, float]:
        return (self.x, self.y)

    @property
    def xyz(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "item": self.item,
            "x": self.x,
            "y": self.y,
            "z": self.z,
            "cost": self.cost,
            "is_open": self.is_open,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Interactable:
        return cls(
            kind=str(data["kind"]),
            item=str(data["item"]),
            x=float(data["x"]),
            y=float(data["y"]),
            z=float(data["z"]),
            cost=None if data.get("cost") is None else int(data["cost"]),
            is_open=bool(data.get("is_open", False)),
            source=str(data.get("source", "probe")),
        )


def _split_probe_tokens(raw: str, *, group: str) -> list[str]:
    """Split a probe ``list`` payload into item tokens across ``|``, ``,``, or space delimiters.

    Handles comma-delimited lists even when individual items contain ``x,y,z``
    coordinates (e.g., ``perks/-188,330,24,class/148,594,153`` or
    ``door/178/574/177,607,51/0/1000,debris/167/42/167,42,144/0/1000``).
    """
    text = (raw or "").strip()
    if not text or text in ("-", "none"):
        return []

    if group == "box":
        if "|" in text:
            return [p.strip() for p in text.split("|") if p.strip()]
        return [text]

    if "|" in text:
        pipe_parts = [p.strip() for p in text.split("|") if p.strip()]
        # Distinguish "|" as item separator from "|" as field separator in a single barrier.
        if group != "barriers" or all(("/" in p or "@" in p) for p in pipe_parts):
            return pipe_parts
        # Single or comma-separated pipe-fielded barriers (e.g. "door|178/574|177,607,51|0|1000").
        chunks = [c.strip() for c in text.split(",")]
        merged: list[str] = []
        for chunk in chunks:
            if not chunk:
                continue
            if merged and (
                _NUM_RE.match(chunk)
                or re.match(r"^-?\d+(?:\.\d+)?\|[01]\|-?\d+$", chunk)
            ):
                merged[-1] = f"{merged[-1]},{chunk}"
            else:
                merged.append(chunk)
        return merged

    chunks = [c.strip() for c in text.split(",")]
    merged = []
    for chunk in chunks:
        if not chunk:
            continue
        is_cont = bool(_NUM_RE.match(chunk))
        if not is_cont and group == "barriers":
            is_cont = bool(
                _BARRIER_TAIL_SLASH_RE.match(chunk)
                or _BARRIER_TAIL_COLON_RE.match(chunk)
            )
        if is_cont and merged:
            merged[-1] = f"{merged[-1]},{chunk}"
        else:
            merged.append(chunk)

    # Also support whitespace-separated items when coordinates use commas.
    if len(merged) == 1 and " " in merged[0]:
        ws_parts = merged[0].split()
        if len(ws_parts) > 1 and all(("/" in p or "@" in p) for p in ws_parts):
            return ws_parts
    return merged


def _parse_barrier_token(token: str) -> Interactable | None:
    """Parse a barrier token in ``kind/key/x,y,z/open/cost``, ``kind:key@x,y,z:open:cost``, or pipe form."""
    tok = (token or "").strip()
    if not tok:
        return None

    kind = ""
    key = ""
    coords_raw = ""
    open_raw = ""
    cost_raw = ""

    if "@" in tok:
        left, _, right = tok.partition("@")
        if ":" not in left:
            return None
        kind, _, key = left.partition(":")
        right_parts = right.rsplit(":", 2)
        if len(right_parts) != 3:
            return None
        coords_raw, open_raw, cost_raw = right_parts
    elif "|" in tok:
        parts = tok.split("|")
        if len(parts) < 5:
            return None
        kind = parts[0]
        cost_raw = parts[-1]
        open_raw = parts[-2]
        coords_raw = parts[-3]
        key = "|".join(parts[1:-3])
    else:
        parts = tok.split("/")
        if len(parts) < 5:
            return None
        kind = parts[0]
        cost_raw = parts[-1]
        open_raw = parts[-2]
        coords_raw = parts[-3]
        key = "/".join(parts[1:-3])

    xyz = _parse_xyz(coords_raw)
    if xyz is None or not kind.strip() or not key.strip():
        return None
    cost = _safe_int(cost_raw)
    if cost is not None and cost < 0:
        cost = None
    is_open = open_raw.strip() in ("1", "true", "open")
    item = _normalize_barrier_item(kind, key)
    return Interactable(
        kind="barrier",
        item=item,
        x=xyz[0],
        y=xyz[1],
        z=xyz[2],
        cost=cost,
        is_open=is_open,
        source="probe",
    )


class InteractableRegistry:
    """Runtime registry of discovered stations, wallbuys, stock walls, box, barriers, and roguelite machines."""

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Interactable] = {}
        self._opened_barriers: set[str] = set()

    def _put(self, entry: Interactable, *, preserve_open: bool = False) -> None:
        key = (entry.kind, entry.item)
        existing = self._items.get(key)
        if existing is not None:
            existing_prio = _SOURCE_PRIORITY.get(existing.source, 0)
            new_prio = _SOURCE_PRIORITY.get(entry.source, 0)
            if new_prio < existing_prio:
                return
            if preserve_open and existing.is_open and not entry.is_open:
                entry = replace(entry, is_open=True)
        if entry.kind == "barrier" and entry.is_open:
            self._opened_barriers.add(entry.item)
        elif entry.kind == "barrier" and entry.source == "catalog" and entry.item in self._opened_barriers:
            entry = replace(entry, is_open=True)
        self._items[key] = entry

    def ingest_probe_records(
        self,
        records: Sequence[Mapping[str, str]],
        map_name: str = "",
    ) -> None:
        """Ingest per-group ``probe interactables`` and ``probe wallbuys`` records."""
        del map_name  # Live probe coordinates are map-independent.
        for raw_rec in records:
            rec = raw_rec.fields if hasattr(raw_rec, "fields") else raw_rec
            if not isinstance(rec, Mapping):
                continue
            kind = (rec.get("kind") or "").strip().lower()
            group = (rec.get("group") or "").strip().lower()
            raw_list = rec.get("list") or rec.get("items") or rec.get("data") or ""

            # Existing `probe wallbuys` format: list=id/x y z/face/model
            if kind == "wallbuys" and not group:
                self._ingest_legacy_wallbuys(raw_list)
                continue

            if group == "stations":
                for tok in _split_probe_tokens(raw_list, group="stations"):
                    self._ingest_station_token(tok)
            elif group == "wallbuys":
                for tok in _split_probe_tokens(raw_list, group="wallbuys"):
                    self._ingest_wallbuy_token(tok)
            elif group == "stock_walls":
                for tok in _split_probe_tokens(raw_list, group="stock_walls"):
                    self._ingest_stock_wall_token(tok)
            elif group == "box":
                self._ingest_box_record(rec, raw_list)
            elif group == "barriers":
                for tok in _split_probe_tokens(raw_list, group="barriers"):
                    parsed = _parse_barrier_token(tok)
                    if parsed is not None:
                        self._put(parsed)

    def _ingest_legacy_wallbuys(self, raw_list: str) -> None:
        for tok in _split_probe_tokens(raw_list, group="wallbuys"):
            parts = tok.split("/")
            if len(parts) < 2:
                continue
            item = _normalize_wallbuy_id(parts[0])
            xyz = _parse_xyz(parts[1])
            if not item or xyz is None:
                continue
            self._put(
                Interactable(
                    kind="wallbuy",
                    item=item,
                    x=xyz[0],
                    y=xyz[1],
                    z=xyz[2],
                    cost=catalog.SPECIAL_WALL_COSTS.get(item),
                    source="probe",
                )
            )

    def _ingest_station_token(self, tok: str) -> None:
        if "/" not in tok:
            return
        raw_id, _, coords = tok.partition("/")
        station_id = _normalize_station_id(raw_id)
        xyz = _parse_xyz(coords)
        if not station_id or xyz is None:
            return
        self._put(
            Interactable(
                kind="station",
                item=station_id,
                x=xyz[0],
                y=xyz[1],
                z=xyz[2],
                cost=None,
                source="probe",
            )
        )

    def _ingest_wallbuy_token(self, tok: str) -> None:
        if "/" not in tok:
            return
        parts = tok.split("/")
        item = _normalize_wallbuy_id(parts[0])
        xyz = _parse_xyz(parts[1])
        if not item or xyz is None:
            return
        self._put(
            Interactable(
                kind="wallbuy",
                item=item,
                x=xyz[0],
                y=xyz[1],
                z=xyz[2],
                cost=catalog.SPECIAL_WALL_COSTS.get(item),
                source="probe",
            )
        )

    def _ingest_stock_wall_token(self, tok: str) -> None:
        if "/" not in tok:
            return
        parts = tok.split("/")
        base = catalog.normalize_weapon_base(parts[0])
        xyz = _parse_xyz(parts[1])
        if not base or base == "none" or xyz is None:
            return
        stock_prices = catalog.STOCK_WALL_COSTS.get(base)
        cost = stock_prices[0] if stock_prices is not None else None
        if len(parts) >= 3:
            explicit_cost = _safe_int(parts[2])
            if explicit_cost is not None:
                cost = explicit_cost
        self._put(
            Interactable(
                kind="stock_wall",
                item=base,
                x=xyz[0],
                y=xyz[1],
                z=xyz[2],
                cost=cost,
                source="probe",
            )
        )

    def _ingest_box_record(self, rec: Mapping[str, str], raw_list: str) -> None:
        if all(k in rec for k in ("x", "y", "z")):
            xyz = _parse_xyz(f"{rec['x']},{rec['y']},{rec['z']}")
            if xyz is not None:
                self._put(
                    Interactable(
                        kind="box",
                        item="mystery_box",
                        x=xyz[0],
                        y=xyz[1],
                        z=xyz[2],
                        cost=catalog.MYSTERY_BOX_COST,
                        source="probe",
                    )
                )
                return
        if "origin" in rec:
            xyz = _parse_xyz(rec["origin"])
            if xyz is not None:
                self._put(
                    Interactable(
                        kind="box",
                        item="mystery_box",
                        x=xyz[0],
                        y=xyz[1],
                        z=xyz[2],
                        cost=catalog.MYSTERY_BOX_COST,
                        source="probe",
                    )
                )
                return
        for tok in _split_probe_tokens(raw_list, group="box"):
            coords = tok.split("/", 1)[1] if "/" in tok else tok
            xyz = _parse_xyz(coords)
            if xyz is not None:
                self._put(
                    Interactable(
                        kind="box",
                        item="mystery_box",
                        x=xyz[0],
                        y=xyz[1],
                        z=xyz[2],
                        cost=catalog.MYSTERY_BOX_COST,
                        source="probe",
                    )
                )

    def ingest_roguelite_machine(self, perk: str, x: float, y: float, z: float) -> Interactable:
        item = (perk or "").strip().lower()
        cost = catalog.STANDARD_PERK_COSTS.get(item)
        if cost is None:
            cost = catalog.APEX_PERK_COSTS.get(item)
        entry = Interactable(
            kind="roguelite",
            item=item,
            x=float(x),
            y=float(y),
            z=float(z),
            cost=cost,
            source="event",
        )
        self._put(entry)
        return entry

    def mark_barrier_open(self, kind: str, key: str) -> Interactable | None:
        canonical = _normalize_barrier_item(kind, key)
        self._opened_barriers.add(canonical)
        existing = self._items.get(("barrier", canonical))
        if existing is None:
            # Fallback match by barrier key in case kind alias differed.
            norm_key = (key or "").strip()
            for (ekind, eitem), entry in self._items.items():
                if ekind == "barrier" and eitem.partition(":")[2] == norm_key:
                    existing = entry
                    canonical = eitem
                    self._opened_barriers.add(canonical)
                    break
        if existing is None:
            return None
        updated = replace(existing, is_open=True)
        self._items[("barrier", canonical)] = updated
        return updated

    def seed_fallback_from_catalog(self, map_name: str) -> None:
        """Seed catalog coordinates with ``source='catalog'`` only where no live probe/event exists."""
        resolved = _resolve_map_name(map_name)
        for station_id, (x, y, z) in catalog.MAP_STATIONS.get(resolved, {}).items():
            self._put(
                Interactable(
                    kind="station",
                    item=_normalize_station_id(station_id),
                    x=float(x),
                    y=float(y),
                    z=float(z),
                    cost=None,
                    source="catalog",
                )
            )
        for raw_item, (x, y, z) in catalog.MAP_WALLBUYS.get(resolved, {}).items():
            if raw_item == "mystery_box":
                self._put(
                    Interactable(
                        kind="box",
                        item="mystery_box",
                        x=float(x),
                        y=float(y),
                        z=float(z),
                        cost=catalog.MYSTERY_BOX_COST,
                        source="catalog",
                    )
                )
            elif raw_item in catalog.SPECIAL_WALL_COSTS:
                self._put(
                    Interactable(
                        kind="wallbuy",
                        item=raw_item,
                        x=float(x),
                        y=float(y),
                        z=float(z),
                        cost=catalog.SPECIAL_WALL_COSTS[raw_item],
                        source="catalog",
                    )
                )
            else:
                base = catalog.normalize_weapon_base(raw_item)
                stock_prices = catalog.STOCK_WALL_COSTS.get(base)
                cost = stock_prices[0] if stock_prices is not None else None
                self._put(
                    Interactable(
                        kind="stock_wall",
                        item=base,
                        x=float(x),
                        y=float(y),
                        z=float(z),
                        cost=cost,
                        source="catalog",
                    )
                )
        if resolved == "nazi_zombie_prototype":
            for bkind, bkey, (x, y, z), bcost in catalog.NACHT_BARRIERS.values():
                item = _normalize_barrier_item(bkind, bkey)
                self._put(
                    Interactable(
                        kind="barrier",
                        item=item,
                        x=float(x),
                        y=float(y),
                        z=float(z),
                        cost=bcost,
                        is_open=item in self._opened_barriers,
                        source="catalog",
                    )
                )

    def find(
        self,
        kind: str,
        item: str | None = None,
        *,
        only_closed: bool = False,
    ) -> list[Interactable]:
        target_item = _normalize_item_for_kind(kind, item) if item is not None else None
        out: list[Interactable] = []
        for entry in self._items.values():
            if entry.kind != kind:
                continue
            if target_item is not None and entry.item != target_item:
                continue
            if only_closed and entry.is_open:
                continue
            out.append(entry)
        out.sort(key=lambda e: (e.kind, e.item))
        return out

    def get(self, kind: str, item: str) -> Interactable | None:
        norm_item = _normalize_item_for_kind(kind, item)
        return self._items.get((kind, norm_item))

    def nearest(
        self,
        kind: str,
        eye: tuple[float, float, float],
        *,
        item: str | None = None,
        same_floor_tol: float | None = 90.0,
        only_closed: bool = False,
    ) -> Interactable | None:
        candidates = self.find(kind, item=item, only_closed=only_closed)
        if not candidates:
            return None
        ex, ey, ez = float(eye[0]), float(eye[1]), float(eye[2])
        if same_floor_tol is not None:
            candidates = [c for c in candidates if abs(c.z - ez) <= same_floor_tol]
            if not candidates:
                return None
            return min(candidates, key=lambda c: math.hypot(c.x - ex, c.y - ey))
        return min(candidates, key=lambda c: math.dist(c.xyz, (ex, ey, ez)))

    def all_items(self) -> list[Interactable]:
        return sorted(self._items.values(), key=lambda e: (e.kind, e.item))

    def snapshot(self) -> dict[str, Any]:
        return {
            "items": [e.to_dict() for e in self.all_items()],
            "opened_barriers": sorted(self._opened_barriers),
        }

    @classmethod
    def from_snapshot(cls, data: Mapping[str, Any]) -> InteractableRegistry:
        reg = cls()
        for b in data.get("opened_barriers", ()):
            reg._opened_barriers.add(str(b))
        for raw in data.get("items", ()):
            entry = Interactable.from_dict(raw)
            reg._items[(entry.kind, entry.item)] = entry
        return reg


# ---------------------------------------------------------------------------
# SpatialMap (Wall Scans, Visited Floor, and Blocked/Stalled Edges)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WallScan:
    x: float
    y: float
    z: float
    floor_z: float
    dists: tuple[float, ...]
    engine_ms: int = 0
    drops: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if self.drops and len(self.drops) != NUM_WALL_RAYS:
            raise ValueError(f"Expected {NUM_WALL_RAYS} ground probes, got {len(self.drops)}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "x": self.x,
            "y": self.y,
            "z": self.z,
            "floor_z": self.floor_z,
            "dists": list(self.dists),
            **({"drops": list(self.drops)} if self.drops else {}),
            "engine_ms": self.engine_ms,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> WallScan:
        dists = tuple(_clamp(float(d), 0.0, MAX_RAY_DIST) for d in data["dists"])
        if len(dists) != NUM_WALL_RAYS:
            raise ValueError(f"Expected {NUM_WALL_RAYS} wall distances, got {len(dists)}")
        return cls(
            x=float(data["x"]),
            y=float(data["y"]),
            z=float(data["z"]),
            floor_z=float(data["floor_z"]),
            dists=dists,
            drops=tuple(float(d) for d in data.get("drops", ())),
            engine_ms=int(data.get("engine_ms", 0)),
        )


@dataclass(frozen=True)
class StallEdge:
    x: float
    y: float
    z: float
    heading_rad: float
    engine_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "x": self.x,
            "y": self.y,
            "z": self.z,
            "heading_rad": self.heading_rad,
            "engine_ms": self.engine_ms,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> StallEdge:
        return cls(
            x=float(data["x"]),
            y=float(data["y"]),
            z=float(data["z"]),
            heading_rad=float(data["heading_rad"]),
            engine_ms=int(data["engine_ms"]),
        )


class SpatialMap:
    """Online 3D spatial memory built solely from ``probe walls``, positions, and movement stalls."""

    def __init__(
        self,
        *,
        cell_xy: float = 96.0,
        cell_z: float = 96.0,
        visit_xy: float = 64.0,
        visit_z: float = 80.0,
        max_stalls: int = 64,
        stall_ttl_ms: int = 8000,
    ) -> None:
        self.cell_xy = float(cell_xy)
        self.cell_z = float(cell_z)
        self.visit_xy = float(visit_xy)
        self.visit_z = float(visit_z)
        self.max_stalls = int(max_stalls)
        self.stall_ttl_ms = int(stall_ttl_ms)
        self._scans: dict[tuple[int, int, int], WallScan] = {}
        self._visited: set[tuple[int, int, int]] = set()
        self._stalls: list[StallEdge] = []

    def _scan_cell(self, x: float, y: float, z: float) -> tuple[int, int, int]:
        return (round(x / self.cell_xy), round(y / self.cell_xy), round(z / self.cell_z))

    def _visit_cell(self, x: float, y: float, z: float) -> tuple[int, int, int]:
        return (round(x / self.visit_xy), round(y / self.visit_xy), round(z / self.visit_z))

    @property
    def scan_count(self) -> int:
        return len(self._scans)

    @property
    def visited_count(self) -> int:
        return len(self._visited)

    @property
    def stall_count(self) -> int:
        return len(self._stalls)

    def record_wall_scan(
        self,
        x: float,
        y: float,
        z: float,
        floor_z: float,
        dists_16: Sequence[float],
        engine_ms: int = 0,
        drops: tuple[float, ...] = (),
    ) -> WallScan:
        if len(dists_16) != NUM_WALL_RAYS:
            raise ValueError(f"Expected {NUM_WALL_RAYS} distances, got {len(dists_16)}")
        dists = tuple(_clamp(float(d), 0.0, MAX_RAY_DIST) for d in dists_16)
        scan = WallScan(
            x=float(x),
            y=float(y),
            z=float(z),
            floor_z=float(floor_z),
            dists=dists,
            drops=drops,
            engine_ms=int(engine_ms),
        )
        self._scans[self._scan_cell(scan.x, scan.y, scan.z)] = scan
        return scan

    def ingest_wall_probe(self, fields: Mapping[str, str], engine_ms: int = 0) -> bool:
        """Parse a ``BZT|PROBE|kind=walls`` field dict into the scan cache."""
        x = _safe_float(fields.get("x"))
        y = _safe_float(fields.get("y"))
        floor_z = _safe_float(fields.get("floor"))
        walls_raw = (fields.get("walls") or "").strip()
        if x is None or y is None or floor_z is None or not walls_raw:
            return False
        parts = [p.strip() for p in walls_raw.split(",") if p.strip()]
        if len(parts) != NUM_WALL_RAYS:
            return False
        dists: list[float] = []
        for p in parts:
            val = _safe_float(p)
            if val is None:
                return False
            dists.append(val)
        z = _safe_float(fields.get("z"))
        if z is None:
            z = floor_z + 50.0
        ts = engine_ms if engine_ms else (_safe_int(fields.get("t")) or 0)
        # Older test packages provide only the horizontal rays.
        raw = (fields.get("drops") or "").split(",")
        drops = tuple(_safe_float(v) or 0.0 for v in raw) if len(raw) == NUM_WALL_RAYS else ()
        self.record_wall_scan(x, y, z, floor_z, dists, engine_ms=ts, drops=drops)
        return True

    def needs_wall_scan(self, eye: tuple[float, float, float]) -> bool:
        """True if no cached scan exists within ~85u XY and 75u Z of ``eye``."""
        ex, ey, ez = float(eye[0]), float(eye[1]), float(eye[2])
        cx, cy, cz = self._scan_cell(ex, ey, ez)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    scan = self._scans.get((cx + dx, cy + dy, cz + dz))
                    if scan is None:
                        continue
                    same_z = abs(scan.z - ez) <= 75.0 or abs((scan.floor_z + 50.0) - ez) <= 75.0
                    if same_z and math.hypot(scan.x - ex, scan.y - ey) <= 85.0:
                        return False
        return True

    def record_position(self, eye: tuple[float, float, float]) -> None:
        self._visited.add(self._visit_cell(float(eye[0]), float(eye[1]), float(eye[2])))

    def is_visited(self, x: float, y: float, z: float) -> bool:
        return self._visit_cell(float(x), float(y), float(z)) in self._visited

    def record_stall(
        self,
        eye: tuple[float, float, float],
        heading_rad: float,
        engine_ms: int,
    ) -> None:
        self._stalls.append(
            StallEdge(
                x=float(eye[0]),
                y=float(eye[1]),
                z=float(eye[2]),
                heading_rad=float(heading_rad),
                engine_ms=int(engine_ms),
            )
        )
        if len(self._stalls) > self.max_stalls:
            del self._stalls[: len(self._stalls) - self.max_stalls]

    def invalidate_near(self, x: float, y: float, z: float, radius: float = 240.0) -> int:
        """Clear cached wall scans and blocked edges near a newly opened barrier."""
        px, py, pz = float(x), float(y), float(z)
        rad = float(radius)
        removed = 0
        drop_keys = [
            key
            for key, scan in self._scans.items()
            if (
                math.dist((scan.x, scan.y, scan.z), (px, py, pz)) <= rad
                or math.dist((scan.x, scan.y, scan.floor_z), (px, py, pz)) <= rad
            )
        ]
        for key in drop_keys:
            del self._scans[key]
            removed += 1
        kept_stalls: list[StallEdge] = []
        for stall in self._stalls:
            if math.dist((stall.x, stall.y, stall.z), (px, py, pz)) <= rad:
                removed += 1
            else:
                kept_stalls.append(stall)
        self._stalls = kept_stalls
        return removed

    def _nearest_scan(self, eye: tuple[float, float, float]) -> WallScan | None:
        ex, ey, ez = float(eye[0]), float(eye[1]), float(eye[2])
        cx, cy, cz = self._scan_cell(ex, ey, ez)
        best: WallScan | None = None
        best_dist = 180.0
        # 180u / 96u < 2, so +/-2 cells in XY and +/-1 in Z covers the full 180u search window.
        for dx in (-2, -1, 0, 1, 2):
            for dy in (-2, -1, 0, 1, 2):
                for dz in (-1, 0, 1):
                    scan = self._scans.get((cx + dx, cy + dy, cz + dz))
                    if scan is None:
                        continue
                    same_floor = abs(scan.z - ez) <= 85.0 or abs((scan.floor_z + 50.0) - ez) <= 85.0
                    if not same_floor:
                        continue
                    xy_dist = math.hypot(scan.x - ex, scan.y - ey)
                    if xy_dist > 180.0:
                        continue
                    if best is None or xy_dist < best_dist - 1e-6 or (
                        abs(xy_dist - best_dist) <= 1e-6 and scan.engine_ms > best.engine_ms
                    ):
                        best = scan
                        best_dist = xy_dist
        return best

    def descent_heading(
        self,
        eye: tuple[float, float, float],
        destination: tuple[float, float, float],
        targets: Sequence[Any],
        engine_ms: int,
    ) -> float | None:
        """A clear step down towards a lower destination, in world degrees.

        Match the 128-unit ground probes against the desired eye height.
        A drop is only a candidate, so reject recently blocked approaches.
        """
        scan = self._nearest_scan(eye)
        if not scan or not scan.drops or math.dist(eye[:2], (scan.x, scan.y)) > 100:
            return None
        choices = []
        for i, drop in enumerate(scan.drops):
            if not 48 <= drop <= 112 or scan.dists[i] < 128:
                continue
            if abs(scan.floor_z - drop + 60 - destination[2]) > 36:
                continue
            angle = math.radians(i * RAY_STEP_DEG)
            point = (scan.x + 128 * math.cos(angle), scan.y + 128 * math.sin(angle))
            remaining = math.dist(point, destination[:2])
            if remaining >= math.dist(eye[:2], destination[:2]) or math.dist(point, eye[:2]) < 18:
                continue
            if any(math.dist(point, t.position[:2]) < 150 for t in targets):
                continue
            bearing = math.atan2(point[1] - eye[1], point[0] - eye[0])
            if self.stall_penalty(eye, bearing, engine_ms) == 0:
                choices.append((remaining, math.degrees(bearing)))
        return min(choices)[1] if choices else None

    def ray_clearance(self, eye: tuple[float, float, float], heading_rad: float) -> float | None:
        """Estimate wall clearance along ``heading_rad`` from the nearest same-floor scan."""
        scan = self._nearest_scan(eye)
        if scan is None:
            return None
        deg = math.degrees(heading_rad) % 360.0
        idx_f = deg / RAY_STEP_DEG
        i0 = int(math.floor(idx_f)) % NUM_WALL_RAYS
        i1 = (i0 + 1) % NUM_WALL_RAYS
        frac = idx_f - math.floor(idx_f)
        base_dist = scan.dists[i0] * (1.0 - frac) + scan.dists[i1] * frac

        # Adjust modestly for player offset from the scan origin along the ray direction:
        # moving toward the wall reduces clearance 1:1; moving away increases it conservatively.
        ux, uy = math.cos(heading_rad), math.sin(heading_rad)
        proj = (float(eye[0]) - scan.x) * ux + (float(eye[1]) - scan.y) * uy
        delta = proj if proj >= 0.0 else proj * 0.6
        return _clamp(base_dist - delta, 0.0, MAX_RAY_DIST)

    def sector_openness(self, eye: tuple[float, float, float], heading_rad: float) -> float:
        """Average normalized clearance (0.0..1.0) across a +/-45 deg sector around ``heading_rad``."""
        samples: list[float] = []
        for offset in SECTOR_OFFSETS_RAD:
            dist = self.ray_clearance(eye, heading_rad + offset)
            if dist is None:
                return 0.5
            samples.append(dist / MAX_RAY_DIST)
        return sum(samples) / len(samples)

    def stall_penalty(
        self,
        eye: tuple[float, float, float],
        heading_rad: float,
        engine_ms: int,
    ) -> float:
        """Smooth penalty >= 0 near a recently recorded stall aligned with ``heading_rad``."""
        ex, ey, ez = float(eye[0]), float(eye[1]), float(eye[2])
        now = int(engine_ms)
        total = 0.0
        recent_window = min(2000.0, float(self.stall_ttl_ms))
        tail_window = max(1.0, float(self.stall_ttl_ms) - recent_window)
        for stall in self._stalls:
            age = now - stall.engine_ms
            if age < 0 or age >= self.stall_ttl_ms:
                continue
            if abs(ez - stall.z) >= 75.0:
                continue
            xy_dist = math.hypot(ex - stall.x, ey - stall.y)
            if xy_dist >= 80.0:
                continue
            align = math.cos(heading_rad - stall.heading_rad)
            if align <= 0.35:
                continue
            spatial_w = 1.0 - (xy_dist / 80.0)
            dir_w = (align - 0.35) / 0.65
            if age <= recent_window:
                time_w = 1.0
            else:
                time_w = max(0.0, 1.0 - (age - recent_window) / tail_window)
            total += 160.0 * spatial_w * dir_w * time_w
        return min(total, 400.0)

    def snapshot(self) -> dict[str, Any]:
        scans = sorted(
            self._scans.values(),
            key=lambda s: (s.x, s.y, s.z, s.engine_ms),
        )
        return {
            "cell_xy": self.cell_xy,
            "cell_z": self.cell_z,
            "visit_xy": self.visit_xy,
            "visit_z": self.visit_z,
            "max_stalls": self.max_stalls,
            "stall_ttl_ms": self.stall_ttl_ms,
            "scans": [s.to_dict() for s in scans],
            "visited": [list(cell) for cell in sorted(self._visited)],
            "stalls": [s.to_dict() for s in self._stalls],
        }

    @classmethod
    def from_snapshot(cls, data: Mapping[str, Any]) -> SpatialMap:
        spatial = cls(
            cell_xy=float(data.get("cell_xy", 96.0)),
            cell_z=float(data.get("cell_z", 96.0)),
            visit_xy=float(data.get("visit_xy", 64.0)),
            visit_z=float(data.get("visit_z", 80.0)),
            max_stalls=int(data.get("max_stalls", 64)),
            stall_ttl_ms=int(data.get("stall_ttl_ms", 8000)),
        )
        for raw_scan in data.get("scans", ()):
            scan = WallScan.from_dict(raw_scan)
            spatial._scans[spatial._scan_cell(scan.x, scan.y, scan.z)] = scan
        for raw_cell in data.get("visited", ()):
            spatial._visited.add((int(raw_cell[0]), int(raw_cell[1]), int(raw_cell[2])))
        for raw_stall in data.get("stalls", ()):
            spatial._stalls.append(StallEdge.from_dict(raw_stall))
        if len(spatial._stalls) > spatial.max_stalls:
            spatial._stalls = spatial._stalls[-spatial.max_stalls :]
        return spatial


# ---------------------------------------------------------------------------
# Unified Timestamped WorldState
# ---------------------------------------------------------------------------


def _event_matches(event: Any, family: str, event_type: str, **expected: str) -> bool:
    matcher = getattr(event, "matches", None)
    if callable(matcher):
        return bool(matcher(family, event_type, **expected))
    if getattr(event, "family", None) != family or getattr(event, "event_type", None) != event_type:
        return False
    fields = getattr(event, "fields", {})
    return all(fields.get(k) == str(v) for k, v in expected.items())


def _parse_restored_perk_field(raw: str | None) -> tuple[int, list[str]]:
    """Parse ``t1``/``t2``/``apex`` in ``GAUNTLET_BZ_RESTORED``.

    The live GSC bridge logs integer counts (e.g., ``t1=2``); if a CSV of perk
    IDs is ever logged, parse those IDs honestly as well.
    """
    text = (raw or "").strip()
    if not text or text in ("none", "-"):
        return (0, [])
    count = _safe_int(text)
    if count is not None:
        return (max(0, count), [])
    names = [tok.strip().lower() for tok in text.split(",") if tok.strip() and tok.strip().lower() not in ("none", "-")]
    return (len(names), names)


@dataclass
class WorldState:
    """Unified per-stage state synchronized from telemetry events, probes, and samples."""

    map_name: str = ""
    round_number: int = 0
    balance: int = 0
    price_pct: int = 100
    perks: set[str] = field(default_factory=set)
    perks_t2: set[str] = field(default_factory=set)
    apex_perks: set[str] = field(default_factory=set)
    active_class: str | None = None
    melee_slot: str = "knife"
    has_portal_grenade: bool = False
    companions_hired: int = 0
    companion_upgrades: int = 0
    pap_weapons: set[str] = field(default_factory=set)
    double_pap_weapons: set[str] = field(default_factory=set)
    has_pap_cluster: bool = False
    requisitions: set[str] = field(default_factory=set)
    insurance_used: bool = False
    open_barriers: set[str] = field(default_factory=set)
    spatial: SpatialMap = field(default_factory=SpatialMap)
    interactables: InteractableRegistry = field(default_factory=InteractableRegistry)
    sample: Any = None
    reloading: bool = False
    score_index: int = 0
    # Honest restored metadata from GAUNTLET_BZ_RESTORED (counts + encoded loadout/gear)
    restored_t1_count: int = 0
    restored_t2_count: int = 0
    restored_apex_count: int = 0
    restored_weapons_count: int = 0
    restored_dpap_count: int = 0
    restored_gear: dict[str, int] = field(default_factory=dict)
    restored_weapons: dict[str, int] = field(default_factory=dict)

    def update_sample(self, sample: Any, *, reloading: bool | None = None) -> None:
        self.sample = sample
        if reloading is not None:
            self.reloading = bool(reloading)
        if sample is not None and getattr(sample, "eye", None) is not None:
            self.spatial.record_position(sample.eye)

    def has_perk_bottles(self) -> bool:
        """Maps where bz_get_perk_bottle holds UI purchases until PERK_DRINK."""
        return _resolve_map_name(self.map_name) in ("nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory")

    def _current_weapon_base(self, fields: Mapping[str, str]) -> str:
        raw = fields.get("weapon") or (getattr(self.sample, "weapon", "") if self.sample is not None else "")
        base = catalog.normalize_weapon_base(raw)
        return "" if base == "none" else base

    def _same_map_or_unspecified(self, fields: Mapping[str, str]) -> bool:
        ev_map = (fields.get("map") or "").strip().lower()
        if not ev_map or not self.map_name:
            return True
        return _resolve_map_name(ev_map) == _resolve_map_name(self.map_name)

    def sync_from_events(
        self,
        events: Sequence[Any],
        start_index: int = 0,
        *,
        stage_cursor: int = 0,
        map_cursor: int = 0,
    ) -> int:
        """Incrementally apply all relevant telemetry events from ``events[start_index:]``.

        Events with ``event.offset < max(stage_cursor, map_cursor)`` are skipped so
        previous stages/maps never bleed into the current stage state. Returns the
        new event list index (also stored in ``self.score_index``).
        """
        min_offset = max(int(stage_cursor), int(map_cursor))
        idx = max(0, int(start_index))
        for event in events[idx:]:
            if getattr(event, "offset", 0) < min_offset:
                continue
            fields = getattr(event, "fields", {})

            if _event_matches(event, "GAUNTLET_EVENT", "POINTS_APPLIED"):
                pts = _safe_int(fields.get("points"))
                if pts is not None:
                    self.balance = pts
                ev_map = (fields.get("map") or "").strip()
                if ev_map and not self.map_name:
                    self.map_name = ev_map
                start_round = _safe_int(fields.get("start_round"))
                if start_round is not None and self.round_number == 0:
                    self.round_number = start_round

            elif _event_matches(event, "GAUNTLET_EVENT", "PERKS_RESTORED"):
                raw_perks = (fields.get("perks") or "").strip()
                if raw_perks and raw_perks.lower() not in ("none", "-"):
                    for tok in raw_perks.split(","):
                        low = tok.strip().lower()
                        if not low:
                            continue
                        mapped = catalog.STOCK_SPECIALTY_TO_PERK.get(low, low)
                        if mapped in catalog.STANDARD_PERK_COSTS:
                            self.perks.add(mapped)

            elif _event_matches(event, "BZ_EVENT", "GAUNTLET_BZ_RESTORED"):
                self._apply_bz_restored(fields)

            elif _event_matches(event, "BZ_EVENT", "PERK_APPLIED"):
                # The bridge summary reports counts. The preceding individual
                # applications identify restored custom perks and upgrades.
                perk = fields.get("perk")
                tier = fields.get("tier")
                if tier in ("1", "2") and perk in catalog.STANDARD_PERK_COSTS:
                    self.perks.add(perk)
                    if tier == "2":
                        self.perks_t2.add(perk)
                elif tier == "apex" and perk in catalog.APEX_PERK_COSTS:
                    self.apex_perks.add(perk)

            elif _event_matches(event, "BZ_EVENT", "PERK_DOWN_RESET"):
                self.perks.clear()
                self.perks_t2.clear()
                if fields.get("insured") not in ("1", "true"):
                    self.apex_perks.clear()

            elif _event_matches(event, "GAUNTLET_EVENT", "ROGUELITE_MACHINE"):
                if self._same_map_or_unspecified(fields):
                    perk = (fields.get("perk") or "").strip().lower()
                    x = _safe_float(fields.get("x"))
                    y = _safe_float(fields.get("y"))
                    z = _safe_float(fields.get("z"))
                    if perk and x is not None and y is not None and z is not None:
                        self.interactables.ingest_roguelite_machine(perk, x, y, z)

            elif _event_matches(event, "GAUNTLET_EVENT", "DIRECTIVE"):
                ids_raw = ",".join(
                    part for part in (fields.get("ids", ""), fields.get("id", "")) if part
                )
                tokens = {t.strip().lower() for t in ids_raw.split(",") if t.strip()}
                self.price_pct = 75 if "bargain_bin" in tokens else 100

            elif _event_matches(event, "GAUNTLET_EVENT", "WORLD_STATE_CAPTURE"):
                self._apply_world_state_capture(fields)

            elif _event_matches(event, "BZ_EVENT", "WALLBUY_PURCHASE"):
                score = _safe_int(fields.get("score"))
                if score is not None:
                    self.balance = score
                if fields.get("status") == "ok":
                    item = _normalize_wallbuy_id(fields.get("item", ""))
                    if item in ("equip_bowie", "bowie"):
                        self.melee_slot = "bowie"
                    elif item == "war_club":
                        self.melee_slot = "war_club"
                    elif item in ("blade_boomerang", "boomerang"):
                        self.melee_slot = "boomerang"
                    elif item == "portal_grenade":
                        self.has_portal_grenade = True
                    elif item == "pap_cluster":
                        self.has_pap_cluster = True

            elif (_event_matches(event, "GAUNTLET_EVENT", "ROGUELITE_BUY")
                  or _event_matches(event, "GAUNTLET_EVENT", "PERK_DRINK")):
                score = _safe_int(fields.get("score"))
                if score is not None:
                    self.balance = score
                if (fields.get("result") in ("applied", "stage_clear")
                        or (fields.get("status") == "ok" and not self.has_perk_bottles())):
                    perk = fields.get("perk", "")
                    default = "apex" if perk in catalog.APEX_PERK_COSTS else "perk"
                    self._grant_perk(fields.get("category", default), perk)

            elif _event_matches(event, "BZ_EVENT", "STATION_PURCHASE"):
                self._apply_station_purchase(fields)

            elif (_event_matches(event, "BZ_EVENT", "STATION_OPEN")
                  or _event_matches(event, "GAUNTLET_EVENT", "BOUNTY_PAID")
                  or _event_matches(event, "BZT", "COMBAT_SCORE")):
                score = _safe_int(fields.get("score"))
                if score is not None:
                    self.balance = score

            elif _event_matches(event, "BZ_EVENT", "ROUND_START"):
                rnd = _safe_int(fields.get("round"))
                if rnd is not None:
                    self.round_number = rnd

        self.score_index = len(events)
        return self.score_index

    def _apply_bz_restored(self, fields: Mapping[str, str]) -> None:
        ev_map = (fields.get("map") or "").strip()
        if ev_map and not self.map_name:
            self.map_name = ev_map

        cls_val = (fields.get("class") or "").strip().lower()
        if cls_val and cls_val not in ("none", "-"):
            self.active_class = cls_val

        melee_val = (fields.get("melee_slot") or "").strip().lower()
        if melee_val and melee_val not in ("none", "-"):
            self.melee_slot = melee_val
        elif fields.get("war_club") == "1" and self.melee_slot == "knife":
            self.melee_slot = "war_club"

        brawler_tier = _safe_int(fields.get("brawler"))
        if brawler_tier is not None:
            if brawler_tier >= 1:
                self.perks.add("brawler")
            if brawler_tier >= 2:
                self.perks_t2.add("brawler")

        t1_cnt, t1_names = _parse_restored_perk_field(fields.get("t1"))
        self.restored_t1_count = t1_cnt
        for name in t1_names:
            if name in catalog.STANDARD_PERK_COSTS:
                self.perks.add(name)

        t2_cnt, t2_names = _parse_restored_perk_field(fields.get("t2"))
        self.restored_t2_count = t2_cnt
        for name in t2_names:
            if name in catalog.STANDARD_PERK_COSTS:
                self.perks.add(name)
                self.perks_t2.add(name)

        apex_cnt, apex_names = _parse_restored_perk_field(fields.get("apex"))
        self.restored_apex_count = apex_cnt
        for name in apex_names:
            if name in catalog.APEX_PERK_COSTS:
                self.apex_perks.add(name)

        gear_raw = (fields.get("gear") or "").strip()
        if gear_raw and gear_raw.lower() not in ("none", "-"):
            for tok in gear_raw.split(","):
                code, sep, count_raw = tok.strip().partition(":")
                code = code.lower()
                if not code:
                    continue
                cnt = _safe_int(count_raw) if sep else 1
                self.restored_gear[code] = 0 if cnt is None else cnt
                if code == "cl":
                    self.has_pap_cluster = True
                elif code == "pg":
                    self.has_portal_grenade = True

        weapons_raw = (fields.get("weapons") or "").strip()
        if weapons_raw and weapons_raw.lower() not in ("none", "-"):
            for tok in weapons_raw.split(","):
                raw_code, sep, tier_raw = tok.strip().partition(":")
                raw_code = raw_code.lower()
                if not raw_code:
                    continue
                tier = _safe_int(tier_raw) if sep else 0
                if tier is None:
                    tier = 0
                base = _GAUNTLET_WEAPON_CODE_TO_BASE.get(raw_code)
                if base is None:
                    base = catalog.normalize_weapon_base(raw_code)
                if not base or base == "none":
                    continue
                self.restored_weapons[base] = tier
                if tier >= 1:
                    self.pap_weapons.add(base)
                if tier >= 2:
                    self.double_pap_weapons.add(base)

        bz_weapons = _safe_int(fields.get("bz_weapons"))
        if bz_weapons is not None:
            self.restored_weapons_count = bz_weapons
        bz_dpap = _safe_int(fields.get("bz_dpap"))
        if bz_dpap is not None:
            self.restored_dpap_count = bz_dpap

    def _apply_world_state_capture(self, fields: Mapping[str, str]) -> None:
        if not self._same_map_or_unspecified(fields):
            return
        kind = (fields.get("kind") or "").strip()
        key = (fields.get("key") or "").strip()
        if not kind or not key:
            return
        canonical = _normalize_barrier_item(kind, key)
        existing = self.interactables.get("barrier", canonical)
        was_open = canonical in self.open_barriers or (existing is not None and existing.is_open)
        self.open_barriers.add(canonical)
        updated = self.interactables.mark_barrier_open(kind, key)
        target = updated or existing
        if target is not None:
            self.spatial.invalidate_near(target.x, target.y, target.z)

        score = _safe_int(fields.get("score"))
        if score is not None:
            self.balance = score
        elif not was_open and target is not None and target.cost is not None and target.cost > 0:
            self.balance = max(0, self.balance - target.cost)

    def _grant_perk(self, category: str, item: str) -> None:
        if category in ("perk", "perk_t2") and item in catalog.STANDARD_PERK_COSTS:
            self.perks.add(item)
            if category == "perk_t2":
                self.perks_t2.add(item)
        elif category == "apex" and item in catalog.APEX_PERK_COSTS:
            self.apex_perks.add(item)

    def _apply_station_purchase(self, fields: Mapping[str, str]) -> None:
        score = _safe_int(fields.get("score"))
        if score is not None:
            self.balance = score
        if fields.get("status") != "ok":
            return
        cat = (fields.get("category") or "").strip().lower()
        item = (fields.get("item") or "").strip().lower()
        if cat in ("perk", "perk_t2", "apex"):
            if fields.get("source") != "ui" or not self.has_perk_bottles():
                self._grant_perk(cat, item)
        elif cat == "class" and item:
            self.active_class = item
        elif cat == "pap":
            if item == "pap_cluster":
                self.has_pap_cluster = True
            elif item == "single_pap":
                base = self._current_weapon_base(fields)
                if base:
                    self.pap_weapons.add(base)
            elif item == "double_pap":
                base = self._current_weapon_base(fields)
                if base:
                    self.pap_weapons.add(base)
                    self.double_pap_weapons.add(base)
        elif cat == "companion":
            if item == "hire":
                self.companions_hired += 1
            elif item:
                self.companion_upgrades += 1
        elif cat == "requisition" and item:
            self.requisitions.add(item)
            if item == "apex_insurance":
                self.insurance_used = True

    def snapshot(self) -> dict[str, Any]:
        sample_snap: dict[str, Any] | None = None
        if self.sample is not None:
            sample_snap = {
                "engine_ms": getattr(self.sample, "engine_ms", None),
                "eye": list(self.sample.eye) if getattr(self.sample, "eye", None) is not None else None,
                "yaw": getattr(self.sample, "yaw", None),
                "pitch": getattr(self.sample, "pitch", None),
                "weapon": getattr(self.sample, "weapon", None),
                "clip": getattr(self.sample, "clip", None),
                "stock": getattr(self.sample, "stock", None),
                "target_count": len(getattr(self.sample, "targets", ()) or ()),
            }
        return {
            "map_name": self.map_name,
            "round_number": self.round_number,
            "balance": self.balance,
            "price_pct": self.price_pct,
            "perks": sorted(self.perks),
            "perks_t2": sorted(self.perks_t2),
            "apex_perks": sorted(self.apex_perks),
            "active_class": self.active_class,
            "melee_slot": self.melee_slot,
            "has_portal_grenade": self.has_portal_grenade,
            "companions_hired": self.companions_hired,
            "companion_upgrades": self.companion_upgrades,
            "pap_weapons": sorted(self.pap_weapons),
            "double_pap_weapons": sorted(self.double_pap_weapons),
            "has_pap_cluster": self.has_pap_cluster,
            "requisitions": sorted(self.requisitions),
            "insurance_used": self.insurance_used,
            "open_barriers": sorted(self.open_barriers),
            "reloading": self.reloading,
            "score_index": self.score_index,
            "restored_t1_count": self.restored_t1_count,
            "restored_t2_count": self.restored_t2_count,
            "restored_apex_count": self.restored_apex_count,
            "restored_weapons_count": self.restored_weapons_count,
            "restored_dpap_count": self.restored_dpap_count,
            "restored_gear": dict(sorted(self.restored_gear.items())),
            "restored_weapons": dict(sorted(self.restored_weapons.items())),
            "spatial": self.spatial.snapshot(),
            "interactables": self.interactables.snapshot(),
            "sample": sample_snap,
        }
