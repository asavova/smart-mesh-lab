"""Repeatable example layouts, using the ordinary installation API."""
from dataclasses import dataclass
from pathlib import Path

from .geometry import Point
from .importer import load_plan
from .network import DeviceKind, Installation

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
GATE_PLUG_POSITION = Point(8.5, 7.5)


@dataclass(frozen=True)
class Scenario:
    name: str
    file: str
    devices: tuple[tuple[DeviceKind, int, Point, str], ...]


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
SCENARIOS = (GATE, UPSTAIRS)


def populate(installation: Installation, scenario: Scenario):
    for kind, floor, point, name in scenario.devices:
        installation.add(kind, floor, point, name)
    return installation


def load_scenario(scenario: Scenario) -> Installation:
    return populate(Installation(load_plan(EXAMPLES / scenario.file)), scenario)
