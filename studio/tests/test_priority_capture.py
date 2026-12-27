"""Offline only. Exercise the actual owner and a compiled desktop sketch."""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest
from fastapi.testclient import TestClient
from test_m1_acquisition import lab,experiment,release,app,storage
from app import device,hold
from engines.v6.protocol import DeviceError, Link


def test_settle_owner_and_same_boot_retry(lab,monkeypatch):
    host,port=lab
    eid=experiment()
    host.capture_reference('EQ',12,eid)
    real=host.link.reference
    failures=['STALE:Z:17990:18000:300:230:80:0']
    def read(*args):
        if failures:raise DeviceError(failures.pop())
        return real(*args)
    monkeypatch.setattr(host.link,'reference',read)
    host.capture_reference('STRETCH',12,eid)
    assert host.next_reference=='ARM' and sum(c[0]=='EQ' for c in port.commands)==1
    assert len(port.threads)==1


def test_cancel_and_restart(lab,monkeypatch):
    host,port=lab
    eid=experiment()
    host.capture_reference('EQ',12,eid)
    host.identity['capabilities'].append('HOLD1')
    original=host.link.request
    def window(op,*a,**kw):
        if op!='HOLD1':return original(op,*a,**kw)
        host.hold_cancel.set()
        return ['WAIT_1_SECOND:X:11:25:103:0:26:0']
    monkeypatch.setattr(host.link,'request',window)
    with pytest.raises(hold.HoldRejected,match='cancelled'):
        host.capture_reference('STRETCH',12,eid)
    assert host.next_reference=='STRETCH' and not host.hold_status['active']
    port.boot+=1
    with pytest.raises(device.SessionChanged):host.capture_reference('STRETCH',12,eid)
    assert not host.refs and not any(c[0]=='STRETCH' for c in port.commands)


def test_invalid_hold_detail(lab,monkeypatch):
    host,port=lab
    eid=experiment()
    host.capture_reference('EQ',12,eid)
    def clipped(*a):raise DeviceError('DIGITAL_RAIL:Y:700:32768:180:180:80:1')
    monkeypatch.setattr(host.link,'reference',clipped)
    with pytest.raises(hold.HoldRejected,match='Y latest 700, absolute peak 32768 counts .180 ms'):
        host.capture_reference('STRETCH',12,eid)
    assert host.next_reference=='STRETCH' and host.refs['eq']


def test_export_every_tick(lab):
    host,port=lab
    eid=experiment()
    trial=release(host,eid)
    data=TestClient(app).get('/api/experiments/'+eid+'/export').content
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        rows=list(csv.reader(io.StringIO(z.read(trial['id']+'/raw.csv').decode())))[1:]
        assert [tuple(map(int,row)) for row in rows]==list(map(tuple,port.rows))
        print('Exact raw export',len(rows),'rows including pre-trigger')


def test_compiled_sketch():
    exe=os.getenv('VS_DESKTOP_SKETCH')
    if not exe:pytest.skip('Build tools/m8/raw_firmware.cpp first.')
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools/m8'))
    from check_raw_firmware import Pipe
    with subprocess.Popen([exe],stdin=subprocess.PIPE,stdout=subprocess.PIPE) as process:
        try:
            p=Pipe(process)
            link=Link(p)
            assert 'HOLD1' in link.hello()['capabilities']
            def feed(z,n=80,flag=1):
                p.write(f'?{flag} 6 20 -30 {z}\n'.encode())
                p.write(f'!{n}\n'.encode())
            def check(reason):
                token=link.request('HOLD1',expect='HOLD1')[0]
                assert hold.describe(token)[0]==reason,token
                return token
            feed(18000,1)
            feed(17990,79)
            assert 'Z:17990:18000:790:' in check('FIELD_ADVISORY')
            for flag,z,cause in [(0,0,'STALE'),(-1,0,'I2C_ERROR'),(3,120,'OVERFLOW'),
                                 (1,-32768,'DIGITAL_RAIL'),(1,17000,'HOLD_STILL')]:
                feed(17990)
                feed(z,1,flag)
                check(cause)
            for reason in ['EARLY_RELEASE','NO_RELEASE','CANCELLED','COMPLETE']:
                feed(-4000)
                link.reference('EQ')
                feed(-6200)
                link.reference('STRETCH',12)
                feed(-6200)
                link.arm(10)
                if reason=='CANCELLED':link.request('CANCEL')
                elif reason=='NO_RELEASE':feed(-6200,1050)
                else:
                    if reason=='COMPLETE':feed(-6200,60)
                    feed(-4100,1010 if reason=='COMPLETE' else 5)
                st=link.status()
                assert st['state']=='DONE' and st['reason']==reason and st['count']>=80,st
                print(reason,st['count'],'rows')
                link.request('RESET')
        finally:
            process.stdin.close()
            process.wait(timeout=4)
