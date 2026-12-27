"""Offline steady-sphere comparisons. Control inputs and synthetic signed motion only."""
import io
import json
import math
from itertools import product
from zipfile import ZipFile

import pytest

from app import fluid_consistency, preprocessing_review as review, sphere_drag as drag, storage
from test_m8_fluid_consistency import save_standard
from test_m8_ruler import revision, sid


def inputs(d=2., dd=.02, rho=1000., dr=10., mu=1000., dm=10., u=.01, du=.001, omega=2.5):
    f=dict(basis='independent reference',setup='fixture',density_kg_m3=rho,density_u_kg_m3=dr,
           dynamic_cP=mu,dynamic_u_cP=dm)
    m=dict(start=50,stop=1200,ruler_revision='ruler',diameter_mm=d,diameter_u_mm=dd,
           speed_m_s=u,speed_range_m_s=[u-du,u+du])
    def re(s):
        return fluid_consistency.reynolds(speed_m_s=u+s*du,diameter_mm=d+s*dd,
                                           density_kg_m3=rho+s*dr,dynamic_cP=mu-s*dm)
    flow=dict(version=fluid_consistency.VERSION,fluid=f,motion=m,status='conditional',
              reynolds=re(0),reynolds_range=[re(-1),re(1)])
    half=math.pi/omega
    g=dict(status='conditional',half_period_s=half,half_period_range_s=[.98*half,1.02*half],
           damped_rad_s=omega,start=110,stop=950)
    linear=dict(status='conditional',revision='ruler',setup=dict(setup='fixture'),release_row=50,runs=[g])
    return flow,linear


def test_resolved_low_re_and_local_unsteadiness():
    r=drag.compare(*inputs())
    assert r['status']=='conditional' and r['stokes_screen']=='below'
    assert r['cycle_law'] is None and not r['qualified']
    assert r['reynolds']==pytest.approx(.02)
    assert r['benchmark']['stokes_reference_N']==pytest.approx(3*math.pi*.002*.01)
    t=r['unsteady']
    assert t['alpha']==pytest.approx(.05) and t['omega_rad_s']==pytest.approx(2.5)
    assert t['alpha_range']==pytest.approx([.00099*math.sqrt(2.5/1.02*990/1.01),
                                            .00101*math.sqrt(2.5/.98*1010/.99)])


def test_finite_re_and_joint_force_extrema():
    flow,linear=inputs(d=20,dd=1,mu=10,dm=2,u=.1,du=.015,dr=30,omega=10)
    r=drag.compare(flow,linear)
    assert r['status']=='conditional' and r['stokes_screen']=='outside'
    assert r['reynolds']==pytest.approx(200) and r['unsteady']['alpha']==pytest.approx(10)
    b=r['benchmark']
    assert b['factor']==pytest.approx(1+.15*200**.687)
    assert b['finite_N']==pytest.approx(3*math.pi*.01*.02*.1*b['factor'])
    corners=[]
    for u,d,rho,mu in product([.085,.115],[.019,.021],[970,1030],[.008,.012]):
        re=rho*u*d/mu
        factor=1+.15*re**.687
        # Independent force expression using drag coefficient and projected area.
        stokes=.5*rho*u**2*math.pi*(d/2)**2*24/re
        corners.append((re,factor,stokes,stokes*factor))
    for values,actual in zip(zip(*corners),[r['reynolds_range'],b['factor_range'],
                                              b['stokes_reference_range_N'],b['finite_range_N']]):
        assert actual==pytest.approx([min(values),max(values)])
    assert b['finite_range_N'][0] > b['factor_range'][0]*b['stokes_reference_range_N'][0]


@pytest.mark.parametrize('omega,expected',[(2.5,'below'),(10.,'ambiguous'),(40.,'outside')])
def test_low_re_alone_does_not_select_stokes(omega,expected):
    r=drag.compare(*inputs(omega=omega))
    assert r['low_re_screen']=='below' and r['unsteady']['status']==r['stokes_screen']==expected
    assert r['cycle_law'] is None


@pytest.mark.parametrize('upper,screen,status',[(.099,'below','conditional'),(.1,'ambiguous','conditional'),
                                                (1000.,'outside','conditional'),(1001.,'outside','ambiguous')])
def test_upper_endpoint_inclusion(upper,screen,status):
    # Upper corner has D = 15.625 mm, rho = 1024 kg/m³ and mu = 15.625 cP.
    u=upper/2048
    r=drag.compare(*inputs(d=15.,dd=.625,rho=1000.,dr=24.,mu=16.,dm=.375,u=u*1.5,du=u*.5,omega=.0001))
    assert r['reynolds_range'][1]==upper and r['low_re_screen']==screen and r['status']==status
    if upper>1000:
        assert r['benchmark'] is None and r['reynolds']<1000
    else:
        assert r['benchmark']['factor_range'][1]==pytest.approx(1+.15*upper**.687)
        if upper<=.1:assert r['stokes_screen']==screen


def test_strict_stokes_screens_and_no_high_re_extrapolation(monkeypatch):
    assert drag._screen(.1,.11,.1)=='outside'
    assert drag._screen(.09,.1,.1)=='ambiguous'
    def fail(*args):pytest.fail('Outside the supported branch')
    monkeypatch.setattr(drag.forward,'drag_correction',fail)
    r=drag.compare(*inputs(d=20.,mu=5.,dm=.1,u=.4,du=.01))
    assert r['status']=='withheld' and r['reynolds_range'][0]>1000
    assert r['benchmark'] is None and 'approximation' in r['reason']


@pytest.mark.parametrize('fault',['absent','conflict','period','different_ruler','different_setup',
                                  'different_release','outside','missing','multiple','inconsistent'])
def test_missing_or_conflicting_timing_keeps_only_steady_comparison(fault):
    flow,timing=inputs()
    run=timing['runs'][0]
    if fault=='absent':timing=None
    if fault=='conflict':timing.update(status='conflict',reason='Timing disagreement.')
    if fault=='period':run['half_period_range_s'][0]=0
    if fault=='different_ruler':timing['revision']='different'
    if fault=='different_setup':timing['setup']['setup']='other'
    if fault=='different_release':timing['release_row']=55
    if fault=='outside':run['stop']=1300
    if fault=='missing':run.pop('half_period_s')
    if fault=='multiple':timing['runs'].append(dict(run))
    if fault=='inconsistent':run['damped_rad_s']*=2
    r=drag.compare(flow,timing)
    assert r['benchmark'] and r['stokes_screen']=='unresolved' and r['cycle_law'] is None
    assert r['unsteady']['reason'] and 'alpha' not in r['unsteady']


@pytest.mark.parametrize('fault',['absent','withheld','bounds','version','re','speed','uncertainty','density',
                                  'revision','setup','diameter','viscosity','support'])
def test_unsupported_or_inconsistent_evidence(fault):
    flow,timing=inputs()
    f,m=flow['fluid'],flow['motion']
    if fault=='absent':flow=None
    if fault=='withheld':flow.update(status='withheld',reason='Repaired rows.')
    if fault=='bounds':flow['reynolds_range'][0]*=.9
    if fault=='version':flow.pop('version')
    if fault=='re':flow['reynolds']=float('nan')
    if fault=='speed':m['speed_range_m_s'][0]=0
    if fault=='uncertainty':m['diameter_u_mm']=None
    if fault=='density':f['density_kg_m3']=float('inf')
    if fault=='revision':m['ruler_revision']=None
    if fault=='setup':f['setup']=None
    if fault=='diameter':m['diameter_mm']*=2
    if fault=='viscosity':f['dynamic_cP']=True
    if fault=='support':m['start']=m['stop']
    r=drag.compare(flow,timing)
    assert r['status']=='withheld' and r['benchmark'] is None and r['reason']
    if fault=='withheld':assert r['reason']=='Repaired rows.'
    json.dumps(r,allow_nan=False)


def test_review_refinement_and_zip_provenance(sid,revision,monkeypatch):
    name=save_standard(sid,revision)
    original=storage.get_trial(name)
    result=review.buffered(name)
    report,_,path=result
    flow=report['fluid_consistency']
    r=report['sphere_drag']
    assert r['source']['setup']==sid and r['source']['ruler_revision']==revision['id']
    assert r['source']['version']==flow['version'] and r['reynolds_range']==flow['reynolds_range']
    assert r['source']['start']==83 and r['source']['stop']==1200
    assert r['unsteady']['status']=='outside' and r['stokes_screen']=='outside'
    assert review.preview(result)['sphere_drag']==r
    refined=review.refine(result,report['review_id'])
    assert review.preview(refined)['sphere_drag']==r
    with ZipFile(io.BytesIO(review.bundle(refined,refined[0]['review_id']))) as z:
        manifest=json.loads(z.read('manifest.json'))
        assert manifest['sphere_drag']==r and manifest['fluid_consistency']==flow
        assert z.read('raw.csv')==path.read_bytes()
    print('Simulated standard Re, unsteady parameter, steady benchmarks',r['reynolds'],r['unsteady'],r['benchmark'])
    monkeypatch.setattr(drag,'VERSION','different')
    updated=review.buffered(name)
    assert updated[0]['fluid_consistency']==flow
    with pytest.raises(ValueError,match='changed'):review.bundle(updated,report['review_id'])
    assert storage.get_trial(name)==original
