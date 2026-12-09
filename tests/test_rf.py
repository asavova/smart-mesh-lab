import pytest
from smart_mesh.geometry import Material
from smart_mesh.rf import RadioSettings,free_space_loss,slab_coefficients,predict
from smart_mesh.scenarios import GATE,load_scenario
from smart_mesh.catalog import load_catalog
from smart_mesh.validation import evaluate
from smart_mesh.network import estimate_rf_link


def test_free_space_reference():
    assert free_space_loss(1,868.4)==pytest.approx(31.22,abs=.02)
    assert free_space_loss(10,868.4)-free_space_loss(1,868.4)==pytest.approx(20)


@pytest.mark.parametrize("material",list(Material))
def test_passive_slab(material):
    r,t=slab_coefficients(material,.25,.8,868.4)
    assert abs(r)**2+abs(t)**2 <= 1+1e-8
    r,t=slab_coefficients(material,0,1,868.4)
    assert abs(r)==pytest.approx(0)
    assert abs(t)==pytest.approx(1)


def test_door_and_interference():
    model=load_scenario(GATE).property
    settings=RadioSettings(reflections=False)
    open_door=predict(model,(8.5,7.5,1),(8.5,9,1),settings)
    wall=predict(model,(7.5,7.5,1),(7.5,9,1),settings)
    assert not open_door.rays[0].wall_ids
    assert wall.rays[0].wall_ids
    assert wall.rx_dbm<open_door.rx_dbm
    noisy=predict(model,(8.5,7.5,1),(8.5,9,1),RadioSettings(reflections=False,interference_dbm=(-40,)))
    assert noisy.rx_dbm==open_door.rx_dbm
    assert noisy.margin_db<open_door.margin_db


def test_reflections_reciprocity_and_repeatability():
    model=load_scenario(GATE).property
    a,b=(2.,2.,1.),(3.,2.,1.)
    result=predict(model,a,b)
    assert len(result.rays)>1
    assert result==predict(model,a,b)
    assert result.rx_dbm==pytest.approx(predict(model,b,a).rx_dbm,abs=1e-7)


def test_offline_catalog_and_empty_validation():
    products=load_catalog()
    assert len(products)>=5
    assert any(p.label=="FGDW-002" and p.variants for p in products)
    with pytest.raises(ValueError,match="No measured"):
        evaluate(load_scenario(GATE).property,[])


def test_rf_link_mode():
    installation=load_scenario(GATE)
    installation.radio=RadioSettings()
    a,b=installation.devices[:2]
    link=estimate_rf_link(installation,a,b)
    assert link.rx_dbm is not None and link.ray_count>0
