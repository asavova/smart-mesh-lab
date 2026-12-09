from pathlib import Path

import ezdxf
import pytest

from smart_mesh.geometry import DisplayArc, DisplayKind, Material, Point
from smart_mesh.importer import PlanImportError, load_plan

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_single_storey_known_length_and_back_door():
    model = load_plan(EXAMPLES / "single_storey.dxf")
    assert [f.number for f in model.floors] == [1]
    floor = model.floor(1)
    wall = floor.wall_at(Point(6, 0))
    assert wall.material == Material.BRICK
    assert wall.length == pytest.approx(12)
    assert wall.thickness == pytest.approx(.30)
    assert wall.height == pytest.approx(2.8)
    assert wall.kind.value == "Exterior"
    assert floor.wall_at(Point(6, .14)) == wall
    assert floor.wall_at(Point(6, .16)) is None
    assert floor.dimensions_explicit
    assert floor.wall_at(Point(8.5, 8)) is None
    assert floor.wall_at(Point(7.5, 8)) is not None
    assert floor.wall_at(Point(9.5, 8)) is not None
    assert any(isinstance(item, DisplayArc) and item.kind == DisplayKind.DOOR
               for item in floor.display)
    assert {DisplayKind.YARD, DisplayKind.GATE} <= {item.kind for item in floor.display}
    assert model.bounds.top >= 16


def test_three_storey_alignment_and_display_isolation():
    model = load_plan(EXAMPLES / "three_storey.dxf")
    assert [f.number for f in model.floors] == [1, 2, 3]
    assert model.common_stairs == (Point(8, 5),)
    for floor in model.floors:
        assert floor.stairs == (Point(8, 5),)
        assert floor.elevation == pytest.approx((floor.number - 1) * 3)
        assert floor.slab_thickness == pytest.approx(.2)
        assert floor.dimensions_explicit
        assert all(w.floor == floor.number for w in floor.walls)
        if floor.number != 1:
            assert not any(i.kind in (DisplayKind.YARD, DisplayKind.GATE) for i in floor.display)


def test_wrong_units_are_rejected(tmp_path):
    doc = ezdxf.new("R2000")
    doc.units = 4
    doc.modelspace().add_line((0, 0), (12, 0), dxfattribs={"layer": "F1_WALL_BRICK"})
    path = tmp_path / "millimetres.dxf"
    doc.saveas(path)
    with pytest.raises(PlanImportError, match="metres"):
        load_plan(path)


def test_duplicate_walls_rejected(tmp_path):
    doc = ezdxf.new("R2000")
    doc.units = 6
    msp = doc.modelspace()
    msp.add_line((0, 0), (12, 0), dxfattribs={"layer": "F1_WALL_BRICK"})
    msp.add_line((12, 0), (0, 0), dxfattribs={"layer": "F1_WALL_BRICK"})
    path = tmp_path / "duplicate.dxf"
    doc.saveas(path)
    with pytest.raises(PlanImportError, match="Duplicate"):
        load_plan(path)
