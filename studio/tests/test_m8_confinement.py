"""Synthetic positive-down motion, measured-setup fixtures and offline review only."""
import io
import json
from zipfile import ZipFile

import numpy as np
import pytest

from app import confinement, geometry, preprocessing_review as review, sphere_drag, storage, twin
from test_m8_fluid_consistency import save_standard, register_standard
from test_m8_ruler import points, revision, sid
from test_m8_sphere_drag import inputs


def fixture(d=20., v=100., depth=65., fill=120., u=.1, offset=0., mount='bottom'):
    rig=dict(setup='fixture',sphere_diameter_mm=d,vessel_mm=v,immersion_mm=depth,fill_mm=fill,length_u_mm=u,
             radius_m=d/2000,vessel_radius_m=v/2000,fill_m=fill/1000,
             clearance_mm=40.,wet_magnet_radius_mm=2.,rod_diameter_mm=2.)
    pose=geometry.placement(dict(sensor_mount=mount,sensor_mm=offset),rig,illustrative=True)
    rig.update(pose)
    src=dict(kind='buffered',origin='physical',accepted=True,input_hashes_match=True,sphere_setup=rig)
    ruler=dict(revision='ruler',setup='fixture',coordinate='mm from equilibrium, positive down',
               inverse_reliable=True,reference_errors_mm=dict(eq=.25),uncertainty_mm=.125)
    results=dict(recording=dict(status='complete'),displacement=dict(value=24.,revision='ruler'))
    n=1200
    stage=np.full(n,'post_release',dtype='<U16')
    stage[:50]='hold'
    z=np.full(n,.25)
    z[:50]+=14
    z[60]+=11
    z[100]-=10
    s=dict(tick_us=np.arange(n)*10000,stage=stage,displacement_mm=z,segment=np.zeros(n),
           retained=np.ones(n,bool),reliable=np.ones(n,bool),observed=np.ones(n,bool),
           reconstructed=np.zeros(n,bool),spike_axes=['']*n)
    flow,linear=inputs(d=d,dd=u,mu=10000.,dm=100.,omega=.1)
    flow['motion']['ruler_u_mm']=ruler['uncertainty_mm']
    r=dict(ruler=ruler,recovery=dict(results=results),rows=n,timing_breaks=0,release_row=50,
           references=dict(equilibrium=[0,0,0]),fluid_consistency=flow,sphere_drag=sphere_drag.compare(flow,linear))
    return r,s,src


@pytest.mark.parametrize('mount,offset',[('bottom',0.),('bottom',8.),('side',62.)])
def test_signed_minima_and_independent_sensitivity(mount,offset):
    r,s,src=fixture(mount=mount,offset=offset)
    original=json.dumps(r['sphere_drag'],sort_keys=True)
    c=confinement.compare(r,s,src)
    assert c['status']=='conditional' and not c['qualified']
    assert c['ratio']==.2 and c['ratio_range']==pytest.approx([19.9/100.1,20.1/99.9])
    assert c['m2_ratio_screen']=='outside'
    assert c['wall']['min_mm']==40 and c['wall']['range_mm']==pytest.approx([39.9,40.1])
    all_rows,post=c['observed'],c['post_release']
    assert all_rows['bottom']['row']==0 and all_rows['bottom']['min_mm']==31
    assert all_rows['bottom']['range_mm']==pytest.approx([30.5,31.5])
    assert post['bottom']['row']==60 and post['bottom']['min_mm']==34
    assert post['surface']==all_rows['surface']
    assert post['surface']['row']==100 and post['surface']['min_mm']==45
    assert post['surface']['range_mm']==pytest.approx([44.6,45.4])
    assert c['travel_margin_range_mm']==pytest.approx([25.55,26.05])
    assert c['end_correction'] is None and c['applied_correction'] is None
    assert json.dumps(r['sphere_drag'],sort_keys=True)==original


def test_terminal_rest_candidate_preserves_samples_and_equilibrium():
    r,s,src=fixture()
    s['stage'][-50:]='rest_candidate'
    s['displacement_mm'][-1]=15.25
    c=confinement.compare(r,s,src)
    assert c['post_release']['bottom']['row']==1199 and c['observed']['bottom']['min_mm']==30
    assert c['equilibrium_mm']==.25
    s['stage'][75]='rest_candidate'
    assert confinement.compare(r,s,src)['status']=='withheld'


def test_tube_reference_matches_twin_at_both_endpoints():
    c=confinement.compare(*fixture())
    b=c['tube']
    assert b['status']=='conditional' and 1<b['factor_range'][0]<b['factor']<b['factor_range'][1]
    for shift,factor in zip((0.,-.1,.1),[b['factor'],*b['factor_range']]):
        config=twin.config(dict(radius_mm=(20+shift)/2,vessel_mm=100-shift,wall=0))
        p,_=twin.params(config,10000.,'stokes')
        # At wall=0 the twin cancels the kernel's full sidewall factor.
        assert factor*p[-1]==pytest.approx(1.)
    print('Synthetic centered tube ratio and conditional factor',c['ratio_range'],b)


@pytest.mark.parametrize('diameter,expected',[(47.75,'conditional'),(47.76,'withheld'),(49.,'withheld')])
def test_twin_domain_uses_worst_case_without_clipping(diameter,expected):
    c=confinement.compare(*fixture(d=diameter,v=100.25,u=.25))
    assert c['status']=='conditional' and c['tube']['status']==expected
    if expected=='conditional':assert c['ratio_range'][1]==.48
    else:assert c['ratio_range'][1]>.48 and 'factor' not in c['tube']


@pytest.mark.parametrize('d,screen',[(19.5,'below'),(19.75,'ambiguous'),(21.,'outside')])
def test_m2_ratio_gate_is_strict_and_separate(d,screen):
    c=confinement.compare(*fixture(d=d,v=1000.25,u=.25))
    assert c['m2_ratio_screen']==screen and not c['qualified']


@pytest.mark.parametrize('key,depth,fill,status',[
    ('bottom',65.,89.5,'ambiguous'),('bottom',65.,88.,'conflict'),
    ('surface',20.3,120.,'ambiguous'),('surface',19.,120.,'conflict')])
def test_signed_gap_reaches_boundary(key,depth,fill,status):
    c=confinement.compare(*fixture(depth=depth,fill=fill))
    assert c['status']==status and c['observed'][key]['status']==status
    assert c['tube']['status']=='withheld' and c['end_correction'] is None


def test_assembly_travel_limit_can_bind_before_sphere():
    r,s,src=fixture()
    s['displacement_mm'][63]=.25+39.55
    c=confinement.compare(r,s,src)
    assert c['observed']['bottom']['range_mm'][0]>0
    assert c['travel_margin_range_mm'][0]==pytest.approx(0.)
    assert c['status']=='ambiguous' and 'factor' not in c['tube']


@pytest.mark.parametrize('fault',['missing','high_re','unsteady','unresolved','other_ruler','other_setup',
                                  'wrong_release','diameter','uncertainty','range'])
def test_geometry_survives_unsupported_hydrodynamics(fault):
    r,s,src=fixture()
    flow,drag=r['fluid_consistency'],r['sphere_drag']
    if fault=='missing':r.pop('fluid_consistency')
    if fault=='high_re':drag.update(status='withheld',benchmark=None)
    if fault=='unsteady':drag['unsteady']['status']='outside'
    if fault=='unresolved':drag['stokes_screen']='ambiguous'
    if fault=='other_ruler':drag['source']['ruler_revision']='old'
    if fault=='other_setup':flow['fluid']['setup']='foreign'
    if fault=='wrong_release':drag['source']['start']+=1
    if fault=='diameter':flow['motion']['diameter_mm']=15.
    if fault=='uncertainty':flow['motion']['ruler_u_mm']*=2
    if fault=='range':drag['reynolds_range']=[0.,1.]
    c=confinement.compare(r,s,src)
    assert c['status']=='conditional' and c['wall']['min_mm']==40
    assert c['tube']['status']=='withheld' and 'factor' not in c['tube']
    assert c['applied_correction'] is None


@pytest.mark.parametrize('fault',['demo','rejected','incomplete','hash','setup','revision','unit','axis',
                                  'missing','zero','ruler_u','length_u','equilibrium','release','clock','gap',
                                  'discontinuity','repair','spike','unreliable','stage','missing_z','nan'])
def test_gates_block_unsupported_clearances(fault):
    r,s,src=fixture()
    rig=src['sphere_setup']
    if fault=='demo':src['origin']='demo'
    if fault=='rejected':src['accepted']=False
    if fault=='incomplete':r['recovery']['results']['recording']['status']='incomplete'
    if fault=='hash':src['input_hashes_match']=None
    if fault=='setup':rig['setup']='other'
    if fault=='revision':r['ruler']['revision']='stale'
    if fault=='unit':rig['fill_m']*=1000
    if fault=='axis':r['ruler']['coordinate']='positive up'
    if fault=='missing':del rig['vessel_mm']
    if fault=='zero':rig['immersion_mm']=0.
    if fault=='ruler_u':r['ruler']['uncertainty_mm']=None
    if fault=='length_u':rig['length_u_mm']=float('inf')
    if fault=='equilibrium':r['references']['equilibrium']=None
    if fault=='release':r['release_row']=None
    if fault=='clock':s['tick_us'][10]=s['tick_us'][9]
    if fault=='gap':s['observed'][40]=False
    if fault=='discontinuity':s['segment'][30:]=1
    if fault=='repair':s['reconstructed'][200]=True
    if fault=='spike':s['spike_axes'][61]='Z'
    if fault=='unreliable':s['reliable'][60]=False
    if fault=='stage':s['stage'][90]='hold'
    if fault=='missing_z':s.pop('displacement_mm')
    if fault=='nan':s['displacement_mm'][100]=float('nan')
    c=confinement.compare(r,s,src)
    assert c['status']=='withheld' and c['reason'] and 'observed' not in c
    json.dumps(c,allow_nan=False)


def test_verified_profile_preview_manifest_and_invalidation(sid,revision,monkeypatch):
    name=save_standard(sid,revision,register=False)
    before=storage.get_trial(name)
    first=review.buffered(name)
    early=first[0]['confinement']
    assert early['status']=='conditional' and early['tube']['status']=='withheld',early.get('reason')
    assert first[0]['fluid_consistency']['reynolds'] is None
    assert register_standard(sid,storage.get_experiment(before['experiment_id']))['eligible']==1
    result=review.buffered(name)
    r,s,path=result
    assert (s['stage'][-50:]=='rest_candidate').all()
    c=r['confinement']
    assert c['observed']==early['observed'] and c['setup']==r['source']['sphere_setup']
    assert c['setup']['setup']==sid and c['revision']==revision['id']
    assert c['tube']['status']=='withheld' and r['sphere_drag']['stokes_screen']=='outside'
    assert r['sphere_drag']['benchmark']['finite_N']>0
    delta=s['displacement_mm']-c['equilibrium_mm']
    for group,start in [('observed',0),('post_release',83)]:
        g=c[group]
        assert g['start']==start and g['stop']==len(delta)
        assert g['surface']['min_mm']==pytest.approx(55+delta[start:].min())
        assert g['bottom']['min_mm']==pytest.approx(45-delta[start:].max())
    refined=review.refine(result,r['review_id'])
    assert review.preview(result)['confinement']==review.preview(refined)['confinement']==c
    with ZipFile(io.BytesIO(review.bundle(refined,refined[0]['review_id']))) as z:
        manifest=json.loads(z.read('manifest.json'))
        assert manifest['confinement']==c and manifest['sphere_drag']==r['sphere_drag']
        assert z.read('raw.csv')==path.read_bytes()
    print('Synthetic signed ruler, wall and end clearances',c['wall'],c['observed'],c['post_release'])
    with monkeypatch.context() as patch:
        patch.setattr(confinement,'VERSION','changed')
        with pytest.raises(ValueError,match='changed'):review.bundle(review.buffered(name),r['review_id'])
    points(sid,'validation',[-10])
    assert review.buffered(name)[0]['confinement']['status']=='withheld'
    assert storage.get_trial(name)==before
