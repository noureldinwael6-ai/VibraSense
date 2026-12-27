"""Selected MathLab Core functions. Origin and revisions in tools/m2/import_research.py."""
import numpy as np
from scipy.signal import savgol_filter,fftconvolve
from scipy.ndimage import median_filter
MU=np.geomspace(.35,15000,121);DT=.01;T=np.arange(801)*DT
# Weak-form integration using compact polynomial test functions over 0.18-0.28 s half widths.
def tests():
    q=[];qq=[]
    for h in [.18,.28]:
        for c in np.arange(h+.03,6.8-h,.15):
            z=(T-c)/h;v=np.zeros(len(T));v2=v.copy();a=abs(z)<1;v[a]=(1-z[a]**2)**3;v2[a]=(-6+36*z[a]**2-30*z[a]**4)/h**2;q.append(v*DT);qq.append(v2*DT)
    return np.array(q).T,np.array(qq).T
PH,PH2=tests();H=2/np.sqrt(np.pi)*(np.sqrt(np.arange(1,801)*DT)-np.sqrt(np.arange(800)*DT))
def inverse_poly(y,a,b):
    u=np.clip(y,-1.4,1.4).copy()
    for _ in range(12):
        z=u+a*(u*u-u)+b*(u**3-u)-y;der=1-a-b+2*a*u+3*b*u*u;u=np.clip(u-z/np.maximum(der,.08),-1.45,1.45)
    return u

def extract(raw,mask,t,refs,p):
    r,h,n=refs;d=h-r;chord=np.dot(d,d);ok=~mask;tt=t[ok];y=(raw[ok]-r)@d/chord;raw_res=y-savgol_filter(y,9,2);jump=float(np.max(abs(raw_res[8:-8]))) if len(raw_res)>20 else np.inf
    y0=np.interp(T,tt,median_filter(y,3));qa=((n-r)@d/chord+1)/2;qb=p['cubic_sensor']/(1+p['curvature']+p['cubic_sensor']);qa=np.clip(qa,-.45,.30);qb=np.clip(qb,-.18,.20)
    u=inverse_poly(y0,qa,qb);z=savgol_filter(u,11,3);v=savgol_filter(u,13,3,deriv=1,delta=DT);v[0]=0;acc=np.diff(v)/DT;hist=np.r_[0,fftconvolve(acc,H,mode='full')[:800]]
    # Flags do not use scenario labels. An offset with quiet tail may also be a slow relaxation, so label ambiguous.
    flag=[]
    if jump>.032:flag.append('STEP_OR_SPIKE')
    if abs(np.median(y0[-50:]))>.065 and np.std(y0[-50:])<.01:flag.append('TAIL_OFFSET_OR_SLOW_RELAXATION')
    if np.max(abs(u+a0(qa,qb,u)-y0))>.02:flag.append('MAGNETIC_INVERSE_RESIDUAL')
    return y0,z,v,hist,qa,qb,'|'.join(flag) or 'PASS',jump

def a0(a,b,u):return a*(u*u-u)+b*(u**3-u)

def physical_grid(z,v,hist,p,rho,A,MU=MU,profiles=False,alternative=False):
    r=p['radius_m'];rv=p['vessel_radius_m'];lam=min(r/rv,.48);wall=p['end_wall_factor']/(1-2.1044*lam+2.0888*lam**3-.948*lam**5);M=p['mass_kg']+p['added_scale']*.5*rho*4*np.pi*r**3/3;k=p['k_Nm'];k3=p['cubic_Nm3'];c0=p['c0_Nsm'];L=p['rod_length_m'];rr=p['rod_radius_m'];rod=2*np.pi*L/max(np.log(max(2*L/rr,2))-.5,.6);fr=p['coulomb_N'];m=MU[:,None]/1000;Re=2*r*rho*abs(v[None,:])*A/m;corr=np.where(Re<=1000,1+.15*np.minimum(Re,1000)**.687,.44*Re/24)
    if alternative: corr=1+.15*Re**.687+.42*Re/24/(1+42500/np.maximum(Re,1e-12)**1.16)
    # Actual forces divided by release amplitude (N/m); fluid history force linear unsteady approximation.
    linear=(c0+rod*m)*v[None,:]+fr/A*np.clip(v[None,:]*A/.0002,-1,1)
    steady=6*np.pi*m*r*wall*p['steady_scale']*corr*v[None,:];memory=6*np.pi*r*r*np.sqrt(rho*m)*p['history_scale']*hist[None,:]
    other=k*z+k3*A*A*z**3;target=M*(z@PH2)+other@PH;f=linear+steady;w0=target+f@PH;w1=w0+memory@PH
    # weighted weak residual, robust Huber-like log1p to reduce effect of noisy tails and short discontinuities
    weak0=np.mean(np.log1p((w0/.05)**2),axis=1);weak1=np.mean(np.log1p((w1/.05)**2),axis=1)
    energy=.5*M*v*v+.5*k*z*z+.25*k3*A*A*z**4;edges=np.arange(5,781,20);ev=energy[edges[1:]]-energy[edges[:-1]];power=(f+memory)*v[None,:];integ=np.c_[np.zeros(len(MU)),np.cumsum(.5*(power[:,1:]+power[:,:-1])*DT,axis=1)];energy_res=ev[None,:]+integ[:,edges[1:]]-integ[:,edges[:-1]];energy_loss=np.mean(np.log1p((energy_res/.04)**2),axis=1)
    if profiles: return weak0,weak1,energy_loss
    return MU[np.argmin(weak0)],MU[np.argmin(weak1)],MU[np.argmin(energy_loss)],float(np.min(weak1))
