"""Interpret documented reference behavior on a signed release. Never fit a law from damping."""
import math

VERSION = 'M8.5C-rheology-1'


def declaration(data, kind, role):
    """Optional immutable campaign evidence. Old campaigns keep their original content."""
    if data is None:
        return None
    if kind != 'known' or not isinstance(data,dict) or data.get('law') not in ('newtonian','rate_dependent'):
        raise ValueError('Use a known fluid and select a supported reference law.')
    evidence = data.get('evidence')
    if not isinstance(evidence,str) or not 0 < len(evidence.strip()) <= 500:
        raise ValueError('Identify the independent flow curve or certificate and its conditions.')
    model = data['law']=='rate_dependent'
    keys = {'rate_min_s','rate_max_s'}
    if model:
        keys.update(('reference_rate_s','index','tau_s'))
    if set(data) != keys | {'law','evidence'}:
        raise ValueError('Check the required fields and units for the selected reference law.')
    if any(type(data[k]) not in (int,float) or not math.isfinite(data[k]) for k in keys):
        raise ValueError('Enter finite numbers for the rate range and all applicable parameters.')
    low,high = data['rate_min_s'],data['rate_max_s']
    if not 0 <= low < high:
        raise ValueError('Enter a nonnegative minimum rate and a larger maximum in 1/s.')
    if model:
        if role != 'diagnostic':
            raise ValueError('Rate-dependent references are restricted to diagnostic campaigns.')
        if not low <= data['reference_rate_s'] <= high:
            raise ValueError('The rate of the reference viscosity must lie inside the documented range.')
        if data['index'] <= 0 or data['index']==1 or data['tau_s'] <= 0:
            raise ValueError('Use a positive index different from one and a positive time scale in seconds.')
    return dict(data,evidence=evidence.strip())


def unavailable(reason):
    return dict(version=VERSION,status='withheld',qualified=False,reason=reason)


def unknown(fluid):
    message = ('An empirical sample estimate cannot establish flow behavior or a rate-specific viscosity.'
               if fluid.get('basis')=='empirical sample estimate' else
               'A single reference value cannot establish flow behavior. Any constant-viscosity comparison assumes it.')
    return dict(version=VERSION,status='unknown',qualified=False,reason=message)


def _factor(law, rate):
    # Normalize the MathLab speed-dependent law at the documented reference rate.
    # The entered reference viscosity need not be the zero-rate limit.
    tau = law['tau_s']
    ratio = math.hypot(1.,tau*rate)/math.hypot(1.,tau*law['reference_rate_s'])
    return ratio**(law['index']-1)


def interpret(report, series, source, fluid, motion):
    """Screen the whole speed/radius sensitivity range against the independent evidence."""
    if 'rheology' not in fluid:
        return unknown(fluid)
    try:
        ruler = report['ruler']
        sample,rig = source['density_input'],source['sphere_setup']
        law = declaration(fluid['rheology'],sample['kind'],fluid['campaign_role'])
        if (not law or fluid['basis']!='independent reference' or not fluid['record'] or not fluid['campaign']
                or sample['trial'] != source['name'] or sample['experiment'] != source['experiment_id']
                or sample['kind'] != source['experiment_kind'] or sample['revision'] != ruler['revision']
                or any(fluid[k]!=sample[k] for k in ('setup','density_kg_m3','density_u_kg_m3','temperature_C','temperature_pair_C'))
                or rig['setup'] != fluid['setup'] or ruler['setup'] != fluid['setup']
                or motion['ruler_revision'] != ruler['revision'] or not source['session_complete']
                or ruler['coordinate'] != 'mm from equilibrium, positive down' or not series['observed'].all()
                or motion['ruler_u_mm'] != ruler['uncertainty_mm'] or motion['start'] != report['release_row']
                or motion['stop'] != report['rows'] or motion['stop'] != len(series['displacement_mm'])
                or motion['diameter_mm'] != rig['sphere_diameter_mm'] or motion['diameter_u_mm'] != rig['length_u_mm']):
            raise ValueError
        start,end = fluid['temperature_pair_C']
        if (not all(math.isfinite(v) for v in (start,end,fluid['reference_C']))
                or (start+end)/2 != fluid['temperature_C'] or abs(start-end) > .5
                or max(abs(v-fluid['reference_C']) for v in (start,end)) > .5):
            return unavailable('Both probe readings must be within 0.5 °C of the reference and each other.')
        speed = motion['speed_m_s']
        slow,fast = motion['speed_range_m_s']
        d,dd = motion['diameter_mm'],motion['diameter_u_mm']
        if not (0 < slow <= speed <= fast < math.inf and 0 < dd < d < math.inf
                and math.isclose(d/2000,rig['radius_m'])):
            raise ValueError
        rate = 2000*speed/d
        low,high = 2000*slow/(d+dd),2000*fast/(d-dd)
        context = dict(version=VERSION,qualified=False,rate_proxy_per_s=rate,rate_range_per_s=[low,high],
                       start=motion['start'],stop=motion['stop'],temperature_C=fluid['temperature_C'],
                       proxy='Characteristic speed divided by sphere radius. Local shear rate is unmeasured.')
        if low < law['rate_min_s'] or high > law['rate_max_s']:
            return dict(context,status='withheld',reason='The rate sensitivity extends outside the documented range.')
        mu,dm = fluid['dynamic_cP'],fluid['dynamic_u_cP']
        if law['law']=='newtonian':
            return dict(context,status='newtonian',dynamic_cP=mu,dynamic_range_cP=[mu-dm,mu+dm],
                        reason='The independent reference documents constant viscosity over this rate range.')
        factors = [_factor(law,v) for v in (low,rate,high)]
        bounds = [(mu-dm)*min(factors),(mu+dm)*max(factors)]
        value = mu*factors[1]
        if not 0 < bounds[0] <= value <= bounds[1] < math.inf:
            raise ValueError
        return dict(context,status='apparent',dynamic_cP=value,dynamic_range_cP=bounds,
                    response='shear thinning' if law['index']<1 else 'shear thickening',
                    reason='Model-dependent value at the characteristic rate. The supplied index and time scale are held fixed.')
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return unavailable('Check that the documented law, trial, ruler, temperature and motion inputs agree.')
