"""Compare two selected buffered records without fitting a model or pooling releases."""
import csv
import math

from . import historical_evidence as evidence, preprocessing_review, recovery, science, storage
from .m2 import capture
from .m3 import repository

VERSION = 'M8.6A-comparison-1'
OBSERVATIONS = {
    'period':('Magnetic period','s'),
    'frequency':('Magnetic frequency','Hz'),
    'magnetic_decay':('Magnetic amplitude decay','1/s'),
    'magnetic_drop_time':('Magnetic drop from 80% to 40%','s'),
    'displacement':('Full ruler excursion','mm'),
}


def choices(eid):
    """Only picker metadata for one selected experiment. Never load its trace collection."""
    experiment = storage.get_experiment(eid)
    with storage.connect() as db:
        rows = storage.rows(db,'''SELECT id,created,capture_id,source,accepted FROM trials
                                  WHERE experiment_id=? ORDER BY created,rowid''',(eid,))
    return dict(experiment=eid,label=experiment['label'],trials=rows)


def load_recording(name, expected_experiment=None):
    """Share a single verified input between comparison and optional local fitting."""
    report,series,source,_,trial = preprocessing_review.buffered_input(name)
    item = source['evidence']
    if (item['source_id']!=name or item['sha256']!=source['raw_sha256']
            or repository.identifier({k:v for k,v in item.items() if k!='evidence_sha256'})!=item['evidence_sha256']):
        raise ValueError('Recording provenance changed. Reopen the evidence.')
    exp = None
    if trial is not None:
        if expected_experiment is not None and trial['experiment_id']!=expected_experiment:
            raise ValueError('Choose a release from the selected experiment.')
        experiment = storage.get_experiment(trial['experiment_id'])
        exp = {k:experiment[k] for k in ('id','label','kind','fluid','method','apparatus','density')}
    elif expected_experiment is not None:
        raise ValueError('A saved trial is required on the experiment side.')

    recovered = report['recovery'] = recovery.recover(report,series,source)
    results = recovered['results']
    # Keep the original support and decisions. No sample viscosity, selected fit or calibration candidates.
    observed = {}
    for key,(_,unit) in OBSERVATIONS.items():
        value = results[key]
        if value['unit']!=unit or (value['value'] is not None and not math.isfinite(value['value'])):
            raise ValueError('Unexpected recovery unit or value. Check the recording.')
        observed[key] = value
    sections = [dict(start=s['start'],stop=s['stop'],turns=len(s['turn_rows']),skipped=s['skipped'],
                     period_range_s=s['period_range_s'],relative_to_release=s['relative_to_release'])
                for s in recovered['sections']]
    rep = report['representation']
    limits = []
    if trial is None:
        limits.append('Simulated motion.' if name==capture.EXAMPLE else
                      'Archived water export with unknown sensor freshness and no measured reference pair.')
    elif item['classification']!=evidence.MEASURED or not source.get('input_hashes_match'):
        limits.append('Need an original physical trial with checked source files.')
    elif not trial['accepted'] or not trial['analysis'].get('automated_quality_passed') or trial['features'].get('fatal'):
        limits.append('Trial acceptance and automated quality must both pass.')
    if (results['recording']['status']!='complete' or report['timing_breaks'] or report['reconstructed']
            or report['retained']!=report['rows'] or report['reliable']!=report['rows']):
        limits.append('Need a complete, continuous recording with original reliable observations.')
    if report['flag_counts'].get('STRONG_FIELD'):
        limits.append('Strong fields leave magnetic linearity uncertain.')
    if (report['release_row'] is None or rep['selected']!='weighted'
            or report['references']['equilibrium'] is None or report['references']['hold'] is None
            or any(s['relative_to_release']!='after' for s in sections)):
        limits.append('Need measured references and motion supported after a recorded release.')
    pair = item.get('temperature_pair_C') or []
    if item['conditions']['temperature_C'] is not None and len(pair)==2 and abs(pair[0]-pair[1])>.5:
        limits.append('The before and after temperatures differ by more than 0.5 °C.')
    ruler = report.get('ruler') or {}
    if exp and exp['method']=='displacement' and not ruler.get('inverse_reliable'):
        limits.append(report.get('displacement_status','The signed ruler could not be rechecked.'))
    side = dict(evidence=item,experiment=exp,created=trial['created'] if trial else None,
                capture_id=source.get('capture_id'),preprocessing_version=report['version'],
                recovery_version=recovered['version'],recording=results['recording'],observations=observed,
                sections=sections,notes=recovered['notes'],limits=limits,signal=rep['selected'],
                coordinate_units=rep['units'],hold_sign=report['references']['sign'],release_row=report['release_row'],
                ruler_revision=ruler.get('revision'),reconstructed=report['reconstructed'],
                timing_breaks=report['timing_breaks'],flag_counts=report['flag_counts'])
    return side,report,series


def _limits(current, historical, context):
    limits = []
    a,b = current['experiment'],historical['experiment']
    if current['evidence']['sha256']==historical['evidence']['sha256']:
        limits.append('Identical source bytes cannot count as separate releases.')
    if context['changes']:
        limits.append('Recorded conditions differ. Keep the two releases separate.')
    if context['unknown_fields']:
        limits.append('Missing conditions prevent a match.')
    limits.extend(context['limits'])
    if b:
        for key in ('method','apparatus','kind','fluid','density'):
            if not a[key] or not b[key] or a[key]!=b[key]:
                limits.append('The experiment '+key+' differs or is unspecified.')
        if current['hold_sign']!=historical['hold_sign']:
            limits.append('The held directions differ.')
        if current['ruler_revision']!=historical['ruler_revision']:
            limits.append('The ruler revisions differ.')
    for label,side in (('Selected',current),('Historical',historical)):
        limits.extend(label+' release · '+text for text in side['limits'])
    return limits


def compare(eid, trial, historical):
    current,_,_ = load_recording(trial,eid)
    return compare_selected(current,historical)


def compare_selected(current,historical):
    previous,_,_ = load_recording(historical)
    return compare_recordings(current,previous)


def reviewed_pair(eid,trial,historical,comparison_id):
    """Bind a read-only diagnostic to the two verified inputs the operator reviewed."""
    if trial==historical:
        raise ValueError('Select two distinct recordings.')
    try:
        selected = load_recording(trial,eid)
        earlier = load_recording(historical)
    except (OSError,IndexError,StopIteration,csv.Error) as exc:
        raise ValueError('A selected recording is missing or unreadable. Check the original files.') from exc
    pair = compare_recordings(selected[0],earlier[0])
    if pair['comparison_id']!=comparison_id:
        raise ValueError('The reviewed evidence changed. Compare the recordings again before continuing.')
    return pair,selected,earlier


def compare_recordings(current,previous):
    """Apply identical compatibility and provenance checks to two verified input snapshots."""
    if current['evidence']['source_id']==previous['evidence']['source_id']:
        raise ValueError('Select two distinct recordings.')
    context = evidence.compatibility(previous['evidence'],current['evidence'])
    limits = _limits(current,previous,context)
    rows = []
    for key,(label,unit) in OBSERVATIONS.items():
        left,right = (side['observations'][key] for side in (current,previous))
        delta = None
        if left['value'] is None or right['value'] is None:
            reason = 'Both recordings must support this observation.'
        elif limits:
            reason = 'Separate observations only. See the comparison limits.'
        elif key=='displacement' and (not left.get('revision') or left['revision']!=right.get('revision')):
            reason = 'Need the same rechecked ruler revision.'
        else:
            delta = left['value']-right['value']
            reason = 'Descriptive difference only. No physical change or statistical significance inferred.'
        row = dict(key=key,label=label,unit=unit,difference=delta,reason=reason)
        if key=='displacement' and delta is not None:
            # One position allowance at each extremum. No assumption of cancellation across recordings.
            margin = 2*(left['uncertainty_mm']+right['uncertainty_mm'])
            row['sensitivity_mm'] = [delta-margin,delta+margin]
        rows.append(row)
    result = science.safe_json(dict(version=VERSION,qualified=False,automatic_calibration=False,
        status='diagnostic' if any(row['difference'] is not None for row in rows) else 'withheld',
        current=current,historical=previous,conditions=context,limits=limits,rows=rows,
        convention='Selected release minus historical recording. No pooling, ranking or calibration changes.',
        scope='Magnetic observations refer to the recorded signal. They cannot establish mechanical damping or viscosity.'))
    return dict(result,comparison_id=repository.identifier(result))
