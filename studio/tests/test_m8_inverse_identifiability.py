"""Synthetic identifiability controls and disposable buffered releases. No hardware."""
from copy import deepcopy
import io
from itertools import product
import json
import math
from zipfile import ZipFile

import numpy as np
import pytest

from app import acquisition, inverse_identifiability as inverse, preprocessing_review as review, storage
from app.m3 import models, service
from test_m8_fluid_consistency import save_standard
from test_m8_geometry import measured
from test_m8_physical_uncertainty import snapshot
from test_m8_rheology import CONSTANT, MODEL, registered
from test_m8_ruler import HOLD, SENSOR, TRAIN, approve, capture, points, revision, sample, sid
from test_m8_sphere_drag import inputs


def test_rank_and_small_fluid_resolution():
    total = dict(value=.1,range=[.0985,.103])
    d = inverse._partition(total)
    assert d['zero_possible_share']==pytest.approx(.015)
    assert d['rank']==1 and d['parameters']==2
    # The first hypothetical contribution is unresolved even with the baseline fixed.
    a,b = d['examples']
    assert a['zero_possible_at_fixed_background'] and not b['zero_possible_at_fixed_background']
    assert a['fixed_background_gain']==100 and b['fixed_background_gain']==50
    speeds = np.array([-.05,0.,.093,.004,-.023])
    assert np.linalg.matrix_rank(np.column_stack([speeds,speeds]))==d['rank']
    for case in a,b:
        c0,cf = case['background_N_s_m'],case['fluid_N_s_m']
        assert c0*speeds+cf*speeds==pytest.approx(total['value']*speeds)
        delta = .00001
        assert (delta/cf)/(delta/total['value'])==pytest.approx(case['fixed_background_gain'])
    exact = inverse._partition(dict(value=.1,range=[.1,.1]))
    assert exact['zero_possible_share']==0 and exact['status']=='ambiguous'


def coefficient(v,diameter_mm,density,mu_cp):
    # Independent check via frontal area and the dimensionless drag coefficient.
    d = diameter_mm*.001
    re = density*v*d/(mu_cp*.001)
    cd = 24/re*(1+.15*re**.687)
    return .5*density*v*cd*math.pi*d**2/4


@pytest.mark.parametrize('mu,dm,expected',[(1.,.01,'separated'),(1.,.4,'overlap'),(50.,.01,'separated')])
def test_free_scale_matches_entire_curve(mu,dm,expected):
    f,_ = inputs(d=10.,dd=.01,rho=990.,dr=1.,mu=mu,dm=dm,u=.035,du=.0005)
    d = inverse._contrast(f)
    assert d['fixed_scale']==expected and d['status']=='ambiguous'
    assert d['free_parameters']==3 and d['independent_terms']==2
    for g in d['scenarios']:
        ratio = g['viscosity_ratio']
        corners = [coefficient(v,diam,rho,ratio*m) for v,diam,rho,m in
                   product([.0345,.0355],[9.99,10.01],[989.,991.],[mu-dm,mu+dm])]
        assert g['range_N_s_m']==pytest.approx([min(corners),max(corners)])
        assert g['coefficient_N_s_m']==pytest.approx(coefficient(.035,10.,990.,ratio*mu))
    matched = d['matched']
    speeds = np.geomspace(.00001,.0355,39)
    curves = []
    for g in matched:
        assert g['drag_scale']>0 and g['background_N_s_m']>=0
        curve = g['background_N_s_m']+g['drag_scale']*coefficient(speeds,10.,990.,mu*g['viscosity_ratio'])
        assert d['matched_range_N_s_m'][0] <= g['total_N_s_m'] <= d['matched_range_N_s_m'][1]
        curves.append(curve)
    np.testing.assert_allclose(*curves,rtol=1e-13,atol=0)
    assert matched[0]['total_N_s_m']==pytest.approx(matched[1]['total_N_s_m'])
    print('Steady synthetic mu (cP), fixed-scale envelopes, maximum compensated gap (N s/m)',
          mu,expected,float(max(abs(curves[0]-curves[1]))))


def test_low_viscosity_log_sensitivity():
    gains = []
    for mu in (1.,10.,100.):
        f,_ = inputs(d=10.,dd=.02,rho=1000.,dr=5.,mu=mu,dm=.1,u=.06,du=.003)
        d = inverse._contrast(f)
        step = 1.e-5
        a,b = [coefficient(.06,10.,1000.,mu*math.exp(t)) for t in (-step,step)]
        assert d['inverse_gain']==pytest.approx(2*step/math.log(b/a),rel=1e-8)
        assert d['inverse_gain_range'][0]<d['inverse_gain']<d['inverse_gain_range'][1]
        gains.append(d['inverse_gain'])
    assert gains[0]>gains[1]>gains[2]>1.
    print('Fixed-background amplification at 1, 10, 100 cP',gains)


@pytest.mark.parametrize('change',['high Re','uncertainty','circular','refusal','changed Re'])
def test_no_unsupported_steady_contrast(change):
    f,_ = inputs(mu=1.,dm=.01,d=10.,u=.05)
    if change=='high Re': f = inputs(mu=1.,dm=.1,d=10.,u=.098)[0]
    if change=='uncertainty': f['fluid']['dynamic_u_cP']=1.
    if change=='circular': f['fluid']['basis']='empirical sample estimate'
    if change=='refusal': f['status']='withheld'
    if change=='changed Re': f['reynolds']*=2
    with pytest.raises(ValueError):
        inverse._contrast(f)


def test_supported_low_viscosity_standard(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path/'low')
    storage.init()
    # Bring the independent isolated inertia into agreement with the synthetic timing mass.
    setup = measured(odr='200',mass_g=94.)['id']
    points(setup,'training',TRAIN)
    points(setup,'holdout',HOLD)
    v = service.build(setup,'ruler')
    approve(v)
    e = sample(setup,ruler_revision=v['id'],kind='known',density_uncertainty=2,
               reference_cp=2.5,reference_source='Low viscosity software control')
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,rows = capture()
    f,a,ok,reason = acquisition.analyze(e,meta,rows,'physical')
    assert ok,reason
    name = storage.save_trial(e['id'],'physical',meta,rows,f,a,ok,reason,1)['id']
    assert models.register_run(dict(experiment=e['id'],setup=setup,role='diagnostic',batch='Test',
                                    fluid=e['fluid'],source=e['reference_source'],reference_T=25.,
                                    u_cp=.1,rheology=CONSTANT))['eligible']==1
    r,s,_ = review.buffered(name)
    d = r['inverse_identifiability']
    assert d['status']=='ambiguous' and d['isolated_status']=='conditional'
    assert d['steady']['behavior']=='newtonian' and d['steady']['status']=='ambiguous'
    assert d['steady']['scenarios'][0]['reynolds_range']==r['fluid_consistency']['reynolds_range']
    assert d['dynamic_cP'] is None and d['kinematic_cSt'] is None
    assert not d['qualified'] and not r['recovery']['results']['dynamic_viscosity']['value']
    assert d['linear']['total_N_s_m']==r['force_balance']['runs'][0]['energy_total_N_s_m']
    assert d['linear']['examples'][1]['zero_possible_at_fixed_background']
    print('Synthetic 2.5 cP reference, status, unresolved share, fixed-scale gain',
          d['status'],d['linear']['zero_possible_share'],d['steady']['inverse_gain'])


@pytest.mark.parametrize('change',[
    'hash','demo','incomplete','rejected','sample','setup','revision','zero','equilibrium','temperature pair',
    'release','missing density','spring','displacement','clock','gap','repair','stage','spike','bad row',
    'not retained','turn','window','support','coefficient','mechanical','baseline','mixed models','two intervals',
    'weak window','timing coefficient','isolated status'])
def test_reject_stale_or_unsupported_intervals(snapshot,change):
    r,s,_ = deepcopy(snapshot)
    src = r['source']
    g = r['force_balance']['runs'][0]
    i = g['start']+3
    if change=='hash': src['input_hashes_match']=False
    if change=='demo': src['origin']='demo'
    if change=='incomplete': src['session_complete']=False
    if change=='rejected': src['accepted']=False
    if change=='sample': src['name']='different'
    if change=='setup': src['sphere_setup']['setup']='different'
    if change=='revision': r['ruler']['revision']='wrong'
    if change=='zero': r['ruler']['reference_errors_mm']['eq']+=.01
    if change=='equilibrium': r['references']['equilibrium']=None
    if change=='temperature pair': src['density_input']['temperature_C']+=.5
    if change=='release': r['release_row']+=1
    if change=='missing density': del src['density_input']
    if change=='spring': src['oscillator_setup']['k_Nm']*=2
    if change=='displacement': s['displacement_mm'][i]+=.001
    if change=='clock': s['tick_us'][i]=s['tick_us'][i-1]
    if change=='gap': s['segment'][i:]+=1
    if change=='repair': s['reconstructed'][i]=True
    if change=='stage': s['stage'][i]='hold'
    if change=='spike': s['spike_axes'][i]=1
    if change=='bad row': s['observed'][i]=False
    if change=='not retained': s['retained'][i]=False
    if change=='turn': r['energy_loss']['runs'][0]['turns'][1]['position_m']+=.001
    if change=='window': g['stop']-=1
    if change=='weak window': r['weak_form']['runs'][0]['start']+=1
    if change=='timing coefficient': r['linear_damping']['runs'][0]['coefficient']['value']*=2
    if change=='isolated status': g['isolated']['status']='conditional'
    if change=='support': r['physical_uncertainty']['models']['start']+=1
    if change=='coefficient': g['energy_total_N_s_m']['value']*=1.01
    if change=='mechanical': r['mechanical_loss']['runs'][0]['friction_N'][0]=.001
    if change=='baseline': r['mechanical_loss']['dry_correction_N_s_m']=0.
    if change=='mixed models': r['history_damping']['status']='conditional'
    if change=='two intervals': r['force_balance']['runs'].append(deepcopy(g))
    d = inverse.compare(r,s,src)
    assert d['status'] in ('withheld','conflict') and d['reason']
    assert d['dynamic_cP'] is None and 'linear' not in d and 'steady' not in d


@pytest.mark.parametrize('change',['reference','motion','empirical','units','temperature','drag','rate law'])
def test_refuse_steady_keep_timing(snapshot,change):
    r,s,_ = deepcopy(snapshot)
    flow,data = r['fluid_consistency'],r['physical_uncertainty']
    if change=='reference': del flow['fluid']['campaign']
    if change=='motion': flow['motion']['start']+=1
    if change=='empirical': data['fluid']['basis']='empirical sample estimate'
    if change=='units': flow['fluid']['dynamic_cP']/=1000
    if change=='temperature': r['source']['temperature_u_C']=.6
    if change=='drag': r['sphere_drag']['benchmark']['finite_N']*=1.01
    if change=='rate law': data['fluid']['behavior']='apparent'
    d = inverse.compare(r,s,r['source'])
    assert d['steady']['status']=='withheld' and 'matched' not in d['steady']
    assert d['linear']==r['inverse_identifiability']['linear']


def test_apparent_reference_refused(sid,revision):
    _,(r,s,_) = registered(sid,revision,MODEL)
    assert r['fluid_consistency']['interpretation']['status']=='apparent'
    d = r['inverse_identifiability']
    assert d['linear']['status']=='ambiguous' and d['steady']['status']=='withheld'
    assert 'rate-dependent' in d['steady']['reason'] and d['dynamic_cP'] is None


def test_missing_reference(sid,revision):
    name = save_standard(sid,revision,register=False)
    d = review.buffered(name)[0]['inverse_identifiability']
    assert d['linear']['status']=='ambiguous' and d['steady']['status']=='withheld'
    assert 'scenarios' not in d['steady']


def test_quick_refined_and_refusal_provenance(sid,revision,monkeypatch):
    name = save_standard(sid,revision)
    before = storage.get_trial(name)
    trial = review.buffered(name)
    r,s,path = trial
    quick = review.preview(trial)['inverse_identifiability']
    assert quick['provisional'] and quick['steady']['behavior']=='unknown'
    assert quick['outside_calibration'] and quick['status']=='conflict'
    assert quick['isolated_status']=='conflict' and quick['linear']['status']=='ambiguous'
    assert quick['steady']['start']==r['release_row'] < quick['start']
    original = review._encoded(r)
    result = review.refine(trial,r['review_id'])
    assert review._encoded(r)==original
    refined = result[0]
    view = review.preview(result)['inverse_identifiability']
    assert not view['provisional'] and view['steady']==quick['steady']
    with ZipFile(io.BytesIO(review.bundle(result,refined['review_id']))) as z:
        m = json.loads(z.read('manifest.json'))
        assert z.read('raw.csv')==path.read_bytes()
        assert m['inverse_identifiability']==view
        assert view['revision']==m['ruler']['revision'] and view['setup']==sid
        assert view['steady']['record']==m['fluid_consistency']['fluid']['record']
        assert view['dynamic_cP'] is None and view['kinematic_cSt'] is None
    with monkeypatch.context() as patch:
        patch.setattr(inverse,'VERSION','changed')
        assert review.buffered(name)[0]['review_id']!=r['review_id']
        updated = review.refine(trial,r['review_id'])[0]
        assert updated['review_id']!=refined['review_id']
        for key in ('recovery','selection','force_balance','physical_uncertainty','fluid_consistency'):
            assert review._encoded(updated[key])==review._encoded(refined[key])
    points(sid,'validation',[-10])
    changed = review.buffered(name)
    with pytest.raises(ValueError,match='changed'):
        review.bundle(changed,r['review_id'])
    with ZipFile(io.BytesIO(review.bundle(changed,changed[0]['review_id']))) as z:
        refused = json.loads(z.read('manifest.json'))['inverse_identifiability']
        assert refused['status']=='withheld' and refused['reason'] and 'linear' not in refused
        assert z.read('raw.csv')==path.read_bytes()
    assert storage.get_trial(name)==before
