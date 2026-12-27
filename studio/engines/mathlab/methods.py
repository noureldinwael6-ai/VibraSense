"""Selected MathLab Core functions. Origin and revisions in tools/m2/import_research.py."""
import numpy as np
from scipy.signal import savgol_filter
from scipy.ndimage import median_filter
from numba import njit,prange
DT=.05; T=np.arange(161)*DT

def normalize_capture(t,raw,mask,refs):
    t=np.asarray(t,float); b=np.asarray(raw,float);r,h=np.asarray(refs[:2],float);d=h-r; n2=d@d
    valid=(~mask)&np.isfinite(b).all(1); flags=[]
    if n2<300**2 or valid.sum()<100: raise ValueError('LOW_SIGNAL_OR_SHORT_CAPTURE')
    tv=t[valid]; bv=b[valid];y=(bv-r)@d/n2
    ort=np.sqrt(np.mean(np.sum((bv-r-y[:,None]*d)**2,axis=1))/n2)
    if ort>.035:flags.append('CROSS_AXIS')
    if np.max(np.abs(np.r_[bv.ravel(),refs.ravel()]))>18000:flags.append('STRONG_FIELD')
    if np.max(np.diff(tv))>.06 or valid.mean()<.97:flags.append('DATA_GAPS')
    if np.any(np.diff(tv)<=0) or tv[0]>.025 or tv[-1]<7.98:flags.append('TIME_INVALID')
    # Median only; interpolation over gaps explicitly flagged above. Tail at eight seconds may be legitimate in overdamped fluids.
    s=np.interp(T,tv,median_filter(y,size=3));
    if abs(s[0]-1)>.08:flags.append('RELEASE_MISMATCH')
    if np.max(np.abs(np.diff(y)[np.diff(tv)<.015]))>.25 if np.any(np.diff(tv)<.015) else False:flags.append('FIELD_JUMP')
    # Distinguish real high-viscosity slow relaxation from a slowly drifting equilibrium; no unconditional tail gate.
    if len(refs)>2:
        neg=(refs[2]-r)@d/n2; qa=(neg+1)/2
        if abs(qa)>.48:flags.append('NONMONOTONE_OR_REFERENCE_CURVATURE')
        n_ort=np.linalg.norm(refs[2]-r-neg*d)/np.sqrt(n2)
        if n_ort>.035:flags.append('REFERENCE_DIRECTION')
    else:qa=np.nan
    return s,float(qa),'|'.join(flags) or 'PASS',float(ort),float(np.sqrt(n2))

def quadratic_inverse(y,a):
    """y=u+a(u^2-u), constrained branch through zero; approximate cubic residual not eliminated."""
    a=np.nan_to_num(a,nan=0.)[:,None]; a=np.clip(a,-.45,.30); disc=(1-a)**2+4*a*y
    return np.clip(2*y/(1-a+np.sqrt(np.maximum(disc,.03))),-2,2)

@njit(cache=True)
def _root(p,i):
    while p[i]!=i:
        p[i]=p[p[i]];i=p[i]
    return i
@njit(cache=True)
def persistence(y):
    n=len(y);order=np.argsort(y);p=np.arange(n);active=np.zeros(n,np.bool_);birth=np.arange(n);life=np.zeros(n)
    for i in order:
        active[i]=True
        for k in range(2):
            j=i-1 if k==0 else i+1
            if j<0 or j>=n or not active[j]:continue
            a=_root(p,i);b=_root(p,j)
            if a==b:continue
            if y[birth[a]]>y[birth[b]] or (y[birth[a]]==y[birth[b]] and birth[a]>birth[b]):a,b=b,a
            life[birth[b]]=y[i]-y[birth[b]];p[b]=a
    # finite H0 lifetimes only; essential class omitted
    return life
@njit(cache=True)
def peak_stats(y,top):
    n=len(y);pos=np.empty(n,np.int64);neg=np.empty(n,np.int64);np0=nn=0
    if top:lp=persistence(-y);ln=persistence(y)
    else:lp=np.zeros(n);ln=np.zeros(n)
    for i in range(1,n-1):
        if top:
            p=lp[i]>.025; q=ln[i]>.025
        else:
            p=y[i]>y[i-1] and y[i]>=y[i+1] and y[i]>.025;q=y[i]<y[i-1] and y[i]<=y[i+1] and y[i]<-.025
        if p and (np0==0 or i-pos[np0-1]>=4):pos[np0]=i;np0+=1
        if q and (nn==0 or i-neg[nn-1]>=4):neg[nn]=i;nn+=1
    # robust-ish time median and envelope slope, restrict period and remove low amplitude
    per=np.empty(n*2);cnt=0;ts=np.empty(n*2);am=np.empty(n*2);j=0
    for k in range(2):
        ar=pos if k==0 else neg;m=np0 if k==0 else nn
        for i in range(m):
            idx=ar[i]
            if abs(y[idx])>.028:ts[j]=idx*.05;am[j]=np.log(abs(y[idx]));j+=1
            if i>0:
                d=(idx-ar[i-1])*.05
                if .35<d<1.5:per[cnt]=d;cnt+=1
    f=1/np.median(per[:cnt]) if cnt>=2 else 0.;beta=0.;r2=0.
    if j>=4:
        x=ts[:j]-np.mean(ts[:j]); yy=am[:j]-np.mean(am[:j]);b=np.sum(x*yy)/max(np.sum(x*x),1e-9);beta=-b;r2=1-np.sum((yy-b*x)**2)/max(np.sum(yy*yy),1e-9)
    if top:
        l=np.sort(np.concatenate((lp,ln)));return np.array([f,beta,r2,float(np0+nn),l[-1],l[-2],l[-3],l[-4],np.sum(l[l>.025]),float(np.sum(l>.025))])
    return np.array([f,beta,r2,float(np0+nn)])
@njit(cache=True)
def peaks(Y):
    n=len(Y);cl=np.empty((n,4));td=np.empty((n,10))
    for i in prange(n):cl[i]=peak_stats(Y[i],False);td[i]=peak_stats(Y[i],True)
    return cl,td

# Compact polynomial test functions with phi=phi'=0 at boundaries. Integral units explicit.
centers=np.arange(7,154,4);phi=np.zeros((161,len(centers)));ph1=phi.copy();ph2=phi.copy();h=.30
for j,c in enumerate(centers):
    z=(T-T[c])/h;inside=abs(z)<1;z=z[inside];phi[inside,j]=(1-z*z)**3;ph1[inside,j]=-6*z*(1-z*z)**2/h;ph2[inside,j]=(-6+36*z*z-30*z**4)/h**2
phi*=DT;ph1*=DT;ph2*=DT
# Product-integrated Caputo half derivative of velocity, constant acceleration each interval.
W=np.zeros((161,161))
for i in range(1,161):
    for j in range(1,i+1): W[j,i]=2/np.sqrt(np.pi)*(np.sqrt((i-j+1)*DT)-np.sqrt((i-j)*DT))

def fit_reg(X,y,sparse=False):
    # Row-wise normalized ridge; sparse sequential thresholding in standardized contribution units.
    scale=np.sqrt(np.mean(X*X,axis=1))+1e-6;Z=X/scale[:,None,:];G=np.einsum('nki,nkj->nij',Z,Z);v=np.einsum('nki,nk->ni',Z,y);I=np.eye(X.shape[-1])[None];coef=np.linalg.solve(G+.018*X.shape[1]*I,v[...,None])[...,0]
    if sparse:
        for _ in range(3):
            active=(abs(coef)>=.055*np.maximum(np.max(abs(coef),axis=1,keepdims=True),1e-8));pen=(~active)*1e6;coef=np.linalg.solve(G+.018*X.shape[1]*I+I*pen[:,None,:],v[...,None])[...,0]
        coef*=active
    out=coef/scale;res=np.sqrt(np.mean((np.einsum('nki,ni->nk',X,out)-y)**2,axis=1))/(np.sqrt(np.mean(y*y,axis=1))+1e-8)
    return out,res

def features(Y,qa=None,chunk=1024):
    """Generate 7 distinct feature families. qa from third measured static point, or absent."""
    bags={k:[] for k in ['classical','topology','energy','weak','sparse','fractional','koopman','common']}
    for start in range(0,len(Y),chunk):
        y=np.asarray(Y[start:start+chunk],float);u=quadratic_inverse(y,qa[start:start+chunk]) if qa is not None else y.copy()
        z=savgol_filter(u,5,2,axis=1);v=savgol_filter(u,7,3,deriv=1,delta=DT,axis=1);acc=savgol_filter(u,7,3,deriv=2,delta=DT,axis=1);v[:,0]=0
        cl,td=peaks(z);bags['classical'].append(cl);bags['topology'].append(td)
        # Energy balance normalized by effective mass and release squared, fixed nominal frequency is a hypothesis.
        e=.5*(v*v+8.8**2*z*z);edges=np.arange(0,161,6);a=edges[:-1];b=edges[1:];target=e[:,a]-e[:,b]
        XX=[]
        for g in (v*v,abs(v)**3,abs(v)):
            integ=np.c_[np.zeros(len(g)),np.cumsum((g[:,:-1]+g[:,1:])*.5*DT,axis=1)];XX.append(integ[:,b]-integ[:,a])
        ec,er=fit_reg(np.stack(XX,axis=-1),target);bags['energy'].append(np.c_[ec,er,np.mean(e[:,1:]>e[:,:-1],axis=1)])
        # Weak equation: u'' = -a u -b u^3 -c u' -d v|v| -f sign(v) -h D^1/2 v
        gy=z@ph2;GX=np.stack([-z@phi,-(z**3)@phi,z@ph1,-(v*abs(v))@phi,-np.tanh(v/.08)@phi],axis=-1)
        wc,wr=fit_reg(GX,gy);sc,sr=fit_reg(GX,gy,sparse=True);hist=acc@W;HX=np.concatenate([GX,-(hist@phi)[...,None]],axis=2);hc,hr=fit_reg(HX,gy)
        bags['weak'].append(np.c_[wc,wr]);bags['sparse'].append(np.c_[sc,sr]);bags['fractional'].append(np.c_[hc,hr])
        # Rank-2 Hankel DMD via 5-delay covariance eigendecomposition. Finite transient approximation, not an exact Koopman spectrum.
        H=np.lib.stride_tricks.sliding_window_view(z,5,axis=1);H0=H[:,:-1,:];H1=H[:,1:,:];G=np.einsum('nki,nkj->nij',H0,H0);C=np.einsum('nki,nkj->nij',H1,H0);ev,Q=np.linalg.eigh(G);Q=Q[:,:,-2:];ev=ev[:,-2:];A=np.einsum('nki,nkl,nlj->nij',Q,C,Q)/np.maximum(ev[:,None,:],1e-8);eig=np.linalg.eigvals(A);eig=eig[np.arange(len(eig))[:,None],np.argsort(-abs(eig),axis=1)];rate=-np.log(np.maximum(abs(eig),1e-7))/DT;freq=abs(np.angle(eig))/(2*np.pi*DT);bags['koopman'].append(np.c_[rate,freq,np.log10((ev[:,0]+1e-9)/(ev[:,1]+1e-9))])
        # General observed signal summaries for ML, separately reported; not hidden truth.
        common=np.c_[np.mean(z[:,:41]**2,axis=1),np.mean(z[:,41:81]**2,axis=1),np.mean(z[:,81:]**2,axis=1),np.min(z[:,:41],axis=1),np.mean(z[:,-10:],axis=1),np.max(abs(v),axis=1),np.mean(abs(z[:,1:]-z[:,:-1]),axis=1)]
        bags['common'].append(common)
    return {k:np.nan_to_num(np.concatenate(v),nan=0,posinf=1e5,neginf=-1e5) for k,v in bags.items()}

def transform(x):return np.sign(x)*np.log1p(abs(x))
def design_matrix(f,rho,amp,methods):
    return np.c_[np.log(np.maximum(rho,1)/1000),np.log(np.maximum(amp,.1)/20),*[transform(f[k]) for k in methods]]
