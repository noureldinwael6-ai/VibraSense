"""Offline checks for a paired Arduino and desktop build. Never opens a port."""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
SKETCH = ROOT/'studio/firmware/VibraSense7'
NAME = 'VibraSense7.ino'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inspect(work):
    build = work/'build'
    sketch = build/'sketch'
    options = json.loads((build/'build.options.json').read_text(encoding='utf8'))
    require(options['fqbn']=='esp32:esp32:esp32' and Path(options['sketchLocation'])==SKETCH,
            'Wrong Arduino target or sketch')
    before = json.loads((work/'sources.before.json').read_text(encoding='utf-8-sig'))
    original = {Path(row['Path']).name:row['Hash'].lower() for row in before}
    sources = {p.name:sha(p) for p in SKETCH.iterdir() if p.is_file()}
    require(original==sources, 'Firmware changed during or after compilation')
    deps = (work/'desktop.d').read_text(encoding='utf8').splitlines()[1:]
    desktop = {(ROOT/token).resolve() for line in deps for token in line.split() if token!='\\'}
    arduino = (sketch/(NAME+'.cpp.d')).read_text(encoding='utf8').replace('\\ ', ' ').replace('\\','/')
    for name in sources:
        require(SKETCH/name in desktop, 'Desktop dependency missing: '+name)
        target = name+'.cpp' if name==NAME else name
        require((sketch/target).as_posix() in arduino, 'Arduino dependency missing: '+target)
        # Arduino adds the initial #line directive and a trailing sketch newline
        # before the prototype generation pass. Check the merged input verbatim.
        copy = sketch/(target+'.merged' if name==NAME else target)
        directive, _, body = copy.read_bytes().partition(b'\n')
        source = (SKETCH/name).read_bytes()
        require(directive.startswith(b'#line 1 ') and
                (body==source or (name==NAME and body==source+b'\n')), 'Input differs: '+name)

    elf = build/(NAME+'.elf')
    header = elf.read_bytes()[:20]
    require(header[:6]==b'\x7fELF\x01\x01' and header[16:20]==b'\x02\x00\x5e\x00',
            'Expected a linked, little-endian Xtensa ELF32 executable')
    app = (build/(NAME+'.bin')).read_bytes()
    require(hashlib.sha256(app[:-32]).digest()==app[-32:], 'Invalid application image digest')
    require(bytes.fromhex(sha(elf)) in app, 'Application does not contain the linked ELF hash')
    info = (work/'image-info.log').read_text(encoding='utf-8-sig')
    require('ELF file SHA256: '+sha(elf) in info and app[-32:].hex()+' (valid)' in info
            and re.search(r'Checksum: 0x[0-9a-f]+ \(valid\)',info), 'Image inspection mismatch')
    merged = (build/(NAME+'.merged.bin')).read_bytes()
    entries = (build/'flash_args').read_text().splitlines()[1:]
    parts = {name:int(offset,16) for offset,name in map(str.split,entries)}
    require(set(parts)=={NAME+'.bootloader.bin',NAME+'.partitions.bin','boot_app0.bin',NAME+'.bin'},
            'Unexpected image components')
    for name,offset in parts.items():
        data = (build/name).read_bytes()
        require(data and merged[offset:offset+len(data)]==data, 'Merged image mismatch: '+name)
    outputs = [elf,build/(NAME+'.merged.bin'),build/'flash_args',build/'partitions.csv',
               *(build/name for name in parts),work/'raw-firmware.exe']
    desktop.add(ROOT/'tools/m8/check_raw_firmware.py')
    return dict(fqbn=options['fqbn'], source_sha256=sources,
                desktop_input_sha256={p.relative_to(ROOT).as_posix():sha(p) for p in sorted(desktop)},
                merged_offsets=parts, artifacts={p.relative_to(work).as_posix():
                    dict(bytes=p.stat().st_size,sha256=sha(p)) for p in outputs})


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work',type=Path,default=ROOT/'.work/m81d-firmware')
    parser.add_argument('--check',type=Path,help='Compare with an existing local build manifest')
    args=parser.parse_args()
    result=inspect(args.work.resolve())
    if args.check:
        require(result==json.loads(args.check.read_text(encoding='utf-8-sig')), 'Build manifest mismatch')
        print('PASS matching Arduino and desktop sources, linked ELF, image checksums, merged components and manifest')
    else:
        print(json.dumps(result,indent=2,sort_keys=True))
