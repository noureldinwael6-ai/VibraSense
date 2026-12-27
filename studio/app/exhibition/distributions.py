"""Private rig statistics and tabulated scenarios. No physical prediction imports this data."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path

import numpy as np

from .frozen import ASSETS


@lru_cache(maxsize=1)
def data():
    text=(ASSETS/'rig-study.json').read_bytes()
    expected=Path(__file__).with_name('rig-study.sha256').read_text().strip()
    if hashlib.sha256(text).hexdigest()!=expected:
        raise ValueError("Restore the virtual rig parameters before running a study.")
    return json.loads(text)


def properties():
    return data()["conditions"]

def condition_at(ident, temperature=None):
    """Interpolate only within the selected material's virtual series."""
    entries=properties()
    ref=next((r for r in entries if r["id"]==ident),None)
    if ref is None:
        raise ValueError("Choose a tabulated condition.")
    if temperature is None or temperature==ref["temp"]:
        return dict(ref,interpolated=False)
    records=sorted((r for r in entries if r["fluid"]==ref["fluid"]),key=lambda r:r["temp"])
    t=[r["temp"] for r in records]
    if not t[0]<=temperature<=t[-1] or np.any(np.diff(t)<=0):
        raise ValueError("No supported temperature relation here. Use a listed condition.")
    return dict(ref,temp=temperature,interpolated=True,
                cp=float(np.exp(np.interp(temperature,t,np.log([r["cp"] for r in records])))),
                rho=float(np.interp(temperature,t,[r["rho"] for r in records])))


@lru_cache(maxsize=1)
def fit():
    """Joint alignment in log signal space. Only aggregate parameters enter the sampler."""
    table=data()
    target=np.array(table["target"]).reshape(3,5)
    ids=list(table["rigs"])
    x=np.asarray(list(table["rigs"].values()),float).reshape(-1,3,5)
    valid=(np.isfinite(x)&(x>0)).all(axis=(1,2))
    # Columns: swing, early loss, angular frequency, decay and linear loss.
    # Also compare the linear vs early loss discrepancy as a fit diagnostic.
    delta=np.log(x[valid]/target)
    mismatch=delta[:,:,4]-delta[:,:,1]
    distance=np.sqrt(np.mean(np.concatenate([delta[:,:,:4],mismatch[:,:,None]],axis=2)**2,axis=(1,2)))
    width=max(np.median(distance)/2,1e-6)
    weights=np.exp(-.5*(distance/width)**2)
    weights/=weights.sum()
    # Weighted joint variations in frequency, loss and amplitude. Preserve cross-correlation.
    setup=delta[:,:,[2,1,0]].mean(axis=1)
    mean=np.average(setup,weights=weights,axis=0)
    covariance=np.cov(setup.T,aweights=weights)
    # Robust within-liquid scatter independently estimated on the qualified measured fits.
    observed=table["measured"]
    residuals=[]
    for tag in "COM":
        block=np.log(np.array([v[1:4] for v in observed if v[0]==tag]))
        residuals.extend(block-np.median(block,axis=0))
    repeat=1.4826*np.median(np.abs(residuals),axis=0)
    values=np.array([v[1:] for v in observed])
    matched=[]
    rows=iter(zip(distance,weights,mismatch))
    for name,ok in zip(ids,valid):
        if not ok:
            matched.append(dict(rig=name,weight=0.,reason="unresolved reference features"))
            continue
        gap,w,err=next(rows)
        matched.append(dict(rig=name,weight=float(w),log_rms=float(gap),
                            residual_gap=float(np.sqrt(np.mean(err**2)))))
    summary=dict(rigs=len(ids),usable=len(distance),excluded=int(sum(~valid)),effective=float(1/(weights@weights)),
                 median_gap=float(np.median(distance)),weight="Gaussian in log feature residuals",
                 bandwidth=float(width),observed_fits=len(observed),repeat_log_sd=repeat.tolist(),
                 covariance=covariance.tolist(),mean_log_difference=mean.tolist(),
                 waveform_residual_median=float(np.median(values[:,3])),
                 lateral_median=float(np.median(values[:,4])),jitter_ms=float(np.median(values[:,5])),
                 axes=["angular frequency","loss time","stroke in counts"],
                 ranked=sorted(matched,key=lambda r:-r["weight"]))
    return summary


def rig_draw(rng):
    # Center the pool on observed features. Clip log perturbations for stable simulation.
    # These are scenario variations, not physical parameter confidence limits.
    model=fit()
    cov=np.asarray(model["covariance"])
    diff=rng.multivariate_normal(np.zeros(3),cov)
    return np.exp(np.clip(diff,[-.08,-.30,-.5],[.08,.30,.5]))
