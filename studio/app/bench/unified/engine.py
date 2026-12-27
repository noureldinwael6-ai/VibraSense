"""Offline decision and provenance layer for the measured bottom-mounted rig."""
import csv
import json
import math
from functools import lru_cache

import numpy as np

from ... import storage
from .. import catalog, model, signal
from ..v3 import measured
from . import fusion, observe

ROOT = fusion.ROOT
VERSION = 'unified-2/reader6'
ANCHORS = json.loads((ROOT/'anchors.json').read_text())
RANGE = json.loads((ROOT/'models/range.json').read_text())
with (ROOT/'lab/references.csv').open(encoding='utf-8-sig') as stream:
    CATALOG = np.array([(float(x['temp_C']),float(x['rho_kg_m3'])) for x in csv.DictReader(stream)])

ACTIONS = {
    'missing_release':'Record the departure from a visible hold. For a trace CSV, enter its observed release time.',
    'density_required':'Enter the independently measured density in kg/m³.',
    'setup':'Confirm the 60 g bottom-mounted setup and matching sensor settings or use a validated setup calibration.',
    'stale':'Inspect fresh XYZ readings and wiring before repeating.',
    'clipped':'Increase magnet clearance and inspect the entire travel.',
    'timing':'Check for missing frames and repeat at 100 Hz.',
    'control':'Use this recording as a control only.',
    'integrity':'Review the original files and checksums before using this trial.',
    'incomplete':'Recover the complete recording before repeating.',
    'outside_sensor_or_density_range':'Check the density, apparatus and oscillation frequency against the supported range.',
    'wrong_marker':'Return to the recorded release. Manually selected windows remain diagnostic.',
    'temperature_varies':'Repeat at a stable measured temperature within 0.5 °C.',
    'no_resolved_oscillation':'Check for contact or excessive damping. Capture a clean, freely oscillating release.',
}
DEFAULT_ACTION='Check alignment, stroke and noise. Record at least 18 seconds after release.'


def clean(x):
    if isinstance(x,dict):
        return {k:clean(v) for k,v in x.items()}
    if isinstance(x,(list,tuple,np.ndarray)):
        return [clean(v) for v in x]
    if isinstance(x,np.generic):
        x=x.item()
    if isinstance(x,float) and not math.isfinite(x):
        return None
    return x


def profile(exclude):
    """Leave out an exact historical control even if it has been renamed."""
    c=fusion.get_profile()
    if exclude not in ANCHORS['water']:
        return c
    others=[v for h,v in ANCHORS['water'].items() if h!=exclude]
    b,w,y=np.array([[r[k] for r in others] for k in ('decay','omega','reference')])
    c.update(water_rate=np.median(b),water_omega=np.median(w),water_mu=np.median(y),
             water_rate_sd=np.std(b,ddof=1),water_omega_sd=np.std(w,ddof=1),
             water_gain=np.median(y/(b-c['air_rate'])),reference_trials='leave-one-out')
    return c


def sense(t,x,f,marker,rail=32767):
    if marker is None:
        return dict(obs_status='missing_release')
    try:
        ff=observe.extract(t,x,f,marker_s=marker,rail=rail)
    except measured.ERRORS:
        ff=dict(signal='numerics')
    q=observe.observe(t,x,f,release_s=marker,rail=rail,
                      air_hz=fusion.get_profile()['air_omega']/(2*np.pi),precomputed=ff)
    return {**ff,**{'obs_'+k:v for k,v in q.items()}}


# The default apparatus is an unmeasured placeholder, never an alias for a
# measured rig. Only allow a conditional simulation with a verified capture.
GENERIC=model.digest(['prototype-1',7.0,None,None,None,'current_unverified'])


def sensor_signature(r):
    s=r.get('sensor') or {}
    # Ignore only values known to vary during a run. Retain unrecognized settings.
    transient={'configuration_tick_us','temperature_c','temperature_raw_c','temperature_read_us'}
    return {k:v for k,v in s.items() if k not in transient} if isinstance(s,dict) else s


def prototype_capture(r,meta,experiment):
    from ...adaptive import observed_capture
    observed=observed_capture(meta) and 'BEFORE_CUE' in r.get('flags',())
    condition=(experiment.get('metadata') or {}).get('condition') or {}
    expected=dict(k=7.0,mass_kg=None,radius_m=None,vessel_mm=None,geometry='current_unverified')
    wire=meta.get('raw_recording') or {}
    sensor=wire.get('settings') or {}
    if (experiment.get('apparatus')!='prototype-1' or experiment.get('method')!='direct'
            or experiment.get('kind')!='unknown' or condition.get('source')!='physical'
            or condition.get('apparatus')!=expected or condition.get('firmware')!=model.RIG['firmware']
            or r.get('firmware')!=model.RIG['firmware'] or r['original'].get('source')!='physical'
            or r['role']!='unknown' or r.get('manual') is not None or r.get('marker') is not None
            or r.get('raw_sha256') in ANCHORS['water']
            or meta.get('protocol')!='VS5-RAW1-HOLD' or (not observed and meta.get('reason')!='RAW_HOLD_DONE')
            or meta.get('operator_cancelled') or meta.get('unbound')
            or wire.get('stop_reason')!='POST_MARK' or wire.get('end_reason')!='USER'
            or not model.positive(wire.get('return_s')) or not model.positive(r.get('release_s'))
            or (not observed and (not model.positive(meta.get('cue_s')) or r['release_s']<meta['cue_s']))
            or (observed and not 0<=wire['return_s']-r['release_s']<=1.5)
            or meta.get('count')!=r['metrics']['rows'] or not r['metrics']['fresh']
            or r['metrics']['clipped'] or r['metrics']['frame_gaps'] or not r.get('usable')
            or {'STRONG_FIELD','SHIFTED_CUE','STRETCH_SHIFT','UNSTEADY','INCOMPLETE','CONFIG_MISMATCH'}.intersection(r['flags'])):
        return False
    return (sensor_signature(r)==sensor_signature(dict(sensor=sensor)) and
            sensor.get('configuration_matches') is True and sensor.get('profile')==model.RIG['sensor']
            and sensor.get('sample_target_hz')==model.RIG['read_hz']
            and sensor.get('range_gauss')==model.RIG['range_gauss']
            and sensor.get('odr_hz')==model.RIG['odr_hz'] and sensor.get('mode')=='continuous')


@lru_cache(maxsize=256)
def features(home,revision,key):
    with storage.connect() as db:
        r=catalog.load(db,key,revision)
        name,data=db.execute('SELECT filename,data FROM bench_files WHERE hash=?',(r['file'],)).fetchone()
    if model.digest(data)!=r['file']:
        raise ValueError('Stored file changed')
    for _,raw,meta,original in catalog.unpack(data,name):
        if model.digest(raw)==r['raw_sha256']:
            break
    else:
        raise ValueError('Recording unavailable')
    t,x,f,stats,_=signal.observe(raw,r.get('live_meta') or meta)
    if stats['clipped']:
        return dict(obs_status='clipped')
    marker=r.get('marker') if not r.get('original') and r.get('marker') is not None else measured.marker(r)
    experiment=original.get('experiment') or {}
    uncertainty=(experiment.get('metadata') or {}).get('density_uncertainty')
    return dict(sense(t,x,f,marker),release_s=marker,
                prototype_capture=prototype_capture(r,meta,experiment),
                density_uncertainty=uncertainty if model.positive(uncertainty) else None)


def diagnostic(obs,rho,temp,exclude=None):
    status=obs['obs_status']
    if status!='observable':
        return dict(status=status)
    if not model.positive(rho):
        return dict(status='density_required')
    if not 550<=rho<=1450:
        return dict(status='outside_sensor_or_density_range')
    c=profile(exclude)
    raw=dict(obs,density=rho,temp_read=temp)
    out,core=fusion.infer(fusion.columns([raw]),c)
    z=clean({k:v[0] for k,v in out.items()})
    y=z['fusion']
    if not y:
        return dict(status='outside_sensor_or_density_range')
    warnings=[]
    def warn(condition,text):
        if condition:
            warnings.append(text)
    route=z['route']
    warn(route=='slow','Harmonic recovery uses overlapping windows. Near-water bias is possible.')
    warn(route=='library','The estimate depends on simulated liquid relationships.')
    warn(temp is None,'No measured temperature. Temperature-dependent refinement is unavailable.')
    if temp is not None:
        nearest=np.min(np.hypot((CATALOG[:,0]-temp)/10,(CATALOG[:,1]/rho-1)/.05))
        z['catalog_distance']=nearest
        warn(not 5<=temp<=90 or nearest>1,'Outside the local density and temperature neighborhood. Check a matching standard.')
    for k in ('v3_candidate','core','drag_physics_cP'):
        if z.get(k) and max(z[k]/y,y/z[k])>2:
            warnings.append('Models differ by more than twofold. Check the rig and an independent reference.')
            break
    warn(z['empirical_high']>2*z['empirical_low'],'Wide simulated spread. Unlisted fluids can fall outside this range.')
    warn('setup_or_frequency' in z['drag_warning'],'Measured frequency conflicts with the assumed mass or stiffness.')
    warn('strong_damping' in z['drag_warning'],'Strong damping limits observable cycles.')
    warn('sensitivity' in z['drag_warning'],'Drag is sensitive to density, radius and losses. See the stress range.')
    z['decision_basis']={'V3':'Screened transient specialist passed its risk and support checks.',
        'library':'Resolved transient and measured temperature. Specialist withheld.',
        'core':'Resolved transient without a temperature reading.',
        'slow':'Early motion unresolved. Consistent late harmonic windows.'}[route]
    return clean(dict(status='observable',route=route,diagnostic_cP=y,diagnostic_cSt=1000*y/rho,
                      empirical_low=z['empirical_low'],empirical_high=z['empirical_high'],
                      inputs=raw,core_quantiles=core[0],models=z,warnings=warnings))


def release(r,rho):
    meta=dict(key=r['key'],revision=r['revision'],hash=r['raw_sha256'],temperature_C=r.get('temperature_c'),
              density_kg_m3=rho,original=r['original'].get('decision'),flags=r['flags'],reason=r['reason'])
    if r['role'] in ('negative','air') or r['raw_sha256']==ANCHORS['air']:
        return dict(meta,status='control')
    if {'INCOMPLETE','RETURN_UNCONFIRMED'}.intersection(r['flags']):
        return dict(meta,status='incomplete')
    if 'BEFORE_CUE' in r['flags'] and (not r.get('usable') or not model.positive(r.get('release_s'))):
        return dict(meta,status='missing_release')
    if not r.get('raw_sha256'):
        return dict(meta,status='integrity')
    generic=r['setup']==GENERIC and r.get('apparatus')=='prototype-1'
    if ((not generic and r['setup']!=model.digest(model.RIG)) or 'CONFIG_MISMATCH' in r['flags'] or
        r.get('original_apparatus') not in (None,model.RIG_ID,'prototype-1')):
        return dict(meta,status='setup')
    if r.get('apparatus') and r['setup']!=catalog.setup(r['apparatus']):
        return dict(meta,status='setup')
    if r.get('interval') or (r.get('original') and r.get('marker') is not None):
        return dict(meta,status='wrong_marker')
    try:
        obs=dict(features(str(storage.HOME),r['revision'],r['key']))
        qualified_capture=obs.pop('prototype_capture',False)
        uncertainty=obs.pop('density_uncertainty',None)
        if rho==r.get('density'):
            meta['density_uncertainty']=uncertainty
        if generic and not qualified_capture:
            return dict(meta,status='setup')
        a=diagnostic(obs,rho,meta['temperature_C'],r['raw_sha256'])
    except (*measured.ERRORS,KeyError,TypeError,OSError):
        return dict(meta,status='integrity')
    if a.get('diagnostic_cP'):
        if r.get('marker') is not None or r.get('trace_only'):
            a['warnings'].append('Imported trace or manual marker. Review timing and sensor provenance.')
        if r['raw_sha256'] in ANCHORS['water']:
            a['warnings'].append('Historical water check. This release was excluded from its own water profile.')
        if generic or r.get('original_apparatus')=='prototype-1':
            a['conditional_setup']=True
            a['warnings'].append('Assumes the 60 g bottom-mounted rig, 10 g spring and 80 mm vessel. The saved prototype setup is unverified.')
        if 'BEFORE_CUE' in r['flags']:
            a['warnings'].append('A return before the cue was independently detected in the saved waveform. Diagnostic comparison only.')
        if r['original'].get('decision')=='Excluded':
            a['warnings'].append('Recovered for research only. Original exclusion preserved.')
        if r['flags']:
            a['warnings'].append('Recording checks · '+', '.join(r['flags']))
    return dict(meta,**a)


def pool(rows):
    """Use a shared-setup median. The learned joint fit is a correlated cross-check."""
    good=[r for r in rows if r.get('diagnostic_cP')]
    if len(good)<3:
        return dict(status='too_few_releases')
    temps=[r['temperature_C'] for r in good]
    if None in temps or np.ptp(temps)>.5:
        return dict(status='temperature_varies')
    if len({r['density_kg_m3'] for r in good})!=1:
        return dict(status='density_varies')
    y=np.array([r['diagnostic_cP'] for r in good])
    med=float(np.median(y))
    rel=float(np.median(abs(y-med))/med)
    mean=float(np.mean(y))
    sd=float(np.std(y,ddof=1))
    batch=dict(status='median',median_cP=med,mad_fraction=rel,
               count=len(y),mean_cP=mean,sample_sd_cP=sd,cv_percent=100*sd/mean,
               stable=len(y)>=4 and rel<=.10 and np.max(abs(y/med-1))<=.25,
               low=min(r['empirical_low'] for r in good),high=max(r['empirical_high'] for r in good))
    rapid=[r for r in good if r['inputs']['obs_path']=='transient']
    if 4<=len(good) and len(rows)<=24 and len(rapid)>=3:
        d=fusion.columns([r['inputs'] for r in rapid])
        q,_=fusion.pooled(d,np.array([r['core_quantiles'] for r in rapid]),np.arange(len(rapid))[None,:])
        batch.update(joint_cP=q[0,2],joint_quantiles=q[0],joint_used=len(rapid))
    return clean(batch)


def recommendation(row,group,rho,confirmed,calibrations,v3,legacy,physical=None):
    """The authority order is independent of any target, fluid name or prediction."""
    peers=[row]+[r for r in group if r['key']!=row['key']]
    records=[]
    seen=set()
    for r in peers:
        if (r['session']!=row['session'] or r['role']!=row['role'] or r['setup']!=row['setup']
                or sensor_signature(r)!=sensor_signature(row) or r.get('firmware')!=row.get('firmware')
                or r.get('protocol')!=row.get('protocol') or r['raw_sha256'] in seen
                or r.get('density')!=row.get('density') or r.get('stroke_mm')!=row.get('stroke_mm')):
            records.append(dict(key=r['key'],status='incompatible_or_duplicate'))
            continue
        seen.add(r['raw_sha256'])
        from . import archive
        d=archive.archived(r)
        blocked=d['regime'] in ('near','over','strong','single','growth','undamped')
        # Multi-mode traces may contain a valid oscillatory interval even when
        # the global baseline is unreliable. Retain the independent V5 screen.
        blocked=blocked or any(str(f).startswith('Abrupt residual') or
            (d['regime']!='mixed' and str(f).startswith('Return conflicts')) for f in d['warnings'])
        if blocked and r.get('file') and r['role'] not in ('air','negative'):
            result=dict(key=r['key'],revision=r['revision'],hash=r['raw_sha256'],
                        status='outside_oscillatory_training',temperature_C=r.get('temperature_c'))
        else:
            result=release(r,rho)
        result.update(damping_regime=d['regime'],ratio=d.get('ratio'),relaxation_s=d.get('relaxation_s'))
        records.append(result)
    pro=records[0]
    good=[r for r in records if r.get('diagnostic_cP')]
    historic=[dict(name=m['name'],revision=m['active'],method=m['body'].get('method'),
                   gain=m['body'].get('gain_cp_s'),checks=m['body'].get('checks'))
              for m in calibrations if not m['archived'] and m['body']['setup']==row['setup']]
    knowledge=dict(profile=fusion.get_profile(),setup=row['setup'],historical=historic,
                   air_sha256=ANCHORS['air'],water_sha256=list(ANCHORS['water']),
                   reference='IAPWS ordinary water at 0.1 MPa',catalog_conditions=len(CATALOG),
                   range=RANGE,virtual='Frozen simulated regressors. No identity or targets.',
                   experimental='Water transfer is preliminary. Independent validation required.',
                   legacy_linear_cP=legacy.get('linear_cP'),physical=physical)
    status=pro['status']
    knowledge['recorded_motion']=dict(status=v3.get('status'),net_decay_per_s=v3.get('net_decay_per_s'),
        historical_gain=v3.get('diagnostic_gain_cp_s'),window_spread=v3.get('span_per_s'))
    if pro.get('inputs'):
        inputs=pro['inputs']
        knowledge['observed_cycles_proxy']=inputs.get('window',0)*inputs.get('obs_omega',0)/(2*np.pi) if inputs.get('window') else None
    batch=pool(records) if confirmed and len(records)>1 else {}
    u=dict(engine=VERSION,attempts=len(records),usable=len(good),confirmed=confirmed,
           diagnostic_cP=None,diagnostic_cSt=None,estimate_cP=None,validated=False,
           temperature_C=row.get('temperature_c'),density_kg_m3=rho,
           reliability='Withheld',status=status,warnings=[],records=records,knowledge=knowledge,
           batch=batch,action=ACTIONS.get(status,DEFAULT_ACTION))
    # Only server-verified physical experiment data may supply a validated estimate.
    if physical and physical.get('status')=='CALIBRATED_ESTIMATE':
        if not confirmed:
            return clean(dict(u,status='confirm_sample',action='An in-scope calibration is available. Confirm the same specimen to use it.'))
        cp=physical['dynamic_viscosity_cP']
        delta=physical.get('indicative_error_fraction')
        return clean(dict(u,estimate_cP=cp,dynamic_cP=cp,kinematic_cSt=physical['kinematic_viscosity_cSt'],
            status='calibrated',route='physical',validated=True,usable=physical['used'],
            reliability='In-scope empirical estimate',warnings=[physical['message']],
            range_cP=[max(0,cp*(1-delta)),cp*(1+delta)] if delta else None,
            action='Check the independent reference and its uncertainty before reporting.'))
    if physical and physical.get('status') in ('APPARATUS_CHANGED','METHOD_MISMATCH','STRETCH_MISMATCH'):
        return dict(u,action=physical['message'],status='setup')
    if batch.get('status')=='median':
        cp=batch['median_cP']
        bounds=[batch['low'],batch['high']]
        u.update(route='same_setup_median',temperature_C=np.median([r['temperature_C'] for r in good]))
        u['warnings'].append('Shared apparatus bias persists. The range spans the individual simulation bands.')
        if not pro.get('diagnostic_cP'):
            u['warnings'].append('The selected release was excluded. The estimate uses other compatible releases.')
        if batch.get('joint_cP') and abs(math.log(batch['joint_cP']/cp))>math.log(2):
            u['warnings'].append('Joint and median predictions disagree by more than twofold.')
        for r in good:
            u['warnings'].extend(r['warnings'])
        action=('Repeatability is stable. Check an independent standard for shared bias.' if batch['stable']
                else 'Recheck the setup and temperature before another release. Scatter remains unresolved.')
    elif pro.get('diagnostic_cP'):
        cp=pro['diagnostic_cP']
        bounds=[pro['empirical_low'],pro['empirical_high']]
        u.update(route=pro['route'])
        u['warnings'].extend(pro['warnings'])
        action='Repeat with the same specimen, stroke and temperature to assess scatter.'
        if len(good)>=3 and not confirmed:
            action='Confirm these releases share one specimen to evaluate repeatability.'
        if batch.get('status')=='temperature_varies':
            action=ACTIONS['temperature_varies']
            u['warnings'].append('Only the selected release is shown. Repeat temperatures are missing or differ.')
    else:
        if good and not confirmed:
            u['action']+=' Select a usable release or confirm the specimen to review repeats.'
        return clean(u)
    conditional=any(v.get('conditional_setup') for v in (good if batch.get('status')=='median' else [pro]))
    if conditional:
        u['conditional_setup']=True
        action='Confirm the measured apparatus before relying on this comparison. '+action
    if 'LOW_COHERENCE' in pro.get('flags',[]):
        u['warnings'].append('Weak agreement between axes. Check sideways motion, alignment and contact, then repeat.')
    if row['role']!='unknown':
        u['warnings'].append('Reference check only. This prediction cannot train or certify a calibration.')
    if row['role']=='water' and row['raw_sha256'] not in ANCHORS['water'] and pro.get('inputs'):
        residual=pro['inputs']['obs_decay']-knowledge['profile']['water_rate']
        knowledge['water_shift_per_s']=residual
        if abs(residual)>3*knowledge['profile']['water_rate_sd']:
            u['warnings'].append('Water decay shifted beyond historical scatter. Check temperature and apparatus drift.')
    if any('twofold' in msg for msg in u['warnings']):
        action='Resolve model disagreement with a matching physical standard before relying on this estimate.'
    if row['role']=='unknown' and (not row.get('firmware') or not row.get('sensor')):
        u['warnings'].append('Sensor configuration is unverified. Confirm the bottom mount and 60 g setup.')
    u.update(status='research_only',dynamic_cP=cp,kinematic_cSt=1000*cp/rho,
             diagnostic_cP=cp,diagnostic_cSt=1000*cp/rho,range_cP=bounds,
             reliability='Unvalidated estimate · assumed setup' if conditional else 'Unvalidated estimate',warnings=list(dict.fromkeys(u['warnings'])),action=action)
    return clean(u)


def empirical(row,rho,confirmed):
    if row['role']!='unknown' or not row.get('original') or row.get('density')!=rho:
        return None
    from ... import science
    try:
        exp=storage.get_experiment(row['session'])
    except ValueError:
        return None
    trials=[t for t in storage.list_trials(row['session']) if t['source']=='physical']
    if (exp['apparatus']!=row['apparatus'] or exp['kind'] not in ('unknown','blind') or
            exp['density']!=rho or not any(t['id']==row['key'] and
            t['analysis'].get('input_sha256',{}).get('raw.csv')==row['raw_sha256'] for t in trials)):
        return None
    if not exp['apparatus'].startswith('rig-') and not any(m['active'] for m in science.models(exp['apparatus'])):
        return None
    p=science.infer_empirical(row['session'])
    p['used']=p.get('releases',sum(1 for t in trials if t['accepted'] and not t['features'].get('fatal')
                              and t['analysis'].get('automated_quality_passed',True)))
    return p
