"""Values, entities, and HUD records exposed to offline GSC tests."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class _UndefinedType:
    def __repr__(self) -> str:
        return "undefined"

    def __bool__(self) -> bool:
        return False


UNDEFINED = _UndefinedType()


class GscSyntaxError(SyntaxError):
    """Raised when a GSC script contains syntax unsupported by WaW 1.7."""


class GscRuntimeError(RuntimeError):
    """Raised when a GSC script triggers a runtime error."""


class GscStruct:
    """Equivalent of a WaW GSC struct returned by SpawnStruct()."""

    def __init__(self) -> None:
        self._fields: dict[str, Any] = {}

    def get_field(self, name: str) -> Any:
        return self._fields.get(name.lower(), UNDEFINED)

    def set_field(self, name: str, value: Any) -> None:
        self._fields[name.lower()] = value

    def to_dict(self) -> dict[str, Any]:
        return dict(self._fields)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return self.get_field(name)

    def __repr__(self) -> str:
        return f"GscStruct({self._fields!r})"


class GscArray:
    """Equivalent of a WaW GSC array (indexed or associative) with `.size`."""

    def __init__(self, items: list[Any] | None = None) -> None:
        self._data: dict[Any, Any] = {}
        if items:
            for idx, val in enumerate(items):
                self._data[idx] = val

    @property
    def size(self) -> int:
        return len(self._data)

    def get_item(self, key: Any) -> Any:
        return self._data.get(key, UNDEFINED)

    def set_item(self, key: Any, value: Any) -> None:
        self._data[key] = value

    def to_list(self) -> list[Any]:
        return [self._data[i] for i in range(len(self._data))]

    def __len__(self) -> int:
        return len(self._data)

    def __getitem__(self, key: Any) -> Any:
        return self.get_item(key)

    def __iter__(self):
        # Without this, list(arr) falls back to __getitem__(0, 1, ...), which never raises IndexError,
        # and loops forever growing memory. Yields the values in insertion order.
        return iter(list(self._data.values()))

    def __contains__(self, item: Any) -> bool:
        # A GSC array is keyed: `x in arr` would be ambiguous (keys or values) and silently wrong one way.
        raise TypeError("ambiguous `in` on GscArray: use `in arr.keys()` or `in arr.to_list()`")

    def keys(self) -> list[Any]:
        return list(self._data.keys())

    def __repr__(self) -> str:
        return f"GscArray({self._data!r})"


@dataclass(frozen=True)
class GscFuncPtr:
    module_key: str
    func_name: str


class FakeEntity(GscStruct):
    """Fake WaW 1.7 player, zombie, or world entity for offline hook contract tests."""

    def __init__(self, name: str = "player_0", ent_num: int = 0, is_player: bool = True) -> None:
        super().__init__()
        self.set_field("playername", name)
        self.set_field("name", name)
        self.set_field("health", 100)
        self.set_field("maxhealth", 100)
        self.set_field("score", 500)
        self._ent_num = ent_num
        self._perks: set[str] = set()
        self.speed_scale_calls: list[float] = []
        self.is_player = is_player
        self.classname = "player" if is_player else name
        self.client_dvars: dict[str, str] = {}
        self.opened_menus: list[str] = []
        self.closed_menus: int = 0
        self.weapons: set[str] = set()
        self.current_weapon: str = "colt"
        self.use_pressed: bool = False
        self.hint_string: str = ""
        self.cursor_hint: str = ""
        self.deleted: bool = False
        self.not_solid: bool = False
        self.hidden: bool = False

    def give_perk(self, perk: str) -> None:
        self._perks.add(perk.lower())

    def clear_perks(self) -> None:
        self._perks.clear()

    def has_perk(self, perk: str) -> bool:
        return perk.lower() in self._perks

    def give_weapon(self, weapon: str, make_current: bool = False) -> None:
        norm = weapon.lower()
        self.weapons.add(norm)
        if make_current:
            self.current_weapon = norm


class FakePlayer(FakeEntity):
    """A named player entity suitable for synchronous contract tests."""

    def __init__(self, name: str = "player_0", ent_num: int = 0) -> None:
        super().__init__(name, ent_num, is_player=True)


class FakeHudElem(GscStruct):
    """Record engine HUD calls and preserve fields for layout assertions."""

    def __init__(self, owner: Any = UNDEFINED, *, elem_id: int = 0) -> None:
        super().__init__()
        self.owner = owner
        self.elem_id = elem_id
        self.set_field("owner", owner)
        self.set_field("destroyed", False)
        self.destroy_count = 0
        self.set_text_calls: list[str] = []
        self.shader_history: list[tuple[str, int, int]] = []
        self.fades: list[float] = []

    @property
    def current_text(self) -> str:
        return self.set_text_calls[-1] if self.set_text_calls else ""

    def set_text(self, text: str) -> None:
        self.set_text_calls.append(text)
        self.set_field("text", text)

    def set_shader(self, shader: str, width: int, height: int) -> None:
        self.shader_history.append((shader, width, height))
        self.set_field("shader", shader)
        self.set_field("shader_w", width)
        self.set_field("shader_h", height)

    def destroy(self) -> None:
        self.destroy_count += 1
        self.set_field("destroyed", True)
