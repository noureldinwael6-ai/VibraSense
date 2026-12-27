"""Offline signed restoring-force controls and read-only trial replay."""
import csv
import hashlib
import io
import json
from copy import deepcopy
from itertools import product
from zipfile import ZipFile

import numpy as np
import pytest

from app import preprocessing_review as review, restoring_force as force, spring_tension, storage
from test_m8_confinement import fixture
from test_m8_nonlinear_inverse import simulated, save_inverse_fixture
from test_m8_ruler import points, revision, sid
from test_m8_spring_tension import calibration


def control(*args):
    r,s,_ = simulated(*args)
    r['ruler']['coordinate'] = 'mm from equilibrium, positive down'
    src = dict(r['source'],input_hashes_match=True,sphere_setup=fixture()[2]['sphere_setup'],
               spring_calibration=spring_tension.calibration(calibration(7.,.1),'fixture'))
    trial = review._result(r,s,src,None)
    before = review._encoded(r)
    result = review.refine(trial,r['review_id'])
    assert before == review._encoded(r)
    assert result[0]['spring_tension'] == r['spring_tension']
    assert result[0]['recovery'] == r['recovery']
    return result[:2]


@pytest.fixture(scope='module')
def hardening():
    return control(1000.)


def test_linear_control():
    r,s = control(0.)
    model = r['restoring_force']
    assert model['status'] == 'withheld' and not model['runs']
    assert force.columns(model,s) == {}  # Linear sufficiency cannot identify k3.


@pytest.mark.parametrize('ratio,q,beta,sign,jitter,noise',[
    (1000.,0.,.26,1,0,0.),(-700.,0.,.26,-1,1100,.007),(900.,5.,.16,1,0,0.)])
def test_signed_control(hardening,ratio,q,beta,sign,jitter,noise):
    r,s = hardening if ratio == 1000. else control(ratio,q,beta,sign,jitter,noise)
    d = r['restoring_force']
    assert d['status'] == 'conditional' and not d['qualified']
    g = d['runs'][0]
    assert g['selected'] == ('joint' if q else 'cubic')
    assert g['response'] == ('hardening' if ratio > 0 else 'softening')
    a,b = g['start'],g['stop']
    cols = force.columns(d,s)
    for values in cols.values():
        assert np.isnan(values[:a]).all() and np.isnan(values[b:]).all()
        assert np.isfinite(values[a:b]).all()
    x = (s['displacement_mm'][a:b]-.01)*.001
    assert np.allclose(cols['restoring_linear_N'][a:b],-7*x)
    assert np.allclose(cols['restoring_cubic_N'][a:b],-7*ratio*x**3,rtol=.02)
    assert np.allclose(cols['restoring_N'][a:b],-7*x*(1+ratio*x*x),rtol=.005)
    assert np.allclose(cols['tangent_N_m'][a:b],7*(1+3*ratio*x*x),rtol=.025)
    assert g['minimum']['restoring_N'] > 0 > g['maximum']['restoring_N']
    assert g['checked_mm'] == pytest.approx([1000*x.min()-.05,1000*x.max()+.05])
    assert g['tangent_range_N_m'][0] > 0
    assert g['tangent_range_N_m'][0 if ratio > 0 else 1] == pytest.approx(6.9 if ratio > 0 else 7.1)
    for p in (g['minimum'],g['maximum']):
        # Independent corner calculation from k3/k, keeping the calibration slope shared.
        xs = [(p['displacement_mm']+e)*.001 for e in (-.05,.05)]
        samples = [(y,k,k*h/(g['scale_mm']*.001)**2)
                   for y,k,h in product(xs,(6.9,7.1),g['fraction']['range'])]
        f = [-k*y-c*y**3 for y,k,c in samples]
        t = [k+3*c*y**2 for y,k,c in samples]
        assert [p['restoring_low_N'],p['restoring_high_N']] == pytest.approx([min(f),max(f)])
        assert [p['tangent_low_N_m'],p['tangent_high_N_m']] == pytest.approx([min(t),max(t)])
    print('Synthetic',g['response'],g['selected'],'force at min/max x (N)',
          g['minimum']['restoring_N'],g['maximum']['restoring_N'],'tangent bounds (N/m)',*g['tangent_range_N_m'])


def test_zero_crossing(hardening):
    d = hardening[0]['restoring_force']
    v = force._evaluate(np.array([0.,.01]),d,d['runs'][0])
    assert v['restoring_N'][0] == 0 and v['tangent_N_m'][0] == 7
    assert np.all(v['tangent_low_N_m'] == 6.9)
    assert np.all(v['restoring_low_N'] < 0) and np.all(v['restoring_high_N'] > 0)


@pytest.mark.parametrize('change',[
    'missing calibration','missing zero','stiffness','uncertain k','setup','revision','release',
    'clock','rows','scale','coefficient','range','unconverged','repaired','gap','overlap','unverified',
    'ambiguous travel','no support','competing'])
def test_refusals_preserve_inverse(hardening,change):
    r,s = deepcopy(hardening)
    src,inv = r['source'],r['nonlinear_inverse']
    g = inv['runs'][0]
    a = g['start']
    if change == 'missing calibration': del src['spring_calibration']
    if change == 'missing zero': del r['ruler']['reference_errors_mm']['eq']
    if change == 'stiffness': src['spring_calibration']['k_Nm'] += .1
    if change == 'uncertain k': src['oscillator_setup']['k_u_Nm'] = src['spring_calibration']['k_u_Nm'] = 7.
    if change == 'setup': src['spring_calibration']['setup'] = 'different'
    if change == 'revision': inv['revision'] = 'older'
    if change == 'release': inv['release_row'] += 1
    if change == 'clock': s['tick_us'][a] += 1
    if change == 'rows': g['observations'] -= 1
    if change == 'scale': g['scale_mm'] += .001
    if change == 'coefficient': g['cubic_N_m3'] *= -1
    if change == 'range': g['cubic_range_N_m3'][0] -= 1
    if change == 'unconverged': g['cubic']['converged'] = False
    if change == 'repaired': s['reconstructed'][a+3] = True
    if change == 'gap': s['segment'][a+1:] += 1
    if change == 'overlap': inv['runs'].append(deepcopy(g))
    if change == 'unverified': src['input_hashes_match'] = False
    if change == 'ambiguous travel': r['confinement']['status'] = 'ambiguous'
    if change == 'no support': g['status'] = 'withheld'
    if change == 'competing': inv['status'] = 'conflict'
    before = review._encoded(inv)
    d = force.compare(r,s,src,inv)
    assert d['status'] == ('conflict' if change == 'competing' else 'withheld')
    assert d['reason'] and not force.columns(d,s)
    assert before == review._encoded(inv)


@pytest.mark.parametrize('h,dh,expected',[(.01,.01,'withheld'),(.39,.02,'withheld'),(-.19,.01,'conflict')])
def test_sensitivity_boundaries(hardening,h,dh,expected):
    r,s = deepcopy(hardening)
    inv = r['nonlinear_inverse']
    g = inv['runs'][0]
    g['cubic'].update(cubic_fraction=h,cubic_sensitivity=dh)
    length2 = (g['scale_mm']*.001)**2
    g['cubic_N_m3'] = 7*h/length2
    values = [k*f/length2 for k,f in product((6.9,7.1),(h-dh,h+dh))]
    g['cubic_range_N_m3'] = [min(values),max(values)]
    if expected == 'conflict':
        # Stable at both sampled extrema. The enlarged interval crosses zero tangent stiffness.
        inv['uncertainty_mm'] = r['ruler']['uncertainty_mm'] = r['confinement']['ruler_u_mm'] = 2.
        r['linear_damping']['uncertainty_mm'] = 2.
    d = force.compare(r,s,r['source'],inv)
    assert d['status'] == expected and not force.columns(d,s)
    assert (d['runs'][0]['tangent_range_N_m'][0] <= 0) == (expected == 'conflict')


def test_review_and_download(sid,revision,monkeypatch):
    name = save_inverse_fixture(sid,revision)
    before = storage.get_trial(name)
    trial = review.buffered(name)
    quick = review.preview(trial)
    assert quick['restoring_force']['status'] == 'ready'
    with ZipFile(io.BytesIO(review.bundle(trial,quick['review_id']))) as z:
        assert b'restoring_N' not in z.read('processed.csv').splitlines()[0]
    result = review.refine(trial,quick['review_id'])
    view = review.preview(result)
    model = view['restoring_force']
    assert model['status'] == 'conditional' and not model['qualified']
    assert view['spring_tension']['status'] == 'withheld'
    with pytest.raises(ValueError,match='changed'):
        review.bundle(result,quick['review_id'])
    with ZipFile(io.BytesIO(review.bundle(result,view['review_id']))) as z:
        m = json.loads(z.read('manifest.json'))
        assert m['restoring_force'] == model and m['quick_id'] == quick['review_id']
        assert m['processed_sha256'] == hashlib.sha256(z.read('processed.csv')).hexdigest()
        assert z.read('raw.csv') == trial[2].read_bytes()
        rows = list(csv.DictReader(z.read('processed.csv').decode().splitlines()))
        run = model['runs'][0]
        for i,row in enumerate(rows):
            assert bool(row['restoring_N']) == (run['start'] <= i < run['stop'])
        for p in (run['minimum'],run['maximum']):
            assert float(rows[p['row']]['restoring_N']) == p['restoring_N']
            assert float(rows[p['row']]['tangent_N_m']) == p['tangent_N_m']
        assert 'spring_demand_N' not in m['columns']
    assert storage.get_trial(name) == before
    with monkeypatch.context() as patch:
        patch.setattr(force,'VERSION','changed')
        assert review.buffered(name)[0]['review_id'] != quick['review_id']
    points(sid,'validation',[-10])
    changed = review.buffered(name)
    assert changed[0]['restoring_force']['status'] == 'withheld'
    with pytest.raises(ValueError,match='changed'):
        review.bundle(changed,view['review_id'])
    with ZipFile(io.BytesIO(review.bundle(changed,changed[0]['review_id']))) as z:
        assert b'restoring_N' not in z.read('processed.csv').splitlines()[0]
        assert z.read('raw.csv') == trial[2].read_bytes()
