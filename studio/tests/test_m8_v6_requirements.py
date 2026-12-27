"""Software-only evidence checks. Trial records live entirely inside disposable profiles."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import server, storage, v6_requirements as gates
from app.m2 import registry
from engines.v6 import analysis
from m1_port import archived_release


def check(*, source='physical', accepted=True, sample=None, meta=None, features=None, mean=25., seconds=15.):
    return gates.assess(dict(dict(temp_start=24.5,temp_end=25.5,stretch_mm=12.),**(meta or {})),
                        dict(dict(kind='known',density=1100.,reference_cp=4.7,reference_source='test certificate'),
                             **(sample or {})),
                        dict(dict(orthogonal_ratio=.18,late_offset_normalized=-.07,max_field=12524),
                             **(features or {})),
                        mean,seconds,source=source,accepted=accepted)


@pytest.mark.parametrize('density,stroke,mu,time',[(700,5,.3,10.),(1500,45,10000,20.)])
def test_inclusive_limits_do_not_approve_a_calibration(density,stroke,mu,time):
    d=check(sample=dict(density=density,reference_cp=mu),meta=dict(stretch_mm=stroke),seconds=time)
    assert d['inverse_ready'] and d['reference_inputs_ready']
    assert not d['calibrated'] and not d['qualified']


@pytest.mark.parametrize('changes,diagnostic',[
    (dict(source='demo'),'synthetic'),(dict(source='synthetic_validation'),'synthetic'),
    (dict(source='RAW1'),'probe'),(dict(sample=dict(kind='air')),'dry control'),
    (dict(sample=dict(density=1501)),'density'),(dict(meta=dict(stretch_mm=4.99)),'stroke'),
    (dict(seconds=9.99),'10 observed'),(dict(features=dict(max_field=18000)),'18,000'),
    (dict(features=dict(fatal=['Field fault'])),'field fault'),
    (dict(meta=dict(temp_start=85)),'probe'),(dict(meta=dict(temp_end=-999)),'probe'),
    (dict(meta=dict(temp_end=None)),'probe'),(dict(mean=24.9),'does not match'),
    (dict(meta=dict(temp_end=25.6),mean=25.05),'more than 1'),
    (dict(meta=dict(temp_start=-1,temp_end=-1),mean=-1),'mean temperature')])
def test_missing_evidence_blocks_both_paths(changes,diagnostic):
    d=check(**changes)
    assert not d['inverse_ready'] and not d['reference_inputs_ready']
    assert diagnostic in ' '.join(d['inverse_blockers']).lower()


@pytest.mark.parametrize('changes',[
    dict(accepted=False),dict(sample=dict(kind='unknown')),dict(sample=dict(kind='blind')),
    dict(sample=dict(reference_cp=0)),dict(sample=dict(reference_cp=10001)),
    dict(sample=dict(reference_source='  ')),dict(features=dict(orthogonal_ratio=.181)),
    dict(features=dict(late_offset_normalized=-.071))])
def test_comparison_and_reference_readiness_are_distinct(changes):
    d=check(**changes)
    assert d['inverse_ready'] and not d['reference_inputs_ready']
    assert not d['inverse_blockers'] and d['additional_reference_blockers']


@pytest.fixture
def buffered(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()
    # Exercise physical-path code in isolation without connecting to an instrument.
    def save(**changes):
        meta,rows=archived_release()
        meta.update(changes)
        sample=storage.create_experiment(dict(name='Isolated V6 fixture',kind='known',density=1100,
            reference_cp=4.7,reference_source='Software test only',release_mm=12))
        saved=storage.save_trial(sample['id'],'physical',meta,rows,dict(fatal=[]),
                                 dict(temperature_c=25.,temperature_source='DS18B20 pair'),
                                 True,'Disposable fixture',meta['capture_id'])
        return storage.get_trial(saved['id'])
    monkeypatch.setattr(server,'JOBS',{})
    return TestClient(server.app),save


def test_preflight_is_read_only_and_dispatch_uses_verified_bytes(buffered,monkeypatch):
    client,save=buffered
    trial=save()
    path=Path(trial['folder'])
    original={p:p.read_bytes() for p in path.iterdir()}
    queued=[]
    monkeypatch.setattr(server.WORK,'submit',lambda *args:queued.append(args))
    response=client.get('/api/trials/'+trial['id']+'/v6-requirements')
    d=response.json()
    assert d['inverse_ready'] and d['reference_inputs_ready'] and d['archived_hashes_verified']
    assert d['observed_seconds']==pytest.approx(19.98)
    assert not queued and not server.JOBS
    assert client.post('/api/virtual-inverse',json=dict(trial_id=trial['id'])).status_code==200
    assert len(queued)==1
    _,_,meta,rows,checks=queued[0][-1]
    assert checks==d and (meta,rows)==archived_release()
    assert storage.get_trial(trial['id'])==trial
    assert {p:p.read_bytes() for p in path.iterdir()}==original

    # Run the queued worker and native preparation. The separate archive test
    # exercises the numerical search, which is deliberately skipped here.
    calls=[]
    def record_match(obs,rho,mm,profile,*,progress,apparatus,noise):
        calls.append((rho,mm,profile,apparatus))
        progress('Checking worker handoff')
        return None
    monkeypatch.setattr(analysis,'match',record_match)
    work,tid,job,inputs=queued[0]
    work(tid,job,inputs)
    assert server.JOBS[job]['status']=='done' and calls==[(1100,12,None,None)]
    payload=json.loads((path/'virtual_inverse.json').read_bytes())
    assert payload==server.JOBS[job]['result'] and payload['requirements']==d
    assert 'water_reference' not in payload and storage.get_trial(tid)==trial
    assert all(p.read_bytes()==blob for p,blob in original.items())


@pytest.mark.parametrize('fault',['missing_pair','raw.csv','metadata.json'])
def test_unverified_evidence_never_queues_or_writes_inverse(buffered,monkeypatch,fault):
    client,save=buffered
    trial=save(temp_end=-999) if fault=='missing_pair' else save()
    folder=Path(trial['folder'])
    if fault!='missing_pair':
        with (folder/fault).open('ab') as f:f.write(b' ')
    monkeypatch.setattr(server.WORK,'submit',lambda *_:pytest.fail('Queued an invalid inverse'))
    response=client.post('/api/virtual-inverse',json=dict(trial_id=trial['id']))
    assert response.status_code==400
    assert ('probe' if fault=='missing_pair' else 'checksum') in response.json()['detail']
    assert not server.JOBS and not (folder/'virtual_inverse.json').exists()


def test_m2_physical_path_checks_raw_pair_before_matching(monkeypatch):
    monkeypatch.setattr(analysis,'match',lambda *_:pytest.fail('V6 ran with missing evidence'))
    wave=SimpleNamespace(t=[0.,15.])
    ctx=SimpleNamespace(fluid=lambda:wave,rho=1100.,mm=12.,
        m=dict(kind='unknown',stretch_mm=12,temp_start=25,temp_end=-999),
        c=SimpleNamespace(origin='physical',temperature=25))
    with pytest.raises(ValueError,match='probe'):
        registry.v6(ctx)
    wave.t[-1]=14.99
    with pytest.raises(ValueError,match='15 observed'):
        registry.v6(ctx)
