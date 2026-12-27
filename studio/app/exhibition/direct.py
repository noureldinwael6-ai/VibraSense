"""Direct magnetic response comparisons. Never identify a liquid or approve a measurement."""
import hashlib
import json
from pathlib import Path
import math
from statistics import median
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .. import storage
from ..bench import catalog
from . import axial, frozen, session
from .wave import DRY, RR, XL, YL


class Setup(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)
    mode: Literal["calibrate", "sample"]
    name: str = Field(min_length=1, max_length=90)
    profile: str = "Blind sample"
    operator: str = Field(default="Not recorded", min_length=1, max_length=90)
    apparatus: str = Field(min_length=1, max_length=120)
    setup_revision: str | None = Field(default=None, min_length=1, max_length=100)
    density: float = Field(ge=770, le=1280)
    uncertainty: float = Field(gt=0)
    density_source: str = Field(default="independent entry", min_length=1, max_length=120)
    temperature_uncertainty_c: float | None = Field(default=None, gt=0, le=5)
    releases: int = Field(ge=2, le=12, strict=True)
    setup_checked: Literal[True]
    matching_rig: bool | None = Field(default=None, strict=True)


def create(d, state):
    """Only the serial owner's current snapshot can populate the setup temperature."""
    device = state.get("device") or {}
    temp = device.get("temp")
    age = state.get("status_age_s")
    if (state.get("connection_state") != "connected" or not state.get("connected")
            or state.get("demo") or state.get("busy") or state.get("can_recover")
            or (state.get("raw") or {}).get("state") in ("LIVE","STOPPED")
            or state.get("status_stale") or state.get("status_failures")
            or type(age) not in (float, int) or not 0 <= age <= 2
            or device.get("temp_pending") or type(temp) not in (float, int)
            or not 0 <= temp <= 100 or abs(temp - 85) <= .001):
        raise ValueError("Connect the physical instrument and wait for a fresh, settled probe temperature.")
    if state.get("sensor_state")!="ready":
        raise ValueError("Wait for a valid XYZ sample before saving this setup.")
    if not {"RAW1","EVID1","HOLD2","MOTION1"}.issubset(state.get("identity",{}).get("capabilities",[])):
        raise ValueError("This direct recording needs the continuous hold firmware. Check Setup & firmware.")
    if d.mode == "calibrate" and d.profile not in session.PROFILES[:-1]:
        raise ValueError("Choose a reference fluid or Custom.")
    # Use an apparatus fingerprint across visits. A boot ID would split a
    # valid setup on every reconnect. The review separately checks the sensor,
    # boot, measured stroke and all recording hashes before using a group.
    setup_hash=catalog.setup(d.apparatus)
    revision=d.setup_revision or "auto-"+setup_hash
    plan = dict(batch=d.name, operator=d.operator, setup_revision=revision,
                profile=d.profile if d.mode == "calibrate" else "Blind sample",
                density_source=d.density_source, temperature_c=temp,
                temperature_uncertainty_c=d.temperature_uncertainty_c,
                group_size=d.releases, max_attempts=min(20, d.releases+4), setup_checked=True)
    e=storage.create_experiment(dict(kind="unknown", name=d.name, method="direct",
        apparatus=d.apparatus, density=d.density, density_uncertainty=d.uncertainty,
        temperature=temp, release_mm=30, post_seconds=20, target_trials=d.releases, exhibition=plan),
        direct_setup=dict(mode=d.mode, matching_rig=d.matching_rig, probe_age_s=age,
                          reference_policy="automatic" if d.matching_rig is None else "legacy selection"))
    return dict(id=e["id"], temperature_c=temp)


def anchors():
    # Same loss coordinates and property assumptions as the shipped Study 38 fit.
    labels = [
        ("C · W",19.41,"Water reference at 19.41 °C. W is a separate check."),
        ("O",19.38,"Provisional oil value. Batch and temperature matter."),
        ("A · M",21.22,"Estimated at 20 °C. Oil recordings near 21 °C, density ±55 kg/m³.")]
    out=[]
    for name,(source,temp,note),r,x,y in zip(session.PROFILES,labels,RR,XL,YL):
        out.append(dict(name=name, source=source, temperature_c=temp, note=note,
            density_kg_m3=float(1000*r), coordinate=float(x), loss_s=float(DRY+r*math.exp(x)),
            cp=float(r*math.exp(y)), cst=math.exp(y), origin="recorded", certified=False))
    return out


def batches(n):
    """Partition in acquisition order without reusing a release. Prefer triplets."""
    if not 2 <= n <= 12:
        raise ValueError("Choose 2 to 12 releases.")
    pairs = (-n) % 3
    return [3]*((n-2*pairs)//3) + [2]*pairs


def grouped(traces,rho,rests,uncertainty):
    sizes=batches(len(traces))
    if len(sizes)==1:
        return session.estimate(traces,rho,np.median(rests,axis=0),"physical diagnostic",uncertainty)
    start=0
    groups=[]
    for size in sizes:
        stop=start+size
        result=session.estimate(traces[start:stop],rho,np.median(rests[start:stop],axis=0),
                                "physical subgroup",uncertainty)
        groups.append(dict(result,release_numbers=list(range(start+1,stop+1))))
        start=stop
    base=dict(frozen.hold("A subgroup was unresolved or the damping regimes differed. Review each group."),
              groups=groups,scope="physical subgroups",verified=False,training_eligible=False,speed_m_s=None)
    if any(not p.get("research_cP") or p["mode"]!="oscillation" or
           p["diagnostics"]["nfit"]!=len(p["release_numbers"]) for p in groups):
        return base
    loss=[p["loss_s"] for p in groups]
    freq=[p["diagnostics"]["w"] for p in groups]
    if np.std(np.log(loss))>.18 or np.std(np.log(freq))>.05:
        return dict(base,reason="Excessive spread between subgroups. Check the setup and repeat.")
    cp=median(p["research_cP"] for p in groups)
    return dict(base, research_cP=cp,research_cSt=cp*1000/rho, mode="oscillation",
                reason="Median of independent release groups. See each group for its simulation interval.",
                loss_s=median(loss),log_loss_repeat_sd=float(np.std(np.log(loss))),
                diagnostics=dict(w=median(freq),nfit=len(traces)),
                expert_raw_cP={k:median(p["expert_raw_cP"][k] for p in groups)
                               for k in groups[0]["expert_raw_cP"]})


def intact(log, lock):
    """Recheck the three retained source files and their acquisition metadata before reuse."""
    valid=[a["record"] for a in log if a["action"]=="review" and not a["record"]["reasons"]]
    if len(valid)!=3 or [r["content"] for r in valid]!=lock["contents"]:
        return False
    try:
        for rec,tid in zip(valid,lock["trials"],strict=True):
            row=storage.get_trial(tid)
            folder=Path(row["folder"]).resolve()
            if (row["experiment_id"]!=rec["sample"] or rec["trial"]!=tid
                    or folder.parent!=storage.run_folder(rec["sample"]).resolve()):
                return False
            for name in ("raw.csv","metadata.json"):
                path=folder/name
                if path.resolve().parent!=folder or hashlib.sha256(path.read_bytes()).hexdigest()!=rec["hashes"][name]:
                    return False
    except (ValueError,OSError,KeyError,TypeError):
        return False
    return True


def learned(exp, instrument, prediction):
    """Use earlier labelled controls only. Never train on guesses or query samples."""
    plan=exp["metadata"]["exhibition"]
    points=[]
    with storage.connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='exhibition_events'").fetchone():
            return points
        refs=(json.loads(row[0]) for row in db.execute(
            "SELECT body FROM exhibition_events WHERE action='reference' ORDER BY id"))
        for ref in refs:
            if (not ref.get("candidate_only") or ref.get("model")!=frozen.SNAPSHOT
                    or ref["session"]==exp["id"] or ref["batch"]==plan["batch"].casefold()
                    or ref["instrument"]!=instrument or abs(ref["temperature_c"]-prediction["temperature_c"])>min(2.,session.temperature_window(plan))
                    or set(ref["members"]) & set(prediction["contents"])):
                continue
            log=session.events(db,ref["session"])
            p=next((item["record"] for item in log if item["action"]=="lock"),{})
            if (not p or p.get("lock_hash")!=ref["lock_hash"] or
                session.digest({k:v for k,v in p.items() if k!="lock_hash"})!=ref["lock_hash"]
                or p.get("contents")!=ref["members"] or not p.get("loss_s") or p["loss_s"]<=DRY
                or not intact(log,p)):
                continue
            rho=p["density_kg_m3"]
            label = ref["batch"] if ref["fluid"] in ("Custom","Blind sample") else ref["fluid"]
            points.append(dict(name=label,source=ref["session"],note=ref["source"],
                origin="certified input",certified=True,cp=ref["cp"],cst=1000*ref["cp"]/rho,
                temperature_c=ref["temperature_c"],density_kg_m3=rho,loss_s=p["loss_s"],
                coordinate=math.log((p["loss_s"]-DRY)*1000/rho)))
    return points


def compare_recording(exp, result, group, traces=None):
    """Recheck the recorded setup at lock. Retain old explicit exclusions."""
    studio=exp["metadata"]["studio"]
    plan=exp["metadata"]["exhibition"]
    automatic=studio.get("reference_policy")=="automatic"
    matching=studio.get("matching_rig") is True
    if automatic:
        matching=(plan["setup_hash"]==catalog.digest(catalog.RIG)
                  and all(r.get("profile_ok") and r.get("raw_ok") and r.get("motion_ok")
                          and r.get("setup")==plan["setup_hash"] for r in group))
    extra=learned(exp,group[0]["calibration_scope"],result)
    out=compare(result,matching=matching,extra=extra)
    out["selection"]="automatic" if automatic else "legacy selection"
    out["reference_setup_compatible"]=matching
    if automatic and not matching and not extra and out.get("loss_s"):
        out["reason"]="No matching real controls for this apparatus. The virtual models are shown separately."
    if traces is not None and _local_candidate(out):
        _local_fit(out,result,traces)
    return out


def compare(p, *, matching=True, extra=()):
    """Nearest neighbour and an interpolation in log kinematic viscosity, with no extrapolation."""
    rho=p.get("density_kg_m3")
    loss=p.get("loss_s")
    temp=p.get("temperature_c")
    out=dict(approved=False,nearest=None,estimate=None,points=[],method="direct-loss-2",
             reason="No eligible oscillatory fit. Review the motion and the model checks.")
    if (not p.get("research_cP") or p.get("mode")!="oscillation" or not loss
            or not math.isfinite(loss) or loss<=DRY or not rho or not 770<=rho<=1280
            or temp is None or not math.isfinite(temp) or (p.get("diagnostics") or {}).get("nfit",0)<2):
        return out
    x=math.log((loss-DRY)*1000/rho)
    w=p["diagnostics"]["w"]
    out.update(coordinate=x,loss_s=loss,beta_per_s=.5*loss*w*w,ratio=.5*loss*w,natural_hz=w/(2*math.pi))
    for ref in (anchors() if matching else [])+list(extra):
        # Screening window only. No temperature correction or identity inference.
        distance=abs(ref["coordinate"]-x)
        out["points"].append(dict(ref,distance=distance,eligible=abs(temp-ref["temperature_c"])<=2.0))
    pts=sorted((v for v in out["points"] if v["eligible"]),key=lambda v:v["coordinate"])
    if not pts:
        out["reason"]="No compatible reference within 2 °C. Check the apparatus and probe temperature."
        return out
    best=min(pts,key=lambda v:v["distance"])
    if x<pts[0]["coordinate"]-.4 or x>pts[-1]["coordinate"]+.4:
        out["reason"]="Outside the recorded response range. No close reference."
        return out
    out["nearest"]=dict(best,equivalent_cSt=best["cp"]*1000/rho)
    out["reason"]="Nearest reference only. No interpolation outside the bracket."
    # Collapse repeated coordinates before fitting. Do not smooth over a reversed relationship.
    knots=sorted({q["coordinate"] for q in pts})
    y=[math.log(median(v["cst"] for v in pts if v["coordinate"]==k)) for k in knots]
    if any(a>=b for a,b in zip(y,y[1:])):
        out["reason"]="Conflicting reference trend. Inspect the controls before fitting."
    elif _skips_control(out):
        out["reason"]="An intermediate recorded control is outside the temperature window. No interpolation across that gap."
    elif len(knots)>=2 and knots[0]-1e-10<=x<=knots[-1]+1e-10:
        nu=math.exp(float(np.interp(x,knots,y)))
        out.update(estimate=dict(cp=nu*rho/1000,cst=nu),reason="Interpolated between recorded responses. Reference and setup biases remain unresolved.")
    return _screen_gap(out)


def _skips_control(out):
    x=out["coordinate"]
    pts=out["points"]
    left=max((v["coordinate"] for v in pts if v["eligible"] and v["coordinate"]<=x),default=None)
    right=min((v["coordinate"] for v in pts if v["eligible"] and v["coordinate"]>=x),default=None)
    return (left is not None and right is not None and
            any(not v["eligible"] and v["origin"]=="recorded" and left<v["coordinate"]<right for v in pts))


def _screen_gap(out):
    """Apply the existing proximity limit on both sides of a missing bracket.

    When sunflower is excluded by temperature, water and motor oil may
    bracket the response even though neither is close. Keep the recorded
    points available for inspection and leave stored decisions untouched.
    """
    best=out.get("nearest")
    if (best and best.get("distance",0)>.4 and out.get("points") and
            "coordinate" in out and _skips_control(out)):
        return dict(out,nearest=None,estimate=None,
                    reason="No close calibration at this temperature. An intermediate control is outside "
                           "the 2 °C window. Use a reference at the sample temperature.")
    return out


def _local_candidate(out):
    nearest=out.get("nearest") or {}
    return (out.get("reference_setup_compatible") is True and nearest.get("source")=="C · W"
            and nearest.get("origin")=="recorded" and nearest.get("distance",math.inf)<=.5
            and not any(v["eligible"] and v["certified"] for v in out["points"]))


def _local_fit(out, prediction, traces):
    if not 950<=prediction["density_kg_m3"]<=1050:
        return
    # Preserve the wide-range estimate as a comparison, with the same
    # temperature and control gates. Never infer a fluid identity.
    out["interpolation"]=None if _skips_control(out) else out["estimate"]
    try:
        # The transient solver can omit a member that has a clean late
        # return. The axial fit must independently pass every release.
        if len(traces)!=len(prediction["contents"]):
            raise ValueError("Check each release before using the local comparison.")
        local=axial.estimate(traces,prediction["temperature_c"],prediction["density_kg_m3"])
        if [r["content"] for r in local["releases"]]!=prediction["contents"]:
            raise ValueError("The signed release evidence changed.")
    except (ValueError,ArithmeticError,np.linalg.LinAlgError) as err:
        out.update(estimate=None,reason="Local comparison withheld. "+str(err))
        return
    out.update(method=axial.METHOD,axial=local,estimate=dict(cp=local["cp"],cst=local["cst"]),
               reason="Conditional on a water-like response. Other liquids and setup changes can produce similar motion. "
                      "The broad-range curve and virtual models are separate checks.")


def reassess(exp, lock, reviews, rows, *, fit_traces=True):
    """A view over original evidence. Never rewrite a lock or learn from later labels."""
    out=(lock or {}).get("direct") or {}
    screened=_screen_gap(out)
    if screened is not out:
        if session.digest({k:v for k,v in lock.items() if k!="lock_hash"})!=lock.get("lock_hash"):
            return None
        view=dict(lock,direct=screened,original_lock=lock["lock_hash"])
        del view["lock_hash"]
        view["model_guidance"]=guidance(view)
        view["model_rows"]=model_rows(view)
        return view
    if not fit_traces or out.get("method")!="direct-loss-1" or not _local_candidate(out):
        return None
    try:
        if (session.digest({k:v for k,v in lock.items() if k!="lock_hash"})!=lock["lock_hash"]
                or lock["setup"]!=catalog.digest(catalog.RIG) or lock["density_kg_m3"]!=exp["density"]):
            return None
        by_id={t["id"]:t for t in rows}
        valid=[rec for rec in reviews if not rec["reasons"]]
        if [rec["trial"] for rec in valid]!=lock["trials"]:
            return None
        traces=[]
        for rec,member in zip(valid,lock["contents"],strict=True):
            row=by_id[rec["trial"]]
            check,tr=session.analyze_attempt(exp,row,rec["confirmation"])
            if (check["reasons"] or check["hashes"]!=rec["hashes"] or check["content"]!=member
                    or check["release_s"]!=rec["release_s"] or check["temperature_c"]!=rec["temperature_c"]
                    or check["instrument_hash"]!=rec["instrument_hash"]):
                return None
            traces.append(tr)
        view=dict(lock,direct=dict(out,method="direct-loss-2"),original_lock=lock["lock_hash"])
        del view["lock_hash"]
        _local_fit(view["direct"],view,traces)
        view["model_guidance"]=guidance(view)
        view["model_rows"]=model_rows(view)
        return view
    except (ValueError,KeyError,TypeError,OSError):
        return None


def damping(a):
    d=a.get("damping") or {}
    keys=("label","regime","reason","beta_per_s","ratio","ratio_interval","natural_hz",
          "damped_hz","slow_per_s","fast_per_s","relaxation_s","r2","action","warnings")
    return {k:d[k] for k in keys if k in d}


def library():
    """Small read-only history across both the old and new workflows."""
    with storage.connect() as db:
        indexed={}
        for row in db.execute("""SELECT id,experiment_id,created,source,temperature,accepted,reason,
            json_extract(analysis,'$.damping.label') AS label,
            json_extract(analysis,'$.damping.regime') AS regime,
            json_extract(analysis,'$.damping.beta_per_s') AS beta,
            json_extract(analysis,'$.damping.ratio') AS ratio,
            json_extract(analysis,'$.damping.damped_hz') AS hz,
            json_extract(analysis,'$.motion.release_s') AS release_s
            FROM trials ORDER BY created,rowid"""):
            indexed.setdefault(row["experiment_id"],[]).append(dict(row))
        records=[]
        for e in storage.list_experiments():
            plan=e["metadata"].get("exhibition")
            mode=e["metadata"].get("studio",{}).get("mode")
            log=session.events(db,e["id"]) if plan else []
            lock=next((ev["record"] for ev in log if ev["action"]=="lock"),{})
            ref=next((ev["record"] for ev in log if ev["action"]=="reference"),{})
            checked={ev["record"]["trial"]:ev["record"] for ev in log if ev["action"]=="review"}
            trials=indexed.get(e["id"],[])
            for i,t in enumerate(trials,1):
                rec=checked.get(t["id"],{})
                t["name"]=rec.get("confirmation",{}).get("trial_name") or f'{e["label"]} · {i:02}'
                t["exclusions"]=rec.get("reasons")
            val=_screen_gap(lock.get("direct") or {})
            records.append(dict(id=e["id"],label=e["label"],created=e["created"],kind=mode or e["kind"],
                calibration=bool(e["kind"]=="known" or mode=="calibrate" or ref or
                                 (plan and plan["profile"]!="Blind sample")),
                profile=plan["profile"] if plan else e["fluid"],target=e["target_trials"],
                method=e["method"],session=bool(plan),locked=bool(lock),trials=trials,
                density=e["density"],temp=lock.get("temperature_c",e["temperature"]),
                reference=ref.get("cp",e["reference_cp"]),direct=val.get("estimate"),
                method_id=val.get("method"),local_review=val.get("method")=="direct-loss-1" and _local_candidate(val),
                nearest=val.get("nearest"),model=lock.get("research_cP"),loss=lock.get("loss_s")))
    return dict(records=records,anchors=anchors())


def virtual_comparisons(rows, members):
    """Keep each virtual bank separate. Require the whole eligible set and a common bank revision."""
    banks={}
    for row in rows:
        if row["id"] not in members:
            continue
        motion=row["analysis"].get("motion") or {}
        for v in (motion.get("virtual") or {}).get("rows",[]):
            if v.get("nearest_cP") and v.get("source_hash") and v.get("span_cP"):
                key=(v["bank"],v["source_hash"])
                banks.setdefault(key,{})[row["id"]]=v
    out=[]
    for (name,revision),by_trial in banks.items():
        if by_trial.keys()!=set(members):
            continue
        values=list(by_trial.values())
        out.append(dict(bank=name,source_hash=revision,cp=median(v["nearest_cP"] for v in values),
                   low=min(v["span_cP"][0] for v in values),high=max(v["span_cP"][1] for v in values),
                   edge=any(v.get("edge") for v in values)))
    return out


def guidance(prediction):
    """Compare motion matches with the real interpolation without blending estimates."""
    curve=prediction["direct"].get("estimate")
    if prediction["direct"].get("axial"):
        return ("The local value uses the median late axial decay response. Differences with broad or simulated "
                "estimates indicate model sensitivity. Confirm the setup with a separate known sample.")
    if not curve:
        return "No real interpolation is available. Use virtual values for comparison only."
    alternatives=[("Study 38",prediction["research_cP"])]
    alternatives.extend((v["bank"],v["cp"]) for v in prediction["virtual_banks"])
    # Same review threshold as the Studio analyst. It is a disagreement
    # flag, not a confidence interval or a new calibration point.
    divergent=[name for name,value in alternatives if not .67<=value/curve["cp"]<=1.5]
    if divergent:
        return (", ".join(divergent)+(" differs" if len(divergent)==1 else " differ")+" substantially from the real curve. "
                "Check density, the release and sensor alignment before relying on the estimate.")
    return "The real curve is a preliminary interpolation. Agreement with a reference cannot verify accuracy."


def ranked_models(p):
    """Read the stored predictions without changing the lock or treating a reference as a model."""
    nearest=((p or {}).get("direct") or {}).get("nearest")
    rows=[dict(v) for v in (p or {}).get("model_rows",[])
          if v["kind"]!="Nearest reference at sample density"]
    if not nearest or not math.isfinite(nearest["cp"]) or nearest["cp"]<=0:
        return rows
    reference=nearest["cp"]
    for v in rows:
        v["difference_pct"]=100*abs(v["cp"]-reference)/reference
    rows.sort(key=lambda v:v["difference_pct"])
    for i,v in enumerate(rows,1):
        v["rank"]=i
    return rows


def model_rows(p):
    """Shared units for the screen and CSV. A reference is separate from a prediction."""
    rho=p["density_kg_m3"]
    primary=p.get("direct") or {}
    out=[]
    def add(name,cp,kind):
        if cp is not None and math.isfinite(cp) and cp>0:
            out.append(dict(name=name,cp=cp,cst=cp*1000/rho,kind=kind))
    if primary.get("nearest"):
        nearest=primary["nearest"]
        add(nearest["name"],nearest["cp"],"Nearest reference at sample density")
    if primary.get("estimate"):
        if primary.get("axial"):
            add("Late axial decay",primary["estimate"]["cp"],"Water-like response only · preliminary")
        else:
            add("Direct interpolation",primary["estimate"]["cp"],"Recorded reference curve")
    if primary.get("interpolation"):
        add("Broad-range interpolation",primary["interpolation"]["cp"],"Recorded reference curve · comparison")
    add("Study 38",p.get("research_cP"),"Simulation-trained estimate")
    add("Local correction",(p.get("shadow") or {}).get("research_cP"),"Shadow comparison")
    for v in p.get("virtual_banks",[]):
        span=f'{v["low"]:.3g}–{v["high"]:.3g} cP'
        add(v["bank"]+" · virtual",v["cp"],"Median shape match · candidate span "+span+
            (" · edge of grid" if v["edge"] else ""))
    for key,v in (p.get("expert_raw_cP") or {}).items():
        add(key.replace("_"," "),v,"Individual model before clipping")
    for i,q in enumerate(p.get("comparison") or [],1):
        add(f"Release {i} · {q.get('route') or 'waveform'}",q.get("diagnostic_cP"),"Alternative waveform fit")
    return out
