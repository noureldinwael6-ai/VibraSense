"""Free-response identification from recorded samples. No viscosity labels or solver truth.

Variable projection fits offset, drift, amplitude and launch speed at each trial
point. The linear poles meet continuously. Counts are a local motion proxy.
"""
import math

import numpy as np
from scipy.optimize import least_squares
from scipy.signal import find_peaks
from scipy.ndimage import median_filter

VERSION = 'free-response-1'
LABELS = {
    'undamped':'Effectively undamped', 'light':'Very lightly damped',
    'under':'Underdamped', 'near':'Near-critical', 'critical':'Critical response',
    'over':'Overdamped', 'strong':'Strongly overdamped', 'single':'Single relaxation',
    'mixed':'Mixed modes', 'unresolved':'Unresolved', 'growth':'Growing oscillations',
}
LINEAR = ('oscillator','critical','two poles')


def basis(t,b,w):
    """Columns for unit displacement and velocity. b=c/(2m), w²=k/m."""
    t=np.asarray(t,float)
    if b>w:
        q=math.sqrt((b-w)*(b+w))
        slow=w*w/(b+q)
        e=np.exp(-slow*t)
        s=e*(-np.expm1(-2*q*t))/(2*q)
        return e+slow*s,s
    q=math.sqrt(max(0.,(w-b)*(w+b)))
    e=np.exp(-b*t)
    s=e*t*np.sinc(q*t/np.pi)
    return e*np.cos(q*t)+b*s,s


def rates(b,w):
    if b<=w:
        return None,None
    fast=b+math.sqrt((b-w)*(b+w))
    return w*w/fast,fast


def _design(kind,p,t):
    b=p[0]
    if kind=='single':
        return np.column_stack((np.exp(-b*t),np.ones_like(t),t))
    w=b if kind=='critical' else p[1]
    u,v=basis(t,b,w)
    cols=[u,v,np.ones_like(t),t]
    if kind=='quadratic envelope':
        # Averaged linear + quadratic loss. This is an envelope approximation.
        denom=1+p[2]*(-np.expm1(-b*t))/max(b,1e-10)
        cols[0],cols[1]=u/denom,v/denom
    if kind=='memory':
        # Same extra real relaxation as M8.5B. Memory is a hypothesis only.
        cols.append(np.exp(-p[2]*t))
    if kind=='second mode':
        cols.extend(basis(t,p[2],p[3]))
    if kind=='field harmonic':
        cols.append(np.exp(-2*b*t))
        cols.extend(basis(t,2*b,2*w))
    return np.column_stack(cols)


def _fit(kind,t,y,seed,bounds,noise,mask=None,limit=48):
    ix=slice(None) if mask is None else mask
    tx,yy=t[ix],y[ix]
    def calc(p):
        design=_design(kind,p,tx)
        a=np.linalg.lstsq(design,yy,rcond=1.e-11)[0]
        return design@a-yy,a
    lo,hi=np.array(bounds,float)
    sol=least_squares(lambda p:calc(p)[0],np.clip(seed,lo+1e-10,hi-1e-10),
                      bounds=(lo,hi),x_scale='jac',max_nfev=limit,ftol=1e-10,gtol=1e-10)
    p=sol.x
    res,a=calc(p)
    k=len(p)+len(a)
    n=len(res)
    rms=np.sqrt(np.mean(res**2))
    bic=n*np.log(max(rms*rms,noise**2*.5,1e-20))+k*np.log(n)
    norm=np.dot(res,res)
    ac=float(np.dot(res[:-1],res[1:])/max(norm,1e-20))
    size=np.linalg.norm(sol.jac,axis=0)
    regular=np.linalg.cond(sol.jac/np.maximum(1e-20,size))<1e5 and min(size)>1.e-9
    err=max(noise,rms,1.e-9)*np.sqrt((1+max(0,ac))/max(.04,1-ac))
    cov=np.linalg.pinv(sol.jac.T@sol.jac,hermitian=True)*err**2
    return dict(model=kind,p=p,a=a,rms=rms,bic=bic,cov=cov,regular=bool(regular and sol.success),
                corr=ac,bounds=bounds,df=k)


def _predict(f,t):
    return _design(f['model'],f['p'],t)@f['a']


def _phase(t,y,noise):
    # Work on original device times. Spectral bins only seed a continuous-time fit.
    dt=np.median(np.diff(t))
    smooth=median_filter(y,3,mode='nearest')
    p=find_peaks(abs(smooth),prominence=max(.004,5*noise),
                 distance=max(2,int(.045/dt)))[0]
    p=p[abs(smooth[p])>max(.003,6*noise)]
    z=np.flatnonzero(np.signbit(smooth[1:])!=np.signbit(smooth[:-1]))
    z=z[(z>0)&(z<len(t)-2)]
    z=z[np.maximum(abs(smooth[z-1]),abs(smooth[z+2]))>3*noise]
    periods=np.diff(t[p])*2
    rate=None
    if len(p)>=4:
        # Huber reweighting of log peaks suppresses an isolated mis-picked peak.
        # Full-record residuals (including outliers) still gate the result.
        levels=np.log(abs(smooth[p]))
        coeff=np.polyfit(t[p],levels,1)
        for _ in range(3):
            residual=levels-np.polyval(coeff,t[p])
            scale=max(.001,1.4826*np.median(abs(residual-np.median(residual))))
            weights=np.sqrt(np.minimum(1,1.345*scale/np.maximum(1e-12,abs(residual))))
            coeff=np.polyfit(t[p],levels,1,w=weights)
        rate=-coeff[0]
        if np.median(periods)>0 and np.mean(abs(periods/np.median(periods)-1)<.18)>.6:
            omega=2*np.pi/np.median(periods)
        else:
            omega=0
    else:
        omega=0
    if not omega:
        omega=2*np.pi*max(1,np.argmax(abs(np.fft.rfft(y-y.mean()))[1:])+1)/(t[-1]+dt)
    return dict(peaks=len(p),crossings=len(z),seed_omega=omega,envelope_rate=rate,
                logarithmic_decrement=rate*np.median(periods) if rate is not None else None,
                crossing_hz=.5/np.median(np.diff(t[z])) if len(z)>=3 else None,
                early_hz=1/np.median(periods[:4]) if len(p)>4 else None,
                late_hz=1/np.median(periods[-4:]) if len(p)>4 else None)


def _select(t,y,noise,phase,dt):
    top=min(160.,1.4/dt)
    freq=min(top*.95,phase['seed_omega'])
    decay=np.clip(phase['envelope_rate'] or .08,.00001,top*.75)
    slow=1/max(dt,t[np.argmax(y<.37)] if np.any(y<.37) else t[-1]*3)
    fits={}
    def add(kind,start,lo,hi):
        f=_fit(kind,t,y,start,(lo,hi),noise)
        if kind not in fits or f['bic']<fits[kind]['bic']:
            fits[kind]=f
        return f
    single=add('single',[slow],[.00001],[top])
    crit=add('critical',[slow*2],[.00001],[top])
    # Parameterize positive beta and natural frequency, then identify which
    # side of the discriminant the free two-parameter solution actually used.
    def linear(seed):
        fit=_fit('oscillator',t,y,seed,([0,.15],[6/dt,top]),noise)
        b,w=fit['p']
        k='two poles' if b>w else 'oscillator'
        fit['model']=k
        if k not in fits or fit['bic']<fits[k]['bic']:
            fits[k]=fit
    linear([decay,np.hypot(freq,decay)])
    if phase['peaks']<6 or fits.get('oscillator',crit)['rms']>max(.025,noise*3):
        c=crit['p'][0]
        linear([c*.98,c])
        linear([max(1,slow*5),max(1,slow*3)])
        linear([max(4,slow),max(7,slow*1.35)])
        if phase['peaks']<3 and slow<2.5:
            # Seed separated rates from observed slow time and sample bandwidth.
            linear([.18/dt,np.sqrt(.36*slow/dt)])
            linear([.42/dt,np.sqrt(.84*slow/dt)])
    if 'oscillator' in fits:
        base=fits['oscillator']
        b,w=base['p']
        if b<.65*w and base['rms']>max(noise*1.05,1.e-7):
            lower=[1.e-8,max(.15,w*.86)]
            upper=[w*.85,min(top,w*1.14)]
            add('quadratic envelope',[b*.7,w,max(.001,b*.5)],lower+[0],upper+[w])
            add('memory',[b,w,max(.04,b*2)],lower+[.01],upper+[top])
            add('field harmonic',[b,w],lower,upper)
            residual=y-_predict(base,t)
            k=np.argmax(abs(np.fft.rfft(residual))[1:])+1
            other=2*np.pi*k/t[-1]
            if .3<other<top and min(abs(other-w),abs(other-2*w))>max(.1*w,5/t[-1]):
                add('second mode',[b,w,b,other],lower+[0,other*.8],upper+[top,other*1.2])
    # Contiguous held-out time blocks include early and late data, on an
    # approximately logarithmic scale for short returns with a long tail.
    train=(np.floor(12*np.log1p(t/max(10*dt,.08))).astype(int)%5)!=2
    if 'second mode' in fits:
        modes=fits['second mode']['p']
        if abs(modes[1]-modes[3])<max(.10*modes[1],5/t[-1]):
            del fits['second mode']
    order=sorted(fits.values(),key=lambda f:f['bic'])
    if train.sum()>20 and (~train).sum()>5:
        for f in order[:3]:
            g=_fit(f['model'],t,y,f['p'],f['bounds'],noise,train,limit=20)
            f['check']=np.sqrt(np.mean((_predict(g,t[~train])-y[~train])**2))
            f['change']=abs(g['p'][0]-f['p'][0])
    best=order[0]
    for f in order[1:]:
        if f['df']<best['df'] and (f['bic']-best['bic']<8 or
                ('check' in f and 'check' in best and f['check']<best['check']*.97)):
            best=f
    return best,fits


def _short(reason,flags=(),observed=False):
    return dict(version=VERSION,regime='unresolved',label=LABELS['unresolved'],reason=reason,
                warnings=list(flags),detected=observed,identified=False,viscosity_supported=False,
                action=reason,model=None,ratio=None)


def _plain(v):
    if isinstance(v,dict):
        return {k:_plain(x) for k,x in v.items()}
    if isinstance(v,(list,tuple,np.ndarray)):
        return [_plain(x) for x in v]
    if isinstance(v,np.generic):
        v=v.item()
    return None if isinstance(v,float) and not math.isfinite(v) else v


def analyze(times,xyz,fresh,release_s,*,rail=32767,rest=None):
    """Retain true timestamps. Never synthesize a departure or fill missing ticks."""
    t,x,ok=np.asarray(times,float),np.asarray(xyz,float),np.asarray(fresh)
    if (t.ndim!=1 or x.shape!=(len(t),3) or ok.shape!=t.shape or len(t)<30
            or not np.isfinite(t).all() or (np.diff(t)<=0).any()):
        return _short('Check timestamps and the original XYZ recording.',['invalid_clock'])
    if not np.isin(ok,[0,1]).all() or np.mean(ok)<.90 or not np.isfinite(x[ok==1]).all():
        return _short('Too few verified fresh samples. Check the sensor.',['stale'])
    if np.any(abs(x)>=rail):
        return _short('Sensor saturation. Increase clearance and check travel.',['clipped'])
    if release_s is None or not np.isfinite(release_s) or release_s<t[0]-.00001 or release_s>=t[-1]:
        return _short('No verified release. Preserve the hold and record the departure.',['marker'])
    take=(t>=release_s)&(ok==1)
    if take.sum()<30:
        return _short('Extend the recording after release.',['short'])
    raw_dt=np.median(np.diff(t))
    flags=[]
    if not ok.all() or np.diff(t).max()>1.6*raw_dt:
        flags.append('Missing samples excluded. Timing gaps limit early-mode resolution.')
    t,x=t[take]-release_s,x[take]
    if t[0]>1.6*raw_dt or t[-1]<.3:
        return _short('Missing early transient. Preserve the pre-release buffer.',['gap'])
    gaps=np.diff(t)
    if gaps.max()>max(.1,6*raw_dt):
        return _short('Long gap in the return. Repeat with continuous acquisition.',['gap'])
    if np.mean(np.all(np.diff(x,axis=0)==0,axis=1))>.98:
        return _short('Frozen sensor or stuck assembly. Verify movement in live XYZ.',['flat'])
    duration=t[-1]
    cov=np.cov(x.T)
    vals,axes=np.linalg.eigh(cov)
    axis=axes[:,-1]
    r=x@axis
    if np.mean(r[:3])<np.median(r):
        r=-r
        axis=-axis
    span=float(np.ptp(r))
    if span<1.e-9:
        return _short('No identifiable motion. Check clearance and movement.',['flat'])
    noise=max(1.e-8,1.4826*np.median(abs(np.diff(r,4)))/math.sqrt(70)/span)
    if noise>.055:
        return _short('Motion is too small relative to sensor noise. Check the stroke.',['weak'])
    center=np.median(r[-max(12,len(r)//8):])
    y=(r-center)/span
    phase=_phase(t,y,noise)
    # Preserve the early return at full resolution and cover the full tail.
    keep=np.unique(np.r_[np.arange(min(260,len(t))),np.linspace(0,len(t)-1,min(len(t),1550),dtype=int)])
    f,fitmap=_select(t[keep],y[keep],noise,phase,raw_dt)
    kind=f['model']
    pred=_predict(f,t)
    # Two positive exponential amplitudes can be an ordinary single return
    # through a curved magnetic field. Do not identify two mechanical modes
    # from this nearly featureless tail without a resolved launch transient.
    if kind in LINEAR:
        omega=f['p'][-1]
        weak_launch=abs(f['a'][1])>.45*omega*abs(f['a'][0])
        if ((weak_launch or not f['regular']) and
                fitmap['single']['rms']<max(.003,2*noise,2*f['rms'])):
            f=fitmap['single']
            kind='single'
            pred=_predict(f,t)
            flags.append('Unresolved launch or field curvature. Only a relaxation timescale is supported.')
    a=f['a']
    offset=1 if kind=='single' else 2
    baseline=a[offset]+t*a[offset+1]
    res=y-pred
    rms=np.sqrt(np.mean(res**2))
    quality=1-rms**2/max(1e-16,np.var(y))
    b=f['p'][0]
    sigma=np.sqrt(max(0,f['cov'][0,0]))
    db=max(1.96*sigma,f.get('change',0))
    amplitude=abs(a[0])
    frac=np.sqrt(max(0,vals[-2])/max(vals[-1],1.e-16))
    stationary=abs(a[offset+1])*duration
    zeta=interval=w=wd=slow=fast=velocity=None
    action='Repeat at the same temperature and stroke to check repeatability.'
    selected='single'
    note='Only one relaxation rate is identified. Mass, damping and stiffness cannot be separated.'
    if kind=='single':
        slow=b
    else:
        w=b if kind=='critical' else f['p'][1]
        zeta=b/w
        velocity=a[1]
        if kind=='critical':
            # Derivatives of the continuous model, not a zero-width CI from a constrained fit.
            free=min((v for k,v in fitmap.items() if k in ('two poles','oscillator')),
                     key=lambda v:v['rms'])
        else:
            free=f
        gradient=np.zeros(len(free['p']))
        gradient[:2]=[1/w,-b/w**2]
        half=max(1.96*np.sqrt(max(0,gradient@free['cov']@gradient)),
                 free.get('change',0)/w,1.e-6)
        if kind=='critical':
            half+=abs(1-free['p'][0]/free['p'][1])
            db=max(db,abs(b-free['p'][0])+1.96*np.sqrt(max(0,free['cov'][0,0])))
        if max(noise,rms)>.0001:
            # Field counts are not a calibrated displacement. Propagate a
            # sensitivity to shape error which grows as the modes coalesce.
            half=max(half,.04*max(zeta,.001)**2)
        interval=[max(0,zeta-half),zeta+half]
        slow,fast=rates(b,w)
        if interval[0]<=1<=interval[1] or abs(zeta-1)<=.005:
            selected='near'
            note='The critical curve fits or the uncertainty reaches the critical boundary. Exact equality is unproven.'
            if kind=='critical' and half<.005:
                note='Critical response fits to the resolution of this recording. Nearby damping ratios remain possible.'
            slow=fast=None
        elif zeta<1:
            wd=math.sqrt((w-b)*(w+b))
            selected='undamped' if b<=db+1.e-7 else 'light' if zeta<.02 else 'under'
            note='Restoring force and inertia support an oscillatory solution. The envelope constrains energy loss.'
            if selected in ('light','undamped'):
                action='Use a longer free decay and repeat the air control to separate small losses from drift.'
                if selected=='undamped':
                    note='No decay resolved above uncertainty. This does not establish zero friction.'
        else:
            selected='strong' if zeta>=5-1e-10 else 'over'
            note='Two distinct real decay rates explain the return without requiring repeated peaks.'
            # A fast rate above the timing bandwidth or an invisible fast amplitude is unidentifiable.
            fast_weight=abs((velocity+slow*a[0])/(fast-slow))
            early=t<=max(4/fast,.06)
            if (fast*raw_dt>.7 or early.sum()<5 or fast_weight<3*noise
                    or np.max(np.diff(t[early]),initial=0)*fast>.9 or half>.45*zeta):
                selected='single'
                note='Only the slow relaxation is resolved. The fast transient is too short or weak.'
                flags.append('No independent fast pole. Do not infer a damping ratio from one exponential.')
                if 'single' in fitmap:
                    slow=fitmap['single']['p'][0]
                fast=zeta=interval=w=velocity=None
        if selected=='single':
            # Drop the unobservable fast component entirely, including its covariance.
            f=fitmap['single']
            kind='single'
            a=f['a']
            offset=1
            amplitude=abs(a[0])
            b=slow=f['p'][0]
            db=max(1.96*np.sqrt(max(0,f['cov'][0,0])),f.get('change',0))
            pred=_predict(f,t)
            baseline=a[1]+a[2]*t
            res=y-pred
            rms=np.sqrt(np.mean(res**2))
            quality=1-rms**2/max(1.e-16,np.var(y))
            stationary=abs(a[2])*duration
        if selected=='near' and (half>.4 or not free['regular']):
            selected='unresolved'
            note='The response near critical damping is too uncertain to distinguish the poles.'
    if kind=='second mode' or frac>.34:
        selected='mixed'
        note='A competing mode or large lateral component makes a single damping ratio unreliable.'
    abnormal=[]
    if stationary>.22:
        abnormal.append('Equilibrium drift or incomplete return.')
    if rest is not None and len(rest)>=3 and np.isfinite(rest[:3]).all():
        error=abs((np.dot(rest[:3],axis)-center)/span-baseline[-1])
        if error>.28:
            abnormal.append('Return conflicts with saved equilibrium. Check for sticking or a shifted center.')
    jump=np.max(abs(np.diff(res)))
    if jump>max(.09,10*noise):
        abnormal.append('Abrupt residual step. Inspect for contact, sticking or an external disturbance.')
    if rms>.055 or quality<.80 or f.get('check',0)>max(.09,4*rms):
        abnormal.append('Residuals or withheld time blocks disagree with a free return.')
    if (phase['peaks']>=5 and phase['envelope_rate'] is not None
            and phase['envelope_rate']*duration<-.22 and np.ptp(y[-len(y)//3:])>1.3*np.ptp(y[:len(y)//3])):
        selected='growth'
        note='Amplitude grows. Check for external excitation or moving equilibrium.'
    elif selected!='mixed' and (abnormal or not f['regular'] or
            (selected=='single' and (slow*duration<.75 or db>.45*b or slow*raw_dt>.5))):
        selected='unresolved'
        note='The available motion does not independently constrain a stable return.'
    if selected in ('mixed','growth','unresolved'):
        w=wd=zeta=interval=slow=fast=velocity=None
        action='Check sensor clearance, equilibrium and axial alignment. Repeat without contact or a push.'
    elif selected in ('near','over','strong','single'):
        action='Keep the earliest fresh samples and record until rest. Check the stiffness and a matching standard.'
        if selected=='single':
            action=('Extend the recording to at least three observed time constants.' if slow*duration<3
                    else 'Check independent dynamic stiffness and mass bounds. A faster verified sensor may resolve the launch.')
    flags.extend(abnormal)
    if kind=='quadratic envelope':
        flags.append('Amplitude-dependent loss is supported. A single constant viscosity may be inappropriate.')
    if kind=='field harmonic':
        flags.append('A second harmonic can arise from the magnetic sensor response.')
    if kind=='memory':
        flags.append('Extra transient supported. Fluid history and apparatus motion are not uniquely separable.')
    settled=None
    threshold=max(.02*amplitude,3*noise)
    last=np.flatnonzero(abs(pred-baseline)>threshold)
    if len(last) and last[-1]+1<len(t) and duration-t[last[-1]]>max(.2,10*raw_dt):
        settled=t[last[-1]+1]
    # An observed single pole has its own time constant, never a fictitious fast one.
    tau=1/slow if slow else 1/b if w and b>db+1e-7 else None
    indices=np.unique(np.r_[np.arange(min(90,len(t))),np.linspace(0,len(t)-1,min(370,len(t)),dtype=int)])
    envelope=None
    if wd:
        envelope=np.exp(-b*t)*np.hypot(a[0],(a[1]+b*a[0])/wd)
        if kind=='quadratic envelope':
            envelope/=1+f['p'][2]*(-np.expm1(-b*t))/max(b,1e-10)
    series=np.c_[t,r,pred*span+center,baseline*span+center,res*span,
                 envelope*span if envelope is not None else np.full_like(t,np.nan)][indices]
    return _plain(dict(version=VERSION,regime=selected,label=LABELS[selected],reason=note,
        detected=True,identified=w is not None,viscosity_supported=selected in ('under','light') and not abnormal,
        model=kind,mechanism={'quadratic envelope':'Amplitude-dependent drag candidate',
        'memory':'Additional memory-like relaxation','field harmonic':'Magnetic nonlinearity candidate',
        'second mode':'Multiple motion components'}.get(kind,'Linear equivalent response'),
        warnings=flags,action=action,ratio=zeta,ratio_interval=interval,
        beta_per_s=b if w else None,beta_half_width=db if w else None,
        natural_rad_s=w,natural_hz=w/(2*np.pi) if w else None,damped_hz=wd/(2*np.pi) if wd else None,
        slow_per_s=slow,fast_per_s=fast,slow_half_width=db if selected=='single' else None,relaxation_s=tau,settling_s=settled,
        velocity_counts_s=velocity*span if velocity is not None else None,
        curvature_counts_s2=(-w*w*a[0]-2*b*velocity)*span if w else None,
        effective_cycles=duration*wd/(2*np.pi) if wd else None,phase=phase,
        amplitude_counts=amplitude*span,axis=axis,noise_counts=noise*span,snr=amplitude/noise,
        lateral_ratio=frac,drift_counts_s=a[offset+1]*span,r2=quality,residual_counts=rms*span,
        fresh_hz=(len(t)-1)/(t[-1]-t[0]),samples=len(t),duration_s=duration,release_s=release_s,
        candidate_fits={k:dict(bic=g['bic'],rms_counts=g['rms']*span,parameters=g['p'],
            lag_one=g['corr'],block_rms_counts=g.get('check',np.nan)*span) for k,g in fitmap.items()},
        series_columns=['seconds','observed','fit','rest','residual','envelope_radius'],series=series))
