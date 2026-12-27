"""Conditional free, underdamped oscillator comparison on rechecked displacement only."""
import math

import numpy as np

from . import recovery, selection
from .preprocessing import PARAMETERS


VERSION = 'M8.5B-linear-1'
LIMITS = dict(min_turns=recovery.LIMITS['frequency_turns'],
              max_rate_difference=recovery.LIMITS['max_decay_spread'],
              max_frequency_difference=selection.LIMITS['max_disagreement'],
              min_samples_per_cycle=selection.LIMITS['min_samples_per_cycle'],
              max_condition=selection.LIMITS['max_condition'],
              rms_fraction=.025, rms_uncertainties=2., max_row_fraction=.08, row_uncertainties=4.)


def _coefficient(setup, sid, loss, half, loss_range, half_range):
    """Infer total linear loss using measured k. Never substitute moving mass for inertia."""
    result = dict(status='withheld',unit='N·s/m')
    if not setup or setup.get('setup')!=sid:
        return dict(result,reason='Need the spring and moving mass from this ruler setup.')
    k,ku,m,mu = (setup.get(key) for key in ('k_Nm','k_u_Nm','mass_kg','mass_u_g'))
    if (not all(type(v) in (int,float) and math.isfinite(v) for v in (k,ku,m,mu))
            or not k>ku>=0 or not m>mu/1000>0):
        return dict(result,reason='Unresolved stiffness, moving mass or measurement uncertainty.')
    # omega_0² = (pi² + loss²) / half². Allow nonnegative added inertia only.
    lo,hi = loss_range
    a,b = half_range
    inertia = k*half**2/(math.pi**2+loss**2)
    bounds = [(k-ku)*a**2/(math.pi**2+hi**2),(k+ku)*b**2/(math.pi**2+lo**2)]
    result.update(implied_mass_kg=inertia,mass_range_kg=bounds)
    if bounds[1]<m-mu/1000:
        return dict(result,status='conflict',reason='Implied inertia falls below the measured moving mass even with uncertainty.')
    if inertia<m:
        return dict(result,reason='Implied central inertia is below the measured moving mass.')

    def factor(x):
        return 2*x/(math.pi**2+x**2)

    # c = k * half * factor(loss). Its maximum can be inside the loss interval.
    lower = (k-ku)*a*min(factor(lo),factor(hi))
    upper = (k+ku)*b*factor(min(hi,max(lo,math.pi)))
    return dict(result,status='conditional',value=k*half*factor(loss),sensitivity=[lower,upper],
                reason='Total linear loss assuming the measured spring stiffness and constant effective inertia.')


def _run(index, section, series, release, zero, u):
    fit = section['envelope']
    out = dict(section=index,start=section['start'],stop=section['stop'],status='withheld')
    if not fit:
        return dict(out,reason=section['decay_reason'])
    a,b = fit['start'],fit['stop']
    out.update(start=a,stop=b,envelope_per_s=fit['rate_per_s'],observations=b-a)
    ticks = series['tick_us'][a:b]
    steps = np.diff(ticks)
    if a<release or not np.all(series['stage'][a:b]=='post_release') or not series['reliable'][a:b].all():
        return dict(out,reason='Need one uninterrupted, reliable post-release interval.')
    t = (ticks-ticks[0])*1e-6
    x = series['displacement_mm'][a:b]-zero
    rows = np.asarray([i for i in section['turn_rows'] if a<=i<b],dtype=int)
    turns = x[rows-a]
    amp = abs(turns)
    out.update(turn_rows=rows.tolist(),elapsed_s=float(t[-1]),first_tick_us=int(ticks[0]),last_tick_us=int(ticks[-1]))
    if (len(rows)<LIMITS['min_turns'] or np.any(amp<=2*u)
            or np.any(turns[1:]*turns[:-1]>=0)):
        return dict(out,reason='Need six alternating turns resolved about the measured equilibrium.')

    # At successive extrema the phase advances by pi. Regress time and log
    # amplitude on turn index, independently of the recovery half-swing slope.
    order = np.arange(len(rows))-(len(rows)-1)/2
    weight = order/(order@order)
    half = float(weight@t[rows-a])
    loss = float(-weight@np.log(amp))
    tick = float(steps.max())*1e-6
    half_error = tick*abs(weight).sum()
    half_range = [half-half_error,half+half_error]
    # Each position and the equilibrium may shift by one ruler uncertainty.
    change = np.sign(weight)*2*u
    loss_range = [float(-weight@np.log(amp+change)),float(-weight@np.log(amp-change))]
    out.update(half_period_s=half,half_period_range_s=half_range,half_log_loss=loss,
               half_log_loss_range=loss_range,tick_screen_s=tick)
    if 2*half_range[0]<LIMITS['min_samples_per_cycle']*tick or loss_range[0]<=0:
        return dict(out,reason='Sampling or positive loss is unresolved under the clock and ruler checks.')

    beta,omega = loss/half,math.pi/half
    angle = omega*t
    basis = np.exp(-beta*t[:,None])*np.column_stack((np.cos(angle),np.sin(angle)))
    try:
        coefficients,_,rank,singular = np.linalg.lstsq(basis,x,rcond=None)
    except np.linalg.LinAlgError:
        return dict(out,convergence='failed',reason='Displacement projection failed to converge.')
    if rank!=2 or singular[0]>LIMITS['max_condition']*singular[-1] or not np.isfinite(coefficients).all():
        return dict(out,convergence='failed',reason='The oscillator components are poorly resolved.')
    residual = x-basis@coefficients
    rms = float(np.sqrt(np.mean(residual**2)))
    largest = float(np.max(abs(residual)))
    span = float(np.ptp(x))
    out.update(convergence='direct',condition=float(singular[0]/singular[-1]),
               cos_mm=float(coefficients[0]),sin_mm=float(coefficients[1]),
               residual_rms_mm=rms,max_abs_residual_mm=largest,residuals_mm=residual.tolist())
    if (rms>max(LIMITS['rms_fraction']*span,LIMITS['rms_uncertainties']*u)
            or largest>max(LIMITS['max_row_fraction']*span,LIMITS['row_uncertainties']*u)):
        return dict(out,reason='The linear oscillator leaves excessive displacement residuals.')

    def ratio(v):
        return v/math.hypot(math.pi,v)

    out.update(beta_per_s=beta,beta_range_per_s=[loss_range[0]/half_range[1],loss_range[1]/half_range[0]],
               damped_rad_s=omega,natural_rad_s=math.hypot(omega,beta),
               damping_ratio=ratio(loss),ratio_range=list(map(ratio,loss_range)))
    if (abs(beta/fit['rate_per_s']-1)>LIMITS['max_rate_difference']
            or abs(.5/half/section['frequency_hz']-1)>LIMITS['max_frequency_difference']):
        return dict(out,status='conflict',reason='Turn fit disagrees with the ruler envelope or period.')
    return dict(out,status='conditional',reason='Observed displacement supports a local linear oscillator.')


def compare(report, series, source):
    """The earlier ruler and recovery checks own eligibility. Never fit magnetic coordinates."""
    recovered = report['recovery']
    results = recovered['results']
    result = dict(version=VERSION,status='withheld',qualified=False,limits=LIMITS.copy(),
                  runs=[],run_count=0,release_row=report['release_row'])
    ruler = report.get('ruler')
    if (source.get('kind')!='buffered' or source.get('origin')!='physical' or not source.get('accepted')
            or not ruler or not ruler.get('inverse_reliable') or 'displacement_mm' not in series):
        return dict(result,reason=report.get('displacement_status') or
                    'Need an accepted physical recording with a rechecked signed ruler.')
    # A physical ruler is checked for the entire recording. A clock break can
    # already have split the recovery sections, so checking only each fit misses it.
    dt = np.diff(series['tick_us'])
    if (results['recording']['status']!='complete' or report['timing_breaks'] or np.ptp(series['segment'])
            or np.any(dt<PARAMETERS['min_tick_us']) or np.any(dt>PARAMETERS['max_tick_us'])
            or not series['retained'].all() or series['reconstructed'].any()):
        return dict(result,reason='Need a completed recording without gaps, repairs or clock breaks.')
    if results['displacement']['value'] is None:
        return dict(result,reason=results['displacement']['reason'])
    release = report['release_row']
    if release is None or report['references']['equilibrium'] is None:
        return dict(result,reason='Need a recorded release and measured equilibrium.')
    u = ruler.get('uncertainty_mm')
    zero = ruler.get('reference_errors_mm',{}).get('eq')
    if (not all(isinstance(v,(int,float)) and math.isfinite(v) for v in (u,zero)) or u<=0):
        return dict(result,reason='Need ruler uncertainty and the measured equilibrium position.')
    setup = source.get('oscillator_setup')
    result.update(revision=ruler['revision'],setup=setup,equilibrium_mm=zero,uncertainty_mm=u)
    runs = result['runs']
    for i,section in enumerate(recovered['mechanical_sections']):
        runs.append(_run(i,section,series,release,zero,u))
    result['run_count'] = len(runs)
    envelope = results['mechanical_damping']
    supported = [g for g in runs if g['status']=='conditional']
    if not supported and not any(g['status']=='conflict' for g in runs):
        return dict(result,reason=envelope['reason'] if not runs else 'No stretch passes the linear oscillator checks.')
    rates = [g['beta_per_s'] for g in supported]
    if (envelope['status']!='conditional' or any(g['status']=='conflict' for g in runs)
            or np.ptp(rates)>LIMITS['max_rate_difference']*np.median(rates)):
        return dict(result,status='conflict',reason='Ruler estimates disagree. Keep the stretches separate. Coefficient withheld.')
    for g in supported:
        coefficient = _coefficient(setup,ruler['setup'],g['half_log_loss'],g['half_period_s'],
                                   g['half_log_loss_range'],g['half_period_range_s'])
        g['coefficient'] = coefficient
    if any(g['coefficient']['status']=='conflict' for g in supported):
        return dict(result,status='conflict',reason='The observed motion conflicts with the measured spring and mass.')
    return dict(result,status='conditional',reason='Local estimates assume free, underdamped motion with linear loss.')


def preview(result):
    return dict(result,runs=[{k:v for k,v in g.items() if k not in ('turn_rows','residuals_mm')}
                             for g in result['runs'][:12]])
