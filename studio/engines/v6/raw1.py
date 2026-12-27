"""Negotiated VS5 RAW1. The board owns sample time and sequence. No resampling."""
from dataclasses import dataclass
import re
import math
import struct
import time

from .protocol import CompatibilityError, DeviceError, ProtocolError, fnv

CAPACITY = 3200
BLOCK = 24
UINT32 = (1 << 32) - 1
SAMPLE = struct.Struct('>IhhhBB')
EVIDENCE = struct.Struct('>IhhhBBB')  # original fields plus actual data-byte count or failure code
REASONS = {'IDLE': {'NONE'}, 'LIVE': {'RUN'}, 'STOPPED': {'FULL', 'USER', 'LIMIT'},
           'SAVED': {'FULL', 'USER', 'LIMIT'}}


@dataclass(frozen=True)
class Frame:
    boot: int
    rid: int
    state: str
    reason: str
    base: int
    tail: int
    payload: bytes
    enhanced: bool = False

    @property
    def count(self):
        return len(self.payload) // (EVIDENCE if self.enhanced else SAMPLE).size

    def summary(self):
        return dict(boot_id=self.boot, recording_id=self.rid, state=self.state,
                    reason=self.reason, acknowledged=self.base, produced=self.tail)


def settings(seq, fields, expected_boot, expected_id):
    if len(fields)!=11:
        raise ProtocolError('Incomplete MAG1 configuration.')
    head='|'.join(['VS5',str(seq),'MAG1',*fields[:-1]])
    if not head.isascii() or fields[-1]!=f'{fnv(head.encode("ascii")):08x}':
        raise ProtocolError('MAG1 checksum mismatch.')
    try:
        boot,rid,chip,c1,c2,period,tick,read,when=map(int,fields[:9])
        temp=float(fields[9])
    except ValueError as exc:
        raise ProtocolError('Malformed MAG1 configuration.') from exc
    if (boot,rid)!=(expected_boot,expected_id):
        raise DeviceError('MAG1 recording or boot changed.')
    if (not all(-1<=v<=255 for v in (chip,c1,c2,period)) or read not in (0,1)
            or not 0<=tick<=UINT32 or not 0<=when<=UINT32 or not math.isfinite(temp)):
        raise ProtocolError('Invalid MAG1 register or clock value.')
    # QST QMC5883L Rev B. A conforming register signature is not unique chip identification.
    match=chip==255 and c1==0x1d and c2>=0 and not (c2 & 0xc0) and period==1
    return dict(profile='QMC5883L-compatible' if match else 'unverified',
                identity_verified=False,configuration_matches=match, address=0x0d,
                registers={k:(v if v>=0 else None) for k,v in
                           zip(('0x0D','0x09','0x0A','0x0B'),(chip,c1,c2,period))},
                configuration_tick_us=tick, sample_target_hz=100,
                osr=(512,256,128,64)[c1>>6] if c1>=0 else None,
                range_gauss=(2,8,None,None)[(c1>>4)&3] if c1>=0 else None,
                odr_hz=(10,50,100,200)[(c1>>2)&3] if c1>=0 else None,
                mode=('standby','continuous','reserved','reserved')[c1&3] if c1>=0 else None,
                temperature_read_us=when if read else None,temperature_raw_c=temp if read else None,
                temperature_c=temp if read and -55<=temp<=125 and temp!=85 else None)


def decode(seq, fields, verb, expected_boot, expected_id, ack):
    if verb=='CONFIG':
        return settings(seq,fields,expected_boot,expected_id)
    enhanced=verb=='EVID1'
    codec=EVIDENCE if enhanced else SAMPLE
    if enhanced:
        verb='PULL'
    if len(fields) != 8:
        raise ProtocolError('RAW1 truncated frame.')
    head = '|'.join(['VS5', str(seq), 'EVID1' if enhanced else 'RAW1', *fields[:-1]])
    if not head.isascii() or fields[-1] != f'{fnv(head.encode("ascii")):08x}':
        raise ProtocolError('RAW1 checksum mismatch.')
    boot, rid, state, reason, base, tail, data = fields[:-1]
    for number in (boot, rid, base, tail):
        if not re.fullmatch(r'[0-9]{1,10}', number) or int(number) > UINT32:
            raise ProtocolError('Invalid RAW1 counter.')
    boot, rid, base, tail = map(int, (boot, rid, base, tail))
    if boot != expected_boot or (verb != 'INFO' and rid != expected_id):
        raise DeviceError('RAW1 boot or recording changed. Preserve the incomplete journal.')
    if (reason not in REASONS.get(state, ()) or not 0 <= tail-base <= CAPACITY
            or (state == 'IDLE') != (rid == 0) or (state == 'IDLE' and tail)
            or (state == 'SAVED' and base != tail)
            or (verb == 'STOP' and state == 'LIVE')
            or (verb == 'CLOSE' and (state != 'SAVED' or tail != ack))):
        raise ProtocolError('Invalid RAW1 buffer state.')
    if verb == 'PULL' and (base != ack or state not in ('LIVE', 'STOPPED')):
        raise ProtocolError(f'RAW1 sequence gap. Expected {ack}, received {base}.')
    count = min(tail-base, BLOCK) if verb == 'PULL' else 0
    if len(data) != count * codec.size * 2 or not re.fullmatch('[0-9a-f]*', data):
        raise ProtocolError('RAW1 batch length mismatch.')
    payload = bytes.fromhex(data)
    for row in codec.iter_unpack(payload):
        if row[5]>3 or (enhanced and (row[6] not in (0,1,2,3,4,5,6,254,255)
                or (row[5]==2 and row[6]==6) or (row[5]==0 and row[6]!=0)
                or (row[5] in (1,3) and row[6]!=6))):
            raise ProtocolError('Invalid RAW1 sample flags or byte count.')
    return Frame(boot, rid, state, reason, base, tail, payload, enhanced)


def exchange(link, verb, boot, rid=0, ack=0, on_retry=None, *, data_timeout=.36):
    """Retry only replay-safe RAW1 requests. A cumulative ACK is an exclusive index."""
    if verb not in ('INFO', 'START', 'PULL', 'STOP', 'CLOSE', 'CONFIG', 'EVID1'):
        raise ValueError('Unknown RAW1 operation.')
    for attempt in range(3):
        try:
            kind={'CONFIG':'MAG1','EVID1':'EVID1'}.get(verb,'RAW1')
            # A complete 24-row hexadecimal reply at 115200 baud takes <70 ms.
            # Retry the same ACK early if a data reply disappears. Keep the longer
            # budget on subsequent attempts and on control/flash-backed requests.
            timeout=data_timeout if verb in ('PULL','EVID1') and attempt==0 else .7
            args = link.request('RAW1', verb, boot, rid, ack, expect=kind, timeout=timeout)
            return decode(link.seq, args, verb, boot, rid, ack)
        except (CompatibilityError, DeviceError):
            raise
        except ProtocolError as exc:
            if attempt == 2:
                raise
            # A synchronous diagnostic receipt already counts toward the
            # pause between attempts. Never spend that interval twice.
            resume = time.monotonic() + .025 * (attempt+1)
            if on_retry:
                on_retry(verb, str(exc))
            delay = resume - time.monotonic()
            if delay > 0:
                time.sleep(delay)
