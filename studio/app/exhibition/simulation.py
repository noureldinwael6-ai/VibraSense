"""Replay-only and virtual scopes. SI dynamics, independent measurement draws."""
import csv
from typing import Literal
import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.integrate import solve_ivp
from scipy.interpolate import PchipInterpolator

from . import frozen, precision, studies, distributions
from .rig import mech
from .jobs import checkpoint
from .uncertainty import Budget, sensitivity
from .wave import displacement, field, T, XL, YL, DRY
from .session import estimate
from ..bench.unified import damping

LEVELS=[.3,.5,.75,1.,1.5,3.,10.,30.,63.,100.,300.,500.,700.,1000.,1500.,2000.,3000.,5000.,7000.,10000.]
REST=np.array([1250.,2550.,3800.])


IMPOSED={"ramp","forced mimic","guided","no motion","cubic","away","half cosine","exponential","abrupt","sigmoid"}


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid",allow_inf_nan=False)
    mode: Literal["waveform","8","15","17"]="waveform"
    family: Literal["measured","dry","curve","memory","transport","shift","catalog","fitted"]="measured"
    cp: float = Field(default=63,ge=.2,le=14000)
    rho: float = Field(default=843,ge=770,le=1280)
    density_sd: float = Field(default=2,ge=0,le=100)
    temperature_c: float = Field(default=20,ge=0,le=90)
    seed: int = Field(default=38,ge=0,le=2**31)
    stroke_mm: float = Field(default=30,ge=4,le=45)
    gap_mm: float = Field(default=150,ge=85,le=300)
    mass_kg: float = Field(default=.063333333,ge=.02,le=.2)
    added_mass: float = Field(default=.08,ge=0,le=.6)
    noise: float = Field(default=7,ge=0,le=500)
    kick: float = Field(default=0,ge=-2,le=2)
    fault: Literal["none","lateral","dropout","clip","drift","jitter","sticking","ramp","forced mimic","double pull","guided","no motion","cubic","away","half cosine","exponential","abrupt","sigmoid"]="none"
    design: Literal["single","grid","curve","memory","transport","shift","catalog","outside","templates"]="single"
    condition: int = Field(default=5,ge=1,le=198)
    interpolate: bool=False
    thermometer_sd: float=Field(default=0,ge=0,le=10)
    jitter_ms: float=Field(default=0,ge=0,le=2)
    drift: float=Field(default=0,ge=-500,le=500)
    lateral: float=Field(default=0,ge=0,le=.5)
    drop_probability: float=Field(default=0,ge=0,le=.2)
    stiffness: float|None=Field(default=None,ge=3,le=14)
    memory: float|None=Field(default=None,ge=0,le=1)
    quadratic: float|None=Field(default=None,ge=0,le=.2)
    cubic: float|None=Field(default=None,ge=-.1,le=.2)
    replay_case: str=Field(default="",max_length=120)
    budget: Budget|None=None



def integrate(t,w,tau,memory=0.,drag=0.,cubic=0.,v0=0.,step=.01):
    def rhs(_,state):
        x,v,a,b=state
        return [v,-w*w*(x*(1+cubic*x*x)+tau*v+memory*(.7*(v-a)+.3*(v-b)))-drag*v*abs(v),
                (v-a)*25,(v-b)/.45]
    sol=solve_ivp(rhs,(0,float(t[-1])),(1.,v0,0.,0.),method="LSODA",rtol=1e-8,atol=1e-10,
                  max_step=step,dense_output=True)
    if not sol.success:
        raise ValueError("Integration failed")
    return sol.sol(np.maximum(t,0))[0]


def loss(cp,rho,shift):
    u=np.log(cp*1000/rho)
    middle=PchipInterpolator(YL,XL)(np.clip(u,YL[0],YL[2]))
    return DRY+rho/1000*np.exp(middle+.39*min(u-YL[0],0)+.76*max(u-YL[-1],0)+shift)


def inject(trace,kind,rng):
    t,x,f,m=trace
    t,x,f=t.copy(),x.copy(),f.copy()
    u=t-m
    i=int(np.searchsorted(t,m))
    if kind=="clip":x[i:i+6,2]=32767
    if kind=="dropout":f[i:i+8]=0
    if kind=="lateral":x[:,0]+=np.rint(5000*np.sin(7*u)*np.exp(-abs(u)))
    if kind=="drift":x[:,2]+=np.rint(340*u)
    if kind=="jitter":t+=rng.uniform(-.0015,.0015,len(t))
    if kind=="sticking":x[i:]=x[i]
    if kind=="ramp":
        x[i:]=np.rint(x[-1]+np.maximum(0,1-u[i:,None]/2)*(x[i]-x[-1]))
    if kind=="double pull":x[i+150:i+170]=x[i]
    return t,x,f,m


def generate(a, replicate=0):
    """Manual scenario with separate setup, release, sensor and density random streams."""
    setup=np.random.default_rng([a.seed,180])
    release,sensor,probe=[np.random.default_rng(seed) for seed in np.random.SeedSequence([a.seed,replicate,731]).spawn(3)]
    vary=a.family in ("transport","shift","curve","memory")
    shift=setup.normal(0,.10 if vary else .012)
    observed=distributions.fit()
    omega_scale,loss_scale,stroke_scale=(distributions.rig_draw(setup) if a.family=="fitted" else (1.,1.,1.))
    is_dry=a.family=="dry"
    tau=DRY if is_dry else loss(a.cp,a.rho,shift)*loss_scale
    if a.family=="curve":
        nu=np.log(a.cp*1000/a.rho)
        tau=DRY+(tau-DRY)*np.exp(setup.uniform(-.10,.10)*np.sin(nu)**2)
    density=float(probe.normal(a.rho,a.density_sd))
    temp=float(probe.normal(a.temperature_c,a.thermometer_sd))
    k=a.stiffness if a.stiffness is not None else (2*np.pi*1.38560267)**2*.063333333
    w=np.sqrt(k/(a.mass_kg*(1+(a.added_mass*a.rho/1000 if not is_dry else 0))))*omega_scale
    scatter=np.clip(observed["repeat_log_sd"],0,.2) if a.family=="fitted" else [.002,.012,0]
    signals=[]
    for _ in range(3):
        checkpoint()
        jitter=observed["jitter_ms"] if a.family=="fitted" else a.jitter_ms
        t=T+np.clip(sensor.normal(0,jitter/1000,len(T)),-.002,.002)
        t0=t.clip(0)
        freq=w*np.exp(release.normal(0,scatter[0]))
        b=tau*np.exp(release.normal(0,scatter[1]))
        initial=a.kick+release.normal(0,.06)
        memory=a.memory if a.memory is not None else (.65 if a.family in ("memory","transport") else 0.)
        drag=a.quadratic if a.quadratic is not None else (.015 if a.family in ("memory","transport") else 0.)
        cubic=a.cubic if a.cubic is not None else (.025 if a.family in ("memory","transport") else 0.)
        if memory or drag or cubic:
            series=mech(freq,b,min(memory*b,.005),drag,cubic,initial)
            z=np.interp(t0,np.arange(len(series))*.01,series)
        else:
            z=displacement(t0,freq,b,initial)
        h=a.stroke_mm/a.gap_mm
        if a.family=="transport":
            def cylinder(u):
                d=1-h*u
                return (d+.08)/np.hypot(.15,d+.08)-(d-.08)/np.hypot(.15,d-.08)
            y=(cylinder(z)-cylinder(0))/(cylinder(1)-cylinder(0))
        elif a.family=="shift":
            y=(np.maximum(.2,1-h*z)**(-2.55)-1)/((1-h)**(-2.55)-1)
        else:
            y=field(z,h)
        if a.fault in IMPOSED:
            y=studies.control(y,a.fault,release)
        vec=np.array([.16,-.33,.92])+release.normal(0,.012,3)
        strength=7000*(a.stroke_mm/30)*(150/a.gap_mm)**3*stroke_scale*np.exp(release.normal(0,scatter[2]))
        x=REST+strength*np.outer(y,vec)+sensor.normal(0,a.noise,(len(y),3))
        x+=np.outer(t0,[a.drift,0,0])
        x[:,1]+=a.lateral*strength*np.sin(6.2*t0)*np.exp(-.6*t0)
        valid=np.ones(len(t))
        if a.drop_probability:
            valid[sensor.random(len(t))<a.drop_probability]=0
        signals.append(inject((t+1,np.clip(np.rint(x),-32768,32767),valid,1.),a.fault,sensor))
    return signals,density,dict(dynamic_cP=None if is_dry else a.cp,density_kg_m3=a.rho,omega=w,tau_s=tau,
                                temperature_c=a.temperature_c,indicated_temperature_c=temp,effective_k_N_m=k)


def plot(tr,saved=None):
    t,x,f,m=tr
    d=damping.analyze(t,x,f,m) if saved is None else saved
    use=np.arange(0,len(t),max(1,len(t)//540))
    return dict(raw=np.column_stack([t[use]-m,x[use],f[use]]).tolist(),marker_s=m,
                regime=d.get("regime"),fit=d.get("series",[]),fit_columns=d.get("series_columns",[]),
                beta_per_s=d.get("beta_per_s"),ratio=d.get("ratio"),period_s=1/d["damped_hz"] if d.get("damped_hz") else None)


def alignment():
    frozen.parameters()
    with (frozen.ASSETS/"selection.csv").open() as f:
        rows=list(csv.DictReader(f))
    # Diagnostic weighting only. No simulated rig is selected as the physical rig.
    matches=[float(x["windows"]) for x in rows if x["complete"]=="True" and x["windows"]]
    w=np.exp(-np.array(matches)/np.median(matches))
    return dict(rigs=len(rows),usable=len(w),excluded=len(rows)-len(w),weight="exp(−window gap / median gap)",
                effective=float(w.sum()**2/(w@w)),median_gap=float(np.median(matches)))


def fast(a):
    setup,rng,query=[np.random.default_rng(seed) for seed in np.random.SeedSequence(a.seed).spawn(3)]
    n=int(a.mode)
    controls=[]
    shift=setup.normal(0,.04)
    for cp,rho in precision.standard_table(n):
        count=18 if n==17 and cp<12 else 6
        controls.append(loss(cp,rho,shift)*np.exp(rng.normal(0,.022,count)))
    densities=query.normal(a.rho,a.density_sd,6)
    q=loss(a.cp,a.rho,shift)*np.exp(query.normal(0,.025,6))
    def run():
        return precision.study(controls,q,densities,quality_checked=True,adaptive=n==17)
    result=run()
    if n==17 and result["reason"]=="low response requires 18 total triplets":
        q=np.r_[q,loss(a.cp,a.rho,shift)*np.exp(query.normal(0,.025,12))]
        result=run()
    result.update(scope="simulation · fitted loss times only",measured_cSt=None,training_eligible=False,
                  research_cSt=result["research_cP"]/np.exp(precision.location(np.log(densities/1000))) if result["research_cP"] else None,
                  version=f"Study 39 · {n} conditions"+(" · partly inferred" if n==8 else ""),
                  control_loss_s=[v.tolist() for v in controls],standards=precision.standard_table(n).tolist(),control_releases=3*sum(map(len,controls)),
                  query_releases=3*len(q),density_observations=densities.tolist(),query_loss_s=q.tolist())
    return result,dict(dynamic_cP=a.cp,density_kg_m3=a.rho,indicated_temperature_c=a.temperature_c)


def observable_group(signals,density,rest,scope,free_release,uncertainty=None):
    # Never infer an operator confirmation from waveform shape. Check the observed
    # excursion, lateral travel, plateau return and second touch independently.
    if free_release is not True:
        return frozen.hold("Free release unconfirmed. Inspect the trace.")
    for t,x,f,m in signals:
        pre=(t-m>-.26)&(t-m<-.05)
        if not pre.any() or not np.all(f==1):
            return frozen.hold("Check the pre-release hold and dropped samples.")
        axis=np.median(x[pre],0)-rest
        size=np.linalg.norm(axis)
        if size<200:
            return frozen.hold("No distinct hold.")
        z=(x-rest)@axis/(size*size)
        side=np.linalg.norm(x-rest-np.outer(z,axis),axis=1)/size
        if np.quantile(side[(t>=m)&(t<m+1)],.9)>.18 or abs(np.median(z[-130:]))>.18:
            return frozen.hold("Lateral motion or drift. Repeat from independent rest.")
        if np.max(np.abs(np.diff(z)))>.4:
            return frozen.hold("Abrupt movement or second pull.")
    return estimate(signals,density,rest,scope,uncertainty)


def run(a,record=None):
    frozen.parameters()
    checkpoint()
    if a.design!="single" and a.fault in IMPOSED and a.fault!="ramp":
        raise ValueError("Select one liquid for an imposed non-release.")
    if a.design!="single" and a.family!="measured":
        raise ValueError("A panel defines its own rig and conditions.")
    table=[]
    chart=comparison=budget=None
    spec,condition=studies.single(a) if a.design=="single" else (a,None)
    if a.mode!="waveform":
        if a.design!="single" or a.family=="dry" or a.fault!="none" or a.replay_case or a.budget:
            raise ValueError("Fast protocols require a single liquid without waveform controls.")
        result,truth=fast(spec)
    else:
        for item in studies.trials(spec,checkpoint):
            checkpoint()
            if item is None:
                signals,density,truth=generate(spec)
                rest=REST
                info=dict(trial=0,suite=spec.family,target=truth["dynamic_cP"],true_rho=spec.rho)
            else:
                info,signals,rest=item
                density=info["density"]
                noise=np.random.default_rng([a.seed,int(info["trial"]),294])
                signals=[inject(tr,a.fault,noise) for tr in signals]
            signals=[(t,np.clip(np.rint(x),-32768,32767),f,m) for t,x,f,m in signals]
            free=a.fault not in IMPOSED
            value=(frozen.hold("Dry apparatus control. No liquid inference.") if item is None and a.family=="dry"
                   else observable_group(signals,density,np.asarray(rest),"simulation",free,
                                         spec.density_sd if item is None else None))
            value.update(scope="simulation",training_eligible=False,density_kg_m3=density)
            target=info["target"]
            outside=bool(target is not None and not .3<=target<=10000)
            if not table:
                result=value
                chart=plot(signals[0])
                if record is not None:
                    comparison=studies.compare(signals,record)
                if item is not None:
                    truth=dict(dynamic_cP=target,density_kg_m3=info["true_rho"],first_case_only=True)
                if a.budget and result.get("research_cP"):
                    budget=sensitivity(value,density,a.budget)
            table.append(dict(case=len(table)+1,suite=info["suite"],target_cP=target,
                              true_density=info["true_rho"],density=density,condition=info.get("condition"),
                              outside=outside,research_cP=value["research_cP"],research_cSt=value["research_cSt"],
                              low_cP=value["low_cP"],high_cP=value["high_cP"],mode=value["mode"],reason=value["reason"]))
    result.update(scope="simulation",training_eligible=False)
    return dict(schema="exhibition-sim-2",prediction=result,score=truth,chart=chart,config=a.model_dump(),
                setup_revision="rig38.windows.2",model=frozen.SNAPSHOT,
                alignment=distributions.fit(),legacy_alignment=alignment(),design_cP=LEVELS,condition=condition,
                cases=table,performance=studies.score(table) if table else None,comparison=comparison,sensitivity=budget,
                temperature_note="Virtual property series only. No oil temperature law inferred." if condition else
                                 "Temperature is context only. No physical temperature law assumed.")
