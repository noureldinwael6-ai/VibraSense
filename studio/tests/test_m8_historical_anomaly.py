"""Sustained departures on disposable software releases and pinned archive data."""
from copy import deepcopy
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app import acquisition, historical_anomaly as anomaly, historical_comparison as comparison
from app import historical_initialization as initialization, historical_plausibility as plausibility
from app import preprocessing, selection, server, storage, turn_timing
from app.m2 import capture
from app.m3 import repository
from test_m8_fluid_consistency import register_standard
from test_m8_historical_comparison import experiment, make_pair
from test_m8_historical_evidence import buffered_trial, check_record
from test_m8_historical_initialization import pair
from test_m8_historical_plausibility import other_standard
from test_m8_ruler import SENSOR, capture as samples, sample, sid, revision, points


def detect(new,old):
    eid = experiment(new)
    reviewed = comparison.compare(eid,new,old)
    result = anomaly.detect(eid,new,old,reviewed['comparison_id'])
    assert result['timing']['comparison']==reviewed
    assert result['anomaly_id']==repository.identifier({k:v for k,v in result.items() if k!='anomaly_id'})
    assert not result['qualified'] and not result['automatic_calibration']
    return result


def withheld(result):
    assert result['status']=='withheld' and result['flagged'] is None
    assert result['reference_hz'] is None and not result['events'] and result['limits']


def test_ordinary_pair_preserves_review_and_never_fits(pair,monkeypatch):
    _,new,old,_ = pair
    baseline = plausibility.check(*pair)
    seeded = initialization.fit(*pair)
    assert seeded['initialization']['mode']=='historical'
    calls = []
    load = capture.load
    def selected(name):
        calls.append(name)
        return load(name)
    def forbidden(*args,**kwargs):
        pytest.fail('No optimizer, historical fit or acquisition in the departure check.')
    with monkeypatch.context() as m:
        m.setattr(capture,'load',selected)
        m.setattr(selection,'least_squares',forbidden)
        m.setattr(initialization,'fit',forbidden)
        m.setattr(acquisition,'analyze',forbidden)
        result = anomaly.detect(*pair)
    assert calls==[new,old] and result['timing']==baseline
    assert result['status']=='no_flag' and result['flagged'] is False and not result['events']
    assert result['reference_hz']==pytest.approx([1/.79,1/.69])
    assert initialization.fit(*pair)==seeded


def test_shift_is_directional_bound_to_raw_clock_and_read_only(pair,sid,revision):
    new = pair[1]
    old = other_standard(sid,revision,11.3)
    files = [Path(storage.get_trial(n)['folder'])/f for n in (old,new) for f in ('raw.csv','metadata.json')]
    before = [f.read_bytes() for f in files]
    with storage.connect() as db:
        state = list(db.iterdump())
    limits = deepcopy((selection.LIMITS,preprocessing.PARAMETERS))
    result = detect(new,old)
    assert result['status']=='review' and result['flagged'] is True and result['unit']=='Hz'
    assert len(result['events'])==1
    event = result['events'][0]
    assert event['direction']=='lower' and event['cycles']==7
    assert (event['start'],event['stop'],event['first_tick_us'],event['last_tick_us'])==(115,643,1150000,6420000)
    assert event['minimum_gap_hz']==pytest.approx(1/.60-1/.68)
    for side,key,name in [('selected','current',new),('historical','historical',old)]:
        item = result['timing']['comparison'][key]['evidence']
        check_record(item)
        assert result['support'][side]['source_id']==item['source_id']==name
        run = result['timing']['support'][side]['run']
        cycles = result['support'][side]['cycles']
        assert len(cycles)==(len(run['crossings'])-1)//2
        for index,cycle in enumerate(cycles):
            # Count one full period per method and use the original 10 ms clock.
            i = index*2
            first,last = run['crossings'][i],run['crossings'][i+2]
            assert first['direction']==last['direction']
            steps = run['turn_rows'][i+2]-run['turn_rows'][i]
            assert cycle['peak_range_hz']==pytest.approx([100/(steps+2),100/(steps-2)])
            a,b = first['support_rows'],last['support_rows']
            assert cycle['crossing_range_hz']==pytest.approx([100/(b[1]-a[0]),100/(b[0]-a[1])])
    reverse = detect(old,new)
    assert reverse['flagged'] and reverse['events'][0]['direction']=='higher'
    assert (selection.LIMITS,preprocessing.PARAMETERS)==limits
    assert [f.read_bytes() for f in files]==before
    with storage.connect() as db:
        assert list(db.iterdump())==state
    print('Software frequency departure in Hz',result['reference_hz'],event)


def test_three_cycles_are_required_and_boundaries_interrupt_sequences():
    bands = {'H':[2.01,2.1],'L':[.7,.9],'T':[2.,2.1],'B':[.9,1.],'U':[2.01,2.3]}
    def cycles(pattern):
        return [dict(number=i+1,agrees=k!='U',range_hz=bands[k],start=i*100,stop=i*100+120,
                     first_tick_us=i*1000000,last_tick_us=i*1000000+1190000) for i,k in enumerate(pattern)]
    for pattern in ['HH','HHTHH','LLBLL','HHUHH','HHLLHH']:
        assert not anomaly._events(cycles(pattern),[1.,2.])
    assert anomaly._longest_support(cycles('HHUHH'))==2
    events = anomaly._events(cycles('THHHLLLLUHHH'),[1.,2.])
    assert [(e['direction'],e['first_cycle'],e['last_cycle']) for e in events]==[
        ('higher',2,4),('lower',5,8),('higher',10,12)]
    assert events[0]['minimum_gap_hz']==pytest.approx(.01)


def changing_standard(sid,revision,omega):
    """Synthetic oscillation on the same disposable rig, before any hashes are recorded."""
    exp = sample(sid,ruler_revision=revision['id'],kind='known',density_uncertainty=2,
                 reference_cp=10.,reference_source='Software control')
    acquisition.bind_condition(exp,'physical','5.1',SENSOR)
    meta,rows = samples()
    meta['capture_id'] = round(omega*1000)
    t = np.arange(len(rows)-80)*.01
    phase = 8.9*t+(omega-8.9)*np.clip(t-1.3,0,3.1)
    for i,z in enumerate(14*np.exp(-.65*t)*np.cos(phase),80):
        rows[i] = (i,10000*i,round(20*z),round(-2*z),round(3*z),5,1)
    f,analysis,ok,reason = acquisition.analyze(exp,meta,rows,'physical')
    assert ok,reason
    name = storage.save_trial(exp['id'],'physical',meta,rows,f,analysis,ok,reason,meta['capture_id'])['id']
    assert register_standard(sid,exp)['eligible']==1
    return name


def test_local_shift_even_when_whole_release_ranges_overlap(pair,sid,revision):
    old = pair[2]
    new = changing_standard(sid,revision,9.6)
    result = detect(new,old)
    assert result['timing']['status']=='overlap'
    assert result['flagged'] and len(result['events'])==1
    event = result['events'][0]
    assert (event['direction'],event['first_cycle'],event['last_cycle'])==('higher',3,5)
    assert [c['direction'] for c in result['support']['selected']['cycles']]==[
        'overlap','overlap','higher','higher','higher','overlap','overlap']
    print('Software localized frequency shift within overlapping whole-run ranges',event)


@pytest.mark.parametrize('case',['batch','sensor','reconstructed','synthetic','inconclusive',*capture.WATER,capture.EXAMPLE])
def test_unsupported_history_never_means_no_flag(sid,revision,case):
    old,new = make_pair(sid,revision,'Different' if case=='batch' else 'Simulated')
    if case=='sensor':
        old = buffered_trial(sid,17,sensor=dict(SENSOR,range_gauss=2))
    elif case in ('reconstructed','synthetic'):
        old = buffered_trial(sid,17,origin='demo' if case=='synthetic' else 'physical',repair=True)
    elif case=='inconclusive':
        old = other_standard(sid,revision,9.55)
    elif case!='batch':
        old = case
    result = detect(new,old)
    withheld(result)
    assert result['support']=={}
    conditions = result['timing']['comparison']['conditions']
    if case=='sensor':
        assert 'range_gauss' in conditions['changes']
    elif case=='batch':
        assert 'batch' in conditions['changes']
    elif case=='inconclusive':
        assert result['timing']['status']=='inconclusive'


@pytest.mark.parametrize('side',['selected','historical'])
def test_short_or_interrupted_local_support_is_withheld(pair,monkeypatch,side):
    cycles = anomaly._cycles
    def interrupted(run,ticks):
        out = cycles(run,ticks)
        if run['start']==(115 if side=='selected' else 116):
            for c in out[2::3]:
                c['agrees'] = False
        return out
    monkeypatch.setattr(anomaly,'_cycles',interrupted)
    result = anomaly.detect(*pair)
    withheld(result)
    assert result['support'][side]['longest_supported']==2 and side.capitalize() in result['limits'][0]


@pytest.mark.parametrize('change',['missing','raw','metadata','acceptance','ruler','timing'])
def test_recheck_evidence_before_download(pair,sid,change,monkeypatch):
    eid,new,old,ident = pair
    path = '/api/experiments/'+eid+'/history-anomalies'
    params = dict(trial=new,historical=old,comparison_id=ident)
    client = TestClient(server.app)
    result = client.get(path,params=params).json()
    download = dict(params,download=result['anomaly_id'])
    if change=='missing':
        f = Path(storage.get_trial(old)['folder'])/'raw.csv'
        f.rename(f.with_suffix('.missing'))
    elif change=='raw':
        f = Path(storage.get_trial(new)['folder'])/'raw.csv'
        data = f.read_bytes()
        updated = data.replace(b'18,180000,',b'18,180001,',1)
        assert updated!=data
        f.write_bytes(updated)
    elif change=='metadata':
        f = Path(storage.get_trial(old)['folder'])/'metadata.json'
        f.write_bytes(f.read_bytes()+b'\n')
    elif change=='acceptance':
        storage.set_trial_acceptance(old,False,'Software review')
    elif change=='ruler':
        points(sid,'validation',[-10])
    else:
        monkeypatch.setattr(turn_timing,'VERSION','changed')
    assert client.get(path,params=download).status_code==400
    if change!='timing':
        assert client.get(path,params=params).status_code==400


def test_read_only_route_rejects_unreviewed_pairs(pair):
    eid,new,old,ident = pair
    path = '/api/experiments/'+eid+'/history-anomalies'
    params = dict(trial=new,historical=old,comparison_id=ident)
    client = TestClient(server.app)
    result = client.get(path,params=params).json()
    response = client.get(path,params=dict(params,download=result['anomaly_id']))
    assert response.json()==result and 'attachment' in response.headers['content-disposition']
    assert client.post(path,params=params).status_code==405
    assert client.get(path,params=dict(trial=new,historical=old)).status_code==422
    for change in [dict(comparison_id='wrong'),dict(trial=old),dict(historical=new),dict(historical='missing')]:
        assert client.get(path,params=dict(params,**change)).status_code==400
