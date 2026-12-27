"""Virtual experiments. The predictor sees only a triplet, independent rest and a density observation."""
import numpy as np
from . import families, frozen, distributions
from .wave import T, DRY, field, displacement


def single(a):
    """Fixed design groups that are evaluated by the same waveform service."""
    if a.family=="catalog":
        # A virtual temperature series is a generator input only.
        c=distributions.condition_at(a.condition,a.temperature_c if a.interpolate else None)
        return a.model_copy(update=dict(cp=c["cp"],rho=c["rho"],temperature_c=c["temp"])), c
    return a,None


def trials(a,check):
    if a.design=="single":
        yield None
    elif a.design=="templates":
        from .shifted import panel
        yield from panel(a.seed,check)
    elif a.design=="catalog":
        for info,traces in families.physics(a.seed,"catalog"):
            check()
            yield info,traces,[1100,2750,3800]
    elif a.design in ("memory","grid","outside"):
        for info,traces in families.physics(a.seed,a.design):
            check()
            yield info,traces,[1100,2750,3800]
    elif a.design=="curve":
        for m,traces in families.curve(a.seed):
            check()
            if not m["reference"]:
                yield dict(target=m["truth"],density=m["density"],true_rho=m["rho_actual"],
                           trial=m["trial"]-5,suite="curve"),traces,[1300,3100,4900]
    elif a.design=="transport":
        for info,traces in families.challenge(a.seed,set(range(20))):
            check()
            yield info,traces,[1250,2550,3800]
    elif a.design=="shift":
        from .simulation import generate
        # Shared shifted rig, independent log-uniform targets, readings and release streams.
        rng=np.random.default_rng([a.seed,519])
        for i in range(20):
            check()
            spec=a.model_copy(update=dict(family="shift",cp=float(np.exp(rng.uniform(np.log(.3),np.log(1e4)))),
                                          rho=float(rng.uniform(780,1260)),fault="none"))
            traces,density,truth=generate(spec,i+1)
            yield dict(target=truth["dynamic_cP"],density=density,true_rho=spec.rho,
                       trial=i,suite="shift"),traces,[1250,2550,3800]


def control(z,kind,rng):
    """Generate a known non-release in device time. No class is inferred from a liquid."""
    u=(T/rng.uniform(.26,1.95)).clip(0)
    h=u.clip(0,1)
    choices={"no motion":np.ones(len(T)), "guided":(1+4*u)*np.exp(-4*u),
             "exponential":np.exp(-u), "half cosine":.5+.5*np.cos(h*np.pi),
             "cubic":1-3*h*h+2*h**3, "away":1-np.exp(-u),
             "abrupt":(T<=.03).astype(float),"sigmoid":(1+np.exp(-4.8))/(1+np.exp(10*u-4.8)),
             "forced mimic":field(displacement(T.clip(0),8.1,.63),.18)}
    return choices.get(kind,z)


def compare(traces,record):
    """Common zero = recorded release. Keep shape discrepancy and count offsets distinct."""
    t,x,f,m=traces[0]
    u,y,g,n=record
    if n is None or not np.all(g==1) or not np.all(f==1):
        return dict(reason="Need two uninterrupted releases.")
    zz=frozen.project(t-m,x)
    observed=frozen.project(u-n,y)
    if zz is None or observed is None:
        return dict(reason="Check excursion, timing and rails before comparing.")
    keep=(T<=min(t[-1]-m,u[-1]-n))&(T>=max(t[0]-m,u[0]-n))
    xv=np.array([np.interp(T[keep],t-m,v) for v in x.T])
    yv=np.array([np.interp(T[keep],u-n,v) for v in y.T])
    delta=observed[keep]-zz[keep]
    metrics=[]
    for times,xyz,valid,marker in (record,traces[0]):
        fit=frozen.transient(times,xyz,valid,marker)
        b=fit.get("tbeta")
        metrics.append(dict(beta_per_s=b,period_s=2*np.pi/np.sqrt(fit["tw"]**2-b*b) if b and fit["tw"]>b else None))
    return dict(columns=["seconds","recorded","simulated","residual"],
                series=np.c_[T[keep],observed[keep],zz[keep],delta][::3].tolist(),
                normalized_rms=float(np.sqrt(np.mean(delta**2))),seconds=[T[keep][0],T[keep][-1]],
                xyz_rms_counts=np.sqrt(np.mean((xv-yv)**2,axis=1)).tolist(),
                recorded=metrics[0],simulated=metrics[1])


def score(rows):
    ok=[r for r in rows if r["research_cP"] is not None]
    errors=[100*abs(r["research_cP"]/r["target_cP"]-1) for r in ok if r["target_cP"]]
    return dict(cases=len(rows),returned=len(ok),withheld=len(rows)-len(ok),
                coverage_pct=100*len(ok)/len(rows),mape_returned_pct=float(np.mean(errors)) if errors else None,
                p90_returned_pct=float(np.percentile(errors,90)) if errors else None,
                outside=sum(r["outside"] for r in rows),outside_returned=sum(r["outside"] for r in ok),
                physical_approvals=0)
