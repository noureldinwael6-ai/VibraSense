"""Apparatus-conditional mechanical scale and range diagnostics.

Field projection is not a ruler. The force and range calculations here are
conditional checks, never independent observations of viscosity.
"""
import math
import numpy as np

from . import damping, physics
from .. import model


def scope(d,rig,rho,stroke,mu=None,air=False):
    cap=dict(motion=bool(d.get('detected')),regime=bool(d.get('identified')),
             coefficient=False,viscosity=bool(mu),validated=False)
    out=dict(capability=cap,validated_range_cP=None,
             limit='A compatible mass, spring and immersed geometry are required.')
    if not rig or not d.get('duration_s'):
        return out
    mass=rig.get('mass_kg')
    k=rig.get('k')
    radius=rig.get('radius_m')
    if not model.positive(mass):
        return out
    hz=d['fresh_hz']
    duration=d['duration_s']
    air_rate=rig.get('air_rate')
    floor=rig.get('air_half_width')
    loss_floor=max(d.get('beta_half_width') or 0,3/(max(d['snr'],1)*duration))
    if floor is not None:
        loss_floor=math.hypot(loss_floor,floor)
    # Unbounded sphere sensitivity only. Missing immersion/wall corrections keep
    # the reported physical range empty even when the ideal screen has limits.
    effective=mass
    out.update(dry_mass_kg=mass,stiffness_prior_N_m=k,air_rate_per_s=air_rate,
               rate_resolution_per_s=loss_floor,assumptions=rig.get('assumptions'),
               sampling_ceiling_per_s=.7*hz,observed_duration_s=duration)
    if model.positive(radius) and not air and model.positive(rho):
        w=d.get('natural_rad_s') or (math.sqrt(k/mass) if k else None)
        if w:
            A,B,H,J=physics.coeff(radius,rho,w)
            out['potential_added_mass_kg']=H
            effective+=H
            if model.positive(mu) and d.get('damped_hz'):
                u=math.sqrt(mu)
                out.update(stokes_Ns_m=A*mu,oscillatory_history_Ns_m=B*u,
                           viscous_added_mass_kg=J*u,boundary_layer_m=math.sqrt(.002*mu/(rho*w)))
                # Do not feed the estimated viscosity back into the mechanical fit.
                if model.positive(stroke):
                    speed=stroke*.001*w
                    re=2*radius*rho*speed/(mu*.001)
                    out.update(peak_speed_scale_m_s=speed,reynolds_scale=re,
                               creeping_screen=bool(re<.1))
            if model.positive(rig.get('vessel_mm')):
                out['diameter_ratio']=2000*radius/rig['vessel_mm']
            out.update(bottom='Clearance, immersion and wall losses need matching controls.',
                       drag_scope='Newtonian sphere scale only. Non-Newtonian response can depend on amplitude and shear.')
            if k and floor is not None and model.positive(stroke):
                # Sensitivity expressed in equivalent steady Stokes units. No
                # extrapolation through an unverified drag law into a result.
                low=2*effective*loss_floor/A
                high=k*duration/(3*A)
                out['ideal_stokes_screen_cP']=[low,high] if high>low else None
                out['stroke_mm']=stroke
                out['displacement_noise_scale_mm']=stroke/max(1,d['snr'])
    out['effective_mass_kg']=effective
    out['limit']='No validated range. Compare trace resolution, geometry and independent standards.'
    w=d.get('natural_rad_s')
    b=d.get('beta_per_s')
    if w and b is not None:
        total=2*effective*b
        stiff=effective*w*w
        critical=2*effective*w
        cap['coefficient']=True
        out.update(c_total_Ns_m=total,k_effective_N_m=stiff,c_critical_Ns_m=critical,
                   discriminant=total**2-4*effective*stiff,
                   c_total_half_width=2*effective*d['beta_half_width'],
                   coefficient_scope='Conditional on the effective mass. Fit uncertainty excludes geometry bias.')
        if air_rate is not None and not air:
            net=total-2*mass*air_rate
            margin=2*effective*loss_floor
            out['net_loss_interval_Ns_m']=[net-margin,net+margin]
            if net>margin:
                out['fluid_equivalent_Ns_m']=net
            else:
                out['limit']='Loss is not separated from air and sensor uncertainty. Extend observation and remeasure air.'
        if k and abs(stiff/k-1)>.25:
            out['stiffness_warning']='Inferred stiffness and the saved prior differ by more than 25%. Check mass and mounting.'
    elif d.get('regime')=='single':
        s=d['slow_per_s']
        out['limit']='One observed time constant cannot determine mass, stiffness and damping together.'
        # Independent stiffness and an upper mass bound are required. Static
        # extension alone (including the historical 9.055 N/m) is insufficient.
        bound=rig.get('mass_upper_kg')
        dk=rig.get('k_uncertainty')
        ds=d['slow_half_width']
        if (k and rig.get('dynamic_verified') and dk and 0<dk<k and bound and bound>=effective
                and (s+ds)**2*bound/(k-dk)<.01 and duration*(s-ds)>=3
                and d['r2']>.99 and s>ds and not any('Missing' in f for f in d['warnings'])):
            out.update(slow_approx_Ns_m=k/s,slow_approx_interval=[(k-dk)/(s+ds),(k+dk)/(s-ds)+bound*(s+ds)],
                       evidence=rig['evidence'],
                       limit='Conditional slow-mode approximation. Fast decay and damping ratio remain unresolved.')
            cap['coefficient']=True
    return damping._plain(out)


def apparatus(setup,record=None):
    if setup==model.digest(model.RIG):
        c=physics.get_profile()
        return dict(mass_kg=c['moving_mass'],k=c['static_k'],radius_m=c['ball_radius'],
                    vessel_mm=model.RIG['vessel_mm'],air_rate=c['air_rate'],air_half_width=.002,
                    assumptions='60 g assembly plus one third of spring mass. Nominal 5 mm radius. '
                    'Static stiffness conflicts with dry frequency. Air floor 0.002/s is a sensitivity allowance.')
    if record:
        constraint={}
        if record['id'].startswith('rig-'):
            from ...m3 import repository
            constraint=repository.setup(record['id']).get('dynamic_constraint',{})
        return {**{k:record.get(k) for k in ('mass_kg','radius_m','k','vessel_mm')},**constraint,
                'assumptions':'Saved apparatus mass and geometry. No transfer of the historical air background.'}


def _proxy(row):
    d=row.get('damping') or {}
    value=d.get('relaxation_s') if d.get('regime')=='single' else d.get('beta_per_s')
    if (d.get('regime') in ('light','under','near','over','strong','single')
            and model.positive(value) and model.positive(d.get('r2')) and .98<=d['r2']<=1
            and not row.get('interval') and row.get('marker') is None and row.get('manual') is None
            and not {'CONFIG_MISMATCH','INCOMPLETE','OVERFLOW_OR_RAIL','NO_FRESH_DATA'}.intersection(row.get('flags',[]))):
        return value


def _fluid(row):
    label=str(row.get('fluid') or '').casefold().strip()
    return label if label not in ('standard','unknown','reference fluid','sample') else ''


def study(rows,target):
    """Balance repeats by session. Hold out entire levels, never individual releases."""
    from .engine import sensor_signature
    key=_proxy(target)
    regime=target['damping'].get('regime')
    result=dict(regime=regime,levels=0,sessions=0,missing_levels=4,validated=False,
                comparison_cP=None,coordinate=key,unit='s' if regime=='single' else '1/s')
    def stop(status,action):
        return dict(result,status=status,action=action)
    compatible=('setup','firmware','sensor','protocol','stroke_mm')
    if not key:
        return stop('quality','Check the return fit, original release and sensor flags before comparing standards.')
    if (not all(target.get(k) for k in compatible) or not model.positive(target.get('density'))
            or target.get('temperature_c') is None or not math.isfinite(target['temperature_c'])):
        return stop('setup','Confirm the setup, stroke, measured temperature and density for this recording.')
    levels={}
    seen={}
    groups={}
    for r in rows:
        if (r.get('role')!='standard' or r.get('verified_source') is not True
                or not model.positive(r.get('reference_cp')) or not r.get('session') or not r.get('raw_sha256')
                or r['session']==target['session'] or r['raw_sha256']==target['raw_sha256']
                or (_fluid(target) and _fluid(r)==_fluid(target))
                or any(r.get(k)!=target[k] for k in compatible if k!='sensor')
                or sensor_signature(r)!=sensor_signature(target)
                or not str(r.get('reference_source') or '').strip()
                or set(r.get('flags',[])).intersection({'UNSTEADY','STRETCH_SHIFT','LATERAL_RETURN','MANUAL_REVIEW','LOW_COHERENCE'})
                or r.get('temperature_c') is None or not abs(r['temperature_c']-target['temperature_c'])<=.5
                or not model.positive(r.get('density')) or abs(r['density']/target['density']-1)>.03):
            continue
        value=_proxy(r)
        if not value or r['damping']['regime']!=regime:
            continue
        cp,sid,sha=r['reference_cp'],r['session'],r['raw_sha256']
        if sha in seen:
            if seen[sha]!=(cp,sid,value):
                return stop('conflict','Resolve conflicting labels for the same raw recording.')
            continue
        seen[sha]=(cp,sid,value)
        for group in [('session',sid),('fluid',_fluid(r))]:
            if group[1] and groups.setdefault(group,cp)!=cp:
                return stop('related','Review standards sharing a fluid name or session across reference levels.')
        levels.setdefault(cp,{}).setdefault(sid,{})[sha]=value
    ref=sorted(levels)
    centers=[[float(np.median(list(v.values()))) for _,v in sorted(levels[k].items())] for k in ref]
    x=np.array([np.median(v) for v in centers])
    result.update(levels=len(ref),sessions=sum(map(len,centers)),missing_levels=max(0,4-len(ref)),
                  reference_cP=ref,coordinates=x.tolist(),releases=len(seen),
                  sources=[sorted(h for v in levels[k].values() for h in v) for k in ref],
                  session_spans=[max(v)-min(v) if len(v)>1 else None for v in centers])
    if len(x)>1 and not np.all(np.diff(x)>0):
        return stop('order','Repeat the two standards where the response stops increasing. Check temperature and labels.')
    if len(x) and (key<x[0] or key>x[-1]):
        side='lower' if key<x[0] else 'higher'
        return stop('outside',f'Add one {side} reference to bracket this response. Keep the same stroke and setup.')
    if len(x)<4:
        suggestion='Start with a traceable standard near the expected range.'
        if len(x)==1:
            suggestion='Add a distinct standard on either side of the current level.'
        if len(x)>1:
            # Split the widest relative interval, with equal weight per level.
            i=int(np.argmax(np.diff(np.log(ref))))
            lo,hi=ref[i:i+2]
            midpoint=math.exp((math.log(lo)+math.log(hi))/2)
            result.update(next_interval_cP=[lo,hi],suggested_standard_cP=midpoint)
            suggestion=f'Fill the widest relative gap ({lo:g}–{hi:g} cP) with a standard near {midpoint:.3g} cP.'
        return stop('coverage',f'Need {4-len(x)} more distinct reference levels. '+suggestion+
                    ' Use independently measured values and reserve a separate validation fluid.')
    # Log-log interpolation checks a local power law against the linear baseline.
    # Never extrapolate or use the target viscosity in selection.
    def predict(i,log):
        a,b=x, np.array(ref,dtype=float)
        if log:
            a,b=np.log(a),np.log(b)
        if i is None:
            point=math.log(key) if log else key
        else:
            point=a[i]
            a,b=np.delete(a,i),np.delete(b,i)
        y=float(np.interp(point,a,b))
        return math.exp(y) if log else y
    scores=[]
    for method,log in [('linear',False),('log-log',True)]:
        errors=[predict(i,log)/ref[i]-1 for i in range(1,len(ref)-1)]
        scores.append(dict(method=method,relative_errors=errors,mean_absolute=float(np.mean(np.abs(errors))),
                           worst=max(map(abs,errors)),interior_levels=len(errors)))
    # Prefer the baseline unless both errors improve materially.
    a,b=scores
    alternative=b['worst']<a['worst'] and (b['mean_absolute']+.01<a['mean_absolute'] or b['worst']<=.10<a['worst'])
    winner=b if alternative else a
    for m in scores:
        err=np.array(m['relative_errors'])
        m.update(bias_fraction=float(np.mean(err)),worst_level_cP=ref[int(np.argmax(abs(err)))+1])
    result.update(models=scores,selected=winner['method'],max_interior_relative_error=a['worst'],
                  selected_worst_relative_error=winner['worst'],
                  ranking=[winner['method'],a['method'] if alternative else b['method']],
                  scope='Research comparison only. Interior level checks are model selection, not independent validation.')
    if winner['worst']>.10:
        worst=int(np.argmax(np.abs(winner['relative_errors'])))+1
        return stop('error',f'Recheck the {ref[worst]:g} cP reference. Interior prediction error exceeds 10%.')
    if any(max(l)>=min(r) for l,r in zip(centers,centers[1:])):
        return stop('scatter','Session responses overlap. Repeat the overlapping standards before interpolation.')
    result.update(comparison_cP=predict(None,alternative),
                  model_spread_cP=abs(predict(None,True)-predict(None,False)))
    return stop('comparison','Check a separate blinded standard near the sample before reporting a viscosity.')


def learn(rows,target):
    result=study(rows,target)
    return result if result.get('models') else None
