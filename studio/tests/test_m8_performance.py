"""M8.1D export and receiver checks. Synthetic clocks and simulated serial ports only."""
import csv
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import statistics
import threading
import time

import pytest

from app import device, raw_recording, storage
from engines.v6 import raw1
from raw1_port import RawPort
from test_m8_sensor import EvidencePort, ROWS
from test_m8_streaming import finish, wait_for


@pytest.mark.skipif(os.environ.get('VIBRASENSE_M8_SKETCH_TEST') != '1',
                    reason='Requires the matching local ESP32 and desktop builds')
def test_compiled_sketch_to_verified_recording(tmp_path, monkeypatch):
    """Exercise the actual sketch parser, receiver, archive and diagnostics together."""
    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root/'tools/m8'))
    import check_raw_firmware
    import verify_firmware

    manifest = root/'evidence/m8/1d/firmware/manifest.json'
    assert verify_firmware.inspect(root/'.work/m81d-firmware') == json.loads(
        manifest.read_text(encoding='utf-8-sig'))
    exercise_archive(tmp_path, monkeypatch, check_raw_firmware.Pipe, check_raw_firmware.run)


@pytest.mark.skipif(not os.getenv('VS_DESKTOP_SKETCH'), reason='Requires the current desktop sketch')
def test_current_sketch_archive(tmp_path, monkeypatch):
    import subprocess
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]/'tools/m8'))
    from check_raw_firmware import Pipe

    def run(fn):
        with subprocess.Popen([os.environ['VS_DESKTOP_SKETCH']], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as process:
            try:
                fn(process)
            finally:
                process.stdin.close()
                assert process.wait(5)==0

    exercise_archive(tmp_path, monkeypatch, Pipe, run)


def exercise_archive(tmp_path, monkeypatch, pipe, run):
    monkeypatch.setattr(storage, 'HOME', tmp_path)
    storage.init()

    class SketchPort(pipe):
        def __init__(self, process):
            super().__init__(process)
            self.owners = set()
            self.requests = []

        def write(self, request):
            self.owners.add(threading.get_ident())
            size = super().write(request)
            fields = request.split(b'|')
            if fields[2] == b'RAW1':
                op, ack = fields[3].decode(), int(fields[6])
                self.requests.append((op, ack))
                if op == 'START':
                    # Only the owner advances the synthetic bus and clock.
                    for command in (b'?1 6 25001 -27654 37', b'!24', b'?1 3 -13 25 0',
                                    b'!1', b'?1 6 -200 100 0', b'!25'):
                        super().write(command + b'\n')
                elif (op, ack) == ('EVID1', 24) and self.requests.count((op, ack)) == 1:
                    # The sketch accepted the ACK. Lose the response containing the short read.
                    self.buf.clear()
            return size

    def exercise(process):
        port = SketchPort(process)
        monkeypatch.setattr(device, 'open_port', lambda name: port)
        host = device.DeviceManager()
        try:
            host.connect('TEST_ONLY')
            host.raw_start(31, 1)
            wait_for(lambda: host.state()['raw']['saved'] == 50)
            assert host.raw_mark(31, 1, 'HOLD')['committed_rows'] == 50
            host.raw_stop(31, 1)
            state = finish(host)
            assert state['phase'] == 'connected', state['last_error']
            checks = diagnostic_checks(host)
            assert checks['recorded_settings']['status'] == 'pass'
            assert '1 incomplete axis read' in checks['recorded_io']['detail']
        finally:
            host.stop.set()
            host.owner.shutdown(wait=True)
            host.analysis.shutdown(wait=True)
        assert len(port.owners) == 1
        assert port.requests.count(('START', 0)) == 1
        assert port.requests.count(('EVID1', 24)) == 2
        assert ('CLOSE', 50) in port.requests

    run(exercise)
    folder = raw_recording.directory(31, 1)
    meta = raw_recording.verify(folder)
    assert meta['layout'] == 'EVID1' and meta['session_complete'] and not meta['qualified']
    assert (meta['rows'], meta['fresh_rows'], meta['wraps']) == (50, 49, 1)
    events = [json.loads(line) for line in (folder/'events.jsonl').read_text().splitlines()]
    assert [e['label'] for e in events if e['kind'] == 'operator'] == ['HOLD']
    with (folder/'raw.csv').open(newline='') as stream:
        rows = list(csv.DictReader(stream))
    assert [int(r['index']) for r in rows] == list(range(50))
    assert [int(r['micros_u32']) for r in rows] == [
        (0xffff0000 + i * 10000) & 0xffffffff for i in range(1, 51)]
    assert rows[24]['axis_bytes_le'] == 'f3ff19'
    assert [(r['bx'], r['by'], r['bz']) for r in rows] == (
        [('25001', '-27654', '37')] * 24 + [('-13', '', '')] + [('-200', '100', '0')] * 25)


@pytest.mark.skipif(not os.environ.get('VIBRASENSE_M8_TRANSPORT_DIR'),
                    reason='Opt in to the two 36-second runs with a fresh evidence directory')
@pytest.mark.parametrize('enhanced', [False,True], ids=['RAW1','EVID1'])
def test_paced_transport_baseline(tmp_path, monkeypatch, enhanced):
    from paced_transport import PacedPort, TARGETS, clock, report
    output = Path(os.environ['VIBRASENSE_M8_TRANSPORT_DIR'])
    output.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(storage, 'HOME', tmp_path)
    storage.init()
    port = PacedPort(EvidencePort() if enhanced else RawPort(), enhanced)
    destination = output / (port.layout + '.json')
    assert not destination.exists(), 'Use a new report directory to preserve prior evidence'
    monkeypatch.setattr(device, 'open_port', lambda name: port)
    append = raw_recording.Journal.append

    def timed_append(journal, frame):
        append(journal, frame)
        port.observe_commit(journal)

    monkeypatch.setattr(raw_recording.Journal, 'append', timed_append)
    host = device.DeviceManager()
    try:
        host.connect('TEST_ONLY')
        with ThreadPoolExecutor(max_workers=1) as producer:
            task = producer.submit(port.produce)
            try:
                host.raw_start(31, 1)
                task.result(timeout=TARGETS['rows']/TARGETS['hz']+5)
                host.raw_stop(31, 1)
                state = finish(host)
                end = clock()
            finally:
                port.cancel.set()
        result = report(port, state, end)
        with destination.open('x', encoding='utf8') as out:
            json.dump(result, out, indent=2, allow_nan=False)
            out.write('\n')
        assert all(result['passed'].values()), result
    finally:
        host.stop.set()
        host.owner.shutdown(wait=True)
        host.analysis.shutdown(wait=True)


def export(tmp_path, monkeypatch, samples, *, enhanced=False, partial=False):
    monkeypatch.setattr(storage, 'HOME', tmp_path)
    journal = raw_recording.Journal(31, 1, 'TEST_ONLY', '5.1')
    try:
        if enhanced:
            journal.configure({'configuration_matches': True})
        # Separate packets to exercise timing across durable batch boundaries.
        for i, (tick, status, valid) in enumerate(samples):
            extra = (6 if valid == 1 else 0,) if enhanced else ()
            data = journal.codec.pack(tick, 21, -32, 43, status, valid, *extra)
            journal.append(raw1.Frame(31, 1, 'LIVE', 'RUN', i, i+1, data, enhanced))
        frame = raw1.Frame(31, 1, 'STOPPED', 'USER', 0, len(samples), b'')
        receipt = journal.export(frame, partial=partial)
        if not partial:
            assert raw_recording.verify(journal.folder) == receipt
        return receipt
    finally:
        journal.close()


@pytest.mark.parametrize('enhanced', [False, True])
def test_tick_vs_fresh_cadence_through_wrap(tmp_path, monkeypatch, enhanced):
    # Device clock wraps between the first and second reads. Stale and failed
    # attempts consume time. DOR with DRDY still supplies a fresh current vector.
    samples = [(2**32-10000, 1, 1), (0, 0, 0), (10000, 1, 2),
               (30000, 5, 1), (40000, 1, 1)]
    receipt = export(tmp_path, monkeypatch, samples, enhanced=enhanced)
    assert receipt['wraps'] == 1 and receipt['fresh_rows'] == 3
    stats = receipt['sampling_timing']
    assert stats['tick_hz'] == 80 and stats['fresh_xyz_hz'] == 40
    assert stats['tick_jitter_us'] == pytest.approx(statistics.pstdev([10000,10000,20000,10000]))
    assert stats['max_tick_gap_us'] == 20000 and stats['max_fresh_gap_us'] == 40000
    assert stats['clock_discontinuities'] == 0


@pytest.mark.parametrize('restart', [11000, 500])
def test_clock_break_withholds_rates_and_preserves_local_gaps(tmp_path, monkeypatch, restart):
    samples = [(t, 1, 1) for t in (1000, 11000, restart, restart+8000)]
    stats = export(tmp_path, monkeypatch, samples)['sampling_timing']
    assert stats['clock_discontinuities'] == 1
    assert stats['tick_hz'] is stats['fresh_xyz_hz'] is stats['tick_jitter_us'] is None
    assert stats['max_tick_gap_us'] == stats['max_fresh_gap_us'] == 10000


@pytest.mark.parametrize('samples', [[], [(0,1,1)], [(0,1,1), (10000,0,0)]])
def test_partial_prefix_never_invents_a_rate(tmp_path, monkeypatch, samples):
    receipt = export(tmp_path, monkeypatch, samples, partial=True)
    assert receipt['unknown_tail'] and not receipt['transfer_complete']
    stats = receipt['sampling_timing']
    assert stats['fresh_xyz_hz'] is stats['max_fresh_gap_us'] is None
    assert stats['tick_jitter_us'] is None
    assert stats['tick_hz'] == (100 if len(samples)==2 else None)


@pytest.fixture
def receiver(tmp_path, monkeypatch, request):
    monkeypatch.setattr(storage, 'HOME', tmp_path)
    storage.init()
    port = EvidencePort() if request.param else RawPort()
    if request.param:
        port.batch = [(i*10000, 123, -90, 7, 1, 1, 6) for i in range(96)]
    else:
        port.auto = 24
    monkeypatch.setattr(device, 'open_port', lambda name: port)
    host = device.DeviceManager()
    try:
        host.connect('TEST_ONLY')
        yield host, port
    finally:
        host.stop.set()
        host.owner.shutdown(wait=True)
        host.analysis.shutdown(wait=True)
        assert len(port.threads) == 1


def diagnostic_checks(host):
    report = host.diagnostics()
    assert not report['hardware_accuracy_verified']
    return {row['code']:row for row in report['checks']}


@pytest.mark.parametrize('receiver', [True], indirect=True)
def test_sensor_diagnostics_separate_handshake_live_and_saved_settings(receiver):
    host, port = receiver
    before = diagnostic_checks(host)
    assert before['initialization']['status'] == 'pass'
    assert '0x09=0x1D' in before['settings']['detail']
    assert '200 Hz conversions, 100 Hz sampling target' in before['settings']['detail']
    assert 'Preview polling' in before['freshness']['detail']
    port.ctrl = 25  # different conversion rate at recording start
    port.batch = ROWS
    host.raw_start(31,1)
    wait_for(lambda: host.state()['raw']['saved']==len(ROWS))
    with pytest.raises(ValueError,match='active'):
        host.diagnostics()
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    checks = diagnostic_checks(host)
    assert checks['settings']['status']=='pass' and checks['recorded_settings']['status']=='fail'
    assert '0x09=0x19' in checks['recorded_settings']['detail']
    assert '1 status read error, 1 incomplete axis read' in checks['recorded_io']['detail']
    assert 'only a possibility' in checks['recorded_io']['action']
    assert '4 of 9' in checks['freshness']['detail'] and 'skip flag' in checks['freshness']['detail']
    assert '1 timing flag, 1 clock wrap' in checks['gaps']['detail']
    assert '5995.54 ms' in checks['gaps']['detail']
    # A cached receipt must not mask a subsequently damaged file.
    (raw_recording.directory(31,1)/'events.jsonl').write_text('damaged fixture')
    checks = diagnostic_checks(host)
    assert checks['recording']['status']=='warning' and 'freshness' not in checks
    assert 'recorded_io' not in checks and 'gaps' not in checks
    assert port.starts==1 and not any(c[0] in ('RESET','REINIT','ARM') for c in port.commands)


@pytest.mark.parametrize('receiver', [True], indirect=True)
@pytest.mark.parametrize('broken', [False,True])
def test_diagnostics_use_saved_ticks_only_and_keep_clock_breaks_distinct(receiver, broken):
    host, port = receiver
    if broken:
        port.batch[2] = port.batch[1]
    host.raw_start(31,1)
    wait_for(lambda: host.state()['raw']['saved']==96)
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    checks = diagnostic_checks(host)
    assert checks['boot']['status']=='pass' and checks['recorded_io']['status']=='pass'
    if broken:
        assert 'sampling unavailable, fresh XYZ unavailable' in checks['freshness']['detail']
        assert checks['gaps']['status']=='warning' and '1 clock discontinuity' in checks['gaps']['detail']
    else:
        assert 'sampling 100.00 Hz, fresh XYZ 100.00 Hz' in checks['freshness']['detail']
        assert checks['gaps']['status']=='pass' and '10.00 ms' in checks['gaps']['detail']


@pytest.mark.parametrize('receiver', [False], indirect=True)
def test_raw1_diagnostics_preserve_unknown_error_source(receiver):
    host, port = receiver
    host.raw_start(31,1)
    wait_for(lambda: host.state()['raw']['saved']>=48)
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    checks = diagnostic_checks(host)
    assert checks['settings']['status']=='warning' and 'recorded_settings' not in checks
    assert 'cannot separate' in checks['recorded_io']['detail']
    assert '30.00 ms' in checks['gaps']['detail']
    assert checks['gaps']['status']=='warning'


@pytest.mark.parametrize('receiver', [True], indirect=True)
def test_incomplete_register_readback_and_initialization_change(receiver):
    host, port = receiver
    host.disconnect()
    port.ctrl = -1
    port.sensor = False
    host.connect('TEST_ONLY')
    checks = diagnostic_checks(host)
    assert checks['initialization']['status']=='fail'
    assert '0x09=unavailable' in checks['settings']['detail']
    assert 'only a possibility' in checks['settings']['action']
    assert 'Hz conversions' not in checks['settings']['detail']
    port.sensor = True
    checks = diagnostic_checks(host)
    assert checks['initialization']['status']=='warning'
    assert 'unavailable at handshake and ready' in checks['initialization']['detail']
    assert port.starts==0


@pytest.mark.parametrize('receiver', [True], indirect=True)
def test_diagnostics_settings_mismatch_warns_without_blocking_raw_capture(receiver,monkeypatch):
    host,port=receiver
    host.disconnect()
    port.ctrl=25
    write=port.write
    def modest_field(data):
        size=write(data)
        if b'|STATUS' in data:
            port.buffer[:]=port.buffer.replace(b'|26321|',b'|535|')
        return size
    monkeypatch.setattr(port,'write',modest_field)
    monkeypatch.setattr(device.science,'models',lambda:[dict(active=True,state='VALIDATED_EMPIRICAL_IN_SCOPE')])
    host.connect('TEST_ONLY')
    report=host.diagnostics()
    assert report['ready_for_raw_capture'] and not report['ready_for_viscosity_review']
    assert next(row for row in report['checks'] if row['code']=='settings')['status']=='fail'
    host.raw_start(31,1)
    wait_for(lambda: host.state()['raw']['saved']==96)
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    assert raw_recording.verify(raw_recording.directory(31,1))['rows']==96


@pytest.mark.parametrize('receiver', [False, True], indirect=True, ids=['RAW1','EVID1'])
@pytest.mark.parametrize('slow', ['poll','marker'])
def test_receiver_progress_during_slow_client(receiver, monkeypatch, slow):
    host, port = receiver
    folder = raw_recording.directory(31, 1)
    codec = raw1.EVIDENCE if isinstance(port, EvidencePort) else raw1.SAMPLE
    held, resume, progressed = threading.Event(), threading.Event(), threading.Event()
    entered, release, computing = threading.Event(), threading.Event(), threading.Event()
    write = port.write

    def checked_write(data):
        port.threads.add(threading.get_ident())
        tokens = data.decode().split('|')
        if tokens[2] == 'RAW1' and tokens[3] in ('PULL','EVID1','CLOSE'):
            ack = int(tokens[6])
            if ack:
                # An independent reader must see the full committed prefix before ACK.
                db = sqlite3.connect(folder/'journal.sqlite3')
                try:
                    total = db.execute('SELECT sum(length(payload)) FROM packets').fetchone()[0]
                    assert total == ack * codec.size
                finally:
                    db.close()
            if ack == 24 and not held.is_set():
                held.set()
                assert resume.wait(6)
            if ack >= 72:
                progressed.set()
        return write(data)

    def background():
        computing.set()
        assert release.wait(8)

    monkeypatch.setattr(port, 'write', checked_write)
    with ThreadPoolExecutor(max_workers=2) as clients:
        try:
            host.raw_start(31, 1)
            assert held.wait(3)
            analysis = host.analysis.submit(background)
            assert computing.wait(2)
            target, method = ((raw1.Frame, 'summary') if slow == 'poll'
                              else (raw_recording, 'operator_mark'))
            original = getattr(target, method)

            def delayed(*args, **kwargs):
                if not entered.is_set():
                    entered.set()
                    assert release.wait(8)
                return original(*args, **kwargs)

            monkeypatch.setattr(target, method, delayed)
            client = (clients.submit(host.poll, True) if slow == 'poll'
                      else clients.submit(host.raw_mark, 31, 1, 'HOLD'))
            assert entered.wait(2)
            resume.set()
            assert progressed.wait(2), 'Receiver stalled behind client work'
            assert not client.done() and not analysis.done()
            stop = clients.submit(host.raw_stop, 31, 1)
            stop.result(timeout=2)
            if slow == 'marker':
                wait_for(lambda: host.phase == 'raw_saving')
                assert not (folder/'metadata.json').exists()
            else:
                assert finish(host)['phase'] == 'connected'
        finally:
            resume.set()
            release.set()
        result = client.result(timeout=3)
        analysis.result(timeout=3)
    assert finish(host)['phase'] == 'connected'
    receipt = raw_recording.verify(folder)
    assert receipt['rows'] == port.first == len(port.rows) and port.mode == 'SAVED'
    if slow == 'poll':
        assert result['raw']['active'] and result['raw']['saved'] == 24
    else:
        markers = [json.loads(line) for line in (folder/'events.jsonl').read_text().splitlines()]
        assert [e['label'] for e in markers if e['kind']=='operator'] == ['HOLD']
        assert result['committed_rows'] == 24 and result['preceding_tick_us'] == port.rows[23][0]


@pytest.mark.parametrize('receiver', [False], indirect=True)
def test_receiver_starts_during_cached_noise_calculation(receiver, monkeypatch):
    host, port = receiver
    entered, release, acked = threading.Event(), threading.Event(), threading.Event()
    # Live status computes noise outside the lock. Position is now raw-only.
    original = device.statistics.stdev
    now = time.monotonic()
    host.last_poll = now
    host.last_status = dict(host.last_status or {}, sensor_ok=True, valid=1)
    host.history.clear()
    host.history.extend((now-.1*i, (10+i,20+i,30+i)) for i in range(5,0,-1))

    def delayed(*args, **kwargs):
        if not entered.is_set():
            entered.set()
            assert release.wait(7)
        return original(*args, **kwargs)

    monkeypatch.setattr(device.statistics, 'stdev', delayed)
    port.on_ack = lambda end: acked.set()
    host.next_poll = time.monotonic()+10
    with ThreadPoolExecutor(max_workers=2) as clients:
        try:
            preview = clients.submit(host.poll)
            assert entered.wait(2)
            start = clients.submit(host.raw_start, 31, 1)
            assert acked.wait(2), 'Cached noise calculation blocked acquisition'
            assert not preview.done() and start.result(timeout=2)['raw']['active']
            host.raw_stop(31, 1)
            assert finish(host)['phase'] == 'connected'
        finally:
            release.set()
        preview.result(timeout=3)


@pytest.mark.parametrize('receiver', [True], indirect=True)
def test_receiver_interruption_waits_for_accepted_marker_and_restores_tick(receiver, monkeypatch):
    host, port = receiver
    port.batch = port.batch[:24]
    port.outage = True
    pulling, disconnect = threading.Event(), threading.Event()
    marking, release = threading.Event(), threading.Event()
    original_write, original_mark = port.write, raw_recording.operator_mark

    def write(data):
        if b'|RAW1|EVID1|' in data and port.sent and port.outage:
            pulling.set()
            assert disconnect.wait(5)
        return original_write(data)

    def mark(*args, **kwargs):
        marking.set()
        assert release.wait(8)
        return original_mark(*args, **kwargs)

    monkeypatch.setattr(port, 'write', write)
    monkeypatch.setattr(raw_recording, 'operator_mark', mark)
    folder = raw_recording.directory(31, 1)
    with ThreadPoolExecutor(max_workers=1) as clients:
        try:
            host.raw_start(31, 1)
            assert pulling.wait(3)
            client = clients.submit(host.raw_mark, 31, 1, 'NOTE')
            assert marking.wait(2)
            disconnect.set()
            wait_for(lambda: host.phase == 'raw_interrupted')
            assert host.busy and not (folder/'incomplete').exists()
        finally:
            disconnect.set()
            release.set()
        assert client.result(timeout=3)['committed_rows'] == 24
    assert finish(host)['raw']['incomplete']['unknown_tail']
    prefix, = (folder/'incomplete').iterdir()
    assert raw_recording.verify(prefix)['rows'] == 24
    events = [json.loads(line) for line in (prefix/'events.jsonl').read_text().splitlines()]
    assert [e['label'] for e in events if e['kind']=='operator'] == ['NOTE']
    port.outage = False
    host.raw_start(31, 1, resume=True)
    marker = host.raw_mark(31, 1, 'HOLD')
    assert marker['committed_rows'] == 24 and marker['preceding_tick_us'] == port.rows[-1][0]
    host.raw_stop(31, 1)
    assert finish(host)['phase'] == 'connected' and port.starts == 1
    assert raw_recording.verify(folder)['rows'] == 24
    events = [json.loads(line) for line in (folder/'events.jsonl').read_text().splitlines()]
    assert [e['label'] for e in events if e['kind']=='operator'] == ['NOTE','HOLD']
