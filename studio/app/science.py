"""Traceable signal processing, guarded direct-magnetic damping and reference-fluid regression.
Raw sensor values are immutable and a simulation never counts as experimental training.
"""
from __future__ import annotations
import math, json, statistics
import numpy as np
from scipy.signal import find_peaks
from scipy.stats import linregress
from . import storage
from engines.v4 import final4_python
from engines.v4 import final4
try:
    from engines.v6 import analysis as ensemble6
    V6_AVAILABLE=True
except ImportError:
    from engines.v6 import analysis_v5 as ensemble6
    V6_AVAILABLE=False


def safe_json(obj):
    if isinstance(obj,dict):return {str(k):safe_json(v) for k,v in obj.items()}
    if isinstance(obj,(list,tuple,set)):return [safe_json(v) for v in obj]
    if isinstance(obj,np.ndarray):return safe_json(obj.tolist())
    if isinstance(obj,np.generic):return safe_json(obj.item())
    if isinstance(obj,(float,int)) and not math.isfinite(float(obj)):return None
    return obj


def ruler_speed(t, z_mm, width=21):
    """Interior 99th percentile in m/s for a screened, regularly sampled signed ruler."""
    from scipy.signal import savgol_filter
    dt=float(np.median(np.diff(t)))
    vz=savgol_filter(z_mm*.001,width,3,deriv=1,delta=dt,mode='interp')
    edge=width//2
    return float(np.percentile(np.abs(vz[edge:-edge]),99))


def direct_features(meta,raw,position_mode=False,profile_id=None,*,full_trace=False,experiment=None,source=None):
    """Feed captured VS5 data to original V6 gates, plus original FINAL4 period/decay diagnostics."""
    features,observed=ensemble6.prepare(meta,raw)
    features=safe_json(features)
    final=None; chart=[]
    # Reproduce FINAL4 for its documented 15 sec/1700 sample scope, retaining the full 20s v6 result.
    start=0;end=min(len(raw),1700)
    if end-start>=100:
        first=raw[start][1]; f4rows=[(int((r[1]-first)//1000),int(r[2]),int(r[3]),int(r[4]),int(r[5])) for r in raw[start:end]]
        try:final=final4.analyze(f4rows,meta.get('eq'))
        except (ValueError,IndexError,TypeError,OverflowError) as exc:features.setdefault('warnings',[]).append('FINAL4 diagnostics unavailable: '+str(exc))
    if observed is not None:
        t,y=observed; length=min(len(t),850);ix=np.unique(np.linspace(0,len(t)-1,length,dtype=int));chart=[[float(t[j]),float(y[j])] for j in ix]
    elif len(raw):
        idx=np.linspace(0,len(raw)-1,min(850,len(raw)),dtype=int)
        chart=[[raw[j][1]/1e6,raw[j][4]] for j in idx]
    if final:
        features['final4']={k:final.get(k) for k in ['flags','model','quality_flags','frequency_screened',
             'frequency_hz','omega_d_rad_s','period_s','observed_decay_index_per_s','relative_linear_loss_per_s',
             'normalized_integral_5s','mechanical_beta_per_s','model_beta_per_s','model_zeta',
             'calibration_candidate','sample_rate_hz','held_release']}
        # Prefer guarded v6 E5/D for viscosity; v4 is a separate historical diagnostic.
        if final.get('model_beta_per_s') is not None:
            features['model_beta_conditional_per_s']=final.get('model_beta_per_s')
            features['model_zeta_conditional']=final.get('model_zeta')
    features['motion_basis']='direct magnetic'
    if position_mode:
        from .m3.ruler import track
        try:
            data,receipt=track(experiment,source,profile_id,meta,raw)
        except (ValueError,KeyError,TypeError,OverflowError) as exc:
            features.setdefault('warnings',[]).append('Displacement withheld. '+str(exc))
            features['distance_mode_status']='UNVALIDATED'
        else:
            t,z=np.asarray(data).T
            ix=np.linspace(0,len(t)-1,min(700,len(t)),dtype=int)
            features.update(distance_mode_status='POSITION_TRACKING',ruler=receipt,
                            motion_basis='direct magnetic with calibrated signed displacement',
                            distance_chart=[[float(t[i]),float(z[i])] for i in ix],
                            calibrated_z_peak_to_peak_mm=float(np.ptp(z)))
            intervals=np.diff(t)
            dt=float(np.median(intervals))
            if dt>0 and np.max(abs(intervals-dt))<=.1*dt and np.ptp(z)>2*receipt['uncertainty_mm']:
                features['peak_velocity_m_s']=ruler_speed(t,z)
                features.setdefault('warnings',[]).append('Velocity is a filtered derivative estimate. Differentiation amplifies noise.')
            else:
                features.setdefault('warnings',[]).append('Velocity withheld for irregular timing or motion within ruler uncertainty.')
            k,_=find_peaks(z,prominence=max(1.,np.std(z)*.08),distance=20)
            if len(k)>=4:
                fit=linregress(t[k],np.log(np.maximum(1e-3,np.abs(z[k]))))
                if fit.slope<0 and fit.rvalue**2>.8:features['displacement_decay_candidate_per_s']=-float(fit.slope)
    if full_trace:
        return features,chart,observed
    return features,chart


def feature_vector(f,density,temp):
    """Dimensionless or log features for small-data empirical learning; missing features make a trial ineligible."""
    period=f.get('period_s')
    if period is None:period=(f.get('final4') or {}).get('period_s')
    E5=f.get('E5_signal_s')
    D=f.get('magnetic_decay_index_per_s')
    if D is None:D=(f.get('final4') or {}).get('observed_decay_index_per_s')
    if period is None or E5 is None or D is None or temp is None:return None
    try:
        vals=(float(period),float(E5),float(D),float(density),float(temp))
    except (ValueError,TypeError,OverflowError):return None
    if not all(map(math.isfinite,vals)) or vals[0]<=0 or vals[1]<=0 or vals[2]<0 or vals[3]<=0 or not -20<=vals[4]<=85:
        return None
    return np.array([math.log(vals[0]),math.log(max(vals[1],1e-5)),math.log1p(vals[2]),
                     math.log(vals[3]/1000), (vals[4]-25)/20],dtype=float)


def acceptability(features,meta):
    fatal=list(features.get('fatal',[]));warn=list(features.get('warnings',[]))
    if meta.get('reason')!='COMPLETE':fatal.append('Recording ended: '+str(meta.get('reason')))
    if features.get('max_field',0)>=18000:fatal.append('Field exceeds conservative advisory; move sensor farther.')
    if features.get('sample_rate_hz') is None or not 80<=features.get('sample_rate_hz',0)<=120:fatal.append('Fresh-sample rate outside 80–120 Hz.')
    # Allow nonoscillatory mode as a valid transient diagnostic, but ML features need period and D separately.
    if features.get('E5_signal_s') is None:warn.append('No qualified E5 feature; full 5 s post-release signal needed.')
    return not fatal, '; '.join(dict.fromkeys(fatal)) if fatal else ('Qualified magnetic capture (fluid learning also requires independent standards)' if not warn else 'Qualified with cautions: '+'; '.join(warn[:2]))


def summarize_experiment(eid):
    from .acquisition import failed_transfers
    from .reports import completion, disposition
    exp=storage.get_experiment(eid); trials=storage.list_trials(eid)
    good=[r for r in trials if disposition(r)=='Physical · accepted']
    report=completion(exp,trials)
    groups=[g for g in report['groups'] if g['label']=='Physical · accepted']
    # The older flat API cannot represent multiple conditions safely.
    stats=groups[0]['statistics'] if len(groups)==1 else {}
    practice=sum(disposition(t)=='Demo · practice' for t in trials)
    return {'experiment':exp,'attempts':len(trials),'accepted':len(good),'target':exp['target_trials'],
           'completion':report,
           'practice_completed':practice,'incomplete_transfers':failed_transfers(eid),
           'complete':len(good)>=exp['target_trials'],'statistics':stats,'trials':trials,
           'quality':'Ready for model analysis' if len(good)>=exp['target_trials'] else f"{len(good)} of {exp['target_trials']} accepted physical trials"}


def _trainset(apparatus):
    examples=[]
    for e in storage.list_experiments():
        if e['kind']!='known' or e['apparatus']!=apparatus or not e.get('reference_cp') or e['method']!='direct':
            continue
        condition=e['metadata'].get('condition')
        if condition and condition['apparatus']!=_apparatus_signature(apparatus):
            continue
        valid=[];temperatures=[];stretches=[]
        for x in storage.list_trials(e['id']):
            if x['accepted']!=1 or x['source']!='physical' or x['features'].get('fatal'):
                continue
            if not x['analysis'].get('automated_quality_passed',bool(x['accepted'])):
                continue
            temp=x['temperature']
            vec=feature_vector(x['features'],e['density'],temp)
            if vec is None:continue
            stretch=x['features'].get('measured_release_mm',e['metadata'].get('release_mm'))
            try:stretch=float(stretch)
            except (ValueError,TypeError):continue
            if not math.isfinite(stretch) or not 4<=stretch<=45:continue
            valid.append(vec);temperatures.append(float(temp));stretches.append(stretch)
        if len(valid)<max(3,e['target_trials']):continue
        examples.append({'fluid':e['fluid'],'mu':float(e['reference_cp']),'vectors':valid,
                         'temperature':statistics.mean(temperatures),'release_mm':statistics.mean(stretches),
                         'temperature_samples':temperatures,'id':e['id']})
    # Repeated releases of one reference remain one fluid-group: no row leakage.
    return examples


def _apparatus_signature(apparatus):
    record=storage.get_apparatus(apparatus)
    if record is None:return None
    return {key:record.get(key) for key in ('geometry','k','mass_kg','radius_m','vessel_mm')}


def _model_from_groups(groups):
    A=np.stack([np.mean(g['vectors'],axis=0) for g in groups]);y=np.log([g['mu'] for g in groups])
    # Regularize to avoid pseudoscientific perfect interpolation through 4 reference points.
    mean=A.mean(axis=0);scale=np.maximum(A.std(axis=0),np.array([.04,.1,.1,.02,.08]))
    Z=(A-mean)/scale;X=np.column_stack([np.ones(len(Z)),Z]);reg=np.diag([.001,1.0,1.0,1.0,2.5,2.5]);coef=np.linalg.solve(X.T@X+reg,X.T@y)
    return {'center':mean,'scale':scale,'coef':coef,'A':A,'y':y}

def _predict(m,feature):
    x=np.r_[1.,(feature-m['center'])/m['scale']]
    return float(np.exp(x@m['coef']))

def train_model(apparatus='prototype-1'):
    groups=_trainset(apparatus)
    n=len(groups)
    if n<3:raise ValueError(f'{n} distinct qualifying known-fluid conditions. Need at least 3, and 4+ for independent cross-validation.')
    M=_model_from_groups(groups)
    lo,hi=min(g['mu'] for g in groups),max(g['mu'] for g in groups)
    # Withholding whole fluid identities avoids train/test leakage from repeated
    # concentrations, temperatures or replicate experiments of the same liquid.
    fluid_names=sorted(set(g['fluid'].strip().casefold() for g in groups))
    errors=[]
    if len(fluid_names)>=4:
        for held in fluid_names:
            train=[g for g in groups if g['fluid'].strip().casefold()!=held]
            test=[g for g in groups if g['fluid'].strip().casefold()==held]
            try:
                model=_model_from_groups(train)
                errors.extend(abs(_predict(model,np.mean(g['vectors'],axis=0))-g['mu'])/g['mu'] for g in test)
            except (ValueError,np.linalg.LinAlgError):errors.extend([10.]*len(test))
    metrics={'groups':n,'measured_releases':sum(len(g['vectors']) for g in groups),
             'unique_fluids':sorted(set(g['fluid'] for g in groups)),
             'leave_one_fluid_out_relative_errors':errors,'median_holdout_relative_error':statistics.median(errors) if errors else None,
             'max_holdout_relative_error':max(errors) if errors else None,'reference_cP_interval':[lo,hi],
             'training_ids':[g['id'] for g in groups]}
    release_values=[g['release_mm'] for g in groups]
    median_release=statistics.median(release_values)
    release_range=max(release_values)-min(release_values)
    comparable_release=release_range<=max(3.,.12*median_release)
    metrics['reference_release_range_mm']=[min(release_values),max(release_values)]
    metrics['reference_stretches_comparable']=comparable_release
    valid=(n>=4 and len(fluid_names)>=4 and bool(errors)
           and metrics['median_holdout_relative_error']<=.2
           and metrics['max_holdout_relative_error']<=.4 and comparable_release)
    state='VALIDATED_EMPIRICAL_IN_SCOPE' if valid else 'RESEARCH_ONLY_NOT_VALIDATED'
    params={'coef':M['coef'].tolist(),'center':M['center'].tolist(),'scale':M['scale'].tolist(),
            'mu_interval':[lo,hi], 'temperatures':[g['temperature'] for g in groups],
            'training_features':M['A'].tolist(), 'method':'direct',
            'release_mm_reference':median_release,
            'apparatus_signature':_apparatus_signature(apparatus)}
    uid=__import__('uuid').uuid4().hex
    with storage.connect() as db:
        db.execute('INSERT INTO fluid_models(id,created,apparatus,name,method,state,training,metrics,parameters,active) VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (uid,storage.now(),apparatus,'Reference-learned magnetic response · '+storage.now()[:10],
                    'regularized multivariate log-viscosity',state,json.dumps(metrics['training_ids']),json.dumps(metrics),json.dumps(params),0))
        storage.audit(db,'operator','fit_empirical_model',f'{uid} {state}')
    return {'id':uid,'state':state,'metrics':metrics,'parameters':params,
            'interpretation':'Whole fluid identities held out, with release geometry checked. Failed models remain research-only; this is not certified physical accuracy.'}


def models(apparatus=None):
    with storage.connect() as db:
        d=storage.rows(db,'SELECT * FROM fluid_models '+('WHERE apparatus=? ' if apparatus else '')+'ORDER BY created DESC',((apparatus,) if apparatus else ()))
    for r in d:
        for k in ('metrics','parameters','training'):r[k]=json.loads(r[k])
    return d


def infer_empirical(experiment_id,model_id=None):
    summary=summarize_experiment(experiment_id);e=summary['experiment']
    if e['apparatus'].startswith('rig-'):
        from .m3.service import evaluate
        try:r=evaluate(dict(setup=e['apparatus'],method='empirical',experiments=[experiment_id]))
        except ValueError as exc:return {'status':'WITHHOLD / RETEST','message':str(exc)}
        if r['status']=='validated physical measurement':
            return dict(r,status='CALIBRATED_ESTIMATE',dynamic_viscosity_cP=r['candidate_cP'],
                        kinematic_viscosity_cSt=r['kinematic_cSt'],indicative_error_fraction=r['relative_u'])
        return dict(r,message=r['reason'])
    condition=e['metadata'].get('condition')
    if condition and condition['apparatus']!=_apparatus_signature(e['apparatus']):
        return {'status':'APPARATUS_CHANGED','message':'The setup differs from the recorded experiment.'}
    if e['kind'] not in ('unknown','blind'):
        return {'status':'NOT_UNKNOWN_SAMPLE','message':'Use this action only for an unknown-fluid experiment.'}
    good=[t for t in summary['trials'] if t['accepted'] and t['source']=='physical'
          and not t['features'].get('fatal')
          and t['analysis'].get('automated_quality_passed',bool(t['accepted']))]
    if not good:return {'status':'INSUFFICIENT_TRIALS','message':'No accepted physical trials. Demo and synthetic data are not eligible.'}
    candidates=[];stretches=[];recorded_temps=[]
    for t in good:
        temp=t['temperature']
        vec=feature_vector(t['features'],e['density'],temp)
        if vec is None:continue
        actual_mm=t['features'].get('measured_release_mm',e['metadata'].get('release_mm'))
        try:actual_mm=float(actual_mm)
        except (TypeError,ValueError):continue
        if not math.isfinite(actual_mm):continue
        candidates.append(vec);stretches.append(actual_mm);recorded_temps.append(float(temp))
    if len(candidates)<max(3,e['target_trials']):return {'status':'INSUFFICIENT_QUALIFIED_FEATURES','message':f'Need {e["target_trials"]} accepted measurements containing period, E5 and magnetic decay; have {len(candidates)}.'}
    available=models(e['apparatus']);m=next((x for x in available if x['id']==model_id),None) if model_id else next((x for x in available if x['active']),None)
    if m is None or not m['active']:return {'status':'NO_VALIDATED_REFERENCE_MODEL','message':'Use the calibration hub to validate and approve a reference model.'}
    params=m['parameters']
    if params.get('method')!='direct' or e['method']!='direct':
        return {'status':'METHOD_MISMATCH','message':'The selected reference model is for direct magnetic acquisition, not displacement mode.'}
    if params.get('apparatus_signature')!=_apparatus_signature(e['apparatus']):
        return {'status':'APPARATUS_CHANGED','message':'Spring, mass, radius, vessel or geometry changed since training. Revalidate the reference model.'}
    ref_stretch=params.get('release_mm_reference')
    if ref_stretch is None or any(abs(mm-ref_stretch)>max(3.,.12*ref_stretch) for mm in stretches):
        return {'status':'RELEASE_MISMATCH','message':'The held stretch differs from the reference-fluid calibration. Match the release amplitude or make a separate calibrated model.'}
    trained_temps=params.get('temperatures',[])
    if not trained_temps or any(t is None for t in trained_temps) or any(not min(trained_temps)-2<=t<=max(trained_temps)+2 for t in recorded_temps):
        return {'status':'TEMPERATURE_OUT_OF_SCOPE','message':'The measured fluid temperature lies outside the reference temperatures (plus 2 C tolerance). Add a reference at this temperature.'}
    baseline=np.array(params.get('training_features',[]),dtype=float)
    if baseline.ndim!=2 or baseline.shape[1]!=5:
        return {'status':'INVALID_MODEL','message':'Reference feature coverage is unavailable; retrain with the current software.'}
    min_f=baseline.min(axis=0)-np.array([.10,.22,.30,.08,.10])
    max_f=baseline.max(axis=0)+np.array([.10,.22,.30,.08,.10])
    if any(np.any((v<min_f)|(v>max_f)) for v in candidates):
        return {'status':'OUTSIDE_REFERENCE_FEATURES','message':'Observed frequency/decay/density/temperature is outside learned reference coverage. Add compatible reference liquids rather than extrapolating.'}
    coef=np.array(params['coef']);center=np.array(params['center']);scale=np.array(params['scale'])
    predictions=[float(np.exp(np.r_[1.,(v-center)/scale]@coef)) for v in candidates]
    lo,hi=params['mu_interval'];outside=any(not lo<=z<=hi for z in predictions)
    d=float(e['density']);point=statistics.mean(predictions);sd=statistics.stdev(predictions) if len(predictions)>1 else None
    if m['state']!='VALIDATED_EMPIRICAL_IN_SCOPE' or outside:return {'status':'RESEARCH_ONLY',
        'message':'The proposed result lies outside the independently validated reference range, or the reference model failed validation.',
        'predicted_candidate_cP':point,'model':m['id'],'compatible_reference_cP':[lo,hi]}
    metrics=m['metrics'];holdout=metrics.get('median_holdout_relative_error',0)
    indicative=max(holdout,sd/point if sd and point else 0)
    return {'status':'CALIBRATED_ESTIMATE','dynamic_viscosity_cP':point,'kinematic_viscosity_cSt':1000*point/d,
            'repeat_sd_cP':sd,'relative_validation_error_median':holdout,'indicative_error_fraction':indicative,
            'model_id':m['id'],'reference_range_cP':[lo,hi],
            'message':'Empirical estimate within tested references. Uncertainty is indicative; certified accuracy still needs independent physical validation.'}


def suggestions(apparatus='prototype-1'):
    groups=_trainset(apparatus)
    if not groups:return ['Begin with a measured known-water reference, then independent glycerol mixtures and known-viscosity oil.']
    out=[]
    if len(groups)<4:out.append(f'Only {len(groups)} qualifying distinct fluid conditions. Collect at least {4-len(groups)} additional reference fluids spanning viscosity.')
    temps=[g['temperature'] for g in groups if g['temperature'] is not None]
    if temps and max(temps)-min(temps)>5:out.append('Reference temperatures vary by more than 5°C. Match temperature or calibrate temperature dependence separately.')
    mus=sorted(g['mu'] for g in groups)
    if len(mus)>=2:
        gaps=sorted(zip(mus,mus[1:]),key=lambda t:t[1]/t[0],reverse=True)
        out.append(f'Add a reference near {math.sqrt(gaps[0][0]*gaps[0][1]):.3g} cP to fill the largest log-viscosity coverage gap.')
    return out or ['Reference coverage is good; validate against an independent held-out fluid.']
