"""Content-addressed calibration evidence in the profile's backed-up SQLite database."""
import base64
import csv
import hashlib
import io
import json
import math
import sqlite3
from datetime import date
from pathlib import Path

import numpy as np
from scipy.stats import linregress

from .. import geometry, library, storage

TABLES = (
    'CREATE TABLE IF NOT EXISTS cal_setups(id TEXT PRIMARY KEY, body TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS cal_files(hash TEXT PRIMARY KEY, raw BLOB NOT NULL)',
    'CREATE TABLE IF NOT EXISTS cal_records(id TEXT PRIMARY KEY, setup TEXT, kind TEXT, role TEXT, origin TEXT, natural_key TEXT, body TEXT, UNIQUE(setup,kind,natural_key))',
    'CREATE TABLE IF NOT EXISTS cal_versions(id TEXT PRIMARY KEY,setup TEXT,method TEXT,created TEXT,body TEXT)',
    'CREATE TABLE IF NOT EXISTS cal_approvals(seq INTEGER PRIMARY KEY,setup TEXT,method TEXT,revision TEXT,created TEXT)',
    'CREATE INDEX IF NOT EXISTS cal_records_setup ON cal_records(setup,kind)',
)
LIMIT=8*1024*1024
AXES=('bx_raw','by_raw','bz_raw')


def require(condition,message):
    if not condition:
        raise ValueError(message)


def encode(value):
    return json.dumps(value,sort_keys=True,allow_nan=False,separators=(',',':'))


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def identifier(data):
    return digest(encode(data).encode())


def value(number,low,high,label):
    number=float(number)
    require(math.isfinite(number) and low<=number<=high,'Check '+label)
    return number


def initialize():
    with storage.connect() as db:
        for sql in TABLES:
            db.execute(sql)


def setup(id):
    with storage.connect() as db:
        row=db.execute('SELECT body FROM cal_setups WHERE id=?',(id,)).fetchone()
    require(row,'Choose a saved apparatus setup.')
    result=json.loads(row[0])
    require(id=='rig-'+identifier(result)[:24],'Stored geometry signature mismatch.')
    current=storage.get_apparatus(id)
    require(current and current['geometry']==id and current['mass_kg']==result['mass_kg']
            and current['k']==result['k_Nm'] and current['radius_m']==result['radius_m']
            and current['vessel_mm']==result['vessel_mm'],'Configuration changed. Measure a new setup.')
    return result


def measured_setup(data):
    fields=('name','chip','range','odr','firmware','magnet','orientation','mount','spring','evidence')
    canonical={k:str(data.get(k) or '').strip() for k in fields}
    require(all(canonical.values()),'Complete the hardware signature and measurement record.')
    for key in ('mass_g','sphere_diameter_mm','vessel_mm','fill_mm','immersion_mm','clearance_mm',
                'rod_diameter_mm','wet_magnet_radius_mm','mass_u_g','length_u_mm','temperature_u_C'):
        canonical[key]=value(data[key],0 if key=='wet_magnet_radius_mm' else .00001,10000,key)
    canonical['rod_length_mm']=value(data['rod_length_mm'],0,10000,'wet rod length')
    if 'gap_mm' in data and not any(k in data for k in geometry.INPUTS):
        # Preserve old clients' content addresses without assigning an unmeasured mount.
        canonical['gap_mm']=value(data['gap_mm'],.00001,10000,'gap_mm')
    else:
        canonical['placement']=geometry.placement(data,canonical)
    require(canonical['sphere_diameter_mm']<canonical['vessel_mm'] and
            canonical['immersion_mm']<=canonical['fill_mm'],'Check sphere clearance and immersion.')
    loads=data['loads']
    fits={}
    for direction in ('loading','unloading'):
        branch=[r for r in loads if r['direction']==direction]
        require(len(branch)>=3,'Record at least three extension and known-mass pairs in each direction.')
        x=[value(r['extension_mm'],0,500,'extension')/1000 for r in branch]
        y=[value(r['mass_g'],0,5000,'added mass')*9.80665/1000 for r in branch]
        require(len(set(x))>=3,'Use three distinct extensions per branch.')
        f=linregress(x,y)
        require(.1<f.slope<100 and f.rvalue**2>=.95,'Nonlinear or unsupported stiffness measurement.')
        fits[direction]=dict(k=f.slope,se=f.stderr,r2=f.rvalue**2,intercept_N=f.intercept)
    k=np.mean([v['k'] for v in fits.values()])
    hysteresis=abs(fits['loading']['k']-fits['unloading']['k'])/2
    canonical.update(loads=loads,k_Nm=k,k_u_Nm=float(np.hypot(hysteresis,max(v['se'] for v in fits.values()))),
                     fits=fits,mass_kg=canonical['mass_g']/1000,radius_m=canonical['sphere_diameter_mm']/2000,
                     rod_radius_m=canonical['rod_diameter_mm']/2000,rod_length_m=canonical['rod_length_mm']/1000,
                     wet_magnet_radius_m=canonical['wet_magnet_radius_mm']/1000,fill_m=canonical['fill_mm']/1000,
                     vessel_radius_m=canonical['vessel_mm']/2000)
    # Optional independently measured dynamic evidence. Empty fields leave legacy IDs unchanged.
    if any(str(data.get(key,'')).strip() for key in ('dynamic_k_Nm','dynamic_u_Nm','mass_upper_g','dynamic_evidence')):
        source=str(data.get('dynamic_evidence') or '').strip()
        require(source,'Identify the independent stiffness and immersed mass measurements.')
        kd=value(data.get('dynamic_k_Nm'),.00001,10000,'dynamic stiffness')
        u=value(data.get('dynamic_u_Nm'),.0000001,kd,'stiffness uncertainty')
        upper=value(data.get('mass_upper_g'),canonical['mass_g']+canonical['mass_u_g'],100000,'effective mass upper bound')
        require(kd>u,'The dynamic stiffness interval must be positive.')
        canonical['dynamic_constraint']=dict(k=kd,k_uncertainty=u,dynamic_verified=True,
                                             mass_upper_kg=upper/1000,evidence=source)
    id='rig-'+identifier(canonical)[:24]
    with storage.connect() as db:
        db.execute('INSERT OR IGNORE INTO cal_setups VALUES(?,?)',(id,encode(canonical)))
        db.execute('INSERT OR IGNORE INTO apparatus VALUES(?,?,?,?,?,?,?,?,?)',(id,storage.now(),canonical['name'],
                   k,canonical['mass_kg'],canonical['radius_m'],canonical['vessel_mm'],id,canonical['evidence']))
    return dict(id=id,**setup(id))


def save(db,setup_id,kind,role,origin,natural,body,raw):
    hash=digest(raw)
    body=dict(body,setup=setup_id,kind=kind,role=role,origin=origin,raw_sha256=hash,
              raw_path='cal_files/'+hash,natural_key=natural)
    id=identifier(body)
    previous=db.execute('SELECT id FROM cal_records WHERE setup=? AND kind=? AND natural_key=?',
                        (setup_id,kind,natural)).fetchone()
    if previous:
        require(previous[0]==id,'An immutable record already uses that observation. Check source and role.')
        return id
    db.execute('INSERT OR IGNORE INTO cal_files VALUES(?,?)',(hash,raw))
    db.execute('INSERT INTO cal_records VALUES(?,?,?,?,?,?,?)',(id,setup_id,kind,role,origin,natural,encode(body)))
    return id


def records(id,kind=None):
    sql='SELECT id,body FROM cal_records WHERE setup=?'
    args=[id]
    if kind:
        sql+=' AND kind=?'
        args.append(kind)
    with storage.connect() as db:
        return [dict(json.loads(r['body']),id=r['id']) for r in db.execute(sql,args)]


def category(name):
    n=name.lower()
    if 'gy273_recovered' in n:return 'scalar survey'
    if 'master_measured_plus' in n:return 'mixed reconstructed path'
    if 'interpolated' in n or '_1mm' in n:return 'interpolated'
    if any(x in n for x in ('plan','template','suggested','recommended','validation_positions')):return 'planned'
    if any(x in n for x in ('synthetic','truth_','scenarios')):return 'synthetic'
    if any(x in n for x in ('unchanged','working_anchors','com3_v3')):return 'historical measured'
    return 'historical comparison'


def seed_history():
    with storage.connect() as db:
        if db.execute("SELECT count(*) FROM cal_records WHERE setup='archive' AND kind='source'").fetchone()[0]==len(library.CATALOG):
            return
        for m in library.CATALOG:
            raw=library.archive_bytes(m['id'])
            require(digest(raw)==m['id'],'Historical file hash changed.')
            columns=next(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))
            body=dict(filename=m['filename'],origins=m['origins'],columns=columns,rows=m['rows'],date=None,
                      units=columns,uncertainty=None,status='comparison',reference=m['title'])
            save(db,'archive','source','comparison',category(m['filename']),m['id'],body,raw)


def read_rows(raw,format,table='',metadata=None):
    require(0<len(raw)<=LIMIT,'Import limit is 8 MiB.')
    if format=='csv':
        reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
        rows=list(reader)
        columns=reader.fieldnames
    elif format=='json':
        data=json.loads(raw)
        if isinstance(data,dict) and metadata is not None:
            metadata.update({k:v for k,v in data.items() if k!='rows'})
        rows=data.get('rows') if isinstance(data,dict) else data
        require(isinstance(rows,list) and rows and all(isinstance(r,dict) for r in rows),'Expected a JSON array of records.')
        columns=list(rows[0])
    elif format=='sqlite':
        require(raw.startswith(b'SQLite format 3\0'),'Invalid SQLite header.')
        with sqlite3.connect(':memory:') as db:
            db.deserialize(raw)
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA query_only=ON')
            tables=[r[1] for r in db.execute('PRAGMA table_list') if r[2]=='table' and not r[1].startswith('sqlite_')]
            if not table:return [],[],tables
            require(table in tables,'Choose a regular table.')
            db.row_factory=sqlite3.Row
            cur=db.execute('SELECT * FROM "'+table.replace('"','""')+'" LIMIT 10001')
            columns=[c[0] for c in cur.description]
            rows=[dict(r) for r in cur]
    else:raise ValueError('Choose CSV, JSON or SQLite.')
    require(columns and len(rows)<=10000 and len(columns)<=120,'Empty schema or import exceeds preview limits.')
    require(all(all(isinstance(v,(str,int,float,bool,type(None))) for v in r.values()) for r in rows),'Import requires scalar columns.')
    return columns,rows,[]


def quantity(value,unit):
    import re
    match=re.fullmatch(r'\s*(?:±|\+/-)?\s*(\d+(?:\.\d+)?)\s*(?:'+unit+r')?\s*',str(value),re.I)
    return float(match[1]) if match else None


def check_ruler_metadata(row,setup_id,rig):
    """A declaration on the file or a row cannot override the selected measured setup."""
    declared={**rig,**rig.get('placement',{}),'setup':setup_id,'setup_id':setup_id,'apparatus':setup_id,
              'magnet_assembly':rig['magnet'],'sensor_range':rig['range'],'sensor_chip':rig['chip'],
              'odr_hz':quantity(rig['odr'],'Hz'),'range_gauss':quantity(rig['range'],'G|gauss')}
    for key in (row.keys() & declared.keys())-{'name','loads','fits'}:
        expected=declared[key]
        actual=row[key]
        if isinstance(expected,(float,int)):
            require(not isinstance(actual,bool) and actual is not None and float(actual)==expected,
                    'Ruler import conflicts with the selected setup at '+key+'.')
        else:
            require(actual==expected or (isinstance(actual,str) and actual.strip()==expected),
                    'Ruler import conflicts with the selected setup at '+key+'.')
    require(not any(row.get(k) for k in ('revision','profile_id','calibration_revision')),
            'Archive a previous calibration as comparison evidence.')


def import_data(data,commit=False):
    require(isinstance(data.get('content'),str) and len(data['content'])<=4*((LIMIT+2)//3),'Import limit is 8 MiB.')
    raw=base64.b64decode(data['content'],validate=True)
    metadata={}
    columns,rows,tables=read_rows(raw,data['format'],data.get('table',''),metadata)
    setup_id=data['setup']
    rig=setup(setup_id)
    sha=digest(raw)
    library_match=library.META.get(sha)
    role=data.get('role','comparison')
    require(role in ('comparison','training','validation','holdout'),'Invalid evidence role.')
    origin=data.get('origin','reported')
    require(origin in ('measured','reported','synthetic','reconstructed','planned'),'Choose evidence origin.')
    with storage.connect() as db:
        duplicate=bool(db.execute('SELECT 1 FROM cal_files WHERE hash=?',(sha,)).fetchone())
    qualified=origin=='measured' and role!='comparison' and not library_match
    expected={'z_mm',*AXES,'sd_bx','sd_by','sd_bz','z_u_mm','session','date'}
    schema_ok=expected<=set(columns)
    preview=dict(columns=columns,tables=tables,rows=len(rows),examples=rows[:3],sha256=sha,duplicate=duplicate,
                 historical_match=library_match and library_match['title'],ruler_schema=schema_ok)
    if not commit:return preview
    require(rows,'Choose a populated table.')
    source=Path(str(data['filename'])).name
    if qualified:
        require(schema_ok and data.get('attest') is True,'Confirm measured axial coordinates, units and provenance.')
        if metadata:check_ruler_metadata(metadata,setup_id,rig)
    body=dict(filename=source,columns=columns,rows=len(rows),date=data.get('date'),uncertainty=None,
              reference=data.get('reference',''),units=columns,status='archived')
    if library_match or not qualified:role='comparison'
    with storage.connect() as db:
        save(db,setup_id,'source',role,category(library_match['filename']) if library_match else origin,
             sha+'/'+data.get('table',''),body,raw)
        if qualified:
            require(not db.execute("SELECT 1 FROM cal_records WHERE kind='source' AND natural_key=? AND setup<>? AND role<>'comparison'",
                                   (sha+'/'+data.get('table',''),setup_id)).fetchone(),
                    'Source already assigned to another setup. Archive it for comparison only.')
            for index,r in enumerate(rows):
                require(isinstance(r['session'],str) and r['session'].strip(),'Missing ruler session.')
                day=date.fromisoformat(str(r['date'])).isoformat()
                check_ruler_metadata(r,setup_id,rig)
                require(all(float(r.get(k,0) or 0)==0 for k in ('x_mm','y_mm')),'Only axial ruler points qualify.')
                require(all(str(r.get(k,'measured')).lower() in ('measured','recorded','physical') for k in
                            ('origin','state','source_type')),'Derived row in measured import.')
                xyz=[value(r[k],-32768,32767,k) for k in AXES]
                sd=[value(r['sd_'+k[:2]],0,80,k) for k in AXES]
                point=dict(z=geometry.ruler_position(rig,float(r['z_mm'])),xyz=xyz,sd=sd,uncertainty=value(r['z_u_mm'],.001,10,'ruler uncertainty'),
                           session=r['session'].strip(),date=day,units='mm, counts',reference=data.get('reference',''),
                           source_row=index+1,status='diagnostic' if max(map(abs,xyz))>=18000 else 'eligible')
                natural=identifier([point['session'],point['date'],point['z'],xyz])
                save(db,setup_id,'point',role,origin,natural,point,raw)
    return dict(preview,saved=True)
