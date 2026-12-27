"""Provenance-aware magnetic calibration library, with separate physical configurations."""
from __future__ import annotations
import csv,io,zipfile,json,math,uuid,statistics,hashlib
from pathlib import Path
from . import storage
from engines.v4.v6_position import ArchiveModel
ROOT=Path(__file__).resolve().parents[1]
CATALOG=json.loads((ROOT/'calibrations'/'library.json').read_text(encoding='utf-8'))
META={m['id']:m for m in CATALOG}

def archive_bytes(dataset):
    if dataset not in META:raise ValueError('Unknown calibration data file.')
    try:
        with zipfile.ZipFile(ROOT/'calibrations'/'library.zip') as z:
            return z.read(dataset+'.csv')
    except (KeyError,zipfile.BadZipFile) as exc:
        raise ValueError('Missing or damaged calibration source.') from exc

def preview(dataset,limit=80):
    from . import historical_evidence
    raw=archive_bytes(dataset); f=io.StringIO(raw.decode('utf-8-sig',errors='replace'))
    evidence=historical_evidence.dataset(dataset,raw)
    reader=csv.DictReader(f)
    catalog=dict(META[dataset],category=classify(META[dataset]))
    return {'catalog':catalog,'evidence':evidence,'columns':reader.fieldnames,'rows':[r for i,r in enumerate(reader) if i<limit]}

def list_datasets():
    return [dict(m,category=classify(m)) for m in CATALOG]

def classify(meta):
    title=(meta['title']+' '+meta.get('kind','')+' '+meta['filename']).lower()
    if any(s in title for s in ('plan','proposal','predicted','interpolated','synthetic','model-generated','fill')):return 'planned_or_modelled'
    if 'index' in title or 'all_sessions' in title:return 'index_or_duplicate'
    if 'measured' in title or 'anchor' in title or 'calibration dump' in title or 'recorded' in title:return 'measured'
    return 'context_or_evidence'

def measured_vectors(dataset):
    m=META.get(dataset)
    if not m:raise ValueError('Unknown data source')
    if classify(m)!='measured':raise ValueError('Only measured source sessions can provide ruler anchors; plans and indexes cannot.')
    reader=csv.DictReader(io.StringIO(archive_bytes(dataset).decode('utf-8-sig',errors='replace')))
    records=[]
    for r in reader:
        try:
            z=float(r['z_mm']); bx=float(r['bx_raw']); by=float(r['by_raw']); bz=float(r['bz_raw'])
            x=float(r.get('x_mm',0) or 0);y=float(r.get('y_mm',0) or 0)
        except (ValueError,KeyError,TypeError):continue
        if not all(map(math.isfinite,[z,bx,by,bz,x,y])) or abs(x)>1e-5 or abs(y)>1e-5:continue
        if str(r.get('state','')).lower() in ('interpolated','generated','simulated'):continue
        records.append({'z':z,'bx':bx,'by':by,'bz':bz,'source':m['filename'],'sd':[r.get('sd_bx'),r.get('sd_by'),r.get('sd_bz')]})
    return records

def compare_datasets(a,b):
    """Cross-session vector disagreement at overlapping axial coordinates; not proof of compatibility."""
    va=measured_vectors(a);vb=measured_vectors(b)
    byz=lambda ss:{round(q['z'],3):q for q in ss}
    aa=byz(va);bb=byz(vb);same=sorted(aa.keys() & bb.keys());diff=[]
    for z in same:
        q,p=aa[z],bb[z]; diff.append({'z_mm':z,'delta_counts':round(math.sqrt(sum((q[k]-p[k])**2 for k in ('bx','by','bz'))),2)})
    return {'first':a,'second':b,'overlap':len(same),'differences':diff[:150],
            'median_difference_counts':statistics.median([d['delta_counts'] for d in diff]) if diff else None,
            'conclusion':('No overlapping axial ruler positions; a new overlap check is needed.' if not same else
                          'Large vector discrepancy; treat as different geometries.' if statistics.median([d['delta_counts'] for d in diff])>350 else
                          'Overlapping positions are similar, but independent ruler and geometry validation is still required.'),
            'can_merge_automatically':False}

def profiles():return storage.list_profiles()

def profile(id=None):return storage.get_profile(id)

def create_profile_from_dataset(dataset,geometry,name=None):
    vv=measured_vectors(dataset)
    dedup={a['z']:a for a in vv};anchors=[dedup[z] for z in sorted(dedup)]
    if len(anchors)<3:raise ValueError('At least three distinct axial measured anchors are needed.')
    # Profile import is possible, but never active or physically verified by source data alone.
    key=str(uuid.uuid4());m=META[dataset]
    with storage.connect() as db:
        db.execute('INSERT INTO position_profiles(id,name,created,geometry,parent_id,source,anchors,active,verified,notes) VALUES(?,?,?,?,?,?,?,?,?,?)',
         (key,name or m['title'],storage.now(),geometry,None,m['filename'],json.dumps(anchors),0,0,'Archive import; requires physical geometry and withheld ruler verification.'))
        storage.audit(db,'operator','import_profile',f'{dataset} {geometry}')
    return profile(key)

def new_observation(profile_id,z,xyz,sd,role='candidate',geometry=None,source='current ESP32'):
    old=profile(profile_id)
    if not old:raise ValueError('Choose an existing calibration profile.')
    if geometry is None:geometry=old['geometry']
    if geometry != old['geometry']:raise ValueError('Geometry differs from the selected profile. Create a separate session first.')
    z=float(z);xyz=[float(v) for v in xyz];sd=[float(v) for v in sd]
    if not 0<=z<=300 or len(xyz)!=3 or len(sd)!=3 or not all(map(math.isfinite,[z,*xyz,*sd])) or any(v<0 for v in sd):raise ValueError('Invalid measured coordinate, field, or noise.')
    if role not in ('candidate','verification'):raise ValueError('Choose candidate or independent verification.')
    pid=str(uuid.uuid4()); obs={'id':pid,'z':z,'xyz':xyz,'sd':sd,'source':source,'role':role,'geometry':geometry,'created':storage.now()}
    verification={'status':'outside_model_envelope'} if max(map(abs,xyz))>=18000 else {}
    if role=='verification':
        # A point used for fitting cannot also be counted as independent validation.
        independent=all(abs(z-float(a['z']))>=0.5 for a in old['anchors'])
        result=solve(profile_id,xyz)
        if result['z_mm'] is not None:
            err=result['z_mm']-z
            verification={'predicted_mm':result['z_mm'],'error_mm':err,
                          'absolute_error_mm':abs(err),'independent':independent,
                          'passed_2mm':bool(independent and abs(err)<=2)}
            if not independent:
                verification['reason']='This ruler position is a training anchor. Choose a withheld position between anchors.'
        else:
            verification={'status':'not_estimated','reason':result['reason'],'independent':independent,'passed_2mm':False}
    with storage.connect() as db:
        db.execute('INSERT INTO ruler_points(id,profile_id,created,z_mm,xyz,sd,source,role,geometry,verification) VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (pid,profile_id,obs['created'],z,json.dumps(xyz),json.dumps(sd),source,role,geometry,json.dumps(verification)))
        storage.audit(db,'operator','ruler_observation',f'{profile_id} {z} mm {role}')
    obs['verification']=verification
    return obs

def list_observations(profile_id):
    with storage.connect() as db:out=storage.rows(db,'SELECT * FROM ruler_points WHERE profile_id=? ORDER BY z_mm,created',(profile_id,))
    for d in out:
        for k in ('xyz','sd','verification'):d[k]=json.loads(d[k])
    return out

def build_candidate(base_id,chosen_ids,name=None):
    base=profile(base_id)
    if not base:raise ValueError('No profile')
    picked=[p for p in list_observations(base_id) if p['id'] in chosen_ids and p['role']=='candidate']
    if not picked:raise ValueError('Capture a new candidate anchor first.')
    if any(max(map(abs,p['xyz']))>=18000 for p in picked):
        raise ValueError('Strong ruler points are archived for review. Verify linearity before fitting.')
    anchors=[dict(a) for a in base['anchors']]
    for p in picked:
        anchors=[a for a in anchors if abs(a['z']-p['z_mm'])>0.01]
        anchors.append(dict(z=p['z_mm'],bx=p['xyz'][0],by=p['xyz'][1],bz=p['xyz'][2],source=p['source']))
    anchors.sort(key=lambda x:x['z'])
    cid=str(uuid.uuid4());
    with storage.connect() as db:
        db.execute('INSERT INTO position_profiles(id,name,created,geometry,parent_id,source,anchors,active,verified,notes) VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (cid,name or 'Candidate revision of '+base['name'],storage.now(),base['geometry'],base_id,'measured incremental revision',json.dumps(anchors),0,0,'Candidate revision; all prior points preserved. Verify at withheld positions before activation.'))
        storage.audit(db,'operator','create_revision',f'{base_id} -> {cid}')
    return profile(cid)

def activate(profile_id,ack_geometry=False):
    p=profile(profile_id)
    if not p:raise ValueError('Profile not found.')
    checks=[r for r in list_observations(profile_id)
            if r['role']=='verification' and r['verification'].get('passed_2mm')
            and r['verification'].get('independent')]
    if not ack_geometry:raise ValueError('Confirm the current apparatus has the same magnetic geometry as this profile.')
    positions=sorted(set(float(q['z_mm']) for q in checks))
    if len(positions)<2:
        raise ValueError('At least two ruler checks WITHHELD from the fitted anchors, within 2 mm error, are needed.')
    anchor_z=[float(a['z']) for a in p['anchors']]
    required_span=min(10.,max(3.,(max(anchor_z)-min(anchor_z))*.15))
    if positions[-1]-positions[0]<required_span:
        raise ValueError(f'Spread withheld ruler checks across at least {required_span:.1f} mm of the range.')
    with storage.connect() as db:
        db.execute('UPDATE position_profiles SET active=0')
        db.execute('UPDATE position_profiles SET active=1,verified=1 WHERE id=?',(profile_id,))
        storage.audit(db,'operator','activate_profile',profile_id)
    return profile(profile_id)

def solve(profile_id,xyz):
    if not profile_id:
        return {'z_mm':None,'reason':'Choose an explicit historical profile for comparison only.','residual':None}
    try:
        xyz=[float(q) for q in xyz]
        if len(xyz)!=3 or not all(math.isfinite(q) for q in xyz):
            return {'z_mm':None,'reason':'Invalid magnetic field vector','residual':None}
        if max(abs(q) for q in xyz)>=18000:
            return {'z_mm':None,'reason':'Strong field outside the historical position model envelope','residual':None}
    except (TypeError,ValueError,OverflowError):
        return {'z_mm':None,'reason':'Invalid magnetic field vector','residual':None}
    p=profile(profile_id)
    if not p:return {'z_mm':None,'reason':'No active ruler profile','residual':None}
    anchors=sorted(p['anchors'],key=lambda a:a['z'])
    if len(anchors)<2:return {'z_mm':None,'reason':'Too few measured anchors','residual':None}
    if p['id']=='historic-v6' or (p['parent_id']=='historic-v6'):
        try:
            model=ArchiveModel([dict(z_mm=a['z'],bx_raw=a['bx'],by_raw=a['by'],bz_raw=a['bz']) for a in anchors]);z,res,reason=model.solve(xyz)
        except (ValueError,IndexError,ZeroDivisionError,TypeError) as e:return {'z_mm':None,'reason':str(e),'residual':None}
    else:
        # Signed-vector segment interpolation: do not claim unique XYZ pose.
        best=None
        for a,b in zip(anchors,anchors[1:]):
            diff=[b[q]-a[q] for q in ('bx','by','bz')];den=sum(t*t for t in diff)
            if den<1:continue
            fraction=max(0,min(1,sum((xyz[j]-a[q])*diff[j] for j,q in enumerate(('bx','by','bz')))/den))
            fitted=[a[q]+fraction*diff[j] for j,q in enumerate(('bx','by','bz'))]
            error=math.sqrt(sum((xyz[j]-fitted[j])**2 for j in range(3)))
            item=(error,a['z']+fraction*(b['z']-a['z']))
            if best is None or item<best:best=item
        if best is None:return {'z_mm':None,'reason':'Degenerate calibration vectors','residual':None}
        res,z=best;reason='Within multiaxis axial interpolation' if res<250 else 'Field mismatch; changed geometry or lateral motion'
        if res>=250:z=None
    if z is not None and not anchors[0]['z']<=z<=anchors[-1]['z']:
        return {'z_mm':None,'reason':'Outside measured ruler range','residual':res}
    if z is not None and not p['verified']:reason+=' · NOT ruler-verified on current hardware'
    return {'z_mm':float(z) if z is not None else None,'reason':'Legacy comparison only. '+reason,
            'measurement_eligible':False,'residual':float(res) if res is not None else None,
            'range':[anchors[0]['z'],anchors[-1]['z']],'profile':p['id'],'verified':bool(p['verified'])}

def recommend(profile_id):
    p=profile(profile_id)
    if not p:return []
    z=sorted(set(a['z'] for a in p['anchors']))
    gaps=sorted([(b-a,(a+b)/2) for a,b in zip(z,z[1:])],reverse=True)
    verify=[r['z_mm'] for r in list_observations(profile_id) if r['role']=='verification']
    return [{'mm':round(mid,1),'why':'Largest unverified interpolation gap' if all(abs(mid-q)>5 for q in verify) else 'Check repeatability'} for gap,mid in gaps[:4]]


def rank_archives_at_known_ruler_z(z_mm, xyz, sd=None):
    """Compare EVERY independent measured axial session at one physically known ruler Z.

    Results are only suggestions: one matching magnetic vector cannot certify a
    complete calibration curve, magnet orientation, or unique 3-D target pose.
    Never blend sources or change the active model automatically.
    """
    z=float(z_mm)
    obs=[float(v) for v in xyz]
    sd=[float(v) for v in (sd if sd is not None else [0,0,0])]
    if len(obs)!=3 or len(sd)!=3 or not all(math.isfinite(v) for v in [z,*obs,*sd]):
        raise ValueError('Enter a finite known ruler Z, three measured axes and their noise values.')
    if not 0<=z<=300 or any(v<0 for v in sd):
        raise ValueError('Ruler coordinate must be 0–300 mm; noise cannot be negative.')
    scored=[]
    for item in CATALOG:
        if classify(item)!='measured':continue
        records=measured_vectors(item['id'])
        # Historical duplicate exports are not extra independent evidence.
        uniq={float(v['z']):(v['bx'],v['by'],v['bz']) for v in records}
        keys=sorted(uniq)
        if len(keys)<2 or not keys[0]<=z<=keys[-1]:continue
        if z in uniq:
            pred=list(uniq[z]);basis='observed anchor';gap=0
        else:
            adjacent=next(((a,b) for a,b in zip(keys,keys[1:]) if a<z<b),None)
            if adjacent is None:continue
            a,b=adjacent;f=(z-a)/(b-a);pred=[uniq[a][i]+f*(uniq[b][i]-uniq[a][i]) for i in range(3)];basis='interpolated between recorded positions';gap=b-a
        diff=math.sqrt(sum((pred[i]-obs[i])**2 for i in range(3)))
        # Suggested check, not a rigorous probability or calibrated uncertainty.
        norm=max(100.,math.sqrt(sum(v*v for v in sd)))
        scored.append({'dataset_id':item['id'],'name':item['title'],'source_file':item['filename'],
                       'ruler_z_mm':z,'expected_vector_counts':[round(x,2) for x in pred],
                       'measured_vector_counts':obs,'disagreement_counts':round(diff,2),
                       'noise_scaled_disagreement':round(diff/norm,2),'source_span_mm':[keys[0],keys[-1]],
                       'source_points':len(keys),'basis':basis,'interpolation_gap_mm':gap,
                       'possible_match':diff<max(300.,5*math.sqrt(sum(v*v for v in sd))),
                       'warning':'One matching point does not establish compatible geometry; use withheld ruler verification.'})
    scored.sort(key=lambda x:(x['disagreement_counts'],x['interpolation_gap_mm']))
    return {'ruler_z_mm':z,'evaluated_independent_source_files':len(scored),
            'ranked_sources':scored[:30],
            'interpretation':'Evidence-based source comparison, never an automatic merge or verified distance model.',
            'required_next_step':'Compare at two or more additional ruler points with unchanged magnet/sensor geometry.'}
