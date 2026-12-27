"""Randomized rig families from trials38 and draws36 with private residual templates."""
import hashlib
import io
from functools import lru_cache
from pathlib import Path
import sys

import numpy as np
from scipy.interpolate import PchipInterpolator

from .wave import DRY
from .. import storage


def location():
    base=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else storage.ROOT.parent
    return next((p for d in (base,base.parent,storage.HOME) if (p:=d/"Private shift.npz").is_file()),None)


@lru_cache(maxsize=1)
def load(path):
    if not path or path.stat().st_size>3000000:
        raise ValueError("Private residual templates unavailable. Select the independent shifted setup.")
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=Path(__file__).with_name("shift.sha256").read_text().strip():
        raise ValueError("Private residual templates have changed.")
    with np.load(io.BytesIO(data),allow_pickle=False) as z:
        return {k:z[k] for k in z.files}


def params(sector,rng,bank):
    panel=[['C2','C3','C4','C5','C7'],['O1','O2','O3','O4','O5'],['M1','M3','M4','M5']]
    distinct=[['W1','W3'],['S2'],['A1','A2','A4','A5']]
    mixed=[['W1','W3','C2','C5'],['S2','O1','O2','O3','O4','O5'],['A1','A2','A4','A5','M1','M3','M4','M5']]
    def centers(groups):
        return np.array([np.median([bank["fit"+k][0] for k in group]) for group in groups])
    groups=panel
    center=centers(panel)
    if sector==2:
        groups=distinct
        center=centers(distinct)
    if sector>=4:
        groups=mixed
        a=rng.uniform(.05,.95) if sector==5 else rng.uniform(-.05,1.05)
        center=np.exp((1-a)*np.log(center)+a*np.log(centers(distinct)))
    columns="loss w h p c j g ux uy uz amp origin0 origin1 origin2".split()
    info={k:dict(zip(columns,bank['fit'+k])) for group in groups for k in group}
    return groups,info,center


def response(sector,t,b,w,p,h,c,j):
    u=t.clip(0)
    phase=np.sqrt(max(1.e-6,w*w-b*b))*u
    def oscillation(theta):
        return np.exp(-b*u)*(np.cos(theta)+p*np.sin(theta))
    if sector in (1,3):
        z=oscillation(phase+c*(1-np.exp(-1.45*u)))/(1+j*(1-np.exp(-1.25*u)))
        return z*(1+1.53*h*z+2*h*h*z*z+.25*h*z**3)/(1+1.78*h+2*h*h)
    if sector==4:
        z=oscillation(phase+c*u/(u+.44))/(1+j*u/(1+.77*u))
        mag=1.09*h
        return (np.maximum(1-mag*z,.20)**(-2.65)-1)/((1-mag)**(-2.65)-1) if abs(mag)>.00001 else z
    if sector==5:
        z=oscillation(phase+c*np.tanh(1.9*u))/(1+j*(1-np.exp(-1.18*u)))
        return z*((1.-1.57*h)/np.maximum(1-1.57*h*z,.21))**1.32
    angle=phase+c*(1-np.exp(-2*u))
    z=np.exp(-b*u-j*(1-np.exp(-u)))*(np.cos(angle)+p*np.sin(angle))
    return z*(3-3*h*z+(h*z)**2)/(3-3*h+h*h)/np.maximum(1.-h*z,.23)**3*(1-h)**3


def panel(j,check):
    bank=load(location())
    sector=j%6
    suite=['panel','shift','distinct','shift','shift','shift'][sector]
    gen=np.random.default_rng(394052+j)
    densities=gen.uniform(780,1260,12)
    nu=np.exp(gen.uniform(np.log(1.016),np.log(700/.851),12))
    queries=[(v*r/1000.,r) for r,v in zip(densities,nu)]
    rng=np.random.default_rng(168123901+j)
    N,U=rng.normal,rng.uniform
    test=suite!='panel'
    options,info,center=params(sector,rng,bank)
    ids=[np.array(rng.permutation(v)) for v in options]
    base_rho=np.array([1000.,843.,851.])
    muref=np.array([1.016,63.,700.])
    if sector==3:
        muref*=np.exp(N(0,[.005,.15,.30]))
        base_rho*=np.exp(N(0,[.002,.036,.036]))
    knots=np.log(muref*1000/base_rho)
    x=np.log((center-DRY)*1000/base_rho)+N(0,.052 if sector==5 else .037 if test else .019,3)
    density_power=U(.86,1.09) if not test else U(.66,1.18) if sector==5 else U(.68,1.25)
    cubic=PchipInterpolator(knots,x)
    blend=[.0,.45,.85,1.,.78,.65][sector]
    bend=[0.,0.,0.,.0,.079,-.079][sector]
    if test:
        bend+=N(0,.085 if sector==5 else .060)
    drift=N(0,.022 if sector==5 else .012 if test else .005)
    gain=np.exp(N(0,.115 if test else .045))
    for g,(mu,rho) in enumerate(list(zip(muref,base_rho))+queries):
        check()
        y=np.log(mu*1000/rho)
        i=int(y>=knots[1])
        f=(y-knots[i])/(knots[i+1]-knots[i])
        zx=(1-f)*x[i]+f*x[i+1]
        if 0<=f<=1:
            zx+=blend*(float(cubic(y))-zx)+bend*np.sin(np.pi*f)**2*(1+.4*np.cos(np.pi*f) if sector==5 else 1-.25*np.sin(2*np.pi*f))
        dens0=np.exp((1-f)*np.log(base_rho[i])+f*np.log(base_rho[i+1]))
        if g>=3:
            zx+=(density_power-1)*np.log(rho/dens0)+N(0,.018 if test else .006)
        loss=np.exp(zx)*rho/1000+DRY
        L=np.log(center)
        z=np.log(loss)
        k=int(z>=L[1])
        a=np.clip((z-L[k])/(L[k+1]-L[k]),0.,1.)
        q=a if not test else np.clip(a+N(0,.32 if sector==5 else .207 if sector==4 else .145),0,1)
        entered=rho*U(.98 if test else .99,1.02 if test else 1.01)
        if g<3:
            continue
        traces=[]
        origins=[]
        for repeat in range(3):
            one=rng.choice(ids[k])
            two=rng.choice(ids[k+1])
            qj=np.clip(q+N(0,.17 if sector==5 else .114 if sector==4 else .06),0,1)
            A,B=info[one],info[two]
            def mix(var):
                return (1-qj)*A[var]+qj*B[var]
            donor=one if rng.random()>=qj else two
            P=bank[donor]
            t=P[:,0]
            u=t+N(0,.008 if test else .0028)
            w=mix('w')*np.exp(drift+N(0,.011 if test else .0035))
            randloss=np.exp(N(0,.022 if sector==4 else .016 if test else .008))
            scale=(1-qj)*np.log(A['loss']/center[k])+qj*np.log(B['loss']/center[k+1])
            b=.5*loss*randloss*np.exp(scale)*w*w
            h=np.clip(mix('h')+N(0,.031 if test else .009),-.22,.46)
            p=mix('p')+N(0,.056 if test else .014)
            c=mix('c')+N(0,.051 if test else .018)
            j1=mix('j')+N(0,.043 if test else .017)
            if b<.96*w:
                y0=response(sector,u,b,w,p,h,c,j1)
            else:
                v=u.clip(0)
                r=b+np.sqrt(max(1e-6,b*b-w*w))
                r1=w*w/r
                y0=np.exp(-w*v)*(1+w*v) if abs(r-r1)<.002 else (r*np.exp(-r1*v)-r1*np.exp(-r*v))/(r-r1)
            y0*=np.where(u>=0,mix('g')+N(0,.009),1)
            vec=np.array([mix(n) for n in ('ux','uy','uz')])
            vec=vec/np.linalg.norm(vec)
            amp=gain*mix('amp')*np.exp(N(0,.10 if test else .046))
            tt=t*(U(.83,1.17) if test else U(.97,1.03))
            E=np.column_stack([np.interp(tt,t,P[:,m]) for m in (1,2,3)])*U(.8,1.16)
            if suite=='shift':
                E[:,[0,1]]=E[:,[1,0]]
                E+=np.outer(.012*np.sin(u*5.8)*np.exp(-.55*u.clip(0)),[1.,.24,.15])
            origin=np.array([mix('origin'+str(z0)) for z0 in range(3)])
            X=origin+amp*(np.outer(y0,vec)+E)+N(0,7 if test else 3,(len(t),3))
            traces.append((t-t[0],np.rint(X).clip(-32767,32767),np.ones(len(t)),-t[0]))
            origins.append(origin)
        yield dict(trial=g-3,target=mu,true_rho=rho,density=entered,suite="shifted templates"),traces,np.median(origins,axis=0)
