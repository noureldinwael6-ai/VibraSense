"""Signed history controls, independent analytic integrals and disposable review records."""
from copy import deepcopy
import io
import json
import math
from zipfile import ZipFile

import numpy as np
import pytest

from app import acquisition, history_force as force, preprocessing_review as review, storage
from test_m8_confinement import fixture
from test_m8_fluid_consistency import register_standard, save_standard
from test_m8_history_damping import motion, save_memory_fixture, simulated
from test_m8_ruler import SENSOR, capture, points, revision, sample, sid


def signed(tau=.3125,sign=1,jitter=0):
    r,s,_ = simulated(tau=tau,sign=sign,jitter=jitter,u=.01)
    r['ruler']['coordinate'] = 'mm from equilibrium, positive down'
    src = dict(r['source'],input_hashes_match=True,experiment_kind='unknown',
               sphere_setup=fixture()[2]['sphere_setup'])
    return review._result(r,s,src,None)


def standard(sid,revision):
    exp = sample(sid,kind='known',density_uncertainty=2,reference_cp=25000.,
                 reference_source='Synthetic low-Re control',ruler_revision=revision['id'])
    acquisition.bind_condition(exp,'physical','5.1',SENSOR)
    meta,rows = capture()
    f,a,ok,reason = acquisition.analyze(exp,meta,rows,'physical')
    assert ok,reason
    name = storage.save_trial(exp['id'],'physical',meta,rows,f,a,ok,reason,1)['id']
    assert register_standard(sid,exp)['eligible'] == 1
    return review.buffered(name)


@pytest.mark.parametrize('sign,jitter',[(1,0),(-1,850)])
def test_fitted_response_matches_independent_solution(sign,jitter):
    trial = signed(sign=sign,jitter=jitter)
    r,s,_ = trial
    before = review._encoded(r)
    assert r['history_force']['status']=='ready'
    advanced = review.refine(trial,r['review_id'])[0]
    assert before == review._encoded(r)
    assert advanced['recovery']==r['recovery']
    d = advanced['history_force']
    g = d['runs'][0]
    assert d['status']=='diagnostic' and not d['qualified'] and d['fluid_force_N'] is None
    assert g['sphere']['status']=='withheld'
    fit = g['exponential']
    a,b = r['linear_damping']['runs'][0]['turn_rows'][:2]
    assert (g['start'],g['stop']) == (a,b+1)
    t = (s['tick_us'][[a,b]]-s['tick_us'][80])*1e-6
    x,v,h = motion(np.r_[0.,t],sign=sign)
    # Integral of memory follows directly from the physical equation of motion.
    # Integrate h' = v-h/tau between the exact states at both sampled endpoints.
    target = -7/66*37*.001*.3125*((x[2]-x[1])-(h[2]-h[1]))/(t[1]-t[0])
    assert fit['mean_N'] == pytest.approx(target,rel=.005)
    assert fit['range_N'][0] < target < fit['range_N'][1]
    assert fit['initial_range_mm'][0] < h[1] < fit['initial_range_mm'][1]
    assert fit['carry_limit_mm'] >= advanced['history_damping']['runs'][0]['history_check']['remaining_limit_mm']
    print('Synthetic exponential signed mean, target, sensitivity (N)',fit['mean_N'],target,*fit['range_N'])


def test_no_memory_support():
    trial = signed(None)
    d = review.refine(trial,trial[0]['review_id'])[0]['history_force']
    assert d['status']=='withheld' and d['fluid_force_N'] is None
    assert 'mean_N' not in d['runs'][0]['exponential']


def test_memory_initial_state_and_velocity():
    t = np.array([0.,.01,.026,.033,.047,.052])
    tau,initial,speed = .05,-.1,2.
    decay = tau*(1-np.exp(-t[-1]/tau))/t[-1]
    estimate = force._memory_weights(t,tau,True)@np.r_[initial,speed*np.diff(t)]
    assert estimate == pytest.approx(initial*decay+speed*tau*(1-decay))


def test_stationary_and_single_velocity_jump():
    t = np.array([0.,.01,.022,.033,.045,.054,.065])
    assert force._kernel_mean(t,np.ones(len(t)),3)[0] == 0
    v = .024
    for jump in (0,2,3,4):
        x = v*np.maximum(0.,t-t[jump])
        expected = 2*v*(math.sqrt(t[-1]-t[jump])-math.sqrt(max(0.,t[3]-t[jump])))/(math.sqrt(math.pi)*(t[-1]-t[3]))
        mean,u,gain = force._kernel_mean(t,x,3)
        assert mean == pytest.approx(expected)
        if jump == 0:
            assert mean == pytest.approx(gain*v)
        # All endpoint perturbations including their shared interior positions.
        for i in range(2**len(x)):
            noise = np.array([1 if (i >> j)&1 else -1 for j in range(len(x))])*1.e-6
            assert abs(force._kernel_mean(t,x+noise,3)[0]-mean) <= u*1.e-6+1.e-12


def test_constant_acceleration_grid_convergence():
    # Exact mean of the twin kernel convolved with a constant acceleration.
    expected = 4*.4*(1-.5**1.5)/(3*math.sqrt(math.pi)*.5)
    errors = []
    for n in (50,100,200):
        t = np.linspace(0.,1.,n+1)
        val = force._kernel_mean(t,.2*t*t,n//2)[0]
        errors.append(abs(val-expected))
    assert errors[2] < errors[1] < errors[0] and errors[-1] < 1e-5
    print('Constant acceleration, mean kernel target and grid errors (m/s^1.5)',expected,*errors)


@pytest.fixture(scope='module')
def resolved():
    trial = signed()
    return review.refine(trial,trial[0]['review_id'])


@pytest.mark.parametrize('change',[
    'no hold','unstable','cue','zero','clock','revision','timing','replacement','repair','gap','spike','unreliable',
    'stage','hash','demo','air','setup','missing calibration','fit disagreement','conflicting memory','competing drag',
    'competing friction','competing spring'])
def test_refusal_or_conflict(resolved,change):
    r,s,_ = deepcopy(resolved)
    source,d = r['source'],r['history_damping']
    g = d['runs'][0]
    a = g['start']
    if change == 'no hold': d['hold_start'] = d['hold_stop']-1
    if change == 'unstable': s['displacement_mm'][d['hold_start']] += 2
    if change == 'cue': d['hold_stop'] -= 1
    if change == 'zero': r['references']['equilibrium'] = None
    if change == 'clock': s['tick_us'][a] += 1
    if change == 'revision': r['ruler']['revision'] = 'other'
    if change == 'timing': g['history_s'] += .1
    if change == 'replacement': s['displacement_mm'][a+4] += .01
    if change == 'repair': s['reconstructed'][a-1] = True
    if change == 'gap': s['segment'][a:] += 1
    if change == 'spike': s['spike_axes'][a] = 'Y'
    if change == 'unreliable': s['reliable'][d['hold_start']] = False
    if change == 'stage': s['stage'][a-1] = 'hold'
    if change == 'hash': source['input_hashes_match'] = False
    if change == 'demo': source['origin'] = 'demo'
    if change == 'air': source['experiment_kind'] = 'air'
    if change == 'setup': r['confinement']['setup']['setup'] = 'other'
    if change == 'missing calibration': del source['oscillator_setup']
    if change == 'fit disagreement': g['memory']['initial_memory_mm'] += 10.
    if change == 'conflicting memory': d['status'] = 'conflict'
    if change == 'competing drag': r['nonlinear_damping']['status'] = 'conditional'
    if change == 'competing friction': r['mechanical_loss']['status'] = 'conditional'
    if change == 'competing spring': r['nonlinear_inverse']['status'] = 'conditional'
    before = review._encoded(d)
    result = force.compare(r,s,source)
    assert result['status'] == ('conflict' if change.startswith(('competing','conflicting','fit')) else 'withheld')
    assert result['fluid_force_N'] is None and not result['qualified']
    assert before == review._encoded(d)


def test_low_re_standard_and_mismatches(sid,revision):
    trial = standard(sid,revision)
    r,s,_ = trial
    d = r['history_force']
    run = d['runs'][0]
    sphere = run['sphere']
    assert d['status']=='ready' and sphere['status']=='conditional'
    assert d['fluid_force_N'] is None and run['exponential']['status']=='ready'
    assert sphere['coefficient'] == pytest.approx(6*math.pi*.01**2*math.sqrt(998*25))
    assert sphere['coefficient_range'][0] < sphere['coefficient'] < sphere['coefficient_range'][1]
    assert sphere['range_N'][0] < sphere['mean_N'] < sphere['range_N'][1] < 0
    assert sphere['initial_velocity_gain_N_s_m'] > 0 and sphere['grid_change_N'] > 0
    print('Artificial low-Re standard, coefficient (kg/s^0.5), conditional mean and sensitivity (N)',
          sphere['coefficient'],sphere['mean_N'],*sphere['range_N'])
    result = review.refine(trial,r['review_id'])
    view = review.preview(result)
    assert view['history_force']['runs'][0]['sphere'] == sphere
    assert view['history_force']['runs'][0]['exponential']['status']=='withheld'
    with ZipFile(io.BytesIO(review.bundle(result,view['review_id']))) as z:
        assert json.loads(z.read('manifest.json'))['history_force'] == view['history_force']
    for group,field,change in [
        ('fluid','basis','empirical sample estimate'),('fluid','density_kg_m3',888.),
        ('fluid','temperature_C',44.),('fluid','dynamic_Pa_s',.025),('fluid','dynamic_u_cP',0.),
        ('fluid','campaign',None),('motion','diameter_mm',5.),('motion','ruler_revision','other'),
        ('motion','start',90),('density_input','trial','other'),('density_input','experiment','other'),
        ('sphere_drag','low_re_screen','outside'),('sphere_drag','reynolds_range',[8.,9.])]:
        copy = deepcopy(r)
        target = copy['source'][group] if group=='density_input' else (
            copy[group] if group=='sphere_drag' else copy['fluid_consistency'][group])
        target[field] = change
        out = force.compare(copy,s,copy['source'])['runs'][0]['sphere']
        assert out['status']=='withheld' and 'mean_N' not in out,(group,field)


def test_missing_and_high_re_reference(sid,revision):
    name = save_standard(sid,revision,register=False)
    trial = review.buffered(name)
    assert trial[0]['history_force']['runs'][0]['sphere']['status']=='withheld'
    e = storage.get_experiment(storage.get_trial(name)['experiment_id'])
    register_standard(sid,e)
    current = review.buffered(name)
    sphere = current[0]['history_force']['runs'][0]['sphere']
    assert sphere['status']=='withheld' and sphere['low_re_screen']=='outside' and 'mean_N' not in sphere
    assert current[0]['review_id'] != trial[0]['review_id']


def test_review_zip_and_invalidation(sid,revision,monkeypatch):
    name = save_memory_fixture(sid,revision)
    before = storage.get_trial(name)
    trial = review.buffered(name)
    quick = review.preview(trial)
    assert quick['history_force']['status']=='ready'
    result = review.refine(trial,quick['review_id'])
    view = review.preview(result)
    d = view['history_force']
    assert d['status']=='diagnostic' and not d['qualified']
    assert d['runs'][0]['exponential']['status']=='ambiguous'
    assert d['runs'][0]['sphere']['status']=='withheld'
    with pytest.raises(ValueError,match='changed'):
        review.bundle(result,quick['review_id'])
    with ZipFile(io.BytesIO(review.bundle(result,view['review_id']))) as z:
        m = json.loads(z.read('manifest.json'))
        assert m['history_force'] == d and m['history_damping'] == result[0]['history_damping']
        assert m['history_force']['fluid_force_N'] is None
        assert z.read('raw.csv') == trial[2].read_bytes()
    assert storage.get_trial(name) == before
    with monkeypatch.context() as patch:
        patch.setattr(force,'VERSION','changed')
        assert review.buffered(name)[0]['review_id'] != quick['review_id']
    points(sid,'validation',[-10])
    changed = review.buffered(name)
    assert changed[0]['history_force']['status']=='withheld'
    with pytest.raises(ValueError,match='changed'):
        review.bundle(changed,view['review_id'])
    with ZipFile(io.BytesIO(review.bundle(changed,changed[0]['review_id']))) as z:
        assert not json.loads(z.read('manifest.json'))['history_force']['runs']
        assert z.read('raw.csv') == trial[2].read_bytes()
