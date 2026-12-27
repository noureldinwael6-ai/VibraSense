"""Fixed Study 38 waveform ensemble. Only sensor observables and density enter."""
import csv
import json
import hashlib
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.special import expit
from scipy.interpolate import PchipInterpolator

from .wave import (XL, YL, DRY, T, RR, compete, drag_coeff, extra, fit, joint,
                   keep, posterior, project, solutions, transient)

VERSION = "study38.windows.1"
ASSETS = Path(__file__).resolve().parents[2] / "reference_data/exhibition"
EXPERTS = "dynamics topology tensor joint_mae joint_mse posterior_mid physics broad_clip minimal".split()
TYPES = "minimal dynamics topology tensor joint".split()
MANIFEST = json.loads(Path(__file__).with_name("frozen.json").read_text())
SNAPSHOT = hashlib.sha256(json.dumps(MANIFEST, sort_keys=True).encode()).hexdigest()


@lru_cache(maxsize=1)
def parameters():
    models = {}
    for rel, digest in MANIFEST.items():
        path = ASSETS / Path(rel).name
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Model integrity failure")
        if path.suffix == ".npz":
            with np.load(path, allow_pickle=False) as arrays:
                values = dict(arrays)
                if (len(set(values["cols"]))!=len(values["cols"]) or list(values["names"])!=["mse","mae"]
                        or any(values[f"{name}_{field}"].shape!=(count,25)
                               for name,count in (("mse",147),("mae",101))
                               for field in ("value","feature_idx","num_threshold","missing_go_to_left","left","right","is_leaf"))):
                    raise ValueError("Incompatible model schema")
                models[path.stem] = values
    def table(name):
        with (ASSETS / name).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    weights = np.array([[float(row[k]) for k in EXPERTS] for row in table("weights.csv")])
    if weights.shape != (3, 9) or not np.allclose(weights.sum(1), 1) or (weights < 0).any():
        raise ValueError("Invalid ensemble")
    return models, weights, [float(v["half"]) for v in table("edge_calibration.csv")], json.loads((ASSETS / "power.json").read_text())


def trees(model, features):
    values = np.array([features.get(k, np.nan) for k in model["cols"]])
    out = {}
    for name in ("mse", "mae"):
        m = {k[len(name)+1:]: v for k,v in model.items() if k.startswith(name + "_")}
        idx = np.arange(len(m["value"]))
        nodes = np.zeros_like(idx)
        for _ in range(m["value"].shape[1]):
            pos = (idx, nodes)
            done = m["is_leaf"][pos].astype(bool)
            if done.all():
                out[name] = m["offset"][0] + m["value"][pos].sum()
                break
            a = values[m["feature_idx"][pos]]
            left = np.where(np.isnan(a), m["missing_go_to_left"][pos], a <= m["num_threshold"][pos])
            nodes = np.where(done, nodes, np.where(left, m["left"][pos], m["right"][pos]))
        else:
            raise ValueError("Invalid tree")
    return out


def inverse(features, density):
    models, weights, widths, (a,b,c,e) = parameters()
    r = density / 1000
    loss = features.get("loss", features.get("ret"))
    if loss is None or loss <= DRY:
        raise ValueError("Unresolved loss")
    x = np.log((loss - DRY)/r)
    y = np.linspace(-3, 11, 4097)
    line = np.interp(y, YL, XL)
    spline = PchipInterpolator(YL, XL)(np.clip(y, YL[0], YL[-1]))
    shape = .47*line + .53*spline + .39*np.minimum(y-YL[0], 0) + .76*np.maximum(y-YL[2], 0)
    drag = np.log(np.polyval(drag_coeff()[::-1], np.exp(.5*y)))
    z = np.interp(x, .69*shape + .31*drag, y) + np.log(r)
    w = features.get("w", features.get("return_w"))
    inputs = dict(features, coordinate=x, logrho=np.log(r), omega=w,
                  contrast=np.log(r)-np.interp(x,XL,np.log(RR)), dw=w-np.interp(x,XL,[8.74,8.106,8.17]))
    physics, mid, _ = posterior(np.array([r]), np.array([x]))[0]
    broad = solutions(np.array([loss]), np.array([density]), 1.)[0][0]
    raw = dict(physics=physics, posterior_mid=mid, broad_clip=broad)
    for kind in TYPES:
        t = trees(models[kind], inputs)
        raw[kind] = np.exp(z + .52*t["mse"] + .48*t["mae"])
        if kind == "joint":
            raw.update({f"joint_{k}": np.exp(z + v) for k,v in t.items()})
    low = expit((x-XL[0]-.52)/.23)
    high = expit((x-XL[2]-.50)/.23)
    mix = np.array([1-low, low-high, high]) @ weights
    v = np.exp(mix @ np.log(np.clip([raw[k] for k in EXPERTS], .3, 10000)))
    lo, hi = np.log(v/.3), np.log(10000/v)
    edge = v*np.exp(lo*np.expm1(-a*np.exp(-lo/b))-hi*np.expm1(-c*np.exp(-hi/e)))
    band = np.digitize(x, [XL[0]+.18,XL[0]+.82,XL[1],XL[2]-.35,XL[2]+.56,XL[2]+1.52])
    return dict(coordinate=x, unadjusted_cP=v, expert_raw_cP=raw, weights=dict(zip(EXPERTS,mix)),
                research_cP=edge, research_cSt=edge/r, low_cP=edge*np.exp(-widths[band]), high_cP=edge*np.exp(widths[band]))


def hold(reason):
    return dict(version=VERSION, snapshot=SNAPSHOT, approved=False, measured_cP=None, measured_cSt=None,
                research_cP=None, research_cSt=None, low_cP=None, high_cP=None, reason=reason, mode="none")


def extract(traces, independent_rest):
    seen, signed, samples, init, accepted = set(), [], [], [], []
    for t, xyz, valid, marker in traces:
        if marker is None or not np.isfinite(marker):
            return None, "missing release"
        t, xyz, valid = np.asarray(t,float), np.asarray(xyz,float), np.asarray(valid)
        if (t.ndim != 1 or len(t)<1500 or xyz.shape != (len(t),3) or valid.shape != t.shape
                or not np.all(valid == 1) or not np.isfinite(t).all() or not np.isfinite(xyz).all()):
            return None, "invalid samples"
        digest = hashlib.sha256(np.ascontiguousarray(xyz).tobytes()).digest()
        y = project(t-marker,xyz)
        if digest in seen or y is None:
            return None, "duplicate, timing or signal failure"
        seen.add(digest)
        signed.append(y)
        tr = (t,xyz,valid,marker)
        v = transient(*tr)
        if v:
            accepted.append(len(signed)-1)
            samples.append(keep(tr,{}))
            init.append([v[k] for k in ("tbeta","tw","tv","th","tphase","tk")])
    if len(samples)>=2:
        data, init = np.stack(samples), np.array(init)
        f = joint(data, init)
        if f:
            alt = joint(data, init, True)
            if alt:
                f.update(alt=np.log(alt["loss"]/f["loss"]), alt_err=alt["err"]/f["err"], alt_k=alt["k"])
            if not (f["err"]<=.045 and f["diff"]<=.18 and f["wsd"]<=.05 and 6.1<=f["w"]<=11.9 and abs(f.get("alt",1))<.24):
                return None, "unstable transient"
            if len(data)==3:
                f.update(extra(data))
            return dict(f,nfit=len(data),fit_indices=accepted), None
    slow = fit(np.median(signed,0))
    if len(signed)!=3 or not slow:
        return None, "motion fit unresolved"
    rest = np.asarray(independent_rest,float)
    if rest.shape!=(3,) or not np.isfinite(rest).all():
        return None, "unverified rest or ambiguous slow return"
    xs = [np.stack([np.interp(T,np.array(t)-m,v) for v in np.array(x).T],1) for t,x,_,m in traces]
    if not compete(xs,rest)[-1]:
        return None, "unverified rest or ambiguous slow return"
    return dict(ret=slow["tau"], return_w=slow["w"], rms=slow["rms"], half=slow["half"], nfit=0), None


def predict(traces, density, *, motion_ok, same_sample, same_setup, acquisition_ok, free_release_confirmed, independent_rest=None):
    try:
        if (len(traces) not in (2,3) or len(motion_ok)!=len(traces)
                or any(flag is not True for flag in (*motion_ok,same_sample,same_setup,acquisition_ok,free_release_confirmed))):
            return hold("unconfirmed group or motion")
        if density is None or not 770<=density<=1280:
            return hold("density outside research scope")
        f, problem = extract(traces, independent_rest)
        if problem:
            return hold(problem)
        response = inverse(f,density)
        if not np.isfinite(list(response[k] for k in ("research_cP","low_cP","high_cP"))).all() or response["low_cP"]<.30 or response["high_cP"]>10000:
            return dict(hold("response near or beyond design bounds"), diagnostics=f, expert_raw_cP=response["expert_raw_cP"])
        inside = XL[0]+.4 < response["coordinate"] < XL[2]-.4
        result = hold("interior diagnostic" if inside else "boundary or extended diagnostic")
        result.update(response, diagnostics=f, mode="oscillation" if "loss" in f else "slow")
        return result
    except (OSError, KeyError, ValueError, IndexError, TypeError, FloatingPointError, OverflowError, np.linalg.LinAlgError):
        return hold("Check samples and installed model files. No stable fit available.")
