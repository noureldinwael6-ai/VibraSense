"""Bounded single-worker twin jobs with an in-memory result cache."""
import csv
import io
import json
import math
import threading
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from . import storage,twin,twin_bank,twin_search,twin_waveform
from .capacity import heavy
from .m2.capture import WATER
from .m3 import repository

router=APIRouter(prefix='/api/twin')
_lock=threading.RLock()
_worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix='digital-twin')
_jobs=OrderedDict()
_cache=OrderedDict()

class Cancelled(Exception):
    pass

def _run(job,c,key):
    def progress(message,fraction):
        with _lock:
            if job['status']=='cancelling':raise Cancelled
            job.update(status='running',message=message,progress=fraction)
    try:
        with heavy():
            result=twin.run(c,progress)
        with _lock:
            progress('Completed',1)
            if key and (result['losses'] or c['memory_limited'] or c['seconds']<8):
                _cache[key]=result
                while len(_cache)>2:_cache.popitem(last=False)
            job.update(status='done',result=result)
    except Cancelled:
        with _lock:job.update(status='cancelled',message='Simulation cancelled.')
    except Exception as exc:
        with _lock:
            job.update(status='cancelled' if job['status']=='cancelling' else 'error',message=str(exc))

def _get(id):
    job=_jobs.get(id)
    if not job:raise HTTPException(404,'Simulation job expired.')
    return job

@router.get('/options')
def options():
    with storage.connect() as db:
        setups=[dict(id=r[0],name=json.loads(r[1])['name'],geometry=twin.setup_fields(json.loads(r[1])))
                for r in db.execute('SELECT id,body FROM cal_setups ORDER BY rowid DESC')]
        saved=storage.rows(db,'''SELECT t.id,e.label,t.source,t.created FROM trials t
                                JOIN experiments e ON t.experiment_id=e.id ORDER BY t.created DESC,t.rowid DESC''')
    return dict(setups=setups,
                recordings=[{'id':name,'label':name+' · archived water'} for name in WATER]+
                 [{'id':t['id'],'label':t['label']+' · '+t['source']+' · '+t['created']} for t in saved])

@router.post('/recording-settings')
def recording_settings(data:dict):
    # Only fill measured inputs, never a target viscosity or a calibration.
    try:
        trial=storage.get_trial(str(data.get('recording','')))
        capture,hashes=twin.load_trial(trial)
        m=capture.meta
        if trial['analysis'].get('input_sha256')!=hashes:
            raise ValueError('The original trial checksums are missing or differ.')
        if capture.reason or m.get('reason')!='COMPLETE' or m.get('inferred_references'):
            raise ValueError('Use a completed buffered release with independent references. Other trials remain available for review.')
        cue=m.get('onset')
        if type(cue) is not int or not 0<=cue<len(capture.ticks)-1:
            raise ValueError('A verified release cue is required.')
        setup=m['apparatus']
        if setup=='prototype-1' and capture.origin=='demo':
            setup=''
        elif not setup or 'placement' not in repository.setup(setup):
            raise ValueError('No matching measured sensor placement is available.')
        span=capture.ticks[-1][1]-capture.ticks[cue][1]
        if not 0<span<=60000000:
            raise ValueError('The recorded span cannot be covered within 60 seconds.')
        settings=dict(setup=setup,seconds=max(2,math.ceil(span/1e6)))
        for name,value in [('rho',capture.density),('stroke_mm',m.get('stretch_mm')),
                           ('temperature',capture.temperature)]:
            if name=='temperature' and value is None and capture.origin=='demo':
                continue
            _,lo,hi=twin.LIMITS[name]
            if type(value) not in (int,float) or not lo<=value<=hi:
                raise ValueError('Missing or unsupported recorded '+name+'.')
            settings[name]=value
        return settings
    except (KeyError,TypeError,ValueError,OSError,IndexError) as exc:
        raise HTTPException(400,str(exc)) from exc


@router.post('/plan')
def plan(data:dict):
    try:
        c=twin.config(data)
        if c['memory_limited']:raise ValueError('Enable bank access to compare virtual stroke information.')
        with heavy():
            result=twin_bank.design(c)
        if result['recommended'] is not None:
            for candidate in result['candidates']:
                candidate['expected_log_sd_reduction']=1-math.exp(-candidate['information_gain_nats'])
        return result
    except (ValueError,TypeError,OSError) as exc:raise HTTPException(400,str(exc))

@router.post('')
def start(data:dict):
    try:c=twin.config(data)
    except (ValueError,TypeError,KeyError) as exc:raise HTTPException(400,str(exc))
    key=None if c['recording'] else repository.identifier(c)
    if key and not c['memory_limited'] and c['seconds']>=8:
        try:key=(key,twin_bank.source_key())
        except ValueError:key=None  # Still deliver the forward run with a bank refusal.
    with _lock:
        if any(j['status'] in ('queued','running','cancelling') for j in _jobs.values()):
            raise HTTPException(409,'A simulation is already running.')
        while len(_jobs)>=3:_jobs.popitem(last=False)
        id=uuid.uuid4().hex
        job=_jobs[id]=dict(id=id,status='queued',progress=0,message='Waiting for CPU')
        if key in _cache:
            job.update(status='done',result=_cache[key],progress=1,message='Restored computed scenario')
        else:_worker.submit(_run,job,c,key)
        return {k:v for k,v in job.items() if k!='result'}

@router.get('/{id}')
def state(id:str):
    with _lock:return {k:v for k,v in _get(id).items() if k!='result'}

@router.post('/{id}/cancel')
def cancel(id:str):
    with _lock:
        job=_get(id)
        if job['status'] in ('queued','running'):job['status']='cancelling'
        return {'status':job['status']}

@router.get('/{id}/result')
def result(id:str):
    with _lock:
        job=_get(id)
        if job['status']!='done':raise HTTPException(409,'Simulation result is unavailable.')
        return job['result']

@router.get('/{id}/export/{kind}')
def export(id:str,kind:str):
    r=result(id)
    wave=r.get('waveform')
    if kind=='json':
        summary={'waveform':{k:v for k,v in wave.items() if k!='rows'}} if wave else {}
        if r.get('search'):
            summary['search']=twin_search.summary(r['search'])
        data=json.dumps(dict(version=r['version'],config=r['config'],convergence=r['convergence'],magnetic=r['magnetic'],
                            replay_sha256=r['recording']['hash'] if r['recording'] else None,
                            bank_support=r['bank_support'],bank_sha256=r['losses']['bank'] if r['losses'] else None,
                            **summary),allow_nan=False)
        media='application/json'
    elif kind=='matches':
        search=r.get('search',{})
        if search.get('status')!='compared':
            raise HTTPException(404,'No compatible simulations for this recording.')
        stream=io.StringIO()
        out=csv.writer(stream)
        out.writerow(['capture_sha256','source','simulation_only','basis','profile_id','input_cP',
                      'duration_s','coverage','rms_xyz_vector','rms_x','rms_y','rms_z','edge'])
        for name in ('local','bank'):
            group=search[name]
            for match in group.get('matches',[]):
                out.writerow([search['capture_sha256'],wave['source'],True,name,match.get('profile'),
                              match['simulation_cP'],group['support']['duration_s'],group['support']['coverage'],
                              match['rms_vector'],*match['rms_xyz'],match['edge']])
        data=stream.getvalue()
        media='text/csv'
    elif kind=='waveform':
        if not wave or wave['status']!='compared':
            raise HTTPException(404,'No compatible waveform comparison for this run.')
        stream=io.StringIO()
        out=csv.writer(stream)
        out.writerow(['source','capture_sha256',*twin_waveform.COLUMNS])
        out.writerows([wave['source'],wave['capture_sha256'],*row] for row in wave['rows'])
        data=stream.getvalue()
        media='text/csv'
    elif kind=='csv':
        stream=io.StringIO()
        out=csv.writer(stream)
        hold=r.get('pre_release')
        columns=list(r['columns'])
        if hold:
            columns.extend(k for k in hold['columns'] if k not in r['columns'])
        out.writerow(['scenario',*columns])
        if hold:
            for row in hold['series']:
                values=dict(zip(hold['columns'],row,strict=True))
                out.writerow(['pre_release',*(values.get(k) for k in columns)])
        blank=[None]*(len(columns)-len(r['columns']))
        for label,rows in [('base',r['series']),('comparison',r['compare'])]:
            if rows:out.writerows([label,*row,*blank] for row in rows)
        data=stream.getvalue()
        media='text/csv'
    else:raise HTTPException(404,'Choose JSON, CSV, waveform or matches.')
    suffix=kind+'.csv' if kind in ('waveform','matches') else kind
    return Response(data,media_type=media,headers={'Content-Disposition':f'attachment; filename="VibraSense-Twin-{id[:8]}.{suffix}"'})
