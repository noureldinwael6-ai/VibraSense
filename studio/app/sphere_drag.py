"""Steady, isolated-sphere comparisons at the reviewed speed. No inversion or cycle law."""
import math

from engines.mathlab import forward
from . import fluid_consistency

VERSION = 'M8.5C-drag-1'
# Strict screens from m2.registry.mechanics. The twin switches branches above 1000.
STOKES_RE = 0.1
STOKES_ALPHA = 0.1
MAX_RE = 1000.


def _interval(low, value, high):
    if (not all(isinstance(x, (float, int)) and not isinstance(x, bool) and math.isfinite(x)
                for x in (low, value, high)) or not 0 < low <= value <= high):
        raise ValueError('Unresolved scale or sensitivity range.')
    return low, value, high


def _span(value, uncertainty):
    if isinstance(uncertainty, bool) or not uncertainty > 0:
        raise ValueError('Missing uncertainty.')
    return _interval(value-uncertainty, value, value+uncertainty)


def _re(speed, diameter, density, viscosity):
    return fluid_consistency.reynolds(speed_m_s=speed, diameter_mm=diameter,
                                      density_kg_m3=density, dynamic_cP=viscosity)


def _scales(flow):
    fluid, motion = flow['fluid'], flow['motion']
    if (not flow['version'] or not fluid['setup'] or not motion['ruler_revision'] or not fluid['basis']
            or not 0 <= motion['start'] < motion['stop']):
        raise ValueError('Missing trial evidence.')
    low, high = motion['speed_range_m_s']
    u = _interval(low, motion['speed_m_s'], high)
    d = _span(motion['diameter_mm'], motion['diameter_u_mm'])
    rho = _span(fluid['density_kg_m3'], fluid['density_u_kg_m3'])
    mu = _span(fluid['dynamic_cP'], fluid['dynamic_u_cP'])
    # Re decreases with viscosity. Verify all three against the upstream decision.
    re = _interval(*(_re(u[i], d[i], rho[i], mu[2-i]) for i in range(3)))
    lo, hi = flow['reynolds_range']
    if re != _interval(lo, flow['reynolds'], hi):
        raise ValueError('Reynolds evidence disagrees with the physical inputs.')
    return u, d, rho, mu, re


def _screen(low, high, limit):
    if high < limit:
        return 'below'
    return 'outside' if low >= limit else 'ambiguous'


def _unsteady(linear, fluid, motion, d, rho, mu):
    """Only a matching, resolved local ruler period can support this second screen."""
    if linear.get('status') != 'conditional':
        return dict(status='unresolved', reason=linear.get('reason') or 'Need signed ruler timing.')
    runs = [g for g in linear['runs'] if g['status'] == 'conditional']
    if len(runs) != 1:
        return dict(status='unresolved', reason='Need one resolved ruler interval. Separate fits remain separate.')
    g = runs[0]
    if (linear['revision'] != motion['ruler_revision'] or linear['setup']['setup'] != fluid['setup']
            or linear['release_row'] != motion['start']
            or not motion['start'] <= g['start'] < g['stop'] <= motion['stop']):
        return dict(status='unresolved', reason='Timing and speed evidence differ in setup, ruler or release.')
    lo, hi = g['half_period_range_s']
    half = _interval(lo, g['half_period_s'], hi)
    omega = [math.pi/h for h in reversed(half)]
    if not math.isclose(omega[1], g['damped_rad_s']):
        raise ValueError('Conflicting frequency.')
    # Diameter in mm, dynamic viscosity in cP. Use observed damped angular frequency.
    a, alpha, b = _interval(*(d[i]/2000 * math.sqrt(omega[i]*rho[i]/(mu[2-i]/1000)) for i in range(3)))
    return dict(status=_screen(a, b, STOKES_ALPHA), start=g['start'], stop=g['stop'],
                omega_rad_s=omega[1], omega_range_rad_s=[omega[0], omega[2]], alpha=alpha, alpha_range=[a, b])


def _benchmark(u, d, rho, mu, re):
    # Use the kernel's scalar implementation without triggering a JIT build in quick review.
    correction = getattr(forward.drag_correction, 'py_func', forward.drag_correction)
    factor = _interval(*(correction(r) for r in re))
    # F = 3π μ D U (1 + 0.15 Re^0.687) increases in all four inputs, including μ.
    # Recompute Re at each force corner to avoid counting the same viscosity twice.
    stokes = _interval(*(3*math.pi*(m/1000)*(diam/1000)*v for v, diam, m in zip(u, d, mu)))
    force = _interval(*(s*correction(_re(v, diam, density, m))
                        for s, v, diam, density, m in zip(stokes, u, d, rho, mu)))
    return dict(factor=factor[1], factor_range=[factor[0], factor[2]],
                stokes_reference_N=stokes[1], stokes_reference_range_N=[stokes[0], stokes[2]],
                finite_N=force[1], finite_range_N=[force[0], force[2]])


def compare(flow, linear):
    out = dict(version=VERSION, status='withheld', qualified=False, cycle_law=None,
               limits=dict(stokes_re_below=STOKES_RE, alpha_below=STOKES_ALPHA, finite_re_max=MAX_RE),
               correlation='Schiller–Naumann', benchmark=None,
               scope='Steady isolated sphere at one filtered speed in a still Newtonian fluid. '
                     'These checks cannot establish quasi-steady drag over a cycle.')
    flow = flow or {}
    if flow.get('status') != 'conditional':
        return dict(out, reason=flow.get('reason') or 'Need a supported Reynolds number and sensitivity range.')
    try:
        u, d, rho, mu, re = _scales(flow)
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return dict(out, reason='Verify the signed speed, sphere diameter, fluid inputs and Reynolds range.')
    f, m = flow['fluid'], flow['motion']
    out.update(source=dict(version=flow['version'], setup=f['setup'], basis=f['basis'],
                           ruler_revision=m['ruler_revision'], start=m['start'], stop=m['stop']),
               reynolds=re[1], reynolds_range=[re[0], re[2]], low_re_screen=_screen(re[0], re[2], STOKES_RE))
    if re[2] > MAX_RE:
        if re[0] <= MAX_RE:
            return dict(out, status='ambiguous', reason='The range crosses Re 1,000. No single supported correlation covers it.')
        return dict(out, reason='Above Re 1,000 the twin uses a high-Re approximation outside this comparison.')
    try:
        timing = _unsteady(linear or {}, f, m, d, rho, mu)
    except (KeyError, TypeError, ValueError, ArithmeticError):
        timing = dict(status='unresolved', reason='Check the signed half-period and its sensitivity range.')
    out['unsteady'] = timing
    try:
        out['benchmark'] = _benchmark(u, d, rho, mu, re)
    except (ValueError, ArithmeticError):
        return dict(out, reason='The steady force comparison exceeds the supported numerical range.')
    checks = (out['low_re_screen'], timing['status'])
    if 'outside' in checks:
        screen, reason = 'outside', 'Stokes fails at least one local screen. Use the finite-Re result only as a steady comparison.'
    elif 'ambiguous' in checks:
        screen, reason = 'ambiguous', 'Sensitivity spans a Stokes limit. A low-Re approximation is unresolved.'
    elif 'unresolved' in checks:
        screen, reason = 'unresolved', 'Low Re alone cannot establish the Stokes limit. Check the ruler timing.'
    else:
        screen, reason = 'below', 'Both local screens pass. Stokes is a possible steady reference at this speed.'
    return dict(out, status='conditional', stokes_screen=screen, reason=reason)
