"""Mechanical energy balance on rechecked ruler turns. Independent of M2 magnetic integrals."""
import numpy as np

from . import linear_damping as linear, selection


VERSION = 'M8.5B-energy-1'
LIMITS = dict(max_rows=selection.MAX_ROWS,min_half_intervals=8,max_grid_change=.10,
              max_relative_residual=.20,max_coefficient_spread=linear.LIMITS['max_rate_difference'])


def _loss_range(first, last, stiffness):
    """Keep the same spring stiffness at both ends, including when loss can be negative."""
    low = first[0]**2-last[1]**2
    high = first[1]**2-last[0]**2
    values = [.5*k*delta for k in stiffness for delta in (low,high)]
    return [min(values),max(values)]


def _speed_integral(t, x, turns, u):
    # Integrating squared secant speed uses every recorded interval, not a smoothed grid.
    dt = np.diff(t)
    speed = np.diff(x)/dt
    fine = np.add.reduceat(speed**2*dt,turns[:-1])
    coarse = []
    for a,b in zip(turns,turns[1:]):
        keep = np.r_[np.arange(a,b,2),b]
        coarse.append(float(np.sum(np.diff(x[keep])**2/np.diff(t[keep]))))
    total = float(fine.sum())
    change = abs(total-sum(coarse))
    # For errors |e_i| <= u, expand sum (dx + de)^2/dt. Collect the linear
    # term by shared row before taking absolute values. A common zero shift cancels.
    first = 2*u*np.abs(np.diff(np.r_[0.,speed,0.])).sum()
    second = 4*u*u*np.sum(1/dt)
    bounds = [max(0.,total-first-change),total+first+second+change]
    return fine,coarse,total,bounds,change


def _balance(loss, integral, c):
    predicted = c*integral
    residual = loss-predicted
    return dict(coefficient_N_s_m=c,predicted_J=predicted.sum(),
                residual_rms_J=np.sqrt(np.mean(residual**2)),
                relative_residual=np.linalg.norm(residual)/np.linalg.norm(loss),
                residuals_J=residual.tolist())


def _run(index, ref, base, weak, series, sid):
    a,b = ref['start'],ref['stop']
    out = dict(linear_run=index,start=a,stop=b,status='withheld')
    if ref['status']!='conditional':
        return dict(out,status=ref['status'],reason=ref['reason'])
    setup = base['setup']
    check = linear._coefficient(setup,sid,ref['half_log_loss'],ref['half_period_s'],
                                ref['half_log_loss_range'],ref['half_period_range_s'])
    if check['status']!='conditional':
        return dict(out,status=check['status'],reason=check['reason'])
    if b-a>LIMITS['max_rows']:
        return dict(out,reason='The energy comparison supports at most 4,096 consecutive rows.')
    ticks = series['tick_us'][a:b]
    t = (ticks-ticks[0])*1e-6
    x = (series['displacement_mm'][a:b]-base['equilibrium_mm'])*.001
    turns = np.asarray(ref['turn_rows'],dtype=int)-a
    out.update(observations=b-a,elapsed_s=float(t[-1]),first_tick_us=int(ticks[0]),
               last_tick_us=int(ticks[-1]),swings=len(turns)-1)
    if (turns[0]!=0 or turns[-1]!=len(t)-1 or not np.isfinite(x).all()
            or any(t[j]-t[i]<LIMITS['min_half_intervals']*np.diff(t[i:j+1]).max()
                   for i,j in zip(turns,turns[1:]))):
        return dict(out,reason='Need complete half-swings with at least eight sample spacings each.')

    # F = -kx about measured equilibrium. Negligible kinetic energy at an ideal turn.
    k,ku = setup['k_Nm'],setup['k_u_Nm']
    stiffness = [k-ku,k+ku]
    u = base['uncertainty_mm']*.001
    height = abs(x[turns])
    # Allow a ruler shift at the turn and at zero, plus the largest adjacent height change.
    variation = np.maximum(abs(x[turns]-x[np.maximum(0,turns-1)]),
                           abs(x[turns]-x[np.minimum(len(x)-1,turns+1)]))
    tolerance = 2*u+variation
    bounds = np.column_stack((np.maximum(0.,height-tolerance),height+tolerance))
    stored = .5*k*height**2
    loss = -np.diff(stored)
    net = float(stored[0]-stored[-1])
    interval = _loss_range(bounds[0],bounds[-1],stiffness)
    integral,coarse,total,qbounds,change = _speed_integral(t,x,turns,u)
    if not np.isfinite(total) or total<=0:
        return dict(out,reason='No resolved squared-speed integral.')
    evidence = []
    for i,(start,end) in enumerate(zip(turns,turns[1:])):
        limits = _loss_range(bounds[i],bounds[i+1],stiffness)
        status = 'loss' if limits[0]>0 else 'growth' if limits[1]<0 else 'unresolved'
        evidence.append(dict(start=int(a+start),stop=int(a+end+1),elapsed_s=float(t[end]-t[start]),
                             loss_J=loss[i],loss_range_J=limits,status=status,
                             speed_integral_m2_s=integral[i],alternate_m2_s=coarse[i]))
    out.update(first_J=stored[0],last_J=stored[-1],net_loss_J=net,loss_range_J=interval,
               speed_integral_m2_s=total,integral_range_m2_s=qbounds,relative_grid_change=change/total,
               unresolved=sum(g['status']=='unresolved' for g in evidence),
               turns=[dict(row=int(a+j),tick_us=int(ticks[j]),position_m=x[j],
                           height_range_m=bounds[i].tolist(),spring_J=stored[i]) for i,j in enumerate(turns)],
               half_swings=evidence,convergence='direct')
    if any(g['status']=='growth' for g in evidence):
        return dict(out,status='conflict',reason='A rise in turn energy exceeds the uncertainty screen.')
    if interval[0]<=0:
        return dict(out,reason='The net loss is unresolved under the ruler and stiffness checks.')
    if change>LIMITS['max_grid_change']*total or qbounds[0]<=0:
        return dict(out,reason='Squared speed is too sensitive to row spacing or ruler uncertainty.')

    # Same clock and same supports for the independent energy balance and reference work.
    comparisons = dict(turn=_balance(loss,integral,check['value']))
    if weak['status']=='conditional' and (weak['start'],weak['stop'])==(a,b):
        comparisons['weak'] = _balance(loss,integral,weak['coefficient_N_s_m'])
    out.update(comparisons=comparisons,weak_status=weak['status'])
    if base['status']=='conflict' or weak['status']=='conflict':
        return dict(out,status='conflict',reason='Conflicting oscillator evidence. Keep local energy changes separate.')
    c = net/total
    fit = _balance(loss,integral,c)
    out.update(residual_rms_J=fit['residual_rms_J'],relative_residual=fit['relative_residual'])
    if fit['relative_residual']>LIMITS['max_relative_residual']:
        return dict(out,reason='One viscous coefficient leaves excessive half-swing residuals.')
    if any(abs(c/model['coefficient_N_s_m']-1)>LIMITS['max_coefficient_spread'] for model in comparisons.values()):
        return dict(out,status='conflict',reason='The energy balance disagrees with the oscillator estimates.')
    return dict(out,status='conditional',reason='Total equivalent loss assuming a linear spring and free motion.',
                coefficient_N_s_m=c,coefficient_range_N_s_m=[interval[0]/qbounds[1],interval[1]/qbounds[0]],
                residuals_J=fit['residuals_J'])


def compare(report, series):
    """Reuse only displacement and spring evidence already bound to this physical trial."""
    base,weak = report['linear_damping'],report['weak_form']
    out = dict(version=VERSION,qualified=False,status='withheld',limits=LIMITS.copy(),runs=[],run_count=0,
               model='F = -kx about measured equilibrium. Negligible speed at turns. No external work.')
    if not base['runs']:
        return dict(out,reason=base['reason'])
    setup = base['setup'] or {}
    out.update(revision=base['revision'],setup=setup.get('setup'),k_Nm=setup.get('k_Nm'),
               k_u_Nm=setup.get('k_u_Nm'),release_row=base['release_row'],
               uncertainty_mm=base['uncertainty_mm'],equilibrium_mm=base['equilibrium_mm'])
    runs = out['runs']
    for i,ref in enumerate(base['runs']):
        runs.append(_run(i,ref,base,weak['runs'][i],series,report['ruler']['setup']))
    out['run_count'] = len(runs)
    coefficients = [g['coefficient_N_s_m'] for g in runs if g['status']=='conditional']
    if (base['status']=='conflict' or weak['status']=='conflict' or any(g['status']=='conflict' for g in runs)
            or len(coefficients)>1 and np.ptp(coefficients)>LIMITS['max_coefficient_spread']*np.median(coefficients)):
        return dict(out,status='conflict',reason='Incompatible results. No combined energy or coefficient.')
    if not coefficients:
        return dict(out,reason='No stretch supports a single energy-based coefficient. See the local checks.')
    return dict(out,status='conditional',reason='Each stretch is separate. Total loss includes all damping mechanisms.')


def preview(result):
    runs = []
    for g in result['runs'][:12]:
        item = {k:v for k,v in g.items() if k not in ('turns','half_swings','residuals_J','comparisons')}
        if 'comparisons' in g:
            item['comparisons'] = {name:{k:v for k,v in model.items() if k!='residuals_J'}
                                   for name,model in g['comparisons'].items()}
        runs.append(item)
    return dict(result,runs=runs)
