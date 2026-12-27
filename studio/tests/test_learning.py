"""Isolated comparisons, provenance, numerical advice and installed model transport."""
import asyncio
from contextlib import asynccontextmanager
import json
from types import SimpleNamespace

import httpx
import pytest

from app import storage
from app.bench import catalog, model, service
from app.bench.unified import archive, mechanics
from app.m5 import runtime
from test_bench import lab, wave


def point(x, cp=None):
    return dict(role='standard', verified_source=True, reference_source='fixture', setup='A',
                firmware='HOLD2', sensor={'range':8}, protocol='HOLD', stroke_mm=30,
                density=1000, temperature_c=22, flags=[], session=str(x), raw_sha256=str(x),
                reference_cp=cp or x*x, damping=dict(regime='under', r2=.999, beta_per_s=x))


def test_grouped_predictions_and_non_promotion():
    rows=[point(i) for i in (1,2,3,4,5)]
    target=dict(point(2.5),role='unknown',reference_cp=None)
    # Repeated releases must not change the number of levels or leak into validation.
    repeats=[dict(rows[0],raw_sha256='repeat'+str(i)) for i in range(10)]
    result=mechanics.study(rows+repeats+[rows[0]],target)
    assert result['sessions']==5 and result['releases']==15
    assert result['selected']=='log-log' and not result['validated']
    assert result['models'][0]['worst']==pytest.approx(.25)
    assert result['comparison_cP']==pytest.approx(6.25)
    assert result['models'][1]['worst']<1e-10
    # A review cannot turn a duplicate, incompatible or manual source into a fourth level.
    for patch in [dict(temperature_c=21),dict(firmware='old'),dict(verified_source=False),
                  dict(sensor={'range':2}),dict(manual=21),dict(flags=['INCOMPLETE']),
                  dict(role='unknown'),dict(session=target['session']),dict(raw_sha256=target['raw_sha256'])]:
        check=mechanics.study(rows[:3]+[dict(rows[3],**patch)],target)
        assert check['comparison_cP'] is None and check['missing_levels']==1
    assert mechanics.study(rows,point(8))['status']=='outside'
    assert mechanics.study(rows+[dict(rows[0],reference_cp=3)],target)['status']=='conflict'
    assert mechanics.study(rows+[dict(rows[0],reference_cp=3,raw_sha256='X')],target)['status']=='related'
    assert mechanics.study(rows+[dict(point(3.1,4),session='new'),dict(point(2,4),session='r',raw_sha256='r')],target)['status']=='scatter'
    assert mechanics.study([point(i,k) for i,k in enumerate([1,3,4,90,95],1)],target)['status']=='error'


def test_campaign_exclusions_and_integrity(lab,monkeypatch):
    folder=storage.HOME/'record'
    folder.mkdir()
    (folder/'raw.csv').write_bytes(b'fixture')
    (folder/'metadata.json').write_bytes(b'{}')
    h=model.digest(b'fixture')
    row=dict(point(1),key='t',apparatus='rig',raw_sha256=h,metadata_sha256=model.digest({}))
    trial=dict(source='physical',folder=folder,experiment_id='1',accepted=True,
               analysis=dict(automated_quality_passed=True,
                             input_sha256={'raw.csv':h,'metadata.json':model.digest(b'{}')}))
    monkeypatch.setattr(storage,'get_trial',lambda k:trial)
    monkeypatch.setattr(storage,'get_experiment',lambda k:dict(id='1',kind='known',apparatus='rig',
                        density=1000,reference_cp=1,reference_source='fixture'))
    monkeypatch.setattr(archive,'archived',lambda r:r['damping'])
    def eligible():
        return list(archive.references([row],'A'))
    assert len(eligible())==1
    trial['accepted']=False
    assert not eligible()
    trial['accepted']=True
    (folder/'raw.csv').write_bytes(b'changed')
    assert not eligible()
    (folder/'raw.csv').write_bytes(b'fixture')
    with storage.connect() as db:
        db.execute("INSERT INTO cal_records VALUES('s','A','campaign','validation','physical','1','{}')")
    assert not eligible()
    with storage.connect() as db:
        db.execute("UPDATE cal_records SET role='training' WHERE id='s'")
    assert eligible()
    with storage.connect() as db:
        db.execute("INSERT INTO cal_records VALUES('r','A','trial','holdout','physical','t','{}')")
    assert not eligible()


def test_actions_exports_and_offline(lab,monkeypatch):
    monkeypatch.setenv('VIBRASENSE_OFFLINE','1')
    key=catalog.ingest(wave(),'demo.csv','unknown','measured-60g')[0]
    for question in ('What should I do next?','Compare standards'):
        query=dict(key=key,density=915,question=question)
        report=lab.post('/api/bench/result',json=query).json()
        assert {'Repeatability','Reference coverage','Next action'}<={c['title'] for c in report['cards']}
        assert report['tip'] and not report['unified']['validated']
        assert report['unified']['damping']['calibration_check']['comparison_cP'] is None
        assert lab.get('/api/bench/export/'+report['id']).json()['cards']==report['cards']
        ans=lab.post('/api/bench/assistant',json=dict(query,id=report['id'],consent=True)).json()
        assert ans['event']=='fallback' and 'Offline' in ans['message']
    assert lab.get('/api/bench/local-models').json()['models']==[]
    assert 'clearance' in service.guidance(dict(metrics=dict(clipped=1)),report['unified'])


def test_verified_installed_model(monkeypatch):
    monkeypatch.delenv('VIBRASENSE_OFFLINE',raising=False)
    monkeypatch.setattr(runtime,'available_mb',lambda:4096)
    tag=dict(name='local:test',digest='c'*64,size=123)
    calls=[]
    @asynccontextmanager
    async def stream(client,method,path,*,json=None):
        assert client.base=='http://127.0.0.1:11434'
        if path=='/api/tags':
            payload=dict(models=[tag,dict(tag,remote_host='untrusted'),dict(tag,name='other:cloud')])
        elif path=='/api/version':
            payload=dict(version='fixture')
        elif path=='/api/ps':
            payload=dict(models=[dict(tag,size_vram=123)])
        else:
            calls.append(json)
            payload=dict(done=True,eval_count=12,message=dict(content='{"result_id":"x","tools":["plan_repeats"]}'))
        yield httpx.Response(200,json=payload,request=httpx.Request(method,client.base+path))
    monkeypatch.setattr(runtime.InstalledClient,'stream',stream)
    info=asyncio.run(runtime.discover())
    assert len(info['models'])==1 and info['models'][0]['vram_bytes']==123
    review=SimpleNamespace(tools={'plan_repeats':{}},call=lambda n:dict(sources=[],facts=[]),rows=[],data={},
                           question='Plan',origin='',gate='WITHHOLD',flags=[])
    async def ask(h):
        return [e async for e in runtime.select_tools(review,'x','',selected=dict(name='local:test',digest=h))]
    assert asyncio.run(ask('b'*64))[-1]['event']=='fallback' and not calls
    assert asyncio.run(ask(tag['digest']))[-1]['event']=='selection'
    assert calls[0]['model']=='local:test' and not runtime._slot.locked()
