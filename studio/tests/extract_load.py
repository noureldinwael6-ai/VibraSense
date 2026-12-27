"""Optional extra workload for transport_load.py. Never opens a real serial port."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import tempfile
import time
import zipfile

import pytest


def unpack(archive, home, port):
    if not port.started.wait(12):
        raise TimeoutError("Synthetic START did not arrive")
    began = time.perf_counter()
    total = count = 0
    progress = []
    # No paths from the ZIP are used on disk. Read back the actual files.
    with tempfile.TemporaryDirectory(dir=home) as folder, zipfile.ZipFile(archive) as z:
        for i, member in enumerate(z.infolist()):
            if member.is_dir():
                continue
            file = Path(folder) / f"member-{i}"
            digest = hashlib.sha256()
            with z.open(member) as src, file.open("xb") as out:
                while chunk := src.read(1024*1024):
                    out.write(chunk)
                    digest.update(chunk)
                    total += len(chunk)
                    progress.append((time.perf_counter(), total))
            with file.open("rb") as check:
                assert hashlib.file_digest(check,"sha256").digest() == digest.digest()
            count += 1
        finished = time.perf_counter()
    return began, finished, count, total, progress


class Extraction:
    def __init__(self, archive, home, copies):
        self.archive = archive
        self.home = home
        self.copies = copies
        self.runs = {}

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        from paced_transport import PacedPort
        from app import packet_log
        original = PacedPort.produce
        jobs = []
        timings = {}
        with ThreadPoolExecutor(self.copies) as pool, pytest.MonkeyPatch.context() as patch:
            def start(port):
                for _ in range(self.copies):
                    jobs.append((port, pool.submit(unpack, self.archive, self.home, port)))
                return original(port)

            def trace(cls):
                put = cls.put
                def measured(obj, *args):
                    before = time.perf_counter()
                    try:
                        return put(obj, *args)
                    finally:
                        timings.setdefault(cls.__name__, []).append((before, time.perf_counter()))
                patch.setattr(cls, "put", measured)

            patch.setattr(PacedPort, "produce", start)
            trace(packet_log.AlignedFile)
            trace(packet_log.Stream)
            yield
            for port, job in jobs:
                began, finished, count, total, progress = job.result()
                if not port.created:
                    continue
                end = port.created[-1]
                peak = {name: max((b-a for a,b in calls if a >= port.start), default=0)
                        for name,calls in timings.items()}
                writes = [(a,b) for a,b in timings.get("AlignedFile",[]) if a >= port.start]
                commits = timings.get("Stream",[])
                extra = [d-c-(b-a) for (a,b),(c,d) in zip(writes, commits) if c <= a <= b <= d]
                runs = self.runs.setdefault(port.layout, [])
                runs.append(dict(
                    files=count, bytes=total, seconds=finished-began,
                    overlap_s=max(0, min(end,finished)-began),
                    bytes_during_production=max((n for t,n in progress if t<=end),default=0),
                    peak_call_s=peak, max_non_sector_s=max(extra,default=None)))
