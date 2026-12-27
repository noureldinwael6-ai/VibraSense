"""Independent time-domain controls and simulated, disposable signed-ruler evidence."""
import io
import json
from zipfile import ZipFile

import numpy as np
import pytest
from scipy.integrate import solve_ivp

from app import acquisition, history_damping as history, preprocessing_review as review, storage
from test_m8_linear_damping import oscillator
from test_m8_ruler import SENSOR, capture, points, revision, sample, sid


def motion(t, tau=.3125, coupling=37., sign=1):
    # Integrate the physical states directly, independent of the modal fit.
    def rhs(t, state):
        x,v,h = state
        return v,-66*x-coupling*h,v-h/tau
    sol = solve_ivp(rhs,(0,t[-1]),[sign*14.,0.,0.],t_eval=t,method='DOP853',rtol=1.e-11,atol=1.e-13)
    assert sol.success
    return sol.y


def save_memory_fixture(setup, model):
    e = sample(setup,ruler_revision=model['id'])
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,rows = capture()
    meta['capture_id'] = 3
    z = motion(np.arange(len(rows)-80)*.01)[0]
    for i,x in enumerate(z,start=80):
        rows[i] = (i,10000*i,round(20*x),round(-2*x),round(3*x),5,1)
    features,analysis,ok,reason = acquisition.analyze(e,meta,rows,'physical')
    assert ok,reason
    return storage.save_trial(e['id'],'physical',meta,rows,features,analysis,ok,reason,3)['id']


def simulated(tau=.3125,coupling=37.,jitter=0,noise=0.,sign=1,u=.025):
    r,s,_ = oscillator(jitter=jitter,release=83,uncertainty=u)
    s['stage'][18:78] = 'positive'
    t = (s['tick_us']-s['tick_us'][80])*1e-6
    x = np.full(len(t),14.*sign)
    if tau is None:
        x[80:] *= np.exp(-.52*t[80:])*np.cos(10*t[80:])
    else:
        x[80:] = motion(t[80:],tau,coupling,sign)[0]
    x[80:] += np.random.default_rng(63).normal(0,noise,len(x)-80)
    s['displacement_mm'] = .01+x
    return review._result(r,s,r['source'],None)


def refined(result):
    return review.refine(result,result[0]['review_id'])[0]


@pytest.mark.parametrize('tau,coupling,jitter,noise,sign',[
    (.3125,37.,0,0.,1),(.27,32.,1100,.01,-1),(.24,30.,650,.003,1)])
def test_known_exponential_memory_and_actual_rows(tau,coupling,jitter,noise,sign):
    trial = simulated(tau,coupling,jitter,noise,sign)
    r,s,_ = trial
    before = review._encoded(r)
    assert r['history_damping']['status']=='ready'
    advanced = refined(trial)
    assert review._encoded(r)==before and advanced['quick_id']==r['review_id']
    assert r['recovery']==advanced['recovery'] and r['linear_damping']==advanced['linear_damping']
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    d = advanced['history_damping']
    g = d['runs'][0]
    assert d['status']==g['status']=='conditional' and not d['qualified'],g['reason']
    ref = advanced['nonlinear_damping']['runs'][g['linear_run']]
    a,b = g['start'],g['stop']
    assert (a,b)==(ref['start'],ref['stop']) and g['observations']==b-a
    assert g['first_tick_us']==s['tick_us'][a]>2**32
    assert g['last_tick_us']==s['tick_us'][b-1]
    assert g['linear_rms_mm']==ref['linear']['residual_rms_mm']
    m = g['memory']
    assert m['converged'] and m['condition']<1000 and len(m['starts'])==2
    assert all(v['converged'] and v['evaluations']<=50 for v in m['starts'])
    err = np.asarray(m['residuals_mm'])
    assert len(err)==b-a and np.sqrt(np.mean(err**2))==pytest.approx(m['residual_rms_mm'])
    assert m['residual_rms_mm']<max(1e-7,noise*1.15)
    assert g['aicc_gain']==pytest.approx(ref['linear']['aicc']-m['aicc'])
    assert g['aicc_gain']>6 and g['rms_gain_mm']>.025
    assert g['tau_s']==pytest.approx(tau,rel=.015)
    assert g['coupling_per_s2']==pytest.approx(coupling,rel=.015)
    assert g['tau_range_s'][0]<tau<g['tau_range_s'][1]
    assert g['coupling_range_per_s2'][0]<coupling<g['coupling_range_per_s2'][1]
    assert g['implied_mass_kg']==pytest.approx(7./66.,rel=.01)
    assert g['history_check']['discrepancy_mm']<=g['history_check']['allowance_mm']
    if not noise:
        t = (s['tick_us'][80:b]-s['tick_us'][80])*1e-6
        expected = motion(t,tau,coupling,sign)
        np.testing.assert_allclose([m['initial_mm'],m['initial_velocity_mm_s'],m['initial_memory_mm']],
                                   expected[:,a-80],atol=1e-6)
        np.testing.assert_allclose(s['displacement_mm'][a:b]-.01-err,expected[0,a-80:],atol=1e-7)
    print('Synthetic tau (s), coupling (1/s^2), jitter (us), noise (mm), estimates, linear and memory RMS (mm)',
          tau,coupling,jitter,noise,g['tau_s'],g['coupling_per_s2'],g['linear_rms_mm'],m['residual_rms_mm'])


@pytest.mark.parametrize('jitter,noise',[(0,0.),(1000,.005)])
def test_ordinary_linear_control_has_no_resolved_memory(jitter,noise):
    d = refined(simulated(None,jitter=jitter,noise=noise))['history_damping']
    g = d['runs'][0]
    assert d['status']=='withheld' and g['linear_rms_mm']<.025
    assert 'tau_s' not in g and 'memory' not in g and 'linear residual' in g['reason']


@pytest.mark.parametrize('tau,jitter,noise',[(.24,650,.005),(None,1000,.009)])
def test_noisy_tail_without_steady_turns_keeps_recovery_refusal(tau,jitter,noise):
    r,s,_ = simulated(tau,30.,jitter,noise)
    d = r['history_damping']
    assert d['status']=='withheld' and not d['runs']
    assert 'steady period' in d['reason']==r['recovery']['results']['mechanical_damping']['reason']


@pytest.mark.parametrize('fault',['ruler','setup','uncertainty','equilibrium','repair','tick','hold','short',
                                  'unsteady','stage','weak','unaccepted','release'])
def test_quick_gates_do_not_run_memory_optimizer(monkeypatch,fault):
    monkeypatch.setattr(history,'least_squares',lambda *a,**k:pytest.fail('quick optimizer'))
    r,s,_ = simulated()
    source = r['source']
    if fault=='ruler':r.pop('ruler')
    if fault=='setup':source['oscillator_setup']['setup']='other'
    if fault=='uncertainty':r['ruler']['uncertainty_mm']=0.
    if fault=='equilibrium':r['references']['equilibrium']=None
    if fault=='repair':s['reconstructed'][50]=True
    if fault=='tick':s['tick_us'][104:]+=50000
    if fault=='hold':s['stage'][:83]='pre_release'
    if fault=='short':s['stage'][:62]='pre_release'
    if fault=='unsteady':s['displacement_mm'][50]+=1
    if fault=='stage':s['stage'][93]='rest_candidate'
    if fault=='weak':s['displacement_mm']*=.001
    if fault=='unaccepted':source['accepted']=False
    if fault=='release':r['release_row']=None
    updated = review._result(r,s,source,None)[0]
    d = updated['history_damping']
    assert d['status']=='withheld' and d['reason']
    assert all(g['status']!='ready' for g in d['runs'])


@pytest.mark.parametrize('fault,reason',[('prior','little recorded'),('mismatch','conflicts'),('grid','grid'),('limit','converge'),
                                         ('numerical','Numerical'),('ambiguous','sensitivity'),('seeds','starting rates')])
def test_history_refusals_preserve_linear_reference(monkeypatch,fault,reason):
    r,s,_ = simulated(u=.175 if fault=='ambiguous' else .025,tau=.24 if fault=='ambiguous' else .3125)
    if fault=='prior':s['stage'][:54]='pre_release'
    if fault=='grid':s['displacement_mm'][:80]*=-1
    if fault=='mismatch':
        s['displacement_mm'][:80]-=5
        s['displacement_mm'][80:100]-=np.linspace(5,0,20)
    if fault=='limit':monkeypatch.setitem(history.LIMITS,'max_evaluations',1)
    if fault=='numerical':
        def fail(*a,**k):
            raise np.linalg.LinAlgError()
        monkeypatch.setattr(history,'least_squares',fail)
    if fault=='seeds':
        solve = history.least_squares
        def diverge(*a,**k):
            fit = solve(*a,**k)
            if a[1][5]>2:fit.x[5]*=2
            return fit
        monkeypatch.setattr(history,'least_squares',diverge)
    result = review._result(r,s,r['source'],None)
    advanced = refined(result)
    d = advanced['history_damping']
    g = d['runs'][0]
    assert d['status']==('conflict' if fault=='mismatch' else 'withheld'),g['reason']
    assert 'tau_s' not in g and reason in g['reason']
    assert advanced['nonlinear_damping']['runs'][0]['linear']['status']=='fitted'


def test_competing_quadratic_support_is_kept_separate():
    trial = simulated()
    r,s,_ = trial
    drag = refined(trial)['nonlinear_damping']
    drag['runs'][0]['status']='conditional'
    d = history.refine(r,s,drag)
    g = d['runs'][0]
    assert d['status']==g['status']=='conflict' and 'quadratic' in g['reason']
    assert 'tau_s' not in g and 'coupling_per_s2' not in g


def test_ruler_to_preview_and_export(sid,revision,monkeypatch):
    name = save_memory_fixture(sid,revision)
    before = storage.get_trial(name)
    trial = review.buffered(name)
    quick = review.preview(trial)
    assert quick['history_damping']['status']=='ready'
    result = review.refine(trial,quick['review_id'])
    view = review.preview(result)
    d = view['history_damping']
    assert d['status']=='conditional' and not d['qualified']
    g = d['runs'][0]
    assert g['tau_s']==pytest.approx(.3125,rel=.02) and 'residuals_mm' not in g['memory']
    assert (d['hold_start'],d['hold_stop'],d['release_row'])==(18,78,83)
    full = result[0]['history_damping']
    assert len(history.preview(dict(full,runs=full['runs']*18))['runs'])==12
    with ZipFile(io.BytesIO(review.bundle(result,view['review_id']))) as z:
        saved = json.loads(z.read('manifest.json'))
        assert saved['history_damping']==full
        assert z.read('raw.csv')==trial[2].read_bytes()
        assert len(full['runs'][0]['memory']['residuals_mm'])==g['observations']
    print('Simulated ruler, rows, tau (s), sensitivity, coupling (1/s^2), sensitivity, RMS linear and memory (mm)',
          g['start'],g['stop']-1,g['tau_s'],g['tau_range_s'],g['coupling_per_s2'],g['coupling_range_per_s2'],
          g['linear_rms_mm'],g['memory']['residual_rms_mm'])
    with monkeypatch.context() as patch:
        patch.setattr(history,'VERSION','changed')
        assert review.buffered(name)[0]['review_id']!=quick['review_id']
    points(sid,'validation',[-10])
    changed = review.buffered(name)
    assert changed[0]['history_damping']['status']=='withheld'
    with pytest.raises(ValueError,match='changed'):
        review.refine(changed,quick['review_id'])
    assert storage.get_trial(name)==before
