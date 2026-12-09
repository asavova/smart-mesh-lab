"""Import the documented Smart Mesh Lab DXF layer convention."""
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path
import re

import ezdxf

from .geometry import (Bounds, DisplayArc, DisplayEntity, DisplayKind, DisplayLine,
                       DisplayText, Floor, Material, Point, Property, Segment, Wall, WallType)


class PlanImportError(ValueError):
    """The file cannot be represented using the supported property convention."""


LAYER = re.compile(r"F([123])_(.+)")
METRES = 6
WALL_LAYER = re.compile(r"WALL_(BRICK|CONCRETE|DRYWALL|WOOD)_(EXTERIOR|STRUCTURAL|PARTITION)_W(\d+)_H(\d+)")
LEVEL_LAYER = re.compile(r"LEVEL_Z(\d+)_H(\d+)_S(\d+)")
LEGACY_WIDTHS = {Material.BRICK: .25, Material.CONCRETE: .20,
                 Material.DRYWALL: .12, Material.WOOD: .15}


def _wall_dimensions(role):
    match = WALL_LAYER.fullmatch(role)
    if match:
        material, kind, width, height = match.groups()
        return Material[material], WallType[kind], int(width) / 1000, int(height) / 1000, True
    try:
        material = Material[role.removeprefix("WALL_")]
    except KeyError as exc:
        raise PlanImportError(f"Invalid wall layer: {role}") from exc
    return material, WallType.PARTITION, LEGACY_WIDTHS[material], 2.8, False


@dataclass
class _FloorBuilder:
    walls: list[Wall] = field(default_factory=list)
    display: list[DisplayEntity] = field(default_factory=list)
    stairs: list[Point] = field(default_factory=list)
    level: tuple[float, float, float] | None = None
    wall_dimensions_explicit: bool = True
    slab_material: Material = Material.CONCRETE
    slab_bounds: Bounds | None = None
    slab_voids: list[Bounds] = field(default_factory=list)


def _point(vector) -> Point:
    if not isfinite(vector.z) or abs(vector.z) > 1e-8:
        raise PlanImportError("All supported entities must be in the XY plane")
    return Point(float(vector.x), float(vector.y))


def _segment(entity) -> Segment:
    result = Segment(_point(entity.dxf.start), _point(entity.dxf.end))
    if result.length < 1e-8:
        raise PlanImportError("Zero-length LINE")
    return result


def _positive(value, description: str) -> float:
    value = float(value)
    if not isfinite(value) or value <= 0:
        raise PlanImportError(f"Invalid {description}")
    return value


def _display(entity, kind: DisplayKind) -> DisplayEntity:
    entity_type = entity.dxftype()
    if entity_type == "LINE" and kind != DisplayKind.LABEL:
        return DisplayLine(kind, _segment(entity))
    if entity_type == "ARC" and kind == DisplayKind.DOOR:
        start, end = float(entity.dxf.start_angle), float(entity.dxf.end_angle)
        if not (isfinite(start) and isfinite(end)):
            raise PlanImportError("Invalid door arc angle")
        return DisplayArc(kind, _point(entity.dxf.center),
                          _positive(entity.dxf.radius, "arc radius"), start, end)
    if entity_type == "TEXT" and kind in (DisplayKind.LABEL, DisplayKind.DIMENSION):
        return DisplayText(kind, _point(entity.dxf.insert), str(entity.dxf.text),
                           _positive(entity.dxf.height, "text height"))
    raise PlanImportError(f"{entity_type} not supported on {kind.value} layer")


def _consume(entity, floor: int, role: str, builder: _FloorBuilder) -> None:
    entity_type = entity.dxftype()
    if role.startswith("SLAB_"):
        if entity_type != "LINE":
            raise PlanImportError("Slab rectangles require a diagonal LINE")
        segment = _segment(entity)
        bounds = Bounds.enclosing([segment.start, segment.end])
        if bounds.right-bounds.left <= 1e-8 or bounds.top-bounds.bottom <= 1e-8:
            raise PlanImportError("Slab rectangle has no area")
        if role == "SLAB_VOID":
            builder.slab_voids.append(bounds)
        else:
            if builder.slab_bounds is not None:
                raise PlanImportError("One explicit slab rectangle per floor is supported")
            try:
                builder.slab_material = Material[role.removeprefix("SLAB_")]
            except KeyError as exc:
                raise PlanImportError("Invalid slab material") from exc
            builder.slab_bounds = bounds
        return
    if role.startswith("LEVEL_"):
        match = LEVEL_LAYER.fullmatch(role)
        if not match or entity_type != "POINT" or _point(entity.dxf.location) != Point(0, 0):
            raise PlanImportError("Level metadata requires LEVEL_Z..._H..._S... POINT at origin")
        if builder.level is not None:
            raise PlanImportError("Duplicate floor level metadata")
        z, h, slab = (int(value) / 1000 for value in match.groups())
        if not (0 < h <= 10 and 0 < slab <= 2):
            raise PlanImportError("Invalid floor height or slab thickness")
        builder.level = z, h, slab
        return
    if role.startswith("WALL_"):
        material, kind, thickness, height, explicit = _wall_dimensions(role)
        builder.wall_dimensions_explicit &= explicit
        if entity_type != "LINE":
            raise PlanImportError("Wall layers require LINE centrelines")
        segment = _segment(entity)
        for wall in builder.walls:
            prior = wall.segment
            if (prior == segment or
                    (prior.start == segment.end and prior.end == segment.start)):
                raise PlanImportError("Duplicate wall centreline")
        builder.walls.append(Wall(str(entity.dxf.handle), floor, material, segment, thickness, height, kind))
        return
    if role == "STAIR":
        if entity_type != "POINT":
            raise PlanImportError("Stair layers require POINT entities")
        point = _point(entity.dxf.location)
        if point not in builder.stairs:
            builder.stairs.append(point)
        return
    try:
        kind = DisplayKind(role)
    except ValueError as exc:
        raise PlanImportError(f"Unsupported layer role: {role}") from exc
    if kind in (DisplayKind.YARD, DisplayKind.GATE) and floor != 1:
        raise PlanImportError("Yard and gate belong on Floor 1")
    builder.display.append(_display(entity, kind))


def load_plan(path: str | Path) -> Property:
    source = Path(path).expanduser().resolve()
    try:
        doc = ezdxf.readfile(source)
        if doc.units != METRES:
            raise PlanImportError("DXF insertion units must be metres ($INSUNITS = 6)")
        builders: dict[int, _FloorBuilder] = {}
        for entity in doc.modelspace():
            layer = str(entity.dxf.layer).upper()
            match = LAYER.fullmatch(layer)
            if not match:
                if layer == "0":
                    continue
                raise PlanImportError(f"Unsupported layer: {layer}")
            floor, role = int(match.group(1)), match.group(2)
            builder = builders.setdefault(floor, _FloorBuilder())
            try:
                _consume(entity, floor, role, builder)
            except ValueError as exc:
                raise PlanImportError(f"Layer {layer}: {exc}") from exc
        if not builders or any(not builder.walls for builder in builders.values()):
            raise PlanImportError("Each imported floor must contain walls")
        numbers = sorted(builders)
        if numbers != list(range(1, len(numbers) + 1)):
            raise PlanImportError("Floors must start at 1 and be contiguous")
        floors = []
        next_elevation = 0.0
        for n in numbers:
            builder = builders[n]
            explicit = builder.level is not None and builder.wall_dimensions_explicit
            z, h, slab = builder.level or (next_elevation, 2.8, .2)
            if abs(z - next_elevation) > 1e-6:
                raise PlanImportError(f"Floor {n} elevation must follow the preceding slab")
            if any(w.height > h + 1e-6 for w in builder.walls):
                raise PlanImportError(f"Floor {n} contains a wall taller than its clear height")
            if builder.slab_voids and builder.slab_bounds is None:
                raise PlanImportError("Explicit slab rectangle required for openings")
            if builder.slab_bounds:
                b = builder.slab_bounds
                if any(v.left < b.left or v.right > b.right or v.bottom < b.bottom or v.top > b.top
                       for v in builder.slab_voids):
                    raise PlanImportError("Slab void extends outside slab rectangle")
            floors.append(Floor(n, tuple(builder.walls), tuple(builder.display),
                                tuple(builder.stairs), z, h, slab, explicit,
                                builder.slab_material, builder.slab_bounds, tuple(builder.slab_voids)))
            next_elevation = z + h + slab
        floors = tuple(floors)
        result = Property(source, floors)
        if len(floors) > 1 and not result.common_stairs:
            raise PlanImportError("Multi-storey plans need a shared staircase point")
        return result
    except PlanImportError:
        raise
    except (OSError, ezdxf.DXFError, ValueError, UnicodeError) as exc:
        raise PlanImportError(f"Cannot open {source.name}: {exc}") from exc
