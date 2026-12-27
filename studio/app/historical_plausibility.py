"""Read-only plausibility of one observed magnetic frequency against a reviewed release."""
import math

from . import historical_comparison as comparison, science, selection, turn_timing
from .m3 import repository

VERSION = 'M8.6A-plausibility-1'
METHODS = ('peaks','zero')
BASIS = ('This check requires one continuous post-release run per recording. Full cycles use same-direction turns '
         'and equilibrium crossings. Peak times allow one local sample step on either side. '
         'Crossing times use the observed brackets including near-zero samples.')
SCOPE = ('These ranges describe timing sensitivity only. Both methods use the same signal. '
         'One historical recording cannot establish normal variation, accuracy or a physical change. '
         'No fitted frequency is used. A fit started from this history cannot independently validate it.')


def _support(side,report,series):
    """Cross-check the recovered observation with the existing sampling and crossing screens."""
    quick = report['selection'] = selection.quick(report,series)
    timing = turn_timing.compare(report,series,side['evidence'])
    runs = [run for run in timing['runs'] if run['status']=='consistent']
    summary = dict(coordinate=timing['coordinate'],status=timing['status'],reason=timing['reason'],
                   timing_limits=timing['limits'],regime=quick['regime'],
                   excluded=[{k:run[k] for k in ('start','stop','reason')} for run in timing['runs']
                             if run['status']!='consistent'])
    if timing['status']!='diagnostic':
        return summary,timing['reason']
    if timing['coordinate']!='weighted' or quick['regime'] in ('off-axis','conflicting'):
        return summary,'Need the same resolved weighted magnetic coordinate as the recovered frequency.'
    if (timing['split_support'] or len(runs)!=1 or runs[0]['stage']!='post_release'
            or len(side['sections'])!=1):
        return summary,'Need one continuous post-release timing run. Separate stretches cannot be pooled.'
    run = runs[0]
    summary['run'] = run
    frequency = side['observations']['frequency']['value']
    for method in METHODS:
        lo,hi = run[method]['sensitivity_hz']
        if not (math.isfinite(hi) and 0<lo<=frequency<=hi):
            return summary,'Both local timing ranges must support the recovered magnetic frequency.'
    return summary,None


def _overlap(ranges):
    lo = max(r[0] for r in ranges)
    hi = min(r[1] for r in ranges)
    return [lo,hi] if lo<=hi else None


def _screen(current,historical):
    """Closed intervals, with a distinct result for partial agreement between the two methods."""
    shared = {k:_overlap([current[k]['sensitivity_hz'],historical[k]['sensitivity_hz']]) for k in METHODS}
    common = _overlap(shared.values()) if all(shared.values()) else None
    if common:
        return 'overlap','Both timing methods allow a common magnetic frequency across the two releases.',shared,common
    if not any(shared.values()):
        return 'separated','Both timing methods give separate ranges. Review the original recordings and conditions.',shared,None
    return 'inconclusive','The timing methods do not give a single shared range. Keep the observations separate.',shared,None


def check(eid,trial,historical,comparison_id):
    """Recheck only the selected bytes. No model fit, historical seed or experiment-wide inference."""
    return check_pair(*comparison.reviewed_pair(eid,trial,historical,comparison_id))


def check_pair(pair,selected,earlier):
    """Use the same verified samples for timing and any subsequent cycle-level review."""
    limits = list(pair['limits'])
    row = next(r for r in pair['rows'] if r['key']=='frequency')
    sides = (('Selected',selected),('Historical',earlier))
    for label,(side,_,_) in sides:
        obs = side['observations']['frequency']
        if obs['status']!='diagnostic' or obs['unit']!='Hz' or obs['value'] is None or obs['value']<=0:
            limits.append(label+' frequency · '+obs['reason'])
    if not limits and (row['difference'] is None or pair['conditions']['status']!='recorded conditions match'):
        limits.append('Need comparable frequency observations under matching recorded conditions.')

    support = {}
    if not limits:
        for label,recording in sides:
            info,issue = _support(*recording)
            support[label.lower()] = info
            if issue:
                limits.append(label+' release · '+issue)
    if limits:
        status,reason,shared,common = 'withheld','The evidence does not support a frequency check.',None,None
    else:
        status,reason,shared,common = _screen(support['selected']['run'],support['historical']['run'])
    result = science.safe_json(dict(version=VERSION,timing_version=turn_timing.VERSION,selection_version=selection.VERSION,
        qualified=False,automatic_calibration=False,status=status,reason=reason,limits=limits,basis=BASIS,scope=SCOPE,
        observation='frequency',unit='Hz',comparison=pair,support=support,method_overlap_hz=shared,common_hz=common))
    return dict(result,check_id=repository.identifier(result))
