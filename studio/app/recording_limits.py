"""Host stop policy for RAW1/EVID1. No detection, qualification or serial calls."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import ctypes
import json
import os
import math
import shutil
import time

from engines.v6.raw1 import CAPACITY, BLOCK
from .packet_log import RESERVE, WAL_RESERVE


DEFAULTS = dict(duration_s=300, pre_s=2, post_s=20, stop_after_mark=False)
MAX_SECONDS = 1800
MAX_ROWS = 180000
JOURNAL_LIMIT = 64 * 1024**2


def validate(options):
    if options is None:
        options = {}
    if not isinstance(options, dict) or options.keys()-DEFAULTS.keys():
        raise ValueError('Unknown recording options.')
    plan = {**DEFAULTS, **options}
    if type(plan['stop_after_mark']) is not bool:
        raise ValueError('Choose whether to stop after a manual release mark.')
    for key, minimum in [('duration_s', 1), ('pre_s', 0), ('post_s', .1)]:
        x = plan[key]
        if type(x) not in (int, float) or not minimum <= x <= MAX_SECONDS:
            raise ValueError(f'{key} must be between {minimum} and {MAX_SECONDS} seconds.')
    if plan['pre_s']+plan['post_s'] > plan['duration_s']:
        raise ValueError('Pre-release plus post-release time exceeds the recording limit.')
    return plan


def journal_bytes(folder):
    total=(folder/'journal.sqlite3').stat().st_size
    try:
        total+=(folder/'journal.sqlite3-wal').stat().st_size
    except FileNotFoundError:
        pass
    # Windows returns fixed log lengths with the directory listing. Keep
    # explicit stat calls above for the growing database and WAL. Propagate
    # directory errors instead of treating a failed scan as an empty log.
    with os.scandir(folder) as entries:
        for entry in entries:
            name=os.path.normcase(entry.name)
            if name.startswith("packets-") and name.endswith(".vslog"):
                total+=entry.stat().st_size
    return total


def _space_path(folder):
    """Avoid opening the recording directory again to query free space."""
    if os.name!="nt":
        return folder
    try:
        resolved=folder.resolve(strict=True)
        if len(resolved.drive)!=2 or resolved!=folder.absolute():
            return folder  # UNC, junction, redirected path or symlink
        get_volume=ctypes.WinDLL("kernel32",winmode=0x800).GetVolumePathNameW
        get_volume.argtypes=[ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_uint32]
        get_volume.restype=ctypes.c_int
        buf=ctypes.create_unicode_buffer(32768)
        if not get_volume(str(resolved),buf,len(buf)):
            return folder
        # Never probe the parent disk for a nested mount. Retain the
        # original folder whenever quota or volume identity is uncertain.
        if os.path.normcase(buf.value)!=os.path.normcase(resolved.anchor):
            return folder
        root=resolved.parents[-1]
        if root.stat().st_dev!=resolved.stat().st_dev:
            return folder
        local=shutil.disk_usage(resolved)
        volume=shutil.disk_usage(root)
        if volume.total==local.total and volume.free<=local.free:
            return root
    except (AttributeError,OSError,RuntimeError):
        pass
    return folder


class CaptureScheduling:
    """Scoped multimedia scheduling on Windows for acquisition and final sync."""
    def __init__(self):
        self.handle = self.join = self.raise_priority = None
        self.high = False
        self.timer = None
        self.fine_waits = False
        if os.name != "nt":
            return
        # Windows event waits can round each poll or retry up to a clock
        # tick. Request finer waits only while receiving and sealing. This
        # changes neither the serial deadlines nor the timestamp source.
        try:
            api = ctypes.WinDLL("winmm.dll", winmode=0x800)
            begin, end = api.timeBeginPeriod, api.timeEndPeriod
            for fn in (begin, end):
                fn.argtypes = [ctypes.c_uint]
                fn.restype = ctypes.c_uint
            self.timer = begin, end
        except (OSError, AttributeError):
            pass
        try:
            # Resolve from System32 during preflight, never from a user profile.
            api = ctypes.WinDLL("avrt.dll", winmode=0x800)
            leave = api.AvRevertMmThreadCharacteristics
            leave.argtypes = [ctypes.c_void_p]
            leave.restype = ctypes.c_int
            join = api.AvSetMmThreadCharacteristicsW
            join.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
            join.restype = ctypes.c_void_p
            self.join, self.leave = join, leave
            priority = api.AvSetMmThreadPriority
            priority.argtypes = [ctypes.c_void_p, ctypes.c_int]
            priority.restype = ctypes.c_int
            self.raise_priority = priority
        except (AttributeError, OSError):
            pass  # Service or library unavailable. Normal scheduling still works.

    def start(self):
        if self.timer and not self.fine_waits:
            try:
                self.fine_waits = self.timer[0](1) == 0
            except OSError:
                pass
        if self.join is not None:
            try:
                self.handle = self.join("Capture", ctypes.byref(ctypes.c_uint32()))
            except OSError:
                self.handle = None
        if self.handle and self.raise_priority:
            try:
                self.high = bool(self.raise_priority(self.handle, 1))  # AVRT_PRIORITY_HIGH
            except OSError:
                self.high = False
        return "MMCSS Capture" if self.handle else "standard"

    def finish(self):
        if self.fine_waits:
            try:
                if self.timer[1](1) == 0:
                    self.fine_waits = False
            except OSError:
                pass
        if not self.handle:
            return
        try:
            if self.leave(self.handle):
                self.handle = None
        except OSError:
            pass


class PullClock:
    """Start-to-start deadlines for the 100 Hz ring. Never synthesize missed polls."""
    period = .09
    def __init__(self, *, streaming=False, setup_s=0.):
        # A raw archive has no position or cue loop. Keep the existing 90 ms
        # response for those loops. For an aligned log collect up to ~17/24
        # samples between pulls, always on the board side of the durable ACK.
        self.streaming = streaming
        # A slow reservation is an early indication that a single barrier
        # can consume most of the gap budget. Keep at most 50 ms between
        # pull starts (about five readings at 100 Hz) in that case.
        self.short_polls = streaming and setup_s>=.050
        self.recent_pull = 0.
        self.stream_batches = 0
        self.fast_polls = 0
        self.started=self.last=None
        self.pull_s=self.commit_s=self.longest_gap_s=0.
        self.depth=self.commits=self.delayed=0
        self.last_depth=self.catchup=0
        self.pressure=self.pressure_polls=0
        self.reserve_polls = 0
        self.load_score = self.batched_polls = 0
        self.recent_write = 0.
        self.stream_pressure = 0
        self.next_interval=.050 if self.short_polls else self.period

    def begin(self, now):
        self.started=now

    def stored(self, frame, received, committed):
        self.pull_s=max(self.pull_s,received-self.started)
        self.commit_s=max(self.commit_s,committed-received)
        gap=committed-(self.last if self.last is not None else self.started)
        self.longest_gap_s=max(self.longest_gap_s,gap)
        self.delayed+=int(gap>.5)
        self.last_depth=frame.tail-frame.base
        # A late disk completion is not itself evidence of a serial backlog.
        # When the ring has caught up, allow the board to batch about half
        # a 24-row frame instead of issuing many tiny write-through requests.
        write_time = committed-received
        self.recent_write = max(write_time, .93*self.recent_write)
        if self.streaming:
            self._stream_interval(received, committed, gap)
        else:
            self._guided_interval(write_time, committed, gap)
        self.depth=max(self.depth,self.last_depth)
        self.commits+=1
        self.last=committed

    def _guided_interval(self, write_time, committed, gap):
        self.pressure = 8 if write_time > .045 else max(0,self.pressure-1)
        # Count recurring stalls, rather than slowing the display for one
        # noisy write. A 16-row batch at 100 Hz leaves room in a 24-row
        # frame for scheduling jitter. A cold drive returns to 90 ms.
        self.load_score = min(8, self.load_score + 2) if write_time >= .018 else max(0, self.load_score-1)
        # A large but fully retrieved packet is not a backlog. In particular,
        # do not repeatedly speed up a steady 20-row stream.
        urgent = self.last_depth > BLOCK or committed-self.started >= self.period
        self.catchup = 8 if urgent or gap > .15 else max(0,self.catchup-1)
        if urgent:
            self.next_interval = .055
        elif self.pressure or self.load_score >= 4:
            self.next_interval = .16 if self.load_score >= 4 else .12
            self.pressure_polls += 1
            # Allow for the estimated barrier and a wire/scheduler margin
            # inside the 500 ms budget. Never hold up a missed deadline.
            # During sustained stalls, cap the idle portion as well as the
            # start-to-start interval. A 350 ms barrier must still fit after
            # a 60 ms wire exchange. Keep a margin for clock jitter.
            budget = max(.055, .275-self.recent_write)
            if self.recent_write >= .09:
                budget = min(budget, committed-self.started+.055, .09)
            if budget < self.next_interval:
                self.next_interval = budget
                self.reserve_polls += 1
            if self.next_interval > .12:
                self.batched_polls += 1
        else:
            self.next_interval = .055 if self.catchup else self.period

    def _stream_interval(self, received, committed, gap):
        """Bound both the number of disk barriers and our share of the latency budget."""
        # Charge exchange and publication to a single period. A 170 ms poll
        # on time must not be mistaken for a backlog and trigger tiny writes.
        # A drop, full packet, or long transaction goes straight back to PULL.
        elapsed = committed-self.started
        self.recent_pull = max(received-self.started, .86*self.recent_pull)
        # A blocked sector often precedes a burst of other stalls. Do not
        # switch back to full-length batches after just one fast write.
        if committed-received>=.065 or gap>=.25:
            self.stream_pressure=20
        elif self.stream_pressure:
            self.stream_pressure-=1
        if self.last_depth >= BLOCK or elapsed >= self.period or gap >= .28:
            self.fast_polls = 3
            self.next_interval = 0.
            return
        if self.fast_polls:
            self.fast_polls -= 1
            self.next_interval = .050 if self.short_polls else .055
            return
        # Preserve at least 250 ms for an unmodelled disk stall. Never
        # increase the wait when recent write / response latency rises.
        headroom = .250-self.recent_write-self.recent_pull
        self.next_interval = min(.170, max(.055, headroom))
        cap=.050 if self.short_polls else .105
        if (self.short_polls or self.stream_pressure) and self.next_interval>cap:
            self.next_interval=cap
            self.reserve_polls+=1
        self.stream_batches += int(self.next_interval > self.period)

    def reply_timeout(self):
        """Shorten only the first data probe on an established fast link."""
        # Allow at least twice the observed response time, including wire
        # time. One late reply restores the conservative budget for the run.
        return .27 if self.commits >= 8 and self.pull_s <= .13 else .36

    def wait(self, now, remaining):
        if self.started is None:
            return 0.
        # Leave headroom after a high-latency commit. The serial exchange and
        # durability barrier must both finish before the next ACK.
        return max(0.,min(self.started+self.next_interval-now,remaining))

    def report(self):
        return dict(catching_up=self.next_interval<self.period,pressure_polls=self.pressure_polls,
                    stream_batches=self.stream_batches,streaming=self.streaming,short_polls=self.short_polls,
                    reserve_polls=self.reserve_polls, batched_polls=self.batched_polls,
                    commits=self.commits,peak_snapshot_rows=self.depth,last_snapshot_rows=self.last_depth,
                    max_gap_s=self.longest_gap_s,max_pull_s=self.pull_s,
                    max_write_s=self.commit_s,gaps_over_500ms=self.delayed)


def _space(folder, rows):
    # Allow for CSV, events, journal, pending ring drain and working space.
    # Keep headroom for another WAL window if a reader pins a checkpoint.
    extra = WAL_RESERVE if os.name == "nt" else 0
    reserve = RESERVE + extra + 16*1024**2 + (rows + CAPACITY)*1024
    return shutil.disk_usage(folder).free >= reserve


def preflight(profile, options):
    plan = validate(options)
    if not _space(profile, math.ceil(plan['duration_s']*100)):
        raise ValueError('Insufficient free space for this recording. Free space or shorten the duration.')
    return plan


class CaptureLimits:
    def __init__(self, journal, options, resume):
        self.folder = journal.folder
        self.reason = None
        self.marked = None
        self.check_at = 0.
        self.executor = None
        self.pending = None
        self.storage_ok = True
        self.space_path = self.folder
        self.probe_stage = "idle"
        self.storage_fault = None
        self.storage_stop = None
        self.schedule = CaptureScheduling()
        row = journal.db.execute("SELECT detail FROM events WHERE kind='capture_plan' "
                                 "ORDER BY rowid DESC LIMIT 1").fetchone() if resume else None
        if row:
            saved = json.loads(row[0])
            plan = validate(saved['plan'])
            extra = journal.db.execute("SELECT detail FROM events WHERE kind='adaptive_extension' "
                                       "ORDER BY rowid DESC LIMIT 1").fetchone()
            if extra:
                seconds = json.loads(extra[0])['seconds']
                if plan['post_s'] == 20 and 20 < seconds <= 60:
                    plan = validate(dict(plan,post_s=seconds))
            # Pre-START setup can take longer than the entire hold on a busy PC.
            # A missing receipt (legacy journal or disconnect) stays conservative.
            confirmed = journal.db.execute("SELECT detail FROM events WHERE kind='capture_started' "
                                           "ORDER BY rowid LIMIT 1").fetchone()
            self.epoch = float(confirmed[0]) if confirmed else saved['epoch']
            if confirmed:
                journal.origin['confirmed_epoch'] = self.epoch
            self.started = time.monotonic() - max(0., time.time()-self.epoch)
            stop = journal.db.execute("SELECT detail FROM events WHERE kind='capture_stop' LIMIT 1").fetchone()
            self.reason = stop[0] if stop else None
            for kind,at,detail in journal.db.execute("SELECT kind,created,detail FROM events "
                                                     "WHERE kind IN ('operator','observed_return','observed_motion') ORDER BY rowid"):
                if kind in ('observed_return','observed_motion') or json.loads(detail).get('label') == 'RELEASE':
                    self.marked = max(0., datetime.fromisoformat(at).timestamp()-self.epoch)
                    break
        else:
            plan = validate(None) if resume else options
            self.epoch = time.time()
            self.started = time.monotonic()
            saved = dict(plan=plan, epoch=self.epoch, origin='reattach' if resume else 'start',
                         max_rows=MAX_ROWS, journal_limit_bytes=JOURNAL_LIMIT)
            journal.event('capture_plan', json.dumps(saved))
        self.plan = plan
        journal.origin['capture_plan'] = saved

    def confirmed(self, journal):
        """Only called on a new, acknowledged START. Resume never renews a budget."""
        self.epoch = time.time()
        self.started = time.monotonic()
        journal.origin['confirmed_epoch'] = self.epoch

    def release(self, at):
        if self.marked is None:
            self.marked = max(0., at-self.started)

    def progress(self):
        elapsed = max(0., time.monotonic()-self.started)
        post = self.plan['stop_after_mark'] and self.marked is not None
        deadline = self.plan['duration_s']
        if post:
            deadline = min(deadline, self.marked+self.plan['post_s'])
        return dict(plan=self.plan, elapsed_s=round(elapsed, 3), post_active=post,
                    remaining_s=max(0., deadline-elapsed))

    def _storage_available(self,produced):
        try:
            self.probe_stage="journal"
            if journal_bytes(self.folder)>=JOURNAL_LIMIT:
                self.storage_fault="journal_limit"
                return False
            self.probe_stage="free_space"
            if not _space(self.space_path,produced):
                self.storage_fault="space_reserve"
                return False
            self.probe_stage="complete"
            return True
        except OSError as error:
            code=getattr(error,"winerror",None) or error.errno
            self.storage_fault=f"{self.probe_stage}_error_{code}"
            return False

    def prepare(self,produced):
        # Probe the actual journal before START. Subsequent directory and free
        # space queries never run on the serial owner or touch the connection.
        self.storage_ok=self._storage_available(produced)
        if self.storage_ok:
            self.space_path=_space_path(self.folder)
        self.check_at=.5

    def close(self):
        if self.executor is not None:
            self.executor.shutdown(wait=False,cancel_futures=True)
            self.executor=None

    def due(self, produced):
        if self.reason:
            return self.reason
        elapsed = time.monotonic()-self.started
        if elapsed >= self.plan['duration_s']:
            return 'DURATION'
        if (self.plan['stop_after_mark'] and self.marked is not None
                and elapsed >= self.marked+self.plan['post_s']):
            return 'POST_MARK'
        if produced >= MAX_ROWS:
            return 'ROW_LIMIT'
        if not self.storage_ok:
            self.storage_stop=self.storage_fault or "preflight_failed"
            return 'STORAGE'
        if self.pending is not None:
            if self.pending.done():
                self.storage_ok=self.pending.result()
                self.pending=None
                if not self.storage_ok:
                    self.storage_stop=self.storage_fault or "probe_failed"
                    return 'STORAGE'
            elif elapsed>=self.check_at:
                # A stuck filesystem must not lead to unlimited capture or
                # a growing queue of probes. Freeze the board and drain it.
                self.storage_stop=f"timeout_{self.probe_stage}"
                return 'STORAGE'
        if self.pending is None and elapsed>=self.check_at:
            if self.executor is None:
                self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="VS5-storage")
            self.probe_stage="queued"
            self.pending=self.executor.submit(self._storage_available,produced)
            self.check_at=elapsed+1
        return None
