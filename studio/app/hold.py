"""Bounded, cancellable reference settling on the device owner thread."""
import math
import statistics
import struct
import time
from engines.v6.protocol import DeviceError, ProtocolError, fnv

MESSAGES={
    'WAIT_1_SECOND':'Collecting a fresh 80-sample window. Stay still.',
    'STALE':'No new conversion. Hold still and check the sensor rate.',
    'I2C_ERROR':'Sensor bus read failed. Check power and wiring before retrying.',
    'OVERFLOW':'Sensor overflow. Check the magnet gap and configured range.',
    'DIGITAL_RAIL':'A channel clipped at the digital limit. Increase the magnet gap.',
    'WAIT_STABLE':'Sampling gap. Wait for continuous fresh readings.',
    'HOLD_STILL':'Motion or noise in the hold. Steady the assembly.',
    'SENSOR_NOT_READY':'Older firmware reports an invalid reading. Review raw sensor diagnostics.',
    'FIELD_TOO_HIGH':'Legacy field limit. Check the gap and update firmware for peak diagnostics.',
    'STRETCH_CHANGED':'Hold shifted. Return to the measured position before pressing Start.',
    'STRETCH_TOO_SMALL':'Too little change from rest. Check the measured stroke and sensor direction.',
    'FIELD_ADVISORY':'Strong field advisory. Check distance before interpreting this signal.',
    'READY':'Fresh hold ready.'}
RETRY={'WAIT_1_SECOND','WAIT_STABLE','STALE','I2C_ERROR','HOLD_STILL','SENSOR_NOT_READY'}
LIMIT=7.

class HoldRejected(ValueError):
    """No operation was accepted and the same session is confirmed."""


class MovingHold(HoldRejected):
    """The board received the full window but rejected scatter or drift."""


def describe(detail):
    key,*args=detail.split(':')
    if key not in MESSAGES:raise DeviceError(detail)
    message=MESSAGES[key]
    if args:
        if len(args)!=7 or args[0] not in ('X','Y','Z','-'):
            raise ProtocolError('Malformed hold diagnostics.')
        axis,current,peak,age,fault_age,count,overruns=args
        if not all(v.isdigit() and len(v)<=10 for v in args[3:]) or not peak.lstrip('-').isdigit():
            raise ProtocolError('Malformed hold counts.')
        message+=f' {count}/80 samples.'
        if axis!='-':
            message+=f' {axis} latest {current}, absolute peak {peak} counts ({age} ms ago).'
        if key in ('STALE','I2C_ERROR','OVERFLOW','DIGITAL_RAIL','WAIT_STABLE'):
            message+=f' Event {fault_age} ms ago.'
        if int(overruns):message+=f' {overruns} sensor overwrite flags (200 Hz sensor, 100 Hz reads). These alone do not reject a hold.'
    return key,message


def read_window(link, boot, values):
    """Bind the four checksummed blocks to this boot and this reference ACK."""
    reference_seq = link.seq
    rows = []
    for part in range(4):
        seq = link.send('HOLD2', 'BLOCK', part)
        kind, fields = link.receive(seq, time.monotonic()+1.)
        if kind!='HOLD2' or len(fields)!=5:
            raise ProtocolError('Incomplete reference block. Repeat equilibrium.')
        board, saved, offset, payload, checksum = fields
        frame = '|'.join(['VS5',str(seq),kind,*fields[:-1]])
        if (board!=str(boot) or saved!=str(reference_seq) or offset!=str(len(rows))
                or len(payload)!=480 or checksum!=f'{fnv(frame.encode("ascii")):08x}'):
            raise ProtocolError('Reference block identity or checksum changed. Repeat equilibrium.')
        try:
            block = bytes.fromhex(payload)
            if len(block)!=240:
                raise ValueError()
            rows.extend(struct.iter_unpack('>IhhhBB',block))
        except ValueError as exc:
            raise ProtocolError('Malformed reference block.') from exc
    for i,(tick,x,y,z,status,valid) in enumerate(rows):
        if (valid!=1 or status&3!=1 or min(x,y,z)<=-32768 or max(x,y,z)>=32767
                or (i and not 0 < ((tick-rows[i-1][0]) & 0xffffffff) <= 45000)):
            raise ProtocolError('Invalid sample or timing in held reference.')
    axes = list(zip(*rows))[1:4]
    means = [statistics.mean(a) for a in axes]
    spread = [statistics.stdev(a) for a in axes]
    if any(abs(a-b)>.005 for a,b in zip(means+spread,values)):
        raise ProtocolError('Reference readings disagree with the device summary.')
    return dict(boot_id=boot,sequence=reference_seq,columns=['micros_u32','x','y','z','status','valid'],
                rows=rows,mean_counts=means,sd_counts=spread,overwrites=sum(bool(r[4]&4) for r in rows))


def preview(host, modern):
    op='HOLD2' if modern else 'HOLD1'
    fields=host.link.request(op,expect=op,timeout=.7)
    if len(fields)!=(2 if modern else 1):
        raise ProtocolError('Missing hold diagnostics.')
    code,message=describe(fields[0])
    noisy=False
    if modern and fields[1]!='-':
        axis,low,high,sd,span,drift=fields[1].split(':')
        if axis not in ('X','Y','Z') or not all(math.isfinite(float(v)) and float(v)>=0 for v in (sd,span,drift)):
            raise ProtocolError('Bad hold statistics.')
        message+=f' {axis} range {int(low)} to {int(high)}, SD {sd}, block span {span}, drift {drift} counts.'
        noisy=float(sd)>25
    return code,message,noisy


def settle(host,op,action):
    boot=host.identity.get('boot_id')
    caps=host.identity.get('capabilities',[])
    modern='HOLD2' in caps
    enhanced=modern or 'HOLD1' in caps
    start=time.monotonic()
    cid=host.last_status.get('capture_id') if host.last_status else None
    host.hold_cancel.clear()
    host.hold_status=dict(active=True,step=op,message='Keep still. Checking fresh readings.',fraction=0.)
    def confirm():
        status=host._read_status(verify=True)
        if (not boot or host.identity.get('boot_id')!=boot or not status['sensor_ok'] or
                status['capture_id']!=cid or status['state'] not in ('IDLE','DONE') or host.raw_pending or
                (op!='EQ' and not status['eq']) or (op=='ARM' and not status['stretch'])):
            raise ValueError('Hold session changed. Check the buffer and repeat equilibrium.')
    try:
        if modern:
            confirm()
            if host.link.request('HOLD2','NEW',expect='OK',timeout=.7)!=['FRESH']:
                raise ProtocolError('Could not start a fresh hold window.')
        elif enhanced and op!='ARM' and host.hold_cancel.wait(.82):
            confirm()
            raise HoldRejected('Settling cancelled. Retry when ready.')
        while True:
            try:
                if enhanced:
                    code,message,noisy=preview(host,modern)
                    confirm()
                    if code not in ('READY','FIELD_ADVISORY'):
                        # A preview never commits a reference. Preserve the measured statistics.
                        if code not in RETRY or not boot:
                            raise HoldRejected(message+' Retry this step.')
                    elif noisy and time.monotonic()-start<4:
                        message='Waiting for a quieter window. '+message
                    else:
                        host.hold_status.update(message=message)
                        if host.hold_cancel.is_set():
                            raise HoldRejected('Settling cancelled. Retry when ready.')
                        return action()
                elif not host.hold_cancel.is_set():
                    return action()
                else:
                    raise HoldRejected('Settling cancelled. Retry when ready.')
            except DeviceError as exc:
                # Never retry a lost or ambiguous acknowledgement.
                code,message=describe(str(exc))
                if not boot:
                    raise ValueError(message+' Repeat equilibrium.') from exc
                confirm()
                if code not in RETRY:
                    raise HoldRejected(message+' Retry this step.') from exc
            elapsed=time.monotonic()-start
            if (code=='HOLD_STILL' and modern and {'RAW1','EVID1'}<=set(caps) and
                    elapsed>=min(LIMIT,2.5) and not host.hold_cancel.is_set()):
                raise MovingHold(message)
            if elapsed>=LIMIT:
                if not modern and code=='HOLD_STILL':
                    message+=' This board uses the older hold check. Use continuous recording or install HOLD2.'
                raise HoldRejected(message+' Retry this step.')
            host.hold_status.update(message=message,fraction=elapsed/LIMIT)
            if host.hold_cancel.wait(.23):
                raise HoldRejected('Settling cancelled. Retry when ready.')
    finally:
        host.hold_status.update(active=False)
