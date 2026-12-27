"""SI force signs, sensitivity and provenance on synthetic inputs. No device."""
import io
import json
import math
from itertools import product
from zipfile import ZipFile

import pytest

from app import buoyancy, confinement, physics, preprocessing_review as review, storage, twin
from test_m8_confinement import fixture
from test_m8_fluid_consistency import register_standard, save_standard
from test_m8_ruler import points, revision, sid


def inputs(mass_g=25., mass_u=.1, rho=1000., density_u=2., **geometry):
    r,s,source=fixture(**geometry)
    r['confinement']=confinement.compare(r,s,source)
    r['fluid_consistency']=dict(status='withheld')
    r['linear_damping']=dict(status='withheld')
    source.update(session_complete=True,name='run',experiment_id='experiment',
                  oscillator_setup=dict(setup='fixture',mass_g=mass_g,mass_u_g=mass_u,mass_kg=mass_g/1000),
                  density_input=dict(setup='fixture',revision='ruler',experiment='experiment',trial='run',
                                     kind='unknown',density_source='independent entry',density_unit='kg/m³',
                                     temperature_C=25.,temperature_pair_C=[25.,25.],
                                     density_kg_m3=rho,density_u_kg_m3=density_u))
    return r,source


def test_si_balance_and_model_agreement_without_viscosity():
    r,source=inputs()
    b=buoyancy.compare(r,source)
    s,a=b['static'],b['added']
    assert b['status']=='conditional' and not b['qualified'] and b['timing']['status']=='unresolved'
    assert s['moving_kg']['value']==.025
    assert s['sphere_m3']['value']==pytest.approx(4.18879020478639e-6)
    assert s['displaced_kg']['value']==pytest.approx(.00418879020478639)
    assert s['weight_N']['value']==pytest.approx(.025*9.80665)
    assert s['buoyancy_N']['value']==pytest.approx(-.00418879020478639*9.80665)
    assert a['added_kg']['value']==pytest.approx(.002094395102393195)
    assert a['effective_kg']['value']==pytest.approx(.027094395102393195)
    sim=physics.simulate(dict(seconds=1,radius_mm=10,mass_kg=.025,density=1000))['parameters']
    assert -s['buoyancy_N']['value']==pytest.approx(sim['buoyancy_force_N'])
    assert s['downward_load_N']['value']==pytest.approx(sim['equilibrium_spring_extension_mm']*sim['k_N_m']/1000)
    assert a['effective_kg']['value']==pytest.approx(sim['effective_mass_kg'])
    assert 'fluid' not in r['fluid_consistency']


def test_all_input_corners_and_twin_scale_sweep():
    b=buoyancy.compare(*inputs(mass_g=35,mass_u=.5,rho=900,density_u=25,d=24,u=.25))
    static,added=b['static'],b['added']
    corners=[]
    for m,rho,d in product([.0345,.0355],[875,925],[.02375,.02425]):
        md=rho*math.pi*d**3/6
        corners.append((md,-9.80665*md,9.80665*(m-md),.5*md,m+.5*md))
    for q,vs in zip((static['displaced_kg'],static['buoyancy_N'],static['downward_load_N'],
                     added['added_kg'],added['effective_kg']),zip(*corners)):
        assert q['range']==pytest.approx([min(vs),max(vs)])
        assert q['range'][0]<q['value']<q['range'][1]
    assert added['effective_sweep_kg']==pytest.approx([.0345,.0355+max(row[0] for row in corners)])
    assert added['scale_sweep']==[0.,2.]


@pytest.mark.parametrize('grams,expected',[(4.8,'conditional'),(4.3,'ambiguous'),(4.1,'ambiguous'),(3.9,'conflict')])
def test_balance_can_fail_even_at_positive_central_load(grams,expected):
    b=buoyancy.compare(*inputs(mass_g=grams))
    assert b['status']==expected
    lo,hi=b['static']['downward_load_N']['range']
    if expected=='conditional':assert lo>0 and b['added']
    else:
        assert b['added'] is None and lo<=0
        if expected=='ambiguous':assert hi>0
        else:
            assert hi<=0
            with pytest.raises(ValueError,match='tension'):
                twin.config(dict(radius_mm=10,mass_g=grams,rho=1000))


@pytest.mark.parametrize('sign,status',[(1,'ambiguous'),(-1,'conflict')])
def test_exact_zero_endpoint_cannot_establish_positive_tension(sign,status):
    displaced_g=(1000+sign*2)*math.pi/6*((20+sign*.1)/1000)**3*1000
    b=buoyancy.compare(*inputs(mass_g=displaced_g+sign*.1))
    assert b['status']==status and b['added'] is None
    assert 0. in b['static']['downward_load_N']['range']


def test_ratio_exceeds_twin_limit_only_at_upper_endpoint():
    r,source=inputs(v=41.9)
    assert r['confinement']['ratio']<.48<r['confinement']['ratio_range'][1]
    b=buoyancy.compare(r,source)
    assert b['status']=='conditional' and b['static']['buoyancy_N']['value']<0
    assert b['added'] is None and 'domain' in b['added_reason']


@pytest.mark.parametrize('fault',['demo','hash','rejected','incomplete','immersion','clearance','release','air',
                                  'setup','trial','revision','identity','diameter','mass','mass_u','grams','kg',
                                  'density','independent','units','density_u','missing','contradiction'])
def test_missing_or_incompatible_evidence_does_not_supply_a_model(fault):
    r,source=inputs()
    sample=source['density_input']
    mass=source['oscillator_setup']
    if fault=='demo':source['origin']='demo'
    if fault=='hash':source['input_hashes_match']=False
    if fault=='rejected':source['accepted']=False
    if fault=='incomplete':source['session_complete']=False
    if fault=='immersion':r['confinement']['observed']['surface']['range_mm'][0]=0.
    if fault=='clearance':r['confinement']['status']='ambiguous'
    if fault=='release':r['release_row']+=1
    if fault=='air':sample['kind']='air'
    if fault=='setup':mass['setup']='other'
    if fault=='trial':sample['trial']='other'
    if fault=='revision':sample['revision']='different'
    if fault=='identity':sample['experiment']='other'
    if fault=='diameter':source['sphere_setup']['radius_m']=.02
    if fault=='mass':mass['mass_g']=float('inf')
    if fault=='mass_u':mass['mass_u_g']=25.
    if fault=='grams':del mass['mass_g']
    if fault=='kg':mass['mass_kg']=25.
    if fault=='density':sample['density_kg_m3']=float('nan')
    if fault=='independent':sample['density_source']='model'
    if fault=='units':sample['density_unit']='g/mL'
    if fault=='density_u':sample['density_u_kg_m3']=None
    if fault=='missing':del source['density_input']
    if fault=='contradiction':r['fluid_consistency']['fluid']=dict(sample,density_kg_m3=1050.)
    b=buoyancy.compare(r,source)
    assert b['status']=='withheld' and b['added'] is None and 'static' not in b and b['reason']
    json.dumps(b,allow_nan=False)


@pytest.mark.parametrize('case',['overlap','disjoint','conflict','revision','multiple','interval','missing'])
def test_keep_timing_and_reference_separate(case):
    r,source=inputs()
    center=.027 if case=='overlap' else .05
    fit=dict(status='conditional',implied_mass_kg=center,mass_range_kg=[center-.001,center+.001])
    run=dict(status='conditional',coefficient=fit,start=100,stop=950)
    linear=dict(status='conditional',revision='ruler',setup=source['oscillator_setup'],release_row=50,runs=[run])
    if case=='multiple':linear['runs'].append(dict(run))
    if case=='conflict':linear['status']='conflict'
    if case=='revision':linear['revision']='stale'
    if case=='interval':run['start']=10
    if case=='missing':del run['coefficient']
    before=json.dumps(linear)
    b=buoyancy.compare(dict(r,linear_damping=linear),source)
    assert b['added']['effective_kg']['value']==pytest.approx(.027094395102393195)
    assert b['timing']['status']==(case if case in ('overlap','disjoint') else 'unresolved')
    assert json.dumps(linear)==before


def test_signed_release_review_export_and_invalidation(sid,revision,monkeypatch):
    name=save_standard(sid,revision,register=False)
    before=storage.get_trial(name)
    result=review.buffered(name)
    r,s,path=result
    b=r['buoyancy']
    assert b['status']=='conditional' and b['sample']['trial']==name
    assert b['sample']['setup']==sid and b['sample']['revision']==revision['id']
    assert b['sample']['temperature_pair_C']==[25.,25.]
    assert b['sample']['density_kg_m3']==998 and 'fluid' not in r['fluid_consistency']
    assert b['static']['displaced_kg']['value']==pytest.approx(998*4*math.pi*.01**3/3)
    assert b['timing']['status']=='disjoint'
    assert b['timing']['implied_kg']['value']==r['linear_damping']['runs'][0]['coefficient']['implied_mass_kg']
    refined=review.refine(result,r['review_id'])
    assert review.preview(refined)['buoyancy']==review.preview(result)['buoyancy']==b
    with ZipFile(io.BytesIO(review.bundle(refined,refined[0]['review_id']))) as z:
        manifest=json.loads(z.read('manifest.json'))
        assert manifest['buoyancy']==b and manifest['confinement']==r['confinement']
        assert z.read('raw.csv')==path.read_bytes()
    print('Synthetic balance, signed forces, sphere reference, timing check',b['static'],b['added'],b['timing'])
    exp=storage.get_experiment(before['experiment_id'])
    for key,value in [('density_uncertainty',None),('density_unit','kg/L'),('density_source','assumed')]:
        with monkeypatch.context() as patch:
            patch.setattr(storage,'get_experiment',lambda _:dict(exp,metadata=dict(exp['metadata'],**{key:value})))
            missing=review.buffered(name)
            assert missing[0]['buoyancy']['status']=='withheld'
            assert missing[0]['confinement']==r['confinement']
            with pytest.raises(ValueError,match='changed'):review.bundle(missing,r['review_id'])
    assert register_standard(sid,exp)['eligible']==1
    registered=review.buffered(name)[0]
    assert registered['fluid_consistency']['status']=='conditional' and registered['buoyancy']==b
    with monkeypatch.context() as patch:
        patch.setattr(buoyancy,'VERSION','different')
        with pytest.raises(ValueError,match='changed'):review.bundle(review.buffered(name),registered['review_id'])
    points(sid,'validation',[-10])
    assert review.buffered(name)[0]['buoyancy']['status']=='withheld'
    assert storage.get_trial(name)==before
