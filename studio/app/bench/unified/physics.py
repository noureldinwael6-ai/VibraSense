"""Untrained, air/water-anchored inverse models for a freely decaying mechanical mode.

Only profile constants, observed waveform features and an independently supplied
density enter this calculation. No access to the simulation catalog or learned weights.
"""
from pathlib import Path
ROOT = Path(__file__).parent
import json
import numpy as np
LAWS=['layer','sphere','partition','residual']
INPUT=['status','decay','omega','decay_se','omega_se','entered_density']
def get_profile():
    return json.loads((ROOT/'profile.json').read_text())
def coeff(r,rho,o):
    # u = sqrt(dynamic cP). C=A*u^2+B*u, added mass=H+J*u.
    A=6*np.pi*r*.001
    B=6*np.pi*r*r*np.sqrt(.0005*rho*o)
    H=2*np.pi*r**3*rho/3
    J=3*np.pi*r*r*np.sqrt(.002*rho/o)
    return A,B,H,J
def anchor(c,r=None,water_shift=0.):
    r=r if r is not None else c['ball_radius']
    m=c['moving_mass'];u=np.sqrt(c['water_mu'])
    a,b,h,j=coeff(r,c['water_density'],c['air_omega'])
    S=a*u*u+b*u
    E=h+j*u
    T=2*(m+E)*(c['water_rate']+water_shift)-2*m*c['air_rate']
    if not T>S>0:raise ValueError('Water profile incompatible with assumed ball')
    return T,S,E
def solve(c,beta,omega0,rho,r=None,water_shift=0.,loss=1.):
    # Solve each branch analytically. Do not clip incompatible net drag to a floor.
    r=r if r is not None else c['ball_radius'];m=c['moving_mass']
    T,S,_=anchor(c,r,water_shift)
    a,b,h,j=coeff(r,rho,omega0)
    ratio=rho/c['water_density']
    root_ratio=np.sqrt(ratio*omega0/c['air_omega']/c['water_mu'])
    def inverse(a2,a1,a0):
        d=2*((m+h)*beta-m*c['air_rate'])/loss-a0
        e=a1-2*beta*j/loss
        # For d<=0 there is no unique positive solution on a rising branch.
        with np.errstate(invalid='ignore',divide='ignore'):
            if a2==0:u=np.where(e>0,d/e,np.nan)
            else:
                det=np.sqrt(e*e+4*a2*d)
                u=np.where(e>=0,2*d/(det+e),(det-e)/(2*a2))
            return np.where((d>0)&(u>0)&np.isfinite(u),u**2,np.nan)
    out=np.column_stack([
        inverse(0,T*root_ratio,0),
        inverse(a*T/S,b*T/S,0),
        inverse(a,b+.5*(T-S)*root_ratio,.5*(T-S)*ratio),
        inverse(a,b,(T-S)*ratio)])
    w_pred=omega0[:,None]/np.sqrt(1+(h[:,None]+j[:,None]*np.sqrt(out))/m)
    return out,w_pred
def middle(values,weights):
    # Weighted log median. Midpoint of the two central logs for an exact tie.
    order=np.argsort(values,axis=1)
    x=np.take_along_axis(values,order,axis=1)
    w=np.take_along_axis(weights,order,axis=1)
    cw=np.cumsum(w,axis=1);h=cw[:,-1]*.5
    k=(cw>=h[:,None]).argmax(axis=1);i=np.arange(len(k))
    a=x[i,k];b=x[i,np.minimum(k+1,x.shape[1]-1)]
    return np.where((np.abs(cw[i,k]-h)<1e-12)&np.isfinite(b),np.sqrt(a*b),a)
def inverse_table(b,w,rho,db,dw,c):
    """Array version of the supplied V4 diagnostic, for eligible observations only."""
    out={}
    keys=['estimate_cP','estimate_cSt','model_low','model_high','stress_low','stress_high','freq_residual_rad_s',
          'air_frequency_ratio','plausible_models','zeta','reference_drag_ratio','static_sphere_cP','air_sphere_cP']
    m=c['moving_mass'];ao=c['air_omega'];ko=np.sqrt(c['static_k']/m)
    wh=np.where(abs(w-ko)<abs(w-ao),ko,ao)
    mus,wp=solve(c,b,wh,rho)
    # Four structural hypotheses. Score by frequency compatibility but impose a floor
    # for model error from the actual air/water comparison. Common background drift
    # beyond the anchor precision limits frequency's power to distinguish viscosity.
    T,S,E=anchor(c)
    offset=c['water_omega']-ao/np.sqrt(1+E/m)
    sigma=np.sqrt(dw**2+c['water_omega_sd']**2+offset**2)
    delta=np.abs(w[:,None]-wp)
    residual=np.min(np.where(np.isfinite(delta),delta,np.inf),axis=1)
    # Heavy-tailed frequency score avoids a Gaussian winner on mismatched rigs.
    weight=np.where(np.isfinite(mus),1/(1+(delta/(1.5*sigma[:,None]))**2),0.)
    est=middle(mus,weight)
    # A separate, explicit fixed-geometry hypothesis. Choose the candidate
    # requiring the smallest frequency shift without assuming simulator labels.
    # The inferred mass can independently invert the reactive term if positive.
    _,_,hm,jm=coeff(c['ball_radius'],rho,wh)
    mass_shift=m*((wh/w)**2-1)-hm
    mass_only=np.where(mass_shift>0,(mass_shift/jm)**2,np.nan)
    signal=mass_shift/(2*m*wh**2/w**3*sigma)
    idx=np.arange(len(w))
    rank=np.where(np.isfinite(delta),delta,np.inf)
    k=np.argmin(rank,axis=1)
    best=mus[idx,k]
    expected=wp[idx,k]
    # Fixed setup is a separate scenario, never override a lack of resolution.
    # Cross-check compatibility with the observed water reproducibility floor.
    allowed=(wh==ao)&(residual<=3*sigma)&(b/w<=.55)&(db<=.18*b)
    out['matched_law']=np.where(np.isfinite(best),np.array(LAWS)[k],'')
    for nm,z in [('inertia_cP',mass_only),('broad_cP',est),('fixed_cP',best),
                 ('fixed_cSt',1000*best/rho),('conditional_cP',np.where(allowed,best,np.nan)),
                 ('omega_pred',expected),('mass_signal_sd',signal),('fixed_freq_diff',residual),
                 ('repeatability_floor',sigma)]:
        out[nm]=np.where(np.isfinite(z),z,np.nan)
    # One-at-a-time stress envelope. These are engineering perturbations, not CIs.
    def extremes(x):
        return np.min(np.where(np.isfinite(x),x,np.inf),axis=1),np.max(np.where(np.isfinite(x),x,-np.inf),axis=1)
    lo,hi=extremes(mus)
    # Continuous drag mixtures span the intervals between the individual
    # solutions when two loss laws straddle the measured damping. Infer
    # viscosity via the reactive part only if the shift clears local noise.
    # A dry-rate floor of 0.002 rad/s covers the fitted air subwindows.
    local_err=np.hypot(dw,.002)
    local_signal=mass_shift/(2*m*wh**2/w**3*local_err)
    bound=np.clip(mass_only,lo,hi)
    fitted=wh/np.sqrt(1+(hm+jm*np.sqrt(bound))/m)
    mismatch_mass=np.abs(w-fitted)/local_err
    usable=(local_signal>2)&(mismatch_mass<3)&allowed
    physical=np.where(usable,bound,est)
    route=np.where(usable,np.where((mass_only<lo)|(mass_only>hi),'boundary','inertia'),'broad')
    # This is a model diagnostic even if the local fit is exceptionally precise.
    out['route']=route
    for nm,z in [('physics_cP',physical),('physics_cSt',physical*1000/rho),
                 ('local_signal',local_signal),('mass_mismatch_sd',mismatch_mass),
                 ('resolved_cP',np.where(usable,bound,np.nan))]:
        out[nm]=np.where(np.isfinite(z),z,np.nan)
    lower,upper=lo.copy(),hi.copy()
    dp=np.maximum(np.abs(db),c['water_rate_sd'])
    def add(z):
        nonlocal lower,upper
        l,h=extremes(z);lower=np.minimum(lower,l);upper=np.maximum(upper,h)
    for sign in [-1,1]:
        add(solve(c,b+sign*dp,wh,rho)[0])
        add(solve(c,b,wh,rho*(1+sign*.05))[0])
        add(solve(c,b,wh,rho,loss=1+sign*.15)[0])
        add(solve(c,b,wh,rho,water_shift=sign*c['water_rate_sd'])[0])
    add(solve(c,b,wh,rho,r=.0068)[0])
    # Alternative stiffness / equal-volume radius are sensitivities, not measurements.
    air=solve(c,b,np.full_like(w,ao),rho)[0]
    static=solve(c,b,np.full_like(w,ko),rho)[0]
    count=np.sum(np.isfinite(mus),axis=1)
    for k,z in zip(LAWS,mus.T):out[k]=z
    for k,z in zip(keys,[est,est*1000/rho,lo,hi,lower,upper,residual,w/ao,count,b/w,
                        (b-c['air_rate'])/(c['water_rate']-c['air_rate']),static[:,1],air[:,1]]):
        out[k]=np.where(np.isfinite(z),z,np.nan)
    mismatch=(residual>3*sigma)|(wh!=ao)
    invalid=~np.isfinite(est)|(count<2)
    warning=np.full(len(b),'',dtype=object)
    for rule,label in [(count<4,'incompatible_branch'),(hi>lo*2,'model_disagreement'),(upper>lower*4,'sensitivity'),
                       (mismatch,'setup_or_frequency'),(b/w>.55,'strong_damping'),(dp>.18*b,'rate_uncertain')]:
        warning[rule]=warning[rule]+label+' '
    out['warning']=[s.strip() for s in warning]
    out['decision']=np.where(invalid,'no_solution',np.where(warning=='','provisional','ambiguous'))
    for k in ['estimate_cP','estimate_cSt','fixed_cP','fixed_cSt','conditional_cP','broad_cP','physics_cP','physics_cSt','resolved_cP']:
        out[k][invalid]=np.nan
    return out
