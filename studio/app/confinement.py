"""Vessel geometry over the verified signed trajectory. No measured-force correction."""
import math

import numpy as np

from . import geometry
from .preprocessing import PARAMETERS

VERSION = 'M8.5C-confinement-1'
TWIN_LIMIT = .48
M2_LIMIT = .02


def _positive(*values):
    return all(type(x) in (float, int) and math.isfinite(x) and x > 0 for x in values)


def _gap(value, delta, row=None):
    """Minimum signed gap and sensitivity to simultaneous endpoint shifts, in mm."""
    low, high = value-delta, value+delta
    status = 'positive' if low > 0 else 'conflict' if high <= 0 else 'ambiguous'
    return dict(min_mm=value, range_mm=[low, high], row=row, status=status)


def _ends(x, start, depth, fill, radius, u, travel_u):
    top = start + int(np.argmin(x[start:]))
    bottom = start + int(np.argmax(x[start:]))
    up, down = float(x[top]), float(x[bottom])
    # Depth is positive down. The surface distance uses immersion, the base also uses fill.
    return dict(start=start, stop=len(x), min_z_mm=up, max_z_mm=down,
                surface=_gap(depth+up-radius, 1.5*u+travel_u, top),
                bottom=_gap(fill-depth-down-radius, 2.5*u+travel_u, bottom))


def _tube_factor(ratio):
    """Forward kernel's sidewall polynomial inside the twin domain, without clamping."""
    return 1/(1-2.1044*ratio+2.0888*ratio**3-.948*ratio**5)


def _wall_check(out, flow, drag):
    """Separate geometry from the stronger evidence needed for a limiting model."""
    def skip(reason):
        return dict(status='withheld', reason=reason)

    if out['status'] != 'conditional':
        return skip('Resolve clearance and travel first.')
    lo, hi = out['ratio_range']
    if hi > TWIN_LIMIT:
        return skip('Diameter ratio exceeds the twin limit.' if lo > TWIN_LIMIT else
                    'Diameter sensitivity crosses the twin limit.')
    if (flow.get('status') != 'conditional' or drag.get('status') != 'conditional'
            or drag.get('stokes_screen') != 'below' or drag.get('low_re_screen') != 'below'
            or (drag.get('unsteady') or {}).get('status') != 'below' or not drag.get('benchmark')):
        return skip('Both local Stokes screens must pass over the full sensitivity range.')
    src, rig = drag['source'], out['setup']
    m, f = flow['motion'], flow['fluid']
    if (src['setup'] != rig['setup'] or f['setup'] != rig['setup'] or src['version'] != flow['version']
            or src['ruler_revision'] != out['revision'] or m['ruler_revision'] != out['revision']
            or m['diameter_mm'] != rig['sphere_diameter_mm'] or m['diameter_u_mm'] != rig['length_u_mm']
            or m['ruler_u_mm'] != out['ruler_u_mm'] or drag['reynolds_range'] != flow['reynolds_range']
            or any(src[k] != out['post_release'][k] or m[k] != src[k] for k in ('start', 'stop'))):
        return skip('Drag and clearance evidence differ in setup, motion or release.')
    return dict(status='conditional', factor=_tube_factor(out['ratio']),
                factor_range=[_tube_factor(lo), _tube_factor(hi)],
                reason='Long cylindrical tube model for a centered sphere in steady creeping flow. '
                       'Only a sensitivity comparison. Finite ends and lateral motion remain unresolved.')


def compare(report, series, source):
    out = dict(version=VERSION, qualified=False, status='withheld',
               limits=dict(twin_max=TWIN_LIMIT, m2_below=M2_LIMIT),
               applied_correction=None, end_correction=None,
               scope='Centered axial motion assumed. The ruler cannot measure sideways drift. '
                     'Bottom and free-surface gaps alone cannot determine end forces.')
    results = report['recovery']['results']
    rig, ruler = source.get('sphere_setup'), report.get('ruler')
    if (source.get('kind') != 'buffered' or source.get('origin') != 'physical'
            or not source.get('input_hashes_match') or not source.get('accepted')
            or results['recording']['status'] != 'complete' or not rig or not ruler
            or not ruler.get('inverse_reliable') or results['displacement']['value'] is None
            or 'displacement_mm' not in series):
        return dict(out, reason='Need a complete verified trial on a measured setup with a rechecked signed ruler.')
    if (not rig.get('setup') or rig['setup'] != ruler.get('setup') or not ruler.get('revision')
            or results['displacement'].get('revision') != ruler['revision']
            or rig.get('geometry_version') != geometry.VERSION or rig.get('coordinate') != geometry.AXIS
            or ruler.get('coordinate') != 'mm from equilibrium, positive down'):
        return dict(out, reason='Verify the setup, positive-down axis and ruler revision.')
    z, start = series['displacement_mm'], report['release_row']
    zero = (ruler.get('reference_errors_mm') or {}).get('eq')
    ru = ruler.get('uncertainty_mm')
    if (type(start) is not int or not 0 <= start < len(z) or report['references']['equilibrium'] is None
            or type(zero) not in (float, int) or not math.isfinite(zero) or not _positive(ru)):
        return dict(out, reason='Need a recorded release, measured equilibrium and ruler uncertainty.')
    dt = np.diff(series['tick_us'])
    # Preprocessing can label the final 50 original release rows as a candidate rest.
    # Include them in the extrema without treating them as a replacement equilibrium.
    stages = series['stage'][start:]
    if len(stages) >= 50 and np.all(stages[-50:] == 'rest_candidate'):
        stages = stages[:-50]
    if (len(z) != report['rows'] or not np.isfinite(z).all() or report['timing_breaks']
            or np.ptp(series['segment']) or not series['observed'].all() or not series['retained'].all()
            or not series['reliable'].all() or any(series['spike_axes']) or series['reconstructed'].any()
            or not len(stages) or not np.all(stages == 'post_release')
            or np.any(dt < PARAMETERS['min_tick_us']) or np.any(dt > PARAMETERS['max_tick_us'])):
        return dict(out, reason='Need continuous, original ruler samples without repairs or clock breaks.')

    d, v, depth, fill, u = (rig.get(k) for k in ('sphere_diameter_mm', 'vessel_mm', 'immersion_mm',
                                                'fill_mm', 'length_u_mm'))
    if (not _positive(d, v, depth, fill, u, rig.get('radius_m'), rig.get('vessel_radius_m'),
                      rig.get('fill_m'), rig.get('up_limit_mm'), rig.get('down_limit_mm'),
                      rig.get('radial_clearance_mm')) or not u < d < v or not u < depth < fill
            or not math.isclose(rig['radius_m'], d/2000) or not math.isclose(rig['vessel_radius_m'], v/2000)
            or not math.isclose(rig['fill_m'], fill/1000)):
        return dict(out, reason='Check the measured inside diameter, sphere, immersion, fill and travel limits.')

    x = z-zero
    travel_u = 2*ru  # One ruler shift each for the observed position and equilibrium.
    observed = _ends(x, 0, depth, fill, d/2, u, travel_u)
    post = _ends(x, start, depth, fill, d/2, u, travel_u)
    wall = _gap((v-d)/2, u)
    lo, hi = (d-u)/(v+u), (d+u)/(v-u)
    # Setup limits already include the apparatus length margin and attachment clearances.
    margin = min(rig['up_limit_mm']+observed['min_z_mm'], rig['down_limit_mm']-observed['max_z_mm'])
    gaps = (wall, observed['bottom'], observed['surface'])
    if margin+travel_u <= 0 or any(g['status']=='conflict' for g in gaps):
        status, reason = 'conflict', 'Measured travel conflicts with the setup or immersion. Check the mounting and liquid level.'
    elif margin-travel_u <= 0 or any(g['status']=='ambiguous' for g in gaps):
        status, reason = 'ambiguous', 'Sensitivity reaches a boundary. Verify free travel and immersion before interpretation.'
    else:
        status, reason = 'conditional', 'The sampled sphere trajectory stays inside the measured travel and liquid bounds.'
    out.update(status=status, reason=reason, setup=rig, revision=ruler['revision'], equilibrium_mm=zero,
               ruler_u_mm=ru, ratio=d/v, ratio_range=[lo, hi], wall=wall, observed=observed, post_release=post,
               travel_margin_mm=margin, travel_margin_range_mm=[margin-travel_u, margin+travel_u],
               m2_ratio_screen='below' if hi < M2_LIMIT else 'outside' if lo >= M2_LIMIT else 'ambiguous')
    try:
        out['tube'] = _wall_check(out, report['fluid_consistency'], report['sphere_drag'])
    except (KeyError, TypeError):
        out['tube'] = dict(status='withheld', reason='Incomplete matching fluid and drag evidence.')
    return out
