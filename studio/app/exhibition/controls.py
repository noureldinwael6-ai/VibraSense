"""Independent label intake and conservative shadow calibration, never changes a frozen result."""
import math
import json
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .session import storage, catalog, digest, init, append, events, frozen, temperature_window


class ReferenceValues(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True,allow_inf_nan=False)
    source_class: Literal["measured","documented","estimated","interpolated","simulated","unknown"]
    source: str = Field(min_length=1,max_length=150)
    custody: str = Field(min_length=1,max_length=150)
    cp: float = Field(gt=0,le=100000)
    uncertainty_cp: float = Field(gt=0)
    cst: float | None = Field(default=None,gt=0)
    independent: bool = Field(strict=True)
    certified: bool = Field(strict=True)


class Reference(ReferenceValues):
    operator: str = Field(min_length=1,max_length=90)
    temperature_c: float


class ProbeReference(ReferenceValues):
    temperature_basis: Literal["recorded probe"]


def fit(records,local=False):
    x,y,u=np.array([[math.log(r["prediction"]),math.log(r["cp"]/r["prediction"]),r["u"]] for r in records]).T
    wt=1/(u*u+.03**2)
    def offset(weights):
        b=0.
        for _ in range(8):
            w=weights/np.maximum(1,abs(y-b)/.07)
            b=np.average(y,weights=w)*len(x)/(len(x)+4)
        return float(np.clip(b,-.12,.12))
    knots=np.unique(x)
    residuals=[offset(wt*np.exp(-.5*((x-z)/1.2)**2)) if local else offset(wt) for z in knots]
    return dict(x=knots.tolist(),y=np.maximum.accumulate(knots+residuals).tolist(),local=local)


def apply(model,value):
    a=np.log(value)
    # No extrapolation
    return float(np.exp(np.interp(a,model["x"],model["y"]))) if model["x"][0]<=a<=model["x"][-1] else value


def evaluate(records):
    hashes = [h for r in records for h in r["members"]]
    out=dict(eligible=False,n=len(records),inputs=[digest(r) for r in records],snapshot=frozen.SNAPSHOT,
             reason="Need ≥6 independent certified batches, ≥3 fluids and ≥2 comparable setups.",scores=[])
    if len(hashes)!=len(set(hashes)) or len({r["session"] for r in records})!=len(records):
        return dict(out,reason="Overlapping evidence.")
    if len({r["batch"] for r in records})<6 or len({r["fluid"] for r in records})<3 or len({r["revision"] for r in records})<2:
        return out
    for local in (False,True):
        comparisons=[]
        for key in ("batch","fluid","revision"):
            paired=[]
            for row in records:
                train=[r for r in records if r[key]!=row[key] and r["batch"]!=row["batch"]]
                if len(train)<3:
                    return dict(out,reason="Too few independent controls after grouping.")
                value=apply(fit(train,local),row["prediction"])
                paired.append([row["prediction"]/row["cp"]-1,value/row["cp"]-1])
            err=np.array(paired)
            comparisons.append(dict(held_out=key,n=len(err),mape_pct=(100*abs(err).mean(0)).tolist(),
                                    bias_pct=(100*err.mean(0)).tolist(),worst_pct=(100*abs(err).max(0)).tolist()))
        out["scores"].append(dict(kind="monotone" if local else "offset",folds=comparisons))
        if all(c["mape_pct"][1]<c["mape_pct"][0] and c["worst_pct"][1]<=c["worst_pct"][0] and
               abs(c["bias_pct"][1])<=abs(c["bias_pct"][0])+.25 for c in comparisons):
            return dict(out,eligible=True,model=fit(records,local),reason="Improves paired comparisons. Research review only.")
    return dict(out,reason="No stable gain at equal coverage. Retain frozen model.")


def registry(db):
    init(db)
    db.execute("""CREATE TABLE IF NOT EXISTS exhibition_versions(
        id INTEGER PRIMARY KEY, setup TEXT NOT NULL, version TEXT NOT NULL, body TEXT NOT NULL,
        previous TEXT, action TEXT NOT NULL, created TEXT NOT NULL)""")


def latest(db,setup,action):
    row=db.execute("SELECT * FROM exhibition_versions WHERE setup=? AND action=? ORDER BY id DESC LIMIT 1",
                   (setup,action)).fetchone()
    return dict(row) if row else {}


def scope(exp):
    p=exp["metadata"]["exhibition"]
    return digest([p["model"],p["version"],p["setup_hash"],p["setup_revision"],p["temperature_c"],exp["metadata"]["release_mm"]])


def attach(eid,ref):
    exp=storage.get_experiment(eid)
    p=exp["metadata"]["exhibition"]
    with storage.connect() as db:
        registry(db)
        db.execute("BEGIN IMMEDIATE")
        log=events(db,eid)
        locked=next((a["record"] for a in log if a["action"]=="lock"),None)
        if not locked or any(a["action"]=="reference" for a in log):
            raise ValueError("Lock the first group before entering a single independent reference.")
        if isinstance(ref,ProbeReference):
            if digest({k:v for k,v in locked.items() if k!="lock_hash"})!=locked.get("lock_hash"):
                raise ValueError("The stored result changed. Check the saved recording before adding a reference.")
            if exp["metadata"].get("studio",{}).get("mode")!="calibrate":
                raise ValueError("Use a recorded direct calibration for this reference.")
            fields=ref.model_dump()
            fields.update(temperature_c=locked["temperature_c"],operator="Not recorded")
        else:
            fields=ref.model_dump()
        if ref.cst is not None and not math.isclose(ref.cst,1000*ref.cp/exp["density"],rel_tol=.001):
            raise ValueError("Reference cP and cSt disagree with the entered density.")
        if abs(fields["temperature_c"]-locked["temperature_c"])>temperature_window(p):
            raise ValueError("Reference temperature outside this run. No temperature correction available.")
        reviews=[a["record"] for a in log if a["action"]=="review" and not a["record"]["reasons"]]
        trusted=bool(ref.independent and ref.certified and ref.source_class in ("measured","documented")
                     and ref.uncertainty_cp<.1*ref.cp and locked["research_cP"] and locked["mode"]=="oscillation"
                     and locked["version"]==frozen.VERSION and locked["snapshot"]==frozen.SNAPSHOT
                     and len(reviews)==3 and locked["diagnostics"]["nfit"]==3
                     and all(r["boot"] is not None and r["source"]=="physical" and not r["stats"]["strong"]
                             and r["regime"] in ("under","light") for r in reviews)
                     and catalog.setup(exp["apparatus"])==p["setup_hash"])
        record=dict(fields,setup=scope(exp),family=digest([p["setup_hash"],p["temperature_c"]]),
                    instrument=reviews[0]["calibration_scope"],revision=p["setup_revision"],
                    model=p["model"],batch=p["batch"].casefold(),session=eid,fluid=p["profile"],
                    prediction=locked["research_cP"],members=locked["contents"],u=ref.uncertainty_cp/ref.cp,
                    candidate_only=trusted,lock_hash=locked["lock_hash"],approved=False)
        append(db,eid,"reference","first",record)
    return record


def reference_set(db, exp):
    family_id=digest([exp["metadata"]["exhibition"][k] for k in ("setup_hash","temperature_c")])
    rows=db.execute("SELECT body FROM exhibition_events WHERE action='reference' ORDER BY id")
    return [r for r in (json.loads(v[0]) for v in rows)
            if r["candidate_only"] and r["model"]==frozen.SNAPSHOT and r["family"]==family_id]


def current(db, exp, body):
    """Do not activate an obsolete fit when a new trusted reference arrives."""
    if "evidence_digest" not in body:
        return not reference_set(db,exp)
    return body["evidence_digest"]==digest(reference_set(db,exp))


def update(eid):
    exp=storage.get_experiment(eid)
    key=scope(exp)
    with storage.connect() as db:
        registry(db)
        family=reference_set(db,exp)
    refs=[r for r in family if r["setup"]==key]
    result=evaluate(family)
    result.update(scope=key,evidence_digest=digest(family),local_count=len(refs),physical_approval=False)
    if result["eligible"]:
        if len({r["batch"] for r in refs})<6 or len({r["fluid"] for r in refs})<3:
            result.update(eligible=False,reason="Collect six independent local batches and three fluids.")
        elif len({r["instrument"] for r in refs})!=1:
            result.update(eligible=False,reason="Separate sensor configurations before approval.")
        else:
            result["instrument"]=refs[0]["instrument"]
            result["model"]=fit(refs,result["model"]["local"])
    with storage.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if not current(db,exp,result):
            return
        db.execute("INSERT INTO exhibition_versions(setup,version,body,action,created) VALUES(?,?,?,?,?)",
                   (key,digest(result),json.dumps(result),"candidate",storage.now()))


def decision(eid,action,version):
    exp=storage.get_experiment(eid)
    key=scope(exp)
    with storage.connect() as db:
        registry(db)
        db.execute("BEGIN IMMEDIATE")
        active=latest(db,key,"active")
        candidate=latest(db,key,"candidate")
        if action=="approve" and candidate and version==candidate.get("version") and json.loads(candidate["body"])["eligible"]:
            if catalog.setup(exp["apparatus"])!=exp["metadata"]["exhibition"]["setup_hash"]:
                raise ValueError("The setup has changed.")
            if not current(db,exp,json.loads(candidate["body"])):
                raise ValueError("Reference evidence changed. Refit before approval.")
            chosen=candidate
        elif action=="rollback" and version==active.get("version") and active.get("previous"):
            previous=active["previous"]
            row=db.execute("SELECT * FROM exhibition_versions WHERE setup=? AND version=? ORDER BY id DESC LIMIT 1",(key,previous)).fetchone()
            chosen=dict(row) if row else dict(version=frozen.SNAPSHOT,body="{}")
        else:
            raise ValueError("No eligible current comparison or rollback.")
        db.execute("INSERT INTO exhibition_versions(setup,version,body,previous,action,created) VALUES(?,?,?,?,?,?)",
                   (key,chosen["version"],chosen["body"],active.get("version",frozen.SNAPSHOT),"active",storage.now()))
    return chosen["version"]
