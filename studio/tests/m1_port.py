"""Byte-level test instrument. Replays archived data in disposable test profiles only."""
import csv
import io
import json
import threading
import zipfile
from pathlib import Path
from engines.v6.protocol import fnv

ROOT=Path(__file__).resolve().parents[1]


def archived_release():
    prefix='VibraSense_6/validation/reference_learning/case0_A12/'
    with zipfile.ZipFile(ROOT/'archives/VibraSense6_Original_Unmodified.zip') as archive:
        meta=json.loads(archive.read(prefix+'metadata.json'))
        reader=csv.reader(io.StringIO(archive.read(prefix+'raw.csv').decode()))
        next(reader)
        rows=[tuple(map(int,row)) for row in reader]
    return meta, rows


class BufferedPort:
    def __init__(self,version='5.1',enhanced=True):
        self.meta,self.rows=archived_release()
        self.version=version
        self.enhanced=enhanced
        self.stage='IDLE'
        self.eq=self.held=False
        self.sensor=self.lcd=True
        self.boot=31
        self.cid=1000
        self.buffer=bytearray()
        self.commands=[]
        self.threads=set()
        self.frames=[]
        self.fault=None
        self.pause=threading.Event()
        self.transfer=threading.Event()
        self.reason='COMPLETE'

    @property
    def in_waiting(self):
        return len(self.buffer)

    def read(self,n):
        size=min(n,83)
        chunk=bytes(self.buffer[:size])
        del self.buffer[:size]
        return chunk

    def close(self):
        self.buffer.clear()

    def write(self,command):
        self.threads.add(threading.get_ident())
        _,seq,op,*args=command.decode().strip().split('|')
        self.commands.append((op,*args))
        def reply(kind,*values):
            line='|'.join(['VS5',seq,kind,*map(str,values)])+'\n'
            self.buffer.extend(line.encode('ascii'))
            if len(self.frames)<14:
                self.frames.append(line.strip())
        m=self.meta
        if op=='HELLO':
            reply('HELLO',self.version,'QMC5883L',100,int(self.sensor),int(self.lcd),self.stage)
        elif op=='CAPS':
            if self.enhanced:
                reply('CAPS','M1',self.boot,'NEG','CUE','POST','LCD')
            else:
                reply('ERR','UNKNOWN_COMMAND')
        elif op=='STATUS':
            if self.stage=='ARMED' and self.fault!='hold':
                self.stage='IDLE' if self.fault=='reboot' else 'DONE'
                self.eq=self.held=False
            reply('STATUS',self.stage,self.cid,len(self.rows),m['onset'],int(self.eq),int(self.held),
                  int(self.sensor),int(self.lcd),m['temp_start'],535,4068,4457,1,m['max_field'],0,self.reason)
        elif op=='EQ':
            self.eq=True
            self.held=False
            reply(op,*m['eq'],*m['eq_sd'])
        elif op=='NEG':
            reply(op,-950,1600,-3500,8,8,8)
        elif op=='STRETCH':
            self.held=True
            reply(op,*m['held'],*m['held_sd'])
        elif op=='ARM':
            self.cid+=1
            self.stage='ARMED'
            self.reason='COMPLETE'
            reply('ARMED',self.cid)
        elif op=='CANCEL':
            self.stage='DONE'
            self.reason='CANCELLED'
            reply('OK','CANCELLED')
        elif op=='META':
            reply(op,self.cid+int(self.fault=='wrong_meta'),len(self.rows),m['onset'],self.reason,
                  m['stretch_mm'],m['temp_start'],m['temp_end'],m['max_field'],
                  *m['eq'],*m['eq_sd'],*m['held'],*m['held_sd'])
        elif op=='GET':
            cid,start,count=map(int,args)
            if start==40 and self.fault=='interrupted':
                raise OSError('Test USB interruption')
            if start==40 and self.fault=='pause':
                self.transfer.set()
                self.pause.wait(3)
            payload=[]
            for row in self.rows[start:start+count]:
                data=list(row)
                if self.fault=='duplicate' and data[0]==1:
                    data[0]=0
                if self.fault=='clipping' and data[0]==130:
                    data[2]=25000
                text=','.join(map(str,data))
                payload.append(text)
                reply('DATA',cid+int(self.fault=='wrong_id'),text)
            checksum=fnv(('\n'.join(payload)+'\n').encode())
            reply('END',cid,start,count,f'{checksum:08x}')
        else:
            reply('OK')
        return len(command)
