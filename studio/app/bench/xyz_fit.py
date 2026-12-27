"""Near-100 Hz, half-open, standardized XYZ fit after release detection.
Pass a contiguous, pre-screened trace and actual seconds (not sample numbers).
Use the host quality gate before and after fitting. Never force a single mode on a bad fit.
"""
import numpy as np
from scipy.optimize import least_squares
from scipy.signal import periodogram

from .water_linear import FIT_ID


def fit_xyz(t, xyz, fresh, *, release_s=None, air_window=None, offset=5, axis=None):
    """Liquid window is half-open [release+5,release+17). Historical air uses [49,89)."""
    t = np.asarray(t, float)
    xyz = np.asarray(xyz, float)
    fresh = np.asarray(fresh)
    if (t.ndim != 1 or not len(t) or xyz.shape != (len(t), 3) or fresh.shape != t.shape
            or not np.isfinite(t).all() or np.any(np.diff(t) <= 0)):
        raise ValueError("Bad timestamps, axes or validity shape")
    if (air_window is None) == (release_s is None):
        raise ValueError("Supply a detected release or one screened air interval")
    if air_window is not None:
        start, end = air_window
        seed = .007
    else:
        if offset not in (2,3,4,5,6,7):
            raise ValueError("Unsupported diagnostic interval")
        start = float(release_s) + offset
        end = start + 12
        seed = .25
    take = (t >= start) & (t < end)
    u, y = t[take] - start, xyz[take]
    if (not np.isfinite([start, end]).all() or end <= start or len(u) < 100
            or u[0] > .015 or end-start-u[-1] > .015 or np.max(np.diff(u)) > .015
            or not .009 <= np.median(np.diff(u)) <= .011):
        raise ValueError("Expected complete contiguous ~100 Hz window")
    if not (fresh[take] == 1).all() or not np.isfinite(y).all() or np.any(y.std(0) == 0):
        raise ValueError("Stale or degenerate XYZ")
    center, scale = y.mean(0), y.std(0)
    y = (y - center) / scale
    fr, power = periodogram(y, 100, nfft=max(16384,len(y)), axis=0)
    initial = fr[1 + np.argmax(power[1:].sum(1))]

    def residual(params):
        beta, f, drift = params
        phase = 2*np.pi*(f*u + drift*u*u/2)
        envelope = np.exp(-beta*u)
        terms = [envelope**j*h(j*phase) for j in range(1,4) for h in (np.sin,np.cos)]
        X = np.column_stack([np.ones_like(u), u, envelope**2] + terms)
        return (X @ np.linalg.lstsq(X, y, rcond=None)[0] - y).ravel()

    fit = least_squares(residual, [seed, initial, 0], max_nfev=80)
    beta, f, drift = fit.x
    hz = f + drift*(end-start)/2
    if (not fit.success or not np.isfinite(fit.x).all() or beta <= 0 or min(f,f+drift*(end-start)) <= 0
            or max(f,f+drift*(end-start))*3 >= 50):
        raise ValueError("Unresolved decay or frequency")
    error = fit.fun.reshape(y.shape)
    if np.linalg.matrix_rank(fit.jac) < 3:
        raise ValueError('Unidentifiable XYZ parameters.')
    noise = np.linalg.pinv(fit.jac.T @ fit.jac)[0,0]*np.mean(error**2)
    fit_id = FIT_ID if offset == 5 else FIT_ID.replace('5-17s',f'{offset}-{offset+12}s')
    answer = dict(decay_per_s=float(beta), midpoint_hz=float(hz), standardized_r2=float(1-fit.fun.var()),
                  start_s=float(start), end_s=float(end), samples=len(u), fit_id=fit_id,
                  residual_counts=float(np.sqrt(np.mean((scale*error)**2))),
                  noise_per_s=float(np.sqrt(max(0.,noise))),
                  strong_samples=int(np.sum(np.abs(xyz[take]).max(axis=1)>=18000)))
    if axis is not None:
        predicted = center+(y+error)*scale
        answer['overlay'] = np.column_stack((t[take],predicted@axis))[::max(1,len(u)//420)].tolist()
    return answer


def attach(out, t, b, mask, air):
    # Keep the original trajectory diagnostics. Refit against the entire
    # timestamp ledger, including invalid ticks, never the filtered array.
    if not out.get('usable'):
        return
    out['water_windows'] = {}
    for offset in ([5] if air else [5,3,7]):
        try:
            if air:
                end = int(np.floor(t[-1]))
                start = end-40
                if start < out['release_s']+4:
                    raise ValueError('Need a screened 40 s air tail.')
                args = dict(air_window=(start,end))
            else:
                args = dict(release_s=out['release_s'],offset=offset)
            with np.errstate(invalid='raise',divide='raise',over='raise'):
                value = fit_xyz(t,b,mask,axis=out['fit']['axis'] if offset==5 else None,**args)
            if value['strong_samples'] or value['standardized_r2']<.50 or value['midpoint_hz']*(value['end_s']-value['start_s'])<5:
                raise ValueError('Strong field or inadequate oscillation in selected interval.')
            out['water_windows'][str(offset)] = value
        except (FloatingPointError, np.linalg.LinAlgError, ValueError, OverflowError) as exc:
            out.setdefault('water_errors',{})[str(offset)]=str(exc)
