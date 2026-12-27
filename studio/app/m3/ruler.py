"""Scope and evidence rules shared by the hub, acquisition and buffered analysis."""
import json

from .. import library, storage
from . import repository as repo
from .repository import quantity, require


def session(point):
    return dict(date=point['date'][:10], name=point['session'].strip())


def sessions(points):
    groups={}
    for p in points:
        if p['origin']=='measured' and p['role']=='training':
            key=repo.identifier(session(p))
            groups.setdefault(key,dict(id=key,**session(p),count=0))['count']+=1
    return list(groups.values())


def scope(rig,group):
    return dict(training_session={k:group[k] for k in ('id','name','date')},
                setup_sha256=repo.identifier(rig),signed='placement' in rig,
                hardware={k:rig[k] for k in ('chip','range','odr','firmware','mount','orientation','magnet','spring','evidence')},
                dimensions={k:v for k,v in rig.items() if k.endswith('_mm')})


def select(sid,rig,points,training_session=None):
    """Fit one session. Include every measured challenge, never a transformed anchor."""
    groups=sessions(points)
    if training_session is None:
        require(len(groups)==1,'Select one dated training session with measured ruler points.')
        group=groups[0]
    else:
        group=next((g for g in groups if g['id']==training_session),None)
        require(group,'Choose a training session for this setup.')
    selected=[p for p in points if p['origin']=='measured' and
              (p['role'] in ('validation','holdout') or
               (p['role']=='training' and repo.identifier(session(p))==group['id']))]
    with storage.connect() as db:
        for p in selected:
            require(p['setup']==sid and p['kind']=='point' and
                    repo.identifier({k:v for k,v in p.items() if k!='id'})==p['id'],
                    'Ruler point checksum or setup mismatch.')
        for sha in {p['raw_sha256'] for p in selected}:
            raw=db.execute('SELECT raw FROM cal_files WHERE hash=?',(sha,)).fetchone()
            require(raw and repo.digest(raw[0])==sha and sha not in library.META,
                    'Missing, changed or historical ruler evidence.')
    return selected,scope(rig,group)


def current(v,rig,points):
    saved=v.get('ruler_scope')
    require(saved and v['metrics']['passed'] and v['model'].get('applicable_mm'),
            'Rebuild and review a session-specific ruler with independent checks.')
    items,actual=select(v['setup'],rig,points,saved['training_session']['id'])
    require(actual==saved and v.get('placement')==rig.get('placement'),'Ruler geometry or session mismatch.')
    require(set(v['training'])<={p['id'] for p in items if p['role']=='training'} and
            v['held']==sorted(p['id'] for p in items if p['role']!='training'),
            'Ruler evidence changed. Rebuild and review all independent checks.')
    return items


def check_sensor(rig,cfg):
    """Readback can rule out a configuration, never establish a physical chip identity."""
    if 'placement' not in rig:
        return
    require(cfg and cfg.get('configuration_matches') is True,'Matching sensor readback required. Use direct magnetic analysis.')
    require(rig['chip'].upper().strip() in ('QMC5883L','QMC5883L-COMPATIBLE') and
            cfg.get('range_gauss') and cfg.get('odr_hz') and
            quantity(rig['range'],'G|gauss')==cfg['range_gauss'] and quantity(rig['odr'],'Hz')==cfg['odr_hz'],
            'Sensor chip declaration, range or conversion rate differs from the measured setup.')


def choice(sid):
    """Display the approved identity. Recheck the complete evidence when binding it."""
    with storage.connect() as db:
        row=db.execute("""SELECT v.id,v.body FROM cal_approvals a JOIN cal_versions v ON v.id=a.revision
                          WHERE a.setup=? AND a.method='ruler' ORDER BY a.seq DESC LIMIT 1""",(sid,)).fetchone()
    if row:
        v=json.loads(row[1])
        info=v.get('ruler_scope')
        if info and info['signed'] and v['setup']==sid and v['method']=='ruler':
            return dict(revision=row[0],session=info['training_session'],hardware=info['hardware'],
                        applicable_mm=v['model']['applicable_mm'],uncertainty_mm=v['model']['uncertainty_mm'])


def track(experiment,source,profile_id,meta,raw):
    """Return either a complete signed trajectory and its evidence, or no position outputs."""
    from ..science import _apparatus_signature
    from . import models, service
    require(experiment and source=='physical' and not meta.get('unbound') and experiment['method']=='displacement',
            'Use a bound physical run on a measured setup.')
    sid=experiment['apparatus']
    rig=repo.setup(sid)
    config=experiment['metadata']
    condition=config.get('condition') or {}
    revision=config.get('ruler_revision')
    require('placement' in rig and revision and profile_id==condition.get('profile')=='m3/'+revision and
            condition.get('source')==source and condition.get('apparatus')==_apparatus_signature(sid) and
            condition.get('firmware')==rig['firmware']==meta.get('firmware',rig['firmware']),
            'Missing or changed apparatus, source, firmware or ruler selection.')
    check_sensor(rig,meta.get('magnetometer'))
    v=service.approved_ruler(sid,revision)
    group=v['ruler_scope']['training_session']
    require(condition.get('ruler_session')==group['id'],'Ruler session changed.')
    model=v['model']
    refs=[('eq',0),('held',meta['stretch_mm'])]
    if config.get('enhanced') or meta.get('negative') is not None:
        refs.append(('negative',meta['negative_mm']))
    errors={}
    for key,target in refs:
        require(model['applicable_mm'][0]<=target<=model['applicable_mm'][1],
                'Reference outside checked travel. Extrapolation blocked.')
        errors[key]=models.position(model,meta[key])['z_mm']-target
        require(abs(errors[key])<=2,'References disagree with the signed ruler. Check mounting and magnetic background.')
    # DOR alone is expected at 200 conversions/s and 100 polls/s. Require fresh, non-overflowing rows.
    require(len(raw)>=100 and len(raw)==meta['count'] and meta.get('max_field',0)<18000 and
            all(r[0]==i and r[6]==1 and r[5]&3==1 and (not i or 0<r[1]-raw[i-1][1]<=15000) for i,r in enumerate(raw)),
            'Tracking needs a complete fresh series without field or timing faults.')
    data=models.trajectory(model,raw)
    require(data,'Field off the ruler path or outside checked travel. Extrapolation blocked.')
    return data,dict(setup=sid,revision=revision,training_session=group,reference_errors_mm=errors,
                     applicable_mm=model['applicable_mm'],uncertainty_mm=model['uncertainty_mm'],
                     inverse_reliable=True,coordinate='mm from equilibrium, positive down')
