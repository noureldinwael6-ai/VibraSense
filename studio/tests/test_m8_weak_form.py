"""Analytic oscillator and isolated ruler fixtures for weak estimation. No device."""
import io
import json
import math
from zipfile import ZipFile

import numpy as np
from numpy.polynomial import Polynomial
import pytest
from scipy.integrate import trapezoid

from app import preprocessing_review as review, storage, weak_form as weak
from test_m8_linear_damping import oscillator, save_ruler_fixture
from test_m8_ruler import points, revision, sid


@pytest.mark.parametrize('rate,hz,jitter,sign,noise',[
    (.22,1.6,0,1,0.),(.32,1.3,1450,-1,0.),(.45,1.1,850,1,0.),(.31,1.5,950,1,.01)])
def test_known_parameters_on_rechecked_support(rate,hz,jitter,sign,noise):
    r,s,_=oscillator(rate,hz,jitter,sign=sign,uncertainty=.15 if noise else .025)
    if noise:
        s['displacement_mm']+=np.random.default_rng(43).normal(0,noise,len(s['tick_us']))
        r=review._result(r,s,r['source'],None)[0]
    d=r['weak_form']
    assert d['status']=='conditional' and not d['qualified']
    g=d['runs'][0]
    linear=r['linear_damping']['runs'][g['linear_run']]
    assert g['convergence']=='direct' and g['status']=='conditional'
    assert g['turn_beta_per_s']==linear['beta_per_s']
    assert g['turn_natural_rad_s']==linear['natural_rad_s']
    for key in ('start','stop','observations','elapsed_s','first_tick_us','last_tick_us'):
        assert g[key]==linear[key]
    assert g['start']>=d['release_row'] and g['first_tick_us']>2**32
    assert 1<=g['condition']<100 and 1<=g['coarse_condition']<100
    assert g['relative_residual']<.01
    omega=math.hypot(rate,2*math.pi*hz)
    mass=7/omega**2
    assert g['implied_mass_kg']==pytest.approx(mass,rel=.001)
    for value,target,bounds in [(g['beta_per_s'],rate,g['beta_range_per_s']),
                                  (g['natural_rad_s'],omega,g['natural_range_rad_s']),
                                  (g['coefficient_N_s_m'],2*rate*mass,g['coefficient_range_N_s_m'])]:
        assert value==pytest.approx(target,rel=.002)
        assert bounds[0]<value<bounds[1] and bounds[0]<target<bounds[1]
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    print('Synthetic target, jitter bound (us), noise (mm), weak and turn beta (1/s), natural angular frequency (rad/s), relative residual',
          rate,jitter,noise,float(g['beta_per_s']),float(g['turn_beta_per_s']),g['natural_rad_s'],g['relative_residual'])


def test_original_clock_moments_boundaries_and_residuals():
    r,s,_=oscillator(jitter=1240)
    d=r['weak_form']
    g=d['runs'][0]
    turns=r['linear_damping']['runs'][g['linear_run']]['turn_rows']
    assert g['window_count']==len(g['windows'])==len(turns)-4
    taper=Polynomial([1.,0.,-1.])**4
    p=2j*np.pi
    errors=[]
    for i,window in enumerate(g['windows']):
        a,b=window['start'],window['stop']
        assert (a,b)==(turns[i],turns[i+4]+1)
        t=(s['tick_us'][a:b]-s['tick_us'][a])*1e-6
        assert window['elapsed_s']==pytest.approx(t[-1])
        x=s['displacement_mm'][a:b]-d['equilibrium_mm']
        z=2*t/t[-1]-1
        wave=np.exp(p*z)
        funcs=[taper(z)*wave,(taper.deriv()(z)+p*taper(z))*wave*2/t[-1],
               (taper.deriv(2)(z)+2*p*taper.deriv()(z)+p**2*taper(z))*wave*(2/t[-1])**2]
        for f in funcs[:2]:np.testing.assert_allclose(f[[0,-1]],0.,atol=1e-11)
        integrals=np.array([trapezoid(x*f,t)/trapezoid(taper(z),t) for f in funcs])
        values=np.array([integrals.real,integrals.imag])
        np.testing.assert_allclose(window['moments'],values,atol=1e-10)
        residual=values@np.array([g['natural_rad_s']**2,-2*g['beta_per_s'],1.])
        np.testing.assert_allclose(window['residuals_mm_s2'],residual,atol=1e-9)
        errors.extend(residual)
    assert g['residual_rms_mm_s2']==pytest.approx(np.sqrt(np.mean(np.square(errors))),abs=1e-9)


def test_shared_rows_and_equilibrium_sensitivity_by_finite_differences():
    # Small, noisy system with overlapping windows and nonzero residuals.
    t=np.linspace(0,3,73)
    x=np.exp(-.3*t)*np.cos(2*np.pi*t)+.004*np.sin(5*t)
    parts=[(i,i+49,weak._weights(t[i:i+49])) for i in (0,12,24)]
    def solve(y):
        return weak._solve(np.vstack([(w@y[a:b]).T for a,b,w in parts]))
    theta,err,_,design,inverse=solve(x)
    sensitivity=weak._sensitivity(parts,theta,err,design,inverse,len(t),.01)
    delta=np.eye(len(t))*1e-6
    changes=np.array([(solve(x+h)[0]-solve(x-h)[0])/2e-6 for h in delta])
    common=(solve(x+1e-6)[0]-solve(x-1e-6)[0])/2e-6
    np.testing.assert_allclose(sensitivity,.01*(np.abs(changes).sum(axis=0)+abs(common)),rtol=1e-6)


@pytest.mark.parametrize('fault',['missing','invalid','setup','mass','stiffness','missing_zero','missing_release',
                                  'gap','clock','stage','repair','growth','weak','simulated','incomplete'])
def test_no_estimate_without_supported_physical_rows(fault):
    r,s,_=oscillator(beta=-.05 if fault=='growth' else .22)
    source=r['source']
    if fault=='missing':del r['ruler']
    if fault=='invalid':r['ruler']['inverse_reliable']=False
    if fault=='setup':source['oscillator_setup']['setup']='other'
    if fault=='mass':source['oscillator_setup']['mass_kg']=.5
    if fault=='stiffness':del source['oscillator_setup']['k_u_Nm']
    if fault=='missing_zero':r['references']['equilibrium']=None
    if fault=='missing_release':r['release_row']=None
    if fault=='gap':s['retained'][490]=False
    if fault=='clock':s['tick_us'][490:]+=20000
    if fault=='stage':s['stage'][490]='hold'
    if fault=='repair':s['reconstructed'][490]=True
    if fault=='weak':s['displacement_mm']*=.0001
    if fault=='simulated':source['origin']='synthetic'
    if fault=='incomplete':source['session_complete']=False
    d=review._result(r,s,source,None)[0]['weak_form']
    assert d['status'] in ('withheld','conflict') and d['reason']
    assert all('beta_per_s' not in g and 'coefficient_N_s_m' not in g and g['reason'] for g in d['runs'])


def test_insufficient_cycles_and_coarse_sampling_do_not_change_turn_fit():
    r,_,_=oscillator(release=780)
    assert r['linear_damping']['status']=='conditional'
    assert 'three observed cycles' in r['weak_form']['runs'][0]['reason']
    r,s,_=oscillator(hz=7.)
    r['source']['oscillator_setup']['mass_kg']=.0025
    updated=review._result(r,s,r['source'],None)[0]
    assert updated['linear_damping']['status']=='conditional'
    assert 'sixteen' in updated['weak_form']['runs'][0]['reason']


def test_solver_rank_convergence_and_unresolved_sensitivity(monkeypatch):
    with pytest.raises(ValueError,match='separate'):
        weak._solve(np.ones((8,3)))
    r,s,_=oscillator()
    before=review._encoded(r['linear_damping'])
    with monkeypatch.context() as patch:
        def fail(*args,**kwargs):
            raise np.linalg.LinAlgError()
        patch.setattr(np.linalg,'svd',fail)
        g=weak.compare(r,s)['runs'][0]
        assert g['convergence']=='failed' and g['status']=='withheld'
    monkeypatch.setattr(weak,'_sensitivity',lambda *args:np.array([.5,0.]))
    g=weak.compare(r,s)['runs'][0]
    assert 'sensitivity' in g['reason'] and 'beta_per_s' not in g
    assert before==review._encoded(r['linear_damping'])


def test_incompatible_stretches_and_turn_conflict_never_pool():
    r,s,_=oscillator()
    r['linear_damping']['runs'][0]['beta_per_s']=.5
    mismatch=weak.compare(r,s)['runs'][0]
    assert mismatch['status']=='conflict' and 'coefficient_N_s_m' not in mismatch
    t=s['tick_us']*1.e-6
    for a,b,rate in [(0,470,.15),(520,1000,.45)]:
        local=t[a:b]-t[a]
        s['displacement_mm'][a:b]=.01+14*np.exp(-rate*local)*np.cos(2*np.pi*1.6*local)
    s['displacement_mm'][470:520]=.01
    d=review._result(r,s,r['source'],None)[0]['weak_form']
    assert d['status']=='conflict' and 'beta_per_s' not in d
    assert [g['beta_per_s'] for g in d['runs']]==pytest.approx([.15,.45],abs=.001)
    assert all('coefficient_N_s_m' not in g for g in d['runs'])


def test_real_review_path_with_simulated_ruler_and_later_invalidation(sid,revision,monkeypatch):
    name=save_ruler_fixture(sid,revision)
    before=storage.get_trial(name)
    result=review.buffered(name)
    r,s,path=result
    d=r['weak_form']
    g=d['runs'][0]
    assert g['beta_per_s']==pytest.approx(.65,abs=.002)
    assert d['revision']==revision['id'] and g['window_count']==5
    quick=review.preview(result)
    advanced=review.refine(result,r['review_id'])
    assert review.preview(advanced)['weak_form']==quick['weak_form']
    assert 'windows' not in quick['weak_form']['runs'][0]
    assert len(weak.preview(dict(d,runs=d['runs']*15))['runs'])==12
    with ZipFile(io.BytesIO(review.bundle(advanced,advanced[0]['review_id']))) as z:
        assert json.loads(z.read('manifest.json'))['weak_form']==d
        assert z.read('raw.csv')==path.read_bytes()
    print('Simulated ruler target .65/s, weak, turn, sensitivity (1/s), coefficient (N s/m)',
          float(g['beta_per_s']),float(g['turn_beta_per_s']),list(map(float,g['beta_range_per_s'])),float(g['coefficient_N_s_m']))
    with monkeypatch.context() as patch:
        patch.setattr(weak,'VERSION','changed')
        assert review.buffered(name)[0]['review_id']!=r['review_id']
    points(sid,'validation',[-10])
    updated=review.buffered(name)
    assert not updated[0]['weak_form']['runs']
    with pytest.raises(ValueError,match='changed'):
        review.refine(updated,r['review_id'])
    assert storage.get_trial(name)==before
