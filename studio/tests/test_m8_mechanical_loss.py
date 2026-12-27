"""Ideal sliding controls and disposable signed ruler trials. No device access."""
import io
import json
from copy import deepcopy
from zipfile import ZipFile

import pytest

from app import acquisition, mechanical_loss as loss, storage
from test_m8_ruler import SENSOR, capture, points, revision, sample, sid
from test_m8_linear_damping import oscillator
from test_m8_spring_tension import calibration
from app import preprocessing_review as review, spring_tension
import numpy as np

def motion(beta=.13, offset=.03, u=.005, sign=1, jitter=0, kind='unknown'):
    """Exact slipping half-cycles with a linear spring. offset is F/k in mm."""
    r,s,_ = oscillator(jitter=jitter,uncertainty=u)
    t = (s['tick_us']-s['tick_us'][0])*1e-6
    omega = 2*np.pi*1.2
    half = np.pi/omega
    z = np.empty(len(t))
    height = 14.
    for i in range(1+int(t[-1]/half)):
        if height <= offset:
            z[t >= i*half] = sign*height
            break
        mask = (t >= i*half) & (t < (i+1)*half)
        tau = t[mask]-i*half
        shape = np.cos(omega*tau)+beta/omega*np.sin(omega*tau)
        z[mask] = sign*(offset+(height-offset)*np.exp(-beta*tau)*shape)
        height = (height-offset)*np.exp(-beta*half)-offset
        sign *= -1
    s['displacement_mm'] = .01+z
    r['ruler']['coordinate'] = 'mm from equilibrium, positive down'
    src = dict(r['source'],input_hashes_match=True,experiment_kind=kind,
               spring_calibration=spring_tension.calibration(calibration(7.,.1),'fixture'))
    return review._result(r,s,src,None)


@pytest.mark.parametrize('beta,offset,sign,jitter',[
    (0.,.12,1,0),(.13,.06,-1,840),(.13,.03,1,0),(.13,0.,-1,990)])
def test_analytic_sliding_bounds(beta,offset,sign,jitter):
    trial = motion(beta,offset,sign=sign,jitter=jitter)
    r = trial[0]
    model = r['mechanical_loss']
    assert model['status'] == ('conditional' if offset else 'ambiguous')
    assert model['qualified'] is False and model['dry_correction_N_s_m'] is None
    assert model['fluid_loss_N_s_m'] is None
    g = model['runs'][0]
    energy = r['energy_loss']['runs'][0]
    assert (g['start'],g['stop']) == (energy['start'],energy['stop'])
    assert g['observed_loss_J'] == energy['loss_range_J']
    # Ground truth independent of the interval elimination.
    expected = .001*7*offset
    c = 2*beta*7/((2*np.pi*1.2)**2+beta**2)
    assert g['friction_N'][0] <= expected <= g['friction_N'][1]
    assert g['linear_total_N_s_m'][0] <= c <= g['linear_total_N_s_m'][1]
    assert (g['linear_total_N_s_m'][0] > 0) == (beta > 0)
    assert (g['friction_N'][0] > 0) == (offset > 0)
    assert g['friction_work_J'][0]+g['linear_work_J'][0] <= energy['net_loss_J']
    assert g['friction_work_J'][1]+g['linear_work_J'][1] >= energy['net_loss_J']
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    print('Synthetic friction target and bounds (mN)',expected*1000,*[v*1000 for v in g['friction_N']],
          'linear target and bounds (N s/m)',c,*g['linear_total_N_s_m'])


def test_linear_attribution_is_not_identifiable():
    # Equal totals give identical turns, from air drag, mechanical loss or both.
    air = motion(offset=0.,kind='air')[0]['mechanical_loss']
    liquid = motion(offset=0.,kind='known')[0]['mechanical_loss']
    assert air['runs'] == liquid['runs'] and air['status'] == liquid['status'] == 'ambiguous'
    assert 'air resistance' in air['attribution'] and 'fluid resistance' in liquid['attribution']
    for m in (air,liquid):
        assert m['dry_correction_N_s_m'] is None and m['fluid_loss_N_s_m'] is None


def test_uncertain_and_undamped():
    r = motion(.13,.03,.15)[0]
    m = r['mechanical_loss']
    assert m['status'] == 'ambiguous' and m['runs'][0]['friction_N'][0] == 0
    r = motion(0.,0.)[0]
    assert r['mechanical_loss']['status'] == 'withheld' and not r['mechanical_loss']['runs']


def test_turn_constraints_cover_admissible_histories():
    rng = np.random.default_rng(127)
    for _ in range(100):
        ratio = rng.uniform(.81,1.)
        offset = rng.uniform(0.,.00006)
        h = [.014]
        for i in range(10):
            h.append(ratio*h[-1]-(1+ratio)*offset)
        eps = rng.uniform(.000001,.00008,(len(h),2))
        (left,right),(lo,hi) = loss._bounds(np.column_stack((h-eps[:,0],h+eps[:,1])))
        assert left <= (1-ratio)/(1+ratio) <= right and lo <= offset <= hi
    # Falling, then growing, or acceleration of the falling envelope.
    for h in ([10,9,8,9,8,7],[10,9,8,7,5,2]):
        assert loss._bounds(np.array(h)[:,None]+[-.001,.001]) is None


@pytest.fixture(scope='module')
def mixed():
    return motion(.13,.06)


def test_refinement_preserves_independent_evidence(mixed):
    r = mixed[0]
    before = review._encoded(r)
    refined = review.refine(mixed,r['review_id'])[0]
    assert review._encoded(r) == before
    assert refined['mechanical_loss'] == r['mechanical_loss']
    assert refined['energy_loss'] == r['energy_loss'] and refined['recovery'] == r['recovery']
    assert refined['quick_id'] == r['review_id'] != refined['review_id']


@pytest.mark.parametrize('name,status',[
    ('nonlinear_damping','conditional'),('history_damping','conditional'),
    ('nonlinear_inverse','conditional'),('likelihood','conflict'),('energy_loss','conflict')])
def test_competing_fits_remain_separate(mixed,name,status):
    r,s,_ = deepcopy(mixed)
    r[name]['status'] = status
    before = review._encoded(r)
    model = loss.compare(r,s,r['source'])
    assert model['status'] == 'conflict' and model['runs'] == []
    assert review._encoded(r) == before


@pytest.mark.parametrize('change',[
    'zero','setup','spring','revision','kind','hash','mass','release','clock','rows','energy','turn',
    'gap','repaired','unreliable','spike','demo','equilibrium','period','no turns','no run'])
def test_mismatch_or_missing_inputs(mixed,change):
    r,s,_ = deepcopy(mixed)
    src,energy = r['source'],r['energy_loss']
    g = energy['runs'][0]
    i = g['start']+2
    if change == 'zero': del r['ruler']['reference_errors_mm']['eq']
    if change == 'setup': energy['setup'] = 'other'
    if change == 'spring': src['spring_calibration']['k_Nm'] += .03
    if change == 'revision': energy['revision'] = 'older'
    if change == 'kind': del src['experiment_kind']
    if change == 'hash': src['input_hashes_match'] = False
    if change == 'mass': src['oscillator_setup']['mass_u_g'] = 0.
    if change == 'release': energy['release_row'] += 1
    if change == 'clock': g['turns'][1]['tick_us'] += 1
    if change == 'rows': g['start'] -= 1
    if change == 'energy': g['net_loss_J'] *= 1.0001
    if change == 'turn': g['turns'][2]['position_m'] *= -1
    if change == 'gap': s['segment'][i:] += 1
    if change == 'repaired': s['reconstructed'][i] = True
    if change == 'unreliable': s['reliable'][i] = False
    if change == 'spike': s['spike_axes'][i] = 'x'
    if change == 'demo': src['origin'] = 'demo'
    if change == 'equilibrium': r['references']['equilibrium'] = None
    if change == 'period': r['linear_damping']['runs'][0]['half_period_range_s'] = [.1,.2]
    if change == 'no turns': g['turns'] = []
    if change == 'no run': energy['runs'] = []
    m = loss.compare(r,s,src)
    assert m['status'] == ('conflict' if change == 'period' else 'withheld')
    assert not any('friction_N' in v for v in m['runs'])


def test_work_mismatch_and_sticking(mixed):
    r,s,_ = deepcopy(mixed)
    g = r['energy_loss']['runs'][0]
    limit = g['turns'][2]['height_range_m']
    lower = limit[0]
    limit[0] = 0.
    assert loss.compare(r,s,r['source'])['status'] == 'withheld'
    limit[0] = lower
    g.update(integral_range_m2_s=[1.,2.],speed_integral_m2_s=1.5)
    out = loss.compare(r,s,r['source'])
    assert out['status'] == 'conflict' and 'work' in out['runs'][0]['reason']


@pytest.mark.parametrize('kind',['air','unknown'])
def test_bound_review_and_zip(kind,sid,revision,monkeypatch):
    exp = sample(sid,kind=kind,density=1.2 if kind=='air' else 998,ruler_revision=revision['id'])
    acquisition.bind_condition(exp,'physical','5.1',SENSOR)
    meta,rows = capture()
    f,a,ok,reason = acquisition.analyze(exp,meta,rows,'physical')
    assert ok,reason
    name = storage.save_trial(exp['id'],'physical',meta,rows,f,a,ok,reason,1)['id']
    before = storage.get_trial(name)
    trial = review.buffered(name)
    quick = review.preview(trial)
    model = quick['mechanical_loss']
    assert model['status'] == 'ambiguous' and not model['qualified']
    assert model['experiment_kind'] == kind and ('air resistance' in model['attribution']) == (kind=='air')
    assert model['setup'] == sid and model['revision'] == revision['id']
    result = review.refine(trial,quick['review_id'])
    view = review.preview(result)
    assert view['mechanical_loss'] == model
    assert len(loss.preview(dict(model,runs=model['runs']*16))['runs']) == 12
    with pytest.raises(ValueError,match='changed'):
        review.bundle(result,quick['review_id'])
    with ZipFile(io.BytesIO(review.bundle(result,view['review_id']))) as z:
        m = json.loads(z.read('manifest.json'))
        assert m['mechanical_loss'] == model
        assert m['source']['experiment_kind'] == kind and m['source']['experiment_id'] == exp['id']
        assert m['mechanical_loss']['dry_correction_N_s_m'] is None
        assert m['mechanical_loss']['fluid_loss_N_s_m'] is None
        assert m['mechanical_loss']['runs'][0]['observed_loss_J'] == m['energy_loss']['runs'][0]['loss_range_J']
        assert z.read('raw.csv') == trial[2].read_bytes()
    assert storage.get_trial(name) == before
    with monkeypatch.context() as patch:
        patch.setattr(loss,'VERSION','changed')
        assert review.buffered(name)[0]['review_id'] != quick['review_id']
    points(sid,'validation',[-10])
    changed = review.buffered(name)
    assert changed[0]['mechanical_loss']['status'] == 'withheld'
    with pytest.raises(ValueError,match='changed'):
        review.bundle(changed,view['review_id'])
    with ZipFile(io.BytesIO(review.bundle(changed,changed[0]['review_id']))) as z:
        assert not json.loads(z.read('manifest.json'))['mechanical_loss']['runs']
        assert z.read('raw.csv') == trial[2].read_bytes()
