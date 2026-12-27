"""Independent weak force checks and disposable replay. No device or viscosity inference."""
from copy import deepcopy
import io
import json
from itertools import product
from zipfile import ZipFile

import numpy as np
import pytest
from scipy.integrate import trapezoid

from app import force_balance as balance, preprocessing_review as review, storage
from test_m8_confinement import fixture
from test_m8_fluid_consistency import save_standard
from test_m8_mechanical_loss import motion
from test_m8_ruler import points, revision, sid


def control(sign=1,jitter=0,offset=0.):
    r,s,_ = motion(.13,offset,u=.005,sign=sign,jitter=jitter)
    return review._result(r,s,dict(r['source'],sphere_setup=fixture()[2]['sphere_setup']),None)


@pytest.fixture(scope='module')
def balanced():
    return control()


@pytest.mark.parametrize('sign,jitter',[(1,0),(-1,830)])
def test_independent_analytic_projection(sign,jitter):
    r,s,_ = control(sign,jitter)
    d = r['force_balance']
    assert d['status']=='conditional' and not d['qualified'] and d['physical_residual_N'] is None
    g = d['runs'][0]
    assert g['isolated']['status']=='withheld' and g['inertia_overlap'] and g['loss_overlap']
    assert g['energy_total_N_s_m']['value']==r['energy_loss']['runs'][0]['coefficient_N_s_m']
    model = g['timing']
    assert model['relative_residual'] < .001 and model['excludes_zero']==0
    assert model['test_count']==2*r['weak_form']['runs'][0]['window_count']
    assert model['peak']==max(model['tests'],key=lambda p:abs(p['residual_N']))
    beta,w = .13,2*np.pi*1.2
    m = 7/(w*w+beta**2)
    assert model['mass_kg']['value']==pytest.approx(m,rel=.001)
    # Directly project the analytic forces using velocity and acceleration.
    # The production method uses measured position and integration by parts.
    for p in model['tests']:
        ticks = s['tick_us'][p['start']:p['stop']]
        t = (ticks-s['tick_us'][0])*1e-6
        z = 2*(t-t[0])/(t[-1]-t[0])-1
        taper = (1-z*z)**4
        wave = np.cos if p['phase']=='cosine' else np.sin
        phi = taper*wave(2*np.pi*z)/trapezoid(taper,t)
        amp = sign*.014*np.exp(-beta*t)
        x = amp*(np.cos(w*t)+beta/w*np.sin(w*t))
        v = -amp*(w+beta**2/w)*np.sin(w*t)
        a = -2*beta*v-(w**2+beta**2)*x
        assert p['spring_N']==pytest.approx(trapezoid(-7*x*phi,t),abs=1e-10)
        assert p['total_loss_N']==pytest.approx(trapezoid(-2*m*beta*v*phi,t),abs=5e-6)
        assert p['inertial_demand_N']==pytest.approx(trapezoid(m*a*phi,t),abs=6e-5)
        assert p['residual_N']==pytest.approx(p['spring_N']+p['total_loss_N']-p['inertial_demand_N'])
        assert p['range_N'][0] <= 0 <= p['range_N'][1]
    print('Analytic control sign, jitter (us), inertia (kg), RMS (N), relative residual',
          sign,jitter,model['mass_kg']['value'],model['rms_N'],model['relative_residual'])


def test_sign_and_equilibrium_invariance(balanced):
    original = balanced[0]['force_balance']['runs'][0]['timing']
    reverse = control(-1)[0]['force_balance']['runs'][0]['timing']
    for a,b in zip(original['tests'],reverse['tests'],strict=True):
        for key in ('spring_N','total_loss_N','inertial_demand_N','residual_N'):
            assert a[key]==pytest.approx(-b[key],abs=1e-12)
        assert a['range_N']==pytest.approx([-b['range_N'][1],-b['range_N'][0]])
    r,s,_ = deepcopy(balanced)
    s['displacement_mm'] += 1.7
    r['ruler']['reference_errors_mm']['eq'] += 1.7
    shifted = review._result(r,s,r['source'],None)[0]['force_balance']['runs'][0]['timing']
    assert shifted['relative_residual']==pytest.approx(original['relative_residual'])


def test_shared_scale_and_ruler_corners():
    weights = np.array([[[1.,2.,0.],[0.,1.,-1.]],[[4.,0.,1.],[1.,2.,3.]],
                        [[-31.,-5.,0.],[2.,-7.,2.]]])
    x = np.array([.003,-.001,.004])
    u = .0001
    windows = [(0,3,weights,weights@x,weights@x)]
    k = dict(value=7.,range=[6.,8.])
    c = dict(value=.07,range=[.06,.08])
    m = dict(value=.7,range=[.6,.8])
    model = balance._balance(windows,k,c,m,u,timing=True)
    for i,p in enumerate(model['tests']):
        values = []
        for stiffness,e0,*errors in product((6.,8.),*([(-u,u)]*4)):
            y = x+np.asarray(errors)-e0
            a,b,d = weights[:,i,:]@y
            values.append(stiffness*(-a+.01*b-.1*d))
        assert p['range_N']==pytest.approx([min(values),max(values)])
    assert model['status']=='conflict'


def test_wrong_sign_and_alternative_mass(balanced):
    r,s,_ = balanced
    turn = r['linear_damping']['runs'][0]
    windows = list(balance._windows(turn,r['weak_form']['runs'][0],s,.01))
    d = r['force_balance']
    g = d['runs'][0]
    args = d['stiffness_N_m'],g['energy_total_N_s_m'],g['timing']['mass_kg'],.000005
    ideal = balance._balance(windows,*args,timing=False)
    assert ideal['status']=='conditional' and ideal['relative_residual'] < .001
    # Reverse the projected acceleration. This cannot be hidden by the absolute norm.
    for _,_,weights,full,alternate in windows:
        weights[2] *= -1
        full[2] *= -1
        alternate[2] *= -1
    wrong = balance._balance(windows,*args,timing=False)
    assert wrong['status']=='conflict' and wrong['relative_residual']>1.9 and wrong['excludes_zero']>0


def test_sliding_loss_never_added_to_total():
    r = control(offset=.06)[0]
    assert r['mechanical_loss']['status']=='conditional'
    assert r['force_balance']['status']=='conflict'
    assert not r['force_balance']['runs'] and 'mechanical_loss' in r['force_balance']['competing']


@pytest.mark.parametrize('change',[
    'loss','mass','weak','friction','turn','time','projection','sign','calibration','setup','release',
    'zero','ruler','stage','gap','repair','spike','hash','demo','energy version','unreliable','travel',
    'sample','sensitivity','weak coefficient','overlap'])
def test_missing_or_mismatched_evidence(balanced,change):
    r,s,_ = deepcopy(balanced)
    src = r['source']
    turn,weak,energy,friction = (r[k]['runs'][0] for k in
        ('linear_damping','weak_form','energy_loss','mechanical_loss'))
    a = turn['start']
    if change=='loss': del energy['coefficient_N_s_m']
    if change=='mass': del turn['coefficient']['implied_mass_kg']
    if change=='weak': weak['windows'].pop()
    if change=='friction': friction['stop'] -= 1
    if change=='turn': energy['turns'][2]['row'] += 1
    if change=='time': s['tick_us'][a+5] += 20
    if change=='projection': weak['windows'][0]['moments'][0][2] *= -1
    if change=='sign': energy['coefficient_N_s_m'] *= -1
    if change=='calibration': src['spring_calibration']['k_Nm'] += .2
    if change=='setup': r['confinement']['setup']['setup'] = 'other'
    if change=='release': r['energy_loss']['release_row'] += 1
    if change=='zero': del r['ruler']['reference_errors_mm']['eq']
    if change=='ruler': r['weak_form']['revision'] = 'old'
    if change=='stage': s['stage'][a] = 'hold'
    if change=='gap': s['segment'][a+2:] += 1
    if change=='repair': s['reconstructed'][a] = True
    if change=='spike': s['spike_axes'][a] = 'Y'
    if change=='hash': src['input_hashes_match'] = False
    if change=='demo': src['origin'] = 'demo'
    if change=='energy version': r['energy_loss']['version'] = 'old'
    if change=='unreliable': s['reliable'][a+1] = False
    if change=='travel': r['confinement']['status'] = 'withheld'
    if change=='sample': s['displacement_mm'][a+1] += .1
    if change=='sensitivity': energy['coefficient_range_N_s_m'][0] = -1
    if change=='weak coefficient': weak['coefficient_N_s_m'] *= -1
    if change=='overlap': r['mechanical_loss']['runs'].append(deepcopy(friction))
    out = balance.compare(r,s,src)
    assert out['status']=='withheld' and not out['runs']
    assert out['reason'] and out['physical_residual_N'] is None


@pytest.mark.parametrize('key,status',[
    ('history_damping','conditional'),('nonlinear_damping','conditional'),('nonlinear_inverse','conditional'),
    ('weak_form','conflict'),('likelihood','conflict'),('buoyancy','ambiguous'),('history_force','conflict')])
def test_competing_evidence_is_preserved(balanced,key,status):
    r,s,_ = deepcopy(balanced)
    r[key]['status'] = status
    before = review._encoded(r)
    out = balance.compare(r,s,r['source'])
    assert out['status']=='conflict' and not out['runs']
    assert review._encoded(r)==before


def test_disjoint_ranges_not_pooled(balanced):
    r,s,_ = deepcopy(balanced)
    r['mechanical_loss']['runs'][0]['linear_total_N_s_m'] = [.4,.5]
    d = balance.compare(r,s,r['source'])
    assert d['status']=='conflict' and not d['runs'][0]['loss_overlap']
    assert d['runs'][0]['timing']['status']=='conditional'


def test_verified_ruler_alternatives_and_zip(sid,revision,monkeypatch):
    name = save_standard(sid,revision)
    before = storage.get_trial(name)
    trial = review.buffered(name)
    original = review._encoded(trial[0])
    quick = review.preview(trial)
    assert quick['force_balance']['provisional']
    result = review.refine(trial,quick['review_id'])
    assert review._encoded(trial[0])==original
    view = review.preview(result)
    d = view['force_balance']
    assert d['status']=='conflict' and not d['provisional'] and d['physical_residual_N'] is None
    g = d['runs'][0]
    assert g['timing']['status']=='conditional' and g['isolated']['status']=='conflict'
    assert not g['isolated']['timing_overlap'] and d['outside_calibration']
    assert 'tests' not in g['timing'] and 'tests' not in g['isolated']
    assert len(balance.preview(dict(d,runs=d['runs']*16))['runs'])==12
    with pytest.raises(ValueError,match='changed'):
        review.bundle(result,quick['review_id'])
    with ZipFile(io.BytesIO(review.bundle(result,view['review_id']))) as z:
        m = json.loads(z.read('manifest.json'))
        assert m['force_balance']==result[0]['force_balance']
        assert z.read('raw.csv')==trial[2].read_bytes()
        full = m['force_balance']['runs'][0]
        assert full['isolated']['mass_kg']==m['buoyancy']['added']['effective_kg']
        assert full['timing']['mass_kg']==m['buoyancy']['timing']['implied_kg']
        for key in ('timing','isolated'):
            model = full[key]
            assert len(model['tests'])==10 and model['peak']==g[key]['peak']
            print('Simulated standard',key,'kg, relative residual, exclusions, peak signed residual (N)',
                  model['mass_kg']['value'],model['relative_residual'],model['excludes_zero'],model['peak']['residual_N'])
        for left,right in zip(full['timing']['tests'],full['isolated']['tests'],strict=True):
            for key in ('start','stop','phase','spring_N','total_loss_N'):
                assert left[key]==right[key]
    for key in ('trial','interval','slack'):
        r,s,_ = deepcopy(result)
        if key=='trial': r['buoyancy']['sample']['trial'] = 'other'
        if key=='interval': r['buoyancy']['timing']['stop'] -= 1
        if key=='slack': r['spring_tension']['post_release']['status'] = 'ambiguous'
        out = balance.compare(r,s,r['source'])
        assert not out['runs'] and out['status']==('conflict' if key=='slack' else 'withheld')
    assert storage.get_trial(name)==before
    with monkeypatch.context() as patch:
        patch.setattr(balance,'VERSION','changed')
        assert review.buffered(name)[0]['review_id']!=quick['review_id']
    points(sid,'validation',[-10])
    changed = review.buffered(name)
    with pytest.raises(ValueError,match='changed'):
        review.bundle(changed,view['review_id'])
    with ZipFile(io.BytesIO(review.bundle(changed,changed[0]['review_id']))) as z:
        assert not json.loads(z.read('manifest.json'))['force_balance']['runs']
        assert z.read('raw.csv')==trial[2].read_bytes()
