"""Obtain envelope decay and natural frequency from motion alone. No catalog or simulator imports."""
import numpy as np
from ..v3.waveform import extract
from ..xyz_fit import fit_xyz
import warnings

def harmonic(data,release,air_hz):
    t,x,good=data
    fits=[]
    for offset in (2,3,4,5,6):
        start=release+offset
        tail=x[(t>=start)&(t<start+12)]
        if len(tail)<1150:continue
        noise=np.maximum(1,np.median(np.abs(np.diff(tail,2,axis=0)),axis=0)/1.652)
        if np.max(tail[:100].std(axis=0)/noise)<4:continue
        try:
            f=fit_xyz(t,x,good,release_s=release,offset=offset)
        except (ValueError,RuntimeError,np.linalg.LinAlgError,FloatingPointError):continue
        b=f['decay_per_s'];hz=f['midpoint_hz'];r2=f['standardized_r2']
        if abs(hz/air_hz-1)<.08 and .025<b<1.5 and r2>.70:
            fits.append([b,hz,r2])
    if len(fits)<3:return dict(status='insufficient_agreement',windows=len(fits))
    vals=np.array(fits);b,hz,r2=np.median(vals,axis=0)
    if np.ptp(vals[:,1])>.05 or np.ptp(vals[:,0])>.4*b:
        return dict(status='unstable_mode',windows=len(fits))
    return dict(status='observable',path='harmonic',decay=b,omega=np.hypot(2*np.pi*hz,b),
                decay_se=np.std(vals[:,0]),omega_se=2*np.pi*np.std(vals[:,1]),fit_r2=r2,
                windows=len(fits),lateral=np.nan,curved=False,regime='oscillatory')

def observe(times,xyz,fresh,*,release_s,rail,air_hz,precomputed=None):
    if release_s is None:return dict(status='missing_release')
    t,x,ok=np.asarray(times,float),np.asarray(xyz,float),np.asarray(fresh)
    if t.ndim!=1 or x.shape!=(len(t),3) or ok.shape!=t.shape or len(t)<400:return dict(status='shape_or_length')
    if not (ok==1).all():return dict(status='stale')
    if not np.isfinite(x).all() or not np.isfinite(t).all() or not np.isfinite([release_s,rail,air_hz]).all() or rail<=0:return dict(status='invalid')
    if not t[0]-.31<=release_s<=t[-1]-3.8:return dict(status='marker_outside_record')
    dt=np.diff(t)
    if dt.min()<=0 or dt.max()>.015 or not .008<np.median(dt)<.012:return dict(status='timing')
    if np.max(np.abs(x))>=rail:return dict(status='clipped')
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',RuntimeWarning)
        try:
            early=precomputed if precomputed is not None else extract(t,x,ok,marker_s=release_s,rail=rail)
        except (ValueError,RuntimeError,np.linalg.LinAlgError,FloatingPointError):
            early=dict(signal='numerics')
        if early['signal']=='fit':
            b,w,j=early['beta'],early['omega'],early['j']
            resolved=(early['snr']>=20 and early['r2']>=.99 and early['side_ratio']<.16
                      and 7.35<w<12.95 and early['omega_se']<.45 and early['beta_se']<.25*b
                      and abs(early['velocity'])<4 and j<.895)
            if resolved:
                if b>=.97*w:return dict(status='no_resolved_oscillation')
                # Secant decay over 3–9 s of the fitted amplitude model.
                # Never extrapolate an unresolved large curvature onto a rapid transient.
                curved=j>max(.015,3*early['j_se'])
                if curved:
                    correction=(np.log1p(j*(-np.expm1(-9*b))/b)-np.log1p(j*(-np.expm1(-3*b))/b))/6
                else:
                    correction=.4*j
                return dict(status='observable',path='transient',decay=b+correction,omega=w,
                           decay_se=early['beta_se'],omega_se=early['omega_se'],fit_r2=early['r2'],
                           windows=1,lateral=early['side_ratio'],curved=bool(curved),regime=early['regime'])
        if early['signal'] in ('unresolved_return','weak','convergence','mode','release','rate'):
            return dict(status=early['signal'])
        late=harmonic((t,x,ok),release_s,air_hz)
        late['first_fit']=early.get('signal')
        return late
