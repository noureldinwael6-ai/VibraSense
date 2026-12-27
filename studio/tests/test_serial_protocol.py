"""Real VS5 Python link exercised against a deterministic fake byte-stream.
Does not replace a physical ESP32/USB bridge acceptance test.
"""
import json
import re
from pathlib import Path
import pytest
from engines.v6.protocol import Link,fnv,ProtocolError


class FakePort:
    def __init__(self,corrupt_first=False,wrong_indices=False):
        self.buffer=bytearray(b'ESP32 BOOT\r\n')
        self.corrupt_first=corrupt_first
        self.wrong_indices=wrong_indices
        self.block_attempts=0
        self.timeout=.12
        self.closed=False
    @property
    def in_waiting(self):return len(self.buffer)
    def read(self,n):
        # Simulate split USB serial reads.
        n=min(n,7,len(self.buffer))
        data=bytes(self.buffer[:n]);del self.buffer[:n]
        return data
    def write(self,data):
        command=data.decode('ascii').strip().split('|')
        assert command[0]=='VS5'
        seq=int(command[1]);op=command[2]
        def frame(kind,*parts):
            line='|'.join(['VS5',str(seq),kind,*[str(x) for x in parts]])+'\n'
            self.buffer.extend(line.encode('ascii'))
        if op=='HELLO':frame('HELLO','5.1','QMC5883L',100,1,1,'IDLE')
        elif op=='STATUS':frame('STATUS','IDLE',7,3,1,1,1,1,1,24.9,500,4100,4400,1,9000,0,'NONE')
        elif op=='META':
            frame('META',7,3,1,'COMPLETE',35,24.8,24.9,15000,500,4100,4400,8,8,8,2200,6700,13000,8,8,8)
        elif op=='GET':
            cid,start,count=map(int,command[3:]);self.block_attempts+=1
            values=[]
            for i in range(start,start+count):
                index=i+1 if self.wrong_indices else i
                payload=f'{index},{i*10000},{100+i},{200+i},{300+i},5,1'
                values.append(payload);frame('DATA',cid,payload)
            digest=fnv(('\n'.join(values)+'\n').encode('ascii'))
            if self.corrupt_first and self.block_attempts==1:digest^=0xff
            frame('END',cid,start,count,f'{digest:08x}')
        else:frame('OK')
        return len(data)
    def close(self):self.closed=True


def test_link_handshake_and_status_with_split_lines():
    link=Link(FakePort())
    h=link.hello()
    assert h['firmware']=='5.1'
    assert h['sensor_ok'] and h['lcd_ok']
    s=link.status()
    assert s['xyz']==[500,4100,4400]
    assert s['temp']==pytest.approx(24.9)
    assert s['valid']==1


def test_checksum_retry_works_without_silent_corruption():
    fake=FakePort(corrupt_first=True)
    link=Link(fake)
    result=link.block(7,0,3)
    assert len(result)==3
    assert result[0]==(0,0,100,200,300,5,1)
    assert fake.block_attempts==2


def test_corrupted_indices_rejected_not_saved():
    fake=FakePort(wrong_indices=True)
    link=Link(fake)
    with pytest.raises(ProtocolError,match='could not be retrieved'):
        link.block(7,0,3)
    assert fake.block_attempts==3


def test_completed_download_writes_verified_csv(tmp_path):
    link=Link(FakePort())
    meta,rows=link.download(tmp_path)
    assert meta['count']==3
    assert len(rows)==3
    assert (tmp_path/'metadata.json').is_file()
    content=(tmp_path/'raw.csv').read_text()
    assert 'index,t_us,bx,by,bz,status,valid' in content
    assert '2,20000,102,202,302,5,1' in content
    assert not (tmp_path/'raw_partial.csv').exists()
