"""Analytic free-motion checks and a disposable ruler trial. No hardware or viscosity inference."""
import io
import json
import math
from zipfile import ZipFile

import numpy as np
import pytest

from app import energy_loss as energy, preprocessing_review as review, storage
from test_m8_linear_damping import oscillator, save_ruler_fixture
from test_m8_ruler import points, revision, sid


@pytest.mark.parametrize('beta,hz,jitter,sign,noise',[
    (.22,1.6,0,1,0.),(.32,1.3,1450,-1,0.),(.45,1.1,850,1,0.),(.31,1.5,950,1,.01)])
def test_analytic_turn_loss_and_work(beta,hz,jitter,sign,noise):
    r,s,_=oscillator(beta,hz,jitter,sign=sign,uncertainty=.15 if noise else .025)
    if noise:
        s['displacement_mm']+=np.random.default_rng(43).normal(0,noise,len(s['tick_us']))
        r=review._result(r,s,r['source'],None)[0]
    d=r['energy_loss']
    assert d['status']=='conditional' and not d['qualified']
    g=d['runs'][0]
    linear=r['linear_damping']['runs'][g['linear_run']]
    weak=r['weak_form']['runs'][g['linear_run']]
    for key in ('start','stop','observations','elapsed_s','first_tick_us','last_tick_us'):
        assert g[key]==linear[key]==weak[key]
    assert g['first_tick_us']>2**32 and g['convergence']=='direct'
    a,b=g['start'],g['stop']
    t=(s['tick_us']-s['tick_us'][0])*1e-6
    # Exact extrema of x(t)=0.014 exp(-beta t) cos(w t) occur at tan(w t)=-beta/w.
    w=2*math.pi*hz
    phase=math.atan(beta/w)
    ends=(np.rint((w*t[[a,b-1]]+phase)/math.pi)*math.pi-phase)/w
    ideal=.5*7*(.014*np.exp(-beta*ends)*np.cos(w*ends))**2
    target=ideal[0]-ideal[1]
    c=2*7*beta/(w*w+beta*beta)
    for actual,expected,bounds in [(g['net_loss_J'],target,g['loss_range_J']),
                                    (g['speed_integral_m2_s'],target/c,g['integral_range_m2_s']),
                                    (g['coefficient_N_s_m'],c,g['coefficient_range_N_s_m'])]:
        assert actual==pytest.approx(expected,rel=.01)
        assert bounds[0]<expected<bounds[1] and bounds[0]<actual<bounds[1]
    assert g['net_loss_J']==pytest.approx(g['first_J']-g['last_J'])
    assert g['relative_residual']<.02 and g['relative_grid_change']<.01
    assert g['comparisons']['turn']['coefficient_N_s_m']==linear['coefficient']['value']
    assert g['comparisons']['weak']['coefficient_N_s_m']==weak['coefficient_N_s_m']
    for model in g['comparisons'].values():
        assert model['predicted_J']==pytest.approx(target,rel=.01)
        assert sum(model['residuals_J'])==pytest.approx(g['net_loss_J']-model['predicted_J'])
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    print('Synthetic beta (/s), jitter (us), noise (mm), target and observed loss (J), equivalent coefficient (N s/m)',
          beta,jitter,noise,float(target),g['net_loss_J'],float(g['coefficient_N_s_m']))


def test_half_swing_balance_on_recorded_timestamps_and_common_stiffness():
    r,s,_=oscillator(jitter=1240)
    d=r['energy_loss']
    g=d['runs'][0]
    rows=r['linear_damping']['runs'][0]['turn_rows']
    assert [turn['row'] for turn in g['turns']]==rows
    assert len(g['half_swings'])==len(rows)-1==g['swings']
    dt=np.diff(s['tick_us'])*1e-6
    x=(s['displacement_mm']-d['equilibrium_mm'])/1000
    for i,p in enumerate(g['turns']):
        assert p['position_m']==pytest.approx(x[rows[i]])
        assert p['tick_us']==s['tick_us'][rows[i]]
        assert p['spring_J']==pytest.approx(3.5*x[rows[i]]**2)
    for i,item in enumerate(g['half_swings']):
        a,last=rows[i:i+2]
        assert (item['start'],item['stop'])==(a,last+1)
        assert item['elapsed_s']==pytest.approx(dt[a:last].sum())
        q=sum((x[j+1]-x[j])**2/dt[j] for j in range(a,last))
        assert item['speed_integral_m2_s']==pytest.approx(q)
        expected=3.5*(x[a]**2-x[last]**2)
        assert item['loss_J']==pytest.approx(expected)
        assert g['residuals_J'][i]==pytest.approx(expected-g['coefficient_N_s_m']*q)
        first,second=[p['height_range_m'] for p in g['turns'][i:i+2]]
        candidates=[.5*k*(h1*h1-h2*h2) for k in (6.9,7.1) for h1 in first for h2 in second]
        assert item['loss_range_J']==pytest.approx([min(candidates),max(candidates)])
    assert sum(v['loss_J'] for v in g['half_swings'])==pytest.approx(g['net_loss_J'])
    assert sum(v['speed_integral_m2_s'] for v in g['half_swings'])==pytest.approx(g['speed_integral_m2_s'])
    assert g['residual_rms_J']==pytest.approx(np.mean(np.square(g['residuals_J']))**.5)


def test_integral_sensitivity_covers_shared_position_perturbations():
    t=np.arange(81)*.01
    x=.011*np.cos(2*np.pi*t/.4)
    turns=np.arange(0,81,20)
    u=.00015
    _,_,total,bounds,_=energy._speed_integral(t,x,turns,u)
    assert bounds[0]<total<bounds[1]
    for direction in (np.ones(len(t)),(-1.)**np.arange(len(t)),
                      np.sign(np.diff(np.r_[0.,np.diff(x)/np.diff(t),0.]))):
        for sign in (-1,1):
            perturbed=x+sign*u*direction+u
            q=np.sum(np.diff(perturbed)**2/np.diff(t))
            assert bounds[0]<=q<=bounds[1]


@pytest.mark.parametrize('fault',['missing','invalid','wrong_setup','no_mass','no_k','uncertain_k','no_zero',
                                  'no_release','gap','clock','stage','repair','growth','weak','simulated','incomplete'])
def test_no_mechanical_energy_without_physical_support(fault):
    r,s,_=oscillator(beta=-.05 if fault=='growth' else .22)
    source=r['source']
    setup=source['oscillator_setup']
    if fault=='missing':del r['ruler']
    if fault=='invalid':r['ruler']['inverse_reliable']=False
    if fault=='wrong_setup':setup['setup']='other'
    if fault=='no_mass':del setup['mass_kg']
    if fault=='no_k':del setup['k_Nm']
    if fault=='uncertain_k':setup['k_u_Nm']=7.
    if fault=='no_zero':r['references']['equilibrium']=None
    if fault=='no_release':r['release_row']=None
    if fault=='gap':s['retained'][490]=False
    if fault=='clock':s['tick_us'][490:]+=20000
    if fault=='stage':s['stage'][490]='hold'
    if fault=='repair':s['reconstructed'][490]=True
    if fault=='weak':s['displacement_mm']*=.0001
    if fault=='simulated':source['origin']='synthetic'
    if fault=='incomplete':source['session_complete']=False
    d=review._result(r,s,source,None)[0]['energy_loss']
    assert d['status'] in ('withheld','conflict') and d['reason']
    assert all('net_loss_J' not in g and 'coefficient_N_s_m' not in g and g['reason'] for g in d['runs'])


@pytest.mark.parametrize('fault,reason',[('growth','rise'),('spike','residuals'),
                                         ('rough','spacing'),('mismatch','disagrees')])
def test_balance_checks_after_support_selection(fault,reason):
    # Isolate the balance checks after fixing the reference rows.
    r,s,_=oscillator()
    j=r['linear_damping']['runs'][0]['turn_rows'][2]
    if fault=='growth':s['displacement_mm'][j-1:j+2]*=1.15
    if fault=='spike':s['displacement_mm'][j]*=1.15
    if fault=='rough':s['displacement_mm']+=.2*(-1.)**np.arange(len(s['tick_us']))
    if fault=='mismatch':r['weak_form']['runs'][0]['coefficient_N_s_m']*=2
    g=energy.compare(r,s)['runs'][0]
    assert g['status'] in ('withheld','conflict') and reason in g['reason']
    assert 'coefficient_N_s_m' not in g
    if fault=='growth':
        assert any(p['loss_J']<0 and p['status']=='growth' for p in g['half_swings'])


def test_short_support_retains_only_comparable_model():
    r,_,_=oscillator(release=780)
    g=r['energy_loss']['runs'][0]
    assert g['status']=='conditional' and g['start']>=780
    assert set(g['comparisons'])=={'turn'} and g['weak_status']=='withheld'


def test_contradictory_stretches_do_not_share_a_balance():
    r,s,_=oscillator()
    t=s['tick_us']*1e-6
    for a,b,rate in [(0,470,.15),(520,1000,.45)]:
        local=t[a:b]-t[a]
        s['displacement_mm'][a:b]=.01+14*np.exp(-rate*local)*np.cos(2*np.pi*1.6*local)
    s['displacement_mm'][470:520]=.01
    d=review._result(r,s,r['source'],None)[0]['energy_loss']
    assert d['status']=='conflict' and 'net_loss_J' not in d
    assert d['runs'][0]['stop']<=470 and d['runs'][1]['start']>=520
    assert all(g['net_loss_J']>0 and 'coefficient_N_s_m' not in g for g in d['runs'])


def test_disposable_signed_ruler_review_zip_and_invalidation(sid,revision,monkeypatch):
    name=save_ruler_fixture(sid,revision)
    before=storage.get_trial(name)
    result=review.buffered(name)
    r,s,path=result
    d=r['energy_loss']
    g=d['runs'][0]
    assert d['setup']==sid and d['revision']==revision['id']
    assert g['net_loss_J']==pytest.approx(.000418,rel=.01)
    assert g['unresolved']==2 and g['swings']==8
    quick=review.preview(result)
    advanced=review.refine(result,r['review_id'])
    assert review.preview(advanced)['energy_loss']==quick['energy_loss']
    view=quick['energy_loss']['runs'][0]
    assert not {'turns','half_swings','residuals_J'} & set(view)
    assert 'residuals_J' not in view['comparisons']['turn']
    assert len(energy.preview(dict(d,runs=d['runs']*18))['runs'])==12
    with ZipFile(io.BytesIO(review.bundle(advanced,advanced[0]['review_id']))) as z:
        assert json.loads(z.read('manifest.json'))['energy_loss']==d
        assert z.read('raw.csv')==path.read_bytes()
    print('Simulated ruler, loss and sensitivity (J), coefficient and sensitivity (N s/m), unresolved swings',
          g['net_loss_J'],list(map(float,g['loss_range_J'])),float(g['coefficient_N_s_m']),
          list(map(float,g['coefficient_range_N_s_m'])),g['unresolved'])
    with monkeypatch.context() as patch:
        patch.setattr(energy,'VERSION','changed')
        assert review.buffered(name)[0]['review_id']!=r['review_id']
    points(sid,'validation',[-10])
    updated=review.buffered(name)
    assert not updated[0]['energy_loss']['runs']
    with pytest.raises(ValueError,match='changed'):
        review.refine(updated,r['review_id'])
    assert storage.get_trial(name)==before
