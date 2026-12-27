"""Read-only calibration planning for exactly one reviewed pair of releases."""
import json
import math

import numpy as np

from . import geometry, historical_comparison as comparison, historical_evidence as evidence, science, storage
from .m3 import repository, ruler, service

VERSION = 'M8.6A-planning-1'
SCOPE = ('Only the selected pair is counted. Check the Calibration hub for other measurements before repeating work. '
         'No import, role change, model build or approval is performed. Historical data cannot qualify this apparatus.')


def _campaign(side):
    """Read the two pinned registration receipts, without scanning other releases or exposing blind values."""
    item = side['evidence']
    records = {}
    with storage.connect() as db:
        for kind,ident in item['registered'].items():
            row = db.execute('SELECT body FROM cal_records WHERE id=? AND setup=? AND kind=?',
                             (ident,item['setup'],kind)).fetchone()
            data = json.loads(row[0]) if row else {}
            if (not row or repository.identifier(data)!=ident or data['setup']!=item['setup']
                    or data['experiment']!=item['experiment'] or data['kind']!=kind):
                raise ValueError('Calibration registration changed. Review the original campaign.')
            saved = db.execute('SELECT raw FROM cal_files WHERE hash=?',(data['raw_sha256'],)).fetchone()
            if not saved or repository.digest(saved[0])!=data['raw_sha256']:
                raise ValueError('Missing or changed campaign source. Check the calibration archive.')
            records[kind] = data
    group,trial = records['campaign'],records['trial']
    if (trial['raw_sha256']!=item['sha256'] or trial['trial']!=item['source_id']
            or trial['role']!=group['role'] or group['batch'].strip()!=item['conditions']['batch']):
        raise ValueError('The registered campaign does not match the selected release.')
    return dict(source_id=item['source_id'],campaign_id=item['registered']['campaign'],role=group['role'],
                batch=group['batch'],fluid=group['fluid'],day=trial['date'][:10],target=group['target'],
                kind=group['kind_label'],registered_status=trial['status'],has_vector=trial['vector'] is not None)


def _positions(low,high,occupied,uncertainty):
    """One interior validation candidate per gap, restricted to the shared supported travel."""
    clearance = max(.5,2*uncertainty)
    bounds = sorted({low,high,*(z for z in occupied if low<z<high)})
    choices = []
    for a,b in zip(bounds,bounds[1:]):
        z = round((a+b)/2,1)
        if a<z<b and min(abs(z-p) for p in occupied)>=clearance:
            choices.append(dict(z_mm=z,gap_mm=[a,b],width_mm=b-a))
    choices.sort(key=lambda p:(-p['width_mm'],p['z_mm']))
    return clearance,choices[:3]


def _travel(recording,revision):
    side,report,series = recording
    d = side['observations']['displacement']
    if (d['value'] is None or d['unit']!='mm' or d.get('revision')!=revision
            or not report.get('ruler',{}).get('inverse_reliable') or 'displacement_mm' not in series):
        raise ValueError('Both recordings need complete displacement support from the same rechecked ruler.')
    trace = series['displacement_mm']
    if len(trace)!=report['rows'] or not np.isfinite(trace).all() or not math.isclose(np.ptp(trace),d['value']):
        raise ValueError('The observed travel cannot be verified against the recovered excursion.')
    return [float(np.min(trace)),float(np.max(trace))]


def _ruler_plan(selected,earlier,rig):
    revision = selected[0]['ruler_revision']
    if not revision or revision!=earlier[0]['ruler_revision']:
        raise ValueError('Need one current signed ruler revision on both releases.')
    proof = evidence.ruler_revision(revision)
    if proof['conditions']['geometry']!=selected[0]['experiment']['apparatus']:
        raise ValueError('The ruler belongs to another apparatus.')
    version = service.version(revision)
    training = version['model']['z']
    checks = version['metrics']['checks']
    occupied = sorted(set(training+[c['z'] for c in checks]))
    current,prior = (_travel(record,revision) for record in (selected,earlier))
    lower,upper = proof['applicable_mm']
    u = proof['uncertainty_mm']
    low = max(lower,current[0],prior[0])+u
    high = min(upper,current[1],prior[1])-u
    if low>=high:
        raise ValueError('No common signed travel remains after allowing for ruler uncertainty.')
    clearance,choices = _positions(low,high,occupied,u)
    for point in choices:
        geometry.ruler_position(rig,point['z_mm'])
    return dict(revision=revision,proof=proof,coordinate='mm from equilibrium, positive down',
                selected_mm=current,historical_mm=prior,planning_mm=[low,high],training_mm=training,
                independent_checks=checks,clearance_mm=clearance,validation_candidates=choices)


def _coverage(method,campaigns):
    counts = dict(campaigns=campaigns,distinct_campaigns=len({c['campaign_id'] for c in campaigns}),
                  distinct_fluids=len({c['fluid'].strip().casefold() for c in campaigns}),
                  distinct_batches=len({c['batch'].strip().casefold() for c in campaigns}),
                  distinct_days=len({c['day'] for c in campaigns}))
    if method=='direct':
        represented = {c['fluid'].strip().casefold() for c in campaigns
                       if c['role']=='training' and c['registered_status']=='eligible' and c['has_vector']}
        counts['empirical'] = dict(training_fluids_in_pair=len(represented),minimum_training_fluids=4,
                                   minimum_outside_pair=max(0,4-len(represented)),minimum_viscosity_levels=3)
    return counts


def _steps(coverage,travel):
    campaigns = coverage['campaigns']
    steps = []
    if travel:
        if travel['validation_candidates']:
            steps.append('Check the suggested positions with an independent ruler in a new session. '
                         'Record position uncertainty and keep the validation points out of training.')
        else:
            steps.append('No distinct midpoint fits the checked gaps. Repeat existing independent positions to review repeatability.')
        steps.append('Keep every outcome. New independent points require a fresh ruler revision and review before reuse.')
    elif 'empirical' in coverage:
        steps.append('Keep the recorded stroke as a condition. Direct magnetic timing supplies no signed position. '
                     'For displacement, measure at least four training positions in one dated session and reserve '
                     'at least two intermediate holdouts bracketing the intended travel in another session.')
    if any(c['role']=='diagnostic' for c in campaigns):
        steps.append('Leave diagnostic campaigns separate. Use a new known standard with a documented source, '
                     'reference temperature and uncertainty for training.')
    if any(c['role']=='training' for c in campaigns) and any(c['role'] in ('validation','holdout') for c in campaigns):
        steps.append('These training and check releases share a batch. They cannot establish independent validation.')
    if coverage['distinct_campaigns']==1 and coverage['distinct_days']>1:
        steps.append('Split this campaign by acquisition day before assessing repeats.')
    if 'empirical' in coverage:
        e = coverage['empirical']
        steps.append(f"These releases represent {e['training_fluids_in_pair']} of at least {e['minimum_training_fluids']} "
                     f"training fluids for an empirical profile. Confirm at least {e['minimum_outside_pair']} other identities "
                     f"outside this pair and at least {e['minimum_viscosity_levels']} viscosity levels overall. "
                     'Check the target for each campaign on one acquisition day. Only eligible direct releases with feature vectors count.')
    steps.append('Check the dry baseline on the same setup. Plan at least five qualifying releases per known-fluid stroke. '
                 'Reserve a different fluid identity, batch and acquisition day for an independent holdout.')
    return steps


def plan(eid,trial,historical,comparison_id):
    pair,selected,earlier = comparison.reviewed_pair(eid,trial,historical,comparison_id)
    limits = list(pair['limits'])
    method = pair['current']['experiment']['method']
    campaigns = []
    travel = None
    if not limits and (pair['status']!='diagnostic' or pair['conditions']['status']!='recorded conditions match'):
        limits.append('Need supported observations under matching recorded conditions.')
    if not limits:
        sid = pair['current']['experiment']['apparatus']
        rig = repository.setup(sid)
        for side in (pair['current'],pair['historical']):
            item = side['evidence']
            if (item['classification']!=evidence.MEASURED or not item.get('registered')
                    or item['conditions']['geometry']!=sid or item['conditions']['firmware']!=rig['firmware']
                    or rig.get('placement',{}).get('sensor_mount')!='bottom'):
                limits.append('Recheck physical campaign registration, firmware and bottom-mounted geometry.')
                break
            try:
                ruler.check_sensor(rig,item['sensor'])
            except ValueError as exc:
                limits.append(str(exc))
                break
    if not limits:
        campaigns = [_campaign(pair[k]) for k in ('current','historical')]
        if method=='displacement':
            try:
                travel = _ruler_plan(selected,earlier,rig)
            except ValueError as exc:
                limits.append(str(exc))
    coverage = None
    if limits:
        steps = ['Keep the sources separate. Resolve missing or incompatible conditions and review a fresh pair on the same setup.']
        if method=='displacement':
            steps.append('Check the active signed ruler, its original training session and independent holdouts in the Calibration hub.')
    else:
        coverage = _coverage(method,campaigns)
        steps = _steps(coverage,travel)
    result = science.safe_json(dict(version=VERSION,status='withheld' if limits else 'advisory',
        qualified=False,automatic_calibration=False,method=method,comparison=pair,coverage=coverage,
        ruler=travel,steps=steps,limits=limits,scope=SCOPE))
    return dict(result,plan_id=repository.identifier(result))
