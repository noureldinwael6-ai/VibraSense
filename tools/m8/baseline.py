"""Small M8 baseline. Measure current behavior without requiring the defects to persist."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
STUDIO = ROOT / 'studio'
TESTS = [
    'test_serial_protocol.py',
    'test_m1_acquisition.py::test_timeout_busy_and_wrong_firmware',
    'test_m1_acquisition.py::test_restart_interrupted_transfer_and_idempotent_recovery',
    'test_m1_acquisition.py::test_reboot_during_capture_and_stale_references',
    'test_m2_analysis.py::test_native_final4',
    'test_m2_analysis.py::test_unfinished_relaxation_and_fault_replay',
    'test_m3_calibration.py::test_historical_vectors_remain_separate',
    'test_m4_twin.py::test_linear_passive_limit',
    'test_m5_scientist.py::test_reference_index_and_parameterized_search',
    'test_m6_reports.py::test_condition_boundaries_and_demo_separation',
    'test_m7_release.py::test_capture_during_analysis',
    'test_release_safeguards.py::test_temperature_never_assumed_25_for_science',
]


def observe():
    # The child process receives an empty profile and never enumerates or opens real ports.
    sys.path[:0] = [str(STUDIO), str(STUDIO/'tests')]
    from app import acquisition, device, storage
    from m1_port import BufferedPort

    class FaultPort(BufferedPort):
        def __init__(self):
            super().__init__()
            self.stage = 'DONE'
            self.next_fault = None
            self.closed = False

        def close(self):
            self.closed = True
            super().close()

        def write(self, data):
            n = super().write(data)
            if self.next_fault and self.commands[-1][0] == 'STATUS':
                if self.next_fault == 'timeout':
                    self.buffer.clear()
                else:
                    self.buffer[:] = self.buffer.replace(b'|STATUS|DONE|', b'|STATUS|INVALID|')
                self.next_fault = None
            return n

    def snapshot(state):
        return dict(connected=state['connected'], recoverable=state['can_recover'],
                    capture_id=(state.get('device') or {}).get('capture_id'),
                    error=state.get('last_error'), phase=state.get('phase'))

    observations = {'source':'software fixtures only', 'status':{}, 'reference_checks':[]}
    storage.init()
    for fault in ('timeout','malformed'):
        p = FaultPort()
        host = device.DeviceManager()
        try:
            with patch.object(device, 'open_port', return_value=p) as opened:
                before = snapshot(host.connect('TEST_ONLY'))
                if not before['recoverable'] or before['capture_id'] != p.cid:
                    raise RuntimeError('Expected the initial completed buffer')
                p.next_fault = fault
                first = snapshot(host.poll(force=True))
                if p.next_fault:
                    raise RuntimeError('Fault was not exercised')
                second = snapshot(host.poll(force=True))
                observations['status'][fault] = dict(before=before, after_one=first,
                    next_poll=second, opened=opened.call_count, closed_before_cleanup=p.closed,
                    commands=[c[0] for c in p.commands])
        finally:
            host.disconnect()
            host.owner.shutdown()
            host.analysis.shutdown()

    p = BufferedPort(version='5.4')
    try:
        observations['hello_5_4'] = device.Link(p).hello()
    except device.ProtocolError as exc:
        observations['hello_5_4'] = str(exc)
    finally:
        p.close()
    for peak, sd in [(17999,1), (18000,1), (12000,26)]:
        try:
            acquisition.check_reference([peak,0,0,sd,1,1])
            outcome = 'accepted by host reference check'
        except ValueError as exc:
            outcome = str(exc)
        observations['reference_checks'].append(dict(peak_counts=peak,sd_counts=sd,outcome=outcome))
    print(json.dumps(observations,indent=2,allow_nan=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--observe',action='store_true',help='Only characterize the serial and reference gates')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='vs-m8-baseline-') as tmp:
        env = {k:v for k,v in os.environ.items() if not k.startswith(('VIBRASENSE_', 'NUMBA_', 'PYTHON', 'PYTEST_'))}
        env.update(PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(STUDIO),
                   OPENBLAS_NUM_THREADS='1',NUMBA_NUM_THREADS='2',NUMBA_CACHE_DIR=str(Path(tmp)/'cache'),
                   VIBRASENSE_DATA_DIR=str(Path(tmp)/'profile'),VIBRASENSE_OFFLINE='1')
        py = [sys.executable,'-B','-X','utf8']
        subprocess.run([*py,'-c','from baseline import observe; observe()'],cwd=Path(__file__).resolve().parent,
                       env=env,check=True)
        if not args.observe:
            selection = ['tests/'+name for name in TESTS]
            print('Python',sys.version.split()[0], 'isolated pytest selection',*selection,flush=True)
            subprocess.run([*py,'-m','pytest','-p','no:cacheprovider','--tb=short','-q',*selection],
                           cwd=STUDIO,env=env,check=True)


if __name__ == '__main__':
    main()
