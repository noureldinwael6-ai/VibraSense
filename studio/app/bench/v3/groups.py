"""Repeat and matched-reference inference for explicitly assigned simulation groups."""
from functools import lru_cache
from scipy.spatial import cKDTree
import numpy as np
from .risk import DATA, A, RW, W, OM, mass, eligible, features, evaluate, scalar

# Fixed simulator configuration from run_lab.commission and the supplied virtual rig.
K=4.800315352562538
MW=1.016307537550573
CW=0.0010861115411906748
CQ=0.02852982147942621
TW=0.029742193433050828
def coordinates(log_decay_ratio,log_density_ratio,log_frequency_ratio,quadratic):
    r=log_density_ratio
    # Leading-order density correction to added inertia. Compress the long viscous tail.
    excess=np.expm1(2*log_frequency_ratio)-.0041*np.expm1(r)
    inertia=np.arcsinh(excess/.003)
    return np.c_[(log_decay_ratio-.72*r)/.026,r/.067,inertia/.089,quadratic*3.5]
def bank(count=400000,seed=333700001):
    OM=2*np.pi*1.3856027
    rng=np.random.default_rng(seed)
    u=lambda a,b:rng.uniform(a,b,count)
    law=rng.integers(4,size=count)
    mu=np.exp(u(np.log(.18),np.log(5000)))
    rho=u(575,1375)*u(.98,1.02)
    measured=rho*u(.95,1.05)
    k=K*u(.93,1.07);m=u(.0615,.066);r=u(.0046,.0056);om=np.sqrt(k/m)
    air=A*u(.6,1.7);wall=u(.88,1.2)
    def response(eta,density,n):
        cs=6*np.pi*r*.001*eta*(1+r*np.sqrt(density*om/(.002*eta)))
        ma=2*np.pi*r**3*density/3+3*np.pi*r*r*np.sqrt(.002*eta*density/om)
        drag=np.where(law==0,TW*np.sqrt(eta*density*om/(MW*RW*OM)),
             np.where(law==1,TW*cs/CW,cs+(np.where(law==2,TW,CQ)-CW)*density/RW))
        b=(2*m*air+drag*wall)/(2*(m+ma))
        f=om*np.sqrt(m/(m+ma))
        logb=np.log(np.maximum(.01,b-A+np.where(law==3,.009,0)))+rng.normal(size=count)*(.025+.015*b)/np.sqrt(n)
        logf=np.log(f)+rng.normal(size=count)*(.00019+.00049*b**1.45)/np.sqrt(n)
        return logb,logf
    bu,fu=response(mu,rho,8)
    bw,fw=response(MW,RW,4)
    return coordinates(bu-bw,np.log(measured/RW),fw-fu,law==3),np.log(mu)

def virtual_bank(n,fixed,seed,count=140000):
    """Approximate likelihood for replicate statistics using the original physical laws.
    Nuisance variables are simulated here only. Models, viscosity and settings are never read from test traces."""
    rng=np.random.default_rng(seed)
    def single(a,b):return rng.uniform(a,b,(count,1))
    def draw(a,b):return rng.uniform(a,b,(count,1 if fixed else n))
    mu=np.exp(single(np.log(.18),np.log(5000)))
    rho0=single(575,1375)
    rho=rho0*draw(.98,1.02)
    entered=rho*draw(.95,1.05)
    r=draw(.0046,.0056);m=draw(.0615,.066)
    w=np.sqrt(mass*OM**2*draw(.93,1.07)/m)
    wall=draw(.88,1.2)
    air=A*draw(.6,1.7)
    law=rng.integers(0,4,(count,1))
    eta=mu*.001
    cs=6*np.pi*r*eta*(1+r*np.sqrt(rho*w/(2*eta)))
    ma=2*np.pi*r**3*rho/3+3*np.pi*r*r*np.sqrt(2*eta*rho/w)
    drag=np.where(law==0,TW*np.sqrt(mu*rho*w/(W*RW*OM)),
         np.where(law==1,TW*cs/CW,cs+(np.where(law==2,TW,CQ)-CW)*rho/RW))
    b=(2*m*air+drag*wall)/(2*(m+ma))
    w0=w*np.sqrt(m/(m+ma))
    shape=(count,n)
    freq=w0+rng.normal(size=shape)*(.003+.005*np.minimum(b,5)**1.7)
    rate=np.log(np.maximum(.01,b-A+np.where(law==3,.009,0)))+rng.normal(size=shape)*(.014+.006*b)
    rv=np.broadcast_to(np.log(entered/RW),shape)
    curved=(rng.random(shape)<np.where(law==3,np.clip(1-.36*b,.12,.95),.006+.015*np.minimum(b,2)))
    z=vector(rate,rv,freq-OM,curved,fixed)
    return z,np.log(mu[:,0])
def vector(b,r,f,q,fixed):
    avg=lambda v:np.nanmedian(v,axis=1)
    z=b-.72*r
    return np.c_[avg(z)/.039,avg(r)/.12,avg(f)/(.18 if fixed else .068),
                 np.nanmean(q,axis=1)*4.5, np.nanstd(z,axis=1)/(.060 if fixed else .038)]


@lru_cache(maxsize=3)
def _tree(n,fixed):
    if n==0:
        x,y=bank()
    else:
        x,y=virtual_bank(n,fixed,4917+n+int(fixed))
    return cKDTree(x),y

def _mask(x):
    z=np.array(x,float,copy=True)
    use=eligible(z.reshape(-1,z.shape[-1])).reshape(z.shape[:2])
    z[~use]=np.nan
    return z,use.sum(axis=1)

def repeated(x,fixed=True):
    n=x.shape[1]
    if n not in (4,8,24):
        raise ValueError('Choose a complete 4, 8 or 24 release simulation.')
    x,num=_mask(x)
    out={k:np.full(len(x),np.nan) for k in ('rep_candidate','rep_l','rep_h','rep_report','nearest')}
    out['usable']=num
    take=num>0
    if not take.any():
        return out
    v=features(x[take].reshape(-1,x.shape[-1])).reshape(-1,n,5)
    # Unusable releases must not contribute even a zero curvature vote.
    v[~np.isfinite(v[:,:,0])]=np.nan
    z=vector(*v[:,:,:4].transpose(2,0,1),fixed)
    tree,truth=_tree(n,fixed)
    dist,near=tree.query(z,k=72)
    y=np.sort(truth[near],axis=1)
    lo,mid,hi=np.quantile(y,[.05,.50,.95],axis=1)
    start=(y[:,39:]-y[:,:-39]).argmin(axis=1)
    peak=y[np.arange(len(y)),start+19]
    est=np.exp(np.where(hi-lo<np.log(3),mid,.25*mid+.75*peak))
    enough=(num[take]>=max(3,int(.6*n)))&(dist[:,0]<2.4)
    out['rep_candidate'][take]=np.where(enough,est,np.nan)
    out['rep_report'][take]=np.where(enough&(hi-lo<=np.log(2)),est,np.nan)
    out['rep_l'][take]=np.exp(lo)
    out['rep_h'][take]=np.exp(hi)
    out['nearest'][take]=dist[:,0]
    return out

def _pool(x):
    v=features(x.reshape(-1,x.shape[-1])).reshape(len(x),x.shape[1],5)
    v[~np.isfinite(v[:,:,0])]=np.nan
    return np.nanmedian(v[:,:,0],1),np.nanmedian(v[:,:,1],1),np.nanmedian(np.log(x[:,:,1]),1),np.nanmean(v[:,:,3],1)

def paired(sample,water):
    if sample.shape[1]!=8 or water.shape[1]!=4 or len(water)!=len(sample):
        raise ValueError('Require eight sample releases and four matching water controls per group.')
    x,n=_mask(sample)
    w,nw=_mask(water)
    out={k:np.full(len(x),np.nan) for k in ('candidate','lower','upper','reported','nearest')}
    out.update(n_sample=n,n_water=nw)
    take=(n>=5)&(nw>=3)
    if not take.any():
        return out
    b,r,f,_=_pool(x[take])
    bw,_,fw,q=_pool(w[take])
    tree,truth=_tree(0,True)
    dist,ix=tree.query(coordinates(b-bw,r,fw-f,q>=.5),k=48)
    lo,mid,hi=np.quantile(truth[ix],[.05,.50,.95],axis=1)
    report=(hi-lo<=np.log(2))&(dist[:,0]<2.5)
    out['candidate'][take]=np.exp(mid)
    out['reported'][take]=np.where(report,np.exp(mid),np.nan)
    out['lower'][take]=np.exp(lo)
    out['upper'][take]=np.exp(hi)
    out['nearest'][take]=dist[:,0]
    return out

@lru_cache(maxsize=1)
def fixtures():
    with np.load(DATA/'paired_features.npz',allow_pickle=False) as z:
        return {k:z[k] for k in z.files}

def replay(group,control):
    """Opaque ids select complete preassigned groups. Never accept uploaded data here."""
    f=fixtures()
    if type(group) is not int or not 1<=group<=len(f['sample']):
        raise ValueError('Select a simulation group.')
    if type(control) is not int or control!=group:
        raise ValueError('Select the controls recorded under this virtual setup.')
    i=group-1
    sample=f['sample'][i:i+1]
    single=evaluate(sample[0])
    rep=repeated(sample)
    pair=paired(sample,f['water'][i:i+1])
    def values(k):
        return [scalar(v) for v in single[k]]
    def report(out,fields):
        est,l,h=fields
        return dict(virtual_cP=scalar(out[est][0]),bounds_cP=[scalar(out[l][0]),scalar(out[h][0])],
                    distance=scalar(out['nearest'][0]))
    matched=report(pair,['reported','lower','upper'])
    repeats=report(rep,['rep_report','rep_l','rep_h'])
    good=int(pair['n_sample'][0])
    controls=int(pair['n_water'][0])
    note=('Fewer than five usable samples or three usable controls.' if good<5 or controls<3 else
          'Outside the virtual support or range wider than a factor of two.' if not matched['virtual_cP'] else
          'Same-setup water supplied extra information. Unfamiliar responses can still produce large errors.')
    valid=np.isfinite(single['v3'])
    shift=None
    if matched['virtual_cP'] and repeats['virtual_cP']:
        def width(m):
            l,h=m['bounds_cP']
            return np.log(h/l)
        if width(repeats)>0:
            shift=float(100*(1-width(matched)/width(repeats)))
    return dict(provenance='simulation only',physical_cP=None,group=group,control=control,
                design=str(f['design'][i]),method='paired-v3',samples=good,controls=controls,
                withheld=int((~valid).sum()),v2=values('v2'),v3=values('v3'),risk=values('scale'),
                lower=values('lower'),upper=values('upper'),disagreement=values('disagreement'),
                repeats=repeats,matched=matched,log_width_reduction_pct=shift,explanation=note)
