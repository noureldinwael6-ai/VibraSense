"""M8.6B synthetic acquisition timing only. Raw recordings stay on their own clock."""
import csv
import io
import json

import numpy as np
import pytest

from app import release_analysis, twin, twin_api, twin_timing


def run(data):
    return twin.run(twin.config(data),lambda *_:None)


@pytest.mark.parametrize('fs,bound',[(25,19999),(50,9999),(100,4999),(125,3999),(200,2499)])
def test_maximum_whole_microseconds_are_bounded_and_reproducible(fs,bound):
    t=np.arange(fs+1)/fs
    x=2*np.cos(4*np.pi*t)
    data=dict(fs=fs,seed=0,magnetic=dict(jitter_us=bound))
    result=twin.observe_trajectory(t,x,data)
    assert result['version']==twin_timing.VERSION and not result['qualified']
    path=result['jitter']
    offsets=path['offset_us']
    assert offsets.dtype.kind=='i' and offsets[0]==offsets[-1]==0
    assert -bound<=offsets.min()<0<offsets.max()<=bound
    np.testing.assert_array_equal(result['time_s'],t)
    np.testing.assert_array_equal(result['x_mm'],x)
    np.testing.assert_array_equal(path['time_s'],t+offsets/1e6)
    assert np.all(np.diff(path['time_s'])>0)
    assert path['to_next_us'][-1] is np.ma.masked and path['over_15ms'][-1] is np.ma.masked
    np.testing.assert_allclose(path['to_next_us'][:-1],np.diff(path['time_s'])*1e6,atol=1e-6)
    repeated=twin.observe_trajectory(t,x,dict(data,noise=.03,spikes=.02,gaps=.12))
    np.testing.assert_array_equal(offsets,repeated['jitter']['offset_us'])
    other=twin.observe_trajectory(t,x,dict(data,seed=2**32-1))
    assert not np.array_equal(other['jitter']['offset_us'],offsets)
    with pytest.raises(ValueError,match='half the sample'):
        twin.config(dict(fs=fs,magnetic=dict(jitter_us=bound+1)))


@pytest.mark.parametrize('bad',[True,None,'10',1.5,-1,float('nan'),float('inf'),20001])
def test_reject_invalid_jitter(bad):
    with pytest.raises(ValueError,match='jitter'):
        twin.config(dict(magnetic=dict(jitter_us=bad)))


def test_explicit_grid_guard_and_clean_projection():
    data=dict(fs=100,magnetic=dict(jitter_us=1200))
    for t,text in [([0,.01],'interior'),([1,1.0024,1.01],'shortest'),
                   ([0,.01,.012],'shortest'),([1e11,1e11+1,1e11+2],'precision')]:
        with pytest.raises(ValueError,match=text):
            twin.observe_trajectory(t,[0]*len(t),data)
    clean=twin.observe_trajectory([7,7.02],[0,2],data,faults=False)
    assert 'jitter' not in clean and clean['version']==twin.OBSERVATION_VERSION


def test_irregular_times_shift_position_before_nonlinear_sensor_and_drift():
    t=np.array([3.,3.011,3.025,3.038,3.048,3.060])
    x=np.array([12.,0.,-11.,9.,-6.,2.])
    mag=dict(jitter_us=3500,moment_am2=.01,drift_ut_per_s=[-3.,0.,2.])
    obs=twin.observe_trajectory(t,x,dict(magnetic=mag))
    path=obs['jitter']
    shifted=path['time_s']
    pos=np.interp(shifted,t,x)
    np.testing.assert_allclose(path['x_mm'],pos)
    expected=.002/((68-pos)*.001)**3
    np.testing.assert_allclose(path['nominal_xyz_ut'][:,2],expected,rtol=1e-13)
    assert not np.allclose(expected,np.interp(shifted,t,obs['nominal_xyz_ut'][:,2]))
    np.testing.assert_allclose(path['drift_xyz'],np.outer(shifted-t[0],[-3.,0.,2.]))
    np.testing.assert_array_equal(path['sensor_valid'],np.ones(len(t),dtype=bool))


def test_15ms_threshold_matches_release_segments_and_does_not_invalidate_xyz():
    # Choose a three-point input with exactly 15 ms then 15.001 ms after applying the fixed draw.
    draw=twin_timing.acquisition_clock(np.array([0.,.015,.030001]),17,20)['offset_us'][1]
    t=np.array([0.,.015-draw/1e6,.030001])
    path=twin.observe_trajectory(t,[0,0,0],dict(seed=17,magnetic=dict(jitter_us=20)))['jitter']
    assert path['to_next_us'].tolist()==[15000,15001,None]
    assert path['over_15ms'].tolist()==[False,True,None]
    assert path['sensor_valid'].all()
    us=np.rint(path['time_s']*1e6).astype(int)
    assert list(release_analysis._segments(path['normalized_xyz'],us))==[(0,2),(2,3)]


@pytest.mark.parametrize('motion',[dict(lateral_y_mm=1,lateral_hz=35),
                                   dict(orientation_peak_deg=1,orientation_hz=35)])
def test_actual_intervals_enforce_motion_sampling_limits(motion):
    data=dict(fs=100,magnetic=dict(motion,jitter_us=4000))
    with pytest.raises(ValueError,match='time interval'):
        twin.observe_trajectory(np.arange(101)/100,np.zeros(101),data)


def test_recomputed_range_mask_and_gaps_use_shifted_attempts():
    t=np.arange(101)/100
    x=np.where(np.arange(101)%2,12.,0.)
    mag=dict(jitter_us=4000,moment_am2=.01,limit_ut=9.,clipping=True)
    obs=twin.observe_trajectory(t,x,dict(magnetic=mag,gaps=.1))
    j=obs['jitter']
    field=.002/((68-j['x_mm'])*.001)**3
    valid=field<9
    valid[33:43]=False
    assert np.any(valid!=obs['sensor_valid'])
    np.testing.assert_array_equal(j['sensor_valid'],valid)
    np.testing.assert_array_equal(j['clipped_xyz_ut'].mask,obs['clipped_xyz_ut'].mask)
    mask=~j['clipped_xyz_ut'].mask[:,2]
    np.testing.assert_allclose(j['clipped_xyz_ut'][mask,2],np.minimum(9,field[mask]))
    assert len(j['time_s'])==101 and j['clip_summary']['missing']==10


def test_relative_drift_uses_shared_noise_and_independent_clock():
    t=np.arange(201)/100
    data=dict(noise=.02,spikes=.05,offset=.1,magnetic=dict(jitter_us=4000,drift_normalized_per_s=[1,-2,0]))
    obs=twin.observe_trajectory(t,np.zeros_like(t),data)
    j=obs['jitter']
    assert j['nominal_xyz_ut'] is None
    np.testing.assert_allclose(j['normalized_xyz']-obs['normalized_xyz'],
                               np.outer(j['offset_us']/1e6,[1,-2,0]),atol=2e-15)
    assert j['sensor_valid'].all() and np.count_nonzero(j['over_15ms'])>0


def test_zero_compatibility_reuses_mechanics_and_nominal_bank_only(monkeypatch):
    data=dict(seconds=8,fs=50,noise=.02,gaps=.08,spikes=.02,compare='fluid')
    ref=run(data)
    assert ref['losses']
    def forbidden(*args,**kwargs):
        pytest.fail('A timing change must reuse the existing free trajectories.')
    monkeypatch.setattr(twin.forward,'simulate_with_memory',forbidden)
    assert run(dict(data,magnetic=dict(jitter_us=0)))==ref
    c=twin.config(dict(data,magnetic=dict(jitter_us=3000)))
    r=run(c)
    for key in ('stats','compare_stats','sensitivity','convergence','field_profile','losses','warnings'):
        assert r[key]==ref[key]
    assert r['magnetic']['jitter']['bank_status']=='excluded' and 'Nominal' in r['bank_support']['clock_scope']
    assert r['columns'][:len(ref['columns'])]==ref['columns']
    for key in ('series','compare'):
        assert [row[:len(ref['columns'])] for row in r[key]]==ref[key]
    k=r['columns'].index('jitter_time_s')
    assert [row[k] for row in r['series']]==[row[k] for row in r['compare']]
    assert not any('uT' in column for column in r['columns'])
    assert twin.solve(c,c['cp'],c['law'],16,48)[0].tolist()==r['series']


def test_combined_motion_clock_bridge_masks_replay_and_exports(monkeypatch):
    mag=dict(orientation_peak_deg=-25,orientation_axis='X',orientation_hz=4,
             lateral_x_mm=3,lateral_y_mm=-4,lateral_hz=2,clipping=True,
             moment_am2=.01,limit_ut=15,drift_ut_per_s=[10.,-1.,0.],
             hand_peak_mm=-3,hand_duration_s=.5,hand_lead_s=.25)
    data=dict(seconds=2,fs=100,compare='law',recording='water_batch1_fault',
              noise=.02,spikes=.02,gaps=.08,offset=.01)
    ref=run(dict(data,magnetic=mag))
    r=run(dict(data,magnetic=dict(mag,jitter_us=4000)))
    assert r['recording']==ref['recording']
    for key in ('drift','clipping','lateral','orientation','hand'):
        assert r['magnetic'][key]==ref['magnetic'][key]
    for original,result in [(ref,r),(ref['pre_release'],r['pre_release'])]:
        n=len(original['columns'])
        assert result['columns'][:n]==original['columns']
        assert [row[:n] for row in result['series']]==original['series']
    monkeypatch.setattr(twin_api,'result',lambda _:r)
    report=json.loads(twin_api.export('test','json').body)
    assert report['replay_sha256']==ref['recording']['hash'] and run(report['config'])==r
    metadata=report['magnetic']['jitter']
    assert report['version']==twin_timing.VERSION and metadata['nominal_version']==twin.HAND_VERSION
    assert metadata['origin']=='synthetic' and not metadata['qualified']
    rows=list(csv.DictReader(io.StringIO(twin_api.export('test','csv').body.decode())))
    assert len(rows)==602
    hold,base,compare=rows[:200],rows[200:401],rows[401:]
    for group,label in [(hold,'pre_release'),(base,'base'),(compare,'comparison')]:
        info=metadata[label]
        assert info['samples']==len(group)
        assert info['valid_samples']==sum(float(row['jitter_sensor_valid']) for row in group)
        assert info['over_15ms']==sum(float(row['jitter_over_15ms'] or 0) for row in group)
        assert info['clipping']['missing']==16
        for row in group:
            t=float(row['jitter_time_s'])
            assert t==pytest.approx(float(row['time_s'])+float(row['jitter_offset_us'])/1e6)
            assert float(row['jitter_Bx_drift_uT'])==10*t
            if label=='pre_release':
                shift=-3*np.sin(np.pi*np.clip((-t-.25)/.5,0,1))**2
                assert float(row['jitter_hand_shift_mm'])==pytest.approx(shift)
                assert float(row['jitter_x_mm'])==pytest.approx(12+shift)
                assert row['jitter_orientation_angle_deg']==''
            else:
                assert row['jitter_hand_shift_mm']==''
                assert float(row['jitter_orientation_angle_deg'])==pytest.approx(-25*np.sin(8*np.pi*t))
                assert float(row['jitter_lateral_y_mm'])==pytest.approx(-4*np.sin(4*np.pi*t))
            if row['Bx_clipped_uT']=='':
                assert row['jitter_Bx_clipped_uT']==row['jitter_Bx_limit_state']==''
                assert float(row['jitter_sensor_valid'])==0
            else:
                assert float(row['jitter_Bx_clipped_uT'])==np.clip(float(row['jitter_Bx_model_uT'])+10*t,-15,15)
    assert float(hold[0]['jitter_time_s'])==-2 and float(base[0]['jitter_time_s'])==0
    assert float(hold[-1]['jitter_to_next_us'])==pytest.approx(-float(hold[-1]['jitter_time_s'])*1e6)
    assert float(base[-1]['jitter_time_s'])==2 and base[-1]['jitter_to_next_us']==base[-1]['jitter_over_15ms']==''
    assert [r['jitter_offset_us'] for r in hold]!=[r['jitter_offset_us'] for r in base[:-1]]
    print('Synthetic timing, 100 Hz, ±4000 µs, seed 2718',metadata['base'])
