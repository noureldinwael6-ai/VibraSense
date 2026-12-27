"""Local air-subtracted comparison for water-like oscillatory responses.

The frozen waveform predictor stays independent. Reference coefficients
use the same signed projection, timestamps and windows as an unknown.
"""
import hashlib
import math
from statistics import median

import numpy as np
from scipy.optimize import least_squares

from ..bench.water_linear import reference_water_cp
from .wave import DRY

METHOD = "axial-water-1"
OFFSETS = (3, 5, 7)
AIR = .5 * DRY * (2 * math.pi * 1.3856)**2
# (signed XYZ SHA-256, probe temperature, beta and midpoint Hz by window)
# Only accepted C controls enter this estimator. W stays a separate check.
CONTROLS = (
    ("ec07c23907186c18b29105cbefcd4029f5be9fa8650cde528291d4b3b1469390", 19.375,
     ((.224176774,1.3930585), (.236181853,1.3986908), (.251578397,1.4091088))),
    ("7c18f35da40cca50b74f0bf8ef1b093b209d8a261e9e360f1ebf4d24792c7291", 19.4375,
     ((.225850439,1.3853629), (.236227736,1.3868308), (.255097745,1.3937076))),
)


def window(t, signal, offset):
    take = (t >= offset) & (t < offset + 12)
    u = t[take] - offset
    y = signal[take]
    if (len(y) < 1150 or u[0] > .015 or u[-1] < 11.985
            or np.max(np.diff(u)) > .015 or np.std(y) < 1):
        raise ValueError("Need a continuous 19 s return with a clear axial signal.")
    y = (y-y.mean()) / y.std()
    freq = np.fft.rfftfreq(16384, np.median(np.diff(u)))
    seed = freq[1 + np.argmax(abs(np.fft.rfft(y, 16384))[1:])]
    if not 1.1 < seed < 1.7:
        raise ValueError("The dominant axial frequency is outside the water comparison.")

    # Variable projection leaves only decay, frequency and linear frequency
    # drift nonlinear. Fit baseline, sensor harmonics and phase separately.
    def residual(z):
        beta, hz, drift = z
        phase = 2*np.pi*u*(hz+.5*drift*u)
        envelope = np.exp(-beta*u)
        basis = [np.ones_like(u), u, envelope**2]
        for k in (1, 2, 3):
            basis.extend((envelope**k*np.cos(k*phase), envelope**k*np.sin(k*phase)))
        a = np.column_stack(basis)
        return a @ np.linalg.lstsq(a, y, rcond=None)[0] - y

    sol = least_squares(residual, [.22,seed,0], bounds=([.02,1.05,-.04],[1.,1.75,.04]), max_nfev=45)
    beta,hz,drift = sol.x
    quality = float(1-np.mean(sol.fun**2))
    if (not sol.success or sol.active_mask.any() or np.linalg.matrix_rank(sol.jac) < 3
            or not math.isfinite(quality) or quality < .90):
        raise ValueError("Axial fit is weak. Check lateral movement and clearance.")
    return dict(offset_s=offset, beta=float(beta), hz=float(hz+6*drift), r2=quality)


def fit(trace):
    t,x,f,m = trace
    t,x,f = np.asarray(t,float)-float(m), np.asarray(x,float), np.asarray(f)
    if (t.ndim!=1 or len(t)<1900 or x.shape!=(len(t),3) or f.shape!=t.shape
            or not np.isfinite(t).all() or not np.isfinite(x).all() or not np.all(f==1)
            or np.min(np.diff(t))<=0 or np.max(np.diff(t))>.016 or np.max(abs(x))>=32767
            or t[0]>-.26 or t[-1]<18.985 or np.max(abs(x[(t>=3)&(t<19)]))>=18000):
        raise ValueError("Incomplete, invalid or strong-field trace. Check the 19 s return.")
    # Use the same independently observed pre-release plateau and late
    # baseline for historical and current traces, regardless of orientation.
    direction = np.median(x[(t>-.26)&(t<-.05)],axis=0)-np.median(x[-130:],axis=0)
    if np.linalg.norm(direction)<200:
        raise ValueError("Weak hold signal. Recheck the initial stretch.")
    axial = x @ (direction/np.linalg.norm(direction))
    values = [window(t,axial,o) for o in OFFSETS]
    if np.ptp([v['hz'] for v in values])>.05:
        raise ValueError("Axial frequency changed across the return. Recheck the mounting.")
    return dict(content=hashlib.sha256(x.astype('<i4').tobytes()).hexdigest(),windows=values)


def estimate(traces, temp, density):
    """Each release has one vote. Overlapping windows diagnose sensitivity."""
    if not 2 <= len(traces) <= 12:
        raise ValueError("Need at least two independent releases.")
    # Compare against the calibration session temperature, as in anchors().
    if not abs(temp-median(c[1] for c in CONTROLS)) <= 2 or not 950 <= density <= 1050:
        raise ValueError("Outside the local temperature or density screen.")
    seen = {c[0] for c in CONTROLS}
    releases = []
    for trace in traces:
        result = fit(trace)
        if result["content"] in seen:
            raise ValueError("A repeated release or control cannot be a new sample.")
        seen.add(result["content"])
        for i, v in enumerate(result["windows"]):
            # The linear air-subtracted law is local. Use only coefficients
            # from matching time windows, never a fixed XYZ or model gain.
            gain = median(reference_water_cp(temp_c)/(controls[i][0]-AIR)
                          for _,temp_c,controls in CONTROLS)
            reference_hz = median(c[2][i][1] for c in CONTROLS)
            v.update(cp=gain*(v["beta"]-AIR), frequency_change=v["hz"]/reference_hz-1)
        cp = [v["cp"] for v in result["windows"]]
        center = median(cp)
        if not .65 <= center/reference_water_cp(median(c[1] for c in CONTROLS)) <= 1.5:
            raise ValueError("The late decay is outside the local water response range.")
        if max(cp)-min(cp) > .40*center:
            raise ValueError("The late decay changes too much between windows.")
        releases.append(dict(result,cp=center,cst=1000*center/density))
    values = [r["cp"] for r in releases]
    windows = [w for r in releases for w in r["windows"]]
    center = median(values)
    span = [w["cp"] for w in windows]
    freq = [w["hz"] for w in windows]
    shift = max(abs(w["frequency_change"]) for w in windows)
    if shift > .08 or max(freq)-min(freq) > .06 or max(values)-min(values) > .20*center:
        raise ValueError("The releases or frequency differ too much. Check the setup and repeat.")
    warnings = []
    if shift > .03:
        warnings.append("Frequency shifted from calibration. Check the spring, immersed depth and sensor position.")
    if max(span)-min(span) > .20*center:
        warnings.append("Decay varies with the time window. Check side motion and repeat with three free releases.")
    return dict(method=METHOD,controls=["C2","C5"],air_per_s=AIR,approved=False,
                cp=center,cst=1000*center/density,release_range=[min(values),max(values)],
                window_range=[min(span),max(span)],frequency_range_hz=[min(freq),max(freq)],
                warnings=warnings,releases=releases,
                # A separate what-if comparator. Never used by the prediction.
                pure_water_reference_cp=reference_water_cp(temp))
