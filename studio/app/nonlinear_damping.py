"""Nested free-motion fits on the same signed ruler observations. No magnetic inversion."""
import math

import numpy as np
from scipy.optimize import least_squares

from . import linear_damping as linear, selection


VERSION = 'M8.5B-nonlinear-1'
LIMITS = dict(max_runs=4,max_rows=selection.MAX_ROWS,max_steps=8192,max_step_rad=.08,
              max_evaluations=40,max_condition=selection.LIMITS['max_condition'],
              min_aicc_gain=6.,min_relative_gain=.20,min_turns=7,
              max_spread=linear.LIMITS['max_rate_difference'])


def _trajectory(parameters, steps, cubic=0.):
    """RK4 in units of peak displacement and inverse reference angular frequency."""
    y,v,w,b = map(float,parameters[:4])
    q = float(parameters[4]) if len(parameters)==5 else 0.
    spring,drag = -w*w,-2*b
    def acceleration(x,speed):
        restoring = spring*x
        if cubic:
            restoring *= 1+cubic*x*x
        return restoring+(drag-q*abs(speed))*speed

    values = [y]
    for count,h in steps:
        half = .5*h
        for _ in range(count):
            a1 = acceleration(y,v)
            v2 = v+half*a1
            a2 = acceleration(y+half*v,v2)
            v3 = v+half*a2
            a3 = acceleration(y+half*v2,v3)
            v4 = v+h*a3
            a4 = acceleration(y+h*v3,v4)
            y += h*(v+2*v2+2*v3+v4)/6
            v += h*(a1+2*a2+2*a3+a4)/6
        values.append(y)
    return np.array(values)


def _fit(x, steps, scale, frequency, u, seed, *, cubic_bounds=None):
    """Use identical initial-state freedom and the measured equilibrium for both laws."""
    cubic = cubic_bounds is not None
    quadratic = len(seed)-int(cubic)==5
    lower,upper = [-1.5,-1.,.9,0.,0.],[1.5,1.,1.1,.5,1.]
    p = len(seed)
    if cubic:
        lower = lower[:p-1]+[cubic_bounds[0]]
        upper = upper[:p-1]+[cubic_bounds[1]]
    result = dict(parameters=p,converged=False,status='rejected')
    def positions(theta,grid):
        if cubic:
            return scale*_trajectory(theta[:-1],grid,float(theta[-1]))
        return scale*_trajectory(theta,grid)

    def residual(theta):
        return positions(theta,steps)-x

    try:
        fit = least_squares(residual,seed,bounds=(lower[:p],upper[:p]),x_scale='jac',
                            max_nfev=LIMITS['max_evaluations'])
        result.update(evaluations=int(fit.nfev),converged=bool(fit.success))
        if not fit.success:
            return dict(result,reason='The solver did not converge within its evaluation limit.')
        error = -fit.fun
        rms = float(np.sqrt(np.mean(error**2)))
        halved = [(2*n,.5*h) for n,h in steps]
        check = float(np.max(abs(positions(fit.x,halved)-x+error)))
        result.update(residual_rms_mm=rms,max_abs_residual_mm=float(np.max(abs(error))),
                      residuals_mm=error.tolist(),step_error_mm=check)
        if check>.1*u:
            return dict(result,reason='Halving the integration step changes motion by over a tenth of the ruler uncertainty.')
        if fit.active_mask.any():
            return dict(result,bound_mask=fit.active_mask.tolist(),reason='A fitted parameter reaches its bound.')
        scales = np.linalg.norm(fit.jac,axis=0)
        if np.any(scales==0):
            return dict(result,reason='Unresolved model parameter.')
        jac = fit.jac/scales
        condition = float(np.linalg.cond(jac))
        if not math.isfinite(condition) or condition>LIMITS['max_condition']:
            return dict(result,reason='The fitted terms cannot be separated reliably.')
        # First-order worst case for independent ruler errors and a shared zero error.
        influence = np.linalg.pinv(jac)/scales[:,None]
        sensitivity = u*(abs(influence).sum(axis=1)+abs(influence.sum(axis=1)))
        sensitivity = np.maximum(sensitivity,rms*np.linalg.norm(influence,axis=1))
    except (ValueError,FloatingPointError,OverflowError,np.linalg.LinAlgError):
        return dict(result,reason='Numerical failure in the displacement comparison.')

    y,v,w,b = fit.x[:4]
    # Gaussian AICc counts residual variance as an estimated parameter.
    k,n = p+1,len(x)
    score = 2*n*math.log(max(rms,1e-12))+2*k+2*k*(k+1)/(n-k-1)
    result.update(status='fitted',condition=condition,aicc=score,
                  initial_mm=y*scale,initial_velocity_mm_s=v*scale*frequency,
                  natural_rad_s=w*frequency,omega_sensitivity_rad_s=sensitivity[2]*frequency,
                  beta_per_s=b*frequency,beta_sensitivity_per_s=sensitivity[3]*frequency)
    if quadratic:
        result.update(q_per_m=fit.x[4]*1000/scale,q_sensitivity_per_m=sensitivity[4]*1000/scale)
    if cubic:
        result.update(cubic_fraction=fit.x[-1],cubic_sensitivity=sensitivity[-1])
    return result


def screen(report):
    """Use only rows that reached the signed ruler projection, even if its residual was large."""
    base = report['linear_damping']
    decision = report['recovery']['results']['mechanical_damping']
    out = dict(version=VERSION,qualified=False,status='withheld',limits=LIMITS.copy(),runs=[],
               model='x″ + 2βx′ + q|x′|x′ + ω₀²x = 0',run_count=0)
    if not base['runs']:
        return dict(out,reason=base['reason'])
    if base['status']=='conflict' or decision['status']!='conditional':
        return dict(out,status='conflict' if base['status']=='conflict' else 'withheld',
                    reason=base['reason'] if base['status']=='conflict' else decision['reason'])
    ready = 0
    for i,g in enumerate(base['runs']):
        run = dict(linear_run=i,start=g['start'],stop=g['stop'],status='withheld')
        out['runs'].append(run)
        if g.get('convergence')!='direct':
            run['reason'] = g['reason']
            continue
        run.update(observations=g['observations'],elapsed_s=g['elapsed_s'],
                   first_tick_us=g['first_tick_us'],last_tick_us=g['last_tick_us'],
                   projection_rms_mm=g['residual_rms_mm'])
        check = linear._coefficient(base['setup'],report['ruler']['setup'],g['half_log_loss'],
                                    g['half_period_s'],g['half_log_loss_range'],g['half_period_range_s'])
        if check['status']!='conditional':
            run.update(status=check['status'],reason=check['reason'])
        elif len(g['turn_rows'])<LIMITS['min_turns']:
            run['reason'] = 'Need at least three full cycles of resolved displacement.'
        elif ready>=LIMITS['max_runs'] or g['observations']>LIMITS['max_rows']:
            run['reason'] = 'This stretch exceeds the bounded comparison budget.'
        else:
            run.update(status='ready',reason='Refine to compare linear and quadratic velocity loss.')
            ready += 1
    out['run_count'] = len(out['runs'])
    if any(g['status']=='conflict' for g in out['runs']):
        return dict(out,status='conflict',reason='Spring and mass evidence conflicts with the observed motion.')
    if not ready:
        return dict(out,reason='No eligible ruler stretch. See the local checks.')
    return dict(out,status='ready',reason='Refine to test whether quadratic drag improves the displacement fit.')


def _grid(ticks,omega):
    steps = []
    for dt in np.diff(ticks):
        dt = float(dt)*1e-6*omega
        count = math.ceil(dt/LIMITS['max_step_rad'])
        steps.append((count,dt/count))
    return steps


def _compare(run, base, series):
    g = base['runs'][run['linear_run']]
    a,b = run['start'],run['stop']
    u = base['uncertainty_mm']
    x = series['displacement_mm'][a:b]-base['equilibrium_mm']
    scale = float(np.max(abs(x)))
    omega = math.hypot(math.pi,g['half_log_loss'])/g['half_period_s']
    steps = _grid(series['tick_us'][a:b],omega)
    total = sum(n for n,_ in steps)
    out = dict(run,status='withheld',steps=total)
    if total>LIMITS['max_steps']:
        return dict(out,reason='The time span exceeds the integration budget.')
    seed = [x[0]/scale,0.,1.,min(.4,g['envelope_per_s']/omega)]
    simple = _fit(x,steps,scale,omega,u,seed)
    out['linear'] = simple
    if simple['status']!='fitted':
        return dict(out,reason='Linear reference unavailable. '+simple['reason'])
    seed = [simple['initial_mm']/scale,simple['initial_velocity_mm_s']/(scale*omega),
            simple['natural_rad_s']/omega,simple['beta_per_s']/(2*omega),
            min(.8,simple['beta_per_s']/omega)]
    extra = _fit(x,steps,scale,omega,u,seed)
    out['quadratic'] = extra
    if extra['status']!='fitted':
        return dict(out,reason='Quadratic term unsupported. '+extra['reason'])
    delta = simple['aicc']-extra['aicc']
    gain = simple['residual_rms_mm']-extra['residual_rms_mm']
    out.update(aicc_gain=delta,rms_gain_mm=gain)
    if delta<LIMITS['min_aicc_gain'] or gain<max(u,LIMITS['min_relative_gain']*simple['residual_rms_mm']):
        return dict(out,reason='Improvement does not resolve the extra term beyond the ruler and model penalty.')
    span = float(np.ptp(x))
    if (extra['residual_rms_mm']>max(linear.LIMITS['rms_fraction']*span,linear.LIMITS['rms_uncertainties']*u)
            or extra['max_abs_residual_mm']>max(linear.LIMITS['max_row_fraction']*span,linear.LIMITS['row_uncertainties']*u)):
        return dict(out,reason='Large displacement residuals remain with quadratic drag.')
    w,dw = extra['natural_rad_s'],extra['omega_sensitivity_rad_s']
    beta,db = extra['beta_per_s'],extra['beta_sensitivity_per_s']
    q,dq = extra['q_per_m'],extra['q_sensitivity_per_m']
    if q<=dq or beta<=db or w-dw<=beta+db:
        return dict(out,reason='Ruler sensitivity cannot separate positive linear and quadratic terms.')
    setup = base['setup']
    k,ku = setup['k_Nm'],setup['k_u_Nm']
    mass = k/w**2
    if mass<setup['mass_kg']:
        return dict(out,status='conflict',reason='Fitted inertia is below the measured moving mass.')
    return dict(out,status='conditional',reason='Quadratic velocity loss improves the local displacement fit.',
                q_range_per_m=[q-dq,q+dq],implied_mass_kg=mass,quadratic_kg_per_m=mass*q,
                quadratic_range_kg_per_m=[(k-ku)*(q-dq)/(w+dw)**2,(k+ku)*(q+dq)/(w-dw)**2])


def refine(report, series):
    result = report['nonlinear_damping']
    if result['status']!='ready':
        return result
    runs = [_compare(g,report['linear_damping'],series) if g['status']=='ready' else g
            for g in result['runs']]
    out = dict(result,runs=runs)
    q = [g['quadratic']['q_per_m'] for g in runs if g['status']=='conditional']
    if (any(g['status']=='conflict' for g in runs)
            or len(q)>1 and np.ptp(q)>LIMITS['max_spread']*np.median(q)):
        return dict(out,status='conflict',reason='Incompatible local evidence. Keep the stretches separate.')
    if not q:
        return dict(out,status='withheld',reason='No stretch resolves additional quadratic loss.')
    return dict(out,status='conditional',reason='Local model comparison only. No viscosity or trial decision.')


def preview(result):
    runs = []
    for g in result['runs'][:12]:
        summary = dict(g)
        for key in ('linear','quadratic'):
            if key in g:
                summary[key] = {k:v for k,v in g[key].items() if k!='residuals_mm'}
        runs.append(summary)
    return dict(result,runs=runs)
