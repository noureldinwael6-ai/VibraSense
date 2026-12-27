"""M2.1 signal diagnostics. Never edit the recorded samples or M1 disposition."""
import numpy as np
from scipy.ndimage import median_filter
from scipy.optimize import least_squares
from scipy.integrate import trapezoid
from scipy.signal import correlate,find_peaks,periodogram,savgol_filter,savgol_coeffs

from engines.v4 import final4
from ..acquisition import timing

PARAMS=dict(version='M2.1',sg_order=3,sg_window=9,spike_mad=9,max_run=2,
            max_gap_s=.055,max_missing=.015,min_snr=20,rest_window_s=.5,
            min_hold_s=.25,drift_correction=False,notch=False)
EPS=1e-12


def mad(x,axis=0):
    return 1.4826*np.median(abs(x-np.median(x,axis=axis)),axis=axis)


def shape(t,omega,beta):
    # Unit initial displacement and zero initial speed, numerically stable near a double root.
    d=omega**2-beta**2
    if abs(d)<1e-8:
        return np.exp(-beta*t)*(1+beta*t)
    if d>0:
        w=np.sqrt(d)
        return np.exp(-beta*t)*(np.cos(w*t)+beta*t*np.sinc(w*t/np.pi))
    h=np.sqrt(-d)
    return np.exp((-beta+h)*t)*(1-(beta-h)*np.expm1(-2*h*t)/(2*h))


def fit_baseline(t,y,freq):
    """Robust fits on the full observed post-release interval, with no fitted offset."""
    models=[]
    for mode,guess in [('under',[2*np.pi*(freq or 1.3),.35]),('critical',[1.]),('over',[.3,4.])]:
        def unpack(x):
            if mode=='critical':
                return x[0],x[0]
            if mode=='under':
                return np.hypot(*x),x[1]
            return np.sqrt(x[0]*(x[0]+x[1])),x[0]+x[1]/2
        solve=least_squares(lambda x:shape(t,*unpack(x))-y,np.clip(guess,.001,80),
                            bounds=(.0001,100.),loss='soft_l1',f_scale=.02,max_nfev=85)
        omega,rate=unpack(solve.x)
        models.append(dict(regime=mode,omega_rad_s=omega,field_rate_per_s=rate,
                           rms=np.sqrt(np.mean(solve.fun**2)),mad=mad(solve.fun),
                           robust_cost=solve.cost,converged=solve.success))
    best=min(models,key=lambda r:r['robust_cost'])
    critical=models[1]
    if critical['robust_cost']<=best['robust_cost']*1.01+1e-7:
        best=critical
    return dict(best=best,models=models)


def spectral_input(elapsed_s, projection):
    """M2.1 comparison grid for one continuous, zero-based magnetic interval."""
    grid=np.linspace(0,elapsed_s[-1],len(projection))
    pre=np.interp(grid,elapsed_s,projection)
    smooth=savgol_filter(pre,PARAMS['sg_window'],PARAMS['sg_order'])
    return grid,pre,smooth


def spectral(t,y):
    dt=t[1]-t[0]
    p=find_peaks(y,prominence=.018,distance=max(1,int(.16/dt)))[0]
    q=find_peaks(-y,prominence=.018,distance=max(1,int(.16/dt)))[0]
    intervals=np.r_[np.diff(t[p]),np.diff(t[q])]
    turns=np.sort(np.r_[p,q])
    up=np.flatnonzero((y[1:]>0)&(y[:-1]<=0))
    up=t[up]-dt*y[up]/(y[up+1]-y[up])
    ac=correlate(y-y.mean(),y-y.mean(),mode='full',method='fft')[len(y)-1:]
    peaks=find_peaks(ac,height=.04*ac[0])[0]
    f,P=periodogram(y,fs=1/dt,nfft=max(8192,len(y)))
    multi=len(intervals)>=2 and len(up)>=2
    return dict(extrema_hz=1/np.median(intervals) if multi else None,
                crossing_hz=1/np.median(np.diff(up)) if multi else None,
                autocorrelation_hz=1/t[peaks[0]] if multi and len(peaks) else None,
                spectrum_hz=f[np.argmax(P)] if multi else None,
                extrema=np.c_[t[turns],y[turns]].tolist())


def effects(t,x,y,freq):
    out=dict(rms_change=np.sqrt(np.mean((x-y)**2)),peak_change=np.max(abs(y))-np.max(abs(x)))
    if not freq:
        return out
    dt=t[1]-t[0]
    gain=savgol_coeffs(9,3)@np.exp(-2j*np.pi*freq*dt*np.arange(-4,5))
    def slope(z):
        peaks=find_peaks(abs(z),prominence=.02,distance=max(1,int(.28/(freq*dt))))[0]
        peaks=peaks[abs(z[peaks])>.035]
        return -np.polyfit(t[peaks],np.log(abs(z[peaks])),1)[0] if len(peaks)>3 else None
    before,after=slope(x),slope(y)
    out.update(gain=abs(gain),phase_rad=np.angle(gain),before_per_s=before,after_per_s=after,
               decay_change_per_s=after-before if before is not None and after is not None else None)
    return out


def process(c):
    m=c.meta
    raw=np.array(c.ticks)
    t=(raw[:,1]-raw[0,1])/1e6
    b=raw[:,2:5].astype(float)
    valid=(raw[:,6]==1)&((raw[:,5]&2)==0)&~np.any((b==-32768)|(b==32767),axis=1)
    if c.origin!='recorded export':
        valid&=(raw[:,5]&1)!=0
    faults=[]
    notes=[]
    out=dict(parameters=PARAMS,flags=faults,notes=notes,valid=valid,raw_time_s=t,xyz_counts=b,
             timing=timing(c.ticks) if c.origin!='recorded export' else {'fresh_hz':None},
             final4=None,features={},e5_s=None,hold=False,tail=False)
    if c.reason:
        faults.append('SOURCE_RESTRICTION')
        notes.append(c.reason)
    if c.origin=='recorded export':
        notes.append('Historical export. Sensor freshness cannot be inferred from this status column.')
    if c.origin=='demo':
        notes.append('Simulated practice. No measured density or probe validation.')
    if m.get('reason','COMPLETE')!='COMPLETE' or m.get('operator_cancelled') or m.get('unbound'):
        faults.append('INCOMPLETE_OR_UNBOUND')
    if np.any(raw[:,6]==3) or np.any(raw[:,5]&2) or np.any((b==-32768)|(b==32767)):
        faults.append('OVERFLOW_OR_CLIP')
    elif np.max(abs(b))>=18000:
        faults.append('FIELD_RANGE')
        notes.append('Strong field outside the historical model envelope. Clipping is not established by magnitude.')
    if len(t)<100 or not np.array_equal(raw[:,0],np.arange(len(t))) or np.any(np.diff(t)<=0):
        faults.append('INVALID_SEQUENCE_OR_TIME')
        return out
    if np.min(np.diff(t))<.0005 or not 80<=1/np.median(np.diff(t))<=120:
        faults.append('TICK_RATE')
    if np.max(np.diff(t))>PARAMS['max_gap_s']+EPS:
        faults.append('TIMESTAMP_GAP')
    if m.get('protocol') in ('VS5-MOTION1','VS5-RAW1-HOLD'):
        notes.append('Continuous capture. Any rest, hold and departure values are host estimates.')
        if not m.get('inferred_references'):
            faults.append('MISSING_ANCHORS')
            return out
    refs=np.array([m.get('eq',[]),m.get('held',[])],dtype=object)
    if len(t)>=100:
        frame=[(int(r[1]//1000),*r[2:6]) for r in c.ticks[:1700]]
        diag=final4.analyze(frame,m.get('eq'))
        out['final4']={k:diag.get(k) for k in ('flags','model','quality_flags','period_s','frequency_hz',
            'observed_decay_index_per_s','relative_linear_loss_per_s','confirmed_turns','local_amplitudes')}
        out['final4']['ticks']=len(frame)
        if diag['flags']&2:
            faults.append('FINAL4_FIELD_FAULT')
    if refs.shape!=(2,3):
        faults.append('MISSING_ANCHORS')
        return out
    eq,held=refs.astype(float)
    d=held-eq
    chord=np.linalg.norm(d)
    if np.max(abs(np.array([eq,held])))>=18000:
        if 'FIELD_RANGE' not in faults:faults.append('FIELD_RANGE')
        return out
    if chord<250:
        faults.append('INVALID_ANCHORS')
        return out
    bad=np.flatnonzero(~valid)
    if len(bad) and (len(bad)>.015*len(b) or not valid[0] or not valid[-1] or
            any(len(g)>2 for g in np.split(bad,np.flatnonzero(np.diff(bad)>1)+1)) or
            np.max(np.diff(t[valid]))>.055+EPS):
        faults.append('DATA_GAPS')
        return out
    if c.origin!='recorded export' and not 80<=(out['timing']['fresh_hz'] or 0)<=120:
        faults.append('FRESH_RATE')
    if 'TIMESTAMP_GAP' in faults or 'TICK_RATE' in faults or 'OVERFLOW_OR_CLIP' in faults:
        return out
    cleaned=b.copy()
    # Masked rows may only be bridged inside two good endpoints. Preserve XYZ and validity above.
    for j in range(3):
        cleaned[bad,j]=np.interp(t[bad],t[valid],b[valid,j])
    diff=np.diff(cleaned,axis=0)
    residual=cleaned-median_filter(cleaned,size=(7,1),mode='nearest')
    jump=np.abs(residual)>np.maximum(9*mad(residual),max(75,.05*chord))
    opposite=(diff[1:]*diff[:-1]<0)&(np.abs(diff[1:]+diff[:-1])<.35*np.abs(diff[1:]-diff[:-1]))
    spike=np.zeros_like(jump)
    spike[1:-1]=jump[1:-1]&opposite&(valid[1:-1]&valid[:-2]&valid[2:])[:,None]
    if np.any(spike[1:]&spike[:-1]) or np.count_nonzero(spike)>.007*spike.size:
        faults.append('EXCESS_SPIKES')
        return out
    for i,j in zip(*np.where(spike)):
        cleaned[i,j]=np.interp(t[i],t[[i-1,i+1]],b[[i-1,i+1],j])
    out.update(interpolated=~valid,spike_axes=spike,cleaned_xyz=cleaned)
    if np.max(np.linalg.norm(np.diff(cleaned,axis=0),axis=1))>.23*chord:
        faults.append('SUSTAINED_STEP')
    plain=(cleaned-eq)@d/chord**2
    aligned=m.get('release_aligned',False) and c.origin=='synthetic'
    cue=m.get('onset')
    if m.get('protocol') in ('VS5-MOTION1','VS5-RAW1-HOLD') and m.get('inferred_references'):
        idx=cue
    elif aligned:
        idx=0
        notes.append('Synthetic release-aligned input without observed hold.')
    elif type(cue) is int and 25<=cue<len(t)-20:
        idx=cue
        for k in range(max(1,cue-16),cue+1):
            if np.all(plain[k:k+3]<.988):
                idx=k
                break
    else:
        faults.append('NO_RELEASE_CUE')
        return out
    hold=(t>=t[idx]-.55)&(t<t[idx]-.06)&valid&~spike.any(1)
    rest=(t>=t[-1]-.5)&valid&~spike.any(1)
    if len(t)-idx<50 or rest.sum()<20:
        faults.append('SHORT')
        return out
    def stats(mask):
        x=cleaned[mask]
        return dict(median=np.median(x,axis=0),mad=mad(x),n=len(x))
    out.update(onset_index=idx,cue_index=cue,onset_source='synthetic release alignment' if aligned else
               'hardware motion onset and local plateau departure',rest_candidate=stats(rest))
    if m.get('protocol') in ('VS5-MOTION1','VS5-RAW1-HOLD'):
        out['onset_source']='Host estimate from the continuous recording'
    scale=np.maximum(np.asarray(m.get('eq_sd',[5]*3),float),1.)
    cov=np.diag(scale**2)
    if not aligned:
        if hold.sum()<20 or np.ptp(t[hold])<.25:
            faults.append('NO_HOLD')
        else:
            hs=out['held']=stats(hold)
            stable=(np.linalg.norm(hs['median']-held)<.035*chord and mad(plain[hold])<.018)
            if not stable:
                faults.append('INCONSISTENT_HOLD')
            out['hold']=stable
            delta=cleaned[hold]-hs['median']
            limit=4*np.maximum(hs['mad'],1)
            cov=.5*(cov+np.cov(np.clip(delta,-limit,limit).T))
    cov=.92*cov+.08*np.trace(cov)/3*np.eye(3)+np.eye(3)
    w=np.linalg.solve(cov,d)
    snr=np.sqrt(d@w)
    w/=w@d
    projected=(cleaned-eq)@w
    if snr<20:
        faults.append('LOW_SNR')
    if m.get('negative') is not None:
        neg=np.array(m['negative'])-eq
        if np.max(abs(np.array(m['negative'])))>=18000 and 'FIELD_RANGE' not in faults:
            faults.append('FIELD_RANGE')
        if np.dot(neg,d)>=0 or np.linalg.norm(neg)<250:
            faults.append('NEGATIVE_ANCHOR')
        if not aligned and abs(m.get('negative_mm',0)+m['stretch_mm'])>.001:
            faults.append('UNEQUAL_STROKES')
    prior=m.get('references',{}).get('eq')
    if prior and np.linalg.norm(np.array(prior[:3])-eq)>max(6*np.linalg.norm(scale),.025*chord):
        faults.append('REPEATED_REST_MISMATCH')
    p=projected[idx:]
    signal=cleaned[idx:]-eq
    residual=signal-plain[idx:,None]*d
    orth=np.sqrt(np.mean(np.sum(residual**2,axis=1)))/chord
    axis_error=np.sqrt(np.mean(residual**2,axis=0))/chord
    eigen=np.linalg.eigvalsh(np.cov(signal.T))
    ratio=eigen[-1]/max(EPS,sum(eigen))
    if orth>.035 or np.max(np.linalg.norm(residual,axis=1))>.15*chord or np.sqrt(np.mean((p-plain[idx:])**2))>.045:
        faults.append('CROSS_AXIS')
    if np.max(abs(p))>1.12 or np.min(p[:3])<.82:
        faults.append('PUSH_OR_RELEASE_MISMATCH')
    A=m.get('stretch_mm')
    out.update(covariance=cov,weights=w,snr=snr,counts_per_mm=d/A if A else None,
               central_slope_counts_mm=(held-np.array(m['negative']))/(2*A) if A and 'negative' in m else None,
               axis_rms=axis_error,orthogonal_rms=orth,pca_fraction=ratio,
               raw_projection=(b-eq)@d/chord**2,reference_projection=plain,noise_projection=projected)
    # SG operates only on a uniform interpolation grid over the recorded interval.
    grid,pre,smooth=spectral_input(t[idx:]-t[idx],p)
    freq=spectral(grid,smooth)
    f=freq['extrema_hz']
    baseline=fit_baseline(grid,smooth,f)
    tail_limit=max(.05,min(.1,6/snr))
    quiet=np.max(abs(projected[rest]))<tail_limit and mad(projected[rest])<.012
    out['tail']=quiet
    if not quiet:
        slow=not f and baseline['best']['rms']<.025 and baseline['best']['regime']!='under'
        faults.append('UNFINISHED_RELAXATION' if slow else 'DRIFT_OR_OFFSET')
    if abs(np.median(projected[rest]))>max(.017,4/snr) and quiet:
        faults.append('REST_OFFSET')
    if f:
        for sign in [-1,1]:
            turns=find_peaks(sign*smooth,prominence=.025)[0]
            if len(turns)>=2 and np.max(np.diff(sign*smooth[turns]))>.08:
                faults.append('REEXCITATION')
                break
    if out['hold'] and quiet and not faults and grid[-1]>=5:
        times=np.r_[grid[grid<5],5.]
        out['e5_s']=trapezoid(np.interp(times,grid,smooth)**2,times)
    out.update(grid_s=grid,unfiltered=pre,filtered=smooth,features=freq,baseline=baseline,
               sensitivity=effects(grid,pre,smooth,f))
    return out
