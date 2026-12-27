"""Append-only measurement storage. Database belongs to the user, not the app release."""
from __future__ import annotations
import os, json, sqlite3, datetime, uuid, pathlib, shutil, math, csv, zipfile, hashlib
from contextlib import contextmanager

ROOT=pathlib.Path(__file__).resolve().parents[1]

def home():
    p=os.environ.get('VIBRASENSE_DATA_DIR')
    if p:return pathlib.Path(p).expanduser().resolve()
    if os.name=='nt':return pathlib.Path(os.environ.get('LOCALAPPDATA',str(pathlib.Path.home()))) / 'VibraSenseCodex'
    return pathlib.Path.home()/'.local'/'share'/'VibraSenseCodex'

HOME=home()

def now():return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')

def connect():
    HOME.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(HOME/'vibrasense.sqlite3',timeout=15)
    from .bench.catalog import folded
    db.create_function('bench_key',1,folded,deterministic=True)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA busy_timeout=15000')
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA journal_mode=WAL')
    return db

SCHEMA=[
'''CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY,created TEXT NOT NULL,kind TEXT NOT NULL,
 label TEXT NOT NULL,fluid TEXT NOT NULL,density REAL NOT NULL,temperature REAL,reference_cp REAL,
 reference_source TEXT,apparatus TEXT NOT NULL,method TEXT NOT NULL,target_trials INTEGER NOT NULL,
 status TEXT NOT NULL,metadata TEXT NOT NULL)''',
'''CREATE TABLE IF NOT EXISTS trials(id TEXT PRIMARY KEY,experiment_id TEXT NOT NULL REFERENCES experiments(id),
 created TEXT NOT NULL,source TEXT NOT NULL,accepted INTEGER NOT NULL,reason TEXT NOT NULL,
 temperature REAL,features TEXT NOT NULL,analysis TEXT NOT NULL,folder TEXT NOT NULL,
 capture_id TEXT, UNIQUE(experiment_id,capture_id))''',
'''CREATE TABLE IF NOT EXISTS position_profiles(id TEXT PRIMARY KEY,name TEXT NOT NULL,created TEXT NOT NULL,
 geometry TEXT NOT NULL,parent_id TEXT,source TEXT NOT NULL,anchors TEXT NOT NULL,
 active INTEGER NOT NULL DEFAULT 0,verified INTEGER NOT NULL DEFAULT 0,notes TEXT NOT NULL DEFAULT '')''',
'''CREATE TABLE IF NOT EXISTS ruler_points(id TEXT PRIMARY KEY,profile_id TEXT NOT NULL REFERENCES position_profiles(id),
 created TEXT NOT NULL,z_mm REAL NOT NULL,xyz TEXT NOT NULL,sd TEXT NOT NULL,
 source TEXT NOT NULL,role TEXT NOT NULL,geometry TEXT NOT NULL,verification TEXT NOT NULL DEFAULT '{}')''',
'''CREATE TABLE IF NOT EXISTS fluid_models(id TEXT PRIMARY KEY,created TEXT NOT NULL,apparatus TEXT NOT NULL,
 name TEXT NOT NULL,method TEXT NOT NULL,state TEXT NOT NULL,training TEXT NOT NULL,
 metrics TEXT NOT NULL, parameters TEXT NOT NULL,active INTEGER DEFAULT 0)''',
'''CREATE TABLE IF NOT EXISTS apparatus(id TEXT PRIMARY KEY,created TEXT NOT NULL,name TEXT NOT NULL,
 k REAL NOT NULL,mass_kg REAL,radius_m REAL,vessel_mm REAL,geometry TEXT NOT NULL,notes TEXT NOT NULL)''',
'''CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT,ts TEXT NOT NULL,actor TEXT NOT NULL,
 action TEXT NOT NULL,detail TEXT NOT NULL)'''
]

def init():
    from .m3.repository import TABLES
    with connect() as db:
        for sql in (*SCHEMA,*TABLES):db.execute(sql)
    from .bench.catalog import migrate
    migrate()
    with connect() as db:
        if not db.execute('SELECT id FROM position_profiles LIMIT 1').fetchone():
            path=ROOT/'calibrations'/'VibraSense_v6_WORKING_ANCHORS_7.csv'
            with path.open(newline='',encoding='utf-8-sig') as f: rows=list(csv.DictReader(f))
            anchors=[{'z':float(r['z_mm']),'bx':float(r['bx_raw']),'by':float(r['by_raw']),'bz':float(r['bz_raw']),'source':'historical measured v6'} for r in rows]
            db.execute('INSERT INTO position_profiles(id,name,created,geometry,source,anchors,active,verified,notes) VALUES(?,?,?,?,?,?,?,?,?)',
             ('historic-v6','Z-Stable v6 · original seven measured anchors',now(),'v6_original_2026-12-07','preserved source CSV',json.dumps(anchors),1,0,
              'Historical original magnetic geometry, 90–165 mm. Needs independent ruler verification on current hardware.'))
            for a in anchors:
                db.execute('INSERT INTO ruler_points(id,profile_id,created,z_mm,xyz,sd,source,role,geometry) VALUES(?,?,?,?,?,?,?,?,?)',
                  (str(uuid.uuid4()),'historic-v6',now(),a['z'],json.dumps([a['bx'],a['by'],a['bz']]),json.dumps([None]*3),a['source'],'anchor','v6_original_2026-12-07'))
        if not db.execute("SELECT id FROM apparatus WHERE id='prototype-1'").fetchone():
            db.execute('INSERT INTO apparatus VALUES(?,?,?,?,?,?,?,?,?)',('prototype-1',now(),'VibraSense spring and sphere',7.0,None,None,None,'current_unverified','Nominal k=7 N/m. Actual mass, radius and vessel clearance must be measured.'))
        audit(db,'system','initialize','Non-destructive schema and historical reference initialization')

def audit(db,actor,action,detail):
    db.execute('INSERT INTO audit(ts,actor,action,detail) VALUES(?,?,?,?)',(now(),actor,action,str(detail)[:4000]))

def rows(db,sql,args=()):return [dict(x) for x in db.execute(sql,args).fetchall()]

def get_profile(profile_id=None):
    with connect() as db:
        r=db.execute('SELECT * FROM position_profiles WHERE id=?' if profile_id else 'SELECT * FROM position_profiles WHERE active=1 ORDER BY created DESC LIMIT 1',
                     (profile_id,) if profile_id else ()).fetchone()
        if not r:return None
        d=dict(r);d['anchors']=json.loads(d['anchors']);d['anchors_count']=len(d['anchors']);return d

def list_profiles():
    with connect() as db:
        profiles=rows(db,'SELECT * FROM position_profiles ORDER BY created DESC')
        for r in profiles:
            r['anchors']=json.loads(r['anchors']);r['anchors_count']=len(r['anchors'])
        return profiles

def create_experiment(data, *, direct_setup=None):
    kind=data.get('kind'); name=str(data.get('name','')).strip()[:90]
    if kind not in ('known','unknown','air','blind'):raise ValueError('Choose a known, unknown, blind or dry/control experiment.')
    if not name:raise ValueError('Please name the sample.')
    if data.get('density_unit','kg/m³') not in ('kg/m³','kg/m3'):
        raise ValueError('Enter independently measured density in kg/m³.')
    density=float(data.get('density',0))
    if not math.isfinite(density) or not 0<density<2500:raise ValueError('Enter a measured fluid density in kg/m³.')
    apparatus=str(data.get('apparatus','prototype-1'))
    ref=None
    if kind=='known':
        ref=float(data.get('reference_cp',0))
        if not math.isfinite(ref) or ref<=0:raise ValueError('A known fluid requires a valid reference viscosity in cP.')
        if not str(data.get('reference_source','')).strip():raise ValueError('Name the independent reference source for known-fluid viscosity.')
    uncertainty=data.get('density_uncertainty')
    uncertainty=float(uncertainty) if uncertainty not in ('',None) else None
    if uncertainty is not None and not 0<uncertainty<density:
        raise ValueError('Density uncertainty must be positive and below the measured density in kg/m³.')
    stretch=float(data.get('release_mm',12))
    if not 4<=stretch<=45:
        raise ValueError('Enter a planned stroke from 4 to 45 mm.')
    seconds=int(data.get('post_seconds',20))
    if not 10<=seconds<=20:
        raise ValueError('Post-release recording must be 10–20 seconds.')
    metadata={'notes':data.get('notes',''),'release_mm':stretch,'post_seconds':seconds,
              'enhanced':data.get('enhanced') is True, 'density_unit':'kg/m³',
              'density_uncertainty':uncertainty,'density_source':'independent entry',
              'temperature_origin':'operator context' if data.get('temperature') not in ('',None) else 'unavailable'}
    if 'exhibition' in data:
        from .exhibition.session import bind
        metadata['exhibition']=bind(data,apparatus,density,uncertainty,stretch,direct_setup)
        if direct_setup:
            metadata.update(studio=direct_setup,temperature_origin='live probe',
                            density_source=metadata['exhibition']['density_source'])
    if data.get('method')=='displacement':
        from .m3 import repository,service
        rig=repository.setup(apparatus)
        if 'placement' in rig:
            revision=data.get('ruler_revision')
            approved=service.approved_ruler(apparatus,revision)
            low,high=approved['model']['applicable_mm']
            if low>0 or high<stretch or (metadata['enhanced'] and low>-stretch):
                raise ValueError('Planned references exceed checked ruler travel. Choose direct magnetic analysis.')
            metadata['ruler_revision']=revision
    e={'id':str(uuid.uuid4()),'created':now(),'kind':kind,'label':name,'fluid':str(data.get('fluid',name))[:90],
       'density':density,'temperature':float(data['temperature']) if data.get('temperature') not in ('',None) else None,
       'reference_cp':ref,'reference_source':str(data.get('reference_source','')),'apparatus':apparatus,
       'method':data.get('method','direct'),'target_trials':int(data.get('target_trials',5)),'status':'created',
       'metadata':json.dumps(metadata)}
    if e['temperature'] is not None and not -55<=e['temperature']<=125:
        raise ValueError('Enter a finite temperature in °C.')
    if not 1<=e['target_trials']<=20:raise ValueError('Choose 1–20 repetitions (five recommended).')
    if e['method'] not in ('direct','displacement'):raise ValueError('Unknown damping method.')
    with connect() as db:
        db.execute('INSERT INTO experiments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',tuple(e.values()))
        audit(db,'operator','create_experiment',f"{kind}: {name}")
    return e

def set_experiment_stretch(eid,stretch_mm,*,validate_only=False):
    mm=float(stretch_mm)
    if not math.isfinite(mm) or not 4<=mm<=45:
        raise ValueError('Actual ruler-measured stretch must be 4–45 mm.')
    e=get_experiment(eid)
    meta=dict(e['metadata'])
    if abs(mm-float(meta['release_mm']))>max(.25,.05*float(meta['release_mm'])):
        raise ValueError('Stroke differs from this condition. Use the planned stroke or create a new sample.')
    if validate_only:return mm
    meta['last_measured_mm']=mm
    with connect() as db:
        db.execute('UPDATE experiments SET metadata=? WHERE id=?',(json.dumps(meta),eid))
        audit(db,'operator','set_actual_stretch',f'{eid} ruler_mm={mm}')
    return mm


def get_experiment(eid):
    with connect() as db:
        r=db.execute('SELECT * FROM experiments WHERE id=?',(eid,)).fetchone()
        if not r:raise ValueError('Experiment not found.')
        d=dict(r);d['metadata']=json.loads(d['metadata']);return d

def list_experiments():
    with connect() as db:
        q=rows(db,'''SELECT e.*, count(t.id) trial_count, sum(CASE WHEN t.source='physical' THEN t.accepted ELSE 0 END) accepted_count
            FROM experiments e LEFT JOIN trials t ON t.experiment_id=e.id GROUP BY e.id ORDER BY e.created DESC''')
        for item in q:item['metadata']=json.loads(item['metadata'])
        return q

def run_folder(eid):
    p=HOME/'experiments'/eid; p.mkdir(parents=True,exist_ok=True);return p

def saved_capture(cid):
    with connect() as db:
        row=db.execute("SELECT id,experiment_id FROM trials WHERE source='physical' AND capture_id=?",
                       (str(cid),)).fetchone()
    return dict(row) if row else None

def save_trial(eid,source,meta,samples,features,analysis,accepted,reason,capture_id=None):
    accepted=bool(accepted and source=='physical' and meta.get('reason')=='COMPLETE' and not features.get('fatal'))
    if source=='physical' and capture_id is not None and saved_capture(capture_id):
        raise ValueError('This physical capture is already archived. Duplicate refused.')
    exp=get_experiment(eid);folder=run_folder(eid)/str(uuid.uuid4());folder.mkdir(parents=True,exist_ok=False)
    (folder/'metadata.json').write_text(json.dumps(meta,indent=2,default=str),encoding='utf-8')
    (folder/'features.json').write_text(json.dumps(features,indent=2,default=str),encoding='utf-8')
    with (folder/'raw.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f);w.writerow(['index','t_us','bx','by','bz','qmc_status','fresh_valid']);w.writerows(samples)
    # Bind future offline processing to the original buffered evidence. No migration of earlier runs.
    analysis['input_sha256']={name:hashlib.sha256((folder/name).read_bytes()).hexdigest()
                              for name in ('raw.csv','metadata.json')}
    # Record the automated quality gate separately from an operator's later review.
    # A rejected or simulated capture must never be promoted into physical training.
    analysis['automated_quality_passed'] = bool(accepted)
    # Fit only after archiving all real ticks. A failed diagnostic must never lose the trial.
    try:
        from .bench.unified import archive
        analysis['damping']=archive.captured((folder/'raw.csv').read_bytes(),meta,exp,analysis)
        json.dumps(analysis['damping'],allow_nan=False)
    except Exception as exc:
        analysis['damping']=dict(regime='unresolved',label='Unresolved',reason=type(exc).__name__)
    (folder/'analysis.json').write_text(json.dumps(analysis,indent=2,default=str),encoding='utf-8')
    t={'id':folder.name,'experiment_id':eid,'created':now(),'source':source,'accepted':int(bool(accepted)),
       'reason':reason,'temperature':analysis.get('temperature_c'),'features':json.dumps(features,allow_nan=False),
       'analysis':json.dumps(analysis,allow_nan=False),'folder':str(folder),'capture_id':str(capture_id) if capture_id is not None else None}
    with connect() as db:
        db.execute('INSERT INTO trials VALUES(?,?,?,?,?,?,?,?,?,?,?)',tuple(t.values()))
        update_progress(db,eid)
        audit(db,'instrument','save_trial',f"{eid} {t['id']} accepted={accepted} {reason}")
    return t

def update_progress(db,eid):
    db.execute("""UPDATE experiments SET status=CASE WHEN
              (SELECT count(*) FROM trials WHERE experiment_id=? AND accepted=1 AND source='physical')
              >= target_trials THEN 'complete' ELSE 'in_progress' END WHERE id=?""",(eid,eid))

def list_trials(eid):
    with connect() as db:
        records=rows(db,'SELECT * FROM trials WHERE experiment_id=? ORDER BY created,rowid',(eid,))
    for r in records:r['features']=json.loads(r['features']);r['analysis']=json.loads(r['analysis'])
    return records

def get_trial(tid):
    with connect() as db:r=db.execute('SELECT * FROM trials WHERE id=?',(tid,)).fetchone()
    if not r:raise ValueError('Trial not found.')
    d=dict(r);d['features']=json.loads(d['features']);d['analysis']=json.loads(d['analysis']);return d

def set_trial_acceptance(tid,value,reason):
    if not reason.strip():reason='Operator reviewed trial'
    with connect() as db:
        r=db.execute('SELECT source,features,analysis,experiment_id FROM trials WHERE id=?',(tid,)).fetchone()
        if not r:raise ValueError('Trial not found.')
        feat=json.loads(r['features']);analysis=json.loads(r['analysis'])
        if value:
            if r['source']!='physical':
                raise ValueError('Synthetic or demonstration trials cannot become physical measurements.')
            if not analysis.get('automated_quality_passed',False):
                raise ValueError('The original sensor/physics quality gate rejected this capture. Re-record a clean release; review cannot override it.')
            if feat.get('fatal'):
                raise ValueError('Cannot override hard sensor/physics faults to an accepted trial.')
        db.execute('UPDATE trials SET accepted=?,reason=? WHERE id=?',(int(value),reason,tid))
        update_progress(db,r['experiment_id'])
        audit(db,'operator','review_trial',f'{tid} accepted={value} reason={reason}')

def set_apparatus(data):
    k=float(data['k']);mass=float(data['mass_kg']) if data.get('mass_kg') not in ('',None) else None
    radius=float(data['radius_m']) if data.get('radius_m') not in ('',None) else None
    vessel=float(data['vessel_mm']) if data.get('vessel_mm') not in ('',None) else None
    if not .1<k<100 or not math.isfinite(k):raise ValueError('Spring stiffness must be positive (N/m).')
    if mass is not None and not .001<mass<5:raise ValueError('Enter measured moving assembly mass in kilograms.')
    if radius is not None and not .001<radius<.15:raise ValueError('Enter measured equivalent radius in meters.')
    val=(data.get('id','prototype-1'),now(),str(data.get('name','Prototype')),k,mass,radius,vessel,str(data.get('geometry','current_unverified')),str(data.get('notes','')))
    with connect() as db:
        db.execute('INSERT OR REPLACE INTO apparatus VALUES(?,?,?,?,?,?,?,?,?)',val)
        audit(db,'operator','update_apparatus',str(val))
    return get_apparatus(val[0])

def get_apparatus(key='prototype-1'):
    with connect() as db:r=db.execute('SELECT * FROM apparatus WHERE id=?',(key,)).fetchone()
    return dict(r) if r else None

def list_apparatus():
    with connect() as db:
        items=rows(db,'SELECT * FROM apparatus ORDER BY created DESC')
        for item in items:
            if item['id'].startswith('rig-'):
                row=db.execute('SELECT body FROM cal_setups WHERE id=?',(item['id'],)).fetchone()
                item['placement']=json.loads(row[0]).get('placement') if row else None
                if item['placement']:
                    from .m3.ruler import choice
                    item['ruler']=choice(item['id'])
    return items

def backup_database():
    p=HOME/'backups';p.mkdir(parents=True,exist_ok=True)
    destination=p/('vibrasense-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'-'+uuid.uuid4().hex[:8]+'.sqlite3')
    with connect() as db,sqlite3.connect(destination) as other:db.backup(other)
    return destination


def backup_all():
    """Portable, non-destructive snapshot of the SQLite DB AND all raw experiment files."""
    database=backup_database()
    out=database.with_suffix('.zip')
    manifest={'created':now(),'software':'VibraSense Studio 7.1',
              'contents':'SQLite database and experiment folders, not ESP32 firmware or original research archives',
              'entries':[]}
    temporary=out.with_suffix('.partial')
    with zipfile.ZipFile(temporary,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=4,allowZip64=True) as z:
        z.write(database,'database/vibrasense.sqlite3')
        with database.open('rb') as stream:
            manifest['entries'].append({'path':'database/vibrasense.sqlite3','sha256':hashlib.file_digest(stream,'sha256').hexdigest()})
        for name in ('experiments','replay_analysis'):
            original=HOME/name
            if not original.exists():
                continue
            for p in sorted(original.rglob('*')):
                if not p.is_file() or not p.resolve().is_relative_to(original.resolve()):
                    continue
                rel=p.relative_to(HOME).as_posix()
                digest=hashlib.sha256()
                with p.open('rb') as source,z.open(rel,'w',force_zip64=True) as target:
                    for chunk in iter(lambda:source.read(1024*1024),b''):
                        target.write(chunk)
                        digest.update(chunk)
                manifest['entries'].append({'path':rel,'sha256':digest.hexdigest()})
        z.writestr('backup_manifest.json',json.dumps(manifest,indent=2))
    with zipfile.ZipFile(temporary) as check:
        if check.testzip() is not None:raise OSError('Backup ZIP failed integrity verification.')
    temporary.rename(out)
    return out
