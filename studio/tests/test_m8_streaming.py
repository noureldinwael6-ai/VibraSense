"""M8.1B end-to-end serial owner, checksummed framing and durable evidence."""
import csv
import json
import sqlite3
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from app import device, server, storage, raw_recording
from engines.v6.protocol import DeviceError, Link, ProtocolError
from engines.v6 import raw1
from raw1_port import RawPort


@pytest.fixture
def rig(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()
    port=RawPort()
    port.auto=12
    def open_port(name):
        assert name=='TEST_ONLY'
        return port
    monkeypatch.setattr(device,'open_port',open_port)
    host=device.DeviceManager()
    monkeypatch.setattr(server,'DEVICE',host)
    yield host,port
    if host.raw_active:
        host.stop.set()
    host.owner.shutdown(wait=True)
    host.analysis.shutdown(wait=True)
    assert len(port.threads)<=1
    assert not any(cmd[0] in ('RESET','REINIT','EQ','STRETCH','ARM','GET') for cmd in port.commands)


def wait_for(test):
    end=time.monotonic()+7
    while time.monotonic()<end:
        if test():
            return
        time.sleep(.01)
    raise AssertionError('Timed out waiting for RAW1')


def finish(host):
    wait_for(lambda:not host.busy)
    return host.state()


def start(host):
    s=host.connect('TEST_ONLY')
    assert s['raw']['state']=='IDLE' and 'RAW1' in s['identity']['capabilities']
    assert not s['device']['eq'] and not s['device']['stretch']
    return host.raw_start(31,1)


def read_csv():
    with (raw_recording.directory(31,1)/'raw.csv').open() as f:
        return list(csv.DictReader(f))


def assert_saved(port):
    folder=raw_recording.directory(31,1)
    meta=json.loads((folder/'metadata.json').read_text())
    rows=read_csv()
    assert meta['rows']==len(rows)==port.first==len(port.rows) and port.mode=='SAVED'
    assert not meta['qualified'] and meta['transfer_complete']
    assert meta['sha256']==raw_recording.file_hash(folder/'raw.csv')
    assert [int(row['index']) for row in rows]==list(range(len(rows)))
    assert [tuple(int(r[k]) for k in ('micros_u32','bx','by','bz','qmc_status','fresh_valid'))
            for r in rows]==port.rows
    return meta


def test_api_ungated_stop_durable_ack_rollover_and_backup(rig):
    host,p=rig
    client=TestClient(server.app)
    key=dict(boot_id=31,recording_id=1)
    host.connect('TEST_ONLY')
    def durable(end):
        db=raw_recording.directory(31,1)/'journal.sqlite3'
        with sqlite3.connect(db) as conn:
            assert conn.execute('select sum(length(payload)) from packets').fetchone()[0]//12>=end
        conn.close()
    p.on_ack=durable
    assert client.post('/api/raw/start',json=key).status_code==200
    assert client.post('/api/raw/start',json=key).status_code==200
    assert p.starts==1
    assert client.post('/api/raw/start',json={**key,'recording_id':2}).status_code==400
    assert client.post('/api/raw/stop',json={**key,'boot_id':32}).status_code==400
    wait_for(lambda:host.state()['raw']['saved']>=36)
    s=client.get('/api/status').json()
    assert s['busy'] and s['raw']['active'] and s['device']['xyz'] is None
    with pytest.raises(ValueError,match='active'):
        host.disconnect()
    assert client.post('/api/raw/stop',json=key).status_code==200
    assert finish(host)['phase']=='connected'
    meta=assert_saved(p)
    assert meta['operator_stopped'] and meta['end_reason']=='USER' and meta['invalid_rows']>0
    assert meta['wraps']==meta['timing_flags']==1
    rows=read_csv()
    assert rows[30]['timing']=='LONG_INTERVAL' and int(rows[30]['delta_us'])==30000
    assert int(rows[7]['t_us_unwrapped'])>2**32
    assert client.post('/api/raw/start',json=key).status_code==200 and p.starts==1
    path=raw_recording.directory(31,1)/'raw.csv'
    host.disconnect()
    assert host.connect('TEST_ONLY')['raw']['receipt']['sha256']==meta['sha256']
    assert client.get('/api/raw/31/1/csv').content==path.read_bytes()
    with zipfile.ZipFile(storage.backup_all()) as backup:
        assert backup.read(path.relative_to(storage.HOME).as_posix())==path.read_bytes()
    with storage.connect() as db:
        assert db.execute('select count(*) from trials').fetchone()[0]==0
    path.write_text('corrupt fixture')
    assert client.get('/api/raw/31/1/csv').status_code==400


@pytest.mark.parametrize('verb,problem',[('START','drop'),('PULL','corrupt'),('PULL','short'),
                                         ('PULL','gap'),('PULL','drop'),('STOP','drop'),('CLOSE','drop')])
def test_retry_replays_no_samples_or_starts(rig,verb,problem):
    host,p=rig
    p.faults[verb]=[problem]
    start(host)
    wait_for(lambda:host.state()['raw']['saved']>=24)
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    assert_saved(p)
    assert p.starts==1
    with sqlite3.connect(raw_recording.directory(31,1)/'journal.sqlite3') as conn:
        assert conn.execute("select count(*) from events where kind=?",('retry '+verb,)).fetchone()[0]==1


@pytest.mark.parametrize('problem',['corrupt','gap','wrong_id','offline'])
def test_interrupted_restart_and_resume_from_local_prefix(rig,problem):
    host,p=rig
    p.faults['PULL']=['',problem,problem,problem]
    start(host)
    failed=finish(host)
    assert failed['phase']=='raw_interrupted' and failed['raw']['saved']==12
    assert len(p.ops)<10 and p.first==12 and p.mode=='LIVE'
    assert not (raw_recording.directory(31,1)/'raw.csv').exists()
    p.faults.clear()
    p.produce(48)
    host.disconnect()
    pending=host.connect('TEST_ONLY')
    assert pending['raw']['state']=='LIVE'
    with pytest.raises(ValueError,match='untransferred'):
        host.raw_start(31,2)
    assert p.starts==1
    host.raw_start(31,1,resume=True)
    wait_for(lambda:host.state()['raw']['saved']>=60)
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    assert_saved(p)
    assert p.starts==1


def test_missing_and_corrupt_journal_refuse_ack(rig):
    host,p=rig
    p.faults['PULL']=['','offline']
    start(host)
    finish(host)
    assert p.first==12
    path=raw_recording.directory(31,1)/'journal.sqlite3'
    with sqlite3.connect(path) as conn:
        conn.execute("update packets set sha='bad'")
    conn.close()
    with pytest.raises(ValueError,match='corruption'):
        host.raw_start(31,1,resume=True)
    storage.HOME=storage.HOME/'empty'
    storage.init()
    with pytest.raises(ValueError,match='gap'):
        host.raw_start(31,1,resume=True)
    assert p.first==12 and p.mode=='LIVE' and p.starts==1


def test_buffer_full_stops_and_drains_exact_capacity(rig):
    host,p=rig
    p.auto=4000
    start(host)
    state=finish(host)
    assert state['phase']=='connected' and len(p.rows)==3200
    meta=assert_saved(p)
    assert meta['end_reason']=='FULL' and not meta['operator_stopped']
    assert max(b[2]-a[2] for a,b in zip(p.ops,p.ops[1:]))<=24


def test_long_recording_reuses_only_acknowledged_slots(rig):
    host,p=rig
    p.auto=25
    start(host)
    wait_for(lambda:host.state()['raw']['saved']>=3400)
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    assert assert_saved(p)['rows']>3200


def test_boot_change_and_unconfirmed_start(rig):
    host,p=rig
    p.faults['START']=['offline']
    host.connect('TEST_ONLY')
    with pytest.raises(ProtocolError,match='unconfirmed'):
        host.raw_start(31,1)
    assert p.mode=='LIVE' and p.starts==1
    assert host.poll(force=True)['raw']['recording_id']==1
    p.faults['PULL']=['','reboot']
    host.raw_start(31,1,resume=True)
    assert 'BOOT_CHANGED' in finish(host)['last_error']
    assert host.poll(force=True)['connection_issue']=='board_restarted'
    assert not any(op[0]=='CLOSE' for op in p.ops)
    with pytest.raises(ValueError,match='Boot changed'):
        host.raw_start(31,1,resume=True)


def test_disk_failure_withholds_ack(rig,monkeypatch):
    host,p=rig
    def fail(self,frame):
        raise OSError('disk full')
    monkeypatch.setattr(raw_recording.Journal,'append',fail)
    start(host)
    assert 'disk full' in finish(host)['last_error']
    assert p.first==0 and p.mode=='LIVE' and len(p.rows)==12


@pytest.mark.parametrize('version',['5.0','5.1'])
def test_legacy_unadvertised_keeps_buffer(rig,version):
    host,p=rig
    p.version=version
    p.advertise=False
    p.stage='DONE'
    state=host.connect('TEST_ONLY')
    assert state['raw'] is None and state['can_recover']
    with pytest.raises(ValueError,match='Legacy'):
        host.raw_start(31,1)
    assert not p.ops and host.poll(force=True)['can_recover']


def test_unsaved_legacy_capture_blocks_raw_start(rig):
    host,p=rig
    p.stage='DONE'
    host.connect('TEST_ONLY')
    with pytest.raises(ValueError,match='buffered capture'):
        host.raw_start(31,1)
    assert not p.starts and host.state()['can_recover']


def test_wire_idempotence_and_invalid_ack():
    p=RawPort()
    link=Link(p)
    for _ in range(2):
        raw1.exchange(link,'START',31,1)
    p.produce(40)
    with pytest.raises(DeviceError,match='PROTECTED'):
        raw1.exchange(link,'START',31,2)
    with pytest.raises(DeviceError,match='ACK_RANGE'):
        raw1.exchange(link,'PULL',31,1,40)
    assert raw1.exchange(link,'PULL',31,1,0).count==24
    assert p.first==0 and p.starts==1


def test_lost_terminal_ack_reconciles_archive(rig):
    host,p=rig
    p.faults['CLOSE']=['offline']
    start(host)
    wait_for(lambda:host.state()['raw']['saved']>=12)
    host.raw_stop(31,1)
    assert finish(host)['phase']=='raw_interrupted'
    before=assert_saved(p)
    assert host.poll(force=True)['raw']['state']=='SAVED'
    host.raw_start(31,1,resume=True)
    assert finish(host)['phase']=='connected'
    assert assert_saved(p)==before and p.starts==1


def test_duplicate_or_backward_clock_is_segmented(rig):
    host,p=rig
    p.auto=0
    start(host)
    p.produce(1)
    p.tick-=10000
    p.produce(1)
    p.tick-=20000
    p.produce(1)
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    assert assert_saved(p)['timing_flags']==2
    rows=read_csv()
    assert [r['segment'] for r in rows]==['0','1','2']
    assert all(r['timing']=='CLOCK_DISCONTINUITY' and not r['delta_us'] for r in rows[1:])
