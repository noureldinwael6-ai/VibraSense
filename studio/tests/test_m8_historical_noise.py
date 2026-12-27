"""Read-only hold scatter on disposable software trials and pinned archives."""
from copy import deepcopy
import csv
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app import acquisition, historical_comparison as comparison, historical_noise as noise
from app import preprocessing, selection, server, storage
from app.m2 import capture
from app.m3 import repository
from test_m8_historical_comparison import experiment, make_pair
from test_m8_historical_evidence import buffered_trial, check_record
from test_m8_rheology import models, registration
from test_m8_ruler import SENSOR, capture as samples, sample, sid, revision, points


def noisy_release(sid,revision,number,scale=1,*,mode='normal',batch='Simulated'):
    exp = sample(sid,ruler_revision=revision['id'],kind='known',density_uncertainty=2,
                 reference_cp=10.,reference_source='Software control')
    acquisition.bind_condition(exp,'physical','5.1',SENSOR)
    meta,rows = samples()
    meta['capture_id'] = number
    meta['held_sd'] = [3,3,3]
    rng = np.random.default_rng(100+number)
    jitter = rng.integers(-2,3,size=(80,3))*scale
    if mode=='flat axis':
        jitter[:,2] = 0
    if mode=='drift':
        jitter[:,0] = np.rint(np.linspace(-7,7,80))
    for i in range(80):
        rows[i] = (*rows[i][:2],*map(int,np.asarray(meta['held'])+jitter[i]),5,1)
    if mode in ('short','motion'):
        index = 47 if mode=='short' else 68
        rows[index] = (*rows[index][:2],258,-26,39,5,1)
    if mode=='cadence':
        rows = [(i,9000*i,*row[2:]) if i<80 else (i,10000*i-80000,*row[2:]) for i,row in enumerate(rows)]
    f,analysis,ok,reason = acquisition.analyze(exp,meta,rows,'physical')
    assert ok,reason
    name = storage.save_trial(exp['id'],'physical',meta,rows,f,analysis,ok,reason,number)['id']
    spec = dict(registration(sid,name,None),batch=batch)
    assert models.register_run(spec)['eligible']==1
    return name


@pytest.fixture
def reviewed(sid,revision):
    old = noisy_release(sid,revision,129)
    new = noisy_release(sid,revision,130,2)
    eid = experiment(new)
    return eid,new,old,comparison.compare(eid,new,old)['comparison_id']


def check(new,old):
    eid = experiment(new)
    pair = comparison.compare(eid,new,old)
    result = noise.characterize(eid,new,old,pair['comparison_id'])
    assert result['comparison']==pair
    return result


def withheld(result):
    assert result['status']=='withheld' and result['limits']
    assert result['sd_difference_counts']==dict.fromkeys('XYZ')
    assert not result['qualified'] and not result['automatic_calibration']


def test_unchanged_sources_and_original_counts(reviewed,monkeypatch):
    eid,new,old,ident = reviewed
    files = [Path(storage.get_trial(n)['folder'])/f for n in (old,new) for f in ('raw.csv','metadata.json')]
    before = [p.read_bytes() for p in files]
    with storage.connect() as db:
        state = list(db.iterdump())
    params = deepcopy(preprocessing.PARAMETERS)
    calls = []
    load = capture.load
    def selected(name):
        calls.append(name)
        return load(name)
    def forbidden(*args,**kwargs):
        pytest.fail('No fit, acquisition or reclassification of trial decisions.')
    monkeypatch.setattr(capture,'load',selected)
    monkeypatch.setattr(selection,'refine',forbidden)
    monkeypatch.setattr(acquisition,'analyze',forbidden)
    result = noise.characterize(*reviewed)
    assert calls==[new,old]
    assert result['noise_id']==repository.identifier({k:v for k,v in result.items() if k!='noise_id'})
    assert result['status']=='diagnostic' and result['unit']=='counts' and not result['limits']
    assert not result['qualified'] and not result['automatic_calibration']
    assert result['comparison']['comparison_id']==ident
    for label,record,key in [('selected',new,'current'),('historical',old,'historical')]:
        p = result[label]
        e = result['comparison'][key]['evidence']
        check_record(e)
        assert p['source_id']==e['source_id']==record
        file = Path(storage.get_trial(record)['folder'])/'raw.csv'
        assert repository.digest(file.read_bytes())==e['sha256']
        assert p['status']=='observed' and p['rows_used']==60
        w = p['window']
        assert (w['start'],w['stop'],w['first_tick_us'],w['last_tick_us'])==(18,78,180000,770000)
        assert w['span_s']==pytest.approx(.59) and w['skipped_conversion_flags']==60
        assert w['stop']==result['comparison'][key]['release_row']-5
        with file.open(newline='') as stream:
            rows = list(csv.reader(stream))[1:]
        xyz = np.array([r[2:5] for r in rows[18:78]],dtype=float)
        for i,axis in enumerate('XYZ'):
            values = xyz[:,i]
            stats = p['axes'][axis]
            assert stats['sd_counts']==pytest.approx(np.std(values,ddof=1))
            assert stats['median_counts']==np.median(values)
            assert stats['mad_counts']==np.median(abs(values-np.median(values)))
            assert stats['step_rms_counts']==pytest.approx(np.sqrt(np.mean(np.diff(values)**2)))
            assert stats['span_counts']==np.ptp(values)
    assert result['sd_difference_counts']==pytest.approx(dict(X=1.400155296,Y=1.418763565,Z=1.608115162))
    assert [p.read_bytes() for p in files]==before and preprocessing.PARAMETERS==params
    with storage.connect() as db:
        assert list(db.iterdump())==state
    print('Software holds, raw CSV rows [18,78), selected minus historical SD in counts',result['sd_difference_counts'])


def test_floor_and_motion_are_never_reported_as_noise(sid,revision):
    old,new = make_pair(sid,revision)
    d = check(new,old)
    withheld(d)
    for key in ('selected','historical'):
        p = d[key]
        assert p['status']=='flat' and p['rows_used']==60 and p['stages']['post_release']>1000
        assert all(not a['resolved'] and a['sd_counts']==0 for a in p['axes'].values())


@pytest.mark.parametrize('number,mode,reason',[(132,'drift','drift'),(133,'short','sample counts'),
                                               (134,'motion','reference-matched'),(135,'cadence','spacings')])
def test_unstable_or_unmatched_windows(sid,revision,number,mode,reason):
    old = noisy_release(sid,revision,129)
    d = check(noisy_release(sid,revision,number,mode=mode),old)
    withheld(d)
    assert reason in ' '.join(d['limits']) and d['historical']['status']=='observed'
    if mode in ('drift','motion'):
        assert d['selected']['rows_used']==0 and d['selected']['axes']=={}
    else:
        assert d['selected']['status']=='observed'


def test_partial_resolution_and_sign(sid,revision):
    old = noisy_release(sid,revision,129)
    new = noisy_release(sid,revision,131,mode='flat axis')
    a,b = check(new,old),check(old,new)
    assert a['status']==b['status']=='diagnostic'
    assert a['sd_difference_counts']['Z'] is b['sd_difference_counts']['Z'] is None
    for axis in 'XY':
        assert a['sd_difference_counts'][axis]==-b['sd_difference_counts'][axis]!=0


@pytest.mark.parametrize('issue',['reconstructed','observed','reliable','retained','flags','segment'])
def test_hold_may_never_mix_in_a_repaired_or_unreliable_row(sid,issue):
    name = buffered_trial(sid,3)
    side,r,s = comparison.load_recording(name)
    assert noise._profile(side,r,s)['status']=='flat'
    if issue=='flags':
        s['flags'][40]='STRONG_FIELD'
    elif issue=='segment':
        s['segment'][40:] += 1
    else:
        s[issue][40] = issue=='reconstructed'
    profile = noise._profile(side,r,s)
    assert profile['status']=='withheld' and not profile['axes'] and not profile['rows_used']


@pytest.mark.parametrize('case',['batch','sensor','repair','demo',*capture.WATER,capture.EXAMPLE])
def test_never_pool_incompatible_or_unverified_holds(sid,revision,case):
    new = noisy_release(sid,revision,129)
    if case=='batch':
        old = noisy_release(sid,revision,130,2,batch='Different')
    elif case=='sensor':
        old = buffered_trial(sid,5,sensor=dict(SENSOR,range_gauss=2))
    elif case in ('repair','demo'):
        old = buffered_trial(sid,5,origin='demo' if case=='demo' else 'physical',repair=True)
    else:
        old = case
    d = check(new,old)
    withheld(d)
    assert d['selected']['status']=='observed'
    if case=='batch':
        assert d['historical']['status']=='observed' and 'batch' in d['comparison']['conditions']['changes']
    elif case=='sensor':
        assert 'range_gauss' in d['comparison']['conditions']['changes']
    elif case=='repair':
        assert d['historical']['reconstructed_rows']==1 and d['historical']['rows_used']==60
    else:
        assert not d['historical']['axes'] and not d['historical']['rows_used']


def test_read_only_api_and_fresh_export(reviewed,monkeypatch):
    eid,new,old,ident = reviewed
    path = '/api/experiments/'+eid+'/history-noise'
    params = dict(trial=new,historical=old,comparison_id=ident)
    client = TestClient(server.app)
    result = client.get(path,params=params).json()
    download = dict(params,download=result['noise_id'])
    response = client.get(path,params=download)
    assert response.json()==result and 'attachment' in response.headers['content-disposition']
    assert client.post(path,params=params).status_code==405
    assert client.get(path,params=dict(trial=new,historical=old)).status_code==422
    for change in [dict(comparison_id='wrong'),dict(trial=old),dict(historical=new),dict(historical='missing')]:
        assert client.get(path,params=dict(params,**change)).status_code==400
    monkeypatch.setattr(noise,'VERSION','changed')
    assert client.get(path,params=download).status_code==400


@pytest.mark.parametrize('change',['acceptance','ruler','raw','metadata','missing'])
def test_changed_evidence_requires_fresh_review(reviewed,sid,change):
    eid,new,old,ident = reviewed
    if change=='acceptance':
        storage.set_trial_acceptance(old,False,'Software check')
    elif change=='ruler':
        points(sid,'validation',[-10])
    else:
        root = Path(storage.get_trial(old)['folder'])
        if change=='missing':
            (root/'raw.csv').rename(root/'raw.missing')
        elif change=='metadata':
            p = root/'metadata.json'
            p.write_bytes(p.read_bytes()+b'\n')
        else:
            p = root/'raw.csv'
            data = p.read_bytes()
            changed = data.replace(b'18,180000,',b'18,180001,',1)
            assert changed!=data
            p.write_bytes(changed)
    with pytest.raises(ValueError):
        noise.characterize(eid,new,old,ident)
