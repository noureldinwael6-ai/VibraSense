"""HOLD2 interoperability with the real sketch compiled against desktop peripherals."""
import json
import io
import zipfile
import math
import os
from pathlib import Path
import subprocess
import sys

import pytest

from app import acquisition, device, hold, storage
from fastapi.testclient import TestClient
from app.server import app
from engines.v6.protocol import ProtocolError, DeviceError
from test_m1_acquisition import experiment, lab

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'tools/m8'))
from check_raw_firmware import Pipe


@pytest.fixture
def sketch(lab, monkeypatch):
    exe=os.getenv('VS_DESKTOP_SKETCH')
    if not exe:
        pytest.skip('Requires tools/m8/raw_firmware.cpp')
    host,_=lab
    with subprocess.Popen([exe],stdin=subprocess.PIPE,stdout=subprocess.PIPE) as process:
        try:
            port=Pipe(process)
            monkeypatch.setattr(device,'open_port',lambda name:port)
            host.disconnect()
            host.connect('TEST-PIPE')
            assert 'HOLD2' in host.identity['capabilities']
            yield host,port
        finally:
            process.stdin.close()
            process.wait(timeout=4)


def feed(port, ys, z=8791):
    for i,y in enumerate(ys):
        port.write(f'?{5 if i%5 else 1} 6 607 {y} {z}\n'.encode())
        port.write(b'!1\n')


def stationary():
    # Constructed example, not recovered instrument data. The isolated dip
    # trips HOLD1's range test despite a stable centre.
    y=[3700+(i*7%15)-7 for i in range(80)]
    y[13],y[37],y[-1]=3715,3583,3705
    return y


def test_enhanced_30mm_with_overwrites(sketch,monkeypatch):
    host,port=sketch
    eid=experiment('known',enhanced=True,release_mm=30,post_seconds=10)
    request=host.link.request
    seen=[]
    def advance(op,*args,**kw):
        answer=request(op,*args,**kw)
        if op=='HOLD2' and args==('NEW',):
            seen.append(host.hold_status['step'])
            feed(port,stationary(),{'EQ':6800,'NEG':4800,'RETURN':6800,'STRETCH':8791,'ARM':8791}[seen[-1]])
        if op=='ARM':
            port.write(b'!60\n')
            port.write(b'?1 6 607 3700 6800\n')
            port.write(b'!1170\n')
        return answer
    monkeypatch.setattr(host.link,'request',advance)
    for step in ['EQ','NEG','RETURN','STRETCH']:
        result=host.capture_reference(step,30,eid)
        assert result['window_verified'] and not result['diagnostic_hold']
        window=host.refs['hold_windows'][step.lower()]
        assert window['overwrites']==64 and len(window['rows'])==80
        assert [row[2] for row in window['rows']]==stationary()
        assert abs(result['xyz'][1]-sum(stationary())/80)<.001
    assert host.next_reference=='ARM' and storage.get_experiment(eid)['metadata']['last_measured_mm']==30
    # Keep acquisition on the same desktop sketch, including its confirmed pretrigger.
    cid=host.start_capture(eid)['capture_id']
    host.owner.submit(lambda:None).result(timeout=40)
    assert host.last_trial, host.last_error
    result=TestClient(app).get('/api/experiments/'+eid+'/export')
    with zipfile.ZipFile(io.BytesIO(result.content)) as z:
        meta=json.loads(z.read(host.last_trial+'/metadata.json'))
        windows=meta['references']['hold_windows']
        assert set(windows)=={'eq','neg','return','stretch'}
        assert all(len(w['rows'])==80 for w in windows.values())
        assert len(z.read(host.last_trial+'/raw.csv').splitlines())==1142
        assert seen==['EQ','NEG','RETURN','STRETCH','ARM']
    assert meta['capture_id']==cid and meta['reason']=='COMPLETE' and meta['stretch_mm']==30
    print('PASS known-fluid 30 mm EQ/NEG/RETURN/STRETCH + ARM and release, 4 x 80 verified, 64 flags/window,',meta['count'],'capture rows')


def test_drift_motion_spike_and_stationary_noise(sketch):
    host,port=sketch
    for label,signal,reason in [
        ('ramp',[3660+i for i in range(80)],'HOLD_STILL'),
        ('swing',[3700+round(43*math.sin(i*.16)) for i in range(80)],'HOLD_STILL'),
        ('last step',[3700]*77+[3785]*3,'HOLD_STILL'),
        ('large spike',[3700]*38+[4000]+[3700]*41,'HOLD_STILL'),
        ('steady',stationary(),'READY')]:
        feed(port,signal)
        answer=host.link.request('HOLD2',expect='HOLD2')
        assert hold.describe(answer[0])[0]==reason,(label,answer)
        print(label,answer)
    feed(port,[3700+((i*37)%101)-50 for i in range(80)])
    code,_,noisy=hold.preview(host,True)
    assert code=='READY' and noisy


def test_complete_checksum_and_replay_guard(sketch,monkeypatch):
    host,port=sketch
    feed(port,stationary())
    values=host.link.reference('EQ')
    seq=host.link.seq
    receive=host.link.receive
    def corrupt(*args):
        k,fields=receive(*args)
        fields[-1]='ffffffff' if fields[-1]!='ffffffff' else '00000000'
        return k,fields
    with monkeypatch.context() as m:
        m.setattr(host.link,'receive',corrupt)
        with pytest.raises(ProtocolError,match='checksum'):
            hold.read_window(host.link,'31',values)
    host.link.seq=seq
    with pytest.raises(ProtocolError,match='identity'):
        hold.read_window(host.link,'32',values)
    host.link.seq=seq
    with pytest.raises(ProtocolError,match='disagree'):
        hold.read_window(host.link,'31',[values[0]+1,*values[1:]])


def test_failed_hold_does_not_save_distance(lab,monkeypatch):
    host,_=lab
    eid=experiment('known',enhanced=True,release_mm=30)
    host.capture_reference('EQ',30,eid)
    def reject(*args):
        raise DeviceError('HOLD_STILL:Y:3705:3715:658:658:80:64')
    monkeypatch.setattr(host.link,'reference',reject)
    monkeypatch.setattr(hold,'LIMIT',0)
    with pytest.raises(hold.HoldRejected,match='overwrite flags'):
        host.capture_reference('NEG',30,eid)
    assert 'last_measured_mm' not in storage.get_experiment(eid)['metadata']
    assert host.next_reference=='NEG' and 'eq' in host.refs


def test_noisy_reference_stays_diagnostic(lab):
    from test_m1_acquisition import release
    host,port=lab
    eid=experiment()
    trial=release(host,eid)
    assert trial['accepted']
    meta=json.loads((Path(trial['folder'])/'metadata.json').read_text())
    meta['references']['hold_windows']={'eq':{'sd_counts':[12,29,10]}}
    _,_,accepted,reason=acquisition.analyze(storage.get_experiment(eid),meta,port.rows,'physical')
    assert not accepted and 'High static reference noise' in reason
