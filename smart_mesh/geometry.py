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
    thickness: float
    height: float
    kind: "WallType"

    def __post_init__(self):
        if not (isfinite(self.thickness) and 0 < self.thickness <= 2):
            raise ValueError("Invalid wall thickness")
        if not (isfinite(self.height) and 0 < self.height <= 10):
            raise ValueError("Invalid wall height")
        if self.segment.length <= 1e-8:
            raise ValueError("Wall must have positive length")

    @property
    def length(self) -> float:
        return self.segment.length

    def local(self, point: Point) -> tuple[float, float]:
        a, b = self.segment.start, self.segment.end
        dx, dy = (b.x - a.x) / self.length, (b.y - a.y) / self.length
        x, y = point.x - a.x, point.y - a.y
        return x * dx + y * dy, -x * dy + y * dx

    @property
    def footprint(self) -> tuple[Point, Point, Point, Point]:
        a, b = self.segment.start, self.segment.end
        half = self.thickness / 2
        nx = -(b.y - a.y) / self.length * half
        ny = (b.x - a.x) / self.length * half
        return (Point(a.x + nx, a.y + ny), Point(b.x + nx, b.y + ny),
                Point(b.x - nx, b.y - ny), Point(a.x - nx, a.y - ny))

    def contains(self, point: Point, tolerance: float = 1e-6) -> bool:
        along, across = self.local(point)
        return (-tolerance <= along <= self.length + tolerance
                and abs(across) <= self.thickness / 2 + tolerance)


class WallType(str, Enum):
    EXTERIOR = "Exterior"
    STRUCTURAL = "Structural"
    PARTITION = "Partition"


class DisplayKind(str, Enum):
    DOOR = "DOOR"
    LABEL = "LABEL"
    FURNITURE = "FURNITURE"
    YARD = "YARD"
    GATE = "GATE"
    STAIR_DRAW = "STAIR_DRAW"
    DIMENSION = "DIMENSION"
    WINDOW = "WINDOW"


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
    elevation: float
    clear_height: float
    slab_thickness: float
    dimensions_explicit: bool
    slab_material: Material = Material.CONCRETE
    slab_bounds: Bounds | None = None
    slab_voids: tuple[Bounds, ...] = ()

    @property
    def ceiling_elevation(self) -> float:
        return self.elevation + self.clear_height

    @property
    def slab_top(self) -> float:
        return self.ceiling_elevation + self.slab_thickness

    def wall_at(self, point: Point, tolerance: float = 1e-6) -> Wall | None:
        candidates = [w for w in self.walls if w.contains(point, tolerance)]
        return min(candidates, key=lambda w: (w.segment.distance_to(point), w.id), default=None)

    def extent_points(self) -> list[Point]:
        points = list(self.stairs)
        for wall in self.walls:
            points.extend(wall.footprint)
        for item in self.display:
            if isinstance(item, DisplayLine):
                points.extend((item.segment.start, item.segment.end))
            elif isinstance(item, DisplayArc):
                c, r = item.center, item.radius
                points.extend((Point(c.x - r, c.y - r), Point(c.x + r, c.y + r)))
            elif isinstance(item, DisplayText):
                p = item.position
                points.extend((p, Point(p.x + item.height * len(item.text) * .75, p.y + item.height)))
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
