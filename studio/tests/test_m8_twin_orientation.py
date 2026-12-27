"""M8.6B prescribed dipole rotation. Synthetic observations only."""
import csv
import io
import json

import numpy as np
import pytest

from app import twin, twin_api, twin_bank, vector_field


def run(data):
    return twin.run(twin.config(data),lambda *_:None)


@pytest.mark.parametrize('axis',list('XYZ'))
@pytest.mark.parametrize('peak',[-90,90])
def test_right_handed_world_rotation_of_tilted_pole(axis,peak):
    mag=dict(moment_am2=.02,magnet_tilt_deg=30,magnet_azimuth_deg=90,orientation_axis=axis,
             orientation_peak_deg=peak,orientation_hz=1,background_ut=[3,-2,1],bias_ut=[-1,1,2],
             lateral_x_mm=3,lateral_y_mm=-4,lateral_hz=2)
    t=np.array([7,7.125,7.25,7.375,7.5,7.625,7.75])
    x=np.array([12,2,-3,-6,-4,-1,1])
    data=dict(sensor_mm=8,angle=90,magnet_axis='down',magnetic=mag)
    obs=twin.observe_trajectory(t,x,data,faults=False)
    path=obs['orientation']
    assert obs['version']==twin.ORIENTATION_VERSION and obs['origin']=='synthetic' and not obs['qualified']
    root=2**-.5
    np.testing.assert_allclose(path['angle_deg'],np.array([0,root,1,root,0,-root,-1])*peak,atol=2e-13)
    # Independent active rotation using Rodrigues' formula followed by the Cartesian dipole.
    k=np.eye(3)['XYZ'.index(axis)]
    m=.02*np.array([0,.5,-np.sqrt(3)/2])
    v=np.deg2rad(peak*np.sin(2*np.pi*(t-7)))[:,None]
    rotated=m*np.cos(v)+np.cross(k,m)*np.sin(v)+k*np.dot(k,m)*(1-np.cos(v))
    lateral=np.outer(np.sin(4*np.pi*(t-7)),[3,-4])
    r=np.column_stack((8-lateral[:,0],-lateral[:,1],x-68))/1000
    distance=np.linalg.norm(r,axis=1,keepdims=True)
    world=.1*(3*r*np.sum(r*rotated,axis=1,keepdims=True)/distance**5-rotated/distance**3)
    world+=mag['background_ut']
    sensor=world[:,[1,0,2]]*[-1,1,1]+mag['bias_ut']
    np.testing.assert_allclose(path['nominal_xyz_ut'],sensor,rtol=2e-13,atol=1e-13)
    np.testing.assert_array_equal(path['distance_mm'],obs['lateral']['distance_mm'])
    np.testing.assert_allclose(path['normalized_xyz'][0],obs['normalized_xyz'][0],atol=1e-15)


def test_centered_upward_pole_turns_toward_x_and_reverses():
    # On axis the transverse field points opposite the transverse dipole component.
    obs=twin.observe_trajectory([4,4.25,4.5,4.75],[0]*4,
                                dict(magnetic=dict(orientation_peak_deg=90,moment_am2=.01)))
    b=.001/.068**3
    np.testing.assert_allclose(obs['orientation']['nominal_xyz_ut'],
                               [[0,0,2*b],[-b,0,0],[0,0,2*b],[b,0,0]],atol=1e-13)
    np.testing.assert_allclose(obs['nominal_xyz_ut'],[[0,0,2*b]]*4)


@pytest.mark.parametrize('settings',[
    dict(orientation_axis='yaw'),dict(orientation_axis=''),dict(orientation_axis=True),
    dict(orientation_peak_deg=True),dict(orientation_peak_deg=-180.1),dict(orientation_peak_deg=181),
    dict(orientation_peak_deg=float('nan')),dict(orientation_peak_deg='45'),
    dict(orientation_hz=float('inf')),dict(orientation_hz=0),dict(orientation_hz=-1),
    dict(orientation_hz=25),dict(orientation_hz=26)])
def test_invalid_rotation_settings(settings):
    with pytest.raises(ValueError,match='orientation'):
        twin.config(dict(fs=50,magnetic={'orientation_peak_deg':1,**settings}))


def test_time_grid_limits_and_180_degree_endpoints():
    for peak in (180,-180):
        c=dict(magnetic=dict(orientation_peak_deg=peak))
        obs=twin.observe_trajectory([5,5.25],[0,0],c)
        assert obs['orientation']['angle_deg'][1]==peak
        with pytest.raises(ValueError,match='orientation cycle'):
            twin.observe_trajectory([5,5.01,5.51],[0]*3,c)
        with pytest.raises(ValueError,match='numerical range'):
            twin.observe_trajectory([-1e308,1e308],[0,0],c)


def test_relative_drift_in_sensor_coordinates_and_clean_mode():
    t=np.arange(9)/8+6
    mag=dict(orientation_peak_deg=45,orientation_axis='X',drift_normalized_per_s=[.1,.2,-.3])
    args=t,np.zeros(len(t)),dict(angle=30,magnetic=mag)
    clean=twin.observe_trajectory(*args,faults=False)['orientation']
    path=twin.observe_trajectory(*args)['orientation']
    assert clean['nominal_xyz_ut'] is None and 'drift_xyz' not in clean
    np.testing.assert_allclose(path['normalized_xyz']-clean['normalized_xyz'],
                               np.outer(t-t[0],mag['drift_normalized_per_s']),atol=2e-15)
    assert not np.array_equal(clean['normalized_xyz'][0],clean['normalized_xyz'][2])
    r=run(dict(seconds=2,compare='none',memory_limited=True,magnetic=mag))
    assert not any('uT' in key for key in r['columns'])
    assert r['magnetic']['orientation']['comparison'] is None
    assert r['magnetic']['orientation']['reference_path']=='axial'


def test_rotation_range_mask_clipping_and_missing_pairs():
    mag=dict(moment_am2=.01,orientation_peak_deg=90,limit_ut=5,drift_ut_per_s=[0,0,-2],clipping=True)
    t=np.arange(9)/8
    obs=twin.observe_trajectory(t,np.zeros(len(t)),dict(magnetic=mag))
    path=obs['orientation']
    nominal=path['nominal_xyz_ut']
    after=nominal+np.outer(t,mag['drift_ut_per_s'])
    before_ok=np.all(abs(nominal)<5,axis=1)
    after_ok=np.all(abs(after)<5,axis=1)
    assert not obs['sensor_valid'].any() and before_ok.any() and np.any(after_ok & ~before_ok)
    np.testing.assert_array_equal(path['sensor_valid'],before_ok & after_ok)
    np.testing.assert_array_equal(path['drift_in_range'],after_ok)
    np.testing.assert_allclose(path['clipped_xyz_ut'],np.clip(after,-5,5))
    assert path['clip_state_xyz'][0,2]==1 and path['clip_state_xyz'][2,2]==0
    r=run(dict(seconds=2,fs=50,compare='none',magnetic=dict(mag,limit_ut=.001)))
    summary=r['magnetic']['orientation']['base']
    assert summary['paired_samples']==0 and summary['peak_delta_normalized'] is None
    json.dumps(r,allow_nan=False)


def test_spin_parallel_to_moment_has_no_effect_even_on_lateral_path():
    mag=dict(lateral_x_mm=2,orientation_peak_deg=135,orientation_axis='Z',orientation_error_deg=3)
    r=run(dict(seconds=2,fs=50,compare='none',magnetic=mag))
    assert r['magnetic']['lateral']['base']['peak_delta_normalized']>0
    summary=r['magnetic']['orientation']
    assert summary['reference_path']=='lateral' and summary['base']['peak_delta_normalized']==0
    assert summary['base']['paired_samples']==101


def test_fixed_pose_inference_and_bank_withheld(monkeypatch):
    def forbidden(*args):
        pytest.fail('Fixed-pose bank must not be opened for a rotating dipole.')
    monkeypatch.setattr(twin_bank,'bank',forbidden)
    c=twin.config(dict(seconds=8,fs=50,magnetic=dict(orientation_peak_deg=.01)))
    model=vector_field.Dipole(c)
    screen=model.screen()
    assert screen['inverse_status']=='unsupported' and screen['best_projection'] is None
    assert not screen['chord_supported'] and all(not p['separated'] for p in screen['projections'].values())
    with pytest.raises(ValueError,match='Magnet rotation'):
        twin_bank.lookup(c,model)
    with pytest.raises(ValueError,match='Magnet rotation'):
        twin_bank.design(c)
    r=run(c)
    assert r['bank_note']==screen['reason']==r['bank_support']['reason']
    assert r['bank_support']['status']=='withheld' and r['losses'] is None


def test_reuse_mechanics_seed_replay_and_export_all_paths(monkeypatch):
    mag=dict(moment_am2=.01,limit_ut=15,drift_ut_per_s=[10.,-1.,0.],clipping=True,
             lateral_x_mm=3,lateral_y_mm=-4,lateral_hz=2,orientation_error_deg=.5)
    data=dict(seconds=2,fs=50,compare='fluid',noise=.02,offset=.23,spikes=.02,gaps=.08,
              recording='water_batch1_fault')
    reference=run(dict(data,magnetic=mag))
    def forbidden(*args,**kwargs):
        pytest.fail('Only the magnetic observation should change.')
    monkeypatch.setattr(twin.forward,'simulate_with_memory',forbidden)
    disabled=dict(mag,orientation_axis='X',orientation_peak_deg=0,orientation_hz=4)
    assert run(dict(data,magnetic=disabled))==reference
    c=twin.config(dict(data,magnetic=dict(disabled,orientation_peak_deg=-25)))
    r=run(c)
    assert r['version']==r['magnetic']['observation_version']==twin.ORIENTATION_VERSION
    assert r['config']['magnetic']['orientation_error_deg']==.5
    for key in ('stats','compare_stats','convergence','sensitivity','field_profile','recording'):
        assert r[key]==reference[key]
    for key in ('drift','clipping','lateral','error_bound','moment_direction_world'):
        assert r['magnetic'][key]==reference['magnetic'][key]
    n=len(reference['columns'])
    assert r['columns'][:n]==reference['columns'] and r['magnetic']['screen_scope']=='axial reference only'
    for key in ('series','compare'):
        assert [row[:n] for row in r[key]]==reference[key]
    rows,_=twin.solve(c,c['cp'],c['law'],16,48)
    assert rows.tolist()==r['series']
    monkeypatch.setattr(twin_api,'result',lambda _:r)
    report=json.loads(twin_api.export('test','json').body)
    assert report['replay_sha256']==r['recording']['hash'] and run(report['config'])==r
    meta=report['magnetic']['orientation']
    assert meta['axis']=='X' and meta['peak_deg']==-25 and meta['frequency_hz']==4
    assert meta['origin']=='synthetic' and not meta['qualified']
    export=list(csv.DictReader(io.StringIO(twin_api.export('test','csv').body.decode())))
    assert len(export)==202
    for name in ('base','comparison'):
        rows=[row for row in export if row['scenario']==name]
        assert len(rows)==101 and meta[name]['clipping']['missing']==8
        assert meta[name]['valid_samples']==sum(float(row['orientation_sensor_valid']) for row in rows)
        deltas=[]
        for i,row in enumerate(rows):
            t=float(row['time_s'])
            assert float(row['orientation_angle_deg'])==pytest.approx(-25*np.sin(8*np.pi*t))
            if 33<=i<41:
                assert row['orientation_Bx_clipped_uT']==row['orientation_Bx_limit_state']==''
                assert float(row['orientation_sensor_valid'])==0
            else:
                before=float(row['orientation_Bx_model_uT'])+float(row['Bx_drift_uT'])
                assert float(row['orientation_Bx_clipped_uT'])==np.clip(before,-15,15)
            if float(row['orientation_sensor_valid']) and float(row['lateral_sensor_valid']):
                deltas.append(np.linalg.norm([float(row[f'orientation_B{a}_normalized'])-
                                              float(row[f'lateral_B{a}_normalized']) for a in 'xyz']))
        assert len(deltas)==meta[name]['paired_samples']
        assert meta[name]['peak_delta_normalized']==pytest.approx(max(deltas))
    print('Synthetic rotating dipole, base and comparison, unchanged reference columns',n,meta['base'])
