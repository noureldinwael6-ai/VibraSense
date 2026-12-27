"""Stage existing bank members and dependency notices beside a Windows build."""
import argparse
import hashlib
from importlib import metadata
import json
from pathlib import Path
import shutil
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[2]
ORIGINS=json.loads((ROOT/'studio/engines/mathlab/origins.json').read_bytes())


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def banks(source,dest):
    dest.mkdir(parents=True,exist_ok=True)
    records=[]
    for name,info in ORIGINS.items():
        if name not in ('data/wave_bank.npz','current/inverse_ensemble.npz'):
            continue
        p=source/info['archive']
        out=dest/info['archive']
        with zipfile.ZipFile(p) as z:
            if z.getinfo(info['member']).file_size>90_000_000:
                raise ValueError('Unexpected bank size')
            data=z.read(info['member'])
        if hashlib.sha256(data).hexdigest()!=info['sha256']:
            raise ValueError('Incompatible bank member '+name)
        if not out.exists():
            with zipfile.ZipFile(out,'x') as target:
                target.writestr(zipfile.ZipInfo(info['member']),data)
        with zipfile.ZipFile(out) as check:
            if check.namelist()!=[info['member']] or check.read(info['member'])!=data:
                raise ValueError('Refusing to replace a different bank pack')
        original=digest(p)
        supplied=source/'import-manifest.json'
        if supplied.is_file():
            for item in json.loads(supplied.read_bytes())['members']:
                if item['runtime_pack_sha256']==original and item['sha256']==info['sha256']:
                    original=item['original_archive_sha256']
                    break
        records.append(dict(**info,bytes=len(data),original_archive_sha256=original,
                            runtime_pack_sha256=digest(out),origin='archived synthetic model'))
        print('PASS',name,len(data),'bytes',info['sha256'])
    if len(records)!=2:
        raise ValueError('Both model banks required')
    manifest=dest/'import-manifest.json'
    manifest.write_text(json.dumps(dict(
        instructions='Use the two original archive names in VIBRASENSE_RESEARCH_DIR to override these compact packs. Only the named NPZ members are needed. Verify their SHA-256 before use.',
        members=records),indent=2)+'\n',encoding='utf8')


def notices(dest):
    dest.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(Path(sys.base_prefix)/'LICENSE.txt',dest/'Python.txt')
    shutil.copyfile(ROOT/'tools/m7/pyserial-LICENSE.txt',dest/'pyserial.txt')
    dependencies=[]
    for line in (ROOT/'tools/m7/windows.lock').read_text().splitlines():
        name,version=line.split()[0].split('==')
        d=metadata.distribution(name)
        if d.version!=version:
            raise ValueError('Wrong build version '+name)
        seen=set()
        for f in sorted(d.files):
            if not f.name.upper().startswith(('LICENSE','LICENCE','COPYING','NOTICE','THIRD_PARTY')):
                continue
            p=d.locate_file(f)
            if not p.is_file() or p.suffix in ('.py','.pyc'):
                continue
            h=digest(p)
            if h in seen:
                continue
            seen.add(h)
            shutil.copyfile(p,dest/f'{name}-{len(seen)}.txt')
        if not seen and name!='pyserial':
            raise ValueError('Missing notice '+name)
        dependencies.append(f'{name} {version} · '+(d.metadata.get('Home-page') or d.metadata.get('Project-URL') or 'Python package index'))
    (dest/'INDEX.txt').write_text('Windows build and test dependencies including redistribution notices\n'
        'Python '+sys.version+'\n'+'\n'.join(dependencies)+'\n',encoding='utf8')
    print('PASS notices for Python and',len(dependencies),'pinned packages')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination',type=Path)
    parser.add_argument('--research',type=Path,default=ROOT.parent/'Data and sheets')
    args=parser.parse_args()
    banks(args.research,args.destination/'research')
    notices(args.destination/'licenses')
