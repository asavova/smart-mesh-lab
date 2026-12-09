from smart_mesh.browser import calculate,plan_payload
from smart_mesh.scenarios import GATE,load_scenario


def test_browser_uses_shared_engine():
    installation=load_scenario(GATE)
    model=installation.property
    payload=plan_payload(model)
    assert payload["floors"][0]["walls"][0]["footprint"]
    devices=[{"id":d.id,"kind":d.kind,"name":d.name,"floor":d.floor,
              "x":d.position.x,"y":d.position.y,"enabled":d.enabled} for d in installation.devices]
    params={"devices":devices,"target":devices[-1]["id"],"physical":False}
    assert not calculate(model,params)["reachable"]
    devices[1].update(x=8.5,y=7.5)
    assert calculate(model,params)["ids"]==[1,2,3]
    devices[1]["enabled"]=False
    assert not calculate(model,params)["reachable"]
