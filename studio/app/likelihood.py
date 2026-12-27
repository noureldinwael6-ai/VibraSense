"""Conditional local profile likelihood for the signed free-oscillator decay rate."""
import math

import numpy as np
from scipy.optimize import brentq, least_squares, minimize_scalar

from . import linear_damping as linear


VERSION = 'M8.5B-likelihood-1'
LIMITS = dict(likelihood_ratio=8., max_evaluations=48, max_root_steps=40,
              max_condition=linear.LIMITS['max_condition'], max_spread=linear.LIMITS['max_rate_difference'],
              max_lags=10, max_rms_scales=2., max_phase_drift_rad=math.pi/2)


def screen(report):
    """Only consider the same qualified rows as the linear and numerical comparisons."""
    base,drag = report['linear_damping'],report['nonlinear_damping']
    out = dict(version=VERSION,status='withheld',qualified=False,limits=LIMITS.copy(),runs=[],run_count=0,
               model='exp(−βt) [A cos(ωt) + B sin(ωt)] about measured equilibrium',
               likelihood='Independent Gaussian displacement errors. Working σ = ruler uncertainty. No priors.',
               parameter='β (1/s)',nuisance='A, B (mm) and damped angular frequency ω (rad/s)',
               interpretation='Local relative likelihood at least 1/8 of maximum. No confidence or coverage claim.')
    if base['status']!='conditional' or drag['status']!='ready':
        blocked = base if base['status']!='conditional' else drag
        return dict(out,status=blocked['status'],reason=blocked['reason'])
    out.update(revision=base['revision'],release_row=base['release_row'],
               equilibrium_mm=base['equilibrium_mm'],sigma_mm=base['uncertainty_mm'])
    for g in drag['runs']:
        turn = base['runs'][g['linear_run']]
        run = dict(g)
        out['runs'].append(run)
        if g['status']!='ready':
            continue
        if turn['status']!='conditional' or turn['coefficient']['status']!='conditional':
            run.update(status='withheld',reason=turn.get('coefficient',turn)['reason'])
            continue
        run.update(turn_beta_per_s=turn['beta_per_s'],turn_range_per_s=turn['beta_range_per_s'],
                   reason='Refine to measure local likelihood support for linear decay.')
    out['run_count'] = len(out['runs'])
    if not any(g['status']=='ready' for g in out['runs']):
        return dict(out,reason='Need a supported linear stretch with a checked spring and moving mass.')
    return dict(out,status='ready',reason='Refine to compare plausible decay rates on these ruler rows.')


class _Unresolved(Exception):
    """A solver or identifiability check failed on this stretch."""


def _project(t, x, beta, w):
    basis = np.exp(-beta*t[:,None])*np.column_stack((np.cos(w*t),np.sin(w*t)))
    ab,_,rank,_ = np.linalg.lstsq(basis,x,rcond=None)
    if rank!=2:
        raise _Unresolved('The sine and cosine components cannot be separated.')
    return x-basis@ab,ab,basis


def _joint(t, x, seed, bounds):
    def residual(p):
        return _project(t,x,*p)[0]
    fit = least_squares(residual,seed,bounds=bounds,x_scale='jac',max_nfev=LIMITS['max_evaluations'])
    if not fit.success or fit.active_mask.any():
        raise _Unresolved('The likelihood optimum did not converge inside the search bounds.')
    return dict(beta_per_s=fit.x[0],damped_rad_s=fit.x[1],evaluations=int(fit.nfev),rss_mm2=2*fit.cost)


def _residual_check(error, scale, u):
    n = len(error)
    centered = error-error.mean()
    norm = centered@centered
    # Floating-point remnants of an exact analytic trace cannot diagnose dependence.
    lags = []
    if math.sqrt(norm/n)>scale*1e-10:
        lags = [float(centered[i:]@centered[:-i]/norm) for i in range(1,min(n//5,LIMITS['max_lags'])+1)]
    return dict(residual_rms_mm=float(np.sqrt(np.mean(error**2))),mean_residual_mm=float(error.mean()),
                max_abs_residual_mm=float(max(abs(error))),residuals_mm=error.tolist(),
                correlations=lags,max_abs_correlation=max(map(abs,lags),default=None),
                correlation_limit=3.5/math.sqrt(n),mean_limit_mm=4*u/math.sqrt(n))


def _profile(t, x, u, best, bounds, out):
    """Refit the nuisance frequency at every β, projecting out A and B exactly."""
    beta = best['beta_per_s']
    low,high = bounds
    points = {beta:dict(best,log_likelihood_drop=0.)}
    def point(rate):
        if rate not in points:
            def rss(w):
                e = _project(t,x,rate,w)[0]
                return e@e
            fit = minimize_scalar(rss,method='bounded',bounds=(low[1],high[1]),
                                  options=dict(xatol=1e-10,maxiter=LIMITS['max_evaluations']))
            if not fit.success or not np.isfinite(fit.fun):
                raise _Unresolved('Frequency profiling did not converge.')
            drop = (fit.fun-best['rss_mm2'])/(2*u*u)
            if drop < -1e-5:
                raise _Unresolved('A profile point improves on the fitted optimum. The solution is ambiguous.')
            points[rate] = dict(beta_per_s=rate,damped_rad_s=fit.x,evaluations=int(fit.nfev),
                                rss_mm2=fit.fun,log_likelihood_drop=drop)
        return points[rate]

    def interval(factor):
        target = factor**2*math.log(LIMITS['likelihood_ratio'])
        def gap(rate):
            return point(rate)['log_likelihood_drop']-target
        ends = []
        for boundary in (low[0],high[0]):
            if gap(boundary)<=0:
                raise _Unresolved('Likelihood support reaches zero or the upper decay bound.')
            root = brentq(gap,*sorted((boundary,beta)),xtol=1e-11,maxiter=LIMITS['max_root_steps'])
            if abs(gap(root))>1e-4:
                raise _Unresolved('The likelihood support edge is unstable.')
            ends.append(root)
        return ends

    try:
        central = interval(1.)
        wider = interval(2.)
        for p in points.values():
            w = p['damped_rad_s']
            if (p['log_likelihood_drop']<=4*math.log(LIMITS['likelihood_ratio'])+1e-4
                    and min(w-low[1],high[1]-w)<1e-6*w):
                raise _Unresolved('The supported frequency reaches the edge of the selected oscillation band.')
        return central,wider
    finally:
        out['profile'] = [points[k] for k in sorted(points)]
        out['profile_points'] = len(points)


def _infer(g, turn, refit, base, series, out):
    a,b = g['start'],g['stop']
    ticks = series['tick_us'][a:b]
    t = (ticks-ticks[0])*1e-6
    x = series['displacement_mm'][a:b]-base['equilibrium_mm']
    u = base['uncertainty_mm']
    w = turn['damped_rad_s']
    width = min(.1*w,LIMITS['max_phase_drift_rad']/t[-1])
    bounds = ([0.,w-width],[.5*turn['natural_rad_s'],w+width])
    beta = refit['beta_per_s']
    omega = math.sqrt(refit['natural_rad_s']**2-beta**2)
    out.update(refit_beta_per_s=beta,refit_rms_mm=refit['residual_rms_mm'],
               beta_bounds_per_s=[v[0] for v in bounds],frequency_bounds_rad_s=[v[1] for v in bounds])
    if not 0<beta<bounds[1][0] or abs(omega-w)>=width:
        return dict(out,status='conflict',reason='Linear refit falls outside the observed turn band.')
    starts = [_joint(t,x,seed,bounds) for seed in ((beta,omega),(turn['beta_per_s'],w))]
    out['starts'] = starts
    if any(abs(starts[0][k]-starts[1][k])>1e-5*starts[0][k] for k in ('beta_per_s','damped_rad_s')):
        raise _Unresolved('The turn and refit starts lead to ambiguous likelihood optima.')
    best = min(starts,key=lambda v:v['rss_mm2'])
    rate,freq = best['beta_per_s'],best['damped_rad_s']
    e,ab,basis = _project(t,x,rate,freq)
    jac = np.column_stack((basis,-t*(basis@ab),t*(basis@np.array([ab[1],-ab[0]]))))
    scales = np.linalg.norm(jac,axis=0)
    if np.any(scales==0):
        raise _Unresolved('The decay rate and nuisance terms are unresolved.')
    condition = float(np.linalg.cond(jac/scales))
    if not math.isfinite(condition) or condition>LIMITS['max_condition']:
        raise _Unresolved('The displacement fit is poorly conditioned.')
    out.update(condition=condition,cos_mm=ab[0],sin_mm=ab[1],convergence='joint fit',
               **_residual_check(e,float(max(abs(x))),u))
    if (out['residual_rms_mm']>LIMITS['max_rms_scales']*u or abs(out['mean_residual_mm'])>out['mean_limit_mm']):
        return dict(out,reason='Residual size or offset conflicts with the assumed displacement errors.')
    if (out['max_abs_correlation'] or 0)>out['correlation_limit']:
        return dict(out,reason='Residuals are correlated. Independent Gaussian errors are unsupported.')
    mass = base['setup']['k_Nm']/(freq**2+rate**2)
    if mass<base['setup']['mass_kg']:
        return dict(out,status='conflict',reason='The implied inertia falls below the measured moving mass.')
    lower,upper = g['turn_range_per_s']
    if not lower<=rate<=upper or abs(rate-beta)>refit['beta_sensitivity_per_s']:
        return dict(out,status='conflict',reason='The optimum conflicts with the turn or linear refit sensitivity.')
    offsets = [dict(_joint(t,x-shift,(rate,freq),bounds),zero_shift_mm=shift) for shift in (-u,u)]
    out.update(zero_checks=offsets,implied_mass_kg=mass)
    if any(not lower<=v['beta_per_s']<=upper for v in offsets):
        return dict(out,reason='Shifting the measured zero changes decay beyond the turn sensitivity.')
    support,wider = _profile(t,x,u,best,bounds,out)
    return dict(out,status='conditional',reason='Bounded local support under the stated linear and noise assumptions.',
                convergence='profiled',beta_per_s=rate,damped_rad_s=freq,support_per_s=support,
                double_sigma_support_per_s=wider)


def refine(report, series, nonlinear, history):
    result = report['likelihood']
    if result['status']!='ready':
        return result
    base = report['linear_damping']
    runs = []
    for g in result['runs']:
        i = g['linear_run']
        out = dict(g,status='withheld',convergence='not run')
        if g['status']!='ready':
            runs.append(g)
            continue
        drag = nonlinear['runs'][i]
        refit = drag.get('linear')
        competing = any(d['status']=='conflict' for d in (report['weak_form'],report['energy_loss'],
                                                          nonlinear,history))
        if competing or drag['status']=='conditional' or any(
                h['linear_run']==i and h['status']=='conditional' for h in history['runs']):
            out.update(status='conflict',reason='Competing damping evidence prevents a single linear interpretation.')
        elif not refit or refit['status']!='fitted':
            out.update(reason='Need a converged linear refit on the same displacement rows.')
        else:
            try:
                out = _infer(g,base['runs'][i],refit,base,series,out)
            except _Unresolved as exc:
                out.update(convergence='unresolved',reason=str(exc))
            except (ValueError,RuntimeError,ArithmeticError,np.linalg.LinAlgError):
                out.update(convergence='failed',reason='Numerical failure in the likelihood comparison.')
        runs.append(out)
    summary = dict(result,runs=runs)
    rates = [g['beta_per_s'] for g in runs if g['status']=='conditional']
    if (any(g['status']=='conflict' for g in runs)
            or len(rates)>1 and np.ptp(rates)>LIMITS['max_spread']*np.median(rates)):
        return dict(summary,status='conflict',reason='Incompatible evidence. Keep the individual stretches separate.')
    if not rates:
        return dict(summary,status='withheld',reason='No stretch supports a bounded local likelihood interval.')
    return dict(summary,status='conditional',reason='Local linear decay only. No trial or viscosity decision.')


def preview(result):
    return dict(result,runs=[{k:v for k,v in g.items() if k not in ('profile','residuals_mm')}
                             for g in result['runs'][:12]])
