"""VibraSense Studio 7 local-only HTTP API. One device controller; all data local."""
from __future__ import annotations
import os, io, json, csv, zipfile, threading, math, pathlib, sys, traceback, time
from functools import wraps
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import FileResponse,Response,HTMLResponse,StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import storage,library,science,physics,reports,raw_recording,raw_references,raw_release
from .device import DEVICE
from .capacity import heavy
from . import (historical_anomaly, historical_comparison, historical_evidence, historical_initialization,
               historical_noise, historical_planning, historical_plausibility, preprocessing_review, v6_requirements)
from .m2 import capture as replay_capture
from .m2.service import router as analysis_router
from .m3.service import router as calibration_router
from .twin_api import router as twin_router
from .m5.service import router as scientist_router

ROOT=pathlib.Path(__file__).resolve().parents[1]
storage.init()
app=FastAPI(title='VibraSense Studio 7',docs_url=None,redoc_url=None)

@app.get('/api/docs',include_in_schema=False)
def api_docs():
    """Local operation reference without external scripts or styles."""
    from html import escape
    rows=[]
    for path,methods in app.openapi()['paths'].items():
        for method,info in methods.items():
            rows.append(f'<li><b>{method.upper()}</b> <code>{escape(path)}</code> · {escape(info["summary"])}</li>')
    return HTMLResponse('<meta charset="utf-8"><title>VibraSense API</title><h1>Local API</h1>'
                        '<a href="/openapi.json">Full OpenAPI schema</a><ul>'+''.join(rows)+'</ul>')
from .bench.service import router as bench_router
app.include_router(bench_router)
from .exhibition.api import router as exhibition_router
app.include_router(exhibition_router)
app.include_router(analysis_router)
app.include_router(calibration_router)
app.include_router(twin_router)
app.include_router(scientist_router)
class StudioAssets(StaticFiles):
    async def get_response(self,path,scope):
        response=await super().get_response(path,scope)
        response.headers["Cache-Control"]="no-cache, must-revalidate"
        return response

app.mount('/web',StudioAssets(directory=str(ROOT/'web')),name='web')
app.mount('/assets',StaticFiles(directory=str(ROOT/'assets')),name='assets')

class Payload(BaseModel):
    data:dict={}


def payload(data):
    if not isinstance(data,dict):raise HTTPException(400,'Expected JSON object')
    return data

def endpoint(fn):
    """Convert expected operator/hardware problems to safe, readable API errors."""
    @wraps(fn)
    def inner(*args,**kwargs):
        try:return fn(*args,**kwargs)
        except HTTPException:raise
        except (KeyError,ValueError,TypeError,RuntimeError,OSError,ZeroDivisionError) as exc:
            raise HTTPException(400,detail=str(exc))
    inner.__name__=fn.__name__
    inner.__annotations__=getattr(fn,'__annotations__',{})
    return inner

@app.get('/')
def index():return FileResponse(ROOT/'web'/'index.html')

@app.get('/api/health')
def health():return {'ok':True,'version':'7.1','firmware':'VS5 / VS5.1','data_dir':str(storage.HOME),
                        'release':'M7.1','portable':getattr(sys,'frozen',False),
                        'offline':os.environ.get('VIBRASENSE_OFFLINE')=='1','v6':science.V6_AVAILABLE,
                        'features':['direct_magnetic','position_optional','five_trial_wizard','calibration_library','physics_simulation','virtual_inverse','LCD_guidance']}

from . import firmware_update as updater

@app.get('/api/release/cases')
@endpoint
def release_cases():
    from .motion import release_library
    return release_library()


@app.get('/api/release/firmware')
def release_state():
    return dict(port=DEVICE.port if not DEVICE.demo else None,progress=updater.progress,
                writing=updater.writing,version=(DEVICE.identity or {}).get('firmware'))


@app.post('/api/release/firmware')
@endpoint
def release_update(request:Request,d:dict):
    host=request.headers.get('host','')
    if (request.headers.get('origin')!='http://'+host or host.split(':')[0]!='127.0.0.1'
            or request.headers.get('x-vibrasense')!='local-update'):
        raise HTTPException(403,'Use the Studio firmware screen.')
    mode=d.get('mode')
    if mode=='dry':return updater.dry_run()
    if mode=='cancel':return updater.stop()
    port=d.get('port')
    if not isinstance(port,str) or mode not in ('inspect','write') or d.get('confirmation')!=mode+' '+port:
        raise ValueError('Confirm the selected device and action.')
    if mode=='write' and not isinstance(d.get('token'),str):raise ValueError('Review required.')
    return updater.update(DEVICE,port,d.get('token') if mode=='write' else None)

@app.get('/api/settling')
def settling():return dict(DEVICE.hold_status)

@app.post('/api/settling/cancel')
def cancel_settling():
    if DEVICE.hold_status['active']:DEVICE.hold_cancel.set()
    return dict(DEVICE.hold_status)

@app.get('/api/status')
def status():return DEVICE.poll()

@app.get('/api/ports')
def ports():return DEVICE.port_list()

@app.get('/api/self-test')
@endpoint
def self_test():return DEVICE.diagnostics()

@app.post('/api/connect')
@endpoint
def connect(d:dict):return DEVICE.connect(str(d.get('port','')))

@app.post('/api/disconnect')
@endpoint
def disconnect():return DEVICE.disconnect()

@app.post('/api/mode')
@endpoint
def mode(d:dict):return DEVICE.set_mode(d.get('mode','ready'))

@app.post('/api/ui')
@endpoint
def screen(d:dict):return DEVICE.ui(d.get('screen','READY'),*list(d.get('args',[]))[:2])

@app.post('/api/reference')
@endpoint
def reference(d:dict):
    step=d.get('step','EQ')
    if step in ('NEG','STRETCH') and not d.get('stretch_mm'):
        raise ValueError('Measure the actual held distance in mm before saving.')
    return DEVICE.capture_reference(step,float(d.get('stretch_mm',0)),d.get('experiment_id'))

@app.post('/api/reset-step')
@endpoint
def reset_step(d:dict=None):return DEVICE.reset_step((d or {}).get('experiment_id'))

@app.post('/api/raw/start')
@endpoint
def start_raw(d:dict):
    return DEVICE.raw_start(d['boot_id'],d['recording_id'],plan=d.get('plan'),workflow=d.get('workflow'))

@app.post('/api/raw/resume')
@endpoint
def resume_raw(d:dict):
    return DEVICE.raw_start(d['boot_id'],d['recording_id'],resume=True,workflow=d.get('workflow'))

@app.post('/api/raw/mark')
@endpoint
def raw_marker(d:dict):
    return DEVICE.raw_mark(d['boot_id'],d['recording_id'],d['label'],d.get('reference'))

@app.get('/api/raw/{boot_id}/{recording_id}/references')
@endpoint
def reference_review(boot_id:int,recording_id:int,start:int|None=None,stop:int|None=None):
    return raw_references.review(boot_id,recording_id,start,stop)

@app.post('/api/raw/{boot_id}/{recording_id}/references')
@endpoint
def reference_reselect(boot_id:int,recording_id:int,d:dict):
    return raw_references.reselect(boot_id,recording_id,d)

@app.get('/api/raw/{boot_id}/{recording_id}/release')
@endpoint
def release_review(boot_id:int,recording_id:int,focus:int|None=None):
    return raw_release.review(boot_id,recording_id,focus)

@app.post('/api/raw/{boot_id}/{recording_id}/release')
@endpoint
def release_correction(boot_id:int,recording_id:int,d:dict):
    return raw_release.correct(boot_id,recording_id,d)

@app.get('/api/raw/{boot_id}/{recording_id}/workflow')
@endpoint
def workflow_review(boot_id:int,recording_id:int):
    return raw_release.review(boot_id,recording_id,workflow=True)

def _preprocessed(load,download,refine):
    with heavy():
        result=load()
        if refine is not None:result=preprocessing_review.refine(result,refine)
        if download is None:return preprocessing_review.preview(result)
        data=preprocessing_review.bundle(result,download)
        return Response(data,media_type='application/zip',headers={'Content-Disposition':
                        f'attachment; filename="VibraSense-preprocessing-{download[:12]}.zip"'})

@app.get('/api/raw/{boot_id}/{recording_id}/preprocessing')
@endpoint
def raw_preprocessing(boot_id:int,recording_id:int,download:str=None,refine:str=None):
    return _preprocessed(lambda:preprocessing_review.recording(boot_id,recording_id),download,refine)

@app.get('/api/raw/{boot_id}/{recording_id}/prefix/preprocessing')
@endpoint
def prefix_preprocessing(boot_id:int,recording_id:int,download:str=None,refine:str=None):
    return _preprocessed(lambda:preprocessing_review.prefix(boot_id,recording_id),download,refine)

@app.get('/api/trials/{tid}/preprocessing')
@endpoint
def trial_preprocessing(tid:str,download:str=None,refine:str=None):
    return _preprocessed(lambda:preprocessing_review.buffered(tid),download,refine)

@app.get('/api/raw/archives')
@endpoint
def raw_archives():
    return raw_recording.archives()

@app.post('/api/raw/{boot_id}/{recording_id}/prefix')
@endpoint
def raw_prefix(boot_id:int,recording_id:int,d:dict):
    if DEVICE.busy:
        raise ValueError('Wait for the active recording to finish before exporting a prefix.')
    return raw_recording.recover_prefix(boot_id,recording_id,
        'OPERATOR_REPORTED_POWER_LOSS' if d.get('power_lost') is True else 'INTERRUPTED_UNKNOWN_TAIL')

@app.get('/api/raw/{boot_id}/{recording_id}/bundle')
@endpoint
def raw_bundle(boot_id:int,recording_id:int,partial:bool=False):
    import tempfile
    from starlette.background import BackgroundTask
    folder=(raw_recording.latest_prefix if partial else raw_recording.directory)(boot_id,recording_id)
    receipt=raw_recording.verify(folder)
    if (receipt.get('boot_id'),receipt.get('recording_id'))!=(boot_id,recording_id):
        raise ValueError('Wrong evidence identity.')
    temp=tempfile.TemporaryFile()
    try:
        with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_DEFLATED) as z:
            for name in ('raw.csv','metadata.json','events.jsonl','metadata.sha256'):
                if (folder/name).is_file():
                    z.write(folder/name,name)
        temp.seek(0)
        name=f'RAW1-{boot_id}-{recording_id}'+('-partial' if partial else '')+'.zip'
        return StreamingResponse(iter(lambda:temp.read(65536),b''),media_type='application/zip',
            headers={'Content-Disposition':f'attachment; filename="{name}"'},background=BackgroundTask(temp.close))
    except Exception:
        temp.close()
        raise

@app.post('/api/raw/stop')
@endpoint
def stop_raw(d:dict):
    return DEVICE.raw_stop(d['boot_id'],d['recording_id'])

@app.get('/api/raw/{boot_id}/{recording_id}/csv')
@endpoint
def raw_csv(boot_id:int,recording_id:int):
    directory=raw_recording.directory(boot_id,recording_id)
    path=directory/'raw.csv'
    receipt=raw_recording.verify(directory)
    if (receipt.get('boot_id'),receipt.get('recording_id'))!=(boot_id,recording_id):
        raise ValueError('Wrong evidence identity.')
    return FileResponse(path,filename=f'RAW1-{boot_id}-{recording_id}.csv',media_type='text/csv')

@app.post('/api/motion')
@endpoint
def motion_start(d:dict):
    return DEVICE.start_motion(d['experiment_id'],d.get('measured_mm'),d.get('continuous') is True,d.get('guided') is True)

@app.post('/api/motion/step')
@endpoint
def motion_step(d:dict):
    return DEVICE.advance_motion(d)

@app.post('/api/motion-review')
@endpoint
def motion_review(d:dict):
    from .motion_review import review_stream
    return StreamingResponse(review_stream(d['experiment_id'],d.get('local_model') is True,
                                           d.get('compact') is True),
                             media_type='application/x-ndjson',headers={'Cache-Control':'no-store'})

@app.post('/api/capture')
@endpoint
def start_capture(d:dict):return DEVICE.start_capture(d['experiment_id'])

@app.post('/api/recover')
@endpoint
def recover(d:dict):return DEVICE.recover(d['experiment_id'])

@app.post('/api/cancel')
@endpoint
def cancel():return DEVICE.cancel()

@app.post('/api/sensor-snapshot')
@endpoint
def sensor_snapshot(d:dict):return DEVICE.snapshot(int(d.get('n',10)))

@app.get('/api/experiments')
def experiments():return storage.list_experiments()

@app.post('/api/experiments')
@endpoint
def create_experiment(d:dict):return storage.create_experiment(d)

@app.get('/api/experiments/{eid}')
@endpoint
def experiment(eid:str):return reports.experiment_report(eid)

@app.get('/api/experiments/{eid}/export')
@endpoint
def export_experiment(eid:str):
    # No user-controlled path access; eid is matched to database entry.
    summary=reports.experiment_report(eid)
    root=storage.run_folder(eid)
    mem=io.BytesIO()
    with zipfile.ZipFile(mem,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for p in root.rglob('*'):
            if p.is_file() and p.suffix!='.tmp' and p.resolve().is_relative_to(root.resolve()):
                path=p.relative_to(root).as_posix()
                # ZipInfo.from_file normalizes even POSIX names back to Windows
                # separators. Use the same member names in headers and hash reads.
                if p.name in ('raw.csv','analysis.json'):
                    z.writestr(path,p.read_bytes())
                else:
                    z.write(p,path)
        reports.write_reports(z,summary)
    mem.seek(0)
    return StreamingResponse(mem,media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="vibrasense_{eid[:8]}_experiment.zip"'})

@app.get('/api/trials/{tid}')
@endpoint
def trial(tid:str):
    t=storage.get_trial(tid)
    result=dict(t)
    result['meta']=json.loads((pathlib.Path(t['folder'])/'metadata.json').read_text())
    return result

@app.get('/api/trials/{tid}/raw')
@endpoint
def raw_trial(tid:str):
    p=pathlib.Path(storage.get_trial(tid)['folder'])/'raw.csv'
    if not p.exists():raise ValueError('Raw recording is missing; recover from the original archive.')
    return FileResponse(p,filename=f'VibraSense_{tid[:8]}_raw.csv',media_type='text/csv')

@app.get('/api/experiments/{eid}/history-trials')
@endpoint
def history_trials(eid:str):
    return historical_comparison.choices(eid)

@app.get('/api/experiments/{eid}/history-comparison')
@endpoint
def history_comparison(eid:str,trial:str,historical:str,download:str|None=None):
    with heavy():
        result=historical_comparison.compare(eid,trial,historical)
    if download is None:
        return result
    if download!=result['comparison_id']:
        raise ValueError('The comparison changed. Review the selected recordings again before downloading.')
    return Response(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),media_type='application/json',
                    headers={'Content-Disposition':f'attachment; filename="VibraSense-comparison-{download[:12]}.json"'})

@app.get('/api/experiments/{eid}/history-plausibility')
@endpoint
def history_plausibility(eid:str,trial:str,historical:str,comparison_id:str,download:str|None=None):
    with heavy():
        result=historical_plausibility.check(eid,trial,historical,comparison_id)
    if download is None:
        return result
    if download!=result['check_id']:
        raise ValueError('The timing check changed. Check the frequency again before downloading.')
    return Response(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),media_type='application/json',
                    headers={'Content-Disposition':f'attachment; filename="VibraSense-plausibility-{download[:12]}.json"'})

@app.get('/api/experiments/{eid}/history-calibration-plan')
@endpoint
def history_calibration_plan(eid:str,trial:str,historical:str,comparison_id:str,download:str|None=None):
    with heavy():
        result=historical_planning.plan(eid,trial,historical,comparison_id)
    if download is None:
        return result
    if download!=result['plan_id']:
        raise ValueError('The calibration plan changed. Review the source evidence again before downloading.')
    return Response(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),media_type='application/json',
                    headers={'Content-Disposition':f'attachment; filename="VibraSense-calibration-plan-{download[:12]}.json"'})

@app.get('/api/experiments/{eid}/history-anomalies')
@endpoint
def history_anomalies(eid:str,trial:str,historical:str,comparison_id:str,download:str|None=None):
    with heavy():
        result=historical_anomaly.detect(eid,trial,historical,comparison_id)
    if download is None:
        return result
    if download!=result['anomaly_id']:
        raise ValueError('The departure check changed. Review the recordings again before downloading.')
    return Response(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),media_type='application/json',
                    headers={'Content-Disposition':f'attachment; filename="VibraSense-anomalies-{download[:12]}.json"'})

@app.get('/api/experiments/{eid}/history-noise')
@endpoint
def history_noise(eid:str,trial:str,historical:str,comparison_id:str,download:str|None=None):
    with heavy():
        result=historical_noise.characterize(eid,trial,historical,comparison_id)
    if download is None:
        return result
    if download!=result['noise_id']:
        raise ValueError('The noise evidence changed. Review both holds again before downloading.')
    return Response(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),media_type='application/json',
                    headers={'Content-Disposition':f'attachment; filename="VibraSense-hold-noise-{download[:12]}.json"'})

@app.get('/api/experiments/{eid}/history-fit')
@endpoint
def history_fit(eid:str,trial:str,historical:str|None=None,comparison_id:str|None=None,download:str|None=None):
    with heavy():
        result=historical_initialization.fit(eid,trial,historical,comparison_id)
    if download is None:
        return result
    if download!=result['fit_id']:
        raise ValueError('The fit or its evidence changed. Run the fit again before downloading.')
    return Response(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),media_type='application/json',
                    headers={'Content-Disposition':f'attachment; filename="VibraSense-history-fit-{download[:12]}.json"'})

@app.get('/api/history/evidence/{kind}/{ident}')
@endpoint
def evidence_lookup(kind:str,ident:str,current:str|None=None):
    return historical_evidence.lookup(kind,ident,current)

@app.get('/api/history/references')
@endpoint
def historical_references(query:str):
    return historical_evidence.references(query)

@app.get('/api/replay/{recording}')
@endpoint
def replay(recording:str):
    """Return recorded samples in their original time base, without creating a new trial."""
    if recording in replay_capture.ARCHIVE_SHA256:
        c=replay_capture.load(recording)
        simulated=recording==replay_capture.EXAMPLE
        note=('Simulated XYZ and reference holds. This example cannot qualify a physical measurement.'
              if simulated else 'Historical water data. Sensor freshness is unknown. Independent static references and probe temperatures unavailable.')
        return dict(source='replay',origin='synthetic' if simulated else 'archived water export',
                    name=recording,archive=replay_capture.archive_identity(c),evidence=historical_evidence.archive(c),qualified=False,
                    raw=[[r[1]/1e6,*r[2:5]] for r in c.ticks],derived=[],note=note)
    trial=storage.get_trial(recording)
    path=pathlib.Path(trial['folder'])/'raw.csv'
    with path.open(newline='') as stream:
        series=[[int(r['t_us'])/1e6,int(r['bx']),int(r['by']),int(r['bz'])] for r in csv.DictReader(stream)]
    return {'source':'replay','origin':trial['source'],'name':storage.get_experiment(trial['experiment_id'])['label'],
            'raw':series,'derived':trial['analysis'].get('chart',[]),'note':trial['reason']}

@app.post('/api/trials/{tid}/review')
@endpoint
def review_trial(tid:str,d:dict):
    storage.set_trial_acceptance(tid,bool(d.get('accepted')),str(d.get('reason','')))
    return storage.get_trial(tid)

@app.get('/api/calibration/datasets')
def datasets():return library.list_datasets()

@app.get('/api/calibration/datasets/{did}')
@endpoint
def dataset(did:str):return library.preview(did)

@app.get('/api/calibration/datasets/{did}/csv')
@endpoint
def dataset_csv(did:str):return Response(library.archive_bytes(did),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="{library.META[did]["filename"]}"'})

@app.post('/api/calibration/compare')
@endpoint
def compare_datasets(d:dict):return library.compare_datasets(d['first'],d['second'])

@app.post('/api/calibration/compatibility')
@endpoint
def calibration_compatibility(d:dict):
    return library.rank_archives_at_known_ruler_z(d['z_mm'],d['xyz'],d.get('sd'))

@app.get('/api/calibration/profiles')
def profiles():return library.profiles()

@app.get('/api/calibration/profile/{pid}')
@endpoint
def profile(pid:str):return {'profile':library.profile(pid),'observations':library.list_observations(pid),'recommend':library.recommend(pid)}

@app.post('/api/calibration/import')
@endpoint
def import_profile(d:dict):return library.create_profile_from_dataset(d['dataset'],d['geometry'],d.get('name'))

@app.post('/api/calibration/point')
@endpoint
def add_point(d:dict):
    if DEVICE.demo or str(d.get('source','')).lower() in ('demo','replay'):
        raise ValueError('Practice and replay data cannot become measured calibration points.')
    return library.new_observation(d['profile_id'],d['z_mm'],d['xyz'],d['sd'],d.get('role','candidate'),d.get('geometry'),d.get('source','current ESP32'))

@app.post('/api/calibration/revision')
@endpoint
def make_revision(d:dict):return library.build_candidate(d['profile_id'],d.get('point_ids',[]),d.get('name'))

@app.post('/api/calibration/activate')
@endpoint
def activate(d:dict):return library.activate(d['profile_id'],bool(d.get('ack_geometry')))

@app.get('/api/calibration/position')
@endpoint
def position(bx:float,by:float,bz:float,pid:str=None):return library.solve(pid,[bx,by,bz])

@app.get('/api/apparatus')
def apparatus():return storage.list_apparatus()

@app.post('/api/apparatus')
@endpoint
def update_apparatus(d:dict):return storage.set_apparatus(d)

@app.get('/api/fluid-models')
def fluid_models():return science.models()

@app.post('/api/fluid-models/train')
@endpoint
def train(d:dict):return science.train_model(d.get('apparatus','prototype-1'))

@app.get('/api/fluid-models/suggestions')
def fluid_suggestions(apparatus:str='prototype-1'):return science.suggestions(apparatus)

@app.post('/api/infer')
@endpoint
def infer(d:dict):return science.infer_empirical(d['experiment_id'],d.get('model_id'))

@app.post('/api/approved-lcd-result')
@endpoint
def approved_lcd_result(d:dict):
    # Derive the result again server-side. The browser cannot send arbitrary unqualified viscosity.
    result=science.infer_empirical(d['experiment_id'])
    if result['status']!='CALIBRATED_ESTIMATE':raise ValueError('LCD viscosity withheld: '+result.get('message','calibration not validated'))
    tid=DEVICE.last_trial
    if not tid or storage.get_trial(tid)['experiment_id']!=d['experiment_id']:
        raise ValueError('No matching recent physical capture; result was not sent to the LCD.')
    trial=storage.get_trial(tid)
    if trial['source']!='physical' or not trial['accepted'] or not trial['analysis'].get('automated_quality_passed',False):
        raise ValueError('The most recent ESP32 capture is not an accepted physical trial. The LCD cannot show a qualified value for a rejected or simulated capture.')
    cid=trial['capture_id']
    DEVICE.display_result(cid,result['dynamic_viscosity_cP'],False,
                          nu_cst=result.get('kinematic_viscosity_cSt'),
                          temp_c=trial.get('temperature'),
                          velocity_m_s=trial['features'].get('peak_velocity_m_s'))
    return {'ok':True,'lcd_value_cP':result['dynamic_viscosity_cP'],'status':result['status']}

@app.post('/api/simulate')
@endpoint
def simulate(d:dict):return physics.simulate(d)

# Heavy adaptive V6 inverse runs in an isolated worker, never on the device polling thread.
JOBS={};JOB_LOCK=threading.RLock();WORK=ThreadPoolExecutor(max_workers=1)

def virtual_work(tid,jobid,inputs):
    try:
        t,e,meta,raw,checks=inputs
        p=pathlib.Path(t['folder'])
        # Virtual estimates are conditional, even with an apparatus profile. Never upgrade to measured viscosity.
        with heavy():
            out=science.ensemble6.analyze(meta,raw,e['density'],t['temperature'],progress=lambda s:_job_status(jobid,'running',s))
        payload=science.safe_json(dict(out,requirements=checks))
        (p/'virtual_inverse.json').write_text(json.dumps(payload,indent=2))
        with JOB_LOCK:JOBS[jobid]={'status':'done','result':payload,'trial_id':tid,'message':'Virtual candidate complete. Not measured viscosity.'}
    except Exception as exc:
        with JOB_LOCK:JOBS[jobid]={'status':'error','message':str(exc),'trial_id':tid}

def _job_status(jobid,status,message):
    with JOB_LOCK:JOBS[jobid].update(status=status,message=message)

def _v6_inputs(tid):
    if not science.V6_AVAILABLE:raise ValueError('The V6 engine requires Numba.')
    return v6_requirements.buffered(tid)

@app.get('/api/trials/{tid}/v6-requirements')
@endpoint
def virtual_requirements(tid:str):
    return _v6_inputs(tid)[-1]

@app.post('/api/virtual-inverse')
@endpoint
def start_virtual(d:dict):
    tid=str(d['trial_id'])
    inputs=_v6_inputs(tid)
    checks=inputs[-1]
    if not checks['inverse_ready']:
        raise ValueError(' '.join(checks['inverse_blockers']))
    import uuid
    id=uuid.uuid4().hex
    with JOB_LOCK:
        if any(j['status'] in ('queued','running') for j in JOBS.values()):
            raise HTTPException(409,'A virtual inversion is running. Wait before submitting another.')
        while len(JOBS)>=3:JOBS.pop(next(iter(JOBS)))
        JOBS[id]={'status':'queued','message':'Waiting for free physics worker','trial_id':tid}
    WORK.submit(virtual_work,tid,id,inputs)
    return {'job':id,'status':'queued','source':'SIMULATION_INFERENCE_ONLY'}

@app.get('/api/virtual-inverse/{job}')
@endpoint
def virtual_status(job:str):
    with JOB_LOCK:
        if job not in JOBS:raise ValueError('Virtual inverse job not found (jobs do not persist across restarts).')
        return JOBS[job]

@app.get('/api/cfd')
def cfd():return {'gallery':json.loads((ROOT/'assets/cfd/gallery.json').read_text()),'warning':'Imported CFD screenshots, not real-time or numerically complete CFD.'}

@app.get('/api/research')
def research():
    return {'archives':[{'filename':f.name,'size_mb':round(f.stat().st_size/1048576,2)} for f in (ROOT/'archives').glob('*.zip')],
            'note':'Private legacy backups are excluded from the public distribution. Do not run two app instances on the same COM port.'}

@app.post('/api/backup')
@endpoint
def backup(d:dict):
    p=storage.backup_database();return {'status':'saved','path':str(p)}

@app.get('/api/backup/full')
@endpoint
def full_backup():
    if DEVICE.busy or DEVICE.hold_status.get('active'):
        raise HTTPException(409,'Finish saving the measurement before creating a full backup.')
    p=storage.backup_all()
    return FileResponse(p,filename=p.name,media_type='application/zip',
                        headers={'Cache-Control':'no-store'})

# One click export of a comprehensive human-readable verification log, without mislabeling as measured accuracy.
@app.get('/api/verification')
def verification():
    return {'software_release':'VibraSense Studio 7.1 / M7.1','source_review':'V6 physics/source and FINAL4 archived; original V5 acquisition preserved',
            'hardware_tested_in_this_environment':False,'empirical_viscosity_certified':False,
            'required':['Real ESP32 connection','LCD I2C electrical voltage verification','DS18B20 reading against thermometer',
                        'Independent ruler validation of current geometry','Measured k, moving mass and sphere diameter',
                        'Five physical repeats across four distinct reference liquids and held-out fluid',
                        'Windows launcher and firmware build test on actual user PC'],
            'scientific_state':'All virtual candidate bands are sensitivity sets; no simulated data used to train physical calibration.'}

