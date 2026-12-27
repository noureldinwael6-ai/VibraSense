"""M8.2B synthetic motion, marked and unmarked capture, and durable corrections."""
import sqlite3
import time

import numpy as np
import pytest

from app import raw_recording as raw, recording_limits as limits, release_analysis as analysis
from test_m8_sensor import rig, KEY
from test_m8_streaming import finish, wait_for


URL = '/api/raw/31/1/release'
PLAN = dict(duration_s=60, pre_s=.5, post_s=1, stop_after_mark=False)


def motion(kind, n=420, onset=100):
    us = np.arange(n)*10000 + 0xffff0000
    t = np.maximum(0., (np.arange(n)-onset)/100)
    signal = {
        'oscillatory': np.exp(-1.2*t)*np.cos(13*t),
        'weak': np.exp(-6*t)*np.cos(7*t),
        'critical': (1+5*t)*np.exp(-5*t),
        'overdamped': 1.25*np.exp(-2*t)-.25*np.exp(-10*t),
        'step': (t==0).astype(float),
        'flat': np.ones(n),
    }[kind]
    # Movement is orthogonal to X. A magnitude advisory alone cannot reject the hold.
    xyz = np.column_stack((0*t+25000, 200+500*signal, -300-250*signal))
    return np.rint(xyz),us


def wire(kind='critical', n=420, onset=100):
    x,us=motion(kind,n,onset)
    return [(int(stamp)&0xffffffff,*map(int,v),1,1,6) for stamp,v in zip(us,x)]


@pytest.mark.parametrize('kind',['oscillatory','weak','critical','overdamped'])
def test_complementary_motion_without_hold_or_marker(kind):
    x,us=motion(kind)
    event=analysis.detect(x,us,[],None)
    assert event['status']=='suggested',event
    c=event['candidates'][0]
    assert 100 <= c['row'] <= 108 and c['low'] < c['row'] < c['high']
    assert c['span_ms']==(c['high']-c['low'])*10
    assert c['velocity_counts_s'][0]==0 and c['velocity_counts_s'][1]<0
    assert c['micros_u32']==int(us[c['row']])&0xffffffff
    assert c['trajectory']==('reversal' if kind=='oscillatory' else 'relaxation-like')
    assert not c['matches_hold']


def test_noise_drift_spikes_gaps_and_clock_reset_do_not_create_release():
    x,us=motion('flat')
    rng=np.random.default_rng(83)
    x+=rng.normal(0,2,x.shape)
    x[60,0]+=500
    assert analysis.detect(x,us,[],None)['status']=='unresolved'
    x,us=motion('flat')
    x[:,1]+=np.arange(len(x))
    assert not analysis.detect(x,us,[],None)['candidates']
    step,us=motion('step')
    assert analysis.detect(step,us,[],None)['status']=='ambiguous'
    for shift in [20000,-2000000]:
        broken=us.copy()
        broken[101:]+=shift
        assert not analysis.detect(step,broken,[],None)['candidates']
        w=analysis.interval(broken,102,.5,10)
        assert w['start']==101 and w['pre_short'] and w['post_short']
    step[101]=np.nan
    assert not analysis.detect(step,us,[],None)['candidates']


def test_late_step_cannot_validate_an_earlier_opposite_excursion():
    x,us=motion('oscillatory',440)
    x[420:]=x[0]
    result=analysis.detect(x,us,[],None)
    assert result['candidates'][0]['row']==101
    assert not any(390<=e['row']<420 for e in result['candidates'])


def test_noisy_motion_with_delayed_observable_departure():
    x,us=motion('critical')
    x+=np.random.default_rng(42).normal(0,4,x.shape)
    result=analysis.detect(x,us,[],None)
    assert result['status']=='suggested'
    onset=result['candidates'][0]
    assert 100 < onset['row'] <= 116 and onset['span_ms'] >= 50


def test_competing_changes_and_held_reference():
    first,_=motion('critical',n=300)
    second,_=motion('critical',n=300)
    second[:,1]+=900
    x=np.vstack([first,second])
    us=np.arange(len(x))*10000
    assert analysis.detect(x,us,[],None)['status']=='ambiguous'
    hold=dict(id='held',role='negative',used_stop=400,xyz=x[399].tolist(),
              noise=[1]*3,uncertainty=[1]*3)
    eq=dict(id='zero',role='equilibrium',xyz=x[-1].tolist())
    result=analysis.detect(x,us,[eq,hold],'zero')
    top=result['candidates'][0]
    assert result['status']=='suggested' and top['matches_hold'] and top['toward_equilibrium']
    assert 400<=top['row']<=408 and top['hold_departure_score']>3


def run(rig, batch, plan=PLAN):
    host,p,c=rig
    p.batch=batch
    response=c.post('/api/raw/start',json={**KEY,'plan':plan})
    assert response.status_code==200,response.text
    wait_for(lambda: host.state()['raw']['saved']==len(batch))
    return host,p,c


def end(host):
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    return raw.verify(raw.directory(31,1))


def test_late_marker_review_history_rejection_and_seal(rig):
    host,p,c=run(rig,wire())
    assert c.get(URL).status_code==400
    assert host.raw_mark(31,1,'RELEASE')['committed_rows']==420
    assert host.raw_active
    receipt=end(host)
    assert p.starts==1 and p.mode=='SAVED' and receipt['operator_stopped']
    folder=raw.directory(31,1)
    before={f:raw.file_hash(f) for f in folder.iterdir() if f.is_file()}
    report=c.get(URL).json()
    assert report['manual'][0]['committed_rows']==420
    assert 100<=report['selected_row']<=108 and report['selected_source']=='automatic'
    assert report['window']['pre_s']==.5 and report['window']['post_s']==1
    assert report['window']['invalid_rows']==0 and not report['qualified']
    token=report['source_sha256']
    assert c.post(URL,json=dict(row=100,source_sha256='wrong')).status_code==400
    for row in (-1,True,9.5,420):
        assert c.post(URL,json=dict(row=row,source_sha256=token)).status_code==400
    for row in (100,None,101):
        assert c.post(URL,json=dict(row=row,source_sha256=token)).status_code==200
        revised=c.get(URL).json()
        assert revised['selected_row']==row and revised['selected_source']=='reviewed'
        assert revised['automatic']==report['automatic'] and revised['manual']==report['manual']
    assert [r['row'] for r in revised['revisions']]==[100,None,101]
    assert all(raw.file_hash(f)==sha for f,sha in before.items())
    assert c.get(URL+'?focus=420').status_code==400
    with sqlite3.connect(folder/'release_choices.sqlite3') as db:
        with pytest.raises(sqlite3.IntegrityError,match='immutable'):
            db.execute('DELETE FROM choices')
    db.close()
    (folder/'raw.csv').write_text('damaged synthetic fixture')
    assert c.get(URL).status_code==400 and c.post(URL,json=dict(row=100,source_sha256=token)).status_code==400


def test_missed_detection_and_missing_axes_allow_recovery(rig):
    data=wire('flat',n=80)
    data[50]=(data[50][0],4,0,0,1,2,3)
    host,p,c=run(rig,data)
    assert end(host)['rows']==80
    r=c.get(URL).json()
    assert r['selected_row'] is None and not r['manual'] and r['automatic']['status']=='unresolved'
    assert c.post(URL,json=dict(row=20,source_sha256=r['source_sha256'])).status_code==200
    w=c.get(URL).json()['window']
    assert w['start']==0 and w['stop']==80 and w['invalid_rows']==1
    assert w['pre_short'] and w['post_short']


def test_automatic_result_cannot_stop_run_or_qualify(rig):
    host,p,c=run(rig,wire('oscillatory'),dict(PLAN,post_s=.1))
    time.sleep(.2)
    assert p.mode=='LIVE' and host.raw_active
    p.rows.extend(wire('oscillatory',n=440)[420:])
    wait_for(lambda:host.state()['raw']['saved']==440)
    receipt=end(host)
    assert receipt['rows']==440 and not receipt['qualified']
    assert c.get(URL).json()['automatic']['status']=='suggested'


def test_post_mark_timer_and_default_no_mark_deadline(rig):
    host,p,c=run(rig,wire('flat',60),dict(PLAN,post_s=.25,stop_after_mark=True))
    host.raw_mark(31,1,'RELEASE')
    p.rows.extend(wire('flat',70)[60:])
    assert finish(host)['phase']=='connected'
    meta=raw.verify(raw.directory(31,1))
    assert meta['host_stop_reason']=='POST_MARK' and not meta['operator_stopped']
    assert meta['rows']==70 and p.first==70 and meta['transfer_complete']
    assert c.get(URL).json()['selected_row'] is None


def test_bounded_capture_no_detector_no_marks_and_only_one_start(rig):
    options=dict(PLAN,duration_s=1,pre_s=.2,post_s=.4,stop_after_mark=True)
    host,p,c=run(rig,wire('flat',60),options)
    host.raw_start(31,1,plan=PLAN)
    assert finish(host)['phase']=='connected'
    meta=raw.verify(raw.directory(31,1))
    assert meta['capture_plan']['plan']==options and meta['host_stop_reason']=='DURATION'
    assert p.starts==1 and p.first==60 and c.get(URL).json()['automatic']['status']=='unresolved'


def test_preflight_and_live_storage_limits(rig,monkeypatch):
    host,p,c=rig
    for change in [dict(pre_s=-2),dict(post_s=0),dict(duration_s=True),dict(duration_s=1801),
                   dict(duration_s=1),dict(stop_after_mark='yes'),dict(other=3)]:
        assert c.post('/api/raw/start',json={**KEY,'plan':dict(PLAN,**change)}).status_code==400
    monkeypatch.setattr(limits,'_space',lambda folder,rows:False)
    assert c.post('/api/raw/start',json={**KEY,'plan':PLAN}).status_code==400
    assert p.starts==0 and raw.archives()==[]
    monkeypatch.setattr(limits,'_space',lambda folder,rows:rows>100)
    p.batch=wire('flat',60)
    host.raw_start(31,1,plan=PLAN)
    assert finish(host)['phase']=='connected'
    meta=raw.verify(raw.directory(31,1))
    assert meta['host_stop_reason']=='STORAGE' and not meta['session_complete']
    assert meta['transfer_complete'] and p.mode=='SAVED'


def test_row_limit_drains_existing_tail(rig,monkeypatch):
    host,p,c=rig
    monkeypatch.setattr(limits,'MAX_ROWS',45)
    p.batch=wire('flat',60)
    host.raw_start(31,1)
    assert finish(host)['phase']=='connected'
    meta=raw.verify(raw.directory(31,1))
    assert meta['host_stop_reason']=='ROW_LIMIT' and meta['rows']==p.first==60
    assert not meta['session_complete'] and 'ACQUISITION_STOPPED_ROW_LIMIT' in meta['loss_indicators']


def test_resume_restores_original_deadline_and_release_mark(rig):
    plan=dict(PLAN,stop_after_mark=True,post_s=.4)
    host,p,c=run(rig,wire('flat',60),plan)
    host.raw_mark(31,1,'RELEASE')
    p.outage=True
    assert finish(host)['phase']=='raw_interrupted'
    p.outage=False
    time.sleep(.45)
    host.disconnect()
    host.connect('TEST_ONLY')
    host.raw_start(31,1,resume=True)
    assert finish(host)['phase']=='connected'
    meta=raw.verify(raw.directory(31,1))
    assert meta['capture_plan']['plan']==plan and meta['host_stop_reason']=='POST_MARK'
    assert p.starts==1 and p.mode=='SAVED' and len(c.get(URL).json()['manual'])==1
