"""Static sphere buoyancy and ideal added inertia for a verified signed release."""
import math

from . import confinement

VERSION = 'M8.5C-buoyancy-1'
G = 9.80665
ADDED_COEFFICIENT = .5  # forward._simulate with the twin's default added_scale of one


def _span(value, uncertainty, label):
    if (not all(type(v) in (float, int) and math.isfinite(v) for v in (value, uncertainty))
            or not value > uncertainty > 0):
        raise ValueError('Check '+label+' and its uncertainty.')
    return value-uncertainty, value, value+uncertainty


def _quantity(values):
    low, value, high = values
    if not all(map(math.isfinite, values)) or not low <= value <= high:
        raise ValueError('Inconsistent physical scale or range.')
    return dict(value=value, range=[low, high])


def _scales(rig, oscillator, sample):
    grams = _span(oscillator['mass_g'], oscillator['mass_u_g'], 'moving mass in g')
    mass = [m/1000 for m in grams]
    diameters = _span(rig['sphere_diameter_mm'], rig['length_u_mm'], 'sphere diameter in mm')
    if (not math.isclose(mass[1], oscillator['mass_kg'])
            or not math.isclose(diameters[1]/2000, rig['radius_m'])):
        raise ValueError('Moving mass or sphere dimensions disagree across units.')
    if sample['density_source'] != 'independent entry' or sample['density_unit'] != 'kg/m³':
        raise ValueError('Need independent density in kg/m³ at the sample temperature.')
    densities = _span(sample['density_kg_m3'], sample['density_u_kg_m3'], 'density in kg/m³')
    volumes = [4*math.pi*(d/2000)**3/3 for d in diameters]
    displaced = [rho*v for rho,v in zip(densities,volumes)]
    if not displaced[0] > 0:
        raise ValueError('Unresolved displaced fluid mass.')
    # Force is positive down. Opposite endpoints give the extrema of the difference.
    # Treat rounding from cubic volume and g-to-kg conversion as zero at balance.
    residual = [0. if abs(m-md) <= 4*math.ulp(max(m,md)) else G*(m-md)
                for m,md in zip(mass,reversed(displaced))]
    static = dict(moving_kg=_quantity(mass), sphere_m3=_quantity(volumes),
                  displaced_kg=_quantity(displaced), weight_N=_quantity([G*m for m in mass]),
                  buoyancy_N=_quantity([-G*md for md in reversed(displaced)]),
                  downward_load_N=_quantity(residual))
    return static, mass, displaced


def _timing(linear, oscillator, vessel, reference):
    """Compare independent intervals without changing the existing oscillator interpretation."""
    unavailable = dict(status='unresolved', reason='Need one supported signed oscillator fit on this release.')
    if (linear.get('status') != 'conditional' or linear.get('setup') != oscillator
            or linear.get('revision') != vessel['revision']
            or linear.get('release_row') != vessel['post_release']['start']):
        return unavailable
    runs = [r for r in linear.get('runs',[]) if r.get('status')=='conditional']
    if len(runs) != 1:
        return unavailable
    r = runs[0]
    result = r.get('coefficient',{})
    if (result.get('status') != 'conditional'
            or not linear['release_row'] <= r['start'] < r['stop'] <= vessel['post_release']['stop']):
        return unavailable
    lo, hi = result['mass_range_kg']
    center = result['implied_mass_kg']
    if not 0 < lo <= center <= hi or not math.isfinite(hi):
        return unavailable
    a,b = reference['range']
    separate = hi < a or lo > b
    return dict(status='disjoint' if separate else 'overlap',start=r['start'],stop=r['stop'],
                implied_kg=_quantity([lo,center,hi]),
                reason=('Timing and isolated sphere ranges disagree. Keep the two models separate.' if separate
                        else 'Overlapping ranges alone cannot validate the added mass model.'))


def compare(report, source):
    out = dict(version=VERSION, status='withheld', qualified=False, gravity_m_s2=G, added=None,
               scope='Measured moving assembly mass. Only the fully immersed sphere contributes modeled fluid '
                     'displacement. Wet attachments, walls, ends and fluid history are excluded.')
    vessel = report['confinement']
    if vessel.get('status') != 'conditional':
        return dict(out, reason='Need verified immersion and clear travel. '+vessel.get('reason',''))
    if (source.get('origin') != 'physical' or not source.get('accepted') or not source.get('input_hashes_match')
            or source.get('session_complete') is not True):
        return dict(out, reason='Need a complete accepted physical trial with verified inputs.')
    sample = source.get('density_input')
    if not sample:
        return dict(out, reason=source.get('density_refusal') or 'Need independent sample density and uncertainty.')
    try:
        rig, osc = source['sphere_setup'], source['oscillator_setup']
        if (not rig['setup'] or rig != vessel['setup'] or rig['setup'] != osc['setup']
                or rig['setup'] != sample['setup'] or sample['experiment'] != source['experiment_id']
                or sample['trial'] != source['name'] or vessel['revision'] != sample['revision']
                or vessel['post_release']['start'] != report['release_row']):
            raise ValueError('Geometry, moving mass, density and signed ruler must match this trial.')
        if sample['kind'] not in ('known','unknown','blind'):
            raise ValueError('Dry controls cannot establish liquid buoyancy.')
        if not all(g['range_mm'][0] > 0 for g in
                   (vessel['wall'], vessel['observed']['surface'], vessel['observed']['bottom'])):
            raise ValueError('Immersion and clearance must hold across the sensitivity range.')
        fluid = report['fluid_consistency'].get('fluid')
        if fluid and any(fluid[k] != sample[k] for k in ('setup','density_kg_m3','density_u_kg_m3','temperature_C')):
            raise ValueError('Sample density or setup differs from the fluid review.')
        static, mass, displaced = _scales(rig, osc, sample)
        ratio_hi = vessel['ratio_range'][1]
    except ValueError as exc:
        return dict(out, reason=str(exc))
    except (KeyError, TypeError, IndexError, ArithmeticError):
        return dict(out, reason='Incomplete setup, mass or sample evidence.')

    out.update(sample=sample, static=static, diameter_mm=rig['sphere_diameter_mm'], diameter_u_mm=rig['length_u_mm'])
    lo, hi = static['downward_load_N']['range']
    if hi <= 0:
        return dict(out, status='conflict', reason='Even sphere buoyancy alone leaves no positive static spring tension.')
    if lo <= 0:
        return dict(out, status='ambiguous', reason='The load range reaches zero. Verify mass, density and immersion.')
    out.update(status='conditional', reason='The sphere-only balance leaves a positive static load across the input range.')
    if type(ratio_hi) not in (float,int) or not 0 < ratio_hi <= confinement.TWIN_LIMIT:
        return dict(out, added_reason='Need a resolved diameter range within the twin domain.')

    # Keep the ideal reference distinct from a fit, including when the ranges disagree.
    added = [ADDED_COEFFICIENT*md for md in displaced]
    effective = _quantity([m+a for m,a in zip(mass,added)])
    out['added'] = dict(coefficient=ADDED_COEFFICIENT, added_kg=_quantity(added), effective_kg=effective,
                        model='Isolated sphere reference at the default twin coefficient. No correction applied.',
                        scale_sweep=[0.,2.], effective_sweep_kg=[mass[0],mass[2]+displaced[2]])
    out['timing'] = _timing(report.get('linear_damping') or {}, osc, vessel, effective)
    return out
