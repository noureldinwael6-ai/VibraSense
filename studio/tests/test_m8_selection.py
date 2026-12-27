"""M8.4C selection on synthetic traces, archived inputs and isolated API evidence."""
import io
import json
from types import SimpleNamespace
from zipfile import ZipFile

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app import acquisition, preprocessing, preprocessing_review as review, recovery, selection, server, storage
from app.m2.processing import shape
from test_m8_ruler import sid, revision, SENSOR, capture, sample, points


def signal(hz=1.6,rate=.22,noise=1.,jitter=0,bend=0.,n=1000,fall=False,refs=True,seed=23):
    rng=np.random.default_rng(seed)
    us=np.arange(n)*10000+rng.integers(-jitter,jitter+1,n)
    t=(us-us[0])*1.e-6
    y=np.exp(-rate*t)*(1 if fall else np.cos(2*np.pi*hz*t))
    eq=np.array([530.,140.,120.])
    chord=np.array([1000.,0.,0.])
    q=np.array([1000.,450.,0.])*bend
    x=eq+y[:,None]*chord+y[:,None]**2*q+rng.normal(0,noise,(n,3))
    return dict(us=us,xyz=x,flags=['']*n,release=0,eq=eq if refs else None,hold=eq+chord+q if refs else None,
                opposite=eq-chord+q if bend else None)


def run(data):
    r,s=preprocessing.process(**data)
    r['recovery']=recovery.recover(r,s,dict(session_complete=True))
    r['selection']=selection.quick(r,s)
    return r,s


def candidate(d, name):
    return next(c for c in d['candidates'] if c['method']==name)


def test_clean_quick_never_optimizes_then_refines_once(monkeypatch):
    calls=[]
    solve=selection.least_squares
    def trace(*args,**kwargs):
        calls.append(kwargs['max_nfev'])
        return solve(*args,**kwargs)
    monkeypatch.setattr(selection,'least_squares',trace)
    monkeypatch.setattr(selection,'_spectrum',lambda *args:pytest.fail('Unnecessary spectrum'))
    r,s=run(signal())
    quick=r['selection']
    assert quick['selected']=='Observed turns' and quick['regime']=='oscillating' and not calls
    assert not quick['qualified'] and quick['clock']['regular']
    assert quick['coordinate']=='weighted' and quick['refinement']=='Damped sinusoid'
    saved=review._encoded(r)
    advanced=selection.refine(r,s)
    assert calls==[70] and review._encoded(r)==saved
    assert advanced['mode']=='advanced' and advanced['selected']=='Damped sinusoid'
    fit=candidate(advanced,advanced['selected'])
    assert fit['frequency_hz']==pytest.approx(1.6,abs=.002)
    assert fit['rate_per_s']==pytest.approx(.22,abs=.002)
    assert fit['converged'] and fit['rate_se']>0 and fit['frequency_se_hz']>0
    assert fit['condition']<1000 and abs(fit['residual_lag1'])<.55


@pytest.mark.parametrize('noise',[50.,80.,125.])
def test_noisy_repetition_checks_independent_halves(noise):
    r,s=run(signal(noise=noise))
    q=r['selection']
    assert q['regime']=='noisy' and q['selected']=='Split spectrum'
    k=candidate(q,q['selected'])
    assert k['half_peaks_hz']==pytest.approx([1.6,1.6],abs=.03)
    assert k['frequency_hz']==pytest.approx(1.6,abs=.02)
    assert k['sensitivity_hz']>=k['resolution_hz']/2
    fit=selection.refine(r,s)['candidates'][-1]
    assert fit['status']=='selected' and fit['rate_per_s']==pytest.approx(.22,abs=.02)


def test_timestamp_aware_timing_and_no_fft_on_jitter(monkeypatch):
    monkeypatch.setattr(selection,'_peak',lambda *args:pytest.fail('Irregular clock'))
    r,s=run(signal(noise=60,jitter=900))
    q=r['selection']
    assert not q['clock']['regular'] and q['selected']=='Observed turns'
    assert 'uniform clock' in candidate(q,'Split spectrum')['reason']
    assert selection.refine(r,s)['candidates'][-1]['frequency_hz']==pytest.approx(1.6,abs=.01)


def test_undersampled_spectrum_cannot_be_selected():
    r,_=run(signal(hz=14,noise=25))
    q=r['selection']
    assert not q['selected'] and not q['refinement']
    assert 'eight samples' in candidate(q,'Split spectrum')['reason']


def test_curved_coordinate_is_conditional_and_dimensionless():
    data=signal(bend=.28)
    r,s=run(data)
    q=r['selection']
    assert q['regime']=='nonlinear' and q['coordinate']=='quadratic'
    assert q['curve_sections'][0]['turn_rows']
    assert candidate(q,'Observed turns')['evidence']=='selection.curve_sections'
    assert candidate(q,'Three-reference path')['coverage']>=.95
    assert np.isfinite(s['quadratic'][q['start']:q['stop']]).all()
    fit=selection.refine(r,s)['candidates'][-1]
    assert fit['status']=='selected' and fit['rate_per_s']==pytest.approx(.22,abs=.003)
    assert r['recovery']['signal']=='weighted' and q['calibration']['displacement']=='withheld'
    data['xyz'][:,1]+=90*np.sin(2*np.pi*1.6*data['us']*1e-6)
    bad=run(data)[0]['selection']
    assert bad['coordinate']=='weighted' and not bad['refinement']
    assert candidate(bad,'Three-reference path')['coverage']<.95


def test_no_reference_uses_relative_timing_only():
    r,s=run(signal(refs=False))
    q=r['selection']
    assert q['coordinate']=='pca' and q['selected']=='Observed turns'
    assert all(candidate(q,k)['status']=='skipped' for k in ('Observed drop','Signed ruler','Empirical sample report'))
    assert not selection.refine(r,s)['qualified']


def test_overdamped_return_does_not_force_oscillation_or_single_exponential():
    data=signal()
    t=data['us']*1e-6
    data['xyz']=data['eq']+(data['hold']-data['eq'])*shape(t,2.,3.)[:,None]
    r,s=run(data)
    q=r['selection']
    assert q['regime']=='nonoscillating' and q['selected']=='Observed drop'
    assert not any('frequency_hz' in c for c in q['candidates'])
    advanced=selection.refine(r,s)
    fit=candidate(advanced,'Exponential tail')
    assert advanced['selected']=='Observed drop' and fit['status']=='rejected'
    assert fit['converged'] and fit['residual_lag1']>.55
    assert r['recovery']['results']['mechanical_damping']['value'] is None


def test_simple_relaxation_accepts_zero_baseline_fit():
    r,s=run(signal(fall=True,rate=1.3))
    advanced=selection.refine(r,s)
    assert advanced['selected']=='Exponential tail'
    fit=candidate(advanced,'Exponential tail')
    assert fit['rate_per_s']==pytest.approx(1.3,abs=.01)
    assert 'frequency_hz' not in fit


def test_separate_incompatible_rhythms_and_refuse_refinement():
    data=signal()
    data['xyz'][500:]=signal(n=500,hz=2.5)['xyz']
    r,s=run(data)
    assert r['selection']['regime']=='conflicting' and not r['selection']['selected']
    assert len(r['recovery']['sections'])>=2
    with pytest.raises(ValueError,match='no eligible'):
        selection.refine(r,s)


def test_conflicting_spectrum_and_turns_are_retained_separately(monkeypatch):
    monkeypatch.setattr(selection,'_peak',lambda y,dt:(2.8,.95))
    q=run(signal(noise=80))[0]['selection']
    assert not q['selected'] and not q['refinement'] and q['regime']=='conflicting'
    assert candidate(q,'Split spectrum')['frequency_hz']==2.8
    assert candidate(q,'Observed turns')['frequency_hz']==pytest.approx(1.6,abs=.05)


def test_one_retained_interval_no_bridge_or_mutation():
    data=signal()
    data['flags'][300:302]=['STALE']*2
    r,s=run(data)
    q=r['selection']
    assert s['retained'][q['start']:q['stop']].all() and s['reconstructed'].sum()==2
    a=review._encoded(selection.refine(r,s))
    s['signal'][s['reconstructed']]=1e8
    assert review._encoded(selection.quick(r,s))==review._encoded(q)
    assert review._encoded(selection.refine(r,s))==a


@pytest.mark.parametrize('fault',['flat','white','step','walk','pulses','unavailable'])
def test_no_method_for_unsupported_observations(fault):
    data=signal(n=1200,refs=False)
    rng=np.random.default_rng(7)
    x=rng.normal(0,3,(1200,3))
    if fault=='step':x[:,0]+=np.repeat(rng.normal(0,60,12),100)
    if fault=='walk':x=x.cumsum(axis=0)
    if fault=='pulses':x[::80,0]+=600
    if fault=='flat':x[:]=0
    if fault=='unavailable':data['flags']=['STALE']*len(x)
    q=run(dict(data,xyz=x))[0]['selection']
    assert q['selected'] is None and not q['refinement'] and q['reason']


def test_weak_loss_and_inconsistent_shape_keep_quick_timing():
    r,s=run(signal(rate=.01,noise=70))
    d=selection.refine(r,s)
    assert d['quick_method']==d['selected'] and 'uncertainty' in d['reason']
    data=signal()
    t=data['us']*1.e-6
    data['xyz'][:,0]+=100*np.exp(-.22*t)*np.cos(2*np.pi*3.2*t)
    r,s=run(data)
    assert r['selection']['regime']=='complex waveform'
    d=selection.refine(r,s)
    assert d['quick_method']==d['selected'] and 'residuals' in d['reason']


@pytest.mark.parametrize('fault',['convergence','rank','numerical'])
def test_failed_fit_does_not_override_quick_choice(fault,monkeypatch):
    r,s=run(signal())
    solve=selection.least_squares
    def fail(*args,**kwargs):
        if fault=='numerical':raise np.linalg.LinAlgError()
        if fault=='convergence':return SimpleNamespace(success=False,nfev=70)
        result=solve(*args,**kwargs)
        result.jac[:,0]=0
        return result
    monkeypatch.setattr(selection,'least_squares',fail)
    d=selection.refine(r,s)
    assert d['selected']=='Observed turns' and d['candidates'][-1]['status']=='rejected'
    assert {'convergence':'converge','rank':'identifiable','numerical':'unstable'}[fault] in d['reason']


def test_ruler_companion_loses_eligibility_on_later_evidence(sid,revision):
    e=sample(sid,ruler_revision=revision['id'])
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,rows=capture()
    f,a,ok,reason=acquisition.analyze(e,meta,rows,'physical')
    assert ok,reason
    trial=storage.save_trial(e['id'],'physical',meta,rows,f,a,ok,reason,1)
    before=storage.get_trial(trial['id'])
    first=review.buffered(trial['id'])[0]
    assert candidate(first['selection'],'Signed ruler')['status']=='used'
    assert candidate(first['selection'],'Ruler envelope')['status']=='used'
    assert candidate(first['selection'],'Empirical sample report')['status']=='skipped'
    points(sid,'validation',[-10])
    updated=review.buffered(trial['id'])
    assert candidate(updated[0]['selection'],'Signed ruler')['status']=='skipped'
    with pytest.raises(ValueError,match='quick review'):
        review.refine(updated,first['review_id'])
    assert storage.get_trial(trial['id'])==before


def test_advanced_export_binds_input_quick_result_and_rejected_fit():
    c=TestClient(server.app)
    path='/api/trials/water_batch1_last/preprocessing'
    q=c.get(path).json()
    assert q['selection']['mode']=='quick'
    assert c.get(path,params=dict(refine='stale')).status_code==400
    request=dict(refine=q['review_id'])
    a=c.get(path,params=request).json()
    assert q['review_id']==a['quick_id']!=a['review_id']
    assert a['recovery']==q['recovery'] and a['selection']['mode']=='advanced'
    assert a['selection']['selected']=='Observed turns'
    assert a['selection']['candidates'][-1]['status']=='rejected'
    assert c.get(path,params=dict(download=a['review_id'])).status_code==400
    assert c.get(path,params=dict(request,download=q['review_id'])).status_code==400
    with ZipFile(io.BytesIO(c.get(path,params=dict(request,download=a['review_id'])).content)) as z:
        manifest=json.loads(z.read('manifest.json'))
        assert manifest['selection']==a['selection'] and manifest['quick_id']==q['review_id']
        assert z.read('raw.csv')==review.buffered('water_batch1_last')[2].read_bytes()
    assert c.get(path).json()==q
