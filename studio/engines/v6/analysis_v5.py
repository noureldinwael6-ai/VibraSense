"""Quality-controlled normalized signal and water-informed inverse physics.
No fabricated absolute viscosity. All reported intervals are model compatibility, not confidence intervals.
Only NumPy required at runtime; original raw data never modified.
"""
from pathlib import Path
import json, math, csv, time
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
FIT=json.loads((ROOT/'model'/'water_fit.json').read_text())

def water_props(T):
    # Cheng water viscosity and Volk/Kahler density (density correlation near room temperature).
    return 1.790*math.exp((-1230-T)*T/(36100+360*T)),1000*(1-abs((T-3.98)/615)**1.71)

def scenarios():
    # Families conditional on the actual latest water trace. Reference release and geometry unknown.
    rng=np.random.default_rng(517);out=[]
    base=(FIT['gamma_per_s'],FIT['quadratic_norm'],FIT['friction_norm_per_s2'])
    rows=[(25,15,7,.5,25,*base,0.)]
    # Cross release/radius with nominal dynamic fit, plus joint sensitivity cases.
    for A in [12,20,30,40]:
        for r in [8,12,15,20]:rows.append((A,r,7,.5,25,*base,0.))
    for i in range(24):
        A,r,k,am,T= rng.uniform(12,40),rng.uniform(8,20),rng.uniform(6,7.8),rng.uniform(.25,.75),rng.uniform(20,30)
        rows.append((A,r,k,am,T,base[0]*rng.uniform(.55,1.8),base[1]*rng.uniform(.7,1.35),base[2]*rng.uniform(.45,1.5),rng.uniform(0,.8)))
    for i,(A,r,k,am,T,g,b,f,h) in enumerate(rows):
        A*=.001;r*=.001;V=4*np.pi*r**3/3;mu0,rho0=water_props(T);mu0*=.001
        mw=k/FIT['omega0_rad_s']**2;m0=mw-am*rho0*V
        if not .045<=m0<=.102:continue
        K=b*mw/A; wall=K/(.5*.44*rho0*np.pi*r*r)
        if not .25<=wall<=20:continue
        hist=h*6*np.pi*mu0*r*r*np.sqrt(rho0*FIT['omega0_rad_s']/(2*mu0));c0=max(.0003,g*mw-hist)
        out.append(dict(id=f'W{i:02d}',ref_stretch_mm=A*1000,radius_m=r,k=k,m0=m0,added=am,drag_factor=wall,c0=c0,fc=f*mw*A,history=h,ref_temp_C=T))
    return out
SCENARIOS=scenarios()

def simulate(mu_cp,rho,amplitude_mm,scenario_ids=None,seconds=15.,dtout=.02,steps_override=None):
    """Vectorized RK4, explicit Coulomb stopping, quasi-steady sphere drag, history sensitivity.
    Returns time, normalized displacement [case,time], properties for each case.
    """
    S=[s for s in SCENARIOS if scenario_ids is None or s['id'] in scenario_ids]
    if not S:raise ValueError('No compatible apparatus scenarios')
    mus=np.atleast_1d(mu_cp).astype(float);rhoarr=np.broadcast_to(np.asarray(rho,dtype=float),mus.shape)
    if not np.all(np.isfinite(mus)) or np.any(mus<=0) or np.any(mus>10000) or np.any(rhoarr<=0):raise ValueError('Simulation outside supported range')
    # case order: scenario-major, then fluid conditions.
    n=len(mus);p=lambda key:np.repeat([s[key] for s in S],n)
    mu=np.tile(mus,len(S))*.001;den=np.tile(rhoarr,len(S));A=float(amplitude_mm)*.001
    if not 0<A<=.1:raise ValueError('Stretch must be positive')
    r=p('radius_m');k=p('k');V=4*np.pi*r**3/3;m=p('m0')+p('added')*den*V
    wall=p('drag_factor');w2=k/m;hist=p('history')*6*np.pi*mu*r*r*np.sqrt(den*np.sqrt(w2)/(2*mu))
    gamma=(p('c0')+hist)/m;lin=wall*6*np.pi*mu*r/m;quad=wall*.5*.44*den*np.pi*r*r*A/m;recoef=2*r*den*A/mu;f=p('fc')/(m*A)
    # Conservative stability step at largest predicted velocity (~natural frequency), with independent convergence tests.
    vmax=1.3*np.sqrt(w2);Re=recoef*vmax
    stiff=np.max(gamma+np.maximum(lin*(1+.15*np.minimum(Re,1000)**.687),2*quad*vmax))
    sub=max(8,int(math.ceil(dtout*stiff/.9))) if steps_override is None else steps_override
    if sub>120:raise ValueError('Excessively stiff scenario')
    dt=dtout/sub;N=int(round(seconds/dtout))+1;u=np.ones(len(mu));v=np.zeros(len(mu));Y=np.empty((len(mu),N),dtype=np.float32);Y[:,0]=u
    def acc(x,y,sgn):
        rv=recoef*np.abs(y);drag=np.where(rv<=1000,lin*(1+.15*np.minimum(rv,1000)**.687)*y,quad*np.abs(y)*y)
        return -w2*x-gamma*y-drag-f*sgn
    for j in range(1,N):
        for _ in range(sub):
            sgn=np.where(abs(v)>1e-10,np.sign(v),-np.sign(u));stuck=(abs(v)<=1e-10)&(abs(w2*u)<=f)
            a1=acc(u,v,sgn);v2=v+.5*dt*a1;a2=acc(u+.5*dt*v,v2,sgn);v3=v+.5*dt*a2;a3=acc(u+.5*dt*v2,v3,sgn);v4=v+dt*a3;a4=acc(u+dt*v3,v4,sgn)
            un=u+dt*(v+2*v2+2*v3+v4)/6;vn=v+dt*(a1+2*a2+2*a3+a4)/6
            cross=(vn*sgn<0)&(abs(v)>1e-10)
            if np.any(cross):
                # Locate turning event within substep, then integrate remaining fraction.
                # Avoid the artificial half-cycle timing delay of dropping the remainder.
                frac=np.abs(v[cross])/(np.abs(v[cross])+np.abs(vn[cross])+1e-20)
                turn=u[cross]+.5*v[cross]*dt*frac;rem=dt*(1-frac)
                restoring=-w2[cross]*turn;ar=np.sign(restoring)*np.maximum(0,np.abs(restoring)-f[cross]);
                un[cross]=turn+.5*ar*rem*rem;vn[cross]=ar*rem
            u=np.where(stuck,u,un);v=np.where(stuck,0.,vn)
        Y[:,j]=u
    if not np.isfinite(Y).all() or np.max(abs(Y))>1.2:raise ValueError('Numerical trajectory failed stability check')
    return np.arange(N)*dtout,Y,[(s['id'],float(mu0),float(rho0)) for s in S for mu0,rho0 in zip(mus,rhoarr)]

def forward(u,l):
    if abs(l)<1e-8:return u
    return ((np.maximum(.13,1-l*u))**-3-1)/((1-l)**-3-1)

def smooth(s,w=7):
    # Savitzky-Golay quadratic, zero-phase; preserve raw and do not extrapolate endpoints.
    x=np.arange(-(w//2),w//2+1);h=np.linalg.pinv(np.column_stack([x**0,x,x*x]))[0];return np.convolve(np.pad(s,w//2,mode='edge'),h,mode='valid')

def peaks(t,y,noise):
    threshold=max(.018,6*noise);events=[]
    for sign in [1,-1]:
        a=sign*y;idx=np.where((a[1:-1]>=a[:-2])&(a[1:-1]>a[2:])&(a[1:-1]>threshold))[0]+1
        # Select strongest local extremum in a 0.24-second same-sign neighborhood.
        chosen=[]
        for j in sorted(idx,key=lambda j:a[j],reverse=True):
            if t[j]<.10 or any(abs(t[j]-t[k])<.24 for k in chosen):continue
            chosen.append(j)
        for j in chosen:
            if j<3 or j>=len(a)-3:continue
            # Must actually turn; suppress tiny noise extrema along a slope.
            l=np.searchsorted(t,t[j]-.065);r=np.searchsorted(t,t[j]+.065)
            if l>=j or r<=j or r>=len(a):continue
            if a[j]-min(a[l:j])<max(2*noise,.003) or a[j]-min(a[j:r])<max(2*noise,.003):continue
            events.append((float(t[j]),float(a[j]),sign))
    events.sort();p=[];d=[]
    for sign in [1,-1]:
        e=[x for x in events if x[2]==sign]
        for a,b in zip(e,e[1:]):
            T=b[0]-a[0]
            if .25<T<2.5:p.append(T);d.append(math.log(a[1]/b[1])/T)
    T=float(np.median(p)) if len(p)>=2 else None
    D=float(np.median(d)) if len(d)>=3 and np.median(d)>0 else None
    return T,D,events

def prepare(meta,rows,legacy=False):
    a=np.asarray(rows,dtype=float);warnings=[];fatal=[]
    if a.ndim!=2 or a.shape[1]!=7 or len(a)<100 or len(a)!=meta['count']:raise ValueError('Incomplete raw capture')
    t=a[:,1]*1e-6;B=a[:,2:5].copy();valid=a[:,6]==1;eq=np.array(meta['eq']);held=np.array(meta['held']);d=held-eq
    if not np.isfinite(a).all() or not np.array_equal(a[:,0],np.arange(len(a))) or np.any(np.diff(t)<=0):raise ValueError('Corrupt indices or timestamps')
    if meta['reason']!='COMPLETE' and not legacy:fatal.append(meta['reason'])
    if np.any((a[:,5].astype(int)&2)!=0) or np.any(a[:,6]==3) or np.any((B==-32768)|(B==32767)):fatal.append('Overflow flag, rejected sample or digital rail. Inspect original status.')
    if np.max(abs(B))>=18000:warnings.append('Above 18,000 count advisory; geometry may distort')
    dt=np.diff(t);rate=1/np.median(dt)
    if not 80<=rate<=120 or np.max(dt)>.055:fatal.append('Sample timing outside supported range')
    if np.sum(~valid)>.015*len(a):fatal.append('Too many missing/invalid samples')
    noise=np.maximum(3,np.asarray(meta['eq_sd'],dtype=float));w=d/noise**2;den=w@d
    if den<400 or np.linalg.norm(d)<250:fatal.append('Insufficient equilibrium-to-stretch signal')
    if fatal:return dict(fatal=fatal,warnings=warnings,sample_rate_hz=rate,raw_count=len(a)),None
    # Interpolate ONLY short missing stretches; flag any interpolation. Do not repair clips.
    if np.any(~valid):
        bad=np.flatnonzero(~valid)
        if np.any(np.diff(np.r_[-100,bad])==1) and any(len(g)>2 for g in np.split(bad,np.where(np.diff(bad)>1)[0]+1)):fatal.append('Consecutive sensor dropouts')
        if not valid[0] or not valid[-1]:fatal.append('Missing endpoint samples')
        if fatal:return dict(fatal=fatal,warnings=warnings,sample_rate_hz=rate,raw_count=len(a)),None
        for j in range(3):B[~valid,j]=np.interp(t[~valid],t[valid],B[valid,j]);
        warnings.append(f'{len(bad)} isolated missing readings interpolated for analysis only')
    # Isolated spike removal: large opposite jumps with near-neighbor agreement, not smooth real motion.
    repaired=0
    repair_indices={}
    for j in range(3):
        z=B[:,j];a1=z[1:-1]-z[:-2];a2=z[1:-1]-z[2:];scale=max(100.,12*noise[j]);mask=(a1*a2>0)&(abs(a1)>scale)&(abs(a2)>scale)&(abs(z[2:]-z[:-2])<.2*np.minimum(abs(a1),abs(a2)))
        idx=np.flatnonzero(mask)+1;z[idx]=(z[idx-1]+z[idx+1])/2;repaired+=len(idx)
        repair_indices['xyz'[j]]=idx.tolist()
    if np.max(np.linalg.norm(np.diff(B,axis=0),axis=1))>max(1500.,.45*np.linalg.norm(d)):fatal.append('Abrupt vector-field discontinuity: check sensor gap/orientation')
    if repaired>w.size*len(B)*.007:fatal.append('Excessive isolated discontinuities')
    if repaired:warnings.append(f'{repaired} isolated axis spikes repaired in derived signal only')
    projected=(B-eq)@w/den;sig_noise=1/math.sqrt(den);sm=smooth(projected)
    on=int(meta['onset']);
    if not 10<=on<len(t)-100:return dict(fatal=fatal+['Release not observed'],warnings=warnings,sample_rate_hz=rate,raw_count=len(t)),None
    # Verify pre-release samples against the measured stretch, excluding earliest small release motion.
    prev=sm[max(0,on-50):max(1,on-8)]
    if len(prev)<20 or abs(np.median(prev)-1)>.035 or np.std(prev)>.025:
        warnings.append('Held interval unstable; not a standard calibration capture')
        if not legacy:fatal.append('Held reference changed before release')
    # Threshold crossing precedes hardware confirmation by a few samples. Search only local onset vicinity.
    start=max(0,on-12);thr=max(.007,4*sig_noise);idx=on
    for k in range(start,min(on+1,len(sm)-3)):
        if np.all(sm[k:k+3]<1-thr):idx=k;break
    tt=t-t[idx];keep=tt>=0;tt=tt[keep];y=sm[keep];raw=projected[keep]
    if y[0]<.85 or y[0]>1.12:warnings.append('Release onset or stretch gain mismatch')
    # Orthogonal motion includes axis-dependent nonlinear transfer, not solely physical side motion.
    R=(B[keep]-eq-raw[:,None]*d)/noise;P=(raw[:,None]*d)/noise
    orth=float(np.sqrt(np.mean(np.sum(R**2,axis=1))/max(1e-12,np.mean(np.sum(P**2,axis=1)))))
    if orth>.18:warnings.append(f'XYZ path deviation {orth*100:.1f}%: orientation/nonlinear response')
    if orth>.4:fatal.append('Magnetic path is inconsistent with selected stretch direction')
    T,D,event=peaks(tt,y,sig_noise);E5=float(np.sum(.5*(y[1:][tt[1:]<=5]**2+y[:-1][tt[1:]<=5]**2)*np.diff(tt)[tt[1:]<=5])) if tt[-1]>=5 else None
    settle=np.flatnonzero(np.maximum.accumulate(np.abs(y)[::-1])[::-1]<max(.05,6*sig_noise));settle=float(tt[settle[0]]) if len(settle) and tt[-1]-tt[settle[0]]>=.5 else None
    res=dict(fatal=fatal,warnings=warnings,raw_count=len(a),sample_rate_hz=float(rate),max_gap_ms=float(dt.max()*1000),max_field=int(abs(a[:,2:5]).max()),repaired_axes=repaired,noise_normalized=sig_noise,orthogonal_ratio=orth,release_time_s=float(t[idx]),period_s=T,frequency_hz=1/T if T else None,magnetic_decay_index_per_s=D,E5_signal_s=E5,settle5pct_s=settle,turning_points=event,temperature_start_C=meta['temp_start'],temperature_end_C=meta['temp_end'])
    if tt[-1]<10:fatal.append('Insufficient post-release samples')
    res['repair_indices']=repair_indices
    return res,(tt,y)

# Compare early signed waveform (timing, magnitude, asymmetry) and time-window RMS envelopes.
# This avoids fitting phase to an arbitrary full 20-second alignment.
def compare(t,Y,observed):
    tt,y=observed;N=min(len(t),np.searchsorted(t,tt[-1]));t=t[:N];Y=Y[:,:N]
    early=t<=2.3;windows=[(0,.5),(.5,1),(1,2),(2,4),(4,6),(6,9),(9,12),(12,15)];best=np.full(len(Y),np.inf);best_q=np.zeros(len(Y));best_err=best.copy();best_env=best.copy()
    # Nuisance transfer curvature captures dipole-like gain/asymmetry, not arbitrary curve fitting.
    masks=[(t>=a)&(t<b) for a,b in windows];masks=[m for m in masks if m.sum()>=4]
    # Include small release timing offsets; the hardware detects movement, not the exact instant of release.
    traces=[np.interp(t+shift,tt,y,left=1,right=y[-1]) for shift in [-.06,-.04,-.02,0,.02,.04]]
    obsR=[[np.sqrt(np.mean(o[m]**2)) for m in masks] for o in traces]
    for q in [-.45,-.25,0,.12,.24,.35,.46,.56,.65]:
        F=forward(Y,q);earlyF=F[:,early];rms=[np.sqrt(np.mean(F[:,m]**2,axis=1)) for m in masks]
        for obs,ors in zip(traces,obsR):
            err=np.sqrt(np.mean((earlyF-obs[early])**2,axis=1));es=[np.log((r+.025)/(o+.025))**2 for r,o in zip(rms,ors)]
            env=np.sqrt(np.mean(es,axis=0));score=np.sqrt((err/.065)**2+(env/.28)**2);use=score<best;best[use]=score[use];best_q[use]=q;best_err[use]=err[use];best_env[use]=env[use]
    return best,best_q,best_err,best_env

def match(observed,rho,A,profile=None,known_mu=None,progress=lambda s:None):
    if not 700<=rho<=1500:raise ValueError('Density outside 700–1500 kg/m³ model support')
    if not 5<=A<=45:raise ValueError('Enter actual stretch 5–45 mm; do not assume 35 mm')
    mus=np.array([known_mu]) if known_mu is not None else np.geomspace(.3,10000,64)
    progress('Simulating water-informed apparatus scenarios...')
    t,Y,props=simulate(mus,rho,A)
    progress('Matching waveform and amplitude envelope...')
    score,q,e,env=compare(t,Y,observed);i=int(np.argmin(score));musarr=np.array([p[1] for p in props]);ids=np.array([p[0] for p in props]);good=(e<=.12)&(env<=.55)&(score<=score[i]+1.1)
    def describe(mask):
        j=np.flatnonzero(mask)
        if not len(j):return None
        ii=j[np.argmin(score[j])];return dict(candidate_cP=float(musarr[ii]),candidate_cSt=float(musarr[ii]*1000/rho),compatible_cP=[float(musarr[j].min()),float(musarr[j].max())],compatible_cSt=[float(musarr[j].min()*1000/rho),float(musarr[j].max()*1000/rho)],score=float(score[ii]),early_rmse=float(e[ii]),envelope_log_rmse=float(env[ii]),curvature=float(q[ii]),scenario=str(ids[ii]),case_count=int(len(j)),boundary=bool(musarr[j].min()<=.30001 or musarr[j].max()>=9999))
    unrestricted=describe(good);selected=good if not profile else good&np.isin(ids,profile);preferred=describe(selected)
    result=dict(status='MODEL_MISMATCH' if not unrestricted else 'PROFILE_MISMATCH' if not preferred else 'VIRTUAL_ESTIMATE',dynamic_viscosity_cP=None,kinematic_viscosity_cSt=None,unrestricted=unrestricted,preferred=preferred,closest_diagnostic_cP=float(musarr[i]),closest_diagnostic_score=float(score[i]),candidate_scenarios=len(props),profile_used=bool(profile),assumptions='Reduced-order water-informed drag, unknown reference amplitude, geometry, friction, temperature; compatible range is not a statistical uncertainty interval.')
    if preferred:
        lo,hi=preferred['compatible_cP'];result['ambiguous']=bool(hi/lo>1.5 or preferred['boundary'])
    if known_mu is not None:result['reference_scenario_ids']=sorted(set(ids[good].tolist()));result['known_water_cP']=float(known_mu)
    return result

def analyze(meta,rows,rho,temperature,profile=None,known_water=False,progress=lambda s:None):
    features,obs=prepare(meta,rows);out=dict(features=features,viscosity=None,density_kg_m3=rho,temperature_C=temperature)
    if features['fatal'] or obs is None:return out
    if temperature is None or not 0<=temperature<=100:features['warnings'].append('Measured temperature unavailable/outside supported range');return out
    if abs(meta['temp_start']-meta['temp_end'])>1 and meta['temp_start']>-100 and meta['temp_end']>-100:features['warnings'].append('Temperature changed during capture by >1 C')
    if rho is None or not 700<=rho<=1500:features['warnings'].append('Enter density 700–1500 kg/m³ for virtual matching');return out
    if not 5<=meta['stretch_mm']<=45:features['warnings'].append('Actual stretch mm not measured or outside 5–45 mm; no absolute viscosity candidate');return out
    if features['max_field']>=18000:features['warnings'].append('Virtual matching withheld until field stays below advisory threshold');return out
    out['viscosity']=match(obs,rho,meta['stretch_mm'],profile,progress=progress)
    if known_water and 15<=temperature<=30:
        mu,_=water_props(temperature);out['water_reference']=match(obs,rho,meta['stretch_mm'],known_mu=mu,progress=progress)
    return out
