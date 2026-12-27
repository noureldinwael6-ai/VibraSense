"""Bounded, read-only choice of magnetic diagnostics for one preprocessing review."""
from copy import deepcopy

import numpy as np
from scipy.optimize import least_squares

from . import recovery
from .preprocessing import _runs

VERSION = 'M8.4C-1'
MAX_ROWS = 4096
LIMITS = dict(max_rows=MAX_ROWS, max_jitter=.05, max_clock_error_ticks=.25,
              max_disagreement=.10, min_samples_per_cycle=8, max_fit_steps=70,
              max_condition=1000., max_residual_correlation=.55, max_relative_se=.25)
MOTION = ('post_release', 'pre_release', 'unresolved')


def _candidate(method, reason, **info):
    return dict(method=method, status='skipped', reason=reason, **info)


def _range(s, mask, y):
    """One uninterrupted block, ranked by observed variation. Never pad or fill gaps."""
    cut = np.r_[True, np.diff(s['segment']) != 0]
    cut[1:] |= s['stage'][1:] != s['stage'][:-1]
    best, score = None, 0.
    for a, b in _runs(mask, cut):
        if b-a < 32:
            continue
        b = min(b, a+MAX_ROWS)
        power = np.var(y[a:b])*(b-a)
        if power > score:
            best, score = (a, b), power
    return best


def _clock(t):
    spacing = np.diff(t)
    step = (t[-1]-t[0])/(len(t)-1)
    jitter = float(np.max(abs(spacing/step-1)))
    error = float(np.max(abs(t/step-np.arange(len(t)))))
    return dict(mean_tick_s=step, max_tick_s=spacing.max(), jitter=jitter, clock_error_ticks=error,
                regular=jitter <= LIMITS['max_jitter'] and error <= LIMITS['max_clock_error_ticks'])


def _peak(y, dt):
    """Windowed peak with local interpolation. Check energy against all non-DC bins."""
    n = len(y)
    w = np.hanning(n)
    power = abs(np.fft.rfft(w*(y-np.average(y, weights=w))))**2
    i = int(np.argmax(power[1:]))+1
    if i < 3 or i >= len(power)-1 or power[i] <= 0:
        return None
    left, center, right = np.log(np.maximum(power[i-1:i+2], np.finfo(float).tiny))
    shift = .5*(left-right)/min(left-2*center+right, -1e-12)
    return (i+shift)/(dt*n), power[i-1:i+2].sum()/power[1:].sum()


def _spectrum(t, y, noise, clock):
    if not clock['regular']:
        return _candidate('Split spectrum', 'A uniform clock is required. Use observed turn times only.')
    if len(t) < 96 or np.std(y) < 2*noise:
        return _candidate('Split spectrum', 'Need 96 observed rows and variation above twice the noise.')
    peaks = [_peak(block, clock['mean_tick_s']) for block in [y, *np.array_split(y, 2)]]
    if any(p is None or p[1] < .45 for p in peaks):
        return _candidate('Split spectrum', 'No concentrated peak with three cycles in each half.')
    f, left, right = [p[0] for p in peaks]
    spread = max(abs(left-f), abs(right-f), abs(left-right))
    resolution = 1/(clock['mean_tick_s']*len(t))
    data = dict(half_peaks_hz=[left, right], frequency_hz=f, resolution_hz=resolution,
                sensitivity_hz=max(resolution/2, spread), min_power_fraction=min(p[1] for p in peaks))
    if spread > LIMITS['max_disagreement']*f:
        return _candidate('Split spectrum', 'The two halves disagree on frequency.', **data)
    if f*clock['max_tick_s'] > 1/LIMITS['min_samples_per_cycle']:
        return _candidate('Split spectrum', 'Fewer than eight samples per cycle.', **data)
    return dict(method='Split spectrum', status='supported',
                reason='Noisy or sparse turns. A concentrated peak repeats in both halves.', **data)


def _coordinate(report, s, eligible):
    """Use a curved magnetic coordinate only with a resolved bend and observed XYZ support."""
    rep = report['representation']
    curve = rep['quadratic']
    noise = report['recovery']['noise_sigma']
    y = s['signal']
    if not isinstance(curve, dict) or not eligible.any():
        return y, noise, _candidate('Three-reference path', str(curve) if isinstance(curve, str)
                                    else 'No motion rows to compare.')
    cov = report['noise']['covariance']
    linear, quad = curve['linear_counts'], curve['quadratic_counts']
    bend = abs(curve['projected_curvature'])
    size = np.sqrt(quad @ np.linalg.solve(cov, quad))
    coverage = np.isfinite(s['quadratic'][eligible]).mean()
    evidence = dict(coverage=coverage, bend_sigma=size)
    if size < 6 or (bend < .04 and rep['transverse_p95_sigma'] < 6):
        return y, noise, _candidate('Three-reference path', 'Curvature is small relative to noise or stroke.',
                                    **evidence)
    if coverage < .95:
        return y, noise, _candidate('Three-reference path', 'Too many observations outside the measured path.',
                                    **evidence)
    sigma = 1/((1-2*bend)*np.sqrt(linear @ np.linalg.solve(cov, linear)))
    return s['quadratic'], sigma, dict(method='Three-reference path', status='used', **evidence,
        reason='Opposite holds resolve curvature. At least 95% of motion rows match the XYZ path.')


def quick(report, s):
    """Choose local evidence without model optimization. Preserve the recovery report verbatim."""
    d = report['recovery']
    results = d['results']
    rep = report['representation']
    eligible = s['retained'] & np.isin(s['stage'], MOTION)
    y, noise, curve = _coordinate(report, s, eligible)
    curved = curve['status'] == 'used'
    coord = 'quadratic' if curved else rep['selected']
    off_axis = not curved and rep.get('transverse_p95_sigma', 0) > 6
    magnetic = results['mechanical_damping']
    out = dict(version=VERSION, qualified=False, mode='quick', coordinate=coord, limits=LIMITS,
               candidates=[curve], selected=None, regime='unresolved', refinement=None,
               calibration=dict(displacement=results['displacement']['status'],
                                mechanical_damping=magnetic['status'],
                                viscosity=results['dynamic_viscosity']['status'],
                                reason=results['displacement']['reason']))
    options = out['candidates']
    # Companion methods stay on their original calibration and sample evidence.
    for name, key in [('Signed ruler', 'displacement'), ('Ruler envelope', 'mechanical_damping'),
                      ('Empirical sample report', 'dynamic_viscosity')]:
        result = results[key]
        options.append(dict(method=name, status='skipped' if result['value'] is None else 'used',
                            reason=result['reason'], evidence=key))

    def finish(chosen, explanation, fit=None):
        if chosen is not None:
            chosen['status'] = 'selected'
            out['selected'] = chosen['method']
        out.update(reason=explanation, refinement=fit)
        if not fit:
            options.append(_candidate('Model fit', 'No single supported model for this stretch.'))
        return out

    eligible &= np.isfinite(y)
    if noise is None or not eligible.any():
        return finish(None, 'No retained magnetic motion rows. Review the gaps and references.')
    sections = d['sections']
    f0 = results['frequency']['value']
    if sections and results['period']['value'] is None:
        out['regime'] = 'conflicting'
        options.append(_candidate('Observed turns', 'Periods disagree. See individual stretches below.'))
        return finish(None, 'Incompatible local rhythms. Keep the separate estimates.')
    if curved:
        sections = recovery._sections(s, y, noise, eligible)
        # Direct-coordinate turn rows remain under recovery. Keep the alternative evidence separate.
        out['curve_sections'] = sections
    period, freq, loss = recovery._combine(sections)
    f = freq['value']
    turns = _candidate('Observed turns', freq['reason'])
    options.append(turns)
    if sections and period['value'] is None:
        out['regime'] = 'conflicting'
        return finish(None, 'Incompatible periods on the selected coordinate. Use local results only.')
    if f:
        # Select within one supported stretch and one continuous block for any refinement.
        support = np.zeros(len(y), dtype=bool)
        for g in sections:
            if g['frequency_hz']:
                support[g['start']:g['stop']] = True
        turns.update(status='supported', frequency_hz=f, sections=sum(bool(g['frequency_hz']) for g in sections),
                     evidence='selection.curve_sections' if curved else 'recovery.sections')
        if f0 and abs(f-f0) > LIMITS['max_disagreement']*f0:
            out['regime'] = 'conflicting'
            return finish(None, 'The curved and direct coordinates disagree. Keep their timings separate.')
    drop = results['magnetic_drop_time']
    use_drop = drop['value'] is not None and not f
    if use_drop:
        # A threshold in the original signed hold fraction has no equivalent on another coordinate.
        cross = dict(method='Observed drop', status='supported', start=drop['start'], stop=drop['stop'],
                     drop_s=drop['value'], reason=drop['reason'])
        options.append(cross)
        out.update(regime='nonoscillating', coordinate=rep['selected'])
        if curved:
            curve.update(status='comparison', reason='Keep the original hold fractions for drop timing.')
        a = drop['start']
        b = next((i['stop'] for i in report['intervals'] if i['start'] <= a < i['stop']), a)
        b = min(b, a+MAX_ROWS)
        if b >= max(a+40, drop['stop']+10) and not (curved or off_axis):
            out.update(start=a, stop=b, clock=_clock((s['tick_us'][a:b]-s['tick_us'][a])*1e-6),
                       noise_sigma=d['noise_sigma'])
            return finish(cross, 'A sustained return crosses both levels. Test a single relaxation only on the observed tail.',
                          'Exponential tail')
        return finish(cross, 'A sustained return supports direct drop timing. A single exponential is unconfirmed.')
    options.append(_candidate('Observed drop', drop['reason']))
    span = _range(s, eligible & support if f else eligible, y)
    if not span:
        return finish(turns if f else None, 'No continuous block of 32 varying observations for further comparison.')
    a, b = span
    if f and b-a < MAX_ROWS and np.std(y[a:b]) < 12*noise:
        # In noise, isolated runs of good turns may be too short for independent half spectra.
        # Use the enclosing continuous block only, retaining the same clock and motion stage.
        cut = np.r_[True, np.diff(s['segment']) != 0]
        cut[1:] |= s['stage'][1:] != s['stage'][:-1]
        left, right = next((i,j) for i,j in _runs(eligible, cut) if i <= a and j >= b)
        a = max(left, b-MAX_ROWS)
        b = min(right, a+MAX_ROWS)
    t = (s['tick_us'][a:b]-s['tick_us'][a])*1e-6
    clock = _clock(t)
    signal = y[a:b]
    snr = float(np.std(signal)/noise)
    out.update(start=a, stop=b, clock=clock, rms_snr=snr, noise_sigma=noise)
    distorted = False
    if f:
        local = [g for g in sections if g['frequency_hz'] and g['start'] < b and g['stop'] > a]
        spread = max(abs(1/p-f) for g in local for p in g['period_range_s'])
        turns['sensitivity_hz'] = max(spread, clock['max_tick_s']*f*f)
        turns['envelope_per_s'] = loss['value']
        turns['max_shape_rms'] = max(g['max_shape_rms'] for g in local)
        distorted = snr >= 12 and turns['max_shape_rms'] > .08
    noisy = snr < 12 or (f and turns['sensitivity_hz'] > .06*f)
    chosen = turns if f else None
    if not f or noisy or distorted:
        spectrum = _spectrum(t, signal, noise, clock)
        options.append(spectrum)
        if spectrum['status'] == 'supported':
            if any(base and abs(spectrum['frequency_hz']-base) > LIMITS['max_disagreement']*base
                   for base in (f, f0)):
                out['regime'] = 'conflicting'
                return finish(None, 'The spectrum and turn timing disagree. Neither is selected.')
            if not f or noisy:
                chosen = spectrum
            else:
                spectrum['reason'] = 'Independent spectral timing agrees despite atypical swing shape.'
    else:
        options.append(_candidate('Split spectrum', 'Stable observed turns already resolve timing.'))
    if not chosen:
        return finish(None, 'No repeatable frequency or referenced fall. Inspect local evidence below.')
    if chosen is not turns and not f and snr >= 12:
        distorted = True
    f = chosen['frequency_hz']
    out['regime'] = ('nonlinear' if curved else 'off-axis' if off_axis else
                     'complex waveform' if distorted else 'noisy' if noisy else 'oscillating')
    if off_axis:
        return finish(chosen, 'Large transverse residuals. Keep projected timing only. Check the reference geometry.')
    if f*clock['max_tick_s'] > 1/LIMITS['min_samples_per_cycle'] or f*t[-1] < 3 or snr < 2:
        return finish(chosen, 'Local timing only. Need three well-sampled cycles above noise for a model fit.')
    if chosen['sensitivity_hz'] > LIMITS['max_disagreement']*f:
        return finish(chosen, 'Local timing varies too much to seed one model.')
    reason = ('Use the curved magnetic path for timing. ' if curved else '')+chosen['reason']
    if distorted:
        reason += ' Waveform shape is atypical. Check the model residuals before interpreting loss.'
    return finish(chosen, reason, 'Damped sinusoid')


def _fit(t, y, sigma, model, quick_choice):
    """One bounded robust fit. Diagnostics are conditional on the proposed waveform."""
    candidate = dict(method=model, status='rejected', converged=False)
    duration = t[-1]
    span = np.ptp(y)
    if len(y) < 32 or span <= 4*sigma:
        candidate['reason'] = 'Insufficient resolved variation.'
        return candidate
    y = y/span
    sigma = sigma/span
    oscillating = model == 'Damped sinusoid'
    if oscillating:
        f = quick_choice['frequency_hz']
        angle = 2*np.pi*t
        start_rate = quick_choice.get('envelope_per_s') or .5/duration
        amp = np.column_stack([np.cos(angle*f), np.sin(angle*f), np.ones(len(t))])
        c, s, offset = np.linalg.lstsq(amp, y, rcond=None)[0]
        # An optional historical start changes just x0. Projection, bounds and checks use local timing.
        initial = [c, s, offset, quick_choice.get('initial_frequency_hz', f), start_rate]
        bounds = ([-np.inf]*3+[.8*f, 0.], [np.inf]*3+[1.2*f, 20./duration])

        def residual(x):
            c, s, offset, freq, rate = x
            return offset+np.exp(-rate*t)*(c*np.cos(angle*freq)+s*np.sin(angle*freq))-y
    else:
        # Known equilibrium and signed hold. Start at the first sustained 80% crossing.
        initial = [y[0], np.log(2)/quick_choice['drop_s']]
        bounds = ([0., 0.], [np.inf, 20./duration])

        def residual(x):
            return x[0]*np.exp(-x[1]*t)-y

    solution = least_squares(residual, np.clip(initial, *bounds), bounds=bounds, loss='soft_l1',
                             f_scale=max(.005, sigma), max_nfev=LIMITS['max_fit_steps'], x_scale='jac')
    candidate.update(converged=bool(solution.success), evaluations=solution.nfev)
    if not solution.success:
        candidate['reason'] = 'The solver did not converge.'
        return candidate
    err = solution.fun
    rms = np.sqrt(np.mean(err**2))
    corr = 0. if rms < .25*sigma else float(err[1:] @ err[:-1]/(err @ err))
    jac = solution.jac
    scales = np.linalg.norm(jac, axis=0)
    normalized = jac/np.where(scales > 0, scales, 1)
    condition = np.linalg.cond(normalized)
    candidate.update(residual_fraction=rms, residual_lag1=corr,
                     condition=condition if np.isfinite(condition) else None)
    if np.any(solution.active_mask) or not np.isfinite(condition) or condition > LIMITS['max_condition']:
        candidate['reason'] = 'Boundary solution or poorly identifiable parameters.'
        return candidate
    # Local linearization with a noise floor. This is a sensitivity check, not a coverage guarantee.
    scale = max(sigma, np.linalg.norm(err)/np.sqrt(len(t)-len(initial)))
    se = scale*np.sqrt(np.diag(np.linalg.inv(normalized.T @ normalized)))/scales
    rate = solution.x[-1]
    candidate.update(rate_per_s=rate, rate_se=se[-1])
    if oscillating:
        candidate.update(frequency_hz=solution.x[-2], frequency_se_hz=se[-2])
    if not np.isfinite(se).all() or rate*duration < .15 or se[-1] > LIMITS['max_relative_se']*rate:
        candidate['reason'] = 'Observed decay is too small or its estimated uncertainty is too large.'
    elif rms > min(.18, max(.025, 2*sigma)) or abs(corr) > LIMITS['max_residual_correlation']:
        candidate['reason'] = 'Large or structured residuals contradict the proposed waveform.'
    elif oscillating and se[-2] > .03*f:
        candidate['reason'] = 'Frequency uncertainty is too large.'
    elif oscillating and abs(solution.x[-2]-f) > LIMITS['max_disagreement']*f:
        candidate['reason'] = 'Fitted frequency disagrees with quick timing.'
    elif oscillating and quick_choice.get('envelope_per_s') and abs(rate/quick_choice['envelope_per_s']-1) > .30:
        candidate['reason'] = 'Fitted loss disagrees with the observed envelope.'
    elif not oscillating and abs(np.log(2)/rate/quick_choice['drop_s']-1) > .20:
        candidate['reason'] = 'Fitted half-life disagrees with the observed drop.'
    else:
        candidate.update(status='selected', reason='Converged with resolved parameters, small residuals and agreement with quick timing.')
    return candidate


def refine(report, s, *, initial_frequency_hz=None):
    """Keep comparisons even when the model fails. Never promote a fit to a physical result."""
    out = deepcopy(report['selection'])
    model = out['refinement']
    if not model or out['mode'] != 'quick':
        raise ValueError('This review has no eligible refinement.')
    a, b = out['start'], out['stop']
    t = (s['tick_us'][a:b]-s['tick_us'][a])*1e-6
    y = s['quadratic' if out['coordinate'] == 'quadratic' else 'signal'][a:b]
    if model == 'Exponential tail':
        y = y*report['references']['sign']
    chosen = next(c for c in out['candidates'] if c['status'] == 'selected')
    timing = next(c for c in out['candidates'] if c['method'] == 'Observed turns')
    # The independent envelope remains a cross-check even if spectral timing was preferred.
    seed = dict(chosen, envelope_per_s=timing.get('envelope_per_s'))
    if initial_frequency_hz is not None:
        if (model != 'Damped sinusoid' or not np.isfinite(initial_frequency_hz)
                or abs(initial_frequency_hz-chosen['frequency_hz']) > LIMITS['max_disagreement']*chosen['frequency_hz']):
            raise ValueError('Initial frequency is outside the local timing screen.')
        seed['initial_frequency_hz'] = initial_frequency_hz
    try:
        candidate = _fit(t, y, out['noise_sigma'], model, seed)
    except (ValueError, FloatingPointError, np.linalg.LinAlgError):
        candidate = dict(method=model, status='rejected', reason='The numerical fit was unstable.')
    out['candidates'].append(candidate)
    out.update(mode='advanced', quick_method=chosen['method'])
    if candidate['status'] == 'selected':
        chosen['status'] = 'supported'
        out.update(selected=model, reason=candidate['reason'])
    else:
        out['reason'] = candidate['reason']+' Retained the quick result.'
    return out
