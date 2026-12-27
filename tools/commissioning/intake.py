"""Operator-supervised identification only. Never use to acquire a trial or recover data."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'studio'))
from engines.v6.protocol import Link, ProtocolError, open_port


def now():
    return datetime.now(timezone.utc).isoformat()


class InspectionLink(Link):
    """Block display writes, acquisition and state changes even if protocol helpers evolve."""
    def send(self, op, *args):
        if args or op not in ('HELLO', 'CAPS', 'STATUS'):
            raise ValueError('Read-only commissioning check')
        return super().send(op)

    def line(self, deadline):
        seq, kind, values = super().line(deadline)
        if kind == 'HELLO' and (len(values) != 6 or values[0] not in ('5.0','5.1')
                or values[1:3] != ['QMC5883L','100'] or values[3] not in ('0','1')
                or values[4] not in ('0','1') or values[5] not in ('IDLE','DONE','ARMED','RECORDING')):
            raise ValueError('Unexpected firmware or sensor identity')
        return seq, kind, values


def inspect_port(port, record, settle=1.6):
    """Runs only on the DeviceManager owner. No normal connect, LCD or trial actions."""
    def log(line):
        if line.startswith(('< VS1,','< VS1|')):
            raise ValueError('VS1 observed. Stop without changing the legacy session.')
        if line.startswith(('> VS5|','< VS5|')):
            record['messages'].append([now(),line[:512]])

    link = InspectionLink(port,log)
    try:
        time.sleep(settle)
        size = port.in_waiting
        if size:
            initial = port.read(min(size,4096))
            record['passive'] = dict(bytes=len(initial),sha256=hashlib.sha256(initial).hexdigest(),
                                     ready=b'VIBRASENSE5 READY 115200' in initial)
            if b'VS1,' in initial or b'VS1|' in initial:
                raise ValueError('VS1 stream observed. No query sent.')
            if size > 4096 or not record['passive']['ready']:
                raise ValueError('Unrecognized initial serial activity. No query sent.')
        identity = link.hello()
        record['identity'] = identity
        if identity['state'] in ('ARMED','RECORDING'):
            return 'ACTIVE_DEVICE_STOP'
        status = link.status()
        record['status'] = status
        if identity['state'] != 'IDLE' or status['state'] != 'IDLE' or status['count']:
            return 'PRESERVE_BUFFER_STOP'
        return 'IDENTIFIED_ONLY'
    finally:
        link.close()
        record['closed'] = True


def perform(manager, name, expected, record):
    from serial.tools.list_ports import comports
    if manager.busy or manager.link is not None:
        raise ValueError('DeviceManager is already in use')
    candidates = [p for p in comports() if p.device.upper() == name and p.hwid == expected]
    if len(candidates) != 1:
        raise ValueError('The approved port identity is absent or changed')
    record['adapter'] = candidates[0].description
    return inspect_port(open_port(name),record)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',required=True)
    parser.add_argument('--hwid',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--operator-approved-idle-no-data-at-risk',action='store_true',required=True,
                        help='Only after separate approval and wiring and buffer checks. USB may reset.')
    args = parser.parse_args()
    if not re.fullmatch(r'COM[1-9][0-9]*',args.port):
        parser.error('An explicit Windows COM port is required')
    record = dict(schema='vibrasense-intake-1',start_utc=now(),port=args.port,hwid=args.hwid,
                  baud=115200,source='operator-supervised serial inquiry',messages=[],
                  operator_confirmed_idle_and_wiring=True,physical_validation=False)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf8',newline='\n') as f:
        try:
            with tempfile.TemporaryDirectory(prefix='VS-intake-') as temp:
                os.environ.update(VIBRASENSE_DATA_DIR=temp,NUMBA_CACHE_DIR=str(Path(temp)/'cache'),
                                  NUMBA_NUM_THREADS='2',OPENBLAS_NUM_THREADS='1')
                from app.device import DEVICE
                record['outcome'] = DEVICE.owner.submit(perform,DEVICE,args.port,args.hwid,record).result()
        except (OSError,ProtocolError,ValueError) as exc:
            record.update(outcome='INCONCLUSIVE_STOP',error=str(exc))
        finally:
            record['end_utc'] = now()
            json.dump(record,f,ensure_ascii=False,indent=2,allow_nan=False)
            f.write('\n')
    print(record['outcome'])
    return 0 if record['outcome']=='IDENTIFIED_ONLY' else 2


if __name__ == '__main__':
    raise SystemExit(main())
