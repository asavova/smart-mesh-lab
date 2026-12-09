"""Bounded deterministic placement search, using the same mesh/RF engine."""
from dataclasses import dataclass
from math import hypot
from .geometry import Point, Bounds
from .network import DeviceKind, Installation, Route, find_route, cached_link

MAX_DEVICES = 16
MAX_TRIALS = 36


@dataclass(frozen=True)
class HealthRow:
    device_id: int
    enabled: bool
    route: Route

    @property
    def margin(self):
        return self.route.weakest_margin


@dataclass(frozen=True)
class Health:
    rows: tuple[HealthRow, ...]

    @property
    def active(self):
        return sum(row.enabled for row in self.rows)

    @property
    def reachable(self):
        return sum(row.enabled and row.route.reachable for row in self.rows)

    @property
    def weakest(self):
        return min((row.margin for row in self.rows if row.margin is not None), default=None)

    @property
    def mean(self):
        margins = [row.margin for row in self.rows if row.margin is not None]
        return sum(margins)/len(margins) if margins else None

    @property
    def score(self):
        # Connectivity dominates RF reserve. A small tolerance avoids moving
        # devices because of floating-point noise.
        return (self.reachable,
                round(self.weakest, 3) if self.weakest is not None else -1e6,
                round(self.mean, 3) if self.mean is not None else -1e6,
                -sum(len(row.route.links) for row in self.rows if row.route.reachable))


def assess(installation, cache=None):
    if cache is None:
        cache = {}
    return Health(tuple(HealthRow(d.id,d.enabled,find_route(installation,d.id,cache))
                        for d in installation.devices if d.kind != DeviceKind.CONTROLLER))


@dataclass(frozen=True)
class Suggestion:
    device_id: int | None
    old: Point | None
    new: Point | None
    before: Health
    after: Health
    trials: int
    reason: str


def _indoor_bounds(floor):
    exterior = [p for w in floor.walls if w.kind.value == "Exterior" for p in w.footprint]
    return Bounds.enclosing(exterior or [p for w in floor.walls for p in w.footprint])


def _candidates(installation, device):
    floor=installation.property.floor(device.floor)
    b=_indoor_bounds(floor)
    # Explore interior grid, staircase and local offsets. Never move endpoints.
    # Outlets and cable feasibility are not known; installer must approve.
    points=[Point(b.left+(b.right-b.left)*i/6,b.bottom+(b.top-b.bottom)*j/6)
            for i in range(1,6) for j in range(1,6)]
    points.extend(floor.stairs)
    for dx,dy in ((-1,0),(1,0),(0,-1),(0,1),(-2,0),(2,0),(0,-2),(0,2)):
        points.append(Point(device.position.x+dx,device.position.y+dy))
    occupied=[d.position for d in installation.devices if d.floor==device.floor and d.id!=device.id]
    unique=set()
    for p in points:
        if p in unique or p.distance_to(device.position)<.2:
            continue
        unique.add(p)
        if not (b.left+.25<=p.x<=b.right-.25 and b.bottom+.25<=p.y<=b.top-.25):
            continue
        if floor.wall_at(p,.20) is not None or any(p.distance_to(q)<.35 for q in occupied):
            continue
        yield p


def optimise(installation, selected_id=None, max_trials=MAX_TRIALS):
    if len(installation.devices)>MAX_DEVICES:
        raise ValueError(f"Placement search is limited to {MAX_DEVICES} devices")
    if not 1<=max_trials<=MAX_TRIALS:
        raise ValueError("Invalid trial limit")
    if installation.controller is None or not installation.controller.enabled:
        raise ValueError("An enabled controller is required")
    cache={}
    before=assess(installation,cache)
    if not before.active:
        raise ValueError("Install at least one enabled device besides the controller")
    movable=[d for d in installation.devices if d.enabled
             and (d.kind==DeviceKind.CONTROLLER or d.kind.forwards)
             and (selected_id is None or d.id==selected_id)]
    if not movable:
        raise ValueError("Select an enabled controller, plug or repeater")
    # Round-robin candidates so every movable device receives a fair share.
    candidates=[iter(_candidates(installation,d)) for d in movable]
    best=Suggestion(None,None,None,before,before,0,"No better single relocation found")
    rank=(before.score,0.,0,0.,0.)
    trials=0
    while candidates and trials<max_trials:
        next_candidates=[]
        next_devices=[]
        for device,points in zip(movable,candidates):
            if trials>=max_trials:
                break
            point=next(points,None)
            if point is None:
                continue
            next_candidates.append(points)
            next_devices.append(device)
            trial=installation.copy()
            trial.move(device.id,point)
            after=assess(trial,cache)
            trials+=1
            candidate_rank=(after.score,-point.distance_to(device.position),-device.id,-point.x,-point.y)
            if candidate_rank>rank and after.score>before.score:
                rank=candidate_rank
                best=Suggestion(device.id,device.position,point,before,after,trials,
                                "Improved estimated connectivity")
        candidates,movable=next_candidates,next_devices
    return Suggestion(best.device_id,best.old,best.new,before,best.after,trials,best.reason)
