"""Independent oscillator integration and isolated software ruler fixtures. No hardware."""
import io
import json
from zipfile import ZipFile

import numpy as np
import pytest
from scipy.integrate import solve_ivp

from app import acquisition, nonlinear_damping as drag, preprocessing_review as review, storage
from test_m8_linear_damping import oscillator
from test_m8_ruler import SENSOR, capture, points, revision, sample, sid


def motion(t,q,beta,sign=1):
    """Independent high-order adaptive solution in SI, returned in millimetres."""
    def rhs(t,state):
        z,v=state
        return v,-100*z-2*beta*v-q*abs(v)*v
    solution=solve_ivp(rhs,(0,t[-1]),[sign*.014,0.],t_eval=t,rtol=1.e-10,atol=1.e-12,method='DOP853')
    assert solution.success
    return solution.y[0]*1000


def save_drag_fixture(setup, model):
    """Simulate XYZ counts in the disposable signed ruler profile."""
    e=sample(setup,ruler_revision=model['id'])
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,rows=capture()
    meta['capture_id']=2
    positions=motion(np.arange(len(rows)-80)*.01,10.,.16)
    for i,z in enumerate(positions,start=80):
        rows[i]=(i,10000*i,round(20*z),round(-2*z),round(3*z),5,1)
    features,analysis,ok,reason=acquisition.analyze(e,meta,rows,'physical')
    assert ok,reason
    return storage.save_trial(e['id'],'physical',meta,rows,features,analysis,ok,reason,2)['id']


def simulated(q=6.,beta=.16,u=.025,jitter=0,sign=1):
    r,s,_=oscillator(jitter=jitter,uncertainty=u)
    t=(s['tick_us']-s['tick_us'][0])*1e-6
    s['displacement_mm']=.01+motion(t,q,beta,sign)
    return review._result(r,s,r['source'],None)


@pytest.mark.parametrize('q,jitter,sign',[(3.,0,1),(6.,1450,-1),(12.,600,1)])
def test_nested_models_on_identical_observed_ticks(q,jitter,sign):
    result=simulated(q,jitter=jitter,sign=sign)
    r,s,_=result
    before=review._encoded(r)
    assert r['nonlinear_damping']['status']=='ready'
    advanced=review.refine(result,r['review_id'])[0]
    assert before==review._encoded(r)
    assert advanced['linear_damping']==r['linear_damping']
    assert advanced['recovery']==r['recovery'] and advanced['quick_id']==r['review_id']
    d=advanced['nonlinear_damping']
    assert d['status']=='conditional' and not d['qualified']
    g=d['runs'][0]
    ref=r['linear_damping']['runs'][g['linear_run']]
    assert [g['start'],g['stop']]==[ref['start'],ref['stop']]
    assert g['first_tick_us']==s['tick_us'][g['start']]>2**32
    assert g['last_tick_us']==s['tick_us'][g['stop']-1]
    assert g['elapsed_s']==pytest.approx((g['last_tick_us']-g['first_tick_us'])*1e-6)
    assert g['projection_rms_mm']==ref['residual_rms_mm']
    n=g['observations']
    for model,p in [('linear',4),('quadratic',5)]:
        fit=g[model]
        assert fit['parameters']==p and fit['converged'] and fit['status']=='fitted'
        assert fit['evaluations']<=d['limits']['max_evaluations']
        assert len(fit['residuals_mm'])==n==g['stop']-g['start']
        mse=np.mean(np.square(fit['residuals_mm']))
        assert np.sqrt(mse)==pytest.approx(fit['residual_rms_mm'])
        k=p+1
        assert fit['aicc']==pytest.approx(n*np.log(mse)+2*k+2*k*(k+1)/(n-k-1))
        assert fit['step_error_mm']<.0025 and fit['condition']<1000.
    assert g['aicc_gain']==pytest.approx(g['linear']['aicc']-g['quadratic']['aicc'])
    assert g['aicc_gain']>6 and g['rms_gain_mm']>.025
    fit=g['quadratic']
    assert fit['q_per_m']==pytest.approx(q,rel=.001)
    assert fit['beta_per_s']==pytest.approx(.16,abs=.0001)
    assert fit['natural_rad_s']==pytest.approx(10.,abs=.0001)
    assert g['q_range_per_m'][0]<q<g['q_range_per_m'][1]
    assert g['implied_mass_kg']==pytest.approx(.07,abs=.00001)
    assert g['quadratic_kg_per_m']==pytest.approx(.07*q,rel=.001)
    assert g['quadratic_range_kg_per_m'][0]<.07*q<g['quadratic_range_kg_per_m'][1]
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    print('Simulated q target and estimate (1/m), jitter bound (us), linear and quadratic RMS (mm), AICc gain',
          q,float(fit['q_per_m']),jitter,g['linear']['residual_rms_mm'],fit['residual_rms_mm'],g['aicc_gain'])


@pytest.mark.parametrize('q,beta,u',[(0.,.16,.025),(.2,.16,.025),(15.,.20,.1732)])
def test_linear_weak_and_ambiguous_controls(q,beta,u):
    r,s,_=simulated(q,beta,u)
    d=drag.refine(r,s)
    assert d['status']=='withheld'
    g=d['runs'][0]
    assert g['status']=='withheld' and 'quadratic_kg_per_m' not in g
    assert 'q_range_per_m' not in g
    assert g['linear']['converged'] and g['quadratic']['converged']
    if q==.2:assert g['rms_gain_mm']<u and g['aicc_gain']>6
    if q==15.:assert 'sensitivity' in g['reason']
    print('Control q (1/m)',q,d['status'],g['reason'])


@pytest.mark.parametrize('fault',['missing','invalid','no_release','no_equilibrium','setup','mass','uncertainty',
                                  'stale','clock','repaired','growing','synthetic','incomplete'])
def test_ineligible_sources_never_start_solver(monkeypatch,fault):
    r,s,_=oscillator(beta=-.05 if fault=='growing' else .22)
    source=r['source']
    if fault=='missing':del r['ruler']
    if fault=='invalid':r['ruler']['inverse_reliable']=False
    if fault=='no_release':r['release_row']=None
    if fault=='no_equilibrium':r['references']['equilibrium']=None
    if fault=='setup':source['oscillator_setup']['setup']='other'
    if fault=='mass':source['oscillator_setup']['mass_kg']=.55
    if fault=='uncertainty':del source['oscillator_setup']['k_u_Nm']
    if fault=='stale':s['retained'][100]=False
    if fault=='clock':s['tick_us'][180:]+=40000
    if fault=='repaired':s['reconstructed'][350]=True
    if fault=='synthetic':source['origin']='synthetic'
    if fault=='incomplete':source['session_complete']=False
    monkeypatch.setattr(drag,'least_squares',lambda *a,**k:pytest.fail('Ineligible fit'))
    updated=review._result(r,s,source,None)[0]
    d=drag.refine(updated,s)
    assert d['status'] in ('withheld','conflict') and d['reason']
    assert all('quadratic' not in g for g in d['runs'])


def test_distinct_stretches_keep_contradictory_parameters():
    r,s,_=oscillator(uncertainty=.01)
    t=s['tick_us']*1e-6
    for a,b,q in [(0,470,3.),(520,1000,6.)]:
        s['displacement_mm'][a:b]=.01+motion(t[a:b]-t[a],q,.16)
    s['displacement_mm'][470:520]=.01
    updated=review._result(r,s,r['source'],None)[0]
    d=drag.refine(updated,s)
    assert d['status']=='conflict' and 'q_per_m' not in d
    assert [g['quadratic']['q_per_m'] for g in d['runs']]==pytest.approx([3.,6.],abs=.002)
    assert d['runs'][0]['stop']<=470 and d['runs'][1]['start']>=520


def test_no_optimizer_in_quick_review_or_dependency_on_magnetic_fit(monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(drag,'least_squares',lambda *a,**k:pytest.fail('Quick optimizer'))
        r,s,path=simulated()
    r['selection']['refinement']=None
    refined=review.refine((r,s,path),r['review_id'])[0]
    assert refined['nonlinear_damping']['status']=='conditional'
    assert refined['selection']==r['selection']


@pytest.mark.parametrize('fault',['limit','numerical','singular','budget'])
def test_solver_failures_preserve_reference(monkeypatch,fault):
    r,s,_=simulated()
    before=review._encoded(r['linear_damping'])
    if fault=='limit':monkeypatch.setitem(drag.LIMITS,'max_evaluations',1)
    if fault=='budget':monkeypatch.setitem(drag.LIMITS,'max_steps',10)
    if fault=='singular':monkeypatch.setattr(np.linalg,'cond',lambda a:np.inf)
    if fault=='numerical':
        def fail(*a,**k):
            raise np.linalg.LinAlgError()
        monkeypatch.setattr(drag,'least_squares',fail)
    g=drag.refine(r,s)['runs'][0]
    assert g['status']=='withheld' and 'quadratic_kg_per_m' not in g
    assert {'limit':'converge','numerical':'Numerical','singular':'separated','budget':'budget'}[fault] in g['reason']
    assert before==review._encoded(r['linear_damping'])


def test_ruler_review_download_and_invalidation(sid,revision,monkeypatch):
    name=save_drag_fixture(sid,revision)
    before=storage.get_trial(name)
    result=review.buffered(name)
    quick=review.preview(result)
    assert quick['nonlinear_damping']['status']=='ready'
    advanced=review.refine(result,quick['review_id'])
    view=review.preview(advanced)
    d=view['nonlinear_damping']
    assert d['status']=='conditional'
    g=d['runs'][0]
    assert g['quadratic']['q_per_m']==pytest.approx(10.,abs=.15)
    assert 'residuals_mm' not in g['linear'] and 'residuals_mm' not in g['quadratic']
    full=advanced[0]['nonlinear_damping']
    assert len(drag.preview(dict(full,runs=full['runs']*18))['runs'])==12
    with ZipFile(io.BytesIO(review.bundle(advanced,view['review_id']))) as z:
        manifest=json.loads(z.read('manifest.json'))
        assert manifest['nonlinear_damping']==full
        assert z.read('raw.csv')==result[2].read_bytes()
        assert len(full['runs'][0]['quadratic']['residuals_mm'])==g['observations']
    print('Quantized signed ruler target 10/m, estimate, sensitivity, beta (/s), gain (mm)',
          g['quadratic']['q_per_m'],g['q_range_per_m'],g['quadratic']['beta_per_s'],g['rms_gain_mm'])
    with monkeypatch.context() as patch:
        patch.setattr(drag,'VERSION','changed')
        assert review.buffered(name)[0]['review_id']!=quick['review_id']
    points(sid,'validation',[-10])
    changed=review.buffered(name)
    assert changed[0]['nonlinear_damping']['status']=='withheld'
    with pytest.raises(ValueError,match='changed'):
        review.refine(changed,quick['review_id'])
    assert storage.get_trial(name)==before
