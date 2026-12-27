"""Read-only detection of sustained magnetic frequency departures in one reviewed pair."""
from itertools import groupby

import numpy as np

from . import historical_comparison as comparison, historical_plausibility as plausibility, science, turn_timing
from .m3 import repository

VERSION = 'M8.6A-anomaly-1'
MIN_CYCLES = 3
RULE = (f'Flag at least {MIN_CYCLES} consecutive full cycles when peak and zero-crossing timing agree '
        'and both ranges stay strictly above or strictly below the entire historical timing range. '
        'A touching range, conflicting cycle or direction change breaks the sequence.')
SCOPE = ('These are sampling sensitivity ranges in Hz. Both methods use the same magnetic signal. '
         'One historical release cannot define a normal population, diagnose a fault or prove a physical change. '
         'The flag is for review only. It changes no settings, calibration or trial decisions.')


def _cycles(run,ticks):
    """Advance by a full turn pair. Adjacent estimates share endpoints, never half-cycle votes."""
    events = run['crossings']
    turns = np.asarray(run['turn_ticks_us'])
    step = int(np.max(np.diff(ticks[run['start']:run['stop']])))
    support = np.asarray([e['support_rows'] for e in events])
    crossings = np.asarray([e['tick_us'] for e in events])
    cycles = []
    for i in range(0,len(events)-2,2):
        span = slice(i,i+3)
        t = turns[span]
        peak = turn_timing._timing(t,t-step,t+step)
        lo,hi = ticks[support[span]].T
        zero = turn_timing._timing(crossings[span],lo,hi)
        p,z = peak['sensitivity_hz'],zero['sensitivity_hz']
        agree = max(p[0],z[0])<=min(p[1],z[1])
        a,b = run['turn_rows'][i],events[i+2]['support_rows'][1]+1
        cycles.append(dict(number=len(cycles)+1,start=a,stop=b,first_tick_us=ticks[a],last_tick_us=ticks[b-1],
                           peak_hz=peak['frequency_hz'],crossing_hz=zero['frequency_hz'],
                           peak_range_hz=p,crossing_range_hz=z,agrees=agree,
                           range_hz=[min(p[0],z[0]),max(p[1],z[1])]))
    return cycles


def _longest_support(cycles):
    return max((sum(1 for _ in group) for ok,group in groupby(cycles,key=lambda c:c['agrees']) if ok),default=0)


def _departure(cycle,reference):
    low,high = cycle['range_hz']
    if not cycle['agrees']:
        return 'unsupported',None
    if low>reference[1]:
        return 'higher',low-reference[1]
    if high<reference[0]:
        return 'lower',reference[0]-high
    return 'overlap',0.


def _events(cycles,reference):
    for cycle in cycles:
        cycle['direction'],cycle['gap_hz'] = _departure(cycle,reference)
    events = []
    for direction,group in groupby(cycles,key=lambda c:c['direction']):
        block = list(group)
        if direction not in ('higher','lower') or len(block)<MIN_CYCLES:
            continue
        first,last = block[0],block[-1]
        events.append(dict(direction=direction,cycles=len(block),first_cycle=first['number'],last_cycle=last['number'],
                           start=first['start'],stop=last['stop'],first_tick_us=first['first_tick_us'],
                           last_tick_us=last['last_tick_us'],minimum_gap_hz=min(c['gap_hz'] for c in block)))
    return events


def detect(eid,trial,historical,comparison_id):
    pair,selected,earlier = comparison.reviewed_pair(eid,trial,historical,comparison_id)
    timing = plausibility.check_pair(pair,selected,earlier)
    limits = list(timing['limits'])
    if timing['status'] in ('inconclusive','withheld') and not limits:
        limits.append(timing['reason'])
    support = {}
    events = []
    reference = None
    if not limits:
        for label,recording in (('selected',selected),('historical',earlier)):
            run = timing['support'][label]['run']
            cycles = _cycles(run,recording[2]['tick_us'])
            longest = _longest_support(cycles)
            support[label] = dict(source_id=recording[0]['evidence']['source_id'],cycles=cycles,
                                  longest_supported=longest,unsupported=sum(not c['agrees'] for c in cycles))
            if longest<MIN_CYCLES:
                limits.append(f'{label.capitalize()} release needs {MIN_CYCLES} consecutive cycles with agreement between methods.')
    if limits:
        status,reason = 'withheld','Insufficient comparable evidence for a departure decision.'
    else:
        # Include all historical intervals, including the opposite phase and both timing methods.
        run = timing['support']['historical']['run']
        bands = [run[key]['sensitivity_hz'] for key in plausibility.METHODS]
        reference = [min(b[0] for b in bands),max(b[1] for b in bands)]
        events = _events(support['selected']['cycles'],reference)
        if events:
            status,reason = 'review','Inspect the marked rows and original conditions before interpreting this shift.'
        else:
            status,reason = 'no_flag','No supported sequence met the rule. Shorter changes may still be present.'
    result = science.safe_json(dict(version=VERSION,status=status,reason=reason,limits=limits,events=events,
        flagged=None if limits else bool(events),qualified=False,automatic_calibration=False,unit='Hz',
        observation='magnetic frequency',rule=RULE,minimum_cycles=MIN_CYCLES,scope=SCOPE,
        reference_hz=reference,support=support,timing=timing))
    return dict(result,anomaly_id=repository.identifier(result))
