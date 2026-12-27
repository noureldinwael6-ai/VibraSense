"""Offline sphere Reynolds diagnostic. No viscosity inversion or drag-law selection."""
import json
import math

import numpy as np
from scipy.signal import savgol_coeffs

from . import rheology, science, storage
from .m3 import repository
from .preprocessing import PARAMETERS

VERSION = 'M8.5C-units-2'


def _positive(*values):
    return all(type(x) in (float, int) and math.isfinite(x) and x > 0 for x in values)


def viscosities(value, unit, *, density_kg_m3):
    """Convert a single specified viscosity using independent density at the same state."""
    if not _positive(value, density_kg_m3):
        raise ValueError('Need positive finite viscosity and density in kg/m³.')
    if unit in ('Pa·s', 'cP'):
        mu = value if unit == 'Pa·s' else value / 1000
        nu = mu / density_kg_m3
    elif unit in ('m²/s', 'cSt'):
        nu = value if unit == 'm²/s' else value / 1e6
        mu = nu * density_kg_m3
    else:
        raise ValueError('Specify Pa·s, cP, m²/s or cSt.')
    result = dict(dynamic_Pa_s=mu, dynamic_cP=mu*1000, kinematic_m2_s=nu, kinematic_cSt=nu*1e6)
    if not _positive(*result.values()):
        raise ValueError('Viscosity conversion exceeds numerical range.')
    return result


def reynolds(*, speed_m_s, diameter_mm, density_kg_m3, dynamic_cP):
    """Sphere diameter convention of engines.mathlab.forward, evaluated at one speed."""
    if (not _positive(diameter_mm) or type(speed_m_s) not in (int, float)
            or not math.isfinite(speed_m_s) or speed_m_s < 0):
        raise ValueError('Need positive sphere diameter and finite nonnegative speed.')
    fluid = viscosities(dynamic_cP, 'cP', density_kg_m3=density_kg_m3)
    re = speed_m_s * (diameter_mm / 1000) / fluid['kinematic_m2_s']
    if not math.isfinite(re) or (speed_m_s and not re):
        raise ValueError('Reynolds number exceeds numerical range.')
    return re


def _record(db, setup, kind, key):
    # Fetch only the two relevant immutable records, never an entire calibration campaign.
    row = db.execute('SELECT id,body FROM cal_records WHERE setup=? AND kind=? AND natural_key=?',
                     (setup, kind, key)).fetchone()
    if not row:
        raise ValueError('Register the known reference, batch, temperature and uncertainty in Calibration hub.')
    body = json.loads(row['body'])
    if (not isinstance(body, dict) or repository.identifier(body) != row['id']
            or (body.get('setup'), body.get('kind'), body.get('natural_key'), body.get('origin'))
            != (setup, kind, key, 'physical')):
        raise ValueError('Calibration record identity or origin disagrees with this trial.')
    return dict(body, id=row['id'])


def _reference(e, trial, source):
    setup, eid = e['apparatus'], e['id']
    with storage.connect() as db:
        standard = _record(db, setup, 'campaign', eid)
        run = _record(db, setup, 'trial', trial['id'])
    if (standard['kind_label'] != 'known' or standard['experiment'] != eid or run['experiment'] != eid
            or run['trial'] != trial['id'] or run['raw_sha256'] != source['raw_sha256']
            or standard['reference_cp'] != e['reference_cp'] or not (e['reference_source'] or '').strip()
            or standard['reference'] != e['reference_source'].strip() or run['reference'] != standard['reference']
            or standard['fluid'].strip().casefold() != e['fluid'].strip().casefold()
            or run['density'] != e['density'] or run['density_u'] != e['metadata']['density_uncertainty']
            or run['uncertainty'] != standard['uncertainty'] or run['temperature'] != trial['temperature']):
        raise ValueError('Reference, archived trial or density differs from this experiment.')
    if (run['status'] != 'eligible' or not run['quality'] or not run['accepted'] or run['repairs']
            or run['flags'] or abs(run['temperature'] - standard['reference_T']) > .5):
        raise ValueError('Need an eligible unrepaired reference trial within 0.5 °C of its standard.')
    evidence = dict(basis='independent reference', campaign=standard['id'], record=run['id'],
                    reference=standard['reference'], batch=standard['batch'], reference_C=standard['reference_T'],
                    dynamic_cP=standard['reference_cp'], dynamic_u_cP=standard['uncertainty'])
    if 'rheology' in standard:
        if not standard['rheology'] or standard['role']!=run['role']:
            raise ValueError('The recorded flow evidence or campaign role is inconsistent.')
        evidence.update(rheology=rheology.declaration(standard['rheology'],e['kind'],standard['role']),
                        campaign_role=standard['role'])
    return evidence


def checked_density(e, trial, source):
    """Bind the measured density to the accepted trial independently of viscosity."""
    meta = e['metadata']
    rho, dr = e['density'], meta.get('density_uncertainty')
    if (meta.get('density_source') != 'independent entry' or meta.get('density_unit') != 'kg/m³'
            or not _positive(rho, dr) or dr >= rho):
        raise ValueError('Enter independent density and a smaller positive uncertainty in kg/m³.')
    if (trial['source'] != 'physical' or not trial['accepted']
            or e['id'] != source['experiment_id'] or trial['id'] != source['name']
            or trial['analysis']['method'] != e['method'] or trial['features'].get('fatal')
            or not trial['analysis'].get('automated_quality_passed')):
        raise ValueError('The trial and accepted sample context must agree.')
    analysis = trial['analysis']
    pair = [analysis.get(k) for k in ('temperature_before_c', 'temperature_after_c')]
    if (analysis.get('temperature_source') != 'DS18B20 pair'
            or any(type(t) not in (int, float) or not -55 <= t <= 125 or t == 85 for t in pair)
            or trial['temperature'] != sum(pair)/2):
        raise ValueError('Need the recorded temperature pair and a matching sample temperature.')
    return dict(density_kg_m3=rho, density_u_kg_m3=dr, density_source=meta['density_source'],
                temperature_C=trial['temperature'], temperature_pair_C=pair, setup=e['apparatus'])


def _fluid(source, trial, sample, results):
    e = storage.get_experiment(trial['experiment_id'])
    density = checked_density(e, trial, source)
    rho, dr = density['density_kg_m3'], density['density_u_kg_m3']
    if e['kind'] == 'known':
        evidence = _reference(e, trial, source)
    elif (e['kind'] in ('unknown', 'blind') and sample and sample['density'] == rho
          and results['dynamic_viscosity']['status'] == 'sample estimate'
          and results['kinematic_viscosity']['status'] == 'sample estimate'
          and trial['id'] in sample['trial_ids']):
        fraction = sample.get('indicative_error_fraction')
        if not _positive(fraction):
            raise ValueError('Sample model uncertainty is unavailable.')
        evidence = dict(basis='empirical sample estimate', model_revision=sample['model_revision'],
                        dynamic_cP=sample['viscosity_cP'], dynamic_u_cP=sample['viscosity_cP'] * fraction)
    else:
        raise ValueError('Need a registered known standard or a compatible current sample estimate with checked units.')
    mu, dm = evidence['dynamic_cP'], evidence['dynamic_u_cP']
    if not _positive(mu, dm) or dm >= mu:
        raise ValueError('Dynamic viscosity must remain positive over its uncertainty range.')
    units = viscosities(mu, 'cP', density_kg_m3=rho)
    bounds = [viscosities(m, 'cP', density_kg_m3=r)['kinematic_cSt']
              for m,r in ((mu-dm,rho+dr), (mu+dm,rho-dr))]
    return dict(evidence, **units, **density, kinematic_range_cSt=bounds)


def _motion(report, series, source, fluid):
    receipt = report.get('ruler') or {}
    rig = source.get('sphere_setup') or {}
    results = report['recovery']['results']
    if (not receipt.get('inverse_reliable') or not receipt.get('revision') or not rig
            or results['displacement']['value'] is None or 'displacement_mm' not in series):
        raise ValueError('Need a rechecked signed ruler and measured sphere on this same trial.')
    if receipt['setup'] != rig['setup'] or rig['setup'] != fluid['setup']:
        raise ValueError('Sphere, ruler and viscosity must belong to the same setup.')
    d, dd = rig['sphere_diameter_mm'], rig['length_u_mm']
    if (not _positive(d, dd, rig['radius_m']) or d <= dd
            or not math.isclose(d/2000, rig['radius_m'])):
        raise ValueError('Sphere diameter, radius and length uncertainty disagree.')
    start = report['release_row']
    z = series['displacement_mm']
    zero = receipt['reference_errors_mm']['eq']
    u = receipt['uncertainty_mm']
    if (start is None or start < 0 or len(z)-start < 100 or report['references']['equilibrium'] is None
            or not math.isfinite(zero) or not _positive(u) or not np.isfinite(z).all()
            or np.ptp(z[start:]) <= 2*u):
        raise ValueError('Need measured equilibrium and at least 100 resolved samples from release.')
    if np.max(z-zero)+u >= rig['down_limit_mm'] or np.max(zero-z)+u >= rig['up_limit_mm']:
        raise ValueError('Ruler excursion including uncertainty exceeds measured travel.')
    saved = results['velocity']['value']
    ticks = series['tick_us']
    dt = np.diff(ticks)
    if (not _positive(saved) or np.min(dt) < PARAMETERS['min_tick_us'] or np.max(dt) > PARAMETERS['max_tick_us']
            or np.max(abs(dt-np.median(dt))) > .1*np.median(dt)):
        raise ValueError('Need a saved ruler speed and regular timestamps within 10% of median spacing.')
    check = science.ruler_speed(ticks/1e6, z)
    if not math.isclose(check, saved, rel_tol=1e-8, abs_tol=1e-12):
        raise ValueError('Saved speed and rechecked signed displacement disagree.')
    # All derivative windows lie inside free motion. Repeat at two nearby filter widths.
    t = (ticks[start:] - ticks[start])/1e6
    widths = [17, 21, 25]
    speeds = [science.ruler_speed(t, z[start:], width) for width in widths]
    speed = speeds[1]
    step = float(np.median(np.diff(t)))
    du = [float(np.sum(abs(savgol_coeffs(w, 3, deriv=1, delta=step))) * u / 1000) for w in widths]
    low = min(v-dv for v,dv in zip(speeds,du))
    high = max(v+dv for v,dv in zip(speeds,du))
    if low <= 0:
        raise ValueError('Speed is unresolved under ruler and filter sensitivity.')
    return dict(ruler_revision=receipt['revision'], diameter_mm=d, diameter_u_mm=dd, start=start, stop=len(z),
                speed_m_s=speed, speed_range_m_s=[low, high],
                saved_full_trace_m_s=saved, ruler_u_mm=u, derivative_sensitivity_m_s=du, median_step_s=step,
                max_spacing_deviation=float(np.max(abs(np.diff(t)/step-1))),
                filter_widths=widths, speeds_m_s=speeds,
                method='99th percentile of absolute cubic Savitzky–Golay ruler speed, 21 samples, interior only')


def compare(report, series, source, sample, trial):
    out = dict(version=VERSION, status='withheld', qualified=False, reynolds=None,
               interpretation=rheology.unavailable('Need a verified reference or compatible sample estimate.'),
               assumption='Sphere in otherwise still fluid at the sample temperature. Constant Newtonian viscosity assumed. '
                          'Sensitivity ranges are not confidence intervals. No drag law or viscosity inferred.')
    results = report['recovery']['results']
    if (trial is None or source.get('origin') != 'physical' or not source.get('accepted')
            or not source.get('input_hashes_match') or results['recording']['status'] != 'complete'):
        return dict(out, reason='Need a complete, accepted physical trial with verified input files.')
    if (report['timing_breaks'] or np.ptp(series['segment']) or not series['retained'].all()
            or not series['reliable'].all() or series['reconstructed'].any() or any(series['spike_axes'])):
        return dict(out, reason='Need uninterrupted original observations without repairs.')
    try:
        fluid = _fluid(source, trial, sample, results)
        out['fluid'] = fluid
        if 'rheology' in fluid:
            out['assumption'] = 'Reference conditions apply only within the documented range.'
            out['interpretation'] = rheology.unavailable('Need a rechecked signed trajectory and supported speed.')
        else:
            out['interpretation'] = rheology.unknown(fluid)
        motion = _motion(report, series, source, fluid)
        out['motion'] = motion
        interpretation = rheology.interpret(report,series,source,fluid,motion)
        if interpretation['status'] in ('newtonian','apparent'):
            rho,dr = fluid['density_kg_m3'],fluid['density_u_kg_m3']
            lo,hi = interpretation['dynamic_range_cP']
            converted = viscosities(interpretation['dynamic_cP'],'cP',density_kg_m3=rho)
            converted['kinematic_range_cSt'] = [viscosities(v,'cP',density_kg_m3=r)['kinematic_cSt']
                                                for v,r in ((lo,rho+dr),(hi,rho-dr))]
            interpretation.update(converted)
        out['interpretation'] = interpretation
        if interpretation['status']=='withheld':
            return dict(out,reason=interpretation['reason'])
        if interpretation['status']=='apparent':
            return dict(out,reason='Rate-dependent reference. Constant-viscosity Reynolds and drag comparisons are withheld.')
        d, dd = motion['diameter_mm'], motion['diameter_u_mm']
        rho, dr = fluid['density_kg_m3'], fluid['density_u_kg_m3']
        mu, dm = fluid['dynamic_cP'], fluid['dynamic_u_cP']
        low, high = motion['speed_range_m_s']
        bounds = [reynolds(speed_m_s=v, diameter_mm=d+s*dd, density_kg_m3=rho+s*dr, dynamic_cP=mu-s*dm)
                  for s,v in ((-1,low), (1,high))]
        value = reynolds(speed_m_s=motion['speed_m_s'], diameter_mm=d, density_kg_m3=rho, dynamic_cP=mu)
    except ValueError as exc:
        return dict(out, reason=str(exc))
    except (KeyError, TypeError, ArithmeticError):
        return dict(out, reason='Incomplete or invalid setup, motion or reference evidence.')
    return dict(out, status='conditional', reason='Characteristic Reynolds number at the filtered release speed.',
                reynolds=value, reynolds_range=bounds)
