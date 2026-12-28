"""Modular combat, shopping, tactical, and coverage behaviors for assisted play.

Covers every weapon family, Standard/Tier-2/Apex perk, Station (Perks, Class
Altar, Squad Station, Pack-a-Punch), custom and stock wall buys, Mystery Box,
Roguelite Perk Machines & Boons, play styles, movement mechanics (sprint, slide,
crouch, jump, War Club landing smash), grenades/tacticals, companion orders,
weapon switching, and v0.30.0 unstuck recovery.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import math
from pathlib import Path
import re
import time

from waw_harness import bridge, capture, menu_rects, playerbot_combat as combat
from waw_harness import playerbot_kite_engine as kite, playerbot_navigate as nav, playerbot_ocr as ocr
from waw_harness.finite_catalog import (
    CLASS_COSTS,
    MYSTERY_BOX_COST,
    MYSTERY_BOX_DISCOUNT_COST,
    PAP_COSTS,
    SPECIAL_WALL_COSTS,
    STOCK_WALL_COSTS,
    StationItemSpec,
    classify_weapon,
    normalize_weapon_base,
)

# Virtual 640x480 rects for ui/scriptmenus/gauntlet_boons.menu.
BOON_NAMES = {"D": "deadeye", "S": "sprinter", "A": "scavenger",
              "H": "survivor", "E": "engineer", "T": "tycoon"}
BOON_BUTTON_RECTS: dict[int, tuple[int, int, int, int]] = {
    1: (124, 196, 392, 38),
    2: (124, 239, 392, 38),
    3: (124, 282, 392, 38),
}

FRAG_KEY = "g"
SWITCH_KEY = "1"
CROUCH_KEY = "c"
JUMP_KEY = "space"
SPRINT_KEY = "Shift_L"


# ---------------------------------------------------------------------------
# Receipt Verification (pure functions)
# ---------------------------------------------------------------------------


def _apply_score_awards(before: int, event, awards=()) -> int | None:
    """Advance ``before`` through contiguous exact COMBAT_SCORE awards prior to ``event``."""
    if event is None:
        return None
    for award in awards:
        if award.offset >= event.offset:
            break
        points = award.fields.get("points", "")
        if (award.epoch != event.epoch or not points.isdecimal()
                or not award.matches("BZT", "COMBAT_SCORE", score=before + int(points))):
            return None
        before += int(points)
    return before


def station_receipt(event, spec: StationItemSpec, before: int, awards=()) -> bool:
    """Verify an exact UI STATION_PURCHASE receipt for any station item."""
    settled = _apply_score_awards(before, event, awards)
    if settled is None:
        return False
    return bool(event.matches(
        "BZ_EVENT", "STATION_PURCHASE",
        menu=spec.menu, source="ui", category=spec.category,
        item=spec.item, status="ok",
        cost=spec.cost, score=settled - spec.cost,
    ))


def wallbuy_receipt(event, item: str, before: int, cost: int, awards=()) -> bool:
    """Verify an exact BZ_EVENT|WALLBUY_PURCHASE receipt."""
    settled = _apply_score_awards(before, event, awards)
    if settled is None:
        return False
    return bool(event.matches(
        "BZ_EVENT", "WALLBUY_PURCHASE",
        wallbuy="wb_" + item, item=item, status="ok",
        cost=cost, score=settled - cost,
    ))


def roguelite_buy_receipt(event, perk: str, before: int, cost: int, awards=()) -> bool:
    """Verify a GAUNTLET_EVENT|ROGUELITE_BUY purchase receipt."""
    settled = _apply_score_awards(before, event, awards)
    if settled is None:
        return False
    return bool(event.matches(
        "GAUNTLET_EVENT", "ROGUELITE_BUY",
        perk=perk, status="ok", cost=cost, score=settled - cost,
    ))


def stock_wall_offer(offer: str, item: str, owned: bool) -> int | None:
    """Parse OCR prompt text for any stock wall buy (initial gun or ammo refill)."""
    if item not in STOCK_WALL_COSTS:
        return None
    gun_cost, ammo_cost = STOCK_WALL_COSTS[item]
    prices = re.findall(r"\d+", offer)
    keywords = {
        "kar98k": ("kar98", "kar", "rifle"),
        "m1carbine": ("carbine", "arbine", "m1car", "tobuym1"),
        "gewehr43": ("gewehr", "g43", "43"),
        "thompson": ("thompson", "hompson", "thrompson"),
        "doublebarrel": ("double", "barrel"),
        "shotgun": ("trench", "shotgun"),
        "doublebarrel_sawed_grip": ("sawed", "double"),
        "bar": ("bar",),
        "stielhandgranate": ("grenade", "frag", "stiel"),
    }.get(item, (item,))
    # Owned stock wall prompts display "Weapon [Cost: X] Ammo [Cost: Y]" without the gun name.
    if owned and "weapon" in offer and "ammo" in offer:
        if str(ammo_cost) in prices:
            return ammo_cost
        half_gun = gun_cost // 2
        if str(half_gun) in prices:
            return half_gun
    if not any(kw in offer for kw in keywords):
        return None
    if owned and "ammo" in offer and str(ammo_cost) in prices:
        return ammo_cost
    if not owned and str(gun_cost) in prices:
        return gun_cost
    if item == "stielhandgranate" and str(gun_cost) in prices:
        return gun_cost
    return None


def barrier_offer(offer: str, cost: int = 1000) -> int | None:
    """Check OCR prompt text for a door or debris purchase of ``cost``."""
    prices = re.findall(r"\d+", offer)
    if str(cost) not in prices:
        return None
    if any(token in offer for token in ("door", "debris", "clear", "open", "jpen", "couch", "stairs")):
        return cost
    return None


def box_offer(offer: str, expected_cost: int, spinning: bool) -> str | None:
    """Classify Mystery Box OCR text as ``'spin'`` or ``'take'``."""
    prices = re.findall(r"\d+", offer)
    if not spinning:
        if ("random" in offer or "weapon" in offer or "box" in offer) and (
            str(expected_cost) in prices or str(MYSTERY_BOX_COST) in prices
        ):
            return "spin"
        return None
    if any(tok in offer for tok in ("trade", "take", "swap", "press", "hold")) and "random" not in offer:
        return "take"
    return None


# ---------------------------------------------------------------------------
# Coverage Tracker
# ---------------------------------------------------------------------------


@dataclass
class CoverageTracker:
    """Tracks every mod system, weapon, perk, style, and situation exercised in a run."""

    weapons_fired: set[str] = field(default_factory=set)
    weapon_families_fired: set[str] = field(default_factory=set)
    melee_weapons_used: set[str] = field(default_factory=set)
    perks_bought: set[str] = field(default_factory=set)
    perk_t2_bought: set[str] = field(default_factory=set)
    apex_perks_bought: set[str] = field(default_factory=set)
    roguelite_perks_bought: set[str] = field(default_factory=set)
    classes_bought: set[str] = field(default_factory=set)
    pap_upgrades_bought: set[str] = field(default_factory=set)
    requisitions_bought: set[str] = field(default_factory=set)
    wallbuys_bought: set[str] = field(default_factory=set)
    barriers_opened: set[str] = field(default_factory=set)
    boons_picked: list[str] = field(default_factory=list)
    styles_used: set[str] = field(default_factory=set)
    goals_used: set[str] = field(default_factory=set)
    maps_visited: set[str] = field(default_factory=set)
    situations: Counter = field(default_factory=Counter)
    tactics: Counter = field(default_factory=Counter)
    companions_hired: int = 0
    companion_upgrades: int = 0
    companion_orders: int = 0
    box_spins: int = 0
    box_takes: int = 0
    weapon_switches: int = 0

    def note_weapon_fired(self, weapon: str) -> None:
        if weapon and weapon != "none":
            self.weapons_fired.add(weapon)
            self.weapon_families_fired.add(classify_weapon(weapon).family)

    def note_station_purchase(self, spec: StationItemSpec) -> None:
        if spec.category == "perk":
            self.perks_bought.add(spec.item)
        elif spec.category == "perk_t2":
            self.perk_t2_bought.add(spec.item)
        elif spec.category == "apex":
            self.apex_perks_bought.add(spec.item)
        elif spec.category == "class":
            self.classes_bought.add(spec.item)
        elif spec.category == "pap":
            self.pap_upgrades_bought.add(spec.item)
        elif spec.category == "companion":
            if spec.item == "hire":
                self.companions_hired += 1
            else:
                self.companion_upgrades += 1
        elif spec.category == "requisition":
            self.requisitions_bought.add(spec.item)

    def summary(self) -> dict:
        return {
            "weapons_fired": sorted(self.weapons_fired),
            "weapon_families_fired": sorted(self.weapon_families_fired),
            "melee_weapons_used": sorted(self.melee_weapons_used),
            "perks_bought": sorted(self.perks_bought),
            "perk_t2_bought": sorted(self.perk_t2_bought),
            "apex_perks_bought": sorted(self.apex_perks_bought),
            "roguelite_perks_bought": sorted(self.roguelite_perks_bought),
            "classes_bought": sorted(self.classes_bought),
            "pap_upgrades_bought": sorted(self.pap_upgrades_bought),
            "requisitions_bought": sorted(self.requisitions_bought),
            "wallbuys_bought": sorted(self.wallbuys_bought),
            "barriers_opened": sorted(self.barriers_opened),
            "boons_picked": list(self.boons_picked),
            "styles_used": sorted(self.styles_used),
            "goals_used": sorted(self.goals_used),
            "maps_visited": sorted(self.maps_visited),
            "companions_hired": self.companions_hired,
            "companion_upgrades": self.companion_upgrades,
            "companion_orders": self.companion_orders,
            "box_spins": self.box_spins,
            "box_takes": self.box_takes,
            "weapon_switches": self.weapon_switches,
            "tactics": dict(self.tactics),
            "situations": dict(self.situations),
        }


# ---------------------------------------------------------------------------
# Unified Station & Boon Shopper
# ---------------------------------------------------------------------------


class StationShopper:
    """Handles verified UI purchases at all four Stations and Roguelite Boon menus."""

    def __init__(self, player, tail, xinput, log_fn, coverage: CoverageTracker,
                 menu_rects_path: Path | None = None):
        self.p = player
        self.tail = tail
        self.x = xinput
        self.log = log_fn
        self.coverage = coverage
        self.menu_rects_path = (
            menu_rects_path or Path(__file__).resolve().parents[2] / "dist/test/menu_rects.json"
        )

    def _station_event(self, cursor: int, name: str, **fields):
        self.p.check()
        return self.tail.first_since(cursor, "BZ_EVENT", name, **fields)

    def _wait_station(self, cursor: int, name: str, timeout_s: float = 1.5, **fields):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            event = self._station_event(cursor, name, **fields)
            if event:
                return event
            time.sleep(0.05)
        return None

    def buy(self, sample, spec: StationItemSpec, *, reserve: int = 0) -> dict | None:
        """Open the station via Use, click ``spec.button``, verify receipt, and close."""
        layout = menu_rects.load_menu_rects(self.menu_rects_path)
        self.p.check()
        cursor = self.tail.cursor()
        opened = self.x.hold_until("f", lambda: self._station_event(cursor, "STATION_OPEN"), max_s=1.6)
        if not opened:
            opened = self._wait_station(cursor, "STATION_OPEN")
        if not opened:
            self.log("station", station=spec.station, item=spec.item, result="no panel", eye=sample.eye)
            return None
        try:
            if not opened.matches(menu=spec.menu, station=spec.station, source="ui"):
                self.log("station", station=spec.station, item=spec.item, result="wrong panel")
                return None
            before = int(opened.fields["score"])
            if before < spec.cost + reserve:
                self.log("station", station=spec.station, item=spec.item, result="shortfall", balance=before)
                return None
            time.sleep(0.55)
            self.p.snap(f"station-{sample.seq}-{spec.station}-{spec.item}")
            if self._station_event(cursor, "STATION_CLOSE"):
                return None
            edge = self.tail.cursor()
            self.x.click_menu_item(layout, self.p.win, spec.menu, spec.button)
            event = self._wait_station(edge, "STATION_PURCHASE", item=spec.item)
            awards = self.tail.events_since(opened.offset + 1, "BZT", "COMBAT_SCORE")
            if not station_receipt(event, spec, before, awards):
                self.log("station", station=spec.station, item=spec.item, result="unconfirmed",
                         receipt=event.fields if event else None)
                return None
            settled_before = int(event.fields["score"]) + spec.cost
            receipt = dict(event.fields, before=settled_before, at_open=before,
                           category=spec.category, station=spec.station)
            self.log("station", station=spec.station, category=spec.category, item=spec.item,
                     result="bought", before=settled_before, after=event.fields["score"])
            time.sleep(0.2)
            self.p.snap(f"receipt-{sample.seq}-{spec.station}-{spec.item}")
            return receipt
        finally:
            if not self._station_event(cursor, "STATION_CLOSE"):
                self.x.press("Escape")
                if not self._wait_station(cursor, "STATION_CLOSE"):
                    raise RuntimeError(f"{spec.station} menu did not close")

    def pick_boon(self, slot: int = 1) -> str | None:
        """Click Boon slot 1..3 during Roguelite Prep and verify GAUNTLET_EVENT|BOON."""
        if slot not in BOON_BUTTON_RECTS:
            raise ValueError(f"invalid boon slot {slot!r}")
        self.p.check()
        # The host emits "offer" before setting the labels and opening the menu.
        # Allow the client to draw it, as in the real-input Boon scenario.
        time.sleep(1.5)
        self.p.check()
        if self.tail.first_since(self.tail.map_cursor(), "GAUNTLET_EVENT", "PREP_PHASE_END"):
            return None
        cursor = self.tail.cursor()
        rx, ry, rw, rh = BOON_BUTTON_RECTS[slot]
        # Map 640x480 virtual center into client window with 4:3 pillarbox transform.
        ox, oy = self.p.win.client_origin
        cw, ch = self.p.win.client_size
        scale = min(cw / 640.0, ch / 480.0)
        pad_x = (cw - 640.0 * scale) / 2.0
        pad_y = (ch - 480.0 * scale) / 2.0
        px = round(ox + pad_x + (rx + rw / 2.0) * scale)
        py = round(oy + pad_y + (ry + rh / 2.0) * scale)
        self.x.click(px, py)
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            self.p.check()
            ev = self.tail.first_since(cursor, "GAUNTLET_EVENT", "BOON", event="picked")
            if ev:
                # The host appends the newly picked card to the owned string.
                boon = BOON_NAMES.get(ev.fields.get("owned", "")[-1:])
                if not boon:
                    break
                self.coverage.boons_picked.append(boon)
                self.coverage.tactics["boon_pick"] += 1
                self.log("boon", slot=slot, boon=boon, result="picked")
                return boon
            time.sleep(0.05)
        self.log("boon", slot=slot, result="unconfirmed")
        return None


# ---------------------------------------------------------------------------
# Custom Wall Buys, Stock Walls, Mystery Box, Barriers, and Roguelite Machines
# ---------------------------------------------------------------------------


class WallAndBoxShopper:
    """Interacts with mod wall buys, stock wall buys, Mystery Box, barriers, and Roguelite machines."""

    def __init__(self, player, ctx, tail, xinput, log_fn, coverage: CoverageTracker):
        self.p = player
        self.ctx = ctx
        self.tail = tail
        self.x = xinput
        self.log = log_fn
        self.coverage = coverage
        self.box_state = "idle"  # idle | spinning
        self.box_ready_at = 0.0
        self.box_expires_at = 0.0

    def _safe_fresh(self, sample, threat_units: float = 235.0):
        fresh = combat.sample_game(self.ctx)
        self.p.check()
        if (not fresh or fresh.epoch != sample.epoch or fresh.generation != sample.generation
                or fresh.weapon_busy or math.dist(fresh.eye, sample.eye) >= 12):
            return None
        if any(math.dist(t.position, fresh.eye) < threat_units for t in fresh.targets):
            return None
        return fresh

    def buy_mod_wallbuy(self, sample, item: str, balance: int, *, cost: int | None = None) -> dict | None:
        """Hold Use at a mod custom wall buy and verify BZ_EVENT|WALLBUY_PURCHASE."""
        price = SPECIAL_WALL_COSTS[item] if cost is None else cost
        if balance < price:
            return None
        if not self._safe_fresh(sample, 235.0):
            return None
        cursor = self.tail.cursor()
        def _bought_wall():
            self.tail.poll()
            return self.tail.first_since(cursor, "BZ_EVENT", "WALLBUY_PURCHASE", item=item)
        ev = self.x.hold_until("f", _bought_wall, max_s=1.2)
        if not ev:
            self.log("wallbuy", item=item, result="no event", eye=sample.eye)
            return None
        if not ev.matches("BZ_EVENT", "WALLBUY_PURCHASE", wallbuy="wb_" + item, item=item, status="ok", cost=price):
            self.log("wallbuy", item=item, result="unconfirmed", receipt=ev.fields)
            return None
        self.coverage.wallbuys_bought.add(item)
        self.log("wallbuy", item=item, result="bought", cost=price, after=ev.fields["score"])
        return dict(ev.fields)

    def buy_roguelite_machine(self, sample, perk_id: str, balance: int, cost: int) -> dict | None:
        """Hold Use at a Roguelite Perk Machine and verify GAUNTLET_EVENT|ROGUELITE_BUY."""
        if balance < cost or not self._safe_fresh(sample, 235.0):
            return None
        cursor = self.tail.cursor()
        def _bought_rl():
            self.tail.poll()
            return self.tail.first_since(cursor, "GAUNTLET_EVENT", "ROGUELITE_BUY", perk=perk_id)
        ev = self.x.hold_until("f", _bought_rl, max_s=1.4)
        if not ev:
            self.log("roguelite_perk", perk=perk_id, result="no event", eye=sample.eye)
            return None
        if not ev.matches("GAUNTLET_EVENT", "ROGUELITE_BUY", perk=perk_id, status="ok", cost=cost):
            self.log("roguelite_perk", perk=perk_id, result="unconfirmed", receipt=ev.fields)
            return None
        self.log("roguelite_perk", perk=perk_id, result="bought", cost=cost, after=ev.fields["score"])
        return dict(ev.fields)

    def interact_mystery_box(self, sample, balance: int, *, discounted: bool = False,
                             now: float | None = None) -> str:
        """Drive the two-phase Mystery Box spin -> take workflow.

        Returns one of: ``'spun'``, ``'taken'``, ``'waiting'``, ``'skipped'``.
        """
        now = time.monotonic() if now is None else now
        if self.box_state == "spinning" and now > self.box_expires_at:
            self.box_state = "idle"
        if self.box_state == "spinning" and now < self.box_ready_at:
            return "waiting"
        cost = MYSTERY_BOX_DISCOUNT_COST if discounted else MYSTERY_BOX_COST
        if self.box_state == "idle" and balance < cost:
            return "skipped"
        fresh = self._safe_fresh(sample, 240.0)
        if not fresh:
            return "skipped"
        path = self.p.snap(f"box-{sample.seq}-{self.box_state}")
        image = capture.read_png(path)
        frame = type("F", (), dict(width=image.width, height=image.height, channels=image.channels,
                                   pixels=b"".join(image.rows)))()
        band = ocr.crop(frame, ocr.BANDS["prompt"])
        words = ocr.read_words(band, ocr.luma) if band and ocr.station_panel_open(frame) is False else []
        offer = "".join(c for word, _ in words for c in word.lower() if c.isalnum())
        action = box_offer(offer, cost, spinning=(self.box_state == "spinning"))
        self.log("box", state=self.box_state, offer=offer, action=action, frame=path.name)
        if self.box_state == "idle":
            if action != "spin":
                return "skipped"
            self.x.press("f", 0.4)
            self.box_state = "spinning"
            self.box_ready_at = now + 4.2
            self.box_expires_at = now + 13.5
            self.coverage.box_spins += 1
            return "spun"
        if action != "take":
            return "skipped"
        cursor = self.tail.cursor()
        before_weapon = fresh.weapon
        def _picked():
            self.p.check()
            if self.tail.first_since(cursor, "BZ_EVENT", "BOX_GIVE"):
                return True
            probe = combat.sample_game(self.ctx)
            return bool(probe and probe.weapon != before_weapon and probe.weapon != "none")
        taken = self.x.hold_until("f", _picked, max_s=0.95)
        self.box_state = "idle"
        if taken:
            self.coverage.box_takes += 1
            self.log("box", state="taken", previous=before_weapon)
            return "taken"
        return "skipped"

    def _probe_wall_touching(self, item: str) -> bool:
        """Read-only fallback via ``probe wall_use`` when white chalk glare breaks OCR."""
        bridge_obj = getattr(self.ctx, "bridge", None)
        if bridge_obj is None:
            return False
        try:
            reply = bridge_obj.send(
                "probe wall_use",
                owner="observer",
                timeout_s=0.35,
                max_presses=1,
                press_key=lambda key: self.x.press(key, 0.04),
            )
            if not reply.ok:
                return False
            fields = reply.probe_fields()
            wall = normalize_weapon_base(fields.get("wall", ""))
            return wall == normalize_weapon_base(item) and fields.get("touching") == "1"
        except Exception:
            return False

    def buy_stock_wall(self, sample, item: str, balance: int, owned: bool) -> int | None:
        """Verify proximity (OCR or read-only ``probe wall_use``), hold Use, and verify live state."""
        fresh = self._safe_fresh(sample, 240.0)
        if not fresh:
            return None
        path = self.p.snap(f"wall-{item}-{sample.seq}")
        image = capture.read_png(path)
        frame = type("F", (), dict(width=image.width, height=image.height, channels=image.channels,
                                   pixels=b"".join(image.rows)))()
        band = ocr.crop(frame, ocr.BANDS["prompt"])
        words = ocr.read_words(band, ocr.luma) if band and ocr.station_panel_open(frame) is False else []
        offer = "".join(c for word, _ in words for c in word.lower() if c.isalnum())
        price = stock_wall_offer(offer, item, owned)
        via_probe = False
        if price is None and item in STOCK_WALL_COSTS and self._probe_wall_touching(item):
            gun_cost, ammo_cost = STOCK_WALL_COSTS[item]
            price = ammo_cost if (owned and item != "stielhandgranate") else gun_cost
            via_probe = True
        usable = bool(price and balance >= price)
        self.log("shop", item=item, label=offer, price=price, via_probe=via_probe, attempt=usable, frame=path.name)
        if not usable:
            return None
        cursor = self.tail.cursor()
        target_base = normalize_weapon_base(item)
        fresh_base = normalize_weapon_base(fresh.weapon)
        switching = False

        def _verified() -> bool:
            nonlocal switching
            switching = False
            self.p.check()
            if item == "stielhandgranate":
                self.tail.poll()
                if self.tail.first_since(cursor, "BZ_EVENT", "WALLBUY_PURCHASE", item=item, status="ok"):
                    return True
                for ev in self.tail.events_since(cursor):
                    score_raw = ev.fields.get("score")
                    if score_raw is not None and score_raw.lstrip("-").isdecimal():
                        if int(score_raw) <= balance - price:
                            return True
                return False
            probe = combat.sample_game(self.ctx)
            if not probe or probe.epoch != fresh.epoch or probe.generation != fresh.generation:
                return False
            if normalize_weapon_base(probe.weapon) != target_base:
                switching = not owned and probe.weapon_busy and probe.weapon == fresh.weapon
                return False
            if not owned and fresh_base != target_base:
                return True
            return bool(probe.stock > fresh.stock or (probe.clip + probe.stock) > (fresh.clip + fresh.stock))

        verified = self.x.hold_until("f", _verified, max_s=0.95)
        # On a slow client the swap can still be in progress when Use comes
        # up. Check the next frame without touching the wall a second time.
        if not verified and switching:
            verified = _verified()
        if not verified:
            self.log("shop", item=item, label=offer, price=price, result="unconfirmed", frame=path.name)
            return None
        self.coverage.wallbuys_bought.add(item)
        self.log("shop", item=item, label=offer, price=price, result="bought", frame=path.name)
        return price

    def open_barrier(self, sample, map_name: str, kind: str, key: str, cost: int, balance: int) -> bool:
        """Open a door or debris barrier and wait for WORLD_STATE_CAPTURE confirmation."""
        if balance < cost or not self._safe_fresh(sample, 245.0):
            return False
        path = self.p.snap(f"barrier-{key.replace('/', '_')}-{sample.seq}")
        image = capture.read_png(path)
        frame = type("F", (), dict(width=image.width, height=image.height, channels=image.channels,
                                   pixels=b"".join(image.rows)))()
        band = ocr.crop(frame, ocr.BANDS["prompt"])
        words = ocr.read_words(band, ocr.luma) if band and ocr.station_panel_open(frame) is False else []
        offer = "".join(c for word, _ in words for c in word.lower() if c.isalnum())
        price = barrier_offer(offer, cost)
        self.log("barrier", key=key, offer=offer, price=price, frame=path.name)
        # WORLD_STATE_CAPTURE is an exact engine receipt, so holding Use at a discovered
        # barrier when safe can never create false coverage even if OCR glare obscures text.
        cursor = self.tail.cursor()
        def _opened_barrier():
            self.tail.poll()
            return self.tail.first_since(cursor, "GAUNTLET_EVENT", "WORLD_STATE_CAPTURE",
                                         map=map_name, kind=kind, key=key)
        opened = self.x.hold_until("f", _opened_barrier, max_s=1.2)
        if opened:
            self.coverage.barriers_opened.add(f"{kind}:{key}")
            return True
        return False


# ---------------------------------------------------------------------------
# Weapon-Family-Aware Combat & Switching
# ---------------------------------------------------------------------------


class WeaponBehavior:
    """Selects engagement range, firing pattern, melee priority, and weapon switching."""

    def __init__(self, coverage: CoverageTracker):
        self.coverage = coverage
        self.last_switch_at = 0.0
        self.last_acid_at = 0.0
        self.dry_weapons: set[str] = set()
        self.seen_weapons: set[str] = set()

    def observe_weapon(self, sample) -> None:
        if not sample.weapon or sample.weapon == "none":
            return
        self.seen_weapons.add(sample.weapon)
        if sample.clip == 0 and sample.stock == 0:
            self.dry_weapons.add(sample.weapon)
        elif sample.clip > 0 or sample.stock > 0:
            self.dry_weapons.discard(sample.weapon)

    def effective_range(self, weapon: str, style: str) -> float:
        profile = classify_weapon(weapon)
        style_cap = {
            "careful": 450.0,
            "aggressive": 850.0,
            "melee": 260.0,
            "crouch": 720.0,
            "mobile": 650.0,
            "grenadier": 700.0,
        }.get(style, 650.0)
        return min(profile.max_range, style_cap)

    def splash_danger(self, weapon: str, distance: float, perks: set[str]) -> bool:
        profile = classify_weapon(weapon)
        if profile.splash_safe_dist <= 0:
            return False
        safe = profile.splash_safe_dist * (0.55 if "blast_shield" in perks else 1.0)
        return distance < safe

    def should_switch_weapon(self, sample, distance: float, perks: set[str],
                             tactics: set[str], now: float) -> str | None:
        """Return reason to press weapon switch (``1``), or ``None``."""
        self.observe_weapon(sample)
        if sample.weapon_busy or now - self.last_switch_at < 2.5:
            return None
        if sample.clip == 0 and sample.stock == 0 and sample.weapon != "none":
            return "dry_weapon_swap"
        if self.splash_danger(sample.weapon, distance, perks):
            return "splash_avoid"
        other_weapons = self.seen_weapons - {sample.weapon}
        has_loaded_other = not other_weapons or any(w not in self.dry_weapons for w in other_weapons)
        if ("switch_weapon" in tactics and has_loaded_other
                and now - self.last_switch_at >= 20.0 and distance > 240):
            return "tactic_cycle"
        return None

    def switch_weapon(self, xinput, check_fn, reason: str, now: float) -> bool:
        check_fn()
        xinput.press(SWITCH_KEY, 0.08)
        self.last_switch_at = now
        self.coverage.weapon_switches += 1
        self.coverage.tactics["switch_weapon"] += 1
        if reason in ("dry_weapon_swap", "splash_avoid"):
            self.coverage.situations[reason] += 1
        return True

    def prefer_melee(self, sample, distance: float, style: str, melee_slot: str, perks: set[str]) -> bool:
        """True when melee/Bowie/War Club/Boomerang should take priority over gunfire."""
        if style == "melee":
            if melee_slot == "boomerang" and distance <= 260:
                return True
            return distance <= 105
        if melee_slot in ("war_club", "bowie") and "brawler" in perks and distance <= 78:
            return sum(math.dist(t.position, sample.eye) < 120 for t in sample.targets) <= 2
        return False

    def dispatch_fire(self, xinput, decision, sample, distance: float, *,
                      evading: bool, next_fire_ms: int, perks: set[str],
                      aim_rifle_fn, allowed_fn, check_fn, sleep_fn=time.sleep) -> tuple[bool, int]:
        """Dispatch weapon fire tailored to the held weapon family.

        Returns ``(fired, next_allowed_engine_ms)``.
        """
        profile = classify_weapon(sample.weapon)
        base = normalize_weapon_base(sample.weapon)
        if self.splash_danger(sample.weapon, distance, perks):
            self.coverage.situations["splash_avoid"] += 1
            return (False, next_fire_ms)
        if sample.engine_ms < next_fire_ms:
            return (False, next_fire_ms)
        if profile.family == "automatic":
            check_fn()
            with xinput.hold_button(1):
                sleep_fn(0.28 if distance < 240 else 0.19)
            self.coverage.note_weapon_fired(sample.weapon)
            return (True, sample.engine_ms + profile.fire_cd_ms)
        if profile.family == "flame_acid":
            # Respect v0.30.0 Acid Sprayer 0.25s shared pool tick spacing.
            now = time.monotonic()
            if base == "bz_acid_sprayer" and now - self.last_acid_at < 0.32:
                return (False, next_fire_ms)
            check_fn()
            with xinput.hold_button(1):
                sleep_fn(profile.burst_s)
            self.last_acid_at = time.monotonic()
            self.coverage.note_weapon_fired(sample.weapon)
            return (True, sample.engine_ms + profile.fire_cd_ms)
        if profile.ads and not evading and distance >= profile.ads_min_dist:
            fired = aim_rifle_fn(sample, decision.entity)
            if fired:
                self.coverage.note_weapon_fired(sample.weapon)
            return (fired, sample.engine_ms + profile.fire_cd_ms)
        fired = combat.dispatch_combat(xinput, decision, allowed=allowed_fn)
        if fired:
            self.coverage.note_weapon_fired(sample.weapon)
        return (fired, sample.engine_ms + profile.fire_cd_ms)


# ---------------------------------------------------------------------------
# Tactical Movement, Grenades, War Club Smash, Companion Orders & Unstuck
# ---------------------------------------------------------------------------


class TacticalActions:
    """Executes sprint, slide, crouch, jump, landing smash, grenades, companion orders & unstuck."""

    def __init__(self, player, tail, xinput, log_fn, coverage: CoverageTracker):
        self.p = player
        self.tail = tail
        self.x = xinput
        self.log = log_fn
        self.coverage = coverage
        self.crouched = False
        self.sprinting = False
        self.next_slide_at = 0.0
        self.next_jump_at = 0.0
        self.next_smash_at = 0.0
        self.next_frag_at = 0.0
        self.next_tactical_at = 0.0
        self.next_companion_order_at = 0.0
        self.reset_recovery()

    def reset_recovery(self) -> None:
        self._next_unstuck_ms = 0
        self._anchor_pos: tuple[float, float, float] | None = None
        self._anchor_ms = 0

    def release_stance(self) -> None:
        if self.sprinting:
            self.x.key_up(SPRINT_KEY)
            self.sprinting = False
        if self.crouched:
            # WaW binds 'c' to gocrouch (non-toggle); +gostand (space) stands cleanly.
            self.x.press(JUMP_KEY, 0.06)
            self.crouched = False

    def set_crouch(self, desired: bool) -> bool:
        if desired == self.crouched:
            return False
        self.p.check()
        if desired and self.sprinting:
            self.x.key_up(SPRINT_KEY)
            self.sprinting = False
        self.x.press(CROUCH_KEY if desired else JUMP_KEY, 0.06)
        self.crouched = desired
        if desired:
            self.coverage.tactics["crouch"] += 1
            self.log("tactic", action="crouch", crouched=True)
        return True

    def set_sprint(self, active: bool) -> bool:
        if active == self.sprinting:
            return False
        self.p.check()
        if active and self.crouched:
            self.set_crouch(False)
        if active:
            self.x.key_down(SPRINT_KEY)
            self.sprinting = True
            self.coverage.tactics["sprint"] += 1
        else:
            self.x.key_up(SPRINT_KEY)
            self.sprinting = False
        return True

    def try_slide(self, sample, walls, now: float) -> bool:
        """Sprint + crouch slide when open floor is clear ahead."""
        if now < self.next_slide_at or sample.weapon_busy:
            return False
        if any(math.dist(t.position, sample.eye) < 110 for t in sample.targets):
            return False
        yaw = math.radians(sample.yaw)
        x, y, _ = sample.eye
        end = (x + 190 * math.cos(yaw), y + 190 * math.sin(yaw))
        if kite.blocking_wall((x, y), end, walls):
            return False
        self.p.check()
        if self.crouched:
            self.set_crouch(False)
        self.x.key_down(SPRINT_KEY)
        self.x.key_down("w")
        try:
            time.sleep(0.22)
            self.x.press(CROUCH_KEY, 0.06)
            time.sleep(0.25)
        finally:
            self.x.key_up("w")
            self.x.key_up(SPRINT_KEY)
            self.sprinting = False
        # Stand back up after the slide finishes into a crouch (+gostand).
        self.x.press(JUMP_KEY, 0.06)
        self.crouched = False
        self.next_slide_at = now + 6.0
        self.coverage.tactics["slide"] += 1
        self.log("tactic", action="slide", eye=sample.eye)
        return True

    def try_jump(self, sample, now: float) -> bool:
        """Jump (exercises Lightweight II 3x jump and movement)."""
        if now < self.next_jump_at:
            return False
        self.p.check()
        if self.crouched:
            self.set_crouch(False)
        self.x.press(JUMP_KEY, 0.08)
        self.next_jump_at = now + 5.0
        self.coverage.tactics["jump"] += 1
        self.log("tactic", action="jump", eye=sample.eye)
        return True

    def try_war_club_smash(self, sample, melee_slot: str, perks: set[str], now: float) -> bool:
        """Execute a jump + landing melee press for the War Club 360-degree landing smash."""
        if melee_slot != "war_club" or now < self.next_smash_at:
            return False
        reach = 200.0 if "t2:brawler" in perks else 135.0
        if not any(55.0 <= math.dist(t.position, sample.eye) <= reach for t in sample.targets):
            return False
        self.p.check()
        if self.crouched:
            self.set_crouch(False)
        self.x.press(JUMP_KEY, 0.08)
        time.sleep(0.24)
        self.x.press("v", 0.08)
        self.next_smash_at = now + 2.5
        self.coverage.melee_weapons_used.add("war_club")
        self.coverage.tactics["war_club_smash"] += 1
        self.log("tactic", action="war_club_smash", eye=sample.eye)
        return True

    def plan_frag(self, sample, perks: set[str], now: float) -> tuple[tuple[int, int], int] | None:
        """Purely plan a Frag / PaP Cluster Grenade throw without moving the camera.

        Returns ``((dx, dy), cluster_size)`` when a safe target cluster exists, else ``None``.
        """
        if now < self.next_frag_at or len(sample.targets) < 2 or sample.weapon_busy:
            return None
        safe_min = 130.0 if "blast_shield" in perks else 210.0
        if any(math.dist(t.position, sample.eye) < safe_min for t in sample.targets):
            return None
        best = None
        for t in sample.targets:
            d = math.dist(t.position, sample.eye)
            if not (safe_min <= d <= 520.0):
                continue
            neighbors = sum(math.dist(t.position, o.position) <= 140.0 for o in sample.targets)
            if neighbors >= 2 and (best is None or neighbors > best[0]):
                best = (neighbors, t)
        if best is None:
            return None
        target = best[1]
        errors = combat.pose_error(
            (target.position[0], target.position[1], target.position[2] + 32),
            sample.eye, sample.yaw, sample.pitch,
        )
        if not errors:
            return None
        dx = max(-256, min(256, round(errors[0] / nav.YAW_DEG_PER_COUNT)))
        dy = max(-256, min(256, round(errors[1] / 0.11)))
        return ((dx, dy), best[0])

    def try_frag(self, sample, perks: set[str], now: float, *, allow_look: bool = True) -> bool:
        """Throw a Frag / PaP Cluster Grenade at a safe cluster of >= 2 zombies."""
        planned = self.plan_frag(sample, perks, now)
        if planned is None:
            return False
        (dx, dy), cluster_size = planned
        self.p.check()
        if allow_look and (dx or dy):
            self.x.move_relative(dx, dy)
        self.x.press(FRAG_KEY, 0.14)
        self.next_frag_at = now + 8.0
        self.coverage.tactics["grenade"] += 1
        self.log("tactic", action="frag", cluster=cluster_size, eye=sample.eye)
        return True

    def try_tactical(self, sample, now: float, *, force_if_any: bool = False) -> bool:
        """Throw a Portal Grenade / Monkey Bomb / Molotov using ``bridge.TACTICAL_KEY`` (+smoke)."""
        if now < self.next_tactical_at or sample.weapon_busy:
            return False
        nearby = sum(math.dist(t.position, sample.eye) < 320.0 for t in sample.targets)
        if nearby < (1 if force_if_any else 3):
            return False
        self.p.check()
        self.x.press(bridge.TACTICAL_KEY, 0.14)
        self.next_tactical_at = now + 12.0
        self.coverage.tactics["tactical"] += 1
        self.log("tactic", action="tactical", nearby=nearby, eye=sample.eye)
        return True

    def try_companion_order(self, sample, companions_hired: int, now: float) -> bool:
        """Hold Use for 0.7s when safe to cycle the Companion squad order."""
        if companions_hired <= 0 or now < self.next_companion_order_at:
            return False
        if any(math.dist(t.position, sample.eye) < 260.0 for t in sample.targets):
            return False
        self.p.check()
        cursor = self.tail.cursor()
        self.x.press("f", 0.7)
        self.next_companion_order_at = now + 15.0
        self.tail.poll()
        ev = self.tail.first_since(cursor, "BZ_EVENT", "COMPANION_ORDER")
        if ev:
            self.coverage.companion_orders += 1
            self.coverage.tactics["companion_order"] += 1
            self.log("tactic", action="companion_order", order=ev.fields.get("order"))
            return True
        return False

    def recovery_due(self, sample, *, moving: bool) -> bool:
        """Watch attempted movement across direction changes, using the server clock."""
        if not moving or sample.engine_ms < self._next_unstuck_ms:
            self._anchor_pos = None
            return False
        if self._anchor_pos is None or math.dist(sample.eye, self._anchor_pos) >= 8.0:
            self._anchor_pos = sample.eye
            self._anchor_ms = sample.engine_ms
            return False
        return (sample.engine_ms - self._anchor_ms >= 8000
                and all(math.dist(t.position, sample.eye) >= 200 for t in sample.targets))

    def _pitch_to(self, ctx, sample, pitch):
        # Bounded mouse steps with feedback. A repeated, clipped delta can leave
        # the camera pointing at the ceiling after the gesture.
        for _ in range(8):
            if abs(sample.pitch - pitch) <= 2:
                break
            self.p.check()
            dy = max(-256, min(256, round((pitch - sample.pitch) / 0.11)))
            self.x.move_relative(0, dy)
            # A dropped probe must not repeat the turn or strand the view overhead.
            for _probe in range(3):
                time.sleep(0.1)
                fresh = combat.sample_game(ctx)
                self.p.check()
                if fresh:
                    break
            if not fresh or fresh.epoch != sample.epoch or fresh.generation != sample.generation:
                return None
            sample = fresh
        return sample

    def try_unstuck(self, sample, ctx) -> bool:
        """Hold Use until the game confirms a rescue. A failed attempt earns no coverage."""
        self._anchor_pos = None
        self._next_unstuck_ms = sample.engine_ms + 5000
        self.p.check()
        self.release_stance()
        up = self._pitch_to(ctx, sample, -80)
        if not up:
            return False
        if up.pitch > -65 or any(math.dist(t.position, up.eye) < 200 for t in up.targets):
            self._pitch_to(ctx, up, sample.pitch)
            return False
        cursor = self.tail.cursor()

        def recovered():
            self.p.check()
            return self.tail.first_since(cursor, "BZ_EVENT", "UNSTUCK")

        event = self.x.hold_until("f", recovered, max_s=10)
        self.p.check()
        self._pitch_to(ctx, up, sample.pitch)
        if not event:
            self.log("tactic", action="unstuck", result="unconfirmed", eye=sample.eye)
            return False
        self._next_unstuck_ms = up.engine_ms + 65000
        self.coverage.tactics["unstuck"] += 1
        self.coverage.situations["unstuck"] += 1
        self.log("tactic", action="unstuck", result="recovered", eye=sample.eye)
        return True
