"""V5. Inputs are measured signal features, air/water profile, optional sample metadata.
No simulation labels, hidden coefficients, IDs, or references are read by the predictor.
"""
from .physics import ROOT, inverse_table
from ..v3 import risk
import json, warnings
from .physics import get_profile,solve
import numpy as np
from functools import lru_cache
from scipy.spatial import cKDTree
RAW=['beta','omega','velocity','j','nonlinearity','beta_se','omega_se','j_se','r2','side_ratio','snr','early_rate','n_minima','density']
MEASURED=['obs_status','obs_path','obs_decay','obs_omega','obs_decay_se','obs_omega_se','temp_read',*RAW]
def coordinates(d,c=None):
    c=get_profile() if c is None else c
    r=d['density']/c['water_density']
    b=np.log(np.maximum(.008,(d['obs_decay']-c['air_rate'])/(c['water_rate']-c['air_rate'])))
    f=d['obs_omega']-c['air_omega']
    return np.c_[(b-.72*np.log(r))/.067,np.log(r)/.11,np.clip(f,-.9,.9)/.20]
def features(d,c=None):
    if c is None:c=get_profile()
    b,w,v,j,h,db,dw,dj,r2,side,snr,early,n_min,rho=np.array([d[k] for k in RAW],float)
    o=c['air_omega'];M=c['moving_mass'];rad=c['ball_radius'];a=c['air_rate'];rw=c['water_density']
    ref=np.where(w>np.sqrt(o*np.sqrt(c['static_k']/M)),np.sqrt(c['static_k']/M),o)
    curved=(j>3*dj)&(j>.015)&(b<w)
    adj=b+np.where(curved,np.minimum(j*.08,.012),np.where(b<w,j*.4,0))
    r=rho/rw
    D=(adj-a)/(c['water_rate']-a)
    dm=M*((ref/w)**2-1)
    J=3*np.pi*rad**2*np.sqrt(.002*rho/ref)
    inertia=(dm-2*np.pi*rad**3*rho/3)/J
    mass_se=2*M*(ref/w)**2*dw/w/J
    U=D/np.sqrt(r*ref/o)
    law,pw=solve(c,adj,ref,rho)
    err=np.where(np.isfinite(pw),np.abs(pw-w[:,None]),4.)
    best=law[np.arange(len(w)),np.argmin(err,axis=1)]
    scale=np.maximum(.002,dw)
    coord=coordinates(d,c)
    return np.nan_to_num(np.column_stack([b,w,adj,D/r,U,D-r,inertia,inertia-U,inertia/np.maximum(.05,U),
          inertia/np.maximum(.01,mass_se),r,j,j/(dj+.0001),h,db/b,dw/w,1-r2,side,snr,abs(v),early,n_min,ref,
          np.arcsinh(inertia),np.log(np.maximum(.01,U)),coord[:,0],adj/w,d['obs_decay'],curved,
          np.log(np.maximum(.01,law)),np.log(np.maximum(.01,best)),err/scale[:,None],
          np.min(err,axis=1),np.min(err,axis=1)/scale, np.abs(w-o)/scale]),nan=-9.,posinf=1e6,neginf=-1e6).astype('f')
def extend(x,d,core):
    # No fluid identity. Temperature is a reading at the time of the unknown release.
    return np.c_[x,np.log(core),d['temp_read'],d['density']*(1+.0006*(d['temp_read']-20))].astype('f')
def vote(draws):
    # Each tree stores log-viscosity quantiles in its leaves. The point is the median
    # of the pooled distribution, which can remain multi-modal.
    s=np.asarray(draws)
    z=np.quantile(s.reshape(s.shape[0],-1),[.05,.25,.50,.75,.95],axis=1)
    return np.exp(z.T)
def freeze_vote(x,t):
    vals=[]
    for i in t['roots']:
        node=np.full(len(x),i,dtype='i')
        while True:
            turn=t['left'][node]>=0
            if not turn.any():break
            j=node[turn];a=x[turn,t['feature'][j]]<=t['threshold'][j]
            node[turn]=np.where(a,t['left'][j],t['right'][j])
        vals.append(t['q'][t['leaf'][node]])
    return vote(np.stack(vals,axis=1))
@lru_cache(maxsize=12)
def load(name):
    with np.load(ROOT/'models'/(name+'.npz'),allow_pickle=False) as z:
        return {k:z[k] for k in z.files}
def frozen(x,name):
    if not len(x):return np.empty((0,5))
    return np.vstack([freeze_vote(x[i:i+1500],load(name)) for i in range(0,len(x),1500)])
def neighbors(x,bank):
    tree=cKDTree(bank['x']);dist,idx=tree.query(x,k=160)
    vals=bank['logmu'][idx]
    return vote(vals)
def slow_read(d,c):
    # A low-information harmonic trace is anchored locally to the measured
    # air-to-water slope. Keep the wide simulation spread as an explicit warning.
    if c is None:c=get_profile()
    z=neighbors(coordinates(d,c),load('slow'))
    r=(d['obs_decay']-c['air_rate'])/(c['water_rate']-c['air_rate'])
    shift=np.log(d['density']/c['water_density'])
    wgt=np.exp(-.5*((np.log(r)/.32)**2+(shift/.10)**2+((d['obs_omega']-c['water_omega'])/.16)**2))
    local=(d['obs_decay']-c['air_rate'])*c.get('water_gain',c['water_mu']/(c['water_rate']-c['air_rate']))
    center=np.exp((1-wgt)*np.log(z[:,2])+wgt*np.log(local))
    z=z*(center/z[:,2])[:,None]
    return z


def release_matrix(d,v):
    # No predictions from the second-stage library. Group fitting cannot see the held-out identity.
    z=features(d)
    cols=[0,1,2,3,4,5,6,8,9,10,11,12,14,15,16,17,18,20,26,27,28,29,30,31,32,33,38,39]
    return np.c_[z[:,cols],d['temp_read'],d['density'],np.log(v)]
def summarize(matrix,groups):
    f=matrix[groups].astype(float)
    f[groups<0]=np.nan
    n=(groups>=0).sum(1)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',RuntimeWarning)
        med=np.nanmedian(f,axis=1)
        mad=np.nanmedian(abs(f-med[:,None,:]),axis=1)
        avg=np.nanmean(f,axis=1)
        sd=np.nanstd(f,axis=1)
        # Frequency heterogeneity, density spread, loss variation, and their association.
        p=f[:,:,0]-avg[:,None,0]
        q=f[:,:,1]-avg[:,None,1]
        u=f[:,:,29]-avg[:,None,29]
        extra=[np.nanmean(p*q,1)/(sd[:,0]*sd[:,1]+1e-7),
               np.nanmean(p*u,1)/(sd[:,0]*sd[:,29]+1e-7)]
        robust=np.c_[med,mad,avg,sd,*extra]
    return np.nan_to_num(robust).astype('f'),n

def columns(rows):
    return {k:np.asarray([r.get(k) for r in rows],object if k in
            ('obs_status','obs_path','signal') else float) for k in ['signal',*MEASURED]}


def subset(d,mask):
    return {k:v[mask] for k,v in d.items()}


def infer(d,c=None):
    """One path for releases and replay. Whitelist observables, never use labels."""
    if c is None:
        c=get_profile()
    d={k:d[k] for k in ['signal',*MEASURED]}
    b,w,rho=d['obs_decay'],d['obs_omega'],d['density']
    valid=((d['obs_status']=='observable') & (rho>=550) & (rho<=1450)
           & (b>.01153) & (b<.9*w) & (w>=7.35) & (w<=12.95))
    rapid=valid & (d['obs_path']=='transient')
    late=valid & (d['obs_path']=='harmonic')
    temp=rapid & np.isfinite(d['temp_read'])
    core=np.full((len(b),5),np.nan)
    library=core.copy()
    x=np.column_stack([d[k] for k in RAW])
    x[~rapid | (d['signal']!='fit')]=np.nan
    out=risk.evaluate(x)
    if rapid.any():
        z=features(subset(d,rapid),c)
        core[rapid]=frozen(z,'core')
        if temp.any():
            ext=extend(z[temp[rapid]],subset(d,temp),core[temp][:,[0,2,4]])
            library[temp]=frozen(ext,'library')
    if late.any():
        core[late]=slow_read(subset(d,late),c)
    stable=rapid & np.isfinite(out['v3'])
    bounds=np.where(temp[:,None],library,core)
    y=np.where(stable,out['v3'],bounds[:,2])
    low=np.where(stable,out['lower'],bounds[:,0])
    high=np.where(stable,out['upper'],bounds[:,4])
    cal=json.loads((ROOT/'models/range.json').read_text())
    half=np.maximum(.5*np.log(high/low),.12)*cal['multiplier']
    route=np.select([stable,late,temp,rapid],['V3','slow','library','core'],'none')
    out.update(route=route,core=core[:,2],library=library[:,2],fusion=y,
               empirical_low=y*np.exp(-half),empirical_high=y*np.exp(half))
    if valid.any():
        a=inverse_table(*[v[valid] for v in (b,w,rho,d['obs_decay_se'],d['obs_omega_se'])],c)
        for k,v in a.items():
            col=np.full(len(b),'',object) if np.asarray(v).dtype.kind in 'OU' else np.full(len(b),np.nan)
            col[valid]=v
            out['drag_'+k]=col
    return out,core


def pooled(d,core,groups):
    """Caller supplies groups of eligible transient indices, padded with -1."""
    x,n=summarize(release_matrix(d,core),groups)
    return frozen(x,'pooled'),n
