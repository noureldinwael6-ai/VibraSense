"""M8.1C. Synthetic serial observations only. Never enumerate a physical port."""
import csv
import io
import json
import sqlite3
import zipfile

import pytest
from fastapi.testclient import TestClient
from app import acquisition, device, magnetic, raw_recording, server, storage
from engines.v6 import raw1
from engines.v6.protocol import ProtocolError, fnv
from raw1_port import RawPort
from test_m8_streaming import wait_for, finish

KEY=dict(boot_id=31,recording_id=1)
ROWS=[
    (0xffff0000,25010,-26001,1,1,1,6),
    (0xffff2710,0,0,0,4,0,0),
    (0xffff4e20,0,0,0,0,2,255),
    (0xffff7530,-13,25,0,1,2,3),
    (0xffff9c40,700,0,80,3,3,6),
    (0xffffc350,-32768,32767,9000,5,3,6),
    (0xffffea60,0,0,0,5,1,6),
    (0x1170,32765,-32765,92,1,1,6),
    (6000000,500,400,100,1,1,6),
]


class EvidencePort(RawPort):
    """Reuse the original framing fixture for control and add the negotiated MAG1/EVID1 replies."""
    def __init__(self):
        super().__init__()
        self.ctrl=29
        self.batch=ROWS
        self.outage=False
        self.sent=False

    def write(self,data):
        parts=data.decode().strip().split('|')
        if parts[2]!='RAW1' or parts[3] not in ('CONFIG','EVID1'):
            n=super().write(data)
            if parts[2]=='CAPS':
                self.buffer[:]=self.buffer.replace(b'|RAW1\n',b'|RAW1|EVID1\n')
            if parts[2]=='STATUS':
                self.buffer[:]=self.buffer.replace(b'|535|',b'|26321|')
            return n
        _,seq,_,op,boot,rid,ack,checksum=parts
        assert checksum==f"{fnv('|'.join(parts[:-1]).encode()):08x}"
        if op=='CONFIG':
            body=f'VS5|{seq}|MAG1|{boot}|{rid}|255|{self.ctrl}|0|1|4294900000|1|4294890000|24.0625'
        else:
            if self.outage and self.sent:
                raise OSError('Cable interruption')
            if not self.sent:
                self.rows.extend(self.batch)
                self.sent=True
            start=int(ack)
            assert self.first<=start<=self.offered
            self.first=start
            payload=b''.join(raw1.EVIDENCE.pack(*r) for r in self.rows[start:start+24])
            self.offered=max(self.offered,start+len(payload)//13)
            body=f'VS5|{seq}|EVID1|{boot}|{rid}|{self.mode}|{self.why}|{start}|{len(self.rows)}|{payload.hex()}'
        self.buffer.extend(f'{body}|{fnv(body.encode()):08x}\n'.encode())
        return len(data)


@pytest.fixture
def rig(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()
    port=EvidencePort()
    monkeypatch.setattr(device,'open_port',lambda name:port)
    host=device.DeviceManager()
    monkeypatch.setattr(server,'DEVICE',host)
    host.connect('TEST_ONLY')
    yield host,port,TestClient(server.app)
    host.stop.set()
    host.owner.shutdown(wait=True)
    host.analysis.shutdown(wait=True)
    assert len(port.threads)==1


def test_strong_reference_and_ruler_are_observations(rig):
    host,p,c=rig
    acquisition.check_reference([25002,-30000,32000,1,1,1])
    with pytest.raises(ValueError,match='rail'):
        acquisition.check_reference([32767,1,1,1,1,1])
    snap=host.snapshot(4)
    assert snap['xyz'][0]==26321 and snap['strong_field']
    checks=host.diagnostics()
    assert checks['ready_for_raw_capture'] and not checks['ready_for_viscosity_review']
    assert host.state()['device']['position']['z_mm'] is None
    assert host.state()['identity']['magnetometer']['odr_hz']==200


@pytest.mark.parametrize('i,flags,fresh',[
    (0,['STRONG_FIELD'],True),(1,['STALE','SKIPPED_CONVERSION'],False),
    (2,['STATUS_IO_ERROR'],False),(3,['AXIS_IO_ERROR'],False),
    (4,['OVERFLOW'],False),(5,['DIGITAL_RAIL','SKIPPED_CONVERSION'],False),
    (6,['SKIPPED_CONVERSION'],True),(7,['STRONG_FIELD'],True)])
def test_signed_counts_fault_classes(i,flags,fresh):
    obs=magnetic.describe(ROWS[i],{'configuration_matches':True})
    assert set(flags)<=set(obs['flags']) and obs['fresh']==fresh
    if i in (0,7):
        assert not obs['in_model_range'] and 'DIGITAL_RAIL' not in obs['flags']
    if i==3:
        assert obs['axes']==(-13,None,None) and obs['axis_bytes']=='f3ff19'


def test_register_guard_and_malformed_frames():
    def decoded(ctrl):
        fields=['31','1','255',str(ctrl),'0','1','5','0','0','-999.0000']
        msg='VS5|1|MAG1|'+'|'.join(fields)
        return raw1.settings(1,fields+[f'{fnv(msg.encode()):08x}'],31,1)
    cfg=decoded(29)
    assert (cfg['mode'],cfg['odr_hz'],cfg['osr'],cfg['range_gauss'])==('continuous',200,512,8)
    assert not cfg['identity_verified'] and cfg['temperature_read_us'] is None
    assert not decoded(25)['configuration_matches'] and decoded(25)['odr_hz']==100
    assert not decoded(0)['configuration_matches'] and decoded(0)['range_gauss']==2
    with pytest.raises(ProtocolError,match='checksum'):
        raw1.settings(1,['0']*11,31,1)
    body='VS5|8|EVID1|31|1|LIVE|RUN|0|1|'+raw1.EVIDENCE.pack(*ROWS[0][:-1],2).hex()
    fields=body.split('|')[3:]+[f'{fnv(body.encode()):08x}']
    with pytest.raises(ProtocolError,match='byte count'):
        raw1.decode(8,fields,'EVID1',31,1,0)


def test_evidence_markers_and_seals(rig):
    h,p,c=rig
    h.raw_start(31,1)
    wait_for(lambda:h.state()['raw']['saved']==len(ROWS))
    for label in ('EQUILIBRIUM','HOLD','RELEASE'):
        response=c.post('/api/raw/mark',json={**KEY,'label':label})
        assert response.status_code==200 and response.json()['preceding_tick_us']==6000000
    assert c.post('/api/raw/mark',json={**KEY,'label':'FAKE'}).status_code==400
    h.raw_stop(31,1)
    s=finish(h)
    assert s['phase']=='connected',s['last_error']
    assert c.post('/api/raw/mark',json={**KEY,'label':'HOLD'}).status_code==400
    assert c.get('/api/raw/archives').json()[0]['sealed']
    data=c.get('/api/raw/31/1/bundle')
    assert data.status_code==200
    with zipfile.ZipFile(io.BytesIO(data.content)) as z:
        assert z.testzip() is None
        meta=json.loads(z.read('metadata.json'))
        assert meta['session_complete'] and not meta['qualified'] and meta['layout']=='EVID1'
        assert meta['configuration']['temperature_raw_c']==24.0625
        assert meta['fresh_rows']==4 and meta['wraps']==1 and meta['rows']==len(ROWS)
        assert 'TIMING_DISCONTINUITY' in meta['loss_indicators']
        events=[json.loads(row) for row in z.read('events.jsonl').splitlines()]
        assert [e['label'] for e in events if e['kind']=='operator']==['EQUILIBRIUM','HOLD','RELEASE']
        assert any(e.get('label')=='OVERFLOW' and e['index']==4 for e in events)
        rows=list(csv.DictReader(io.StringIO(z.read('raw.csv').decode())))
    assert rows[0]['bx']=='25010' and rows[0]['by']=='-26001'
    assert rows[1]['bx']==rows[2]['qmc_status']==rows[3]['by']==''
    assert rows[6]['bx']=='0' and rows[6]['fresh_xyz']=='1'
    assert rows[3]['axis_bytes_le']=='f3ff19' and rows[5]['bx']=='-32768'
    assert rows[0]['temperature_c']=='24.0625'
    assert rows[-1]['temperature_state']=='STALE' and rows[-1]['temperature_c']==''
    path=raw_recording.directory(31,1)
    with sqlite3.connect(path/'journal.sqlite3') as db:
        with pytest.raises(sqlite3.IntegrityError,match='immutable'):
            db.execute('DELETE FROM packets')
    db.close()
    (path/'events.jsonl').write_text('tamper')
    assert c.get('/api/raw/31/1/bundle').status_code==400


def test_interrupted_preserves_prefix_and_resume(rig):
    h,p,c=rig
    p.outage=True
    h.raw_start(31,1)
    failed=finish(h)
    assert failed['phase']=='raw_interrupted'
    assert failed['raw']['incomplete']['unknown_tail']
    assert c.get('/api/raw/archives').json()[0]['partial']
    prefix=c.get('/api/raw/31/1/bundle?partial=true')
    assert prefix.status_code==200
    with zipfile.ZipFile(io.BytesIO(prefix.content)) as z:
        assert not json.loads(z.read('metadata.json'))['session_complete']
        original=z.read('raw.csv')
    p.outage=False
    h.raw_start(31,1,resume=True)
    h.raw_stop(31,1)
    assert finish(h)['phase']=='connected'
    assert original==c.get('/api/raw/31/1/csv').content
    assert p.starts==1 and p.first==len(ROWS)


def test_offline_power_loss_snapshot_does_not_mutate_journal(rig):
    h,p,c=rig
    p.outage=True
    h.raw_start(31,1)
    finish(h)
    h.disconnect()
    path=raw_recording.directory(31,1)/'journal.sqlite3'
    before=path.read_bytes()
    receipt=c.post('/api/raw/31/1/prefix',json={'power_lost':True}).json()
    assert 'OPERATOR_REPORTED_POWER_LOSS' in receipt['loss_indicators']
    assert receipt['rows']==len(ROWS) and receipt['unknown_tail']
    assert not receipt['transfer_complete'] and before==path.read_bytes()
    assert not (path.parent/'raw.csv').exists()


def test_config_change_never_merges_or_acknowledges(rig):
    h,p,c=rig
    p.outage=True
    h.raw_start(31,1)
    finish(h)
    p.outage=False
    p.ctrl=25
    h.raw_start(31,1,resume=True)
    failed=finish(h)
    assert 'configuration changed' in failed['last_error'] and p.first==0


def test_plateau_is_a_review_flag_not_overflow():
    check=magnetic.Plateau()
    for i in range(4):
        obs=magnetic.describe((10000*i,26000,50*i,-5,1,1,6),{'configuration_matches':True})
        assert check.observe(obs)==(i==3)
        assert 'OVERFLOW' not in obs['flags'] and obs['fresh']


def test_damaged_tail_can_only_export_verified_prefix(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    journal=raw_recording.Journal(31,1,'TEST_ONLY','5.1')
    for i in range(2):
        journal.append(raw1.Frame(31,1,'LIVE','RUN',i,i+1,raw1.SAMPLE.pack(i,0,0,0,0,0)))
    with journal.db:
        journal.db.execute("UPDATE packets SET sha='damaged' WHERE start=1")
    journal.close()
    with pytest.raises(ValueError,match='corruption'):
        raw_recording.Journal(31,1,'TEST_ONLY','5.1')
    receipt=raw_recording.recover_prefix(31,1,'INTERRUPTED_UNKNOWN_TAIL')
    assert receipt['rows']==1 and 'PACKET_DAMAGED_OR_MISSING' in receipt['loss_indicators']
    path=next(journal.folder.glob('incomplete/*/raw.csv'))
    with path.open() as f:
        row=next(csv.DictReader(f))
    assert row['bx']=='' and row['wire_bx']=='0' and row['fresh_xyz']=='0'


def test_out_of_scope_ruler_holdout_cannot_vanish():
    from app.m3.models import ruler_revision
    def point(i,z,role,x):
        # M8.3C requires one dated fit and independent checks, including the rejected field.
        return dict(id=str(i),session='fixture '+role,date='2026-12-14',role=role,
                    z=z,xyz=[x,0,0],sd=[1,1,1],uncertainty=.1)
    training=[point(i,i*10,'training',i*1000) for i in range(4)]
    holds=[point(4,5,'holdout',500),point(5,25,'holdout',2500)]
    _,normal=ruler_revision(training+holds)
    assert normal['passed']
    _,metrics=ruler_revision(training+holds+[point(6,15,'holdout',25000)])
    assert metrics['diagnostic_only']==['6'] and not metrics['passed']
