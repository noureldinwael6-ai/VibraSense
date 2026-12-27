"""Recover the axial ring-down. No access to fluid properties or simulation metadata."""
import numpy as np
from scipy.optimize import least_squares
from scipy.ndimage import uniform_filter1d
from scipy.signal import find_peaks

def shape(t,b,w,phase,j,u):
    # Normalized magnetic response of a decaying oscillator. Critical and
    # overdamped branches use real rates to avoid growing exponentials.
    d=w*w-b*b
    if d>1.e-6:
        a=np.sqrt(d)
        E=np.exp(-b*t)
        h=E*(np.cos(a*t)+(phase+b)*np.sin(a*t)/a)/(1+j*(1-E)/b)
    elif d< -1.e-6:
        a=np.sqrt(-d)
        h=((a+b+phase)*np.exp(-w*w/(b+a)*t)+(a-b-phase)*np.exp(-(b+a)*t))/(2*a)
    else:
        h=np.exp(-b*t)*(1+(phase+b)*t)
    return h*(3-3*u*h+(u*h)**2)/(3*np.maximum(.15,1-u*h)**3)

def extract(times, xyz, fresh, *, marker_s, rail):
    t=np.asarray(times,float)
    a=np.asarray(xyz,float)
    f=np.asarray(fresh)
    def fail(s):return dict(signal=s)
    if t.ndim!=1 or a.shape!=(len(t),3) or f.shape!=t.shape or len(t)<400 or not np.isfinite(a).all() or not np.isfinite(t).all() or not np.isfinite([marker_s,rail]).all() or rail<=0:
        return fail("input")
    dt=np.diff(t)
    if np.any(dt<=0) or not .008<np.median(dt)<.012:return fail('timing')
    if np.any(f!=1):return fail('stale')
    if dt.max()>.015:return fail('gap')
    if np.max(abs(a))>=rail:return fail('clipped')
    # Require a release-triggered trace, or find the initial turn near the marker.
    # Estimate noise from the final 3 s. Reject signs of an absent release.
    noise=max(.5,np.median(abs(np.diff(a[-300:,2],2)))/1.652)
    z=uniform_filter1d(a[:,2],5,mode='nearest')
    center=np.median(z[-150:])
    lo=np.searchsorted(t,marker_s-.72); hi=np.searchsorted(t,marker_s+.40)
    if hi-lo<4:return fail('marker')
    # Detect first sustained movement after a plateau if the start is before release.
    if abs(t[0]-marker_s)<=.72:
        start=0
    else:
        change=np.abs(z[lo+4:hi]-z[lo:hi-4])
        ii=np.flatnonzero(change>max(6*noise,.025*np.max(abs(z[lo:hi]-center))))
        if not len(ii):return fail('marker')
        start=lo+int(ii[0])
    x=a[start:]; t=t[start:]-t[start]
    if t[-1]<3.8:return fail('short')
    # Remove a nuisance transverse component using only observed axes.
    z=x[:,2].copy()
    early=x[:85]-np.median(x[-140:],axis=0)
    mag=early[:,2]@early[:,2]
    if mag<150*noise**2:return fail('weak')
    r=early[:,2]@early[:,:2]/mag
    transverse=uniform_filter1d(x[:,:2]-z[:,None]*r,11,axis=0)
    transverse-=np.median(transverse[-150:],axis=0)
    i=np.argmax(transverse[:350].std(0))
    side=transverse[:,i]
    side_ratio=side[:350].std()/max(noise,np.max(abs(early[:,2])))
    # Project late transverse variation off Z when it has significant power.
    if side[:350].std()>2.8*noise:
        st=slice(350,min(len(t),1100))
        sc=side[st]-side[st].mean()
        coeff=(sc@(z[st]-z[st].mean()))/(sc@sc+1e-8)
        z-=np.clip(coeff,-.55,.55)*side
    tail=np.median(z[-150:])
    s=uniform_filter1d(z,5,mode='nearest')-tail
    amp=max(abs(s[:50]))
    if amp<15*noise:return fail('weak')
    sign=1 if s[0]>0 else -1
    s=s*sign
    if s[0]<amp*.55:return fail('release')
    minima=find_peaks(-s,distance=43,prominence=max(3*noise,.002*amp))[0]
    minima=minima[(s[minima]<-max(4*noise,.001*amp)) & (t[minima]<3.3)]
    raw=0.;w0=8.7
    if len(minima)>=2 and .44<t[minima[1]]-t[minima[0]]<.95:
        a1,a2=minima[:2]
        per=t[a2]-t[a1]
        raw=np.log(s[a1]/s[a2])/per
        b0=np.clip(raw,.08,5.)
        w0=np.clip(np.hypot(2*np.pi/per,b0),7.5,12.4)
    elif len(minima) and t[minima[0]]<.7:
        b0=np.clip(np.log(amp/abs(s[minima[0]]))/t[minima[0]]*.75,.12,9)
    else:
        b0=9.
        if s[min(60,len(s)-1)]>.1*amp:b0=25.
    end=min(t[-1],max(1.3,5.6/b0)) if b0<7 else min(4.,t[-1])
    # Retain the first 0.6 s at full resolution, then decimate adaptively.
    k=np.searchsorted(t,end)
    idx=np.r_[0:60,60:k:max(1,k//370)]
    u=t[idx]
    obs=sign*z[idx]/amp
    # Allow an offset, linear drift and scale. Include a few equally spaced
    # late samples for equilibrium only when fitting a fast transient.
    if end<=4.5 and t[-1]>8:
        late=np.arange(len(t)-135,len(t),5)
        u=np.r_[u,t[late]]
        obs=np.r_[obs,sign*z[late]/amp]
    T=np.c_[np.ones(len(u)),u-u.mean()]
    T[:,1]/=np.linalg.norm(T[:,1]);T[:,0]/=np.sqrt(len(u))
    obs=obs-T@(T.T@obs)
    def residual(p):
        h=shape(u,*p)
        h-=T@(T.T@h)
        return h*((h@obs)/(h@h+1.e-18))-obs
    guess=np.array([b0,w0,0.,.02,.27])
    fit=least_squares(residual,guess,bounds=([.007,6.4,-12.,0.,-.6],[200.,14.,12.,.9,.72]),
                    ftol=1e-6,gtol=1.e-8,xtol=1e-7,max_nfev=32,x_scale='jac')
    b,w,v,j,m=fit.x
    res=fit.fun
    r2=1-(res@res)/(obs@obs+1.e-16)
    if not np.isfinite(fit.x).all() or r2<.94:return fail('shape')
    if w<=6.41 or w>=13.99:return fail('mode')
    if b<=.008 or b>=199:return fail('rate')
    sigma=np.sqrt((res@res)/max(1,len(res)-8))
    se=np.sqrt(np.maximum(0,np.diag(np.linalg.pinv(fit.jac.T@fit.jac,hermitian=True))))*sigma
    if not fit.success:return fail('convergence')
    # A monotone decay does not in general identify both free rates.
    if b>=w and (se[0]>.5*b or se[1]>.2*w):return fail('unresolved_return')
    return dict(signal='fit',beta=b,omega=w,velocity=v,j=j,nonlinearity=m,beta_se=se[0],omega_se=se[1],
              j_se=se[3],r2=r2,side_ratio=side_ratio,snr=amp/noise,window=end,
              early_rate=raw,n_minima=len(minima),start_s=times[start],regime='return' if b>=w*1.03 else ('critical' if b>.97*w else 'oscillatory'))
