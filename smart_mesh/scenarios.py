"""Repeatable example layouts, using the ordinary installation API."""
from dataclasses import dataclass
from pathlib import Path

from .geometry import Point
from .importer import load_plan
from .network import DeviceKind, Installation, DEFAULT_HOME

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
GATE_PLUG_POSITION = Point(8.5, 7.5)


@dataclass(frozen=True)
class Scenario:
    name: str
    file: str
    devices: tuple[tuple[DeviceKind, int, Point, str], ...]
    second_network: tuple[tuple[DeviceKind, int, Point, str], ...] = ()


GATE = Scenario("Gate sensor — move the plug", "single_storey.dxf", (
    (DeviceKind.CONTROLLER, 1, Point(2, 2), "Living room controller"),
    (DeviceKind.PLUG, 1, Point(3, 2), "Back door plug"),
    (DeviceKind.SENSOR, 1, Point(8, 16), "Gate sensor"),
))
UPSTAIRS = Scenario("Three-storey — upstairs route", "three_storey.dxf", (
    (DeviceKind.CONTROLLER, 1, Point(8, 2), "Ground floor controller"),
    (DeviceKind.REPEATER, 2, Point(8, 5), "Landing repeater"),
    (DeviceKind.SENSOR, 3, Point(8, 8), "Top floor sensor"),
))
MULTI_HOME = Scenario("Independent Home IDs — shared radio", "three_storey.dxf", (
    (DeviceKind.CONTROLLER,1,Point(8,2),"Ground controller A"),
    (DeviceKind.REPEATER,2,Point(8,5),"Landing repeater A"),
    (DeviceKind.LOCK,3,Point(8,8),"Top floor lock A"),
),(
    (DeviceKind.CONTROLLER,2,Point(3,3),"Controller B"),
    (DeviceKind.DIMMER,2,Point(3,4),"Dimmer B"),
    (DeviceKind.THERMOSTAT,2,Point(2,3),"Thermostat B"),
))
SCENARIOS = (GATE, UPSTAIRS, MULTI_HOME)


def populate(installation: Installation, scenario: Scenario):
    for kind, floor, point, name in scenario.devices:
        installation.add(kind, floor, point, name)
    for kind, floor, point, name in scenario.second_network:
        installation.add(kind,floor,point,name,home_id=DEFAULT_HOME+1)
    return installation


def load_scenario(scenario: Scenario) -> Installation:
    return populate(Installation(load_plan(EXAMPLES / scenario.file)), scenario)
