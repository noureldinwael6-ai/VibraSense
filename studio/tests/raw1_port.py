"""Software-only VS5.1 port. Independent RAW1 framing and bounded producer."""
import threading
import struct

from engines.v6.protocol import fnv
from m1_port import BufferedPort


class RawPort(BufferedPort):
    def __init__(self):
        super().__init__()
        self.rid = self.first = self.offered = self.starts = 0
        self.mode, self.why = 'IDLE','NONE'
        self.rows = []
        self.faults = {}
        self.auto = 0
        self.advertise = True
        self.ops = []
        self.tick = 0xffff0000
        self.on_ack = None

    def produce(self, count):
        for _ in range(count):
            if self.mode != 'LIVE':
                break
            i = len(self.rows)
            self.tick = (self.tick + (30000 if i==30 else 10000)) & 0xffffffff
            self.rows.append((self.tick, -32768+i%64000, 32767, -9, 5, i%4))
            if len(self.rows)-self.first == 3200:
                self.mode,self.why = 'STOPPED','FULL'

    def write(self, data):
        tokens = data.decode('ascii').strip().split('|')
        if tokens[2] != 'RAW1':
            n = super().write(data)
            if tokens[2]=='CAPS' and self.advertise:
                self.buffer[:] = self.buffer.replace(b'|LCD\n', b'|LCD|RAW1\n')
            return n
        self.threads.add(threading.get_ident())
        _, seq, _, verb, boot, rid, ack, digest = tokens
        assert digest == '%08x' % fnv(data[:data.rindex(b'|')])
        boot,rid,ack = map(int,(boot,rid,ack))
        self.ops.append((verb,rid,ack))
        problems = self.faults.get(verb,[])
        problem = problems.pop(0) if problems else ''
        if problem=='reboot':
            self.boot += 1
        def error(message):
            self.buffer.extend(f'VS5|{seq}|ERR|{message}\n'.encode())
            return len(data)
        if boot!=self.boot:
            return error('RAW_BOOT_CHANGED')
        payload = ''
        if verb=='START':
            if rid!=self.rid:
                if rid!=self.rid+1 or self.mode not in ('IDLE','SAVED'):
                    return error('RAW_BUFFER_PROTECTED')
                self.rid=rid
                self.first=self.offered=0
                self.rows=[]
                self.mode,self.why='LIVE','RUN'
                self.starts+=1
        elif verb!='INFO' and rid!=self.rid:
            return error('RAW_ID_MISMATCH')
        elif verb=='STOP':
            if self.mode=='LIVE':
                self.mode,self.why='STOPPED','USER'
        elif verb in ('PULL','CLOSE'):
            if not self.first<=ack<=self.offered:
                return error('RAW_ACK_RANGE')
            if self.on_ack and ack>self.first:
                self.on_ack(ack)
            if verb=='CLOSE':
                if self.mode=='LIVE' or ack!=len(self.rows):
                    return error('RAW_STATE_MISMATCH')
                self.mode='SAVED'
            self.first=ack
            if verb=='PULL':
                self.produce(self.auto)
                batch=self.rows[ack:ack+24]
                self.offered=max(self.offered,ack+len(batch))
                payload=b''.join(struct.pack('>IhhhBB',*sample) for sample in batch).hex()
        first=self.first + (problem=='gap')
        dest=self.rid + (problem=='wrong_id')
        if problem=='short':
            payload=payload[:-2]
        frame=f'VS5|{seq}|RAW1|{self.boot}|{dest}|{self.mode}|{self.why}|{first}|{len(self.rows)}|{payload}'
        checksum=fnv(frame.encode()) ^ int(problem=='corrupt')
        if problem=='offline':
            raise OSError('interrupted data cable')
        if problem!='drop':
            self.buffer.extend(f'{frame}|{checksum:08x}\n'.encode())
        return len(data)
