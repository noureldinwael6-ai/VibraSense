"""Separate the fitted velocity memory from an isolated-sphere acceleration history."""
import math
from itertools import product

import numpy as np

from . import history_damping, sphere_drag
from .preprocessing import PARAMETERS

VERSION = 'M8.5C-history-force-1'


def _range(values):
    if not np.isfinite(values).all():
        raise ValueError
    return [min(values),max(values)]


def _weighted_range(increments, low, high):
    # Each kernel weight increases with tau, but displacements have both signs.
    corners = np.array([low,high])*increments
    return [corners.min(axis=0).sum(),corners.max(axis=0).sum()]


def _memory_weights(t, tau, mean):
    """Exact weights for position increments assuming constant velocity between ticks."""
    step = np.diff(t)/tau
    end = np.exp((t[1:]-t[-1])/tau)*(-np.expm1(-step)/step)
    # Integrate h' = v - h/tau for the window mean. Include the initial state.
    if mean:
        duration = t[-1]-t[0]
        return np.r_[-np.expm1(-duration/tau),1-end]*(tau/duration)
    return end


def _exponential(t, x, split, u, run, osc):
    """Force on the assembly from the existing local fit. Positions here are in mm."""
    if run['status'] != 'conditional':
        return dict(status=run['status'],reason=run['reason'])
    fit = run['memory']
    h = fit['initial_memory_mm']
    tau,g,mass = run['tau_s'],run['coupling_per_s2'],run['implied_mass_kg']
    short,long = run['tau_range_s']
    low,high = run['coupling_range_per_s2']
    k,ku = osc['k_Nm'],osc['k_u_Nm']
    beta,w,lam = fit['beta_per_s'],fit['damped_rad_s'],fit['transient_per_s']
    db,dw,dl = fit['beta_sensitivity_per_s'],fit['frequency_sensitivity_rad_s'],fit['transient_sensitivity_per_s']
    history,prior = t[:split+1],x[:split+1]
    check = history_damping._check_history(history,prior,1/tau,h,u)
    if (not fit['converged'] or not 0 < short <= tau <= long < math.inf or not 0 < low <= g <= high < math.inf
            or not (beta > db >= 0 and w > dw >= 0 and lam > dl >= 0 and k > ku >= 0)
            or not math.isclose(tau*(lam+2*beta),1.) or not math.isclose(g,2*beta*((w*w+beta*beta)*tau+lam))
            or not math.isclose(mass,k*(1+2*beta/lam)/(w*w+beta*beta)) or mass < osc['mass_kg']
            or not math.isclose(short*(lam+2*beta+dl+2*db),1.)
            or not math.isclose(long*(lam+2*beta-dl-2*db),1.)
            or history[-1]/tau < history_damping.LIMITS['min_history_times']
            or check['grid_change_mm'] > u or check['discrepancy_mm'] > check['allowance_mm']
            or any(not math.isclose(v,run['history_check'][key],abs_tol=1e-10) for key,v in check.items())):
        return dict(status='conflict',reason='The local fit and recorded hold or measured setup disagree.')

    # As in the fit, bound unknown initial memory at the hold by twice the excursion.
    # A common displacement zero cancels from increments. Monotone weights cost at most 2u.
    before = _weighted_range(np.diff(prior),*[_memory_weights(history,q,False) for q in (short,long)])
    carry = check['initial_limit_mm']*math.exp(-history[-1]/long)
    err = carry+2*u+check['grid_change_mm']
    initial = [before[0]-err,before[1]+err]
    swing,z = t[split:],x[split:]
    weights = _memory_weights(swing,tau,True)
    mean = weights@np.r_[h,np.diff(z)]
    keep = np.r_[np.arange(0,len(swing)-1,2),len(swing)-1]
    change = abs(mean-_memory_weights(swing[keep],tau,True)@np.r_[h,np.diff(z[keep])])
    a,b = [_memory_weights(swing,q,True) for q in (short,long)]
    span = _weighted_range(np.diff(z),a[1:],b[1:])
    start = _range([v*y for v,y in product(initial,(a[0],b[0]))])
    means = [span[0]+start[0]-2*u-change,span[1]+start[1]+2*u+change]
    inertia = [(k-ku)*(1+2*(beta-db)/(lam+dl))/((w+dw)**2+(beta+db)**2),
               (k+ku)*(1+2*(beta+db)/(lam-dl))/((w-dw)**2+(beta-db)**2)]
    limits = _range([-.001*m*c*y for m,c,y in product(inertia,(low,high),means)])
    return dict(status='ambiguous' if limits[0] <= 0 <= limits[1] else 'diagnostic',
                mean_N=-.001*mass*g*mean,range_N=limits,initial_range_mm=initial,carry_limit_mm=carry,
                mean_memory_mm=mean,grid_change_mm=change,inertia_range_kg=inertia,
                reason='Fitted exponential response only. The source of the loss is unresolved.')


def _kernel_mean(t, x, split):
    """Mean acceleration history for piecewise linear x in metres, initially at rest.

    Integrate each velocity jump against 1/sqrt(pi*t) over the observation window
    before evaluating it. No pointwise singularity or finite-difference acceleration.
    """
    duration = t[-1]-t[split]
    jump = 2*(np.sqrt(t[-1]-t[:-1])-np.sqrt(np.maximum(t[split]-t[:-1],0.)))/(math.sqrt(math.pi)*duration)
    # Collect the coefficients of each original position before propagating ruler errors.
    velocity = -np.diff(np.r_[jump,0.])
    weights = np.diff(np.r_[0.,-velocity/np.diff(t),0.])
    return float(jump@np.diff(np.r_[0.,np.diff(x)/np.diff(t)])),float(abs(weights).sum()),float(jump[0])


def _sphere(t, x, split, u, inputs):
    if inputs['status'] != 'conditional':
        return inputs
    central, sensitivity, initial = _kernel_mean(t,x*.001,split)
    keep = np.r_[np.arange(0,split,2),np.arange(split,len(t)-1,2),len(t)-1]
    coarse = _kernel_mean(t[keep],x[keep]*.001,int(np.searchsorted(keep,split)))[0]
    change = abs(central-coarse)
    err = u*.001*sensitivity+change
    limits = _range([-c*v for c,v in product(inputs['coefficient_range'],(central-err,central+err))])
    return dict(inputs,status='ambiguous' if limits[0] <= 0 <= limits[1] else 'conditional',
                mean_N=-inputs['coefficient']*central,range_N=limits,
                grid_change_N=inputs['coefficient']*change,initial_velocity_gain_N_s_m=inputs['coefficient']*initial,
                reason='Isolated Newtonian sphere assuming rest before the hold. Earlier fluid motion is unknown.')


def _inputs(report, source):
    """Bind the twin's unit-scale history coefficient to an independent standard only."""
    flow,drag = report['fluid_consistency'],report['sphere_drag']
    skip = dict(status='withheld',reason='Need an independent viscosity standard, density and verified sphere motion.')
    if (flow.get('status') != 'conditional' or source.get('experiment_kind') != 'known'
            or (flow.get('fluid') or {}).get('basis') != 'independent reference'):
        return skip
    try:
        f,m,ref = flow['fluid'],flow['motion'],drag['source']
        rig,sample = source['sphere_setup'],source['density_input']
        ruler = report['ruler']
        _,d,rho,mu,re = sphere_drag._scales(flow)
        if (not f['campaign'] or not f['record'] or not f['reference'] or not math.isclose(f['dynamic_Pa_s'],mu[1]/1000)
                or sample['kind'] != 'known' or sample['trial'] != source['name']
                or sample['experiment'] != source['experiment_id'] or sample['revision'] != ruler['revision']
                or any(f[key] != sample[key] for key in ('setup','density_kg_m3','density_u_kg_m3',
                                                         'temperature_C','temperature_pair_C','density_source'))
                or ref['version'] != flow['version'] or ref['basis'] != f['basis']
                or any(v['setup'] != ruler['setup'] for v in (f,ref,rig))
                or ref['ruler_revision'] != ruler['revision'] or m['ruler_revision'] != ruler['revision']
                or m['ruler_u_mm'] != ruler['uncertainty_mm'] or m['diameter_mm'] != rig['sphere_diameter_mm']
                or m['diameter_u_mm'] != rig['length_u_mm'] or not math.isclose(d[1]/2000,rig['radius_m'])
                or any(v['start'] != report['release_row'] or v['stop'] != report['rows'] for v in (m,ref))
                or drag['reynolds_range'] != flow['reynolds_range'] or drag['reynolds'] != re[1]
                or drag['low_re_screen'] != sphere_drag._screen(re[0],re[2],sphere_drag.STOKES_RE)):
            raise ValueError
        # Same coefficient as engines.mathlab.forward with history_scale=1.
        h = [6*math.pi*(diameter/2000)**2*math.sqrt(density*viscosity/1000)
             for diameter,density,viscosity in zip(d,rho,mu)]
        result = dict(coefficient=h[1],coefficient_range=_range(h),coefficient_unit='kg/√s',
                      campaign=f['campaign'],record=f['record'],reynolds_range=flow['reynolds_range'],
                      low_re_screen=drag['low_re_screen'],re_limit=sphere_drag.STOKES_RE)
        if drag['low_re_screen'] != 'below':
            return dict(result,status='withheld',reason='The Reynolds range does not stay below the low-Re limit. '
                        'The coefficient alone cannot justify a force.')
        if drag['status'] != 'conditional':
            return skip
        return dict(result,status='conditional')
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return dict(skip,reason='Check agreement of the trial, reference, geometry, temperature and Reynolds evidence.')


def compare(report, series, source):
    history = report['history_damping']
    out = dict(version=VERSION,status='withheld',qualified=False,runs=[],fluid_force_N=None,
               scope='Signed mean force during the first complete fitted half-swing, positive down. '
                     'Neither model establishes the actual fluid force.')
    if history['status'] == 'conflict':
        return dict(out,status='conflict',reason='Conflicting memory evidence. Inspect the local fits separately.')
    if not any('history_s' in run for run in history['runs']):
        return dict(out,reason=history['reason'])
    vessel = report['confinement']
    if vessel['status'] != 'conditional':
        return dict(out,reason='Need continuous signed travel and verified immersion. '+vessel['reason'])
    try:
        start,stop,release = history['hold_start'],history['hold_stop'],report['release_row']
        base,ruler,osc = report['linear_damping'],report['ruler'],source['oscillator_setup']
        sid,rev = ruler['setup'],ruler['revision']
        zero,u = ruler['reference_errors_mm']['eq'],ruler['uncertainty_mm']
        ticks,z,stage = series['tick_us'],series['displacement_mm'],series['stage']
        dt = np.diff(ticks)
        if (source['kind'] != 'buffered' or source['origin'] != 'physical' or not source['accepted']
                or not source['input_hashes_match'] or not source['session_complete']
                or source['experiment_kind'] not in ('known','blind','unknown')
                or not sid or not rev or osc != base['setup'] or sid != osc['setup'] or sid != vessel['setup']['setup']
                or not ruler['inverse_reliable'] or ruler['coordinate'] != 'mm from equilibrium, positive down'
                or report['references']['equilibrium'] is None or not math.isfinite(zero) or not 0 < u < math.inf
                or base['uncertainty_mm'] != u or vessel['ruler_u_mm'] != u
                or any(v['revision'] != rev or v['equilibrium_mm'] != zero for v in (vessel,base))
                or release != base['release_row'] or release != history['release_row']
                or release != vessel['post_release']['start'] or len(z) != vessel['post_release']['stop']
                or len(ticks) != len(z) or len(z) != report['rows'] or not np.isfinite(z).all()
                or report['timing_breaks'] or np.ptp(series['segment']) or any(series['spike_axes'])
                or not all(series[k].all() for k in ('retained','observed','reliable')) or series['reconstructed'].any()
                or np.any(dt < PARAMETERS['min_tick_us']) or np.any(dt > PARAMETERS['max_tick_us'])):
            raise ValueError
        limits = history_damping.LIMITS
        if (not 0 <= start < stop <= release < len(z) or stop-start < limits['min_hold_rows']
                or release-stop > limits['max_cue_rows'] or stage[start] not in ('hold','positive','negative')
                or not np.all(stage[start:stop] == stage[start]) or not np.all(stage[stop:release] == 'pre_release')
                or np.ptp(z[start:stop]) > 4*u or abs(np.median(z[start:stop]-zero)) <= 4*u):
            return dict(out,reason='Need a steady recorded hold immediately before release.')
        inputs = _inputs(report,source)
        runs = []
        previous = release
        for i,g in enumerate(history['runs']):
            if 'history_s' not in g:
                continue
            ref = base['runs'][i]
            a,b = ref['turn_rows'][:2]
            if (g['linear_run'] != i or a != g['start'] or not previous <= a < b < g['stop'] <= len(z)
                    or g['observations'] != g['stop']-a or ref['convergence'] != 'direct'
                    or any(g[k] != ref[k] for k in ('start','stop','observations','first_tick_us','last_tick_us'))
                    or ticks[a] != g['first_tick_us'] or ticks[g['stop']-1] != g['last_tick_us']
                    or not np.all(stage[release:g['stop']] == 'post_release')
                    or not math.isclose((ticks[a]-ticks[start])*1e-6,g['history_s'])
                    or (z[a]-zero)*(z[b]-zero) >= 0 or min(abs(z[a]-zero),abs(z[b]-zero)) <= 2*u):
                raise ValueError
            previous = g['stop']
            if g['status'] == 'conditional':
                # Bind the accepted fit to this signed trajectory without running another solver.
                m = g['memory']
                theta = [m[key] for key in ('cos_mm','sin_mm','beta_per_s','damped_rad_s','transient_mm','transient_per_s')]
                times = (ticks[a:g['stop']]-ticks[a])*1e-6
                predicted = history_damping._modes(times,theta)
                if not np.allclose(predicted+m['residuals_mm'],z[a:g['stop']]-zero,rtol=0,atol=1e-9):
                    raise ValueError
            t = (ticks[start:b+1]-ticks[start])*1e-6
            x = z[start:b+1]-zero
            fitted = _exponential(t,x,a-start,u,g,osc)
            reference = _sphere(t,x,a-start,u,inputs)
            runs.append(dict(linear_run=i,start=a,stop=b+1,elapsed_s=t[-1]-t[a-start],
                             exponential=fitted,sphere=reference))
    except (KeyError, TypeError, ValueError, IndexError, ArithmeticError):
        return dict(out,reason='Check the original signed rows, clock, hold, measured equilibrium and setup against the fit.')
    out.update(runs=runs,setup=sid,revision=rev,hold_start=start,hold_stop=stop,release_row=release,
               equilibrium_mm=zero,ruler_u_mm=u,history_version=history['version'])
    if (any(g['exponential']['status']=='conflict' for g in runs)
            or report['nonlinear_damping']['status'] in ('conditional','conflict')
            or any(report[k]['status']=='conditional' for k in ('nonlinear_inverse','mechanical_loss'))):
        return dict(out,status='conflict',reason='Competing loss or spring evidence. Keep the local comparisons separate.')
    if history['status']=='ready':
        return dict(out,status='ready',reason='Refine to test exponential memory independently of the sphere reference.')
    if not any('mean_N' in g[k] for g in runs for k in ('exponential','sphere')):
        return dict(out,reason='Neither model supports a force comparison on these rows.')
    return dict(out,status='diagnostic',reason='Separate model predictions. No history correction was applied.')
