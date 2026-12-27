"""Offline analysis only. Never emits an approved measurement.
Run from this directory. Inputs are fitted loss times in SECONDS, one per three
independent releases. This module cannot verify release, sensor or fluid quality.
The reference designs are hypothetical. Never use guessed liquid specifications.
"""
from .frozen import ASSETS,parameters
import numpy as np
from scipy.interpolate import PchipInterpolator
DRY=0.00017221847482139729
conditions=[(.2,1000),(1.0155230382,1000),(8.,950),(63.,843),(210.,930),(700.,851),(14000.,1000)]
conditions += [(v*r,round(1000*r)) for v in [.48,2.9,23.,3800.] for r in [.80,1.24]]
conditions += [(.315*.92,920.),(1.65*1.03,1030.)]
eight=[0,1,2,3,5,6,9,10]
def standard_table(n):
    if n not in [8,15,17]:raise ValueError("Unsupported reference design")
    return np.array(conditions)[eight if n==8 else list(range(n))]
def location(x):
    m=np.median(x)
    return m+np.clip(x-m,-.12,.12).mean()
def logloss(values):
    x=np.asarray(values,float)
    if not np.all(np.isfinite(x)) or np.any(x<=DRY):raise ValueError("unresolved loss")
    return location(np.log(x-DRY))
def inverse(raw,logtau,d,require_inside=True):
    u=raw.copy()
    if len(raw)==8:
        # Conditional mean from complete development profiles. Only the eight observed coordinates enter.
        parameters()
        dev=np.load(ASSETS/'reference_prior.npy',allow_pickle=False)
        C=np.cov(dev.T);m=dev.mean(axis=0)
        A=np.linalg.solve(C[eight][:,eight]+.005**2*np.eye(8),C[eight])
        u=m+(raw-m[eight])@A
        u[eight]=raw
    std=standard_table(len(u))
    r=np.log(std[:,1]/1000);v=np.round(np.log(std[:,0])-r,9)
    s=u-r
    alpha=np.clip(sum((s[a+1]-s[a])/(r[a+1]-r[a]) for a in (7,9,11,13))/4.12,-.4,.4)
    knots=np.unique(v)
    curve=np.array([(s-alpha*r)[v==k].mean() for k in knots])
    if not np.all(np.diff(curve)>0):raise ValueError("nonmonotone controls")
    x=logtau-(1+alpha)*d
    if x<curve[0] or x>curve[-1]:
        if require_inside:raise ValueError("outside measured calibration")
        i=0 if x<curve[0] else -2
        y=knots[i]+(x-curve[i])*(knots[i+1]-knots[i])/(curve[i+1]-curve[i])
    else:
        y=.80*PchipInterpolator(curve,knots)(x)+.20*np.interp(x,curve,knots)
    return float(np.exp(y+d))
def study(controls,loss_seconds,densities,*,quality_checked=False,adaptive=False):
    """Research-only. See README for required conditions, shapes, limitations and hold behavior."""
    hold=dict(approved=False,measured_cP=None,research_cP=None)
    if not quality_checked:return dict(hold,reason="unverified input")
    n=len(controls);spec=standard_table(n)
    if adaptive and n==8:return dict(hold,reason="adaptive mode requires 15 or 17 standards")
    try:
        raw=[]
        for seq,(mu,rho) in zip(controls,spec):
            need=18 if adaptive and mu<12 else 6
            if len(seq)!=need:raise ValueError("incomplete standard")
            raw.append(logloss(seq))
        raw=np.array(raw)
        q=np.asarray(loss_seconds,float);d=np.asarray(densities,float)
        if q.ndim!=1 or d.ndim!=1 or not np.isfinite(d).all() or np.any((d<770)|(d>1280)):
            raise ValueError("missing density or outside operating scope")
        if len(d) not in (1,6) or len(q)<1:raise ValueError("missing releases or densities")
        dr=location(np.log(d/1000.))
        if adaptive:
            if len(d)!=6 or len(q)<6:raise ValueError("need six initial triplets and six density observations")
            ctrl=np.array([logloss(t[:6]) for t in controls[:15]])
            initial=inverse(ctrl,logloss(q[:6]),dr)
            if initial<12 and len(q)!=18:raise ValueError("low response requires 18 total triplets")
            if initial>=12 and len(q)!=6:raise ValueError("expected six triplets")
        elif len(q) not in [1,2,3,4,6]:raise ValueError("unsupported triplet count")
        p=inverse(raw,logloss(q),dr)
        if not .3<=p<=10000:raise ValueError("beyond design range")
        return dict(hold,research_cP=p,reason="research only")
    except ValueError as e:return dict(hold,reason=str(e))
