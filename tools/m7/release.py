"""Index a staged Windows release, package verified bytes and check extraction."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

ROOT=Path(__file__).resolve().parents[2]
NAME='Codex last version'
INDEX='evidence/m7/manifest.json'


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def record(name):
    p=ROOT/name
    kind='source'
    integration='Studio'
    origin='workspace'
    if name.startswith('Windows/'):
        kind='portable'
        integration='Windows x64'
        origin='PyInstaller, tools/m7/windows.lock'
        if '/research/' in name:
            kind='scientific asset'
            origin='Windows/research/import-manifest.json'
        elif '/licenses/' in name:
            kind='notice'
    elif name.startswith('evidence/'):
        kind='validation'
        origin=name.split('/')[1]
    elif name.startswith('tools/') or '/tests/' in name:
        kind='verification or maintenance'
    elif name.endswith('.md'):
        kind='documentation'
    elif name.endswith(('.csv','.npz','.sqlite','.sqlite3','.zip')):
        kind='scientific asset'
        origin='see FILE_INDEX.md and originating milestone'
    if p.is_symlink() or not p.is_file() or p.resolve()!=ROOT/name or set(p.parts).intersection(
            {'.git','.venv','.work','__pycache__','.pytest_cache','numba_cache'}) or p.suffix in {'.pyc','.nbi','.nbc'}:
        raise ValueError('Unexpected release entry '+name)
    return dict(path=name,bytes=p.stat().st_size,sha256=sha(p),kind=kind,provenance=origin,
                status='packaged',aliases=[],schema=None,units=None,setup_id=None,integrations=[integration])


def index():
    names=set(subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode().split('\0'))
    names.update(p.relative_to(ROOT).as_posix() for p in (ROOT/'Windows').rglob('*') if p.is_file())
    names-={INDEX,''}
    required={'Windows/VibraSense.exe','Windows/research/import-manifest.json','Windows/licenses/INDEX.txt'}
    if not required<=names:
        raise ValueError('Missing portable assets')
    items=[record(name) for name in sorted(names)]
    body=dict(schema='vibrasense-release-1',milestone='M7',parent='m6-checkpoint',
              scope='Delivery except this index. Per-dataset details remain in earlier manifests.',
              files=items)
    (ROOT/INDEX).write_bytes((json.dumps(body,indent=1,ensure_ascii=False)+'\n').encode())
    print('Indexed',len(items),'payload files')


def check(folder):
    records=json.loads((folder/INDEX).read_bytes())['files']
    for item in records:
        p=folder/item['path']
        if not p.resolve().is_relative_to(folder.resolve()) or sha(p)!=item['sha256']:
            raise ValueError('Changed payload '+item['path'])
    print('PASS',len(records),'SHA-256 entries, index',sha(folder/INDEX),flush=True)
    return [r['path'] for r in records]+[INDEX]


def package(target,extract):
    names=check(ROOT)
    if extract.exists() or target.exists():
        raise FileExistsError('Choose new archive and extraction paths.')
    with zipfile.ZipFile(target,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for name in names:
            z.write(ROOT/name,NAME+'/'+name)
    with zipfile.ZipFile(target) as z:
        if z.namelist()!=[NAME+'/'+name for name in names] or z.testzip() is not None:
            raise ValueError('ZIP integrity failure')
        z.extractall(extract)
    print('PASS ZIP CRC and extraction',len(names),'files',target.stat().st_size,'bytes',sha(target))
    if sha(extract/NAME/INDEX)!=sha(ROOT/INDEX):
        raise ValueError('Different extracted index')
    check(extract/NAME)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--index',action='store_true',help='Freeze staged file list and Windows subtree')
    parser.add_argument('--package',nargs=2,metavar=('ZIP','EXTRACTION'),type=Path)
    args=parser.parse_args()
    if args.index:
        index()
    if args.package:
        package(*args.package)
    else:
        check(ROOT)
