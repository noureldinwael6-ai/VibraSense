"""Offline, synthetic M8.6B observations on small signed mechanical paths."""
from copy import deepcopy

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app import twin, twin_api
from app.server import app
from test_m4_twin import await_job
from test_m8_geometry import measured, profile


@pytest.fixture(autouse=True)
def isolate_cache():
    twin._integrate.cache_clear()
    yield
    twin._integrate.cache_clear()


def no_integration(*args,**kwargs):
    pytest.fail('Observation of compatible motion must not run the forward solver.')


def test_centered_gap_direction_and_si_without_integration(monkeypatch):
    monkeypatch.setattr(twin.forward,'simulate_with_memory',no_integration)
    t=np.array([0.,.011,.029])
    x=np.array([-12.,0.,12.])
    t.setflags(write=False)
    x.setflags(write=False)
    data=dict(magnetic=dict(moment_am2=.02))
    out=twin.observe_trajectory(t,x,data)
    assert out['origin']=='synthetic' and not out['qualified']
    np.testing.assert_array_equal(out['time_s'],t)
    np.testing.assert_array_equal(out['x_mm'],x)
    assert not np.shares_memory(out['time_s'],t) and not np.shares_memory(out['x_mm'],x)
    # Equilibrium gap 110 - 50 + 3 + 5 = 68 mm, north and sensor +Z upward.
    np.testing.assert_array_equal(out['axial_gap_mm'],[80.,68.,56.])
    np.testing.assert_array_equal(out['distance_mm'],[80.,68.,56.])
    nominal=out['nominal_xyz_ut']
    np.testing.assert_allclose(nominal[:,2],.004/np.array([.080,.068,.056])**3)
    assert not nominal[:,:2].any() and out['sensor_valid'].all()
    assert out['normalized_xyz'][0,2]<0 and out['normalized_xyz'][1,2]==0
    assert out['normalized_xyz'][2,2]==pytest.approx(1.)
    print('Synthetic centered gaps (mm)',out['distance_mm'],'nominal Z (uT)',nominal[:,2])


@pytest.mark.parametrize('pole,sign',[('up',1),('down',-1)])
def test_saved_bottom_pose_offset_orientation_and_fixed_terms(profile,pole,sign):
    setup=measured(sensor_mm=6,angle=90,magnet_axis=pole,sensor_axis='down')
    params=dict(setup=setup['id'],sensor_mount='side',sensor_mm=40,axial_mm=-5,
                magnetic=dict(moment_am2=.012,background_ut=[1,2,3],bias_ut=[4,5,6]))
    before=deepcopy(params)
    x=np.array([-10.,0.,10.])
    out=twin.observe_trajectory([0,.01,.02],x,params)
    assert params==before
    # Measured placement wins. +2 mm magnet offset gives a 61 mm axial gap.
    gap=(61-x)/1000
    r=np.hypot(.006,gap)
    np.testing.assert_allclose(out['distance_mm'],r*1000)
    mx=-.1*sign*.012*3*.006*gap/r**5
    mz=.1*sign*.012*(2*gap**2-.006**2)/r**5
    # Positive 90 degree azimuth, sensor Z down maps (X,Y,Z) to (Y,X,-Z).
    expected=np.column_stack((np.full(3,6.),mx+6,-mz+3))
    np.testing.assert_allclose(out['nominal_xyz_ut'],expected,atol=1e-12)


@pytest.mark.parametrize('t,x',[
    ([],[]),([0],[0]),([0,1],[1]),([0,1],[[0],[1]]),([0,0],[0,1]),([0,-1],[0,1]),
    ([0,np.nan],[0,1]),([0,1],[0,np.inf]),([0,1],[False,True]),([0,1],[0,12.01]),([0,1],[-12.01,0])])
def test_bad_mechanical_support_is_rejected(t,x):
    with pytest.raises(ValueError):
        twin.observe_trajectory(t,x,{})


@pytest.mark.parametrize('change',[dict(bottom_mm=0),dict(sensor_height_mm=-1),dict(sensor_mm=-2),
                                    dict(magnet_offset_mm=47),dict(sensor_axis='unknown'),dict(angle=181)])
def test_bad_geometry_is_rejected_before_observation(change):
    with pytest.raises(ValueError):
        twin.observe_trajectory([0,.01],[0,1],change)


def test_relative_reuse_matches_metres_interface_and_preserves_masks():
    x=np.linspace(-12,12,101)
    t=np.arange(len(x))*.01
    c=twin.config(dict(sensor_mm=6,noise=.02,gaps=.05,spikes=.01,seed=589))
    first=twin.observe_trajectory(t,x,c)
    second=twin.observe_trajectory(t,x,c)
    assert first['nominal_xyz_ut'] is None and (~first['sensor_valid']).sum()==5
    for key in ('sensor_valid','normalized_xyz'):
        np.testing.assert_array_equal(first[key],second[key])
    b,good=twin.sensor(x/1000,c)
    np.testing.assert_allclose(first['normalized_xyz'],b,atol=1e-13)
    np.testing.assert_array_equal(first['sensor_valid'],good)
    clean=twin.observe_trajectory(t,x,c,faults=False)
    assert clean['sensor_valid'].all() and not np.array_equal(clean['normalized_xyz'],b)


def test_twin_jobs_reobserve_both_series_without_reintegrating(profile,monkeypatch):
    monkeypatch.setattr(twin_api,'_cache',twin_api.OrderedDict())
    monkeypatch.setattr(twin_api,'_jobs',twin_api.OrderedDict())
    observed=[]
    observe=twin.vector_field.Dipole.observe
    def spy(model,x):
        observed.append(len(x))
        return observe(model,x)
    monkeypatch.setattr(twin.vector_field.Dipole,'observe',spy)
    c=dict(seconds=2,fs=50,compare='law',memory_limited=True,noise=.01,seed=42)
    moved=dict(c,sensor_mm=8,angle=32,magnet_offset_mm=3,magnetic=dict(moment_am2=.025))
    with TestClient(app) as client:
        def run(params):
            job=client.post('/api/twin',json=params).json()['id']
            state=await_job(client,job)
            assert state['status']=='done',state
            url='/api/twin/'+job
            result=client.get(url+'/result').json()
            meta=client.get(url+'/export/json').json()
            assert meta['magnetic']==result['magnetic'] and meta['version']=='M8.3B'
            assert meta['magnetic']['origin']=='synthetic' and not meta['magnetic']['qualified']
            assert meta['magnetic']['observation_version']==twin.OBSERVATION_VERSION
            return result
        first=run(c)
        assert twin._integrate.cache_info().misses==6
        with monkeypatch.context() as m:
            m.setattr(twin.forward,'simulate_with_memory',no_integration)
            second=run(moved)
        assert twin._integrate.cache_info().hits==6
        # Only the field plot, primary and comparison receive observations.
        assert observed==[201,101,101]*2
        assert first['columns']==second['columns'][:18] and len(second['columns'])==21
        for name in ('series','compare'):
            a,b=np.array(first[name]),np.array(second[name])
            np.testing.assert_array_equal(a[:,:14],b[:,:14])
            assert not np.array_equal(a[:,14:17],b[:,14:17])
            projected=twin.observe_trajectory(b[:,0],b[:,1],moved)
            np.testing.assert_array_equal(b[:,14:17],projected['normalized_xyz'])
            np.testing.assert_array_equal(b[:,17],projected['sensor_valid'])
            np.testing.assert_array_equal(b[:,18:21],projected['nominal_xyz_ut'])
        for key in ('stats','compare_stats','sensitivity','convergence'):
            assert first[key]==second[key]
        print('Synthetic two-job sweep',twin._integrate.cache_info(),'unchanged mechanical columns',14)
        twin._integrate.cache_clear()
        assert twin.run(twin.config(moved),lambda *args:None)==second


def test_cached_motion_rechecks_clearance_and_cannot_be_poisoned(monkeypatch):
    c=twin.config(dict(seconds=2,fs=50))
    def solve(config):
        return twin.solve(config,config['cp'],config['law'],8,24)
    rows,stats=solve(c)
    before=rows.copy()
    expected_stats=stats.copy()
    rows.fill(0)
    stats.clear()
    with monkeypatch.context() as m:
        m.setattr(twin.forward,'simulate_with_memory',no_integration)
        restored,fresh=solve(c)
        np.testing.assert_array_equal(restored,before)
        assert fresh==expected_stats
        # Float32 storage puts the first solver position just beyond nominal 12 mm.
        narrow=twin.config(dict(c,clearance_mm=(12+before[0,1])/2))
        with pytest.raises(ValueError,match='travel'):
            solve(narrow)


def test_changed_forward_inputs_are_cache_misses():
    base=dict(seconds=2,fs=50)
    cases=[{},dict(cp=11),dict(rho=980),dict(k=14),dict(stroke_mm=10),dict(law='stokes'),
           dict(fs=40),dict(seconds=3),dict(vessel_mm=90)]
    for change in cases:
        c=twin.config({**base,**change})
        twin.solve(c,c['cp'],c['law'],8,24)
    twin.solve(c,c['cp'],c['law'],16,24)
    twin.solve(c,c['cp'],c['law'],16,48)
    info=twin._integrate.cache_info()
    assert info.hits==0 and info.misses==len(cases)+2 and info.currsize==info.maxsize==6
