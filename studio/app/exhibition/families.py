"""Fixed independent generators ported from span37/blind, rig38 and reserve38.
Only generate virtual observations here. Neither truth nor study IDs enter inference.
"""
import numpy as np
from scipy.interpolate import PchipInterpolator

from .wave import XL,YL,RR,T,DRY,displacement,field,drag_coeff
from .rig import mech
from .distributions import properties


def independent(v,a):
    return v*(1+a*(1-v*v))


levels=[.3,.5,.75,1.,1.5,3.,10.,30.,63.,100.,300.,500.,700.,1000.,1500.,2000.,3000.,5000.,7000.,10000.]
extra=[(.20,1.),(1.0155230382,1.),(63.,.843),(700.,.851),(14000.,1.)]
def curve(j):
 rng=np.random.default_rng(40837342+j)
 stress=j%2
 # Vary unknown response between and beyond the references. These choices are assumptions.
 a=rng.uniform(.20,.63);b=rng.uniform(.47,1.02)
 knots=XL+rng.normal(0,.034 if stress else .018,3)+rng.normal(0,[.025,.060,.150])
 f=PchipInterpolator(YL,knots)
 strength=rng.uniform(.0,1.)
 bend=rng.uniform(-.105,.105)
 dp=rng.uniform(-.30,.30) if stress else rng.uniform(-.06,.06)
 def forward(v,r):
  y=np.log(v/r)
  if y<YL[0]:x=knots[0]+a*(y-YL[0])+bend*.45*np.sin(1.77*(y-YL[0]))
  elif y>YL[-1]:x=knots[-1]+b*(y-YL[-1])+bend*1.14*np.sin(1.15*(y-YL[-1]))
  else:
   i=int(y>=YL[1]);q=(y-YL[i])/(YL[i+1]-YL[i])
   x=(1-strength)*np.interp(y,YL,knots)+strength*f(y)+bend*np.sin(np.pi*q)**2
  return DRY+r*np.exp(x+dp*np.log(r/np.interp(y,YL,RR)))
 rows=[]
 for ident,(mu,r) in enumerate(extra+[(v,rng.uniform(.82,1.235)) for v in np.exp(rng.uniform(np.log(.30),np.log(10000.),20))]):
  tau=forward(mu,r)
  entry=r*(1+rng.uniform(-.02,.02) if stress else 1+rng.uniform(-.006,.006))
  om=np.interp(np.log(tau),np.log([.00493,.01962,.12458]),[8.74,8.106,8.17])*np.exp(rng.normal(0,.019 if stress else .012))
  h0=rng.uniform(.085,.335) if stress else rng.uniform(.135,.236)
  signals=[]
  for u in range(3):
   w=om*np.exp(rng.normal(0,.008 if stress else .003))
   loss=tau*np.exp(rng.normal(0,.04 if stress else .035))
   t=T.copy();t0=np.maximum(t+rng.normal(0,.010 if stress else .002),0.)
   # Variation in release velocity, field law, elastic transient, orientation and signal drift.
   vel=rng.normal(0,.32 if stress else .12)
   h=h0+rng.normal(0,.015)
   if stress:
    tt=t0+rng.uniform(-.022,.022)*(1-np.exp(-t0*1.9))
    z=displacement(tt,w,loss,vel)*np.exp(-rng.uniform(-.04,.08)*(1-np.exp(-t0*1.1)))
    y=independent(field(z,h),rng.uniform(-.09,.09))
   else:y=field(displacement(t0,w,loss,vel),h)
   amp=rng.uniform(5200,10300);vec=np.array([.16,-.33,.92])+rng.normal(0,.03,3)
   vec/=np.linalg.norm(vec)
   X=[1300.,3100.,4900.]+amp*y[:,None]*vec
   X+=amp*np.exp(-t0[:,None]/3.8)*rng.normal(0,.007 if stress else .0015,3)
   if stress:X+=amp*(.016*np.sin(t0*5.9)*np.exp(-t0*.55))[:,None]*[.9,.3,.08]
   X+=rng.normal(0,10 if stress else 5,X.shape)
   signals.append((t+1,np.rint(X),np.ones(len(T)),1.))
  row=dict(panel=j,trial=ident,reference=ident<5,law='perturbed' if stress else 'simple',truth=mu,rho_actual=r*1000,density=1000*entry,low_power=a,high_power=b,tau_true=tau,zeta=tau*om/2)
  yield row,signals


def physics(j,category,selected=None):
 rng=np.random.default_rng(3848650+j)
 N=rng.normal;U=rng.uniform
 # Each panel gets a separate unknown effective load, curvature, memory fraction, cubic restoring force and field law.
 x=XL+N(0,[.029,.052,.13]);y=YL
 c=drag_coeff()
 geom=U(-.19,.19);p=U(.48,.99);b=U(.18,.61)
 choice=j%3;h=U(.105,.287);pw=U(1.9,3.85)
 inertia=U(.07,.21);M=U(0,.88);K=U(-.019,.058);Q=U(.003,.043)
 delta=U(-.09,.09);w0=8.706*N(1,.012)
 f=PchipInterpolator(y,x)
 if category=='catalog':
  cat=properties()[(j%11)*18:(j%11+1)*18]
  cases=[(a["cp"],a["rho"]/1000,a["id"],a["fluid"]) for a in cat]
 elif category=='grid':
  cases=[(v,U(.76,1.28),-1,'') for v in levels]
 elif category=='outside':
  cases=[(np.exp(U(*np.log([.09,.29] if k<6 else [10200,24000]))),U(.78,1.26),-1,'') for k in range(12)]
 else:cases=[(v,U(.77,1.28),-1,'') for v in np.exp(U(np.log(.30),np.log(1e4),20))]
 for i,(mu,r,cond,label) in enumerate(cases):
  nu=mu/r;z=np.log(nu)
  if z<y[0]:L=x[0]+b*(z-y[0])
  elif z>y[-1]:L=x[-1]+p*(z-y[-1])
  else:
   a=int(z>y[1]);t=(z-y[a])/(y[a+1]-y[a])
   L=.38*np.interp(z,y,x)+.62*f(z)+delta*np.sin(np.pi*t)**2
  # Physical scaling family A + B sqrt(nu) + C nu. Other panels use log splines or mixtures.
  P=np.log(c@[1,nu**.5,nu])+np.interp(z,y,x-XL)
  L=(1-choice*.5)*L+.5*choice*P
  tau=DRY+r*np.exp(L+geom*np.log(r/np.interp(z,y,RR)))
  # effective added mass saturates with penetration. The two relaxation states act on velocity.
  omega=w0/np.sqrt(1+inertia*r*(nu/(21+nu))**.62)
  measured=r*np.exp(N(0,.014));signals=[]
  for rep in range(3):
   w=omega*np.exp(N(0,.007));loss=tau*np.exp(N(0,.036))
   mem=min(M*loss,.005)
   q=Q*N(1,.14)/(1+loss/.022)
   base=max(.00025,loss-.338*mem-.055*q)
   v=N(0,.19)
   cubic=K*N(1,.18)
   z0=mech(w,base,mem,q,cubic,v) if selected is None or i in selected else np.zeros(1801)
   xt=np.interp((T+N(0,.006))*100,np.arange(len(z0)),z0)
   hh=h+N(0,.014)
   # Non-dipolar readout and an off-axis component. Random orientations and a slow baseline.
   a=((1-hh*xt)**(-pw)-1)/((1-hh)**(-pw)-1)
   amp=U(5100,10900)
   vec=np.array([.18,-.28,.94])+N(0,.05,3);vec/=np.linalg.norm(vec)
   t=T.clip(0)
   X=amp*a[:,None]*vec+[1100,2750,3800]
   X+=amp*((a**2-a)[:,None]*N(0,.017,3)+np.exp(-t[:,None]/U(2,6))*N(0,.009,3))
   X+=amp*np.sin(t[:,None]*U(5,10))*np.exp(-t[:,None]*.66)*N(0,.007,3)+N(0,9,X.shape)
   signals.append((T+1,np.rint(X),np.ones(len(T)),1.))
  if selected is not None and i not in selected:continue
  yield dict(panel=j,trial=i,target=mu,true_rho=r*1000,density=measured*1000,condition=cond,fluid=label,suite=category,kind=choice),signals


ref=[(.20,1.),(1.0155230382,1.),(8.,.95),(63.,.843),(210.,.93),(700.,.851),(14000.,1.)]
def challenge(j, selected=None):
 # independent unseen amplitude/phase, frequency and field law and viscosity mappings
 rng=np.random.default_rng(417852+j)
 U=rng.uniform;N=rng.normal
 f=U(.05,.98);dp=U(-.23,.23);lo=U(.19,.53);hi=U(.50,.99)
 y=YL.copy();x=XL+N(0,[.03,.061,.133])
 curve=PchipInterpolator(y,x)
 c=drag_coeff(); curv=U(-.098,.098)
 mass=U(.08,.18);mag=U(.125,.32);vel=U(.10,.42)
 a=U(.012,.058);stiff=U(-.02,.08);mem=U(.04,.72)
 if j%2==0:cases=[(t,U(.77,1.28)) for t in levels]
 else:cases=list(zip(np.exp(U(np.log(.3),np.log(1.e4),20)),U(.77,1.28,20)))
 for i,(mu,r) in enumerate(cases+ref):
  v=np.log(mu/r)
  A=np.log(c@[1,np.sqrt(mu/r),mu/r])+np.interp(v,YL,x-XL)
  L=np.interp(np.clip(v,y[0],y[-1]),y,x)
  if v<y[0]:B=L+lo*(v-y[0])
  elif v>y[-1]:B=L+hi*(v-y[-1])
  else:
   k=int(v>y[1]);z=(v-y[k])/(y[k+1]-y[k])
   B=.7*curve(v)+.30*L+curv*np.sin(2*np.pi*z)*np.sin(np.pi*z)
  # Smooth changes to the effective geometry and local slope
  loss=DRY+r*np.exp(f*A+(1-f)*B+.044*np.sin(1.7*v+.6)+dp*np.log(r/np.interp(v,YL,RR)))
  rho=1000*r*np.exp(N(0,.018))
  w=8.71*np.exp(N(0,.016))/np.sqrt(1+mass*r*(1-np.exp(-np.sqrt(mu/r)/4)))
  sig=[]
  for k in range(3):
   ww=w*np.exp(N(0,.01));lam=loss*np.exp(N(0,.037))
   q=a/(1+lam/.016);m=min(.0048,mem*lam)
   kick=N(0,vel)
   z=mech(ww,max(.0003,lam-.042*q-.30*m),m,q,stiff,kick) if selected is None or i in selected else np.zeros(1801)
   u=T.clip(0)
   t0=T+N(0,.008)+.005*np.sin(4*u)*np.exp(-u)
   z=np.interp(100*t0,np.arange(len(z)),z)
   # On-axis magnetic readout for a finite-length cylindrical magnet; all lengths relative to stand-off.
   hh=mag+N(0,.013);R=.15;H=.16
   def Bz(a):
    b=1-hh*a
    return (b+H/2)/np.hypot(R,b+H/2)-(b-H/2)/np.hypot(R,b-H/2)
   z=(Bz(z)-Bz(0))/(Bz(1)-Bz(0))
   vec=[.22,-.35,.88]+N(0,.07,3);vec/=np.linalg.norm(vec)
   amp=U(5400,9400)
   X=[1250,2550,3800]+amp*(z[:,None]*vec+(z-z**2)[:,None]*N(0,.032,3)+np.exp(-u[:,None]/2.7)*N(0,.011,3))
   X+=np.sin(3.15*u[:,None])*np.exp(-u[:,None]/3.1)*N(0,32,3)+N(0,13,X.shape)
   sig.append((T+1,np.rint(X),np.ones(len(T)),1.))
  if selected is not None and i not in selected:continue
  yield dict(panel=j,trial=i,target=mu,true_rho=1000*r,density=rho,suite='transport_grid' if j%2==0 else 'transport'),sig
