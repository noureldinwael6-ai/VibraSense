"""Compare relaxation models on one observed return without changing the selected tail."""
import math

import numpy as np
from scipy.optimize import least_squares

from . import acquisition, selection
from .preprocessing import PARAMETERS


VERSION = 'M8.5B-relaxation-1'
LIMITS = dict(max_rows=selection.MAX_ROWS,min_rows=60,min_slow_times=2.,min_fast_ticks=4.,
              max_tail_fraction=.05,max_rms_scales=2.,max_start_spread=.03,
              max_evaluations=selection.LIMITS['max_fit_steps'],max_condition=selection.LIMITS['max_condition'],
              max_correlation=selection.LIMITS['max_residual_correlation'],min_aicc_gain=6.,min_relative_gain=.20)


def _return_check(y,u):
    if not np.isfinite(y).all() or not math.isfinite(u) or u<=0 or y[0]<20*u:
        return 'Need a resolved initial excursion and a positive uncertainty scale.'
    if abs(np.median(y[-10:]))>LIMITS['max_tail_fraction']*y[0]:
        return 'The observed return does not reach the final 5% of its initial excursion.'
    if np.min(y)<-4*u or np.max(y-np.minimum.accumulate(y))>max(.04*y[0],8*u):
        return 'A reversal or overshoot contradicts a monotone return.'


def _ruler(report,series,a,b):
    # The linear screen adds these fields only after rechecking the entire recording.
    base = report['linear_damping']
    out = dict(status='withheld',unit='mm')
    if not base.get('revision'):
        return dict(out,reason=base['reason'])
    if report['recovery']['mechanical_sections']:
        return dict(out,status='conflict',reason='Ruler turns contradict a single monotone return.')
    setup = base['setup']
    if not setup or setup.get('setup')!=report['ruler']['setup']:
        return dict(out,reason='Need spring and mass measurements from the same ruler setup.')
    k,ku,m,mu = [setup.get(key) for key in ('k_Nm','k_u_Nm','mass_kg','mass_u_g')]
    if not all(type(v) in (int,float) and math.isfinite(v) for v in (k,ku,m,mu)) or not k>ku>=0 or not m>mu/1000>0:
        return dict(out,reason='Unresolved spring stiffness, moving mass or uncertainty.')
    z = series['displacement_mm'][a:b]-base['equilibrium_mm']
    sign = 1 if z[0]>=0 else -1
    reason = _return_check(sign*z,base['uncertainty_mm'])
    if reason:
        return dict(out,reason=reason)
    return dict(out,status='ready',revision=base['revision'],equilibrium_mm=base['equilibrium_mm'],
                uncertainty=base['uncertainty_mm'],sign=sign,reason='Refine the signed displacement separately.')


def screen(report,series,source):
    q = report['selection']
    a = report['release_row']
    out = dict(version=VERSION,status='withheld',qualified=False,limits=LIMITS.copy(),release_row=a,
               simulated=source.get('origin') in ('demo','synthetic'),
               model='A exp(−r t) + B exp(−s t), 0 < r < s. Fixed measured equilibrium.',
               initial_state='Fit amplitudes at the release row. Initial velocity is free.')
    if q['regime']!='nonoscillating' or q['refinement']!='Exponential tail' or q['coordinate']!='weighted':
        return dict(out,reason='Need an eligible signed 80% to 40% return without repeated turns.')
    if a is None or any(report['references'][k] is None for k in ('hold','equilibrium')):
        return dict(out,reason='Need a recorded release, measured equilibrium and held reference.')
    b = q['stop']
    if not a<=q['start']<b or not LIMITS['min_rows']<=b-a<=LIMITS['max_rows']:
        return dict(out,reason='Need 60 to 4,096 original observations from release through the fitted tail.')
    ticks = series['tick_us'][a:b]
    steps = np.diff(ticks)
    if (source.get('session_complete') is False or not series['observed'][a:b].all()
            or not series['retained'][a:b].all() or series['reconstructed'][a:b].any()
            or not series['reliable'][a:b].all() or np.ptp(series['segment'][a:b])
            or np.any(series['stage'][a:b]!='post_release') or np.any(series['stage'][b:]!='rest_candidate')
            or steps.min()<PARAMETERS['min_tick_us'] or steps.max()>PARAMETERS['max_tick_us']):
        return dict(out,reason='Need a complete observed return without repairs, clock gaps or stage changes.')
    sign = report['references']['sign']
    y = sign*series['signal'][a:b]
    u = q['noise_sigma']
    reason = _return_check(y,u)
    if reason:
        return dict(out,reason=reason)
    drop = report['recovery']['results']['magnetic_drop_time']
    return dict(out,status='ready',start=a,stop=b,observations=b-a,first_tick_us=int(ticks[0]),
                last_tick_us=int(ticks[-1]),elapsed_s=float(ticks[-1]-ticks[0])*1e-6,
                tail_start=q['start'],drop_s=drop['value'],drop_stop=drop['stop'],
                magnetic=dict(status='ready',unit='hold fraction',sign=sign,uncertainty=u),
                mechanical=_ruler(report,series,a,b),
                reason='Refine to check whether two distinct return rates are resolved.')


def _basis(t,model,rates):
    slow = np.exp(-rates[0]*t)
    if model=='single':
        return slow[:,None]
    if model=='critical':
        return np.column_stack((slow,t*slow))
    return np.column_stack((slow,np.exp(-(rates[0]+rates[1])*t)))


def _fit(model,t,y,u,seed,tail):
    """Project the linear amplitudes exactly. Optimize log rate and, for two modes, log gap."""
    lower = .05/t[-1]
    upper = 1/(LIMITS['min_fast_ticks']*np.diff(t).max())
    starts = {'single':[(1.,)],'critical':[(.5,),(2.,)],'double':[(.3,1.),(.8,4.),(1.,12.)]}[model]
    trials = []
    out = dict(status='rejected',starts=[])
    def residual(theta):
        basis = _basis(t,model,np.exp(theta))
        return basis@np.linalg.lstsq(basis,y,rcond=None)[0]-y

    for factors in starts:
        initial = np.clip(seed*np.array(factors),lower*1.01,upper*.99)
        fit = least_squares(residual,np.log(initial),bounds=(math.log(lower),math.log(upper)),
                            max_nfev=LIMITS['max_evaluations'],x_scale='jac')
        out['starts'].append(dict(seed_per_s=initial.tolist(),solution_per_s=np.exp(fit.x).tolist(),
                                  at_bound=bool(fit.active_mask.any()),
                                  evaluations=int(fit.nfev),converged=bool(fit.success),
                                  residual_rms=float(np.sqrt(np.mean(fit.fun**2)))))
        if not fit.success:
            return dict(out,reason='A solver start did not converge within the evaluation limit.')
        trials.append(fit)
    best = min(trials,key=lambda f:f.cost)
    rates = np.exp(best.x)
    basis = _basis(t,model,rates)
    amp = np.linalg.lstsq(basis,y,rcond=None)[0]
    error = y-basis@amp
    rms = float(np.sqrt(np.mean(error**2)))
    n,k = len(t),len(amp)+len(rates)+1
    score = 2*n*math.log(max(rms,1e-12))+2*k+2*k*(k+1)/(n-k-1)
    corr = 0. if rms<.25*u else float(error[1:]@error[:-1]/(error@error))
    out.update(converged=True,aicc=score,parameters=k-1,residual_rms=rms,residual_lag1=corr,
               tail_rms=float(np.sqrt(np.mean(error[tail:]**2))),residuals=error.tolist(),
               max_abs_residual=float(np.max(abs(error))),amplitudes=amp.tolist(),
               initial=float(basis[0]@amp),slow_per_s=rates[0])
    if best.active_mask.any():
        return dict(out,reason='The best rate reaches a search bound.')
    if model=='critical':
        # A repeated root is an alternative explanation, never two measured modes.
        return dict(out,status='fitted',initial_velocity=amp[1]-rates[0]*amp[0])
    if model=='double':
        # An inferior local minimum near a repeated root need not invalidate two
        # agreeing interior solutions. Keep every attempt, including bound hits.
        comparable = [s for s in out['starts'] if s['residual_rms']<=rms+u]
        spread = max(float(np.max(abs(np.cumsum(s['solution_per_s'])/np.cumsum(rates)-1))) for s in comparable)
        interior = sum(not s['at_bound'] for s in comparable)
        out.update(fast_per_s=rates.sum(),start_spread=spread,comparable_starts=len(comparable),
                   interior_starts=interior)
        if interior<2 or spread>LIMITS['max_start_spread']:
            return dict(out,reason='Different initial rates give incompatible solutions.')
    out['initial_velocity'] = float(-amp@np.cumsum(rates))
    # Columns correspond to separate amplitudes and physical rates, not the fitted log gap.
    jac = np.column_stack((basis,-t[:,None]*basis*amp))
    scales = np.linalg.norm(jac,axis=0)
    if np.any(scales==0):
        return dict(out,reason='A mode has no observable amplitude.')
    normalized = jac/scales
    condition = float(np.linalg.cond(normalized))
    if not math.isfinite(condition) or condition>LIMITS['max_condition']:
        return dict(out,reason='The rates and amplitudes cannot be separated reliably.')
    influence = np.linalg.pinv(normalized)/scales[:,None]
    change = u*(abs(influence).sum(axis=1)+abs(influence.sum(axis=1)))
    change = np.maximum(change,rms*np.linalg.norm(influence,axis=1))
    da,dr = np.split(change,2)
    out.update(condition=condition,amplitude_sensitivity=da.tolist(),
               slow_range_per_s=[rates[0]-dr[0],rates[0]+dr[0]])
    if model=='double':
        out['fast_range_per_s'] = [rates.sum()-dr[1],rates.sum()+dr[1]]
        if rates.sum()>upper or rates[0]+dr[0]>=rates.sum()-dr[1]:
            return dict(out,reason='The two rates overlap under sensitivity or the fast mode is undersampled.')
    if amp[0]<=0 or np.any(abs(amp)<=da) or rates[0]<=dr[0] or rates[0]*t[-1]<LIMITS['min_slow_times']:
        return dict(out,reason='Amplitude, positive decay or two slow time constants are unresolved.')
    predicted = y-error
    if predicted.max()-predicted[0]>2*u or predicted.min()<-2*u:
        return dict(out,reason='The fitted motion reverses or overshoots equilibrium.')
    if (rms>LIMITS['max_rms_scales']*u or out['max_abs_residual']>max(5*u,.02*y[0])
            or abs(corr)>LIMITS['max_correlation']):
        return dict(out,reason='Large or correlated residuals remain.')
    return dict(out,status='fitted')


def _compare(data,t,y,seed,tail):
    u = data['uncertainty']
    out = dict(data,status='withheld')
    try:
        single = _fit('single',t,y,u,seed,tail)
        out['single'] = single
        if single['status']=='fitted':
            return dict(out,status='diagnostic',selected='single',reason='One exponential describes the observed return. A second rate is unresolved.')
        if not single.get('converged'):
            return dict(out,reason=single['reason'])
        critical = _fit('critical',t,y,u,seed,tail)
        out['critical'] = critical
        if critical['status']!='fitted':
            return dict(out,reason='Repeated-root comparison failed. '+critical['reason'])
        if min(critical['residual_rms'],single['residual_rms'])<=u:
            return dict(out,reason='The single or repeated-root fit is already within the uncertainty scale.')
        double = _fit('double',t,y,u,seed,tail)
        out['double'] = double
        if double['status']!='fitted':
            return dict(out,reason=double['reason'])
        out['gains'] = {}
        for name,ref in [('single',single),('critical',critical)]:
            gain = ref['residual_rms']-double['residual_rms']
            threshold = max(u,LIMITS['min_relative_gain']*ref['residual_rms'])
            delta = ref['aicc']-double['aicc']
            out['gains'][name] = dict(rms=gain,required=threshold,aicc=delta)
        if any(p['rms']<p['required'] or p['aicc']<LIMITS['min_aicc_gain'] for p in out['gains'].values()):
            return dict(out,reason='Two rates do not improve both simpler models beyond uncertainty and model penalties.')
    except (ValueError,ArithmeticError,np.linalg.LinAlgError):
        return dict(out,reason='Numerical failure in the return comparison.')
    return dict(out,status='diagnostic',selected='double',reason='Two distinct relaxation rates are resolved on these observations.')


def _physical(mechanical,magnetic,setup):
    if mechanical.get('selected')!='double':
        return mechanical
    fit = mechanical['double']
    if magnetic['status']=='conflict':
        return dict(mechanical,status='conflict',reason='Resolve the magnetic timing conflict before interpreting the ruler fit.')
    if magnetic.get('selected')=='double':
        for key in ('slow_range_per_s','fast_range_per_s'):
            lo,hi = fit[key]
            a,b = magnetic['double'][key]
            if hi<a or b<lo:
                return dict(mechanical,status='conflict',reason='Magnetic and ruler rate ranges disagree. Keep both fits separate.')
    r,s = fit['slow_per_s'],fit['fast_per_s']
    a,b = fit['slow_range_per_s']
    c,d = fit['fast_range_per_s']
    k,ku = setup['k_Nm'],setup['k_u_Nm']
    mass = k/(r*s)
    masses = [(k-ku)/(b*d),(k+ku)/(a*c)]
    if mass<setup['mass_kg']:
        return dict(mechanical,status='conflict',reason='Implied inertia falls below the measured moving mass.')
    def ratio(x,y):
        return (x+y)/(2*math.sqrt(x*y))
    return dict(mechanical,status='conditional',implied_mass_kg=mass,mass_range_kg=masses,
                beta_per_s=(r+s)/2,beta_range_per_s=[(a+c)/2,(b+d)/2],
                damping_ratio=ratio(r,s),ratio_range=[ratio(b,c),ratio(a,d)],
                coefficient_N_s_m=k*(1/r+1/s),coefficient_range_N_s_m=[(k-ku)*(1/b+1/d),(k+ku)*(1/a+1/c)],
                reason='Conditional total damping for a free linear spring with constant effective inertia.')


def refine(report,series,chosen):
    result = report['relaxation']
    if result['status']!='ready':
        return result
    a,b = result['start'],result['stop']
    ticks = series['tick_us'][a:b]
    t = (ticks-ticks[0])*1e-6
    tail = result['tail_start']-a
    seed = math.log(2)/result['drop_s']
    y = series['signal'][a:b]*result['magnetic']['sign']
    magnetic = _compare(result['magnetic'],t,y,seed,tail)
    previous = next(c for c in chosen['candidates'] if c['method']=='Exponential tail')
    if 'residual_fraction' in previous:
        magnetic['original_tail_rms'] = previous['residual_fraction']*np.ptp(y[tail:])
    try:
        magnetic['zero_speed_reference'] = acquisition.relaxation(t,y)
    except (ValueError,ArithmeticError,np.linalg.LinAlgError):
        magnetic['zero_speed_reference'] = dict(converged=False)
    model = magnetic.get('selected')
    if model:
        fit = magnetic[model]
        predicted = y-fit['residuals']
        crossings = [np.flatnonzero(predicted<=level) for level in (.8,.4)]
        if all(len(c) for c in crossings):
            magnetic['fitted_drop_s'] = float(t[crossings[1][0]]-t[crossings[0][0]])
        if abs(magnetic.get('fitted_drop_s',0)-result['drop_s'])>max(.2*result['drop_s'],2*np.diff(t).max()):
            magnetic.update(status='conflict',reason='The fitted return disagrees with observed 80% to 40% timing.')
        elif (model=='single' and previous['status']=='selected'
              and abs(fit['slow_per_s']/previous['rate_per_s']-1)>.30):
            magnetic.update(status='conflict',reason='The full and tail single-rate fits disagree.')
    mechanical = result['mechanical']
    if mechanical['status']=='ready':
        z = mechanical['sign']*(series['displacement_mm'][a:b]-mechanical['equilibrium_mm'])
        mechanical = _physical(_compare(mechanical,t,z,seed,tail),magnetic,report['linear_damping']['setup'])
    out = dict(result,magnetic=magnetic,mechanical=mechanical,original_tail=previous,
               rate_bounds_per_s=[.05/t[-1],1/(LIMITS['min_fast_ticks']*np.diff(t).max())])
    if 'conflict' in (magnetic['status'],mechanical['status']):
        return dict(out,status='conflict',reason='Incompatible evidence. Keep the local comparisons separate.')
    if mechanical['status']=='conditional':
        return dict(out,status='conditional',reason='The ruler observations support a conditional overdamped model.')
    return dict(out,status=magnetic['status'],reason=magnetic['reason'])


def preview(result,series):
    out = dict(result)
    for key in ('magnetic','mechanical'):
        if key in result:
            out[key] = dict(result[key])
            for name in ('single','critical','double'):
                if name in result[key]:
                    out[key][name] = {k:v for k,v in result[key][name].items() if k not in ('residuals','starts')}
    magnetic = result.get('magnetic',{})
    if magnetic.get('selected')=='double' and magnetic['status']=='diagnostic':
        # Show the same observations at original times, with extra detail near release.
        a,b = result['start'],result['stop']
        rows = np.unique(np.rint((b-a-1)*np.linspace(0.,1.,160)**2).astype(int))
        y = magnetic['sign']*series['signal'][a+rows]
        t = (series['tick_us'][a+rows]-series['tick_us'][a])*1e-6
        out['plot'] = dict(rows=(a+rows).tolist(),seconds=t.tolist(),observed=y.tolist(),
                           **{k:(y-np.asarray(magnetic[k]['residuals'])[rows]).tolist()
                              for k in ('single','double')})
    return out
