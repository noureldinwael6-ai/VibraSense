"""Local identifiability checks. Keep the observed loss and steady reference experiments separate."""
import math

from . import energy_loss, linear_damping, mechanical_loss, physical_uncertainty, sphere_drag

VERSION = 'M8.5C-identifiability-1'
EXPONENT = .687  # Schiller–Naumann branch of engines.mathlab.forward.drag_correction


def _partition(total):
    """The two linear damping columns are identical for every speed and every turn."""
    c = total['value']
    lo,hi = total['range']
    if not 0 < lo <= c <= hi < math.inf:
        raise ValueError
    # Deliberately small test shares, never estimates of the true allocation.
    examples = []
    for share in (.01,.02):
        fluid = share*c
        background = c-fluid
        examples.append(dict(fluid_share=share,fluid_N_s_m=fluid,background_N_s_m=background,
                             fixed_background_gain=1/share,zero_possible_at_fixed_background=bool(background>=lo)))
    return dict(status='ambiguous',total_N_s_m=total,rank=1,parameters=2,
                zero_possible_share=(c-lo)/c,examples=examples,
                reason='Mechanical and fluid resistance both multiply speed. Changing their split leaves the '
                       'same total force at every row. Small fluid contributions are especially hard to resolve.')


def _contrast(flow):
    """Two steady forward scenarios at one speed. No use of any measured cycle loss."""
    speed,d,rho,mu,re = sphere_drag._scales(flow)
    if flow['status']!='conditional' or flow['fluid']['basis']!='independent reference' or re[2] > sphere_drag.MAX_RE:
        raise ValueError
    # Compare mu with 2*mu. Both are on the same supported finite-Re branch.
    # F/U increases in all four inputs. Divide each force by its OWN speed endpoint.
    cases = []
    for multiplier in (1.,2.):
        viscosity = [m*multiplier for m in mu]
        numbers = [v/multiplier for v in re]
        model = sphere_drag._benchmark(speed,d,rho,viscosity,numbers)
        low,high = model['finite_range_N']
        cases.append(dict(viscosity_ratio=multiplier,coefficient_N_s_m=model['finite_N']/speed[1],
                          range_N_s_m=[low/speed[0],high/speed[2]],
                          reynolds_range=[numbers[0],numbers[2]]))
    first,second = cases
    # An outer envelope diagnostic. Shared inputs are held together in the exact counterexample below.
    fixed = 'separated' if first['range_N_s_m'][1] < second['range_N_s_m'][0] else 'overlap'
    # With C = b + s*3*pi*D*mu*(1 + .15*Re**p), only the intercept and the
    # |U|**p coefficient are independent. Match both with nonnegative backgrounds.
    scale = 2**(EXPONENT-1)
    background = 3*math.pi*(d[1]/1000)*(mu[1]/1000)*(2**EXPONENT-1)
    paired = [dict(viscosity_ratio=1.,drag_scale=1.,background_N_s_m=background,
                   total_N_s_m=background+first['coefficient_N_s_m']),
              dict(viscosity_ratio=2.,drag_scale=scale,background_N_s_m=0.,
                   total_N_s_m=scale*second['coefficient_N_s_m'])]
    if not math.isclose(paired[0]['total_N_s_m'],paired[1]['total_N_s_m'],rel_tol=1e-12):
        raise ValueError

    def amplification(number):
        # d log(mu) / d log(F/U) at fixed speed, geometry, density and unit scale, b=0.
        x = .15*number**EXPONENT
        return (1+x)/(1+(1-EXPONENT)*x)

    return dict(status='ambiguous',fixed_scale=fixed,scenarios=cases,
                matched_range_N_s_m=[scale*c for c in second['range_N_s_m']],
                inverse_gain=amplification(re[1]),inverse_gain_range=[amplification(re[i]) for i in (0,2)],
                free_parameters=3,independent_terms=2,matched=paired,
                reason='With unknown linear background and drag scale, even twice the viscosity can give '
                       'the same steady resistance throughout the supported speed range.')


def _steady(report, data, source, series):
    flow = report['fluid_consistency']
    fluid = data['fluid']
    if fluid['status']!='conditional':
        return dict(status='withheld',reason=fluid['reason'])
    if fluid['behavior']=='apparent':
        return dict(status='withheld',reason='A rate-dependent reference cannot support the constant-viscosity test.')
    if fluid['basis']!='independent reference':
        return dict(status='withheld',reason='A sample estimate cannot serve as its own independent reference.')
    drag = report['sphere_drag']
    if drag['status']!='conditional':
        return dict(status='withheld',reason=drag['reason'])
    f = flow['fluid']
    temperature = physical_uncertainty._temperature(source['density_input'],source['temperature_u_C'],f['reference_C'])
    if (source['experiment_kind']!='known' or temperature['status']!='conditional' or data['temperature']!=temperature
            or fluid!=physical_uncertainty._fluid(report,series,source,data['temperature'],data['inputs'])
            or drag!=sphere_drag.compare(flow,report['linear_damping'])
            or fluid['behavior'] not in ('newtonian','unknown')):
        raise ValueError
    motion = flow['motion']
    return dict(_contrast(flow),start=motion['start'],stop=motion['stop'],campaign=f['campaign'],record=f['record'],
                behavior=fluid['behavior'],speed_m_s=motion['speed_m_s'],speed_range_m_s=motion['speed_range_m_s'],
                scope='Hypothetical Newtonian fluids at the reviewed speed. The second fluid and both backgrounds '
                      'are examples. No steady force has been applied to the oscillation.')


def _checked_interval(report, series, source, data):
    """Recheck the original rows and loss inputs for the one timing-supported linear interval."""
    models = data['models']
    i = models['linear_run']
    if type(i) is not int or i < 0:
        raise ValueError
    base,energy,losses,balance = (report[key] for key in
                                 ('linear_damping','energy_loss','mechanical_loss','force_balance'))
    g, = balance['runs']
    turn = base['runs'][i]
    weak = report['weak_form']['runs'][i]
    evidence = energy['runs'][i]
    friction, = [r for r in losses['runs'] if r['linear_run']==i]
    support = ('linear_damping','energy_loss','weak_form','confinement','buoyancy','spring_tension')
    if (not source['input_hashes_match'] or source['origin']!='physical' or not source['accepted']
            or source['kind']!='buffered' or source['experiment_kind'] not in ('known','blind','unknown')
            or any(report[key]['status']!='conditional' for key in support)):
        raise ValueError
    if (data['version']!=physical_uncertainty.VERSION or data['status']!=balance['status']
            or models['status']!=g['status'] or g['linear_run']!=i or g['timing']['status']!='conditional'
            or not g['inertia_overlap'] or not g['loss_overlap'] or friction['status']!='ambiguous'
            or g['isolated']['status']!=g['status'] or weak['status']!='conditional'
            or any(r[key]!=g[key] for r in (weak,friction) for key in ('start','stop','linear_run'))
            or friction['friction_N'][0]!=0 or losses['dry_correction_N_s_m'] is not None
            or losses['fluid_loss_N_s_m'] is not None):
        raise ValueError
    coefficient = linear_damping._coefficient(base['setup'],data['setup'],turn['half_log_loss'],turn['half_period_s'],
                                              turn['half_log_loss_range'],turn['half_period_range_s'])
    if (coefficient!=turn['coefficient'] or coefficient['status']!='conditional'
            or any(data[key]!=v for key,v in physical_uncertainty._mechanics(report,series,source).items())
            or models!=physical_uncertainty._models(report,series,data)
            or evidence!=energy_loss._run(i,turn,base,weak,series,data['setup'])
            or losses!=mechanical_loss.compare(report,series,source)):
        raise ValueError
    return g


def compare(report, series, source):
    out = dict(version=VERSION,status='withheld',qualified=False,dynamic_cP=None,kinematic_cSt=None,
               scope='This release alone cannot supply a unique viscosity. Independent calibration remains separate.')
    try:
        data,balance = report['physical_uncertainty'],report['force_balance']
        if data['status']=='withheld':
            return dict(out,reason=data['reason'])
        models = data['models']
        competing = [key for key in ('nonlinear_damping','history_damping','nonlinear_inverse','restoring_force',
                                     'mechanical_loss') if report[key]['status'] in ('conditional','conflict')]
        if competing or any(report[key]['status']=='conflict' for key in
                            ('weak_form','history_force','linear_damping','energy_loss','likelihood')):
            return dict(out,status='conflict',reason='Competing motion or force evidence. Keep those fits separate.')
        if 'timing' not in models or len(balance['runs'])!=1:
            return dict(out,status='conflict' if balance['status']=='conflict' else 'withheld',reason=models['reason'])
        g = balance['runs'][0]
        if g['timing']['status']=='conflict' or not g['inertia_overlap'] or not g['loss_overlap']:
            return dict(out,status='conflict',reason='Timing, inertia or loss evidence disagrees on these rows.')
        g = _checked_interval(report,series,source,data)
        linear = _partition(g['energy_total_N_s_m'])
    except (KeyError, TypeError, ValueError, IndexError, ArithmeticError):
        return dict(out,reason='Check original observations, signed ruler, energy and force evidence on matching rows.')
    try:
        steady = _steady(report,data,source,series)
    except (KeyError, TypeError, ValueError, IndexError, ArithmeticError):
        steady = dict(status='withheld',reason='Check matching reference, temperature, speed and drag evidence.')
    conflict = g['isolated']['status']=='conflict'
    return dict(out,status='conflict' if conflict else 'ambiguous',setup=data['setup'],revision=data['revision'],
                linear_run=g['linear_run'],start=g['start'],stop=g['stop'],first_tick_us=g['first_tick_us'],
                last_tick_us=g['last_tick_us'],provisional=models['provisional'],outside_calibration=data['outside_calibration'],
                linear=linear,steady=steady,isolated_status=g['isolated']['status'],
                reason=('The isolated inertia conflicts with the timing comparison. Only the timing model is examined.'
                        if conflict else 'The timing model determines only a combined linear loss.'),
                next_step='Independently constrain mechanical loss and fluid drag under matching conditions. '
                          'An air release alone includes air resistance.')
