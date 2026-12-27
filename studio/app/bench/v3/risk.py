"""Virtual inference from the supplied calibration_v3, estimator, robust and riskfit.
Only observable features reach the models. No pandas or training dependency at runtime.
"""
from functools import lru_cache
from pathlib import Path
from scipy.spatial import cKDTree
import numpy as np

from .waveform import extract

DATA = Path(__file__).with_name("models")
MODEL = DATA / 'v2_forest.npz'
A=.0065266; F=1.3856027
W=1.0163075; RW=998.3; G=4.354623587699519
mass=.060+.010/3
rad=.005
OM=np.hypot(F*2*np.pi,A)
OMSTATIC=np.sqrt(9.055/mass)
INPUT=['beta','omega','velocity','j','nonlinearity','beta_se','omega_se','j_se','r2','side_ratio','snr',
       'early_rate','n_minima','density']
def make_features(x):
    """All derived physics features are properties or proxies from the measured waveform and entered density."""
    b,w,v,j,h,db,dw,dj,r2,side,snr,early,n_min,rho=np.asarray(x,float).T
    # Two competing dry rig hypotheses. No true stiffness is supplied.
    om=np.where(w>np.sqrt(OM*OMSTATIC),OMSTATIC,OM)
    # For curvature not resolved against uncertainty, use a whole-window decay proxy.
    # Otherwise retain linear loss plus a small allowance for residual quadratic loss.
    curved=(j>3*dj)&(j>.015)&(b<w)
    rate=b+np.where(curved,np.minimum(j*.08,.012),np.where(b<w,j*.4,0))
    damping=(rate-A)*G/W
    # Added mass is only a noisy proxy. Frequency bias easily dominates it.
    dm=mass*((om/w)**2-1)
    inv_mass=(dm-(2/3)*np.pi*rad**3*rho)/(3*np.pi*rad**2*np.sqrt(.002*rho/om))
    mass_se=2*mass*(om/w)**2*dw/w/(3*np.pi*rad**2*np.sqrt(.002*rho/om))
    r=rho/RW
    s=damping/np.sqrt(r*om/OM)
    features=np.column_stack([b,w,rate,damping/r,s,damping-r,inv_mass,inv_mass-s,inv_mass/np.maximum(.05,s),
             inv_mass/np.maximum(.01,mass_se),r,j,j/(dj+.0001),h,db/b,dw/w,1-r2,side,snr,abs(v),early,n_min,om])
    square=W*np.maximum(0,s)**2
    return features,square

@lru_cache(maxsize=5)
def load_model(path=MODEL):
    with np.load(path,allow_pickle=False) as z:
        return {k:z[k] for k in z.files}

def predict_matrix(known,model):
    features,square=make_features(known)
    if not np.isfinite(features).all():raise ValueError('Non-finite inputs')
    X=features.astype('f')
    predictions=[]
    # Trees are arrays, never an executable checkpoint. Stored thresholds are double precision.
    for start in model['roots']:
        node=np.full(len(X),start,dtype='i')
        while True:
            mask=model['left'][node]>=0
            if not mask.any():break
            n=node[mask]
            go_left=X[mask,model['feature'][n]]<=model['threshold'][n]
            node[mask]=np.where(go_left,model['left'][n],model['right'][n])
        predictions.append(model['value'][node])
    med,scale=tree_stats(predictions)
    half=float(model['q'])*scale
    return np.exp(med),np.exp(med-half),np.exp(med+half),square
def tree_stats(predictions):
    q25,med,q75=np.percentile(predictions,[25,50,75],axis=0)
    return med,np.maximum(.035,(q75-q25)/1.349)

def screen(d):
    """Conservative engineering checks, independent of viscosity targets."""
    if d['signal']!='fit':return d['signal']
    if not (575<=d['density']<=1375):return 'density_range'
    if d['r2']<.99 or d['snr']<20:return 'poor_fit'
    if d['omega']<7.35 or d['omega']>12.95:return 'mode'
    if d['side_ratio']>.16:return 'transverse'
    if d['j']>=.895 or abs(d['velocity'])>=4:return 'boundary'
    if d['omega_se']>.45 or d['beta_se']>.25*d['beta']:return 'ill_conditioned'
    return 'candidate'

def plausible(beta,w,db,dw,rho,mu):
    om=np.where(w>np.sqrt(OM*OMSTATIC),OMSTATIC,OM)
    # Reconstruct the small-amplitude oscillating sphere's inertia at the
    # predicted viscosity. Require agreement with either dry rig assumption.
    added=2*np.pi*rad**3*rho/3+3*np.pi*rad**2*np.sqrt(.002*mu*rho/om)
    calc=om/np.sqrt(1+added/mass)
    allowance=.002+4*dw+.06*(om-calc)
    match=(np.abs(w-calc)<=allowance)
    # Flag very small or excessive damping, even if the forest is unanimous.
    lower=np.minimum(np.sqrt((mu/W)*(rho/RW)*(om/OM)),rho/RW)
    eta=.001*mu
    visc=6*np.pi*rad*eta*(1+rad*np.sqrt(rho*om/(2*eta)))
    sw=6*np.pi*rad*.001*W*(1+rad*np.sqrt(RW*OM/(.002*W)))
    norm=(W/G)*mass/(mass+added)
    slow=A+np.maximum(.6*lower*norm,.6*visc/(2*(mass+added)))
    fast=A+1.6*norm*np.maximum(visc/sw,rho/RW+visc/(2*mass*(W/G)))
    return match & (beta+3*db>=slow)&(beta-3*db<=fast)&(dw/w<.006)

def support(x,trees):
    x=x.astype('f')
    votes=[]
    for start in trees['roots']:
        node=np.full(len(x),start,dtype='i')
        while True:
            mask=trees['left'][node]>=0
            if not mask.any():break
            n=node[mask]
            go=x[mask,trees['feature'][n]]<=trees['threshold'][n]
            node[mask]=np.where(go,trees['left'][n],trees['right'][n])
        votes.append(trees['value'][node])
    return np.mean(votes,axis=0)

def coordinates(v):
    b,r,f,q,dj=v.T
    return np.c_[(b-.72*r)/.065,r/.17,f/.26,q*5,np.log1p(dj/.01)/2.8]

def neighbors(model,d):
    x=coordinates(features(d))
    tree=cKDTree(model['x'])
    outs=[]
    for i in range(0,len(x),1024):
        dist,ind=tree.query(x[i:i+1024],k=96)
        z=np.sort(model['log_mu'][ind],axis=1)
        # Retain the most compact majority cluster. Averages across distant modes
        # can give a viscosity that has almost no waveform support.
        span=54
        start=(z[:,span:]-z[:,:-span]).argmin(axis=1)
        primary=np.take_along_axis(z,(start+span//2)[:,None],axis=1)[:,0]
        center=.85*primary+.15*np.median(z,axis=1)
        lo,hi=np.quantile(z,[.05,.95],axis=1)
        outs.append(np.c_[center,lo,hi,dist[:,0]])
    return np.concatenate(outs,axis=0)


def features(x):
    b,w,_,j,_,_,_,sj,*_rest=x.T
    r=x[:,-1]/RW
    known=(j>3*sj)&(j>.02)&(b<w)
    rate=b+np.where(known,np.minimum(.012,.08*j),np.where(b<w,j*.4,0))
    return np.c_[np.log(np.maximum(.01,rate-A)),np.log(r),np.clip(w-OM,-.65,.65),
                 known.astype(float),np.clip(sj,0,.15)]

def eligible(x):
    b,w,v,j,_,db,dw,_,r2,side,snr,_,_,rho=x.T
    return (np.isfinite(x).all(axis=1)&(rho>=575)&(rho<=1375)&(r2>=.99)&(snr>=20)
            &(w>=7.35)&(w<=12.95)&(side<=.16)&(j<.895)&(abs(v)<4)&(dw<=.45)&(db<=.25*b)&(b>0))

def matrix(rows):
    """Ignore identity, labels and simulator settings, even in a scored replay."""
    return np.array([[r.get(k,np.nan) for k in INPUT] if r.get('signal')=='fit'
                      else [np.nan]*len(INPUT) for r in rows],float).reshape(-1,len(INPUT))

def evaluate(x):
    """V2 baseline, V3 conditional log error and the standard reporting gate."""
    x=np.asarray(x,float)
    ok=eligible(x)
    keys='base v2 strict v3_candidate v3 lower upper screening scale disagreement nearest'.split()
    out={k:np.full(len(x),np.nan) for k in keys}
    if not ok.any():
        return out
    a=x[ok]
    b,w,v,j,non,db,dw,dj,r2,side,snr,_,_,rho=a.T
    p,l,h,_=predict_matrix(a,load_model())
    v2=h<=2*l
    forest=load_model(DATA/'risk.npz')
    conf=support(np.column_stack([make_features(a)[0],p,h/l]),forest)
    stable=v2 & (conf>=.80) & plausible(b,w,db,dw,rho,p)
    near,low,high,dist=neighbors(load_model(DATA/'v3_bank.npz'),a).T
    logp=np.log(p)
    center=np.where(stable,logp,near)
    low=np.where(stable,np.log(l),np.minimum(low,center-.03))
    high=np.where(stable,np.log(h),np.maximum(high,center+.03))
    diff=np.abs(logp-center)
    trusted=stable | (v2 & (diff<np.log(1.6)))
    c=np.where(trusted,logp,center)
    feat=np.column_stack([stable,v2,c,diff,high-low,dist,logp,b/rho*1000,b,w,j,j/(dj+.0001),
                          db/b,dw,r2,non,rho,snr,side,abs(v)])
    pack=load_model(DATA/'support_v3.npz')
    scale=np.maximum(.015,support(feat,pack))
    width=scale*np.choose(np.digitize(scale,[.08,.28]),[pack['q0'],pack['q1'],pack['q2']])
    supported=(dist<=2.5)|trusted
    cand=np.exp(c)
    vals=[p,np.where(v2,p,np.nan),np.where(stable,p,np.nan),cand,
          np.where(supported&(width<=np.log(2)/2),cand,np.nan),np.exp(c-width),np.exp(c+width),
          np.where(supported&(width<=np.log(2)),cand,np.nan),scale,np.exp(abs(logp-near)),dist]
    for k,value in zip(keys,vals,strict=True):
        out[k][ok]=value
    return out

def scalar(x):
    return float(x) if np.isfinite(x) else None

def reading(features):
    reason=screen(features)
    empty=dict(physical_cP=None,virtual_cP=None,v2_cP=None,provenance='simulation')
    if reason!='candidate':
        return dict(empty,status=reason)
    z={k:scalar(v[0]) for k,v in evaluate(matrix([features])).items()}
    empty.update(virtual_cP=z['v3'],v2_cP=z['v2'])
    return dict(empty,status='virtual_only' if z['v3'] else 'ambiguous',
                virtual_bounds_cP=[z['lower'],z['upper']],risk_log=z['scale'],
                disagreement_factor=z['disagreement'],nearest=z['nearest'])

def simulate_reading(times,xyz,valid,*,release_s,rail,density_kg_m3=None,synthetic=False):
    """Internal simulator interface. No HTTP endpoint accepts a provenance assertion."""
    empty=dict(physical_cP=None,virtual_cP=None)
    if synthetic is not True:
        return dict(empty,status='simulation_required')
    if density_kg_m3 is None or not np.isfinite(density_kg_m3):
        return dict(empty,status='density_required')
    if release_s is None:
        return dict(empty,status='no_marker')
    data=extract(times,xyz,valid,marker_s=release_s,rail=rail)
    return reading(dict(data,density=density_kg_m3))
