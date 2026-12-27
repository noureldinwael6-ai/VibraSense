"""Bounded Windows packet log. A successful sector write must precede SQLite
visibility and the cumulative ACK. Control events remain FULL synchronous.
Every rotation first persists the whole WAL via a FULL metadata transaction.
"""
import hashlib
import sqlite3
import struct
import time
import uuid

from engines.v6.raw1 import BLOCK, CAPACITY
import ctypes as ct
from ctypes import wintypes as win
import os


class AlignedFile:
    def __init__(self, path):
        kernel=ct.WinDLL("kernel32",use_last_error=True)
        def api(name, *args, result=win.BOOL):
            fn=getattr(kernel,name)
            fn.argtypes=args
            fn.restype=result
            return fn
        create=api("CreateFileW",win.LPCWSTR,win.DWORD,win.DWORD,win.LPVOID,win.DWORD,win.DWORD,win.HANDLE,
                   result=win.HANDLE)
        self.write=api("WriteFile",win.HANDLE,win.LPVOID,win.DWORD,ct.POINTER(win.DWORD),win.LPVOID)
        self.flush=api("FlushFileBuffers",win.HANDLE)
        self.seek=api("SetFilePointerEx",win.HANDLE,ct.c_longlong,win.LPVOID,win.DWORD)
        self.release=api("CloseHandle",win.HANDLE)
        self.storage=ct.create_string_buffer(8192)
        self.ptr=(ct.addressof(self.storage)+4095)&~4095
        # GENERIC_WRITE, FILE_SHARE_READ, OPEN_EXISTING,
        # FILE_FLAG_WRITE_THROUGH | FILE_FLAG_NO_BUFFERING.
        self.handle=create(str(path),0x40000000,1,None,3,0xA0000000,None)
        if self.handle==win.HANDLE(-1).value:
            raise ct.WinError(ct.get_last_error())
        self.position=None
        self._fresh=True
        # Pin only our single sector. A large copy should not evict the
        # staging buffer immediately before a write-through request.
        self._unlock=None
        try:
            unlock=api("VirtualUnlock",win.LPVOID,ct.c_size_t)
            if api("VirtualLock",win.LPVOID,ct.c_size_t)(self.ptr,SIZE):
                self._unlock=unlock
        except (AttributeError,OSError):
            pass

    def reserve(self):
        """Initialize the ring on the same uncached handle used during capture."""
        if not self._fresh:
            raise ValueError("Cannot overwrite an initialized acquisition log.")
        self._fresh=False
        if not self.seek(self.handle,0,None,0):
            raise ct.WinError(ct.get_last_error())
        # Mixing a cached 4 MiB zero fill with unbuffered sector updates can
        # force cache coherency work onto the serial owner during acquisition.
        zeros=ct.create_string_buffer(RESERVE+SIZE-1)
        ptr=(ct.addressof(zeros)+SIZE-1)&~(SIZE-1)
        self._write_all(ptr,RESERVE)
        if not self.flush(self.handle):
            raise ct.WinError(ct.get_last_error())
        self.position=RESERVE

    def _write_all(self,ptr,size):
        written=win.DWORD()
        if not self.write(self.handle,ptr,size,ct.byref(written),None):
            raise ct.WinError(ct.get_last_error())
        if written.value!=size:
            raise OSError("Short write to the acquisition log.")

    def put(self,index,block):
        size=len(block)
        if size!=SIZE or not 0<=index<SLOTS:
            raise ValueError("Invalid packet block")
        self._fresh=False
        # The synchronous write advances this private file pointer. Re-seek
        # on rotation, a retried slot or any unknown/short completion.
        offset=index*size
        last,self.position=self.position,None
        if last!=offset and not self.seek(self.handle,offset,None,0):
            raise ct.WinError(ct.get_last_error())
        ct.memmove(self.ptr,block,size)
        self._write_all(self.ptr,size)
        self.position=offset+size

    def close(self):
        if self._unlock is not None:
            self._unlock(self.ptr,SIZE)
            self._unlock=None
        if not self.release(self.handle):
            raise ct.WinError(ct.get_last_error())


SIZE=4096
SLOTS=1024
RESERVE=SIZE*SLOTS
# Budget a full window of 1024 ordinary WAL updates plus B-tree splits.
# Slow volumes may grow the index incrementally after a smaller initial
# spill. Free-space checks always budget the full reservation.
WAL_RESERVE=6*1024**2
WAL_STEP=256*1024
WAL_INITIAL=13*WAL_STEP
WAL_PREP_SECONDS=1.5
# Includes time already spent opening and syncing the new journal.
START_RESERVE_SECONDS=1.25
HEADER=struct.Struct("<8s16sIIIIHH")
MAGIC=b"VSLOG01\0"
# A frozen multi-packet drain can carry the confirmed manual stop in its
# first durable receipt. Regular packet sectors keep their original layout.
STOP_MAGIC=b"VSSTOP01"
STOP=struct.Struct("<IH")
EMPTY=bytes(SIZE)


def active(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='packet_log'").fetchone():
        return None
    return db.execute("SELECT token,base FROM packet_log WHERE id=1").fetchone()


def filename(folder, token):
    if not isinstance(token, bytes) or len(token)!=16:
        raise ValueError("Invalid acquisition log ID")
    return folder/("packets-"+token.hex()+".vslog")


def _reserve_index(index, db, folder, *, deadline=None):
    """Let SQLite extend its WAL at preflight, without changing stored data.

    A small page cache forces SQLite to spill an uncommitted allocation.
    Rolling back leaves the space reusable. Only SQLite writes the WAL.
    Never run this on a live reattachment or an existing packet prefix.
    """
    if db.in_transaction or index.in_transaction:
        raise ValueError("Index reservation requires idle connections.")
    size = index.execute("PRAGMA cache_size").fetchone()[0]
    try:
        index.execute("PRAGMA cache_size=32")
        index.execute("BEGIN IMMEDIATE")
        # Stop speculative allocation before the next spill would consume
        # the remaining startup budget, even inside the initial window.
        # Nothing in this transaction commits. Live WAL growth remains
        # SQLite-managed, with the same independent visibility before ACK.
        index.execute("CREATE TABLE vs_preflight_space(space BLOB)")
        start=time.perf_counter()
        previous=start
        for end in range(WAL_STEP,WAL_RESERVE+1,WAL_STEP):
            if deadline is not None and previous>=deadline:
                break
            index.execute("INSERT INTO vs_preflight_space VALUES(zeroblob(?))",(WAL_STEP,))
            if deadline is not None:
                now=time.perf_counter()
                if now+(now-previous)>=deadline:
                    break
                previous=now
            if end>=WAL_INITIAL and time.perf_counter()-start>=WAL_PREP_SECONDS:
                break
    finally:
        index.rollback()
        index.execute(f"PRAGMA cache_size={size}")
    # Checkpoint the existing committed prefix. PASSIVE avoids
    # waiting on a concurrent reader, which can pin the start of the log.
    db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
    return (folder/"journal.sqlite3-wal").stat().st_size


def create(journal, *, reserve_index=True):
    """Reserve space and probe aligned I/O before START. No fallback after use."""
    if os.name!="nt" or str(journal.folder.resolve()).startswith("\\\\"):
        return None
    token=uuid.uuid4().bytes
    path=filename(journal.folder,token)
    writer=index=None
    if journal.db.execute("PRAGMA journal_mode").fetchone()[0]!="wal":
        return None
    try:
        with path.open("xb"):
            pass  # Refuse existing files. All data writes use the aligned handle.
        try:
            writer=AlignedFile(path)
            writer.reserve()
            writer.put(0,EMPTY)
            if path.stat().st_size!=RESERVE:
                raise OSError("Invalid acquisition log reservation.")
        except OSError as error:
            if writer:
                writer.close()
                writer=None
            if getattr(error,"winerror",None) not in (1,50,87):
                raise
            path.unlink()
            return None
        # Only a fully serialized SQLite build can hand off a retired
        # connection for close. Query and transaction ownership never moves.
        index=sqlite3.connect(journal.folder/"journal.sqlite3",
                              check_same_thread=sqlite3.threadsafety != 3)
        # This connection publishes the live index only. The write-through sector
        # is the durable packet receipt until the next FULL transaction.
        index.execute("PRAGMA synchronous=NORMAL")
        index.execute("PRAGMA wal_autocheckpoint=0")
        db=journal.db
        if reserve_index and not journal.next:
            journal.origin["preflight_wal_bytes"] = _reserve_index(
                index, db, journal.folder, deadline=getattr(journal,'index_deadline',None))
            journal.origin["sector_buffer_pinned"]=writer._unlock is not None
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS packet_log(id INTEGER PRIMARY KEY CHECK(id=1), token BLOB, base INTEGER)")
            db.execute("INSERT INTO packet_log VALUES(1,?,?)",(token,journal.next))
        if reserve_index and not journal.next:
            # Load the live index pages and check the reserved journal again
            # before START. Never put a placeholder sample in the ledger.
            if index.execute("SELECT start FROM packets LIMIT 1").fetchone() is not None:
                raise ValueError("Unexpected packet in a fresh acquisition journal.")
        return Stream(path,token,writer,index,journal.next)
    except Exception:
        if index:
            index.close()
        if writer:
            writer.close()
        raise


def record(token,boot,rid,slot,start,width,payload,stop=None):
    magic=STOP_MAGIC if stop else MAGIC
    raw=HEADER.pack(magic,token,boot,rid,slot,start,width,len(payload))+payload
    if stop:
        at,reason,tail=stop
        stamp=at.encode("utf8")
        if (reason!="MANUAL" or not 0<len(stamp)<=128 or len(payload)!=width*BLOCK
                or not BLOCK<tail-start<=CAPACITY):
            raise ValueError("Invalid frozen stop receipt.")
        raw+=STOP.pack(tail,len(stamp))+stamp
    return (raw+hashlib.sha256(raw).digest()).ljust(SIZE,b'\0')


def remaining(journal, *, recover_stop=False):
    """Check the current generation and reconcile a lost SQLite WAL suffix.
    Do not fill holes, substitute SQL rows, or accept bytes from another capture.
    """
    state=active(journal.db)
    if not state:
        return []
    token,base=state
    path=filename(journal.folder,token)
    if not isinstance(base,int) or not 0<=base<=journal.next or path.is_symlink() or path.stat().st_size!=RESERVE:
        raise ValueError("Acquisition log length or boundary changed. No ACK sent.")
    db_rows=iter(journal.db.execute("SELECT start,payload FROM packets WHERE start>=? ORDER BY start",(base,)))
    cursor=base
    tail=[]
    end=False
    stop=None
    # Read the fixed-size log in a single sequential pass. A thousand small
    # buffered reads can compete with bulk extraction during the last pull.
    live = getattr(journal, "stream", None)
    if live is not None and live.path == path:
        live.reader.seek(0)
        contents = live.reader.read(RESERVE + 1)
    else:
        with path.open("rb") as f:
            contents = f.read(RESERVE + 1)
    if len(contents) != RESERVE:
        raise ValueError("Short acquisition log. No ACK sent.")
    for i in range(SLOTS):
        block=contents[i*SIZE:(i+1)*SIZE]
        if block==EMPTY:
            end=True
            continue
        if len(block)!=SIZE:
            raise ValueError("Short acquisition log. No ACK sent.")
        magic,tag,boot,rid,slot,start,width,length=HEADER.unpack_from(block)
        if (magic not in (MAGIC,STOP_MAGIC) or (tag,boot,rid,slot)!=(token,journal.origin["boot_id"],journal.origin["recording_id"],i)
                or width!=journal.codec.size or not 0<length<=BLOCK*width or length%width):
            raise ValueError("Mismatched acquisition log. No ACK sent.")
        data=block[HEADER.size:HEADER.size+length]
        receipt=None
        if magic==STOP_MAGIC:
            offset=HEADER.size+length
            frozen,size=STOP.unpack_from(block,offset)
            offset+=STOP.size
            receipt=(block[offset:offset+size].decode("utf8"),"MANUAL",frozen)
        if block!=record(token,boot,rid,i,start,width,data,receipt):
            raise ValueError("Damaged acquisition log. No ACK sent.")
        if start<base:  # Fully indexed slot from an earlier rotation.
            end=True
            continue
        if end or start!=cursor:
            raise ValueError("Acquisition log gap. No ACK sent.")
        if receipt:
            if stop:
                raise ValueError("Duplicate frozen stop receipt.")
            stop=receipt
        if stop and length//width!=min(BLOCK,stop[2]-start):
            raise ValueError("Frozen recording length changed. No ACK sent.")
        if start<journal.next:
            if next(db_rows,None)!=(start,data):
                raise ValueError("Conflicting acquisition copies. No ACK sent.")
        else:
            tail.append((start,data))
        cursor+=length//width
    if cursor<journal.next or next(db_rows,None) is not None:
        raise ValueError("Incomplete acquisition log. No ACK sent.")
    if stop:
        if recover_stop:
            journal.frozen_tail=stop[2]
        saved=journal.db.execute("SELECT created,detail FROM events WHERE kind='capture_stop'").fetchall()
        if saved and saved!=[stop[:2]]:
            raise ValueError("Conflicting frozen stop times. No ACK sent.")
        if not saved and getattr(journal,"pending_stop",None)!=stop:
            if not recover_stop:
                raise ValueError("Missing or changed frozen stop time. No ACK sent.")
            journal.recovered_stop=stop
    return tail


def recover(journal, *, resume_board=None):
    """On reattachment, restore only checked, contiguous, write-through packets."""
    state=active(journal.db)
    if state is None:
        return
    path=filename(journal.folder,state[0])
    if path.is_symlink():
        raise ValueError("Unexpected acquisition log path.")
    # A live Windows writer denies this open. Never retire its receipts from
    # another connection, even if both connections have the same identity.
    with path.open("r+b"), journal.db:
        journal.db.execute("BEGIN IMMEDIATE")
        if active(journal.db)!=state:
            raise ValueError("Acquisition owner changed. No ACK sent.")
        tail=remaining(journal,recover_stop=True)
        if (resume_board and hasattr(journal,"frozen_tail") and
                (resume_board.state,resume_board.reason,resume_board.tail)!=("STOPPED","USER",journal.frozen_tail)):
            raise ValueError("Frozen recording changed. Preserve the journal and board buffer.")
        if getattr(journal,"recovered_stop",None):
            at,reason,_=journal.recovered_stop
            journal.db.execute("INSERT INTO events VALUES(?,?,?)",(at,"capture_stop",reason))
        for start,data in tail:
            journal.db.execute("INSERT INTO packets VALUES(?,?,?)",
                               (start,data,hashlib.sha256(data).hexdigest()))
            journal.next+=len(data)//journal.codec.size
            journal.last_tick=journal.codec.unpack_from(data,len(data)-journal.codec.size)[0]
        if tail:
            from . import storage
            journal.db.execute("INSERT INTO events VALUES(?,?,?)",
                               (storage.now(),"index_recovery",f"{len(tail)} packets restored from {filename(journal.folder,state[0]).name}"))
        journal.db.execute("DELETE FROM packet_log WHERE id=1")
    # A recovered log is retained as evidence after abnormal termination.


class Stream:
    def __init__(self,path,token,writer,index,start):
        self.path=path
        self.token=token
        self.writer=writer
        self.index=index
        self.base=start
        self.slot=0
        self.rotations=0
        self.retired=False
        self.tail_rows=0
        self.max_insert_s = self.max_sector_s = self.max_commit_s = 0.
        # Open before START. Keep an independent read position while the
        # exclusive write-through handle prevents replacement or deletion.
        self.reader=path.open("rb", buffering=0)

    def put(self,journal,frame,digest):
        if self.retired:
            raise ValueError("The packet log has already been sealed.")
        if len(frame.payload)%journal.codec.size or frame.count>BLOCK:
            raise ValueError("Invalid transport packet size.")
        # A frozen packet follows exactly the same write-through path as a
        # live one. No whole-log read competes with its durability deadline.
        if journal.pending_stop and (frame.state != "STOPPED" or frame.reason != "USER" or
                                     frame.count != min(BLOCK,frame.tail-frame.base) or
                                     frame.tail != journal.pending_stop[2]):
            raise ValueError("Frozen recording length changed. No ACK sent.")
        if self.slot==SLOTS:
            if remaining(journal):
                raise ValueError("Unindexed packets before rotation. No ACK sent.")
            with journal.db:
                updated=journal.db.execute("UPDATE packet_log SET base=? WHERE id=1 AND token=? AND base=?",
                                           (journal.next,self.token,self.base))
                if updated.rowcount!=1:
                    raise ValueError("Acquisition log changed. No ACK sent.")
            self.base=journal.next
            self.slot=0
            self.rotations+=1
        # Before acknowledging any part of a long frozen tail, persist the
        # user stop time and expected end alongside the first packet. Its
        # SQLite control event still commits with FULL sync at retirement.
        stop=journal.pending_stop if not self.tail_rows and frame.tail-frame.base>BLOCK else None
        sector=record(self.token,frame.boot,frame.rid,self.slot,frame.base,journal.codec.size,frame.payload,stop)
        began = time.perf_counter()
        with self.index:
            self.index.execute("INSERT INTO packets VALUES(?,?,?)",(frame.base,frame.payload,digest))
            inserted = time.perf_counter()
            self.writer.put(self.slot,sector)
            durable = time.perf_counter()
        published = time.perf_counter()
        # Wall time includes any scheduling delay during each stage.
        self.max_insert_s = max(self.max_insert_s, inserted-began)
        self.max_sector_s = max(self.max_sector_s, durable-inserted)
        self.max_commit_s = max(self.max_commit_s, published-durable)
        self.slot+=1
        if journal.pending_stop:
            self.tail_rows += frame.count

    def close(self):
        try:
            self.index.close()
        finally:
            self.close_handles()

    def close_handles(self):
        try:
            self.reader.close()
        finally:
            self.writer.close()

    def finish(self, journal):
        """FULL-sync the complete index and stop receipt before retiring the log.

        All packets are already durable. On failure the board still holds the
        final packet and the log remains available for prefix recovery.
        """
        if self.retired or journal.db.in_transaction:
            raise ValueError("Unexpected packet log transaction.")
        if journal.db.execute("PRAGMA synchronous").fetchone() != (2,):
            raise ValueError("Final journal commit must be FULL synchronous.")
        with journal.db:
            journal.db.execute("BEGIN IMMEDIATE")
            if active(journal.db) != (self.token, self.base) or remaining(journal):
                raise ValueError("Packet index incomplete. Keep the board connected.")
            if journal.pending_stop:
                at, reason, expected = journal.pending_stop
                if journal.next != expected:
                    raise ValueError("Frozen recording length changed. No ACK sent.")
                journal.db.execute("INSERT INTO events VALUES(?,?,?)", (at, "capture_stop", reason))
            cleared=journal.db.execute("DELETE FROM packet_log WHERE id=1 AND token=?",(self.token,))
            if cleared.rowcount!=1:
                raise ValueError("Missing active acquisition log.")
        self.retired = True
        journal.pending_stop = None
        journal.origin["terminal_full_rows"] = self.tail_rows
        journal.origin["max_packet_stage_s"] = dict(insert=self.max_insert_s,
            write_through=self.max_sector_s, publish=self.max_commit_s)
        journal.origin.update(packet_storage="Windows write-through + SQLite",log_rotations=self.rotations)
