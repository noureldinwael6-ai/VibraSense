"""Conditional linear spring checks using artificial signed motion and disposable profiles."""
import csv
import io
import json
from itertools import product
from zipfile import ZipFile

import numpy as np
import pytest

from app import confinement, physics, preprocessing_review as review, spring_tension as spring, storage
from test_m8_confinement import fixture
from test_m8_fluid_consistency import save_standard
from test_m8_ruler import points, revision, sid


def calibration(k=10.,ku=1.):
    rig=dict(spring='test', k_Nm=k, k_u_Nm=ku, loads=[], fits={})
    for direction,slope in [('loading',k-ku),('unloading',k+ku)]:
        rig['fits'][direction]=dict(k=slope,se=0.,r2=1.,intercept_N=0.)
        rig['loads'].extend(dict(direction=direction,extension_mm=str(x),mass_g=x*slope/9.80665)
                            for x in (0.,30.,60.))
    return rig


def inputs(k=10.,ku=1.,force=.2,df=.01,hold=14.,minimum=-10.):
    r,s,src=fixture()
    z=s['displacement_mm']
    z[:50]=.25+hold
    z[100]=.25+minimum
    r['confinement']=confinement.compare(r,s,src)
    sample=dict(setup='fixture',revision='ruler',trial='run')
    src.update(name='run',density_input=sample,session_complete=True,
               oscillator_setup=dict(setup='fixture',k_Nm=k,k_u_Nm=ku),
               spring_calibration=spring.calibration(calibration(k,ku),'fixture'))
    r['buoyancy']=dict(status='conditional',sample=sample,
                       static=dict(downward_load_N=dict(value=force,range=[force-df,force+df])))
    return r,s,src


def test_si_and_signed_minimum_maximum():
    r,s,src=inputs()
    m=spring.compare(r,s,src)
    assert m['status']=='conditional' and m['static_in_span'] and not m['qualified']
    assert m['static_extension_mm']['value']==pytest.approx(20)
    assert m['static_extension_mm']['range']==pytest.approx([190/11,210/9])
    assert m['equilibrium_mm']==.25 and m['observed']['outside_span_rows']==0
    assert m['post_release']['start']==50 and m['post_release']['stop']==1200
    for segment,side,row,x in [('observed','minimum',100,-10),('observed','maximum',0,14),
                               ('post_release','minimum',100,-10),('post_release','maximum',60,11)]:
        p=m[segment][side]
        assert p['row']==row and p['displacement_mm']==x
        assert p['extension_mm']['value']==pytest.approx(20+x)
        assert p['demand_N']['value']==pytest.approx(.2+.01*x)
        corners=list(product([.19,.21],[9.,11.],[x-.25,x+.25]))
        ext=[1000*f/k+v for f,k,v in corners]
        force=[f+k*v/1000 for f,k,v in corners]
        assert p['extension_mm']['range']==pytest.approx([min(ext),max(ext)])
        assert p['demand_N']['range']==pytest.approx([min(force),max(force)])
    rows=spring.columns(m,s)
    assert rows['spring_extension_mm'][200]==pytest.approx(20)
    assert rows['spring_demand_N'][200]==pytest.approx(.2)
    assert rows['spring_demand_low_N'][200]==pytest.approx(.19-.25*11/1000)
    assert rows['spring_demand_high_N'][200]==pytest.approx(.21+.25*11/1000)


@pytest.mark.parametrize('force,status',[(.103,'conditional'),(.1025,'ambiguous'),(.1,'ambiguous'),
                                         (.0975,'conflict'),(.09,'conflict')])
def test_upper_travel_and_exact_slack_endpoint(force,status):
    r,s,src=inputs(ku=0.,force=force,df=0.)
    m=spring.compare(r,s,src)
    assert m['status']==m['post_release']['status']==status
    assert m['observed']['ambiguous_rows']==int(status=='ambiguous')
    assert m['observed']['conflict_rows']==int(status=='conflict')
    if force in (.1025,.0975):
        minimum=m['observed']['minimum']
        assert 0. in minimum['demand_N']['range'] and 0. in minimum['extension_mm']['range']
    if force==.09:
        assert m['observed']['minimum']['demand_N']['value']==pytest.approx(-.01)


def test_negative_hold_is_separate_from_free_motion_and_added_inertia():
    r,s,src=inputs(ku=.1,force=.12,df=.001,hold=-14.)
    m=spring.compare(r,s,src)
    assert m['status']=='conflict' and m['observed']['conflict_rows']==50
    assert m['observed']['minimum']['row']==0 and m['post_release']['minimum']['row']==100
    assert m['post_release']['status']=='conditional' and m['post_release']['conflict_rows']==0
    r['buoyancy']['added']=dict(effective_kg=dict(value=1e5))
    assert spring.compare(r,s,src)==m


def test_fit_support_intersection_and_slope_uncertainty():
    r,s,src=inputs(ku=0.)
    rig=calibration(ku=0.)
    rig['fits']['unloading'].update(se=.25,intercept_N=.03)
    rig['k_u_Nm']=.25
    rig['loads'][-1]['extension_mm']=32.
    src['spring_calibration']=spring.calibration(rig,'fixture')
    src['oscillator_setup']['k_u_Nm']=.25
    m=spring.compare(r,s,src)
    assert m['calibration']['common_mm']==[0,32]
    assert m['stiffness_N_m']['range']==[9.75,10.25]
    assert m['static_in_span'] and m['observed']['outside_span_rows']>0
    assert 'beyond' in m['reason']
    assert m['static_extension_mm']['value']==pytest.approx(20)


@pytest.mark.parametrize('fault',['short','one_branch','fit','slope','uncertainty','intercept','unresolved'])
def test_invalid_stiffness_record(fault):
    rig=calibration()
    if fault=='short':rig['loads'].pop()
    if fault=='one_branch':del rig['fits']['unloading']
    if fault=='fit':rig['fits']['loading']['r2']=.8
    if fault=='slope':rig['k_Nm']*=2.
    if fault=='uncertainty':rig['k_u_Nm']=0.
    if fault=='intercept':rig['fits']['unloading']['intercept_N']=float('inf')
    if fault=='unresolved':rig['loads'][0]['extension_mm']=None
    assert spring.calibration(rig,'test') is None


@pytest.mark.parametrize('fault',['unknown','setup','calibration','different_trial','ruler','release','zero',
                                  'stiffness','invalid','uncertainty','range','missing','disjoint',
                                  'static','load','balance','immersion','repair','break','clock'])
def test_reject_incompatible_or_incomplete_inputs(fault):
    r,s,src=inputs()
    osc=src['oscillator_setup']
    if fault=='unknown':src['spring_calibration']=None
    if fault=='setup':osc['setup']='other'
    if fault=='calibration':src['spring_calibration']['setup']='other'
    if fault=='different_trial':src['name']='old'
    if fault=='ruler':r['ruler']['revision']='different'
    if fault=='release':r['release_row']=None
    if fault=='zero':r['ruler']['reference_errors_mm']['eq']=2.
    if fault=='stiffness':osc['k_Nm']=0
    if fault=='invalid':osc['k_Nm']=float('nan')
    if fault=='uncertainty':osc['k_u_Nm']=-.1
    if fault=='range':osc['k_u_Nm']=10.
    if fault=='missing':del osc['k_u_Nm']
    if fault=='disjoint':src['spring_calibration']['common_mm']=[30.,20.]
    if fault=='static':r['buoyancy']['status']='ambiguous'
    if fault=='load':r['buoyancy']['static']['downward_load_N']['range'][0]=0
    if fault=='balance':r['buoyancy']['status']='conflict'
    if fault=='immersion':r['confinement']['status']='ambiguous'
    if fault in ('repair','break','clock'):
        if fault=='repair':s['reconstructed'][120]=True
        if fault=='break':s['segment'][125:]=1
        if fault=='clock':s['tick_us'][55]=s['tick_us'][54]
        r['confinement']=confinement.compare(r,s,src)
    m=spring.compare(r,s,src)
    assert m['status']=='withheld' and m['reason'] and spring.columns(m,s)=={}
    json.dumps(m,allow_nan=False)


def test_review_simulation_and_export_identity(sid,revision,monkeypatch):
    name=save_standard(sid,revision,register=False)
    before=storage.get_trial(name)
    result=review.buffered(name)
    r,s,path=result
    m=r['spring_tension']
    assert m['status']=='conditional' and not m['static_in_span']
    assert m['calibration']['common_mm']==[5.,20.] and m['setup']==sid and m['revision']==revision['id']
    assert m['static_load_N']==r['buoyancy']['static']['downward_load_N']
    sim=physics.simulate(dict(seconds=1,radius_mm=10,mass_kg=.025,density=998,k=7))['parameters']
    assert m['static_extension_mm']['value']==pytest.approx(sim['equilibrium_spring_extension_mm'])
    assert m['observed']['minimum']['row']==116 and m['post_release']['maximum']['row']==83
    assert m['observed']['maximum']['row']==0
    refined=review.refine(result,r['review_id'])
    assert review.preview(result)['spring_tension']==review.preview(refined)['spring_tension']==m
    with ZipFile(io.BytesIO(review.bundle(refined,refined[0]['review_id']))) as z:
        manifest=json.loads(z.read('manifest.json'))
        assert manifest['spring_tension']==m and z.read('raw.csv')==path.read_bytes()
        data=list(csv.DictReader(io.StringIO(z.read('processed.csv').decode())))
        assert len(data)==len(s['tick_us'])
        x=s['displacement_mm']-m['equilibrium_mm']
        np.testing.assert_allclose([float(row['spring_extension_mm']) for row in data],x+m['static_extension_mm']['value'])
        np.testing.assert_allclose([float(row['spring_demand_N']) for row in data],m['static_load_N']['value']+.007*x)
        for key in ('minimum','maximum'):
            p=m['observed'][key]
            row=data[p['row']]
            assert [float(row['spring_demand_'+edge+'_N']) for edge in ('low','high')]==p['demand_N']['range']
    print('Synthetic release, static extension (mm), signed travel and demand',m['static_extension_mm'],m['observed'])
    with monkeypatch.context() as patch:
        patch.setattr(spring,'VERSION','different')
        with pytest.raises(ValueError,match='changed'):review.bundle(review.buffered(name),r['review_id'])
    points(sid,'validation',[-10])
    stale=review.buffered(name)
    assert stale[0]['spring_tension']['status']=='withheld'
    with ZipFile(io.BytesIO(review.bundle(stale,stale[0]['review_id']))) as z:
        assert b'spring_demand_N' not in z.read('processed.csv')
    assert storage.get_trial(name)==before
