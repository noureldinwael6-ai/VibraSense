"""Build or check the M8.2D offline operator packet without opening the application."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[2]
PACKET = ROOT/'evidence/m8/2d/handoff/VibraSense-M8.2D-bench.zip'
MANIFEST = 'evidence/m8/1d/firmware/manifest.json'
IMAGE = 'build/VibraSense7.ino.bin'
SKETCH = 'studio/firmware/VibraSense7/'
GUIDES = ('M8_COMMISSIONING.txt', 'M8_WORKFLOW.md', 'M8_REFERENCES.md', 'M8_RELEASE.md',
          'M8_SENSOR.md', 'M8_1_BENCH.md', 'HARDWARE_CHECKLIST.md', 'M3_CALIBRATION.md', 'RAW1.md')
# Only published guides, matching sketch sources and fixed software receipts.
# Do not walk a runtime profile or copy a directory of operator recordings.
FILES = (MANIFEST, 'evidence/m8/1c/thresholds.json', 'evidence/m8/1b/board-build.log',
         'evidence/m8/1b/budget.json', 'evidence/m8/2d/preflight/windows.log',
         'evidence/m8/2d/preflight/pytest.log', 'evidence/m8/2d/attempt/pytest.log',
         *('studio/docs/'+name for name in GUIDES),
         *(SKETCH+name for name in ('VibraSense7.ino', 'probe.h', 'raw1.h', 'serial_tx.h')))


def contents(root):
    files = {'START HERE.txt': (root/'studio/docs/M8_HANDOFF.txt').read_bytes()}
    files.update((name, (root/name).read_bytes()) for name in FILES)
    build = json.loads(files[MANIFEST])
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    if {k.removeprefix(SKETCH): v for k, v in hashes.items() if k.startswith(SKETCH)} != build['source_sha256']:
        raise ValueError('Sketch differs from the paired M8.1D build.')
    digest = build['artifacts'][IMAGE]['sha256']
    if ('Application image SHA256 '+digest) not in files['evidence/m8/2d/preflight/windows.log'].decode().splitlines():
        raise ValueError('Firmware image does not match the offline preflight receipt.')
    files['SHA256SUMS.txt'] = ''.join(f'{v}  {k}\n' for k, v in hashes.items()).encode()
    return files


def verify(path, expected):
    with ZipFile(path) as archive:
        if archive.namelist() != list(expected):
            raise ValueError('Unexpected, missing or duplicate packet entries.')
        for entry in archive.infolist():
            data = expected[entry.filename]
            if entry.file_size != len(data) or archive.read(entry) != data:
                raise ValueError('Packet differs from source: '+entry.filename)


def build_packet(path, files):
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, 'x') as archive:
        for name, data in files.items():
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, metavar='NEW_ZIP', help='Create a new packet, never overwrite.')
    args = parser.parse_args()
    packet = args.build or PACKET
    expected = contents(ROOT)
    if args.build:
        build_packet(packet, expected)
    verify(packet, expected)
    print('PASS', len(expected), 'entries matched. Sketch and local preflight receipt agree with manifest.')
    print('ZIP SHA256', hashlib.sha256(packet.read_bytes()).hexdigest())
    print('Physical commissioning pending.')
