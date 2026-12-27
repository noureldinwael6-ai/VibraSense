"""Weak linear-oscillator estimate from retained displacement, without differentiating samples."""
import math

import numpy as np

from . import linear_damping as linear, selection


VERSION = 'M8.5B-weak-1'
LIMITS = dict(min_turns=7,min_samples_per_cycle=16,max_rows=selection.MAX_ROWS,
              max_condition=100.,max_relative_residual=.05,
              max_rate_difference=linear.LIMITS['max_rate_difference'],
              max_frequency_difference=linear.LIMITS['max_frequency_difference'])


def _weights(t):
    """Trapezoidal weights for the two tests and their first two time derivatives."""
    duration = t[-1]-t[0]
    scale = 2/duration
    z = scale*(t-t[0])-1
    z[0],z[-1] = -1.,1.
    p = 2*math.pi
    wave = np.array([np.cos(p*z),np.sin(p*z)])
    rotated = np.array([-wave[1],wave[0]])
    v = 1-z*z
    w,dw,ddw = v**4,-8*z*v**3,8*v**2*(7*z*z-1)
    tests = np.array([w*wave,
                      scale*(dw*wave+p*w*rotated),
                      scale**2*((ddw-p*p*w)*wave+2*p*dw*rotated)])
    dt = np.diff(t)
    area = .5*(np.r_[0.,dt]+np.r_[dt,0.])
    return tests*(area/(area@w))


def _solve(moments):
    """Solve -2 <x,phi'> beta + <x,phi> omega_0² = -<x,phi''> by scaled SVD."""
    design = np.column_stack((-2*moments[:,1],moments[:,0]))
    scale = np.linalg.norm(design,axis=0)
    if not np.all(np.isfinite(scale)) or np.any(scale==0):
        raise ValueError('Displacement does not excite both terms.')
    left,singular,right = np.linalg.svd(design/scale,full_matrices=False)
    if singular[-1]<=0 or singular[0]>LIMITS['max_condition']*singular[-1]:
        raise ValueError('The weak equations cannot separate damping and stiffness.')
    inverse = ((right.T/singular)@left.T)/scale[:,None]
    theta = -inverse@moments[:,2]
    residual = design@theta+moments[:,2]
    return theta,residual,float(singular[0]/singular[-1]),design,inverse


def _sensitivity(parts, theta, residual, design, inverse, n, uncertainty):
    """Differentiate the least-squares equations, including the displacement-dependent design."""
    beta,stiffness = theta
    gradient = np.zeros((2,n))
    for j,(a,b,weights) in enumerate(parts):
        rows = slice(2*j,2*j+2)
        w,dw,ddw = weights
        kernel = ddw-2*beta*dw+stiffness*w
        gradient[:,a:b] += design[rows].T@kernel
        gradient[0,a:b] -= 2*(residual[rows]@dw)
        gradient[1,a:b] += residual[rows]@w
    # Combine shared rows before taking absolute values. The measured zero can shift separately.
    influence = -(inverse@inverse.T)@gradient
    return uncertainty*(np.abs(influence).sum(axis=1)+np.abs(influence.sum(axis=1)))


def _run(index, reference, base, series, sid):
    start,stop = reference['start'],reference['stop']
    result = dict(linear_run=index,start=start,stop=stop,status='withheld')
    if reference['status']!='conditional':
        return dict(result,status=reference['status'],reason=reference['reason'])
    # A global conflict can suppress the combined coefficient. Recheck each local setup.
    setup = base['setup']
    check = linear._coefficient(setup,sid,reference['half_log_loss'],reference['half_period_s'],
                                reference['half_log_loss_range'],reference['half_period_range_s'])
    if check['status']!='conditional':
        return dict(result,status=check['status'],reason=check['reason'])
    turns = np.asarray(reference['turn_rows'],dtype=int)-start
    ticks = series['tick_us'][start:stop]
    t = (ticks-ticks[0])*1e-6
    x = series['displacement_mm'][start:stop]-base['equilibrium_mm']
    u = base['uncertainty_mm']
    result.update(observations=len(t),elapsed_s=float(t[-1]),first_tick_us=int(ticks[0]),
                  last_tick_us=int(ticks[-1]),turn_beta_per_s=reference['beta_per_s'],
                  turn_natural_rad_s=reference['natural_rad_s'])
    if len(turns)<LIMITS['min_turns'] or len(x)>LIMITS['max_rows']:
        return dict(result,reason='Need three observed cycles in at most 4,096 consecutive rows.')
    parts,full,coarse = [],[],[]
    # Each pair of tests spans four consecutive half-swings. Adjacent windows overlap.
    for a,last in zip(turns,turns[4:]):
        b = last+1
        local = t[a:b]
        if (local[-1]-local[0]) < 2*LIMITS['min_samples_per_cycle']*np.max(np.diff(local)):
            return dict(result,reason='Need at least sixteen sample spacings per cycle in every window.')
        weights = _weights(local)
        parts.append((a,b,weights))
        full.append((weights@x[a:b]).T)
        sub = np.r_[np.arange(a,last,2),last]
        coarse.append((_weights(t[sub])@x[sub]).T)
    moments = np.vstack(full)
    if np.sqrt(np.mean(moments[:,0]**2))<=u:
        return dict(result,reason='Integrated displacement does not resolve the ruler uncertainty.')
    try:
        theta,residual,condition,design,inverse = _solve(moments)
        alternate,_,coarse_condition,_,_ = _solve(np.vstack(coarse))
        # Compare equal groups of windows. Overlap makes this a stability check only.
        count = len(parts)//2
        early = _solve(moments[:2*count])[0]
        late = _solve(moments[-2*count:])[0]
    except ValueError as exc:
        return dict(result,convergence='failed',reason=str(exc))
    except np.linalg.LinAlgError:
        return dict(result,convergence='failed',reason='The weak-form decomposition did not converge.')
    beta,kappa = theta
    rms = float(np.sqrt(np.mean(residual**2)))
    normalizer = np.linalg.norm(moments[:,2])
    if not normalizer or not np.isfinite([*theta,*alternate,*early,*late,rms,normalizer]).all():
        return dict(result,convergence='failed',reason='The integrated motion is unresolved.')
    result.update(convergence='direct',condition=condition,coarse_condition=coarse_condition,
                  group_windows=count,group_beta_per_s=[early[0],late[0]],
                  window_count=len(parts),residual_rms_mm_s2=rms,
                  relative_residual=float(np.linalg.norm(residual)/normalizer),
                  windows=[dict(start=int(start+a),stop=int(start+b),elapsed_s=float(t[b-1]-t[a]),
                                moments=m.tolist(),residuals_mm_s2=residual[2*j:2*j+2].tolist())
                           for j,((a,b,_),m) in enumerate(zip(parts,full))])
    if result['relative_residual']>LIMITS['max_relative_residual']:
        return dict(result,reason='Integrated residuals exceed 5% of the second-derivative test norm.')
    if beta<=0 or kappa<=beta**2:
        return dict(result,reason='The weak solution does not support positive underdamped motion.')
    if (min(early[0],late[0])<=0 or
            abs(early[0]-late[0])>LIMITS['max_rate_difference']*(early[0]+late[0])/2):
        return dict(result,status='conflict',reason='Early and late windows do not support one positive decay rate.')
    quadrature = abs(theta-alternate)
    ruler = _sensitivity(parts,theta,residual,design,inverse,len(x),u)
    db,dk = quadrature+ruler
    result.update(quadrature_change=quadrature.tolist(),ruler_sensitivity=ruler.tolist())
    if (not np.isfinite([db,dk]).all() or beta<=db or kappa-dk<=(beta+db)**2):
        return dict(result,reason='Ruler or quadrature sensitivity leaves the oscillator parameters unresolved.')
    omega = math.sqrt(kappa)
    result.update(beta_per_s=beta,beta_range_per_s=[beta-db,beta+db],natural_rad_s=omega,
                  natural_range_rad_s=[math.sqrt(kappa-dk),math.sqrt(kappa+dk)])
    if (abs(beta/reference['beta_per_s']-1)>LIMITS['max_rate_difference']
            or abs(omega/reference['natural_rad_s']-1)>LIMITS['max_frequency_difference']):
        return dict(result,status='conflict',reason='Weak and turn estimates disagree on these rows.')
    if base['status']=='conflict':
        return dict(result,status='conflict',reason='Local comparison only. Conflicting ruler evidence prevents a coefficient.')
    k,ku = setup['k_Nm'],setup['k_u_Nm']
    if k/kappa<setup['mass_kg']:
        return dict(result,status='conflict',reason='Inferred inertia is below the measured moving mass.')
    return dict(result,status='conditional',reason='Local linear loss under constant stiffness and effective inertia.',
                implied_mass_kg=k/kappa,coefficient_N_s_m=2*k*beta/kappa,
                coefficient_range_N_s_m=[2*(k-ku)*(beta-db)/(kappa+dk),2*(k+ku)*(beta+db)/(kappa-dk)])


def compare(report, series):
    """The signed ruler and linear comparison own the observation and release gates."""
    base = report['linear_damping']
    out = dict(version=VERSION,qualified=False,status='withheld',limits=LIMITS.copy(),
               test_functions='(1-z²)^4 times cos(2πz) and sin(2πz), z from -1 to 1',
               quadrature='Observed trapezoids normalized by taper area. Repeat on alternate rows and both endpoints.',
               moment_units=['mm','mm/s','mm/s²'],parameter_units=['1/s','1/s²'],runs=[],run_count=0)
    if not base['runs']:
        return dict(out,reason=base['reason'])
    out.update(revision=base['revision'],uncertainty_mm=base['uncertainty_mm'],
               equilibrium_mm=base['equilibrium_mm'],release_row=base['release_row'])
    runs = out['runs']
    for i,g in enumerate(base['runs']):
        runs.append(_run(i,g,base,series,report['ruler']['setup']))
    out['run_count'] = len(runs)
    if base['status']=='conflict' or any(g['status']=='conflict' for g in runs):
        return dict(out,status='conflict',reason='Conflicting mechanical evidence. Keep the stretches separate.')
    supported = [g for g in runs if g['status']=='conditional']
    if not supported:
        return dict(out,reason='No stretch supports a weak estimate. See the local checks.')
    for key,limit in [('beta_per_s','max_rate_difference'),('natural_rad_s','max_frequency_difference')]:
        values = [g[key] for g in supported]
        if np.ptp(values)>LIMITS[limit]*np.median(values):
            return dict(out,status='conflict',reason='Weak estimates differ across stretches. Keep them separate.')
    return dict(out,status='conditional',reason='Signed displacement only. Each stretch is evaluated separately.')


def preview(result):
    return dict(result,runs=[{k:v for k,v in g.items() if k!='windows'} for g in result['runs'][:12]])
