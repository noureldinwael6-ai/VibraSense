"""M8.6B prescribed lateral motion. Synthetic field sensitivity only."""
import csv
import io
import json

import numpy as np
import pytest

from app import geometry, twin, twin_api, twin_bank, vector_field
from test_m8_geometry import measured, profile


def run(data):
    return twin.run(twin.config(data),lambda *_:None)


@pytest.mark.parametrize('dx,dy,angle',[(4,0,0),(-4,0,0),(0,3,0),(0,-3,0),(3,-4,90)])
def test_signed_world_coordinates_and_field(dx,dy,angle):
    mag=dict(lateral_x_mm=dx,lateral_y_mm=dy,lateral_hz=1,moment_am2=.02)
    data=dict(sensor_mm=7,angle=angle,magnetic=mag)
    t=[9,9.25,9.375,9.5,9.75]
    x=np.array([12,3,-4,0,-8])
    obs=twin.observe_trajectory(t,x,data,faults=False)
    path=obs['lateral']
    assert obs['version']==twin.LATERAL_VERSION and obs['origin']=='synthetic' and not obs['qualified']
    xy=np.outer([0,1,2**-.5,0,-1],[dx,dy])
    np.testing.assert_allclose(path['xy_mm'],xy,atol=1e-14)
    # Direct Cartesian point dipole in SI with moment along +Z, then rotate into the sensor.
    r=np.column_stack((7-xy[:,0],-xy[:,1],x-68))/1000
    distance=np.linalg.norm(r,axis=1,keepdims=True)
    m=np.array([0,0,.02])
    expected=.1*(3*r*(r@m)[:,None]/distance**5-m/distance**3)
    if angle==90:
        expected=expected[:,[1,0,2]]*[-1,1,1]
    np.testing.assert_allclose(path['distance_mm'],distance[:,0]*1000)
    np.testing.assert_allclose(path['nominal_xyz_ut'],expected,atol=1e-13)
    np.testing.assert_array_equal(path['normalized_xyz'][0],obs['normalized_xyz'][0])
    assert path['sensor_valid'].all() and not np.array_equal(path['normalized_xyz'],obs['normalized_xyz'])


@pytest.mark.parametrize('settings',[
    dict(lateral_x_mm=True),dict(lateral_y_mm='3'),dict(lateral_y_mm=float('nan')),
    dict(lateral_x_mm=float('inf')),dict(lateral_hz=False),dict(lateral_hz=-1),
    dict(lateral_hz=0),dict(lateral_hz=25),dict(lateral_hz=26),
    dict(lateral_x_mm=31),dict(lateral_x_mm=22,lateral_y_mm=-22)])
def test_reject_invalid_parameters_or_wall_contact_between_samples(settings):
    with pytest.raises(ValueError,match='lateral'):
        twin.config(dict(fs=50,magnetic={'lateral_x_mm':1,**settings}))


def test_clearance_over_continuous_sweep_and_time_grid():
    c=twin.config(dict(sensor_mount='side',sensor_mm=45,sensor_z_mm=4,
                       magnetic=dict(lateral_x_mm=-3,lateral_y_mm=4)))
    margin=c['lateral_clearance']
    assert margin['peak_mm']==5 and margin['vessel_margin_mm']==26
    assert margin['distance_lower_bound_mm']==pytest.approx(np.hypot(42,4))
    # Test an interior closest point and tangency on a hypothetical placement.
    hypothetical=dict(c,sensor_mm=5,magnet_radius_mm=4)
    with pytest.raises(ValueError,match='source envelope'):
        geometry.lateral_clearance(hypothetical,6,8)
    with pytest.raises(ValueError,match='time interval'):
        twin.observe_trajectory([0,.01,.51],[0,0,0],c)
    with pytest.raises(ValueError,match='numerical range'):
        twin.observe_trajectory([-1e308,1e308],[0,0],c)


def test_measured_vessel_margin_includes_uncertainty(profile):
    rig=measured(sensor_mm=6)
    p=rig['placement']
    limit=p['radial_clearance_mm']
    data=dict(setup=rig['id'],vessel_mm=500,sensor_mm=0)
    with pytest.raises(ValueError,match='vessel clearance'):
        twin.config(dict(data,magnetic=dict(lateral_y_mm=-limit)))
    c=twin.config(dict(data,magnetic=dict(lateral_y_mm=limit-.1)))
    assert c['sensor_mm']==6 and c['lateral_clearance']['vessel_margin_mm']==pytest.approx(.1)
    assert c['minimum_clearance_mm']==pytest.approx(.1)
    assert twin.config(c)==c


def test_relative_sensor_drift_and_no_assumed_scale():
    mag=dict(lateral_x_mm=3,drift_normalized_per_s=[.2,-.1,0])
    t=np.arange(9)/8+3
    args=t,np.zeros(len(t)),dict(magnetic=mag)
    clean=twin.observe_trajectory(*args,faults=False)['lateral']
    actual=twin.observe_trajectory(*args)['lateral']
    assert actual['nominal_xyz_ut'] is None and 'drift_xyz' not in clean
    np.testing.assert_allclose(actual['normalized_xyz']-clean['normalized_xyz'],
                               np.outer(t-t[0],mag['drift_normalized_per_s']),atol=1e-14)
    result=run(dict(magnetic=mag,seconds=2,compare='none',memory_limited=True))
    assert result['magnetic']['lateral']['comparison'] is None
    assert all('uT' not in key for key in result['columns'])
    assert result['magnetic']['lateral']['base']['peak_delta_normalized']>0


def test_off_axis_masks_apply_before_and_after_drift():
    mag=dict(lateral_y_mm=20,moment_am2=.01,limit_ut=6,clipping=True,drift_ut_per_s=[0,0,-2])
    t=np.arange(9)/8
    obs=twin.observe_trajectory(t,np.zeros(len(t)),dict(magnetic=mag))
    path=obs['lateral']
    field=path['nominal_xyz_ut']+np.outer(t,mag['drift_ut_per_s'])
    nominal_ok=np.all(abs(path['nominal_xyz_ut'])<6,axis=1)
    after_ok=np.all(abs(field)<6,axis=1)
    assert np.any(nominal_ok) and not obs['sensor_valid'].any() and np.any(after_ok & ~nominal_ok)
    np.testing.assert_array_equal(path['sensor_valid'],nominal_ok & after_ok)
    np.testing.assert_allclose(path['clipped_xyz_ut'],np.clip(field,-6,6))
    assert (path['clip_state_xyz'][:,2]>0).any()
    np.testing.assert_array_equal(obs['drift_xyz'],path['drift_xyz'])


def test_no_valid_pairs_do_not_report_zero_difference():
    mag=dict(lateral_x_mm=3,moment_am2=.01,limit_ut=.001,clipping=True)
    r=run(dict(seconds=2,fs=50,compare='none',magnetic=mag))
    info=r['magnetic']['lateral']['base']
    assert info['paired_samples']==info['valid_samples']==0
    assert info['peak_delta_normalized'] is None and info['clipping']['at_limit']==101
    json.dumps(r,allow_nan=False)


def test_invalidate_axial_inverse_and_block_bank_before_loading(monkeypatch):
    def forbidden(*args):
        pytest.fail('Axial bank may not be used to interpret an off-axis signal.')
    monkeypatch.setattr(twin_bank,'bank',forbidden)
    c=twin.config(dict(seconds=8,fs=50,magnetic=dict(lateral_y_mm=.1)))
    model=vector_field.Dipole(c)
    screen=model.screen()
    assert screen['inverse_status']=='unsupported' and screen['best_projection'] is None
    assert not screen['chord_supported'] and all(not p['separated'] for p in screen['projections'].values())
    with pytest.raises(ValueError,match='Lateral motion'):
        twin_bank.lookup(c,model)
    with pytest.raises(ValueError,match='Lateral motion'):
        twin_bank.design(c)
    r=run(c)
    assert r['bank_note']==screen['reason']==r['bank_support']['reason']
    assert r['bank_support']['status']=='withheld' and r['losses'] is None


def test_reuse_axial_mechanics_replay_seed_and_both_exports(monkeypatch):
    mag=dict(moment_am2=.01,limit_ut=15,drift_ut_per_s=[10.,-1.,0.],clipping=True)
    data=dict(seconds=2,fs=50,compare='fluid',noise=.02,offset=.23,spikes=.02,gaps=.08,
              recording='water_batch1_fault')
    axial=run(dict(data,magnetic=mag))
    def forbidden(*args,**kwargs):
        pytest.fail('Lateral motion must reuse the existing axial trajectories.')
    monkeypatch.setattr(twin.forward,'simulate_with_memory',forbidden)
    assert run(dict(data,magnetic=dict(mag,lateral_x_mm=0,lateral_y_mm=0,lateral_hz=2)))==axial
    c=twin.config(dict(data,magnetic=dict(mag,lateral_x_mm=3,lateral_y_mm=-4,lateral_hz=2)))
    r=run(c)
    for key in ('stats','compare_stats','convergence','sensitivity','field_profile','recording'):
        assert r[key]==axial[key]
    for key in ('drift','clipping'):
        assert r['magnetic'][key]==axial['magnetic'][key]
    n=len(axial['columns'])
    assert r['columns'][:n]==axial['columns'] and r['magnetic']['screen_scope']=='axial reference only'
    for key in ('series','compare'):
        assert [row[:n] for row in r[key]]==axial[key]
    rows,_=twin.solve(c,c['cp'],c['law'],16,48)
    assert rows.tolist()==r['series']
    monkeypatch.setattr(twin_api,'result',lambda _:r)
    report=json.loads(twin_api.export('test','json').body)
    assert report['version']==twin.LATERAL_VERSION and report['replay_sha256']==axial['recording']['hash']
    assert run(report['config'])==r
    meta=report['magnetic']['lateral']
    assert meta['peak_xy_mm']==[3,-4] and meta['frequency_hz']==2 and not meta['qualified']
    export=list(csv.DictReader(io.StringIO(twin_api.export('test','csv').body.decode())))
    assert len(export)==202
    for name in ('base','comparison'):
        rows=[row for row in export if row['scenario']==name]
        assert len(rows)==101 and meta[name]['clipping']['missing']==8
        assert meta[name]['valid_samples']==sum(float(row['lateral_sensor_valid']) for row in rows)
        for i,row in enumerate(rows):
            shift=3*np.sin(4*np.pi*float(row['time_s']))
            assert float(row['lateral_x_mm'])==pytest.approx(shift)
            if 33<=i<41:
                assert row['lateral_Bx_clipped_uT']==row['lateral_Bx_limit_state']==''
                assert float(row['lateral_sensor_valid'])==0
            else:
                before=float(row['lateral_Bx_model_uT'])+float(row['Bx_drift_uT'])
                assert float(row['lateral_Bx_clipped_uT'])==np.clip(before,-15,15)
    print('Synthetic lateral path, base and comparison, unchanged axial columns',n,meta['base'])
