"""Selected MathLab Core functions. Origin and revisions in tools/m2/import_research.py."""
import numpy as np
from scipy.optimize import least_squares
from .forward import simulate,profile_params
LOW=np.array([-.08,-.12,-.08,np.log(.001),np.log(.25),0.,.15,0.,-250,-.48,-.18])
HIGH=np.array([.08,.12,.08,np.log(.095),np.log(2.),1.5,2.3,.005,250,.30,.20])
START=np.array([0.,0.,0.,np.log(.025),np.log(.8),.5,1.,.001,0.,0.,0.])

def decode(z,obs):
    a,b=z[-2:];den=1-a-b; # normalized response y=u+a(u^2-u)+b(u^3-u)
    p=dict(obs);p.update(mass_kg=obs['mass_kg']*np.exp(z[0]),k_Nm=obs['k_Nm']*np.exp(z[1]),radius_m=obs['radius_m']*np.exp(z[2]),c0_Nsm=np.exp(z[3]),steady_scale=np.exp(z[4]),history_scale=z[5],added_scale=z[6],coulomb_N=z[7],cubic_Nm3=z[8],curvature=a/den,cubic_sensor=b/den,end_wall_factor=1.)
    return p

def fit(obs,refs,y,qa,start=START):
    # weak prior regularization on nuisance parameters; measured mass/k/r priors matter most.
    def residual(z):
        p=decode(z,obs);pp=[profile_params(rr.mu_cP/1000,rr.rho,p,rr.stroke_mm/1000) for _,rr in enumerate(refs)];t,x,_,_,_=simulate(pp,seconds=8,fs=40,substeps=4,nmem=24);u=x[:,::2]/(np.array([r.stroke_mm for r in refs])[:,None]/1000);a,b=z[-2:];pred=u+a*(u*u-u)+b*(u**3-u)
        # 0.015 normalized model error; sample correlation handled by subsampling every 4th output, effective ~41 time points.
        rr=(pred[:,::4]-y[:,::4]).ravel()/.015;dm=min(1+a+2*b,1-3*a+2*b,1-a-b);pen=np.array([z[0]/.025,z[1]/.035,z[2]/.02,(z[3]-np.log(.025))/1.5,(z[4]-np.log(.8))/.8,(z[5]-.5)/.7,(z[6]-1)/.8,(z[7]-.001)/.003,z[8]/180,(a-qa)/.018,b/.15,max(0,.04-dm)/.01]);return np.r_[rr,pen]
    sol=least_squares(residual,np.clip(start,LOW+1e-7,HIGH-1e-7),bounds=(LOW,HIGH),x_scale='jac',diff_step=.002,max_nfev=45,ftol=2e-5,xtol=2e-5,gtol=2e-5);p=decode(sol.x,obs);return p,sol
