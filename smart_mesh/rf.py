"""Physics-based exploratory RF estimator; not field validated.
ITU-R P.2040-4, section 2.2.2 and table 3.
"""
from dataclasses import dataclass
from math import sqrt, log10, pi, isfinite
import cmath
from .geometry import Material, Point

C = 299792458.0
EPS0 = 8.8541878128e-12
EPS = 1e-8
# Relative permittivity and conductivity power-law parameters and lower
# frequency limit in GHz; concrete, brick and plasterboard extrapolate at 868 MHz.
MATERIALS = {
    Material.CONCRETE: (5.24, 0, .0462, .7822, 1),
    Material.BRICK: (3.91, 0, .0238, .16, 1),
    Material.DRYWALL: (2.73, 0, .0085, .9395, 1),
    Material.WOOD: (1.99, 0, .0047, 1.0718, .001),
}


@dataclass(frozen=True)
class RadioSettings:
    frequency_mhz: float = 868.4
    tx_dbm: float = 0.0
    sensitivity_dbm: float = -101.5
    antenna_gain_db: float = -3.0
    fade_margin_db: float = 18.0
    noise_dbm: float = -112.0
    required_sinr_db: float = 10.0
    interference_dbm: tuple[float, ...] = ()
    reflections: bool = True
    coherent: bool = False

    def __post_init__(self):
        if not all(isfinite(x) for x in (self.frequency_mhz, self.tx_dbm,
                   self.sensitivity_dbm, self.antenna_gain_db, self.fade_margin_db,
                   self.noise_dbm, self.required_sinr_db, *self.interference_dbm)):
            raise ValueError("Non-finite radio setting")
        if not 860 <= self.frequency_mhz <= 880 or self.fade_margin_db < 0:
            raise ValueError("Invalid frequency or fade margin")


@dataclass(frozen=True)
class Ray:
    points: tuple[tuple[float, float, float], ...]
    field: complex
    wall_ids: tuple[tuple[int, str], ...]
    slabs: tuple[int, ...]
    reflected_wall: str | None = None

    @property
    def length(self):
        return sum(distance(a,b) for a,b in zip(self.points,self.points[1:]))


@dataclass(frozen=True)
class RFResult:
    rays: tuple[Ray, ...]
    rx_dbm: float
    sinr_db: float
    margin_db: float
    extrapolated_materials: tuple[str, ...]


def distance(a,b):
    return sqrt(sum((x-y)**2 for x,y in zip(a,b)))


def power_db(power):
    return 10*log10(max(power,1e-30))


def free_space_loss(distance_m,frequency_mhz):
    wavelength=C/(frequency_mhz*1e6)
    return 20*log10(4*pi*max(distance_m,wavelength/(4*pi))/wavelength)


def permittivity(material,frequency_mhz):
    a,b,c,d,_=MATERIALS[material]
    f=frequency_mhz/1000
    return complex(a*f**b,-c*f**d/(2*pi*frequency_mhz*1e6*EPS0))


def slab_coefficients(material,thickness,cosine,frequency_mhz):
    """TE-polarised air/dielectric/air plane wave at a finite slab."""
    cosine=min(1.,max(.0001,abs(cosine)))
    n=cmath.sqrt(permittivity(material,frequency_mhz)-(1-cosine*cosine))
    r=(cosine-n)/(cosine+n)
    q=2*pi*frequency_mhz*1e6/C*thickness*n
    phase=cmath.exp(-1j*q)
    denominator=1-r*r*phase*phase
    reflection=r*(1-phase*phase)/denominator
    transmission=(1-r*r)*phase/denominator
    # Free-space ray already includes phase of displaced air.
    transmission*=cmath.exp(1j*2*pi*frequency_mhz*1e6/C*thickness*cosine)
    return reflection,transmission


def clip_box(start,end,bounds):
    lo,hi=0.,1.
    for a,b,(minimum,maximum) in zip(start,end,bounds):
        delta=b-a
        if abs(delta)<EPS:
            if a<=minimum+EPS or a>=maximum-EPS:
                return None
            continue
        p,q=sorted(((minimum-a)/delta,(maximum-a)/delta))
        lo,hi=max(lo,p),min(hi,q)
        if hi-lo<=EPS:
            return None
    return lo,hi


def _wall_hit(wall,floor,a,b):
    ax,ay=wall.local(Point(*a[:2]))
    bx,by=wall.local(Point(*b[:2]))
    return clip_box((ax,ay,a[2]),(bx,by,b[2]),
                    ((0,wall.length),(-wall.thickness/2,wall.thickness/2),
                     (floor.elevation,floor.elevation+wall.height)))


def _slab_bounds(floor):
    if floor.slab_bounds is not None:
        b=floor.slab_bounds
        return ((b.left,b.right),(b.bottom,b.top),(floor.ceiling_elevation,floor.slab_top))
    exterior=[p for w in floor.walls if w.kind.value=="Exterior" for p in w.footprint]
    points=exterior or [p for w in floor.walls for p in w.footprint]
    return ((min(p.x for p in points),max(p.x for p in points)),
            (min(p.y for p in points),max(p.y for p in points)),
            (floor.ceiling_elevation,floor.slab_top))


def _slab_chord(floor,a,b):
    hit=clip_box(a,b,_slab_bounds(floor))
    if not hit:
        return 0.
    # Subtract union of all void intervals, not individual overlapping holes.
    intervals=[]
    for v in floor.slab_voids:
        part=clip_box(a,b,((v.left,v.right),(v.bottom,v.top),
                          (floor.ceiling_elevation,floor.slab_top)))
        if part:
            lo,hi=max(hit[0],part[0]),min(hit[1],part[1])
            if hi>lo:
                intervals.append((lo,hi))
    cursor=hit[0]
    remaining=0.
    for lo,hi in sorted(intervals):
        remaining+=max(0.,lo-cursor)
        cursor=max(cursor,hi)
    remaining+=max(0.,hit[1]-cursor)
    return remaining*distance(a,b)


def _transmission(material,thickness,cosine,chord,settings):
    if cosine<EPS or chord*cosine<thickness*.98:
        index=cmath.sqrt(permittivity(material,settings.frequency_mhz))
        return cmath.exp(-1j*2*pi*settings.frequency_mhz*1e6/C*chord*(index-1))
    return slab_coefficients(material,thickness,cosine,settings.frequency_mhz)[1]


def _ray(model,points,settings,reflection=1+0j,skip=None):
    factor=1+0j
    walls=set()
    slabs=set()
    length=sum(distance(a,b) for a,b in zip(points,points[1:]))
    for a,b in zip(points,points[1:]):
        segment_length=distance(a,b)
        if segment_length<EPS:
            continue
        for floor in model.floors:
            for wall in floor.walls:
                key=(floor.number,wall.id)
                if key==skip:
                    continue
                hit=_wall_hit(wall,floor,a,b)
                if hit:
                    walls.add(key)
                    _,ay=wall.local(Point(*a[:2]))
                    _,by=wall.local(Point(*b[:2]))
                    factor*=_transmission(wall.material,wall.thickness,
                        abs(by-ay)/segment_length,(hit[1]-hit[0])*segment_length,settings)
            if floor.number<len(model.floors):
                chord=_slab_chord(floor,a,b)
                if chord>EPS:
                    slabs.add(floor.number)
                    factor*=_transmission(floor.slab_material,floor.slab_thickness,
                        abs(b[2]-a[2])/segment_length,chord,settings)
    spreading=10**(-free_space_loss(length,settings.frequency_mhz)/20)
    phase=cmath.exp(-1j*2*pi*settings.frequency_mhz*1e6/C*length)
    return Ray(tuple(points),spreading*phase*factor*reflection,
               tuple(sorted(walls)),tuple(sorted(slabs)),skip[1] if skip else None)


def _reflection_point(wall,floor,a,b):
    ax,ay=wall.local(Point(*a[:2]))
    bx,by=wall.local(Point(*b[:2]))
    side=wall.thickness/2 if ay>0 else -wall.thickness/2
    da,db=ay-side,by-side
    if da*db<=EPS or min(abs(da),abs(db))<EPS:
        return None
    t=da/(da+db)
    along=ax+t*(bx-ax)
    z=a[2]+t*(b[2]-a[2])
    if not (EPS<along<wall.length-EPS and floor.elevation<z<floor.elevation+wall.height):
        return None
    p,q=wall.segment.start,wall.segment.end
    dx,dy=(q.x-p.x)/wall.length,(q.y-p.y)/wall.length
    hit=(p.x+along*dx-side*dy,p.y+along*dy+side*dx,z)
    return hit,abs(da)/max(distance(a,hit),EPS)


def predict(model,a,b,settings=RadioSettings()):
    rays=[_ray(model,(a,b),settings)]
    if settings.reflections:
        for floor in model.floors:
            for wall in floor.walls:
                reflected=_reflection_point(wall,floor,a,b)
                if reflected is not None:
                    hit,cosine=reflected
                    coefficient=slab_coefficients(wall.material,wall.thickness,cosine,settings.frequency_mhz)[0]
                    rays.append(_ray(model,(a,hit,b),settings,coefficient,(floor.number,wall.id)))
    power=abs(sum(r.field for r in rays))**2 if settings.coherent else sum(abs(r.field)**2 for r in rays)
    rx=settings.tx_dbm+settings.antenna_gain_db+power_db(power)
    noise=power_db(10**(settings.noise_dbm/10)+sum(10**(x/10) for x in settings.interference_dbm))
    sinr=rx-noise
    margin=min(rx-settings.sensitivity_dbm,sinr-settings.required_sinr_db)-settings.fade_margin_db
    used={(floor.number,w.id):w.material for floor in model.floors for w in floor.walls}
    materials={used[k] for ray in rays for k in ray.wall_ids}
    materials.update(model.floor(n).slab_material for ray in rays for n in ray.slabs)
    materials.update(w.material for floor in model.floors for w in floor.walls
                     if any(r.reflected_wall==w.id for r in rays))
    extrapolated=tuple(sorted(m.value for m in materials if settings.frequency_mhz/1000<MATERIALS[m][4]))
    return RFResult(tuple(rays),rx,sinr,margin,extrapolated)
