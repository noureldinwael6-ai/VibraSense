"""Bounded inverse comparison of cubic restoring force and velocity loss."""
import math

import numpy as np

from . import linear_damping as linear, nonlinear_damping as drag


VERSION = 'M8.5B-inverse-1'
LIMITS = dict(drag.LIMITS,cubic_bounds=[-.22,.40],max_start_spread=.03)


def screen(report):
    """Use the signed ruler rows and budgets of the numerical oscillator refits."""
    ref = report['nonlinear_damping']
    out = dict(version=VERSION,status=ref['status'],qualified=False,limits=LIMITS.copy(),
               model='x″ + 2βx′ + q|x′|x′ + ω₀²x(1 + k₃x²/k) = 0',
               assumption='Measured k sets small-displacement stiffness. Constant effective mass. Free motion.',
               release_row=report['release_row'],runs=[],run_count=0)
    if ref['status']!='ready':
        return dict(out,reason=ref['reason'])
    base = report['linear_damping']
    out.update(revision=base['revision'],equilibrium_mm=base['equilibrium_mm'],uncertainty_mm=base['uncertainty_mm'])
    for g in ref['runs']:
        run = dict(g)
        if g['status']=='ready':
            run['reason'] = 'Refine to test a cubic restoring force against linear and quadratic loss.'
        out['runs'].append(run)
    out['run_count'] = len(out['runs'])
    return dict(out,reason='Refine to test whether the restoring force changes with displacement.')


def _solve(x, steps, scale, omega, u, simple, joint):
    """Two signed stiffness starts, with different drag partitions for the joint model."""
    trials,starts = [],[]
    for fraction,q in ((-.08,.015),(.14,.10)):
        seed = [simple['initial_mm']/scale,simple['initial_velocity_mm_s']/(scale*omega),
                simple['natural_rad_s']/omega,simple['beta_per_s']/omega]
        if joint:
            seed[3] *= .6
            seed.append(q)
        seed.append(fraction)
        fit = drag._fit(x,steps,scale,omega,u,seed,cubic_bounds=LIMITS['cubic_bounds'])
        starts.append(dict(normalized_seed=seed,**{k:v for k,v in fit.items() if k!='residuals_mm'}))
        trials.append(fit)
    if any(f['status']!='fitted' for f in trials):
        failed = next(f for f in trials if f['status']!='fitted')
        return dict(failed,starts=starts)
    best = min(trials,key=lambda f:f['residual_rms_mm'])
    keys = ['cubic_fraction','beta_per_s','natural_rad_s']
    if joint:
        keys.append('q_per_m')
    spread = {k:abs(trials[0][k]-trials[1][k])/max(abs(best[k]),1e-12) for k in keys}
    out = dict(best,starts=starts,start_spread=spread)
    if max(spread.values())>LIMITS['max_start_spread']:
        return dict(out,status='rejected',reason='The two starts lead to incompatible parameter estimates.')
    return out


def _improves(fit, comparisons, u):
    """All comparisons use the same measured rows and residual variance convention."""
    gains = {}
    for name,ref in comparisons.items():
        gain = ref['residual_rms_mm']-fit['residual_rms_mm']
        delta = ref['aicc']-fit['aicc']
        threshold = max(u,LIMITS['min_relative_gain']*ref['residual_rms_mm'])
        gains[name] = dict(rms_mm=gain,required_mm=threshold,aicc=delta,
                           resolved=bool(gain>=threshold and delta>=LIMITS['min_aicc_gain']))
    fit['improvements'] = gains
    return all(item['resolved'] for item in gains.values())


def _physical(out, selected, setup, u, span):
    fit = out[selected]
    scale = out['scale_mm']
    h,dh = fit['cubic_fraction'],fit['cubic_sensitivity']
    w,dw = fit['natural_rad_s'],fit['omega_sensitivity_rad_s']
    beta,db = fit['beta_per_s'],fit['beta_sensitivity_per_s']
    if (fit['residual_rms_mm']>max(linear.LIMITS['rms_fraction']*span,linear.LIMITS['rms_uncertainties']*u)
            or fit['max_abs_residual_mm']>max(linear.LIMITS['max_row_fraction']*span,linear.LIMITS['row_uncertainties']*u)):
        return dict(out,reason='Large displacement residuals remain after fitting the restoring force.')
    if abs(h)<=dh or beta<=db or w-dw<=beta+db:
        return dict(out,reason='Ruler sensitivity cannot separate cubic stiffness and underdamped linear loss.')
    if selected=='joint' and fit['q_per_m']<=fit['q_sensitivity_per_m']:
        return dict(out,reason='Linear and quadratic losses cannot be separated under ruler sensitivity.')
    # dF/dx = k(1 + 3h(x/scale)²). Include position and shared zero uncertainty.
    if 1+3*(h-dh)*(1+2*u/scale)**2<=0:
        return dict(out,status='conflict',reason='Positive spring slope is unresolved over the observed travel.')
    lo,hi = LIMITS['cubic_bounds']
    if h-dh<=lo or h+dh>=hi:
        return dict(out,reason='Cubic sensitivity reaches a model bound.')
    k,ku = setup['k_Nm'],setup['k_u_Nm']
    mass = k/w**2
    if mass<setup['mass_kg']:
        return dict(out,status='conflict',reason='Fitted inertia is below the measured moving mass.')
    length2 = (scale*.001)**2
    corners = [stiffness*f/length2 for stiffness in (k-ku,k+ku) for f in (h-dh,h+dh)]
    return dict(out,status='conditional',selected=selected,implied_mass_kg=mass,
                cubic_N_m3=k*h/length2,cubic_range_N_m3=[min(corners),max(corners)],
                reason='Cubic restoring force is resolved with '+('linear and quadratic loss.' if selected=='joint'
                       else 'linear loss. No separate quadratic term is resolved.'))


def _compare(run, base, series, ref, history, likelihood):
    i = run['linear_run']
    out = dict(run,status='withheld')
    alternatives = {}
    for name,result in [('history',history),('likelihood',likelihood)]:
        local = next((item for item in result['runs'] if item['linear_run']==i),result)
        alternatives[name] = local['status']
    out.update(alternatives=alternatives)
    simple,quad = ref.get('linear'),ref.get('quadratic')
    if not simple or simple['status']!='fitted':
        return dict(out,reason='Need a converged linear reference on the same rows.')
    u = base['uncertainty_mm']
    out['linear_rms_mm'] = simple['residual_rms_mm']
    if quad and 'residual_rms_mm' in quad:
        out['quadratic_rms_mm'] = quad['residual_rms_mm']
    if simple['residual_rms_mm']<=u:
        return dict(out,reason='Linear residuals are already within ruler uncertainty.')
    if 'conditional' in alternatives.values() or alternatives['history']=='conflict' or ref['status']=='conflict':
        return dict(out,status='conflict',reason='Competing motion evidence prevents attributing the change to the spring.')
    comparisons = dict(linear=simple)
    if quad and quad['status']=='fitted':
        comparisons['quadratic'] = quad
        if quad['residual_rms_mm']<=u:
            return dict(out,reason='Quadratic drag already fits within ruler uncertainty.')
    elif quad and quad.get('bound_mask')==[0,0,0,0,-1]:
        out['quadratic_at_zero'] = True
    else:
        return dict(out,reason='Quadratic comparison unresolved away from the zero-drag limit.')

    a,b = run['start'],run['stop']
    turn = base['runs'][i]
    x = series['displacement_mm'][a:b]-base['equilibrium_mm']
    scale = float(np.max(abs(x)))
    omega = math.hypot(math.pi,turn['half_log_loss'])/turn['half_period_s']
    steps = drag._grid(series['tick_us'][a:b],omega)
    out.update(scale_mm=scale,reference_rad_s=omega,steps=ref['steps'])
    cubic = _solve(x,steps,scale,omega,u,simple,False)
    out['cubic'] = cubic
    if cubic['status']!='fitted':
        return dict(out,reason='Cubic fit rejected. '+cubic['reason'])
    selected = 'cubic'
    resolved = _improves(cubic,comparisons,u)
    if cubic['residual_rms_mm']>u:
        joint = _solve(x,steps,scale,omega,u,simple,True)
        out['joint'] = joint
        if joint['status']!='fitted':
            return dict(out,reason='Joint fit rejected. '+joint['reason'])
        if _improves(joint,dict(comparisons,cubic=cubic),u):
            selected,resolved = 'joint',True
        elif joint['improvements']['cubic']['resolved']:
            return dict(out,reason='Adding both terms does not distinguish cubic stiffness from drag.')
    if not resolved:
        return dict(out,reason='The improvement does not resolve cubic stiffness beyond simpler fits.')
    return _physical(out,selected,base['setup'],u,float(np.ptp(x)))


def refine(report, series, nonlinear, history, likelihood):
    result = report['nonlinear_inverse']
    if result['status']!='ready':
        return result
    runs = [_compare(g,report['linear_damping'],series,nonlinear['runs'][g['linear_run']],history,likelihood)
            if g['status']=='ready' else g for g in result['runs']]
    out = dict(result,runs=runs)
    values = [g['cubic_N_m3'] for g in runs if g['status']=='conditional']
    if (nonlinear['status']=='conflict' or any(g['status']=='conflict' for g in runs)
            or len(values)>1 and np.ptp(values)>LIMITS['max_spread']*np.median(np.abs(values))):
        return dict(out,status='conflict',reason='Incompatible local evidence. Keep the estimates separate.')
    if not values:
        return dict(out,status='withheld',reason='No stretch identifies an additional cubic spring term.')
    return dict(out,status='conditional',reason='Local spring response only. No viscosity or trial decision.')


def preview(result):
    runs = []
    for g in result['runs'][:12]:
        summary = dict(g)
        for key in ('cubic','joint'):
            if key in g:
                summary[key] = {k:v for k,v in g[key].items() if k not in ('starts','residuals_mm')}
        runs.append(summary)
    return dict(result,runs=runs)
