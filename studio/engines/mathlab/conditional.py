"""Selected MathLab Core functions. Origin and revisions in tools/m2/import_research.py."""
import numpy as np
from .forward import simulate,profile_params,magnetic

def library(mu,p,rho,A):
    pp=[profile_params(v/1000,rho,p,A/1000) for v in mu];_,x,_,_,_=simulate(pp,seconds=8,fs=40,substeps=5,nmem=32);u=x[:,::2]/(A/1000)
    U=np.broadcast_to(u[None,None,None],(1,2,2,len(mu),161)).copy().astype(np.float32);B=magnetic(U,p['curvature'],p['cubic_sensor']).astype(np.float32);rhos=np.array([700.,1600.]);amps=np.array([3.,45.])
    return U,B,rhos,amps
