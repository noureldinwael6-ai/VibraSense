"""Documented reduced-order viscous oscillator.  This is not CFD or verified hardware twin."""
from __future__ import annotations
import math
import numpy as np
from scipy.integrate import solve_ivp


def simulate(settings):
    k=float(settings.get('k',7));m=float(settings.get('mass_kg',.085));r=float(settings.get('radius_mm',15))*.001
    rho=float(settings.get('density',1000));mu=float(settings.get('mu_cp',10))*.001
    A=float(settings.get('amplitude_mm',35))*.001;seconds=float(settings.get('seconds',12))
    Ca=float(settings.get('added_mass',.5));wall=float(settings.get('drag_multiplier',1.))
    c0=float(settings.get('dry_c',.005));Fc=float(settings.get('friction_n',.0002));eta=float(settings.get('cubic_eta',0))
    if not all(map(math.isfinite,[k,m,r,rho,mu,A,seconds,Ca,wall,c0,Fc,eta])):raise ValueError('Finite physical values required.')
    if not(.5<=k<=30 and .02<=m<=.8 and .003<=r<=.05 and 400<=rho<=2000 and .0001<=mu<=30 and .001<=A<=.08 and 1<=seconds<=30 and 0<=Ca<=2 and .1<=wall<=20 and 0<=c0<=1 and 0<=Fc<=.1 and -.3<=eta<=1):
        raise ValueError('Outside supported illustrative geometry or solver range.')
    V=4/3*math.pi*r**3;area=math.pi*r*r;M=m+Ca*rho*V;k3=k*eta/(.035**2)
    v0=float(settings.get('initial_velocity',0))
    if not math.isfinite(v0) or abs(v0)>1.0:
        raise ValueError('Initial velocity must be a finite value within +/-1 m/s.')
    if rho*V>=m:
        raise ValueError('Buoyancy exceeds the assembly weight: this hanging tension-spring model cannot maintain its assumed equilibrium.')
    if k+3*k3*A*A<=0:
        raise ValueError('Unstable spring stiffness at this amplitude. Reduce cubic softening or initial stretch.')
    eq=(m-rho*V)*9.80665/k
    def drag(v):
        re=2*rho*r*abs(v)/mu
        if re<1e-10:return 0.,re
        # Clift-Gauvin smooth drag coefficient (steady sphere approximation, not transient CFD)
        Cd=24/re*(1+.15*re**.687)+.42/(1+42500/re**1.16)
        return .5*rho*Cd*area*wall*v*abs(v),re
    def rhs(t,y):
        x,v=y;fd,_=drag(v)
        return [v,(-k*x-k3*x**3-c0*v-Fc*math.tanh(v/.0003)-fd)/M]
    t=np.linspace(0,seconds,min(2500,int(seconds*100)+1))
    sol=solve_ivp(rhs,(0,seconds),(A,v0),t_eval=t,rtol=1e-8,atol=1e-10,max_step=.015)
    if not sol.success or not np.isfinite(sol.y).all():raise ValueError('Numerical integration failed for selected parameters.')
    x,v=sol.y; acc=np.array([rhs(tt,[xx,vv])[1] for tt,xx,vv in zip(t,x,v)])
    energy=.5*M*v**2+.5*k*x**2+.25*k3*x**4
    re=np.array([drag(q)[1] for q in v]);diss=np.maximum(0,energy[0]-energy)
    # Sample visualizations can chart easily without sending 2500 points.
    stride=max(1,len(t)//700)
    records=[[round(float(t[i]),4),float(x[i]*1000),float(v[i]),float(acc[i]),float(energy[i]),float(re[i])] for i in range(0,len(t),stride)]
    cd_nom=6*math.pi*mu*r*wall+c0
    linear_ratio=cd_nom/(2*math.sqrt(k*M))
    omega=math.sqrt(k/M)
    return {'series':records,'columns':['time_s','x_mm_relative_equilibrium','velocity_m_s','acceleration_m_s2','energy_J','Re'],
      'parameters':{'k_N_m':k,'mass_kg':m,'effective_mass_kg':M,'radius_mm':r*1000,'density_kg_m3':rho,'mu_cP':mu*1000,'release_mm':A*1000,
                    'buoyancy_force_N':rho*V*9.80665,'equilibrium_spring_extension_mm':eq*1000,'estimated_linear_damping_ratio':linear_ratio,
                    'estimated_undamped_frequency_hz':omega/(2*math.pi),'viscous_damping_low_Re_N_s_m':cd_nom},
      'regime_note':('No guaranteed oscillations at this setting' if linear_ratio>=1 else 'Potential underdamped response, nonlinear drag can alter it'),
      'models':['Nonlinear elastic term optional','Clift–Gauvin quasi-steady sphere drag','Ideal sphere added mass','Dry linear and smoothed Coulomb friction','Buoyancy shifts static equilibrium'],
      'limitations':['Not transient CFD','Not a measurement','Not a validated model of the actual vessel, probe shape, sensor geometry or temperature drift','Steady sphere drag extrapolated to oscillatory motion','Nominal mass/radius require physical verification'],
      'source':'PHYSICS_SIMULATION_ONLY','solver':'scipy.solve_ivp RK45 rtol=1e-8 atol=1e-10'}
