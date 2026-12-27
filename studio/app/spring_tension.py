"""Linear tension-spring diagnostic over a verified signed release. No force measurement."""
import math

import numpy as np

VERSION = 'M8.5C-spring-1'


def calibration(rig, setup):
    """Retain compact evidence from the content-verified M3 setup, without copying load rows."""
    try:
        branches = {}
        for direction in ('loading', 'unloading'):
            fit = rig['fits'][direction]
            points = [float(r['extension_mm']) for r in rig['loads'] if r['direction'] == direction]
            if (len(set(points)) < 3 or not all(0 <= x <= 500 for x in points)
                    or not .1 < fit['k'] < 100 or not .95 <= fit['r2'] <= 1
                    or not 0 <= fit['se'] < math.inf or not math.isfinite(fit['intercept_N'])):
                return None
            branches[direction] = dict(fit, count=len(points), extension_mm=[min(points), max(points)])
        a, b = branches.values()
        k = (a['k']+b['k'])/2
        ku = math.hypot((a['k']-b['k'])/2, max(a['se'], b['se']))
        if not math.isclose(k, rig['k_Nm']) or not math.isclose(ku, rig['k_u_Nm']):
            return None
        return dict(setup=setup, spring=rig['spring'], k_Nm=k, k_u_Nm=ku, branches=branches,
                    common_mm=[max(a['extension_mm'][0], b['extension_mm'][0]),
                               min(a['extension_mm'][1], b['extension_mm'][1])])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _sum(a, b):
    # A zero at the slack boundary must not become positive through subtraction roundoff.
    return np.where(abs(a+b) <= 4*np.spacing(np.maximum(abs(a), abs(b))), 0., a+b)


def columns(model, series):
    """Signed continuation of Hooke's law. A negative demand cannot represent tension."""
    if 'static_extension_mm' not in model:
        return {}
    x = series['displacement_mm'] - model['equilibrium_mm']
    dx = 2*model['ruler_u_mm']
    f, k = model['static_load_N'], model['stiffness_N_m']
    e = model['static_extension_mm']
    k0, k1 = k['range']
    # The same k occurs in both the static extension and T = k(e0 + x).
    # Evaluate T = F0 + kx directly. The extreme k depends on the sign of x.
    lower = np.minimum(k0*(x-dx), k1*(x-dx))/1000
    upper = np.maximum(k0*(x+dx), k1*(x+dx))/1000
    return dict(spring_extension_mm=_sum(e['value'], x),
                spring_extension_low_mm=_sum(e['range'][0], x-dx),
                spring_extension_high_mm=_sum(e['range'][1], x+dx),
                spring_demand_N=_sum(f['value'], k['value']*x/1000),
                spring_demand_low_N=_sum(f['range'][0], lower),
                spring_demand_high_N=_sum(f['range'][1], upper))


def _window(data, travel, span):
    start, stop = travel['start'], travel['stop']
    def point(row, z):
        def quantity(name, unit):
            return dict(value=float(data[name+'_'+unit][row]),
                        range=[float(data[name+'_'+edge+'_'+unit][row]) for edge in ('low','high')])
        return dict(row=row, displacement_mm=z, extension_mm=quantity('spring_extension','mm'),
                    demand_N=quantity('spring_demand','N'))

    low = data['spring_demand_low_N'][start:stop]
    high = data['spring_demand_high_N'][start:stop]
    conflict = int(np.count_nonzero(high <= 0))
    ambiguous = int(np.count_nonzero((low <= 0) & (high > 0)))
    outside = ((data['spring_extension_low_mm'][start:stop] < span[0]) |
               (data['spring_extension_high_mm'][start:stop] > span[1]))
    return dict(start=start, stop=stop, conflict_rows=conflict, ambiguous_rows=ambiguous,
                outside_span_rows=int(np.count_nonzero(outside)),
                status='conflict' if conflict else 'ambiguous' if ambiguous else 'conditional',
                minimum=point(travel['surface']['row'], travel['min_z_mm']),
                maximum=point(travel['bottom']['row'], travel['max_z_mm']))


def compare(report, series, source):
    out = dict(version=VERSION, qualified=False, status='withheld',
               scope='Zero preload and constant stiffness assumed. The extension is relative to the modeled '
                     'unloaded spring. The ruler measures motion from equilibrium. No tension was measured.')
    vessel, balance = report['confinement'], report['buoyancy']
    if vessel.get('status') != 'conditional':
        return dict(out, reason='Need verified signed travel and immersion. '+vessel.get('reason',''))
    if balance.get('status') != 'conditional':
        return dict(out, reason='Need a resolved positive static load. '+balance.get('reason',''))
    evidence = source.get('spring_calibration')
    if not evidence:
        return dict(out, reason='Verify the loading and unloading measurements in Calibration hub.')
    try:
        osc = source['oscillator_setup']
        sample = balance['sample']
        ruler = report['ruler']
        setup = osc['setup']
        if (not setup or any(s['setup'] != setup for s in (evidence, sample, vessel['setup'], ruler))
                or sample != source['density_input'] or sample['trial'] != source['name']
                or sample['revision'] != ruler['revision'] or vessel['revision'] != ruler['revision']
                or vessel['equilibrium_mm'] != ruler['reference_errors_mm']['eq']
                or vessel['ruler_u_mm'] != ruler['uncertainty_mm']
                or vessel['post_release']['start'] != report['release_row']
                or vessel['observed']['stop'] != len(series['displacement_mm'])):
            return dict(out, reason='Spring, static load and signed motion must come from the same setup and release.')
        k, ku = osc['k_Nm'], osc['k_u_Nm']
        f = balance['static']['downward_load_N']
        lo, hi = f['range']
        if (not all(type(v) in (int,float) and math.isfinite(v) for v in (k,ku,lo,hi,f['value']))
                or not math.isclose(k, evidence['k_Nm']) or not math.isclose(ku, evidence['k_u_Nm'])
                or not k > ku >= 0 or not 0 < lo <= f['value'] <= hi):
            return dict(out, reason='Need positive load and stiffness throughout their sensitivity ranges.')
        extension = dict(value=1000*f['value']/k, range=[1000*lo/(k+ku), 1000*hi/(k-ku)])
        span = evidence['common_mm']
        if not span[0] < span[1]:
            return dict(out, reason='Loading and unloading have no common extension interval.')
        model = dict(setup=setup, revision=ruler['revision'], calibration=evidence, static_load_N=f,
                     equilibrium_mm=vessel['equilibrium_mm'], ruler_u_mm=vessel['ruler_u_mm'],
                     stiffness_N_m=dict(value=k, range=[k-ku,k+ku]), static_extension_mm=extension,
                     static_in_span=span[0] <= extension['range'][0] <= extension['range'][1] <= span[1])
        data = columns(model,series)
        if not all(np.isfinite(v).all() for v in data.values()):
            return dict(out, reason='Invalid spring or displacement range.')
        for key in ('observed', 'post_release'):
            model[key] = _window(data, vessel[key], span)
    except (KeyError, TypeError, ValueError, ArithmeticError, IndexError):
        return dict(out, reason='Incomplete spring, load or travel evidence.')
    status = model['observed']['status']
    reason = {'conflict':'The model requires nonpositive tension at some rows across the full sensitivity range. '
                         'A tension-only spring cannot sustain that load.',
              'ambiguous':'The sensitivity range reaches zero. The spring may go slack.',
              'conditional':'The linear model predicts positive tension at every sampled row.'}[status]
    if not model['static_in_span'] or model['observed']['outside_span_rows']:
        reason += ' The prediction extends beyond the shared calibration span.'
    return dict(out, **model, status=status, reason=reason)
