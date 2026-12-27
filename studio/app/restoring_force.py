"""Local restoring force about measured equilibrium. No static load or tension inference."""
import math
from itertools import product

import numpy as np

from . import nonlinear_inverse

VERSION = 'M8.5C-restoring-1'


def _tangent_range(lo, hi, scale, stiffness, fraction):
    # The squared displacement reaches its minimum inside any interval crossing zero.
    near = np.where((lo <= 0) & (hi >= 0), 0., np.minimum(abs(lo), abs(hi)))
    far = np.maximum(abs(lo), abs(hi))
    values = [k*(1+3*h*(x/scale)**2) for k,h,x in product(stiffness, fraction, (near, far))]
    return np.minimum.reduce(values), np.maximum.reduce(values)


def _evaluate(x_mm, model, run):
    x, dx = x_mm*.001, 2*model['ruler_u_mm']*.001
    k, h = model['stiffness_N_m'], run['fraction']
    scale = run['scale_mm']*.001
    linear = -k['value']*x
    factor = h['value']*(x/scale)**2
    # Stability has been checked continuously. Force extrema are at displacement endpoints.
    # Keep the same stiffness in both terms when varying the normalized cubic coefficient.
    forces = [-s*y*(1+f*(y/scale)**2) for s,f,y in product(k['range'],h['range'],(x-dx,x+dx))]
    low, high = _tangent_range(x-dx, x+dx, scale, k['range'], h['range'])
    return dict(restoring_linear_N=linear, restoring_cubic_N=linear*factor,
                restoring_N=linear*(1+factor), restoring_low_N=np.minimum.reduce(forces),
                restoring_high_N=np.maximum.reduce(forces), tangent_N_m=k['value']*(1+3*factor),
                tangent_low_N_m=low, tangent_high_N_m=high)


def columns(model, series):
    """Populate only the fitted rows, retaining the source row numbers and gaps."""
    result = {}
    if model['status'] == 'conditional':
        z = series['displacement_mm']
        for run in model['runs']:
            rows = slice(run['start'], run['stop'])
            data = _evaluate(z[rows]-model['equilibrium_mm'], model, run)
            for key, values in data.items():
                if key not in result:
                    result[key] = np.full(len(z), np.nan)
                result[key][rows] = values
    return result


def _interval(g, base, series, model, previous_stop):
    i, a, b = g['linear_run'], g['start'], g['stop']
    z, ticks = series['displacement_mm'], series['tick_us']
    if (type(i) is not int or i < 0 or type(a) is not int or type(b) is not int
            or not previous_stop <= a < b <= len(z) or g['observations'] != b-a
            or ticks[a] != g['first_tick_us'] or ticks[b-1] != g['last_tick_us']
            or any(g[key] != base['runs'][i][key] for key in
                   ('start','stop','observations','first_tick_us','last_tick_us'))
            or not np.all(series['stage'][a:b] == 'post_release')
            or not series['reliable'][a:b].all() or not series['retained'][a:b].all()
            or series['reconstructed'][a:b].any() or np.ptp(series['segment'][a:b])
            or np.any(np.diff(ticks[a:b]) <= 0)):
        raise ValueError
    x = z[a:b]-model['equilibrium_mm']
    scale, selected = g['scale_mm'], g['selected']
    if selected not in ('cubic','joint') or not 0 < scale == np.max(abs(x)):
        raise ValueError
    fit = g[selected]
    h, dh = fit['cubic_fraction'], fit['cubic_sensitivity']
    if (fit['status'] != 'fitted' or not fit['converged'] or not math.isfinite(h)
            or not 0 <= dh < math.inf):
        raise ValueError
    stiffness = model['stiffness_N_m']
    fraction = dict(value=h, range=[h-dh,h+dh])
    length2 = (scale*.001)**2
    corners = [k*f/length2 for k,f in product(stiffness['range'],fraction['range'])]
    if (not math.isclose(g['cubic_N_m3'],stiffness['value']*h/length2)
            or not np.allclose(g['cubic_range_N_m3'],[min(corners),max(corners)],rtol=1e-9,atol=0)):
        raise ValueError

    low, high = int(x.argmin()), int(x.argmax())
    dx = 2*model['ruler_u_mm']
    span = [float(x[low])-dx, float(x[high])+dx]
    tangent = _tangent_range(*span, scale, stiffness['range'], fraction['range'])
    run = dict(linear_run=i, start=a, stop=b, selected=selected, scale_mm=scale, fraction=fraction,
               checked_mm=span, tangent_range_N_m=list(tangent))
    if not np.isfinite(tangent).all() or not tangent[0] > 0:
        return dict(run,status='conflict',reason='Positive restoring stiffness is unresolved over the signed interval.')
    lo, hi = nonlinear_inverse.LIMITS['cubic_bounds']
    if abs(h) <= dh or h-dh <= lo or h+dh >= hi:
        return dict(run,status='withheld',reason='Cubic sensitivity reaches zero or an inverse model bound.')
    data = _evaluate(x[[low,high]], model, run)
    for j,(key,row) in enumerate((('minimum',low),('maximum',high))):
        run[key] = dict(row=a+row, displacement_mm=x[row], **{k:v[j] for k,v in data.items()})
    return dict(run,status='conditional',response='hardening' if h > 0 else 'softening')


def compare(report, series, source, inverse):
    out = dict(version=VERSION, status='withheld', qualified=False, runs=[],
               scope='Local model about measured equilibrium, positive down. No absolute tension, static extension '
                     'or direct force measurement.')
    if inverse.get('status') == 'conflict':
        return dict(out,status='conflict',reason='Conflicting inverse evidence. Inspect the local fits separately.')
    if inverse.get('status') not in ('ready','conditional'):
        return dict(out,reason='No supported cubic term. '+inverse.get('reason',''))
    vessel = report.get('confinement') or {}
    if vessel.get('status') != 'conditional':
        return dict(out,reason='Need verified continuous signed travel. '+vessel.get('reason',''))
    evidence = source.get('spring_calibration')
    if not evidence:
        return dict(out,reason='Verify loading and unloading stiffness in Calibration hub.')
    try:
        base, ruler, osc = report['linear_damping'], report['ruler'], source['oscillator_setup']
        setup, rev = osc['setup'], ruler['revision']
        zero, u = ruler['reference_errors_mm']['eq'], ruler['uncertainty_mm']
        start = report['release_row']
        if (not setup or not rev or base['setup'] != osc or not source['input_hashes_match']
                or any(s['setup'] != setup for s in (ruler,evidence,vessel['setup']))
                or not math.isfinite(zero) or not 0 < u < math.inf
                or vessel['revision'] != rev or vessel['equilibrium_mm'] != zero or vessel['ruler_u_mm'] != u
                or vessel['post_release']['start'] != start or vessel['post_release']['stop'] != len(series['displacement_mm'])
                or any(d['revision'] != rev or d['equilibrium_mm'] != zero or d['uncertainty_mm'] != u
                       or d['release_row'] != start for d in (base,inverse))):
            return dict(out,reason='Check the setup, revision, measured equilibrium and release against the fit.')
        k, ku = osc['k_Nm'], osc['k_u_Nm']
        if (not 0 <= ku < k < math.inf or not math.isclose(k,evidence['k_Nm'])
                or not math.isclose(ku,evidence['k_u_Nm'])):
            return dict(out,reason='Need matching positive stiffness across the sensitivity range.')
        if inverse['status'] == 'ready':
            return dict(out,status='ready',reason='Refine to check signed force and stiffness on supported cubic fits.')
        model = dict(setup=setup, revision=rev, equilibrium_mm=zero, ruler_u_mm=u,
                     stiffness_N_m=dict(value=k,range=[k-ku,k+ku]), inverse_version=inverse['version'])
        runs = []
        for g in inverse['runs']:
            if g['status'] == 'conflict':
                return dict(out,status='conflict',reason='Incompatible local fits. Inspect the inverse evidence.')
            if g['status'] == 'conditional':
                run = _interval(g,base,series,model,start)
                if run['status'] != 'conditional':
                    return dict(out,**model,status=run['status'],reason=run['reason'],runs=[run])
                runs.append(run)
                start = run['stop']
    except (KeyError, TypeError, ValueError, ArithmeticError, IndexError):
        return dict(out,reason='Incomplete or inconsistent fit, calibration or original row evidence.')
    if not runs:
        return dict(out,reason='No supported signed interval.')
    if len({run['response'] for run in runs}) > 1:
        return dict(out,status='conflict',reason='Hardening and softening disagree. Inspect the local fits separately.')
    return dict(out,**model,status='conditional',runs=runs,
                reason='Restoring stiffness stays positive across each fitted interval including sensitivity.')
