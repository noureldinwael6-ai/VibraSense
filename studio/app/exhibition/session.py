"""Append-only group decisions. No raw mutation, physical approval or catalog lookup."""
import hashlib
import json
import math
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .. import storage
from ..bench import signal, catalog
from . import frozen

PROFILES = ("Water","Sunflower cooking oil","CPC Superex 1000 SAE 50","Glycerin","Custom","Blind sample")


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    profile: Literal["Water","Sunflower cooking oil","CPC Superex 1000 SAE 50","Glycerin","Custom","Blind sample"]
    batch: str = Field(min_length=1,max_length=90)
    operator: str = Field(min_length=1,max_length=90)
    setup_revision: str = Field(min_length=1,max_length=100)
    density_source: str = Field(min_length=1,max_length=120)
    temperature_c: float = Field(ge=0,le=100)
    temperature_uncertainty_c: float = Field(gt=0,le=5)
    group_size: Literal[2,3] = 3
    max_attempts: int = Field(default=6,ge=2,le=12)
    setup_checked: Literal[True]


def temperature_window(plan):
    # This is a consistency screen for density and references at the probe
    # temperature. It is not an estimate of thermometer uncertainty.
    value=plan.get("temperature_uncertainty_c")
    return value if value is not None else plan["temperature_window_c"]


class DirectPlan(Plan):
    temperature_uncertainty_c: float | None = Field(default=None,gt=0,le=5)
    group_size: int = Field(ge=2,le=12,strict=True)
    max_attempts: int = Field(ge=2,le=20,strict=True)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    trial: str
    trial_name: str = Field(default="",max_length=120)
    free_release: bool = Field(strict=True)
    manual_s: float | None = Field(default=None,ge=0,le=600)
    note: str = Field(default="",max_length=200)


def digest(v):
    return hashlib.sha256(json.dumps(v,sort_keys=True,allow_nan=False).encode()).hexdigest()


def bind(data, apparatus, density, uncertainty, stretch, direct_setup=None):
    plan = (DirectPlan if direct_setup else Plan).model_validate(data["exhibition"])
    if data.get("kind")!="unknown" or data.get("method","direct")!="direct" or data.get("reference_cp") is not None:
        raise ValueError("Keep the reference outside the blind measurement until the estimate is locked.")
    if data.get("enhanced") or not math.isclose(float(data.get("temperature") or 0),plan.temperature_c):
        raise ValueError("Use the matching measured temperature and continuous motion profile.")
    if not 770<=density<=1280 or uncertainty is None or not 0<uncertainty<density:
        raise ValueError("Supply independent density (770–1280 kg/m³) and its uncertainty.")
    if plan.max_attempts < plan.group_size or stretch != 30 or int(data.get("post_seconds",20))!=20:
        raise ValueError("Check attempt budget, 30 mm stroke and 20 second tail for this profile.")
    from .controls import latest,current
    setup=catalog.setup(apparatus)
    key=digest([frozen.SNAPSHOT,frozen.VERSION,setup,plan.setup_revision,plan.temperature_c,stretch])
    with storage.connect() as db:
        shadow=latest(db,key,"active") if db.execute("SELECT 1 FROM sqlite_master WHERE name='exhibition_versions'").fetchone() else {}
        if shadow and shadow["version"]!=frozen.SNAPSHOT and not current(db,{"metadata":{"exhibition":{
                "setup_hash":setup,"temperature_c":plan.temperature_c}}},json.loads(shadow["body"])):
            shadow={}
    saved=plan.model_dump()
    if direct_setup and plan.temperature_uncertainty_c is None:
        saved["temperature_window_c"]=.5
    return dict(saved,schema=1,setup_hash=setup, model=frozen.SNAPSHOT,
                shadow_version=shadow.get("version"),
                version=frozen.VERSION, policy="first consecutive eligible releases in recording order, no reuse",
                recorded=storage.now(), density_kg_m3=density, uncertainty_kg_m3=uncertainty)


def preflight(exp,stroke):
    plan=exp["metadata"]["exhibition"]
    if not math.isclose(stroke,30,abs_tol=.5):
        raise ValueError("Confirm the measured 30 mm ruler mark before recording.")
    if catalog.setup(exp["apparatus"])!=plan["setup_hash"] or plan["model"]!=frozen.SNAPSHOT or plan["version"]!=frozen.VERSION:
        raise ValueError("Setup or model changed. Open a fresh exhibition session.")
    log=history(exp["id"])
    n=len(storage.list_trials(exp["id"]))
    if any(v["action"]=="lock" for v in log) or n>=plan["max_attempts"]:
        raise ValueError("Group closed. Start a separate sample in Exhibition.")
    if sum(v["action"]=="review" for v in log)!=n:
        raise ValueError("Open Exhibition and review the last release first.")


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS exhibition_events(
        id INTEGER PRIMARY KEY, sample TEXT NOT NULL REFERENCES experiments(id),
        action TEXT NOT NULL, token TEXT NOT NULL, created TEXT NOT NULL,
        body TEXT NOT NULL, UNIQUE(sample,action,token))""")
    db.execute("""CREATE TABLE IF NOT EXISTS exhibition_members(
        content TEXT PRIMARY KEY, sample TEXT NOT NULL, trial TEXT UNIQUE NOT NULL)""")


def append(db,eid,action,token,record):
    db.execute("INSERT INTO exhibition_events(sample,action,token,created,body) VALUES(?,?,?,?,?)",
               (eid,action,token,storage.now(),json.dumps(record,allow_nan=False)))


def events(db,eid):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='exhibition_events'").fetchone():
        return []
    return [dict(action=row["action"],token=row["token"],created=row["created"],record=json.loads(row["body"]))
            for row in db.execute("SELECT * FROM exhibition_events WHERE sample=? ORDER BY id",(eid,))]


def history(eid):
    with storage.connect() as db:
        return events(db,eid)


def evidence_chart(row):
    from .simulation import plot
    a=row["analysis"]
    m=a.get("motion") or {}
    if m.get("release_s") is None:
        return None
    path=Path(row["folder"])/"raw.csv"
    if path.resolve().parent.parent!=storage.run_folder(row["experiment_id"]).resolve() or not path.is_file():
        return None
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=a.get("input_sha256",{}).get("raw.csv"):
        return None
    t,x,f,_,_=signal.observe(raw,{})
    t+=int(raw.splitlines()[1].split(b",")[1])/1e6
    return plot((t,x,f,m["release_s"]),a.get("damping") or {})


def analyze_attempt(exp,row,review):
    a = row["analysis"]
    m = a.get("motion") or {}
    damping = a.get("damping") or {}
    plan = exp["metadata"]["exhibition"]
    raw_id = a.get("input_sha256") or {}
    marker = m.get("release_s")
    temp = row.get("temperature")
    reasons = []
    rec = dict(trial=row["id"],sample=exp["id"],recorded=row["created"],source=row["source"],
               hashes=raw_id,clock="t_us",axes="signed XYZ counts",capture=row.get("capture_id"),
               model=plan["model"],setup=plan["setup_hash"],revision=plan["setup_revision"],
               temperature_c=temp,raw_ok=False,motion_ok=m.get("usable") is True,
               regime=damping.get("regime","unresolved"),ratio_interval=damping.get("ratio_interval"),
               reasons=reasons,confirmation=review,release_s=marker,decision_s=m.get("decision_s"),
               latency_s=m.get("decision_latency_s"),cue_s=m.get("cue_s"),crossing_s=m.get("crossing_s"),
               onset_resolution_s=m.get("onset_resolution_s"),rest=m.get("rest_xyz"),hold=m.get("hold_xyz"),
               drift=m.get("rest_drift_counts"),noise=m.get("rest_mad_counts"),lateral=m.get("side_ratio"))
    try:
        root = storage.run_folder(exp["id"]).resolve()
        folder = Path(row["folder"]).resolve()
        if folder.parent!=root or folder.name!=row["id"]:
            raise ValueError("Check restored recording path.")
        raw, meta_bytes = [(folder/k).read_bytes() for k in ("raw.csv","metadata.json")]
        if any(hashlib.sha256(v).hexdigest()!=raw_id.get(k) for k,v in (("raw.csv",raw),("metadata.json",meta_bytes))):
            raise ValueError("Original recording missing or changed.")
        meta = json.loads(meta_bytes)
        if exp["metadata"].get("studio",{}).get("reference_policy")=="automatic":
            # Check the archived recording files again before accepting the
            # indexed trial temperature. Never fill a gap with the setup value.
            pair=[meta.get("temp_start"),meta.get("temp_end")]
            if (not all(type(v) in (int,float) and 0<=v<=100 and abs(v-85)>.001 for v in pair)
                    or abs(pair[0]-pair[1])>2 or temp is None
                    or not math.isclose(temp,sum(pair)/2,abs_tol=1e-6)):
                reasons.append("The recorded probe readings are missing or inconsistent. Recheck the probe.")
        t,x,fresh,stats,_ = signal.observe(raw,meta)
        # observe uses a relative axis. Device markers are expressed in the raw t_us clock.
        t += int(raw.splitlines()[1].split(b",")[1])/1e6
        identity = meta.get("identity") or {}
        info = meta.get("raw_recording") or {}
        from ..bench.unified.engine import sensor_signature
        settings=info.get("settings") or identity.get("magnetometer") or {}
        sensor=sensor_signature({"sensor":settings})
        rec["temperature_ticks_us"]=[settings.get("temperature_read_us"),(meta.get("end_probe") or {}).get("temperature_read_us")]
        rec["profile_ok"]=(identity.get("firmware")=="5.1" and settings.get("configuration_matches") is True
                           and settings.get("profile")=="QMC5883L-compatible" and settings.get("range_gauss")==8
                           and settings.get("sample_target_hz")==100 and settings.get("odr_hz")==200
                           and settings.get("mode")=="continuous")
        if not rec["profile_ok"]:
            reasons.append("Check the VS5.1 bottom-mounted 8 G sensor configuration and timing.")
        if str(info.get("boot_id",identity.get("boot_id")))!=str(identity.get("boot_id")):
            reasons.append("Boot identity changed. Keep this recording separate.")
        rec["calibration_scope"]=digest([plan["setup_hash"],plan["setup_revision"],sensor,identity.get("firmware"),meta.get("protocol")])
        rec["instrument_hash"]=digest([plan["setup_hash"],plan["setup_revision"],sensor,
                                        identity.get("firmware"),identity.get("boot_id"),meta.get("protocol")])
        rec.update(device=identity, boot=identity.get("boot_id") if isinstance(identity,dict) else None,
                   protocol=meta.get("protocol"),stats=stats,stop=info.get("stop_reason"),temperature_endpoints=m.get("probe_c"),
                   content=hashlib.sha256(x.astype("<i4").tobytes()).hexdigest())
        if (row["source"]!="physical" or not identity or meta.get("operator_cancelled") or meta.get("unbound")
                or meta.get("reason") not in ("RAW_HOLD_DONE","MOTION_DONE","RAW_HOLD_OBSERVED")):
            reasons.append("Require a complete, bound physical motion recording.")
        elif (not fresh.all() or stats["clipped"] or stats["frame_gaps"] or stats["longest_gap_ms"]>16
              or len(t)<1500 or np.abs(x).max()>=32767):
            reasons.append("Check invalid ticks, rail, gaps or short recording.")
        else:
            rec["raw_ok"] = True
        if not rec["motion_ok"] or marker is None or not math.isfinite(marker):
            reasons.append(m.get("message") or "No observed release. Repeat from rest.")
        elif frozen.project(t-marker,x) is None or m.get("side_ratio",1)>.18:
            reasons.append("Check pre-hold, alignment, signal strength and 15 s tail.")
        if not rec["rest"] or len(rec["rest"])!=3 or not np.isfinite(rec["rest"]).all() or not rec["hold"]:
            reasons.append("Record equilibrium independently before pulling.")
        if not math.isclose(meta.get("stretch_mm") or 0,30,abs_tol=.5):
            reasons.append("Check measured stroke against the 30 mm profile.")
        if temp is None or not math.isfinite(temp) or abs(temp-plan["temperature_c"])>temperature_window(plan):
            reasons.append("Recheck the temperature probe and same-temperature density.")
        if not review["free_release"]:
            reasons.append("Free release unconfirmed. Repeat without contact.")
        if review.get("manual_s") is not None and (marker is None or abs(review["manual_s"]-marker)>.12):
            reasons.append("Manual and observed times disagree. Inspect the recording.")
        return rec,(t,x,fresh,marker)
    except (OSError,KeyError,IndexError,ValueError,TypeError,AttributeError,OverflowError) as error:
        rec["raw_ok"]=False
        reasons.append("Check archived evidence. "+str(error)[:120])
        return rec,None


def sensitivity(result,rho,u):
    # Condition on fitted motion. A draw of density enters both inversions exactly once.
    points=[]
    for d in (rho-u,rho,rho+u):
        p = frozen.inverse(result["diagnostics"],d) if 770<=d<=1280 else {}
        ok = p.get("low_cP",0)>=.3 and p.get("high_cP",10001)<=10000
        points.append(dict(density_kg_m3=d,cP=p["research_cP"] if ok else None,cSt=p["research_cSt"] if ok else None))
    return points


def estimate(traces,rho,rest,scope,uncertainty=None):
    result=frozen.predict(traces,rho,motion_ok=[True]*len(traces),same_sample=True,same_setup=True,
                          acquisition_ok=True,free_release_confirmed=True,independent_rest=rest)
    result.update(scope=scope,verified=False,training_eligible=False,speed_m_s=None,
                  speed_reason="No validated displacement series for this counts-only method.",
                  interval_source="Simulated residuals only. Physical setup and reference bias unresolved.",
                  dry_check="Static 9.05538 N/m and 0.06333 kg imply 1.903 Hz. Dry recording 1.3856 Hz. Recheck before mechanical use.")
    if result["research_cP"] is not None:
        result["density_scenarios"]=sensitivity(result,rho,uncertainty) if uncertainty else []
        diag=result["diagnostics"]
        result["log_loss_repeat_sd"]=diag.get("diff")
        result["loss_s"]=diag.get("loss",diag.get("ret"))
        result["model_spread_cP"]=[min(result["expert_raw_cP"].values()),max(result["expert_raw_cP"].values())]
    return result


def review_next(eid,review):
    exp = storage.get_experiment(eid)
    plan = exp["metadata"].get("exhibition")
    if not plan or plan["model"]!=frozen.SNAPSHOT or plan["version"]!=frozen.VERSION or catalog.setup(exp["apparatus"])!=plan["setup_hash"]:
        raise ValueError("Setup or model changed. Start a new session.")
    rows = storage.list_trials(eid)
    with storage.connect() as db:
        init(db)
        prior=events(db,eid)
    if any(e["action"]=="lock" for e in prior):
        raise ValueError("Prediction already locked. Open the saved result.")
    done=[e["record"] for e in prior if e["action"]=="review"]
    n=len(done)
    if n>=len(rows) or n>=plan["max_attempts"] or review.trial!=rows[n]["id"]:
        raise ValueError("Review attempts in capture order within the declared budget.")
    rec,trace=analyze_attempt(exp,rows[n],review.model_dump())
    valid=[d for d in done if not d["reasons"]]
    if not rec["reasons"] and valid:
        if rec["instrument_hash"]!=valid[0]["instrument_hash"]:
            rec["reasons"].append("Device or boot changed. Start a new session.")
    with storage.connect() as db:
        if db.execute("SELECT 1 FROM exhibition_members WHERE content=?",(rec.get("content"),)).fetchone():
            rec["reasons"].append("Duplicate signed recording already reserved.")
    result=None
    if not rec["reasons"] and len(valid)+1==plan["group_size"]:
        ordered=[]
        for idx,d in enumerate(done):
            if d["reasons"]:
                continue
            check,stored=analyze_attempt(exp,rows[idx],d["confirmation"])
            if check["reasons"] or check["hashes"]!=d["hashes"]:
                raise ValueError("Earlier evidence changed. Start a new session.")
            ordered.append(stored)
        ordered.append(trace)
        group=valid+[rec]
        from . import direct
        result=direct.grouped(ordered,exp["density"],[d["rest"] for d in group],plan["uncertainty_kg_m3"])
        result.update(trials=[d["trial"] for d in group],contents=[d["content"] for d in group],
                      setup=plan["setup_hash"],temperature_c=float(np.mean([d["temperature_c"] for d in group])),
                      density_kg_m3=exp["density"],group_size=len(group))
        if result["research_cP"] and result["mode"]=="slow":
            if any(np.linalg.norm(np.median(x[-130:],0)-d["rest"])>=.08*np.linalg.norm(np.array(d["hold"])-d["rest"])
                   for (_,x,_,_),d in zip(ordered,group)):
                result=dict(frozen.hold("Each slow return requires its own matching independent rest."),
                            **{key:result[key] for key in ("trials","contents","setup","temperature_c","density_kg_m3",
                                                          "group_size","scope","verified","training_eligible","speed_m_s")})
        if result["research_cP"]:
            result["comparison"]=comparison(ordered,exp["density"],result["temperature_c"])
        if result["research_cP"] and not result.get("groups") and plan.get("shadow_version"):
            from .controls import apply,scope
            with storage.connect() as db:
                saved=db.execute("SELECT body FROM exhibition_versions WHERE setup=? AND version=? LIMIT 1",
                                 (scope(exp),plan["shadow_version"])).fetchone()
            if saved:
                candidate=json.loads(saved[0])
                if candidate.get("eligible") and candidate.get("instrument")==rec["calibration_scope"]:
                    result["shadow"]=dict(version=plan["shadow_version"],research_cP=apply(candidate["model"],result["research_cP"]),
                                          approved=False,scope="independent comparison only")
        if exp["metadata"].get("studio"):
            result["direct"]=direct.compare_recording(exp,result,group,ordered)
            if result["research_cP"]:
                result["virtual_banks"]=direct.virtual_comparisons(rows,result["trials"])
                result["model_guidance"]=direct.guidance(result)
            result["model_rows"]=direct.model_rows(result)
        result["lock_hash"]=digest(result)
    with storage.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if len(prior)!=len(events(db,eid)):
            raise ValueError("Review already saved. Refresh the session.")
        if not rec["reasons"]:
            db.execute("INSERT INTO exhibition_members VALUES(?,?,?)",(rec["content"],eid,rec["trial"]))
        append(db,eid,"review",rec["trial"],rec)
        if result:
            append(db,eid,"lock","frozen",result)
    return history(eid)


def comparison(traces,rho,temperature):
    """Legacy waveform specialist alongside the group result, never a rescue or vote."""
    from ..bench.unified import engine
    out=[]
    for t,x,f,m in traces:
        try:
            response=engine.diagnostic(engine.sense(t,x,f,m),rho,temperature)
            out.append({k:response.get(k) for k in ("status","route","diagnostic_cP","diagnostic_cSt","warnings")})
        except (ArithmeticError,IndexError,ValueError,TypeError,RuntimeError,KeyError,OSError,np.linalg.LinAlgError):
            out.append(dict(status="comparison unavailable"))
    return out
