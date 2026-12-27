"""M8.4B deterministic diagnostics. All physical-path receipts here are disposable software fixtures."""
import csv
import io
import json
from zipfile import ZipFile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import acquisition, preprocessing, preprocessing_review as review, raw_recording, recovery, server, storage
from engines.v6 import raw1
from test_m8_ruler import sid, revision, SENSOR, capture, sample, points
from test_m8_sensor import rig
from test_m8_workflow import URL, add, mark, start, stop, xyz, sample as raw_sample


def fixture(n=1000,f=1.5,rate=.26,release=0,anchored=True,jitter=0,noise=0):
    rng=np.random.default_rng(725)
    us=np.arange(n)*10000+rng.integers(-jitter,jitter+1,n)
    t=(us-us[0])/1e6
    eq=np.array([1000.,80.,-450.])
    chord=np.array([1200.,220.,-340.])
    y=np.exp(-rate*t)*np.cos(2*np.pi*f*t)
    x=eq+y[:,None]*chord+rng.normal(0,noise,(n,3))
    return dict(us=us,xyz=x,flags=['']*n,release=release,eq=eq if anchored else None,
                hold=eq+chord if anchored else None)


def run(data,complete=True,**kwargs):
    report,s=preprocessing.process(**data)
    original={k:np.array(s[k],copy=True) for k in ('observed','retained','reconstructed','stage','signal')}
    d=recovery.recover(report,s,dict(session_complete=complete,**kwargs))
    assert not d['qualified']
    for k,old in original.items():np.testing.assert_array_equal(s[k],old)
    assert not (s['magnetic_turn']&~s['retained']).any()
    assert not (s['motion_section'][~s['retained']]).any()
    for g in d['sections']:
        a,b=g['start'],g['stop']
        assert g['observations']+g['skipped']==b-a
        assert np.all(s['motion_section'][g['turn_rows']]==g['id'])
        assert len(set(s['segment'][a:b]))==1
    return d,s


def values(d):
    return {k:r['value'] for k,r in d['results'].items()}


def no_physical(d):
    for key in ('mechanical_damping','displacement','velocity','dynamic_viscosity','kinematic_viscosity'):
        r=d['results'][key]
        assert r['status']=='withheld' and r['value'] is None and r['reason']


@pytest.mark.parametrize('fault',['missing','interruption','clock','clip','rail','late','wrong','unstable','unfinished'])
def test_independent_diagnostics_from_faulted_response(fault):
    data=fixture(n=920,jitter=700,noise=.9)
    if fault=='missing':data['flags'][385:387]=['STALE','IO_ERROR']
    if fault=='interruption':data['flags'][416:462]=['AXIS_IO_ERROR']*46
    if fault=='clock':data['us'][450:]-=3000000
    if fault=='clip':data['flags'][:182]=['OVERFLOW']*182
    if fault=='rail':data['xyz'][310:335,1]=32767
    if fault=='late':data['release']=795
    if fault=='wrong':data['release']=None
    if fault=='unstable':
        data.update(eq=None,hold=None)
        data['xyz'][:100]=np.random.default_rng(73).normal(0,100,(100,3))
    if fault=='unfinished':
        for key in ('xyz','us','flags'):data[key]=data[key][:390]
    d,s=run(data,complete=fault!='unfinished',reference_history=[dict(status='provisional')] if fault=='unstable' else [])
    v=values(d)
    assert v['period']==pytest.approx(1/1.5,abs=.022)
    assert v['frequency']==pytest.approx(1.5,abs=.05)
    assert v['magnetic_decay']==pytest.approx(.26,abs=.03)
    no_physical(d)
    if fault in ('missing','interruption','clock','clip','rail','unfinished'):
        assert d['results']['recording']['status']=='incomplete'
    if fault=='missing':
        assert s['reconstructed'].sum()==2 and sum(g['skipped'] for g in d['sections'])==2
    if fault=='interruption':
        assert len(d['sections'])>=2 and all(g['stop']<=416 or g['start']>=462 for g in d['sections'])
    if fault=='clip':assert min(g['start'] for g in d['sections'])>=182
    if fault=='late':assert any('precedes' in n for n in d['notes']) and data['release']==795
    if fault=='wrong':assert all(g['relative_to_release']=='unresolved' for g in d['sections'])
    if fault=='unstable':assert d['signal']=='pca' and any('Provisional' in n for n in d['notes'])


def test_reconstructed_amplitudes_cannot_influence_turns_or_decay():
    data=fixture()
    data['flags'][221:223]=['STALE']*2
    report,s=preprocessing.process(**data)
    d=recovery.recover(report,s,{})
    assert s['reconstructed'].any()
    s['signal'][s['reconstructed']]=1e8
    again=recovery.recover(report,s,{})
    assert d==again


@pytest.mark.parametrize('rate',[0,-.04])
def test_no_exponential_loss_claim_for_steady_or_growing_signal(rate):
    d,_=run(fixture(rate=rate))
    v=values(d)
    assert v['frequency']==pytest.approx(1.5,abs=.02) and v['magnetic_decay'] is None
    no_physical(d)


def test_period_can_survive_too_few_turns_for_frequency():
    d,_=run(fixture(n=244,f=1,rate=.25))
    assert values(d)['period']==pytest.approx(1,abs=.02)
    assert values(d)['frequency'] is None and values(d)['magnetic_decay'] is None


def test_different_rhythms_return_local_evidence_without_a_pooled_frequency():
    data=fixture(f=1)
    data['xyz'][500:]=fixture(n=500,f=2.5)['xyz']
    data['flags'][490:505]=['OVERFLOW']*15
    d,_=run(data)
    assert values(d)['frequency'] is None and values(d)['period'] is None
    assert values(d)['magnetic_decay'] is None
    assert [g['frequency_hz'] for g in d['sections']]==pytest.approx([1.,2.5],abs=.03)
    assert 'disagree' in d['results']['frequency']['reason']


def test_independent_drop_timing_for_short_nonoscillatory_response():
    data=fixture(n=130)
    eq,hold=data['eq'],data['hold']
    data['xyz']=eq+(hold-eq)*np.exp(-data['us'][:,None]/1e6)
    d,_=run(data,complete=False)
    assert values(d)['magnetic_drop_time']==pytest.approx(np.log(2),abs=.011)
    assert values(d)['frequency'] is None and values(d)['magnetic_decay'] is None
    data['flags'][45]='OVERFLOW'
    assert values(run(data)[0])['magnetic_drop_time'] is None
    data.update(release=None,flags=['']*130)
    assert values(run(data)[0])['magnetic_drop_time'] is None


@pytest.mark.parametrize('mode',['flat','noise','short','clipped','clock','pulses'])
def test_no_spurious_period_or_loss(mode):
    data=fixture(n=57 if mode=='short' else 900)
    if mode=='flat':data['xyz'][:]=data['eq']
    if mode=='noise':data['xyz']=data['eq']+np.random.default_rng(71).normal(0,8,data['xyz'].shape)
    if mode=='clipped':data['flags']=['OVERFLOW']*900
    if mode=='clock':data['us']%=300000
    if mode=='pulses':
        data['xyz'][:]=data['eq']
        data['xyz'][::40]=data['hold']
    d,_=run(data)
    assert not d['sections']
    assert all(v is None for k,v in values(d).items() if k!='recording')


def test_saved_prefix_recovery_is_read_only_and_hash_bound(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()
    journal=raw_recording.Journal(31,1,'TEST_ONLY','5.1')
    data=fixture(650)
    for i in range(0,650,10):
        packet=b''.join(raw1.SAMPLE.pack(j*10000,*map(round,data['xyz'][j]),1,1) for j in range(i,i+10))
        journal.append(raw1.Frame(31,1,'LIVE','RUN',i,i+10,packet))
    journal.close()
    raw_recording.recover_prefix(31,1,'INTERRUPTED_UNKNOWN_TAIL')
    folder=raw_recording.latest_prefix(31,1)
    original={p:p.read_bytes() for p in folder.iterdir() if p.is_file()}
    db=journal.folder/'journal.sqlite3'
    before=db.read_bytes()
    path=URL+'/prefix/preprocessing'
    c=TestClient(server.app)
    r=c.get(path).json()
    d=r['recovery']
    assert d['results']['recording']['status']=='incomplete' and r['release_row'] is None
    assert values(d)['frequency']==pytest.approx(1.5,abs=.03)
    no_physical(d)
    response=c.get(path,params={'download':r['review_id']})
    with ZipFile(io.BytesIO(response.content)) as z:
        m=json.loads(z.read('manifest.json'))
        rows=list(csv.DictReader(io.StringIO(z.read('processed.csv').decode())))
        assert z.read('raw.csv')==original[folder/'raw.csv'] and m['source']['unknown_tail']
        assert len(rows)==650
        turns=m['recovery']['sections'][0]['turn_rows']
        assert turns==[i for i,row in enumerate(rows) if row['magnetic_turn']=='1']
    assert all(p.read_bytes()==v for p,v in original.items()) and db.read_bytes()==before
    assert not (journal.folder/'metadata.json').exists()
    (folder/'events.jsonl').write_bytes(b'changed disposable fixture')
    assert c.get(path).status_code==400


def test_wrong_reviewed_marker_and_explicit_rejection_are_preserved(rig):
    host,p,c=start(rig,raw_sample(),batch=[xyz(i) for i in range(100)])
    mark(c,'EQUILIBRIUM')
    add(host,p,100,2000)
    mark(c,'HOLD',side='positive',distance_mm=12)
    add(host,p,740,lambda i:1200+800*np.exp(-.003*i)*np.cos(i*.08))
    stop(host)
    seal=c.get(URL+'/release').json()['source_sha256']
    for row in (800,None):
        assert c.post(URL+'/release',json=dict(source_sha256=seal,row=row)).status_code==200
        history=c.get(URL+'/release').json()
        d=c.get(URL+'/preprocessing').json()['recovery']
        assert values(d)['frequency']==pytest.approx(.08*100/(2*np.pi),abs=.03)
        assert values(d)['magnetic_decay']==pytest.approx(.3,abs=.02)
        no_physical(d)
        assert c.get(URL+'/release').json()==history and history['selected_row']==row


def test_ruler_support_and_velocity_have_distinct_gates(sid,revision):
    e=sample(sid,ruler_revision=revision['id'])
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,rows=capture()
    for i in (1,2):
        meta['capture_id']=i
        if i==2:rows[902]=(902,9022000,*rows[902][2:])
        f,a,ok,reason=acquisition.analyze(e,meta,rows,'physical')
        assert ok,reason
        trial=storage.save_trial(e['id'],'physical',meta,rows,f,a,ok,reason,i)
        before=storage.get_trial(trial['id'])
        d=review.buffered(trial['id'])[0]['recovery']
        assert before==storage.get_trial(trial['id'])
        assert values(d)['displacement']>20
        assert (values(d)['velocity'] is not None)==(i==1)
        assert values(d)['mechanical_damping']==pytest.approx(.65,abs=.04)
        assert d['results']['mechanical_damping']['status']=='conditional'
        assert values(d)['dynamic_viscosity'] is None
    points(sid,'validation',[-10])
    no_physical(review.buffered(trial['id'])[0]['recovery'])


def test_sample_estimate_is_only_context_and_density_is_checked_separately():
    report,s=preprocessing.process(**fixture())
    source=dict(origin='physical',session_complete=True,accepted=True)
    model=dict(model_revision='test-revision',status='empirical estimate',trial_ids=['a','b','c'],
               viscosity_cP=4.5,density=900,kinematic_cSt=5.)
    d=recovery.recover(report,s,source,model)
    assert d['results']['dynamic_viscosity']['status']=='sample estimate'
    assert values(d)['kinematic_viscosity']==5.
    for density in (None,1050):
        d=recovery.recover(report,s,source,dict(model,density=density))
        assert values(d)['kinematic_viscosity'] is None and values(d)['dynamic_viscosity']==4.5
    for change in (dict(origin='demo'),dict(accepted=False),dict(session_complete=False)):
        no_physical(recovery.recover(report,s,{**source,**change},model))
    no_physical(recovery.recover(report,s,source,dict(model,status='withheld')))


@pytest.mark.parametrize('kind',['white','step','wander'])
def test_long_records_do_not_promote_chance_peak_spacing(kind):
    # Alternate anchored and unanchored projections. Sparse noise peaks alone are insufficient.
    n=6000
    for seed in range(12):
        x=np.random.default_rng(seed).normal(0,5,(n,3))
        if kind=='step':x[:,0]+=np.repeat(np.random.default_rng(seed).normal(0,60,n//100),100)
        if kind=='wander':x=np.cumsum(x,axis=0)
        data=dict(xyz=x,us=np.arange(n)*10000,flags=['']*n,release=0,
                  eq=[0,0,0] if seed%2 else None,hold=[1000,0,0] if seed%2 else None)
        d,_=run(data)
        assert d['sections']==[],(kind,seed,d['sections'][:2])


@pytest.mark.parametrize('hz,beta',[(1.,.4),(2.,.2),(4.,1.),(.5,.04)])
def test_long_quiet_tail_cannot_flatten_the_envelope(hz,beta):
    n=6000
    us=np.arange(n)*10000
    x=np.random.default_rng(1).normal(0,5,(n,3))
    x[:,0]+=1000*np.exp(-beta*us*1e-6)*np.cos(2*np.pi*hz*us*1e-6)
    d,_=run(dict(xyz=x,us=us,flags=['']*n,release=0,eq=[0,0,0],hold=[1000,0,0]))
    v=values(d)
    assert v['frequency']==pytest.approx(hz,rel=.02)
    assert v['magnetic_decay']==pytest.approx(beta,rel=.06)
    for g in d['sections']:
        if g['envelope']:assert g['envelope']['stop']<=g['stop']


def test_rhythm_change_without_a_gap_keeps_local_evidence():
    data=fixture(f=1.,rate=.08)
    data['xyz'][500:]=fixture(n=500,f=2.,rate=.08)['xyz']
    d,_=run(data)
    assert values(d)['frequency'] is None and values(d)['magnetic_decay'] is None
    assert [g['frequency_hz'] for g in d['sections'] if g['frequency_hz']]==pytest.approx([1.,2.],abs=.03)
