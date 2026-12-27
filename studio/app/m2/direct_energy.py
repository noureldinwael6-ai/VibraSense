"""Read-only magnetic inputs for M2 Direct energy. RAW1 cannot establish mechanical energy."""
import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import savgol_filter


def magnetic_grid(t, xyz, equilibrium, hold):
    """The profile-independent part of MathLab direct.extract, before its inverse polynomial."""
    from engines.mathlab import direct

    if t[0] != 0 or t[-1] < direct.T[-1] or np.any(np.diff(t) <= 0):
        raise ValueError('The direct grid requires eight observed seconds without extrapolation.')
    axis = hold - equilibrium
    projection = (xyz-equilibrium) @ axis / (axis @ axis)
    residual = projection - savgol_filter(projection, 9, 2)
    jump = float(np.max(abs(residual[8:-8])))
    grid = np.interp(direct.T, t, median_filter(projection, 3))
    if not np.isfinite(grid).all() or not np.isfinite(jump):
        raise ValueError('Nonfinite Direct energy input.')
    return grid, jump


def _matched(eq, hold, opposite):
    if not opposite or {hold.get('role'), opposite.get('role')} != {'positive','negative'}:
        return False
    a, b = opposite['used_start'], opposite['used_stop']
    return (opposite.get('equilibrium_id') == eq['id']
            and opposite.get('distance_mm') == hold.get('distance_mm')
            and 0 <= a < b <= hold['used_start']
            and (b <= eq['used_start'] or a >= eq['used_stop']))


def raw_comparison(report, series, prepared):
    """Inspect original XYZ on the verified release interval, never the 20 Hz topology grid."""
    info, wave = prepared
    issues = []
    result = dict(info, method='MathLab Direct energy', qualified=False, withhold=True,
                  weight=0, candidate_cP=None, input_issues=issues, missing_evidence=[
                      'RAW1 has no paired before and after probe temperatures.',
                      'This review has no independent calibration for the measured setup, orientation and magnetic response.'])
    if wave is None:
        return result

    source = report['source']
    sample = source.get('sample_input') or {}
    rho = sample.get('density')
    if sample.get('kind') not in ('known','blind','unknown'):
        issues.append('Choose a liquid sample before recording. Dry controls cannot support a liquid inverse.')
    elif (sample.get('density_source') != 'independent entry' or sample.get('density_unit') != 'kg/m³'
          or type(rho) not in (int, float) or not 700 <= rho <= 1600):
        issues.append('Supply an independent density from 700 to 1,600 kg/m³ at recording time.')
    else:
        result['density_kg_m3'] = rho

    history = {r['id']:r for r in source['reference_history'] if r['status']=='estimated'}
    eq, hold = history[info['equilibrium_id']], history[info['hold_id']]
    mm = hold.get('distance_mm')
    valid_stroke = type(mm) in (int, float) and 3 <= mm <= 45
    if valid_stroke:
        result.update(stroke_mm=mm, stroke_m=mm/1000)
    else:
        issues.append('Measure the initial hold distance from 3 to 45 mm.')

    refs = report['references']
    a, b = info['start'], info['stop']
    ticks = series['tick_us'][a:b]
    xyz = np.column_stack([series['clean_'+axis][a:b] for axis in 'xyz'])
    try:
        from engines.mathlab import direct
        grid, jump = magnetic_grid((ticks-ticks[0])/1e6, xyz, refs['equilibrium'], refs['hold'])
    except (ArithmeticError, ImportError, OSError, RuntimeError, ValueError) as exc:
        return dict(result, unavailable='Direct energy input unavailable. '+str(exc))
    tail = grid[-50:]
    result.update(grid_rows=len(grid), grid_step_s=direct.DT, jump=jump,
                  tail_median=float(np.median(tail)), tail_sd=float(np.std(tail)))
    if jump > .032:
        issues.append('A step or spike exceeds 3.2% of the initial hold.')
    if abs(result['tail_median']) > .065 and result['tail_sd'] < .01:
        issues.append('The tail is offset or relaxing slowly. Check equilibrium and recording duration.')

    if (not valid_stroke or refs['opposite'] is None
            or not _matched(eq, hold, history.get(info['opposite_id']))):
        issues.append('Record a separate hold on the opposite side at the same measured distance and equilibrium.')
        return result

    # Use the measured coefficient before any clipping. A calibrated cubic term
    # is needed for the remaining monotonicity and residual checks.
    alpha = float(wave[1])
    result['alpha'] = alpha
    if not -.45 <= alpha <= .30:
        issues.append('Measured curvature is outside the Direct energy limits of −0.45 to 0.30.')
        return result
    excursion = float(np.max(abs(grid-np.clip(grid, 2*alpha-1, 1))))
    # Preflight uses RAW1 reference scatter. M2 still needs its own buffered hold and noise checks.
    limit = min(.01, 4/report['representation']['reference_snr'])
    result.update(endpoint_excursion=excursion, raw_bracket_limit=float(limit))
    if excursion > limit:
        issues.append('The waveform extends beyond the measured hold bracket. Check both reference distances.')
    return result
