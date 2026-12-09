"""Local-only HTTP API for the Canvas installer. No cloud services."""
import argparse
from dataclasses import asdict, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from urllib.parse import unquote

from .catalog import load_catalog, install_full_catalog
from .geometry import Point, DisplayArc, DisplayLine
from .importer import load_plan
from .network import Installation, DeviceKind, find_route, DEFAULT_HOME
from .optimizer import assess, optimise
from .profiles import PROFILES
from .traffic import simulate, workload
from .project import (plan_payload, installation_from_payload, encode_project, decode_project,
                      project_from_payload, device_payload, MAX_PROJECT_BYTES)
from .rf import RadioSettings
from .scenarios import EXAMPLES, SCENARIOS, populate

WEB=Path(__file__).resolve().parent.parent/"web"
MAX_BODY=MAX_PROJECT_BYTES


def route_payload(route, reverse):
    return {"ids":[reverse[i] for i in route.ids],"reason":route.reason,
            "reachable":route.reachable,"margin":route.weakest_margin,
            "links":[{**asdict(link),"margin_db":link.margin_db,
                      "source":reverse[link.source],"target":reverse[link.target]}
                     for link in route.links]}


def calculate(model,payload):
    installation,ids=installation_from_payload(model,payload)
    target=payload.get("target")
    return None if target is None else route_payload(find_route(installation,ids[int(target)]),
                                                        {v:k for k,v in ids.items()})


def health_payload(health,reverse):
    return {"active":health.active,"reachable":health.reachable,"weakest":health.weakest,
            "mean":health.mean,"rows":[{"id":reverse[r.device_id],"enabled":r.enabled,
                                        "route":route_payload(r.route,reverse)} for r in health.rows]}


def network_payload(model,payload):
    installation,ids=installation_from_payload(model,payload)
    reverse={v:k for k,v in ids.items()}
    cache={}
    health=assess(installation,cache)
    target=payload.get("target")
    route=None if target is None else route_payload(find_route(installation,ids[int(target)],cache),reverse)
    return {"health":health_payload(health,reverse),"route":route,
            "networks":[{"home_id":home,"nodes":len(installation.members(home)),
                         "primary":reverse[installation.primary(home).id] if installation.primary(home) else None}
                        for home in installation.home_ids]}


def optimisation_payload(model,payload):
    installation,ids=installation_from_payload(model,payload)
    reverse={v:k for k,v in ids.items()}
    selected=payload.get("selected")
    suggestion=optimise(installation,None if selected is None else ids[int(selected)])
    return {"device_id":reverse[suggestion.device_id] if suggestion.device_id is not None else None,
            "old":asdict(suggestion.old) if suggestion.old else None,
            "new":asdict(suggestion.new) if suggestion.new else None,
            "before":health_payload(suggestion.before,reverse),
            "after":health_payload(suggestion.after,reverse),
            "trials":suggestion.trials,"reason":suggestion.reason}


def traffic_payload(model,payload):
    installation,ids=installation_from_payload(model,payload)
    outage=payload.get("outage")
    result=simulate(installation,workload(installation,int(payload.get("count",3)),
                    int(payload.get("interval_ms",1000))),
                    ids[int(outage)] if outage is not None else None,payload.get("outage_ms"))
    output=asdict(result)
    reverse={v:k for k,v in ids.items()}
    for e in output["events"]:
        for k in ("source","target","device","receiver"):
            if k in e:
                e[k]=reverse[e[k]]
        if "route" in e:
            e["route"]=[reverse[i] for i in e["route"]]
    return output


def make_handler(plans, directory, catalog):
    class Handler(BaseHTTPRequestHandler):
        def _send(self,status,body,mime="application/json"):
            data=json.dumps(body).encode() if mime=="application/json" else body
            self.send_response(status)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=MAX_BODY:
                raise ValueError("Request body size is invalid")
            return self.rfile.read(length)

        def do_GET(self):
            try:
                if self.path in ("/","/app.js","/style.css"):
                    name,mime={"/":("index.html","text/html; charset=utf-8"),
                               "/app.js":("dist/app.js","text/javascript; charset=utf-8"),
                               "/style.css":("style.css","text/css; charset=utf-8")}[self.path]
                    self._send(200,(WEB/name).read_bytes(),mime)
                elif self.path=="/api/catalog":
                    self._send(200,[asdict(p) for p in catalog])
                elif self.path=="/api/profiles":
                    self._send(200,[asdict(p) for p in PROFILES])
                elif self.path.startswith("/api/plan/"):
                    key=self.path.rsplit("/",1)[1]
                    self._send(200,plan_payload(plans[key]))
                elif self.path.startswith("/api/example/"):
                    index=int(self.path.rsplit("/",1)[1])
                    if not 0<=index<len(SCENARIOS):
                        raise ValueError("Unknown example")
                    scenario=SCENARIOS[index]
                    model=plans[scenario.file]
                    installation=populate(Installation(model),scenario)
                    self._send(200,{"key":scenario.file,"plan":plan_payload(model),
                                    "devices":[{"id":d.id,"kind":d.kind,"name":d.name,
                                                "floor":d.floor,"x":d.position.x,"y":d.position.y,
                                                "enabled":d.enabled,"home_id":d.home_id,
                                                "controller_role":d.controller_role,"node_id":d.node_id} for d in installation.devices]})
                else:
                    self._send(404,{"error":"Not found"})
            except (ValueError,KeyError,OSError) as exc:
                self._send(400,{"error":str(exc)})

        def do_POST(self):
            # Reject cross-origin writes. The server is bound to loopback only.
            origin=self.headers.get("Origin")
            if origin and origin!=f"http://{self.headers.get('Host')}":
                self._send(403,{"error":"Cross-origin request rejected"})
                return
            nonlocal catalog
            try:
                if self.path=="/api/catalog/install":
                    catalog=install_full_catalog()
                    self._send(200,[asdict(p) for p in catalog])
                elif self.path=="/api/import":
                    key=uuid4().hex+".dxf"
                    path=directory/key
                    path.write_bytes(self._body())
                    try:
                        model=load_plan(path)
                        name=unquote(self.headers.get('X-Plan-Name',''))
                        if name and name not in ('.','..') and len(name)<=255 and '/' not in name and chr(92) not in name and not any(ord(c)<32 for c in name):
                            model=replace(model,source=Path(name))
                    finally:
                        path.unlink(missing_ok=True)
                    plans[key]=model
                    self._send(200,{"key":key,"plan":plan_payload(model)})
                elif self.path=="/api/project/save":
                    payload=json.loads(self._body())
                    project=project_from_payload(plans[payload["key"]],payload)
                    self._send(200,encode_project(project),"application/json; charset=utf-8")
                elif self.path=="/api/project/open":
                    project=decode_project(self._body())
                    key=uuid4().hex+".project"
                    plans[key]=project.installation.property
                    self._send(200,{"key":key,"plan":plan_payload(project.installation.property),
                                    "devices":[device_payload(d) for d in project.installation.devices],
                                    "radio":asdict(project.installation.radio) if project.installation.radio else None,
                                    "view":asdict(project.view),"next_id":project.installation.next_id})
                elif self.path in ("/api/route","/api/network","/api/optimise","/api/traffic"):
                    payload=json.loads(self._body())
                    action={"/api/route":calculate,"/api/network":network_payload,
                            "/api/optimise":optimisation_payload,"/api/traffic":traffic_payload}[self.path]
                    self._send(200,action(plans[payload["key"]],payload))
                else:
                    self._send(404,{"error":"Not found"})
            except (ValueError,KeyError,TypeError,OSError,OverflowError,RecursionError) as exc:
                self._send(400,{"error":str(exc)})
    return Handler


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--catalog",type=Path)
    args=parser.parse_args()
    if not (WEB/"dist/app.js").is_file():
        parser.error("Build browser assets first: npm --prefix web install && npm --prefix web run build")
    plans={p.name:load_plan(p) for p in EXAMPLES.glob("*.dxf")}
    catalog=load_catalog(args.catalog) if args.catalog else load_catalog()
    with TemporaryDirectory() as temp:
        server=ThreadingHTTPServer(("127.0.0.1",args.port),make_handler(plans,Path(temp),catalog))
        print(f"Smart Mesh Lab: http://127.0.0.1:{args.port}",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


if __name__=="__main__":
    main()
