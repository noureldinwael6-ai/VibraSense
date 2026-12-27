"""Guided library and motion calculations, without a serial connection."""
import json
from pathlib import Path

import pytest

from app import storage
from app.bench import model, project, service
from app.bench.unified import archive, mechanics
from test_bench import lab
from test_fluid_match import recording
from test_learning import point


def test_automatic_local_review(lab,tmp_path,monkeypatch):
    root=tmp_path/'evidence'
    bank=root/'Data and sheets'
    bank.mkdir(parents=True)
    archive_bytes=recording()
    for label in ('original','duplicate'):
        (bank/(label+'_experiment.zip')).write_bytes(archive_bytes)
    (bank/'invalid_experiment.zip').write_bytes(b'bad')
    (bank/'unverified.vscal.json').write_text('{}')
    monkeypatch.setattr(project,'root',lambda:root)
    def index():
        return lab.post('/api/bench/action',json={'action':'guided_index'}).json()
    overview=index()
    assert overview['records']==2 and len(overview['sessions'])==1
    assert set(overview['skipped'])=={'invalid_experiment.zip','unverified.vscal.json'}
    assert index()==overview and storage.list_experiments()==[]
    key=overview['sessions'][0]['key']
    original=lab.get('/api/bench/experiment/'+key)
    assert original.status_code==200 and original.content==archive_bytes
    out=service.report(dict(key=key,question='How does motion predict viscosity?'))
    u=out['unified']
    assert out['cards'][0]['title']=='Motion and viscosity'
    assert not u['validated'] and u['dynamic_cP']==pytest.approx(.95666887,rel=1e-5)
    assert u['interpretation']['half_life_s']==pytest.approx(3.08351,rel=1e-4)
    assert u['interpretation']['water_check']['comparison_cP']==pytest.approx(.97595,rel=1e-4)
    assert u['interpretation']['physics_cP']==pytest.approx(.93549,rel=1e-4)
    assert 'water_check' not in service.report(dict(key=overview['sessions'][0]['keys'][0]))['unified']['interpretation']
    with storage.connect() as db:
        db.execute("UPDATE bench_files SET data=?",(b'changed',))
    assert lab.get('/api/bench/experiment/'+key).status_code==400


def test_screened_references_stay_exploratory(lab,monkeypatch):
    trials={}
    experiments={}
    rows=[]
    for i in (1,2,3,4):
        folder=Path(storage.HOME)/str(i)
        folder.mkdir()
        raw=str(i).encode()
        wire=dict(stop_reason='POST_MARK',end_reason='USER',settings=dict(configuration_matches=True))
        meta=dict(reason='RAW_HOLD_DONE',raw_recording=wire)
        original=json.dumps(meta).encode()
        (folder/'raw.csv').write_bytes(raw)
        (folder/'metadata.json').write_bytes(original)
        key='trial-'+str(i)
        row=dict(point(i),key=key,raw_sha256=model.digest(raw),metadata_sha256=model.digest(meta),
                 eligible=True,apparatus='rig',protocol='VS5-RAW1-HOLD',cue_s=1.5,release_s=2,
                 metrics=dict(rows=2100,fresh=2100,clipped=0,frame_gaps=0))
        rows.append(row)
        trials[key]=dict(accepted=False,experiment_id=row['session'],source='physical',folder=folder,
            analysis=dict(input_sha256={'metadata.json':model.digest(original),'raw.csv':model.digest(raw)},
                          motion=dict(pc_hold=True,usable=True,release_s=2)))
        experiments[row['session']]=dict(id=row['session'],kind='known',reference_source='fixture',
                                        density=1000,reference_cp=i*i,apparatus='rig')
    monkeypatch.setattr(storage,'get_trial',trials.__getitem__)
    monkeypatch.setattr(storage,'get_experiment',experiments.__getitem__)
    monkeypatch.setattr(archive,'archived',lambda r:r['damping'])
    assert not list(archive.references(rows,'A'))
    sources=list(archive.references(rows,'A',research=True))
    assert len(sources)==4 and all(r['research_only'] for r in sources)
    target=dict(point(2.5),protocol='VS5-RAW1-HOLD',role='unknown')
    curve=mechanics.study(sources,target)
    assert curve['comparison_cP']==pytest.approx(6.25) and not curve['validated']
    assert mechanics.study(sources,dict(target,stroke_mm=25))['levels']==0
    assert mechanics.study(sources,dict(target,session='1'))['levels']==3
    rows[0]['flags']=['BEFORE_CUE']
    rows[1]['metrics']['fresh']=2000
    rows[2]['eligible']=False
    (folder/'raw.csv').write_bytes(b'damaged')
    assert not list(archive.references(rows,'A',research=True))
    assert not any(t['accepted'] for t in trials.values())
