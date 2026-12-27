"""M8.1D Windows host baseline. No serial devices or physical measurements."""
import csv
import hashlib
import platform
import statistics
import struct
import threading
import time

from app import raw_recording
from engines.v6 import raw1


# Fixed before measurement. The producer outlives one whole board buffer.
# 95 rows/s allows ~1.89 s beyond the 36 s run for drain, seal and CLOSE.
# Two seconds of production is 200 rows, or 6.25% of the 3200-row capacity.
TARGETS = dict(rows=3600, hz=100, baud=115200, drop_after_rows=1200,
               min_sealed_rows_s=95, max_unacknowledged=200, max_recovery_s=2,
               max_commit_gap_s=1.5, max_other_commit_gap_s=0.5,
               max_missing_or_changed=0, max_tick_gaps=0)
clock = time.perf_counter


class PacedPort:
    """Drive the existing byte-level fixtures from an independent producer.

    Only the producer advances sample time. An ACK and one board snapshot are
    atomic with respect to production. Neither wire delay nor disk I/O holds
    the board lock. The rows list is a test oracle, with a bounded live suffix.
    """
    def __init__(self, board, enhanced):
        self.board = board
        self.layout = 'EVID1' if enhanced else 'RAW1'
        self.pull = 'EVID1' if enhanced else 'PULL'
        self.codec = raw1.EVIDENCE if enhanced else raw1.SAMPLE
        board.batch = []  # Disable EvidencePort's one-shot batch.
        board.auto = 0
        self.lock = threading.Lock()
        self.started = threading.Event()
        self.cancel = threading.Event()
        self.created = []
        self.commits = []
        self.tx = self.rx = self.peak = self.committed = 0
        self.start = self.drop = self.retry = self.recovered = None
        self.read_due = 0.

    def produce(self):
        if not self.started.wait(5):
            raise TimeoutError('No simulated START')
        self.producer_thread = threading.get_ident()
        for i in range(TARGETS['rows']):
            due = self.start + (i+1)/TARGETS['hz']
            if self.cancel.wait(max(0., due-clock())):
                return
            tick = (0xffff0000 + (i+1)*10000) & raw1.UINT32
            row = (tick, i-1800, 14000-i, (i*37)%9001-4500, 1, 1)
            with self.lock:
                if self.board.mode != 'LIVE':
                    raise AssertionError(f'Production ended early at row {i}')
                self.board.rows.append(row + ((6,) if self.codec is raw1.EVIDENCE else ()))
                self.created.append(clock())
                depth = len(self.board.rows) - self.board.first
                self.peak = max(self.peak, depth)
                if depth == raw1.CAPACITY:
                    self.board.mode, self.board.why = 'STOPPED', 'FULL'

    def observe_commit(self, journal):
        # Observe the actual durable packet receipt and SQLite publication.
        self.committed = journal.next
        self.commits.append((clock(), journal.next))

    def write(self, data):
        self.board.threads.add(threading.get_ident())
        fields = data.decode('ascii').split('|')
        verb = fields[3] if fields[2] == 'RAW1' else None
        if self.start is None and verb != 'START':
            return self.board.write(data)  # Exclude identification and preflight.
        if verb == 'START':
            assert self.start is None
            self.start = clock()
        self.tx += len(data)
        time.sleep(len(data)*10/TARGETS['baud'])  # 8N1 model
        with self.lock:
            if verb in (self.pull, 'CLOSE'):
                assert int(fields[6]) == self.committed, 'ACK differs from committed prefix'
            written = self.board.write(data)
            if verb == 'START':
                self.started.set()
            if verb == self.pull:
                produced = len(self.board.rows)
                if self.drop is None and produced >= TARGETS['drop_after_rows']:
                    # The board accepted the ACK but the entire reply was lost.
                    self.drop = clock()
                    self.drop_rows = produced
                    self.drop_ack = self.board.first
                    self.dropped_bytes = len(self.board.buffer)
                    self.board.buffer.clear()
                elif self.drop is not None and self.retry is None:
                    assert self.board.first == self.drop_ack
                    self.retry = clock()
                    self.during_timeout = produced-self.drop_rows
                elif self.retry is not None and self.recovered is None:
                    if self.board.first > self.drop_ack and produced-self.board.first <= raw1.BLOCK:
                        self.recovered = clock()
        self.read_due = clock()
        return written

    @property
    def in_waiting(self):
        return self.board.in_waiting

    def read(self, n):
        self.board.threads.add(threading.get_ident())
        chunk = self.board.read(n)
        if self.start is not None:
            if not chunk:
                time.sleep(.01)  # Let Link's real timeout and retry policy run.
            else:
                self.read_due += len(chunk)*10/TARGETS['baud']
                time.sleep(max(0., self.read_due-clock()))
                self.rx += len(chunk)
        return chunk

    def close(self):
        self.board.close()


def check_rows(port, folder):
    """Compare the sealed CSV with the producer, including signed wire fields."""
    keys = ('micros_u32','wire_bx','wire_by','wire_bz','wire_status','fresh_valid')
    produced, saved = hashlib.sha256(), hashlib.sha256()
    changed = count = 0
    for row in port.board.rows:
        produced.update(port.codec.pack(*row))
    with (folder/'raw.csv').open(newline='', encoding='utf8') as stream:
        for i, item in enumerate(csv.DictReader(stream)):
            row = tuple(int(item[key]) for key in keys)
            axis = bytes.fromhex(item['axis_bytes_le'])
            if port.layout == 'EVID1':
                row += (len(axis),)
            saved.update(port.codec.pack(*row))
            count += 1
            if (int(item['index']) != i or i >= len(port.board.rows) or row != port.board.rows[i]
                    or axis != struct.pack('<hhh', *row[1:4])):
                changed += 1
    return dict(csv_rows=count, produced_sha256=produced.hexdigest(), decoded_sha256=saved.hexdigest(),
                missing_or_changed=changed+max(0,len(port.board.rows)-count))


def report(port, state, end):
    board = port.board
    folder = raw_recording.directory(31, 1)
    meta = raw_recording.verify(folder)
    assert port.drop and port.retry and port.recovered, 'No complete timeout/recovery cycle'
    duration = end-port.start
    times = [port.start] + [t for t,_ in port.commits]
    gaps = [(b-a, a <= port.drop < b) for a,b in zip(times,times[1:])]
    intervals = [(b-a)*1000 for a,b in zip(port.created,port.created[1:])]
    elapsed = dict(start_to_seal_and_close_s=duration, sealed_rows_s=meta['rows']/duration,
                   payload_B_s=meta['rows']*port.codec.size/duration,
                   request_bytes=port.tx, received_bytes=port.rx, received_B_s=port.rx/duration,
                   last_commit_s=times[-1]-port.start, commits=len(port.commits),
                   max_commit_gap_s=max(d for d,_ in gaps),
                   max_other_commit_gap_s=max(d for d,fault in gaps if not fault),
                   producer_elapsed_s=port.created[-1]-port.start,
                   producer_interval_sd_ms=statistics.pstdev(intervals),
                   producer_max_interval_ms=max(intervals))
    fault = dict(dropped_reply_bytes=port.dropped_bytes, drop_s=port.drop-port.start, rows_at_drop=port.drop_rows,
                 ack_at_drop=port.drop_ack, rows_produced_before_retry=port.during_timeout,
                 retry_s=port.retry-port.drop, recovery_s=port.recovered-port.drop,
                 retries=state['raw']['retries'])
    integrity = check_rows(port,folder)
    integrity.update(produced=len(board.rows), acknowledged=board.first, sealed_sha256=meta['sha256'],
                     transfer_complete=meta['transfer_complete'], end_reason=meta['end_reason'],
                     tick_gaps=meta['timing_flags'], wraps=meta['wraps'])
    gates = dict(
        complete=board.mode=='SAVED' and board.starts==1 and state['phase']=='connected'
                 and meta['layout']==port.layout and meta['session_complete'] and meta['transfer_complete']
                 and meta['rows']==len(board.rows)==board.first==port.committed==TARGETS['rows'],
        exact=integrity['missing_or_changed']<=TARGETS['max_missing_or_changed']
              and integrity['produced_sha256']==integrity['decoded_sha256'],
        ticks=meta['timing_flags']<=TARGETS['max_tick_gaps'] and meta['wraps']==1,
        separate_owner=len(board.threads)==1 and port.producer_thread not in board.threads,
        rate=elapsed['sealed_rows_s']>=TARGETS['min_sealed_rows_s'],
        backlog=port.peak<=TARGETS['max_unacknowledged'],
        retry=fault['retries']==1 and port.during_timeout>raw1.BLOCK,
        recovery=fault['recovery_s']<=TARGETS['max_recovery_s'],
        gaps=elapsed['max_commit_gap_s']<=TARGETS['max_commit_gap_s']
             and elapsed['max_other_commit_gap_s']<=TARGETS['max_other_commit_gap_s'])
    return dict(layout=port.layout, platform=platform.system(), python=platform.python_version(),
                source='Synthetic paced port, modeled 8N1 delays, no physical serial device',
                targets=TARGETS, measured_host=elapsed, interruption=fault,
                peak_unacknowledged=port.peak, capacity=raw1.CAPACITY, integrity=integrity,
                packet_storage=meta.get('packet_storage'),host_timing=meta.get('host_timing'),
                capture_scheduling=meta.get('capture_scheduling'),
                terminal_full_rows=meta.get('terminal_full_rows'),
                capture_priority_high=meta.get('capture_priority_high'),
                synthetic_tick_timing=meta['sampling_timing'], passed=gates)
