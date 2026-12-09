"""Building coordinates are metres, with positive Y pointing north."""
from dataclasses import dataclass
from enum import Enum
from math import hypot, isfinite
from pathlib import Path


class Material(str, Enum):
    BRICK = "Brick"
    CONCRETE = "Concrete"
    DRYWALL = "Drywall"
    WOOD = "Wood"


@dataclass(frozen=True)
class Point:
    x: float
    y: float

    def __post_init__(self):
        if not (isfinite(self.x) and isfinite(self.y)):
            raise ValueError("Coordinates must be finite")

    def distance_to(self, other: "Point") -> float:
        return hypot(self.x - other.x, self.y - other.y)


@dataclass(frozen=True)
class Segment:
    start: Point
    end: Point

    @property
    def length(self) -> float:
        return self.start.distance_to(self.end)

    def distance_to(self, point: Point) -> float:
        dx = self.end.x - self.start.x
        dy = self.end.y - self.start.y
        square = dx * dx + dy * dy
        if square == 0:
            return self.start.distance_to(point)
        t = ((point.x - self.start.x) * dx + (point.y - self.start.y) * dy) / square
        t = max(0.0, min(1.0, t))
        return point.distance_to(Point(self.start.x + t * dx, self.start.y + t * dy))


@dataclass(frozen=True)
class Wall:
    id: str
    floor: int
    material: Material
    segment: Segment

    @property
    def length(self) -> float:
        return self.segment.length


class DisplayKind(str, Enum):
    DOOR = "DOOR"
    LABEL = "LABEL"
    FURNITURE = "FURNITURE"
    YARD = "YARD"
    GATE = "GATE"
    STAIR_DRAW = "STAIR_DRAW"


@dataclass(frozen=True)
class DisplayLine:
    kind: DisplayKind
    segment: Segment


@dataclass(frozen=True)
class DisplayArc:
    kind: DisplayKind
    center: Point
    radius: float
    start_angle: float
    end_angle: float


@dataclass(frozen=True)
class DisplayText:
    kind: DisplayKind
    position: Point
    text: str
    height: float


DisplayEntity = DisplayLine | DisplayArc | DisplayText


@dataclass(frozen=True)
class Bounds:
    left: float
    bottom: float
    right: float
    top: float

    @classmethod
    def enclosing(cls, points: list[Point]) -> "Bounds":
        if not points:
            raise ValueError("A property must contain geometry")
        return cls(
            min(p.x for p in points),
            min(p.y for p in points),
            max(p.x for p in points),
            max(p.y for p in points),
        )

    def padded(self, margin: float) -> "Bounds":
        return Bounds(self.left - margin, self.bottom - margin,
                      self.right + margin, self.top + margin)


@dataclass(frozen=True)
class Floor:
    number: int
    walls: tuple[Wall, ...]
    display: tuple[DisplayEntity, ...]
    stairs: tuple[Point, ...]

    def wall_at(self, point: Point, tolerance: float = 1e-6) -> Wall | None:
        candidates = [w for w in self.walls if w.segment.distance_to(point) <= tolerance]
        return min(candidates, key=lambda w: w.segment.distance_to(point), default=None)

    def extent_points(self) -> list[Point]:
        points = list(self.stairs)
        for wall in self.walls:
            points.extend((wall.segment.start, wall.segment.end))
        for item in self.display:
            if isinstance(item, DisplayLine):
                points.extend((item.segment.start, item.segment.end))
            elif isinstance(item, DisplayArc):
                c, r = item.center, item.radius
                points.extend((Point(c.x - r, c.y - r), Point(c.x + r, c.y + r)))
            elif isinstance(item, DisplayText):
                p = item.position
                points.extend((p, Point(p.x + item.height * len(item.text), p.y + item.height)))
        return points


@dataclass(frozen=True)
class Property:
    source: Path
    floors: tuple[Floor, ...]

    def floor(self, number: int) -> Floor:
        for floor in self.floors:
            if floor.number == number:
                return floor
        raise KeyError(number)

    @property
    def bounds(self) -> Bounds:
        return Bounds.enclosing([p for f in self.floors for p in f.extent_points()])

    @property
    def common_stairs(self) -> tuple[Point, ...]:
        if not self.floors:
            return ()
        return tuple(sorted(set.intersection(*(set(f.stairs) for f in self.floors)),
                            key=lambda p: (p.x, p.y)))
