"""Offline History comparison. Physical-path fixtures contain software samples only."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import historical_comparison as comparison, preprocessing_review as review, server, storage
from app.m2 import capture
from app.m3 import repository
from test_m8_fluid_consistency import save_standard
from test_m8_historical_evidence import buffered_trial, check_record
from test_m8_rheology import registration, save_rate_fixture, models
from test_m8_ruler import SENSOR, points, revision, sid


def make_pair(sid,revision,batch='Simulated'):
    previous = save_standard(sid,revision)
    current = save_rate_fixture(sid,revision)
    assert models.register_run(dict(registration(sid,current,None),batch=batch))['eligible']==1
    return previous,current


def experiment(name):
    return storage.get_trial(name)['experiment_id']


def compare(current,previous):
    return comparison.compare(experiment(current),current,previous)


def check_withheld(d):
    assert d['status']=='withheld' and d['limits']
    assert not d['qualified'] and not d['automatic_calibration']
    assert all(r['difference'] is None and r['reason'] for r in d['rows'])


def test_supported_observations_and_read_only_export(sid,revision,monkeypatch):
    old,new = make_pair(sid,revision)
    expected = review.buffered(new)[0]['recovery']['results']
    base = '/api/experiments/'+experiment(new)
    client = TestClient(server.app)
    files = [Path(storage.get_trial(n)['folder'])/f for n in (old,new) for f in ('raw.csv','metadata.json')]
    before = [p.read_bytes() for p in files]
    with storage.connect() as db:
        state = list(db.iterdump())
    calls = []
    load = capture.load
    def selected(name):
        calls.append(name)
        return load(name)
    def unrelated(*args):
        pytest.fail('The comparison must not request an experiment report or full model analysis.')
    monkeypatch.setattr(capture,'load',selected)
    monkeypatch.setattr(review,'_sample_context',unrelated)
    monkeypatch.setattr(review,'_result',unrelated)
    choice = client.get(base+'/history-trials').json()
    assert [r['id'] for r in choice['trials']]==[new] and not calls
    path = base+'/history-comparison'
    params = dict(trial=new,historical=old)
    d = client.get(path,params=params).json()
    assert calls==[new,old]
    assert d['status']=='diagnostic' and d['limits']==[] and not d['qualified'] and not d['automatic_calibration']
    assert d['conditions']['status']=='recorded conditions match'
    assert d['comparison_id']==repository.identifier({k:v for k,v in d.items() if k!='comparison_id'})
    for side,name in [(d['current'],new),(d['historical'],old)]:
        check_record(side['evidence'])
        assert side['evidence']['source_id']==name
        assert side['experiment']['id']==experiment(name)
        assert side['ruler_revision']==revision['id'] and side['sections'][0]['relative_to_release']=='after'
        assert set(side['observations'])==set(comparison.OBSERVATIONS)
    rows = {r['key']:r for r in d['rows']}
    assert rows['period']['difference']==pytest.approx(-.02)
    for key,r in rows.items():
        x,y = (d[side]['observations'][key] for side in ('current','historical'))
        assert x==expected[key] and x['unit']==y['unit']==r['unit']
        if key=='magnetic_drop_time':
            assert x['status']=='withheld' and r['difference'] is None
        else:
            assert r['difference']==pytest.approx(x['value']-y['value'])
    lo,hi = rows['displacement']['sensitivity_mm']
    assert hi-lo==pytest.approx(8*expected['displacement']['uncertainty_mm'])
    response = client.get(path,params=dict(params,download=d['comparison_id']))
    assert 'attachment' in response.headers['content-disposition'] and response.json()==d
    assert calls==[new,old,new,old]
    assert client.post(path,params=params).status_code==405
    with storage.connect() as db:
        assert list(db.iterdump())==state
    assert [p.read_bytes() for p in files]==before
    print('Software pair, selected minus historical',[(k,r['difference'],r['unit']) for k,r in rows.items()])


@pytest.mark.parametrize('archive',[*capture.WATER,capture.EXAMPLE])
def test_builtin_remains_distinct(sid,archive):
    new = buffered_trial(sid,72)
    d = compare(new,archive)
    check_withheld(d)
    e = d['historical']['evidence']
    check_record(e)
    assert e['sha256']==capture.ARCHIVE_SHA256[archive] and e['source_id']==archive
    if archive==capture.EXAMPLE:
        assert e['classification']=='synthetic'
    else:
        assert e['classification']=='physically measured'
        assert e['conditions']['batch']==('water batch 2' if archive=='water_batch2_last' else 'water batch 1')
        assert {'stretch_mm','temperature_C'}<=set(d['conditions']['unknown_fields'])
        assert e['context_report']['classification']=='reported but unverified'
        obs = d['historical']['observations']
        assert obs['displacement']['value'] is None
        if archive=='water_batch2_last':
            assert obs['frequency']['value']==pytest.approx(1/.73)


def test_different_registered_batches_block_even_valid_signals(sid,revision):
    old,new = make_pair(sid,revision,'Other')
    d = compare(new,old)
    check_withheld(d)
    assert d['conditions']['changes']==dict(batch=dict(current='Other',historical='Simulated'))
    assert all(d[k]['observations']['period']['value'] for k in ('current','historical'))


@pytest.mark.parametrize('field,options',[
    ('geometry',{}),('stretch_mm',dict(stretch=15)),('temperature_C',dict(temperature=26)),
    ('sensor_config.configuration_matches',dict(sensor=dict(SENSOR,configuration_matches=False))),
    ('range_gauss',dict(sensor=dict(SENSOR,range_gauss=2)))])
def test_changed_conditions(sid,field,options):
    from test_m8_geometry import measured
    other = measured(odr='200',sensor_mm=6)['id'] if field=='geometry' else sid
    d = compare(buffered_trial(sid,1),buffered_trial(other,2,**options))
    check_withheld(d)
    assert field in d['conditions']['changes'] and 'batch' in d['conditions']['unknown_fields']


def test_unregistered_batch_never_matches(sid,revision):
    old,new = save_standard(sid,revision,register=False),save_rate_fixture(sid,revision)
    d = compare(new,old)
    check_withheld(d)
    assert d['conditions']['status']=='unknown' and d['conditions']['unknown_fields']==['batch']


def test_same_trace_and_repaired_demo_are_not_independent_evidence(sid):
    new = buffered_trial(sid,1)
    same = compare(new,buffered_trial(sid,2))
    check_withheld(same)
    assert any('Identical source bytes' in text for text in same['limits'])
    d = compare(new,buffered_trial(sid,3,origin='demo',repair=True))
    check_withheld(d)
    e = d['historical']['evidence']
    check_record(e)
    assert e['classification']=='synthetic' and e['derived']['classification']=='reconstructed'
    assert e['derived']['rows']==[170] and d['historical']['reconstructed']==1


def test_no_legacy_promotion(sid,revision):
    old,new = make_pair(sid,revision)
    analysis = storage.get_trial(old)['analysis']
    del analysis['input_sha256']
    with storage.connect() as db:
        db.execute('UPDATE trials SET analysis=? WHERE id=?',(json.dumps(analysis),old))
    d = compare(new,old)
    check_withheld(d)
    assert d['historical']['evidence']['classification']=='reported but unverified'
    assert 'historical input checksum unavailable' in d['conditions']['limits']


@pytest.mark.parametrize('change',['acceptance','ruler'])
def test_recheck_before_download(sid,revision,change):
    old,new = make_pair(sid,revision)
    client = TestClient(server.app)
    path = '/api/experiments/'+experiment(new)+'/history-comparison'
    params = dict(trial=new,historical=old)
    result = client.get(path,params=params).json()
    assert result['status']=='diagnostic'
    if change=='acceptance':
        storage.set_trial_acceptance(old,False,'Software review')
    else:
        points(sid,'validation',[-10])
    stale = client.get(path,params=dict(params,download=result['comparison_id']))
    assert stale.status_code==400 and 'changed' in stale.json()['detail']
    check_withheld(client.get(path,params=params).json())


@pytest.mark.parametrize('filename,missing',[('raw.csv',False),('metadata.json',False),
                                              ('raw.csv',True),('metadata.json',True)])
def test_missing_or_changed_inputs(sid,filename,missing):
    old,new = buffered_trial(sid,1),buffered_trial(sid,2)
    f = Path(storage.get_trial(old)['folder'])/filename
    if missing:
        f.rename(f.with_suffix('.missing'))
    else:
        raw = f.read_bytes()
        changed = raw.replace(b'0,0,280,',b'0,0,281,',1) if filename=='raw.csv' else raw+b'\n'
        assert changed!=raw
        f.write_bytes(changed)
    path = '/api/experiments/'+experiment(new)+'/history-comparison'
    response = TestClient(server.app).get(path,params=dict(trial=new,historical=old))
    assert response.status_code==400
    assert missing or 'checksum' in response.json()['detail']


def test_invalid_selections(sid):
    a,b = buffered_trial(sid,1),buffered_trial(sid,2)
    path = '/api/experiments/'+experiment(a)+'/history-comparison'
    client = TestClient(server.app)
    for current,old in [(a,a),(b,a),(capture.EXAMPLE,a),(a,'missing')]:
        assert client.get(path,params=dict(trial=current,historical=old)).status_code==400
    assert client.get(path,params=dict(trial=a)).status_code==422
