"""Field observations, in counts and device seconds. No viscosity labels enter a fit."""
import csv
import io
import time
import math

import numpy as np
from scipy.optimize import least_squares
from scipy.signal import find_peaks, periodogram
from scipy.stats import theilslopes


VERSION = 'xyz-joint-1.0'
WINDOWS = ((5,17),(3,15),(7,19))


def unwrap(ticks):
    steps = np.diff(np.asarray(ticks,dtype=np.int64)) % 2**32
    if np.any((steps==0)|(steps>5_000_000)):
        raise ValueError('Repeated, reversed or discontinuous instrument clock.')
    return np.r_[0,np.cumsum(steps)]


def observe(raw, meta):
    lines = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'),newline=''))
    rows, temp = [], []
    # A seconds CSV is an unverified trace only. Never fabricate status bytes or a hold.
    if set(lines.fieldnames or ())=={'time_s','bx','by','bz','fresh_valid'} and len(lines.fieldnames)==5:
        for r in lines:
            if len(rows)>=180000 or None in r:
                raise ValueError('Invalid trace dimensions.')
            rows.append([float(r['time_s']),int(r['bx']),int(r['by']),int(r['bz']),int(r['fresh_valid'])])
        if len(rows)<2:
            raise ValueError('Empty trace.')
        a=np.asarray(rows,float)
        t,b,v=a[:,0],a[:,1:4],a[:,4]
        dt=np.diff(t)
        if (not np.isfinite(a).all() or np.min(dt)<=0 or not np.isin(v,[0,1]).all()
                or b.min() < -32768 or b.max()>32767):
            raise ValueError('Invalid timestamps, flags or XYZ.')
        clipped=np.max(np.abs(b),axis=1)>=32767
        fresh=(v==1)&~clipped
        return t,b,fresh,dict(trace_only=True,rows=len(t),fresh=int(fresh.sum()),dropouts=int(sum(~fresh)),
            stale=int(sum(v==0)),overwrite_flags=None,bus_errors=None,clipped=int(sum(clipped)),
            strong=int(sum(np.max(abs(b),axis=1)>=18000)),rate_hz=1/float(np.median(dt)),
            jitter_us=float(np.std(dt)*1e6),frame_gaps=int(sum(dt>.015)),lost_estimate=None,
            longest_gap_ms=1000*float(dt.max()),duration_s=float(t[-1]-t[0]),array_bytes=a.nbytes),[]
    wire = 'micros_u32' in (lines.fieldnames or ())
    for i,r in enumerate(lines):
        if i>=180000 or int(r['index'])!=i:
            raise ValueError('Frame sequence gap or row limit exceeded.')
        status,valid = int(r['qmc_status']),int(r['fresh_valid'])
        if status not in range(256) or valid not in range(4):
            raise ValueError('Unknown status code.')
        b = [int(r[k] or r.get('wire_'+k) or 0) for k in ('bx','by','bz')]
        if max(b)>32767 or min(b)<-32768 or (valid==1 and not all(r[k] for k in ('bx','by','bz'))):
            raise ValueError('Missing or invalid axis counts.')
        tick = int(r['micros_u32' if wire else 't_us'])
        if wire:
            if r.get('wire_status') and int(r['wire_status'])!=status:
                raise ValueError('Inconsistent wire status.')
            if valid==1 and any(r.get('wire_'+k) and int(r['wire_'+k])!=v for k,v in zip(('bx','by','bz'),b)):
                raise ValueError('Inconsistent wire axes.')
            temp.append((r.get('temperature_state'),r.get('temperature_c'),r.get('temp_age_us'),r.get('temp_read_us')))
        rows.append((tick,*b,status,valid,int(r.get('t_us_unwrapped') or tick)))
    if not rows:
        raise ValueError('Empty trace.')
    a = np.asarray(rows,dtype=np.int64)
    us = unwrap(a[:,0])
    if not np.array_equal(us,a[:,6]-a[0,6]) or meta.get('count',len(a))!=len(a):
        raise ValueError('Inconsistent timestamps or tick count.')
    b,s,v = a[:,1:4],a[:,4],a[:,5]
    clipped = np.any((b==32767)|(b==-32768),axis=1)|(s&2!=0)|(v==3)
    fresh = (s&1!=0)&(v==1)&~clipped
    lengths=meta.get('bytes_received')
    if lengths is not None:
        if len(lengths)!=len(a):
            raise ValueError('Invalid transport ledger.')
        fresh &= np.array(lengths)==6
    dt = np.diff(us)
    med = float(np.median(dt)) if len(dt) else 0
    gaps = np.diff(us[fresh])
    stats=dict(rows=len(a),fresh=int(fresh.sum()),dropouts=int((~fresh).sum()),stale=int((s&1==0).sum()),
               overwrite_flags=int((s&4!=0).sum()),bus_errors=int((v==2).sum()),clipped=int(clipped.sum()),
               strong=int((np.abs(b).max(axis=1)>=18000).sum()),rate_hz=1e6/med if med else None,
               jitter_us=float(np.std(dt)) if len(dt) else None,frame_gaps=int((dt>1.5*med).sum()),
               lost_estimate=int(np.maximum(0,np.rint(dt/med)-1).sum()) if med else None,
               longest_gap_ms=float(max(dt.max(initial=0),gaps.max(initial=0)))/1000,
               duration_s=float(us[-1])/1e6, array_bytes=a.nbytes+us.nbytes+fresh.nbytes)
    return us/1e6,b.astype(float),fresh,stats,temp


def stable(b, eq, sigma, direction=None):
    """Two consecutive, non-overlapping 300 ms windows at the negotiated 100 Hz."""
    if len(b)<60:
        return dict(ready=False,tip='Hold for another 0.6 s.')
    b=np.array(b[-60:],float)
    mid=np.median(b,axis=0)
    stroke=mid-eq
    span=np.linalg.norm(stroke)
    limits=np.clip(5*np.asarray(sigma)+.027*span,30,350)
    mad=np.max([1.4826*np.median(abs(w-np.median(w,axis=0)),axis=0) for w in np.split(b,2)],axis=0)
    slope=(np.median(b[-15:],axis=0)-np.median(b[:15],axis=0))/.45
    drift=np.abs(np.diff(np.median(b.reshape(2,30,3),axis=1),axis=0)[0])
    score=np.maximum.reduce([mad,abs(slope)*.22,drift])/limits
    idx=score.argmax()
    align=1.
    if direction is not None:
        align=float(np.dot(stroke,direction)/max(1,np.linalg.norm(direction)*span))
    distinct=span>max(45,8*np.linalg.norm(sigma))
    ready=bool(distinct and align>.8 and score[idx]<=1)
    tip=('Keep holding for the cue.' if ready else 'Move to the measured mark.' if not distinct
         else 'Check pull direction.' if align<=.8 else 'Pause and steady the ball.')
    return dict(ready=ready,axis='XYZ'[idx],actual=float(b[-1,idx]),allowed=(mid[idx]+np.array([-1,1])*limits[idx]).tolist(),
                slope_per_s=slope.tolist(),mad=mad.tolist(),drift=drift.tolist(),limits=limits.tolist(),
                direction_cos=align,tip=tip)


def fit(t,b,start,end):
    mask=(t>=start)&(t<end)
    x=t[mask]-start
    y=b[mask]
    if len(x)<300 or x[-1]-x[0]<.97*(end-start) or np.max(np.diff(x))>.065:
        raise ValueError('INSUFFICIENT_COVERAGE')
    scale=np.maximum(y.std(0),1.)
    z=(y-y.mean(0))/scale
    freq,power=periodogram(z,1/np.median(np.diff(x)),axis=0,nfft=max(16384,len(x)),detrend='linear')
    band=(freq>.22)&(freq<10)
    f0=freq[band][power[band].sum(1).argmax()]
    if f0*(end-start)<5:
        raise ValueError('TOO_FEW_CYCLES')
    def design(p):
        d,f,s=p
        env=np.exp(-d*x)
        a=2*np.pi*x*(f+.5*s*x)
        return np.column_stack([np.ones_like(x),x,env**2]+
             [env**j*h(j*a) for j in range(1,4) for h in (np.sin,np.cos)])
    def objective(p):
        X=design(p)
        return (X@np.linalg.lstsq(X,z,rcond=None)[0]-z).ravel()
    guess=.01 if end-start>25 else .2
    ans=least_squares(objective,[guess,f0,0],bounds=([.00001,.75*f0,-.03],[2.,1.25*f0,.03]),max_nfev=45)
    d,f,drift=ans.x
    if not ans.success or d<.0001 or abs(d-2)<.001:
        raise ValueError('DECAY_UNRESOLVED')
    X=design(ans.x)
    coef=np.linalg.lstsq(X,z,rcond=None)[0]*scale
    pred=X@coef+y.mean(0)
    fund=X[:,3:5]@coef[3:5]
    harmonics=X[:,5:]@coef[5:]
    clean=y-(X[:,:3]@coef[:3]+y.mean(0))-harmonics
    axis=np.linalg.svd(fund,full_matrices=False)[2][0]
    if axis[np.argmax(np.abs(axis))]<0:
        axis=-axis
    projected=clean@axis
    lateral=clean-np.outer(projected,axis)
    cycles=f+.5*drift*(end-start)
    if cycles<=0:
        raise ValueError('NONOSCILLATORY')
    peaks=find_peaks(np.abs(projected),distance=max(1,int(.37/(cycles*np.median(np.diff(x))))))[0]
    rms=float(np.sqrt(np.mean((pred-y)**2)))
    peaks=peaks[np.abs(projected[peaks])>3*rms]
    beta=None
    if len(peaks)>=8:
        beta=float(-theilslopes(np.log(np.abs(projected[peaks])),x[peaks])[0])
    # Scale of the local linearized residual response; correlated errors are not independent.
    perturb=np.linalg.pinv(ans.jac.T@ans.jac)[0,0]*np.mean(ans.fun**2)
    return dict(decay=float(d),hz=float(cycles),drift_hz_s=float(drift),peak_decay=beta,
                peak_count=len(peaks),noise_scale_per_s=float(np.sqrt(max(0,perturb))),
                residual_counts=rms,r2=float(1-ans.fun.var()),axis=axis.tolist(),
                lateral=float(np.linalg.norm(lateral)/max(1,np.linalg.norm(clean))),
                harmonic_ratio=float(np.linalg.norm(harmonics)/max(1,np.linalg.norm(fund))),
                noise_counts=float(np.median(abs(np.diff(y-pred,axis=0)))*1.0484),
                window_s=[float(start),float(end)],overlay=np.column_stack([t[mask],pred@axis])[::max(1,len(x)//420)].tolist())


def analyze(raw,meta,role,marker=None,interval=None):
    began=time.perf_counter()
    full,b,mask,stats,temps=observe(raw,meta)
    out=dict(version=VERSION,metrics=stats,usable=False,eligible=False,qualified=False,flags=[],release_s=None,
             cue_s=meta.get('cue_s'),policy='joint XYZ, three harmonics, linear drift, exponential baseline',
             temperature_c=None,temperature_origin='unavailable')
    def finish(reason):
        out.update(reason=reason,processing_ms=round(1000*(time.perf_counter()-began),2))
        return out
    flags=out['flags']
    from ..adaptive import observed_capture
    observed=observed_capture(meta)
    if observed:
        flags.append('BEFORE_CUE')
    if ((meta.get('references') or {}).get('cue_check') or {}).get('mode')=='shifted_diagnostic':
        flags.append('SHIFTED_CUE')
    if meta.get('reason')=='RAW_MOTION_ONLY':
        flags.append('MOTION_ONLY')
    if (meta.get('operator_cancelled') or meta.get('unbound') or
            (not observed and meta.get('reason') not in (None,'RAW_HOLD_DONE','MOTION_DONE','COMPLETE'))):
        flags.append('INCOMPLETE')
    if stats.get('trace_only'):
        if role!='unknown' or meta:
            raise ValueError('Use a seconds trace only as an unknown diagnostic. Calibration requires instrument metadata.')
        out.update(trace_only=True,release_s=marker)
        return finish('TRACE_ONLY' if marker is not None else 'MISSING_RELEASE')
    if not stats['duration_s']:
        return finish('SHORT_OR_GAPPED')
    if meta.get('protocol')=='VS5-RAW1-HOLD' and 'eq' not in (meta.get('references') or {}):
        flags.append('REST_INCOMPLETE')
    if not stats['fresh']:
        return finish('NO_FRESH_DATA')
    if stats['clipped']:
        return finish('OVERFLOW_OR_RAIL')
    if stats['fresh']<500 or stats['fresh']<.95*stats['rows'] or stats['longest_gap_ms']>65:
        return finish('SHORT_OR_GAPPED')
    t,y=full[mask],b[mask]
    refs=meta.get('references') or {}
    rest=refs.get('return',refs.get('eq'))
    if rest is not None and (len(rest)!=6 or not np.all(np.isfinite(rest))):
        return finish('INVALID_EQUILIBRIUM')
    if rest is not None:
        eq,sd=np.array(rest[:3]),np.array(rest[3:])
    else:
        eq=np.median(y[:min(400,len(y)//5)],0)
        sd=np.maximum(1,np.median(abs(np.diff(y[:400],axis=0)),0))
        flags.append('INFERRED_REST')
    from ..motion import departure
    hold={}
    result=departure(t,y,hold,eq,sd,0.,.72,t[-1]-2)
    out['hold']=hold
    out['suggested_s']=hold.get('release_s')
    if marker is None and isinstance(result,str):
        return finish('NO_HOLD_AND_RETURN')
    release=float(marker if marker is not None else hold['release_s'])
    if not .6<=release<t[-1]:
        return finish('INVALID_MARKER')
    out['release_s']=release
    ix=np.searchsorted(t,release)
    target=refs.get('stretch')
    hold['stable']=stable(y[:ix],eq,sd,np.array(target[:3])-eq if target else None)
    if target and 'hold_xyz' in hold:
        ratio=float(np.linalg.norm(np.array(hold['hold_xyz'])-target[:3])/max(1,np.linalg.norm(eq-target[:3])))
        hold['shift_fraction']=ratio
        ref=refs.get('hold_windows',{}).get('stretch',{})
        if ref.get('rows'):
            rows=[x[1:4] for x in ref['rows'] if x[5]==1 and x[4]&1 and not x[4]&2]
            hold['saved_check']=stable(rows,eq,sd)
        if ratio>.12:
            flags.append('STRETCH_SHIFT')
    if hold.get('side_ratio',0)>.30:
        flags.append('LATERAL_RETURN')
    if not hold['stable']['ready']:
        flags.append('UNSTEADY')
    if marker is not None or interval:
        flags.append('MANUAL_REVIEW')
    if observed and (marker is not None or 'release_s' not in hold or
            not 0 <= meta['raw_recording']['return_s']-hold['release_s'] <= 1.5):
        flags.append('RETURN_UNCONFIRMED')
    if stats['strong']:
        flags.append('STRONG_FIELD')
    if temps:
        idx=np.searchsorted(full,release)
        state,value,age,tick=temps[idx]
        if state=='STALE' and tick:
            # Recover only the identical probe sample, never a new or interpolated reading.
            prior=next((v for flag,v,_,stamp in reversed(temps[:idx]) if stamp==tick and v and flag=='RECENT'),None)
            if prior and math.isfinite(float(prior)):
                out['stale_temperature_c']=float(prior)
        out.update(temperature_origin=state or 'unavailable',temperature_age_s=float(age)/1e6 if age else None)
        if state=='RECENT' and value and age and 0<=float(age)<5e6:
            out['temperature_c']=float(value)
    else:
        probe=meta.get('raw_recording',{}).get('settings',{})
        tick=probe.get('temperature_read_us')
        age=((meta['first_tick']-tick)%2**32)/1e6+release if tick is not None and 'first_tick' in meta else None
        first,last=meta.get('temp_start'),meta.get('temp_end')
        out.update(temperature_age_s=age,probe_pair_c=[first,last])
        if None not in (first,last) and abs(first-last)<=1 and (age is None or age<=5):
            out.update(temperature_c=(first+last)/2,temperature_origin='bracketing probe mean')
        elif first is not None and age is not None and age<=5:
            out.update(temperature_c=first,temperature_origin='pre-release probe')
    if out['temperature_c'] is None:
        flags.append('TEMPERATURE_UNCERTAIN')
    air=role=='air'
    if interval:
        windows=[tuple(map(float,interval))]
        if len(windows[0])!=2 or not 0<=windows[0][0]<windows[0][1]<=t[-1]-release+.01:
            raise ValueError('Check the release-relative interval.')
    elif air and t[-1]-release>=45:
        # Long control needs many cycles. Use the last full 40 s, avoiding the initial high field.
        end=math.floor(t[-1])-release
        windows=[(end-40,end),(end-44,end-4)]
    else:
        windows=WINDOWS
    fits=[]
    for lo,hi in windows:
        try:
            a=fit(t,y,release+lo,release+hi)
            a['relative_s']=[lo,hi]
            fits.append(a)
        except ValueError as exc:
            if not fits:
                return finish(str(exc))
    main=fits[0]
    for extra in fits[1:]:
        extra.pop('overlay')
    out.update(fit=main,sensitivity=fits[1:],span_per_s=float(np.ptp([a['decay'] for a in fits])))
    axis=np.array(main['axis'])
    out['trace']=np.column_stack([t,y@axis])[::max(1,len(y)//750)].tolist()
    if main['r2']<.50 or main['peak_count']<8 or main['lateral']>.65:
        return finish('WEAK_OR_OFF_AXIS_MODE')
    if abs(main['peak_decay']-main['decay'])>max(.04,.32*main['decay']):
        flags.append('ESTIMATOR_DISAGREEMENT')
    if main['r2']<.8 or main['lateral']>.4:
        flags.append('LOW_COHERENCE')
    out['usable']=True
    out['eligible']=not set(flags).intersection({'BEFORE_CUE','SHIFTED_CUE','INCOMPLETE','MANUAL_REVIEW','LOW_COHERENCE','LATERAL_RETURN','STRETCH_SHIFT','UNSTEADY','ESTIMATOR_DISAGREEMENT'})
    if not interval and role!='negative':
        from .xyz_fit import attach
        attach(out,full,b,mask,air)
    return finish('COMPARISON_ONLY' if not out['eligible'] else 'PROVISIONAL_CANDIDATE')
