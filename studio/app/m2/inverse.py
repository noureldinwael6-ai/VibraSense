"""Conditional physical models. Keep SI conversion at the edge of the MathLab kernels."""
from functools import cached_property
import json
import math
from types import SimpleNamespace
import numpy as np
from scipy.optimize import minimize_scalar
from scipy.signal import savgol_filter,fftconvolve

from engines.mathlab import banks,conditional,direct,forward,methods,scoring,calibrate
from .capture import Capture,EXAMPLE
from .processing import process

GEOMETRY=('mass_kg','k_Nm','radius_m','vessel_radius_m','rod_length_m','rod_radius_m',
          'fill_m','wet_magnet_radius_m')
PROFILE=('c0_Nsm','steady_scale','history_scale','added_scale','coulomb_N','cubic_Nm3',
         'curvature','cubic_sensor','end_wall_factor')
MU=np.geomspace(.35,15000,81)


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def check_profile(p,amplitude):
    for key in (*GEOMETRY,*PROFILE):
        if key not in ('fill_m','wet_magnet_radius_m'):
            require(type(p.get(key)) in (int,float,np.float64) and np.isfinite(p[key]),'Missing or invalid '+key)
    require(min(p[k] for k in ('mass_kg','radius_m','k_Nm','rod_radius_m','vessel_radius_m',
                               'end_wall_factor','steady_scale'))>0,'Nonpositive mechanical parameter.')
    require(min(p[k] for k in ('c0_Nsm','history_scale','added_scale','coulomb_N','rod_length_m'))>=0,
            'Passive parameters must be nonnegative.')
    require(p['radius_m']/p['vessel_radius_m']<=.48,'Outside confinement approximation.')
    require(p['k_Nm']+min(0,3*p['cubic_Nm3']*amplitude**2)>0,'Non-restoring spring within stroke.')
    require(1+p['curvature']+p['cubic_sensor']>.05,'Invalid observation model.')
    return {k:p[k] for k in (*GEOMETRY,*PROFILE) if k in p}


def observation(alpha,gamma):
    require(-.45<=alpha<=.30 and -.18<=gamma<=.20,'Outside the calibrated polynomial bounds.')
    points=[-1.,1.]
    if gamma>0 and abs(alpha)<3*gamma:
        points.append(-alpha/(3*gamma))
    dm=min(1-alpha-gamma+2*alpha*u+3*gamma*u*u for u in points)
    require(dm>=.04,'Nonmonotone or ill-conditioned magnetic inverse.')
    return dm


def bands(mu,mask):
    idx=np.flatnonzero(mask)
    return [[float(mu[g[0]]),float(mu[g[-1]])] for g in np.split(idx,np.flatnonzero(np.diff(idx)>1)+1) if len(g)]


def profile_loss(mu,loss,tol=.04**2):
    scores=np.min(np.atleast_2d(loss),axis=0)
    require(np.all(np.isfinite(scores)),'Nonfinite model loss.')
    j=int(np.argmin(scores))
    compatible=bands(mu,scores<=scores[j]+tol)
    return dict(candidate_cP=mu[j],bands_cP=compatible,range_cP=[compatible[0][0],compatible[-1][1]],
                boundary=bool(compatible[0][0]<=mu[0] or compatible[-1][1]>=mu[-1]),
                loss_mu_cP=mu,loss=scores,minimum=scores[j],tolerance=tol)


class Context:
    def __init__(self,capture:Capture,profile=None,refs=()):
        self.c=capture
        self.m=capture.meta
        self.signal=process(capture)
        self.rho=capture.density
        self.mm=self.m.get('stretch_mm')
        self.supplied=profile or {}
        self.refs=refs
        self.example=capture.name==EXAMPLE and capture.origin=='synthetic'

    @cached_property
    def wave(self):
        d=self.signal
        require(not d['flags'],'Quality veto. '+', '.join(d['flags']))
        require(d.get('hold') or self.example,'Observed hold required.')
        idx=d['onset_index']
        t=d['raw_time_s'][idx:]-d['raw_time_s'][idx]
        require(t[-1]>=8,'At least eight observed seconds required.')
        b=d['cleaned_xyz'][idx:]
        mask=~d['valid'][idx:]
        anchors=np.array([self.m[k] for k in ('eq','held','negative') if k in self.m],float)
        y,qa,flags,ort,chord=methods.normalize_capture(t,b,mask,anchors)
        require(flags=='PASS',flags)
        return SimpleNamespace(t=t,b=b,mask=mask,anchors=anchors,y=y,qa=qa,orthogonal=ort,chord=chord)

    def fluid(self):
        require(self.m.get('kind')!='air','Dry/control run. No liquid inverse.')
        require(self.rho is not None and 700<=self.rho<=1600,'Independent liquid density 700–1600 kg/m³ required.')
        require(self.mm is not None and 3<=self.mm<=45,'Measured stroke 3–45 mm required.')
        require(self.c.temperature is not None and -55<=self.c.temperature<=125 and self.c.temperature!=85,
                'Valid temperature pair required.')
        return self.wave

    @cached_property
    def references(self):
        result=[]
        for ref,cp in self.refs:
            require(ref.origin==self.c.origin=='physical' and ref.meta.get('kind')=='known'
                    and ref.meta['experiment_id']!=self.m['experiment_id']
                    and ref.meta['condition'] and ref.meta['condition']==self.m['condition']
                    and ref.meta['apparatus']==self.m['apparatus'],'Independent same-setup known standards required.')
            ctx=Context(ref)
            w=ctx.fluid()
            require(abs(ref.temperature-self.c.temperature)<=2,'Reference temperature differs by over 2 °C.')
            require(.35<=cp<=15000,'Reference viscosity outside supported range.')
            result.append(dict(y=w.y,mu_cP=cp,density=ctx.rho,stroke_mm=ctx.mm,qa=w.qa,sha256=ref.digest))
        require(len({r['mu_cP'] for r in result})>=3,'Select at least three distinct independent standards.')
        require(len({ref.meta['experiment_id'] for ref,_ in self.refs})==len(result),
                'Use one representative release per independent reference experiment.')
        return result

    @cached_property
    def mechanical(self):
        self.fluid()
        if self.example:
            return check_profile(json.loads((banks.ROOT/'fitted_profile.json').read_bytes()),self.mm/1000),{}
        require(self.c.origin=='physical','Measured setup or the supplied synthetic case required.')
        p=self.supplied
        require(p.get('setup_id')==self.m.get('apparatus') and p.get('evidence') and p.get('orientation'),
                'Supply the measured setup ID, orientation and evidence identifier.')
        for k in GEOMETRY:
            require(type(p.get(k)) in (float,int) and 0<=p[k]<1e5 and (p[k]>0 or k=='rod_length_m'),
                    'Measured geometry required for '+k)
        recorded=(self.m.get('condition') or {}).get('apparatus') or {}
        if str(p['setup_id']).startswith('rig-'):
            from ..m3.repository import setup
            rig=setup(p['setup_id'])
            if 'placement' in rig:
                require(recorded.get('geometry')==p['setup_id'] and p['orientation']==rig['orientation'],
                        'Profile orientation or apparatus differs from the recorded setup.')
                if 'placement' in p:
                    require(p['placement']==rig['placement'],'Profile sensor placement differs from this setup.')
                require(0 < self.mm < rig['placement']['available_mm'],
                        'Release exceeds measured travel for this setup.')
                for key in ('fill_m','wet_magnet_radius_m','rod_length_m','rod_radius_m'):
                    require(math.isclose(p[key],rig[key],rel_tol=.001),'Setup differs from the measured '+key)
        for k,v in [('mass_kg',p['mass_kg']),('k',p['k_Nm']),('radius_m',p['radius_m']),
                    ('vessel_mm',2000*p['vessel_radius_m'])]:
            if recorded.get(k) is not None:
                require(math.isclose(recorded[k],v,rel_tol=.001),'Setup differs from the saved '+k)
        require(p['fill_m']>2*(p['radius_m']+self.mm/1000) and p['wet_magnet_radius_m']<p['vessel_radius_m'],
                'Review wet geometry and stroke clearance.')
        if not p.get('fit_references'):
            require(p.get('calibration_id'),'Independent fitted profile and calibration ID required.')
            return check_profile(p,self.mm/1000),{}
        r=self.references
        qa=[item['qa'] for item in r]
        require(np.isfinite(qa).all() and np.ptp([a['stroke_mm'] for a in r])<.5,
                'Continuous fit needs equal-stroke, three-anchor reference trials.')
        require(max(abs(a['stroke_mm']-self.mm) for a in r)<.5,'Reference stroke differs from the unknown.')
        obs={k:p[k] for k in GEOMETRY}
        dims=[SimpleNamespace(mu_cP=a['mu_cP'],rho=a['density'],stroke_mm=a['stroke_mm']) for a in r]
        fit,sol=calibrate.fit(obs,dims,np.stack([a['y'] for a in r]),float(np.median(qa)))
        require(sol.success,'Reference fit did not converge.')
        require(np.sqrt(np.mean(sol.fun[:41*len(r)]**2))*.015<.06,'Reference residual too large.')
        return check_profile(fit,self.mm/1000),dict(cost=sol.cost,evaluations=sol.nfev,reference_hashes=[a['sha256'] for a in r])

    def fixed_grid(self):
        # MathLab direct_physics comparison, interpolating only the enclosing
        # four grid cells instead of recomputing the entire apparatus library.
        args,_=self.direct_data
        p=args[3]
        bank=banks.load()
        banks.support(bank,self.rho,self.mm)
        j,w=scoring.bracket(bank['rho'],self.rho)
        k,s=scoring.bracket(bank['amp'],self.mm)
        pp=[forward.profile_params(mu/1000,r,p,a/1000) for r in bank['rho'][j:j+2]
            for a in bank['amp'][k:k+2] for mu in bank['mu']]
        _,x,_,_,_=forward.simulate(pp,seconds=8,fs=40,substeps=5,nmem=32)
        u=(x[:,::2]/np.array(pp)[:,9,None]).reshape(4,len(bank['mu']),161)
        U=(1-w)*(1-s)*u[0]+(1-w)*s*u[1]+w*(1-s)*u[2]+w*s*u[3]
        err=np.mean((U[:,::2]-args[0][::10])**2,axis=1)
        return profile_loss(bank['mu'],err,.02**2)

    @cached_property
    def conditional_scores(self):
        w=self.fluid()
        p,fit=self.mechanical
        den=1+p['curvature']+p['cubic_sensor']
        observation(p['curvature']/den,p['cubic_sensor']/den)
        U,B,rhos,amps=conditional.library(MU,p,self.rho,self.mm)
        fixed=np.mean((B[0,0,0]-w.y)**2,axis=1)
        _,loss=self.score(w,U,B,rhos,amps)
        return fixed,loss[0],fit

    @cached_property
    def direct_data(self):
        w=self.fluid()
        require(len(w.anchors)==3,'Independent −A reference required.')
        p,_=self.mechanical
        gamma=p['cubic_sensor']/(1+p['curvature']+p['cubic_sensor'])
        dm=observation(w.qa,gamma)
        y,z,v,hist,alpha,beta,flags,jump=direct.extract(w.b,w.mask,w.t,w.anchors,p)
        require(flags=='PASS',flags)
        # Bound tiny measurement noise at an endpoint. Never extrapolate the inverse.
        lo=2*alpha-1
        bounded=np.clip(y,lo,1)
        excursion=float(np.max(abs(bounded-y)))
        require(excursion<=min(.01,4/self.signal['snr']),'Signal exceeds measured reference bracket.')
        u=direct.inverse_poly(bounded,alpha,beta)
        require(np.max(abs(u))<=1+1e-7 and np.max(abs(u+direct.a0(alpha,beta,u)-bounded))<1e-6,
                'Inverse left the calibrated bracket.')
        z=savgol_filter(u,11,3)
        v=savgol_filter(u,13,3,deriv=1,delta=direct.DT)
        v[0]=0
        hist=np.r_[0,fftconvolve(np.diff(v)/direct.DT,direct.H)[:800]]
        return (z,v,hist,p,self.rho,self.mm/1000),dict(alpha=alpha,gamma=gamma,min_derivative=dm,
             max_inverse_gain=1/dm,endpoint_excursion=excursion,endpoint_indices=np.flatnonzero(y!=bounded))

    @cached_property
    def losses(self):
        return direct.physical_grid(*self.direct_data[0],profiles=True)

    def inverse(self,i):
        args,obs=self.direct_data
        z,v,history,p,rho,A=args
        loss=self.losses[i]
        result=profile_loss(direct.MU,loss,.01)
        j=int(np.argmin(loss))
        def value(l):
            return direct.physical_grid(*args,MU=np.array([np.exp(l)]),profiles=True)[i][0]
        lo,hi=np.log(direct.MU[[max(0,j-1),min(j+1,len(loss)-1)]])
        sol=minimize_scalar(value,method='bounded',bounds=(lo,hi))
        mu=np.exp(sol.x) if sol.success and sol.fun<loss[j] else direct.MU[j]
        r=p['radius_m']
        speed=A*np.max(abs(v))
        M=p['mass_kg']+p['added_scale']*rho*2*np.pi*r**3/3
        omega=np.sqrt(p['k_Nm']/M)
        energy=.5*M*(A*v)**2+.5*p['k_Nm']*(A*z)**2+.25*p['cubic_Nm3']*(A*z)**4
        gain=np.max(energy)/max(energy[0],1e-15)
        result.update(grid_minimum_cP=direct.MU[j],candidate_cP=mu,refined_loss=value(np.log(mu)),
                      observation=obs,peak_speed_m_s=speed,conditional_mass_kg=M,energy_peak_ratio=gain,
                      peak_Re=2*r*rho*speed/(mu*.001),KC=np.pi*A/r,Womersley=r*np.sqrt(omega*rho/(mu*.001)),
                      flow_model='Conditional sphere and axial rod. Finite-Re history and confinement are approximate.')
        if i==1:
            sensitivity={}
            for factor in (.95,1.05):
                alt=dict(p,steady_scale=p['steady_scale']*factor)
                sensitivity[str(factor)]=direct.physical_grid(z,v,history,alt,rho,A)[1]
            result['drag_scale_sensitivity_cP']=sensitivity
            # Alternative smooth drag correlation, evaluated with the same
            # geometry, memory and amplitude. No model gets a decision weight.
            varied=direct.physical_grid(*args,alternative=True)
            result['alternative_drag_grid_cP']=varied[1]
        return result

    def score(self,w,U,B,rhos,amps):
        return scoring.scores(w.y[None].astype(np.float32),np.array([w.qa]),np.array([self.rho],float),
                              np.array([self.mm],float),U,B,rhos,amps)

    @cached_property
    def expanded(self):
        w=self.fluid()
        b=banks.load()
        banks.support(b,self.rho,self.mm)
        base,loss=self.score(w,b['displacement'],b['magnetic'],b['rho'],b['amp'])
        return b,base,loss

    def bayes(self,reference=False):
        b,_,loss=self.expanded
        weights=None
        if reference:
            weights=np.zeros((1,len(b['profiles'])))
            for ref in self.references:
                banks.support(b,ref['density'],ref['stroke_mm'])
                require(b['mu'][0]<=ref['mu_cP']<=b['mu'][-1],'Reference outside bank.')
                _,cost=scoring.scores(ref['y'][None].astype(np.float32),np.array([ref['qa']]),
                       np.array([ref['density']]),np.array([ref['stroke_mm']]),b['displacement'],b['magnetic'],
                       b['rho'],b['amp'])
                weights[0]-=np.array([np.interp(np.log(ref['mu_cP']),np.log(b['mu']),l) for l in cost[0]])*6/.04**2
        med,low,high=scoring.posterior(loss,b['mu'],weights)
        return dict(candidate_cP=med[0],range_cP=[low[0],high[0]],boundary=bool(low[0]==b['mu'][0] or high[0]==b['mu'][-1]),
                    interpretation='Heuristic central 95% range under synthetic weights',log_weights=weights)

    def water(self):
        w=self.fluid()
        b=banks.load(True)
        banks.support(b,self.rho,self.mm)
        waves=forward.interp_library(b,self.rho,self.mm)
        return profile_loss(b['mu_cP'],np.mean((waves-w.y)**2,axis=2))
