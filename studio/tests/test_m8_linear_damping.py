"""Synthetic oscillator solutions and a disposable signed-ruler workflow. No device."""
import io
import json
import math
from zipfile import ZipFile

import numpy as np
import pytest

from app import acquisition, linear_damping as linear, preprocessing, preprocessing_review as review, storage
from test_m8_ruler import SENSOR, capture, points, revision, sample, sid
from test_m8_selection import signal


def save_ruler_fixture(setup, model):
    """Exercise the physical gates with artificial data in the test profile only."""
    e=sample(setup,ruler_revision=model['id'])
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,rows=capture()
    features,analysis,ok,reason=acquisition.analyze(e,meta,rows,'physical')
    assert ok,reason
    return storage.save_trial(e['id'],'physical',meta,rows,features,analysis,ok,reason,1)['id']


def test_signed_ruler_to_review_and_export_then_invalidation(sid,revision):
    name=save_ruler_fixture(sid,revision)
    before=storage.get_trial(name)
    result=review.buffered(name)
    r,s,path=result
    d=r['linear_damping']
    assert d['status']=='conditional' and not d['qualified']
    assert d['revision']==revision['id'] and d['setup']['setup']==sid
    g=d['runs'][0]
    assert g['beta_per_s']==pytest.approx(.65,abs=.01)
    assert g['envelope_per_s']==r['recovery']['results']['mechanical_damping']['value']
    assert g['coefficient']['value']==pytest.approx(2*.65*7/(8.5**2+.65**2),abs=.002)
    assert g['residual_rms_mm']<.05 and g['convergence']=='direct'
    assert g['start']>=d['release_row']==83
    assert g['stop']==g['turn_rows'][-1]+1 and g['observations']==g['stop']-g['start']
    assert g['first_tick_us']==s['tick_us'][g['start']]
    assert g['last_tick_us']==s['tick_us'][g['stop']-1]
    assert g['elapsed_s']==pytest.approx((g['last_tick_us']-g['first_tick_us'])*1e-6)
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    quick=review.preview(result)
    refined=review.refine(result,r['review_id'])
    assert quick['linear_damping']==review.preview(refined)['linear_damping']
    assert 'residuals_mm' not in quick['linear_damping']['runs'][0]
    with ZipFile(io.BytesIO(review.bundle(refined,refined[0]['review_id']))) as z:
        manifest=json.loads(z.read('manifest.json'))
        saved=manifest['linear_damping']['runs'][0]
        assert saved==g and z.read('raw.csv')==path.read_bytes()
        assert 'displacement_mm' in z.read('processed.csv').decode().splitlines()[0]
        assert manifest['source']['oscillator_setup']==d['setup']
        interval=slice(g['start'],g['stop'])
        t=(s['tick_us'][interval]-g['first_tick_us'])*1e-6
        angle=g['damped_rad_s']*t
        predicted=np.exp(-g['beta_per_s']*t)*(g['cos_mm']*np.cos(angle)+g['sin_mm']*np.sin(angle))
        err=s['displacement_mm'][interval]-d['equilibrium_mm']-predicted
        np.testing.assert_allclose(saved['residuals_mm'],err,atol=1e-12)
        assert np.mean(err**2)**.5==pytest.approx(g['residual_rms_mm'])
    print('Simulated signed ruler, beta target 0.65/s, turn fit, envelope, ratio, c (N s/m), RMS (mm)',
          g['beta_per_s'],g['envelope_per_s'],g['damping_ratio'],g['coefficient']['value'],g['residual_rms_mm'])
    points(sid,'validation',[-10])
    updated=review.buffered(name)
    assert not updated[0]['linear_damping']['runs'] and 'oscillator_setup' not in updated[0]['source']
    with pytest.raises(ValueError,match='changed'):
        review.bundle(updated,r['review_id'])
    assert storage.get_trial(name)==before


def oscillator(beta=.22,hz=1.6,jitter=0,uncertainty=.025,release=0,sign=1):
    # Inject an analytic displacement for unit tests. The integration test above binds a real test revision.
    data=signal(rate=beta,hz=hz,jitter=jitter)
    data['us']+=2**32-200000
    data['release']=release
    r,s=preprocessing.process(**data)
    t=(data['us']-data['us'][0])*1e-6
    s['displacement_mm']=sign*14*np.exp(-beta*t)*np.cos(2*np.pi*hz*t)+.01
    r['ruler']=dict(setup='fixture',revision='test',inverse_reliable=True,
                    uncertainty_mm=uncertainty,reference_errors_mm=dict(eq=.01))
    setup=dict(setup='fixture',k_Nm=7.,k_u_Nm=.1,mass_kg=.025,mass_u_g=.1)
    source=dict(kind='buffered',origin='physical',accepted=True,session_complete=True,
                oscillator_setup=setup,software_fixture=True)
    return review._result(r,s,source,None)


@pytest.mark.parametrize('rate,hz,jitter,sign',[(.22,1.6,0,1),(.32,1.3,1450,-1),(.45,1.1,850,1)])
def test_known_oscillator_and_sensitivity(rate,hz,jitter,sign):
    r,s,_=oscillator(rate,hz,jitter,sign=sign)
    d=r['linear_damping']
    assert d['status']=='conditional' and not d['qualified']
    g=d['runs'][0]
    assert g['first_tick_us']>2**32 and g['status']=='conditional'
    omega=math.hypot(rate,2*math.pi*hz)
    zeta=rate/omega
    mass=7/omega**2
    c=g['coefficient']
    assert g['damped_rad_s']==pytest.approx(2*np.pi*hz,rel=.005)
    assert g['natural_rad_s']==pytest.approx(omega,rel=.005)
    assert c['status']=='conditional' and c['unit']=='N·s/m'
    for observed,target,bounds in [(g['beta_per_s'],rate,g['beta_range_per_s']),
            (g['damping_ratio'],zeta,g['ratio_range']),
            (c['implied_mass_kg'],mass,c['mass_range_kg']),
            (c['value'],2*rate*mass,c['sensitivity'])]:
        assert observed==pytest.approx(target,rel=.01)
        assert bounds[0]<target<bounds[1] and bounds[0]<observed<bounds[1]
    assert g['residual_rms_mm']<.09
    assert g['envelope_per_s']==pytest.approx(rate,abs=.002)
    assert c['value']!=pytest.approx(2*rate*.025)
    print('Analytic target, jitter bound (us), beta (/s), sensitivity, ratio and c (N s/m)',
          rate,jitter,g['beta_per_s'],g['beta_range_per_s'],g['damping_ratio'],c['value'])


@pytest.mark.parametrize('fault',['unaccepted','simulated','missing','invalid','unknown_zero','missing_release',
                                  'incomplete','repair','clock','segment','stage','uncertainty','growing'])
def test_ineligible_or_interrupted_displacement(fault):
    r,s,_=oscillator(beta=-.05 if fault=='growing' else .22,release=None if fault=='missing_release' else 0)
    source=r['source']
    if fault=='unaccepted':source['accepted']=False
    if fault=='simulated':source['origin']='synthetic'
    if fault=='missing':del r['ruler']
    if fault=='invalid':r['ruler']['inverse_reliable']=False
    if fault=='unknown_zero':r['references']['equilibrium']=None
    if fault=='incomplete':source['session_complete']=False
    if fault=='repair':s['reconstructed'][400]=True
    if fault=='clock':s['tick_us'][400:]+=30000
    if fault=='segment':s['segment'][400:]+=1
    if fault=='stage':s['stage'][400]='hold'
    if fault=='uncertainty':r['ruler']['uncertainty_mm']=2.
    d=review._result(r,s,source,None)[0]['linear_damping']
    assert d['status']=='withheld' and d['reason']
    assert all('beta_per_s' not in g and 'coefficient' not in g and g['reason'] for g in d['runs'])


@pytest.mark.parametrize('fault',['no_setup','missing_k','uncertain_k','wrong_setup','mass_conflict'])
def test_coefficient_needs_consistent_setup(fault):
    r,s,_=oscillator()
    source=r['source']
    setup=source['oscillator_setup']
    if fault=='no_setup':del source['oscillator_setup']
    if fault=='missing_k':del setup['k_Nm']
    if fault=='uncertain_k':setup['k_u_Nm']=7.
    if fault=='wrong_setup':setup['setup']='other'
    if fault=='mass_conflict':setup['mass_kg']=.5
    d=linear.compare(r,s,source)
    g=d['runs'][0]
    assert g['beta_per_s']==pytest.approx(.22,abs=.002)
    assert g['coefficient']['status']==('conflict' if fault=='mass_conflict' else 'withheld')
    assert g['coefficient']['reason'] and 'value' not in g['coefficient']
    assert (d['status']=='conflict')==(fault=='mass_conflict')


def test_failed_projection_and_distorted_motion(monkeypatch):
    r,s,_=oscillator()
    def fail(*args,**kwargs):
        raise np.linalg.LinAlgError()
    with monkeypatch.context() as patch:
        patch.setattr(np.linalg,'lstsq',fail)
        g=linear.compare(r,s,r['source'])['runs'][0]
        assert g['convergence']=='failed' and 'beta_per_s' not in g
    s['displacement_mm'][111:124]+=5.
    g=linear.compare(r,s,r['source'])['runs'][0]
    assert 'residuals' in g['reason'] and 'beta_per_s' not in g


def test_positive_envelope_but_loss_unresolved_under_ruler_uncertainty():
    r,s,_=oscillator(beta=.023,uncertainty=.8)
    assert r['recovery']['results']['mechanical_damping']['status']=='conditional'
    d=r['linear_damping']
    g=d['runs'][0]
    assert g['half_log_loss']>0 and g['half_log_loss_range'][0]<=0
    assert d['status']=='withheld' and 'beta_per_s' not in g


def test_same_stretch_disagreement_preserves_both_rates_without_coefficient():
    r,s,_=oscillator()
    r['recovery']['mechanical_sections'][0]['envelope']['rate_per_s']=.4
    d=linear.compare(r,s,r['source'])
    g=d['runs'][0]
    assert d['status']==g['status']=='conflict' and 'coefficient' not in g
    assert g['beta_per_s']==pytest.approx(.22) and g['envelope_per_s']==.4


def test_contradictory_ruler_stretches_remain_separate():
    r,s,_=oscillator()
    t=s['tick_us']*1e-6
    for lo,hi,rate in [(0,470,.15),(520,1000,.45)]:
        time=t[lo:hi]-t[lo]
        s['displacement_mm'][lo:hi]=.01+14*np.exp(-rate*time)*np.cos(2*np.pi*1.6*time)
    s['displacement_mm'][470:520]=.01
    d=review._result(r,s,r['source'],None)[0]['linear_damping']
    assert d['status']=='conflict' and 'beta_per_s' not in d
    rates=[g['beta_per_s'] for g in d['runs'] if 'beta_per_s' in g]
    assert rates==pytest.approx([.15,.45],abs=.01)
    assert all('coefficient' not in g for g in d['runs'])


def test_bounded_preview_and_identity(monkeypatch):
    r=oscillator()[0]
    d=r['linear_damping']
    small=linear.preview(dict(d,runs=d['runs']*16,run_count=16))
    assert len(small['runs'])==12 and small['run_count']==16
    assert 'turn_rows' not in small['runs'][0] and 'residuals_mm' not in small['runs'][0]
    monkeypatch.setattr(linear,'VERSION','changed')
    assert oscillator()[0]['review_id']!=r['review_id']
