"""Portable, versioned Smart Mesh Lab projects; no external file references."""
from dataclasses import asdict, dataclass, fields
import json
from math import isfinite
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .geometry import (Point, Segment, Wall, WallType, Material, Bounds, Floor,
                       Property, DisplayKind, DisplayLine, DisplayArc, DisplayText)
from .network import Installation, DeviceKind, DEFAULT_HOME
from .rf import RadioSettings

FORMAT="smart-mesh-lab"
VERSION=1
MAX_PROJECT_BYTES=8*1024*1024
MAX_ID=2**53-1


@dataclass(frozen=True)
class ProjectView:
    homes: tuple[int,...]=(DEFAULT_HOME,)
    active_home: int=DEFAULT_HOME
    floor: int=1
    selected: int|None=None
    target: int|None=None
    role: str="primary"
    show_mesh: bool=True
    cycles: int=5
    interval_ms: int=1000
    outage: bool=False


@dataclass(frozen=True)
class Project:
    installation: Installation
    view: ProjectView


def plan_payload(model):
    floors=[]
    for floor in model.floors:
        walls=[{**asdict(w),"footprint":[asdict(p) for p in w.footprint],
                "length":w.length} for w in floor.walls]
        display=[{**asdict(item),"type":"line" if isinstance(item,DisplayLine)
                  else "arc" if isinstance(item,DisplayArc) else "text"} for item in floor.display]
        floors.append({**asdict(floor),"walls":walls,"display":display})
    return {"name":model.source.name,"bounds":asdict(model.bounds),"floors":floors}


def installation_from_payload(model,payload):
    installation=Installation(model)
    settings=payload.get("settings",{})
    if "interference_dbm" in settings:
        settings = {**settings, "interference_dbm": tuple(settings["interference_dbm"])}
    installation.radio=RadioSettings(**settings) if payload.get("physical",True) else None
    ids={}
    for item in sorted(payload["devices"], key=lambda item: int(item["id"])):
        client_id=int(item["id"])
        if client_id in ids:
            raise ValueError("Duplicate device ID")
        device=installation.add(DeviceKind(item["kind"]),int(item["floor"]),
                                Point(float(item["x"]),float(item["y"])),str(item["name"]),
                                int(item.get("home_id",DEFAULT_HOME)),item.get("controller_role"),item.get("node_id"),
                                device_id=client_id)
        installation.enable(device.id,bool(item["enabled"]))
        if item.get("model_id"):
            installation.set_model(device.id,item["model_id"])
        elif item.get("catalog_id"):
            installation.set_catalog(device.id,item["catalog_id"])
        installation.set_radio_overrides(device.id,item.get("mount_height"),
                                         item.get("tx_override"),item.get("sensitivity_override"))
        caps={k:item[k] for k in ("generation","rates","listening","routing","beaming","wake_ms","security","region") if k in item}
        if caps:
            installation.set_capabilities(device.id,**caps)
        ids[client_id]=device.id
    return installation,ids



def device_payload(device):
    data=asdict(device)
    position=data.pop("position")
    return {**data,**position}


def _integer(value, low, high, name):
    if type(value) is not int or not low<=value<=high:
        raise ValueError(f"Invalid {name}")
    return value


def _number(value, name, low=-1e6, high=1e6):
    if type(value) not in (int,float) or not isfinite(value) or not low<=value<=high:
        raise ValueError(f"Invalid {name}")
    return float(value)


def _boolean(value,name):
    if type(value) is not bool:
        raise ValueError(f"Invalid {name}")
    return value


def _text(value,name,limit=4096):
    if not isinstance(value,str) or not value.strip() or len(value)>limit:
        raise ValueError(f"Invalid {name}")
    return value


def _object(value, required, optional=()):
    if not isinstance(value,dict) or not set(required)<=value.keys() or value.keys()-set(required)-set(optional):
        raise ValueError("Missing or unexpected project fields")
    return value


def _array(value, name, limit):
    if not isinstance(value,(list,tuple)) or len(value)>limit:
        raise ValueError(f"Invalid {name}")
    return value


def _point(value):
    p=_object(value,("x","y"))
    return Point(_number(p["x"],"x"),_number(p["y"],"y"))


def _segment(value):
    s=_object(value,("start","end"))
    result=Segment(_point(s["start"]),_point(s["end"]))
    if result.length<=1e-8:
        raise ValueError("Zero-length segment")
    return result


def _bounds(value):
    b=_object(value,("left","bottom","right","top"))
    result=Bounds(*(_number(b[k],k) for k in ("left","bottom","right","top")))
    if result.left>=result.right or result.bottom>=result.top:
        raise ValueError("Invalid slab bounds")
    return result


def _display(value,number):
    kind=DisplayKind(value["kind"])
    typ=value["type"]
    if kind in (DisplayKind.YARD,DisplayKind.GATE) and number!=1:
        raise ValueError("Yard and gate must be on floor 1")
    if typ=="line" and kind!=DisplayKind.LABEL:
        _object(value,("kind","type","segment"))
        return DisplayLine(kind,_segment(value["segment"]))
    if typ=="arc" and kind==DisplayKind.DOOR:
        _object(value,("kind","type","center","radius","start_angle","end_angle"))
        return DisplayArc(kind,_point(value["center"]),_number(value["radius"],"radius",1e-8),
                          _number(value["start_angle"],"start angle"),_number(value["end_angle"],"end angle"))
    if typ=="text" and kind in (DisplayKind.LABEL,DisplayKind.DIMENSION):
        _object(value,("kind","type","position","text","height"))
        label=value["text"]
        if not isinstance(label,str) or len(label)>4096:
            raise ValueError("Invalid plan label")
        return DisplayText(kind,_point(value["position"]),label,_number(value["height"],"text height",1e-8))
    raise ValueError("Unsupported display entity")


def property_payload(model):
    # Store canonical geometry, not renderer-derived footprint/length/bounds.
    floors=[]
    for f in model.floors:
        row=asdict(f)
        row["display"]=[{**asdict(d),"type":"line" if isinstance(d,DisplayLine)
                         else "arc" if isinstance(d,DisplayArc) else "text"} for d in f.display]
        floors.append(row)
    return {"name":model.source.name,"floors":floors}


def property_from_payload(value):
    _object(value,("name","floors"))
    name=_text(value["name"],"plan name",255)
    if name in (".","..") or "/" in name or "\\" in name or any(ord(c)<32 for c in name):
        raise ValueError("Invalid plan name")
    floors=[]
    expected_z=0.
    for number,f in enumerate(_array(value["floors"],"floors",3),1):
        _object(f,tuple(x.name for x in fields(Floor)))
        if _integer(f["number"],1,3,"floor number")!=number:
            raise ValueError("Floors must start at 1 and be contiguous")
        z=_number(f["elevation"],"elevation",0,100)
        h=_number(f["clear_height"],"clear height",1e-8,10)
        slab=_number(f["slab_thickness"],"slab thickness",1e-8,2)
        if abs(z-expected_z)>1e-6:
            raise ValueError("Non-contiguous floor elevations")
        walls=[];ids=set();segments=set()
        for w in _array(f["walls"],"walls",10000):
            _object(w,tuple(x.name for x in fields(Wall)))
            wid=_text(w["id"],"wall ID",128)
            seg=_segment(w["segment"])
            if wid in ids or frozenset((seg.start,seg.end)) in segments or _integer(w["floor"],1,3,"wall floor")!=number:
                raise ValueError("Duplicate wall or incorrect wall floor")
            ids.add(wid);segments.add(frozenset((seg.start,seg.end)))
            walls.append(Wall(wid,number,Material(w["material"]),seg,
                              _number(w["thickness"],"thickness",1e-8,2),
                              _number(w["height"],"wall height",1e-8,h+1e-6),WallType(w["kind"])))
        if not walls:
            raise ValueError("Floor must contain walls")
        slab_bounds=_bounds(f["slab_bounds"]) if f["slab_bounds"] is not None else None
        voids=tuple(_bounds(v) for v in _array(f["slab_voids"],"slab openings",10000))
        if voids and (slab_bounds is None or any(v.left<slab_bounds.left or v.right>slab_bounds.right or
                v.bottom<slab_bounds.bottom or v.top>slab_bounds.top for v in voids)):
            raise ValueError("Slab openings must lie inside explicit slab")
        floors.append(Floor(number,tuple(walls),tuple(_display(d,number) for d in _array(f["display"],"display",20000)),
                            tuple(_point(p) for p in _array(f["stairs"],"stairs",10000)),z,h,slab,
                            _boolean(f["dimensions_explicit"],"explicit dimensions"),Material(f["slab_material"]),slab_bounds,voids))
        expected_z=z+h+slab
    if not floors:
        raise ValueError("Project requires a floor")
    result=Property(Path(name),tuple(floors))
    if len(floors)>1 and not result.common_stairs:
        raise ValueError("Multi-storey plans need a shared staircase")
    return result


def _radio(value):
    if value is None:
        return None
    _object(value,tuple(x.name for x in fields(RadioSettings)))
    values={k:_number(v,k,-200,200) for k,v in value.items()
            if k not in ("frequency_mhz","interference_dbm","reflections","coherent")}
    values["frequency_mhz"]=_number(value["frequency_mhz"],"frequency",860,880)
    values["interference_dbm"]=tuple(_number(v,"interference",-200,100) for v in _array(value["interference_dbm"],"interference",256))
    for k in ("reflections","coherent"):
        values[k]=_boolean(value[k],k)
    return RadioSettings(**values)


def _validate_devices(devices):
    from .network import Device
    required=set(x.name for x in fields(Device))-{"position"}
    required.update(("x","y"))
    for d in _array(devices,"devices",4096):
        _object(d,required)
        _integer(d["id"],1,MAX_ID-1,"device ID")
        _integer(d["node_id"],1,232,"node ID")
        _integer(d["home_id"],1,0xffffffff,"Home ID")
        _integer(d["floor"],1,3,"device floor")
        _text(d["name"],"device name")
        for key in ("model_id","catalog_id","controller_role"):
            if d[key] is not None:
                _text(d[key],key)
        for key in ("enabled","routing","beaming"):
            _boolean(d[key],key)
        for key in ("x","y"):
            _number(d[key],key)
        for key in ("mount_height","tx_override","sensitivity_override"):
            if d[key] is not None:
                _number(d[key],key)
        for rate in _array(d["rates"],"rates",3):
            _number(rate,"rate")
        for sec in _array(d["security"],"security classes",4):
            _text(sec,"security class")
        _integer(d["wake_ms"],250,1000,"wake interval")
        if d["kind"]=="Controller" and d["controller_role"] not in ("primary","secondary"):
            raise ValueError("Controller role required")


def _view(value,installation):
    _object(value,tuple(x.name for x in fields(ProjectView)))
    homes=tuple(_integer(h,1,0xffffffff,"Home ID") for h in _array(value["homes"],"Home IDs",4096))
    if len(set(homes))!=len(homes) or not set(installation.home_ids)<=set(homes):
        raise ValueError("Missing or duplicate Home IDs")
    active=_integer(value["active_home"],1,0xffffffff,"active Home ID")
    if active not in homes:
        raise ValueError("Unknown active network")
    floor=_integer(value["floor"],1,3,"active floor")
    installation.property.floor(floor)
    for k in ("selected","target"):
        if value[k] is not None:
            installation.get(_integer(value[k],1,MAX_ID-1,k))
    if value["role"] not in ("primary","secondary"):
        raise ValueError("Invalid controller placement role")
    return ProjectView(homes,active,floor,value["selected"],value["target"],value["role"],
                       _boolean(value["show_mesh"],"show mesh"),_integer(value["cycles"],1,100,"cycles"),
                       _integer(value["interval_ms"],1,3600000,"interval"),_boolean(value["outage"],"outage"))


def _decode(value):
    _object(value,("format","version","plan","devices","radio","view","next_id"))
    if value["format"]!=FORMAT or type(value["version"]) is not int or value["version"]!=VERSION:
        raise ValueError("Unsupported Smart Mesh Lab project format/version")
    model=property_from_payload(value["plan"])
    radio=_radio(value["radio"])
    _validate_devices(value["devices"])
    i,_=installation_from_payload(model,{"devices":value["devices"],"physical":radio is not None,
                                        "settings":asdict(radio) if radio else {}})
    # Reject mismatched identities rather than silently selecting a different profile.
    for d in value["devices"]:
        restored=i.get(d["id"])
        if restored.model_id!=d["model_id"] or restored.catalog_id!=d["catalog_id"]:
            raise ValueError("Inconsistent device model/catalog identity")
    i.reserve_next_id(_integer(value["next_id"],1,MAX_ID,"next device ID"))
    return Project(i,_view(value["view"],i))


def _unique_pairs(pairs):
    result={}
    for k,v in pairs:
        if k in result:
            raise ValueError(f"Duplicate project key: {k}")
        result[k]=v
    return result


def _reject_constant(value):
    raise ValueError(f"Invalid JSON number: {value}")


def decode_project(data):
    if len(data)>MAX_PROJECT_BYTES:
        raise ValueError("Project exceeds 8 MiB")
    try:
        return _decode(json.loads(data,object_pairs_hook=_unique_pairs,parse_constant=_reject_constant))
    except (ValueError,KeyError,TypeError,AttributeError,OverflowError,RecursionError) as exc:
        raise ValueError(f"Invalid project: {exc}") from exc


def _encode(project):
    i=project.installation
    value={"format":FORMAT,"version":VERSION,"plan":property_payload(i.property),
           "devices":[device_payload(d) for d in i.devices],"radio":asdict(i.radio) if i.radio else None,
           "view":asdict(project.view),"next_id":i.next_id}
    return (json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2)+"\n").encode("utf-8")


def encode_project(project):
    # Normalize numeric representations on the first write. This makes
    # save/open/save stable even when original scenario points were integers.
    canonical=decode_project(_encode(project))
    data=_encode(canonical)
    if len(data)>MAX_PROJECT_BYTES:
        raise ValueError("Project exceeds 8 MiB")
    return data


def project_from_payload(model,payload):
    i,_=installation_from_payload(model,payload)
    i.reserve_next_id(payload["next_id"])
    view=_view(payload["view"],i)
    return Project(i,view)


def load_project(path):
    with Path(path).open("rb") as stream:
        return decode_project(stream.read(MAX_PROJECT_BYTES+1))


def save_project(path,project):
    data=encode_project(project)
    destination=Path(path)
    temp=None
    try:
        with NamedTemporaryFile(dir=destination.parent,prefix=".mesh-",delete=False) as stream:
            temp=Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp,destination)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
