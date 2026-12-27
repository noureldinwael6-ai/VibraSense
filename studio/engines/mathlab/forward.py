"""Selected MathLab Core functions. Origin and revisions in tools/m2/import_research.py."""
import numpy as np
from numba import njit,prange
PARAM_NAMES=['mu_Pas','rho_kgm3','mass_kg','k_Nm','radius_m','vessel_radius_m','rod_length_m','rod_radius_m','c0_Nsm','amplitude_m','history_scale','steady_scale','added_scale','coulomb_N','cubic_Nm3','drive_N','shear_index','shear_tau_s','end_wall_factor']
DEFAULT=dict(mass_kg=.0515,k_Nm=13.,radius_m=.009,vessel_radius_m=.040,rod_length_m=.035,rod_radius_m=.00035,c0_Nsm=.012,amplitude_m=.0015,history_scale=1.,steady_scale=1.,added_scale=1.,coulomb_N=0.,cubic_Nm3=0.,drive_N=0.,shear_index=1.,shear_tau_s=.15,end_wall_factor=1.)

def params(mu,rho,**kwargs):
    d=dict(DEFAULT,mu_Pas=mu,rho_kgm3=rho); d.update(kwargs)
    return np.array([d[n] for n in PARAM_NAMES],float)

def kernel(dt,n=32,tmax=18):
    # 1/sqrt(pi*t) = integral exp(-lambda*t)/(pi*sqrt(lambda)) dlambda.
    # log midpoint quadrature; integrate fastest tail to account for first interval.
    edges=np.geomspace(1e-7/tmax,1e5/dt,n+1)
    lam=np.sqrt(edges[1:]*edges[:-1]); weights=2*(np.sqrt(edges[1:])-np.sqrt(edges[:-1]))/np.pi
    e=np.exp(-lam*dt); b=-np.expm1(-lam*dt)/(lam*dt)
    return lam,weights,e,b

@njit(cache=True,parallel=True)
def _simulate(p,dt,skip,nout,w,e,b,diagnostics=False,stokes=False):
    n=p.shape[0]; nmem=len(w); xs=np.empty((n,nout),np.float32); vs=np.empty((n,nout),np.float32); rem=np.empty(n); wall=np.empty(n)
    memory=np.zeros((n,nout if diagnostics else 0))
    wb=0.
    for l in range(nmem): wb+=w[l]*b[l]
    for j in prange(n):
        mu,rho,m,k,r,rv,L,rr,c0,A,hs,ss,ads,fr,k3,force,ni,tau,ew=p[j]
        lam=min(r/rv,.48); W=1/(1-2.1044*lam+2.0888*lam**3-.948*lam**5); wall[j]=W
        volume=4*np.pi*r**3/3.; M=m+ads*.5*rho*volume
        # slender axial cylinder drag approximation; wet magnet/rod uncertainty is swept
        rodcoeff=2*np.pi*L/max(np.log(max(2*L/rr,2.))-0.5,0.6) if L>0 else 0.
        x=A; v=0.; q=np.zeros(nmem); remax=0.; xs[j,0]=x; vs[j,0]=v
        for i in range(1,(nout-1)*skip+1):
            # effective viscosity for shear-thinning stress tests only (not a validated constitutive model)
            muv=mu*(1+(tau*abs(v)/r)**2)**((ni-1)/2)
            Re=2*r*rho*abs(v)/muv; remax=max(remax,Re)
            corr=drag_correction(Re,stokes)
            c=c0+6*np.pi*muv*r*W*ss*ew*corr+rodcoeff*muv+fr/max(abs(v),.0002)
            H=6*np.pi*r*r*np.sqrt(rho*muv)*hs
            mem=0.
            for l in range(nmem): mem+=w[l]*(1+e[l])*q[l]
            K=k+k3*x*x
            # trapezoidal mass, stiffness, drag; exact exponential memory update assuming constant acceleration per step
            dv=(-K*(x+dt*v/2)-c*v-H*mem/2+force*np.sin(2*np.pi*1.4*(i-.5)*dt))/(M/dt+K*dt/4+c/2+H*wb/2)
            for l in range(nmem): q[l]=e[l]*q[l]+b[l]*dv
            x+=dt*(v+dv/2); v+=dv
            if i%skip==0:
                xs[j,i//skip]=x; vs[j,i//skip]=v
                if diagnostics:
                    memory[j,i//skip]=H*np.dot(w,q)
        rem[j]=remax
    return xs,vs,rem,wall,memory

def simulate(p,seconds=12,fs=100,substeps=4,nmem=32):
    p=np.atleast_2d(np.asarray(p,float)); dt=1/(fs*substeps)
    _,w,e,b=kernel(dt,nmem,max(seconds,18))
    x,v,re,wall,_=_simulate(p,dt,substeps,round(seconds*fs)+1,w,e,b)
    return np.arange(x.shape[1])/fs,x,v,re,wall


def simulate_with_memory(p,seconds,fs,substeps,nmem,stokes=False):
    dt=1/(fs*substeps)
    _,w,e,b=kernel(dt,nmem,max(seconds,18))
    x,v,re,wall,memory=_simulate(np.atleast_2d(p),dt,substeps,round(seconds*fs)+1,w,e,b,True,stokes)
    return np.arange(x.shape[1])/fs,x,v,re,wall,memory


@njit(cache=True)
def drag_correction(re,stokes=False):
    if stokes:
        return 1.
    return 1+.15*re**.687 if re<=1000 else .44*re/24

def profile_params(mu,rho,profile,A,**overrides):
    d={k:float(profile[k]) for k in PARAM_NAMES if k not in ('mu_Pas','rho_kgm3','amplitude_m') and k in profile}
    d.update(overrides); return params(mu,rho,amplitude_m=A,**d)

def magnetic(u,curvature,cubic=0.):
    return (u+curvature*u*u+cubic*u*u*u)/(1+curvature+cubic)

def interp_library(lib,rho,A):
    rhos=lib['rho'];amps=lib['stroke_mm'];waves=lib['waves'];i=np.clip(np.searchsorted(rhos,rho)-1,0,len(rhos)-2);j=np.clip(np.searchsorted(amps,A)-1,0,len(amps)-2);u=(rho-rhos[i])/(rhos[i+1]-rhos[i]);v=(A-amps[j])/(amps[j+1]-amps[j]);return (1-u)*(1-v)*waves[:,i,j]+u*(1-v)*waves[:,i+1,j]+(1-u)*v*waves[:,i,j+1]+u*v*waves[:,i+1,j+1]

def match(y,diag,lib,allowed=None):
    # Interpolated full normalized release waveform. Model compatibility set, not statistical CI.
    W=interp_library(lib,diag['density'],diag['stroke_mm']); mu=lib['mu_cP']; ids=lib['profile_id'];
    if allowed is not None:
        keep=np.isin(ids,allowed);W=W[keep];ids=ids[keep]
    if not len(W):raise ValueError('No physical profiles match reference data')
    e=np.mean((W-y[None,None,:])**2,axis=2); ii,jj=np.unravel_index(np.argmin(e),e.shape);best=np.sqrt(e[ii,jj]);
    # 0.04 normalized amplitude is an engineering tolerance, not empirically established uncertainty.
    # Absolute fit gate is comparable to prior water fit's ~0.058 normalized residual, but different method.
    close=e<=e[ii,jj]+.04**2;idx=np.where(close);lo=float(mu[idx[1].min()]);hi=float(mu[idx[1].max()]);f=list(diag['flags'])
    if best>.075:f.append('MODEL_MISMATCH')
    if hi/lo>2:f.append('AMBIGUOUS')
    if lo==mu[0] or hi==mu[-1]:f.append('SEARCH_BOUNDARY')
    # no candidate can become calibrated solely by using simulated data
    return dict(closest_mu_cP=float(mu[jj]),compatible_lo_cP=lo,compatible_hi_cP=hi,compatible_ratio=hi/lo,best_profile=int(ids[ii]),rmse=float(best),compatible_profiles=int(len(np.unique(idx[0]))),status='VIRTUAL_CANDIDATE' if not f else '|'.join(f),profile_scores=np.sqrt(e.min(1)))

def learn_references(lib,refs,max_rmse=.075):
    """Keep profiles jointly compatible with independent reference liquids (known mu, rho, stroke).
    refs=[dict(y=161 release-aligned normalized samples, mu_cP=..., density=..., stroke_mm=...)].
    Do not reuse the blind validation liquid as a training reference. Empty result means model failed.
    """
    ids=lib['profile_id'];scores=[]
    for r in refs:
        if not lib['mu_cP'][0]<=r['mu_cP']<=lib['mu_cP'][-1]:raise ValueError('Reference outside viscosity grid')
        W=interp_library(lib,r['density'],r['stroke_mm']);m=lib['mu_cP'];j=np.clip(np.searchsorted(m,r['mu_cP'])-1,0,len(m)-2);u=np.log(r['mu_cP']/m[j])/np.log(m[j+1]/m[j]);wave=(1-u)*W[:,j]+u*W[:,j+1];scores.append(np.sqrt(np.mean((wave-np.asarray(r['y']))**2,axis=1)))
    if not scores:return ids,np.empty((0,len(ids)))
    scores=np.array(scores);return ids[np.all(scores<=max_rmse,axis=0)],scores
