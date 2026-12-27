"""Historical starts with software-only releases, archived bytes and direct solver checks."""
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app import historical_comparison as comparison, historical_initialization as initialization
from app import preprocessing_review as review, selection, server, storage
from app.m2 import capture
from app.m3 import repository
from test_m8_historical_comparison import experiment, make_pair
from test_m8_historical_evidence import buffered_trial, check_record
from test_m8_ruler import SENSOR, points, revision, sid
from test_m8_selection import run, signal


@pytest.fixture
def pair(sid,revision):
    old,new = make_pair(sid,revision)
    eid = experiment(new)
    return eid,new,old,comparison.compare(eid,new,old)['comparison_id']


def assert_ordinary(result,baseline):
    seed = result['initialization']
    assert seed['mode']=='ordinary' and seed['reason']
    assert seed['source_id']==result['current']['evidence']['source_id']
    assert seed['value']==seed['ordinary_hz']==baseline['initialization']['value']
    assert result['candidate']==baseline['candidate'] and result['window']==baseline['window']
    assert not result['qualified'] and not result['automatic_calibration']


def test_only_frequency_changes_in_solver(pair,monkeypatch):
    eid,new,old,reviewed = pair
    files = [Path(storage.get_trial(n)['folder'])/f for n in (old,new) for f in ('raw.csv','metadata.json')]
    before = [p.read_bytes() for p in files]
    with storage.connect() as db:
        state = list(db.iterdump())
    calls,loaded = [],[]
    solve,load = selection.least_squares,capture.load
    def trace(fun,x0,**kwargs):
        # Evaluate both objective functions at the same point, independent of either starting vector.
        calls.append((x0.copy(),kwargs,fun(np.array([.2,.3,0.,1.4,.5]))))
        return solve(fun,x0,**kwargs)
    def selected(name):
        loaded.append(name)
        return load(name)
    def unrelated(*args):
        pytest.fail('Full experiment analysis is outside the selected pair.')
    monkeypatch.setattr(selection,'least_squares',trace)
    monkeypatch.setattr(capture,'load',selected)
    monkeypatch.setattr(review,'_result',unrelated)
    monkeypatch.setattr(review,'_sample_context',unrelated)
    ordinary = initialization.fit(eid,new)
    assert loaded==[new] and ordinary['historical'] is None
    result = initialization.fit(*pair)
    assert loaded==[new,new,old] and len(calls)==2
    (x,opts,residual),(y,seeded_opts,seeded_residual) = calls
    assert opts==seeded_opts and np.array_equal(residual,seeded_residual)
    assert np.flatnonzero(x!=y).tolist()==[3]
    seed = result['initialization']
    assert seed['mode']=='historical' and seed['unit']=='Hz' and seed['source_id']==old
    assert x[3]==seed['ordinary_hz']==ordinary['initialization']['value']
    assert y[3]==seed['value']==result['historical']['observations']['frequency']['value']
    assert x[3]==pytest.approx(1/.72) and y[3]==pytest.approx(1/.74)
    assert opts['bounds'][0][3]==.8*x[3] and opts['bounds'][1][3]==1.2*x[3]
    assert result['comparison_id']==reviewed and result['conditions']['status']=='recorded conditions match'
    for side in ('current','historical'):
        check_record(result[side]['evidence'])
    assert result['window']['source_id']==new and result['window']['rows']==len(residual)==615
    assert result['candidate']['status']==ordinary['candidate']['status']=='selected'
    assert result['candidate']['frequency_hz']==pytest.approx(8.7/(2*np.pi),abs=.001)
    assert result['candidate']['frequency_hz']==pytest.approx(ordinary['candidate']['frequency_hz'])
    assert not result['qualified'] and not result['automatic_calibration']
    assert result['fit_id']==repository.identifier({k:v for k,v in result.items() if k!='fit_id'})
    with storage.connect() as db:
        assert list(db.iterdump())==state
    assert [p.read_bytes() for p in files]==before
    print('Software pair in Hz, ordinary / historical / fitted',x[3],y[3],result['candidate']['frequency_hz'],
          'selected rows',len(residual),'identical residuals and bounds')


@pytest.mark.parametrize('change',['unreviewed','same','wrong ID','missing','raw.csv','metadata.json','rejected','ruler'])
def test_fallback_to_current_only(pair,sid,change):
    eid,new,old,ident = pair
    if change=='unreviewed':
        ident = None
    elif change=='same':
        old = new
    elif change=='wrong ID':
        ident = '0'*64
    elif change=='missing':
        old = 'missing'
    elif change=='rejected':
        storage.set_trial_acceptance(old,False,'Software check')
    elif change=='ruler':
        points(sid,'validation',[-10])
    else:
        path = Path(storage.get_trial(old)['folder'])/change
        raw = path.read_bytes()
        altered = raw+b'\n' if change=='metadata.json' else raw.replace(b'0,0,280,',b'0,0,281,',1)
        assert raw!=altered
        path.write_bytes(altered)
    result = initialization.fit(eid,new,old,ident)
    assert_ordinary(result,initialization.fit(eid,new))
    assert result['comparison_id'] is None or result['comparison_id']!=ident


@pytest.mark.parametrize('source',['batch','sensor','demo',*capture.WATER,capture.EXAMPLE])
def test_incompatible_or_synthetic_evidence(sid,revision,source):
    old,new = make_pair(sid,revision,'Different' if source=='batch' else 'Simulated')
    if source=='sensor':
        old = buffered_trial(sid,2,sensor=dict(SENSOR,range_gauss=2))
    elif source=='demo':
        old = buffered_trial(sid,3,origin='demo',repair=True)
    elif source!='batch':
        old = source
    eid = experiment(new)
    d = comparison.compare(eid,new,old)
    result = initialization.fit(eid,new,old,d['comparison_id'])
    assert result['limits']==d['limits'] and result['conditions']==d['conditions']
    assert_ordinary(result,initialization.fit(eid,new))


@pytest.mark.parametrize('problem',['unsupported','disagreement'])
def test_matching_conditions_do_not_guarantee_a_seed(pair,problem,monkeypatch):
    eid,new,old,_ = pair
    load = comparison.load_recording
    def altered(name,*args):
        side,r,s = load(name,*args)
        if name==old:
            obs = side['observations']['frequency']
            if problem=='unsupported':
                obs.update(status='withheld',value=None,reason='Software test with unresolved turns.')
            else:
                obs['value'] = 1.6
        return side,r,s
    monkeypatch.setattr(comparison,'load_recording',altered)
    d = comparison.compare(eid,new,old)
    assert d['conditions']['status']=='recorded conditions match' and not d['limits']
    result = initialization.fit(eid,new,old,d['comparison_id'])
    assert_ordinary(result,initialization.fit(eid,new))
    assert ('support' if problem=='unsupported' else 'tolerance') in result['initialization']['reason']


def test_no_eligible_local_model_never_loads_history(pair,monkeypatch):
    r,s = run(signal(fall=True,rate=1.1))
    assert r['selection']['refinement']!='Damped sinusoid'
    def local(name,eid):
        assert name==pair[1] and eid==pair[0]
        return dict(evidence=dict(source_id=name)),r,s
    monkeypatch.setattr(comparison,'load_recording',local)
    monkeypatch.setattr(selection,'least_squares',lambda *a,**k:pytest.fail('No supported oscillation'))
    result = initialization.fit(*pair)
    assert result['initialization']['mode']=='withheld'
    assert result['candidate'] is None and result['window'] is None and result['historical'] is None


def test_local_validation_and_quick_decision_survive_historical_start(monkeypatch):
    r,s = run(signal())
    before = review._encoded(r)
    local = next(c['frequency_hz'] for c in r['selection']['candidates'] if c['status']=='selected')
    for invalid in (np.nan,np.inf,1.11*local):
        with pytest.raises(ValueError,match='local timing'):
            selection.refine(r,s,initial_frequency_hz=invalid)
    solve = selection.least_squares
    def displaced(*args,**kwargs):
        fit = solve(*args,**kwargs)
        # Inside the historical tolerance but outside the independent local validation interval.
        fit.x[-2] = local*1.12
        return fit
    monkeypatch.setattr(selection,'least_squares',displaced)
    d = selection.refine(r,s,initial_frequency_hz=local*1.05)
    assert d['candidates'][-1]['status']=='rejected' and 'quick timing' in d['reason']
    assert d['selected']==d['quick_method'] and not d['qualified'] and before==review._encoded(r)


def test_read_only_api_binds_fit_and_refuses_damaged_target(pair):
    eid,new,old,ident = pair
    path = '/api/experiments/'+eid+'/history-fit'
    params = dict(trial=new,historical=old,comparison_id=ident)
    client = TestClient(server.app)
    result = client.get(path,params=dict(params,initial_frequency_hz=9)).json()
    assert result['initialization']['value']==pytest.approx(1/.74)
    download = dict(params,download=result['fit_id'])
    response = client.get(path,params=download)
    assert response.json()==result and 'attachment' in response.headers['content-disposition']
    assert client.post(path,params=params).status_code==405
    assert client.get(path,params=dict(params,trial=old)).status_code==400
    storage.set_trial_acceptance(old,False,'Software change')
    assert client.get(path,params=download).status_code==400
    assert client.get(path,params=params).json()['initialization']['mode']=='ordinary'
    source = Path(storage.get_trial(new)['folder'])/'metadata.json'
    source.write_bytes(source.read_bytes()+b'\n')
    assert client.get(path,params=params).status_code==400
