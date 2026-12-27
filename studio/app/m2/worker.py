"""Isolated CPU process. Receives a frozen copy and writes only to stdout."""
from dataclasses import asdict
import json
import sys
from .capture import Capture
from .registry import compare


def encode(c,mode,profile,refs):
    return json.dumps([asdict(c),mode,profile,[(asdict(r),cp) for r,cp in refs]],allow_nan=False).encode()


def main():
    c,mode,profile,refs=json.loads(sys.stdin.buffer.read())
    answer=compare(Capture(**c),mode,profile,[(Capture(**r),cp) for r,cp in refs])
    sys.stdout.buffer.write(json.dumps(answer,allow_nan=False).encode())


if __name__=='__main__':
    main()
