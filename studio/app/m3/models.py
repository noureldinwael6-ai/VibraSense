"""Versioned ruler and fluid models with independent comparisons."""
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.optimize import minimize_scalar
from numba import set_num_threads,get_num_threads

from .. import storage,science,rheology
from ..m2.capture import load
from ..m2.inverse import Context,profile_loss,observation,check_profile
from engines.mathlab import calibrate,forward
from .repository import require,setup,records,save,identifier,digest,encode,value
from .virtual import bank,curves,discrete_profile
from .ruler import session

METHODS=('ruler','empirical','bank','continuous')


def fit_ruler(points,minimum=4):
    groups=defaultdict(list)
    for p in points:groups[p['z']].append(p)
    z=np.array(sorted(groups))
    require(len(z)>=minimum,'Measure at least four distinct training positions.')
    xyz=np.array([np.median([p['xyz'] for p in groups[v]],axis=0) for v in z])
    # Include repeat scatter. A noisy repeated anchor must not look precise after averaging.
    scatter=[np.std([p['xyz'] for p in rows],axis=0,ddof=1) for rows in groups.values() if len(rows)>1]
    sd=np.maximum(1,np.max([p['sd'] for p in points]+scatter,axis=0))
    axis=int(np.argmax(np.ptp(xyz,axis=0)/sd))
    delta=np.diff(xyz[:,axis])
    require(np.all(delta>0) or np.all(delta<0),'Dominant axis is nonmonotone across the ruler span.')
    return dict(z=z.tolist(),xyz=xyz.tolist(),sd=sd.tolist(),axis=axis)


def path_matches(error,sd):
    return ((np.linalg.norm(error,axis=-1)<max(30,8*np.linalg.norm(sd))) &
            np.all(np.abs(error)<np.maximum(30,8*np.asarray(sd)),axis=-1))


def position(model,xyz,method=None,*,check=False):
    z=np.array(model['z'])
    curve=np.array(model['xyz'])
    field=np.array(xyz,dtype=float)
    require(field.shape==(3,) and np.all(np.isfinite(field)) and max(abs(field))<18000,'Field unavailable or outside the ruler model envelope.')
    axis=model['axis']
    require(min(curve[:,axis])<=field[axis]<=max(curve[:,axis]),'Outside measured field span. Extrapolation blocked.')
    method=method or model['selected']
    # Search each interval to avoid assuming the whitened residual is unimodal over the full path.
    spline=PchipInterpolator(z,curve)
    def predicted(q):
        if method=='pchip':return spline(q)
        return np.array([np.interp(q,z,col) for col in curve.T])
    def loss(q):return np.sum(((predicted(q)-field)/model['sd'])**2)
    candidates=[*z,*[minimize_scalar(loss,method='bounded',bounds=(a,b)).x for a,b in zip(z,z[1:])]]
    q=min(candidates,key=loss)
    resid=float(np.linalg.norm(predicted(q)-field))
    require(path_matches(predicted(q)-field,model['sd']),'Vector outside measured axial path.')
    if not check and 'applicable_mm' in model:
        bounds=model['applicable_mm']
        require(bounds and bounds[0]-1e-6<=q<=bounds[1]+1e-6,
                'Outside independently checked travel. Extrapolation blocked.')
    i=min(len(z)-2,max(0,np.searchsorted(z,q)-1))
    tangent=spline.derivative()(q) if method=='pchip' else (curve[i+1]-curve[i])/(z[i+1]-z[i])
    slope=float(np.linalg.norm(tangent/model['sd']))
    return dict(z_mm=float(q),residual_counts=resid,noise_u_mm=1/max(slope,1e-12))


def minimum_sensitivity(model,low,high):
    """Worst dominant-axis slope over the checked interval, including cubic extrema."""
    z=np.asarray(model['z'])
    y=np.asarray(model['xyz'])[:,model['axis']]
    derivative=PchipInterpolator(z,y).derivative()
    slopes=[]
    for i,(left,right) in enumerate(zip(z,z[1:])):
        a,b=max(low,left),min(high,right)
        if a>=b:continue
        if model['selected']=='linear':
            slopes.append(abs((y[i+1]-y[i])/(right-left)))
        else:
            slopes.extend(abs(derivative([a,b])))
            quad,linear,_=derivative.c[:,i]
            if quad:
                vertex=left-linear/(2*quad)
                if a<vertex<b:slopes.append(abs(derivative(vertex)))
    return float(min(slopes,default=0))


def ruler_revision(items):
    outside=[r for r in items if r.get('status')=='diagnostic' or max(map(abs,r['xyz']))>=18000]
    items=[r for r in items if r not in outside]
    train=[r for r in items if r['role']=='training']
    model=fit_ruler(train)
    scores={}
    for method in ('linear','pchip'):
        stats=[]
        for z in model['z'][1:-1]:
            try:
                local=fit_ruler([r for r in train if r['z']!=z],3)
                error=abs(position(local,next(r['xyz'] for r in train if r['z']==z),method)['z_mm']-z)
            except ValueError:error=300.
            stats.append(error)
        scores[method]=float(np.mean(stats))
    model['selected']=min(scores,key=scores.get)
    checks=[]
    train_sessions={r['session'].strip().casefold() for r in train}
    require(len(train_sessions)==1 and len({r['date'][:10] for r in train})==1,
            'Training must use one dated session.')
    train_u=max(r['uncertainty'] for r in train)
    for p in items:
        if p['role']=='training':continue
        error=None
        reason=None
        if p['session'].strip().casefold() in train_sessions:
            reason='Use an independent session.'
        elif min(abs(p['z']-z) for z in model['z'])<.5 or not model['z'][0]<p['z']<model['z'][-1]:
            reason='Reserve intermediate positions at least 0.5 mm from training.'
        else:
            try:error=position(model,p['xyz'])['z_mm']-p['z']
            except ValueError as exc:reason=str(exc)
        checks.append(dict(id=p['id'],session=session(p),z=p['z'],error_mm=error,role=p['role'],
                           ruler_u_mm=p['uncertainty'],reason=reason))
    hold=[r['z'] for r in checks if r['role']=='holdout']
    span=min(10,max(3,.15*np.ptp(model['z'])))
    reasons=[]
    if any(r['role']!='training' for r in outside):reasons.append('A withheld field is diagnostic only.')
    if len(hold)<2 or np.ptp(hold)<span:reasons.append(f'Reserve at least two holdouts spanning {span:g} mm.')
    if any(r['error_mm'] is None for r in checks):reasons.append('Check withheld independence, range and field residuals.')
    sensitivity=noise_u=uncertainty=None
    if not reasons:
        sensitivity=minimum_sensitivity(model,min(hold),max(hold))
        axis=model['axis']
        noise=max(model['sd'][axis],*(p['sd'][axis] for p in items))
        if sensitivity>1e-12:
            noise_u=noise/sensitivity
            # Engineering screen, not a confidence interval or certified accuracy.
            uncertainty=max(float(np.linalg.norm([train_u,noise_u,c['ruler_u_mm'],c['error_mm']])) for c in checks)
        if uncertainty is None or uncertainty>2:reasons.append('Weak inverse or combined error and uncertainty above 2 mm.')
    passed=not reasons
    model.update(measured_mm=[model['z'][0],model['z'][-1]],applicable_mm=[min(hold),max(hold)] if passed else [],
                 inverse_reliable=passed,uncertainty_mm=uncertainty)
    gaps=sorted(zip(np.diff(model['z']),model['z'][:-1]),reverse=True)
    return model,dict(diagnostic_only=[r['id'] for r in outside],internal_mae_mm=scores,checks=checks,passed=passed,
                      reasons=reasons,minimum_counts_per_mm=sensitivity,noise_u_mm=noise_u,training_u_mm=train_u,
                      warning='No extrapolation beyond independently checked travel.',
                      next_ruler_mm=[a+g/2 for g,a in gaps[:3]])


def trajectory(model,rows):
    """Project a complete capture onto the same bounded, noise-weighted axial path."""
    from scipy.spatial import cKDTree
    if not model.get('inverse_reliable') or not model.get('applicable_mm'):return []
    low,high=model['applicable_mm']
    z=model['z']
    grid=np.unique(np.r_[np.linspace(z[0],z[-1],int(np.ceil((z[-1]-z[0])/.02))+1),z,low,high])
    xyz=np.array(model['xyz'])
    path=(PchipInterpolator(z,xyz)(grid) if model['selected']=='pchip' else
          np.column_stack([np.interp(grid,z,c) for c in xyz.T]))
    tree=cKDTree(path/model['sd'])
    field=np.array([r[2:5] for r in rows])
    if not len(field) or not np.isfinite(field).all():return []
    _,ix=tree.query(field/model['sd'])
    # Refine both adjacent segments. Nearest-knot rounding must not admit a field just outside the bounds.
    def project(other):
        step=(path[other]-path[ix])/model['sd']
        length=np.sum(step*step,axis=1)
        dot=np.sum(step*((field-path[ix])/model['sd']),axis=1)
        fraction=np.clip(np.divide(dot,length,out=np.zeros_like(dot),where=length>0),0,1)
        residual=path[ix]+fraction[:,None]*(path[other]-path[ix])-field
        return np.sum((residual/model['sd'])**2,axis=1),grid[ix]+fraction*(grid[other]-grid[ix]),residual
    left,a,err_a=project(np.maximum(ix-1,0))
    right,b,err_b=project(np.minimum(ix+1,len(grid)-1))
    q=np.where(left<=right,a,b)
    error=np.where((left<=right)[:,None],err_a,err_b)
    axis=model['axis']
    good=(path_matches(error,model['sd']) &
          (field[:,axis]>=xyz[:,axis].min()) & (field[:,axis]<=xyz[:,axis].max()) &
          (np.max(abs(field),axis=1)<18000) &
          (q>=low-1e-6) & (q<=high+1e-6))
    # Missing displacement during a release can be dynamically informative.
    if not good.all():return []
    return [(r[1]/1e6,float(value)) for r,value in zip(rows,q)]


def register_run(data):
    sid=data['setup']
    rig=setup(sid)
    eid=data['experiment']
    exp=storage.get_experiment(eid)
    require(exp['apparatus']==sid,'Run belongs to a different setup.')
    role=data['role']
    if exp['kind']=='known':
        require(data.get('fluid','').strip().casefold()==exp['fluid'].strip().casefold(),'Use the recorded fluid identity.')
        require(data.get('source','').strip()==exp['reference_source'].strip(),'Use the independent reference recorded with this experiment.')
    require(role in ('training','holdout','validation','diagnostic'),'Invalid campaign role.')
    if exp['kind']=='blind':require(role in ('holdout','diagnostic'),'Blind sample can only be evaluated.')
    if exp['kind'] in ('unknown','air'):require(role=='diagnostic','Only known standards can train profiles.')
    cp=exp['reference_cp'] if exp['kind']=='known' else data.get('truth_cp') if exp['kind']=='blind' else None
    condition=exp['metadata'].get('condition') or {}
    eligible=(condition.get('source')=='physical' and condition.get('firmware')==rig['firmware']
              and condition.get('apparatus')==science._apparatus_signature(sid))
    defined=cp is not None and bool(data.get('batch') and data.get('source') and data.get('fluid'))
    behavior=rheology.declaration(data.get('rheology'),exp['kind'],role)
    if behavior:
        require(defined and isinstance(data['batch'],str) and data['batch'].strip() and data['source'].strip(),
                'Record the batch and independent reference before documenting flow behavior.')
        require(all(type(data.get(key)) in (float,int) and np.isfinite(data[key]) for key in ('reference_T','u_cp'))
                and 0 < data['u_cp'] < cp,'Supply a reference temperature and positive uncertainty below the reference cP.')
    if cp is not None:cp=value(cp,.001,1e6,'reference cP')
    temp=value(data['reference_T'],-55,125,'reference temperature') if defined else None
    unc=value(data['u_cp'],1e-8,cp,'reference uncertainty') if defined else None
    accepted=[]
    trial_ids=[]
    pending=[]
    saved={r['trial']:r for r in records(sid,'trial') if r['experiment']==eid}
    with storage.connect() as db:
        old=db.execute("SELECT body FROM cal_records WHERE setup=? AND kind='campaign' AND natural_key=?",(sid,eid)).fetchone()
        if old:
            previous=json.loads(old[0])
            require(previous.get('rheology')==behavior,'The archived flow evidence is frozen. Use the original declaration.')
            require(previous['role']==role and previous['fluid']==data.get('fluid',exp['fluid']) and
                    previous['batch']==data.get('batch','') and previous['reference_cp']==cp and
                    previous['reference_T']==temp and previous['uncertainty']==unc and previous['reference']==data.get('source',''),
                    'Campaign identity and reference role are frozen.')
        for trial in storage.list_trials(eid):
            folder=Path(trial['folder'])
            raw=(folder/'raw.csv').read_bytes()
            snapshot=json.loads((folder/'metadata.json').read_bytes())
            previous=saved.get(trial['id'])
            if previous:
                require(previous['raw_sha256']==digest(raw) and previous['metadata']==snapshot,'Archived trial contents changed.')
                trial_ids.append(previous['id'])
                if previous['status']=='eligible' and trial['accepted']:accepted.append(previous['id'])
                continue
            temps=[snapshot.get(k) for k in ('temp_start','temp_end')]
            quality=(eligible and trial['source']=='physical' and trial['accepted'] and not trial['features'].get('fatal')
                     and trial['analysis'].get('automated_quality_passed') and trial['temperature'] is not None
                     and all(isinstance(t,(int,float)) and -55<=t<=125 and t!=85 for t in temps)
                     and abs(temps[0]-temps[1])<=.5 and snapshot.get('stretch_mm') is not None)
            if quality and 'placement' in rig:
                quality=0 < abs(float(snapshot['stretch_mm'])) < rig['placement']['available_mm']
            vector=wave=alpha=None
            flags=[]
            repairs=0
            if quality:
                try:
                    capture=load(trial['id'])
                    require(len(capture.ticks)>=100 and snapshot.get('reason')=='COMPLETE','Incomplete physical capture.')
                    ctx=Context(capture)
                    flags=ctx.signal['flags']
                    repairs=int(np.sum(ctx.signal.get('interpolated',0))+np.sum(ctx.signal.get('spike_axes',0)))
                    quality=not flags and ctx.signal.get('hold') and ctx.signal.get('tail')
                except (ValueError,TypeError) as exc:
                    quality=False
                    flags=[str(exc)]
            if quality:
                vector=science.feature_vector(trial['features'],exp['density'],trial['temperature']) if exp['method']=='direct' else None
                if vector is not None:vector=np.asarray(vector).tolist()
                try:
                    w=ctx.fluid()
                    wave=w.y.tolist()
                    alpha=float(w.qa) if np.isfinite(w.qa) else None
                except ValueError:pass
            usable=bool(quality and defined and abs(trial['temperature']-temp)<=.5 and exp['metadata'].get('density_uncertainty'))
            body=dict(experiment=eid,trial=trial['id'],date=trial['created'],units='us, counts, kg/m3, mm, C, cP',quality=bool(quality),
                      metadata=snapshot,reference=data.get('source',''),uncertainty=unc,
                      status='eligible' if usable else 'diagnostic',vector=vector,wave=wave,alpha=alpha,
                      density=exp['density'],density_u=exp['metadata'].get('density_uncertainty'),temperature=trial['temperature'],
                      stroke=snapshot.get('stretch_mm'),reason=trial['reason'],accepted=bool(trial['accepted']),
                      flags=flags,repairs=repairs)
            pending.append((trial['source'],trial['id'],body,raw,usable))
        body=dict(fluid=data.get('fluid',exp['fluid']),batch=data.get('batch',''),date=exp['created'],
                  reference_cp=cp,reference_T=temp,uncertainty=unc,reference=data.get('source',''),
                  units='cP, C',experiment=eid,kind_label=exp['kind'],target=max(5,exp['target_trials']),
                  status='registered')
        if behavior:body['rheology']=behavior
        # Finish all numerical work before taking the SQLite writer lock.
        db.execute('BEGIN IMMEDIATE')
        save(db,sid,'campaign',role,condition.get('source','unknown'),eid,body,encode(exp['id']).encode())
        for origin,tid,record,raw,usable in pending:
            key=save(db,sid,'trial',role,origin,tid,record,raw)
            trial_ids.append(key)
            if usable:accepted.append(key)
    return dict(archived=len(trial_ids),eligible=len(accepted),role=role)


def groups_for(sid,method):
    campaigns=records(sid,'campaign')
    trials=records(sid,'trial')
    groups=[]
    for c in campaigns:
        if c['role']=='diagnostic':continue
        all_trials=[r for r in trials if r['experiment']==c['experiment']]
        ok=[r for r in all_trials if r['status']=='eligible' and
            (r['vector'] is not None if method=='empirical' else r['wave'] is not None)
            and (method!='continuous' or r['alpha'] is not None)]
        ok=[r for r in ok if storage.get_trial(r['trial'])['accepted']]
        if len(ok)<c['target']:continue
        days={r['date'][:10] for r in ok}
        require(len(days)==1,'Split campaigns spanning acquisition days into independent conditions.')
        groups.append(dict(c,rows=ok,total=len(all_trials),fluid=c['fluid'].strip().casefold(),
                           day=next(iter(days)),mu=c['reference_cp']))
    return groups


def representation(groups):
    # One vote per fluid. Equal campaign weight within fluid and equal repeat weight within campaign.
    by=defaultdict(list)
    for g in groups:by[g['fluid']].append(g)
    return by


def empirical(groups):
    by=representation(groups)
    for samples in by.values():
        require(np.ptp([np.log(g['mu']) for g in samples])<=.05,'Separate empirical campaigns with temperature-dependent reference properties.')
    summary=[dict(mu=np.exp(np.mean(np.log([g['mu'] for g in samples]))),
                  vectors=[np.mean([r['vector'] for r in g['rows']],axis=0) for g in samples])
             for samples in by.values()]
    m=science._model_from_groups(summary)
    m={k:v.tolist() for k,v in m.items()}
    errors=[]
    for fluid in by:
        train=[g for g in groups if g['fluid']!=fluid]
        reduced=representation(train)
        fit=science._model_from_groups([dict(mu=np.exp(np.mean(np.log([g['mu'] for g in samples]))),
                vectors=[np.mean([r['vector'] for r in g['rows']],axis=0) for g in samples]) for samples in reduced.values()])
        for g in by[fluid]:
            errors.append(abs(science._predict(fit,np.mean([r['vector'] for r in g['rows']],axis=0))/g['mu']-1))
    return m,dict(leave_fluid_out=errors,fit_ok=np.median(errors)<=.20 and max(errors)<=.40)


def continuous(groups,rig):
    from scipy.optimize import least_squares
    by=representation(groups)
    rows=[(g,r,1/np.sqrt(len(g['rows'])*len(by[g['fluid']]))) for g in groups for r in g['rows']]
    # Share simulated curves across repeated observations at identical conditions.
    settings=sorted(set((g['mu'],r['density'],r['stroke']) for g,r,_ in rows))
    indices=[settings.index((g['mu'],r['density'],r['stroke'])) for g,r,_ in rows]
    weights=np.array([w for _,_,w in rows])
    observed=np.array([r['wave'][::4] for _,r,_ in rows])
    alpha=np.array([r['alpha'] for _,r,_ in rows])
    amp=np.array([a/1000 for _,_,a in settings])
    def residual(z):
        p=calibrate.decode(z,rig)
        pp=[forward.profile_params(mu/1000,rho,p,a/1000) for mu,rho,a in settings]
        x=forward.simulate(pp,seconds=8,fs=40,substeps=4,nmem=24)[1][:,::8]/amp[:,None]
        a,b=z[-2:]
        predicted=x+a*(x*x-x)+b*(x**3-x)
        priors=(z-calibrate.START)/np.array([max(.001,rig['mass_u_g']/rig['mass_g']),
            max(.005,rig['k_u_Nm']/rig['k_Nm']),max(.001,rig['length_u_mm']/rig['sphere_diameter_mm']),
            1.5,.8,.7,.8,.003,180,.3,.15])
        return np.r_[((predicted[indices]-observed)*weights[:,None]/.015).ravel(),
                      (a-alpha)*weights/.018,priors]
    set_num_threads(min(2,get_num_threads()))
    starts=[calibrate.START,calibrate.START+np.array([0,0,0,.2,.1,.15,.1,0,5,.02,-.015])]
    def jacobian(z):
        # Relative steps at zero can produce identical float32 forward curves.
        step=.0002*(calibrate.HIGH-calibrate.LOW)
        base=residual(z)
        columns=[]
        for i,h in enumerate(step):
            if z[i]+h>calibrate.HIGH[i]:h=-h
            shifted=z.copy()
            shifted[i]+=h
            columns.append((residual(shifted)-base)/h)
        return np.column_stack(columns)
    fits=[least_squares(residual,s,bounds=(calibrate.LOW,calibrate.HIGH),x_scale='jac',jac=jacobian,
                        max_nfev=55,ftol=2e-5,xtol=2e-5,gtol=2e-5) for s in starts]
    f=min(fits,key=lambda f:f.cost)
    jac=f.jac[:-11]*(calibrate.HIGH-calibrate.LOW)
    sv=np.linalg.svd(jac,compute_uv=False)
    cov=np.linalg.pinv(jac.T@jac)
    std=np.sqrt(np.maximum(1e-20,np.diag(cov)))
    corr=cov/np.outer(std,std)
    obs_ok=observation(*f.x[-2:])>=.04
    p=calibrate.decode(f.x,rig)
    check_profile(p,max(amp))
    residual_rms=float(np.sqrt(np.mean(residual(f.x)[:observed.size]**2))*.015)
    return p,dict(multistart_costs=[s.cost for s in fits],singular_values=sv.tolist(),
                  parameter_correlation=corr.tolist(),weighted_wave_rms=residual_rms,
                  fit_ok=bool(obs_ok and f.success and sv[-1]>sv[0]*1e-5 and residual_rms<=.06
                  and abs(fits[0].cost-fits[1].cost)<max(.01,.05*f.cost)))


def build_fluid(groups,rig,method):
    train=[g for g in groups if g['role']=='training']
    held=[g for g in groups if g['role'] in ('holdout','validation')]
    require(len(set(g['fluid'] for g in train))>=(4 if method=='empirical' else 3),'More distinct qualified training fluids required.')
    require(len(set(g['mu'] for g in train))>=3,'Need at least three independent property levels.')
    for g in held:
        require(all(g['fluid']!=t['fluid'] and g['batch'].strip().casefold()!=t['batch'].strip().casefold()
                    and g['day']!=t['day'] for t in train),'Hold out entire fluid identities, batches and acquisition days.')
    hashes=[r['raw_sha256'] for g in groups for r in g['rows']]
    require(len(set(hashes))==len(hashes),'Duplicate raw release across campaign observations.')
    samples=[r for g in train for r in g['rows']]
    domain={k:[min(r[k] for r in samples),max(r[k] for r in samples)] for k in ('density','temperature','stroke')}
    domain['mu']=[min(g['mu'] for g in train),max(g['mu'] for g in train)]
    if method=='empirical':
        m,metrics=empirical(train)
        spread=np.ptp(domain['stroke'])
        metrics['fit_ok'] &= spread<=max(3,.12*np.mean(domain['stroke']))
    elif method=='continuous':m,metrics=continuous(train,rig)
    else:m,metrics=discrete_profile(train)
    m['domain']=domain
    m['reference_fraction_u']=max(g['uncertainty']/g['mu'] for g in train)
    if method=='empirical':
        m['validation_rms']=float(np.sqrt(np.mean(np.square(metrics['leave_fluid_out']))))
        m['temperature_u_C']=rig['temperature_u_C']
    checks=[]
    for g in held:
        vals=[]
        coverage=[]
        for r in g['rows']:
            try:
                pred=predict(m,method,[r])
                cp=pred['candidate_cP']
                bounds=interval(m,[r],cp)['interval_cP'] if method=='empirical' else pred['range_cP']
                coverage.append(bounds[0]<=g['mu']<=bounds[1])
                vals.append(cp)
            except ValueError:coverage.append(False)
        all_ok=len(vals)==len(g['rows'])
        est=np.mean(vals) if vals else None
        sd=np.std(vals,ddof=1) if len(vals)>1 else None
        rel=(est/g['mu']-1) if est is not None else None
        cv=sd/est if sd is not None and est else None
        checks.append(dict(fluid=g['fluid'],batch=g['batch'],day=g['day'],role=g['role'],experiment=g['experiment'],
                           mean_cP=est,sd_cP=sd,reference_cP=g['mu'],bias_fraction=rel,cv=cv,reference_u_cp=g['uncertainty'],density=g['rows'][0]['density'],
                           covered=all(coverage),coverage_fraction=np.mean(coverage),
                           rejection_rate=1-len(g['rows'])/g['total'],passed=bool(all_ok and rel is not None and abs(rel)<=.10 and cv is not None and cv<=.05)))
    metrics.update(checks=checks,train_fluids=len(representation(train)),passed=bool(metrics['fit_ok']
                   and any(c['role']=='holdout' for c in checks) and all(c['passed'] and c['covered'] for c in checks)))
    return m,metrics


def predict(m,method,rows):
    domain=m['domain']
    for r in rows:
        for key,tolerance in [('temperature',.5),('density',r.get('density_u') or 0),('stroke',.25)]:
            require(domain[key][0]-tolerance<=r[key]<=domain[key][1]+tolerance,'Outside calibrated '+key+' range.')
    if method=='empirical':
        vectors=np.array([r['vector'] for r in rows])
        training=np.array(m['A'])
        margin=np.array([.10,.22,.30,.08,.10])
        require(np.all(vectors>=training.min(0)-margin) and np.all(vectors<=training.max(0)+margin),'Outside reference feature coverage.')
        log_mu=m['coef'][0]+((vectors-m['center'])/m['scale'])@np.array(m['coef'][1:])
        # Shared log-viscosity least squares, with equal total weight per stroke.
        strokes=np.array([round(r['stroke'],1) for r in rows])
        cp=np.exp(np.mean([np.mean(log_mu[strokes==s]) for s in np.unique(strokes)]))
        result=dict(candidate_cP=cp)
    else:
        b=bank() if method=='bank' else None
        mu=b['mu'] if b else np.geomspace(.35,15000,121)
        losses=[]
        for r in rows:
            if method=='continuous':
                require(r['alpha'] is not None,'Enhanced references required.')
                pp=[forward.profile_params(x/1000,r['density'],m,r['stroke']/1000) for x in mu]
                x=forward.simulate(pp,seconds=8,fs=40,substeps=4,nmem=24)[1][:,::2]/(r['stroke']/1000)
                wave=forward.magnetic(x,m['curvature'],m['cubic_sensor'])[None]
            else:wave=curves(b,r['density'],r['stroke'])[m['profiles']]
            losses.append(np.mean((wave-np.array(r['wave']))**2,axis=-1))
        # Profile identity and viscosity are shared across strokes. Weight each stroke once.
        grouped=defaultdict(list)
        for r,l in zip(rows,losses):grouped[round(r['stroke'],1)].append(l)
        loss=np.mean([np.mean(ll,axis=0) for ll in grouped.values()],axis=0)
        if method=='bank':
            weights=np.maximum(m['weights'],1e-12)
            loss=loss-2*.04**2/12*np.log(weights/weights.max())[:,None]
        result=profile_loss(mu,loss)
        require(result['minimum']<=.06**2,'Model mismatch.')
        cp=result['candidate_cP']
    require(domain['mu'][0]<=cp<=domain['mu'][1],'Outside independent reference viscosity range.')
    return result


def interval(model,rows,cp):
    """First-order propagation in log space with shared density in dynamic and kinematic results."""
    slope=np.array(model['coef'][1:])/model['scale']
    rho=float(np.mean([r['density'] for r in rows]))
    ur=max(r['density_u']/r['density'] for r in rows)
    ut=model['temperature_u_C']/20
    vectors=np.array([r['vector'] for r in rows])
    # The full within-release covariance propagates correlated derived features.
    # Repeated releases do not shrink shared calibration, thermometer or density errors.
    scatter=np.var(vectors@slope,ddof=1) if len(rows)>1 else 0.
    common=scatter+model['reference_fraction_u']**2+model['validation_rms']**2+(slope[4]*ut)**2
    u=float(np.sqrt(common+(slope[3]*ur)**2))
    un=float(np.sqrt(common+((slope[3]-1)*ur)**2))
    return dict(interval_cP=(cp*np.exp([-2*u,2*u])).tolist(),kinematic_cSt=1000*cp/rho,
                interval_cSt=(1000*cp/rho*np.exp([-2*un,2*un])).tolist(),relative_u=u,
                repeat_log_sd=float(np.sqrt(scatter)),basis='Approximate k=2 propagation with whole-fluid validation discrepancy.')
