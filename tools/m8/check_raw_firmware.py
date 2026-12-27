"""Protocol interoperability check. Desktop C++ sketch process only."""
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'studio'))
from engines.v6.protocol import DeviceError, Link
from engines.v6.raw1 import SAMPLE, EVIDENCE, exchange


class Pipe:
    def __init__(self,process):
        self.process=process
        self.buf=bytearray()

    def write(self,request):
        self.process.stdin.write(request)
        self.process.stdin.flush()
        while True:
            line=self.process.stdout.readline()
            if not line:
                raise RuntimeError('Sketch process terminated unexpectedly')
            if line.strip()==b'~':
                return len(request)
            self.buf.extend(line)

    def read(self,n):
        data=self.buf[:n]
        del self.buf[:n]
        return data

    @property
    def in_waiting(self):
        return len(self.buf)


def exercise(process):
    p=Pipe(process)
    link=Link(p)
    hello=link.hello()
    assert 'RAW1' in hello['capabilities'] and hello['boot_id']=='31'
    assert not link.status()['eq']
    def raw(op,rid=1,ack=0):
        return exchange(link,op,31,rid,ack)
    def refused(fn,reason):
        try:
            fn()
        except DeviceError as e:
            assert reason in str(e),e
        else:
            raise AssertionError('Unexpected acceptance: '+reason)
    p.write(b'VS5|123|RAW1|START|31|1|0|deadbeef\n')
    assert raw('INFO',0).state=='IDLE'
    assert raw('START').state=='LIVE'
    p.write(b'!31\n')
    assert raw('START').tail==31
    refused(lambda:raw('START',2),'RAW_BUFFER_PROTECTED')
    refused(lambda:link.request('RESET'),'RAW_BUFFER_PROTECTED')
    refused(lambda:link.request('ARM'),'RAW_BUFFER_PROTECTED')
    refused(lambda:raw('PULL',ack=1),'RAW_ACK_RANGE')
    refused(lambda:exchange(link,'PULL',32,1),'RAW_BOOT_CHANGED')
    print('PASS checksum, negotiated start without references, replay, boot, ACK and overwrite guards')
    first=raw('PULL')
    assert first.count==24 and raw('PULL').payload==first.payload
    refused(lambda:raw('PULL',ack=25),'RAW_ACK_RANGE')
    p.write(b'!4000\n')
    info=raw('INFO',0)
    assert info.tail==3200 and info.reason=='FULL' and info.state=='STOPPED'
    refused(lambda:raw('START',2),'RAW_BUFFER_PROTECTED')
    refused(lambda:raw('CLOSE',ack=24),'RAW_STATE_MISMATCH')
    index=0
    while index<3200:
        f=raw('PULL',ack=index)
        assert f.count and f.state=='STOPPED'
        for row in SAMPLE.iter_unpack(f.payload):
            index+=1
            assert row==((0xffff0000+10000*index)&0xffffffff,-32768,32767,-9,5,3),row
    assert raw('CLOSE',ack=index).state=='SAVED'
    assert raw('CLOSE',ack=index).state=='SAVED'
    assert raw('START').state=='SAVED'
    print('PASS exact 3200-tick full-buffer drain, timestamps across wrap, signed XYZ, flags, duplicate CLOSE')
    assert raw('START',2).state=='LIVE'
    refused(lambda:raw('START',1),'RAW_BUFFER_PROTECTED')
    index=0
    for _ in range(170):
        p.write(b'!22\n')
        f=raw('PULL',2,index)
        assert f.count==22
        for row in SAMPLE.iter_unpack(f.payload):
            index+=1
            assert row[0]==(0xffff0000+10000*(4031+index))&0xffffffff
    assert raw('STOP',2).reason=='USER'
    assert raw('CLOSE',2,index).state=='SAVED'
    refused(lambda:raw('START',1),'RAW_ID_MISMATCH')
    assert link.status()['state']=='IDLE'
    print('PASS 3740 continuous ticks through ring reuse, manual stop, stale start rejected, legacy STATUS intact')


def sensor(process,wrong_chip):
    port=Pipe(process)
    link=Link(port)
    hello=link.hello()
    config=hello['magnetometer']
    assert config['configuration_matches']!=wrong_chip and not config['identity_verified']
    if wrong_chip:
        assert config['registers']['0x0D']==42 and not hello['sensor_ok']
        exchange(link,'START',31,1)
        port.write(b'!1\n')
        row=next(EVIDENCE.iter_unpack(exchange(link,'EVID1',31,1).payload))
        assert row[-2:]==(2,254)
        print('PASS foreign ID unverified, no fabricated readings')
        return
    assert (config['odr_hz'],config['range_gauss'],config['osr'],config['mode'])==(200,8,512,'continuous')
    port.write(b'?1 6 25789 -26000 4\n')
    port.write(b'!81\n')
    assert link.reference('EQ')[:3]==[25789,-26000,4]
    port.write(b'?1 6 27200 -26000 4\n')
    port.write(b'!81\n')
    assert link.reference('STRETCH',12)[:3]==[27200,-26000,4]
    exchange(link,'START',31,1)
    cfg=exchange(link,'CONFIG',31,1)
    assert cfg['temperature_raw_c']==23.0625 and cfg['temperature_read_us']==config['temperature_read_us']
    for case in ('1 6 25001 -27654 37','4 6 9 8 7','-1 6 5 5 5','1 3 -257 126 0','3 6 400 500 600',
                 '5 6 32767 -32768 9','5 6 32765 -32765 9'):
        port.write(('?'+case+'\n').encode())
        port.write(b'!1\n')
    rows=list(EVIDENCE.iter_unpack(exchange(link,'EVID1',31,1).payload))
    assert [r[1:] for r in rows]==[(25001,-27654,37,1,1,6),(0,0,0,4,0,0),(0,0,0,0,2,255),
        (-257,126,0,1,2,3),(400,500,600,3,3,6),(32767,-32768,9,5,3,6),(32765,-32765,9,5,1,6)]
    assert exchange(link,'CONFIG',31,1)==cfg
    exchange(link,'STOP',31,1)
    exchange(link,'CLOSE',31,1,len(rows))
    port.write(b'#25\n')
    exchange(link,'START',31,2)
    cfg=exchange(link,'CONFIG',31,2)
    assert cfg['odr_hz']==100 and cfg['configuration_matches'] is False
    print('PASS documented configuration, strong EQ/hold, timestamp, flags, short reads and changed range/rate guard')


def run(fn,*args):
    binary=ROOT/'.work/m81d-firmware/raw-firmware.exe'
    with subprocess.Popen([str(binary),*args],stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as process:
        try:
            fn(process)
        finally:
            process.stdin.close()
            assert process.wait(5)==0


if __name__=='__main__':
    run(exercise)
    run(lambda p:sensor(p,False))
    run(lambda p:sensor(p,True),'42')
