import pytest
from smart_mesh.geometry import Point
from smart_mesh.network import DeviceKind, estimate_rf_link, find_route, device_height
from smart_mesh.optimizer import assess, optimise
from smart_mesh.rf import RadioSettings
from smart_mesh.scenarios import GATE, load_scenario
from smart_mesh.profiles import BY_KEY
from smart_mesh.browser import network_payload, optimisation_payload


def test_relocation_improves_gate_without_moving_devices():
    installation=load_scenario(GATE)
    c,p,s=installation.devices
    old=installation.snapshot()
    result=optimise(installation,p.id)
    assert result.device_id==p.id
    assert result.after.reachable>result.before.reachable
    assert installation.snapshot()==old
    installation.move(p.id,result.new)
    assert find_route(installation,s.id).reachable


def test_fixed_sensor_and_disabled_controller():
    installation=load_scenario(GATE)
    c,p,s=installation.devices
    with pytest.raises(ValueError,match="Select"):
        optimise(installation,s.id)
    installation.enable(c.id,False)
    with pytest.raises(ValueError,match="enabled controller"):
        optimise(installation)


def test_documented_profile_and_bidirectional_budget():
    installation=load_scenario(GATE)
    c,p,s=installation.devices
    installation.radio=RadioSettings(reflections=False)
    installation.set_model(c.id,"zwa010-c")
    installation.set_model(s.id,"fgdw-002-eu")
    c,s=installation.get(c.id),installation.get(s.id)
    assert device_height(installation.property,s)==pytest.approx(1.2)
    link=estimate_rf_link(installation,c,s)
    assert link.rx_dbm-link.reverse_rx_dbm==pytest.approx(4.8-2)
    assert link.margin_db==min(link.rf_margin,link.reverse_margin_db)
    reverse=estimate_rf_link(installation,s,c)
    assert link.reverse_rx_dbm==pytest.approx(reverse.rx_dbm)
    assert link.margin_db==pytest.approx(reverse.margin_db)
    with pytest.raises(ValueError,match="role"):
        installation.set_model(s.id,"zwa010-c")
    installation.set_radio_overrides(s.id,mount_height=.5,tx_override=-5)
    assert device_height(installation.property,installation.get(s.id))==.5


def test_browser_health_and_optimisation():
    installation=load_scenario(GATE)
    payload={"physical":False,"devices":[{"id":d.id,"kind":d.kind,"name":d.name,
                  "floor":d.floor,"x":d.position.x,"y":d.position.y,"enabled":d.enabled}
                  for d in installation.devices],"target":3,"selected":2}
    state=network_payload(installation.property,payload)
    assert state["health"]["active"]==2
    assert not state["route"]["reachable"]
    result=optimisation_payload(installation.property,payload)
    assert result["device_id"]==2
    assert result["after"]["reachable"]==2


def test_physical_optimisation_is_repeatable_and_never_worse():
    installation=load_scenario(GATE)
    installation.radio=RadioSettings(reflections=False,interference_dbm=(-90.,))
    initial=installation.snapshot()
    plug=installation.devices[1]
    result=optimise(installation,plug.id,max_trials=24)
    assert result==optimise(installation,plug.id,max_trials=24)
    assert result.after.score>=result.before.score
    assert installation.snapshot()==initial
    if result.new:
        installation.move(plug.id,result.new)
        assert assess(installation).score==result.after.score
