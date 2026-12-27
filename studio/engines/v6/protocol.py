"""VS5 serial framing. No text scraping, no browser, no timing assumptions about release."""
import csv, json, time, secrets, pathlib, math
class ProtocolError(RuntimeError): pass
class DeviceError(ProtocolError): pass
class CompatibilityError(ProtocolError): pass

def fnv(payload):
    h=2166136261
    for c in payload: h=((h^c)*16777619)&0xffffffff
    return h

def finite(s):
    x=float(s)
    if not math.isfinite(x):raise ProtocolError('Non-finite device value')
    return x

def ports():
    try:
        from serial.tools.list_ports import comports
        return [(p.device,p.description) for p in comports()]
    except Exception:return []

def open_port(name):
    try:import serial
    except ImportError:raise ProtocolError('PySerial missing. Run the setup launcher.')
    # Open only after setting control lines. Some USB bridges still reset on open.
    p=serial.Serial(port=None,baudrate=115200,timeout=.12,write_timeout=2,bytesize=8,parity='N',stopbits=1,xonxoff=False,rtscts=False,dsrdtr=False)
    p.port=name.strip();p.dtr=False;p.rts=False;p.open();return p

class Link:
    def __init__(self,port,logger=lambda s:None):
        self.boot_messages=0
        self.port=port;self.log=logger;self.buf=bytearray();self.seq=secrets.randbelow(1000000000)+1
    def close(self):
        self.port.close()
    def send(self,op,*args):
        self.seq=self.seq%2000000000+1;cmd='|'.join(['VS5',str(self.seq),op,*map(str,args)])
        if op=='RAW1':
            cmd+=f'|{fnv(cmd.encode("ascii")):08x}'
        self.log('> '+cmd);raw=(cmd+'\n').encode('ascii');w=self.port.write(raw)
        if w!=len(raw):raise ProtocolError('Incomplete serial write')
        return self.seq
    def line(self,deadline):
        # Use persistent buffer; read timeouts may split lines. Discard nonprotocol boot text.
        while time.monotonic()<deadline:
            if b'\n' in self.buf:
                p,_,rest=self.buf.partition(b'\n');self.buf=bytearray(rest)
                s=p.rstrip(b'\r').decode('ascii','replace');self.log('< '+s)
                if s=='VIBRASENSE5 READY 115200':
                    self.boot_messages+=1
                if s.startswith(('VS1,','VS1|')):
                    raise CompatibilityError('VS1 traffic detected. This client requires VS5.0 or VS5.1 buffered firmware.')
                a=s.split('|')
                if len(a)>=3 and a[0]=='VS5' and 0<len(a[1])<=10 and a[1].isdigit():return int(a[1]),a[2],a[3:]
                continue
            waiting=getattr(self.port,'in_waiting',0);data=self.port.read(max(1,min(4096,waiting)))
            if data:self.buf.extend(data)
            if len(self.buf)>65536:self.buf.clear();raise ProtocolError('Serial line exceeded limit')
        raise ProtocolError('No complete VS5 reply. Check the USB data cable, driver, port and firmware family. Keep a buffered board powered.')
    def receive(self,seq,deadline):
        while True:
            i,k,a=self.line(deadline)
            if i!=seq:continue
            if k=='ERR':raise DeviceError(a[0] if a else 'DEVICE_ERROR')
            return k,a
    def request(self,op,*args,expect=None,timeout=2.):
        seq=self.send(op,*args);k,a=self.receive(seq,time.monotonic()+timeout)
        if expect and k!=expect:raise ProtocolError(f'{op}: expected {expect}, got {k}')
        return a
    def capabilities(self):
        caps=self.request('CAPS',expect='CAPS',timeout=.6)
        if (len(caps)<2 or caps[0]!='M1' or not caps[1].isascii() or
                not caps[1].isdigit() or len(caps[1])>10 or int(caps[1])>=2**32):
            raise ProtocolError('Malformed M1 capabilities or boot identifier.')
        return {'boot_id':caps[1], 'capabilities':caps[2:]}

    def hello(self):
        for attempt in range(3):
            try:
                a=self.request('HELLO',expect='HELLO',timeout=1.4)
                if len(a)!=6:
                    raise ProtocolError('Malformed VS5 HELLO. Expected six fields.')
                if a[0] not in ('5.0','5.1') or a[1:3]!=['QMC5883L','100']:
                    raise CompatibilityError(
                        f'Wrong firmware or sensor protocol. Board reports VS{a[0][:32]}, {a[1][:32]}, '
                        f'{a[2][:12]} Hz. Supported: VS5.0 or VS5.1, QMC5883L, 100 Hz.')
                if any(x not in ('0','1') for x in a[3:5]) or a[5] not in ('IDLE','ARMED','RECORDING','DONE'):
                    raise ProtocolError('Malformed HELLO flags or state.')
                info = {'firmware':a[0],'sensor_ok':a[3]=='1','lcd_ok':a[4]=='1','state':a[5],
                        'nominal_hz':100, 'capabilities':[], 'buffer_ticks':3200}
                if a[0]=='5.1':
                    try:
                        info.update(self.capabilities())
                    except CompatibilityError:
                        raise
                    except ProtocolError as exc:
                        # Early 5.1 firmware has no CAPS. Never assume enhanced features.
                        self.log('CAPS unavailable. Boot identity unverified. '+str(exc))
                if 'EVID1' in info['capabilities']:
                    from .raw1 import exchange
                    info['magnetometer']=exchange(self,'CONFIG',int(info['boot_id']))
                return info
            except CompatibilityError:
                raise
            except ProtocolError as exc:
                if attempt==2:
                    raise ProtocolError(f'Handshake failed. {exc} Expected VS5.0 or VS5.1 at 115200 baud.') from exc
                time.sleep(.25)

    def status(self):
        a=self.request('STATUS',expect='STATUS')
        try:
            if (len(a)!=16 or a[0] not in ('IDLE','ARMED','RECORDING','DONE')
                    or any(a[i] not in ('0','1') for i in (4,5,6,7,14))
                    or not 0<=int(a[1])<2**32 or not 0<=int(a[2])<=3200
                    or not 0<=int(a[12])<=3 or any(not -32768<=int(x)<=32767 for x in a[9:12])):
                raise ValueError()
            return dict(state=a[0],capture_id=int(a[1]),count=int(a[2]),onset=int(a[3]),eq=a[4]=='1',
                        stretch=a[5]=='1',sensor_ok=a[6]=='1',lcd_ok=a[7]=='1',temp=finite(a[8]),
                        xyz=list(map(int,a[9:12])),valid=int(a[12]),max_field=int(a[13]),
                        temp_pending=a[14]=='1',reason=a[15])
        except (ValueError,ProtocolError) as exc:
            raise ProtocolError('Malformed STATUS response.') from exc

    def reference(self,op,mm=0):
        a=self.request(op,*([f'{mm:.3f}'] if op=='STRETCH' else []),expect=op)
        if len(a)!=6:raise ProtocolError('Malformed reference')
        return [finite(x) for x in a]
    def arm(self,seconds=None):
        a=self.request('ARM',*(() if seconds is None else (seconds,)),expect='ARMED')
        if len(a)!=1 or not 0<int(a[0])<2**32:
            raise ProtocolError('Invalid ARMED capture ID')
        return int(a[0])
    def meta(self):
        a=self.request('META',expect='META')
        if len(a)!=20:raise ProtocolError('Malformed META')
        m=dict(capture_id=int(a[0]),count=int(a[1]),onset=int(a[2]),reason=a[3],stretch_mm=finite(a[4]),temp_start=finite(a[5]),temp_end=finite(a[6]),max_field=int(a[7]),eq=list(map(finite,a[8:11])),eq_sd=list(map(finite,a[11:14])),held=list(map(finite,a[14:17])),held_sd=list(map(finite,a[17:20])))
        if not 0<=m['count']<=3200 or not -1<=m['onset']<m['count']:raise ProtocolError('Invalid capture metadata')
        if m['reason'].startswith('MOTION_'):
            # The fixed-width VS5 META slots are unused in this mode.
            for key in ('eq','eq_sd','held','held_sd'):
                m[key]=None
            m['stretch_mm']=m['stretch_mm'] or None
        return m
    def block(self,cid,start,count,cancelled=lambda:False):
        last=None
        for _ in range(3):
            if cancelled():
                raise InterruptedError('Download cancelled. Verified blocks are preserved.')
            try:
                seq=self.send('GET',cid,start,count);deadline=time.monotonic()+4;data=[];raw=bytearray()
                while True:
                    k,a=self.receive(seq,deadline)
                    if k=='DATA':
                        if len(a)!=2 or int(a[0])!=cid:raise ProtocolError('Capture ID mismatch')
                        vals=tuple(map(int,a[1].split(',')))
                        if len(vals)!=7 or vals[0]!=start+len(data) or len(data)>=count:raise ProtocolError('Missing/duplicate sample index')
                        if not 0<=vals[1]<2**32 or any(not -32768<=v<=32767 for v in vals[2:5]) or not 0<=vals[5]<=255 or vals[6] not in (0,1,2,3):raise ProtocolError('Invalid raw reading')
                        data.append(vals);raw.extend((a[1]+'\n').encode('ascii'))
                    elif k=='END':
                        if len(a)!=4 or list(map(int,a[:3]))!=[cid,start,count] or len(data)!=count or int(a[3],16)!=fnv(raw):raise ProtocolError('Block checksum/count mismatch')
                        if hasattr(self,'verified_blocks'):
                            self.verified_blocks.append({'start':start,'count':count,'fnv1a':a[3],'attempts':_+1})
                        return data
                    else:raise ProtocolError('Unexpected block reply')
            except (ProtocolError,ValueError) as e:last=e
        raise ProtocolError(f'Block {start} could not be retrieved: {last}. Capture remains on ESP32; reconnect and recover.')
    def download(self,path,progress=lambda a,b:None,*,expected_id=None,cancelled=lambda:False):
        path=pathlib.Path(path)
        path.mkdir(parents=True,exist_ok=True)
        m=self.meta()
        if expected_id is not None and m['capture_id']!=expected_id:
            raise ProtocolError('META capture ID differs from the armed capture. Download refused.')
        if any((path/name).exists() for name in ('raw.csv','raw_partial.csv','metadata.json')):
            raise FileExistsError('A new transfer directory is required.')
        self.verified_blocks=[]
        m['blocks']=self.verified_blocks
        metadata=path/'metadata.json'
        metadata.write_text(json.dumps(m,indent=2),encoding='utf-8')
        partial=path/'raw_partial.csv';final=path/'raw.csv';rows=[]
        with partial.open('w',newline='',encoding='utf-8') as f:
            w=csv.writer(f);w.writerow(['index','t_us','bx','by','bz','status','valid']);f.flush()
            for i in range(0,m['count'],40):
                block=self.block(m['capture_id'],i,min(40,m['count']-i),cancelled)
                w.writerows(block)
                f.flush()
                rows.extend(block)
                with (path/'blocks.jsonl').open('a',encoding='utf-8') as journal:
                    print(json.dumps(self.verified_blocks[-1]),file=journal)
                progress(len(rows),m['count'])
        metadata.write_text(json.dumps(m,indent=2),encoding='utf-8')
        partial.replace(final);return m,rows
