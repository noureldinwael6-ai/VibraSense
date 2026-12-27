"""Priority release acceptance using a disposable Studio profile and no serial hardware."""
import csv
import io
import json
import os
from pathlib import Path
import zipfile
import pytest
from fastapi.testclient import TestClient
from app import firmware_update as fw,server,storage
from test_m1_acquisition import lab,experiment,release


@pytest.fixture
def package(monkeypatch):
    root=os.getenv('VS_UPDATE_FIXTURE')
    if not root:pytest.skip('Set VS_UPDATE_FIXTURE to the staged Firmware directory.')
    monkeypatch.setattr(fw,'ROOT',Path(root).resolve())
    monkeypatch.setattr(fw,'pending',None)
    fw.cancelled.clear()
    return fw.ROOT


def test_virtual_repeat_and_untouched_profile(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()
    a=server.release_cases()
    assert a==server.release_cases()
    assert a['report']['imported']==len(a['cases'])==3108
    assert len({(x['geometry_hypothesis'],x['case_id']) for x in a['cases']})==3108
    assert a['rig']['eligible_for_measured_calibration'] is False
    assert not storage.list_experiments()
    assert a['cases'][0]['true_mu_cP']==pytest.approx(.89273932)
    assert a['cases'][0]['fractional_cP']!=a['cases'][0]['energy_cP']
    print('Virtual only',a['cases'][0]['status'],a['cases'][0]['true_mu_cP'],a['cases'][0]['fractional_cP'])


def test_report_and_raw(lab):
    host,port=lab
    eid=experiment()
    release(host,eid)
    release(host,eid)
    data=TestClient(server.app).get('/api/experiments/'+eid+'/export').content
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        doc=json.loads(z.read('experiment_summary.json'))
        assert doc['accepted']==2 and doc['target']==5
        stats=doc['completion']['groups'][0]['statistics']
        assert all(s['repeatability_sem'] is not None for s in stats.values() if s['n']==2)
        rows=list(csv.DictReader(io.StringIO(z.read('decay_comparison.csv').decode('utf-8-sig'))))
        assert len(rows)==2 and rows[0]['temperature_C'] and rows[0]['D_magnetic_proxy_per_s']
        print('Decay report',rows[0]['D_magnetic_proxy_per_s'],rows[0]['FINAL4_observed_decay_per_s'])


def test_dry_run_restrictions(package,monkeypatch):
    monkeypatch.setattr(fw,'run_tool',lambda *_:pytest.fail('Dry run accessed hardware'))
    client=TestClient(server.app,base_url='http://127.0.0.1:8822')
    route='/api/release/firmware'
    assert client.post(route,json={'mode':'dry'}).status_code==403
    headers={'Origin':'http://127.0.0.1:8822','X-VibraSense':'local-update'}
    assert client.post(route,headers=headers,json={'mode':'dry'}).json()['uploaded'] is False
    assert client.post(route,headers=headers,json={'mode':'write','port':'COM77'}).status_code==400
    with pytest.raises(ValueError):fw.identify('Detected flash size: 8MB\nMAC: 00:00:00:00:00:00')
    with pytest.raises(ValueError):fw.layout(bytes(fw.END))
    monkeypatch.setitem(fw.PINS,'target.json','0'*64)
    with pytest.raises(ValueError,match='Incorrect firmware'):fw.dry_run()


@pytest.mark.parametrize('case',['cancel','pending','changed','success','wrong_version','tool_failure'])
def test_update_transaction(lab,package,monkeypatch,case):
    host,port=lab
    host.port='COM77'
    idle=dict(host.last_status,count=0,eq=False,stretch=False,temp_pending=False,state='IDLE')
    if case=='pending':idle.update(count=400,state='DONE')
    def observed(**kw):
        host._observe(idle)
        return idle
    monkeypatch.setattr(host,'_read_status',observed)
    calls=[]
    def tool(exe,name,op,*args):
        calls.append(op)
        assert name=='COM77' and host.busy and host.link is None
        if op=='flash-id':
            mac='99' if case=='changed' and len(calls)>2 else '00'
            return 'MAC: '+mac+':01:02:03:04:05\nDetected flash size: 4MB\n'
        if op=='read-flash':
            if case=='tool_failure':raise ValueError('Injected read error')
            raw=bytearray(fw.END)
            raw[fw.START]=0xe9
            for off,f in [(4096,'VibraSense7.ino.bootloader.bin'),(32768,'VibraSense7.ino.partitions.bin'),(57344,'boot_app0.bin')]:
                b=(package/'checks'/f).read_bytes()
                raw[off:off+len(b)]=b
            args[-1].write_bytes(raw)
        else:
            assert op=='write-flash' and args[0]=='0x10000' and args[1].name=='VibraSense7.ino.bin'
    monkeypatch.setattr(fw,'run_tool',tool)
    real=fw.DeviceManager.connect.__wrapped__
    def connect(h,p):
        real(h,p)
        h.identity['capabilities'].append('HOLD1')
        h.identity['capabilities'].append('HOLD2')
        if case!='wrong_version':h.identity['capabilities'].append('MOTION1')
    monkeypatch.setattr(fw.DeviceManager.connect,'__wrapped__',connect)
    if case in ('pending','tool_failure'):
        with pytest.raises(ValueError):fw.update(host,'COM77')
        assert not host.busy and not fw.writing and 'write-flash' not in calls
        return
    initial=fw.update(host,'COM77')
    assert not initial['uploaded']
    if case=='cancel':fw.stop()
    if case=='success':
        assert fw.update(host,'COM77',initial['token'])['uploaded']
    else:
        with pytest.raises(ValueError):fw.update(host,'COM77',initial['token'])
    assert ('write-flash' in calls)==(case in ('success','wrong_version'))
    assert not host.busy and not fw.writing and fw.pending is None
