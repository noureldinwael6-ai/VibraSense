"""Offline durability and recovery tests for the signed Windows transport."""
import os
import sqlite3

import pytest

from app import packet_log, raw_recording as raw, storage
from engines.v6.raw1 import Frame, SAMPLE, EVIDENCE


pytestmark=pytest.mark.skipif(os.name!="nt",reason="Windows write-through files")


@pytest.fixture
def origin(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,"HOME",tmp_path)
    return 91,23,"TEST","VS5"


def test_journal_setup_is_atomic_even_if_origin_is_refused(origin,monkeypatch):
    path=raw.directory(*origin[:2])/"journal.sqlite3"
    open_db=sqlite3.connect
    def refuse_identity(*args,**kwargs):
        db=open_db(*args,**kwargs)
        def authorise(action,table,*_):
            if action==sqlite3.SQLITE_INSERT and table=="origin":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        db.set_authorizer(authorise)
        return db
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,"connect",refuse_identity)
        with pytest.raises(sqlite3.DatabaseError,match="authorized"):
            raw.Journal(*origin)
    db=open_db(path)
    try:
        assert not db.execute("SELECT name FROM sqlite_master").fetchall()
    finally:
        db.close()
    j=raw.Journal(*origin)
    try:
        assert not j.db.in_transaction
        assert j.db.execute("PRAGMA synchronous").fetchone()==(2,)
        assert j.db.execute("SELECT boot,rid FROM origin").fetchall()==[origin[:2]]
    finally:
        j.close()


def frame(index,enhanced=False):
    row=(index*10000,-12345,9876,-3,1,1)
    payload=EVIDENCE.pack(*row,6) if enhanced else SAMPLE.pack(*row)
    return Frame(91,23,"LIVE","RUN",index,index+1,payload,enhanced)


def start(origin,enhanced=False):
    j=raw.Journal(*origin)
    j.prepare_stream()
    assert j.stream is not None
    j.configure({"configuration_matches":True} if enhanced else None)
    return j


@pytest.mark.parametrize("enhanced",[False,True])
def test_rotation_and_release_of_temporary_copy(origin,monkeypatch,enhanced):
    monkeypatch.setattr(packet_log,'SLOTS',3)
    # Tests shrink the rolling window without altering production limits.
    monkeypatch.setattr(packet_log,'RESERVE',packet_log.SIZE*3)
    j=start(origin,enhanced)
    path=j.stream.path
    try:
        for i in range(8):
            j.append(frame(i,enhanced))
            assert j.next==i+1
            assert packet_log.remaining(j)==[]
        assert j.stream.rotations==2
        assert j.db.execute("PRAGMA synchronous").fetchone()==(2,)
        j.finish_stream()
        assert not path.exists()
        assert packet_log.active(j.db) is None
    finally:
        j.close()
    j=raw.Journal(*origin)
    try:
        assert list(j.packets())==[(i,frame(i,enhanced).payload) for i in range(8)]
    finally:
        j.close()


@pytest.mark.parametrize("enhanced",[False,True])
def test_lost_index_suffix_and_readonly_recovery(origin,enhanced):
    j=start(origin,enhanced)
    try:
        j.append(frame(0,enhanced))
        def fail_commit(code,action,*_):
            if code==sqlite3.SQLITE_TRANSACTION and action=="COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        j.stream.index.set_authorizer(fail_commit)
        with pytest.raises(sqlite3.DatabaseError):
            j.append(frame(1,enhanced))
        assert j.next==1
        assert [i for i,data in j.packets()]==[0]
        assert packet_log.remaining(j)==[(1,frame(1,enhanced).payload)]
        path=j.stream.path
    finally:
        j.close()
    before=raw.file_hash(path)
    receipt=raw.recover_prefix(*origin[:2],"INTERRUPTED")
    assert receipt["rows"]==2 and not receipt["transfer_complete"]
    assert before==raw.file_hash(path)
    with sqlite3.connect(path.parent/"journal.sqlite3") as conn:
        assert conn.execute("SELECT COUNT(*) FROM packets").fetchone()[0]==1
    conn.close()
    j=raw.Journal(*origin)
    try:
        assert j.next==2 and j.last_tick==10000
        assert list(j.packets())==[(i,frame(i,enhanced).payload) for i in range(2)]
        assert packet_log.active(j.db) is None
    finally:
        j.close()
    j=raw.Journal(*origin)
    try:
        assert j.next==2
    finally:
        j.close()


def test_write_fault_refuses_cursor(origin,monkeypatch):
    j=start(origin)
    try:
        def fail(*args):
            raise OSError("injected short write")
        monkeypatch.setattr(j.stream.writer,"put",fail)
        with pytest.raises(OSError):
            j.append(frame(0))
        assert j.next==0 and not list(j.packets())
        assert packet_log.remaining(j)==[]
    finally:
        j.close()


@pytest.mark.parametrize("change",["truncate","gap","wrong capture","damage","mismatch"])
def test_never_resume_conflicting_receipts(origin,change):
    j=start(origin)
    path=j.stream.path
    token=j.stream.token
    try:
        for i in range(3):
            j.append(frame(i))
    finally:
        j.close()
    with path.open("r+b") as f:
        f.seek(packet_log.SIZE)
        if change=="truncate":
            f.truncate()
        elif change=="gap":
            f.write(packet_log.EMPTY)
        elif change=="wrong capture":
            f.write(packet_log.record(token,90,23,1,1,SAMPLE.size,frame(1).payload))
        elif change=="mismatch":
            f.write(packet_log.record(token,91,23,1,1,SAMPLE.size,frame(0).payload))
        else:
            f.seek(packet_log.SIZE+packet_log.HEADER.size)
            f.write(b"\xff")
    before=raw.file_hash(path)
    with pytest.raises(ValueError):
        raw.Journal(*origin)
    assert before==raw.file_hash(path)


def test_unsupported_storage_keeps_full_synchronous_index(origin,monkeypatch):
    def unsupported(path):
        raise OSError(22,"unsupported",str(path),87)
    monkeypatch.setattr(packet_log,"AlignedFile",unsupported)
    j=raw.Journal(*origin)
    try:
        j.prepare_stream()
        assert j.stream is None and j.db.execute("pragma synchronous").fetchone()==(2,)
        j.append(frame(0))
        assert j.next==1
    finally:
        j.close()


def test_no_second_writer_can_retire_an_active_receipt(origin):
    j=start(origin)
    try:
        j.append(frame(0))
        with pytest.raises(PermissionError):
            raw.Journal(*origin)
        assert packet_log.active(j.db)
        j.append(frame(1))
        j.finish_stream()
        assert j.next==2
    finally:
        j.close()


def test_uncached_ring_sequential_seek_retry_and_wrap(tmp_path,monkeypatch):
    path=tmp_path/"ring"
    path.touch()
    writer=packet_log.AlignedFile(path)
    try:
        writer.reserve()
        assert path.stat().st_size==packet_log.RESERVE
        seeks=[]
        seek=writer.seek
        def measured(handle,offset,pointer,origin):
            seeks.append(offset)
            return seek(handle,offset,pointer,origin)
        monkeypatch.setattr(writer,"seek",measured)
        block=b"A"*packet_log.SIZE
        writer.put(0,block)
        writer.put(1,block)
        assert seeks==[0]
        # Fail after a real write has advanced the handle. An uncertain
        # completion must never redirect the retry to the following sector.
        write=writer._write_all
        def uncertain(*args):
            write(*args)
            raise OSError("unknown completion")
        with monkeypatch.context() as patch:
            patch.setattr(writer,"_write_all",uncertain)
            with pytest.raises(OSError,match="unknown completion"):
                writer.put(2,block)
        with pytest.raises(ValueError,match="overwrite"):
            writer.reserve()
        writer.put(2,b"B"*packet_log.SIZE)
        writer.put(0,b"C"*packet_log.SIZE)
        assert seeks==[0,2*packet_log.SIZE,0]
    finally:
        writer.close()
    expected=b"C"*packet_log.SIZE+block+b"B"*packet_log.SIZE
    assert path.read_bytes()==expected.ljust(packet_log.RESERVE,b"\0")


@pytest.mark.parametrize("enhanced",[False,True])
@pytest.mark.parametrize("failure",["raw.csv","events.jsonl"])
def test_publication_failure_never_exposes_final_seal(origin,monkeypatch,enhanced,failure):
    import threading
    both=threading.Barrier(2,timeout=5)
    original=raw.publish
    finished=threading.Event()
    def paired(temp,target):
        assert target.name in {"events.jsonl","raw.csv"}
        both.wait()
        if target.name==failure:
            raise OSError("rename failed")
        original(temp,target)
        finished.set()
    journal=start(origin,enhanced)
    try:
        journal.append(frame(0,enhanced))
        monkeypatch.setattr(raw,"publish",paired)
        with pytest.raises(OSError,match="rename failed"):
            journal.seal(Frame(91,23,"STOPPED","USER",1,1,b"",enhanced))
        assert finished.is_set()
        for name in ("metadata.json","metadata.sha256",failure):
            assert not (journal.folder/name).exists()
        assert list(journal.packets())==[(0,frame(0,enhanced).payload)]
    finally:
        journal.close()


def test_poll_recovers_back_to_normal_cadence():
    from app.recording_limits import PullClock
    clock=PullClock()
    clock.begin(0)
    clock.stored(frame(0),.04,.28)
    assert clock.report()['catching_up']
    for i in range(1,9):
        t=.28+.06*i
        clock.begin(t)
        clock.stored(frame(i),t+.015,t+.02)
    assert not clock.report()['catching_up']
    assert clock.wait(t+.02,4)==pytest.approx(.07)


@pytest.mark.parametrize('enhanced',[False,True])
def test_process_exit_between_durable_receipt_and_index_commit(origin,enhanced):
    # Deliberately terminate only this isolated child at the commit boundary.
    import subprocess
    import sys
    from pathlib import Path

    child="""
import os,sys
from pathlib import Path
from app import storage
from test_packet_log import start, frame
storage.HOME=Path(sys.argv[1])
mode=bool(int(sys.argv[2]))
j=start((91,23,'TEST','VS5'),mode)
j.append(frame(0,mode))
put=j.stream.writer.put
def end_after_write(slot,block):
    put(slot,block)
    os._exit(43)
j.stream.writer.put=end_after_write
j.append(frame(1,mode))
"""
    app_dir=Path(__file__).resolve().parents[1]
    env=dict(os.environ,PYTHONPATH=os.pathsep.join((str(app_dir),str(app_dir/"tests"))),
             VIBRASENSE_DATA_DIR=str(storage.HOME),VIBRASENSE_OFFLINE="1")
    r=subprocess.run([sys.executable,"-B","-c",child,str(storage.HOME),str(int(enhanced))],
                     env=env,timeout=45)
    assert r.returncode==43
    j=raw.Journal(*origin)
    try:
        assert j.next==2
        assert list(j.packets())==[(i,frame(i,enhanced).payload) for i in range(2)]
        assert j.db.execute("SELECT count(*) FROM events WHERE kind='index_recovery'").fetchone()==(1,)
        j.prepare_stream()
        j.append(frame(2,enhanced))
        j.finish_stream()
        assert j.next==3
    finally:
        j.close()


@pytest.mark.parametrize('failure',["timeout","disk full","healthy"])
def test_slow_volume_probe_never_blocks_receiver(origin,monkeypatch,failure):
    import threading
    from types import SimpleNamespace
    from app import recording_limits as limits
    j=raw.Journal(*origin)
    gate=threading.Event()
    started=threading.Event()
    owner=threading.get_ident()
    now=[0.]
    monkeypatch.setattr(limits,"time",SimpleNamespace(time=lambda:0.,monotonic=lambda:now[0]))
    policy=limits.CaptureLimits(j,limits.validate({}),False)
    policy.prepare(0)
    def slow(produced):
        assert threading.get_ident()!=owner
        started.set()
        assert gate.wait(5)
        return failure!="disk full"
    monkeypatch.setattr(policy,"_storage_available",slow)
    try:
        now[0]=.6
        assert policy.due(60) is None
        assert started.wait(3)
        check=policy.pending
        for i in range(61,148):
            now[0]=i/100
            assert policy.due(i) is None and policy.pending is check
        if failure=="timeout":
            now[0]=1.61
            assert policy.due(161)=="STORAGE"
            assert policy.storage_stop=="timeout_queued"
        else:
            gate.set()
            check.result(timeout=2)
            assert policy.due(148)==("STORAGE" if failure=="disk full" else None)
    finally:
        gate.set()
        policy.close()
        j.close()


@pytest.mark.parametrize("enhanced",[False,True],ids=["RAW1","EVID1"])
def test_stalled_writer_retains_board_prefix_and_catches_up(origin,monkeypatch,enhanced):
    # A blocked drive must never earn an early ACK. Model a backlog larger
    # than the one observed during a simultaneous large archive extraction.
    from threading import Event
    from app import device
    from raw1_port import RawPort
    from test_m8_sensor import EvidencePort
    from test_m8_streaming import finish, wait_for

    storage.init()
    port=EvidencePort() if enhanced else RawPort()
    codec=EVIDENCE if enhanced else SAMPLE
    if enhanced:
        port.batch=[codec.unpack(frame(i,True).payload) for i in range(9)]
    else:
        port.auto=9
    blocked,release=Event(),Event()
    put=packet_log.AlignedFile.put

    def stall(writer,index,block):
        if block!=packet_log.EMPTY and not blocked.is_set():
            blocked.set()
            assert release.wait(7)
        put(writer,index,block)

    monkeypatch.setattr(device,"open_port",lambda _:port)
    monkeypatch.setattr(packet_log.AlignedFile,"put",stall)
    host=device.DeviceManager()
    try:
        host.connect("TEST_ONLY")
        host.raw_start(31,1)
        assert blocked.wait(7)
        port.auto=0
        port.rows.extend(codec.unpack(frame(i,enhanced).payload) for i in range(9,369))
        assert port.first==0 and port.offered==9
        assert host.state()["raw"]["saved"]==0
        release.set()
        wait_for(lambda:port.first==369)
        host.raw_stop(31,1)
        finish(host)
        assert port.mode=="SAVED" and len(port.threads)==1
        assert raw.verify(raw.directory(31,1))["rows"]==369
        journal=raw.Journal(31,1,"TEST_ONLY","5.1")
        try:
            payload=b"".join(data for _,data in journal.packets())
            assert list(codec.iter_unpack(payload))==port.rows
        finally:
            journal.close()
    finally:
        release.set()
        host.stop.set()
        host.owner.shutdown(wait=True)
        host.analysis.shutdown(wait=True)


def test_slow_storage_batches_only_after_ring_is_caught_up():
    from types import SimpleNamespace
    from app.recording_limits import PullClock

    cadence = PullClock()
    cadence.begin(0)
    cadence.stored(SimpleNamespace(base=0, tail=8), .02, .08)
    # Don't turn a 60 ms write into an endless stream of small sync writes.
    assert cadence.wait(.08, 5) == pytest.approx(.04)
    assert cadence.wait(.08, .01) == .01
    assert cadence.report()["pressure_polls"] == 1
    assert not cadence.report()["catching_up"]
    cadence.begin(.12)
    cadence.stored(SimpleNamespace(base=8, tail=36), .14, .15)
    assert cadence.report()["catching_up"]
    assert cadence.wait(.15, 5) == pytest.approx(.025)
    cadence.begin(.175)
    cadence.stored(SimpleNamespace(base=36, tail=40), .2, .37)
    assert cadence.wait(.37, 5) == 0


@pytest.mark.parametrize("granted", [False, True])
def test_capture_timer_balanced_without_mmcss(monkeypatch, granted):
    from app import recording_limits as limits
    from types import SimpleNamespace
    calls=[]
    def call(name,result=0):
        def invoke(value):
            calls.append((name,value))
            return result
        return invoke
    timer=SimpleNamespace(timeBeginPeriod=call("begin",0 if granted else 97),
                          timeEndPeriod=call("end"))
    monkeypatch.setattr(limits.ctypes,"WinDLL",lambda *a,**kw:timer)
    scope=limits.CaptureScheduling()
    assert scope.start()=="standard"
    assert scope.fine_waits is granted
    scope.finish()
    scope.finish()
    assert not scope.fine_waits
    assert calls==[("begin",1)]+([("end",1)] if granted else [])


def test_capture_scheduling_is_thread_scoped_and_optional(monkeypatch):
    from app import recording_limits as limits
    import threading
    from types import SimpleNamespace

    calls = []
    def join(category, index):
        calls.append((category, threading.get_ident()))
        return 23
    def leave(token):
        calls.append((token, threading.get_ident()))
        return 1

    fake = SimpleNamespace(AvSetMmThreadCharacteristicsW=join,
                           AvRevertMmThreadCharacteristics=leave)
    monkeypatch.setattr(limits.ctypes, "WinDLL", lambda *a, **kw: fake)
    scope = limits.CaptureScheduling()
    assert scope.start() == "MMCSS Capture"
    scope.finish()
    scope.finish()
    assert calls == [("Capture", threading.get_ident()), (23, threading.get_ident())]
    def refused(*args):
        raise OSError("No scheduling service")
    scope.join = refused
    assert scope.start() == "standard"
    scope.finish()
    assert len(calls) == 2


def test_continuous_twenty_row_packets_do_not_trigger_backlog_mode():
    from types import SimpleNamespace
    from app.recording_limits import PullClock
    cadence = PullClock()
    for i in range(20):
        t = .09*i
        cadence.begin(t)
        cadence.stored(SimpleNamespace(base=i*20, tail=(i+1)*20), t+.03, t+.04)
        assert cadence.wait(t+.04, 3) == pytest.approx(.05)
        assert not cadence.report()["catching_up"]


@pytest.mark.parametrize("enhanced", [False, True])
def test_seal_waits_for_every_sync_before_publication(origin, monkeypatch, enhanced):
    import threading
    journal = start(origin, enhanced)
    try:
        journal.append(frame(0, enhanced))
        journal.finish_stream()
        end = Frame(91,23,"STOPPED","USER",0,1,b"",enhanced)
        ready = threading.Barrier(4, timeout=5)
        seen = set()
        sync = os.fsync
        def fault(fd):
            seen.add(fd)
            last = ready.wait() == 0
            assert not (journal.folder/"raw.csv").exists()
            if last:
                raise OSError("injected seal failure")
            sync(fd)
        with monkeypatch.context() as patch:
            patch.setattr(os, "fsync", fault)
            with pytest.raises(OSError, match="injected seal failure"):
                journal.export(end)
        assert len(seen) == 4
        assert all(not (journal.folder/name).exists() for name in
                   ("raw.csv","events.jsonl","metadata.json","metadata.sha256"))
        assert journal.export(end)["rows"] == 1
        assert raw.verify(journal.folder)["transfer_complete"]
    finally:
        journal.close()


@pytest.mark.parametrize("enhanced",[False,True])
@pytest.mark.parametrize("last",[False,True])
def test_confirmed_manual_stop_is_one_transaction(origin,enhanced,last):
    j=start(origin,enhanced)
    j.append(frame(0,enhanced))
    board=Frame(91,23,"STOPPED","USER",0,1+int(last),b"",enhanced)
    j.stopped(board,"MANUAL","stop-time")
    trace=[]
    j.db.set_trace_callback(trace.append)
    try:
        if last:
            j.append(Frame(91,23,"STOPPED","USER",1,2,frame(1,enhanced).payload,enhanced))
        j.finish_stream()
        assert j.next==board.tail
        assert j.origin["terminal_full_rows"]==int(last)
        assert trace.count("COMMIT")==1
        assert packet_log.active(j.db) is None
        assert j.db.execute("SELECT created,detail FROM events WHERE kind='capture_stop'").fetchall()==[
            ("stop-time","MANUAL")]
    finally:
        j.close()
    reopened=raw.Journal(*origin)
    try:
        assert list(reopened.packets())==[(i,frame(i,enhanced).payload) for i in range(board.tail)]
    finally:
        reopened.close()


@pytest.mark.parametrize("enhanced",[False,True])
def test_denied_terminal_commit_preserves_ack_and_reopens(origin,enhanced):
    j=start(origin,enhanced)
    j.append(frame(0,enhanced))
    board=Frame(91,23,"STOPPED","USER",1,2,frame(1,enhanced).payload,enhanced)
    j.stopped(board,"MANUAL","end")
    def deny(code,action,*args):
        return (sqlite3.SQLITE_DENY if code==sqlite3.SQLITE_TRANSACTION and action=="COMMIT"
                else sqlite3.SQLITE_OK)
    j.db.set_authorizer(deny)
    try:
        j.append(board)
        with pytest.raises(sqlite3.DatabaseError):
            j.finish_stream()
        assert j.next==2 and not j.stream.retired
        assert j.pending_stop and packet_log.active(j.db)
        assert j.db.execute("SELECT count(*) FROM events WHERE kind='capture_stop'").fetchone()==(0,)
    finally:
        j.db.set_authorizer(None)
        j.close()
    reopened=raw.Journal(*origin)
    try:
        assert reopened.next==2
        assert list(reopened.packets())==[(i,frame(i,enhanced).payload) for i in range(2)]
        assert reopened.export(board)["rows"]==2
    finally:
        reopened.close()


@pytest.mark.parametrize("reason", ["STORAGE","DURATION","POST_MARK"])
def test_automatic_stop_is_still_durable_before_further_reads(origin, reason):
    j=start(origin)
    try:
        j.stopped(Frame(91,23,"STOPPED","USER",0,1,b""),reason,"at")
        assert not j.pending_stop
        with sqlite3.connect(j.folder/"journal.sqlite3") as other:
            assert other.execute("SELECT detail FROM events WHERE kind='capture_stop'").fetchone()==(reason,)
        other.close()
    finally:
        j.close()


def test_repeated_slow_writes_consume_the_idle_budget():
    from app.recording_limits import PullClock
    clock=PullClock()
    clock.begin(1)
    clock.stored(frame(0),1.02,1.40)
    assert clock.wait(1.40,10)==0
    clock.begin(1.40)
    clock.stored(frame(1),1.43,1.44)
    assert clock.wait(1.44,10)<.02
    assert clock.report()["reserve_polls"]==1
    for i in range(2,15):
        t=1.4+i*.09
        clock.begin(t)
        clock.stored(frame(i),t+.02,t+.03)
    assert clock.wait(t+.03,10)==pytest.approx(.06)


@pytest.mark.parametrize("enhanced",[False,True])
def test_frozen_packet_durable_before_whole_log_scan(origin,monkeypatch,enhanced):
    j=start(origin,enhanced)
    try:
        j.append(frame(0,enhanced))
        last=Frame(91,23,"STOPPED","USER",1,2,frame(1,enhanced).payload,enhanced)
        j.stopped(last,"MANUAL","stop")
        scans=[]
        real=packet_log.remaining
        def check(journal):
            scans.append(journal.next)
            return real(journal)
        monkeypatch.setattr(packet_log,"remaining",check)
        j.append(last)
        assert scans==[] and j.next==2
        assert packet_log.active(j.db) and not j.stream.retired
        j.finish_stream()
        assert scans==[2] and not packet_log.active(j.db)
        assert j.export(last)["rows"]==2
    finally:
        j.close()


def test_staged_hash_matches_exact_published_bytes(tmp_path):
    p=tmp_path/"encoded.partial"
    with p.open("x+", encoding="utf8", newline="") as handle:
        handle.write("header\r\n")
        handle.write("\u00b5s,\u00b0C\n")
        assert raw._staged_hash(handle)==raw.file_hash(p)
    assert p.read_bytes()=="header\r\n\u00b5s,\u00b0C\n".encode("utf8")


@pytest.mark.parametrize("enhanced",[False,True])
@pytest.mark.parametrize("fail_release",[False,True])
def test_retired_log_release_overlaps_export_and_must_complete(origin,monkeypatch,enhanced,fail_release):
    from threading import Event
    j=start(origin,enhanced)
    j.append(frame(0,enhanced))
    board=Frame(91,23,"STOPPED","USER",1,1,b"")
    release=j.stream.close_handles
    export=j.export
    entered,overlap=Event(),Event()
    def delayed_close():
        entered.set()
        release()
        assert overlap.wait(5)
        if fail_release:
            raise OSError("retired handle")
    def checked_export(board):
        assert entered.wait(5)
        assert j.stream is None and not packet_log.active(j.db)
        overlap.set()
        return export(board)
    monkeypatch.setattr(j.stream,"close_handles",delayed_close)
    monkeypatch.setattr(j,"export",checked_export)
    try:
        if fail_release:
            with pytest.raises(OSError,match="retired handle"):
                j.seal(board)
        else:
            assert j.seal(board)["rows"]==1
        assert raw.verify(j.folder)["rows"]==1
    finally:
        j.close()


@pytest.mark.parametrize("enhanced",[False, True])
def test_windows_reserved_archive_is_created_before_start(origin,monkeypatch,enhanced):
    j=start(origin,enhanced)
    try:
        paths=list(j.folder.glob("*.partial"))
        assert len(paths)==4 and all(p.stat().st_size==0 for p in paths)
        j.append(frame(0,enhanced))
        board=Frame(91,23,"STOPPED","USER",1,1,b"",enhanced)
        def unexpected(*a, **kw):
            pytest.fail("archive reopened during final save")
        with monkeypatch.context() as patch:
            patch.setattr(raw,"_ArchiveStage",unexpected)
            assert j.seal(board)["rows"]==1
        assert not any(p.exists() for p in paths)
        assert raw.verify(j.folder)["rows"]==1
        meta=j.folder/"metadata.json"
        meta.write_bytes(meta.read_bytes()+b" ")
        with pytest.raises(ValueError,match="checksum"):
            raw.verify(j.folder)
    finally:
        j.close()


def test_live_resume_skips_reservation_and_cancel_preserves_other_files(origin):
    j=raw.Journal(*origin)
    try:
        j.prepare_stream(reserve_archive=False)
        assert not list(j.folder.glob("*.partial"))
        j.finish_stream()
        j.prepare_stream()
        evidence=j.folder/"user.partial"
        evidence.write_bytes(b"keep")
    finally:
        j.close()
    assert list(j.folder.glob("*.partial"))==[evidence]
    assert evidence.read_bytes()==b"keep"


@pytest.mark.parametrize("enhanced", [False, True])
def test_index_capacity_and_independent_visibility(origin, enhanced):
    j=start(origin, enhanced)
    try:
        path=j.folder/"journal.sqlite3-wal"
        reserved=j.origin["preflight_wal_bytes"]
        assert packet_log.WAL_RESERVE//2 <= reserved <= packet_log.WAL_RESERVE*2
        assert j.stream.index.execute("PRAGMA cache_size").fetchone()[0] != 32
        other=sqlite3.connect(j.folder/"journal.sqlite3")
        try:
            assert not other.execute("SELECT 1 FROM sqlite_master WHERE name='vs_preflight_space'").fetchone()
            for i in range(460):
                j.append(frame(i,enhanced))
                assert other.execute("SELECT max(start) FROM packets").fetchone()==(i,)
            assert path.stat().st_size == reserved
            j.finish_stream()
            assert other.execute("PRAGMA integrity_check").fetchone()==("ok",)
            assert set(j.origin["max_packet_stage_s"])=={"insert","write_through","publish"}
            assert min(j.origin["max_packet_stage_s"].values())>=0
        finally:
            other.close()
    finally:
        j.close()


@pytest.mark.parametrize("enhanced",[False,True])
def test_slow_preflight_allows_sqlite_to_grow_index_safely(origin,monkeypatch,enhanced):
    from types import SimpleNamespace
    ticks=iter([0.,3.])
    with monkeypatch.context() as patch:
        patch.setattr(packet_log,"time",SimpleNamespace(perf_counter=lambda:next(ticks)))
        j=start(origin,enhanced)
    try:
        reserved=j.origin["preflight_wal_bytes"]
        assert packet_log.WAL_RESERVE//2<=reserved<packet_log.WAL_RESERVE*3//4
        assert not j.db.in_transaction and not j.stream.index.in_transaction
        for i in range(925):
            j.append(frame(i,enhanced))
        assert (j.folder/"journal.sqlite3-wal").stat().st_size>reserved
        assert j.db.execute("SELECT COUNT(*) FROM packets").fetchone()==(925,)
        j.finish_stream()
        assert j.db.execute("PRAGMA integrity_check").fetchone()==("ok",)
    finally:
        j.close()
    reopened=raw.Journal(*origin)
    try:
        assert reopened.next==925
        assert list(reopened.packets())==[(i,frame(i,enhanced).payload) for i in range(925)]
    finally:
        reopened.close()


def test_reservation_failure_rolls_back_without_replacing_existing_data(origin):
    j=raw.Journal(*origin)
    try:
        with j.db:
            j.db.execute("CREATE TABLE vs_preflight_space AS SELECT 123 AS value")
        with pytest.raises(sqlite3.OperationalError,match="already exists"):
            j.prepare_stream()
        assert not j.db.in_transaction and j.stream is None
        assert not packet_log.active(j.db)
        assert j.db.execute("SELECT * FROM vs_preflight_space").fetchall()==[(123,)]
        j.prepare_stream(reserve_archive=False)
        assert "preflight_wal_bytes" not in j.origin
        j.append(frame(0))
        j.finish_stream()
    finally:
        j.close()


def test_repeated_storage_load_batches_without_delaying_backlog():
    from types import SimpleNamespace
    from app.recording_limits import PullClock
    cadence = PullClock()
    for i in range(3):
        cadence.begin(i)
        cadence.stored(SimpleNamespace(base=0, tail=9), i+.025, i+.05)
    assert cadence.wait(2.05, 1) == pytest.approx(.11)
    assert cadence.wait(2.05, .015) == pytest.approx(.015)
    assert cadence.report()["batched_polls"] == 2
    cadence.begin(3)
    cadence.stored(SimpleNamespace(base=0, tail=42), 3.06, 3.09)
    assert cadence.wait(3.09, 1) == 0
    for i in range(10):
        start_s = 3.1 + i*.09
        cadence.begin(start_s)
        cadence.stored(SimpleNamespace(base=0, tail=9), start_s+.02, start_s+.021)
    assert cadence.wait(start_s+.021, 1) == pytest.approx(.069)


@pytest.mark.parametrize("enhanced", [False,True])
@pytest.mark.parametrize("change", ["metadata", "rows", "events", "checksum", "substitution"])
def test_publication_must_match_staged_seal(origin, enhanced, change, monkeypatch):
    j=start(origin, enhanced)
    try:
        j.append(frame(0, enhanced))
        publish=raw.publish
        def changed(temp, target):
            publish(temp,target)
            if target.name != "metadata.sha256":
                return
            name={"rows":"raw.csv","events":"events.jsonl","checksum":"metadata.sha256"}.get(change,"metadata.json")
            path=j.folder/name
            path.write_bytes(path.read_bytes()+(b"x" if change=="checksum" else b" "))
            if change=="substitution":
                target.write_text(raw.file_hash(path)+"\n",encoding="ascii")
        monkeypatch.setattr(raw,"publish",changed)
        board=Frame(91,23,"STOPPED","USER",1,1,b"",enhanced)
        with pytest.raises(ValueError,match="seal|checksum"):
            j.seal(board)
        assert list(j.packets())==[(0,frame(0,enhanced).payload)]
    finally:
        j.close()


def test_storage_burst_caps_backoff_and_leaves_room_for_next_write():
    from app.recording_limits import PullClock
    clock=PullClock()
    clock.begin(0)
    clock.stored(frame(0),.03,.24)
    assert clock.wait(.24,10)==0
    clock.begin(.24)
    clock.stored(frame(1),.27,.29)
    delay=clock.wait(.29,10)
    assert 0 <= delay <= .055
    assert delay+.06+.375 < .50


@pytest.mark.skipif(sqlite3.threadsafety != 3, reason="thread-affine SQLite")
def test_retired_index_close_overlaps_export_and_is_joined(origin,monkeypatch):
    import threading
    j=start(origin)
    owner=threading.get_ident()
    entered,release=threading.Event(),threading.Event()
    pool=j._seal_pool
    j.append(frame(0))
    stream=j.stream
    close=stream.close
    export=j.export
    def delayed():
        assert threading.get_ident()!=owner
        assert stream.retired
        entered.set()
        assert release.wait(5)
        close()
        raise OSError("retired index close")
    def checked(board):
        assert threading.get_ident()==owner
        assert entered.wait(5)
        assert j.db.execute("SELECT count(*) FROM packets").fetchone()==(1,)
        release.set()
        return export(board)
    monkeypatch.setattr(stream,"close",delayed)
    monkeypatch.setattr(j,"export",checked)
    try:
        with pytest.raises(OSError,match="retired index close"):
            j.seal(Frame(91,23,"STOPPED","USER",1,1,b""))
        assert raw.verify(j.folder)["rows"]==1
    finally:
        release.set()
        j.close()
    with pytest.raises(RuntimeError):
        pool.submit(lambda:None)


def test_resume_uses_owner_for_thread_affine_index(origin,monkeypatch):
    monkeypatch.setattr(sqlite3,"threadsafety",1)
    j=raw.Journal(*origin)
    try:
        j.prepare_stream(reserve_archive=False)
        assert j._seal_pool is None
        j.append(frame(0))
        # SQLite enforces check_same_thread in this path.
        assert j.seal(Frame(91,23,"STOPPED","USER",1,1,b""))["rows"]==1
    finally:
        j.close()


def frozen(base,tail,enhanced=False):
    payload=b"".join(frame(i,enhanced).payload for i in range(base,min(tail,base+24)))
    return Frame(91,23,"STOPPED","USER",base,tail,payload,enhanced)


@pytest.mark.parametrize("enhanced",[False,True])
def test_manual_stop_backlog_is_durable_before_ack(origin,enhanced):
    j=start(origin,enhanced)
    try:
        j.stopped(frozen(0,55,enhanced),"MANUAL","original")
        for base in (0,24,48):
            j.append(frozen(base,55,enhanced))
            assert packet_log.remaining(j)==[]
        assert j.next==55 and j.stream.tail_rows==55
        assert not j.db.execute("SELECT * FROM events WHERE kind='capture_stop'").fetchall()
        j.finish_stream()
        assert j.db.execute("SELECT created,detail FROM events WHERE kind='capture_stop'").fetchall()==[
            ("original","MANUAL")]
    finally:
        j.close()


@pytest.mark.parametrize("enhanced",[False,True])
def test_stop_time_recovered_even_when_first_frozen_index_commit_fails(origin,enhanced):
    import io
    import json
    j=start(origin,enhanced)
    first=frozen(0,47,enhanced)
    try:
        j.stopped(first,"MANUAL","original")
        def deny(code,action,*_):
            if code==sqlite3.SQLITE_TRANSACTION and action=="COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        j.stream.index.set_authorizer(deny)
        with pytest.raises(sqlite3.DatabaseError):
            j.append(first)
        assert j.next==0
    finally:
        j.close()
    partial=raw.recover_prefix(*origin[:2],"INTERRUPTED")
    assert partial["rows"]==24 and not partial["transfer_complete"]
    events,=(j.folder/"incomplete").glob("*/events.jsonl")
    assert [item for item in map(json.loads,events.read_text().splitlines())
            if item["kind"]=="capture_stop"]==[
                dict(utc="original",kind="capture_stop",detail="MANUAL")]
    for _ in range(2):
        with pytest.raises(ValueError,match="Frozen recording changed"):
            raw.Journal(*origin,resume_board=frozen(0,48,enhanced))
    j=raw.Journal(*origin,resume_board=first)
    try:
        assert j.next==24 and list(j.packets())==[(0,first.payload)]
        stream=io.StringIO()
        j.markers(stream)
        assert [item for item in map(json.loads,stream.getvalue().splitlines())
                if item["kind"]=="capture_stop"]==[
                    dict(utc="original",kind="capture_stop",detail="MANUAL")]
    finally:
        j.close()


@pytest.mark.parametrize("enhanced",[False,True])
def test_frozen_prefix_rejects_changed_tail_and_damaged_stamp(origin,enhanced):
    j=start(origin,enhanced)
    try:
        j.stopped(frozen(0,46,enhanced),"MANUAL","original")
        j.append(frozen(0,46,enhanced))
        with pytest.raises(ValueError,match="Frozen recording length"):
            j.append(frozen(24,45,enhanced))
        assert j.next==24
        path=j.stream.path
    finally:
        j.close()
    with path.open("r+b") as out:
        offset=out.read(packet_log.SIZE).index(b"original")
        out.seek(offset)
        out.write(b"X")
    with pytest.raises(ValueError,match="Damaged acquisition log"):
        raw.Journal(*origin)


def test_manual_stop_across_ring_wrap_uses_separate_full_event(origin,monkeypatch):
    monkeypatch.setattr(packet_log,"SLOTS",2)
    monkeypatch.setattr(packet_log,"RESERVE",2*packet_log.SIZE)
    j=start(origin)
    try:
        j.append(frame(0))
        j.stopped(frozen(1,45),"MANUAL","at")
        assert not j.pending_stop
        assert j.db.execute("SELECT detail FROM events WHERE kind='capture_stop'").fetchall()==[("MANUAL",)]
        j.append(frozen(1,45))
        j.append(frozen(25,45))
        assert j.stream.rotations==1
        j.finish_stream()
    finally:
        j.close()


def test_live_space_check_uses_verified_volume_and_preserves_quotas(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from app import recording_limits as limits
    root=tmp_path.resolve().parents[-1]
    def quota(path):
        return SimpleNamespace(total=100,free=40)
    monkeypatch.setattr(limits.shutil,"disk_usage",quota)
    assert limits._space_path(tmp_path)==root
    def restricted(path):
        return SimpleNamespace(total=100,free=10 if path==tmp_path else 40)
    monkeypatch.setattr(limits.shutil,"disk_usage",restricted)
    assert limits._space_path(tmp_path)==tmp_path
    monkeypatch.setattr(limits.shutil,"disk_usage",quota)
    monkeypatch.setattr(limits.ctypes,"WinDLL",lambda *a,**kw:SimpleNamespace())
    assert limits._space_path(tmp_path)==tmp_path


@pytest.mark.parametrize("kind",["journal_limit","space_reserve","journal_error_5"])
def test_storage_faults_freeze_and_record_specific_cause(origin,monkeypatch,kind):
    from app import recording_limits as limits
    j=raw.Journal(*origin)
    try:
        policy=limits.CaptureLimits(j,limits.validate({}),False)
        def size(folder):
            if kind=="journal_error_5":
                raise OSError(5,"test read failure")
            return limits.JOURNAL_LIMIT if kind=="journal_limit" else 0
        monkeypatch.setattr(limits,"journal_bytes",size)
        monkeypatch.setattr(limits,"_space",lambda *a:False)
        policy.prepare(0)
        assert policy.due(1)=="STORAGE"
        assert policy.storage_stop==kind
    finally:
        j.close()


def test_stream_batches_bound_the_wait_and_drain_backlog():
    from types import SimpleNamespace
    from app.recording_limits import PullClock
    clock = PullClock(streaming=True)
    def store(start, depth, rx, end):
        clock.begin(start)
        clock.stored(SimpleNamespace(base=0, tail=depth), start+rx, start+end)
        assert clock.last==start+end
        return clock.wait(start+end, 1)
    assert store(0, 9, .03, .04) == pytest.approx(.13)
    for i in range(1, 8):
        assert store(i*.17, 17, .04, .055) == pytest.approx(.115)
    assert clock.report()['stream_batches'] == 8
    assert clock.wait(1.245,.02) == pytest.approx(.02)
    assert store(1.36, 24, .06, .08) == 0
    assert store(1.44, 32, .06, .075) == 0
    assert store(1.515, 10, .04, .28) == 0
    assert store(1.795, 12, .025, .03) == pytest.approx(.025)
    assert store(1.85, 8, .35, .36) == 0
    assert clock.report()['max_pull_s'] == pytest.approx(.35)
    # No deadline debt: recent slow reads decay, then full batches return.
    for i in range(35):
        wait=store(2.21+i*.17, 17, .04, .055)
        assert 0 <= wait <= .116
    assert wait == pytest.approx(.115)
    assert not clock.report()['catching_up']


@pytest.mark.parametrize("enhanced",[False,True])
def test_elapsed_start_budget_leaves_full_receipt_and_growing_index(origin,enhanced):
    j=raw.Journal(*origin)
    try:
        j.index_deadline=0.0
        j.prepare_stream()
        j.configure({"configuration_matches":True} if enhanced else None)
        reserved=j.origin['preflight_wal_bytes']
        assert reserved<packet_log.WAL_STEP
        assert j.stream.path.stat().st_size==packet_log.RESERVE
        assert not j.stream.index.in_transaction
        with sqlite3.connect(j.folder/'journal.sqlite3') as observer:
            for i in range(100):
                j.append(frame(i,enhanced))
                assert observer.execute("SELECT max(start) FROM packets").fetchone()==(i,)
        observer.close()
        assert (j.folder/'journal.sqlite3-wal').stat().st_size>reserved
        j.finish_stream()
    finally:
        j.close()
    reopened=raw.Journal(*origin)
    try:
        assert reopened.next==100
        assert [data for _,data in reopened.packets()]==[frame(i,enhanced).payload for i in range(100)]
    finally:
        reopened.close()


def test_pressure_reserve_outlasts_a_short_burst_then_expires():
    from types import SimpleNamespace
    from app.recording_limits import PullClock
    clock=PullClock(streaming=True)
    for i in range(24):
        now=i*.16
        clock.begin(now)
        clock.stored(SimpleNamespace(base=0,tail=12),now+.02,now+(.10 if i==0 else .033))
        if 5<=i<=18:
            assert clock.next_interval<=.105
    assert clock.next_interval==.17
    assert clock.reserve_polls>0


def test_slow_disk_leaves_room_for_a_long_single_barrier():
    from types import SimpleNamespace
    from app.recording_limits import PullClock
    clock=PullClock(streaming=True, setup_s=.075)
    assert clock.report()['short_polls']
    assert not PullClock(setup_s=.5).report()['short_polls']
    for i in range(16):
        start=i*.05
        clock.begin(start)
        clock.stored(SimpleNamespace(base=0,tail=5),start+.014,start+.017)
        assert clock.wait(start+.017,1)==pytest.approx(.033)
    clock.begin(.80)
    clock.stored(SimpleNamespace(base=0,tail=5),.814,1.258)
    assert clock.report()['max_gap_s']<.5
    assert clock.wait(1.258,1)==0
    clock.begin(1.258)
    clock.stored(SimpleNamespace(base=5,tail=12),1.274,1.276)
    assert clock.next_interval==.050
