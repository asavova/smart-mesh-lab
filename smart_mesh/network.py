"""Deterministic, approximate classic Z-Wave link budget and routing."""
from collections import deque
from dataclasses import dataclass, replace
from enum import Enum
from math import hypot, log10, sqrt, isfinite

from .geometry import Bounds, DisplayKind, DisplayLine, Material, Point, Property
from .rf import RadioSettings, predict

# Illustrative indoor planning assumptions, not a radio measurement or certification.
REFERENCE_DISTANCE = 1.0
LINK_BUDGET_DB = 27.0
REFERENCE_WALL_THICKNESS = .25
WALL_LOSS_DB = {Material.BRICK: 8.0, Material.CONCRETE: 12.0,
                Material.DRYWALL: 5.0, Material.WOOD: 4.0}
REFERENCE_SLAB_THICKNESS = .20
SLAB_LOSS_DB = 10.0
MAX_REPEATERS = 4
INSTALL_HEIGHT = 1.0
EPSILON = 1e-8


class DeviceKind(str, Enum):
    CONTROLLER = "Controller"
    PLUG = "Smart plug"
    REPEATER = "Dedicated repeater"
    SENSOR = "Battery sensor"

    @property
    def forwards(self) -> bool:
        return self in (DeviceKind.PLUG, DeviceKind.REPEATER)


@dataclass(frozen=True)
class Device:
    id: int
    kind: DeviceKind
    name: str
    floor: int
    position: Point
    enabled: bool = True
    catalog_id: str | None = None


def placement_bounds(property_model: Property, floor_number: int) -> Bounds:
    floor = property_model.floor(floor_number)
    points = [p for wall in floor.walls for p in wall.footprint]
    for item in floor.display:
        if isinstance(item, DisplayLine) and item.kind in (DisplayKind.YARD, DisplayKind.GATE):
            points.extend((item.segment.start, item.segment.end))
    return Bounds.enclosing(points)


class Installation:
    def __init__(self, property_model: Property):
        self.property = property_model
        self._devices: dict[int, Device] = {}
        self._next_id = 1
        self.radio: RadioSettings | None = None

    @property
    def devices(self) -> tuple[Device, ...]:
        return tuple(self._devices.values())

    @property
    def controller(self) -> Device | None:
        return next((d for d in self.devices if d.kind == DeviceKind.CONTROLLER), None)

    def get(self, device_id: int) -> Device:
        return self._devices[device_id]

    def _validate_position(self, floor: int, point: Point):
        bounds = placement_bounds(self.property, floor)
        if not (bounds.left - EPSILON <= point.x <= bounds.right + EPSILON
                and bounds.bottom - EPSILON <= point.y <= bounds.top + EPSILON):
            raise ValueError("Place the device within the property on this floor")

    def add(self, kind: DeviceKind, floor: int, point: Point, name: str | None = None) -> Device:
        if kind == DeviceKind.CONTROLLER and self.controller is not None:
            raise ValueError("Only one controller is allowed per property")
        self._validate_position(floor, point)
        name = (name if name is not None else f"{kind.value} {self._next_id}").strip()
        if not name:
            raise ValueError("Device name cannot be empty")
        device = Device(self._next_id, kind, name, floor, point)
        self._devices[device.id] = device
        self._next_id += 1
        return device

    def move(self, device_id: int, point: Point, floor: int | None = None) -> Device:
        old = self.get(device_id)
        floor = old.floor if floor is None else floor
        self._validate_position(floor, point)
        return self._replace(device_id, position=point, floor=floor)

    def rename(self, device_id: int, name: str) -> Device:
        if not name.strip():
            raise ValueError("Device name cannot be empty")
        return self._replace(device_id, name=name.strip())

    def enable(self, device_id: int, enabled: bool) -> Device:
        return self._replace(device_id, enabled=bool(enabled))

    def set_catalog(self, device_id: int, catalog_id: str | None):
        return self._replace(device_id, catalog_id=catalog_id)

    def remove(self, device_id: int):
        del self._devices[device_id]

    def _replace(self, device_id: int, **changes) -> Device:
        device = replace(self.get(device_id), **changes)
        self._devices[device_id] = device
        return device


@dataclass(frozen=True)
class Link:
    source: int
    target: int
    distance: float
    wall_ids: tuple[tuple[int, str], ...]
    slabs: tuple[int, ...]
    loss_db: float
    rf_margin: float | None = None
    rx_dbm: float | None = None
    sinr_db: float | None = None
    ray_count: int = 0

    @property
    def margin_db(self) -> float:
        return self.rf_margin if self.rf_margin is not None else LINK_BUDGET_DB - self.loss_db

    @property
    def reachable(self) -> bool:
        return self.margin_db >= -EPSILON


@dataclass(frozen=True)
class Route:
    ids: tuple[int, ...] = ()
    links: tuple[Link, ...] = ()
    reason: str = ""

    @property
    def reachable(self) -> bool:
        return bool(self.ids)

    @property
    def weakest_margin(self) -> float | None:
        return min((link.margin_db for link in self.links), default=None)


def device_height(model: Property, device: Device) -> float:
    floor = model.floor(device.floor)
    return floor.elevation + min(INSTALL_HEIGHT, floor.clear_height / 2)


def _intersects_box(start, end, bounds) -> bool:
    """Clip the 3D segment in wall-local coordinates. Tangencies have no loss."""
    lo, hi = 0.0, 1.0
    for a, b, (minimum, maximum) in zip(start, end, bounds):
        delta = b - a
        if abs(delta) < EPSILON:
            if a <= minimum + EPSILON or a >= maximum - EPSILON:
                return False
            continue
        p, q = sorted(((minimum - a) / delta, (maximum - a) / delta))
        lo, hi = max(lo, p), min(hi, q)
        if hi - lo <= EPSILON:
            return False
    return True


def estimate_link(model: Property, a: Device, b: Device) -> Link:
    z1, z2 = device_height(model, a), device_height(model, b)
    distance = sqrt(a.position.distance_to(b.position) ** 2 + (z2 - z1) ** 2)
    loss = 20 * log10(max(distance, REFERENCE_DISTANCE) / REFERENCE_DISTANCE)
    walls = []
    slabs = []
    for floor in model.floors:
        for wall in floor.walls:
            ax, ay = wall.local(a.position)
            bx, by = wall.local(b.position)
            if _intersects_box((ax, ay, z1), (bx, by, z2),
                               ((0, wall.length), (-wall.thickness / 2, wall.thickness / 2),
                                (floor.elevation, floor.elevation + wall.height))):
                walls.append((floor.number, wall.id))
                loss += WALL_LOSS_DB[wall.material] * wall.thickness / REFERENCE_WALL_THICKNESS
        if min(a.floor, b.floor) <= floor.number < max(a.floor, b.floor):
            slabs.append(floor.number)
            loss += SLAB_LOSS_DB * floor.slab_thickness / REFERENCE_SLAB_THICKNESS
    return Link(a.id, b.id, distance, tuple(walls), tuple(slabs), loss)


def estimate_rf_link(installation: Installation, a: Device, b: Device) -> Link:
    model, settings = installation.property, installation.radio
    assert settings is not None
    p = (a.position.x, a.position.y, device_height(model,a))
    q = (b.position.x, b.position.y, device_height(model,b))
    result = predict(model,p,q,settings)
    direct = result.rays[0]
    return Link(a.id,b.id,direct.length,direct.wall_ids,direct.slabs,
                settings.tx_dbm+settings.antenna_gain_db-result.rx_dbm,
                result.margin_db,result.rx_dbm,result.sinr_db,len(result.rays))


def find_route(installation: Installation, target_id: int) -> Route:
    target = installation.get(target_id)
    controller = installation.controller
    if controller is None:
        return Route(reason="No controller installed")
    if not controller.enabled:
        return Route(reason="Controller is disabled")
    if not target.enabled:
        return Route(reason="Selected device is disabled")
    if target.id == controller.id:
        return Route((controller.id,), ())
    nodes = sorted((d for d in installation.devices if d.enabled
                    and (d.kind.forwards or d.id in (controller.id, target.id))),
                   key=lambda d: d.id)
    graph: dict[int, dict[int, Link]] = {d.id: {} for d in nodes}
    for index, a in enumerate(nodes):
        for b in nodes[index + 1:]:
            link = estimate_rf_link(installation, a, b) if installation.radio is not None else estimate_link(installation.property, a, b)
            if link.reachable:
                graph[a.id][b.id] = link
                graph[b.id][a.id] = replace(link, source=b.id, target=a.id)

    # First find minimum hop count, never expanding an endpoint.
    depths = {controller.id: 0}
    queue = deque([controller.id])
    while queue:
        node = queue.popleft()
        if node == target.id or depths[node] >= MAX_REPEATERS + 1:
            continue
        for other in sorted(graph[node]):
            if other not in depths:
                depths[other] = depths[node] + 1
                queue.append(other)
    if target.id not in depths:
        return Route(reason="No estimated route within four intermediate repeaters")

    # Widest path among shortest routes. Then reconstruct the lexicographically
    # smallest path at that bottleneck, so equal strengths have stable tie breaks.
    best = {controller.id: float("inf")}
    count = depths[target.id]
    for depth in range(1, count + 1):
        for node in sorted(n for n, d in depths.items() if d == depth):
            margins = [min(best[prev], link.margin_db) for prev, link in graph[node].items()
                       if depths.get(prev) == depth - 1 and prev in best]
            if margins:
                best[node] = max(margins)
    threshold = best[target.id]
    can_reach = {target.id}
    for depth in range(count - 1, -1, -1):
        for node in sorted(n for n, d in depths.items() if d == depth):
            if any(other in can_reach and depths[other] == depth + 1
                   and link.margin_db >= threshold - EPSILON
                   for other, link in graph[node].items()):
                can_reach.add(node)
    path = [controller.id]
    links = []
    while path[-1] != target.id:
        node = path[-1]
        other = min(n for n, link in graph[node].items()
                    if n in can_reach and depths[n] == depths[node] + 1
                    and link.margin_db >= threshold - EPSILON)
        links.append(graph[node][other])
        path.append(other)
    return Route(tuple(path), tuple(links))
