"""VibraSense 6 ensemble inverse. Preserves VS5 acquisition protocol.
Compatibility ranges are deterministic sensitivity sets, NOT confidence intervals.
"""
import math, json, time
import numpy as np
from numba import njit, prange
from .analysis_v5 import FIT, water_props, forward, prepare as prepare5
from .physics6 import SCENARIOS, MODEL_VERSION, matrix, run_cases, simulate

MUS=np.geomspace(.3,10000,96)
SHIFTS=np.array([-.08,-.06,-.04,-.02,0,.02,.04,.06,.08])
CURVES=np.array([(0,q) for q in [-.65,-.5,-.35,-.2,-.1,0,.1,.2,.3,.35,.4,.45,.5,.55,.6,.7]]+[(1,q) for q in [-.2,-.1,.1,.2]],dtype=float)
WINDOWS=[(0,.5),(.5,1),(1,2),(2,4),(4,6),(6,9),(9,12),(12,15)]

def invalid(msg,count=0):return {'fatal':[str(msg)],'warnings':[],'raw_count':count},None

def prepare(meta,rows,legacy=False):
    try:
        a=np.asarray(rows,dtype=float)
        if not all(math.isfinite(float(meta[k])) for k in ['temp_start','temp_end','stretch_mm','onset','count']):return invalid('Nonfinite capture metadata',len(a))
        for k in ['eq','held','eq_sd','held_sd']:
            x=np.asarray(meta[k],dtype=float)
            if x.shape!=(3,) or not np.isfinite(x).all():return invalid('Invalid static reference '+k,len(a))
            if k.endswith('_sd') and (np.any(x<0) or (not legacy and np.max(x)>25.01)):return invalid('Static references too noisy: hold still and record again',len(a))
            if not k.endswith('_sd') and np.max(abs(x))>=18000 and not legacy:return invalid('Reference outside the validated domain of this model',len(a))
        if a.ndim!=2 or a.shape[1]!=7 or not np.isfinite(a).all() or np.any(a[:,2:5]!=np.rint(a[:,2:5])) or np.any((a[:,2:5]<-32768)|(a[:,2:5]>32767)):return invalid('Malformed raw readings',len(a))
        if np.any(~np.isin(a[:,6],[0,1,2,3])) or np.any(a[:,5]!=np.rint(a[:,5])) or np.any((a[:,5]<0)|(a[:,5]>255)):return invalid('Invalid sensor status',len(a))
        f,obs=prepare5(meta,rows,legacy=legacy)
    except (ValueError,KeyError,IndexError,TypeError,OverflowError) as e:return invalid('Malformed capture: '+str(e),len(rows))
    if f.get('fatal') or obs is None:return f,obs
    tt,y=obs;f['model_version']=MODEL_VERSION
    n=float(f['noise_normalized']);d=np.asarray(meta['held'])-np.asarray(meta['eq']);f['stretch_field_norm_counts']=float(np.linalg.norm(d));f['stretch_snr']=1/max(n,1e-12)
    # Require adequate physical motion, do not equate a stuck probe or disconnected sensor with viscosity.
    if n>.035:f['fatal'].append('Insufficient stretch SNR: increase signal without clipping')
    if float(np.min(y[:max(1,np.searchsorted(tt,8))]))>.85:f['fatal'].append('No substantial motion observed: stuck probe or missed release')
    if f['max_field']>=18000:f['warnings'].append('Strong field: inverse matching will be withheld')
    # Keep rest offset: can be physical stiction; never force a zero endpoint.
    f['late_offset_normalized']=float(np.median(y[tt>=max(0,tt[-1]-1)]))
    tail=y[tt>=max(0,tt[-1]-2)];tail_pp=float(np.quantile(tail,.95)-np.quantile(tail,.05));f['tail_robust_peak_to_peak']=tail_pp
    if abs(f['late_offset_normalized'])>.15:
        f['warnings'].append('Large late offset: stiction, ongoing relaxation or reference drift')
        if tail_pp<.05 and not legacy:f['fatal'].append('Stationary final field inconsistent with selected equilibrium')
    elif abs(f['late_offset_normalized'])>.035 and tail_pp<.06:f['warnings'].append('Final equilibrium differs from initial reference; possible friction or drift')
    # Re-excitation: a passive ringdown should not regain a large oscillatory envelope.
    # Wide windows avoid comparing extrema on opposite asymmetric magnetic swings.
    win=[]
    for start in np.arange(.4,tt[-1]-1.5,1.5):
        v=y[(tt>=start)&(tt<start+1.5)]
        if len(v)>20:win.append(float((np.quantile(v,.98)-np.quantile(v,.02))/2))
    growth=0.
    if len(win)>2:
        for j in range(2,len(win)):
            prior=min(win[:j]);growth=max(growth,win[j]-prior)
            if win[j]>1.7*prior and win[j]-prior>.065:
                if not legacy:f['fatal'].append('Oscillation grew again after decay: touch, secondary motion or external disturbance')
                else:f['warnings'].append('Possible re-excitation in legacy waveform')
                break
    f['late_envelope_growth_fraction']=growth
    if f['orthogonal_ratio']>.18:f['warnings'].append('Non-collinear magnetic response; 1-D model is conditional')
    return f,obs

@njit(cache=True,parallel=True)
def score_all(Y,obs,obs_rms,early,starts,ends,curves,noise):
    n=Y.shape[0];N=Y.shape[1];scores=np.full(n,np.inf);qs=np.zeros(n);law=np.zeros(n,np.int32);shift=np.zeros(n,np.int32);errs=np.full(n,np.inf);envs=np.full(n,np.inf)
    for i in prange(n):
        pred=np.empty(N,np.float64);rm=np.empty(len(starts),np.float64)
        ymin=np.min(Y[i]);ymax=np.max(Y[i]);
        for c in range(len(curves)):
            model=int(curves[c,0]);q=curves[c,1]
            # Never extrapolate a pole or nonmonotone magnetic path.
            if model==0 and min(1-q*ymin,1-q*ymax)<.14:continue
            if model==1 and min(1+q*(2*ymin-1),1+q*(2*ymax-1))<=.05:continue
            for k in range(N):
                x=Y[i,k]
                if model==1:pred[k]=x+q*x*(x-1)
                elif abs(q)<1e-9:pred[k]=x
                else:pred[k]=((1-q*x)**-3-1)/((1-q)**-3-1)
            for j in range(len(starts)):
                tot=0.
                for k in range(starts[j],ends[j]):tot+=pred[k]*pred[k]
                rm[j]=math.sqrt(tot/max(1,ends[j]-starts[j]))
            for s in range(obs.shape[0]):
                err=0.;env=0.
                for k in range(early):err+=(pred[k]-obs[s,k])**2
                err=math.sqrt(err/early)
                for j in range(len(rm)):env+=math.log((rm[j]+.025+noise)/(obs_rms[s,j]+.025+noise))**2
                env=math.sqrt(env/len(rm));sc=math.sqrt((err/(.065+noise))**2+(env/.28)**2)
                if sc<scores[i]:scores[i]=sc;qs[i]=q;law[i]=model;shift[i]=s;errs[i]=err;envs[i]=env
    return scores,qs,law,shift,errs,envs

def compare(t,Y,observed,noise=.002):
    tt,y=observed;tt=np.asarray(tt);y=np.asarray(y)
    if len(tt)<100 or not np.isfinite([tt,y]).all() or np.any(np.diff(tt)<=0):raise ValueError('Invalid observed waveform')
    n=min(len(t),int(np.searchsorted(t,tt[-1],side='right')));t=t[:n];Y=np.ascontiguousarray(Y[:,:n]);early=int(np.searchsorted(t,2.3,side='right'));windows=[(int(np.searchsorted(t,a)),int(np.searchsorted(t,b))) for a,b in WINDOWS];windows=[(a,b) for a,b in windows if b-a>=4];starts=np.array([a for a,b in windows]);ends=np.array([b for a,b in windows]);obs=np.array([np.interp(t+s,tt,y,left=1,right=y[-1]) for s in SHIFTS]);rm=np.array([[np.sqrt(np.mean(o[a:b]**2)) for a,b in windows] for o in obs]);return score_all(Y,obs,rm,early,starts,ends,CURVES,float(noise))

def score_record(observed,rho,A,known_mu=None,noise=.002,progress=lambda s:None):
    if not math.isfinite(rho) or not 700<=rho<=1500:raise ValueError('Density outside 700–1500 kg/m³ model support')
    if not math.isfinite(A) or not 5<=A<=45:raise ValueError('Actual stretch must be 5–45 mm')
    mus=MUS if known_mu is None else np.array([float(known_mu)])
    if np.any(mus<.3) or np.any(mus>10000):raise ValueError('Viscosity outside 0.3–10,000 cP')
    n=len(mus);ss=np.repeat(np.arange(len(SCENARIOS)),n);mu=np.tile(mus,len(SCENARIOS));p=matrix(SCENARIOS)[ss];d=np.full(len(mu),rho);a=np.full(len(mu),A)
    # Exact requested amplitude/density, not nearest catalog fluid. Scenario factors model measurement errors.
    progress(f'Physics: {len(mu):,} trajectories at your stretch and density...');t,Y,physical=run_cases(p,mu,d,a,seconds=15,dtout=.025)
    progress('Matching signed waveform, nonlinear field and decay envelope...');score,q,law,shift,e,env=compare(t,Y,observed,noise)
    absolute=np.isfinite(score)&(e<=.12+min(.025,2*noise))&(env<=.55)
    good=absolute&(score<=np.min(score)+1.25)
    return dict(mu=mu,ss=ss,score=score,q=q,law=law,shift=shift,e=e,env=env,absolute=absolute,good=good,physical=physical,rho=rho,A=A,known_mu=known_mu)

def apparatus_mask(apparatus):
    ok=np.ones(len(SCENARIOS),bool)
    if not apparatus:return ok
    for key,field,unit in [('k_N_m','k',1),('mass_g','m0',1000),('radius_mm','radius_m',1000)]:
        if apparatus.get(key) is None:continue
        v=float(apparatus[key]);tol=float(apparatus.get(key+'_tolerance',.15))
        if not math.isfinite(v) or v<=0 or not .05<=tol<=.5:raise ValueError('Invalid apparatus measurement or tolerance')
        # Scenarios are discrete; supplied tolerances are explicit user constraints.
        ok &= np.array([abs(s[field]*unit-v)<=tol*v for s in SCENARIOS])
    return ok

def bands(vals,known):
    vals=np.unique(vals)
    if known is not None:return [[float(vals[0]),float(vals[-1])]]
    ix=np.searchsorted(MUS,vals);groups=np.split(ix,np.where(np.diff(ix)>1)[0]+1);ans=[]
    for g in groups:
        a,b=int(g[0]),int(g[-1]);lo=MUS[0] if a==0 else math.sqrt(MUS[a-1]*MUS[a]);hi=MUS[-1] if b==len(MUS)-1 else math.sqrt(MUS[b]*MUS[b+1]);ans.append([float(lo),float(hi)])
    return ans

def profile_info(profile):
    ids=None;refscore=np.zeros(len(SCENARIOS));count=0
    if profile is not None:
        if isinstance(profile,dict):
            if profile.get('model_version')!=MODEL_VERSION:raise ValueError('Reference profile version mismatch')
            ids=profile.get('scenario_ids',[]);scores=profile.get('reference_rms_scores',{});count=int(profile.get('reference_count',0))
            if count<0 or not isinstance(scores,dict):raise ValueError('Invalid reference profile')
            for j,s in enumerate(SCENARIOS):
                if s['id'] in ids and count:
                    v=float(scores.get(s['id'],float('nan')))
                    if not math.isfinite(v) or v<0:raise ValueError('Invalid reference profile score')
                    refscore[j]=v
        else:ids=profile
        if not isinstance(ids,(list,tuple,set)) or not set(ids)<=set(s['id'] for s in SCENARIOS):raise ValueError('Invalid reference profile scenarios')
    mask=np.ones(len(SCENARIOS),bool) if ids is None else np.isin([s['id'] for s in SCENARIOS],list(ids))
    return mask,refscore,count

def select_mask(R,constraint):
    mask=R['absolute']&constraint[R['ss']]
    if mask.any():mask &= R['score']<=float(np.min(R['score'][mask]))+1.25
    return mask

def describe(R,mask,ranking=None):
    j=np.flatnonzero(mask)
    if not len(j):return None
    rank=R['score'] if ranking is None else ranking;ii=j[np.argmin(rank[j])];mu=R['mu'];ss=R['ss'];s=SCENARIOS[int(ss[ii])];rho=R['rho'];density=np.array([SCENARIOS[int(k)]['density_factor']*rho for k in ss[j]]);bb=bands(mu[j],R['known_mu']);lo,hi=bb[0][0],bb[-1][1];cp=float(mu[ii]);actualrho=rho*s['density_factor'];kin_factor_lo=1000/float(density.max());kin_factor_hi=1000/float(density.min())
    return dict(candidate_cP=cp,candidate_cSt=cp*1000/actualrho,compatible_cP=[lo,hi],compatible_cSt=[lo*kin_factor_lo,hi*kin_factor_hi],compatible_bands_cP=bb,score=float(R['score'][ii]),ranking_score=float(rank[ii]),early_rmse=float(R['e'][ii]),envelope_log_rmse=float(R['env'][ii]),curvature=float(R['q'][ii]),magnetic_model='normalized quadratic' if R['law'][ii] else 'dipole-like',release_offset_s=float(SHIFTS[R['shift'][ii]]),scenario=s['id'],scenario_parameters=s,case_count=int(len(j)),scenario_count=len(np.unique(ss[j])),boundary=bool(lo<=.300001 or hi>=9999),conditional_peak_speed_m_s=float(R['physical'][ii,0]),conditional_peak_Re=float(R['physical'][ii,1]),conditional_effective_mass_kg=float(R['physical'][ii,2]),speed_range_m_s=[float(R['physical'][j,0].min()),float(R['physical'][j,0].max())])

def match(observed,rho,A,profile=None,known_mu=None,progress=lambda s:None,apparatus=None,noise=.002):
    R=score_record(observed,rho,A,known_mu,noise,progress);u=describe(R,R['good']);pm,refscore,refcount=profile_info(profile);constraint=apparatus_mask(apparatus)&pm
    mask=select_mask(R,constraint)
    # Retain full compatibility set. Prior reference residuals only rank candidates within it.
    # Equal-scale deterministic penalty, NOT a Bayesian probability or confidence model.
    rank=np.sqrt(R['score']**2+.5*refscore[R['ss']]**2) if refcount else R['score']
    p=describe(R,mask,rank);i=int(np.argmin(R['score']));status='MODEL_MISMATCH' if not u else 'PROFILE_OR_GEOMETRY_MISMATCH' if not p else 'VIRTUAL_ESTIMATE'
    out=dict(status=status,model_version=MODEL_VERSION,dynamic_viscosity_cP=None,kinematic_viscosity_cSt=None,calibrated=False,preferred=p,unrestricted=u,closest_diagnostic_cP=float(R['mu'][i]),closest_diagnostic_score=float(R['score'][i]),candidate_scenarios=len(R['mu']),apparatus_count=len(SCENARIOS),profile_used=profile is not None,reference_count=refcount,reference_ranking_used=bool(refcount),apparatus_constraints=apparatus,assumptions='Water-informed reduced-order Newtonian sphere/assembly ensemble; assumed parameter bounds and compatibility thresholds, not probability or confidence. Unknown liquids require independently measured density, actual stretch and temperature; no liquid identity prior.')
    if p:
        best_s=p['scenario_parameters'];p['conditional_oscillatory_alpha']=float(best_s['radius_m']*math.sqrt((rho*best_s['density_factor'])*math.sqrt(best_s['k']/p['conditional_effective_mass_kg'])/(p['candidate_cP']*.001)));p['conditional_KC']=float(math.pi*(A*.001*best_s['stretch_factor'])/best_s['radius_m']);p['flow_regime_note']='High peak Re; inertia/drag coefficient may dominate over viscosity' if p['conditional_peak_Re']>1000 else 'Finite-Re drag; creeping-flow inversion alone is not justified' if p['conditional_peak_Re']>.1 else 'Low peak Re; viscous drag model more applicable subject to wall/history effects'
        lo,hi=p['compatible_cP'];out['constraint_fit_degradation']=float(p['score']-R['score'][i]);out['ambiguous']=bool(hi/lo>1.5 or p['boundary'] or len(p['compatible_bands_cP'])>1)
    if known_mu is not None:
        out['reference_scenario_ids']=sorted(set(SCENARIOS[int(i)]['id'] for i in R['ss'][mask]));out['known_water_cP']=float(known_mu);out['known_reference_cP']=float(known_mu)
        out['reference_scenario_scores']={SCENARIOS[int(R['ss'][j])]['id']:float(R['score'][j]) for j in np.flatnonzero(mask)}
    return out

def analyze(meta,rows,rho,temperature,profile=None,known_water=False,progress=lambda s:None,apparatus=None,known_reference_cP=None):
    f,obs=prepare(meta,rows);out=dict(features=f,viscosity=None,density_kg_m3=rho,temperature_C=temperature,model_version=MODEL_VERSION)
    if f['fatal'] or obs is None:return out
    if temperature is None or not math.isfinite(temperature) or not 0<=temperature<=100:f['warnings'].append('Measured temperature unavailable/outside 0–100 C');return out
    t1,t2=meta['temp_start'],meta['temp_end']
    if -55<=t1<=125 and -55<=t2<=125 and abs(t1-t2)>1:f['warnings'].append('Temperature changed >1 C during capture; matching withheld');return out
    if rho is None or not math.isfinite(rho) or not 700<=rho<=1500:f['warnings'].append('Measure density 700–1500 kg/m³');return out
    if not 5<=meta['stretch_mm']<=45:f['warnings'].append('Actual stretch not measured or outside 5–45 mm');return out
    if f['max_field']>=18000:f['warnings'].append('Matching withheld: increase gap or decrease stretch');return out
    out['viscosity']=match(obs,rho,meta['stretch_mm'],profile,progress=progress,apparatus=apparatus,noise=f['noise_normalized'])
    if known_water and 15<=temperature<=30:known_reference_cP=water_props(temperature)[0]
    elif known_water:f['warnings'].append('Automatic water reference requires 15–30 C')
    if known_reference_cP is not None:
        if f['orthogonal_ratio']>.18 or abs(f['late_offset_normalized'])>.07:
            f['warnings'].append('Reference learning withheld: magnetic path or equilibrium inconsistent')
        else:out['water_reference']=match(obs,rho,meta['stretch_mm'],profile=profile,known_mu=known_reference_cP,progress=progress,apparatus=apparatus,noise=f['noise_normalized'])
    return out
