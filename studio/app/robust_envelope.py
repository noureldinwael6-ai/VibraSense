"""Local Theil–Sen estimates of magnetic loss. No optimizer or mechanical inference."""
import numpy as np

from . import recovery


VERSION = 'M8.5B-envelope-1'
LIMITS = dict(min_swings=5, min_amplitude_sigma=recovery.LIMITS['decay_swing_sigma']/2,
              min_fall=recovery.LIMITS['min_fall'], max_rebound=recovery.LIMITS['max_rebound'],
              max_relative_spread=recovery.LIMITS['max_decay_spread'],
              max_slope_points=128, max_median_residual_fraction=.10, max_outlier_fraction=.20)


def _line(t, amplitude, noise):
    """Take the median log loss per second. Bound the pair count even on long runs."""
    n = len(t)
    sample = np.linspace(0,n-1,min(n,LIMITS['max_slope_points']),dtype=int)
    i,j = np.triu_indices(len(sample),1)
    i,j = sample[i],sample[j]
    dt = t[j]-t[i]
    z = np.log(amplitude)
    rate = float(np.median((z[i]-z[j])/dt))
    # Monotonicity of the median bounds the result under simultaneous amplitude
    # perturbations. Overlapping pairs are dependent, so this is not a confidence interval.
    low,high = np.log(amplitude-noise),np.log(amplitude+noise)
    sensitivity = [float(np.median((low[i]-high[j])/dt)),
                   float(np.median((high[i]-low[j])/dt))]
    intercept = float(np.median(z+rate*t))
    residual = z-(intercept-rate*t)
    summary = dict(pair_count=len(dt), slope_indices=sample.tolist(), log_intercept=intercept,
                   log_rms=float(np.sqrt(np.mean(residual**2))),
                   median_abs_log_residual=float(np.median(np.abs(residual))),
                   sensitivity_per_s=sensitivity, convergence='direct')
    return rate,residual,summary


def _run(index, span, decrement, signal, clock, noise):
    result = dict(timing_run=index, start=span['start'], stop=span['stop'],
                  stage=span['stage'], status='withheld')
    if span['status']!='consistent':
        return dict(result,reason=span['reason'])
    rows = np.asarray(span['turn_rows'],dtype=int)
    y = signal[rows]
    amplitude = np.abs(np.diff(y))/2
    weak = np.flatnonzero(amplitude < LIMITS['min_amplitude_sigma']*noise)
    if len(weak):
        end = int(weak[0])
        result['first_weak_rows'] = rows[end:end+2].tolist()
        if end < LIMITS['min_swings']:
            return dict(result,reason='Need five consecutive half-swings at least ten noise scales high.')
        if amplitude[end:].max() > (1+LIMITS['max_relative_spread'])*amplitude[end-1]:
            return dict(result,reason='Motion resumes after the envelope weakens.')
        rows,y,amplitude = rows[:end+1],y[:end+1],amplitude[:end]
    ticks = clock[rows]
    seconds = (ticks-ticks[0])*1e-6
    mid = (seconds[1:]+seconds[:-1])/2
    t = mid-mid[0]
    result.update(start=int(rows[0]),stop=int(rows[-1])+1,swings=len(t),elapsed_s=float(t[-1]))
    if amplitude[-1] > (1-LIMITS['min_fall'])*amplitude[0]:
        return dict(result,reason='Growth or less than 15% observed loss across the stretch.')

    rate,residual,fit = _line(t,amplitude,noise)
    # A single disturbed turn can affect two adjacent half-swings. Keep both in the audit.
    large = np.abs(residual) > np.log1p(LIMITS['max_rebound'])
    result.update(fit,outliers=int(large.sum()),points=[
        dict(rows=rows[k:k+2].tolist(),ticks_us=ticks[k:k+2].tolist(),
             elapsed_s=float(dt),amplitude=float(amplitude[k]),log_residual=float(residual[k]),
             outlier=bool(large[k])) for k,dt in enumerate(t)])
    drop = rate*t[-1]
    if drop < -np.log1p(-LIMITS['min_fall']) or fit['sensitivity_per_s'][0]<=0:
        return dict(result,reason='Fitted loss is too small or its noise sensitivity includes zero.')
    # An isolated interior disturbance has observations on both sides. A terminal
    # rebound does not. Do not label a renewed rise as a falling tail.
    if amplitude[-1] > (1+LIMITS['max_rebound'])*amplitude[-2]:
        return dict(result,reason='Amplitude rebounds by over 15% at the endpoint.')
    if (fit['median_abs_log_residual'] > LIMITS['max_median_residual_fraction']*drop
            or large.mean() > LIMITS['max_outlier_fraction']
            or np.any(large[:-2] & large[1:-1] & large[2:])):
        return dict(result,reason='Log residuals are too large or persist over consecutive swings.')

    # Re-evaluate the existing straight-line check on exactly the same observed turns.
    plain,reason = recovery._decay(seconds,y,rows,noise)
    result.update(rate_per_s=rate,ordinary=plain,ordinary_reason=reason)
    rates = [rate]
    if plain:
        rates.append(plain['rate_per_s'])
    if decrement['status']=='conflict':
        return dict(result,status='conflict',reason='Directional losses disagree. Keep the comparisons separate.')
    if decrement['status']=='diagnostic' and decrement['stop']==result['stop']:
        rates.extend(decrement[side]['rate_per_s'] for side in ('peaks','troughs'))
    if _disagree(rates):
        return dict(result,status='conflict',reason='Magnetic loss rates disagree on this stretch.')
    reason = ('Local median only. Large residuals can indicate a disturbance or changing decay.'
              if large.any() else 'Resolved falling magnetic envelope.')
    return dict(result,status='diagnostic',reason=reason)


def _disagree(rates):
    return len(rates)>1 and np.ptp(rates)>LIMITS['max_relative_spread']*np.median(rates)


def compare(report, series):
    """Keep the timing partition, its refusals and any directional conflicts."""
    timing = report['turn_timing']
    result = dict(version=VERSION,method='Theil–Sen',unit='1/s',qualified=False,
                  simulated=timing['simulated'],coordinate=timing['coordinate'],
                  split_support=timing['split_support'],limits=LIMITS.copy(),
                  status='withheld',runs=[],run_count=timing['run_count'])
    if not timing['runs']:
        return dict(result,reason=timing['reason'])
    noise = timing['noise_sigma']
    result['noise_sigma'] = noise
    runs = result['runs']
    for i,span in enumerate(timing['runs']):
        runs.append(_run(i,span,report['log_decrement']['runs'][i],
                         series[timing['coordinate']],series['tick_us'],noise))
    rates = [r['rate_per_s'] for r in runs if 'rate_per_s' in r]
    if not rates:
        return dict(result,reason='No stretch supports a robust falling envelope. See the local checks.')
    if _disagree(rates):
        return dict(result,status='conflict',reason='Loss rates differ across stretches. Keep them separate.')
    if (timing['status']=='conflict' or report['log_decrement']['status']=='conflict'
            or any(r['status']=='conflict' for r in runs)):
        return dict(result,status='conflict',reason='Timing or loss comparisons disagree. Keep the local results separate.')
    return dict(result,status='diagnostic',reason='Magnetic loss only. Each stretch is fitted separately.')


def preview(result):
    """All swing evidence remains in the manifest."""
    return dict(result,runs=[{k:v for k,v in run.items() if k not in ('points','slope_indices')}
                             for run in result['runs'][:12]])
