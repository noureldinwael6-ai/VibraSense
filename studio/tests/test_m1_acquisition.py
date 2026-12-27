"""M1 regression checks. All instruments and accepted releases here are isolated software fixtures."""
import csv
import io
import json
import threading
import time
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import acquisition,device,science,storage
from app.server import app
from engines.v6.protocol import Link,ProtocolError
from m1_port import BufferedPort,ROOT,archived_release


@pytest.fixture
def lab(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()
    port=BufferedPort()
    monkeypatch.setattr(device,'open_port',lambda name:port)
    host=device.DeviceManager()
    host.connect('FAKE')
    yield host,port
    port.pause.set()
    host.owner.shutdown(wait=True)
    host.analysis.shutdown(wait=True)


def experiment(kind='unknown',**options):
    data=dict(name='M1 isolated software fixture',kind=kind,density=998,release_mm=12)
    if kind=='known':
        data.update(reference_cp=1.,reference_source='Synthetic test standard')
    return storage.create_experiment(dict(data,**options))['id']


def prepare(host,eid,enhanced=False):
    host.capture_reference('EQ',12,eid)
    if enhanced:
        host.capture_reference('NEG',12,eid)
        host.capture_reference('RETURN',12,eid)
    host.capture_reference('STRETCH',12,eid)


def finish(host):
    host.owner.submit(lambda:None).result(timeout=12)
    return host.state()


def release(host,eid,enhanced=False):
    prepare(host,eid,enhanced)
    host.start_capture(eid)
    state=finish(host)
    assert state['phase']=='connected',state['last_error']
    return storage.get_trial(state['last_trial'])


@pytest.mark.parametrize('version,enhanced',[('5.0',False),('5.1',False),('5.1',True)])
def test_packaged_vs5_recording_and_lcd_fallback(lab,version,enhanced):
    host,port=lab
    host.disconnect()
    port.version=version
    port.enhanced=enhanced
    port.commands.clear()
    st=host.connect('FAKE')
    assert ('NEG' in st['identity']['capabilities'])==enhanced
    eid=experiment('blind',enhanced=enhanced)
    trial=release(host,eid,enhanced)
    assert trial['accepted'] and trial['analysis']['temperature_c']==25
    assert not science._trainset('prototype-1')
    assert len(port.threads)==1
    screens=[cmd[1] for cmd in port.commands if cmd[0]=='UI']
    if version=='5.0':
        assert not screens
    elif enhanced:
        assert screens[-3:]==['DOWNLOAD','ANALYZE','ACCEPT']
    else:
        assert screens[-1]=='REVIEW'
    assert not any(cmd[0] in ('RESET','REINIT','RESULT') for cmd in port.commands)
    with open(trial['folder']+'/metadata.json') as f:
        meta=json.load(f)
    assert ('negative' in meta)==enhanced and len(meta['blocks'])==53
    assert meta['blocks'][-1]['count']==21


@pytest.mark.parametrize('version',['5.0','5.1'])
def test_recorded_water_through_reconstructed_frames(version,tmp_path):
    port=BufferedPort(version)
    with (ROOT/'reference_data/water_batch1_last.csv').open() as src:
        water=list(csv.DictReader(src))
    # Retain original counts, timestamps and status. Physical VS5 frames were unavailable.
    port.rows=[(i,1000*int(r['t_ms']),int(r['bx']),int(r['by']),int(r['bz']),
                int(r['status']),int(bool(int(r['status'])&1))) for i,r in enumerate(water)]
    link=Link(port)
    assert link.hello()['firmware']==version
    _,rows=link.download(tmp_path,expected_id=port.cid)
    assert rows==port.rows


@pytest.mark.parametrize('fault',['duplicate','wrong_id','wrong_meta'])
def test_reject_cross_capture_and_duplicate_frames(tmp_path,fault):
    port=BufferedPort()
    port.fault=fault
    with pytest.raises(ProtocolError):
        Link(port).download(tmp_path,expected_id=port.cid)
    assert not (tmp_path/'raw.csv').exists()
    assert sum(cmd[0]=='GET' for cmd in port.commands)==(0 if fault=='wrong_meta' else 3)


def test_timeout_busy_and_wrong_firmware(lab,monkeypatch):
    host,port=lab
    with pytest.raises(ProtocolError,match='No complete'):
        Link(port).line(time.monotonic())
    host.disconnect()
    port.version='1.3'
    with pytest.raises(ValueError,match='Wrong firmware'):
        host.connect('FAKE')
    def occupied(_):
        raise PermissionError('busy port')
    monkeypatch.setattr(device,'open_port',occupied)
    with pytest.raises(ValueError,match='busy'):
        host.connect('FAKE')
    assert not host.state()['connected']


def test_restart_interrupted_transfer_and_idempotent_recovery(lab):
    host,port=lab
    eid=experiment()
    prepare(host,eid)
    port.fault='interrupted'
    host.start_capture(eid)
    assert finish(host)['phase']=='capture_failed'
    assert len(science.summarize_experiment(eid)['incomplete_transfers'])==1
    partial=next(storage.run_folder(eid).rglob('raw_partial.csv'))
    original=partial.read_bytes()
    assert len(original.splitlines())==41
    host.disconnect()
    port.fault=None
    restarted=device.DeviceManager()
    try:
        assert restarted.connect('FAKE')['can_recover']
        with pytest.raises(ValueError,match='original experiment'):
            restarted.recover(experiment())
        with pytest.raises(ValueError,match='Recover'):
            prepare(restarted,eid)
        restarted.recover(eid)
        assert finish(restarted)['phase']=='connected'
        assert restarted.recover(eid)['status']=='already_saved'
        summary=science.summarize_experiment(eid)
        assert summary['accepted']==summary['attempts']==1
        assert partial.read_bytes()==original
        assert not summary['incomplete_transfers']
    finally:
        restarted.owner.shutdown()
        restarted.analysis.shutdown()


def test_reboot_during_capture_and_stale_references(lab):
    host,port=lab
    eid=experiment()
    prepare(host,eid)
    host.disconnect()
    host.connect('FAKE')
    with pytest.raises(ValueError,match='fresh'):
        host.start_capture(eid)
    prepare(host,eid)
    port.fault='reboot'
    host.start_capture(eid)
    assert 'restarted' in finish(host)['last_error']
    assert not storage.list_trials(eid)


def test_cannot_mix_setup_stroke_or_missing_negative(lab):
    host,port=lab
    eid=experiment(enhanced=True)
    host.capture_reference('EQ',12,eid)
    with pytest.raises(ValueError):
        host.capture_reference('STRETCH',12,eid)
    host.capture_reference('NEG',12,eid)
    host.capture_reference('RETURN',12,eid)
    with pytest.raises(ValueError,match='equal'):
        host.capture_reference('STRETCH',12.1,eid)
    host.reset_step()
    with pytest.raises(ValueError):
        prepare(host,experiment(release_mm=35))
    prepare(host,eid,True)
    storage.set_apparatus({'k':9})
    with pytest.raises(ValueError,match='apparatus'):
        host.start_capture(eid)


def test_missing_peripherals_and_temperature_provenance(lab):
    host,port=lab
    port.lcd=port.sensor=False
    port.meta.update(temp_start=85,temp_end=-999)
    report=host.diagnostics()
    assert not report['ready_for_raw_capture']
    assert report['telemetry']['temp'] is None
    assert next(c for c in report['checks'] if c['code']=='lcd')['status']=='warning'
    port.sensor=True
    trial=release(host,experiment('known',temperature=25))
    assert trial['temperature'] is None and not trial['accepted']
    assert not science._trainset('prototype-1')


@pytest.mark.parametrize('step',['EQ','NEG','RETURN','STRETCH'])
def test_cancel_reference_steps_expires_holds(lab,step):
    host,_=lab
    eid=experiment(enhanced=True)
    for op in ('EQ','NEG','RETURN','STRETCH'):
        host.capture_reference(op,12,eid)
        if op==step:
            break
    host.cancel()
    with pytest.raises(ValueError,match='fresh'):
        host.start_capture(eid)


@pytest.mark.parametrize('phase',['capturing','downloading','analyzing'])
def test_cancel_during_worker_phases(lab,phase,monkeypatch):
    host,port=lab
    eid=experiment()
    prepare(host,eid)
    if phase=='capturing':
        port.fault='hold'
    elif phase=='downloading':
        port.fault='pause'
    else:
        original=acquisition.analyze
        def slow(*args):
            port.transfer.set()
            port.pause.wait(3)
            return original(*args)
        monkeypatch.setattr(acquisition,'analyze',slow)
    host.start_capture(eid)
    if phase!='capturing':
        assert port.transfer.wait(3)
    assert host.poll()['phase']==phase
    with pytest.raises(ValueError):
        host.disconnect()
    host.cancel()
    port.pause.set()
    finish(host)
    summary=science.summarize_experiment(eid)
    assert not summary['accepted']
    if phase=='downloading':
        assert summary['incomplete_transfers']
        port.fault=None
        host.recover(eid)
        finish(host)
        assert not science.summarize_experiment(eid)['accepted']
    else:
        assert 'Stopped' in summary['trials'][0]['reason']


def test_five_plus_rejection_persist_export_and_review(lab):
    host,port=lab
    eid=experiment('known')
    port.fault='clipping'
    assert not release(host,eid)['accepted']
    port.fault=None
    for index in range(5):
        assert release(host,eid)['accepted']
        assert science.summarize_experiment(eid)['accepted']==index+1
    storage.init()
    summary=science.summarize_experiment(eid)
    assert summary['complete'] and summary['attempts']==6
    assert storage.list_experiments()[0]['accepted_count']==5
    client=TestClient(app)
    result=client.get('/api/experiments/'+eid+'/export')
    with zipfile.ZipFile(io.BytesIO(result.content)) as z:
        assert z.testzip() is None
        assert json.loads(z.read('experiment_summary.json'))['accepted']==5
        assert all(t['id']+'/raw.csv' in z.namelist() for t in summary['trials'])
    storage.set_trial_acceptance(summary['trials'][-1]['id'],False,'Manual rejection')
    assert storage.get_experiment(eid)['status']=='in_progress'


def test_full_time_slow_relaxation_and_truncated_tail():
    meta,rows=archived_release()
    e={'method':'direct','kind':'air','metadata':{'release_mm':12}}
    for slow,qualified in ((.32,True),(.09,False)):
        waveform=[]
        for i,row in enumerate(rows):
            t=max(0,(i-100)*.01)
            y=(4*np.exp(-slow*t)-slow*np.exp(-4*t))/(4-slow)
            xyz=[round(b+y*(h-b)) for b,h in zip(meta['eq'],meta['held'])]
            waveform.append((*row[:2],*xyz,1,1))
        f,_,accepted,reason=acquisition.analyze(e,meta,waveform,'physical')
        assert not f['period_s']
        assert f['relaxation']['slow_per_s']==pytest.approx(slow,abs=.025)
        assert accepted==qualified,reason
        if not qualified:
            assert f['E5_signal_s'] is None


def test_true_freshness_and_timestamp_diagnostics():
    _,rows=archived_release()
    rows[5]=(*rows[5][:5],0,1)
    rows[6]=(*rows[6][:5],2,3)
    rows[7]=(10,rows[6][1],*rows[7][2:])
    stats=acquisition.timing(rows)
    assert stats['timestamp_errors']==stats['sequence_errors']==1
    assert stats['fresh_hz'] is None and stats['stale']==stats['overflow']==1
    assert stats['fresh']==len(rows)-2


@pytest.mark.parametrize('bad',[{'density_unit':'g/ml'},{'density_uncertainty':-1},{'post_seconds':21},
                                {'release_mm':3},{'temperature':float('nan')}])
def test_invalid_condition_inputs(lab,bad):
    with pytest.raises(ValueError):
        experiment(**bad)


@pytest.mark.parametrize('fault',['changed_prefix','changed_temperature','new_boot'])
def test_recovery_fails_closed_on_inconsistent_source(lab,fault):
    host,port=lab
    eid=experiment()
    prepare(host,eid)
    port.fault='interrupted'
    host.start_capture(eid)
    assert finish(host)['phase']=='capture_failed'
    port.fault=None
    host.disconnect()
    if fault=='changed_prefix':
        row=port.rows[10]
        port.rows[10]=(*row[:2],row[2]+1,*row[3:])
    elif fault=='changed_temperature':
        port.meta['temp_start']+=1
    else:
        port.boot+=1
    host.connect('FAKE')
    if fault=='new_boot':
        with pytest.raises(ValueError,match='identity changed'):
            host.recover(eid)
    else:
        host.recover(eid)
        assert finish(host)['phase']=='capture_failed'
    assert not storage.list_trials(eid)
    assert next(storage.run_folder(eid).rglob('raw_partial.csv')).stat().st_size>0


def test_bad_recording_timebase_is_archived_and_retest_allowed(lab):
    host,port=lab
    eid=experiment('air')
    row=port.rows[80]
    port.rows[80]=(row[0],port.rows[79][1],*row[2:])
    trial=release(host,eid)
    assert not trial['accepted'] and trial['features']['timing']['timestamp_errors']==1
    assert not trial['analysis']['chart'] and not host.state()['can_recover']
    port.rows[80]=row
    assert release(host,eid)['accepted']


def test_supported_windows_and_fresh_references_after_sensor_loss(lab):
    host,port=lab
    eid=experiment(post_seconds=15)
    prepare(host,eid)
    port.sensor=False
    assert host.poll(force=True)['next_reference']=='EQ'
    port.sensor=True
    port.rows=port.rows[:port.meta['onset']+1501]
    assert release(host,eid)['accepted']
    assert ('ARM','15') in port.commands
    host.disconnect()
    port.enhanced=False
    host.connect('FAKE')
    with pytest.raises(ValueError,match='fixed'):
        prepare(host,experiment(post_seconds=10))


def test_unbound_recovery_diagnostic_only(lab):
    host,port=lab
    port.stage='DONE'
    eid=experiment()
    host.recover(eid)
    trial=storage.get_trial(finish(host)['last_trial'])
    assert not trial['accepted'] and 'Diagnostic' in trial['reason']


def test_reference_requires_actual_distance_and_demo_cannot_calibrate(lab,monkeypatch):
    host,_=lab
    monkeypatch.setattr('app.server.DEVICE',host)
    client=TestClient(app)
    host.connect('DEMO')
    assert client.post('/api/reference',json={'step':'STRETCH'}).status_code==400
    response=client.post('/api/calibration/point',json={'source':'demo'})
    assert response.status_code==400 and 'Practice' in response.json()['detail']
