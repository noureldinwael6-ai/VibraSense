"""Bound sliding friction and total speed-proportional loss on verified energy intervals."""
import math

import numpy as np

from . import linear_damping
from .preprocessing import PARAMETERS

VERSION = 'M8.5C-friction-1'
MAX_TURNS = 128


def _bounds(heights):
    """Outer bounds on R = (1-r)/(1+r) and f = F/k in metres, using turn intervals.

    A[i] - A[i+1] = R*(A[i] + A[i+1]) + 2*f. Sum this over each single
    swing, prefix and suffix. Shared interior turns cancel from the difference.
    """
    n = len(heights)-1
    j = np.arange(n)
    a = np.r_[j, np.zeros(n-1,int), j[1:]]
    b = np.r_[j+1, j[1:]+1, np.full(n-1,n)]
    count = 2*(b-a)
    lo,hi = heights.T
    sums = np.vstack(([0.,0.], np.cumsum(heights,axis=0)))
    inside = sums[b]-sums[a+1]
    # Each block requires L - P*R <= f <= U - Q*R. Include f >= 0.
    lower = np.r_[(lo[a]-hi[b])/count, 0.]
    p = np.r_[(lo[a]+hi[b]+2*inside[:,1])/count, 0.]
    upper = (hi[a]-lo[b])/count
    q = (hi[a]+lo[b]+2*inside[:,0])/count
    # Eliminate f by requiring every lower line to stay below every upper line.
    slope = q-p[:,None]
    gap = upper-lower[:,None]
    if np.any((slope == 0) & (gap < 0)):
        return None
    neg,pos = slope < 0,slope > 0
    left = np.max(gap[neg]/slope[neg],initial=0.)
    right = np.min(gap[pos]/slope[pos],initial=1.)
    if left > right:
        return None
    # All lines decrease with R. These marginal extrema need not occur together.
    return (left,right), (np.max(lower-p*right), max(0.,np.min(upper-q*left)))


def _run(g, ref, series, model, osc):
    a,b = g['start'],g['stop']
    out = dict(status='withheld',linear_run=g['linear_run'],start=a,stop=b)
    turns = g['turns']
    if not linear_damping.LIMITS['min_turns'] <= len(turns) <= MAX_TURNS:
        return dict(out,reason='Need six to 128 supported turns for the friction comparison.')
    rows = np.asarray(ref['turn_rows'])
    ticks = series['tick_us']
    if (ref['status'] != 'conditional' or ref['coefficient']['status'] != 'conditional'
            or any(g[key] != ref[key] for key in ('start','stop','observations','first_tick_us','last_tick_us'))
            or not model['release_row'] <= a < b <= len(ticks) or b-a != g['observations']
            or g['first_tick_us'] != ticks[a] or g['last_tick_us'] != ticks[b-1]
            or g['swings'] != len(turns)-1 or not np.isfinite(series['displacement_mm'][a:b]).all()
            or len(rows) != len(turns) or rows[0] != a or rows[-1] != b-1 or np.any(np.diff(rows) <= 0)
            or not np.all(series['stage'][a:b] == 'post_release') or not series['reliable'][a:b].all()
            or not series['observed'][a:b].all() or any(series['spike_axes'][a:b])):
        raise ValueError
    x = (series['displacement_mm'][rows]-model['equilibrium_mm'])*.001
    heights = np.array([t['height_range_m'] for t in turns])
    lo,hi = heights.T
    if (any(t['row'] != i or t['tick_us'] != ticks[i] or t['position_m'] != v
            for t,i,v in zip(turns,rows,x))
            or not np.isfinite(heights).all() or np.any(lo > abs(x)) or np.any(abs(x) > hi)
            or np.any(x[1:]*x[:-1] >= 0)):
        raise ValueError
    if np.min(lo) <= 0:
        return dict(out,reason='A turning point may cross equilibrium within position sensitivity.')
    period = ref['half_period_range_s']
    steps = np.diff(ticks[rows])*1e-6
    tick = np.diff(ticks[a:b]).max()*1e-6
    if (not 0 < period[0] <= ref['half_period_s'] <= period[1] < math.inf
            or max(period[0],steps.max()-2*tick) > min(period[1],steps.min()+2*tick)):
        return dict(out,status='conflict',reason='Half-swing times do not support a common sliding period.')
    bounds = _bounds(heights)
    if bounds is None:
        return dict(out,status='conflict',reason='No common nonnegative friction and linear loss pass the turn checks.')
    (left,right),(fmin,fmax) = bounds
    if right >= 1 or fmax >= np.min(lo[:-1]):
        return dict(out,reason='Cannot establish continued sliding from each starting turn.')
    # r = exp(-delta). The constant friction shifts the centre on each half-swing,
    # leaving the damped period unchanged. Bound c and inertia without a point estimate.
    d0,d1 = 2*np.arctanh([left,right])
    k,ku = osc['k_Nm'],osc['k_u_Nm']
    kl,kh = k-ku,k+ku
    mass = [kl*period[0]**2/(math.pi**2+d1**2),kh*period[1]**2/(math.pi**2+d0**2)]
    if mass[1] < osc['mass_kg']-osc['mass_u_g']*.001:
        return dict(out,status='conflict',reason='Sliding model inertia is below the measured moving mass.')
    def factor(delta):
        return 2*delta/(math.pi**2+delta**2)
    linear = [kl*period[0]*min(factor(d0),factor(d1)),
              kh*period[1]*factor(np.clip(math.pi,d0,d1))]
    friction = [kl*fmin,kh*fmax]
    path = (heights[:-1]+heights[1:]).sum(axis=0)
    work = path*friction
    viscous = np.array(g['integral_range_m2_s'])*linear
    loss = g['loss_range_J']
    if (not 0 < loss[0] <= g['net_loss_J'] <= loss[1] < math.inf
            or not math.isclose(g['net_loss_J'],.5*k*(x[0]**2-x[-1]**2))
            or not 0 < g['integral_range_m2_s'][0] <= g['speed_integral_m2_s'] <= g['integral_range_m2_s'][1] < math.inf):
        raise ValueError
    if work[0]+viscous[0] > loss[1] or work[1]+viscous[1] < loss[0]:
        return dict(out,status='conflict',reason='The friction and linear work ranges miss the observed energy loss.')
    return dict(out,status='conditional' if fmin > 0 else 'ambiguous',
                reason='A constant opposing force is required under this model.' if fmin > 0 else
                       'Zero sliding friction remains possible. The upper bound is not a detection.',
                turns=len(turns),half_period_range_s=period,linear_log_loss_range=[d0,d1],
                friction_N=friction,linear_total_N_s_m=linear,mass_range_kg=mass,
                friction_work_J=work.tolist(),linear_work_J=viscous.tolist(),observed_loss_J=loss)


def compare(report, series, source):
    """Test a local loss law. Air resistance and linear mechanical loss remain confounded."""
    out = dict(version=VERSION,status='withheld',qualified=False,runs=[],max_turns=MAX_TURNS,
               model='Linear spring, constant inertia, uninterrupted Coulomb sliding and total linear loss.',
               dry_correction_N_s_m=None, fluid_loss_N_s_m=None)
    energy = report['energy_loss']
    base = report['linear_damping']
    competing = [key for key in ('nonlinear_damping','history_damping','nonlinear_inverse')
                 if report[key]['status'] in ('conditional','conflict')]
    if report['likelihood']['status'] == 'conflict':
        competing.append('likelihood')
    if competing:
        return dict(out,status='conflict',competing=competing,
                    reason='Competing damping or spring evidence. Inspect those fits separately.')
    if energy['status'] != 'conditional' or base['status'] != 'conditional':
        return dict(out,status='conflict' if 'conflict' in (base['status'],energy['status']) else 'withheld',
                    reason='Need consistent, resolved turn energy and oscillator evidence. '+energy['reason'])
    try:
        ruler, osc = report['ruler'],source['oscillator_setup']
        cal,kind = source['spring_calibration'],source['experiment_kind']
        sid,rev = ruler['setup'],ruler['revision']
        zero,u,start = ruler['reference_errors_mm']['eq'],ruler['uncertainty_mm'],report['release_row']
        dt = np.diff(series['tick_us'])
        if (source['kind'] != 'buffered' or source['origin'] != 'physical' or not source['accepted']
                or not source['session_complete'] or not source['input_hashes_match']
                or kind not in ('air','known','blind','unknown') or not ruler['inverse_reliable']
                or ruler['coordinate'] != 'mm from equilibrium, positive down'
                or report['references']['equilibrium'] is None or not math.isfinite(zero) or not 0 < u < math.inf
                or report['timing_breaks'] or np.ptp(series['segment']) or not series['retained'].all()
                or series['reconstructed'].any() or np.any(dt < PARAMETERS['min_tick_us'])
                or np.any(dt > PARAMETERS['max_tick_us'])):
            return dict(out,reason='Need a complete verified release with original signed ruler rows and measured equilibrium.')
        if (not sid or not rev or base['setup'] != osc or not cal
                or (source.get('density_input') and source['density_input']['kind'] != kind)
                or any(v['setup'] != sid for v in (cal,osc,energy))
                or any(d['revision'] != rev or d['equilibrium_mm'] != zero or d['uncertainty_mm'] != u
                       or d['release_row'] != start for d in (base,energy))
                or not 0 <= osc['k_u_Nm'] < osc['k_Nm'] < math.inf
                or not 0 < osc['mass_u_g']*.001 < osc['mass_kg'] < math.inf
                or any(osc[key] != energy[key] or not math.isclose(osc[key],cal[key]) for key in ('k_Nm','k_u_Nm'))):
            return dict(out,reason='Match the measured spring, mass, release and ruler to the energy comparison.')
        out.update(setup=sid,revision=rev,release_row=start,equilibrium_mm=zero,uncertainty_mm=u,
                   experiment_kind=kind,energy_version=energy['version'],
                   attribution=('Air control includes air resistance. It cannot isolate linear mechanical loss.'
                                if kind == 'air' else
                                'Linear mechanical loss and linear fluid resistance share the same speed dependence. '
                                'This release cannot separate them.'))
        runs = []
        previous = start
        for i,g in enumerate(energy['runs']):
            if g['status'] == 'conflict':
                return dict(out,status='conflict',reason='Conflicting local energy evidence. Inspect each stretch separately.')
            if g['status'] != 'conditional':
                continue
            if g['linear_run'] != i or g['start'] < previous:
                raise ValueError
            runs.append(_run(g,base['runs'][i],series,out,osc))
            previous = g['stop']
    except (KeyError, TypeError, ValueError, IndexError, ArithmeticError):
        return dict(out,reason='Incomplete or inconsistent trial, timing, turn or calibration evidence.')
    if not runs:
        return dict(out,reason='No supported energy interval.')
    out['runs'] = runs
    if any(g['status']=='conflict' for g in runs):
        return dict(out,status='conflict',reason='Check the separate stretches. No combined loss estimate.')
    supported = [g for g in runs if 'friction_N' in g]
    if not supported:
        return dict(out,reason='No interval resolves the sliding model.')
    if any(max(g[key][0] for g in supported) > min(g[key][1] for g in supported)
           for key in ('friction_N','linear_total_N_s_m')):
        return dict(out,status='conflict',reason='The local loss ranges disagree. Keep the results separate.')
    return dict(out,status='ambiguous' if any(g['status']=='ambiguous' for g in supported) else 'conditional',
                reason='Local sensitivity bounds for a sliding model. No dry loss was subtracted.')


def preview(result):
    return dict(result,runs=result['runs'][:12])
