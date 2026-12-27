"""Dimensionless magnetic log loss over complete cycles, using the observed timing spans."""
import numpy as np

from . import recovery


VERSION = 'M8.5B-decrement-1'
# Two opposite turns this far from zero also meet the recovery full-swing floor.
MIN_SIGMA = recovery.LIMITS['decay_swing_sigma']/2
MIN_FALL = recovery.LIMITS['min_fall']
MAX_REBOUND = recovery.LIMITS['max_rebound']
MAX_SPREAD = recovery.LIMITS['max_decay_spread']


def _side(rows, ticks, amplitude, noise):
    """Log ratios telescope. Use the full elapsed time even when individual periods vary."""
    n = len(rows)-1
    duration = (int(ticks[-1])-int(ticks[0]))*1e-6
    first, last = float(amplitude[0]), float(amplitude[-1])
    result = dict(status='withheld', cycles=n, start=int(rows[0]), stop=int(rows[-1])+1,
                  elapsed_s=duration, first_amplitude=first, last_amplitude=last)
    if last-first > 2*noise:
        return dict(result, reason='Amplitude grows across these cycles.')
    if np.any(amplitude[1:] > (1+MAX_REBOUND)*amplitude[:-1]):
        return dict(result, reason='Amplitude rebounds by more than 15% between like turns.')
    if last > (1-MIN_FALL)*first or first-last <= 2*noise:
        return dict(result, reason='Need at least 15% total loss that remains positive under the noise check.')

    loss = float(np.log(first/last))
    sensitivity = [float(np.log((first-d)/(last+d))/n) for d in (noise,-noise)]
    ratios = np.log(amplitude[:-1]/amplitude[1:])
    intervals = np.diff(ticks)*1e-6
    pairs = [dict(rows=rows[i:i+2].tolist(), ticks_us=ticks[i:i+2].tolist(),
                  amplitudes=amplitude[i:i+2].tolist(), elapsed_s=float(dt),
                  decrement=float(delta), rate_per_s=float(delta/dt))
             for i,(delta,dt) in enumerate(zip(ratios,intervals))]
    return dict(result, status='diagnostic', decrement=loss/n, rate_per_s=loss/duration,
                sensitivity=sensitivity, cycle_range=[float(ratios.min()),float(ratios.max())],
                pairs=pairs)


def _disagree(values):
    return len(values)>1 and np.ptp(values)>MAX_SPREAD*np.median(values)


def _run(index, timing, signal, clock, noise):
    out = dict(timing_run=index, start=timing['start'], stop=timing['stop'],
               stage=timing['stage'], status='withheld')
    if timing['status']!='consistent':
        return dict(out, reason=timing['reason'])
    rows = np.asarray(timing['turn_rows'],dtype=int)
    y = signal[rows]
    amplitude = np.abs(y)
    # Stop at the first weak extremum. Never skip it to create a longer cycle.
    weak = np.flatnonzero(amplitude < MIN_SIGMA*noise)
    if weak.size:
        end = int(weak[0])
        out['first_weak_row'] = int(rows[end])
        if end < recovery.LIMITS['frequency_turns']:
            return dict(out, reason='Need six consecutive turns at least ten noise scales from equilibrium.')
        if amplitude[end:].max() > (1+MAX_SPREAD)*amplitude[end-2:end].max():
            return dict(out, reason='Motion resumes after the turns weaken.')
        rows, y, amplitude = rows[:end], y[:end], amplitude[:end]
        out['stop'] = int(rows[-1])+1

    for label,mask in [('peaks',y>0),('troughs',y<0)]:
        side = rows[mask]
        out[label] = _side(side,clock[side],amplitude[mask],noise)
    sides = [out['peaks'],out['troughs']]
    accepted = [d for d in sides if d['status']=='diagnostic']
    if not accepted:
        return dict(out, reason='Neither direction supports a resolved falling amplitude.')
    if len(accepted)==1:
        return dict(out, status='conflict', reason='Only one direction supports a decrement.')
    if _disagree([d['decrement'] for d in sides]):
        return dict(out, status='conflict', reason='Peak and trough decrements differ by over 30% of their median.')
    return dict(out, status='diagnostic', reason='Both directions support magnetic amplitude loss.')


def compare(report, series):
    """Reuse the signed, gap-free timing partition without changing any selection or fit."""
    timing = report['turn_timing']
    result = dict(version=VERSION, qualified=False, simulated=timing['simulated'],
                  split_support=timing['split_support'],
                  coordinate=timing['coordinate'], status='withheld', unit='dimensionless',
                  limits=dict(min_turn_sigma=MIN_SIGMA, min_fall=MIN_FALL,
                              max_rebound=MAX_REBOUND, max_relative_spread=MAX_SPREAD),
                  runs=[], run_count=0)
    if not timing['runs']:
        return dict(result, reason=timing['reason'])
    sigma = timing['noise_sigma']
    result['noise_sigma'] = sigma
    runs = result['runs']
    for index,span in enumerate(timing['runs']):
        runs.append(_run(index,span,series[timing['coordinate']],series['tick_us'],sigma))
    result['run_count'] = len(runs)
    if all(r['status']=='withheld' for r in runs):
        return dict(result, reason='No stretch supports a decrement. Review the local checks.')
    if timing['status']=='conflict' or any(r['status']=='conflict' for r in runs):
        return dict(result, status='conflict', reason='Timing or directional results disagree. Keep the estimates separate.')
    for side in ('peaks','troughs'):
        if _disagree([r[side]['decrement'] for r in runs if r['status']=='diagnostic']):
            return dict(result, status='conflict', reason='Decrements differ across stretches. Compare them separately.')
    return dict(result, status='diagnostic', reason='Local magnetic loss only. No mechanical calibration is implied.')


def preview(result):
    """Keep every cycle in the manifest and bound the interactive review."""
    runs = []
    for r in result['runs'][:12]:
        summary = dict(r)
        for side in ('peaks','troughs'):
            if side in r:
                summary[side] = {k:v for k,v in r[side].items() if k!='pairs'}
        runs.append(summary)
    return dict(result,runs=runs)
