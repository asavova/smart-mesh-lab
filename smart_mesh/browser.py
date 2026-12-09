"""Local-only HTTP API for the Canvas installer. No cloud services."""
import argparse
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .catalog import load_catalog
from .geometry import Point, DisplayArc, DisplayLine
from .importer import load_plan
from .network import Installation, DeviceKind, find_route
from .rf import RadioSettings
from .scenarios import EXAMPLES, SCENARIOS, populate

WEB=Path(__file__).resolve().parent.parent/"web"
MAX_BODY=8*1024*1024


def plan_payload(model):
    floors=[]
    for floor in model.floors:
        walls=[{**asdict(w),"footprint":[asdict(p) for p in w.footprint],
                "length":w.length} for w in floor.walls]
        display=[{**asdict(item),"type":"line" if isinstance(item,DisplayLine)
                  else "arc" if isinstance(item,DisplayArc) else "text"} for item in floor.display]
        floors.append({**asdict(floor),"walls":walls,"display":display})
    return {"name":model.source.name,"bounds":asdict(model.bounds),"floors":floors}


def calculate(model,payload):
    installation=Installation(model)
    settings=payload.get("settings",{})
    installation.radio=RadioSettings(**settings) if payload.get("physical",True) else None
    ids={}
    for item in payload["devices"]:
        client_id=int(item["id"])
        if client_id in ids:
            raise ValueError("Duplicate device ID")
        device=installation.add(DeviceKind(item["kind"]),int(item["floor"]),
                                Point(float(item["x"]),float(item["y"])),str(item["name"]))
        installation.enable(device.id,bool(item["enabled"]))
        ids[client_id]=device.id
    if len(ids)>232:
        raise ValueError("Classic mesh supports at most 232 nodes")
    target=payload.get("target")
    if target is None:
        return None
    route=find_route(installation,ids[int(target)])
    reverse={v:k for k,v in ids.items()}
    return {"ids":[reverse[i] for i in route.ids],"reason":route.reason,
            "reachable":route.reachable,"margin":route.weakest_margin,
            "links":[{**asdict(link),"margin_db":link.margin_db,
                      "source":reverse[link.source],"target":reverse[link.target]}
                     for link in route.links]}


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
                                                "enabled":d.enabled} for d in installation.devices]})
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
            try:
                if self.path=="/api/import":
                    key=uuid4().hex+".dxf"
                    path=directory/key
                    path.write_bytes(self._body())
                    try:
                        model=load_plan(path)
                    finally:
                        path.unlink(missing_ok=True)
                    plans[key]=model
                    self._send(200,{"key":key,"plan":plan_payload(model)})
                elif self.path=="/api/route":
                    payload=json.loads(self._body())
                    self._send(200,calculate(plans[payload["key"]],payload))
                else:
                    self._send(404,{"error":"Not found"})
            except (ValueError,KeyError,TypeError,OSError) as exc:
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
