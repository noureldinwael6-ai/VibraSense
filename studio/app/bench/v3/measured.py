"""Multi-window research diagnostics for recorded motion.

No synthetic coefficients are used here. The V1 library supplies the measured
air fit and immutable source revisions, never the V1 water gain.
"""
from functools import lru_cache
from statistics import median, stdev
import math
import numpy as np
from ... import storage
from .. import model, signal, xyz_fit, water_linear
from . import waveform

METHOD='xyz-window-median/v3'
OFFSETS=(2,3,4,5,6)
ERRORS=(ValueError,ArithmeticError,RuntimeError,np.linalg.LinAlgError,IndexError)
ACTIONS={
    'no_marker':'Keep the recording. Start from a visible hold and capture the departure on the next attempt.',
    'stale':'Check the fresh-data indicator and sensor wiring before retrying.',
    'clipped':'Increase magnet clearance and inspect the full travel for overflow.',
    'gap':'Check packet timing. Keep the recording running through 18 seconds after release.',
    'insufficient_windows':'Inspect the alignment, oscillation strength and duration before repeating.',
    'unstable':'Compare the windows. Check for sideways motion, vessel contact or a drifting mode.',
    'unresolved':'Net decay is too close to air. Repeat the control and inspect background drift.',
    'incompatible':'Choose a calibration acquired on this rig with the same sensor settings.',
    'no_control':'Select a compatible experimental air and water calibration.',
    'manual':'Manual edits are preserved for review. Use an observed release for automatic recovery.',
    'invalid_input':'Review timestamps, fresh flags and the original recording.',
}

def inspect(t,xyz,ok,release,rail):
    if not np.any(ok):
        return 'stale',[]
    if release is None or release<t[0] or release>=t[-1]:
        return 'no_marker',[]
    region=(t>=release+2)&(t<release+18)
    if np.any(np.abs(xyz)>=rail):
        return 'clipped',[]
    if not ok[region].all():
        return 'stale',[]
    if region.sum()<100 or np.max(np.diff(t[region]))>.015:
        return 'gap',[]
    rows=[]
    for off in OFFSETS:
        y=xyz[(t>=release+off)&(t<release+off+12)]
        row=dict(offset=off,accepted=False,samples=len(y))
        rows.append(row)
        if len(y)<1150:
            row['reason']='too_short'
            continue
        noise=np.maximum(1,np.median(np.abs(np.diff(y,2,axis=0)),axis=0)/1.652)
        if np.max(y[:100].std(axis=0)/noise)<4:
            row['reason']='low_snr'
            continue
        try:
            fit=xyz_fit.fit_xyz(t,xyz,ok,release_s=release,offset=off)
        except ERRORS as exc:
            row['reason']=str(exc)
            continue
        row.update(hz=fit['midpoint_hz'],decay=fit['decay_per_s'],r2=fit['standardized_r2'],
                   noise=fit['noise_per_s'],start_s=fit['start_s'],end_s=fit['end_s'])
    return 'fit',rows

def reduce(state,rows,air):
    answer=dict(method=METHOD,status=state,windows=[],physical_cP=None,water_equivalent_cP=None)
    if state!='fit':
        return answer
    if not air:
        answer.update(status='no_control',windows=rows)
        return answer
    for f in rows:
        r=f.copy()
        if 'decay' in r:
            reason=('mode' if abs(r['hz']/air['hz']-1)>=.08 else
                    'decay' if not .025<r['decay']<1.5 else
                    'residual' if r['r2']<=.70 else '')
            r.update(accepted=not reason,reason=reason)
        answer['windows'].append(r)
    good=[v for v in answer['windows'] if v['accepted']]
    answer.update(accepted=len(good),air_decay=air['decay'],air_hz=air['hz'])
    if len(good)<3:
        return dict(answer,status='insufficient_windows')
    rates=[v['decay'] for v in good]
    hz=[v['hz'] for v in good]
    center=median(rates)
    span=max(rates)-min(rates)
    answer.update(center_decay=center,span_per_s=span,mode_hz=median(hz))
    if max(hz)-min(hz)>.05 or span>.40*center:
        return dict(answer,status='unstable')
    net=center-air['decay']
    sigma=math.hypot(median(v['noise'] for v in good),air.get('noise',0))
    if net<=max(0,3*sigma if 'noise' in air else 0):
        return dict(answer,status='unresolved')
    return dict(answer,status='diagnostic',net_decay_per_s=net,fit_noise_per_s=sigma)

def historical_water(times,xyz,valid,*,release_s,air_hz,air_decay,calibration_gain,rail):
    t,x,f=np.asarray(times,float),np.asarray(xyz,float),np.asarray(valid)
    if (t.ndim!=1 or len(t)<100 or x.shape!=(len(t),3) or f.shape!=t.shape or
        not np.isfinite(t).all() or not np.isfinite(x).all() or not np.isin(f,[0,1]).all() or
        (np.diff(t)<=0).any() or (release_s is not None and not math.isfinite(release_s)) or
        not np.isfinite([air_hz,air_decay,calibration_gain,rail]).all() or min(rail,air_hz,calibration_gain)<=0 or air_decay<0):
        return reduce('invalid_input',[],None)
    out=reduce(*inspect(t,x,f,release_s,rail),dict(decay=air_decay,hz=air_hz))
    if out['status']=='diagnostic':
        out.update(status='water_diagnostic_only',water_equivalent_cP=out['net_decay_per_s']*calibration_gain)
    return out

def marker(r):
    if r.get('marker') is not None:
        return r['marker'] if r['role']=='transfer' else None
    if r.get('original') and r.get('protocol')=='VS5-RAW1-HOLD':
        return r.get('old_release_s')
    return r.get('old_release_s') if r.get('old_release_s') is not None else r.get('release_s')

@lru_cache(maxsize=192)
def _features(home,revision,key):
    """Cache only immutable fit results, never labels or a calibration decision."""
    from .. import catalog
    with storage.connect() as db:
        r=catalog.load(db,key,revision)
        name,data=db.execute('SELECT filename,data FROM bench_files WHERE hash=?',(r['file'],)).fetchone()
    if model.digest(data)!=r['file']:
        raise ValueError('Source checksum mismatch.')
    for tid,raw,meta,_ in catalog.unpack(data,name):
        if model.digest(raw)==r['raw_sha256']:
            break
    else:
        raise ValueError('Recording missing from its source.')
    t,x,f,m,_=signal.observe(raw,r.get('live_meta') or meta)
    rel=marker(r)
    if m['clipped']:
        return 'clipped',[],{}
    if r.get('interval') or (r.get('marker') is not None and r['role']!='transfer'):
        return 'manual',[],{}
    status,rows=inspect(t,x,f,rel,32767)
    alt={}
    if status=='fit':
        try:
            candidate=waveform.extract(t,x,f,marker_s=rel,rail=32767)
            alt={k:float(v) if isinstance(v,(float,int,np.number)) else str(v) for k,v in candidate.items()
                 if k in ('signal','beta','beta_se','omega','r2','side_ratio','snr','regime')}
        except ERRORS:
            alt={'signal':'unresolved'}
    return status,rows,alt

def diagnostic(r,air):
    if r['role']=='air':
        return reduce('air_control',[],air)
    state,rows,alt=_features(str(storage.HOME),r['revision'],r['key'])
    result=reduce(state,rows,air)
    result['adaptive']=alt
    result['release_s']=marker(r)
    if 'center_decay' in result and 'beta' in alt:
        result['adaptive_difference_per_s']=abs(alt['beta']-result['center_decay'])
    return result

def issues(r,profile,refs):
    errors=[]
    if not profile:
        return ['no_control']
    if r['setup']!=profile['setup'] or 'CONFIG_MISMATCH' in r['flags']:
        errors.append('setup or sensor configuration mismatch')
    if r.get('version')!=profile['version'] or r.get('extraction')!=profile.get('fit_id'):
        errors.append('extraction version differs')
    for ref in refs:
        if r.get('firmware') and ref.get('firmware') and ref['firmware']!=r['firmware']:
            errors.append('firmware differs')
        for k in ('address','profile','range_gauss','odr_hz','osr','sample_target_hz'):
            a,b=(v.get('sensor',{}).get(k) for v in (r,ref))
            if a is not None and b is not None and a!=b:
                errors.append('sensor '+k+' differs')
    return sorted(set(errors))

def consistency(target,training,prior=None):
    """Hold out the entire source. Score temperature only after estimating."""
    r,f=target
    support=[(s,v) for s,v in training if s['raw_sha256']!=r['raw_sha256']]
    if not support or f['status']!='diagnostic':
        return {}
    gains=[s['corrected_cp']/v['net_decay_per_s'] for s,v in support]
    gain=median(gains)
    net=f['net_decay_per_s']
    pred=gain*net
    actual=r.get('corrected_cp')
    sd=stdev(gains) if len(gains)>1 else None
    result=dict(status='water_diagnostic_only',water_equivalent_cP=pred,gain_cp_s=gain,
                training_ids=[s['key'] for s,_ in support],scoring_reference_cP=actual,
                gain_sd=sd,fit_response_cP=gain*f['fit_noise_per_s'],
                combined_response_cP=math.hypot(net*sd,gain*f['fit_noise_per_s']) if sd is not None else None)
    if actual:
        result.update(error_pct=100*(pred/actual-1),constant_error_pct=100*(median(s['corrected_cp'] for s,_ in support)/actual-1))
    if prior and prior['key']!=r['key']:
        result['conditional_prior_cP']=net*prior['gain']
        result['prior_assumed_c']=prior['temp']
    sensitivity=[]
    for win in f['windows']:
        if not win['accepted']:
            continue
        g=[s['corrected_cp']/(w['decay']-v['air_decay']) for s,v in support for w in v['windows']
           if w['accepted'] and w['offset']==win['offset'] and w['decay']>v['air_decay']]
        if len(g)>=3:
            sensitivity.append((win['decay']-f['air_decay'])*median(g))
    if sensitivity:
        result['sensitivity_cP']=[min(sensitivity),max(sensitivity)]
    return result

def assess(row,group,selection):
    """Join immutable revisions only. Session IDs come from the experiment, not a name."""
    from .. import catalog
    p=selection and selection['body']
    base=dict(method=METHOD,physical_cP=None,water_equivalent_cP=None,qualified=False,
              original_decision=row.get('original',{}).get('decision'),
              provenance='recorded • unverified',reference_source='IAPWS Eq. 7 · ordinary water at 0.1 MPa',
              warning='Window spread and propagated fit response are sensitivities. Overlapping windows are correlated.')
    refs=[]
    if p:
        with storage.connect() as db:
            refs=[catalog.load(db,v['key'],v['revision']) for v in p['points'] if v['role'] in ('water','transfer')]
    controls=[r for r in refs if r['role']=='water']
    problems=issues(row,p,controls)
    if p and (not p['air'].get('sources') or not controls or not p.get('training')):
        problems.append('missing water or air provenance')
    if p and catalog.setup(row['apparatus'])!=p['setup']:
        problems.append('saved rig changed')
    if p and problems:
        return dict(base,status='incompatible',classification='unreliable',action=ACTIONS['incompatible'],
                    compatibility=problems)
    air=p and p['air']
    f=diagnostic(row,air)
    notes=['Apparatus equivalence and magnetic linearity have not been physically verified.']
    if not row.get('sensor') or not row['sensor'].get('identity_verified'):
        notes.append('Sensor identity unverified.')
    if row.get('original_apparatus') and row['original_apparatus']!=row['apparatus']:
        notes.append('Original apparatus ID differs from selected setup.')
    if row.get('temperature_c') is None:
        notes.append('No fresh sample temperature.')
    if not p or row['role'] in ('air','negative'):
        if row['role']=='negative' and f['status']=='diagnostic':
            f.update(status='negative_control')
        return base | f | dict(compatibility=notes,classification='diagnostic' if row['role']=='air' else 'unreliable',
            action=ACTIONS.get(f['status'],'Preserve this control separately from the water releases.'))
    train=[]
    prior=None
    checks=[]
    for s in refs:
        if s['setup']!=p['setup'] or 'CONFIG_MISMATCH' in s['flags']:
            continue
        v=diagnostic(s,air)
        if v['status']!='diagnostic':
            continue
        if s['role']=='water' and s.get('corrected_cp'):
            train.append((s,v))
        elif s['role']=='transfer' and s.get('stale_temperature_c') is not None:
            temp=s['stale_temperature_c']
            prior=dict(key=s['key'],temp=temp,gain=water_linear.reference_water_cp(temp)/v['net_decay_per_s'])
    if not train:
        notes.append('No water releases passed the window checks.')
    if train and row.get('temperature_c') is not None:
        dt=min(abs(row['temperature_c']-s['temperature_c']) for s,_ in train)
        base['nearest_temperature_difference_c']=dt
        if dt>1:
            notes.append('Temperature differs by over 1 °C. Repeat a water control at the sample temperature.')
    for ref,v in train:
        pool=[x for x in train if x[0]['session']==ref['session']]
        result=consistency((ref,v),pool,prior)
        if result:
            checks.append(dict(key=ref['key'],session=ref['session'],source=ref['raw_sha256'],**result))
    if row['role']=='water' and f['status']=='diagnostic':
        pool=[x for x in train if x[0]['session']==row['session']]
        f.update(consistency((row,f),pool or train,prior))
    base.update(checks=checks,reference_revision=selection['active'],setup=p['setup'],
                air_sources=air['sources'],compatibility=notes,reference_count=len(train))
    if train:
        base['diagnostic_gain_cp_s']=median(s['corrected_cp']/v['net_decay_per_s'] for s,v in train)
    if checks:
        base['mape_pct']=sum(abs(q['error_pct']) for q in checks)/len(checks)
    # Only explicit experiment identity can bind live repeats. Different CSVs never self-pair.
    peers=[s for s in group if s['role']==row['role'] and s['setup']==row['setup'] and s['key']!=row['key']]
    vals=[]
    used=[]
    for s in [row,*peers]:
        if issues(s,p,controls) or s['raw_sha256'] in used:
            continue
        if s['key']!=row['key'] and (s.get('temperature_c') is None or row.get('temperature_c') is None
                                    or abs(s['temperature_c']-row['temperature_c'])>1):
            continue
        v=f if s is row else diagnostic(s,air)
        if v.get('net_decay_per_s') is not None:
            vals.append(v['net_decay_per_s'])
            used.append(s['raw_sha256'])
    if vals:
        n=len(vals)
        sd=stdev(vals) if n>1 else None
        base['repeated']=dict(total=len(peers)+1,used=n,withheld=len(peers)+1-n,sources=used,
                             mean_net_per_s=sum(vals)/n,sd_per_s=sd,
                             independent_sem_per_s=sd/math.sqrt(n) if sd is not None else None,
                             random_component_reduction_pct=100*(1-1/math.sqrt(n)),
                             warning='Independent scatter only. Shared rig bias and air uncertainty remain.')
    status=f['status']
    kind=('recoverable' if status=='water_diagnostic_only' and base['original_decision']=='Excluded' else
          'diagnostic' if status in ('diagnostic','water_diagnostic_only') else 'unreliable')
    action=ACTIONS.get(status,'Repeat water at the sample temperature. V3 provides no physical viscosity for an unknown.')
    if status=='water_diagnostic_only':
        action='Compare the alternate windows and repeat the reference independently.'
    if f.get('adaptive_difference_per_s',0)>0.2*f.get('center_decay',0):
        notes.append('Adaptive and joint XYZ decay differ by over 20%. Check lateral motion and field nonlinearity.')
    return base | f | dict(classification=kind,action=action)
