"""Descriptive magnetic references in counts. No serial I/O or trial qualification."""
import math

import numpy as np


MIN_ROWS = 20
# Spread of a uniform one-count quantization bin, not a calibrated noise model.
QUANTIZATION = 1 / math.sqrt(12)


def _mad(x):
    return np.median(np.abs(x - np.median(x, axis=0)), axis=0)


def _window(x, t):
    """Compare time structure with robust, within-interval noise on each axis."""
    center = np.median(x, axis=0)
    mad = _mad(x)
    # A stationary increment has zero center. Centering on the *sample*
    # median instead can erase quantized jitter (e.g. steps +1,+1,-2).
    steps = np.median(np.abs(np.diff(x, axis=0)), axis=0)
    noise = np.maximum(QUANTIZATION, 1.4826 * steps / math.sqrt(2))
    chunks = np.array_split(np.arange(len(x)), 4)
    levels = np.array([np.median(x[i], axis=0) for i in chunks])
    times = np.array([np.mean(t[i]) for i in chunks])
    times -= times.mean()
    slope = times @ (levels - center) / (times @ times)
    drift = slope * (t[-1] - t[0])
    # Penalize oscillation/steps even if a straight-line fit has zero slope.
    score = max(float(np.max(np.abs(drift) / noise)),
                float(np.max(np.ptp(levels, axis=0) / noise)),
                float(np.max(1.4826 * mad / noise)))
    # Winsorize only the covariance calculation. Never rewrite source observations.
    limit = 4 * np.maximum(noise, 1.4826 * mad)
    cov = np.cov(np.clip(x - center, -limit, limit), rowvar=False)
    uncertainty = np.maximum.reduce([
        np.sqrt(np.diag(cov) / len(x)), np.std(levels, axis=0, ddof=1) / 2,
        np.abs(drift) / 2, np.full(3, QUANTIZATION)])
    return dict(xyz=center.tolist(), mad=mad.tolist(), noise=noise.tolist(),
                covariance=cov.tolist(), drift_counts_s=slope.tolist(),
                uncertainty=uncertainty.tolist(), score=score, stationary=score <= 3,
                duration_s=float(t[-1]-t[0]))


def estimate(selection, samples, configuration):
    """Samples contain (u32 tick, fresh XYZ or None, flags). Never bridge missing data."""
    first = selection['start']
    runs, run, gaps = [], [], 0
    flags = set()
    for i, (tick, xyz, reasons) in enumerate(samples):
        flags.update(reasons)
        gap = i and not 0 < ((tick - samples[i-1][0]) & 0xffffffff) <= 15000
        gaps += int(bool(gap))
        if gap or xyz is None:
            run = []
        if xyz is not None:
            if not run:
                runs.append(run)
            run.append(i)
    fresh = sum(map(len, runs))
    notes = []
    result = dict(**selection, status='unavailable', reasons=notes, fresh_rows=fresh,
                  gaps=gaps, flags=sorted(flags), qualified=False)
    if configuration is not None and configuration.get('configuration_matches') is not True:
        notes.append('Recording settings failed verification.')
        return result
    candidates = []
    for run in runs:
        if len(run) < MIN_ROWS:
            continue
        x = np.array([samples[i][1] for i in run], dtype=float)
        t = np.array([((samples[i][0]-samples[run[0]][0]) & 0xffffffff) / 1e6 for i in run])
        for size in sorted({len(run), 50, MIN_ROWS}, reverse=True):
            if size > len(run):
                continue
            ends = set(range(len(run), size-1, -size//2)) | {size}
            for end in sorted(ends, reverse=True):
                start = end-size
                window = _window(x[start:end], t[start:end])
                a, b = first+run[start], first+run[end-1]+1
                # Prefer a stable plateau ending at the chosen boundary, then length.
                rank = (window['stationary'], b == selection['stop'], size, b)
                candidates.append((rank, dict(window, used_start=a, used_stop=b)))
    if not candidates:
        notes.append('Need 20 consecutive fresh XYZ rows without a timing break.')
        return result
    best = max(candidates, key=lambda pair: pair[0])[1]
    result.update(best)
    if not best['stationary']:
        notes.append('Drift or variation exceeds local noise. Choose a steadier interval.')
    if best['used_stop'] != selection['stop']:
        notes.append('The selected window ends before the requested boundary.')
    if gaps or fresh != len(samples):
        notes.append('Timing breaks or invalid readings limit coverage.')
    if configuration is None:
        notes.append('RAW1 has no verified recording settings.')
    if 'POSSIBLE_NONLINEARITY' in flags:
        notes.append('Review the flagged plateau for possible nonlinearity.')
    result['status'] = 'provisional' if notes else 'estimated'
    return result


def compare(results):
    """Recompute every hold against the latest usable equilibrium in this recording."""
    equilibria = [r for r in results if r['role']=='equilibrium' and 'xyz' in r]
    eq = max(reversed(equilibria), default=None,
             key=lambda r: (r['status']=='estimated', r['stationary']))
    for hold in results:
        if hold['role']=='equilibrium' or 'xyz' not in hold:
            continue
        notes = hold['reasons']
        if not eq:
            notes.append('Mark equilibrium to compare this hold.')
        elif max(eq['used_start'], hold['used_start']) < min(eq['used_stop'], hold['used_stop']):
            notes.append('Hold and equilibrium windows overlap. Choose distinct intervals.')
        else:
            delta = np.subtract(hold['xyz'], eq['xyz'])
            distance = float(np.linalg.norm(delta))
            cov = np.add(eq['covariance'], hold['covariance'])
            variance = np.square(eq['uncertainty']) + np.square(hold['uncertainty'])
            if distance:
                direction = delta / distance
                sigma = math.sqrt(max(0, float(direction @ cov @ direction))
                                  + float(direction**2 @ variance))
                snr = distance / sigma
            else:
                snr = 0.
            hold.update(equilibrium_id=eq['id'], delta_xyz=delta.tolist(), snr=snr)
            if eq['status'] != 'estimated':
                notes.append('Equilibrium is provisional.')
            if snr < 3:
                notes.append('Separation from equilibrium is small relative to local noise.')
            if hold['distance_mm'] and eq['stationary'] and hold['stationary'] and snr >= 3:
                signed_mm = hold['distance_mm'] * (-1 if hold['role']=='negative' else 1)
                hold['secant_counts_per_mm'] = (delta / signed_mm).tolist()
        if notes:
            hold['status'] = 'provisional'
    return eq['id'] if eq else None
