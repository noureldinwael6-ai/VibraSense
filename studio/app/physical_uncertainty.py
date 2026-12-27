"""Endpoint sensitivity on one verified release. No statistical coverage or model selection."""
import math
from itertools import product

import numpy as np

from . import buoyancy, confinement, fluid_consistency, rheology

VERSION = 'M8.5C-uncertainty-1'


def _band(value, bounds, *, signed=False):
    lo, hi = bounds
    if (not all(math.isfinite(v) for v in (lo, value, hi)) or not lo <= value <= hi
            or (not signed and lo <= 0)):
        raise ValueError
    return dict(value=value, range=[lo, hi])


def _span(value, u, *, signed=False):
    if not math.isfinite(u) or u <= 0:
        raise ValueError
    return _band(value, [value-u, value+u], signed=signed)


def _budget(inputs, fn, *keys):
    """Only monotone or endpoint-bounded functions on the admitted domain. One slot per shared input."""
    if len(set(keys)) != len(keys):
        raise ValueError
    centers = [inputs[key]['value'] for key in keys]
    ends = [inputs[key]['range'] for key in keys]
    center = fn(*centers)

    def limits(sets):
        values = [fn(*p) for p in product(*sets)]
        if not all(map(math.isfinite, values)):
            raise ValueError
        return [min(values), max(values)]

    result = _band(center, limits(ends))
    fixed = [[v] for v in centers]
    result['by_input'] = {key:limits(fixed[:i]+[ends[i]]+fixed[i+1:]) for i,key in enumerate(keys)}
    return result


def _match(budget, value, bounds):
    if not math.isclose(budget['value'], value) or not np.allclose(budget['range'], bounds, atol=1e-14, rtol=1e-9):
        raise ValueError


def _temperature(sample, u, reference):
    a,b = sample['temperature_pair_C']
    if (not all(type(v) in (int,float) and -55 <= v <= 125 and v != 85 for v in (a,b))
            or sample['temperature_C'] != (a+b)/2):
        raise ValueError
    if type(u) not in (int,float) or not 0 < u < math.inf:
        return dict(status='withheld', reason='Need thermometer uncertainty from the measured setup.')
    # One probe, one common offset. No reduction by sqrt(2). The pair also records drift.
    mean = _span(sample['temperature_C'], u, signed=True)
    low,high = min(a,b)-u, max(a,b)+u
    result = dict(mean_C=mean, probe_u_C=u, pair_C=[a,b], drift_C=b-a, envelope_C=[low,high])
    if abs(a-b) > .5:
        return dict(result, status='withheld', reason='The probe readings differ by more than 0.5 °C.')
    if reference is not None:
        if not math.isfinite(reference):
            raise ValueError
        result.update(reference_C=reference, offset_range_C=[low-reference,high-reference])
        if low < reference-.5 or high > reference+.5:
            return dict(result, status='withheld', reason='The probe range extends beyond ±0.5 °C of the reference.')
    return dict(result, status='conditional', reason='The two readings share one probe uncertainty.')


def _load(m, d, rho):
    return buoyancy.G*(m-rho*math.pi*(d*.001)**3/6)


def _mass(m, d, rho, coefficient):
    return m + coefficient*rho*math.pi*(d*.001)**3/6


PHYSICAL = ('mass_kg','diameter_mm','density_kg_m3')


def _mechanics(report, series, source):
    vessel, buoy, spring = (report[k] for k in ('confinement','buoyancy','spring_tension'))
    # Reuse the original observation and immersion gates, including the optional rest tail.
    if (vessel != confinement.compare(report,series,source) or buoy != buoyancy.compare(report,source)
            or buoy['status'] != 'conditional'):
        raise ValueError
    sample,rig,osc = source['density_input'],source['sphere_setup'],source['oscillator_setup']
    cal,ruler = source['spring_calibration'],report['ruler']
    start,stop = report['release_row'],report['rows']
    travel = vessel['post_release']
    zero,u = vessel['equilibrium_mm'],vessel['ruler_u_mm']
    z = series['displacement_mm']
    ticks = series['tick_us']
    k,ku = osc['k_Nm'],osc['k_u_Nm']
    lo,hi = travel['surface']['row'],travel['bottom']['row']
    if (not source['session_complete'] or sample['kind'] != source['experiment_kind']
            or not cal or cal != spring['calibration'] or cal['setup'] != sample['setup']
            or not math.isclose(cal['k_Nm'],k) or not math.isclose(cal['k_u_Nm'],ku)
            or not 0 <= ku < k or spring['setup'] != sample['setup'] or spring['revision'] != ruler['revision']
            or spring['equilibrium_mm'] != zero or spring['ruler_u_mm'] != u
            or spring['post_release']['start'] != start or spring['post_release']['stop'] != stop
            or len(ticks) != stop or not np.isfinite(ticks).all() or z[hi]-z[lo] <= 2*u):
        raise ValueError
    inputs = dict(mass_kg=_span(osc['mass_kg'],osc['mass_u_g']/1000),
                  diameter_mm=_span(rig['sphere_diameter_mm'],rig['length_u_mm']),
                  density_kg_m3=_span(sample['density_kg_m3'],sample['density_u_kg_m3']),
                  stiffness_N_m=_band(k,[k-ku,k+ku]),
                  upper_mm=_span(float(z[lo]),u,signed=True), lower_mm=_span(float(z[hi]),u,signed=True),
                  equilibrium_mm=_span(zero,u,signed=True))
    if inputs['stiffness_N_m'] != spring['stiffness_N_m']:
        raise ValueError
    # The common measured zero cancels from travel. It remains once in minimum tension.
    stroke = _budget(inputs,lambda top,bottom,eq: bottom-top,'upper_mm','lower_mm','equilibrium_mm')
    extension = _budget(inputs,lambda m,d,r,k: 1000*_load(m,d,r)/k,*PHYSICAL,'stiffness_N_m')
    demand = _budget(inputs,lambda m,d,r,k,top,eq: _load(m,d,r)+k*(top-eq)*.001,
                     *PHYSICAL,'stiffness_N_m','upper_mm','equilibrium_mm')
    minimum = spring['post_release']['minimum']
    if minimum['row'] != lo:
        raise ValueError
    for budget,stored in ((extension,spring['static_extension_mm']),(demand,minimum['demand_N'])):
        _match(budget,stored['value'],stored['range'])
    return dict(setup=sample['setup'],revision=sample['revision'],start=start,stop=stop,
                upper_row=lo,lower_row=hi,inputs=inputs,travel_mm=stroke,static_extension_mm=extension,
                minimum_demand_N=demand,outside_calibration=bool(not spring['static_in_span']
                                                                or spring['post_release']['outside_span_rows']))


def _fluid(report, series, source, temperature, inputs):
    flow = report['fluid_consistency']
    if temperature['status'] != 'conditional':
        return dict(status='withheld', reason=temperature['reason'])
    f, motion = flow.get('fluid'),flow.get('motion')
    v = flow['interpretation']
    if not f or not motion or v['status']=='withheld':
        return dict(status='withheld', reason=flow['reason'])
    sample = source['density_input']
    if (any(f[key]!=sample[key] for key in ('setup','temperature_C','temperature_pair_C','density_kg_m3','density_u_kg_m3'))
            or motion['start'] != report['release_row'] or motion['stop'] != report['rows']
            or motion['ruler_revision'] != sample['revision'] or motion['ruler_u_mm'] != report['ruler']['uncertainty_mm']
            or motion['diameter_mm'] != inputs['diameter_mm']['value']
            or motion['diameter_u_mm'] != source['sphere_setup']['length_u_mm']
            or (sample['kind']=='known' and (f['basis']!='independent reference' or not f['record']
                                            or not f['campaign'] or not math.isfinite(f['reference_C'])))
            or (sample['kind']!='known' and (f['basis']!='empirical sample estimate' or not f['model_revision']))
            or rheology.interpret(report,series,source,f,motion)['status'] != v['status']):
        raise ValueError
    local = dict(dynamic_cP=_span(f['dynamic_cP'],f['dynamic_u_cP']),
                 speed_m_s=_band(motion['speed_m_s'],motion['speed_range_m_s']))
    x = {**inputs,**local}
    result = dict(status='conditional',basis=f['basis'],behavior=v['status'],inputs=local)
    def kinematic(mu,rho):
        return fluid_consistency.viscosities(mu,'cP',density_kg_m3=rho)['kinematic_cSt']

    if v['status']=='apparent':
        law = f['rheology']
        def apparent(mu,speed,d):
            return mu*rheology._factor(law,2000*speed/d)
        keys = ('dynamic_cP','speed_m_s','diameter_mm')
        result['apparent_cP'] = _budget(x,apparent,*keys)
        _match(result['apparent_cP'],v['dynamic_cP'],v['dynamic_range_cP'])
        nu = _budget(x,lambda mu,speed,d,r: kinematic(apparent(mu,speed,d),r),*keys,'density_kg_m3')
        _match(nu,v['kinematic_cSt'],v['kinematic_range_cSt'])
        result['fixed'] = dict(index=law['index'],tau_s=law['tau_s'],reference_rate_s=law['reference_rate_s'])
    else:
        if flow['status'] != 'conditional':
            return dict(status='withheld',reason=flow['reason'])
        nu = _budget(x,kinematic,'dynamic_cP','density_kg_m3')
        _match(nu,f['kinematic_cSt'],f['kinematic_range_cSt'])
        def reynolds(mu,speed,d,r):
            return fluid_consistency.reynolds(speed_m_s=speed,diameter_mm=d,density_kg_m3=r,dynamic_cP=mu)
        re = _budget(x,reynolds,'dynamic_cP','speed_m_s','diameter_mm','density_kg_m3')
        _match(re,flow['reynolds'],flow['reynolds_range'])
        result['reynolds'] = re
    return dict(result,kinematic_cSt=nu)


def _per_stiffness(quantity, stiffness):
    # Both positive endpoints were formed with the corresponding k endpoint in the upstream checks.
    return _band(quantity['value']/stiffness['value'],
                 [v/k for v,k in zip(quantity['range'],stiffness['range'],strict=True)])


def _models(report, series, data):
    balance,buoy = report['force_balance'],report['buoyancy']
    if len(balance['runs']) != 1 or not buoy['added']:
        return dict(status='conflict' if balance['status']=='conflict' else 'withheld',
                    reason='Need one matching force interval and both supported inertia models. '+balance['reason'])
    g = balance['runs'][0]
    timing,ideal = g['timing'],g['isolated']
    if 'mass_kg' not in ideal:
        return dict(status='withheld',reason=ideal['reason'])
    i,a,b = g['linear_run'],g['start'],g['stop']
    if type(i) is not int or i < 0:
        raise ValueError
    energy,turn = (report[k]['runs'][i] for k in ('energy_loss','linear_damping'))
    k = data['inputs']['stiffness_N_m']
    loss,added = g['energy_total_N_s_m'],buoy['added']
    if (balance['setup'] != data['setup'] or balance['revision'] != data['revision']
            or balance['stiffness_N_m'] != k or balance['release_row'] != data['start']
            or balance['equilibrium_mm'] != data['inputs']['equilibrium_mm']['value']
            or balance['ruler_u_mm'] != report['ruler']['uncertainty_mm']
            or not data['start'] <= a < b <= data['stop'] or not np.all(series['stage'][a:b]=='post_release')
            or g['first_tick_us'] != series['tick_us'][a] or g['last_tick_us'] != series['tick_us'][b-1]
            or any(r['start']!=a or r['stop']!=b for r in (buoy['timing'],energy,turn))
            or energy['linear_run'] != i or energy['status']!='conditional' or turn['status']!='conditional'
            or loss != _band(energy['coefficient_N_s_m'],energy['coefficient_range_N_s_m'])
            or timing['mass_kg'] != buoy['timing']['implied_kg'] or ideal['mass_kg'] != added['effective_kg']):
        raise ValueError
    local = dict(loss_per_k_s=_per_stiffness(loss,k),timing_mass_per_k_s2=_per_stiffness(timing['mass_kg'],k))
    x = {**data['inputs'],**local}
    # The same k scales both c and timing mass, so it cancels exactly from that decay rate.
    timed = _budget(x,lambda c,h,k: c/(2*h),'loss_per_k_s','timing_mass_per_k_s2','stiffness_N_m')
    def rate(m,d,r,k,c,coefficient=added['coefficient']):
        return k*c/(2*_mass(m,d,r,coefficient))
    keys = (*PHYSICAL,'stiffness_N_m','loss_per_k_s')
    isolated = _budget(x,rate,*keys)
    # A separate twin scenario, never pooled with input uncertainty.
    scale = added['scale_sweep']
    x['added_coefficient'] = _band(added['coefficient'],[v*added['coefficient'] for v in scale],signed=True)
    sweep = _budget(x,rate,*keys,'added_coefficient')
    return dict(status=g['status'],linear_run=i,start=a,stop=b,inputs=local,provisional=balance['provisional'],
                timing=dict(status=timing['status'],decay_per_s=timed),
                isolated=dict(status=ideal['status'],decay_per_s=isolated,coefficient=x['added_coefficient'],
                              scenario_per_s=sweep),
                reason='Energy-equivalent linear decay. Keep timing and isolated sphere results separate.')


def compare(report, series, source):
    out = dict(version=VERSION,status='withheld',qualified=False,
               scope='Endpoint sensitivity only. No confidence level or physical accuracy is established.')
    try:
        vessel,buoy,spring = (report[k] for k in ('confinement','buoyancy','spring_tension'))
        for item in (vessel,buoy,spring):
            if item['status'] != 'conditional':
                return dict(out,reason=item['reason'])
        if spring['post_release']['status']!='conditional':
            raise ValueError
        data = _mechanics(report,series,source)
        f = report['fluid_consistency'].get('fluid') or {}
        temp = _temperature(source['density_input'],source.get('temperature_u_C'),f.get('reference_C'))
    except (KeyError, TypeError, ValueError, ArithmeticError, IndexError):
        return dict(out,reason='Check original rows, measured equilibrium, setup, spring and density on this release.')
    missing = ['No temperature law for density or viscosity. Their ranges are conditional on the recorded state.',
               'Wall, end, attachment and model discrepancy are unquantified.']
    try:
        fluid = _fluid(report,series,source,temp,data['inputs'])
    except (KeyError, TypeError, ValueError, ArithmeticError, IndexError):
        fluid = dict(status='withheld',reason='Check matching temperature, reference, density and speed evidence.')
    if 'fixed' in fluid:
        missing.append('The flow index, time scale and reference rate have no supplied uncertainty.')
    try:
        models = _models(report,series,data)
    except (KeyError, TypeError, ValueError, ArithmeticError, IndexError):
        models = dict(status='withheld',reason='Check matching force rows, inertia and energy coefficients.')
    status = 'conflict' if models['status']=='conflict' else 'conditional'
    return dict(out,**data,status=status,temperature=temp,fluid=fluid,models=models,missing=missing,
                reason='One input at a time shows sensitivity. The joint range varies all listed inputs together.')
