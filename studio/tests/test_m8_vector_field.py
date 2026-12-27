"""M8.3B simulated fields and analytical checks, never physical calibration."""
import csv
import io
import json
import math

import numpy as np
import pytest

from app import twin, twin_api
from app.vector_field import Dipole, dipole_ut


def model(**kwargs):
    return Dipole(twin.config(kwargs))


def test_si_axis_equator_parity_and_inverse_cube():
    r=np.array([[0,0,.1],[.1,0,0],[0,.1,0],[0,0,-.2]])
    m=np.array([0,0,.02])
    expected=np.array([[0,0,4],[0,0,-2],[0,0,-2],[0,0,.5]])
    np.testing.assert_allclose(dipole_ut(r,m),expected)
    np.testing.assert_allclose(dipole_ut(-r,-m),-expected)
    with pytest.raises(ValueError):dipole_ut([0,0,0],m)


@pytest.mark.parametrize('axis',['up','down'])
def test_general_world_moment_to_sensor_and_fixed_terms(axis):
    p=dict(moment_am2=.016,magnet_azimuth_deg=49,magnet_tilt_deg=26,sensor_pitch_deg=-24,
           sensor_roll_deg=13,background_ut=[20,10,-44],bias_ut=[3,-2,7])
    a=model(sensor_mm=7,sensor_axis=axis,angle=17,magnetic=p)
    rotation=a.transform
    np.testing.assert_allclose(rotation @ rotation.T,np.eye(3),atol=1e-14)
    assert np.linalg.det(rotation)==pytest.approx(1)
    t,b=np.radians([26,49])
    moment=.016*np.array([np.sin(t)*np.cos(b),np.sin(t)*np.sin(b),np.cos(t)])
    for x in [-12,0,12]:
        r=np.array([.007,0,(x-68)/1000])
        n=np.linalg.norm(r)
        world=.1*(3*np.dot(r,moment)*r/n**5-moment/n**3)
        expected=rotation @ (world+p['background_ut'])+p['bias_ut']
        np.testing.assert_allclose(a.observe([x])[2][0],expected,atol=1e-12)
    clean=model(sensor_mm=7,sensor_axis=axis,angle=17,magnetic=dict(p,background_ut=[0]*3,bias_ut=[0]*3))
    np.testing.assert_allclose(a.observe([-12,0,12])[0],clean.observe([-12,0,12])[0])


def test_roll_moves_vertical_signal_off_sensor_z_and_bias_is_sensor_fixed():
    a=model(magnetic=dict(moment_am2=.01,sensor_roll_deg=90,background_ut=[0,0,2],bias_ut=[3,4,5]))
    b,valid,nominal=a.observe([0,12])
    np.testing.assert_allclose(b[1],[0,1,0],atol=1e-14)
    np.testing.assert_allclose(nominal[0],[3,.002/.068**3+6,5])
    assert valid.all() and a.screen()['projections']['Z']['trend']=='flat'


def test_bottom_center_monotone_limits_and_nonlinearity():
    a=model(magnetic=dict(moment_am2=.01,limit_ut=800))
    out=a.screen()
    assert out['range_state']=='within' and out['closest_mm']==56
    assert out['inverse_status']=='conditional' and out['chord_supported']
    z=out['projections']['Z']
    assert z['trend']=='increasing'
    assert z['maximum_slope']==pytest.approx(.006/.056**4/1000)
    assert z['minimum_slope']==pytest.approx(.006/.080**4/1000)
    relative=a.observe([-12,0,12])[0]
    assert -.99<relative[0,2]<0 and relative[2,2]==pytest.approx(1)


def test_z_turn_inside_bottom_stroke_with_independent_monotone_x():
    a=model(sensor_mm=30,depth_mm=80,magnetic=dict(moment_am2=.01))
    out=a.screen()
    assert out['projections']['Z']['stationary_mm']==pytest.approx([38-math.sqrt(1.5)*30])
    assert not out['projections']['Z']['separated']
    assert out['projections']['X']['separated']
    assert out['inverse_status']=='conditional'


def test_true_vector_ambiguity_and_zero_release_contrast():
    opts=dict(sensor_mount='side',sensor_mm=50,magnetic=dict(magnet_tilt_deg=90,magnet_azimuth_deg=90))
    symmetric=model(sensor_z_mm=0,**opts)
    ends=symmetric.signal([-12,12])
    np.testing.assert_allclose(ends[0],ends[1],atol=1e-10)
    out=symmetric.screen()
    assert out['inverse_status']=='unsupported' and not out['chord_supported']
    assert out['projections']['Y']['stationary_mm']==pytest.approx([0],abs=1e-12)
    c=twin.config(dict(opts,sensor_z_mm=-6))
    assert not Dipole(c).screen()['reference_available']
    b,good=twin.sensor(np.array([0.,.012]),c)
    assert not good.any() and np.isfinite(b).all()


def test_range_check_catches_a_peak_between_release_and_rest():
    args=dict(sensor_mm=30,depth_mm=80)
    p=dict(moment_am2=.01,bias_ut=[0,0,100])
    a=model(**args,magnetic=p)
    ends=a.observe([-12,0,12])[2]
    peak=a.screen()['projections']['Z']['bounds'][1]
    assert abs(ends).max()<peak
    guarded=model(**args,magnetic=dict(p,limit_ut=(peak+abs(ends).max())/2))
    assert guarded.observe([-12,0,12])[1].all()
    assert guarded.screen()['range_state']=='exceeded'
    assert not guarded.screen()['chord_supported']


def test_orientation_bound_covers_simultaneous_rotations_and_withholds():
    p=dict(moment_am2=.03,background_ut=[10,20,45],orientation_error_deg=2,field_error_ut=.05)
    a=model(sensor_mm=4,magnetic=p)
    perturbed=model(sensor_mm=4,magnetic=dict(p,magnet_tilt_deg=2,sensor_roll_deg=-2))
    x=np.linspace(-12,12,75)
    delta=perturbed.observe(x)[2]-a.observe(x)[2]
    result=a.screen()
    assert np.max(np.linalg.norm(delta,axis=1))<result['error_bound']
    assert result['inverse_status']=='unsupported' and 'error' in result['reason']
    peak=max(abs(v) for k in 'XYZ' for v in result['projections'][k]['bounds'])
    assert model(sensor_mm=4,magnetic=dict(p,limit_ut=peak+.01)).screen()['range_state']=='uncertain'


def test_projection_bounds_enclose_dense_sweeps_with_tilt_and_offset():
    rng=np.random.default_rng(835)
    x=np.linspace(-12.,12.,2049)
    for i in range(20):
        spec=dict(moment_am2=.03,sensor_roll_deg=rng.uniform(-180,180),
                  sensor_pitch_deg=rng.uniform(-90,90),magnet_tilt_deg=rng.uniform(0,180),
                  magnet_azimuth_deg=rng.uniform(-180,180),bias_ut=[13,-7,9])
        if i%2:
            a=model(sensor_mm=rng.uniform(0,35),depth_mm=85,magnetic=spec)
        else:
            a=model(sensor_mount='side',sensor_mm=44,sensor_z_mm=rng.uniform(-12,12),magnetic=spec)
        fields=a.observe(x)[2]
        out=a.screen()
        for name,values in zip(('X','Y','Z','release'),[*fields.T,fields@a.chord]):
            p=out['projections'][name]
            lo,hi=p['bounds']
            assert lo-1e-9<=min(values)<=max(values)<=hi+1e-9
            slopes=np.diff(values)/np.diff(x)
            assert max(abs(slopes))<=p['maximum_slope']+1e-8
            if p['separated']:
                assert min(abs(slopes))>=p['minimum_slope']-1e-8
                assert np.all(slopes>0) or np.all(slopes<0)


@pytest.mark.parametrize('bad',[{'moment_am2':0},{'limit_ut':10},{'field_error_ut':.5},
    {'moment_am2':float('inf')},{'magnet_tilt_deg':181},{'sensor_pitch_deg':True},
    {'background_ut':[1,2]},{'bias_ut':[0,0,1]},{'orientation_error_deg':-1},
    {'separation_mm':25},{'sensor_ywa':2}])
def test_invalid_or_unscaled_parameters_rejected(bad):
    with pytest.raises(ValueError):model(magnetic=bad)


def test_no_scale_is_relative_and_legacy_equivalent():
    c=twin.config(dict(sensor_mount='side',sensor_z_mm=4,sensor_mm=45,angle=30,sensor_axis='down'))
    result=Dipole(c).screen()
    assert result['units']=='normalized' and result['range_state']=='unchecked'
    assert result['release_contrast_ut'] is None and 'bounds' not in result['projections']['Z']
    x=np.array([-.012,0,.012])
    d,z=.045,x+.004
    r=np.hypot(d,z)
    field=np.column_stack([3*d*z*np.cos(np.pi/6)/r**5,3*d*z*.5/r**5,-(3*z*z/r**2-1)/r**3])
    expected=(field-field[1])/np.linalg.norm(field[2]-field[1])
    np.testing.assert_allclose(twin.sensor(x,c,False)[0],expected,atol=1e-12)


def test_exceeded_range_preserves_forward_model_and_blocks_lookup(monkeypatch):
    c=twin.config(dict(seconds=8,compare='none',magnetic=dict(moment_am2=.01,limit_ut=8)))
    monkeypatch.setattr(twin.virtual,'bank',lambda:pytest.fail('Unsupported projection was used'))
    result=twin.run(c,lambda *a:None)
    assert result['losses'] is None and 'limit' in result['bank_note']
    rows=np.array(result['series'])
    assert rows[0,17]==0 and rows[0,20]>8 and np.any(rows[:,17]==1)
    assert np.isfinite(rows).all() and len(result['field_profile'])==201
    monkeypatch.setattr(twin_api,'result',lambda _:result)
    payload=json.loads(twin_api.export('test','json').body)
    assert payload['magnetic']['inverse_status']=='unsupported'
    assert twin.config(payload['config'])==c
    raw=csv.DictReader(io.StringIO(twin_api.export('test','csv').body.decode()))
    assert float(next(raw)['Bz_model_uT'])==rows[0,20]
