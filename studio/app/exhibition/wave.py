"""Adapted from supplied span37, rig31, joint33, study38. SI time, signed counts."""
import numpy as np
from .jobs import checkpoint
from scipy.optimize import least_squares
from scipy.interpolate import PchipInterpolator
from scipy.ndimage import uniform_filter1d
T=np.arange(-30,1801)/100.
DRY=.00017221847482139729
RR=np.array([1.,.843,.851])
YL=np.log(np.array([1.0155230382,63,700])/RR)
XL=np.log((np.array([.004930678132515327,.019621049520122488,.12457835254109789])-DRY)/RR)
# Continuous displacement for unit initial position and velocity v0 in inverse seconds.
def displacement(t,w,tau,v0=0.):
 b=.5*w*w*tau; s=b*b-w*w
 if abs(s)<1e-8:return np.exp(-b*t)*(1+(b+v0)*t)
 if s<0:
  d=np.sqrt(-s)
  return np.exp(-b*t)*(np.cos(d*t)+(b+v0)/d*np.sin(d*t))
 slow=w*w/(b+np.sqrt(s));fast=b+np.sqrt(s)
 return ((fast+v0)*np.exp(-slow*t)-(slow+v0)*np.exp(-fast*t))/(fast-slow)
def field(z,h):
 q=h*z
 return z*(3-3*q+q*q)*(1-h)**3/((3-3*h+h*h)*np.maximum(.2,1-q)**3)
def project(t,x):
 t=np.asarray(t);x=np.asarray(x)
 if t[0]>-.26 or t[-1]<15 or np.any(np.diff(t)<=0) or np.max(np.diff(t))>.016 or not np.all(np.isfinite(x)) or np.max(abs(x))>=32767:return None
 base=np.median(x[-130:],axis=0)
 a=np.median(x[(t>-.26)&(t<-.05)],axis=0)-base
 if np.linalg.norm(a)<200:return None
 return np.interp(T,t,(x-base)@a/(a@a))
def fit(z):
 # Fit the response even when there is no overshoot. Estimate time scale only.
 peak=uniform_filter1d(z,5)
 first=peak[(T>.21)&(T<.66)].min()
 at=np.flatnonzero((T>=0)&(peak<.5))
 if not len(at):return {}
 half=T[at[0]]
 if first<-.05:return {}
 # Early dynamic range and slower tail weighted separately.
 ix=np.r_[30:151,151:431:4,431:1701:12]
 t=T[ix];y=z[ix]
 def fun(p):
  checkpoint()
  l,w,h,v,g,b,c=p
  q=displacement(t,w,np.exp(l),v)
  m=g*field(q,h)+b+c*np.exp(-t/3.8)
  return np.r_[m-y,.055*(w-8.16),.18*(h-.18),.022*v,.4*(g-1),b,c*.7]
 start=np.array([np.log(max(.14,1.9*half)),8.16,.18,0,1.,0.,0.])
 if half>3:return {}
 best=least_squares(fun,start,bounds=([np.log(.06),7.,-.03,-1.9,.75,-.05,-.08],[np.log(8.),9.7,.46,1.9,1.18,.05,.08]),loss='soft_l1',f_scale=.012,max_nfev=45,ftol=2e-6,xtol=2e-6)
 l,w,h,v,g,b,c=best.x
 rms=np.mean(best.fun[:-7]**2)**.5
 if not best.success or rms>.035 or abs(b)>.045 or abs(c)>.079 or half<=0 or l>=np.log(7.9):return {}
 return dict(tau=np.exp(l),rms=rms,w=w,h=h,half=half,overshoot=first)

from scipy.signal import find_peaks
from scipy.optimize import minimize_scalar

def transient(t,X,f,m):
 t=t-m
 if not np.isfinite(m) or np.any(f!=1) or np.max(abs(X))>=32767 or t[0]>-.27 or t[-1]<6 or np.max(np.diff(t))>.016:return {}
 b0=np.median(X[-130:],0)
 vec=np.median(X[(t>-.26)&(t<-.05)],0)-b0
 if np.linalg.norm(vec)<200:return {}
 y=(X-b0)@vec/(vec@vec)
 idx=(t>=.004)&(t<13.7);q=t[idx];vals=y[idx]
 if len(vals)<500:return {}
 smooth=uniform_filter1d(vals,5)
 lo=smooth[(q>.24)&(q<.58)].min()
 if lo>-.016:return {}
 pk=find_peaks(smooth,distance=51,prominence=max(.012,4*np.std(y[-120:])))[0]
 pk=pk[(q[pk]>.50)&(q[pk]<10)&(smooth[pk]>.013)]
 if len(pk)>=3:
    hz=1/np.median(np.diff(q[pk[:7]]))
    b=np.clip(-np.polyfit(q[pk[:6]],np.log(smooth[pk[:6]]),1)[0],.13,2.1)
 else:hz=1.2;b=3.9 if lo>-.10 else (2.25 if lo>-.17 else 1.17)
 wd=np.clip(2*np.pi*hz,6.6,9.4)
 ix=np.unique(np.r_[0:130,130:min(len(q),int(max(270,520/b))):3,300:len(q):19])
 u=q[ix];a=vals[ix]
 # A slowly changing phase and two time scales model initial transients. Fit a drifting magnetic zero.
 slow=np.exp(-u/3.8);trans=1-np.exp(-1.55*u);curv=1-np.exp(-.88*u)
 def residual(par):
    checkpoint()
    beta,w,v,mag,phi,k,g,c,d=par
    ang=w*u+phi*trans
    z=np.exp(-beta*u-k*curv)*(np.cos(ang)+v*np.sin(ang))
    b=mag*z
    h=z*(3-3*b+b*b)/np.maximum(1-b,.25)**3
    r=g*h*(1-mag)**3/(3-3*mag+mag*mag)+c+d*slow-a
    return np.r_[r,.18*phi,.14*k,.26*(g-1),.4*(c+d)]
 st=[b,wd,.43 if b>2 else .15,.21,.05,.08,.93,0.,.008]
 bounds=([.04,4.,-.75,-.12,-.72,-.15,.63,-.10,-.14],[7.,11.,1.9,.50,.82,.56,1.23,.10,.14])
 r=least_squares(residual,st,bounds=bounds,max_nfev=32,ftol=1e-6,gtol=1.e-6,xtol=1.e-6,loss='soft_l1',f_scale=.02)
 beta,w,v,h,phi,k,g,c,d=r.x
 err=residual(r.x)[:-4]
 fit=1-np.mean(err**2)/a.var()
 freq=np.hypot(beta,w)
 if fit<.955 or not 6.1<freq<11.9 or beta<=.05 or beta>6.98 or abs(v)>1.85:return {}
 return dict(ttau=2*beta/freq**2,tbeta=beta,tw=freq,tphase=phi,tk=k,th=h,tfit=fit,tv=v)

ts=np.r_[np.arange(.01,1.21,.01),np.arange(1.21,4.81,.04),np.arange(4.81,13.31,.10)]
def keep(tr,meta):
 t,X,F,m=tr
 t=t-m
 B=np.median(X[-130:],axis=0);H=np.median(X[(t>-.26)&(t<-.05)],axis=0)-B
 if np.linalg.norm(H)<10 or not np.isfinite(m):return np.zeros((len(ts),4),'f')
 Z=np.stack([np.interp(ts,t,x) for x in (X-B).T],1)/np.linalg.norm(H)
 return np.column_stack([Z@H/np.linalg.norm(H),Z]).astype('f')
def persistence(points):
    # Rips triangle boundary reduction over F2. Python ints replace vr.cpp bitsets.
    edges = sorted((np.hypot(*(u-v)), i, j) for i,u in enumerate(points) for j,v in enumerate(points[:i]))
    links = [{} for _ in points]
    basis, lifetimes = {}, []
    for idx, (diameter,i,j) in enumerate(edges):
        for k in links[i].keys() & links[j].keys():
            bits = (1 << idx) | (1 << links[i][k]) | (1 << links[j][k])
            while bits:
                lead = bits.bit_length()-1
                if lead not in basis:
                    basis[lead] = bits
                    length = diameter - edges[lead][0]
                    if length > 1e-10:
                        lifetimes.append(length)
                    break
                bits ^= basis[lead]
        links[i][j] = links[j][i] = idx
    first,second = (sorted(lifetimes,reverse=True)+[0.,0.])[:2]
    return first,second,sum(lifetimes),sum(v*v for v in lifetimes)

def extra(Y):
 # Doubly normalized delay geometry and spectra of the three unfoldings.
 z=Y[:,:,0].astype(float);d={}
 for b,T in enumerate([1.52,3.96]):
    u=np.linspace(.02,T,29)
    a=[]
    for w in list(z)+[z.mean(axis=0)]:
        P=np.column_stack([np.interp(u,ts,w),np.interp(u+.18,ts,w)])
        a.append(persistence(P))
    a=np.array(a)
    for j,name in enumerate(['max','second','sum','square']):
        for c,r in zip(['mean','sd','joint'],[a[:-1].mean(0),a[:-1].std(0),a[-1]]):d[f'h{b}_{name}_{c}']=r[j]
 for b,sl in enumerate([slice(0,125),slice(None)]):
    A=Y[:,sl,1:].astype(float)
    for k in range(3):
        B=np.moveaxis(A,k,0).reshape(A.shape[k],-1)
        s=np.linalg.svd(B,compute_uv=False)**2
        s=s/max(s.sum(),1e-20)
        for j,x in enumerate(s[:3]):d[f't{b}_{k}_{j}']=x
        d[f't{b}_{k}_entropy']=-(s*np.log(s+1.e-20)).sum()
 return d
def joint(Y,V,nl=False,detail=False):
 # shared log-loss, shared log natural frequency, independent deviations and observation law
 n=len(Y)
 if not np.isfinite(V).all() or (V[:,0]<=0).any():return {}
 y=Y[:,:,0].astype(float)
 u=ts[None,:]
 b,w,v,h,ph,k=V.T
 xm=np.log(2*b/w**2);wm=np.log(w)
 # params are common log tau, log omega + local random effects, initial velocity,
 # magnetic curvature, phase relaxation, amplitude transient, gain, zero, drift
 st=np.r_[np.mean(xm),np.mean(wm),np.array([xm-xm.mean(),wm-wm.mean(),v,h,ph,k,np.ones(n)*.93,np.zeros(n),np.zeros(n)]).T.ravel()]
 decay=np.exp(-u/3.8);U=1-np.exp(-1.6*u);C=1-np.exp(-.94*u)
 # posterior scales in normalized field units. Compress late large field residuals.
 scales=np.array([.39,1.35,.024,.022,.156,.136,.25,.48,.46])
 initial0=np.array([0,0,.19,.22,0.,0.,1.,0,0])
 def terms(p,jac=False):
    checkpoint()
    a=p[2:].reshape(n,9)
    x,o,v,h,phi,k,g,c,d=a.T[:,:,None]
    w=np.exp(np.clip(p[1]+o,1.2,2.7));b=.5*np.exp(np.clip(p[0]+x,-8,-.9))*w*w
    wd=np.sqrt(np.maximum(w*w-b*b,.3))
    angle=wd*u+phi*U
    e=np.exp(-b*u);co=np.cos(angle);si=np.sin(angle)
    if nl:
        den=np.maximum(1+k*(1-e),.25)
        amp=e/den;db=-u*(1+k)/den;dk=-(1-e)/den
    else:
        amp=e*np.exp(-k*C);db=-u;dk=-C
    z=amp*(co+v*si);dz=amp*(v*co-si)
    q=h*z;D=np.maximum(1-q,.24)
    mult=(1-h)**3/(3-3*h+h*h)
    model=z*(3-3*q+q*q)/D**3*mult
    r=g*model+c+d*decay-y
    # pseudo-Huber residual with analytic derivative
    a1=np.sqrt(1+(r/.026)**2);fac=np.sqrt(2/(1+a1))
    if not jac:return np.r_[(r*fac).ravel(),((a-initial0)*scales).ravel()]
    df=fac*(.5+.5/a1)
    common=g*df*3*mult/D**4
    jx=common*(z*db*b-dz*u*b*b/wd)
    jw=common*(z*db*2*b+dz*u*(w*w-2*b*b)/wd)
    jh=g*df*(z*z*(6-4*q+q*q)*mult/D**4+model*(-3/(1-h)+(3-2*h)/(3-3*h+h*h)))
    j=np.stack([jx,jw,common*amp*si,jh,common*dz*U,common*z*dk,model*df,df,df*decay],axis=2)
    A=np.zeros((y.size+9*n,len(p)))
    A[:y.size,:2]=j[:,:,:2].reshape(-1,2)
    for i in range(n):A[i*y.shape[1]:(i+1)*y.shape[1],2+9*i:11+9*i]=j[i]
    ix=np.arange(9*n);A[y.size+ix,ix+2]=np.tile(scales,n)
    return A
 # Safe bounds for the damped branch
 lo=np.r_[-7.8,1.55,np.tile([-.38,-.17,-.9,-.21,-1.,-.42,.45,-.20,-.25],n)]
 hi=np.r_[-1.35,2.62,np.tile([.38,.17,1.9,.54,1.25,1.3,1.45,.20,.25],n)]
 p=np.clip(st,lo+.001,hi-.001)
 def eval_fit(p):
    checkpoint()
    r=terms(p);J=terms(p,True);H=J.T@J;rhs=J.T@r
    return r@r,H,rhs
 s,H,r=eval_fit(p);reg=.00045
 for i in range(11):
    step=np.linalg.solve(H+np.diag(reg*(.04+np.diag(H))),-r)
    trial=np.clip(p+step,lo,hi);e=terms(trial);ss=e@e
    if ss<s:
        p=trial;improve=(s-ss)/s;s,H,r=eval_fit(p);reg=max(1.e-6,reg*.3)
        if improve<1e-5:break
    else:reg*=12
 vals=p[2:].reshape(n,9)
 om=np.exp(p[1]+vals[:,1]);beta=.5*np.exp(p[0]+vals[:,0])*om**2
 if max(beta/om)>.97:return {}
 sig=np.sqrt(np.linalg.inv(H)[0,0])*np.sqrt(s/y.size)
 A=dict(loss=np.exp(p[0]),w=np.exp(p[1]),sd=vals[:,0].std(),wsd=vals[:,1].std(),err=np.sqrt(s/y.size),se=sig,
            initial=np.mean(xm)-p[0],diff=np.std(xm),range=np.ptp(xm))
 for j,k in enumerate('v h phase k gain drift slow'.split()):
    A[k]=vals[:,j+2].mean();A['s'+k]=vals[:,j+2].std()
 if detail:
    A['params']=p;A['jac']=terms(p,True);A['fun']=terms;A['limits']=(lo,hi);A['obj']=s
 return A

def reference_ok(x,b):
 # In the same liquid and unchanged geometry, an independent rest vector must agree with the final plateau.
 excursion=np.linalg.norm(np.median(x[4:25],axis=0)-np.median(x[-130:],axis=0))
 return bool(excursion>200 and np.linalg.norm(np.median(x[-130:],axis=0)-b)<.08*excursion)

def compete(xs,rest):
 v=[project(T,x) for x in xs]
 if any(a is None for a in v):return False,False,False,False
 m=np.median(v,0);out=fit(m)
 if not out:return False,False,False,False
 if not all(reference_ok(s,rest) for s in xs):return True,False,False,False
 ix=np.r_[30:151,151:431:4,431:1701:12];t=T[ix];z=m[ix]
 def rms(fn):
  return minimize_scalar(lambda d:np.mean((fn(t/d)-z)**2)**.5,bounds=(.02,6.),method='bounded').fun
 early=min(rms(lambda a:np.exp(-a)),rms(lambda a:(1-a).clip(0)))
 limit=1.5*out['rms']
 if early<=limit:return True,True,False,False
 return True,True,True,min(rms(lambda a:(1+a)*np.exp(-a)),rms(lambda a:1-3*a.clip(0,1)**2+2*a.clip(0,1)**3),rms(lambda a:.5+.5*np.cos(np.pi*a.clip(0,1))))>limit

from scipy.special import logsumexp

def drag_coeff():
 return np.linalg.solve(np.array([np.ones(3),np.exp(.5*YL),np.exp(YL)]).T,np.exp(XL))

def solutions(mu,rho,scale):
 # Candidate kinematic viscosities. No query truth, sample name or hidden setup.
 y=np.linspace(np.log(.08),np.log(45000.),1101)
 x=np.log((mu-DRY)*1000/rho)
 line=np.interp(y,YL,XL);xmid=.48*line+.52*PchipInterpolator(YL,XL)(y.clip(YL[0],YL[-1]))
 low=np.minimum(y-YL[0],0);high=np.maximum(y-YL[-1],0)
 xi=xmid+.404*low+.75*high
 # Cross-setup log-loss uncertainty grows with distance beyond the endpoints.
 width=np.interp(y,YL,[.074,.103,.177])
 width=np.sqrt(width**2+(.116*low)**2+(.154*high)**2)*scale
 # Allow a broad distribution of unknowns, with no wall at the design limits.
 z=-.5*((x[:,None]-xi[None,:])/width[None,:])**2-np.log(width)
 p=np.exp(z-logsumexp(z,axis=1,keepdims=True))
 c=np.cumsum(p,axis=1)
 k=np.cumsum(p*np.exp(-y)[None,:],axis=1)
 def quant(c,a):
  return np.exp(y[np.argmax(c>=a*c[:,[-1]],axis=1)])*rho/1000
 return quant(k,.5),quant(c,.5),quant(c,.10),quant(c,.90)

def posterior(rho,x,limited=True):
 # Integrate an approximate mixture of forward drag laws, log-flat viscosity prior.
 result=np.full((len(x),3),np.nan)
 y=np.linspace(-3.6,11.4,1153)
 a,b,c=drag_coeff();drag=np.log(a+b*np.exp(.5*y)+c*np.exp(y))
 line=np.interp(y,YL,XL)
 cubic=PchipInterpolator(YL,XL)(np.clip(y,*YL[[0,2]]))
 lo=np.minimum(y-YL[0],0);hi=np.maximum(y-YL[2],0)
 shape=.48*line+.52*cubic+.39*lo+.76*hi
 spread=np.interp(y,YL,[.064,.088,.146]);peak=np.interp(y,YL,np.log(RR))
 for k in range(0,len(x),180):
  u=x[k:k+180,None];lr=np.log(rho[k:k+180,None]);yy=y+lr
  common=spread**2+(.136*(lr-peak))**2
  p=np.zeros_like(yy)
  for g,f in [(0,.51),(.5,.24),(1.,.25)]:
   s=np.sqrt(common+(1-g)**2*((.14*lo)**2+(.157*hi)**2)+(.036*g)**2+(.30*g*(drag-shape))**2)
   err=(u-(1-g)*shape-g*drag)/s
   p+=f*np.exp(-.5*np.minimum(err**2,1200))/s
  if limited:p*=((yy>=np.log(.3))&(yy<=np.log(10000)))
  def get(v,q):
   c=np.cumsum(v,axis=1)
   return np.exp(yy[np.arange(len(yy)),np.argmax(c>=q*c[:,[-1]],axis=1)])
  result[k:k+180]=np.stack([get(p*np.exp(-y),.5),get(p,.5),get(p,.38)],axis=1)
 result[~np.isfinite(x)]=np.nan
 return result
