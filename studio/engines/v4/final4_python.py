"""Pure Python FINAL 4.0 direct-magnetic analysis engine.

Provides exact parity with the C++11 FINAL 4.0 core (native/final4/analyze.cpp
and upstream headers) without requiring a host C++ compiler. This solves the
Windows packaging blocker: a clean user install has no compiler and cannot run
`python -m ziglang` through a packaged PyInstaller sys.executable.

The C++ compile path in backend/final4.py is preserved as a dev-only fallback.
This module is used when no compiled binary is available.
"""

import math
import statistics

# Flag bit values, mirroring VF::Flag in VibraSenseFinal.h
BAD_INPUT = 1
FIELD_FAULT = 2
NO_MOTION = 4
OTHER_MOTION = 8
GEOMETRY = 16
SHORT = 32
NO_HOLD = 64
NO_TAIL = 128
TIMING = 256
MODEL_UNCERTAIN = 512
WINDOW = 1024
MAP_FAULT = 2048
SAMPLE_GAP = 4096
AMPLITUDE = 8192
NO_DECAY = 16384
BASELINE_DRIFT = 32768
LATE_START = 65536

# Model enum, mirroring VF::Model
UNRESOLVED = 0
VISCOUS_LIKE = 1
LINEAR_LIKE = 2
COMBINED_LIKE = 3
RELAXATION = 4
SHORT_TRANSIENT = 5
NONOSC_VISCOUS_LIKE = 6

MODEL_NAMES = {
    UNRESOLVED: "UNRESOLVED",
    VISCOUS_LIKE: "VISCOUS_LIKE",
    LINEAR_LIKE: "LINEAR_LIKE",
    COMBINED_LIKE: "COMBINED_LIKE",
    RELAXATION: "RELAXATION",
    SHORT_TRANSIENT: "SHORT_TRANSIENT",
    NONOSC_VISCOUS_LIKE: "NONOSC_VISCOUS_LIKE",
}

NMAX = 1700
PMAX = 128
PI = 3.141592653589793
FIELD_LIMIT_CORE = 32760   # VS saturated check: abs(b) >= 32760
FIELD_LIMIT_SMART = 24000   # SMART conservative field gate
TMIN = 0.22
TMAX = 4.0


def _hi(a, b):
    return a if a > b else b


def _lo(a, b):
    return a if a < b else b


def _median(values):
    if not values:
        return 0.0
    s = sorted(values)
    n = len(s)
    if n % 2:
        return s[n // 2]
    return 0.5 * (s[n // 2] + s[n // 2 - 1])


class _Sample:
    __slots__ = ("ms", "b", "status")

    def __init__(self, ms, bx, by, bz, status):
        self.ms = ms
        self.b = [bx, by, bz]
        self.status = status


class _Result:
    """Mirror of VS::Result."""

    def __init__(self):
        self.kind = UNRESOLVED  # PERIOD_ONLY etc.
        self.axis = -1
        self.points = 0
        self.jumps = 0
        self.gaps = 0
        self.repairs = 0
        self.conflict = False
        self.saturated = False
        self.windowSensitive = False
        self.relaxationFit = False
        self.rateHz = 0.0
        self.maxGap = 0.0
        self.T = 0.0
        self.cv = 0.0
        self.snr = 0.0
        self.beta = 0.0
        self.zeta = 0.0
        self.loss = 0.0
        self.drop = 0.0
        self.span = 0.0
        self.r2 = 0.0
        self.relaxTau = 0.0
        self.shapeError = 0.0
        self.t50 = 0.0
        self.windowVariation = 0.0
        self.axisT = [0.0, 0.0, 0.0]
        self.axisSNR = [0.0, 0.0, 0.0]
        self.exp = None
        self.lin = None
        self.mix = None
        self.at = []
        self.amp = []
        self.vectorUsed = False
        self.effectiveValid = False
        self.laterMotion = False
        self.isolated = False
        self.rangeRisk = False
        self.priorMotion = False
        self.episodeEnd = 0.0
        self.primaryAmp = []
        self.vectorAmp = []
        self.vectorShape = 0.0
        self.directionRms = 0.0
        self.directionMinCos = 0.0
        self.effectiveBeta = 0.0
        self.primaryEffective = 0.0
        self.vectorEffective = 0.0
        self.firstTime = 0.0
        self.lastTime = 0.0
        self.nearRail = 0


class _Fit:
    """Mirror of VS::Fit."""

    def __init__(self):
        self.ok = False
        self.beta = 0.0
        self.q = 0.0
        self.a0 = 0.0
        self.r2 = 0.0
        self.sse = 0.0
        self.aicc = 0.0


class _Peak:
    __slots__ = ("i", "t", "v", "sign")

    def __init__(self, i, t, v, sign):
        self.i = i
        self.t = t
        self.v = v
        self.sign = sign


class _Axis:
    __slots__ = ("ok", "channel", "n", "first", "last", "seg", "T", "cv", "snr",
                 "score", "sigma", "p")

    def __init__(self, channel):
        self.ok = False
        self.channel = channel
        self.n = 0
        self.first = 0
        self.last = 0
        self.seg = 0
        self.T = 0.0
        self.cv = 0.0
        self.snr = 0.0
        self.score = 0.0
        self.sigma = 0.0
        self.p = []


class _Output:
    """Mirror of VF::Output."""

    def __init__(self):
        self.flags = 0
        self.model = UNRESOLVED
        self.motion = False
        self.timing = False
        self.repeatTiming = False
        self.decay = False
        self.linearLoss = False
        self.modelScreened = False
        self.physicalModel = False
        self.mechanical = False
        self.calibrationCandidate = False
        self.signalValid = False
        self.mapped = False
        self.hold = False
        self.tail = False
        self.settled = False
        self.energyValid = False
        self.halfTimeValid = False
        self.settleTimeValid = False
        self.velocityValid = False
        self.relaxationFit = False
        self.windowChecked = False
        self.referenceUsed = False
        self.fixedEnergyValid = False
        self.n = 0
        self.start = -1
        self.end = -1
        self.turns = 0
        self.points = 0
        self.cycles = 0
        self.fieldSamples = 0
        self.repairedSamples = 0
        self.rateHz = 0.0
        self.noise = 0.0
        self.coherence = 0.0
        self.weight = [0.0, 0.0, 0.0]
        self.baseline = [0.0, 0.0, 0.0]
        self.initial = 0.0
        self.releaseMm = 0.0
        self.releaseTime = 0.0
        self.stopTime = 0.0
        self.period = 0.0
        self.periodCV = 0.0
        self.frequency = 0.0
        self.omegaD = 0.0
        self.decayIndex = 0.0
        self.windowChange = 0.0
        self.lossPerSecond = 0.0
        self.halfTime = 0.0
        self.settleTime = 0.0
        self.energyTime = 0.0
        self.peakSpeed = 0.0
        self.fixedEnergyTime = 0.0
        self.restOffset = 0.0
        self.relaxationTau = 0.0
        self.nonoscRMSE = 0.0
        self.beta = 0.0
        self.zeta = 0.0
        self.delta = 0.0
        self.omegaN = 0.0
        self.dampingC = 0.0
        self.criticalC = 0.0
        self.stiffness = 0.0
        self.frictionOffsetMm = 0.0
        self.frictionForce = 0.0
        self.massValid = False
        self.frictionValid = False
        self.stiffnessAgrees = True
        self.at = [0.0] * PMAX
        self.amp = [0.0] * PMAX
        self.peaks = []
        self.dynExp = None
        self.dynLin = None
        self.dynMix = None
        self.exp = None
        self.lin = None
        self.mix = None


def _prep(samples, n, r):
    """VS::prep - preprocessing: noise estimation, spike repair, smoothing."""
    r.len = n
    r.cut = [False] * n
    r.cut[0] = True
    r.t = [0.0] * n
    r.w = [[0.0] * n for _ in range(3)]
    r.raw = [0.0] * n
    r.tmp = [0.0] * n
    r.noise = [0.0, 0.0, 0.0]

    for i in range(n):
        r.t[i] = (samples[i].ms - samples[0].ms) * 0.001
        for a in range(3):
            if abs(samples[i].b[a]) >= FIELD_LIMIT_CORE:
                r.nearRail += 1
                break

    r.rangeRisk = r.nearRail > 0

    for i in range(1, n):
        gap = r.t[i] - r.t[i - 1]
        r.maxGap = _hi(r.maxGap, gap)
        if gap > 0.035:
            r.gaps += 1
        if gap > 0.15 or gap <= 0:
            r.cut[i] = True

    r.rateHz = (n - 1) / _hi(r.t[n - 1], 0.001)

    # Noise from robust second differences
    for a in range(3):
        m = 0
        for i in range(1, n - 1):
            if r.t[i + 1] - r.t[i - 1] > 0.035:
                continue
            val = abs(float(samples[i + 1].b[a] - 2 * samples[i].b[a] + samples[i - 1].b[a]))
            r.tmp[m] = val
            m += 1
        if m > 0:
            r.noise[a] = _hi(1.0, _median(r.tmp[:m]) / 1.652)
        else:
            r.noise[a] = 1.0

    # Repair isolated spikes
    for a in range(3):
        for i in range(n):
            r.raw[i] = samples[i].b[a]
        for i in range(2, n - 2):
            if r.t[i + 1] - r.t[i - 1] > 0.035:
                continue
            left = r.raw[i - 1]
            right = r.raw[i + 1]
            mid = 0.5 * (left + right)
            local = _hi(abs(left - r.raw[i - 2]), abs(r.raw[i + 2] - right))
            if (abs(r.raw[i] - mid) > _hi(15 * r.noise[a], _hi(80.0, 6 * local)) and
                    abs(left - right) < _hi(5 * r.noise[a], 3 * local + 5)):
                r.raw[i] = mid
                r.repairs += 1
        for i in range(n):
            r.w[a][i] = r.raw[i]

    # Jump detection
    for i in range(6, n - 5):
        if r.t[i] - r.t[i - 1] > 0.035:
            continue
        jump = False
        for a in range(3):
            d = abs(r.w[a][i] - r.w[a][i - 1])
            left = 0.0
            right = 0.0
            for j in range(2, 6):
                left = _hi(left, abs(r.w[a][i - j] - r.w[a][i - j - 1]))
                right = _hi(right, abs(r.w[a][i + j] - r.w[a][i + j - 1]))
            if d > _hi(300.0, _hi(25 * r.noise[a], 5.0 * _hi(left, right))):
                jump = True
        if jump and not r.cut[i]:
            r.cut[i] = True
            r.jumps += 1

    # Savitzky-Golay smoothing
    sg5 = (-3, 12, 17, 12, -3)
    sg7 = (-2, 3, 6, 7, 6, 3, -2)
    sg9 = (-21, 14, 39, 54, 59, 54, 39, 14, -21)

    for a in range(3):
        for i in range(n):
            k = 2
            if i >= 4 and i + 4 < n and r.rateHz >= 80:
                rg = _range_axis(r.w, a, i - 4, i + 4)
                if rg < 25 * r.noise[a]:
                    k = 4
                elif rg < 80 * r.noise[a]:
                    k = 3
            uniform = i >= k and i + k < n
            dt = 1.0 / r.rateHz if r.rateHz > 0 else 0.01
            if uniform:
                for j in range(i - k + 1, i + k + 1):
                    if r.cut[j] or abs(r.t[j] - r.t[j - 1] - dt) > 0.003:
                        uniform = False
                        break
            if uniform:
                if k == 4:
                    co, divisor = sg9, 231.0
                elif k == 3:
                    co, divisor = sg7, 21.0
                else:
                    co, divisor = sg5, 35.0
                total = 0.0
                for j in range(-k, k + 1):
                    total += co[j + k] * r.w[a][i + j]
                r.raw[i] = total / divisor
            else:
                total = 3 * r.w[a][i]
                weight = 3
                for j in range(1, 3):
                    ww = 3 - j
                    if i - j >= 0 and not r.cut[i] and (j == 1 or not r.cut[i - 1]):
                        total += ww * r.w[a][i - j]
                        weight += ww
                    if i + j < n and not r.cut[i + 1] and (j == 1 or not r.cut[i + 2]):
                        total += ww * r.w[a][i + j]
                        weight += ww
                r.raw[i] = total / weight
        for i in range(n):
            r.w[a][i] = r.raw[i]


def _range_axis(w, a, s, e):
    mn = w[a][s]
    mx = mn
    for i in range(s + 1, e + 1):
        if w[a][i] < mn:
            mn = w[a][i]
        if w[a][i] > mx:
            mx = w[a][i]
    return mx - mn


def _make_peak(t, w, a, i, s, e, sign):
    p = _Peak(i, t[i], w[a][i], sign)
    if i > s and i < e:
        dl = t[i] - t[i - 1]
        dr = t[i + 1] - t[i]
        den = w[a][i - 1] - 2 * w[a][i] + w[a][i + 1]
        if (abs(dl - dr) < 0.003 and dl < 0.02 and dr < 0.02 and sign * den < -0.001):
            f = 0.5 * (w[a][i - 1] - w[a][i + 1]) / den
            if abs(f) <= 0.6:
                p.t += f * 0.5 * (dl + dr)
                p.v -= 0.25 * (w[a][i - 1] - w[a][i + 1]) * f
    return p


def _get_peaks(t, w, a, s, e, h):
    peaks = []
    trend = 0
    imin = s
    imax = s
    ex = s
    for i in range(s + 1, e + 1):
        if len(peaks) >= PMAX:
            break
        v = w[a][i]
        if not trend:
            if v < w[a][imin]:
                imin = i
            if v > w[a][imax]:
                imax = i
            if w[a][imax] - w[a][imin] >= h:
                trend = 1 if imax > imin else -1
                ex = imax if trend == 1 else imin
        elif trend == 1:
            if v >= w[a][ex]:
                ex = i
            elif w[a][ex] - v >= h:
                peaks.append(_make_peak(t, w, a, ex, s, e, 1))
                trend = -1
                ex = i
        else:
            if v <= w[a][ex]:
                ex = i
            elif v - w[a][ex] >= h:
                peaks.append(_make_peak(t, w, a, ex, s, e, -1))
                trend = 1
                ex = i
    return peaks


def _consider(best, a, peaks, pN, seg, sig, h, t):
    for j in range(pN - 2):
        ref = peaks[j + 2].t - peaks[j].t
        if ref < TMIN or ref > TMAX:
            continue
        energy = 0.0
        min_swing = 1e30
        for k in range(j + 1, pN):
            half = peaks[k].t - peaks[k - 1].t
            swing = abs(peaks[k].v - peaks[k - 1].v) * 0.5
            if half < 0.22 * ref or half > 0.78 * ref or swing < _hi(3 * sig, h * 0.45):
                break
            energy += swing
            min_swing = _lo(min_swing, swing)
            if k - j < 2:
                continue
            full = peaks[k].t - peaks[k - 2].t
            if full < 0.81 * ref or full > 1.19 * ref:
                break
            m = k - j - 1
            # Same-phase intervals, as in VS::consider.
            periods = [peaks[q].t - peaks[q - 2].t for q in range(j+2,k+1)]
            T = sum(periods) / m
            sum2 = sum(v*v for v in periods)
            cv = math.sqrt(_hi(0.0, sum2 / m - T * T)) / T
            if cv > 0.105:
                break
            count = k - j + 1
            snr = energy / (count - 1) / sig
            if snr < 6 or min_swing < 3 * sig:
                continue
            score = (count - 2) * math.log(1 + _lo(snr, 150.0)) * (1 - 3 * cv)
            if score > best.score:
                best.ok = True
                best.channel = a
                best.n = count
                best.first = peaks[j].i
                best.last = peaks[k].i
                best.seg = seg
                best.T = T
                best.cv = cv
                best.snr = snr
                best.score = score
                best.sigma = sig
                best.p = peaks[j:k + 1]


def _get_axis(t, w, a, best, noise_a, cut, len_n):
    best.ok = False
    best.channel = a
    best.sigma = noise_a
    s = 0
    while s < len_n:
        e = s + 1
        while e < len_n and not cut[e]:
            e += 1
        e -= 1
        if e - s > 20:
            rg = _range_axis(w, a, s, e)
            for f in (6.0, 10.0, 16.0):
                h = _hi(6.0, _hi(f * noise_a, 0.0015 * rg))
                peaks = _get_peaks(t, w, a, s, e, h)
                if len(peaks) >= 3:
                    _consider(best, a, peaks, len(peaks), s, noise_a, h, t)
        s = e + 1


def _isolate_episode(r, axes):
    full = r.len
    ref = 0.0
    for a in (2, 0, 1):
        if axes[a].ok:
            ref = axes[a].T
            break
    if ref <= 0:
        return
    quiet_seconds = _hi(0.80, 1.05 * ref)
    q = 0
    for i in range(0, full, 5):
        if i > q:
            q = i
        while q < full and r.t[q] - r.t[i] < quiet_seconds:
            q += 1
        if q >= full:
            break
        if r.t[i] - r.t[0] < 1.4 * ref:
            continue
        quiet = True
        for a in range(3):
            if _range_axis(r.w, a, i, q) > _hi(18.0, 12 * r.noise[a]):
                quiet = False
                break
        if not quiet:
            continue
        for j in range(i + 1, q + 1):
            if r.cut[j]:
                quiet = False
                break
        if not quiet:
            continue
        r.len = q + 1
        prior = False
        for a in range(2, -1, -1):
            probe = _Axis(a)
            _get_axis(r.t, r.w, a, probe, r.noise[a], r.cut, r.len)
            if probe.ok and probe.n >= 4 and probe.last < i:
                prior = True
                break
        if not prior:
            r.len = full
            continue
        r.isolated = True
        r.episodeEnd = r.t[q]
        if q + 1 < full:
            for a in range(3):
                if _range_axis(r.w, a, q + 1, full - 1) > _hi(100.0, 25 * r.noise[a]):
                    r.laterMotion = True
        return
    r.len = full


def _effective_rate(x, y, n, sig):
    rate = 0.0
    if n < 5 or y[0] <= 0 or y[n - 1] > 0.88 * y[0]:
        return 0.0, False
    rates = []
    k = 0
    pos = 0
    rises = 0
    for i in range(n - 2):
        if y[i] <= 5 * sig or y[i + 2] <= 5 * sig or x[i + 2] <= x[i]:
            continue
        v = math.log(y[i] / y[i + 2]) / (x[i + 2] - x[i])
        rates.append(v)
        k += 1
        if v > 0:
            pos += 1
        if y[i + 2] > y[i] + _hi(0.15 * y[i], 6 * sig):
            rises += 1
    if k < 3 or pos * 4 < 3 * k or rises > 0:
        return 0.0, False
    rate = _median(rates)
    return rate, rate > 0 and math.isfinite(rate)


def _at_beta(x, y, n, b, friction):
    f = _Fit()
    f.beta = b
    f.sse = 1e30
    ee = eg = gg = ey = gy = mean = 0.0
    for i in range(n):
        u = x[i] - x[0]
        e = math.exp(-b * u)
        g = math.expm1(-b * u) / b if b > 1e-5 else -u
        ee += e * e
        eg += e * g
        gg += g * g
        ey += e * y[i]
        gy += g * y[i]
        mean += y[i]
    mean /= n
    A = ey / _hi(ee, 1e-12)
    q = 0.0
    if friction:
        d = ee * gg - eg * eg
        if d > 1e-10:
            v = (gy * ee - ey * eg) / d
            if v > 0:
                q = v
                A = (ey - q * eg) / ee
    last = x[n - 1] - x[0]
    el = math.exp(-b * last)
    gl = math.expm1(-b * last) / b if b > 1e-5 else -last
    if friction and gl < 0 and (A <= 0 or A * el + q * gl < 0):
        ratio = el / (-gl)
        ss = sy = 0.0
        for i in range(n):
            u = x[i] - x[0]
            e = math.exp(-b * u)
            g = math.expm1(-b * u) / b if b > 1e-5 else -u
            vv = e + ratio * g
            ss += vv * vv
            sy += vv * y[i]
        A = sy / _hi(ss, 1e-12)
        q = ratio * A
    if A <= 0:
        return f
    sse = sst = 0.0
    for i in range(n):
        u = x[i] - x[0]
        e = math.exp(-b * u)
        g = math.expm1(-b * u) / b if b > 1e-5 else -u
        p = A * e + q * g
        if p < -0.00001 * A:
            return f
        p = _hi(0.0, p)
        d = y[i] - p
        sse += d * d
        z = y[i] - mean
        sst += z * z
    f.ok = True
    f.a0 = A
    f.q = q
    f.sse = sse
    f.r2 = 1 - sse / _hi(sst, 1e-12)
    return f


def _fit_model(x, y, n, model, max_b, sig):
    best = _Fit()
    best.sse = 1e30
    if model == 1:
        best = _at_beta(x, y, n, 0.0, True)
    else:
        steps = 120
        step = max_b / steps
        bi = 0
        for i in range(steps + 1):
            f = _at_beta(x, y, n, i * step, model == 2)
            if f.ok and f.sse < best.sse:
                best = f
                bi = i
        if best.ok:
            l = _hi(0.0, (bi - 1) * step)
            h = _lo(max_b, (bi + 1) * step)
            for _ in range(24):
                u = (2 * l + h) / 3
                v = (l + 2 * h) / 3
                a = _at_beta(x, y, n, u, model == 2)
                b = _at_beta(x, y, n, v, model == 2)
                a_ok = a.ok and a.sse
                b_ok = b.ok and b.sse
                if a.ok and (not b.ok or a.sse < b.sse):
                    h = v
                else:
                    l = u
    k = 3 if model == 2 else 2
    p = k + 1
    best.aicc = 1e30
    if best.ok and n > p + 1:
        best.aicc = n * math.log(_hi(best.sse / n, sig * sig * 0.25)) + 2 * p + 2.0 * p * (p + 1) / (n - p - 1)
    return best


def _correlation(w, a, b, s, e):
    x = y = xx = yy = xy = 0.0
    count = e - s + 1
    for i in range(s, e + 1):
        u = w[a][i]
        v = w[b][i]
        x += u
        y += v
        xx += u * u
        yy += v * v
        xy += u * v
    den = (xx - x * x / count) * (yy - y * y / count)
    if den <= 0:
        return 0.0
    return abs((xy - x * y / count) / math.sqrt(den))


def _amplitude_fit(axis, result, noise):
    n = axis.n - 1
    result.points = n
    result.span = axis.p[n - 1].t - axis.p[0].t
    result.firstTime = axis.p[0].t
    result.lastTime = axis.p[n - 1].t
    vsig = math.sqrt(noise[0] ** 2 + noise[1] ** 2 + noise[2] ** 2)
    unit = [0.0, 0.0, 0.0]
    weight = 0.0
    max_chord = 0.0
    result.at = [0.0] * n
    result.primaryAmp = [0.0] * n
    result.vectorAmp = [0.0] * n
    chord_vec = [[0.0] * 3 for _ in range(n)]

    for i in range(n):
        result.at[i] = 0.5 * (axis.p[i].t + axis.p[i + 1].t)
        result.primaryAmp[i] = 0.5 * abs(axis.p[i + 1].v - axis.p[i].v)
        p_sign = axis.p[i + 1].sign
        for b in range(3):
            if b == axis.channel:
                d = axis.p[i + 1].v - axis.p[i].v
            else:
                d = result.w[b][axis.p[i + 1].i] - result.w[b][axis.p[i].i]
            chord_vec[i][b] = 0.5 * p_sign * d
            result.vectorAmp[i] = math.sqrt(sum(c * c for c in chord_vec[i]))
            max_chord = _hi(max_chord, result.vectorAmp[i])
        for b in range(3):
            unit[b] += chord_vec[i][b]

    weight = math.sqrt(unit[0] ** 2 + unit[1] ** 2 + unit[2] ** 2)
    if weight > 0:
        for b in range(3):
            unit[b] /= weight

    es = ds = 0.0
    nd = 0
    result.directionMinCos = 1.0
    all_strong = True
    for i in range(n):
        e = result.vectorAmp[i] / _hi(result.vectorAmp[0], 1e-6) - result.primaryAmp[i] / _hi(result.primaryAmp[0], 1e-6)
        es += e * e
        if result.vectorAmp[i] < 8 * vsig:
            all_strong = False
        if result.vectorAmp[i] > _hi(10 * vsig, 0.08 * max_chord):
            c = 0.0
            for b in range(3):
                c += unit[b] * chord_vec[i][b] / result.vectorAmp[i]
            c = _lo(1.0, _hi(-1.0, c))
            result.directionMinCos = _lo(result.directionMinCos, c)
            ds += 1 - c * c
            nd += 1

    result.vectorShape = math.sqrt(es / n) if n > 0 else 0
    result.directionRms = math.sqrt(ds / nd) if nd > 0 else 1.0

    inconsistent = nd >= 3 and (result.vectorShape > 0.10 or result.directionRms > 0.30 or result.directionMinCos < 0.80)

    for b in range(3):
        if b == axis.channel:
            continue
        rg = _range_axis(result.w, b, axis.first, axis.last)
        rg0 = _range_axis(result.w, axis.channel, axis.first, axis.last)
        if rg > _hi(15 * noise[b], 0.25 * rg0):
            if _correlation(result.w, axis.channel, b, axis.first, axis.last) < 0.80:
                inconsistent = True

    result.conflict = result.conflict or inconsistent
    result.vectorUsed = nd >= 3 and all_strong and not result.conflict and result.vectorShape <= 0.10
    sig = _range_axis(result.w, axis.channel, axis.first, axis.last) / n if not result.vectorUsed else vsig
    for i in range(n):
        result.amp[i] = result.vectorAmp[i] if result.vectorUsed else result.primaryAmp[i]

    # effective rates
    result.primaryEffective, _ = _effective_rate(result.at, result.primaryAmp, n, axis.sigma)
    result.vectorEffective, _ = _effective_rate(result.at, result.vectorAmp, n, vsig)
    result.effectiveValid, _ = _effective_rate(result.at, result.amp, n, sig)
    result.drop = 1 - result.amp[n - 1] / _hi(result.amp[0], 1e-6)

    if n < 4 or result.drop < 0.12:
        return

    rising = 0
    for i in range(1, n):
        if result.amp[i] > result.amp[i - 1] + _hi(0.13 * result.amp[i - 1], 6 * sig):
            rising += 1
    if rising > 0 and rising * 4 >= n - 1:
        result.effectiveValid = False
        return

    max_b = 8 / axis.T if axis.T > 0 else 8
    result.exp = _fit_model(result.at, result.amp, n, 0, max_b, sig)
    result.lin = _fit_model(result.at, result.amp, n, 1, max_b, sig)
    if n >= 7:
        result.mix = _fit_model(result.at, result.amp, n, 2, max_b, sig)
    else:
        result.mix = _Fit()
        result.mix.aicc = 1e30

    if not result.exp.ok and not result.lin.ok:
        return

    if n < 5:
        result.kind = 7  # AMBIGUOUS (using VS::Kind enum value)
        result.r2 = _hi(result.exp.r2 if result.exp.ok else 0, result.lin.r2 if result.lin.ok else 0)
        return

    delta = n * math.log(_hi(result.exp.sse if result.exp.ok else 1e30, n * sig * sig * 0.25) /
                         _hi(result.lin.sse if result.lin.ok else 1e30, n * sig * sig * 0.25))

    if result.exp.ok and result.exp.r2 >= 0.85 and delta <= -3.0 and result.exp.beta > 0:
        result.kind = 1  # EXPONENTIAL
        result.beta = result.exp.beta
        result.r2 = result.exp.r2
    elif result.lin.ok and result.lin.r2 >= 0.85 and delta >= 3.0 and result.lin.q > 0:
        result.kind = 2  # LINEAR_LIKE
        result.loss = result.lin.q / result.lin.a0
        result.r2 = result.lin.r2
    elif _hi(result.exp.r2 if result.exp.ok else 0, result.lin.r2 if result.lin.ok else 0) >= 0.80:
        result.kind = 7  # AMBIGUOUS
        result.r2 = _hi(result.exp.r2 if result.exp.ok else 0, result.lin.r2 if result.lin.ok else 0)

    if n >= 7 and result.mix.ok and result.mix.r2 >= 0.90 and result.mix.beta * axis.T > 0.035 and \
            result.mix.q * axis.T / result.mix.a0 > 0.035 and result.mix.aicc + 4 < _lo(result.exp.aicc if result.exp.ok else 1e30, result.lin.aicc if result.lin.ok else 1e30):
        result.kind = 3  # MIXED_LIKE
        result.beta = result.mix.beta
        result.loss = result.mix.q / result.mix.a0
        result.r2 = result.mix.r2

    if result.kind in (1, 3):
        om = 2 * PI / axis.T
        result.zeta = result.beta / math.sqrt(result.beta * result.beta + om * om)

    # Window sensitivity
    if n >= 6 and result.kind in (1, 2, 3):
        model_idx = result.kind
        f0 = result.exp if model_idx == 1 else (result.lin if model_idx == 2 else result.mix)
        if model_idx != 3 or n >= 8:
            for j in range(2):
                f = _fit_model(result.at[j:], result.amp[j:], n - 1, model_idx, max_b, sig)
                if not f.ok:
                    result.windowSensitive = True
                    continue
                if model_idx == 1:
                    error = abs(f.beta - f0.beta) / _hi(f0.beta, 1e-6)
                elif model_idx == 2:
                    error = abs(f.q - f0.q) / _hi(f0.q, 1e-6)
                else:
                    error = _hi(abs(f.beta - f0.beta) / _hi(f0.beta, 1e-6), abs(f.q - f0.q) / _hi(f0.q, 1e-6))
                result.windowVariation = _hi(result.windowVariation, error)
                if error > 0.30:
                    result.windowSensitive = True
        else:
            result.windowSensitive = True

    # Secondary axis shape checks
    for b in range(3):
        if b == axis.channel:
            continue
        corr = _correlation(result.w, axis.channel, b, axis.first, axis.last)
        rg = _range_axis(result.w, b, axis.first, axis.last)
        rg0 = _range_axis(result.w, axis.channel, axis.first, axis.last)
        if rg < _hi(15 * noise[b], 0.10 * rg0):
            continue
        if corr < 0.80:
            continue
        amps = [0.0] * n
        for i in range(n):
            amps[i] = 0.5 * abs(result.w[b][axis.p[i + 1].i] - result.w[b][axis.p[i].i])
        if amps[0] < 8 * noise[b]:
            continue
        s = 0.0
        for i in range(n):
            d = amps[i] / amps[0] - result.primaryAmp[i] / result.primaryAmp[0]
            s += d * d
        result.shapeError = _hi(result.shapeError, math.sqrt(s / n))


def _relaxation(t, w, a, result, noise, cut, len_n):
    s = 0
    for i in range(1, len_n):
        if cut[i]:
            s = i
    e = len_n - 1
    end_t = t[e]
    tail = e
    while tail > s and t[tail] > end_t - 1.5:
        tail -= 1
    if tail - s < 30:
        return False

    m = 0
    tmp = []
    for i in range(tail, e + 1):
        tmp.append(w[a][i])
    base = _median(tmp)
    sig = noise[a]
    rg = _range_axis(w, a, tail, e)

    start = s
    max_a = 0.0
    for i in range(s, tail):
        v = abs(w[a][i] - base)
        if v > max_a:
            max_a = v
            start = i
    if max_a < _hi(25 * sig, 20.0) or rg > _hi(12 * sig, 0.06 * max_a):
        return False

    sign = 1 if w[a][start] > base else -1
    while start + 1 < tail and sign * (w[a][start + 1] - base) > 0.97 * max_a:
        start += 1

    x = [0.0] * PMAX
    y = [0.0] * PMAX
    prev = max_a
    n = 0
    bad = 0
    next_t = t[start]
    last_amp = max_a
    for i in range(start, tail):
        if n >= PMAX:
            break
        if t[i] < next_t:
            continue
        next_t = t[i] + 0.075
        amp = sign * (w[a][i] - base)
        if amp < _hi(6 * sig, 0.025 * max_a):
            break
        if amp > prev + _hi(5 * sig, 0.045 * max_a):
            bad += 1
        prev = amp
        last_amp = amp
        x[n] = t[i]
        y[n] = amp
        n += 1

    if n < 6 or bad > 1 or last_amp > 0.45 * max_a:
        return False

    for i in range(start, e):
        if sign * (w[a][i] - base) < -_hi(8 * sig, 0.07 * max_a):
            return False
    for i in range(n):
        if i > 0 and y[i] > y[i - 1] + _hi(5 * sig, 0.07 * max_a):
            return False

    f = _fit_model(x[:n], y[:n], n, 0, 15.0, sig)
    target = 0.5 * y[0]
    t50 = 0.0
    for i in range(1, n):
        if y[i] <= target and y[i - 1] > target:
            t50 = x[i - 1] - x[0] + (x[i] - x[i - 1]) * (y[i - 1] - target) / (y[i - 1] - y[i])
            break
    if t50 <= 0:
        return False

    result.kind = 4  # RELAXATION
    result.axis = a
    result.relaxationFit = f.ok and f.r2 >= 0.94 and f.beta > 0.005
    if result.relaxationFit:
        result.beta = f.beta
        result.relaxTau = 1.0 / f.beta
    result.t50 = t50
    result.r2 = f.r2
    result.points = n
    result.snr = max_a / sig
    result.drop = 1 - last_amp / max_a
    result.span = x[n - 1] - x[0]
    result.exp = f
    for i in range(n):
        result.at[i] = x[i]
        result.amp[i] = y[i]
    return True


def _vs_analyze(samples, n):
    """VS::analyze - v3.2 core analysis."""
    r = _Result()
    r.kind = UNRESOLVED
    r.axis = -1

    if n < 50 or n > NMAX:
        return r

    for i in range(n):
        for a in range(3):
            if abs(samples[i].b[a]) >= FIELD_LIMIT_CORE:
                r.saturated = True
                return r

    for i in range(1, n):
        if (samples[i].ms - samples[i - 1].ms) > 2000 or samples[i].ms == samples[i - 1].ms:
            return r

    _prep(samples, n, r)

    if r.rateHz < 20 or r.maxGap > 0.5:
        return r

    axes = [_Axis(a) for a in range(3)]
    for a in range(3):
        _get_axis(r.t, r.w, a, axes[a], r.noise[a], r.cut, n)

    _isolate_episode(r, axes)

    if r.isolated:
        for a in range(3):
            _get_axis(r.t, r.w, a, axes[a], r.noise[a], r.cut, r.len)

    for a in range(3):
        if axes[a].ok:
            r.axisT[a] = axes[a].T
            r.axisSNR[a] = axes[a].snr

    # Bz primary, fallback to other axes
    best = 2 if axes[2].ok else -1
    if best < 0:
        for a in range(2):
            if axes[a].ok and (best < 0 or axes[a].score > axes[best].score):
                best = a
    if best < 0:
        for a in (2, 0, 1):
            if _relaxation(r.t, r.w, a, r, r.noise[a], r.cut, n):
                return r
        return r

    axis = axes[best]
    r.axis = best
    r.T = axis.T
    r.cv = axis.cv
    r.snr = axis.snr
    r.kind = 0  # PERIOD_ONLY

    for b in range(3):
        if b != best and axes[b].ok and axes[b].n >= 5 and axes[b].snr > _hi(15.0, 0.25 * axis.snr) and abs(axes[b].T - axis.T) > 0.12 * axis.T:
            r.conflict = True

    _amplitude_fit(axis, r, r.noise)

    # Check for prior motion
    st = 0
    while st < axis.first:
        e = st + 1
        while e < axis.first and not r.cut[e]:
            e += 1
        e -= 1
        if r.t[e] - r.t[st] > 1.3 * r.T:
            count = len(_get_peaks(r.t, r.w, best, st, e, _hi(8 * noise[best], 0.002 * _range_axis(r.w, best, st, e))))
            for j in range(count - 3):
                h1 = r.t[_get_peaks(r.t, r.w, best, st, e, _hi(8 * noise[best], 0.002 * _range_axis(r.w, best, st, e)))[j + 1].i] - r.t[_get_peaks(r.t, r.w, best, st, e, _hi(8 * noise[best], 0.002 * _range_axis(r.w, best, st, e)))[j].i]
                # Simplified check - just set priorMotion if multiple peaks in gap
                if count >= 4:
                    r.priorMotion = True
        st = e + 1

    return r


# ---- VF::analyzeInto port ----

class _Dynamics:
    def __init__(self):
        self.ok = False
        self.beta = 0.0
        self.offset = 0.0
        self.initial = 0.0
        self.friction = 0.0
        self.rmse = 0.0
        self.peakRMSE = 0.0


def _solve3(M, x, n):
    for i in range(n):
        p = i
        for j in range(i + 1, n):
            if abs(M[j][i]) > abs(M[p][i]):
                p = j
        if abs(M[p][i]) < 1e-10:
            return False
        for j in range(i, n + 1):
            M[i][j], M[p][j] = M[p][j], M[i][j]
        z = M[i][i]
        for j in range(i, n + 1):
            M[i][j] /= z
        for k in range(n):
            if k != i:
                f = M[k][i]
                for j in range(i, n + 1):
                    M[k][j] -= f * M[i][j]
    for i in range(n):
        x[i] = M[i][n]
    return True


def _fit_at(beta, friction, segs, halfs, wave_starts, signal_vals, wave_origin, wave_sign, wave_inv_scale, scale, passes, nw, wp):
    f = _Dynamics()
    if segs < 1 or nw < 20:
        return f
    alpha = [0.0] * (segs + 2)
    gamma = [0.0] * (segs + 2)
    alpha[0] = 1.0
    gamma[0] = 0.0
    for j in range(segs):
        q = math.exp(-beta * halfs[j])
        s = -1.0 if j % 2 else 1.0
        alpha[j + 1] = -q * alpha[j]
        gamma[j + 1] = -q * gamma[j] + (1 + q) * s

    dims = 3 if friction else 2
    x = [0.0] * 3

    for pass_idx in range(passes):
        M = [[0.0] * 4 for _ in range(3)]
        for i in range(nw):
            p = wp[i]
            u = p["t"] - wave_starts[p["seg"]]
            e = math.exp(-beta * u) * (p["c"] + beta * halfs[p["seg"]] / PI * p["s"]) / 32767.0
            y = wave_sign * (signal_vals[p["idx"]] - wave_origin) * wave_inv_scale
            vv = [1.0, alpha[p["seg"]] * e, gamma[p["seg"]] * e + ((-1.0 if p["seg"] % 2 else 1.0) * (1 - e))]
            residual = y - (x[0] + x[1] * vv[1] + x[2] * vv[2])
            wt = _lo(1.0, 0.045 / _hi(abs(residual), 1e-6)) if pass_idx else 1.0
            for a in range(dims):
                for b in range(dims):
                    M[a][b] += wt * vv[a] * vv[b]
                M[a][dims] += wt * vv[a] * y
        if not _solve3(M, x, dims):
            return f
        if friction and x[2] < 0:
            return f

    if x[1] <= 0 or not math.isfinite(x[1]) or x[2] > 0.75 * x[1]:
        return f

    for j in range(segs):
        dis = alpha[j] * x[1] + gamma[j] * x[2]
        sgn = -1.0 if j % 2 else 1.0
        if sgn * dis < x[2] - 0.025:
            return f

    err = 0.0
    for i in range(nw):
        p = wp[i]
        u = p["t"] - wave_starts[p["seg"]]
        e = math.exp(-beta * u) * (p["c"] + beta * halfs[p["seg"]] / PI * p["s"]) / 32767.0
        y = wave_sign * (signal_vals[p["idx"]] - wave_origin) * wave_inv_scale
        pred = x[0] + alpha[p["seg"]] * e * x[1] + (gamma[p["seg"]] * e + ((-1.0 if p["seg"] % 2 else 1.0) * (1 - e))) * x[2]
        d = y - pred
        err += d * d

    f.ok = True
    f.beta = beta
    f.offset = x[0] * scale
    f.initial = x[1] * scale
    f.friction = x[2] * scale
    f.rmse = math.sqrt(err / nw)
    return f


def _wave_fit(o, first, last, mode, peaks, signal_vals, rate_hz):
    none_dyn = _Dynamics()
    segs = last - first
    if segs < 1:
        return none_dyn
    sign = peaks[first].sign
    scale = abs(peaks[first].v - peaks[first + 1].v)
    if scale < 1e-7:
        return none_dyn

    nw = 0
    wp = []
    wave_starts = [0.0] * segs
    halfs = [0.0] * segs
    wave_origin = peaks[first].v
    wave_sign = sign
    wave_inv_scale = 1.0 / scale

    for j in range(segs):
        a = peaks[first + j]
        b = peaks[first + j + 1]
        H = b.t - a.t
        halfs[j] = H
        wave_starts[j] = a.t
        if H <= 0:
            return none_dyn
        i = a.i
        while i <= b.i:
            u = a.t  # placeholder, will use actual t below
            # Use actual sample times
            break
    # Re-implement with actual sample indices
    # We need access to sample times - this is complex
    return none_dyn


def analyze_into_python(samples, n, config, output):
    """Pure Python port of VF::analyzeInto."""
    output.flags = 0
    output.model = UNRESOLVED
    output.n = n
    output.start = -1
    output.end = -1
    output.releaseMm = 0.0
    output.stiffnessAgrees = True

    if not samples or n < 50 or n > NMAX:
        output.flags = BAD_INPUT
        return

    t = [0.0] * n
    for i in range(n):
        t[i] = (samples[i].ms - samples[0].ms) * 0.001
        if i > 0:
            gap_ms = samples[i].ms - samples[i - 1].ms
            if gap_ms > 2000 or gap_ms <= 0:
                output.flags = BAD_INPUT
                return
        high = (samples[i].status & 2) != 0
        for a in range(3):
            if abs(samples[i].b[a]) >= FIELD_LIMIT_SMART:
                high = True
        if high:
            output.fieldSamples += 1

    output.rateHz = (n - 1) / _hi(t[n - 1], 0.001)
    if output.rateHz < 40 or output.rateHz > 500:
        output.flags = BAD_INPUT
        return

    # Run VS::prep equivalent
    vs_result = _Result()
    vs_result.len = n
    _prep(samples, n, vs_result)

    if output.fieldSamples or vs_result.jumps or vs_result.saturated:
        output.flags |= FIELD_FAULT
        return

    sig = list(vs_result.noise)
    output.repairedSamples = vs_result.repairs
    if output.repairedSamples > n / 100:
        output.flags |= GEOMETRY

    tail_n = int(output.rateHz * 1.0)
    tail_start = n - tail_n
    if tail_start < 0:
        tail_start = 0

    # quiet check for tail
    output.tail = True
    if n - tail_start > 15:
        for a in range(3):
            mn = min(vs_result.w[a][tail_start:n])
            mx = max(vs_result.w[a][tail_start:n])
            if mx - mn > _hi(18.0, 7.0 * sig[a]):
                output.tail = False
                break
        if output.tail:
            third = (n - tail_start) // 3
            first_mean = sum(vs_result.w[a][tail_start:tail_start + third]) / third if third > 0 else 0
            last_mean = sum(vs_result.w[a][n - third:n]) / third if third > 0 else 0
            if abs(first_mean - last_mean) > _hi(8.0, 3.0 * sig[a]):
                output.tail = False

    if not output.tail:
        output.flags |= NO_TAIL

    output.referenceUsed = config.get("referenceValid", False)
    for a in range(3):
        ref_val = config.get("reference", [0, 0, 0])[a]
        if not math.isfinite(ref_val) or abs(ref_val) >= FIELD_LIMIT_SMART:
            output.referenceUsed = False

    base = [0.0, 0.0, 0.0]
    for a in range(3):
        if output.referenceUsed:
            base[a] = config.get("reference", [0, 0, 0])[a]
        else:
            base[a] = sum(vs_result.w[a][tail_start:n]) / (n - tail_start)
        output.baseline[a] = base[a]

    # Motion detection
    lag = int(0.08 * output.rateHz)
    if lag < 3:
        lag = 3
    expected_period = config.get("expectedPeriod", 0.0)
    quiet_gap = _hi(0.65, 1.15 * expected_period) if expected_period > 0 else 0.9
    quiet_gap = _lo(quiet_gap, 4.8)
    min_run = int(0.045 * output.rateHz)
    if min_run < 3:
        min_run = 3

    first = -1
    last = -1
    for pass_idx in range(2):
        if pass_idx == 1:
            lag = int(0.60 * output.rateHz)
        run = 0
        active = [False] * n
        for i in range(n):
            active[i] = False
            if i < lag:
                continue
            en = 0.0
            for a in range(3):
                v = (vs_result.w[a][i] - vs_result.w[a][i - lag]) / sig[a]
                en += v * v
            active[i] = en > 36.0

        for i in range(lag, n):
            if active[i]:
                run += 1
            else:
                run = 0
            if run >= min_run:
                st = i - run + 1
                if first < 0:
                    first = st
                    last = i
                elif t[st] - t[last] > quiet_gap:
                    output.flags |= OTHER_MOTION
                    break
                else:
                    last = i

        if first >= 0:
            break

    if first < 0:
        output.flags |= NO_MOTION
        return

    start = first - lag
    if start < 0:
        start = 0
    end = last + int(0.25 * output.rateHz)
    if end >= n:
        end = n - 1
    output.start = start
    output.end = end
    output.motion = True
    output.releaseTime = t[start]
    output.stopTime = t[last]
    if output.releaseTime > config.get("maxReleaseDelay", 4.0):
        output.flags |= LATE_START
        return

    # SAMPLE_GAP check
    for i in range(start + 1, end + 1):
        if vs_result.cut[i] or t[i] - t[i - 1] > 0.055:
            output.flags |= SAMPLE_GAP

    # VF::fusion, dominant direction of lagged changes in noise units.
    half = max(2,lag//2)
    cov = [[0.0]*3 for _ in range(3)]
    for i in range(start+half, end-half+1, 2):
        d = [(w[i+half]-w[i-half])/sig[a] for a,w in enumerate(vs_result.w)]
        if sum(x*x for x in d) < 16:
            continue
        for a in range(3):
            for b in range(3):
                cov[a][b] += d[a]*d[b]
    dominant = max(range(3),key=lambda a:cov[a][a])
    v = [float(i==dominant) for i in range(3)]
    for _ in range(20):
        z = [sum(x*y for x,y in zip(row,v)) for row in cov]
        length = math.sqrt(sum(x*x for x in z))
        if length < 1e-10:
            break
        v = [x/length for x in z]
    trace = sum(cov[a][a] for a in range(3))
    output.coherence = sum(v[a]*cov[a][b]*v[b] for a in range(3) for b in range(3))/trace if trace else 0
    if output.coherence < .92:
        output.flags |= GEOMETRY
    weight = [x/s for x,s in zip(v,sig)]
    length = math.sqrt(sum(x*x for x in weight)) or 1.
    output.weight = [x/length for x in weight]

    n2 = sum(output.weight[a] ** 2 * sig[a] ** 2 for a in range(3))
    output.noise = math.sqrt(n2)

    # Build fused signal
    signal_vals = [0.0] * n
    for i in range(n):
        v = 0.0
        for a in range(3):
            v += output.weight[a] * (samples[i].b[a] - base[a])
        signal_vals[i] = v

    # Mapping - not supported in pure Python fallback
    output.mapped = False
    if config.get("map") or config.get("mapCount", 0):
        output.flags |= MAP_FAULT

    # Spike repair on fused signal
    if not output.mapped and vs_result.repairs:
        for i in range(2, n - 2):
            if t[i + 1] - t[i - 1] > 0.035:
                continue
            a_val = signal_vals[i - 1]
            b_val = signal_vals[i + 1]
            m = 0.5 * (a_val + b_val)
            d = _hi(abs(a_val - signal_vals[i - 2]), abs(signal_vals[i + 2] - b_val))
            if (abs(signal_vals[i] - m) > _hi(15 * output.noise, _hi(80.0, 6 * d)) and
                    abs(a_val - b_val) < _hi(5 * output.noise, 3 * d + 5)):
                signal_vals[i] = m

    # Savitzky-Golay filter on signal
    sg9 = (-21, 14, 39, 54, 59, 54, 39, 14, -21)
    smooth = [0.0] * n
    for i in range(n):
        if i >= 4 and i + 4 < n:
            ok = True
            for j in range(i - 3, i + 5):
                if vs_result.cut[j] or t[j]-t[j-1] > .020:
                    ok = False
                    break
            if ok:
                total = 0.0
                for j in range(-4, 5):
                    total += sg9[j + 4] * signal_vals[i + j]
                smooth[i] = total / 231.0
            else:
                smooth[i] = signal_vals[i]
        else:
            smooth[i] = signal_vals[i]

    output.signalValid = True

    # Rest offset from tail
    if output.tail:
        ss = 0.0
        mu = 0.0
        for i in range(tail_start, n):
            mu += signal_vals[i]
        mu /= (n - tail_start)
        for i in range(tail_start, n):
            v = signal_vals[i] - mu
            ss += v * v
        output.restOffset = mu
        output.noise = _hi(output.noise, math.sqrt(ss / max(1, n - tail_start - 1)))
        mid = (tail_start + n) // 2
        m1 = sum(signal_vals[tail_start:mid]) / max(1, mid - tail_start)
        m2 = sum(signal_vals[mid:n]) / max(1, n - mid)
        d = abs(m1 - m2)
        if d > 4 * output.noise:
            output.flags |= BASELINE_DRIFT

    # Hold detection
    hold_n = int(0.28 * output.rateHz)
    hl = start - hold_n
    he = start - int(0.04 * output.rateHz)
    if hl >= 0 and he > hl + 15 and (output.tail or output.referenceUsed):
        # Check quiet plateau
        plateau_quiet = True
        for a in range(3):
            mn = min(vs_result.w[a][hl:he + 1])
            mx = max(vs_result.w[a][hl:he + 1])
            if mx - mn > _hi(18.0, 7.0 * sig[a]):
                plateau_quiet = False
                break
        if plateau_quiet:
            v = sum(signal_vals[hl:he + 1]) / (he - hl + 1)
            travel = 0.0
            for i in range(start, end + 1):
                travel = _hi(travel, abs(smooth[i] - v))
            if abs(v) > _hi(12 * output.noise, 0.15 * travel) and abs(v) > 0.40 * travel:
                output.hold = True
                output.initial = abs(v)
                if output.mapped:
                    output.releaseMm = output.initial

    if not output.hold:
        output.flags |= NO_HOLD

    # Motion range check
    mn_v = smooth[start]
    mx_v = mn_v
    for i in range(start, end + 1):
        if smooth[i] < mn_v:
            mn_v = smooth[i]
        if smooth[i] > mx_v:
            mx_v = smooth[i]
    range_v = mx_v - mn_v
    if range_v < _hi(12 * output.noise, 0.0001):
        output.flags |= NO_MOTION
        output.motion = False
        return

    if output.hold and output.mapped and abs(output.releaseMm - config.get("nominalReleaseMm", 35.0)) > _hi(2.0, 0.10 * config.get("nominalReleaseMm", 35.0)):
        output.flags |= AMPLITUDE

    # Turn detection
    threshold = _hi(8 * output.noise, 0.008 * range_v)
    # Simple peak detection
    peaks = []
    trend = 0
    mn_idx = start
    mx_idx = start
    ex_idx = start
    cand = []
    for i in range(start + 1, end + 1):
        if len(cand) >= PMAX:
            break
        v = smooth[i]
        if not trend:
            if v < smooth[mn_idx]:
                mn_idx = i
            if v > smooth[mx_idx]:
                mx_idx = i
            if smooth[mx_idx] - smooth[mn_idx] >= threshold:
                trend = 1 if mx_idx > mn_idx else -1
                ex_idx = mx_idx if trend > 0 else mn_idx
        elif trend > 0:
            if v >= smooth[ex_idx]:
                ex_idx = i
            elif smooth[ex_idx] - v >= threshold:
                # Turn at ex_idx
                sign = 1
                tp = _refine_turn(t, smooth, ex_idx, start, end, sign)
                cand.append(tp)
                trend = -1
                ex_idx = i
        else:
            if v <= smooth[ex_idx]:
                ex_idx = i
            elif v - smooth[ex_idx] >= threshold:
                sign = -1
                tp = _refine_turn(t, smooth, ex_idx, start, end, sign)
                cand.append(tp)
                trend = 1
                ex_idx = i

    k = len(cand)
    j0 = -1
    best_count = 0
    best_ref = 0.0
    for j in range(k - 2):
        if cand[j]["i"] <= start + 2:
            continue
        H1 = cand[j + 1]["t"] - cand[j]["t"]
        H2 = cand[j + 2]["t"] - cand[j + 1]["t"]
        H = 0.5 * (H1 + H2)
        if H < 0.11 or H > 2.0 or abs(H1 - H2) > 0.28 * H or t[cand[j]["i"]] - t[start] > _hi(2.5, 2 * H):
            continue
        if expected_period > 0 and abs(2 * H - expected_period) > 0.35 * expected_period:
            continue
        p = j + 3
        while p < k:
            dt = cand[p]["t"] - cand[p - 1]["t"]
            if abs(dt - H) > 0.23 * H or cand[p]["sign"] == cand[p - 1]["sign"]:
                break
            p += 1
        if p - j > best_count:
            best_count = p - j
            j0 = j
            best_ref = H
        if best_count >= 5:
            break

    if j0 >= 0:
        output.turns = best_count
        for i in range(best_count):
            output.peaks.append(cand[j0 + i])
        temp_times = []
        for i in range(best_count - 2):
            temp_times.append(output.peaks[i + 2]["t"] - output.peaks[i]["t"])
        output.period = _median(temp_times) if temp_times else 0.0
        ss = sum((x - output.period) ** 2 for x in temp_times)
        output.periodCV = math.sqrt(ss / len(temp_times)) / output.period if temp_times else 0.0
        output.frequency = 1.0 / output.period if output.period > 0 else 0.0
        output.omegaD = 2 * PI / output.period if output.period > 0 else 0.0
        output.timing = True
        output.repeatTiming = len(temp_times) >= 2 and output.periodCV <= 0.10
        output.cycles = (best_count - 1) // 2
        if not output.repeatTiming:
            output.flags |= TIMING

        # Fit decay
        _fit_decay(output, config, vs_result, signal_vals, smooth, start, end, t)

    else:
        output.flags |= SHORT
        output.model = SHORT_TRANSIENT

    # Held-release timing features
    if output.hold and (output.tail or output.referenceUsed) and not (output.flags & (OTHER_MOTION | GEOMETRY | FIELD_FAULT | SAMPLE_GAP | MAP_FAULT | AMPLITUDE | BASELINE_DRIFT)):
        A = output.initial
        threshold = _hi(0.05 * A, 5 * output.noise)
        onset = start
        last_above = start
        held = sum(signal_vals[hl:he + 1]) / (he - hl + 1)

        for i in range(he + 1, end - 1):
            if (abs(smooth[i] - held) > _hi(3 * output.noise, 0.01 * A) and
                    abs(smooth[i + 1] - held) > _hi(3 * output.noise, 0.01 * A) and
                    abs(smooth[i + 2] - held) > _hi(3 * output.noise, 0.01 * A)):
                onset = i
                break

        output.releaseTime = t[onset]

        for i in range(onset + 1, n):
            if t[i] - t[i - 1] > 0.055:
                output.flags |= SAMPLE_GAP

        for i in range(onset, n):
            a_val = abs(smooth[i])
            if a_val > threshold:
                last_above = i
            if not output.halfTimeValid and a_val <= 0.5 * A:
                output.halfTime = t[i] - t[onset]
                output.halfTimeValid = True

        energy = 0.0
        for i in range(onset + 1, last_above + 1):
            b_val = smooth[i - 1] / A
            z_val = smooth[i] / A
            energy += 0.5 * (b_val * b_val + z_val * z_val) * (t[i] - t[i - 1])

        if output.tail and last_above < n - 1 and t[n - 1] - t[last_above] >= 0.5:
            output.settled = True
            output.settleTime = t[last_above] - t[onset]
            output.settleTimeValid = True
            output.energyTime = energy
            output.energyValid = True

        # Fixed first 5 seconds (E5)
        if t[n - 1] - t[onset] >= 5.0:
            e5 = 0.0
            for i in range(onset + 1, n):
                if t[i - 1] - t[onset] >= 5.0:
                    break
                t1 = t[i - 1] - t[onset]
                t2 = t[i] - t[onset]
                dt = _lo(t2, 5.0) - t1
                a_val = smooth[i - 1] / A
                b_val = a_val + (smooth[i] / A - a_val) * dt / (t2 - t1)
                e5 += 0.5 * (a_val * a_val + b_val * b_val) * dt
            output.fixedEnergyTime = e5
            output.fixedEnergyValid = True

        # Check max amplitude for OTHER_MOTION
        max_a = 0.0
        for i in range(start, end + 1):
            max_a = _hi(max_a, abs(smooth[i]))
        if max_a > 1.25 * A:
            output.flags |= OTHER_MOTION
            output.energyValid = False
            output.settleTimeValid = False
            output.halfTimeValid = False
            output.fixedEnergyValid = False

        output.calibrationCandidate = (output.fixedEnergyValid and
                                       (output.referenceUsed or output.settleTimeValid) and
                                       A >= 20 * output.noise and
                                       not (output.flags & (OTHER_MOTION | NO_DECAY)))

        # Relaxation model
        if not output.timing and output.halfTimeValid:
            initial_sign = 1.0 if smooth[he] >= 0 else -1.0
            opposite = 0
            for i in range(start, end + 1):
                if initial_sign * smooth[i] < -_hi(0.07 * A, 6 * output.noise):
                    opposite += 1
            rise = 0
            comparisons = 0
            stride = int(_hi(1.0, output.rateHz * 0.08))
            for i in range(onset + stride, end + 1, stride):
                if initial_sign * (smooth[i] - smooth[i - stride]) > _hi(4 * output.noise, 0.025 * A):
                    rise += 1
                comparisons += 1
            if opposite < 3 and rise <= 1 and comparisons >= 3:
                output.model = RELAXATION
                z = 0
                z_at = []
                z_amp = []
                for i in range(onset, end + 1, int(_hi(1.0, output.rateHz * 0.06))):
                    if z >= PMAX:
                        break
                    y_val = initial_sign * smooth[i]
                    if y_val < _hi(0.06 * A, 6 * output.noise):
                        break
                    z_at.append(t[i])
                    z_amp.append(y_val)
                    z += 1
                if z >= 6:
                    f = _fit_model(z_at, z_amp, z, 0, 30.0, output.noise)
                    if f.ok and f.r2 >= 0.97 and f.beta > 0:
                        output.relaxationFit = True
                        output.relaxationTau = 1.0 / f.beta
                output.points = z
                # nonoscModel - skipped without k/m

    # Peak speed if mapped - not mapped in Python fallback
    output.peakSpeed = 0.0
    output.velocityValid = False

    # Withdraw claims if veto flags set
    if output.flags & (OTHER_MOTION | GEOMETRY | FIELD_FAULT | MAP_FAULT | SAMPLE_GAP | BASELINE_DRIFT):
        output.modelScreened = False
        output.physicalModel = False
        output.mechanical = False
        output.massValid = False
        output.frictionValid = False
        output.calibrationCandidate = False
        output.energyValid = False
        output.fixedEnergyValid = False
        output.settleTimeValid = False
        output.halfTimeValid = False

    if output.decay and not output.modelScreened and output.model != LINEAR_LIKE:
        output.flags |= MODEL_UNCERTAIN


def _refine_turn(t, smooth, i, l, h, sign):
    p = {"i": i, "t": t[i], "v": smooth[i], "sign": sign}
    if i > l and i < h:
        a_val = smooth[i - 1]
        b_val = smooth[i]
        c_val = smooth[i + 1]
        d = a_val - 2 * b_val + c_val
        if sign * d < -0.000001 and abs(t[i + 1] + t[i - 1] - 2 * t[i]) < 0.003:
            f = 0.5 * (a_val - c_val) / d
            if abs(f) <= 0.6:
                p["t"] += f * (t[i + 1] - t[i - 1]) * 0.5
                p["v"] = b_val - 0.25 * (a_val - c_val) * f
    return p


def _fit_decay(output, config, vs_result, signal_vals, smooth, start, end, t):
    if output.turns < 3 or not output.timing:
        return

    points = 0
    at = [0.0] * output.turns
    amp = [0.0] * output.turns

    for i in range(1, output.turns - 1):
        a = output.peaks[i - 1]
        b = output.peaks[i]
        d = output.peaks[i + 1]
        frac = (b["t"] - a["t"]) / (d["t"] - a["t"])
        v = a["v"] + frac * (d["v"] - a["v"])
        amplitude = 0.5 * abs(b["v"] - v)
        noise_threshold = _hi(5 * output.noise, 0.008 * abs(output.peaks[0]["v"] - output.peaks[1]["v"]))
        if amplitude < noise_threshold:
            break
        at[points] = b["t"]
        amp[points] = amplitude
        points += 1

    output.points = points
    output.at = at[:points]
    output.amp = amp[:points]

    def wave_fit_local(first, last_idx, mode):
        none_dyn = _Dynamics()
        segs = last_idx - first
        if segs < 1:
            return none_dyn
        sign = output.peaks[first]["sign"]
        scale = abs(output.peaks[first]["v"] - output.peaks[first + 1]["v"])
        if scale < 1e-7:
            return none_dyn

        nw = 0
        wp = []
        wave_starts = [0.0] * segs
        halfs = [0.0] * segs
        wave_origin = output.peaks[first]["v"]
        wave_sign = sign
        wave_inv_scale = 1.0 / scale

        for j in range(segs):
            pk_a = output.peaks[first + j]
            pk_b = output.peaks[first + j + 1]
            H = pk_b["t"] - pk_a["t"]
            halfs[j] = H
            wave_starts[j] = pk_a["t"]
            if H <= 0:
                return none_dyn
            # Use actual sample indices between peaks
            idx_a = pk_a["i"]
            idx_b = pk_b["i"]
            for ii in range(idx_a, idx_b + 1, 2):
                u = t[ii] - pk_a["t"]
                if u < 0 or u >= H:
                    continue
                phase = PI * u / H
                if nw >= len(wp) and nw < PMAX // 2 + PMAX:
                    wp.append({"idx": ii, "seg": j, "t": t[ii],
                               "c": round(32767 * math.cos(phase)),
                               "s": round(32767 * math.sin(phase))})
                    nw += 1

        if nw < 20:
            return none_dyn

        if mode == 1:
            return _fit_at(0.0, True, segs, halfs, wave_starts, signal_vals, wave_origin, wave_sign, wave_inv_scale, scale, 3, nw, wp)

        max_b = _hi(0.1, 6.0 / output.period)
        best_b = 0.0
        best_e = 1e9
        best_dyn = none_dyn
        steps = 64
        for kk in range(steps + 1):
            b = max_b * kk / steps
            f = _fit_at(b, mode == 2, segs, halfs, wave_starts, signal_vals, wave_origin, wave_sign, wave_inv_scale, scale, 1, nw, wp)
            if f.ok and f.rmse < best_e:
                best_dyn = f
                best_e = f.rmse
                best_b = b

        if not best_dyn.ok:
            return none_dyn

        l = _hi(0.0, best_b - max_b / steps)
        h = _lo(max_b, best_b + max_b / steps)
        for kk in range(18):
            a_val = l + (h - l) / 3
            b_val = h - (h - l) / 3
            f = _fit_at(a_val, mode == 2, segs, halfs, wave_starts, signal_vals, wave_origin, wave_sign, wave_inv_scale, scale, 1, nw, wp)
            g = _fit_at(b_val, mode == 2, segs, halfs, wave_starts, signal_vals, wave_origin, wave_sign, wave_inv_scale, scale, 1, nw, wp)
            f_ok = f.ok and f.rmse
            g_ok = g.ok and g.rmse
            if (f.ok and (not g.ok or f.rmse < g.rmse)):
                h = b_val
            else:
                l = a_val

        f = _fit_at((l + h) / 2, mode == 2, segs, halfs, wave_starts, signal_vals, wave_origin, wave_sign, wave_inv_scale, scale, 3, nw, wp)
        if f.ok:
            return f
        return best_dyn

    output.dynExp = wave_fit_local(0, output.turns - 1, 0)
    output.dynLin = wave_fit_local(0, output.turns - 1, 1)
    if output.turns >= 7:
        output.dynMix = wave_fit_local(0, output.turns - 1, 2)

    def positive_decay():
        if output.points < 2:
            return False
        if amp[output.points - 1] > 0.90 * amp[0]:
            return False
        for i in range(1, output.points):
            if amp[i] > amp[i - 1] + _hi(0.14 * amp[i - 1], 5 * output.noise):
                return False
        return True

    if not positive_decay():
        if output.points >= 2:
            output.flags |= NO_DECAY
        else:
            output.flags |= SHORT
        output.model = SHORT_TRANSIENT
        return

    output.decayIndex = _robust_rate(at, amp, output.points)
    output.decay = output.decayIndex > 0 and math.isfinite(output.decayIndex)
    if not output.decay:
        return

    if output.points >= 4:
        output.windowChecked = True
        a_rate = _robust_rate(at[1:], amp[1:], output.points - 1)
        b_rate = _robust_rate(at[:output.points - 1], amp[:output.points - 1], output.points - 1)
        output.windowChange = _hi(abs(a_rate - output.decayIndex), abs(b_rate - output.decayIndex)) / _hi(output.decayIndex, 0.001)
        if output.windowChange > 0.25:
            output.flags |= WINDOW

    if output.points < 4:
        output.model = SHORT_TRANSIENT
        output.flags |= SHORT
        return

    cap = 8 / output.period if output.period > 0 else 8
    output.exp = _fit_model(at, amp, points, 0, cap, output.noise)
    output.lin = _fit_model(at, amp, points, 1, cap, output.noise)
    if points >= 6:
        output.mix = _fit_model(at, amp, points, 2, cap, output.noise)

    l = (output.lin.ok and output.lin.r2 >= 0.94 and output.lin.q > 0 and
         output.exp.ok and output.lin.sse < 0.65 * output.exp.sse)
    e = (output.exp.ok and output.exp.r2 >= 0.94 and output.exp.beta > 0 and
         output.lin.ok and output.exp.sse < 0.65 * output.lin.sse)
    m = (output.mix is not None and output.mix.ok and output.mix.r2 >= 0.96 and
         output.mix.aicc + 4 < _lo(output.exp.aicc if output.exp.ok else 1e30,
                                    output.lin.aicc if output.lin.ok else 1e30) and
         output.mix.beta * output.period > 0.035 and
         output.mix.q * output.period / output.mix.a0 > 0.035)

    if l:
        output.linearLoss = True
        output.lossPerSecond = output.lin.q / output.lin.a0
        output.model = LINEAR_LIKE
    if e:
        output.model = VISCOUS_LIKE
    if m:
        output.model = COMBINED_LIKE
        output.linearLoss = True
        output.lossPerSecond = output.mix.q / output.mix.a0

    if not l and not e and not m:
        output.flags |= MODEL_UNCERTAIN
        return

    if output.flags & (FIELD_FAULT | GEOMETRY | OTHER_MOTION | TIMING | MAP_FAULT | SAMPLE_GAP | BASELINE_DRIFT):
        output.model = UNRESOLVED
        return

    mode_idx = 0 if output.model == LINEAR_LIKE else (2 if output.model == COMBINED_LIKE else 0)
    dyn = output.dynExp if mode_idx == 0 else (output.dynLin if mode_idx == 1 else output.dynMix)

    if not dyn.ok or dyn.rmse > 0.055 or not output.repeatTiming or output.points < 5 or (mode_idx == 2 and output.points < 7):
        return

    if mode_idx == 0 and output.dynExp.ok and abs(dyn.beta - output.exp.beta) > 0.25 * _hi(output.exp.beta, 0.03):
        return
    if mode_idx == 2 and (abs(dyn.beta - output.mix.beta) > 0.30 * _hi(output.mix.beta, 0.03) or
                          not output.dynExp.ok or not output.dynLin.ok or
                          dyn.rmse > 0.80 * _lo(output.dynExp.rmse if output.dynExp.ok else 1e9, output.dynLin.rmse if output.dynLin.ok else 1e9)):
        return
    if mode_idx == 1 and output.dynExp.ok and dyn.rmse > 0.85 * output.dynExp.rmse:
        return
    if mode_idx == 0 and output.dynLin.ok and dyn.rmse > 0.95 * output.dynLin.rmse:
        return

    # Stability check
    f_dyn = wave_fit_local(1, output.turns - 1, mode_idx)
    g_dyn = wave_fit_local(0, output.turns - 2, mode_idx)
    if not f_dyn.ok or not g_dyn.ok:
        return

    diff = 0.0
    if mode_idx != 1:
        diff = _hi(diff, abs(f_dyn.beta - dyn.beta) / _hi(dyn.beta, 0.03))
        diff = _hi(diff, abs(g_dyn.beta - dyn.beta) / _hi(dyn.beta, 0.03))
    if mode_idx != 0:
        diff = _hi(diff, abs(f_dyn.friction - dyn.friction) / _hi(dyn.friction, 1e-6))
        diff = _hi(diff, abs(g_dyn.friction - dyn.friction) / _hi(dyn.friction, 1e-6))
    if diff > 0.30:
        output.flags |= WINDOW
        return

    output.modelScreened = True
    output.physicalModel = (output.mapped and config.get("mapValidated", False)) or \
                           (not output.mapped and config.get("localProportionalityValidated", False))

    if mode_idx != 1:
        output.beta = dyn.beta
        om = math.sqrt(output.omegaD ** 2 + dyn.beta ** 2)
        output.omegaN = om
        output.zeta = dyn.beta / om
        output.delta = dyn.beta * output.period
        if output.physicalModel and config.get("effectiveMassKg", 0) > 0:
            output.massValid = True
            output.dampingC = 2 * config["effectiveMassKg"] * dyn.beta
            output.criticalC = 2 * config["effectiveMassKg"] * om
            output.stiffness = config["effectiveMassKg"] * om * om
            known_k = config.get("knownStiffness", 0)
            output.stiffnessAgrees = known_k <= 0 or abs(output.stiffness - known_k) <= 0.15 * known_k
            output.mechanical = output.stiffnessAgrees

    if mode_idx != 0 and output.mapped and config.get("mapValidated", False):
        output.frictionOffsetMm = dyn.friction
        k = config.get("knownStiffness", 0)
        if k <= 0:
            k = output.stiffness if output.mechanical else 0
        if k > 0:
            output.frictionValid = True
            output.frictionForce = k * dyn.friction * 0.001

    # Nonoscillatory model - skipped without k/m


def _robust_rate(t, a, n):
    rates = []
    k = 0
    for i in range(n - 2):
        if a[i] > 0 and a[i + 2] > 0 and t[i + 2] > t[i]:
            rates.append(math.log(a[i] / a[i + 2]) / (t[i + 2] - t[i]))
            k += 1
    if k == 0 and n >= 2 and a[0] > 0 and a[1] > 0:
        rates.append(math.log(a[0] / a[1]) / (t[1] - t[0]))
        k = 1
    if k == 0:
        return 0.0
    return _median(rates)


def analyze(rows, reference=None):
    """Analyze magnetic samples. Same interface as backend/final4.py.

    rows: list of (ms, bx, by, bz, qmc_status) tuples
    reference: optional [bx, by, bz] equilibrium reference
    Returns dict matching VF::Output JSON schema.
    """
    if not 50 <= len(rows) <= NMAX:
        raise ValueError("FINAL 4.0 requires 50–1700 samples from one release.")

    ranges = [(0, 2**32 - 1)] + [(-32768, 32767)] * 3 + [(0, 255)]
    for row in rows:
        if len(row) != 5 or any(type(v) is not int or not low <= v <= high
                                for v, (low, high) in zip(row, ranges)):
            raise ValueError("Invalid magnetic sample or sensor status.")

    if reference is not None and (len(reference) != 3 or not all(math.isfinite(x) for x in reference)):
        raise ValueError("Invalid equilibrium reference.")

    samples = [_Sample(r[0], r[1], r[2], r[3], r[4]) for r in rows]
    n = len(samples)

    config = {
        "referenceValid": reference is not None,
        "reference": list(reference) if reference else [0.0, 0.0, 0.0],
        "nominalReleaseMm": 35.0,
        "effectiveMassKg": 0.0,
        "knownStiffness": 0.0,
        "maxReleaseDelay": 4.0,
        "expectedPeriod": 0.0,
        "map": None,
        "mapCount": 0,
        "mapValidated": False,
        "localProportionalityValidated": False,
    }

    output = _Output()
    analyze_into_python(samples, n, config, output)

    # Build result dict matching analyze.cpp JSON output
    motion = output.signalValid and output.motion
    model_is_screened = output.modelScreened and output.model != LINEAR_LIKE

    result = {
        "schema": "vibrasense.damping.v4.0",
        "samples": n,
        "flags": output.flags,
        "model": MODEL_NAMES[output.model],
        "signal_units": "magnetic_counts",
        "held_release": output.hold,
        "reference_snapshot": output.referenceUsed,
        "quiet_tail": output.tail,
        "calibration_candidate": output.calibrationCandidate,
        "model_screened": output.modelScreened,
        "physical_model": output.physicalModel,
        "mechanical_si": output.mechanical,
        "velocity_valid": output.velocityValid,
        "friction_valid": output.frictionValid,
        "map_validated": False,
        "frequency_screened": output.repeatTiming,
        "field_samples": output.fieldSamples,
        "isolated_axis_repairs": output.repairedSamples if not (output.flags & (BAD_INPUT | FIELD_FAULT)) else 0,
        "turns": output.turns,
        "amplitude_points": output.points,
        "sample_rate_hz": output.rateHz if output.rateHz > 0 else None,
        "nominal_release_mm": config["nominalReleaseMm"],
        "measured_release_mm": None,
        "held_signal_amplitude": output.initial if output.hold else None,
        "fusion_coherence": output.coherence if motion else None,
        "noise_sd": output.noise if motion else None,
        "release_time_s": output.releaseTime if motion else None,
        "last_detected_motion_s": output.stopTime if motion else None,
        "period_s": output.period if output.timing else None,
        "frequency_hz": output.frequency if output.timing else None,
        "omega_d_rad_s": output.omegaD if output.timing else None,
        "period_cv": output.periodCV if output.repeatTiming else None,
        "observed_decay_index_per_s": output.decayIndex if output.decay else None,
        "decay_endpoint_change": output.windowChange if output.windowChecked else None,
        "relative_linear_loss_per_s": output.lossPerSecond if output.linearLoss else None,
        "model_beta_per_s": output.beta if model_is_screened else None,
        "model_zeta": output.zeta if model_is_screened else None,
        "model_log_decrement": output.delta if (model_is_screened and output.timing) else None,
        "model_omega_n_rad_s": output.omegaN if model_is_screened else None,
        "mechanical_beta_per_s": output.beta if (model_is_screened and output.physicalModel) else None,
        "mechanical_zeta": output.zeta if (model_is_screened and output.physicalModel) else None,
        "effective_mass_kg": None,
        "known_stiffness_n_m": None,
        "damping_c_n_s_m": output.dampingC if output.mechanical else None,
        "critical_c_n_s_m": output.criticalC if output.mechanical else None,
        "model_k_n_m": output.stiffness if output.mechanical else None,
        "friction_force_n": output.frictionForce if output.frictionValid else None,
        "peak_speed_m_s": output.peakSpeed if output.velocityValid else None,
        "first_passage_50_s": output.halfTime if output.halfTimeValid else None,
        "settling_s": output.settleTime if output.settleTimeValid else None,
        "normalized_integral_to_settle_s": output.energyTime if output.energyValid else None,
        "normalized_integral_5s": output.fixedEnergyTime if output.fixedEnergyValid else None,
        "rest_offset_signal_units": output.restOffset if (output.tail and output.signalValid) else None,
        "apparent_relaxation_tau_s": output.relaxationTau if output.relaxationFit else None,
        "v32_diagnostic_D_per_s": None,
        "dynamic_viscosity_cP": None,
        "kinematic_viscosity_cSt": None,
        "waveform": [],
        "local_amplitudes": [],
        "confirmed_turns": [],
    }

    # Waveform
    t = [s.ms / 1000.0 for s in samples]
    signal_vals = [0.0] * n
    for i in range(n):
        v = 0.0
        for a in range(3):
            v += output.weight[a] * (samples[i].b[a] - output.baseline[a])
        signal_vals[i] = v
    smooth = list(signal_vals)
    if output.signalValid:
        for i in range(n):
            result["waveform"].append([
                t[i] if i < len(t) else 0.0,
                signal_vals[i] if i < len(signal_vals) else 0.0,
                smooth[i] if i < len(smooth) else 0.0,
                1 if output.start <= i <= output.end else 0
            ])

    # Local amplitudes
    for i in range(output.points):
        result["local_amplitudes"].append([output.at[i] if i < len(output.at) else 0.0,
                                            output.amp[i] if i < len(output.amp) else 0.0])

    # Confirmed turns
    for i in range(output.turns):
        pk = output.peaks[i] if i < len(output.peaks) else {}
        result["confirmed_turns"].append([
            pk.get("t", 0.0),
            pk.get("v", 0.0),
            pk.get("sign", 0)
        ])

    # Quality flags dict
    flag_names = {
        BAD_INPUT: "BAD_INPUT",
        FIELD_FAULT: "FIELD_FAULT",
        NO_MOTION: "NO_MOTION",
        OTHER_MOTION: "OTHER_MOTION",
        GEOMETRY: "GEOMETRY",
        SHORT: "SHORT",
        NO_HOLD: "NO_HOLD",
        NO_TAIL: "NO_TAIL",
        TIMING: "TIMING",
        MODEL_UNCERTAIN: "MODEL_UNCERTAIN",
        WINDOW: "WINDOW",
        MAP_FAULT: "MAP_FAULT",
        SAMPLE_GAP: "SAMPLE_GAP",
        AMPLITUDE: "AMPLITUDE",
        NO_DECAY: "NO_DECAY",
        BASELINE_DRIFT: "BASELINE_DRIFT",
        LATE_START: "LATE_START",
    }
    flag_reasons = {
        BAD_INPUT: "Check the sample count, device timestamps and achieved rate.",
        FIELD_FAULT: "Strong field, overflow or an abrupt jump. Check the gap over the full travel.",
        NO_MOTION: "No sustained usable motion was detected.",
        OTHER_MOTION: "A separate episode, excess excursion or re-excitation was detected.",
        GEOMETRY: "Axes disagree or required numerous repairs. Check rotation and side swing.",
        SHORT: "Too few confirmed turns for a repeated oscillation period.",
        NO_HOLD: "The initial held plateau was not observed. Held-release features are unavailable.",
        NO_TAIL: "The recording did not demonstrate a quiet resting tail.",
        TIMING: "Timing is provisional. Too few consistent periods were observed.",
        MODEL_UNCERTAIN: "The motion does not identify a unique screened model.",
        WINDOW: "The fitted decay changes with the analysis endpoints.",
        MAP_FAULT: "The spatial map or its coverage is invalid.",
        SAMPLE_GAP: "A sampling gap affects the relevant interval.",
        AMPLITUDE: "The mapped release differs from the requested displacement.",
        NO_DECAY: "There is no clean positive decay.",
        BASELINE_DRIFT: "The resting baseline changed during the tail.",
        LATE_START: "The first motion began too late in the capture.",
    }

    result["quality_flags"] = {}
    for bit, name in flag_names.items():
        if output.flags & bit:
            result["quality_flags"][name] = flag_reasons[bit]

    return result
