"""Import the documented Smart Mesh Lab DXF layer convention."""
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path
import re

import ezdxf

from .geometry import (DisplayArc, DisplayEntity, DisplayKind, DisplayLine,
                       DisplayText, Floor, Material, Point, Property, Segment, Wall)


class PlanImportError(ValueError):
    """The file cannot be represented using the supported property convention."""


LAYER = re.compile(r"F([123])_(.+)")
METRES = 6


@dataclass
class _FloorBuilder:
    walls: list[Wall] = field(default_factory=list)
    display: list[DisplayEntity] = field(default_factory=list)
    stairs: list[Point] = field(default_factory=list)


def _point(vector) -> Point:
    if abs(vector.z) > 1e-8:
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
    if entity_type == "TEXT" and kind == DisplayKind.LABEL:
        return DisplayText(kind, _point(entity.dxf.insert), str(entity.dxf.text),
                           _positive(entity.dxf.height, "text height"))
    raise PlanImportError(f"{entity_type} not supported on {kind.value} layer")


def _consume(entity, floor: int, role: str, builder: _FloorBuilder) -> None:
    entity_type = entity.dxftype()
    if role.startswith("WALL_"):
        material_name = role.removeprefix("WALL_")
        try:
            material = Material[material_name]
        except KeyError as exc:
            raise PlanImportError(f"Unknown wall material: {material_name}") from exc
        if entity_type != "LINE":
            raise PlanImportError("Wall layers require LINE centrelines")
        segment = _segment(entity)
        for wall in builder.walls:
            prior = wall.segment
            if (prior == segment or
                    (prior.start == segment.end and prior.end == segment.start)):
                raise PlanImportError("Duplicate wall centreline")
        builder.walls.append(Wall(str(entity.dxf.handle), floor, material, segment))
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
        floors = tuple(Floor(n, tuple(builders[n].walls), tuple(builders[n].display),
                             tuple(builders[n].stairs)) for n in numbers)
        result = Property(source, floors)
        if len(floors) > 1 and not result.common_stairs:
            raise PlanImportError("Multi-storey plans need a shared staircase point")
        return result
    except PlanImportError:
        raise
    except (OSError, ezdxf.DXFError, ValueError, UnicodeError) as exc:
        raise PlanImportError(f"Cannot open {source.name}: {exc}") from exc
