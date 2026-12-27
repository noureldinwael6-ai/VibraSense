"""Reduced-order VibraSense digital twin. Units SI internally. NumPy + Numba.
Scenario ensemble, not a probability distribution. No physical calibration claimed.
"""
import json, math, os
from pathlib import Path
import numpy as np
from numba import njit, prange, set_num_threads, get_num_threads
from .analysis_v5 import FIT, SCENARIOS as OLD, water_props
ROOT=Path(__file__).resolve().parents[1]
set_num_threads(min(4,get_num_threads()))
MODEL_VERSION='6.0-ensemble-1'

def scenarios():
    base=[]
    for s in OLD:
        base.append(dict(s, family='water-conditioned v5',cubic=0.,drag_law=0,mem_frac=0.,mem_tau=.08,stretch_factor=1.,density_factor=1.,initial_v=0.,sweep_mm=s['ref_stretch_mm']))
    ref=base[0];out=list(base)
    def add(name,**kw):
        p=dict(ref,**kw);p.update(id='S%03d'%len(out),family=name);out.append(p)
    # Isolate parameters around a common model, then combine via stratified designs.
    for key,vals in [('k',[3.,4.5,5.5,8.5,10.,12.]),('m0',[.055,.065,.08,.1]),('radius_m',[.006,.01,.018,.022]),('drag_factor',[.6,1.5,3.,6.]),('fc',[0.,.003,.015,.035,.07]),('c0',[0.,.005,.035,.08]),('added',[0.,.25,.75,1.]),('history',[0.25,.6,1.]),('cubic',[-.15,.15,.4]),('mem_frac',[.5,1.]),('mem_tau',[.025,.2]),('stretch_factor',[.9,1.1]),('density_factor',[.95,1.05]),('initial_v',[-.06,.06])]:
        for val in vals:add('one-factor '+key,**{key:val},**({'history':.7} if key in ('mem_frac','mem_tau') else {}),**({'mem_frac':.7} if key=='mem_tau' else {}))
    add('continuous drag correlation',drag_law=1)
    # Independent, physically plausible apparatus variations, no water fit constraint.
    rng=np.random.default_rng(61210);n=32;u=np.column_stack([(rng.permutation(n)+.5)/n for _ in range(15)])
    for i,z in enumerate(u):
        add('joint apparatus sensitivity',k=3+9*z[0],m0=.055+.045*z[1],radius_m=.006+.016*z[2],added=z[3],drag_factor=.6*(6/.6)**z[4],fc=.045*z[5],c0=.075*z[6],history=z[7],cubic=-.15+.55*z[8],mem_frac=z[9],mem_tau=.025+.175*z[10],stretch_factor=.9+.2*z[11],density_factor=.95+.1*z[12],initial_v=-.06+.12*z[13],drag_law=int(i%2),sweep_mm=5+40*z[14])
    # Extra water-informed cases: preserve the measured natural frequency but vary coefficients,
    # drag correlation, memory, release, and nominal unknown reference geometry.
    n=24;u=np.column_stack([(rng.permutation(n)+.5)/n for _ in range(11)])
    for i,z in enumerate(u):
        k=5.5+3*z[0];A=(10+30*z[1])*.001;r=(8+12*z[2])*.001;am=.2+.6*z[3];T=15+15*z[4];mu0,rho0=water_props(T);mu0*=.001
        mw=k/FIT['omega0_rad_s']**2;m0=mw-am*rho0*4*np.pi*r**3/3
        if not .045<=m0<=.105:continue
        # reference fit quadratic term: K A / m. Effective wall/shape multiplier, NOT literal confinement.
        K=FIT['quadratic_norm']*mw/A*(.65+.7*z[5]);drag=K/(.5*.44*rho0*np.pi*r*r)
        h=z[6];ch=h*6*np.pi*mu0*r*r*np.sqrt(rho0*FIT['omega0_rad_s']/(2*mu0));c=max(0.,FIT['gamma_per_s']*mw*(.5+1.5*z[7])-ch)
        add('joint water-informed',k=k,m0=m0,radius_m=r,added=am,drag_factor=drag,c0=c,fc=FIT['friction_norm_per_s2']*mw*A*(.3+1.4*z[8]),history=h,mem_frac=z[9],mem_tau=.035+.12*z[10],cubic=.15*(2*z[5]-1),drag_law=i%2,ref_stretch_mm=A*1000,ref_temp_C=T,sweep_mm=5+40*z[1])
    return out
SCENARIOS=scenarios()
KEYS=['radius_m','k','m0','added','drag_factor','c0','fc','history','cubic','drag_law','mem_frac','mem_tau','stretch_factor','density_factor','initial_v']

def matrix(S):return np.array([[s[k] for k in KEYS] for s in S],dtype=np.float64)

@njit(cache=True,inline='always')
def deriv(u,v,z,sg,w2,k3,gm,gh,fr,lin,qu,recoef,law,mem,tau):
    re=recoef*abs(v)
    if law==0:
        drag=lin*(1+.15*re**.687)*v if re<=1000 else qu*abs(v)*v
    else:
        # Clift-Gauvin, continuous extension of Stokes / Schiller-Naumann.
        drag=lin*(1+.15*re**.687)*v
        if re>1e-12:drag+=qu*(.42/.44)/(1+42500/re**1.16)*abs(v)*v
    return -w2*u-k3*u*u*u-gm*v-gh*((1-mem)*v+mem*z)-fr*sg-drag,(v-z)/tau

@njit(cache=True)
def one(p,mu_cp,rho,Amm,N,dtout,base_step):
    r,k,m0,ca,wall,c0,fc,h,cubic,law,mem,tau,ascl,rscl,vi=p
    A=Amm*.001*ascl;rho*=rscl;mu=mu_cp*.001;V=4*np.pi*r**3/3;m=m0+ca*rho*V;w2=k/m;k3=w2*cubic*(A/.035)**2
    ch=h*6*np.pi*mu*r*r*math.sqrt(rho*math.sqrt(w2)/(2*mu));gm=c0/m;gh=ch/m;fr=fc/(m*A);lin=wall*6*np.pi*mu*r/m;qu=wall*.5*.44*rho*np.pi*r*r*A/m;recoef=2*r*rho*A/mu
    # RK4 step limited by drag slope and the relaxation time, plus max step.
    vlim=1.5*math.sqrt(w2+abs(k3))+abs(vi/A)
    stiffness=gm+gh+lin*(1+.254*min(recoef*vlim,2e5)**.687)+2*qu*vlim+1/tau
    sub=max(1,int(math.ceil(dtout/min(base_step,.8/max(stiffness,1.)))));dt=dtout/sub
    u=1.;v=vi/A;z=0.;Y=np.empty(N,np.float32);Y[0]=1.;peak=abs(v)*A;maxen=0.;e0=.5*v*v+.5*w2*u*u+.25*k3*u**4;prev=e0
    for j in range(1,N):
        for _ in range(sub):
            restoring=-w2*u-k3*u*u*u-gh*mem*z
            if abs(v)<1e-9 and abs(restoring)<=fr:
                v=0.;z*=math.exp(-dt/tau);continue
            sg=1. if v>1e-9 else -1. if v<-1e-9 else np.sign(restoring)
            a1,b1=deriv(u,v,z,sg,w2,k3,gm,gh,fr,lin,qu,recoef,law,mem,tau)
            v2=v+.5*dt*a1;a2,b2=deriv(u+.5*dt*v,v2,z+.5*dt*b1,sg,w2,k3,gm,gh,fr,lin,qu,recoef,law,mem,tau)
            v3=v+.5*dt*a2;a3,b3=deriv(u+.5*dt*v2,v3,z+.5*dt*b2,sg,w2,k3,gm,gh,fr,lin,qu,recoef,law,mem,tau)
            v4=v+dt*a3;a4,b4=deriv(u+dt*v3,v4,z+dt*b3,sg,w2,k3,gm,gh,fr,lin,qu,recoef,law,mem,tau)
            un=u+dt*(v+2*v2+2*v3+v4)/6;vn=v+dt*(a1+2*a2+2*a3+a4)/6;zn=z+dt*(b1+2*b2+2*b3+b4)/6
            if vn*sg<0 and abs(v)>1e-9:
                frac=abs(v)/(abs(v)+abs(vn)+1e-20);turn=u+.5*v*dt*frac;rem=dt*(1-frac);rest=-w2*turn-k3*turn**3-gh*mem*zn;ar=np.sign(rest)*max(0.,abs(rest)-fr);un=turn+.5*ar*rem*rem;vn=ar*rem
            u,v,z=un,vn,zn;peak=max(peak,abs(v)*A)
            en=.5*v*v+.5*w2*u*u+.25*k3*u**4+.5*gh*mem*tau*z*z
            maxen=max(maxen,(en-prev)/max(e0,1e-12));prev=en
        Y[j]=u
    return Y,peak,2*r*rho*peak/mu,m,maxen

@njit(cache=True,parallel=True)
def batch(P,mu,rho,A,N,dtout,base_step):
    Y=np.empty((len(mu),N),np.float32);F=np.empty((len(mu),4))
    for i in prange(len(mu)):
        y,v,re,m,e=one(P[i],mu[i],rho[i],A[i],N,dtout,base_step);Y[i]=y;F[i,0]=v;F[i,1]=re;F[i,2]=m;F[i,3]=e
    return Y,F

def run_cases(P,mu,rho,A,seconds=15.,dtout=.025,base_step=.0025):
    P=np.ascontiguousarray(P,dtype=np.float64);mu,rho,A=(np.ascontiguousarray(np.asarray(x,dtype=np.float64)) for x in (mu,rho,A));N=int(round(seconds/dtout))+1
    if not(len(P)==len(mu)==len(rho)==len(A)) or not np.isfinite(P).all() or not np.isfinite([mu,rho,A]).all() or np.any(mu<=0) or np.any(mu>10000) or np.any(rho<=0) or np.any(A<=0):raise ValueError('Invalid simulation parameters')
    Y,F=batch(P,mu,rho,A,N,float(dtout),float(base_step))
    if not np.isfinite(Y).all() or not np.isfinite(F).all() or np.max(abs(Y))>3:raise ValueError('Unstable numerical trajectory')
    return np.arange(N)*dtout,Y,F

def simulate(mu_cp,rho,amplitude_mm,scenario_ids=None,seconds=15.,dtout=.02,steps_override=None):
    S=[s for s in SCENARIOS if scenario_ids is None or s['id'] in scenario_ids];mus=np.atleast_1d(mu_cp).astype(float);dens=np.broadcast_to(np.asarray(rho,float),mus.shape)
    if not S:raise ValueError('No scenarios')
    p=np.repeat(matrix(S),len(mus),axis=0);mu=np.tile(mus,len(S));d=np.tile(dens,len(S));a=np.full(len(mu),amplitude_mm)
    t,Y,_=run_cases(p,mu,d,a,seconds,dtout,base_step=.0025 if steps_override is None else dtout/steps_override)
    return t,Y,[(s['id'],float(v),float(r)) for s in S for v,r in zip(mus,dens)]
