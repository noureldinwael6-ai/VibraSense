"""M8.1A checks use the real serial owner and parser with a software VS5 port only."""
from concurrent.futures import ThreadPoolExecutor
import errno
import threading
import time

import pytest
from app import device, storage
from engines.v6.protocol import CompatibilityError, Link, ProtocolError
from m1_port import BufferedPort
from test_m1_acquisition import experiment, finish, prepare


class Port(BufferedPort):
    def __init__(self):
        super().__init__()
        self.opens = self.closes = 0
        self.faults = []
        self.read_started = threading.Event()
        self.resume = threading.Event()
        self.after_arm = []
        self.arm_reply_lost = False

    def open(self, name):
        assert name == 'TEST_ONLY'
        self.opens += 1
        return self

    def close(self):
        self.closes += 1
        super().close()

    def write(self, data):
        size = super().write(data)
        command = self.commands[-1][0]
        if command == 'ARM':
            self.faults.extend(self.after_arm)
            if self.arm_reply_lost:
                self.buffer.clear()
                raise ProtocolError('lost ARM acknowledgement')
        if command=='STATUS' and self.faults:
            fault = self.faults.pop(0)
            if isinstance(fault, Exception):
                self.buffer.clear()
                raise fault
            if fault=='pause':
                self.read_started.set()
                assert self.resume.wait(5)
            elif fault=='reboot':
                self.boot += 1
            elif fault=='banner':
                self.buffer[:0]=b'VIBRASENSE5 READY 115200\r\n'
            elif fault=='bad':
                self.buffer[:] = self.buffer.replace(b'|STATUS|', b'|STATUS|broken|')
            elif fault=='number':
                self.buffer[:] = self.buffer.replace(b'|535|',b'|n/a|')
            else:
                raise AssertionError(fault)
        return size

    def n(self, op):
        return sum(cmd[0]==op for cmd in self.commands)


@pytest.fixture
def rig(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()
    port=Port()
    monkeypatch.setattr(device,'open_port',port.open)
    host=device.DeviceManager()
    try:
        yield host,port
    finally:
        port.resume.set()
        port.pause.set()
        host.owner.shutdown(wait=True)
        host.analysis.shutdown(wait=True)
        assert len(port.threads)<=1
        assert not any(cmd[0] in ('RESET','REINIT','RESULT') for cmd in port.commands)


def masked(s):
    assert s['device']['xyz'] is None and s['device']['temp'] is None
    assert s['device']['valid'] is None and s['device']['position'] is None
    assert s['poll_rate_hz'] is None and s['sensor_noise_counts'] is None


@pytest.mark.parametrize('fault',['bad','number',ProtocolError('reply timeout'),OSError('ambiguous transport fault')])
def test_transient_poll_retains_unsaved_buffer(rig,fault):
    host,p=rig
    p.stage='DONE'
    initial=host.connect('TEST_ONLY')
    assert initial['can_recover']
    p.faults.append(fault)
    missed=host.poll(force=True)
    assert missed['connected'] and missed['connection_state']=='recovering'
    assert missed['can_recover'] and missed['device']['capture_id']==p.cid
    assert missed['status_stale'] and missed['status_failures']==1
    masked(missed)
    assert host.connect('TEST_ONLY')['connected']
    assert p.n('STATUS')==2 and p.opens==1 and p.closes==0
    fresh=host.poll(force=True)
    assert fresh['connection_state']=='connected' and fresh['status_failures']==0
    assert fresh['can_recover'] and fresh['device']['capture_id']==p.cid
    assert fresh['device']['xyz']==[535,4068,4457] and not fresh['status_stale']
    assert p.opens==1 and p.closes==0
    assert not any(p.n(op) for op in ('GET','ARM','UI','EQ'))


def test_repeated_failures_age_and_bounded_backoff(rig):
    host,p=rig
    host.connect('TEST_ONLY')
    host.last_poll-=3
    aged=host.state()
    assert aged['connection_state']=='stale'
    masked(aged)
    p.faults=['bad']*6
    for n in range(1,7):
        s=host.poll(force=True)
        assert s['connection_state']==('recovering' if n<3 else 'stale')
        assert s['status_failures']==n
        assert 0 < host.next_poll-time.monotonic() <= 3
        masked(host.poll())
        assert p.n('STATUS')==1+n
    host.next_poll=0
    assert host.poll()['connection_state']=='connected'
    assert p.opens==1 and p.closes==0


def test_first_status_missed_without_reopening(rig):
    host,p=rig
    p.faults=['bad']
    s=host.connect('TEST_ONLY')
    assert s['connection_state']=='recovering' and s['identity']['boot_id']=='31'
    assert host.poll(force=True)['connection_state']=='connected'
    assert p.opens==1 and not p.closes


def test_overlapping_forced_and_normal_polls_share_future(rig):
    host,p=rig
    host.connect('TEST_ONLY')
    host.next_poll=0
    p.faults=['pause']
    with ThreadPoolExecutor(max_workers=8) as clients:
        requests=[clients.submit(host.poll,True)]
        assert p.read_started.wait(2)
        requests.extend(clients.submit(host.poll,bool(i%2)) for i in range(7))
        time.sleep(.1)
        assert p.n('STATUS')==2
        p.resume.set()
        assert all(f.result(3)['connected'] for f in requests)
    assert p.n('STATUS')==2


def test_removal_and_explicit_disconnect(rig):
    host,p=rig
    p.stage='DONE'
    host.connect('TEST_ONLY')
    p.faults=[OSError(errno.ENODEV,'port removed')]
    lost=host.poll(force=True)
    assert lost['connection_state']=='disconnected' and lost['connection_issue']=='port_removed'
    assert lost['device']['capture_id']==p.cid and not lost['can_recover']
    masked(lost)
    assert not host.poll(force=True)['connected']
    assert (p.opens,p.closes)==(1,1)
    assert host.connect('TEST_ONLY')['can_recover']
    s=host.disconnect()
    assert not s['connected'] and not s['connection_issue'] and not s['identity']
    assert p.closes==2


def test_sensor_loss_is_not_a_link_fault(rig):
    host,p=rig
    host.connect('TEST_ONLY')
    prepare(host,experiment())
    p.sensor=False
    s=host.poll(force=True)
    assert s['connection_state']=='connected' and s['sensor_state']=='sensor_fault'
    assert s['device']['xyz'] is None and s['next_reference']=='EQ'
    assert not host.diagnostics()['ready_for_raw_capture']
    p.sensor=True
    assert host.poll(force=True)['sensor_state']=='ready'
    assert not p.closes


@pytest.mark.parametrize('enhanced',[True,False])
def test_restart_invalidates_holds_before_arm(rig,enhanced):
    host,p=rig
    p.enhanced=enhanced
    host.connect('TEST_ONLY')
    eid=experiment()
    prepare(host,eid)
    p.faults=['reboot' if enhanced else 'banner']
    with pytest.raises(ProtocolError,match='restarted'):
        host.start_capture(eid)
    assert not host.refs and not p.n('ARM')
    assert host.state()['connection_event']=='board_restarted'
    fresh=host.poll(force=True)
    assert fresh['next_reference']=='EQ' and fresh['connected']
    assert fresh['identity'].get('boot_id')==('32' if enhanced else None)
    assert (p.opens,p.closes)==(1,0)


def test_busy_worker_retries_status_without_rearming(rig):
    host,p=rig
    host.connect('TEST_ONLY')
    eid=experiment()
    prepare(host,eid)
    p.after_arm=['bad','pause']
    host.start_capture(eid)
    assert p.read_started.wait(3)
    count=p.n('STATUS')
    busy=host.poll(force=True)
    assert busy['busy'] and busy['connection_state']=='busy'
    assert busy['pending_capture_id']==p.cid
    masked(busy)
    assert p.n('STATUS')==count
    p.resume.set()
    done=finish(host)
    assert done['last_trial'] and p.n('ARM')==1 and p.opens==1 and not p.closes


@pytest.mark.parametrize('faults',[['bad']*4,['reboot']])
def test_worker_preserves_journal_and_stops_before_download(rig,faults):
    host,p=rig
    host.connect('TEST_ONLY')
    eid=experiment()
    prepare(host,eid)
    p.after_arm=faults
    n=p.n('STATUS')
    host.start_capture(eid)
    result=finish(host)
    assert result['phase']=='capture_failed'
    assert result['pending_capture_id']==p.cid
    assert list(device.acquisition.pending(p.cid))
    assert not p.n('GET') and p.n('ARM')==1 and p.n('STATUS')-n<=4
    p.faults.clear()
    assert host.poll(force=True)['can_recover']
    if faults==['reboot']:
        with pytest.raises(ValueError,match='identity changed'):
            host.recover(eid)
    else:
        host.recover(eid)
        assert finish(host)['last_trial']
    assert p.n('ARM')==1


def test_lost_arm_ack_never_replayed(rig):
    host,p=rig
    host.connect('TEST_ONLY')
    eid=experiment()
    prepare(host,eid)
    p.arm_reply_lost=True
    with pytest.raises(ProtocolError,match='acknowledgement'):
        host.start_capture(eid)
    assert host.poll(force=True)['can_recover']
    with pytest.raises(ValueError,match='fresh'):
        host.start_capture(eid)
    assert p.n('ARM')==1 and not p.n('GET')


@pytest.mark.parametrize('version',['5.4','1.3'])
def test_protocol_reports_actual_and_supported_firmware(rig,version):
    host,p=rig
    p.version=version
    with pytest.raises(ValueError,match='VS'+version+r'.*VS5\.0 or VS5\.1'):
        host.connect('TEST_ONLY')
    assert not host.state()['connected']
    assert p.commands==[('HELLO',)] and p.closes==1


def test_actual_legacy_framing():
    p=Port()
    p.buffer.extend(b'VS1,S,old-stream\n')
    with pytest.raises(CompatibilityError,match='VS1 traffic'):
        Link(p).hello()
    assert p.commands==[('HELLO',)]


def test_missing_caps_keeps_legacy_51(rig):
    host,p=rig
    p.enhanced=False
    s=host.connect('TEST_ONLY')
    assert s['identity']['capabilities']==[] and 'boot_id' not in s['identity']
    assert host.poll(force=True)['connected'] and p.n('CAPS')==1


def test_external_recording_stays_busy_until_done(rig):
    host,p=rig
    p.stage='RECORDING'
    busy=host.connect('TEST_ONLY')
    assert busy['connection_state']=='busy' and not busy['busy']
    masked(busy)
    with pytest.raises(ValueError,match='recording'):
        host.snapshot(4)
    with pytest.raises(ValueError,match='Disconnect explicitly'):
        host.connect('DEMO')
    p.stage='DONE'
    fresh=host.poll(force=True)
    assert fresh['can_recover'] and fresh['connection_state']=='connected'
    assert not p.n('ARM') and not p.n('UI') and not p.closes


def test_reidentify_after_reboot_blocks_wrong_firmware(rig):
    host,p=rig
    host.connect('TEST_ONLY')
    p.faults=['reboot']
    assert host.poll(force=True)['connection_issue']=='board_restarted'
    p.version='5.4'
    incompatible=host.poll(force=True)
    assert incompatible['connection_issue']=='incompatible_protocol'
    assert 'VS5.4' in incompatible['connection_message']
    assert incompatible['status_stale'] and not incompatible['device']
    assert not host.diagnostics()['ready_for_raw_capture']
    p.version='5.1'
    fresh=host.poll(force=True)
    assert fresh['identity']['boot_id']=='32' and fresh['sensor_state']=='ready'
    assert (p.opens,p.closes)==(1,0)
    assert p.n('UI')==1 and not p.n('ARM')


def test_diagnostics_do_not_qualify_an_interrupted_status(rig):
    host,p=rig
    host.connect('TEST_ONLY')
    p.faults=['bad']
    result=host.diagnostics()
    assert result['mode']=='recovering' and not result['ready_for_raw_capture']
    assert not result['ready_for_viscosity_review'] and result['telemetry']['xyz'] is None
    assert result['last_restart'] is None
    assert not any(c['status']=='pass' for c in result['checks'] if c['code'] in ('boot','qmc','initialization'))
    assert all(c['detail']=='Current device status unavailable.' for c in result['checks']
               if c['code'] in ('lcd','temperature'))
    assert host.poll(force=True)['sensor_state']=='ready'


@pytest.mark.parametrize('enhanced', [True,False])
def test_diagnostics_keep_restart_observation_without_guessing_cause(rig,enhanced):
    host,p=rig
    p.enhanced=enhanced
    host.connect('TEST_ONLY')
    p.faults=['reboot' if enhanced else 'banner']
    report=host.diagnostics()
    assert report['mode']=='recovering' and not report['ready_for_raw_capture']
    event=report['last_restart']
    assert event['banner'] is not enhanced
    assert event['previous']==('31' if enhanced else None)
    assert event['observed']==('32' if enhanced else None)
    fresh=host.diagnostics()
    assert fresh['last_restart']==event
    boot=next(row for row in fresh['checks'] if row['code']=='boot')
    assert boot['status']=='warning' and 'Reset cause unknown' in boot['detail']
    assert ('31 to 32' if enhanced else 'startup banner received') in boot['detail']
    assert (p.opens,p.closes)==(1,0)
    host.disconnect()
    assert host.state()['last_restart'] is None


@pytest.mark.parametrize('valid,detail',[(0,'No fresh conversion'),(2,'I²C read failure'),(3,'overflow')])
def test_diagnostics_distinguish_live_sensor_faults(rig,monkeypatch,valid,detail):
    host,p=rig
    host.connect('TEST_ONLY')
    original=p.write
    def write(data):
        size=original(data)
        if p.commands[-1][0]=='STATUS':
            fields=p.buffer.split(b'|')
            fields[15]=str(valid).encode()
            p.buffer[:]=b'|'.join(fields)
        return size
    monkeypatch.setattr(p,'write',write)
    report=host.diagnostics()
    qmc=next(row for row in report['checks'] if row['code']=='qmc')
    assert detail in qmc['detail'] and qmc['status']==('fail' if valid==2 else 'warning')
    assert ('electrical fault is only a possibility' in qmc['action'])==(valid==2)
    assert not report['ready_for_raw_capture'] and report['telemetry']['xyz'] is None
    assert report['last_restart'] is None
