"""In-memory temporary marks for the Hunt map overlay."""

from dataclasses import dataclass
from math import isfinite
from uuid import uuid4


MARK_SIZE_STEP = 5
MARK_SIZE_DEFAULT = 75
MARK_SIZES = range(50, 151, MARK_SIZE_STEP)


@dataclass(frozen=True, slots=True)
class QuickMark:
    id: str
    number: int
    x: float
    y: float
    map_id: str


class QuickMarks:
    """Keep temporary marks isolated by map without touching preferences."""

    def __init__(self, *, max_per_map: int = 200):
        if type(max_per_map) is not int or max_per_map <= 0:
            raise ValueError("max_per_map must be a positive integer")
        self.max_per_map = max_per_map
        self._marks: dict[str, list[QuickMark]] = {}

    def add(self, map_id: str, x: float, y: float) -> QuickMark | None:
        self._validate_map_id(map_id)
        self._validate_point(x, y)
        current = self._marks.setdefault(map_id, [])
        if len(current) >= self.max_per_map:
            return None
        number = max((mark.number for mark in current), default=0) + 1
        mark = QuickMark(uuid4().hex, number, float(x), float(y), map_id)
        current.append(mark)
        return mark

    def remove(self, mark_id: str) -> QuickMark | None:
        if not isinstance(mark_id, str) or not mark_id:
            return None
        for map_id, marks in self._marks.items():
            for index, mark in enumerate(marks):
                if mark.id == mark_id:
                    removed = marks.pop(index)
                    if not marks:
                        self._marks.pop(map_id, None)
                    return removed
        return None

    def clear(self, map_id: str) -> int:
        self._validate_map_id(map_id)
        marks = self._marks.pop(map_id, [])
        return len(marks)

    def marks(self, map_id: str) -> tuple[QuickMark, ...]:
        self._validate_map_id(map_id)
        return tuple(self._marks.get(map_id, ()))

    @staticmethod
    def _validate_map_id(map_id: str) -> None:
        if not isinstance(map_id, str) or not map_id:
            raise ValueError("map_id must be a non-empty string")

    @staticmethod
    def _validate_point(x: float, y: float) -> None:
        if type(x) not in (int, float) or type(y) not in (int, float):
            raise ValueError("mark coordinates must be numbers")
        if not isfinite(x) or not isfinite(y):
            raise ValueError("mark coordinates must be finite")
