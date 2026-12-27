"""Bounded local analysis jobs, independent of serial acquisition and M1 trial disposition."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import uuid

from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
from .. import storage
from ..capacity import slot
from .capture import EXAMPLE,WATER,load
from .registry import MODES,compare
from .worker import encode

router=APIRouter(prefix='/api/analysis')
pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='analysis-supervisor')
lock=threading.RLock()
jobs={}


class Request(BaseModel):
    recording:str
    mode:str='quick'
    profile:dict|None=None
    references:list[str]=Field(default_factory=list,max_length=12)


def plot(data):
    """Portable vector plots. No HTML supplied by the operator enters this SVG."""
    s=data['processing']
    plots=[('Recorded XYZ counts',s['raw_time_s'],list(zip(*s['xyz_counts'])),s['valid'])]
    if 'filtered' in s:
        plots.append(('Reference projection and corrected response',s['raw_time_s'],
                      [s['raw_projection'],s['noise_projection']],s['valid']))
        plots.append(('Uniform grid before and after SG smoothing',s['grid_s'],
                      [s['unfiltered'],s['filtered']],[True]*len(s['grid_s'])))
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" width="980" height="{250*len(plots)}">',
         '<rect width="100%" height="100%" fill="white"/>']
    for i,(label,t,series,valid) in enumerate(plots):
        top=i*250
        lo=min(map(min,series))
        hi=max(map(max,series))
        span=max(hi-lo,1e-10)
        svg.append(f'<text x="16" y="{top+20}">{label} · {lo:.5g} to {hi:.5g} · {t[0]:.2f} to {t[-1]:.2f} s</text>')
        for line,color in zip(series,['#a65a28','#087877','#334a93']):
            path=[]
            for j,(x,v) in enumerate(zip(t,line)):
                if not valid[j] and (i==0 or line is series[0]):
                    continue
                op='M' if not j or not valid[j-1] or x-t[j-1]>.055 else 'L'
                path.append(f'{op}{16+944*(x-t[0])/max(1e-9,t[-1]-t[0]):.2f},{top+226-184*(v-lo)/span:.2f}')
            svg.append(f'<path d="{" ".join(path)}" stroke="{color}" fill="none"/>')
    return ''.join(svg)+'</svg>'


def work(job,c,mode,profile,refs,folder):
    with lock:
        if job['status']=='cancelled':
            return
        job.update(status='running')
    reserved=False
    try:
        if mode=='quick':
            result=compare(c)
        else:
            reserved=slot.acquire(blocking=False)
            if not reserved:
                raise ValueError('Another model or simulation is running. Let it finish and retry.')
            data=encode(c,mode,profile,refs)
            env=dict(os.environ,PYTHONUTF8='1',OPENBLAS_NUM_THREADS='1',NUMBA_NUM_THREADS='2',
                     NUMBA_CACHE_DIR=str(storage.HOME/'cache'/'m2'))
            with lock:
                if job['status']=='cancelled':
                    return
                args=['--analysis-worker'] if getattr(sys,'frozen',False) else ['-B','-m','app.m2.worker']
                proc=subprocess.Popen([sys.executable,*args],cwd=storage.ROOT,
                         env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                         creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                job['process']=proc
            try:
                stdout,stderr=proc.communicate(data,timeout=300)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise ValueError('Analysis exceeded five minutes. The original capture is intact.')
            if proc.returncode:
                raise ValueError(stderr.decode(errors='replace')[-650:] or 'Worker stopped.')
            result=json.loads(stdout)
        if result['sha256']!=c.digest:
            raise ValueError('Analysis input identity changed.')
        summary=json.dumps(result,allow_nan=False,ensure_ascii=False)
        chart=plot(result)
        with lock:
            if job['status']=='cancelled':
                return
            folder.mkdir(exist_ok=True,parents=True)
            prefix=folder/job['id']
            for suffix,data in [('.svg',chart),('.json',summary)]:
                temp=prefix.with_suffix('.tmp')
                temp.write_text(data,encoding='utf8')
                temp.replace(prefix.with_suffix(suffix))
            job.update(status='done',prefix=prefix,output_sha256=hashlib.sha256(summary.encode()).hexdigest())
    except Exception as exc:
        with lock:
            if job['status']!='cancelled':
                job.update(status='error',message=str(exc))
    finally:
        if reserved:
            slot.release()
        with lock:
            job.pop('process',None)


def public(job):
    return {k:v for k,v in job.items() if k not in ('prefix','process')}


@router.post('')
def start(req:Request):
    if req.mode not in MODES:
        raise HTTPException(400,'Unsupported analysis mode.')
    try:
        c=load(req.recording)
        refs=[]
        for tid in dict.fromkeys(req.references):
            trial=storage.get_trial(tid)
            e=storage.get_experiment(trial['experiment_id'])
            if not (e['kind']=='known' and e.get('reference_source') and e['reference_cp'] and
                    trial['source']=='physical' and trial['accepted'] and trial['analysis'].get('automated_quality_passed')):
                raise ValueError('References require accepted physical trials of known viscosity.')
            refs.append((load(tid),e['reference_cp']))
        if req.recording not in (*WATER,EXAMPLE):
            folder=Path(storage.get_trial(req.recording)['folder'])/'analysis_m2'
        else:
            folder=storage.HOME/'replay_analysis'/req.recording
    except (KeyError,ValueError,OSError,TypeError) as exc:
        raise HTTPException(400,str(exc)) from exc
    with lock:
        if any(j['status'] in ('running','queued') for j in jobs.values()):
            raise HTTPException(409,'Analysis is busy. Wait for the active job or cancel it.')
        while len(jobs)>=64:
            jobs.pop(next(iter(jobs)))
        ident=uuid.uuid4().hex
        job=jobs[ident]=dict(id=ident,status='queued',sha256=c.digest,mode=req.mode)
        pool.submit(work,job,c,req.mode,req.profile if req.mode!='quick' else None,refs,folder)
        return public(job)


def find(ident):
    if ident not in jobs:
        raise HTTPException(404,'Unknown analysis job.')
    return jobs[ident]


@router.get('/{ident}')
def status(ident:str):
    with lock:
        return public(find(ident))


@router.post('/{ident}/cancel')
def cancel(ident:str):
    with lock:
        job=find(ident)
        if job['status'] in ('running','queued'):
            job['status']='cancelled'
            proc=job.get('process')
            if proc and proc.poll() is None:
                proc.terminate()
        return public(job)


@router.get('/{ident}/output/{ext}')
def output(ident:str,ext:str):
    with lock:
        job=find(ident)
        if job['status']!='done' or ext not in ('svg','json'):
            raise HTTPException(404,'Analysis output unavailable.')
        path=job['prefix'].with_suffix('.'+ext)
    return FileResponse(path,filename='VibraSense-'+ident+'.'+ext)
