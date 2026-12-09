from pathlib import Path
import pytest
from smart_mesh.geometry import Material
from smart_mesh.importer import load_plan
from smart_mesh.rf import predict,RadioSettings

EXAMPLE=Path(__file__).resolve().parents[1]/"examples"/"matsell_cottage.dxf"


def test_survey_derived_geometry_and_wood_slab():
    model=load_plan(EXAMPLE)
    floor=model.floor(1)
    assert len(model.floors)==2
    assert floor.slab_material==Material.WOOD
    assert floor.slab_bounds.right==pytest.approx(5.6388)
    assert any(w.thickness==pytest.approx(.152) for w in floor.walls)
    assert model.common_stairs
    settings=RadioSettings(reflections=False)
    opening=predict(model,(1,8.2,1),(1,8.2,3.4),settings)
    floor_hit=predict(model,(3,6,1),(3,6,3.4),settings)
    assert not opening.rays[0].slabs
    assert floor_hit.rays[0].slabs==(1,)
    assert opening.rx_dbm>floor_hit.rx_dbm
