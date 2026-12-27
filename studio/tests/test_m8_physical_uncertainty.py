"""Analytic interval checks and disposable replay only. No device access."""
from copy import deepcopy
import io
from itertools import product
import json
import math
from zipfile import ZipFile

import numpy as np
import pytest

from app import physical_uncertainty as sensitivity, preprocessing_review as review, storage
from app.m3 import service
from test_m8_fluid_consistency import save_standard
from test_m8_geometry import measured
from test_m8_rheology import CONSTANT, MODEL, registered
from test_m8_ruler import HOLD, TRAIN, approve, points, revision, sid


@pytest.fixture
def standard(sid, revision):
    return review.buffered(save_standard(sid,revision))


@pytest.fixture(scope='module')
def snapshot(tmp_path_factory):
    # All refusal cases use copies of one disposable release. No DB access during mutation.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(storage,'HOME',tmp_path_factory.mktemp('uncertainty'))
        storage.init()
        setup = measured(odr='200')['id']
        points(setup,'training',TRAIN)
        points(setup,'holdout',HOLD)
        v = service.build(setup,'ruler')
        approve(v)
        return review.buffered(save_standard(setup,v))


def test_mechanical_corners_and_shared_equilibrium(standard):
    r,s,_ = standard
    # Inject a wider, nonzero calibration range in the software control, including both k endpoints.
    src = deepcopy(r['source'])
    src['oscillator_setup']['k_u_Nm'] = src['spring_calibration']['k_u_Nm'] = .4
    r = review._result(deepcopy(r),s,src,None)[0]
    d = r['physical_uncertainty']
    assert d['outside_calibration'] and not d['qualified']
    z = s['displacement_mm'][r['release_row']:]
    zero,u = r['ruler']['reference_errors_mm']['eq'],r['ruler']['uncertainty_mm']
    assert d['upper_row']==np.argmin(z)+r['release_row']
    assert d['lower_row']==np.argmax(z)+r['release_row']
    stroke = d['travel_mm']
    assert stroke['range']==pytest.approx([np.ptp(z)-2*u,np.ptp(z)+2*u])
    assert stroke['by_input']['equilibrium_mm']==pytest.approx([np.ptp(z)]*2)
    extension,demand = [],[]
    for m,radius,rho,k,du,de in product((.0249,.0251),(.00995,.01005),(996,1000),(6.6,7.4),(-u,u),(-u,u)):
        f = 9.80665*(m-rho*4*math.pi*radius**3/3)
        extension.append(1000*f/k)
        demand.append(f+.001*k*(min(z)+du-zero-de))
    assert d['static_extension_mm']['range']==pytest.approx([min(extension),max(extension)])
    force = d['minimum_demand_N']
    assert force['range']==pytest.approx([min(demand),max(demand)])
    for key,delta in [('mass_kg',.0001*9.80665),('stiffness_N_m',.0004*abs(min(z)-zero)),
                      ('upper_mm',.007*u),('equilibrium_mm',.007*u)]:
        assert force['by_input'][key]==pytest.approx([force['value']-delta,force['value']+delta])
    assert d['fluid']['status']=='withheld'
    # Joint decay cancels k for timing even when k is uncertain. It must affect the isolated model.
    models = d['models']
    timed = models['timing']['decay_per_s']
    ideal = models['isolated']['decay_per_s']
    assert timed['by_input']['stiffness_N_m']==[timed['value']]*2
    assert ideal['by_input']['stiffness_N_m']==pytest.approx([ideal['value']*k/7 for k in (6.6,7.4)])
    print('Analytic corners, static extension (mm), minimum spring demand (N), travel (mm)',
          d['static_extension_mm']['range'],force['range'],stroke['range'])


def test_decay_analytic_mass_scenarios(standard):
    r = standard[0]
    d = r['physical_uncertainty']
    models = d['models']
    assert d['status']==models['status']=='conflict'
    assert models['timing']['status']=='conditional' and models['isolated']['status']=='conflict'
    assert models['provisional']
    turn = r['linear_damping']['runs'][0]
    work = r['energy_loss']['runs'][0]
    c = work['coefficient_N_s_m']
    c0,c1 = work['coefficient_range_N_s_m']
    timed = models['timing']['decay_per_s']
    a,b = turn['half_period_range_s']
    low,high = turn['half_log_loss_range']
    assert timed['range']==pytest.approx([c0*(math.pi**2+low**2)/(14*b**2),c1*(math.pi**2+high**2)/(14*a**2)])
    assert timed['value']==pytest.approx(c/(2*turn['coefficient']['implied_mass_kg']))
    ideal = models['isolated']
    for name,coeffs in [('decay_per_s',[.5]),('scenario_per_s',[0.,1.])]:
        values = [loss/(2*(m+ca*rho*math.pi*d**3/6)) for m,rho,d,ca,loss in
                  product([.0249,.0251],[996.,1000.],[.0199,.0201],coeffs,[c0,c1])]
        assert ideal[name]['range']==pytest.approx([min(values),max(values)])
    assert timed['range'][1]<ideal['decay_per_s']['range'][0]
    print('Synthetic decay (1/s), timing, isolated and separate coefficient scenario',
          timed['range'],ideal['decay_per_s']['range'],ideal['scenario_per_s']['range'])


def test_probe_bias_and_drift():
    value = dict(temperature_C=25.,temperature_pair_C=[24.8,25.2])
    result = sensitivity._temperature(value,.3,25.)
    assert result['status']=='conditional' and result['drift_C']==pytest.approx(.4)
    assert result['mean_C']['range']==[24.7,25.3] and result['envelope_C']==[24.5,25.5]
    assert result['offset_range_C']==[-.5,.5]
    assert sensitivity._temperature(value,.301,25.)['status']=='withheld'
    assert sensitivity._temperature(dict(value,temperature_pair_C=[25.3,24.7]),.1,25.)['status']=='withheld'


@pytest.mark.parametrize('u',[None,0.,float('nan'),.51])
def test_missing_or_unsupported_thermometer(snapshot,u):
    r,s,_ = snapshot
    d = sensitivity.compare(r,s,dict(r['source'],temperature_u_C=u))
    assert d['temperature']['status']==d['fluid']['status']=='withheld'
    assert 'kinematic_cSt' not in d['fluid'] and 'reynolds' not in d['fluid']
    assert d['travel_mm']==r['physical_uncertainty']['travel_mm']
    assert 'temperature law' in d['missing'][0]


@pytest.mark.parametrize('law',[None,CONSTANT,MODEL,dict(MODEL,index=1.5)])
def test_fluid_endpoints_and_fixed_law(sid,revision,law):
    _,(r,s,_) = registered(sid,revision,law)
    d = r['physical_uncertainty']
    f = d['fluid']
    assert f['status']=='conditional' and d['temperature']['probe_u_C']==.1
    speeds = r['fluid_consistency']['motion']['speed_range_m_s']
    values,nu,re = [],[],[]
    for mu,v,rho,diam in product([9.9,10.1],speeds,[996.,1000.],[19.9,20.1]):
        if law and 'index' in law:
            mu *= ((1+(.2*2000*v/diam)**2)/(1+.4**2))**((law['index']-1)/2)
        values.append(mu)
        nu.append(1000*mu/rho)
        re.append(rho*v*diam/mu)
    assert f['kinematic_cSt']['range']==pytest.approx([min(nu),max(nu)])
    if law and 'index' in law:
        assert 'reynolds' not in f and f['fixed']['index']==law['index']
        assert f['apparent_cP']['range']==pytest.approx([min(values),max(values)])
        assert 'speed_m_s' in f['kinematic_cSt']['by_input']
        assert 'flow index' in d['missing'][-1]
    else:
        assert f['behavior']==('newtonian' if law else 'unknown')
        assert f['reynolds']['range']==pytest.approx([min(re),max(re)])
        assert f['kinematic_cSt']['by_input']['density_kg_m3']==pytest.approx([10,10000/996])


@pytest.mark.parametrize('change',[
    'demo','hash','incomplete','revision','setup','mass','diameter','density','stiffness','missing calibration',
    'equilibrium','zero','release','unobserved','gap','repaired','spike','stage','clock','nan','slack'])
def test_refuse_incompatible_evidence(snapshot,change):
    r,s,_ = deepcopy(snapshot)
    src = r['source']
    j = r['release_row']+20
    if change=='demo': src['origin']='demo'
    if change=='hash': src['input_hashes_match']=False
    if change=='incomplete': src['session_complete']=False
    if change=='revision': r['ruler']['revision']='changed'
    if change=='setup': src['sphere_setup']['setup']='other'
    if change=='mass': src['oscillator_setup']['mass_u_g'] = None
    if change=='diameter': src['sphere_setup']['sphere_diameter_mm']+=1
    if change=='density': src['density_input']['density_unit']='g/mL'
    if change=='stiffness': src['oscillator_setup']['k_u_Nm']=.5
    if change=='missing calibration': src['spring_calibration']=None
    if change=='equilibrium': r['references']['equilibrium']=None
    if change=='zero': r['ruler']['reference_errors_mm']['eq']+=.01
    if change=='release': r['release_row']+=1
    if change=='unobserved': s['observed'][j]=False
    if change=='gap': s['segment'][j:]+=1
    if change=='repaired': s['reconstructed'][j]=True
    if change=='spike': s['spike_axes'][j]=1
    if change=='stage': s['stage'][j]='hold'
    if change=='clock': s['tick_us'][j]=s['tick_us'][j-1]
    if change=='nan': s['displacement_mm'][j]=np.nan
    if change=='slack': r['spring_tension']['post_release']['status']='ambiguous'
    d = sensitivity.compare(r,s,src)
    assert d['status']=='withheld' and d['reason'] and 'inputs' not in d


def test_branch_refusals_keep_independent_evidence(snapshot):
    r,s,_ = snapshot
    for key in ('coefficient','window','mismatch','absent','force revision'):
        altered = deepcopy(r)
        g = altered['force_balance']['runs'][0]
        if key=='coefficient': g['energy_total_N_s_m']['range'][0]*=.5
        if key=='window': g['stop']+=1
        if key=='mismatch': altered['force_balance']['revision']='wrong'
        if key=='absent': altered['force_balance']['runs']=[]
        if key=='force revision': altered['force_balance']['runs'][0]['linear_run']=-1
        d = sensitivity.compare(altered,s,altered['source'])
        assert 'timing' not in d['models'] and d['fluid']['status']=='conditional'
    for key in ('reference','motion','unit','temperature','origin'):
        altered = deepcopy(r)
        f = altered['fluid_consistency']
        if key=='reference': del f['fluid']['reference_C']
        if key=='motion': f['motion']['stop']-=1
        if key=='unit': f['fluid']['dynamic_cP']*=1000
        if key=='temperature': f['fluid']['reference_C']=None
        if key=='origin': f['fluid']['basis']='empirical sample estimate'
        d = sensitivity.compare(altered,s,altered['source'])
        assert d['fluid']['status']=='withheld' and 'reynolds' not in d['fluid']
        assert d['models']==r['physical_uncertainty']['models']


def test_refined_review_provenance_and_withheld_zip(standard,sid,monkeypatch):
    r,s,path = standard
    name = r['source']['name']
    before = storage.get_trial(name)
    original = review._encoded(r)
    view = review.preview(standard)
    assert view['physical_uncertainty']==r['physical_uncertainty']
    result = review.refine(standard,r['review_id'])
    refined = result[0]
    assert review._encoded(r)==original and refined['quick_id']==r['review_id']
    assert refined['physical_uncertainty']['models']['provisional'] is False
    assert refined['physical_uncertainty']['models']['isolated']['status']=='conflict'
    assert refined['recovery']==r['recovery']
    with ZipFile(io.BytesIO(review.bundle(result,refined['review_id']))) as z:
        m = json.loads(z.read('manifest.json'))
        assert z.read('raw.csv')==path.read_bytes()
        assert m['source']['temperature_u_C']==.1
        assert m['physical_uncertainty']==refined['physical_uncertainty']
    with monkeypatch.context() as patch:
        patch.setattr(sensitivity,'VERSION','different')
        changed = review.buffered(name)
        assert changed[0]['review_id']!=r['review_id']
        other = review.refine(standard,r['review_id'])[0]
        assert other['review_id']!=refined['review_id']
        for key in ('recovery','selection','force_balance','fluid_consistency'):
            assert review._encoded(other[key])==review._encoded(refined[key])
    points(sid,'validation',[-10])
    changed = review.buffered(name)
    with pytest.raises(ValueError,match='changed'):
        review.bundle(changed,r['review_id'])
    with ZipFile(io.BytesIO(review.bundle(changed,changed[0]['review_id']))) as z:
        denied = json.loads(z.read('manifest.json'))['physical_uncertainty']
        assert denied['status']=='withheld' and denied['reason'] and 'inputs' not in denied
        assert z.read('raw.csv')==path.read_bytes()
    assert storage.get_trial(name)==before
