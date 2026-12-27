"""Synthetic likelihood controls. All signed-ruler trials use a disposable profile."""
import io
import json
import math
from zipfile import ZipFile

import numpy as np
import pytest
from scipy.optimize import least_squares

from app import likelihood, preprocessing_review as review, storage
from test_m8_linear_damping import oscillator, save_ruler_fixture
from test_m8_nonlinear_damping import simulated as quadratic
from test_m8_ruler import points, revision, sid


def control(beta=.22,hz=1.6,jitter=0,noise=0.,sign=1,u=.025,rho=0.,offset=0.):
    r,s,_ = oscillator(beta,hz,jitter,u,sign=sign)
    eps = np.random.default_rng(413).normal(0,noise,len(s['tick_us']))
    if rho:
        for i in range(1,len(eps)):
            eps[i] = rho*eps[i-1]+np.sqrt(1-rho**2)*eps[i]
    s['displacement_mm'] += eps+offset
    return review._result(r,s,r['source'],None)

def refined(result):
    return review.refine(result,result[0]['review_id'])[0]


@pytest.mark.parametrize('beta,hz,jitter,noise,sign',[
    (.22,1.6,0,0.,1),(.32,1.3,1150,.009,-1),(.28,1.6,850,.006,1)])
def test_profile_and_independent_nuisance_fit(beta,hz,jitter,noise,sign):
    result = control(beta,hz,jitter,noise,sign)
    r,s,_ = result
    before = review._encoded(r)
    assert r['likelihood']['status']=='ready'
    advanced = refined(result)
    assert before==review._encoded(r) and advanced['quick_id']==r['review_id']
    for key in ('linear_damping','energy_loss','weak_form','recovery'):
        assert r[key]==advanced[key]
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    d = advanced['likelihood']
    g = d['runs'][0]
    assert d['status']==g['status']=='conditional' and not d['qualified'],g['reason']
    ref = advanced['nonlinear_damping']['runs'][g['linear_run']]
    a,b = g['start'],g['stop']
    assert (a,b)==(ref['start'],ref['stop'])
    assert g['first_tick_us']==s['tick_us'][a]>2**32 and g['last_tick_us']==s['tick_us'][b-1]
    assert g['refit_beta_per_s']==ref['linear']['beta_per_s']
    assert g['turn_beta_per_s']==r['linear_damping']['runs'][g['linear_run']]['beta_per_s']
    assert g['convergence']=='profiled' and len(g['starts'])==2 and g['condition']<1000
    assert g['beta_per_s']==pytest.approx(beta,abs=.0001 if noise else 1e-9)
    assert g['damped_rad_s']==pytest.approx(2*np.pi*hz,abs=.0003)
    assert g['implied_mass_kg']==pytest.approx(7/(beta**2+(2*np.pi*hz)**2),rel=.001)
    assert g['support_per_s'][0]<beta<g['support_per_s'][1]
    assert g['double_sigma_support_per_s'][0]<g['support_per_s'][0]
    assert g['double_sigma_support_per_s'][1]>g['support_per_s'][1]
    assert [v['zero_shift_mm'] for v in g['zero_checks']]==[-d['sigma_mm'],d['sigma_mm']]
    t = (s['tick_us'][a:b]-s['tick_us'][a])*1e-6
    x = s['displacement_mm'][a:b]-d['equilibrium_mm']
    def error(p, rate):
        amplitude,phase,w = p
        return x-amplitude*np.exp(-rate*t)*np.cos(w*t-phase)
    start = [math.hypot(g['cos_mm'],g['sin_mm']),math.atan2(g['sin_mm'],g['cos_mm']),g['damped_rad_s']]
    residual = error(start,g['beta_per_s'])
    np.testing.assert_allclose(g['residuals_mm'],residual,atol=1e-12)
    assert len(residual)==g['observations']==b-a
    rss = residual@residual
    assert g['residual_rms_mm']==pytest.approx(math.sqrt(rss/len(t)))
    if noise:
        assert len(g['correlations'])==10 and g['max_abs_correlation']<g['correlation_limit']
    else:
        assert not g['correlations'] and g['max_abs_correlation'] is None
    profile = g['profile']
    assert len(profile)==g['profile_points'] and profile==sorted(profile,key=lambda p:p['beta_per_s'])
    for scale,interval in [(1,g['support_per_s']),(2,g['double_sigma_support_per_s'])]:
        for rate in interval:
            # Independently optimize amplitude, phase and frequency together at each edge.
            fit = least_squares(error,start,args=(rate,))
            assert fit.success
            sigma = scale*d['sigma_mm']
            ratio = math.exp((rss-2*fit.cost)/(2*sigma*sigma))
            assert ratio==pytest.approx(.125,rel=1e-5)
            point = next(p for p in profile if p['beta_per_s']==rate)
            assert point['rss_mm2']==pytest.approx(2*fit.cost,rel=1e-6)
            assert point['log_likelihood_drop']==pytest.approx(scale**2*math.log(8),rel=1e-5)
    print('Target beta (/s), jitter (us), noise (mm), estimate, support and double-scale support',
          beta,jitter,noise,g['beta_per_s'],g['support_per_s'],g['double_sigma_support_per_s'])


@pytest.mark.parametrize('rho',[.88,-.75])
def test_serial_correlation_blocks_independent_likelihood(rho):
    d = refined(control(noise=.004,rho=rho))['likelihood']
    g = d['runs'][0]
    assert d['status']=='withheld' and 'correlated' in g['reason']
    assert np.sign(g['correlations'][0])==np.sign(rho)
    assert g['max_abs_correlation']>g['correlation_limit'] and 'support_per_s' not in g


def test_displacement_offset_is_not_a_free_intercept():
    g = refined(control(offset=.01))['likelihood']['runs'][0]
    assert g['status']=='withheld' and 'offset' in g['reason']
    assert abs(g['mean_residual_mm'])>g['mean_limit_mm'] and 'support_per_s' not in g


def test_quadratic_competitor_keeps_the_comparisons_separate():
    r = refined(quadratic(q=3.))
    assert r['nonlinear_damping']['status']=='conditional'
    d = r['likelihood']
    assert d['status']=='conflict' and 'support_per_s' not in d['runs'][0]
    assert 'Competing' in d['runs'][0]['reason']


@pytest.mark.parametrize('fault',['ruler','setup','mass','uncertainty','zero','release','repair','clock','stage',
                                  'weak','unaccepted','simulated'])
def test_quick_review_only_checks_eligibility(monkeypatch,fault):
    def fail(*a,**k):
        pytest.fail('Quick review attempted likelihood inference')
    monkeypatch.setattr(likelihood,'least_squares',fail)
    monkeypatch.setattr(likelihood,'minimize_scalar',fail)
    r,s,_ = oscillator()
    assert r['likelihood']['status']=='ready'
    source = r['source']
    if fault=='ruler':r.pop('ruler')
    if fault=='setup':source['oscillator_setup']['setup']='other'
    if fault=='mass':source['oscillator_setup']['mass_kg']=.2
    if fault=='uncertainty':r['ruler']['uncertainty_mm']=0.
    if fault=='zero':r['references']['equilibrium']=None
    if fault=='release':r['release_row']=None
    if fault=='repair':s['reconstructed'][170]=True
    if fault=='clock':s['tick_us'][100:]+=80000
    if fault=='stage':s['stage'][140]='rest_candidate'
    if fault=='weak':s['displacement_mm']*=.001
    if fault=='unaccepted':source['accepted']=False
    if fault=='simulated':source['origin']='synthetic'
    d = review._result(r,s,source,None)[0]['likelihood']
    assert d['status'] in ('withheld','conflict') and not d['qualified'] and d['reason']
    assert all(g['status']!='ready' for g in d['runs'])


@pytest.mark.parametrize('fault,reason',[('limit','converge'),('singular','conditioned'),('numerical','Numerical'),
                                         ('ambiguous','ambiguous'),('profile','profiling'),('root','Numerical')])
def test_fit_failures_never_publish_an_interval(monkeypatch,fault,reason):
    result = control(jitter=850,noise=.006)
    r,s,_ = result
    advanced = refined(result)
    baseline = review._encoded(advanced['nonlinear_damping'])
    if fault=='limit':monkeypatch.setitem(likelihood.LIMITS,'max_evaluations',1)
    if fault=='singular':monkeypatch.setitem(likelihood.LIMITS,'max_condition',1.)
    if fault=='numerical':
        def fail(*a,**k):
            raise np.linalg.LinAlgError()
        monkeypatch.setattr(likelihood,'least_squares',fail)
    if fault=='ambiguous':
        original = likelihood._joint
        def diverge(t,x,seed,bounds):
            fit = original(t,x,seed,bounds)
            if seed[0]==r['linear_damping']['runs'][0]['beta_per_s']:
                fit['beta_per_s']*=1.1
            return fit
        monkeypatch.setattr(likelihood,'_joint',diverge)
    if fault=='profile':
        from types import SimpleNamespace
        monkeypatch.setattr(likelihood,'minimize_scalar',lambda *a,**k:SimpleNamespace(success=False))
    if fault=='root':monkeypatch.setitem(likelihood.LIMITS,'max_root_steps',1)
    d = likelihood.refine(r,s,advanced['nonlinear_damping'],advanced['history_damping'])
    g = d['runs'][0]
    assert d['status']==g['status']=='withheld' and reason in g['reason'],g['reason']
    assert 'support_per_s' not in g and 'beta_per_s' not in g
    assert review._encoded(advanced['nonlinear_damping'])==baseline


def test_unbounded_lower_edge_is_not_clipped_to_zero():
    t = np.arange(300)*.01
    x = np.exp(-.001*t)*np.cos(10*t)
    best = dict(beta_per_s=.001,damped_rad_s=10.,rss_mm2=0.)
    out = {}
    with pytest.raises(likelihood._Unresolved,match='zero'):
        likelihood._profile(t,x,.1,best,([0.,9.5],[5.,10.5]),out)
    assert out['profile'][0]['beta_per_s']==0. and 'support_per_s' not in out


def test_ruler_review_export_and_invalidation(sid,revision,monkeypatch):
    name = save_ruler_fixture(sid,revision)
    before = storage.get_trial(name)
    trial = review.buffered(name)
    quick = review.preview(trial)
    assert quick['likelihood']['status']=='ready'
    result = review.refine(trial,quick['review_id'])
    view = review.preview(result)
    d = view['likelihood']
    assert d['status']=='conditional' and not d['qualified']
    g = d['runs'][0]
    assert 'residuals_mm' not in g and 'profile' not in g
    assert g['support_per_s'][0]<.65<g['support_per_s'][1]
    full = result[0]['likelihood']
    assert len(likelihood.preview(dict(full,runs=full['runs']*20))['runs'])==12
    with ZipFile(io.BytesIO(review.bundle(result,view['review_id']))) as z:
        saved = json.loads(z.read('manifest.json'))
        assert saved['likelihood']==full
        assert z.read('raw.csv')==trial[2].read_bytes()
        assert len(full['runs'][0]['profile'])==g['profile_points']
        assert len(full['runs'][0]['residuals_mm'])==g['observations']
    print('Simulated ruler rows, beta (/s), support, double scale, shifted zeros, RMS (mm), max correlation',
          g['start'],g['stop']-1,g['beta_per_s'],g['support_per_s'],g['double_sigma_support_per_s'],
          [h['beta_per_s'] for h in g['zero_checks']],g['residual_rms_mm'],g['max_abs_correlation'])
    with monkeypatch.context() as patch:
        patch.setattr(likelihood,'VERSION','changed')
        assert review.buffered(name)[0]['review_id']!=quick['review_id']
    points(sid,'validation',[-10])
    changed = review.buffered(name)
    assert changed[0]['likelihood']['status']=='withheld'
    with pytest.raises(ValueError,match='changed'):
        review.refine(changed,quick['review_id'])
    assert storage.get_trial(name)==before
