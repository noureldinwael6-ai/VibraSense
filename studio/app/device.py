"""One serial owner for all pages. VS5 and VS5.1, without COM-port takeover."""
from __future__ import annotations
import errno
import threading,time,math,random,collections,json,statistics,secrets
from functools import wraps
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from . import acquisition, raw_recording, magnetic, sensor_diagnostics, recording_limits, packet_log
from . import recording_workflow, hold, adaptive
from engines.v6 import raw1
from pathlib import Path
from . import storage,science
from engines.v6.protocol import Link,ports,open_port,DeviceError,ProtocolError,CompatibilityError


class DemonstrationLink:
    """Deterministic test fixture, NEVER identified as physical measurement."""
    def __init__(self):
        self.n=0;self.start=time.monotonic();self.mode='IDLE';self.eq=[535.,4068.,4457.];self.held=[2235.,6778.,13462.];self.eq_ok=False;self.held_ok=False;self.last=None;self.temp=24.8;self.capture_id=secrets.randbits(31)
    def hello(self):return {'firmware':'SIMULATOR','sensor_ok':True,'lcd_ok':True,'state':self.mode,'simulated':True,'capabilities':['NEG','POST'],'nominal_hz':100,'buffer_ticks':3200}
    def status(self):
        self.n+=1;t=time.monotonic()-self.start
        b=[int(self.eq[0]+10*math.sin(t*1.5)),int(self.eq[1]+7*math.sin(t)),int(self.eq[2]+9*math.cos(t))]
        return {'state':self.mode,'capture_id':self.capture_id,'count':len(self.last[1]) if self.last else 0,
                'onset':80 if self.last else -1,'eq':self.eq_ok,'stretch':self.held_ok,'sensor_ok':True,'lcd_ok':True,
                'temp':self.temp,'xyz':b,'valid':1,'max_field':max(map(abs,b)),'temp_pending':False,'reason':'DEMO'}
    def reference(self,op,mm=35):
        if op=='EQ':self.eq_ok=True;self.held_ok=False
        if op=='NEG':
            return [-1165.,1358.,-4548.,7,7,7]
        if op=='STRETCH':
            if not self.eq_ok:raise DeviceError('SET_EQUILIBRIUM')
            self.held_ok=True
        return (self.eq if op=='EQ' else self.held)+[7,7,7]
    def arm(self,seconds=20):
        self.seconds=seconds
        if not self.eq_ok or not self.held_ok:raise DeviceError('SET_BOTH_REFERENCES')
        self.capture_id+=1;self.mode='RECORDING';return self.capture_id
    def download(self,path,progress=lambda a,b:None):
        import csv
        path=Path(path);path.mkdir(parents=True,exist_ok=True)
        N=self.seconds*100+85;f=.35;eq=self.eq;held=self.held;rng=random.Random(83+self.capture_id)
        rows=[]
        for i in range(N):
            t=i*.01
            y=1. if t<.8 else math.exp(-f*(t-.8))*math.cos(8.5*(t-.8))
            B=[round(eq[j]+y*(held[j]-eq[j])+rng.gauss(0,6)) for j in range(3)]
            rows.append((i,10000*i,*B,5,1))
        meta={'capture_id':self.capture_id,'count':N,'onset':83,'reason':'COMPLETE','stretch_mm':self._mm,'temp_start':self.temp,'temp_end':self.temp,
              'max_field':max(abs(r[j]) for r in rows for j in (2,3,4)),'eq':eq,'held':held,'eq_sd':[7,7,7],'held_sd':[7,7,7]}
        with (path/'raw_partial.csv').open('w',newline='') as fh:
            w=csv.writer(fh);w.writerow(['index','t_us','bx','by','bz','status','valid']);w.writerows(rows)
        (path/'raw_partial.csv').replace(path/'raw.csv');(path/'metadata.json').write_text(json.dumps(meta,indent=2))
        self.last=(meta,rows);progress(N,N);self.mode='DONE';self.eq_ok=False;self.held_ok=False;return meta,rows
    def meta(self):return self.last[0] if self.last else None
    def send(self,op,*args):return 1
    def request(self,op,*args,expect=None,timeout=2):return ['DEMO']
    def close(self):self.mode='IDLE'


# All physical serial calls, including polling and LCD requests, run on a single owner.
# A capture occupies that owner until the frozen recording is handed to analysis.
def serialized(method):
    @wraps(method)
    def invoke(self,*args,**kwargs):
        if self.busy:
            raise ValueError('A capture or raw-data download is active. Finish or cancel it first.')
        def dispatch():
            if self.busy:
                raise ValueError('Acquisition already in progress.')
            return method(self,*args,**kwargs)
        return self.owner.submit(dispatch).result()
    return invoke


class SessionChanged(ProtocolError):
    pass


class DeviceManager:
    def __init__(self):
        self.owner=ThreadPoolExecutor(max_workers=1,thread_name_prefix='VS5-serial')
        self.analysis=ThreadPoolExecutor(max_workers=1,thread_name_prefix='VS5-analysis')
        self._lock=threading.RLock()
        # Only marker writers and final export share this gate. Receiving a
        # packet or requesting STOP must never wait for a UI marker to finish.
        self._marker_lock=threading.Lock()
        self.hold_cancel=threading.Event()
        self.hold_status=dict(active=False)
        self.stop=threading.Event()
        self.capture_thread=None
        self.busy_now=False
        self.messages=collections.deque(maxlen=100)
        self.history=collections.deque(maxlen=150)
        self.link=None
        self.last_error=''
        self._close()

    @property
    def busy(self):
        return self.busy_now or bool(self.capture_thread and self.capture_thread.is_alive())

    @property
    def source(self):
        return 'demo' if self.demo else 'physical'

    def log(self,message):
        with self._lock:
            self.messages.append({'time':storage.now(),'message':str(message)[:320]})

    def port_list(self):
        return [{'port':p,'description':name} for p,name in ports()]

    def clear_references(self):
        self.refs={}
        self.reference_experiment=None
        self.next_reference='EQ'

    def _close(self):
        if self.link:
            try:
                self.link.close()
            except OSError as exc:
                self.log(str(exc))
        self.link=None
        self.port=None
        self.identity=None
        self.demo=False
        self.phase='disconnected'
        self.mode='ready'
        self.last_poll=0
        self.next_poll=0
        self.status_failures=0
        self.connection_event=self.link_issue=self.link_message=''
        self._poll_future=None
        self._reidentify=False
        self.raw_board=self.raw_key=None
        self.raw_progress={}
        self.raw_active=False
        self._boot_messages=0
        self._boot_checked=0
        self._last_restart=None
        self.pending_capture_id=None
        self.last_status=None
        self.current_experiment=None
        self.last_trial=None
        self.progress=0
        self.progress_message=''
        self._lcd_supported=False
        self.buffer_saved=False
        self.history.clear()
        self.clear_references()

    @serialized
    def connect(self,port_name):
        port_name=port_name.strip()
        if not port_name:
            raise ValueError('Choose a port or select Demo.')
        if self.link:
            if self.port.casefold()==port_name.casefold():
                # Retrying Connect is never permission to pulse the USB control lines.
                return self.state()
            current=self.state()
            if current['can_recover'] or self.raw_pending or current['connection_state']!='connected':
                raise ValueError('Check the current buffer before changing ports. Disconnect explicitly to switch.')
        self._close()
        self.last_error=''
        demo=port_name=='DEMO'
        try:
            link=DemonstrationLink() if demo else Link(open_port(port_name),self.log)
        except Exception as exc:
            self.last_error=f'Cannot open {port_name}: {exc}. Check driver, USB cable and busy serial monitors.'
            raise ValueError(self.last_error) from exc
        try:
            identity=link.hello()
        except Exception as exc:
            link.close()
            self.last_error=f'ESP32 handshake failed: {exc}'
            raise ValueError(self.last_error) from exc
        self.port=port_name
        self.demo=demo
        self.identity=identity
        self._lcd_supported=identity.get('firmware')=='5.1' and identity.get('lcd_ok')
        self.phase='connected'
        self._boot_messages=getattr(link,'boot_messages',0)
        self._boot_checked=time.monotonic()
        self.link=link
        # A valid HELLO followed by one missed STATUS still owns the open handle.
        try:
            status=self._read_status()
        except ProtocolError:
            return self.state()
        if status['state']=='IDLE':
            self._ui('READY')
        self.log('Connected to '+('Demo' if demo else 'ESP32 on '+port_name))
        return self.state()

    @serialized
    def disconnect(self):
        self._close()
        self.last_error=''
        self.log('Disconnected')
        return self.state()

    @staticmethod
    def _verified_motion_files(trial,folder):
        import hashlib
        expected=trial['analysis'].get('input_sha256',{})
        return all(hashlib.sha256((folder/name).read_bytes()).hexdigest()==expected.get(name)
                   for name in ('raw.csv','metadata.json'))

    def _saved_buffer(self,st):
        saved=storage.saved_capture(st['capture_id'])
        if not saved or not st.get('reason','').startswith('MOTION_'):
            return saved
        # A reused random ID must not authorize replacing an interrupted transfer.
        if any(acquisition.pending(st['capture_id'])):
            return None
        trial=storage.get_trial(saved['id'])
        folder=Path(trial['folder'])
        try:
            meta=json.loads((folder/'metadata.json').read_bytes())
            if (meta.get('protocol')!='VS5-MOTION1' or meta.get('count')!=st['count']
                or meta.get('reason')!=st['reason']
                or meta.get('identity',{}).get('boot_id')!=self.identity.get('boot_id')
                or not self._verified_motion_files(trial,folder)):
                return None
        except (ValueError,OSError):
            return None
        return saved

    def _observe(self,st):
        saved=(st['state']=='DONE' and not self.demo and self._saved_buffer(st) is not None)
        with self._lock:
            if self.status_failures:
                self.log('Fresh STATUS received on the existing connection.')
            self.status_failures=0
            self.link_issue=self.link_message=''
            previous=self.last_status
            self.last_status=st
            self.last_poll=time.monotonic()
            self.next_poll=self.last_poll+.22
            self.buffer_saved=saved
            pc=self.refs.get('adaptive')
            if self.refs and ((not pc and not st.get('eq')) or not st.get('sensor_ok') or
                              (pc and (not self.raw_board or self.raw_board.state!='SAVED' or
                                       (self.raw_board.boot,self.raw_board.rid)!=pc)) or
                              st['state'] in ('ARMED','RECORDING') or
                              (previous and previous['capture_id']!=st['capture_id']) or
                              (not pc and self.next_reference=='ARM' and not st.get('stretch'))):
                self.clear_references()
            if st['sensor_ok'] and st['valid']==1:
                self.history.append((self.last_poll,st['xyz']))
            else:
                self.history.clear()

    def _communication_problem(self,exc):
        """Keep the last receipt for diagnosis. Only definitive transport loss closes a handle."""
        port=getattr(self.link,'port',None)
        removed=(getattr(exc,'errno',None) in (errno.ENODEV,errno.ENXIO)
                 or getattr(exc,'winerror',None)==1167)
        if isinstance(exc,OSError) and not removed and getattr(port,'port',None)==self.port:
            # Windows pySerial may wrap the original error code in a string.
            try:
                from serial.tools.list_ports import comports
                removed=self.port.casefold() not in {p.device.casefold() for p in comports()}
            except (ImportError,OSError):
                pass  # An unavailable port list is not proof of removal.
        closed=removed or getattr(port,'is_open',True) is False
        with self._lock:
            self.status_failures+=1
            self.history.clear()
            self.next_poll=time.monotonic()+min(3.,.4*2**min(3,self.status_failures-1))
            self.link_issue='transport_error' if isinstance(exc,OSError) else 'status_interrupted'
            self.link_message='No reliable status. Keeping this port open and retrying. Keep the board powered.'
            if isinstance(exc,CompatibilityError):
                self.clear_references()
                self._lcd_supported=False
                self._reidentify=True
                self.link_issue='incompatible_protocol'
                self.link_message=str(exc)
            if closed:
                self.link_issue='port_removed' if removed else 'port_closed'
                self.link_message=('Serial port no longer detected. Check USB and power.' if removed else
                                   'Serial handle closed. Check the port before reconnecting.')
                self.clear_references()
                self._lcd_supported=False
                self.phase='disconnected'
                link,self.link=self.link,None
                try:
                    link.close()
                except OSError as close_error:
                    self.log(close_error)
            self.log(f'{self.link_issue} ({self.status_failures}): {exc}')

    def _check_boot(self,verify):
        """CAPS is read-only. Never infer a reboot from a timeout or a bad sensor."""
        changed=getattr(self.link,'boot_messages',0)!=self._boot_messages
        observed=None
        if not changed and 'boot_id' in self.identity and (
                verify or self.status_failures or time.monotonic()-self._boot_checked>=5):
            caps=self.link.capabilities()
            self._boot_checked=time.monotonic()
            observed=caps['boot_id']
            changed=(observed!=self.identity['boot_id']
                     or self.link.boot_messages!=self._boot_messages)
        if changed:
            with self._lock:
                self._last_restart=dict(previous=self.identity.get('boot_id'),observed=observed,
                                        banner=self.link.boot_messages!=self._boot_messages,
                                        detected_at=storage.now())
                self.clear_references()
                self.last_status=None
                self.last_poll=0
                self.buffer_saved=False
                self.raw_board=self.raw_key=None
                self.raw_progress={}
                self.connection_event='board_restarted'
                self._lcd_supported=False
                self._reidentify=True
            raise SessionChanged('Board restarted. Check the current buffer and repeat the references.')

    def _read_status(self,*,attempts=1,verify=False):
        """Owner thread only. Retry reads, never a command that changes instrument state."""
        for attempt in range(attempts):
            try:
                if self._reidentify:
                    identity=self.link.hello()
                    self.identity=identity
                    self._lcd_supported=identity['firmware']=='5.1' and identity['lcd_ok']
                    self._boot_messages=self.link.boot_messages
                    self._boot_checked=time.monotonic()
                    self._reidentify=False
                st=self.link.status()
                self._check_boot(verify or (self.busy and st['state']=='DONE' and not st['temp_pending']))
                if 'RAW1' in self.identity.get('capabilities',[]) and not self.busy:
                    board=raw1.exchange(self.link,'INFO',int(self.identity['boot_id']))
                    if board.state=='SAVED' and (board.boot,board.rid)!=self.raw_key:
                        # Reattach the last local CSV after a receiver restart, without reading it on every poll.
                        self.raw_progress={}
                        self.raw_key=board.boot,board.rid
                        try:
                            path=raw_recording.directory(*self.raw_key)/'metadata.json'
                            receipt=json.loads(path.read_text(encoding='utf8'))
                            if (receipt['boot_id'],receipt['recording_id'],receipt['rows'],receipt['port'])==(
                                    board.boot,board.rid,board.tail,self.port):
                                self.raw_progress={'saved':board.tail,'receipt':receipt}
                        except (OSError,ValueError,KeyError,TypeError):
                            self.log('RAW1 archive not found for this board and profile.')
                    self.raw_board=board
                    if (board.state=='SAVED' and self.phase=='raw_interrupted'
                            and self.raw_progress.get('receipt',{}).get('rows')==board.tail):
                        self.log('RAW1 final acknowledgement confirmed by board status.')
                        self.phase='connected'
                        self.last_error=''
                        self.progress_message='Raw evidence saved.'
                    if self.raw_pending:
                        self.clear_references()
            except SessionChanged as exc:
                self._communication_problem(exc)
                self.link_issue='board_restarted'
                self.link_message=str(exc)
                raise
            except (ProtocolError,OSError,ValueError) as exc:
                self._communication_problem(exc)
                if not self.link or isinstance(exc,CompatibilityError) or attempt+1==attempts:
                    raise ProtocolError(self.link_message) from exc
                time.sleep(.1*(attempt+1))
                continue
            self._observe(st)
            return st

    def poll(self,force=False):
        # Simultaneous HTTP clients share one in-flight read, even for diagnostics.
        future=None
        with self._lock:
            link=self.link
            if link and not self.busy:
                if self._poll_future is not None and not self._poll_future.done():
                    future=self._poll_future
                elif force or time.monotonic()>=self.next_poll:
                    future=self._poll_future=self.owner.submit(self._refresh,link,force)
        if future is not None:
            future.result()
        # A cached poll must release the outer RLock before state() computes
        # position and noise or formats the raw recording summary.
        return self.state()

    def _refresh(self,link,force):
        if link is not self.link or self.busy or (not force and time.monotonic()<self.next_poll):
            return
        try:
            self._read_status(verify=force)
        except ProtocolError:
            pass  # Report the retained handle, link issue and freshness via state().

    @property
    def raw_pending(self):
        return self.raw_board is not None and self.raw_board.state in ('LIVE','STOPPED')

    def state(self):
        with self._lock:
            now=time.monotonic()
            age=max(0.,now-self.last_poll) if self.last_poll else None
            busy=self.busy
            stale=bool(self.status_failures or age is None or age>2)
            st=dict(self.last_status or {})
            board_busy=(self.raw_pending or st.get('state') in ('ARMED','RECORDING')) and not stale
            connection=('disconnected' if not self.link else 'busy' if busy or board_busy else
                        'recovering' if 0<self.status_failures<3 else 'stale' if stale else 'connected')
            live=connection=='connected'
            sensor=('unavailable' if not live else 'sensor_fault' if not st['sensor_ok'] else
                    {0:'not_ready',1:'ready',2:'bus_error',3:'overflow_or_rail'}[st['valid']])
            if st:
                if not live or st.get('temp_pending'):
                    st['temp']=None
                if sensor!='ready':
                    st.update(xyz=None,position=None)
                    if not live:
                        st.update(valid=None,sensor_ok=None,lcd_ok=None)
            board=self.raw_board  # Immutable frame. Snapshot matching progress before releasing the lock.
            progress={**self.raw_progress,'active':self.raw_active}
            if progress.get('seen_rows'):
                progress['packet_age_s']=max(0.,now-self._preview_at)
            if self.raw_active and progress.get('guide'):
                progress['cue_ready']=self._cue_ready(now)
            result={'connected':bool(self.link),'demo':self.demo,'port':self.port,'identity':self.identity,
                    'phase':self.phase,'mode':self.mode,'last_error':self.last_error,'device':st,
                    'connection_state':connection,'connection_issue':self.link_issue,
                    'connection_message':self.link_message,'connection_event':self.connection_event,
                    'last_restart':dict(self._last_restart) if self._last_restart else None,
                    'sensor_state':sensor,'status_failures':self.status_failures,'status_stale':stale,
                    'last_trial':self.last_trial,'pending_capture_id':self.pending_capture_id,'capture_progress':self.progress,'capture_message':self.progress_message,
                    'motion_active':busy and not self.raw_active and getattr(self,'motion_active',False),
                    'current_experiment':self.current_experiment,'messages':list(self.messages)[-10:],'busy':busy,
                    'pc_reference':bool(self.refs.get('adaptive')),
                    'pc_release':busy and getattr(self,'pc_release',False),
                    'reference_experiment':self.reference_experiment,'next_reference':self.next_reference,
                    'can_recover':bool(self.link and not busy and not self.demo and st.get('state')=='DONE' and not self.buffer_saved),
                    'status_age_s':round(age,3) if age is not None else None,
                    'sensor_noise_counts':None,'poll_rate_hz':None}
            recent=[(t,xyz) for t,xyz in self.history if now-t<=4] if sensor=='ready' else []
        result['raw']={**board.summary(),**progress} if board is not None else None
        if st and live and not st.get('temp_pending'):
            st['temp']=acquisition.temperature(st.get('temp'))
        if sensor=='ready':
            st['position']={'z_mm':None,'reason':'Raw counts. Select a checked ruler for displacement.'}
        if len(recent)>=4 and recent[-1][0]>recent[0][0]:
            result['sensor_noise_counts']=[round(statistics.stdev(r[i] for _,r in recent),2) for i in range(3)]
            result['poll_rate_hz']=(len(recent)-1)/(recent[-1][0]-recent[0][0])
        return result

    def _ui(self,token,*args):
        if not self.link or self.raw_pending or not self._lcd_supported or self.status_failures or self._reidentify:
            return False
        if token=='HOLD' and 'LCD' not in self.identity.get('capabilities',[]):
            # Legacy 5.1's HOLD prompt prescribes a different stroke.
            return False
        extended=('NEG','RETURN','DOWNLOAD','ANALYZE','ACCEPT','RETEST')
        if token in extended and 'LCD' not in self.identity.get('capabilities',[]):
            token={'ACCEPT':'REVIEW','RETEST':'INVALID'}.get(token)
            if not token:
                return False
        try:
            self.link.request('UI',token,*args,expect='OK',timeout=.8)
            return True
        except (OSError,ProtocolError,ValueError) as exc:
            self.log('LCD status unavailable: '+str(exc))
            self._lcd_supported=False
            return False

    @serialized
    def set_mode(self,mode):
        screens={'ready':'READY','known':'CALIBRATION','unknown':'TEST','blind':'TEST',
                 'sensor':'SENSOR','simulation':'SIMULATION','air':'AIR'}
        if mode not in screens:
            raise ValueError('Unknown mode')
        if mode!=self.mode:
            self.clear_references()
        self.mode=mode
        if (self.last_status or {}).get('state') not in ('ARMED','RECORDING'):
            self._ui(screens[mode])
        return self.state()

    @serialized
    def reset_step(self,experiment_id=None):
        self.clear_references()
        if (self.last_status or {}).get('state') not in ('ARMED','RECORDING'):
            if experiment_id:
                group=science.summarize_experiment(experiment_id)
                self._ui('TRIAL',min(group['accepted']+1,group['target']),group['target'])
            else:
                self._ui('ZERO')
        return self.state()

    @serialized
    def capture_reference(self,op,stretch_mm=0,experiment_id=None):
        if not self.link:
            raise ValueError('Connect the ESP32 before taking a reference.')
        if not experiment_id and not self.demo:
            raise ValueError('Select the experiment before taking a physical reference.')
        exp=storage.get_experiment(experiment_id) if experiment_id else None
        config=exp['metadata'] if exp else {}
        enhanced=config.get('enhanced',False)
        check=self._read_status(attempts=2,verify=True)
        if self.raw_pending or check['state'] in ('ARMED','RECORDING'):
            raise ValueError('A recording is in progress on the board. Wait for the buffer.')
        if self.state()['can_recover']:
            raise ValueError('Recover the previous buffer before starting a new release.')
        caps=self.identity.get('capabilities',[])
        if enhanced and 'NEG' not in caps:
            raise ValueError('This firmware lacks an independent negative reference. Choose two-reference mode.')
        if config.get('post_seconds',20)!=20 and 'POST' not in caps:
            raise ValueError('This firmware uses a fixed recording window.')
        if exp:
            acquisition.bind_condition(exp,self.source,self.identity['firmware'],self.identity.get('magnetometer'))
        if op=='EQ':
            self.clear_references()
            self._ui('ZERO')
        elif op!=self.next_reference or self.reference_experiment!=experiment_id:
            raise ValueError('References expired or belong to a different sample. Start from equilibrium.')
        if op in ('NEG','STRETCH'):
            if not 4<=stretch_mm<=45:
                raise ValueError('Enter the actual ruler displacement from 4 to 45 mm.')
            if enhanced and op=='STRETCH' and abs(stretch_mm-self.refs['negative_mm'])>.001:
                raise ValueError('Use equal magnitudes for −A and +A. Repeat both holds if needed.')
            if exp:
                storage.set_experiment_stretch(experiment_id,stretch_mm,validate_only=True)
        command='EQ' if op=='RETURN' else op
        try:
            pc=bool(self.refs.get('adaptive'))
            trigger='Continuing from a raw reference.'
            if not pc:
                try:
                    values=hold.settle(self,op,lambda:self.link.reference(command,stretch_mm))
                except hold.MovingHold as exc:
                    pc=True
                    trigger=str(exc)
            else:
                self.hold_cancel.clear()
            if pc:
                values,window=self._pc_reference(exp,op,stretch_mm,trigger)
            else:
                window=hold.read_window(self.link,self.identity['boot_id'],values) if 'HOLD2' in caps else None
                acquisition.check_reference(values,verified_window=window is not None)
                status=self._read_status(attempts=2,verify=True)
                if not status['sensor_ok'] or not status['eq'] or (op=='STRETCH' and not status['stretch']):
                    raise ValueError('Device references lost. Check the sensor and set equilibrium again.')
                if op=='RETURN' and math.dist(values[:3],self.refs['eq'][:3])>100:
                    raise ValueError('Rest position changed. Repeat the equilibrium measurement.')
                if enhanced and op=='STRETCH':
                    origin=self.refs['return'][:3]
                    if sum((x-z)*(y-z) for x,y,z in zip(values,self.refs['neg'],origin))>=0:
                        raise ValueError('The two holds must bracket equilibrium on opposite sides.')
            if exp and op in ('NEG','STRETCH'):
                storage.set_experiment_stretch(experiment_id,stretch_mm)
        except hold.HoldRejected:
            raise
        except Exception:
            self.clear_references()
            raise
        if window:
            self.refs.setdefault('hold_windows',{})[op.lower()]=window
        if op=='EQ':
            self.connection_event=''
        self.reference_experiment=experiment_id
        self.refs[op.lower()]=values
        if op=='NEG':
            self.refs['negative_mm']=stretch_mm
        if op=='STRETCH':
            self.refs['positive_mm']=stretch_mm
            if self.demo:
                self.link._mm=stretch_mm
        self.next_reference={'EQ':'NEG' if enhanced else 'STRETCH','NEG':'RETURN',
                             'RETURN':'STRETCH','STRETCH':'ARM'}[op]
        self._ui({'NEG':'NEG','RETURN':'RETURN','STRETCH':'HOLD','ARM':'STRETCH_OK'}[self.next_reference])
        self.last_error=''
        self.phase='connected'
        return {'xyz':values[:3],'sd':values[3:],'step':op,'strong_field':magnetic.strong(values[:3]),
                'hold_message':(f"Saved {window['fresh']} fresh readings for review. Follow the PC for release."
                                if pc else self.hold_status.get('message') if 'HOLD1' in caps else None),
                'window_verified':bool(window) and not pc,'diagnostic_hold':pc or max(values[3:])>25.01,
                'raw_hold':pc,'fresh_samples':window['fresh'] if pc else None,'state':self.state()}

    @serialized
    def snapshot(self,n=10):
        if not 4<=int(n)<=30:raise ValueError('Acquire 4–30 independent STATUS readings.')
        with self._lock:
            if not self.link:raise ValueError('Connect sensor before acquiring a ruler point.')
            arr=[]
            for _ in range(n):
                stat=self._read_status(verify=True)
                if self.raw_pending or stat['state'] in ('ARMED','RECORDING'):
                    raise ValueError('A recording is in progress. Live preview is paused.')
                if stat['valid']!=1 or not stat['sensor_ok']:raise ValueError('Magnetometer returned invalid or stale readings.')
                if magnetic.rail(stat['xyz']):raise ValueError('Axis at a digital rail. Preserve the raw run and check the sensor.')
                arr.append(stat['xyz']);time.sleep(.06)
            import statistics
            m=[statistics.mean(r[i] for r in arr) for i in range(3)]
            sd=[statistics.stdev(r[i] for r in arr) for i in range(3)]
            if max(sd)>80:raise ValueError('Target is moving or magnetic readings are noisy; hold still and retry.')
            return {'xyz':m,'sd':sd,'n':len(arr),'samples':arr,'source':self.source,
                    'strong_field':any(magnetic.strong(r) for r in arr),
                    'magnetometer':self.identity.get('magnetometer'),
                    'firmware':self.identity['firmware'],'note':'Host-polled samples, not a full 100 Hz firmware reference.'}
    def raw_start(self,boot_id,recording_id,resume=False,plan=None,workflow=None):
        """Bind each start/reattach to the boot and ordinal the caller observed."""
        raw_recording.directory(boot_id,recording_id)  # validate strict u32 identifiers
        if resume and workflow is not None:
            raise ValueError('Resume uses the original recording conditions.')
        with self._lock:
            duplicate=self.raw_active and (boot_id,recording_id)==self.raw_key
            if duplicate and workflow is not None:
                current=self.raw_progress.get('workflow')
                if not current or not isinstance(workflow,dict) or workflow.get('experiment_id')!=current['experiment_id']:
                    raise ValueError('An active recording cannot change samples.')
        if not duplicate:
            context=recording_workflow.snapshot(workflow)
            self._begin_raw(boot_id,recording_id,resume,plan,context)
        return self.state()

    @serialized
    def _begin_raw(self,boot_id,recording_id,resume,plan,context):
        self._open_raw(boot_id,recording_id,resume,plan,context)

    def _open_raw(self,boot_id,recording_id,resume,plan,context,run=None):
        if not self.link or self.demo or 'RAW1' not in self.identity.get('capabilities',[]):
            raise ValueError('Continuous recording requires negotiated RAW1. Legacy buffered recovery is still available.')
        st=self._read_status(attempts=2,verify=True)
        board=self.raw_board
        if not board or boot_id!=board.boot:
            raise ValueError('Boot changed. Check the board and preserve earlier raw journals.')
        # The verified status already supplies the legacy recovery guard.
        # Don't run the UI's position solver on the serial owner.
        if st['state'] in ('ARMED','RECORDING') or (st['state']=='DONE' and not self.buffer_saved):
            raise ValueError('Recover or finish the existing buffered capture first.')
        if run:
            if (self.refs is not run.refs or not st['sensor_ok'] or
                    not adaptive.supported(self.identity['capabilities'])):
                raise ValueError('Signal or session changed. Reacquire equilibrium.')
            if run.step not in ('EQ','FLOW') and (self.reference_experiment!=run.exp['id'] or self.next_reference!=run.step):
                raise ValueError('References changed. Reacquire equilibrium.')
            if self.hold_cancel.is_set():
                raise hold.HoldRejected('Cancelled before raw capture.')
        if resume:
            if board.rid!=recording_id or board.state not in ('LIVE','STOPPED','SAVED'):
                raise ValueError('No matching recording to resume on this boot.')
        else:
            if not run and board.rid==recording_id:
                return  # duplicate request, including after final acknowledgement
            if board.state not in ('IDLE','SAVED') or recording_id!=board.rid+1:
                raise ValueError('Unexpected recording ID or untransferred RAW1 buffer. Resume it first.')
        if not resume:
            plan=recording_limits.preflight(storage.HOME,plan)
        index_deadline=time.perf_counter()+packet_log.START_RESERVE_SECONDS
        journal=raw_recording.Journal(boot_id,recording_id,self.port,self.identity['firmware'],
                                      resume_board=board if resume else None)
        try:
            if not resume:
                journal.index_deadline=index_deadline
                if journal.next or (journal.folder/'metadata.json').exists():
                    raise ValueError('Archive already exists for this identity. Refusing to replace it.')
            # RAW1 suspends the shared LCD bus. Replace any stale trial or
            # stretch prompt before the stream starts, never during sampling.
            prompt='RELEASE' if run and run.release else 'DOWNLOAD' if context else None
            if prompt and not resume and self._ui(prompt):
                time.sleep(.35)
                st=self._read_status(verify=True)
                if (self.raw_board!=board or st['state'] in ('ARMED','RECORDING')
                        or (st['state']=='DONE' and not self.buffer_saved)):
                    raise ValueError('Board changed during preparation. Check the buffer.')
            guide=recording_workflow.restore(journal,context,resume)
            limits=recording_limits.CaptureLimits(journal,plan,resume)
            if run:
                journal.origin['guided_hold']=dict(run.context)
                journal.event('guided_hold',json.dumps(run.context))
            if board.state=='LIVE' or not resume or journal.next<board.tail:
                preparing=time.perf_counter()
                journal.prepare_stream(reserve_archive=not resume)
                journal.origin['stream_setup_s']=time.perf_counter()-preparing
                limits.prepare(board.tail if resume else 0)
            if not resume:
                self.clear_references()
                journal.event('start','Requesting a reference-independent recording')
                try:
                    board=raw1.exchange(self.link,'START',boot_id,recording_id,
                                        on_retry=lambda op,msg:journal.event('retry '+op,msg))
                except (ProtocolError,OSError) as exc:
                    self._communication_problem(exc)
                    raise ProtocolError('Start unconfirmed. Keep power on and check for a pending RAW1 recording.') from exc
                limits.confirmed(journal)
            if not board.base<=journal.next<=board.tail:
                raise ValueError(f'RAW1 gap. PC prefix {journal.next}, board holds [{board.base}, {board.tail}). Preserve both.')
            self.clear_references()
            self.stop.clear()
            with self._lock:
                self.raw_key=(boot_id,recording_id)
                self.raw_board=board
                self._raw_limits=limits
                self.raw_progress={'saved':journal.next,'retries':0,**limits.progress()}
                self._pending_step=None
                if run and run.guided:
                    self.raw_progress['steps']=run.steps()
                self._raw_advanced=None
                if guide:
                    self.raw_progress.update(workflow=journal.origin['workflow'],guide=guide)
                self._raw_tick=journal.last_tick
                self.raw_active=run is None
                self.busy_now=True
                self.phase='raw_recording'
                self.progress_message='Continuous raw recording'
                self.last_error=''
                self.history.clear()
            if run:
                return journal
            self.owner.submit(self._raw_worker,journal)
        except Exception:
            journal.close()
            raise

    def _cue_ready(self,now):
        workflow=self.raw_progress.get('workflow') or {}
        placement=workflow.get('placement')
        if placement:
            measured=self.raw_progress.get('guide',{}).get('distance_mm')
            if any(mm is not None and abs(mm)>=placement['available_mm']
                   for mm in (workflow.get('planned_mm'),measured)):
                return False
        return bool(self.raw_active and self.phase=='raw_recording' and not self.stop.is_set()
                    and self.raw_board and self.raw_board.state=='LIVE'
                    and self.raw_progress.get('guide',{}).get('step')=='cue'
                    and self._raw_advanced is not None and now-self._raw_advanced<1
                    and self.raw_progress['saved']==self.raw_board.tail
                    and self.raw_progress['elapsed_s']>=self._raw_limits.plan['pre_s']
                    and self._raw_limits.progress()['remaining_s']>1)

    def raw_mark(self,boot_id,recording_id,label,reference=None):
        with self._marker_lock:
            with self._lock:
                if (not self.raw_active or self.phase!='raw_recording' or self.stop.is_set()
                        or (boot_id,recording_id)!=self.raw_key or self.raw_board.state!='LIVE'):
                    raise ValueError('Markers require a matching active recording.')
                prefix=(datetime.now(timezone.utc).isoformat(),self.raw_progress['saved'],self._raw_tick)
                admitted=time.monotonic()
                limits=self._raw_limits
                guide=self.raw_progress.get('guide')
                if label=='CUE' and not self._cue_ready(admitted):
                    raise ValueError('Cue unavailable. Check the hold, incoming samples and remaining time.')
            item=raw_recording.operator_mark(boot_id,recording_id,label,prefix=prefix,reference=reference)
            if label=='RELEASE':
                limits.release(admitted)
            if guide:
                with self._lock:
                    self.raw_progress['guide']=recording_workflow.advance(guide,label,item)
                    if label=='CUE':
                        item['cue_ready']=self._cue_ready(time.monotonic())
            return item

    def raw_stop(self,boot_id,recording_id):
        raw_recording.directory(boot_id,recording_id)
        with self._lock:
            if (boot_id,recording_id)!=self.raw_key or not self.raw_active:
                raise ValueError('No matching active RAW1 receiver. Resume the pending recording first.')
            self.stop.set()
            self.progress_message='Stopping and saving the remaining samples'
        return self.state()

    def _raw_worker(self,journal,run=None):
        boot,rid=self.raw_key
        board=self.raw_board
        limits=self._raw_limits
        stale=0
        preview=collections.deque(maxlen=100)
        elapsed=usable=observed=0
        cadence=recording_limits.PullClock(streaming=bool(
            journal.stream is not None and run is None and not self.raw_progress.get('guide')),
            setup_s=journal.origin.get('stream_setup_s',0.))
        previous=None
        def retry(op,msg):
            journal.event('retry '+op,msg)
            with self._lock:
                self.raw_progress['retries']+=1
        def request(op,ack=0):
            try:
                return raw1.exchange(self.link,op,boot,rid,ack,retry,
                                     data_timeout=cadence.reply_timeout())
            except (ProtocolError,OSError) as exc:
                self._communication_problem(exc)
                raise
        try:
            journal.origin['capture_scheduling']=limits.schedule.start()
            journal.origin['capture_priority_high']=limits.schedule.high
            journal.origin['capture_fine_waits']=limits.schedule.fine_waits
            enhanced='EVID1' in self.identity.get('capabilities',[])
            settings=request('CONFIG') if enhanced else None
            journal.configure(settings)
            with self._lock:
                self.raw_progress['configuration']=settings
            while board.state=='LIVE' or journal.next<board.tail:
                reason=None
                if board.state=='LIVE':
                    reason=limits.reason or ('MANUAL' if self.stop.is_set() else limits.due(board.tail))
                    if run and not reason and run.release:
                        reason=run.finish_reason
                    if run and not reason and not run.release and self.hold_cancel.is_set():
                        reason='CANCELLED'
                    # STOP freezes the tail. Drain and verify it even on a slow disk.
                    if run and not reason and not run.release and board.tail>=adaptive.HOLD_ROWS:
                        reason='WINDOW'
                if reason:
                    self.stop.set()
                    # Freeze production before any potentially slow filesystem
                    # operation. STOP never advances the saved sample cursor.
                    requested_at = storage.now()
                    try:
                        board = request("STOP")
                    except Exception:
                        if not limits.reason:
                            journal.event("capture_stop", reason)
                        raise
                    if not limits.reason:
                        limits.reason = reason
                        journal.stopped(board, reason, requested_at)
                else:
                    cadence.begin(time.perf_counter())
                    response=request('EVID1' if enhanced else 'PULL',journal.next)
                    received=time.perf_counter()
                    if response.tail<board.tail or (board.state=='STOPPED' and
                            (response.state,response.tail,response.reason)!=(board.state,board.tail,board.reason)):
                        raise ProtocolError('RAW1 recording changed during transfer.')
                    board=response
                    if board.count:
                        journal.append(board)
                        cadence.stored(board,received,time.perf_counter())
                        # Preview only committed packets. Never fill a missing conversion or
                        # draw a line across clock gaps. Analysis still uses every raw row.
                        for tick in journal.codec.iter_unpack(board.payload):
                            dt=0 if previous is None else (tick[0]-previous)&0xffffffff
                            previous=tick[0]
                            elapsed+=dt
                            fresh=magnetic.describe(tick,settings)['fresh'] and (
                                not enhanced or settings['configuration_matches'])
                            stale=0 if fresh else stale+1
                            observed+=1
                            usable+=int(fresh)
                            if dt>25000 or not fresh:
                                preview.append((elapsed/1e6,None,None,None))
                            if fresh and (observed%4==1 or not preview or preview[-1][1] is None):
                                preview.append((elapsed/1e6,*tick[1:4]))
                        if enhanced:
                            if stale>=60:
                                self.progress_message='No fresh XYZ · check sensor connection. Saving the raw stream.'
                            if stale>=300:
                                journal.event('sensor_stale','Three seconds without usable XYZ')
                                limits.reason='STALE'
                                journal.event('capture_stop',limits.reason)
                with self._lock:
                    self.raw_board=board
                    if self.raw_progress.get('guide') and journal.next>self.raw_progress['saved']:
                        self._raw_advanced=time.monotonic()
                    if observed and observed!=self.raw_progress.get('seen_rows'):
                        self._preview_at=time.monotonic()
                    self.raw_progress['host_timing']=cadence.report()
                    self.raw_progress['saved']=journal.next
                    self.raw_progress.update(limits.progress(),preview=list(preview),
                        seen_rows=observed,fresh_rows=usable,stream_seconds=elapsed/1e6)
                    self._raw_tick=journal.last_tick
                if run:
                    if run.guided:
                        with self._lock:
                            command=self._pending_step
                        run.update(self,journal,board,command)
                        with self._lock:
                            if command:
                                self._pending_step=None
                            self.raw_progress['steps']=run.steps()
                    else:
                        run.update(self,journal,board)
                    if stale>=60:
                        self.progress_message='No fresh XYZ · do not release. Check sensor and retry.'
                if board.state=='LIVE' and journal.next==board.tail and not (run and run.finish_reason):
                    # Charge read, disk, analysis and UI time to the same poll.
                    # Drain backlog immediately, without accumulating timer debt.
                    delay=cadence.wait(time.perf_counter(),limits.progress()['remaining_s'])
                    if delay>0:
                        self.stop.wait(delay)
            with self._lock:
                self.phase='raw_saving'
            # Admission is closed. Include any previously accepted marker
            # before sealing the ledger and issuing the terminal ACK.
            with self._marker_lock:
                journal.origin['host_stop_reason']=limits.reason
                if limits.reason=='STORAGE':
                    journal.origin['storage_stop_detail']=limits.storage_stop
                journal.origin['host_timing']=cadence.report()
                receipt=journal.seal(board)
            with self._lock:
                self.raw_progress['receipt']=receipt
            if board.state!='SAVED':
                board=request('CLOSE',journal.next)
            with self._lock:
                self.raw_board=board
            journal.event('saved',board.reason)
            if run:
                run.collect(journal,receipt)
                return
            if receipt.get('workflow'):
                self._ui('REVIEW' if receipt['session_complete'] else 'RETEST')
            self.phase='connected'
            self.progress_message='Raw evidence saved. No scientific qualification.'
        except Exception as exc:
            with self._lock:
                self.phase='raw_interrupted'
            self.last_error=str(exc) or type(exc).__name__
            self.progress_message=self.last_error
            self.log('RAW1 interrupted: '+self.last_error)
            try:
                loss=('BOOT_CHANGED_RAM_LOSS' if 'BOOT_CHANGED' in self.last_error else
                      'DEVICE_DISCONNECTED_TAIL_UNKNOWN' if not self.link else 'INTERRUPTED_UNKNOWN_TAIL')
                with self._marker_lock:
                    journal.origin['host_timing']=cadence.report()
                    journal.event('interrupted',self.last_error)
                    incomplete=journal.export(board,partial=True,loss=loss)
                with self._lock:
                    self.raw_progress['incomplete']=incomplete
            except Exception as log_error:
                self.log(log_error)
            if run:
                raise
        finally:
            try:
                limits.close()
                journal.close()
            finally:
                limits.schedule.finish()
                with self._lock:
                    self.raw_active=False
                    if not run:
                        self.busy_now=False
                    self.next_poll=self.last_poll=0

    def _pc_open(self,run):
        board=self.raw_board
        if not board or board.boot!=int(self.identity['boot_id']) or board.rid==0xffffffff:
            raise ValueError('Cannot bind a new recording to this boot.')
        return self._open_raw(board.boot,board.rid+1,False,run.plan,None,run)

    def _pc_reference(self,exp,op,mm,trigger):
        run=adaptive.Run(exp,self.refs,op,mm if op in ('NEG','STRETCH') else None,trigger)
        self.hold_status=dict(active=True,step=op,message='Keep this position. Saving raw readings.',fraction=0.)
        try:
            journal=self._pc_open(run)
            self._raw_worker(journal,run)
            values,window=run.reference()
            if self.hold_cancel.is_set():
                raise ValueError('Cancelled. Raw readings kept. Restart from equilibrium.')
            status=self._read_status(attempts=2,verify=True)
            if not status['sensor_ok'] or self.raw_board.state!='SAVED':
                raise ValueError('Raw data saved. Check the sensor and repeat equilibrium.')
            self.refs=run.refs
            self.refs['adaptive']=self.raw_key
            return values,window
        finally:
            self.hold_status.update(active=False)
            self.busy_now=False

    def advance_motion(self,d):
        """Queue one bound operator intent. Only the acquisition owner writes the recording."""
        with self._lock:
            progress=self.raw_progress
            step=progress.get('steps',{}).get('stage')
            if (not step or not self.busy or self.phase!='raw_recording' or self.stop.is_set()
                    or self.raw_board.state!='LIVE' or d.get('experiment_id')!=self.current_experiment
                    or (d.get('boot_id'),d.get('recording_id'))!=self.raw_key):
                raise ValueError('This control belongs to a different or finished recording.')
            if (not progress.get('seen_rows') or not progress['steps']['fresh'] or time.monotonic()-self._preview_at>1.2
                    or progress['saved']!=self.raw_board.tail):
                raise ValueError('Wait for live readings to catch up before continuing.')
            if self._pending_step:
                raise ValueError('Waiting for the previous step. Keep holding.')
            if d.get('action')=='stretch' and step=='stretch':
                mm=float(d['measured_mm'])
                if not 29.5<=mm<=30.5:
                    raise ValueError('Confirm a measured mark between 29.5 and 30.5 mm.')
                self._pending_step=dict(action='stretch',mm=mm,auto_release=d.get('auto_release') is True)
            elif d.get('action')=='release' and step=='ready':
                self._pending_step=dict(action='release')
            else:
                raise ValueError('Follow the current step on screen. Keep holding until the release cue.')
            return {'queued':True}

    def _pc_start(self,exp,trigger,flow=False,mark=None,guided=False):
        run=adaptive.Run(exp,self.refs,'FLOW' if flow else 'ARM',mark if flow else self.refs['positive_mm'],trigger,guided)
        journal=self._pc_open(run)
        if flow:
            run.refs["positive_mm"]=mark
        self.current_experiment=exp['id']
        self.last_trial=None
        self.progress=0
        self.pc_release=self.motion_active=True
        self.progress_message='Let the ball hang freely · measuring equilibrium' if flow else 'Keep holding. Wait for Release now on this screen.'
        self.owner.submit(self._pc_worker,journal,run)
        return dict(status='armed',state=self.state())

    def _pc_worker(self,journal,run):
        identity=dict(self.identity)
        try:
            self._raw_worker(journal,run)
            self.phase='saving'
            self.progress_message='Saving release and checking temperature'
            probe=None
            # The probe is paused while RAW1 owns acquisition. Only use a new post-run reading.
            if run.wire and run.settings.get('temperature_read_us') is not None:
                deadline=time.monotonic()+2.4
                while time.monotonic()<deadline:
                    try:
                        current=raw1.exchange(self.link,'CONFIG',self.raw_board.boot,0)
                    except (ProtocolError,OSError):
                        break
                    tick=current.get('temperature_read_us')
                    if tick is not None and 0<(tick-run.wire[-1][0])%2**32<5000000:
                        probe=current
                        break
                    time.sleep(.2)
            trial=self.analysis.submit(run.save_release,identity,probe).result()
            self.last_trial=trial['id']
            self.progress=100
            self.phase='connected'
            self.progress_message='Raw release saved for review.'
            self._ui('REVIEW')
        except Exception as exc:
            self.last_error='Check the RAW1 archive in Sensors & distance. '+str(exc)
            self.phase='capture_failed'
            self.progress_message=self.last_error
            self.log(self.last_error)
        finally:
            self.pc_release=self.motion_active=self.busy_now=False

    @serialized
    def start_motion(self,experiment_id,measured_mm=None,flow=False,guided=False):
        if not self.link or self.demo or 'MOTION1' not in self.identity.get('capabilities',[]):
            raise ValueError('Connect a board with MOTION1 firmware. Static mode remains available.')
        exp=storage.get_experiment(experiment_id)
        if exp['metadata'].get('enhanced') or exp['method']!='direct':
            raise ValueError('Use Direct magnetic with standard references for a continuous recording.')
        mm=0. if measured_mm in (None,'') else float(measured_mm)
        if guided and (not flow or not exp['metadata'].get('studio') or not exp['metadata'].get('exhibition')
                       or measured_mm is not None):
            raise ValueError('Start a guided direct session at equilibrium. Confirm the stroke after rest.')
        if exp['metadata'].get('exhibition'):
            from .exhibition.session import preflight
            # The plan is checked at start. A measured stroke is never inferred from it.
            preflight(exp,exp['metadata']['release_mm'] if guided else mm)
        if measured_mm not in (None,'') and not 3<=mm<=45:
            raise ValueError('Enter an independently measured stroke of 3–45 mm or leave blank.')
        st=self._read_status(attempts=2,verify=True)
        if self.raw_pending:
            raise ValueError('Finish the pending RAW1 transfer first.')
        if 'MOTION1' not in self.identity.get('capabilities',[]):
            raise ValueError('Firmware changed. Reconnect to verify MOTION1.')
        if st['state'] not in ('IDLE','DONE') or (st['state']=='DONE' and not self.buffer_saved):
            raise ValueError('Protect the previous buffer. Finish recording or recover it first.')
        if not st['sensor_ok']:
            raise ValueError('No sensor detected. Check the live sensor connection first.')
        acquisition.bind_condition(exp,self.source,self.identity['firmware'],self.identity.get('magnetometer'))
        self.clear_references()
        if flow:
            if not adaptive.supported(self.identity['capabilities']):
                raise ValueError('Automatic hold detection requires RAW1, HOLD2 and EVID1.')
            self.hold_cancel.clear()
            try:
                return self._pc_start(exp,'Continuous equilibrium and held release',True,mm or None,guided)
            except Exception:
                self.clear_references()
                raise
        previous=st['capture_id'] if st['state']=='DONE' else 0
        reply=self.link.request('MOTION',previous,f'{mm:.3f}',expect='ARMED')
        if len(reply)!=1 or not 0<int(reply[0])<2**32 or int(reply[0])==previous:
            raise ProtocolError('Invalid recording ID. Check the buffer before retrying.')
        return self._schedule(exp,int(reply[0]),{'motion':True,'measured_mm':mm or None},[])

    @serialized
    def start_capture(self,experiment_id):
        if not self.link or self.next_reference!='ARM':
            raise ValueError('Acquire fresh equilibrium and hold references first.')
        if self.reference_experiment!=experiment_id and not (self.demo and self.reference_experiment is None):
            raise ValueError('These references belong to a different experiment.')
        exp=storage.get_experiment(experiment_id)
        if exp['metadata'].get('exhibition'):
            raise ValueError('Use continuous recording for an exhibition group.')
        acquisition.bind_condition(exp,self.source,self.identity['firmware'],self.identity.get('magnetometer'))
        if bool(exp['metadata'].get('enhanced'))!=bool(self.refs.get('neg')):
            raise ValueError('Reacquire references for this protocol.')
        if not self.demo and science.summarize_experiment(experiment_id)['complete']:
            raise ValueError('This sample has met its target. Create a separate experiment.')
        before=self._read_status(attempts=2,verify=True)
        refs=self.refs
        if refs.get('adaptive'):
            self.hold_cancel.clear()
            return self._pc_start(exp,'Continuing from a raw reference.')
        if not refs or not before.get('eq') or not before.get('stretch') or not before.get('sensor_ok'):
            raise ValueError('References expired. Check the instrument and repeat both holds.')
        if before['state'] in ('ARMED','RECORDING') or (before['state']=='DONE' and not self.demo
                and not self._saved_buffer(before)):
            raise ValueError('Protect the existing recording. Recover the buffer first.')
        seconds=exp['metadata'].get('post_seconds',20)
        try:
            cid=hold.settle(self,'ARM',lambda:self.link.arm(seconds)
                            if 'POST' in self.identity.get('capabilities',[]) else self.link.arm())
        except hold.MovingHold as exc:
            return self._pc_start(exp,str(exc))
        except hold.HoldRejected:
            raise
        except Exception:
            self.clear_references()
            raise
        self.clear_references()
        return self._schedule(exp,cid,refs,[])

    @serialized
    def recover(self,experiment_id):
        if not self.link or self.demo:
            raise ValueError('Connect the physical instrument for recovery.')
        exp=storage.get_experiment(experiment_id)
        st=self._read_status(attempts=2,verify=True)
        if self.raw_pending:
            raise ValueError('Finish the pending RAW1 transfer first.')
        if st['state']!='DONE' or not st['count']:
            raise ValueError('No completed buffer. Keep the device powered and check its state.')
        cid=st['capture_id']
        saved=storage.saved_capture(cid)
        if saved:
            if not self._saved_buffer(st):
                raise ValueError('Capture ID collision or damaged archive. Keep the board powered and preserve the prior profile.')
            if saved['experiment_id']!=experiment_id:
                raise ValueError('This buffer is already archived under another experiment.')
            return {'status':'already_saved','trial_id':saved['id'],'capture_id':cid}
        pending=list(acquisition.pending(cid))
        for _,item in pending:
            if item['experiment_id']!=experiment_id:
                raise ValueError('Recover this buffer in its original experiment.')
            if (item['port']!=self.port or item['identity'].get('boot_id')!=self.identity.get('boot_id')
                    or item['identity']['firmware']!=self.identity['firmware']):
                raise ValueError('Device or boot identity changed. Keep this partial archive separate.')
        refs=pending[0][1]['references'] if pending else {}
        self.clear_references()
        return self._schedule(exp,cid,refs,pending,recovery=True)

    def _schedule(self,exp,cid,refs,prior,recovery=False):
        eid=exp['id']
        unbound=recovery and (not prior or prior[0][1]['unbound'])
        folder,attempt=acquisition.begin(eid,cid,self.port,self.identity,refs,unbound)
        self.stop.clear()
        if any(item.get('cancelled') for _,item in prior):
            self.stop.set()
        with self._lock:
            self.busy_now=True
            self.pending_capture_id=cid
            self.motion_active=bool(refs.get('motion')) or (recovery and (self.last_status or {}).get('reason','').startswith('MOTION_'))
        self.last_error=''
        self.current_experiment=eid
        self.last_trial=None
        self.progress=0
        self.phase='capturing'
        if self.demo:
            self.progress_message='Demo · simulating a release'
        elif recovery:
            self.progress_message='Checking the saved buffer'
        elif refs.get('motion'):
            self.progress_message='Let the ball move freely. Do not touch it yet.'
        elif 'CUE' in self.identity.get('capabilities',[]):
            self.progress_message='Wait · keep holding until the release cue'
        else:
            self.progress_message='Release now · gently, once'
        self.owner.submit(self._worker,exp,folder,attempt,prior)
        return dict(status='recovering' if recovery else 'armed',capture_id=cid,state=self.state())

    def _wait_for_buffer(self,cid):
        deadline=time.monotonic()+49
        sent_cancel=False
        while time.monotonic()<deadline:
            st=self._read_status(attempts=3)
            if st['capture_id']!=cid or st['state']=='IDLE':
                raise ProtocolError('Capture ID changed or board restarted. Original recording incomplete.')
            if st['state']=='DONE':
                if not st['temp_pending']:
                    return
                self.progress_message='Reading final temperature'
            elif self.stop.is_set() and not sent_cancel:
                self.link.request('CANCEL',expect='OK')
                sent_cancel=True
            elif st['state']=='RECORDING':
                self.progress_message={
                  'MOTION_REST':'Let the ball move freely. Do not touch it yet.',
                  'MOTION_PULL':'Pull down gently to your mark.',
                  'MOTION_HOLD':'Keep near the mark. Small movements are OK.',
                  'MOTION_GO':'Release now without pushing.',
                  'MOTION_DECAY':'Hands off. Recording the decay.'
                }.get(st['reason'],'Capturing · let the motion settle')
                if st['reason'].startswith('MOTION_'):
                    self.progress=min(75.,st['count']/40.)
            elif st['reason']=='RELEASE_NOW' or 'CUE' not in self.identity.get('capabilities',[]):
                self.progress_message='Release now · gently, once'
            time.sleep(.15)
        raise TimeoutError('Capture timed out. Keep the ESP32 powered and recover its buffer.')

    def _worker(self,exp,folder,attempt,prior):
        cid=attempt['capture_id']
        refs=attempt['references']
        eid=exp['id']
        try:
            if self.demo:
                self.stop.wait(.65)
            else:
                self._wait_for_buffer(cid)
            self.phase='downloading'
            self.progress_message='Downloading verified blocks'
            self._ui('DOWNLOAD')
            def progress(done,total):
                self.progress=(75+25*done/max(1,total)) if refs.get('motion') else 100*done/max(1,total)
            if self.demo:
                meta,rows=self.link.download(folder,progress)
            else:
                # An already stopped acquisition still needs its buffered partial recording.
                stopped_before_download=self.stop.is_set()
                meta,rows=self.link.download(folder,progress,expected_id=cid,
                    cancelled=lambda:not self.motion_active and self.stop.is_set() and not stopped_before_download)
            if meta['capture_id']!=cid:
                raise ProtocolError('Capture ID mismatch.')
            for old,_ in prior:
                acquisition.verify_recovery(old,meta,rows)
            moving=meta['reason'].startswith('MOTION_')
            if refs and bool(refs.get('motion'))!=moving:
                raise ProtocolError('Recording mode changed. Preserve both transfers for review.')
            if moving and refs and abs((meta.get('stretch_mm') or 0)-(refs.get('measured_mm') or 0))>.001:
                raise ProtocolError('Stroke differs from the saved motion request.')
            if refs and not moving:
                if math.dist(meta['eq'],refs.get('return',refs['eq'])[:3])>.01:
                    raise ProtocolError('Equilibrium differs from the armed experiment.')
                if abs(meta['stretch_mm']-refs['positive_mm'])>.001:
                    raise ProtocolError('Stroke differs from the saved hold.')
                if math.dist(meta['held'],refs['stretch'][:3])>max(90.1,.021*math.dist(meta['eq'],meta['held'])):
                    raise ProtocolError('Hold no longer matches the saved reference.')
            meta.update(attempt,state='downloaded')
            meta['protocol']='VS5-M1.1'
            meta['magnetometer']=self.identity.get('magnetometer')
            if refs.get('neg'):
                meta.update(negative=refs['neg'][:3],negative_sd=refs['neg'][3:],
                            negative_mm=-refs['negative_mm'])
            self.phase='analyzing'
            self.progress_message='Analyzing on the computer'
            self._ui('ANALYZE')
            result=None
            if moving:
                from . import motion
                meta['protocol']='VS5-MOTION1'
                self.progress_message='Estimating rest, hold and departure from saved readings'
                if not self.stop.is_set():
                    try:
                        result=self.analysis.submit(motion.analyze,exp,meta,rows).result()
                        json.dumps(result,allow_nan=False)
                    except Exception as exc:
                        # The verified raw transfer must remain a library item even if a fit fails.
                        why='Analysis unavailable. Raw motion saved. '+type(exc).__name__
                        result=({'fatal':[why]},{'source':self.source,'chart':[],
                                 'motion':{'message':why,'usable':False,'ticks_sha256':motion.fingerprint(rows)}},False,why)
            elif not self.stop.is_set() and meta['reason']=='COMPLETE':
                job=self.analysis.submit(acquisition.analyze,exp,meta,rows,self.source)
                while not job.done() and not self.stop.wait(.05):
                    pass
                if self.stop.is_set():
                    job.cancel()
                else:
                    result=job.result()
            with self._lock:
                self.phase='saving'
                if self.stop.is_set() or result is None:
                    reason='Stopped by operator' if self.stop.is_set() else 'Recording ended: '+meta['reason']
                    meta['operator_cancelled']=self.stop.is_set()
                    result=({'fatal':[reason],'timing':acquisition.timing(rows)},
                            {'source':self.source,'method':exp['method'],'temperature_c':None,'chart':[]},False,reason)
                if moving and self.stop.is_set():
                    result[1]['motion']={'message':'Stopped by operator. Raw motion retained.','usable':False,
                                         'ticks_sha256':motion.fingerprint(rows)}
                if self.demo and self.stop.is_set():
                    result[1]['practice_passed']=False
                trial=storage.save_trial(eid,self.source,meta,rows,*result,cid)
                self.last_trial=trial['id']
                self.pending_capture_id=None
                self.buffer_saved=True
                self.progress=100
                self.progress_message='Recording saved. Review the release.'
            for old,data in prior:
                acquisition.receipt(old,dict(data,state='superseded',trial_id=trial['id']))
            acquisition.receipt(folder,dict(attempt,state='saved',trial_id=trial['id']))
            self._ui('REVIEW' if moving else ('ACCEPT' if trial['accepted'] else 'RETEST'))
            self.phase='connected'
            self.log(self.progress_message)
        except Exception as exc:
            self.last_error=str(exc) or type(exc).__name__
            self.phase='capture_failed'
            self.progress_message=self.last_error
            self.log('Capture stopped: '+self.last_error)
            acquisition.receipt(folder,dict(attempt,state='interrupted',error=self.last_error,
                                             cancelled=self.stop.is_set()))
        finally:
            self.busy_now=False

    def cancel(self):
        if self.raw_active:
            raise ValueError('Use Stop raw recording to drain and save this recording.')
        if not self.busy:
            return self.reset_step()
        with self._lock:
            if self.phase=='saving' or not self.busy:
                raise ValueError('Recording already finalized. Review the saved attempt.')
            self.stop.set()
            self.progress_message='Stopping · preserving received data'
        return self.state()

    @serialized
    def display_result(self,capture_id,mu_cp,wide=False,nu_cst=None,temp_c=None,velocity_m_s=None):
        with self._lock:
            if not self.link:raise ValueError('ESP32 disconnected')
            status=self._read_status(attempts=2,verify=True)
            if status['state'] in ('ARMED','RECORDING') or status['capture_id']!=int(capture_id):
                raise ValueError('Current buffer differs from the qualified trial.')
            if self.demo:return {'status':'demo_lcd_only'}
            if not 0<float(mu_cp)<=10000:raise ValueError('Invalid dynamic viscosity')
            newer=(self.identity or {}).get('firmware')=='5.1'
            extras=()
            if newer:
                def val(v):
                    try:
                        a=float(v)
                        return f'{a:.6g}' if math.isfinite(a) else 'NA'
                    except (TypeError,ValueError):return 'NA'
                extras=('1',val(nu_cst),val(temp_c),val(velocity_m_s))
            return self.link.request('RESULT',int(capture_id),f'{float(mu_cp):.6g}',int(bool(wide)),*extras,expect='OK')
    def diagnostics(self):
        # Read-only STATUS observations; no calibration change, firmware upload, or device reset.
        current=self.poll(force=True)
        if current['busy']:
            raise ValueError('A recording is active. Run the sensor check after it finishes.')
        checks=[]
        def check(code,title,status,detail,action=''):
            checks.append({'code':code,'title':title,'status':status,'detail':detail,'action':action})
        connected=current['connection_state']=='connected'
        if current['connected'] and not connected:
            check('connection','ESP32 status','warning',current['connection_message'] or 'Status is not fresh.',
                  'Keep the board powered and wait for a fresh status.')
        elif not connected:
            check('connection','ESP32 handshake','fail','No VS5 device is connected.','Select Connect ESP32 and choose the correct COM port. Close Arduino Serial Monitor if the port is busy.')
        elif current['demo']:
            check('connection','Hardware connection','warning','Demo simulator connected, not physical ESP32.','Connect an actual ESP32 for physical checks.')
        else:
            check('connection','ESP32 handshake','pass',f"VS{current['identity'].get('firmware','?')} responded on {current['port']}.")
        device=current.get('device') or {}
        fw=(current.get('identity') or {}).get('firmware')
        sensor=bool(device.get('sensor_ok')) and device.get('valid')==1
        field=max((abs(float(v)) for v in (device.get('xyz') or []) if v is not None),default=0)
        sensor_diagnostics.add_checks(current,check)
        temp=device.get('temp')
        try:temperature_ok=bool(temp is not None and math.isfinite(float(temp)) and -55<=float(temp)<=125 and abs(float(temp)-85)>0.001)
        except (TypeError,ValueError):temperature_ok=False
        if not connected or current['demo']:
            detail='Demo only. No physical check.' if current['demo'] else 'Current device status unavailable.'
            check('temperature','DS18B20','warning',detail)
            check('lcd','LCD1602','warning',detail)
        else:
            check('temperature','DS18B20','pass' if temperature_ok else 'warning',
                  f'{float(temp):.2f} C reported by firmware (not independently verified).' if temperature_ok
                  else 'No current valid temperature reading.',
                  'Check GPIO4 data and the 4.7 kΩ pull-up to 3.3 V. Compare against a thermometer.')
            lcd=bool(device.get('lcd_ok') and fw=='5.1' and self._lcd_supported)
            check('lcd','LCD1602','pass' if lcd else 'warning',
                  'Firmware reports LCD support. Confirm the displayed text visually.' if lcd else
                  'Guided display unavailable. The LCD may be absent, disabled after a delay or unsupported.',
                  'Follow Studio prompts. Save pending data before restarting or checking contrast, address 0x27/0x3F and shared bus levels.')
        check('distance','Millimeter distance model','warning','Ruler eligibility is checked per setup and sample.',
              'Review a signed ruler in Calibration hub or use direct magnetic analysis.')
        active=any(m.get('active') and m.get('state')=='VALIDATED_EMPIRICAL_IN_SCOPE' for m in science.models())
        check('viscosity','Reference-fluid model',('pass' if active else 'warning'),
              ('Active cross-validated physical reference model available (not certified).' if active else 'No active validated multi-fluid empirical model. Magnetic decay is still a proxy.'),
              'Measure and cross-validate four or more independent known Newtonian liquids at matched geometry/temperature.')
        config=(current.get('identity') or {}).get('magnetometer')
        return {'mode':('simulated' if current['demo'] else 'physical' if connected else current['connection_state']),
                'timestamp':storage.now(),'checks':checks,
                'last_restart':current['last_restart'],
                'ready_for_raw_capture':bool(connected and not current['demo'] and sensor),
                'ready_for_viscosity_review':bool(connected and not current['demo'] and sensor and field<magnetic.ADVISORY
                                                  and (not config or config['configuration_matches']) and temperature_ok and active),
                'hardware_accuracy_verified':False, 'telemetry':device,'identity':current['identity'],
                'notice':'Read-only telemetry check, not an independent measurement-accuracy certificate. Do not flash or erase the board during this test.'}

    @serialized
    def ui(self,token,*args):
        if token not in ('READY','CALIBRATION','TEST','SENSOR','SIMULATION','AIR','ZERO','ZERO_OK','HOLD','STRETCH_OK','RELEASE','REVIEW','REPEAT','TRIAL','INVALID'):
            raise ValueError('Unsupported screen state')
        with self._lock:return {'supported':self._ui(token,*args)}

DEVICE=DeviceManager()
