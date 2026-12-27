"""Private loopback API. Fits run in the server's worker pool, outside device ownership."""
import asyncio
import csv
import io
import os
import json
import sqlite3
import zipfile
from functools import wraps

from fastapi import APIRouter, HTTPException, Request, Response

from .. import storage
from ..capacity import heavy
from ..device import DEVICE
from ..m5 import runtime
from ..m5.retrieval import retrieve_reference
from ..motion_review import card, fact
from . import model, catalog as c
from .v3 import measured, groups
from .unified import engine, matching, archive as damping_store

router=APIRouter(prefix='/api/bench')
ERRORS=(ValueError,TypeError,KeyError,IndexError,OverflowError,RuntimeError,OSError,sqlite3.Error,
        zipfile.BadZipFile,csv.Error,RecursionError)

def guarded(fn):
    @wraps(fn)
    def call(*args,**kwargs):
        try:
            return fn(*args,**kwargs)
        except ERRORS as exc:
            raise HTTPException(400,str(exc) or 'Check the local input.') from exc
    return call

def idle():
    if DEVICE.busy or DEVICE.raw_pending or DEVICE.hold_status.get('active'):
        raise ValueError('Finish collection or recover the pending buffer first.')

def status():
    result=dict(model=runtime.MODEL,free_mb=runtime.available_mb(),compact=runtime.compact_available())
    if os.environ.get('VIBRASENSE_OFFLINE')=='1':
        return dict(result,state='AI disabled',tip='Offline policy enabled. Numerical tools remain active.')
    if runtime.service:
        path=runtime.BUNDLE/'OfflineAI'
        if not (path/'ollama.exe').is_file():
            return dict(result,state='Runtime absent',tip='Extract the full Windows package.')
        if not (path/'model.json').is_file() or not (path/'models').is_dir():
            return dict(result,state='Model missing',tip='Restore the packaged OfflineAI folder.')
    return dict(result,state='Ready to request' if runtime.service else 'Local Ollama unverified',
                tip='Optional local model starts on demand. No external requests.')

def small(r):
    return {k:r[k] for k in ('key','role','fluid','filename','revision','reason','usable','eligible','setup',
            'temperature_c','stroke_mm','session','old_usable','flags','density','original','raw_sha256')}

def recording_selection(keys):
    # Preserve chronological keys for callers. Start review on a complete trace
    # instead of opening an interrupted attempt simply because it was first.
    with storage.connect() as db:
        records=[c.load(db,k) for k in keys]
    def score(r):
        return ('INCOMPLETE' not in r['flags'] and not r['metrics']['clipped'],
                bool(r['usable']),bool(r['eligible']),r['metrics']['fresh'])
    best=max(reversed(records),key=score,default=None)
    return dict(keys=keys,preferred=best['key'] if best else None)


@router.get('/library')
@guarded
def library():
    with storage.connect() as db:
        models=c.models(db)
        links=linked(db)
        for m in models:
            m['versions']=storage.rows(db,'SELECT id,created FROM bench_versions WHERE owner=? ORDER BY rowid DESC',(m['id'],))
            m['tags']=[r[0] for r in db.execute("SELECT tag||' '||value FROM bench_tags WHERE owner=?",(m['id'],))]
        records=[small(json.loads(row[0])) for row in db.execute(
            'SELECT v.body FROM bench_records r JOIN bench_reviews v ON r.active=v.id ORDER BY r.rowid')]
        labels=damping_store.summaries(db)
        for r in records:
            r['damping_label']=labels.get(r['revision'])
    return dict(records=records,links=links,models=models,rig=model.RIG,method=model.VERSION,provider=status(),
                apparatus=storage.list_apparatus(),experiments=storage.list_experiments())

@router.get('/name')
@guarded
def name(value:str,owner:str=''):
    with storage.connect() as db:
        return dict(suggestion=c.suggest(db,value,owner))

@router.post('/import')
async def upload(request:Request,name:str,role:str='unknown',apparatus:str=model.RIG_ID):
    buffer=bytearray()
    async for block in request.stream():
        if len(buffer)+len(block)>c.LIMIT:
            raise HTTPException(413,'File exceeds the 24 MiB limit.')
        buffer.extend(block)
    def run():
        idle()
        with heavy():
            if name.lower().endswith('.vscal.json'):
                return dict(owner=c.restore(bytes(buffer)))
            return recording_selection(c.ingest(bytes(buffer),name,role,apparatus))
    try:
        return await asyncio.to_thread(run)
    except ERRORS as exc:
        raise HTTPException(400,'Import declined. '+str(exc))

@router.post('/action')
@guarded
def action(d:dict):
    idle()
    op=d['action']
    if op in ('project_list','project_review','guided_index'):
        from . import project
        with heavy():
            if op=='guided_index':
                return project.sync(idle)
            if op=='project_list':
                return project.listing()
            return recording_selection(project.review(d['id']))
    if op=='associate':
        return associate(d)
    owner=d.get('owner')
    if op in ('create','revision','clone'):
        keys=d['keys']
        rev=None
        method=model.linear.METHOD
        if op=='clone':
            with storage.connect() as db:
                body=c.get_model(db,owner)['body']
                method=body.get('method','legacy')
                rev={p['key']:p['revision'] for p in body['points']}
                keys=list(rev)
        with heavy():
            return dict(owner=c.save_model(d['name'],keys,owner if op=='revision' else None,op=='clone',
                                           revisions=rev,method=method))
    if op in ('rename','archive','restore','rollback'):
        c.change(owner,op,d.get('value'))
        return dict(owner=owner)
    with heavy():
        if op=='live':
            return recording_selection(c.live(d['eid'],water=d.get('water') is True))
        if op=='review':
            revised=c.revise(d['key'],d.get('marker'),d.get('interval'),d.get('manual'),d.get('role'))
            return dict(small(revised),refit_warning=revised.get('refit_warning'))
    raise ValueError('Unknown action.')

@router.get('/model/{owner}')
@guarded
def model_file(owner:str):
    return Response(c.artifact(owner),media_type='application/json',
                    headers={'Content-Disposition':'attachment; filename="private-'+str(c.uuid.UUID(owner))+'.vscal.json"'})

def result(d):
    with storage.connect() as db:
        row=c.load(db,d['key'],d.get('revision'))
        calibrations=c.models(db)
        model_row=next((m for m in calibrations if m['id']==d.get('owner')),None)
        if not d.get('owner'):
            link=linked(db).get(row['session'],{})
            available=[m for m in calibrations if not m['archived'] and
                       m['body'].get('setup')==row['setup'] and m['body'].get('method')==model.linear.METHOD]
            model_row=next((m for m in available if link.get('revision')==m['active'] and link.get('owner')==m['id']),
                           available[0] if len(available)==1 and not link else None)
        if d.get('owner') and (not model_row or model_row['archived']):
            raise ValueError('Select an available calibration.')
        active=model_row and model_row['body'].get('method')==model.linear.METHOD
        if active and not d.get('revision') and not row.get('extraction'):
            idle()
            with heavy():
                row=c.ensure_features(d['key'])
        revisions=storage.rows(db,'SELECT id,created FROM bench_reviews WHERE key=? ORDER BY rowid DESC',(row['key'],))
        siblings=[json.loads(x[0]) for x in db.execute('SELECT v.body FROM bench_records r JOIN bench_reviews v ON r.active=v.id ORDER BY r.rowid')]
    group=[r for r in siblings if r['session']==row['session']]
    valid=[r for r in group if r['usable']]
    density=d.get('density',row['density'])
    if density is not None and (not model.positive(density) or density>=2500):
        raise ValueError('Check independent density in kg/m³.')
    if d.get('unit','kg/m³')!='kg/m³':
        raise ValueError('Use kg/m³.')
    profile=None
    prediction=dict(status='WITHHELD',reason='Choose a compatible calibration.')
    if model_row:
        m=model_row['body']
        if active:
            profile=dict(method=m['method'],fit_id=m['fit_id'],status=m['status'],setup=m['setup'],
                         setup_verified=False,physical_validation=False,air=m['air'],gain_cp_s=m['gain_cp_s'],
                         minimum_net_s_inv=m['minimum_net_s_inv'],training=m['training'],checks=m['checks'],
                         warning=m['warning'])
        point=next((p for p in m['points'] if p['hash']==row['raw_sha256']),None)
        if point and point['role']=='water':
            check=next((v for v in m['holdouts'] if v['key']==point['key']),None)
            prediction=check['prediction'] if check and point['revision']==row['revision'] else dict(status='WITHHELD',reason='Rebuild holdouts after revision.')
            prediction=dict(prediction,scope='Held-out water consistency only')
            if check and point['revision']==row['revision']:
                prediction.update(training_ids=check['training'],scoring_reference_cP=check['reference_cP'],
                                  error_cP=check['error_cP'])
                if active and 'linear_cP' in prediction:
                    if density is not None and (not model.positive(density) or density>=2500):
                        raise ValueError('Check independent density in kg/m³.')
                    prediction['linear_cSt']=1000*prediction['linear_cP']/density if density else None
                    if prediction.get('density_kg_m3')!=density:
                        prediction.update(boundary_cP=None,boundary_cSt=None,model_spread_cP=None)
                    prediction['density_kg_m3']=density
        elif row['role'] in ('air','negative') or (point and point['use']=='standard'):
            prediction=dict(status='WITHHELD',reason='Control or training input. Use an independent trial.')
        else:
            prediction=model.predict(m,row,density)
    if active:
        prediction.setdefault('method',model.linear.METHOD)
        prediction.setdefault('fit_id',model.linear.FIT_ID)
        prediction['warning']=m['warning']
        if '5' in row.get('water_windows',{}):
            exact=row['water_windows']['5']
            row['legacy_fit']=row.get('fit')
            row['fit']=dict(row.get('fit',{}),decay=exact['decay_per_s'],hz=exact['midpoint_hz'],
                            residual_counts=exact['residual_counts'],r2=exact['standardized_r2'],
                            overlay=exact['overlay'],fit_id=exact['fit_id'],
                            window_s=[exact['start_s'],exact['end_s']])
        elif row.get('fit'):
            row['fit']['fit_id']=row['version']
    row.pop('live_meta',None)
    if prediction.get('linear_cP') is not None and row['role']=='unknown':
        prediction.update(scope='V1 research comparison only · physical viscosity unverified')
    out=dict(trial=row,revisions=revisions,density=density,model_id=model_row['id'] if model_row else None,
             calibration=model_row['active'] if model_row else None,prediction=prediction,
             verified_viscosity_cP=None,limitations=profile['warning'] if profile else model.DISCLAIMER,
             experimental_profile=profile,
             counts=dict(saved=len(group),usable=len(valid),candidates=sum(r['eligible'] for r in valid),
                         originally_accepted=sum(r['original'].get('decision')=='Accepted' for r in group)),
             comparison=[dict(id=r['key'],decay=r.get('fit',{}).get('decay'),hz=r.get('fit',{}).get('hz'),reason=r['reason']) for r in group])
    if active:
        for item,peer in zip(out['comparison'],group):
            f=peer.get('water_windows',{}).get('5',{})
            item.update(decay=f.get('decay_per_s'),hz=f.get('midpoint_hz'))
    # Computing diagnostics must never erase a stored observation or supersede its decision.
    try:
        idle()
        with heavy():
            out['v3']=measured.assess(row,group,model_row if active else None)
    except ERRORS as exc:
        out['v3']=dict(status='unavailable',action=str(exc),classification='unreliable',physical_cP=None)
    confirmed=d.get('same_sample') is True and not d.get('revision')
    try:
        idle()
        with heavy():
            empirical=engine.empirical(row,density,confirmed)
            out['unified']=engine.recommendation(row,group,density,confirmed,calibrations,out['v3'],prediction,empirical)
            standards=damping_store.attach(out,row,siblings)
            u=out['unified']
            u['trial_review']=review=trial_review(row,group,u)
            if u['status']=='incomplete':
                selected=next(item for item in review['items'] if item['selected'])
                u['action']=selected['tip']+(' Open a usable comparison below.' if review['comparisons'] else '')
            from .unified import interpret
            u['interpretation']=interpret.explain(row,u)
            try:
                matching.attach(out,row,calibrations,standards)
            except ERRORS:
                out['unified']['warnings'].append('Property comparison unavailable. Verify the installed reference files.')
    except ERRORS as exc:
        out['unified']=dict(status='unavailable',validated=False,reliability='Withheld',action=str(exc),
                            warnings=[],records=[],attempts=len(group),usable=0)
    out['id']=model.digest([out,d.get('question','Analyze experiment')])
    return out

TIPS={
    'NO_HOLD_AND_RETURN':'Pause at a distinct mark for a full second, then let go gently.',
    'NO_FRESH_DATA':'Check sensor wiring and live XYZ updates before retrying.',
    'OVERFLOW_OR_RAIL':'Increase sensor clearance and check for clipping throughout travel.',
    'LATERAL_RETURN':'Align the suspension over the sensor and release without sideways force.',
    'SHIFTED_CUE':'The hold shifted. Check the same ruler mark and alignment before repeating.',
    'STRETCH_SHIFT':'Keep the same ruler mark from save through release. Review the measured hold.',
    'UNSTEADY':'Pause longer before release. Check for vibration.',
    'INCOMPLETE':'Keep the partial recording. Complete transfer or repeat the release.',
    'TEMPERATURE_UNCERTAIN':'Check probe freshness or enter a documented manual temperature.',
    'STRONG_FIELD':'Check linearity and magnet clearance.',
    'LOW_COHERENCE':'Check alignment and reduce lateral motion.',
    'ESTIMATOR_DISAGREEMENT':'Review the peak envelope and sensitivity to window choice.'}
def trial_review(row,group,u):
    """Account for each saved recording separately from physical qualification."""
    items=[]
    reviews={r['key']:r for r in group}
    reviews[row['key']]=row
    records={r['key']:r for r in u['records']}
    for key,r in reviews.items():
        item=records[key]
        status=item['status']
        flags=r.get('flags',())
        cp=item.get('diagnostic_cP')
        recovered=bool(cp and (r.get('old_usable') is False or item.get('original')=='Excluded'))
        metrics=r.get('metrics') or {}
        tip=''
        if status=='incompatible_or_duplicate':
            label='Separate recording'
            tip='Check the setup, stroke, sample conditions and recording ID before combining.'
        elif cp:
            label='Recovered for comparison' if recovered else 'Comparison available'
            if 'BEFORE_CUE' in flags:
                tip='Return detected before the cue. Wait for Release now on the next attempt.'
            else:
                tip=next((TIPS[f] for f in ('SHIFTED_CUE','LOW_COHERENCE','LATERAL_RETURN','UNSTEADY','STRETCH_SHIFT') if f in flags),'')
        elif status=='integrity':
            label='Check source files'
            tip=engine.ACTIONS[status]
        elif metrics.get('clipped') or not metrics.get('fresh'):
            label='Sensor fault'
            tip=TIPS['OVERFLOW_OR_RAIL' if metrics.get('clipped') else 'NO_FRESH_DATA']
        elif 'MOTION_ONLY' in flags:
            label='Motion only'
            tip='Swinging without a recorded hold. Start at rest and wait for the PC cue.'
        elif 'INCOMPLETE' in flags or status=='incomplete':
            label='Partial recording'
            tip=TIPS['INCOMPLETE']
            if r.get('capture_stop')=='NO_REST':
                tip='Equilibrium kept moving. Let the ball hang freely until the pull prompt.'
            elif r.get('capture_stop')=='NO_RETURN':
                tip='No return after the cue. Check for contact and release gently when prompted.'
            elif r.get('protocol')=='VS5-RAW1-HOLD' and r.get('cue_s') is None:
                tip=('Movement detected without a cue. ' if r.get('release_s') else 'No PC cue recorded. ')+full_hold_tip(r)
            elif r.get('cue_s') is not None and not r.get('release_s'):
                tip='Return unclear. Check for contact and let go gently on the cue.'
        elif status=='control':
            label='Control only'
            tip=engine.ACTIONS[status]
        else:
            label='Motion only' if r.get('usable') or item.get('ratio') is not None else 'Raw data only'
            tip=next((TIPS[f] for f in (r['reason'],*flags) if f in TIPS),
                     engine.ACTIONS.get(status,engine.DEFAULT_ACTION))
        items.append(dict(key=key,selected=key==row['key'],label=label,tip=tip,
                          diagnostic_cP=cp,recovered=recovered,fresh=metrics.get('fresh'),
                          samples=metrics.get('rows'),duration_s=metrics.get('duration_s')))
    return dict(items=items,comparisons=sum(bool(x['diagnostic_cP']) for x in items),
                recovered=sum(x['recovered'] for x in items))


def full_hold_tip(r):
    if 'STRETCH_SHIFT' in r['flags']:
        return 'The hold shifted. Start at rest, pull to the same mark and wait for Release now.'
    return 'Start at rest and hold the mark until Release now.'


def guidance(row,u):
    """Prefer actionable acquisition faults over advice to collect more repeats."""
    metrics=row.get('metrics') or {}
    flags=[row.get('reason'),*row.get('flags',[])]
    if metrics.get('clipped') or 'OVERFLOW_OR_RAIL' in flags:
        return TIPS['OVERFLOW_OR_RAIL']
    if metrics.get('fresh')==0 or 'NO_FRESH_DATA' in flags:
        return TIPS['NO_FRESH_DATA']
    if u['status']=='incomplete' or 'BEFORE_CUE' in flags:
        tip=next((x['tip'] for x in u.get('trial_review',{}).get('items',[]) if x['selected']),None)
        if tip:
            return tip
    if u['status'] in ('integrity','incomplete','setup','wrong_marker','density_required') or u.get('validated'):
        return u['action']
    if 'INCOMPLETE' in flags:
        return TIPS['INCOMPLETE']
    damp=u.get('damping',{})
    if damp.get('regime') in ('near','single','strong','over') and not u.get('dynamic_cP'):
        return damp['action']
    for fault in ('NO_HOLD_AND_RETURN','STRETCH_SHIFT','UNSTEADY','LATERAL_RETURN','TEMPERATURE_UNCERTAIN'):
        if fault in flags:
            return TIPS[fault]
    if u.get('confirmed') and (u.get('batch') or {}).get('stable'):
        return damp.get('calibration_check',{}).get('action',u['action'])
    return u['action']


class Tools:
    origin='Observed magnetic traces. Experimental comparisons only.'
    gate='WITHHOLD_PHYSICAL_RESULT'
    rows=[]
    def __init__(self,out,question):
        self.question=question
        self.ident=out['id'][:20]
        self.data=dict(reference_hashes=[out['trial']['raw_sha256']])
        r=out['trial']
        self.flags=r['flags']
        f=r.get('fit',{})
        p=out['prediction']
        tip=next((TIPS[k] for k in [r['reason'],*self.flags] if k in TIPS),
                 'Compare another release at the same temperature.' if r['usable'] else
                 'Check the trace length and cycles. If motion is overdamped, a decay rate may be unavailable.')
        def val(k,value,unit=''):
            return fact(k,round(value,6) if isinstance(value,float) else value if value is not None else 'Unavailable',unit)
        self.tools={
         'validate_sensor_data':card('Acquisition',r['reason'],[val(k,r['metrics'][k]) for k in ('fresh','dropouts','clipped','overwrite_flags')]),
         'detect_release':card('Return toward equilibrium','The cue and observed departure are separate.',[val('Cue',r['cue_s'],'s'),val('Release',r['release_s'],'s')]),
         'estimate_damping':card('Measured motion','Magnetic decay proxy.',[val('Joint decay',f.get('decay'),'1/s'),val('Peak decay',f.get('peak_decay'),'1/s'),val('Frequency',f.get('hz'),'Hz')]),
         'compare_trials':card('This recording session','Usability does not imply calibration approval.',[val(k,v) for k,v in out['counts'].items()]),
         'select_calibration':card('Calibration',p.get('scope',p.get('reason','Experimental air and water baseline.')),[val('Revision',(out['calibration'] or 'None')[:12])]),
         'estimate_viscosity':card('Provisional comparison',p.get('reason',p.get('scope',model.DISCLAIMER)),[val('Linear',p.get('linear_cP'),'cP'),val('Boundary',p.get('boundary_cP'),'cP')]),
         'convert_units':card('Kinematic estimate','Requires measured density.',[val('Density',out['density'],'kg/m³'),val('Linear',p.get('linear_cSt'),'cSt')]),
         'calculate_uncertainty':card('Sensitivity','These differences are not confidence limits.',[val('Window span',r.get('span_per_s'),'1/s'),val('Model spread',p.get('model_spread_cP'),'cP')]),
         'diagnose_measurement_errors':card('Diagnosis',tip,[val('Flags',', '.join(self.flags) or r['reason'])]),
         'recommend_next_experiment':card('Next action',tip,[]),
         'retrieve_reference':dict(card('Trace identity',r['revision'][:16],[]),sources=[])}
        profile=out.get('experimental_profile')
        if profile:
            self.gate=p['status']
            self.tools['estimate_viscosity']=card('Experimental water-only model',
              (p.get('reason') or p.get('scope') or '')+' '+profile['warning'],
              [val('Status',p['status']),val('Linear',p.get('linear_cP'),'cP'),val('Boundary',p.get('boundary_cP'),'cP'),
               val('Gain used',p.get('gain_cp_s'),'cP·s'),val('Air',profile['air']['decay'],'1/s'),
               val('Method',profile['method']),val('Scoring reference',p.get('scoring_reference_cP'),'cP')])
            checks=next((h for h in profile['checks'] if h['session']==r['session']),None)
            if checks:
                self.tools['water_consistency']=card('Same-liquid diagnostic',
                    'All figures describe held-out water releases. The constant baseline uses only training labels. No independent viscometer.',
                    [val('Water MAPE',checks['linear_mape_pct'],'%'),val('Constant MAPE',checks['constant_mape_pct'],'%'),
                     val('Boundary MAPE',checks['boundary_mape_pct'],'%')])

        if 'v3' in out:
            v=out['v3']
            self.tools['recovery']=card('V3 · motion recovery',v['action']+' '+' '.join(v.get('compatibility',[])),
                [val('Use',v['classification']),val('Status',v['status']),val('Consistent windows',v.get('accepted')),
                 val('Net decay',v.get('net_decay_per_s'),'1/s'),val('Adaptive decay',v.get('adaptive',{}).get('beta'),'1/s'),
                 val('Water equivalent only',v.get('water_equivalent_cP'),'cP'),
                 val('Propagated sensitivity',v.get('combined_response_cP'),'cP'),
                 val('Repeat count',v.get('repeated',{}).get('used'))])

        u=out.get('unified')
        if u:
            self.gate='CALIBRATED_IN_SCOPE' if u['validated'] else 'WITHHOLD_PHYSICAL_RESULT'
            self.flags=[u['status'],*u['warnings'][:4],*self.flags]
            self.rows=[dict(name='Unified estimate',status=u['reliability'],candidate_cP=u.get('dynamic_cP'),
                            range_cP=u.get('range_cP'),flags=r['flags'])]
            rec=next(iter(u['records']),{})
            m=rec.get('models',{})
            obs=rec.get('inputs',{})
            batch=u.get('batch',{})
            self.tools['unified_result']=card('Viscosity · '+u['reliability'],u['action'],
                [val('Dynamic',u.get('dynamic_cP'),'cP'),val('Kinematic',u.get('kinematic_cSt'),'cSt'),
                 val('Temperature',u.get('temperature_C'),'°C'),val('Density',u.get('density_kg_m3'),'kg/m³'),
                 val('Usable',u['usable']),val('Saved',u['attempts']),
                 val('Recovered comparisons',u.get('trial_review',{}).get('recovered'))])
            self.tools['explain_evidence']=card('Reliability and model agreement',
                ' '.join(u['warnings']) or u['action'],[val('Range',str(u.get('range_cP') or 'Unavailable'),'cP'),
                val('Repeat MAD fraction',batch.get('mad_fraction')),val('Drag diagnostic',m.get('drag_physics_cP'),'cP'),
                val('Historical profiles',len(u.get('knowledge',{}).get('historical',[])))])
            self.tools['physical_sensitivity']=card('What changes could matter?',
                'Sensitivity varies density by 5%, loss by 15%, water decay and assumed radius separately. '
                'Repeats reduce random scatter only. Check the suspension and temperature against water.',
                [val('Drag stress low',m.get('drag_stress_low'),'cP'),val('Drag stress high',m.get('drag_stress_high'),'cP'),
                 val('Lateral ratio',obs.get('side_ratio')),val('Historical net decay',out.get('v3',{}).get('net_decay_per_s'),'1/s')])
            match=u.get('fluid_match') or {}
            evidence=u.get('knowledge',{}).get('comparison',{})
            self.tools['compare_fluids']=card('Fluid candidates',
                ' '.join(filter(None,[match.get('action') or 'A usable unknown release with temperature and density is needed.',
                                      match.get('caution')])),
                [val('Closest listed fluid',match.get('closest')),val('Compared',match.get('compared')),
                 val('Project profiles',evidence.get('project_profiles')),
                 val('Overlapping source recordings',evidence.get('project_sources'))]+
                [val(x['label']+' reference',x['reference_cP'],'cP') for x in match.get('candidates',[])])
            self.tools['historical_comparison']=card('Compare with recorded controls',
                'Air and water characterize one apparatus. A change in decay can reflect temperature, mounting or fluid properties.',
                [val('Water decay',u.get('knowledge',{}).get('profile',{}).get('water_rate'),'1/s'),
                 val('This release',obs.get('obs_decay'),'1/s'),
                 val('Air decay',u.get('knowledge',{}).get('profile',{}).get('air_rate'),'1/s'),
                 val('Historical water shift',u.get('knowledge',{}).get('water_shift_per_s'),'1/s')])
            check=u.get('damping',{}).get('calibration_check',{})
            self.tools['compare_standards']=card('Reference coverage',
                check.get('action','Confirm the apparatus and review compatible standards in Calibration hub.')+
                ' Comparisons are for research only.',
                [val('Distinct levels',check.get('levels')),val('Independent sessions',check.get('sessions')),
                 val('Method',check.get('selected')),val('Research comparison',check.get('comparison_cP'),'cP'),
                 val('Model spread',check.get('model_spread_cP'),'cP'),
                 val('Suggested reference',check.get('suggested_standard_cP'),'cP')]+
                [val(m['method']+' worst interior error',100*m['worst'],'%') for m in check.get('models',[])])
            numeric=u.get('interpretation') or {}
            next_step=numeric.get('next_step') or guidance(r,u)
            check=numeric.get('water_check') or {}
            self.tools['motion_relation']=card('Motion and viscosity',
                'The decay rate measures how quickly the swing fades. '+(check.get('note') or
                'A single decay rate does not determine viscosity across different setups.'),
                [val('Frequency',numeric.get('frequency_hz'),'Hz'),val('Decay',numeric.get('decay_per_s'),'1/s'),
                 val('Amplitude half-life',numeric.get('half_life_s'),'s'),
                 val('Near-water sensitivity',check.get('change_for_001_per_s'),'cP per 0.01/s'),
                 val('Reference curve',(numeric.get('standards') or {}).get('comparison_cP'),'cP')])
            self.tools['plan_repeats']=card('Repeatability',
                'Only combine releases of one confirmed specimen. The screening target of four usable releases '
                'checks scatter. It does not qualify a calibration.',
                [val('Saved',u['attempts']),val('Motion fits',u.get('motion_usable')),
                 val('Viscosity inputs',u['usable']),val('Still needed for scatter check',
                    max(0,4-u['usable']) if u.get('confirmed') and u.get('dynamic_cP') and not u['validated'] else None),
                 val('Relative scatter',batch.get('mad_fraction')),
                 val('Median',batch.get('median_cP'),'cP'),val('Mean',batch.get('mean_cP'),'cP'),
                 val('Sample SD',batch.get('sample_sd_cP'),'cP'),val('CV',batch.get('cv_percent'),'%')])
            self.tools['recommend_next_experiment']=card('Next action',next_step,[])
            self.tools['diagnose_measurement_errors']=card('Diagnosis',next_step,
                [val('Acquisition',r['reason']),val('Flags',', '.join(r['flags']) or 'None'),
                 val('Overwrites',r['metrics'].get('overwrite_flags')),val('Clipped',r['metrics'].get('clipped'))])
            if r['role']=='unknown':
                self.tools['estimate_viscosity']=self.tools['unified_result']
                self.tools['convert_units']=card('Density conversion','Kinematic viscosity equals 1000 times cP divided by density in kg/m³.',
                    [val('Kinematic',u.get('kinematic_cSt'),'cSt')])
                self.tools['calculate_uncertainty']=self.tools['explain_evidence']

            damp=u.get('damping',{})
            mech=damp.get('mechanics',{})
            if damp:
                self.flags.insert(0,'DAMPING_'+damp['regime'].upper())
                primary=('A ratio below one permits oscillation. Above one the return has two real decay rates. '
                         'A single resolved rate cannot identify both. ')
                if mech.get('fluid_equivalent_Ns_m') is not None:
                    primary+='Loss exceeds the stored air background. Liquid drag, walls and mounting may all contribute. '
                elif damp.get('regime') in ('single','near','over','strong'):
                    primary+='The fitted return can approach rest without swinging. Viscosity needs a matching transfer standard. '
                else:
                    primary+='Compare air at the same setup to separate liquid effects from mechanical loss. '
                self.tools['damping_regime']=card('Damping · '+damp['label'],
                    damp['reason']+' '+primary+damp['action'],
                    [val('Ratio',damp.get('ratio')),val('Relaxation',damp.get('relaxation_s'),'s'),
                     val('Model',damp.get('model')),val('Fit R²',damp.get('r2'))])
                self.tools['mechanical_limits']=card('Mechanical interpretation',
                    'The fit uses ζ = c/(2√(mk)). Resolved real rates give c/m from their sum and k/m from their product. '
                    +mech.get('limit','')+' '+' '.join(damp.get('warnings',[])),
                    [val('Critical coefficient',mech.get('c_critical_Ns_m'),'N·s/m'),
                     val('Total equivalent',mech.get('c_total_Ns_m'),'N·s/m'),
                     val('Above air',mech.get('fluid_equivalent_Ns_m'),'N·s/m'),
                     val('Slow pole',damp.get('slow_per_s'),'1/s'),val('Fast pole',damp.get('fast_per_s'),'1/s')])
                self.tools['estimate_damping']=self.tools['damping_regime']

        if question not in QUESTIONS or question=='Find local research':
            try:
                refs=retrieve_reference(question if question!='Find local research' else 'oscillation damping viscosity')
                text='Local sources only. Excerpts do not validate this measurement.' if refs else 'No matching local source.'
            except (OSError,sqlite3.Error,ValueError):
                refs=[]
                text='Local reference index unavailable. Check the installation.'
            self.tools['retrieve_reference']=dict(card('Local research',text,[]),sources=refs)

    def call(self,k):
        return self.tools[k]

QUESTIONS={'How does motion predict viscosity?':['motion_relation','unified_result','explain_evidence','recommend_next_experiment'],
 'Which fluids are similar?':['compare_fluids','unified_result','explain_evidence','recommend_next_experiment'],
 'What should I do next?':['recommend_next_experiment','plan_repeats','compare_standards'],
 'Compare standards':['compare_standards','plan_repeats','recommend_next_experiment'],
 'Explain damping':['damping_regime','mechanical_limits','unified_result','recommend_next_experiment'],
 'Analyze experiment':['compare_trials','validate_sensor_data','estimate_damping','recommend_next_experiment'],
 'Explain this result':['detect_release','estimate_damping','calculate_uncertainty','estimate_viscosity'],
 'Why did this trial fail?':['validate_sensor_data','diagnose_measurement_errors'],
 'Compare with water':['select_calibration','estimate_viscosity','calculate_uncertainty'],
 'Estimate unknown fluid':['estimate_viscosity','convert_units','recommend_next_experiment']}

QUESTIONS['Find local research']=['retrieve_reference','motion_relation','explain_evidence']


def topics(question):
    """Route free text to verified tools. User text never defines a calculation."""
    if not isinstance(question,str) or not question.strip() or len(question)>320:
        raise HTTPException(400,'Ask a question about the recording in 1 to 320 characters.')
    if question in QUESTIONS:
        return QUESTIONS[question]
    q=question.casefold()
    matches=[]
    for words,tool in [
            ('paper research source literature article','retrieve_reference'),
            ('fail reject noise sensor error clip drift stretch missing overflow','diagnose_measurement_errors'),
            ('repeat scatter variation precision trial','plan_repeats'),
            ('standard calibrat reference compatibility','compare_standards'),
            ('water similar identity identify type liquid','compare_fluids'),
            ('damp decay frequenc oscillat overdamp','damping_regime'),
            ('release hold sampling','validate_sensor_data'),
            ('uncertain accuracy confidence sensitivity','physical_sensitivity'),
            ('next improve recommend','recommend_next_experiment'),
            ('physics motion relation predict','motion_relation'),
            ('viscos estimate result','unified_result')]:
        if any(word in q for word in words.split()):
            matches.append(tool)
    return list(dict.fromkeys(matches+['unified_result','recommend_next_experiment','retrieve_reference']))


@router.post('/result')
@guarded
def report(d:dict):
    q=d.get('question','Analyze experiment')
    names=topics(q)
    out=result(d)
    t=Tools(out,q)
    if out['unified']['status']=='unavailable':
        raise HTTPException(409,out['unified']['action'])
    out['cards']=[t.call(k) for k in names]
    if t.call('damping_regime') not in out['cards']:
        out['cards'].append(t.call('damping_regime'))
    if q in ('Compare with water','Explain this result') and 'water_consistency' in t.tools:
        out['cards'].append(t.call('water_consistency'))
    for name in ('unified_result','explain_evidence','physical_sensitivity'):
        if t.call(name) not in out['cards']:
            out['cards'].append(t.call(name))
    if q in ('Compare with water','Analyze experiment'):
        out['cards'].append(t.call('historical_comparison'))
    if q=='Analyze experiment':
        out['cards'].extend([t.call('plan_repeats'),t.call('compare_standards')])
    if out['unified'].get('fluid_match') and t.call('compare_fluids') not in out['cards']:
        out['cards'].append(t.call('compare_fluids'))
    out['cards'].append(t.call('recovery'))
    out['tip']=t.call('recommend_next_experiment')['text']
    with storage.connect() as db:
        db.execute('INSERT OR IGNORE INTO bench_reports VALUES(?,?,?)',(out['id'],storage.now(),model.encode(out)))
    return out

@router.get('/local-models')
async def local_models():
    if DEVICE.busy or DEVICE.raw_pending or DEVICE.hold_status.get('active'):
        raise HTTPException(409,'Finish acquisition or recover the buffer before checking local models.')
    return await runtime.discover()


@router.post('/assistant')
async def assistant(d:dict,request:Request):
    task=asyncio.create_task(_answer(d))
    try:
        while not task.done():
            await asyncio.wait({task},timeout=.25)
            if not task.done() and await request.is_disconnected():
                raise HTTPException(499,'Local analysis cancelled.')
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)


async def _answer(d):
    if d.get('consent') is not True:
        raise HTTPException(400,'Enable local AI and select a question.')
    topics(d.get('question'))
    out=await asyncio.to_thread(report,d)
    if out['id']!=d.get('id'):
        raise HTTPException(409,'Inputs changed. Analyze again.')
    t=Tools(out,d['question'])
    # Exhaust the generator so Ollama cleanup and slot release finish before
    # the client can ask for another report or export the current observation.
    answer=None
    started=asyncio.get_running_loop().time()
    async for event in runtime.select_tools(t,t.ident,'',compact=runtime.compact_available(),
                                            selected=d.get('local_model')):
        if event['event'] in ('selection','fallback'):
            answer=dict(event,id=out['id'],elapsed_s=round(asyncio.get_running_loop().time()-started,2))
    if answer is not None:
        return answer
    return dict(event='fallback',message='Request failed. Retry local AI or use the numerical report.')

def table(out):
    r=out['trial']
    ans={'report':out['id'],'trial':r['key'],'revision':r['revision'],'calibration':out['calibration'],
         'verified_viscosity_cP':None,'reference_cP':r.get('reference_cp'),'corrected_reference_cP':r.get('corrected_cp'),
         'temperature_c':r['temperature_c'],'decay_per_s':r.get('fit',{}).get('decay'),'frequency_hz':r.get('fit',{}).get('hz'),
         'release_s':r['release_s'],'qualification':False,**out['prediction']}
    profile=out.get('experimental_profile')
    if profile:
        ans.update(profile_status=profile['status'],profile_gain_cp_s=profile['gain_cp_s'],
                   air_control_per_s=profile['air']['decay'],profile_resolution_per_s=profile['minimum_net_s_inv'],
                   setup_fingerprint=profile['setup'],setup_verified=False,physical_validation=False,
                   fit_used=r.get('fit',{}).get('fit_id'),reference_hashes=json.dumps([v['source'] for v in profile['training']]),
                   original_decision=r['original'].get('decision'),source_sha256=r['raw_sha256'],
                   release_interval_s=json.dumps(r.get('fit',{}).get('window_s')))
        check=next((h for h in profile['checks'] if h['session']==r['session']),None)
        if check:
            ans.update({k:v for k,v in check.items() if k.endswith('_pct')})
            ans['window_mape_pct']=json.dumps(check['window_mape_pct'])
            ans['transfer_assumption']=json.dumps(check['prior_assumption'])
    damp=out.get('unified',{}).get('damping',{})
    ans['damping_interval']=model.encode(damp.get('ratio_interval'))
    ans['damping_warnings']=model.encode(damp.get('warnings',[]))
    for section in (damp,damp.get('mechanics',{})):
        ans.update({'damping_'+k:v for k,v in section.items() if not isinstance(v,(dict,list))})
    match=out.get('unified',{}).get('fluid_match',{})
    ans.update(closest_fluid=match.get('closest'),identity_verified=False,
               fluid_comparison=match.get('action'),comparison_warning=match.get('caution'))
    batch=out.get('unified',{}).get('batch',{})
    for k in ('count','median_cP','mean_cP','sample_sd_cP','cv_percent'):
        ans['screening_'+k]=batch.get(k)
    for name,value in out.get('unified',{}).items():
        ans['unified_'+name]=model.encode(value) if isinstance(value,(list,dict)) else value
    for name,value in out.get('v3',{}).items():
        ans['v3_'+name]=model.encode(value) if isinstance(value,(list,dict)) else value
    f=io.StringIO(newline='')
    w=csv.DictWriter(f,fieldnames=ans)
    w.writeheader()
    w.writerow(ans)
    return f.getvalue()

@router.get('/experiment/{key}')
@guarded
def original_experiment(key:str):
    """Return only the checked, unmodified archive behind this recording."""
    with storage.connect() as db:
        row=c.load(db,key)
        source=db.execute('SELECT filename,data FROM bench_files WHERE hash=?',(row['file'],)).fetchone()
    if not source or not source[0].lower().endswith('.zip') or model.digest(source[1])!=row['file']:
        raise ValueError('Original experiment ZIP unavailable or changed.')
    entries=list(c.read_zip(source[1]))
    if not any(tid==key and model.digest(raw)==row['raw_sha256'] for tid,raw,_,_ in entries):
        raise ValueError('No matching trial in this archive.')
    return Response(source[1],media_type='application/zip',
                    headers={'Content-Disposition':f'attachment; filename="experiment-{row["file"][:12]}.zip"'})


@router.get('/export/{ident}')
@guarded
def export(ident:str,kind:str='json'):
    with storage.connect() as db:
        item=db.execute('SELECT body FROM bench_reports WHERE id=?',(ident,)).fetchone()
    if not item:
        raise ValueError('Reopen the trial to save a report.')
    data=table(json.loads(item[0])) if kind=='csv' else item[0]
    ext='csv' if kind=='csv' else 'json'
    return Response(data,media_type='text/csv' if ext=='csv' else 'application/json',
                    headers={'Content-Disposition':f'attachment; filename="provisional-{ident[:12]}.{ext}"'})

def include(archive,summary):
    ids={t['id'] for t in summary['trials']}
    with storage.connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='bench_reports'").fetchone():
            return
        for row in db.execute('SELECT body FROM bench_reports ORDER BY rowid DESC'):
            out=json.loads(row[0])
            key=out['trial']['key']
            if key in ids:
                archive.writestr(key+'/provisional.json',row[0])
                archive.writestr(key+'/provisional.csv',table(out))
                ids.remove(key)
                if not ids:
                    break


@router.post('/virtual')
@guarded
def virtual(d:dict):
    idle()
    if set(d)!={'group','control'}:
        raise ValueError('Choose a bundled virtual group and control. Uploaded data are not simulation evidence.')
    with heavy():
        return groups.replay(d['group'],d['control'])

def linked(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='bench_v3_links'").fetchone():
        return {}
    return {x['session']:dict(owner=x['owner'],setup=x['setup'],revision=x['revision'])
            for x in db.execute('SELECT * FROM bench_v3_links')}

def associate(d):
    if d.get('revision'):
        raise ValueError('Return to the current recording before linking a calibration.')
    out=result(d)
    v=out['v3']
    r=out['trial']
    if (out['id']!=d.get('id') or not v.get('reference_count') or not out['calibration']
        or v['status']=='incompatible' or r['role']!='unknown' or v.get('nearest_temperature_difference_c',0)>1):
        raise ValueError('Check the current unknown, setup, water quality, temperature and active revision.')
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        m=c.get_model(db,d['owner'])
        if not m or m['archived'] or m['active']!=out['calibration'] or c.load(db,r['key'])['revision']!=r['revision']:
            raise ValueError('The recording or calibration changed. Review again.')
        db.execute('CREATE TABLE IF NOT EXISTS bench_v3_links(session TEXT PRIMARY KEY,setup TEXT,owner TEXT,revision TEXT)')
        db.execute('INSERT OR REPLACE INTO bench_v3_links VALUES(?,?,?,?)',
                   (r['session'],r['setup'],m['id'],m['active']))
        storage.audit(db,'operator','research reference',model.encode([r['session'],m['id'],m['active']]))
    return dict(owner=m['id'],revision=m['active'])
