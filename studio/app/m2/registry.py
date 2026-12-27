"""Typed comparison of descriptive signal analysis and conditional research models."""
from dataclasses import asdict,dataclass,field
from time import perf_counter
from typing import Callable
import math
import numpy as np
from engines.mathlab import methods,surrogate
from ..v6_requirements import inverse_limits
from .capture import Capture
from .inverse import Context,MU,profile_loss,require

MODES=('quick','full','research')


def clean(v):
    if isinstance(v,np.ndarray):
        return clean(v.tolist())
    if isinstance(v,np.generic):
        return clean(v.item())
    if isinstance(v,(tuple,list)):
        return [clean(item) for item in v]
    if isinstance(v,dict):
        return {str(k):clean(item) for k,item in v.items()}
    if isinstance(v,float) and not math.isfinite(v):
        return None
    return v


@dataclass(frozen=True)
class Estimator:
    name:str
    mode:str
    prerequisites:str
    run:Callable[[Context],dict]
    version:str='M2.1'


@dataclass
class Result:
    name:str
    version:str
    prerequisites:str
    origin:str
    status:str='unavailable'
    runtime_ms:float=0
    flags:list=field(default_factory=list)
    diagnostics:dict=field(default_factory=dict)
    candidate_cP:float|None=None
    conditional_cSt:float|None=None
    range_cP:list|None=None
    bands_cP:list|None=None
    withhold:bool=True
    weight:float=0.


def baseline(ctx):
    s=ctx.signal
    require('baseline' in s,'A usable release and both static references are required.')
    return dict(**s['baseline'],**s['features'],e5_s=s['e5_s'],snr=s['snr'])


def final(ctx):
    require(ctx.signal['final4'],'A valid archived time base is required.')
    return ctx.signal['final4']


def conditional(ctx,fixed):
    if fixed and 'negative' in ctx.m:
        value=ctx.fixed_grid()
        return dict(**value,fit=ctx.mechanical[1],profile=ctx.mechanical[0],comparison='displacement grid')
    raw,adjusted,fit=ctx.conditional_scores
    return dict(**profile_loss(MU,raw if fixed else adjusted),fit=fit,profile=ctx.mechanical[0])


def expanded(ctx,fixed):
    b,raw,adjusted=ctx.expanded
    return profile_loss(b['mu'],(raw if fixed else adjusted)[0])


def features(ctx):
    w=ctx.wave
    qa=np.array([w.qa]) if np.isfinite(w.qa) else None
    data=methods.features(w.y[None],qa)
    return dict(descriptors={key:v[0] for key,v in data.items()},
                positive_persistence=methods.persistence(-w.y),negative_persistence=methods.persistence(w.y),
                units='Normalized magnetic descriptors. Rates and modes are transient diagnostics.')


def prior(ctx,i):
    w=ctx.fluid()
    if not hasattr(ctx,'predictions'):
        x=surrogate.design(w.y[None],np.array([ctx.rho]),np.array([ctx.mm]))
        ctx.predictions=surrogate.predict(x,surrogate.weights())[0]
    estimate=ctx.predictions[i]
    require(.35<=estimate<=15000,'Synthetic prediction outside the training grid.')
    return dict(candidate_cP=estimate,training='Synthetic profiles only. Large held-out errors. Zero weight.')


def v6(ctx):
    w=ctx.fluid()
    require(w.t[-1]>=15,'V6 requires 15 observed seconds.')
    if ctx.c.origin=='physical':
        reasons=inverse_limits(ctx.m,ctx.m.get('kind'),ctx.rho,ctx.c.temperature,float(w.t[-1]))
        require(not reasons,' '.join(reasons))
    from engines.v6 import analysis
    result=analysis.match((w.t,ctx.signal['noise_projection'][ctx.signal['onset_index']:]),ctx.rho,ctx.mm)
    best=result['preferred']
    require(best,'V6 has no compatible scenario.')
    return dict(candidate_cP=best['candidate_cP'],range_cP=best['compatible_cP'],
                bands_cP=best['compatible_bands_cP'],boundary=best['boundary'],model=result)


def mechanics(ctx,stokes=False):
    w=ctx.fluid()
    p,_=ctx.mechanical
    require(ctx.supplied.get('linear_position_verified') is True and ctx.supplied.get('position_evidence')
            and not ctx.example,'Independent evidence of displacement proportionality is required.')
    fit=ctx.signal['baseline']['best']
    require(fit['regime']=='under' and fit['rms']<.025 and fit['converged'],'Linear oscillatory fit required.')
    require(not p['coulomb_N'] and not p['cubic_Nm3'],'Nonlinear restoring or dry friction terms present.')
    extrema=np.array(ctx.signal['features']['extrema'])
    require(len(extrema)>=6,'Three same-phase turns required.')
    positives=extrema[extrema[:,1]>.03]
    require(len(positives)>=3,'Insufficient positive extrema.')
    decrements=np.log(positives[:-1,1]/positives[1:,1])
    rate=np.median(decrements/np.diff(positives[:,0]))
    require(rate>0 and abs(rate-fit['field_rate_per_s'])<.12*rate,'Envelope and time fit disagree.')
    radius=p['radius_m']
    mass=p['mass_kg']+p['added_scale']*ctx.rho*2*np.pi*radius**3/3
    require(abs(fit['omega_rad_s']**2*mass/p['k_Nm']-1)<.1,'Stiffness and mass conflict with timing.')
    result=dict(decrements=decrements,beta_per_s=rate,zeta=rate/fit['omega_rad_s'],c_Nsm=2*mass*rate)
    if stokes:
        require(ctx.supplied.get('dry_reference_id') and radius/p['vessel_radius_m']<.02 and not p['rod_length_m']
                and not p['history_scale'] and p['end_wall_factor']==1,'Requires isolated sphere, dry baseline and negligible confinement and memory.')
        mu=(2*mass*rate-p['c0_Nsm'])/(6*np.pi*radius)
        peak=ctx.mm*.001*fit['omega_rad_s']
        require(mu>0 and 2*radius*peak*ctx.rho/mu<.1 and radius*np.sqrt(fit['omega_rad_s']*ctx.rho/mu)<.1,
                'Stokes limit fails Reynolds or unsteady-flow gate.')
        result.update(candidate_cP=mu*1000)
    return result


REGISTRY=(
    Estimator('FINAL 4.0 magnetic','quick','Valid timestamps',final,'VF Python M2.1'),
    Estimator('Linear field response','quick','Rest, hold and observed motion',baseline),
    Estimator('Linear envelope','full','Verified proportional position and linear dynamics',mechanics),
    Estimator('Stokes limit','full','Dry loss and creeping, quasi-steady flow',lambda c:mechanics(c,True)),
    Estimator('Fractional weak form','full','Three anchors and calibrated geometry',lambda c:c.inverse(1)),
    Estimator('Direct energy','full','Three anchors and calibrated geometry',lambda c:c.inverse(2)),
    Estimator('Fixed forward','full','Calibrated profile or independent standards',lambda c:conditional(c,True)),
    Estimator('Conditional projection','full','Calibrated profile or independent standards',lambda c:conditional(c,False)),
    Estimator('Water-informed bank','full','Twin grid support',lambda c:c.water()),
    Estimator('Expanded waveform','full','Core grid support',lambda c:expanded(c,True)),
    Estimator('Variable projection','full','Core grid support',lambda c:expanded(c,False)),
    Estimator('Heuristic Bayesian','full','Core grid support',lambda c:c.bayes()),
    Estimator('Reference weighting','full','Three independent known liquids',lambda c:c.bayes(True)),
    Estimator('No-history ablation','research','Comparison only',lambda c:c.inverse(0)),
    Estimator('Classical, H0 and dynamics','research','Eight seconds and usable anchors',features),
    Estimator('kNN prior','research','Synthetic training domain',lambda c:prior(c,0)),
    Estimator('GP prior','research','Synthetic training domain',lambda c:prior(c,1)),
    Estimator('Drag-regularized neural prior','research','Synthetic training domain',lambda c:prior(c,2)),
    Estimator('V6 adaptive','research','15 s and V6 domain',v6,'V6.0'),
)


def compare(c:Capture,mode='quick',profile=None,refs=(),progress=lambda name:None):
    require(mode in MODES,'Choose quick, full or research.')
    start=perf_counter()
    ctx=Context(c,profile,refs)
    signal=ctx.signal
    rows=[]
    for method in REGISTRY:
        if MODES.index(method.mode)>MODES.index(mode):
            continue
        progress(method.name)
        tic=perf_counter()
        row=Result(method.name,method.version,method.prerequisites,c.origin)
        try:
            details=dict(method.run(ctx))
            row.candidate_cP=details.pop('candidate_cP',None)
            row.range_cP=details.pop('range_cP',None)
            row.bands_cP=details.pop('bands_cP',None)
            row.diagnostics=details
            row.status='diagnostic'
            if row.candidate_cP is not None:
                require(math.isfinite(row.candidate_cP) and row.candidate_cP>0,'Invalid model output.')
                row.status='research only'
                row.conditional_cSt=row.candidate_cP*1000/ctx.rho
                if details.get('boundary'):
                    row.flags.append('SEARCH_BOUNDARY')
                if row.range_cP and row.range_cP[1]/row.range_cP[0]>1.5:
                    row.flags.append('AMBIGUOUS')
                if len(row.bands_cP or [])>1:
                    row.flags.append('DISCONNECTED')
                if details.get('energy_peak_ratio',1)>1.15:
                    row.flags.append('PASSIVE_ENERGY_CHECK')
                if details.get('minimum',0)>.06**2 and details.get('tolerance') in (.02**2,.04**2):
                    row.flags.append('MODEL_MISMATCH')
            elif method.run==final:
                row.flags.extend(details['quality_flags'])
        except (ValueError,FileNotFoundError) as exc:
            row.flags.append(str(exc))
            row.candidate_cP=None
        except Exception as exc:
            row.status='error'
            row.flags.append(f'{type(exc).__name__} · {exc}')
        row.runtime_ms=(perf_counter()-tic)*1000
        rows.append(row)
    vals=[r.candidate_cP for r in rows if r.candidate_cP]
    reasons=list(signal['flags'])
    if vals and max(vals)/min(vals)>2:
        reasons.append('MODEL_DISAGREEMENT')
    if ctx.example:
        reasons.extend(['SYNTHETIC_AUDIT_ONLY','ARCHIVED_CLI_STROKE_UNIT_MISMATCH'])
    if any('SEARCH_BOUNDARY' in r.flags or 'AMBIGUOUS' in r.flags for r in rows):
        reasons.append('BROAD_OR_BOUNDARY_SOLUTION')
    reasons.append('NO_INDEPENDENT_PHYSICAL_VALIDATION')
    return clean(dict(version='M2.1',mode=mode,source=c.origin,name=c.name,sha256=c.digest,raw_sha256=c.raw_sha256,
                      evidence='synthetic' if c.origin in ('demo','synthetic') else 'derived from recorded counts',
                      raw_ticks=c.ticks,columns=['sequence','t_us','bx','by','bz','status','valid'],
                      status='WITHHOLD_PHYSICAL_RESULT',physical_cP=None,reasons=reasons,processing=signal,
                      supplied_profile=profile,reference_hashes=[r.digest for r,_ in refs],
                      meta=c.meta,density_kgm3=c.density,temperature_C=c.temperature,
                      rows=[asdict(row) for row in rows],runtime_ms=(perf_counter()-start)*1000))
