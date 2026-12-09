export {};
type Point={x:number,y:number};
type Wall={id:string,material:string,kind:string,thickness:number,height:number,length:number,footprint:Point[]};
type Display={type:string,kind:string,segment?:{start:Point,end:Point},position?:Point,text?:string,height?:number,center?:Point,radius?:number,start_angle?:number,end_angle?:number};
type Floor={number:number,walls:Wall[],display:Display[],stairs:Point[],elevation:number,clear_height:number,slab_thickness:number};
type Plan={name:string,bounds:{left:number,right:number,bottom:number,top:number},floors:Floor[]};
type Device={id:number,kind:string,name:string,floor:number,x:number,y:number,enabled:boolean,catalog_id?:string};
type Route={ids:number[],reachable:boolean,reason:string,margin:number|null,links:{margin_db:number,rx_dbm:number|null,sinr_db:number|null}[]};
type Product={key:string,manufacturer:string,label:string,description:string};
const el=<T extends HTMLElement>(id:string)=>document.getElementById(id) as T;
const canvas=el<HTMLCanvasElement>("plan"),ctx=canvas.getContext("2d")!;
let plan:Plan, key="single_storey.dxf",floor=1,devices:Device[]=[],selected:number|null=null,target:number|null=null,route:Route|null=null;
let placing="",scale=30,ox=0,oy=0,nextId=1,serial=0,products:Product[]=[];
const kinds=["Controller","Smart plug","Dedicated repeater","Battery sensor"];
const colors:Record<string,string>={"Controller":"#234f80","Smart plug":"#167d78","Dedicated repeater":"#7757a8","Battery sensor":"#b86c29","Brick":"#9b513e","Concrete":"#394656","Drywall":"#63829b","Wood":"#a17c43"};
const active=()=>plan.floors.find(f=>f.number===floor)!;
const device=(id:number|null)=>devices.find(d=>d.id===id);
const screen=(p:Point)=>({x:ox+p.x*scale,y:oy-p.y*scale});
const world=(p:Point)=>({x:(p.x-ox)/scale,y:(oy-p.y)/scale});
const pointer=(e:PointerEvent|WheelEvent)=>{const r=canvas.getBoundingClientRect();return {x:e.clientX-r.left,y:e.clientY-r.top}};
async function api<T>(url:string,options?:RequestInit):Promise<T>{const r=await fetch(url,options);const value=await r.json();if(!r.ok)throw Error(value.error||r.statusText);return value as T}
function error(e:unknown){el("status").textContent=String(e)}
function button(text:string,fn:()=>void,active=false){const b=document.createElement("button");b.textContent=text;b.onclick=fn;if(active)b.classList.add("active");return b}
function fit(){if(!plan)return;const b=plan.bounds;scale=Math.min((canvas.clientWidth-38)/(b.right-b.left),(canvas.clientHeight-38)/(b.top-b.bottom));scale=Math.max(scale,3);ox=canvas.clientWidth/2-(b.left+b.right)/2*scale;oy=canvas.clientHeight/2+(b.bottom+b.top)/2*scale;draw()}
function line(a:Point,b:Point,color:string,width=1,dash=false){const p=screen(a),q=screen(b);ctx.beginPath();ctx.setLineDash(dash?[5,4]:[]);ctx.strokeStyle=color;ctx.lineWidth=width;ctx.moveTo(p.x,p.y);ctx.lineTo(q.x,q.y);ctx.stroke();ctx.setLineDash([])}
function text(p:Point,s:string,color:string,size=12){const q=screen(p);ctx.fillStyle=color;ctx.font=size+"px system-ui";ctx.fillText(s,q.x,q.y)}
function draw(){if(!plan)return;const ratio=devicePixelRatio||1,w=canvas.clientWidth,h=canvas.clientHeight;canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio);ctx.setTransform(ratio,0,0,ratio,0,0);ctx.fillStyle="white";ctx.fillRect(0,0,w,h);
 const f=active();
 for(const wall of f.walls){ctx.beginPath();wall.footprint.forEach((v,i)=>{const p=screen(v);if(i)ctx.lineTo(p.x,p.y);else ctx.moveTo(p.x,p.y)});ctx.closePath();ctx.fillStyle=colors[wall.material]||"#555";ctx.fill();ctx.strokeStyle="#303c48";ctx.lineWidth=.6;ctx.stroke()}
 for(const d of f.display){const color=d.kind==="YARD"?"#739773":d.kind==="GATE"?"#21734b":d.kind==="WINDOW"?"#4b8fa8":"#7d8c99";if(d.type==="line"&&d.segment)line(d.segment.start,d.segment.end,color,d.kind==="GATE"?3:1,d.kind==="YARD");else if(d.type==="text"&&d.position)text(d.position,d.text||"","#475569",Math.max(8,Math.min(24,(d.height||.25)*scale)));else if(d.type==="arc"&&d.center){const p=screen(d.center);ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=1;let start=(d.start_angle||0)*Math.PI/180,end=(d.end_angle||0)*Math.PI/180;while(end<=start)end+=2*Math.PI;ctx.arc(p.x,p.y,(d.radius||1)*scale,-start,-end,true);ctx.stroke()}}
 if(route?.reachable){for(let i=1;i<route.ids.length;i++){const a=device(route.ids[i-1])!,b=device(route.ids[i])!;if(a.floor===floor&&b.floor===floor)line(a,b,"#168960",2.5,true);else if(a.floor===floor||b.floor===floor){const local=a.floor===floor?a:b,remote=a.floor===floor?b:a;text({x:local.x+.3,y:local.y-.45},(remote.floor>floor?"↑":"↓")+" Floor "+remote.floor,"#168960",12)}}}
 for(const d of devices.filter(d=>d.floor===floor)){const p=screen(d);ctx.beginPath();ctx.arc(p.x,p.y,Math.max(7,.23*scale),0,2*Math.PI);ctx.fillStyle=d.enabled?colors[d.kind]:"#a0a9b0";ctx.fill();ctx.strokeStyle=d.id===selected?"#e8a325":"white";ctx.lineWidth=d.id===selected?3:1.5;ctx.stroke();ctx.fillStyle="white";ctx.font="bold 11px system-ui";ctx.textAlign="center";ctx.fillText(d.kind==="Dedicated repeater"?"R":d.kind==="Battery sensor"?"S":d.kind==="Smart plug"?"P":"C",p.x,p.y+4);ctx.textAlign="left";ctx.fillStyle="#233346";ctx.font="11px system-ui";ctx.fillText(d.name,p.x+12,p.y-8)}
}
function choose(id:number){const d=device(id);if(!d)return;selected=id;floor=d.floor;render()}
function render(){if(!plan)return;const tabs=el("floors");tabs.replaceChildren(...plan.floors.map(f=>button("Floor "+f.number,()=>{floor=f.number;render()},floor===f.number)));el("palette").replaceChildren(...kinds.map(k=>{const b=button(k,()=>{placing=k;el("hint").textContent="Click to place "+k;render()},placing===k);b.disabled=k==="Controller"&&devices.some(d=>d.kind===k);return b}));el("devices").replaceChildren(...devices.map(d=>button(d.name+" · F"+d.floor+(d.enabled?"":" (off)"),()=>choose(d.id),d.id===selected)));
 const f=active();el("floorInfo").textContent=plan.name+" · Floor "+f.number+" · elevation "+f.elevation.toFixed(2)+" m · clear height "+f.clear_height.toFixed(2)+" m · slab "+Math.round(f.slab_thickness*1000)+" mm";
 const d=device(selected);el("editor").hidden=!d;if(d){el<HTMLInputElement>("name").value=d.name;el<HTMLInputElement>("enabled").checked=d.enabled;el("position").textContent="Floor "+d.floor+" · "+d.x.toFixed(2)+", "+d.y.toFixed(2)+" m";const p=el<HTMLSelectElement>("product");p.replaceChildren(new Option("Generic RF profile",""),...products.map(p=>new Option(p.manufacturer+" "+p.label+" — "+p.description,p.key)));p.value=d.catalog_id||""}
 el("result").textContent=route?(route.reachable?"Reachable · "+route.links.length+" hop(s)"+(route.margin===null?"":" · weakest margin "+route.margin.toFixed(1)+" dB"): "Unreachable · "+route.reason):"Select a device to test.";el("route").replaceChildren(...(route?.ids||[]).map((id,i)=>{const d=device(id)!;const link=route!.links[i-1];return button(d.name+" · F"+d.floor+(link?.rx_dbm!=null?" · "+link.rx_dbm.toFixed(1)+" dBm":""),()=>choose(id))}));draw()}
async function recalc(){const token=++serial;if(target===null){route=null;render();return}try{const interference=Number(el<HTMLInputElement>("interference").value);const r=await api<Route>("/api/route",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({key,devices,target,physical:el<HTMLSelectElement>("mode").value==="physical",settings:{interference_dbm:interference<=-150?[]:[interference]}})});if(token===serial){route=r;render()}}catch(e){if(token===serial){route=null;render();error(e)}}}
function reset(p:Plan,k:string,ds:Device[]=[]){serial++;plan=p;key=k;floor=1;devices=ds;selected=target=null;route=null;placing="";nextId=Math.max(0,...ds.map(d=>d.id))+1;el("wallInfo").textContent="";render();fit()}
function valid(p:Point){const f=active(),points=f.walls.flatMap(w=>w.footprint);for(const d of f.display)if((d.kind==="YARD"||d.kind==="GATE")&&d.segment)points.push(d.segment.start,d.segment.end);return p.x>=Math.min(...points.map(p=>p.x))&&p.x<=Math.max(...points.map(p=>p.x))&&p.y>=Math.min(...points.map(p=>p.y))&&p.y<=Math.max(...points.map(p=>p.y))}
function inside(p:Point,vs:Point[]){let sign=0;for(let i=0;i<vs.length;i++){const a=vs[i],b=vs[(i+1)%vs.length],cross=(b.x-a.x)*(p.y-a.y)-(b.y-a.y)*(p.x-a.x);if(Math.abs(cross)<1e-8)continue;const s=Math.sign(cross);if(sign&&sign!==s)return false;sign=s}return true}
let drag:{mode:"pan"|"device",start:Point,old:Point,id?:number}|null=null;
canvas.onpointerdown=e=>{if(!plan)return;const p=pointer(e),w=world(p);if(e.button===1||e.button===2){drag={mode:"pan",start:p,old:{x:ox,y:oy}};canvas.setPointerCapture(e.pointerId);e.preventDefault();return}if(e.button!==0)return;if(placing){if(!valid(w)){error("Place a device within the property");return}const d:Device={id:nextId++,kind:placing,name:placing+" "+(nextId-1),floor,x:w.x,y:w.y,enabled:true};devices.push(d);selected=d.id;placing="";el("hint").textContent="Choose a device then click the plan.";render();void recalc();return}const d=devices.filter(d=>d.floor===floor).reverse().find(d=>Math.hypot(d.x-w.x,d.y-w.y)<=Math.max(.24,9/scale));if(d){selected=d.id;drag={mode:"device",start:w,old:{x:d.x,y:d.y},id:d.id};canvas.setPointerCapture(e.pointerId);render()}else{selected=null;const wall=active().walls.find(wall=>inside(w,wall.footprint));el("wallInfo").textContent=wall?wall.kind+" "+wall.material+" · "+wall.length.toFixed(2)+" m long · "+Math.round(wall.thickness*1000)+" mm thick · "+wall.height.toFixed(2)+" m high":"";render()}};
canvas.onpointermove=e=>{if(!drag)return;const p=pointer(e);if(drag.mode==="pan"){ox=drag.old.x+p.x-drag.start.x;oy=drag.old.y+p.y-drag.start.y;draw()}else{const d=device(drag.id!);if(d){const w=world(p);d.x=drag.old.x+w.x-drag.start.x;d.y=drag.old.y+w.y-drag.start.y;draw()}}};
canvas.onpointerup=()=>{if(drag?.mode==="device"){const d=device(drag.id!);if(d&&!valid(d)){d.x=drag.old.x;d.y=drag.old.y}render();void recalc()}drag=null};
canvas.onpointercancel=()=>{if(drag?.mode==="device"){const d=device(drag.id!);if(d){d.x=drag.old.x;d.y=drag.old.y}}drag=null;render()};
canvas.oncontextmenu=e=>e.preventDefault();
canvas.addEventListener("wheel",e=>{e.preventDefault();const p=pointer(e),w=world(p);scale=Math.max(3,Math.min(500,scale*Math.exp(-e.deltaY*.0015)));ox=p.x-w.x*scale;oy=p.y+w.y*scale;draw()},{passive:false});
canvas.onkeydown=e=>{if(e.key==="Escape"){placing="";render()}};
el("fit").onclick=fit;
el<HTMLInputElement>("name").onchange=e=>{const d=device(selected),value=(e.target as HTMLInputElement).value.trim();if(d&&value)d.name=value;render();void recalc()};
el<HTMLInputElement>("enabled").onchange=e=>{const d=device(selected);if(d)d.enabled=(e.target as HTMLInputElement).checked;render();void recalc()};
el<HTMLSelectElement>("product").onchange=e=>{const d=device(selected);if(d)d.catalog_id=(e.target as HTMLSelectElement).value};
el("remove").onclick=()=>{devices=devices.filter(d=>d.id!==selected);if(target===selected)target=null;selected=null;render();void recalc()};
el("test").onclick=()=>{target=selected;void recalc()};
el("mode").onchange=()=>void recalc();el("interference").onchange=()=>void recalc();
el("openExample").onclick=async()=>{try{const choice=el<HTMLSelectElement>("example").value;if(choice==="survey"){el<HTMLSelectElement>("mode").value="physical";reset(await api<Plan>("/api/plan/matsell_cottage.dxf"),"matsell_cottage.dxf");return}const r=await api<{key:string,plan:Plan,devices:Device[]}>("/api/example/"+el<HTMLSelectElement>("example").value);el<HTMLSelectElement>("mode").value="legacy";reset(r.plan,r.key,r.devices);target=selected=devices[devices.length-1].id;floor=device(target)!.floor;render();await recalc()}catch(e){error(e)}};
el<HTMLInputElement>("file").onchange=async e=>{const file=(e.target as HTMLInputElement).files?.[0];if(!file)return;try{const r=await api<{key:string,plan:Plan}>("/api/import",{method:"POST",body:file});el<HTMLSelectElement>("mode").value="physical";reset(r.plan,r.key)}catch(e){error(e)}};
new ResizeObserver(()=>draw()).observe(canvas);
async function start(){try{products=await api<Product[]>("/api/catalog");reset(await api<Plan>("/api/plan/"+key),key)}catch(e){error(e)}}
void start();
