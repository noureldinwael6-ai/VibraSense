"""Derived mechanical observations. Original review identities remain untouched."""
import json
from pathlib import Path
import sqlite3

import numpy as np

from . import damping, mechanics
from .. import signal, model
from ..v3 import measured
from ... import storage

ERRORS=(*measured.ERRORS,TypeError,KeyError,OSError,sqlite3.Error)
METHOD=damping.VERSION


def inspect(raw,meta,marker,*,air=False):
    try:
        t,x,f,stats,_=signal.observe(raw,meta)
        if stats['clipped']:
            return damping._short('Sensor saturation or overflow. Increase clearance.',['clipped'])
        refs=meta.get('references') or {}
        rest=refs.get('return',refs.get('eq',meta.get('eq')))
        if marker is None and not meta.get('protocol')=='VS5-RAW1-HOLD':
            i=meta.get('onset')
            if isinstance(i,int) and 0<i<len(t):
                marker=float(t[i])
        if marker is None and air and model.digest(raw)==json.loads(
                (mechanics.physics.ROOT/'anchors.json').read_text())['air']:
            marker=49.
            end=t<89
            t,x,f=t[end],x[end],f[end]
        d=damping.analyze(t,x,f,marker,rest=rest)
        if meta.get('operator_cancelled') or meta.get('unbound'):
            d.update(viscosity_supported=False)
            d['warnings'].append('Incomplete or unbound capture. Diagnostic only.')
        return d
    except ERRORS:
        return damping._short('Check the stored timestamps, axes and acquisition metadata.',['invalid'])


def captured(raw,meta,exp,analysis):
    marker=(analysis.get('motion') or {}).get('release_s')
    d=inspect(raw,meta,marker,air=exp['kind']=='air')
    try:
        from ..catalog import setup
        rig=mechanics.apparatus(setup(exp['apparatus']),storage.get_apparatus(exp['apparatus']))
        d['mechanics']=mechanics.scope(d,rig,exp.get('density'),meta.get('stretch_mm'),air=exp['kind']=='air')
    except ERRORS:
        d['warnings'].append('Unknown mechanical scale.')
    return d


def record(db,r,d):
    db.execute('CREATE TABLE IF NOT EXISTS bench_damping(revision TEXT, method TEXT, body TEXT, PRIMARY KEY(revision,method))')
    db.execute('INSERT OR IGNORE INTO bench_damping VALUES(?,?,?)',(r['revision'],METHOD,model.encode(d)))


def archived(r):
    from .. import catalog
    if not r.get('file'):
        return damping._short('No compatible recording is attached.')
    try:
        with storage.connect() as db:
            name,data=db.execute('SELECT filename,data FROM bench_files WHERE hash=?',(r['file'],)).fetchone()
            if model.digest(data)!=r['file']:
                raise ValueError('Evidence changed')
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='bench_damping'").fetchone():
                saved=db.execute('SELECT body FROM bench_damping WHERE revision=? AND method=?',
                                 (r['revision'],METHOD)).fetchone()
                if saved:
                    return json.loads(saved[0])

        for _,raw,meta,_ in catalog.unpack(data,name):
            if model.digest(raw)==r['raw_sha256']:
                d=review(raw,r.get('live_meta') or meta,r)
                with storage.connect() as db:
                    record(db,r,d)
                return d
    except ERRORS:
        pass
    return damping._short('Original data unavailable or changed. Verify the recording.',['integrity'])


def review(raw,meta,r):
    marker=r.get('marker') if not r['original'] and r.get('marker') is not None else measured.marker(r)
    return inspect(raw,meta,marker,air=r['role']=='air')


def summaries(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='bench_damping'").fetchone():
        return {}
    return {r[0]:r[1] for r in db.execute(
        "SELECT revision,json_extract(body,'$.label') FROM bench_damping WHERE method=?",(METHOD,))}


def clean_reference(r,trial):
    # Exploratory curve only. No implicit acceptance, training or promotion.
    m=trial['analysis'].get('motion') or {}
    stats=r.get('metrics') or {}
    return (m.get('pc_hold') and m.get('usable') and r.get('eligible') and not r.get('flags')
            and r.get('protocol')=='VS5-RAW1-HOLD' and model.positive(r.get('cue_s'))
            and model.positive(r.get('release_s')) and r['release_s']>=r['cue_s']
            and model.positive(m.get('release_s')) and abs(m['release_s']-r['release_s'])<=.12
            and r.get('temperature_c') is not None and model.positive(r.get('stroke_mm'))
            and stats.get('fresh') and stats['fresh']==stats.get('rows') and not stats.get('frame_gaps')
            and not stats.get('clipped') and not stats.get('bus_errors'))


def references(rows,setup,*,research=False):
    """Only bind a standard to independently supplied, locally retained physical evidence."""
    # Respect earlier campaign assignments, including records later imported
    # under a different review ID. An archive flag cannot promote a release.
    reserved=set()
    held_sessions=set()
    with storage.connect() as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cal_records'").fetchone():
            held_sessions.update(key for key, in db.execute(
                "SELECT natural_key FROM cal_records WHERE kind='campaign' AND role<>'training'"))
            for key,role,body in db.execute("SELECT natural_key,role,body FROM cal_records WHERE kind='trial'"):
                entry=json.loads(body)
                if role!='training' or entry.get('status')!='eligible' or entry.get('repairs'):
                    reserved.update((key,entry.get('raw_sha256')))
    for r in rows:
        if r.get('session') in held_sessions or r.get('key') in reserved or r.get('raw_sha256') in reserved:
            continue
        if r.get('role')!='standard' or r['setup']!=setup or not r.get('reference_source'):
            continue
        try:
            trial=storage.get_trial(r['key'])
            ex=storage.get_experiment(r['session'])
            accepted=trial['accepted'] and trial['analysis'].get('automated_quality_passed')
            if not accepted and not (research and clean_reference(r,trial)):
                continue
            if (r.get('manual') is not None or not r.get('sensor') or ex['apparatus']!=r['apparatus']
                    or trial['source']!='physical' or trial['experiment_id']!=ex['id']
                    or ex['kind']!='known'
                    or ex['reference_source']!=r['reference_source'] or ex['reference_cp']!=r.get('reference_cp')
                    or trial['analysis']['input_sha256']['raw.csv']!=r['raw_sha256']):
                continue
            folder=Path(trial['folder'])
            metadata=(folder/'metadata.json').read_bytes()
            if (model.digest(metadata)!=trial['analysis']['input_sha256']['metadata.json']
                    or model.digest(json.loads(metadata))!=r.get('metadata_sha256')
                    or model.digest((folder/'raw.csv').read_bytes())!=r['raw_sha256']
                    or ex['density']!=r.get('density')):
                continue
            if not accepted:
                meta=json.loads(metadata)
                wire=meta.get('raw_recording') or {}
                if (meta.get('reason')!='RAW_HOLD_DONE' or meta.get('operator_cancelled') or meta.get('unbound')
                        or wire.get('stop_reason')!='POST_MARK' or wire.get('end_reason')!='USER'
                        or (wire.get('settings') or {}).get('configuration_matches') is not True):
                    continue
            yield dict(r,verified_source=True,research_only=not accepted,damping=archived(r))
        except ERRORS:
            continue


def attach(out,row,siblings):
    from .. import catalog
    from . import engine
    standards=[]
    u=out['unified']
    records=u['records']
    d=archived(row)
    rig=None
    try:
        if ('CONFIG_MISMATCH' not in row.get('flags',[]) and row['setup']==catalog.setup(row['apparatus'])):
            rig=mechanics.apparatus(row['setup'],storage.get_apparatus(row['apparatus']))
    except ERRORS:
        pass
    own=bool(records and records[0].get('diagnostic_cP')) or u['validated']
    mech=mechanics.scope(d,rig,out['density'],row.get('stroke_mm'),
                         u.get('dynamic_cP') if own else None,row['role']=='air')
    mech['capability']['validated']=u['validated']
    d['mechanics']=mech
    if rig and row.get('role') not in ('air','negative') and u['status'] not in ('integrity','incomplete','wrong_marker','control'):
        sources=list(references(siblings,row['setup'],research=True))
        candidates=[x for x in sources if not x.get('research_only')]
        target=dict(row,density=out['density'],damping=d)
        curve=mechanics.study(candidates,target)
        if (len(sources)>len(candidates) and not u.get('conditional_setup')
                and row['role'] in ('unknown','standard') and row.get('eligible')
                and not row.get('flags') and row.get('density')==out['density']):
            d['research_curve']=mechanics.study(sources,target)
            d['research_curve']['scope']='Exploratory only. Includes screened, unapproved references. No calibration was activated.'
        # Locally accepted, independently documented standards can also
        # provide comparison points. Never treat a sample name as ground truth.
        if u.get('dynamic_cP') and not u.get('conditional_setup') and u.get('temperature_C') is not None:
            used=set()
            for r in candidates:
                if (r['session']==row['session'] or r['raw_sha256']==row['raw_sha256']
                        or not r.get('fluid') or r['session'] in used
                        or r.get('temperature_c') is None or abs(r['temperature_c']-u['temperature_C'])>.5
                        or not model.positive(r.get('reference_cp')) or not model.positive(r.get('density'))
                        or not r.get('eligible') or r['damping'].get('regime')!=d['regime']
                        or engine.sensor_signature(r)!=engine.sensor_signature(row)
                        or any(r.get(k)!=row.get(k) for k in ('firmware','protocol','stroke_mm'))):
                    continue
                used.add(r['session'])
                standards.append(dict(label=str(r['fluid'])[:80],
                    properties=(r['reference_cp'],r['density'],r['temperature_c'])))
        d['calibration_check']=curve
        if curve.get('models'):
            d['historical_curve']=curve
    if u.get('confirmed'):
        times=[r['relaxation_s'] for r in records if r.get('damping_regime')==d['regime'] and r.get('relaxation_s')]
        if len(times)>=2:
            median=float(np.median(times))
            d['repeat_relaxation_s']=dict(n=len(times),median=median,span=max(times)-min(times))
            if max(times)-min(times)>.3*median:
                d['warnings'].append('Return times vary between releases. Check drift and release timing.')
        ratios=[r['ratio'] for r in records if r.get('ratio') is not None]
        if len(ratios)>=2:
            center=float(np.median(ratios))
            d['repeat_ratio']=dict(n=len(ratios),median=center,span=max(ratios)-min(ratios))
            if max(ratios)-min(ratios)>max(.02,.3*center):
                d['warnings'].append('Damping ratios vary between releases. Inspect for changed stroke or temperature.')
    if d['regime'] in ('mixed','near','over','strong','single','undamped','unresolved','growth') and not u.get('dynamic_cP'):
        if u['status'] not in ('density_required','setup','control','integrity','incomplete','wrong_marker'):
            u['action']=d['action']
    if d.get('model')=='quadratic envelope':
        u['warnings'].append('Amplitude-dependent response. Treat any viscosity as apparent at this stroke.')
    if u.get('dynamic_cP') and d['regime']=='mixed':
        u['warnings'].append('Multiple components in the full response. The viscosity uses only the screened oscillatory fit.')
    if d['regime'] in ('single','near','over','strong') and not u.get('dynamic_cP'):
        u['warnings'].append('No supported viscosity transfer for this response. The relaxation remains available.')
    u['damping']=d
    u['motion_usable']=sum(r.get('damping_regime') in ('light','under','near','over','strong','single','undamped') for r in records)
    return standards
