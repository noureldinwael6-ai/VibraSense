"""RAW1 durable prefix journal. Raw evidence lives outside trials and cannot qualify a result."""
import csv
import datetime
from collections import Counter
from contextlib import ExitStack, nullcontext
from concurrent.futures import ThreadPoolExecutor, wait
from threading import Event
import hashlib
import math
import json
import os
from pathlib import Path
import sqlite3
import uuid

from engines.v6.raw1 import SAMPLE, EVIDENCE, BLOCK, CAPACITY
from . import storage, magnetic, packet_log


def directory(boot, rid):
    if any(type(n) is not int or not 0 <= n < 2**32 for n in (boot, rid)) or not rid:
        raise ValueError('Invalid RAW1 boot or recording number.')
    return storage.HOME / 'experiments' / '_raw1' / f'{boot:08x}-{rid:08x}'


def file_hash(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _staged_hash(handle):
    """Hash exact on-disk encoding and newlines through the open staging handle."""
    handle.flush()
    handle.seek(0)
    return hashlib.file_digest(handle.buffer, "sha256").hexdigest()


def _flush_file(descriptor):
    from .recording_limits import CaptureScheduling
    scope = CaptureScheduling()
    try:
        scope.start()
        os.fsync(descriptor)
    finally:
        scope.finish()


def _prepare_workers():
    """One retirement job and four independent archive files per capture."""
    pool = ThreadPoolExecutor(5, thread_name_prefix="VS5-archive")
    ready = Event()
    try:
        # Keep each thread busy until the others exist. Avoid paying for
        # Windows thread and DLL initialization while the disk is saturated.
        try:
            jobs = [pool.submit(ready.wait) for _ in range(5)]
        finally:
            ready.set()
        for job in jobs:
            job.result()
        return pool
    except BaseException:
        pool.shutdown(wait=True)
        raise


def _sync_archive(*handles, pool=None):
    """One barrier for independent staged files. No publication until all succeed."""
    descriptors = [handle.fileno() for handle in handles]
    if os.name == "nt":
        # A synchronous Windows flush can wait behind unrelated archive I/O.
        # Submit all four at once and collect every completion before closing.
        with (nullcontext(pool) if pool else ThreadPoolExecutor(len(descriptors))) as workers:
            jobs = []
            try:
                for fd in descriptors:
                    jobs.append(workers.submit(_flush_file, fd))
            finally:
                # The shared pool outlives the file context. A failed submit
                # or flush must never race descriptor reuse in a later export.
                wait(jobs)
            for job in jobs:
                job.result()
    else:
        for fd in descriptors:
            os.fsync(fd)


class _ArchiveStage(ExitStack):
    """Exclusive, single-use archive files. Never reuse a failed export."""
    def __init__(self, folder):
        super().__init__()
        def create(**options):
            path = folder/(uuid.uuid4().hex+'.partial')
            return self.enter_context(path.open("x+", **options))
        try:
            # Coalesce the CSV and event writes before the staged hashes.
            # Long recordings still stream within these fixed buffer limits.
            self.data = create(encoding="utf8", newline="", buffering=512*1024)
            self.events = create(encoding="utf8", buffering=64*1024)
            self.metadata = create(encoding="utf8")
            self.checksum = create(encoding="ascii")
        except BaseException:
            self.close()
            raise

    def cancel_unused(self):
        # Only called before a stage has been handed to an exporter. A failed
        # or interrupted export keeps all its partial evidence for inspection.
        paths = [Path(h.name) for h in (self.data,self.events,self.metadata,self.checksum)]
        self.close()
        for path in paths:
            try:
                if not path.is_symlink() and path.stat().st_size == 0:
                    path.unlink()
            except OSError:
                pass


def publish(temp, target):
    if target.exists():
        if file_hash(temp) != file_hash(target):
            raise ValueError('Existing RAW1 evidence differs. Kept both copies.')
        temp.unlink()
    else:
        if os.name=="nt":
            temp.rename(target)  # Windows refuses replacement
        else:
            os.link(temp,target)
            temp.unlink()


def _verify_published(folder, expected_meta, pool=None):
    """Read all four published files before CLOSE, pinned to the staged seal.

    Windows can block each open behind bulk I/O. These reads are independent
    and never use the serial link, journal connection or staging handles.
    """
    with (nullcontext(pool) if pool else ThreadPoolExecutor(4)) as workers:
        metadata = workers.submit((folder/"metadata.json").read_bytes)
        checksum = workers.submit((folder/"metadata.sha256").read_text, "ascii")
        events = workers.submit(file_hash, folder/"events.jsonl")
        rows = workers.submit(file_hash, folder/"raw.csv")
        encoded = metadata.result()
        if (hashlib.sha256(encoded).hexdigest() != expected_meta
                or checksum.result().strip() != expected_meta):
            raise ValueError("Published metadata differs from the staged seal. Preserve the journal.")
        receipt = json.loads(encoded.decode("utf8"))
        if events.result() != receipt["events_sha256"]:
            raise ValueError("Evidence seal or event checksum differs. Preserve the journal.")
        if rows.result() != receipt["sha256"]:
            raise ValueError("Stored RAW1 checksum differs. Preserve the journal for recovery.")
        return receipt


def verify(folder):
    meta=folder/'metadata.json'
    encoded=meta.read_bytes()
    receipt=json.loads(encoded.decode('utf8'))
    seal=folder/'metadata.sha256'
    if 'events_sha256' in receipt or seal.exists():
        if (not seal.exists() or seal.read_text('ascii').strip()!=hashlib.sha256(encoded).hexdigest()
                or file_hash(folder/'events.jsonl')!=receipt.get('events_sha256')):
            raise ValueError('Evidence seal or event checksum differs. Preserve the journal.')
    if file_hash(folder/'raw.csv')!=receipt['sha256']:
        raise ValueError('Stored RAW1 checksum differs. Preserve the journal for recovery.')
    return receipt


def reference_interval(label, options, end):
    """Freeze zero-based [start, stop) on the committed prefix, even before tick one."""
    if label not in ('EQUILIBRIUM','HOLD'):
        if options is not None:
            raise ValueError('Only equilibrium and hold marks have reference intervals.')
        return None
    opts = {} if options is None else options
    if not isinstance(opts,dict) or set(opts)-{'side','start','stop','distance_mm'}:
        raise ValueError('Unexpected reference options.')
    side = opts.get('side')
    if side is not None and (label!='HOLD' or side not in ('positive','negative')):
        raise ValueError('Choose a positive or negative hold.')
    distance = opts.get('distance_mm')
    if distance is not None and (not side or type(distance) not in (int,float)
                                 or not 0 < distance <= 1e6 or distance < 1e-6):
        raise ValueError('Enter a finite measured distance magnitude in mm for a signed hold.')
    if 'start' in opts or 'stop' in opts:
        start,stop = opts.get('start'),opts.get('stop')
        if (type(start) is not int or type(stop) is not int or
                not 0 <= start < stop <= end or stop-start > 500):
            raise ValueError('Choose 1 to 500 committed rows in order.')
    else:
        start,stop = max(0,end-100),end
    return dict(id=uuid.uuid4().hex, role=side or label.lower(), start=start, stop=stop,
                distance_mm=distance)


def operator_mark(boot,rid,label,*,prefix=None,reference=None):
    """The last committed tick is a lower time bound. Never infer the release instant."""
    if label not in ('EQUILIBRIUM','HOLD','RELEASE','NOTE','CUE'):
        raise ValueError('Choose a reference or event marker.')
    folder=directory(boot,rid)
    db=sqlite3.connect((folder/'journal.sqlite3').as_uri()+'?mode=rw',uri=True,timeout=3)
    try:
        with db:
            # DeviceManager freezes the committed boundary when accepting a
            # marker and serializes sealing separately. Keep the SQLite write
            # transaction down to the INSERT. Direct callers still need the
            # original atomic read of the prefix from disk.
            if prefix is None:
                db.execute('BEGIN IMMEDIATE')
            if (folder/'metadata.json').exists():
                raise ValueError('Recording already sealed.')
            if prefix is None:
                codec=EVIDENCE if db.execute('SELECT 1 FROM settings').fetchone() else SAMPLE
                row=db.execute('SELECT start,payload FROM packets ORDER BY start DESC LIMIT 1').fetchone()
                end=row[0]+len(row[1])//codec.size if row else 0
                tick=codec.unpack(row[1][-codec.size:])[0] if row else None
                created=datetime.datetime.now(datetime.timezone.utc).isoformat()
            else:
                created,end,tick=prefix
            item=dict(label=label,committed_rows=end,preceding_tick_us=tick,
                      timing='host marker, preceding committed tick only')
            selection=reference_interval(label,reference,end)
            if selection:
                item['reference']=dict(selection,boot_id=boot,recording_id=rid,utc=created)
            db.execute('INSERT INTO events VALUES(?,?,?)',(created,'operator',json.dumps(item)))
        return item
    finally:
        db.close()


class _SamplingTiming:
    """Constant-space diagnostics over the same unwrapped ticks used for the CSV."""

    def __init__(self):
        self.intervals = self.elapsed = self.sum_squares = 0
        self.max_interval = self.max_fresh_gap = 0
        self.first_fresh = self.last_fresh = None

    def observe(self, tick, dt, fresh):
        if dt is None:  # First row or a new clock segment. Never bridge a clock break.
            self.last_fresh = None
        else:
            self.intervals += 1
            self.elapsed += dt
            self.sum_squares += dt * dt
            self.max_interval = max(self.max_interval, dt)
        if fresh:
            if self.first_fresh is None:
                self.first_fresh = tick
            if self.last_fresh is not None:
                self.max_fresh_gap = max(self.max_fresh_gap, tick - self.last_fresh)
            self.last_fresh = tick

    def summary(self, fresh_rows, clock_breaks):
        n = self.intervals
        tick_hz = fresh_hz = jitter = None
        if n and not clock_breaks:
            tick_hz = n * 1e6 / self.elapsed
            if fresh_rows >= 2:
                fresh_hz = (fresh_rows - 1) * 1e6 / (self.last_fresh - self.first_fresh)
            if n >= 2:
                # Population standard deviation. Keep the subtraction exact in integer µs.
                jitter = math.sqrt(n * self.sum_squares - self.elapsed ** 2) / n
        return dict(tick_hz=tick_hz, fresh_xyz_hz=fresh_hz, tick_jitter_us=jitter,
                    max_tick_gap_us=self.max_interval or None,
                    max_fresh_gap_us=self.max_fresh_gap or None,
                    clock_discontinuities=clock_breaks)


class Journal:
    """Only a fully committed contiguous prefix can advance the board's read cursor."""

    def __init__(self, boot, rid, port, firmware, *, resume_board=None):
        self.stream=None
        self._seal_pool=None
        self.pending_stop=None
        self.folder = directory(boot, rid)
        self.folder.mkdir(exist_ok=True, parents=True)
        self.db = sqlite3.connect(self.folder / 'journal.sqlite3')
        try:
            # Local per-recording ledger. WAL needs one durable append per packet
            # instead of creating, syncing and unlinking a rollback file each time.
            # No cumulative ACK may advance ahead of a successful FULL commit.
            mode=self.db.execute('PRAGMA journal_mode=WAL').fetchone()[0]
            if mode=='wal':
                # Avoid recurring checkpoint I/O during the hold, release and
                # first post-release window. Bound WAL growth on long recordings.
                self.db.execute('PRAGMA wal_autocheckpoint=2048')
            self.db.execute('PRAGMA synchronous=FULL')
            # Publish the schema, immutability triggers and identity together.
            # Without a BEGIN, executescript syncs each DDL statement separately
            # before the receiver can start. The origin block commits the batch
            # with FULL durability. Closing on any setup error rolls it back.
            self.db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS origin(singleton INTEGER PRIMARY KEY, created TEXT,
                    boot INTEGER, rid INTEGER, port TEXT, firmware TEXT);
                CREATE TABLE IF NOT EXISTS packets(start INTEGER PRIMARY KEY, payload BLOB, sha TEXT);
                CREATE TABLE IF NOT EXISTS settings(singleton INTEGER PRIMARY KEY, value TEXT, digest TEXT);
                CREATE TRIGGER IF NOT EXISTS frozen_settings BEFORE UPDATE ON settings
                    BEGIN SELECT RAISE(ABORT,'immutable settings'); END;
                CREATE TRIGGER IF NOT EXISTS keep_settings BEFORE DELETE ON settings
                    BEGIN SELECT RAISE(ABORT,'immutable settings'); END;
                CREATE TRIGGER IF NOT EXISTS frozen_packets BEFORE UPDATE ON packets WHEN EXISTS(SELECT 1 FROM settings)
                    BEGIN SELECT RAISE(ABORT,'immutable signed samples'); END;
                CREATE TRIGGER IF NOT EXISTS keep_packets BEFORE DELETE ON packets WHEN EXISTS(SELECT 1 FROM settings)
                    BEGIN SELECT RAISE(ABORT,'immutable signed samples'); END;
                CREATE TABLE IF NOT EXISTS events(created TEXT, kind TEXT, detail TEXT);
                CREATE TRIGGER IF NOT EXISTS frozen_events BEFORE UPDATE ON events
                    BEGIN SELECT RAISE(ABORT,'immutable event'); END;
                CREATE TRIGGER IF NOT EXISTS keep_events BEFORE DELETE ON events
                    BEGIN SELECT RAISE(ABORT,'immutable event'); END;
            """)
            with self.db:
                self.db.execute('INSERT OR IGNORE INTO origin VALUES(1,?,?,?,?,?)',
                                (storage.now(), boot, rid, port, firmware))
            row = self.db.execute('SELECT created,boot,rid,port,firmware FROM origin WHERE singleton=1').fetchone()
            if row[1:] != (boot, rid, port, firmware):
                raise ValueError('Different RAW1 origin. Preserve the previous journal.')
            self.origin = dict(created=row[0], boot_id=boot, recording_id=rid,
                               port=port, firmware=firmware, protocol='RAW1',
                               qualified=False, source='serial', nominal_hz=100)
            frozen=self.db.execute('SELECT value,digest FROM settings WHERE singleton=1').fetchone()
            if frozen and hashlib.sha256(frozen[0].encode()).hexdigest()!=frozen[1]:
                raise ValueError('Corrupt magnetometer configuration.')
            self.settings=json.loads(frozen[0]) if frozen else None
            self.codec=EVIDENCE if frozen else SAMPLE
            self.next = 0
            self.last_tick = None
            for start, payload in self.packets():
                self.next += len(payload)//self.codec.size
                self.last_tick = self.codec.unpack_from(payload, len(payload)-self.codec.size)[0]
            packet_log.recover(self, resume_board=resume_board)
        except Exception:
            self.db.close()
            raise

    def prepare_stream(self, *, reserve_archive=True):
        if self.stream is not None:
            raise ValueError("Acquisition log already open.")
        self.stream=packet_log.create(self, reserve_index=reserve_archive)
        if self.stream and reserve_archive:
            # Pay Windows file creation costs before START, never on a live
            # reattachment. Nothing is published until all four flushes pass.
            self._reserved = _ArchiveStage(self.folder)
            if self._seal_pool is None:
                self._seal_pool = _prepare_workers()
        self.origin['packet_storage']=('Windows write-through + SQLite' if self.stream else 'SQLite FULL')

    @staticmethod
    def _release_log(stream):
        if sqlite3.threadsafety == 3:
            stream.close()
        else:
            stream.close_handles()
        try:
            stream.path.unlink()
        except OSError:
            pass  # The complete durable database has already replaced the temporary copy.

    def finish_stream(self, worker=None):
        if self.stream is None:
            return
        stream=self.stream
        stream.finish(self)
        # The FULL commit completed on the owner. No more live index
        # queries are possible. Keep thread-affine SQLite close on the owner.
        if sqlite3.threadsafety != 3:
            stream.index.close()
        self.stream=None
        if worker is not None:
            try:
                return worker.submit(self._release_log, stream)
            except RuntimeError:
                pass  # Worker unavailable. Release synchronously.
        self._release_log(stream)

    def seal(self, board):
        if self.stream is None:
            return self.export(board)
        with (nullcontext(self._seal_pool) if self._seal_pool else ThreadPoolExecutor(1)) as worker:
            retired = self.finish_stream(worker)
            try:
                return self.export(board)
            finally:
                if retired is not None:
                    retired.result()  # No CLOSE on retirement errors.

    def packets(self):
        index = 0
        for start, data, digest in self.db.execute('SELECT start,payload,sha FROM packets ORDER BY start'):
            if index==getattr(self,'prefix_limit',None):
                break
            if (index != start or len(data) % self.codec.size or not 0 < len(data) <= BLOCK*self.codec.size
                    or hashlib.sha256(data).hexdigest() != digest):
                raise ValueError(f'RAW1 journal gap or corruption at sample {index}. No ACK sent.')
            yield start, data
            index += len(data)//self.codec.size
        yield from getattr(self,"recovered_tail",())

    def stopped(self, board, reason, at):
        # Keep the whole frozen suffix in one log generation. Across a wrap,
        # or for any automated decision, write the control event immediately.
        left=board.tail-self.next
        if (self.stream and reason == "MANUAL" and board.state == "STOPPED"
                and board.reason == "USER" and 0 <= left <= CAPACITY
                and (left<=BLOCK or left<=(packet_log.SLOTS-self.stream.slot)*BLOCK)
                and (board.boot, board.rid) == (self.origin["boot_id"], self.origin["recording_id"])):
            self.pending_stop = (at, reason, board.tail)
        else:
            self.event("capture_stop", reason)

    def event(self, kind, detail):
        with self.db:
            if self.pending_stop:
                at, reason, _ = self.pending_stop
                self.db.execute("INSERT INTO events VALUES(?,?,?)", (at, "capture_stop", reason))
            self.db.execute('INSERT INTO events VALUES(?,?,?)', (storage.now(), kind, detail[:360]))
        self.pending_stop = None

    def append(self, frame):
        if ((frame.boot, frame.rid) != (self.origin['boot_id'], self.origin['recording_id'])
                or frame.enhanced!=bool(self.settings) or frame.base != self.next or not frame.count):
            raise ValueError('RAW1 recording mismatch or sequence gap.')
        tick=self.codec.unpack_from(frame.payload,len(frame.payload)-self.codec.size)[0]
        digest=hashlib.sha256(frame.payload).hexdigest()
        if self.stream is not None:
            self.stream.put(self,frame,digest)
        else:
            with self.db:
                self.db.execute('INSERT INTO packets VALUES(?,?,?)',(self.next,frame.payload,digest))
        self.next += frame.count
        self.last_tick=tick

    def configure(self, settings):
        """Store the frozen MAG1 receipt before fetching any EVID1 row."""
        # Commit the START receipt together with the configuration, before
        # the first pull. Reopening a journal must not generate another receipt.
        epoch = self.origin.get('confirmed_epoch')
        if epoch is not None and not self.db.execute(
                "SELECT 1 FROM events WHERE kind='capture_started'").fetchone():
            self.db.execute('INSERT INTO events VALUES(?,?,?)',
                            (storage.now(), 'capture_started', str(epoch)))
            if settings is None:
                self.db.commit()
        if settings is None:
            if self.settings:
                raise ValueError('EVID1 capability missing. Cannot downgrade an existing journal.')
            return
        if self.settings is not None:
            if settings!=self.settings:
                raise ValueError('Magnetometer configuration changed. Preserve the original session.')
            return
        if self.next:
            raise ValueError('Cannot change sample layout inside an existing recording.')
        encoded=json.dumps(settings,sort_keys=True)
        with self.db:
            self.db.execute('INSERT INTO settings VALUES(1,?,?)',
                            (encoded,hashlib.sha256(encoded.encode()).hexdigest()))
        self.settings=settings
        self.codec=EVIDENCE

    def markers(self, out):
        for at,kind,detail in self.db.execute('SELECT * FROM events ORDER BY rowid'):
            item=dict(utc=at,kind=kind)
            if kind=='workflow':
                item['workflow']=json.loads(detail)
            elif kind in ('operator','automatic'):
                item.update(json.loads(detail))
            else:
                item['detail']=detail
            out.write(json.dumps(item,sort_keys=True)+'\n')
        if getattr(self,"recovered_tail",None) is not None and getattr(self,"recovered_stop",None):
            at,reason,_=self.recovered_stop
            out.write(json.dumps(dict(utc=at,kind="capture_stop",detail=reason),sort_keys=True)+'\n')

    def export(self, frame, *, partial=False, loss=None):
        if not partial and (frame.state not in ('STOPPED', 'SAVED') or frame.tail != self.next):
            raise ValueError('RAW1 transfer incomplete. Keep the board powered.')
        destination=self.folder
        if partial:
            destination=self.folder/'incomplete'/uuid.uuid4().hex
            destination.mkdir(parents=True)
        csv_path=destination/'raw.csv'
        meta_path=destination/'metadata.json'
        event_path=destination/'events.jsonl'
        if meta_path.exists():
            receipt=verify(destination)
            if (receipt['boot_id'],receipt['recording_id'],receipt['rows'])!=(frame.boot,frame.rid,self.next):
                raise ValueError('Existing archive does not match this recording.')
            return receipt
        previous = None
        segment = gaps = invalid = count = wraps = fresh = 0
        counts = Counter()
        plateau=magnetic.Plateau()
        sampling=_SamplingTiming()
        config=self.settings or {}
        temp_us=config.get('temperature_read_us')
        stage = None if partial else getattr(self, "_reserved", None)
        if stage is not None:
            self._reserved = None
        with (stage or _ArchiveStage(destination)) as files:
            out, events = files.data, files.events
            metadata, checksum = files.metadata, files.checksum
            pending, event_tmp = Path(out.name), Path(events.name)
            meta_tmp, seal = Path(metadata.name), Path(checksum.name)
            self.markers(events)
            def mark(kind,index,tick):
                events.write(json.dumps(dict(kind='automatic',label=kind,index=index,micros_u32=tick))+'\n')
            writer=csv.writer(out)
            writer.writerow(['index','micros_u32','segment','t_us_unwrapped','delta_us','timing',
                             'bx','by','bz','qmc_status','fresh_valid','axis_bytes_le','flags',
                             'fresh_xyz','inside_legacy_model_envelope','temp_read_us','temp_age_us',
                             'temperature_c','temperature_state','wire_bx','wire_by','wire_bz','wire_status'])
            prior_flags=set()
            for start,data in self.packets():
                for i,row in enumerate(self.codec.iter_unpack(data),start):
                    tick,x,y,z,status,valid=row[:6]
                    timing=''
                    dt=None if previous is None else (tick-previous)&0xffffffff
                    if dt is None:
                        t=tick
                        mark('FIRST_TICK',i,tick)
                        initial_age=None if temp_us is None else (tick-temp_us)&0xffffffff
                        first=t
                    elif dt==0 or dt>=2**31:
                        segment+=1
                        t=tick
                        timing='CLOCK_DISCONTINUITY'
                        dt=None
                    else:
                        wraps+=tick<previous
                        t+=dt
                        if dt>15000:
                            timing='LONG_INTERVAL'
                    previous=tick
                    gaps+=bool(timing)
                    if timing:
                        mark(timing,i,tick)
                        plateau.reset()
                    info=magnetic.describe(row,self.settings)
                    if plateau.observe(info):
                        info['flags'].append('POSSIBLE_NONLINEARITY')
                    for flag in info['flags']:
                        counts[flag]+=1
                        if flag not in prior_flags:
                            mark(flag,i,tick)
                    prior_flags=set(info['flags'])
                    sampling.observe(t,dt,info['fresh'])
                    fresh+=info['fresh']
                    invalid+=valid!=1
                    count+=1
                    age=None if initial_age is None or segment else initial_age+t-first
                    temp=config.get('temperature_c')
                    ts=('UNAVAILABLE' if temp_us is None else 'INVALID' if temp is None else
                        'UNKNOWN_AGE' if age is None else 'STALE' if age>=5000000 else 'RECENT')
                    # Legacy columns retain old wire values for old readers. EVID1 leaves missing axes blank.
                    axes=info['axes'] if self.settings or (valid in (0,2) and x==y==z==0) else (x,y,z)
                    writer.writerow((i,tick,segment,t,dt,timing,*axes,info['status'],valid,
                                     info['axis_bytes'],'|'.join(info['flags']),int(info['fresh']),
                                     int(info['in_model_range']),temp_us,age,temp if ts=='RECENT' else None,
                                     ts,x,y,z,status))
            if count!=self.next:
                raise ValueError('RAW1 stored row count changed. Final ACK withheld.')
            if count:
                mark('PREFIX_END' if partial else frame.reason,count-1,previous)
            losses=[]
            if partial:
                losses.extend((loss or 'INTERRUPTED_UNKNOWN_TAIL').split('|'))
            if frame.reason in ('FULL','LIMIT'):
                losses.append('ACQUISITION_STOPPED_'+frame.reason)
            host_stop=self.origin.get('host_stop_reason')
            if host_stop in ('STORAGE','ROW_LIMIT'):
                losses.append('ACQUISITION_STOPPED_'+host_stop)
            if gaps:
                losses.append('TIMING_DISCONTINUITY')
            if counts['SKIPPED_CONVERSION']:
                losses.append('SENSOR_SKIPS_AMOUNT_UNKNOWN')
            if count!=fresh:
                losses.append('UNAVAILABLE_OR_INVALID_CONVERSIONS')
            if not count:
                losses.append('NO_OBSERVATIONS')
            receipt=dict(self.origin,rows=count,invalid_rows=invalid,fresh_rows=fresh,timing_flags=gaps,
                         wraps=wraps,end_reason='INTERRUPTED' if partial else frame.reason,
                         transfer_complete=not partial,
                         operator_stopped=not partial and frame.reason=='USER' and host_stop in (None,'MANUAL'),
                         session_complete=not partial and frame.reason=='USER' and count>0
                                          and host_stop not in ('STORAGE','ROW_LIMIT'),
                         continuous_timebase=bool(count and not gaps),
                         sampling_timing=sampling.summary(fresh,segment),
                         known_unarchived_min=max(0,frame.tail-count),unknown_tail=partial,
                         loss_indicators=losses,flag_counts=dict(counts),configuration=self.settings,
                         layout='EVID1' if self.settings else 'RAW1',
                         sha256=_staged_hash(out),events_sha256=_staged_hash(events))
            json.dump(receipt,metadata,indent=2)
            staged_seal = _staged_hash(metadata)
            checksum.write(staged_seal+'\n')
            checksum.flush()
            _sync_archive(out,events,metadata,checksum,pool=getattr(self, "_seal_pool", None))
        pool = getattr(self, "_seal_pool", None)
        if pool is not None and not partial:
            # These paths are independent. Publish neither metadata nor its
            # seal until both flushed files are in place.
            events_job = pool.submit(publish, event_tmp, event_path)
            try:
                publish(pending, csv_path)
            finally:
                events_job.result()
        else:
            publish(pending,csv_path)
            publish(event_tmp,event_path)
        publish(meta_tmp,meta_path)
        publish(seal,destination/'metadata.sha256')
        if os.name == 'nt' and not partial:
            return _verify_published(destination, staged_seal, getattr(self, "_seal_pool", None))
        return verify(destination)

    def close(self):
        try:
            if getattr(self,'stream',None):
                stream,self.stream=self.stream,None
                stream.close()
        finally:
            try:
                if getattr(self, "_reserved", None):
                    stage,self._reserved = self._reserved,None
                    stage.cancel_unused()
            finally:
                try:
                    if getattr(self, "_seal_pool", None) is not None:
                        pool,self._seal_pool=self._seal_pool,None
                        pool.shutdown(wait=True)
                finally:
                    self.db.close()


def archives():
    """Include interrupted journals even when the board is absent or has rebooted."""
    root=storage.HOME/'experiments'/'_raw1'
    result=[]
    for db in root.glob('????????-????????/journal.sqlite3'):
        try:
            boot,rid=(int(v,16) for v in db.parent.name.split('-'))
        except ValueError:
            continue
        if not rid or not db.resolve().is_relative_to(root.resolve()):
            continue
        sealed=(db.parent/'metadata.json').exists()
        sample=None
        if sealed:
            try:
                path=db.parent/'metadata.json'
                if file_hash(path)==(db.parent/'metadata.sha256').read_text('ascii').strip():
                    meta=json.loads(path.read_text('utf8'))
                    if (meta['boot_id'],meta['recording_id'])==(boot,rid) and 'workflow' in meta:
                        sample=meta['workflow']['sample']['label']
            except (OSError,ValueError,KeyError,TypeError):
                pass  # Still offer the normal verification and recovery paths.
        result.append(dict(boot_id=boot,recording_id=rid,sealed=sealed,
                           sample=sample,modified=db.stat().st_mtime,
                           partial=any(db.parent.glob('incomplete/*/metadata.json'))))
    return sorted(result,key=lambda item:item['modified'],reverse=True)


def latest_prefix(boot,rid):
    folder=directory(boot,rid)
    candidates=list(folder.glob('incomplete/*/metadata.json'))
    if not candidates:
        raise ValueError('Export the verified prefix first.')
    return max(candidates,key=lambda p:p.stat().st_mtime_ns).parent


def recover_prefix(boot,rid,loss):
    """Snapshot an interrupted ledger in read-only mode. No ACK and no in-place repair."""
    from engines.v6.raw1 import Frame
    folder=directory(boot,rid)
    if (folder/'metadata.json').exists():
        raise ValueError('Recording already exported. Download the existing evidence.')
    obj=Journal.__new__(Journal)
    obj.folder=folder
    obj.db=sqlite3.connect((folder/'journal.sqlite3').as_uri()+'?mode=ro',uri=True)
    try:
        obj.db.execute('BEGIN')
        row=obj.db.execute('SELECT created,boot,rid,port,firmware FROM origin WHERE singleton=1').fetchone()
        if not row or row[1:3]!=(boot,rid):
            raise ValueError('Journal identity mismatch.')
        obj.origin=dict(created=row[0],boot_id=boot,recording_id=rid,port=row[3],firmware=row[4],
                        protocol='RAW1',qualified=False,source='serial',nominal_hz=100)
        context=obj.db.execute("SELECT detail FROM events WHERE kind='workflow' LIMIT 1").fetchone()
        if context:
            obj.origin['workflow']=json.loads(context[0])
        has_settings=obj.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'").fetchone()
        frozen=obj.db.execute('SELECT value,digest FROM settings WHERE singleton=1').fetchone() if has_settings else None
        if frozen and hashlib.sha256(frozen[0].encode()).hexdigest()!=frozen[1]:
            raise ValueError('Magnetometer settings failed integrity check.')
        obj.settings=json.loads(frozen[0]) if frozen else None
        obj.codec=EVIDENCE if frozen else SAMPLE
        obj.next=0
        try:
            for _,data in obj.packets():
                obj.next+=len(data)//obj.codec.size
            obj.recovered_tail=packet_log.remaining(obj,recover_stop=True)
            obj.next+=sum(len(data)//obj.codec.size for _,data in obj.recovered_tail)
        except (ValueError,OSError):
            # Isolate the good prefix for inspection. Resume still fails closed on this ledger.
            obj.prefix_limit=obj.next
            loss=loss+'|PACKET_DAMAGED_OR_MISSING'
        return obj.export(Frame(boot,rid,'UNKNOWN','UNKNOWN',0,obj.next,b''),partial=True,loss=loss)
    except sqlite3.Error as exc:
        raise ValueError('Journal unreadable. Preserve it for recovery.') from exc
    finally:
        obj.close()
