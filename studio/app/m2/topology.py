"""Read-only MathLab finite H0 comparison on the first eight seconds of RAW1."""
import numpy as np
from scipy.signal import savgol_filter


def _normalize(t, xyz, anchors):
    from engines.mathlab import methods

    y, qa, flags, orth, chord = methods.normalize_capture(
        t, xyz, np.zeros(len(t), dtype=bool), anchors)
    if flags != 'PASS':
        raise ValueError('MathLab input check failed. '+flags)
    return y, qa, orth, chord


def descriptor(t, xyz, anchors):
    """Reproduce the topology branch of MathLab features without running other families."""
    return _describe(*_normalize(t, xyz, anchors))


def _describe(y, qa, orth, chord):
    from engines.mathlab import methods

    z = y
    if np.isfinite(qa):
        z = methods.quadratic_inverse(y[None], np.array([qa]))[0]
    values = methods.peak_stats(savgol_filter(z, 5, 2), True)
    if not np.isfinite(values).all():
        raise ValueError('Nonfinite MathLab topology result.')
    f, loss, r2, turns = values[:4]
    return dict(grid_rows=len(y), grid_step_s=methods.DT, chord_counts=float(chord),
                transverse_rms=float(orth), curvature=float(qa) if np.isfinite(qa) else None,
                effective_curvature=float(np.clip(qa, -.45, .30)) if np.isfinite(qa) else None,
                frequency_hz=float(f) if f > 0 else None, turns=int(turns),
                # MathLab uses zero for both entries when no amplitude line can be fitted.
                magnetic_loss_per_s=float(loss) if loss or r2 else None,
                log_amplitude_r2=float(r2) if loss or r2 else None,
                largest_lifetimes=values[4:8].tolist(), persistence_sum=float(values[8]),
                persistence_count=int(values[9]))


def raw_wave(report, series):
    """Share verified release rows and the native grid before any topology correction."""
    source = report['source']
    result = dict(qualified=False)

    def skip(reason):
        return dict(result, unavailable=reason), None

    if (source['kind'] != 'RAW1' or not source.get('session_complete')
            or not (source.get('settings') or {}).get('configuration_matches')):
        return skip('A complete RAW1 recording with verified settings is required.')
    a = report['release_row']
    if a is None or report['selection'].get('refinement') != 'Damped sinusoid':
        return skip('MathLab comparison needs a resolved oscillatory release.')
    refs = report['references']
    history = {r['id']:r for r in source.get('reference_history', []) if r['status']=='estimated'}
    eq = history.get(source.get('equilibrium_id'))
    hold = history.get(source.get('hold_id'))
    if (not eq or not hold or hold.get('equilibrium_id') != eq['id']
            or not eq['used_stop'] <= hold['used_start'] < hold['used_stop'] <= a+1
            or report['representation'].get('reference_snr', 0) < 20):
        return skip('Check the equilibrium, matching initial hold and reference signal strength.')
    # No padding, extrapolation or re-use of a later quiet stretch. At 5 ms minimum
    # spacing, 1,601 rows suffice to bracket the final 8 s sample.
    us = series['tick_us'][a:a+1601]
    end = np.flatnonzero(us-us[0] >= 8_000_000)
    if not end.size:
        return skip('Need eight observed seconds from the selected release.')
    b = a+int(end[0])+1
    result.update(start=a, stop=b, equilibrium_id=eq['id'], hold_id=hold['id'],
                  opposite_id=source.get('opposite_id'))
    part = slice(a,b)
    dt = np.diff(series['tick_us'][part])
    if (not series['retained'][part].all() or np.ptp(series['segment'][part])
            or not np.isin(series['stage'][part], ['post_release','rest_candidate']).all()
            or dt.min()<5000 or dt.max()>15000 or not 80<=1e6/np.median(dt)<=120):
        return skip('Need one continuous 80–120 Hz release with no missing, repaired or static reference rows.')
    xyz = np.column_stack([series['clean_'+axis][part] for axis in 'xyz'])
    # The recording adapter supplies an opposite reference only for a matched stroke.
    anchors = [refs['equilibrium'],refs['hold']]
    if refs['opposite'] is not None:
        anchors.append(refs['opposite'])
    anchors = np.asarray(anchors, dtype=float)
    if np.max(abs(xyz))>=18000 or np.max(abs(anchors))>=18000:
        return skip('Outside the historical magnetic field range.')
    try:
        return result, _normalize((series['tick_us'][part]-us[0])/1e6, xyz, anchors)
    except (ValueError, ArithmeticError, ImportError, OSError, RuntimeError) as exc:
        return skip('MathLab input unavailable. '+str(exc))


def raw_comparison(report, series, prepared=None):
    info, wave = raw_wave(report, series) if prepared is None else prepared
    result = dict(info, method='MathLab finite H0')
    if wave is None:
        return result
    try:
        details = _describe(*wave)
    except (ValueError, ArithmeticError, ImportError, OSError, RuntimeError) as exc:
        return dict(result, unavailable='Topology unavailable. '+str(exc))
    return dict(result, **details)
