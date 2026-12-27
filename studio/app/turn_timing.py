"""M8.5B diagnostic timing on observed magnetic rows. Never select or refit a model."""
import numpy as np

from . import recovery, selection
from .preprocessing import PARAMETERS


VERSION = 'M8.5B-1'
TURN_SIGMA = recovery.LIMITS['prominence_sigma']/2


def _crossing(y, ticks, a, b, noise):
    """One signed crossing per resolved half-cycle, on the original clock."""
    direction = 1 if y[a] < 0 else -1
    swing = direction*y[a:b+1]
    if swing[0] > -TURN_SIGMA*noise or swing[-1] < TURN_SIGMA*noise:
        raise ValueError('Both turns must clear equilibrium on opposite sides by four noise scales.')
    # Only a single transition, optionally through one exact zero, can locate the event.
    left = int(np.flatnonzero(swing < 0)[-1])
    right = int(np.flatnonzero(swing > 0)[0])
    if right <= left or right-left > 2 or np.count_nonzero(swing == 0) != right-left-1:
        raise ValueError('Repeated crossings or a zero plateau make the crossing time ambiguous.')
    if right-left == 2:
        i = j = a+left+1
        tick = int(ticks[i])
    else:
        i, j = a+left, a+right
        fraction = -swing[left]/(swing[right]-swing[left])
        tick = int(ticks[i])+float(fraction)*(int(ticks[j])-int(ticks[i]))
    # Include the sampling bracket and any contiguous near-zero samples in the sensitivity check.
    lo = a+int(np.flatnonzero(swing <= -noise)[-1])
    hi = a+int(np.flatnonzero(swing >= noise)[0])
    return dict(direction='rising' if direction==1 else 'falling', rows=[i,j], tick_us=tick,
                support_rows=[lo,hi])


def _timing(times, early, late):
    """Same-direction full periods, with a sampling sensitivity envelope in Hz."""
    periods = (times[2:]-times[:-2])*1e-6
    shortest = float(np.min(early[2:]-late[:-2]))*1e-6
    longest = float(np.max(late[2:]-early[:-2]))*1e-6
    if shortest <= 0:
        raise ValueError('Timing support overlaps across a full cycle.')
    period = float(np.median(periods))
    return dict(period_s=period, frequency_hz=1/period, cycles=len(periods),
                period_range_s=[float(periods.min()),float(periods.max())],
                sensitivity_hz=[1/longest,1/shortest],
                max_relative_deviation=float(np.max(abs(periods/period-1))))


def _compare_run(rows, s, events, issue=None):
    ticks = s['tick_us']
    a, b = int(rows[0]), int(rows[-1])+1
    run = dict(start=a, stop=b, stage=str(s['stage'][a]), turn_rows=rows.tolist(),
               turn_ticks_us=ticks[rows].tolist(), status='withheld')
    if issue:
        return dict(run, reason=issue)
    if len(rows) < recovery.LIMITS['frequency_turns']:
        return dict(run, reason='Need six alternating turns within one continuous stretch.')
    step = int(np.max(np.diff(ticks[a:b])))
    t = ticks[rows]
    if np.min(t[2:]-t[:-2]) < selection.LIMITS['min_samples_per_cycle']*step:
        return dict(run, reason='Need at least eight sample spacings per cycle on this clock.')
    run['peaks'] = _timing(t, t-step, t+step)
    try:
        support = np.asarray([e['support_rows'] for e in events])
        crossing = _timing(np.array([e['tick_us'] for e in events]),
                           ticks[support[:,0]],ticks[support[:,1]])
    except ValueError as exc:
        return dict(run, reason=str(exc))
    peaks = run['peaks']
    delta = abs(crossing['frequency_hz']/peaks['frequency_hz']-1)
    run.update(crossings=events, zero=crossing, relative_difference=delta)
    if delta > selection.LIMITS['max_disagreement']:
        return dict(run,status='conflict',reason='Peak and crossing frequencies differ by more than 10%.')
    if max(peaks['max_relative_deviation'],crossing['max_relative_deviation']) > recovery.LIMITS['max_period_deviation']:
        return dict(run,status='conflict',reason='Local cycle timing varies by more than 12% from its median.')
    return dict(run,status='consistent',reason='Local timing agrees within the comparison limits.')


def _parts(rows, s, y, noise):
    """Separate ambiguous swings without sacrificing the earlier, well-resolved cycles."""
    if len(rows) < recovery.LIMITS['frequency_turns']:
        yield _compare_run(rows,s,[])
        return
    start, events, previous = 0, [], None
    for i in range(len(rows)-1):
        issue = None
        try:
            event = _crossing(y,s['tick_us'],int(rows[i]),int(rows[i+1]),noise)
        except ValueError as exc:
            issue = str(exc)
        if i and issue != previous:
            # Two adjacent groups share their boundary turn but no crossing or period.
            yield _compare_run(rows[start:i+1],s,events,previous)
            start, events = i, []
        if issue is None:
            events.append(event)
        previous = issue
    yield _compare_run(rows[start:],s,events,previous)


def compare(report, s, source):
    """Use existing turn rows, split at every unsupported interval and retain separate answers."""
    choice, recovered = report['selection'], report['recovery']
    coordinate = choice['coordinate']
    result = dict(version=VERSION,qualified=False,coordinate=coordinate,runs=[],run_count=0,status='withheld',
                  split_support=bool(report['timing_breaks'] or report['reconstructed'] or report['unavailable']),
                  simulated=source.get('origin') in ('demo','synthetic'),
                  limits=dict(turn_sigma=TURN_SIGMA,min_turns=recovery.LIMITS['frequency_turns'],
                              min_samples_per_cycle=selection.LIMITS['min_samples_per_cycle'],
                              max_disagreement=selection.LIMITS['max_disagreement'],
                              max_section_spread=recovery.LIMITS['max_section_spread'],
                              max_period_deviation=recovery.LIMITS['max_period_deviation']))
    if (coordinate not in ('weighted','quadratic') or report['references']['equilibrium'] is None
            or report['references']['hold'] is None):
        return dict(result,reason='A resolved equilibrium and hold are required. A trace median cannot define zero.')
    if coordinate=='quadratic':
        sections = choice.get('curve_sections',[])
        noise = choice.get('noise_sigma')
    else:
        sections = recovered['sections']
        noise = recovered['noise_sigma']
    if not sections or noise is None or not np.isfinite(noise) or noise <= 0:
        return dict(result,reason='No supported alternating turns with a resolved noise scale.')
    y = s[coordinate]
    result['noise_sigma'] = float(noise)
    valid = (s['retained'] & ~s['reconstructed'] & s['reliable'] & np.isfinite(y)
             & np.isin(s['stage'],selection.MOTION))
    dt = np.diff(s['tick_us'])
    breaks = (~valid[:-1] | ~valid[1:] | (s['segment'][1:]!=s['segment'][:-1])
              | (s['stage'][1:]!=s['stage'][:-1]) | (dt<PARAMETERS['min_tick_us'])
              | (dt>PARAMETERS['max_tick_us']))
    block = np.r_[0, np.cumsum(breaks)]
    runs = result['runs']
    for section in sections:
        turns = np.asarray(section['turn_rows'],dtype=int)
        turns = turns[valid[turns]]
        if not len(turns):
            continue
        cuts = np.flatnonzero(np.diff(block[turns]))+1
        if len(cuts):
            result['split_support'] = True
        for rows in np.split(turns,cuts):
            runs.extend(_parts(rows,s,y,noise))
    result['run_count'] = len(runs)
    supported = [r for r in runs if 'zero' in r]
    if not supported:
        return dict(result,reason='No continuous stretch supports both timings. Inspect the local checks.')
    for method in ('peaks','zero'):
        periods = [r[method]['period_s'] for r in supported]
        if np.ptp(periods) > recovery.LIMITS['max_section_spread']*np.median(periods):
            return dict(result,status='conflict',reason='Local periods disagree. Keep each stretch separate.')
    if choice['regime']=='conflicting' or any(r['status']=='conflict' for r in runs):
        return dict(result,status='conflict',reason='Timing disagrees. Inspect the separate results.')
    return dict(result,status='diagnostic',reason='Local magnetic timings only. Each stretch is shown separately.')


def preview(result):
    """Bound the display while retaining all rows and crossing brackets in the manifest."""
    runs = []
    for item in result['runs'][:12]:
        summary = {k:v for k,v in item.items() if k not in ('turn_rows','turn_ticks_us','crossings')}
        summary.update(turn_count=len(item['turn_rows']),first_tick_us=item['turn_ticks_us'][0],
                       last_tick_us=item['turn_ticks_us'][-1])
        if 'crossings' in item:
            summary['first_crossing'] = item['crossings'][0]
        runs.append(summary)
    return dict(result,runs=runs)
