"""Read-only, source-bound historical classifications. These records never authorize calibration."""
from collections import Counter
import csv
import hashlib
import io
import json
import math
from pathlib import Path

from . import library, storage
from .m2 import capture
from .m3 import repository
from .m5 import retrieval

VERSION = 'M8.6A-evidence-1'
CATALOG_SHA256 = '333eca8c15bebe9cb5583a19cdd4646fee5b145057e32a6abaa8951971ebd06d'
WATER_REPORT = 'VibraSense6_Calibration_Report(1).md'
WATER_REPORT_SHA256 = 'e5e17fa7f0f89258519cf6df9aada9c595e3a76264c5d8894f93db9413ce0401'
WATER_BATCH = {'water_batch1_last':'water batch 1', 'water_batch1_fault':'water batch 1',
               'water_batch2_last':'water batch 2'}

MEASURED = 'physically measured'
REPORTED = 'reported but unverified'
SYNTHETIC = 'synthetic'
INTERPOLATED = 'interpolated'
RECONSTRUCTED = 'reconstructed'
VERIFIED = 'independently verified'
PLANNED = 'planned or unsupported'
FIELDS = ('batch','geometry','temperature_C','stretch_mm','chip','range_gauss','odr_hz','firmware','sensor_config')
SENSOR_FIELDS = ('profile','address','configuration_matches','mode','osr','sample_target_hz','registers')


def _record(kind, ident, digest, classification, basis, conditions=None, **details):
    conditions = {k:(conditions or {}).get(k) for k in FIELDS}
    item = dict(version=VERSION,kind=kind,source_id=ident,sha256=digest,classification=classification,
                basis=basis,conditions=conditions,unknown_fields=[k for k,v in conditions.items() if v is None],
                qualified=False,automatic_calibration=False,**details)
    return dict(item,evidence_sha256=repository.identifier(item))


def compatibility(item, current):
    """Exact recorded-condition screen only. Missing values never establish agreement."""
    first,second = item['conditions'],current['conditions']
    missing,changes = [],{}

    def compare(key,a,b):
        if a is None or b is None:
            missing.append(key)
        elif isinstance(a,dict) and isinstance(b,dict):
            for field in sorted(a.keys() | b.keys()):
                compare(key+'.'+field,a.get(field),b.get(field))
        elif a!=b:
            changes[key] = dict(historical=a,current=b)

    for key in FIELDS:
        compare(key,first[key],second[key])
    if item.get('apparatus') and current.get('apparatus') and first['geometry']==second['geometry']:
        compare('apparatus',item['apparatus'],current['apparatus'])
    # Never interpret a shared failed readback or absent saved hash as positive compatibility.
    limits = []
    for side,record in (('historical',item),('current',current)):
        if record.get('input_hashes_match') is False:
            limits.append(side+' input checksum unavailable')
        if record.get('sensor') and record['sensor'].get('configuration_matches') is not True:
            limits.append(side+' sensor configuration unverified')
    status = 'incompatible' if changes else 'unknown' if missing or limits else 'recorded conditions match'
    return dict(status=status,changes=changes,unknown_fields=missing,limits=limits,current_id=current['source_id'],
                current_evidence_sha256=current['evidence_sha256'],automatic_calibration=False)


def archive(c):
    identity = capture.archive_identity(c)
    if c.raw_sha256!=capture.ARCHIVE_SHA256[c.name]:
        raise ValueError('Recording checksum mismatch.')
    if c.name==capture.EXAMPLE:
        return _record('recording',c.name,c.raw_sha256,SYNTHETIC,
                       'MathLab case 11001. The references, motion and conditions are simulated.',
                       dict(stretch_mm=c.meta['stretch_mm'],temperature_C=c.temperature),
                       archive=identity)
    batch = WATER_BATCH[c.name]
    # The later position is described qualitatively only. It supplies no ruler distance.
    report = library.ROOT/'docs'/WATER_REPORT
    try:
        checked = repository.digest(report.read_bytes())==WATER_REPORT_SHA256
    except OSError:
        checked = False
    note = ('Batch 2 started farther from the sensor than batch 1. Neither physical stretch nor temperature was documented.'
            if checked else 'The historical position report could not be verified. Keep the batches separate.')
    return _record('recording',c.name,c.raw_sha256,MEASURED,
                   'Archived water magnetometer export. Freshness and physical accuracy are unverified. '+note,
                   dict(batch=batch),archive=identity,variant='fault' if c.name=='water_batch1_fault' else 'last',
                   context_report=dict(filename=WATER_REPORT,sha256=WATER_REPORT_SHA256,matched=checked,
                                       classification=REPORTED))


def _campaign(setup, experiment, trial, c):
    # Query only the selected campaign and its own registered trial. A later release need not be registered.
    with storage.connect() as db:
        rows = db.execute('''SELECT id,kind,natural_key,body FROM cal_records WHERE setup=? AND
                             ((kind='campaign' AND natural_key=?) OR (kind='trial' AND natural_key=?))''',
                          (setup,experiment,trial)).fetchall()
    records = {}
    for ident,kind,key,body in rows:
        data = json.loads(body)
        if (repository.identifier(data)!=ident or data['setup']!=setup or data['experiment']!=experiment
                or data['kind']!=kind or data['natural_key']!=key):
            raise ValueError('Campaign identity mismatch.')
        records[kind] = dict(data,id=ident)
    if 'trial' not in records:
        return None,None
    run = records['trial']
    if (run['trial']!=trial or run['raw_sha256']!=c.raw_sha256 or 'campaign' not in records
            or run['origin']!=c.origin or run['role']!=records['campaign']['role']):
        raise ValueError('Campaign recording checksum mismatch.')
    campaign = records['campaign']
    return campaign['batch'].strip() or None,dict(campaign=campaign['id'],trial=run['id'])


def _number(value):
    if type(value) in (float,int) and math.isfinite(value):
        return value
    return None


def _trial(c, trial, hashes):
    bound = trial['analysis'].get('input_sha256')
    if bound is not None and bound!=hashes:
        raise ValueError('Buffered input checksum mismatch.')
    if c.name!=trial['id'] or c.origin!=trial['source'] or hashes['raw.csv']!=c.raw_sha256:
        raise ValueError('Trial identity mismatch.')
    meta = c.meta
    cfg = meta.get('magnetometer') or {}
    condition = meta.get('condition') or {}
    sid = meta['apparatus']
    if trial['experiment_id']!=meta['experiment_id']:
        raise ValueError('Recording experiment mismatch.')
    batch,registered = _campaign(sid,trial['experiment_id'],trial['id'],c)
    pair = [_number(meta.get(k)) for k in ('temp_start','temp_end')]
    temperature = None
    if all(v is not None and -55<=v<=125 and v!=85 for v in pair) and c.temperature==sum(pair)/2:
        temperature = c.temperature
    setup = condition.get('apparatus') or {}
    geometry = setup.get('geometry') or None
    if geometry=='current_unverified':
        geometry = None
    chip = None
    if geometry and geometry==sid and sid.startswith('rig-'):
        rig = repository.setup(sid)
        chip = rig['chip']
    settings = {k:cfg[k] for k in SENSOR_FIELDS if cfg.get(k) is not None}
    conditions = dict(batch=batch,geometry=geometry,temperature_C=temperature,stretch_mm=_number(meta.get('stretch_mm')),
                      chip=chip,range_gauss=_number(cfg.get('range_gauss')),odr_hz=_number(cfg.get('odr_hz')),
                      firmware=meta.get('firmware') or condition.get('firmware') or None,sensor_config=settings or None)
    label = SYNTHETIC if c.origin in ('demo','synthetic') else MEASURED if c.origin=='physical' and bound else REPORTED
    return _record('recording',c.name,c.raw_sha256,label,
                   'Original buffered samples. Trial acceptance is separate from independent verification.'
                   if bound else 'Legacy recording without a saved input checksum. Source integrity is unresolved.',
                   conditions,origin=c.origin,experiment=trial['experiment_id'],setup=sid,registered=registered,
                   accepted=bool(trial['accepted']),temperature_pair_C=pair,sensor=cfg,apparatus=setup,
                   input_hashes_match=bool(bound),metadata_sha256=hashes['metadata.json'],capture_sha256=c.digest)


def recording(name):
    c = capture.load(name)
    if name in capture.ARCHIVE_SHA256:
        return archive(c)
    trial = storage.get_trial(name)
    folder = Path(trial['folder'])
    return _trial(c,trial,{'raw.csv':c.raw_sha256,'metadata.json':repository.digest((folder/'metadata.json').read_bytes())})


def processed(c, trial, source, series):
    """Preserve the original classification. Derived linear bridges refer to processed rows only."""
    try:
        item = archive(c) if trial is None else _trial(c,trial,source['input_sha256'])
    except (KeyError, ValueError, TypeError, OSError):
        # Preserve replay of the original samples even if secondary campaign context has gone stale.
        item = _record('recording',c.name,c.raw_sha256,'withheld',
                       'Recheck the associated setup and campaign before interpreting historical conditions.')
    rows = series['reconstructed'].nonzero()[0].tolist()
    if rows:
        item['derived'] = dict(classification=RECONSTRUCTED,rows=rows,columns=['clean_x','clean_y','clean_z'],
                               basis='Linear bridge on recorded timestamps. Excluded from measured observations.')
        del item['evidence_sha256']
        item['evidence_sha256'] = repository.identifier(item)
    return item


def _row(meta, row):
    """Only interpret documented labels inside a pinned catalog, never a user-supplied filename."""
    source = row.get('source','').casefold()
    state = row.get('data_type') or row.get('state') or row.get('recovery_status')
    kind = meta['kind']
    if state=='INTERPOLATED_NOT_MEASURED' or source in (
            'model_interpolated_not_measured','model_interpolated','pchip_interpolation_from_measured_path'):
        return INTERPOLATED
    if state=='MEASURED_ORIGINAL' or state=='measured' or source in (
            'measured_current','measured','measured_original','v4_2_current_measured','measured_v7_2026_12_06'):
        return MEASURED
    if row.get('point_type')=='learn_anchor' and source=='user_v6_info_log':
        return MEASURED
    category = repository.category(meta['filename'])
    if category=='synthetic':
        return SYNTHETIC
    if kind.startswith('Position plan') or category=='planned':
        return PLANNED
    return REPORTED


def dataset(ident, original=None):
    # Read just one member. Verify both its original bytes and the catalog describing its origin.
    raw = (library.ROOT/'calibrations'/'library.json').read_bytes()
    if repository.digest(raw)!=CATALOG_SHA256:
        raise ValueError('Calibration catalog checksum mismatch.')
    meta = next((m for m in json.loads(raw) if m['id']==ident),None)
    if not meta or meta!=library.META.get(ident):
        raise ValueError('Unknown or changed calibration entry.')
    if original is None:
        original = library.archive_bytes(ident)
    if repository.digest(original)!=ident:
        raise ValueError('Calibration source checksum mismatch.')
    groups = {}
    counts = Counter()
    for index,row in enumerate(csv.DictReader(io.StringIO(original.decode('utf-8-sig')))):
        label = _row(meta,row)
        counts[label] += 1
        key = (label,row.get('session'),row.get('profile'),row.get('trial'))
        groups.setdefault(key,[]).append(index)
    if not counts or sum(counts.values())!=meta['rows']:
        raise ValueError('Calibration row count differs from the verified catalog.')
    return _record('dataset',ident,ident,next(iter(counts)) if len(counts)==1 else 'mixed',
                   'Original source labels and catalog provenance. Groups retain zero-based CSV data rows.',
                   filename=meta['filename'],origins=meta['origins'],source_kind=meta['kind'],
                   catalog_sha256=CATALOG_SHA256,counts=dict(counts),
                   groups=[dict(classification=k,session=s,profile=p,trial=t,rows=rows)
                           for (k,s,p,t),rows in groups.items()])


def ruler_revision(ident):
    from .m3 import service
    v = service.version(ident)
    sid = v['setup']
    approved = service.approved_ruler(sid,ident)
    scope = approved['ruler_scope']
    checks = [check for check in approved['metrics']['checks'] if check['role']=='holdout']
    if not scope['signed'] or len(checks)<2 or any(check['error_mm'] is None for check in checks):
        raise ValueError('Independent signed ruler checks are missing.')
    hardware = scope['hardware']
    return _record('ruler',ident,ident,VERIFIED,
                   'Approved ruler checked against independent held positions on this setup only. '
                   'No independent check of viscosity, instrument accuracy or other recordings.',
                   dict(geometry=sid,chip=hardware['chip'],firmware=hardware['firmware'],
                        range_gauss=repository.quantity(hardware['range'],'G|gauss'),
                        odr_hz=repository.quantity(hardware['odr'],'Hz')),
                   training_session=scope['training_session'],inputs=approved['inputs'],holdouts=checks,
                   applicable_mm=approved['model']['applicable_mm'],uncertainty_mm=approved['model']['uncertainty_mm'])


def references(query):
    if not query.strip() or len(query)>256:
        raise ValueError('Use a focused research query of up to 256 characters.')
    with retrieval.INDEX.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=retrieval.SHA256:
            raise ValueError('Reference index checksum mismatch.')
    return [_record('report',r['id'],r['sha256'],REPORTED,
                    'Verified index copy. Report claims and original document bytes have not been rechecked.',
                    filename=r['name'],section=r['section'],excerpt=r['excerpt'],index_sha256=retrieval.SHA256)
            for r in retrieval.retrieve_reference(query)]


def lookup(kind, ident, current=None):
    readers = {'recording':recording,'dataset':dataset,'ruler':ruler_revision}
    if kind not in readers:
        raise ValueError('Choose a recording, dataset or ruler revision.')
    item = readers[kind](ident)
    if current is not None:
        item['compatibility'] = compatibility(item,recording(current))
    return item
