"""Reproducible load run with the original paced port fixture and unchanged gates.
Run with the project venv. The output must be a new directory. No device enumeration.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time

import pytest


def compute(stop):
    block=b'C'*(1024*1024)
    count=0
    while not stop.is_set():
        hashlib.sha256(block).digest()
        count+=1
    return count


def write_load(path,stop):
    # Sync a bounded unrelated scratch file on the acquisition volume.
    data=os.urandom(1024*1024)
    count=0
    with path.open("xb") as out:
        while not stop.is_set():
            out.seek(0)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            count+=1
            stop.wait(.12)
    return count


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--reverse",action="store_true")
    parser.add_argument("--extract",type=Path,help="Extract and verify this ZIP during each capture")
    parser.add_argument("--copies",type=int,choices=(1,2),default=1,
                        help="Number of simultaneous extractions per capture")
    args=parser.parse_args()
    if args.copies>1 and not args.extract:
        parser.error("--copies requires --extract")
    dest=args.output.resolve()
    dest.mkdir(parents=True,exist_ok=False)
    os.environ["VIBRASENSE_M8_TRANSPORT_DIR"]=str(dest)
    os.environ["VIBRASENSE_OFFLINE"]="1"
    test=Path(__file__).with_name("test_m8_performance.py")
    formats=["EVID1","RAW1"] if args.reverse else ["RAW1","EVID1"]
    tests=[str(test)+"::test_paced_transport_baseline["+k+"]" for k in formats]
    # A fresh profile and pytest root, both under the Windows temporary folder.
    with tempfile.TemporaryDirectory(prefix="studio-io-",ignore_cleanup_errors=True) as tmp:
        home=Path(tmp)
        if os.name=="nt" and home.drive.lower()!="c:":
            raise ValueError("Set TEMP to the local C drive for this regression.")
        os.environ["VIBRASENSE_DATA_DIR"]=str(home/"disposable")
        plugins=[]
        if args.extract:
            from extract_load import Extraction
            plugins.append(Extraction(args.extract.resolve(strict=True),home,args.copies))
        stop=threading.Event()
        with ThreadPoolExecutor(3) as pool:
            cpu=[pool.submit(compute,stop) for _ in range(2)]
            io=pool.submit(write_load,home/"load.bin",stop)
            start=time.monotonic()
            try:
                code=pytest.main(["-p","no:cacheprovider","--disable-warnings","-q","--tb=short",
                                  "--basetemp",str(home/"pytest"),*tests],plugins=plugins)
            finally:
                stop.set()
                elapsed=time.monotonic()-start
        load=dict(drive=home.drive,seconds=elapsed,sha256_MiB=[task.result() for task in cpu],
                  fsynced_MiB=io.result(),order=formats)
        if plugins:
            load["extractions"]=plugins[0].runs
        print(load)
        assert min(load['sha256_MiB'])>0 and load["fsynced_MiB"]>0
        (dest/"load.json").write_text(json.dumps(load,indent=2),encoding="utf-8")
        if plugins:
            assert set(load["extractions"])==set(formats)
            for runs in load["extractions"].values():
                assert len(runs)==args.copies
                for run in runs:
                    assert run["files"]>0 and run["overlap_s"]>0 and run["bytes_during_production"]>0
        return code


if __name__=="__main__":
    raise SystemExit(main())
