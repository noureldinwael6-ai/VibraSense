"""Independent Duffing controls and disposable signed ruler trials. No device access."""
import io
import json
from zipfile import ZipFile

import numpy as np
import pytest
from scipy.integrate import solve_ivp

from app import (acquisition, nonlinear_damping as drag, nonlinear_inverse as inverse,
                 preprocessing_review as review, storage)
from test_m8_linear_damping import oscillator
from test_m8_ruler import SENSOR, capture, points, revision, sample, sid


def motion(t, ratio=1000., q=0., beta=.26, sign=1):
    """Adaptive solution in metres. ratio is k3/k in 1/m²."""
    def rhs(t, state):
        x,v = state
        return v,-100*x*(1+ratio*x*x)-2*beta*v-q*abs(v)*v
    sol = solve_ivp(rhs,(0,t[-1]),[sign*.014,0.],t_eval=t,method='DOP853',rtol=1e-11,atol=1e-13)
    assert sol.success
    return sol.y[0]*1000


def save_inverse_fixture(setup, model):
    e = sample(setup,ruler_revision=model['id'])
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,rows = capture()
    meta['capture_id'] = 4
    z = motion(np.arange(len(rows)-80)*.01)
    for i,x in enumerate(z,start=80):
        rows[i] = (i,10000*i,round(20*x),round(-2*x),round(3*x),5,1)
    features,analysis,ok,reason = acquisition.analyze(e,meta,rows,'physical')
    assert ok,reason
    return storage.save_trial(e['id'],'physical',meta,rows,features,analysis,ok,reason,4)['id']


def simulated(ratio=1000., q=0., beta=.26, sign=1, jitter=0, noise=0., u=.025):
    r,s,_ = oscillator(jitter=jitter,uncertainty=u)
    t = (s['tick_us']-s['tick_us'][0])*1e-6
    eps = np.random.default_rng(74).normal(0.,noise,len(t))
    s['displacement_mm'] = .01+motion(t,ratio,q,beta,sign)+eps
    return review._result(r,s,r['source'],None)


def refined(trial):
    return review.refine(trial,trial[0]['review_id'])[0]


@pytest.mark.parametrize('ratio,q,beta,sign,jitter,noise',[
    (1000.,0.,.26,1,0,0.),(-700.,0.,.26,-1,1100,.007),
    (900.,5.,.16,1,0,0.),(800.,5.,.16,-1,850,.007)])
def test_signed_stiffness_and_drag_on_original_ticks(ratio,q,beta,sign,jitter,noise):
    trial = simulated(ratio,q,beta,sign,jitter,noise)
    r,s,_ = trial
    before = review._encoded(r)
    assert r['nonlinear_inverse']['status']=='ready'
    advanced = refined(trial)
    assert review._encoded(r)==before and advanced['quick_id']==r['review_id']
    assert r['recovery']==advanced['recovery'] and r['linear_damping']==advanced['linear_damping']
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    d = advanced['nonlinear_inverse']
    g = d['runs'][0]
    assert d['status']==g['status']=='conditional' and not d['qualified'],g['reason']
    assert g['selected']==('joint' if q else 'cubic')
    ref = advanced['nonlinear_damping']['runs'][g['linear_run']]
    a,b = g['start'],g['stop']
    assert (a,b)==(ref['start'],ref['stop']) and g['steps']==ref['steps']
    assert g['first_tick_us']==s['tick_us'][a]>2**32 and g['last_tick_us']==s['tick_us'][b-1]
    assert g['linear_rms_mm']==ref['linear']['residual_rms_mm']
    assert g['quadratic_rms_mm']==ref['quadratic']['residual_rms_mm']
    f = g[g['selected']]
    assert len(f['starts'])==2 and f['parameters']==(6 if q else 5)
    assert f['starts'][0]['normalized_seed'][-1]<0<f['starts'][1]['normalized_seed'][-1]
    assert all(h['converged'] and h['evaluations']<=40 for h in f['starts'])
    assert max(f['start_spread'].values())<.03 and f['condition']<1000.
    assert f['step_error_mm']<=.1*d['uncertainty_mm']
    for gain in f['improvements'].values():
        assert gain['resolved'] and gain['aicc']>=6 and gain['rms_mm']>=gain['required_mm']
    assert g['implied_mass_kg']==pytest.approx(.07,rel=.001)
    assert g['cubic_N_m3']==pytest.approx(7*ratio,rel=.004 if noise else 1e-5)
    assert g['cubic_range_N_m3'][0]<7*ratio<g['cubic_range_N_m3'][1]
    assert f['beta_per_s']==pytest.approx(beta,abs=.001)
    assert f['natural_rad_s']==pytest.approx(10.,rel=.001)
    if q:
        assert {'linear','quadratic','cubic'}==set(f['improvements'])
        assert f['q_per_m']==pytest.approx(q,abs=.01)
        assert f['q_per_m']>f['q_sensitivity_per_m']
    else:
        assert 'joint' not in g and 'q_per_m' not in f
    e = np.asarray(f['residuals_mm'])
    assert len(e)==b-a==g['observations'] and np.sqrt(np.mean(e**2))==pytest.approx(f['residual_rms_mm'])
    # Reintegrate the exported initial state in SI with an independent adaptive solver.
    t = (s['tick_us'][a:b]-s['tick_us'][a])*1e-6
    def rhs(t,state):
        x,v = state
        force = 7*x+g['cubic_N_m3']*x**3
        return v,-force/g['implied_mass_kg']-2*f['beta_per_s']*v-f.get('q_per_m',0.)*abs(v)*v
    initial = [f['initial_mm']*.001,f['initial_velocity_mm_s']*.001]
    sol = solve_ivp(rhs,(0,t[-1]),initial,t_eval=t,method='DOP853',rtol=1.e-10,atol=1.e-12)
    assert sol.success
    np.testing.assert_allclose(s['displacement_mm'][a:b]-.01-e,sol.y[0]*1000,atol=.0001)
    print('Target k3 (N/m^3), q (1/m), jitter (us), noise (mm), estimated k3, range, q, RMS (mm)',
          7*ratio,q,jitter,noise,g['cubic_N_m3'],g['cubic_range_N_m3'],f.get('q_per_m'),f['residual_rms_mm'])


@pytest.mark.parametrize('ratio,q',[(0.,0.),(30.,0.),(0.,6.)])
def test_simpler_or_unresolved_models_are_retained(ratio,q):
    advanced = refined(simulated(ratio,q,noise=.006,jitter=700))
    g = advanced['nonlinear_inverse']['runs'][0]
    assert g['status']=='withheld' and 'cubic_N_m3' not in g
    assert 'within ruler uncertainty' in g['reason']
    if q:
        assert advanced['nonlinear_damping']['status']=='conditional'


def test_unresolved_drag_does_not_get_a_second_coefficient():
    d = refined(simulated(1000.,2.,.16,u=.13))['nonlinear_inverse']
    g = d['runs'][0]
    assert g['selected']=='cubic' and g['cubic']['residual_rms_mm']<=d['uncertainty_mm']
    assert 'joint' not in g and 'q_per_m' not in g['cubic']
    assert g['cubic_range_N_m3'][0]<7000<g['cubic_range_N_m3'][1]


@pytest.mark.parametrize('fault',['setup','mass','calibration','release','equilibrium','uncertainty','clock',
                                  'repair','stage','weak','unaccepted','simulated'])
def test_no_inverse_solver_in_quick_or_ineligible_reviews(monkeypatch,fault):
    monkeypatch.setattr(drag,'least_squares',lambda *a,**k:pytest.fail('Unexpected solver'))
    r,s,_ = oscillator()
    assert r['nonlinear_inverse']['status']=='ready'
    source = r['source']
    if fault=='setup':source['oscillator_setup']['setup']='other'
    if fault=='mass':source['oscillator_setup']['mass_kg']=.2
    if fault=='calibration':r.pop('ruler')
    if fault=='release':r['release_row']=None
    if fault=='equilibrium':r['references']['equilibrium']=None
    if fault=='uncertainty':r['ruler']['uncertainty_mm']=0.
    if fault=='clock':s['tick_us'][110:]+=50000
    if fault=='repair':s['reconstructed'][125]=True
    if fault=='stage':s['stage'][110]='rest_candidate'
    if fault=='weak':s['displacement_mm']*=.001
    if fault=='unaccepted':source['accepted']=False
    if fault=='simulated':source['origin']='synthetic'
    result = review._result(r,s,source,None)
    d = result[0]['nonlinear_inverse']
    assert d['status'] in ('withheld','conflict') and d['reason']
    assert all(g['status']!='ready' for g in d['runs'])


@pytest.fixture(scope='module')
def reference():
    r,s,_ = simulated()
    return r,s,drag.refine(r,s)


@pytest.mark.parametrize('fault,reason',[('limit','converge'),('numerical','Numerical'),('starts','incompatible'),
                                         ('history','Competing'),('likelihood','Competing')])
def test_failures_and_competing_evidence_preserve_reference(reference,monkeypatch,fault,reason):
    r,s,nonlinear = reference
    before = review._encoded(nonlinear)
    history = dict(status='withheld',runs=[])
    inference = dict(status='withheld',runs=[])
    if fault=='limit':monkeypatch.setitem(drag.LIMITS,'max_evaluations',1)
    if fault=='numerical':
        def fail(*a,**k):
            raise np.linalg.LinAlgError()
        monkeypatch.setattr(drag,'least_squares',fail)
    if fault=='starts':
        original = drag._fit
        def diverge(*a,**k):
            result = original(*a,**k)
            if a[-1][-1]>0:
                result['cubic_fraction'] *= 1.2
            return result
        monkeypatch.setattr(drag,'_fit',diverge)
    if fault in ('history','likelihood'):
        competing = history if fault=='history' else inference
        competing['runs'].append(dict(linear_run=0,status='conditional'))
    d = inverse.refine(r,s,nonlinear,history,inference)
    g = d['runs'][0]
    assert d['status'] in ('withheld','conflict') and reason in g['reason'],g['reason']
    assert 'cubic_N_m3' not in g and before==review._encoded(nonlinear)


@pytest.mark.parametrize('change,reason',[(dict(cubic_sensitivity=.2),'sensitivity'),
    (dict(cubic_fraction=-.20,cubic_sensitivity=.14),'slope'),
    (dict(q_sensitivity_per_m=5.),'cannot be separated'),(dict(natural_rad_s=20.),'inertia')])
def test_physical_sensitivity_guards(change,reason):
    fit = dict(cubic_fraction=.1,cubic_sensitivity=.01,natural_rad_s=10.,omega_sensitivity_rad_s=.01,
               beta_per_s=.2,beta_sensitivity_per_s=.01,q_per_m=4.,q_sensitivity_per_m=.1,
               residual_rms_mm=.01,max_abs_residual_mm=.03)
    fit.update(change)
    g = inverse._physical(dict(status='withheld',scale_mm=14.,joint=fit),'joint',
                          dict(k_Nm=7.,k_u_Nm=.1,mass_kg=.025),.025,26.)
    assert g['status'] in ('withheld','conflict') and reason in g['reason']
    assert 'cubic_N_m3' not in g


def test_ruler_inverse_review_and_export(sid,revision,monkeypatch):
    name = save_inverse_fixture(sid,revision)
    before = storage.get_trial(name)
    trial = review.buffered(name)
    quick = review.preview(trial)
    assert quick['nonlinear_inverse']['status']=='ready'
    result = review.refine(trial,quick['review_id'])
    view = review.preview(result)
    d = view['nonlinear_inverse']
    g = d['runs'][0]
    assert d['status']=='conditional' and not d['qualified']
    assert g['cubic_N_m3']==pytest.approx(7000.,rel=.005)
    assert 'starts' not in g['cubic'] and 'residuals_mm' not in g['cubic']
    full = result[0]['nonlinear_inverse']
    assert len(inverse.preview(dict(full,runs=full['runs']*16))['runs'])==12
    with ZipFile(io.BytesIO(review.bundle(result,view['review_id']))) as z:
        manifest = json.loads(z.read('manifest.json'))
        assert manifest['nonlinear_inverse']==full
        assert z.read('raw.csv')==trial[2].read_bytes()
        f = full['runs'][0]['cubic']
        assert len(f['starts'])==2 and len(f['residuals_mm'])==g['observations']
    print('Simulated ruler rows, k3 (N/m^3), sensitivity, RMS linear and cubic (mm)',
          g['start'],g['stop']-1,g['cubic_N_m3'],g['cubic_range_N_m3'],g['linear_rms_mm'],f['residual_rms_mm'])
    with monkeypatch.context() as patch:
        patch.setattr(inverse,'VERSION','changed')
        assert review.buffered(name)[0]['review_id']!=quick['review_id']
    points(sid,'validation',[-10])
    changed = review.buffered(name)
    assert changed[0]['nonlinear_inverse']['status']=='withheld'
    with pytest.raises(ValueError,match='changed'):
        review.refine(changed,quick['review_id'])
    assert storage.get_trial(name)==before
