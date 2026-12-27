"""Append-only reanalysis and private experimental calibration store."""
import sqlite3
import csv
import io
import base64
import json
import uuid
import zipfile
import unicodedata
import threading
from pathlib import Path

from .. import storage
from . import model, signal
from .model import RIG, RIG_ID, digest, encode, VERSION

LIMIT=24*1024**2
TABLES=('position_profiles','fluid_models','bench_models')
DDL=(
'CREATE TABLE IF NOT EXISTS bench_files(hash TEXT PRIMARY KEY, filename TEXT, data BLOB)',
'CREATE TABLE IF NOT EXISTS bench_records(key TEXT PRIMARY KEY, raw_hash TEXT UNIQUE, file TEXT REFERENCES bench_files(hash), info TEXT, active TEXT)',
'CREATE TABLE IF NOT EXISTS bench_reviews(id TEXT PRIMARY KEY, key TEXT REFERENCES bench_records(key), created TEXT, body TEXT)',
'CREATE INDEX IF NOT EXISTS review_key ON bench_reviews(key)',
'CREATE TABLE IF NOT EXISTS bench_models(id TEXT PRIMARY KEY,created TEXT,name TEXT,archived INTEGER,active TEXT,identity TEXT UNIQUE)',
'CREATE TABLE IF NOT EXISTS bench_versions(id TEXT PRIMARY KEY,owner TEXT REFERENCES bench_models(id),created TEXT,body TEXT)',
'CREATE TABLE IF NOT EXISTS bench_names(owner TEXT PRIMARY KEY,kind TEXT,unique_name TEXT NOT NULL UNIQUE CHECK(length(unique_name)>0))',
'CREATE TABLE IF NOT EXISTS bench_originals(kind TEXT,owner TEXT,name TEXT,replacement TEXT,PRIMARY KEY(kind,owner))',
'CREATE TABLE IF NOT EXISTS bench_reports(id TEXT PRIMARY KEY,created TEXT,body TEXT)',
'CREATE TABLE IF NOT EXISTS bench_imports(hash TEXT PRIMARY KEY,owner TEXT)',
'CREATE TABLE IF NOT EXISTS bench_tags(owner TEXT,tag TEXT,value TEXT,PRIMARY KEY(owner,tag,value))',
'CREATE INDEX IF NOT EXISTS bench_lookup ON bench_tags(tag,value)'
)
lock=threading.RLock()

def clean(name):
    if not isinstance(name,str):
        raise ValueError('Enter a calibration name.')
    return ' '.join(unicodedata.normalize('NFKC',name).split())

def folded(name):
    return clean(name).casefold()

def suggest(db,name,owner=''):
    name=clean(name)
    if not name:
        raise ValueError('Enter a calibration name.')
    candidate=name
    i=1
    while db.execute('SELECT 1 FROM bench_names WHERE unique_name=? AND owner<>?',(folded(candidate),owner)).fetchone():
        i+=1
        candidate=f'{name} ({i})'
    return candidate

def migrate():
    with lock,storage.connect() as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='bench_names'").fetchone():
            return
        if db.execute('SELECT 1 FROM position_profiles UNION ALL SELECT 1 FROM fluid_models LIMIT 1').fetchone():
            path=storage.HOME/('pre-names-'+str(uuid.uuid4())+'.sqlite3')
            backup=sqlite3.connect(path)
            try:
                db.backup(backup)
                if backup.execute('PRAGMA quick_check').fetchone()[0]!='ok':
                    raise ValueError('Database backup verification failed.')
            finally:
                backup.close()
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='bench_names'").fetchone():
            return
        for sql in DDL:
            db.execute(sql)
        existing=sorted((r['created'],r['id'],table,r['name']) for table in TABLES
                        for r in db.execute('SELECT id,created,name FROM '+table))
        reserved={folded(x[-1]) for x in existing}
        used=set()
        for _,owner,table,old in existing:
            name=clean(old) or 'Untitled'
            value=name
            n=1
            while folded(value) in used or (n>1 and folded(value) in reserved):
                n+=1
                value=f'{name} ({n})'
            used.add(folded(value))
            if value!=old:
                db.execute('INSERT OR REPLACE INTO bench_originals VALUES(?,?,?,?)',(table,owner,old,value))
                db.execute('UPDATE '+table+' SET name=? WHERE id=?',(value,owner))
                storage.audit(db,'migration','display-name',encode([table,owner,old,value]))
            db.execute('INSERT INTO bench_names VALUES(?,?,?)',(owner,table,folded(value)))
        for table in TABLES:
            for action,op in [('create','INSERT'),('edit','UPDATE OF name'),('remove','DELETE')]:
                remove='DELETE FROM bench_names WHERE owner=OLD.id;' if action!='create' else ''
                add=f"""SELECT CASE WHEN EXISTS(SELECT 1 FROM bench_names WHERE unique_name=bench_key(NEW.name))
                      OR length(bench_key(NEW.name))=0 THEN RAISE(ABORT,'Choose a unique calibration name') END;
                      INSERT INTO bench_names VALUES(NEW.id,'{table}',bench_key(NEW.name));""" if action!='remove' else ''
                db.execute(f'CREATE TRIGGER {table}_name_{action} AFTER {op} ON {table} BEGIN {remove}{add} END')
        db.execute("INSERT OR IGNORE INTO apparatus VALUES(?,?,?,?,?,?,?,?,?)",
            (RIG_ID,storage.now(),'Measured 60 g · bottom sensor',9.055,.060,None,80,digest(RIG),encode(RIG)))

def reverse_names():
    """Maintenance operation on a backup copy. Do not change scientific records."""
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        for table in TABLES:
            for action in ('create','edit','remove'):
                db.execute(f'DROP TRIGGER IF EXISTS {table}_name_{action}')
        for table,owner,old,new in db.execute('SELECT * FROM bench_originals'):
            if table in TABLES:
                db.execute('UPDATE '+table+' SET name=? WHERE id=? AND name=?',(old,owner,new))
        db.execute('DROP TABLE bench_names')

def setup(apparatus):
    rig=storage.get_apparatus(apparatus)
    if not rig:
        raise ValueError('Choose a saved setup.')
    expected=(9.055,.06,None,80,digest(RIG))
    fields=('k','mass_kg','radius_m','vessel_mm','geometry')
    return digest(RIG if apparatus==RIG_ID and tuple(rig[k] for k in fields)==expected
                  else [apparatus,*[rig[k] for k in fields]])

def read_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        items=z.infolist()
        if len(items)>300 or sum(f.file_size for f in items)>2*LIMIT:
            raise ValueError('Experiment exceeds the archive limit.')
        names=set()
        for f in items:
            name=f.filename
            if (f.flag_bits&1 or f.file_size>LIMIT or ':' in name or '\\' in name or
                    set(name.split('/'))&{'','.','..'} or name.casefold() in names or
                    f.compress_type not in (0,8) or (f.external_attr>>16)&0o170000==0o120000):
                raise ValueError('Unsafe or ambiguous experiment archive.')
            names.add(name.casefold())
        ex=json.loads(z.read('experiment_summary.json'))['experiment']
        seen=set()
        for f in csv.DictReader(z.read('trial_features.csv').decode('utf-8-sig').splitlines()):
            tid=f['trial_id']
            if str(uuid.UUID(tid))!=tid or f['sample_id']!=ex['id'] or tid in seen or f['source']!='physical':
                raise ValueError('Missing, repeated or nonphysical trial identity.')
            seen.add(tid)
            for key,k in [('raw','raw.csv'),('processed','analysis.json')]:
                if f[key+'_path']!=tid+'/'+k or digest(z.read(tid+'/'+k))!=f[key+'_sha256']:
                    raise ValueError('Experiment checksum mismatch.')
            meta=z.read(tid+'/metadata.json')
            a=json.loads(z.read(f['processed_path']))
            if a.get('source','physical')!='physical' or a.get('input_sha256')!={'metadata.json':digest(meta),'raw.csv':f['raw_sha256']}:
                raise ValueError('Unbound raw data or metadata.')
            yield tid,z.read(f['raw_path']),json.loads(meta),dict(experiment=ex,feature=f,motion=a.get('motion',{}))
        if not seen or len(seen)!=sum(n.endswith('/raw.csv') for n in names):
            raise ValueError('Trial manifest incomplete.')

def unpack(data,name):
    if len(data)>LIMIT:
        raise ValueError('Recording exceeds 24 MiB.')
    if name.lower().endswith('.zip'):
        yield from read_zip(data)
    elif name.lower().endswith('.csv'):
        yield digest(data),data,{},{}
    else:
        raise ValueError('Choose RAW1 CSV or an experiment ZIP.')

def info_for(name,role,apparatus,original,session):
    if role not in ('unknown','air','water','transfer','negative','standard'):
        raise ValueError('Choose the recording role explicitly.')
    ex=original.get('experiment',{})
    return dict(role=role,apparatus=apparatus,setup=setup(apparatus),session=ex.get('id',session),
                filename=name,fluid=ex.get('fluid') or role,density=ex.get('density'),density_unit='kg/m³',
                density_source=ex.get('metadata',{}).get('density_source'),entered_c=ex.get('temperature'),
                reference_cp=ex.get('reference_cp'),reference_source=ex.get('reference_source'),
                original=original.get('feature',{}),old_usable=original.get('motion',{}).get('usable'),
                old_release_s=original.get('motion',{}).get('release_s'),original_apparatus=ex.get('apparatus'))

def review(key,raw,meta,info,marker=None,interval=None,manual=None):
    revision=digest([VERSION,model.linear.FIT_ID,digest(raw),info,digest(meta),marker,interval,manual])
    with storage.connect() as db:
        cached=db.execute('SELECT body FROM bench_reviews WHERE id=?',(revision,)).fetchone()
        if cached:
            return json.loads(cached[0])
    r=signal.analyze(raw,meta,info['role'],marker,interval)
    if meta.get('protocol')=='VS5-RAW1-HOLD':
        r['capture_stop']=(meta.get('raw_recording') or {}).get('stop_reason')
    ident=meta.get('identity',{})
    config=ident.get('magnetometer') or {}
    if config.get('configuration_matches') is False or (info['apparatus']==RIG_ID and (
            ident.get('firmware','5.1')!='5.1' or config.get('sample_target_hz',100)!=100 or
            config.get('profile',RIG['sensor'])!=RIG['sensor'] or any(config.get(k,RIG[k])!=RIG[k] for k in ('range_gauss','odr_hz')))):
        r['flags'].append('CONFIG_MISMATCH')
        r['eligible']=False
    if manual is not None:
        if not -20<=manual<=110:
            raise ValueError('Check the manual temperature in °C.')
        r.update(recorded_temperature_c=r['temperature_c'],temperature_c=manual,temperature_origin='manual')
        r['flags'].append('MANUAL_TEMPERATURE')
    if info['role']=='negative':
        r.update(usable=False,eligible=False,reason='NEGATIVE_CONTROL')
        r.pop('fit',None)
    if info['role']=='water':
        r.update(corrected_cp=model.water(r['temperature_c']),water_source=model.SOURCE,pressure_MPa=.1)
    if info['role']!='water' or r['temperature_c'] is None:
        r['water_reference_eligible']=False
    else:
        r['water_reference_eligible']=bool(r['eligible'] and r['corrected_cp'] is not None and 'STRONG_FIELD' not in r['flags'])
    r.update(info,extraction=model.linear.FIT_ID,key=key,revision=revision,marker=marker,interval=interval,manual=manual,
             raw_sha256=digest(raw),metadata_sha256=digest(meta),protocol=meta.get('protocol','RAW1'),
             firmware=ident.get('firmware'),sensor=config,stroke_mm=meta.get('stretch_mm') or None)
    return r

def put(db,r,info):
    db.execute('INSERT OR IGNORE INTO bench_records VALUES(?,?,?,?,?)',
               (r['key'],r['raw_sha256'],r['file'],encode(info),r['revision']))
    db.execute('INSERT OR IGNORE INTO bench_reviews VALUES(?,?,?,?)',
               (r['revision'],r['key'],storage.now(),encode(r)))
    db.execute('UPDATE bench_records SET active=? WHERE key=?',(r['revision'],r['key']))

def ingest(data,name,role,apparatus):
    name=Path(name).name
    source=digest(data)
    pending=[]
    keys=[]
    with lock,storage.connect() as db:
        for key,raw,meta,orig in unpack(data,name):
            h=digest(raw)
            same=db.execute('SELECT * FROM bench_records WHERE key=? OR raw_hash=?',(key,h)).fetchone()
            if same:
                if same['raw_hash']!=h:
                    raise ValueError('Existing trial ID has different readings.')
                keys.append(same['key'])
                continue
            if h in pending:
                raise ValueError('Duplicate raw stream in experiment.')
            info=info_for(name,role,apparatus,orig,source)
            info['file']=source
            keys.append(key)
            pending.append(h)
            result=review(key,raw,meta,info)
            if len(pending)==1:
                db.execute('INSERT OR IGNORE INTO bench_files VALUES(?,?,?)',(source,name,data))
            put(db,result,info)
            from .unified import archive
            archive.record(db,result,archive.review(raw,meta,result))
        return keys

def load(db,key,revision=None):
    r=db.execute('SELECT body FROM bench_reviews WHERE key=? AND id=COALESCE(?,(SELECT active FROM bench_records WHERE key=?))',
                 (key,revision,key)).fetchone()
    if not r:
        raise ValueError('Choose an available recording revision.')
    return json.loads(r[0])

def revise(key,marker,interval,manual,role=None,*,refit=True,activate=True):
    with lock,storage.connect() as db:
        old=load(db,key)
        info=json.loads(db.execute('SELECT info FROM bench_records WHERE key=?',(key,)).fetchone()[0])
        if role and role in ('unknown','air','water','standard','transfer','negative'):
            info['role']=role
        name,data=db.execute('SELECT filename,data FROM bench_files WHERE hash=?',(old['file'],)).fetchone()
        for tid,raw,meta,_ in unpack(data,name):
            if key==tid or (not meta and digest(raw)==old['raw_sha256']):
                if info.get('live_meta'):
                    meta=info['live_meta']
                r=review(key,raw,meta,info,marker,interval,manual)
                if digest(raw)!=old['raw_sha256'] or digest(data)!=old['file']:
                    raise ValueError('Source recording failed integrity check.')
                put(db,r,info)
                from .unified import archive
                archive.record(db,r,archive.review(raw,meta,r))
                if not activate:
                    db.execute('UPDATE bench_records SET active=? WHERE key=?',(old['revision'],key))
                elif refit and r['revision']!=old['revision']:
                    issues=refresh_selected(db,old,r)
                    if issues:
                        r['refit_warning']=' '.join(issues)
                storage.audit(db,'operator','review',encode([key,r['revision'],marker,interval,manual,role]))
                return r
        raise ValueError('Missing source trial.')

def ensure_features(key,revision=None):
    # Reprocess a saved pre-update capture once. Keep its original immutable review.
    with lock,storage.connect() as db:
        row=load(db,key,revision)
        if row.get('extraction')==model.linear.FIT_ID:
            return row
        return revise(key,row.get('marker'),row.get('interval'),row.get('manual'),row['role'],
                      refit=False,activate=revision is None)


def refresh_selected(db,old,new):
    # An annotation may invalidate a reference. Never replace a usable revision
    # with an invalid fit or silently enroll a different source.
    issues=[]
    for item in models(db):
        body=item['body']
        if item['archived'] or body.get('method')!=model.linear.METHOD:
            continue
        selected=body['points']
        if not any(p['key']==old['key'] and p['revision']==old['revision'] for p in selected):
            continue
        rows=[new if p['key']==old['key'] else load(db,p['key'],p['revision']) for p in selected]
        try:
            updated=model.build(rows)
        except ValueError as exc:
            issues.append('Previous revision retained for '+item['name']+'. '+str(exc))
            storage.audit(db,'system','refit blocked',encode([item['id'],str(exc)]))
            continue
        store_version(db,item['id'],updated,rows)
    return issues


def live(eid,*,water=False):
    exp=storage.get_experiment(eid)
    role=dict(known='standard',air='air').get(exp['kind'],'unknown')
    if water:
        if exp['kind']!='known':
            raise ValueError('Explicitly choose a known reference experiment for water analysis.')
        role='water'
    keys=[]
    with lock,storage.connect() as db:
        for trial in storage.list_trials(eid):
            if trial['source']!='physical':
                continue
            folder=Path(trial['folder'])
            raw=(folder/'raw.csv').read_bytes()
            mb=(folder/'metadata.json').read_bytes()
            if trial['analysis'].get('input_sha256')!={'raw.csv':digest(raw),'metadata.json':digest(mb)}:
                raise ValueError('Stored trial failed integrity checks.')
            h=digest(raw)
            prior=db.execute('SELECT key FROM bench_records WHERE raw_hash=?',(h,)).fetchone()
            if prior:
                if water and load(db,prior[0])['role']!='water':
                    raise ValueError('This recording was already reviewed. Save a water role on the individual trial first.')
                keys.append(prior[0])
                continue
            k=trial['id']
            if db.execute('SELECT 1 FROM bench_records WHERE key=?',(k,)).fetchone():
                raise ValueError('A trial with this ID has different evidence.')
            meta=json.loads(mb)
            # Make the live observation portable by retaining the same hashed inputs
            # and manifest layout as the standard experiment export.
            manifest=io.StringIO()
            feat=dict(sample_id=eid,trial_id=k,source='physical',
                      decision='Accepted' if trial['accepted'] else 'Excluded',reason=trial['reason'],
                      raw_path=k+'/raw.csv',raw_sha256=h,processed_path=k+'/analysis.json')
            analysis=(folder/'analysis.json').read_bytes()
            feat['processed_sha256']=digest(analysis)
            w=csv.DictWriter(manifest,fieldnames=feat)
            w.writeheader()
            w.writerow(feat)
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED) as z:
                z.writestr('trial_features.csv',manifest.getvalue())
                z.writestr('experiment_summary.json',encode(dict(experiment=exp)))
                z.writestr(feat['raw_path'],raw)
                z.writestr(k+'/metadata.json',mb)
                z.writestr(feat['processed_path'],analysis)
            ingest(buf.getvalue(),k+'.zip',role,exp['apparatus'])
            keys.append(k)
    return keys

def models(db):
    return [dict(row,body=json.loads(row['body'])) for row in db.execute(
        'SELECT m.*,v.body FROM bench_models m JOIN bench_versions v ON m.active=v.id ORDER BY m.rowid DESC')]

def get_model(db,owner):
    return next((m for m in models(db) if m['id']==owner),None)

def identity_for(rows,method):
    evidence=sorted(r['revision'] for r in rows)
    return digest([method,evidence])


def save_model(name,keys,owner=None,clone=False,requested=None,revisions=None,method=model.linear.METHOD):
    if len(set(keys))!=len(keys):
        raise ValueError('A recording can contribute at most once.')
    with lock,storage.connect() as db:
        rows=[ensure_features(k,(revisions or {}).get(k)) for k in keys]
        body=model.build(rows,method)
        identity=identity_for(rows,method)
        db.execute('BEGIN IMMEDIATE')
        old=get_model(db,owner)
        if owner and (not old or old['archived']):
            raise ValueError('Choose an active model.')
        if not old:
            if requested:
                hit=db.execute('SELECT owner FROM bench_imports WHERE hash=?',(identity,)).fetchone()
                if hit:
                    return hit[0]
            same=db.execute('SELECT id FROM bench_models WHERE identity=?',(identity,)).fetchone()
            if same and requested:
                return same[0]
            owner=str(uuid.UUID(requested)) if requested else str(uuid.uuid4())
            name=clean(name)
            alternative=suggest(db,name)
            if alternative!=name:
                raise ValueError('Name in use. Try '+alternative)
            if db.execute('SELECT 1 FROM bench_models WHERE id=?',(owner,)).fetchone():
                raise ValueError('UUID already in use. Import as a revision after reviewing the evidence.')
            db.execute('INSERT INTO bench_models VALUES(?,?,?,0,NULL,?)',
                       (owner,storage.now(),name,str(uuid.uuid4()) if clone else identity))
        store_version(db,owner,body,rows)
        return owner


def store_version(db,owner,body,rows):
    identity=identity_for(rows,body.get('method','legacy'))
    rev=digest([owner,body])
    db.execute('INSERT OR IGNORE INTO bench_versions VALUES(?,?,?,?)',(rev,owner,storage.now(),encode(body)))
    db.execute('UPDATE bench_models SET active=? WHERE id=?',(rev,owner))
    db.execute('INSERT OR IGNORE INTO bench_imports VALUES(?,?)',(identity,owner))
    index(db,owner,rows)
    storage.audit(db,'operator','model revision',encode([owner,rev]))


def index(db,owner,rows):
    db.execute('DELETE FROM bench_tags WHERE owner=?',(owner,))
    for r in rows:
        for k in ('apparatus','setup','firmware','sensor','version','temperature_c','stroke_mm','density','reference_source','fluid','role'):
            db.execute('INSERT OR IGNORE INTO bench_tags VALUES(?,?,?)',(owner,k,str(r.get(k))))

def change(owner,action,value):
    with storage.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        m=get_model(db,owner)
        if not m:
            raise ValueError('Unknown calibration.')
        if action=='rename':
            new=clean(value)
            candidate=suggest(db,new,owner)
            if candidate!=new:
                raise ValueError('Name in use. Try '+candidate)
            db.execute('UPDATE bench_models SET name=? WHERE id=?',(new,owner))
        elif action in ('archive','restore'):
            db.execute('UPDATE bench_models SET archived=? WHERE id=?',(int(action=='archive'),owner))
        elif action=='rollback':
            version=db.execute('SELECT body FROM bench_versions WHERE id=? AND owner=?',(value,owner)).fetchone()
            if not version:
                raise ValueError('Unknown revision.')
            db.execute('UPDATE bench_models SET active=? WHERE id=?',(value,owner))
            index(db,owner,[load(db,p['key'],p['revision']) for p in json.loads(version[0])['points']])
        else:
            raise ValueError('Unknown library action.')
        storage.audit(db,'operator',action,encode([owner,value]))

def artifact(owner):
    with storage.connect() as db:
        m=get_model(db,owner)
        rows=[load(db,p['key'],p['revision']) for p in m['body']['points']]
        data={}
        for r in rows:
            if r['file'] in data:
                continue
            name,raw=db.execute('SELECT filename,data FROM bench_files WHERE hash=?',(r['file'],)).fetchone()
            data[r['file']]=dict(name=name,raw=base64.b64encode(raw).decode(),role=r['role'],apparatus=r['apparatus'])
        pack=dict(format='VibraSense.private.1',model=m,files=data,
                  choices=[{k:r.get(k) for k in ('key','marker','interval','manual','role','revision')} for r in rows])
        return encode(dict(content=pack,checksum=digest(pack)))

def restore(data):
    wrapper=json.loads(data)
    p=wrapper['content']
    if p['format']!='VibraSense.private.1' or digest(p)!=wrapper['checksum']:
        raise ValueError('Invalid calibration artifact.')
    m=p['model']
    method=m['body'].get('method','legacy')
    if method not in ('legacy',model.linear.METHOD):
        raise ValueError('Calibration method unsupported.')
    if len(set(q['key'] for q in p['choices']))!=len(p['choices']):
        raise ValueError('Duplicate source selection.')
    with storage.connect() as db:
        prior={v[0] for v in db.execute('SELECT key FROM bench_records')}
    for h,v in p['files'].items():
        raw=base64.b64decode(v['raw'],validate=True)
        if digest(raw)!=h:
            raise ValueError('Source identity mismatch.')
        ingest(raw,v['name'],v['role'],v['apparatus'])
    revisions={}
    for c in p['choices']:
        k=c['key']
        with storage.connect() as db:
            r=load(db,k)
        if r['revision']!=c['revision']:
            r=revise(k,c['marker'],c['interval'],c['manual'],c['role'],refit=False,activate=k not in prior)
        if method==model.linear.METHOD and r['revision']!=c['revision']:
            raise ValueError('Evidence, setup or extraction revision differs from the private artifact.')
        revisions[k]=r['revision']
    with storage.connect() as db:
        hit=db.execute('SELECT owner FROM bench_imports WHERE hash=?',(digest([method,sorted(revisions.values())]),)).fetchone()
        if hit:
            return hit[0]
        if method=='legacy':
            before=get_model(db,m['id'])
            if before and before['active']==m['active']:
                return before['id']
    return save_model(m['name'],revisions,requested=m['id'],revisions=revisions,method=method)
