"""Calibration hub operations, backed by immutable evidence and explicit approval events."""
import json
import sqlite3
from functools import wraps

import numpy as np
from fastapi import APIRouter, HTTPException

from .. import geometry, library, storage
from ..device import DEVICE
from ..m2.registry import clean
from . import models, repository as repo, ruler, virtual
from .repository import require

router=APIRouter(prefix='/api/calibration-hub')

def version(id):
    with storage.connect() as db:
        r=db.execute('SELECT body FROM cal_versions WHERE id=?',(id,)).fetchone()
    require(r,'Unknown calibration revision.')
    body=json.loads(r[0])
    require(repo.identifier(body)==id,'Calibration revision checksum mismatch.')
    return body

def active(sid):
    with storage.connect() as db:
        return dict(db.execute('SELECT method,revision FROM cal_approvals WHERE setup=? ORDER BY seq',(sid,)).fetchall())

def approved_ruler(sid,revision):
    require(revision and revision==active(sid).get('ruler'),
            'Select the current approved ruler revision for this setup or use direct magnetic analysis.')
    v=version(revision)
    require(v['setup']==sid and v['method']=='ruler','Ruler revision belongs to another setup or method.')
    valid_now(v)
    return v

def overview(sid=''):
    repo.seed_history()
    with storage.connect() as db:
        rigs=[dict(id=key,name=g['name'],placement=g.get('placement'),description=geometry.describe(g.get('placement')))
              for key,body in db.execute('SELECT id,body FROM cal_setups ORDER BY rowid') for g in [json.loads(body)]]
        versions=[dict(id=r[0],method=r[1],created=r[2],passed=json.loads(r[3])['metrics']['passed'])
                  for r in db.execute('SELECT id,method,created,body FROM cal_versions WHERE setup=? ORDER BY rowid DESC',(sid,))]
        counts=dict(db.execute('SELECT kind,count(*) FROM cal_records WHERE setup=? GROUP BY kind',(sid,)).fetchall())
    campaigns=repo.records(sid,'campaign')
    return dict(setups=rigs,versions=versions,active=active(sid),counts=counts,campaigns=campaigns,
        ruler_sessions=ruler.sessions(repo.records(sid,'point')),ruler_choice=ruler.choice(sid),
        experiments=[{k:r[k] for k in ('id','label','kind','fluid','reference_source','apparatus','status')}
                     for r in storage.list_experiments() if r['apparatus']==sid],
        historical=[dict(id=m['id'],filename=m['filename'],rows=m['rows'],origin=repo.category(m['filename'])) for m in library.CATALOG],
        virtual_campaigns=virtual.CAMPAIGNS,property_specs=len(virtual.catalog()),
        physical_course={name:course(sid,name,campaigns) for name in ('water','glycerin','opaque oil')})

def course(sid,name,campaigns):
    groups=[g for g in campaigns if g['fluid'].strip().casefold()==name]
    tested=[t for t in repo.records(sid,'trial') if t['experiment'] in {g['experiment'] for g in groups}
            and t['quality'] and storage.get_trial(t['trial'])['accepted']]
    return dict(accepted_releases=len(tested),campaigns=len(groups),
                status='captured; inspect independent validation' if tested else 'physical test pending')

def inventory(sid,method):
    if method=='ruler':return repo.records(sid,'point')
    return models.groups_for(sid,method)

def inputs(items,method):
    return sorted(r['id'] for g in items for r in ([g] if method=='ruler' else [g,*g['rows']]))

def incomplete_holdouts(sid,method,items):
    if method=='ruler':return []
    complete={g['id'] for g in items}
    return sorted(g['id'] for g in repo.records(sid,'campaign')
                  if g['role'] in ('holdout','validation') and g['id'] not in complete)

def compare_on(model,items,method):
    result=[]
    for g in items:
        if g['role'] not in ('validation','holdout'):continue
        try:
            if method=='ruler':
                estimate=models.position(model,g['xyz'],check=True)['z_mm']
                error=estimate-g['z']
            else:
                estimate=models.predict(model,method,g['rows'])['candidate_cP']
                error=estimate/g['mu']-1
            result.append(dict(id=g['id'],error=error))
        except ValueError as exc:result.append(dict(id=g['id'],reason=str(exc)))
    return result

def build(sid,method,training_session=None):
    require(method in models.METHODS,'Unknown calibration method.')
    rig=repo.setup(sid)
    items=inventory(sid,method)
    scope=None
    if method=='ruler':
        items,scope=ruler.select(sid,rig,items,training_session)
    ids=inputs(items,method)
    incomplete=incomplete_holdouts(sid,method,items)
    with storage.connect() as db:
        row=db.execute('SELECT id FROM cal_versions WHERE setup=? AND method=? ORDER BY rowid DESC LIMIT 1',(sid,method)).fetchone()
    parent=row[0] if row else None
    if parent:
        prior=version(parent)
        if prior.get('ruler_scope')==scope and prior['inputs']==ids and prior['metrics']['incomplete_holdouts']==incomplete:
            return dict(id=parent,**prior)
    m,metrics=models.ruler_revision(items) if method=='ruler' else models.build_fluid(items,rig,method)
    metrics['incomplete_holdouts']=incomplete
    if incomplete:metrics['passed']=False
    previous=active(sid).get(method) or parent
    baseline=compare_on(version(previous)['model'],items,method) if previous else []
    body=clean(dict(schema='VibraSense-M3.1',setup=sid,method=method,parent=parent,inputs=ids,
              training=sorted(g['id'] for g in items if g['role']=='training'),
              held=sorted(g['id'] for g in items if g['role'] in ('validation','holdout')),
              model=m,metrics=metrics,comparison=dict(previous=previous,previous_errors=baseline,
              candidate_errors=compare_on(m,items,method),units='mm' if method=='ruler' else 'relative bias')))
    if scope:body['ruler_scope']=scope
    if 'placement' in rig:
        body['placement']=rig['placement']
    id=repo.identifier(body)
    with storage.connect() as db:
        db.execute('INSERT OR IGNORE INTO cal_versions VALUES(?,?,?,?,?)',(id,sid,method,storage.now(),repo.encode(body)))
    return dict(id=id,**body)

def valid_now(v):
    sid=v['setup']
    rig=repo.setup(sid)
    items=inventory(sid,v['method'])
    if v['method']=='ruler':return ruler.current(v,rig,items)
    require(not incomplete_holdouts(sid,v['method'],items),'A registered holdout lacks qualifying releases.')
    require(set(v['inputs'])<=set(inputs(items,v['method'])),'Evidence changed or a trial was rejected.')
    train=[g for g in items if g['id'] in v['training']]
    for g in items:
        if g['role'] in ('holdout','validation'):
            require(all(g['fluid']!=t['fluid'] and g['day']!=t['day'] and
                        g['batch'].casefold()!=t['batch'].casefold() for t in train),'Holdout identity, batch or day overlaps training.')
    checks=compare_on(v['model'],items,v['method'])
    require(checks and all(abs(c.get('error',1e6))<=.10 for c in checks),'Independent check failed. Review the revision.')
    return items

def improved(previous,current):
    """Require better absolute bias on the same independent checks, without losing coverage."""
    def errors(rows):
        return {r['id']:abs(r['error']) for r in rows if 'error' in r}
    before,after=errors(previous),errors(current)
    if not after or len(after)!=len(current) or not before.keys()<=after.keys():
        return False
    if not before:
        return True
    return sum(after[k] for k in before)<sum(before.values()) and max(after[k] for k in before)<=max(before.values())


def approve(data):
    v=version(data['revision'])
    require(v['setup']==data['setup'] and data.get('approve') is True,'Confirm the measured setup and approval.')
    require(v['metrics']['passed'],'Independent validation gates failed.')
    items=valid_now(v)
    prior=active(v['setup']).get(v['method'])
    if prior and prior!=data['revision'] and v['method']!='ruler':
        with storage.connect() as db:
            rollback=db.execute('SELECT 1 FROM cal_approvals WHERE setup=? AND method=? AND revision=?',
                                (v['setup'],v['method'],data['revision'])).fetchone()
        if not rollback:
            old=version(prior)
            require(not set(old['training']).intersection(v['held']),'A comparison holdout trained the previous model.')
            require(improved(compare_on(old['model'],items,v['method']),compare_on(v['model'],items,v['method'])),
                    'Keep the current calibration. Independent mean error must fall without increasing worst error.')
    # New holdouts can carry new fluid, batch or day information. Fit a reviewed candidate first.
    require(v['held']==sorted(g['id'] for g in items if g['role'] in ('validation','holdout')),
            'New validation evidence. Build a candidate with the current holdouts.')
    with storage.connect() as db:
        db.execute('INSERT INTO cal_approvals(setup,method,revision,created) VALUES(?,?,?,?)',
                   (data['setup'],v['method'],data['revision'],storage.now()))
    return dict(active=data['revision'],method=v['method'])

def archive_bundle(data):
    if 'bundle_json' in data:
        text=data['bundle_json']
        require(isinstance(text,str) and len(text.encode())<=2_000_000,'Choose a JSON bundle up to 2 MB.')
        bundle=json.loads(text)
    else:
        bundle=data['bundle']
    v=bundle['payload']
    sha=repo.identifier(v)
    require(len(repo.encode(v))<2_000_000 and sha==bundle['sha256'] and
            v['schema']=='VibraSense-M3.1' and v['method'] in models.METHODS,'Invalid calibration bundle.')
    sid=data['setup']
    repo.setup(sid)
    require(v['setup']==sid,'Bundle belongs to another setup.')
    raw=repo.encode(v).encode()
    with storage.connect() as db:
        repo.save(db,sid,'bundle','comparison','external model',sha,{'status':'comparison','reference':sha},raw)
    return dict(sha256=sha,status='Archived for comparison. Activation requires a locally built and tested revision.')

def capture_point(d):
    rig=repo.setup(d['setup'])
    role=d['role']
    require(role in ('training','holdout','validation') and d.get('session','').strip(),'Choose role and session.')
    z=geometry.ruler_position(rig,float(d['z']))
    u=repo.value(d['uncertainty'],.001,10,'ruler uncertainty')
    snap=DEVICE.snapshot(12)
    require(snap['source']=='physical' and snap['firmware']==rig['firmware'],'Use a connected physical device with matching firmware.')
    ruler.check_sensor(rig,snap.get('magnetometer'))
    date=storage.now()
    point=dict(z=z,uncertainty=u,session=d['session'].strip(),date=date,xyz=snap['xyz'],sd=snap['sd'],
               units='mm, counts',reference='operator ruler',status='diagnostic' if snap.get('strong_field') else 'eligible')
    with storage.connect() as db:
        id=repo.save(db,d['setup'],'point',role,'measured',repo.identifier([date,snap['samples']]),point,repo.encode(snap).encode())
    return dict(id=id,**point)

def historical(d,transfer=False):
    sid=d['setup']
    rig=repo.setup(sid)
    require('placement' not in rig,'Archived ruler origins are unverified. Use signed measurements on this setup.')
    axis={r['z']:[r[k] for k in ('bx','by','bz')] for r in library.measured_vectors(d['dataset'])}
    current=[r for r in repo.records(sid,'point') if r['origin']=='measured' and r.get('status')!='diagnostic']
    items=[r for r in current if r['z'] in axis]
    train=[r for r in items if r['role']=='training']
    # Reserve final holdout coordinates for testing the complete ruler revision.
    hold=[r for r in items if r['role']=='validation' and r['z'] not in {t['z'] for t in train}
          and r['session'] not in {t['session'] for t in train}]
    require(len({r['z'] for r in train})>=3,'Measure at least three overlapping training positions.')
    x=np.array([axis[r['z']] for r in train])
    y=np.array([r['xyz'] for r in train])
    require(np.all(np.ptp(x,axis=0)>0),'An archive axis has insufficient variation.')
    fits=[np.polyfit(a,b,1) for a,b in zip(x.T,y.T)]
    gain,offset=np.array(fits).T
    residual=[float(np.linalg.norm(gain*axis[r['z']]+offset-r['xyz'])) for r in hold]
    fit_rows=[r['id'] for r in train+hold]
    aligned=bool(len(set(r['z'] for r in hold))>=2 and np.ptp([r['z'] for r in hold])>=10 and
                 np.all((gain>=.5)&(gain<=2)) and all(err<=max(10.,3*np.linalg.norm(r['sd'])) for r,err in zip(hold,residual)))
    bounds=[min(r['z'] for r in hold),max(r['z'] for r in hold)] if hold else []
    used={r['z'] for r in current}
    proposals=[z for z in axis if aligned and bounds[0]<z<bounds[1] and min(abs(z-u) for u in used)>=.5]
    result=dict(gain=gain,offset_counts=offset,overlap=len(items),withheld_residual_counts=residual,
                transferable=aligned,available_positions_mm=sorted(proposals),validation_bounds_mm=bounds,
                interpretation='Transfer requires independent validation positions and explicit geometry confirmation. Final holdouts are reserved.')
    if transfer:
        require(aligned and proposals and d.get('confirm') is True,'Verify geometry, overlapping vectors and independent validation span first.')
        require(repo.category(library.META[d['dataset']]['filename'])=='historical measured','Select an original measured session.')
        raw=library.archive_bytes(d['dataset'])
        align_id=repo.identifier([d['dataset'],sorted(fit_rows)])
        with storage.connect() as db:
            for z in proposals:
                point=dict(z=z,xyz=(gain*axis[z]+offset).tolist(),sd=np.maximum(1,np.max([r['sd'] for r in hold],axis=0)+max(residual)).tolist(),
                           uncertainty=max(r['uncertainty'] for r in hold),session=align_id,date=max(r['date'] for r in hold),
                           units='mm, counts',reference=d['dataset'],alignment_inputs=sorted(fit_rows),gain=gain.tolist(),offset=offset.tolist(),
                           original_xyz=axis[z],status='transformed historical observation')
                repo.save(db,sid,'point','training','verified historical transformation',repo.identifier([d['dataset'],z]),point,raw)
        result['interpretation']=str(len(proposals))+' transformed positions archived separately for comparison only.'
    return clean(result)

def evaluate(d):
    sid=d['setup']
    rig=repo.setup(sid)
    method=d['method']
    require(method in ('bank','continuous','empirical'),'Choose a fluid model.')
    rev=active(sid).get(method)
    ids=d['experiments']
    require(isinstance(ids,list) and ids and len(set(ids))==len(ids),'Choose one or more distinct sample conditions.')
    campaigns=repo.records(sid,'campaign')
    selected=[g for g in campaigns if g['experiment'] in ids]
    require(len(selected)==len(ids) and all(g['role']=='diagnostic' and g['kind_label'] in ('blind','unknown') for g in selected),
            'Register each unknown or blind condition as diagnostic before inference.')
    require(len({(g['fluid'].casefold(),g['batch'].casefold(),g['date'][:10]) for g in selected})==1
            and (len(ids)==1 or selected[0]['batch'].strip()),'Paired strokes require the same sample, batch and day.')
    rows=[r for r in repo.records(sid,'trial') if r['experiment'] in ids]
    detail=[dict(id=r['trial'],reason=r['reason'],flags=r['flags'],repaired_values=r['repairs'],frequency_Hz=storage.get_trial(r['trial'])['features'].get('frequency_hz'),
                 period_s=storage.get_trial(r['trial'])['features'].get('period_s')) for r in rows]
    try:
        require(rev,'Approve a validated setup-specific revision first.')
        v=version(rev)
        valid_now(v)
        usable=[r for r in rows if r['quality'] and r['density_u'] and storage.get_trial(r['trial'])['accepted']
                and (r['vector'] is not None if method=='empirical' else r['wave'] is not None)]
        require(all(sum(r['experiment']==g['experiment'] for r in usable)>=g['target'] for g in selected),
                'Acquire five qualified releases per sample condition.')
        require(np.ptp([r['temperature'] for r in usable])<=.5 and len({r['density'] for r in usable})==1,
                'Use one density and temperatures within 0.5 °C for joint inference.')
        require(len({r['raw_sha256'] for r in usable})==len(usable),'Repeated raw data cannot count as independent releases.')
        version_inputs=set(v['inputs'])
        references={r['raw_sha256'] for r in repo.records(sid,'trial') if r['id'] in version_inputs}
        require(references.isdisjoint(r['raw_sha256'] for r in usable),'Sample capture also occurs in the reference campaign.')
        require(len({r['date'][:10] for r in usable})==1,'Paired observations must be acquired on the same day.')
        result=models.predict(v['model'],method,usable)
        cp=result['candidate_cP']
        out=dict(candidate_cP=cp,revision=rev,releases=len(usable),status='research candidate',diagnostics=detail)
        if method!='empirical':
            out.update({k:result[k] for k in ('bands_cP','boundary','range_cP','minimum')})
            out['reason']='Conditional compatibility range. Review boundary contact, distinct bands and model mismatch.'
            return clean(out)
        unc=models.interval(v['model'],usable,cp)
        out.update(unc)
        holds=[g for g in v['metrics']['checks'] if g['role']=='holdout']
        dry=any(t['quality'] and storage.get_trial(t['trial'])['accepted'] for t in repo.records(sid,'trial')
                if t['experiment'] in {g['experiment'] for g in campaigns if g['kind_label']=='air'})
        independent=len({h['fluid'] for h in holds})>=2 and any(g['kind_label']=='blind' and g['id'] in v['held'] for g in campaigns)
        within=(v['model']['domain']['mu'][0]<=unc['interval_cP'][0] and unc['interval_cP'][1]<=v['model']['domain']['mu'][1])
        adequate=(dry and independent and within and not any(r['repairs'] for r in usable)
                  and unc['relative_u']<=.05 and unc['repeat_log_sd']<=.05)
        for other,id in active(sid).items():
            if other not in ('bank','continuous'):continue
            try:
                alt=version(id)
                valid_now(alt)
                alt_result=models.predict(alt['model'],other,usable)
                if abs(alt_result['candidate_cP']/cp-1)>.10:adequate=False
            except (ValueError,TypeError):adequate=False
        out['status']='validated physical measurement' if adequate else 'diagnostic estimate'
        out['reason']='Independent gates passed within the measured domain.' if adequate else 'Check dry baseline, independent blind coverage, repeatability, uncertainty and method agreement.'
        return clean(out)
    except ValueError as exc:return dict(status='WITHHOLD / RETEST',reason=str(exc),diagnostics=detail)

def operation(name,d):
    if name=='setup':return repo.measured_setup(d)
    if name in ('preview','import'):return repo.import_data(d,name=='import')
    if name=='point':return capture_point(d)
    if name=='register':return models.register_run(d)
    if name=='build':
        from ..capacity import heavy
        with heavy():
            return build(d['setup'],d['method'],d.get('training_session'))
    if name=='approve':return approve(d)
    if name=='report':return version(d['revision'])
    if name=='export':
        v=version(d['revision'])
        return dict(payload=v,sha256=repo.identifier(v))
    if name=='bundle':return archive_bundle(d)
    if name in ('history','transfer'):return historical(d,name=='transfer')
    if name=='infer':return evaluate(d)
    if name=='position':
        rig=repo.setup(d['setup'])
        id=d.get('revision')
        if 'placement' not in rig and id is None:id=active(d['setup']).get('ruler')
        v=approved_ruler(d['setup'],id)
        if d.get('live') is True:
            status=DEVICE.state()
            require('placement' in rig and status['connected'] and not status['demo'] and
                    status['sensor_state']=='ready' and not status['status_stale'] and
                    status['identity']['firmware']==rig['firmware'],
                    'A fresh physical reading and matching signed setup are required.')
            ruler.check_sensor(rig,status['identity'].get('magnetometer'))
            xyz=status['device']['xyz']
        else:xyz=d['xyz']
        result=models.position(v['model'],xyz)
        geometry.ruler_position(rig,result['z_mm'])
        if 'placement' in rig:
            result['coordinate']=geometry.AXIS
        return dict(result,revision=id,setup=d['setup'],training_session=v['ruler_scope']['training_session'],
                    uncertainty_mm=v['model']['uncertainty_mm'],applicable_mm=v['model']['applicable_mm'],
                    inverse_reliable=v['model']['inverse_reliable'],warning=v['metrics']['warning'],
                    heldout_max_error_mm=max(abs(r['error_mm']) for r in v['metrics']['checks']))
    if name=='design':
        id=active(d['setup']).get('bank')
        result=virtual.design(repo.setup(d['setup']),d['density'],d['target'],version(id)['model'] if id else None)
        levels=sorted({g['mu'] for g in models.groups_for(d['setup'],'bank') if g['role']=='training'})
        if len(levels)>=2:
            # In log viscosity the midpoint bisects the widest unobserved interval.
            a,b=max(zip(levels,levels[1:]),key=lambda pair:np.log(pair[1]/pair[0]))
            result['next_reference_cP']=float(np.sqrt(a*b))
            result['reason']='An independently certified intermediate standard would halve the largest log-viscosity gap.'
        else:result['reason']='Start with independent low, intermediate and high reference property levels.'
        return result
    if name=='catalog':
        q=str(d.get('query','')).casefold()
        matches=[r for r in virtual.catalog().values() if q in ' '.join(r.values()).casefold()]
        return dict(total=len(matches),properties=matches[:20],origin='Virtual property specifications')
    if name=='water':
        from engines.v6.analysis_v5 import water_props
        t=repo.value(d['temperature'],10,40,'water temperature in the supported 10–40 °C interval')
        mu,rho=water_props(t)
        return dict(reference_cP=mu,correlation_density_kgm3=rho,temperature_C=t,
                    source='Cheng viscosity and Volk–Kahler density, packaged V5 water correlation. Independently measure sample density.')
    raise ValueError('Unknown operation.')

def guarded(fn):
    @wraps(fn)
    def run(*args,**kwargs):
        try:return clean(fn(*args,**kwargs))
        except (ValueError,KeyError,TypeError,sqlite3.DatabaseError,RuntimeError,OSError,OverflowError) as exc:
            raise HTTPException(400,detail=str(exc))
    return run

@router.get('')
@guarded
def state(setup:str=''):
    return overview(setup)

@router.post('/{name}')
@guarded
def action(name:str,d:dict):
    result=operation(name,d)
    if name in ('infer','design'):
        from ..m5.sources import remember
        return remember(name,d,clean(result))
    return result
