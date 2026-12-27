"""Real sketch, synthetic readings. No serial hardware or user profile."""
import io
import json
import math
import zipfile

from fastapi.testclient import TestClient
import pytest

from app import device, hold, storage
from app.server import app
from app.m2.capture import load_trial
from test_hold2 import sketch
from test_m1_acquisition import experiment, lab


def attach(port, host, moving, clipped=False, release_after=1.9):
    """A 100 Hz mock with independent rest, ruler marks and a damped fall."""
    send = port.write
    step = None
    ticks = 0

    def feed(z, count, x=2018, flag=5):
        send(f'?{flag} 6 {x} 3700 {z}\n'.encode())
        send(f'!{count}\n'.encode())

    def write(data):
        nonlocal step,ticks
        if b'|HOLD2|NEW' in data:
            n=send(data)
            step=host.hold_status['step']
            z={'EQ':7000,'RETURN':7000,'NEG':4900,'STRETCH':9100,'ARM':9100}[step]
            if step==moving:
                # A constructed 126-count span like the reported X hold.
                for x in [1955,1970,2000,2040,2081,2060,2032,2006]:
                    feed(z,10,x)
            else:
                feed(z,80)
            return n
        if b'|RAW1|START|' in data:
            ticks=0
            step=host.hold_status['step'] if host.hold_status['active'] else 'ARM'
        if b'|RAW1|EVID1|' in data:
            if step!='ARM':
                # Keep the simulated clock supplied even during slow journal sync.
                for _ in range(2):
                    feed({'EQ':7000,'RETURN':7000,'NEG':4900,'STRETCH':9100}[step],20,
                         1955+(ticks//20%3)*63,3 if clipped else 5)
                    ticks+=20
            else:
                # Test pipe time advances only on writes. Feed the same 20-tick
                # blocks as the PC capture fixture so slow disk sync does not
                # turn a ten-second release into a truncated artificial trace.
                for _ in range(4):
                    t=ticks/100-release_after
                    feed(round(7000+2100*(1 if t<0 else math.cos(11*t)*math.exp(-.45*t))),5)
                    ticks+=5
        return send(data)
    port.write=write


@pytest.mark.parametrize('moving', ['EQ','NEG','STRETCH','ARM'])
def test_continue_after_motion(sketch,monkeypatch,moving):
    host,port=sketch
    monkeypatch.setattr(hold,'LIMIT',0.)
    attach(port,host,moving)
    eid=experiment('known',enhanced=moving=='NEG',release_mm=30,post_seconds=10)
    steps=['EQ','NEG','RETURN','STRETCH'] if moving=='NEG' else ['EQ','STRETCH']
    for step in steps:
        result=host.capture_reference(step,30,eid)
        if step==moving:
            assert result['raw_hold'] and result['fresh_samples']>=120
            assert result['diagnostic_hold'] and not result['window_verified']
        host.poll(force=True)
    assert host.next_reference=='ARM'
    assert storage.get_experiment(eid)['metadata']['last_measured_mm']==30
    if moving!='ARM':
        saved=list((storage.run_folder(eid)/'reference_windows').glob('*.json'))
        assert len(saved)==len(steps)-steps.index(moving)
        assert all(len(json.loads(path.read_bytes())['window']['rows'])>=120 for path in saved)
    assert host.start_capture(eid)['state']['pc_release']
    if moving!='STRETCH':
        host.cancel()
    host.owner.submit(lambda:None).result(timeout=32)
    assert host.last_trial,host.last_error
    trial=storage.get_trial(host.last_trial)
    assert not trial['accepted']
    motion=trial['analysis']['motion']
    if moving!='STRETCH':
        assert not motion['usable']
        return
    assert motion['usable'],motion
    assert motion['release_s']==pytest.approx(1.9,abs=.1)
    assert motion['measured_mm']==30 and motion['physical_cP'] is None
    cap,_=load_trial(trial)
    assert cap.meta['inferred_references']
    output=TestClient(app).get('/api/experiments/'+eid+'/export')
    with zipfile.ZipFile(io.BytesIO(output.content)) as z:
        assert any(s.startswith('reference_windows/') for s in z.namelist())
        assert len(z.read(host.last_trial+'/raw.csv').splitlines())>1000


def test_clipped_estimate_blocked(sketch,monkeypatch):
    host,port=sketch
    monkeypatch.setattr(hold,'LIMIT',0.)
    attach(port,host,'STRETCH',True)
    eid=experiment(release_mm=30)
    host.capture_reference('EQ',30,eid)
    with pytest.raises(ValueError,match='clipping'):
        host.capture_reference('STRETCH',30,eid)
    assert host.next_reference=='EQ'
    assert not host.refs
    assert list((storage.run_folder(eid)/'reference_windows').glob('*.json'))


@pytest.mark.parametrize('delay,reason', [(1.15,'POST_MARK'),(99,'NO_RETURN')])
def test_pc_stop_and_archive(sketch,monkeypatch,delay,reason):
    host,port=sketch
    monkeypatch.setattr(hold,'LIMIT',0.)
    attach(port,host,'STRETCH',release_after=delay)
    eid=experiment(release_mm=30,post_seconds=10)
    for step in ('EQ','STRETCH'):
        host.capture_reference(step,30,eid)
        host.poll(force=True)
    assert host.start_capture(eid)['state']['pc_release']
    host.owner.submit(lambda:None).result(timeout=55)
    assert host.last_trial,host.last_error
    trial=storage.get_trial(host.last_trial)
    cap,_=load_trial(trial)
    m=cap.meta
    assert m['raw_recording']['stop_reason']==reason
    assert not trial['accepted'] and not m['operator_cancelled']
    assert m['count']>1000 and m['count']==len(m['bytes_received'])
    if reason=='POST_MARK':
        assert m['reason']=='RAW_HOLD_OBSERVED' and m['cue_s'] is None
        assert trial['analysis']['motion']['release_s']==pytest.approx(delay,abs=.12)
    else:
        assert m['reason']=='RAW_HOLD_INCOMPLETE' and m['cue_s']>0
        assert not trial['analysis']['motion']['usable']
