"""Historical magnetic frequency plausibility on disposable software traces and pinned archives."""
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app import acquisition, historical_comparison as comparison, historical_initialization as initialization
from app import historical_plausibility as plausibility, selection, server, storage, turn_timing
from app.m2 import capture
from app.m3 import repository
from test_m8_fluid_consistency import register_standard, save_standard
from test_m8_historical_comparison import experiment, make_pair
from test_m8_historical_evidence import buffered_trial, check_record
from test_m8_historical_initialization import pair
from test_m8_rheology import save_rate_fixture
from test_m8_ruler import SENSOR, capture as samples, sample, sid, revision, points


def other_standard(sid,revision,omega):
    """Synthetic oscillation on the same disposable rig, before any hashes are recorded."""
    exp = sample(sid,ruler_revision=revision['id'],kind='known',density_uncertainty=2,
                 reference_cp=10.,reference_source='Software control')
    acquisition.bind_condition(exp,'physical','5.1',SENSOR)
    meta,rows = samples()
    meta['capture_id'] = round(omega*100)
    t = np.arange(len(rows)-80)*.01
    for i,z in enumerate(14*np.exp(-.65*t)*np.cos(omega*t),80):
        rows[i] = (i,10000*i,round(20*z),round(-2*z),round(3*z),5,1)
    f,analysis,ok,reason = acquisition.analyze(exp,meta,rows,'physical')
    assert ok,reason
    name = storage.save_trial(exp['id'],'physical',meta,rows,f,analysis,ok,reason,meta['capture_id'])['id']
    assert register_standard(sid,exp)['eligible']==1
    return name


def check(new,old):
    eid = experiment(new)
    reviewed = comparison.compare(eid,new,old)
    result = plausibility.check(eid,new,old,reviewed['comparison_id'])
    assert result['comparison']==reviewed
    return result


def withheld(result):
    assert result['status']=='withheld' and result['limits']
    assert result['common_hz'] is None and result['method_overlap_hz'] is None
    assert not result['qualified'] and not result['automatic_calibration']


def test_checked_pair_binds_timing_without_fit_or_writes(pair,monkeypatch):
    eid,new,old,ident = pair
    files = [Path(storage.get_trial(n)['folder'])/f for n in (old,new) for f in ('raw.csv','metadata.json')]
    before = [p.read_bytes() for p in files]
    with storage.connect() as db:
        state = list(db.iterdump())
    seed = initialization.fit(*pair)
    assert seed['initialization']['mode']=='historical'
    calls = []
    load = capture.load
    def selected(name):
        calls.append(name)
        return load(name)
    def forbidden(*args,**kwargs):
        pytest.fail('Fit results and historical seeds are outside this check.')
    with monkeypatch.context() as m:
        m.setattr(capture,'load',selected)
        m.setattr(selection,'refine',forbidden)
        m.setattr(selection,'least_squares',forbidden)
        m.setattr(initialization,'fit',forbidden)
        result = plausibility.check(*pair)
    assert calls==[new,old]
    assert result['comparison']['comparison_id']==ident
    assert result['check_id']==repository.identifier({k:v for k,v in result.items() if k!='check_id'})
    assert result['status']=='overlap' and result['unit']=='Hz' and not result['limits']
    assert not result['qualified'] and not result['automatic_calibration']
    assert result['common_hz']==pytest.approx([1/.75,1/.71])
    for key,side,name in [('selected','current',new),('historical','historical',old)]:
        e = result['comparison'][side]['evidence']
        check_record(e)
        assert e['source_id']==name
        info = result['support'][key]
        run = info['run']
        assert run['stage']=='post_release' and run['status']=='consistent'
        assert info['excluded'] and info['excluded'][0]['start']==run['stop']-1
        # Independently reconstruct both timing ranges from the fixture's 10 ms sampling clock.
        times = np.asarray(run['turn_ticks_us'])
        periods = (times[2:]-times[:-2])*1e-6
        assert run['peaks']['sensitivity_hz']==pytest.approx([1/(max(periods)+.02),1/(min(periods)-.02)])
        start,end = np.asarray([event['support_rows'] for event in run['crossings']]).T
        assert run['zero']['sensitivity_hz']==pytest.approx([100/max(end[2:]-start[:-2]),100/min(start[2:]-end[:-2])])
    assert initialization.fit(*pair)==seed and result==plausibility.check(*pair)
    assert [p.read_bytes() for p in files]==before
    with storage.connect() as db:
        assert list(db.iterdump())==state
    print('Software pair, shared timing sensitivity in Hz',result['common_hz'],'no fitting or writes')


@pytest.mark.parametrize('omega,status',[(11.3,'separated'),(9.55,'inconclusive')])
def test_real_recovery_on_different_software_rhythms(sid,revision,omega,status):
    new = make_pair(sid,revision)[1]
    old = other_standard(sid,revision,omega)
    result = check(new,old)
    assert result['status']==status and result['common_hz'] is None and not result['qualified']
    shared = result['method_overlap_hz']
    assert shared['peaks'] is None and bool(shared['zero'])==(status=='inconclusive')
    assert all(storage.get_trial(n)['accepted'] for n in (new,old))
    reverse = check(old,new)
    assert reverse['status']==status and reverse['method_overlap_hz']==shared
    print('Software pair',omega,'rad/s historical input',status,shared)


def test_closed_ranges_and_partial_agreement():
    assert plausibility._overlap([[1.,2.],[2.,3.]])==[2.,2.]
    assert plausibility._overlap([[1.,2.],[2.000001,3.]]) is None
    assert plausibility._overlap([[1.,4.],[2.,3.],[2.5,5.]])==[2.5,3.]


@pytest.mark.parametrize('source',['batch','unknown','sensor','synthetic','duplicate',*capture.WATER,capture.EXAMPLE])
def test_no_screen_on_incompatible_or_incomplete_pair(sid,revision,monkeypatch,source):
    if source=='unknown':
        old,new = save_standard(sid,revision,register=False),save_rate_fixture(sid,revision)
    else:
        old,new = make_pair(sid,revision,'Different' if source=='batch' else 'Simulated')
        if source=='sensor':
            old = buffered_trial(sid,4,sensor=dict(SENSOR,range_gauss=2))
        elif source=='synthetic':
            old = buffered_trial(sid,5,origin='demo',repair=True)
        elif source=='duplicate':
            new = buffered_trial(sid,6)
        elif source!='batch':
            old = source
    monkeypatch.setattr(turn_timing,'compare',lambda *args:pytest.fail('Ineligible pair'))
    result = check(new,old)
    withheld(result)
    assert not result['support']
    context = result['comparison']['conditions']
    if source=='sensor':
        assert 'range_gauss' in context['changes']
    if source=='batch':
        assert 'batch' in context['changes']
    if source=='unknown':
        assert 'batch' in context['unknown_fields']
    if source=='duplicate':
        assert any('Identical source bytes' in limit for limit in result['limits'])


@pytest.mark.parametrize('problem',['unresolved','conflicting','multiple','outside'])
def test_do_not_replace_missing_or_conflicting_evidence(pair,monkeypatch,problem):
    _,new,old,_ = pair
    load,timing = comparison.load_recording,turn_timing.compare
    def unavailable(name,*args):
        side,r,s = load(name,*args)
        if name==old:
            side['observations']['frequency'].update(status='withheld',value=None,reason='Too few turns.')
        return side,r,s
    def unsupported(r,s,source):
        data = timing(r,s,source)
        if source['source_id']==old:
            if problem=='conflicting':
                data.update(status='conflict',reason='Crossings contradict peak timing.')
            elif problem=='multiple':
                data['runs'].append(data['runs'][0])
            elif problem=='outside':
                data['runs'][0]['zero']['sensitivity_hz']=[3.,4.]
        return data
    if problem=='unresolved':
        monkeypatch.setattr(comparison,'load_recording',unavailable)
    monkeypatch.setattr(turn_timing,'compare',unsupported)
    result = check(new,old)
    withheld(result)
    assert result['comparison']['conditions']['status']=='recorded conditions match'
    assert any('Historical' in reason for reason in result['limits'])


@pytest.mark.parametrize('change',['missing','metadata','raw','acceptance','ruler','timing version'])
def test_check_and_export_recheck_sources(pair,sid,change,monkeypatch):
    eid,new,old,ident = pair
    client = TestClient(server.app)
    path = '/api/experiments/'+eid+'/history-plausibility'
    params = dict(trial=new,historical=old,comparison_id=ident)
    result = client.get(path,params=params).json()
    download = dict(params,download=result['check_id'])
    if change=='missing':
        f = Path(storage.get_trial(old)['folder'])/'raw.csv'
        f.rename(f.with_suffix('.missing'))
    elif change=='metadata':
        f = Path(storage.get_trial(old)['folder'])/'metadata.json'
        f.write_bytes(f.read_bytes()+b'\n')
    elif change=='raw':
        f = Path(storage.get_trial(new)['folder'])/'raw.csv'
        raw = f.read_bytes()
        f.write_bytes(raw.replace(b'0,0,280,',b'0,0,281,',1))
        assert f.read_bytes()!=raw
    elif change=='ruler':
        points(sid,'validation',[-10])
    elif change=='acceptance':
        storage.set_trial_acceptance(old,False,'Software check')
    else:
        monkeypatch.setattr(turn_timing,'VERSION','changed')
    assert client.get(path,params=download).status_code==400
    if change=='timing version':
        assert client.get(path,params=params).json()['check_id']!=result['check_id']
    else:
        assert client.get(path,params=params).status_code==400


def test_read_only_route_and_review_identity(pair):
    eid,new,old,ident = pair
    client = TestClient(server.app)
    path = '/api/experiments/'+eid+'/history-plausibility'
    params = dict(trial=new,historical=old,comparison_id=ident)
    result = client.get(path,params=params).json()
    response = client.get(path,params=dict(params,download=result['check_id']))
    assert response.json()==result and 'attachment' in response.headers['content-disposition']
    assert client.post(path,params=params).status_code==405
    assert client.get(path,params=dict(trial=new,historical=old)).status_code==422
    for change in [dict(comparison_id='wrong'),dict(trial=old),dict(historical=new),dict(historical='missing')]:
        assert client.get(path,params=dict(params,**change)).status_code==400
