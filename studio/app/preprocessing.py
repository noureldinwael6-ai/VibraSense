"""M8.4A. Row-preserving magnetic diagnostics on the original clock. No qualification."""
from collections import Counter

import numpy as np

from .magnetic import ADVISORY

VERSION='M8.4A-1'
PARAMETERS=dict(min_tick_us=5000,max_tick_us=15000,max_gap_rows=2,max_bridge_us=35000,
                min_run=5,min_reference_snr=8,spike_sigma=10,spike_floor_counts=75,
                filter_points=5,filter_degree=2,noise_floor_counts=1,robust_pca_iterations=5,
                pca_min_fraction=.65,pca_min_rms_sigma=3,path_limit_sigma=6,
                strong_field_advisory_counts=ADVISORY,bridge_noise_factor=10,bridge_fraction=.35)
HARD={'OVERFLOW','DIGITAL_RAIL','DEVICE_REJECTED','CONFIG_UNVERIFIED','POSSIBLE_NONLINEARITY'}
MISSING={'STALE','IO_ERROR','STATUS_IO_ERROR','AXIS_IO_ERROR'}


def _runs(mask,cut):
    """Half-open runs. A cut belongs to the right side of a boundary."""
    start=mask & (cut | ~np.r_[False,mask[:-1]])
    stop=mask & np.r_[cut[1:] | ~mask[1:],True]
    return zip(np.flatnonzero(start).tolist(),(np.flatnonzero(stop)+1).tolist())


def _mad(x):
    return 1.4826*np.median(np.abs(x-np.median(x,axis=0)),axis=0)


def _local(us,x,good,cut):
    # At nonuniform ticks the middle observation need not be halfway between its neighbours.
    i=1+np.flatnonzero(good[:-2]&good[1:-1]&good[2:]&~cut[1:-1]&~cut[2:])
    f=((us[i]-us[i-1])/(us[i+1]-us[i-1]))[:,None]
    residual=x[i]-(1-f)*x[i-1]-f*x[i+1]
    return i,residual,residual/np.sqrt(1+f*f+(1-f)**2)


def _noise(us,x,good,cut,stages,sd):
    refs=good & np.isin(stages,['equilibrium','positive','negative','hold'])
    blocks=[x[a:b]-np.median(x[a:b],axis=0) for a,b in _runs(refs,cut) if b-a>=12]
    if blocks:
        noise=np.concatenate(blocks)
        source='stationary reference windows'
    else:
        _,_,noise=_local(us,x,good,cut)
        source='timestamp-weighted neighbour residuals'
    fallback=np.ones(3)
    if sd is not None:
        s=np.asarray(sd,dtype=float)
        if s.shape==(3,) and np.isfinite(s).all() and (s>=0).all():fallback=np.maximum(s,1)
    if len(noise)<8:
        return np.diag(fallback**2),'reference scatter or one-count floor',len(noise)
    scale=np.maximum(_mad(noise),1.)
    cov=np.cov(np.clip(noise-np.median(noise,axis=0),-4*scale,4*scale),rowvar=False)
    cov=.9*cov+.1*np.diag(np.diag(cov))
    cov+=np.diag(np.maximum(fallback**2-np.diag(cov),0)+.01)
    return cov,source,len(noise)


def _clean(us,x,flags,observed,cut,noise):
    """Reject isolated impulses, and bridge only supported short losses on a smooth path."""
    i,err,_=_local(us,x,observed,cut)
    jump,back=x[i]-x[i-1],x[i+1]-x[i]
    spikes=np.zeros_like(x,dtype=bool)
    spikes[i]=(np.abs(err)>np.maximum(PARAMETERS['spike_floor_counts'],PARAMETERS['spike_sigma']*noise)) & (
        jump*back<0) & (np.abs(jump+back)<.3*np.abs(jump-back))
    keep=observed & ~spikes.any(axis=1)
    result=x.copy()
    result[~keep]=np.nan
    filled=np.zeros(len(x),bool)
    for a,b in _runs(~keep,cut):
        if b-a>PARAMETERS['max_gap_rows'] or a<2 or b+1>=len(x):continue
        if (cut[a-1:b+2].any() or not keep[[a-2,a-1,b,b+1]].all() or
                us[b]-us[a-1]>PARAMETERS['max_bridge_us']):continue
        # Neither a rail nor an unexplained missing vector can be repaired as an IO loss.
        if any((not spikes[j].any() and not flags[j]&MISSING) or flags[j]&HARD for j in range(a,b)):continue
        before=(x[a-1]-x[a-2])/(us[a-1]-us[a-2])
        after=(x[b+1]-x[b])/(us[b+1]-us[b])
        delta=x[b]-x[a-1]
        span=us[b]-us[a-1]
        # Both local slopes must support the bridge. Reject steps and abrupt reversals.
        tolerance=PARAMETERS['bridge_noise_factor']*noise+PARAMETERS['bridge_fraction']*np.abs(delta)
        if np.any(np.abs(delta-np.array([before,after])*span)>tolerance):continue
        result[a:b]=x[a-1]+((us[a:b]-us[a-1])/span)[:,None]*delta
        filled[a:b]=True
    return result,keep,filled,spikes


def _principal(x,cov,align):
    """Robust one-dimensional fit in whitened XYZ with bounded leverage and orthogonal weights."""
    scale=np.linalg.cholesky(cov)
    center=np.median(x,axis=0)
    w=np.linalg.solve(scale,(x-center).T).T
    radius=np.linalg.norm(w,axis=1)
    bound=max(6.,np.percentile(radius,95))
    leverage=np.minimum(1.,(bound/np.maximum(radius,1e-9))**2)
    weights=leverage
    for _ in range(PARAMETERS['robust_pca_iterations']):
        scatter=(w.T*weights)@w/weights.sum()
        values,basis=np.linalg.eigh(scatter)
        v=basis[:,-1]
        distance=np.linalg.norm(w-(w@v)[:,None]*v,axis=1)
        weights=leverage*np.minimum(1.,max(3.,2.5*np.median(distance))/np.maximum(distance,1e-9))
    axis=np.linalg.solve(scale.T,v)
    if (axis@align if align is not None else axis[np.argmax(abs(axis))])<0:axis=-axis
    return center,axis,float(values[-1]/max(values.sum(),1e-12)),float(np.sqrt(max(values[-1],0)))


def _curved(x,eq,positive,negative,cov):
    """Invert the axial chord coordinate of a quadratic path. Require separability and XYZ agreement."""
    linear=(positive-negative)/2
    quad=(positive+negative)/2-eq
    w=np.linalg.solve(cov,linear)
    power=w@linear
    if power<PARAMETERS['min_reference_snr']**2:
        return None,'Opposing holds are too close relative to noise.'
    w/=power
    bend=w@quad
    if 1-2*abs(bend)<.2:
        return None,'Quadratic path turns or loses sensitivity near a hold.'
    chord=(x-eq)@w
    # Root continuous at zero curvature. Endpoints -1 and +1 are the observed holds.
    u=2*chord/(1+np.sqrt(np.maximum(0,1+4*bend*chord)))
    residual=x-eq-u[:,None]*linear-(u*u)[:,None]*quad
    distance=np.linalg.norm(np.linalg.solve(np.linalg.cholesky(cov),residual.T),axis=0)
    inside=(chord>=-1+bend-1e-10)&(chord<=1+bend+1e-10)&(distance<=PARAMETERS['path_limit_sigma'])
    return np.where(inside,u,np.nan),dict(linear_counts=linear,quadratic_counts=quad,
                                          projected_curvature=bend,in_path_rows=int(inside.sum()))


def _represent(x,keep,cov,eq,hold,opposite,sign):
    nan=np.full(len(x),np.nan)
    series={k:nan.copy() for k in ('signal','weighted','pca','transverse_sigma','quadratic')}
    info=dict(selected='unavailable',units='counts',quadratic='Need independently marked opposite holds at equal stroke.')
    if not keep.any():return series,info
    delta=(hold-eq)*sign if hold is not None and eq is not None else None
    center,axis,fraction,rms=_principal(x[keep],cov,delta)
    info.update(pca_center_counts=center,pca_weights=axis,pca_fraction=fraction,pca_rms_sigma=rms)
    series['pca']=(x-center)@axis
    if delta is not None:
        w=np.linalg.solve(cov,delta)
        snr=np.sqrt(delta@w)
        info['reference_snr']=snr
        if snr>=PARAMETERS['min_reference_snr']:
            w/=delta@w
            s=(x-eq)@w
            residual=x-eq-s[:,None]*delta
            series['transverse_sigma']=np.linalg.norm(np.linalg.solve(np.linalg.cholesky(cov),residual.T),axis=0)
            series['transverse_sigma'][~keep]=np.nan
            series.update(weighted=s,signal=s)
            info.update(selected='weighted',units='signed hold fraction',center_counts=eq,weights=w,
                        transverse_p95_sigma=np.percentile(series['transverse_sigma'][keep],95))
            if opposite is not None:
                pos,neg=(hold,opposite) if sign==1 else (opposite,hold)
                # Interpolating across an impulse cannot establish agreement with the observed path.
                curve,info['quadratic']=_curved(np.where(keep[:,None],x,np.nan),eq,pos,neg,cov)
                if curve is not None:series['quadratic']=curve
            return series,info
    if fraction>=PARAMETERS['pca_min_fraction'] and rms>=PARAMETERS['pca_min_rms_sigma']:
        series['signal']=series['pca']
        info.update(selected='pca',units='noise scale',center_counts=center,weights=axis)
    else:
        spread=np.ptp(np.percentile(x[keep],[5,95],axis=0),axis=0)
        j=int(np.argmax(spread/np.sqrt(np.diag(cov))))
        series['signal']=x[:,j]-center[j]
        info.update(selected='axis',axis='XYZ'[j],center_counts=center,weights=np.eye(3)[j])
    return series,info


def _filter(us,y,keep,cut):
    """Centred local quadratic regression on actual timestamps. No padding or gap filling."""
    result=np.full(len(y),np.nan)
    for start,stop in _runs(keep,cut):
        if stop-start<5:continue
        # Batch the five-point least squares systems to keep memory bounded.
        for a in range(start+2,stop-2,4096):
            i=np.arange(a,min(stop-2,a+4096))
            k=i[:,None]+np.arange(-2,3)
            dt=(us[k]-us[i,None])/10000.
            design=np.stack((np.ones_like(dt),dt,dt**2),axis=2)
            trans=design.transpose(0,2,1)
            result[i]=np.linalg.solve(trans@design,trans@y[k][...,None])[:,0,0]
    return result


def _drift(us,x,keep,stages,boundary,series,info,noise):
    """Estimate slow baseline change only between observed stable rest windows."""
    out=np.full(len(x),np.nan)
    windows=[]
    for a,b in _runs((stages=='equilibrium')&keep,boundary):
        if b-a>=12:windows.append((a,b))
    # A terminal observation consistent with the equilibrium is a candidate, never assumed settled.
    if info['selected']=='weighted' and len(us)>=50 and keep[-50:].all() and (
            not boundary[-49:].any() and (stages[-50:]=='post_release').all()):
        last=x[-50:]
        if (np.all(_mad(last)<=2*noise) and np.all(abs(np.median(last,axis=0)-info['center_counts'])<=5*noise)
                and np.all(abs(np.median(last[:25],axis=0)-np.median(last[25:],axis=0))<=3*noise)):
            stages[-50:]='rest_candidate'
            windows.append((len(us)-50,len(us)))
    levels=[dict(start=a,stop=b,tick_us=int(np.median(us[a:b])),counts=np.median(x[a:b],axis=0)) for a,b in windows]
    result=dict(windows=levels,reason='Need separated stable equilibrium windows in one clock segment.')
    if len(windows)>=2:
        first,last=levels[0],levels[-1]
        a,b=windows[0][0],windows[-1][1]
        span=last['tick_us']-first['tick_us']
        if span>=500000 and not boundary[a+1:b].any() and np.isfinite(series['signal'][a:b]).all():
            slope=(last['counts']-first['counts'])*1e6/span
            support=(us[a:b]>=first['tick_us'])&(us[a:b]<=last['tick_us'])&keep[a:b]
            k=np.flatnonzero(support)+a
            out[k]=series['signal'][k]-(us[k]-first['tick_us'])*1e-6*(slope@info['weights'])
            result.update(counts_per_s=slope,reason='Median endpoint trend for comparison only. Slow motion can resemble drift.')
    if 'counts_per_s' not in result:
        # A single static interval can estimate local drift, but does not justify subtracting it from motion.
        static=keep & np.isin(stages,['equilibrium','positive','negative','hold','rest_candidate'])
        edges=boundary.copy()
        edges[1:] |= stages[1:]!=stages[:-1]
        for a,b in _runs(static,edges):
            if b-a<20:continue
            k=(b-a)//3
            seconds=(np.median(us[b-k:b])-np.median(us[a:a+k]))/1e6
            result.update(counts_per_s=(np.median(x[b-k:b],axis=0)-np.median(x[a:a+k],axis=0))/seconds,
                          local_window=[a,b],reason='Local static trend only. No subtraction from the waveform.')
            break
    series['detrended']=out
    return result


def process(us,xyz,flags,*,release=None,windows=(),eq=None,hold=None,opposite=None,sign=1,sd=None):
    """Process a copy. Each output column has exactly one entry per original row."""
    us=np.asarray(us,dtype=np.int64)
    x=np.array(xyz,dtype=float,copy=True)
    n=len(us)
    if not n or us.shape!=(n,) or x.shape!=(n,3) or len(flags)!=n:
        raise ValueError('Need matching nonempty timestamp, XYZ and status rows.')
    if release is not None and not 0<=release<n:raise ValueError('Invalid release row.')
    def anchor(v):
        if v is None:return None
        a=np.asarray(v,dtype=float)
        if a.shape!=(3,) or not np.isfinite(a).all() or (a<=-32768).any() or (a>=32767).any():return None
        return a
    eq,hold,opposite=map(anchor,(eq,hold,opposite))
    labels=[set(filter(None,s.split('|'))) for s in flags]
    dt=np.diff(us,prepend=us[0])
    for i in np.flatnonzero((dt<PARAMETERS['min_tick_us'])|(dt>PARAMETERS['max_tick_us'])):
        if i:labels[i].add('CLOCK_DISCONTINUITY' if dt[i]<=0 else
                           'LONG_INTERVAL' if dt[i]>PARAMETERS['max_tick_us'] else 'SHORT_INTERVAL')
    for i in np.flatnonzero((np.abs(x)>=ADVISORY).any(axis=1)):labels[i].add('STRONG_FIELD')
    for i in np.flatnonzero(((x<=-32768)|(x>=32767)).any(axis=1)):labels[i].add('DIGITAL_RAIL')
    boundary=np.array([bool(s & {'LONG_INTERVAL','CLOCK_DISCONTINUITY','SHORT_INTERVAL','SEQUENCE_BREAK'}) for s in labels])
    observed=np.isfinite(x).all(axis=1)&np.array([not s&(MISSING|{'DIGITAL_RAIL','OVERFLOW','DEVICE_REJECTED'}) for s in labels])
    blocked=np.array([bool(s&HARD) for s in labels])
    good=observed & ~blocked
    stages=np.full(n,'unresolved' if release is None else 'pre_release',dtype='<U16')
    if release is not None:stages[release:]='post_release'
    for start,stop,role in windows:
        if not 0<=start<stop<=n or role not in ('positive','negative','hold','equilibrium'):
            raise ValueError('Invalid reference window.')
        stages[start:stop]=role
    cut=boundary.copy()
    cut[1:] |= stages[1:]!=stages[:-1]
    if release is not None:cut[release]=True
    cov,source,count=_noise(us,x,good,cut,stages,sd)
    noise=np.sqrt(np.diag(cov))
    cleaned,keep,bridged,spikes=_clean(us,x,labels,good,cut,noise)
    for i in np.flatnonzero(spikes.any(axis=1)):labels[i].add('IMPULSE')
    for i in np.flatnonzero(~observed):labels[i].add('NO_FRESH_VECTOR')
    series,representation=_represent(cleaned,keep,cov,eq,hold,opposite,sign)
    drift=_drift(us,x,keep,stages,boundary,series,representation,noise)
    cut[1:] |= stages[1:]!=stages[:-1]
    series['filtered']=_filter(us,series['signal'],keep,cut)
    reliable=np.zeros(n,dtype=bool)
    intervals=[]
    for a,b in _runs(keep,cut):
        if b-a>=PARAMETERS['min_run']:
            intervals.append(dict(start=a,stop=b,stage=str(stages[a]),span_s=float(us[b-1]-us[a])*1e-6))
            reliable[a:b]=True
    for axis,col in enumerate('xyz'):
        series['clean_'+col]=cleaned[:,axis]
    series.update(row=np.arange(n),tick_us=us,stage=stages,segment=boundary.cumsum(),
                  flags=['|'.join(sorted(s)) for s in labels],observed=observed,retained=keep,
                  spike_axes=[''.join(c for c,k in zip('XYZ',r) if k) for r in spikes],
                  reconstructed=bridged,reliable=reliable,filter_applied=np.isfinite(series['filtered']),
                  trend_applied=np.isfinite(series['detrended']))
    report=dict(version=VERSION,parameters=PARAMETERS,qualified=False,rows=n,release_row=release,
                references=dict(equilibrium=eq,hold=hold,opposite=opposite,sign=sign),
                noise=dict(source=source,rows=count,covariance=cov,sd_counts=noise),drift=drift,
                representation=representation,intervals=intervals,stages=dict(Counter(stages.tolist())),
                flag_counts=dict(Counter(f for s in labels for f in sorted(s))),
                observed=int(observed.sum()),retained=int(keep.sum()),reconstructed=int(bridged.sum()),
                unavailable=int((~(keep|bridged)).sum()),timing_breaks=int(boundary.sum()),
                reliable=int(reliable.sum()),filtered=int(series['filter_applied'].sum()),
                detrended=int(series['trend_applied'].sum()))
    return report,series
