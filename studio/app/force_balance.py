"""Signed weak force projections. No acceleration samples, loss partition or trial decision."""
import math
from itertools import product

import numpy as np

from . import linear_damping, weak_form
from .preprocessing import PARAMETERS

VERSION = 'M8.5C-balance-1'
LIMIT = weak_form.LIMITS['max_relative_residual']


def _positive(value, span):
    low,high = span
    if not 0 < low <= value <= high < math.inf:
        raise ValueError
    return dict(value=value,range=[low,high])


def _overlap(*spans):
    if any(not 0 < low <= high < math.inf for low,high in spans):
        raise ValueError
    return max(p[0] for p in spans) <= min(p[1] for p in spans)


def _windows(turn, weak, series, zero):
    """Recheck every stored signed moment on the same original ticks. No new fit."""
    rows = turn['turn_rows']
    start,stop = turn['start'],turn['stop']
    t = (series['tick_us'][start:stop]-series['tick_us'][start])*1e-6
    x = (series['displacement_mm'][start:stop]-zero)*.001
    if (weak['convergence']!='direct' or len(rows) < weak_form.LIMITS['min_turns'] or rows[0] != start or rows[-1] != stop-1
            or np.any(np.diff(rows) <= 0) or weak['window_count'] != len(rows)-4):
        raise ValueError
    for a,last,window in zip(rows[:-4],rows[4:],weak['windows'],strict=True):
        i,j = a-start,last-start
        local = t[i:j+1]
        y = x[i:j+1]
        weights = weak_form._weights(local)
        moments = weights@y
        if (window['start'] != a or window['stop'] != last+1
                or not math.isclose(window['elapsed_s'],local[-1]-local[0])
                or not np.allclose(moments.T*1000,window['moments'],rtol=1e-10,atol=1e-10)):
            raise ValueError
        keep = np.r_[np.arange(0,len(y)-1,2),len(y)-1]
        coarse = weak_form._weights(local[keep])@y[keep]
        yield a,last+1,weights,moments,coarse


def _balance(windows, stiffness, loss, inertia, u, *, timing):
    """Compare projected spring and equivalent loss forces to the inertial demand."""
    k,c,m = stiffness['value'],loss['value'],inertia['value']
    # Both energy loss and timing mass are proportional to the SAME measured k.
    # The independent isolated-sphere mass is unaffected by the spring calibration.
    ks = np.asarray(stiffness['range'])
    c_per_k = np.asarray(loss['range'])/ks
    masses = np.asarray(inertia['range'])/ks if timing else inertia['range']
    corners = np.array([[-s,s*d,-s*h if timing else -h] for s,d,h in product(ks,c_per_k,masses)])
    tests = []
    for a,b,weights,moments,coarse in windows:
        x,dx,ddx = moments
        # Integration by parts gives <v,phi> = -<x,phi'> and <a,phi> = <x,phi''>.
        spring,damping,demand = -k*x,c*dx,m*ddx
        residual = spring+damping-demand
        values = corners@moments
        kernels = np.einsum('ij,jkl->ikl',corners,weights)
        # Collect shared rows and the common equilibrium before taking absolute values.
        ruler = u*(np.abs(kernels).sum(axis=2)+abs(kernels.sum(axis=2)))
        grid = abs(corners@(moments-coarse))
        low = np.min(values-ruler-grid,axis=0)
        high = np.max(values+ruler+grid,axis=0)
        for i,phase in enumerate(('cosine','sine')):
            tests.append(dict(start=a,stop=b,phase=phase,spring_N=spring[i],total_loss_N=damping[i],
                              inertial_demand_N=demand[i],residual_N=residual[i],range_N=[low[i],high[i]],
                              excludes_zero=bool(low[i]>0 or high[i]<0)))
    errors = np.array([g['residual_N'] for g in tests])
    scale = np.linalg.norm([g['inertial_demand_N'] for g in tests])
    if not scale > 0 or not np.isfinite(scale) or not np.isfinite(errors).all():
        raise ValueError
    relative = np.linalg.norm(errors)/scale
    misses = sum(g['excludes_zero'] for g in tests)
    return dict(status='conflict' if misses or relative>LIMIT else 'conditional',mass_kg=inertia,
                relative_residual=relative,rms_N=np.sqrt(np.mean(errors**2)),excludes_zero=misses,
                test_count=len(tests),peak=tests[int(np.argmax(abs(errors)))],tests=tests)


def _alternative(report, source, turn):
    """Only a matching, independently documented total inertia may replace timing inertia."""
    buoy = report['buoyancy']
    timing = buoy.get('timing') or {}
    if not buoy.get('added') or timing.get('status') not in ('overlap','disjoint'):
        return None
    sample = buoy['sample']
    osc = source['oscillator_setup']
    added = buoy['added']
    effective = added['effective_kg']
    moving = buoy['static']['moving_kg']
    added_mass = added['added_kg']
    _positive(added_mass['value'],added_mass['range'])
    if (buoy['status'] != 'conditional' or sample != source['density_input']
            or sample['setup'] != osc['setup'] or sample['revision'] != report['ruler']['revision']
            or sample['trial'] != source['name'] or sample['experiment'] != source['experiment_id']
            or any(timing[key] != turn[key] for key in ('start','stop'))
            or not math.isclose(moving['value'],osc['mass_kg'])
            or not math.isclose(effective['value'],osc['mass_kg']+added_mass['value'])
            or not np.allclose(effective['range'],np.add(moving['range'],added_mass['range']),atol=0,rtol=1e-10)
            or timing['implied_kg']['value'] != turn['coefficient']['implied_mass_kg']
            or timing['implied_kg']['range'] != turn['coefficient']['mass_range_kg']):
        raise ValueError
    return _positive(effective['value'],effective['range'])


def _run(i, turn, weak, energy, mechanical, report, series, source, model):
    a,b = turn['start'],turn['stop']
    ticks = series['tick_us']
    osc = source['oscillator_setup']
    k,ku = osc['k_Nm'],osc['k_u_Nm']
    if (not model['release_row'] <= a < b <= len(ticks) or b-a != turn['observations']
            or b-a > weak_form.LIMITS['max_rows'] or not np.all(series['stage'][a:b]=='post_release')
            or ticks[a] != turn['first_tick_us'] or ticks[b-1] != turn['last_tick_us']
            or any(g['linear_run'] != i or g['start'] != a or g['stop'] != b for g in (weak,energy,mechanical))
            or any(g[key] != turn[key] for g in (weak,energy) for key in
                   ('observations','first_tick_us','last_tick_us','elapsed_s'))
            or mechanical['status'] != 'ambiguous' or mechanical['friction_N'][0] != 0):
        raise ValueError
    coeff = turn['coefficient']
    if coeff != linear_damping._coefficient(osc,model['setup'],turn['half_log_loss'],turn['half_period_s'],
                                           turn['half_log_loss_range'],turn['half_period_range_s']):
        raise ValueError
    mass = _positive(coeff['implied_mass_kg'],coeff['mass_range_kg'])
    loss = _positive(energy['coefficient_N_s_m'],energy['coefficient_range_N_s_m'])
    x = (series['displacement_mm'][a:b]-model['equilibrium_mm'])*.001
    work = .5*k*(x[0]**2-x[-1]**2)
    integral = np.sum(np.diff(x)**2/(np.diff(ticks[a:b])*1e-6))
    if (not math.isclose(work,energy['net_loss_J']) or not math.isclose(integral,energy['speed_integral_m2_s'])
            or not math.isclose(turn['elapsed_s'],(ticks[b-1]-ticks[a])*1e-6)
            or [p['row'] for p in energy['turns']] != turn['turn_rows']
            or not math.isclose(work/integral,loss['value'])
            or not math.isclose(k/weak['natural_rad_s']**2,weak['implied_mass_kg'])
            or not math.isclose(2*weak['beta_per_s']*weak['implied_mass_kg'],weak['coefficient_N_s_m'])):
        raise ValueError
    lo,hi = weak['natural_range_rad_s']
    _positive(weak['natural_rad_s'],[lo,hi])
    weak_mass = _positive(weak['implied_mass_kg'],[(k-ku)/hi**2,(k+ku)/lo**2])
    weak_loss = _positive(weak['coefficient_N_s_m'],weak['coefficient_range_N_s_m'])
    inertia_ok = _overlap(mass['range'],weak_mass['range'],mechanical['mass_range_kg'])
    loss_ok = _overlap(loss['range'],weak_loss['range'],coeff['sensitivity'],mechanical['linear_total_N_s_m'])
    windows = list(_windows(turn,weak,series,model['equilibrium_mm']))
    args = (windows,model['stiffness_N_m'],loss)
    u = model['ruler_u_mm']*.001
    timing = _balance(*args,mass,u,timing=True)
    other = _alternative(report,source,turn)
    ideal = dict(status='withheld',reason='No independent isolated-sphere inertia on these rows.')
    if other:
        ideal = _balance(*args,other,u,timing=False)
        ideal['timing_overlap'] = _overlap(other['range'],mass['range'])
        if not ideal['timing_overlap']:
            ideal['status'] = 'conflict'
    conflict = not inertia_ok or not loss_ok or 'conflict' in (timing['status'],ideal['status'])
    return dict(linear_run=i,start=a,stop=b,first_tick_us=turn['first_tick_us'],last_tick_us=turn['last_tick_us'],
                status='conflict' if conflict else 'conditional',inertia_overlap=inertia_ok,loss_overlap=loss_ok,
                energy_total_N_s_m=loss,timing=timing,isolated=ideal)


def compare(report, series, source):
    out = dict(version=VERSION,status='withheld',qualified=False,physical_residual_N=None,runs=[],
               limit=LIMIT,scope='Linear motion about measured equilibrium, positive down. Signed projections in N, '
                                 'not instantaneous forces. The physical balance remains unresolved.',
               applied=['linear spring','energy-equivalent total loss','one effective inertia at a time'],
               excluded=['static preload, weight and buoyancy','additional dry, drag or memory terms','cubic spring'])
    base,weak,energy,losses = (report[key] for key in ('linear_damping','weak_form','energy_loss','mechanical_loss'))
    competing = [key for key in ('nonlinear_damping','history_damping','nonlinear_inverse','restoring_force','mechanical_loss')
                 if report[key]['status'] in ('conditional','conflict')]
    if competing:
        return dict(out,status='conflict',competing=competing,
                    reason='Competing force or loss evidence. Do not add separate terms to total damping.')
    if any(g['status']=='conflict' for g in (base,weak,energy,report['history_force'],report['likelihood'])):
        return dict(out,status='conflict',reason='Conflicting motion evidence. Inspect the separate estimates.')
    if any(g['status']!='conditional' for g in (base,weak,energy)) or losses['status']!='ambiguous':
        return dict(out,reason='Need supported timing, weak projections, energy loss and a compatible linear loss model.')
    vessel = report['confinement']
    spring = report['spring_tension']
    if vessel['status'] != 'conditional':
        return dict(out,reason='Need verified free travel and immersion. '+vessel['reason'])
    tension = (spring.get('post_release') or {}).get('status','withheld')
    if tension in ('conflict','ambiguous') or report['buoyancy']['status'] in ('conflict','ambiguous'):
        return dict(out,status='conflict',reason='Free spring motion is uncertain. Check static load and possible slack.')
    try:
        ruler,osc,cal = report['ruler'],source['oscillator_setup'],source['spring_calibration']
        sid,rev = ruler['setup'],ruler['revision']
        zero,u,start = ruler['reference_errors_mm']['eq'],ruler['uncertainty_mm'],report['release_row']
        ticks,z = series['tick_us'],series['displacement_mm']
        dt = np.diff(ticks)
        k,ku = osc['k_Nm'],osc['k_u_Nm']
        if tension=='conditional' and (spring['setup']!=sid or spring['revision']!=rev
                or spring['equilibrium_mm']!=zero or spring['ruler_u_mm']!=u
                or spring['post_release']['start']!=start or spring['post_release']['stop']!=len(z)):
            raise ValueError
        if (source['kind']!='buffered' or source['origin']!='physical' or not source['input_hashes_match']
                or not source['accepted'] or not source['session_complete'] or not ruler['inverse_reliable']
                or ruler['coordinate']!='mm from equilibrium, positive down' or report['references']['equilibrium'] is None
                or not sid or not rev or base['setup']!=osc or not cal or not math.isfinite(zero) or not 0<u<math.inf
                or any(g['setup']!=sid for g in (osc,cal,energy,losses,vessel['setup']))
                or any(g['revision']!=rev or g['equilibrium_mm']!=zero for g in (base,weak,energy,losses,vessel))
                or any(g['uncertainty_mm']!=u or g['release_row']!=start for g in (base,weak,energy,losses))
                or losses['experiment_kind']!=source['experiment_kind']
                or vessel['ruler_u_mm']!=u or vessel['post_release']['start']!=start
                or vessel['post_release']['stop']!=len(z) or len(z)!=len(ticks) or len(z)!=report['rows']
                or not 0<=ku<k<math.inf or losses['energy_version']!=energy['version']
                or any(energy[j]!=osc[j] or not math.isclose(cal[j],osc[j]) for j in ('k_Nm','k_u_Nm'))
                or report['timing_breaks'] or np.ptp(series['segment']) or not np.isfinite(z).all()
                or any(series['spike_axes']) or series['reconstructed'].any()
                or not all(series[j].all() for j in ('observed','retained','reliable'))
                or np.any(dt<PARAMETERS['min_tick_us']) or np.any(dt>PARAMETERS['max_tick_us'])):
            raise ValueError
        out.update(setup=sid,revision=rev,release_row=start,equilibrium_mm=zero,ruler_u_mm=u,
                   stiffness_N_m=dict(value=k,range=[k-ku,k+ku]),tension=tension,
                   outside_calibration=bool((spring.get('post_release') or {}).get('outside_span_rows')),
                   provisional=any(report[j]['status']=='ready' for j in
                                   ('nonlinear_damping','history_damping','nonlinear_inverse')))
        runs = []
        previous = start
        for item in losses['runs']:
            if item['status']!='ambiguous':
                continue
            i = item['linear_run']
            if type(i) is not int or i<0 or item['start']<previous:
                raise ValueError
            turn,w,e = (g['runs'][i] for g in (base,weak,energy))
            if any(g['status']!='conditional' for g in (turn,w,e,turn['coefficient'])):
                continue
            runs.append(_run(i,turn,w,e,item,report,series,source,out))
            previous = item['stop']
    except (KeyError, TypeError, ValueError, IndexError, ArithmeticError):
        return dict(out,reason='Check setup, ruler, timestamps, signed moments and coefficient evidence on the same rows.')
    if not runs:
        return dict(out,reason='No shared interval supports all terms.')
    if any(g['status']=='conflict' for g in runs):
        return dict(out,status='conflict',runs=runs,reason='At least one balance or sensitivity check disagrees. Keep the models separate.')
    return dict(out,status='conditional',runs=runs,reason='Available projections agree within the local model checks.')


def preview(result):
    runs = []
    for g in result['runs'][:12]:
        item = dict(g)
        for name in ('timing','isolated'):
            item[name] = {k:v for k,v in g[name].items() if k!='tests'}
        runs.append(item)
    return dict(result,runs=runs)
