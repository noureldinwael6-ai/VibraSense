"""On-demand local discovery. No user-supplied file paths, writes or promotion."""
from pathlib import Path
import base64
import json
import sqlite3
import zipfile
import csv
import sys

from . import catalog, model
from .unified import matching
from .. import library, storage


def root():
    if getattr(sys,'frozen',False):
        package=Path(sys.executable).resolve().parents[1]
        if len(package.parents)<3 or package.parents[1].name!='Releases':
            return package
        checkout=package.parents[2]
    else:
        checkout=Path(__file__).resolve().parents[3]
    if checkout.name=='Codex last version' and (checkout/'M8_PROGRESS.md').is_file():
        return checkout.parent


def candidates(folders,patterns):
    # Restrict automatic reads to local evidence folders. Never follow junctions.
    project=root()
    if project is None:
        return
    for directory in folders:
        folder=project/directory
        if not folder.is_dir() or folder.resolve()!=folder:
            continue
        for pattern in patterns:
            for path in sorted(folder.glob(pattern)):
                try:
                    if path.is_symlink() or path.resolve()!=path or not path.is_file():
                        continue
                    if 0<path.stat().st_size<=catalog.LIMIT:
                        yield path
                except OSError:
                    continue


def files():
    seen=set()
    for path in candidates(('Data and sheets','VibraSense_Codex/evidence','Evidence'),
                           ('*_experiment.zip','RAW1-*.csv','*/*_experiment.zip','*/RAW1-*.csv')):
        try:
            data=path.read_bytes()
        except OSError:
            continue
        key=model.digest(data)
        if key not in seen:
            seen.add(key)
            yield key,path.name,data


def listing():
    models=matching.project_models()
    return dict(files=[dict(id=k,name=n) for k,n,_ in files()],
                profiles=len(models),controls=len({s for b in models.values() for s in b['sources']}),
                historical=len(library.CATALOG),properties=matching.reference_bank()[1])


def review(key):
    # Recompute the content identity on every request. Do not trust paths or
    # roles from the UI, or merge new private evidence into an approved model.
    for digest,name,data in files():
        if digest!=key:
            continue
        return ingest(digest,name,data)
    raise ValueError('File missing or changed. Refresh the project list.')


def ingest(digest,name,data):
    roles={}
    for body in matching.project_models().values():
        roles.update(body['roles'])
    if name.lower().endswith('.csv'):
        role=roles.get(digest,'unknown')
        rig=model.RIG_ID if digest in roles else 'prototype-1'
    else:
        items=list(catalog.unpack(data,name))
        if not items:
            raise ValueError('No physical recordings in this archive.')
        experiment=items[0][3]['experiment']
        known=all(roles.get(model.digest(raw))=='water' for _,raw,_,_ in items)
        role='water' if known else dict(known='standard',air='air').get(experiment.get('kind'),'unknown')
        rig=model.RIG_ID if known else experiment.get('apparatus')
        if not isinstance(rig,str):
            raise ValueError('Import manually and select the matching apparatus.')
    return catalog.ingest(data,name,role,rig)


def sources():
    # A private bundle supplies raw evidence only. Never restore labels,
    # approvals, coefficients or active revisions from a directory scan.
    yield from files()
    for path in candidates(('Codex last version/Private results','Data and sheets','Evidence'),
                           ('*.vscal.json','*/*.vscal.json')):
        try:
            wrapper=json.loads(path.read_bytes())
            content=wrapper['content']
            if content['format']!='VibraSense.private.1' or model.digest(content)!=wrapper['checksum']:
                raise ValueError('Invalid profile checksum.')
            checked=[]
            for digest,f in content['files'].items():
                data=base64.b64decode(f['raw'],validate=True)
                name=Path(f['name']).name
                if model.digest(data)!=digest or not name.lower().endswith(('.zip','.csv')):
                    raise ValueError('Invalid source.')
                checked.append((digest,name,data))
            yield from checked
        except (KeyError,AttributeError,ValueError,TypeError,OSError,RecursionError):
            yield None,path.name,None


def sync(idle):
    """Index compatible originals once. Never change existing trial decisions."""
    errors=(ValueError,RuntimeError,TypeError,KeyError,AttributeError,IndexError,OverflowError,
            OSError,sqlite3.Error,zipfile.BadZipFile,csv.Error,RecursionError)
    issues=[]
    seen=set()
    for experiment in storage.list_experiments():
        if not experiment['trial_count'] or (experiment['metadata'].get('condition') or {}).get('source')=='demo':
            continue
        idle()
        try:
            catalog.live(experiment['id'])
        except errors:
            issues.append(experiment['label'])
    with storage.connect() as db:
        known={h for h, in db.execute('SELECT hash FROM bench_files')}
    for digest,name,data in sources():
        idle()
        if not digest:
            issues.append(name)
            continue
        if digest in seen:
            continue
        seen.add(digest)
        if digest not in known:
            try:
                ingest(digest,name,data)
            except errors:
                issues.append(name)
    with storage.connect() as db:
        rows=[json.loads(v[0]) for v in db.execute(
            'SELECT v.body FROM bench_records r JOIN bench_reviews v ON v.id=r.active ORDER BY r.rowid')]
        models=sum(not m['archived'] for m in catalog.models(db))
    groups={}
    for r in rows:
        group=groups.setdefault(r['session'],dict(session=r['session'],label=r['fluid'],filename=r['filename'],
                                                  role=r['role'],keys=[],usable=0))
        group['keys'].append(r['key'])
        group['usable']+=int(r.get('usable') and 'INCOMPLETE' not in r['flags'])
        if len(group['keys'])==1 or ('INCOMPLETE' not in r['flags'] and r.get('usable')):
            group['key']=r['key']
    return dict(records=len(rows),sessions=list(groups.values()),skipped=issues,local_models=models,
                project_models=len(matching.project_models()),properties=matching.reference_bank()[1],
                historical=len(library.CATALOG))
