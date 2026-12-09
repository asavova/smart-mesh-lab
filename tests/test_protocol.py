import pytest
from smart_mesh.geometry import Point
from smart_mesh.network import DeviceKind, DEFAULT_HOME, Listening, find_route
from smart_mesh.scenarios import GATE,load_scenario,GATE_PLUG_POSITION
from smart_mesh.traffic import Packet,simulate,workload


def test_home_ids_and_secondary_controller():
    i=load_scenario(GATE)
    c,p,s=i.devices
    other=i.add(DeviceKind.CONTROLLER,1,GATE_PLUG_POSITION,home_id=DEFAULT_HOME+1)
    assert not find_route(i,s.id).reachable
    assert not find_route(i,s.id,source_id=other.id).reachable
    i.assign_network(s.id,other.home_id)
    assert find_route(i,s.id).ids==(other.id,s.id)
    secondary=i.add(DeviceKind.CONTROLLER,1,Point(4,4),controller_role="secondary")
    assert secondary.node_id!=c.node_id
    assert other.node_id==c.node_id
    with pytest.raises(ValueError,match="primary"):
        i.add(DeviceKind.CONTROLLER,1,Point(4,4))
    with pytest.raises(ValueError,match="primary"):
        i.assign_network(secondary.id,DEFAULT_HOME,"primary")


def test_capacity_is_per_home():
    i=load_scenario(GATE)
    for _ in range(229):
        i.add(DeviceKind.SENSOR,1,Point(2,2))
    with pytest.raises(ValueError,match="232"):
        i.add(DeviceKind.SENSOR,1,Point(2,2))
    assert i.add(DeviceKind.CONTROLLER,1,Point(3,3),home_id=DEFAULT_HOME+1).node_id==1


def test_rates_and_listening_roles():
    i=load_scenario(GATE)
    c,p,s=i.devices
    i.move(p.id,GATE_PLUG_POSITION)
    i.set_capabilities(p.id,rates=(9.6,))
    i.set_capabilities(s.id,rates=(40,))
    assert not find_route(i,s.id).reachable
    i.set_capabilities(s.id,rates=(9.6,))
    assert find_route(i,s.id).links[-1].rate_kbps==9.6
    with pytest.raises(ValueError,match="Sleeping"):
        i.set_capabilities(s.id,listening="NL",routing=True)
    i.set_capabilities(s.id,listening="FL",routing=False,wake_ms=250)
    i.set_capabilities(p.id,rates=(9.6,),beaming=False)
    assert not find_route(i,s.id).reachable


def test_traffic_shared_channel_and_sleeping():
    i=load_scenario(GATE)
    c,p,s=i.devices
    i.move(p.id,GATE_PLUG_POSITION)
    other=i.add(DeviceKind.CONTROLLER,1,Point(2,3),home_id=DEFAULT_HOME+1)
    end=i.add(DeviceKind.SWITCH,1,Point(3,3),home_id=other.home_id)
    packets=[Packet(1,c.id,p.id,0),Packet(2,other.id,end.id,0),
             Packet(3,c.id,s.id,100),Packet(4,s.id,c.id,200)]
    r=simulate(i,packets)
    assert r.delivered==3 and r.failed==1
    assert r.contention_ms>0
    assert r==simulate(i,packets)
    assert any(e["event"]=="ack hop" for e in r.events)
    assert all(0<=v<=1 for v in r.channel_utilisation.values())


def test_flirs_and_cached_route_outage():
    i=load_scenario(GATE)
    c,p,s=i.devices
    i.move(p.id,GATE_PLUG_POSITION)
    i.set_capabilities(s.id,listening="FL",routing=False,wake_ms=250)
    r=simulate(i,[Packet(1,c.id,s.id,0),Packet(2,c.id,s.id,2000)],p.id,1000)
    assert r.delivered==1 and r.failed==1
    assert any(e["event"]=="wake beam" for e in r.events)
    assert any(e["event"]=="cached route" for e in r.events)
    assert r.explorations==1
    assert i.get(p.id).enabled


def test_two_network_example():
    from smart_mesh.scenarios import MULTI_HOME
    i=load_scenario(MULTI_HOME)
    assert len(i.home_ids)==2
    for d in i.devices:
        if not d.is_primary:
            route=find_route(i,d.id)
            assert all(i.get(n).home_id==d.home_id for n in route.ids)
    r=simulate(i,workload(i,2))
    assert r.offered==8
    assert r.delivery_ratio==r.delivered/r.offered


def test_physical_hidden_terminal_interference(monkeypatch):
    from smart_mesh.rf import RadioSettings
    from smart_mesh import traffic
    from types import SimpleNamespace
    i=load_scenario(GATE)
    c,p,s=i.devices
    other=i.add(DeviceKind.CONTROLLER,1,Point(3,3),home_id=DEFAULT_HOME+1)
    end=i.add(DeviceKind.SWITCH,1,Point(4,3),home_id=other.home_id)
    i.radio=RadioSettings(reflections=False)
    # Force two transmitters to be hidden from each other but strong at
    # their respective receivers. The routing engine itself is unchanged.
    def propagation(model,a,b,settings):
        hidden={tuple(a[:2]),tuple(b[:2])}=={(2,2),(3,3)}
        return SimpleNamespace(rx_dbm=-100 if hidden else -55)
    monkeypatch.setattr(traffic,"predict",propagation)
    r=simulate(i,[Packet(1,c.id,p.id,0),Packet(2,other.id,end.id,0)])
    assert r.collisions>=1
    assert any(e["event"]=="interference collision" for e in r.events)
    assert all(0<=v<=1 for v in r.channel_utilisation.values())


def test_node_ids_survive_removal_and_other_network_can_reuse_id():
    i=load_scenario(GATE)
    c,p,s=i.devices
    i.remove(p.id)
    assert i.get(s.id).node_id==3
    with pytest.raises(ValueError,match="unique"):
        i.add(DeviceKind.SENSOR,1,Point(3,3),node_id=3)
    assert i.add(DeviceKind.SENSOR,1,Point(3,3)).node_id==2
    assert i.add(DeviceKind.CONTROLLER,1,Point(4,4),home_id=DEFAULT_HOME+1,node_id=3).node_id==3


@pytest.mark.parametrize("model,kind,series,listening,routing",[
    ("zw189-c15",DeviceKind.REPEATER,"700",Listening.ALWAYS,True),
    ("zw175-c16",DeviceKind.PLUG,"500",Listening.ALWAYS,True),
    ("zwa057-c",DeviceKind.SENSOR,"800",Listening.SLEEPING,False),
])
def test_documented_eu_models_use_actual_series_and_role(model,kind,series,listening,routing):
    from smart_mesh.profiles import BY_KEY
    from smart_mesh.catalog import load_catalog,DEFAULT_CATALOG
    i=load_scenario(GATE)
    d=i.add(kind,1,Point(3,3))
    i.set_model(d.id,model)
    d=i.get(d.id)
    assert d.generation==series and d.listening==listening and d.routing==routing
    assert BY_KEY[model].catalog_key in {p.key for p in load_catalog(DEFAULT_CATALOG)}
    assert BY_KEY[model].tx_dbm is None and BY_KEY[model].sensitivity_dbm is None
