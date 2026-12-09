"""Deterministic discrete-event traffic approximation, not firmware emulation."""
from dataclasses import dataclass, field
from heapq import heappush, heappop
from math import ceil, isfinite
from statistics import mean
from dataclasses import replace
from .network import device_height, radio_parameters, EU_RATES
from .rf import predict, power_db
from .network import Listening, find_route, cached_link, reverse_link, DeviceKind

MAX_PACKETS=2000
ATTEMPTS=3
ACK_TIMEOUT_MS=30.0
BACKOFF_MS=12.0
DISCOVERY_MS=80.0
TURNAROUND_MS=2.0


@dataclass(frozen=True)
class Packet:
    id: int
    source: int
    target: int
    time_ms: float
    bytes: int = 12


@dataclass(frozen=True)
class TrafficResult:
    offered: int
    delivered: int
    failed: int
    retries: int
    explorations: int
    contention_ms: float
    mean_latency_ms: float | None
    p95_latency_ms: float | None
    channel_utilisation: dict
    events: tuple[dict, ...]
    recovery_ms: float | None
    collisions: int = 0
    delivery_ratio: float = 0.0


def workload(installation, count=3, interval_ms=1000):
    if not 1<=count<=100 or not 1<=interval_ms<=3600000:
        raise ValueError("Invalid traffic workload")
    packets=[]
    for cycle in range(count):
        for d in installation.devices:
            controller=installation.primary(d.home_id)
            if d.is_primary or not d.enabled or controller is None:
                continue
            # Reporting sleeping nodes originate an uplink at their wake time.
            source,target=(d,controller) if d.listening==Listening.SLEEPING else (controller,d)
            packets.append(Packet(len(packets)+1,source.id,target.id,cycle*interval_ms))
    return packets


def airtime(size,rate):
    preamble=40 if rate==100 else 10
    return (preamble+size)*8/rate


def band(rate):
    # 9.6 and 40 kbps overlap in EU sub-band; 100 is separate.
    return "869.85" if rate==100 else "868.4/868.42"


def simulate(installation, packets, outage_id=None, outage_ms=None):
    packets=tuple(packets)
    if len(packets)>MAX_PACKETS:
        raise ValueError("At most 2000 offered packets")
    if len({p.id for p in packets})!=len(packets):
        raise ValueError("Packet IDs must be unique")
    if outage_id is not None:
        installation.get(outage_id)
        if outage_ms is None or not isfinite(outage_ms) or outage_ms<0:
            raise ValueError("Invalid outage time")
    for p in packets:
        if not isfinite(p.time_ms) or p.time_ms<0 or not 1<=p.bytes<=32:
            raise ValueError("Invalid packet time or payload (1–32 bytes)")
        installation.get(p.source)
        installation.get(p.target)
    state=installation.copy()
    queue=[]; seq=0
    trace=[]; busy={}; air={}; routes={}; cache={}; active=[]; intervals={}; rf_cache={}; collisions=0
    latency=[]; failed=0; retries=0; discoveries=0; contention=0.; recovery=None
    def push(t,kind,job=None):
        nonlocal seq
        seq+=1
        heappush(queue,(t,0 if kind=="outage" else 1,seq,kind,job))
    def record(t,kind,p=None,**details):
        trace.append({"ms":round(t,3),"event":kind,"packet":p.id if p else None,**details})
    def finish(t,p,ok):
        nonlocal failed,recovery
        if ok:
            latency.append(t-p.time_ms)
            if outage_id is not None and t>=outage_ms and recovery is None:
                if state.get(p.source).home_id==state.get(outage_id).home_id and p.time_ms>=outage_ms:
                    recovery=t-outage_ms
        else:
            failed+=1
        record(t,"delivered" if ok else "failed",p)
    def received(sender,receiver,rate):
        key=(sender,receiver,rate)
        if key not in rf_cache:
            settings=state.radio
            tx,_=radio_parameters(sender,settings)
            a=(sender.position.x,sender.position.y,device_height(state.property,sender))
            b=(receiver.position.x,receiver.position.y,device_height(state.property,receiver))
            rf_cache[key]=predict(state.property,a,b,replace(settings,frequency_mhz=EU_RATES[rate],tx_dbm=tx)).rx_dbm
        return rf_cache[key]
    def discover(p,blocked):
        return find_route(state,p.target,cache,source_id=p.source,excluded_edges=blocked)
    for p in packets:
        push(p.time_ms,"offer",p)
    if outage_id is not None:
        push(outage_ms,"outage")
    while queue:
        t,_,_,kind,job=heappop(queue)
        if kind=="outage":
            state.enable(outage_id,False)
            record(t,"outage",device=outage_id)
            continue
        if kind=="offer":
            p=job
            a,b=state.get(p.source),state.get(p.target)
            record(t,"offer",p,source=a.id,target=b.id,home_id=a.home_id)
            if a.home_id!=b.home_id or a.id==b.id or b.listening==Listening.SLEEPING:
                record(t,"rejected",p,reason="Different Home ID, self-send or sleeping downlink")
                finish(t,p,False);continue
            key=(p.source,p.target)
            route=routes.get(key)
            if route is None:
                route=discover(p,set())
                record(t,"route lookup",p,route=list(route.ids))
            else:
                record(t,"cached route",p,route=list(route.ids))
            if not route.reachable:
                discoveries+=1
                record(t,"explorer search",p)
                finish(t+DISCOVERY_MS,p,False);continue
            push(t,"hop",{"p":p,"route":route,"hop":0,"ack":False,"attempt":0,"blocked":set(),"explored":False,"beamed":False})
            continue
        p=job["p"]; route=job["route"]; hop=job["hop"]
        if kind=="done":
            a,b=state.get(job["a"]),state.get(job["b"])
            ok=job["ok"] and a.enabled and b.enabled
            if ok:
                record(t,"ack hop" if job["ack"] else "data hop",p,source=a.id,target=b.id,rate=job["rate"])
                job["attempt"]=0
                job["hop"]+=1
                if job["hop"]==len(route.links):
                    if job["ack"]:
                        routes[(p.source,p.target)]=route
                        finish(t,p,True);continue
                    job["ack"]=True;job["hop"]=0
                push(t+TURNAROUND_MS,"hop",job)
            else:
                record(t,"no acknowledgement",p,source=a.id,target=b.id)
                job["attempt"]+=1
                if job["attempt"]<ATTEMPTS:
                    retries+=1
                    push(t+ACK_TIMEOUT_MS+BACKOFF_MS*job["attempt"],"hop",job)
                elif not job["explored"]:
                    job["blocked"].add(frozenset((a.id,b.id)))
                    discoveries+=1
                    record(t,"explorer search",p)
                    alternative=discover(p,job["blocked"])
                    if not alternative.reachable:
                        finish(t+DISCOVERY_MS,p,False);continue
                    job.update(route=alternative,hop=0,ack=False,attempt=0,explored=True,beamed=False)
                    push(t+DISCOVERY_MS,"hop",job)
                else:
                    finish(t+ACK_TIMEOUT_MS,p,False)
            continue
        link=route.links[hop] if not job["ack"] else reverse_link(route.links[-1-hop])
        a,b=state.get(link.source),state.get(link.target)
        rate=link.rate_kbps; channel=band(rate)
        current=cached_link(state,a,b,cache)
        ok=a.enabled and b.enabled and current.reachable
        # A shared carrier-sense domain for both Home IDs; conservative
        # serialization, not hidden-terminal/capture or exact CCA timing.
        active[:]=[r for r in active if r["end"]>t]
        if state.radio is None:
            start=max(t,busy.get(channel,0.))
        else:
            # One radio cannot transmit while it is transmitting/receiving.
            # Otherwise, only transmitters above the assumed CCA threshold
            # defer this sender. Hidden transmitters may overlap.
            heard=[r["end"] for r in active if a.id in (r["a"].id,r["b"].id)
                   or (r["channel"]==channel and received(r["a"],a,r["rate"])>=-90)]
            start=max([t,*heard])
        if start>t:
            contention+=start-t
            record(t,"channel busy",p,wait_ms=round(start-t,3),channel=channel)
            push(start,"hop",job)
            continue
        reserved_start=start
        # Three unsuccessful un-beamed attempts before continuous beam.
        final_fl=not job["ack"] and hop==len(route.links)-1 and b.listening==Listening.FREQUENT
        if final_fl and not job["beamed"]:
            if not a.beaming:
                ok=False
            else:
                retries+=3
                record(start,"FLiRS normal attempts",p,count=3)
                start+=3*(airtime(p.bytes+18,rate)+ACK_TIMEOUT_MS)
                record(start,"wake beam",p,duration_ms=b.wake_ms)
                air[channel]=air.get(channel,0.)+b.wake_ms+3*airtime(p.bytes+18,rate)
                start+=b.wake_ms
                job["beamed"]=True
        duration=airtime(12 if job["ack"] else p.bytes+18+len(route.ids),rate)
        air[channel]=air.get(channel,0.)+duration
        end=start+duration
        busy[channel]=max(busy.get(channel,0.),end)
        record(start,"tx acknowledgement" if job["ack"] else "tx data",p,source=a.id,target=b.id,channel=channel,rate=rate)
        job.update(a=a.id,b=b.id,ok=ok,rate=rate)
        intervals.setdefault(channel,[]).append((reserved_start,end))
        if state.radio is not None:
            overlaps=[r for r in active if r["channel"]==channel]
            current={"a":a,"b":b,"rate":rate,"channel":channel,"end":end,"job":job}
            for r in [current,*overlaps]:
                others=[o for o in [current,*overlaps] if o is not r]
                receiver=r["b"]
                desired=received(r["a"],receiver,r["rate"])
                power=10**(state.radio.noise_dbm/10)+sum(10**(v/10) for v in state.radio.interference_dbm)
                half_duplex=False
                for other in others:
                    if other["a"].id==receiver.id:
                        half_duplex=True
                    else:
                        power+=10**(received(other["a"],receiver,other["rate"])/10)
                if (half_duplex or desired-power_db(power)<state.radio.required_sinr_db) and r["job"]["ok"]:
                    r["job"]["ok"]=False
                    collisions+=1
                    record(t,"interference collision",r["job"]["p"],receiver=receiver.id)
            active.append(current)
        push(end,"done",job)
    end=max([1.,*(e["ms"] for e in trace)])
    lat=sorted(latency)
    def occupied(values):
        total=0.;last=0.
        for start,stop in sorted(values):
            total+=max(0.,stop-max(last,start))
            last=max(last,stop)
        return total
    return TrafficResult(len(packets),len(lat),failed,retries,discoveries,round(contention,3),
                         mean(lat) if lat else None,lat[ceil(.95*len(lat))-1] if lat else None,
                         {k:round(occupied(v)/end,5) for k,v in sorted(intervals.items())},
                         tuple(sorted(trace,key=lambda e:e["ms"])),recovery,collisions,
                         len(lat)/len(packets) if packets else 0.)
