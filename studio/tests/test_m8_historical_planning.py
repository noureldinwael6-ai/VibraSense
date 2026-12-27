"""Historical calibration planning on disposable software recordings only."""
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app import acquisition, historical_comparison as comparison, historical_planning as planning
from app import selection, server, storage
from app.m2 import capture
from app.m3 import models, repository, service
from test_m8_fluid_consistency import save_standard
from test_m8_geometry import measured
from test_m8_historical_comparison import experiment, make_pair
from test_m8_historical_evidence import buffered_trial, check_record
from test_m8_historical_initialization import pair
from test_m8_rheology import save_rate_fixture
from test_m8_ruler import HOLD, SENSOR, TRAIN, capture as samples, points, revision, sample, sid


def direct(sid,number,role='training',rate=8.7):
    exp = sample(sid,method='direct',kind='known',density_uncertainty=2,
                 reference_cp=10.,reference_source='Software control')
    acquisition.bind_condition(exp,'physical','5.1',SENSOR)
    meta,rows = samples()
    meta['capture_id'] = number
    t = np.arange(len(rows)-80)*.01
    for i,z in enumerate(14*np.exp(-.65*t)*np.cos(rate*t),80):
        rows[i] = (i,10000*i,round(20*z),round(-2*z),round(3*z),5,1)
    f,analysis,ok,reason = acquisition.analyze(exp,meta,rows,'physical')
    assert ok,reason
    name = storage.save_trial(exp['id'],'physical',meta,rows,f,analysis,ok,reason,number)['id']
    spec = dict(experiment=exp['id'],setup=sid,role=role,batch='Simulated',fluid=exp['fluid'],
                source=exp['reference_source'],reference_T=25.,u_cp=.1)
    assert models.register_run(spec)['eligible']==1
    return name


def review(new,old):
    eid = experiment(new)
    pair = comparison.compare(eid,new,old)
    result = planning.plan(eid,new,old,pair['comparison_id'])
    assert result['comparison']==pair
    assert result['plan_id']==repository.identifier({k:v for k,v in result.items() if k!='plan_id'})
    assert not result['qualified'] and not result['automatic_calibration']
    return result


def test_signed_positions_only_in_shared_travel_without_writes(pair,revision,monkeypatch):
    _,new,old,_ = pair
    files = [Path(storage.get_trial(n)['folder'])/f for n in (new,old) for f in ('raw.csv','metadata.json')]
    before = [f.read_bytes() for f in files]
    with storage.connect() as db:
        state = list(db.iterdump())
    calls = []
    load = capture.load
    def selected(name):
        calls.append(name)
        return load(name)
    def forbidden(*args,**kwargs):
        pytest.fail('Planning cannot register, seed, fit, acquire or approve.')
    with monkeypatch.context() as m:
        m.setattr(capture,'load',selected)
        for obj,name in [(service,'overview'),(service,'approve'),(service,'build'),(models,'register_run'),
                         (selection,'least_squares'),(acquisition,'analyze')]:
            m.setattr(obj,name,forbidden)
        result = planning.plan(*pair)
    assert calls==[new,old] and result['status']=='advisory'
    coverage = result['coverage']
    assert coverage['distinct_campaigns']==2 and coverage['distinct_batches']==coverage['distinct_fluids']==1
    assert [c['source_id'] for c in coverage['campaigns']]==[new,old]
    assert all(c['role']=='diagnostic' and c['target']==5 for c in coverage['campaigns'])
    assert 'diagnostic' in ' '.join(result['steps']) and 'empirical' not in coverage
    r = result['ruler']
    check_record(r['proof'])
    assert r['revision']==revision['id'] and r['training_mm']==TRAIN
    assert sorted(p['z'] for p in r['independent_checks'])==HOLD
    u = r['proof']['uncertainty_mm']
    windows = [r['selected_mm'],r['historical_mm'],r['proof']['applicable_mm']]
    assert r['planning_mm']==pytest.approx([max(w[0] for w in windows)+u,min(w[1] for w in windows)-u])
    assert [p['z_mm'] for p in r['validation_candidates']]==[6.9,-5.4]
    for p in r['validation_candidates']:
        a,b = p['gap_mm']
        assert r['planning_mm'][0]<=a<p['z_mm']<b<=r['planning_mm'][1]
        assert all(abs(p['z_mm']-z)>=r['clearance_mm'] for z in TRAIN+HOLD)
    reverse = review(old,new)
    assert reverse['plan_id']!=result['plan_id'] and reverse['ruler']['selected_mm']==r['historical_mm']
    assert reverse['ruler']['validation_candidates']==r['validation_candidates']
    with storage.connect() as db:
        assert list(db.iterdump())==state
    assert [f.read_bytes() for f in files]==before
    print('Software signed travel, shared interval and independent targets (mm)',r['planning_mm'],r['validation_candidates'])


def test_gap_clearance_rounding_duplicates_and_limit():
    assert planning._positions(.01,.04,[-5,5],.1)==(.5,[])
    assert planning._positions(-.3,.5,[0],.1)==(.5,[])
    assert planning._positions(0,3,[0,3],1)==(2,[])
    _,choices = planning._positions(-4,4,[-2,-2,0,2],.1)
    assert [p['z_mm'] for p in choices]==[-3,-1,1]


@pytest.mark.parametrize('role,count',[('training',1),('diagnostic',0)])
def test_direct_roles_keep_identical_batch_separate_without_positions(sid,role,count):
    new = direct(sid,45,role,8.55)
    old = direct(sid,46,'holdout')
    result = review(new,old)
    c = result['coverage']
    assert result['status']=='advisory' and result['ruler'] is None
    assert [x['role'] for x in c['campaigns']]==[role,'holdout']
    assert all('reference_cp' not in x and x['has_vector'] for x in c['campaigns'])
    assert c['empirical']==dict(training_fluids_in_pair=count,minimum_training_fluids=4,
                                minimum_outside_pair=4-count,minimum_viscosity_levels=3)
    steps = ' '.join(result['steps'])
    assert 'no signed position' in steps and 'four training positions' in steps
    assert ('share a batch' in steps)==(role=='training')
    print('Software direct pair',role,'and holdout',c['empirical'])


def test_unregistered_history_leaves_the_batch_unknown(sid,revision):
    new = save_standard(sid,revision)
    old = save_rate_fixture(sid,revision)
    result = review(new,old)
    assert result['comparison']['conditions']['unknown_fields']==['batch']
    assert result['status']=='withheld' and result['limits']
    assert result['coverage'] is None and result['ruler'] is None


@pytest.mark.parametrize('case',['batch','geometry','sensor','reconstructed','synthetic',
                                 *capture.WATER,capture.EXAMPLE])
def test_incompatible_or_incomplete_sources_cannot_supply_a_plan(sid,revision,case):
    old,new = make_pair(sid,revision,'Different' if case=='batch' else 'Simulated')
    if case=='geometry':
        old = direct(measured(odr='200',sensor_mm=6)['id'],56)
    elif case=='sensor':
        old = buffered_trial(sid,17,sensor=dict(SENSOR,range_gauss=2))
    elif case in ('reconstructed','synthetic'):
        old = buffered_trial(sid,17,origin='demo' if case=='synthetic' else 'physical',repair=True)
    elif case!='batch':
        old = case
    result = review(new,old)
    assert result['status']=='withheld' and result['limits'] and result['steps']
    assert result['coverage'] is None and result['ruler'] is None
    if case in ('geometry','sensor','batch'):
        assert ('range_gauss' if case=='sensor' else case) in result['comparison']['conditions']['changes']
    if case in capture.ARCHIVE_SHA256:
        assert repository.digest(capture.archive_path(case).read_bytes())==capture.ARCHIVE_SHA256[case]


@pytest.mark.parametrize('change',['missing','raw','acceptance','ruler','campaign_copy','version'])
def test_download_rechecks_pair_receipts_and_planning_version(pair,sid,monkeypatch,change):
    eid,new,old,ident = pair
    path = '/api/experiments/'+eid+'/history-calibration-plan'
    params = dict(trial=new,historical=old,comparison_id=ident)
    client = TestClient(server.app)
    result = client.get(path,params=params).json()
    download = dict(params,download=result['plan_id'])
    if change=='missing':
        f = Path(storage.get_trial(old)['folder'])/'metadata.json'
        f.rename(f.with_suffix('.missing'))
    elif change=='raw':
        f = Path(storage.get_trial(new)['folder'])/'raw.csv'
        f.write_bytes(f.read_bytes()+b'\n')
    elif change=='acceptance':
        storage.set_trial_acceptance(old,False,'Software review')
    elif change=='ruler':
        points(sid,'validation',[-10])
    elif change=='campaign_copy':
        sha = result['comparison']['historical']['evidence']['sha256']
        with storage.connect() as db:
            assert db.execute('UPDATE cal_files SET raw=? WHERE hash=?',(b'changed',sha)).rowcount==1
    else:
        monkeypatch.setattr(planning,'VERSION','changed')
    assert client.get(path,params=download).status_code==400
    if change!='version':
        assert client.get(path,params=params).status_code==400


def test_get_only_requires_exact_reviewed_pair(pair):
    eid,new,old,ident = pair
    path = '/api/experiments/'+eid+'/history-calibration-plan'
    params = dict(trial=new,historical=old,comparison_id=ident)
    client = TestClient(server.app)
    result = review(new,old)
    response = client.get(path,params=dict(params,download=result['plan_id']))
    assert response.json()==result and 'attachment' in response.headers['content-disposition']
    assert client.post(path,params=params).status_code==405
    assert client.get(path,params=dict(trial=new,historical=old)).status_code==422
    for change in [dict(comparison_id='wrong'),dict(trial=old),dict(historical=new),dict(historical='missing')]:
        assert client.get(path,params=dict(params,**change)).status_code==400
    assert client.get(path.replace(eid,experiment(old)),params=params).status_code==400
