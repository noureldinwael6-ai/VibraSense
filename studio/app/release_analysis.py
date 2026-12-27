"""Retrospective motion onset from observed XYZ. No resampling or serial operations."""
import numpy as np


def _length(x):
    return np.linalg.norm(x, axis=-1)


def _segments(x, us):
    valid = np.isfinite(x).all(axis=1)
    dt = np.diff(us)
    adjacent = valid[:-1] & valid[1:] & (dt > 0) & (dt <= 15000)
    starts = np.flatnonzero(valid & ~np.r_[False, adjacent])
    ends = np.flatnonzero(valid & ~np.r_[adjacent, False])+1
    return zip(starts.tolist(), ends.tolist())


def _changes(x, us, start, end):
    """Coarse, vectorized change screen followed by sustained departure timing."""
    # Keep temporary arrays bounded even on a full-length recording.
    next_search = start
    for chunk in range(start+24, end-23, 4096):
        split = np.arange(chunk, min(chunk+4096, end-23), 2)
        pre = x[split[:, None]+np.arange(-24, 0)]
        post = x[split[:, None]+np.arange(24)]
        center = np.median(pre, axis=1)
        noise = np.maximum(.5, 1.4826*np.median(np.abs(pre-center[:, None]), axis=1))
        steps = np.median(np.abs(np.diff(pre, axis=1)), axis=1)
        noise = np.maximum(noise, 1.4826*steps/np.sqrt(2))
        z = (post-center[:, None])/noise[:, None]
        distance = _length(z)
        change = _length(np.median(z[:, 8:20], axis=1))
        # Do not interpret continued travel at the pre-window rate as a release.
        trend = _length((np.median(pre[:, -6:], axis=1)-np.median(pre[:, :6], axis=1))/noise)
        mask = (change > 7) & ((distance > 4).sum(axis=1) >= 14) & (change > 3*trend)
        for k in np.flatnonzero(mask):
            i = int(split[k])
            if i < next_search:
                continue
            base, scale = center[k], noise[k]
            # Include a few preceding points so a late split can still find the crossing.
            a = i-6
            d = _length((x[a:i+24]-base)/scale)
            above = np.flatnonzero(np.convolve((d > 4).astype(int), np.ones(5), 'valid') >= 4)
            if not len(above):
                continue
            j = int(above[0])
            row = a+j+int(np.argmax(d[j:j+5] > 4))
            if row <= a or row > i+12:
                continue
            # Confirm the change in the same direction near the refined onset.
            # A later, unrelated jump must not validate an earlier small excursion.
            local = (np.median(x[row+3:row+11],axis=0)-base)/scale
            if _length(local) <= 4 or local @ np.median(z[k,8:20],axis=0) <= 0:
                continue
            # Last compatible sample to sustained confirmation. This is an
            # observation bracket, not a calibrated mechanical release time.
            low = row-1
            while low > a and d[low-a] > 2:
                low -= 1
            high = row+4
            left = np.median(x[row-4:row-1], axis=0)
            right = np.median(x[row+2:row+5], axis=0)
            slope = (right-left)*1e6/(us[row+3]-us[row-3])
            if _length((right-left)/scale) < 2:
                continue
            yield dict(row=row, low=low, high=high, span_ms=float(us[high]-us[low])/1000,
                       velocity_counts_s=slope.tolist(), change_score=float(change[k]),
                       base=base, scale=scale, end=end)
            # Skip repeated hypotheses from the same local transition.
            next_search = row+30


def _trajectory(x, us, candidate, hold, equilibrium):
    row, base, noise = candidate['row'], candidate.pop('base'), candidate.pop('scale')
    end = min(candidate.pop('end'), row+200)
    y = x[row:end]
    # The direction is estimated anew from this vector change. No fixed sensor
    # axis, signed hold direction or release projection is required to trigger.
    delta = np.median(y[:10], axis=0)-base
    direction = delta / max(float(_length(delta)), 1e-12)
    level = np.median((y[:len(y)//4*4]-base).reshape(-1,4,3), axis=1) @ direction
    sigma = float(_length(noise*direction))
    span = float(np.ptp(level))
    peak = int(np.argmax(level))
    reversal = float(level[peak]-np.min(level[peak:]))
    shape = 'ambiguous'
    if len(level) >= 6 and span > 6*sigma:
        if reversal > max(.12*abs(level[peak]), 5*sigma):
            shape = 'reversal'
        elif np.median(level[-3:])-level[0] > max(.4*span, 4*sigma):
            shape = 'relaxation-like'
    match = False
    departure = None
    if hold:
        scale = np.maximum(noise, np.maximum(hold['noise'], hold['uncertainty']))
        departure = float(_length((np.median(y[:10],axis=0)-hold['xyz'])/scale))
        match = (row >= hold['used_stop']-1 and _length((base-hold['xyz'])/scale) <= 6
                 and departure > 3)
    toward = None
    if equilibrium:
        toward = bool(_length(base+delta-equilibrium['xyz']) < _length(base-equilibrium['xyz']))
    candidate.update(trajectory=shape, followup_ms=float(us[end-1]-us[row])/1000,
                     matches_hold=bool(match), hold_departure_score=departure,
                     toward_equilibrium=toward, micros_u32=int(us[row]) & 0xffffffff)
    return candidate


def detect(x, us, references, equilibrium_id):
    """Return a hypothesis independently of manual marks and timing selections."""
    hold = next((r for r in reversed(references) if r['role']!='equilibrium' and 'xyz' in r), None)
    eq = next((r for r in references if r['id']==equilibrium_id), None)
    report = dict(status='unresolved', hold_id=hold['id'] if hold else None,
                  equilibrium_id=equilibrium_id, candidates=[])
    if len(x) < 48:
        return report
    best = []
    count = 0
    for start, end in _segments(x, us):
        for change in _changes(x, us, start, end):
            event = _trajectory(x, us, change, hold, eq)
            rank = (event['matches_hold'], event['trajectory']!='ambiguous',
                    event['toward_equilibrium'] is True)
            count += 1
            best.append((rank,event))
            best.sort(key=lambda v:v[0], reverse=True)
            del best[5:]
    if best:
        rank, first = best[0]
        competing = len(best)>1 and best[1][0]==rank
        clear = (rank[1] and not competing and (not hold or first['matches_hold']))
        report.update(status='suggested' if clear else 'ambiguous', count=count,
                      candidates=[c for _,c in best])
    return report


def interval(us, row, pre_s, post_s):
    """Clip the requested span at timebase breaks. Do not manufacture padding."""
    if row is None:
        return None
    dt = np.diff(us)
    cuts = np.flatnonzero((dt<=0) | (dt>15000))+1
    a = int(max(cuts[cuts<=row],default=0))
    b = int(min(cuts[cuts>row],default=len(us)))
    lo = a+int(np.searchsorted(us[a:b],us[row]-pre_s*1e6))
    hi = a+int(np.searchsorted(us[a:b],us[row]+post_s*1e6,side='right'))
    return dict(start=lo, stop=hi, pre_s=float(us[row]-us[lo])/1e6,
                post_s=float(us[hi-1]-us[row])/1e6,
                pre_short=bool(us[row]-us[a] < pre_s*1e6),
                post_short=bool(us[b-1]-us[row] < post_s*1e6))
