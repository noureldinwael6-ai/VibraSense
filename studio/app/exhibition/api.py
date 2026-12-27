"""Exhibition routes share Studio's recording store, resource limits and offline AI policy."""
import asyncio
import threading
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from .jobs import cancellable
from . import shifted
from fastapi import Request, APIRouter, BackgroundTasks, HTTPException

from .. import storage
from ..bench.service import guarded, idle
from contextlib import contextmanager
from ..capacity import heavy
from ..m5 import runtime
from ..motion_review import fact,card
from . import controls, direct, frozen, replay, session, simulation

router=APIRouter(prefix="/api/exhibition")


@contextmanager
def available(check=lambda:None):
    """A fresh profile can still be indexing references when its first study starts."""
    from ..capacity import slot
    for _ in range(150):
        check()
        idle()
        if slot.acquire(timeout=.1):
            try:
                check()
                idle()
                yield
            finally:
                slot.release()
            return
    raise ValueError("Another analysis is still running. Let it finish and retry.")


def replay_path():
    parent=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else storage.ROOT.parent
    paths=[parent/"Private replay.json",parent.parent/"Private replay.json",storage.HOME/"Private replay.json"]
    return next((v for v in paths if v.is_file() and v.stat().st_size<=4_000_000),None)


@router.get("/library")
@guarded
def library():
    try:
        frozen.parameters()
        available=True
    except (ValueError,OSError,KeyError):
        available=False
    groups=[]
    if replay_path():
        try:
            package=archive()
            names=package["attempts"]
            groups=[dict(case=k,ids=[names[t]["id"] for t in v["traces"]]) for k,v in package["inputs"]["cases"].items()]
        except (KeyError,ValueError,OSError):
            pass
    try:
        catalog=simulation.distributions.properties()
    except (OSError,KeyError,ValueError):
        catalog=[]
    return dict(available=available,private_shift=bool(shifted.location()),catalog=catalog,comparison_groups=groups,profiles=session.PROFILES,model=frozen.VERSION,private_replay=bool(replay_path()),
                sessions=[s for s in storage.list_experiments() if s["metadata"].get("exhibition")])


def archive():
    path=replay_path()
    if not path:
        raise ValueError("Choose the private historical export from this computer.")
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!="2cd5f018f8c5f45784adcc91ab5c0a908baedfadd81d8042acbabb6ec3ae4c6d":
        raise ValueError("The private replay has changed. Recheck against the original kit.")
    return json.loads(data)


@router.post("/replay")
@guarded
def replay_local(d:dict):
    idle()
    package=archive()
    q=package["inputs"]
    names=package["attempts"]
    items=[dict(case=k,group=[names[t]["id"] for t in v["traces"]]) for k,v in q["cases"].items()]
    key=d.get("case") or items[0]["case"]
    group=q["cases"][key]
    traces=[replay.decode(q["traces"][t]) for t in group["traces"]]
    fault=d.get("fault","none")
    rng=np.random.default_rng(38)
    if fault not in ("none","dropout","clip","jitter","double pull"):
        raise ValueError("Select a replay fault.")
    if fault!="none":
        traces=[simulation.inject(t,fault,rng) for t in traces]
    rho=group["density_kg_m3"]
    with available():
        result=session.estimate(traces,rho,None,"historical replay",55 if rho==851 else None)
        if fault=="double pull":
            result=frozen.hold("Extra imposed pull. Free release unconfirmed.")
        chart=simulation.plot(traces[0])
    result["temperature_c"]=float(np.mean([float(names[t]["temp"]) for t in group["traces"]]))
    result.update(scope="historical replay",density_kg_m3=rho,training_eligible=False,
                  assumptions="Historical eligibility assumed only for numerical comparison. Physical inference withheld.")
    result["direct"]=direct.compare(result)
    result["model_rows"]=direct.model_rows(result)
    result["ranking"]=direct.ranked_models(result)
    return dict(prediction=result,chart=chart,cases=items,case=key,attempts=sorted(names.values(),key=lambda x:x["id"]),
                temperature_c=float(np.mean([float(names[t]["temp"]) for t in group["traces"]])),fault=fault)


@router.post("/parity")
@guarded
def regression(data:dict):
    idle()
    if len(json.dumps(data))>4000000:
        raise ValueError("Invalid regression export size.")
    with available():
        return replay.parity(data)


@router.post("/scenario")
def scenario(d:simulation.Scenario):
    return d.model_dump()


def comparison_trace(case):
    if not case:
        return None
    q=archive()["inputs"]
    if case not in q["cases"]:
        raise ValueError("Choose a historical group from the installed archive.")
    return replay.decode(q["traces"][q["cases"][case]["traces"][0]])


class Stopped(Exception):
    pass


@guarded
def run_study(d,stop):
    idle()
    def check():
        if stop.is_set():
            raise Stopped()
    with available(check), cancellable(check):
        return simulation.run(d,comparison_trace(d.replay_case))


@router.post("/simulate")
async def simulate(d:simulation.Scenario, request:Request):
    stop=threading.Event()
    task=asyncio.create_task(asyncio.to_thread(run_study,d,stop))
    try:
        while not task.done():
            await asyncio.wait([task],timeout=.08)
            if not task.done():
                if await request.is_disconnected():
                    stop.set()
                try:
                    idle()
                except ValueError:
                    stop.set()
        return await task
    except Stopped:
        raise HTTPException(409,"Study stopped. Check collection status before restarting.")
    finally:
        stop.set()


@router.post("/sensitivity/{eid}")
@guarded
def budget(eid:str,d:simulation.Budget):
    idle()
    with heavy():
        result=next((e["record"] for e in session.history(eid) if e["action"]=="lock"),None)
        if not result:
            raise ValueError("Finish a group first.")
        return simulation.sensitivity(result,result["density_kg_m3"],d)


@router.post("/direct")
@guarded
def create_direct(d:direct.Setup):
    from ..device import DEVICE
    idle()
    return direct.create(d,DEVICE.state())


@router.get("/records")
@guarded
def records():
    return direct.library()


@router.get("/trace/{tid}")
@guarded
def trace(tid:str):
    row=storage.get_trial(tid)
    return dict(chart=session.evidence_chart(row),damping=row["analysis"].get("damping"))


@router.get("/session/{eid}")
@guarded
def status(eid:str):
    from ..device import DEVICE
    exp=storage.get_experiment(eid)
    if "exhibition" not in exp["metadata"]:
        raise ValueError("Use a predeclared exhibition session.")
    log=session.history(eid)
    rows=storage.list_trials(eid)
    checks=[a["record"] for a in log if a["action"]=="review"]
    lock=next((a["record"] for a in log if a["action"]=="lock"),None)
    ref=next((a["record"] for a in log if a["action"]=="reference"),None)
    model=active={}
    if ref:
        with storage.connect() as db:
            key=controls.scope(exp)
            model=controls.latest(db,key,"candidate")
            active=controls.latest(db,key,"active")
    chart=None
    if rows:
        try:
            chart=session.evidence_chart(rows[min(len(checks),len(rows)-1)])
        except (OSError,ValueError,KeyError,TypeError,IndexError):
            pass  # The decision and exclusions remain readable if the preview is damaged.
    updated=direct.reassess(exp,lock,checks,rows,fit_traces=not (DEVICE.busy or DEVICE.raw_pending))
    return dict(experiment=exp,reviews=checks,prediction=lock,reference=ref,active=active.get("version"),chart=chart,
                reanalysis=updated,ranking=direct.ranked_models(updated or lock),
                original_ranking=direct.ranked_models(lock) if updated else None,
                candidate=dict(json.loads(model["body"]),version=model["version"]) if model else None,
                attempts=[dict(id=t["id"],created=t["created"],damping=direct.damping(t["analysis"]),
                    virtual=((t["analysis"].get("motion") or {}).get("virtual") or {}).get("rows",[]),reason=t["reason"],source=t["source"],temperature_c=t["temperature"],
                    release_s=(t["analysis"].get("motion") or {}).get("release_s"),
                    usable=(t["analysis"].get("motion") or {}).get("usable") is True) for t in rows])


@router.post("/review/{eid}")
@guarded
def review(eid:str,d:session.Review):
    idle()
    with heavy():
        session.review_next(eid,d)
    return status(eid)


@router.post("/reference/{eid}")
@guarded
def add(eid:str,d:controls.Reference | controls.ProbeReference,tasks:BackgroundTasks):
    idle()
    rec=controls.attach(eid,d)
    tasks.add_task(controls.update,eid)
    return rec


@router.post("/model/{eid}")
@guarded
def model(eid:str,d:dict):
    idle()
    return controls.decision(eid,d["action"],d["version"])


class Explanation:
    question="Explain release quality, damping and uncertainty. What next?"
    origin="Observed motion only. Diagnostic group. No physical validation."
    gate="WITHHOLD_PHYSICAL_RESULT"
    rows=[]
    flags=["RESEARCH_ONLY"]
    def __init__(self,state):
        p=state.get("reanalysis") or state.get("prediction") or {}
        checks=state["reviews"]
        self.data=dict(reference_hashes=p.get("contents",[]))
        self.ident=session.digest([p,checks])[:20]
        usable=sum(not v["reasons"] for v in checks)
        self.tools={
            "validate_sensor_data":card("Capture","Only distinct confirmed releases enter a group.",
                [fact("Reviewed",len(checks)),fact("Eligible",usable),fact("Excluded",len(checks)-usable)]),
            "estimate_damping":card("Damping","Loss time is not magnetic decay.",
                [fact("Response",p.get("mode","pending")),fact("Fitted loss",p.get("loss_s"),"s")]),
            "calculate_uncertainty":card("Uncertainty","Simulated residual band excludes physical setup bias.",
                [fact("Lower",p.get("low_cP"),"cP"),fact("Upper",p.get("high_cP"),"cP")]),
            "estimate_viscosity":card("Research estimate",p.get("reason","Finish the group."),
                [fact("Dynamic",p.get("research_cP"),"cP"),fact("Kinematic",p.get("research_cSt"),"cSt")]),
            "retrieve_reference":dict(title="Verification",text="No independent certificate has been verified by Studio.",facts=[],sources=[]),
            "plan_repeats":card("Next action","Inspect residuals and check a separate control." if p else
                  "Settle at rest and repeat with a free release.",[fact("Required",state["experiment"]["metadata"]["exhibition"]["group_size"])])}

        self.rows=[dict(name=item["name"],status=item["kind"],candidate_cP=item["cp"],
                        range_cP=None,flags=["RESEARCH_ONLY"]) for item in p.get("model_rows",[])[:8]]
        info=p.get("direct") or {}
        if info.get("beta_per_s"):
            self.tools["estimate_damping"]["facts"].extend([
                fact("Decay",info["beta_per_s"],"1/s"),fact("Ratio",info["ratio"]),
                fact("Natural frequency",info["natural_hz"],"Hz")])
        curve=info.get("estimate")
        if curve:
            self.tools["estimate_viscosity"]=card("Real calibration and virtual model",
                info["reason"] if info.get("axial") else "Preliminary interpolation of compatible recorded responses. Study 38 is a separate simulation-trained prediction.",
                [fact("Real curve dynamic",curve["cp"],"cP"),fact("Real curve kinematic",curve["cst"],"cSt"),
                 fact("Study 38 dynamic",p["research_cP"],"cP"),fact("Study 38 kinematic",p["research_cSt"],"cSt")])
        match=info.get("nearest")
        ranked=direct.ranked_models(p)
        if p.get("model_rows"):
            facts=[fact("Calibration",match["cp"],"cP")] if match else []
            self.tools["compare_estimators"]=card("Closest models by reference difference" if match else "Models at the sample density",
                direct.guidance(p) if match and p.get("virtual_banks") is not None else p.get("model_guidance","Inspect differences before using a preliminary estimate."),
                facts+[fact(r["name"],r["cp"],"cP") for r in ranked[:5]])
        if match:
            self.tools["retrieve_reference"]=card("Nearest recorded response",
                match["name"]+". A similarity comparison cannot establish identity.",
                [fact("Reference",match["cp"],"cP"),fact("At sample density",match["equivalent_cSt"],"cSt")])
            self.tools["retrieve_reference"]["sources"]=[dict(excerpt=match["note"][:160])]

    def call(self,name):
        return self.tools[name]


@router.post("/explain/{eid}")
async def explain(eid:str):
    tools=Explanation(status(eid))
    async for event in runtime.select_tools(tools,tools.ident,"",compact=runtime.compact_available()):
        if event["event"]=="selection":
            return event
        if event["event"]=="fallback":
            return dict(event,cards=tools.tools)
    return dict(event="fallback",cards=tools.tools)
