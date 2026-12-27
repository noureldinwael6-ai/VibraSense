"""One exponential velocity memory, fitted only on observed signed ruler intervals."""
import math

import numpy as np
from scipy.optimize import least_squares

from . import linear_damping, nonlinear_damping


VERSION = 'M8.5B-history-1'
LIMITS = dict(min_hold_rows=20, max_cue_rows=5, min_history_times=3., min_time_ticks=4.,
              min_transient_times=2., max_evaluations=50, max_seed_spread=.05,
              **{k:nonlinear_damping.LIMITS[k] for k in
                 ('max_condition','min_aicc_gain','min_relative_gain','max_spread')})


def screen(report, series):
    """Reuse the common signed-row, setup, uncertainty and free-motion checks."""
    drag = report['nonlinear_damping']
    out = dict(version=VERSION,qualified=False,status='withheld',limits=LIMITS.copy(),
               model='x″ + ω₀²x + g h = 0, h′ = x′ − h/τ',runs=[],run_count=0,
               initial_state='Fit position, velocity and memory at the first turn. Check memory against the recorded hold.',
               prehistory='Before the observed hold, assume |h| at its start is at most twice the observed excursion.')
    if drag['status']!='ready':
        return dict(out,status=drag['status'],reason=drag['reason'])
    release = report['release_row']
    out.update(release_row=release)
    stages = series['stage']
    holds = np.flatnonzero(np.isin(stages[:release],['positive','negative','hold']))
    if not len(holds) or release-1-holds[-1]>LIMITS['max_cue_rows']:
        return dict(out,reason='Need a recorded steady hold just before release to check prior motion.')
    stop = int(holds[-1])+1
    start = stop-1
    while start>0 and stages[start-1]==stages[stop-1]:
        start -= 1
    base = report['linear_damping']
    u = base['uncertainty_mm']
    hold = series['displacement_mm'][start:stop]-base['equilibrium_mm']
    out.update(hold_start=start,hold_stop=stop)
    if (len(hold)<LIMITS['min_hold_rows'] or not series['reliable'][start:stop].all()
            or not np.all(stages[stop:release]=='pre_release')
            or np.ptp(hold)>4*u or abs(np.median(hold))<=4*u):
        return dict(out,reason='The observed hold is too short, unstable or indistinguishable from equilibrium.')
    for g in drag['runs']:
        run = dict(g)
        out['runs'].append(run)
        if run['status']!='ready':
            continue
        a = g['start']
        if not np.all(stages[release:a]=='post_release') or not series['reliable'][release:a].all():
            run.update(status='withheld',reason='Need uninterrupted observed motion from release to the first turn.')
            continue
        run.update(history_s=float(series['tick_us'][a]-series['tick_us'][start])*1e-6,
                   reason='Refine to compare exponential memory with linear damping.')
    out['run_count'] = len(out['runs'])
    if not any(g['status']=='ready' for g in out['runs']):
        return dict(out,reason='No supported stretch has a continuous history from the hold.')
    return dict(out,status='ready',reason='Refine to check whether earlier motion helps explain the displacement.')


def _modes(t, theta):
    a,b,beta,w,c,lam = theta
    return np.exp(-beta*t)*(a*np.cos(w*t)+b*np.sin(w*t))+c*np.exp(-lam*t)


def _fit(t, x, u, reference):
    """Exact underdamped solution with a free real transient. No regular-grid interpolation."""
    w = math.sqrt(reference['natural_rad_s']**2-reference['beta_per_s']**2)
    beta = reference['beta_per_s']
    scale = float(np.max(abs(x)))
    result = dict(parameters=6,converged=False,starts=[])
    solutions = []
    for lam in (1./t[-1],w/2):
        basis = np.column_stack([np.exp(-beta*t)*np.cos(w*t),np.exp(-beta*t)*np.sin(w*t),np.exp(-lam*t)])
        a,b,c = np.linalg.lstsq(basis,x,rcond=None)[0]
        initial = [a,b,beta,w,c,lam]
        bounds = ([-2*scale,-2*scale,0.,.85*w,-2*scale,0.],
                  [2*scale,2*scale,.5*w,1.15*w,2*scale,2*w])
        fit = least_squares(lambda p:_modes(t,p)-x,initial,bounds=bounds,x_scale='jac',
                            max_nfev=LIMITS['max_evaluations'])
        result['starts'].append(dict(seed_per_s=lam,evaluations=int(fit.nfev),
                                     converged=bool(fit.success),transient_per_s=fit.x[5],
                                     residual_rms_mm=float(np.sqrt(np.mean(fit.fun**2)))))
        if not fit.success:
            return dict(result,reason='The memory solver did not converge within its evaluation limit.')
        solutions.append(fit)
    fit = min(solutions,key=lambda v:v.cost)
    a,b,beta,w,c,lam = fit.x
    rms = float(np.sqrt(np.mean(fit.fun**2)))
    # Same Gaussian residual score as the four-parameter linear refit, including variance.
    n,k = len(x),7
    result.update(converged=True,residual_rms_mm=rms,max_abs_residual_mm=float(max(abs(fit.fun))),
                  residuals_mm=(-fit.fun).tolist(),aicc=2*n*math.log(max(rms,1e-12))+2*k+2*k*(k+1)/(n-k-1),
                  cos_mm=a,sin_mm=b,beta_per_s=beta,damped_rad_s=w,transient_mm=c,transient_per_s=lam)
    if any(v.active_mask.any() for v in solutions):
        return dict(result,reason='A fitted parameter reaches its bound.')
    if abs(solutions[0].x[5]-solutions[1].x[5])>LIMITS['max_seed_spread']*lam:
        return dict(result,reason='Different starting rates give ambiguous transient decay.')
    scales = np.linalg.norm(fit.jac,axis=0)
    if np.any(scales==0):
        return dict(result,reason='Unresolved memory term.')
    jac = fit.jac/scales
    condition = float(np.linalg.cond(jac))
    if not math.isfinite(condition) or condition>LIMITS['max_condition']:
        return dict(result,reason='The transient and oscillatory terms cannot be separated reliably.')
    influence = np.linalg.pinv(jac)/scales[:,None]
    # One uncertainty at each observed position and another shared by the equilibrium.
    change = u*(abs(influence).sum(axis=1)+abs(influence.sum(axis=1)))
    change = np.maximum(change,rms*np.linalg.norm(influence,axis=1))
    db,dw,dc,dl = change[2:]
    result.update(condition=condition,beta_sensitivity_per_s=db,frequency_sensitivity_rad_s=dw,
                  amplitude_sensitivity_mm=dc,transient_sensitivity_per_s=dl)
    if abs(c)<=dc or lam<=dl or beta<=db or w<=dw:
        return dict(result,reason='Ruler sensitivity cannot resolve a distinct decaying transient.')
    if lam*t[-1]<LIMITS['min_transient_times'] or 1/(lam+2*beta)<LIMITS['min_time_ticks']*np.diff(t).max():
        return dict(result,reason='The recording or sampling interval does not resolve the decay times.')
    return result


def _memory(t, x, rate):
    """Exact convolution of each observed secant velocity with the exponential kernel."""
    dt = np.diff(t)
    weights = np.exp(rate*(t[1:]-t[-1]))*(-np.expm1(-rate*dt))/(rate*dt)
    return float(weights@np.diff(x))


def _check_history(t, x, rate, initial, u):
    predicted = _memory(t,x,rate)
    alternate = np.r_[np.arange(0,len(t)-1,2),len(t)-1]
    change = abs(_memory(t[alternate],x[alternate],rate)-predicted)
    initial_limit = 2*float(np.max(abs(x)))
    carry = initial_limit*math.exp(-rate*t[-1])
    return dict(from_motion_mm=predicted,initial_limit_mm=initial_limit,remaining_limit_mm=carry,
                grid_change_mm=change,discrepancy_mm=abs(predicted-initial),allowance_mm=carry+2*u+change)


def _compare(run, refit, base, series, start):
    out = dict(run,status='withheld')
    simple = refit.get('linear')
    if not simple or simple['status']!='fitted':
        return dict(out,reason='Need a converged linear refit on the same observations.')
    u = base['uncertainty_mm']
    rms = simple['residual_rms_mm']
    out.update(linear_rms_mm=rms,linear_aicc=simple['aicc'])
    if rms<=u:
        return dict(out,reason='The linear residual is already within ruler uncertainty. Memory is unresolved.')
    i,j = run['start'],run['stop']
    ticks = series['tick_us']
    t = (ticks[i:j]-ticks[i])*1e-6
    x = series['displacement_mm'][i:j]-base['equilibrium_mm']
    try:
        m = _fit(t,x,u,simple)
    except (ValueError,OverflowError,FloatingPointError,np.linalg.LinAlgError):
        return dict(out,reason='Numerical failure in the memory comparison.')
    out['memory'] = m
    if 'aicc' in m:
        out.update(aicc_gain=out['linear_aicc']-m['aicc'],rms_gain_mm=rms-m['residual_rms_mm'])
    if 'reason' in m:
        return dict(out,reason=m['reason'])
    if out['aicc_gain']<LIMITS['min_aicc_gain'] or out['rms_gain_mm']<max(u,LIMITS['min_relative_gain']*rms):
        return dict(out,reason='Memory does not improve the fit enough to justify the extra terms.')
    limits = linear_damping.LIMITS
    span = float(np.ptp(x))
    if (m['residual_rms_mm']>max(limits['rms_fraction']*span,limits['rms_uncertainties']*u)
            or m['max_abs_residual_mm']>max(limits['max_row_fraction']*span,limits['row_uncertainties']*u)):
        return dict(out,reason='Large displacement residuals remain with memory.')

    # Match (s+λ)((s+β)²+w²) to (s+1/τ)(s²+ω₀²)+g s.
    a,b,c = m['cos_mm'],m['sin_mm'],m['transient_mm']
    beta,w,lam = m['beta_per_s'],m['damped_rad_s'],m['transient_per_s']
    rate = lam+2*beta
    spring = (w*w+beta*beta)*lam/rate
    g = 2*beta*((w*w+beta*beta)/rate+lam)
    h = ((w*w-beta*beta-spring)*a+2*beta*w*b-(lam*lam+spring)*c)/g
    m.update(initial_mm=a+c,initial_velocity_mm_s=w*b-beta*a-lam*c,initial_memory_mm=h)
    if rate*run['history_s']<LIMITS['min_history_times']:
        return dict(out,reason='Too little recorded history to bound memory from before the hold.')
    past = _check_history((ticks[start:i+1]-ticks[start])*1e-6,
                          series['displacement_mm'][start:i+1]-base['equilibrium_mm'],rate,h,u)
    out['history_check'] = past
    if past['grid_change_mm']>u:
        return dict(out,reason='The reconstructed memory depends too strongly on the sampling grid.')
    if past['discrepancy_mm']>past['allowance_mm']:
        return dict(out,status='conflict',reason='The fitted initial memory conflicts with the observed release history.')
    setup = base['setup']
    mass = setup['k_Nm']/spring
    if mass<setup['mass_kg']:
        return dict(out,status='conflict',reason='Implied inertia falls below the measured moving mass.')
    if refit['status']=='conditional':
        return dict(out,status='conflict',reason='Both memory and quadratic drag improve on linear loss. Keep the models separate.')
    db,dw,dl = m['beta_sensitivity_per_s'],m['frequency_sensitivity_rad_s'],m['transient_sensitivity_per_s']
    slow,fast = rate-dl-2*db,rate+dl+2*db
    # Interval arithmetic over the local parameter sensitivity box.
    lower = 2*(beta-db)*(((beta-db)**2+(w-dw)**2)/fast+lam-dl)
    upper = 2*(beta+db)*(((beta+db)**2+(w+dw)**2)/slow+lam+dl)
    return dict(out,status='conditional',reason='A single exponential memory improves the local displacement fit.',
                tau_s=1/rate,tau_range_s=[1/fast,1/slow],coupling_per_s2=g,coupling_range_per_s2=[lower,upper],
                natural_rad_s=math.sqrt(spring),implied_mass_kg=mass)


def refine(report, series, nonlinear):
    result = report['history_damping']
    if result['status']!='ready':
        return result
    runs = [_compare(g,nonlinear['runs'][i],report['linear_damping'],series,result['hold_start'])
            if g['status']=='ready' else g for i,g in enumerate(result['runs'])]
    out = dict(result,runs=runs)
    supported = [g for g in runs if g['status']=='conditional']
    for key in ('tau_s','coupling_per_s2'):
        values = [g[key] for g in supported]
        if len(values)>1 and np.ptp(values)>LIMITS['max_spread']*np.median(values):
            return dict(out,status='conflict',reason='Memory estimates disagree across stretches. Keep them separate.')
    if any(g['status']=='conflict' for g in runs):
        return dict(out,status='conflict',reason='Conflicting local evidence. Check the individual stretches.')
    if not supported:
        return dict(out,status='withheld',reason='No stretch resolves exponential memory beyond linear damping.')
    return dict(out,status='conditional',reason='Local comparison under a single memory law. No viscosity or trial decision.')


def preview(result):
    runs = []
    for g in result['runs'][:12]:
        summary = dict(g)
        if 'memory' in g:
            summary['memory'] = {k:v for k,v in g['memory'].items() if k!='residuals_mm'}
        runs.append(summary)
    return dict(result,runs=runs)
