"""Deterministic, approximate classic Z-Wave link budget and routing."""
from collections import deque
from dataclasses import dataclass, replace
from enum import Enum
from math import hypot, log10, sqrt, isfinite

from .geometry import Bounds, DisplayKind, DisplayLine, Material, Point, Property
from .rf import RadioSettings, predict
from .profiles import BY_KEY, BY_CATALOG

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
    SWITCH = "Light switch"
    DIMMER = "Dimmer"
    LOCK = "Door lock"
    THERMOSTAT = "Radiator thermostat"

    @property
    def forwards(self) -> bool:
        return self in (DeviceKind.PLUG, DeviceKind.REPEATER, DeviceKind.SWITCH, DeviceKind.DIMMER)


class Listening(str, Enum):
    ALWAYS = "AL"
    FREQUENT = "FL"
    SLEEPING = "NL"


EU_RATES = {9.6: 868.42, 40: 868.4, 100: 869.85}
DEFAULT_HOME = 0xA0000001


@dataclass(frozen=True)
class Device:
    id: int
    kind: DeviceKind
    name: str
    floor: int
    position: Point
    enabled: bool = True
    catalog_id: str | None = None
    model_id: str | None = None
    mount_height: float | None = None
    tx_override: float | None = None
    sensitivity_override: float | None = None
    home_id: int = DEFAULT_HOME
    node_id: int = 0
    controller_role: str | None = None
    generation: str = "unknown"
    rates: tuple[float, ...] = (9.6, 40, 100)
    listening: Listening = Listening.ALWAYS
    routing: bool = True
    beaming: bool = True
    wake_ms: int = 1000
    security: tuple[str, ...] = ()
    region: str = "EU"

    @property
    def forwards(self):
        return self.listening == Listening.ALWAYS and self.routing

    @property
    def is_primary(self):
        return self.kind == DeviceKind.CONTROLLER and self.controller_role == "primary"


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
        return self.primary(DEFAULT_HOME)

    @property
    def home_ids(self):
        return tuple(sorted({DEFAULT_HOME, *(d.home_id for d in self.devices)}))

    def primary(self, home_id):
        return next((d for d in self.devices if d.home_id == home_id and d.is_primary), None)

    def members(self, home_id):
        return tuple(d for d in self.devices if d.home_id == home_id)

    def _check_membership(self, kind, home_id, role, excluding=None):
        if not isinstance(home_id, int) or not 1 <= home_id <= 0xffffffff:
            raise ValueError("Home ID must be a nonzero 32-bit integer")
        members = [d for d in self.members(home_id) if d.id != excluding]
        if len(members) >= 232:
            raise ValueError("Classic mesh supports at most 232 nodes per Home ID")
        if kind == DeviceKind.CONTROLLER:
            if role not in ("primary", "secondary"):
                raise ValueError("Controller role must be primary or secondary")
            if role == "primary" and any(d.is_primary for d in members):
                raise ValueError("Only one controller is allowed per property network as primary")
        elif role is not None:
            raise ValueError("Only controllers have controller roles")
        used = {d.node_id for d in members}
        return next(i for i in range(1,233) if i not in used)

    def assign_network(self, device_id, home_id, role=None):
        d = self.get(device_id)
        role = (role or d.controller_role or "primary") if d.kind == DeviceKind.CONTROLLER else None
        node = self._check_membership(d.kind, home_id, role, d.id)
        return self._replace(d.id, home_id=home_id, controller_role=role,
                             node_id=d.node_id if d.home_id==home_id else node)

    def set_capabilities(self, device_id, *, generation="unknown", rates=(9.6,40,100),
                         listening=None, routing=None, beaming=None, wake_ms=1000,
                         security=(), region="EU"):
        d = self.get(device_id)
        rates = tuple(sorted(set(float(r) for r in rates)))
        if not rates or any(r not in EU_RATES for r in rates):
            raise ValueError("Unsupported classic data rate")
        if generation not in ("unknown","300","500","700","800"):
            raise ValueError("Unknown hardware generation")
        mode = Listening(listening) if listening is not None else d.listening
        routing = d.routing if routing is None else bool(routing)
        beaming = d.beaming if beaming is None else bool(beaming)
        if mode != Listening.ALWAYS and routing:
            raise ValueError("Sleeping devices cannot forward")
        if d.kind == DeviceKind.CONTROLLER and mode != Listening.ALWAYS:
            raise ValueError("Only always-listening controllers are modeled")
        if wake_ms not in (250,1000):
            raise ValueError("FLiRS interval must be 250 or 1000 ms")
        security=tuple(sorted(set(security)))
        if any(s not in ("S0","S2 Unauthenticated","S2 Authenticated","S2 Access") for s in security):
            raise ValueError("Unsupported security class")
        if region != "EU":
            raise ValueError("Only EU classic radio channels are modeled")
        return self._replace(d.id,generation=generation,rates=rates,listening=mode,
                             routing=routing,beaming=beaming,wake_ms=wake_ms,
                             security=security,region=region)

    @property
    def next_id(self):
        return self._next_id

    def reserve_next_id(self, value):
        if type(value) is not int or not max([0,*self._devices]) < value <= 2**53-1:
            raise ValueError("Invalid next device ID")
        self._next_id=value

    def get(self, device_id: int) -> Device:
        return self._devices[device_id]

    def _validate_position(self, floor: int, point: Point):
        bounds = placement_bounds(self.property, floor)
        if not (bounds.left - EPSILON <= point.x <= bounds.right + EPSILON
                and bounds.bottom - EPSILON <= point.y <= bounds.top + EPSILON):
            raise ValueError("Place the device within the property on this floor")

    def add(self, kind: DeviceKind, floor: int, point: Point, name: str | None = None,
            home_id: int = DEFAULT_HOME, controller_role: str | None = None,
            node_id: int | None = None, device_id: int | None = None) -> Device:
        role = (controller_role or "primary") if kind == DeviceKind.CONTROLLER else controller_role
        node = self._check_membership(kind,home_id,role)
        if node_id is not None:
            if not isinstance(node_id,int) or not 1<=node_id<=232 or any(d.node_id==node_id for d in self.members(home_id)):
                raise ValueError("Node ID must be unique within its Home ID and between 1 and 232")
            node=node_id
        self._validate_position(floor, point)
        device_id=self._next_id if device_id is None else device_id
        if type(device_id) is not int or not 1<=device_id<2**53-1 or device_id in self._devices:
            raise ValueError("Invalid or duplicate device ID")
        name = (name if name is not None else f"{kind.value} {self._next_id}").strip()
        if not name:
            raise ValueError("Device name cannot be empty")
        mode = Listening.SLEEPING if kind == DeviceKind.SENSOR else (
            Listening.FREQUENT if kind in (DeviceKind.LOCK,DeviceKind.THERMOSTAT) else Listening.ALWAYS)
        device = Device(device_id, kind, name, floor, point, home_id=home_id,
                        node_id=node,controller_role=role,listening=mode,
                        routing=mode==Listening.ALWAYS,beaming=mode==Listening.ALWAYS)
        self._devices[device.id] = device
        self._next_id = max(self._next_id,device.id+1)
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
        profile = BY_CATALOG.get(catalog_id)
        if profile:
            return self.set_model(device_id, profile.key)
        return self._replace(device_id, catalog_id=catalog_id, model_id=None,
                             generation="unknown",rates=(9.6,40,100),tx_override=None,sensitivity_override=None)

    def set_model(self, device_id: int, model_id: str | None):
        if model_id is None:
            return self._replace(device_id, model_id=None, catalog_id=None,
                                 generation="unknown",rates=(9.6,40,100),tx_override=None,sensitivity_override=None)
        profile = BY_KEY[model_id]
        if profile.kind != self.get(device_id).kind.value:
            raise ValueError("Product role does not match the device kind")
        generation=next((g for g in ('300','500','700','800') if profile.generation.startswith(g)), 'unknown')
        return self._replace(device_id, model_id=profile.key, catalog_id=profile.catalog_key,
                             generation=generation, tx_override=None, sensitivity_override=None,
                             rates=(9.6,40) if generation=='300' else (9.6,40,100))

    def set_radio_overrides(self, device_id: int, mount_height=None,
                            tx_override=None, sensitivity_override=None):
        device = self.get(device_id)
        limits = ((mount_height, .01, self.property.floor(device.floor).clear_height),
                  (tx_override, -40, 20), (sensitivity_override, -130, -40))
        for value, minimum, maximum in limits:
            if value is not None and (not isfinite(value) or not minimum <= value <= maximum):
                raise ValueError("Radio override is outside the supported range")
        return self._replace(device_id, mount_height=mount_height, tx_override=tx_override,
                             sensitivity_override=sensitivity_override)

    def snapshot(self):
        return (self.radio, self.devices)

    def copy(self):
        other = Installation(self.property)
        other._devices = self._devices.copy()
        other._next_id = self._next_id
        other.radio = self.radio
        return other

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
    reverse_margin_db: float | None = None
    reverse_rx_dbm: float | None = None
    reverse_sinr_db: float | None = None
    rate_kbps: float = 40
    frequency_mhz: float = 868.4
    compatible: bool = True

    @property
    def margin_db(self) -> float:
        if self.rf_margin is not None:
            return min(self.rf_margin, self.reverse_margin_db) if self.reverse_margin_db is not None else self.rf_margin
        return LINK_BUDGET_DB - self.loss_db

    @property
    def reachable(self) -> bool:
        return self.compatible and self.margin_db >= -EPSILON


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
    profile = BY_KEY.get(device.model_id)
    height = device.mount_height if device.mount_height is not None else (
        profile.mount_height if profile else min(INSTALL_HEIGHT, floor.clear_height / 2))
    return floor.elevation + min(height, floor.clear_height)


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


def radio_parameters(device: Device, settings: RadioSettings):
    profile = BY_KEY.get(device.model_id)
    tx = device.tx_override if device.tx_override is not None else (
        profile.tx_dbm if profile and profile.tx_dbm is not None else settings.tx_dbm)
    sensitivity = device.sensitivity_override if device.sensitivity_override is not None else (
        profile.sensitivity_dbm if profile and profile.sensitivity_dbm is not None else settings.sensitivity_dbm)
    return tx, sensitivity


def _estimate_rf_rate(installation: Installation, a: Device, b: Device, rate: float) -> Link:
    model, settings = installation.property, installation.radio
    assert settings is not None
    settings = replace(settings,frequency_mhz=EU_RATES[rate])
    p = (a.position.x, a.position.y, device_height(model,a))
    q = (b.position.x, b.position.y, device_height(model,b))
    tx_a, rx_a = radio_parameters(a, settings)
    tx_b, rx_b = radio_parameters(b, settings)
    result = predict(model,p,q,replace(settings, tx_dbm=tx_a, sensitivity_dbm=rx_b))
    direct = result.rays[0]
    reverse_rssi = result.rx_dbm + tx_b - tx_a
    reverse_sinr = result.sinr_db + tx_b - tx_a
    reverse_margin = min(reverse_rssi-rx_a, reverse_sinr-settings.required_sinr_db)-settings.fade_margin_db
    return Link(a.id,b.id,direct.length,direct.wall_ids,direct.slabs,
                tx_a+settings.antenna_gain_db-result.rx_dbm,
                result.margin_db,result.rx_dbm,result.sinr_db,len(result.rays),
                reverse_margin,reverse_rssi,reverse_sinr,rate,EU_RATES[rate])


def estimate_rf_link(installation: Installation, a: Device, b: Device) -> Link:
    common = sorted(set(a.rates)&set(b.rates), reverse=True) if a.region==b.region else []
    if not common:
        return Link(a.id,b.id,0,(),(),0,compatible=False)
    links=[_estimate_rf_rate(installation,a,b,rate) for rate in common]
    return next((link for link in links if link.reachable),
                max(links,key=lambda link:link.margin_db))


def reverse_link(link: Link) -> Link:
    if link.rf_margin is None:
        return replace(link, source=link.target, target=link.source)
    return replace(link, source=link.target, target=link.source,
                   rf_margin=link.reverse_margin_db, reverse_margin_db=link.rf_margin,
                   rx_dbm=link.reverse_rx_dbm, reverse_rx_dbm=link.rx_dbm,
                   sinr_db=link.reverse_sinr_db, reverse_sinr_db=link.sinr_db)


def cached_link(installation, a, b, cache):
    # Immutable devices and radio settings form the key. Cache is scoped to one
    # property and one evaluation, never retained across unrelated properties.
    if a.id > b.id:
        return reverse_link(cached_link(installation, b, a, cache))
    key = (a,b,installation.radio)
    if cache is not None and key in cache:
        return cache[key]
    link = estimate_rf_link(installation,a,b) if installation.radio is not None else estimate_link(installation.property,a,b)
    common = set(a.rates)&set(b.rates)
    if not common or a.region!=b.region:
        link=replace(link,compatible=False)
    elif installation.radio is None:
        rate=max(common)
        link=replace(link,rate_kbps=rate,frequency_mhz=EU_RATES[rate])
    if cache is not None:
        cache[key] = link
    return link


def find_route(installation: Installation, target_id: int, cache=None, source_id=None,
               excluded_edges=()) -> Route:
    target = installation.get(target_id)
    controller = installation.primary(target.home_id) if source_id is None else installation.get(source_id)
    if controller is not None and controller.home_id != target.home_id:
        return Route(reason="Different Home IDs: no cross-network forwarding")
    if controller is None:
        return Route(reason="No controller installed")
    if not controller.enabled:
        return Route(reason="Controller is disabled")
    if not target.enabled:
        return Route(reason="Selected device is disabled")
    if target.id == controller.id:
        return Route((controller.id,), ())
    nodes = sorted((d for d in installation.members(target.home_id) if d.enabled
                    and (d.forwards or d.id in (controller.id, target.id))),
                   key=lambda d: d.id)
    graph: dict[int, dict[int, Link]] = {d.id: {} for d in nodes}
    for index, a in enumerate(nodes):
        for b in nodes[index + 1:]:
            if frozenset((a.id,b.id)) in excluded_edges:
                continue
            if (a.id==target.id and target.listening==Listening.FREQUENT and not b.beaming
                    or b.id==target.id and target.listening==Listening.FREQUENT and not a.beaming):
                continue
            link = cached_link(installation,a,b,cache)
            if link.reachable:
                graph[a.id][b.id] = link
                graph[b.id][a.id] = reverse_link(link)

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
