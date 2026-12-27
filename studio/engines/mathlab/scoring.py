"""Selected MathLab Core functions. Origin and revisions in tools/m2/import_research.py."""
import numpy as np
from numba import njit,prange
from scipy.special import logsumexp
@njit(cache=True)
def bracket(a,x):
    j=max(0,min(len(a)-2,np.searchsorted(a,x)-1));w=min(1.,max(0.,(x-a[j])/(a[j+1]-a[j])));return j,w
@njit(cache=True)
def scores(Y,QA,R,A,U,B,rhos,amps):
    """Grid variable projection: analytically eliminate a,b in y=u+a(u^2-u)+b(u^3-u).
    Three-point a penalty, monotonicity on [-1,1], physically bounded curvature.
    Reference-free offset/gain forbidden by rest/held constraints. Two-mode common scoring.
    """
    n=len(Y);P=U.shape[0];M=U.shape[3];N=81;out=np.empty((n,P,M),np.float32);base=np.empty_like(out)
    for i in prange(n):
        ri,wr=bracket(rhos,R[i]);ai,wa=bracket(amps,A[i]);w00=(1-wr)*(1-wa);w01=(1-wr)*wa;w10=wr*(1-wa);w11=wr*wa;qa=QA[i];known=np.isfinite(qa)
        for p in range(P):
            for m in range(M):
                # small penalty discourages curvature overfit; third point constrains a directly
                rega=.002*N;regb=.004*N;prior_a=0.;
                if known:rega=.35*N;prior_a=qa
                aa=rega;bb=regb;ab=ay=by=yy=be=0.;ay=rega*prior_a;yy=rega*prior_a*prior_a
                for j in range(0,161,2):
                    u=w00*U[p,ri,ai,m,j]+w01*U[p,ri,ai+1,m,j]+w10*U[p,ri+1,ai,m,j]+w11*U[p,ri+1,ai+1,m,j]
                    pred=w00*B[p,ri,ai,m,j]+w01*B[p,ri,ai+1,m,j]+w10*B[p,ri+1,ai,m,j]+w11*B[p,ri+1,ai+1,m,j]
                    g=u*u-u;h=u*u*u-u;v=Y[i,j]-u;aa+=g*g;bb+=h*h;ab+=g*h;ay+=g*v;by+=h*v;yy+=v*v;be+=(Y[i,j]-pred)**2
                det=max(aa*bb-ab*ab,1e-12);a=(ay*bb-by*ab)/det;b=(by*aa-ay*ab)/det;a=min(.30,max(-.48,a));b=min(.20,max(-.18,b))
                # Derivative: 1-a-b+2au+3bu^2; bound minimum. Penalize incompatible observation function.
                dm=min(1+a+b*2,1-3*a+2*b,1-a-b)
                if b>0 and abs(a/(3*b))<1:dm=min(dm,1-a-b-a*a/(3*b))
                pen=max(0.,.04-dm)**2*.1
                out[i,p,m]=max(0.,(yy-2*a*ay-2*b*by+a*a*aa+2*a*b*ab+b*b*bb)/N)+pen;base[i,p,m]=be/N
    return base,out

def p_quantile(p,mu,q):
    c=np.cumsum(p,axis=1);return mu[np.minimum((c<q).sum(1),len(mu)-1)]
def posterior(loss,mu,logw=None):
    # Effective 12 time degrees of freedom, 4% model discrepancy: heuristic, not physical confidence.
    L=-12*loss/(2*.04**2);L+=0 if logw is None else logw[:,:,None];p=np.exp(logsumexp(L,axis=1)-logsumexp(L,axis=(1,2))[:,None]);return p_quantile(p,mu,.5),p_quantile(p,mu,.025),p_quantile(p,mu,.975)
def profile(loss,mu):
    l=loss.min(1);idx=l.argmin(1);mn=l.min(1);close=l<=mn[:,None]+.04**2;return mu[idx],mu[np.argmax(close,axis=1)],mu[len(mu)-1-np.argmax(close[:,::-1],axis=1)],np.sqrt(mn)
