"""Analytic and disposable return controls only. No device or liquid measurements."""
import io
import json
import math
from zipfile import ZipFile

import numpy as np
import pytest

from app import acquisition, preprocessing, preprocessing_review as review, relaxation, selection, storage
from app.m2.processing import shape
from test_m8_ruler import SENSOR, capture, points, revision, sample, sid
from test_m8_selection import signal


def response(t,slow=.7,fast=4.,second=None):
    # Free linear oscillator from rest unless an explicit second amplitude is given.
    if second is None:
        return shape(t,np.sqrt(slow*fast),.5*(slow+fast))
    return (1-second)*np.exp(-slow*t)+second*np.exp(-fast*t)


def save_return(setup, model=None, slow=.7, fast=4., second=None, capture_id=6):
    source = 'physical' if model else 'demo'
    e = sample(setup,ruler_revision=model['id']) if model else sample(setup,method='direct')
    acquisition.bind_condition(e,source,'5.1',SENSOR)
    meta,rows = capture()
    meta.update(capture_id=capture_id,onset=80)
    y = response(np.arange(len(rows)-80)*.01,slow,fast,second)
    for i,v in enumerate(y,start=80):
        rows[i] = (i,10000*i,round(280*v),round(-28*v),round(42*v),5,1)
    features,analysis,ok,reason = acquisition.analyze(e,meta,rows,source)
    return storage.save_trial(e['id'],source,meta,rows,features,analysis,ok,reason,capture_id)['id']


def simulated(slow=.7, fast=4., second=None, jitter=0, noise=0., sign=1, n=1000, u=None):
    data = signal(fall=True,n=n,jitter=jitter,noise=noise)
    data['us'] += 2**32+1000
    t = (data['us']-data['us'][0])*1e-6
    y = response(t,slow,fast,second)
    data['xyz'][:,0] += 1000*(y-np.exp(-.22*t))
    r,s = preprocessing.process(**data,sign=sign)
    source = dict(kind='test',origin='synthetic',session_complete=True)
    if u is not None:
        source.update(kind='buffered',origin='physical',accepted=True,software_fixture=True,
                      oscillator_setup=dict(setup='test',k_Nm=7.,k_u_Nm=.1,mass_kg=.025,mass_u_g=.1))
        r['ruler'] = dict(setup='test',revision='test',inverse_reliable=True,
                          uncertainty_mm=u,reference_errors_mm=dict(eq=.01))
        s['displacement_mm'] = .01+sign*14*y
    return review._result(r,s,source,None)


def refined(trial):
    return review.refine(trial,trial[0]['review_id'])[0]


@pytest.mark.parametrize('slow,fast,second,jitter,noise,sign',[
    (.7,4.,None,0,0.,1),(3-math.sqrt(5),3+math.sqrt(5),None,0,0.,1),
    (.7,4.,None,950,1.,-1),(.8,6.,.42,1100,1.5,-1)])
def test_distinct_poles_and_shared_tail(slow,fast,second,jitter,noise,sign):
    trial = simulated(slow,fast,second,jitter,noise,sign)
    r,s,_ = trial
    quick = review._encoded(r)
    assert r['relaxation']['status']=='ready'
    advanced = refined(trial)
    assert review._encoded(r)==quick and advanced['quick_id']==r['review_id']
    assert advanced['selection']==selection.refine(r,s) and advanced['recovery']==r['recovery']
    d = advanced['relaxation']
    m = d['magnetic']
    assert d['status']==m['status']=='diagnostic' and m['selected']=='double',m['reason']
    assert not d['qualified'] and d['simulated'] and d['mechanical']['status']=='withheld'
    assert 'coefficient_N_s_m' not in m and 'damping_ratio' not in m
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    a,b = d['start'],d['stop']
    assert a==r['release_row']==0 and b==r['selection']['stop']
    assert d['tail_start']==r['selection']['start']>a
    assert d['first_tick_us']==s['tick_us'][a] and d['last_tick_us']==s['tick_us'][b-1]>2**32
    assert d['elapsed_s']==pytest.approx((s['tick_us'][b-1]-s['tick_us'][a])*1e-6)
    t = (s['tick_us'][a:b]-s['tick_us'][a])*1e-6
    x = s['signal'][a:b]*sign
    for model,p in [('single',2),('critical',3),('double',4)]:
        v = m[model]
        assert v['parameters']==p and v['converged']
        assert all(h['evaluations']<=70 and h['converged'] for h in v['starts'])
        error = np.asarray(v['residuals'])
        assert len(error)==b-a==d['observations']
        predicted = v['amplitudes'][0]*np.exp(-v['slow_per_s']*t)
        if model=='double':
            predicted += v['amplitudes'][1]*np.exp(-v['fast_per_s']*t)
        if model=='critical':
            predicted += v['amplitudes'][1]*t*np.exp(-v['slow_per_s']*t)
        np.testing.assert_allclose(error,x-predicted,atol=1e-12)
        assert np.sqrt(np.mean(error**2))==pytest.approx(v['residual_rms'])
        assert np.sqrt(np.mean(error[d['tail_start']-a:]**2))==pytest.approx(v['tail_rms'])
    f = m['double']
    assert f['interior_starts']>=2 and f['start_spread']<.03
    assert f['condition']<1000 and f['slow_range_per_s'][1]<f['fast_range_per_s'][0]
    assert f['slow_range_per_s'][0]<slow<f['slow_range_per_s'][1]
    assert f['fast_range_per_s'][0]<fast<f['fast_range_per_s'][1]
    assert f['slow_per_s']==pytest.approx(slow,rel=.01)
    assert f['fast_per_s']==pytest.approx(fast,rel=.02)
    assert abs(m['fitted_drop_s']-d['drop_s'])<=.2*d['drop_s']
    assert all(gain['rms']>=gain['required'] and gain['aicc']>=6 for gain in m['gains'].values())
    assert d['original_tail']==advanced['selection']['candidates'][-1]
    if not noise and second is None:
        assert f['initial_velocity']==pytest.approx(0.,abs=1.e-7)
        assert f['amplitudes'][1]<0 and f['residual_rms']<1.e-8
        assert f['tail_rms']<m['original_tail_rms']
        assert m['zero_speed_reference']['fast_per_s']==pytest.approx(fast,rel=.001)
        assert advanced['selection']['selected']=='Observed drop'
    print('Targets (/s), jitter (us), noise (counts), estimates and sensitivity',
          slow,fast,jitter,noise,f['slow_per_s'],f['fast_per_s'],f['slow_range_per_s'],f['fast_range_per_s'])


@pytest.mark.parametrize('noise',[0.,1.])
def test_single_mode_stays_single(noise):
    r = refined(simulated(slow=1.3,second=0.,noise=noise,u=.02))
    d = r['relaxation']
    assert r['selection']['selected']=='Exponential tail'
    for key in ('magnetic','mechanical'):
        g = d[key]
        assert g['status']=='diagnostic' and g['selected']=='single'
        assert g['single']['slow_per_s']==pytest.approx(1.3,abs=.005)
        assert 'double' not in g and 'coefficient_N_s_m' not in g


@pytest.mark.parametrize('fast',[.7,.701,.71])
def test_repeated_or_near_critical_modes_are_not_separated(fast):
    d = refined(simulated(.7,fast,noise=.4,u=.01))['relaxation']
    for key in ('magnetic','mechanical'):
        g = d[key]
        assert g['status']=='withheld' and 'repeated-root' in g['reason']
        assert g['critical']['residual_rms']<g['uncertainty'] and 'selected' not in g


@pytest.mark.parametrize('fault',['short','gap','stage','clock','unobserved','repaired','weak','overshoot',
                                  'incomplete','release','equilibrium','oscillating'])
def test_unsupported_returns_never_start_solver(monkeypatch,fault):
    monkeypatch.setattr(relaxation,'least_squares',lambda *a,**k:pytest.fail('quick optimizer'))
    r,s,_ = simulated(slow=.23,n=600) if fault=='short' else simulated()
    source = r['source']
    if fault=='gap':s['retained'][150]=False
    if fault=='stage':s['stage'][23]='hold'
    if fault=='clock':s['tick_us'][24:]+=50000
    if fault=='unobserved':s['observed'][100]=False
    if fault=='repaired':s['reconstructed'][50]=True
    if fault=='weak':s['signal']*=.001
    if fault=='overshoot':s['signal'][650:675]=-.06
    if fault=='incomplete':source['session_complete']=False
    if fault=='release':r['release_row']=None
    if fault=='equilibrium':r['references']['equilibrium']=None
    if fault=='oscillating':
        r,s = preprocessing.process(**signal())
    d = review._result(r,s,source,None)[0]['relaxation']
    assert d['status']=='withheld' and d['reason'] and 'magnetic' not in d
    if fault=='short':assert '5%' in d['reason']


@pytest.mark.parametrize('fault',['stale','setup','mass','simulated','uncertainty','conflict','missing','unaccepted'])
def test_mechanical_eligibility_and_conflicts(fault):
    r,s,_ = simulated(u=.01)
    source = r['source']
    if fault=='stale':r['ruler']['inverse_reliable']=False
    if fault=='setup':source['oscillator_setup']['setup']='other'
    if fault=='mass':source['oscillator_setup']['mass_kg']=4.
    if fault=='simulated':source['origin']='demo'
    if fault=='uncertainty':source['oscillator_setup'].pop('k_u_Nm')
    if fault=='conflict':
        t = (s['tick_us']-s['tick_us'][0])*1e-6
        s['displacement_mm'] = .01+14*response(t,1.2,7.,.42)
    if fault=='missing':r.pop('ruler')
    if fault=='unaccepted':source['accepted']=False
    d = refined(review._result(r,s,source,None))['relaxation']
    assert d['magnetic']['status']=='diagnostic'
    g = d['mechanical']
    assert g['status']==('conflict' if fault in ('mass','conflict') else 'withheld')
    assert 'coefficient_N_s_m' not in g and g['reason']


@pytest.mark.parametrize('fault',['limit','numerical','condition','ambiguous'])
def test_failed_solutions_keep_the_existing_selection(monkeypatch,fault):
    trial = simulated()
    r,s,_ = trial
    before = selection.refine(r,s)
    if fault=='limit':monkeypatch.setitem(relaxation.LIMITS,'max_evaluations',1)
    if fault=='condition':monkeypatch.setitem(relaxation.LIMITS,'max_condition',1.)
    if fault=='numerical':
        def fail(*a,**k):
            raise np.linalg.LinAlgError()
        monkeypatch.setattr(relaxation,'least_squares',fail)
    if fault=='ambiguous':
        original = relaxation.least_squares
        def diverge(fun,seed,**kw):
            fit = original(fun,seed,**kw)
            if len(seed)==2 and seed[1]>1.5:
                fit.x[1]+=.5
            return fit
        monkeypatch.setattr(relaxation,'least_squares',diverge)
    advanced = refined(trial)
    g = advanced['relaxation']['magnetic']
    assert advanced['selection']==before and g['status']=='withheld' and 'selected' not in g
    if fault=='ambiguous':assert 'incompatible' in g['reason']


def test_signed_ruler_and_saved_review(sid,revision,monkeypatch):
    name = save_return(sid,revision,.52,6.,.49)
    before = storage.get_trial(name)
    trial = review.buffered(name)
    quick = review.preview(trial)
    assert quick['relaxation']['mechanical']['status']=='ready'
    result = review.refine(trial,quick['review_id'])
    view = review.preview(result)
    d = view['relaxation']
    g = d['mechanical']
    assert g['status']==d['status']=='conditional' and not d['qualified']
    f = g['double']
    assert f['slow_per_s']==pytest.approx(.52,rel=.01) and f['fast_per_s']==pytest.approx(6.,rel=.01)
    assert 'residuals' not in f and 'starts' not in f
    for key,target,bounds in [('implied_mass_kg',7/(.52*6),'mass_range_kg'),
                              ('beta_per_s',3.26,'beta_range_per_s'),('damping_ratio',3.26/math.sqrt(.52*6),'ratio_range'),
                              ('coefficient_N_s_m',7*(1/.52+1/6),'coefficient_range_N_s_m')]:
        assert g[key]==pytest.approx(target,rel=.01)
        assert g[bounds][0]<target<g[bounds][1]
    assert g['ratio_range'][0]>1
    assert len(d['plot']['rows'])<=160
    assert result[0]['recovery']['results']['mechanical_damping']['value'] is None
    full = result[0]['relaxation']
    with ZipFile(io.BytesIO(review.bundle(result,view['review_id']))) as z:
        manifest = json.loads(z.read('manifest.json'))
        assert manifest['relaxation']==full
        assert z.read('raw.csv')==trial[2].read_bytes()
        for k in ('single','double'):
            error = np.asarray(full['magnetic'][k]['residuals'])
            assert len(error)==d['observations']
            rows = np.array(d['plot']['rows'])-d['start']
            np.testing.assert_allclose(d['plot'][k],np.array(d['plot']['observed'])-error[rows])
    print('Synthetic ruler rows, slow and fast rates (/s), sensitivity, damping ratio, total c (N s/m) and sensitivity',
          d['start'],d['stop']-1,f['slow_per_s'],f['fast_per_s'],f['slow_range_per_s'],f['fast_range_per_s'],
          g['damping_ratio'],g['coefficient_N_s_m'],g['coefficient_range_N_s_m'])
    with monkeypatch.context() as patch:
        patch.setattr(relaxation,'VERSION','changed')
        assert review.buffered(name)[0]['review_id']!=quick['review_id']
    points(sid,'validation',[-10])
    changed = review.buffered(name)
    assert changed[0]['relaxation']['mechanical']['status']=='withheld'
    with pytest.raises(ValueError,match='changed'):
        review.refine(changed,quick['review_id'])
    assert storage.get_trial(name)==before
