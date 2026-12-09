import pytest

from smart_mesh.geometry import Point
from smart_mesh.network import DeviceKind, Installation, estimate_link, find_route
from smart_mesh.scenarios import GATE, GATE_PLUG_POSITION, UPSTAIRS, load_scenario


def test_gate_scenario_move_and_disable():
    installation = load_scenario(GATE)
    controller, plug, sensor = installation.devices
    assert not find_route(installation, sensor.id).reachable
    installation.move(plug.id, GATE_PLUG_POSITION)
    route = find_route(installation, sensor.id)
    assert route.ids == (controller.id, plug.id, sensor.id)
    assert not route.links[-1].wall_ids
    assert route == find_route(installation, sensor.id)
    installation.enable(plug.id, False)
    assert not find_route(installation, sensor.id).reachable


def test_upstairs_scenario():
    installation = load_scenario(UPSTAIRS)
    controller, repeater, sensor = installation.devices
    assert not estimate_link(installation.property, controller, sensor).reachable
    route = find_route(installation, sensor.id)
    assert route.ids == (controller.id, repeater.id, sensor.id)
    assert [link.slabs for link in route.links] == [(1,), (2,)]
    installation.enable(repeater.id, False)
    assert not find_route(installation, sensor.id).reachable


def test_controller_limit_and_edits():
    installation = load_scenario(GATE)
    controller, plug, sensor = installation.devices
    with pytest.raises(ValueError, match="one controller"):
        installation.add(DeviceKind.CONTROLLER, 1, Point(2, 3))
    with pytest.raises(ValueError):
        installation.move(plug.id, Point(100, 100))
    installation.rename(sensor.id, "Gate contact")
    assert installation.get(sensor.id).name == "Gate contact"
    installation.remove(controller.id)
    assert not find_route(installation, sensor.id).reachable


def test_sensor_cannot_repeat():
    installation = load_scenario(GATE)
    controller, plug, sensor = installation.devices
    installation.remove(plug.id)
    installation.add(DeviceKind.SENSOR, 1, GATE_PLUG_POSITION)
    assert not find_route(installation, sensor.id).reachable


def test_direct_route_preferred_and_disabled_target():
    installation = load_scenario(GATE)
    controller, plug, sensor = installation.devices
    installation.move(sensor.id, Point(2.5, 2))
    assert find_route(installation, sensor.id).ids == (controller.id, sensor.id)
    installation.enable(sensor.id, False)
    assert not find_route(installation, sensor.id).reachable


def test_wall_crossing_is_counted_once_and_reciprocal():
    installation = load_scenario(GATE)
    a = installation.add(DeviceKind.SENSOR, 1, Point(1, 3))
    b = installation.add(DeviceKind.SENSOR, 1, Point(1, 5))
    link = estimate_link(installation.property, a, b)
    reverse = estimate_link(installation.property, b, a)
    assert len(link.wall_ids) == 1
    assert link.loss_db == pytest.approx(reverse.loss_db)
    installation.move(a.id, Point(2.5, 3))
    installation.move(b.id, Point(2.5, 5))
    assert not estimate_link(installation.property, installation.get(a.id),
                             installation.get(b.id)).wall_ids


def test_route_priority_and_ties(monkeypatch):
    from smart_mesh import network
    installation = load_scenario(GATE)
    controller, plug, sensor = installation.devices
    other = installation.add(DeviceKind.REPEATER, 1, Point(5, 6), "Other repeater")
    edges = {
        frozenset((controller.id, plug.id)): 22,
        frozenset((plug.id, sensor.id)): 24,
        frozenset((controller.id, other.id)): 18,
        frozenset((other.id, sensor.id)): 20,
    }
    def fake_link(model, a, b):
        return network.Link(a.id, b.id, 1, (), (), edges.get(frozenset((a.id, b.id)), 100))
    monkeypatch.setattr(network, "estimate_link", fake_link)
    assert find_route(installation, sensor.id).ids == (controller.id, other.id, sensor.id)
    edges[frozenset((other.id, sensor.id))] = 24
    assert find_route(installation, sensor.id).ids == (controller.id, plug.id, sensor.id)
    edges[frozenset((controller.id, sensor.id))] = 26
    assert find_route(installation, sensor.id).ids == (controller.id, sensor.id)


def test_four_intermediate_repeaters_limit(monkeypatch):
    from smart_mesh import network
    installation = load_scenario(GATE)
    controller, plug, sensor = installation.devices
    repeaters = [plug] + [installation.add(DeviceKind.REPEATER, 1, Point(6, 6), f"R{i}") for i in range(4)]
    chain = [controller, *repeaters, sensor]
    edges = {frozenset((a.id, b.id)) for a, b in zip(chain, chain[1:])}
    def fake_link(model, a, b):
        return network.Link(a.id, b.id, 1, (), (), 10 if frozenset((a.id, b.id)) in edges else 100)
    monkeypatch.setattr(network, "estimate_link", fake_link)
    assert not find_route(installation, sensor.id).reachable
    edges.add(frozenset((controller.id, repeaters[1].id)))
    route = find_route(installation, sensor.id)
    assert route.reachable
    assert len(route.links) == 5
